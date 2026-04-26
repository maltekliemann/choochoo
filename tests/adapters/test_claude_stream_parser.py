"""Tests for the Claude / Cursor NDJSON stream parser.

Sample NDJSON lines are taken directly from the PRD §Backend.
"""

from __future__ import annotations

import json

from choochoo.adapters.claude_stream_parser import (
    _CURSOR_TOOL_MAP,
    _map_tool_name,
    _parse_usage,
    parse_ndjson_line,
)
from choochoo.domain.events import (
    ResultEvent,
    TextEvent,
    ThinkingEvent,
    ToolResultEvent,
    ToolUseEvent,
    UsageEvent,
)

# ===================================================================
# Sample NDJSON lines from PRD §Backend
# ===================================================================

CLAUDE_SYSTEM = json.dumps(
    {
        "type": "system",
        "subtype": "init",
        "session_id": "sess_abc",
        "model": "claude-opus-4-6",
        "tools": ["Bash", "Read", "Edit"],
    }
)

CLAUDE_ASSISTANT_TEXT = json.dumps(
    {
        "type": "assistant",
        "message": {
            "role": "assistant",
            "content": [
                {"type": "text", "text": "I'll start by reading..."},
            ],
            "usage": {
                "input_tokens": 2,
                "output_tokens": 28,
                "cache_read_input_tokens": 13367,
            },
        },
    }
)

CLAUDE_ASSISTANT_TOOL_USE = json.dumps(
    {
        "type": "assistant",
        "message": {
            "role": "assistant",
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu_017K5vf",
                    "name": "Read",
                    "input": {"file_path": "src/auth.py"},
                },
            ],
        },
    }
)

CLAUDE_USER_TOOL_RESULT = json.dumps(
    {
        "type": "user",
        "message": {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "toolu_017K5vf",
                    "content": "...file contents...",
                },
            ],
        },
    }
)

CLAUDE_RESULT = json.dumps(
    {
        "type": "result",
        "subtype": "success",
        "duration_ms": 7040,
        "num_turns": 4,
        "total_cost_usd": 0.42,
        "usage": {
            "input_tokens": 125000,
            "output_tokens": 18000,
            "cache_read_input_tokens": 89000,
        },
    }
)

CURSOR_SYSTEM = json.dumps(
    {
        "type": "system",
        "subtype": "init",
        "session_id": "sess_xyz",
        "tools": ["Read", "Edit", "Bash", "Grep", "Glob"],
    }
)

CURSOR_ASSISTANT_TEXT = json.dumps(
    {
        "type": "assistant",
        "message": {
            "role": "assistant",
            "content": [
                {"type": "text", "text": "I'll check the files..."},
            ],
        },
    }
)

CURSOR_ASSISTANT_TOOL_USE = json.dumps(
    {
        "type": "assistant",
        "message": {
            "role": "assistant",
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu_abc123",
                    "name": "readToolCall",
                    "input": {"file_path": "src/auth.py"},
                },
            ],
        },
    }
)

CURSOR_RESULT = json.dumps(
    {
        "type": "result",
        "subtype": "success",
        "cost_usd": 0.034,
        "num_turns": 4,
    }
)


# ===================================================================
# Tool name mapping
# ===================================================================


class TestToolNameMapping:
    def test_claude_names_pass_through(self) -> None:
        """Claude tool names are canonical — returned as-is."""
        assert _map_tool_name("Read", cursor=False) == "Read"
        assert _map_tool_name("Edit", cursor=False) == "Edit"
        assert _map_tool_name("Bash", cursor=False) == "Bash"
        assert _map_tool_name("Grep", cursor=False) == "Grep"

    def test_cursor_read_mapping(self) -> None:
        assert _map_tool_name("read", cursor=True) == "Read"
        assert _map_tool_name("readToolCall", cursor=True) == "Read"

    def test_cursor_grep_mapping(self) -> None:
        assert _map_tool_name("grep", cursor=True) == "Grep"
        assert _map_tool_name("grepToolCall", cursor=True) == "Grep"

    def test_cursor_strreplace_mapping(self) -> None:
        assert _map_tool_name("strreplace", cursor=True) == "Edit"

    def test_cursor_shell_mapping(self) -> None:
        assert _map_tool_name("shell", cursor=True) == "Bash"

    def test_cursor_list_mapping(self) -> None:
        assert _map_tool_name("list", cursor=True) == "LS"

    def test_cursor_unknown_name_passthrough(self) -> None:
        """Unknown Cursor tool names are returned unchanged."""
        assert _map_tool_name("customTool", cursor=True) == "customTool"

    def test_cursor_tool_map_has_expected_entries(self) -> None:
        assert len(_CURSOR_TOOL_MAP) == 7
        assert set(_CURSOR_TOOL_MAP.keys()) == {
            "read",
            "readToolCall",
            "grep",
            "grepToolCall",
            "strreplace",
            "shell",
            "list",
        }


