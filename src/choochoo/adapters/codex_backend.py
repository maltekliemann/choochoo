"""CodexBackend — adapter for the Codex CLI agent.

Implements :class:`BackendProtocol` by constructing a ``codex`` CLI
command line, launching it as an async subprocess, streaming JSONL
events through the Codex-specific stream parser with event deduplication,
and teeing raw output to a log file.

CLI construction::

    codex exec --json [extra args...] <prompt>

The subprocess is spawned with ``stdout=PIPE, stderr=PIPE``.  Stdout
lines are parsed via :class:`CodexStreamParser` and yielded as
:class:`Event` objects.  Each raw line is also appended to a log file
for post-mortem debugging.

**No handoff support:** if SIGUSR1 is received during a Codex backend
session, it is ignored (the handoff flag is NOT set).  The agent exit
is treated normally.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
from collections.abc import AsyncIterator
from pathlib import Path

from choochoo.adapters.codex_stream_parser import CodexStreamParser
from choochoo.domain.events import Event
from choochoo.exceptions import BackendError

logger = logging.getLogger(__name__)


class CodexBackend:
    """Backend adapter for the Codex CLI.

    Parameters
    ----------
    codex_path:
        Path (or name) of the ``codex`` executable.
    log_dir:
        Directory for raw JSONL log files.  Defaults to the current
        working directory (worktree_path).
    """

    def __init__(
        self,
        *,
        codex_path: str = "codex",
        log_dir: Path | None = None,
    ) -> None:
        self._codex_path = codex_path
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
        """Build the full argv list for the Codex CLI invocation.

        Returns a list starting with the executable path, followed by
        ``exec --json``, optional extra args, and the prompt at the end.
        """
        argv: list[str] = [
            self._codex_path,
            "exec",
            "--json",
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
        """Launch the Codex CLI and yield parsed events.

        Spawns the subprocess in *worktree_path*, streams JSONL lines
        from stdout, parses each through :class:`CodexStreamParser`, and
        tees the raw line to a log file.
        """
        self._last_return_code = None
        self._last_stderr = ""
        argv = self.build_cli_args(prompt, extra_args)
        logger.debug("Launching Codex: %s (cwd=%s)", " ".join(argv), worktree_path)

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
            log_file_path = log_dir / "codex_raw.jsonl"

        try:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                cwd=worktree_path,
                env=merged_env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                limit=16 * 1024 * 1024,  # 16 MB — agents can emit large JSONL lines
            )
        except (FileNotFoundError, OSError) as exc:
            raise BackendError(f"Failed to launch codex: {exc}") from exc
        self._process = proc
        assert proc.stdout is not None

        parser = CodexStreamParser()

        try:
            try:
                log_file = open(log_file_path, "a")
            except OSError as exc:
                raise BackendError(
                    f"Failed to open log file {log_file_path}: {exc}"
                ) from exc

            with log_file:
                async for raw_line in proc.stdout:
                    line = raw_line.decode(errors="replace").rstrip("\n")
                    # Tee raw line to log file
                    log_file.write(line + "\n")
                    log_file.flush()
                    # Parse and yield events
                    for event in parser.parse_line(line):
                        yield event

            # Wait for process to finish
            await proc.wait()
            self._last_return_code = proc.returncode
            logger.debug("Codex process exited: returncode=%s", proc.returncode)

            # Capture stderr for diagnostics
            if proc.stderr is not None:
                raw_stderr = await proc.stderr.read()
                if raw_stderr:
                    self._last_stderr = raw_stderr.decode(errors="replace")[:2000]
                    logger.debug("Codex stderr: %s", self._last_stderr[:500])
        finally:
            self._process = None

    def kill(self) -> None:
        """Kill the running agent subprocess.

        Sends SIGTERM for a graceful shutdown.  If the process has
        already exited, this is a no-op.
        """
        if self._process is not None and self._process.returncode is None:
            logger.debug("Killing Codex process (pid=%s)", self._process.pid)
            try:
                self._process.send_signal(signal.SIGTERM)
            except ProcessLookupError:
                logger.debug("Process already exited")
