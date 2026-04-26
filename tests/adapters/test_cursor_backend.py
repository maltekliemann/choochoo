"""Tests for CursorBackend — CLI construction, NDJSON pipeline, and watchdog."""

from __future__ import annotations

import asyncio
import json
import signal
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from choochoo.adapters.cursor_backend import _DEFAULT_OUTPUT_TIMEOUT, CursorBackend
from choochoo.application.contracts.backend import BackendProtocol
from choochoo.domain.events import (
    Event,
    ResultEvent,
    TextEvent,
    ToolUseEvent,
    UsageEvent,
)
from choochoo.exceptions import BackendError

# ------------------------------------------------------------------
# Helpers for mocking async subprocess
# ------------------------------------------------------------------


def _make_mock_proc(
    stdout_lines: list[str],
    returncode: int = 0,
) -> MagicMock:
    """Create a mock asyncio.subprocess.Process that yields given stdout lines."""
    proc = MagicMock()
    proc.returncode = returncode

    # Make stdout an async iterator yielding encoded lines
    async def _stdout_iter() -> Any:
        for line in stdout_lines:
            yield (line + "\n").encode()

    proc.stdout = _stdout_iter()
    stderr_mock = MagicMock()
    stderr_mock.read = AsyncMock(return_value=b"")
    proc.stderr = stderr_mock

    # wait() returns immediately
    async def _wait() -> int:
        return returncode

    proc.wait = _wait
    proc.send_signal = MagicMock()
    proc.kill = MagicMock()
    return proc


def _make_readline_proc(
    stdout_lines: list[str],
    returncode: int = 0,
) -> MagicMock:
    """Create a mock process whose stdout supports readline() for watchdog tests."""
    proc = MagicMock()
    proc.returncode = returncode

    lines_iter = iter(stdout_lines)

    async def _readline() -> bytes:
        try:
            line = next(lines_iter)
            return (line + "\n").encode()
        except StopIteration:
            return b""

    mock_stdout = MagicMock()
    mock_stdout.readline = _readline
    proc.stdout = mock_stdout
    stderr_mock = MagicMock()
    stderr_mock.read = AsyncMock(return_value=b"")
    proc.stderr = stderr_mock

    async def _wait() -> int:
        return returncode

    proc.wait = _wait
    proc.send_signal = MagicMock()
    proc.kill = MagicMock()
    return proc


# ------------------------------------------------------------------
# Protocol conformance
# ------------------------------------------------------------------


class TestProtocolConformance:
    def test_satisfies_backend_protocol(self) -> None:
        backend = CursorBackend()
        assert isinstance(backend, BackendProtocol)


# ------------------------------------------------------------------
# CLI construction
# ------------------------------------------------------------------


