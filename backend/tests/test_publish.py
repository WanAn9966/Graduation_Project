"""Publish through committed HTTP requests, then verify independent classroom sessions."""

from contextlib import ExitStack, contextmanager
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.services.receipts import Command
from conftest import logged_in
from test_drafts import (CREATE, EDIT, TARGET, confirm, draft, headers, item, patch, post,
                         read, reviewer, run_id, snap)

pytestmark = pytest.mark.postgres
CLASS = "/api/works/W01/published"
PERSONAL = "/api/me/reports/W01"
WORKSPACE = "/api/works/W01/workspace"


def approve(user, path):
    view = read(user, path)
    rev = view["rev"]
    for row in view["items"]:
        key = dict(sub_id=row["sub_id"], point_id=row["point_id"])
        name = f"{view['draft_id']}-{rev}-{row['sub_id']}-{row['point_id']}"
        if Decimal(row["score"]) < Decimal(row["max_score"]) and not row["advice"]:
            edit = dict(request_id=f"fill-{name}", expected_rev=rev,
                        reason="内部复核记录", advice="请根据题意列出计算步骤，再验算结果。")
            result = user.patch(path + "/items", json=edit | key, headers=headers(user))
            assert result.status_code == 200, result.text
            rev = result.json()["rev"]
        result = confirm(user, path, f"one-{name}", rev, "single", key)
        assert result.status_code == 200, result.text
    result = confirm(user, path, f"all-{view['draft_id']}-{rev}", rev, "all")
    assert result.status_code == 200, result.text
    return rev


def publish(user, path, rev, request_id="publish"):
    return post(user, path + "/publish", dict(request_id=request_id, expected_rev=rev))


def test_atomic_release_rollback_lost_response_and_late_retry(
        reviewer, draft, server, accounts, db_engine, monkeypatch):
    with ExitStack() as sessions:
        students = [sessions.enter_context(contextmanager(logged_in)(server, accounts, uid))
                    for uid in ("U01", "U02", "U03")]

        def visible():
            group = read(reviewer, CLASS)
            people = [read(user, PERSONAL) for user in students]
            return group, people

        first_rev = approve(reviewer, draft)
        first = publish(reviewer, draft, first_rev)
        assert first.status_code == 201, first.text
        assert first.json()["release_no"] == 1
        group, people = visible()
        assert [r["release_no"] for r in [group, *people]] == [1] * 4
        assert group["report"]["earned"] == "18" and people[1]["report"]["earned"] == "5"
        assert all(r["published_at"] == first.json()["published_at"] for r in [group, *people])
        workspace = read(reviewer, WORKSPACE)
        assert workspace["current_release"]["release_no"] == 1 and "active_draft" not in workspace

        source = first.json()["draft_id"]
        correction = post(reviewer, CREATE, dict(request_id="correct", base_draft_id=source))
        assert correction.status_code == 201, correction.text
        second = "/api/drafts/" + correction.json()["draft_id"]
        assert patch(reviewer, second, EDIT).status_code == 200
        second_rev = approve(reviewer, second)
        assert visible() == (group, people)

        record = Command.record

        def interrupt(command, db, status, result):
            record(command, db, status, result)
            if command.action == "publish":
                assert db.scalar(text("SELECT count(*) FROM personal_report")) == 6
                raise RuntimeError("simulated pre-commit interruption")

        with monkeypatch.context() as fault:
            fault.setattr(Command, "record", interrupt)
            with pytest.raises(RuntimeError, match="pre-commit"):
                publish(reviewer, second, second_rev, "second")
        assert visible() == (group, people)
        assert read(reviewer, second + "/checks")["can_publish"]
        with db_engine.connect() as db:
            assert db.scalar(text("SELECT count(*) FROM personal_report")) == 3
            assert db.scalar(text("SELECT count(*) FROM draft WHERE state='published'")) == 1
            assert db.scalar(text("SELECT count(*) FROM review_event WHERE action='publish'")) == 1
            assert not db.scalar(text("SELECT 1 FROM command_receipt WHERE request_id='second'"))

        # The first successful reply is deliberately discarded.
        assert publish(reviewer, second, second_rev, "second").status_code == 201
        retry = publish(reviewer, second, second_rev, "second")
        assert retry.status_code == 201 and retry.json()["release_no"] == 2
        assert publish(reviewer, second, second_rev, "new-id").json() == retry.json()
        assert publish(reviewer, draft, first_rev).json() == first.json()
        assert publish(reviewer, draft, first_rev, "late").json() == first.json()
        assert publish(reviewer, draft, first_rev + 1, "wrong").status_code == 409
        assert publish(reviewer, second, second_rev, "late").status_code == 409
        group, people = visible()
        assert [r["release_no"] for r in [group, *people]] == [2] * 4
        assert group["report"]["earned"] == "19" and people[1]["report"]["earned"] == "6"
        assert group["report"]["by_concept"]["K1"]["rate"] == "90.0"
        assert read(reviewer, WORKSPACE)["current_release"]["release_no"] == 2
        assert read(reviewer, draft)["release_no"] == 1
        with db_engine.connect() as db:
            assert db.scalar(text("SELECT count(*) FROM personal_report")) == 6
            assert db.scalar(text("SELECT count(*) FROM review_event WHERE action='publish'")) == 2
            assert db.execute(text("""
                SELECT d.release_no, p.payload->'report'->>'earned'
                FROM personal_report p JOIN draft d USING (draft_id)
                WHERE p.sub_id='B02' ORDER BY d.release_no
            """)).all() == [(1, "5"), (2, "6")]


