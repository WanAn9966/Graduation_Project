"""Authorization and public fields of frozen reports over independent HTTP sessions."""

import json
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from conftest import logged_in
from test_drafts import draft, item, patch, post, read, run_id, snap
from test_publish import approve, publish

pytestmark = pytest.mark.postgres
MINE = "/api/me/reports/W01"
CLASS = "/api/works/W01/published"
PERSON = CLASS + "/submissions/B02"
session = contextmanager(logged_in)


def test_no_report_before_publication_and_no_anonymous_access(teacher, draft, server, accounts):
    with TestClient(server, base_url="https://testserver") as anon:
        for path in (MINE, CLASS, PERSON):
            assert anon.get(path).status_code == 401
    with session(server, accounts, "U02") as student:
        assert student.get(MINE).status_code == 404
        assert teacher.get(CLASS).status_code == teacher.get(PERSON).status_code == 404


def test_only_assigned_teacher_can_select_submissions(teacher, draft, server, accounts, db_engine):
    rev = approve(teacher, draft)
    assert publish(teacher, draft, rev).status_code == 201
    assert teacher.get(MINE).status_code == 403
    assert teacher.get(PERSON + "-unknown").status_code == 404
    with session(server, accounts, "T02") as other, session(server, accounts, "U01") as student:
        assert publish(other, draft, rev).status_code == 404
        assert publish(student, draft, rev).status_code == 403
        for path in (CLASS, PERSON):
            assert other.get(path).status_code == 404
            assert student.get(path).status_code == 403
        for query in ("student_code=S02", "sub_id=B02", "release_no=1", "draft_id=1"):
            assert student.get(f"{MINE}?{query}").status_code == 422
        assert student.get(MINE).status_code == 200
        with db_engine.begin() as db:
            db.execute(text("UPDATE assignment SET teacher_id='T02' WHERE work_id='W01'"))
        assert publish(teacher, draft, rev).status_code == 404
        assert teacher.get(PERSON).status_code == 404 and other.get(PERSON).status_code == 200
        with db_engine.begin() as db:
            db.execute(text("UPDATE member SET enabled=false WHERE user_id IN ('U01','T01')"))
        assert student.get(MINE).status_code == teacher.get(PERSON).status_code == 401
        assert publish(teacher, draft, rev).status_code == 401


def test_public_projection_excludes_rejected_candidate_and_other_answers(teacher, draft, server, accounts):
    candidate = item(read(teacher, draft))["candidate"]
    change = dict(request_id="dismiss", expected_rev=1, reason="内部记录：不采纳原候选",
                  diagnosis="unknown", public_basis="结果有误，列式已记录。", advice="核对最后的除法。")
    assert patch(teacher, draft, change).status_code == 200
    assert publish(teacher, draft, approve(teacher, draft)).status_code == 201
    with session(server, accounts, "U02") as student:
        response = student.get(MINE)
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        value = response.json()
    assert value == read(teacher, PERSON)
    assert set(value) == {"work_id", "release_no", "published_at", "report", "items", "practice_templates", "concept_names"}
    assert value["practice_templates"] == {"Q2": "mean_median_three_v1"}
    assert value["concept_names"] == {"K1": "算术平均数", "K2": "中位数"}
    assert value["work_id"] == "W01" and value["release_no"] == 1 and value["published_at"]
    assert [i["point_id"] for i in value["items"]] == ["Q1", "Q2", "Q3a", "Q3b"]
    for row in value["items"]:
        assert set(row) == {"point_id", "question_id", "concept_id", "prompt", "status", "raw_value",
                            "process", "score", "max_score", "public_basis", "advice"}
    first, _, _, blank = value["items"]
    assert first["process"] == "(2+4+9)÷3=4" and first["raw_value"] == "4"
    assert first["public_basis"] == change["public_basis"] and first["advice"] == change["advice"]
    assert blank["status"] == "blank" and blank["raw_value"] is None
    report = value["report"]
    assert report["earned"] == "5" and "by_student" not in report
    median = report["by_concept"]["K2"]
    assert median["point_coverage"] == [1, 2] and median["earned"] == median["answered_max"] == "2"
    content = json.dumps(value, ensure_ascii=False)
    for private in (change["reason"], candidate["advice"], "把三个数相加再除以 3",
                    "U01", "U03", "B01", "B03", "S01", "S03", "trace", "candidate", "standard"):
        assert private not in content


