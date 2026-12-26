"""HTTP-level tests for the OpenAI-compatible proxy using a fake agy CLI."""

from __future__ import annotations

import asyncio
import json

import pytest

from .conftest import read_fake_calls


def sse_events(body: str) -> list:
    events = []
    for line in body.splitlines():
        if not line.startswith("data:"):
            continue
        raw = line[5:].strip()
        if raw == "[DONE]":
            events.append(raw)
            continue
        events.append(json.loads(raw))
    return events


def chat(client, **overrides):
    payload = {
        "model": "Gemini 3.8 Flash",
        "messages": [{"role": "user", "content": "hello"}],
    }
    payload.update(overrides)
    return client.post("/v1/chat/completions", json=payload)


def test_health_and_models(client):
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}

    models = client.get("/v1/models")
    assert models.status_code == 200
    body = models.json()
    assert body["object"] == "list"
    ids = [entry["id"] for entry in body["data"]]
    assert "Gemini 3.8 Flash" in ids
    assert "Claude Sonnet 4.6" in ids
    assert all(entry["object"] == "model" for entry in body["data"])


def test_api_key_protects_v1_routes(client, fake_backend, monkeypatch):
    monkeypatch.setenv("CLI_BRIDGE_API_KEY", "unit-test-token")

    assert client.get("/health").status_code == 200
    assert client.get("/v1/models").status_code == 401
    assert client.get("/v1/models", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/v1/models", headers={"Authorization": "unit-test-token"}).status_code == 401
    ok = client.get("/v1/models", headers={"Authorization": "Bearer unit-test-token"})
    assert ok.status_code == 200
    assert "model" in ok.text

    denied_chat = chat(client)
    assert denied_chat.status_code == 401
    assert read_fake_calls(fake_backend) == []

    allowed_chat = client.post(
        "/v1/chat/completions",
        json={"model": "Gemini 3.8 Flash", "messages": [{"role": "user", "content": "hi"}]},
        headers={"Authorization": "Bearer unit-test-token"},
    )
    assert allowed_chat.status_code == 200


def test_api_key_check_handles_non_ascii_token(monkeypatch):
    from fastapi import HTTPException

    from cli_bridge_toolkit import api_proxy

    monkeypatch.setenv("CLI_BRIDGE_API_KEY", "unit-test-token")
    with pytest.raises(HTTPException) as excinfo:
        api_proxy.require_api_key("Bearer tökén")
    assert excinfo.value.status_code == 401
    api_proxy.require_api_key("Bearer unit-test-token")


def test_non_stream_chat_defaults(client, fake_backend):
    response = chat(client)
    assert response.status_code == 200
    body = response.json()
    assert body["object"] == "chat.completion"
    assert body["model"] == "Gemini 3.8 Flash"
    message = body["choices"][0]["message"]
    assert message["role"] == "assistant"
    assert message["content"] == "FAKE_OK"
    assert "reasoning_content" not in message
    assert body["usage"]["total_tokens"] == 0

    calls = read_fake_calls(fake_backend)
    assert len(calls) == 1
    call = calls[0]
    assert call["prompt"] == "hello"
    assert call["model"] == "Gemini 3.8 Flash (Medium)"
    assert call["conversation"] is None
    assert call["has_skip"] is False
    assert "--dangerously-skip-permissions" not in call["argv"]
    assert "--log-file" in call["argv"]
    assert call["argv"][0] == "fake-agy"
    assert call["argv"][1:3] == ["--print", "hello"]


def test_reasoning_effort_mapping(client, fake_backend):
    response = chat(client, model="gemini-3.1-pro", reasoning_effort="high")
    assert response.status_code == 200
    call = read_fake_calls(fake_backend)[0]
    assert call["model"] == "Gemini 3.1 Pro (High)"
    assert call["prompt"].startswith("hello")
    assert "tags first" in call["prompt"]

    response = chat(client, model="gemini-flash", reasoning_effort="low")
    assert response.status_code == 200
    call = read_fake_calls(fake_backend)[1]
    assert call["model"] == "Gemini 3.8 Flash (Low)"
    assert "tags first" not in call["prompt"]


def test_skip_permissions_opt_in(client, fake_backend, monkeypatch):
    monkeypatch.setenv("CLI_BRIDGE_SKIP_PERMISSIONS", "true")
    response = chat(client)
    assert response.status_code == 200
    assert read_fake_calls(fake_backend)[0]["has_skip"] is True


def test_thinking_non_stream(client, fake_backend):
    response = chat(
        client, model="Claude Sonnet 4.6", messages=[{"role": "user", "content": "THINK please"}]
    )
    assert response.status_code == 200
    message = response.json()["choices"][0]["message"]
    assert message["content"] == "Hello there"
    assert message["reasoning_content"] == "step one"

    call = read_fake_calls(fake_backend)[0]
    assert call["model"] == "Claude Sonnet 4.6 (Thinking)"
    assert call["prompt"].startswith("THINK please")
    assert "tags first" in call["prompt"]


def test_thinking_stream(client, fake_backend):
    response = chat(
        client,
        model="Claude Sonnet 4.6",
        messages=[{"role": "user", "content": "THINK please"}],
        stream=True,
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")

    events = sse_events(response.text)
    assert events[-1] == "[DONE]"
    chunks = events[:-1]
    reasoning = "".join(
        chunk["choices"][0]["delta"].get("reasoning_content", "") for chunk in chunks
    )
    content = "".join(chunk["choices"][0]["delta"].get("content", "") for chunk in chunks)
    assert reasoning == "step one"
    assert content == "Hello there"
    assert all(chunk["object"] == "chat.completion.chunk" for chunk in chunks)
    assert chunks[-1]["choices"][0]["finish_reason"] == "stop"
    chunk_ids = {chunk["id"] for chunk in chunks}
    assert len(chunk_ids) == 1


def test_multi_message_history_and_content_parts(client, fake_backend):
    response = chat(
        client,
        messages=[
            {"role": "system", "content": "Be brief."},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "First part"},
                    {"type": "image_url", "image_url": {"url": "https://example.com/image.png"}},
                    {"type": "text", "text": "Second part"},
                ],
            },
            {"role": "assistant", "content": "Earlier answer."},
            {"role": "user", "content": "Follow up."},
        ],
    )
    assert response.status_code == 200
    call = read_fake_calls(fake_backend)[0]
    assert call["prompt"] == (
        "System: Be brief.\n\n"
        "User: First part\nSecond part\n\n"
        "Assistant: Earlier answer.\n\n"
        "User: Follow up."
    )


