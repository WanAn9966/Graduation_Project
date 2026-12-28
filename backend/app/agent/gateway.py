"""Offline model replies and the second decision's strict action protocol."""

from collections import deque

from pydantic import ValidationError

from .contracts import PlanView, PointContext, Propose, ReviewView, ToolDenied, Withdraw
from .live import LiveGateway
from .tools import check_action


review_actions = ("propose", "withdraw")
_CONTROL_FIELDS = {"expected", "settings", "subject", "overrides", "replay",
                   "after_compare", "run_requests_used", "allow_model"}


class ReplayGateway:
    mode = "replay"

    def __init__(self, replies: list[dict]):
        if not isinstance(replies, list) or any(
            not isinstance(reply, dict) or _CONTROL_FIELDS.intersection(reply) for reply in replies
        ):
            raise ToolDenied("invalid_replay")
        self._replies = deque(reply.copy() for reply in replies)
        self.calls = 0

    @property
    def available(self) -> bool:
        return bool(self._replies)

    def plan(self, view: PlanView, *, timeout: float) -> dict:
        return self._next(view, PlanView)

    def review(self, view: ReviewView, *, timeout: float) -> dict:
        return self._next(view, ReviewView)

    def _next(self, view, schema) -> dict:
        if not self.available:
            raise ToolDenied("replay_unavailable")
        if type(view) is not schema:
            raise ToolDenied("invalid_view")
        try:
            schema.model_validate(view)
        except ValidationError:
            raise ToolDenied("invalid_view") from None
        reply = self._replies.popleft()
        self.calls += 1
        if reply == {"transport_error": "timeout"}:
            raise TimeoutError
        return reply


def create_gateway(mode: str, *, replies=None, mock=None) -> ReplayGateway | LiveGateway | None:
    """Server-side selection. A deployment approval and provider are still pending D05."""
    if mode == "off" and replies is None and mock is None:
        return None
    if mode == "replay" and mock is None:
        return ReplayGateway(replies)
    if mode == "mock" and replies is None and type(mock) is LiveGateway:
        return mock
    raise ToolDenied("not_authorized")


def parse_review(ctx: PointContext, payload: dict) -> Propose | Withdraw:
    action = check_action(ctx, payload, review_actions)
    if ctx.observation is None or ctx.observation.status != "matched":
        raise ToolDenied("action_denied")
    try:
        if action == "withdraw":
            return Withdraw.model_validate(payload)
        return Propose.model_validate(payload)
    except ValidationError:
        raise ToolDenied("invalid_action") from None
