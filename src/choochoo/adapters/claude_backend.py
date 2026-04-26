"""ClaudeBackend — adapter for the Claude Code CLI agent.

Implements :class:`BackendProtocol` by constructing a ``claude`` CLI
command line, launching it as an async subprocess, streaming NDJSON
events through the Claude/Cursor parser, and teeing raw output to a
log file.

CLI construction::

    claude -p <prompt> --output-format stream-json --verbose \\
           --dangerously-skip-permissions [--model <model>] [extra args...]

The subprocess is spawned with ``stdout=PIPE, stderr=PIPE``.  Stdout
lines are parsed via :func:`parse_ndjson_line` and yielded as
:class:`Event` objects.  Each raw line is also appended to a log file
for post-mortem debugging.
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


class ClaudeBackend:
    """Backend adapter for the Claude Code CLI.

    Parameters
    ----------
    claude_path:
        Path (or name) of the ``claude`` executable.
    model:
        Optional model identifier (e.g. ``"opus"``).  When set, adds
        ``--model <model>`` to the CLI.
    log_dir:
        Directory for raw NDJSON log files.  Defaults to the current
        working directory.
    """

    def __init__(
        self,
        *,
        claude_path: str = "claude",
        model: str | None = None,
        log_dir: Path | None = None,
    ) -> None:
        self._claude_path = claude_path
        self._model = model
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
        """Build the full argv list for the Claude CLI invocation.

        Returns a list starting with the executable path, followed by
        all flags and the prompt.
        """
        argv: list[str] = [
            self._claude_path,
            "-p",
            prompt,
            "--output-format",
            "stream-json",
            "--verbose",
            "--dangerously-skip-permissions",
        ]
        if self._model:
            argv.extend(["--model", self._model])
        if extra_args:
            argv.extend(extra_args)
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
        """Launch the Claude CLI and yield parsed events.

        Spawns the subprocess in *worktree_path*, streams NDJSON lines
        from stdout, parses each through :func:`parse_ndjson_line`, and
        tees the raw line to a log file.
        """
        self._last_return_code = None
        self._last_stderr = ""
        argv = self.build_cli_args(prompt, extra_args)
        logger.debug("Launching Claude: %s (cwd=%s)", " ".join(argv), worktree_path)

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
            log_file_path = log_dir / "claude_raw.ndjson"
        logger.debug("NDJSON log: %s", log_file_path)

        try:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                cwd=worktree_path,
                env=merged_env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                limit=16 * 1024 * 1024,  # 16 MB — Claude emits large NDJSON lines
            )
        except (FileNotFoundError, OSError) as exc:
            raise BackendError(f"Failed to launch claude: {exc}") from exc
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
                async for raw_line in proc.stdout:
                    line = raw_line.decode(errors="replace").rstrip("\n")
                    # Tee raw line to log file
                    log_file.write(line + "\n")
                    log_file.flush()
                    # Parse and yield events
                    for event in parse_ndjson_line(line, seen_msg_ids=seen_msg_ids):
                        yield event

            # Wait for process to finish
            await proc.wait()
            self._last_return_code = proc.returncode
            logger.debug("Claude process exited: returncode=%s", proc.returncode)

            # Capture stderr for diagnostics
            if proc.stderr is not None:
                raw_stderr = await proc.stderr.read()
                if raw_stderr:
                    self._last_stderr = raw_stderr.decode(errors="replace")[:2000]
                    logger.debug("Claude stderr: %s", self._last_stderr[:500])
        finally:
            self._process = None

    def kill(self) -> None:
        """Kill the running agent subprocess.

        Sends SIGTERM for a graceful shutdown.  If the process has
        already exited, this is a no-op.
        """
        if self._process is not None and self._process.returncode is None:
            logger.debug("Killing Claude process (pid=%s)", self._process.pid)
            try:
                self._process.send_signal(signal.SIGTERM)
            except ProcessLookupError:
                logger.debug("Process already exited")
