"""Deterministic numeric-v1 grading. Diagnostic text is never an input to a score."""

from dataclasses import dataclass
from decimal import Decimal

from .imports import Key, ValidBatch


@dataclass(frozen=True, slots=True)
class InitialMark:
    sub_id: str
    point_id: str
    score: Decimal
    basis: str

    @property
    def key(self) -> Key:
        return self.sub_id, self.point_id


def numeric_basis(blank: bool, matched: bool) -> str:
    if blank:
        return "未作答，计零分，不进入已答得分率分母。"
    if matched:
        return "数值与标准值相等，按本项满分计。"
    return "已作答，数值与标准值不相等，按本项零分计。"


def score(batch: ValidBatch) -> list[InitialMark]:
    marks = []
    for (sub_id, point_id), answer in batch.answers.items():
        point = batch.points[point_id]
        blank = answer.status == "blank"
        matched = not blank and answer.value_num == point.standard
        earned = point.max_score if matched else Decimal(0)
        basis = numeric_basis(blank, matched)
        marks.append(InitialMark(sub_id, point_id, earned, basis))
    return marks
