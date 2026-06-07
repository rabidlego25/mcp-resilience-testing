"""Tracing + trajectory assembly.

The proxy emits one OpenTelemetry span per JSON-RPC message and per injected fault; a JSONL
span exporter writes them to a file that survives the proxy subprocess. The runner then
reconstructs a :class:`~mcp_robustbench.types.Trajectory` from that file — making OTel spans
the single, replayable source of truth for scoring.
"""

from __future__ import annotations

from .otel import JsonlSpanExporter, build_tracer
from .trajectory import (
    TrajectoryRecorder,
    load_trajectory_records,
    merge_adapter_result,
)

__all__ = [
    "JsonlSpanExporter",
    "TrajectoryRecorder",
    "build_tracer",
    "load_trajectory_records",
    "merge_adapter_result",
]
