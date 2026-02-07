"""Codex CLI subprocess backend for Choo Choo Ralph runner."""

from __future__ import annotations

import asyncio
import logging
import shutil
from collections.abc import AsyncIterator

from choochoo.codex_stream_parser import parse_codex_stream
from choochoo.events import Event

logger = logging.getLogger(__name__)


class CodexBackend:
    """Backend that launches ``codex exec --json`` and streams events."""

    def is_available(self) -> bool:
        """Return whether the ``codex`` CLI is on ``$PATH``."""
        return shutil.which("codex") is not None

    async def launch(self, prompt: str, cwd: str, args: list[str]) -> AsyncIterator[Event]:
        """Launch Codex with *prompt* and yield parsed events."""
        cmd = ["codex", "exec", "--json", *args, prompt]
        logger.debug("Launching: %s", " ".join(cmd))

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
            limit=32 * 1024 * 1024,  # 32 MiB — JSON lines can be large
        )
        logger.debug("codex pid=%d", proc.pid)

        assert proc.stdout is not None  # guaranteed by PIPE

        async def _line_iter() -> AsyncIterator[bytes]:
            assert proc.stdout is not None
            async for line in proc.stdout:
                yield line

        async for event in parse_codex_stream(_line_iter()):
            yield event

        await proc.wait()
        if proc.returncode == 0:
            logger.debug("codex exited cleanly (pid=%d)", proc.pid)
            return

        stderr_bytes = await proc.stderr.read() if proc.stderr else b""
        stderr_text = stderr_bytes.decode(errors="replace").strip()[:500]
        logger.error("codex exited with code %d: %s", proc.returncode, stderr_text)
        raise RuntimeError(f"codex exited with code {proc.returncode}: {stderr_text}")
