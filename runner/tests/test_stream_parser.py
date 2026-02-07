"""Tests for the NDJSON stream parser."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

import pytest

from choochoo.events import (
    ResultEvent,
    TextEvent,
    ThinkingEvent,
    ToolResultEvent,
    ToolUseEvent,
    UsageEvent,
)
from choochoo.stream_parser import parse_stream


async def _lines_from(*raw: bytes) -> AsyncIterator[bytes]:
    """Helper to create an async iterator of byte lines."""
    for item in raw:
        yield item


def _json_line(obj: dict) -> bytes:
    """Encode a dict as a JSON byte line with trailing newline."""
    return json.dumps(obj).encode() + b"\n"


# --- Assistant message parsing ---


class TestAssistantTextEvent:
    """Tests for parsing assistant messages with text content."""

    async def test_text_content(self) -> None:
        """Assistant text content yields a TextEvent."""
        msg = {
            "type": "assistant",
            "message": {
                "content": [{"type": "text", "text": "Hello, world!"}],
            },
        }
        events = [e async for e in parse_stream(_lines_from(_json_line(msg)))]
        assert len(events) == 1
        assert isinstance(events[0], TextEvent)
        assert events[0].text == "Hello, world!"

    async def test_empty_text(self) -> None:
        """Assistant text content with empty string yields TextEvent with empty text."""
        msg = {
            "type": "assistant",
            "message": {
                "content": [{"type": "text", "text": ""}],
            },
        }
        events = [e async for e in parse_stream(_lines_from(_json_line(msg)))]
        assert len(events) == 1
        assert events[0].text == ""  # type: ignore[union-attr]


class TestAssistantThinkingEvent:
    """Tests for parsing assistant messages with thinking content."""

    async def test_thinking_content(self) -> None:
        """Assistant thinking content yields a ThinkingEvent."""
        msg = {
            "type": "assistant",
            "message": {
                "content": [{"type": "thinking", "thinking": "Let me consider..."}],
            },
        }
        events = [e async for e in parse_stream(_lines_from(_json_line(msg)))]
        assert len(events) == 1
        assert isinstance(events[0], ThinkingEvent)
        assert events[0].text == "Let me consider..."


class TestAssistantToolUseEvent:
    """Tests for parsing assistant messages with tool_use content."""

    async def test_tool_use_content(self) -> None:
        """Assistant tool_use content yields a ToolUseEvent."""
        msg = {
            "type": "assistant",
            "message": {
                "content": [
                    {
                        "type": "tool_use",
                        "name": "Read",
                        "input": {"file_path": "/tmp/test.py", "description": "Read test file"},
                    }
                ],
            },
        }
        events = [e async for e in parse_stream(_lines_from(_json_line(msg)))]
        assert len(events) == 1
        assert isinstance(events[0], ToolUseEvent)
        assert events[0].name == "Read"
        assert events[0].input == {"file_path": "/tmp/test.py", "description": "Read test file"}
        assert events[0].description == "Read test file"

    async def test_tool_use_without_description(self) -> None:
        """ToolUseEvent description is None when input lacks description key."""
        msg = {
            "type": "assistant",
            "message": {
                "content": [
                    {"type": "tool_use", "name": "Bash", "input": {"command": "ls"}},
                ],
            },
        }
        events = [e async for e in parse_stream(_lines_from(_json_line(msg)))]
        assert len(events) == 1
        assert events[0].description is None  # type: ignore[union-attr]


class TestAssistantUsageEvent:
    """Tests for parsing assistant messages with usage data."""

    async def test_usage_included(self) -> None:
        """Assistant message with usage yields a UsageEvent."""
        msg = {
            "type": "assistant",
            "message": {
                "content": [],
                "usage": {
                    "input_tokens": 100,
                    "output_tokens": 50,
                    "cache_read_input_tokens": 30,
                    "cache_creation_input_tokens": 10,
                },
            },
        }
        events = [e async for e in parse_stream(_lines_from(_json_line(msg)))]
        assert len(events) == 1
        assert isinstance(events[0], UsageEvent)
        assert events[0].input_tokens == 100
        assert events[0].output_tokens == 50
        assert events[0].cache_read_tokens == 30
        assert events[0].cache_creation_tokens == 10

    async def test_no_usage(self) -> None:
        """Assistant message without usage yields no UsageEvent."""
        msg = {
            "type": "assistant",
            "message": {"content": []},
        }
        events = [e async for e in parse_stream(_lines_from(_json_line(msg)))]
        assert len(events) == 0


class TestAssistantMultipleContent:
    """Tests for assistant messages with multiple content items."""

    async def test_mixed_content_and_usage(self) -> None:
        """Assistant message with text, thinking, tool_use, and usage yields all events."""
        msg = {
            "type": "assistant",
            "message": {
                "content": [
                    {"type": "text", "text": "Here's a plan"},
                    {"type": "thinking", "thinking": "Hmm..."},
                    {"type": "tool_use", "name": "Bash", "input": {"command": "echo hi"}},
                ],
                "usage": {
                    "input_tokens": 10,
                    "output_tokens": 20,
                    "cache_read_input_tokens": 0,
                    "cache_creation_input_tokens": 0,
                },
            },
        }
        events = [e async for e in parse_stream(_lines_from(_json_line(msg)))]
        assert len(events) == 4
        assert isinstance(events[0], TextEvent)
        assert isinstance(events[1], ThinkingEvent)
        assert isinstance(events[2], ToolUseEvent)
        assert isinstance(events[3], UsageEvent)

    async def test_unknown_content_type_skipped(self) -> None:
        """Unknown content types are silently skipped."""
        msg = {
            "type": "assistant",
            "message": {
                "content": [
                    {"type": "text", "text": "before"},
                    {"type": "unknown_widget", "data": "xyz"},
                    {"type": "text", "text": "after"},
                ],
            },
        }
        events = [e async for e in parse_stream(_lines_from(_json_line(msg)))]
        assert len(events) == 2
        assert events[0].text == "before"  # type: ignore[union-attr]
        assert events[1].text == "after"  # type: ignore[union-attr]


# --- User message parsing ---


class TestUserToolResultEvent:
    """Tests for parsing user messages with tool_result content."""

    async def test_tool_result_success(self) -> None:
        """User tool_result with is_error=False yields a successful ToolResultEvent."""
        msg = {
            "type": "user",
            "message": {
                "content": [
                    {"type": "tool_result", "content": "file contents here", "is_error": False},
                ],
            },
        }
        events = [e async for e in parse_stream(_lines_from(_json_line(msg)))]
        assert len(events) == 1
        assert isinstance(events[0], ToolResultEvent)
        assert events[0].content == "file contents here"
        assert events[0].is_error is False

    async def test_tool_result_error(self) -> None:
        """User tool_result with is_error=True yields an error ToolResultEvent."""
        msg = {
            "type": "user",
            "message": {
                "content": [
                    {"type": "tool_result", "content": "command not found", "is_error": True},
                ],
            },
        }
        events = [e async for e in parse_stream(_lines_from(_json_line(msg)))]
        assert len(events) == 1
        assert events[0].is_error is True

    async def test_non_tool_result_content_skipped(self) -> None:
        """User message content that isn't tool_result is ignored."""
        msg = {
            "type": "user",
            "message": {
                "content": [
                    {"type": "text", "text": "user typed something"},
                ],
            },
        }
        events = [e async for e in parse_stream(_lines_from(_json_line(msg)))]
        assert len(events) == 0


