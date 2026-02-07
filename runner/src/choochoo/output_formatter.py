"""Output formatters for Choo Choo Ralph runner.

This module provides two formatters that write **program output** to **stdout**:

- :class:`RichOutputFormatter` — coloured, structured output for interactive
  terminals (when stdout is a TTY).
- :class:`PlainOutputFormatter` — unadorned plain-text output suitable for
  pipes, log files, and CI environments.

Both formatters are controlled by the ``--verbose`` / ``--quiet`` CLI flags
(via the :class:`Verbosity` enum).  They are completely independent of
Python's :mod:`logging` module — diagnostic logging is handled separately
and written to **stderr** (see :func:`choochoo.cli.setup_logging`).
"""

from __future__ import annotations

import enum
import logging
import sys
import time
from collections import deque
from typing import TYPE_CHECKING

from rich.console import Console, Group, RenderableType
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

if TYPE_CHECKING:
    from choochoo.beads_client import BeadSummary

from choochoo.events import (
    Event,
    ResultEvent,
    TextEvent,
    ThinkingEvent,
    ToolResultEvent,
    ToolUseEvent,
    UsageEvent,
)

logger = logging.getLogger(__name__)


_EXIT_REASON_LABELS: dict[str, str] = {
    "no_work": "All tasks complete",
    "shutdown_signal": "Stopped (Ctrl+C)",
    "stale_state": "Stopped (state.md out of sync with HEAD)",
    "preflight_failed": "Stopped (health check failed)",
    "max_iterations": "Stopped (max iterations reached)",
}


def _friendly_exit_reason(reason: str) -> str:
    """Convert an internal exit_reason code to a human-readable label."""
    return _EXIT_REASON_LABELS.get(reason, reason)


def _extract_task_counts(
    summary: dict[str, object],
) -> tuple[list[str], list[str], int]:
    """Extract completed/failed task lists and remaining count from summary."""
    raw_completed = summary.get("completed_tasks", [])
    raw_failed = summary.get("failed_tasks", [])
    raw_remaining = summary.get("remaining_tasks", 0)
    completed = list(raw_completed) if isinstance(raw_completed, list) else []
    failed = list(raw_failed) if isinstance(raw_failed, list) else []
    remaining = int(raw_remaining) if isinstance(raw_remaining, int) else 0
    return completed, failed, remaining


class Verbosity(enum.Enum):
    """Output verbosity level for formatters."""

    QUIET = "quiet"
    NORMAL = "normal"
    VERBOSE = "verbose"


