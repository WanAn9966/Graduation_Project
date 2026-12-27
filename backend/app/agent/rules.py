"""Verify a complete numeric-v1 equation without evaluating student code."""

import re
from decimal import Decimal
from fractions import Fraction

from pydantic import ValidationError

from .contracts import Candidate, Evidence, PointContext, locate


_NUMBER = r"(-?[0-9]+(?:\.[0-9]+)?)"


def _mean_evidence(ctx: PointContext) -> Evidence | None:
    rule, point, answer = ctx.policy.mean, ctx.point, ctx.answer
    if (point.concept_id != rule.target_ref or answer.status != "answered"
            or answer.process is None or ctx.score != 0 or answer.value_num == point.standard):
        return None

    operands = [_NUMBER] * rule.count
    numbers = rf"\s*{re.escape(rule.separator)}\s*".join(operands)
    prompt = re.fullmatch(
        rf"\s*{re.escape(rule.prompt_prefix)}\s*{numbers}\s*{re.escape(rule.prompt_suffix)}\s*",
        point.prompt,
    )
    terms = r"\s*[+＋]\s*".join(operands)
    equation = re.fullmatch(
        rf"\s*[(（]\s*{terms}\s*[)）]\s*[/÷]\s*{rule.count}\s*[=＝]\s*{_NUMBER}\s*",
        answer.process,
    )
    if prompt is None or equation is None:
        return None

    # Bound exact arithmetic on untrusted numbers without limiting the grading path.
    tokens = (*prompt.groups(), *equation.groups(), point.standard_raw, answer.raw_value)
    if any(len(token) > 128 for token in tokens):
        return None
    values = list(map(Decimal, prompt.groups()))
    *left, right = map(Decimal, equation.groups())
    if left != values or right != answer.value_num:
        return None
    if sum(map(Fraction, values)) / rule.count != Fraction(point.standard):
        return None
    return locate(ctx, answer.process)


def diagnose_rule(ctx: PointContext) -> Candidate | None:
    evidence = _mean_evidence(ctx)
    if evidence is None:
        return None
    rule = ctx.policy.mean
    return Candidate(category=rule.category, template=rule.template, advice_id=rule.advice_id,
                     advice=rule.advice, evidence=evidence)


def check_rule_candidate(ctx: PointContext, candidate: Candidate) -> bool:
    if not isinstance(candidate, Candidate):
        return False
    try:
        Candidate.model_validate(candidate)
    except ValidationError:
        return False
    rule = ctx.policy.mean
    return (
        candidate.category == rule.category
        and candidate.template == rule.template
        and candidate.advice_id == rule.advice_id
        and candidate.advice == rule.advice
        and isinstance(candidate.evidence, Evidence)
        and candidate.evidence == _mean_evidence(ctx)
    )
