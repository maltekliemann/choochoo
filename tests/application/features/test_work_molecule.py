"""Tests for WorkMolecule: worktree setup, agent launch, handoff."""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from choochoo.application.features.work_molecule import (
    AgentResult,
    SignalState,
    build_agent_env,
    configure_precompact_hook,
    handle_handoff,
    run_agent,
    setup_worktree,
)
from choochoo.domain.agent_session import TokenUsage
from choochoo.domain.bead_detail import BeadDetail
from choochoo.domain.events import (
    Event,
    ResultEvent,
    TextEvent,
    ThinkingEvent,
    ToolResultEvent,
    ToolUseEvent,
    UsageEvent,
)
from choochoo.domain.exit_diagnosis import ExitDiagnosis
from choochoo.domain.molecule import Molecule
from choochoo.domain.status import Status
from choochoo.domain.step import Step
from choochoo.exceptions import WorktreeError

# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class _FakeGit:
    """Fake GitProtocol for testing worktree operations."""

    def __init__(
        self,
        *,
        worktree_exists: bool = False,
    ) -> None:
        self._worktree_exists = worktree_exists

    def try_trivial_rebase(self, branch: str, worktree_path: Path) -> None:
        pass

    def merge_ff_only(self, branch: str) -> None:
        pass

    def delete_branch(self, branch: str) -> None:
        pass

    def list_worktrees(self) -> list[str]:
        return []

    def list_branches(self, pattern: str) -> list[str]:
        return []

    def get_current_branch(self) -> str:
        return "main"

    def worktree_exists(self, path: Path) -> bool:
        return self._worktree_exists

    def worktree_is_healthy(self, path: Path) -> bool:
        return (path / ".git").exists()

    def prune_worktrees(self) -> None:
        pass

    def force_remove_worktree(self, path: Path) -> None:
        import shutil

        shutil.rmtree(path, ignore_errors=True)

    def get_head_sha(self) -> str:
        return "abc123"


# ===========================================================================
# setup_worktree
# ===========================================================================


class TestSetupWorktree:
    @pytest.mark.asyncio
    async def test_creates_worktree_at_correct_path(self, tmp_path: Path) -> None:
        git = _FakeGit()
        beads = _FakeBeads()
        result = await setup_worktree(git, beads, "mol-abc", tmp_path)
        assert result == tmp_path / ".choochoo" / "worktrees" / "mol-abc"

    @pytest.mark.asyncio
    async def test_creates_worktree_with_correct_branch(self, tmp_path: Path) -> None:
        git = _FakeGit()
        beads = _FakeBeads()
        await setup_worktree(git, beads, "mol-abc", tmp_path)
        assert len(beads.created_worktrees) == 1
        branch, path = beads.created_worktrees[0]
        assert branch == "choochoo/mol-abc"
        assert path == tmp_path / ".choochoo" / "worktrees" / "mol-abc"

    @pytest.mark.asyncio
    async def test_recover_skips_if_worktree_exists(self, tmp_path: Path) -> None:
        git = _FakeGit(worktree_exists=True)
        beads = _FakeBeads()
        # Simulate a healthy worktree with a .git pointer file
        wt_dir = tmp_path / ".choochoo" / "worktrees" / "mol-abc"
        wt_dir.mkdir(parents=True)
        (wt_dir / ".git").write_text("gitdir: ../../.git/worktrees/mol-abc\n")
        result = await setup_worktree(git, beads, "mol-abc", tmp_path, recover=True)
        assert result == wt_dir
        assert len(beads.created_worktrees) == 0

    @pytest.mark.asyncio
    async def test_recover_recreates_corrupted_worktree(self, tmp_path: Path) -> None:
        """Corrupted worktree (no .git file) is force-removed and recreated."""
        git = _FakeGit(worktree_exists=True)
        beads = _FakeBeads()
        # Simulate a corrupted worktree — directory exists but no .git file
        wt_dir = tmp_path / ".choochoo" / "worktrees" / "mol-abc"
        wt_dir.mkdir(parents=True)
        (wt_dir / "stale_file").touch()
        result = await setup_worktree(git, beads, "mol-abc", tmp_path, recover=True)
        assert result == wt_dir
        # Corrupted dir should have been nuked by git.force_remove_worktree
        assert not (wt_dir / "stale_file").exists()
        # bd remove should NOT have been called (it would fail)
        assert len(beads.removed_worktrees) == 0
        # Should have created a new worktree via beads
        assert len(beads.created_worktrees) == 1

    @pytest.mark.asyncio
    async def test_raises_if_worktree_exists_and_not_recover(
        self, tmp_path: Path
    ) -> None:
        git = _FakeGit(worktree_exists=True)
        beads = _FakeBeads()
        with pytest.raises(WorktreeError, match="already exists"):
            await setup_worktree(git, beads, "mol-abc", tmp_path, recover=False)

    @pytest.mark.asyncio
    async def test_raises_if_worktree_exists_default_no_recover(
        self, tmp_path: Path
    ) -> None:
        git = _FakeGit(worktree_exists=True)
        beads = _FakeBeads()
        with pytest.raises(WorktreeError):
            await setup_worktree(git, beads, "mol-xyz", tmp_path)

    @pytest.mark.asyncio
    async def test_error_message_includes_path(self, tmp_path: Path) -> None:
        git = _FakeGit(worktree_exists=True)
        beads = _FakeBeads()
        with pytest.raises(WorktreeError) as exc_info:
            await setup_worktree(git, beads, "mol-abc", tmp_path)
        assert "worktrees/mol-abc" in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_error_is_worktree_error(self, tmp_path: Path) -> None:
        git = _FakeGit(worktree_exists=True)
        beads = _FakeBeads()
        with pytest.raises(WorktreeError):
            await setup_worktree(git, beads, "mol-abc", tmp_path)

    @pytest.mark.asyncio
    async def test_different_mol_ids_produce_different_paths(
        self, tmp_path: Path
    ) -> None:
        git = _FakeGit()
        beads = _FakeBeads()
        p1 = await setup_worktree(git, beads, "mol-1", tmp_path)
        p2 = await setup_worktree(git, beads, "mol-2", tmp_path)
        assert p1 != p2
        assert p1.name == "mol-1"
        assert p2.name == "mol-2"

    @pytest.mark.asyncio
    async def test_branch_naming_convention(self, tmp_path: Path) -> None:
        git = _FakeGit()
        beads = _FakeBeads()
        await setup_worktree(git, beads, "my-mol-id", tmp_path)
        branch, _ = beads.created_worktrees[0]
        assert branch.startswith("choochoo/")


