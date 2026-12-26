#!/usr/bin/env python3
"""Stdin-safe wrapper around the external Google Antigravity CLI (``agy``).

In an interactive terminal it hands control directly to the real binary. When
stdin is not a TTY (agents, IDEs, background jobs, MCP hosts), stdin is
redirected to the null device so the CLI cannot hang waiting for input.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

ENV_REAL_AGY = "CLI_BRIDGE_REAL_AGY"
ORIGINAL_BINARY_NAME = "agy.original"


def candidate_real_binaries() -> list[str]:
    """Return search locations for the wrapped binary, in priority order."""
    candidates: list[str] = []

    invoked = sys.argv[0] if sys.argv else ""
    if invoked and invoked not in ("-m", "-c"):
        invoked_dir = os.path.dirname(os.path.abspath(invoked))
        if invoked_dir:
            candidates.append(os.path.join(invoked_dir, ORIGINAL_BINARY_NAME))

    candidates.append(
        os.path.join(os.path.dirname(os.path.realpath(__file__)), ORIGINAL_BINARY_NAME)
    )

    which_original = shutil.which(ORIGINAL_BINARY_NAME)
    if which_original:
        candidates.append(which_original)

    candidates.append(os.path.expanduser(os.path.join("~", ".local", "bin", ORIGINAL_BINARY_NAME)))
    return candidates


def resolve_real_agy() -> str:
    """Resolve the path of the real ``agy`` binary that this wrapper launches."""
    override = os.environ.get(ENV_REAL_AGY, "").strip()
    if override:
        return os.path.expanduser(override)

    candidates = candidate_real_binaries()
    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            return candidate
    return candidates[-1]


def _exit_code(returncode: int) -> int:
    if returncode < 0:
        return 128 + abs(returncode)
    return returncode


def _report_missing(real_agy: str) -> None:
    print(
        "Error: original Antigravity CLI binary not found at "
        f"{real_agy}. Rename the real binary to {ORIGINAL_BINARY_NAME} next to "
        f"this wrapper, or set {ENV_REAL_AGY} to its path.",
        file=sys.stderr,
    )


def main(argv: list[str] | None = None) -> None:
    args = list(sys.argv[1:] if argv is None else argv)
    real_agy = resolve_real_agy()

    if not os.path.isfile(real_agy):
        _report_missing(real_agy)
        raise SystemExit(127)

    if sys.stdin.isatty():
        try:
            os.execv(real_agy, [real_agy, *args])
            return
        except FileNotFoundError:
            _report_missing(real_agy)
            raise SystemExit(127) from None
        except OSError as exc:
            print(f"Error: could not launch {real_agy}: {exc}", file=sys.stderr)
            raise SystemExit(126) from exc

    try:
        result = subprocess.run(
            [real_agy, *args],
            stdin=subprocess.DEVNULL,
            stdout=sys.stdout,
            stderr=sys.stderr,
            check=False,
        )
    except FileNotFoundError:
        _report_missing(real_agy)
        raise SystemExit(127) from None
    except OSError as exc:
        print(f"Error: could not launch {real_agy}: {exc}", file=sys.stderr)
        raise SystemExit(126) from exc

    raise SystemExit(_exit_code(result.returncode))


if __name__ == "__main__":
    main()
