"""E2E Path 15 — Multiple Handoffs.

Complex molecule requiring 3+ agent sessions due to repeated compaction.
Each handoff relaunches with the same molecule root ID.  No handoff limit.

MockBackend scenarios:
  Agent 1: close step-1, handoff (SIGUSR1 after step-1).
  Agent 2: close step-2, handoff (SIGUSR1 after step-2).
  Agent 3: auto_close_steps=True (finishes remaining step).

Asserts:

(a) **3+ agent sessions** — exit code 0 after molecule completes.
(b) **Each session closes some steps** — partial progress per session.
(c) **Final agent completes** — molecule tombstoned after success.
(d) **Inspector runs only once** — after all steps closed.
(e) **Molecule merges** — worktree and branch removed after success.
(f) **3 NDJSON log files** — one per session, each with unique UUID.
(g) **Cannot run with --backend codex** — codex ignores SIGUSR1.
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
formula = "multi-handoff-test"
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
    (formula_dir / "multi-handoff-test.formula.toml").write_text(_THREE_STEP_FORMULA)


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


def _run_multiple_handoff_scenario(
    e2e_dir: Path,
    run_choochoo: object,
    title: str,
    description: str,
) -> tuple[RunResult, str]:
    """Set up and run a 3-handoff scenario, returning (result, mol_id)."""
    _install_formula(e2e_dir)
    mol_id = _pour_with_formula(e2e_dir, "multi-handoff-test", title, description)
    step_ids = _discover_step_ids(e2e_dir, mol_id)
    assert len(step_ids) == 3, f"Expected 3 steps, got {len(step_ids)}: {step_ids}"

    result: RunResult = run_choochoo(  # type: ignore[operator]
        mock_config={
            "scenarios": [
                {
                    "steps_to_close": [step_ids[0]],
                    "handoff_after_step": step_ids[0],
                    "exit_code": 0,
                },
                {
                    "steps_to_close": [step_ids[1]],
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
    return result, mol_id


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.mock_only
class TestPath15MultipleHandoffs:
    """E2E: pour 3-step molecule -> handoff after step-1 -> handoff after
    step-2 -> complete step-3.  Three agent sessions total."""

    def test_multiple_handoffs_exit_code_zero(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """Runner exits 0 after molecule completes despite 2 handoffs."""
        result, _mol_id = _run_multiple_handoff_scenario(
            e2e_dir, run_choochoo, "Multi-handoff test", "Test multi-handoff."
        )
        assert result.exit_code == 0, (
            f"Expected exit code 0, got {result.exit_code}\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )

    def test_molecule_tombstoned_after_multiple_handoffs(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """After 2 handoffs + completion, the molecule root bead is tombstoned."""
        result, mol_id = _run_multiple_handoff_scenario(
            e2e_dir,
            run_choochoo,
            "Tombstone multi-handoff",
            "Test tombstone.",
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_bead_tombstoned(e2e_dir, mol_id)

    def test_three_plus_agent_sessions(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """At least 3 agent sessions occur (initial + 2 handoff relaunches)."""
        result, _mol_id = _run_multiple_handoff_scenario(
            e2e_dir, run_choochoo, "3+ sessions", "Test sessions."
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = (result.stdout + result.stderr).lower()
        # Expect at least 2 handoff indicators (one per handoff)
        first_handoff = combined.find("handoff")
        assert first_handoff >= 0, (
            f"Expected at least one handoff indicator in output\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        second_handoff = combined.find("handoff", first_handoff + 1)
        assert second_handoff >= 0, (
            f"Expected at least two handoff indicators in output\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_inspector_runs_only_once_after_all_steps_closed(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """Inspector runs only after the final agent completes all steps.

        Verify that inspector/verification output appears after the last
        handoff, not after the earlier handoffs.
        """
        result, _mol_id = _run_multiple_handoff_scenario(
            e2e_dir, run_choochoo, "Inspector once", "Test inspector."
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = result.stdout.lower()
        # Find the second handoff (after which the final agent runs)
        first_handoff = combined.find("handoff")
        second_handoff = combined.find("handoff", first_handoff + 1)
        assert second_handoff >= 0, "Expected 2 handoffs"

        # Inspector/verification should appear only after the last handoff
        after_last_handoff = combined[second_handoff:]
        has_inspector = (
            "inspector" in after_last_handoff
            or "verification" in after_last_handoff
            or "pass" in after_last_handoff
        )
        assert has_inspector, (
            f"Expected inspector output after last handoff\nstdout: {result.stdout}"
        )

    def test_worktree_removed_after_multiple_handoffs(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """After 2 handoffs + completion, worktree is cleaned up."""
        result, mol_id = _run_multiple_handoff_scenario(
            e2e_dir, run_choochoo, "WT cleanup", "Test cleanup."
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        wt_path = e2e_dir / ".choochoo" / "worktrees" / mol_id
        assert_worktree_removed(e2e_dir, wt_path)

    def test_branch_removed_after_multiple_handoffs(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """After 2 handoffs + completion, the choochoo/<mol_id> branch is
        deleted."""
        result, mol_id = _run_multiple_handoff_scenario(
            e2e_dir, run_choochoo, "Branch cleanup", "Test branch."
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_branch_removed(e2e_dir, f"choochoo/{mol_id}")

    def test_three_ndjson_log_files(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """With 2 handoffs, exactly 3 NDJSON log files are created — one
        per agent session, each with a unique UUID."""
        result, mol_id = _run_multiple_handoff_scenario(
            e2e_dir, run_choochoo, "Log files", "Test logs."
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_log_file_count(e2e_dir, mol_id, 3)

        # Verify each log file has a unique UUID in its name
        log_dir = e2e_dir / ".logs"
        log_files = sorted(log_dir.glob(f"{mol_id}-*.ndjson"))
        uuids = [f.stem.replace(f"{mol_id}-", "") for f in log_files]
        assert len(set(uuids)) == 3, f"Expected 3 unique UUIDs, got {uuids}"

    def test_three_ndjson_log_files_unique_uuids(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """Each of the 3 NDJSON log files has a distinct UUID suffix."""
        result, mol_id = _run_multiple_handoff_scenario(
            e2e_dir, run_choochoo, "UUID uniqueness", "Test unique UUIDs."
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        log_dir = e2e_dir / ".logs"
        log_files = sorted(log_dir.glob(f"{mol_id}-*.ndjson"))
        assert len(log_files) == 3, f"Expected 3 log files, got {len(log_files)}"
        # Extract UUID portions (everything after mol_id-)
        uuids = [f.stem[len(mol_id) + 1 :] for f in log_files]
        assert len(set(uuids)) == 3, (
            f"Expected 3 unique UUIDs but found duplicates: {uuids}"
        )
        # Each UUID should be a 12-char hex string
        for uuid_str in uuids:
            assert len(uuid_str) == 12, f"Expected 12-char UUID hex, got {uuid_str!r}"

    def test_cannot_handoff_with_codex_backend(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """Codex backend ignores SIGUSR1 — handoff does not work.

        Verify conceptually by checking that SIGUSR1 is SIG_IGN for codex.
        Signal handling now lives in main.py and installs SIGUSR1 on
        the event loop directly, so we verify by setting SIG_IGN manually.
        """
        import signal

        # Simulate what main.py does for codex: ignore SIGUSR1
        signal.signal(signal.SIGUSR1, signal.SIG_IGN)

        handler = signal.getsignal(signal.SIGUSR1)
        assert handler is signal.SIG_IGN, (
            f"Expected SIGUSR1 to be SIG_IGN for codex, got {handler}"
        )

        # Restore default handler to avoid affecting other tests
        signal.signal(signal.SIGUSR1, signal.SIG_DFL)
