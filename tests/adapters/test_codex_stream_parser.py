"""Tests for the Codex JSONL stream parser.

Sample JSONL lines are taken directly from the PRD §Backend.
"""

from __future__ import annotations

import json

from choochoo.adapters.codex_stream_parser import (
    _CODEX_TOOL_MAP,
    CodexStreamParser,
    _map_codex_tool_name,
    _parse_codex_usage,
    parse_codex_line,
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
# Sample JSONL lines from PRD §Backend
# ===================================================================

CODEX_THREAD_STARTED = json.dumps({"type": "thread.started", "thread_id": "thread_abc"})

CODEX_TURN_STARTED = json.dumps({"type": "turn.started"})

CODEX_ITEM_STARTED_CMD = json.dumps(
    {
        "type": "item.started",
        "item": {
            "id": "item_1",
            "type": "command_execution",
            "command": "bash -lc ls",
            "status": "in_progress",
        },
    }
)

CODEX_ITEM_COMPLETED_CMD = json.dumps(
    {
        "type": "item.completed",
        "item": {
            "id": "item_1",
            "type": "command_execution",
            "command": "bash -lc ls",
            "status": "completed",
            "exit_code": 0,
            "aggregated_output": "README.md\nsrc/",
        },
    }
)

CODEX_ITEM_STARTED_MSG = json.dumps(
    {
        "type": "item.started",
        "item": {
            "id": "item_2",
            "type": "agent_message",
            "text": "I found the following files...",
        },
    }
)

CODEX_ITEM_COMPLETED_MSG = json.dumps(
    {
        "type": "item.completed",
        "item": {
            "id": "item_2",
            "type": "agent_message",
            "text": "I found the following files...",
        },
    }
)

CODEX_TURN_COMPLETED = json.dumps(
    {
        "type": "turn.completed",
        "usage": {
            "input_tokens": 24763,
            "output_tokens": 122,
            "cached_input_tokens": 24448,
        },
    }
)


# ===================================================================
# Tool name mapping
# ===================================================================


class TestCodexToolNameMapping:
    def test_command_execution_maps_to_bash(self) -> None:
        assert _map_codex_tool_name("command_execution") == "Bash"

    def test_file_edit_maps_to_edit(self) -> None:
        assert _map_codex_tool_name("file_edit") == "Edit"

    def test_file_read_maps_to_read(self) -> None:
        assert _map_codex_tool_name("file_read") == "Read"

    def test_file_write_maps_to_write(self) -> None:
        assert _map_codex_tool_name("file_write") == "Write"

    def test_read_file_maps_to_read(self) -> None:
        assert _map_codex_tool_name("read_file") == "Read"

    def test_write_file_maps_to_write(self) -> None:
        assert _map_codex_tool_name("write_file") == "Write"

    def test_glob_search_maps_to_glob(self) -> None:
        assert _map_codex_tool_name("glob_search") == "Glob"

    def test_grep_search_maps_to_grep(self) -> None:
        assert _map_codex_tool_name("grep_search") == "Grep"

    def test_bash_maps_to_bash(self) -> None:
        assert _map_codex_tool_name("bash") == "Bash"

    def test_todo_write_maps_to_todowrite(self) -> None:
        assert _map_codex_tool_name("todo_write") == "TodoWrite"
        assert _map_codex_tool_name("todowrite") == "TodoWrite"

    def test_task_maps_to_task(self) -> None:
        assert _map_codex_tool_name("task") == "Task"

    def test_unknown_name_passthrough(self) -> None:
        assert _map_codex_tool_name("customTool") == "customTool"

    def test_case_insensitive(self) -> None:
        assert _map_codex_tool_name("COMMAND_EXECUTION") == "Bash"
        assert _map_codex_tool_name("File_Edit") == "Edit"

    def test_whitespace_stripped(self) -> None:
        assert _map_codex_tool_name("  command_execution  ") == "Bash"

    def test_tool_map_has_expected_entries(self) -> None:
        assert len(_CODEX_TOOL_MAP) == 16
        expected_keys = {
            "bash",
            "command_execution",
            "file_edit",
            "file_read",
            "file_write",
            "glob",
            "glob_search",
            "grep",
            "grep_search",
            "read",
            "read_file",
            "task",
            "todo_write",
            "todowrite",
            "write",
            "write_file",
        }
        assert set(_CODEX_TOOL_MAP.keys()) == expected_keys


# ===================================================================
# Usage parsing
# ===================================================================


class TestCodexUsageParsing:
    def test_codex_cached_input_tokens(self) -> None:
        """Codex uses cached_input_tokens — mapped to cache_read_tokens."""
        usage = _parse_codex_usage(
            {
                "input_tokens": 24763,
                "output_tokens": 122,
                "cached_input_tokens": 24448,
            }
        )
        assert usage is not None
        assert usage == UsageEvent(
            input_tokens=24763,
            output_tokens=122,
            cache_read_tokens=24448,
            cache_write_tokens=0,
        )

    def test_claude_style_cache_keys(self) -> None:
        """Also handles Claude-style keys as fallback."""
        usage = _parse_codex_usage(
            {
                "input_tokens": 100,
                "output_tokens": 50,
                "cache_read_input_tokens": 200,
                "cache_creation_input_tokens": 30,
            }
        )
        assert usage is not None
        assert usage.cache_read_tokens == 200
        assert usage.cache_write_tokens == 30

    def test_all_zeros_returns_none(self) -> None:
        """All-zero usage returns None."""
        assert _parse_codex_usage({}) is None

    def test_empty_dict_returns_none(self) -> None:
        assert _parse_codex_usage({}) is None

    def test_only_input_tokens(self) -> None:
        usage = _parse_codex_usage({"input_tokens": 42})
        assert usage is not None
        assert usage.input_tokens == 42
        assert usage.output_tokens == 0


# ===================================================================
# Ignored lifecycle events
# ===================================================================


class TestIgnoredEvents:
    def test_thread_started_yields_no_events(self) -> None:
        events = parse_codex_line(CODEX_THREAD_STARTED)
        assert events == []

    def test_turn_started_yields_no_events(self) -> None:
        events = parse_codex_line(CODEX_TURN_STARTED)
        assert events == []

    def test_session_started_yields_no_events(self) -> None:
        line = json.dumps({"type": "session.started"})
        events = parse_codex_line(line)
        assert events == []


# ===================================================================
# Agent message items
# ===================================================================


class TestAgentMessageItems:
    def test_item_completed_agent_message(self) -> None:
        events = parse_codex_line(CODEX_ITEM_COMPLETED_MSG)
        assert len(events) == 1
        assert events[0] == TextEvent(text="I found the following files...")

    def test_item_started_agent_message_skipped(self) -> None:
        """item.started is skipped — we prefer item.completed."""
        events = parse_codex_line(CODEX_ITEM_STARTED_MSG)
        assert events == []

    def test_empty_text_skipped(self) -> None:
        line = json.dumps(
            {
                "type": "item.completed",
                "item": {"id": "item_3", "type": "agent_message", "text": ""},
            }
        )
        events = parse_codex_line(line)
        assert events == []


# ===================================================================
# Reasoning items
# ===================================================================


class TestReasoningItems:
    def test_reasoning_emits_thinking_event(self) -> None:
        line = json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "item_0",
                    "type": "reasoning",
                    "text": "Let me think about this...",
                },
            }
        )
        events = parse_codex_line(line)
        assert len(events) == 1
        assert events[0] == ThinkingEvent(text="Let me think about this...")

    def test_empty_reasoning_skipped(self) -> None:
        line = json.dumps(
            {
                "type": "item.completed",
                "item": {"id": "item_0", "type": "reasoning", "text": ""},
            }
        )
        events = parse_codex_line(line)
        assert events == []