# ===========================================================================
# configure_precompact_hook
# ===========================================================================


class TestConfigurePrecompactHookClaude:
    def test_writes_claude_settings_file(self, tmp_path: Path) -> None:
        result = configure_precompact_hook("claude", tmp_path, 12345)
        assert result is not None
        assert result.exists()

    def test_claude_settings_path(self, tmp_path: Path) -> None:
        result = configure_precompact_hook("claude", tmp_path, 12345)
        assert result == tmp_path / ".claude" / "settings.local.json"

    def test_claude_settings_content(self, tmp_path: Path) -> None:
        configure_precompact_hook("claude", tmp_path, 12345)
        settings_path = tmp_path / ".claude" / "settings.local.json"
        content = json.loads(settings_path.read_text())
        assert "hooks" in content
        assert "PreCompact" in content["hooks"]
        expected = [
            {
                "matcher": "",
                "hooks": [{"type": "command", "command": "kill -USR1 12345"}],
            }
        ]
        assert content["hooks"]["PreCompact"] == expected

    def test_claude_hook_uses_pascal_case(self, tmp_path: Path) -> None:
        configure_precompact_hook("claude", tmp_path, 99)
        content = json.loads((tmp_path / ".claude" / "settings.local.json").read_text())
        assert "PreCompact" in content["hooks"]
        assert "preCompact" not in content["hooks"]

    def test_claude_creates_directory(self, tmp_path: Path) -> None:
        configure_precompact_hook("claude", tmp_path, 1)
        assert (tmp_path / ".claude").is_dir()

    def test_claude_kill_command_includes_pid(self, tmp_path: Path) -> None:
        configure_precompact_hook("claude", tmp_path, 42)
        content = json.loads((tmp_path / ".claude" / "settings.local.json").read_text())
        hook_entry = content["hooks"]["PreCompact"][0]
        assert "42" in hook_entry["hooks"][0]["command"]


class TestConfigurePrecompactHookCursor:
    def test_writes_cursor_settings_file(self, tmp_path: Path) -> None:
        result = configure_precompact_hook("cursor", tmp_path, 12345)
        assert result is not None
        assert result.exists()

    def test_cursor_settings_path(self, tmp_path: Path) -> None:
        result = configure_precompact_hook("cursor", tmp_path, 12345)
        assert result == tmp_path / ".cursor" / "settings.local.json"

    def test_cursor_settings_content(self, tmp_path: Path) -> None:
        configure_precompact_hook("cursor", tmp_path, 12345)
        settings_path = tmp_path / ".cursor" / "settings.local.json"
        content = json.loads(settings_path.read_text())
        assert "hooks" in content
        assert "preCompact" in content["hooks"]
        expected = [
            {
                "matcher": "",
                "hooks": [{"type": "command", "command": "kill -USR1 12345"}],
            }
        ]
        assert content["hooks"]["preCompact"] == expected

    def test_cursor_hook_uses_camel_case(self, tmp_path: Path) -> None:
        configure_precompact_hook("cursor", tmp_path, 99)
        content = json.loads((tmp_path / ".cursor" / "settings.local.json").read_text())
        assert "preCompact" in content["hooks"]
        assert "PreCompact" not in content["hooks"]

    def test_cursor_creates_directory(self, tmp_path: Path) -> None:
        configure_precompact_hook("cursor", tmp_path, 1)
        assert (tmp_path / ".cursor").is_dir()


class TestConfigurePrecompactHookCodex:
    def test_codex_returns_none(self, tmp_path: Path) -> None:
        result = configure_precompact_hook("codex", tmp_path, 12345)
        assert result is None

    def test_codex_writes_no_files(self, tmp_path: Path) -> None:
        configure_precompact_hook("codex", tmp_path, 12345)
        # No .codex directory should be created
        assert not (tmp_path / ".codex").exists()
        assert not (tmp_path / ".claude").exists()
        assert not (tmp_path / ".cursor").exists()


class TestConfigurePrecompactHookMock:
    def test_mock_returns_none(self, tmp_path: Path) -> None:
        result = configure_precompact_hook("mock", tmp_path, 12345)
        assert result is None

    def test_mock_writes_no_files(self, tmp_path: Path) -> None:
        configure_precompact_hook("mock", tmp_path, 12345)
        assert not (tmp_path / ".claude").exists()
        assert not (tmp_path / ".cursor").exists()


class TestConfigurePrecompactHookUnknown:
    def test_unknown_backend_returns_none(self, tmp_path: Path) -> None:
        result = configure_precompact_hook("unknown", tmp_path, 12345)
        assert result is None


# ===========================================================================
# build_agent_env
# ===========================================================================


class TestBuildAgentEnv:
    def test_returns_dict_with_runner_pid(self) -> None:
        env = build_agent_env(runner_pid=12345)
        assert env == {"CHOOCHOO_RUNNER_PID": "12345"}

    def test_pid_is_string(self) -> None:
        env = build_agent_env(runner_pid=99)
        assert isinstance(env["CHOOCHOO_RUNNER_PID"], str)

    def test_default_uses_os_getpid(self) -> None:
        env = build_agent_env()
        assert env["CHOOCHOO_RUNNER_PID"] == str(os.getpid())

    def test_override_pid(self) -> None:
        env = build_agent_env(runner_pid=42)
        assert env["CHOOCHOO_RUNNER_PID"] == "42"

    def test_only_contains_runner_pid(self) -> None:
        env = build_agent_env(runner_pid=1)
        assert list(env.keys()) == ["CHOOCHOO_RUNNER_PID"]


# ===========================================================================
# Exception hierarchy
# ===========================================================================


class TestExceptionHierarchy:
    def test_worktree_error_is_application_error(self) -> None:
        from choochoo.exceptions import ApplicationError

        assert issubclass(WorktreeError, ApplicationError)

    def test_worktree_error_is_choochoo_error(self) -> None:
        from choochoo.exceptions import ChooChooError

        assert issubclass(WorktreeError, ChooChooError)


