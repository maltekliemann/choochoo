"""Tests for CodexBackend — CLI construction, JSONL pipeline, and no handoff."""

from __future__ import annotations

import asyncio
import json
import signal
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from choochoo.adapters.codex_backend import CodexBackend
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
        backend = CodexBackend()
        assert isinstance(backend, BackendProtocol)


# ------------------------------------------------------------------
# CLI construction
# ------------------------------------------------------------------


class TestBuildCliArgs:
    def test_basic_cli_args(self) -> None:
        backend = CodexBackend()
        argv = backend.build_cli_args("Do the task")
        assert argv == [
            "codex",
            "exec",
            "--json",
            "Do the task",
        ]

    def test_custom_codex_path(self) -> None:
        backend = CodexBackend(codex_path="/usr/local/bin/codex")
        argv = backend.build_cli_args("prompt")
        assert argv[0] == "/usr/local/bin/codex"

    def test_prompt_at_end(self) -> None:
        """Prompt is always the last argument."""
        backend = CodexBackend()
        argv = backend.build_cli_args("my prompt text")
        assert argv[-1] == "my prompt text"

    def test_extra_args_before_prompt(self) -> None:
        """Extra args come after --json but before the prompt."""
        backend = CodexBackend()
        argv = backend.build_cli_args("prompt", extra_args=["--model", "o3"])
        assert argv[-1] == "prompt"
        assert argv[-3:-1] == ["--model", "o3"]

    def test_extra_args_none(self) -> None:
        backend = CodexBackend()
        argv_with = backend.build_cli_args("prompt", extra_args=None)
        argv_without = backend.build_cli_args("prompt")
        assert argv_with == argv_without

    def test_empty_extra_args(self) -> None:
        backend = CodexBackend()
        argv = backend.build_cli_args("prompt", extra_args=[])
        basic_argv = backend.build_cli_args("prompt")
        assert argv == basic_argv

    def test_prompt_with_special_characters(self) -> None:
        backend = CodexBackend()
        prompt = "Do \"this\" and 'that' with $vars"
        argv = backend.build_cli_args(prompt)
        assert argv[-1] == prompt

    def test_fixed_flags_always_present(self) -> None:
        """The core flags are always present regardless of options."""
        backend = CodexBackend()
        argv = backend.build_cli_args("p", extra_args=["--foo"])
        assert "exec" in argv
        assert "--json" in argv

    def test_no_verbose_or_dangerously_skip_permissions(self) -> None:
        """Codex does not use --verbose or --dangerously-skip-permissions."""
        backend = CodexBackend()
        argv = backend.build_cli_args("prompt")
        assert "--verbose" not in argv
        assert "--dangerously-skip-permissions" not in argv

    def test_no_model_flag_by_default(self) -> None:
        """Codex backend does not add --model by default."""
        backend = CodexBackend()
        argv = backend.build_cli_args("prompt")
        assert "--model" not in argv

    def test_flag_order(self) -> None:
        """Verify the ordering: executable, exec, --json, extras, prompt."""
        backend = CodexBackend()
        argv = backend.build_cli_args("task", extra_args=["--extra"])
        assert argv[0] == "codex"
        assert argv[1] == "exec"
        assert argv[2] == "--json"
        assert argv[3] == "--extra"
        assert argv[4] == "task"


# ------------------------------------------------------------------
# launch: verifies correct argv is passed to subprocess
# ------------------------------------------------------------------


class TestLaunchSubprocess:
    """Verify that launch() passes correct argv and options to the subprocess."""

    @pytest.mark.asyncio
    async def test_passes_correct_argv(self, tmp_path: Path) -> None:
        """launch() passes build_cli_args output to create_subprocess_exec."""
        proc = _make_mock_proc([])
        backend = CodexBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            async for _event in backend.launch(
                prompt="do the task",
                worktree_path=tmp_path,
                extra_args=["--model", "o3"],
            ):
                pass

            expected_argv = backend.build_cli_args(
                "do the task", extra_args=["--model", "o3"]
            )
            call_args = mock_asyncio.create_subprocess_exec.call_args
            actual_argv = list(call_args[0])
            assert actual_argv == expected_argv

    @pytest.mark.asyncio
    async def test_passes_worktree_as_cwd(self, tmp_path: Path) -> None:
        """launch() sets cwd to worktree_path."""
        proc = _make_mock_proc([])
        backend = CodexBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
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
        backend = CodexBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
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
        backend = CodexBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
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
        backend = CodexBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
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
# JSONL event pipeline (mocked subprocess)
# ------------------------------------------------------------------