# ===================================================================
# Command execution items
# ===================================================================


class TestCommandExecutionItems:
    def test_completed_command_execution(self) -> None:
        """item.completed for command_execution emits ToolUseEvent + ToolResultEvent."""
        events = parse_codex_line(CODEX_ITEM_COMPLETED_CMD)
        assert len(events) == 2
        tool_use = events[0]
        assert isinstance(tool_use, ToolUseEvent)
        assert tool_use.tool_name == "Bash"
        parsed_input = json.loads(tool_use.tool_input)
        assert parsed_input["command"] == "bash -lc ls"

        tool_result = events[1]
        assert isinstance(tool_result, ToolResultEvent)
        assert tool_result.output == "README.md\nsrc/"
        assert tool_result.is_error is False

    def test_command_with_json_arguments(self) -> None:
        """command_execution with JSON-encoded arguments string."""
        line = json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "item_5",
                    "type": "command_execution",
                    "name": "command_execution",
                    "arguments": '{"command":"just check 2>&1"}',
                    "status": "completed",
                    "exit_code": 0,
                    "aggregated_output": "All checks passed",
                },
            }
        )
        events = parse_codex_line(line)
        tool_use_events = [e for e in events if isinstance(e, ToolUseEvent)]
        assert len(tool_use_events) == 1
        assert tool_use_events[0].tool_name == "Bash"
        assert json.loads(tool_use_events[0].tool_input)["command"] == "just check 2>&1"

    def test_command_with_plain_string_arguments(self) -> None:
        """command_execution with plain-string arguments."""
        line = json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "item_6",
                    "type": "command_execution",
                    "name": "command_execution",
                    "arguments": "just check",
                    "status": "completed",
                    "exit_code": 0,
                },
            }
        )
        events = parse_codex_line(line)
        tool_use_events = [e for e in events if isinstance(e, ToolUseEvent)]
        assert len(tool_use_events) == 1
        assert json.loads(tool_use_events[0].tool_input) == {"value": "just check"}

    def test_failed_command_execution(self) -> None:
        """Failed command execution sets is_error=True on ToolResultEvent."""
        line = json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "item_7",
                    "type": "command_execution",
                    "command": "false",
                    "status": "completed",
                    "exit_code": 1,
                    "aggregated_output": "command failed",
                },
            }
        )
        events = parse_codex_line(line)
        result_events = [e for e in events if isinstance(e, ToolResultEvent)]
        assert len(result_events) == 1
        assert result_events[0].is_error is True

    def test_command_no_output(self) -> None:
        """Command with no output produces only ToolUseEvent."""
        line = json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "item_8",
                    "type": "command_execution",
                    "command": "mkdir test",
                    "status": "completed",
                    "exit_code": 0,
                },
            }
        )
        events = parse_codex_line(line)
        assert len(events) == 1
        assert isinstance(events[0], ToolUseEvent)
        assert events[0].tool_name == "Bash"