class TestBuildCliArgs:
    def test_basic_cli_args(self) -> None:
        backend = CursorBackend()
        argv = backend.build_cli_args("Do the task")
        assert argv == [
            "agent",
            "-p",
            "--output-format",
            "stream-json",
            "--force",
            "Do the task",
        ]

    def test_custom_cursor_path(self) -> None:
        backend = CursorBackend(cursor_path="/usr/local/bin/agent")
        argv = backend.build_cli_args("prompt")
        assert argv[0] == "/usr/local/bin/agent"

    def test_prompt_at_end(self) -> None:
        """Prompt is always the last argument."""
        backend = CursorBackend()
        argv = backend.build_cli_args("my prompt text")
        assert argv[-1] == "my prompt text"

    def test_extra_args_before_prompt(self) -> None:
        """Extra args come after --force but before the prompt."""
        backend = CursorBackend()
        argv = backend.build_cli_args("prompt", extra_args=["--max-turns", "5"])
        assert argv[-1] == "prompt"
        assert argv[-3:-1] == ["--max-turns", "5"]

    def test_extra_args_none(self) -> None:
        backend = CursorBackend()
        argv_with = backend.build_cli_args("prompt", extra_args=None)
        argv_without = backend.build_cli_args("prompt")
        assert argv_with == argv_without

    def test_empty_extra_args(self) -> None:
        backend = CursorBackend()
        argv = backend.build_cli_args("prompt", extra_args=[])
        basic_argv = backend.build_cli_args("prompt")
        assert argv == basic_argv

    def test_prompt_with_special_characters(self) -> None:
        backend = CursorBackend()
        prompt = "Do \"this\" and 'that' with $vars"
        argv = backend.build_cli_args(prompt)
        assert argv[-1] == prompt

    def test_fixed_flags_always_present(self) -> None:
        """The core flags are always present regardless of options."""
        backend = CursorBackend()
        argv = backend.build_cli_args("p", extra_args=["--foo"])
        assert "-p" in argv
        assert "--output-format" in argv
        fmt_idx = argv.index("--output-format")
        assert argv[fmt_idx + 1] == "stream-json"
        assert "--force" in argv

    def test_no_verbose_or_dangerously_skip_permissions(self) -> None:
        """Cursor does not use --verbose or --dangerously-skip-permissions."""
        backend = CursorBackend()
        argv = backend.build_cli_args("prompt")
        assert "--verbose" not in argv
        assert "--dangerously-skip-permissions" not in argv

    def test_no_model_flag(self) -> None:
        """Cursor backend does not have a --model flag."""
        backend = CursorBackend()
        argv = backend.build_cli_args("prompt")
        assert "--model" not in argv

    def test_flag_order(self) -> None:
        """Verify the ordering: executable, -p, flags, extras, prompt."""
        backend = CursorBackend()
        argv = backend.build_cli_args("task", extra_args=["--extra"])
        assert argv[0] == "agent"
        assert argv[1] == "-p"
        assert argv[2] == "--output-format"
        assert argv[3] == "stream-json"
        assert argv[4] == "--force"
        assert argv[5] == "--extra"
        assert argv[6] == "task"


# ------------------------------------------------------------------
# launch: verifies correct argv is passed to subprocess
# ------------------------------------------------------------------


class TestLaunchSubprocess:
    """Verify that launch() passes correct argv and options to the subprocess."""

    @pytest.mark.asyncio
    async def test_passes_correct_argv(self, tmp_path: Path) -> None:
        """launch() passes build_cli_args output to create_subprocess_exec."""
        proc = _make_readline_proc([])
        backend = CursorBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.cursor_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)
            mock_asyncio.wait_for = asyncio.wait_for
            mock_asyncio.TimeoutError = asyncio.TimeoutError

            async for _event in backend.launch(
                prompt="do the task",
                worktree_path=tmp_path,
                extra_args=["--max-turns", "3"],
            ):
                pass

            expected_argv = backend.build_cli_args(
                "do the task", extra_args=["--max-turns", "3"]
            )
            call_args = mock_asyncio.create_subprocess_exec.call_args
            actual_argv = list(call_args[0])
            assert actual_argv == expected_argv

    @pytest.mark.asyncio
    async def test_passes_worktree_as_cwd(self, tmp_path: Path) -> None:
        """launch() sets cwd to worktree_path."""
        proc = _make_readline_proc([])
        backend = CursorBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.cursor_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)
            mock_asyncio.wait_for = asyncio.wait_for
            mock_asyncio.TimeoutError = asyncio.TimeoutError

            async for _event in backend.launch(
                prompt="p",
                worktree_path=tmp_path,
            ):
                pass

            call_kwargs = mock_asyncio.create_subprocess_exec.call_args[1]
            assert call_kwargs["cwd"] == tmp_path

    @pytest.mark.asyncio
    async def test_pipes_stdout_and_stderr(self, tmp_path: Path) -> None:
        """launch() sets stdout=PIPE and stderr=PIPE."""
        proc = _make_readline_proc([])
        backend = CursorBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.cursor_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)
            mock_asyncio.wait_for = asyncio.wait_for
            mock_asyncio.TimeoutError = asyncio.TimeoutError

            async for _event in backend.launch(
                prompt="p",
                worktree_path=tmp_path,
            ):
                pass

            call_kwargs = mock_asyncio.create_subprocess_exec.call_args[1]
            assert call_kwargs["stdout"] == asyncio.subprocess.PIPE
            assert call_kwargs["stderr"] == asyncio.subprocess.PIPE

    @pytest.mark.asyncio
    async def test_merges_env(self, tmp_path: Path) -> None:
        """launch() merges extra env into os.environ."""
        proc = _make_readline_proc([])
        backend = CursorBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.cursor_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)
            mock_asyncio.wait_for = asyncio.wait_for
            mock_asyncio.TimeoutError = asyncio.TimeoutError

            async for _event in backend.launch(
                prompt="p",
                worktree_path=tmp_path,
                env={"MY_VAR": "my_val"},
            ):
                pass

            call_kwargs = mock_asyncio.create_subprocess_exec.call_args[1]
            merged_env = call_kwargs["env"]
            assert merged_env is not None
            assert merged_env["MY_VAR"] == "my_val"
            # Parent env vars should also be present
            assert "PATH" in merged_env

    @pytest.mark.asyncio
    async def test_none_env_passes_none(self, tmp_path: Path) -> None:
        """When env is None, subprocess inherits parent environment (env=None)."""
        proc = _make_readline_proc([])
        backend = CursorBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.cursor_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)
            mock_asyncio.wait_for = asyncio.wait_for
            mock_asyncio.TimeoutError = asyncio.TimeoutError

            async for _event in backend.launch(
                prompt="p",
                worktree_path=tmp_path,
                env=None,
            ):
                pass

            call_kwargs = mock_asyncio.create_subprocess_exec.call_args[1]
            assert call_kwargs["env"] is None