# ---------------------------------------------------------------------------
# Fakes for run_agent tests
# ---------------------------------------------------------------------------


class _FakeBackend:
    """Fake BackendProtocol for testing agent launch."""

    def __init__(
        self,
        events: list[Event] | None = None,
        return_code: int = 0,
        stderr: str = "",
    ) -> None:
        self._events = events or []
        self.launched_prompts: list[str] = []
        self.launched_worktrees: list[Path] = []
        self.launched_envs: list[dict[str, str] | None] = []
        self.launched_extra_args: list[list[str] | None] = []
        self.kill_count: int = 0
        self._return_code = return_code
        self._stderr = stderr

    @property
    def last_return_code(self) -> int | None:
        return self._return_code

    @property
    def last_stderr(self) -> str:
        return self._stderr

    async def launch(
        self,
        prompt: str,
        worktree_path: Path,
        env: dict[str, str] | None = None,
        extra_args: list[str] | None = None,
        log_path: Path | None = None,
    ) -> AsyncIterator[Event]:
        self.launched_prompts.append(prompt)
        self.launched_worktrees.append(worktree_path)
        self.launched_envs.append(env)
        self.launched_extra_args.append(extra_args)
        for event in self._events:
            yield event

    def kill(self) -> None:
        self.kill_count += 1


class _FakeBeads:
    """Fake BeadsProtocol for testing molecule hydration."""

    def __init__(
        self,
        molecule: Molecule | None = None,
    ) -> None:
        self._molecule = molecule or Molecule(
            root_id="mol-1",
            title="Test Molecule",
            status=Status.IN_PROGRESS,
            steps=[],
        )
        self.get_molecule_calls: list[str] = []
        self.created_worktrees: list[tuple[str, Path]] = []
        self.removed_worktrees: list[Path] = []

    async def ready_unassigned(self, limit: int | None = None) -> list[BeadDetail]:
        return []

    async def show(self, bead_id: str) -> BeadDetail:
        return BeadDetail(
            bead_id=bead_id,
            title="",
            status="open",
            description="",
            acceptance_criteria="",
            assignee="",
            issue_type="molecule",
            dependencies=[],
            dependents=[],
        )

    async def claim(self, bead_id: str) -> None:
        pass

    async def update_status(self, bead_id: str, status: Status) -> None:
        pass

    async def close(self, bead_id: str, reason: str) -> None:
        pass

    async def ready_mol(self, mol_id: str) -> list[BeadDetail]:
        return []

    async def comment(self, bead_id: str, text: str) -> None:
        pass

    async def delete(self, bead_id: str) -> None:
        pass

    async def dep_add(self, source: str, target: str, dep_type: str) -> None:
        pass

    async def find_in_progress_molecules(self) -> list[BeadDetail]:
        return []

    async def create_worktree(self, branch: str, path: Path) -> None:
        self.created_worktrees.append((branch, path))

    async def remove_worktree(self, path: Path) -> None:
        self.removed_worktrees.append(path)

    async def get_molecule_with_steps(self, mol_root_id: str) -> Molecule:
        self.get_molecule_calls.append(mol_root_id)
        return self._molecule


class _FakeOutput:
    """Fake OutputFormatterProtocol for testing event streaming."""

    def __init__(self) -> None:
        self.text_events: list[str] = []
        self.thinking_events: list[str] = []
        self.tool_uses: list[tuple[str, str]] = []
        self.tool_results: list[tuple[str, bool]] = []
        self.agent_exited_calls: list[dict[str, Any]] = []
        self.agent_started_calls: list[dict[str, Any]] = []
        self.agent_retry_calls: list[dict[str, Any]] = []
        self.handoff_calls: list[dict[str, Any]] = []

    def on_banner(self, log_dir: Path) -> None:
        pass

    def on_compound_molecule_loaded(self, index: int, mol_id: str, title: str) -> None:
        pass

    def on_compound_start(
        self, molecules: list[str], total_steps: int, log_dir: Path
    ) -> None:
        pass

    def on_molecule_start(
        self,
        index: int,
        total: int,
        mol_id: str,
        title: str,
        step_count: int,
        description: str = "",
    ) -> None:
        pass

    def on_worktree_created(self, path: Path, branch: str) -> None:
        pass

    def on_agent_started(self, pid: int, log_path: Path) -> None:
        self.agent_started_calls.append({"pid": pid, "log_path": log_path})

    def on_text_event(self, text: str) -> None:
        self.text_events.append(text)

    def on_thinking_event(self, text: str) -> None:
        self.thinking_events.append(text)

    def on_tool_use(self, tool_name: str, tool_input: str) -> None:
        self.tool_uses.append((tool_name, tool_input))

    def on_tool_result(self, output: str, is_error: bool) -> None:
        self.tool_results.append((output, is_error))

    def on_agent_exited(
        self,
        duration: float,
        exit_code: int | None,
        steps_closed: int,
        steps_total: int,
        token_usage: TokenUsage,
        error: str = "",
    ) -> None:
        self.agent_exited_calls.append(
            {
                "duration": duration,
                "exit_code": exit_code,
                "steps_closed": steps_closed,
                "steps_total": steps_total,
                "token_usage": token_usage,
            }
        )

    def on_agent_retry(
        self, retry_num: int, max_retries: int, pid: int, log_path: Path
    ) -> None:
        self.agent_retry_calls.append(
            {
                "retry_num": retry_num,
                "max_retries": max_retries,
                "pid": pid,
                "log_path": log_path,
            }
        )

    def on_handoff(
        self,
        duration: float,
        steps_closed: int,
        steps_remaining: int,
        token_usage: TokenUsage,
    ) -> None:
        self.handoff_calls.append(
            {
                "duration": duration,
                "steps_closed": steps_closed,
                "steps_remaining": steps_remaining,
                "token_usage": token_usage,
            }
        )

    def on_inspector_result(self, result: Any) -> None:
        pass

    def on_block_vote(self, vote_count: int, threshold: int) -> None:
        pass

    def on_refinery_result(self, result: Any) -> None:
        pass

    def on_molecule_closed(self, mol_id: str, reason: str) -> None:
        pass

    def on_worktree_removed(self, path: Path) -> None:
        pass

    def on_worktree_preserved(self, path: Path) -> None:
        pass

    def on_worktree_cleanup_failed(self, path: Path, branch: str, error: str) -> None:
        pass

    def on_exit_diagnosis(self, diagnosis: ExitDiagnosis, detail: str) -> None:
        pass

    def on_molecule_end(
        self, mol_id: str, status: str, duration: float, reason: str = ""
    ) -> None:
        pass

    def on_cleanup(self, tombstoned_count: int) -> None:
        pass

    def on_compound_summary(
        self,
        statuses: dict[str, str],
        total_duration: float,
        total_tokens: TokenUsage,
        total_cost: float,
    ) -> None:
        pass


