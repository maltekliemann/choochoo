"""Tests for per-backend config args passthrough.

Verifies that per-backend args flow correctly from config through CLI
to backend.launch():
- Default args are passed when no choochoo.toml exists
- Custom args from choochoo.toml override defaults
- Args are included in the subprocess command list
- Empty args list works correctly
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from textwrap import dedent
from unittest.mock import MagicMock, patch

import pytest

from choochoo.backends.claude import ClaudeBackend
from choochoo.backends.codex import CodexBackend
from choochoo.backends.cursor import CursorBackend
from choochoo.beads_client import BeadDetail, BeadSummary, EpicWithChildren
from choochoo.config import (
    BackendConfig,
    Config,
    HealthCheckConfig,
    VerificationConfig,
    load_config,
)
from choochoo.events import Event
from choochoo.runner import Runner

# -- Helpers ------------------------------------------------------------------

_DUMMY_EPIC = BeadDetail(
    id="epic-1",
    title="Test epic",
    description="",
    acceptance_criteria="",
    status="open",
    assignee="ralph",
    priority=1,
    parent_id=None,
    labels=[],
    issue_type="epic",
)

_DUMMY_EPIC_WITH_CHILDREN = EpicWithChildren(epic=_DUMMY_EPIC, children=[])


class _StubConfig:
    """Minimal Config for Runner tests."""

    def __init__(self, **kwargs: object) -> None:
        self.backend: str = kwargs.get("backend", "stub")  # type: ignore[assignment]
        self.max_iterations: int = kwargs.get("max_iterations", 1)  # type: ignore[assignment]
        self.verbose: bool = kwargs.get("verbose", False)  # type: ignore[assignment]
        self.quiet: bool = kwargs.get("quiet", False)  # type: ignore[assignment]
        self.assignee: str = kwargs.get("assignee", "ralph")  # type: ignore[assignment]
        self.max_startup_orphan_resets: int = kwargs.get(  # type: ignore[assignment]
            "max_startup_orphan_resets", 0
        )
        self.state_file: str = ".choochoo/state.md"
        self.result_file_dir: str = ".choochoo/"
        self.health_check: HealthCheckConfig = HealthCheckConfig(allow_dirty_worktree=True)
        self.verification: VerificationConfig = VerificationConfig(enabled=False, max_retries=0)


class _StubBeadsClient:
    """BeadsClient that returns ready then zero."""

    def __init__(self, ready_counts: list[int]) -> None:
        self._counts = list(ready_counts)
        self._i = 0

    def ready_count(self, assignee: str) -> int:
        if self._i >= len(self._counts):
            return 0
        c = self._counts[self._i]
        self._i += 1
        return c

    async def ready_tasks(self, assignee: str, limit: int = 100) -> list:
        return []

    async def blocked_tasks(self, assignee: str) -> list:
        return []

    async def in_progress_tasks(self, assignee: str) -> list:
        return []

    async def next_ready_epic(self, assignee: str) -> EpicWithChildren | None:
        return _DUMMY_EPIC_WITH_CHILDREN

    async def update_status(self, bead_id: str, status: str) -> None:
        pass

    async def claim_epic_if_open(self, epic_id: str) -> bool:
        return True

    async def close(self, bead_id: str) -> None:
        pass

    async def add_comment(self, bead_id: str, author: str, text: str) -> None:
        pass


class _CapturingBackend:
    """Backend that records the args passed to launch()."""

    def __init__(self) -> None:
        self.captured_args: list[list[str]] = []

    async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
        self.captured_args.append(list(args))
        return
        yield  # make it an async generator  # noqa: B027


class _StubFormatter:
    def handle(self, event: Event) -> None:
        pass

    def warn(self, message: str) -> None:
        pass

    def preflight_status(self, passed: bool, reason: str = "") -> None:
        pass

    def task_info(self, epic_id: str, title: str, n_steps: int) -> None:
        pass

    def agent_start(self, attempt: int, max_attempts: int) -> None:
        pass

    def verification_start(self, n_checks: int) -> None:
        pass

    def verification_status(
        self, passed: bool, n_passed: int, n_total: int, errors: list[str] | None = None
    ) -> None:
        pass

    def commit_info(self, short_hash: str, message: str) -> None:
        pass

    def iteration_start(self, iteration: int) -> None:
        pass

    def iteration_end(
        self,
        iteration: int,
        outcome: str = "",
        epic_id: str = "",
        duration_ms: int = 0,
        cost_usd: float | None = None,
    ) -> None:
        pass

    def startup_message(self) -> None:
        pass

    def work_summary(self, tasks: list) -> None:
        pass

    def print_summary(self, summary: dict[str, object]) -> None:
        pass


def _make_claude_process() -> MagicMock:
    """Mock process for Claude backend (uses __aiter__ on stdout)."""
    from unittest.mock import AsyncMock

    proc = MagicMock()
    proc.stdout = _AsyncLineIter([])
    proc.stderr = MagicMock()
    proc.stderr.read = AsyncMock(return_value=b"")
    proc.wait = AsyncMock(return_value=None)
    proc.returncode = 0
    return proc


def _make_cursor_process() -> MagicMock:
    """Mock process for Cursor backend (uses readline on stdout)."""
    from unittest.mock import AsyncMock

    proc = MagicMock()
    proc.stdout = _ReadlineStdout([])
    proc.stderr = MagicMock()
    proc.stderr.read = AsyncMock(return_value=b"")
    proc.wait = AsyncMock(return_value=None)
    proc.returncode = 0
    proc.kill = MagicMock()
    return proc


def _make_codex_process() -> MagicMock:
    """Mock process for Codex backend (uses __aiter__ on stdout)."""
    from unittest.mock import AsyncMock

    proc = MagicMock()
    proc.stdout = _AsyncLineIter([])
    proc.stderr = MagicMock()
    proc.stderr.read = AsyncMock(return_value=b"")
    proc.wait = AsyncMock(return_value=None)
    proc.returncode = 0
    return proc


class _AsyncLineIter:
    def __init__(self, lines: list[bytes]) -> None:
        self._lines = lines
        self._i = 0

    def __aiter__(self) -> _AsyncLineIter:
        return self

    async def __anext__(self) -> bytes:
        if self._i >= len(self._lines):
            raise StopAsyncIteration
        line = self._lines[self._i]
        self._i += 1
        return line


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


# -- Config layer tests -------------------------------------------------------


@pytest.fixture()
def toml_file(tmp_path: Path) -> Path:
    return tmp_path / "choochoo.toml"


class TestDefaultArgsFromConfig:
    """Default args are present when no choochoo.toml exists."""

    def test_claude_default_args(self) -> None:
        """Config() includes default claude args."""
        cfg = Config()
        assert cfg.backends["claude"].args == ["--dangerously-skip-permissions"]

    def test_cursor_default_args(self) -> None:
        """Config() includes default cursor args."""
        cfg = Config()
        assert cfg.backends["cursor"].args == ["--force"]

    def test_codex_default_args(self) -> None:
        """Config() includes default codex args."""
        cfg = Config()
        assert cfg.backends["codex"].args == ["--full-auto"]

    def test_missing_toml_uses_defaults(self, tmp_path: Path) -> None:
        """load_config with no file returns default backend args."""
        cfg = load_config(tmp_path / "nonexistent.toml")
        assert cfg.backends["claude"].args == ["--dangerously-skip-permissions"]
        assert cfg.backends["codex"].args == ["--full-auto"]
        assert cfg.backends["cursor"].args == ["--force"]


class TestCustomArgsFromToml:
    """Custom args from choochoo.toml override defaults."""

    def test_claude_args_overridden(self, toml_file: Path) -> None:
        """TOML [backends.claude] args override the default."""
        toml_file.write_text(dedent("""\
            [backends.claude]
            args = ["--model", "opus", "--dangerously-skip-permissions"]
        """))
        cfg = load_config(toml_file)
        assert cfg.backends["claude"].args == ["--model", "opus", "--dangerously-skip-permissions"]

    def test_cursor_args_overridden(self, toml_file: Path) -> None:
        """TOML [backends.cursor] args override the default."""
        toml_file.write_text(dedent("""\
            [backends.cursor]
            args = ["--timeout", "30"]
        """))
        cfg = load_config(toml_file)
        assert cfg.backends["cursor"].args == ["--timeout", "30"]

    def test_override_preserves_other_defaults(self, toml_file: Path) -> None:
        """Overriding one backend preserves the other's defaults."""
        toml_file.write_text(dedent("""\
            [backends.claude]
            args = ["--custom"]
        """))
        cfg = load_config(toml_file)
        assert cfg.backends["claude"].args == ["--custom"]
        assert cfg.backends["codex"].args == ["--full-auto"]
        assert cfg.backends["cursor"].args == ["--force"]


