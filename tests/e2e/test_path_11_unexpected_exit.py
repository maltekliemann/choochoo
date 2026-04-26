"""E2E Path 11 — Unexpected Exit.

Agent exits cleanly (exit 0) but steps remain open and none are blocked.
MockBackend: close only step 1, leave steps 2-3 open (not blocked, not
deferred — just open).  Mock exits code 0.

Asserts:

(a) **Exit 0 + steps remaining + no SIGUSR1 + none blocked** →
    ``UnexpectedExit`` diagnosis.
(b) **Compound stops** — runner exits non-zero.
(c) **Molecule stays in_progress** — NOT tombstoned.
(d) **Worktree LEFT in place** — preserved for manual inspection.
(e) **No Inspector run** — unexpected exit skips verification.
(f) **Only 1 agent session** — no retry after unexpected exit.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from tests.e2e.conftest import (
    RunResult,
    assert_bead_status,
    assert_log_file_count,
    assert_worktree_exists,
)

# ---------------------------------------------------------------------------
# Test formula with 3 independent steps (no needs dependencies)
# ---------------------------------------------------------------------------

_THREE_STEP_FORMULA = """\
formula = "unexpected-exit-test"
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
    (formula_dir / "unexpected-exit-test.formula.toml").write_text(_THREE_STEP_FORMULA)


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


def _run_unexpected_exit_scenario(
    e2e_dir: Path,
    run_choochoo: object,
    title: str,
) -> tuple[str, RunResult]:
    """Pour a 3-step molecule and run the unexpected-exit scenario.

    The mock agent closes only step 1, leaves steps 2-3 open (not blocked,
    not deferred), and exits with code 0.  This triggers the
    ``UnexpectedExit`` diagnosis.

    Returns (mol_id, result).
    """
    _install_formula(e2e_dir)
    mol_id = _pour_with_formula(
        e2e_dir, "unexpected-exit-test", title, "Test unexpected exit."
    )
    step_ids = _discover_step_ids(e2e_dir, mol_id)
    assert len(step_ids) == 3, f"Expected 3 steps, got {len(step_ids)}: {step_ids}"

    result: RunResult = run_choochoo(  # type: ignore[operator]
        mock_config={
            "scenarios": [
                {
                    "steps_to_close": [step_ids[0]],
                    "exit_code": 0,
                },
            ],
        },
    )
    return mol_id, result


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.mock_only
class TestPath11UnexpectedExit:
    """E2E: agent exits 0 with steps remaining → UnexpectedExit → compound stops."""

    def test_unexpected_exit_nonzero(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """Runner exits non-zero on unexpected exit (exit 0 + steps remaining)."""
        _mol_id, result = _run_unexpected_exit_scenario(
            e2e_dir, run_choochoo, "Unexpected exit code"
        )
        assert result.exit_code != 0, (
            f"Expected non-zero exit code, got {result.exit_code}\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )

    def test_molecule_stays_in_progress(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """After unexpected exit, molecule stays in_progress (NOT tombstoned)."""
        mol_id, result = _run_unexpected_exit_scenario(
            e2e_dir, run_choochoo, "Unexpected exit in_progress"
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_bead_status(e2e_dir, mol_id, "in_progress")

    def test_worktree_preserved(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """After unexpected exit, worktree is LEFT in place."""
        mol_id, result = _run_unexpected_exit_scenario(
            e2e_dir, run_choochoo, "Unexpected exit worktree"
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        wt_path = e2e_dir / ".choochoo" / "worktrees" / mol_id
        assert_worktree_exists(e2e_dir, wt_path)

    def test_no_inspector_run(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """No Inspector verification runs after unexpected exit.

        The runner output should NOT contain inspector pass/fail indicators.
        """
        _mol_id, result = _run_unexpected_exit_scenario(
            e2e_dir, run_choochoo, "Unexpected exit no inspector"
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = (result.stdout + result.stderr).lower()
        # Inspector indicators that should NOT appear
        assert "inspector" not in combined or "verification" not in combined, (
            f"Expected no inspector run after unexpected exit\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_compound_stops(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """Compound stops after unexpected exit — failure indicator in output."""
        _mol_id, result = _run_unexpected_exit_scenario(
            e2e_dir, run_choochoo, "Unexpected exit compound stops"
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        combined = (result.stdout + result.stderr).lower()
        assert "fail" in combined or "error" in combined, (
            f"Expected failure/error indicator in output\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )

    def test_one_log_file_created(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """Exactly 1 NDJSON log file is created (one agent session, no retry)."""
        mol_id, result = _run_unexpected_exit_scenario(
            e2e_dir, run_choochoo, "Unexpected exit log files"
        )
        assert result.exit_code != 0, (
            f"Runner should have failed\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_log_file_count(e2e_dir, mol_id, 1)

    def test_only_one_agent_session(
        self,
        e2e_dir: Path,
        run_choochoo: object,
    ) -> None:
        """Only one agent session runs — no retry after unexpected exit."""
        _mol_id, result = _run_unexpected_exit_scenario(
            e2e_dir, run_choochoo, "Unexpected exit one session"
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

    def test_downstream_molecule_stays_open(
        self,
        e2e_dir: Path,
        choochoo_formula: Path,
        pour_compound: object,
        run_choochoo: object,
    ) -> None:
        """In a multi-molecule compound, the downstream molecule stays open
        when the first molecule has an unexpected exit.
        """
        mol_ids: list[str] = pour_compound(  # type: ignore[operator]
            molecules=[
                {
                    "title": "Unexpected exit upstream",
                    "description": "First molecule — unexpected exit.",
                },
                {
                    "title": "Downstream blocked by unexpected exit",
                    "description": "Second molecule — should stay open.",
                },
            ],
        )
        assert len(mol_ids) == 2

        # The default formula has 2 steps (implement + verify with needs).
        # Close only the first step ("implement"), leave "verify" open.
        step_ids = _discover_step_ids(e2e_dir, mol_ids[0])
        assert len(step_ids) >= 2, (
            f"Expected at least 2 steps, got {len(step_ids)}: {step_ids}"
        )

        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {
                        "steps_to_close": [step_ids[0]],
                        "exit_code": 0,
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
