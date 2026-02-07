"""Click-based CLI entry point for choochoo.

Logging & output architecture
------------------------------
The CLI maintains two independent output channels:

**Program output** (stdout)
    Agent text, tool use, iteration markers, and run summaries.  Controlled
    by ``--verbose`` / ``--quiet``.  Written by :class:`RichOutputFormatter`
    (TTY) or :class:`PlainOutputFormatter` (pipe/CI).

**Diagnostic logging** (stderr)
    Startup info, config tracing, warnings, errors, and debug traces.
    Controlled by the ``LOGLEVEL`` environment variable (default ``WARNING``).
    Written by :class:`~rich.logging.RichHandler` when the level is
    ``INFO`` or ``DEBUG``; silenced otherwise.

These two channels are completely independent — adjusting ``LOGLEVEL`` does
not affect program output, and ``--verbose`` / ``--quiet`` do not affect
diagnostic logging.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from pathlib import Path

import click
from rich.console import Console
from rich.logging import RichHandler

from choochoo.beads_client import BeadsClient
from choochoo.backends import get_backend
from choochoo.config import Config, load_config, merge_cli_overrides
from choochoo.output_formatter import (
    PlainOutputFormatter,
    RichOutputFormatter,
    Verbosity,
)
from choochoo.runner import Runner

logger = logging.getLogger(__name__)


class MainHelpGroup(click.Group):
    """Click group that includes `run` details in top-level help output."""

    def get_help(self, ctx: click.Context) -> str:
        """Render base group help plus embedded `run` command help."""
        base_help = super().get_help(ctx)
        run_command = self.get_command(ctx, "run")
        if run_command is None:
            return base_help

        run_ctx = click.Context(
            run_command,
            info_name="run",
            parent=ctx,
        )
        run_help = run_command.get_help(run_ctx)
        return (
            f"{base_help}\n\n"
            "Default behavior:\n"
            f"  `{ctx.command_path}` is equivalent to `{ctx.command_path} run`.\n\n"
            f"{run_help}"
        )


def setup_logging(console: Console) -> None:
    """Configure the ``choochoo`` logger for diagnostic output on stderr.

    Reads the ``LOGLEVEL`` environment variable (default ``"WARNING"``) and
    attaches a :class:`~rich.logging.RichHandler` pointing at *console*
    (which must target stderr) when the level is ``INFO`` or ``DEBUG``.
    At ``WARNING`` and above a :class:`~logging.NullHandler` is used so
    that diagnostic output is silent by default.

    This function configures **diagnostic logging only**.  Program output
    (agent text, tool use, summaries) is handled separately by the output
    formatters and written to stdout.
    """
    level_name = os.environ.get("LOGLEVEL", "WARNING").upper()
    level = getattr(logging, level_name, logging.WARNING)

    choochoo_logger = logging.getLogger("choochoo")
    choochoo_logger.handlers.clear()

    if level <= logging.INFO:
        handler: logging.Handler = RichHandler(
            console=console, show_time=True, show_path=False, markup=True
        )
    else:
        handler = logging.NullHandler()

    choochoo_logger.addHandler(handler)
    choochoo_logger.setLevel(level)
    choochoo_logger.propagate = False


@click.group(invoke_without_command=True, cls=MainHelpGroup)
@click.pass_context
def main(ctx: click.Context) -> None:
    """Backend-agnostic runner for Choo Choo Ralph workflows."""
    if ctx.invoked_subcommand is None:
        ctx.invoke(run_cmd)


@main.command("unblock")
@click.argument("bead_ids", nargs=-1)
@click.option(
    "--all", "unblock_all", is_flag=True, default=False, help="Unblock all blocked tasks."
)
@click.option(
    "--assignee",
    type=str,
    default=None,
    help="Assignee name for task queries (default: from config or 'ralph').",
)
def unblock_cmd(
    bead_ids: tuple[str, ...],
    unblock_all: bool,
    assignee: str | None,
) -> None:
    """Unblock one or more blocked tasks, setting their status back to open."""
    config = load_config()
    effective_assignee = assignee if assignee is not None else config.assignee

    try:
        beads_client = BeadsClient(".")
    except FileNotFoundError as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)

    if not unblock_all and not bead_ids:
        click.echo("Error: provide bead IDs or use --all.", err=True)
        sys.exit(1)

    asyncio.run(_async_unblock(beads_client, effective_assignee, bead_ids, unblock_all))


async def _async_unblock(
    beads_client: BeadsClient,
    assignee: str,
    bead_ids: tuple[str, ...],
    unblock_all: bool,
) -> None:
    """Async implementation of the unblock subcommand."""
    blocked = await beads_client.blocked_tasks(assignee)
    blocked_map = {b.id: b for b in blocked}

    if unblock_all:
        if not blocked:
            click.echo("No blocked tasks found.")
            return
        for bead in blocked:
            await beads_client.update_status(bead.id, "open")
            click.echo(f"Unblocked {bead.id}: {bead.title}")
    else:
        for bead_id in bead_ids:
            if bead_id not in blocked_map:
                click.echo(f"Warning: {bead_id} is not a blocked task, skipping.", err=True)
                continue
            bead = blocked_map[bead_id]
            await beads_client.update_status(bead_id, "open")
            click.echo(f"Unblocked {bead.id}: {bead.title}")


@main.command("run")
@click.option(
    "--backend",
    type=click.Choice(["claude", "codex", "cursor"], case_sensitive=False),
    default="claude",
    show_default=True,
    help="AI backend to use for running tasks.",
)
@click.option(
    "--max-iterations",
    type=int,
    default=100,
    show_default=True,
    help="Maximum number of iteration loops before stopping.",
)
@click.option(
    "--assignee",
    type=str,
    default="ralph",
    show_default=True,
    help="Assignee name for task queries.",
)
@click.option(
    "--verbose",
    is_flag=True,
    default=False,
    help="Enable verbose output with additional detail.",
)
@click.option(
    "--quiet",
    is_flag=True,
    default=False,
    help="Suppress non-essential output.",
)
@click.option(
    "--timestamps/--no-timestamps",
    default=None,
    help="Enable or disable elapsed-time timestamp prefixes (default: on for TTY, off for piped).",
)
@click.pass_context
def run_cmd(
    ctx: click.Context,
    backend: str = "claude",
    max_iterations: int = 100,
    assignee: str = "ralph",
    verbose: bool = False,
    quiet: bool = False,
    timestamps: bool | None = None,
) -> None:
    """Run the Choo Choo Ralph workflow loop."""
    # Diagnostic logging → stderr (via RichHandler).
    log_console = Console(stderr=True)
    setup_logging(log_console)

    # Load config from file, then overlay explicitly-set CLI flags.
    file_config = load_config()
    explicit_overrides = _extract_explicit_cli_params(ctx)
    config = merge_cli_overrides(file_config, **explicit_overrides)

    try:
        asyncio.run(_async_main(config))
    except KeyboardInterrupt:
        logger.info("Interrupted by user.")
        sys.exit(130)


def _extract_explicit_cli_params(ctx: click.Context) -> dict[str, object]:
    """Return only the CLI parameters that the user explicitly provided."""
    explicit: dict[str, object] = {}
    for param_name, value in ctx.params.items():
        source = ctx.get_parameter_source(param_name)
        if source == click.core.ParameterSource.COMMANDLINE:
            explicit[param_name] = value
    return explicit


async def _async_main(config: Config) -> None:
    """Async entry point called by the CLI."""

    logger.info(
        "Starting choochoo: backend=%s max_iterations=%d assignee=%s",
        config.backend,
        config.max_iterations,
        config.assignee,
    )

    try:
        agent_backend = get_backend(config.backend)
    except ValueError as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)

    if not agent_backend.is_available():
        click.echo(
            f"Error: '{config.backend}' CLI not found on $PATH. " f"Please install it first.",
            err=True,
        )
        sys.exit(1)

    backend_config = config.backends.get(config.backend)
    backend_args = backend_config.args if backend_config else []

    logger.info("Backend args: %s", " ".join(backend_args) if backend_args else "(none)")
    logger.debug(
        "Resolved config: verification enabled=%s retries=%d, health_check enabled=%s, state_file=%s",
        config.verification.enabled,
        config.verification.max_retries,
        config.health_check.enabled,
        config.state_file,
    )

    if not Path(".git").is_dir():
        click.echo(
            "Error: not a git repository (no .git directory). "
            "Run choochoo from the root of a git project.",
            err=True,
        )
        sys.exit(1)

    try:
        beads_client = BeadsClient(".")
    except FileNotFoundError as e:
        click.echo(f"Error: {e}", err=True)
        sys.exit(1)

    verbosity = (
        Verbosity.VERBOSE
        if config.verbose
        else Verbosity.QUIET if config.quiet else Verbosity.NORMAL
    )

    is_tty = sys.stdout.isatty()
    show_timestamps = config.timestamps if config.timestamps is not None else is_tty
    if is_tty:
        # Program output → stdout (via Rich Console).
        output_console = Console()
        formatter: PlainOutputFormatter | RichOutputFormatter = RichOutputFormatter(
            verbosity=verbosity,
            console=output_console,
            show_timestamps=show_timestamps,
        )
    else:
        formatter = PlainOutputFormatter(verbosity=verbosity, show_timestamps=show_timestamps)

    logger.debug("Output formatter: %s (tty=%s)", type(formatter).__name__, is_tty)

    runner = Runner(
        config=config,
        backend=agent_backend,
        beads_client=beads_client,
        output_formatter=formatter,
        backend_args=backend_args,
    )

    try:
        iterations = await runner.run()
    except Exception:
        logger.exception("Runner failed with an unexpected error")
        sys.exit(1)

    logger.info("Completed %d iteration(s).", iterations)
