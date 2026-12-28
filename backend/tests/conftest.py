import json
import os
import secrets
import subprocess
import time
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from sqlalchemy import URL, create_engine, text
from sqlalchemy.exc import OperationalError

BACKEND = Path(__file__).resolve().parents[1]
SAMPLES = BACKEND.parent / "docs/superpowers/specs/examples/descriptive-statistics"


@pytest.fixture(scope="session")
def migration_config():
    """Create a private, disposable PostgreSQL server. Never touch the developer's DSN."""
    password = secrets.token_urlsafe(32)
    container = subprocess.check_output(
        ["docker", "run", "--rm", "-d", "--tmpfs", "/var/lib/postgresql/data",
         "-p", "127.0.0.1::5432", "-e", "POSTGRES_DB=zhixu_test",
         "-e", "POSTGRES_PASSWORD", "postgres:16"],
        env={**os.environ, "POSTGRES_PASSWORD": password}, text=True,
    ).strip()
    try:
        host, port = subprocess.check_output(
            ["docker", "port", container, "5432/tcp"], text=True
        ).strip().rsplit(":", 1)
        assert host == "127.0.0.1"
        url = URL.create("postgresql+psycopg", username="postgres", password=password,
                         host=host, port=int(port), database="zhixu_test")
        engine = create_engine(url, connect_args={"connect_timeout": 2})
        try:
            deadline = time.monotonic() + 45
            while True:
                try:
                    with engine.connect() as conn:
                        assert conn.scalar(text("SELECT current_database()")) == "zhixu_test"
                    break
                except OperationalError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.4)
            config = Config(str(BACKEND / "alembic.ini"))
            config.attributes["engine"] = engine
            config.attributes["container"] = container
            yield config
        finally:
            engine.dispose()
    finally:
        subprocess.run(["docker", "stop", "-t", "3", container], check=True, stdout=subprocess.DEVNULL)


@pytest.fixture(scope="session")
def db_engine(migration_config):
    command.upgrade(migration_config, "head")
    return migration_config.attributes["engine"]


@pytest.fixture
def manifest_data():
    return json.loads((SAMPLES / "manifest.json").read_text(encoding="utf-8"))


@pytest.fixture
def packet_data():
    return json.loads((SAMPLES / "answers.json").read_text(encoding="utf-8"))


@pytest.fixture
def expected():
    return json.loads((SAMPLES / "expected.json").read_text(encoding="utf-8"))


@pytest.fixture
def m01():
    from app.domain.imports import parse_manifest

    return parse_manifest((SAMPLES / "manifest.json").read_text(encoding="utf-8"))


@pytest.fixture
def packet():
    from app.domain.imports import parse_packet

    return parse_packet((SAMPLES / "answers.json").read_text(encoding="utf-8"))


@pytest.fixture
def batch(m01, packet):
    from app.domain.imports import validate

    return validate(m01, packet)


@pytest.fixture(scope="session")
def accounts():
    return {uid: secrets.token_urlsafe(24) for uid in ("T01", "T02", "T03", "U01", "U02", "U03", "D01")}


@pytest.fixture(scope="session")
def account_hashes(accounts):
    hasher = PasswordHasher()
    return {uid: hasher.hash(password) for uid, password in accounts.items()}


@pytest.fixture
def db(db_engine):
    with db_engine.connect() as connection:
        connection.execute(text("""
            INSERT INTO member (user_id, class_id, role, student_code, can_adjust, enabled) VALUES
              ('T01','C01','teacher',NULL,true,true), ('T02','C02','teacher',NULL,false,true),
              ('T03','C01','teacher',NULL,false,true), ('D01','C01','teacher',NULL,false,false),
              ('U01','C01','student','S01',false,true), ('U02','C02','student','S01',false,true),
              ('U03','C01','student','S03',false,true)
        """))
        connection.execute(text("""
            INSERT INTO assignment (work_id, class_id, teacher_id, course_code, title) VALUES
              ('W01','C01','T01','STAT','描述统计'), ('W02','C02','T02','STAT','描述统计')
        """))
        connection.execute(text("""
            WITH batches AS (
                INSERT INTO snapshot (work_id, manifest_id, rule_version, check_level, dataset,
                                      manifest, source, created_by)
                SELECT work_id, 'M01', 'numeric-v1', 'independent', 'demo', jsonb_build_object('class_id', class_id), '{}', teacher_id
                  FROM assignment WHERE work_id IN ('W01','W02')
                RETURNING snap_id, work_id
            )
            INSERT INTO submission (snap_id, sub_id, student_code, student_user_id)
            SELECT snap_id, 'B01', 'S01', CASE WHEN work_id='W01' THEN 'U01' ELSE 'U02' END
            FROM batches
        """))
        yield connection  # Each test sees its own transaction; close rolls it back.