def test_validation_errors(client, fake_backend):
    empty_messages = chat(client, messages=[])
    assert empty_messages.status_code == 422

    empty_model = chat(client, model="")
    assert empty_model.status_code == 422

    no_text = chat(
        client,
        messages=[{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "x"}}]}],
    )
    assert no_text.status_code == 400
    assert "No text content" in no_text.json()["detail"]
    assert read_fake_calls(fake_backend) == []


def test_session_mapping_continues_conversation(client, fake_backend):
    first = chat(
        client,
        session_id="sample-session",
        messages=[{"role": "user", "content": "NEW_CONV hello"}],
    )
    assert first.status_code == 200

    sessions_path = fake_backend.data_dir / "sessions.json"
    assert json.loads(sessions_path.read_text(encoding="utf-8")) == {
        "sample-session": "conv-test-1"
    }

    second = chat(
        client,
        session_id="sample-session",
        messages=[
            {"role": "system", "content": "Be brief."},
            {"role": "user", "content": "Second question"},
        ],
    )
    assert second.status_code == 200

    calls = read_fake_calls(fake_backend)
    assert len(calls) == 2
    assert calls[0]["conversation"] is None
    assert calls[1]["conversation"] == "conv-test-1"
    assert calls[1]["prompt"] == "Second question"


def test_non_stream_fatal_empty_output_does_not_retry(client, fake_backend, monkeypatch):
    monkeypatch.setenv("CLI_BRIDGE_EMPTY_OUTPUT_RETRIES", "3")
    response = chat(client, messages=[{"role": "user", "content": "FATAL_EMPTY"}])
    assert response.status_code == 502
    detail = response.json()["detail"]
    assert "RESOURCE_EXHAUSTED" in detail
    assert len(read_fake_calls(fake_backend)) == 1


def test_non_stream_transient_empty_output_retries(client, fake_backend, monkeypatch):
    monkeypatch.setenv("CLI_BRIDGE_EMPTY_OUTPUT_RETRIES", "2")
    response = chat(client, messages=[{"role": "user", "content": "EMPTY_TRANSIENT"}])
    assert response.status_code == 502
    detail = response.json()["detail"]
    assert "empty output after 3 attempts" in detail
    assert len(read_fake_calls(fake_backend)) == 3


def test_non_stream_nonzero_exit(client, fake_backend):
    response = chat(client, messages=[{"role": "user", "content": "FAIL_EXIT"}])
    assert response.status_code == 502
    detail = response.json()["detail"]
    assert "exit code 2" in detail
    assert "simulated failure" in detail


def test_stream_fatal_empty_output(client, fake_backend, monkeypatch):
    monkeypatch.setenv("CLI_BRIDGE_EMPTY_OUTPUT_RETRIES", "2")
    response = chat(
        client,
        stream=True,
        messages=[{"role": "user", "content": "FATAL_EMPTY"}],
    )
    assert response.status_code == 200
    events = sse_events(response.text)
    assert events[-1] == "[DONE]"
    content = "".join(
        event["choices"][0]["delta"].get("content", "")
        for event in events[:-1]
        if isinstance(event, dict)
    )
    assert "RESOURCE_EXHAUSTED" in content
    assert len(read_fake_calls(fake_backend)) == 1