# ------------------------------------------------------------------
# NDJSON event pipeline with Cursor tool-name mapping
# ------------------------------------------------------------------


class TestNdjsonEventPipeline:
    """Test the launch method's NDJSON event streaming with Cursor tool mapping."""

    @pytest.mark.asyncio
    async def test_streams_text_event(self, tmp_path: Path) -> None:
        """A text event from assistant message is yielded."""
        ndjson_line = json.dumps(
            {
                "type": "assistant",
                "message": {
                    "content": [{"type": "text", "text": "Hello world"}],
                    "usage": {"input_tokens": 10, "output_tokens": 5},
                },
            }
        )
        proc = _make_readline_proc([ndjson_line])
        backend = CursorBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.cursor_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)
            mock_asyncio.wait_for = asyncio.wait_for
            mock_asyncio.TimeoutError = asyncio.TimeoutError

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        text_events = [e for e in events if isinstance(e, TextEvent)]
        assert len(text_events) == 1
        assert text_events[0].text == "Hello world"

    @pytest.mark.asyncio
    async def test_cursor_tool_name_mapping(self, tmp_path: Path) -> None:
        """Cursor tool names are mapped to canonical names."""
        ndjson_line = json.dumps(
            {
                "type": "tool_call",
                "name": "read",
                "input": {"path": "/tmp/test.py"},
            }
        )
        proc = _make_readline_proc([ndjson_line])
        backend = CursorBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.cursor_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)
            mock_asyncio.wait_for = asyncio.wait_for
            mock_asyncio.TimeoutError = asyncio.TimeoutError

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        tool_events = [e for e in events if isinstance(e, ToolUseEvent)]
        assert len(tool_events) == 1
        assert tool_events[0].tool_name == "Read"  # mapped from "read"

    @pytest.mark.asyncio
    async def test_cursor_shell_tool_mapped_to_bash(self, tmp_path: Path) -> None:
        """Cursor 'shell' tool is mapped to 'Bash'."""
        ndjson_line = json.dumps(
            {
                "type": "tool_call",
                "name": "shell",
                "input": {"command": "ls"},
            }
        )
        proc = _make_readline_proc([ndjson_line])
        backend = CursorBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.cursor_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)
            mock_asyncio.wait_for = asyncio.wait_for
            mock_asyncio.TimeoutError = asyncio.TimeoutError

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        tool_events = [e for e in events if isinstance(e, ToolUseEvent)]
        assert len(tool_events) == 1
        assert tool_events[0].tool_name == "Bash"

    @pytest.mark.asyncio
    async def test_streams_result_event(self, tmp_path: Path) -> None:
        """A result event is yielded from a result NDJSON line."""
        ndjson_line = json.dumps(
            {
                "type": "result",
                "subtype": "success",
                "duration_ms": 5000,
                "total_cost_usd": 0.05,
            }
        )
        proc = _make_readline_proc([ndjson_line])
        backend = CursorBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.cursor_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)
            mock_asyncio.wait_for = asyncio.wait_for
            mock_asyncio.TimeoutError = asyncio.TimeoutError

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        result_events = [e for e in events if isinstance(e, ResultEvent)]
        assert len(result_events) == 1
        assert result_events[0].duration_seconds == 5.0
        assert result_events[0].cost_usd == 0.05
        assert result_events[0].is_success is True

    @pytest.mark.asyncio
    async def test_multiple_events_in_stream(self, tmp_path: Path) -> None:
        """Multiple NDJSON lines produce multiple events in order."""
        lines = [
            json.dumps(
                {
                    "type": "assistant",
                    "message": {
                        "content": [{"type": "text", "text": "Starting"}],
                        "usage": {"input_tokens": 10, "output_tokens": 5},
                    },
                }
            ),
            json.dumps(
                {
                    "type": "tool_call",
                    "name": "shell",
                    "input": {"command": "ls"},
                }
            ),
            json.dumps(
                {
                    "type": "result",
                    "subtype": "success",
                    "duration_ms": 3000,
                    "total_cost_usd": 0.03,
                }
            ),
        ]
        proc = _make_readline_proc(lines)
        backend = CursorBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.cursor_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)
            mock_asyncio.wait_for = asyncio.wait_for
            mock_asyncio.TimeoutError = asyncio.TimeoutError

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        # Expect: TextEvent, UsageEvent, ToolUseEvent(Bash), ResultEvent
        assert len(events) == 4
        assert isinstance(events[0], TextEvent)
        assert isinstance(events[1], UsageEvent)
        assert isinstance(events[2], ToolUseEvent)
        assert events[2].tool_name == "Bash"
        assert isinstance(events[3], ResultEvent)

    @pytest.mark.asyncio
    async def test_ignores_system_lines(self, tmp_path: Path) -> None:
        """System NDJSON lines are ignored (produce no events)."""
        ndjson_line = json.dumps({"type": "system", "message": "init"})
        proc = _make_readline_proc([ndjson_line])
        backend = CursorBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.cursor_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)
            mock_asyncio.wait_for = asyncio.wait_for
            mock_asyncio.TimeoutError = asyncio.TimeoutError

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        assert events == []

    @pytest.mark.asyncio
    async def test_ignores_invalid_json(self, tmp_path: Path) -> None:
        """Non-JSON lines are silently ignored."""
        proc = _make_readline_proc(["not json at all"])
        backend = CursorBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.cursor_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)
            mock_asyncio.wait_for = asyncio.wait_for
            mock_asyncio.TimeoutError = asyncio.TimeoutError

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        assert events == []

    @pytest.mark.asyncio
    async def test_empty_stdout(self, tmp_path: Path) -> None:
        """An empty stdout produces no events."""
        proc = _make_readline_proc([])
        backend = CursorBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.cursor_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)
            mock_asyncio.wait_for = asyncio.wait_for
            mock_asyncio.TimeoutError = asyncio.TimeoutError

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        assert events == []


