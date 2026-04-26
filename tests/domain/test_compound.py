"""Tests for Compound domain model — linear chain traversal."""

import pytest

from choochoo.domain.compound import Compound

# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------


class TestCompoundConstruction:
    def test_defaults(self) -> None:
        compound = Compound()
        assert compound.molecules == []
        assert compound.cursor_index == 0

    def test_with_molecules(self) -> None:
        compound = Compound(molecules=["m-1", "m-2", "m-3"])
        assert compound.molecules == ["m-1", "m-2", "m-3"]
        assert compound.cursor_index == 0

    def test_custom_cursor(self) -> None:
        compound = Compound(molecules=["m-1", "m-2"], cursor_index=1)
        assert compound.cursor_index == 1


# ---------------------------------------------------------------------------
# current_molecule
# ---------------------------------------------------------------------------


class TestCurrentMolecule:
    def test_empty_compound(self) -> None:
        compound = Compound()
        assert compound.current_molecule is None

    def test_first_molecule(self) -> None:
        compound = Compound(molecules=["m-1", "m-2"])
        assert compound.current_molecule == "m-1"

    def test_after_advance(self) -> None:
        compound = Compound(molecules=["m-1", "m-2", "m-3"])
        compound.advance_cursor()
        assert compound.current_molecule == "m-2"

    def test_past_end(self) -> None:
        compound = Compound(molecules=["m-1"], cursor_index=1)
        assert compound.current_molecule is None

    def test_single_molecule(self) -> None:
        compound = Compound(molecules=["m-1"])
        assert compound.current_molecule == "m-1"


# ---------------------------------------------------------------------------
# next_molecule
# ---------------------------------------------------------------------------


class TestNextMolecule:
    def test_empty_compound(self) -> None:
        compound = Compound()
        assert compound.next_molecule is None

    def test_has_next(self) -> None:
        compound = Compound(molecules=["m-1", "m-2", "m-3"])
        assert compound.next_molecule == "m-2"

    def test_at_last_molecule(self) -> None:
        compound = Compound(molecules=["m-1", "m-2"], cursor_index=1)
        assert compound.next_molecule is None

    def test_past_end(self) -> None:
        compound = Compound(molecules=["m-1"], cursor_index=1)
        assert compound.next_molecule is None

    def test_single_molecule(self) -> None:
        compound = Compound(molecules=["m-1"])
        assert compound.next_molecule is None


# ---------------------------------------------------------------------------
# advance_cursor
# ---------------------------------------------------------------------------


class TestAdvanceCursor:
    def test_advance_from_start(self) -> None:
        compound = Compound(molecules=["m-1", "m-2"])
        compound.advance_cursor()
        assert compound.cursor_index == 1

    def test_advance_to_completion(self) -> None:
        compound = Compound(molecules=["m-1"])
        compound.advance_cursor()
        assert compound.cursor_index == 1
        assert compound.is_complete is True

    def test_advance_past_end_raises(self) -> None:
        compound = Compound(molecules=["m-1"], cursor_index=1)
        with pytest.raises(IndexError, match="already complete"):
            compound.advance_cursor()

    def test_advance_empty_raises(self) -> None:
        compound = Compound()
        with pytest.raises(IndexError, match="already complete"):
            compound.advance_cursor()

    def test_advance_through_full_chain(self) -> None:
        compound = Compound(molecules=["m-1", "m-2", "m-3"])
        compound.advance_cursor()
        compound.advance_cursor()
        compound.advance_cursor()
        assert compound.is_complete is True
        assert compound.cursor_index == 3


# ---------------------------------------------------------------------------
# is_complete
# ---------------------------------------------------------------------------


class TestIsComplete:
    def test_empty_compound_is_complete(self) -> None:
        compound = Compound()
        assert compound.is_complete is True

    def test_fresh_compound_not_complete(self) -> None:
        compound = Compound(molecules=["m-1"])
        assert compound.is_complete is False

    def test_cursor_at_end(self) -> None:
        compound = Compound(molecules=["m-1", "m-2"], cursor_index=2)
        assert compound.is_complete is True

    def test_cursor_past_end(self) -> None:
        compound = Compound(molecules=["m-1"], cursor_index=5)
        assert compound.is_complete is True

    def test_cursor_in_middle(self) -> None:
        compound = Compound(molecules=["m-1", "m-2", "m-3"], cursor_index=1)
        assert compound.is_complete is False


# ---------------------------------------------------------------------------
# remaining_count
# ---------------------------------------------------------------------------


class TestRemainingCount:
    def test_empty_compound(self) -> None:
        compound = Compound()
        assert compound.remaining_count == 0

    def test_all_remaining(self) -> None:
        compound = Compound(molecules=["m-1", "m-2", "m-3"])
        assert compound.remaining_count == 3

    def test_some_remaining(self) -> None:
        compound = Compound(molecules=["m-1", "m-2", "m-3"], cursor_index=1)
        assert compound.remaining_count == 2

    def test_none_remaining(self) -> None:
        compound = Compound(molecules=["m-1", "m-2"], cursor_index=2)
        assert compound.remaining_count == 0

    def test_cursor_past_end(self) -> None:
        compound = Compound(molecules=["m-1"], cursor_index=5)
        assert compound.remaining_count == 0

    def test_single_molecule_at_start(self) -> None:
        compound = Compound(molecules=["m-1"])
        assert compound.remaining_count == 1


# ---------------------------------------------------------------------------
# Traversal integration
# ---------------------------------------------------------------------------


class TestTraversalIntegration:
    def test_full_traversal(self) -> None:
        """Walk through the entire chain collecting current molecules."""
        compound = Compound(molecules=["m-1", "m-2", "m-3"])
        visited: list[str | None] = []

        while not compound.is_complete:
            visited.append(compound.current_molecule)
            compound.advance_cursor()

        assert visited == ["m-1", "m-2", "m-3"]
        assert compound.current_molecule is None
        assert compound.remaining_count == 0

    def test_single_molecule_traversal(self) -> None:
        compound = Compound(molecules=["only"])
        assert compound.current_molecule == "only"
        assert compound.next_molecule is None
        assert compound.remaining_count == 1

        compound.advance_cursor()
        assert compound.is_complete is True
        assert compound.current_molecule is None
        assert compound.remaining_count == 0

    def test_remaining_decrements_on_advance(self) -> None:
        compound = Compound(molecules=["m-1", "m-2", "m-3"])
        assert compound.remaining_count == 3
        compound.advance_cursor()
        assert compound.remaining_count == 2
        compound.advance_cursor()
        assert compound.remaining_count == 1
        compound.advance_cursor()
        assert compound.remaining_count == 0
