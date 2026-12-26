#!/usr/bin/env python3
"""Live smoke test for a running CLI Bridge Toolkit API proxy.

This script talks to a real proxy server at ``CLI_BRIDGE_TEST_BASE_URL``
(default ``http://127.0.0.1:8000``) which in turn drives an installed and
signed-in external Google Antigravity CLI (``agy``). For offline unit tests run
``pytest`` instead.

Environment:
    CLI_BRIDGE_TEST_BASE_URL   Base URL of the proxy (default http://127.0.0.1:8000)
    CLI_BRIDGE_API_KEY         Bearer token, if the proxy requires one
    CLI_BRIDGE_TEST_TIMEOUT    Per-request timeout in seconds (default 180)
    CLI_BRIDGE_TEST_MODEL      Model for basic checks (default Gemini 3.8 Flash)
    CLI_BRIDGE_TEST_THINKING_MODEL  Model for reasoning checks (default Claude Sonnet 4.6)
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

BASE_URL = os.environ.get("CLI_BRIDGE_TEST_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
API_KEY = os.environ.get("CLI_BRIDGE_API_KEY", "").strip()


def _timeout() -> float:
    return float(os.environ.get("CLI_BRIDGE_TEST_TIMEOUT", "180"))


def configure_local_bypass() -> None:
    """Avoid routing loopback requests through an environment HTTP proxy."""
    os.environ["no_proxy"] = "*"
    os.environ["NO_PROXY"] = "*"
    for key in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY"):
        os.environ.pop(key, None)


def _headers(extra: dict | None = None) -> dict:
    headers = dict(extra or {})
    if API_KEY:
        headers["Authorization"] = f"Bearer {API_KEY}"
    return headers


def _request(path: str, payload: dict | None = None, timeout: float | None = None):
    data = None
    headers = _headers()
    method = "GET"
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
        method = "POST"
    request = urllib.request.Request(
        f"{BASE_URL}{path}",
        data=data,
        headers=headers,
        method=method,
    )
    return urllib.request.urlopen(request, timeout=timeout or _timeout())


def test_health() -> None:
    with _request("/health", timeout=10) as response:
        payload = json.loads(response.read().decode("utf-8"))
    assert payload.get("status") == "ok", payload
    print("health: ok")


def test_models() -> None:
    with _request("/v1/models", timeout=10) as response:
        payload = json.loads(response.read().decode("utf-8"))
    model_ids = [entry.get("id") for entry in payload.get("data", [])]
    assert "Gemini 3.8 Flash" in model_ids, model_ids
    print(f"models: {len(model_ids)} available")


def test_chat(model: str, prompt: str, stream: bool) -> dict:
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": stream,
    }
    with _request("/v1/chat/completions", payload=payload) as response:
        if not stream:
            data = json.loads(response.read().decode("utf-8"))
            message = data["choices"][0]["message"]
            content = message.get("content", "")
            print(f"chat[{model}] non-stream: content={content[:80]!r}")
            return {"content": content, "reasoning": message.get("reasoning_content")}

        has_content = False
        has_reasoning = False
        done = False
        content_parts: list[str] = []
        for raw_line in response:
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line.startswith("data:"):
                continue
            data_str = line[5:].strip()
            if data_str == "[DONE]":
                done = True
                continue
            try:
                chunk = json.loads(data_str)
            except json.JSONDecodeError:
                print(f"skipping unparsable SSE line: {line[:120]!r}")
                continue
            delta = chunk["choices"][0].get("delta", {})
            if "reasoning_content" in delta:
                has_reasoning = True
            if "content" in delta:
                has_content = True
                content_parts.append(delta["content"])
        assert done, "stream did not terminate with [DONE]"
        content = "".join(content_parts)
        print(f"chat[{model}] stream: reasoning={has_reasoning} content={content[:80]!r}")
        return {"content": content, "reasoning": has_reasoning, "has_content": has_content}


def main() -> int:
    configure_local_bypass()
    try:
        test_health()
        test_models()
    except (urllib.error.URLError, OSError) as exc:
        print(f"Cannot reach the API proxy at {BASE_URL}: {exc}", file=sys.stderr)
        print(
            "Start it first with `cli-bridge-api` and make sure the external "
            "`agy` CLI is installed and signed in.",
            file=sys.stderr,
        )
        return 1

    model = os.environ.get("CLI_BRIDGE_TEST_MODEL", "Gemini 3.8 Flash")
    thinking_model = os.environ.get("CLI_BRIDGE_TEST_THINKING_MODEL", "Claude Sonnet 4.6")

    try:
        test_chat(model, "Say hello in exactly three words.", stream=False)
        test_chat(model, "Say hello in exactly three words.", stream=True)
        test_chat(thinking_model, "Why is the sky blue? Answer briefly.", stream=True)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        print(f"HTTP {exc.code} from proxy: {body[:1000]}", file=sys.stderr)
        return 1
    except (urllib.error.URLError, OSError, AssertionError) as exc:
        print(f"Live proxy test failed: {exc}", file=sys.stderr)
        return 1

    print("All live proxy checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
