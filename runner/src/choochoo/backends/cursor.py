"""Cursor CLI subprocess backend for Choo Choo Ralph runner.

Spawns the ``agent`` CLI with ``--output-format stream-json`` and pipes
NDJSON output through :func:`~choochoo.stream_parser.parse_stream`.

Includes a timeout watchdog that kills the subprocess when no output is
received for a configurable duration, working around Cursor's known
print-mode hang bug.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
from collections.abc import AsyncIterator

from choochoo.events import Event
from choochoo.stream_parser import parse_stream
from choochoo.subprocess_utils import finalize_subprocess

logger = logging.getLogger(__name__)

_DEFAULT_TIMEOUT: float = 120.0


class CursorBackend:
    """Backend that launches the ``agent`` CLI and streams events.

    Runs ``agent`` with ``--output-format stream-json`` and pipes the
    NDJSON output through :func:`~choochoo.stream_parser.parse_stream`.

    A timeout watchdog monitors stdout: if no line is received within
    *output_timeout* seconds the subprocess is killed and a
    :class:`RuntimeError` is raised.
    """

    def __init__(
        self,
        *,
        output_timeout: float = _DEFAULT_TIMEOUT,
        default_args: list[str] | None = None,
    ) -> None:
        self._output_timeout = output_timeout
        self._default_args = default_args if default_args is not None else ["--force"]

    def is_available(self) -> bool:
        """Return whether the ``agent`` CLI is on ``$PATH``."""
        return shutil.which("agent") is not None

    async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
        """Launch ``cursor`` with *prompt* and yield parsed events.

        Raises:
            RuntimeError: If the process produces no output for longer
                than *output_timeout* seconds, or exits with a non-zero
                return code.
        """
        cmd = [
            "agent",
            "-p",
            "--output-format",
            "stream-json",
            *self._default_args,
            *args,
            prompt,
        ]

        logger.debug("Launching: %s", " ".join(cmd))
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
            limit=32 * 1024 * 1024,  # 32 MiB — NDJSON lines can be large
        )
        logger.debug("agent pid=%d, output_timeout=%.0fs", proc.pid, self._output_timeout)

        assert proc.stdout is not None  # guaranteed by PIPE
        stream_timed_out = False

        async def _line_iter() -> AsyncIterator[bytes]:
            nonlocal stream_timed_out
            assert proc.stdout is not None
            while True:
                try:
                    line = await asyncio.wait_for(
                        proc.stdout.readline(),
                        timeout=self._output_timeout,
                    )
                except asyncio.TimeoutError:
                    logger.error(
                        "Cursor produced no output for %.0fs — killing process",
                        self._output_timeout,
                    )
                    stream_timed_out = True
                    raise RuntimeError(
                        f"Cursor process timed out after {self._output_timeout}s " "with no output"
                    )
                if not line:  # EOF
                    break
                yield line

        stream_completed = False
        try:
            async for event in parse_stream(_line_iter()):
                yield event
            stream_completed = True
        finally:
            await finalize_subprocess(
                proc,
                name="cursor",
                completed=stream_completed,
                force_kill=stream_timed_out,
            )

        if proc.returncode == 0:
            logger.debug("agent exited cleanly (pid=%d)", proc.pid)
        if proc.returncode and proc.returncode != 0:
            stderr_bytes = await proc.stderr.read() if proc.stderr else b""
            stderr_text = stderr_bytes.decode(errors="replace").strip()[:500]
            logger.error(
                "cursor exited with code %d: %s",
                proc.returncode,
                stderr_text,
            )
            raise RuntimeError(f"cursor exited with code {proc.returncode}: {stderr_text}")
