"""Shared harness utilities for backend end-to-end tests."""

from __future__ import annotations

import json
import os
import shlex
import sqlite3
import subprocess
import sys
import textwrap
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Mapping

TASK_BEAD_ID = "choo-choo-ralph-mol-mol-dg0u"
EXPECTED_DANGER_TEXT = "I'm in danger!"
DANGER_FILE_NAME = "danger.txt"
DEFAULT_ASSIGNEE = "ralph"
DEFAULT_BACKEND: Literal["codex", "claude", "cursor"] = "codex"
DEFAULT_STEP_IDS = (
    "get-bearings-for-add-codex-backend-e2e-case",
    "implement-add-codex-backend-e2e-case",
    "verify-add-codex-backend-e2e-case",
)

_RUNNER_ROOT = Path(__file__).resolve().parents[2]
_RUNNER_SRC = _RUNNER_ROOT / "src"

_BEADS_SCHEMA = """\
CREATE TABLE issues (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    assignee TEXT,
    priority INTEGER NOT NULL DEFAULT 2,
    issue_type TEXT NOT NULL DEFAULT 'task',
    description TEXT NOT NULL DEFAULT '',
    acceptance_criteria TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    closed_at DATETIME
);

CREATE TABLE labels (
    issue_id TEXT NOT NULL,
    label TEXT NOT NULL,
    PRIMARY KEY (issue_id, label),
    FOREIGN KEY (issue_id) REFERENCES issues(id) ON DELETE CASCADE
);

CREATE TABLE dependencies (
    issue_id TEXT NOT NULL,
    depends_on_id TEXT NOT NULL,
    type TEXT NOT NULL DEFAULT 'blocks',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    created_by TEXT NOT NULL,
    metadata TEXT,
    thread_id TEXT,
    PRIMARY KEY (issue_id, depends_on_id, type),
    FOREIGN KEY (issue_id) REFERENCES issues(id) ON DELETE CASCADE
);

CREATE TABLE blocked_issues_cache (
    issue_id TEXT NOT NULL,
    PRIMARY KEY (issue_id),
    FOREIGN KEY (issue_id) REFERENCES issues(id) ON DELETE CASCADE
);

CREATE TABLE comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_id TEXT NOT NULL,
    author TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (issue_id) REFERENCES issues(id) ON DELETE CASCADE
);
"""


@dataclass(frozen=True)
class BackendE2EHarness:
    """Filesystem + process handles for one temporary backend e2e project."""

    project_root: Path
    backend: str
    assignee: str
    beads_db_path: Path
    result_file_path: Path
    danger_file_path: Path
    fake_bin_dir: Path
    runner_src_dir: Path


def bootstrap_backend_e2e_harness(
    tmp_path: Path,
    *,
    assignee: str = DEFAULT_ASSIGNEE,
    backend: str = DEFAULT_BACKEND,
    backend_args: list[str] | None = None,
) -> BackendE2EHarness:
    """Create a temp git repo with one ready epic and deterministic checks."""
    normalized_backend = _normalize_backend_name(backend)
    project_root = tmp_path / "project"
    project_root.mkdir(parents=True, exist_ok=True)

    beads_db_path = project_root / ".beads" / "beads.db"
    _seed_beads_db(beads_db_path, assignee=assignee)

    _write_git_seed_files(
        project_root,
        assignee=assignee,
        backend=normalized_backend,
        backend_args=(
            backend_args if backend_args is not None else _default_backend_args(normalized_backend)
        ),
    )
    _init_git_repo(project_root)

    return BackendE2EHarness(
        project_root=project_root,
        backend=normalized_backend,
        assignee=assignee,
        beads_db_path=beads_db_path,
        result_file_path=project_root / ".choochoo" / f"iteration-result-{TASK_BEAD_ID}.json",
        danger_file_path=project_root / DANGER_FILE_NAME,
        fake_bin_dir=project_root / ".fake-bin",
        runner_src_dir=_RUNNER_SRC,
    )


