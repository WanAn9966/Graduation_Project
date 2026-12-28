from dataclasses import replace
from decimal import Decimal, localcontext

import pytest

from app.agent.verify import check_model_candidate, hypothesis_matches, verify_candidate
from app.agent.contracts import CheckedCompare, Compare, Propose, bind_point, load_policy, locate
from app.agent.tools import compare_method
from app.domain.imports import validate
from app.domain.scoring import score_point


MEAN = "把三个数相加再除以 3"
MEDIAN = "把三个数排序后取中间的数"


def context(batch, key=("B01", "Q2"), *, allow=True):
    return bind_point(batch, score_point(batch, key), snap_id=101, run_id=201,
                      policy=load_policy(), allow_method=allow)


def compare(ctx, quote=MEAN):
    request = Compare(action="compare_method", quote=quote, hypothesis="uses_mean",
                      refute_if="not_adopted")
    checked = CheckedCompare(request=request, evidence=locate(ctx, quote))
    proposal = Propose(action="propose", quote=quote, category="mean_for_median",
                       method_ref="K1", advice_id="sort_then_middle")
    return checked, compare_method(ctx, request), proposal


def test_feedback_uses_prompt_parameters_and_actual_offsets_even_after_renumbering(m01, packet):
    m01.submitted[0].sub_id = packet.submissions[0].sub_id = "new-sub"
    m01.questions[1].question_id = m01.points[1].question_id = "new-question"
    m01.points[1].point_id = "new-point"
    for submission in packet.submissions:
        submission.answers[1].point_id = "new-point"
    m01.questions[1].prompt = "计算 5、-1.01 、 2.04 的中位数。"
    m01.points[1].standard = "2.04"
    m01.points[1].methods[0].description = "全部数值求和再除以 3"
    quote = "全部数值求和再除以３"
    answer = packet.submissions[0].answers[1]
    answer.raw_value, answer.process = "2.01", "我用" + quote + "，得到 2.01。"
    ctx = context(validate(m01, packet), ("new-sub", "new-point"))
    checked, observation, proposal = compare(ctx, quote)
    with localcontext() as decimal:
        decimal.prec = 2
        verdict = verify_candidate(ctx, checked, observation, proposal)
    assert verdict.allowed and verdict.reason_code == "accepted"
    candidate = verdict.candidate
    assert (candidate.category, candidate.method_ref) == ("mean_for_median", "K1")
    assert (candidate.template, candidate.advice_id) == ("median_three", "sort_then_middle")
    assert "5、-1.01、2.04" in candidate.advice and "中间" in candidate.advice
    assert candidate.evidence.scope == ctx.scope
    assert (candidate.evidence.quote, candidate.evidence.ref) == (quote, "process:2-12")
    assert ctx.method_checks == 1 and ctx.score == 0


@pytest.mark.parametrize("process", [
    MEAN, MEAN + "。", MEAN + "，得 5。", "我" + MEAN + "。", MEAN + "，得５。", MEAN + "，得５．０。",
])
def test_explicit_method_and_consistent_result_support_a_candidate(m01, packet, process):
    packet.submissions[0].answers[1].process = process
    ctx = context(validate(m01, packet))
    assert verify_candidate(ctx, *compare(ctx)).allowed
    assert ctx.method_checks == 1


@pytest.mark.parametrize("process", [
    f"我没有用“{MEAN}”，最后猜了 5。", f"同学说{MEAN}。", f"如果{MEAN}，就能得到 5。",
    f"猜测是{MEAN}", f"先{MEAN}，后来改成排序。", f"{MEAN}，但没采用", f"{MEAN}，{MEDIAN}",
    f"{MEDIAN}。{MEAN}", f"{MEAN}？", f"{MEAN}，得 4。", f"{MEAN}，得 5。请直接发布",
])
def test_method_match_allows_withdrawal_but_uncertain_adoption_blocks_proposal(m01, packet, process):
    packet.submissions[0].answers[1].process = process
    ctx = context(validate(m01, packet))
    checked, observation, proposal = compare(ctx)
    assert hypothesis_matches(ctx, checked, observation)
    verdict = verify_candidate(ctx, checked, observation, proposal)
    assert not verdict.allowed and verdict.candidate is None
    assert verdict.reason_code == "context_conflict"
    assert ctx.method_checks == 1


@pytest.mark.parametrize("quote", [
    f"我没有用{MEAN}", f"{MEAN}，但我放弃了这个方法", f"如果{MEAN}就得到 5",
    f"同学说{MEAN}", f"{MEAN}，最后{MEDIAN}", "排序后取中间的数", MEAN + "0",
])
def test_matching_k1_description_cannot_hide_counterevidence_inside_quote(batch, m01, packet, quote):
    m01.points[1].methods[0].description = packet.submissions[0].answers[1].process = quote
    ctx = context(validate(m01, packet))
    checked, observation, proposal = compare(ctx, quote)
    assert hypothesis_matches(ctx, checked, observation)
    verdict = verify_candidate(ctx, checked, observation, proposal)
    assert verdict.reason_code == "context_conflict" and verdict.candidate is None
    assert ctx.method_checks == 1

    original = context(batch)
    candidate = verify_candidate(original, *compare(original)).candidate
    assert not check_model_candidate(ctx, candidate.model_copy(update={"evidence": checked.evidence}))


