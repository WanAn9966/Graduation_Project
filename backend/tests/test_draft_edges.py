"""Committed draft transitions across teachers, runs and request receipts."""

import pytest
from sqlalchemy import text

from conftest import logged_in
from test_drafts import (BLANK, CREATE, EDIT, FULL, TARGET, confirm, draft, headers, item,
                         patch, post, read, reviewer, run_id, snap)

pytestmark = pytest.mark.postgres


@pytest.fixture
def successor(server, accounts):
    yield from logged_in(server, accounts, "T02")


def test_replacement_checks_both_old_id_and_revision_then_archives_once(reviewer, draft, run_id, db_engine):
    assert patch(reviewer, draft).status_code == 200
    old_id = draft.rsplit("/", 1)[1]
    body = dict(run_id=run_id, request_id="replace", replace_draft_id=old_id, expected_rev=2)
    assert post(reviewer, CREATE, body | {"expected_rev": 1}).status_code == 409
    assert read(reviewer, draft)["state"] == "reviewing"
    result = post(reviewer, CREATE, body)
    assert result.status_code == 201, result.text
    new_id = result.json()["draft_id"]
    assert new_id != old_id and post(reviewer, CREATE, body).json() == result.json()
    assert post(reviewer, CREATE, body | {"request_id": "stale-id", "expected_rev": 1}).status_code == 409
    original = post(reviewer, CREATE, dict(run_id=run_id, request_id="create"))
    assert original.status_code == 201 and original.json()["draft_id"] == old_id
    old = read(reviewer, draft)
    assert old["state"] == "archived" and item(old)["score"] == "1"
    assert patch(reviewer, draft, EDIT | dict(request_id="late", expected_rev=2, score="2")).status_code == 409
    assert confirm(reviewer, draft, "late-ok", 2, "single", TARGET).status_code == 409
    assert item(read(reviewer, f"/api/drafts/{new_id}"))["score"] == "0"
    with db_engine.connect() as db:
        assert str(db.scalar(text("SELECT active_draft_id FROM assignment WHERE work_id='W01'"))) == new_id
        assert db.execute(text("""
            SELECT draft_id, related_draft_id FROM review_event
            WHERE actor_id='T01' AND request_id='replace' AND action='replace'
        """)).all() == [(int(new_id), int(old_id))]


def test_new_teacher_inherits_draft_but_has_separate_request_ids(teacher, draft, successor, db_engine):
    assert confirm(teacher, draft, "check", 1, "single", TARGET).status_code == 200
    with db_engine.begin() as db:
        db.execute(text("UPDATE assignment SET teacher_id='T02' WHERE work_id='W01'"))
    assert confirm(teacher, draft, "check", 1, "single", TARGET).status_code == 404
    assert item(read(successor, draft))["ok_rev"] == 1
    change = dict(request_id="check", expected_rev=1, reason="补充说明", advice="先核对分子。")
    assert patch(successor, draft, change).status_code == 200
    changed = read(successor, draft)
    assert item(changed)["ok_rev"] is None and changed["rev"] == 2
    assert [e["actor_id"] for e in changed["events"] if e["action"] == "edit"] == ["T02"]


def test_run_request_id_cannot_be_reused_for_draft_creation(teacher, run_id, db_engine):
    assert post(teacher, CREATE, dict(run_id=run_id, request_id="start")).status_code == 409
    with db_engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM draft WHERE work_id='W01'")) == 0
        assert db.scalar(text("SELECT active_draft_id FROM assignment WHERE work_id='W01'")) is None


def test_no_process_cannot_support_an_accepted_or_fabricated_diagnosis(teacher, draft):
    point = dict(sub_id="B02", point_id="Q2")
    before = read(teacher, draft)
    assert item(before, point)["candidate"] is None
    for index, diagnosis in enumerate(("accept", {"code": "calculation", "evidence": "虚构步骤"})):
        change = dict(request_id=f"diagnosis-{index}", expected_rev=1, reason="核对过程", diagnosis=diagnosis)
        assert patch(teacher, draft, change, point).status_code == 422
    assert read(teacher, draft) == before


def test_item_identifiers_alone_do_not_count_as_edits(teacher, draft):
    before = read(teacher, draft)
    body = dict(request_id="empty", expected_rev=1, reason="仅指定评分点")
    assert patch(teacher, draft, body).status_code == 422
    response = teacher.patch(draft + "/items", json=TARGET | body, headers=headers(teacher))
    assert response.status_code == 422
    assert read(teacher, draft) == before