class TestJsonlEventPipeline:
    """Test the launch method's JSONL event streaming with Codex parser."""

    @pytest.mark.asyncio
    async def test_streams_text_event(self, tmp_path: Path) -> None:
        """A text event from item.completed agent_message is yielded."""
        jsonl_line = json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "msg-1",
                    "type": "agent_message",
                    "text": "Hello world",
                },
            }
        )
        proc = _make_mock_proc([jsonl_line])
        backend = CodexBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        text_events = [e for e in events if isinstance(e, TextEvent)]
        assert len(text_events) == 1
        assert text_events[0].text == "Hello world"

    @pytest.mark.asyncio
    async def test_streams_thinking_event(self, tmp_path: Path) -> None:
        """A thinking event from item.completed reasoning is yielded."""
        jsonl_line = json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "reason-1",
                    "type": "reasoning",
                    "text": "Let me think about this",
                },
            }
        )
        proc = _make_mock_proc([jsonl_line])
        backend = CodexBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        thinking_events = [e for e in events if isinstance(e, ThinkingEvent)]
        assert len(thinking_events) == 1
        assert thinking_events[0].text == "Let me think about this"

    @pytest.mark.asyncio
    async def test_streams_tool_use_event(self, tmp_path: Path) -> None:
        """Tool use events from command_execution items are yielded."""
        jsonl_line = json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "cmd-1",
                    "type": "command_execution",
                    "command": "ls -la",
                    "exit_code": 0,
                    "aggregated_output": "total 8\ndrwxr-xr-x  2 ...",
                },
            }
        )
        proc = _make_mock_proc([jsonl_line])
        backend = CodexBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        tool_events = [e for e in events if isinstance(e, ToolUseEvent)]
        assert len(tool_events) == 1
        assert tool_events[0].tool_name == "Bash"

    @pytest.mark.asyncio
    async def test_streams_result_event(self, tmp_path: Path) -> None:
        """A result event is yielded from turn.completed."""
        jsonl_line = json.dumps(
            {
                "type": "turn.completed",
                "duration_ms": 5000,
                "total_cost_usd": 0.05,
                "usage": {
                    "input_tokens": 100,
                    "output_tokens": 50,
                },
            }
        )
        proc = _make_mock_proc([jsonl_line])
        backend = CodexBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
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
    async def test_streams_usage_event(self, tmp_path: Path) -> None:
        """Usage data from turn.completed is yielded."""
        jsonl_line = json.dumps(
            {
                "type": "turn.completed",
                "duration_ms": 1000,
                "total_cost_usd": 0.01,
                "usage": {
                    "input_tokens": 100,
                    "output_tokens": 50,
                    "cached_input_tokens": 20,
                    "cache_creation_input_tokens": 10,
                },
            }
        )
        proc = _make_mock_proc([jsonl_line])
        backend = CodexBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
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
    async def test_deduplicates_item_started(self, tmp_path: Path) -> None:
        """item.started is skipped; only item.completed emits events."""
        lines = [
            json.dumps(
                {
                    "type": "item.started",
                    "item": {
                        "id": "msg-1",
                        "type": "agent_message",
                        "text": "partial",
                    },
                }
            ),
            json.dumps(
                {
                    "type": "item.completed",
                    "item": {
                        "id": "msg-1",
                        "type": "agent_message",
                        "text": "Hello world",
                    },
                }
            ),
        ]
        proc = _make_mock_proc(lines)
        backend = CodexBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        text_events = [e for e in events if isinstance(e, TextEvent)]
        assert len(text_events) == 1
        assert text_events[0].text == "Hello world"

    @pytest.mark.asyncio
    async def test_multiple_events_in_stream(self, tmp_path: Path) -> None:
        """Multiple JSONL lines produce multiple events in order."""
        lines = [
            json.dumps(
                {
                    "type": "item.completed",
                    "item": {
                        "id": "msg-1",
                        "type": "agent_message",
                        "text": "Starting",
                    },
                }
            ),
            json.dumps(
                {
                    "type": "item.completed",
                    "item": {
                        "id": "cmd-1",
                        "type": "command_execution",
                        "command": "ls",
                        "exit_code": 0,
                        "aggregated_output": "file.txt",
                    },
                }
            ),
            json.dumps(
                {
                    "type": "turn.completed",
                    "duration_ms": 3000,
                    "total_cost_usd": 0.03,
                    "usage": {"input_tokens": 10, "output_tokens": 5},
                }
            ),
        ]
        proc = _make_mock_proc(lines)
        backend = CodexBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        # TextEvent, ToolUseEvent(Bash), ToolResultEvent, UsageEvent, ResultEvent
        assert isinstance(events[0], TextEvent)
        assert isinstance(events[1], ToolUseEvent)
        assert events[1].tool_name == "Bash"
        assert isinstance(events[2], ToolResultEvent)
        # Usage + Result from turn.completed
        usage_events = [e for e in events if isinstance(e, UsageEvent)]
        result_events = [e for e in events if isinstance(e, ResultEvent)]
        assert len(usage_events) == 1
        assert len(result_events) == 1

    @pytest.mark.asyncio
    async def test_ignores_lifecycle_events(self, tmp_path: Path) -> None:
        """Lifecycle events like thread.started are ignored."""
        jsonl_line = json.dumps({"type": "thread.started"})
        proc = _make_mock_proc([jsonl_line])
        backend = CodexBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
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
        backend = CodexBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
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
        backend = CodexBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        assert events == []

    @pytest.mark.asyncio
    async def test_error_event(self, tmp_path: Path) -> None:
        """Error items produce ToolResultEvent with is_error=True."""
        jsonl_line = json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "err-1",
                    "type": "error",
                    "message": "Something went wrong",
                },
            }
        )
        proc = _make_mock_proc([jsonl_line])
        backend = CodexBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            events: list[Event] = []
            async for event in backend.launch(prompt="p", worktree_path=tmp_path):
                events.append(event)

        error_events = [e for e in events if isinstance(e, ToolResultEvent)]
        assert len(error_events) == 1
        assert error_events[0].is_error is True
        assert error_events[0].output == "Something went wrong"


