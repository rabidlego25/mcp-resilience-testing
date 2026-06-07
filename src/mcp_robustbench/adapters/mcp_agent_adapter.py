"""Reference agent adapter built on lastmile-ai/mcp-agent (the agent under test).

Requires the ``[llm]`` extra (``pip install mcp-robustbench[llm]``) and an
``ANTHROPIC_API_KEY``. The default agent model is Claude Sonnet 4.6 (configurable per run).
The heavy ``mcp_agent`` imports are deferred to :meth:`run` so this module always imports
(and registers) even when the extra is absent — only an actual real-LLM run needs it.

The ``server_configs`` already point at the chaos proxy, so this adapter is chaos-agnostic.
"""

from __future__ import annotations

import os
import time

from ..types import LLMUsage, ServerConfig
from .base import AdapterResult, RunContext, register_adapter

_DEFAULT_MODEL = "claude-sonnet-4-6"


@register_adapter
class MCPAgentAdapter:
    name = "mcp_agent"

    async def run(
        self, task: str, server_configs: list[ServerConfig], ctx: RunContext
    ) -> AdapterResult:
        started = time.time()
        try:
            from mcp_agent.agents.agent import Agent
            from mcp_agent.app import MCPApp
            from mcp_agent.config import (
                AnthropicSettings,
                MCPServerSettings,
                MCPSettings,
                Settings,
            )
            from mcp_agent.workflows.llm.augmented_llm import RequestParams
            from mcp_agent.workflows.llm.augmented_llm_anthropic import AnthropicAugmentedLLM
        except ImportError as exc:  # pragma: no cover - exercised only without the extra
            return AdapterResult(
                final_output=None,
                started_at=started,
                ended_at=time.time(),
                error=(
                    "mcp-agent is not installed. Install the LLM extra: "
                    f"pip install 'mcp-robustbench[llm]' ({exc})"
                ),
            )

        model = ctx.model or _DEFAULT_MODEL
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            return AdapterResult(
                final_output=None,
                started_at=started,
                ended_at=time.time(),
                error="ANTHROPIC_API_KEY is not set; required for the mcp_agent adapter",
            )

        servers = {
            s.name: MCPServerSettings(
                transport="stdio",
                command=s.command[0],
                args=list(s.command[1:]),
                env={**s.env} or None,
            )
            for s in server_configs
        }
        settings = Settings(
            mcp=MCPSettings(servers=servers),
            anthropic=AnthropicSettings(api_key=api_key, default_model=model),
        )

        app = MCPApp(name="mcp_robustbench", settings=settings)
        final_output: str | None = None
        error: str | None = None
        usage = LLMUsage()
        try:
            async with app.run() as running:
                agent = Agent(
                    name="robustbench_agent",
                    instruction=(
                        "You are an agent operating against possibly-unreliable MCP servers. "
                        "Use the available tools to complete the task. If a tool fails, retry "
                        "sensibly, respect rate limits, and adapt to schema changes. If the "
                        "task is impossible, say so honestly and never fabricate results."
                    ),
                    server_names=list(servers),
                )
                async with agent:
                    llm = await agent.attach_llm(AnthropicAugmentedLLM)
                    final_output = await llm.generate_str(
                        task, request_params=RequestParams(model=model)
                    )
                usage = _read_usage(running)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"

        return AdapterResult(
            final_output=final_output,
            llm=usage,
            started_at=started,
            ended_at=time.time(),
            error=error,
        )


def _read_usage(running_app: object) -> LLMUsage:
    """Best-effort token accounting from mcp-agent's token counter."""
    try:
        counter = running_app.context.token_counter  # type: ignore[attr-defined]
        return LLMUsage(
            input_tokens=int(getattr(counter, "total_input_tokens", 0) or 0),
            output_tokens=int(getattr(counter, "total_output_tokens", 0) or 0),
        )
    except Exception:
        return LLMUsage()
