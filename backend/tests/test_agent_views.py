import pytest
from pydantic import ValidationError

from app.agent.contracts import PlanView, Propose, Verdict, Withdraw


def test_plan_view_does_not_accept_identity_scores_or_method_table():
    fields = dict(prompt="题干", value="5", process="作答过程", target="K2",
                  hypotheses=("uses_mean",), allowed_actions=("compare_method", "defer"))
    assert PlanView(**fields).model_dump() == fields
    for key in ("student_code", "work_id", "methods", "standard", "score", "sub_id"):
        with pytest.raises(ValidationError):
            PlanView.model_validate({**fields, key: "private"})


def test_second_round_cannot_control_scoring_or_authorization():
    fields = dict(action="propose", quote="原文", category="mean_for_median",
                  method_ref="K1", advice_id="sort_then_middle")
    assert Propose(**fields).quote == "原文"
    with pytest.raises(ValidationError):
        Propose(**fields, score=2)
    with pytest.raises(ValidationError):
        Withdraw(action="withdraw", reason="not_adopted", authorized=True)
    with pytest.raises(ValidationError):
        Verdict(allowed=True, reason_code="accepted", candidate=None)
