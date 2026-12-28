"""Practice checks the current personal release without writing any grades."""

from contextlib import ExitStack, contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from conftest import logged_in
from test_drafts import CREATE, EDIT, draft, headers, patch, post, read, reviewer, run_id, snap
from test_publish import approve, publish

pytestmark = pytest.mark.postgres
MINE = "/api/me/reports/W01"
PRACTICE = MINE + "/practice"
CLASS = "/api/works/W01/published"
PROMPT = "计算 2、4、9 的中位数。"
TEMPLATE = "mean_median_three_v1"
session = contextmanager(logged_in)


def check(student, point, answer, release=1):
    return post(student, PRACTICE, dict(point_id=point, release_no=release, answer=answer))


def test_practice_uses_exact_decimals_for_lost_and_blank_points_without_writing_scores(
        teacher, draft, server, accounts):
    assert publish(teacher, draft, approve(teacher, draft)).status_code == 201
    with session(server, accounts, "U02") as student:
        personal = read(student, MINE)
        group = read(teacher, CLASS)
        for point, answer, correct in (
                ("Q1", "+05.000", True), ("Q1", "5.0000000000000001", False),
                ("Q3b", "5.50", True), ("Q3b", "5", False)):
            response = check(student, point, answer)
            assert response.status_code == 200, response.text
            assert response.json() == {"correct": correct}
            assert response.headers["cache-control"] == "no-store"
        assert check(student, "Q2", "4").status_code == 404
        assert check(student, "unknown", "4").status_code == 404
        assert read(student, MINE) == personal
        assert read(teacher, CLASS) == group


def test_practice_requires_current_owner_session_csrf_and_object_shape(
        teacher, draft, server, accounts, db_engine):
    body = dict(point_id="Q1", release_no=1, answer="5")
    with ExitStack() as stack:
        student = stack.enter_context(session(server, accounts, "U02"))
        other = stack.enter_context(session(server, accounts, "U03"))
        anon = stack.enter_context(TestClient(server, base_url="https://testserver"))
        assert post(student, PRACTICE, body).status_code == 404
        assert publish(teacher, draft, approve(teacher, draft)).status_code == 201
        assert anon.post(PRACTICE, json=body).status_code == 401
        assert post(teacher, PRACTICE, body).status_code == 403
        assert student.post(PRACTICE, json=body).status_code == 403
        for fields in ({"answer": 5}, {"answer": "5e0"}, {"release_no": True},
                       {"release_no": "1"}, {"sub_id": "B03"}, {"snap_id": "1"}):
            assert post(student, PRACTICE, body | fields).status_code == 422
        duplicate = '{"point_id":"Q1","point_id":"Q2","release_no":1,"answer":"5"}'
        response = student.post(PRACTICE, content=duplicate,
                                headers=headers(student) | {"Content-Type": "application/json"})
        assert response.status_code == 422
        assert post(student, PRACTICE + "?sub_id=B03", body).status_code == 422
        with db_engine.begin() as db:
            db.execute(text("UPDATE member SET class_id='C02',student_code='S02' WHERE user_id='U03'"))
        try:
            with session(server, accounts, "U03") as cross_class:
                assert post(cross_class, PRACTICE, body).status_code == 404
            old_headers = {"Origin": "https://testserver",
                           "X-CSRF-Token": student.get("/api/session").json()["csrf_token"]}
            with db_engine.begin() as db:
                db.execute(text("UPDATE member SET enabled=false WHERE user_id='U02'"))
            assert student.post(PRACTICE, json=body, headers=old_headers).status_code == 401
            assert other.post(PRACTICE, json=body).status_code == 401
        finally:
            with db_engine.begin() as db:
                db.execute(text("UPDATE member SET class_id='C01',student_code='S03' WHERE user_id='U03'"))


def test_practice_keeps_current_release_during_correction_and_then_rejects_old_version(
        reviewer, draft, server, accounts):
    first = publish(reviewer, draft, approve(reviewer, draft))
    assert first.status_code == 201, first.text
    correction = post(reviewer, CREATE, dict(request_id="practice-correction",
                                            base_draft_id=first.json()["draft_id"]))
    assert correction.status_code == 201, correction.text
    second = "/api/drafts/" + correction.json()["draft_id"]
    assert patch(reviewer, second, EDIT | {"score": "2"}).status_code == 200
    with session(server, accounts, "U02") as student:
        assert check(student, "Q1", "5").json() == {"correct": True}
        result = publish(reviewer, second, approve(reviewer, second), "practice-second")
        assert result.status_code == 201, result.text
        assert check(student, "Q1", "5").status_code == 409
        assert check(student, "Q1", "5", release=2).status_code == 404
        assert read(student, MINE)["report"]["earned"] == "7"


@pytest.mark.parametrize(("dataset", "purpose", "prompt", "standard", "template", "expected"), [
    ("demo", "design_example", PROMPT, "4", TEMPLATE, {"Q2": TEMPLATE}),
    ("demo", "design_example", PROMPT, "4", None, None),
    ("dev", "design_example", PROMPT, "4", TEMPLATE, None),
    ("demo", "different_purpose", PROMPT, "4", TEMPLATE, None),
    ("demo", "design_example", "计算 1、4、9 的中位数。", "4", TEMPLATE, None),
    ("demo", "design_example", PROMPT, "5", TEMPLATE, None),
])
def test_template_requires_frozen_demo_authorization_and_matching_material(
        teacher, draft, server, accounts, db_engine, dataset, purpose, prompt, standard, template, expected):
    assert publish(teacher, draft, approve(teacher, draft)).status_code == 201
    with db_engine.begin() as db:
        # Exercise single-field snapshot mismatches without rewriting any report or changing its pointer.
        db.execute(text("""
            UPDATE snapshot SET dataset=:dataset,
                manifest=jsonb_set(jsonb_set(jsonb_set(jsonb_set(manifest,
                    '{purpose}', to_jsonb(CAST(:purpose AS text))), '{questions,1,prompt}',
                    to_jsonb(CAST(:prompt AS text))), '{points,1,standard}',
                    to_jsonb(CAST(:standard AS text))), '{points,1,practice_template}',
                    coalesce(to_jsonb(CAST(:template AS text)), 'null'::jsonb))
        """), dict(dataset=dataset, purpose=purpose, prompt=prompt, standard=standard, template=template))
    with session(server, accounts, "U02") as student:
        person = read(student, MINE)
    assert read(teacher, CLASS + "/submissions/B02") == person
    if expected is None:
        assert "practice_templates" not in person
    else:
        assert person["practice_templates"] == expected
