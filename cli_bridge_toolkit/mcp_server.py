"""MCP server exposing the Google Antigravity CLI (``agy``) as a tool."""

from __future__ import annotations

import subprocess
from typing import Any

from . import config
from .backend import build_agy_command

SERVER_NAME = "cli-bridge-toolkit"


def _load_server_class() -> Any:
    """Return the MCP server class for both mcp 2.x (MCPServer) and 1.x (FastMCP)."""
    try:
        from mcp.server import MCPServer

        return MCPServer
    except ImportError:
        from mcp.server.fastmcp import FastMCP

        return FastMCP


def ask_antigravity(prompt: str, model: str = "") -> str:
    """Send a prompt to the Google Antigravity CLI (agy) and return its response.

    The external ``agy`` CLI must be installed, on PATH (or configured through
    ``CLI_BRIDGE_AGY_BIN``), and already authenticated. The agent runs with the
    permissions granted by the CLI; tool actions without prompts are only
    enabled when ``CLI_BRIDGE_SKIP_PERMISSIONS=true``.
    """
    cmd = build_agy_command(prompt, model=model)
    timeout = config.get_agy_timeout()
    try:
        result = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        return (
            "Error: could not find the Antigravity CLI "
            f"({config.get_agy_bin()!r}). Install it or set CLI_BRIDGE_AGY_BIN."
        )
    except subprocess.TimeoutExpired:
        return f"Error: Antigravity CLI timed out after {timeout:g} seconds."
    except OSError as exc:
        return f"Error: failed to start Antigravity CLI: {exc}"

    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        return f"Error running Antigravity CLI (exit code {result.returncode}): {detail}"
    return result.stdout


def build_server() -> Any:
    server_cls = _load_server_class()
    server = server_cls(SERVER_NAME)
    server.tool()(ask_antigravity)
    return server


mcp = build_server()


def main() -> None:
    from dotenv import load_dotenv

    load_dotenv()
    try:
        mcp.run()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
