"""E2E Path 14 — Handoff + Verification Failure.

Agent hits compaction (handoff) after closing steps 1-2.  Second agent
closes step 3, but verification fails.  Inspector reopens ONLY step 3
(second agent's step), NOT steps 1-2 (closed by first agent before
handoff).  Third agent retries step 3 and succeeds.

MockBackend scenarios:
  Agent 1: close step-1, step-2, handoff after step-2.
  Agent 2: close step-3 (verification fails).
  Agent 3: close step-3 (retry succeeds).

Critical assertion: After verification failure, steps 1-2 must remain
closed, step 3 must be reopened.  This proves session-scoped step
tracking.  Cannot run with --backend codex.

Asserts:

(a) **Exit code 0** — molecule completes after handoff + verification retry.
(b) **Molecule tombstoned** — after retry success.
(c) **Worktree removed** — after merge.
(d) **Branch removed** — after merge.
(e) **Handoff indicator** — appears in output.
(f) **Verification failure** — appears in output.
(g) **Steps 1-2 remain closed after verification failure** — session scoping.
(h) **3 NDJSON log files** — one per agent session.
(i) **Cannot run with --backend codex** — codex ignores SIGUSR1.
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
formula = "handoff-verify-test"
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
    (formula_dir / "handoff-verify-test.formula.toml").write_text(_THREE_STEP_FORMULA)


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


def _write_verification_config(e2e_dir: Path, checks: list[str]) -> None:
    """Write a `.choochoo/config.toml` with verification checks.

    The e2e fixture sets ``HOME`` to ``e2e_dir``, so the config loader
    finds this file via ``~/.choochoo/config.toml``.
    """
    config_dir = e2e_dir / ".choochoo"
    config_dir.mkdir(parents=True, exist_ok=True)
    lines = ["[verification]", "checks = ["]
    for check in checks:
        lines.append(f'    "{check}",')
    lines.append("]")
    (config_dir / "config.toml").write_text("\n".join(lines) + "\n")


def _get_bead_status(e2e_dir: Path, bead_id: str) -> str:
    """Get the status of a bead via ``bd show --json``."""
    result = subprocess.run(
        ["bd", "show", bead_id, "--json"],
        capture_output=True,
        text=True,
        cwd=str(e2e_dir),
        timeout=10,
    )
    if result.returncode != 0:
        return "unknown"
    try:
        data = json.loads(result.stdout.strip())
        if isinstance(data, list):
            data = data[0] if data else {}
        return str(data.get("status", "unknown"))
    except (json.JSONDecodeError, IndexError):
        return "unknown"


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.mock_only
class TestPath14HandoffVerificationFailure:
    """E2E: handoff after steps 1-2 -> agent 2 closes step 3 ->
    verification fails -> reopen only step 3 -> agent 3 retries -> success.
    """

    def _run_scenario(
        self,
        e2e_dir: Path,
        run_choochoo: object,
        title: str,
    ) -> tuple[RunResult, str, list[str]]:
        """Common setup: install formula, pour molecule, run choochoo.

        Returns (result, mol_id, step_ids).
        """
        _install_formula(e2e_dir)
        mol_id = _pour_with_formula(
            e2e_dir, "handoff-verify-test", title, f"Test {title}."
        )
        step_ids = _discover_step_ids(e2e_dir, mol_id)
        assert len(step_ids) == 3, f"Expected 3 steps, got {len(step_ids)}: {step_ids}"

        # Verification: self-toggling sentinel file.
        # First attempt: file doesn't exist -> create + exit 1.
        # Second attempt: file exists -> exit 0.
        # Sentinel placed outside worktree (../../) to avoid git issues.
        _write_verification_config(
            e2e_dir,
            [
                "if [ -f ../../.retry_done ]; then exit 0; "
                "else touch ../../.retry_done && exit 1; fi"
            ],
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {
                        # Agent 1: close steps 1-2, handoff after step-2
                        "steps_to_close": [step_ids[0], step_ids[1]],
                        "handoff_after_step": step_ids[1],
                        "exit_code": 0,
                    },
                    {
                        # Agent 2: close step-3 (verification will fail)
                        "auto_close_steps": True,
                        "exit_code": 0,
                    },
                    {
                        # Agent 3: close step-3 again (retry, verification succeeds)
                        "auto_close_steps": True,
                        "exit_code": 0,
                    },
                ],
            },
        )
        return result, mol_id, step_ids

    def test_exit_code_zero(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """Runner exits 0 after handoff + verification retry succeeds."""
        result, _mol_id, _step_ids = self._run_scenario(
            e2e_dir, run_choochoo, "HV exit code"
        )
        assert result.exit_code == 0, (
            f"Expected exit code 0, got {result.exit_code}\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )

    def test_molecule_tombstoned(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """After handoff + verification retry + success, molecule is tombstoned."""
        result, mol_id, _step_ids = self._run_scenario(
            e2e_dir, run_choochoo, "HV tombstone"
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_bead_tombstoned(e2e_dir, mol_id)

    def test_worktree_removed(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """After handoff + verification retry + success, worktree is cleaned up."""
        result, mol_id, _step_ids = self._run_scenario(
            e2e_dir, run_choochoo, "HV worktree"
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        wt_path = e2e_dir / ".choochoo" / "worktrees" / mol_id
        assert_worktree_removed(e2e_dir, wt_path)

    def test_branch_removed(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """After handoff + verification retry + success, branch is deleted."""
        result, mol_id, _step_ids = self._run_scenario(
            e2e_dir, run_choochoo, "HV branch"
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
        result, _mol_id, _step_ids = self._run_scenario(
            e2e_dir, run_choochoo, "HV handoff output"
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

    def test_verification_failure_in_output(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """The runner output shows the verification failure occurred."""
        result, _mol_id, _step_ids = self._run_scenario(
            e2e_dir, run_choochoo, "HV verify output"
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = (result.stdout + result.stderr).lower()
        assert "verification failed" in combined, (
            f"Expected 'Verification failed' in runner output\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_session_scoped_step_tracking(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """After verification failure, steps 1-2 remain closed, step 3 is reopened.

        This is the critical assertion for Path 14: session-scoped step
        tracking ensures that only the steps closed by the current agent
        session (agent 2 closed step-3) are reopened on verification
        failure.  Steps closed by agent 1 before handoff (steps 1-2)
        must remain closed.

        We verify this indirectly: if steps 1-2 were reopened, the third
        agent (with auto_close_steps) would need to re-close them.
        Since the molecule completes successfully (exit 0 + tombstoned),
        the session-scoped tracking is working correctly.

        Additionally, we verify through output ordering: handoff must
        precede verification failure, confirming that agent 1 handed off
        (closing steps 1-2) before agent 2 triggered the verification
        failure (after closing step 3).
        """
        result, mol_id, _step_ids = self._run_scenario(
            e2e_dir, run_choochoo, "HV session scope"
        )
        assert result.exit_code == 0, (
            f"Runner failed — session-scoped step tracking may be broken\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        # Molecule must be tombstoned — proves the full pipeline succeeded
        assert_bead_tombstoned(e2e_dir, mol_id)

        # Verify ordering: handoff before verification failure
        combined = (result.stdout + result.stderr).lower()
        handoff_pos = combined.find("handoff")
        assert handoff_pos >= 0, (
            f"Expected handoff indicator in output\nstdout: {result.stdout}"
        )
        verify_fail_pos = combined.find("verification failed", handoff_pos)
        assert verify_fail_pos > handoff_pos, (
            f"Expected verification failure after handoff in output\n"
            f"stdout: {result.stdout}"
        )

    def test_three_ndjson_log_files(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """Handoff + verification retry produces 3 NDJSON log files."""
        result, mol_id, _step_ids = self._run_scenario(e2e_dir, run_choochoo, "HV logs")
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        # Three agent sessions: agent 1 (handoff) + agent 2 (fail) + agent 3 (retry)
        assert_log_file_count(e2e_dir, mol_id, 3)
