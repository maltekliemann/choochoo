"""Tests for the Cursor CLI subprocess backend."""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from choochoo.backends.cursor import CursorBackend
from choochoo.events import ResultEvent, TextEvent, ToolResultEvent, ToolUseEvent, UsageEvent


class TestCursorBackendAvailability:
    """Tests for is_available() checking $PATH."""

    def test_is_available_returns_bool(self) -> None:
        """is_available returns a boolean value."""
        backend = CursorBackend()
        result = backend.is_available()
        assert isinstance(result, bool)

    @patch("choochoo.backends.cursor.shutil.which", return_value="/usr/bin/agent")
    def test_is_available_true_when_found(self, mock_which: MagicMock) -> None:
        """is_available returns True when agent is on PATH."""
        backend = CursorBackend()
        assert backend.is_available() is True
        mock_which.assert_called_once_with("agent")

    @patch("choochoo.backends.cursor.shutil.which", return_value=None)
    def test_is_available_false_when_not_found(self, mock_which: MagicMock) -> None:
        """is_available returns False when agent is not on PATH."""
        backend = CursorBackend()
        assert backend.is_available() is False
        mock_which.assert_called_once_with("agent")


class TestCursorBackendConstruction:
    """Tests for CursorBackend construction."""

    def test_default_timeout(self) -> None:
        """Default construction uses 120s timeout."""
        backend = CursorBackend()
        assert backend._output_timeout == 120.0

    def test_custom_timeout(self) -> None:
        """Timeout can be set via constructor."""
        backend = CursorBackend(output_timeout=30.0)
        assert backend._output_timeout == 30.0

    def test_default_args_include_force(self) -> None:
        """Default args include --force."""
        backend = CursorBackend()
        assert backend._default_args == ["--force"]

    def test_custom_default_args(self) -> None:
        """Default args can be overridden."""
        backend = CursorBackend(default_args=["--no-force"])
        assert backend._default_args == ["--no-force"]


class TestCommandConstruction:
    """Tests for command construction in launch()."""

    async def test_default_command_flags(self) -> None:
        """Default launch constructs command with expected flags."""
        backend = CursorBackend()
        captured_cmd: list[str] = []

        async def fake_exec(
            *args: str,
            **kwargs: object,
        ) -> MagicMock:
            captured_cmd.extend(args)
            return _make_process()

        with patch(
            "choochoo.backends.cursor.asyncio.create_subprocess_exec", side_effect=fake_exec
        ):
            async for _ in backend.launch("test prompt", "/tmp", []):
                pass

        assert captured_cmd[0] == "agent"
        assert "-p" in captured_cmd
        # -p is a standalone flag, not followed by the prompt
        p_idx = captured_cmd.index("-p")
        assert captured_cmd[p_idx + 1] != "test prompt"
        assert "test prompt" in captured_cmd
        # prompt is the last argument
        assert captured_cmd[-1] == "test prompt"
        assert "--output-format" in captured_cmd
        assert "stream-json" in captured_cmd

    async def test_force_flag_included_by_default(self) -> None:
        """Command includes --force by default."""
        backend = CursorBackend()
        captured_cmd: list[str] = []

        async def fake_exec(
            *args: str,
            **kwargs: object,
        ) -> MagicMock:
            captured_cmd.extend(args)
            return _make_process()

        with patch(
            "choochoo.backends.cursor.asyncio.create_subprocess_exec", side_effect=fake_exec
        ):
            async for _ in backend.launch("prompt", "/tmp", []):
                pass

        assert "--force" in captured_cmd

    async def test_custom_default_args_in_command(self) -> None:
        """Custom default_args appear in command instead of --force."""
        backend = CursorBackend(default_args=["--custom"])
        captured_cmd: list[str] = []

        async def fake_exec(
            *args: str,
            **kwargs: object,
        ) -> MagicMock:
            captured_cmd.extend(args)
            return _make_process()

        with patch(
            "choochoo.backends.cursor.asyncio.create_subprocess_exec", side_effect=fake_exec
        ):
            async for _ in backend.launch("prompt", "/tmp", []):
                pass

        assert "--custom" in captured_cmd
        assert "--force" not in captured_cmd

    async def test_extra_args_appended(self) -> None:
        """Extra args are appended to the end of the command."""
        backend = CursorBackend()
        captured_cmd: list[str] = []

        async def fake_exec(
            *args: str,
            **kwargs: object,
        ) -> MagicMock:
            captured_cmd.extend(args)
            return _make_process()

        with patch(
            "choochoo.backends.cursor.asyncio.create_subprocess_exec", side_effect=fake_exec
        ):
            async for _ in backend.launch("prompt", "/tmp", ["--extra", "val"]):
                pass

        assert "--extra" in captured_cmd
        assert "val" in captured_cmd
        # prompt is always last
        assert captured_cmd[-1] == "prompt"
        # extra args come before the prompt
        extra_idx = captured_cmd.index("--extra")
        assert extra_idx < len(captured_cmd) - 1