# ===================================================================
# Usage parsing
# ===================================================================


class TestUsageParsing:
    def test_claude_usage_keys(self) -> None:
        """Claude uses cache_read_input_tokens / cache_creation_input_tokens."""
        usage = _parse_usage(
            {
                "input_tokens": 100,
                "output_tokens": 50,
                "cache_read_input_tokens": 200,
                "cache_creation_input_tokens": 30,
            }
        )
        assert usage == UsageEvent(
            input_tokens=100,
            output_tokens=50,
            cache_read_tokens=200,
            cache_write_tokens=30,
        )

    def test_generic_usage_keys(self) -> None:
        """Handles generic cache_read_tokens / cache_write_tokens."""
        usage = _parse_usage(
            {
                "input_tokens": 10,
                "output_tokens": 5,
                "cache_read_tokens": 20,
                "cache_write_tokens": 3,
            }
        )
        assert usage == UsageEvent(
            input_tokens=10,
            output_tokens=5,
            cache_read_tokens=20,
            cache_write_tokens=3,
        )

    def test_missing_keys_default_to_zero(self) -> None:
        """Missing usage keys default to zero."""
        usage = _parse_usage({})
        assert usage == UsageEvent(
            input_tokens=0,
            output_tokens=0,
            cache_read_tokens=0,
            cache_write_tokens=0,
        )


# ===================================================================
# System messages
# ===================================================================


class TestSystemMessages:
    def test_system_init_yields_no_events(self) -> None:
        """System/init lines produce no events."""
        events = parse_ndjson_line(CLAUDE_SYSTEM)
        assert events == []

    def test_cursor_system_init_yields_no_events(self) -> None:
        events = parse_ndjson_line(CURSOR_SYSTEM, cursor=True)
        assert events == []


# ===================================================================
# Claude assistant messages
# ===================================================================


