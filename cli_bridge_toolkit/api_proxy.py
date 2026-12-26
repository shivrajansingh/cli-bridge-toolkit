"""OpenAI-compatible local API proxy for the Google Antigravity CLI (``agy``)."""

from __future__ import annotations

import asyncio
import hmac
import json
import os
import time
import uuid
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from . import config
from .backend import build_agy_command, extract_failure_reason
from .parsing import ThinkingParser

THINKING_INSTRUCTION = (
    "\n\n[Please output your detailed thinking/reasoning process wrapped in "
    "<think>...</think> tags first, and then provide your final answer.]"
)

MODELS: list[str] = [
    "Gemini 3.8 Flash",
    "Gemini 3.7 Flash",
    "Gemini 3.6 Flash",
    "Gemini 3.1 Pro",
    "Claude Sonnet 4.6",
    "Claude Opus 4.6",
    "GPT-OSS 120B",
]


def api_log(message: str) -> None:
    """Log operational metadata only; never log prompts, bodies, or keys."""
    print(f"[{config.APP_NAME}] {message}", flush=True)


class ChatMessage(BaseModel):
    role: str
    content: str | list[dict[str, Any]]


class ChatCompletionRequest(BaseModel):
    model: str = Field(min_length=1)
    messages: list[ChatMessage] = Field(min_length=1)
    stream: bool | None = False
    temperature: float | None = None
    reasoning_effort: str | None = None
    session_id: str | None = None

    model_config = ConfigDict(extra="allow")


app = FastAPI(title=f"{config.APP_NAME} API", version="0.2.0")

_semaphore: asyncio.Semaphore | None = None
_semaphore_loop: asyncio.AbstractEventLoop | None = None


def get_semaphore() -> asyncio.Semaphore:
    """Return a concurrency limiter bound to the current event loop."""
    global _semaphore, _semaphore_loop
    loop = asyncio.get_running_loop()
    if _semaphore is None or _semaphore_loop is not loop:
        _semaphore = asyncio.Semaphore(config.get_max_concurrent())
        _semaphore_loop = loop
    return _semaphore


def require_api_key(authorization: str | None = Header(default=None)) -> None:
    expected = config.get_api_key()
    if not expected:
        return
    scheme, _, token = (authorization or "").partition(" ")
    if (
        scheme.lower() != "bearer"
        or not token.strip()
        or not hmac.compare_digest(token.strip().encode("utf-8"), expected.encode("utf-8"))
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing API key",
            headers={"WWW-Authenticate": "Bearer"},
        )


# ---------------------------------------------------------------------------
# Prompt and model mapping
# ---------------------------------------------------------------------------


def message_text(message: ChatMessage) -> str:
    if isinstance(message.content, str):
        return message.content
    parts: list[str] = []
    for part in message.content:
        if isinstance(part, dict) and part.get("type") == "text":
            text = part.get("text", "")
            if isinstance(text, str) and text:
                parts.append(text)
    return "\n".join(parts)


def build_prompt(
    messages: Sequence[ChatMessage],
    *,
    only_last_user: bool = False,
) -> str:
    """Build the prompt sent to ``agy`` from OpenAI-style chat messages.

    When a conversation is already being continued on the ``agy`` side only the
    newest user message is needed. Otherwise a multi-message request is rendered
    with role labels so stateless clients keep their context.
    """
    if only_last_user:
        for message in reversed(messages):
            if message.role == "user":
                return message_text(message)

    if len(messages) == 1:
        return message_text(messages[0])

    rendered: list[str] = []
    for message in messages:
        text = message_text(message)
        if not text:
            continue
        label = message.role.strip().capitalize() or "User"
        rendered.append(f"{label}: {text}")
    return "\n\n".join(rendered)


