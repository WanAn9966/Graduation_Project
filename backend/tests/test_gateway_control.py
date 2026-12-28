"""Synthetic requests through the same controller used by the worker."""

import json
from dataclasses import replace

import pytest

from app.agent.contracts import ToolDenied
from app.agent.controller import Budget, decide
from app.agent.gateway import create_gateway
from app.agent.live import LiveGateway, MockTransport, Response
from test_decisions import point


class Local(MockTransport):
    def __init__(self, replies):
        self.replies = iter(replies)
        self.sent = []

    def __call__(self, request, *, timeout):
        self.sent.append(request)
        reply = next(self.replies)
        if isinstance(reply, Exception):
            raise reply
        return Response(f"rsp-{len(self.sent)}", "mock-v1", reply)


def build(script, *, authorized=lambda view: True):
    transport = Local(script)
    model = LiveGateway(transport=transport, authorized=authorized, model="mock-v1")
    return create_gateway("mock", mock=model), transport


def test_modes_do_not_fall_back():
    assert create_gateway("off") is None
    assert create_gateway("replay", replies=[]).calls == 0
    for mode in ("live", "mock", "unknown", "replay"):
        with pytest.raises(ToolDenied):
            create_gateway(mode)
    with pytest.raises(ToolDenied):
        create_gateway("off", replies=[])


def test_three_malformed_actions_break_the_circuit_and_keep_the_score(batch):
    gateway, transport = build(['{"action":"publish"}'] * 3)
    budget = Budget()
    for expected in ["action_denied"] * 3 + ["circuit_open"]:
        result = decide(point(batch), gateway, budget)
        assert result.outcome == "manual" and result.stop == expected
        assert result.score == 0 and result.candidate is None
        assert result.trace["mode"] == "mock" and result.trace["live_calls"] == 0
        assert result.trace["transport_calls"] == (0 if expected == "circuit_open" else 1)
    assert len(transport.sent) == budget.used == 3


def test_no_permission_keeps_the_score_without_spending_quota(batch):
    gateway, transport = build([], authorized=lambda _: False)
    budget = Budget()
    result = decide(point(batch), gateway, budget)
    assert result.stop == "not_authorized" and result.score == 0 and result.outcome == "manual"
    assert budget.used == gateway.calls == result.trace["model_calls"] == 0
    assert not transport.sent


def test_denial_then_timeout_have_separate_point_audits(batch):
    gateway, transport = build([None, TimeoutError("private")])
    budget = Budget()
    for stop in ("model_refused", "timeout"):
        result = decide(point(batch), gateway, budget)
        assert result.score == 0 and result.stop == stop and result.candidate is None
        entry, = result.trace["requests"]
        assert entry["model"] == "mock-v1" and entry["stage"] == "plan"
        assert entry["request_ref"] == transport.sent[-1]["request_ref"]
        assert entry["stop"] == stop and entry["prompt_version"]
        assert "private" not in str(result.trace) and "把三个数" not in str(result.trace)
    assert budget.used == 2


def test_revoked_second_step_does_not_reuse_first_reference(batch):
    from test_decisions import COMPARE
    gateway, transport = build([json.dumps(COMPARE)],
                               authorized=lambda view: not hasattr(view, "observation"))
    budget = Budget()
    result = decide(point(batch), gateway, budget)
    assert result.stop == "not_authorized" and result.comparisons == 1
    assert result.score == 0 and result.outcome == "manual"
    entry, = result.trace["requests"]
    assert entry["prompt_version"] == "plan-v1"
    assert budget.used == result.trace["model_calls"] == len(transport.sent) == 1


def test_deployment_cannot_enable_mock_via_an_untrusted_duck_type(batch):
    with pytest.raises(ToolDenied):
        decide(point(batch), object(), Budget())


def test_separated_phone_in_either_round_is_rejected_before_transfer(batch):
    from test_decisions import COMPARE
    identifier = "138_1234_5678"
    ctx = point(batch)
    private = replace(ctx, answer=replace(ctx.answer, process=identifier + ctx.answer.process))
    model, transport = build([json.dumps(COMPARE)])
    assert decide(private, model, Budget()).stop == "not_authorized"
    assert not transport.sent

    from test_live import PLAN, REVIEW
    assert model.plan(PLAN, timeout=12)["action"] == "compare_method"
    observation = REVIEW.observation.model_copy(update={"matched_steps": (identifier,)})
    with pytest.raises(ToolDenied, match="not_authorized"):
        model.review(REVIEW.model_copy(update={"observation": observation}), timeout=12)
    assert len(transport.sent) == 1


def test_permission_service_failure_preserves_manual_and_keeps_preflight_private(batch):
    def unavailable(view):
        raise OSError("private teacher credential")

    model, transport = build([], authorized=unavailable)
    budget = Budget()
    decision = decide(point(batch), model, budget)
    assert decision.stop == "not_authorized" and decision.score == 0
    assert "private" not in str(decision.trace) and not transport.sent
    assert budget.used == model.calls == 0


def test_an_unapproved_real_mode_is_rejected_even_when_mock_is_present():
    mock, transport = build([])
    with pytest.raises(ToolDenied, match="not_authorized"):
        create_gateway("live", mock=mock)
    assert mock.calls == 0 and not transport.sent


def test_simulation_records_approved_request_budget_and_prompt_hashes(batch):
    from test_decisions import COMPARE, PROPOSE

    gateway, transport = build(list(map(json.dumps, (COMPARE, PROPOSE))))
    budget = Budget()
    result = decide(point(batch), gateway, budget)
    plan = result.trace["plan"]
    assert (plan["request_seconds"], plan["point_seconds"], plan["run_seconds"]) == (12, 25, 180)
    assert (plan["request_limit"], plan["point_limit"], plan["method_limit"]) == (60, 2, 1)
    assert result.trace["model_calls"] == 2 and result.trace["live_calls"] == 0
    assert result.trace["transport_calls"] == 2
    for record, sent in zip(result.trace["requests"], transport.sent, strict=True):
        from hashlib import sha256
        assert record["prompt_digest"] == sha256(sent["prompt"].encode("utf-8")).hexdigest()
        assert record["prompt_version"] == sent["prompt_version"]
        assert record["request_ref"] == sent["request_ref"]
        assert "把三个数" not in str(record)
        assert "process" not in str(record)


def test_checking_then_losing_model_permission_keeps_earlier_evidence_private(batch):
    from test_decisions import COMPARE

    gateway, transport = build([json.dumps(COMPARE)], authorized=lambda v: not hasattr(v, "observation"))
    result = decide(point(batch), gateway, Budget())
    assert result.stop == "not_authorized" and result.outcome == "manual"
    assert not result.candidate and result.trace["transport_calls"] == len(transport.sent) == 1
    assert result.trace["method_checks"] == 1 and result.trace["live_calls"] == 0
