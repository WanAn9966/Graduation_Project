import pytest
from alembic import command
from psycopg.errors import CheckViolation, ForeignKeyViolation, UniqueViolation
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

pytestmark = pytest.mark.postgres


def test_upgrade_downgrade_and_rebuild(db_engine, migration_config):
    def tables():
        return set(inspect(db_engine).get_table_names()) - {"alembic_version"}

    inputs = {
        "member", "assignment", "snapshot", "point", "submission", "answer", "command_receipt",
    }
    runs = inputs | {"analysis_run", "mark"}
    review = runs | {"draft", "draft_item", "review_event", "personal_report"}
    expected = review | {"teacher_ref", "candidate_review", "blind_batch"}
    command.downgrade(migration_config, "001")
    try:
        assert tables() == inputs
        with db_engine.begin() as db:
            snap = make_snapshot(db)
            db.execute(text("""
                INSERT INTO command_receipt (actor_id, request_id, action, target, params_digest,
                                             http_status, result)
                VALUES ('m-t', 'import-1', 'import', 'm-w', 'digest', 201, '{"saved": true}')
            """))
        command.upgrade(migration_config, "head")
        assert tables() == expected
        with db_engine.begin() as db:
            first = db.scalar(text(RUN), dict(snap=snap, request="first"))
            db.execute(text(RUN), dict(snap=snap, request="different-run"))
            other = db.scalar(text(RUN), dict(snap=snap, request="different-action"))
            for actor, request, action, run in [
                ("m-t", "first", "start", first),
                ("m-other", "first", "start", first),
                ("m-t", "different-request", "start", first),
                ("m-t", "different-run", "start", first),
                ("m-t", "different-action", "publish", other),
            ]:
                db.execute(text("""
                    INSERT INTO command_receipt (actor_id, request_id, action, target, params_digest,
                                                 http_status, result)
                    VALUES (:actor, :request, :action, :target, 'digest', 202,
                            jsonb_build_object('run_id', CAST(:run AS text)))
                """), dict(actor=actor, request=request, action=action, target=str(snap), run=run))
            draft = db.scalar(text(DRAFT), dict(run=first, snap=snap))
            db.execute(text("UPDATE assignment SET active_draft_id = :draft"), dict(draft=draft))
            db.execute(text("""
                INSERT INTO review_event (draft_id, actor_id, request_id, action, params, rev)
                VALUES (:draft, 'm-t', :request, 'create', '{}', 1)
            """), [dict(draft=draft, request=request)
                   for request in ("create-1", "other-result", "other-action")])
            db.execute(text("""
                INSERT INTO command_receipt (actor_id, request_id, action, target, params_digest,
                                             http_status, result)
                VALUES (:actor, :request, :action, 'm-w', 'digest', 201,
                        jsonb_build_object('draft_id', CAST(:draft AS bigint)))
            """), [
                dict(actor="m-t", request="create-1", action="create", draft=draft),
                dict(actor="m-other", request="create-1", action="create", draft=draft),
                dict(actor="m-t", request="other-result", action="create", draft=draft + 1),
                dict(actor="m-t", request="other-action", action="publish", draft=draft),
            ])
            eval_snap = db.scalar(text(SNAPSHOT), dict(level="independent", dataset="eval"))
            eval_run = db.scalar(text(RUN), dict(snap=eval_snap, request="experiment"))
            db.execute(text("""
                INSERT INTO member (user_id, class_id, role) VALUES ('m-reviewer', 'm-class', 'teacher')
            """))
            db.execute(text("""
                UPDATE analysis_run SET purpose='experiment', pair_id='pair', reviewer_id='m-reviewer'
                WHERE run_id=:run
            """), {"run": eval_run})
            eval_draft = db.scalar(text(DRAFT), dict(snap=eval_snap, run=eval_run))
            db.execute(text("""
                INSERT INTO command_receipt(actor_id,request_id,action,target,params_digest,http_status,result)
                VALUES ('m-reviewer','freeze-ref','eval-freeze-reference',:target,'eval-v1:local',201,'{}')
            """), {"target": str(eval_snap)})
            db.execute(text("""
                INSERT INTO review_event (draft_id,actor_id,request_id,action,params,reason,rev)
                VALUES (:draft,'m-reviewer','blind-edit','edit','{}','recheck',2)
            """), {"draft": eval_draft})
            db.execute(text("""
                INSERT INTO command_receipt(actor_id,request_id,action,target,params_digest,http_status,result)
                VALUES ('m-reviewer','blind-edit','eval-edit','"blind-id"','review-v1:local',200,'{"rev": 2}')
            """))
        command.downgrade(migration_config, "003")
        assert tables() == review
        with db_engine.begin() as db:
            assert db.scalar(text("SELECT active_draft_id FROM assignment WHERE work_id='m-w'")) == draft
            assert db.scalar(text("SELECT count(*) FROM analysis_run WHERE snap_id=:snap"),
                             {"snap": snap}) == 3
            assert db.execute(text("""
                SELECT d.run_id, r.purpose FROM draft d JOIN analysis_run r USING (run_id)
                WHERE draft_id=:draft
            """), {"draft": eval_draft}).one() == (eval_run, "experiment")
            assert db.scalar(text("SELECT count(*) FROM command_receipt WHERE request_id='freeze-ref'")) == 0
            assert db.execute(text("""
                SELECT action, result FROM command_receipt WHERE request_id='blind-edit'
            """)).one() == ("edit", {"draft_id": str(eval_draft)})
            assert db.scalar(text("SELECT count(*) FROM command_receipt")) == 11
        command.upgrade(migration_config, "head")
        with db_engine.begin() as db:
            # Unchanged edits and repeat publications keep receipts without another event.
            db.execute(text("""
                INSERT INTO command_receipt(actor_id,request_id,action,target,params_digest,http_status,result)
                VALUES ('m-t','unchanged','edit','point','review-v1:local',200,
                        jsonb_build_object('draft_id', CAST(:draft AS text))),
                       ('m-t','publish-again','publish','m-w','review-v1:local',201,
                        jsonb_build_object('draft_id', CAST(:draft AS text)))
            """), dict(draft=draft))
        command.downgrade(migration_config, "002")
        assert tables() == runs
        with db_engine.connect() as db:
            assert db.execute(text("""
                SELECT active_draft_id, current_release_id, run_id
                FROM assignment JOIN analysis_run USING (work_id) WHERE request_id = 'first'
            """)).one() == (None, None, first)
            assert set(db.execute(text("SELECT actor_id, request_id FROM command_receipt"))) == {
                ("m-t", "import-1"), ("m-t", "first"), ("m-other", "first"),
                ("m-t", "different-request"), ("m-t", "different-run"), ("m-t", "different-action"),
                ("m-other", "create-1"), ("m-t", "other-result"), ("m-t", "other-action"),
            }
        command.upgrade(migration_config, "head")
        assert tables() == expected
        with db_engine.connect() as db:
            assert db.scalar(text("SELECT count(*) FROM analysis_run WHERE snap_id=:snap"),
                             {"snap": snap}) == 3
            assert db.scalar(text("SELECT count(*) FROM command_receipt WHERE actor_id='m-t' "
                                  "AND request_id='first'")) == 1
        command.downgrade(migration_config, "001")
        assert tables() == inputs
        with db_engine.connect() as db:
            assert db.scalar(text("SELECT manifest_id FROM snapshot WHERE snap_id = :snap"),
                             dict(snap=snap)) == "M"
            assert db.scalar(text("""
                SELECT result FROM command_receipt WHERE actor_id = 'm-t' AND request_id = 'import-1'
            """)) == {"saved": True}
        command.upgrade(migration_config, "head")
        with db_engine.connect() as db:
            assert db.scalar(text(RUN), dict(snap=snap, request="replacement")) == first
            assert set(db.execute(text("""
                SELECT actor_id, request_id FROM command_receipt WHERE actor_id IN ('m-t', 'm-other')
            """))) == {
                ("m-t", "import-1"), ("m-other", "first"), ("m-t", "different-request"),
                ("m-t", "different-run"), ("m-t", "different-action"),
                ("m-other", "create-1"), ("m-t", "other-result"), ("m-t", "other-action"),
            }
    finally:
        command.downgrade(migration_config, "base")
        assert not tables()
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


