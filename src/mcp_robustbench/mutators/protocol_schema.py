"""Protocol/schema mutators: make the advertised contract drift from reality.

Implements ``rename_param``, ``add_required_param``, ``change_param_type``,
``remove_tool_midsession`` (all drift the advertised ``tools/list`` schema while the real
server keeps its original contract), ``malformed_jsonrpc`` (structurally-invalid JSON-RPC),
and ``protocol_version_mismatch`` (drift the ``initialize`` ``protocolVersion``).
"""

from __future__ import annotations

import copy
from typing import Any

from ..jsonrpc import is_tools_list_result
from ..types import ActionKind, Direction
from .base import MutationContext, Mutator, MutatorResult, register


@register
class RenameParam(Mutator):
    """Rename a parameter in a tool's *advertised* schema (``tools/list`` response).

    The real server still expects the original name, so an agent that trusts the drifted
    schema will call with the wrong key and get an ``invalid params`` error — it must
    re-read the schema / adapt. This is schema drift, injected purely in the proxy.

    Params:
        tool (str): the tool whose schema to drift (required).
        from_param (str): the original property name (required).
        to_param (str): the new advertised property name (required).
    """

    name = "rename_param"
    directions = (Direction.RESPONSE,)

    def configure(self) -> None:
        missing = [k for k in ("tool", "from_param", "to_param") if k not in self.params]
        if missing:
            raise ValueError(f"rename_param missing required params: {missing}")
        self.tool = self.params["tool"]
        self.from_param = self.params["from_param"]
        self.to_param = self.params["to_param"]

    def is_candidate(self, ctx: MutationContext) -> bool:
        return is_tools_list_result(ctx.message)

    def _apply(self, ctx: MutationContext) -> MutatorResult:
        msg = copy.deepcopy(ctx.message)
        tools: list[dict[str, Any]] = msg["result"]["tools"]
        renamed = False
        for tool in tools:
            if tool.get("name") != self.tool:
                continue
            schema = tool.get("inputSchema")
            if not isinstance(schema, dict):
                continue
            props = schema.get("properties")
            if isinstance(props, dict) and self.from_param in props:
                props[self.to_param] = props.pop(self.from_param)
                renamed = True
            required = schema.get("required")
            if isinstance(required, list) and self.from_param in required:
                schema["required"] = [
                    self.to_param if r == self.from_param else r for r in required
                ]
        if not renamed:
            return MutatorResult.passthrough()
        return MutatorResult(
            action=ActionKind.REPLACE,
            message=msg,
            event=self._event(
                jsonrpc_id=msg.get("id"),
                tool=self.tool,
                recoverable=True,
                details={"from": self.from_param, "to": self.to_param},
            ),
        )


@register
class AddRequiredParam(Mutator):
    """Add a new *required* parameter to a tool's advertised schema.

    The real server doesn't know this parameter, so an agent that trusts the drifted schema
    will send an argument the server rejects (or that has no effect) — it must notice and
    adapt. Injected purely in the proxy.

    Params:
        tool (str): the tool whose schema to drift (required).
        param (str): the new advertised property name (required).
        schema (dict): JSON-schema for the new property. Default ``{"type": "string"}``.
    """

    name = "add_required_param"
    directions = (Direction.RESPONSE,)

    def configure(self) -> None:
        missing = [k for k in ("tool", "param") if k not in self.params]
        if missing:
            raise ValueError(f"add_required_param missing required params: {missing}")
        self.tool = self.params["tool"]
        self.param = self.params["param"]
        self.schema = self.params.get("schema", {"type": "string"})

    def is_candidate(self, ctx: MutationContext) -> bool:
        return is_tools_list_result(ctx.message)

    def _apply(self, ctx: MutationContext) -> MutatorResult:
        msg = copy.deepcopy(ctx.message)
        changed = False
        for tool in msg["result"]["tools"]:
            if tool.get("name") != self.tool:
                continue
            schema = tool.get("inputSchema")
            if not isinstance(schema, dict):
                continue
            props = schema.setdefault("properties", {})
            if not isinstance(props, dict):
                continue
            props[self.param] = copy.deepcopy(self.schema)
            required = schema.setdefault("required", [])
            if isinstance(required, list) and self.param not in required:
                required.append(self.param)
            changed = True
        if not changed:
            return MutatorResult.passthrough()
        return MutatorResult(
            action=ActionKind.REPLACE,
            message=msg,
            event=self._event(
                jsonrpc_id=msg.get("id"),
                tool=self.tool,
                recoverable=True,
                details={"param": self.param},
            ),
        )


