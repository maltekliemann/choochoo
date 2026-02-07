"""Async subprocess helper for the Choo Choo Ralph runner."""

from __future__ import annotations

import asyncio
import logging

logger = logging.getLogger(__name__)

_DEFAULT_TERMINATE_TIMEOUT = 5.0


async def run_command(
    cmd: list[str],
    cwd: str = ".",
    timeout: float = 120.0,
) -> tuple[int, str, str]:
    """Run a subprocess and return its exit code, stdout, and stderr.

    Args:
        cmd: Command and arguments as a list of strings.
        cwd: Working directory for the subprocess.
        timeout: Maximum wall-clock seconds before the process is killed.

    Returns:
        A tuple of ``(returncode, stdout, stderr)``.  On timeout the
        return code is ``-1`` and stderr contains the timeout message.
    """
    logger.debug("Running command: %s (cwd=%s, timeout=%.1fs)", cmd, cwd, timeout)

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=cwd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError:
        msg = f"Command not found: {cmd[0]}"
        logger.warning(msg)
        return (-1, "", msg)
    except OSError as exc:
        msg = f"Failed to start command {cmd}: {exc}"
        logger.warning(msg)
        return (-1, "", msg)

    try:
        stdout_bytes, stderr_bytes = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        msg = f"Command timed out after {timeout}s: {cmd}"
        logger.warning(msg)
        return (-1, "", msg)

    returncode = proc.returncode if proc.returncode is not None else -1
    stdout = stdout_bytes.decode("utf-8", errors="replace")
    stderr = stderr_bytes.decode("utf-8", errors="replace")

    logger.debug("Command exited %d: %s", returncode, cmd)
    return (returncode, stdout, stderr)


async def finalize_subprocess(
    proc: asyncio.subprocess.Process,
    *,
    name: str,
    completed: bool,
    force_kill: bool = False,
    terminate_timeout: float = _DEFAULT_TERMINATE_TIMEOUT,
) -> None:
    """Ensure a subprocess is reaped and terminated when needed.

    Args:
        proc: Running subprocess.
        name: Human-readable process name for log messages.
        completed: ``True`` when stream consumption finished normally.
            In this mode, the subprocess is only waited/reaped.
        force_kill: If ``True``, skip graceful terminate and send kill.
        terminate_timeout: Seconds to wait after terminate before kill.
    """

    async def _finalize_inner() -> None:
        # Always reap exited processes.
        if completed:
            await proc.wait()
            return
        if proc.returncode is not None:
            await proc.wait()
            return

        if force_kill:
            logger.debug("Killing %s process pid=%s", name, proc.pid)
            try:
                proc.kill()
            except ProcessLookupError:
                logger.debug("%s pid=%s already exited before kill", name, proc.pid)
            await proc.wait()
            return

        logger.debug("Terminating %s process pid=%s", name, proc.pid)
        try:
            proc.terminate()
        except ProcessLookupError:
            logger.debug("%s pid=%s already exited before terminate", name, proc.pid)
            await proc.wait()
            return

        try:
            await asyncio.wait_for(proc.wait(), timeout=terminate_timeout)
        except asyncio.TimeoutError:
            logger.warning(
                "%s pid=%s did not exit after %.1fs; killing",
                name,
                proc.pid,
                terminate_timeout,
            )
            try:
                proc.kill()
            except ProcessLookupError:
                logger.debug("%s pid=%s already exited before kill", name, proc.pid)
            await proc.wait()

    # Preserve cancellation for the caller, but finish subprocess cleanup first.
    finalize_task = asyncio.create_task(_finalize_inner())
    try:
        await asyncio.shield(finalize_task)
    except asyncio.CancelledError:
        await asyncio.shield(finalize_task)
        raise