def test_preview_preserves_small_losses_as_decimal_strings(reviewer, draft):
    response = patch(reviewer, draft, EDIT | {"score": "1.99999999"})
    assert response.status_code == 200
    report = response.json()["report"]
    assert report["by_concept"]["K1"]["lost"] == "0.00000001"
    assert report["by_student"]["B02"]["lost"] == "0.00000001"
    assert read(reviewer, draft)["report"] == report


def test_unknown_without_candidate_survives_reopening_and_retries_until_rescored(reviewer, draft):
    key = dict(sub_id="B01", point_id="Q2")
    initial = item(read(reviewer, draft), key)
    assert initial["candidate"] is None and initial["diagnosis"] is None
    assert confirm(reviewer, draft, "checked", 1, "single", key).status_code == 200
    change = dict(request_id="unknown", expected_rev=1, reason="现有过程不足以归因", diagnosis="unknown")
    response = patch(reviewer, draft, change, key)
    assert response.status_code == 200 and response.json()["rev"] == 2
    assert initial["diagnosis_unknown"] is False
    reopened = read(reviewer, "/api/works/W01/drafts/active")
    row = item(reopened, key)
    assert row["diagnosis"] is None and row["diagnosis_unknown"] is True
    assert row["item_rev"] == 2 and row["ok_rev"] is None
    event = reopened["events"][-1]
    assert event["reason"] == change["reason"]
    assert event["before_data"]["diagnosis_unknown"] is False
    assert event["after_data"]["diagnosis_unknown"] is True
    assert patch(reviewer, draft, change, key).json() == response.json()
    repeat = change | dict(request_id="repeat", expected_rev=2)
    assert patch(reviewer, draft, repeat, key).json()["rev"] == 2
    assert read(reviewer, draft) == reopened
    assert patch(reviewer, draft, EDIT | {"expected_rev": 2}, key).status_code == 200
    adjusted = item(read(reviewer, draft), key)
    assert adjusted["diagnosis"] is None and adjusted["diagnosis_unknown"] is False


def test_unknown_requires_an_answered_loss(teacher, draft):
    before = read(teacher, draft)
    for key in (BLANK, FULL):
        body = dict(request_id="unknown", expected_rev=1, reason="核对错因", diagnosis="unknown")
        assert patch(teacher, draft, body, key).status_code == 422
    assert read(teacher, draft) == before


def test_score_change_does_not_retain_incompatible_advice(reviewer, draft):
    assert item(read(reviewer, draft))["advice"]
    response = patch(reviewer, draft, EDIT | {"score": "2"})
    assert response.status_code == 200
    assert item(read(reviewer, draft))["advice"] is None


def test_invalidated_diagnosis_cannot_be_accepted_by_returning_to_partial_credit(reviewer, draft):
    assert patch(reviewer, draft, EDIT | {"score": "2"}).status_code == 200
    partial = EDIT | {"expected_rev": 2, "request_id": "return", "public_basis": "重新按部分分计算"}
    assert patch(reviewer, draft, partial).status_code == 200
    assert item(read(reviewer, draft))["diagnosis"] is None
    assert confirm(reviewer, draft, "again", 3, "batch", TARGET).status_code == 422


def test_tampered_initial_evidence_aborts_draft_creation(teacher, run_id, db_engine):
    with db_engine.begin() as db:
        db.execute(text("""
            UPDATE mark SET candidate=jsonb_set(candidate, '{advice}', '"private"')
            WHERE run_id=:run AND outcome='rule'
        """), {"run": int(run_id)})
    response = post(teacher, CREATE, dict(run_id=run_id, request_id="invalid"))
    assert response.status_code == 409 and "private" not in response.text
    with db_engine.connect() as db:
        assert not db.scalar(text("SELECT count(*) FROM draft WHERE work_id='W01'"))
        assert not db.scalar(text("SELECT count(*) FROM review_event"))
        assert not db.scalar(text("SELECT count(*) FROM command_receipt WHERE request_id='invalid'"))


def test_body_identifiers_support_slashes_and_auditable_targets(
        server, teacher, packet_data, db_engine):
    from test_runs import submit
    from test_policy_runs import execute

    manifest = server.state.imports["W01"].manifest
    manifest.points[0].point_id = "Q/1"
    for sub in packet_data["submissions"]:
        sub["answers"][0]["point_id"] = "Q/1"
    response = post(teacher, "/api/works/W01/imports", {"request_id": "item", "packet": packet_data})
    rid = submit(teacher, response.json()["snap_id"], "run")["run_id"]
    execute(db_engine, int(rid))
    draft_id = post(teacher, CREATE, {"run_id": rid, "request_id": "new"}).json()["draft_id"]
    path = "/api/drafts/" + draft_id
    key = {"sub_id": "B02", "point_id": "Q/1"}
    data = dict(request_id="edit", expected_rev=1, reason="补充建议", advice="复算均值。")
    change = teacher.patch(path + "/items", json=key | data, headers=headers(teacher))
    assert change.status_code == 200, change.text
    view = read(teacher, path)
    assert item(view, key)["advice"] == data["advice"]
    assert view["events"][-1]["params"]["point_id"] == "Q/1"


