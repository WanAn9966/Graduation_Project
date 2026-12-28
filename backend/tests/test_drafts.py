"""Teacher review of the M01 packet through committed HTTP transactions."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Barrier

import pytest
from sqlalchemy import event, text

from conftest import logged_in
from test_policy_runs import execute
from test_runs import detail, post, snap, submit

pytestmark = pytest.mark.postgres
CREATE = "/api/works/W01/drafts"
TARGET = {"sub_id": "B02", "point_id": "Q1"}
FULL = {"sub_id": "B01", "point_id": "Q1"}
BLANK = {"sub_id": "B03", "point_id": "Q1"}
EDIT = dict(request_id="edit-01", expected_rev=1, reason="本次获准给列式分",
            score="1", public_basis="列式正确得 1 分，计算结果有误")


@pytest.fixture
def run_id(teacher, snap, db_engine):
    rid = submit(teacher, snap, "start")["run_id"]
    execute(db_engine, int(rid))
    return rid


@pytest.fixture
def draft(teacher, run_id):
    response = post(teacher, CREATE, dict(run_id=run_id, request_id="create"))
    assert response.status_code == 201, response.text
    data = response.json()
    assert data["run_id"] == run_id and isinstance(data["draft_id"], str)
    assert (data["rev"], data["state"]) == (1, "reviewing")
    return f"/api/drafts/{data['draft_id']}"


@pytest.fixture
def reviewer(draft, server, accounts, db_engine):
    # Changing can_adjust invalidates existing sessions.
    with db_engine.begin() as db:
        db.execute(text("UPDATE member SET can_adjust=true WHERE user_id='T01'"))
    yield from logged_in(server, accounts, "T01")


def read(user, path):
    response = user.get(path)
    assert response.status_code == 200, response.text
    return response.json()


def item(view, key=TARGET):
    row, = [row for row in view["items"] if row["sub_id"] == key["sub_id"]
            and row["point_id"] == key["point_id"]]
    return row


def headers(user):
    token = read(user, "/api/session")["csrf_token"]
    return {"Origin": "https://testserver", "X-CSRF-Token": token}


def patch(user, draft, body=EDIT, key=TARGET):
    return user.patch(f"{draft}/items/{key['sub_id']}/{key['point_id']}", json=body, headers=headers(user))


def confirm(user, draft, request, rev, scope, *items):
    body = dict(request_id=request, expected_rev=rev, scope=scope)
    if items:
        body["items"] = list(items)
    return post(user, draft + "/confirmations", body)


def test_partial_credit_recomputes_both_reports_and_preserves_initial_mark(reviewer, draft, run_id):
    original = detail(reviewer, run_id)
    view = read(reviewer, draft)
    assert len(view["items"]) == 12 and view["report"] == original["report"]
    assert item(view)["initial_score"] == "0" and not item(view)["ever_adjusted"]
    assert confirm(reviewer, draft, "one", 1, "single", TARGET).status_code == 200
    result = patch(reviewer, draft)
    assert result.status_code == 200, result.text
    changed = read(reviewer, draft)
    assert changed["rev"] == result.json()["rev"] == 2
    report = changed["report"]
    assert result.json()["report"] == report
    assert report["earned"] == "19" and report["by_student"]["B02"]["earned"] == "6"
    assert report["by_concept"]["K1"]["earned"] == "9"
    assert report["by_concept"]["K2"]["earned"] == "10"
    row = item(changed)
    assert (row["initial_score"], row["score"], row["ever_adjusted"]) == ("0", "1", True)
    assert row["item_rev"] == 2 and row["ok_rev"] is None and changed["confirmed_rev"] is None
    edit, = [e for e in changed["events"] if e["action"] == "edit"]
    assert edit["actor_id"] == "T01" and edit["reason"] == EDIT["reason"]
    assert edit["before_data"]["score"] == "0" and edit["after_data"]["score"] == "1"
    assert detail(reviewer, run_id) == original


def test_creation_replay_does_not_move_the_active_pointer(teacher, draft, run_id, db_engine):
    body = dict(run_id=run_id, request_id="create")
    again = post(teacher, CREATE, body)
    assert again.status_code == 201 and draft.endswith("/" + again.json()["draft_id"])
    assert post(teacher, CREATE, body | {"request_id": "new"}).status_code == 409
    with db_engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM draft")) == 1
        assert str(db.scalar(text("SELECT active_draft_id FROM assignment WHERE work_id='W01'"))) == (
            again.json()["draft_id"])


def test_replay_precedes_revision_check_but_requires_same_command(reviewer, draft):
    response = patch(reviewer, draft)
    assert response.status_code == 200
    assert patch(reviewer, draft).json() == response.json()
    assert patch(reviewer, draft, EDIT | {"score": "2"}).status_code == 409
    assert patch(reviewer, draft, EDIT, FULL).status_code == 409
    assert patch(reviewer, draft, EDIT | {"request_id": "stale"}).status_code == 409
    assert confirm(reviewer, draft, "old", 1, "single", TARGET).status_code == 409
    assert confirm(reviewer, draft, EDIT["request_id"], 2, "single", TARGET).status_code == 409
    view = read(reviewer, draft)
    assert view["rev"] == 2 and item(view)["ok_rev"] is None
    assert [e["action"] for e in view["events"]].count("edit") == 1


def test_same_values_do_not_invalidate_confirmation(reviewer, draft):
    assert patch(reviewer, draft).status_code == 200
    assert confirm(reviewer, draft, "one", 2, "single", TARGET).status_code == 200
    before = read(reviewer, draft)
    assert patch(reviewer, draft, EDIT | dict(request_id="again", expected_rev=2)).status_code == 200
    assert read(reviewer, draft) == before


def test_batch_is_atomic_and_accepts_unanswered_and_unmodified_full_marks(teacher, draft):
    assert confirm(teacher, draft, "mixed", 1, "batch", FULL, TARGET).status_code == 422
    assert all(row["ok_rev"] is None for row in read(teacher, draft)["items"])
    assert confirm(teacher, draft, "batch", 1, "batch", FULL, BLANK).status_code == 200
    view = read(teacher, draft)
    assert view["rev"] == 1 and view["confirmed_rev"] is None
    assert item(view, FULL)["ok_rev"] == item(view, BLANK)["ok_rev"] == 1
    assert sum(row["ok_rev"] is not None for row in view["items"]) == 2
    checks = read(teacher, draft + "/checks")
    assert not checks["can_publish"] and checks["blockers"]
    assert confirm(teacher, draft, "early", 1, "all").status_code == 409


def test_adjusting_to_full_clears_diagnosis_but_still_needs_individual_review(reviewer, draft):
    assert item(read(reviewer, draft))["diagnosis"] is not None
    body = EDIT | dict(score="2", public_basis="本次按正确列式给满分")
    assert patch(reviewer, draft, body).status_code == 200
    row = item(read(reviewer, draft))
    assert row["score"] == "2" and row["diagnosis"] is None and row["ever_adjusted"]
    assert confirm(reviewer, draft, "batch", 2, "batch", FULL, TARGET).status_code == 422
    assert confirm(reviewer, draft, "single", 2, "single", TARGET).status_code == 200


def test_teacher_without_adjustment_grant_can_only_edit_feedback(teacher, draft):
    assert patch(teacher, draft).status_code == 403
    advice = dict(request_id="advice", expected_rev=1, reason="补充步骤", advice="先核对三个数的和。")
    assert patch(teacher, draft, advice).status_code == 200
    row = item(read(teacher, draft))
    assert row["score"] == "0" and row["advice"] == advice["advice"]
    assert not row["ever_adjusted"]


def test_recheck_authorization_before_returning_a_receipt(reviewer, draft, db_engine):
    assert patch(reviewer, draft).status_code == 200
    with db_engine.begin() as db:
        db.execute(text("UPDATE assignment SET teacher_id='T02' WHERE work_id='W01'"))
    assert reviewer.get(draft).status_code == 404
    assert reviewer.get(draft + "/checks").status_code == 404
    assert patch(reviewer, draft).status_code == 404
    assert confirm(reviewer, draft, "single", 2, "single", TARGET).status_code == 404


def test_invalid_score_or_incomplete_edit_never_changes_draft(reviewer, draft):
    before = read(reviewer, draft)
    for index, change in enumerate((dict(score="-1"), dict(score="2.01"), dict(score=1),
                                    dict(reason=" "), dict(public_basis=" "))):
        body = EDIT | change | dict(request_id=f"bad-{index}")
        assert patch(reviewer, draft, body).status_code == 422, change
    assert patch(reviewer, draft, EDIT, BLANK).status_code == 422
    assert read(reviewer, draft) == before


def test_all_points_require_advice_before_final_confirmation(teacher, draft):
    for row in read(teacher, draft)["items"]:
        key = dict(sub_id=row["sub_id"], point_id=row["point_id"])
        assert confirm(teacher, draft, f"ok-{row['sub_id']}-{row['point_id']}", 1,
                       "single", key).status_code == 200
    assert confirm(teacher, draft, "incomplete", 1, "all").status_code == 409
    assert read(teacher, draft)["confirmed_rev"] is None


def test_advice_edit_invalidates_item_and_whole_draft_only(teacher, draft, db_engine):
    rev = 1
    for row in read(teacher, draft)["items"]:
        key = dict(sub_id=row["sub_id"], point_id=row["point_id"])
        name = f"{row['sub_id']}-{row['point_id']}"
        if row["score"] == "0":
            body = dict(request_id=f"adv-{name}", expected_rev=rev, reason="补充练习",
                        advice="用 1、3、8、12 分别练习均值和中位数，并核对计算。")
            assert patch(teacher, draft, body, key).status_code == 200
            rev += 1
        assert confirm(teacher, draft, f"ok-{name}", rev, "single", key).status_code == 200
    assert not read(teacher, draft + "/checks")["can_publish"]
    assert confirm(teacher, draft, "all", rev, "all").status_code == 200
    approved = read(teacher, draft)
    assert approved["state"] == "confirmed" and approved["confirmed_rev"] == rev
    assert read(teacher, draft + "/checks")["can_publish"]
    with db_engine.begin() as db:
        db.execute(text("UPDATE assignment SET active_draft_id=NULL WHERE work_id='W01'"))
    assert not read(teacher, draft + "/checks")["can_publish"]
    with db_engine.begin() as db:
        db.execute(text("UPDATE assignment SET active_draft_id=:id WHERE work_id='W01'"),
                   {"id": int(approved["draft_id"])})
    body = dict(request_id="clarify", expected_rev=rev, reason="给出针对均值的步骤",
                advice="先计算 2、4、9 的总和，再除以 3。")
    assert patch(teacher, draft, body).status_code == 200
    changed = read(teacher, draft)
    assert changed["rev"] == rev + 1 and changed["confirmed_rev"] is None
    assert changed["state"] == "reviewing" and changed["report"] == approved["report"]
    assert item(changed)["ok_rev"] is None and item(changed)["advice"] == body["advice"]
    assert item(changed, FULL)["ok_rev"] == 1
    assert not read(teacher, draft + "/checks")["can_publish"]


def test_adjustment_replay_after_grant_revocation(reviewer, draft, db_engine, server, accounts):
    assert patch(reviewer, draft).status_code == 200
    before = read(reviewer, draft)
    with db_engine.begin() as db:
        db.execute(text("UPDATE member SET can_adjust=false WHERE user_id='T01'"))
    with contextmanager(logged_in)(server, accounts, "T01") as restricted:
        assert patch(restricted, draft).status_code == 403
        assert read(restricted, draft) == before


def test_student_and_other_teacher_cannot_review_or_create(server, accounts, draft, run_id, teacher):
    before = read(teacher, draft)
    for identity, status in (("U01", 403), ("T02", 404)):
        with contextmanager(logged_in)(server, accounts, identity) as user:
            assert user.get(draft).status_code == status
            assert user.get(draft + "/checks").status_code == status
            assert patch(user, draft).status_code == status
            assert post(user, CREATE, dict(run_id=run_id, request_id="create")).status_code == status
    assert read(teacher, draft) == before


def concurrent_edits(reviewer, draft, db_engine, commands):
    barrier = Barrier(2, timeout=10)
    connections = set()
    request_headers = headers(reviewer)

    def synchronize(conn):
        connections.add(conn.connection.dbapi_connection.info.backend_pid)
        barrier.wait()

    def attempt(body):
        return reviewer.patch(draft + "/items/B02/Q1", json=body, headers=request_headers)

    event.listen(db_engine, "begin", synchronize)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(attempt, commands))
    finally:
        event.remove(db_engine, "begin", synchronize)
    assert len(connections) == 2
    return responses


def test_simultaneous_retries_share_one_receipt_and_one_event(reviewer, draft, db_engine):
    first, second = concurrent_edits(reviewer, draft, db_engine, (EDIT, EDIT))
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    view = read(reviewer, draft)
    assert first.json()["rev"] == view["rev"] == 2
    assert item(view)["score"] == "1"
    assert [e["action"] for e in view["events"]].count("edit") == 1


def test_two_connections_editing_same_revision_only_one_commits(reviewer, draft, db_engine):
    commands = [EDIT | dict(request_id=f"race-{n}", score=str(n)) for n in (1, 2)]
    responses = concurrent_edits(reviewer, draft, db_engine, commands)
    assert sorted(response.status_code for response in responses) == [200, 409]
    view = read(reviewer, draft)
    assert view["rev"] == 2
    winner = next(i for i, r in enumerate(responses, 1) if r.status_code == 200)
    assert item(view)["score"] == str(winner)
    assert [e["action"] for e in view["events"]].count("edit") == 1


def test_all_command_retries_recheck_snapshot_visibility(reviewer, draft, run_id, db_engine):
    assert patch(reviewer, draft).status_code == 200
    assert confirm(reviewer, draft, "checked", 2, "single", TARGET).status_code == 200
    with db_engine.begin() as db:
        db.execute(text("UPDATE snapshot SET dataset='eval' WHERE work_id='W01'"))
    assert reviewer.get(draft).status_code == 404
    retries = [
        post(reviewer, CREATE, dict(request_id="create", run_id=run_id)),
        patch(reviewer, draft),
        confirm(reviewer, draft, "checked", 2, "single", TARGET),
    ]
    assert [response.status_code for response in retries] == [404, 404, 404]
    assert all("B01" not in response.text for response in retries)


@pytest.mark.parametrize("fault", [
    "diagnosis=jsonb_build_object('private','OTHER_ANSWER')",
    "score=1, diagnosis=NULL",
    "item_rev=2",
])
def test_inconsistent_item_cannot_be_read_or_confirmed(teacher, draft, db_engine, fault):
    with db_engine.begin() as db:
        db.execute(text(f"UPDATE draft_item SET {fault} WHERE sub_id='B02' AND point_id='Q1'"))
    for response in (teacher.get(draft), teacher.get(draft + "/checks"),
                     confirm(teacher, draft, "blocked", 1, "single", TARGET)):
        assert response.status_code == 409
        assert "OTHER_ANSWER" not in response.text


def test_review_workspace_receipts_and_statistics_match_the_selected_snapshot(reviewer, draft):
    original = read(reviewer, draft)
    receipt = patch(reviewer, draft).json()
    assert receipt["item"] == TARGET
    assert receipt["impact"] == {
        "concept_id": "K1", "score": ["0", "1"], "student_earned": ["5", "6"],
        "class_earned": ["18", "19"], "concept_earned": ["8", "9"],
    }
    checked = confirm(reviewer, draft, "checked", 2, "single", TARGET).json()
    assert checked["items"] == [TARGET]
    assert checked["blockers"] == read(reviewer, draft + "/checks")["blockers"]
    assert "blockers" not in read(reviewer, draft)["events"][-1]["after_data"]
    workspace = read(reviewer, "/api/works/W01/workspace?snap_id=" + original["snap_id"])
    assert workspace["active_draft"] == {
        "draft_id": original["draft_id"], "run_id": original["run_id"], "rev": 2, "state": "reviewing",
    }
    assert patch(reviewer, draft).json() == receipt


def test_legacy_unknown_event_survives_advice_edits_until_a_score_change(reviewer, draft, db_engine):
    decision = dict(request_id="unknown", expected_rev=1, reason="原过程不足以支持该判断",
                    diagnosis="unknown")
    assert patch(reviewer, draft, decision).status_code == 200
    with db_engine.begin() as db:
        # The previous version saved an explicit dismissal only in the edit event.
        db.execute(text("UPDATE draft_item SET diagnosis=NULL WHERE sub_id='B02' AND point_id='Q1'"))
        db.execute(text("""
            UPDATE review_event SET after_data=after_data-'diagnosis_unknown',
                before_data=before_data-'diagnosis_unknown' WHERE request_id='unknown'
        """))
    assert item(read(reviewer, draft))["diagnosis_unknown"] is True
    advice = dict(request_id="advise", expected_rev=2, reason="说明练习步骤", advice="先核对加法。")
    assert patch(reviewer, draft, advice).status_code == 200
    assert item(read(reviewer, draft))["diagnosis_unknown"] is True
    assert patch(reviewer, draft, EDIT | {"expected_rev": 3}).status_code == 200
    assert item(read(reviewer, draft))["diagnosis_unknown"] is False
