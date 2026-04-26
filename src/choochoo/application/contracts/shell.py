"""ShellProtocol — contract for the Shell adapter.

Defines the interface the application layer uses to execute subprocess
commands.  Adapters implement this protocol via structural subtyping
(no explicit inheritance required).
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable


@runtime_checkable
class ShellProtocol(Protocol):
    """Contract for subprocess execution."""

    async def run_command(
        self,
        cmd: str,
        args: list[str] | None = None,
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> int:
        """Execute a command and return its exit code.

        Used for commands where only the exit status matters (e.g.
        launching an agent process).

        Parameters
        ----------
        cmd:
            The executable to run.
        args:
            Positional arguments passed to *cmd*.
        cwd:
            Working directory for the subprocess.
        env:
            Extra environment variables merged into the subprocess
            environment.
        timeout:
            Maximum wall-clock seconds before the process is killed.
            ``None`` means no timeout.
        """
        ...

    async def run_command_capture(
        self,
        cmd: str,
        args: list[str] | None = None,
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> tuple[int, str, str]:
        """Execute a command and capture its output.

        Returns ``(exit_code, stdout, stderr)``.

        Parameters
        ----------
        cmd:
            The executable to run.
        args:
            Positional arguments passed to *cmd*.
        cwd:
            Working directory for the subprocess.
        env:
            Extra environment variables merged into the subprocess
            environment.
        timeout:
            Maximum wall-clock seconds before the process is killed.
            ``None`` means no timeout.
        """
        ...
