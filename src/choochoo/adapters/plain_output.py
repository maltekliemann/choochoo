"""PlainOutputFormatter — plain-text output for pipes and CI.

Implements :class:`OutputFormatterProtocol` with the same information as
:class:`RichOutputFormatter` but without ANSI escape codes, Rich markup,
spinners, or colour.  Suitable for ``| tee``, CI logs, and non-TTY
environments.

``--quiet-agent`` suppresses agent activity (text, thinking, tool use)
but not lifecycle events.  Token display uses the same ``k`` suffix and
em-dash (``\u2014``) format.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import IO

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

_MAX_LINE_LEN = 120


def _format_tokens_k(n: int) -> str:
    """Format a token count with *k* suffix (e.g. 125000 -> ``125k``)."""
    if n >= 1000:
        return f"{n // 1000}k"
    return str(n)


def _token_line(usage: TokenUsage) -> str:
    """Build the ``tokens: in=Xk out=Yk cache=Zk \u2014 cost: $N.NN`` line."""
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


class PlainOutputFormatter:
    """Plain-text output formatter implementing :class:`OutputFormatterProtocol`.

    All lifecycle events are rendered with the same text labels and emoji
    prefixes as :class:`RichOutputFormatter`, but without Rich markup,
    colour codes, or ANSI escapes.

    Parameters
    ----------
    file:
        Writable text stream.  Defaults to ``sys.stdout``.
    quiet_agent:
        When ``True``, suppress ``on_text_event``, ``on_thinking_event``,
        and ``on_tool_use`` output while still showing lifecycle events.
    """

    def __init__(
        self,
        *,
        file: IO[str] | None = None,
        quiet_agent: bool = False,
    ) -> None:
        self._file = file or sys.stdout
        self._quiet_agent = quiet_agent
        self._start_time = time.monotonic()
        self._molecule_titles: dict[str, str] = {}

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _elapsed(self) -> str:
        """Return ``[M:SS]`` elapsed-time prefix."""
        return _elapsed_str(time.monotonic() - self._start_time)

    def _write(self, line: str) -> None:
        """Write a line, truncated to max width with ``...``."""
        if len(line) > _MAX_LINE_LEN:
            line = line[: _MAX_LINE_LEN - 3] + "..."
        print(line, file=self._file)

    # ------------------------------------------------------------------
    # OutputFormatterProtocol methods
    # ------------------------------------------------------------------

    def on_banner(self, log_dir: Path) -> None:
        self._write("Choo! Choo!")
        self._write("")
        self._write(f"  Logs: {log_dir}")
        self._write("  Loading compound...")
        self._write("")

    def on_compound_molecule_loaded(self, index: int, mol_id: str, title: str) -> None:
        title = _oneline(title)
        self._molecule_titles[mol_id] = title
        suffix = f"  {title}" if title else ""
        self._write(f"  o {mol_id}{suffix}")

    def on_compound_start(
        self,
        molecules: list[str],
        total_steps: int,
        log_dir: Path,
    ) -> None:
        step_word = "step" if total_steps == 1 else "steps"
        mol_word = "molecule" if len(molecules) == 1 else "molecules"
        self._write("")
        self._write(
            f"  Compound: {len(molecules)} {mol_word}, {total_steps} {step_word} total"
        )
        self._write("")
        self._write("=" * 54)
        self._write("")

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
        pfx = self._elapsed()
        step_word = "step" if step_count == 1 else "steps"
        self._write(
            f"{pfx} > Molecule {index + 1}/{total}: "
            f"{mol_id} \u2014 {title} ({step_count} {step_word})"
        )
        if description:
            desc = _oneline(description)
            self._write(f"{pfx}   {desc}")

    def on_worktree_created(self, path: Path, branch: str) -> None:
        pfx = self._elapsed()
        self._write(f"{pfx}   Worktree created: {path} (branch: {branch})")

    def on_agent_started(self, pid: int, log_path: Path) -> None:
        pfx = self._elapsed()
        self._write(f"{pfx}   Agent started (pid: {pid})")
        self._write(f"          {log_path}")

    def on_text_event(self, text: str) -> None:
        if self._quiet_agent:
            return
        pfx = self._elapsed()
        text = _oneline(text)
        self._write(f"{pfx}       [text] {text}")

    def on_thinking_event(self, text: str) -> None:
        if self._quiet_agent:
            return
        pfx = self._elapsed()
        text = _oneline(text)
        self._write(f"{pfx}       [thinking] {text}")

    def on_tool_use(self, tool_name: str, tool_input: str) -> None:
        if self._quiet_agent:
            return
        pfx = self._elapsed()
        detail = f"{tool_name}"
        if tool_input:
            tool_input = _oneline(tool_input)
            detail = f"{tool_name} {tool_input}"
        self._write(f"{pfx}       [tool] {detail}")

    def on_tool_result(self, output: str, is_error: bool) -> None:
        if is_error:
            pfx = self._elapsed()
            output = _oneline(output)
            self._write(f"{pfx}       [ERROR] {output}")

    def on_agent_exited(
        self,
        duration: float,
        exit_code: int | None,
        steps_closed: int,
        steps_total: int,
        token_usage: TokenUsage,
        error: str = "",
    ) -> None:
        pfx = self._elapsed()
        dur = _format_duration(duration)
        exit_str = str(exit_code) if exit_code is not None else "?"
        self._write(
            f"{pfx}   Agent exited ({dur}, exit: {exit_str}) "
            f"\u2014 {steps_closed}/{steps_total} steps closed "
            f"({_token_line(token_usage)})"
        )
        if error:
            self._write(f"{pfx}   ERROR: {error}")

    def on_exit_diagnosis(self, diagnosis: ExitDiagnosis, detail: str) -> None:
        pfx = self._elapsed()
        _MAP = {
            ExitDiagnosis.COMPLETION: "COMPLETED",
            ExitDiagnosis.HANDOFF: "HANDOFF",
            ExitDiagnosis.BLOCKED: "BLOCKED",
            ExitDiagnosis.TIMEOUT: "TIMED OUT",
            ExitDiagnosis.CRASH: "AGENT CRASHED",
            ExitDiagnosis.UNEXPECTED_EXIT: "UNEXPECTED EXIT",
        }
        label = _MAP.get(diagnosis, diagnosis.value)
        suffix = f" \u2014 {detail}" if detail else ""
        self._write(f"{pfx}   Diagnosis: {label}{suffix}")

    def on_agent_retry(
        self,
        retry_num: int,
        max_retries: int,
        pid: int,
        log_path: Path,
    ) -> None:
        pfx = self._elapsed()
        self._write(f"{pfx}   Agent retry {retry_num}/{max_retries} (pid: {pid})")
        self._write(f"          {log_path}")

    def on_handoff(
        self,
        duration: float,
        steps_closed: int,
        steps_remaining: int,
        token_usage: TokenUsage,
    ) -> None:
        pfx = self._elapsed()
        dur = _format_duration(duration)
        self._write(
            f"{pfx}   Handoff ({dur}) \u2014 "
            f"{steps_closed}/{steps_closed + steps_remaining} steps closed, "
            f"{steps_remaining} remaining"
        )
        self._write(f"          {_token_line(token_usage)}")

    def on_inspector_result(self, result: InspectorResult) -> None:
        pfx = self._elapsed()
        if isinstance(result, Passed):
            self._write(f"{pfx}   Inspector: PASSED")
        elif isinstance(result, VerificationFailed):
            self._write(f"{pfx}   Inspector: FAILED")
            for err in result.errors:
                err = _oneline(err)
                self._write(f"           {err}")
        elif isinstance(result, Rejected):
            self._write(f"{pfx}   Rejected: failed after {result.retry_count} retries")
        elif isinstance(result, VoteRecorded):
            self._write(
                f"{pfx}   Inspector: block vote "
                f"{result.vote_count}/{result.threshold} \u2014 retrying"
            )
        elif isinstance(result, VoteThresholdReached):
            self._write(
                f"{pfx}   Inspector: block vote threshold "
                f"reached ({result.vote_count}) \u2014 molecule stuck"
            )

    def on_block_vote(self, vote_count: int, threshold: int) -> None:
        pfx = self._elapsed()
        self._write(
            f"{pfx}   Block vote {vote_count}/{threshold} "
            f"\u2014 retrying with fresh agent"
        )

    def on_refinery_result(self, result: RefineryResult) -> None:
        pfx = self._elapsed()
        if isinstance(result, Merged):
            self._write(f"{pfx}   Refinery: Merged")
        elif isinstance(result, RebaseConflict):
            self._write(
                f"{pfx}   Refinery: Rebase conflict "
                f"-- feature branch advanced and changes overlap"
            )
            self._write(f"{pfx}   {result.error}")
        elif isinstance(result, MergeConflict):
            self._write(f"{pfx}   Refinery: Fast-forward merge failed ({result.error})")

    def on_molecule_closed(self, mol_id: str, reason: str) -> None:
        pfx = self._elapsed()
        self._write(f"{pfx}   Closed {mol_id} (reason: {reason})")

    def on_worktree_removed(self, path: Path) -> None:
        pfx = self._elapsed()
        self._write(f"{pfx}   Worktree removed: {path}")

    def on_worktree_preserved(self, path: Path) -> None:
        pfx = self._elapsed()
        self._write(f"{pfx}   WARNING: Left worktree in place: {path}")

    def on_worktree_cleanup_failed(self, path: Path, branch: str, error: str) -> None:
        pfx = self._elapsed()
        self._write(f"{pfx}   WARNING: Failed to remove worktree: {path}")
        self._write(f"{pfx}   Branch: {branch} (inspect with: git checkout {branch})")
        self._write(f"{pfx}   {error}")

    def on_molecule_end(
        self,
        mol_id: str,
        status: str,
        duration: float,
        reason: str = "",
    ) -> None:
        pfx = self._elapsed()
        dur = _format_duration(duration)
        if status == "done":
            self._write(f"{pfx}   OK Molecule {mol_id}  {dur}")
        else:
            suffix = f" ({reason})" if reason else ""
            self._write(f"{pfx}   FAIL Molecule {mol_id}  {dur}{suffix}")
        self._write("")
        self._write("-" * 38)
        self._write("")

    def on_cleanup(self, tombstoned_count: int) -> None:
        if tombstoned_count == 0:
            return
        pfx = self._elapsed()
        mol_word = "molecule" if tombstoned_count == 1 else "molecules"
        self._write(f"{pfx} Cleanup: tombstoned {tombstoned_count} {mol_word}")

    def on_compound_summary(
        self,
        statuses: dict[str, str],
        total_duration: float,
        total_tokens: TokenUsage,
        total_cost: float,
    ) -> None:
        self._write("")
        self._write("=" * 32 + " Summary " + "=" * 10)
        self._write("")

        done = 0
        failed = 0
        remaining = 0
        for mol_id, status in statuses.items():
            title = self._molecule_titles.get(mol_id, "")
            suffix = f"  {title}" if title else ""
            if status == "done":
                self._write(f"  [done] {mol_id}{suffix}")
                done += 1
            elif status in ("failed", "merge_conflict"):
                reason = f" ({status.replace('_', ' ')})"
                self._write(f"  [FAIL] {mol_id}{suffix}{reason}")
                failed += 1
            else:
                reason = f" ({status})" if status else ""
                self._write(f"  [    ] {mol_id}{suffix}{reason}")
                remaining += 1

        self._write("")
        self._write(f"  {done} done, {failed} failed, {remaining} remaining")
        self._write(
            f"  Tokens: in={_format_tokens_k(total_tokens.input_tokens)} "
            f"out={_format_tokens_k(total_tokens.output_tokens)} "
            f"cache={_format_tokens_k(total_tokens.cache_read_tokens)}"
        )
        dur = _format_duration(total_duration)
        self._write(f"  Total: {dur} \u2014 ${total_cost:.2f}")

        if failed == 0 and remaining == 0:
            self._write("  All molecules complete")
        elif failed > 0:
            self._write("  Stopped (molecule failed)")
