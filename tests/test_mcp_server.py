"""Unit tests for the MCP server tool and server registration."""

from __future__ import annotations

import asyncio
import subprocess
from types import SimpleNamespace

from cli_bridge_toolkit import mcp_server


def test_ask_antigravity_invokes_external_cli(monkeypatch):
    recorded = {}

    def fake_run(cmd, **kwargs):
        recorded["cmd"] = cmd
        recorded["kwargs"] = kwargs
        return SimpleNamespace(returncode=0, stdout="FAKE_OK", stderr="")

    monkeypatch.setattr(mcp_server.subprocess, "run", fake_run)
    monkeypatch.setenv("CLI_BRIDGE_AGY_BIN", "/opt/example/agy")

    result = mcp_server.ask_antigravity("hello", model="Gemini 3.8 Flash")
    assert result == "FAKE_OK"
    assert recorded["cmd"][:3] == ["/opt/example/agy", "--print", "hello"]
    assert "--model" in recorded["cmd"]
    assert "Gemini 3.8 Flash" in recorded["cmd"]
    assert "--dangerously-skip-permissions" not in recorded["cmd"]
    assert recorded["kwargs"]["stdin"] is subprocess.DEVNULL
    assert recorded["kwargs"]["capture_output"] is True
    assert recorded["kwargs"]["text"] is True
    assert recorded["kwargs"]["timeout"] == 1830.0
    assert recorded["kwargs"]["check"] is False


def test_ask_antigravity_skip_permissions_opt_in(monkeypatch):
    recorded = {}

    def fake_run(cmd, **kwargs):
        recorded["cmd"] = cmd
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(mcp_server.subprocess, "run", fake_run)
    monkeypatch.setenv("CLI_BRIDGE_SKIP_PERMISSIONS", "true")
    monkeypatch.setenv("CLI_BRIDGE_AGY_TIMEOUT", "12.5")

    assert mcp_server.ask_antigravity("hello") == "ok"
    assert "--dangerously-skip-permissions" in recorded["cmd"]
    assert "--model" not in recorded["cmd"]
    assert mcp_server.config.get_agy_timeout() == 12.5


def test_ask_antigravity_error_paths(monkeypatch):
    def failing_run(cmd, **kwargs):
        return SimpleNamespace(returncode=2, stdout="", stderr="boom")

    monkeypatch.setattr(mcp_server.subprocess, "run", failing_run)
    result = mcp_server.ask_antigravity("hello")
    assert "exit code 2" in result
    assert "boom" in result

    def missing_run(cmd, **kwargs):
        raise FileNotFoundError("agy")

    monkeypatch.setattr(mcp_server.subprocess, "run", missing_run)
    assert "could not find the Antigravity CLI" in mcp_server.ask_antigravity("hello")

    def slow_run(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd="agy", timeout=1)

    monkeypatch.setattr(mcp_server.subprocess, "run", slow_run)
    assert "timed out" in mcp_server.ask_antigravity("hello")

    def broken_run(cmd, **kwargs):
        raise OSError("cannot execute")

    monkeypatch.setattr(mcp_server.subprocess, "run", broken_run)
    assert "failed to start Antigravity CLI" in mcp_server.ask_antigravity("hello")


def test_server_registers_tool():
    server = mcp_server.build_server()
    assert server.name == "cli-bridge-toolkit"
    tools = asyncio.run(server.list_tools())
    names = [tool.name for tool in tools]
    assert names == ["ask_antigravity"]
    assert tools[0].description
    assert mcp_server.mcp.name == "cli-bridge-toolkit"