def install_fake_backend_cli(harness: BackendE2EHarness, *, backend: str | None = None) -> Path:
    """Install a fake backend CLI executable that emits deterministic output."""
    normalized_backend = _normalize_backend_name(backend or harness.backend)
    executable_name = _backend_executable_name(normalized_backend)
    harness.fake_bin_dir.mkdir(parents=True, exist_ok=True)
    script_path = harness.fake_bin_dir / executable_name

    script_lines = [
        "#!/usr/bin/env bash",
        "set -euo pipefail",
        "",
    ]

    preflight_lines = _fake_backend_preflight_checks(normalized_backend)
    if preflight_lines:
        script_lines.extend(preflight_lines.splitlines())
        script_lines.append("")

    script_lines.extend(
        f'printf "%s\\n" {shlex.quote(event)}' for event in _fake_backend_events(normalized_backend)
    )

    script_lines.extend(
        [
            "",
            f'printf "%s" {shlex.quote(EXPECTED_DANGER_TEXT)} > {shlex.quote(DANGER_FILE_NAME)}',
            'mkdir -p ".choochoo"',
            f"cat > \".choochoo/iteration-result-{TASK_BEAD_ID}.json\" <<'JSON'",
        ]
    )
    script_lines.extend(json.dumps(_fake_result_payload(normalized_backend), indent=2).splitlines())
    script_lines.extend(["JSON", ""])
    script = "\n".join(script_lines)

    script_path.write_text(script, encoding="utf-8")
    script_path.chmod(script_path.stat().st_mode | 0o111)
    return script_path


def install_fake_codex_cli(harness: BackendE2EHarness) -> Path:
    """Compatibility helper for existing codex-focused tests."""
    return install_fake_backend_cli(harness, backend="codex")


