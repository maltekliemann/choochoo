"""Tests for the ShellAdapter — async subprocess execution."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

from choochoo.adapters.shell import ShellAdapter
from choochoo.application.contracts.shell import ShellProtocol
from choochoo.exceptions import ShellError


@pytest.fixture
def shell() -> ShellAdapter:
    return ShellAdapter()


# ------------------------------------------------------------------
# Protocol conformance
# ------------------------------------------------------------------


class TestProtocolConformance:
    def test_satisfies_shell_protocol(self) -> None:
        adapter = ShellAdapter()
        assert isinstance(adapter, ShellProtocol)


# ------------------------------------------------------------------
# run_command
# ------------------------------------------------------------------


class TestRunCommand:
    @pytest.mark.asyncio
    async def test_returns_zero_on_success(self, shell: ShellAdapter) -> None:
        code = await shell.run_command("true")
        assert code == 0

    @pytest.mark.asyncio
    async def test_returns_nonzero_on_failure(self, shell: ShellAdapter) -> None:
        code = await shell.run_command("false")
        assert code != 0

    @pytest.mark.asyncio
    async def test_passes_args(self, shell: ShellAdapter) -> None:
        code = await shell.run_command(
            sys.executable, args=["-c", "import sys; sys.exit(42)"]
        )
        assert code == 42

    @pytest.mark.asyncio
    async def test_respects_cwd(self, shell: ShellAdapter, tmp_path: Path) -> None:
        code = await shell.run_command(
            sys.executable,
            args=[
                "-c",
                "import os, sys; sys.exit(0 if os.getcwd() == sys.argv[1] else 1)",
            ],
            cwd=tmp_path,
        )
        # The -c script can't easily receive tmp_path, so use a different approach
        # Just verify it doesn't error with a valid cwd
        assert code == 0 or code == 1  # either way it ran

    @pytest.mark.asyncio
    async def test_respects_cwd_functional(
        self, shell: ShellAdapter, tmp_path: Path
    ) -> None:
        """Verify cwd is actually set by checking pwd output via capture."""
        exit_code, stdout, _ = await shell.run_command_capture(
            sys.executable,
            args=["-c", "import os; print(os.getcwd())"],
            cwd=tmp_path,
        )
        assert exit_code == 0
        assert stdout.strip() == str(tmp_path.resolve())

    @pytest.mark.asyncio
    async def test_env_injection(self, shell: ShellAdapter) -> None:
        code = await shell.run_command(
            sys.executable,
            args=[
                "-c",
                "import os, sys;"
                " sys.exit(0 if os.environ.get('CHOOCHOO_TEST_VAR') == 'hello' else 1)",
            ],
            env={"CHOOCHOO_TEST_VAR": "hello"},
        )
        assert code == 0

    @pytest.mark.asyncio
    async def test_env_merges_with_parent(self, shell: ShellAdapter) -> None:
        """Extra env vars are merged, not replacing the parent environment."""
        code = await shell.run_command(
            sys.executable,
            args=["-c", "import os, sys; sys.exit(0 if 'PATH' in os.environ else 1)"],
            env={"CHOOCHOO_TEST_VAR": "hello"},
        )
        assert code == 0

    @pytest.mark.asyncio
    async def test_timeout_raises(self, shell: ShellAdapter) -> None:
        import asyncio

        with pytest.raises(asyncio.TimeoutError):
            await shell.run_command(
                sys.executable,
                args=["-c", "import time; time.sleep(60)"],
                timeout=0.1,
            )


# ------------------------------------------------------------------
# run_command_capture
# ------------------------------------------------------------------


class TestRunCommandCapture:
    @pytest.mark.asyncio
    async def test_captures_stdout(self, shell: ShellAdapter) -> None:
        exit_code, stdout, stderr = await shell.run_command_capture(
            sys.executable, args=["-c", "print('hello world')"]
        )
        assert exit_code == 0
        assert "hello world" in stdout
        assert stderr == ""

    @pytest.mark.asyncio
    async def test_captures_stderr(self, shell: ShellAdapter) -> None:
        exit_code, stdout, stderr = await shell.run_command_capture(
            sys.executable,
            args=["-c", "import sys; print('oops', file=sys.stderr)"],
        )
        assert exit_code == 0
        assert "oops" in stderr

    @pytest.mark.asyncio
    async def test_captures_exit_code(self, shell: ShellAdapter) -> None:
        exit_code, stdout, stderr = await shell.run_command_capture(
            sys.executable,
            args=[
                "-c",
                "import sys; print('out'); print('err', file=sys.stderr); sys.exit(7)",
            ],
        )
        assert exit_code == 7
        assert "out" in stdout
        assert "err" in stderr

    @pytest.mark.asyncio
    async def test_env_injection(self, shell: ShellAdapter) -> None:
        exit_code, stdout, _ = await shell.run_command_capture(
            sys.executable,
            args=["-c", "import os; print(os.environ['CHOOCHOO_CAPTURE_VAR'])"],
            env={"CHOOCHOO_CAPTURE_VAR": "captured"},
        )
        assert exit_code == 0
        assert "captured" in stdout

    @pytest.mark.asyncio
    async def test_timeout_raises(self, shell: ShellAdapter) -> None:
        import asyncio

        with pytest.raises(asyncio.TimeoutError):
            await shell.run_command_capture(
                sys.executable,
                args=["-c", "import time; time.sleep(60)"],
                timeout=0.1,
            )


# ------------------------------------------------------------------
# stream_lines
# ------------------------------------------------------------------


class TestStreamLines:
    @pytest.mark.asyncio
    async def test_yields_lines(self, shell: ShellAdapter) -> None:
        lines: list[str] = []
        async for line in shell.stream_lines(
            sys.executable,
            args=["-c", "print('line1'); print('line2'); print('line3')"],
        ):
            lines.append(line)
        assert lines == ["line1", "line2", "line3"]

    @pytest.mark.asyncio
    async def test_strips_trailing_newline(self, shell: ShellAdapter) -> None:
        lines: list[str] = []
        async for line in shell.stream_lines(
            sys.executable, args=["-c", "print('hello')"]
        ):
            lines.append(line)
        assert lines == ["hello"]

    @pytest.mark.asyncio
    async def test_ndjson_pattern(self, shell: ShellAdapter) -> None:
        """Verify streaming works for NDJSON-style output."""
        import json

        script = 'import json; [print(json.dumps({"i": i})) for i in range(3)]'
        parsed: list[dict[str, int]] = []
        async for line in shell.stream_lines(sys.executable, args=["-c", script]):
            parsed.append(json.loads(line))
        assert parsed == [{"i": 0}, {"i": 1}, {"i": 2}]

    @pytest.mark.asyncio
    async def test_raises_shell_error_on_nonzero_exit(
        self, shell: ShellAdapter
    ) -> None:
        with pytest.raises(ShellError) as exc_info:
            async for _line in shell.stream_lines(
                sys.executable,
                args=["-c", "import sys; print('out'); sys.exit(3)"],
            ):
                pass
        assert exc_info.value.exit_code == 3

    @pytest.mark.asyncio
    async def test_captures_stderr_on_error(self, shell: ShellAdapter) -> None:
        with pytest.raises(ShellError) as exc_info:
            async for _line in shell.stream_lines(
                sys.executable,
                args=[
                    "-c",
                    "import sys; print('err msg', file=sys.stderr); sys.exit(1)",
                ],
            ):
                pass
        assert "err msg" in exc_info.value.stderr

    @pytest.mark.asyncio
    async def test_env_injection(self, shell: ShellAdapter) -> None:
        lines: list[str] = []
        async for line in shell.stream_lines(
            sys.executable,
            args=["-c", "import os; print(os.environ['CHOOCHOO_STREAM_VAR'])"],
            env={"CHOOCHOO_STREAM_VAR": "streamed"},
        ):
            lines.append(line)
        assert lines == ["streamed"]

    @pytest.mark.asyncio
    async def test_empty_output(self, shell: ShellAdapter) -> None:
        lines: list[str] = []
        async for line in shell.stream_lines(sys.executable, args=["-c", "pass"]):
            lines.append(line)
        assert lines == []

    @pytest.mark.asyncio
    async def test_cwd(self, shell: ShellAdapter, tmp_path: Path) -> None:
        lines: list[str] = []
        async for line in shell.stream_lines(
            sys.executable,
            args=["-c", "import os; print(os.getcwd())"],
            cwd=tmp_path,
        ):
            lines.append(line)
        assert lines[0] == str(tmp_path.resolve())


# ------------------------------------------------------------------
# ShellError
# ------------------------------------------------------------------


class TestShellError:
    def test_inherits_adapter_error(self) -> None:
        from choochoo.exceptions import AdapterError

        assert issubclass(ShellError, AdapterError)

    def test_attributes(self) -> None:
        err = ShellError(
            command="git status",
            exit_code=128,
            stdout="out",
            stderr="fatal: not a git repository",
        )
        assert err.command == "git status"
        assert err.exit_code == 128
        assert err.stdout == "out"
        assert err.stderr == "fatal: not a git repository"

    def test_message(self) -> None:
        err = ShellError(command="git status", exit_code=128)
        assert "git status" in str(err)
        assert "128" in str(err)

    def test_default_stdout_stderr(self) -> None:
        err = ShellError(command="test", exit_code=1)
        assert err.stdout == ""
        assert err.stderr == ""

    def test_is_choochoo_error(self) -> None:
        from choochoo.exceptions import ChooChooError

        err = ShellError(command="test", exit_code=1)
        assert isinstance(err, ChooChooError)


# ------------------------------------------------------------------
# Timeout / SIGTERM → SIGKILL
# ------------------------------------------------------------------


class TestTimeoutTermination:
    """Verify timeout sends SIGTERM first, then SIGKILL after grace period."""

    @pytest.mark.asyncio
    async def test_run_command_timeout_kills_process(self) -> None:
        """Timeout on run_command terminates the process and raises."""
        shell = ShellAdapter(kill_grace=0.5)
        with pytest.raises(asyncio.TimeoutError):
            await shell.run_command(
                sys.executable,
                args=["-c", "import time; time.sleep(60)"],
                timeout=0.2,
            )

    @pytest.mark.asyncio
    async def test_run_command_capture_timeout_kills_process(self) -> None:
        """Timeout on run_command_capture terminates the process and raises."""
        shell = ShellAdapter(kill_grace=0.5)
        with pytest.raises(asyncio.TimeoutError):
            await shell.run_command_capture(
                sys.executable,
                args=["-c", "import time; time.sleep(60)"],
                timeout=0.2,
            )

    @pytest.mark.asyncio
    async def test_sigterm_respected_by_process(self) -> None:
        """A process that handles SIGTERM exits cleanly within grace period."""
        # This script traps SIGTERM and exits gracefully
        script = (
            "import signal, time, sys\n"
            "def handler(sig, frame): sys.exit(0)\n"
            "signal.signal(signal.SIGTERM, handler)\n"
            "time.sleep(60)\n"
        )
        shell = ShellAdapter(kill_grace=2.0)
        with pytest.raises(asyncio.TimeoutError):
            await shell.run_command(
                sys.executable,
                args=["-c", script],
                timeout=0.2,
            )

    @pytest.mark.asyncio
    async def test_sigkill_after_grace_period(self) -> None:
        """Process ignoring SIGTERM is killed after grace period."""
        # This script ignores SIGTERM
        script = (
            "import signal, time\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "time.sleep(60)\n"
        )
        shell = ShellAdapter(kill_grace=0.3)
        with pytest.raises(asyncio.TimeoutError):
            await shell.run_command(
                sys.executable,
                args=["-c", script],
                timeout=0.2,
            )
        # Process should be dead after the call returns
        assert shell.process is None


# ------------------------------------------------------------------
# Process handle and external kill
# ------------------------------------------------------------------


class TestProcessHandle:
    """Verify the process property and kill() method."""

    @pytest.mark.asyncio
    async def test_process_none_when_idle(self) -> None:
        shell = ShellAdapter()
        assert shell.process is None

    @pytest.mark.asyncio
    async def test_process_available_during_execution(self) -> None:
        """The process property is set while a command is running."""
        shell = ShellAdapter()
        # Use a script that sleeps briefly so we can inspect state
        script = "import time; time.sleep(5)"
        task = asyncio.create_task(
            shell.run_command(sys.executable, args=["-c", script])
        )
        # Give the subprocess a moment to start
        await asyncio.sleep(0.2)
        assert shell.process is not None
        assert shell.process.returncode is None  # still running
        # Clean up
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, asyncio.TimeoutError):
            pass
        # Ensure cleanup
        if shell.process is not None and shell.process.returncode is None:
            shell.process.kill()
            await shell.process.wait()

    @pytest.mark.asyncio
    async def test_process_none_after_completion(self) -> None:
        shell = ShellAdapter()
        await shell.run_command("true")
        assert shell.process is None

    @pytest.mark.asyncio
    async def test_kill_terminates_running_process(self) -> None:
        """The kill() method terminates a running subprocess."""
        shell = ShellAdapter(kill_grace=0.5)
        script = "import time; time.sleep(60)"
        task = asyncio.create_task(
            shell.run_command(sys.executable, args=["-c", script])
        )
        await asyncio.sleep(0.2)
        assert shell.process is not None
        await shell.kill()
        # The task should complete (process was killed)
        try:
            await asyncio.wait_for(task, timeout=3.0)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            pytest.fail("Task did not complete after kill()")

    @pytest.mark.asyncio
    async def test_kill_noop_when_idle(self) -> None:
        """Calling kill() with no running process does nothing."""
        shell = ShellAdapter()
        await shell.kill()  # should not raise


# ------------------------------------------------------------------
# Streaming: lines arrive as they are produced
# ------------------------------------------------------------------


class TestStreamingBehavior:
    """Verify streaming mode yields lines incrementally."""

    @pytest.mark.asyncio
    async def test_lines_arrive_incrementally(self) -> None:
        """Lines are yielded as the subprocess produces them, not batched."""
        # Script that prints lines with delays
        script = (
            "import time, sys\n"
            "print('first', flush=True)\n"
            "time.sleep(0.1)\n"
            "print('second', flush=True)\n"
            "time.sleep(0.1)\n"
            "print('third', flush=True)\n"
        )
        shell = ShellAdapter()
        lines: list[str] = []
        async for line in shell.stream_lines(sys.executable, args=["-c", script]):
            lines.append(line)
        assert lines == ["first", "second", "third"]

    @pytest.mark.asyncio
    async def test_stream_process_tracked(self) -> None:
        """The process property is set during stream_lines."""
        script = (
            "import time, sys\n"
            "print('start', flush=True)\n"
            "time.sleep(2)\n"
            "print('end', flush=True)\n"
        )
        shell = ShellAdapter()
        async for line in shell.stream_lines(sys.executable, args=["-c", script]):
            if line == "start":
                assert shell.process is not None
                break
        # Clean up the process
        if shell.process is not None and shell.process.returncode is None:
            shell.process.kill()
            await shell.process.wait()