RUN = """
    INSERT INTO analysis_run (work_id, snap_id, actor_id, request_id, params, purpose, strategy,
                              mode, state, step, done, total, progress_log, plan, versions)
    VALUES ('m-w', :snap, 'm-t', :request, '{}', 'official', 'rule_only',
            'off', 'queued', 'queued', 0, 2, '[]', '[]', '{}')
    RETURNING run_id
"""


def test_run_queue_and_history_indexes(db):
    indexes = {tuple(i["column_names"]): i for i in inspect(db).get_indexes("analysis_run")}
    queue = indexes["created_at", "run_id"]
    assert "'queued'" in queue["dialect_options"]["postgresql_where"]
    assert ("snap_id", "created_at") in indexes
    assert indexes["work_id", "snap_id", "run_id"]["unique"]


def test_run_scope_request_and_experiment_pairing(db):
    snap = make_snapshot(db)
    first = db.scalar(text(RUN), dict(snap=snap, request="first"))
    rejected(db, UniqueViolation, RUN, snap=snap, request="first")
    db.execute(text("""
        INSERT INTO assignment (work_id, class_id, course_code, title, teacher_id)
        VALUES ('other', 'm-class', 'math', '另一作业', 'm-t')
    """))
    change = "UPDATE analysis_run SET {} WHERE run_id = :run"
    for invalid in ("work_id = 'other'", "actor_id = 'missing'"):
        rejected(db, ForeignKeyViolation, change.format(invalid), run=first)
    for invalid in (
        "purpose = 'unknown'", "purpose = 'experiment'", "pair_id = 'pair'", "reviewer_id = 'm-t'",
        "mode = 'live'", "strategy = 'assisted'", "strategy = 'unknown'",
        "strategy = 'assisted', mode = 'unknown'",
    ):
        rejected(db, CheckViolation, change.format(invalid), run=first)
    pair = "purpose = 'experiment', pair_id = 'pair', reviewer_id = 'm-t'"
    db.execute(text(change.format(pair)), dict(run=first))
    rejected(db, ForeignKeyViolation, change.format("reviewer_id = 'missing'"), run=first)
    second = db.scalar(text(RUN), dict(snap=snap, request="second"))
    rejected(db, UniqueViolation, change.format(pair), run=second)
    for mode in ("live", "replay"):
        db.execute(text(change.format(pair + ", strategy = 'assisted', mode = :mode")),
                   dict(run=second, mode=mode))