class TestEmptyArgsList:
    """Empty args list is handled correctly at every layer."""

    def test_empty_args_from_toml(self, toml_file: Path) -> None:
        """An empty args array in TOML produces an empty list."""
        toml_file.write_text(dedent("""\
            [backends.claude]
            args = []
        """))
        cfg = load_config(toml_file)
        assert cfg.backends["claude"].args == []

    def test_empty_section_gives_empty_args(self, toml_file: Path) -> None:
        """A backend section with no args key gives an empty list."""
        toml_file.write_text(dedent("""\
            [backends.claude]
        """))
        cfg = load_config(toml_file)
        assert cfg.backends["claude"].args == []

    def test_backend_config_default_is_empty(self) -> None:
        """BackendConfig() defaults to an empty args list."""
        bc = BackendConfig()
        assert bc.args == []


# -- Runner layer tests -------------------------------------------------------


class TestRunnerForwardsArgs:
    """Runner passes backend_args to backend.launch()."""

    async def test_args_forwarded_to_backend(self) -> None:
        """backend_args are passed through to backend.launch()."""
        backend = _CapturingBackend()
        runner = Runner(
            config=_StubConfig(),
            backend=backend,
            beads_client=_StubBeadsClient([1, 0]),
            output_formatter=_StubFormatter(),
            backend_args=["--dangerously-skip-permissions"],
        )
        await runner.run()
        assert len(backend.captured_args) == 1
        assert backend.captured_args[0] == ["--dangerously-skip-permissions"]

    async def test_empty_args_forwarded(self) -> None:
        """Empty backend_args are forwarded as empty list."""
        backend = _CapturingBackend()
        runner = Runner(
            config=_StubConfig(),
            backend=backend,
            beads_client=_StubBeadsClient([1, 0]),
            output_formatter=_StubFormatter(),
            backend_args=[],
        )
        await runner.run()
        assert backend.captured_args[0] == []

    async def test_none_args_default_to_empty(self) -> None:
        """None backend_args default to empty list."""
        backend = _CapturingBackend()
        runner = Runner(
            config=_StubConfig(),
            backend=backend,
            beads_client=_StubBeadsClient([1, 0]),
            output_formatter=_StubFormatter(),
            backend_args=None,
        )
        await runner.run()
        assert backend.captured_args[0] == []

    async def test_args_forwarded_each_iteration(self) -> None:
        """backend_args are forwarded on every iteration."""
        backend = _CapturingBackend()
        runner = Runner(
            config=_StubConfig(max_iterations=3),
            backend=backend,
            beads_client=_StubBeadsClient([1, 1, 1, 0]),
            output_formatter=_StubFormatter(),
            backend_args=["--flag"],
        )
        await runner.run()
        assert len(backend.captured_args) == 3
        for args in backend.captured_args:
            assert args == ["--flag"]


