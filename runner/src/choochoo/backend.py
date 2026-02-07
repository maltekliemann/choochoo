"""Abstract Backend protocol for Choo Choo Ralph runner.

Defines the contract that all agent backends (Claude, Codex, Cursor, etc.)
must implement to be used by the runner loop.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Protocol

from choochoo.events import Event


class Backend(Protocol):
    """Agent backend that executes a prompt and streams events.

    Implementations wrap a specific CLI tool (e.g. ``claude``,
    ``codex``, ``cursor``) and translate its output into the unified
    :class:`~choochoo.events.Event` stream consumed by the runner.
    """

    def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
        """Launch the agent with *prompt* and yield events.

        Args:
            prompt: The fully-constructed prompt to send to the agent.
            cwd: Working directory for the subprocess.
            args: Additional CLI arguments forwarded to the backend.

        Returns:
            An async iterator of :class:`Event` instances produced by
            the running agent.
        """
        ...

    def is_available(self) -> bool:
        """Return whether this backend is usable on the current system.

        Implementations should check that the required CLI tool is
        installed and accessible on ``$PATH``.
        """
        ...
