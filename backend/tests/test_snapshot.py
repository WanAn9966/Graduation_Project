import json
from copy import deepcopy

import pytest
from sqlalchemy import text

pytestmark = pytest.mark.postgres

IMPORTS = "/api/works/W01/imports"
WORKSPACE = "/api/works/W01/workspace"


def _headers(client):
    token = client.get("/api/session").json()["csrf_token"]
    return {"Origin": "https://testserver", "X-CSRF-Token": token}


def _post(client, packet, request_id="R01", **extra):
    body = {"request_id": request_id, "packet": packet, **extra}
    return client.post(IMPORTS, headers=_headers(client), json=body)


def _counts(db):
    return db.execute(text("""
        WITH batches AS (SELECT snap_id FROM snapshot WHERE work_id = 'W01')
        SELECT (SELECT count(*) FROM batches),
               (SELECT count(*) FROM point JOIN batches USING (snap_id)),
               (SELECT count(*) FROM submission JOIN batches USING (snap_id)),
               (SELECT count(*) FROM answer JOIN batches USING (snap_id)),
               (SELECT count(*) FROM command_receipt WHERE actor_id = 'T01')
    """)).one()


def test_empty_workspace_and_unordered_import(import_ready, packet_data, db):
    teacher = import_ready
    response = teacher.get(WORKSPACE)
    assert response.status_code == 200
    state = response.json()
    assert state["work"] == {
        "work_id": "W01", "title": "描述统计", "course_code": "STAT", "class_id": "C01",
    }
    assert state["snapshot"] is None
    assert state["capabilities"]["can_import"] is True

    packet_data["submissions"][0]["answers"].reverse()
    packet_data["submissions"].reverse()
    response = _post(teacher, packet_data)
    assert response.status_code == 201
    summary = response.json()
    assert isinstance(summary["snap_id"], str) and summary["snap_id"].isdecimal()
    expected = {
        "work_id": "W01", "manifest_id": "M01", "rule_version": "numeric-v1",
        "check_level": "independent", "dataset": "demo", "submissions": 3, "questions": 3,
        "points": 4, "answers": 12, "answered": 9, "blank": 3, "unsubmitted": 0,
    }
    assert expected.items() <= summary.items()
    assert _counts(db) == (1, 4, 3, 12, 1)
    assert teacher.get(WORKSPACE).json()["snapshot"] == summary
    assert db.execute(text("""
        SELECT sub_id, student_user_id, raw_value FROM submission JOIN answer USING (snap_id, sub_id)
        WHERE snap_id = :snap_id AND point_id = 'Q1' ORDER BY sub_id
    """), {"snap_id": int(summary["snap_id"])}).all() == [
        ("B01", "U01", "5"), ("B02", "US02", "4"), ("B03", "U03", None),
    ]


@pytest.mark.parametrize("invalid", ["submission", "question", "replacement"])
def test_incomplete_or_replaced_answers_leave_no_rows(import_ready, packet_data, db, invalid):
    rows = packet_data["submissions"]
    if invalid == "submission":
        rows.pop()
        missing = "B03"
    elif invalid == "question":
        for row in rows:
            row["answers"].pop(1)
        missing = "Q2"
    else:
        rows[0]["answers"][1] = rows[0]["answers"][0]
        missing = "Q2"
    response = _post(import_ready, packet_data)
    assert response.status_code == 422
    assert missing in response.text
    assert _counts(db) == (0, 0, 0, 0, 0)


def test_replay_conflict_and_old_snapshot_after_correction(import_ready, packet_data, db):
    teacher = import_ready
    first = _post(teacher, packet_data)
    assert first.status_code == 201
    original = first.json()
    corrected = deepcopy(packet_data)
    corrected["submissions"][2]["answers"][0].update(status="answered", raw_value="5")
    assert _post(teacher, corrected).status_code == 409
    second = _post(teacher, corrected, "R02")
    assert second.status_code == 201
    latest = second.json()
    assert latest["snap_id"] != original["snap_id"]
    assert (latest["answered"], latest["blank"]) == (10, 2)
    replay = _post(teacher, dict(reversed(packet_data.items())))
    assert replay.status_code == 201 and replay.json() == original
    assert _counts(db) == (2, 8, 6, 24, 2)
    assert teacher.get(WORKSPACE, params={"snap_id": original["snap_id"]}).json()["snapshot"] == original
    assert teacher.get(WORKSPACE).json()["snapshot"] == latest