def test_run_state_requires_consistent_times_progress_and_error(db):
    snap = make_snapshot(db)
    run = db.scalar(text(RUN), dict(snap=snap, request="first"))
    change = "UPDATE analysis_run SET {} WHERE run_id = :run"
    for invalid in (
        "state = 'unknown'", "step = ' '", "total = 0", "done = 1", "started_at = clock_timestamp()",
        "progress_log = 'null'", "params = 'null'", "plan = 'null'", "versions = 'null'",
        "state = 'running'", "state = 'running', started_at = created_at - interval '1 second'",
    ):
        rejected(db, CheckViolation, change.format(invalid), run=run)
    db.execute(text(change.format("state = 'running', started_at = clock_timestamp(), done = 1")),
               dict(run=run))
    for invalid in (
        "done = -1", "done = 3", "ended_at = clock_timestamp()", "error = '{}'",
        "state = 'failed', ended_at = clock_timestamp()", "state = 'failed', error = '{}'",
        "state = 'failed', ended_at = clock_timestamp(), error = 'null'",
        "state = 'succeeded', done = 2", "state = 'succeeded', ended_at = clock_timestamp()",
        "state = 'succeeded', ended_at = clock_timestamp(), done = 2, error = '{}'",
        "state = 'succeeded', ended_at = started_at - interval '1 second', done = 2",
    ):
        rejected(db, CheckViolation, change.format(invalid), run=run)
    with db.begin_nested() as attempt:
        db.execute(text(change.format("state = 'failed', ended_at = clock_timestamp(), error = '{}'")),
                   dict(run=run))
        attempt.rollback()
    db.execute(text(change.format("state = 'succeeded', ended_at = clock_timestamp(), done = 2")),
               dict(run=run))


