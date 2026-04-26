"""Tests for Status enum and failure keywords."""

import pytest

from choochoo.domain.status import FAILURE_KEYWORDS, Status, is_failure_keyword


class TestStatusSubsets:
    def test_molecule_statuses_contains_open_in_progress_closed(self) -> None:
        expected = {Status.OPEN, Status.IN_PROGRESS, Status.CLOSED}
        assert Status.molecule_statuses() == expected

    def test_step_statuses_contains_all_five(self) -> None:
        expected = {
            Status.OPEN,
            Status.IN_PROGRESS,
            Status.BLOCKED,
            Status.DEFERRED,
            Status.CLOSED,
        }
        assert Status.step_statuses() == expected

    def test_molecule_statuses_is_subset_of_step_statuses(self) -> None:
        assert Status.molecule_statuses() < Status.step_statuses()

    def test_blocked_not_in_molecule_statuses(self) -> None:
        assert Status.BLOCKED not in Status.molecule_statuses()

    def test_deferred_not_in_molecule_statuses(self) -> None:
        assert Status.DEFERRED not in Status.molecule_statuses()


class TestStatusFromString:
    def test_lowercase(self) -> None:
        assert Status.from_string("open") is Status.OPEN

    def test_uppercase(self) -> None:
        assert Status.from_string("OPEN") is Status.OPEN

    def test_mixed_case(self) -> None:
        assert Status.from_string("In_Progress") is Status.IN_PROGRESS

    def test_with_whitespace(self) -> None:
        assert Status.from_string("  blocked  ") is Status.BLOCKED

    def test_invalid_raises_value_error(self) -> None:
        with pytest.raises(ValueError, match="Invalid status"):
            Status.from_string("nonexistent")


class TestFailureKeywords:
    def test_failure_keywords_has_six_members(self) -> None:
        assert len(FAILURE_KEYWORDS) == 6

    def test_expected_keywords_present(self) -> None:
        expected = {"blocked", "escalated", "deferred", "abandoned", "error", "timeout"}
        assert FAILURE_KEYWORDS == expected

    def test_failure_keywords_is_frozenset(self) -> None:
        assert isinstance(FAILURE_KEYWORDS, frozenset)


class TestIsFailureKeyword:
    @pytest.mark.parametrize(
        "word",
        ["blocked", "escalated", "deferred", "abandoned", "error", "timeout"],
    )
    def test_all_keywords_detected(self, word: str) -> None:
        assert is_failure_keyword(word) is True

    def test_case_insensitive_upper(self) -> None:
        assert is_failure_keyword("BLOCKED") is True

    def test_case_insensitive_mixed(self) -> None:
        assert is_failure_keyword("Escalated") is True

    def test_with_whitespace(self) -> None:
        assert is_failure_keyword("  timeout  ") is True

    def test_non_keyword_returns_false(self) -> None:
        assert is_failure_keyword("success") is False

    def test_empty_string_returns_false(self) -> None:
        assert is_failure_keyword("") is False
