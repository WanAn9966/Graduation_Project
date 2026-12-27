import json

import pytest
from sqlalchemy import text

pytestmark = pytest.mark.postgres

IMPORTS = "/api/works/W01/imports"
WORKSPACE = "/api/works/W01/workspace"
RUNS = "/api/runs"
ITEM = {"sub_id": "B01", "point_id": "Q1"}


def _headers(client):
    token = client.get("/api/session").json()["csrf_token"]
    return {"Origin": "https://testserver", "X-CSRF-Token": token}


def _post(client, path, body):
    return client.post(path, headers=_headers(client), json=body)


def _import(teacher, packet, request_id="import-1"):
    response = _post(teacher, IMPORTS, {"request_id": request_id, "packet": packet})
    assert response.status_code == 201
    return response.json()["snap_id"]


def _command(snap_id, request_id="start-1"):
    return {"request_id": request_id, "snap_id": snap_id,
            "purpose": "official", "strategy": "rule_only", "mode": "off"}


def _writes(db):
    # Includes updates and insert-then-delete, even before the test transaction commits.
    return db.scalar(text("""
        SELECT sum(n_tup_ins + n_tup_upd + n_tup_del) FROM pg_stat_xact_user_tables
    """))


def test_start_replay_and_explicit_rerun(import_ready, packet_data, db):
    teacher = import_ready
    snap = _import(teacher, packet_data)
    first = _post(teacher, RUNS, _command(snap))
    assert first.status_code == 202
    receipt = first.json()
    run_id = receipt["run_id"]
    assert isinstance(run_id, str) and run_id.isdecimal()
    assert receipt == {"run_id": run_id, "snap_id": snap, "state": "queued"}
    progress = teacher.get(f"{RUNS}/{run_id}")
    assert progress.status_code == 200
    assert {**receipt, "done": 0, "total": 12}.items() <= progress.json().items()
    assert progress.json()["step"]

    again = _post(teacher, RUNS, _command(int(snap), "start-2"))
    assert again.status_code == 202 and again.json()["run_id"] != run_id
    replay = _post(teacher, RUNS, _command(int(snap)))
    assert replay.status_code == 202 and replay.json() == receipt
    assert db.scalar(text("SELECT count(*) FROM analysis_run")) == 2
    assert db.scalar(text("SELECT count(*) FROM mark")) == 0
    assert teacher.get(WORKSPACE).json()["latest_run"]["run_id"] == again.json()["run_id"]


def test_openapi_accepts_snapshot_receipt_id(app):
    body = app.openapi()["paths"][RUNS]["post"]["requestBody"]["content"]["application/json"]
    options = body["schema"]["properties"]["snap_id"]["anyOf"]
    assert {item["type"] for item in options} == {"string", "integer"}


def test_workspace_restores_latest_run_for_selected_snapshot(import_ready, packet_data):
    teacher = import_ready
    assert teacher.get(WORKSPACE).json()["latest_run"] is None
    snap = _import(teacher, packet_data)
    first = _post(teacher, RUNS, _command(snap))
    assert first.status_code == 202
    other = _import(teacher, packet_data, "import-2")
    assert teacher.get(WORKSPACE).json()["latest_run"] is None
    second = _post(teacher, RUNS, _command(other, "start-2"))
    assert second.status_code == 202
    assert second.json().items() <= teacher.get(WORKSPACE).json()["latest_run"].items()
    restored = teacher.get(WORKSPACE, params={"snap_id": snap}).json()
    assert first.json().items() <= restored["latest_run"].items()


def test_request_id_conflicts_across_commands_and_changed_parameters(import_ready, packet_data, db):
    teacher = import_ready
    snap = _import(teacher, packet_data)
    other = _import(teacher, packet_data, "import-2")
    command = _command(snap)
    assert _post(teacher, RUNS, command).status_code == 202
    before = _writes(db)
    assert _post(teacher, IMPORTS, {"request_id": "start-1", "packet": packet_data}).status_code == 409
    for change in [{"request_id": "import-1"}, {"snap_id": other}, {"mode": "live"},
                   {"strategy": "assisted"}, {"purpose": "experiment"}]:
        assert _post(teacher, RUNS, {**command, **change}).status_code == 409, change
    assert _writes(db) == before


def test_run_and_preview_check_current_assignment_even_on_replay(
        import_ready, packet_data, db, t02, s01, client, accounts):
    teacher = import_ready
    snap = _import(teacher, packet_data)
    command = _command(snap)
    first = _post(teacher, RUNS, command)
    assert first.status_code == 202
    detail = f"{RUNS}/{first.json()['run_id']}"
    preview = f"/api/snapshots/{snap}/preview"

    def denied(actor, status):
        assert _post(actor, RUNS, command).status_code == status
        assert actor.get(detail).status_code == status
        assert _post(actor, preview, {"items": [ITEM]}).status_code == status

    denied(client, 401)
    denied(s01, 403)
    denied(t02, 404)
    login = _post(client, "/api/session", {"user_id": "T03", "password": accounts["T03"]})
    assert login.status_code == 200
    denied(client, 404)
    db.execute(text("UPDATE assignment SET teacher_id = 'T03' WHERE work_id = 'W01'"))
    denied(teacher, 404)
    assert db.scalar(text("SELECT count(*) FROM analysis_run")) == 1


