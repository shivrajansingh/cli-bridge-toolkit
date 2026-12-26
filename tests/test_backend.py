"""Unit tests for creating the external agy command and failure parsing."""

from __future__ import annotations

from pathlib import Path

from cli_bridge_toolkit.backend import build_agy_command, extract_failure_reason


def test_build_command_defaults(monkeypatch):
    monkeypatch.setenv("CLI_BRIDGE_AGY_BIN", "/opt/example/agy")
    cmd = build_agy_command("hello world")
    assert cmd == [
        "/opt/example/agy",
        "--print",
        "hello world",
        "--print-timeout",
        "30m",
    ]
    assert "--dangerously-skip-permissions" not in cmd


def test_build_command_full_flags_and_prompt_stays_single_argument():
    prompt = 'hello"; rm -rf / # --model "injected"'
    cmd = build_agy_command(
        prompt,
        model="Gemini 3.8 Flash (Medium)",
        conversation="conv-123",
        log_path="/tmp/run.log",
        binary="agy",
        skip_permissions=False,
        print_timeout="10m",
    )
    assert cmd == [
        "agy",
        "--print",
        prompt,
        "--print-timeout",
        "10m",
        "--conversation",
        "conv-123",
        "--model",
        "Gemini 3.8 Flash (Medium)",
        "--log-file",
        "/tmp/run.log",
    ]
    assert cmd.count(prompt) == 1
    assert "--dangerously-skip-permissions" not in cmd


def test_skip_permissions_is_opt_in(monkeypatch):
    monkeypatch.setenv("CLI_BRIDGE_SKIP_PERMISSIONS", "true")
    cmd = build_agy_command("hello", binary="agy")
    assert "--dangerously-skip-permissions" in cmd
    assert cmd.index("--dangerously-skip-permissions") == 5


def test_blank_model_is_not_forwarded():
    cmd = build_agy_command("hello", model="   ", binary="agy")
    assert "--model" not in cmd


def test_failure_reason_from_agent_executor_line(tmp_path):
    log = tmp_path / "run.log"
    log.write_text(
        "starting\nagent executor error: RESOURCE_EXHAUSTED something\n",
        encoding="utf-8",
    )
    reason, retryable = extract_failure_reason(str(log))
    assert reason == "RESOURCE_EXHAUSTED something"
    assert retryable is False

    log.write_text("agent executor error: transient backend hiccup\n", encoding="utf-8")
    reason, retryable = extract_failure_reason(str(log))
    assert reason == "transient backend hiccup"
    assert retryable is True


def test_failure_reason_from_known_patterns(tmp_path):
    log = tmp_path / "run.log"
    log.write_text("oops: RESOURCE_EXHAUSTED 429\n", encoding="utf-8")
    reason, retryable = extract_failure_reason(str(log))
    assert reason is not None and "quota exhausted" in reason
    assert retryable is False

    log.write_text("warning: Failed to get OAuth token\n", encoding="utf-8")
    reason, retryable = extract_failure_reason(str(log))
    assert reason is not None and "login expired" in reason
    assert retryable is False


def test_failure_reason_missing_or_clean_log(tmp_path):
    assert extract_failure_reason(str(tmp_path / "missing.log")) == (None, True)
    log = Path(tmp_path) / "clean.log"
    log.write_text("all good\n", encoding="utf-8")
    assert extract_failure_reason(str(log)) == (None, True)