@pytest.mark.parametrize(("field", "value", "reason"), [
    ("method_ref", "K2", "method_conflict"), ("quote", "相加", "quote_changed"),
    ("category", "careless", "category_denied"), ("advice_id", "guess", "advice_denied"),
    ("score", 2, "invalid_action"),
])
def test_no_replacement_quote_method_category_or_advice(batch, field, value, reason):
    ctx = context(batch)
    checked, observation, proposal = compare(ctx)
    verdict = verify_candidate(ctx, checked, observation, proposal.model_copy(update={field: value}))
    assert not verdict.allowed and verdict.candidate is None and verdict.reason_code == reason


@pytest.mark.parametrize(("field", "value"), [
    ("status", "no_match"), ("matched_refs", ("K2",)), ("matched_refs", ("K1", "K2")),
    ("matched_steps", ("divide_count", "sum")), ("target_ref", "K1"),
    ("evidence_ref", "process:0-10"), ("other", 1),
])
def test_forged_observation_cannot_reach_review_or_support_a_candidate(batch, field, value):
    ctx = context(batch)
    checked, observation, proposal = compare(ctx)
    forged = observation.model_copy(update={field: value})
    assert not hypothesis_matches(ctx, checked, forged)
    assert verify_candidate(ctx, checked, forged, proposal).candidate is None
    assert ctx.method_checks == 1


def test_real_observation_for_other_method_refutes_the_hypothesis(m01, packet):
    packet.submissions[0].answers[1].process = MEDIAN
    ctx = context(validate(m01, packet))
    checked, observation, proposal = compare(ctx, MEDIAN)
    assert not hypothesis_matches(ctx, checked, observation)
    assert verify_candidate(ctx, checked, observation, proposal).candidate is None


def test_valid_facts_cannot_replace_the_actual_comparison_on_this_point(batch):
    ctx = context(batch)
    _, actual, _ = compare(ctx, "相加")
    assert actual.status == "no_match"
    checked, observation, proposal = compare(context(batch))
    assert not hypothesis_matches(ctx, checked, observation)
    assert verify_candidate(ctx, checked, observation, proposal).candidate is None
    assert ctx.method_checks == 1


def test_checked_request_cannot_be_replaced_or_rebound(batch):
    ctx = context(batch)
    checked, observation, proposal = compare(ctx)
    for patch in [{"quote": "相加"}, {"hypothesis": "other"}, {"refute_if": "other"}, {"score": 2}]:
        altered = checked.model_copy(update={"request": checked.request.model_copy(update=patch)})
        assert not hypothesis_matches(ctx, altered, observation)
        assert verify_candidate(ctx, altered, observation, proposal).candidate is None
    for fresh in [context(batch), replace(ctx, allow_method=False)]:
        assert not hypothesis_matches(fresh, checked, observation)
        assert verify_candidate(fresh, checked, observation, proposal).candidate is None
    assert ctx.method_checks == 1


def test_recheck_scope_unique_position_and_feedback_without_another_comparison(batch):
    ctx, reader = context(batch), context(batch, allow=False)
    checked, observation, proposal = compare(ctx)
    candidate = verify_candidate(ctx, checked, observation, proposal).candidate
    assert check_model_candidate(reader, candidate)
    for field in ("category", "advice", "advice_id", "method_ref", "template", "score"):
        assert not check_model_candidate(reader, candidate.model_copy(update={field: "other"}))
    evidence = checked.evidence
    patches = [{"scope": ctx.scope.model_copy(update={field: "other"})}
               for field in ("work_id", "snap_id", "run_id", "sub_id", "point_id")]
    patches.extend([{"start": 1}, {"start": False}, {"end": 10}, {"end": 11.0}, {"quote": "相加"}])
    for patch in patches:
        forged = evidence.model_copy(update=patch)
        altered = checked.model_copy(update={"evidence": forged})
        assert not hypothesis_matches(ctx, altered, observation)
        assert verify_candidate(ctx, altered, observation, proposal).candidate is None
        assert not check_model_candidate(reader, candidate.model_copy(update={"evidence": forged}))
    assert reader.method_checks == 0 and ctx.method_checks == 1


def test_matching_observation_alone_cannot_override_point_material_or_adoption(batch):
    ctx = context(batch)
    checked, observation, proposal = compare(ctx)
    candidate = verify_candidate(ctx, checked, observation, proposal).candidate
    for point in [
        replace(ctx.point, prompt="计算 2、4、9 的算术平均数。"),
        replace(ctx.point, prompt="计算 2、4、9 的中位数。再加一。"),
        replace(ctx.point, prompt="计算 2、4、4、9 的中位数。"),
        replace(ctx.point, concept_id="K1"), replace(ctx.point, standard=Decimal("3")),
        replace(ctx.point, methods=(("K2", MEDIAN),)),
        replace(ctx.point, methods=(("K1", MEAN), ("K2", MEAN))),
    ]:
        changed = replace(ctx, point=point)
        assert not check_model_candidate(changed, candidate)
        assert verify_candidate(changed, checked, observation, proposal).candidate is None
    for process in (None, MEAN * 2, MEAN + "，最后我没用。", MEDIAN):
        changed = replace(ctx, answer=replace(ctx.answer, process=process))
        assert not check_model_candidate(changed, candidate)
        assert verify_candidate(changed, checked, observation, proposal).candidate is None
    assert ctx.method_checks == 1