class TestSubprocessLaunch:
    """Tests for subprocess launch with mocked asyncio.create_subprocess_exec."""

    async def test_subprocess_launched_with_pipe(self) -> None:
        """create_subprocess_exec is called with PIPE for stdout and stderr."""
        backend = CursorBackend()
        captured_kwargs: dict = {}

        async def fake_exec(*args: str, **kwargs: object) -> MagicMock:
            captured_kwargs.update(kwargs)
            return _make_process()

        with patch(
            "choochoo.backends.cursor.asyncio.create_subprocess_exec", side_effect=fake_exec
        ):
            async for _ in backend.launch("prompt", "/work", []):
                pass

        assert captured_kwargs["stdout"] == asyncio.subprocess.PIPE
        assert captured_kwargs["stderr"] == asyncio.subprocess.PIPE

    async def test_subprocess_cwd_passed(self) -> None:
        """create_subprocess_exec receives the correct cwd."""
        backend = CursorBackend()
        captured_kwargs: dict = {}

        async def fake_exec(*args: str, **kwargs: object) -> MagicMock:
            captured_kwargs.update(kwargs)
            return _make_process()

        with patch(
            "choochoo.backends.cursor.asyncio.create_subprocess_exec", side_effect=fake_exec
        ):
            async for _ in backend.launch("prompt", "/my/project", []):
                pass

        assert captured_kwargs["cwd"] == "/my/project"

    async def test_process_wait_called(self) -> None:
        """proc.wait() is called after consuming events."""
        backend = CursorBackend()
        proc = _make_process()

        async def fake_exec(*args: str, **kwargs: object) -> MagicMock:
            return proc

        with patch(
            "choochoo.backends.cursor.asyncio.create_subprocess_exec", side_effect=fake_exec
        ):
            async for _ in backend.launch("prompt", "/tmp", []):
                pass

        proc.wait.assert_awaited()


