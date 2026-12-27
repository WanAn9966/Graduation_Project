from dataclasses import FrozenInstanceError, replace
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.agent.contracts import ToolDenied, bind_point, load_policy, locate
from app.domain.imports import validate
from app.domain.scoring import score_point


def test_single_point_is_frozen_and_has_no_roster(batch):
    mark = score_point(batch, ("B01", "Q2"))
    ctx = bind_point(batch, mark, snap_id=101, run_id=201, policy=load_policy(), allow_method=True)
    assert ctx.scope.model_dump() == dict(work_id="W01", snap_id="101", run_id="201",
                                          sub_id="B01", point_id="Q2")
    assert not hasattr(ctx, "students") and not hasattr(ctx, "batch")
    with pytest.raises(FrozenInstanceError):
        ctx.score = Decimal(2)
    with pytest.raises(ValidationError):
        ctx.scope.sub_id = "B02"
    with pytest.raises(ToolDenied, match="scope_violation"):
        bind_point(batch, replace(mark, sub_id="absent"), snap_id=101, run_id=201,
                   policy=load_policy(), allow_method=True)


def test_evidence_positions_are_codepoints_in_the_original_process(m01, packet):
    packet.submissions[0].answers[1].process = "📌先看𝟙　再核对 aaa"
    batch = validate(m01, packet)
    ctx = bind_point(batch, score_point(batch, ("B01", "Q2")), snap_id=91, run_id=4,
                     policy=load_policy(), allow_method=True)
    evidence = locate(ctx, "𝟙　再")
    assert evidence.scope == ctx.scope and evidence.ref == "process:3-6"
    assert ctx.answer.process[evidence.start:evidence.end] == evidence.quote
    for quote, code in [("aa", "quote_ambiguous"), ("𝟙 再", "quote_not_found"), (" ", "quote_not_found")]:
        with pytest.raises(ToolDenied, match=code):
            locate(ctx, quote)


def test_single_comparison_per_binding(batch):
    def context(allow):
        return bind_point(batch, score_point(batch, ("B01", "Q2")), snap_id=3, run_id=4,
                          policy=load_policy(), allow_method=allow)
    blocked = context(False)
    with pytest.raises(ToolDenied, match="not_authorized"):
        blocked.consume_method()
    assert blocked.method_checks == 0
    allowed = context(True)
    allowed.consume_method()
    with pytest.raises(ToolDenied, match="budget_denied"):
        allowed.consume_method()
    assert allowed.method_checks == 1 and context(True).method_checks == 0


@pytest.mark.parametrize("changes", [
    {"run_id": True}, {"snap_id": 0}, {"run_id": "201"}, {"allow_method": "false"},
])
def test_worker_binding_requires_server_ids_and_explicit_permissions(batch, changes):
    fields = dict(snap_id=101, run_id=201, policy=load_policy(), allow_method=True)
    with pytest.raises(ToolDenied, match="scope_violation"):
        bind_point(batch, score_point(batch, ("B01", "Q2")), **(fields | changes))
