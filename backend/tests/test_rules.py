from decimal import localcontext

import pytest

from app.agent.contracts import Candidate, bind_point, load_policy
from app.agent.rules import check_rule_candidate, diagnose_rule
from app.domain.imports import validate
from app.domain.scoring import score_point


def context(batch, key=("B02", "Q1")):
    return bind_point(batch, score_point(batch, key), snap_id=101, run_id=201,
                      policy=load_policy(), allow_method=False)


def test_only_the_checked_equation_supports_a_candidate(batch):
    ctx = context(batch)
    candidate = diagnose_rule(ctx)
    assert candidate is not None
    assert candidate.category == "calculation_mismatch"
    assert candidate.template == "mean_three"
    assert candidate.advice_id == "recheck_mean"
    assert candidate.advice == ctx.policy.mean.advice
    evidence = candidate.evidence
    assert evidence.scope == ctx.scope
    assert evidence.quote == "(2+4+9)÷3=4"
    assert evidence.ref == "process:0-11"
    assert check_rule_candidate(ctx, candidate)
    assert ctx.score == 0
    assert ctx.method_checks == 0


def test_new_ids_and_numbers_keep_original_quote_and_exact_arithmetic(m01, packet):
    m01.submitted[1].sub_id = packet.submissions[1].sub_id = "new-sub"
    m01.questions[0].question_id = m01.points[0].question_id = "new-question"
    m01.points[0].point_id = "new-point"
    for submission in packet.submissions:
        submission.answers[0].point_id = "new-point"
    m01.questions[0].prompt = "计算 -1.01 、2.04、 5 的算术平均数。"
    m01.points[0].standard = "2.01"
    answer = packet.submissions[1].answers[0]
    answer.raw_value = "2.00"
    answer.process = "  （ -1.01 ＋ 2.04 + 5 ） / 3 ＝ 2 "
    ctx = context(validate(m01, packet), ("new-sub", "new-point"))
    with localcontext() as decimal:
        decimal.prec = 2
        candidate = diagnose_rule(ctx)
        assert candidate is not None
        assert check_rule_candidate(ctx, candidate)
    evidence = candidate.evidence
    assert evidence.quote == answer.process[evidence.start:evidence.end] == answer.process
    assert (evidence.scope.sub_id, evidence.scope.point_id) == ("new-sub", "new-point")


@pytest.mark.parametrize("process", [
    None, "我没有用(2+4+9)÷3=4", "(2+4+9)÷3=4，后改为5", "(2+4+9)÷3=4\n(2+4+9)÷3=4",
    "(2+4+9)÷3=4; print(4)", "2+4+9÷3=4", "(2+4+9)÷2=4", "(2+4+9)÷3=5",
    "(4+2+9)÷3=4", "(1+5+9)÷3=4", "(0 2+4+9)÷3=4", "(2+4+9)÷3=0 4",
    "(2+4+9)÷3=4.00000000000000000000000000001",
    pytest.param(f"(2+4+9)÷3={'0' * 10000}4", id="oversized-right-side"),
])
def test_unsupported_or_inconsistent_process_has_no_candidate(m01, packet, process):
    packet.submissions[1].answers[0].process = process
    assert diagnose_rule(context(validate(m01, packet))) is None


@pytest.mark.parametrize("prompt", [
    "不要计算 2、4、9 的算术平均数。", "计算 2、4、9 的算术平均数。再减一。",
    "计算 2、4、9 的中位数。", "计算 0 2、4、9 的算术平均数。", "计算 1、5、9 的算术平均数。",
])
def test_entire_prompt_must_agree_with_equation(m01, packet, prompt):
    m01.questions[0].prompt = prompt
    assert diagnose_rule(context(validate(m01, packet))) is None


@pytest.mark.parametrize("change", ["blank", "correct", "target", "standard"])
def test_ineligible_or_inconsistent_material_cannot_support_old_candidate(m01, packet, change):
    candidate = diagnose_rule(context(validate(m01, packet)))
    assert candidate is not None
    answer = packet.submissions[1].answers[0]
    if change == "blank":
        answer.status, answer.raw_value, answer.process = "blank", None, None
    elif change == "correct":
        answer.raw_value, answer.process = "5", "(2+4+9)÷3=5"
    elif change == "target":
        m01.points[0].concept_id = "K2"
    else:
        m01.points[0].standard = "5.00000000000000000000000000001"
    ctx = context(validate(m01, packet))
    assert diagnose_rule(ctx) is None
    assert not check_rule_candidate(ctx, candidate)
    assert not check_rule_candidate(ctx, candidate.model_copy(update={"evidence": None}))


def test_candidate_must_match_current_scope_location_and_approved_feedback(batch):
    ctx = context(batch)
    candidate = diagnose_rule(ctx)
    assert candidate is not None
    for field in ("template", "category", "advice", "advice_id"):
        assert not check_rule_candidate(ctx, candidate.model_copy(update={field: "unapproved"}))
    evidence = candidate.evidence
    for field in ("work_id", "snap_id", "run_id", "sub_id", "point_id"):
        other = ctx.scope.model_copy(update={field: "other"})
        forged = evidence.model_copy(update={"scope": other})
        assert not check_rule_candidate(ctx, candidate.model_copy(update={"evidence": forged}))
    for field, value in (("field", "prompt"), ("start", 1), ("end", 10), ("quote", "2+4+9")):
        forged = evidence.model_copy(update={field: value})
        assert not check_rule_candidate(ctx, candidate.model_copy(update={"evidence": forged}))


@pytest.mark.parametrize("field, value", [("end", 11.0), ("start", False), ("score", 2)])
def test_evidence_must_pass_strict_validation_even_when_values_compare_equal(batch, field, value):
    ctx = context(batch)
    candidate = diagnose_rule(ctx)
    forged = candidate.evidence.model_copy(update={field: value})
    assert not check_rule_candidate(ctx, candidate.model_copy(update={"evidence": forged}))


def test_malformed_candidates_are_rejected_without_raising(batch):
    ctx = context(batch)
    assert not check_rule_candidate(ctx, Candidate.model_construct(category="calculation_mismatch"))
    candidate = diagnose_rule(ctx)
    assert not check_rule_candidate(ctx, candidate.model_copy(update={"score": 2}))
    untyped = candidate.model_copy(update={"evidence": candidate.evidence.model_dump()})
    assert not check_rule_candidate(ctx, untyped)
    scope = ctx.scope.model_copy(update={"score": 2})
    forged = candidate.evidence.model_copy(update={"scope": scope})
    assert not check_rule_candidate(ctx, candidate.model_copy(update={"evidence": forged}))