class TestEventStreaming:
    """Tests for event streaming with mock NDJSON output."""

    async def test_text_event_streamed(self) -> None:
        """A text assistant message is parsed into a TextEvent."""
        backend = CursorBackend()
        ndjson_line = json.dumps(
            {
                "type": "assistant",
                "message": {
                    "content": [{"type": "text", "text": "Hello world"}],
                },
            }
        )
        proc = _make_process_with_ndjson([ndjson_line])

        with patch(
            "choochoo.backends.cursor.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        text_events = [e for e in events if isinstance(e, TextEvent)]
        assert len(text_events) == 1
        assert text_events[0].text == "Hello world"

    async def test_result_event_streamed(self) -> None:
        """A result message is parsed into a ResultEvent."""
        backend = CursorBackend()
        ndjson_line = json.dumps(
            {
                "type": "result",
                "success": True,
                "duration_ms": 5000,
                "total_cost_usd": 0.05,
            }
        )
        proc = _make_process_with_ndjson([ndjson_line])

        with patch(
            "choochoo.backends.cursor.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        result_events = [e for e in events if isinstance(e, ResultEvent)]
        assert len(result_events) == 1
        assert result_events[0].success is True

    async def test_multiple_events_streamed(self) -> None:
        """Multiple NDJSON lines produce multiple events."""
        backend = CursorBackend()
        lines = [
            json.dumps(
                {
                    "type": "assistant",
                    "message": {"content": [{"type": "text", "text": "First"}]},
                }
            ),
            json.dumps(
                {
                    "type": "assistant",
                    "message": {"content": [{"type": "text", "text": "Second"}]},
                }
            ),
        ]
        proc = _make_process_with_ndjson(lines)

        with patch(
            "choochoo.backends.cursor.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        text_events = [e for e in events if isinstance(e, TextEvent)]
        assert len(text_events) == 2
        assert text_events[0].text == "First"
        assert text_events[1].text == "Second"

    async def test_empty_output_yields_no_events(self) -> None:
        """No events are yielded when stdout is empty."""
        backend = CursorBackend()
        proc = _make_process_with_ndjson([])

        with patch(
            "choochoo.backends.cursor.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        assert events == []

    async def test_tool_call_started_yields_tool_use_event(self) -> None:
        """A Cursor readToolCall started message yields a ToolUseEvent."""
        backend = CursorBackend()
        ndjson_line = json.dumps(
            {
                "type": "tool_call",
                "subtype": "started",
                "call_id": "toolu_01",
                "tool_call": {"readToolCall": {"args": {"path": "/src/main.py"}}},
            }
        )
        proc = _make_process_with_ndjson([ndjson_line])

        with patch(
            "choochoo.backends.cursor.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        tool_events = [e for e in events if isinstance(e, ToolUseEvent)]
        assert len(tool_events) == 1
        assert tool_events[0].name == "Read"
        assert tool_events[0].input["file_path"] == "/src/main.py"

    async def test_tool_call_completed_success_yields_tool_result(self) -> None:
        """A Cursor tool_call completed with success yields ToolResultEvent."""
        backend = CursorBackend()
        ndjson_line = json.dumps(
            {
                "type": "tool_call",
                "subtype": "completed",
                "call_id": "toolu_01",
                "tool_call": {
                    "readToolCall": {
                        "result": {"success": {"content": "file contents here"}},
                    }
                },
            }
        )
        proc = _make_process_with_ndjson([ndjson_line])

        with patch(
            "choochoo.backends.cursor.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        result_events = [e for e in events if isinstance(e, ToolResultEvent)]
        assert len(result_events) == 1
        assert result_events[0].content == "file contents here"
        assert result_events[0].is_error is False

    async def test_tool_call_completed_error_yields_error_result(self) -> None:
        """A Cursor tool_call completed with error yields error ToolResultEvent."""
        backend = CursorBackend()
        ndjson_line = json.dumps(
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
        proc = _make_process_with_ndjson([ndjson_line])

        with patch(
            "choochoo.backends.cursor.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        result_events = [e for e in events if isinstance(e, ToolResultEvent)]
        assert len(result_events) == 1
        assert result_events[0].content == "File not found"
        assert result_events[0].is_error is True

    async def test_realistic_cursor_stream_with_tool_calls(self) -> None:
        """A realistic Cursor stream with text, started/completed tool_calls."""
        backend = CursorBackend()
        lines = [
            json.dumps(
                {
                    "type": "assistant",
                    "message": {"content": [{"type": "text", "text": "Let me read the file"}]},
                }
            ),
            json.dumps(
                {
                    "type": "tool_call",
                    "subtype": "started",
                    "call_id": "toolu_01",
                    "tool_call": {"readToolCall": {"args": {"path": "/src/main.py"}}},
                }
            ),
            json.dumps(
                {
                    "type": "tool_call",
                    "subtype": "completed",
                    "call_id": "toolu_01",
                    "tool_call": {
                        "readToolCall": {
                            "result": {"success": {"content": "def main(): pass"}},
                        }
                    },
                }
            ),
            json.dumps(
                {
                    "type": "assistant",
                    "message": {"content": [{"type": "text", "text": "Now searching"}]},
                }
            ),
            json.dumps(
                {
                    "type": "tool_call",
                    "subtype": "started",
                    "call_id": "toolu_02",
                    "tool_call": {"grepToolCall": {"args": {"pattern": "class Foo"}}},
                }
            ),
        ]
        proc = _make_process_with_ndjson(lines)

        with patch(
            "choochoo.backends.cursor.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        text_events = [e for e in events if isinstance(e, TextEvent)]
        tool_use_events = [e for e in events if isinstance(e, ToolUseEvent)]
        tool_result_events = [e for e in events if isinstance(e, ToolResultEvent)]
        assert len(text_events) == 2
        assert len(tool_use_events) == 2
        assert len(tool_result_events) == 1
        assert tool_use_events[0].name == "Read"
        assert tool_use_events[0].input["file_path"] == "/src/main.py"
        assert tool_use_events[1].name == "Grep"
        assert tool_use_events[1].input["pattern"] == "class Foo"


class TestNormalCompletionWithoutTimeout:
    """Tests verifying normal completion does not trigger the timeout watchdog."""

    async def test_normal_completion_no_timeout_error(self) -> None:
        """Process completing normally does not raise RuntimeError."""
        backend = CursorBackend(output_timeout=1.0)
        ndjson_line = json.dumps(
            {
                "type": "assistant",
                "message": {"content": [{"type": "text", "text": "done"}]},
            }
        )
        proc = _make_process_with_ndjson([ndjson_line])

        with patch(
            "choochoo.backends.cursor.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        assert len(events) >= 1

    async def test_process_not_killed_on_normal_exit(self) -> None:
        """Process is not killed when it exits normally."""
        backend = CursorBackend(output_timeout=1.0)
        proc = _make_process_with_ndjson([])

        with patch(
            "choochoo.backends.cursor.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            async for _ in backend.launch("prompt", "/tmp", []):
                pass

        proc.kill.assert_not_called()


class TestTimeoutWatchdog:
    """Tests for timeout watchdog that kills hung processes."""

    async def test_timeout_kills_hung_process(self) -> None:
        """A hung process is killed after timeout and RuntimeError is raised."""
        backend = CursorBackend(output_timeout=0.05)
        proc = _make_hung_process()

        with patch(
            "choochoo.backends.cursor.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            with pytest.raises(RuntimeError, match="timed out"):
                async for _ in backend.launch("prompt", "/tmp", []):
                    pass

        proc.kill.assert_called_once()

    async def test_timeout_waits_for_process_after_kill(self) -> None:
        """After killing a hung process, wait() is called."""
        backend = CursorBackend(output_timeout=0.05)
        proc = _make_hung_process()

        with patch(
            "choochoo.backends.cursor.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            with pytest.raises(RuntimeError):
                async for _ in backend.launch("prompt", "/tmp", []):
                    pass

        proc.wait.assert_awaited()

    async def test_timeout_error_message_includes_duration(self) -> None:
        """RuntimeError message includes the timeout duration."""
        timeout = 0.05
        backend = CursorBackend(output_timeout=timeout)
        proc = _make_hung_process()

        with patch(
            "choochoo.backends.cursor.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            with pytest.raises(RuntimeError, match=str(timeout)):
                async for _ in backend.launch("prompt", "/tmp", []):
                    pass


class TestErrorHandling:
    """Tests for non-zero exit code handling."""

    async def test_nonzero_exit_raises_runtime_error(self) -> None:
        """A non-zero exit code raises RuntimeError."""
        backend = CursorBackend()
        proc = _make_process_with_ndjson(
            [],
            returncode=1,
            stderr_content=b"something failed",
        )

        with patch(
            "choochoo.backends.cursor.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            with pytest.raises(RuntimeError, match="exited with code 1"):
                async for _ in backend.launch("prompt", "/tmp", []):
                    pass

    async def test_nonzero_exit_includes_stderr(self) -> None:
        """RuntimeError message includes stderr content."""
        backend = CursorBackend()
        proc = _make_process_with_ndjson(
            [],
            returncode=2,
            stderr_content=b"bad things happened",
        )

        with patch(
            "choochoo.backends.cursor.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            with pytest.raises(RuntimeError, match="bad things happened"):
                async for _ in backend.launch("prompt", "/tmp", []):
                    pass

    async def test_zero_exit_no_error(self) -> None:
        """A zero exit code does not raise."""
        backend = CursorBackend()
        proc = _make_process_with_ndjson([], returncode=0)

        with patch(
            "choochoo.backends.cursor.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        assert events == []

    async def test_nonzero_exit_logs_error(self) -> None:
        """A non-zero exit code logs an error with stderr content."""
        backend = CursorBackend()
        proc = _make_process_with_ndjson(
            [],
            returncode=1,
            stderr_content=b"something failed",
        )

        logger = logging.getLogger("choochoo.backends.cursor")
        messages: list[str] = []
        handler = logging.Handler()
        handler.emit = lambda record: messages.append(handler.format(record))  # type: ignore[assignment]
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
        original_level = logger.level
        logger.setLevel(logging.DEBUG)

        try:
            with patch(
                "choochoo.backends.cursor.asyncio.create_subprocess_exec",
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
        backend = CursorBackend()
        ndjson_line = json.dumps(
            {
                "type": "assistant",
                "message": {"content": [{"type": "text", "text": "partial output"}]},
            }
        )
        proc = _make_process_with_ndjson(
            [ndjson_line],
            returncode=1,
            stderr_content=b"error",
        )

        collected: list = []
        with patch(
            "choochoo.backends.cursor.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            with pytest.raises(RuntimeError):
                async for event in backend.launch("prompt", "/tmp", []):
                    collected.append(event)

        text_events = [e for e in collected if isinstance(e, TextEvent)]
        assert len(text_events) == 1
        assert text_events[0].text == "partial output"


class TestCleanup:
    """Tests for subprocess cleanup on interrupted stream paths."""

    async def test_parser_error_terminates_running_process(self) -> None:
        """Parser failures terminate and reap the subprocess."""
        backend = CursorBackend()
        proc = _make_process(returncode=None)

        with (
            patch(
                "choochoo.backends.cursor.asyncio.create_subprocess_exec",
                side_effect=_fake_exec_returning(proc),
            ),
            patch("choochoo.backends.cursor.parse_stream", _parse_stream_raising),
        ):
            with pytest.raises(RuntimeError, match="parse failure"):
                async for _ in backend.launch("prompt", "/tmp", []):
                    pass

        proc.terminate.assert_called_once()
        proc.wait.assert_awaited()

    async def test_consumer_aclose_terminates_running_process(self) -> None:
        """Closing the async iterator early terminates and reaps the subprocess."""
        backend = CursorBackend()
        proc = _make_process(returncode=None)

        with (
            patch(
                "choochoo.backends.cursor.asyncio.create_subprocess_exec",
                side_effect=_fake_exec_returning(proc),
            ),
            patch("choochoo.backends.cursor.parse_stream", _parse_stream_single_event),
        ):
            stream = backend.launch("prompt", "/tmp", [])
            event = await stream.__anext__()
            assert isinstance(event, TextEvent)
            await stream.aclose()

        proc.terminate.assert_called_once()
        proc.wait.assert_awaited()

    async def test_consumer_cancellation_terminates_running_process(self) -> None:
        """Task cancellation during iteration still cleans up the subprocess."""
        backend = CursorBackend()
        proc = _make_process(returncode=None)

        with (
            patch(
                "choochoo.backends.cursor.asyncio.create_subprocess_exec",
                side_effect=_fake_exec_returning(proc),
            ),
            patch("choochoo.backends.cursor.parse_stream", _parse_stream_hanging),
        ):
            stream = backend.launch("prompt", "/tmp", [])
            next_task = asyncio.create_task(stream.__anext__())
            await asyncio.sleep(0)
            next_task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await next_task

        proc.terminate.assert_called_once()
        proc.wait.assert_awaited()


# -- Helpers ------------------------------------------------------------------


def _fake_exec_returning(proc: MagicMock):
    """Return an async function that returns the given process mock."""

    async def _fake_exec(*args: str, **kwargs: object) -> MagicMock:
        return proc

    return _fake_exec


class _ReadlineStdout:
    """Mock stdout that supports readline() returning lines then EOF."""

    def __init__(self, lines: list[bytes]) -> None:
        self._lines = list(lines)
        self._index = 0

    async def readline(self) -> bytes:
        if self._index >= len(self._lines):
            return b""
        line = self._lines[self._index]
        self._index += 1
        return line


class _HungStdout:
    """Mock stdout that hangs forever on readline(), simulating a stuck process."""

    async def readline(self) -> bytes:
        await asyncio.sleep(999)
        return b""  # pragma: no cover


def _make_stderr_stream(content: bytes) -> MagicMock:
    """Create a mock stderr that returns content on read()."""
    stderr = MagicMock()
    stderr.read = AsyncMock(return_value=content)
    return stderr


def _make_process(
    stdout_lines: list[bytes] | None = None,
    returncode: int | None = 0,
    stderr_content: bytes = b"",
) -> MagicMock:
    """Create a mock process with given stdout lines (readline-based)."""
    proc = MagicMock()
    proc.stdout = _ReadlineStdout(stdout_lines or [])
    proc.stderr = _make_stderr_stream(stderr_content)
    proc.wait = AsyncMock(return_value=None)
    proc.returncode = returncode
    proc.terminate = MagicMock()
    proc.kill = MagicMock()
    return proc


def _make_hung_process() -> MagicMock:
    """Create a mock process that hangs on readline() forever."""
    proc = MagicMock()
    proc.stdout = _HungStdout()
    proc.stderr = _make_stderr_stream(b"")
    proc.wait = AsyncMock(return_value=None)
    proc.returncode = None
    proc.terminate = MagicMock()
    proc.kill = MagicMock()
    return proc


def _make_process_with_ndjson(
    ndjson_lines: list[str],
    returncode: int | None = 0,
    stderr_content: bytes = b"",
) -> MagicMock:
    """Create a mock process with given NDJSON stdout lines."""
    byte_lines = [(line + "\n").encode() for line in ndjson_lines]
    return _make_process(byte_lines, returncode, stderr_content)


async def _parse_stream_raising(_lines: object):
    """Mock parse_stream that fails immediately."""
    raise RuntimeError("parse failure")
    yield TextEvent(text="")  # pragma: no cover


async def _parse_stream_single_event(_lines: object):
    """Mock parse_stream that yields one event then stalls."""
    yield TextEvent(text="partial")
    await asyncio.sleep(999)


async def _parse_stream_hanging(_lines: object):
    """Mock parse_stream that never yields, simulating a blocked parser."""
    await asyncio.sleep(999)
    yield TextEvent(text="")  # pragma: no cover