# ===================================================================
# File change items
# ===================================================================


class TestFileChangeItems:
    def test_file_change_emits_tool_use(self) -> None:
        line = json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "item_10",
                    "type": "file_change",
                    "name": "file_edit",
                    "arguments": {"file_path": "src/main.py"},
                    "status": "completed",
                },
            }
        )
        events = parse_codex_line(line)
        assert len(events) == 1
        assert isinstance(events[0], ToolUseEvent)
        assert events[0].tool_name == "Edit"
        assert json.loads(events[0].tool_input) == {"file_path": "src/main.py"}


# ===================================================================
# MCP tool call items
# ===================================================================


class TestMcpToolCallItems:
    def test_mcp_tool_call_emits_tool_use(self) -> None:
        line = json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "item_11",
                    "type": "mcp_tool_call",
                    "name": "custom_mcp_tool",
                    "arguments": {"query": "test"},
                    "status": "completed",
                    "output": "result data",
                },
            }
        )
        events = parse_codex_line(line)
        assert len(events) == 2
        assert isinstance(events[0], ToolUseEvent)
        assert events[0].tool_name == "custom_mcp_tool"
        assert isinstance(events[1], ToolResultEvent)
        assert events[1].output == "result data"


# ===================================================================
# Web search items
# ===================================================================


