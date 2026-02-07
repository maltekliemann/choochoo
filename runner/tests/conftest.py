"""Shared fixtures for choochoo tests."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from click.testing import CliRunner


@pytest.fixture(autouse=True)
def _chdir_tmp(tmp_path: Path) -> Iterator[None]:
    """Run every test from an isolated temp directory.

    This prevents tests from reading/writing relative paths (state files,
    result files, etc.) inside the real project tree.
    """
    old = os.getcwd()
    os.chdir(tmp_path)
    try:
        yield
    finally:
        os.chdir(old)


@pytest.fixture
def cli_runner() -> CliRunner:
    """Provide a Click CliRunner for invoking CLI commands."""
    return CliRunner()
