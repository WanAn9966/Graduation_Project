import json
from copy import deepcopy
from pathlib import Path

import pytest


def test_request_digest_is_order_independent_but_keeps_raw_text(packet):
    from app.services.receipts import packet_digest

    before = packet_digest(packet)
    packet.submissions.reverse()
    for item in packet.submissions:
        item.answers.reverse()
    assert packet_digest(packet) == before
    packet.submissions[-1].answers[-1].raw_value = "5.0"
    assert packet_digest(packet) != before


def test_manifest_is_selected_by_server(tmp_path: Path, manifest_data):
    from app.services.imports import read_profiles

    file = tmp_path / "manifests.json"
    config = {"W01": {"file": "work.json", "dataset": "demo", "independent": True}}
    file.write_text(json.dumps(config), encoding="utf-8")
    (tmp_path / "work.json").write_text(json.dumps(manifest_data), encoding="utf-8")
    assert read_profiles(file)["W01"].manifest.manifest_id == "M01"
    for change in [{"dataset": "eval"}, {"independent": "true"}, {"file": "missing.json"}]:
        file.write_text(json.dumps({"W01": config["W01"] | change}), encoding="utf-8")
        with pytest.raises((ValueError, FileNotFoundError)):
            read_profiles(file)
    file.write_text(json.dumps({"W02": config["W01"]}), encoding="utf-8")
    with pytest.raises(ValueError, match="W02"):
        read_profiles(file)


def test_no_foreign_json_fields_and_no_nul(packet_data):
    from app.domain.imports import ImportFault, parse_command

    cmd = {"request_id": "a", "packet": packet_data}
    assert parse_command(json.dumps(cmd)).packet.work_id == "W01"
    for change in [{"dataset":"demo"}, {"independent":True}, {"request_id":" "}, {"request_id":"r\0"}]:
        with pytest.raises(ImportFault):
            parse_command(json.dumps(cmd | change))
    changed = deepcopy(packet_data)
    changed["submissions"][0]["answers"][1]["process"] = "a\0b"
    with pytest.raises(ImportFault):
        parse_command(json.dumps(cmd | {"packet": changed}))
