import pytest
from fastapi import HTTPException
from psycopg.errors import CheckViolation
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.api.session import Actor
from app.services.snapshots import save_snapshot


pytestmark = pytest.mark.postgres
OPERATOR = Actor("T01", "C01", "teacher", None, True, 1)
REVIEWER = Actor("T03", "C01", "teacher", None, False, 1)


@pytest.fixture
def evaluation(db, m01, packet, batch):
    db.execute(text("""
        INSERT INTO member (user_id, class_id, role, student_code)
        VALUES ('U04', 'C01', 'student', 'S02')
    """))
    snap = save_snapshot(db, actor_id="T01", manifest=m01, packet=packet,
                         batch=batch, dataset="eval")
    db.execute(text("""
        UPDATE snapshot SET source = source ||
            '{"evaluation_reviewer":"T03","evaluation_kind":"synthetic-v1"}'::jsonb
        WHERE snap_id = :snap
    """), {"snap": snap})
    return snap


@pytest.fixture
def labels(batch):
    return [
        dict(sub_id=sub, point_id=point, score="0.5",
             evidence={"status": "supported", "basis": "列式可核对"} if (sub, point) == ("B02", "Q1")
             else {"status": "undetermined"})
        for (sub, point), answer in batch.answers.items() if answer.status == "answered"
    ]


def test_reference_input_contains_only_original_answer_and_rubric(db, evaluation):
    from app.services.references import references_input

    result = references_input(REVIEWER, evaluation, db=db)
    assert result["snap_id"] == str(evaluation)
    assert len(result["items"]) == 9
    item = next(row for row in result["items"] if (row["sub_id"], row["point_id"]) == ("B02", "Q1"))
    assert item["raw_value"] == "4" and item["process"] == "(2+4+9)÷3=4"
    assert item["question_id"] == "Q1" and item["standard"] == "5" and item["max_score"] == "2"
    assert item["prompt"]
    assert set(result) == {"snap_id", "items"}
    assert set(item) == {
        "sub_id", "point_id", "raw_value", "process", "question_id", "prompt",
        "standard", "max_score", "methods",
    }
    with pytest.raises(HTTPException) as exc:
        references_input(OPERATOR, evaluation, db=db)
    assert exc.value.status_code == 404


@pytest.mark.parametrize("statement", [
    "UPDATE snapshot SET dataset = 'dev' WHERE snap_id = :snap",
    "UPDATE snapshot SET source = source - 'evaluation_kind' WHERE snap_id = :snap",
    "UPDATE snapshot SET source = source - 'evaluation_reviewer' WHERE snap_id = :snap",
    "UPDATE snapshot SET created_by = 'T03' WHERE snap_id = :snap",
    "UPDATE assignment SET teacher_id = 'T03' WHERE work_id = 'W01'",
    "UPDATE member SET enabled = false WHERE user_id = 'T01'",
    "UPDATE member SET enabled = false WHERE user_id = 'T03'",
    "UPDATE member SET session_version = 2 WHERE user_id = 'T03'",
    "UPDATE member SET class_id = 'C02' WHERE user_id = 'T03'",
])
def test_reference_scope_checks_current_roles_and_synthetic_origin(db, evaluation, statement):
    from app.services.references import references_input

    db.execute(text(statement), {"snap": evaluation})
    with pytest.raises(HTTPException) as exc:
        references_input(REVIEWER, evaluation, db=db)
    assert exc.value.status_code == 404


@pytest.mark.parametrize("data", [
    {"request_id": 17, "items": []},
    {"request_id": "a", "items": [{"sub_id": "B01", "point_id": "Q1", "score": 0,
                                  "evidence": {"status": "undetermined"}}]},
    {"request_id": "a", "items": [{"sub_id": "B01", "point_id": "Q1", "score": "0",
                                  "evidence": {"status": "undetermined", "basis": "多余"}}]},
    {"request_id": "a", "items": [{"sub_id": "B01", "point_id": "Q1", "score": "0",
                                  "evidence": {"status": "supported", "basis": "\t "}}]},
])
def test_reference_command_rejects_invalid_field_shapes(data):
    from app.services.references import ReferenceCommand

    with pytest.raises(ValidationError):
        ReferenceCommand.model_validate(data)


