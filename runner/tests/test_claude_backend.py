"""Tests for the Claude CLI subprocess backend."""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from choochoo.backends.claude import ClaudeBackend
from choochoo.events import ResultEvent, TextEvent, ToolResultEvent, ToolUseEvent, UsageEvent


class TestClaudeBackendAvailability:
    """Tests for is_available() checking $PATH."""

    def test_is_available_returns_bool(self) -> None:
        """is_available returns a boolean value."""
        backend = ClaudeBackend()
        result = backend.is_available()
        assert isinstance(result, bool)

    def test_is_available_matches_shutil(self) -> None:
        """is_available agrees with shutil.which."""
        backend = ClaudeBackend()
        expected = shutil.which("claude") is not None
        assert backend.is_available() == expected

    @patch("choochoo.backends.claude.shutil.which", return_value="/usr/bin/claude")
    def test_is_available_true_when_found(self, mock_which: MagicMock) -> None:
        """is_available returns True when claude is on PATH."""
        backend = ClaudeBackend()
        assert backend.is_available() is True
        mock_which.assert_called_once_with("claude")

    @patch("choochoo.backends.claude.shutil.which", return_value=None)
    def test_is_available_false_when_not_found(self, mock_which: MagicMock) -> None:
        """is_available returns False when claude is not on PATH."""
        backend = ClaudeBackend()
        assert backend.is_available() is False
        mock_which.assert_called_once_with("claude")


class TestClaudeBackendConstruction:
    """Tests for ClaudeBackend construction."""

    def test_default_model_is_none(self) -> None:
        """Default construction has no model override."""
        backend = ClaudeBackend()
        assert backend._model is None

    def test_custom_model(self) -> None:
        """Model can be set via constructor."""
        backend = ClaudeBackend(model="opus")
        assert backend._model == "opus"


class TestCommandConstruction:
    """Tests for command construction in launch()."""

    async def test_default_command_flags(self) -> None:
        """Default launch constructs command with expected flags."""
        backend = ClaudeBackend()
        captured_cmd: list[str] = []

        async def fake_exec(
            *args: str,
            **kwargs: object,
        ) -> MagicMock:
            captured_cmd.extend(args)
            return _make_process()

        with patch(
            "choochoo.backends.claude.asyncio.create_subprocess_exec", side_effect=fake_exec
        ):
            async for _ in backend.launch("test prompt", "/tmp", []):
                pass

        assert captured_cmd[0] == "claude"
        assert "--output-format" in captured_cmd
        assert "stream-json" in captured_cmd
        assert "-p" in captured_cmd
        assert "test prompt" in captured_cmd

    async def test_model_flag_included_when_set(self) -> None:
        """Command includes --model flag when model is specified."""
        backend = ClaudeBackend(model="sonnet")
        captured_cmd: list[str] = []

        async def fake_exec(
            *args: str,
            **kwargs: object,
        ) -> MagicMock:
            captured_cmd.extend(args)
            return _make_process()

        with patch(
            "choochoo.backends.claude.asyncio.create_subprocess_exec", side_effect=fake_exec
        ):
            async for _ in backend.launch("prompt", "/tmp", []):
                pass

        assert "--model" in captured_cmd
        model_idx = captured_cmd.index("--model")
        assert captured_cmd[model_idx + 1] == "sonnet"

    async def test_model_flag_absent_when_not_set(self) -> None:
        """Command omits --model when model is None."""
        backend = ClaudeBackend()
        captured_cmd: list[str] = []

        async def fake_exec(
            *args: str,
            **kwargs: object,
        ) -> MagicMock:
            captured_cmd.extend(args)
            return _make_process()

        with patch(
            "choochoo.backends.claude.asyncio.create_subprocess_exec", side_effect=fake_exec
        ):
            async for _ in backend.launch("prompt", "/tmp", []):
                pass

        assert "--model" not in captured_cmd

    async def test_extra_args_appended(self) -> None:
        """Extra args are appended to the end of the command."""
        backend = ClaudeBackend()
        captured_cmd: list[str] = []

        async def fake_exec(
            *args: str,
            **kwargs: object,
        ) -> MagicMock:
            captured_cmd.extend(args)
            return _make_process()

        with patch(
            "choochoo.backends.claude.asyncio.create_subprocess_exec", side_effect=fake_exec
        ):
            async for _ in backend.launch("prompt", "/tmp", ["--allowedTools", "Bash"]):
                pass

        # Extra args should be at the end
        assert "--allowedTools" in captured_cmd
        assert "Bash" in captured_cmd
        # They should appear after the base command args
        extra_idx = captured_cmd.index("--allowedTools")
        prompt_idx = captured_cmd.index("-p")
        assert extra_idx > prompt_idx


