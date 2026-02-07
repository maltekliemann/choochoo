"""Tests for prompt construction (choochoo.prompt)."""

from __future__ import annotations

import warnings

import pytest

from choochoo.prompt import (
    CaptureSection,
    EarlyExitSection,
    ImplementationPrompt,
    IterationContext,
    ResultFileSection,
    RetryContextSection,
    RetryPrompt,
    RoleSection,
    StateSection,
    StepContext,
    StepInstructionsSection,
    TaskContext,
    TaskSection,
    build_prompt,
)
from choochoo.state_file import StateFile

# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------


def _task(**overrides: object) -> TaskContext:
    """Build a TaskContext with sensible defaults."""
    defaults: dict[str, object] = {
        "epic_id": "choo-mol-net",
        "epic_title": "Add elapsed time tracking",
        "epic_description": "Track elapsed time in the output formatter.",
        "acceptance_criteria": "bash: just check",
        "category": "feature",
        "steps": [
            StepContext(
                step_id="bearings",
                bead_id="choo-mol-56q",
                title="Explore codebase",
                description="Look around and understand the project.",
                status="open",
            ),
            StepContext(
                step_id="implement",
                bead_id="choo-mol-57r",
                title="Implement changes",
                description="Write the code.",
                status="open",
            ),
            StepContext(
                step_id="verify",
                bead_id="choo-mol-58s",
                title="Verify correctness",
                description="Run tests and type checks.",
                status="open",
            ),
        ],
    }
    defaults.update(overrides)
    return TaskContext(**defaults)  # type: ignore[arg-type]


def _ctx(**overrides: object) -> IterationContext:
    """Build an IterationContext with sensible defaults."""
    defaults: dict[str, object] = {
        "task": _task(),
        "state": StateFile(
            commit_hash="abc1234",
            timestamp="2026-01-31T12:00:00Z",
            body="## Environment\n- venv: runner/.venv\n",
        ),
        "current_commit_hash": "abc1234",
        "retry_attempt": 0,
        "retry_error_context": None,
        "files_from_previous": [],
        "result_file_path": ".choochoo/iteration-result-choo-mol-net.json",
    }
    defaults.update(overrides)
    return IterationContext(**defaults)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Section tests
# ---------------------------------------------------------------------------


class TestRoleSection:
    """RoleSection renders the agent preamble."""

    def test_contains_constraints(self) -> None:
        text = RoleSection().render(_ctx())
        assert "coding agent" in text
        assert "Do NOT run `bd`" in text
        assert "git" in text


class TestTaskSection:
    """TaskSection renders epic details and step listing."""

    def test_contains_title(self) -> None:
        text = TaskSection().render(_ctx())
        assert "Add elapsed time tracking" in text

    def test_contains_bead_id(self) -> None:
        text = TaskSection().render(_ctx())
        assert "choo-mol-net" in text

    def test_contains_steps(self) -> None:
        text = TaskSection().render(_ctx())
        assert "bearings" in text
        assert "implement" in text
        assert "verify" in text

    def test_contains_acceptance_criteria(self) -> None:
        text = TaskSection().render(_ctx())
        assert "bash: just check" in text

    def test_no_steps(self) -> None:
        ctx = _ctx(task=_task(steps=[]))
        text = TaskSection().render(ctx)
        assert "Steps" not in text


class TestStateSection:
    """StateSection renders state.md body or creation instructions."""

    def test_with_state(self) -> None:
        text = StateSection().render(_ctx())
        assert "runner/.venv" in text
        assert "previous iteration" in text

    def test_without_state(self) -> None:
        ctx = _ctx(state=None)
        text = StateSection().render(ctx)
        assert "No state file" in text
        assert "create" in text.lower()

    def test_empty_state_body(self) -> None:
        state = StateFile(commit_hash="abc", timestamp="ts", body="")
        ctx = _ctx(state=state)
        text = StateSection().render(ctx)
        assert "empty" in text.lower()

    def test_stale_state_warning(self) -> None:
        state = StateFile(commit_hash="old_hash", timestamp="ts", body="content")
        ctx = _ctx(state=state, current_commit_hash="new_hash")
        text = StateSection().render(ctx)
        assert "WARNING" in text
        assert "old_hash" in text
        assert "new_hash" in text

    def test_no_stale_warning_when_matching(self) -> None:
        text = StateSection().render(_ctx())
        assert "WARNING" not in text


class TestStepInstructionsSection:
    """StepInstructionsSection inlines step descriptions."""

    def test_renders_all_steps(self) -> None:
        text = StepInstructionsSection().render(_ctx())
        assert "bearings" in text
        assert "implement" in text
        assert "verify" in text
        assert "Look around" in text

    def test_empty_steps(self) -> None:
        ctx = _ctx(task=_task(steps=[]))
        text = StepInstructionsSection().render(ctx)
        assert text == ""


