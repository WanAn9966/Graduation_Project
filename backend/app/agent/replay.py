"""Freeze local demo and synthetic experiment responses for offline diagnosis."""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..domain.imports import Id, ImportFault, Text, ValidBatch, decode_record
from ..domain.report import ScoreFault
from .contracts import CONTROLLER_VERSION, Candidate, ModelCandidate, ToolDenied, bind_point
from .controller import Budget, RunPlan, decide, plan_run
from .diagnosis import _digest, frozen_policy
from .gateway import ReplayGateway, create_gateway
from .rules import check_rule_candidate
from .trace import checked_trace
from .verify import VERIFY_VERSION, check_model_candidate


SYNTHETIC_REPLAY = "synthetic-v1"


class Script(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    prompt: Text
    target: Id
    value: Text
    process: Text
    replies: list[dict] = Field(min_length=1, max_length=2)


class Library(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    version: Literal["statistics-replay-v1"]
    scripts: list[Script]


def _material(batch, key):
    point, answer = batch.points[key[1]], batch.answers[key]
    return _digest(dict(prompt=point.prompt, target=point.concept_id, value=answer.raw_value,
                        process=answer.process))


def freeze_replay(batch: ValidBatch, policy, plan: dict, versions: dict, *,
                  evaluation_kind: str | None = None) -> None:
    if evaluation_kind is not None and evaluation_kind != SYNTHETIC_REPLAY:
        raise ImportFault("回放需要服务端合成评测输入")
    path = Path(__file__).resolve().parents[1] / "policies" / "statistics-replay-v1.json"
    library = decode_record(path.read_text(encoding="utf-8"), Library)
    run = plan_run(batch, policy)
    scripts = {}
    for item in library.scripts:
        key = _digest(item.model_dump(exclude={"replies"}))
        if key in scripts:
            raise ImportFault("回放输入重复")
        ReplayGateway(item.replies)  # Reject evaluation data before accepting work.
        scripts[key] = item.replies
    bindings = {key: _material(batch, key) for key in run.eligible}
    selected = {sig: scripts[sig] for sig in bindings.values() if sig in scripts}
    private = dict(order=[list(k) for k in run.order], eligible=[list(k) for k in run.eligible],
                   scripts=selected)
    if evaluation_kind is not None:
        private["source"] = evaluation_kind
    plan.update(**run.limits(), replay=private, replay_digest=_digest(private),
                model_calls=min(run.request_limit, len(run.eligible) * run.point_limit),
                eligible_points=len(run.eligible))
    versions.update(plan="full-v3", replay=library.version, verifier=VERIFY_VERSION, controller=CONTROLLER_VERSION)


def _check_scripts(scripts, batch, run):
    if not isinstance(scripts, dict) or not scripts.keys() <= {_material(batch, k) for k in run.eligible}:
        raise ImportFault("模拟响应超出冻结范围")
    for replies in scripts.values():
        if not isinstance(replies, list) or not 1 <= len(replies) <= run.point_limit:
            raise ImportFault("回放轮次与计划不一致")
        try:
            ReplayGateway(replies)
        except ToolDenied:
            raise ImportFault("模拟响应含有控制信息") from None


def replay_plan(job, batch, policy, *, historical: bool = False, evaluation: bool = False) -> RunPlan:
    data = job.plan.get("replay")
    if (policy is None or not isinstance(data, dict) or _digest(data) != job.plan.get("replay_digest")
            or job.total != len(batch.answers) or job.plan.get("total") != job.total
            or job.versions.get("scoring") != batch.rule_version
            or job.versions.get("report") != "coverage-v1"
            or job.versions.get("verifier") != VERIFY_VERSION
            or job.versions.get("controller") not in ("bounded-v1", CONTROLLER_VERSION)
            or job.versions.get("replay") != "statistics-replay-v1"
            or data.get("source") != (SYNTHETIC_REPLAY if evaluation else None)):
        raise ImportFault("回放计划或版本不一致")
    if historical:
        # A later change to the privacy filter cannot invalidate a completed decision.
        keys = data.get("eligible")
        if not isinstance(keys, list) or not all(
            isinstance(key, list) and len(key) == 2 and all(isinstance(v, str) for v in key)
            for key in keys
        ):
            raise ImportFault("冻结评分点格式不一致")
        eligible = {tuple(key) for key in keys}
        run = RunPlan(tuple(batch.answers), tuple(k for k in batch.answers if k in eligible))
    else:
        run = plan_run(batch, policy)
    counts = run.limits()
    counts["model_calls"] = min(run.request_limit, len(run.eligible) * run.point_limit)
    counts["eligible_points"] = len(run.eligible)
    if (data.get("order") != [list(k) for k in run.order]
            or data.get("eligible") != [list(k) for k in run.eligible]
            or any(type(job.plan.get(k)) is not int or job.plan[k] != v for k, v in counts.items())):
        raise ImportFault("回放顺序或预算不一致")
    _check_scripts(data.get("scripts"), batch, run)
    return run


def run_replay(job, batch, marks, authorized, *, evaluation: bool = False):
    policy = frozen_policy(job)
    plan = replay_plan(job, batch, policy, evaluation=evaluation)
    scripts = job.plan["replay"]["scripts"]
    budget = Budget(plan, authorized=authorized)
    decisions = {}
    by_key = {m.key: m for m in marks}
    for key in plan.order:
        mark = by_key[key]
        ctx = bind_point(batch, mark, snap_id=job.snap_id, run_id=job.run_id,
                         policy=policy, allow_method=True, controller_version=job.versions["controller"])
        # No matching approved input means an empty transport, never a guessed response.
        gateway = create_gateway("replay", replies=scripts.get(_material(batch, key), []))
        result = decide(ctx, gateway, budget)
        if result.score != mark.score or gateway.calls != result.trace["model_calls"]:
            raise ScoreFault("诊断与初判或实际调用次数不一致")
        decisions[key] = result
    return decisions


def teacher_replay(job, batch, mark, stored, policy) -> dict:
    """Validate stored evidence without sending a request or charging a second method call."""
    ctx = bind_point(batch, mark, snap_id=job.snap_id, run_id=job.run_id,
                     policy=policy, allow_method=False, controller_version=job.versions["controller"])
    trace = checked_trace(ctx, stored)
    candidate = None
    if stored.outcome == "model":
        candidate = ModelCandidate.model_validate(stored.candidate)
        if (not check_model_candidate(ctx, candidate)
                or trace["events"][3]["evidence_ref"] != candidate.evidence.ref):
            raise ScoreFault("模型候选与原答不一致")
    elif stored.outcome == "rule":
        candidate = Candidate.model_validate(stored.candidate)
        if not check_rule_candidate(ctx, candidate):
            raise ScoreFault("规则证据与原答不一致")
    elif stored.candidate is not None:
        raise ScoreFault("非候选项存在诊断内容")
    return dict(outcome=stored.outcome, trace=trace,
                candidate=candidate.model_dump() if candidate is not None else None)
