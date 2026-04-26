"""E2E Path 8 — Rebase/Merge Conflict (Refinery Rejects).

Pour a molecule, the mock agent closes all steps.  Before the Refinery
runs, the ``post_complete_script`` commits conflicting changes to both
the worktree branch and the feature branch (main).  The Refinery's
trivial rebase fails because the same file was modified on both branches.

Asserts:

(a) **Inspector passes** — verification commands succeed.
(b) **Refinery fails** — rebase conflict (conflicting changes).
(c) **Compound stops FATAL** — runner exits non-zero.
(d) **Worktree LEFT in place** — preserved for manual resolution.
(e) **Molecule stays in_progress** — NOT tombstoned.
(f) **Runner exits non-zero** — ``ChooChooError`` raised.
(g) **1 NDJSON log file** — only one agent session.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.conftest import (
    RunResult,
    assert_bead_status,
    assert_log_file_count,
    assert_worktree_exists,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _run_merge_conflict_scenario(
    e2e_dir: Path,
    pour_molecule: object,
    run_choochoo: object,
    title: str,
) -> tuple[str, RunResult]:
    """Pour a molecule and run the merge-conflict scenario.

    The mock agent closes all steps (so Inspector passes), then the
    ``post_complete_script`` commits to the feature branch in the main
    repo, making ``git merge --ff-only`` impossible.

    Returns (mol_id, result).
    """
    mol_id: str = pour_molecule(  # type: ignore[operator]
        title=title,
        description="Test merge conflict path.",
    )

    # The post_complete_script simulates a user committing to the feature
    # branch (main) while the agent was working.  Both branches modify the
    # SAME file with different content so the rebase hits a real conflict.
    #
    # The mock agent doesn't create git commits, so the script must create
    # commits on BOTH branches.  The script runs with cwd = repo root.
    #
    # IMPORTANT: Use ``--no-verify`` to skip bd's pre-commit hook which
    # would otherwise ``git add .beads/issues.jsonl`` and corrupt the
    # beads database.
    post_script = (
        # Step 1: commit to the worktree branch (simulate agent work)
        "cd .choochoo/worktrees/{mol_id} && "
        "git config user.email test@agent.dev && "
        "git config user.name AgentBot && "
        "echo agent-version > shared-file.txt && "
        "git add shared-file.txt && "
        "git commit --no-verify -m 'agent work' -- shared-file.txt && "
        # Step 2: commit CONFLICTING change to main branch
        "cd ../../.. && "
        "git config user.email test@conflict.dev && "
        "git config user.name ConflictBot && "
        "echo user-version > shared-file.txt && "
        "git add shared-file.txt && "
        "git commit --no-verify -m 'simulate concurrent commit' "
        "-- shared-file.txt"
    ).format(mol_id=mol_id)

    result: RunResult = run_choochoo(  # type: ignore[operator]
        mock_config={
            "scenarios": [
                {
                    "auto_close_steps": True,
                    "exit_code": 0,
                    "post_complete_script": post_script,
                },
            ],
        },
    )
    return mol_id, result


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.mock_only
class TestPath8MergeConflictRefineryRejects:
    """E2E: agent closes all steps → Inspector passes → Refinery merge fails."""

    def test_merge_conflict_exit_code_nonzero(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Runner exits non-zero when ff-only merge fails."""
        _mol_id, result = _run_merge_conflict_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Merge conflict exit code"
        )
        assert result.exit_code != 0, (
            f"Expected non-zero exit code, got {result.exit_code}\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )

    def test_molecule_not_tombstoned(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After merge conflict, molecule stays in_progress (NOT tombstoned)."""
        mol_id, result = _run_merge_conflict_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Merge conflict not tombstoned"
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_bead_status(e2e_dir, mol_id, "in_progress")

    def test_worktree_preserved(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After merge conflict, worktree is LEFT in place for manual resolution."""
        mol_id, result = _run_merge_conflict_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Merge conflict worktree"
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        wt_path = e2e_dir / ".choochoo" / "worktrees" / mol_id
        assert_worktree_exists(e2e_dir, wt_path)

    def test_inspector_passes_before_refinery_fails(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Inspector verification passes; refinery merge then fails.

        The runner output should contain both an inspector pass indicator
        and a merge conflict/failure indicator.
        """
        _mol_id, result = _run_merge_conflict_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Merge conflict inspector"
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = (result.stdout + result.stderr).lower()
        # Inspector passed (before refinery)
        has_pass = "pass" in combined or "passed" in combined
        # Refinery failed (merge conflict)
        has_conflict = (
            "merge" in combined
            or "conflict" in combined
            or "fast-forward" in combined
            or "ff" in combined
        )
        assert has_pass, (
            f"Expected inspector pass indicator in output\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert has_conflict, (
            f"Expected merge conflict indicator in output\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_compound_stops_fatal(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Compound stops after merge conflict — failure indicator in output."""
        _mol_id, result = _run_merge_conflict_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Merge conflict compound stops"
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = (result.stdout + result.stderr).lower()
        assert "fail" in combined or "error" in combined or "fatal" in combined, (
            f"Expected failure/error indicator in output\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_one_log_file_created(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Exactly 1 NDJSON log file is created (one agent session, no retry)."""
        mol_id, result = _run_merge_conflict_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Merge conflict log files"
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_log_file_count(e2e_dir, mol_id, 1)

    def test_only_one_agent_session(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Only one agent session runs — no retry after merge conflict.

        The agent starts once, inspector passes, refinery fails.  No
        second agent launch.
        """
        _mol_id, result = _run_merge_conflict_scenario(
            e2e_dir, pour_molecule, run_choochoo, "Merge conflict one session"
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = (result.stdout + result.stderr).lower()
        agent_starts = combined.count("agent started")
        assert agent_starts == 1, (
            f"Expected exactly 1 agent start, found {agent_starts}\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_downstream_molecule_stays_blocked(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """In a multi-molecule compound, the downstream molecule stays open
        when the first molecule hits a merge conflict.
        """
        mol_ids: list[str] = pour_compound(  # type: ignore[operator]
            molecules=[
                {
                    "title": "Merge conflict upstream",
                    "description": "First molecule — will hit merge conflict.",
                },
                {
                    "title": "Downstream blocked",
                    "description": "Second molecule — should stay blocked.",
                },
            ],
        )
        assert len(mol_ids) == 2

        first_mol = mol_ids[0]
        post_script = (
            # Commit to worktree branch (simulate agent work)
            f"cd .choochoo/worktrees/{first_mol} && "
            "git config user.email test@agent.dev && "
            "git config user.name AgentBot && "
            "echo agent-version > shared-file.txt && "
            "git add shared-file.txt && "
            "git commit --no-verify -m 'agent work' -- shared-file.txt && "
            # Commit CONFLICTING change to main branch
            "cd ../../.. && "
            "git config user.email test@conflict.dev && "
            "git config user.name ConflictBot && "
            "echo user-version > shared-file.txt && "
            "git add shared-file.txt && "
            "git commit --no-verify -m 'simulate concurrent commit' "
            "-- shared-file.txt"
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {
                        "auto_close_steps": True,
                        "exit_code": 0,
                        "post_complete_script": post_script,
                    },
                ],
            },
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        # Downstream molecule stays open (never claimed)
        assert_bead_status(e2e_dir, mol_ids[1], "open")


# ---------------------------------------------------------------------------
# Real-backend tests
# ---------------------------------------------------------------------------


def _write_verification_config(e2e_dir: Path, checks: list[str]) -> None:
    """Write a `.choochoo/config.toml` with verification checks."""
    config_dir = e2e_dir / ".choochoo"
    config_dir.mkdir(parents=True, exist_ok=True)
    lines = ["[verification]", "checks = ["]
    for check in checks:
        lines.append(f'    "{check}",')
    lines.append("]")
    (config_dir / "config.toml").write_text("\n".join(lines) + "\n")


_REAL_TASK_DESCRIPTION = (
    "Create a file called `done.txt` with the content 'hello'. "
    "Commit it: `echo hello > done.txt && git add done.txt && "
    "git commit --no-verify -m 'add done.txt'`. "
    "Then close ALL open steps using `bd close <step-id> --reason done "
    "`for each step. "
    "Check open steps with `bd show <mol-id> --json`."
)


@pytest.mark.real_backend
class TestPath8RealBackendMergeConflict:
    """E2E Path 8 with a real agent backend — merge conflict.

    Real agent creates done.txt and closes steps.  A verification script
    commits a conflicting file to main before returning exit 0.  Inspector
    passes but Refinery's ff-only merge fails because branches have
    diverged.
    """

    def test_merge_conflict_exit_code_nonzero(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Runner exits non-zero when ff-only merge fails."""
        pour_molecule(  # type: ignore[operator]
            title="Real merge conflict",
            description=_REAL_TASK_DESCRIPTION,
        )

        # Verification script: creates a conflicting commit on main,
        # then exits 0 (verification passes, but merge will fail).
        # The script runs with cwd = worktree.
        # ../../../ goes from .choochoo/worktrees/<mol_id>/ to the repo root.
        conflict_check = (
            "cd ../../../ && "
            "git config user.email test@conflict.dev && "
            "git config user.name ConflictBot && "
            "echo conflict-content > done.txt && "
            "git add done.txt && "
            "git commit --no-verify -m 'concurrent commit creating conflict' "
            "-- done.txt && "
            "exit 0"
        )
        _write_verification_config(e2e_dir, [conflict_check])

        result: RunResult = run_choochoo()  # type: ignore[operator]
        assert result.exit_code != 0, (
            f"Expected non-zero exit code, got {result.exit_code}\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )

    def test_molecule_not_tombstoned(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After merge conflict, molecule stays in_progress."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Real merge not tombstoned",
            description=_REAL_TASK_DESCRIPTION,
        )
        conflict_check = (
            "cd ../../../ && "
            "git config user.email test@conflict.dev && "
            "git config user.name ConflictBot && "
            "echo conflict-content > done.txt && "
            "git add done.txt && "
            "git commit --no-verify -m 'concurrent commit' -- done.txt && "
            "exit 0"
        )
        _write_verification_config(e2e_dir, [conflict_check])

        result: RunResult = run_choochoo()  # type: ignore[operator]
        assert result.exit_code != 0
        assert_bead_status(e2e_dir, mol_id, "in_progress")

    def test_worktree_preserved(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After merge conflict, worktree is LEFT in place."""
        mol_id: str = pour_molecule(  # type: ignore[operator]
            title="Real merge worktree",
            description=_REAL_TASK_DESCRIPTION,
        )
        conflict_check = (
            "cd ../../../ && "
            "git config user.email test@conflict.dev && "
            "git config user.name ConflictBot && "
            "echo conflict-content > done.txt && "
            "git add done.txt && "
            "git commit --no-verify -m 'concurrent commit' -- done.txt && "
            "exit 0"
        )
        _write_verification_config(e2e_dir, [conflict_check])

        result: RunResult = run_choochoo()  # type: ignore[operator]
        assert result.exit_code != 0
        wt_path = e2e_dir / ".choochoo" / "worktrees" / mol_id
        assert_worktree_exists(e2e_dir, wt_path)