# ---------------------------------------------------------------------------
# Helper to build molecules for testing
# ---------------------------------------------------------------------------


def _mol_all_closed(mol_id: str = "mol-1") -> Molecule:
    """Molecule with all steps closed (Completion path)."""
    return Molecule(
        root_id=mol_id,
        title="Test",
        status=Status.IN_PROGRESS,
        steps=[
            Step(
                step_id="s1", title="Step 1", status=Status.CLOSED, close_reason="done"
            ),
            Step(
                step_id="s2", title="Step 2", status=Status.CLOSED, close_reason="done"
            ),
        ],
    )


def _mol_steps_remaining(mol_id: str = "mol-1") -> Molecule:
    """Molecule with some steps still open (Handoff/UnexpectedExit path)."""
    return Molecule(
        root_id=mol_id,
        title="Test",
        status=Status.IN_PROGRESS,
        steps=[
            Step(
                step_id="s1", title="Step 1", status=Status.CLOSED, close_reason="done"
            ),
            Step(step_id="s2", title="Step 2", status=Status.OPEN),
        ],
    )


def _mol_blocked(mol_id: str = "mol-1") -> Molecule:
    """Molecule with a blocked step."""
    return Molecule(
        root_id=mol_id,
        title="Test",
        status=Status.IN_PROGRESS,
        steps=[
            Step(
                step_id="s1", title="Step 1", status=Status.CLOSED, close_reason="done"
            ),
            Step(step_id="s2", title="Step 2", status=Status.BLOCKED),
        ],
    )


def _mol_failure_keywords(mol_id: str = "mol-1") -> Molecule:
    """Molecule with all steps closed but a failure keyword in close_reason."""
    return Molecule(
        root_id=mol_id,
        title="Test",
        status=Status.IN_PROGRESS,
        steps=[
            Step(
                step_id="s1", title="Step 1", status=Status.CLOSED, close_reason="done"
            ),
            Step(
                step_id="s2",
                title="Step 2",
                status=Status.CLOSED,
                close_reason="blocked",
            ),
        ],
    )


# ===========================================================================
# AgentResult dataclass
# ===========================================================================


class TestAgentResult:
    def test_is_frozen(self) -> None:
        result = AgentResult(
            diagnosis=ExitDiagnosis.COMPLETION,
            molecule=_mol_all_closed(),
            exit_code=0,
            duration_seconds=10.0,
            token_usage=TokenUsage(0, 0, 0, 0, 0.0),
        )
        with pytest.raises(AttributeError):
            result.exit_code = 1  # type: ignore[misc]

    def test_default_steps_closed(self) -> None:
        result = AgentResult(
            diagnosis=ExitDiagnosis.COMPLETION,
            molecule=_mol_all_closed(),
            exit_code=0,
            duration_seconds=0.0,
            token_usage=TokenUsage(0, 0, 0, 0, 0.0),
        )
        assert result.steps_closed_this_session == []

    def test_steps_closed_populated(self) -> None:
        result = AgentResult(
            diagnosis=ExitDiagnosis.COMPLETION,
            molecule=_mol_all_closed(),
            exit_code=0,
            duration_seconds=0.0,
            token_usage=TokenUsage(0, 0, 0, 0, 0.0),
            steps_closed_this_session=["s1", "s2"],
        )
        assert result.steps_closed_this_session == ["s1", "s2"]


# ===========================================================================
# run_agent — prompt and launch
# ===========================================================================


class TestRunAgentLaunch:
    @pytest.mark.asyncio
    async def test_prompt_is_mol_id_plain_string(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                ResultEvent(duration_seconds=1.0, cost_usd=0.01, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_all_closed("mol-xyz"))
        output = _FakeOutput()

        await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-xyz",
            worktree_path=tmp_path,
        )

        data = json.loads(backend.launched_prompts[0])
        assert data["mol_id"] == "mol-xyz"
        assert "mol-xyz" in data["instruction"]

    @pytest.mark.asyncio
    async def test_worktree_path_passed_to_backend(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_all_closed())
        output = _FakeOutput()

        await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
        )

        assert backend.launched_worktrees == [tmp_path]

    @pytest.mark.asyncio
    async def test_env_passed_to_backend(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_all_closed())
        output = _FakeOutput()
        env = {"CHOOCHOO_RUNNER_PID": "42"}

        await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
            env=env,
        )

        assert backend.launched_envs == [env]

    @pytest.mark.asyncio
    async def test_extra_args_passed_to_backend(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_all_closed())
        output = _FakeOutput()

        await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
            extra_args=["--model", "opus"],
        )

        assert backend.launched_extra_args == [["--model", "opus"]]


# ===========================================================================
# run_agent — event streaming to OutputFormatter
# ===========================================================================


class TestRunAgentEventStreaming:
    @pytest.mark.asyncio
    async def test_text_events_streamed(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                TextEvent(text="Hello world"),
                ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_all_closed())
        output = _FakeOutput()

        await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
        )

        assert output.text_events == ["Hello world"]

    @pytest.mark.asyncio
    async def test_thinking_events_streamed(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                ThinkingEvent(text="Let me think..."),
                ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_all_closed())
        output = _FakeOutput()

        await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
        )

        assert output.thinking_events == ["Let me think..."]

    @pytest.mark.asyncio
    async def test_tool_use_events_streamed(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                ToolUseEvent(tool_name="Read", tool_input="/some/file"),
                ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_all_closed())
        output = _FakeOutput()

        await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
        )

        assert output.tool_uses == [("Read", "/some/file")]

    @pytest.mark.asyncio
    async def test_tool_result_events_streamed(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                ToolResultEvent(output="file contents", is_error=False),
                ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_all_closed())
        output = _FakeOutput()

        await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
        )

        assert output.tool_results == [("file contents", False)]

    @pytest.mark.asyncio
    async def test_multiple_event_types_streamed(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                TextEvent(text="start"),
                ThinkingEvent(text="hmm"),
                ToolUseEvent(tool_name="Edit", tool_input="{}"),
                ToolResultEvent(output="ok", is_error=False),
                ResultEvent(duration_seconds=2.0, cost_usd=0.05, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_all_closed())
        output = _FakeOutput()

        await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
        )

        assert len(output.text_events) == 1
        assert len(output.thinking_events) == 1
        assert len(output.tool_uses) == 1
        assert len(output.tool_results) == 1