def test_eval_snapshot_cannot_be_queued_or_previewed(import_ready, packet_data, db):
    teacher = import_ready
    snap = _import(teacher, packet_data)
    db.execute(text("UPDATE snapshot SET dataset='eval' WHERE work_id='W01'"))
    before = _writes(db)
    assert _post(teacher, RUNS, _command(snap)).status_code == 404
    assert _post(teacher, f"/api/snapshots/{snap}/preview", {"items": [ITEM]}).status_code == 404
    assert teacher.get(WORKSPACE).json()["latest_run"] is None
    assert _writes(db) == before


def test_reject_invalid_or_unavailable_run_without_receipt(import_ready, packet_data, db):
    teacher = import_ready
    snap = _import(teacher, packet_data)
    command = _command(snap)
    before = _writes(db)
    for change in [{"purpose": "experiment"}, {"mode": "replay"}, {"strategy": "assisted"},
                   {"strategy": "assisted", "mode": "live"}, {"mode": "live"}, {"dataset": "demo"},
                   {"request_id": 1}, {"request_id": " "}, {"request_id": "r" * 129}]:
        assert _post(teacher, RUNS, {**command, **change}).status_code == 422, change
    for value in [True, 0, "-1", 2**63, str(2**63), float(snap), None]:
        assert _post(teacher, RUNS, _command(value)).status_code == 422, value
    for body in [[command], {k: v for k, v in command.items() if k != "mode"}]:
        assert _post(teacher, RUNS, body).status_code == 422
    assert _writes(db) == before
    assert _post(teacher, RUNS, command).status_code == 202


def test_replay_is_demo_only_and_does_not_accept_client_scripts(import_ready, packet_data, db):
    teacher = import_ready
    snap = _import(teacher, packet_data)
    body = _command(snap) | {"strategy": "assisted", "mode": "replay"}
    assert _post(teacher, RUNS, body | {"replay": [{"action": "defer"}]}).status_code == 422
    db.execute(text("UPDATE snapshot SET dataset='dev' WHERE work_id='W01'"))
    assert _post(teacher, RUNS, body).status_code == 422
    db.execute(text("UPDATE snapshot SET dataset='demo' WHERE work_id='W01'"))
    accepted = _post(teacher, RUNS, body)
    assert accepted.status_code == 202
    run = teacher.get(f"{RUNS}/{accepted.json()['run_id']}").json()
    assert run["mode"] == "replay" and run["strategy"] == "assisted"
    assert run["plan"]["model_calls"] == 2 and run["plan"]["method_limit"] == 1
    assert run["plan"]["request_limit"] == 60
    assert "replies" not in str(run) and "把三个数" not in str(run)
    assert _post(teacher, RUNS, _command(snap)).status_code == 409


def test_both_posts_require_csrf_and_unambiguous_json(import_ready, packet_data, db):
    teacher = import_ready
    snap = _import(teacher, packet_data)
    before = _writes(db)
    headers = _headers(teacher)
    for path, body, key in [
        (RUNS, _command(snap), '"request_id":'),
        (f"/api/snapshots/{snap}/preview", {"items": [ITEM]}, '"point_id":'),
    ]:
        for invalid in [{"Origin": headers["Origin"]}, {**headers, "Origin": "https://other.example"}]:
            assert teacher.post(path, headers=invalid, json=body).status_code == 403
        raw = json.dumps(body)
        duplicate = raw.replace(key, key + '"private-value",' + key, 1)
        for content_type, content in [("text/plain", raw), ("application/json", duplicate)]:
            response = teacher.post(path, headers={**headers, "Content-Type": content_type}, content=content)
            assert response.status_code == 422 and "private-value" not in response.text
    assert _writes(db) == before


def test_preview_scores_only_selected_answers_without_writes(import_ready, packet_data, db):
    teacher = import_ready
    packet_data["submissions"][0]["answers"][0]["raw_value"] = "5.0"
    snap = _import(teacher, packet_data)
    selected = [ITEM, {"sub_id": "B02", "point_id": "Q1"}, {"sub_id": "B02", "point_id": "Q3b"}]
    before = _writes(db)
    response = _post(teacher, f"/api/snapshots/{snap}/preview", {"items": selected})
    assert response.status_code == 200
    data = response.json()
    assert data["snap_id"] == snap and "run_id" not in data
    assert len(data["items"]) == 3
    assert {(i["sub_id"], i["point_id"], i["status"], i["raw_value"], i["standard"],
             i["max_score"], i["score"]) for i in data["items"]} == {
        ("B01", "Q1", "answered", "5.0", "5", "2", "2"),
        ("B02", "Q1", "answered", "4", "5", "2", "0"),
        ("B02", "Q3b", "blank", None, "5.5", "3", "0"),
    }
    assert all(item["basis"] for item in data["items"])
    item = data["items"][-1]
    assert (item["question_id"], item["point_id"], item["concept_id"]) == ("Q3", "Q3b", "K2")
    assert _writes(db) == before


def test_preview_rejects_entire_invalid_selection(import_ready, packet_data, db):
    teacher = import_ready
    snap = _import(teacher, packet_data)
    path = f"/api/snapshots/{snap}/preview"
    before = _writes(db)
    for items in [[], [ITEM, ITEM], [ITEM, {**ITEM, "sub_id": "B99"}],
                  [ITEM, {**ITEM, "point_id": "Q99"}], [{**ITEM, "score": "2"}], [None]]:
        assert _post(teacher, path, {"items": items}).status_code == 422, items
    assert _post(teacher, path, {"items": [ITEM], "request_id": "start-1"}).status_code == 422
    assert _writes(db) == before
