"""Variants outside the 29 published vectors. No network or teacher identities."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from app.agent.contracts import PlanView, ReviewView, ToolDenied, bind_point, load_policy
from app.agent.controller import Budget, decide, plan_run
from app.agent.gateway import ReplayGateway
from app.agent.trace import Trace, checked_trace
from app.domain.report import ScoreFault
from app.domain.scoring import score, score_point


COMPARE = dict(action="compare_method", quote="把三个数相加再除以 3",
               hypothesis="uses_mean", refute_if="not_adopted")
PROPOSE = dict(action="propose", quote=COMPARE["quote"], category="mean_for_median",
               method_ref="K1", advice_id="sort_then_middle")


def point(batch, key=("B01", "Q2")):
    return bind_point(batch, score_point(batch, key), snap_id=21, run_id=55,
                      policy=load_policy(), allow_method=True)


def test_only_minimal_bound_views_are_sent_and_no_extra_decision_is_requested(batch):
    views = []

    class Spy(ReplayGateway):
        def plan(self, view, *, timeout):
            views.append(view)
            assert 0 < timeout <= 12
            return super().plan(view, timeout=timeout)

        def review(self, view, *, timeout):
            views.append(view)
            return super().review(view, timeout=timeout)

    gateway = Spy([COMPARE, PROPOSE])
    result = decide(point(batch), gateway, Budget())
    one, two = views
    assert type(one) is PlanView and type(two) is ReviewView
    assert set(one.model_dump()) == {"prompt", "value", "process", "target", "hypotheses", "allowed_actions"}
    assert one.allowed_actions == ("compare_method", "defer")
    assert two.allowed_actions == ("propose", "withdraw")
    assert two.request.quote == one.process == two.process
    assert two.observation.matched_refs == ("K1",)
    assert result.stop == "accepted" and gateway.calls == 2


def test_budget_is_shared_but_does_not_block_rules(batch):
    plan = plan_run(batch, load_policy())
    assert plan.order == tuple(batch.answers)
    assert plan.request_limit == 60 and plan.point_limit == 2
    budget = Budget(used=58)
    assert decide(point(batch), ReplayGateway([COMPARE, PROPOSE]), budget).outcome == "model"
    assert budget.used == 60
    assert decide(point(batch), ReplayGateway([COMPARE]), budget).stop == "budget_exhausted"
    assert decide(point(batch, ("B02", "Q1")), ReplayGateway([]), budget).stop == "rule_hit"


def test_binding_keeps_the_actual_first_tool_request_and_observation(batch):
    ctx = point(batch)
    assert ctx.checked_compare is None and ctx.observation is None
    result = decide(ctx, ReplayGateway([COMPARE, PROPOSE]), Budget())
    assert ctx.checked_compare.evidence == result.candidate.evidence
    assert ctx.observation.evidence_ref == ctx.checked_compare.evidence.ref
    assert ctx.observation.matched_refs == ("K1",)


def test_script_underflow_never_invents_a_reply_or_spends_a_request(batch):
    for replies in ([], [COMPARE]):
        gateway = ReplayGateway(replies)
        result = decide(point(batch), gateway, Budget())
        assert result.stop == "replay_unavailable" and result.candidate is None
        assert result.trace["model_calls"] == gateway.calls == len(replies)


def test_late_first_reply_is_discarded_before_tool_execution(batch):
    now = 0

    class Slow(ReplayGateway):
        def plan(self, view, *, timeout):
            nonlocal now
            now += 13
            return super().plan(view, timeout=timeout)

    result = decide(point(batch), Slow([COMPARE, PROPOSE]), Budget(clock=lambda: now))
    assert result.stop == "timeout" and result.comparisons == 0


def test_budget_caps_transport_by_remaining_run_time(batch):
    now = 0
    budget = Budget(clock=lambda: now)
    now = 179

    class Timed(ReplayGateway):
        def plan(self, view, *, timeout):
            assert timeout == 1
            return super().plan(view, timeout=timeout)

    assert decide(point(batch), Timed([COMPARE, PROPOSE]), budget).stop == "accepted"


@pytest.mark.parametrize("private", ["姓名：李某", "学号 1025008", "student@example.org",
                                     "S01：", "我是张三，", "学 号：202301，", "B02 ", "Student ID: 20240103, "])
def test_unapproved_context_is_not_sent_even_if_the_quote_is_safe(batch, private):
    ctx = point(batch)
    ctx = replace(ctx, answer=replace(ctx.answer, process=private + ctx.answer.process))
    gateway = ReplayGateway([COMPARE, PROPOSE])
    assert decide(ctx, gateway, Budget()).stop == "not_authorized"
    assert gateway.calls == 0


@pytest.mark.parametrize("field,text,eligible", [
    ("process", "B01", False),
    ("prompt", "请填写学号", False),
    ("raw_value", "13912345678", False),
    pytest.param("process", "算" * 2001, False, id="over-limit"),
    pytest.param("process", "算" * 2000, True, id="at-limit"),
    ("process", "先排序", True),
])
def test_planned_eligibility_matches_privacy_check_before_transport(m01, packet, field, text, eligible):
    from app.domain.imports import validate

    target = m01.questions[1] if field == "prompt" else packet.submissions[0].answers[1]
    setattr(target, field, text)
    batch = validate(m01, packet)
    plan = plan_run(batch, load_policy())
    gateway = ReplayGateway([dict(action="defer", reason="uncertain")])
    result = decide(point(batch), gateway, Budget(plan))
    assert result.stop == ("model_deferred" if eligible else "not_authorized")
    assert gateway.calls == int(eligible)
    assert plan.eligible == ((("B01", "Q2"),) if eligible else ())


@pytest.mark.parametrize("prefix", [
    "X2026001，", "Ｘ２０２６００１，", "X\u200b2026001，", "T7701，", "138-1234-5678，",
    "X2026001 5，", "T7701-", "T7701-Q2，", "T7701_5，", "T-7701，", "Q2_T-7701_5，",
])
def test_bound_identifiers_and_formatted_phone_block_transport(m01, packet, prefix):
    from app.domain.imports import validate

    m01.roster[0] = m01.submitted[0].student_code = packet.submissions[0].student_code = "X2026001"
    m01.submitted[1].sub_id = packet.submissions[1].sub_id = "T7701"
    packet.submissions[0].answers[1].process = prefix + COMPARE["quote"]
    batch = validate(m01, packet)
    plan = plan_run(batch, load_policy())
    gateway = ReplayGateway([COMPARE, PROPOSE])
    result = decide(point(batch), gateway, Budget(plan))
    assert (plan.eligible, result.stop, gateway.calls) == ((), "not_authorized", 0)


def test_target_matching_another_submission_is_excluded_from_plan(m01, packet):
    from app.domain.imports import validate

    m01.submitted[1].sub_id = packet.submissions[1].sub_id = "T7701"
    m01.concepts["T7701"] = m01.concepts["K2"]
    m01.points[1].concept_id = "T7701"
    batch = validate(m01, packet)
    plan = plan_run(batch, load_policy())
    gateway = ReplayGateway([COMPARE])
    result = decide(point(batch), gateway, Budget(plan))
    assert (plan.eligible, result.stop, gateway.calls) == ((), "not_authorized", 0)


@pytest.mark.parametrize("identifier", ["sub_id", "student_code"])
def test_changed_target_is_rechecked_before_transport(m01, packet, identifier):
    import json

    from app.agent.replay import freeze_replay
    from app.domain.imports import validate

    if identifier == "student_code":
        m01.roster[1] = m01.submitted[1].student_code = packet.submissions[1].student_code = "T7701"
    else:
        m01.submitted[1].sub_id = packet.submissions[1].sub_id = "T7701"
    batch = validate(m01, packet)
    plan = plan_run(batch, load_policy())
    if identifier == "student_code":
        frozen = {}
        freeze_replay(batch, load_policy(), frozen, {})
        assert "7701" not in json.dumps(frozen) + repr(plan)
    ctx = point(batch)
    ctx = replace(ctx, point=replace(ctx.point, concept_id="T7701"))
    gateway = ReplayGateway([COMPARE])
    assert decide(ctx, gateway, Budget(plan)).stop == "not_authorized"
    assert gateway.calls == 0


def test_short_identifiers_preserve_answer_and_quote_offsets(m01, packet):
    from app.domain.imports import validate

    m01.roster[0] = m01.submitted[0].student_code = packet.submissions[0].student_code = "3"
    m01.submitted[1].sub_id = packet.submissions[1].sub_id = "new"
    packet.submissions[0].answers[1].process = "我用了" + COMPARE["quote"]
    batch = validate(m01, packet)
    plan = plan_run(batch, load_policy())
    result = decide(point(batch), ReplayGateway([COMPARE, PROPOSE]), Budget(plan))
    assert result.stop == "accepted"
    assert result.candidate.evidence.start == 3


def test_longer_alphanumeric_words_do_not_match_identifiers(m01, packet):
    from app.domain.imports import validate

    m01.submitted[1].sub_id = packet.submissions[1].sub_id = "T7701"
    prefix = "XT7701，T77012，"
    packet.submissions[0].answers[1].process = prefix + COMPARE["quote"]
    batch = validate(m01, packet)
    gateway = ReplayGateway([dict(action="defer", reason="uncertain")])
    result = decide(point(batch), gateway, Budget(plan_run(batch, load_policy())))
    assert (result.stop, gateway.calls) == ("model_deferred", 1)


def test_permission_loss_after_first_request_discards_answer(batch):
    allowed = True

    class Revoked(ReplayGateway):
        def plan(self, view, *, timeout):
            nonlocal allowed
            allowed = False
            return super().plan(view, timeout=timeout)

    gateway = Revoked([COMPARE, PROPOSE])
    result = decide(point(batch), gateway, Budget(authorized=lambda: allowed))
    assert result.stop == "not_authorized" and result.comparisons == 0 and gateway.calls == 1


def test_terminal_point_cannot_be_resumed_with_a_new_script(batch):
    ctx, budget = point(batch), Budget()
    result = decide(ctx, ReplayGateway([COMPARE, PROPOSE]), budget)
    assert result.stop == "accepted"
    gateway = ReplayGateway([COMPARE])
    with pytest.raises(ToolDenied, match="budget_denied"):
        decide(ctx, gateway, budget)
    assert budget.used == 2 and gateway.calls == 0


def test_tool_event_cannot_replace_the_terminal_event(batch):
    from app.agent.diagnosis import _digest

    ctx = point(batch)
    result = decide(ctx, ReplayGateway([COMPARE]), Budget(used=59))
    result.trace["events"].pop()
    del result.trace["digest"]
    result.trace["digest"] = _digest(dict(scope=ctx.scope.model_dump(), trace=result.trace))
    with pytest.raises(ScoreFault):
        checked_trace(ctx, result)


def test_no_tool_budget_and_private_value_are_checked_before_transport(batch):
    ctx = point(batch)
    budget = Budget(replace(plan_run(batch, ctx.policy), method_limit=0))
    gateway = ReplayGateway([COMPARE, PROPOSE])
    assert decide(ctx, gateway, budget).stop == "budget_exhausted"
    private = replace(point(batch), answer=replace(ctx.answer, raw_value="13912345678"))
    assert decide(private, gateway, Budget()).stop == "not_authorized"
    assert gateway.calls == 0


@pytest.mark.parametrize("fault", ["private", "wrong_skip", "missing_observation"])
def test_signed_but_invalid_event_stream_cannot_be_exposed(batch, fault):
    ctx = point(batch)
    trace = Trace(ctx, "replay")
    if fault == "wrong_skip":
        result = trace.finish("full_mark")
    else:
        trace.record("program", "diagnose_rule", "miss")
        if fault == "private":
            trace.record("model", "plan", "timeout", raw_response="private")
            result = trace.finish("timeout")
        else:
            trace.record("model", "withdraw", "not_adopted")
            result = trace.finish("model_withdrew")
    with pytest.raises(ScoreFault):
        checked_trace(ctx, result)


def test_whole_replay_stops_at_sixty_and_still_checks_the_last_equation(m01, packet):
    from app.agent.diagnosis import freeze_policy, frozen_policy
    from app.agent.replay import freeze_replay, replay_plan, run_replay, teacher_replay
    from app.domain.imports import validate
    from app.domain.report import summarize, verify_scores

    # 31 eligible method questions, followed by one different submission with a rule hit.
    for i in range(4, 34):
        ids = dict(sub_id=f"B{i}", student_code=f"S{i}")
        m01.roster.append(ids["student_code"])
        m01.submitted.insert(1, m01.submitted[0].model_copy(update=ids))
        packet.submissions.append(packet.submissions[0].model_copy(update=ids, deep=True))
    packet.submissions.reverse()
    batch = validate(m01, packet)
    marks = score(batch)
    reports = summarize(batch, marks)
    job = SimpleNamespace(snap_id=101, run_id=201, total=len(marks), plan={"total": len(marks)},
                          versions=dict(rule="numeric-v1", scoring="numeric-v1", report="coverage-v1"))
    policy = freeze_policy(job.plan, job.versions)
    freeze_replay(batch, policy, job.plan, job.versions)
    assert len(replay_plan(job, batch, frozen_policy(job)).eligible) == 31
    assert job.plan["model_calls"] == 60
    results = run_replay(job, batch, marks, authorized=lambda: True)
    assert sum(r.trace["model_calls"] for r in results.values()) == 60
    assert sum(r.comparisons for r in results.values()) == 30
    assert sum(r.stop == "accepted" for r in results.values()) == 30
    assert results["B4", "Q2"].stop == "budget_exhausted"
    assert results["B02", "Q1"].stop == "rule_hit"
    for mark in marks:
        teacher_replay(job, batch, mark, results[mark.key], policy)
    verify_scores(batch, marks, reports)


@pytest.mark.parametrize("code", ["T-77", "T_77", "T/7701", "T:7701", "T#7701", "小组7701"])
@pytest.mark.parametrize("following", [", ", " 5, ", "-5, ", "_5, "])
def test_separated_roster_identifier_is_still_private(m01, packet, code, following):
    from app.domain.imports import validate

    m01.submitted[1].sub_id = packet.submissions[1].sub_id = code
    packet.submissions[0].answers[1].process = code + following + COMPARE["quote"]
    batch = validate(m01, packet)
    plan = plan_run(batch, load_policy())
    model = ReplayGateway([COMPARE])
    assert decide(point(batch), model, Budget(plan)).stop == "not_authorized"
    assert not plan.eligible and model.calls == 0


def test_rebound_replay_denial_has_a_verifiable_trace(batch):
    budget = Budget()
    assert decide(point(batch), ReplayGateway([COMPARE, PROPOSE]), budget).stop == "accepted"
    ctx = point(batch)
    second = decide(ctx, ReplayGateway([COMPARE]), budget)
    assert second.stop == "budget_denied"
    assert checked_trace(ctx, second)["model_calls"] == 0


def test_number_continuation_stops_before_review_and_old_trace_is_still_readable(m01, packet):
    from app.domain.imports import validate

    packet.submissions[0].answers[1].process = COMPARE["quote"] + "万"
    batch = validate(m01, packet)
    ctx = point(batch)
    model = ReplayGateway([COMPARE, PROPOSE])
    result = decide(ctx, model, Budget())
    assert (result.stop, model.calls, result.comparisons) == ("no_match", 1, 1)
    assert result.score == 0 and result.candidate is None
    assert checked_trace(ctx, result)["stop"] == "no_match"

    legacy = replace(point(batch), controller_version="bounded-v1")
    old = decide(legacy, ReplayGateway([COMPARE, PROPOSE]), Budget())
    assert old.stop == "context_conflict" and old.trace["model_calls"] == 2
    assert checked_trace(legacy, old)["stop"] == "context_conflict"
    with pytest.raises(ScoreFault):
        checked_trace(ctx, old)