# ------------------------------------------------------------------
# Log file teeing
# ------------------------------------------------------------------


class TestLogFileTeeing:
    @pytest.mark.asyncio
    async def test_raw_lines_written_to_log(self, tmp_path: Path) -> None:
        """Raw JSONL lines are teed to the log file."""
        jsonl_line = json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "msg-1",
                    "type": "agent_message",
                    "text": "logged",
                },
            }
        )
        proc = _make_mock_proc([jsonl_line])
        backend = CodexBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            async for _event in backend.launch(prompt="p", worktree_path=tmp_path):
                pass

        log_path = tmp_path / "codex_raw.jsonl"
        assert log_path.exists()
        log_content = log_path.read_text()
        assert jsonl_line in log_content

    @pytest.mark.asyncio
    async def test_log_uses_worktree_path_when_no_log_dir(self, tmp_path: Path) -> None:
        """When log_dir is None, the log file is created in worktree_path."""
        jsonl_line = json.dumps({"type": "thread.started"})
        proc = _make_mock_proc([jsonl_line])
        backend = CodexBackend(log_dir=None)

        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            async for _event in backend.launch(prompt="p", worktree_path=tmp_path):
                pass

        log_path = tmp_path / "codex_raw.jsonl"
        assert log_path.exists()

    @pytest.mark.asyncio
    async def test_log_file_name_is_codex(self, tmp_path: Path) -> None:
        """Log file is named codex_raw.jsonl, not claude_raw.ndjson."""
        jsonl_line = json.dumps({"type": "thread.started"})
        proc = _make_mock_proc([jsonl_line])
        backend = CodexBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            async for _event in backend.launch(prompt="p", worktree_path=tmp_path):
                pass

        assert (tmp_path / "codex_raw.jsonl").exists()
        assert not (tmp_path / "claude_raw.ndjson").exists()
        assert not (tmp_path / "cursor_raw.ndjson").exists()

    @pytest.mark.asyncio
    async def test_log_appends_on_multiple_launches(self, tmp_path: Path) -> None:
        """Multiple launches append to the same log file."""
        line1 = json.dumps({"type": "thread.started"})
        line2 = json.dumps(
            {
                "type": "item.completed",
                "item": {
                    "id": "msg-1",
                    "type": "agent_message",
                    "text": "second",
                },
            }
        )

        backend = CodexBackend(log_dir=tmp_path)

        # First launch
        proc1 = _make_mock_proc([line1])
        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc1)
            async for _event in backend.launch(prompt="p", worktree_path=tmp_path):
                pass

        # Second launch
        proc2 = _make_mock_proc([line2])
        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc2)
            async for _event in backend.launch(prompt="p", worktree_path=tmp_path):
                pass

        log_path = tmp_path / "codex_raw.jsonl"
        log_content = log_path.read_text()
        assert line1 in log_content
        assert line2 in log_content

    @pytest.mark.asyncio
    async def test_each_line_written_with_newline(self, tmp_path: Path) -> None:
        """Each teed line ends with a newline in the log file."""
        lines = [
            json.dumps({"type": "thread.started"}),
            json.dumps({"type": "turn.started"}),
        ]
        proc = _make_mock_proc(lines)
        backend = CodexBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)
            async for _event in backend.launch(prompt="p", worktree_path=tmp_path):
                pass

        log_path = tmp_path / "codex_raw.jsonl"
        log_lines = log_path.read_text().strip().split("\n")
        assert len(log_lines) == 2


