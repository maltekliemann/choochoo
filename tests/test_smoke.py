"""Smoke tests for the Choo Choo runner."""

from unittest.mock import AsyncMock, patch

import pytest
from click.testing import CliRunner

from choochoo.exceptions import AdapterError, ApplicationError, ChooChooError
from choochoo.infra.cli.main import main


def _noop_run_async() -> AsyncMock:
    """Return an AsyncMock that resolves to None (no-op runner loop)."""
    return AsyncMock(return_value=None)


class TestCli:
    def test_main_invokes_run(self) -> None:
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            result = runner.invoke(main)
        assert result.exit_code == 0


class TestExceptionHierarchy:
    def test_choochoo_error_is_base(self) -> None:
        assert issubclass(ApplicationError, ChooChooError)
        assert issubclass(AdapterError, ChooChooError)

    def test_application_error_is_catchable_as_base(self) -> None:
        with pytest.raises(ChooChooError):
            raise ApplicationError("test")

    def test_adapter_error_is_catchable_as_base(self) -> None:
        with pytest.raises(ChooChooError):
            raise AdapterError("test")
