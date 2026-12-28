import json
from decimal import Decimal

import pytest

from app.domain.imports import ImportFault, parse_manifest, parse_packet, validate


def test_snapshot_order_binding_and_raw_value(m01, packet):
    packet.submissions[0].answers[0].raw_value = "5.00"
    packet.submissions.reverse()
    packet.submissions[0].answers.reverse()
    batch = validate(m01, packet, independent=True)
    assert (batch.check_level, batch.unsubmitted) == ("independent", 0)
    assert list(batch.students) == ["B01", "B02", "B03"]
    assert list(batch.answers) == [
        (s, p) for s in batch.students for p in ("Q1", "Q2", "Q3a", "Q3b")
    ]
    assert batch.students["B03"] == "S03"
    assert batch.answers["B01", "Q1"].raw_value == "5.00"
    assert batch.answers["B01", "Q1"].value_num == Decimal(5)
    assert batch.answers["B03", "Q1"].value_num is None
    assert batch.points["Q3a"].question_id == batch.points["Q3b"].question_id == "Q3"
    packet.submissions.clear()
    assert len(batch.answers) == 12
    with pytest.raises(TypeError):
        batch.answers["B03", "Q1"] = None


def test_replaced_point(m01, packet):
    rows = packet.submissions[0].answers
    rows[1] = rows[0].model_copy()
    with pytest.raises(ImportFault) as error:
        validate(m01, packet)
    assert error.value.missing == {("B01", "Q2")}
    assert error.value.duplicates == {("B01", "Q1")}


def test_missing_entire_question(m01, packet):
    for s in packet.submissions:
        s.answers.pop(1)
    with pytest.raises(ImportFault) as error:
        validate(m01, packet)
    assert error.value.missing == {(s, "Q2") for s in ("B01", "B02", "B03")}


def test_missing_entire_submission(m01, packet):
    packet.submissions.pop()
    with pytest.raises(ImportFault) as error:
        validate(m01, packet)
    assert error.value.missing == {("B03", p) for p in ("Q1", "Q2", "Q3a", "Q3b")}


def test_same_set_different_owners(m01, packet):
    first, second = packet.submissions[:2]
    first.student_code, second.student_code = second.student_code, first.student_code
    with pytest.raises(ImportFault, match="B01.*student_code"):
        validate(m01, packet)


@pytest.mark.parametrize("target", ["roster_complete", "submissions_complete", "source"])
def test_partial_sources_do_not_prove_non_submission(m01, packet, target):
    if target != "source":
        setattr(m01, target, False)
    batch = validate(m01, packet, independent=target != "source")
    assert (batch.check_level, batch.unsubmitted, len(batch.students)) == ("internal", None, 3)
    packet.submissions[1].student_code = "S01"
    with pytest.raises(ImportFault):
        validate(m01, packet, independent=False)


def test_incomplete_submission_list_still_checks_known_pairs(m01, packet):
    m01.submissions_complete = False
    m01.submitted.pop()
    assert validate(m01, packet).unsubmitted is None
    packet.submissions.pop(0)
    with pytest.raises(ImportFault, match="B01"):
        validate(m01, packet)


def test_non_submitter_does_not_receive_answers(m01, packet):
    m01.roster.append("S04")
    assert validate(m01, packet).unsubmitted is None
    batch = validate(m01, packet, independent=True)
    assert batch.unsubmitted == 1
    assert len(batch.answers) == 12


@pytest.mark.parametrize("case", [
    "same_sub", "same_student", "duplicate_point", "duplicate_question", "duplicate_roster",
    "duplicate_binding", "extra_answer", "unknown_concept", "unknown_method", "wrong_question",
    "wrong_work", "wrong_manifest", "total", "missing_rule", "unlisted_student", "empty_group",
])
def test_inconsistent_keys_and_rules(m01, packet, case):
    if case == "same_sub":
        packet.submissions.append(packet.submissions[0])
    elif case == "same_student":
        packet.submissions[0].student_code = "S02"
        m01.submitted[0].student_code = "S02"
    elif case == "duplicate_point":
        m01.points.append(m01.points[0])
    elif case == "duplicate_question":
        m01.questions.append(m01.questions[0])
    elif case == "duplicate_roster":
        m01.roster.append("S01")
    elif case == "duplicate_binding":
        m01.submitted.append(m01.submitted[1])
    elif case == "extra_answer":
        packet.submissions[1].answers[0].point_id = "Q0"
    elif case == "unknown_concept":
        m01.points[0].concept_id = "K3"
    elif case == "unknown_method":
        m01.points[1].methods[0].concept_id = "K3"
    elif case == "wrong_question":
        m01.points[0].question_id = "Q4"
    elif case == "wrong_work":
        packet.work_id = "W02"
    elif case == "wrong_manifest":
        packet.manifest_id = "M02"
    elif case == "total":
        m01.questions[-1].max_score = "5"
    elif case == "missing_rule":
        m01.points.pop()
    elif case == "unlisted_student":
        m01.roster.remove("S03")
    elif case == "empty_group":
        packet.submissions.clear()
        m01.submitted.clear()
    with pytest.raises(ImportFault):
        validate(m01, packet)


