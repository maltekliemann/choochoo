"""Live integration tests for the Codex backend.

These tests run the real ``codex`` CLI and therefore require:
- network access
- an authenticated Codex session (``codex login status``)
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import subprocess

import pytest

from choochoo.backends.codex import CodexBackend
from choochoo.events import ResultEvent, TextEvent, UsageEvent

_DEFAULT_MODEL = "gpt-5.3-codex"
_DEFAULT_TIMEOUT_S = 180.0
_DEFAULT_PREFLIGHT_TIMEOUT_S = 45.0
logger = logging.getLogger(__name__)


def _codex_available() -> bool:
    """Return whether the codex CLI is on PATH."""
    return shutil.which("codex") is not None


def _codex_logged_in() -> bool:
    """Return whether codex reports an authenticated session."""
    proc = subprocess.run(
        ["codex", "login", "status"],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    if proc.returncode != 0:
        return False
    combined = f"{proc.stdout}\n{proc.stderr}"
    return "Logged in" in combined


def _codex_exec_preflight() -> tuple[bool, str]:
    """Return whether codex can successfully run a minimal exec in this environment."""
    model = os.environ.get("CHOOCHOO_CODEX_TEST_MODEL", _DEFAULT_MODEL)
    timeout_s = float(
        os.environ.get("CHOOCHOO_CODEX_TEST_PREFLIGHT_TIMEOUT_S", _DEFAULT_PREFLIGHT_TIMEOUT_S)
    )
    proc = subprocess.run(
        [
            "codex",
            "exec",
            "--json",
            "--skip-git-repo-check",
            "--full-auto",
            "--model",
            model,
            "--config",
            'model_reasoning_effort="xhigh"',
            "Reply with exactly: preflight-ok",
        ],
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
    )
    if proc.returncode != 0:
        combined = f"{proc.stdout}\n{proc.stderr}".strip()
        return False, combined[:500] if combined else f"exit code {proc.returncode}"

    lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    if not any('"turn.completed"' in line for line in lines):
        return False, "no turn.completed event in codex --json output"
    has_visible_text = any(
        '"item.completed"' in line or '"output_text.delta"' in line for line in lines
    )
    if not has_visible_text:
        return False, "no visible text event in codex --json output"
    return True, ""


@pytest.fixture(scope="module")
def require_live_codex() -> None:
    """Fail module when codex live prerequisites are not met."""
    if not _codex_available():
        logger.warning("codex live tests requested but codex CLI is not on PATH")
        pytest.fail("codex CLI is not installed")
    if not _codex_logged_in():
        logger.warning("codex live tests requested but codex is not authenticated")
        pytest.fail("codex is not authenticated (run `codex login` first)")
    ok, reason = _codex_exec_preflight()
    if not ok:
        logger.warning("codex live preflight failed: %s", reason)
        pytest.fail(f"codex live preflight failed: {reason}")


async def _collect_live_events(prompt: str) -> list[object]:
    """Run CodexBackend against the real codex CLI and collect all events."""
    backend = CodexBackend()
    model = os.environ.get("CHOOCHOO_CODEX_TEST_MODEL", _DEFAULT_MODEL)
    timeout_s = float(os.environ.get("CHOOCHOO_CODEX_TEST_TIMEOUT_S", _DEFAULT_TIMEOUT_S))
    args = [
        "--skip-git-repo-check",
        "--full-auto",
        "--model",
        model,
        "--config",
        'model_reasoning_effort="xhigh"',
    ]

    async def _run() -> list[object]:
        return [event async for event in backend.launch(prompt=prompt, cwd=".", args=args)]

    return await asyncio.wait_for(_run(), timeout=timeout_s)


class TestCodexLiveBackend:
    """Real Codex backend integration coverage."""

    @pytest.mark.codex
    async def test_launch_emits_text_usage_and_result(self, require_live_codex: None) -> None:
        """Codex backend emits visible assistant text, usage, and success result."""
        events = await _collect_live_events("Reply with exactly: ok")

        assert any(isinstance(e, TextEvent) and "ok" in e.text.lower() for e in events)
        assert any(isinstance(e, UsageEvent) for e in events)
        assert any(isinstance(e, ResultEvent) and e.success for e in events)

    @pytest.mark.codex
    async def test_launch_with_item_completed_shape(self, require_live_codex: None) -> None:
        """Codex item.completed style output is surfaced as TextEvent by our backend."""
        events = await _collect_live_events("Reply with exactly: integration-ok")

        text_payloads = [e.text for e in events if isinstance(e, TextEvent)]
        assert text_payloads, "Expected at least one TextEvent from live codex run"
        assert any("integration-ok" in t.lower() for t in text_payloads)