class TestClaudeAssistantMessages:
    def test_text_content_block(self) -> None:
        events = parse_ndjson_line(CLAUDE_ASSISTANT_TEXT)
        # Should produce TextEvent + UsageEvent
        assert len(events) == 2
        assert events[0] == TextEvent(text="I'll start by reading...")
        assert isinstance(events[1], UsageEvent)
        assert events[1].input_tokens == 2
        assert events[1].output_tokens == 28
        assert events[1].cache_read_tokens == 13367

    def test_tool_use_content_block(self) -> None:
        events = parse_ndjson_line(CLAUDE_ASSISTANT_TOOL_USE)
        assert len(events) == 1
        tool_event = events[0]
        assert isinstance(tool_event, ToolUseEvent)
        assert tool_event.tool_name == "Read"
        assert json.loads(tool_event.tool_input) == {"file_path": "src/auth.py"}

    def test_mixed_content_blocks(self) -> None:
        """A single assistant message with text + tool_use blocks."""
        line = json.dumps(
            {
                "type": "assistant",
                "message": {
                    "role": "assistant",
                    "content": [
                        {"type": "text", "text": "Let me read the file."},
                        {
                            "type": "tool_use",
                            "id": "toolu_1",
                            "name": "Read",
                            "input": {"file_path": "main.py"},
                        },
                    ],
                    "usage": {
                        "input_tokens": 10,
                        "output_tokens": 20,
                    },
                },
            }
        )
        events = parse_ndjson_line(line)
        assert len(events) == 3
        assert isinstance(events[0], TextEvent)
        assert isinstance(events[1], ToolUseEvent)
        assert isinstance(events[2], UsageEvent)

    def test_assistant_without_usage(self) -> None:
        """Assistant message with no usage key produces only content events."""
        line = json.dumps(
            {
                "type": "assistant",
                "message": {
                    "role": "assistant",
                    "content": [
                        {"type": "text", "text": "Hello"},
                    ],
                },
            }
        )
        events = parse_ndjson_line(line)
        assert len(events) == 1
        assert events[0] == TextEvent(text="Hello")

    def test_thinking_content_block(self) -> None:
        """Thinking blocks produce ThinkingEvent."""
        line = json.dumps(
            {
                "type": "assistant",
                "message": {
                    "role": "assistant",
                    "content": [
                        {
                            "type": "thinking",
                            "thinking": "Let me think about this...",
                        },
                    ],
                },
            }
        )
        events = parse_ndjson_line(line)
        assert len(events) == 1
        assert events[0] == ThinkingEvent(text="Let me think about this...")

    def test_thinking_with_text_field(self) -> None:
        """Some thinking blocks use 'text' instead of 'thinking'."""
        line = json.dumps(
            {
                "type": "assistant",
                "message": {
                    "role": "assistant",
                    "content": [
                        {
                            "type": "thinking",
                            "text": "Reasoning here...",
                        },
                    ],
                },
            }
        )
        events = parse_ndjson_line(line)
        assert len(events) == 1
        assert events[0] == ThinkingEvent(text="Reasoning here...")


# ===================================================================
# Claude user messages (tool results)
# ===================================================================


class TestClaudeUserMessages:
    def test_tool_result_content_block(self) -> None:
        events = parse_ndjson_line(CLAUDE_USER_TOOL_RESULT)
        assert len(events) == 1
        result = events[0]
        assert isinstance(result, ToolResultEvent)
        assert result.output == "...file contents..."
        assert result.is_error is False

    def test_tool_result_with_error(self) -> None:
        line = json.dumps(
            {
                "type": "user",
                "message": {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": "toolu_err",
                            "content": "File not found",
                            "is_error": True,
                        },
                    ],
                },
            }
        )
        events = parse_ndjson_line(line)
        assert len(events) == 1
        assert isinstance(events[0], ToolResultEvent)
        assert events[0].output == "File not found"
        assert events[0].is_error is True


# ===================================================================
# Claude result messages
# ===================================================================


class TestClaudeResultMessages:
    def test_success_result(self) -> None:
        events = parse_ndjson_line(CLAUDE_RESULT)
        # ResultEvent + UsageEvent from result-level usage
        assert len(events) == 2
        result = events[0]
        assert isinstance(result, ResultEvent)
        assert result.duration_seconds == 7.04
        assert result.cost_usd == 0.42
        assert result.is_success is True

        usage = events[1]
        assert isinstance(usage, UsageEvent)
        assert usage.input_tokens == 125000
        assert usage.output_tokens == 18000
        assert usage.cache_read_tokens == 89000

    def test_failure_result(self) -> None:
        line = json.dumps(
            {
                "type": "result",
                "subtype": "error",
                "duration_ms": 500,
                "total_cost_usd": 0.01,
            }
        )
        events = parse_ndjson_line(line)
        assert len(events) == 1
        result = events[0]
        assert isinstance(result, ResultEvent)
        assert result.is_success is False
        assert result.duration_seconds == 0.5

    def test_result_with_cost_usd_key(self) -> None:
        """Cursor uses cost_usd instead of total_cost_usd."""
        events = parse_ndjson_line(CURSOR_RESULT, cursor=True)
        assert len(events) == 1
        result = events[0]
        assert isinstance(result, ResultEvent)
        assert result.cost_usd == 0.034
        assert result.is_success is True
        # duration_ms is missing → defaults to 0
        assert result.duration_seconds == 0.0

    def test_result_without_usage(self) -> None:
        """Result line with no usage key produces only ResultEvent."""
        line = json.dumps(
            {
                "type": "result",
                "subtype": "success",
                "duration_ms": 1000,
                "total_cost_usd": 0.1,
            }
        )
        events = parse_ndjson_line(line)
        assert len(events) == 1
        assert isinstance(events[0], ResultEvent)


