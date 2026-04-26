"""Tests for ClaudeBackend — CLI construction and NDJSON event pipeline."""

from __future__ import annotations

import asyncio
import json
import signal
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from choochoo.adapters.claude_backend import ClaudeBackend
from choochoo.application.contracts.backend import BackendProtocol
from choochoo.domain.events import (
    Event,
    ResultEvent,
    TextEvent,
    ThinkingEvent,
    ToolResultEvent,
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
    return proc


# ------------------------------------------------------------------
# Protocol conformance
# ------------------------------------------------------------------


class TestProtocolConformance:
    def test_satisfies_backend_protocol(self) -> None:
        backend = ClaudeBackend()
        assert isinstance(backend, BackendProtocol)


# ------------------------------------------------------------------
# CLI construction
# ------------------------------------------------------------------


class TestBuildCliArgs:
    def test_basic_cli_args(self) -> None:
        backend = ClaudeBackend()
        argv = backend.build_cli_args("Do the task")
        assert argv == [
            "claude",
            "-p",
            "Do the task",
            "--output-format",
            "stream-json",
            "--verbose",
            "--dangerously-skip-permissions",
        ]

    def test_custom_claude_path(self) -> None:
        backend = ClaudeBackend(claude_path="/usr/local/bin/claude")
        argv = backend.build_cli_args("prompt")
        assert argv[0] == "/usr/local/bin/claude"

    def test_model_flag(self) -> None:
        backend = ClaudeBackend(model="opus")
        argv = backend.build_cli_args("prompt")
        assert "--model" in argv
        model_idx = argv.index("--model")
        assert argv[model_idx + 1] == "opus"

    def test_no_model_flag_when_none(self) -> None:
        backend = ClaudeBackend(model=None)
        argv = backend.build_cli_args("prompt")
        assert "--model" not in argv

    def test_extra_args_appended(self) -> None:
        backend = ClaudeBackend()
        argv = backend.build_cli_args("prompt", extra_args=["--max-turns", "5"])
        assert argv[-2:] == ["--max-turns", "5"]

    def test_extra_args_none(self) -> None:
        backend = ClaudeBackend()
        argv_with = backend.build_cli_args("prompt", extra_args=None)
        argv_without = backend.build_cli_args("prompt")
        assert argv_with == argv_without

    def test_model_and_extra_args(self) -> None:
        backend = ClaudeBackend(model="sonnet")
        argv = backend.build_cli_args(
            "my prompt",
            extra_args=["--allowedTools", "Bash"],
        )
        # Model comes before extra args
        model_idx = argv.index("--model")
        allowed_idx = argv.index("--allowedTools")
        assert model_idx < allowed_idx
        assert argv[model_idx + 1] == "sonnet"
        assert argv[allowed_idx + 1] == "Bash"

    def test_prompt_with_special_characters(self) -> None:
        backend = ClaudeBackend()
        prompt = "Do \"this\" and 'that' with $vars"
        argv = backend.build_cli_args(prompt)
        assert argv[2] == prompt

    def test_empty_extra_args(self) -> None:
        backend = ClaudeBackend()
        argv = backend.build_cli_args("prompt", extra_args=[])
        basic_argv = backend.build_cli_args("prompt")
        assert argv == basic_argv

    def test_fixed_flags_always_present(self) -> None:
        """The core flags are always present regardless of options."""
        backend = ClaudeBackend(model="opus")
        argv = backend.build_cli_args("p", extra_args=["--foo"])
        assert "-p" in argv
        assert "--output-format" in argv
        fmt_idx = argv.index("--output-format")
        assert argv[fmt_idx + 1] == "stream-json"
        assert "--verbose" in argv
        assert "--dangerously-skip-permissions" in argv

    def test_flag_order(self) -> None:
        """Verify the ordering: executable, -p, prompt, flags, model, extras."""
        backend = ClaudeBackend(model="haiku")
        argv = backend.build_cli_args("task", extra_args=["--extra"])
        # -p and prompt come first after executable
        assert argv[1] == "-p"
        assert argv[2] == "task"
        # Core flags come next
        assert argv[3] == "--output-format"
        assert argv[4] == "stream-json"
        assert argv[5] == "--verbose"
        assert argv[6] == "--dangerously-skip-permissions"
        # Model next
        assert argv[7] == "--model"
        assert argv[8] == "haiku"
        # Extra args last
        assert argv[9] == "--extra"


# ------------------------------------------------------------------
# launch: verifies the correct argv is passed to subprocess
# ------------------------------------------------------------------


class TestLaunchSubprocess:
    """Verify that launch() passes correct argv and options to the subprocess."""

    @pytest.mark.asyncio
    async def test_passes_correct_argv(self, tmp_path: Path) -> None:
        """launch() passes build_cli_args output to create_subprocess_exec."""
        proc = _make_mock_proc([])
        backend = ClaudeBackend(model="opus", log_dir=tmp_path)

        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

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
        proc = _make_mock_proc([])
        backend = ClaudeBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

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
        proc = _make_mock_proc([])
        backend = ClaudeBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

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
        proc = _make_mock_proc([])
        backend = ClaudeBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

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
        proc = _make_mock_proc([])
        backend = ClaudeBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            async for _event in backend.launch(
                prompt="p",
                worktree_path=tmp_path,
                env=None,
            ):
                pass

            call_kwargs = mock_asyncio.create_subprocess_exec.call_args[1]
            assert call_kwargs["env"] is None


# ------------------------------------------------------------------
# NDJSON event pipeline (mocked subprocess)
# ------------------------------------------------------------------


class TestNdjsonEventPipeline:
    """Test the launch method's NDJSON event streaming with mocked subprocess."""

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
        proc = _make_mock_proc([ndjson_line])
        backend = ClaudeBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        text_events = [e for e in events if isinstance(e, TextEvent)]
        assert len(text_events) == 1
        assert text_events[0].text == "Hello world"

    @pytest.mark.asyncio
    async def test_streams_usage_event(self, tmp_path: Path) -> None:
        """Usage data from assistant message is yielded."""
        ndjson_line = json.dumps(
            {
                "type": "assistant",
                "message": {
                    "content": [{"type": "text", "text": "hi"}],
                    "usage": {
                        "input_tokens": 100,
                        "output_tokens": 50,
                        "cache_read_input_tokens": 20,
                        "cache_creation_input_tokens": 10,
                    },
                },
            }
        )
        proc = _make_mock_proc([ndjson_line])
        backend = ClaudeBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        usage_events = [e for e in events if isinstance(e, UsageEvent)]
        assert len(usage_events) == 1
        assert usage_events[0].input_tokens == 100
        assert usage_events[0].output_tokens == 50
        assert usage_events[0].cache_read_tokens == 20
        assert usage_events[0].cache_write_tokens == 10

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
        proc = _make_mock_proc([ndjson_line])
        backend = ClaudeBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        result_events = [e for e in events if isinstance(e, ResultEvent)]
        assert len(result_events) == 1
        assert result_events[0].duration_seconds == 5.0
        assert result_events[0].cost_usd == 0.05
        assert result_events[0].is_success is True

    @pytest.mark.asyncio
    async def test_streams_tool_use_event(self, tmp_path: Path) -> None:
        """Tool use events are yielded from assistant messages."""
        ndjson_line = json.dumps(
            {
                "type": "assistant",
                "message": {
                    "content": [
                        {
                            "type": "tool_use",
                            "name": "Read",
                            "input": {"file_path": "/tmp/test.py"},
                        }
                    ],
                    "usage": {"input_tokens": 10, "output_tokens": 5},
                },
            }
        )
        proc = _make_mock_proc([ndjson_line])
        backend = ClaudeBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        tool_events = [e for e in events if isinstance(e, ToolUseEvent)]
        assert len(tool_events) == 1
        assert tool_events[0].tool_name == "Read"

    @pytest.mark.asyncio
    async def test_streams_tool_result_event(self, tmp_path: Path) -> None:
        """Tool result events are yielded from user messages."""
        ndjson_line = json.dumps(
            {
                "type": "user",
                "message": {
                    "content": [
                        {
                            "type": "tool_result",
                            "content": "file contents here",
                            "is_error": False,
                        }
                    ],
                },
            }
        )
        proc = _make_mock_proc([ndjson_line])
        backend = ClaudeBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        result_events = [e for e in events if isinstance(e, ToolResultEvent)]
        assert len(result_events) == 1
        assert result_events[0].output == "file contents here"
        assert result_events[0].is_error is False

    @pytest.mark.asyncio
    async def test_streams_thinking_event(self, tmp_path: Path) -> None:
        """Thinking events are yielded from assistant messages."""
        ndjson_line = json.dumps(
            {
                "type": "assistant",
                "message": {
                    "content": [
                        {"type": "thinking", "thinking": "Let me reason about this"}
                    ],
                    "usage": {"input_tokens": 10, "output_tokens": 5},
                },
            }
        )
        proc = _make_mock_proc([ndjson_line])
        backend = ClaudeBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        thinking_events = [e for e in events if isinstance(e, ThinkingEvent)]
        assert len(thinking_events) == 1
        assert thinking_events[0].text == "Let me reason about this"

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
                    "type": "assistant",
                    "message": {
                        "content": [
                            {
                                "type": "tool_use",
                                "name": "Bash",
                                "input": {"command": "ls"},
                            }
                        ],
                        "usage": {"input_tokens": 20, "output_tokens": 15},
                    },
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
        proc = _make_mock_proc(lines)
        backend = ClaudeBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        # Expect: TextEvent, UsageEvent, ToolUseEvent, UsageEvent, ResultEvent
        assert len(events) == 5
        assert isinstance(events[0], TextEvent)
        assert isinstance(events[1], UsageEvent)
        assert isinstance(events[2], ToolUseEvent)
        assert isinstance(events[3], UsageEvent)
        assert isinstance(events[4], ResultEvent)

    @pytest.mark.asyncio
    async def test_ignores_system_lines(self, tmp_path: Path) -> None:
        """System NDJSON lines are ignored (produce no events)."""
        ndjson_line = json.dumps({"type": "system", "message": "init"})
        proc = _make_mock_proc([ndjson_line])
        backend = ClaudeBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        assert events == []

    @pytest.mark.asyncio
    async def test_ignores_invalid_json(self, tmp_path: Path) -> None:
        """Non-JSON lines are silently ignored."""
        proc = _make_mock_proc(["not json at all"])
        backend = ClaudeBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        assert events == []

    @pytest.mark.asyncio
    async def test_empty_stdout(self, tmp_path: Path) -> None:
        """An empty stdout produces no events."""
        proc = _make_mock_proc([])
        backend = ClaudeBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        assert events == []

    @pytest.mark.asyncio
    async def test_mixed_valid_and_invalid_lines(self, tmp_path: Path) -> None:
        """Valid lines produce events; invalid lines are silently skipped."""
        valid_line = json.dumps(
            {
                "type": "assistant",
                "message": {
                    "content": [{"type": "text", "text": "hello"}],
                    "usage": {"input_tokens": 1, "output_tokens": 1},
                },
            }
        )
        lines = ["garbage", valid_line, "more garbage", ""]
        proc = _make_mock_proc(lines)
        backend = ClaudeBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        text_events = [e for e in events if isinstance(e, TextEvent)]
        assert len(text_events) == 1
        assert text_events[0].text == "hello"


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
        proc = _make_mock_proc([ndjson_line])
        backend = ClaudeBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            async for _event in backend.launch(prompt="p", worktree_path=tmp_path):
                pass

        log_path = tmp_path / "claude_raw.ndjson"
        assert log_path.exists()
        log_content = log_path.read_text()
        assert ndjson_line in log_content

    @pytest.mark.asyncio
    async def test_log_uses_worktree_path_when_no_log_dir(self, tmp_path: Path) -> None:
        """When log_dir is None, the log file is created in worktree_path."""
        ndjson_line = json.dumps({"type": "system", "message": "init"})
        proc = _make_mock_proc([ndjson_line])
        backend = ClaudeBackend(log_dir=None)

        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            async for _event in backend.launch(prompt="p", worktree_path=tmp_path):
                pass

        log_path = tmp_path / "claude_raw.ndjson"
        assert log_path.exists()

    @pytest.mark.asyncio
    async def test_log_appends_on_multiple_launches(self, tmp_path: Path) -> None:
        """Multiple launches append to the same log file."""
        line1 = json.dumps({"type": "system", "message": "first"})
        line2 = json.dumps({"type": "system", "message": "second"})

        backend = ClaudeBackend(log_dir=tmp_path)

        # First launch
        proc1 = _make_mock_proc([line1])
        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc1)
            async for _event in backend.launch(prompt="p", worktree_path=tmp_path):
                pass

        # Second launch
        proc2 = _make_mock_proc([line2])
        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc2)
            async for _event in backend.launch(prompt="p", worktree_path=tmp_path):
                pass

        log_path = tmp_path / "claude_raw.ndjson"
        log_content = log_path.read_text()
        assert line1 in log_content
        assert line2 in log_content

    @pytest.mark.asyncio
    async def test_each_line_written_with_newline(self, tmp_path: Path) -> None:
        """Each teed line ends with a newline in the log file."""
        lines = [
            json.dumps({"type": "system", "message": "a"}),
            json.dumps({"type": "system", "message": "b"}),
        ]
        proc = _make_mock_proc(lines)
        backend = ClaudeBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)
            async for _event in backend.launch(prompt="p", worktree_path=tmp_path):
                pass

        log_path = tmp_path / "claude_raw.ndjson"
        log_lines = log_path.read_text().strip().split("\n")
        assert len(log_lines) == 2


