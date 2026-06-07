"""Agent adapters: wrap an agent framework behind ``run(task, servers) -> Trajectory``."""

from __future__ import annotations

from .base import AdapterResult, AgentAdapter, RunContext, get_adapter, register_adapter
from .mcp_agent_adapter import MCPAgentAdapter  # registers "mcp_agent" (heavy imports lazy)
from .mock import MockAgentAdapter

__all__ = [
    "AdapterResult",
    "AgentAdapter",
    "MCPAgentAdapter",
    "MockAgentAdapter",
    "RunContext",
    "get_adapter",
    "register_adapter",
]