def run_choochoo_once(
    harness: BackendE2EHarness,
    *,
    backend: str | None = None,
    timeout_s: float = 300.0,
    extra_env: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run one choochoo iteration against the harness project."""
    normalized_backend = _normalize_backend_name(backend or harness.backend)
    env = os.environ.copy()
    env["PYTHONPATH"] = _prepend_env_path(env.get("PYTHONPATH"), str(harness.runner_src_dir))

    if harness.fake_bin_dir.is_dir():
        env["PATH"] = _prepend_env_path(env.get("PATH"), str(harness.fake_bin_dir))

    if extra_env:
        env.update(extra_env)

    cmd = [
        sys.executable,
        "-m",
        "choochoo",
        "run",
        "--backend",
        normalized_backend,
        "--assignee",
        harness.assignee,
        "--max-iterations",
        "1",
        "--quiet",
    ]
    return subprocess.run(
        cmd,
        cwd=harness.project_root,
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout_s,
        env=env,
    )


def read_issue_status(harness: BackendE2EHarness, bead_id: str) -> str | None:
    """Read one issue status from the harness beads database."""
    conn = sqlite3.connect(str(harness.beads_db_path))
    try:
        row = conn.execute("SELECT status FROM issues WHERE id = ?", (bead_id,)).fetchone()
    finally:
        conn.close()

    if row is None:
        return None
    value = row[0]
    return value if isinstance(value, str) else None


def format_process_failure(proc: subprocess.CompletedProcess[str]) -> str:
    """Render subprocess failure details for assertion messages."""
    stdout = proc.stdout.strip()
    stderr = proc.stderr.strip()
    return (
        f"exit={proc.returncode}\n"
        f"stdout:\n{stdout or '<empty>'}\n"
        f"stderr:\n{stderr or '<empty>'}"
    )


def _seed_beads_db(db_path: Path, *, assignee: str) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.executescript(_BEADS_SCHEMA)

    acceptance_criteria = "\n".join(
        [
            f"file_exists: {DANGER_FILE_NAME}",
            f'bash: test "$(cat {DANGER_FILE_NAME})" = "{EXPECTED_DANGER_TEXT}"',
        ]
    )
    conn.execute(
        "INSERT INTO issues "
        "(id, title, status, assignee, priority, issue_type, description, acceptance_criteria) "
        "VALUES (?, ?, 'open', ?, 0, 'epic', ?, ?)",
        (
            TASK_BEAD_ID,
            "Run backend e2e harness fixture",
            assignee,
            f'Write "{EXPECTED_DANGER_TEXT}" into {DANGER_FILE_NAME}.',
            acceptance_criteria,
        ),
    )

    for priority, step_id in enumerate(DEFAULT_STEP_IDS):
        conn.execute(
            "INSERT INTO issues "
            "(id, title, status, assignee, priority, issue_type, description, acceptance_criteria) "
            "VALUES (?, ?, 'open', ?, ?, 'task', ?, '')",
            (
                step_id,
                step_id,
                assignee,
                priority,
                f"{step_id.replace('-', ' ').capitalize()}.",
            ),
        )
        conn.execute(
            "INSERT INTO dependencies (issue_id, depends_on_id, type, created_by) "
            "VALUES (?, ?, 'parent-child', 'test')",
            (step_id, TASK_BEAD_ID),
        )

    conn.commit()
    conn.close()


def _write_git_seed_files(
    project_root: Path,
    *,
    assignee: str,
    backend: Literal["codex", "claude", "cursor"],
    backend_args: list[str],
) -> None:
    (project_root / "README.md").write_text("# backend-e2e fixture\n", encoding="utf-8")
    (project_root / ".gitignore").write_text(".beads/\n.choochoo/\n", encoding="utf-8")

    args_toml = ", ".join(_toml_quote(arg) for arg in backend_args)
    config_toml = textwrap.dedent(f"""\
        backend = "{backend}"
        assignee = "{assignee}"
        max_iterations = 1

        [backends.{backend}]
        args = [{args_toml}]

        [verification]
        enabled = true
        checks = []
        max_retries = 0
        timeout = 120.0
        """)
    (project_root / "choochoo.toml").write_text(config_toml, encoding="utf-8")


def _init_git_repo(project_root: Path) -> None:
    _run_checked(["git", "init"], cwd=project_root)
    _run_checked(["git", "config", "user.name", "Harness"], cwd=project_root)
    _run_checked(["git", "config", "user.email", "harness@example.com"], cwd=project_root)
    _run_checked(["git", "add", "README.md", ".gitignore", "choochoo.toml"], cwd=project_root)
    _run_checked(
        ["git", "commit", "-m", "test: initialize backend e2e harness repo"], cwd=project_root
    )


def _run_checked(cmd: list[str], *, cwd: Path) -> None:
    proc = subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode == 0:
        return

    raise RuntimeError(
        f"command failed ({proc.returncode}): {' '.join(cmd)}\n"
        f"stdout:\n{proc.stdout}\n"
        f"stderr:\n{proc.stderr}"
    )


def _prepend_env_path(current: str | None, value: str) -> str:
    if current:
        return f"{value}{os.pathsep}{current}"
    return value


def _toml_quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _normalize_backend_name(value: str) -> Literal["codex", "claude", "cursor"]:
    normalized = value.strip().lower()
    if normalized == "codex":
        return "codex"
    if normalized == "claude":
        return "claude"
    if normalized == "cursor":
        return "cursor"
    supported = ", ".join(["codex", "claude", "cursor"])
    raise ValueError(f"unsupported backend: {value!r}; expected one of: {supported}")


def _default_backend_args(backend: Literal["codex", "claude", "cursor"]) -> list[str]:
    if backend == "codex":
        return ["--full-auto"]
    return []


def _backend_executable_name(backend: Literal["codex", "claude", "cursor"]) -> str:
    if backend == "codex":
        return "codex"
    if backend == "claude":
        return "claude"
    return "agent"


def _fake_backend_preflight_checks(backend: Literal["codex", "claude", "cursor"]) -> str:
    if backend != "codex":
        return ""
    return textwrap.dedent("""\
        if [[ "${1:-}" == "login" && "${2:-}" == "status" ]]; then
          echo "Logged in as fake-codex"
          exit 0
        fi

        if [[ "${1:-}" != "exec" ]]; then
          echo "unsupported codex invocation: $*" >&2
          exit 2
        fi
        """).strip()


def _fake_backend_events(backend: Literal["codex", "claude", "cursor"]) -> list[str]:
    if backend == "codex":
        return [
            json.dumps(
                {
                    "type": "item.completed",
                    "item": {
                        "id": "item_1",
                        "type": "agent_message",
                        "text": f"fake-{backend}-ok",
                    },
                }
            ),
            json.dumps(
                {
                    "type": "tool.call",
                    "id": "toolu_fake_01",
                    "tool_name": "read_file",
                    "arguments": {"path": f"/fake/{DANGER_FILE_NAME}"},
                }
            ),
            json.dumps(
                {
                    "type": "tool.result",
                    "tool_name": "read_file",
                    "output": "fake file contents",
                }
            ),
            json.dumps(
                {"type": "turn.completed", "usage": {"input_tokens": 1, "output_tokens": 1}}
            ),
        ]

    if backend == "cursor":
        return [
            json.dumps(
                {
                    "type": "assistant",
                    "message": {
                        "role": "assistant",
                        "content": [{"type": "text", "text": f"fake-{backend}-ok"}],
                    },
                    "session_id": "fake-session",
                }
            ),
            json.dumps(
                {
                    "type": "tool_call",
                    "subtype": "started",
                    "call_id": "toolu_fake_01",
                    "tool_call": {
                        "readToolCall": {
                            "args": {"path": f"/fake/{DANGER_FILE_NAME}"},
                        },
                    },
                    "session_id": "fake-session",
                }
            ),
            json.dumps(
                {
                    "type": "tool_call",
                    "subtype": "completed",
                    "call_id": "toolu_fake_01",
                    "tool_call": {
                        "readToolCall": {
                            "args": {"path": f"/fake/{DANGER_FILE_NAME}"},
                            "result": {"success": {"content": "fake file contents"}},
                        },
                    },
                    "session_id": "fake-session",
                }
            ),
            json.dumps(
                {
                    "type": "result",
                    "subtype": "success",
                    "duration_ms": 1,
                    "is_error": False,
                    "result": f"fake-{backend}-ok",
                    "session_id": "fake-session",
                }
            ),
        ]

    # claude
    return [
        json.dumps(
            {
                "type": "assistant",
                "message": {
                    "content": [
                        {"type": "text", "text": f"fake-{backend}-ok"},
                        {
                            "type": "tool_use",
                            "name": "Read",
                            "input": {"file_path": f"/fake/{DANGER_FILE_NAME}"},
                        },
                    ],
                    "usage": {"input_tokens": 1, "output_tokens": 1},
                },
            }
        ),
        json.dumps(
            {
                "type": "user",
                "message": {
                    "content": [
                        {
                            "type": "tool_result",
                            "content": "fake file contents",
                            "is_error": False,
                        },
                    ],
                },
            }
        ),
        json.dumps({"type": "result", "success": True, "duration_ms": 1, "total_cost_usd": 0.0}),
    ]


def _fake_result_payload(backend: Literal["codex", "claude", "cursor"]) -> dict[str, object]:
    return {
        "bead_id": TASK_BEAD_ID,
        "outcome": "done",
        "steps_completed": list(DEFAULT_STEP_IDS),
        "files_changed": [DANGER_FILE_NAME],
        "commit_message": f"test: fake {backend} backend e2e",
        "notes": f"fake {backend} backend harness",
    }