# -- Backend subprocess layer tests -------------------------------------------


class TestClaudeBackendArgsInCommand:
    """Args appear in the Claude subprocess command list."""

    async def test_default_args_in_command(self) -> None:
        """Default args ['--dangerously-skip-permissions'] appear in subprocess cmd."""
        backend = ClaudeBackend()
        captured_cmd: list[str] = []

        async def fake_exec(*args: str, **kwargs: object) -> MagicMock:
            captured_cmd.extend(args)
            return _make_claude_process()

        with patch(
            "choochoo.backends.claude.asyncio.create_subprocess_exec", side_effect=fake_exec
        ):
            async for _ in backend.launch("prompt", "/tmp", ["--dangerously-skip-permissions"]):
                pass

        assert "--dangerously-skip-permissions" in captured_cmd

    async def test_custom_args_in_command(self) -> None:
        """Custom args appear in the subprocess command."""
        backend = ClaudeBackend()
        captured_cmd: list[str] = []

        async def fake_exec(*args: str, **kwargs: object) -> MagicMock:
            captured_cmd.extend(args)
            return _make_claude_process()

        with patch(
            "choochoo.backends.claude.asyncio.create_subprocess_exec", side_effect=fake_exec
        ):
            async for _ in backend.launch("prompt", "/tmp", ["--model", "opus"]):
                pass

        assert "--model" in captured_cmd
        model_idx = captured_cmd.index("--model")
        assert captured_cmd[model_idx + 1] == "opus"

    async def test_empty_args_produce_base_command_only(self) -> None:
        """Empty args list does not add extra elements to command."""
        backend = ClaudeBackend()
        captured_with_args: list[str] = []
        captured_without_args: list[str] = []

        async def fake_exec_with(*args: str, **kwargs: object) -> MagicMock:
            captured_with_args.extend(args)
            return _make_claude_process()

        async def fake_exec_without(*args: str, **kwargs: object) -> MagicMock:
            captured_without_args.extend(args)
            return _make_claude_process()

        with patch(
            "choochoo.backends.claude.asyncio.create_subprocess_exec", side_effect=fake_exec_without
        ):
            async for _ in backend.launch("prompt", "/tmp", []):
                pass

        with patch(
            "choochoo.backends.claude.asyncio.create_subprocess_exec", side_effect=fake_exec_with
        ):
            async for _ in backend.launch("prompt", "/tmp", ["--extra"]):
                pass

        # Empty args should produce a shorter command than with args
        assert len(captured_without_args) < len(captured_with_args)
        # Base command has expected elements
        assert captured_without_args[0] == "claude"
        assert "-p" in captured_without_args
        assert "--output-format" in captured_without_args

    async def test_args_appended_after_base_command(self) -> None:
        """Args are appended after the base command flags."""
        backend = ClaudeBackend()
        captured_cmd: list[str] = []

        async def fake_exec(*args: str, **kwargs: object) -> MagicMock:
            captured_cmd.extend(args)
            return _make_claude_process()

        with patch(
            "choochoo.backends.claude.asyncio.create_subprocess_exec", side_effect=fake_exec
        ):
            async for _ in backend.launch("prompt", "/tmp", ["--custom-flag"]):
                pass

        custom_idx = captured_cmd.index("--custom-flag")
        prompt_idx = captured_cmd.index("-p")
        assert custom_idx > prompt_idx


