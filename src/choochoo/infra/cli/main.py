"""CLI entry point for the Choo Choo runner.

Click command group with a default ``run`` subcommand.  The main
``choochoo`` command invokes ``run`` when no subcommand is given.

Async runtime: manual event loop (wbenny pattern) — ctrl+c raises
KeyboardInterrupt in the synchronous ``run()`` frame where we kill
the backend subprocess and exit with code 130.
Signal registration: SIGUSR1 installed on the event loop.
SIGINT/SIGTERM handled synchronously via KeyboardInterrupt.
Exit codes: 0 = success / no-work, 130 = interrupted, non-zero = failure.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys
from pathlib import Path

import click

from choochoo.adapters import (
    BdClient,
    BeadsAdapter,
    ClaudeBackend,
    CodexBackend,
    CursorBackend,
    GitAdapter,
    GitClient,
    MockBackend,
    PlainOutputFormatter,
    RichOutputFormatter,
    ShellAdapter,
)
from choochoo.application.contracts import BackendProtocol, OutputFormatterProtocol
from choochoo.application.features.run_compound import select_compound
from choochoo.application.features.run_loop import run_compound_loop
from choochoo.application.features.work_molecule import SignalState
from choochoo.config import Config, load_config, merge_cli_overrides
from choochoo.exceptions import (
    ChooChooError,
    NoWorkAvailableError,
)
from choochoo.logging import resolve_log_dir, setup_diagnostic_logging

logger = logging.getLogger(__name__)

VALID_BACKENDS = ("claude", "codex", "cursor", "mock")


class _DefaultGroup(click.Group):
    """Click group that falls through to a default subcommand.

    When no subcommand is given on the command line, the ``run``
    subcommand is invoked automatically.
    """

    def parse_args(self, ctx: click.Context, args: list[str]) -> list[str]:
        # If the first argument is not a known subcommand, prepend "run"
        # so the group dispatches to the default subcommand.  Skip
        # prepending when the first arg is a group-level option
        # (e.g. --version, --help) so Click can handle it directly.
        if not args:
            args = ["run"]
        elif args[0] not in self.commands:
            # Collect all group-level option names (--version, --help, etc.)
            group_opts: set[str] = set()
            for param in self.params:
                group_opts.update(param.opts)
                group_opts.update(param.secondary_opts)
            if args[0] not in group_opts:
                args = ["run", *args]
        return super().parse_args(ctx, args)


@click.group(cls=_DefaultGroup)
@click.version_option("1.0.0", prog_name="Choo Choo")
def main() -> None:
    """Choo Choo - autonomous coding agent runner."""
    os.environ.setdefault("GIT_TERMINAL_PROMPT", "0")


@main.command()
@click.argument("compound", required=False, default=None)
@click.option(
    "--keep-worktrees",
    is_flag=True,
    default=False,
    help="Retain worktrees and branches after successful completion.",
)
@click.option(
    "--never-keep-worktrees",
    is_flag=True,
    default=False,
    help="Remove worktrees and branches even on failure.",
)
@click.option(
    "--log-dir",
    type=click.Path(path_type=Path),
    default=None,
    help=(
        "Override session log directory "
        "(default: platformdirs.user_log_dir('choochoo'))."
    ),
)
@click.option(
    "--quiet-agent",
    is_flag=True,
    default=False,
    help="Suppress agent activity output (talking, tool use).",
)
@click.option(
    "--agent-args",
    type=str,
    default=None,
    help="Extra CLI arguments forwarded to the agent backend.",
)
@click.option(
    "--recover",
    is_flag=True,
    default=False,
    help="Allow claiming in_progress molecules (crash recovery).",
)
@click.option(
    "--timeout",
    type=int,
    default=None,
    help="Per-agent timeout in seconds.",
)
@click.option(
    "--backend",
    type=click.Choice(VALID_BACKENDS, case_sensitive=False),
    default="claude",
    show_default=True,
    help="Which agent backend to use.",
)
@click.option(
    "--max-retries",
    type=int,
    default=3,
    show_default=True,
    help="Max Inspector retries per molecule before rejecting.",
)
@click.option(
    "--block-threshold",
    type=int,
    default=2,
    show_default=True,
    help="Block/deferred votes before accepting a molecule as stuck.",
)
@click.pass_context
def run(
    ctx: click.Context,
    compound: str | None,
    keep_worktrees: bool,
    never_keep_worktrees: bool,
    log_dir: Path | None,
    quiet_agent: bool,
    agent_args: str | None,
    recover: bool,
    timeout: int | None,
    backend: str,
    max_retries: int,
    block_threshold: int,
) -> None:
    """Run the Choo Choo agent runner.

    COMPOUND is the cursor molecule ID.  If omitted, auto-selects when
    exactly one unblocked molecule is available.
    """
    # Load config from TOML files and merge CLI overrides
    logger.debug("Loading config from TOML files")
    config = load_config()
    config = merge_cli_overrides(
        config,
        backend=backend,
        keep_worktrees=keep_worktrees,
        never_keep_worktrees=never_keep_worktrees,
        log_dir=str(log_dir) if log_dir is not None else None,
        quiet_agent=quiet_agent,
        agent_args=agent_args,
        recover=recover,
        timeout=timeout,
        max_retries=max_retries,
        block_threshold=block_threshold,
    )

    # Resolve log directory (CLI flag → config file → platform default)
    log_dir_override = log_dir or (Path(config.log_dir) if config.log_dir else None)
    resolved_log_dir = resolve_log_dir(log_dir_override)

    # Setup diagnostic logging (stderr via Rich)
    setup_diagnostic_logging()

    logger.debug(
        "Config: backend=%s, recover=%s, timeout=%s, max_retries=%s",
        config.backend,
        config.recover,
        config.timeout,
        config.max_retries,
    )
    logger.debug("Log directory: %s", resolved_log_dir)

    parsed_agent_args: list[str] | None = None
    if agent_args is not None:
        parsed_agent_args = agent_args.split()

    # Convert SIGTERM → KeyboardInterrupt so both ctrl+c and kill
    # follow the same path.
    signal.signal(signal.SIGTERM, signal.default_int_handler)

    loop = asyncio.new_event_loop()
    _backend_ref: list[BackendProtocol] = []

    try:
        loop.run_until_complete(
            _run_async(
                compound=compound,
                config=config,
                log_dir=resolved_log_dir,
                agent_args=parsed_agent_args,
                backend_ref=_backend_ref,
            )
        )
    except KeyboardInterrupt:
        logger.debug("KeyboardInterrupt — killing backend subprocess")
        if _backend_ref:
            _backend_ref[0].kill()
        click.echo("\nInterrupted.")
        ctx.exit(130)
    except NoWorkAvailableError as exc:
        # Path 17: exit code 0 with message
        click.echo(str(exc))
        ctx.exit(0)
    except ChooChooError as exc:
        logger.debug("Fatal: %s", exc, exc_info=True)
        click.echo(f"Error: {exc}")
        ctx.exit(1)
    except Exception as exc:
        logger.debug("Unexpected error: %s", exc, exc_info=True)
        click.echo(f"Error: {exc}")
        ctx.exit(1)
    finally:
        _cancel_all_tasks(loop)
        loop.run_until_complete(loop.shutdown_asyncgens())
        loop.close()


def create_backend(
    backend_name: str,
    config: Config,
    log_dir: Path,
) -> BackendProtocol:
    """Instantiate the appropriate backend adapter.

    Parameters
    ----------
    backend_name:
        One of ``"claude"``, ``"codex"``, ``"cursor"``, ``"mock"``.
    config:
        Loaded application config (for backend-specific sections).
    log_dir:
        Resolved log directory for NDJSON session logs.
    """
    backend_config = config.backends.get(backend_name)
    if backend_name == "claude":
        return ClaudeBackend(log_dir=log_dir)
    if backend_name == "codex":
        return CodexBackend(log_dir=log_dir)
    if backend_name == "cursor":
        output_timeout = (
            float(backend_config.output_timeout)
            if backend_config and backend_config.output_timeout is not None
            else 120.0
        )
        return CursorBackend(output_timeout=output_timeout, log_dir=log_dir)
    if backend_name == "mock":
        return MockBackend()
    raise ChooChooError(
        f"Unknown backend: {backend_name!r}. "
        f"Valid backends: {', '.join(VALID_BACKENDS)}"
    )


def create_output_formatter(
    config: Config,
) -> OutputFormatterProtocol:
    """Select Rich (TTY) or Plain (pipes/CI) output formatter.

    Uses ``sys.stdout.isatty()`` to decide.  When stdout is not a TTY
    (piped, redirected, or running in CI), the plain formatter is used.
    """
    quiet = config.quiet_agent
    if sys.stdout.isatty():
        logger.debug("TTY detected — using RichOutputFormatter (quiet=%s)", quiet)
        return RichOutputFormatter(quiet_agent=quiet)
    logger.debug("Non-TTY detected — using PlainOutputFormatter (quiet=%s)", quiet)
    return PlainOutputFormatter(quiet_agent=quiet)


def _cancel_all_tasks(loop: asyncio.AbstractEventLoop) -> None:
    """Cancel all outstanding tasks on *loop* (from asyncio.run internals)."""
    to_cancel = asyncio.all_tasks(loop)
    if not to_cancel:
        return
    for task in to_cancel:
        task.cancel()
    loop.run_until_complete(asyncio.gather(*to_cancel, return_exceptions=True))


async def _run_async(
    *,
    compound: str | None,
    config: Config,
    log_dir: Path,
    agent_args: list[str] | None,
    backend_ref: list[BackendProtocol] | None = None,
) -> None:
    """Async entry point for the runner.

    Installs SIGUSR1 on the event loop, creates all adapters via
    constructor injection, and delegates to the runner loop.

    SIGINT/SIGTERM are NOT handled here — they raise KeyboardInterrupt
    in the synchronous ``run()`` frame (wbenny pattern).
    """
    # Install SIGUSR1 handler on the event loop
    loop = asyncio.get_running_loop()
    signal_state = SignalState()

    def _loop_sigusr1_handler() -> None:
        signal_state.sigusr1_received = True
        logger.debug("SIGUSR1 received (asyncio) — handoff flag set")

    if config.backend == "codex":
        loop.add_signal_handler(signal.SIGUSR1, lambda: None)
        logger.debug("SIGUSR1 ignored (codex backend)")
    else:
        loop.add_signal_handler(signal.SIGUSR1, _loop_sigusr1_handler)
        logger.debug("SIGUSR1 handler installed on event loop")

    # --- Adapter instantiation (dependency injection) ---
    logger.debug("Creating adapters")
    shell = ShellAdapter()
    bd_client = BdClient()
    beads = BeadsAdapter(bd_client)
    git_client = GitClient()
    git = GitAdapter(git_client)
    backend = create_backend(config.backend, config, log_dir)
    logger.debug("Backend created: %s", type(backend).__name__)

    # Expose backend to the synchronous caller for KeyboardInterrupt cleanup
    if backend_ref is not None:
        backend_ref.append(backend)

    output = create_output_formatter(config)

    # Show banner immediately so the user sees output during compound loading
    output.on_banner(log_dir)

    # --- Select compound and run ---
    logger.debug("Selecting compound (recover=%s, mol_id=%s)", config.recover, compound)
    selection = await select_compound(
        beads,
        git,
        recover=config.recover,
        mol_id=compound,
        on_molecule_loaded=output.on_compound_molecule_loaded,
    )
    logger.debug(
        "Compound selected: %d molecules, feature_branch=%s, skip_claim=%s",
        len(selection.compound.molecules),
        selection.feature_branch,
        selection.skip_claim,
    )

    await run_compound_loop(
        beads=beads,
        git=git,
        shell=shell,
        backend=backend,
        output=output,
        selection=selection,
        config=config,
        signal_state=signal_state,
        log_dir=log_dir,
        agent_args=agent_args,
    )
