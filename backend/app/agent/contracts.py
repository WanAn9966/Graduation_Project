"""Read-only point inputs, local policy, and evidence protocol for numeric-v1."""

from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator

from ..domain.imports import Criterion, Id, Response, Text, ValidBatch, decode_record
from ..domain.scoring import InitialMark


class ToolDenied(ValueError):
    """A reason code only. Neither the untrusted request nor the answer is logged."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class _Contract(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid", revalidate_instances="always")


class MeanTemplate(_Contract):
    template: Literal["mean_three"]
    target_ref: Id
    count: Literal[3]
    prompt_prefix: Text
    separator: Text
    prompt_suffix: Text
    category: Literal["calculation_mismatch"]
    advice_id: Literal["recheck_mean"]
    advice: Text


class MethodSpec(_Contract):
    ref: Id
    steps: tuple[Id, ...]

    @field_validator("steps", mode="before")
    @classmethod
    def freeze_steps(cls, items):
        return tuple(items) if isinstance(items, list) else items


class Policy(_Contract):
    version: Literal["numeric-diagnosis-v1"]
    rule_version: Literal["numeric-v1"]
    mean: MeanTemplate
    methods: tuple[MethodSpec, ...]
    hypothesis: Id
    refute_if: Id

    @field_validator("methods", mode="before")
    @classmethod
    def freeze_methods(cls, items):
        return tuple(items) if isinstance(items, list) else items

    @field_validator("methods")
    @classmethod
    def check_methods(cls, methods):
        if len({m.ref for m in methods}) != len(methods) or not all(m.steps for m in methods):
            raise ValueError("方法引用重复或步骤为空")
        return methods


def load_policy() -> Policy:
    path = Path(__file__).resolve().parents[1] / "policies" / "numeric-v1.json"
    return decode_record(path.read_text(encoding="utf-8"), Policy)


class Scope(_Contract):
    work_id: Id
    snap_id: Id
    run_id: Id
    sub_id: Id
    point_id: Id


class Evidence(_Contract):
    scope: Scope
    field: Literal["process"]
    start: int
    end: int
    quote: Text

    @property
    def ref(self) -> str:
        return f"{self.field}:{self.start}-{self.end}"


class Candidate(_Contract):
    category: Literal["calculation_mismatch"]
    advice_id: Literal["recheck_mean"]
    advice: Text
    template: Literal["mean_three"]
    evidence: Evidence


class Compare(_Contract):
    action: Literal["compare_method"]
    quote: Text
    hypothesis: Id
    refute_if: Id


class Defer(_Contract):
    action: Literal["defer"]
    reason: Literal["uncertain"]


class Observation(_Contract):
    status: Literal["matched", "no_match", "ambiguous"]
    matched_refs: tuple[str, ...]
    target_ref: Id
    matched_steps: tuple[str, ...]
    evidence_ref: Id


@dataclass(slots=True)
class _Budget:
    used: bool = False


@dataclass(frozen=True, slots=True)
class PointContext:
    scope: Scope
    rule_version: str
    point: Criterion
    answer: Response
    score: Decimal
    policy: Policy
    allow_method: bool
    _budget: _Budget = field(default_factory=_Budget, repr=False, compare=False)

    @property
    def method_checks(self) -> int:
        return int(self._budget.used)

    def consume_method(self) -> None:
        if self.allow_method is not True:
            raise ToolDenied("not_authorized")
        if self._budget.used:
            raise ToolDenied("budget_denied")
        self._budget.used = True


def bind_point(batch: ValidBatch, mark: InitialMark, *, snap_id: int, run_id: int,
               policy: Policy, allow_method: bool) -> PointContext:
    """Only the authorized worker binds a verified mark. No selector comes from the model."""
    if (type(snap_id) is not int or snap_id <= 0 or type(run_id) is not int or run_id <= 0
            or type(allow_method) is not bool or mark.key not in batch.answers
            or batch.rule_version != policy.rule_version):
        raise ToolDenied("scope_violation")
    scope = Scope(work_id=batch.work_id, snap_id=str(snap_id), run_id=str(run_id),
                  sub_id=mark.sub_id, point_id=mark.point_id)
    return PointContext(scope, batch.rule_version, batch.points[mark.point_id],
                        batch.answers[mark.key], mark.score, policy, allow_method)


def locate(ctx: PointContext, quote: str) -> Evidence:
    process = ctx.answer.process
    if process is None:
        raise ToolDenied("no_process")
    if not isinstance(quote, str) or not quote.strip():
        raise ToolDenied("quote_not_found")
    start = process.find(quote)
    if start < 0:
        raise ToolDenied("quote_not_found")
    if process.find(quote, start + 1) >= 0:
        raise ToolDenied("quote_ambiguous")
    return Evidence(scope=ctx.scope, field="process", start=start, end=start + len(quote), quote=quote)