class TestCursorBackendArgsInCommand:
    """Args appear in the Cursor subprocess command list."""

    async def test_args_in_cursor_command(self) -> None:
        """Args are appended to the cursor subprocess command."""
        backend = CursorBackend()
        captured_cmd: list[str] = []

        async def fake_exec(*args: str, **kwargs: object) -> MagicMock:
            captured_cmd.extend(args)
            return _make_cursor_process()

        with patch(
            "choochoo.backends.cursor.asyncio.create_subprocess_exec", side_effect=fake_exec
        ):
            async for _ in backend.launch("prompt", "/tmp", ["--force"]):
                pass

        assert "--force" in captured_cmd

    async def test_empty_args_cursor(self) -> None:
        """Empty args list works with cursor backend."""
        backend = CursorBackend()
        captured_cmd: list[str] = []

        async def fake_exec(*args: str, **kwargs: object) -> MagicMock:
            captured_cmd.extend(args)
            return _make_cursor_process()

        with patch(
            "choochoo.backends.cursor.asyncio.create_subprocess_exec", side_effect=fake_exec
        ):
            async for _ in backend.launch("prompt", "/tmp", []):
                pass

        # Should still have base command elements
        assert captured_cmd[0] == "agent"
        assert "-p" in captured_cmd


class TestCodexBackendArgsInCommand:
    """Args appear in the Codex subprocess command list."""

    async def test_default_args_in_codex_command(self) -> None:
        """Default codex args appear in the subprocess command."""
        backend = CodexBackend()
        captured_cmd: list[str] = []

        async def fake_exec(*args: str, **kwargs: object) -> MagicMock:
            captured_cmd.extend(args)
            return _make_codex_process()

        with patch("choochoo.backends.codex.asyncio.create_subprocess_exec", side_effect=fake_exec):
            async for _ in backend.launch("prompt", "/tmp", ["--full-auto"]):
                pass

        assert "--full-auto" in captured_cmd

    async def test_prompt_is_last_arg_for_codex(self) -> None:
        """Codex backend appends prompt as the final positional argument."""
        backend = CodexBackend()
        captured_cmd: list[str] = []

        async def fake_exec(*args: str, **kwargs: object) -> MagicMock:
            captured_cmd.extend(args)
            return _make_codex_process()

        with patch("choochoo.backends.codex.asyncio.create_subprocess_exec", side_effect=fake_exec):
            async for _ in backend.launch("task prompt", "/tmp", ["--full-auto"]):
                pass

        assert captured_cmd[-1] == "task prompt"
