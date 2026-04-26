"""Tests for InspectorResult domain model."""

from typing import Any

from choochoo.domain.inspector_result import (
    InspectorResult,
    Passed,
    Rejected,
    VerificationFailed,
    VoteRecorded,
    VoteThresholdReached,
)

# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------


class TestPassed:
    def test_construction(self) -> None:
        result = Passed()
        assert isinstance(result, Passed)

    def test_is_inspector_result(self) -> None:
        result: InspectorResult = Passed()
        assert isinstance(result, Passed)

    def test_frozen(self) -> None:
        result = Passed()
        try:
            result.x = 1  # type: ignore[attr-defined]
            assert False, "Should have raised"
        except AttributeError:
            pass


class TestVerificationFailed:
    def test_construction(self) -> None:
        result = VerificationFailed(errors=["err1", "err2"], retry_count=3)
        assert result.errors == ["err1", "err2"]
        assert result.retry_count == 3

    def test_empty_errors(self) -> None:
        result = VerificationFailed(errors=[], retry_count=0)
        assert result.errors == []
        assert result.retry_count == 0

    def test_single_error(self) -> None:
        result = VerificationFailed(errors=["only error"], retry_count=1)
        assert result.errors == ["only error"]
        assert result.retry_count == 1


class TestRejected:
    def test_construction(self) -> None:
        result = Rejected(retry_count=5)
        assert result.retry_count == 5

    def test_zero_retries(self) -> None:
        result = Rejected(retry_count=0)
        assert result.retry_count == 0


class TestVoteRecorded:
    def test_construction(self) -> None:
        result = VoteRecorded(vote_count=2, threshold=3)
        assert result.vote_count == 2
        assert result.threshold == 3

    def test_vote_below_threshold(self) -> None:
        result = VoteRecorded(vote_count=1, threshold=5)
        assert result.vote_count < result.threshold


class TestVoteThresholdReached:
    def test_construction(self) -> None:
        result = VoteThresholdReached(vote_count=3)
        assert result.vote_count == 3


# ---------------------------------------------------------------------------
# Equality (frozen dataclasses get __eq__ for free)
# ---------------------------------------------------------------------------


class TestEquality:
    def test_passed_equality(self) -> None:
        assert Passed() == Passed()

    def test_verification_failed_equality(self) -> None:
        a = VerificationFailed(errors=["e"], retry_count=1)
        b = VerificationFailed(errors=["e"], retry_count=1)
        assert a == b

    def test_verification_failed_inequality(self) -> None:
        a = VerificationFailed(errors=["e"], retry_count=1)
        b = VerificationFailed(errors=["e"], retry_count=2)
        assert a != b

    def test_rejected_equality(self) -> None:
        assert Rejected(retry_count=3) == Rejected(retry_count=3)

    def test_vote_recorded_equality(self) -> None:
        assert VoteRecorded(vote_count=2, threshold=3) == VoteRecorded(
            vote_count=2, threshold=3
        )

    def test_vote_threshold_reached_equality(self) -> None:
        assert VoteThresholdReached(vote_count=5) == VoteThresholdReached(vote_count=5)

    def test_different_types_not_equal(self) -> None:
        result: Any = Passed()
        assert result != Rejected(retry_count=0)