class TestSubprocessLaunch:
    """Tests for subprocess launch with mocked asyncio.create_subprocess_exec."""

    async def test_subprocess_launched_with_pipe(self) -> None:
        """create_subprocess_exec is called with PIPE for stdout and stderr."""
        backend = ClaudeBackend()
        captured_kwargs: dict = {}

        async def fake_exec(*args: str, **kwargs: object) -> MagicMock:
            captured_kwargs.update(kwargs)
            return _make_process()

        with patch(
            "choochoo.backends.claude.asyncio.create_subprocess_exec", side_effect=fake_exec
        ):
            async for _ in backend.launch("prompt", "/work", []):
                pass

        assert captured_kwargs["stdout"] == asyncio.subprocess.PIPE
        assert captured_kwargs["stderr"] == asyncio.subprocess.PIPE

    async def test_subprocess_cwd_passed(self) -> None:
        """create_subprocess_exec receives the correct cwd."""
        backend = ClaudeBackend()
        captured_kwargs: dict = {}

        async def fake_exec(*args: str, **kwargs: object) -> MagicMock:
            captured_kwargs.update(kwargs)
            return _make_process()

        with patch(
            "choochoo.backends.claude.asyncio.create_subprocess_exec", side_effect=fake_exec
        ):
            async for _ in backend.launch("prompt", "/my/project", []):
                pass

        assert captured_kwargs["cwd"] == "/my/project"

    async def test_process_wait_called(self) -> None:
        """proc.wait() is called after consuming events."""
        backend = ClaudeBackend()
        proc = _make_process()

        async def fake_exec(*args: str, **kwargs: object) -> MagicMock:
            return proc

        with patch(
            "choochoo.backends.claude.asyncio.create_subprocess_exec", side_effect=fake_exec
        ):
            async for _ in backend.launch("prompt", "/tmp", []):
                pass

        proc.wait.assert_awaited_once()