@pytest.fixture(scope="session")
def auth_settings(account_hashes):
    from app.api.session import Auth

    return Auth(origin="https://testserver", secret=secrets.token_urlsafe(32), accounts=account_hashes)


@pytest.fixture
def app(db, db_engine, auth_settings):
    from app.db.base import get_db
    from app.main import build_app

    server = build_app(db_engine, auth_settings)
    server.dependency_overrides[get_db] = lambda: db
    return server


@pytest.fixture
def client(app):
    with TestClient(app, base_url="https://testserver") as user:
        yield user


@pytest.fixture
def anon(client):
    return client


def logged_in(app, accounts, user_id):
    with TestClient(app, base_url="https://testserver") as user:
        token = user.get("/api/session").json()["csrf_token"]
        response = user.post("/api/session",
                             headers={"Origin": "https://testserver", "X-CSRF-Token": token},
                             json={"user_id": user_id, "password": accounts[user_id]})
        assert response.status_code == 200
        yield user


@pytest.fixture
def t01(app, accounts):
    yield from logged_in(app, accounts, "T01")


@pytest.fixture
def t02(app, accounts):
    yield from logged_in(app, accounts, "T02")


@pytest.fixture
def s01(app, accounts):
    yield from logged_in(app, accounts, "U01")


@pytest.fixture
def import_ready(db, app, t01, m01):
    """Use W01 with an empty snapshot history and all three M01 members."""
    from app.services.imports import ImportProfile

    db.execute(text("DELETE FROM submission WHERE snap_id IN (SELECT snap_id FROM snapshot WHERE work_id='W01')"))
    db.execute(text("DELETE FROM snapshot WHERE work_id='W01'"))
    db.execute(text("""
        INSERT INTO member (user_id, class_id, role, student_code)
        VALUES ('US02','C01','student','S02')
    """))
    app.state.imports["W01"] = ImportProfile(manifest=m01, independent=True, dataset="demo")
    return t01


@pytest.fixture
def server(db_engine, auth_settings):
    from app.main import build_app
    from app.services.imports import read_profiles

    with db_engine.begin() as db:
        db.execute(text("""
            INSERT INTO member (user_id,class_id,role,student_code) VALUES
            ('T01','C01','teacher',NULL), ('T02','C01','teacher',NULL),
            ('U01','C01','student','S01'), ('U02','C01','student','S02'),
            ('U03','C01','student','S03')
        """))
        db.execute(text("""
            INSERT INTO assignment (work_id,class_id,course_code,title,teacher_id)
            VALUES ('W01','C01','STAT','描述统计','T01')
        """))
    try:
        yield build_app(db_engine, auth_settings, imports=read_profiles(BACKEND / "demo-imports.json"))
    finally:
        with db_engine.begin() as db:
            db.execute(text("""UPDATE assignment SET active_draft_id=NULL,current_release_id=NULL
                               WHERE work_id='W01'"""))
            for table in ("personal_report", "review_event", "draft_item"):
                db.execute(text(f"DELETE FROM {table} WHERE draft_id IN "
                                "(SELECT draft_id FROM draft WHERE work_id='W01')"))
            db.execute(text("DELETE FROM draft WHERE work_id='W01'"))
            db.execute(text("DELETE FROM mark WHERE run_id IN "
                            "(SELECT run_id FROM analysis_run WHERE work_id='W01')"))
            db.execute(text("DELETE FROM analysis_run WHERE work_id='W01'"))
            for table in ("answer", "submission", "point"):
                db.execute(text(f"DELETE FROM {table} WHERE snap_id IN "
                                "(SELECT snap_id FROM snapshot WHERE work_id='W01')"))
            db.execute(text("DELETE FROM snapshot WHERE work_id='W01'"))
            db.execute(text("DELETE FROM command_receipt WHERE actor_id IN ('T01','T02')"))
            db.execute(text("DELETE FROM assignment WHERE work_id='W01'"))
            db.execute(text("DELETE FROM member WHERE class_id='C01'"))


@pytest.fixture
def teacher(server, accounts):
    yield from logged_in(server, accounts, "T01")
