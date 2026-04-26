"""Shared fixtures for integration tests against real ``bd`` and ``git`` binaries.

Each test gets a fresh temp directory with an initialized git repo and beads
database.  Fixtures are function-scoped for isolation.

These tests require ``bd`` and ``git`` on PATH.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest


def _has_binary(name: str) -> bool:
    return shutil.which(name) is not None


requires_bd = pytest.mark.skipif(
    not _has_binary("bd"), reason="bd binary not found on PATH"
)
requires_git = pytest.mark.skipif(
    not _has_binary("git"), reason="git binary not found on PATH"
)


# ---------------------------------------------------------------------------
# Subprocess helpers
# ---------------------------------------------------------------------------


def git(cwd: Path, *args: str) -> str:
    """Run ``git <args>`` and return stdout.  Raises on failure."""
    result = subprocess.run(
        ["git", *args],
        capture_output=True,
        text=True,
        cwd=str(cwd),
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"git {' '.join(args)} failed (exit {result.returncode}):\n{result.stderr}"
        )
    return result.stdout


def bd(cwd: Path, *args: str) -> str:
    """Run ``bd <args>`` and return stdout.  Raises on failure."""
    result = subprocess.run(
        ["bd", *args],
        capture_output=True,
        text=True,
        cwd=str(cwd),
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"bd {' '.join(args)} failed (exit {result.returncode}):\n{result.stderr}"
        )
    return result.stdout


def bd_json(cwd: Path, *args: str) -> object:
    """Run ``bd <args> --json`` and return parsed JSON."""
    stdout = bd(cwd, *args, "--json")
    return json.loads(stdout.strip())


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def git_repo(tmp_path: Path) -> Path:
    """Fresh temp directory with an initialized git repo and initial commit.

    Uses ``tmp_path`` directly so that each test gets a unique dolt database
    name (derived from the directory name by ``bd init``).
    """
    git(tmp_path, "init", "-b", "main")
    git(tmp_path, "config", "user.email", "test@choochoo.dev")
    git(tmp_path, "config", "user.name", "Integration Test")

    (tmp_path / "README.md").write_text("# Integration test repo\n")
    git(tmp_path, "add", "README.md")
    git(tmp_path, "commit", "-m", "initial commit")

    return tmp_path


@pytest.fixture()
def bd_repo(git_repo: Path) -> Path:
    """Git repo with ``bd init`` — has both git and beads database."""
    bd(git_repo, "init")
    return git_repo


@pytest.fixture()
def bd_repo_with_formula(bd_repo: Path) -> Path:
    """bd repo with a minimal choochoo formula installed."""
    formula_dir = bd_repo / ".beads" / "formulas"
    formula_dir.mkdir(parents=True, exist_ok=True)

    formula = formula_dir / "choochoo.formula.toml"
    formula.write_text(
        'formula = "choochoo"\n'
        'description = "Test: {{title}}\\n\\n{{task}}"\n'
        "version = 2\n"
        'type = "workflow"\n'
        "\n"
        "[vars.title]\n"
        'description = "Title"\n'
        "required = true\n"
        "\n"
        "[vars.task]\n"
        'description = "Task"\n'
        "required = true\n"
        "\n"
        "[[steps]]\n"
        'id = "implement"\n'
        'title = "Implement {{title}}"\n'
        'assignee = "ralph-subagent-implement"\n'
        'labels = ["ralph-step", "implement"]\n'
        'description = "Implement the task."\n'
        "\n"
        "[[steps]]\n"
        'id = "verify"\n'
        'title = "Verify {{title}}"\n'
        'assignee = "ralph-subagent-verify"\n'
        'labels = ["ralph-step", "verify"]\n'
        'needs = ["implement"]\n'
        'description = "Verify the task."\n'
    )

    return bd_repo


def pour_molecule(cwd: Path, title: str, task: str = "Do the thing") -> str:
    """Pour a molecule and return its root bead ID."""
    data = bd_json(
        cwd,
        "mol",
        "pour",
        "choochoo",
        "--var",
        f"title={title}",
        "--var",
        f"task={task}",
    )
    if isinstance(data, dict):
        return str(
            data.get(
                "new_epic_id",
                data.get("id", data.get("root_id", data.get("bead_id", ""))),
            )
        )
    if isinstance(data, list) and data:
        first = data[0]
        if isinstance(first, dict):
            return str(
                first.get("new_epic_id", first.get("id", first.get("root_id", "")))
            )
        return str(first)
    return str(data)
