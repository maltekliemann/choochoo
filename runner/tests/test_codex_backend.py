"""Tests for the Codex CLI subprocess backend."""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
from io import StringIO
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from rich.console import Console

from choochoo.backends.codex import CodexBackend
from choochoo.events import ResultEvent, TextEvent, ToolResultEvent, ToolUseEvent, UsageEvent
from choochoo.output_formatter import RichOutputFormatter, Verbosity


class TestCodexBackendAvailability:
    """Tests for is_available() checking $PATH."""

    def test_is_available_returns_bool(self) -> None:
        """is_available returns a boolean value."""
        backend = CodexBackend()
        result = backend.is_available()
        assert isinstance(result, bool)

    def test_is_available_matches_shutil(self) -> None:
        """is_available agrees with shutil.which."""
        backend = CodexBackend()
        expected = shutil.which("codex") is not None
        assert backend.is_available() == expected

    @patch("choochoo.backends.codex.shutil.which", return_value="/usr/bin/codex")
    def test_is_available_true_when_found(self, mock_which: MagicMock) -> None:
        """is_available returns True when codex is on PATH."""
        backend = CodexBackend()
        assert backend.is_available() is True
        mock_which.assert_called_once_with("codex")

    @patch("choochoo.backends.codex.shutil.which", return_value=None)
    def test_is_available_false_when_not_found(self, mock_which: MagicMock) -> None:
        """is_available returns False when codex is not on PATH."""
        backend = CodexBackend()
        assert backend.is_available() is False
        mock_which.assert_called_once_with("codex")


class TestCommandConstruction:
    """Tests for command construction in launch()."""

    async def test_default_command_flags(self) -> None:
        """Default launch constructs command with expected flags."""
        backend = CodexBackend()
        captured_cmd: list[str] = []

        async def fake_exec(*args: str, **kwargs: object) -> MagicMock:
            captured_cmd.extend(args)
            return _make_process()

        with patch("choochoo.backends.codex.asyncio.create_subprocess_exec", side_effect=fake_exec):
            async for _ in backend.launch("test prompt", "/tmp", []):
                pass

        assert captured_cmd[0] == "codex"
        assert captured_cmd[1] == "exec"
        assert "--json" in captured_cmd
        assert captured_cmd[-1] == "test prompt"

    async def test_extra_args_come_before_prompt(self) -> None:
        """Extra args are inserted before the final prompt argument."""
        backend = CodexBackend()
        captured_cmd: list[str] = []

        async def fake_exec(*args: str, **kwargs: object) -> MagicMock:
            captured_cmd.extend(args)
            return _make_process()

        with patch("choochoo.backends.codex.asyncio.create_subprocess_exec", side_effect=fake_exec):
            async for _ in backend.launch("prompt text", "/tmp", ["--full-auto"]):
                pass

        assert "--full-auto" in captured_cmd
        assert captured_cmd[-1] == "prompt text"
        assert captured_cmd.index("--full-auto") < len(captured_cmd) - 1


class TestSubprocessLaunch:
    """Tests for subprocess launch with mocked asyncio.create_subprocess_exec."""

    async def test_subprocess_launched_with_pipe(self) -> None:
        """create_subprocess_exec is called with PIPE for stdout and stderr."""
        backend = CodexBackend()
        captured_kwargs: dict[str, object] = {}

        async def fake_exec(*args: str, **kwargs: object) -> MagicMock:
            captured_kwargs.update(kwargs)
            return _make_process()

        with patch("choochoo.backends.codex.asyncio.create_subprocess_exec", side_effect=fake_exec):
            async for _ in backend.launch("prompt", "/work", []):
                pass

        assert captured_kwargs["stdout"] == asyncio.subprocess.PIPE
        assert captured_kwargs["stderr"] == asyncio.subprocess.PIPE

    async def test_subprocess_cwd_passed(self) -> None:
        """create_subprocess_exec receives the correct cwd."""
        backend = CodexBackend()
        captured_kwargs: dict[str, object] = {}

        async def fake_exec(*args: str, **kwargs: object) -> MagicMock:
            captured_kwargs.update(kwargs)
            return _make_process()

        with patch("choochoo.backends.codex.asyncio.create_subprocess_exec", side_effect=fake_exec):
            async for _ in backend.launch("prompt", "/my/project", []):
                pass

        assert captured_kwargs["cwd"] == "/my/project"

    async def test_process_wait_called(self) -> None:
        """proc.wait() is called after consuming events."""
        backend = CodexBackend()
        proc = _make_process()

        async def fake_exec(*args: str, **kwargs: object) -> MagicMock:
            return proc

        with patch("choochoo.backends.codex.asyncio.create_subprocess_exec", side_effect=fake_exec):
            async for _ in backend.launch("prompt", "/tmp", []):
                pass

        proc.wait.assert_awaited_once()