class TestEventStreaming:
    """Tests for event streaming with mock NDJSON output."""

    async def test_text_event_streamed(self) -> None:
        """A text assistant message is parsed into a TextEvent."""
        backend = ClaudeBackend()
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
            "choochoo.backends.claude.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        text_events = [e for e in events if isinstance(e, TextEvent)]
        assert len(text_events) == 1
        assert text_events[0].text == "Hello world"

    async def test_usage_event_streamed(self) -> None:
        """A usage message is parsed into a UsageEvent."""
        backend = ClaudeBackend()
        ndjson_line = json.dumps(
            {
                "type": "assistant",
                "message": {
                    "content": [],
                    "usage": {
                        "input_tokens": 100,
                        "output_tokens": 50,
                        "cache_read_input_tokens": 10,
                        "cache_creation_input_tokens": 5,
                    },
                },
            }
        )
        proc = _make_process_with_ndjson([ndjson_line])

        with patch(
            "choochoo.backends.claude.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        usage_events = [e for e in events if isinstance(e, UsageEvent)]
        assert len(usage_events) == 1
        assert usage_events[0].input_tokens == 100
        assert usage_events[0].output_tokens == 50

    async def test_result_event_streamed(self) -> None:
        """A result message is parsed into a ResultEvent."""
        backend = ClaudeBackend()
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
            "choochoo.backends.claude.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        result_events = [e for e in events if isinstance(e, ResultEvent)]
        assert len(result_events) == 1
        assert result_events[0].success is True
        assert result_events[0].duration_ms == 5000
        assert result_events[0].total_cost_usd == 0.05

    async def test_multiple_events_streamed(self) -> None:
        """Multiple NDJSON lines produce multiple events."""
        backend = ClaudeBackend()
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
            json.dumps(
                {
                    "type": "result",
                    "success": True,
                    "duration_ms": 1000,
                }
            ),
        ]
        proc = _make_process_with_ndjson(lines)

        with patch(
            "choochoo.backends.claude.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        text_events = [e for e in events if isinstance(e, TextEvent)]
        assert len(text_events) == 2
        assert text_events[0].text == "First"
        assert text_events[1].text == "Second"

    async def test_empty_output_yields_no_events(self) -> None:
        """No events are yielded when stdout is empty."""
        backend = ClaudeBackend()
        proc = _make_process_with_ndjson([])

        with patch(
            "choochoo.backends.claude.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        assert events == []

    async def test_tool_use_event_streamed(self) -> None:
        """A Claude assistant message with tool_use content yields a ToolUseEvent."""
        backend = ClaudeBackend()
        ndjson_line = json.dumps(
            {
                "type": "assistant",
                "message": {
                    "content": [
                        {
                            "type": "tool_use",
                            "name": "Read",
                            "input": {"file_path": "/src/main.py", "description": "Read main file"},
                        }
                    ],
                },
            }
        )
        proc = _make_process_with_ndjson([ndjson_line])

        with patch(
            "choochoo.backends.claude.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        tool_events = [e for e in events if isinstance(e, ToolUseEvent)]
        assert len(tool_events) == 1
        assert tool_events[0].name == "Read"
        assert tool_events[0].input == {
            "file_path": "/src/main.py",
            "description": "Read main file",
        }
        assert tool_events[0].description == "Read main file"

    async def test_tool_use_bash_event_streamed(self) -> None:
        """A Bash tool_use content item yields a ToolUseEvent with command input."""
        backend = ClaudeBackend()
        ndjson_line = json.dumps(
            {
                "type": "assistant",
                "message": {
                    "content": [
                        {"type": "tool_use", "name": "Bash", "input": {"command": "ls -la"}},
                    ],
                },
            }
        )
        proc = _make_process_with_ndjson([ndjson_line])

        with patch(
            "choochoo.backends.claude.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        tool_events = [e for e in events if isinstance(e, ToolUseEvent)]
        assert len(tool_events) == 1
        assert tool_events[0].name == "Bash"
        assert tool_events[0].input.get("command") == "ls -la"

    async def test_tool_result_event_streamed(self) -> None:
        """A user message with tool_result yields a ToolResultEvent."""
        backend = ClaudeBackend()
        ndjson_line = json.dumps(
            {
                "type": "user",
                "message": {
                    "content": [
                        {"type": "tool_result", "content": "file contents here", "is_error": False},
                    ],
                },
            }
        )
        proc = _make_process_with_ndjson([ndjson_line])

        with patch(
            "choochoo.backends.claude.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        result_events = [e for e in events if isinstance(e, ToolResultEvent)]
        assert len(result_events) == 1
        assert result_events[0].content == "file contents here"
        assert result_events[0].is_error is False

    async def test_tool_result_error_event_streamed(self) -> None:
        """A user message with tool_result error yields an error ToolResultEvent."""
        backend = ClaudeBackend()
        ndjson_line = json.dumps(
            {
                "type": "user",
                "message": {
                    "content": [
                        {"type": "tool_result", "content": "command not found", "is_error": True},
                    ],
                },
            }
        )
        proc = _make_process_with_ndjson([ndjson_line])

        with patch(
            "choochoo.backends.claude.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        result_events = [e for e in events if isinstance(e, ToolResultEvent)]
        assert len(result_events) == 1
        assert result_events[0].is_error is True

    async def test_full_conversation_with_tool_calls(self) -> None:
        """A realistic Claude stream with text, tool_use, tool_result, and result."""
        backend = ClaudeBackend()
        lines = [
            json.dumps(
                {
                    "type": "assistant",
                    "message": {
                        "content": [
                            {"type": "text", "text": "Let me read the file"},
                            {
                                "type": "tool_use",
                                "name": "Read",
                                "input": {"file_path": "/src/main.py"},
                            },
                        ],
                    },
                }
            ),
            json.dumps(
                {
                    "type": "user",
                    "message": {
                        "content": [
                            {
                                "type": "tool_result",
                                "content": "def main(): pass",
                                "is_error": False,
                            },
                        ],
                    },
                }
            ),
            json.dumps(
                {
                    "type": "assistant",
                    "message": {
                        "content": [
                            {"type": "text", "text": "Now I'll search"},
                            {"type": "tool_use", "name": "Grep", "input": {"pattern": "class Foo"}},
                        ],
                    },
                }
            ),
            json.dumps(
                {
                    "type": "result",
                    "success": True,
                    "duration_ms": 5000,
                    "total_cost_usd": 0.05,
                }
            ),
        ]
        proc = _make_process_with_ndjson(lines)

        with patch(
            "choochoo.backends.claude.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        text_events = [e for e in events if isinstance(e, TextEvent)]
        tool_use_events = [e for e in events if isinstance(e, ToolUseEvent)]
        tool_result_events = [e for e in events if isinstance(e, ToolResultEvent)]
        result_events = [e for e in events if isinstance(e, ResultEvent)]

        assert len(text_events) == 2
        assert len(tool_use_events) == 2
        assert len(tool_result_events) == 1
        assert len(result_events) == 1
        assert tool_use_events[0].name == "Read"
        assert tool_use_events[1].name == "Grep"
        assert result_events[0].success is True


class TestErrorHandling:
    """Tests for non-zero exit code handling."""

    async def test_nonzero_exit_logs_warning(self) -> None:
        """A non-zero exit code logs a warning with stderr content."""
        backend = ClaudeBackend()
        proc = _make_process_with_ndjson([], returncode=1, stderr_content=b"something failed")

        logger = logging.getLogger("choochoo.backends.claude")
        messages: list[str] = []
        handler = logging.Handler()
        handler.emit = lambda record: messages.append(handler.format(record))  # type: ignore[assignment]
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
        original_level = logger.level
        logger.setLevel(logging.DEBUG)

        try:
            with patch(
                "choochoo.backends.claude.asyncio.create_subprocess_exec",
                side_effect=_fake_exec_returning(proc),
            ):
                async for _ in backend.launch("prompt", "/tmp", []):
                    pass

            warning_msgs = [m for m in messages if "exited with code" in m]
            assert len(warning_msgs) >= 1
            assert "1" in warning_msgs[0]
            assert "something failed" in warning_msgs[0]
        finally:
            logger.removeHandler(handler)
            logger.setLevel(original_level)

    async def test_zero_exit_no_warning(self) -> None:
        """A zero exit code does not log a warning."""
        backend = ClaudeBackend()
        proc = _make_process_with_ndjson([], returncode=0)

        logger = logging.getLogger("choochoo.backends.claude")
        messages: list[str] = []
        handler = logging.Handler()
        handler.emit = lambda record: messages.append(handler.format(record))  # type: ignore[assignment]
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
        original_level = logger.level
        logger.setLevel(logging.DEBUG)

        try:
            with patch(
                "choochoo.backends.claude.asyncio.create_subprocess_exec",
                side_effect=_fake_exec_returning(proc),
            ):
                async for _ in backend.launch("prompt", "/tmp", []):
                    pass

            warning_msgs = [m for m in messages if "exited with code" in m]
            assert warning_msgs == []
        finally:
            logger.removeHandler(handler)
            logger.setLevel(original_level)

    async def test_nonzero_exit_still_yields_events(self) -> None:
        """Events are still yielded even if the process exits non-zero."""
        backend = ClaudeBackend()
        ndjson_line = json.dumps(
            {
                "type": "assistant",
                "message": {"content": [{"type": "text", "text": "partial output"}]},
            }
        )
        proc = _make_process_with_ndjson([ndjson_line], returncode=1, stderr_content=b"error")

        with patch(
            "choochoo.backends.claude.asyncio.create_subprocess_exec",
            side_effect=_fake_exec_returning(proc),
        ):
            events = [e async for e in backend.launch("prompt", "/tmp", [])]

        text_events = [e for e in events if isinstance(e, TextEvent)]
        assert len(text_events) == 1
        assert text_events[0].text == "partial output"


class TestCleanup:
    """Tests for subprocess cleanup on interrupted stream paths."""

    async def test_parser_error_terminates_running_process(self) -> None:
        """Parser failures terminate and reap the subprocess."""
        backend = ClaudeBackend()
        proc = _make_process(returncode=None)

        with (
            patch(
                "choochoo.backends.claude.asyncio.create_subprocess_exec",
                side_effect=_fake_exec_returning(proc),
            ),
            patch("choochoo.backends.claude.parse_stream", _parse_stream_raising),
        ):
            with pytest.raises(RuntimeError, match="parse failure"):
                async for _ in backend.launch("prompt", "/tmp", []):
                    pass

        proc.terminate.assert_called_once()
        proc.wait.assert_awaited()

    async def test_consumer_aclose_terminates_running_process(self) -> None:
        """Closing the async iterator early terminates and reaps the subprocess."""
        backend = ClaudeBackend()
        proc = _make_process(returncode=None)

        with (
            patch(
                "choochoo.backends.claude.asyncio.create_subprocess_exec",
                side_effect=_fake_exec_returning(proc),
            ),
            patch("choochoo.backends.claude.parse_stream", _parse_stream_single_event),
        ):
            stream = backend.launch("prompt", "/tmp", [])
            event = await stream.__anext__()
            assert isinstance(event, TextEvent)
            await stream.aclose()

        proc.terminate.assert_called_once()
        proc.wait.assert_awaited()

    async def test_consumer_cancellation_terminates_running_process(self) -> None:
        """Task cancellation during iteration still cleans up the subprocess."""
        backend = ClaudeBackend()
        proc = _make_process(returncode=None)

        with (
            patch(
                "choochoo.backends.claude.asyncio.create_subprocess_exec",
                side_effect=_fake_exec_returning(proc),
            ),
            patch("choochoo.backends.claude.parse_stream", _parse_stream_hanging),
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
    returncode: int | None = 0,
    stderr_content: bytes = b"",
) -> MagicMock:
    """Create a mock process with given stdout lines."""
    proc = MagicMock()
    proc.stdout = _AsyncLineIter(stdout_lines or [])
    proc.stderr = _make_stderr_stream(stderr_content)
    proc.wait = AsyncMock(return_value=None)
    proc.returncode = returncode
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
