# CLI Bridge Toolkit

Local bridges that expose the **Google Antigravity CLI** (`agy`) through OpenAI-compatible, MCP, and plain command-line interfaces. One Python package, four entry points, no hosted service required.

> This project is not affiliated with or endorsed by Google. "Google Antigravity" and `agy` refer to Google's external CLI, which you install and authenticate separately.

## Overview

CLI Bridge Toolkit wraps the external `agy` command so existing tools can talk to it without changing their integration:

| Entry point | Module | What it does |
| --- | --- | --- |
| `cli-bridge-api` | `cli_bridge_toolkit.api_proxy` | Local FastAPI server exposing `/v1/models` and `/v1/chat/completions` (OpenAI Chat Completions format, streaming and non-streaming). |
| `cli-bridge-mcp` | `cli_bridge_toolkit.mcp_server` | MCP server (stdio) exposing one tool, `ask_antigravity(prompt, model="")`. |
| `cli-bridge-wrap` | `cli_bridge_toolkit.wrapper` | Stdin-safe wrapper for the real `agy` binary: interactive terminals pass straight through, non-interactive calls get `stdin=/dev/null` so they cannot hang. |
| `cli-bridge` | `cli_bridge_toolkit.sdk_cli` | Thin Click CLI on top of the official `google-antigravity` Python SDK (`chat`, `ask`, `info`), using `GEMINI_API_KEY` instead of the external CLI login. |

## Features

- **OpenAI-compatible API proxy** with model-name mapping, `reasoning_effort` hints, optional thinking/reasoning capture, SSE streaming, and non-streaming responses.
- **MCP server** compatible with `mcp` 2.x (`MCPServer`) and 1.x (`FastMCP`), registered as the tool `ask_antigravity`.
- **Stdin-safe wrapper** that prevents background or agent-driven `agy` calls from blocking on standard input.
- **SDK-backed CLI** for quick interactive or one-shot prompts through the Python SDK.
- **Session continuation extension**: an optional `session_id` field on chat requests maps a client session to an `agy` conversation id stored under `~/.cli-bridge-toolkit/`.
- **Operational hardening**: loopback-only default bind, optional bearer-token authentication, no prompt or request-body logging, opt-in unattended permissions, per-call timeouts, bounded concurrency, and empty-output retries with clear upstream error messages.
- **Offline test suite**: unit and HTTP-level tests run without the external `agy` binary or network access.

## Tech stack

- Python 3.10+ (tested on Python 3.12)
- FastAPI, Pydantic v2, Uvicorn for the API proxy
- MCP Python SDK for the MCP server
- Click and python-dotenv for the CLI and `.env` loading
- `google-antigravity` SDK (optional at runtime, installed by default) for `cli-bridge`
- pytest, httpx, and Ruff for tests and linting

## Repository structure

```text
cli-bridge-toolkit/
├── cli_bridge_toolkit/
│   ├── __init__.py        # package version
│   ├── api_proxy.py       # FastAPI OpenAI-compatible proxy
│   ├── backend.py         # shared `agy` command builder and failure-log parser
│   ├── config.py          # environment-driven settings
│   ├── mcp_server.py      # MCP stdio server
│   ├── parsing.py         # streaming thinking/content parser
│   ├── sdk_cli.py         # Click CLI backed by google-antigravity
│   └── wrapper.py         # stdin-safe wrapper
├── examples/
│   ├── mcp_config.json
│   ├── sample_request.json
│   └── stream_request.json
├── tests/                 # pytest suite
├── .env.example
├── .gitattributes
├── .github/workflows/ci.yml
├── .gitignore
├── .vscode/settings.json
├── LICENSE
├── pyproject.toml
├── README.md
├── start_api.sh
└── test_proxy.py          # live smoke test against a running proxy
```

## Prerequisites

- Python 3.10 or newer with `pip` and `venv`.
- For `cli-bridge-api`, `cli-bridge-mcp`, and `cli-bridge-wrap`: the external Google Antigravity CLI (`agy`) installed, on `PATH` (or configured through `CLI_BRIDGE_AGY_BIN`), and signed in.
- For `cli-bridge chat` / `cli-bridge ask`: a `GEMINI_API_KEY`.
- The wrapper's passthrough workflow is written for POSIX shells (Linux, macOS, WSL). On Windows, use `CLI_BRIDGE_REAL_AGY` to point at the real binary.

## Installation

Clone the repository, create a virtual environment, and install in editable mode.

### macOS / Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
cp .env.example .env
chmod +x start_api.sh
```

### Windows (PowerShell)

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
Copy-Item .env.example .env
```

`.[dev]` adds pytest, httpx, and Ruff. Use `python -m pip install -e .` for runtime use only.

## Configuration

