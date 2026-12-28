import pytest
from psycopg.errors import LockNotAvailable
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.domain.imports import ImportFault, validate
from app.services.receipts import packet_digest
from app.services.snapshots import load_snapshot, save_snapshot, snapshot_summary


pytestmark = pytest.mark.postgres


@pytest.fixture
def classroom(db):
    db.execute(text("""
        INSERT INTO member (user_id, class_id, role, student_code)
        VALUES ('U04', 'C01', 'student', 'S02')
    """))
    return db


def save(db, manifest, packet, *, independent=True, dataset="demo"):
    batch = validate(manifest, packet, independent=independent)
    return save_snapshot(db, actor_id="T01", manifest=manifest, packet=packet,
                         batch=batch, dataset=dataset)


def test_readback_preserves_original_inputs_after_correction_and_reassignment(classroom, m01, packet):
    db = classroom
    m01.questions[0].max_score = "+02.00"
    m01.points[0].standard = "+005.00"
    m01.points[0].max_score = "02.0"
    packet.submissions[0].answers[0].raw_value = "+000.00"
    expected = validate(m01, packet, independent=True)
    first = save(db, m01, packet)
    params = {"snap": first}
    row = db.execute(text("""
        SELECT created_by, source, manifest FROM snapshot WHERE snap_id = :snap
    """), params).one()
    assert row.created_by == "T01"
    assert row.source["manifest"] == m01.source
    assert row.source["packet"] == packet.source
    assert row.source["packet_digest"] == packet_digest(packet)
    assert row.source["schema_version"] == "mock-1"
    assert row.manifest == m01.model_dump()
    assert db.execute(text("""
        SELECT methods FROM point WHERE snap_id = :snap AND point_id = 'Q2'
    """), params).scalar_one() == row.manifest["points"][1]["methods"]

    m01.questions[0].prompt = "修改后的题干"
    m01.points[1].methods[0].description = "新方法"
    packet.submissions[0].answers[0].raw_value = "5"
    second = save(db, m01, packet)
    db.execute(text("UPDATE member SET enabled = false, student_code = 'S04' WHERE user_id = 'U01'"))
    db.execute(text("UPDATE member SET student_code = 'S01' WHERE user_id = 'U03'"))
    assert db.execute(text("""
        SELECT sub_id, student_code, student_user_id FROM submission
        WHERE snap_id = :snap ORDER BY sub_id
    """), params).all() == [("B01", "S01", "U01"), ("B02", "S02", "U04"), ("B03", "S03", "U03")]
    assert load_snapshot(db, "W01", first) == expected
    assert load_snapshot(db, "W01", second) == validate(m01, packet, independent=True)


def test_summary_counts_each_table_once_and_excludes_eval_and_other_work(classroom, m01, packet):
    db = classroom
    m01.roster.append("S99")
    first = save(db, m01, packet)
    m01.submissions_complete = False
    m01.submitted.pop()
    second = save(db, m01, packet, dataset="dev")
    evaluation = save(db, m01, packet, dataset="eval")

    assert snapshot_summary(db, "W01", first).model_dump() == {
        "snap_id": str(first), "work_id": "W01", "manifest_id": "M01",
        "rule_version": "numeric-v1", "dataset": "demo", "check_level": "independent",
        "submissions": 3, "questions": 3, "points": 4, "answers": 12,
        "answered": 9, "blank": 3, "unsubmitted": 1,
    }
    latest = snapshot_summary(db, "W01")
    assert latest.snap_id == str(second)
    assert latest.dataset == "dev" and latest.check_level == "internal"
    assert latest.unsubmitted is None and latest.submissions == 3
    assert load_snapshot(db, "W01", second) == validate(m01, packet)
    for work, snap in [("W02", first), ("W01", evaluation)]:
        assert snapshot_summary(db, work, snap) is None
        with pytest.raises(ImportFault):
            load_snapshot(db, work, snap)


