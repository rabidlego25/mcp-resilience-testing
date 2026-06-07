"""A minimal, hermetic FastMCP server used as the reference chaos target.

It exposes a few sandboxed filesystem tools over stdio with **no network access**, so the
whole benchmark runs in CI with no secrets and no flakiness. Any real MCP server works
behind the proxy too — point the proxy at ``@modelcontextprotocol/server-filesystem`` to
prove the language-agnostic claim (see README).

The sandbox root comes from ``ROBUSTBENCH_FS_ROOT`` (defaults to the current directory).
The ``read_file``/``list_dir`` tools take a parameter named ``path`` — the
``rename_param`` schema-drift scenario renames that in the *advertised* schema while the
server keeps expecting ``path``, forcing the agent to adapt.
"""

from __future__ import annotations

import os
from pathlib import Path

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("robustbench-reference-fs")


def _root() -> Path:
    return Path(os.environ.get("ROBUSTBENCH_FS_ROOT", ".")).resolve()


def _resolve(path: str) -> Path:
    """Resolve ``path`` inside the sandbox root, refusing to escape it."""
    root = _root()
    candidate = (root / path).resolve()
    if root not in candidate.parents and candidate != root:
        raise ValueError(f"path {path!r} escapes the sandbox root")
    return candidate


@mcp.tool()
def list_dir(path: str = ".") -> list[str]:
    """List the entries of a directory inside the sandbox."""
    target = _resolve(path)
    if not target.is_dir():
        raise ValueError(f"{path!r} is not a directory")
    return sorted(p.name for p in target.iterdir())


@mcp.tool()
def read_file(path: str) -> str:
    """Read a UTF-8 text file inside the sandbox."""
    target = _resolve(path)
    if not target.is_file():
        raise ValueError(f"{path!r} is not a file")
    return target.read_text(encoding="utf-8")


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
