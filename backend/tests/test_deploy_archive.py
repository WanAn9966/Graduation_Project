"""A09: restore a PostgreSQL archive into a new database and log in again."""

import subprocess
from contextlib import contextmanager

import pytest
from sqlalchemy import create_engine, text

from app.main import build_app
from conftest import logged_in
from test_drafts import CREATE, draft, item, patch, post, read, reviewer, run_id, snap
from test_publish import CLASS, PERSONAL, approve, publish
from test_runs import detail

pytestmark = pytest.mark.postgres
session = contextmanager(logged_in)


def test_archive_restores_published_history_and_personal_practice(
        reviewer, draft, run_id, server, accounts, auth_settings, db_engine, migration_config, tmp_path):
    original = detail(reviewer, run_id)
    assert original["report"]["by_student"]["B02"]["earned"] == "5"
    first = publish(reviewer, draft, approve(reviewer, draft))
    assert first.status_code == 201, first.text
    first = first.json()
    with session(server, accounts, "U02") as student:
        personal = read(student, PERSONAL)
        assert (personal["release_no"], personal["report"]["earned"]) == (1, "5")
        assert personal["published_at"] == first["published_at"]

        corrected = post(reviewer, CREATE, dict(request_id="archive-correct",
                                                base_draft_id=first["draft_id"]))
        assert corrected.status_code == 201, corrected.text
        correction = "/api/drafts/" + corrected.json()["draft_id"]
        edited = patch(reviewer, correction)
        assert edited.status_code == 200, edited.text
        second = publish(reviewer, correction, approve(reviewer, correction), "archive-second")
        assert second.status_code == 201, second.text
        second = second.json()
        personal = read(student, PERSONAL)
        assert (personal["release_no"], personal["report"]["earned"]) == (2, "6")
        assert personal["published_at"] == second["published_at"]
    group = read(reviewer, CLASS)
    assert (group["release_no"], group["report"]["earned"]) == (2, "19")
    assert group["published_at"] == second["published_at"]

    # Both databases are inside pytest's disposable PostgreSQL container.
    source = "zhixu_test"
    target = "zhixu_test_restored"
    assert db_engine.url.database == source
    container = migration_config.attributes["container"]
    connection = ["--host=/var/run/postgresql", "--username=postgres", "--no-password"]
    archive = tmp_path / "published.dump"
    with archive.open("wb") as output:
        subprocess.run(["docker", "exec", container, "pg_dump", *connection,
                        "--format=custom", "--no-owner", "--no-acl", "--dbname", source],
                       stdout=output, check=True)
    restored = create_engine(db_engine.url.set(database=target))
    subprocess.run(["docker", "exec", container, "createdb", *connection, target], check=True)
    try:
        with archive.open("rb") as input_file:
            subprocess.run(["docker", "exec", "-i", container, "pg_restore", *connection,
                            "--single-transaction", "--exit-on-error", "--no-owner", "--no-acl",
                            "--dbname", target], stdin=input_file, check=True)

        with restored.connect() as db:
            assert db.scalar(text("SELECT current_database()")) == target
            versions = db.execute(text("""
                SELECT d.release_no, d.published_at, count(*),
                       max(p.payload->'report'->>'earned') FILTER (WHERE p.sub_id='B02')
                FROM draft d JOIN personal_report p USING (draft_id)
                WHERE d.work_id='W01'
                GROUP BY d.release_no, d.published_at ORDER BY d.release_no
            """)).all()
            assert [(no, at.isoformat(), count, earned) for no, at, count, earned in versions] == [
                (1, first["published_at"], 3, "5"), (2, second["published_at"], 3, "6"),
            ]

        target_app = build_app(restored, auth_settings)
        with session(target_app, accounts, "T01") as teacher:
            assert read(teacher, CLASS) == group
            assert detail(teacher, run_id) == original
            row = item(read(teacher, correction))
            assert (row["initial_score"], row["score"]) == ("0", "1")
        with session(target_app, accounts, "U02") as student:
            assert read(student, PERSONAL) == personal
            check = post(student, PERSONAL + "/practice", dict(point_id="Q1", release_no=2, answer="5"))
            assert check.status_code == 200, check.text
            assert check.json() == {"correct": True}
    finally:
        restored.dispose()
        subprocess.run(["docker", "exec", container, "dropdb", *connection, target], check=True)
