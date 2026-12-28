"""Bounded evidence selection: rule first, then at most one observation and one review."""

import re
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass

from pydantic import ValidationError

from ..domain.imports import Key, Response, ValidBatch
from .contracts import (
    CheckedCompare, Defer, PlanView, PointContext, Policy, ReviewView, ToolDenied, Withdraw, locate,
)
from .diagnosis import Diagnosis
from .gateway import ReplayGateway, parse_review, review_actions
from .live import LiveGateway
from .rules import check_rule_candidate, diagnose_rule
from .tools import compare_method, model_actions, parse_action
from .trace import Trace
from .verify import hypothesis_matches, verify_candidate


@dataclass(frozen=True, slots=True)
class RunPlan:
    order: tuple[Key, ...]
    eligible: tuple[Key, ...] = ()
    request_limit: int = 60
    point_limit: int = 2
    method_limit: int = 1
    request_seconds: int = 12
    point_seconds: int = 25
    run_seconds: int = 180


def plan_run(batch: ValidBatch, policy: Policy) -> RunPlan:
    if batch.rule_version != policy.rule_version:
        raise ToolDenied("policy_unavailable")
    # Snapshot order survives shuffled submission packets and is shared across strategies.
    methods = {m.ref for m in policy.methods}
    identifiers = _identifiers(code for pair in batch.students.items() for code in pair)
    eligible = tuple(key for key, answer in batch.answers.items()
                     if answer.status == "answered" and answer.process is not None
                     and answer.value_num != batch.points[key[1]].standard
                     and any(ref in methods for ref, _ in batch.points[key[1]].methods)
                     and not _restricted(batch.points[key[1]].prompt, answer, identifiers))
    return RunPlan(tuple(batch.answers), eligible)


class Budget:
    """One clock and one request counter shared by the whole serial run."""

    def __init__(self, plan: RunPlan = RunPlan(()), *, used: int = 0,
                 clock: Callable[[], float] = time.monotonic,
                 authorized: Callable[[], bool] = lambda: True):
        self.plan = plan
        self.eligible = frozenset(plan.eligible)
        self.used = used
        self.clock = clock
        self.authorized = authorized
        self.deadline = clock() + plan.run_seconds

    def remaining(self, point_deadline: float) -> float:
        if self.authorized() is not True:
            raise ToolDenied("not_authorized")
        left = min(self.deadline, point_deadline) - self.clock()
        if left <= 0:
            raise ToolDenied("budget_exhausted")
        return left

    def reserve(self, point_deadline, prior, gateway):
        remaining = self.remaining(point_deadline)
        if self.used >= self.plan.request_limit or self.used - prior >= self.plan.point_limit:
            raise ToolDenied("budget_exhausted")
        if not gateway.available:
            raise ToolDenied("circuit_open" if gateway.mode == "mock" else "replay_unavailable")
        self.used += 1
        return min(remaining, self.plan.request_seconds)


# Replay is limited to approved demo inputs. This extra check never removes context
# around a quote: if the whole passage cannot be sent, neither round may see it.
_PRIVATE = re.compile(
    r"姓名|名字是|名字叫|学号|身份证|手机号|电话号码|邮箱|我是|我叫|studentid|[sb]\d{2,}|@|\d{11}"
    r"|(?:^|[，。；,;])(?!(?:检查|核对|过程|解法|答案|复算|验算):)[一-鿿]{2,4}:", re.I,
)
_SEPARATORS = str.maketrans("", "", "-_()（）—–.·")


def _screening_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return "".join(c for c in normalized if unicodedata.category(c) != "Cf")


def _identifiers(codes) -> set[str]:
    # Short answer values and ordinary words are not distinctive identifiers.
    normalized = map(_screening_text, codes)
    return {code for code in normalized if len(code) >= 4 and any(c.isdigit() for c in code)}


def _restricted(prompt: str, answer: Response, identifiers: set[str]) -> bool:
    return restricted_texts((prompt, answer.process, answer.raw_value), identifiers)


def restricted_texts(texts, identifiers: set[str]) -> bool:
    for text in texts:
        if len(text) > 2000:
            return True
        screened = _screening_text(text)
        compact = "".join(screened.split())
        # Keep decimals separate from telephone groups. Never strip punctuation in the actual view.
        if _PRIVATE.search(compact.translate(_SEPARATORS)):
            return True
        if any(token.strip("-_") in identifiers for variant in (screened, compact)
               for token in re.findall(r"[a-z0-9_-]+", variant)):
            return True
    return False


