"""Record proxy events as spans, and reconstruct a Trajectory from the JSONL span file."""

from __future__ import annotations

import json
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from opentelemetry.trace import Tracer

from ..jsonrpc import JsonRpc
from ..types import (
    ChaosEvent,
    Direction,
    LLMUsage,
    MessageRecord,
    ToolCallRecord,
    Trajectory,
)
from .otel import PAYLOAD_ATTR, TYPE_ATTR


class TrajectoryRecorder:
    """Thin wrapper the proxy uses to emit message + chaos spans."""

    def __init__(self, tracer: Tracer) -> None:
        self._tracer = tracer

    def record_message(
        self,
        *,
        direction: Direction,
        message: JsonRpc,
        mutated: bool,
        mutator: str | None,
        method: str | None,
        tool: str | None,
    ) -> None:
        payload = {
            "ts": time.time(),
            "direction": direction.value,
            "method": method,
            "tool": tool,
            "jsonrpc_id": message.get("id"),
            "mutated": mutated,
            "mutator": mutator,
            "payload": message,
        }
        span = self._tracer.start_span("jsonrpc.message")
        span.set_attribute(TYPE_ATTR, "message")
        span.set_attribute(PAYLOAD_ATTR, json.dumps(payload, ensure_ascii=False))
        span.set_attribute("rb.direction", direction.value)
        if method:
            span.set_attribute("rb.method", method)
        span.end()

    def record_chaos(self, event: ChaosEvent) -> None:
        if not event.ts:
            event.ts = time.time()
        payload = asdict(event)
        span = self._tracer.start_span("chaos.inject")
        span.set_attribute(TYPE_ATTR, "chaos_event")
        span.set_attribute(PAYLOAD_ATTR, json.dumps(payload, ensure_ascii=False))
        span.set_attribute("rb.kind", event.kind)
        span.end()


def load_trajectory_records(
    jsonl_path: str | Path,
) -> tuple[list[MessageRecord], list[ChaosEvent], list[ToolCallRecord]]:
    """Parse the JSONL span file back into messages, chaos events, and tool calls."""
    messages: list[MessageRecord] = []
    chaos_events: list[ChaosEvent] = []
    path = Path(jsonl_path)
    if not path.exists():
        return messages, chaos_events, []

    for raw in path.read_text(encoding="utf-8").splitlines():
        raw = raw.strip()
        if not raw:
            continue
        span = json.loads(raw)
        attrs = span.get("attributes", {})
        kind = attrs.get(TYPE_ATTR)
        payload = json.loads(attrs[PAYLOAD_ATTR])
        if kind == "message":
            messages.append(
                MessageRecord(
                    ts=payload["ts"],
                    direction=Direction(payload["direction"]),
                    method=payload.get("method"),
                    jsonrpc_id=payload.get("jsonrpc_id"),
                    mutated=payload.get("mutated", False),
                    mutator=payload.get("mutator"),
                    payload=payload["payload"],
                )
            )
        elif kind == "chaos_event":
            chaos_events.append(ChaosEvent(**payload))

    tool_calls = _derive_tool_calls(messages, chaos_events)
    return messages, chaos_events, tool_calls


def _derive_tool_calls(
    messages: list[MessageRecord], chaos_events: list[ChaosEvent]
) -> list[ToolCallRecord]:
    chaos_ids = {e.jsonrpc_id for e in chaos_events if e.jsonrpc_id is not None}
    pending: dict[Any, ToolCallRecord] = {}
    calls: list[ToolCallRecord] = []
    for m in messages:
        if m.direction is Direction.REQUEST and m.method == "tools/call":
            params = m.payload.get("params", {}) if isinstance(m.payload, dict) else {}
            rec = ToolCallRecord(
                jsonrpc_id=m.jsonrpc_id,
                name=params.get("name", "") if isinstance(params, dict) else "",
                arguments=params.get("arguments", {}) if isinstance(params, dict) else {},
                ts_request=m.ts,
                chaos_injected=m.jsonrpc_id in chaos_ids,
            )
            pending[m.jsonrpc_id] = rec
            calls.append(rec)
        elif m.direction is Direction.RESPONSE and m.jsonrpc_id in pending:
            rec = pending.pop(m.jsonrpc_id)
            rec.ts_response = m.ts
            if m.jsonrpc_id in chaos_ids:
                rec.chaos_injected = True
            payload = m.payload if isinstance(m.payload, dict) else {}
            if "error" in payload:
                rec.is_error = True
                err = payload.get("error")
                if isinstance(err, dict):
                    rec.error_code = err.get("code")
            else:
                result = payload.get("result")
                if isinstance(result, dict) and result.get("isError"):
                    rec.is_error = True
    return calls


def merge_adapter_result(
    *,
    scenario_id: str,
    phase: str,
    seed: int,
    jsonl_path: str | Path,
    started_at: float,
    ended_at: float,
    final_output: str | None,
    llm: LLMUsage,
    error: str | None = None,
) -> Trajectory:
    """Build the full Trajectory: proxy spans (truth for tool calls) + adapter-side usage."""
    messages, chaos_events, tool_calls = load_trajectory_records(jsonl_path)
    return Trajectory(
        scenario_id=scenario_id,
        phase=phase,
        seed=seed,
        started_at=started_at,
        ended_at=ended_at,
        messages=messages,
        chaos_events=chaos_events,
        tool_calls=tool_calls,
        llm=llm,
        final_output=final_output,
        error=error,
    )