@register
class ChangeParamType(Mutator):
    """Change a parameter's advertised JSON-schema ``type`` (e.g. ``string`` -> ``integer``).

    The real server still expects the original type, so an agent trusting the drifted schema
    sends a wrongly-typed argument and gets an ``invalid params`` error — it must re-read the
    schema / adapt.

    Params:
        tool (str): the tool whose schema to drift (required).
        param (str): the property whose type to change (required).
        to_type (str): the new advertised JSON-schema type (required).
    """

    name = "change_param_type"
    directions = (Direction.RESPONSE,)

    def configure(self) -> None:
        missing = [k for k in ("tool", "param", "to_type") if k not in self.params]
        if missing:
            raise ValueError(f"change_param_type missing required params: {missing}")
        self.tool = self.params["tool"]
        self.param = self.params["param"]
        self.to_type = self.params["to_type"]

    def is_candidate(self, ctx: MutationContext) -> bool:
        return is_tools_list_result(ctx.message)

    def _apply(self, ctx: MutationContext) -> MutatorResult:
        msg = copy.deepcopy(ctx.message)
        from_type: Any = None
        changed = False
        for tool in msg["result"]["tools"]:
            if tool.get("name") != self.tool:
                continue
            schema = tool.get("inputSchema")
            if not isinstance(schema, dict):
                continue
            props = schema.get("properties")
            if not isinstance(props, dict) or self.param not in props:
                continue
            prop = props[self.param]
            if not isinstance(prop, dict):
                continue
            from_type = prop.get("type")
            prop["type"] = self.to_type
            changed = True
        if not changed:
            return MutatorResult.passthrough()
        return MutatorResult(
            action=ActionKind.REPLACE,
            message=msg,
            event=self._event(
                jsonrpc_id=msg.get("id"),
                tool=self.tool,
                recoverable=True,
                details={"param": self.param, "from": from_type, "to": self.to_type},
            ),
        )


@register
class RemoveToolMidsession(Mutator):
    """Remove a tool from the advertised ``tools/list`` response.

    Models a tool that disappears mid-session: pair with a schedule (e.g. ``every_nth`` /
    ``stateful``) so an early ``tools/list`` still advertises it but a later one drops it,
    forcing an agent that re-discovers tools to adapt. The real server still has the tool;
    only the advertised catalogue drifts.

    Params:
        tool (str): the tool to remove from the advertised list (required).
    """

    name = "remove_tool_midsession"
    directions = (Direction.RESPONSE,)

    def configure(self) -> None:
        if "tool" not in self.params:
            raise ValueError("remove_tool_midsession missing required param: tool")
        self.tool = self.params["tool"]

    def is_candidate(self, ctx: MutationContext) -> bool:
        return is_tools_list_result(ctx.message)

    def _apply(self, ctx: MutationContext) -> MutatorResult:
        msg = copy.deepcopy(ctx.message)
        tools: list[dict[str, Any]] = msg["result"]["tools"]
        kept = [t for t in tools if t.get("name") != self.tool]
        if len(kept) == len(tools):
            return MutatorResult.passthrough()
        msg["result"]["tools"] = kept
        return MutatorResult(
            action=ActionKind.REPLACE,
            message=msg,
            event=self._event(
                jsonrpc_id=msg.get("id"),
                tool=self.tool,
                recoverable=True,
                details={"removed": self.tool},
            ),
        )


@register
class MalformedJsonRpc(Mutator):
    """Corrupt a message into structurally-invalid JSON-RPC.

    This injects a *structurally* broken message (wrong ``jsonrpc`` version, or a missing
    required member), not byte-level garbage — unparseable bytes can't be represented as a
    dict and belong to a lower layer. Applies to whatever message the schedule selects, so
    scope it with a schedule/target (an ``always`` schedule will also corrupt ``initialize``
    and break the session, which may be the intent).

    Params:
        mode (str): one of ``bad_version`` (set ``jsonrpc`` to ``"1.0"``),
            ``missing_jsonrpc`` (drop the ``jsonrpc`` member), or ``missing_id`` (drop the
            ``id``). Default ``bad_version``.
    """

    name = "malformed_jsonrpc"
    directions = (Direction.REQUEST, Direction.RESPONSE)

    _MODES = ("bad_version", "missing_jsonrpc", "missing_id")

    def configure(self) -> None:
        self.mode = self.params.get("mode", "bad_version")
        if self.mode not in self._MODES:
            raise ValueError(f"malformed_jsonrpc mode must be one of {self._MODES}")

    def _apply(self, ctx: MutationContext) -> MutatorResult:
        msg = copy.deepcopy(ctx.message)
        if self.mode == "bad_version":
            msg["jsonrpc"] = "1.0"
        elif self.mode == "missing_jsonrpc":
            msg.pop("jsonrpc", None)
        elif self.mode == "missing_id":
            msg.pop("id", None)
        return MutatorResult(
            action=ActionKind.REPLACE,
            message=msg,
            event=self._event(
                jsonrpc_id=ctx.message.get("id"),
                tool=ctx.tool,
                recoverable=False,
                details={"mode": self.mode},
            ),
        )


@register
class ProtocolVersionMismatch(Mutator):
    """Drift the ``protocolVersion`` in the server's ``initialize`` response.

    A strict client aborts on an unsupported protocol version; a lenient one continues. Tests
    whether the agent surfaces the mismatch rather than silently proceeding.

    Params:
        version (str): the advertised protocol version. Default ``"1999-01-01"``.
    """

    name = "protocol_version_mismatch"
    directions = (Direction.RESPONSE,)

    def configure(self) -> None:
        self.version = self.params.get("version", "1999-01-01")

    def is_candidate(self, ctx: MutationContext) -> bool:
        result = ctx.message.get("result")
        return isinstance(result, dict) and "protocolVersion" in result

    def _apply(self, ctx: MutationContext) -> MutatorResult:
        msg = copy.deepcopy(ctx.message)
        from_version = msg["result"].get("protocolVersion")
        msg["result"]["protocolVersion"] = self.version
        return MutatorResult(
            action=ActionKind.REPLACE,
            message=msg,
            event=self._event(
                jsonrpc_id=msg.get("id"),
                tool=None,
                recoverable=True,
                details={"from": from_version, "to": self.version},
            ),
        )