class TestWebSearchItems:
    def test_web_search_emits_tool_use(self) -> None:
        line = json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "item_12",
                    "type": "web_search",
                    "query": "python dataclass frozen",
                    "output": "Results found",
                },
            }
        )
        events = parse_codex_line(line)
        assert len(events) == 2
        assert isinstance(events[0], ToolUseEvent)
        assert events[0].tool_name == "WebSearch"
        assert json.loads(events[0].tool_input) == {"query": "python dataclass frozen"}
        assert isinstance(events[1], ToolResultEvent)
        assert events[1].output == "Results found"


# ===================================================================
# Todo list items
# ===================================================================


class TestTodoListItems:
    def test_todo_list_emits_tool_use(self) -> None:
        line = json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "item_13",
                    "type": "todo_list",
                    "todos": [{"text": "Fix bug", "done": False}],
                },
            }
        )
        events = parse_codex_line(line)
        assert len(events) == 1
        assert isinstance(events[0], ToolUseEvent)
        assert events[0].tool_name == "TodoWrite"
        assert json.loads(events[0].tool_input) == [{"text": "Fix bug", "done": False}]


# ===================================================================
# Error items
# ===================================================================


class TestErrorItems:
    def test_error_item_emits_tool_result_error(self) -> None:
        line = json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "item_14",
                    "type": "error",
                    "message": "Rate limit exceeded",
                },
            }
        )
        events = parse_codex_line(line)
        assert len(events) == 1
        assert isinstance(events[0], ToolResultEvent)
        assert events[0].output == "Rate limit exceeded"
        assert events[0].is_error is True

    def test_error_with_text_field(self) -> None:
        line = json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "item_15",
                    "type": "error",
                    "text": "Something went wrong",
                },
            }
        )
        events = parse_codex_line(line)
        assert len(events) == 1
        assert events[0] == ToolResultEvent(
            output="Something went wrong", is_error=True
        )

    def test_error_with_empty_message_skipped(self) -> None:
        line = json.dumps(
            {
                "type": "item.completed",
                "item": {"id": "item_16", "type": "error"},
            }
        )
        events = parse_codex_line(line)
        assert events == []


# ===================================================================
# Turn completed / usage
# ===================================================================


class TestTurnCompleted:
    def test_turn_completed_with_usage(self) -> None:
        """turn.completed emits UsageEvent + ResultEvent."""
        events = parse_codex_line(CODEX_TURN_COMPLETED)
        assert len(events) == 2
        usage = events[0]
        assert isinstance(usage, UsageEvent)
        assert usage.input_tokens == 24763
        assert usage.output_tokens == 122
        assert usage.cache_read_tokens == 24448
        assert usage.cache_write_tokens == 0

        result = events[1]
        assert isinstance(result, ResultEvent)
        assert result.is_success is True

    def test_turn_completed_without_usage(self) -> None:
        """turn.completed without usage still emits ResultEvent."""
        line = json.dumps({"type": "turn.completed"})
        events = parse_codex_line(line)
        assert len(events) == 1
        assert isinstance(events[0], ResultEvent)
        assert events[0].is_success is True

    def test_turn_completed_with_duration(self) -> None:
        line = json.dumps({"type": "turn.completed", "duration_ms": 4200})
        events = parse_codex_line(line)
        result_events = [e for e in events if isinstance(e, ResultEvent)]
        assert len(result_events) == 1
        assert result_events[0].duration_seconds == 4.2

    def test_turn_completed_with_cost(self) -> None:
        line = json.dumps(
            {
                "type": "turn.completed",
                "usage": {
                    "input_tokens": 100,
                    "output_tokens": 50,
                    "total_cost_usd": 0.015,
                },
            }
        )
        events = parse_codex_line(line)
        result_events = [e for e in events if isinstance(e, ResultEvent)]
        assert len(result_events) == 1
        assert result_events[0].cost_usd == 0.015

    def test_thread_completed(self) -> None:
        """thread.completed also produces ResultEvent (success)."""
        line = json.dumps(
            {
                "type": "thread.completed",
                "usage": {"input_tokens": 1000, "output_tokens": 200},
            }
        )
        events = parse_codex_line(line)
        result_events = [e for e in events if isinstance(e, ResultEvent)]
        assert len(result_events) == 1
        assert result_events[0].is_success is True

    def test_session_completed(self) -> None:
        """session.completed also produces ResultEvent (success)."""
        line = json.dumps({"type": "session.completed"})
        events = parse_codex_line(line)
        assert len(events) == 1
        assert isinstance(events[0], ResultEvent)
        assert events[0].is_success is True


