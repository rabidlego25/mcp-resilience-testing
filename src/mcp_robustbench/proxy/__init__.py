"""The transparent chaos proxy: speaks MCP on both sides and mutates JSON-RPC traffic."""

from __future__ import annotations

from .base import ChaosEngine, PipelineOutcome
from .stdio import StdioChaosProxy

__all__ = ["ChaosEngine", "PipelineOutcome", "StdioChaosProxy"]
