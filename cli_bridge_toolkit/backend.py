"""Shared helpers for invoking and interpreting the external Antigravity CLI."""

from __future__ import annotations

from . import config

# (substring in the per-run agy log, message for the client, retryable)
FATAL_LOG_PATTERNS: list[tuple[str, str, bool]] = [
    ("RESOURCE_EXHAUSTED", "Antigravity quota exhausted (RESOURCE_EXHAUSTED 429).", False),
    (
        "Failed to get OAuth token",
        "Antigravity login expired; run `agy` interactively once to sign in again.",
        False,
    ),
]


def build_agy_command(
    prompt: str,
    *,
    model: str = "",
    conversation: str | None = None,
    log_path: str | None = None,
    binary: str | None = None,
    skip_permissions: bool | None = None,
    print_timeout: str | None = None,
) -> list[str]:
    """Build the argument vector for a non-interactive ``agy --print`` run.

    The prompt is a single argv element and is never passed through a shell.
    """
    if skip_permissions is None:
        skip_permissions = config.get_skip_permissions()
    if print_timeout is None:
        print_timeout = config.get_print_timeout()

    cmd = [
        binary or config.get_agy_bin(),
        "--print",
        prompt,
        "--print-timeout",
        print_timeout,
    ]
    if skip_permissions:
        cmd.append("--dangerously-skip-permissions")
    if conversation:
        cmd += ["--conversation", conversation]
    if model and model.strip():
        cmd += ["--model", model.strip()]
    if log_path:
        cmd += ["--log-file", log_path]
    return cmd


def extract_failure_reason(log_path: str) -> tuple[str | None, bool]:
    """Parse a per-run ``agy`` log for the real failure reason.

    The external CLI can exit successfully with empty stdout on fatal errors
    such as quota exhaustion or an expired login. Returns
    ``(message or None, retryable)``.
    """
    try:
        with open(log_path, encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    except OSError:
        return None, True

    # The authoritative line carries the agent's terminal error.
    for line in text.splitlines():
        if "agent executor error:" in line:
            reason = line.split("agent executor error:", 1)[1].strip()
            retryable = "RESOURCE_EXHAUSTED" not in reason
            return reason, retryable

    for needle, message, retryable in FATAL_LOG_PATTERNS:
        if needle in text:
            return message, retryable
    return None, True
