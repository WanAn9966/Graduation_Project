"""Exercise the probe from the documented repository-root entry point."""
import json
from pathlib import Path
import subprocess
import sys

import pytest


def probe(*args):
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", "-m", "ops.live_probe", *args],
        cwd=Path(__file__).resolve().parents[2], capture_output=True, encoding="utf-8",
    )


@pytest.mark.parametrize("args", [(), ("--live",), ("--simulate", "--live")])
def test_no_permission_blocks_live_even_when_flags_conflict(args):
    result = probe(*args)
    assert result.returncode != 0 and not result.stdout
    assert "D05" in result.stderr and "未获许可" in result.stderr


def test_local_simulation_reports_verified_replay_and_no_raw_material():
    result = probe("--simulate")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["mode"] == "mock" and report["live_calls"] == 0
    assert report["sample"] == "M01" and report["A11"] == "待验"
    cases = report["cases"]
    assert [case["stop"] for case in cases] == [
        "timeout", "accepted", "model_withdrew", "action_denied", "action_denied",
        "action_denied", "circuit_open",
    ]
    assert [case["transport_calls"] for case in cases] == [1, 2, 2, 1, 1, 1, 0]
    assert all(case["score"] == 0 for case in cases)
    assert cases[1]["replay_match"] and cases[2]["replay_match"]
    assert cases[1]["observation"]["matched_refs"] == ["K1"]
    assert cases[1]["verdict"] == "accepted"
    plan, review = cases[1]["requests"]
    assert plan["request_ref"] != review["request_ref"]
    assert plan["model"] == review["model"] == "mock-v1"
    assert plan["prompt_version"] == "plan-v1" and review["prompt_version"] == "review-v1"
    assert all(s not in result.stdout for s in ("把三个数", "B01", "sort_then_middle", "publish"))


def test_seven_deferrals_cannot_pass_the_probe(monkeypatch):
    from ops import live_probe

    monkeypatch.setattr(live_probe, "simulate", lambda: dict(
        mode="mock", live_calls=0,
        cases=[dict(stop="model_deferred", score=0, transport_calls=1)] * 7))
    monkeypatch.setattr(sys, "argv", ["live_probe", "--simulate"])
    assert live_probe.main() == 1