# ------------------------------------------------------------------
# Process handle and kill
# ------------------------------------------------------------------


class TestProcessHandle:
    def test_process_none_when_idle(self) -> None:
        backend = CodexBackend()
        assert backend.process is None

    @pytest.mark.asyncio
    async def test_process_set_during_launch(self, tmp_path: Path) -> None:
        """Process is set during launch and cleared after completion."""
        jsonl_line = json.dumps({"type": "thread.started"})
        proc = _make_mock_proc([jsonl_line])
        backend = CodexBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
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
            yield b'{"type": "thread.started"}\n'
            raise RuntimeError("boom")

        mock_proc.stdout = _exploding_iter()

        async def _wait() -> int:
            return 0

        mock_proc.wait = _wait
        backend = CodexBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=mock_proc)

            with pytest.raises(RuntimeError, match="boom"):
                async for _event in backend.launch(prompt="p", worktree_path=tmp_path):
                    pass

        assert backend.process is None

    def test_kill_noop_when_idle(self) -> None:
        """Calling kill() with no running process does nothing."""
        backend = CodexBackend()
        backend.kill()  # should not raise

    def test_kill_noop_when_process_exited(self) -> None:
        """Calling kill() when process already exited does nothing."""
        backend = CodexBackend()
        mock_proc = MagicMock()
        mock_proc.returncode = 0  # already exited
        backend._process = mock_proc
        backend.kill()
        mock_proc.send_signal.assert_not_called()

    def test_kill_sends_sigterm(self) -> None:
        """kill() sends SIGTERM to a running subprocess."""
        backend = CodexBackend()
        mock_proc = MagicMock()
        mock_proc.returncode = None  # still running
        backend._process = mock_proc
        backend.kill()
        mock_proc.send_signal.assert_called_once_with(signal.SIGTERM)

    def test_kill_handles_process_lookup_error(self) -> None:
        """kill() handles ProcessLookupError (process already gone)."""
        backend = CodexBackend()
        mock_proc = MagicMock()
        mock_proc.returncode = None
        mock_proc.send_signal.side_effect = ProcessLookupError
        backend._process = mock_proc
        backend.kill()  # should not raise


