from dataclasses import replace
from decimal import Decimal as D, localcontext

import pytest

from app.domain.imports import validate
from app.domain.scoring import score
from app.domain.report import ScoreFault, summarize, verify_scores


def compute(m01, packet):
    batch = validate(m01, packet)
    return summarize(batch, score(batch))


def test_hand_calculation_is_the_oracle_not_an_input(batch, expected):
    marks = score(batch)
    report = summarize(batch, marks)
    verify_scores(batch, marks, report)
    actual = {(m.sub_id, m.point_id): m.score for m in marks}
    assert len(marks) == len(actual) == expected["rows"] == 12
    for sub, vector in expected["marks"].items():
        assert [actual[sub, q] for q in expected["point_order"]] == vector
        person = report.by_student[sub]
        assert person.earned == expected["score_by_student"][batch.students[sub]]
        assert person.max_score == 10
    assert (report.earned, report.max_score, report.answered_max) == (18, 30, 22)
    assert report.rate == D("81.8")
    assert report.point_coverage == (9, 12)
    for key, oracle in expected["concepts"].items():
        k = report.by_concept[key]
        assert (k.earned, k.answered_max) == tuple(oracle["score"])
        assert k.people_coverage == tuple(oracle["people"])
        assert k.point_coverage == tuple(oracle["points"])
        assert (k.lost, k.blank_max) == (oracle["lost"], oracle["blank_max"])
    assert report.by_concept["K2"].rate == D("83.3")
    assert report.by_student["B03"].by_concept["K1"].rate is None
    k = report.by_student["B02"].by_concept["K2"]
    assert (k.rate, k.point_coverage) == (D("100.0"), (1, 2))
    assert all(m.basis for m in marks)


@pytest.mark.parametrize(("raw", "points"), [
    ("5.0", 18), ("0", 16), ("-0.0", 16), ("5.0000000000000001", 16),
])
def test_decimal_equality_does_not_use_float(m01, packet, raw, points):
    packet.submissions[0].answers[0].raw_value = raw
    r = compute(m01, packet)
    assert (r.earned, r.answered_max) == (points, 22)
    assert r.by_concept["K1"].earned == points - 10


def test_omitting_a_wrong_answer_changes_coverage_not_total(m01, packet):
    a = packet.submissions[0].answers[1]
    a.status, a.raw_value, a.process = "blank", None, None
    r = compute(m01, packet)
    k = r.by_concept["K2"]
    assert (k.earned, k.answered_max, k.rate) == (10, 10, D("100.0"))
    assert k.people_coverage == (3, 3)
    assert k.point_coverage == (4, 6)
    assert (r.earned, k.lost, k.blank_max) == (18, 0, 5)


@pytest.mark.parametrize("all_blank", [False, True])
def test_no_evidence_is_not_zero(m01, packet, all_blank):
    for s in packet.submissions:
        for a in s.answers:
            if all_blank or a.point_id in {"Q1", "Q3a"}:
                a.status, a.raw_value, a.process = "blank", None, None
    r = compute(m01, packet)
    assert r.max_score == 30
    assert r.earned == (0 if all_blank else 10)
    k = r.by_concept["K1"]
    assert k.rate is None
    assert (k.earned, k.answered_max, k.lost, k.blank_max) == (0, 0, 0, 15)
    assert (k.people_coverage, k.point_coverage) == ((0, 3), (0, 6))
    if all_blank:
        assert r.rate is None
        assert r.people_coverage == (0, 3)


def test_grade_does_not_depend_on_order_name_or_process(m01, packet):
    packet.submissions[0].answers[0].process = "这段文字不应参与判分"
    m01.points.reverse()
    m01.submitted.reverse()
    packet.submissions[0].answers.reverse()
    m01.roster.append("S04")
    r = compute(m01, packet)
    assert (r.earned, r.max_score, r.people_coverage) == (18, 30, (3, 3))
    assert len(r.by_student) == 3


def test_change_without_replacing_initial_marks(batch):
    marks = score(batch)
    preview = [
        replace(m, score=D(1)) if (m.sub_id, m.point_id) == ("B02", "Q1") else m
        for m in marks
    ]
    r = summarize(batch, preview)
    assert (r.earned, r.by_student["B02"].earned) == (19, 6)
    assert r.by_concept["K1"].rate == D("90.0")
    assert r.by_concept["K2"] == summarize(batch, marks).by_concept["K2"]
    assert summarize(batch, marks).earned == 18
    with pytest.raises(ScoreFault):
        verify_scores(batch, preview, r)


@pytest.mark.parametrize("problem", ["repeated", "missing", "foreign", "blank", "low", "high", "nan", "float"])
def test_refuse_invalid_mark_sets(batch, problem):
    marks = score(batch)
    if problem == "repeated":
        marks[4] = marks[1]  # 同为零分，总行数与总分不变
    elif problem == "missing":
        marks.pop()
    elif problem == "foreign":
        marks[0] = replace(marks[0], sub_id="B99")
    elif problem == "blank":
        marks[8] = replace(marks[8], score=D(1))
    else:
        invalid = {"low": D(-1), "high": D(3), "nan": D("NaN"), "float": 1.0}
        marks[0] = replace(marks[0], score=invalid[problem])
    with pytest.raises(ScoreFault):
        summarize(batch, marks)


def test_equal_total_swapped_scores_do_not_pass_verification(batch):
    marks = score(batch)
    marks[0] = replace(marks[0], score=D(0))
    marks[4] = replace(marks[4], score=D(2))
    r = summarize(batch, marks)
    assert r.earned == 18
    with pytest.raises(ScoreFault):
        verify_scores(batch, marks, r)


def test_reject_corrupted_coverage_even_if_total_is_correct(batch):
    marks = score(batch)
    r = summarize(batch, marks)
    r.by_concept["K2"] = replace(r.by_concept["K2"], point_coverage=(6, 6))
    with pytest.raises(ScoreFault):
        verify_scores(batch, marks, r)


def test_half_up_only_at_output(m01, packet):
    # B01 用三个得分点合计 1，另一个 15 分点答错，1/16 = 6.25%。
    for p, maximum in zip(m01.points, ["0.1", "15", "0.2", "0.7"], strict=True):
        p.max_score = maximum
    for q, maximum in zip(m01.questions, ["0.1", "15", "0.9"], strict=True):
        q.max_score = maximum
    with localcontext() as ctx:
        ctx.prec = 2
        person = compute(m01, packet).by_student["B01"]
        assert (person.earned, person.answered_max, person.rate) == (1, 16, D("6.3"))


@pytest.mark.parametrize("index", [1, 8])
def test_reject_wrong_basis_with_correct_score(batch, index):
    marks = score(batch)
    marks[0] = replace(marks[0], basis=marks[index].basis)
    with pytest.raises(ScoreFault, match="B01.*Q1"):
        verify_scores(batch, marks, summarize(batch, marks))