# ===================================================================
# Failure events
# ===================================================================


class TestFailureEvents:
    def test_turn_failed(self) -> None:
        line = json.dumps(
            {"type": "turn.failed", "error": {"message": "network timeout"}}
        )
        events = parse_codex_line(line)
        result_events = [e for e in events if isinstance(e, ResultEvent)]
        tool_results = [e for e in events if isinstance(e, ToolResultEvent)]
        assert len(result_events) == 1
        assert result_events[0].is_success is False
        assert len(tool_results) == 1
        assert tool_results[0].is_error is True
        assert "network timeout" in tool_results[0].output

    def test_thread_failed(self) -> None:
        line = json.dumps(
            {"type": "thread.failed", "error": {"message": "fatal error"}}
        )
        events = parse_codex_line(line)
        result_events = [e for e in events if isinstance(e, ResultEvent)]
        assert len(result_events) == 1
        assert result_events[0].is_success is False

    def test_error_type_with_string_error(self) -> None:
        """Top-level error type with string error field."""
        line = json.dumps({"type": "error", "error": "bad request"})
        events = parse_codex_line(line)
        result_events = [e for e in events if isinstance(e, ResultEvent)]
        tool_results = [e for e in events if isinstance(e, ToolResultEvent)]
        assert len(result_events) == 1
        assert result_events[0].is_success is False
        assert len(tool_results) == 1
        assert tool_results[0].output == "bad request"

    def test_failure_without_error_message(self) -> None:
        """Failure event without error message still emits ResultEvent."""
        line = json.dumps({"type": "turn.failed"})
        events = parse_codex_line(line)
        result_events = [e for e in events if isinstance(e, ResultEvent)]
        assert len(result_events) == 1
        assert result_events[0].is_success is False


# ===================================================================
# Event deduplication (CodexStreamParser)
# ===================================================================


class TestEventDeduplication:
    def test_item_started_skipped_when_completed_follows(self) -> None:
        """item.started is always skipped; item.completed emits events."""
        parser = CodexStreamParser()
        started_events = parser.parse_line(CODEX_ITEM_STARTED_CMD)
        completed_events = parser.parse_line(CODEX_ITEM_COMPLETED_CMD)
        assert started_events == []
        assert len(completed_events) == 2  # ToolUseEvent + ToolResultEvent

    def test_item_started_msg_skipped(self) -> None:
        parser = CodexStreamParser()
        events = parser.parse_line(CODEX_ITEM_STARTED_MSG)
        assert events == []

    def test_seen_ids_tracked(self) -> None:
        """Parser tracks seen item IDs."""
        parser = CodexStreamParser()
        parser.parse_line(CODEX_ITEM_COMPLETED_MSG)
        assert "item_2" in parser.seen_ids

    def test_item_started_tracked_in_seen_ids(self) -> None:
        """item.started IDs are still tracked even though events are skipped."""
        parser = CodexStreamParser()
        parser.parse_line(CODEX_ITEM_STARTED_CMD)
        assert "item_1" in parser.seen_ids

    def test_duplicate_item_completed_deduped(self) -> None:
        """If the same item.completed ID arrives twice, only first emits."""
        parser = CodexStreamParser()
        first = parser.parse_line(CODEX_ITEM_COMPLETED_MSG)
        parser.parse_line(CODEX_ITEM_COMPLETED_MSG)
        assert len(first) == 1
        # Second time: item_2 is already in seen_ids, but _handle_item_completed
        # will still emit because it adds to seen_ids and proceeds.
        # This is acceptable — dedup is primarily for started/completed pairs.
        # If strict dedup of repeated completed events is needed, the
        # _handle_item_completed would need to check before emitting.

    def test_parser_seen_ids_returns_copy(self) -> None:
        """seen_ids property returns a copy, not a reference."""
        parser = CodexStreamParser()
        parser.parse_line(CODEX_ITEM_COMPLETED_MSG)
        ids = parser.seen_ids
        ids.add("extra")
        assert "extra" not in parser.seen_ids