def test_other_snapshot_cannot_authorize_a_reassigned_student_code(
        teacher, draft, server, accounts, db_engine, packet_data):
    assert publish(teacher, draft, approve(teacher, draft)).status_code == 201
    with db_engine.begin() as db:
        # Both accounts still see W01 in the catalog via a later, unpublished snapshot.
        db.execute(text("UPDATE member SET student_code='S04' WHERE user_id='U01'"))
        db.execute(text("UPDATE member SET student_code='S01' WHERE user_id='U02'"))
        db.execute(text("UPDATE member SET student_code='S02' WHERE user_id='U01'"))
    profile = server.state.imports["W01"]
    profile.manifest = profile.manifest.model_copy(update={"manifest_id": "M02"})
    later = post(teacher, "/api/works/W01/imports",
                 dict(request_id="rebound", packet=packet_data | {"manifest_id": "M02"}))
    assert later.status_code == 201, later.text
    for uid in ("U01", "U02"):
        with session(server, accounts, uid) as student:
            assert student.get("/api/works/W01").status_code == 200
            assert student.get(MINE).status_code == 404
    with session(server, accounts, "U03") as unaffected:
        assert read(unaffected, MINE)["report"]["earned"] == "5"


def test_teacher_can_read_an_imported_dot_segment_without_path_normalization(
        teacher, server, accounts, db_engine, packet_data):
    from test_policy_runs import execute
    from test_runs import submit

    server.state.imports["W01"].manifest.submitted[1].sub_id = ".."
    packet_data["submissions"][1]["sub_id"] = ".."
    saved = post(teacher, "/api/works/W01/imports", dict(request_id="load", packet=packet_data))
    assert saved.status_code == 201
    rid = submit(teacher, saved.json()["snap_id"], "run")["run_id"]
    execute(db_engine, int(rid))
    result = post(teacher, "/api/works/W01/drafts", dict(request_id="draft", run_id=rid))
    path = "/api/drafts/" + result.json()["draft_id"]
    assert publish(teacher, path, approve(teacher, path)).status_code == 201
    with session(server, accounts, "U02") as student:
        endpoint = CLASS + "/submissions?sub_id=.."
        assert read(teacher, endpoint) == read(student, MINE)
        assert student.get(endpoint).status_code == 403


def test_other_class_teacher_and_same_code_student_cannot_read_current_release(
        teacher, draft, server, accounts, db_engine):
    rev = approve(teacher, draft)
    receipt = publish(teacher, draft, rev)
    assert receipt.status_code == 201
    with db_engine.begin() as db:
        db.execute(text("UPDATE member SET class_id='C02' WHERE user_id='T02'"))
        db.execute(text("UPDATE member SET class_id='C02',student_code='S02' WHERE user_id='U03'"))
    try:
        with session(server, accounts, "T02") as other, session(server, accounts, "U03") as student:
            assert other.get(CLASS).status_code == other.get(PERSON).status_code == 404
            assert publish(other, draft, rev, "foreign").status_code == 404
            assert student.get(MINE).status_code == 404
        with session(server, accounts, "U02") as owner:
            assert read(owner, MINE) == read(teacher, PERSON)
    finally:
        with db_engine.begin() as db:
            db.execute(text("UPDATE member SET class_id='C01' WHERE user_id='T02'"))
            db.execute(text("UPDATE member SET class_id='C01',student_code='S03' WHERE user_id='U03'"))
