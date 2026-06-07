"""CLI entry point for the chaos proxy.

Launched by an MCP client as if it were the server. Reads a JSON config describing the real
upstream server, the seed, the trace output path, and the mutator pipeline::

    python -m mcp_robustbench.proxy --config /path/to/proxy_config.json

Config schema::

    {
      "upstream": {"name": "fs", "command": ["python", "-m", "..."], "env": {}, "cwd": null},
      "seed": 1234,
      "trace_path": "/path/to/run.jsonl",
      "mutators": [{"type": "rate_limit_429", "schedule": {...}, "params": {...}}]
    }
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from ..mutators import MutatorSpec, build_pipeline
from ..trace.otel import build_tracer
from ..trace.trajectory import TrajectoryRecorder
from ..types import ServerConfig, Transport
from .base import ChaosEngine
from .stdio import StdioChaosProxy


def _load_config(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def _build_upstream(cfg: dict[str, Any]) -> ServerConfig:
    up = cfg["upstream"]
    return ServerConfig(
        name=up.get("name", "upstream"),
        transport=Transport(up.get("transport", "stdio")),
        command=list(up.get("command", [])),
        env={str(k): str(v) for k, v in up.get("env", {}).items()},
        cwd=up.get("cwd"),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mcp-robustbench-proxy")
    parser.add_argument("--config", required=True, type=Path, help="path to proxy config JSON")
    args = parser.parse_args(argv)

    cfg = _load_config(args.config)
    upstream = _build_upstream(cfg)
    if upstream.transport is not Transport.STDIO:
        print("only the stdio transport is implemented (HTTP proxy is Phase 2)", file=sys.stderr)
        return 2

    seed = int(cfg.get("seed", 0))
    specs = [
        MutatorSpec(type=m["type"], schedule=m.get("schedule"), params=m.get("params", {}))
        for m in cfg.get("mutators", [])
    ]
    pipeline = build_pipeline(seed, specs)

    provider, tracer = build_tracer("chaos-proxy", cfg["trace_path"])
    recorder = TrajectoryRecorder(tracer)
    engine = ChaosEngine(pipeline)
    proxy = StdioChaosProxy(upstream, engine, recorder)

    try:
        return asyncio.run(proxy.run())
    finally:
        provider.shutdown()  # flush all spans to the JSONL trace file


if __name__ == "__main__":
    raise SystemExit(main())
