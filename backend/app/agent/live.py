"""Exercise the authorized gateway protocol locally while D05 is pending."""
import re
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from math import isfinite
from pathlib import Path
from uuid import uuid4

from pydantic import RootModel, ValidationError

from ..domain.imports import ImportFault, decode_record
from .contracts import PlanView, ReviewView, ToolDenied, load_policy
from .verify import is_mean_phrase


@dataclass(frozen=True, slots=True)
class Response:
    ref: str
    model: str
    body: str | None


class MockTransport(ABC):
    """Local synthetic responses only. One call per request, no retries."""

    @abstractmethod
    def __call__(self, request: dict, *, timeout: float) -> Response:
        raise NotImplementedError


class _Action(RootModel[dict]):
    pass


class LiveGateway:
    """Run-scoped simulation. The controller reports the shared parser's verdict."""

    __slots__ = ("_transport", "_authorized", "_clock", "_model", "_prompts", "_failures", "_pending", "_policy",
                 "calls", "last_request_ref", "last_response_ref")
    mode = "mock"
    prompt_version = "plan-v1+review-v1"

    def __init__(self, *, transport: MockTransport, authorized, model: str, clock=time.monotonic):
        if (not isinstance(transport, MockTransport) or not callable(authorized)
                or not isinstance(model, str) or not re.fullmatch(r"mock-[a-zA-Z0-9_.-]+", model)):
            raise ToolDenied("not_authorized")
        self._transport = transport
        self._policy = load_policy()
        self._authorized = authorized
        self._clock = clock
        self._model = model
        self.calls = 0
        self._failures = 0
        self._pending = None
        self.last_request_ref = self.last_response_ref = None
        prompts = Path(__file__).with_name("prompts")
        self._prompts = {version: (prompts / f"{version}.txt").read_text(encoding="utf-8")
                         for version in self.prompt_version.split("+")}

    def prompt_id(self, stage: str) -> str:
        return {"plan": "plan-v1", "review": "review-v1"}[stage]

    def prompt_digest(self, stage: str) -> str:
        prompt = self._prompts[self.prompt_id(stage)]
        return sha256(prompt.encode("utf-8")).hexdigest()

    @property
    def model(self) -> str:
        return self._model

    @property
    def available(self) -> bool:
        return self._failures < 3

    def record_result(self, success: bool):
        self._failures = 0 if success else self._failures + 1

    def finish_point(self) -> None:
        self._pending = None

    def plan(self, view: PlanView, *, timeout: float, time_left: Callable[[], float] | None = None) -> dict:
        self.finish_point()
        reply = self._request(view, PlanView, "plan-v1", timeout, time_left)
        if reply.get("action") == "compare_method":
            self._pending = view, reply.copy()
        return reply

    def review(self, view: ReviewView, *, timeout: float, time_left: Callable[[], float] | None = None) -> dict:
        try:
            return self._request(view, ReviewView, "review-v1", timeout, time_left)
        finally:
            self.finish_point()

    def _check_review(self, view):
        if self._pending is None:
            raise ToolDenied("action_denied")
        original, reply = self._pending
        quote = view.request.quote
        start = original.process.find(quote)
        refs = {method.ref: method.steps for method in self._policy.methods}
        observation = view.observation
        if (view.model_dump(exclude={"request", "observation", "allowed_actions"})
                != original.model_dump(exclude={"allowed_actions"})
                or view.request.model_dump() != reply
                or view.request.hypothesis != self._policy.hypothesis
                or view.request.refute_if != self._policy.refute_if
                or original.target != "K2" or not is_mean_phrase(quote)
                or observation.matched_refs != ("K1",)
                or refs.get(observation.matched_refs[0]) != observation.matched_steps
                or start < 0 or original.process.find(quote, start + 1) >= 0
                or view.observation.evidence_ref != f"process:{start}-{start + len(quote)}"
                or view.observation.status != "matched"
                or view.observation.target_ref != original.target):
            raise ToolDenied("invalid_view")

    def _request(self, view, schema, version, timeout, time_left):
        from .controller import restricted_texts

        started = self._clock()
        self.last_request_ref = self.last_response_ref = None
        if not self.available:
            raise ToolDenied("circuit_open")
        if type(view) is not schema:
            raise ToolDenied("invalid_view")
        try:
            material = schema.model_validate(view)
        except ValidationError:
            raise ToolDenied("invalid_view") from None
        texts = [material.prompt, material.value, material.process, material.target, *material.hypotheses]
        if isinstance(material, ReviewView):
            observation = material.observation
            texts.extend((material.request.quote, material.request.hypothesis, material.request.refute_if,
                          observation.target_ref, observation.evidence_ref, *observation.matched_refs,
                          *observation.matched_steps))
        # Check the full authorized excerpt. Removing a prefix can invert a student's denial.
        if restricted_texts(texts, set()):
            raise ToolDenied("not_authorized")
        if material.hypotheses != (self._policy.hypothesis,):
            raise ToolDenied("invalid_view")
        try:
            approved = self._authorized(material)
        except Exception:
            # A policy service failure cannot authorize a transfer or disclose its exception.
            raise ToolDenied("not_authorized") from None
        if approved is not True:
            raise ToolDenied("not_authorized")
        if schema is ReviewView:
            self._check_review(material)
        request = dict(request_ref=uuid4().hex, model=self.model, prompt_version=version,
                       prompt=self._prompts[version], input=material.model_dump(mode="json"))
        remaining = timeout - (self._clock() - started)
        if time_left is not None:
            remaining = min(remaining, time_left())
        if not isfinite(remaining) or remaining <= 0:
            raise ToolDenied("budget_exhausted")
        self.last_request_ref = request["request_ref"]
        self.calls += 1
        try:
            response = self._transport(request, timeout=remaining)
            if self._clock() - started >= timeout:
                raise TimeoutError
        except TimeoutError:
            self.record_result(False)
            raise TimeoutError from None
        except Exception:
            # At the transport boundary even provider-specific failures must stay local.
            self.record_result(False)
            raise ToolDenied("transport_error") from None
        try:
            if (type(response) is not Response or response.model != self.model
                    or not isinstance(response.ref, str)
                    or not re.fullmatch(r"rsp-[0-9]+", response.ref)):
                raise ToolDenied("transport_error")
            self.last_response_ref = response.ref
            if response.body is None:
                raise ToolDenied("model_refused")
            if type(response.body) is not str:
                raise ToolDenied("invalid_action")
            return decode_record(response.body, _Action).root
        except ImportFault:
            self.record_result(False)
            raise ToolDenied("invalid_action") from None
        except ToolDenied:
            self.record_result(False)
            raise