# ------------------------------------------------------------------
# No handoff support (SIGUSR1 ignored)
# ------------------------------------------------------------------


class TestNoHandoff:
    """Codex backend does NOT support handoff. SIGUSR1 must be ignored."""

    def test_no_sigusr1_handler_installed(self) -> None:
        """CodexBackend does not install a SIGUSR1 handler.

        The runner is responsible for knowing that Codex doesn't support
        handoff.  If SIGUSR1 is received during a Codex session, the
        runner should ignore it (not set a handoff flag).  The backend
        itself has no signal-handling logic.
        """
        backend = CodexBackend()
        # The backend has no signal handler registration — it simply
        # doesn't have any handoff-related state or methods.
        assert not hasattr(backend, "_sigusr1_received")
        assert not hasattr(backend, "sigusr1_received")
        assert not hasattr(backend, "_handoff")
        assert not hasattr(backend, "handoff")
        assert not hasattr(backend, "_on_sigusr1")
        assert not hasattr(backend, "on_sigusr1")

    def test_no_handoff_flag_attribute(self) -> None:
        """CodexBackend has no handoff flag of any kind."""
        backend = CodexBackend()
        # Verify no handoff-related attributes exist
        attr_names = [name for name in dir(backend) if "handoff" in name.lower()]
        assert attr_names == []
        sigusr_names = [name for name in dir(backend) if "sigusr" in name.lower()]
        assert sigusr_names == []


# ------------------------------------------------------------------
# Constructor defaults
# ------------------------------------------------------------------


class TestConstructorDefaults:
    def test_default_codex_path(self) -> None:
        backend = CodexBackend()
        assert backend._codex_path == "codex"

    def test_default_log_dir_none(self) -> None:
        backend = CodexBackend()
        assert backend._log_dir is None

    def test_custom_settings(self) -> None:
        backend = CodexBackend(
            codex_path="/custom/codex",
            log_dir=Path("/tmp/logs"),
        )
        assert backend._codex_path == "/custom/codex"
        assert backend._log_dir == Path("/tmp/logs")


# ------------------------------------------------------------------
# Launch error handling
# ------------------------------------------------------------------


class TestLaunchErrorHandling:
    """Tests for error handling when subprocess or log file operations fail."""

    @pytest.mark.asyncio
    async def test_missing_binary_raises_backend_error(self, tmp_path: Path) -> None:
        backend = CodexBackend(log_dir=tmp_path)
        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(
                side_effect=FileNotFoundError("No such file: 'codex'")
            )
            with pytest.raises(BackendError, match="Failed to launch codex"):
                async for _event in backend.launch("p", tmp_path):
                    pass

    @pytest.mark.asyncio
    async def test_os_error_on_launch_raises_backend_error(
        self, tmp_path: Path
    ) -> None:
        backend = CodexBackend(log_dir=tmp_path)
        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(
                side_effect=OSError("Permission denied")
            )
            with pytest.raises(BackendError, match="Failed to launch codex"):
                async for _event in backend.launch("p", tmp_path):
                    pass

    @pytest.mark.asyncio
    async def test_log_file_open_failure_raises_backend_error(
        self, tmp_path: Path
    ) -> None:
        proc = _make_mock_proc([])
        backend = CodexBackend(log_dir=tmp_path / "nonexistent")

        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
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

        backend = CodexBackend(log_dir=tmp_path)

        with patch("choochoo.adapters.codex_backend.asyncio") as mock_asyncio:
            mock_asyncio.subprocess = asyncio.subprocess
            mock_asyncio.create_subprocess_exec = AsyncMock(return_value=proc)

            async for _event in backend.launch("p", tmp_path):
                pass

        stderr_mock.read.assert_awaited_once()
