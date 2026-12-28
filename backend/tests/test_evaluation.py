from contextlib import ExitStack, contextmanager

import pytest
from sqlalchemy import text

from app import worker
from app.main import build_app
from conftest import logged_in
from ops.blind_review import prepare
from test_runs import post


pytestmark = pytest.mark.postgres


def test_evaluation_registers_separate_workflow(db_engine, auth_settings):
    app = build_app(db_engine, auth_settings)
    routes = {(path, method.upper()) for path, methods in app.openapi()["paths"].items()
              for method in methods}
    assert {
        ("/api/snapshots/{snap_id}/references", "GET"),
        ("/api/snapshots/{snap_id}/references", "POST"),
        ("/api/snapshots/{snap_id}/experiment-pairs", "POST"),
        ("/api/snapshots/{snap_id}/evaluations", "POST"),
        ("/api/evaluations/{batch_id}/items", "GET"),
        ("/api/evaluations/{batch_id}/ratings", "POST"),
        ("/api/evaluations/{batch_id}/ratings/seal", "POST"),
        ("/api/evaluations/{batch_id}/edits", "POST"),
        ("/api/evaluations/{batch_id}/seal", "POST"),
        ("/api/evaluations/{batch_id}/results", "GET"),
    } <= routes


@pytest.fixture
def synthetic_evaluation(server, db_engine, accounts):
    with db_engine.begin() as db:
        db.execute(text("UPDATE member SET can_adjust=true WHERE user_id='T02'"))
        db.execute(text("""
            INSERT INTO member (user_id, class_id, role) VALUES ('T03', 'C01', 'teacher')
        """))
        snap_id = prepare(db, "T01", "T02")["snap_id"]
    try:
        with ExitStack() as clients:
            roles = [clients.enter_context(contextmanager(logged_in)(server, accounts, user_id))
                     for user_id in ("T01", "T02", "T03", "U01")]
            yield snap_id, roles
    finally:
        with db_engine.begin() as db:
            params = {"snap": int(snap_id)}
            db.execute(text("""
                DELETE FROM candidate_review WHERE run_id IN
                    (SELECT run_id FROM analysis_run WHERE snap_id=:snap)
            """), params)
            db.execute(text("DELETE FROM blind_batch WHERE snap_id=:snap"), params)
            db.execute(text("DELETE FROM teacher_ref WHERE snap_id=:snap"), params)


def _result(response, expected=200):
    assert response.status_code == expected, response.text
    return response.json()


def _submit(user, path, request_id, expected=200, **data):
    return _result(post(user, path, {"request_id": request_id, **data}), expected)


def _blind_items(reviewer, batch_path, phase):
    payload = _result(reviewer.get(f"{batch_path}/items"))
    assert set(payload) == {"phase", "rev", "items"}
    assert payload["phase"] == phase
    for item in payload["items"]:
        expected = {"token", "answer", "rubric", "candidate", "rating"}
        if phase != "rating":
            expected.add("edit")
            assert set(item["edit"]) == {"score", "public_basis", "diagnosis", "diagnosis_unknown", "advice"}
            if item["edit"]["diagnosis"] is not None:
                assert set(item["edit"]["diagnosis"]) == {"category", "quote"}
        assert set(item) == expected
        assert set(item["answer"]) == {"raw_value", "process"}
        assert set(item["rubric"]) == {"prompt", "standard", "max_score", "methods"}
        if item["candidate"] is not None:
            assert set(item["candidate"]) == {"category", "advice", "evidence"}
            assert set(item["candidate"]["evidence"]) == {"field", "start", "end", "quote"}
    return payload