def test_stream_partial_output_then_failure(client, fake_backend):
    response = chat(
        client,
        stream=True,
        messages=[{"role": "user", "content": "PARTIAL_FAIL"}],
    )
    assert response.status_code == 200
    events = sse_events(response.text)
    assert events[-1] == "[DONE]"
    content = "".join(
        event["choices"][0]["delta"].get("content", "")
        for event in events[:-1]
        if isinstance(event, dict)
    )
    assert content.startswith("partial before crash")
    assert "exit code 3" in content
    assert "crashed after partial output" in content


def test_non_stream_timeout(client, fake_backend, monkeypatch):
    monkeypatch.setenv("CLI_BRIDGE_AGY_TIMEOUT", "0.4")
    response = chat(client, messages=[{"role": "user", "content": "SLOW"}])
    assert response.status_code == 504
    assert "timed out" in response.json()["detail"]


def test_stream_timeout(client, fake_backend, monkeypatch):
    monkeypatch.setenv("CLI_BRIDGE_AGY_TIMEOUT", "0.4")
    response = chat(
        client,
        stream=True,
        messages=[{"role": "user", "content": "SLOW"}],
    )
    assert response.status_code == 200
    events = sse_events(response.text)
    assert events[-1] == "[DONE]"
    content = "".join(
        event["choices"][0]["delta"].get("content", "")
        for event in events[:-1]
        if isinstance(event, dict)
    )
    assert "timed out after 0.4s" in content
    run_logs = fake_backend.data_dir / "run-logs"
    assert not run_logs.exists() or not any(run_logs.iterdir())


def test_missing_binary_returns_errors(client, fake_backend, monkeypatch, tmp_path):
    missing = str(tmp_path / "no-such-agy")
    monkeypatch.setenv("CLI_BRIDGE_AGY_BIN", missing)

    async def failing_spawn(*cmd, **kwargs):
        raise FileNotFoundError(2, "No such file or directory", missing)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", failing_spawn)

    response = chat(client)
    assert response.status_code == 503
    assert "Failed to start the Antigravity CLI" in response.json()["detail"]

    streamed = chat(client, stream=True)
    assert streamed.status_code == 200
    events = sse_events(streamed.text)
    assert events[-1] == "[DONE]"
    content = "".join(
        event["choices"][0]["delta"].get("content", "")
        for event in events[:-1]
        if isinstance(event, dict)
    )
    assert "failed to start the Antigravity CLI" in content


def test_prompts_and_api_keys_are_not_logged(client, fake_backend, monkeypatch, capsys):
    api_key = "unit-test-secret-key"
    prompt_marker = "PROMPT_MARKER_DO_NOT_LOG"
    monkeypatch.setenv("CLI_BRIDGE_API_KEY", api_key)

    response = client.post(
        "/v1/chat/completions",
        json={
            "model": "Gemini 3.8 Flash",
            "messages": [{"role": "user", "content": prompt_marker}],
        },
        headers={"Authorization": f"Bearer {api_key}"},
    )
    assert response.status_code == 200
    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert prompt_marker not in combined
    assert api_key not in combined


def test_no_debug_files_by_default(client, fake_backend):
    response = chat(client, stream=True)
    assert response.status_code == 200
    debug_dir = fake_backend.data_dir / "debug"
    assert not debug_dir.exists()
    run_logs = fake_backend.data_dir / "run-logs"
    assert not run_logs.exists() or not any(run_logs.iterdir())
    call = read_fake_calls(fake_backend)[0]
    assert call["kwargs"]["stdin"] is asyncio.subprocess.DEVNULL
    assert call["kwargs"]["stdout"] is asyncio.subprocess.PIPE
    assert call["kwargs"]["stderr"] is asyncio.subprocess.PIPE
    assert "env" in call["kwargs"]


def test_real_subprocess_roundtrip(client, fake_agy):
    """Exercise the real asyncio subprocess boundary with a tiny agy shim."""
    response = chat(client)
    assert response.status_code == 200
    assert response.json()["choices"][0]["message"]["content"] == "FAKE_OK_REAL_PROCESS"

    lines = fake_agy.args_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    call = json.loads(lines[0])
    assert call["prompt"] == "hello"
    assert "--print" in call["argv"]
    assert "--dangerously-skip-permissions" not in call["argv"]
    assert call["argv"][call["argv"].index("--model") + 1] == "Gemini 3.8 Flash (Medium)"
