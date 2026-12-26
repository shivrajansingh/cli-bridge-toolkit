"""Environment-driven configuration for CLI Bridge Toolkit.

All settings are read lazily from ``CLI_BRIDGE_*`` environment variables so
tests and long-running processes can adjust them without re-importing.
"""

from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "CLI Bridge Toolkit"
ENV_PREFIX = "CLI_BRIDGE_"
DEFAULT_DATA_DIR_NAME = ".cli-bridge-toolkit"
DEFAULT_AGY_BIN = "agy"
DEFAULT_PRINT_TIMEOUT = "30m"
DEFAULT_AGY_TIMEOUT_SECONDS = 1830.0

_TRUTHY = {"1", "true", "yes", "on"}


def _env(name: str) -> str:
    return os.environ.get(f"{ENV_PREFIX}{name}", "").strip()


def _env_int(name: str, default: int) -> int:
    raw = _env(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{ENV_PREFIX}{name} must be an integer, got {raw!r}") from exc


def _env_float(name: str, default: float) -> float:
    raw = _env(name)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ValueError(f"{ENV_PREFIX}{name} must be a number, got {raw!r}") from exc


def _env_bool(name: str, default: bool = False) -> bool:
    raw = _env(name)
    if not raw:
        return default
    return raw.lower() in _TRUTHY


def _env_path(name: str) -> Path | None:
    raw = _env(name)
    if not raw:
        return None
    return Path(os.path.expanduser(raw))


def get_agy_bin() -> str:
    """Executable name or path for the external Google Antigravity CLI."""
    return _env("AGY_BIN") or DEFAULT_AGY_BIN


def get_print_timeout() -> str:
    """Value passed to ``agy --print-timeout`` (Go duration, e.g. ``30m``)."""
    return _env("PRINT_TIMEOUT") or DEFAULT_PRINT_TIMEOUT


def get_agy_timeout() -> float:
    """Hard wall-clock limit in seconds for a single ``agy`` invocation."""
    value = _env_float("AGY_TIMEOUT", DEFAULT_AGY_TIMEOUT_SECONDS)
    if value <= 0:
        raise ValueError(f"{ENV_PREFIX}AGY_TIMEOUT must be greater than zero")
    return value


def get_skip_permissions() -> bool:
    """Whether to pass ``--dangerously-skip-permissions`` to ``agy``."""
    return _env_bool("SKIP_PERMISSIONS", default=False)


def get_data_dir() -> Path:
    """Directory for session mappings and temporary run logs."""
    override = _env_path("DATA_DIR")
    if override is not None:
        return override
    return Path.home() / DEFAULT_DATA_DIR_NAME


def get_debug_dir() -> Path | None:
    """Optional directory for diagnostic logs (disabled when unset)."""
    return _env_path("DEBUG_DIR")


def get_conversations_dir() -> Path:
    """Directory where the external ``agy`` CLI stores conversation databases."""
    override = _env_path("AGY_CONVERSATIONS_DIR")
    if override is not None:
        return override
    return Path.home() / ".gemini" / "antigravity-cli" / "conversations"


def get_api_host() -> str:
    return _env("API_HOST") or "127.0.0.1"


def get_api_port() -> int:
    port = _env_int("API_PORT", 8000)
    if not 1 <= port <= 65535:
        raise ValueError(f"{ENV_PREFIX}API_PORT must be between 1 and 65535")
    return port


def get_api_key() -> str | None:
    """Optional shared secret required as ``Authorization: Bearer <key>``."""
    return os.environ.get(f"{ENV_PREFIX}API_KEY") or None


def get_max_concurrent() -> int:
    value = _env_int("MAX_CONCURRENT", 3)
    if value < 1:
        raise ValueError(f"{ENV_PREFIX}MAX_CONCURRENT must be at least 1")
    return value


def get_empty_output_retries() -> int:
    value = _env_int("EMPTY_OUTPUT_RETRIES", 2)
    if value < 0:
        raise ValueError(f"{ENV_PREFIX}EMPTY_OUTPUT_RETRIES cannot be negative")
    return value


def get_retry_delay() -> float:
    value = _env_float("RETRY_DELAY", 3.0)
    if value < 0:
        raise ValueError(f"{ENV_PREFIX}RETRY_DELAY cannot be negative")
    return value


def is_loopback_host(host: str) -> bool:
    normalized = (host or "").strip().lower().strip("[]")
    if normalized in {"localhost", "::1"}:
        return True
    return normalized.startswith("127.")


def validate_bind_security(host: str, api_key: str | None) -> None:
    """Refuse to expose the unauthenticated proxy on a non-loopback address."""
    if api_key:
        return
    if is_loopback_host(host):
        return
    raise ValueError(
        f"Refusing to bind to non-loopback host {host!r} without "
        f"{ENV_PREFIX}API_KEY set. Use {ENV_PREFIX}API_HOST=127.0.0.1 or "
        f"configure an API key."
    )