def test_frozen_references_and_anonymous_ratings_with_real_worker(synthetic_evaluation, db_engine):
    snap_id, (operator, reviewer, other_teacher, student) = synthetic_evaluation
    snapshot = f"/api/snapshots/{snap_id}"
    refs_url, pair_url, batch_url = (f"{snapshot}/{part}" for part in
                                     ("references", "experiment-pairs", "evaluations"))
    workspace_url = "/api/works/W01/workspace"
    baseline_workspace = _result(operator.get(workspace_url))
    for other in (operator, other_teacher, student):
        assert other.get(refs_url).status_code == 404
    assert operator.get(workspace_url, params={"snap_id": snap_id}).status_code == 404
    assert reviewer.get(f"{snapshot}/review-inputs").status_code == 404
    items = _result(reviewer.get(refs_url))["items"]
    assert len(items) == 9
    for item in items:
        assert {"raw_value", "process", "prompt", "standard", "max_score"} <= item.keys()
        assert set(item) <= {"sub_id", "point_id", "question_id", "raw_value",
                             "process", "prompt", "standard", "max_score", "methods"}
    disputed = next(item for item in items if item["sub_id"] == "B02" and item["point_id"] == "Q1")
    assert disputed["process"] == "(2+4+9)÷3=4"
    assert disputed["standard"] == "5"
    label_evidence = {"status": "supported", "basis": "已列对式子，最终商写成了 4"}
    labels = [{"sub_id": item["sub_id"], "point_id": item["point_id"], "score": "0.5",
               "evidence": label_evidence if item == disputed else {"status": "undetermined"}}
              for item in items]
    _submit(operator, pair_url, "pair-early", 409, pair_id="P1")
    _submit(reviewer, refs_url, "missing-answer", 422, items=labels[:-1])
    _submit(operator, refs_url, "operator-save", 404, items=labels)
    freeze = _submit(reviewer, refs_url, "freeze", 201, items=labels)
    assert freeze == {"snap_id": snap_id, "frozen": 9}
    assert _submit(reviewer, refs_url, "freeze", 201, items=labels[::-1]) == freeze
    replacements = [{**item, "score": "1", "evidence": {"status": "undetermined"}}
                    if item["evidence"] == label_evidence else item for item in labels]
    _submit(reviewer, refs_url, "replace", 409, items=replacements)
    _submit(reviewer, pair_url, "self-start", 404, pair_id="P1")
    first = _submit(operator, pair_url, "create-p1", 202, pair_id="P1")
    second = _submit(operator, pair_url, "create-p2", 202, pair_id="P2")
    _submit(operator, batch_url, "before-worker", 409, pair_ids=["P1"])

    run_ids = {int(run["run_id"]) for pair in (first, second) for run in pair["runs"]}
    with worker.worker_session(db_engine) as db:
        claimed = set()
        for _ in run_ids:
            run_id = worker.claim(db)
            assert run_id in run_ids - claimed
            worker.execute(db, run_id)
            claimed.add(run_id)
        assert worker.claim(db) is None
    for run_id in run_ids:
        for user in (operator, reviewer, other_teacher, student):
            assert user.get(f"/api/runs/{run_id}").status_code == 404

    batch_id = _submit(operator, batch_url, "blind-p1", 201, pair_ids=["P1"])["batch_id"]
    second_id = _submit(operator, batch_url, "blind-p2", 201, pair_ids=["P2"])["batch_id"]
    _submit(operator, batch_url, "overlap", 409, pair_ids=["P1", "P2"])
    batch_path = f"/api/evaluations/{batch_id}"
    second_path = f"/api/evaluations/{second_id}"
    for other in (operator, other_teacher, student):
        assert other.get(f"{batch_path}/items").status_code == 404
    assert operator.get(f"{batch_path}/results").status_code == 409
    assert reviewer.get(f"{batch_path}/results").status_code == 404

    rating_view = _blind_items(reviewer, batch_path, "rating")
    assert rating_view["rev"] == 1 and len(rating_view["items"]) == 3
    assert _blind_items(reviewer, batch_path, "rating") == rating_view
    duplicates = [item for item in rating_view["items"] if item["answer"]["process"] == disputed["process"]]
    assert len(duplicates) == 2 and duplicates[0]["token"] != duplicates[1]["token"]
    assert any(item["candidate"]["category"] == "mean_for_median" for item in rating_view["items"])
    token_a, token_b = (item["token"] for item in duplicates)
    a = {"token": token_a, "evidence_ok": True, "cause_ok": False, "advice_ok": True}
    b = {"token": token_b, "evidence_ok": False, "cause_ok": True, "advice_ok": False}
    edit = {"token": token_a, "expected_rev": 1, "reason": "核对原答", "advice": "复算除法得出正确的商。"}
    _submit(reviewer, f"{batch_path}/edits", "edit-too-soon", 409, **edit)
    _submit(reviewer, f"{second_path}/ratings", "foreign-token", 404, **a)
    _submit(other_teacher, f"{batch_path}/ratings", "foreign-reviewer", 404, **a)
    _submit(student, f"{batch_path}/ratings", "student-rating", 404, **a)
    _submit(reviewer, f"{batch_path}/ratings", "direct-key", 422, **a, run_id=str(min(run_ids)))
    stored_a = _submit(reviewer, f"{batch_path}/ratings", "rate-a", **a)
    assert _submit(reviewer, f"{batch_path}/ratings", "rate-a", **a) == stored_a
    _submit(reviewer, f"{batch_path}/ratings", "replace-a", 409, **{**a, "cause_ok": True})
    _submit(reviewer, f"{batch_path}/ratings", "rate-b", **b)
    with db_engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM candidate_review")) == 2
        assert db.scalar(text("SELECT count(*) FROM draft")) == 0

    assert _submit(reviewer, f"{batch_path}/ratings/seal", "seal-ratings") == {"phase": "editing", "rev": 1}
    _submit(reviewer, f"{batch_path}/ratings", "late-rating", 409, **b)
    assert operator.get(f"{batch_path}/results").status_code == 409
    editing = _blind_items(reviewer, batch_path, "editing")
    assert len(editing["items"]) == 18
    no_candidate = next(item for item in editing["items"] if item["candidate"] is None)
    assert no_candidate["rating"] is None
    assert _submit(reviewer, f"{batch_path}/edits", "edit-candidate", **edit)["rev"] == 2
    manual_edit = {"token": no_candidate["token"], "expected_rev": 2, "reason": "教师单独复核",
                   "advice": "写出统计量定义并列出计算过程。"}
    _submit(reviewer, f"{batch_path}/edits", "stale-edit", 409, **{**manual_edit, "expected_rev": 1})
    assert _submit(reviewer, f"{batch_path}/edits", "edit-no-candidate", **manual_edit)["rev"] == 3
    edited = _blind_items(reviewer, batch_path, "editing")
    by_token = {item["token"]: item for item in edited["items"]}
    assert by_token[token_a]["edit"]["advice"] == edit["advice"]
    assert by_token[no_candidate["token"]]["edit"]["advice"] == manual_edit["advice"]
    assert by_token[token_a]["rating"] == stored_a["rating"]

    with db_engine.connect() as db:
        pointers = db.execute(text("""
            SELECT active_draft_id, current_release_id FROM assignment WHERE work_id='W01'
        """)).one()
        drafts = db.scalars(text("SELECT draft_id FROM draft ORDER BY draft_id")).all()
        assert pointers == (None, None) and drafts
        assert db.scalar(text("SELECT count(*) FROM personal_report")) == 0
    for draft in drafts:
        assert operator.get(f"/api/drafts/{draft}").status_code == 404
        assert reviewer.get(f"/api/drafts/{draft}").status_code == 404
        _submit(operator, f"/api/drafts/{draft}/publish", f"publish-{draft}", 404, expected_rev=2)
    assert _result(operator.get(workspace_url)) == baseline_workspace
    assert student.get("/api/me/reports/W01").status_code == 404

    assert _submit(reviewer, f"{batch_path}/seal", "seal-edits") == {"phase": "sealed", "rev": 3}
    _submit(reviewer, f"{batch_path}/edits", "late-edit", 409, **{**edit, "expected_rev": 3})
    assert reviewer.get(f"{batch_path}/results").status_code == 404
    assert other_teacher.get(f"{batch_path}/results").status_code == 404
    _blind_items(reviewer, batch_path, "sealed")
    report = _result(operator.get(f"{batch_path}/results"))
    assert report["phase"] == "sealed" and report["sealed_at"] and report["reviewer_id"] == "T02"
    assert len(report["references"]) == 9
    saved_label = next(row for row in report["references"]
                       if (row["sub_id"], row["point_id"]) == ("B02", "Q1"))
    assert saved_label["score"] == "0.5" and saved_label["evidence"] == label_evidence
    unmasked = {item["token"]: item for item in report["items"]}
    assert {item["token"] for item in report["items"] if item["rating"] is not None} == {token_a, token_b}
    assert unmasked[token_a]["rating"] == stored_a["rating"]
    assert unmasked[token_b]["rating"] == {k: b[k] for k in b if k != "token"}
    assert {unmasked[token]["strategy"] for token in (token_a, token_b)} == {"rule_only", "assisted"}
    assert unmasked[no_candidate["token"]]["candidate"] is None
    assert sum(item["candidate"] is not None and item["rating"] is None for item in report["items"]) == 1
    assert [event["request_id"] for event in report["events"]] == ["edit-candidate", "edit-no-candidate"]
    assert {event["reason"] for event in report["events"]} == {edit["reason"], manual_edit["reason"]}
