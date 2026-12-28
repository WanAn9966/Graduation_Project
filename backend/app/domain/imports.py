"""Decode the mock-1 exchange format without silently replacing duplicate fields."""

import json
import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, localcontext
from types import MappingProxyType
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints, ValidationError


Key = tuple[str, str]
_invalid_text = re.compile(r"[\x00\ud800-\udfff]")


def _storable(value: str) -> str:
    if _invalid_text.search(value):
        raise ValueError("字段含不可存储的字符")
    return value


StoredStr = Annotated[str, AfterValidator(_storable)]
Id = Annotated[StoredStr, StringConstraints(pattern=r"^\S+$")]
Text = Annotated[StoredStr, StringConstraints(pattern=r"\S")]


class ImportFault(ValueError):
    """The entire batch is invalid. Never include the answer or prompt in errors."""

    def __init__(self, message: str, *, missing=(), duplicates=()):
        super().__init__(message)
        self.missing = frozenset(missing)
        self.duplicates = frozenset(duplicates)


class _Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Binding(_Record):
    sub_id: Id
    student_code: Id


class Question(_Record):
    question_id: Id
    kind: Literal["numeric"]
    prompt: Text
    max_score: StoredStr


class Method(_Record):
    concept_id: Id
    description: Text


class Point(_Record):
    point_id: Id
    question_id: Id
    concept_id: Id
    standard: StoredStr
    max_score: StoredStr
    methods: list[Method] | None = None
    practice_template: Literal["mean_median_three_v1"] | None = None


class Answer(_Record):
    point_id: Id
    status: Literal["answered", "blank"]
    raw_value: StoredStr | None = None
    process: StoredStr | None = None


class Submission(Binding):
    answers: list[Answer]


class _Envelope(_Record):
    schema_version: Literal["mock-1"]
    work_id: Id
    manifest_id: Id
    source: Text


class Manifest(_Envelope):
    purpose: Text
    class_id: Id
    course_code: Id
    title: Text
    rule_version: Literal["numeric-v1"]
    roster_complete: bool
    submissions_complete: bool
    roster: list[Id]
    submitted: list[Binding]
    concepts: dict[Id, Text]
    questions: list[Question]
    points: list[Point]


class Packet(_Envelope):
    submissions: list[Submission]


class ImportCommand(_Record):
    request_id: Annotated[Id, StringConstraints(max_length=128)]
    packet: Packet


class _ObjectPairs(list):
    """Keep JSON objects distinct from arrays until their full path is known."""


class _NonFinite(str):
    """Defer rejection until the reader can identify the offending field."""


def _unpack(value, path):
    if isinstance(value, _NonFinite):
        raise ImportFault(f"{path} 不是有限数字：{value}")
    if isinstance(value, _ObjectPairs):
        result = {}
        for key, child in value:
            if _invalid_text.search(key):
                raise ImportFault(f"{path} 的 JSON 字段名含不可存储的字符")
            if key in result:
                raise ImportFault(f"JSON 字段重复：{path}.{key}")
            result[key] = _unpack(child, f"{path}.{key}")
        return result
    if isinstance(value, list):
        return [_unpack(child, f"{path}[{i}]") for i, child in enumerate(value)]
    return value


def decode_record[T: BaseModel](text: str, schema: type[T]) -> T:
    try:
        raw = json.loads(text, object_pairs_hook=_ObjectPairs, parse_constant=_NonFinite)
        data = _unpack(raw, "$")
    except json.JSONDecodeError as exc:
        raise ImportFault(f"JSON 语法错误，第 {exc.lineno} 行第 {exc.colno} 列") from exc
    except ImportFault:
        raise
    except (RecursionError, ValueError):
        raise ImportFault("JSON 数值或嵌套超出可解析范围") from None
    try:
        return schema.model_validate(data)
    except ValidationError as exc:
        errors = []
        for problem in exc.errors(include_input=False, include_url=False):
            field = ".".join(map(str, problem["loc"]))
            errors.append(f"{schema.__name__}.{field} ({problem['type']})")
        raise ImportFault("字段错误：" + ", ".join(errors)) from None


def parse_manifest(text: str) -> Manifest:
    return decode_record(text, Manifest)


def parse_packet(text: str) -> Packet:
    return decode_record(text, Packet)


def parse_command(text: str) -> ImportCommand:
    return decode_record(text, ImportCommand)


@dataclass(frozen=True, slots=True)
class Criterion:
    question_id: str
    concept_id: str
    prompt: str
    standard: Decimal
    max_score: Decimal
    methods: tuple[tuple[str, str], ...]
    standard_raw: str
    max_score_raw: str
    question_max_raw: str


@dataclass(frozen=True, slots=True)
class Response:
    status: Literal["answered", "blank"]
    raw_value: str | None
    value_num: Decimal | None
    process: str | None


@dataclass(frozen=True, slots=True)
class ValidBatch:
    work_id: str
    class_id: str
    manifest_id: str
    rule_version: str
    check_level: Literal["independent", "internal"]
    unsubmitted: int | None
    students: Mapping[str, str]
    points: Mapping[str, Criterion]
    answers: Mapping[Key, Response]


def _decimal(raw: str, path: str, *, positive: bool = False) -> Decimal:
    if not re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?", raw):
        raise ImportFault(f"{path} 需要普通十进制字符串")
    value = Decimal(raw)
    if positive and value <= 0:
        raise ImportFault(f"{path} 满分必须大于零")
    return value


def sum_precision(scores: list[Decimal]) -> int:
    """Allow carries across all integer places while retaining all fractional digits."""
    integer = max(1, max(n.adjusted() + 1 for n in scores))
    fraction = max(-n.as_tuple().exponent for n in scores)
    return integer + fraction + len(str(len(scores)))


