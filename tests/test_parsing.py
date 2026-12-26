"""Unit tests for the streaming thinking parser."""

from __future__ import annotations

from cli_bridge_toolkit.parsing import ThinkingParser

LT = chr(60)
GT = chr(62)
THINK_OPEN = LT + "think" + GT
THINK_CLOSE = LT + "/think" + GT
THINKING_OPEN = LT + "thinking" + GT
THINKING_CLOSE = LT + "/thinking" + GT
THOUGHT_OPEN = LT + "thought" + GT
THOUGHT_CLOSE = LT + "/thought" + GT


def test_plain_content():
    parser = ThinkingParser()
    assert parser.feed("Hello there") == [("content", "Hello there")]
    assert parser.flush() == []


def test_feed_empty_string():
    parser = ThinkingParser()
    assert parser.feed("") == []
    assert parser.flush() == []


def test_think_tags():
    parser = ThinkingParser()
    text = THINK_OPEN + "reasoning" + THINK_CLOSE + "answer"
    assert parser.feed(text) == [("thinking", "reasoning"), ("content", "answer")]
    assert parser.flush() == []


def test_alternate_tags():
    parser = ThinkingParser()
    text = THINKING_OPEN + "a" + THINKING_CLOSE + THOUGHT_OPEN + "b" + THOUGHT_CLOSE + "c"
    assert parser.feed(text) == [("thinking", "a"), ("thinking", "b"), ("content", "c")]


def test_thoughts_and_response_markers():
    parser = ThinkingParser()
    assert parser.feed("Thoughts:planResponse:done") == [
        ("thinking", "plan"),
        ("content", "done"),
    ]


def test_tag_split_across_chunks():
    parser = ThinkingParser()
    assert parser.feed(THINK_OPEN + "rea") == [("thinking", "rea")]
    assert parser.feed("son" + LT + "/thi") == [("thinking", "son")]
    assert parser.feed("nk" + GT + "ans") == [("content", "ans")]
    assert parser.flush() == []


def test_response_marker_split_across_chunks():
    parser = ThinkingParser()
    assert parser.feed("Thoughts:plan Respon") == [("thinking", "plan ")]
    assert parser.feed("se:final") == [("content", "final")]


def test_partial_marker_flushed_at_end():
    parser = ThinkingParser()
    assert parser.feed("Hello Thoughts") == [("content", "Hello ")]
    assert parser.flush() == [("content", "Thoughts")]
    assert parser.flush() == []


def test_debug_file_nested_and_bare(tmp_path):
    nested = tmp_path / "nested" / "parser.log"
    parser = ThinkingParser(debug_file=str(nested))
    parser.feed("hello")
    content = nested.read_text(encoding="utf-8")
    assert "NEW STREAM SESSION" in content
    assert "FEED CHUNK" in content
    assert "PARSED RESULTS" in content

    bare = tmp_path / "bare.log"
    bare_parser = ThinkingParser(debug_file=str(bare))
    bare_parser.feed("hi")
    assert bare.exists()
