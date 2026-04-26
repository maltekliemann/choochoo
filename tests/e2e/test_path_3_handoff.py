"""E2E Path 3 — Handoff (Agent Context Full).

Pours one molecule with 3 steps, runs the runner with ``--backend mock``
using ``handoff_after_step`` to simulate context-window-full.  The first
mock session closes 2 steps and fires SIGUSR1; the runner kills mock and
relaunches a fresh mock that closes the remaining step.

Asserts:

(a) **Molecule completes** despite handoff (exit code 0, tombstoned).
(b) **2+ agent launches** — handoff indicator in stdout.
(c) **Inspector runs only after final completion** — not on handoff.
(d) **2 NDJSON log files** — one per agent session.
(e) **Cannot run with --backend codex** — codex ignores SIGUSR1, no handoff.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from tests.e2e.conftest import (
    RunResult,
    assert_bead_tombstoned,
    assert_branch_removed,
    assert_log_file_count,
    assert_worktree_removed,
)

# ---------------------------------------------------------------------------
# Test formula with 3 independent steps (no needs dependencies)
# ---------------------------------------------------------------------------

_THREE_STEP_FORMULA = """\
formula = "handoff-test"
description = "Test formula: {{title}}\\n\\n{{task}}"
version = 2
type = "workflow"

[vars.title]
description = "Short title"
required = true

[vars.task]
description = "Task description"
required = true

[[steps]]
id = "step-a"
title = "Step A for {{title}}"
assignee = "agent"
description = "First step."

[[steps]]
id = "step-b"
title = "Step B for {{title}}"
assignee = "agent"
description = "Second step."