Settings come from environment variables. `cli-bridge-api`, `cli-bridge-mcp`, and `cli-bridge` load a `.env` file from the working directory via python-dotenv; `cli-bridge-wrap` reads only the process environment. Copy `.env.example` to `.env` and adjust values. Never commit `.env`.

| Variable | Default | Purpose / placeholder example |
| --- | --- | --- |
| `GEMINI_API_KEY` | unset | API key for the SDK-backed `cli-bridge` commands. Example: `your_gemini_api_key_here`. |
| `CLI_BRIDGE_API_HOST` | `127.0.0.1` | API bind address. Non-loopback hosts require `CLI_BRIDGE_API_KEY`. |
| `CLI_BRIDGE_API_PORT` | `8000` | API port. |
| `CLI_BRIDGE_API_KEY` | unset | Optional bearer token checked on `/v1/*`. Example: `replace_with_a_long_random_token`. |
| `CLI_BRIDGE_AGY_BIN` | `agy` | Executable name or path of the external Antigravity CLI. |
| `CLI_BRIDGE_PRINT_TIMEOUT` | `30m` | Value passed to `agy --print-timeout`. |
| `CLI_BRIDGE_AGY_TIMEOUT` | `1830` | Hard wall-clock limit in seconds for one `agy` invocation. |
| `CLI_BRIDGE_SKIP_PERMISSIONS` | `false` | Set `true` to pass `--dangerously-skip-permissions` to `agy`. |
| `CLI_BRIDGE_DATA_DIR` | `~/.cli-bridge-toolkit` | Session mappings and temporary per-run logs. |
| `CLI_BRIDGE_DEBUG_DIR` | unset | Optional directory for `agy-stderr.log`. Example: `~/.cli-bridge-toolkit/debug`. |
| `CLI_BRIDGE_AGY_CONVERSATIONS_DIR` | `~/.gemini/antigravity-cli/conversations` | Where the external CLI stores conversation `*.db` files. |
| `CLI_BRIDGE_MAX_CONCURRENT` | `3` | Maximum simultaneous `agy` processes. |
| `CLI_BRIDGE_EMPTY_OUTPUT_RETRIES` | `2` | Retries when `agy` exits successfully with empty output. |
| `CLI_BRIDGE_RETRY_DELAY` | `3` | Seconds between empty-output retries. |
| `CLI_BRIDGE_REAL_AGY` | unset | Wrapper only: path to the original `agy` binary. Example: `~/.local/bin/agy.original`. |

## Usage

### 1. OpenAI-compatible API proxy

Start the server (it binds to `127.0.0.1:8000` by default):

```bash
cli-bridge-api
# or, on macOS/Linux:
./start_api.sh
```

Check that it is up and send a request:

```bash
curl http://127.0.0.1:8000/health

curl http://127.0.0.1:8000/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d @examples/sample_request.json
```

With an API key configured (`CLI_BRIDGE_API_KEY`), add the header to every `/v1/*` request:

```bash
curl http://127.0.0.1:8000/v1/chat/completions \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer replace_with_a_long_random_token" \
  -d @examples/stream_request.json
```

`examples/stream_request.json` uses `"stream": true`, so the response is Server-Sent Events (`data: {...}` lines followed by `data: [DONE]`). Streaming chunks place reasoning text in `delta.reasoning_content` and answer text in `delta.content`; non-streaming responses use `message.reasoning_content` and `message.content`.

Point any OpenAI-compatible client at `http://127.0.0.1:8000/v1` and use one of the model names returned by `GET /v1/models`. The proxy accepts common aliases and maps them:

| Client model value | `agy --model` value |
| --- | --- |
| `gemini-3.1-pro` / `Gemini 3.1 Pro` | `Gemini 3.1 Pro (High)` for `reasoning_effort` of `high`/`xhigh`, otherwise `Gemini 3.1 Pro (Low)` |
| `gemini-3.8-flash`, `gemini-3.7-flash`, `gemini-3.6-flash` | `<version> Flash (High / Medium / Low)` from `reasoning_effort` |
| `gemini-flash` / `Gemini Flash` | `Gemini 3.8 Flash (High / Medium / Low)` |
| `Claude Sonnet 4.6` / `claude-sonnet-4.6` | `Claude Sonnet 4.6 (Thinking)` |
| `Claude Opus 4.6` / `claude-opus-4.6` | `Claude Opus 4.6 (Thinking)` |
| `GPT-OSS 120B` / `gpt-oss-120b` | `GPT-OSS 120B (Medium)` |
| anything else | passed through unchanged |

For a multi-message request, messages are rendered as `System: ...`, `User: ...`, `Assistant: ...` blocks so stateless OpenAI clients keep their history. Only text parts are read; image, audio, and other content parts are ignored. When a request continues an existing `agy` conversation (see below), only the newest user message is sent because `agy` already holds the earlier turns.