# --- Result message parsing ---


class TestResultEvent:
    """Tests for parsing result messages."""

    async def test_success_with_cost(self) -> None:
        """Result message with cost yields a complete ResultEvent."""
        msg = {
            "type": "result",
            "success": True,
            "duration_ms": 12345,
            "total_cost_usd": 0.42,
        }
        events = [e async for e in parse_stream(_lines_from(_json_line(msg)))]
        assert len(events) == 1
        assert isinstance(events[0], ResultEvent)
        assert events[0].success is True
        assert events[0].duration_ms == 12345
        assert events[0].total_cost_usd == 0.42

    async def test_failure_without_cost(self) -> None:
        """Result message without cost yields ResultEvent with None cost."""
        msg = {
            "type": "result",
            "success": False,
            "duration_ms": 100,
        }
        events = [e async for e in parse_stream(_lines_from(_json_line(msg)))]
        assert len(events) == 1
        assert events[0].success is False
        assert events[0].total_cost_usd is None


# --- Edge cases and error handling ---


class TestMalformedJson:
    """Tests for malformed JSON handling."""

    async def test_invalid_json_skipped(self) -> None:
        """Malformed JSON lines are skipped."""
        valid = _json_line({"type": "result", "success": True, "duration_ms": 0})
        events = [e async for e in parse_stream(_lines_from(b"not json\n", valid))]
        assert len(events) == 1
        assert isinstance(events[0], ResultEvent)

    async def test_non_object_json_skipped(self) -> None:
        """JSON arrays and primitives are skipped."""
        events = [
            e
            async for e in parse_stream(
                _lines_from(
                    b"[1, 2, 3]\n",
                    b'"just a string"\n',
                    b"42\n",
                )
            )
        ]
        assert len(events) == 0

    async def test_missing_type_field_skipped(self) -> None:
        """JSON objects without a type field are skipped."""
        events = [
            e
            async for e in parse_stream(
                _lines_from(
                    json.dumps({"data": "no type"}).encode() + b"\n",
                )
            )
        ]
        assert len(events) == 0


