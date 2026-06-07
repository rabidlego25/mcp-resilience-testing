"""Protocol/schema mutators: make the advertised contract drift from reality.

MVP implements ``rename_param`` (one schema-drift case). ``add_required_param``,
``change_param_type``, ``remove_tool_midsession``, ``malformed_jsonrpc``, and
``protocol_version_mismatch`` are Phase 1.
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
