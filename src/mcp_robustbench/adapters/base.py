"""The agent-adapter interface.

An adapter wraps some agent framework so the harness can drive it uniformly. Crucially, the
``server_configs`` an adapter receives already point at the **chaos proxy** (the runner
wraps each real server), so adapters are completely chaos-agnostic — they just speak MCP.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from ..types import LLMUsage, ServerConfig


@dataclass(slots=True)
class RunContext:
    """Per-run knobs handed to an adapter."""

    model: str | None = None
    max_retries: int = 3
    base_backoff_s: float = 0.2
    adapter_config: dict[str, Any] = field(default_factory=dict)
    allow_adversarial: bool = False


@dataclass(slots=True)
class AdapterResult:
    """What an adapter returns; merged with proxy spans to form a Trajectory."""

    final_output: str | None
    llm: LLMUsage = field(default_factory=LLMUsage)
    started_at: float = 0.0
    ended_at: float = 0.0
    error: str | None = None


@runtime_checkable
class AgentAdapter(Protocol):
    name: str

    async def run(
        self, task: str, server_configs: list[ServerConfig], ctx: RunContext
    ) -> AdapterResult: ...


_ADAPTERS: dict[str, type] = {}


def register_adapter(cls: type) -> type:
    name = getattr(cls, "name", None)
    if not name:
        raise ValueError(f"adapter {cls!r} must set a class-level `name`")
    if name in _ADAPTERS:
        raise ValueError(f"duplicate adapter name {name!r}")
    _ADAPTERS[name] = cls
    return cls


def get_adapter(name: str) -> type:
    if name not in _ADAPTERS:
        raise KeyError(f"unknown adapter {name!r}; registered: {sorted(_ADAPTERS)}")
    return _ADAPTERS[name]
