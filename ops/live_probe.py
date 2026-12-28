"""D05 is pending. Only the bundled synthetic example can run locally."""
import json
from pathlib import Path
import sys

from backend.app.agent.live import LiveGateway, MockTransport, Response


class Local(MockTransport):
    def __init__(self, replies):
        self.replies = iter(replies)
        self.calls = 0

    def __call__(self, request, *, timeout):
        self.calls += 1
        reply = next(self.replies)
        if isinstance(reply, TimeoutError):
            raise reply
        return Response(f"rsp-{self.calls}", "mock-v1", json.dumps(reply, ensure_ascii=False))


def simulate():
    from backend.app.agent.contracts import bind_point, load_policy
    from backend.app.agent.controller import Budget, decide, plan_run
    from backend.app.agent.gateway import create_gateway
    from backend.app.domain.imports import parse_manifest, parse_packet, validate
    from backend.app.domain.scoring import score_point

    samples = Path(__file__).resolve().parents[1] / "docs/superpowers/specs/examples/descriptive-statistics"
    manifest = parse_manifest((samples / "manifest.json").read_text(encoding="utf-8"))
    packet = parse_packet((samples / "answers.json").read_text(encoding="utf-8"))
    batch = validate(manifest, packet)
    if batch.manifest_id != "M01" or manifest.purpose != "design_example":
        raise ValueError("仅支持 M01 合成样本")
    mark = score_point(batch, ("B01", "Q2"))
    policy = load_policy()
    plan = plan_run(batch, policy)

    def run(gateway, budget):
        ctx = bind_point(batch, mark, snap_id=1, run_id=1, policy=policy, allow_method=True)
        return decide(ctx, gateway, budget)

    compare = dict(action="compare_method", quote="把三个数相加再除以 3",
                   hypothesis="uses_mean", refute_if="not_adopted")
    propose = dict(action="propose", quote=compare["quote"], category="mean_for_median",
                   method_ref="K1", advice_id="sort_then_middle")
    scripts = [
        [TimeoutError()],
        [compare, propose],
        [compare, dict(action="withdraw", reason="uncertain")],
        *[[dict(action="publish")] for _ in range(3)],
        [],
    ]
    transport = Local(reply for script in scripts for reply in script)
    # Only the unchanged, synthetic three-number exercise is approved in this probe.
    def approved(view):
        return (view.prompt, view.value, view.process, view.target) == (
            "计算 2、4、9 的中位数。", "5", compare["quote"], "K2")

    model = LiveGateway(transport=transport, authorized=approved, model="mock-v1")
    gateway = create_gateway("mock", mock=model)
    budget = Budget(plan)
    cases = []
    live_calls = 0
    for script in scripts:
        result = run(gateway, budget)
        trace = result.trace
        live_calls += trace["live_calls"]
        events = trace["events"]
        case = dict(stop=result.stop, score=float(result.score), outcome=result.outcome,
                    transport_calls=trace["transport_calls"], requests=trace["requests"],
                    observation=next((e for e in events if e["actor"] == "tool"), None),
                    verdict=next((e["status"] for e in events if e["actor"] == "verifier"), None))
        if result.comparisons:
            replay = run(create_gateway("replay", replies=script), Budget(plan))
            case["replay_match"] = (
                (result.score, result.candidate, result.outcome, events[:-1], result.stop)
                == (replay.score, replay.candidate, replay.outcome, replay.trace["events"][:-1], replay.stop)
            )
        cases.append(case)
    return dict(mode=model.mode, sample=batch.manifest_id, A11="待验", cases=cases,
                plan=trace["plan"], budget_used=budget.used,
                live_calls=live_calls)


def main():
    if sys.argv[1:] != ["--simulate"]:
        print("D05 未获许可，拒绝实调。仅支持 --simulate 本地模拟。", file=sys.stderr)
        return 2
    report = simulate()
    print(json.dumps(report, ensure_ascii=False))
    expected = [
        ("timeout", 1), ("accepted", 2), ("model_withdrew", 2),
        ("action_denied", 1), ("action_denied", 1), ("action_denied", 1), ("circuit_open", 0),
    ]
    cases = report["cases"]
    passed = (report["mode"] == "mock" and report["live_calls"] == 0
              and [(c["stop"], c["transport_calls"]) for c in cases] == expected
              and all(c["score"] == 0 for c in cases)
              and all(cases[i].get("replay_match") is True for i in (1, 2))
              and cases[1].get("verdict") == "accepted")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