# ===========================================================================
# run_agent — step closure tracking
# ===========================================================================


class TestRunAgentStepTracking:
    @pytest.mark.asyncio
    async def test_tracks_close_step_tool_use(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                ToolUseEvent(
                    tool_name="close_step",
                    tool_input=json.dumps({"step_id": "s1", "reason": "done"}),
                ),
                ToolResultEvent(output="Step s1 closed", is_error=False),
                ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_all_closed())
        output = _FakeOutput()

        result = await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
        )

        assert result.steps_closed_this_session == ["s1"]

    @pytest.mark.asyncio
    async def test_tracks_multiple_step_closures(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                ToolUseEvent(
                    tool_name="close_step",
                    tool_input=json.dumps({"step_id": "s1", "reason": "done"}),
                ),
                ToolResultEvent(output="closed", is_error=False),
                ToolUseEvent(
                    tool_name="close_step",
                    tool_input=json.dumps({"step_id": "s2", "reason": "done"}),
                ),
                ToolResultEvent(output="closed", is_error=False),
                ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_all_closed())
        output = _FakeOutput()

        result = await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
        )

        assert result.steps_closed_this_session == ["s1", "s2"]

    @pytest.mark.asyncio
    async def test_ignores_non_close_step_tools(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                ToolUseEvent(tool_name="Read", tool_input="/some/file"),
                ToolResultEvent(output="ok", is_error=False),
                ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_all_closed())
        output = _FakeOutput()

        result = await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
        )

        assert result.steps_closed_this_session == []

    @pytest.mark.asyncio
    async def test_handles_malformed_close_step_input(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                ToolUseEvent(tool_name="close_step", tool_input="not json"),
                ToolResultEvent(output="err", is_error=True),
                ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_all_closed())
        output = _FakeOutput()

        result = await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
        )

        assert result.steps_closed_this_session == []

    @pytest.mark.asyncio
    async def test_handles_close_step_missing_step_id(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                ToolUseEvent(
                    tool_name="close_step",
                    tool_input=json.dumps({"reason": "done"}),
                ),
                ToolResultEvent(output="err", is_error=True),
                ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_all_closed())
        output = _FakeOutput()

        result = await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
        )

        assert result.steps_closed_this_session == []


# ===========================================================================
# run_agent — token usage accumulation
# ===========================================================================


class TestRunAgentTokenUsage:
    @pytest.mark.asyncio
    async def test_accumulates_usage_events(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                UsageEvent(
                    input_tokens=100,
                    output_tokens=50,
                    cache_read_tokens=10,
                    cache_write_tokens=5,
                ),
                UsageEvent(
                    input_tokens=200,
                    output_tokens=100,
                    cache_read_tokens=20,
                    cache_write_tokens=10,
                ),
                ResultEvent(duration_seconds=1.0, cost_usd=0.5, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_all_closed())
        output = _FakeOutput()

        result = await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
        )

        assert result.token_usage.input_tokens == 300
        assert result.token_usage.output_tokens == 150
        assert result.token_usage.cache_read_tokens == 30
        assert result.token_usage.cache_write_tokens == 15

    @pytest.mark.asyncio
    async def test_cost_from_result_event(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                ResultEvent(duration_seconds=5.0, cost_usd=1.23, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_all_closed())
        output = _FakeOutput()

        result = await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
        )

        assert result.token_usage.cost_usd == pytest.approx(1.23)

    @pytest.mark.asyncio
    async def test_zero_usage_when_no_events(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_all_closed())
        output = _FakeOutput()

        result = await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
        )

        assert result.token_usage.input_tokens == 0
        assert result.token_usage.output_tokens == 0


# ===========================================================================
# run_agent — molecule hydration
# ===========================================================================


class TestRunAgentMoleculeHydration:
    @pytest.mark.asyncio
    async def test_calls_get_molecule_with_steps(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_all_closed("mol-abc"))
        output = _FakeOutput()

        await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-abc",
            worktree_path=tmp_path,
        )

        assert beads.get_molecule_calls == ["mol-abc"]

    @pytest.mark.asyncio
    async def test_returns_hydrated_molecule(self, tmp_path: Path) -> None:
        mol = _mol_all_closed("mol-abc")
        backend = _FakeBackend(
            events=[
                ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=mol)
        output = _FakeOutput()

        result = await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-abc",
            worktree_path=tmp_path,
        )

        assert result.molecule is mol


# ===========================================================================
# run_agent — on_agent_exited callback
# ===========================================================================


class TestRunAgentExitCallback:
    @pytest.mark.asyncio
    async def test_calls_on_agent_exited(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                ResultEvent(duration_seconds=3.5, cost_usd=0.1, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_all_closed())
        output = _FakeOutput()

        await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
        )

        assert len(output.agent_exited_calls) == 1
        call = output.agent_exited_calls[0]
        assert call["duration"] == pytest.approx(3.5)
        assert call["exit_code"] == 0
        assert call["steps_closed"] == 2
        assert call["steps_total"] == 2

    @pytest.mark.asyncio
    async def test_exit_code_1_on_failure(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=False),
            ]
        )
        beads = _FakeBeads(molecule=_mol_steps_remaining())
        output = _FakeOutput()

        result = await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
        )

        assert result.exit_code == 1
        assert output.agent_exited_calls[0]["exit_code"] == 1

    @pytest.mark.asyncio
    async def test_step_counts_in_exit_callback(self, tmp_path: Path) -> None:
        mol = _mol_steps_remaining()  # 1 closed, 1 open
        backend = _FakeBackend(
            events=[
                ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=mol)
        output = _FakeOutput()

        await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
        )

        call = output.agent_exited_calls[0]
        assert call["steps_closed"] == 1
        assert call["steps_total"] == 2


# ===========================================================================
# run_agent — exit diagnosis dispatch
# ===========================================================================