@pytest.mark.parametrize("invalid", ["missing", "duplicate", "blank", "over", "under", "infinite", "scale"])
def test_invalid_freeze_leaves_no_reference_or_receipt(db, evaluation, labels, batch, invalid):
    from app.services.references import ReferenceCommand, eval_scope, freeze_reference, require_frozen

    if invalid == "missing":
        labels.pop()
    elif invalid == "duplicate":
        labels.append(labels[0])
    elif invalid == "blank":
        sub, point = next(key for key, answer in batch.answers.items() if answer.status == "blank")
        labels.append({**labels[0], "sub_id": sub, "point_id": point})
    else:
        labels[0]["score"] = {"over": "2.01", "under": "-1", "infinite": "NaN",
                               "scale": "0." + "0" * 16384}[invalid]
    command = ReferenceCommand(request_id="freeze", items=labels)
    with pytest.raises(HTTPException) as exc:
        freeze_reference(REVIEWER, evaluation, command, db=db)
    assert exc.value.status_code == 422
    assert db.scalar(text("SELECT count(*) FROM teacher_ref")) == 0
    assert db.scalar(text("SELECT count(*) FROM command_receipt")) == 0
    scope = eval_scope(OPERATOR, evaluation, db=db, role="operator")
    with pytest.raises(HTTPException) as exc:
        require_frozen(db, scope)
    assert exc.value.status_code == 409


def test_freeze_writes_all_labels_once_and_reuses_identical_request(db, evaluation, labels):
    from app.services.references import ReferenceCommand, eval_scope, freeze_reference, require_frozen

    receipt = freeze_reference(REVIEWER, evaluation, ReferenceCommand(request_id="freeze", items=labels), db=db)
    assert (receipt.snap_id, receipt.frozen) == (str(evaluation), 9)
    previous = freeze_reference(
        REVIEWER, evaluation, ReferenceCommand(request_id="freeze", items=labels[::-1]), db=db,
    )
    assert receipt == previous
    for request, items in [
        ("freeze", [{**labels[0], "score": "0"}] + labels[1:]), ("replace", labels),
    ]:
        with pytest.raises(HTTPException) as exc:
            freeze_reference(REVIEWER, evaluation, ReferenceCommand(request_id=request, items=items), db=db)
        assert exc.value.status_code == 409
    assert db.execute(text("""
        SELECT count(*), count(DISTINCT frozen_at), count(DISTINCT reviewer_id)
        FROM teacher_ref
    """)).one() == (9, 1, 1)
    assert db.scalar(text("""
        SELECT evidence FROM teacher_ref WHERE sub_id = 'B02' AND point_id = 'Q1'
    """)) == {"status": "supported", "basis": "列式可核对"}
    scope = eval_scope(OPERATOR, evaluation, db=db, role="operator")
    require_frozen(db, scope)
    with pytest.raises(IntegrityError) as exc, db.begin_nested():
        db.execute(text("UPDATE teacher_ref SET reference_score = 0 WHERE sub_id = 'B02' AND point_id = 'Q1'"))
    assert isinstance(exc.value.orig, CheckViolation)
    db.execute(text("DELETE FROM teacher_ref WHERE sub_id = 'B02' AND point_id = 'Q1'"))
    with pytest.raises(HTTPException) as exc:
        require_frozen(db, scope)
    assert exc.value.status_code == 409


def test_first_freeze_rejects_snapshot_with_preexisting_run(db, evaluation, labels):
    from app.services.references import ReferenceCommand, freeze_reference

    db.execute(text("""
        INSERT INTO analysis_run (work_id, snap_id, actor_id, request_id, params, purpose,
                                  strategy, mode, pair_id, reviewer_id, state, step,
                                  done, total, progress_log, plan, versions)
        VALUES ('W01', :snap, 'T01', 'run', '{}', 'experiment', 'rule_only', 'off', 'P1',
                'T03', 'queued', 'queued', 0, 12, '[]', '{}', '{}')
    """), {"snap": evaluation})
    with pytest.raises(HTTPException) as exc:
        freeze_reference(REVIEWER, evaluation, ReferenceCommand(request_id="freeze", items=labels), db=db)
    assert exc.value.status_code == 409
    assert db.scalar(text("SELECT count(*) FROM teacher_ref")) == 0
