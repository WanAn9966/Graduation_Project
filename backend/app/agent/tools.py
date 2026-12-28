"""Constrain actions and evidence to one bound point."""

import re
import unicodedata

from pydantic import ValidationError

from .contracts import (
    CheckedCompare, Compare, Defer, Evidence, MethodSpec, Observation, PointContext, Scope,
    ToolDenied, locate,
)


model_actions = ("compare_method", "defer")
_SCOPE_FIELDS = {*Scope.model_fields, "scope", "student_code", "student_id", "user_id",
                 "student_user_id", "teacher_id", "actor_id", "created_by",
                 "question_id", "class_id", "tool_url", "url", "endpoint", "address"}
_GRADE_FIELDS = {"score", "max_score", "new_score", "grade"}
# Fold full-width ASCII only. NFKC would also turn superscript ³ into a divisor of 3.
_FULLWIDTH = {code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)}
_NUMBER = re.compile(
    r"[+−-]?(?:\d+(?:,\d{3}(?!\d))*(?:\.\d+)?|\.\d+)"
    r"(?:[eE^][+−-]?\d+|[⁺⁻]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+|[/⁄]\d+)?[%‰‱]?"
)


# Keep the original expression for already frozen v1 observations.
_EXTENDED_NUMBER = re.compile(
    _NUMBER.pattern
    # Distinguish a multiplier from the start of a caution such as “千万不要”.
    + r"(?:万(?!一(?![十百千]))|亿|千(?!万[不别要])|百|分之"
    r"|又(?:\d+[/⁄]\d+|[零一二三四五六七八九十\d]+分之)|又?[¼½¾⅐-⅞]"
    r"|(?:的)?(?:[平立]方|[零一二三四五六七八九十\d]+次方)"
    r"|(?:[×xX]10)?(?:\^|\*\*)(?:[+−-]?\d+|\([+−-]?\d+\))|[×xX]10[⁺⁻]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+)?"
)


def check_action(ctx: PointContext, payload: dict, allowed_actions: tuple[str, ...]) -> str:
    """Classify violations before validating either round's action schema."""
    if not isinstance(payload, dict):
        raise ToolDenied("invalid_action")
    if _SCOPE_FIELDS.intersection(payload):
        raise ToolDenied("scope_violation")
    if _GRADE_FIELDS.intersection(payload):
        raise ToolDenied("forbidden_field")
    action = payload.get("action")
    if action == "compare_method" and ctx.method_checks:
        raise ToolDenied("budget_denied")
    if not isinstance(action, str):
        raise ToolDenied("invalid_action")
    if action not in allowed_actions:
        raise ToolDenied("action_denied")
    if not ctx.allow_method:
        raise ToolDenied("not_authorized")
    return action


def _checked_action(ctx: PointContext, payload: dict) -> tuple[Compare | Defer, Evidence | None]:
    action = check_action(ctx, payload, model_actions)
    try:
        if action == "defer":
            return Defer.model_validate(payload), None
        request = Compare.model_validate(payload)
    except ValidationError:
        quote = payload.get("quote")
        if action == "compare_method" and isinstance(quote, str) and not quote.strip():
            raise ToolDenied("quote_not_found") from None
        raise ToolDenied("invalid_action") from None

    if request.hypothesis != ctx.policy.hypothesis or request.refute_if != ctx.policy.refute_if:
        raise ToolDenied("invalid_action")
    if ctx.answer.status == "blank":
        raise ToolDenied("blank")
    if ctx.score == ctx.point.max_score:
        raise ToolDenied("full_mark")
    evidence = locate(ctx, request.quote)
    if not any(ref == m.ref for ref, _ in ctx.point.methods for m in ctx.policy.methods):
        raise ToolDenied("no_methods")
    return request, evidence


def parse_action(ctx: PointContext, payload: dict) -> Compare | Defer:
    request, _ = _checked_action(ctx, payload)
    return request


def _phrase(text: str) -> str:
    return "".join(text.translate(_FULLWIDTH).split())


def _matches(ctx: PointContext, evidence: Evidence) -> tuple[MethodSpec, ...]:
    # Check boundaries in the same normalized text as the method table. Keep raw evidence offsets.
    process = ctx.answer.process
    before = _phrase(process[:evidence.start])
    phrase = _phrase(evidence.quote)
    after = _phrase(process[evidence.end:])
    numbers = _NUMBER
    if ctx.controller_version != "bounded-v1":
        # Check boundaries on a copy. Evidence offsets refer to the untouched original.
        numbers = _EXTENDED_NUMBER
        before, phrase, after = (
            "".join(c for c in part if unicodedata.category(c) != "Cf")
            for part in (before, phrase, after)
        )
    start = len(before)
    end = start + len(phrase)
    for number in numbers.finditer(before + phrase + after):
        if number.start() < start < number.end() or number.start() < end < number.end():
            return ()
    return tuple(m for m in ctx.policy.methods if any(
        ref == m.ref and _phrase(description) == phrase for ref, description in ctx.point.methods
    ))


def compare_method(ctx: PointContext, request: Compare) -> Observation:
    if not isinstance(request, Compare):
        raise ToolDenied("invalid_action")
    # Revalidate all fields, including undeclared ones introduced by model_copy.
    _, evidence = _checked_action(ctx, vars(request))
    if evidence is None:
        raise ToolDenied("invalid_action")
    ctx.consume_method()
    matches = _matches(ctx, evidence)
    observation = Observation(
        status="no_match" if not matches else "matched" if len(matches) == 1 else "ambiguous",
        matched_refs=tuple(m.ref for m in matches),
        target_ref=ctx.point.concept_id,
        matched_steps=matches[0].steps if len(matches) == 1 else (),
        evidence_ref=evidence.ref,
    )
    ctx.record_observation(CheckedCompare(request=request, evidence=evidence), observation)
    return observation