class TestRunAgentDiagnosisCompletion:
    """All steps closed, exit 0, no SIGUSR1 → Completion."""

    @pytest.mark.asyncio
    async def test_completion_diagnosis(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_all_closed())
        output = _FakeOutput()

        result = await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
        )

        assert result.diagnosis is ExitDiagnosis.COMPLETION


class TestRunAgentDiagnosisHandoff:
    """SIGUSR1 received + steps remaining → Handoff."""

    @pytest.mark.asyncio
    async def test_handoff_diagnosis(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_steps_remaining())
        output = _FakeOutput()

        result = await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
            sigusr1_received=True,
        )

        assert result.diagnosis is ExitDiagnosis.HANDOFF


class TestRunAgentDiagnosisBlocked:
    """Steps blocked/deferred → Blocked."""

    @pytest.mark.asyncio
    async def test_blocked_step_diagnosis(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_blocked())
        output = _FakeOutput()

        result = await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
        )

        assert result.diagnosis is ExitDiagnosis.BLOCKED

    @pytest.mark.asyncio
    async def test_failure_keyword_diagnosis(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_failure_keywords())
        output = _FakeOutput()

        result = await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
        )

        assert result.diagnosis is ExitDiagnosis.BLOCKED


class TestRunAgentDiagnosisTimeout:
    """Timeout flag set → Timeout."""

    @pytest.mark.asyncio
    async def test_timeout_diagnosis(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_steps_remaining())
        output = _FakeOutput()

        result = await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
            timeout_flag=True,
        )

        assert result.diagnosis is ExitDiagnosis.TIMEOUT


class TestRunAgentDiagnosisCrash:
    """Non-zero exit code → Crash."""

    @pytest.mark.asyncio
    async def test_crash_diagnosis(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=False),
            ]
        )
        beads = _FakeBeads(molecule=_mol_steps_remaining())
        output = _FakeOutput()

        result = await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
        )

        assert result.diagnosis is ExitDiagnosis.CRASH


class TestRunAgentDiagnosisUnexpectedExit:
    """Exit 0 + steps remaining + no SIGUSR1 + no blocked → UnexpectedExit."""

    @pytest.mark.asyncio
    async def test_unexpected_exit_diagnosis(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_steps_remaining())
        output = _FakeOutput()

        result = await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
        )

        assert result.diagnosis is ExitDiagnosis.UNEXPECTED_EXIT


# ===========================================================================
# run_agent — duration fallback
# ===========================================================================


class TestRunAgentDuration:
    @pytest.mark.asyncio
    async def test_uses_result_event_duration(self, tmp_path: Path) -> None:
        backend = _FakeBackend(
            events=[
                ResultEvent(duration_seconds=42.5, cost_usd=0.0, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_all_closed())
        output = _FakeOutput()

        result = await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
        )

        assert result.duration_seconds == pytest.approx(42.5)

    @pytest.mark.asyncio
    async def test_fallback_to_wall_clock_when_no_duration(
        self, tmp_path: Path
    ) -> None:
        """When ResultEvent has duration_seconds=0.0, uses wall clock."""
        backend = _FakeBackend(
            events=[
                TextEvent(text="working"),
                ResultEvent(duration_seconds=0.0, cost_usd=0.0, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_all_closed())
        output = _FakeOutput()

        result = await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
        )

        # Wall clock time should be > 0 (even if very small)
        assert result.duration_seconds > 0.0


# ===========================================================================
# run_agent — diagnosis priority (SIGUSR1 beats timeout, etc.)
# ===========================================================================


class TestRunAgentDiagnosisPriority:
    @pytest.mark.asyncio
    async def test_timeout_beats_crash(self, tmp_path: Path) -> None:
        """Timeout flag takes priority over non-zero exit."""
        backend = _FakeBackend(
            events=[
                ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=False),
            ]
        )
        beads = _FakeBeads(molecule=_mol_steps_remaining())
        output = _FakeOutput()

        result = await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
            timeout_flag=True,
        )

        assert result.diagnosis is ExitDiagnosis.TIMEOUT

    @pytest.mark.asyncio
    async def test_handoff_beats_timeout(self, tmp_path: Path) -> None:
        """SIGUSR1 + steps remaining takes priority over timeout."""
        backend = _FakeBackend(
            events=[
                ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True),
            ]
        )
        beads = _FakeBeads(molecule=_mol_steps_remaining())
        output = _FakeOutput()

        result = await run_agent(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
            sigusr1_received=True,
            timeout_flag=True,
        )

        assert result.diagnosis is ExitDiagnosis.HANDOFF


# ---------------------------------------------------------------------------
# Fakes for handle_handoff tests
# ---------------------------------------------------------------------------


class _FakeBackendMulti:
    """Fake BackendProtocol that yields different events per invocation.

    Each call to ``launch()`` pops the next event list from the queue.
    The last event list is reused when exhausted.

    If *signal_state* is provided and *set_sigusr1_on_launches* lists
    launch indices (1-based), the SIGUSR1 flag is set during those launches.
    """

    def __init__(
        self,
        event_sequences: list[list[Event]],
        signal_state: SignalState | None = None,
        set_sigusr1_on_launches: list[int] | None = None,
    ) -> None:
        self._sequences = list(event_sequences)
        self._signal_state = signal_state
        self._set_sigusr1_on = set(set_sigusr1_on_launches or [])
        self.launch_count: int = 0
        self.kill_count: int = 0
        self.log_paths: list[Path | None] = []

    @property
    def last_return_code(self) -> int | None:
        return 0

    @property
    def last_stderr(self) -> str:
        return ""

    async def launch(
        self,
        prompt: str,
        worktree_path: Path,
        env: dict[str, str] | None = None,
        extra_args: list[str] | None = None,
        log_path: Path | None = None,
    ) -> AsyncIterator[Event]:
        self.launch_count += 1
        self.log_paths.append(log_path)
        if self._signal_state and self.launch_count in self._set_sigusr1_on:
            self._signal_state.sigusr1_received = True
        if len(self._sequences) > 1:
            events = self._sequences.pop(0)
        else:
            events = self._sequences[0]
        for event in events:
            yield event

    def kill(self) -> None:
        self.kill_count += 1


# ===========================================================================
# SignalState
# ===========================================================================