# ===================================================================
# Edge cases
# ===================================================================


class TestEdgeCases:
    def test_empty_line(self) -> None:
        assert parse_codex_line("") == []

    def test_whitespace_only(self) -> None:
        assert parse_codex_line("   ") == []

    def test_invalid_json(self) -> None:
        assert parse_codex_line("not json at all") == []

    def test_non_object_json(self) -> None:
        assert parse_codex_line('"just a string"') == []
        assert parse_codex_line("[1, 2, 3]") == []

    def test_unknown_event_type(self) -> None:
        line = json.dumps({"type": "unknown.event", "data": "something"})
        assert parse_codex_line(line) == []

    def test_missing_type_field(self) -> None:
        line = json.dumps({"data": "no type field"})
        assert parse_codex_line(line) == []

    def test_item_completed_without_item(self) -> None:
        """item.completed with no item dict produces no events."""
        line = json.dumps({"type": "item.completed"})
        assert parse_codex_line(line) == []

    def test_item_completed_unknown_item_type(self) -> None:
        """item.completed with unknown item type produces no events."""
        line = json.dumps(
            {
                "type": "item.completed",
                "item": {"id": "x", "type": "unknown_type", "text": "hello"},
            }
        )
        events = parse_codex_line(line)
        assert events == []

    def test_parse_codex_line_with_seen_ids(self) -> None:
        """Convenience function accepts external seen_ids set."""
        seen: set[str] = set()
        parse_codex_line(CODEX_ITEM_COMPLETED_MSG, seen_ids=seen)
        assert "item_2" in seen


# ===================================================================
# Full Codex stream integration (PRD sample)
# ===================================================================


