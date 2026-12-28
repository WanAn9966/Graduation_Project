import pytest
from sqlalchemy import text

from test_run_api import _import, _writes

pytestmark = pytest.mark.postgres


def test_review_inputs_preserve_frozen_text_and_manifest_order(import_ready, m01, packet_data, db):
    teacher = import_ready
    m01.questions = m01.questions[:2]
    m01.points = [m01.points[1], m01.points[0]]
    m01.submitted = [m01.submitted[1], m01.submitted[0]]
    m01.concepts["_sa_mean"] = m01.concepts["K1"]
    m01.points[1].concept_id = "_sa_mean"
    m01.points[1].standard = "+005.00"
    m01.points[1].max_score = "02.0"
    packet_data["submissions"] = packet_data["submissions"][:2]
    for submission in packet_data["submissions"]:
        submission["answers"] = submission["answers"][:2]
    packet_data["submissions"][0]["answers"][1].update(raw_value="+05.0", process=" 2+4+9\n÷3 ")
    packet_data["submissions"][1]["answers"][1] = {"point_id": "Q2", "status": "blank"}
    snap = _import(teacher, packet_data)
    m01.concepts["_sa_mean"] = "修改后的知识点"
    m01.questions[0].prompt = "修改后的题干"

    before = _writes(db)
    response = teacher.get(f"/api/snapshots/{snap}/review-inputs")
    assert response.status_code == 200
    assert response.json() == {
        "work_id": "W01", "snap_id": snap,
        "concepts": {"K2": "中位数", "_sa_mean": "算术平均数"},
        "points": [
            {"point_id": "Q2", "question_id": "Q2", "concept_id": "K2",
             "prompt": "计算 2、4、9 的中位数。", "standard": "4", "max_score": "2"},
            {"point_id": "Q1", "question_id": "Q1", "concept_id": "_sa_mean",
             "prompt": "计算 2、4、9 的算术平均数。", "standard": "+005.00", "max_score": "02.0"},
        ],
        "submissions": [{"sub_id": "B02", "student_code": "S02"},
                        {"sub_id": "B01", "student_code": "S01"}],
        "answers": [
            {"sub_id": "B02", "point_id": "Q2", "status": "blank", "raw_value": None, "process": None},
            {"sub_id": "B02", "point_id": "Q1", "status": "answered",
             "raw_value": "4", "process": "(2+4+9)÷3=4"},
            {"sub_id": "B01", "point_id": "Q2", "status": "answered",
             "raw_value": "+05.0", "process": " 2+4+9\n÷3 "},
            {"sub_id": "B01", "point_id": "Q1", "status": "answered", "raw_value": "5", "process": None},
        ],
    }
    assert _writes(db) == before


def test_review_inputs_require_current_teacher_and_visible_dataset(
        import_ready, packet_data, db, client, s01, t02):
    teacher = import_ready
    snap = _import(teacher, packet_data)
    path = f"/api/snapshots/{snap}/review-inputs"
    assert client.get(path).status_code == 401
    assert s01.get(path).status_code == 403
    assert t02.get(path).status_code == 404
    db.execute(text("UPDATE snapshot SET dataset='eval' WHERE snap_id=:snap"), {"snap": snap})
    assert teacher.get(path).status_code == 404
    db.execute(text("UPDATE snapshot SET dataset='dev' WHERE snap_id=:snap"), {"snap": snap})
    assert teacher.get(path).status_code == 200
    db.execute(text("UPDATE assignment SET teacher_id='T03' WHERE work_id='W01'"))
    assert teacher.get(path).status_code == 404
