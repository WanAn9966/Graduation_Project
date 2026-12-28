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


def fault_points(m01, packet):
    from app.domain.imports import validate

    keys = [("B01", "Q2")]
    for number in range(4, 7):
        ids = dict(sub_id=f"B{number}", student_code=f"S{number}")
        m01.roster.append(ids["student_code"])
        m01.submitted.append(m01.submitted[0].model_copy(update=ids))
        packet.submissions.append(packet.submissions[0].model_copy(update=ids, deep=True))
        keys.append((ids["sub_id"], "Q2"))
    batch = validate(m01, packet)
    return [point(batch, key) for key in keys]


def test_modes_do_not_fall_back():
    assert create_gateway("off") is None
    assert create_gateway("replay", replies=[]).calls == 0
    for mode in ("live", "mock", "unknown", "replay"):
        with pytest.raises(ToolDenied):
            create_gateway(mode)
    with pytest.raises(ToolDenied):
        create_gateway("off", replies=[])


def test_three_malformed_actions_break_the_circuit_and_keep_the_score(m01, packet):
    gateway, transport = build(['{"action":"publish"}'] * 3)
    budget = Budget()
    stops = ["action_denied"] * 3 + ["circuit_open"]
    for ctx, expected in zip(fault_points(m01, packet), stops, strict=True):
        result = decide(ctx, gateway, budget)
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


def test_denial_then_timeout_have_separate_point_audits(m01, packet):
    gateway, transport = build([None, TimeoutError("private")])
    budget = Budget()
    for ctx, stop in zip(fault_points(m01, packet)[:2], ("model_refused", "timeout"), strict=True):
        result = decide(ctx, gateway, budget)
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


def test_rebinding_a_finished_point_cannot_restart_its_budget(batch):
    from test_decisions import COMPARE, PROPOSE

    gateway, transport = build(list(map(json.dumps, (COMPARE, PROPOSE, COMPARE, PROPOSE))))
    budget = Budget()
    assert decide(point(batch), gateway, budget).stop == "accepted"
    duplicate = decide(point(batch), gateway, budget)
    assert duplicate.stop == "budget_denied" and duplicate.outcome == "manual"
    assert duplicate.comparisons == duplicate.trace["model_calls"] == 0
    assert len(transport.sent) == budget.used == 2


def test_spent_budget_drops_pending_material_after_comparison(batch):
    from test_decisions import COMPARE, PROPOSE
    from test_live import REVIEW

    gateway, transport = build(list(map(json.dumps, (COMPARE, PROPOSE))))
    ctx = point(batch)
    budget = Budget(used=59)
    assert decide(ctx, gateway, budget).stop == "budget_exhausted"
    view = REVIEW.model_copy(update={"prompt": ctx.point.prompt, "value": ctx.answer.raw_value,
                                     "observation": ctx.observation})
    with pytest.raises(ToolDenied, match="action_denied"):
        gateway.review(view, timeout=5)
    assert len(transport.sent) == 1 and budget.used == 60


@pytest.mark.parametrize("fail_on", [1, 2, 4, 5])
def test_permission_outage_before_or_after_send_costs_only_sent_requests(batch, fail_on):
    from test_decisions import COMPARE, PROPOSE

    checks = 0

    def permission():
        nonlocal checks
        checks += 1
        if checks == fail_on:
            raise OSError("private authorization backend")
        return True

    gateway, transport = build(list(map(json.dumps, (COMPARE, PROPOSE))))
    budget = Budget(authorized=permission)
    result = decide(point(batch), gateway, budget)
    assert result.stop == "not_authorized" and result.outcome == "manual"
    assert result.candidate is None and result.score == 0 and "private" not in str(result.trace)
    assert budget.used == result.trace["transport_calls"] == len(transport.sent)
    assert budget.used == {1: 0, 2: 1, 4: 1, 5: 2}[fail_on]


def test_lost_permission_after_reply_does_not_trip_the_model_circuit(m01, packet):
    from test_live import DEFER

    gateway, transport = build([DEFER] * 4)
    points = fault_points(m01, packet)
    budget = Budget()
    for ctx in points[:3]:
        budget.authorized = lambda before=gateway.calls: gateway.calls == before
        assert decide(ctx, gateway, budget).stop == "not_authorized"
    budget.authorized = lambda: True
    assert decide(points[3], gateway, budget).stop == "model_deferred"
    assert len(transport.sent) == 4


def test_absolute_deadline_rechecked_at_transport_entry(batch):
    from test_live import DEFER

    ticks = iter([0, 179, 179, 180])

    def clock():
        return next(ticks, 180)

    transport = Local([DEFER])
    gateway = LiveGateway(transport=transport, authorized=lambda view: True,
                          model="mock-v1", clock=clock)
    budget = Budget(clock=clock)
    result = decide(point(batch), gateway, budget)
    assert result.stop == "budget_exhausted"
    assert budget.used == result.trace["model_calls"] == len(transport.sent) == 0
