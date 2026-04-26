"""Tests for the e2e test infrastructure (conftest fixtures and helpers).

Validates that all fixtures produce correct state and that assertion
helpers correctly detect pass/fail conditions.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from tests.e2e.conftest import (
    RunResult,
    assert_bead_status,
    assert_bead_tombstoned,
    assert_branch_exists,
    assert_branch_removed,
    assert_log_file_count,
    assert_worktree_exists,
    assert_worktree_removed,
)

# ---------------------------------------------------------------------------
# RunResult dataclass
# ---------------------------------------------------------------------------


class TestRunResult:
    """The RunResult dataclass captures CLI output."""

    def test_fields(self) -> None:
        r = RunResult(exit_code=0, stdout="hello", stderr="")
        assert r.exit_code == 0
        assert r.stdout == "hello"
        assert r.stderr == ""

    def test_frozen(self) -> None:
        r = RunResult(exit_code=0, stdout="", stderr="")
        with pytest.raises(AttributeError):
            r.exit_code = 1  # type: ignore[misc]


# ---------------------------------------------------------------------------
# e2e_dir fixture
# ---------------------------------------------------------------------------


class TestE2eDir:
    """The ``e2e_dir`` fixture creates a usable git + beads environment."""

    def test_directory_exists(self, e2e_dir: Path) -> None:
        assert e2e_dir.is_dir()

    def test_git_repo_initialized(self, e2e_dir: Path) -> None:
        git_dir = e2e_dir / ".git"
        assert git_dir.is_dir()

    def test_on_main_branch(self, e2e_dir: Path) -> None:
        result = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True,
            text=True,
            cwd=str(e2e_dir),
        )
        assert result.stdout.strip() == "main"

    def test_has_initial_commit(self, e2e_dir: Path) -> None:
        result = subprocess.run(
            ["git", "log", "--oneline"],
            capture_output=True,
            text=True,
            cwd=str(e2e_dir),
        )
        assert result.returncode == 0
        assert "initial commit" in result.stdout

    def test_beads_initialized(self, e2e_dir: Path) -> None:
        beads_dir = e2e_dir / ".beads"
        assert beads_dir.is_dir()

    def test_fresh_per_test_a(self, e2e_dir: Path) -> None:
        """Each test gets its own directory (part 1 of isolation check)."""
        marker = e2e_dir / ".test-marker-a"
        assert not marker.exists()
        marker.write_text("a")

    def test_fresh_per_test_b(self, e2e_dir: Path) -> None:
        """Each test gets its own directory (part 2 of isolation check)."""
        marker = e2e_dir / ".test-marker-a"
        assert not marker.exists()


# ---------------------------------------------------------------------------
# choochoo_formula fixture
# ---------------------------------------------------------------------------


class TestChoochooFormula:
    """The ``choochoo_formula`` fixture installs a formula."""

    def test_formula_file_exists(self, choochoo_formula: Path) -> None:
        assert choochoo_formula.is_file()

    def test_formula_is_toml(self, choochoo_formula: Path) -> None:
        content = choochoo_formula.read_text()
        assert 'formula = "choochoo"' in content

    def test_formula_in_beads_dir(self, e2e_dir: Path, choochoo_formula: Path) -> None:
        assert str(choochoo_formula).startswith(str(e2e_dir / ".beads" / "formulas"))


# ---------------------------------------------------------------------------
# pour_molecule fixture
# ---------------------------------------------------------------------------


class TestPourMolecule:
    """The ``pour_molecule`` fixture creates molecules via ``bd mol pour``."""

    def test_returns_bead_id(self, pour_molecule: object) -> None:
        mol_id = pour_molecule(  # type: ignore[operator]
            title="Test molecule",
            description="A simple test molecule.",
        )
        assert isinstance(mol_id, str)
        assert len(mol_id) > 0

    def test_molecule_is_open(self, e2e_dir: Path, pour_molecule: object) -> None:
        mol_id = pour_molecule(  # type: ignore[operator]
            title="Status check",
            description="Check that poured molecule is open.",
        )
        assert_bead_status(e2e_dir, mol_id, "open")

    def test_two_molecules_have_different_ids(self, pour_molecule: object) -> None:
        id1 = pour_molecule(  # type: ignore[operator]
            title="Mol A",
            description="First molecule.",
        )
        id2 = pour_molecule(  # type: ignore[operator]
            title="Mol B",
            description="Second molecule.",
        )
        assert id1 != id2


# ---------------------------------------------------------------------------
# pour_compound fixture
# ---------------------------------------------------------------------------


class TestPourCompound:
    """The ``pour_compound`` fixture creates chained molecules."""

    def test_returns_list_of_ids(self, pour_compound: object) -> None:
        mol_ids = pour_compound(  # type: ignore[operator]
            molecules=[
                {"title": "Step 1", "description": "First."},
                {"title": "Step 2", "description": "Second."},
            ]
        )
        assert isinstance(mol_ids, list)
        assert len(mol_ids) == 2
        assert all(isinstance(mid, str) for mid in mol_ids)

    def test_molecules_are_chained(self, e2e_dir: Path, pour_compound: object) -> None:
        mol_ids = pour_compound(  # type: ignore[operator]
            molecules=[
                {"title": "Chain A", "description": "First in chain."},
                {"title": "Chain B", "description": "Second in chain."},
            ]
        )
        # The second molecule should have a dependency on the first
        result = subprocess.run(
            ["bd", "show", mol_ids[1], "--json"],
            capture_output=True,
            text=True,
            cwd=str(e2e_dir),
        )
        assert result.returncode == 0
        data = json.loads(result.stdout.strip())
        if isinstance(data, list):
            data = data[0]
        deps = data.get("dependencies", [])
        dep_ids = [d.get("bead_id", d.get("id", "")) for d in deps]
        assert mol_ids[0] in dep_ids, (
            f"Expected {mol_ids[0]} in dependencies of {mol_ids[1]}, got {dep_ids}"
        )

    def test_single_molecule_compound(self, pour_compound: object) -> None:
        mol_ids = pour_compound(  # type: ignore[operator]
            molecules=[{"title": "Solo", "description": "Just one."}]
        )
        assert len(mol_ids) == 1


# ---------------------------------------------------------------------------
# Assertion helpers — positive cases
# ---------------------------------------------------------------------------


class TestAssertBeadStatus:
    """``assert_bead_status`` checks bead status correctly."""

    def test_open_status(self, e2e_dir: Path, pour_molecule: object) -> None:
        mol_id = pour_molecule(  # type: ignore[operator]
            title="Status test",
            description="Check open status.",
        )
        # Freshly poured molecule should be open
        assert_bead_status(e2e_dir, mol_id, "open")

    def test_wrong_status_raises(self, e2e_dir: Path, pour_molecule: object) -> None:
        mol_id = pour_molecule(  # type: ignore[operator]
            title="Wrong status",
            description="Should fail assertion.",
        )
        with pytest.raises(AssertionError, match="expected status"):
            assert_bead_status(e2e_dir, mol_id, "closed")


class TestAssertWorktree:
    """Worktree assertion helpers detect presence and absence."""

    def test_worktree_exists_after_creation(self, e2e_dir: Path) -> None:
        wt_path = e2e_dir / "worktree-test"
        subprocess.run(
            ["git", "worktree", "add", str(wt_path), "-b", "test-branch"],
            capture_output=True,
            text=True,
            cwd=str(e2e_dir),
            check=True,
        )
        assert_worktree_exists(e2e_dir, wt_path)

    def test_worktree_removed_when_absent(self, e2e_dir: Path) -> None:
        phantom = e2e_dir / "nonexistent-worktree"
        assert_worktree_removed(e2e_dir, phantom)

    def test_worktree_exists_fails_when_absent(self, e2e_dir: Path) -> None:
        phantom = e2e_dir / "phantom"
        with pytest.raises(AssertionError, match="Worktree not found"):
            assert_worktree_exists(e2e_dir, phantom)

    def test_worktree_removed_fails_when_present(self, e2e_dir: Path) -> None:
        wt_path = e2e_dir / "wt-still-here"
        subprocess.run(
            ["git", "worktree", "add", str(wt_path), "-b", "still-here"],
            capture_output=True,
            text=True,
            cwd=str(e2e_dir),
            check=True,
        )
        with pytest.raises(AssertionError, match="still exists"):
            assert_worktree_removed(e2e_dir, wt_path)


class TestAssertBranch:
    """Branch assertion helpers detect presence and absence."""

    def test_branch_exists_for_main(self, e2e_dir: Path) -> None:
        assert_branch_exists(e2e_dir, "main")

    def test_branch_removed_for_nonexistent(self, e2e_dir: Path) -> None:
        assert_branch_removed(e2e_dir, "nonexistent-branch")

    def test_branch_exists_fails_for_nonexistent(self, e2e_dir: Path) -> None:
        with pytest.raises(AssertionError, match="not found"):
            assert_branch_exists(e2e_dir, "no-such-branch")

    def test_branch_removed_fails_for_existing(self, e2e_dir: Path) -> None:
        with pytest.raises(AssertionError, match="still exists"):
            assert_branch_removed(e2e_dir, "main")


class TestAssertLogFileCount:
    """Log file count helper verifies NDJSON log files."""

    def test_zero_logs_initially(self, e2e_dir: Path) -> None:
        assert_log_file_count(e2e_dir, "mol-test", 0)

    def test_counts_matching_files(self, e2e_dir: Path) -> None:
        log_dir = e2e_dir / ".logs"
        log_dir.mkdir(exist_ok=True)
        (log_dir / "mol-abc-111111111111.ndjson").write_text("{}\n")
        (log_dir / "mol-abc-222222222222.ndjson").write_text("{}\n")
        (log_dir / "mol-xyz-333333333333.ndjson").write_text("{}\n")
        assert_log_file_count(e2e_dir, "mol-abc", 2)

    def test_wrong_count_raises(self, e2e_dir: Path) -> None:
        with pytest.raises(AssertionError, match="Expected 5"):
            assert_log_file_count(e2e_dir, "mol-missing", 5)


class TestAssertBeadTombstoned:
    """Tombstone assertion detects deleted beads."""

    def test_deleted_bead_is_tombstoned(
        self, e2e_dir: Path, pour_molecule: object
    ) -> None:
        mol_id = pour_molecule(  # type: ignore[operator]
            title="Delete me",
            description="Will be deleted.",
        )
        # Delete the bead (--force required for non-interactive delete)
        subprocess.run(
            ["bd", "delete", mol_id, "--force"],
            capture_output=True,
            text=True,
            cwd=str(e2e_dir),
            check=True,
        )
        assert_bead_tombstoned(e2e_dir, mol_id)


# ---------------------------------------------------------------------------
# run_choochoo fixture
# ---------------------------------------------------------------------------


class TestRunChoochoo:
    """The ``run_choochoo`` fixture invokes the CLI."""

    def test_returns_run_result(self, run_choochoo: object) -> None:
        result = run_choochoo()  # type: ignore[operator]
        assert isinstance(result, RunResult)

    def test_captures_stdout(self, run_choochoo: object) -> None:
        result = run_choochoo()  # type: ignore[operator]
        assert isinstance(result.stdout, str)

    def test_captures_exit_code(self, run_choochoo: object) -> None:
        result = run_choochoo()  # type: ignore[operator]
        assert isinstance(result.exit_code, int)

    def test_mock_backend_default(self, run_choochoo: object) -> None:
        result = run_choochoo()  # type: ignore[operator]
        # Should succeed with mock backend (default)
        assert result.exit_code == 0
