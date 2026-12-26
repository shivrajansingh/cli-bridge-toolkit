"""Tests for the SDK-backed Click CLI using a fake Antigravity SDK."""

from __future__ import annotations

import builtins

from click.testing import CliRunner

from cli_bridge_toolkit import sdk_cli


class FakeResponse:
    def __init__(self):
        self.thoughts = self._thoughts()

    async def _thoughts(self):
        for token in ("plan ", "more"):
            yield token

    async def _content(self):
        for token in ("Hello", " world"):
            yield token

    def __aiter__(self):
        return self._content()


class FakeAgent:
    instances = []

    def __init__(self, config):
        self.config = config
        self.prompts = []
        FakeAgent.instances.append(self)

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def chat(self, prompt):
        self.prompts.append(prompt)
        return FakeResponse()


class FakeAgentConfig:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


def fake_sdk(monkeypatch):
    FakeAgent.instances = []
    monkeypatch.setattr(sdk_cli, "_load_sdk", lambda: (FakeAgent, FakeAgentConfig))


def test_help_lists_commands():
    runner = CliRunner()
    result = runner.invoke(sdk_cli.cli, ["--help"])
    assert result.exit_code == 0
    for command in ("chat", "ask", "info"):
        assert command in result.output


def test_ask_help():
    runner = CliRunner()
    result = runner.invoke(sdk_cli.cli, ["ask", "--help"])
    assert result.exit_code == 0
    assert "--model" in result.output
    assert "--thoughts" in result.output


def test_info_without_key(monkeypatch):
    runner = CliRunner()
    result = runner.invoke(sdk_cli.cli, ["info"])
    assert result.exit_code == 0
    assert "GEMINI_API_KEY: not set" in result.output
    assert "google-antigravity SDK: installed" in result.output


def test_info_with_key_never_prints_it(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-secret-value-for-test")
    monkeypatch.setenv("CLI_BRIDGE_API_KEY", "another-fake-secret")
    runner = CliRunner()
    result = runner.invoke(sdk_cli.cli, ["info"])
    assert result.exit_code == 0
    assert "GEMINI_API_KEY: configured" in result.output
    assert "API key: configured" in result.output
    assert "fake-secret-value-for-test" not in result.output
    assert "another-fake-secret" not in result.output


def test_ask_streams_content_and_thoughts(monkeypatch):
    fake_sdk(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    runner = CliRunner()
    result = runner.invoke(sdk_cli.cli, ["ask", "Hi there", "--thoughts"])
    assert result.exit_code == 0, result.output
    assert "Thoughts:" in result.output
    assert "plan more" in result.output
    assert "Response:" in result.output
    assert "Hello world" in result.output
    agent = FakeAgent.instances[0]
    assert agent.prompts == ["Hi there"]
    assert "model" in agent.config.kwargs
    assert "system_instructions" not in agent.config.kwargs


def test_ask_without_thoughts_hides_reasoning(monkeypatch):
    fake_sdk(monkeypatch)
    runner = CliRunner()
    result = runner.invoke(sdk_cli.cli, ["ask", "Hi", "--model", "demo-model"])
    assert result.exit_code == 0, result.output
    assert "Hello world" in result.output
    assert "plan more" not in result.output
    assert "Thoughts:" not in result.output
    assert FakeAgent.instances[0].config.kwargs["model"] == "demo-model"


def test_chat_runs_interactive_loop(monkeypatch):
    fake_sdk(monkeypatch)
    responses = iter(["hello agent", "second question", "exit"])

    def fake_input(prompt=""):
        try:
            return next(responses)
        except StopIteration:
            return "exit"

    monkeypatch.setattr(builtins, "input", fake_input)
    runner = CliRunner()
    result = runner.invoke(
        sdk_cli.cli,
        ["chat", "--model", "demo-model", "--system-instructions", "Be brief."],
    )
    assert result.exit_code == 0, result.output
    agent = FakeAgent.instances[0]
    assert agent.prompts == ["hello agent", "second question"]
    assert agent.config.kwargs["model"] == "demo-model"
    assert agent.config.kwargs["system_instructions"] == "Be brief."
    assert "Hello world" in result.output


def test_chat_handles_eof(monkeypatch):
    fake_sdk(monkeypatch)

    def fake_input(prompt=""):
        raise EOFError

    monkeypatch.setattr(builtins, "input", fake_input)
    runner = CliRunner()
    result = runner.invoke(sdk_cli.cli, ["chat"])
    assert result.exit_code == 0, result.output
    assert FakeAgent.instances[0].prompts == []


def test_missing_sdk_gives_friendly_error(monkeypatch):
    def failing_import(name):
        raise ImportError("simulated missing module")

    monkeypatch.setattr(sdk_cli.importlib, "import_module", failing_import)
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    runner = CliRunner()
    result = runner.invoke(sdk_cli.cli, ["ask", "Hi"])
    assert result.exit_code == 1
    assert "google-antigravity is not installed" in result.output