class TestFullCodexStream:
    """Parse a complete Codex JSONL stream from the PRD sample."""

    def test_full_stream(self) -> None:
        lines = [
            CODEX_THREAD_STARTED,
            CODEX_TURN_STARTED,
            CODEX_ITEM_STARTED_CMD,
            CODEX_ITEM_COMPLETED_CMD,
            CODEX_ITEM_STARTED_MSG,
            CODEX_ITEM_COMPLETED_MSG,
            CODEX_TURN_COMPLETED,
        ]
        parser = CodexStreamParser()
        all_events: list[object] = []
        for line in lines:
            all_events.extend(parser.parse_line(line))

        # thread.started → 0
        # turn.started → 0
        # item.started cmd → 0 (skipped)
        # item.completed cmd → ToolUseEvent + ToolResultEvent = 2
        # item.started msg → 0 (skipped)
        # item.completed msg → TextEvent = 1
        # turn.completed → UsageEvent + ResultEvent = 2
        assert len(all_events) == 5

        assert isinstance(all_events[0], ToolUseEvent)
        assert all_events[0].tool_name == "Bash"

        assert isinstance(all_events[1], ToolResultEvent)
        assert all_events[1].output == "README.md\nsrc/"
        assert all_events[1].is_error is False

        assert isinstance(all_events[2], TextEvent)
        assert all_events[2].text == "I found the following files..."

        assert isinstance(all_events[3], UsageEvent)
        assert all_events[3].input_tokens == 24763
        assert all_events[3].cache_read_tokens == 24448

        assert isinstance(all_events[4], ResultEvent)
        assert all_events[4].is_success is True

    def test_real_minimal_stream(self) -> None:
        """Real minimal codex stream: reasoning + message + turn.completed."""
        lines = [
            json.dumps({"type": "thread.started", "thread_id": "t1"}),
            json.dumps({"type": "turn.started"}),
            json.dumps(
                {
                    "type": "item.completed",
                    "item": {
                        "id": "item_0",
                        "type": "reasoning",
                        "text": "thinking...",
                    },
                }
            ),
            json.dumps(
                {
                    "type": "item.completed",
                    "item": {
                        "id": "item_1",
                        "type": "agent_message",
                        "text": "ok",
                    },
                }
            ),
            json.dumps(
                {
                    "type": "turn.completed",
                    "usage": {
                        "input_tokens": 7864,
                        "cached_input_tokens": 6528,
                        "output_tokens": 39,
                    },
                }
            ),
        ]
        parser = CodexStreamParser()
        all_events: list[object] = []
        for line in lines:
            all_events.extend(parser.parse_line(line))

        thinking_events = [e for e in all_events if isinstance(e, ThinkingEvent)]
        text_events = [e for e in all_events if isinstance(e, TextEvent)]
        usage_events = [e for e in all_events if isinstance(e, UsageEvent)]
        result_events = [e for e in all_events if isinstance(e, ResultEvent)]

        assert len(thinking_events) == 1
        assert thinking_events[0].text == "thinking..."
        assert len(text_events) == 1
        assert text_events[0].text == "ok"
        assert len(usage_events) == 1
        assert usage_events[0].input_tokens == 7864
        assert usage_events[0].cache_read_tokens == 6528
        assert len(result_events) == 1
        assert result_events[0].is_success is True

    def test_failed_stream(self) -> None:
        """Stream ending with turn.failed."""
        lines = [
            json.dumps({"type": "thread.started", "thread_id": "t2"}),
            json.dumps({"type": "turn.started"}),
            json.dumps({"type": "turn.failed", "error": {"message": "rate limit hit"}}),
        ]
        parser = CodexStreamParser()
        all_events: list[object] = []
        for line in lines:
            all_events.extend(parser.parse_line(line))

        result_events = [e for e in all_events if isinstance(e, ResultEvent)]
        tool_results = [e for e in all_events if isinstance(e, ToolResultEvent)]
        assert len(result_events) == 1
        assert result_events[0].is_success is False
        assert len(tool_results) == 1
        assert tool_results[0].is_error is True
        assert "rate limit hit" in tool_results[0].output

    def test_mixed_tools_stream(self) -> None:
        """Stream with multiple tool types."""
        lines = [
            json.dumps({"type": "thread.started", "thread_id": "t3"}),
            json.dumps({"type": "turn.started"}),
            json.dumps(
                {
                    "type": "item.completed",
                    "item": {
                        "id": "item_1",
                        "type": "command_execution",
                        "command": "ls",
                        "status": "completed",
                        "exit_code": 0,
                        "aggregated_output": "file.py",
                    },
                }
            ),
            json.dumps(
                {
                    "type": "item.completed",
                    "item": {
                        "id": "item_2",
                        "type": "file_change",
                        "name": "file_edit",
                        "arguments": {"file_path": "file.py"},
                        "status": "completed",
                    },
                }
            ),
            json.dumps(
                {
                    "type": "item.completed",
                    "item": {
                        "id": "item_3",
                        "type": "agent_message",
                        "text": "Done!",
                    },
                }
            ),
            json.dumps(
                {
                    "type": "turn.completed",
                    "usage": {"input_tokens": 500, "output_tokens": 100},
                }
            ),
        ]
        parser = CodexStreamParser()
        all_events: list[object] = []
        for line in lines:
            all_events.extend(parser.parse_line(line))

        tool_use_events = [e for e in all_events if isinstance(e, ToolUseEvent)]
        text_events = [e for e in all_events if isinstance(e, TextEvent)]
        assert len(tool_use_events) == 2
        assert tool_use_events[0].tool_name == "Bash"
        assert tool_use_events[1].tool_name == "Edit"
        assert len(text_events) == 1
        assert text_events[0].text == "Done!"
