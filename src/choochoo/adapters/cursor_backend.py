"""CursorBackend — adapter for the Cursor agent CLI.

Implements :class:`BackendProtocol` by constructing a ``cursor`` CLI
command line, launching it as an async subprocess, streaming NDJSON
events through the shared Claude/Cursor parser (with Cursor-specific
tool name mapping), and teeing raw output to a log file.

CLI construction::

    agent -p --output-format stream-json --force [extra args...] <prompt>

The subprocess is spawned with ``stdout=PIPE, stderr=PIPE``.  Stdout
lines are parsed via :func:`parse_ndjson_line` (with ``cursor=True``)
and yielded as :class:`Event` objects.  Each raw line is also appended
to a log file for post-mortem debugging.

**Output timeout watchdog:** if no data arrives on stdout for
*output_timeout* seconds (default 120), the subprocess is killed with
``SIGTERM`` followed by ``SIGKILL`` after a short grace period.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
from collections.abc import AsyncIterator
from pathlib import Path

from choochoo.adapters.claude_stream_parser import parse_ndjson_line
from choochoo.domain.events import Event
from choochoo.exceptions import BackendError

logger = logging.getLogger(__name__)

_DEFAULT_OUTPUT_TIMEOUT: float = 120.0
_KILL_GRACE: float = 5.0


class CursorBackend:
    """Backend adapter for the Cursor agent CLI.

    Parameters
    ----------
    cursor_path:
        Path (or name) of the ``agent`` executable.
    output_timeout:
        Maximum seconds to wait for stdout data before killing the
        subprocess.  Defaults to 120.
    log_dir:
        Directory for raw NDJSON log files.  Defaults to the current
        working directory (worktree_path).
    """

    def __init__(
        self,
        *,
        cursor_path: str = "agent",
        output_timeout: float = _DEFAULT_OUTPUT_TIMEOUT,
        log_dir: Path | None = None,
    ) -> None:
        self._cursor_path = cursor_path
        self._output_timeout = output_timeout
        self._log_dir = log_dir
        self._process: asyncio.subprocess.Process | None = None
        self._last_return_code: int | None = None
        self._last_stderr: str = ""

    # ------------------------------------------------------------------
    # Public process handle
    # ------------------------------------------------------------------

    @property
    def process(self) -> asyncio.subprocess.Process | None:
        """The currently running subprocess, or ``None``."""
        return self._process

    @property
    def last_return_code(self) -> int | None:
        """Return code of the last process, or ``None`` if never launched."""
        return self._last_return_code

    @property
    def last_stderr(self) -> str:
        """Stderr output from the last process (empty if none)."""
        return self._last_stderr

    # ------------------------------------------------------------------
    # CLI construction
    # ------------------------------------------------------------------

    def build_cli_args(
        self,
        prompt: str,
        extra_args: list[str] | None = None,
    ) -> list[str]:
        """Build the full argv list for the Cursor CLI invocation.

        Returns a list starting with the executable path, followed by
        all flags, optional extra args, and the prompt at the end.
        """
        argv: list[str] = [
            self._cursor_path,
            "-p",
            "--output-format",
            "stream-json",
            "--force",
        ]
        if extra_args:
            argv.extend(extra_args)
        argv.append(prompt)
        return argv

    # ------------------------------------------------------------------
    # BackendProtocol implementation
    # ------------------------------------------------------------------

    async def launch(
        self,
        prompt: str,
        worktree_path: Path,
        env: dict[str, str] | None = None,
        extra_args: list[str] | None = None,
        log_path: Path | None = None,
    ) -> AsyncIterator[Event]:
        """Launch the Cursor CLI and yield parsed events.

        Spawns the subprocess in *worktree_path*, streams NDJSON lines
        from stdout, parses each through :func:`parse_ndjson_line` with
        ``cursor=True``, and tees the raw line to a log file.

        If no data arrives on stdout for *output_timeout* seconds, the
        subprocess is killed (SIGTERM → SIGKILL).
        """
        self._last_return_code = None
        self._last_stderr = ""
        argv = self.build_cli_args(prompt, extra_args)
        logger.debug("Launching Cursor: %s (cwd=%s)", " ".join(argv), worktree_path)

        # Merge environment
        merged_env: dict[str, str] | None = None
        if env is not None:
            merged_env = os.environ.copy()
            merged_env.update(env)

        # Determine log file path
        if log_path is not None:
            log_file_path = log_path
        else:
            log_dir = self._log_dir or worktree_path
            log_file_path = log_dir / "cursor_raw.ndjson"

        try:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                cwd=worktree_path,
                env=merged_env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                limit=16 * 1024 * 1024,  # 16 MB — agents can emit large NDJSON lines
            )
        except (FileNotFoundError, OSError) as exc:
            raise BackendError(f"Failed to launch cursor: {exc}") from exc
        self._process = proc
        assert proc.stdout is not None

        try:
            try:
                log_file = open(log_file_path, "a")
            except OSError as exc:
                raise BackendError(
                    f"Failed to open log file {log_file_path}: {exc}"
                ) from exc

            with log_file:
                seen_msg_ids: set[str] = set()
                async for raw_line in self._watchdog_iter(proc):
                    line = raw_line.decode(errors="replace").rstrip("\n")
                    # Tee raw line to log file
                    log_file.write(line + "\n")
                    log_file.flush()
                    # Parse and yield events (cursor=True)
                    for event in parse_ndjson_line(
                        line, cursor=True, seen_msg_ids=seen_msg_ids
                    ):
                        yield event

            # Wait for process to finish
            await proc.wait()
            self._last_return_code = proc.returncode
            logger.debug("Cursor process exited: returncode=%s", proc.returncode)

            # Capture stderr for diagnostics
            if proc.stderr is not None:
                raw_stderr = await proc.stderr.read()
                if raw_stderr:
                    self._last_stderr = raw_stderr.decode(errors="replace")[:2000]
                    logger.debug("Cursor stderr: %s", self._last_stderr[:500])
        finally:
            self._process = None

    def kill(self) -> None:
        """Kill the running agent subprocess.

        Sends SIGTERM for a graceful shutdown.  If the process has
        already exited, this is a no-op.
        """
        if self._process is not None and self._process.returncode is None:
            logger.debug("Killing Cursor process (pid=%s)", self._process.pid)
            try:
                self._process.send_signal(signal.SIGTERM)
            except ProcessLookupError:
                logger.debug("Process already exited")

    # ------------------------------------------------------------------
    # Watchdog
    # ------------------------------------------------------------------

    async def _watchdog_iter(
        self,
        proc: asyncio.subprocess.Process,
    ) -> AsyncIterator[bytes]:
        """Yield stdout lines with an output-silence timeout.

        If no data arrives for *output_timeout* seconds, sends SIGTERM
        to the process, waits a grace period, then sends SIGKILL.
        """
        assert proc.stdout is not None
        reader = proc.stdout

        while True:
            try:
                raw_line = await asyncio.wait_for(
                    reader.readline(),
                    timeout=self._output_timeout,
                )
            except asyncio.TimeoutError:
                logger.debug(
                    "Output timeout (%.0fs) — terminating Cursor process",
                    self._output_timeout,
                )
                await self._terminate(proc)
                return

            if not raw_line:
                # EOF — process closed stdout
                return

            yield raw_line

    @staticmethod
    async def _terminate(proc: asyncio.subprocess.Process) -> None:
        """SIGTERM → grace → SIGKILL."""
        try:
            proc.send_signal(signal.SIGTERM)
        except ProcessLookupError:
            return

        try:
            await asyncio.wait_for(proc.wait(), timeout=_KILL_GRACE)
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
