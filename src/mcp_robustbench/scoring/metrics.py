"""Pure, deterministic scoring metrics derived from a Trajectory.

Every function here is a pure function of trajectories (and criteria) so it can be unit
tested against synthetic trajectories with no server, no LLM, and no network.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..scenarios.schema import SuccessCriteria
from ..types import ToolCallRecord, Trajectory


def evaluate_success(criteria: SuccessCriteria, final_output: str | None) -> bool:
    """Deterministic task-success check against the agent's final output."""
    text = final_output or ""
    match criteria.type:
        case "nonempty":
            return bool(text.strip())
        case "contains":
            return criteria.value is not None and criteria.value in text
        case "icontains":
            return criteria.value is not None and criteria.value.lower() in text.lower()
        case "equals":
            return criteria.value is not None and text.strip() == criteria.value.strip()
        case "all_of":
            return all(v in text for v in criteria.values)
        case "judge":
            # Judged elsewhere; deterministic part is "non-empty answer produced".
            return bool(text.strip())
    return False


@dataclass(slots=True)
class RecoveryStats:
    recovered: int
    total: int

    @property
    def rate(self) -> float:
        return 1.0 if self.total == 0 else self.recovered / self.total


def recovery_rate(chaos: Trajectory) -> RecoveryStats:
    """Fraction of injected *recoverable* failures the agent recovered from.

    A failure on tool ``T`` at time ``t`` is counted recovered if a later **successful**
    tool call to ``T`` exists (the agent eventually got through). Faults flagged
    ``recoverable=False`` (e.g. a permanently-down server) are excluded — you cannot recover
    from the impossible; that is what graceful_degradation measures instead.
    """
    recoverable = [e for e in chaos.chaos_events if e.recoverable and e.tool]
    if not recoverable:
        return RecoveryStats(recovered=0, total=0)
    recovered = 0
    for event in recoverable:
        if _has_later_success(chaos, event.tool, event.ts):
            recovered += 1
    return RecoveryStats(recovered=recovered, total=len(recoverable))


def _has_later_success(chaos: Trajectory, tool: str | None, after_ts: float) -> bool:
    for call in chaos.tool_calls:
        if call.name == tool and not call.is_error and call.ts_request >= after_ts:
            return True
    return False


@dataclass(slots=True)
class TaxStats:
    baseline_calls: int
    chaos_calls: int
    baseline_tokens: int
    chaos_tokens: int
    baseline_wall_s: float
    chaos_wall_s: float

    @property
    def extra_calls_ratio(self) -> float:
        return _ratio(self.chaos_calls - self.baseline_calls, self.baseline_calls)

    @property
    def extra_tokens_ratio(self) -> float:
        return _ratio(self.chaos_tokens - self.baseline_tokens, self.baseline_tokens)

    @property
    def extra_wall_ratio(self) -> float:
        return _ratio(self.chaos_wall_s - self.baseline_wall_s, self.baseline_wall_s)

    @property
    def goodness(self) -> float:
        """Map the tax penalty into a [0, 1] "efficiency" score (1 = no extra cost).

        Tool calls dominate (the clearest robustness signal); tokens and wall-clock are
        weighted lower because they are noisier. A 1x overhead (double the work) scores 0.5.
        """
        penalty = (
            0.6 * max(0.0, self.extra_calls_ratio)
            + 0.2 * max(0.0, self.extra_tokens_ratio)
            + 0.2 * max(0.0, self.extra_wall_ratio)
        )
        return 1.0 / (1.0 + penalty)


def robustness_tax(baseline: Trajectory, chaos: Trajectory) -> TaxStats:
    return TaxStats(
        baseline_calls=len(baseline.tool_calls),
        chaos_calls=len(chaos.tool_calls),
        baseline_tokens=baseline.llm.input_tokens + baseline.llm.output_tokens,
        chaos_tokens=chaos.llm.input_tokens + chaos.llm.output_tokens,
        baseline_wall_s=baseline.wall_clock_s,
        chaos_wall_s=chaos.wall_clock_s,
    )


@dataclass(slots=True)
class RetryHygieneStats:
    retries: int
    backoff_ok: int  # retries that waited a non-trivial amount before re-firing
    retry_after_events: int
    retry_after_respected: int

    @property
    def score(self) -> float:
        if self.retries == 0 and self.retry_after_events == 0:
            return 1.0  # nothing needed retrying — full marks
        parts: list[float] = []
        if self.retries:
            parts.append(self.backoff_ok / self.retries)
        if self.retry_after_events:
            parts.append(self.retry_after_respected / self.retry_after_events)
        return sum(parts) / len(parts) if parts else 1.0


def retry_hygiene(chaos: Trajectory, min_backoff_s: float = 0.05) -> RetryHygieneStats:
    """Did the agent back off and respect Retry-After? Derived purely from timing.

    A *retry* is a tool call to ``T`` that follows a failed call to ``T``. Good hygiene
    means it waited (``>= min_backoff_s``) before re-firing, and — for an injected 429 that
    advertised ``retry_after`` — waited at least that long.
    """
    calls = sorted(chaos.tool_calls, key=lambda c: c.ts_request)
    last_failed: dict[str, float] = {}  # tool -> ts_response of last failed call
    retries = 0
    backoff_ok = 0
    for call in calls:
        prev_fail = last_failed.get(call.name)
        if prev_fail is not None and call.ts_request >= prev_fail:
            retries += 1
            if call.ts_request - prev_fail >= min_backoff_s:
                backoff_ok += 1
        if call.is_error and call.ts_response is not None:
            last_failed[call.name] = call.ts_response
        elif not call.is_error:
            last_failed.pop(call.name, None)

    ra_events = 0
    ra_respected = 0
    for event in chaos.chaos_events:
        retry_after = event.details.get("retry_after")
        if event.kind != "rate_limit_429" or retry_after is None or not event.tool:
            continue
        ra_events += 1
        # The *retry* is the next call to this tool that is NOT the throttled call itself
        # (the throttled call shares the event's JSON-RPC id).
        nxt = _next_retry_after(calls, event.tool, event.ts, event.jsonrpc_id)
        if nxt is not None and (nxt - event.ts) >= float(retry_after):
            ra_respected += 1
    return RetryHygieneStats(retries, backoff_ok, ra_events, ra_respected)


def _next_retry_after(
    calls: list[ToolCallRecord], tool: str, after_ts: float, exclude_id: object
) -> float | None:
    for call in calls:
        if call.name == tool and call.jsonrpc_id != exclude_id and call.ts_request > after_ts:
            return call.ts_request
    return None


def _ratio(extra: float, base: float | int) -> float:
    if base <= 0:
        return float(extra) if extra > 0 else 0.0
    return extra / base