class TestSignalState:
    def test_default_flags_are_false(self) -> None:
        state = SignalState()
        assert state.sigusr1_received is False
        assert state.shutdown_requested is False

    def test_sigusr1_flag_is_mutable(self) -> None:
        state = SignalState()
        state.sigusr1_received = True
        assert state.sigusr1_received is True

    def test_shutdown_flag_is_mutable(self) -> None:
        state = SignalState()
        state.shutdown_requested = True
        assert state.shutdown_requested is True

    def test_flags_are_independent(self) -> None:
        state = SignalState()
        state.sigusr1_received = True
        assert state.shutdown_requested is False

    def test_can_reset_flags(self) -> None:
        state = SignalState()
        state.sigusr1_received = True
        state.sigusr1_received = False
        assert state.sigusr1_received is False


# ===========================================================================
# handle_handoff — no handoff (pass-through)
# ===========================================================================


class TestHandleHandoffPassThrough:
    @pytest.mark.asyncio
    async def test_returns_result_on_completion(self, tmp_path: Path) -> None:
        """When diagnosis is Completion, returns immediately (no handoff)."""
        backend = _FakeBackendMulti(
            event_sequences=[
                [ResultEvent(duration_seconds=1.0, cost_usd=0.01, is_success=True)],
            ]
        )
        beads = _FakeBeads(molecule=_mol_all_closed())
        output = _FakeOutput()
        state = SignalState()

        result = await handle_handoff(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
            signal_state=state,
            base_log_dir=tmp_path / "logs",
        )

        assert result.diagnosis is ExitDiagnosis.COMPLETION
        assert backend.launch_count == 1
        assert backend.kill_count == 0

    @pytest.mark.asyncio
    async def test_returns_result_on_crash(self, tmp_path: Path) -> None:
        """When diagnosis is Crash, returns immediately."""
        backend = _FakeBackendMulti(
            event_sequences=[
                [ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=False)],
            ]
        )
        beads = _FakeBeads(molecule=_mol_steps_remaining())
        output = _FakeOutput()
        state = SignalState()

        result = await handle_handoff(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
            signal_state=state,
            base_log_dir=tmp_path / "logs",
        )

        assert result.diagnosis is ExitDiagnosis.CRASH
        assert backend.launch_count == 1

    @pytest.mark.asyncio
    async def test_returns_result_on_blocked(self, tmp_path: Path) -> None:
        """When diagnosis is Blocked, returns immediately."""
        backend = _FakeBackendMulti(
            event_sequences=[
                [ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True)],
            ]
        )
        beads = _FakeBeads(molecule=_mol_blocked())
        output = _FakeOutput()
        state = SignalState()

        result = await handle_handoff(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
            signal_state=state,
            base_log_dir=tmp_path / "logs",
        )

        assert result.diagnosis is ExitDiagnosis.BLOCKED
        assert backend.launch_count == 1

    @pytest.mark.asyncio
    async def test_returns_result_on_unexpected_exit(self, tmp_path: Path) -> None:
        backend = _FakeBackendMulti(
            event_sequences=[
                [ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True)],
            ]
        )
        beads = _FakeBeads(molecule=_mol_steps_remaining())
        output = _FakeOutput()
        state = SignalState()

        result = await handle_handoff(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
            signal_state=state,
            base_log_dir=tmp_path / "logs",
        )

        assert result.diagnosis is ExitDiagnosis.UNEXPECTED_EXIT
        assert backend.launch_count == 1


# ===========================================================================
# handle_handoff — single handoff
# ===========================================================================