def test_access_checked_before_receipt_and_snapshot_lookup(import_ready, packet_data, db, t02, s01, client):
    teacher = import_ready
    assert _post(teacher, packet_data).status_code == 201
    other = db.scalar(text("SELECT snap_id FROM snapshot WHERE work_id = 'W02'"))
    assert teacher.get(WORKSPACE, params={"snap_id": other}).status_code == 404
    assert teacher.get(WORKSPACE, params={"snap_id": "999999999999"}).status_code == 404
    for actor, status in [(client, 401), (t02, 404), (s01, 403)]:
        assert actor.get(WORKSPACE).status_code == status
        assert _post(actor, packet_data).status_code == status
    db.execute(text("UPDATE assignment SET teacher_id = 'T03' WHERE work_id = 'W01'"))
    assert _post(teacher, packet_data).status_code == 404
    assert teacher.get(WORKSPACE).status_code == 404
    assert _counts(db) == (1, 4, 3, 12, 1)


def test_import_requires_origin_and_token(import_ready, packet_data, db):
    headers = _headers(import_ready)
    body = {"request_id": "R01", "packet": packet_data}
    for invalid in [
        {"Origin": headers["Origin"]}, {**headers, "X-CSRF-Token": "invalid"},
        {**headers, "Origin": "https://testserver.example"},
    ]:
        assert import_ready.post(IMPORTS, headers=invalid, json=body).status_code == 403
    assert _counts(db) == (0, 0, 0, 0, 0)


def test_only_server_controls_import_scope(import_ready, packet_data, manifest_data, db):
    packet_data["submissions"][0]["answers"][0]["process"] = "private-process"
    for extra in [{"manifest": manifest_data}, {"dataset": "eval"}, {"check_level": "internal"}]:
        response = _post(import_ready, packet_data, **extra)
        assert response.status_code == 422
        assert "private-process" not in response.text
    for change in [{"manifest_id": "M02"}, {"work_id": "W02"}, {"dataset": "dev"}]:
        assert _post(import_ready, {**packet_data, **change}).status_code == 422
    assert _counts(db) == (0, 0, 0, 0, 0)


def test_import_requires_json_object_and_string_request_id(import_ready, packet_data, db):
    assert _post(import_ready, packet_data, request_id=1).status_code == 422
    assert _post(import_ready, json.dumps(packet_data)).status_code == 422
    headers = {**_headers(import_ready), "Content-Type": "text/plain"}
    body = json.dumps({"request_id": "R01", "packet": packet_data})
    assert import_ready.post(IMPORTS, headers=headers, content=body).status_code == 422
    assert _counts(db) == (0, 0, 0, 0, 0)


def test_reject_duplicate_json_keys_before_decoding(import_ready, packet_data, db):
    headers = {**_headers(import_ready), "Content-Type": "application/json"}
    body = json.dumps({"request_id": "R01", "packet": packet_data})
    for key in ['"request_id":', '"raw_value":']:
        duplicate = body.replace(key, key + '"private-value",' + key, 1)
        response = import_ready.post(IMPORTS, headers=headers, content=duplicate)
        assert response.status_code == 422
        assert "private-value" not in response.text
    assert _counts(db) == (0, 0, 0, 0, 0)


def test_invalid_answer_identifies_field_without_returning_contents(import_ready, packet_data, db):
    packet_data["submissions"][0]["answers"][0].update(raw_value="private-value", process="private-process")
    response = _post(import_ready, packet_data)
    assert response.status_code == 422
    assert all(key in response.text for key in ("B01", "Q1", "raw_value"))
    assert "private-value" not in response.text and "private-process" not in response.text
    assert _counts(db) == (0, 0, 0, 0, 0)