# ------------------------------------------------------------------
# Log file teeing
# ------------------------------------------------------------------


class TestLogFileTeeing:
    @pytest.mark.asyncio
    async def test_raw_lines_written_to_log(self, tmp_path: Path) -> None:
        """Raw NDJSON lines are teed to the log file."""
        ndjson_line = json.dumps(
            {
                "type": "assistant",
                "message": {
                    "content": [{"type": "text", "text": "logged"}],
                    "usage": {"input_tokens": 1, "output_tokens": 1},
                },
            }
        )
        proc = _make_readline_proc([ndjson_line])
        backend = CursorBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.cursor_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)
            mock_asyncio.wait_for = asyncio.wait_for
            mock_asyncio.TimeoutError = asyncio.TimeoutError

            async for _event in backend.launch(prompt="p", worktree_path=tmp_path):
                pass

        log_path = tmp_path / "cursor_raw.ndjson"
        assert log_path.exists()
        log_content = log_path.read_text()
        assert ndjson_line in log_content

    @pytest.mark.asyncio
    async def test_log_uses_worktree_path_when_no_log_dir(self, tmp_path: Path) -> None:
        """When log_dir is None, the log file is created in worktree_path."""
        ndjson_line = json.dumps({"type": "system", "message": "init"})
        proc = _make_readline_proc([ndjson_line])
        backend = CursorBackend(log_dir=None)

        with patch("choochoo.adapters.cursor_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)
            mock_asyncio.wait_for = asyncio.wait_for
            mock_asyncio.TimeoutError = asyncio.TimeoutError

            async for _event in backend.launch(prompt="p", worktree_path=tmp_path):
                pass

        log_path = tmp_path / "cursor_raw.ndjson"
        assert log_path.exists()

    @pytest.mark.asyncio
    async def test_log_file_name_is_cursor_not_claude(self, tmp_path: Path) -> None:
        """Log file is named cursor_raw.ndjson, not claude_raw.ndjson."""
        ndjson_line = json.dumps({"type": "system", "message": "init"})
        proc = _make_readline_proc([ndjson_line])
        backend = CursorBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.cursor_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)
            mock_asyncio.wait_for = asyncio.wait_for
            mock_asyncio.TimeoutError = asyncio.TimeoutError

            async for _event in backend.launch(prompt="p", worktree_path=tmp_path):
                pass

        assert (tmp_path / "cursor_raw.ndjson").exists()
        assert not (tmp_path / "claude_raw.ndjson").exists()


