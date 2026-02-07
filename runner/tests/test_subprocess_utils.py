"""Tests for subprocess_utils module."""

from __future__ import annotations

from pathlib import Path

from choochoo.subprocess_utils import run_command


class TestRunCommand:
    """run_command executes subprocesses correctly."""

    async def test_successful_command(self, tmp_path: Path) -> None:
        rc, stdout, stderr = await run_command(["echo", "hello"], cwd=str(tmp_path))
        assert rc == 0
        assert "hello" in stdout

    async def test_failing_command(self, tmp_path: Path) -> None:
        rc, stdout, stderr = await run_command(["false"], cwd=str(tmp_path))
        assert rc != 0

    async def test_command_not_found(self, tmp_path: Path) -> None:
        rc, stdout, stderr = await run_command(
            ["this_command_does_not_exist_xyz"], cwd=str(tmp_path)
        )
        assert rc == -1
        assert "not found" in stderr.lower() or "Command not found" in stderr

    async def test_timeout(self, tmp_path: Path) -> None:
        rc, stdout, stderr = await run_command(["sleep", "10"], cwd=str(tmp_path), timeout=0.1)
        assert rc == -1
        assert "timed out" in stderr.lower()

    async def test_captures_stderr(self, tmp_path: Path) -> None:
        rc, stdout, stderr = await run_command(
            ["sh", "-c", "echo err >&2; exit 1"], cwd=str(tmp_path)
        )
        assert rc == 1
        assert "err" in stderr

    async def test_cwd_is_respected(self, tmp_path: Path) -> None:
        rc, stdout, stderr = await run_command(["pwd"], cwd=str(tmp_path))
        assert rc == 0
        # Resolve symlinks for macOS /private/tmp
        assert Path(stdout.strip()).resolve() == tmp_path.resolve()