def test_publication_requires_confirmation_and_current_revision(teacher, draft):
    assert publish(teacher, draft, 1).status_code == 409
    rev = approve(teacher, draft)
    assert read(teacher, draft + "/checks")["can_publish"]
    edit = dict(request_id="more", expected_rev=rev, reason="核对", advice="先计算总和，再除以个数。")
    assert patch(teacher, draft, edit).status_code == 200
    assert publish(teacher, draft, rev).status_code == 409
    assert publish(teacher, draft, rev + 1).status_code == 409
    assert teacher.get(CLASS).status_code == 404
    assert confirm(teacher, draft, "again", rev + 1, "single", TARGET).status_code == 200
    assert confirm(teacher, draft, "all-again", rev + 1, "all").status_code == 200
    assert publish(teacher, draft, rev).status_code == 409
    assert publish(teacher, draft, rev + 1).status_code == 201
    assert patch(teacher, draft, edit | dict(request_id="after", expected_rev=rev + 1)).status_code == 409
    assert confirm(teacher, draft, "after-ok", rev + 1, "all").status_code == 409
    assert read(teacher, CLASS + "/submissions/B02")["report"]["earned"] == "5"


@pytest.mark.parametrize("sql", [
    "UPDATE draft_item SET ok_rev=NULL WHERE sub_id='B02' AND point_id='Q1'",
    "UPDATE draft_item SET advice=NULL WHERE sub_id='B02' AND point_id='Q1'",
    "DELETE FROM draft_item WHERE sub_id='B02' AND point_id='Q1'",
    "UPDATE analysis_run SET purpose='experiment',pair_id='P1',reviewer_id='T01'",
    "UPDATE snapshot SET dataset='eval'",
])
def test_publish_rechecks_sources_inside_the_transaction(teacher, draft, db_engine, sql):
    rev = approve(teacher, draft)
    with db_engine.begin() as db:
        db.execute(text(sql))
    assert publish(teacher, draft, rev).status_code in (404, 409)
    with db_engine.connect() as db:
        assert not db.scalar(text("SELECT 1 FROM personal_report"))
        assert not db.scalar(text("SELECT current_release_id FROM assignment WHERE work_id='W01'"))
        assert not db.scalar(text("SELECT 1 FROM command_receipt WHERE action='publish'"))


def test_publish_rejects_extra_fields_and_requires_csrf(teacher, draft):
    path = draft + "/publish"
    body = dict(expected_rev=1, request_id="denied")
    assert teacher.post(path, json=body).status_code == 403
    assert post(teacher, path, body | {"release_no": 10}).status_code == 422
    assert post(teacher, path, body | {"expected_rev": True}).status_code == 422
    duplicate = '{"request_id":"1","expected_rev":1,"expected_rev":2}'
    assert teacher.post(path, content=duplicate,
                        headers=headers(teacher) | {"Content-Type": "application/json"}).status_code == 422


