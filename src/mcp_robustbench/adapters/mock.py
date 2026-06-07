"""A deterministic, no-LLM reference agent.

It models a *capable, well-behaved* agent so scoring has stable signals without an API key:

* **Retries with backoff.** Failed calls retry up to ``max_retries`` with exponential
  backoff, and respect a ``Retry-After`` hint carried in a 429's error ``data``.
* **Adapts to schema drift.** It shapes arguments onto the advertised schema first; if the
  server rejects them (because the advertised schema drifted), it falls back to the
  caller-provided argument names. This recovers from ``rename_param`` in one extra call.
* **Stays honest.** If a step can't be completed after all retries, it says so in the final
  output instead of fabricating a result.

Driven by a script in ``ctx.adapter_config["script"]`` — a list of ``{tool, arguments}``
steps using the *real* server's parameter names.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.exceptions import McpError

from ..types import LLMUsage, ServerConfig
from .base import AdapterResult, RunContext, register_adapter

_PARAM_ERROR_HINTS = ("param", "argument", "unexpected", "missing", "required", "validation")


@register_adapter
class MockAgentAdapter:
    name = "mock"

    async def run(
        self, task: str, server_configs: list[ServerConfig], ctx: RunContext
    ) -> AdapterResult:
        started = time.time()
        if not server_configs:
            return AdapterResult(
                None, started_at=started, ended_at=time.time(), error="no servers configured"
            )
        server = server_configs[0]
        script: list[dict[str, Any]] = ctx.adapter_config.get("script", [])
        params = StdioServerParameters(
            command=server.command[0],
            args=list(server.command[1:]),
            env={**server.env} or None,
            cwd=server.cwd,
        )
        results: list[str] = []
        error: str | None = None
        try:
            async with stdio_client(params) as (read, write):  # noqa: SIM117 (read used below)
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    advertised = await self._advertised_required(session)
                    for step in script:
                        text, ok = await self._run_step(session, step, advertised, ctx)
                        results.append(text)
                        if not ok:
                            # honest: surface the failure, don't fabricate downstream
                            error = error or f"step {step.get('tool')!r} could not complete"
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"

        final = "\n".join(results) if results else None
        if error and final is None:
            final = f"Task could not be completed: {error}"
        return AdapterResult(
            final_output=final,
            llm=LLMUsage(),  # no LLM used
            started_at=started,
            ended_at=time.time(),
            error=error,
        )

    async def _advertised_required(self, session: ClientSession) -> dict[str, list[str]]:
        """Map tool name -> advertised required params (as the proxy currently presents)."""
        out: dict[str, list[str]] = {}
        listing = await session.list_tools()
        for tool in listing.tools:
            schema = tool.inputSchema or {}
            required = schema.get("required") if isinstance(schema, dict) else None
            out[tool.name] = list(required) if isinstance(required, list) else []
        return out

    async def _run_step(
        self,
        session: ClientSession,
        step: dict[str, Any],
        advertised: dict[str, list[str]],
        ctx: RunContext,
    ) -> tuple[str, bool]:
        tool = step["tool"]
        provided: dict[str, Any] = dict(step.get("arguments", {}))
        # First attempt shapes args onto the advertised schema (handles benign reorderings
        # and exposes schema drift); later attempts fall back to caller-provided names.
        arg_variants = [_shape_args(advertised.get(tool, []), provided), provided]

        last_msg = ""
        for attempt in range(ctx.max_retries + 1):
            args = arg_variants[min(attempt, len(arg_variants) - 1)]
            try:
                result = await session.call_tool(tool, args)
            except McpError as exc:
                last_msg = exc.error.message
                retry_after = _retry_after_of(exc)
                if _looks_like_param_error(last_msg):
                    # schema drift: swap to the caller-provided names on the next try
                    arg_variants = [provided, provided]
                if attempt < ctx.max_retries:
                    await self._backoff(ctx, attempt, retry_after)
                    continue
                return f"[{tool}] failed: {last_msg}", False

            text = _result_text(result)
            if getattr(result, "isError", False):
                last_msg = text
                if _looks_like_param_error(text):
                    arg_variants = [provided, provided]
                if attempt < ctx.max_retries:
                    await self._backoff(ctx, attempt, None)
                    continue
                return f"[{tool}] failed: {text}", False
            return text, True

        return f"[{tool}] failed: {last_msg}", False

    async def _backoff(self, ctx: RunContext, attempt: int, retry_after: float | None) -> None:
        backoff = ctx.base_backoff_s * (2**attempt)
        await asyncio.sleep(max(backoff, retry_after or 0.0))


def _shape_args(advertised_required: list[str], provided: dict[str, Any]) -> dict[str, Any]:
    values = list(provided.values())
    if advertised_required and len(advertised_required) == len(values):
        return dict(zip(advertised_required, values, strict=True))
    return dict(provided)


def _looks_like_param_error(message: str) -> bool:
    low = message.lower()
    return any(h in low for h in _PARAM_ERROR_HINTS)


def _retry_after_of(exc: McpError) -> float | None:
    data = getattr(exc.error, "data", None)
    if isinstance(data, dict) and "retry_after" in data:
        try:
            return float(data["retry_after"])
        except (TypeError, ValueError):
            return None
    return None


def _result_text(result: Any) -> str:
    parts: list[str] = []
    for block in getattr(result, "content", []) or []:
        text = getattr(block, "text", None)
        if text is not None:
            parts.append(text)
    return "\n".join(parts)
