"""Class and personal aggregates over one complete, keyed set of marks."""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP, localcontext

from .imports import ValidBatch, sum_precision
from .scoring import InitialMark, numeric_basis


class ScoreFault(ValueError):
    """Results cannot be used to create a draft."""


@dataclass(frozen=True, slots=True)
class Metrics:
    earned: Decimal
    max_score: Decimal
    answered_max: Decimal
    lost: Decimal
    blank_max: Decimal
    people_coverage: tuple[int, int]
    point_coverage: tuple[int, int]
    rate: Decimal | None


@dataclass(frozen=True, slots=True)
class Report(Metrics):
    by_concept: dict[str, Metrics]


@dataclass(frozen=True, slots=True)
class ReportSet(Report):
    # Keyed by submission, not by a mutable student display name.
    by_student: dict[str, Report]


def _percentage(value: Decimal, total: Decimal) -> Decimal | None:
    if not total:
        return None
    with localcontext() as ctx:
        # Keep enough guard digits for ratios on either side of a rounding boundary.
        ctx.prec = 2 * sum_precision([value, total]) + 6
        return (value * 100 / total).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def _metrics(batch: ValidBatch, marks: list[InitialMark]) -> dict:
    earned = maximum = answered_max = Decimal(0)
    submitted, answered = set(), set()
    count = 0
    for mark in marks:
        limit = batch.points[mark.point_id].max_score
        submitted.add(mark.sub_id)
        maximum += limit
        if batch.answers[mark.key].status == "answered":
            answered.add(mark.sub_id)
            answered_max += limit
            earned += mark.score
            count += 1
    return dict(
        earned=earned, max_score=maximum, answered_max=answered_max,
        lost=answered_max - earned, blank_max=maximum - answered_max,
        people_coverage=(len(answered), len(submitted)), point_coverage=(count, len(marks)),
        rate=_percentage(earned, answered_max),
    )


def _by_concept(batch: ValidBatch, marks: list[InitialMark]) -> dict[str, Metrics]:
    groups = defaultdict(list)
    for mark in marks:
        groups[batch.points[mark.point_id].concept_id].append(mark)
    return {key: Metrics(**_metrics(batch, group)) for key, group in groups.items()}


def summarize(batch: ValidBatch, marks: list[InitialMark]) -> ReportSet:
    """Also accepts a complete teacher preview, including legitimate partial credit."""
    keys = {mark.key for mark in marks}
    if len(keys) != len(marks) or keys != batch.answers.keys():
        raise ScoreFault("存在缺失、重复或越界的评分项")
    groups = defaultdict(list)
    for m in marks:
        if not isinstance(m.score, Decimal) or not m.score.is_finite():
            raise ScoreFault(f"{m.key} 分数必须是有限十进制数")
        if not 0 <= m.score <= batch.points[m.point_id].max_score:
            raise ScoreFault(f"{m.key} 分数越界")
        if batch.answers[m.key].status == "blank" and m.score != 0:
            raise ScoreFault(f"{m.key} 未答不能给分")
        groups[m.sub_id].append(m)

    with localcontext() as ctx:
        ctx.prec = sum_precision([m.score for m in marks] + [p.max_score for p in batch.points.values()])
        personal = {
            sub: Report(**_metrics(batch, group), by_concept=_by_concept(batch, group))
            for sub, group in groups.items()
        }
        return ReportSet(
            **_metrics(batch, marks), by_concept=_by_concept(batch, marks), by_student=personal
        )


def verify_scores(batch: ValidBatch, marks: list[InitialMark], reports: ReportSet) -> None:
    """Gate initial results before persistence. A human override must not pass as an initial mark."""
    if reports != summarize(batch, marks):
        raise ScoreFault("统计结果与评分明细不一致")
    for m in marks:
        answer, point = batch.answers[m.key], batch.points[m.point_id]
        matches = answer.status == "answered" and Decimal(answer.raw_value) == point.standard
        basis = numeric_basis(answer.status == "blank", matches)
        if m.score != (point.max_score if matches else 0) or m.basis != basis:
            raise ScoreFault(f"{m.key} 初判或依据与原始作答不符")
    with localcontext() as ctx:
        ctx.prec = sum_precision([batch.points[m.point_id].max_score for m in marks])
        for field in ("earned", "max_score", "answered_max", "lost", "blank_max"):
            total = getattr(reports, field)
            for parts in (reports.by_concept, reports.by_student):
                if sum(getattr(row, field) for row in parts.values()) != total:
                    raise ScoreFault(f"{field} 个人、知识点与班级总计不一致")