#### Optional session continuation

Add a top-level `session_id` string to a chat request. After the call, the proxy looks for a newly created conversation database in `CLI_BRIDGE_AGY_CONVERSATIONS_DIR`, stores the mapping in `<CLI_BRIDGE_DATA_DIR>/sessions.json`, and passes `--conversation <id>` on later requests that reuse the same `session_id`. See `examples/stream_request.json` for the field. This is an extension, not part of the OpenAI API.

#### Error behavior

| Status | Meaning |
| --- | --- |
| `400` | No text content could be extracted from `messages`. |
| `401` | `CLI_BRIDGE_API_KEY` is configured but the bearer token is missing or wrong. |
| `422` | Request schema validation failed (empty `messages`, blank `model`, and similar). |
| `502` | `agy` exited non-zero, returned empty output after retries, or reported a fatal error such as quota exhaustion. |
| `503` | The configured `agy` binary could not be started. |
| `504` | `agy` exceeded `CLI_BRIDGE_AGY_TIMEOUT` for a non-streaming request. |

Streaming requests always return `200` with SSE once accepted; upstream failures are reported as a final content chunk and `[DONE]`.

### 2. MCP server

Run `cli-bridge-mcp` from any MCP host that launches stdio servers. `examples/mcp_config.json` contains a ready-to-adapt block:

```json
{
  "mcpServers": {
    "cli-bridge-toolkit": {
      "command": "cli-bridge-mcp",
      "env": {
        "CLI_BRIDGE_AGY_BIN": "agy"
      }
    }
  }
}
```

The server registers one tool:

- `ask_antigravity(prompt: str, model: str = "") -> str` — runs `agy --print <prompt>` (plus `--model` when provided) and returns stdout. Non-zero exits, missing binaries, and timeouts are returned as descriptive error strings.

### 3. Stdin-safe wrapper

The wrapper protects interactive use of the real CLI while preventing hangs in background jobs. Rename the real binary and place a link to the wrapper earlier on `PATH` (POSIX example):

```bash
mv ~/.local/bin/agy ~/.local/bin/agy.original
ln -sf "$(command -v cli-bridge-wrap)" ~/.local/bin/agy
```

When stdin is a TTY, `cli-bridge-wrap` hands over with `execv`. Otherwise it runs the real binary with `stdin` redirected to the null device and exits with the same return code. If the original binary is somewhere else, set `CLI_BRIDGE_REAL_AGY` to its path. Resolution order:

1. `CLI_BRIDGE_REAL_AGY`, if set.
2. `agy.original` next to the invoked wrapper.
3. `agy.original` next to the package module.
4. `agy.original` on `PATH`.
5. `~/.local/bin/agy.original`.

### 4. SDK-backed CLI

These commands use `google-antigravity` and `GEMINI_API_KEY`, not the external `agy` login.

```bash
cli-bridge info
cli-bridge ask "Say hello in exactly three words."
cli-bridge ask "Why is the sky blue?" --model gemini-4-hydrogen --thoughts
cli-bridge chat --system-instructions "You are a concise assistant."
```

In `chat`, type `exit`, `quit`, or press Ctrl+D to leave. `--model` defaults to the SDK's default model; `info` reports only whether credentials are configured, never their values.

## Example and demo data

| File | Purpose |
| --- | --- |
| `examples/sample_request.json` | Non-streaming chat request with a system and user message. |
| `examples/stream_request.json` | Streaming request with a thinking model and a `session_id`. |
| `examples/mcp_config.json` | MCP host server block for `cli-bridge-mcp`. |

A quick local demo without a real `agy` installation is to run the test suite, which drives the API through a scripted fake backend and a small executable shim.

## Testing and linting

```bash
pytest
ruff check .
ruff format --check .
```

The offline suite covers configuration, argument construction, the thinking parser, HTTP streaming and non-streaming flows, retries, timeouts, authentication, session mapping, the wrapper, the MCP tool, and the SDK CLI with a fake SDK. It does not require `agy`, a Gemini key, or network access.

For a live check against a real signed-in `agy` installation, start the proxy in one terminal and run the smoke script in another:

```bash
cli-bridge-api
python test_proxy.py
```

`test_proxy.py` reads `CLI_BRIDGE_TEST_BASE_URL` (default `http://127.0.0.1:8000`), `CLI_BRIDGE_API_KEY` (if your server requires one), `CLI_BRIDGE_TEST_TIMEOUT`, `CLI_BRIDGE_TEST_MODEL`, and `CLI_BRIDGE_TEST_THINKING_MODEL`. It checks `/health`, `/v1/models`, a non-streaming completion, a streaming completion, and a thinking-model stream.