def map_model_name(model_name: str, reasoning_effort: str | None) -> str:
    name = (model_name or "").strip()
    lowered = name.lower()
    effort = (reasoning_effort or "").strip().lower()

    # Gemini 3.1 Pro mapping
    if "gemini 3.1 pro" in lowered or "gemini-3.1-pro" in lowered:
        if effort in ("high", "xhigh"):
            return "Gemini 3.1 Pro (High)"
        return "Gemini 3.1 Pro (Low)"

    # Gemini 3.6/3.7/3.8 Flash mapping (3.5 retired; bare "gemini flash" -> 3.8)
    for ver in ("3.8", "3.7", "3.6"):
        if f"gemini {ver} flash" in lowered or f"gemini-{ver}-flash" in lowered:
            if effort in ("high", "xhigh"):
                return f"Gemini {ver} Flash (High)"
            if effort in ("low", "minimal"):
                return f"Gemini {ver} Flash (Low)"
            return f"Gemini {ver} Flash (Medium)"
    if "gemini flash" in lowered or "gemini-flash" in lowered:
        if effort in ("high", "xhigh"):
            return "Gemini 3.8 Flash (High)"
        if effort in ("low", "minimal"):
            return "Gemini 3.8 Flash (Low)"
        return "Gemini 3.8 Flash (Medium)"

    # Claude Sonnet 4.6 mapping
    if "claude sonnet 4.6" in lowered or "claude-sonnet-4.6" in lowered:
        return "Claude Sonnet 4.6 (Thinking)"

    # Claude Opus 4.6 mapping
    if "claude opus 4.6" in lowered or "claude-opus-4.6" in lowered:
        return "Claude Opus 4.6 (Thinking)"

    # GPT-OSS 120B mapping
    if "gpt-oss 120b" in lowered or "gpt-oss-120b" in lowered:
        return "GPT-OSS 120B (Medium)"

    return name


def should_request_thinking(
    model_name: str,
    mapped_model: str,
    reasoning_effort: str | None,
) -> bool:
    if "thinking" in (model_name or "").lower() or "thinking" in mapped_model.lower():
        return True
    if (reasoning_effort or "").strip().lower() in ("high", "xhigh"):
        return True
    return "high" in mapped_model.lower()


# ---------------------------------------------------------------------------
# Session mapping and conversation detection
# ---------------------------------------------------------------------------


def session_file() -> Path:
    return config.get_data_dir() / "sessions.json"


def run_log_dir() -> Path:
    return config.get_data_dir() / "run-logs"


def get_agy_conv_id(session_id: str) -> str | None:
    path = session_file()
    if not path.exists():
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        value = data.get(session_id) if isinstance(data, dict) else None
        return value if isinstance(value, str) and value else None
    except (OSError, ValueError) as exc:
        api_log(f"could not read session store: {exc}")
        return None


def save_session_mapping(session_id: str, agy_conv_id: str) -> None:
    path = session_file()
    data: dict[str, Any] = {}
    if path.exists():
        try:
            with open(path, encoding="utf-8") as handle:
                loaded = json.load(handle)
            if isinstance(loaded, dict):
                data = loaded
        except (OSError, ValueError) as exc:
            api_log(f"could not read session store before save: {exc}")
    data[session_id] = agy_conv_id
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
    except OSError as exc:
        api_log(f"could not write session store: {exc}")


def get_db_files() -> set:
    db_dir = config.get_conversations_dir()
    if not db_dir.exists():
        return set()
    return {str(path) for path in db_dir.glob("*.db")}


def detect_and_save_session(
    session_id: str | None,
    before_files: set,
    started_at: float,
) -> None:
    if not session_id:
        return

    new_files = get_db_files() - before_files
    agy_conv_id: str | None = None
    if new_files:
        newest = max(new_files, key=_mtime_or_zero)
        agy_conv_id = Path(newest).stem
        api_log(f"detected new agy conversation {agy_conv_id!r}")
    else:
        # Fallback: only consider databases touched during this request so a
        # concurrent request's conversation is not mapped to this session.
        db_dir = config.get_conversations_dir()
        if db_dir.exists():
            touched = [
                path for path in db_dir.glob("*.db") if _mtime_or_zero(str(path)) >= started_at - 1
            ]
            if touched:
                newest = max(touched, key=lambda p: _mtime_or_zero(str(p)))
                agy_conv_id = newest.stem
                api_log(f"re-detected agy conversation {agy_conv_id!r}")

    if agy_conv_id:
        save_session_mapping(session_id, agy_conv_id)


def _mtime_or_zero(path: str) -> float:
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def make_run_log_path(chunk_id: str, attempt: int) -> str:
    directory = run_log_dir()
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return str(directory / f"{chunk_id}-a{attempt}.log")