# ------------------------------------------------------------------
# Process handle and kill
# ------------------------------------------------------------------


class TestProcessHandle:
    def test_process_none_when_idle(self) -> None:
        backend = CursorBackend()
        assert backend.process is None

    @pytest.mark.asyncio
    async def test_process_set_during_launch(self, tmp_path: Path) -> None:
        """Process is set during launch and cleared after completion."""
        ndjson_line = json.dumps({"type": "system", "message": "init"})
        proc = _make_readline_proc([ndjson_line])
        backend = CursorBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.cursor_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)
            mock_asyncio.wait_for = asyncio.wait_for
            mock_asyncio.TimeoutError = asyncio.TimeoutError

            async for _event in backend.launch(prompt="p", worktree_path=tmp_path):
                # During iteration, process should be set
                assert backend.process is proc

        # After completion, process should be cleared
        assert backend.process is None

    @pytest.mark.asyncio
    async def test_process_cleared_on_exception(self, tmp_path: Path) -> None:
        """Process is cleared even if an exception occurs during streaming."""
        mock_proc = MagicMock()
        mock_proc.returncode = 0

        call_count = 0

        async def _readline() -> bytes:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return b'{"type": "system"}\n'
            raise RuntimeError("boom")

        mock_stdout = MagicMock()
        mock_stdout.readline = _readline
        mock_proc.stdout = mock_stdout

        async def _wait() -> int:
            return 0

        mock_proc.wait = _wait
        backend = CursorBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.cursor_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=mock_proc)
            mock_asyncio.wait_for = asyncio.wait_for
            mock_asyncio.TimeoutError = asyncio.TimeoutError

            with pytest.raises(RuntimeError, match="boom"):
                async for _event in backend.launch(prompt="p", worktree_path=tmp_path):
                    pass

        assert backend.process is None

    def test_kill_noop_when_idle(self) -> None:
        """Calling kill() with no running process does nothing."""
        backend = CursorBackend()
        backend.kill()  # should not raise

    def test_kill_noop_when_process_exited(self) -> None:
        """Calling kill() when process already exited does nothing."""
        backend = CursorBackend()
        mock_proc = MagicMock()
        mock_proc.returncode = 0  # already exited
        backend._process = mock_proc
        backend.kill()
        mock_proc.send_signal.assert_not_called()

    def test_kill_sends_sigterm(self) -> None:
        """kill() sends SIGTERM to a running subprocess."""
        backend = CursorBackend()
        mock_proc = MagicMock()
        mock_proc.returncode = None  # still running
        backend._process = mock_proc
        backend.kill()
        mock_proc.send_signal.assert_called_once_with(signal.SIGTERM)

    def test_kill_handles_process_lookup_error(self) -> None:
        """kill() handles ProcessLookupError (process already gone)."""
        backend = CursorBackend()
        mock_proc = MagicMock()
        mock_proc.returncode = None
        mock_proc.send_signal.side_effect = ProcessLookupError
        backend._process = mock_proc
        backend.kill()  # should not raise


# ------------------------------------------------------------------
# Output timeout watchdog
# ------------------------------------------------------------------


