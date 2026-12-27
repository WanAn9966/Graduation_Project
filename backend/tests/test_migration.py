import pytest
from alembic import command
from psycopg.errors import CheckViolation, ForeignKeyViolation, UniqueViolation
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

pytestmark = pytest.mark.postgres


def test_upgrade_downgrade_and_rebuild(db_engine, migration_config):
    def tables():
        return set(inspect(db_engine).get_table_names()) - {"alembic_version"}

    expected = {
        "member", "assignment", "snapshot", "point", "submission", "answer", "command_receipt",
    }
    assert tables() == expected
    command.downgrade(migration_config, "base")
    try:
        assert not tables()
    finally:
        command.upgrade(migration_config, "head")
    assert tables() == expected


@pytest.fixture
def db(db_engine):
    with db_engine.connect() as connection:
        yield connection  # Closing rolls back this test's transaction.


def rejected(db, error, sql, **params):
    with pytest.raises(IntegrityError) as exc, db.begin_nested():
        db.execute(text(sql), params)
    assert isinstance(exc.value.orig, error)


def test_member_defaults_and_session_invalidation(db):
    row = db.execute(text("""
        INSERT INTO member (user_id, class_id, role) VALUES ('m-user', 'm-class', 'teacher')
        RETURNING enabled, can_adjust, session_version
    """)).one()
    assert row == (True, False, 1)
    for change, version in [
        ("enabled = true", 1), ("enabled = false", 2), ("enabled = true, session_version = 1", 3),
        ("can_adjust = true", 4), ("class_id = 'other'", 5),
        ("role = 'student', student_code = 'S', can_adjust = false", 6),
        ("student_code = 'S2'", 7), ("student_code = 'S2'", 7),
        ("session_version = session_version + 1", 8),
    ]:
        assert db.scalar(text(f"""
            UPDATE member SET {change} WHERE user_id = 'm-user' RETURNING session_version
        """)) == version


def test_session_version_cannot_be_lowered_after_logout(db):
    db.execute(text("""
        INSERT INTO member (user_id, class_id, role) VALUES ('m-user', 'm-class', 'teacher')
    """))
    db.execute(text("""
        UPDATE member SET session_version = session_version + 1 WHERE user_id = 'm-user'
    """))
    rejected(db, CheckViolation, "UPDATE member SET session_version = 1 WHERE user_id = 'm-user'")
    assert db.scalar(text("SELECT session_version FROM member WHERE user_id = 'm-user'")) == 2


@pytest.mark.parametrize("role,code,adjust,version", [
    ("assistant", None, False, 1), ("teacher", "S", False, 1),
    ("student", None, False, 1), ("student", " ", False, 1),
    ("student", "S", True, 1), ("teacher", None, False, 0),
])
def test_invalid_member(db, role, code, adjust, version):
    rejected(db, CheckViolation, """
        INSERT INTO member (user_id, class_id, role, student_code, can_adjust, session_version)
        VALUES ('m-user', 'm-class', :role, :code, :adjust, :version)
    """, role=role, code=code, adjust=adjust, version=version)


def test_class_scopes_student_codes_and_teacher_binding(db):
    db.execute(text("""
        INSERT INTO member (user_id, class_id, role, student_code) VALUES
        ('m-t', 'a', 'teacher', NULL), ('m-s', 'a', 'student', 'S'), ('m-s2', 'b', 'student', 'S')
    """))
    rejected(db, UniqueViolation, "UPDATE member SET class_id = 'a' WHERE user_id = 'm-s2'")
    rejected(db, ForeignKeyViolation, """
        INSERT INTO assignment (work_id, class_id, course_code, title, teacher_id)
        VALUES ('m-w', 'b', 'math', '题目', 'm-t')
    """)


SNAPSHOT = """
    INSERT INTO snapshot (work_id, manifest_id, rule_version, check_level, dataset,
                          manifest, source, created_by)
    VALUES ('m-w', 'M', 'numeric-v1', :level, :dataset, '{}', '{}', 'm-t')
    RETURNING snap_id
"""


def make_snapshot(db):
    db.execute(text("""
        INSERT INTO member (user_id, class_id, role, student_code) VALUES
        ('m-t', 'm-class', 'teacher', NULL), ('m-s', 'm-class', 'student', 'S'),
        ('m-other', 'm-class', 'student', 'X')
    """))
    db.execute(text("""
        INSERT INTO assignment (work_id, class_id, course_code, title, teacher_id)
        VALUES ('m-w', 'm-class', 'math', '题目', 'm-t')
    """))
    return db.scalar(text(SNAPSHOT), {"level": "independent", "dataset": "demo"})


def test_snapshot_provenance(db):
    demo = make_snapshot(db)
    dev = db.scalar(text(SNAPSHOT), {"level": "internal", "dataset": "dev"})
    evaluation = db.scalar(text(SNAPSHOT), {"level": "independent", "dataset": "eval"})
    assert len({demo, dev, evaluation}) == 3
    row = db.execute(text("""
        SELECT active_draft_id, current_release_id, created_at
        FROM snapshot JOIN assignment USING (work_id) WHERE snap_id = :snap
    """), {"snap": demo}).one()
    assert row.active_draft_id is None and row.current_release_id is None
    assert row.created_at.utcoffset() is not None
    rejected(db, CheckViolation, SNAPSHOT, level="independent", dataset="unknown")
    rejected(db, CheckViolation, SNAPSHOT, level="unknown", dataset="demo")
    rejected(db, ForeignKeyViolation,
             "UPDATE snapshot SET created_by = 'missing' WHERE snap_id = :snap", snap=demo)
    rejected(db, ForeignKeyViolation, "DELETE FROM assignment WHERE work_id = 'm-w'")