# ------------------------------------------------------------------
# Process handle and kill
# ------------------------------------------------------------------


class TestProcessHandle:
    def test_process_none_when_idle(self) -> None:
        backend = ClaudeBackend()
        assert backend.process is None

    @pytest.mark.asyncio
    async def test_process_set_during_launch(self, tmp_path: Path) -> None:
        """Process is set during launch and cleared after completion."""
        ndjson_line = json.dumps({"type": "system", "message": "init"})
        proc = _make_mock_proc([ndjson_line])
        backend = ClaudeBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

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

        async def _exploding_iter() -> Any:
            yield b'{"type": "system"}\n'
            raise RuntimeError("boom")

        mock_proc.stdout = _exploding_iter()

        async def _wait() -> int:
            return 0

        mock_proc.wait = _wait
        backend = ClaudeBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=mock_proc)

            with pytest.raises(RuntimeError, match="boom"):
                async for _event in backend.launch(prompt="p", worktree_path=tmp_path):
                    pass

        assert backend.process is None

    def test_kill_noop_when_idle(self) -> None:
        """Calling kill() with no running process does nothing."""
        backend = ClaudeBackend()
        backend.kill()  # should not raise

    def test_kill_noop_when_process_exited(self) -> None:
        """Calling kill() when process already exited does nothing."""
        backend = ClaudeBackend()
        mock_proc = MagicMock()
        mock_proc.returncode = 0  # already exited
        backend._process = mock_proc
        backend.kill()
        mock_proc.send_signal.assert_not_called()

    def test_kill_sends_sigterm(self) -> None:
        """kill() sends SIGTERM to a running subprocess."""
        backend = ClaudeBackend()
        mock_proc = MagicMock()
        mock_proc.returncode = None  # still running
        backend._process = mock_proc
        backend.kill()
        mock_proc.send_signal.assert_called_once_with(signal.SIGTERM)

    def test_kill_handles_process_lookup_error(self) -> None:
        """kill() handles ProcessLookupError (process already gone)."""
        backend = ClaudeBackend()
        mock_proc = MagicMock()
        mock_proc.returncode = None
        mock_proc.send_signal.side_effect = ProcessLookupError
        backend._process = mock_proc
        backend.kill()  # should not raise


