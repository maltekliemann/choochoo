"""Tests for RefineryResult domain model."""

from typing import Any

from choochoo.domain.refinery_result import (
    MergeConflict,
    Merged,
    RefineryResult,
)

# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------


class TestMerged:
    def test_construction(self) -> None:
        result = Merged(commit_sha="abc123def")
        assert result.commit_sha == "abc123def"

    def test_is_refinery_result(self) -> None:
        result: RefineryResult = Merged(commit_sha="abc")
        assert isinstance(result, Merged)

    def test_full_sha(self) -> None:
        sha = "a" * 40
        result = Merged(commit_sha=sha)
        assert result.commit_sha == sha

    def test_frozen(self) -> None:
        result = Merged(commit_sha="abc")
        try:
            result.commit_sha = "def"  # type: ignore[misc]
            assert False, "Should have raised"
        except AttributeError:
            pass


class TestMergeConflict:
    def test_construction(self) -> None:
        result = MergeConflict(error="conflict in file.py")
        assert result.error == "conflict in file.py"

    def test_empty_error(self) -> None:
        result = MergeConflict(error="")
        assert result.error == ""


# ---------------------------------------------------------------------------
# Equality
# ---------------------------------------------------------------------------


class TestEquality:
    def test_merged_equality(self) -> None:
        assert Merged(commit_sha="abc") == Merged(commit_sha="abc")

    def test_merged_inequality(self) -> None:
        assert Merged(commit_sha="abc") != Merged(commit_sha="def")

    def test_merge_conflict_equality(self) -> None:
        assert MergeConflict(error="e") == MergeConflict(error="e")

    def test_merge_conflict_inequality(self) -> None:
        assert MergeConflict(error="e1") != MergeConflict(error="e2")

    def test_different_types_not_equal(self) -> None:
        result: Any = Merged(commit_sha="abc")
        assert result != MergeConflict(error="abc")
