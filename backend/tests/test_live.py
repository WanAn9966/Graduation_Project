"""Synthetic transport only. No credentials, provider or network session."""
import json

import pytest

from app.agent.contracts import PlanView, ReviewView, ToolDenied
from app.agent.live import LiveGateway, MockTransport, Response


DEFER = '{"action":"defer","reason":"uncertain"}'
PLAN = PlanView(prompt="计算 1、2、9 的中位数。", value="4", process="把三个数相加再除以 3",
                target="K2", hypotheses=("uses_mean",), allowed_actions=("compare_method", "defer"))
REVIEW = ReviewView(**PLAN.model_dump(exclude={"allowed_actions"}),
                    allowed_actions=("propose", "withdraw"),
                    request=dict(action="compare_method", quote=PLAN.process,
                                 hypothesis="uses_mean", refute_if="not_adopted"),
                    observation=dict(status="matched", matched_refs=("K1",), target_ref="K2",
                                     matched_steps=("sum", "divide_count"), evidence_ref="process:0-11"))


class Local(MockTransport):
    def __init__(self, *replies):
        self.requests = []
        self.replies = iter(replies)
        self.elapsed = 0

    def __call__(self, request, *, timeout):
        self.requests.append((request, timeout))
        reply = next(self.replies)
        if isinstance(reply, Exception):
            raise reply
        return Response(f"rsp-{len(self.requests)}", "mock-v1", reply)


def gateway(transport, authorized=lambda view: True):
    return LiveGateway(transport=transport, authorized=authorized, model="mock-v1",
                       clock=lambda: transport.elapsed)


def test_only_explicit_local_transport_is_accepted():
    with pytest.raises(ToolDenied):
        gateway(lambda request, timeout: pytest.fail("outbound"))
    with pytest.raises(ToolDenied):
        LiveGateway(transport=Local(), authorized=lambda view: True, model="live")


def test_authorization_is_bound_to_the_approved_material():
    transport = Local(DEFER)
    model = gateway(transport, lambda view: view == PLAN)
    with pytest.raises(ToolDenied, match="not_authorized"):
        model.plan(PLAN.model_copy(update={"process": "张三 把三个数相加再除以 3"}), timeout=12)
    with pytest.raises(ToolDenied, match="invalid_view"):
        model.plan(PLAN.model_copy(update={"teacher_note": "private"}), timeout=12)
    assert not transport.requests and model.calls == 0


def test_no_transfer_if_permission_check_consumes_budget():
    transport = Local(DEFER)

    def slow_permission(view):
        transport.elapsed += 1
        return True

    model = gateway(transport, slow_permission)
    with pytest.raises(ToolDenied, match="budget_exhausted"):
        model.plan(PLAN, timeout=1)
    assert not transport.requests and model.calls == 0


def test_versions_are_fixed_for_the_run():
    model = gateway(Local())
    for key in ("model", "prompt_version", "mode"):
        with pytest.raises(AttributeError):
            setattr(model, key, "live")


@pytest.mark.parametrize("reply", [Response("rsp-1", "other", DEFER),
                                   Response("含内部信息", "mock-v1", DEFER)])
def test_untrusted_response_metadata_never_becomes_a_trace_reference(reply):
    class BadEnvelope(Local):
        def __call__(self, request, *, timeout):
            return reply

    model = gateway(BadEnvelope())
    with pytest.raises(ToolDenied, match="transport_error"):
        model.plan(PLAN, timeout=12)
    assert model.last_response_ref is None


def test_recheck_authorization_before_each_round():
    transport = Local(DEFER)
    allowed = False
    model = gateway(transport, lambda view: allowed)
    with pytest.raises(ToolDenied, match="not_authorized"):
        model.plan(PLAN, timeout=12)
    assert not transport.requests and model.calls == 0
    allowed = True
    model.plan(PLAN, timeout=12)
    allowed = False
    with pytest.raises(ToolDenied, match="not_authorized"):
        model.review(REVIEW, timeout=8)
    assert len(transport.requests) == model.calls == 1


def test_minimal_material_and_review_observation():
    transport = Local(REVIEW.request.model_dump_json(), '{"action":"withdraw","reason":"conflict"}')
    model = gateway(transport)
    assert model.plan(PLAN, timeout=12) == REVIEW.request.model_dump()
    first = model.last_request_ref
    assert model.last_response_ref == "rsp-1"
    assert model.review(REVIEW, timeout=2.5)["action"] == "withdraw"
    assert first != model.last_request_ref and model.last_response_ref == "rsp-2"
    assert model.mode == "mock" and model.calls == 2
    (plan, _), (review, timeout) = transport.requests
    assert plan["input"] == PLAN.model_dump(mode="json")
    assert review["input"] == REVIEW.model_dump(mode="json")
    assert plan["prompt_version"] != review["prompt_version"]
    assert plan["model"] == review["model"] == "mock-v1" and timeout == 2.5


@pytest.mark.parametrize("process", ["我叫张三", "姓 名：小明", "Ｂ\u200b０１", "学号 123", "a@b.com",
                                    "我的名字是小明，把三个数相加再除以 3", "张三：把三个数相加再除以 3"])
def test_identity_never_sent(process):
    transport = Local(DEFER)
    with pytest.raises(ToolDenied, match="not_authorized"):
        gateway(transport).plan(PLAN.model_copy(update={"process": process}), timeout=12)
    assert not transport.requests


def test_review_cannot_introduce_identity_in_nested_fields():
    request = REVIEW.request.model_copy(update={"quote": "姓名 小明"})
    transport = Local(DEFER)
    with pytest.raises(ToolDenied, match="not_authorized"):
        gateway(transport).review(REVIEW.model_copy(update={"request": request}), timeout=5)
    assert not transport.requests


