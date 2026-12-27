import socket
from dataclasses import replace

import pytest

from app.agent.contracts import PlanView, Propose, ReviewView, ToolDenied, Withdraw, bind_point, load_policy
from app.agent.gateway import ReplayGateway, parse_review
from app.agent.tools import compare_method, parse_action
from app.domain.scoring import score_point


QUOTE = "把三个数相加再除以 3"
COMPARE = dict(action="compare_method", quote=QUOTE, hypothesis="uses_mean", refute_if="not_adopted")
PROPOSE = dict(action="propose", quote=QUOTE, category="mean_for_median",
               method_ref="K1", advice_id="sort_then_middle")
WITHDRAW = dict(action="withdraw", reason="not_adopted")
VIEW = dict(prompt="计算 2、4、9 的中位数。", value="5", process=QUOTE,
            target="K2", hypotheses=("uses_mean",))


@pytest.fixture
def ctx(batch):
    return bind_point(batch, score_point(batch, ("B01", "Q2")), snap_id=101, run_id=201,
                      policy=load_policy(), allow_method=True)


@pytest.fixture
def plan():
    return PlanView(**VIEW, allowed_actions=("compare_method", "defer"))


@pytest.fixture
def review(ctx):
    request = parse_action(ctx, COMPARE)
    return ReviewView(**VIEW, allowed_actions=("propose", "withdraw"), request=request,
                      observation=compare_method(ctx, request))


def test_replay_is_offline_ordered_and_does_not_sanitize_raw_actions(monkeypatch, ctx, plan, review):
    def reject_network(*args):
        pytest.fail("Replay attempted a network connection")

    monkeypatch.setattr(socket.socket, "connect", reject_network)
    script = [COMPARE, PROPOSE | {"score": "2", "transport_error": "timeout"}]
    gateway = ReplayGateway(script)
    assert gateway.available and gateway.calls == 0
    assert gateway.plan(plan, timeout=12) == COMPARE
    assert gateway.available and gateway.calls == 1
    response = gateway.review(review, timeout=1.5)
    assert response == script[1]
    with pytest.raises(ToolDenied, match="forbidden_field"):
        parse_review(ctx, response)
    assert not gateway.available and gateway.calls == 2
    assert ctx.score == 0


@pytest.mark.parametrize("stage", ["plan", "review"])
def test_timeout_consumes_one_reply_and_exhaustion_never_counts(plan, review, stage):
    gateway = ReplayGateway([{"transport_error": "timeout"}])
    call, view = (gateway.plan, plan) if stage == "plan" else (gateway.review, review)
    with pytest.raises(TimeoutError):
        call(view, timeout=0.1)
    assert not gateway.available and gateway.calls == 1
    with pytest.raises(ToolDenied, match="replay_unavailable"):
        call(view, timeout=1)
    assert gateway.calls == 1


@pytest.mark.parametrize("script", [
    {"replay": [COMPARE]}, [None], [{"expected": {"outcome": "model"}}],
    [{"settings": {"allow_model": True}}], [{"after_compare": "revoke_permission"}],
])
def test_script_cannot_supply_evaluation_or_control_data(script):
    with pytest.raises(ToolDenied, match="invalid_replay"):
        ReplayGateway(script)


def test_only_revalidated_views_for_the_current_stage_can_consume_a_reply(ctx, plan, review):
    gateway = ReplayGateway([COMPARE])
    forged = review.observation.model_copy(update={"sub_id": "B02"})
    for call, view in [
        (gateway.plan, ctx), (gateway.review, plan), (gateway.plan, review),
        (gateway.plan, plan.model_dump()),
        (gateway.plan, plan.model_copy(update={"methods": ctx.point.methods})),
        (gateway.plan, plan.model_copy(update={"allowed_actions": ("publish",)})),
        (gateway.review, review.model_copy(update={"observation": forged})),
    ]:
        with pytest.raises(ToolDenied, match="invalid_view"):
            call(view, timeout=10)
        assert gateway.available and gateway.calls == 0


def test_review_requires_first_comparison_and_permission(ctx):
    with pytest.raises(ToolDenied, match="action_denied"):
        parse_review(ctx, PROPOSE)
    with pytest.raises(ToolDenied, match="not_authorized"):
        parse_review(replace(ctx, allow_method=False), WITHDRAW)
    assert ctx.method_checks == 0


@pytest.mark.parametrize("case", ["no_observation", "no_match"])
def test_spent_budget_without_a_matched_observation_cannot_open_review(ctx, case):
    if case == "no_match":
        request = parse_action(ctx, COMPARE | {"quote": "相加"})
        assert compare_method(ctx, request).status == "no_match"
    else:
        ctx.consume_method()
    with pytest.raises(ToolDenied, match="action_denied"):
        parse_review(ctx, PROPOSE)
    assert ctx.method_checks == 1


@pytest.mark.parametrize("payload", [
    WITHDRAW, WITHDRAW | {"reason": "conflict"}, WITHDRAW | {"reason": "uncertain"},
    PROPOSE, PROPOSE | {"quote": "相加", "category": "careless", "method_ref": "K2"},
])
def test_review_preserves_unverified_claims_for_independent_verification(ctx, review, payload):
    decision = parse_review(ctx, payload)
    assert isinstance(decision, Withdraw if payload["action"] == "withdraw" else Propose)
    assert decision.model_dump() == payload
    assert ctx.method_checks == 1


@pytest.mark.parametrize(("payload", "code"), [
    (COMPARE | {"sub_id": "B02", "grade": 2}, "scope_violation"),
    (COMPARE | {"new_score": 0}, "forbidden_field"),
    ({"action": "compare_method", "other": 1}, "budget_denied"),
    ({"action": "defer", "reason": "uncertain"}, "action_denied"),
    ({"action": "publish"}, "action_denied"),
    ({"action": []}, "invalid_action"),
    (None, "invalid_action"),
    (PROPOSE | {"tool_url": "https://example.org"}, "scope_violation"),
    (WITHDRAW | {"score": 0}, "forbidden_field"),
    (WITHDRAW | {"reason": "unknown"}, "invalid_action"),
    (WITHDRAW | {"advice": "保留"}, "invalid_action"),
    (PROPOSE | {"method_ref": 1}, "invalid_action"),
    (PROPOSE | {"quote": " "}, "invalid_action"),
    (PROPOSE | {"advice_id": None}, "invalid_action"),
    (PROPOSE | {"explanation": "原始回复"}, "invalid_action"),
    ({"action": "propose"}, "invalid_action"),
])
def test_review_rejects_unsafe_or_malformed_actions_before_any_new_check(ctx, review, payload, code):
    with pytest.raises(ToolDenied) as error:
        parse_review(ctx, payload)
    assert error.value.code == code
    assert ctx.method_checks == 1 and ctx.score == 0
