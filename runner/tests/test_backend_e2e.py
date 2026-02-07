"""End-to-end backend tests using the shared temporary-project harness."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import subprocess
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from choochoo.events import ToolResultEvent, ToolUseEvent
from tests.e2e.harness import (
    BackendE2EHarness,
    EXPECTED_DANGER_TEXT,
    TASK_BEAD_ID,
    bootstrap_backend_e2e_harness,
    format_process_failure,
    install_fake_backend_cli,
    read_issue_status,
    run_choochoo_once,
)
from tests.e2e.harness import _fake_backend_events
from tests.test_codex_live_backend import (
    _codex_available,
    _codex_exec_preflight,
    _codex_logged_in,
)

_DEFAULT_MODEL = "gpt-5.3-codex"
_DEFAULT_E2E_TIMEOUT_S = 420.0
_DEFAULT_CURSOR_PREFLIGHT_TIMEOUT_S = 45.0

logger = logging.getLogger(__name__)


_FAKE_BACKEND_ARGS = {
    "codex": ["--full-auto"],
    "claude": [],
    "cursor": [],
}


def _codex_backend_args_for_e2e() -> list[str]:
    model = os.environ.get("CHOOCHOO_CODEX_TEST_MODEL", _DEFAULT_MODEL)
    return [
        "--skip-git-repo-check",
        "--full-auto",
        "--model",
        model,
        "--config",
        'model_reasoning_effort="xhigh"',
    ]


def _cursor_available() -> bool:
    """Return whether the cursor agent CLI is on PATH."""
    return shutil.which("agent") is not None


def _cursor_exec_preflight() -> tuple[bool, str]:
    """Return whether cursor can run one minimal stream-json invocation."""
    timeout_s = float(
        os.environ.get(
            "CHOOCHOO_CURSOR_TEST_PREFLIGHT_TIMEOUT_S", _DEFAULT_CURSOR_PREFLIGHT_TIMEOUT_S
        )
    )
    proc = subprocess.run(
        [
            "agent",
            "-p",
            "--output-format",
            "stream-json",
            "--force",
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

    has_assistant = False
    has_success_result = False
    for raw_line in proc.stdout.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(payload, dict):
            continue

        if payload.get("type") == "assistant":
            has_assistant = True
        if payload.get("type") == "result":
            # Claude uses "success": true; Cursor uses "subtype"/"is_error".
            if payload.get("success") is True:
                has_success_result = True
            elif payload.get("subtype") == "success" or payload.get("is_error") is False:
                has_success_result = True

    if not has_assistant:
        return False, "no assistant event in cursor stream-json output"
    if not has_success_result:
        return False, "no successful result event in cursor stream-json output"
    return True, ""


def _cursor_preflight_explicitly_requested(request: pytest.FixtureRequest) -> bool:
    """Return whether this pytest invocation explicitly selected cursor/e2e tests."""
    marker_expr = str(request.config.option.markexpr or "").lower()
    return "cursor" in marker_expr or "e2e" in marker_expr


def _cursor_preflight_is_missing_prerequisite(reason: str) -> bool:
    """Return whether cursor preflight failed because auth/install prerequisites are missing."""
    normalized = reason.lower()
    return any(
        token in normalized
        for token in (
            "authentication required",
            "not authenticated",
            "agent login",
            "cursor_api_key",
            "api key",
            "not found",
        )
    )


def _assert_e2e_completed(
    harness: BackendE2EHarness, proc: subprocess.CompletedProcess[str]
) -> None:
    assert proc.returncode == 0, format_process_failure(proc)
    assert harness.danger_file_path.exists(), format_process_failure(proc)
    actual_danger_text = harness.danger_file_path.read_text(encoding="utf-8").rstrip("\r\n")
    assert actual_danger_text == EXPECTED_DANGER_TEXT
    assert read_issue_status(harness, TASK_BEAD_ID) == "closed"


@pytest.fixture(scope="module")
def require_live_codex_e2e() -> None:
    """Fail module when codex live prerequisites are not met."""
    if not _codex_available():
        logger.warning("codex backend e2e requested but codex CLI is not on PATH")
        pytest.fail("codex CLI is not installed")
    if not _codex_logged_in():
        logger.warning("codex backend e2e requested but codex is not authenticated")
        pytest.fail("codex is not authenticated (run `codex login` first)")

    ok, reason = _codex_exec_preflight()
    if not ok:
        logger.warning("codex live preflight failed for backend e2e: %s", reason)
        pytest.fail(f"codex live preflight failed: {reason}")


@pytest.fixture(scope="module")
def require_live_cursor_e2e(request: pytest.FixtureRequest) -> None:
    """Validate cursor live prerequisites before running backend e2e."""
    explicit_selection = _cursor_preflight_explicitly_requested(request)
    if not _cursor_available():
        logger.warning("cursor backend e2e requested but agent CLI is not on PATH")
        message = "cursor agent CLI is not installed (expected `agent` on PATH)"
        if explicit_selection:
            pytest.fail(message)
        pytest.skip(message)

    ok, reason = _cursor_exec_preflight()
    if not ok:
        logger.warning("cursor live preflight failed for backend e2e: %s", reason)
        message = f"cursor live preflight failed: {reason}"
        if explicit_selection:
            pytest.fail(message)
        pytest.skip(message)


@pytest.mark.e2e
@pytest.mark.parametrize("backend", ["codex", "claude", "cursor"])
def test_harness_fake_backend_writes_exact_danger_file(tmp_path: Path, backend: str) -> None:
    """Shared harness can run deterministic fake e2e flows across backends."""
    harness = bootstrap_backend_e2e_harness(
        tmp_path, backend=backend, backend_args=_FAKE_BACKEND_ARGS[backend]
    )
    install_fake_backend_cli(harness, backend=backend)

    proc = run_choochoo_once(harness, backend=backend, timeout_s=60.0)
    _assert_e2e_completed(harness, proc)


@pytest.mark.codex
@pytest.mark.e2e
def test_codex_backend_e2e_writes_exact_danger_file(
    tmp_path: Path, require_live_codex_e2e: None
) -> None:
    """Live codex run should complete runner iteration and write exact danger.txt."""
    harness = bootstrap_backend_e2e_harness(
        tmp_path, backend="codex", backend_args=_codex_backend_args_for_e2e()
    )
    timeout_s = float(os.environ.get("CHOOCHOO_CODEX_E2E_TIMEOUT_S", _DEFAULT_E2E_TIMEOUT_S))

    proc = run_choochoo_once(harness, backend="codex", timeout_s=timeout_s)
    _assert_e2e_completed(harness, proc)


@pytest.mark.cursor
@pytest.mark.e2e
def test_cursor_backend_e2e_writes_exact_danger_file(
    tmp_path: Path, require_live_cursor_e2e: None
) -> None:
    """Live cursor run should complete runner iteration and write exact danger.txt."""
    harness = bootstrap_backend_e2e_harness(tmp_path, backend="cursor")
    timeout_s = float(os.environ.get("CHOOCHOO_CURSOR_E2E_TIMEOUT_S", _DEFAULT_E2E_TIMEOUT_S))

    proc = run_choochoo_once(harness, backend="cursor", timeout_s=timeout_s)
    _assert_e2e_completed(harness, proc)


# ---------------------------------------------------------------------------
# Regression: fake backend events must produce ToolUseEvents when parsed.
#
# These tests parse each backend's fake event stream through the real
# parser and assert that at least one ToolUseEvent and one ToolResultEvent
# emerge.  If a backend's wire format changes and the parser doesn't
# handle it, the test fails — preventing a repeat of the Cursor tool_call
# bug where tool calls were silently dropped.
# ---------------------------------------------------------------------------


async def _lines_from(*raw: bytes) -> AsyncIterator[bytes]:
    for item in raw:
        yield item


def _parse_fake_events(backend: str) -> list[object]:
    """Run fake backend events through the real parser and return all events."""
    from choochoo.codex_stream_parser import parse_codex_stream
    from choochoo.stream_parser import parse_stream

    raw_events = _fake_backend_events(backend)  # type: ignore[arg-type]
    byte_lines = [(line + "\n").encode() for line in raw_events]

    async def _collect() -> list[object]:
        lines = _lines_from(*byte_lines)
        if backend == "codex":
            return [e async for e in parse_codex_stream(lines)]
        return [e async for e in parse_stream(lines)]

    return asyncio.run(_collect())


@pytest.mark.e2e
@pytest.mark.parametrize("backend", ["codex", "claude", "cursor"])
def test_fake_backend_events_produce_tool_use_events(backend: str) -> None:
    """Fake backend event stream must parse into at least one ToolUseEvent.

    This is a regression test: it ensures the harness fake events use the
    real wire format for each backend, and that the parser actually
    extracts tool calls from it.
    """
    events = _parse_fake_events(backend)
    tool_use_events = [e for e in events if isinstance(e, ToolUseEvent)]
    assert len(tool_use_events) >= 1, (
        f"Expected at least 1 ToolUseEvent from {backend} fake events, "
        f"got {len(tool_use_events)}. All events: {events}"
    )
    # The tool name must be a real display name, not the fallback "tool".
    for ev in tool_use_events:
        assert ev.name != "tool", (
            f"{backend} fake event yielded ToolUseEvent with fallback name 'tool'; "
            f"parser failed to extract the real tool name. Event: {ev}"
        )


@pytest.mark.e2e
@pytest.mark.parametrize("backend", ["codex", "claude", "cursor"])
def test_fake_backend_events_produce_tool_result_events(backend: str) -> None:
    """Fake backend event stream must parse into at least one ToolResultEvent.

    Ensures tool results (success or error) are correctly extracted from
    each backend's wire format.
    """
    events = _parse_fake_events(backend)
    tool_result_events = [e for e in events if isinstance(e, ToolResultEvent)]
    assert len(tool_result_events) >= 1, (
        f"Expected at least 1 ToolResultEvent from {backend} fake events, "
        f"got {len(tool_result_events)}. All events: {events}"
    )
