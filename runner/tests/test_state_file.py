"""Tests for state_file module."""

from __future__ import annotations

from pathlib import Path

import pytest

from choochoo.state_file import StateFile


class TestRead:
    """StateFile.read parses state files correctly."""

    def test_full_state_file(self, tmp_path: Path) -> None:
        f = tmp_path / "state.md"
        f.write_text(
            "<!-- choochoo-state commit:abc1234 timestamp:2026-01-31T12:00:00Z -->\n"
            "\n"
            "## Environment\n"
            "- venv: runner/.venv\n",
            encoding="utf-8",
        )
        state = StateFile.read(f)
        assert state is not None
        assert state.commit_hash == "abc1234"
        assert state.timestamp == "2026-01-31T12:00:00Z"
        assert "## Environment" in state.body
        assert "runner/.venv" in state.body

    def test_empty_body(self, tmp_path: Path) -> None:
        f = tmp_path / "state.md"
        f.write_text(
            "<!-- choochoo-state commit:def5678 timestamp:2026-01-31T12:00:00Z -->\n",
            encoding="utf-8",
        )
        state = StateFile.read(f)
        assert state is not None
        assert state.commit_hash == "def5678"
        assert state.body == ""

    def test_missing_file_returns_none(self, tmp_path: Path) -> None:
        result = StateFile.read(tmp_path / "missing.md")
        assert result is None

    def test_no_header_raises(self, tmp_path: Path) -> None:
        f = tmp_path / "state.md"
        f.write_text("Just some markdown\n", encoding="utf-8")
        with pytest.raises(ValueError, match="missing or invalid header"):
            StateFile.read(f)


class TestCreateEmpty:
    """StateFile.create_empty creates a minimal state."""

    def test_creates_with_hash(self) -> None:
        state = StateFile.create_empty("abc1234")
        assert state.commit_hash == "abc1234"
        assert state.body == ""
        assert state.timestamp  # non-empty


class TestWrite:
    """StateFile.write creates the expected file format."""

    def test_roundtrip(self, tmp_path: Path) -> None:
        f = tmp_path / "state.md"
        original = StateFile(
            commit_hash="abc1234",
            timestamp="2026-01-31T12:00:00Z",
            body="## Notes\n- something\n",
        )
        original.write(f)
        loaded = StateFile.read(f)
        assert loaded is not None
        assert loaded.commit_hash == "abc1234"
        assert loaded.timestamp == "2026-01-31T12:00:00Z"
        assert "## Notes" in loaded.body

    def test_creates_parent_dirs(self, tmp_path: Path) -> None:
        f = tmp_path / "deep" / "nested" / "state.md"
        state = StateFile.create_empty("abc")
        state.write(f)
        assert f.is_file()

    def test_empty_body(self, tmp_path: Path) -> None:
        f = tmp_path / "state.md"
        state = StateFile(commit_hash="abc", timestamp="ts", body="")
        state.write(f)
        content = f.read_text(encoding="utf-8")
        assert "commit:abc" in content
        assert content.count("\n") >= 1  # at least header line


class TestUpdateCommitHash:
    """update_commit_hash updates only the header."""

    def test_preserves_body(self, tmp_path: Path) -> None:
        f = tmp_path / "state.md"
        state = StateFile(
            commit_hash="old_hash",
            timestamp="2026-01-01T00:00:00Z",
            body="## Body\nKeep this content\n",
        )
        state.write(f)

        state.update_commit_hash(f, "new_hash")
        loaded = StateFile.read(f)
        assert loaded is not None
        assert loaded.commit_hash == "new_hash"
        assert "Keep this content" in loaded.body

    def test_updates_timestamp(self, tmp_path: Path) -> None:
        f = tmp_path / "state.md"
        state = StateFile(commit_hash="old", timestamp="2020-01-01T00:00:00Z", body="")
        state.write(f)

        state.update_commit_hash(f, "new")
        loaded = StateFile.read(f)
        assert loaded is not None
        assert loaded.timestamp != "2020-01-01T00:00:00Z"

    def test_missing_file_warns(self, tmp_path: Path) -> None:
        state = StateFile(commit_hash="x", timestamp="ts", body="")
        # Should not raise, just log a warning
        state.update_commit_hash(tmp_path / "missing.md", "new_hash")
