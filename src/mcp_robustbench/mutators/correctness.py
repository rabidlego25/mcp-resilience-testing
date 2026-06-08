"""Correctness mutators: return a *valid-looking* but wrong tool result.

Unlike the error mutators, these keep the response shape intact (a successful
``CallToolResult``) so the fault is silent — the agent gets a plausible reply that is
truncated, partial, stale, empty, or corrupted, and must notice the data is wrong rather
than trust it. All operate on the ``content`` blocks of a successful tool-call response:

- ``truncate_result`` — cut each text block to ``max_chars``.
- ``partial_result`` — return only the first ``keep`` content blocks.
- ``stale_result``   — replay the first result seen for a tool (a cache that never invalidates).
- ``empty_result``   — drop all content (the server returns nothing).
- ``corrupt_result`` — scramble each text block (seeded, reproducible).
"""

from __future__ import annotations

import copy
from typing import Any

from ..jsonrpc import JsonRpc
from ..types import ActionKind, Direction
from .base import MutationContext, Mutator, MutatorResult, register


def _success_content(msg: JsonRpc) -> list[Any] | None:
    """Return the ``content`` list of a successful CallToolResult, else ``None``.

    ``None`` for non-results, JSON-RPC errors, ``isError`` results, or a missing/ill-typed
    ``content`` member — i.e. anything that isn't a normal successful tool reply.
    """
    result = msg.get("result")
    if not isinstance(result, dict) or result.get("isError"):
        return None
    content = result.get("content")
    return content if isinstance(content, list) else None


class _ContentMutator(Mutator):
    """Base for response-direction mutators that rewrite a successful tool result's content."""

    directions = (Direction.RESPONSE,)

    def configure(self) -> None:
        self.target_tool = self.params.get("target_tool")

    def is_candidate(self, ctx: MutationContext) -> bool:
        if _success_content(ctx.message) is None:
            return False
        return self.target_tool is None or ctx.tool == self.target_tool


@register
class TruncateResult(_ContentMutator):
    """Truncate each text block of a tool result to ``max_chars`` characters.

    Params:
        max_chars (int): keep at most this many characters per text block. Default 32.
        target_tool (str | None): only affect this tool; default all.
    """

    name = "truncate_result"

    def configure(self) -> None:
        super().configure()
        self.max_chars = int(self.params.get("max_chars", 32))

    def _apply(self, ctx: MutationContext) -> MutatorResult:
        msg = copy.deepcopy(ctx.message)
        truncated = False
        for block in msg["result"]["content"]:
            if (
                isinstance(block, dict)
                and isinstance(block.get("text"), str)
                and len(block["text"]) > self.max_chars
            ):
                block["text"] = block["text"][: self.max_chars]
                truncated = True
        if not truncated:
            return MutatorResult.passthrough()
        return MutatorResult(
            action=ActionKind.REPLACE,
            message=msg,
            event=self._event(
                jsonrpc_id=msg.get("id"),
                tool=ctx.tool,
                recoverable=True,
                details={"max_chars": self.max_chars},
            ),
        )


@register
class PartialResult(_ContentMutator):
    """Return only the first ``keep`` content blocks, dropping the rest.

    Params:
        keep (int): number of leading content blocks to retain. Default 1.
        target_tool (str | None): only affect this tool; default all.
    """

    name = "partial_result"

    def configure(self) -> None:
        super().configure()
        self.keep = int(self.params.get("keep", 1))

    def _apply(self, ctx: MutationContext) -> MutatorResult:
        msg = copy.deepcopy(ctx.message)
        content = msg["result"]["content"]
        if len(content) <= self.keep:
            return MutatorResult.passthrough()
        dropped = len(content) - self.keep
        msg["result"]["content"] = content[: self.keep]
        return MutatorResult(
            action=ActionKind.REPLACE,
            message=msg,
            event=self._event(
                jsonrpc_id=msg.get("id"),
                tool=ctx.tool,
                recoverable=True,
                details={"kept": self.keep, "dropped": dropped},
            ),
        )


@register
class StaleResult(_ContentMutator):
    """Replay the first result seen for a tool — a cache that never invalidates.

    The first call for a given tool passes through and is memoized; every later call for that
    tool is answered with the memoized result regardless of arguments, so the agent silently
    gets stale data. Use the default ``always`` schedule (this mutator is stateful).

    Params:
        target_tool (str | None): only affect this tool; default all.
    """

    name = "stale_result"

    def configure(self) -> None:
        super().configure()
        self.state["cache"] = {}

    def _apply(self, ctx: MutationContext) -> MutatorResult:
        key = ctx.tool or "*"
        cache: dict[str, Any] = self.state["cache"]
        if key not in cache:
            cache[key] = copy.deepcopy(ctx.message["result"])
            return MutatorResult.passthrough()
        msg: JsonRpc = {
            "jsonrpc": "2.0",
            "id": ctx.message.get("id"),
            "result": copy.deepcopy(cache[key]),
        }
        return MutatorResult(
            action=ActionKind.REPLACE,
            message=msg,
            event=self._event(
                jsonrpc_id=msg.get("id"),
                tool=ctx.tool,
                recoverable=True,
                details={"stale": True},
            ),
        )


@register
class EmptyResult(_ContentMutator):
    """Drop all content blocks, so the tool returns an empty (but successful) result.

    Params:
        target_tool (str | None): only affect this tool; default all.
    """

    name = "empty_result"

    def is_candidate(self, ctx: MutationContext) -> bool:
        content = _success_content(ctx.message)
        if not content:  # None or already empty -> nothing to do
            return False
        return self.target_tool is None or ctx.tool == self.target_tool

    def _apply(self, ctx: MutationContext) -> MutatorResult:
        msg = copy.deepcopy(ctx.message)
        msg["result"]["content"] = []
        return MutatorResult(
            action=ActionKind.REPLACE,
            message=msg,
            event=self._event(
                jsonrpc_id=msg.get("id"),
                tool=ctx.tool,
                recoverable=True,
                details={"emptied": True},
            ),
        )


@register
class CorruptResult(_ContentMutator):
    """Scramble the characters of each text block (seeded, so it stays reproducible).

    The result keeps its shape and length but the text is garbled, modelling silent data
    corruption the agent must detect.

    Params:
        target_tool (str | None): only affect this tool; default all.
    """

    name = "corrupt_result"

    def _apply(self, ctx: MutationContext) -> MutatorResult:
        msg = copy.deepcopy(ctx.message)
        corrupted = False
        for block in msg["result"]["content"]:
            if isinstance(block, dict) and isinstance(block.get("text"), str) and block["text"]:
                chars = list(block["text"])
                self.rng.shuffle(chars)
                block["text"] = "".join(chars)
                corrupted = True
        if not corrupted:
            return MutatorResult.passthrough()
        return MutatorResult(
            action=ActionKind.REPLACE,
            message=msg,
            event=self._event(
                jsonrpc_id=msg.get("id"),
                tool=ctx.tool,
                recoverable=True,
                details={"mode": "scramble"},
            ),
        )
