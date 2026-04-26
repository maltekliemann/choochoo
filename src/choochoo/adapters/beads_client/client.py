"""BdClient — async wrapper around the ``bd`` CLI with JSON output parsing.

Each public method maps to a single ``bd`` subcommand, runs it as an async
subprocess, and parses the JSON output into domain types.  All commands
include the ``--json`` flag for machine-readable output.

Raises :class:`BdClientError` on non-zero exit codes or JSON parse failures.
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

from choochoo.domain.bead_detail import BeadDetail, Dependency
from choochoo.domain.molecule import Molecule
from choochoo.domain.status import Status
from choochoo.domain.step import Step
from choochoo.exceptions import BdClientError

logger = logging.getLogger(__name__)


def _parse_dependencies(raw: list[dict[str, Any]]) -> list[Dependency]:
    """Build a list of :class:`Dependency` from raw JSON dicts."""
    return [
        Dependency(
            bead_id=d.get("bead_id", d.get("id", "")),
            dependency_type=d.get("dependency_type", d.get("dep_type", "")),
        )
        for d in raw
    ]


def _parse_bead_detail(data: dict[str, Any]) -> BeadDetail:
    """Build a :class:`BeadDetail` from a single JSON dict."""
    return BeadDetail(
        bead_id=data.get("id", data.get("bead_id", "")),
        title=data.get("title", ""),
        status=data.get("status", ""),
        description=data.get("description", ""),
        acceptance_criteria=data.get("acceptance_criteria", data.get("acceptance", "")),
        assignee=data.get("assignee", ""),
        issue_type=data.get("issue_type", data.get("type", "")),
        dependencies=_parse_dependencies(data.get("dependencies", [])),
        dependents=_parse_dependencies(data.get("dependents", [])),
    )


def _parse_step(data: dict[str, Any]) -> Step:
    """Build a :class:`Step` from a raw JSON dict (``bd show`` output)."""
    close_reason = data.get("close_reason") or None
    return Step(
        step_id=data.get("id", data.get("bead_id", "")),
        title=data.get("title", ""),
        status=Status.from_string(data.get("status", "open")),
        close_reason=close_reason,
    )


class BdClient:
    """Async wrapper around the ``bd`` CLI.

    Parameters
    ----------
    bd_path:
        Path (or bare name) of the ``bd`` executable.  Defaults to ``"bd"``.
    cwd:
        Working directory for all subprocess calls.  ``bd`` discovers its
        database by walking up from *cwd*.
    """

    DEFAULT_ACTOR = "ralph-choochoo"

    def __init__(
        self,
        bd_path: str = "bd",
        cwd: Path | None = None,
        actor: str = DEFAULT_ACTOR,
    ) -> None:
        self._bd_path = bd_path
        self._cwd = cwd
        self._actor = actor

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _run(self, *args: str) -> Any:
        """Run ``bd <args> --json`` and return parsed JSON.

        Raises
        ------
        BdClientError
            On non-zero exit or unparseable output.
        """
        cmd = [self._bd_path, *args, "--actor", self._actor, "--json"]
        logger.debug("bd: %s", " ".join(cmd))
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=self._cwd,
        )
        raw_stdout, raw_stderr = await proc.communicate()
        assert proc.returncode is not None

        if proc.returncode != 0:
            stderr_str = raw_stderr.decode(errors="replace")
            stdout_str = raw_stdout.decode(errors="replace")
            logger.debug(
                "bd %s failed (exit %d): stderr=%s stdout=%s",
                args[0] if args else "?",
                proc.returncode,
                stderr_str[:200],
                stdout_str[:200],
            )
            raise BdClientError(
                command=args[0] if args else "bd",
                exit_code=proc.returncode,
                stderr=stderr_str,
                stdout=stdout_str,
            )

        stdout_str = raw_stdout.decode(errors="replace").strip()
        if not stdout_str:
            return {}

        try:
            result: object = json.loads(stdout_str)
            return result
        except json.JSONDecodeError as exc:
            logger.debug(
                "bd %s: invalid JSON output: %s",
                args[0] if args else "?",
                str(exc)[:200],
            )
            raise BdClientError(
                command=args[0] if args else "bd",
                exit_code=0,
                stderr=f"Invalid JSON: {exc}",
            ) from exc

    async def _run_raw(self, *args: str) -> str:
        """Run ``bd <args>`` and return captured stdout as a string.

        Unlike :meth:`_run`, this does NOT append ``--actor`` or ``--json``.
        Use for commands (like ``bd worktree``) that don't produce JSON
        output and don't need an actor.

        Raises
        ------
        BdClientError
            On non-zero exit.
        """
        cmd = [self._bd_path, *args]
        logger.debug("bd: %s", " ".join(cmd))
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=self._cwd,
        )
        raw_stdout, raw_stderr = await proc.communicate()
        assert proc.returncode is not None

        if proc.returncode != 0:
            stderr_str = raw_stderr.decode(errors="replace")
            logger.debug(
                "bd %s failed (exit %d): %s",
                args[0] if args else "?",
                proc.returncode,
                stderr_str[:200],
            )
            raise BdClientError(
                command=args[0] if args else "bd",
                exit_code=proc.returncode,
                stderr=stderr_str,
            )

        return raw_stdout.decode(errors="replace")

    # ------------------------------------------------------------------
    # Public commands
    # ------------------------------------------------------------------

    async def ready_unassigned(self, limit: int | None = None) -> list[BeadDetail]:
        """Return unassigned, unblocked epic beads (molecule roots).

        Maps to ``bd ready --unassigned --type epic [--limit N] --json``.
        """
        args: list[str] = ["ready", "--unassigned", "--type", "epic"]
        if limit is not None:
            args.extend(["--limit", str(limit)])

        data = await self._run(*args)
        if not isinstance(data, list):
            return []
        return [_parse_bead_detail(item) for item in data]

    async def show(self, bead_id: str) -> BeadDetail:
        """Return full detail for a single bead.

        Maps to ``bd show <id> --json``.
        """
        data = await self._run("show", bead_id)

        # bd show may return a list; extract first element
        if isinstance(data, list):
            if not data:
                raise BdClientError(
                    command="show",
                    exit_code=0,
                    stderr=f"No bead found: {bead_id}",
                )
            data = data[0]

        if not isinstance(data, dict):
            raise BdClientError(
                command="show",
                exit_code=0,
                stderr=f"Unexpected response for show {bead_id}",
            )
        return _parse_bead_detail(data)

    async def claim(self, bead_id: str) -> None:
        """Atomically claim a bead (CAS on assignee + status).

        Maps to ``bd update <id> --claim --json``.

        Raises :class:`BdClientError` if the bead is already claimed.
        """
        await self._run("update", bead_id, "--claim")

    async def update_status(self, bead_id: str, status: Status) -> None:
        """Update the status of a bead.

        Maps to ``bd update <id> --status <status> --json``.
        """
        await self._run("update", bead_id, "--status", status.value)

    async def close(self, bead_id: str, reason: str) -> None:
        """Close a bead with a reason string.

        Maps to ``bd close <id> --reason '...' --json``.
        """
        await self._run("close", bead_id, "--reason", reason)

    async def ready_mol(self, mol_id: str) -> list[BeadDetail]:
        """Return ready (unblocked) steps within a molecule.

        Maps to ``bd ready --mol <mol-id> --json``.

        ``bd ready --mol`` returns either:
        - A list of bead dicts (older bd versions), or
        - A dict with ``{"steps": [{"issue": {...}, ...}, ...]}`` (v0.49+).
        """
        data = await self._run("ready", "--mol", mol_id)
        if isinstance(data, list):
            return [_parse_bead_detail(item) for item in data]
        if isinstance(data, dict):
            steps = data.get("steps", [])
            return [
                _parse_bead_detail(s["issue"] if "issue" in s else s) for s in steps
            ]
        return []

    async def comment(self, bead_id: str, text: str) -> None:
        """Add a comment to a bead's audit trail.

        Maps to ``bd comment <id> '...' --json``.
        """
        await self._run("comments", "add", bead_id, text)

    async def delete(self, bead_id: str) -> None:
        """Tombstone a bead.

        Maps to ``bd delete <id> --force --json``.
        """
        await self._run("delete", bead_id, "--force")

    async def dep_add(self, source: str, target: str, dep_type: str) -> None:
        """Add a dependency between two beads.

        Maps to ``bd dep add <source> <target> --type <dep_type> --json``.
        """
        await self._run("dep", "add", source, target, "--type", dep_type)

    async def find_in_progress_molecules(self) -> list[BeadDetail]:
        """Find molecules currently in progress.

        Used for ``--recover`` mode to resume after a crash.

        Maps to ``bd list --status in_progress --type epic --json``.
        """
        data = await self._run(
            "list",
            "--status",
            "in_progress",
            "--type",
            "epic",
        )
        if not isinstance(data, list):
            return []
        return [_parse_bead_detail(item) for item in data]

    async def get_molecule_with_steps(self, mol_root_id: str) -> Molecule:
        """Hydrate a full Molecule domain object from the bead database.

        Fetches the root bead via ``bd show``, extracts child step IDs
        from its dependents, then fetches each step's raw JSON to get
        close_reason (which is not part of :class:`BeadDetail`).
        """
        root = await self.show(mol_root_id)

        step_ids = [d.bead_id for d in root.step_dependents]

        steps: list[Step] = []
        if step_ids:
            data = await self._run("show", *step_ids)
            items: list[dict[str, Any]] = []
            if isinstance(data, list):
                items = [d for d in data if isinstance(d, dict)]
            elif isinstance(data, dict):
                items = [data]
            for raw in items:
                steps.append(_parse_step(raw))

        return Molecule(
            root_id=root.bead_id,
            title=root.title,
            status=Status.from_string(root.status),
            assignee=root.assignee or None,
            description=root.description,
            acceptance_criteria=root.acceptance_criteria,
            steps=steps,
        )

    async def create_worktree(self, branch: str, path: Path) -> None:
        """Create a beads-aware worktree at *path* on a new branch *branch*.

        Maps to ``bd worktree create <path> --branch <branch>``.
        Sets up a ``.beads/redirect`` so the worktree shares the main
        repo's database.
        """
        await self._run_raw(
            "worktree",
            "create",
            str(path),
            "--branch",
            branch,
        )

    async def remove_worktree(self, path: Path) -> None:
        """Remove the beads-aware worktree at *path*.

        Maps to ``bd worktree remove <path> --force``.
        Uses ``--force`` to skip bd's uncommitted-changes / unpushed-commits
        safety checks.  By the time choochoo calls this the branch has either
        been merged (success) or is being discarded (failure/cleanup), so
        there is no user work to protect.
        """
        await self._run_raw(
            "worktree",
            "remove",
            str(path),
            "--force",
        )
