"""Streaming parser that separates model reasoning from final answer text."""

from __future__ import annotations

import os
import time


class ThinkingParser:
    """Split streamed text into ``("thinking"|"content", text)`` chunks.

    Recognizes XML-like thinking tags as well as ``Thoughts:`` / ``Response:``
    markers, including when a tag is split across two stream chunks.
    """

    TAGS: tuple[tuple[str, bool], ...] = (
        ("<think>", True),
        ("</think>", False),
        ("<thinking>", True),
        ("</thinking>", False),
        ("<thought>", True),
        ("</thought>", False),
        ("Thoughts:", True),
        ("Response:", False),
    )

    def __init__(self, debug_file: str | None = None):
        self.buffer = ""
        self.in_thinking = False
        self.debug_file = debug_file
        if self.debug_file:
            try:
                directory = os.path.dirname(self.debug_file)
                if directory:
                    os.makedirs(directory, exist_ok=True)
                with open(self.debug_file, "a", encoding="utf-8") as handle:
                    handle.write(f"\n--- NEW STREAM SESSION: {int(time.time())} ---\n")
            except OSError as exc:
                print(f"Error initializing parser debug file: {exc}", flush=True)

    def _debug(self, line: str) -> None:
        if not self.debug_file:
            return
        try:
            with open(self.debug_file, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError:
            pass

    def feed(self, text: str) -> list[tuple[str, str]]:
        self._debug(f"FEED CHUNK: {text!r}")

        self.buffer += text
        results: list[tuple[str, str]] = []

        while self.buffer:
            first_idx = -1
            found_tag = ""
            is_start = False

            for tag, start in self.TAGS:
                idx = self.buffer.find(tag)
                if idx != -1 and (first_idx == -1 or idx < first_idx):
                    first_idx = idx
                    found_tag = tag
                    is_start = start

            if first_idx != -1:
                pre_text = self.buffer[:first_idx]
                if pre_text:
                    results.append(("thinking" if self.in_thinking else "content", pre_text))

                self.in_thinking = is_start
                self.buffer = self.buffer[first_idx + len(found_tag) :]
                continue

            partial_len = 0
            for tag, _ in self.TAGS:
                for size in range(1, len(tag)):
                    if self.buffer.endswith(tag[:size]):
                        partial_len = max(partial_len, size)

            if partial_len:
                pre_text = self.buffer[:-partial_len]
                if pre_text:
                    results.append(("thinking" if self.in_thinking else "content", pre_text))
                self.buffer = self.buffer[-partial_len:]
            else:
                results.append(("thinking" if self.in_thinking else "content", self.buffer))
                self.buffer = ""
            break

        self._debug(f"PARSED RESULTS: {results!r}")
        return results

    def flush(self) -> list[tuple[str, str]]:
        """Emit any buffered text once the upstream stream has ended."""
        if not self.buffer:
            return []
        kind = "thinking" if self.in_thinking else "content"
        remaining = self.buffer
        self.buffer = ""
        return [(kind, remaining)]