SUBMISSION = """
    INSERT INTO submission (snap_id, sub_id, student_code, student_user_id)
    VALUES (:snap, :sub, :code, :account)
"""
POINT = """
    INSERT INTO point (snap_id, point_id, question_id, concept_id, standard, max_score)
    VALUES (:snap, :point, 'Q', 'K', :standard, :maximum)
"""
ANSWER = """
    INSERT INTO answer (snap_id, sub_id, point_id, status, raw_value, value_num, process)
    VALUES (:snap, 'B', 'P', :status, :raw, :value, :process)
"""


def test_submission_preserves_owner_after_code_reassignment(db):
    snap = make_snapshot(db)
    db.execute(text(SUBMISSION), dict(snap=snap, sub="B", code="S", account="m-s"))
    rejected(db, UniqueViolation, SUBMISSION, snap=snap, sub="B2", code="X", account="m-s")
    rejected(db, UniqueViolation, SUBMISSION, snap=snap, sub="B2", code="S", account="m-other")
    rejected(db, ForeignKeyViolation, SUBMISSION, snap=snap, sub="B2", code="Y", account="missing")
    db.execute(text("UPDATE member SET student_code = 'Y' WHERE user_id = 'm-s'"))
    db.execute(text("UPDATE member SET student_code = 'S' WHERE user_id = 'm-other'"))
    assert db.execute(text("""
        SELECT student_code, student_user_id FROM submission WHERE snap_id = :snap
    """), {"snap": snap}).one() == ("S", "m-s")
    rejected(db, ForeignKeyViolation, "DELETE FROM member WHERE user_id = 'm-s'")


def test_answer_requires_both_parents_in_its_own_snapshot(db):
    first = make_snapshot(db)
    second = db.scalar(text(SNAPSHOT), {"level": "internal", "dataset": "demo"})
    db.execute(text(SUBMISSION), dict(snap=first, sub="B", code="S", account="m-s"))
    db.execute(text(POINT), dict(snap=second, point="P", standard=0, maximum=1))
    for snap in (first, second):
        rejected(db, ForeignKeyViolation, "DELETE FROM snapshot WHERE snap_id = :snap", snap=snap)
    blank = dict(status="blank", raw=None, value=None, process=None)
    rejected(db, ForeignKeyViolation, ANSWER, snap=first, **blank)
    rejected(db, ForeignKeyViolation, ANSWER, snap=second, **blank)
    db.execute(text(POINT), dict(snap=first, point="P", standard=0, maximum=1))
    db.execute(text(ANSWER), dict(snap=first, **blank))
    rejected(db, UniqueViolation, ANSWER, snap=first, **blank)


def test_point_requires_finite_standard_and_positive_finite_maximum(db):
    snap = make_snapshot(db)
    for number in ("NaN", "Infinity", "-Infinity"):
        rejected(db, CheckViolation, POINT, snap=snap, point="P", standard=number, maximum=1)
    for number in ("NaN", "Infinity", "-Infinity", "0", "-1"):
        rejected(db, CheckViolation, POINT, snap=snap, point="P", standard=-1, maximum=number)
    db.execute(text(POINT), dict(snap=snap, point="P", standard=-1, maximum="0.25"))


def test_answer_preserves_zero_and_rejects_inconsistent_states(db):
    snap = make_snapshot(db)
    db.execute(text(SUBMISSION), dict(snap=snap, sub="B", code="S", account="m-s"))
    db.execute(text(POINT), dict(snap=snap, point="P", standard=0, maximum=1))
    for status, raw, value, process in [
        ("unknown", None, None, None), ("blank", "0", None, None),
        ("blank", None, 0, None), ("blank", None, None, "work"),
        ("answered", None, 0, None), ("answered", "", 0, None),
        ("answered", "0", None, None), ("answered", "0", 0, " \t"),
        ("answered", "0", "NaN", None), ("answered", "0", "Infinity", None),
        ("answered", "0", "-Infinity", None),
    ]:
        rejected(db, CheckViolation, ANSWER, snap=snap, status=status, raw=raw,
                 value=value, process=process)
    db.execute(text(ANSWER), dict(snap=snap, status="answered", raw="0.00", value=0, process=None))
    assert db.execute(text("""
        SELECT raw_value, value_num FROM answer WHERE snap_id = :snap
    """), {"snap": snap}).one() == ("0.00", 0)


def test_receipt_key_is_per_actor_across_commands(db):
    db.execute(text("""
        INSERT INTO member (user_id, class_id, role)
        VALUES ('m-t', 'm-class', 'teacher'), ('m-u', 'm-class', 'teacher')
    """))
    receipt = """
        INSERT INTO command_receipt (actor_id, request_id, action, target, params_digest,
                                     http_status, result)
        VALUES (:actor, 'request', :action, 'm-w', 'digest', 201, '{}')
    """
    db.execute(text(receipt), dict(actor="m-t", action="import"))
    db.execute(text(receipt), dict(actor="m-u", action="import"))
    rejected(db, UniqueViolation, receipt, actor="m-t", action="publish")
    rejected(db, ForeignKeyViolation, receipt, actor="missing", action="import")
