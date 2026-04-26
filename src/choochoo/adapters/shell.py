"""Shell adapter — async subprocess execution with capture and streaming.

Implements :class:`ShellProtocol` using :func:`asyncio.create_subprocess_exec`.
Provides three execution modes:

* **run_command** — fire-and-forget; returns only the exit code.
* **run_command_capture** — runs to completion and returns
  ``(exit_code, stdout, stderr)``.
* **stream_lines** — yields stdout lines one-by-one as an async iterator
  (designed for NDJSON parsing).

Environment variables passed via *env* are **merged** into the current
process environment — they do not replace it.

Timeout handling sends SIGTERM first, then SIGKILL after a grace period
(default 5 seconds).

Raises :class:`ShellError` on non-zero exit (capture and streaming modes).
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
from collections.abc import AsyncIterator
from pathlib import Path

from choochoo.exceptions import ShellError

logger = logging.getLogger(__name__)

_DEFAULT_KILL_GRACE: float = 5.0


class ShellAdapter:
    """Async subprocess runner implementing :class:`ShellProtocol`.

    The :attr:`process` property exposes the currently running subprocess
    (if any), allowing callers to send signals or kill it externally.
    """

    def __init__(self, *, kill_grace: float = _DEFAULT_KILL_GRACE) -> None:
        self._process: asyncio.subprocess.Process | None = None
        self._kill_grace = kill_grace

    # ------------------------------------------------------------------
    # Public process handle
    # ------------------------------------------------------------------

    @property
    def process(self) -> asyncio.subprocess.Process | None:
        """The currently running subprocess, or ``None``."""
        return self._process

    async def kill(self) -> None:
        """Terminate the running process (SIGTERM → SIGKILL)."""
        if self._process is not None and self._process.returncode is None:
            await self._terminate(self._process)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _build_argv(cmd: str, args: list[str] | None) -> list[str]:
        """Build the argv list from *cmd* and optional *args*."""
        return [cmd] + (args or [])

    @staticmethod
    def _build_env(env: dict[str, str] | None) -> dict[str, str] | None:
        """Merge extra *env* into the current environment.

        Returns ``None`` (inherit parent env) when no extras are given.
        """
        if env is None:
            return None
        merged = os.environ.copy()
        merged.update(env)
        return merged

    async def _terminate(self, proc: asyncio.subprocess.Process) -> None:
        """Send SIGTERM, wait up to *kill_grace* seconds, then SIGKILL."""
        try:
            proc.send_signal(signal.SIGTERM)
        except ProcessLookupError:
            return
        try:
            await asyncio.wait_for(proc.wait(), timeout=self._kill_grace)
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.wait()

    # ------------------------------------------------------------------
    # ShellProtocol implementation
    # ------------------------------------------------------------------

    async def run_command(
        self,
        cmd: str,
        args: list[str] | None = None,
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> int:
        """Execute *cmd* and return its exit code."""
        argv = self._build_argv(cmd, args)
        logger.debug("shell.run_command: %s (cwd=%s)", " ".join(argv), cwd)
        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=cwd,
            env=self._build_env(env),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        self._process = proc
        try:
            await asyncio.wait_for(proc.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            await self._terminate(proc)
            raise
        finally:
            self._process = None
        assert proc.returncode is not None
        return proc.returncode

    async def run_command_capture(
        self,
        cmd: str,
        args: list[str] | None = None,
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> tuple[int, str, str]:
        """Execute *cmd* and return ``(exit_code, stdout, stderr)``."""
        argv = self._build_argv(cmd, args)
        logger.debug("shell.run_command_capture: %s (cwd=%s)", " ".join(argv), cwd)
        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=cwd,
            env=self._build_env(env),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        self._process = proc
        try:
            raw_stdout, raw_stderr = await asyncio.wait_for(
                proc.communicate(), timeout=timeout
            )
        except asyncio.TimeoutError:
            await self._terminate(proc)
            raise
        finally:
            self._process = None
        assert proc.returncode is not None
        return (
            proc.returncode,
            raw_stdout.decode(errors="replace"),
            raw_stderr.decode(errors="replace"),
        )

    # ------------------------------------------------------------------
    # Streaming (line-by-line async iterator for NDJSON)
    # ------------------------------------------------------------------

    async def stream_lines(
        self,
        cmd: str,
        args: list[str] | None = None,
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
    ) -> AsyncIterator[str]:
        """Yield stdout lines one-by-one as an async iterator.

        Designed for consuming NDJSON streams.  Each yielded string is a
        single line with the trailing newline stripped.

        After the process exits, if the exit code is non-zero a
        :class:`ShellError` is raised with captured stderr.
        """
        argv = self._build_argv(cmd, args)
        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=cwd,
            env=self._build_env(env),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        self._process = proc
        assert proc.stdout is not None
        assert proc.stderr is not None

        try:
            async for raw_line in proc.stdout:
                yield raw_line.decode(errors="replace").rstrip("\n")

            # Wait for process to finish and capture stderr
            stderr_bytes = await proc.stderr.read()
            await proc.wait()

            assert proc.returncode is not None
            if proc.returncode != 0:
                raise ShellError(
                    command=" ".join(argv),
                    exit_code=proc.returncode,
                    stdout="",
                    stderr=stderr_bytes.decode(errors="replace"),
                )
        finally:
            self._process = None