# ===================================================================
# Cursor-specific messages
# ===================================================================


class TestCursorMessages:
    def test_cursor_assistant_text(self) -> None:
        events = parse_ndjson_line(CURSOR_ASSISTANT_TEXT, cursor=True)
        assert len(events) == 1
        assert events[0] == TextEvent(text="I'll check the files...")

    def test_cursor_tool_name_mapping_in_assistant(self) -> None:
        """Cursor tool names in assistant content blocks are mapped."""
        events = parse_ndjson_line(CURSOR_ASSISTANT_TOOL_USE, cursor=True)
        assert len(events) == 1
        tool_event = events[0]
        assert isinstance(tool_event, ToolUseEvent)
        assert tool_event.tool_name == "Read"  # readToolCall → Read

    def test_cursor_tool_call_top_level(self) -> None:
        """Cursor top-level tool_call message type."""
        line = json.dumps(
            {
                "type": "tool_call",
                "name": "grepToolCall",
                "input": {"pattern": "TODO", "path": "src/"},
            }
        )
        events = parse_ndjson_line(line, cursor=True)
        assert len(events) == 1
        tool_event = events[0]
        assert isinstance(tool_event, ToolUseEvent)
        assert tool_event.tool_name == "Grep"
        assert json.loads(tool_event.tool_input) == {
            "pattern": "TODO",
            "path": "src/",
        }

    def test_cursor_tool_result_top_level(self) -> None:
        """Cursor top-level tool_result message type."""
        line = json.dumps(
            {
                "type": "tool_result",
                "content": "match found in line 42",
                "is_error": False,
            }
        )
        events = parse_ndjson_line(line, cursor=True)
        assert len(events) == 1
        result = events[0]
        assert isinstance(result, ToolResultEvent)
        assert result.output == "match found in line 42"
        assert result.is_error is False

    def test_cursor_tool_result_error(self) -> None:
        line = json.dumps(
            {
                "type": "tool_result",
                "content": "permission denied",
                "is_error": True,
            }
        )
        events = parse_ndjson_line(line, cursor=True)
        assert len(events) == 1
        assert events[0].is_error is True  # type: ignore[union-attr]

    def test_cursor_strreplace_maps_to_edit(self) -> None:
        line = json.dumps(
            {
                "type": "tool_call",
                "name": "strreplace",
                "input": {"file": "a.py", "old": "x", "new": "y"},
            }
        )
        events = parse_ndjson_line(line, cursor=True)
        assert len(events) == 1
        assert events[0] == ToolUseEvent(
            tool_name="Edit",
            tool_input=json.dumps({"file": "a.py", "old": "x", "new": "y"}),
        )

    def test_cursor_shell_maps_to_bash(self) -> None:
        line = json.dumps(
            {
                "type": "tool_call",
                "name": "shell",
                "input": {"command": "ls -la"},
            }
        )
        events = parse_ndjson_line(line, cursor=True)
        assert len(events) == 1
        assert events[0] == ToolUseEvent(
            tool_name="Bash",
            tool_input=json.dumps({"command": "ls -la"}),
        )

    def test_cursor_list_maps_to_ls(self) -> None:
        line = json.dumps(
            {
                "type": "tool_call",
                "name": "list",
                "input": {"path": "."},
            }
        )
        events = parse_ndjson_line(line, cursor=True)
        assert len(events) == 1
        assert events[0] == ToolUseEvent(
            tool_name="LS",
            tool_input=json.dumps({"path": "."}),
        )

    def test_cursor_tool_result_with_output_key(self) -> None:
        """Some Cursor tool_result messages use 'output' instead of 'content'."""
        line = json.dumps(
            {
                "type": "tool_result",
                "output": "file list here",
            }
        )
        events = parse_ndjson_line(line, cursor=True)
        assert len(events) == 1
        assert events[0] == ToolResultEvent(output="file list here", is_error=False)


# ===================================================================
# Edge cases
# ===================================================================


