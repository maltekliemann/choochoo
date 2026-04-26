"""E2E Path 18 — Ambiguous Selection with Manual Override.

Pours two **independent** molecules (no ``blocks`` dependency chain).
``bd ready --unassigned --type epic`` returns both → ambiguity.

Asserts:

(a) **Without ``compound=``**: auto-discovery finds 2 candidates →
    ``CompoundSelectionError`` → non-zero exit, error message on stderr.
(b) **With ``compound=mol_id``**: explicit selection → exit 0,
    molecule tombstoned.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.conftest import (
    RunResult,
    assert_bead_tombstoned,
)


@pytest.mark.mock_only
class TestPath18ManualSelection:
    """E2E: pour 2 independent molecules → ambiguity → manual override."""

    def test_ambiguous_auto_discovery_exits_nonzero(
        self,
        e2e_dir: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Runner exits non-zero when 2 unrelated molecules are available."""
        pour_molecule(  # type: ignore[operator]
            title="Independent A",
            description="First independent molecule.",
        )
        pour_molecule(  # type: ignore[operator]
            title="Independent B",
            description="Second independent molecule.",
        )
        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code != 0, (
            f"Expected non-zero exit code, got {result.exit_code}\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )

    def test_ambiguous_auto_discovery_error_message(
        self,
        e2e_dir: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Error message lists both molecule IDs and suggests CLI override."""
        mol_a: str = pour_molecule(  # type: ignore[operator]
            title="Msg A",
            description="First molecule for message test.",
        )
        mol_b: str = pour_molecule(  # type: ignore[operator]
            title="Msg B",
            description="Second molecule for message test.",
        )
        result: RunResult = run_choochoo(  # type: ignore[operator]
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code != 0
        combined = result.stdout + result.stderr
        assert "Multiple molecules available" in combined, (
            f"Expected 'Multiple molecules available' in output\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        # Both molecule IDs should appear in the error
        assert mol_a in combined, (
            f"Expected mol_a ({mol_a}) in error message\nstderr: {result.stderr}"
        )
        assert mol_b in combined, (
            f"Expected mol_b ({mol_b}) in error message\nstderr: {result.stderr}"
        )

    def test_explicit_compound_resolves_ambiguity(
        self,
        e2e_dir: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """Passing ``compound=mol_id`` selects one molecule → exit 0."""
        mol_a: str = pour_molecule(  # type: ignore[operator]
            title="Select A",
            description="First molecule — this one will be selected.",
        )
        pour_molecule(  # type: ignore[operator]
            title="Select B",
            description="Second molecule — will remain unselected.",
        )
        result: RunResult = run_choochoo(  # type: ignore[operator]
            compound=mol_a,
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Expected exit code 0, got {result.exit_code}\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )

    def test_explicit_compound_tombstones_selected(
        self,
        e2e_dir: Path,
        pour_molecule: object,
        run_choochoo: object,
    ) -> None:
        """After explicit selection, the chosen molecule is tombstoned."""
        mol_a: str = pour_molecule(  # type: ignore[operator]
            title="Tomb A",
            description="This molecule will be completed and tombstoned.",
        )
        pour_molecule(  # type: ignore[operator]
            title="Tomb B",
            description="This molecule remains untouched.",
        )
        result: RunResult = run_choochoo(  # type: ignore[operator]
            compound=mol_a,
            mock_config={
                "scenarios": [
                    {"auto_close_steps": True, "exit_code": 0},
                ],
            },
        )
        assert result.exit_code == 0, (
            f"Runner failed unexpectedly\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}"
        )
        assert_bead_tombstoned(e2e_dir, mol_a)