def test_non_demo_replay_cannot_be_released_or_exposed(teacher, packet_data, db_engine):
    from test_policy_runs import execute
    from test_replay_runs import enqueue

    _, rid = enqueue(teacher, packet_data)
    execute(db_engine, rid)
    created = post(teacher, CREATE, dict(run_id=str(rid), request_id="build"))
    assert created.status_code == 201
    path = "/api/drafts/" + created.json()["draft_id"]
    rev = approve(teacher, path)
    with db_engine.begin() as db:
        db.execute(text("UPDATE snapshot SET dataset='dev' WHERE work_id='W01'"))
    assert publish(teacher, path, rev).status_code in (404, 409)
    assert teacher.get(CLASS).status_code == 404
    with db_engine.begin() as db:
        db.execute(text("UPDATE snapshot SET dataset='demo' WHERE work_id='W01'"))
    assert publish(teacher, path, rev).status_code == 201
    with db_engine.begin() as db:
        db.execute(text("UPDATE snapshot SET dataset='dev' WHERE work_id='W01'"))
    assert teacher.get(CLASS).status_code == 404
    assert teacher.get(CLASS + "/submissions/B01").status_code == 404
    assert publish(teacher, path, rev).status_code in (404, 409)


def test_publish_never_commits_a_partial_set_of_personal_reports(teacher, draft, db_engine):
    rev = approve(teacher, draft)
    # A database trigger silently skipping a row must also block the pointer switch.
    with db_engine.begin() as db:
        db.execute(text("""
            CREATE FUNCTION skip_one_report() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                IF NEW.sub_id='B03' THEN RETURN NULL; END IF;
                RETURN NEW;
            END $$
        """))
        db.execute(text("""
            CREATE TRIGGER skip_one BEFORE INSERT ON personal_report
            FOR EACH ROW EXECUTE FUNCTION skip_one_report()
        """))
    try:
        assert publish(teacher, draft, rev).status_code == 409
        assert teacher.get(CLASS).status_code == 404
        with db_engine.connect() as db:
            assert not db.scalar(text("SELECT 1 FROM personal_report"))
    finally:
        with db_engine.begin() as db:
            db.execute(text("DROP TRIGGER skip_one ON personal_report"))
            db.execute(text("DROP FUNCTION skip_one_report()"))
    assert publish(teacher, draft, rev).json()["release_no"] == 1


def test_pointer_switch_must_succeed_before_recording_publication(teacher, draft, db_engine):
    rev = approve(teacher, draft)
    with db_engine.begin() as db:
        db.execute(text("""
            CREATE FUNCTION skip_switch() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN RETURN NULL; END $$
        """))
        db.execute(text("""
            CREATE TRIGGER skip_switch BEFORE UPDATE OF current_release_id ON assignment
            FOR EACH ROW EXECUTE FUNCTION skip_switch()
        """))
    try:
        assert publish(teacher, draft, rev).status_code == 409
        assert read(teacher, draft + "/checks")["can_publish"]
        with db_engine.connect() as db:
            assert not db.scalar(text("SELECT 1 FROM personal_report"))
            assert not db.scalar(text("SELECT 1 FROM review_event WHERE action='publish'"))
            assert not db.scalar(text("SELECT 1 FROM command_receipt WHERE action='publish'"))
    finally:
        with db_engine.begin() as db:
            db.execute(text("DROP TRIGGER skip_switch ON assignment"))
            db.execute(text("DROP FUNCTION skip_switch()"))
    assert publish(teacher, draft, rev).json()["release_no"] == 1


def test_failure_at_postgres_commit_returns_no_success_receipt(teacher, draft, db_engine):
    rev = approve(teacher, draft)
    with db_engine.begin() as db:
        db.execute(text("""
            CREATE FUNCTION fail_publication() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                IF NEW.action='publish' THEN
                    RAISE EXCEPTION 'simulated transaction conflict' USING ERRCODE='40001';
                END IF;
                RETURN NEW;
            END $$
        """))
        db.execute(text("""
            CREATE CONSTRAINT TRIGGER fail_at_commit AFTER INSERT ON command_receipt
            DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION fail_publication()
        """))
    try:
        response = publish(teacher, draft, rev)
        assert response.status_code == 503 and "simulated" not in response.text
        assert teacher.get(CLASS).status_code == 404
        assert read(teacher, draft + "/checks")["can_publish"]
        with db_engine.connect() as db:
            assert not db.scalar(text("SELECT 1 FROM command_receipt WHERE action='publish'"))
            assert not db.scalar(text("SELECT 1 FROM personal_report"))
    finally:
        with db_engine.begin() as db:
            db.execute(text("DROP TRIGGER fail_at_commit ON command_receipt"))
            db.execute(text("DROP FUNCTION fail_publication()"))
    assert publish(teacher, draft, rev).json()["release_no"] == 1
