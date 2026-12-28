"""Observable actions only. Neither raw replies nor private reasoning belong in the trace."""

import re
from time import perf_counter_ns

from ..domain.report import ScoreFault
from .contracts import Candidate, ModelCandidate, PointContext, ToolDenied, locate
from .diagnosis import Diagnosis, _digest
from .tools import _matches


class Trace:
    def __init__(self, ctx: PointContext, mode: str):
        self.ctx = ctx
        self.mode = mode
        self.events = []
        self.requests = []
        self.plan = None
        self.started = perf_counter_ns()
        self.record("program", "score", "verified")

    def record(self, actor: str, action: str, status: str, **refs) -> None:
        self.events.append(dict(seq=len(self.events) + 1, actor=actor, action=action,
                                status=status, **refs))

    def finish(self, stop: str, candidate: Candidate | ModelCandidate | None = None) -> Diagnosis:
        self.record("program", "stop", stop, elapsed_us=(perf_counter_ns() - self.started) // 1000)
        outcome = {"full_mark": "skip", "blank": "skip", "rule_hit": "rule",
                   "accepted": "model"}.get(stop, "manual")
        trace = dict(tool="score", version=self.ctx.rule_version, verified=True, mode=self.mode,
                     model_calls=sum(e["actor"] == "model" for e in self.events), live_calls=0,
                     method_checks=self.ctx.method_checks, stop=stop, events=self.events)
        if self.mode == "mock":
            trace.update(plan=self.plan, requests=self.requests, transport_calls=len(self.requests))
        trace["digest"] = _digest(dict(scope=self.ctx.scope.model_dump(), trace=trace))
        return Diagnosis(outcome, candidate, trace, self.ctx.score)


_INTERRUPTED = {"timeout", "invalid_action", "action_denied", "scope_violation",
                "forbidden_field", "budget_denied", "budget_exhausted", "not_authorized",
                "quote_not_found", "quote_ambiguous", "replay_unavailable"}
_VERDICTS = {"accepted", "method_conflict", "category_denied", "advice_denied",
             "quote_changed", "context_conflict", "hypothesis_conflict", "invalid_action"}


def _valid_observation(ctx, event):
    """Bind safe method references to the original span, without another paid call."""
    ref = event.get("evidence_ref")
    if not isinstance(ref, str) or not re.fullmatch(r"process:[0-9]{1,10}-[0-9]{1,10}", ref):
        return False
    start, end = map(int, ref[8:].split("-"))
    try:
        evidence = locate(ctx, ctx.answer.process[start:end])
    except ToolDenied:
        return False
    matches = _matches(ctx, evidence)
    return event == dict(
        seq=4, actor="tool", action="compare_method",
        status="no_match" if not matches else "matched" if len(matches) == 1 else "ambiguous",
        hypothesis=ctx.policy.hypothesis, refute_if=ctx.policy.refute_if,
        matched_refs=[m.ref for m in matches], target_ref=ctx.point.concept_id,
        matched_steps=list(matches[0].steps) if len(matches) == 1 else [], evidence_ref=evidence.ref,
    )


def _valid_path(ctx, events, stop):
    """Validate transitions independently of the producer, including untrusted nested fields."""
    if not isinstance(stop, str) or not 2 <= len(events) <= 7:
        return False
    steps = []
    for i, event in enumerate(events, 1):
        if not isinstance(event, dict) or type(event.get("seq")) is not int or event["seq"] != i:
            return False
        if not all(isinstance(event.get(k), str) for k in ("actor", "action", "status")):
            return False
        if i == len(events):
            elapsed = event.get("elapsed_us")
            if (type(elapsed) is not int or elapsed < 0
                    or event != dict(seq=i, actor="program", action="stop", status=stop, elapsed_us=elapsed)):
                return False
        elif event["actor"] == "tool":
            if not ctx.answer.process or not _valid_observation(ctx, event):
                return False
        elif set(event) != {"seq", "actor", "action", "status"}:
            return False
        steps.append((event["actor"], event["action"], event["status"]))
    if steps[0] != ("program", "score", "verified"):
        return False
    actions = steps[1:-1]
    if ctx.answer.status == "blank":
        return not actions and stop == "blank"
    if ctx.score == ctx.point.max_score:
        return not actions and stop == "full_mark"
    if ctx.answer.process is None:
        return not actions and stop == "no_process"
    if not actions:
        return False
    rule = actions.pop(0)
    if rule == ("program", "diagnose_rule", "denied"):
        return not actions and stop == "rule_denied"
    if rule == ("program", "diagnose_rule", "hit"):
        return (stop in ("rule_hit", "candidate_rejected") and
                actions == [("verifier", "check_rule_candidate",
                             "accepted" if stop == "rule_hit" else "rejected")])
    if rule != ("program", "diagnose_rule", "miss"):
        return False
    if not actions:
        return stop in ("no_methods", "not_authorized", "replay_unavailable", "budget_exhausted",
                        "budget_denied")
    first = actions.pop(0)
    if first == ("model", "defer", "uncertain"):
        return not actions and stop == "model_deferred"
    if first != ("model", "compare_method", "requested"):
        return not actions and stop in _INTERRUPTED and first == ("model", "plan", stop)
    if not actions:
        return stop in ("not_authorized", "budget_exhausted")
    tool = actions.pop(0)
    if tool[:2] != ("tool", "compare_method"):
        return False
    if tool[2] != "matched":
        return not actions and stop == tool[2]
    if not actions:
        return stop in ("hypothesis_conflict", "not_authorized", "budget_exhausted", "replay_unavailable")
    second = actions.pop(0)
    if second == ("model", "propose", "proposed"):
        return stop in _VERDICTS and actions == [("verifier", "verify_candidate", stop)]
    if second[:2] == ("model", "withdraw"):
        return not actions and stop == "model_withdrew" and second[2] in ("uncertain", "conflict", "not_adopted")
    return not actions and stop in _INTERRUPTED and second == ("model", "review", stop)


def checked_trace(ctx: PointContext, stored) -> dict:
    """Recheck the point and event accounting. Never replay a historical decision."""
    invalid = ScoreFault("回放轨迹与初判不一致")
    trace = stored.trace
    if not isinstance(trace, dict):
        raise invalid
    fields = ("tool", "version", "verified", "mode", "model_calls", "live_calls",
              "method_checks", "stop", "events")
    public = {k: trace[k] for k in fields if k in trace}
    if (len(public) != len(fields)
            or trace.get("digest") != _digest(dict(scope=ctx.scope.model_dump(), trace=public))
            or public["mode"] != "replay" or public["live_calls"] != 0
            or public["tool"] != "score" or public["version"] != ctx.rule_version
            or public["verified"] is not True):
        raise invalid
    events = public["events"]
    stop = public["stop"]
    if not isinstance(events, list) or not _valid_path(ctx, events, stop):
        raise invalid
    calls = sum(e.get("actor") == "model" for e in events)
    checks = sum(e.get("actor") == "tool" for e in events)
    if (any(type(public[k]) is not int for k in ("model_calls", "method_checks", "live_calls"))
            or public["model_calls"] != calls or public["method_checks"] != checks):
        raise invalid
    outcome = {"full_mark": "skip", "blank": "skip", "rule_hit": "rule",
               "accepted": "model"}.get(stop, "manual")
    if outcome != stored.outcome or (outcome == "model" and (calls, checks) != (2, 1)):
        raise invalid
    return public
