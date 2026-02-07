"""Tests for iteration_result module."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from choochoo.iteration_result import IterationResult, Outcome


class TestOutcomeEnum:
    """Outcome enum has the expected values."""

    def test_done(self) -> None:
        assert Outcome.DONE.value == "done"

    def test_not_done(self) -> None:
        assert Outcome.NOT_DONE.value == "not_done"

    def test_blocked(self) -> None:
        assert Outcome.BLOCKED.value == "blocked"

    def test_from_string(self) -> None:
        assert Outcome("done") is Outcome.DONE
        assert Outcome("not_done") is Outcome.NOT_DONE
        assert Outcome("blocked") is Outcome.BLOCKED

    def test_unknown_value_raises(self) -> None:
        with pytest.raises(ValueError):
            Outcome("unknown")


class TestIterationResultFromFile:
    """IterationResult.from_file parses valid JSON correctly."""

    def _write_result(self, path: Path, data: dict) -> Path:  # noqa: ANN001
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def test_full_result(self, tmp_path: Path) -> None:
        f = self._write_result(
            tmp_path / "result.json",
            {
                "bead_id": "choo-mol-net",
                "outcome": "done",
                "steps_completed": ["bearings", "implement", "verify"],
                "files_changed": ["src/foo.py", "tests/test_foo.py"],
                "commit_message": "feat: add foo",
                "notes": "[LEARNING] something useful",
            },
        )
        result = IterationResult.from_file(f)
        assert result is not None
        assert result.bead_id == "choo-mol-net"
        assert result.outcome is Outcome.DONE
        assert result.steps_completed == ["bearings", "implement", "verify"]
        assert result.files_changed == ["src/foo.py", "tests/test_foo.py"]
        assert result.commit_message == "feat: add foo"
        assert result.notes == "[LEARNING] something useful"

    def test_minimal_result(self, tmp_path: Path) -> None:
        f = self._write_result(
            tmp_path / "result.json",
            {"bead_id": "abc", "outcome": "blocked"},
        )
        result = IterationResult.from_file(f)
        assert result is not None
        assert result.bead_id == "abc"
        assert result.outcome is Outcome.BLOCKED
        assert result.steps_completed == []
        assert result.files_changed == []
        assert result.commit_message == ""
        assert result.notes == ""

    def test_missing_file_returns_none(self, tmp_path: Path) -> None:
        result = IterationResult.from_file(tmp_path / "missing.json")
        assert result is None

    def test_invalid_json_returns_none(self, tmp_path: Path) -> None:
        f = tmp_path / "bad.json"
        f.write_text("not json {{{", encoding="utf-8")
        result = IterationResult.from_file(f)
        assert result is None

    def test_non_object_json_returns_none(self, tmp_path: Path) -> None:
        f = tmp_path / "array.json"
        f.write_text("[1, 2, 3]", encoding="utf-8")
        result = IterationResult.from_file(f)
        assert result is None

    def test_missing_bead_id_raises(self, tmp_path: Path) -> None:
        f = self._write_result(tmp_path / "result.json", {"outcome": "done"})
        with pytest.raises(ValueError, match="bead_id"):
            IterationResult.from_file(f)

    def test_empty_bead_id_raises(self, tmp_path: Path) -> None:
        f = self._write_result(tmp_path / "result.json", {"bead_id": "", "outcome": "done"})
        with pytest.raises(ValueError, match="bead_id"):
            IterationResult.from_file(f)

    def test_unknown_outcome_raises(self, tmp_path: Path) -> None:
        f = self._write_result(
            tmp_path / "result.json",
            {"bead_id": "abc", "outcome": "exploded"},
        )
        with pytest.raises(ValueError, match="unknown outcome"):
            IterationResult.from_file(f)

    def test_not_done_outcome(self, tmp_path: Path) -> None:
        f = self._write_result(
            tmp_path / "result.json",
            {"bead_id": "abc", "outcome": "not_done"},
        )
        result = IterationResult.from_file(f)
        assert result is not None
        assert result.outcome is Outcome.NOT_DONE


class TestResultPath:
    """result_path constructs the expected file path."""

    def test_basic(self) -> None:
        p = IterationResult.result_path("/tmp/out", "choo-mol-net")
        assert p == Path("/tmp/out/iteration-result-choo-mol-net.json")

    def test_with_path_object(self, tmp_path: Path) -> None:
        p = IterationResult.result_path(tmp_path, "abc")
        assert p == tmp_path / "iteration-result-abc.json"


class TestFrozen:
    """IterationResult is immutable."""

    def test_cannot_mutate(self) -> None:
        result = IterationResult(bead_id="a", outcome=Outcome.DONE)
        with pytest.raises(AttributeError):
            result.bead_id = "b"  # type: ignore[misc]