class TestEmptyLines:
    """Tests for empty line handling."""

    async def test_empty_lines_skipped(self) -> None:
        """Empty lines produce no events."""
        events = [e async for e in parse_stream(_lines_from(b"\n", b"  \n", b"\t\n"))]
        assert len(events) == 0

    async def test_empty_lines_between_valid(self) -> None:
        """Empty lines between valid messages don't affect parsing."""
        msg1 = _json_line({"type": "result", "success": True, "duration_ms": 0})
        msg2 = _json_line({"type": "result", "success": False, "duration_ms": 0})
        events = [e async for e in parse_stream(_lines_from(msg1, b"\n", b"  \n", msg2))]
        assert len(events) == 2


class TestUnknownMessageType:
    """Tests for unknown message types."""

    async def test_unknown_type_skipped(self) -> None:
        """Messages with unknown type are skipped."""
        msg = _json_line({"type": "system", "data": "something"})
        events = [e async for e in parse_stream(_lines_from(msg))]
        assert len(events) == 0


class TestMultipleLines:
    """Tests for multi-line stream parsing."""

    async def test_multiple_messages_in_order(self) -> None:
        """Multiple valid messages yield events in order."""
        lines = [
            _json_line(
                {
                    "type": "assistant",
                    "message": {"content": [{"type": "text", "text": "first"}]},
                }
            ),
            _json_line(
                {
                    "type": "user",
                    "message": {
                        "content": [
                            {"type": "tool_result", "content": "result", "is_error": False}
                        ],
                    },
                }
            ),
            _json_line({"type": "result", "success": True, "duration_ms": 500}),
        ]
        events = [e async for e in parse_stream(_lines_from(*lines))]
        assert len(events) == 3
        assert isinstance(events[0], TextEvent)
        assert isinstance(events[1], ToolResultEvent)
        assert isinstance(events[2], ResultEvent)


class TestUtf8Handling:
    """Tests for UTF-8 decoding edge cases."""

    async def test_unicode_text(self) -> None:
        """Unicode characters in text are preserved."""
        msg = _json_line(
            {
                "type": "assistant",
                "message": {"content": [{"type": "text", "text": "Hello 🌍 café"}]},
            }
        )
        events = [e async for e in parse_stream(_lines_from(msg))]
        assert len(events) == 1
        assert events[0].text == "Hello 🌍 café"  # type: ignore[union-attr]

    async def test_invalid_utf8_replaced(self) -> None:
        """Invalid UTF-8 bytes are replaced, not crashed on."""
        # Build a line with invalid UTF-8 that still isn't valid JSON
        bad_bytes = b"\xff\xfe invalid utf8\n"
        events = [e async for e in parse_stream(_lines_from(bad_bytes))]
        # Should not raise; malformed JSON is skipped
        assert len(events) == 0