@pytest.mark.parametrize("change", [
    "DELETE FROM answer WHERE snap_id = :snap AND sub_id = 'B01' AND point_id = 'Q1'",
    "UPDATE answer SET value_num = 8 WHERE snap_id = :snap AND sub_id = 'B01' AND point_id = 'Q1'",
    "UPDATE answer SET process = 'secret' WHERE snap_id = :snap AND sub_id = 'B01' AND point_id = 'Q2'",
    "UPDATE point SET standard = 8 WHERE snap_id = :snap AND point_id = 'Q1'",
    "UPDATE point SET methods = NULL WHERE snap_id = :snap AND point_id = 'Q2'",
    "INSERT INTO point VALUES (:snap, 'extra', 'Q1', 'K01', 5, 1, NULL)",
    "INSERT INTO submission VALUES (:snap, 'extra', 'S04', 'U02')",
    """UPDATE snapshot SET source = jsonb_set(source, '{submission_ids}', '["B02","B01","B03"]')
       WHERE snap_id = :snap""",
    "UPDATE snapshot SET source = source - 'packet_digest' WHERE snap_id = :snap",
    """UPDATE snapshot SET manifest = jsonb_set(manifest, '{points}', '"secret"')
       WHERE snap_id = :snap""",
])
def test_corrupt_snapshot_rejected_without_echoing_inputs(classroom, m01, packet, change):
    snap = save(classroom, m01, packet)
    assert classroom.execute(text(change), {"snap": snap}).rowcount == 1
    with pytest.raises(ImportFault) as exc:
        load_snapshot(classroom, "W01", snap)
    assert "secret" not in str(exc.value)


def test_internal_snapshot_keeps_manifest_order_then_unlisted_submissions(classroom, m01, packet):
    m01.submissions_complete = False
    m01.submitted = m01.submitted[1:2]
    packet.submissions.reverse()
    snap = save(classroom, m01, packet)
    batch = load_snapshot(classroom, "W01", snap)
    assert list(batch.students) == ["B02", "B03", "B01"]
    assert list(batch.answers) == [(sub, pid) for sub in batch.students for pid in batch.points]
    assert batch.check_level == "internal" and batch.unsubmitted is None


@pytest.mark.parametrize("change", [
    "UPDATE member SET student_code = 'S04' WHERE user_id = 'U01'",
    "UPDATE member SET enabled = false WHERE user_id = 'U01'",
])
def test_invalid_submitter_rejected_before_any_snapshot_write(classroom, m01, packet, change):
    db = classroom
    db.execute(text(change))
    before = db.scalar(text("SELECT count(*) FROM snapshot"))
    with pytest.raises(ImportFault, match=r"B01.*student_code"):
        save(db, m01, packet)
    assert db.scalar(text("SELECT count(*) FROM snapshot")) == before


def test_submitter_cannot_be_disabled_during_import(db, db_engine, m01, packet):
    # Commit just this member so a second session can attempt to change it.
    with db_engine.begin() as other:
        other.execute(text("""
            INSERT INTO member (user_id, class_id, role, student_code)
            VALUES ('locking-student', 'C01', 'student', 'S02')
        """))
    try:
        save(db, m01, packet)
        with pytest.raises(OperationalError) as exc, db_engine.connect() as other:
            other.execute(text("""
                SELECT user_id FROM member WHERE user_id = 'locking-student'
                FOR NO KEY UPDATE NOWAIT
            """))
        assert isinstance(exc.value.orig, LockNotAvailable)
    finally:
        db.rollback()
        with db_engine.begin() as other:
            other.execute(text("DELETE FROM member WHERE user_id = 'locking-student'"))


def test_legacy_snapshot_keeps_its_original_repeated_methods(classroom, m01, packet):
    first = save(classroom, m01, packet)
    with classroom.begin_nested():
        classroom.execute(text("""
            UPDATE snapshot SET manifest=jsonb_set(manifest,'{points,1,methods}',
                (manifest #> '{points,1,methods}') || (manifest #> '{points,1,methods,0}'))
            WHERE snap_id=:snap
        """), {"snap": first})
        classroom.execute(text("""
            UPDATE point SET methods=methods || (methods->0)
            WHERE snap_id=:snap AND point_id='Q2'
        """), {"snap": first})
        methods = load_snapshot(classroom, "W01", first).points["Q2"].methods
        assert len(methods) == 3 and methods[0] == methods[2]
