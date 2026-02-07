"""Tests for the backend registry in choochoo.backends."""

from __future__ import annotations

import pytest

from choochoo.backends import ClaudeBackend, CodexBackend, get_backend
from choochoo.backends.claude import ClaudeBackend as DirectClaudeBackend
from choochoo.backends.codex import CodexBackend as DirectCodexBackend


class TestGetBackendClaude:
    """Tests for get_backend returning ClaudeBackend."""

    def test_returns_claude_backend_instance(self) -> None:
        """get_backend('claude') returns a ClaudeBackend instance."""
        backend = get_backend("claude")
        assert isinstance(backend, ClaudeBackend)

    def test_returns_new_instance_each_call(self) -> None:
        """get_backend('claude') returns a fresh instance each time."""
        a = get_backend("claude")
        b = get_backend("claude")
        assert a is not b


class TestGetBackendCursor:
    """Tests for get_backend returning CursorBackend (if available)."""

    def test_returns_cursor_backend_if_available(self) -> None:
        """get_backend('cursor') returns CursorBackend when the module exists."""
        try:
            from choochoo.backends.cursor import CursorBackend  # type: ignore[import-not-found]
        except ModuleNotFoundError:
            pytest.skip("CursorBackend not yet implemented")
        backend = get_backend("cursor")
        assert isinstance(backend, CursorBackend)


class TestGetBackendCodex:
    """Tests for get_backend returning CodexBackend."""

    def test_returns_codex_backend_instance(self) -> None:
        """get_backend('codex') returns a CodexBackend instance."""
        backend = get_backend("codex")
        assert isinstance(backend, CodexBackend)


class TestGetBackendUnknown:
    """Tests for unknown backend names raising ValueError."""

    def test_raises_value_error(self) -> None:
        """get_backend raises ValueError for an unknown name."""
        with pytest.raises(ValueError, match="Unknown backend"):
            get_backend("nonexistent")

    def test_error_message_includes_name(self) -> None:
        """The error message includes the unknown backend name."""
        with pytest.raises(ValueError, match="'nonexistent'"):
            get_backend("nonexistent")

    def test_error_message_lists_available(self) -> None:
        """The error message lists available backends."""
        with pytest.raises(ValueError, match="claude"):
            get_backend("nonexistent")


class TestBackendImportability:
    """Tests that backend classes are importable from the package."""

    def test_claude_backend_importable_from_package(self) -> None:
        """ClaudeBackend can be imported from choochoo.backends."""
        assert ClaudeBackend is DirectClaudeBackend

    def test_codex_backend_importable_from_package(self) -> None:
        """CodexBackend can be imported from choochoo.backends."""
        assert CodexBackend is DirectCodexBackend

    def test_get_backend_in_public_api(self) -> None:
        """get_backend is listed in __all__."""
        from choochoo import backends

        assert "get_backend" in backends.__all__

    def test_claude_backend_in_public_api(self) -> None:
        """ClaudeBackend is listed in __all__."""
        from choochoo import backends

        assert "ClaudeBackend" in backends.__all__

    def test_codex_backend_in_public_api(self) -> None:
        """CodexBackend is listed in __all__."""
        from choochoo import backends

        assert "CodexBackend" in backends.__all__