class TestResultFileSection:
    """ResultFileSection instructs the agent to write result.json."""

    def test_contains_path(self) -> None:
        text = ResultFileSection().render(_ctx())
        assert "iteration-result-choo-mol-net.json" in text

    def test_contains_schema(self) -> None:
        text = ResultFileSection().render(_ctx())
        assert "outcome" in text
        assert "files_changed" in text
        assert "commit_message" in text

    def test_contains_bead_id(self) -> None:
        text = ResultFileSection().render(_ctx())
        assert "choo-mol-net" in text


class TestEarlyExitSection:
    """EarlyExitSection tells the agent about early exit."""

    def test_mentions_done(self) -> None:
        text = EarlyExitSection().render(_ctx())
        assert "done" in text
        assert "empty" in text.lower()


class TestRetryContextSection:
    """RetryContextSection renders retry information."""

    def test_no_retry(self) -> None:
        text = RetryContextSection().render(_ctx())
        assert text == ""

    def test_retry_with_errors(self) -> None:
        ctx = _ctx(
            retry_attempt=1,
            retry_error_context="FAIL: test_foo\nAssertionError: expected 1 got 2",
            files_from_previous=["src/foo.py", "tests/test_foo.py"],
        )
        text = RetryContextSection().render(ctx)
        assert "attempt 2" in text
        assert "failed post-verification" in text
        assert "test_foo" in text
        assert "src/foo.py" in text

    def test_retry_without_errors(self) -> None:
        ctx = _ctx(retry_attempt=2)
        text = RetryContextSection().render(ctx)
        assert "attempt 3" in text
        assert "Verification errors" not in text


class TestCaptureSection:
    """CaptureSection renders capture instructions."""

    def test_mentions_learning_and_gap(self) -> None:
        text = CaptureSection().render(_ctx())
        assert "[LEARNING]" in text
        assert "[GAP]" in text
        assert "state.md" in text


# ---------------------------------------------------------------------------
# Full prompt tests
# ---------------------------------------------------------------------------


class TestImplementationPrompt:
    """ImplementationPrompt assembles a complete prompt."""

    def test_contains_all_sections(self) -> None:
        prompt = ImplementationPrompt().build(_ctx())
        assert "coding agent" in prompt  # RoleSection
        assert "Add elapsed time tracking" in prompt  # TaskSection
        assert "runner/.venv" in prompt  # StateSection
        assert "bearings" in prompt  # StepInstructionsSection
        assert "result" in prompt.lower()  # ResultFileSection
        assert "Early Exit" in prompt  # EarlyExitSection
        assert "[LEARNING]" in prompt  # CaptureSection

    def test_no_retry_context(self) -> None:
        prompt = ImplementationPrompt().build(_ctx())
        assert "Retry" not in prompt

    def test_returns_string(self) -> None:
        result = ImplementationPrompt().build(_ctx())
        assert isinstance(result, str)
        assert len(result) > 100


class TestRetryPrompt:
    """RetryPrompt includes retry context."""

    def test_includes_retry_section(self) -> None:
        ctx = _ctx(
            retry_attempt=1,
            retry_error_context="tests failed",
            files_from_previous=["src/foo.py"],
        )
        prompt = RetryPrompt().build(ctx)
        assert "Retry" in prompt
        assert "tests failed" in prompt
        assert "src/foo.py" in prompt

    def test_contains_standard_sections(self) -> None:
        ctx = _ctx(retry_attempt=1)
        prompt = RetryPrompt().build(ctx)
        assert "coding agent" in prompt
        assert "Add elapsed time tracking" in prompt


# ---------------------------------------------------------------------------
# Deprecated build_prompt tests
# ---------------------------------------------------------------------------


class TestBuildPromptDeprecated:
    """build_prompt() still works but emits a deprecation warning."""

    def test_emits_deprecation_warning(self) -> None:
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            build_prompt()
            assert len(w) == 1
            assert issubclass(w[0].category, DeprecationWarning)
            assert "deprecated" in str(w[0].message).lower()

    def test_contains_bd_ready(self) -> None:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            prompt = build_prompt()
        assert "bd ready" in prompt

    def test_uses_assignee(self) -> None:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            prompt = build_prompt("alice")
        assert "--assignee=alice" in prompt

    def test_default_assignee(self) -> None:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            prompt = build_prompt()
        assert "--assignee=ralph" in prompt

    def test_exit_instruction(self) -> None:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            prompt = build_prompt()
        assert "EXIT immediately" in prompt