def cleanup_run_log(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# OpenAI-compatible response helpers
# ---------------------------------------------------------------------------


def make_chunk(
    chunk_id: str,
    model_name: str,
    delta: dict[str, Any],
    finish_reason: str | None = None,
) -> str:
    chunk = {
        "id": chunk_id,
        "object": "chat.completion.chunk",
        "created": int(time.time()),
        "model": model_name,
        "choices": [
            {
                "index": 0,
                "delta": delta,
                "finish_reason": finish_reason,
            }
        ],
    }
    return f"data: {json.dumps(chunk)}\n\n"


def _error_chunks(chunk_id: str, model_name: str, message: str) -> list[str]:
    return [
        make_chunk(chunk_id, model_name, {"content": message}, "stop"),
        "data: [DONE]\n\n",
    ]


async def _collect_stderr(
    stream: asyncio.StreamReader,
    lines: list[str],
    debug_path: str | None,
) -> None:
    try:
        while True:
            raw = await stream.readline()
            if not raw:
                break
            decoded = raw.decode("utf-8", errors="replace")
            lines.append(decoded)
            if debug_path:
                try:
                    with open(debug_path, "a", encoding="utf-8") as handle:
                        handle.write(decoded)
                except OSError:
                    pass
    except asyncio.CancelledError:
        raise
    except Exception:
        pass


def _debug_stderr_path() -> str | None:
    debug_dir = config.get_debug_dir()
    if debug_dir is None:
        return None
    try:
        debug_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    return str(debug_dir / "agy-stderr.log")


def _spawn_kwargs() -> dict[str, Any]:
    return {
        "stdout": asyncio.subprocess.PIPE,
        "stderr": asyncio.subprocess.PIPE,
        "stdin": asyncio.subprocess.DEVNULL,
        "env": os.environ.copy(),
    }


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/models", dependencies=[Depends(require_api_key)])
async def list_models() -> dict[str, Any]:
    return {
        "object": "list",
        "data": [
            {
                "id": model,
                "object": "model",
                "created": 1717800000,
                "owned_by": "antigravity",
            }
            for model in MODELS
        ],
    }


@app.post("/v1/chat/completions", dependencies=[Depends(require_api_key)])
async def chat_completions(request: ChatCompletionRequest) -> Any:
    session_id = (request.session_id or "").strip() or None
    conversation_id = get_agy_conv_id(session_id) if session_id else None

    prompt = build_prompt(request.messages, only_last_user=bool(conversation_id))
    if not prompt.strip():
        raise HTTPException(status_code=400, detail="No text content found in messages.")

    mapped_model = map_model_name(request.model, request.reasoning_effort)
    if should_request_thinking(request.model, mapped_model, request.reasoning_effort):
        prompt += THINKING_INSTRUCTION

    api_log(
        f"request model={request.model!r} -> {mapped_model!r} "
        f"stream={bool(request.stream)} continued={bool(conversation_id)}"
    )

    common = {
        "prompt": prompt,
        "model_name": request.model,
        "mapped_model": mapped_model,
        "session_id": session_id,
        "conversation_id": conversation_id,
    }

    if request.stream:
        return StreamingResponse(
            _stream_response(**common),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )
    return await _non_stream_response(**common)


async def _stream_response(
    *,
    prompt: str,
    model_name: str,
    mapped_model: str,
    session_id: str | None,
    conversation_id: str | None,
) -> AsyncIterator[str]:
    chunk_id = f"chatcmpl-{uuid.uuid4().hex[:24]}"
    parser = ThinkingParser()
    retries = config.get_empty_output_retries()
    delay = config.get_retry_delay()
    timeout = config.get_agy_timeout()
    debug_path = _debug_stderr_path()
    before_files = get_db_files()
    started_at = time.time()
    last_return_code = 0
    last_stderr = ""

    for attempt in range(retries + 1):
        emitted = False
        run_log = make_run_log_path(chunk_id, attempt)
        cmd = build_agy_command(
            prompt,
            model=mapped_model,
            conversation=conversation_id,
            log_path=run_log,
        )
        stderr_lines: list[str] = []
        timed_out = False
        read_error: str | None = None
        process: asyncio.subprocess.Process | None = None
        stderr_task: asyncio.Task | None = None
        return_code = 0

        async with get_semaphore():
            try:
                process = await asyncio.create_subprocess_exec(*cmd, **_spawn_kwargs())
            except OSError as exc:
                cleanup_run_log(run_log)
                api_log(f"failed to start agy: {exc}")
                message = (
                    "[CLI Bridge error: failed to start the Antigravity CLI "
                    f"({config.get_agy_bin()}): {exc}]"
                )
                for item in _error_chunks(chunk_id, model_name, message):
                    yield item
                return

            stderr_task = asyncio.create_task(
                _collect_stderr(process.stderr, stderr_lines, debug_path)
            )
            try:
                deadline = time.monotonic() + timeout
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise asyncio.TimeoutError
                    data_chunk = await asyncio.wait_for(
                        process.stdout.read(1024), timeout=remaining
                    )
                    if not data_chunk:
                        break
                    emitted = True
                    decoded_text = data_chunk.decode("utf-8", errors="replace")
                    for block_type, text in parser.feed(decoded_text):
                        delta = (
                            {"reasoning_content": text}
                            if block_type == "thinking"
                            else {"content": text}
                        )
                        yield make_chunk(chunk_id, model_name, delta)

                remaining = max(deadline - time.monotonic(), 1.0)
                return_code = await asyncio.wait_for(process.wait(), timeout=remaining)
            except asyncio.TimeoutError:
                timed_out = True
                if process.returncode is None:
                    process.kill()
                return_code = await process.wait()
            except Exception as exc:
                read_error = str(exc)
                if process.returncode is None:
                    process.kill()
                return_code = await process.wait()
            finally:
                if process.returncode is None:
                    process.kill()
                    try:
                        await process.wait()
                    except Exception:
                        pass
                if stderr_task is not None:
                    try:
                        await asyncio.wait_for(stderr_task, timeout=2.0)
                    except Exception:
                        stderr_task.cancel()
                if emitted or (process.returncode is not None and process.returncode < 0):
                    cleanup_run_log(run_log)

        last_return_code = return_code
        last_stderr = "".join(stderr_lines)

        if emitted:
            cleanup_run_log(run_log)
            for block_type, text in parser.flush():
                delta = (
                    {"reasoning_content": text} if block_type == "thinking" else {"content": text}
                )
                yield make_chunk(chunk_id, model_name, delta)
            detect_and_save_session(session_id, before_files, started_at)

            if timed_out:
                note = (
                    f"\n\n[CLI Bridge warning: Antigravity CLI exceeded the "
                    f"{timeout:g}s timeout and was stopped.]"
                )
                yield make_chunk(chunk_id, model_name, {"content": note}, "stop")
            elif read_error:
                note = (
                    "\n\n[CLI Bridge warning: error while reading Antigravity CLI "
                    f"output: {read_error}]"
                )
                yield make_chunk(chunk_id, model_name, {"content": note}, "stop")
            elif return_code != 0:
                detail = last_stderr.strip()[:1000] or "no stderr output"
                note = f"\n\n[Antigravity CLI error (exit code {return_code}): {detail}]"
                yield make_chunk(chunk_id, model_name, {"content": note}, "stop")
            else:
                yield make_chunk(chunk_id, model_name, {}, "stop")
            yield "data: [DONE]\n\n"
            return

        reason, retryable = extract_failure_reason(run_log)
        cleanup_run_log(run_log)
        api_log(
            f"agy returned empty output (attempt {attempt + 1}/{retries + 1}, "
            f"exit={return_code}, timed_out={timed_out}, reason={'yes' if reason else 'no'})"
        )
        if timed_out:
            message = (
                f"[CLI Bridge error: Antigravity CLI timed out after {timeout:g}s "
                "without producing output.]"
            )
            for item in _error_chunks(chunk_id, model_name, message):
                yield item
            return
        if reason and not retryable:
            for item in _error_chunks(chunk_id, model_name, f"[CLI Bridge error: {reason}]"):
                yield item
            return
        if attempt < retries:
            await asyncio.sleep(delay)

    detail = f"exit code {last_return_code}"
    if last_stderr.strip():
        detail += f", stderr: {last_stderr.strip()[:500]}"
    message = (
        "[CLI Bridge error: Antigravity CLI returned empty output after "
        f"{retries + 1} attempts ({detail})]"
    )
    for item in _error_chunks(chunk_id, model_name, message):
        yield item


async def _non_stream_response(
    *,
    prompt: str,
    model_name: str,
    mapped_model: str,
    session_id: str | None,
    conversation_id: str | None,
) -> dict[str, Any]:
    retries = config.get_empty_output_retries()
    delay = config.get_retry_delay()
    timeout = config.get_agy_timeout()
    before_files = get_db_files()
    started_at = time.time()
    last_return_code = 0
    last_stderr = ""
    response_text = ""

    for attempt in range(retries + 1):
        run_log = make_run_log_path(f"chatcmpl-{uuid.uuid4().hex[:24]}", attempt)
        cmd = build_agy_command(
            prompt,
            model=mapped_model,
            conversation=conversation_id,
            log_path=run_log,
        )
        async with get_semaphore():
            try:
                process = await asyncio.create_subprocess_exec(*cmd, **_spawn_kwargs())
            except OSError as exc:
                cleanup_run_log(run_log)
                api_log(f"failed to start agy: {exc}")
                raise HTTPException(
                    status_code=503,
                    detail=(f"Failed to start the Antigravity CLI ({config.get_agy_bin()}): {exc}"),
                ) from exc

            try:
                stdout_bytes, stderr_bytes = await asyncio.wait_for(
                    process.communicate(), timeout=timeout
                )
            except asyncio.TimeoutError as exc:
                if process.returncode is None:
                    process.kill()
                try:
                    await process.wait()
                except Exception:
                    pass
                cleanup_run_log(run_log)
                raise HTTPException(
                    status_code=504,
                    detail=f"Antigravity CLI timed out after {timeout:g}s",
                ) from exc
            except Exception:
                if process.returncode is None:
                    process.kill()
                    try:
                        await process.wait()
                    except Exception:
                        pass
                cleanup_run_log(run_log)
                raise

        last_return_code = process.returncode if process.returncode is not None else -1
        last_stderr = stderr_bytes.decode("utf-8", errors="replace")

        if last_return_code != 0:
            reason, _ = extract_failure_reason(run_log)
            cleanup_run_log(run_log)
            detail = last_stderr.strip()[:1000] or reason or "no error output"
            raise HTTPException(
                status_code=502,
                detail=f"Antigravity CLI failed (exit code {last_return_code}): {detail}",
            )

        response_text = stdout_bytes.decode("utf-8", errors="replace")
        if response_text.strip():
            cleanup_run_log(run_log)
            break

        reason, retryable = extract_failure_reason(run_log)
        cleanup_run_log(run_log)
        api_log(
            f"agy returned empty output (attempt {attempt + 1}/{retries + 1}, "
            f"reason={'yes' if reason else 'no'})"
        )
        if reason and not retryable:
            raise HTTPException(status_code=502, detail=f"Antigravity CLI: {reason}")
        if attempt < retries:
            await asyncio.sleep(delay)

    if not response_text.strip():
        detail = f"exit code {last_return_code}"
        if last_stderr.strip():
            detail += f", stderr: {last_stderr.strip()[:500]}"
        raise HTTPException(
            status_code=502,
            detail=(
                f"Antigravity CLI returned empty output after {retries + 1} attempts ({detail})"
            ),
        )

    detect_and_save_session(session_id, before_files, started_at)

    parser = ThinkingParser()
    parsed_parts = parser.feed(response_text) + parser.flush()
    thinking_text = "".join(text for kind, text in parsed_parts if kind == "thinking")
    content_text = "".join(text for kind, text in parsed_parts if kind == "content")

    message_dict: dict[str, Any] = {"role": "assistant", "content": content_text}
    if thinking_text:
        message_dict["reasoning_content"] = thinking_text

    now = int(time.time())
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex[:24]}",
        "object": "chat.completion",
        "created": now,
        "model": model_name,
        "choices": [
            {
                "index": 0,
                "message": message_dict,
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
        },
    }


def main() -> None:
    import uvicorn
    from dotenv import load_dotenv

    load_dotenv()
    try:
        host = config.get_api_host()
        port = config.get_api_port()
        api_key = config.get_api_key()
        config.validate_bind_security(host, api_key)
    except ValueError as exc:
        raise SystemExit(f"Error: {exc}") from None

    auth_state = "enabled" if api_key else "disabled (loopback only)"
    api_log(f"listening on http://{host}:{port}; authentication: {auth_state}")
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    main()
