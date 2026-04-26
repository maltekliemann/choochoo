"""RichOutputFormatter — Rich-based TTY output for the runner.

Implements :class:`OutputFormatterProtocol` with colours, emoji prefixes,
elapsed-time stamps, token display (k suffix, em-dash separator), and a
final compound summary table.

Designed for interactive terminals (``isatty() is True``).  For
non-interactive pipes a plain-text formatter should be used instead.
"""

from __future__ import annotations

import time
from pathlib import Path

from rich.console import Console
from rich.markup import escape as _escape
from rich.text import Text

from choochoo.domain.agent_session import TokenUsage
from choochoo.domain.exit_diagnosis import ExitDiagnosis
from choochoo.domain.inspector_result import (
    InspectorResult,
    Passed,
    Rejected,
    VerificationFailed,
    VoteRecorded,
    VoteThresholdReached,
)
from choochoo.domain.refinery_result import (
    MergeConflict,
    Merged,
    RebaseConflict,
    RefineryResult,
)


def _format_tokens_k(n: int) -> str:
    """Format a token count with *k* suffix (e.g. 125000 → ``125k``)."""
    if n >= 1000:
        return f"{n // 1000}k"
    return str(n)


def _token_line(usage: TokenUsage) -> str:
    """Build the ``tokens: in=Xk out=Yk cache=Zk — cost: $N.NN`` line."""
    parts = (
        f"in={_format_tokens_k(usage.input_tokens)} "
        f"out={_format_tokens_k(usage.output_tokens)} "
        f"cache={_format_tokens_k(usage.cache_read_tokens)}"
    )
    return f"tokens: {parts} \u2014 cost: ${usage.cost_usd:.2f}"


def _format_duration(seconds: float) -> str:
    """Format *seconds* as ``Xm Ys`` or ``Ys`` for short durations."""
    total = int(seconds)
    minutes, secs = divmod(total, 60)
    if minutes > 0:
        return f"{minutes}m{secs:02d}s"
    return f"{secs}s"


def _elapsed_str(seconds: float) -> str:
    """Format elapsed seconds as ``[H:MM:SS]``."""
    total = int(seconds)
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"[{hours:d}:{minutes:02d}:{secs:02d}]"


def _oneline(text: str) -> str:
    """Collapse newlines and whitespace runs into single spaces."""
    return " ".join(text.split())