class TestEdgeCases:
    def test_empty_line(self) -> None:
        assert parse_ndjson_line("") == []

    def test_whitespace_only(self) -> None:
        assert parse_ndjson_line("   ") == []

    def test_invalid_json(self) -> None:
        assert parse_ndjson_line("not json at all") == []

    def test_unknown_message_type(self) -> None:
        line = json.dumps({"type": "unknown", "data": "something"})
        assert parse_ndjson_line(line) == []

    def test_empty_text_block_skipped(self) -> None:
        """Text blocks with empty text produce no event."""
        line = json.dumps(
            {
                "type": "assistant",
                "message": {
                    "role": "assistant",
                    "content": [{"type": "text", "text": ""}],
                },
            }
        )
        events = parse_ndjson_line(line)
        assert events == []

    def test_empty_content_array(self) -> None:
        """Assistant message with empty content array."""
        line = json.dumps(
            {
                "type": "assistant",
                "message": {
                    "role": "assistant",
                    "content": [],
                },
            }
        )
        events = parse_ndjson_line(line)
        assert events == []

    def test_missing_message_key(self) -> None:
        """Assistant message with no 'message' key."""
        line = json.dumps({"type": "assistant"})
        events = parse_ndjson_line(line)
        assert events == []

    def test_tool_use_with_string_input(self) -> None:
        """Tool input that is a string instead of dict."""
        line = json.dumps(
            {
                "type": "assistant",
                "message": {
                    "role": "assistant",
                    "content": [
                        {
                            "type": "tool_use",
                            "id": "toolu_1",
                            "name": "Bash",
                            "input": "ls -la",
                        },
                    ],
                },
            }
        )
        events = parse_ndjson_line(line)
        assert len(events) == 1
        assert events[0] == ToolUseEvent(tool_name="Bash", tool_input="ls -la")

    def test_cursor_flag_false_ignores_cursor_tool_types(self) -> None:
        """Without cursor=True, tool_call type still works (passthrough)."""
        line = json.dumps(
            {
                "type": "tool_call",
                "name": "readToolCall",
                "input": {"file_path": "x.py"},
            }
        )
        events = parse_ndjson_line(line, cursor=False)
        assert len(events) == 1
        # Without cursor flag, name is not mapped
        assert events[0] == ToolUseEvent(
            tool_name="readToolCall",
            tool_input=json.dumps({"file_path": "x.py"}),
        )


# ===================================================================
# Full Claude stream integration
# ===================================================================


class TestFullClaudeStream:
    """Parse a complete Claude NDJSON stream line-by-line."""

    def test_full_stream(self) -> None:
        lines = [
            CLAUDE_SYSTEM,
            CLAUDE_ASSISTANT_TEXT,
            CLAUDE_ASSISTANT_TOOL_USE,
            CLAUDE_USER_TOOL_RESULT,
            CLAUDE_RESULT,
        ]
        all_events: list[object] = []
        for line in lines:
            all_events.extend(parse_ndjson_line(line))

        # system → 0, assistant text → TextEvent + UsageEvent,
        # assistant tool → ToolUseEvent, user → ToolResultEvent,
        # result → ResultEvent + UsageEvent
        assert len(all_events) == 6
        assert isinstance(all_events[0], TextEvent)
        assert isinstance(all_events[1], UsageEvent)
        assert isinstance(all_events[2], ToolUseEvent)
        assert isinstance(all_events[3], ToolResultEvent)
        assert isinstance(all_events[4], ResultEvent)
        assert isinstance(all_events[5], UsageEvent)