def test_mark_requires_run_and_answer_in_same_snapshot(db):
    first = make_snapshot(db)
    second = db.scalar(text(SNAPSHOT), dict(level="internal", dataset="dev"))
    run = db.scalar(text(RUN), dict(snap=first, request="first"))
    mark = """
        INSERT INTO mark (run_id, snap_id, sub_id, point_id, score, basis, outcome, trace)
        VALUES (:run, :snap, 'B', 'P', 0, '与标准值不符', 'manual', '{}')
    """

    def add_answer(snap):
        db.execute(text(SUBMISSION), dict(snap=snap, sub="B", code="S", account="m-s"))
        db.execute(text(POINT), dict(snap=snap, point="P", standard=1, maximum=1))
        db.execute(text(ANSWER), dict(snap=snap, status="answered", raw="0", value=0, process=None))

    add_answer(second)
    rejected(db, ForeignKeyViolation, mark, snap=second, run=run)
    rejected(db, ForeignKeyViolation, mark, snap=first, run=run)
    add_answer(first)
    db.execute(text(mark), dict(snap=first, run=run))
    rejected(db, UniqueViolation, mark, snap=first, run=run)
    change = "UPDATE mark SET {} WHERE run_id = :run"
    for invalid in (
        "score = -1", "score = 'NaN'", "score = 'Infinity'", "score = '-Infinity'", "basis = ' '",
        "outcome = 'unknown'", "outcome = 'model'", "outcome = 'rule'", "candidate = '{}'",
        "outcome = 'skip', candidate = '{}'", "outcome = 'rule', candidate = '[]'", "trace = 'null'",
    ):
        rejected(db, CheckViolation, change.format(invalid), run=run)
    for outcome in ("skip", "rule", "model"):
        candidate = None if outcome == "skip" else '{}'
        db.execute(text(change.format("outcome = :outcome, candidate = CAST(:candidate AS jsonb)")),
                   dict(run=run, outcome=outcome, candidate=candidate))


DRAFT = """
    INSERT INTO draft (work_id, snap_id, run_id, state)
    VALUES ('m-w', :snap, :run, 'reviewing') RETURNING draft_id
"""
EVENT = """
    INSERT INTO review_event (draft_id, actor_id, request_id, action, params, rev)
    VALUES (:draft, 'm-t', 'create-1', 'create', '{}', 1)
"""


def test_draft_pointers_revision_and_publication(db):
    snap = make_snapshot(db)
    other = db.scalar(text(SNAPSHOT), dict(level="internal", dataset="dev"))
    run = db.scalar(text(RUN), dict(snap=snap, request="first"))
    rejected(db, ForeignKeyViolation, DRAFT, snap=other, run=run)
    draft = db.scalar(text(DRAFT), dict(snap=snap, run=run))
    db.execute(text("""
        INSERT INTO assignment (work_id, class_id, course_code, title, teacher_id)
        VALUES ('other', 'm-class', 'math', '另一作业', 'm-t')
    """))
    for pointer in ("active_draft_id", "current_release_id"):
        rejected(db, ForeignKeyViolation,
                 f"UPDATE assignment SET {pointer} = :draft WHERE work_id = 'other'", draft=draft)
    change = "UPDATE draft SET {} WHERE draft_id = :draft"
    for invalid in (
        "state = 'unknown'", "rev = 0", "state = 'confirmed'", "confirmed_rev = 1",
        "state = 'confirmed', confirmed_rev = 2", "release_no = 1", "class_report = '{}'",
        "published_at = clock_timestamp()", "state = 'published', confirmed_rev = 1",
        "base_draft_id = draft_id",
    ):
        rejected(db, CheckViolation, change.format(invalid), draft=draft)
    publish = """state = 'published', confirmed_rev = 1, release_no = 1,
                 class_report = '{}', published_at = clock_timestamp()"""
    db.execute(text(change.format(publish)), dict(draft=draft))
    second = db.scalar(text(DRAFT), dict(snap=snap, run=run))
    rejected(db, UniqueViolation, change.format(publish), draft=second)
    db.execute(text(change.format("base_draft_id = :base")), dict(base=draft, draft=second))
    other_run = db.scalar(text(RUN), dict(snap=snap, request="next"))
    rejected(db, ForeignKeyViolation, change.format("run_id = :run"), draft=second, run=other_run)


