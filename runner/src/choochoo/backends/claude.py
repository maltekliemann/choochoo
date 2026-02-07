"""Claude CLI subprocess backend for Choo Choo Ralph runner."""

from __future__ import annotations

import asyncio
import logging
import shutil
from collections.abc import AsyncIterator

from choochoo.events import Event
from choochoo.stream_parser import parse_stream
from choochoo.subprocess_utils import finalize_subprocess

logger = logging.getLogger(__name__)


class ClaudeBackend:
    """Backend that launches the ``claude`` CLI and streams events.

    Runs ``claude`` with ``--output-format stream-json`` and pipes the
    NDJSON output through :func:`~choochoo.stream_parser.parse_stream`.
    """

    def __init__(self, model: str | None = None) -> None:
        self._model = model

    def is_available(self) -> bool:
        """Return whether the ``claude`` CLI is on ``$PATH``."""
        return shutil.which("claude") is not None

    async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
        """Launch ``claude`` with *prompt* and yield parsed events."""
        cmd = [
            "claude",
            "-p",
            prompt,
            "--output-format",
            "stream-json",
            "--verbose",
        ]
        if self._model:
            cmd.extend(["--model", self._model])
        cmd.extend(args)

        logger.debug("Launching: %s", " ".join(cmd))
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
            limit=32 * 1024 * 1024,  # 32 MiB — NDJSON lines can be large
        )
        logger.debug("claude pid=%d", proc.pid)

        assert proc.stdout is not None  # guaranteed by PIPE

        async def _line_iter() -> AsyncIterator[bytes]:
            assert proc.stdout is not None
            async for line in proc.stdout:
                yield line

        stream_completed = False
        try:
            async for event in parse_stream(_line_iter()):
                yield event
            stream_completed = True
        finally:
            await finalize_subprocess(proc, name="claude", completed=stream_completed)

        if proc.returncode == 0:
            logger.debug("claude exited cleanly (pid=%d)", proc.pid)
        if proc.returncode and proc.returncode != 0:
            stderr_bytes = await proc.stderr.read() if proc.stderr else b""
            logger.warning(
                "claude exited with code %d: %s",
                proc.returncode,
                stderr_bytes.decode(errors="replace").strip()[:500],
            )
