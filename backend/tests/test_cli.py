import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def run(tmp_path, manifest, packet):
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (tmp_path / "answers.json").write_text(json.dumps(packet), encoding="utf-8")
    return subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "backend.app",
         "--manifest", str(tmp_path / "manifest.json"),
         "--answers", str(tmp_path / "answers.json"), "--independent"],
        capture_output=True, encoding="utf-8", cwd=ROOT,
    )


def test_cli_uses_only_supplied_inputs(tmp_path, manifest_data, packet_data):
    manifest_data["work_id"] = packet_data["work_id"] = "renamed"
    packet_data["submissions"][0]["answers"][0]["raw_value"] = "0"
    proc = run(tmp_path, manifest_data, packet_data)
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout)
    assert result["work_id"] == "renamed"
    assert result["check_level"] == "independent"
    assert result["report"]["earned"] == "16"
    assert result["report"]["by_concept"]["K1"]["rate"] == "60.0"
    assert result["report"]["by_student"]["B03"]["by_concept"]["K1"]["rate"] is None
    assert len(result["marks"]) == 12
    assert "raw_value" not in proc.stdout and "process" not in proc.stdout


def test_cli_rejects_partial_packet_without_partial_output(tmp_path, manifest_data, packet_data):
    packet_data["submissions"].pop()
    proc = run(tmp_path, manifest_data, packet_data)
    assert proc.returncode == 2
    assert not proc.stdout
    assert "B03" in proc.stderr and "Traceback" not in proc.stderr


def test_cli_serializes_small_points_without_exponents(tmp_path, manifest_data, packet_data):
    value = "0.00000000001"
    manifest_data["points"][0]["max_score"] = value
    manifest_data["questions"][0]["max_score"] = value
    proc = run(tmp_path, manifest_data, packet_data)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["marks"][0]["score"] == value