class TestUsageDedup:
    """Usage events are deduplicated when seen_msg_ids is shared."""

    def test_duplicate_msg_id_emits_usage_once(self) -> None:
        """Claude CLI emits multiple NDJSON lines per API response (one per
        content block).  Each carries the same message.usage.  With a shared
        seen_msg_ids set, only the first line for a given message ID should
        yield a UsageEvent."""
        msg_id = "msg_dedup_test"
        line_thinking = json.dumps(
            {
                "type": "assistant",
                "message": {
                    "id": msg_id,
                    "role": "assistant",
                    "content": [{"type": "thinking", "thinking": "hmm"}],
                    "usage": {
                        "input_tokens": 5,
                        "output_tokens": 10,
                        "cache_read_input_tokens": 1000,
                    },
                },
            }
        )
        line_text = json.dumps(
            {
                "type": "assistant",
                "message": {
                    "id": msg_id,
                    "role": "assistant",
                    "content": [{"type": "text", "text": "hello"}],
                    "usage": {
                        "input_tokens": 5,
                        "output_tokens": 10,
                        "cache_read_input_tokens": 1000,
                    },
                },
            }
        )
        line_tool = json.dumps(
            {
                "type": "assistant",
                "message": {
                    "id": msg_id,
                    "role": "assistant",
                    "content": [
                        {
                            "type": "tool_use",
                            "name": "Bash",
                            "input": {"command": "echo hi"},
                        }
                    ],
                    "usage": {
                        "input_tokens": 5,
                        "output_tokens": 10,
                        "cache_read_input_tokens": 1000,
                    },
                },
            }
        )

        seen: set[str] = set()
        events_1 = parse_ndjson_line(line_thinking, seen_msg_ids=seen)
        events_2 = parse_ndjson_line(line_text, seen_msg_ids=seen)
        events_3 = parse_ndjson_line(line_tool, seen_msg_ids=seen)

        usage_events = [
            e for e in events_1 + events_2 + events_3 if isinstance(e, UsageEvent)
        ]
        assert len(usage_events) == 1
        assert usage_events[0].input_tokens == 5
        assert usage_events[0].cache_read_tokens == 1000

    def test_different_msg_ids_emit_separate_usage(self) -> None:
        seen: set[str] = set()
        for i, msg_id in enumerate(["msg_a", "msg_b"]):
            line = json.dumps(
                {
                    "type": "assistant",
                    "message": {
                        "id": msg_id,
                        "role": "assistant",
                        "content": [{"type": "text", "text": f"turn {i}"}],
                        "usage": {
                            "input_tokens": 10 * (i + 1),
                            "output_tokens": 20,
                        },
                    },
                }
            )
            events = parse_ndjson_line(line, seen_msg_ids=seen)
            usage = [e for e in events if isinstance(e, UsageEvent)]
            assert len(usage) == 1

    def test_no_seen_set_always_emits(self) -> None:
        """Without a shared seen_msg_ids, every call emits usage."""
        msg_id = "msg_no_dedup"
        line = json.dumps(
            {
                "type": "assistant",
                "message": {
                    "id": msg_id,
                    "role": "assistant",
                    "content": [{"type": "text", "text": "hi"}],
                    "usage": {"input_tokens": 1, "output_tokens": 2},
                },
            }
        )
        e1 = parse_ndjson_line(line)
        e2 = parse_ndjson_line(line)
        assert len([e for e in e1 if isinstance(e, UsageEvent)]) == 1
        assert len([e for e in e2 if isinstance(e, UsageEvent)]) == 1


# ===================================================================
# Full Cursor stream integration
# ===================================================================


class TestFullCursorStream:
    """Parse a complete Cursor NDJSON stream line-by-line."""

    def test_full_stream(self) -> None:
        lines = [
            CURSOR_SYSTEM,
            CURSOR_ASSISTANT_TEXT,
            CURSOR_ASSISTANT_TOOL_USE,
            json.dumps(
                {
                    "type": "user",
                    "message": {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": "toolu_abc123",
                                "content": "...file contents...",
                            }
                        ],
                    },
                }
            ),
            CURSOR_RESULT,
        ]
        all_events: list[object] = []
        for line in lines:
            all_events.extend(parse_ndjson_line(line, cursor=True))

        # system → 0, assistant text → TextEvent,
        # assistant tool → ToolUseEvent (readToolCall → Read),
        # user → ToolResultEvent, result → ResultEvent
        assert len(all_events) == 4
        assert isinstance(all_events[0], TextEvent)
        assert isinstance(all_events[1], ToolUseEvent)
        assert all_events[1].tool_name == "Read"
        assert isinstance(all_events[2], ToolResultEvent)
        assert isinstance(all_events[3], ResultEvent)