# ------------------------------------------------------------------
# Constructor defaults
# ------------------------------------------------------------------


class TestConstructorDefaults:
    def test_default_claude_path(self) -> None:
        backend = ClaudeBackend()
        assert backend._claude_path == "claude"

    def test_default_model_none(self) -> None:
        backend = ClaudeBackend()
        assert backend._model is None

    def test_default_log_dir_none(self) -> None:
        backend = ClaudeBackend()
        assert backend._log_dir is None

    def test_custom_settings(self) -> None:
        backend = ClaudeBackend(
            claude_path="/custom/claude",
            model="sonnet",
            log_dir=Path("/tmp/logs"),
        )
        assert backend._claude_path == "/custom/claude"
        assert backend._model == "sonnet"
        assert backend._log_dir == Path("/tmp/logs")


# ------------------------------------------------------------------
# Launch error handling
# ------------------------------------------------------------------


class TestLaunchErrorHandling:
    """Tests for error handling when subprocess or log file operations fail."""

    @pytest.mark.asyncio
    async def test_missing_binary_raises_backend_error(self, tmp_path: Path) -> None:
        backend = ClaudeBackend(log_dir=tmp_path)
        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(
                side_effect=FileNotFoundError("No such file: 'claude'")
            )
            with pytest.raises(BackendError, match="Failed to launch claude"):
                async for _event in backend.launch("p", tmp_path):
                    pass

    @pytest.mark.asyncio
    async def test_os_error_on_launch_raises_backend_error(
        self, tmp_path: Path
    ) -> None:
        backend = ClaudeBackend(log_dir=tmp_path)
        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(
                side_effect=OSError("Permission denied")
            )
            with pytest.raises(BackendError, match="Failed to launch claude"):
                async for _event in backend.launch("p", tmp_path):
                    pass

    @pytest.mark.asyncio
    async def test_log_file_open_failure_raises_backend_error(
        self, tmp_path: Path
    ) -> None:
        proc = _make_mock_proc([])
        backend = ClaudeBackend(log_dir=tmp_path / "nonexistent")

        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            with pytest.raises(BackendError, match="Failed to open log file"):
                async for _event in backend.launch("p", tmp_path):
                    pass

    @pytest.mark.asyncio
    async def test_stderr_logged_after_exit(self, tmp_path: Path) -> None:
        """Stderr content is logged after process exits."""
        proc = _make_mock_proc([], returncode=0)
        stderr_mock = AsyncMock()
        stderr_mock.read = AsyncMock(return_value=b"some warning")
        proc.stderr = stderr_mock

        backend = ClaudeBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.claude_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            async for _event in backend.launch("p", tmp_path):
                pass

        stderr_mock.read.assert_awaited_once()