## Architecture notes

```text
OpenAI client ──HTTP──▶ FastAPI /v1/chat/completions
                           │  build prompt + map model
                           ▼
                  asyncio.create_subprocess_exec
                  agy --print <prompt> --print-timeout ...
                      [--model ...] [--conversation ...] [--log-file ...]
                           │ stdout                    │ stderr
                           ▼                           ▼
                  ThinkingParser (chunks)      captured in memory
                           │
                           ▼
             SSE chunks or aggregated JSON response
```

- **No shell**: prompts, model names, and conversation ids are passed as separate argv elements to `create_subprocess_exec`, so shell metacharacters have no special meaning.
- **External CLI contract**: the proxy and MCP tool invoke `agy --print <prompt> --print-timeout <duration>`, with optional `--model`, `--conversation`, `--log-file`, and `--dangerously-skip-permissions`. If a future `agy` release changes these flags, update `cli_bridge_toolkit/backend.py` and re-run the live smoke test.
- **Thinking parser**: `cli_bridge_toolkit/parsing.py` recognizes XML-style thinking tags such as `<think>` / `</think>`, `<thinking>` / `</thinking>`, `<thought>` / `</thought>`, and the markers `Thoughts:` / `Response:`. Tags split across stream chunks are buffered safely. When a request appears to target a thinking-capable model, the proxy appends a short instruction to the prompt asking for reasoning wrapped in thinking tags.
- **Empty-output handling**: the external CLI can exit with status 0 and empty stdout on quota or authentication failures. Each run gets a temporary `--log-file` under `<data dir>/run-logs/`; the proxy inspects it for an `agent executor error:` line or known fatal patterns, deletes the file, and either reports a non-retryable error immediately or retries transient empty outputs up to `CLI_BRIDGE_EMPTY_OUTPUT_RETRIES` times.
- **Concurrency**: a per-event-loop semaphore limits in-flight `agy` processes to `CLI_BRIDGE_MAX_CONCURRENT`.
- **Security posture**: the server binds to loopback by default and the `cli-bridge-api` launcher refuses to start on a non-loopback address unless `CLI_BRIDGE_API_KEY` is set. When set, `/v1/*` requires `Authorization: Bearer <token>` using constant-time comparison; `/health` stays open. Launching Uvicorn directly against `cli_bridge_toolkit.api_proxy:app` bypasses that bind check, so set an API key yourself if you do. Requests, prompts, headers, and API keys are not written to logs. Debug stderr logging exists only when `CLI_BRIDGE_DEBUG_DIR` is explicitly set, and thinking-parser debug output is not enabled by the server.
- **Unattended permissions are opt-in**: `--dangerously-skip-permissions` is never added unless `CLI_BRIDGE_SKIP_PERMISSIONS=true`. The agent can still run tools permitted by its own default policy; keep the proxy loopback-only and trusted.

## Limitations

- **Live upstream behavior is environment-dependent**: automated verification in this repository uses fakes; the real `agy` binary and SDK model calls were not exercised against a live account here. Run `python test_proxy.py` and `cli-bridge ask` after installing to confirm compatibility with your `agy` version.
- **Chat Completions subset**: no tool/function calling, vision/audio input, logprobs, stop sequences, or real token usage; `usage` fields are zero.
- **Model list is static**: `GET /v1/models` returns a fixed list and does not query the external CLI.
- **Session detection is heuristic**: conversation ids are inferred by watching for new or recently modified `*.db` files in the external CLI's conversations directory. Concurrent first-time requests with different `session_id` values can be ambiguous, and same-session requests are not serialized.
- **Session store is local JSON**: `sessions.json` has no locking across multiple proxy processes.
- **No TLS or multi-user auth**: the API key is a single shared bearer token intended for local or trusted-network use behind your own reverse proxy if remote access is needed.
- **Thinking markers are literal**: text containing `Thoughts:` or a thinking tag inside normal answer content may be classified as reasoning.
- **Wrapper scope**: interactive passthrough via `execv` is POSIX-oriented; on Windows, use `CLI_BRIDGE_REAL_AGY` and expect terminal semantics to follow Python's `os.execv` behavior on that platform.
- **SDK CLI is intentionally thin**: streaming output only, no session persistence beyond the SDK's defaults, and tracebacks from SDK calls are shown as short error messages.

## License and attribution

Released under the [MIT License](LICENSE).

Google Antigravity, the Antigravity CLI (`agy`), the `google-antigravity` Python SDK, Gemini, Claude, and GPT-OSS are products of their respective owners and are referenced here only to describe interoperability. This project is independent and unaffiliated with those vendors. Key dependencies include FastAPI, Uvicorn, Pydantic, the MCP Python SDK, Click, python-dotenv, and google-antigravity; see each package for its license.