def test_cannot_reassign_old_submission_to_another_student(import_ready, db, packet_data):
    assert _post(import_ready, packet_data).status_code == 201
    db.execute(text("UPDATE member SET student_code='S04' WHERE user_id='U01'"))
    db.execute(text("""
        INSERT INTO member (user_id,class_id,student_code,role)
        VALUES ('U-new','C01','S01','student')
    """))
    response = _post(import_ready, packet_data, "R02")
    assert response.status_code == 422
    assert "B01" in response.text
    assert _counts(db) == (1, 4, 3, 12, 1)


def test_move_work_to_another_class_must_not_expose_old_data(import_ready, db, t02, packet_data):
    from app.domain.imports import ImportFault
    from app.services.snapshots import load_snapshot

    first = _post(import_ready, packet_data).json()
    db.execute(text("UPDATE assignment SET teacher_id='T02',class_id='C02' WHERE work_id='W01'"))
    current = t02.get(WORKSPACE)
    assert current.status_code == 200
    assert current.json()["snapshot"] is None
    assert current.json()["capabilities"]["can_import"] is False
    assert t02.get(WORKSPACE, params={"snap_id":first["snap_id"]}).status_code == 404
    with pytest.raises(ImportFault):
        load_snapshot(db, "W01", int(first["snap_id"]))


def test_profile_is_server_authority(import_ready, app, db, packet_data):
    profile = app.state.imports["W01"]
    profile.independent = False
    saved = _post(import_ready, packet_data).json()
    assert saved["check_level"] == "internal"
    assert saved["unsubmitted"] is None
    profile.manifest.course_code = "WRONG"
    assert _post(import_ready, packet_data, "new").status_code == 409
    assert _counts(db) == (1, 4, 3, 12, 1)


def test_replay_after_teacher_changes_class_cannot_disclose_old_receipt(
        import_ready, packet_data, client, accounts, db):
    assert _post(import_ready, packet_data).status_code == 201
    db.execute(text("UPDATE assignment SET teacher_id='T03' WHERE work_id='W01'"))
    db.execute(text("UPDATE member SET class_id='C02' WHERE user_id='T01'"))
    db.execute(text("UPDATE assignment SET teacher_id='T01',class_id='C02' WHERE work_id='W01'"))
    login = client.post("/api/session", headers=_headers(client),
                        json={"user_id":"T01", "password":accounts["T01"]})
    assert login.status_code == 200
    assert _post(client, packet_data).status_code == 404


def test_storage_limits_and_invalid_utf8(import_ready, packet_data, db):
    headers = {**_headers(import_ready), "Content-Type": "application/json"}
    assert import_ready.post(IMPORTS, headers=headers, content=b'{"bad":"\xff"}').status_code == 422
    assert _post(import_ready, packet_data, "r" * 129).status_code == 422
    packet_data["submissions"][0]["answers"][0]["raw_value"] = "0." + "1" * 16384
    assert _post(import_ready, packet_data).status_code == 422
    assert _counts(db) == (0, 0, 0, 0, 0)


def test_foreign_actor_cannot_use_import_to_validate_packets(import_ready, s01, t02, packet_data):
    assert _post(s01, {}, "invalid").status_code == 404  # No submission yet.
    assert _post(import_ready, packet_data).status_code == 201
    for actor, status in [(s01, 403), (t02, 404)]:
        assert _post(actor, {}, "invalid").status_code == status


def test_lone_surrogate_process_is_rejected_without_echoing_content(import_ready, packet_data, db):
    packet_data["submissions"][0]["answers"][0]["process"] = "private-process\ud800"
    body = json.dumps({"request_id":"R01","packet":packet_data})
    headers = {**_headers(import_ready), "Content-Type": "application/json"}
    r = import_ready.post(IMPORTS, headers=headers, content=body)
    assert r.status_code == 422 and "private-process" not in r.text
    assert _counts(db) == (0, 0, 0, 0, 0)