class TestWatchdog:
    """Test the output timeout watchdog."""

    @pytest.mark.asyncio
    async def test_watchdog_triggers_on_silence(self, tmp_path: Path) -> None:
        """When stdout goes silent, the watchdog kills the process."""
        mock_proc = MagicMock()
        mock_proc.returncode = None

        call_count = 0

        async def _readline() -> bytes:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return b'{"type": "system", "message": "init"}\n'
            # Second call: simulate hang (never returns data)
            await asyncio.sleep(999)
            return b""

        mock_stdout = MagicMock()
        mock_stdout.readline = _readline
        mock_proc.stdout = mock_stdout
        stderr_mock = MagicMock()
        stderr_mock.read = AsyncMock(return_value=b"")
        mock_proc.stderr = stderr_mock

        async def _wait() -> int:
            return -15

        mock_proc.wait = _wait
        mock_proc.send_signal = MagicMock()
        mock_proc.kill = MagicMock()

        # Use a very short timeout for testing
        backend = CursorBackend(output_timeout=0.1, log_dir=tmp_path)

        with patch("choochoo.adapters.cursor_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=mock_proc)
            mock_asyncio.wait_for = asyncio.wait_for
            mock_asyncio.TimeoutError = asyncio.TimeoutError

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        # Process should have been terminated via SIGTERM
        mock_proc.send_signal.assert_called_with(signal.SIGTERM)

    @pytest.mark.asyncio
    async def test_watchdog_sends_sigkill_after_grace(self) -> None:
        """If SIGTERM doesn't terminate the process, SIGKILL is sent."""
        mock_proc = MagicMock()
        mock_proc.returncode = None
        mock_proc.send_signal = MagicMock()
        mock_proc.kill = MagicMock()

        # wait() never completes (process ignores SIGTERM)
        wait_future: asyncio.Future[int] = asyncio.get_event_loop().create_future()

        async def _wait() -> int:
            return await wait_future

        mock_proc.wait = _wait

        with patch("choochoo.adapters.cursor_backend._KILL_GRACE", 0.05):
            await CursorBackend._terminate(mock_proc)

        # SIGTERM should have been sent first
        mock_proc.send_signal.assert_called_once_with(signal.SIGTERM)
        # Then SIGKILL (because wait timed out after grace period)
        mock_proc.kill.assert_called_once()

    @pytest.mark.asyncio
    async def test_watchdog_does_not_trigger_with_data(self, tmp_path: Path) -> None:
        """Watchdog does not trigger when data flows normally."""
        lines = [
            json.dumps(
                {
                    "type": "assistant",
                    "message": {
                        "content": [{"type": "text", "text": "data flowing"}],
                        "usage": {"input_tokens": 1, "output_tokens": 1},
                    },
                }
            ),
        ]
        proc = _make_readline_proc(lines)
        backend = CursorBackend(output_timeout=0.5, log_dir=tmp_path)

        with patch("choochoo.adapters.cursor_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)
            mock_asyncio.wait_for = asyncio.wait_for
            mock_asyncio.TimeoutError = asyncio.TimeoutError

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        # Events should flow normally
        text_events = [e for e in events if isinstance(e, TextEvent)]
        assert len(text_events) == 1
        # Process was NOT terminated by watchdog
        proc.send_signal.assert_not_called()

    @pytest.mark.asyncio
    async def test_watchdog_resets_on_each_line(self, tmp_path: Path) -> None:
        """Each line of output resets the watchdog timer."""
        lines = [
            json.dumps({"type": "system", "message": "a"}),
            json.dumps({"type": "system", "message": "b"}),
            json.dumps({"type": "system", "message": "c"}),
        ]
        proc = _make_readline_proc(lines)
        backend = CursorBackend(output_timeout=0.5, log_dir=tmp_path)

        with patch("choochoo.adapters.cursor_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)
            mock_asyncio.wait_for = asyncio.wait_for
            mock_asyncio.TimeoutError = asyncio.TimeoutError

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        # All lines processed without watchdog killing
        proc.send_signal.assert_not_called()

    @pytest.mark.asyncio
    async def test_watchdog_terminate_handles_process_lookup_error(
        self, tmp_path: Path
    ) -> None:
        """If process exits between timeout and SIGTERM, no error is raised."""
        mock_proc = MagicMock()
        mock_proc.returncode = None

        async def _readline() -> bytes:
            await asyncio.sleep(999)
            return b""

        mock_stdout = MagicMock()
        mock_stdout.readline = _readline
        mock_proc.stdout = mock_stdout
        stderr_mock = MagicMock()
        stderr_mock.read = AsyncMock(return_value=b"")
        mock_proc.stderr = stderr_mock
        mock_proc.send_signal = MagicMock(side_effect=ProcessLookupError)

        async def _wait() -> int:
            return 0

        mock_proc.wait = _wait

        backend = CursorBackend(output_timeout=0.05, log_dir=tmp_path)

        with patch("choochoo.adapters.cursor_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=mock_proc)
            mock_asyncio.wait_for = asyncio.wait_for
            mock_asyncio.TimeoutError = asyncio.TimeoutError

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        # Should not raise — graceful handling
        assert events == []

    def test_default_output_timeout(self) -> None:
        """Default output timeout is 120 seconds."""
        backend = CursorBackend()
        assert backend._output_timeout == 120.0
        assert _DEFAULT_OUTPUT_TIMEOUT == 120.0

    def test_custom_output_timeout(self) -> None:
        """Output timeout is configurable."""
        backend = CursorBackend(output_timeout=60.0)
        assert backend._output_timeout == 60.0


# ------------------------------------------------------------------
# Constructor defaults
# ------------------------------------------------------------------


class TestConstructorDefaults:
    def test_default_cursor_path(self) -> None:
        backend = CursorBackend()
        assert backend._cursor_path == "agent"

    def test_default_output_timeout(self) -> None:
        backend = CursorBackend()
        assert backend._output_timeout == 120.0

    def test_default_log_dir_none(self) -> None:
        backend = CursorBackend()
        assert backend._log_dir is None

    def test_custom_settings(self) -> None:
        backend = CursorBackend(
            cursor_path="/custom/agent",
            output_timeout=60.0,
            log_dir=Path("/tmp/logs"),
        )
        assert backend._cursor_path == "/custom/agent"
        assert backend._output_timeout == 60.0
        assert backend._log_dir == Path("/tmp/logs")


# ------------------------------------------------------------------
# Launch error handling
# ------------------------------------------------------------------


class TestLaunchErrorHandling:
    """Tests for error handling when subprocess or log file operations fail."""

    @pytest.mark.asyncio
    async def test_missing_binary_raises_backend_error(self, tmp_path: Path) -> None:
        backend = CursorBackend(log_dir=tmp_path)
        with patch("choochoo.adapters.cursor_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(
                side_effect=FileNotFoundError("No such file: 'agent'")
            )
            with pytest.raises(BackendError, match="Failed to launch cursor"):
                async for _event in backend.launch("p", tmp_path):
                    pass

    @pytest.mark.asyncio
    async def test_os_error_on_launch_raises_backend_error(
        self, tmp_path: Path
    ) -> None:
        backend = CursorBackend(log_dir=tmp_path)
        with patch("choochoo.adapters.cursor_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(
                side_effect=OSError("Permission denied")
            )
            with pytest.raises(BackendError, match="Failed to launch cursor"):
                async for _event in backend.launch("p", tmp_path):
                    pass

    @pytest.mark.asyncio
    async def test_log_file_open_failure_raises_backend_error(
        self, tmp_path: Path
    ) -> None:
        proc = _make_mock_proc([])
        backend = CursorBackend(log_dir=tmp_path / "nonexistent")

        with patch("choochoo.adapters.cursor_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)
            mock_asyncio.wait_for = asyncio.wait_for
            mock_asyncio.TimeoutError = asyncio.TimeoutError

            with pytest.raises(BackendError, match="Failed to open log file"):
                async for _event in backend.launch("p", tmp_path):
                    pass

    @pytest.mark.asyncio
    async def test_stderr_logged_after_exit(self, tmp_path: Path) -> None:
        """Stderr content is logged after process exits."""
        proc = _make_readline_proc([], returncode=0)
        stderr_mock = MagicMock()
        stderr_mock.read = AsyncMock(return_value=b"some warning")
        proc.stderr = stderr_mock

        backend = CursorBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.cursor_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)
            mock_asyncio.wait_for = asyncio.wait_for
            mock_asyncio.TimeoutError = asyncio.TimeoutError

            async for _event in backend.launch("p", tmp_path):
                pass

        stderr_mock.read.assert_awaited_once()
