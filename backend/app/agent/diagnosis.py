"""Rule-only execution and the teacher-visible part of a stored diagnosis."""

import json
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from time import perf_counter_ns

from pydantic import ValidationError

from ..domain.imports import Key, ValidBatch
from ..domain.report import ScoreFault
from ..domain.scoring import InitialMark
from .contracts import Candidate, ModelCandidate, Policy, ToolDenied, bind_point, load_policy
from .rules import check_rule_candidate, diagnose_rule


def _digest(data: dict) -> str:
    encoded = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return "sha256:" + sha256(encoded.encode("utf-8")).hexdigest()


def freeze_policy(plan: dict, versions: dict) -> Policy:
    """Pin the actual package at submission. Workers and historical reads never reload it."""
    policy = load_policy()
    data = policy.model_dump(mode="json")
    plan.update(policy=data, policy_digest=_digest(data), method_limit=0)
    versions.update(diagnosis=policy.version, evidence="point-v1")
    return policy


def frozen_policy(job) -> Policy | None:
    if job.versions["plan"] == "full-v1":
        return None
    data = job.plan.get("policy")
    if not isinstance(data, dict) or _digest(data) != job.plan.get("policy_digest"):
        return None
    try:
        policy = Policy.model_validate(data)
    except ValidationError:
        return None
    if (policy.rule_version != job.versions["rule"] or policy.version != job.versions.get("diagnosis")
            or job.versions.get("evidence") != "point-v1"):
        return None
    return policy


@dataclass(frozen=True, slots=True)
class Diagnosis:
    outcome: str
    candidate: Candidate | ModelCandidate | None
    trace: dict
    score: Decimal

    @property
    def stop(self) -> str:
        return self.trace["stop"]

    @property
    def comparisons(self) -> int:
        return self.trace["method_checks"]


def _context(job, batch, mark, policy):
    return bind_point(batch, mark, snap_id=job.snap_id, run_id=job.run_id,
                      policy=policy, allow_method=False)


def _gate(batch, mark, legacy, policy) -> str | None:
    answer = batch.answers[mark.key]
    if answer.status == "blank":
        return "blank"
    if mark.score == batch.points[mark.point_id].max_score:
        return "full_credit" if legacy else "full_mark"
    if legacy:
        return "teacher_review"
    if policy is None:
        return "policy_unavailable"
    if answer.process is None:
        return "no_process"
    return None


def _outcome(stop: str) -> str:
    if stop in ("blank", "full_mark", "full_credit"):
        return "skip"
    return "rule" if stop == "rule_hit" else "manual"


def _events(stop: str, candidate: Candidate | None, elapsed_us: int) -> list[dict]:
    events = [dict(seq=1, actor="program", action="score", status="verified", input_ref="answer")]
    if stop in ("rule_hit", "candidate_rejected", "model_off", "rule_denied"):
        status = {"model_off": "miss", "rule_denied": "denied"}.get(stop, "hit")
        events.append(dict(seq=2, actor="program", action="diagnose_rule", input_ref="process",
                           status=status))
        if status == "hit":
            events.append(dict(seq=3, actor="program", action="check_rule_candidate",
                               input_ref=candidate.evidence.ref if candidate else "process",
                               status="accepted" if candidate else "rejected"))
    events.append(dict(seq=len(events)+1, actor="program", action="stop", status=stop,
                       elapsed_us=elapsed_us))
    return events


def diagnose(job, batch: ValidBatch, marks: list[InitialMark]) -> dict[Key, Diagnosis]:
    """This stage can neither return replacement grades nor request a model."""
    legacy = job.versions["plan"] == "full-v1"
    policy = frozen_policy(job)
    decisions = {}
    for mark in marks:
        started = perf_counter_ns()
        stop = _gate(batch, mark, legacy, policy)
        candidate = None
        if stop is None:
            ctx = _context(job, batch, mark, policy)
            stop = "rule_denied"
            try:
                proposed = diagnose_rule(ctx)
                if proposed is None:
                    stop = "model_off"
                else:
                    stop = "candidate_rejected"
                    if check_rule_candidate(ctx, proposed):
                        candidate = proposed
                        stop = "rule_hit"
            except (ToolDenied, ValidationError):
                # Keep the last attempted stage, without exposing the rejected payload.
                candidate = None
        trace = dict(tool="score", version=job.versions["scoring"], verified=True, stop=stop,
                     model_calls=0, method_checks=0)
        if not legacy:
            trace["events"] = _events(stop, candidate, (perf_counter_ns() - started) // 1000)
        decisions[mark.key] = Diagnosis(_outcome(stop), candidate, trace, mark.score)
    return decisions


def teacher_diagnosis(job, batch, mark, stored, policy) -> dict:
    """Fail closed on inconsistent evidence. Never serialize unrestricted trace JSON."""
    invalid = ScoreFault("初判诊断与已冻结证据不一致")
    legacy = job.versions["plan"] == "full-v1"
    trace = stored.trace
    if not isinstance(trace, dict):
        raise invalid
    stop = trace.get("stop")
    gate = _gate(batch, mark, legacy, policy)
    if gate is not None:
        if stop != gate:
            raise invalid
    elif stop not in ("rule_hit", "candidate_rejected", "model_off", "rule_denied"):
        raise invalid
    if stored.outcome != _outcome(stop):
        raise invalid

    candidate = None
    if stored.outcome == "rule":
        try:
            candidate = Candidate.model_validate(stored.candidate)
        except ValidationError:
            raise invalid from None
        if not check_rule_candidate(_context(job, batch, mark, policy), candidate):
            raise invalid
    elif stored.candidate is not None:
        raise invalid

    public = dict(tool="score", version=job.versions["scoring"], verified=True, stop=stop,
                  model_calls=0, method_checks=0)
    if not legacy:
        events = trace.get("events")
        if not isinstance(events, list) or not events or not isinstance(events[-1], dict):
            raise invalid
        elapsed = events[-1].get("elapsed_us")
        if type(elapsed) is not int or elapsed < 0:
            raise invalid
        public["events"] = _events(stop, candidate, elapsed)
    if any(trace.get(k) != v for k, v in public.items()):
        raise invalid
    return dict(outcome=stored.outcome, candidate=candidate.model_dump() if candidate else None,
                trace=public)
