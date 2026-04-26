"""BackendProtocol — contract for agent backend adapters.

Defines the interface the application layer uses to launch and manage
agent subprocesses.  Each backend (Claude, Codex, Cursor) implements
this protocol via structural subtyping (no explicit inheritance required).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Protocol, runtime_checkable

from choochoo.domain.events import Event


@runtime_checkable
class BackendProtocol(Protocol):
    """Contract for agent backend adapters.

    A backend launches an agent subprocess, streams structured output
    events, and provides a handle for the runner to kill the process
    on timeout or handoff.
    """

    @property
    def last_return_code(self) -> int | None:
        """Return code of the last process, or ``None`` if never launched."""
        ...

    @property
    def last_stderr(self) -> str:
        """Stderr output from the last process (empty if none)."""
        ...

    def launch(
        self,
        prompt: str,
        worktree_path: Path,
        env: dict[str, str] | None = None,
        extra_args: list[str] | None = None,
        log_path: Path | None = None,
    ) -> AsyncIterator[Event]:
        """Launch the agent subprocess and yield events.

        Parameters
        ----------
        prompt:
            The prompt to send to the agent (typically a bead ID).
        worktree_path:
            Working directory for the agent subprocess.
        env:
            Extra environment variables merged into the subprocess
            environment.
        extra_args:
            Additional CLI arguments appended to the agent command.
        log_path:
            Path for the NDJSON log file.  When provided, the backend
            writes raw output here instead of generating its own path.
        """
        ...

    def kill(self) -> None:
        """Kill the running agent subprocess.

        Used on timeout or handoff to terminate the agent immediately.
        """
        ...