class RichOutputFormatter:
    """Rich TTY output formatter implementing :class:`OutputFormatterProtocol`.

    All lifecycle events are rendered with emoji prefixes and elapsed-time
    stamps as described in §Runner Output of the PRD.

    Parameters
    ----------
    console:
        A :class:`rich.console.Console` instance.  Defaults to a new
        console writing to stdout.
    quiet_agent:
        When ``True``, suppress ``on_text_event``, ``on_thinking_event``,
        and ``on_tool_use`` output while still showing lifecycle events.
    """

    def __init__(
        self,
        *,
        console: Console | None = None,
        quiet_agent: bool = False,
    ) -> None:
        self._console = console or Console()
        self._quiet_agent = quiet_agent
        self._start_time = time.monotonic()
        # Track molecule titles for the summary.
        self._molecule_titles: dict[str, str] = {}

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _elapsed(self) -> str:
        """Return ``[M:SS]`` elapsed-time prefix."""
        return _elapsed_str(time.monotonic() - self._start_time)

    def _print(self, line: str) -> None:
        """Print a line, truncated to terminal width - 20 with ellipsis."""
        text = Text.from_markup(line)
        limit = max(40, self._console.width - 20)
        if text.cell_len > limit:
            text.truncate(limit - 1)
            text.append("\u2026")
        self._console.print(text, no_wrap=True, overflow="ellipsis")

    def _prefix(self) -> str:
        """Return dim elapsed-time prefix with trailing space."""
        return f"[green]{self._elapsed()}[/green] "

    # ------------------------------------------------------------------
    # OutputFormatterProtocol methods
    # ------------------------------------------------------------------

    def on_banner(self, log_dir: Path) -> None:
        p = self._print
        p("\U0001f682 Choo! Choo!\n")
        p(f"  \U0001f4c2 Logs: {log_dir}")
        p("  Loading compound...\n")

    def on_compound_molecule_loaded(self, index: int, mol_id: str, title: str) -> None:
        title = _oneline(title)
        self._molecule_titles[mol_id] = title
        suffix = f"  {title}" if title else ""
        self._print(f"  \u25cb {mol_id}{suffix}")

    def on_compound_start(
        self,
        molecules: list[str],
        total_steps: int,
        log_dir: Path,
    ) -> None:
        p = self._print
        step_word = "step" if total_steps == 1 else "steps"
        mol_word = "molecule" if len(molecules) == 1 else "molecules"
        p(f"\n  Compound: {len(molecules)} {mol_word}, {total_steps} {step_word} total")
        p("\n" + "\u2501" * 54 + "\n")

    def on_molecule_start(
        self,
        index: int,
        total: int,
        mol_id: str,
        title: str,
        step_count: int,
        description: str = "",
    ) -> None:
        title = _oneline(title)
        self._molecule_titles[mol_id] = title
        pfx = self._prefix()
        step_word = "step" if step_count == 1 else "steps"
        self._print(
            f"{pfx}[bold]\u25b6 Molecule {index + 1}/{total}: "
            f"{mol_id} \u2014 {_escape(title)} ({step_count} {step_word})[/bold]"
        )
        if description:
            desc = _oneline(description)
            self._print(f"{pfx}  [dim]{_escape(desc)}[/dim]")

    def on_worktree_created(self, path: Path, branch: str) -> None:
        pfx = self._prefix()
        self._print(f"{pfx}  \U0001f33f Worktree created: {path} (branch: {branch})")

    def on_agent_started(self, pid: int, log_path: Path) -> None:
        pfx = self._prefix()
        self._print(f"{pfx}  \U0001f916 Agent started (pid: {pid})")
        self._print(f"         \U0001f4c2 {log_path}")

    def on_text_event(self, text: str) -> None:
        if self._quiet_agent:
            return
        pfx = self._prefix()
        text = _oneline(text)
        self._print(f"{pfx}      \U0001f5e3\ufe0f {_escape(text)}")

    def on_thinking_event(self, text: str) -> None:
        if self._quiet_agent:
            return
        pfx = self._prefix()
        text = _oneline(text)
        self._print(f"{pfx}      [dim italic]\U0001f9e0 {_escape(text)}[/dim italic]")

    def on_tool_use(self, tool_name: str, tool_input: str) -> None:
        if self._quiet_agent:
            return
        pfx = self._prefix()
        detail = f"{tool_name}"
        if tool_input:
            tool_input = _oneline(tool_input)
            detail = f"{tool_name} {tool_input}"
        self._print(f"{pfx}      [bold cyan]\U0001f527 {_escape(detail)}[/bold cyan]")

    def on_tool_result(self, output: str, is_error: bool) -> None:
        if is_error:
            pfx = self._prefix()
            output = _oneline(output)
            self._print(f"{pfx}      [bold red]\u274c[/bold red] {_escape(output)}")

    def on_agent_exited(
        self,
        duration: float,
        exit_code: int | None,
        steps_closed: int,
        steps_total: int,
        token_usage: TokenUsage,
        error: str = "",
    ) -> None:
        pfx = self._prefix()
        dur = _format_duration(duration)
        exit_str = str(exit_code) if exit_code is not None else "?"
        self._print(
            f"{pfx}  \U0001f3c1 Agent exited ({dur}, exit: {exit_str}) "
            f"\u2014 {steps_closed}/{steps_total} steps closed "
            f"[dim]({_token_line(token_usage)})[/dim]"
        )
        if error:
            self._print(
                f"{pfx}  [bold red]\u274c Agent error: {_escape(error)}[/bold red]"
            )

    def on_exit_diagnosis(self, diagnosis: ExitDiagnosis, detail: str) -> None:
        pfx = self._prefix()
        _MAP = {
            ExitDiagnosis.COMPLETION: ("[green]\u2705 Completed[/green]", ""),
            ExitDiagnosis.HANDOFF: ("\u267b\ufe0f  Handoff", ""),
            ExitDiagnosis.BLOCKED: ("[yellow]\u26a0\ufe0f  Blocked[/yellow]", ""),
            ExitDiagnosis.TIMEOUT: ("[bold red]\u23f0 Timed out[/bold red]", ""),
            ExitDiagnosis.CRASH: ("[bold red]\U0001f4a5 Agent crashed[/bold red]", ""),
            ExitDiagnosis.UNEXPECTED_EXIT: (
                "[bold yellow]\u2753 Unexpected exit[/bold yellow]",
                "",
            ),
        }
        label, _ = _MAP.get(diagnosis, (diagnosis.value, ""))
        suffix = f" \u2014 {_escape(detail)}" if detail else ""
        self._print(f"{pfx}  {label}{suffix}")

    def on_agent_retry(
        self,
        retry_num: int,
        max_retries: int,
        pid: int,
        log_path: Path,
    ) -> None:
        pfx = self._prefix()
        self._print(
            f"{pfx}  \U0001f916 Agent retry {retry_num}/{max_retries} (pid: {pid})"
        )
        self._print(f"         \U0001f4c2 {log_path}")

    def on_handoff(
        self,
        duration: float,
        steps_closed: int,
        steps_remaining: int,
        token_usage: TokenUsage,
    ) -> None:
        pfx = self._prefix()
        dur = _format_duration(duration)
        self._print(
            f"{pfx}  \u267b\ufe0f  Handoff ({dur}) \u2014 "
            f"{steps_closed}/{steps_closed + steps_remaining} steps closed, "
            f"{steps_remaining} remaining"
        )
        self._print(f"         [dim]{_token_line(token_usage)}[/dim]")

    def on_inspector_result(self, result: InspectorResult) -> None:
        pfx = self._prefix()
        if isinstance(result, Passed):
            self._print(f"{pfx}  \U0001f9ea Inspector: [green]\u2705 passed[/green]")
        elif isinstance(result, VerificationFailed):
            self._print(
                f"{pfx}  \U0001f9ea Inspector: [bold red]\u274c FAILED[/bold red]"
            )
            for err in result.errors:
                err = _oneline(err)
                self._print(f"           [red]{_escape(err)}[/red]")
        elif isinstance(result, Rejected):
            self._print(
                f"{pfx}  \u26a0\ufe0f  [bold yellow]Rejected: "
                f"failed after {result.retry_count} retries[/bold yellow]"
            )
        elif isinstance(result, VoteRecorded):
            self._print(
                f"{pfx}  \U0001f9ea Inspector: block vote "
                f"{result.vote_count}/{result.threshold} \u2014 retrying"
            )
        elif isinstance(result, VoteThresholdReached):
            self._print(
                f"{pfx}  \U0001f9ea Inspector: [bold yellow]block vote threshold "
                f"reached ({result.vote_count}) \u2014 molecule stuck[/bold yellow]"
            )

    def on_block_vote(self, vote_count: int, threshold: int) -> None:
        pfx = self._prefix()
        self._print(
            f"{pfx}  \u26a0\ufe0f  Block vote {vote_count}/{threshold} "
            f"\u2014 retrying with fresh agent"
        )

    def on_refinery_result(self, result: RefineryResult) -> None:
        pfx = self._prefix()
        if isinstance(result, Merged):
            self._print(f"{pfx}  \U0001f3ed [green]\u2705 Merged[/green]")
        elif isinstance(result, RebaseConflict):
            self._print(
                f"{pfx}  \U0001f3ed [bold red]\u274c Rebase conflict \u2014 "
                f"feature branch advanced and changes overlap[/bold red]"
            )
            self._print(f"{pfx}     [red]{_escape(result.error)}[/red]")
        elif isinstance(result, MergeConflict):
            self._print(
                f"{pfx}  \U0001f3ed [bold red]\u274c Fast-forward merge"
                f" failed[/bold red] ({_escape(result.error)})"
            )

    def on_molecule_closed(self, mol_id: str, reason: str) -> None:
        pfx = self._prefix()
        self._print(f"{pfx}  \U0001f4dd Closed {mol_id} (reason: {reason})")

    def on_worktree_removed(self, path: Path) -> None:
        pfx = self._prefix()
        self._print(f"{pfx}  \U0001f5d1\ufe0f  Worktree removed: {path}")

    def on_worktree_preserved(self, path: Path) -> None:
        pfx = self._prefix()
        msg = f"Left worktree in place: {path}"
        self._print(f"{pfx}  \u26a0\ufe0f  [bold yellow]{msg}[/bold yellow]")

    def on_worktree_cleanup_failed(self, path: Path, branch: str, error: str) -> None:
        pfx = self._prefix()
        msg = f"Failed to remove worktree: {path}"
        self._print(f"{pfx}  \u26a0\ufe0f  [bold yellow]{msg}[/bold yellow]")
        hint = f"inspect with: git checkout {branch}"
        self._print(f"{pfx}     [yellow]Branch: {branch} ({hint})[/yellow]")
        self._print(f"{pfx}     [dim]{_escape(error)}[/dim]")

    def on_molecule_end(
        self,
        mol_id: str,
        status: str,
        duration: float,
        reason: str = "",
    ) -> None:
        pfx = self._prefix()
        dur = _format_duration(duration)
        if status == "done":
            self._print(f"{pfx}  [green]\u2705 Molecule {mol_id}  {dur}[/green]")
        else:
            suffix = f" ({_escape(reason)})" if reason else ""
            self._print(
                f"{pfx}  [bold red]\u274c Molecule {mol_id}  {dur}{suffix}[/bold red]"
            )
        # Separator after each molecule.
        self._print("\n" + "\u2500" * 38 + "\n")

    def on_cleanup(self, tombstoned_count: int) -> None:
        if tombstoned_count == 0:
            return
        pfx = self._prefix()
        mol_word = "molecule" if tombstoned_count == 1 else "molecules"
        self._print(
            f"{pfx}\U0001faa6 Cleanup: tombstoned {tombstoned_count} {mol_word}"
        )

    def on_compound_summary(
        self,
        statuses: dict[str, str],
        total_duration: float,
        total_tokens: TokenUsage,
        total_cost: float,
    ) -> None:
        p = self._print
        p("\n" + "\u2501" * 32 + " \U0001f4ca Summary " + "\u2501" * 10 + "\n")

        done = 0
        failed = 0
        remaining = 0
        for mol_id, status in statuses.items():
            title = self._molecule_titles.get(mol_id, "")
            suffix = f"  {_escape(title)}" if title else ""
            if status == "done":
                p(f"  [green]\u2713[/green] {mol_id}{suffix}")
                done += 1
            elif status in ("failed", "merge_conflict"):
                reason = f" ({status.replace('_', ' ')})"
                p(f"  [red]\u2717[/red] {mol_id}{suffix}{reason}")
                failed += 1
            else:
                reason = f" ({status})" if status else ""
                p(f"  \u25cb {mol_id}{suffix}{reason}")
                remaining += 1

        p(f"\n  {done} done, {failed} failed, {remaining} remaining")
        p(
            f"  Tokens: in={_format_tokens_k(total_tokens.input_tokens)} "
            f"out={_format_tokens_k(total_tokens.output_tokens)} "
            f"cache={_format_tokens_k(total_tokens.cache_read_tokens)}"
        )
        dur = _format_duration(total_duration)
        p(f"  Total: {dur} \u2014 ${total_cost:.2f}")

        if failed == 0 and remaining == 0:
            p("  All molecules complete")
        elif failed > 0:
            p("  Stopped (molecule failed)")
