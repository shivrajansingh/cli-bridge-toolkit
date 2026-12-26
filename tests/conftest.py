"""Shared pytest fixtures for CLI Bridge Toolkit tests."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture(autouse=True)
def clean_bridge_env(monkeypatch):
    """Remove bridge-related variables so host configuration never leaks in."""
    for key in list(os.environ):
        if key.startswith("CLI_BRIDGE_") or key in {"GEMINI_API_KEY", "FAKE_AGY_ARGS_FILE"}:
            monkeypatch.delenv(key, raising=False)


def _parse_flag(cmd, flag, default=""):
    if flag in cmd:
        index = cmd.index(flag)
        if index + 1 < len(cmd):
            return cmd[index + 1]
    return default


class _FakeStderr:
    def __init__(self, lines: list[bytes], killed: asyncio.Event, hang: bool):
        self._lines = list(lines)
        self._killed = killed
        self._hang = hang

    async def readline(self) -> bytes:
        if self._hang:
            await self._killed.wait()
            return b""
        await asyncio.sleep(0)
        if not self._lines:
            return b""
        return self._lines.pop(0)


class _FakeStdout:
    def __init__(self, data: bytes, killed: asyncio.Event, hang: bool, chunk_size: int = 5):
        self._data = data
        self._pos = 0
        self._killed = killed
        self._hang = hang
        self._chunk_size = chunk_size

    async def read(self, n: int = -1) -> bytes:
        if self._hang:
            await self._killed.wait()
            return b""
        await asyncio.sleep(0)
        if self._pos >= len(self._data):
            return b""
        size = n if n and n > 0 else self._chunk_size
        chunk = self._data[self._pos : self._pos + size]
        self._pos += len(chunk)
        return chunk


class _FakeProcess:
    def __init__(self, stdout_text: str, stderr_text: str, returncode: int, hang: bool = False):
        self._stdout_bytes = stdout_text.encode("utf-8")
        self._stderr_bytes = stderr_text.encode("utf-8")
        self._final_returncode = returncode
        self._hang = hang
        self._killed = asyncio.Event()
        self.returncode = None
        self.stdout = _FakeStdout(self._stdout_bytes, self._killed, hang)
        stderr_lines = self._stderr_bytes.splitlines(keepends=True)
        self.stderr = _FakeStderr(stderr_lines, self._killed, hang)

    def kill(self) -> None:
        self.returncode = -9
        self._killed.set()

    async def wait(self) -> int:
        if self._hang and self.returncode is None:
            await self._killed.wait()
        self.returncode = self.returncode if self.returncode is not None else self._final_returncode
        return self.returncode

    async def communicate(self):
        if self._hang:
            await self._killed.wait()
            self.returncode = self.returncode if self.returncode is not None else -9
            return b"", b""
        await asyncio.sleep(0)
        self.returncode = self._final_returncode
        return self._stdout_bytes, self._stderr_bytes


class ScriptedBackend:
    """In-process stand-in for ``asyncio.create_subprocess_exec`` running agy."""

    def __init__(self, tmp_path: Path):
        self.tmp_path = tmp_path
        self.data_dir = tmp_path / "data"
        self.conversations_dir = tmp_path / "conversations"
        self.conversations_dir.mkdir()
        self.calls: list[dict] = []
        self.db_name = "conv-test-1"
        self.next_db_index = 1

    def _scenario(self, prompt: str, log_file: str):
        if "SLOW" in prompt:
            return "", "", 0, True

        if "FAIL_EXIT" in prompt:
            return "", "simulated failure\n", 2, False

        if "PARTIAL_FAIL" in prompt:
            return "partial before crash", "crashed after partial output\n", 3, False

        if "FATAL_EMPTY" in prompt:
            if log_file:
                Path(log_file).parent.mkdir(parents=True, exist_ok=True)
                Path(log_file).write_text(
                    "agent executor error: RESOURCE_EXHAUSTED: quota exceeded\n",
                    encoding="utf-8",
                )
            return "", "", 0, False

        if "EMPTY_TRANSIENT" in prompt:
            return "", "", 0, False

        if "NEW_CONV" in prompt:
            name = f"conv-test-{self.next_db_index}"
            self.next_db_index += 1
            (self.conversations_dir / f"{name}.db").write_text("fake", encoding="utf-8")
            return "FAKE_OK conversation started", "", 0, False

        if "THINK" in prompt:
            return "Thoughts:step oneResponse:Hello there", "", 0, False

        return "FAKE_OK", "", 0, False

    async def create_subprocess_exec(self, *cmd, **kwargs):
        prompt = _parse_flag(cmd, "--print")
        model = _parse_flag(cmd, "--model")
        conversation = _parse_flag(cmd, "--conversation") or None
        log_file = _parse_flag(cmd, "--log-file")
        self.calls.append(
            {
                "argv": list(cmd),
                "prompt": prompt,
                "model": model,
                "conversation": conversation,
                "log_file": log_file,
                "has_skip": "--dangerously-skip-permissions" in cmd,
                "kwargs": kwargs,
            }
        )
        stdout_text, stderr_text, returncode, hang = self._scenario(prompt, log_file)
        return _FakeProcess(stdout_text, stderr_text, returncode, hang=hang)


@pytest.fixture
def fake_backend(tmp_path, monkeypatch, clean_bridge_env):
    backend = ScriptedBackend(tmp_path)
    monkeypatch.setenv("CLI_BRIDGE_AGY_BIN", "fake-agy")
    monkeypatch.setenv("CLI_BRIDGE_DATA_DIR", str(backend.data_dir))
    monkeypatch.setenv("CLI_BRIDGE_AGY_CONVERSATIONS_DIR", str(backend.conversations_dir))
    monkeypatch.setenv("CLI_BRIDGE_EMPTY_OUTPUT_RETRIES", "1")
    monkeypatch.setenv("CLI_BRIDGE_RETRY_DELAY", "0")
    monkeypatch.setenv("CLI_BRIDGE_AGY_TIMEOUT", "15")
    monkeypatch.setattr(asyncio, "create_subprocess_exec", backend.create_subprocess_exec)
    return backend


FAKE_AGY_SCRIPT = r"""
import json
import os
import sys

