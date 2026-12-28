"""Independently check a proposed diagnosis against the bound numeric-v1 point."""

import re
from decimal import Decimal
from fractions import Fraction

from pydantic import ValidationError

from .contracts import (
    CheckedCompare, Evidence, MethodSpec, ModelCandidate, Observation, PointContext, Propose,
    ToolDenied, Verdict, locate,
)
from .tools import _FULLWIDTH, _matches, _phrase


VERIFY_VERSION = "median-verifier-v1"
_MEAN = MethodSpec(ref="K1", steps=("sum", "divide_count"))
_MEAN_PHRASES = {"把三个数相加再除以3", "全部数值求和再除以3"}
_NUMBER = r"([+-]?[0-9]{1,128}(?:\.[0-9]{1,128})?)"
_PROMPT = re.compile(rf"计算\s*{_NUMBER}\s*、\s*{_NUMBER}\s*、\s*{_NUMBER}\s*的中位数。")
_RESULT = re.compile(rf"[,，]?\s*(?:得(?:到)?|算得|结果[为是]|答案[为是])\s*{_NUMBER}\s*[。.]?")
_ADOPTION = {"", "我", "我用", "我用了", "我使用", "我使用了", "我采用", "我采用了", "我的方法是"}


def _valid(value, contract) -> bool:
    # model_copy and model_construct bypass validation, including for nested evidence.
    try:
        return isinstance(value, contract) and contract.model_validate(value) == value
    except ValidationError:
        return False


def _mean_evidence(ctx: PointContext, evidence: Evidence) -> bool:
    if (ctx.rule_version != ctx.policy.rule_version or ctx.point.concept_id != "K2"
            or ctx.policy.hypothesis != "uses_mean" or ctx.policy.refute_if != "not_adopted"
            or ctx.answer.status != "answered" or ctx.score != 0):
        return False
    try:
        original = locate(ctx, evidence.quote)
    except ToolDenied:
        return False
    return evidence == original and _matches(ctx, original) == (_MEAN,)


def hypothesis_matches(ctx: PointContext, checked_compare: CheckedCompare,
                       observation: Observation) -> bool:
    """Only facts gate review. Even an explicit denial must allow the model to withdraw."""
    if (ctx.allow_method is not True or ctx.method_checks != 1
            or not _valid(checked_compare, CheckedCompare) or not _valid(observation, Observation)
            or checked_compare != ctx.checked_compare or observation != ctx.observation):
        return False
    request, evidence = checked_compare.request, checked_compare.evidence
    return (
        request.quote == evidence.quote
        and request.hypothesis == ctx.policy.hypothesis
        and request.refute_if == ctx.policy.refute_if
        and _mean_evidence(ctx, evidence)
        and observation == Observation(status="matched", matched_refs=(_MEAN.ref,),
                                       matched_steps=_MEAN.steps, target_ref=ctx.point.concept_id,
                                       evidence_ref=evidence.ref)
    )


def is_mean_phrase(quote: str) -> bool:
    # A K1 label cannot authorize a negation or a different method inside the quote.
    return _phrase(quote) in _MEAN_PHRASES


def _candidate(ctx: PointContext, evidence: Evidence) -> ModelCandidate | None:
    if not is_mean_phrase(evidence.quote):
        return None
    process = ctx.answer.process
    if process[:evidence.start].strip() not in _ADOPTION:
        return None
    suffix = process[evidence.end:].strip()
    if ctx.controller_version != "bounded-v1":
        suffix = suffix.translate(_FULLWIDTH)
    if suffix not in ("", "。", "."):
        result = _RESULT.fullmatch(suffix)
        if result is None or Decimal(result[1]) != ctx.answer.value_num:
            return None

    prompt = _PROMPT.fullmatch(ctx.point.prompt.strip())
    if prompt is None or len(ctx.answer.raw_value) > 128:
        return None
    numbers = sorted(map(Decimal, prompt.groups()))
    if (numbers[1] != ctx.point.standard or ctx.answer.value_num == ctx.point.standard
            or sum(map(Fraction, numbers)) / 3 != Fraction(ctx.answer.value_num)):
        return None
    values = "、".join(prompt.groups())
    return ModelCandidate(category="mean_for_median", template="median_three", method_ref=_MEAN.ref,
                          advice_id="sort_then_middle", evidence=evidence,
                          advice=f"请把 {values} 从小到大排序，再取中间的数。")


def _reject(reason: str) -> Verdict:
    return Verdict(allowed=False, reason_code=reason, candidate=None)


def verify_candidate(ctx: PointContext, checked_compare: CheckedCompare, observation: Observation,
                     proposal: Propose) -> Verdict:
    if not hypothesis_matches(ctx, checked_compare, observation):
        return _reject("hypothesis_conflict")
    if not _valid(proposal, Propose):
        return _reject("invalid_action")
    if proposal.quote != checked_compare.request.quote:
        return _reject("quote_changed")
    if proposal.method_ref != _MEAN.ref:
        return _reject("method_conflict")
    if proposal.category != "mean_for_median":
        return _reject("category_denied")
    if proposal.advice_id != "sort_then_middle":
        return _reject("advice_denied")
    candidate = _candidate(ctx, checked_compare.evidence)
    if candidate is None:
        return _reject("context_conflict")
    return Verdict(allowed=True, reason_code="accepted", candidate=candidate)


def check_model_candidate(ctx: PointContext, candidate: ModelCandidate) -> bool:
    """Rebuild stored feedback from the snapshot without running the tool again."""
    return (_valid(candidate, ModelCandidate) and _mean_evidence(ctx, candidate.evidence)
            and candidate == _candidate(ctx, candidate.evidence))