@pytest.mark.parametrize("reply,code", [
    (None, "model_refused"), ("not JSON", "invalid_action"), ("[]", "invalid_action"),
    ('{"action":"defer","action":"defer","reason":"uncertain"}', "invalid_action"),
    ('{"action":"defer","reason":"uncertain","field":NaN}', "invalid_action"),
    (ConnectionError("private"), "transport_error"),
])
def test_bad_reply_is_counted_once(reply, code):
    transport = Local(reply)
    model = gateway(transport)
    with pytest.raises(ToolDenied, match=f"^{code}$"):
        model.plan(PLAN, timeout=12)
    assert model.calls == len(transport.requests) == 1


def test_timeout_and_late_response_open_circuit():
    class Late(Local):
        def __call__(self, request, *, timeout):
            result = super().__call__(request, timeout=timeout)
            self.elapsed += timeout
            return result

    transport = Late(TimeoutError(), DEFER, TimeoutError())
    model = gateway(transport)
    for _ in range(3):
        with pytest.raises(TimeoutError):
            model.plan(PLAN, timeout=1)
    assert not model.available and model.last_response_ref is None
    with pytest.raises(ToolDenied, match="circuit_open"):
        model.plan(PLAN, timeout=12)
    assert len(transport.requests) == model.calls == 3


def test_invalid_actions_trip_circuit_only_when_consecutive():
    model = gateway(Local("{}", "{}", DEFER, "{}", "{}", "{}"))
    for _ in range(2):
        model.plan(PLAN, timeout=5)
        model.record_result(False)
    assert model.plan(PLAN, timeout=5) == json.loads(DEFER)
    model.record_result(True)
    for _ in range(3):
        model.plan(PLAN, timeout=5)
        model.record_result(False)
    assert not model.available and model.calls == 6


def test_continuous_failures_preserve_marks_and_stop_new_requests(m01, packet):
    from app.agent.controller import Budget, decide
    from test_gateway_control import fault_points

    transport = Local(TimeoutError(), "{}", None)
    model = gateway(transport)
    budget = Budget()
    stops = ("timeout", "invalid_action", "model_refused", "circuit_open")
    for ctx, stop in zip(fault_points(m01, packet), stops, strict=True):
        result = decide(ctx, model, budget)
        assert result.stop == stop and result.outcome == "manual" and result.candidate is None
        assert result.score == ctx.score == 0
        assert result.trace["mode"] == "mock" and result.trace["live_calls"] == 0
    assert model.calls == budget.used == len(transport.requests) == 3


def test_gateway_rejects_review_without_its_plan_or_with_changed_material():
    transport = Local(REVIEW.request.model_dump_json(), '{"action":"withdraw","reason":"conflict"}')
    model = gateway(transport)
    with pytest.raises(ToolDenied, match="action_denied"):
        model.review(REVIEW, timeout=5)
    model.plan(PLAN, timeout=12)
    with pytest.raises(ToolDenied, match="invalid_view"):
        model.review(REVIEW.model_copy(update={"value": "88"}), timeout=5)
    assert len(transport.requests) == 1


def test_only_the_authorized_quoted_observation_can_be_shown():
    transport = Local(REVIEW.request.model_dump_json(), DEFER)
    model = gateway(transport)
    model.plan(PLAN, timeout=12)
    observation = REVIEW.observation.model_copy(update={"evidence_ref": "process:1-12"})
    with pytest.raises(ToolDenied, match="invalid_view"):
        model.review(REVIEW.model_copy(update={"observation": observation}), timeout=5)
    assert len(transport.requests) == 1


def test_gateway_rejects_matching_metadata_for_an_unverified_method():
    plan = PLAN.model_copy(update={"process": "猜答案"})
    request = REVIEW.request.model_copy(update={"quote": plan.process})
    observation = REVIEW.observation.model_copy(update={"evidence_ref": "process:0-3"})
    view = REVIEW.model_copy(update={"process": plan.process, "request": request, "observation": observation})
    transport = Local(request.model_dump_json(), DEFER)
    model = gateway(transport)
    model.plan(plan, timeout=12)
    with pytest.raises(ToolDenied, match="invalid_view"):
        model.review(view, timeout=5)
    assert len(transport.requests) == 1


def test_gateway_refuses_hypotheses_outside_the_configured_policy():
    transport = Local(REVIEW.request.model_dump_json())
    model = gateway(transport)
    with pytest.raises(ToolDenied, match="invalid_view"):
        model.plan(PLAN.model_copy(update={"hypotheses": ("other",)}), timeout=12)
    assert not transport.requests


def test_faulty_mock_does_not_echo_the_local_error():
    class Broken(Local):
        def __call__(self, request, *, timeout):
            raise RuntimeError("private")

    model = gateway(Broken())
    with pytest.raises(ToolDenied, match="^transport_error$"):
        model.plan(PLAN, timeout=12)
    assert model.calls == 1


@pytest.mark.parametrize("spoof", [
    {"matched_refs": ("K99",)}, {"matched_steps": ("fake",)}, {"matched_refs": ("K2",)},
])
def test_review_checks_method_identity_and_steps_against_approved_policy(spoof):
    transport = Local(REVIEW.request.model_dump_json(), DEFER)
    model = gateway(transport)
    model.plan(PLAN, timeout=12)
    observation = REVIEW.observation.model_copy(update=spoof)
    with pytest.raises(ToolDenied, match="invalid_view"):
        model.review(REVIEW.model_copy(update={"observation": observation}), timeout=5)
    assert len(transport.requests) == 1