class TestDefaultValues:
    """Tests for default/missing field handling in parsed events."""

    async def test_missing_text_defaults_to_empty(self) -> None:
        """Text content item without text key defaults to empty string."""
        msg = _json_line(
            {
                "type": "assistant",
                "message": {"content": [{"type": "text"}]},
            }
        )
        events = [e async for e in parse_stream(_lines_from(msg))]
        assert len(events) == 1
        assert events[0].text == ""  # type: ignore[union-attr]

    async def test_missing_usage_fields_default_to_zero(self) -> None:
        """Usage event with missing fields defaults to 0."""
        msg = _json_line(
            {
                "type": "assistant",
                "message": {
                    "content": [],
                    "usage": {"input_tokens": 5},
                },
            }
        )
        events = [e async for e in parse_stream(_lines_from(msg))]
        assert len(events) == 1
        assert isinstance(events[0], UsageEvent)
        assert events[0].input_tokens == 5
        assert events[0].output_tokens == 0
        assert events[0].cache_read_tokens == 0
        assert events[0].cache_creation_tokens == 0

    async def test_result_missing_fields_use_defaults(self) -> None:
        """Result message with missing fields uses defaults."""
        msg = _json_line({"type": "result"})
        events = [e async for e in parse_stream(_lines_from(msg))]
        assert len(events) == 1
        assert isinstance(events[0], ResultEvent)
        assert events[0].success is False
        assert events[0].duration_ms == 0
        assert events[0].total_cost_usd is None


# --- Cursor tool_call message parsing (real format) ---


class TestCursorToolCallStarted:
    """Tests for Cursor tool_call messages with subtype=started.

    Cursor nests tool identity inside ``tool_call.<toolName>ToolCall``.
    """

    async def test_read_tool_call(self) -> None:
        """readToolCall started yields ToolUseEvent with normalized file_path."""
        msg = _json_line(
            {
                "type": "tool_call",
                "subtype": "started",
                "call_id": "toolu_01",
                "tool_call": {"readToolCall": {"args": {"path": "/src/main.py"}}},
            }
        )
        events = [e async for e in parse_stream(_lines_from(msg))]
        assert len(events) == 1
        assert isinstance(events[0], ToolUseEvent)
        assert events[0].name == "Read"
        assert events[0].input["file_path"] == "/src/main.py"

    async def test_grep_tool_call(self) -> None:
        """grepToolCall started yields ToolUseEvent with pattern."""
        msg = _json_line(
            {
                "type": "tool_call",
                "subtype": "started",
                "call_id": "toolu_02",
                "tool_call": {"grepToolCall": {"args": {"pattern": "class Foo"}}},
            }
        )
        events = [e async for e in parse_stream(_lines_from(msg))]
        assert len(events) == 1
        assert events[0].name == "Grep"
        assert events[0].input["pattern"] == "class Foo"

    async def test_glob_tool_call(self) -> None:
        """globToolCall started yields ToolUseEvent with normalized pattern."""
        msg = _json_line(
            {
                "type": "tool_call",
                "subtype": "started",
                "call_id": "toolu_03",
                "tool_call": {"globToolCall": {"args": {"globPattern": "**/*.py"}}},
            }
        )
        events = [e async for e in parse_stream(_lines_from(msg))]
        assert len(events) == 1
        assert events[0].name == "Glob"
        assert events[0].input["pattern"] == "**/*.py"

    async def test_edit_tool_call(self) -> None:
        """editToolCall started yields ToolUseEvent with file_path."""
        msg = _json_line(
            {
                "type": "tool_call",
                "subtype": "started",
                "call_id": "toolu_04",
                "tool_call": {"editToolCall": {"args": {"path": "/src/utils.py"}}},
            }
        )
        events = [e async for e in parse_stream(_lines_from(msg))]
        assert len(events) == 1
        assert events[0].name == "Edit"
        assert events[0].input["file_path"] == "/src/utils.py"

    async def test_shell_tool_call(self) -> None:
        """shellToolCall started yields ToolUseEvent mapped to Bash."""
        msg = _json_line(
            {
                "type": "tool_call",
                "subtype": "started",
                "call_id": "toolu_05",
                "tool_call": {"shellToolCall": {"args": {"command": "ls -la"}}},
            }
        )
        events = [e async for e in parse_stream(_lines_from(msg))]
        assert len(events) == 1
        assert events[0].name == "Bash"
        assert events[0].input["command"] == "ls -la"

    async def test_unknown_tool_call_capitalised(self) -> None:
        """Unknown tool call types get capitalised stem as name."""
        msg = _json_line(
            {
                "type": "tool_call",
                "subtype": "started",
                "call_id": "toolu_06",
                "tool_call": {"fooBarToolCall": {"args": {"x": 1}}},
            }
        )
        events = [e async for e in parse_stream(_lines_from(msg))]
        assert len(events) == 1
        assert events[0].name == "Foobar"

    async def test_fallback_top_level_name(self) -> None:
        """Falls back to top-level name field when tool_call dict is missing."""
        msg = _json_line(
            {
                "type": "tool_call",
                "name": "CustomTool",
            }
        )
        events = [e async for e in parse_stream(_lines_from(msg))]
        assert len(events) == 1
        assert events[0].name == "CustomTool"

    async def test_fallback_no_name_defaults_to_tool(self) -> None:
        """Falls back to 'tool' when no identity can be extracted."""
        msg = _json_line(
            {
                "type": "tool_call",
            }
        )
        events = [e async for e in parse_stream(_lines_from(msg))]
        assert len(events) == 1
        assert events[0].name == "tool"