class PlainOutputFormatter:
    """Plain-text output formatter that writes directly to stdout.

    Provides a simple, uncoloured display of agent activity suitable for
    headless, CI, or piped usage.  Output is written via :func:`print` to
    ``sys.stdout`` so it can be captured with standard shell redirection.

    This formatter never touches Python :mod:`logging` — it is purely a
    program-output channel.  Diagnostic logging goes to stderr via the
    separate :func:`choochoo.cli.setup_logging` configuration.
    """

    def __init__(
        self, *, verbosity: Verbosity = Verbosity.NORMAL, show_timestamps: bool = True
    ) -> None:
        self._verbosity = verbosity
        self._show_timestamps = show_timestamps
        self._start_time = time.monotonic()

    def _elapsed(self) -> str:
        """Return elapsed time since formatter creation as a formatted string.

        Returns an empty string when timestamps are disabled.
        """
        if not self._show_timestamps:
            return ""
        total_seconds = int(time.monotonic() - self._start_time)
        hours, remainder = divmod(total_seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        if hours > 0:
            return f"[{hours:d}:{minutes:02d}:{seconds:02d}]"
        return f"[{minutes:d}:{seconds:02d}]"

    @property
    def verbosity(self) -> Verbosity:
        """Return the current verbosity level."""
        return self._verbosity

    def handle(self, event: Event) -> None:
        """Format and print a single event to stdout.

        Verbosity semantics:
        - QUIET: suppress agent chatter, but still show hard errors.
        - NORMAL: show text and tool calls, hide thinking and token usage.
        - VERBOSE: show everything.
        """
        if isinstance(event, TextEvent):
            if self._verbosity is not Verbosity.QUIET:
                self._print(self._elapsed(), "🗣️", _truncate(event.text, 120))
        elif isinstance(event, ThinkingEvent):
            if self._verbosity is Verbosity.VERBOSE:
                self._print(self._elapsed(), "🧠", _truncate(event.text))
        elif isinstance(event, ToolUseEvent):
            detail = _format_tool_detail(event)
            logger.info("Tool call: %s - %s", event.name, detail)
            if self._verbosity is not Verbosity.QUIET:
                self._print(self._elapsed(), "🔧", f"{event.name} - {detail}")
        elif isinstance(event, ToolResultEvent):
            logger.info(
                "Tool result: error=%s content=%s",
                event.is_error,
                _truncate(event.content),
            )
            if event.is_error and self._verbosity is not Verbosity.QUIET:
                self._print(self._elapsed(), "❌", _truncate(event.content))
            elif self._verbosity is Verbosity.VERBOSE:
                self._print(self._elapsed(), _truncate(event.content))
        elif isinstance(event, UsageEvent):
            if self._verbosity is Verbosity.VERBOSE:
                self._print(
                    self._elapsed(),
                    "[usage]",
                    f"in={event.input_tokens} out={event.output_tokens} "
                    f"cache_read={event.cache_read_tokens} "
                    f"cache_create={event.cache_creation_tokens}",
                )
        elif isinstance(event, ResultEvent):
            # ResultEvent.success comes from the Claude CLI's stream-json
            # output and is unreliable — it reports failure on normal exits.
            # The runner determines actual outcome from result.json, so we
            # display a neutral message here and let the runner log the real
            # outcome (committed / blocked / etc.) separately.
            if self._verbosity is not Verbosity.QUIET:
                cost = f"${event.total_cost_usd:.4f}" if event.total_cost_usd is not None else "N/A"
                self._print(
                    self._elapsed(),
                    f"🏁 Agent exited  duration={event.duration_ms}ms  cost={cost}",
                )

    def warn(self, message: str) -> None:
        """Print a warning visible at all verbosity levels except QUIET."""
        if self._verbosity is not Verbosity.QUIET:
            self._print(self._elapsed(), f"⚠️  {message}")

    def preflight_status(self, passed: bool, reason: str = "") -> None:
        """Print pre-flight check result."""
        if self._verbosity is not Verbosity.QUIET:
            if passed:
                self._print(self._elapsed(), "🛫 ✅ Pre-flight OK")
            else:
                self._print(self._elapsed(), f"🛫 ❌ Pre-flight failed: {reason}")

    def task_info(self, epic_id: str, title: str, n_steps: int) -> None:
        """Print which task the runner is working on."""
        if self._verbosity is not Verbosity.QUIET:
            steps = f"({n_steps} step{'s' if n_steps != 1 else ''})" if n_steps else "(no steps)"
            self._print(self._elapsed(), f"📿 {epic_id} — {title} {steps}")

    def agent_start(self, attempt: int, max_attempts: int) -> None:
        """Print agent launch marker."""
        if self._verbosity is not Verbosity.QUIET:
            if attempt == 0:
                self._print(self._elapsed(), "🤖 Agent started")
            else:
                self._print(self._elapsed(), f"🤖 Agent retry {attempt + 1}/{max_attempts}")

    def verification_start(self, n_checks: int) -> None:
        """Print that verification is starting."""
        if self._verbosity is not Verbosity.QUIET:
            self._print(self._elapsed(), f"🔬 Running verification ({n_checks} check(s))...")

    def verification_status(
        self, passed: bool, n_passed: int, n_total: int, errors: list[str] | None = None
    ) -> None:
        """Print verification result."""
        if self._verbosity is not Verbosity.QUIET:
            if passed:
                self._print(self._elapsed(), f"🔬 ✅ Verification passed ({n_passed}/{n_total})")
            else:
                n_failed = n_total - n_passed
                self._print(
                    self._elapsed(),
                    f"🔬 ❌ Verification FAILED ({n_failed}/{n_total} failed)",
                )
                for err in errors or []:
                    self._print("", f"  ↳ {_truncate(err, 120)}")

    def commit_info(self, short_hash: str, message: str) -> None:
        """Print git commit result."""
        if self._verbosity is not Verbosity.QUIET:
            first_line = message.split("\n", 1)[0]
            self._print(self._elapsed(), f"📝 Committed {short_hash}: {first_line}")

    def iteration_start(self, iteration: int) -> None:
        """Print an iteration header."""
        if self._verbosity is not Verbosity.QUIET:
            self._print(self._elapsed(), f"=== 🔄 Iteration {iteration} ===")

    def iteration_end(
        self,
        iteration: int,
        outcome: str = "",
        epic_id: str = "",
        duration_ms: int = 0,
        cost_usd: float | None = None,
    ) -> None:
        """Print an iteration footer with outcome details."""
        if self._verbosity is not Verbosity.QUIET:
            icon = "✅" if outcome == "done" else "❌" if outcome else "🔄"
            parts = [self._elapsed(), f"=== {icon} Iteration {iteration}"]
            if outcome:
                parts.append(outcome)
            if epic_id:
                parts.append(epic_id)
            if duration_ms > 0:
                parts.append(_format_duration(duration_ms))
            if cost_usd is not None:
                parts.append(f"${cost_usd:.2f}")
            self._print(" ".join(parts) + " ===")

    def startup_message(self) -> None:
        """Print the startup banner."""
        if self._verbosity is not Verbosity.QUIET:
            self._print("\U0001f682 choo choo!")

    def work_summary(self, tasks: list[BeadSummary]) -> None:
        """Print a summary of available work at startup."""
        if self._verbosity is Verbosity.QUIET:
            return
        if not tasks:
            self._print(self._elapsed(), "📿 No tasks ready")
            return
        self._print(self._elapsed(), f"📿 {len(tasks)} task(s) ready:")
        for task in tasks:
            self._print(f"  - {task.id}: {task.title}")

    def print_summary(self, summary: dict[str, object]) -> None:
        """Print a human-readable run summary."""
        cost_usd = summary.get("total_cost_usd")
        cost_str = f"${cost_usd:.4f}" if cost_usd is not None else "N/A"
        completed, failed, remaining = _extract_task_counts(summary)
        exit_reason = _friendly_exit_reason(str(summary.get("exit_reason", "")))

        self._print(
            self._elapsed(),
            f"📊 Run summary: {len(completed)} done, {len(failed)} failed,"
            f" {remaining} remaining"
            f" | cost={cost_str}"
            f" | {exit_reason}",
        )

    @staticmethod
    def _print(*parts: str) -> None:
        """Write a line to stdout."""
        print(" ".join(p for p in parts if p), file=sys.stdout, flush=True)


def _format_tool_detail(event: ToolUseEvent) -> str:
    """Return a concise detail string for a tool use event."""
    name = event.name
    inp = event.input

    if name == "Bash":
        return _truncate(str(inp.get("command", "")), 120)
    if name in ("Read", "Edit", "Write"):
        return str(inp.get("file_path", ""))
    if name in ("Grep", "Glob"):
        return str(inp.get("pattern", ""))
    if name == "Task":
        subagent = str(inp.get("subagent_type", ""))
        desc = str(inp.get("description", ""))
        if subagent and desc:
            return f"{subagent}: {desc}"
        return subagent or desc
    # Fallback: tool name + truncated summary of input keys
    parts = []
    for key, val in inp.items():
        parts.append(f"{key}={_truncate(str(val), 40)}")
        if len(parts) >= 3:
            break
    return ", ".join(parts) if parts else ""


def _truncate(text: object, max_len: int = 200) -> str:
    """Truncate text at *max_len* columns or the first line break, whichever comes first."""
    if not isinstance(text, str):
        text = str(text)
    newline = text.find("\n")
    cut = newline if 0 <= newline < max_len else max_len
    if cut >= len(text):
        return text
    return text[:cut] + " [...]"


def _format_duration(ms: int) -> str:
    """Format milliseconds as a human-readable duration string."""
    total_seconds = ms // 1000
    minutes, seconds = divmod(total_seconds, 60)
    if minutes > 0:
        return f"{minutes}m{seconds:02d}s"
    return f"{seconds}s"


class RichOutputFormatter:
    """Rich output formatter for interactive terminal display.

    Writes coloured, structured **program output** to **stdout** via a
    :class:`rich.console.Console` instance.  This is the default formatter
    when stdout is connected to a TTY.

    This formatter is completely independent of Python :mod:`logging`.
    Diagnostic logs are routed to stderr separately (see
    :func:`choochoo.cli.setup_logging`).
    """

    def __init__(
        self,
        *,
        verbosity: Verbosity = Verbosity.NORMAL,
        console: Console | None = None,
        show_timestamps: bool = True,
    ) -> None:
        self._verbosity = verbosity
        self._console = console or Console()
        self._show_timestamps = show_timestamps
        self._start_time = time.monotonic()

    @property
    def verbosity(self) -> Verbosity:
        """Return the current verbosity level."""
        return self._verbosity

    def _elapsed(self) -> str:
        """Return elapsed time since formatter creation as a formatted string.

        Returns an empty string when timestamps are disabled.
        """
        if not self._show_timestamps:
            return ""
        total_seconds = int(time.monotonic() - self._start_time)
        hours, remainder = divmod(total_seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        if hours > 0:
            return f"[{hours:d}:{minutes:02d}:{seconds:02d}]"
        return f"[{minutes:d}:{seconds:02d}]"

    def _elapsed_prefix(self) -> str:
        """Return the elapsed timestamp with dim markup and trailing space, or empty string."""
        elapsed = self._elapsed()
        if not elapsed:
            return ""
        return f"[dim]{elapsed}[/dim] "

    def handle(self, event: Event) -> None:
        """Render a single event to the console.

        Verbosity semantics:
        - QUIET: suppress agent chatter, but still show hard errors.
        - NORMAL: show text and tool calls, hide thinking and token usage.
        - VERBOSE: show everything.
        """
        pfx = self._elapsed_prefix()
        if isinstance(event, TextEvent):
            if self._verbosity is not Verbosity.QUIET:
                self._console.print(f"{pfx}🗣️ {_truncate(event.text, 120)}")
        elif isinstance(event, ThinkingEvent):
            if self._verbosity is Verbosity.VERBOSE:
                self._console.print(f"{pfx}[dim italic]🧠 {_truncate(event.text)}[/dim italic]")
        elif isinstance(event, ToolUseEvent):
            detail = _format_tool_detail(event)
            logger.info("Tool call: %s - %s", event.name, detail)
            if self._verbosity is not Verbosity.QUIET:
                self._console.print(f"{pfx}[bold cyan]🔧 {event.name}[/bold cyan] {detail}")
        elif isinstance(event, ToolResultEvent):
            logger.info(
                "Tool result: error=%s content=%s",
                event.is_error,
                _truncate(event.content),
            )
            if event.is_error and self._verbosity is not Verbosity.QUIET:
                self._console.print(f"{pfx}[bold red]❌[/bold red] {_truncate(event.content)}")
            elif self._verbosity is Verbosity.VERBOSE:
                self._console.print(f"{pfx}[dim]{_truncate(event.content)}[/dim]")
        elif isinstance(event, UsageEvent):
            if self._verbosity is Verbosity.VERBOSE:
                self._console.print(
                    f"[dim]tokens: in={event.input_tokens} out={event.output_tokens} "
                    f"cache_read={event.cache_read_tokens} cache_create={event.cache_creation_tokens}[/dim]"
                )
        elif isinstance(event, ResultEvent):
            # See comment in PlainOutputFormatter.handle — ResultEvent.success
            # is unreliable, so we display a neutral message.
            if self._verbosity is not Verbosity.QUIET:
                cost = f"${event.total_cost_usd:.4f}" if event.total_cost_usd is not None else "N/A"
                self._console.print(
                    f"{pfx}🏁 [dim]Agent exited  duration={event.duration_ms}ms  cost={cost}[/dim]"
                )

    def warn(self, message: str) -> None:
        """Print a warning visible at all verbosity levels except QUIET."""
        if self._verbosity is not Verbosity.QUIET:
            pfx = self._elapsed_prefix()
            self._console.print(f"{pfx}[bold yellow]⚠️  {message}[/bold yellow]")

    def preflight_status(self, passed: bool, reason: str = "") -> None:
        """Print pre-flight check result."""
        if self._verbosity is not Verbosity.QUIET:
            pfx = self._elapsed_prefix()
            if passed:
                self._console.print(f"{pfx}🛫 [green]✅ Pre-flight OK[/green]")
            else:
                self._console.print(f"{pfx}🛫 [bold red]❌ Pre-flight failed: {reason}[/bold red]")

    def task_info(self, epic_id: str, title: str, n_steps: int) -> None:
        """Print which task the runner is working on."""
        if self._verbosity is not Verbosity.QUIET:
            pfx = self._elapsed_prefix()
            steps = f"({n_steps} step{'s' if n_steps != 1 else ''})" if n_steps else "(no steps)"
            self._console.print(f"{pfx}📿 [bold]{epic_id}[/bold]: {title} [dim]{steps}[/dim]")

    def agent_start(self, attempt: int, max_attempts: int) -> None:
        """Print agent launch marker."""
        if self._verbosity is not Verbosity.QUIET:
            pfx = self._elapsed_prefix()
            if attempt == 0:
                self._console.print(f"{pfx}[bold]🤖 Agent started[/bold]")
            else:
                self._console.print(
                    f"{pfx}[bold yellow]🤖 Agent retry {attempt + 1}/{max_attempts}[/bold yellow]"
                )

    def verification_start(self, n_checks: int) -> None:
        """Print that verification is starting."""
        if self._verbosity is not Verbosity.QUIET:
            pfx = self._elapsed_prefix()
            self._console.print(f"{pfx}🔬 [dim]Running verification ({n_checks} check(s))...[/dim]")

    def verification_status(
        self, passed: bool, n_passed: int, n_total: int, errors: list[str] | None = None
    ) -> None:
        """Print verification result."""
        if self._verbosity is not Verbosity.QUIET:
            pfx = self._elapsed_prefix()
            if passed:
                self._console.print(
                    f"{pfx}🔬 [green]✅ Verification passed ({n_passed}/{n_total})[/green]"
                )
            else:
                n_failed = n_total - n_passed
                self._console.print(
                    f"{pfx}🔬 [bold red]❌ Verification FAILED "
                    f"({n_failed}/{n_total} failed)[/bold red]"
                )
                for err in errors or []:
                    self._console.print(f"   [red]↳ {_truncate(err, 120)}[/red]")

    def commit_info(self, short_hash: str, message: str) -> None:
        """Print git commit result."""
        if self._verbosity is not Verbosity.QUIET:
            pfx = self._elapsed_prefix()
            first_line = message.split("\n", 1)[0]
            self._console.print(f"{pfx}📝 Committed [bold]{short_hash}[/bold]: {first_line}")

    def iteration_start(self, iteration: int) -> None:
        """Print an iteration header."""
        if self._verbosity is not Verbosity.QUIET:
            elapsed = self._elapsed()
            title = f"{elapsed} Iteration {iteration}" if elapsed else f"Iteration {iteration}"
            self._console.rule(title)

    def iteration_end(
        self,
        iteration: int,
        outcome: str = "",
        epic_id: str = "",
        duration_ms: int = 0,
        cost_usd: float | None = None,
    ) -> None:
        """Print an iteration footer with outcome details."""
        if self._verbosity is not Verbosity.QUIET:
            elapsed = self._elapsed()
            parts: list[str] = []
            if elapsed:
                parts.append(f"[dim]{elapsed}[/dim]")

            icon = "✅" if outcome == "done" else "❌" if outcome else ""
            parts.append(f"── Iteration {iteration}")
            if icon:
                parts.append(icon)
            if epic_id:
                parts.append(f"[bold]{epic_id}[/bold]")
            if outcome:
                parts.append(outcome)
            if duration_ms > 0:
                parts.append(f"[dim]{_format_duration(duration_ms)}[/dim]")
            if cost_usd is not None:
                parts.append(f"[dim]${cost_usd:.2f}[/dim]")
            parts.append("──")
            self._console.print(" ".join(parts))

    def startup_message(self) -> None:
        """Print the startup banner."""
        if self._verbosity is not Verbosity.QUIET:
            self._console.print("[bold]\U0001f682 choo choo![/bold]")

    def work_summary(self, tasks: list[BeadSummary]) -> None:
        """Print a summary of available work at startup."""
        if self._verbosity is Verbosity.QUIET:
            return
        pfx = self._elapsed_prefix()
        if not tasks:
            self._console.print(f"{pfx}📿 [dim]No tasks ready[/dim]")
            return
        self._console.print(f"{pfx}📿 [bold]{len(tasks)} task(s) ready:[/bold]")
        for task in tasks:
            self._console.print(f"  [dim]○[/dim] {task.id}: {task.title}")

    def print_summary(self, summary: dict[str, object]) -> None:
        """Print a rich run summary."""
        cost_usd = summary.get("total_cost_usd")
        cost_str = f"${cost_usd:.4f}" if cost_usd is not None else "N/A"
        completed, failed, remaining = _extract_task_counts(summary)
        exit_reason = _friendly_exit_reason(str(summary.get("exit_reason", "")))

        elapsed = self._elapsed()
        title = f"{elapsed} 📊 Run Summary" if elapsed else "📊 Run Summary"
        self._console.rule(title)

        # Task counts
        parts = []
        if completed:
            parts.append(f"[green]{len(completed)} done[/green]")
        if failed:
            parts.append(f"[red]{len(failed)} failed[/red]")
        parts.append(f"{remaining} remaining")
        self._console.print(f"  Tasks: {', '.join(parts)}")

        # Completed task IDs
        if completed:
            for task_id in completed:
                self._console.print(f"    [green]✓[/green] {task_id}")
        if failed:
            for task_id in failed:
                self._console.print(f"    [red]✗[/red] {task_id}")

        # Cost and exit reason
        self._console.print(f"  Cost: {cost_str}  {exit_reason}")


# ---------------------------------------------------------------------------
# Status icons for the live task list
# ---------------------------------------------------------------------------

_STATUS_ICONS: dict[str, str] = {
    "pending": "○",
    "in_progress": "▶",
    "done": "✓",
    "failed": "✗",
    "blocked": "⊘",
}


class LiveOutputFormatter:
    """Live-updating output formatter using :class:`rich.live.Live`.

    Renders an in-place, continuously refreshed display in the terminal.
    The display has three sections:

    1. **Header** — startup banner and separator.
    2. **Task list** — each task with a status icon.
    3. **Footer** — iteration number, elapsed time, cost, and a rolling
       tail of the last few agent output lines.

    This formatter implements the :class:`OutputFormatter` protocol defined
    in :mod:`choochoo.runner`.
    """

    def __init__(
        self,
        console: Console,
        show_timestamps: bool = True,
    ) -> None:
        self._console = console
        self._show_timestamps = show_timestamps
        self._start_time = time.monotonic()

        # Internal state --------------------------------------------------
        self._tasks: list[dict[str, str]] = []
        self._current_task_id: str | None = None
        self._rolling_buffer: deque[str] = deque(maxlen=5)
        self._iteration: int = 0
        self._cost_usd: float | None = None

    # -- helpers ----------------------------------------------------------

    def _elapsed(self) -> str:
        """Return elapsed time since creation as ``[M:SS]`` or ``[H:MM:SS]``."""
        if not self._show_timestamps:
            return ""
        total_seconds = int(time.monotonic() - self._start_time)
        hours, remainder = divmod(total_seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        if hours > 0:
            return f"[{hours:d}:{minutes:02d}:{seconds:02d}]"
        return f"[{minutes:d}:{seconds:02d}]"

    def _elapsed_seconds(self) -> int:
        """Return raw elapsed seconds since creation."""
        return int(time.monotonic() - self._start_time)

    # -- render -----------------------------------------------------------

    def _render(self) -> RenderableType:
        """Build a Rich renderable with header, task list, and footer."""
        parts: list[RenderableType] = []

        # --- Header ---
        parts.append(Text("\U0001f682 choo choo!", style="bold"))
        parts.append(Rule())

        # --- Task list ---
        if self._tasks:
            task_table = Table.grid(padding=(0, 1))
            task_table.add_column(width=2)  # icon
            task_table.add_column()  # id + title
            for task in self._tasks:
                icon = _STATUS_ICONS.get(task["status"], "?")
                status = task["status"]
                if status == "done":
                    style = "green"
                elif status == "failed":
                    style = "red"
                elif status == "in_progress":
                    style = "bold cyan"
                else:
                    style = "dim"
                task_table.add_row(
                    Text(icon, style=style),
                    Text(f"{task['id']}: {task['title']}", style=style),
                )
            parts.append(task_table)

        # --- Footer ---
        footer_parts: list[str] = []
        if self._iteration > 0:
            footer_parts.append(f"Iteration {self._iteration}")
        elapsed = self._elapsed()
        if elapsed:
            footer_parts.append(elapsed)
        if self._cost_usd is not None:
            footer_parts.append(f"${self._cost_usd:.4f}")

        if footer_parts:
            parts.append(Rule())
            parts.append(Text(" | ".join(footer_parts), style="dim"))

        # Rolling buffer (agent output tail)
        if self._rolling_buffer:
            for line in self._rolling_buffer:
                parts.append(Text(line, style="dim"))

        return Group(*parts)

    # -- OutputFormatter protocol -----------------------------------------

    @property
    def verbosity(self) -> Verbosity:
        """LiveOutputFormatter always behaves as NORMAL."""
        return Verbosity.NORMAL

    def handle(self, event: Event) -> None:
        """Process a single event, updating internal state."""
        if isinstance(event, TextEvent):
            self._rolling_buffer.append(_truncate(event.text, 120))
        elif isinstance(event, ToolUseEvent):
            detail = _format_tool_detail(event)
            logger.info("Tool call: %s - %s", event.name, detail)
            self._rolling_buffer.append(f"🔧 {event.name} {detail}")
        elif isinstance(event, ToolResultEvent):
            logger.info(
                "Tool result: error=%s content=%s",
                event.is_error,
                _truncate(event.content),
            )
            if event.is_error:
                self._rolling_buffer.append(f"❌ {_truncate(event.content)}")
        elif isinstance(event, ResultEvent):
            self._cost_usd = event.total_cost_usd

    def warn(self, message: str) -> None:
        """Record a warning in the rolling buffer."""
        self._rolling_buffer.append(f"⚠️  {message}")

    def preflight_status(self, passed: bool, reason: str = "") -> None:
        """Record pre-flight result."""
        if passed:
            self._rolling_buffer.append("🛫 ✅ Pre-flight OK")
        else:
            self._rolling_buffer.append(f"🛫 ❌ Pre-flight failed: {reason}")

    def task_info(self, epic_id: str, title: str, n_steps: int) -> None:
        """Update current task tracking."""
        self._current_task_id = epic_id
        # Mark previously in-progress tasks as pending if they aren't done
        for task in self._tasks:
            if task["status"] == "in_progress" and task["id"] != epic_id:
                task["status"] = "pending"
        # Mark matching task as in_progress
        for task in self._tasks:
            if task["id"] == epic_id:
                task["status"] = "in_progress"
                break

    def agent_start(self, attempt: int, max_attempts: int) -> None:
        """Record agent start in the rolling buffer."""
        if attempt == 0:
            self._rolling_buffer.append("🤖 Agent started")
        else:
            self._rolling_buffer.append(f"🤖 Agent retry {attempt + 1}/{max_attempts}")

    def verification_start(self, n_checks: int) -> None:
        """Record verification start."""
        self._rolling_buffer.append(f"🔬 Running verification ({n_checks} check(s))...")

    def verification_status(
        self, passed: bool, n_passed: int, n_total: int, errors: list[str] | None = None
    ) -> None:
        """Record verification result and update current task status."""
        if passed:
            self._rolling_buffer.append(f"🔬 ✅ Verification passed ({n_passed}/{n_total})")
        else:
            n_failed = n_total - n_passed
            self._rolling_buffer.append(f"🔬 ❌ Verification FAILED ({n_failed}/{n_total} failed)")
        # Update current task status
        if self._current_task_id:
            for task in self._tasks:
                if task["id"] == self._current_task_id:
                    task["status"] = "done" if passed else "failed"
                    break

    def commit_info(self, short_hash: str, message: str) -> None:
        """Record commit info."""
        first_line = message.split("\n", 1)[0]
        self._rolling_buffer.append(f"📝 Committed {short_hash}: {first_line}")

    def iteration_start(self, iteration: int) -> None:
        """Update the iteration counter and mark current task as in-progress."""
        self._iteration = iteration
        if self._current_task_id:
            for task in self._tasks:
                if task["id"] == self._current_task_id:
                    task["status"] = "in_progress"
                    break

    def iteration_end(
        self,
        iteration: int,
        outcome: str = "",
        epic_id: str = "",
        duration_ms: int = 0,
        cost_usd: float | None = None,
    ) -> None:
        """Update task status, cost, and elapsed time from iteration end."""
        if cost_usd is not None:
            self._cost_usd = cost_usd
        # Update task status based on outcome
        task_id = epic_id or self._current_task_id
        if task_id and outcome:
            new_status = "done" if outcome == "done" else "failed"
            for task in self._tasks:
                if task["id"] == task_id:
                    task["status"] = new_status
                    break

    def startup_message(self) -> None:
        """Render the header (choo choo! + separator)."""
        self._console.print(Text("\U0001f682 choo choo!", style="bold"))
        self._console.print(Rule())

    def work_summary(self, tasks: list[BeadSummary]) -> None:
        """Populate the internal task list from BeadSummary objects."""
        self._tasks = [{"id": task.id, "title": task.title, "status": "pending"} for task in tasks]

    def print_summary(self, summary: dict[str, object]) -> None:
        """Print a final run summary (non-live)."""
        cost_usd = summary.get("total_cost_usd")
        cost_str = f"${cost_usd:.4f}" if cost_usd is not None else "N/A"
        completed, failed, remaining = _extract_task_counts(summary)
        exit_reason = _friendly_exit_reason(str(summary.get("exit_reason", "")))

        elapsed = self._elapsed()
        title = f"{elapsed} 📊 Run Summary" if elapsed else "📊 Run Summary"
        self._console.rule(title)
        parts = []
        if completed:
            parts.append(f"[green]{len(completed)} done[/green]")
        if failed:
            parts.append(f"[red]{len(failed)} failed[/red]")
        parts.append(f"{remaining} remaining")
        self._console.print(f"  Tasks: {', '.join(parts)}")
        if completed:
            for task_id in completed:
                self._console.print(f"    [green]✓[/green] {task_id}")
        if failed:
            for task_id in failed:
                self._console.print(f"    [red]✗[/red] {task_id}")
        self._console.print(f"  Cost: {cost_str}  {exit_reason}")
