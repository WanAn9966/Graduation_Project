"""Offline acceptance of the bounded two-decision path using the published vectors."""

import json
from pathlib import Path

import pytest

from app.agent.contracts import bind_point, load_policy
from app.agent.diagnosis import Diagnosis
from app.domain.imports import Manifest, Packet, validate
from app.domain.scoring import score_point


EXAMPLES = Path(__file__).resolve().parents[2] / "docs/superpowers/plans/examples"
VECTORS = json.loads((EXAMPLES / "agent-acceptance-cases.json").read_text(encoding="utf-8"))
CASES = VECTORS["cases"]


def _batch(subject, overrides):
    manifest, packet = (
        json.loads((EXAMPLES / VECTORS["base"][name]).read_text(encoding="utf-8"))
        for name in ("manifest", "answers")
    )
    point = next(p for p in manifest["points"] if p["point_id"] == subject["point_id"])
    submission = next(s for s in packet["submissions"] if s["sub_id"] == subject["sub_id"])
    answer = next(a for a in submission["answers"] if a["point_id"] == subject["point_id"])
    for field, value in overrides.get("answer", {}).items():
        if value is None:
            del answer[field]
        else:
            answer[field] = value
    if "methods" in overrides:
        if overrides["methods"] is None:
            del point["methods"]
        else:
            point["methods"] = overrides["methods"]
    return validate(Manifest.model_validate(manifest), Packet.model_validate(packet))


def run_case(case, monkeypatch) -> Diagnosis:
    subject, settings = case["subject"], case["settings"]
    batch = _batch(subject, case["overrides"])
    mark = score_point(batch, (subject["sub_id"], subject["point_id"]))
    mode = settings["strategy"], settings["mode"]
    assert mode in (("assisted", "replay"), ("rule_only", "off"))
    replay = mode == ("assisted", "replay")
    ctx = bind_point(batch, mark, snap_id=101, run_id=201, policy=load_policy(), allow_method=replay)

    from app.agent import controller
    from app.agent.gateway import ReplayGateway

    gateway = ReplayGateway(case["replay"]) if replay else None
    allowed = settings["allow_model"]
    now = 0.0
    used = settings.get("run_requests_used", 0)
    budget = controller.Budget(used=used, clock=lambda: now, authorized=lambda: allowed)
    compare = controller.compare_method
    checks = 0

    def counted_compare(ctx, request):
        nonlocal checks, allowed, now
        checks += 1
        observation = compare(ctx, request)
        if settings.get("after_compare") == "revoke_permission":
            allowed = False
        elif settings.get("after_compare") == "reach_deadline":
            now += 180
        return observation

    with monkeypatch.context() as patch:
        patch.setattr(controller, "compare_method", counted_compare)
        result = controller.decide(ctx, gateway, budget)

    calls = gateway.calls if replay else 0
    assert result.score == ctx.score == mark.score
    assert result.comparisons == result.trace["method_checks"] == ctx.method_checks == checks
    assert result.trace["model_calls"] == budget.used - used == calls
    assert result.trace["live_calls"] == 0
    trace = json.dumps(result.trace, ensure_ascii=False)
    assert '"quote":' not in trace and '"raw_response":' not in trace
    if ctx.answer.process is not None:
        assert ctx.answer.process not in trace
    if result.candidate is not None:
        evidence = result.candidate.evidence
        assert evidence.scope == ctx.scope
        assert ctx.answer.process[evidence.start:evidence.end] == evidence.quote
    return result


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_agent_acceptance(case, monkeypatch):
    result = run_case(case, monkeypatch)
    trace = result.trace
    expected = case["expected"]
    assert {
        "score": str(result.score),
        "outcome": result.outcome,
        "candidate": result.candidate.category if result.candidate is not None else None,
        "model_steps": trace["model_calls"],
        "method_calls": result.comparisons,
        "stop": result.stop,
        "live_calls": trace["live_calls"],
    } == expected

    events = trace["events"]
    assert [e["seq"] for e in events] == list(range(1, len(events) + 1))
    actions = [(e["actor"], e["action"]) for e in events]
    assert actions[-1] == ("program", "stop")
    assert events[-1]["status"] == trace["stop"] == expected["stop"]
    assert actions.count(("tool", "compare_method")) == expected["method_calls"]
    assert sum(actor == "model" for actor, _ in actions) == expected["model_steps"]
    if expected["method_calls"]:
        assert actions.index(("model", "compare_method")) < actions.index(("tool", "compare_method"))
    if expected["stop"] == "model_deferred":
        assert ("model", "defer") in actions
    if expected["stop"] == "model_withdrew":
        assert actions.index(("tool", "compare_method")) < actions.index(("model", "withdraw"))
    verified = expected["stop"] in {
        "accepted", "method_conflict", "context_conflict", "category_denied", "quote_changed",
    }
    assert actions.count(("verifier", "verify_candidate")) == int(verified)
    if verified:
        assert (actions.index(("tool", "compare_method")) < actions.index(("model", "propose"))
                < actions.index(("verifier", "verify_candidate")))