class TestCursorToolCallCompleted:
    """Tests for Cursor tool_call messages with subtype=completed."""

    async def test_completed_success_yields_tool_result(self) -> None:
        """Completed tool_call with success yields ToolResultEvent."""
        msg = _json_line(
            {
                "type": "tool_call",
                "subtype": "completed",
                "call_id": "toolu_01",
                "tool_call": {
                    "readToolCall": {
                        "args": {"path": "/src/main.py"},
                        "result": {"success": {"content": "def main(): pass"}},
                    }
                },
            }
        )
        events = [e async for e in parse_stream(_lines_from(msg))]
        assert len(events) == 1
        assert isinstance(events[0], ToolResultEvent)
        assert events[0].content == "def main(): pass"
        assert events[0].is_error is False

    async def test_completed_error_yields_error_tool_result(self) -> None:
        """Completed tool_call with error yields error ToolResultEvent."""
        msg = _json_line(
            {
                "type": "tool_call",
                "subtype": "completed",
                "call_id": "toolu_02",
                "tool_call": {
                    "readToolCall": {
                        "result": {"error": {"errorMessage": "File not found"}},
                    }
                },
            }
        )
        events = [e async for e in parse_stream(_lines_from(msg))]
        assert len(events) == 1
        assert isinstance(events[0], ToolResultEvent)
        assert events[0].content == "File not found"
        assert events[0].is_error is True

    async def test_completed_empty_success_yields_no_event(self) -> None:
        """Completed tool_call with empty success content yields nothing."""
        msg = _json_line(
            {
                "type": "tool_call",
                "subtype": "completed",
                "call_id": "toolu_03",
                "tool_call": {
                    "grepToolCall": {
                        "result": {"success": {"content": ""}},
                    }
                },
            }
        )
        events = [e async for e in parse_stream(_lines_from(msg))]
        assert len(events) == 0


# --- Top-level tool_result message parsing ---


