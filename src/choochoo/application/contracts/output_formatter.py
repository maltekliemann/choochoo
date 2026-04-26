"""OutputFormatterProtocol — contract for CLI output rendering.

Defines the interface the application layer uses to display runner
progress and agent events to the user.  Implementations (Rich TTY,
plain text) implement this protocol via structural subtyping.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from choochoo.domain.agent_session import TokenUsage
from choochoo.domain.exit_diagnosis import ExitDiagnosis
from choochoo.domain.inspector_result import InspectorResult
from choochoo.domain.refinery_result import RefineryResult


@runtime_checkable
class OutputFormatterProtocol(Protocol):
    """Contract for rendering runner output to the CLI.

    Each method corresponds to a lifecycle event in the runner.
    See §Runner Output in the PRD for the exact display format.
    """

    def on_banner(self, log_dir: Path) -> None:
        """Display the startup banner immediately, before compound loading.

        Shows the train logo and log directory so the user sees output
        while the (potentially slow) compound resolution runs.
        """
        ...

    def on_compound_molecule_loaded(self, index: int, mol_id: str, title: str) -> None:
        """Display a single molecule as it is discovered during compound resolution.

        Called once per molecule in dependency order so the user sees
        progressive output during loading.
        """
        ...

    def on_compound_start(
        self,
        molecules: list[str],
        total_steps: int,
        log_dir: Path,
    ) -> None:
        """Display the compound summary after all molecules are loaded.

        Shows the molecule/step counts and a separator before work begins.
        """
        ...

    def on_molecule_start(
        self,
        index: int,
        total: int,
        mol_id: str,
        title: str,
        step_count: int,
        description: str = "",
    ) -> None:
        """Display the molecule header (▶ Molecule N/M: ...)."""
        ...

    def on_worktree_created(self, path: Path, branch: str) -> None:
        """Display worktree creation (🌿 Worktree created: ...)."""
        ...

    def on_agent_started(self, pid: int, log_path: Path) -> None:
        """Display agent launch (🤖 Agent started ...)."""
        ...

    def on_text_event(self, text: str) -> None:
        """Display agent conversational output (🗣️ ...).

        Suppressed by ``--quiet-agent``.
        """
        ...

    def on_thinking_event(self, text: str) -> None:
        """Display agent extended thinking/reasoning.

        Suppressed by ``--quiet-agent``.
        """
        ...

    def on_tool_use(self, tool_name: str, tool_input: str) -> None:
        """Display tool invocation (🔧 ...).

        Suppressed by ``--quiet-agent``.
        """
        ...

    def on_tool_result(self, output: str, is_error: bool) -> None:
        """Display tool result (only errors are shown)."""
        ...

    def on_agent_exited(
        self,
        duration: float,
        exit_code: int | None,
        steps_closed: int,
        steps_total: int,
        token_usage: TokenUsage,
        error: str = "",
    ) -> None:
        """Display agent exit summary (🏁 Agent exited ...)."""
        ...

    def on_exit_diagnosis(self, diagnosis: ExitDiagnosis, detail: str) -> None:
        """Display the exit diagnosis classification.

        Called immediately after the agent exits and the exit is diagnosed,
        BEFORE any Inspector/Refinery/retry routing.  Provides the user
        with immediate feedback on what happened (especially important for
        TIMEOUT, CRASH, and UNEXPECTED_EXIT which have no other output).

        Parameters
        ----------
        diagnosis:
            The classified exit outcome.
        detail:
            Human-readable detail string (e.g. "exit code 1", "timed out
            after 300s", "3 steps remaining").
        """
        ...

    def on_agent_retry(
        self,
        retry_num: int,
        max_retries: int,
        pid: int,
        log_path: Path,
    ) -> None:
        """Display agent retry launch (🤖 Agent retry N/M ...)."""
        ...

    def on_handoff(
        self,
        duration: float,
        steps_closed: int,
        steps_remaining: int,
        token_usage: TokenUsage,
    ) -> None:
        """Display handoff event (♻️ Handoff ...)."""
        ...

    def on_inspector_result(self, result: InspectorResult) -> None:
        """Display inspector outcome (🧪 Inspector: ...)."""
        ...

    def on_block_vote(self, vote_count: int, threshold: int) -> None:
        """Display block/deferred vote (⚠️ Block vote N/M ...)."""
        ...

    def on_refinery_result(self, result: RefineryResult) -> None:
        """Display merge outcome (🏭 Refinery: ...)."""
        ...

    def on_molecule_closed(self, mol_id: str, reason: str) -> None:
        """Display molecule closure (📝 Closed ...)."""
        ...

    def on_worktree_removed(self, path: Path) -> None:
        """Display worktree removal (🗑️ Worktree removed ...)."""
        ...

    def on_worktree_preserved(self, path: Path) -> None:
        """Display worktree preserved on failure (⚠️ Left worktree in place ...)."""
        ...

    def on_worktree_cleanup_failed(self, path: Path, branch: str, error: str) -> None:
        """Display worktree cleanup failure after a successful merge.

        The merge and bead closure already succeeded, but removing the
        worktree failed (e.g. untracked files).  The run continues; the
        user can inspect the branch manually.
        """
        ...

    def on_molecule_end(
        self,
        mol_id: str,
        status: str,
        duration: float,
        reason: str = "",
    ) -> None:
        """Display molecule completion (✅/❌ Molecule N/M ...).

        Parameters
        ----------
        mol_id:
            The molecule root bead ID.
        status:
            ``"done"`` or ``"failed"``.
        duration:
            Wall-clock duration in seconds.
        reason:
            Human-readable failure reason (empty for success).  Examples:
            ``"timed out"``, ``"agent crashed"``, ``"merge conflict"``,
            ``"rejected after 3 retries"``, ``"vote threshold reached"``.
        """
        ...

    def on_cleanup(self, tombstoned_count: int) -> None:
        """Display cleanup summary (🪦 Cleanup: tombstoned N molecules)."""
        ...

    def on_compound_summary(
        self,
        statuses: dict[str, str],
        total_duration: float,
        total_tokens: TokenUsage,
        total_cost: float,
    ) -> None:
        """Display the final compound summary (📊 Summary)."""
        ...
