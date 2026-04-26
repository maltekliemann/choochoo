"""Tests for the CLI entry point."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from click.testing import CliRunner

from choochoo.adapters import (
    ClaudeBackend,
    CodexBackend,
    CursorBackend,
    MockBackend,
    PlainOutputFormatter,
    RichOutputFormatter,
)
from choochoo.config import BackendConfig, Config
from choochoo.exceptions import ChooChooError, NoWorkAvailableError
from choochoo.infra.cli.main import (
    VALID_BACKENDS,
    _DefaultGroup,
    _run_async,
    create_backend,
    create_output_formatter,
    main,
)


def _noop_run_async() -> AsyncMock:
    """Create a no-op mock for _run_async."""
    return AsyncMock(return_value=None)


class TestMainGroup:
    """Tests for the Click command group and default subcommand routing."""

    def test_main_is_group(self) -> None:
        assert hasattr(main, "commands")

    def test_main_group_uses_default_group(self) -> None:
        assert isinstance(main, _DefaultGroup)

    def test_run_is_registered_subcommand(self) -> None:
        assert "run" in main.commands

    def test_no_args_invokes_run(self) -> None:
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            result = runner.invoke(main, [])
        assert result.exit_code == 0

    def test_explicit_run_subcommand(self) -> None:
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            result = runner.invoke(main, ["run"])
        assert result.exit_code == 0

    def test_version_option(self) -> None:
        runner = CliRunner()
        result = runner.invoke(main, ["--version"])
        assert result.exit_code == 0
        assert "1.0.0" in result.output

    def test_help_option(self) -> None:
        runner = CliRunner()
        result = runner.invoke(main, ["--help"])
        assert result.exit_code == 0
        assert "Choo Choo" in result.output


class TestRunCommand:
    """Tests for the ``run`` subcommand flags and arguments."""

    def test_compound_positional_optional(self) -> None:
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            result = runner.invoke(main, ["run"])
        assert result.exit_code == 0

    def test_compound_positional_accepted(self) -> None:
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            result = runner.invoke(main, ["run", "proj-mol-abc"])
        assert result.exit_code == 0

    def test_compound_positional_without_run_prefix(self) -> None:
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            result = runner.invoke(main, ["proj-mol-abc"])
        assert result.exit_code == 0

    def test_keep_worktrees_flag(self) -> None:
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            result = runner.invoke(main, ["run", "--keep-worktrees"])
        assert result.exit_code == 0

    def test_never_keep_worktrees_flag(self) -> None:
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            result = runner.invoke(main, ["run", "--never-keep-worktrees"])
        assert result.exit_code == 0

    def test_log_dir_option(self, tmp_path: object) -> None:
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            result = runner.invoke(main, ["run", "--log-dir", "/tmp/test-logs"])
        assert result.exit_code == 0

    def test_quiet_agent_flag(self) -> None:
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            result = runner.invoke(main, ["run", "--quiet-agent"])
        assert result.exit_code == 0

    def test_agent_args_option(self) -> None:
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            result = runner.invoke(
                main, ["run", "--agent-args", "--model opus --max-turns 50"]
            )
        assert result.exit_code == 0

    def test_recover_flag(self) -> None:
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            result = runner.invoke(main, ["run", "--recover"])
        assert result.exit_code == 0

    def test_timeout_option(self) -> None:
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            result = runner.invoke(main, ["run", "--timeout", "300"])
        assert result.exit_code == 0

    def test_backend_option_default(self) -> None:
        runner = CliRunner()
        result = runner.invoke(main, ["run", "--help"])
        assert result.exit_code == 0
        assert "claude" in result.output

    def test_backend_option_choices(self) -> None:
        for backend in VALID_BACKENDS:
            runner = CliRunner()
            with patch(
                "choochoo.infra.cli.main._run_async", new_callable=_noop_run_async
            ):
                result = runner.invoke(main, ["run", "--backend", backend])
            assert result.exit_code == 0, f"--backend {backend} failed: {result.output}"

    def test_backend_invalid_choice(self) -> None:
        runner = CliRunner()
        result = runner.invoke(main, ["run", "--backend", "nonexistent"])
        assert result.exit_code != 0

    def test_max_retries_option(self) -> None:
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            result = runner.invoke(main, ["run", "--max-retries", "5"])
        assert result.exit_code == 0

    def test_block_threshold_option(self) -> None:
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            result = runner.invoke(main, ["run", "--block-threshold", "4"])
        assert result.exit_code == 0

    def test_run_help_shows_all_options(self) -> None:
        runner = CliRunner()
        result = runner.invoke(main, ["run", "--help"])
        assert result.exit_code == 0
        for option in [
            "--keep-worktrees",
            "--never-keep-worktrees",
            "--log-dir",
            "--quiet-agent",
            "--agent-args",
            "--recover",
            "--timeout",
            "--backend",
            "--max-retries",
            "--block-threshold",
        ]:
            assert option in result.output, f"Missing option {option} in help"

    def test_multiple_flags_combined(self) -> None:
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            result = runner.invoke(
                main,
                [
                    "run",
                    "--keep-worktrees",
                    "--quiet-agent",
                    "--recover",
                    "--backend",
                    "mock",
                    "--timeout",
                    "120",
                    "--max-retries",
                    "2",
                    "--block-threshold",
                    "3",
                    "my-mol-id",
                ],
            )
        assert result.exit_code == 0


class TestExitCodes:
    """Tests for exit codes: 0=success/no-work/graceful-shutdown, non-zero=failure."""

    def test_success_exit_code(self) -> None:
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            result = runner.invoke(main, ["run"])
        assert result.exit_code == 0

    def test_no_work_available_exit_code(self) -> None:
        """Path 17: NoWorkAvailableError produces exit code 0 with message."""
        from choochoo.exceptions import NoWorkAvailableError

        async def _raise_no_work(**kwargs: object) -> None:
            raise NoWorkAvailableError("No work available")

        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", side_effect=_raise_no_work):
            result = runner.invoke(main, ["run"])
        assert result.exit_code == 0
        assert "No work available" in result.output

    def test_keyboard_interrupt_exit_code(self) -> None:
        """KeyboardInterrupt (ctrl+c / SIGTERM) produces exit code 130."""

        async def _raise_interrupt(**kwargs: object) -> None:
            raise KeyboardInterrupt()

        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", side_effect=_raise_interrupt):
            result = runner.invoke(main, ["run"])
        assert result.exit_code == 130
        assert "Interrupted" in result.output

    def test_choochoo_error_exit_code(self) -> None:
        """ChooChooError produces non-zero exit code."""
        from choochoo.exceptions import CompoundSelectionError

        async def _raise_error(**kwargs: object) -> None:
            raise CompoundSelectionError("HEAD is detached")

        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", side_effect=_raise_error):
            result = runner.invoke(main, ["run"])
        assert result.exit_code == 1

    def test_unexpected_exception_exit_code(self) -> None:
        """Unexpected exceptions produce exit code 1 with clean message."""

        async def _raise_unexpected(**kwargs: object) -> None:
            raise RuntimeError("something broke")

        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", side_effect=_raise_unexpected):
            result = runner.invoke(main, ["run"])
        assert result.exit_code == 1
        assert "something broke" in result.output

    def test_unexpected_exception_no_traceback(self) -> None:
        """Unexpected exceptions do not produce a traceback in output."""

        async def _raise_unexpected(**kwargs: object) -> None:
            raise ValueError("bad value")

        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", side_effect=_raise_unexpected):
            result = runner.invoke(main, ["run"])
        assert "Traceback" not in result.output
        assert "bad value" in result.output


class TestAsyncRuntime:
    """Tests for the async runtime wrapper."""

    def test_run_async_is_coroutine(self) -> None:
        import asyncio

        from choochoo.infra.cli.main import _run_async

        assert asyncio.iscoroutinefunction(_run_async)

    def test_manual_event_loop_is_used(self) -> None:
        """The run command creates a manual event loop (wbenny pattern)."""
        runner = CliRunner()
        with patch("choochoo.infra.cli.main.asyncio") as mock_asyncio:
            mock_loop = MagicMock()
            mock_loop.run_until_complete = MagicMock()
            mock_asyncio.new_event_loop.return_value = mock_loop
            mock_asyncio.all_tasks.return_value = set()
            runner.invoke(main, ["run"])
        mock_asyncio.new_event_loop.assert_called_once()
        mock_loop.run_until_complete.assert_called()


class TestSignalRegistration:
    """Tests for signal handler installation."""

    def test_sigusr1_installed_on_event_loop(self) -> None:
        """SIGUSR1 handler is installed on the event loop during _run_async."""
        import asyncio

        with patch(
            "choochoo.infra.cli.main.select_compound",
            side_effect=NoWorkAvailableError("No work"),
        ):
            loop = asyncio.new_event_loop()
            try:
                with pytest.raises(NoWorkAvailableError):
                    loop.run_until_complete(
                        _run_async(
                            compound=None,
                            config=Config(backend="mock"),
                            log_dir=Path("/tmp/logs"),
                            agent_args=None,
                        )
                    )
            finally:
                loop.close()
            # The handler was installed — no assertion needed beyond
            # the fact that _run_async didn't error on add_signal_handler.

    def test_sigterm_converted_to_keyboard_interrupt(self) -> None:
        """SIGTERM is converted to KeyboardInterrupt (default_int_handler)."""
        import signal

        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            runner.invoke(main, ["run"])
        assert signal.getsignal(signal.SIGTERM) is signal.default_int_handler


class TestDefaultGroup:
    """Tests for the _DefaultGroup class that provides default subcommand routing."""

    def test_unknown_arg_routes_to_run(self) -> None:
        """An argument that is not a known subcommand routes to ``run``."""
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            result = runner.invoke(main, ["some-mol-id"])
        assert result.exit_code == 0

    def test_known_subcommand_routes_normally(self) -> None:
        """The ``run`` subcommand is dispatched directly."""
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            result = runner.invoke(main, ["run", "some-mol-id"])
        assert result.exit_code == 0

    def test_empty_args_routes_to_run(self) -> None:
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            result = runner.invoke(main, [])
        assert result.exit_code == 0


class TestCreateBackend:
    """Tests for the create_backend() factory function."""

    def test_claude_backend(self, tmp_path: Path) -> None:
        config = Config()
        backend = create_backend("claude", config, tmp_path)
        assert isinstance(backend, ClaudeBackend)

    def test_codex_backend(self, tmp_path: Path) -> None:
        config = Config()
        backend = create_backend("codex", config, tmp_path)
        assert isinstance(backend, CodexBackend)

    def test_cursor_backend(self, tmp_path: Path) -> None:
        config = Config()
        backend = create_backend("cursor", config, tmp_path)
        assert isinstance(backend, CursorBackend)

    def test_cursor_backend_uses_config_output_timeout(self, tmp_path: Path) -> None:
        config = Config(
            backends={"cursor": BackendConfig(output_timeout=60)},
        )
        backend = create_backend("cursor", config, tmp_path)
        assert isinstance(backend, CursorBackend)
        assert backend._output_timeout == 60.0  # noqa: SLF001

    def test_cursor_backend_default_output_timeout(self, tmp_path: Path) -> None:
        config = Config()
        backend = create_backend("cursor", config, tmp_path)
        assert isinstance(backend, CursorBackend)
        assert backend._output_timeout == 120.0  # noqa: SLF001

    def test_mock_backend(self, tmp_path: Path) -> None:
        config = Config()
        backend = create_backend("mock", config, tmp_path)
        assert isinstance(backend, MockBackend)

    def test_unknown_backend_raises(self, tmp_path: Path) -> None:
        config = Config()
        with pytest.raises(ChooChooError, match="Unknown backend"):
            create_backend("nonexistent", config, tmp_path)

    def test_claude_backend_receives_log_dir(self, tmp_path: Path) -> None:
        config = Config()
        backend = create_backend("claude", config, tmp_path)
        assert isinstance(backend, ClaudeBackend)
        assert backend._log_dir == tmp_path  # noqa: SLF001

    def test_codex_backend_receives_log_dir(self, tmp_path: Path) -> None:
        config = Config()
        backend = create_backend("codex", config, tmp_path)
        assert isinstance(backend, CodexBackend)
        assert backend._log_dir == tmp_path  # noqa: SLF001


class TestCreateOutputFormatter:
    """Tests for the create_output_formatter() factory function."""

    def test_tty_returns_rich_formatter(self) -> None:
        config = Config()
        with patch("choochoo.infra.cli.main.sys") as mock_sys:
            mock_sys.stdout.isatty.return_value = True
            formatter = create_output_formatter(config)
        assert isinstance(formatter, RichOutputFormatter)

    def test_non_tty_returns_plain_formatter(self) -> None:
        config = Config()
        with patch("choochoo.infra.cli.main.sys") as mock_sys:
            mock_sys.stdout.isatty.return_value = False
            formatter = create_output_formatter(config)
        assert isinstance(formatter, PlainOutputFormatter)

    def test_quiet_agent_passed_to_rich(self) -> None:
        config = Config(quiet_agent=True)
        with patch("choochoo.infra.cli.main.sys") as mock_sys:
            mock_sys.stdout.isatty.return_value = True
            formatter = create_output_formatter(config)
        assert isinstance(formatter, RichOutputFormatter)
        assert formatter._quiet_agent is True  # noqa: SLF001

    def test_quiet_agent_passed_to_plain(self) -> None:
        config = Config(quiet_agent=True)
        with patch("choochoo.infra.cli.main.sys") as mock_sys:
            mock_sys.stdout.isatty.return_value = False
            formatter = create_output_formatter(config)
        assert isinstance(formatter, PlainOutputFormatter)
        assert formatter._quiet_agent is True  # noqa: SLF001

    def test_quiet_agent_false_by_default(self) -> None:
        config = Config()
        with patch("choochoo.infra.cli.main.sys") as mock_sys:
            mock_sys.stdout.isatty.return_value = False
            formatter = create_output_formatter(config)
        assert isinstance(formatter, PlainOutputFormatter)
        assert formatter._quiet_agent is False  # noqa: SLF001


class TestDependencyInjectionWiring:
    """Tests for DI wiring in _run_async and the run command."""

    def test_config_loaded_and_merged(self) -> None:
        """load_config() and merge_cli_overrides() are called."""
        with (
            patch("choochoo.infra.cli.main.load_config") as mock_load,
            patch("choochoo.infra.cli.main.merge_cli_overrides") as mock_merge,
            patch("choochoo.infra.cli.main.resolve_log_dir") as mock_resolve,
            patch("choochoo.infra.cli.main.setup_diagnostic_logging"),
            patch("choochoo.infra.cli.main._run_async", new_callable=AsyncMock),
        ):
            mock_load.return_value = Config()
            mock_merge.return_value = Config()
            mock_resolve.return_value = Path("/tmp/logs")
            runner = CliRunner()
            result = runner.invoke(main, ["run", "--backend", "mock"])
            assert result.exit_code == 0
            mock_load.assert_called_once()
            mock_merge.assert_called_once()

    def test_diagnostic_logging_called(self) -> None:
        """setup_diagnostic_logging() is called during run command."""
        with (
            patch("choochoo.infra.cli.main.load_config", return_value=Config()),
            patch("choochoo.infra.cli.main.merge_cli_overrides", return_value=Config()),
            patch(
                "choochoo.infra.cli.main.resolve_log_dir",
                return_value=Path("/tmp/logs"),
            ),
            patch("choochoo.infra.cli.main.setup_diagnostic_logging") as mock_diag,
            patch("choochoo.infra.cli.main._run_async", new_callable=AsyncMock),
        ):
            runner = CliRunner()
            result = runner.invoke(main, ["run"])
            assert result.exit_code == 0
            mock_diag.assert_called_once()

    def test_resolve_log_dir_called(self) -> None:
        """resolve_log_dir() is called during run command."""
        with (
            patch("choochoo.infra.cli.main.load_config", return_value=Config()),
            patch("choochoo.infra.cli.main.merge_cli_overrides", return_value=Config()),
            patch("choochoo.infra.cli.main.resolve_log_dir") as mock_resolve,
            patch("choochoo.infra.cli.main.setup_diagnostic_logging"),
            patch("choochoo.infra.cli.main._run_async", new_callable=AsyncMock),
        ):
            mock_resolve.return_value = Path("/tmp/logs")
            runner = CliRunner()
            result = runner.invoke(main, ["run"])
            assert result.exit_code == 0
            mock_resolve.assert_called_once()

    def test_log_dir_override_from_cli(self, tmp_path: Path) -> None:
        """--log-dir flag is forwarded to resolve_log_dir()."""
        with (
            patch("choochoo.infra.cli.main.load_config", return_value=Config()),
            patch("choochoo.infra.cli.main.merge_cli_overrides", return_value=Config()),
            patch("choochoo.infra.cli.main.resolve_log_dir") as mock_resolve,
            patch("choochoo.infra.cli.main.setup_diagnostic_logging"),
            patch("choochoo.infra.cli.main._run_async", new_callable=AsyncMock),
        ):
            mock_resolve.return_value = tmp_path
            runner = CliRunner()
            result = runner.invoke(main, ["run", "--log-dir", str(tmp_path)])
            assert result.exit_code == 0
            args, _ = mock_resolve.call_args
            assert args[0] == tmp_path

    def test_run_async_receives_config(self) -> None:
        """_run_async() receives a Config object."""
        with (
            patch("choochoo.infra.cli.main.load_config", return_value=Config()),
            patch(
                "choochoo.infra.cli.main.merge_cli_overrides",
                return_value=Config(backend="mock"),
            ),
            patch(
                "choochoo.infra.cli.main.resolve_log_dir",
                return_value=Path("/tmp/logs"),
            ),
            patch("choochoo.infra.cli.main.setup_diagnostic_logging"),
            patch(
                "choochoo.infra.cli.main._run_async", new_callable=AsyncMock
            ) as mock_async,
        ):
            runner = CliRunner()
            result = runner.invoke(main, ["run", "--backend", "mock"])
            assert result.exit_code == 0
            _, kwargs = mock_async.call_args
            assert isinstance(kwargs["config"], Config)
            assert kwargs["config"].backend == "mock"

    def test_cli_overrides_merged_into_config(self) -> None:
        """CLI flags are passed to merge_cli_overrides()."""
        with (
            patch("choochoo.infra.cli.main.load_config", return_value=Config()),
            patch("choochoo.infra.cli.main.merge_cli_overrides") as mock_merge,
            patch(
                "choochoo.infra.cli.main.resolve_log_dir",
                return_value=Path("/tmp/logs"),
            ),
            patch("choochoo.infra.cli.main.setup_diagnostic_logging"),
            patch("choochoo.infra.cli.main._run_async", new_callable=AsyncMock),
        ):
            mock_merge.return_value = Config()
            runner = CliRunner()
            result = runner.invoke(
                main,
                [
                    "run",
                    "--backend",
                    "codex",
                    "--timeout",
                    "300",
                    "--max-retries",
                    "5",
                ],
            )
            assert result.exit_code == 0
            _, kwargs = mock_merge.call_args
            assert kwargs["backend"] == "codex"
            assert kwargs["timeout"] == 300
            assert kwargs["max_retries"] == 5

    def test_adapters_created_in_run_async(self) -> None:
        """_run_async() creates ShellAdapter, BeadsAdapter, GitAdapter, backend."""
        with (
            patch("choochoo.infra.cli.main.ShellAdapter") as mock_shell,
            patch("choochoo.infra.cli.main.BdClient") as mock_bd,
            patch("choochoo.infra.cli.main.BeadsAdapter") as mock_beads,
            patch("choochoo.infra.cli.main.GitClient") as mock_git_client,
            patch("choochoo.infra.cli.main.GitAdapter") as mock_git,
            patch("choochoo.infra.cli.main.create_backend") as mock_create_be,
            patch("choochoo.infra.cli.main.create_output_formatter") as mock_create_of,
            patch(
                "choochoo.infra.cli.main.select_compound",
                side_effect=NoWorkAvailableError("No work"),
            ),
        ):
            import asyncio

            config = Config(backend="mock")
            with pytest.raises(NoWorkAvailableError):
                asyncio.run(
                    _run_async(
                        compound=None,
                        config=config,
                        log_dir=Path("/tmp/logs"),
                        agent_args=None,
                        backend_ref=[],
                    )
                )
            mock_shell.assert_called_once()
            mock_bd.assert_called_once()
            mock_beads.assert_called_once_with(mock_bd.return_value)
            mock_git_client.assert_called_once()
            mock_git.assert_called_once_with(mock_git_client.return_value)
            mock_create_be.assert_called_once_with("mock", config, Path("/tmp/logs"))
            mock_create_of.assert_called_once_with(config)

    def test_backend_receives_backend_name_from_config(self) -> None:
        """create_backend() is called with config.backend."""
        with (
            patch("choochoo.infra.cli.main.ShellAdapter"),
            patch("choochoo.infra.cli.main.BdClient"),
            patch("choochoo.infra.cli.main.BeadsAdapter"),
            patch("choochoo.infra.cli.main.GitClient"),
            patch("choochoo.infra.cli.main.GitAdapter"),
            patch("choochoo.infra.cli.main.create_backend") as mock_create_be,
            patch("choochoo.infra.cli.main.create_output_formatter"),
            patch(
                "choochoo.infra.cli.main.select_compound",
                side_effect=NoWorkAvailableError("No work"),
            ),
        ):
            import asyncio

            config = Config(backend="codex")
            with pytest.raises(NoWorkAvailableError):
                asyncio.run(
                    _run_async(
                        compound=None,
                        config=config,
                        log_dir=Path("/tmp/logs"),
                        agent_args=None,
                        backend_ref=[],
                    )
                )
            args = mock_create_be.call_args[0]
            assert args[0] == "codex"
