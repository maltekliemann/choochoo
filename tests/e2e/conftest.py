"""E2E test infrastructure: fixtures and assertion helpers.

Each test gets a fresh ``tempfile.mkdtemp()`` with an initialized git repo,
``bd init``, and a choochoo formula.  The mock backend is the default so
tests are fast, free, and deterministic.

Fixtures are **function-scoped** (fresh state per test).

Markers:

- ``@pytest.mark.mock_only`` — skipped when ``--backend`` is not ``mock``.
- ``@pytest.mark.real_backend`` — skipped when ``--backend`` is ``mock``.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol

import pytest

# ---------------------------------------------------------------------------
# Result type returned by run_choochoo
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RunResult:
    """Captured output from a ``choochoo`` CLI invocation."""

    exit_code: int
    stdout: str
    stderr: str


# ---------------------------------------------------------------------------
# Backend parameterization
# ---------------------------------------------------------------------------


def pytest_addoption(parser: pytest.Parser) -> None:
    """Register ``--backend`` CLI flag for e2e tests."""
    parser.addoption(
        "--backend",
        action="store",
        default="mock",
        choices=["mock", "claude", "codex", "cursor"],
        help="Agent backend to use for e2e tests (default: mock).",
    )


def pytest_collection_modifyitems(
    config: pytest.Config,
    items: list[pytest.Item],
) -> None:
    """Auto-skip tests based on ``--backend`` and marker annotations.

    - ``@pytest.mark.mock_only`` tests are skipped when backend != mock.
    - ``@pytest.mark.real_backend`` tests are skipped when backend == mock.
    """
    backend_value: str = config.getoption("--backend")
    is_mock = backend_value == "mock"

    skip_not_mock = pytest.mark.skip(
        reason=f"mock_only: skipped for --backend {backend_value}",
    )
    skip_mock = pytest.mark.skip(
        reason="real_backend: skipped for --backend mock",
    )

    for item in items:
        if "mock_only" in item.keywords and not is_mock:
            item.add_marker(skip_not_mock)
        elif "real_backend" in item.keywords and is_mock:
            item.add_marker(skip_mock)


@pytest.fixture(scope="session")
def backend(request: pytest.FixtureRequest) -> str:
    """Return the selected backend name from ``--backend``."""
    value: str = request.config.getoption("--backend")
    return value


# ---------------------------------------------------------------------------
# Dolt server (Docker)
# ---------------------------------------------------------------------------

DOLT_CONTAINER = "choochoo-dolt"
DOLT_PORT = int(os.environ.get("CHOOCHOO_E2E_DOLT_PORT", "3307"))


@pytest.fixture(scope="session", autouse=True)
def _dolt_server() -> None:
    """Ensure a dolt-sql-server Docker container is running on DOLT_PORT.

    Starts the container if it isn't already running.  The container is
    intentionally **not** torn down so you can inspect the databases after
    a test run.  Run ``docker rm -f choochoo-dolt`` to clean up manually.

    When running inside the e2e Docker container, ``CHOOCHOO_E2E_DOLT_PORT``
    is already set and dolt is already running — skip all Docker management.
    """
    if os.environ.get("CHOOCHOO_E2E_DOLT_PORT"):
        return

    # Already running?
    try:
        probe = subprocess.run(
            ["docker", "inspect", "-f", "{{.State.Running}}", DOLT_CONTAINER],
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:
        pytest.fail(
            "docker not found on PATH. "
            "E2E tests need a dolt server. Either:\n"
            "  1. Install Docker and run: just e2e\n"
            "  2. Use the e2e container: just e2e-docker\n"
            "  3. Set CHOOCHOO_E2E_DOLT_PORT if dolt is already running"
        )
    if probe.returncode == 0 and probe.stdout.strip() == "true":
        return

    # Remove stale stopped container if any
    subprocess.run(
        ["docker", "rm", "--force", DOLT_CONTAINER],
        capture_output=True,
    )

    result = subprocess.run(
        [
            "docker",
            "run",
            "--detach",
            "--name",
            DOLT_CONTAINER,
            "-e",
            "DOLT_ROOT_HOST=%",
            "-p",
            f"{DOLT_PORT}:3306",
            "dolthub/dolt-sql-server:latest",
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        pytest.fail(
            f"Could not start dolt container: {result.stderr.strip()}\n"
            "Use 'just e2e-docker' to run e2e tests inside a container instead."
        )

    # Wait for the server to accept connections
    for _ in range(30):
        time.sleep(0.5)
        check = subprocess.run(
            ["docker", "logs", DOLT_CONTAINER],
            capture_output=True,
            text=True,
        )
        if (
            "Ready for connections" in check.stderr
            or "Ready for connections" in check.stdout
        ):
            return
    pytest.fail("Dolt container did not become ready within 15 seconds")


# ---------------------------------------------------------------------------
# Core fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def e2e_dir(tmp_path: Path) -> Path:
    """Fresh temp directory with initialized git repo + ``bd init``.

    The directory contains an initial commit so that ``git`` commands
    like ``git branch`` and ``git worktree`` work correctly.
    """
    d = tmp_path

    # Initialize a git repo with an initial commit
    _git(d, "init", "-b", "main")
    _git(d, "config", "user.email", "test@choochoo.dev")
    _git(d, "config", "user.name", "E2E Test")

    # Create initial files and commit so HEAD exists.
    (d / "README.md").write_text("# E2E test repo\n")

    # CLAUDE.md gives real agents the beads workflow context.
    # The runner prompt is just the molecule bead ID — the agent must
    # query bd to discover its task (per PRD §Context Injection).
    (d / "CLAUDE.md").write_text(
        "# Beads Workflow\n\n"
        "This project uses beads (`bd`) for task tracking.\n"
        "Your prompt is a **bead ID**. To discover your task:\n\n"
        "1. `bd show <your-prompt> --json` — read the task\n"
        "2. `bd show <your-prompt> --json | jq '.dependents'`"
        " — find the step bead IDs\n"
        "3. Do the work described in the task description\n"
        "4. Commit your changes: `git add -A && git commit --no-verify"
        ' -m "done"`\n'
        "5. Follow the task description for how to handle each step\n\n"
        "Important:\n"
        "- Your prompt IS a bead ID — run `bd show <prompt>` first\n"
        ""
        "- Follow the task description exactly\n"
        "- Do NOT try to fix verification failures — verification is "
        "handled externally by the runner\n"
    )

    _git(d, "add", "README.md", "CLAUDE.md")
    _git(d, "commit", "-m", "initial commit")

    # Initialize beads against the Docker dolt server
    _bd(d, "init", "--server-port", str(DOLT_PORT))

    return d


@pytest.fixture()
def choochoo_formula(e2e_dir: Path) -> Path:
    """Install the choochoo test formula into the e2e repo's ``.beads/formulas/``.

    Returns the path to the installed formula file.
    """
    formula_dir = e2e_dir / ".beads" / "formulas"
    formula_dir.mkdir(parents=True, exist_ok=True)

    # Use the real choochoo formula from the project
    project_formula = (
        Path(__file__).resolve().parents[3]
        / ".beads"
        / "formulas"
        / "choochoo.formula.toml"
    )
    dest = formula_dir / "choochoo.formula.toml"

    if project_formula.exists():
        shutil.copy2(project_formula, dest)
    else:
        # Fallback: write a minimal test formula
        dest.write_text(_MINIMAL_FORMULA)

    return dest


_MINIMAL_FORMULA = """\
formula = "choochoo"
description = "Test formula: {{title}}\\n\\n{{task}}"
version = 2
type = "workflow"

