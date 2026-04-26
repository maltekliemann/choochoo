"""E2E Path 13 — Handoff + Blocked Step.

Agent hits compaction (handoff).  Second agent marks step as blocked.
Runner handles handoff first, then Inspector vote on second agent's exit.
Below threshold -> reopen + retry.  Third agent succeeds.

MockBackend scenarios:
  Agent 1: close step-1, handoff (SIGUSR1 after step-1).
  Agent 2: block step-2 (exit 0).
  Agent 3: auto_close_steps=True.

Complex combined path: handoff + block vote + retry success.
Assert correct state transitions at each phase.  3 NDJSON log files.
Cannot run with --backend codex.

Asserts:

(a) **Handoff then block vote then retry** — runner exits 0.
(b) **Molecule tombstoned** — after retry success.
(c) **Worktree removed** — after merge.
(d) **Branch removed** — after merge.
(e) **Handoff indicator** — appears in output.
(f) **Block vote indicator** — appears in output.
(g) **3 NDJSON log files** — one per agent session.
(h) **Cannot run with --backend codex** — codex ignores SIGUSR1.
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
formula = "handoff-blocked-test"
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
    (formula_dir / "handoff-blocked-test.formula.toml").write_text(_THREE_STEP_FORMULA)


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
class TestPath13HandoffBlocked:
    """E2E: handoff -> block vote -> retry -> success."""

    def test_handoff_blocked_exit_code_zero(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """Runner exits 0 after handoff + block vote retry succeeds."""
        _install_formula(e2e_dir)
        mol_id = _pour_with_formula(
            e2e_dir, "handoff-blocked-test", "HB test", "Test handoff+blocked."
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)
        assert len(step_ids) == 3, f"Expected 3 steps, got {len(step_ids)}: {step_ids}"

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0]],
                        "handoff_after_step": step_ids[0],
                        "exit_code": 0,
                    },
                    {
                        "steps_to_block": [step_ids[1]],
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

    def test_molecule_tombstoned_after_handoff_blocked(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """After handoff + block vote retry + success, molecule is tombstoned."""
        _install_formula(e2e_dir)
        mol_id = _pour_with_formula(
            e2e_dir, "handoff-blocked-test", "HB tombstone", "Test tombstone."
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0]],
                        "handoff_after_step": step_ids[0],
                        "exit_code": 0,
                    },
                    {
                        "steps_to_block": [step_ids[1]],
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

    def test_worktree_removed_after_handoff_blocked(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """After handoff + block vote retry + success, worktree is cleaned up."""
        _install_formula(e2e_dir)
        mol_id = _pour_with_formula(
            e2e_dir, "handoff-blocked-test", "HB WT", "Test WT cleanup."
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0]],
                        "handoff_after_step": step_ids[0],
                        "exit_code": 0,
                    },
                    {
                        "steps_to_block": [step_ids[1]],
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

    def test_branch_removed_after_handoff_blocked(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """After handoff + block vote retry + success, branch is deleted."""
        _install_formula(e2e_dir)
        mol_id = _pour_with_formula(
            e2e_dir, "handoff-blocked-test", "HB branch", "Test branch cleanup."
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0]],
                        "handoff_after_step": step_ids[0],
                        "exit_code": 0,
                    },
                    {
                        "steps_to_block": [step_ids[1]],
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

    def test_handoff_indicator_in_output(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """The runner output shows the handoff occurred."""
        _install_formula(e2e_dir)
        mol_id = _pour_with_formula(
            e2e_dir, "handoff-blocked-test", "HB handoff", "Test handoff output."
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0]],
                        "handoff_after_step": step_ids[0],
                        "exit_code": 0,
                    },
                    {
                        "steps_to_block": [step_ids[1]],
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
        combined = (result.stdout + result.stderr).lower()
        assert "handoff" in combined, (
            f"Expected handoff indicator in output\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_block_vote_indicator_in_output(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """The runner output shows the block vote was recorded."""
        _install_formula(e2e_dir)
        mol_id = _pour_with_formula(
            e2e_dir, "handoff-blocked-test", "HB block", "Test block output."
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0]],
                        "handoff_after_step": step_ids[0],
                        "exit_code": 0,
                    },
                    {
                        "steps_to_block": [step_ids[1]],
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
        combined = (result.stdout + result.stderr).lower()
        # Output should mention block vote or blocked
        assert "block" in combined or "vote" in combined, (
            f"Expected block vote indicator in output\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_three_ndjson_log_files(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """Handoff + block vote + retry produces 3 NDJSON log files."""
        _install_formula(e2e_dir)
        mol_id = _pour_with_formula(
            e2e_dir, "handoff-blocked-test", "HB logs", "Test log files."
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0]],
                        "handoff_after_step": step_ids[0],
                        "exit_code": 0,
                    },
                    {
                        "steps_to_block": [step_ids[1]],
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
        # Three agent sessions: handoff agent + block agent + retry agent
        assert_log_file_count(e2e_dir, mol_id, 3)

    def test_state_transitions_order(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """Correct state transitions: handoff -> block vote -> retry -> success.

        Verify the output shows handoff first, then block/vote, then
        success indicators in the correct order.
        """
        _install_formula(e2e_dir)
        mol_id = _pour_with_formula(
            e2e_dir, "handoff-blocked-test", "HB order", "Test order."
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)

        result: RunResult = run_choochoo(  # type: ignore[operator]
            block_threshold=3,
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0]],
                        "handoff_after_step": step_ids[0],
                        "exit_code": 0,
                    },
                    {
                        "steps_to_block": [step_ids[1]],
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
        combined = (result.stdout + result.stderr).lower()

        # Handoff should appear before block vote
        handoff_pos = combined.find("handoff")
        assert handoff_pos >= 0, f"Expected handoff in output\nstdout: {result.stdout}"
        # Block/vote should appear after handoff
        block_pos = combined.find("block", handoff_pos)
        assert block_pos >= 0, (
            f"Expected block indicator after handoff\nstdout: {result.stdout}"
        )
        # Molecule should ultimately succeed (tombstoned)
        assert_bead_tombstoned(e2e_dir, mol_id)