@pytest.mark.parametrize("field,value", [
    ("standard", "NaN"), ("standard", "-Infinity"), ("max_score", "0"),
    ("max_score", "-2"), ("max_score", "NaN"),
])
def test_invalid_rule_number(m01, packet, field, value):
    setattr(m01.points[0], field, value)
    with pytest.raises(ImportFault, match=field):
        validate(m01, packet)


@pytest.mark.parametrize("status,raw,process", [
    ("answered", None, None), ("answered", "", None), ("answered", "1e3", None),
    ("answered", " 5", None), ("answered", "5", "  "), ("answered", "Infinity", None),
    ("answered", "NaN", None), ("answered", "1_0", None), ("blank", "0", None),
    ("blank", None, "I tried"), ("blank", "", None),
])
def test_state_value_conflict_has_location(m01, packet, status, raw, process):
    a = packet.submissions[0].answers[0]
    a.status, a.raw_value, a.process = status, raw, process
    with pytest.raises(ImportFault, match="B01.*Q1"):
        validate(m01, packet)


@pytest.mark.parametrize("text,key", [
    ('{"raw_value":"4","raw_value":"5"}', "raw_value"),
    ('{"a":{"status":"blank","status":"answered"}}', "status"),
    ('{"value":NaN}', "value.*NaN"), ('{"value":Infinity}', "value.*Infinity"),
    ('{', "JSON"),
])
def test_raw_json_rejected_before_coercion(text, key):
    with pytest.raises(ImportFault, match=key):
        parse_packet(text)


@pytest.mark.parametrize("location", ["roster.3", "concepts.K1"])
def test_manifest_rejects_unstorable_collection_values(manifest_data, location):
    if location == "roster.3":
        manifest_data["roster"].append("S04\0")
    else:
        manifest_data["concepts"]["K1"] = "知识点\0名称"
    with pytest.raises(ImportFault) as error:
        parse_manifest(json.dumps(manifest_data))
    assert f"Manifest.{location} " in str(error.value)
    assert "S04" not in str(error.value) and "知识点" not in str(error.value)


def test_protocol_and_type_validation(manifest_data, packet_data):
    manifest_data["questions"][0]["kind"] = "essay"
    with pytest.raises(ImportFault, match="kind"):
        parse_manifest(json.dumps(manifest_data))
    for invalid in [5, 5.0, True, ["5"]]:
        packet_data["submissions"][0]["answers"][0]["raw_value"] = invalid
        with pytest.raises(ImportFault, match="raw_value"):
            parse_packet(json.dumps(packet_data))
    packet_data["schema_version"] = "unknown"
    with pytest.raises(ImportFault, match="schema_version"):
        parse_packet(json.dumps(packet_data))


def test_reject_tampered_status_after_parsing(m01, packet):
    packet.submissions[0].answers[0].status = "invalid"
    with pytest.raises(ImportFault, match="B01.*Q1.*status"):
        validate(m01, packet)


def test_frozen_rule_keeps_original_decimal_text(m01, packet):
    m01.questions[0].max_score = "02.00"
    m01.points[0].standard = "+005.00"
    m01.points[0].max_score = "002.0"
    item = validate(m01, packet).points["Q1"]
    assert item.standard == 5
    assert item.standard_raw == "+005.00"
    assert item.max_score_raw == "002.0"
    assert item.question_max_raw == "02.00"


@pytest.mark.parametrize("field", ["work_id", "manifest_id"])
def test_wrong_identity_names_the_mismatched_field(m01, packet, field):
    setattr(packet, field, "other")
    with pytest.raises(ImportFault, match=f"^{field} 与清单不符"):
        validate(m01, packet)


def test_duplicate_field_identifies_which_submission_and_answer():
    value = '{"submissions":[{},{"answers":[{"raw_value":"private","raw_value":"5"}]}]}'
    with pytest.raises(ImportFault) as fault:
        parse_packet(value)
    assert "submissions[1].answers[0].raw_value" in str(fault.value)
    assert "private" not in str(fault.value)


def test_only_identical_methods_on_a_point_are_duplicates(m01, packet):
    methods = m01.points[1].methods
    methods.append(methods[0].model_copy(update={"description": "全部数值求和再除以 3"}))
    assert len(validate(m01, packet).points["Q2"].methods) == 3
    methods.append(methods[0])
    with pytest.raises(ImportFault, match=r"points\[Q2\]\.methods\[3\].*重复"):
        validate(m01, packet)