def test_teacher_can_revise_only_a_grounded_quote_and_dismiss_the_diagnosis(teacher, draft):
    evidence = item(read(teacher, draft))["candidate"]["evidence"]
    revision = dict(request_id="revise", expected_rev=1, reason="核对列式",
                    diagnosis={"category": "calculation_mismatch", "quote": evidence["quote"]})
    assert patch(teacher, draft, revision | {"diagnosis": dict(category="calculation_mismatch",
                                                               quote="其他人写的")}).status_code == 422
    assert patch(teacher, draft, revision).status_code == 200
    entry = item(read(teacher, draft))
    assert entry["diagnosis"]["source"] == "teacher"
    assert entry["diagnosis"]["evidence"] == evidence
    assert patch(teacher, draft, revision | dict(request_id="deny", expected_rev=2,
                                                diagnosis="unknown")).status_code == 200
    after = read(teacher, draft)
    assert item(after)["diagnosis"] is None and item(after)["candidate"]
    assert item(after)["diagnosis_unknown"] is True and item(after)["advice"] is None
    assert after["events"][-1]["params"]["diagnosis"] == "unknown"


def test_draft_includes_original_answer_and_no_other_students_context(teacher, draft):
    view = read(teacher, draft)
    target = item(view)
    assert target["process"] == "(2+4+9)÷3=4" and target["raw_value"] == "4"
    assert target["standard"] == "5" and "平均数" in target["prompt"]
    assert target["outcome"] == "rule"
    assert "script" not in str(view) and "live_calls" not in str(target["diagnosis"])


def test_recover_draft_without_knowing_id_and_inspect_original_before_change(teacher, draft):
    link = "/api/works/W01/drafts/active"
    assert read(teacher, link) == read(teacher, draft)
    assert read(teacher, link + "?snap_id=9223372036854775807")["draft_id"] is None
    assert patch(teacher, draft, dict(request_id="revise", expected_rev=1, reason="给出练习",
                                      advice="先验算 15 除以 3。")).status_code == 200
    row = read(teacher, link)
    assert row["rev"] == 2 and item(row)["initial_score"] == "0"
    assert row["events"][-1]["params"]["sub_id"] == TARGET["sub_id"]


def test_draft_leaves_the_published_path_closed_and_preserves_unconfirmed_items(teacher, draft):
    data = read(teacher, draft)
    assert read(teacher, draft + "/checks")["blockers"]
    assert not read(teacher, draft + "/checks")["can_publish"]
    assert all(r["ok_rev"] is None for r in data["items"])
    assert all("reason" not in row for row in data["items"])
    assert read(teacher, draft)["events"] == data["events"]


def test_other_assignment_is_rejected_before_loading_its_run(teacher, run_id, db_engine, monkeypatch):
    from app.services import drafts

    def forbidden(*args, **kwargs):
        pytest.fail("cross-assignment requests must not lock a second assignment")

    with db_engine.begin() as db:
        db.execute(text("""
            INSERT INTO assignment(work_id,class_id,teacher_id,course_code,title)
            VALUES ('W99','C01','T01','STAT','复核隔离检查')
        """))
    try:
        monkeypatch.setattr(drafts, "read_run", forbidden)
        response = post(teacher, "/api/works/W99/drafts", dict(request_id="cross", run_id=run_id))
        assert response.status_code == 404
        with db_engine.connect() as db:
            assert not db.scalar(text("SELECT count(*) FROM command_receipt WHERE request_id='cross'"))
    finally:
        with db_engine.begin() as db:
            db.execute(text("DELETE FROM assignment WHERE work_id='W99'"))


def test_openapi_documents_reviewer_fields_without_unresolved_refs(teacher, draft):
    routes = read(teacher, "/openapi.json")["paths"]
    for suffix, method in [("/items", "patch"), ("/items/{sub_id}/{point_id}", "patch"),
                           ("/confirmations", "post")]:
        schema = routes["/api/drafts/{draft_id}" + suffix][method]["requestBody"]["content"]["application/json"]["schema"]
        assert "$ref" not in str(schema)
        assert "expected_rev" in schema["required"]
        assert schema["additionalProperties"] is False
    publish = routes["/api/drafts/{draft_id}/publish"]["post"]
    command = publish["requestBody"]["content"]["application/json"]["schema"]
    assert set(command["required"]) == {"request_id", "expected_rev"}
    assert command["additionalProperties"] is False and "201" in publish["responses"]
