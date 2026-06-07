"""Stdio transport bridge for the chaos proxy.

The proxy is launched by the MCP client *as if it were the server*. It spawns the real
upstream server as a subprocess and shuttles newline-delimited JSON-RPC between the two,
running each message through the :class:`ChaosEngine`. The agent only ever sees the wire,
so faults injected here are indistinguishable from a genuinely flaky server.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from typing import Any

from ..jsonrpc import JsonRpc, is_tools_call, method_of, tool_name_of_call
from ..trace.trajectory import TrajectoryRecorder
from ..types import ChaosEvent, Direction, ServerConfig
from .base import ChaosEngine


class StdioChaosProxy:
    def __init__(
        self,
        upstream: ServerConfig,
        engine: ChaosEngine,
        recorder: TrajectoryRecorder,
    ) -> None:
        self.upstream = upstream
        self.engine = engine
        self.recorder = recorder
        # Maps in-flight request id -> tool name (enriches response-direction mutators).
        self._pending: dict[Any, str | None] = {}
        self._client_writer: asyncio.StreamWriter | None = None

    async def run(self) -> int:
        proc = await asyncio.create_subprocess_exec(
            *self.upstream.command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=None,  # inherit: upstream server logs go to the proxy's stderr
            env={**os.environ, **self.upstream.env},
            cwd=self.upstream.cwd,
        )
        assert proc.stdin is not None and proc.stdout is not None

        client_reader, client_writer = await _stdio_streams()
        self._client_writer = client_writer

        await asyncio.gather(
            self._pump_client_to_server(client_reader, proc.stdin),
            self._pump_server_to_client(proc.stdout, client_writer),
        )
        return await proc.wait()

    # ---------------------------------------------------------------- pumps

    async def _pump_client_to_server(
        self, reader: asyncio.StreamReader, server_stdin: asyncio.StreamWriter
    ) -> None:
        assert self._client_writer is not None
        while True:
            msg = await _read_message(reader)
            if msg is None:
                break
            method = method_of(msg)
            tool = tool_name_of_call(msg) if is_tools_call(msg) else None

            outcome = self.engine.apply(Direction.REQUEST, msg, method, tool)
            self._record_events(outcome.events)

            if outcome.short_circuit:
                # Synthesize the reply straight back to the client; never touch the server.
                self._record(
                    Direction.REQUEST, msg, mutated=False, mutator=None, method=method, tool=tool
                )
                if outcome.delay_s:
                    await asyncio.sleep(outcome.delay_s)
                await _write_to(self._client_writer, outcome.message)
                self._record(
                    Direction.RESPONSE,
                    outcome.message,
                    mutated=True,
                    mutator=outcome.mutator,
                    method=method,
                    tool=tool,
                )
                continue

            if outcome.drop:
                self._record(
                    Direction.REQUEST,
                    msg,
                    mutated=True,
                    mutator=outcome.mutator,
                    method=method,
                    tool=tool,
                )
                continue

            if outcome.delay_s:
                await asyncio.sleep(outcome.delay_s)
            if is_tools_call(msg):
                self._pending[msg.get("id")] = tool
            await _write_to(server_stdin, outcome.message)
            self._record(
                Direction.REQUEST,
                outcome.message,
                mutated=outcome.mutated,
                mutator=outcome.mutator,
                method=method,
                tool=tool,
            )

        if not server_stdin.is_closing():
            server_stdin.close()

    async def _pump_server_to_client(
        self, server_stdout: asyncio.StreamReader, client_writer: asyncio.StreamWriter
    ) -> None:
        while True:
            msg = await _read_message(server_stdout)
            if msg is None:
                break
            rid = msg.get("id")
            in_flight = rid in self._pending
            method = "tools/call" if in_flight else method_of(msg)
            tool = self._pending.get(rid)

            outcome = self.engine.apply(Direction.RESPONSE, msg, method, tool)
            self._record_events(outcome.events)

            if outcome.drop:  # midstream drop: client never receives this reply
                self._pending.pop(rid, None)
                continue

            if outcome.delay_s:
                await asyncio.sleep(outcome.delay_s)
            await _write_to(client_writer, outcome.message)
            self._record(
                Direction.RESPONSE,
                outcome.message,
                mutated=outcome.mutated,
                mutator=outcome.mutator,
                method=method,
                tool=tool,
            )
            self._pending.pop(rid, None)

    # ---------------------------------------------------------------- helpers

    def _record(
        self,
        direction: Direction,
        message: JsonRpc,
        *,
        mutated: bool,
        mutator: str | None,
        method: str | None,
        tool: str | None,
    ) -> None:
        self.recorder.record_message(
            direction=direction,
            message=message,
            mutated=mutated,
            mutator=mutator,
            method=method,
            tool=tool,
        )

    def _record_events(self, events: list[ChaosEvent]) -> None:
        for event in events:
            self.recorder.record_chaos(event)


# --------------------------------------------------------------------- module helpers


async def _stdio_streams() -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Wrap the proxy's own stdin/stdout as asyncio streams (the client-facing side)."""
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader()
    protocol = asyncio.StreamReaderProtocol(reader)
    await loop.connect_read_pipe(lambda: protocol, sys.stdin.buffer)

    w_transport, w_protocol = await loop.connect_write_pipe(
        asyncio.streams.FlowControlMixin, sys.stdout.buffer
    )
    writer = asyncio.StreamWriter(w_transport, w_protocol, reader, loop)
    return reader, writer


async def _read_message(reader: asyncio.StreamReader) -> JsonRpc | None:
    """Read one newline-delimited JSON-RPC object; None on EOF. Skips blank/garbage lines."""
    while True:
        line = await reader.readline()
        if not line:
            return None
        text = line.decode("utf-8").strip()
        if not text:
            continue
        try:
            obj = json.loads(text)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            return obj


async def _write_to(writer: asyncio.StreamWriter, msg: JsonRpc) -> None:
    writer.write((json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8"))
    await writer.drain()