args = sys.argv[1:]


def opt(flag):
    if flag in args:
        index = args.index(flag)
        if index + 1 < len(args):
            return args[index + 1]
    return ""


args_file = os.environ.get("FAKE_AGY_ARGS_FILE")
if args_file:
    with open(args_file, "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"argv": args, "prompt": opt("--print")}) + "\n")

sys.stdout.write("FAKE_OK_REAL_PROCESS")
"""


@pytest.fixture
def fake_agy(tmp_path, monkeypatch, clean_bridge_env):
    """A real executable shim (cmd/sh) for one end-to-end subprocess check."""
    script = tmp_path / "fake_agy.py"
    script.write_text(FAKE_AGY_SCRIPT, encoding="utf-8")
    args_file = tmp_path / "args.jsonl"

    if os.name == "nt":
        shim = tmp_path / "fake-agy.cmd"
        shim.write_text(f'@"{sys.executable}" "{script}" %*\n', encoding="utf-8")
    else:
        shim = tmp_path / "fake-agy"
        shim.write_text(
            f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n',
            encoding="utf-8",
        )
        shim.chmod(0o755)

    monkeypatch.setenv("CLI_BRIDGE_AGY_BIN", str(shim))
    monkeypatch.setenv("CLI_BRIDGE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("CLI_BRIDGE_AGY_CONVERSATIONS_DIR", str(tmp_path / "conversations"))
    monkeypatch.setenv("CLI_BRIDGE_EMPTY_OUTPUT_RETRIES", "0")
    monkeypatch.setenv("CLI_BRIDGE_RETRY_DELAY", "0")
    monkeypatch.setenv("CLI_BRIDGE_AGY_TIMEOUT", "15")
    monkeypatch.setenv("FAKE_AGY_ARGS_FILE", str(args_file))
    return SimpleNamespace(shim=shim, args_file=args_file, data_dir=tmp_path / "data")


def read_fake_calls(fake_backend) -> list:
    return fake_backend.calls


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from cli_bridge_toolkit.api_proxy import app

    with TestClient(app) as test_client:
        yield test_client