[vars.title]
description = "Short title"
required = true

[vars.task]
description = "Task description"
required = true

[vars.category]
description = "Category"
required = false
default = "functional"

[[steps]]
id = "implement"
title = "Implement {{title}}"
assignee = "ralph-subagent-implement"
labels = ["ralph-step", "implement"]
description = "Implement the task."

[[steps]]
id = "verify"
title = "Verify {{title}}"
assignee = "ralph-subagent-verify"
labels = ["ralph-step", "verify"]
needs = ["implement"]
description = "Verify the task."
"""


class PourMoleculeFunc(Protocol):
    """Signature for the ``pour_molecule`` fixture callable."""

    def __call__(
        self,
        title: str,
        description: str,
        acceptance_criteria: str = "",
        formula: str | None = None,
    ) -> str: ...


@pytest.fixture()
def pour_molecule(
    e2e_dir: Path,
    choochoo_formula: Path,
) -> PourMoleculeFunc:
    """Return a callable that pours a molecule and returns the root bead ID.

    Parameters
    ----------
    title:
        Molecule title.
    description:
        Molecule description (drives agent behavior in e2e tests).
    acceptance_criteria:
        Optional acceptance criteria text.
    formula:
        Formula name to use.  Defaults to ``"choochoo"``.

    Returns
    -------
    str
        The root bead ID of the poured molecule.
    """

    def _pour(
        title: str,
        description: str,
        acceptance_criteria: str = "",
        formula: str | None = None,
    ) -> str:
        formula_name = formula or "choochoo"

        # Build the task variable content
        task_text = description
        if acceptance_criteria:
            task_text += f"\n\n**Acceptance Criteria:** {acceptance_criteria}"

        result = _bd_capture(
            e2e_dir,
            "mol",
            "pour",
            formula_name,
            "--var",
            f"title={title}",
            "--var",
            f"task={task_text}",
            "--json",
        )
        data = json.loads(result)

        # bd mol pour --json returns:
        # {"new_epic_id": "<root-id>", "id_mapping": {...}, ...}
        if isinstance(data, dict):
            root_id = data.get(
                "new_epic_id",
                data.get("id", data.get("root_id", data.get("bead_id", ""))),
            )
            return str(root_id)
        if isinstance(data, list) and data:
            first = data[0]
            if isinstance(first, dict):
                return str(
                    first.get(
                        "new_epic_id",
                        first.get("id", first.get("root_id", "")),
                    )
                )
            return str(first)
        return str(data)

    return _pour


class PourCompoundFunc(Protocol):
    """Signature for the ``pour_compound`` fixture callable."""

    def __call__(
        self,
        molecules: list[dict[str, str]],
    ) -> list[str]: ...


@pytest.fixture()
def pour_compound(
    pour_molecule: PourMoleculeFunc,
    e2e_dir: Path,
) -> PourCompoundFunc:
    """Pour multiple molecules and chain them with ``blocks`` dependencies.

    Parameters
    ----------
    molecules:
        A list of dicts, each with keys ``title``, ``description``,
        and optionally ``acceptance_criteria`` and ``formula``.

    Returns
    -------
    list[str]
        The root bead IDs of the poured molecules, in order.
    """

    def _pour_compound(
        molecules: list[dict[str, str]],
    ) -> list[str]:
        mol_ids: list[str] = []
        for mol in molecules:
            mol_id = pour_molecule(
                title=mol["title"],
                description=mol["description"],
                acceptance_criteria=mol.get("acceptance_criteria", ""),
                formula=mol.get("formula"),
            )
            mol_ids.append(mol_id)

        # Chain molecules: each molecule blocks the next one
        for i in range(len(mol_ids) - 1):
            _bd(
                e2e_dir,
                "dep",
                "add",
                mol_ids[i + 1],
                mol_ids[i],
                "--type",
                "blocks",
            )

        return mol_ids

    return _pour_compound


@pytest.fixture()
def run_choochoo(
    e2e_dir: Path,
    backend: str,
) -> Callable[..., RunResult]:
    """Return a callable that invokes the ``choochoo`` CLI against the temp dir.

    Keyword arguments are forwarded as CLI flags (e.g.
    ``run_choochoo(backend="mock", timeout=30)``).

    The callable accepts an optional ``mock_config`` dict that will be
    written to a JSON file and exposed via ``CHOOCHOO_MOCK_CONFIG``.

    Returns
    -------
    RunResult
        Captured exit code, stdout, and stderr.
    """

    def _run(
        *,
        compound: str | None = None,
        mock_config: dict[str, object] | None = None,
        extra_args: list[str] | None = None,
        env: dict[str, str] | None = None,
        **kwargs: object,
    ) -> RunResult:
        args = ["choochoo", "run"]

        # Positional compound argument
        if compound is not None:
            args.append(compound)

        # Use the session-level backend unless overridden
        effective_backend = str(kwargs.pop("backend", backend))
        args.extend(["--backend", effective_backend])

        # Convert keyword arguments to CLI flags
        for key, value in kwargs.items():
            flag = f"--{key.replace('_', '-')}"
            if isinstance(value, bool):
                if value:
                    args.append(flag)
            else:
                args.extend([flag, str(value)])

        if extra_args:
            args.extend(extra_args)

        # Build environment — strip CLAUDECODE so nested claude sessions work
        run_env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}

        if env:
            run_env.update(env)

        # Write mock config if provided
        mock_config_path: Path | None = None
        if mock_config is not None and effective_backend == "mock":
            mock_config_path = e2e_dir / ".mock-config.json"
            mock_config_path.write_text(json.dumps(mock_config))
            run_env["CHOOCHOO_MOCK_CONFIG"] = str(mock_config_path)

        # Set log dir to temp to avoid polluting real dirs
        log_dir = e2e_dir / ".logs"
        log_dir.mkdir(exist_ok=True)
        args.extend(["--log-dir", str(log_dir)])

        # Real backends need longer timeouts (LLM API calls + agent work)
        subprocess_timeout = 120 if backend == "mock" else 600

        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            cwd=str(e2e_dir),
            env=run_env,
            timeout=subprocess_timeout,
        )

        return RunResult(
            exit_code=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
        )

    return _run


# ---------------------------------------------------------------------------
# Assertion helpers
# ---------------------------------------------------------------------------


def assert_bead_status(e2e_dir: Path, bead_id: str, expected_status: str) -> None:
    """Assert that a bead has the expected status via ``bd show --json``.

    Parameters
    ----------
    e2e_dir:
        Path to the e2e test repository.
    bead_id:
        The bead ID to check.
    expected_status:
        Expected status string (e.g. ``"open"``, ``"closed"``, ``"in_progress"``).
    """
    data = _bd_show_json(e2e_dir, bead_id)
    actual = data.get("status", "")
    assert actual == expected_status, (
        f"Bead {bead_id}: expected status {expected_status!r}, got {actual!r}"
    )


def assert_bead_tombstoned(e2e_dir: Path, bead_id: str) -> None:
    """Assert that a bead has been tombstoned (deleted).

    A tombstoned bead should either not be found or produce an error from
    ``bd show``.  After ``bd delete --force``, ``bd show`` may return
    exit 0 with an error message instead of valid bead JSON.
    """
    result = subprocess.run(
        ["bd", "show", bead_id, "--json"],
        capture_output=True,
        text=True,
        cwd=str(e2e_dir),
    )
    if result.returncode != 0:
        # Non-zero exit = bead not found = tombstoned
        return

    stdout = result.stdout.strip()
    if not stdout:
        return

    # bd may print an error message (not JSON) when the bead is deleted
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError:
        # Not valid JSON → bead is gone
        return

    if isinstance(data, list):
        if not data:
            return
        data = data[0]

    if not isinstance(data, dict):
        return

    # If the bead still has a valid status, it's NOT tombstoned
    status = data.get("status", "")
    assert status in (
        "",
        "deleted",
        "tombstoned",
    ), f"Bead {bead_id}: expected tombstoned, got status {status!r}"


def assert_worktree_exists(e2e_dir: Path, path: Path) -> None:
    """Assert that a git worktree exists at the given path."""
    worktrees = _git_capture(e2e_dir, "worktree", "list", "--porcelain")
    paths = [
        line[len("worktree ") :]
        for line in worktrees.splitlines()
        if line.startswith("worktree ")
    ]
    assert str(path) in paths, (
        f"Worktree not found at {path}\nActive worktrees: {paths}"
    )


def assert_worktree_removed(e2e_dir: Path, path: Path) -> None:
    """Assert that no git worktree exists at the given path."""
    worktrees = _git_capture(e2e_dir, "worktree", "list", "--porcelain")
    paths = [
        line[len("worktree ") :]
        for line in worktrees.splitlines()
        if line.startswith("worktree ")
    ]
    assert str(path) not in paths, (
        f"Worktree still exists at {path}\nActive worktrees: {paths}"
    )


def assert_branch_exists(e2e_dir: Path, name: str) -> None:
    """Assert that a git branch with the given name exists."""
    branches = _git_capture(e2e_dir, "branch", "--list", name).strip()
    cleaned = [b.lstrip("* ").strip() for b in branches.splitlines() if b.strip()]
    assert name in cleaned, f"Branch {name!r} not found. Branches: {cleaned}"


def assert_branch_removed(e2e_dir: Path, name: str) -> None:
    """Assert that no git branch with the given name exists."""
    branches = _git_capture(e2e_dir, "branch", "--list", name).strip()
    cleaned = [b.lstrip("* ").strip() for b in branches.splitlines() if b.strip()]
    assert name not in cleaned, f"Branch {name!r} still exists. Branches: {cleaned}"


def assert_log_file_count(
    e2e_dir: Path,
    mol_id: str,
    expected_count: int,
) -> None:
    """Assert that the expected number of NDJSON log files exist for a molecule.

    Log files are named ``<mol_id>-<uuid>.ndjson`` in the log directory.
    """
    log_dir = e2e_dir / ".logs"
    if not log_dir.exists():
        actual = 0
    else:
        pattern = f"{mol_id}-*.ndjson"
        actual = len(list(log_dir.glob(pattern)))
    assert actual == expected_count, (
        f"Expected {expected_count} log file(s) for {mol_id}, found {actual}"
    )


def assert_log_files_populated(
    e2e_dir: Path,
    mol_id: str,
) -> None:
    """Assert that all NDJSON log files for a molecule contain data.

    Every ``<mol_id>-<uuid>.ndjson`` file must exist and have at least
    one line.  Catches regressions where the backend writes to a
    different file than the one shown to the user.
    """
    log_dir = e2e_dir / ".logs"
    assert log_dir.exists(), f"Log directory {log_dir} does not exist"
    pattern = f"{mol_id}-*.ndjson"
    log_files = sorted(log_dir.glob(pattern))
    assert log_files, f"No log files matching {pattern} in {log_dir}"
    for log_file in log_files:
        size = log_file.stat().st_size
        assert size > 0, (
            f"Log file {log_file.name} is empty (0 bytes). "
            f"Backend is not writing to the session log file."
        )


# ---------------------------------------------------------------------------
# Internal subprocess helpers
# ---------------------------------------------------------------------------


def _git(cwd: Path, *args: str) -> None:
    """Run a ``git`` command in the given directory. Raises on failure."""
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


def _git_capture(cwd: Path, *args: str) -> str:
    """Run a ``git`` command and return stdout. Raises on failure."""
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


def _bd(cwd: Path, *args: str) -> None:
    """Run a ``bd`` command in the given directory. Raises on failure."""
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


def _bd_capture(cwd: Path, *args: str) -> str:
    """Run a ``bd`` command and return stdout. Raises on failure."""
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


def _bd_show_json(cwd: Path, bead_id: str) -> dict[str, object]:
    """Run ``bd show <id> --json`` and return the parsed dict."""
    stdout = _bd_capture(cwd, "show", bead_id, "--json")
    data = json.loads(stdout.strip())
    if isinstance(data, list):
        if not data:
            raise RuntimeError(f"bd show {bead_id} returned empty list")
        return dict(data[0])
    if isinstance(data, dict):
        return dict(data)
    raise RuntimeError(f"bd show {bead_id} returned unexpected type: {type(data)}")


# ---------------------------------------------------------------------------
# Shared helpers (used by multiple test_path_* modules)
# ---------------------------------------------------------------------------


def discover_step_ids(e2e_dir: Path, mol_id: str) -> list[str]:
    """Discover the step bead IDs for a molecule via ``bd show --json``.

    Returns step IDs in the order they appear in the dependents list,
    filtering out ``blocks`` and ``needs`` inter-molecule dependencies.
    """
    result = subprocess.run(
        ["bd", "show", mol_id, "--json"],
        capture_output=True,
        text=True,
        cwd=str(e2e_dir),
        timeout=10,
    )
    if result.returncode != 0:
        raise RuntimeError(f"bd show {mol_id} failed:\n{result.stderr}")
    data = json.loads(result.stdout.strip())
    if isinstance(data, list):
        data = data[0] if data else {}
    dependents = data.get("dependents", [])
    return [
        d.get("bead_id", d.get("id", ""))
        for d in dependents
        if d and d.get("dependency_type") not in ("blocks", "needs")
    ]