class TestToolResultMessage:
    """Tests for parsing top-level tool_result messages."""

    async def test_basic_tool_result(self) -> None:
        """A top-level tool_result yields a ToolResultEvent."""
        msg = _json_line(
            {
                "type": "tool_result",
                "content": "file contents here",
                "is_error": False,
            }
        )
        events = [e async for e in parse_stream(_lines_from(msg))]
        assert len(events) == 1
        assert isinstance(events[0], ToolResultEvent)
        assert events[0].content == "file contents here"
        assert events[0].is_error is False

    async def test_tool_result_error(self) -> None:
        """A top-level tool_result with is_error=True yields error event."""
        msg = _json_line(
            {
                "type": "tool_result",
                "content": "command not found",
                "is_error": True,
            }
        )
        events = [e async for e in parse_stream(_lines_from(msg))]
        assert len(events) == 1
        assert events[0].is_error is True

    async def test_tool_result_with_output_field(self) -> None:
        """tool_result with 'output' field instead of 'content' is handled."""
        msg = _json_line(
            {
                "type": "tool_result",
                "output": "result output",
                "is_error": False,
            }
        )
        events = [e async for e in parse_stream(_lines_from(msg))]
        assert len(events) == 1
        assert events[0].content == "result output"

    async def test_tool_result_empty_content_yields_no_event(self) -> None:
        """tool_result with empty content is skipped."""
        msg = _json_line(
            {
                "type": "tool_result",
                "content": "",
                "is_error": False,
            }
        )
        events = [e async for e in parse_stream(_lines_from(msg))]
        assert len(events) == 0


# --- Full Cursor-style stream simulation (real format) ---


class TestCursorStreamFormat:
    """Integration tests simulating a real Cursor stream-json conversation."""

    async def test_cursor_conversation_with_tool_calls(self) -> None:
        """A realistic Cursor stream with text, tool_calls, and result."""
        lines = [
            _json_line({"type": "system", "data": "initialized"}),
            _json_line(
                {
                    "type": "assistant",
                    "message": {"content": [{"type": "text", "text": "Let me read the file"}]},
                }
            ),
            _json_line(
                {
                    "type": "tool_call",
                    "subtype": "started",
                    "call_id": "toolu_01",
                    "tool_call": {"readToolCall": {"args": {"path": "/src/main.py"}}},
                }
            ),
            _json_line(
                {
                    "type": "tool_call",
                    "subtype": "completed",
                    "call_id": "toolu_01",
                    "tool_call": {
                        "readToolCall": {
                            "args": {"path": "/src/main.py"},
                            "result": {"success": {"content": "def main(): pass"}},
                        }
                    },
                }
            ),
            _json_line(
                {
                    "type": "assistant",
                    "message": {"content": [{"type": "text", "text": "Now searching"}]},
                }
            ),
            _json_line(
                {
                    "type": "tool_call",
                    "subtype": "started",
                    "call_id": "toolu_02",
                    "tool_call": {"grepToolCall": {"args": {"pattern": "class Foo"}}},
                }
            ),
            _json_line(
                {
                    "type": "tool_call",
                    "subtype": "completed",
                    "call_id": "toolu_02",
                    "tool_call": {
                        "grepToolCall": {
                            "result": {"error": {"errorMessage": "No matches"}},
                        }
                    },
                }
            ),
            _json_line(
                {
                    "type": "result",
                    "subtype": "success",
                    "is_error": False,
                    "duration_ms": 5000,
                }
            ),
        ]
        events = [e async for e in parse_stream(_lines_from(*lines))]
        text_events = [e for e in events if isinstance(e, TextEvent)]
        tool_use_events = [e for e in events if isinstance(e, ToolUseEvent)]
        tool_result_events = [e for e in events if isinstance(e, ToolResultEvent)]
        result_events = [e for e in events if isinstance(e, ResultEvent)]

        # system message skipped
        assert len(text_events) == 2
        assert len(tool_use_events) == 2
        assert len(tool_result_events) == 2
        assert len(result_events) == 1

        assert tool_use_events[0].name == "Read"
        assert tool_use_events[0].input["file_path"] == "/src/main.py"
        assert tool_use_events[1].name == "Grep"
        assert tool_use_events[1].input["pattern"] == "class Foo"

        assert tool_result_events[0].content == "def main(): pass"
        assert tool_result_events[0].is_error is False
        assert tool_result_events[1].content == "No matches"
        assert tool_result_events[1].is_error is True

        assert result_events[0].success is True