def _request(ctx, gateway, budget, deadline, prior, events, view):
    first = isinstance(view, PlanView)
    stage = "plan" if first else "review"
    timeout = budget.reserve(deadline, prior, gateway)
    started = budget.clock()
    before = gateway.calls
    status = "invalid_action"
    parsed = False
    raw = None
    try:
        call = gateway.plan if first else gateway.review
        raw = call(view, timeout=timeout)
        budget.remaining(deadline)
        if budget.clock() - started >= timeout:
            raise TimeoutError
        decision = parse_action(ctx, raw) if first else parse_review(ctx, raw)
        parsed = True
        status = decision.action
    except TimeoutError:
        status = "timeout"
        events.record("model", stage, "timeout")
        raise ToolDenied("timeout") from None
    except ToolDenied as exc:
        status = exc.code
        if gateway.calls > before:
            events.record("model", stage, exc.code)
        raise
    finally:
        if gateway.calls == before:
            budget.used -= 1
        elif gateway.mode == "mock":
            if raw is not None:
                gateway.record_result(parsed)
            events.requests.append(dict(stage=stage, model=gateway.model,
                                        prompt_version=gateway.prompt_id(stage),
                                        prompt_digest=gateway.prompt_digest(stage),
                                        request_ref=gateway.last_request_ref,
                                        response_ref=gateway.last_response_ref, stop=status))
    if isinstance(decision, (Defer, Withdraw)):
        events.record("model", decision.action, decision.reason)
    else:
        events.record("model", decision.action, "requested" if first else "proposed")
    return decision


def decide(ctx: PointContext, gateway: ReplayGateway | LiveGateway | None, budget: Budget) -> Diagnosis:
    if gateway is not None and not isinstance(gateway, (ReplayGateway, LiveGateway)):
        raise ToolDenied("not_authorized")
    ctx.start_decision()
    events = Trace(ctx, "off" if gateway is None else gateway.mode)
    if isinstance(gateway, LiveGateway):
        events.plan = dict(
            stage_limit=2, model=gateway.model, prompt_version=gateway.prompt_version,
            request_limit=budget.plan.request_limit, point_limit=budget.plan.point_limit,
            method_limit=budget.plan.method_limit, request_seconds=budget.plan.request_seconds,
            point_seconds=budget.plan.point_seconds, run_seconds=budget.plan.run_seconds,
        )
    if ctx.answer.status == "blank":
        return events.finish("blank")
    if ctx.score == ctx.point.max_score:
        return events.finish("full_mark")
    if ctx.answer.process is None:
        return events.finish("no_process")
    try:
        rule = diagnose_rule(ctx)
    except (ToolDenied, ValidationError):
        events.record("program", "diagnose_rule", "denied")
        return events.finish("rule_denied")
    events.record("program", "diagnose_rule", "hit" if rule else "miss")
    if rule is not None:
        verified = check_rule_candidate(ctx, rule)
        events.record("verifier", "check_rule_candidate", "accepted" if verified else "rejected")
        return events.finish("rule_hit", rule) if verified else events.finish("candidate_rejected")
    if gateway is None:
        return events.finish("model_off")
    if not any(ref == method.ref for ref, _ in ctx.point.methods for method in ctx.policy.methods):
        return events.finish("no_methods")
    key = (ctx.scope.sub_id, ctx.scope.point_id)
    if (ctx.allow_method is not True or (budget.plan.order and key not in budget.eligible)
            or _restricted(ctx.point.prompt, ctx.answer, _identifiers((ctx.scope.sub_id,)))):
        return events.finish("not_authorized")
    if budget.plan.method_limit < 1:
        return events.finish("budget_exhausted")

    deadline = budget.clock() + budget.plan.point_seconds
    prior = budget.used
    material = dict(prompt=ctx.point.prompt, value=ctx.answer.raw_value,
                    process=ctx.answer.process, target=ctx.point.concept_id,
                    hypotheses=(ctx.policy.hypothesis,))
    try:
        view = PlanView(**material, allowed_actions=model_actions)
        first = _request(ctx, gateway, budget, deadline, prior, events, view)
        if isinstance(first, Defer):
            return events.finish("model_deferred")
        checked = CheckedCompare(request=first, evidence=locate(ctx, first.quote))
        # A completed 60th request can still use its tool. Only new requests spend slots.
        budget.remaining(deadline)
        observation = compare_method(ctx, first)
        events.record("tool", "compare_method", observation.status,
                      hypothesis=first.hypothesis, refute_if=first.refute_if,
                      **observation.model_dump(mode="json", exclude={"status"}))
        if observation.status != "matched":
            return events.finish(observation.status)
        if not hypothesis_matches(ctx, checked, observation):
            return events.finish("hypothesis_conflict")
        review = ReviewView(**material, allowed_actions=review_actions, request=first,
                            observation=observation)
        second = _request(ctx, gateway, budget, deadline, prior, events, review)
        if isinstance(second, Withdraw):
            return events.finish("model_withdrew")
        verdict = verify_candidate(ctx, checked, observation, second)
        events.record("verifier", "verify_candidate", verdict.reason_code)
        return events.finish(verdict.reason_code, verdict.candidate)
    except ToolDenied as exc:
        return events.finish(exc.code)
    except ValidationError:
        return events.finish("invalid_action")