def test_review_requires_same_run_marks_and_same_snapshot_reports(db):
    snap = make_snapshot(db)
    other = db.scalar(text(SNAPSHOT), dict(level="internal", dataset="dev"))
    run = db.scalar(text(RUN), dict(snap=snap, request="first"))
    other_run = db.scalar(text(RUN), dict(snap=snap, request="other"))
    draft = db.scalar(text(DRAFT), dict(snap=snap, run=run))
    item = """
        INSERT INTO draft_item (draft_id, sub_id, point_id, run_id, score, public_basis)
        VALUES (:draft, 'B', 'P', :run, 0, '答案有误') RETURNING item_rev, ok_rev, ever_adjusted
    """
    rejected(db, ForeignKeyViolation, item, draft=draft, run=run)
    for batch in (snap, other):
        db.execute(text(SUBMISSION), dict(snap=batch, sub="B", code="S", account="m-s"))
    db.execute(text(POINT), dict(snap=snap, point="P", standard=1, maximum=1))
    db.execute(text(ANSWER), dict(snap=snap, status="answered", raw="0", value=0, process=None))
    db.execute(text("""
        INSERT INTO mark (run_id, snap_id, sub_id, point_id, score, basis, outcome, trace)
        VALUES (:run, :snap, 'B', 'P', 0, '答案有误', 'manual', '{}')
    """), [dict(run=r, snap=snap) for r in (run, other_run)])
    rejected(db, ForeignKeyViolation, item, draft=draft, run=other_run)
    assert db.execute(text(item), dict(draft=draft, run=run)).one() == (1, None, False)
    for invalid in ("score = -1", "score = 'NaN'", "score = 'Infinity'", "public_basis = ' '",
                    "item_rev = 0", "ok_rev = 2"):
        rejected(db, CheckViolation, f"UPDATE draft_item SET {invalid} WHERE draft_id = :draft",
                 draft=draft)
    report = """
        INSERT INTO personal_report (draft_id, sub_id, snap_id, payload)
        VALUES (:draft, :sub, :snap, '{}')
    """
    rejected(db, ForeignKeyViolation, report, draft=draft, snap=other, sub="B")
    rejected(db, ForeignKeyViolation, report, draft=draft, snap=snap, sub="missing")
    db.execute(text(report), dict(draft=draft, snap=snap, sub="B"))


def test_event_rejects_duplicate_request_and_missing_edit_reason(db):
    snap = make_snapshot(db)
    run = db.scalar(text(RUN), dict(snap=snap, request="first"))
    draft = db.scalar(text(DRAFT), dict(snap=snap, run=run))
    db.execute(text(EVENT), dict(draft=draft))
    rejected(db, UniqueViolation, EVENT, draft=db.scalar(text(DRAFT), dict(snap=snap, run=run)))
    for invalid in ("action = 'edit'", "action = 'edit', reason = ' '", "action = 'replace'",
                    "action = 'replace', related_draft_id = draft_id", "rev = 0", "params = 'null'"):
        rejected(db, CheckViolation, f"UPDATE review_event SET {invalid} WHERE draft_id = :draft",
                 draft=draft)