class TestEventStreaming:
    """Tests for event streaming and translation from codex JSONL."""

    async def test_item_completed_agent_message_emits_text_event(self) -> None:
        """Nested item.completed agent_message text is surfaced as TextEvent."""
        backend = CodexBackend()
        ndjson_line = json.dumps(
            {
                "type": "item.completed",
                "item": {"id": "item_1", "type": "agent_message", "text": "ok"},
            }
        )
        proc = _make_process_with_ndjson([ndjson_line])

        with patch(
            "choochoo.backends.codex.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        text_events = [e for e in events if isinstance(e, TextEvent)]
        assert len(text_events) == 1
        assert text_events[0].text == "ok"

    async def test_item_completed_reasoning_emits_text_event(self) -> None:
        """Nested item.completed reasoning text is surfaced as TextEvent."""
        backend = CodexBackend()
        ndjson_line = json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "item_0",
                    "type": "reasoning",
                    "text": "**Confirming simple acknowledgment**",
                },
            }
        )
        proc = _make_process_with_ndjson([ndjson_line])

        with patch(
            "choochoo.backends.codex.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        text_events = [e for e in events if isinstance(e, TextEvent)]
        assert len(text_events) == 1
        assert "Confirming simple acknowledgment" in text_events[0].text

    async def test_text_event_streamed(self) -> None:
        """A codex text delta line is parsed into a TextEvent."""
        backend = CodexBackend()
        ndjson_line = json.dumps({"type": "output_text.delta", "delta": "Hello world"})
        proc = _make_process_with_ndjson([ndjson_line])

        with patch(
            "choochoo.backends.codex.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        text_events = [e for e in events if isinstance(e, TextEvent)]
        assert len(text_events) == 1
        assert text_events[0].text == "Hello world"

    async def test_command_execution_with_json_string_arguments_maps_to_bash(self) -> None:
        """command_execution events with JSON-string args map to Bash tool events."""
        backend = CodexBackend()
        ndjson_line = json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "item_2",
                    "type": "command_execution",
                    "name": "command_execution",
                    "arguments": '{"command":"just check 2>&1"}',
                },
            }
        )
        proc = _make_process_with_ndjson([ndjson_line])

        with patch(
            "choochoo.backends.codex.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        tool_events = [e for e in events if isinstance(e, ToolUseEvent)]
        assert len(tool_events) == 1
        assert tool_events[0].name == "Bash"
        assert tool_events[0].input.get("command") == "just check 2>&1"

    async def test_command_execution_with_plain_string_arguments_maps_to_bash(self) -> None:
        """command_execution events with plain-string args still map to Bash command detail."""
        backend = CodexBackend()
        ndjson_line = json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "item_2",
                    "type": "command_execution",
                    "name": "command_execution",
                    "arguments": "just check",
                },
            }
        )
        proc = _make_process_with_ndjson([ndjson_line])

        with patch(
            "choochoo.backends.codex.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        tool_events = [e for e in events if isinstance(e, ToolUseEvent)]
        assert len(tool_events) == 1
        assert tool_events[0].name == "Bash"
        assert tool_events[0].input.get("command") == "just check"

    async def test_read_file_tool_call_maps_path_to_file_path(self) -> None:
        """read_file style events map to Read with normalized file_path input."""
        backend = CodexBackend()
        ndjson_line = json.dumps(
            {
                "type": "tool.call",
                "tool_name": "read_file",
                "arguments": {"path": "/tmp/example.py"},
            }
        )
        proc = _make_process_with_ndjson([ndjson_line])

        with patch(
            "choochoo.backends.codex.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        tool_events = [e for e in events if isinstance(e, ToolUseEvent)]
        assert len(tool_events) == 1
        assert tool_events[0].name == "Read"
        assert tool_events[0].input.get("file_path") == "/tmp/example.py"

    async def test_tool_use_deduped_when_call_and_item_completed_share_id(self) -> None:
        """A tool call reported in both tool.call and item.completed should emit one ToolUseEvent."""
        backend = CodexBackend()
        lines = [
            json.dumps(
                {
                    "type": "tool.call",
                    "id": "toolu_123",
                    "tool_name": "bash",
                    "arguments": {"command": "rg --files"},
                }
            ),
            json.dumps(
                {
                    "type": "item.completed",
                    "item": {
                        "id": "toolu_123",
                        "type": "command_execution",
                        "name": "command_execution",
                        "arguments": {"command": "rg --files"},
                    },
                }
            ),
        ]
        proc = _make_process_with_ndjson(lines)

        with patch(
            "choochoo.backends.codex.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        tool_events = [e for e in events if isinstance(e, ToolUseEvent)]
        assert len(tool_events) == 1
        assert tool_events[0].name == "Bash"
        assert tool_events[0].input.get("command") == "rg --files"

    async def test_repeated_same_command_with_different_ids_is_not_deduped(self) -> None:
        """Two real tool calls with different IDs should still emit two ToolUseEvents."""
        backend = CodexBackend()
        lines = [
            json.dumps(
                {
                    "type": "tool.call",
                    "id": "toolu_1",
                    "tool_name": "bash",
                    "arguments": {"command": "rg --files"},
                }
            ),
            json.dumps(
                {
                    "type": "tool.call",
                    "id": "toolu_2",
                    "tool_name": "bash",
                    "arguments": {"command": "rg --files"},
                }
            ),
        ]
        proc = _make_process_with_ndjson(lines)

        with patch(
            "choochoo.backends.codex.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        tool_events = [e for e in events if isinstance(e, ToolUseEvent)]
        assert len(tool_events) == 2

    async def test_tool_result_event_does_not_emit_tool_use(self) -> None:
        """tool.result messages should emit ToolResultEvent only, not ToolUseEvent."""
        backend = CodexBackend()
        ndjson_line = json.dumps(
            {
                "type": "tool.result",
                "tool_name": "bash",
                "output": "ok",
            }
        )
        proc = _make_process_with_ndjson([ndjson_line])

        with patch(
            "choochoo.backends.codex.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        tool_use_events = [e for e in events if isinstance(e, ToolUseEvent)]
        tool_result_events = [e for e in events if isinstance(e, ToolResultEvent)]
        assert tool_use_events == []
        assert len(tool_result_events) == 1
        assert tool_result_events[0].content == "ok"

    async def test_codex_text_event_renders_speech_emoji_in_verbose_rich_output(self) -> None:
        """Codex text lines render as RichOutputFormatter speech events in VERBOSE mode."""
        backend = CodexBackend()
        ndjson_line = json.dumps({"type": "output_text.delta", "delta": "hello from codex"})
        proc = _make_process_with_ndjson([ndjson_line])

        with patch(
            "choochoo.backends.codex.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        out = StringIO()
        formatter = RichOutputFormatter(
            verbosity=Verbosity.VERBOSE,
            console=Console(file=out, force_terminal=False),
            show_timestamps=False,
        )
        for event in events:
            formatter.handle(event)

        rendered = out.getvalue()
        assert "🗣️ hello from codex" in rendered

    async def test_codex_command_execution_renders_wrench_emoji_with_command(self) -> None:
        """Codex command_execution renders as Bash with wrench emoji and command detail."""
        backend = CodexBackend()
        ndjson_line = json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "item_2",
                    "type": "command_execution",
                    "name": "command_execution",
                    "arguments": '{"command":"just check 2>&1"}',
                },
            }
        )
        proc = _make_process_with_ndjson([ndjson_line])

        with patch(
            "choochoo.backends.codex.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        out = StringIO()
        formatter = RichOutputFormatter(
            verbosity=Verbosity.VERBOSE,
            console=Console(file=out, force_terminal=False),
            show_timestamps=False,
        )
        for event in events:
            formatter.handle(event)

        rendered = out.getvalue()
        assert "🔧 Bash" in rendered
        assert "just check 2>&1" in rendered

    async def test_usage_and_result_events_streamed(self) -> None:
        """A completion event with usage maps to UsageEvent and ResultEvent."""
        backend = CodexBackend()
        ndjson_line = json.dumps(
            {
                "type": "turn.completed",
                "duration_ms": 4200,
                "usage": {
                    "input_tokens": 123,
                    "output_tokens": 45,
                    "cache_read_input_tokens": 7,
                    "cache_creation_input_tokens": 3,
                    "total_cost_usd": 0.015,
                },
            }
        )
        proc = _make_process_with_ndjson([ndjson_line])

        with patch(
            "choochoo.backends.codex.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        usage_events = [e for e in events if isinstance(e, UsageEvent)]
        result_events = [e for e in events if isinstance(e, ResultEvent)]
        assert len(usage_events) == 1
        assert usage_events[0].input_tokens == 123
        assert usage_events[0].output_tokens == 45
        assert len(result_events) == 1
        assert result_events[0].success is True
        assert result_events[0].duration_ms == 4200
        assert result_events[0].total_cost_usd == 0.015

    async def test_real_minimal_stream_shape_emits_text_usage_and_result(self) -> None:
        """Real codex item.completed + turn.completed shapes produce visible events."""
        backend = CodexBackend()
        lines = [
            json.dumps({"type": "thread.started", "thread_id": "t1"}),
            json.dumps({"type": "turn.started"}),
            json.dumps(
                {
                    "type": "item.completed",
                    "item": {"id": "item_0", "type": "reasoning", "text": "thinking"},
                }
            ),
            json.dumps(
                {
                    "type": "item.completed",
                    "item": {"id": "item_1", "type": "agent_message", "text": "ok"},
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
        proc = _make_process_with_ndjson(lines)

        with patch(
            "choochoo.backends.codex.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        text_events = [e for e in events if isinstance(e, TextEvent)]
        usage_events = [e for e in events if isinstance(e, UsageEvent)]
        result_events = [e for e in events if isinstance(e, ResultEvent)]
        assert [e.text for e in text_events] == ["thinking", "ok"]
        assert len(usage_events) == 1
        assert usage_events[0].input_tokens == 7864
        assert usage_events[0].cache_read_tokens == 6528
        assert usage_events[0].output_tokens == 39
        assert len(result_events) == 1
        assert result_events[0].success is True

    async def test_failed_turn_emits_failure_result(self) -> None:
        """Failure events map to a failing ResultEvent and tool-result error details."""
        backend = CodexBackend()
        ndjson_line = json.dumps({"type": "turn.failed", "error": {"message": "network timeout"}})
        proc = _make_process_with_ndjson([ndjson_line])

        with patch(
            "choochoo.backends.codex.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        result_events = [e for e in events if isinstance(e, ResultEvent)]
        tool_results = [e for e in events if isinstance(e, ToolResultEvent)]
        assert len(result_events) == 1
        assert result_events[0].success is False
        assert len(tool_results) == 1
        assert tool_results[0].is_error is True
        assert "network timeout" in tool_results[0].content

    async def test_unknown_event_is_ignored(self) -> None:
        """Unknown codex event types do not crash and yield no events."""
        backend = CodexBackend()
        ndjson_line = json.dumps({"type": "thread.started", "thread_id": "abc"})
        proc = _make_process_with_ndjson([ndjson_line])

        with patch(
            "choochoo.backends.codex.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        assert events == []


class TestErrorHandling:
    """Tests for non-zero exit code handling."""

    async def test_nonzero_exit_raises_runtime_error(self) -> None:
        """A non-zero exit code raises RuntimeError with stderr details."""
        backend = CodexBackend()
        proc = _make_process_with_ndjson([], returncode=1, stderr_content=b"something failed")

        with patch(
            "choochoo.backends.codex.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            with pytest.raises(RuntimeError, match="exited with code 1"):
                async for _ in backend.launch("prompt", "/tmp", []):
                    pass

    async def test_nonzero_exit_logs_error(self) -> None:
        """A non-zero exit code logs an error with stderr content."""
        backend = CodexBackend()
        proc = _make_process_with_ndjson([], returncode=1, stderr_content=b"something failed")

        logger = logging.getLogger("choochoo.backends.codex")
        messages: list[str] = []
        handler = logging.Handler()
        handler.emit = lambda record: messages.append(handler.format(record))  # type: ignore[assignment]
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
        original_level = logger.level
        logger.setLevel(logging.DEBUG)

        try:
            with patch(
                "choochoo.backends.codex.asyncio.create_subprocess_exec",
                side_effect=_fake_exec_returning(proc),
            ):
                with pytest.raises(RuntimeError):
                    async for _ in backend.launch("prompt", "/tmp", []):
                        pass

            error_msgs = [m for m in messages if "exited with code" in m]
            assert len(error_msgs) >= 1
            assert "1" in error_msgs[0]
            assert "something failed" in error_msgs[0]
        finally:
            logger.removeHandler(handler)
            logger.setLevel(original_level)

    async def test_nonzero_exit_still_yields_events_before_error(self) -> None:
        """Events are yielded before RuntimeError is raised on non-zero exit."""
        backend = CodexBackend()
        ndjson_line = json.dumps({"type": "output_text.delta", "delta": "partial output"})
        proc = _make_process_with_ndjson([ndjson_line], returncode=1, stderr_content=b"error")

        collected: list[object] = []
        with patch(
            "choochoo.backends.codex.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            with pytest.raises(RuntimeError):
                async for event in backend.launch("prompt", "/tmp", []):
                    collected.append(event)

        text_events = [e for e in collected if isinstance(e, TextEvent)]
        assert len(text_events) == 1
        assert text_events[0].text == "partial output"


# -- Helpers ------------------------------------------------------------------


def _fake_exec_returning(proc: MagicMock):
    """Return an async function that returns the given process mock."""

    async def _fake_exec(*args: str, **kwargs: object) -> MagicMock:
        return proc

    return _fake_exec


class _AsyncLineIter:
    """Async iterator over a list of byte lines."""

    def __init__(self, lines: list[bytes]) -> None:
        self._lines = lines
        self._index = 0

    def __aiter__(self) -> _AsyncLineIter:
        return self

    async def __anext__(self) -> bytes:
        if self._index >= len(self._lines):
            raise StopAsyncIteration
        line = self._lines[self._index]
        self._index += 1
        return line


def _make_stderr_stream(content: bytes) -> MagicMock:
    """Create a mock stderr that returns content on read()."""
    stderr = MagicMock()
    stderr.read = AsyncMock(return_value=content)
    return stderr


def _make_process(
    stdout_lines: list[bytes] | None = None,
    returncode: int = 0,
    stderr_content: bytes = b"",
) -> MagicMock:
    """Create a mock process with given stdout lines."""
    proc = MagicMock()
    proc.stdout = _AsyncLineIter(stdout_lines or [])
    proc.stderr = _make_stderr_stream(stderr_content)
    proc.wait = AsyncMock(return_value=None)
    proc.returncode = returncode
    return proc


def _make_process_with_ndjson(
    ndjson_lines: list[str],
    returncode: int = 0,
    stderr_content: bytes = b"",
) -> MagicMock:
    """Create a mock process with given NDJSON stdout lines."""
    byte_lines = [(line + "\n").encode() for line in ndjson_lines]
    return _make_process(byte_lines, returncode, stderr_content)