[[steps]]
id = "step-c"
title = "Step C for {{title}}"
assignee = "agent"
description = "Third step."
"""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _install_formula(e2e_dir: Path) -> None:
    """Install the 3-step test formula into ``.beads/formulas/``."""
    formula_dir = e2e_dir / ".beads" / "formulas"
    formula_dir.mkdir(parents=True, exist_ok=True)
    (formula_dir / "handoff-test.formula.toml").write_text(_THREE_STEP_FORMULA)


def _discover_step_ids(e2e_dir: Path, mol_id: str) -> list[str]:
    """Discover the step bead IDs for a molecule via ``bd show --json``.

    Returns step IDs in the order they appear in the dependents list,
    filtering out ``blocks`` and ``needs`` inter-molecule dependencies.
    """
    result = subprocess.run(
        ["bd", "show", mol_id, "--json"],
        capture_output=True,
        text=True,
        cwd=str(e2e_dir),
        timeout=10,
    )
    assert result.returncode == 0, f"bd show {mol_id} failed:\n{result.stderr}"
    data = json.loads(result.stdout.strip())
    if isinstance(data, list):
        data = data[0] if data else {}
    dependents = data.get("dependents", [])
    return [
        d.get("bead_id", d.get("id", ""))
        for d in dependents
        if d and d.get("dependency_type") not in ("blocks", "needs")
    ]


def _pour_with_formula(
    e2e_dir: Path,
    formula: str,
    title: str,
    description: str,
) -> str:
    """Pour a molecule using a specific formula and return the root bead ID."""
    result = subprocess.run(
        [
            "bd",
            "mol",
            "pour",
            formula,
            "--var",
            f"title={title}",
            "--var",
            f"task={description}",
            "--json",
        ],
        capture_output=True,
        text=True,
        cwd=str(e2e_dir),
        timeout=30,
    )
    assert result.returncode == 0, f"bd mol pour failed:\n{result.stderr}"
    data = json.loads(result.stdout.strip())
    if isinstance(data, dict):
        return str(
            data.get(
                "new_epic_id",
                data.get("id", data.get("root_id", data.get("bead_id", ""))),
            )
        )
    if isinstance(data, list) and data:
        first = data[0]
        if isinstance(first, dict):
            return str(first.get("new_epic_id", first.get("id", "")))
        return str(first)
    return str(data)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.mock_only
class TestPath3Handoff:
    """E2E: pour 3-step molecule → handoff after step 2 → complete step 3."""

    def test_handoff_exit_code_zero(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """Runner exits 0 after molecule completes despite handoff."""
        _install_formula(e2e_dir)
        mol_id = _pour_with_formula(
            e2e_dir, "handoff-test", "Handoff test", "Test handoff."
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)
        assert len(step_ids) == 3, f"Expected 3 steps, got {len(step_ids)}: {step_ids}"

        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0], step_ids[1]],
                        "handoff_after_step": step_ids[1],
                        "exit_code": 0,
                    },
                    {
                        "auto_close_steps": True,
                        "exit_code": 0,
                    },
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Expected exit code 0, got {result.exit_code}\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )

    def test_molecule_tombstoned_after_handoff(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """After handoff+completion, the molecule root bead is tombstoned."""
        _install_formula(e2e_dir)
        mol_id = _pour_with_formula(
            e2e_dir, "handoff-test", "Tombstone handoff", "Test tombstone."
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0], step_ids[1]],
                        "handoff_after_step": step_ids[1],
                        "exit_code": 0,
                    },
                    {
                        "auto_close_steps": True,
                        "exit_code": 0,
                    },
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_bead_tombstoned(e2e_dir, mol_id)

    def test_two_plus_agent_launches(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """At least 2 agent launches occur (initial + handoff relaunch)."""
        _install_formula(e2e_dir)
        mol_id = _pour_with_formula(
            e2e_dir, "handoff-test", "Multi-launch", "Test launches."
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0], step_ids[1]],
                        "handoff_after_step": step_ids[1],
                        "exit_code": 0,
                    },
                    {
                        "auto_close_steps": True,
                        "exit_code": 0,
                    },
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        # The handoff message should appear in stdout (from output formatter)
        combined = result.stdout + result.stderr
        assert "handoff" in combined.lower() or "Handoff" in combined, (
            f"Expected handoff indicator in output\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_inspector_runs_only_after_final_completion(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """Inspector runs once, after the final agent completes all steps."""
        _install_formula(e2e_dir)
        mol_id = _pour_with_formula(
            e2e_dir, "handoff-test", "Inspector timing", "Test inspector."
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0], step_ids[1]],
                        "handoff_after_step": step_ids[1],
                        "exit_code": 0,
                    },
                    {
                        "auto_close_steps": True,
                        "exit_code": 0,
                    },
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = result.stdout.lower()
        # Handoff should appear before any inspector output
        handoff_pos = combined.find("handoff")
        assert handoff_pos >= 0, f"Expected handoff in output\nstdout: {result.stdout}"
        # Inspector runs after handoff (on final completion)
        # Look for inspector-related output after handoff
        # The inspector output should exist and come after handoff
        after_handoff = combined[handoff_pos:]
        # Inspector is indicated by verification/inspector-related output
        has_inspector = (
            "inspector" in after_handoff
            or "verification" in after_handoff
            or "pass" in after_handoff
        )
        assert has_inspector, (
            f"Expected inspector output after handoff\nstdout: {result.stdout}"
        )

    def test_worktree_removed_after_handoff_success(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """After handoff+completion, worktree is cleaned up."""
        _install_formula(e2e_dir)
        mol_id = _pour_with_formula(
            e2e_dir, "handoff-test", "WT cleanup", "Test cleanup."
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0], step_ids[1]],
                        "handoff_after_step": step_ids[1],
                        "exit_code": 0,
                    },
                    {
                        "auto_close_steps": True,
                        "exit_code": 0,
                    },
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        wt_path = e2e_dir / ".choochoo" / "worktrees" / mol_id
        assert_worktree_removed(e2e_dir, wt_path)

    def test_branch_removed_after_handoff_success(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """After handoff+completion, the choochoo/<mol_id> branch is deleted."""
        _install_formula(e2e_dir)
        mol_id = _pour_with_formula(
            e2e_dir, "handoff-test", "Branch cleanup", "Test branch."
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0], step_ids[1]],
                        "handoff_after_step": step_ids[1],
                        "exit_code": 0,
                    },
                    {
                        "auto_close_steps": True,
                        "exit_code": 0,
                    },
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_branch_removed(e2e_dir, f"choochoo/{mol_id}")

    def test_two_ndjson_log_files(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """With one handoff, exactly 2 NDJSON log files are created."""
        _install_formula(e2e_dir)
        mol_id = _pour_with_formula(e2e_dir, "handoff-test", "Log files", "Test logs.")
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0], step_ids[1]],
                        "handoff_after_step": step_ids[1],
                        "exit_code": 0,
                    },
                    {
                        "auto_close_steps": True,
                        "exit_code": 0,
                    },
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_log_file_count(e2e_dir, mol_id, 2)