def _unique(values, field):
    seen = set()
    for value in values:
        if value in seen:
            raise ImportFault(f"{field} 重复：{value}")
        seen.add(value)
    return seen


def _criteria(manifest: Manifest, *, historical: bool) -> dict[str, Criterion]:
    if not manifest.questions or not manifest.points:
        raise ImportFault("questions 和 points 均不能为空")
    _unique((q.question_id for q in manifest.questions), "questions.question_id")
    _unique((p.point_id for p in manifest.points), "points.point_id")
    questions = {q.question_id: q for q in manifest.questions}
    parts = {qid: [] for qid in questions}
    points = {}
    for p in manifest.points:
        path = f"points[{p.point_id}]"
        if p.question_id not in questions:
            raise ImportFault(f"{path}.question_id 未定义")
        if p.concept_id not in manifest.concepts:
            raise ImportFault(f"{path}.concept_id 未定义")
        methods = []
        if p.methods is not None:
            seen = set()
            for index, method in enumerate(p.methods):
                if method.concept_id not in manifest.concepts:
                    raise ImportFault(f"{path}.methods[{index}].concept_id 未定义")
                entry = method.concept_id, method.description
                if not historical and entry in seen:
                    raise ImportFault(f"{path}.methods[{index}] 方法重复")
                seen.add(entry)
                methods.append(entry)
        maximum = _decimal(p.max_score, path + ".max_score", positive=True)
        parts[p.question_id].append(maximum)
        points[p.point_id] = Criterion(
            p.question_id, p.concept_id, questions[p.question_id].prompt,
            _decimal(p.standard, path + ".standard"), maximum, tuple(methods),
            p.standard, p.max_score, questions[p.question_id].max_score,
        )
    for qid, q in questions.items():
        path = f"questions[{qid}].max_score"
        maximum = _decimal(q.max_score, path, positive=True)
        if not parts[qid]:
            raise ImportFault(f"questions[{qid}] 未分配评分点")
        with localcontext() as ctx:
            ctx.prec = sum_precision(parts[qid])
            if sum(parts[qid]) != maximum:
                raise ImportFault(f"{path} 与评分点总分不符")
    return points


def _bindings(manifest: Manifest, packet: Packet) -> dict[str, str]:
    roster = _unique(manifest.roster, "roster.student_code")
    for label, items in (("submitted", manifest.submitted), ("submissions", packet.submissions)):
        _unique((s.sub_id for s in items), label + ".sub_id")
        _unique((s.student_code for s in items), label + ".student_code")
        if manifest.roster_complete:
            for s in items:
                if s.student_code not in roster:
                    raise ImportFault(f"{label}[{s.sub_id}].student_code 不在名册中")
    known = {s.sub_id: s.student_code for s in manifest.submitted}
    for s in packet.submissions:
        if s.sub_id in known:
            if known[s.sub_id] != s.student_code:
                raise ImportFault(f"submissions[{s.sub_id}].student_code 与提交清单不符")
        elif manifest.submissions_complete or s.student_code in known.values():
            raise ImportFault(f"submissions[{s.sub_id}].sub_id 不在清单中或绑定冲突")
        else:
            known[s.sub_id] = s.student_code
    return known


def _response(key: Key, raw: Answer) -> Response:
    path = f"submissions[{key[0]}].answers[{key[1]}]"
    if raw.status == "blank":
        if raw.raw_value is not None or raw.process is not None:
            raise ImportFault(f"{path} 未答项不能有 raw_value 或 process")
        return Response("blank", None, None, None)
    if raw.status != "answered":
        raise ImportFault(f"{path}.status 未知作答状态")
    if raw.raw_value is None:
        raise ImportFault(f"{path}.raw_value 已答项缺少数值")
    if raw.process is not None and not raw.process.strip():
        raise ImportFault(f"{path}.process 不能只包含空白")
    return Response("answered", raw.raw_value, _decimal(raw.raw_value, path + ".raw_value"), raw.process)


def validate(manifest: Manifest, packet: Packet, *, independent: bool = False,
             historical: bool = False) -> ValidBatch:
    """Historical snapshots may contain identical method entries accepted by earlier imports."""
    if packet.work_id != manifest.work_id:
        raise ImportFault("work_id 与清单不符")
    if packet.manifest_id != manifest.manifest_id:
        raise ImportFault("manifest_id 与清单不符")
    points = _criteria(manifest, historical=historical)
    students = _bindings(manifest, packet)
    expected = [(sub, point) for sub in students for point in points]
    if not expected:
        raise ImportFault("submissions 没有可核对的提交")
    entries = [((s.sub_id, a.point_id), a) for s in packet.submissions for a in s.answers]
    counts = Counter(key for key, _ in entries)
    missing = set(expected).difference(counts)
    extra = counts.keys() - set(expected)
    duplicates = {k for k, n in counts.items() if n > 1}
    if missing or extra or duplicates:
        raise ImportFault(
            f"作答键集不符，缺失 {sorted(missing)}，多余 {sorted(extra)}，重复 {sorted(duplicates)}",
            missing=missing, duplicates=duplicates,
        )
    records = dict(entries)
    answers = {key: _response(key, records[key]) for key in expected}
    complete = independent and manifest.roster_complete and manifest.submissions_complete
    return ValidBatch(
        manifest.work_id, manifest.class_id, manifest.manifest_id, manifest.rule_version,
        "independent" if complete else "internal",
        len(manifest.roster) - len(students) if complete else None,
        MappingProxyType(students), MappingProxyType(points), MappingProxyType(answers),
    )
