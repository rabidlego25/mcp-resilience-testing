"""Core runtime types shared across the proxy, adapters, trace, and scoring layers.

Scenario *configuration* models (validated YAML) live in ``scenarios.schema``. The types
here are the lightweight runtime records that flow through a run and get serialized into a
trajectory. They are plain dataclasses (not pydantic) because they are on the hot path and
round-trip to/from JSONL.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Transport(StrEnum):
    STDIO = "stdio"
    STREAMABLE_HTTP = "streamable_http"


class Direction(StrEnum):
    """Direction of a JSON-RPC message as seen by the proxy."""

    REQUEST = "request"  # client -> server
    RESPONSE = "response"  # server -> client


class ActionKind(StrEnum):
    """What a mutator decided to do with a message."""

    PASS = "pass"  # forward unchanged
    REPLACE = "replace"  # forward a mutated message
    DELAY = "delay"  # sleep, then forward (possibly-mutated) message
    DROP = "drop"  # do not forward at all
    SHORT_CIRCUIT = "short_circuit"  # do not forward; send this message back the other way


@dataclass(slots=True)
class ServerConfig:
    """How to reach one upstream MCP server (the real target behind the proxy)."""

    name: str
    transport: Transport = Transport.STDIO
    # stdio:
    command: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    cwd: str | None = None
    # streamable_http:
    url: str | None = None
    headers: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class ChaosEvent:
    """A fault the proxy deliberately injected. The unit that scoring reasons about."""

    ts: float
    kind: str  # e.g. "rate_limit_429", "tool_iserror"
    mutator: str
    jsonrpc_id: Any = None  # id of the affected request/response, if any
    tool: str | None = None  # tool name, if this fault hit a tools/call
    recoverable: bool = True  # could a well-behaved agent recover from this?
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class MessageRecord:
    """One JSON-RPC message observed at the proxy."""

    ts: float
    direction: Direction
    method: str | None  # JSON-RPC method, if a request/notification
    jsonrpc_id: Any
    mutated: bool
    mutator: str | None
    payload: dict[str, Any]  # the (post-mutation) message as forwarded


@dataclass(slots=True)
class ToolCallRecord:
    """A request/response pair for a tools/call, derived from the message stream."""

    jsonrpc_id: Any
    name: str
    arguments: dict[str, Any]
    ts_request: float
    ts_response: float | None = None
    is_error: bool = False  # JSON-RPC error or CallToolResult.isError
    error_code: int | None = None
    chaos_injected: bool = False  # a fault was injected on this call's response


@dataclass(slots=True)
class LLMUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


@dataclass(slots=True)
class Trajectory:
    """The single source of truth for scoring a single run (baseline OR chaos phase)."""

    scenario_id: str
    phase: str  # "baseline" | "chaos"
    seed: int
    started_at: float = 0.0
    ended_at: float = 0.0
    messages: list[MessageRecord] = field(default_factory=list)
    chaos_events: list[ChaosEvent] = field(default_factory=list)
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    llm: LLMUsage = field(default_factory=LLMUsage)
    final_output: str | None = None
    error: str | None = None  # adapter-level failure, if the run crashed

    @property
    def wall_clock_s(self) -> float:
        return max(0.0, self.ended_at - self.started_at)