class TestHandleHandoffSingle:
    @pytest.mark.asyncio
    async def test_handoff_relaunches_agent(self, tmp_path: Path) -> None:
        """On HANDOFF diagnosis, kills agent and relaunches."""
        # First invocation: steps remaining + SIGUSR1 → Handoff
        # Second invocation: all closed → Completion
        backend = _FakeBackendMulti(
            event_sequences=[
                [ResultEvent(duration_seconds=1.0, cost_usd=0.01, is_success=True)],
                [ResultEvent(duration_seconds=2.0, cost_usd=0.02, is_success=True)],
            ]
        )
        beads_mols = [_mol_steps_remaining(), _mol_all_closed()]
        beads = _FakeBeads(molecule=_mol_steps_remaining())
        # Override get_molecule_with_steps to return different molecules
        call_count = [0]

        async def _multi_get(mol_root_id: str) -> Molecule:
            idx = min(call_count[0], len(beads_mols) - 1)
            call_count[0] += 1
            return beads_mols[idx]

        beads.get_molecule_with_steps = _multi_get  # type: ignore[method-assign]

        output = _FakeOutput()
        state = SignalState()
        state.sigusr1_received = True

        result = await handle_handoff(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
            signal_state=state,
            base_log_dir=tmp_path / "logs",
        )

        assert result.diagnosis is ExitDiagnosis.COMPLETION
        assert backend.launch_count == 2
        assert backend.kill_count == 1

    @pytest.mark.asyncio
    async def test_handoff_calls_on_handoff(self, tmp_path: Path) -> None:
        """On handoff, output.on_handoff() is called."""
        backend = _FakeBackendMulti(
            event_sequences=[
                [ResultEvent(duration_seconds=5.0, cost_usd=0.1, is_success=True)],
                [ResultEvent(duration_seconds=2.0, cost_usd=0.0, is_success=True)],
            ]
        )
        beads_mols = [_mol_steps_remaining(), _mol_all_closed()]
        beads = _FakeBeads()
        call_count = [0]

        async def _multi_get(mol_root_id: str) -> Molecule:
            idx = min(call_count[0], len(beads_mols) - 1)
            call_count[0] += 1
            return beads_mols[idx]

        beads.get_molecule_with_steps = _multi_get  # type: ignore[method-assign]

        output = _FakeOutput()
        state = SignalState()
        state.sigusr1_received = True

        await handle_handoff(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
            signal_state=state,
            base_log_dir=tmp_path / "logs",
        )

        assert len(output.handoff_calls) == 1
        call = output.handoff_calls[0]
        assert call["steps_closed"] == 1
        assert call["steps_remaining"] == 1

    @pytest.mark.asyncio
    async def test_handoff_resets_sigusr1_flag(self, tmp_path: Path) -> None:
        """After handoff, SIGUSR1 flag is reset."""
        backend = _FakeBackendMulti(
            event_sequences=[
                [ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True)],
                [ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True)],
            ]
        )
        beads_mols = [_mol_steps_remaining(), _mol_all_closed()]
        beads = _FakeBeads()
        call_count = [0]

        async def _multi_get(mol_root_id: str) -> Molecule:
            idx = min(call_count[0], len(beads_mols) - 1)
            call_count[0] += 1
            return beads_mols[idx]

        beads.get_molecule_with_steps = _multi_get  # type: ignore[method-assign]

        output = _FakeOutput()
        state = SignalState()
        state.sigusr1_received = True

        await handle_handoff(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
            signal_state=state,
            base_log_dir=tmp_path / "logs",
        )

        # After handoff loop completes, flag should be False
        assert state.sigusr1_received is False

    @pytest.mark.asyncio
    async def test_handoff_calls_on_new_session(self, tmp_path: Path) -> None:
        """On handoff, the on_new_session callback is invoked."""
        backend = _FakeBackendMulti(
            event_sequences=[
                [ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True)],
                [ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True)],
            ]
        )
        beads_mols = [_mol_steps_remaining(), _mol_all_closed()]
        beads = _FakeBeads()
        call_count = [0]

        async def _multi_get(mol_root_id: str) -> Molecule:
            idx = min(call_count[0], len(beads_mols) - 1)
            call_count[0] += 1
            return beads_mols[idx]

        beads.get_molecule_with_steps = _multi_get  # type: ignore[method-assign]

        output = _FakeOutput()
        state = SignalState()
        state.sigusr1_received = True
        session_calls: list[bool] = []

        await handle_handoff(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
            signal_state=state,
            base_log_dir=tmp_path / "logs",
            on_new_session=lambda: session_calls.append(True),
        )

        assert len(session_calls) == 1

    @pytest.mark.asyncio
    async def test_handoff_creates_new_log_path(self, tmp_path: Path) -> None:
        """Each handoff passes a new log_path to the backend."""
        log_base = tmp_path / "logs"
        log_base.mkdir()
        backend = _FakeBackendMulti(
            event_sequences=[
                [ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True)],
                [ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True)],
            ]
        )
        beads_mols = [_mol_steps_remaining(), _mol_all_closed()]
        beads = _FakeBeads()
        call_count = [0]

        async def _multi_get(mol_root_id: str) -> Molecule:
            idx = min(call_count[0], len(beads_mols) - 1)
            call_count[0] += 1
            return beads_mols[idx]

        beads.get_molecule_with_steps = _multi_get  # type: ignore[method-assign]

        output = _FakeOutput()
        state = SignalState()
        state.sigusr1_received = True

        from choochoo.logging import session_log_path

        initial_log = session_log_path(log_base, "mol-1")

        await handle_handoff(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
            signal_state=state,
            base_log_dir=log_base,
            log_path=initial_log,
        )

        # Backend received two different log paths (initial + handoff)
        assert len(backend.log_paths) == 2
        assert backend.log_paths[0] == initial_log
        assert backend.log_paths[1] != initial_log
        assert backend.log_paths[1] is not None
        assert backend.log_paths[1].suffix == ".ndjson"


# ===========================================================================
# handle_handoff — multiple handoffs
# ===========================================================================


class TestHandleHandoffMultiple:
    @pytest.mark.asyncio
    async def test_two_handoffs_then_completion(self, tmp_path: Path) -> None:
        """Unlimited handoffs: two handoffs then completion."""
        state = SignalState()
        backend = _FakeBackendMulti(
            event_sequences=[
                [ResultEvent(duration_seconds=1.0, cost_usd=0.01, is_success=True)],
                [ResultEvent(duration_seconds=2.0, cost_usd=0.02, is_success=True)],
                [ResultEvent(duration_seconds=3.0, cost_usd=0.03, is_success=True)],
            ],
            signal_state=state,
            set_sigusr1_on_launches=[1, 2],
        )
        # Three molecules: first two with steps remaining, last all closed
        beads_mols = [
            _mol_steps_remaining(),
            _mol_steps_remaining(),
            _mol_all_closed(),
        ]
        beads = _FakeBeads()
        call_count = [0]

        async def _multi_get(mol_root_id: str) -> Molecule:
            idx = min(call_count[0], len(beads_mols) - 1)
            call_count[0] += 1
            return beads_mols[idx]

        beads.get_molecule_with_steps = _multi_get  # type: ignore[method-assign]

        output = _FakeOutput()

        result = await handle_handoff(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
            signal_state=state,
            base_log_dir=tmp_path / "logs",
        )

        assert result.diagnosis is ExitDiagnosis.COMPLETION
        assert backend.launch_count == 3
        assert backend.kill_count == 2
        assert len(output.handoff_calls) == 2


# ===========================================================================
# handle_handoff — no Inspector on handoff
# ===========================================================================


class TestHandleHandoffNoInspector:
    @pytest.mark.asyncio
    async def test_handoff_does_not_call_inspector(self, tmp_path: Path) -> None:
        """Handoff path does NOT invoke Inspector (no on_inspector_result call)."""
        backend = _FakeBackendMulti(
            event_sequences=[
                [ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True)],
                [ResultEvent(duration_seconds=1.0, cost_usd=0.0, is_success=True)],
            ]
        )
        beads_mols = [_mol_steps_remaining(), _mol_all_closed()]
        beads = _FakeBeads()
        call_count = [0]

        async def _multi_get(mol_root_id: str) -> Molecule:
            idx = min(call_count[0], len(beads_mols) - 1)
            call_count[0] += 1
            return beads_mols[idx]

        beads.get_molecule_with_steps = _multi_get  # type: ignore[method-assign]

        output = _FakeOutput()
        state = SignalState()
        state.sigusr1_received = True

        # Track inspector calls via a flag
        inspector_called = [False]
        original_on_inspector = output.on_inspector_result

        def _track_inspector(result: Any) -> None:
            inspector_called[0] = True
            original_on_inspector(result)

        output.on_inspector_result = _track_inspector  # type: ignore[method-assign]

        await handle_handoff(
            backend=backend,
            beads=beads,
            output=output,
            mol_id="mol-1",
            worktree_path=tmp_path,
            signal_state=state,
            base_log_dir=tmp_path / "logs",
        )

        assert inspector_called[0] is False
