"""A correction belongs to the current release, never to a later rerun."""

import pytest
from sqlalchemy import text

from test_drafts import CREATE, EDIT, TARGET, confirm, draft, item, patch, read, reviewer, run_id
from test_policy_runs import execute
from test_publish import approve, publish
from test_runs import post, snap, submit

pytestmark = pytest.mark.postgres


def test_only_a_published_draft_can_be_the_base(teacher, draft, run_id):
    base_id = read(teacher, draft)["draft_id"]
    body = dict(request_id="correct", base_draft_id=base_id)
    assert post(teacher, CREATE, body).status_code == 409
    assert post(teacher, CREATE, dict(request_id="missing")).status_code == 422
    assert post(teacher, CREATE, body | dict(run_id=run_id, replace_draft_id=base_id,
                                             expected_rev=1)).status_code == 422
    active = read(teacher, CREATE + "/active")
    assert active["draft_id"] == base_id
    assert active["base_draft_id"] is None and active["release_no"] is None


def test_correction_copies_effective_feedback_and_legacy_dismissals_without_confirmations(
        reviewer, draft, db_engine):
    other = dict(sub_id="B01", point_id="Q2")
    dismiss = dict(request_id="unknown", expected_rev=1, reason="过程证据不足",
                   diagnosis="unknown", advice="请把数据排序后再取中间的数。")
    assert patch(reviewer, draft, dismiss, other).status_code == 200
    update = EDIT | dict(expected_rev=2, score="2", public_basis="本次按正确列式给满分")
    assert patch(reviewer, draft, update).status_code == 200
    with db_engine.begin() as db:
        # An older draft recorded the teacher's dismissal in the edit event alone.
        db.execute(text("UPDATE draft_item SET diagnosis=NULL WHERE sub_id='B01' AND point_id='Q2'"))
        db.execute(text("""
            UPDATE review_event SET after_data=after_data-'diagnosis_unknown',
                before_data=before_data-'diagnosis_unknown' WHERE request_id='unknown'
        """))
    assert publish(reviewer, draft, approve(reviewer, draft)).status_code == 201
    original = read(reviewer, draft)
    body = dict(request_id="correct", base_draft_id=original["draft_id"])
    response = post(reviewer, CREATE, body)
    assert response.status_code == 201, response.text
    path = "/api/drafts/" + response.json()["draft_id"]
    new = read(reviewer, path)
    assert new["base_draft_id"] == original["draft_id"] and original["release_no"] == 1
    assert (new["rev"], new["confirmed_rev"], new["release_no"], new["state"]) == (1, None, None, "reviewing")
    assert new["run_id"] == original["run_id"] and new["snap_id"] == original["snap_id"]
    assert new["report"]["earned"] == "20" and len(new["items"]) == 12
    assert all(r["item_rev"] == 1 and r["ok_rev"] is None for r in new["items"])
    assert item(new, other)["diagnosis_unknown"] and item(new, other)["advice"] == dismiss["advice"]
    assert item(new)["score"] == "2" and item(new)["ever_adjusted"]
    assert item(new)["public_basis"] == update["public_basis"] and item(new)["diagnosis"] is None
    assert confirm(reviewer, path, "batch", 1, "batch", TARGET).status_code == 422
    assert confirm(reviewer, path, "early", 1, "all").status_code == 409
    assert read(reviewer, draft) == original


def test_correction_rejects_reruns_and_stale_bases_but_replays_the_original_receipt(
        teacher, draft, run_id, snap, db_engine):
    first = publish(teacher, draft, approve(teacher, draft))
    assert first.status_code == 201
    rerun = submit(teacher, snap, "rerun")["run_id"]
    execute(db_engine, int(rerun))
    body = dict(request_id="correct", base_draft_id=first.json()["draft_id"], run_id=run_id)
    assert post(teacher, CREATE, dict(request_id="fresh", run_id=rerun)).status_code == 409
    assert post(teacher, CREATE, body | dict(run_id=rerun)).status_code == 409
    result = post(teacher, CREATE, body)
    assert result.status_code == 201 and result.json()["run_id"] == run_id
    assert post(teacher, CREATE, body).json() == result.json()
    assert post(teacher, CREATE, body | dict(run_id=rerun)).status_code == 409
    path = "/api/drafts/" + result.json()["draft_id"]
    rev = approve(teacher, path)
    assert post(teacher, CREATE, body | dict(request_id="race")).status_code == 409
    assert publish(teacher, path, rev, "second").status_code == 201
    assert post(teacher, CREATE, body | dict(request_id="stale")).status_code == 409
    assert post(teacher, CREATE, body).json() == result.json()
    assert read(teacher, CREATE + "/active") == {"draft_id": None}
    with db_engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM draft")) == 2
        assert db.scalar(text("SELECT current_release_id FROM assignment")) == int(result.json()["draft_id"])
    with db_engine.begin() as db:
        db.execute(text("""
            UPDATE analysis_run SET purpose='experiment',pair_id='P1',reviewer_id='T01' WHERE run_id=:run
        """), dict(run=int(run_id)))
    assert post(teacher, CREATE, body).status_code == 404


@pytest.mark.parametrize("damage", [
    "UPDATE draft SET state='confirmed',release_no=NULL,published_at=NULL,class_report=NULL",
    "UPDATE draft_item SET ok_rev=NULL WHERE sub_id='B02' AND point_id='Q1'",
    "UPDATE draft_item SET score=1,ever_adjusted=true,diagnosis=NULL WHERE sub_id='B02' AND point_id='Q1'",
    "UPDATE draft_item SET advice='其他人反馈' WHERE sub_id='B02' AND point_id='Q1'",
    "DELETE FROM personal_report WHERE sub_id='B01'",
    "UPDATE analysis_run SET purpose='experiment',pair_id='P1',reviewer_id='T01'",
    "UPDATE snapshot SET dataset='eval'",
])
def test_invalid_release_cannot_be_copied(teacher, draft, db_engine, damage):
    result = publish(teacher, draft, approve(teacher, draft))
    assert result.status_code == 201
    with db_engine.begin() as db:
        db.execute(text(damage))
    body = dict(request_id="correct", base_draft_id=result.json()["draft_id"])
    assert post(teacher, CREATE, body).status_code in (404, 409)
    with db_engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM draft")) == 1
        assert db.scalar(text("SELECT active_draft_id FROM assignment")) is None
        assert not db.scalar(text("SELECT 1 FROM command_receipt WHERE request_id='correct'"))
