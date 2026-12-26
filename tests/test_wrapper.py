"""Unit tests for the stdin-safe Antigravity CLI wrapper."""

from __future__ import annotations

import os
import subprocess
from types import SimpleNamespace

import pytest

from cli_bridge_toolkit import wrapper


class _FakeStdin:
    def __init__(self, tty: bool):
        self._tty = tty

    def isatty(self) -> bool:
        return self._tty


def test_env_override_is_used_even_if_missing(monkeypatch, tmp_path):
    override = str(tmp_path / "custom-real-agy")
    monkeypatch.setenv("CLI_BRIDGE_REAL_AGY", override)
    assert wrapper.resolve_real_agy() == override


def test_resolves_original_next_to_invoked_wrapper(monkeypatch, tmp_path):
    original = tmp_path / "agy.original"
    original.write_text("stub", encoding="utf-8")
    monkeypatch.setattr(wrapper.sys, "argv", [os.path.join(str(tmp_path), "agy")])
    monkeypatch.setattr(wrapper.shutil, "which", lambda name: None)
    assert wrapper.resolve_real_agy() == str(original)


def test_resolves_which_original(monkeypatch, tmp_path):
    original = tmp_path / "elsewhere" / "agy.original"
    original.parent.mkdir()
    original.write_text("stub", encoding="utf-8")
    monkeypatch.setattr(wrapper, "candidate_real_binaries", lambda: [str(original)])
    assert wrapper.resolve_real_agy() == str(original)


def test_non_interactive_redirects_stdin(monkeypatch, tmp_path):
    real = tmp_path / "agy.original"
    real.write_text("stub", encoding="utf-8")
    monkeypatch.setattr(wrapper, "resolve_real_agy", lambda: str(real))
    monkeypatch.setattr(wrapper.sys, "stdin", _FakeStdin(False))
    recorded = {}

    def fake_run(cmd, **kwargs):
        recorded["cmd"] = cmd
        recorded["kwargs"] = kwargs
        return SimpleNamespace(returncode=3)

    monkeypatch.setattr(wrapper.subprocess, "run", fake_run)

    with pytest.raises(SystemExit) as excinfo:
        wrapper.main(["ask", "hello"])
    assert excinfo.value.code == 3
    assert recorded["cmd"] == [str(real), "ask", "hello"]
    assert recorded["kwargs"]["stdin"] is subprocess.DEVNULL
    assert recorded["kwargs"]["check"] is False


def test_interactive_execs_real_binary(monkeypatch, tmp_path):
    real = tmp_path / "agy.original"
    real.write_text("stub", encoding="utf-8")
    monkeypatch.setattr(wrapper, "resolve_real_agy", lambda: str(real))
    monkeypatch.setattr(wrapper.sys, "stdin", _FakeStdin(True))
    recorded = {}

    def fake_execv(path, argv):
        recorded["path"] = path
        recorded["argv"] = argv
        raise SystemExit(0)

    monkeypatch.setattr(wrapper.os, "execv", fake_execv)

    with pytest.raises(SystemExit) as excinfo:
        wrapper.main(["chat", "--model", "demo"])
    assert excinfo.value.code == 0
    assert recorded["path"] == str(real)
    assert recorded["argv"] == [str(real), "chat", "--model", "demo"]


def test_missing_binary_exits_127(monkeypatch, tmp_path, capsys):
    missing = str(tmp_path / "agy.original")
    monkeypatch.setattr(wrapper, "resolve_real_agy", lambda: missing)
    monkeypatch.setattr(wrapper.sys, "stdin", _FakeStdin(False))

    with pytest.raises(SystemExit) as excinfo:
        wrapper.main(["ask", "hello"])
    assert excinfo.value.code == 127
    captured = capsys.readouterr()
    assert "original Antigravity CLI binary not found" in captured.err
    assert "CLI_BRIDGE_REAL_AGY" in captured.err


def test_subprocess_oserror_exits_126(monkeypatch, tmp_path, capsys):
    real = tmp_path / "agy.original"
    real.write_text("stub", encoding="utf-8")
    monkeypatch.setattr(wrapper, "resolve_real_agy", lambda: str(real))
    monkeypatch.setattr(wrapper.sys, "stdin", _FakeStdin(False))

    def failing_run(cmd, **kwargs):
        raise OSError("simulated launch failure")

    monkeypatch.setattr(wrapper.subprocess, "run", failing_run)

    with pytest.raises(SystemExit) as excinfo:
        wrapper.main([])
    assert excinfo.value.code == 126
    assert "simulated launch failure" in capsys.readouterr().err
