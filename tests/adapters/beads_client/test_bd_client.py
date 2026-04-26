"""Tests for the BdClient -- async wrapper around the ``bd`` CLI.

All tests use AsyncMock / patch to avoid real subprocesses.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from choochoo.adapters.beads_client.client import (
    BdClient,
    _parse_bead_detail,
    _parse_dependencies,
    _parse_step,
)
from choochoo.domain.bead_detail import BeadDetail, Dependency
from choochoo.domain.molecule import Molecule
from choochoo.domain.status import Status
from choochoo.domain.step import Step
from choochoo.exceptions import BdClientError

# ======================================================================
# 1. TestParseDependencies
# ======================================================================


class TestParseDependencies:
    """Unit tests for the module-level _parse_dependencies helper."""

    def test_empty_list(self) -> None:
        assert _parse_dependencies([]) == []

    def test_bead_id_field(self) -> None:
        result = _parse_dependencies([{"bead_id": "b1", "dependency_type": "parent"}])
        assert result == [Dependency(bead_id="b1", dependency_type="parent")]

    def test_id_fallback(self) -> None:
        result = _parse_dependencies([{"id": "b2", "dependency_type": "child"}])
        assert result == [Dependency(bead_id="b2", dependency_type="child")]

    def test_bead_id_preferred_over_id(self) -> None:
        result = _parse_dependencies(
            [{"bead_id": "preferred", "id": "fallback", "dependency_type": "parent"}]
        )
        assert result[0].bead_id == "preferred"

    def test_dep_type_fallback(self) -> None:
        result = _parse_dependencies([{"bead_id": "b3", "dep_type": "blocks"}])
        assert result == [Dependency(bead_id="b3", dependency_type="blocks")]

    def test_dependency_type_preferred_over_dep_type(self) -> None:
        result = _parse_dependencies(
            [{"bead_id": "b4", "dependency_type": "parent", "dep_type": "child"}]
        )
        assert result[0].dependency_type == "parent"

    def test_missing_fields_default_to_empty_string(self) -> None:
        result = _parse_dependencies([{}])
        assert result == [Dependency(bead_id="", dependency_type="")]

    def test_multiple_items(self) -> None:
        raw = [
            {"bead_id": "a", "dependency_type": "parent"},
            {"id": "b", "dep_type": "child"},
        ]
        result = _parse_dependencies(raw)
        assert len(result) == 2
        assert result[0] == Dependency(bead_id="a", dependency_type="parent")
        assert result[1] == Dependency(bead_id="b", dependency_type="child")


# ======================================================================
# 2. TestParseBeadDetail
# ======================================================================


class TestParseBeadDetail:
    """Unit tests for _parse_bead_detail."""

    def test_all_fields(self) -> None:
        data = {
            "id": "bd-1",
            "title": "My Bead",
            "status": "open",
            "description": "desc",
            "acceptance_criteria": "ac",
            "assignee": "alice",
            "issue_type": "epic",
            "dependencies": [{"bead_id": "d1", "dependency_type": "parent"}],
            "dependents": [{"bead_id": "d2", "dependency_type": "child"}],
        }
        result = _parse_bead_detail(data)
        assert result == BeadDetail(
            bead_id="bd-1",
            title="My Bead",
            status="open",
            description="desc",
            acceptance_criteria="ac",
            assignee="alice",
            issue_type="epic",
            dependencies=[Dependency(bead_id="d1", dependency_type="parent")],
            dependents=[Dependency(bead_id="d2", dependency_type="child")],
        )

    def test_bead_id_fallback(self) -> None:
        data = {"bead_id": "fallback-id", "title": "t"}
        result = _parse_bead_detail(data)
        assert result.bead_id == "fallback-id"

    def test_id_preferred_over_bead_id(self) -> None:
        data = {"id": "preferred", "bead_id": "fallback", "title": "t"}
        result = _parse_bead_detail(data)
        assert result.bead_id == "preferred"

    def test_acceptance_fallback(self) -> None:
        data = {"id": "x", "acceptance": "criteria here"}
        result = _parse_bead_detail(data)
        assert result.acceptance_criteria == "criteria here"

    def test_acceptance_criteria_preferred(self) -> None:
        data = {"id": "x", "acceptance_criteria": "primary", "acceptance": "fallback"}
        result = _parse_bead_detail(data)
        assert result.acceptance_criteria == "primary"

    def test_type_fallback(self) -> None:
        data = {"id": "x", "type": "task"}
        result = _parse_bead_detail(data)
        assert result.issue_type == "task"

    def test_issue_type_preferred(self) -> None:
        data = {"id": "x", "issue_type": "epic", "type": "task"}
        result = _parse_bead_detail(data)
        assert result.issue_type == "epic"

    def test_missing_fields_default(self) -> None:
        result = _parse_bead_detail({})
        assert result.bead_id == ""
        assert result.title == ""
        assert result.status == ""
        assert result.description == ""
        assert result.acceptance_criteria == ""
        assert result.assignee == ""
        assert result.issue_type == ""
        assert result.dependencies == []
        assert result.dependents == []


# ======================================================================
# 3. TestParseStep
# ======================================================================


class TestParseStep:
    """Unit tests for _parse_step."""

    def test_open_step(self) -> None:
        data = {"id": "s1", "title": "Step One", "status": "open"}
        result = _parse_step(data)
        assert result == Step(step_id="s1", title="Step One", status=Status.OPEN)
        assert result.close_reason is None

    def test_closed_step_with_reason(self) -> None:
        data = {
            "id": "s2",
            "title": "Step Two",
            "status": "closed",
            "close_reason": "completed",
        }
        result = _parse_step(data)
        assert result == Step(
            step_id="s2",
            title="Step Two",
            status=Status.CLOSED,
            close_reason="completed",
        )

    def test_empty_close_reason_becomes_none(self) -> None:
        data = {
            "id": "s3",
            "title": "Step Three",
            "status": "closed",
            "close_reason": "",
        }
        result = _parse_step(data)
        assert result.close_reason is None

    def test_bead_id_fallback(self) -> None:
        data = {"bead_id": "s4", "title": "t", "status": "open"}
        result = _parse_step(data)
        assert result.step_id == "s4"

    def test_id_preferred_over_bead_id(self) -> None:
        data = {
            "id": "preferred",
            "bead_id": "fallback",
            "title": "t",
            "status": "open",
        }
        result = _parse_step(data)
        assert result.step_id == "preferred"

    def test_default_status_open(self) -> None:
        data = {"id": "s5", "title": "No status"}
        result = _parse_step(data)
        assert result.status is Status.OPEN

    def test_none_close_reason_stays_none(self) -> None:
        data = {"id": "s6", "title": "t", "status": "open", "close_reason": None}
        result = _parse_step(data)
        assert result.close_reason is None


# ======================================================================
# Helper to build a mock subprocess
# ======================================================================


def _make_mock_process(
    *, stdout: bytes = b"", stderr: bytes = b"", returncode: int = 0
) -> MagicMock:
    """Build a mock subprocess with a communicate() coroutine."""
    proc = MagicMock()
    proc.communicate = AsyncMock(return_value=(stdout, stderr))
    proc.returncode = returncode
    return proc


# ======================================================================
# 4. TestRun
# ======================================================================


class TestRun:
    """Unit tests for BdClient._run, patching asyncio.create_subprocess_exec."""

    @pytest.mark.asyncio
    async def test_arg_assembly(self) -> None:
        proc = _make_mock_process(stdout=b'{"ok": true}')
        with patch(
            "asyncio.create_subprocess_exec", AsyncMock(return_value=proc)
        ) as mock_exec:
            client = BdClient(bd_path="/usr/bin/bd")
            await client._run("show", "abc")
            mock_exec.assert_called_once()
            args = mock_exec.call_args
            positional = args[0]
            assert positional == (
                "/usr/bin/bd",
                "show",
                "abc",
                "--actor",
                "ralph-choochoo",
                "--json",
            )

    @pytest.mark.asyncio
    async def test_custom_actor(self) -> None:
        proc = _make_mock_process(stdout=b'{"ok": true}')
        with patch(
            "asyncio.create_subprocess_exec", AsyncMock(return_value=proc)
        ) as mock_exec:
            client = BdClient(bd_path="bd", actor="custom-bot")
            await client._run("show", "x")
            positional = mock_exec.call_args[0]
            assert "--actor" in positional
            idx = positional.index("--actor")
            assert positional[idx + 1] == "custom-bot"

    @pytest.mark.asyncio
    async def test_cwd_forwarded(self) -> None:
        proc = _make_mock_process(stdout=b"{}")
        with patch(
            "asyncio.create_subprocess_exec", AsyncMock(return_value=proc)
        ) as mock_exec:
            cwd = Path("/some/dir")
            client = BdClient(cwd=cwd)
            await client._run("list")
            kwargs = mock_exec.call_args[1]
            assert kwargs["cwd"] is cwd

    @pytest.mark.asyncio
    async def test_raises_on_nonzero_exit(self) -> None:
        proc = _make_mock_process(returncode=1, stderr=b"something went wrong")
        with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=proc)):
            client = BdClient()
            with pytest.raises(BdClientError) as exc_info:
                await client._run("show", "x")
            assert exc_info.value.exit_code == 1
            assert exc_info.value.command == "show"
            assert "something went wrong" in exc_info.value.stderr

    @pytest.mark.asyncio
    async def test_error_captures_stdout(self) -> None:
        """When bd fails with error on stdout (--json mode), stdout is captured."""
        proc = _make_mock_process(
            returncode=1, stdout=b'{"error": "not found"}', stderr=b""
        )
        with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=proc)):
            client = BdClient()
            with pytest.raises(BdClientError) as exc_info:
                await client._run("show", "x")
            assert exc_info.value.stdout == '{"error": "not found"}'
            assert exc_info.value.stderr == ""

    @pytest.mark.asyncio
    async def test_error_message_uses_stderr_over_stdout(self) -> None:
        """When both stderr and stdout have content, message uses stderr."""
        proc = _make_mock_process(
            returncode=1, stdout=b"stdout detail", stderr=b"stderr detail"
        )
        with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=proc)):
            client = BdClient()
            with pytest.raises(BdClientError) as exc_info:
                await client._run("show", "x")
            assert "stderr detail" in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_error_message_falls_back_to_stdout(self) -> None:
        """When stderr is empty, error message falls back to stdout."""
        proc = _make_mock_process(returncode=1, stdout=b"stdout detail", stderr=b"")
        with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=proc)):
            client = BdClient()
            with pytest.raises(BdClientError) as exc_info:
                await client._run("show", "x")
            assert "stdout detail" in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_empty_stdout_returns_empty_dict(self) -> None:
        proc = _make_mock_process(stdout=b"")
        with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=proc)):
            client = BdClient()
            result = await client._run("list")
            assert result == {}

    @pytest.mark.asyncio
    async def test_whitespace_only_stdout_returns_empty_dict(self) -> None:
        proc = _make_mock_process(stdout=b"   \n  ")
        with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=proc)):
            client = BdClient()
            result = await client._run("list")
            assert result == {}

    @pytest.mark.asyncio
    async def test_valid_json_parsing(self) -> None:
        proc = _make_mock_process(stdout=b'[{"id": "a"}, {"id": "b"}]')
        with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=proc)):
            client = BdClient()
            result = await client._run("ready")
            assert result == [{"id": "a"}, {"id": "b"}]

    @pytest.mark.asyncio
    async def test_invalid_json_raises_bd_client_error(self) -> None:
        proc = _make_mock_process(stdout=b"not-json{{{")
        with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=proc)):
            client = BdClient()
            with pytest.raises(BdClientError) as exc_info:
                await client._run("show", "x")
            assert exc_info.value.exit_code == 0
            assert "Invalid JSON" in exc_info.value.stderr

    @pytest.mark.asyncio
    async def test_command_extraction_from_first_arg(self) -> None:
        proc = _make_mock_process(returncode=2, stderr=b"err")
        with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=proc)):
            client = BdClient()
            with pytest.raises(BdClientError) as exc_info:
                await client._run("dep", "add", "a", "b")
            assert exc_info.value.command == "dep"

    @pytest.mark.asyncio
    async def test_command_defaults_to_bd_on_empty_args(self) -> None:
        proc = _make_mock_process(returncode=3, stderr=b"err")
        with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=proc)):
            client = BdClient()
            with pytest.raises(BdClientError) as exc_info:
                await client._run()
            assert exc_info.value.command == "bd"


# ======================================================================
# 5. TestReadyUnassigned
# ======================================================================


class TestReadyUnassigned:
    """Unit tests for BdClient.ready_unassigned, mocking _run."""

    @pytest.mark.asyncio
    async def test_args_without_limit(self) -> None:
        client = BdClient()
        client._run = AsyncMock(return_value=[])  # type: ignore[method-assign]
        await client.ready_unassigned()
        client._run.assert_awaited_once_with("ready", "--unassigned", "--type", "epic")

    @pytest.mark.asyncio
    async def test_args_with_limit(self) -> None:
        client = BdClient()
        client._run = AsyncMock(return_value=[])  # type: ignore[method-assign]
        await client.ready_unassigned(limit=5)
        client._run.assert_awaited_once_with(
            "ready", "--unassigned", "--type", "epic", "--limit", "5"
        )

    @pytest.mark.asyncio
    async def test_parses_list_of_bead_detail(self) -> None:
        client = BdClient()
        client._run = AsyncMock(  # type: ignore[method-assign]
            return_value=[
                {"id": "b1", "title": "First", "status": "open"},
                {"id": "b2", "title": "Second", "status": "closed"},
            ]
        )
        result = await client.ready_unassigned()
        assert len(result) == 2
        assert all(isinstance(r, BeadDetail) for r in result)
        assert result[0].bead_id == "b1"
        assert result[1].bead_id == "b2"

    @pytest.mark.asyncio
    async def test_returns_empty_on_non_list(self) -> None:
        client = BdClient()
        client._run = AsyncMock(return_value={"unexpected": "dict"})  # type: ignore[method-assign]
        result = await client.ready_unassigned()
        assert result == []


# ======================================================================
# 6. TestShow
# ======================================================================


class TestShow:
    """Unit tests for BdClient.show, mocking _run."""

    @pytest.mark.asyncio
    async def test_args(self) -> None:
        client = BdClient()
        client._run = AsyncMock(return_value={"id": "b1", "title": "t"})  # type: ignore[method-assign]
        await client.show("b1")
        client._run.assert_awaited_once_with("show", "b1")

    @pytest.mark.asyncio
    async def test_returns_bead_detail(self) -> None:
        client = BdClient()
        client._run = AsyncMock(  # type: ignore[method-assign]
            return_value={"id": "b1", "title": "A Bead", "status": "open"}
        )
        result = await client.show("b1")
        assert isinstance(result, BeadDetail)
        assert result.bead_id == "b1"
        assert result.title == "A Bead"

    @pytest.mark.asyncio
    async def test_handles_list_response(self) -> None:
        client = BdClient()
        client._run = AsyncMock(  # type: ignore[method-assign]
            return_value=[{"id": "b1", "title": "First", "status": "open"}]
        )
        result = await client.show("b1")
        assert isinstance(result, BeadDetail)
        assert result.bead_id == "b1"

    @pytest.mark.asyncio
    async def test_raises_on_empty_list(self) -> None:
        client = BdClient()
        client._run = AsyncMock(return_value=[])  # type: ignore[method-assign]
        with pytest.raises(BdClientError) as exc_info:
            await client.show("missing")
        assert "No bead found" in exc_info.value.stderr

    @pytest.mark.asyncio
    async def test_raises_on_non_dict(self) -> None:
        client = BdClient()
        client._run = AsyncMock(return_value="string-value")  # type: ignore[method-assign]
        with pytest.raises(BdClientError) as exc_info:
            await client.show("bad")
        assert "Unexpected response" in exc_info.value.stderr


# ======================================================================
# 7. TestClaim
# ======================================================================


class TestClaim:
    """Unit tests for BdClient.claim."""

    @pytest.mark.asyncio
    async def test_args(self) -> None:
        client = BdClient()
        client._run = AsyncMock(return_value={})  # type: ignore[method-assign]
        await client.claim("b1")
        client._run.assert_awaited_once_with("update", "b1", "--claim")


# ======================================================================
# 8. TestUpdateStatus
# ======================================================================


class TestUpdateStatus:
    """Unit tests for BdClient.update_status."""

    @pytest.mark.asyncio
    async def test_args_with_status_value(self) -> None:
        client = BdClient()
        client._run = AsyncMock(return_value={})  # type: ignore[method-assign]
        await client.update_status("b1", Status.IN_PROGRESS)
        client._run.assert_awaited_once_with("update", "b1", "--status", "in_progress")

    @pytest.mark.asyncio
    async def test_args_with_closed_status(self) -> None:
        client = BdClient()
        client._run = AsyncMock(return_value={})  # type: ignore[method-assign]
        await client.update_status("b2", Status.CLOSED)
        client._run.assert_awaited_once_with("update", "b2", "--status", "closed")


# ======================================================================
# 9. TestClose
# ======================================================================


class TestClose:
    """Unit tests for BdClient.close."""

    @pytest.mark.asyncio
    async def test_args(self) -> None:
        client = BdClient()
        client._run = AsyncMock(return_value={})  # type: ignore[method-assign]
        await client.close("b1", "all done")
        client._run.assert_awaited_once_with("close", "b1", "--reason", "all done")


# ======================================================================
# 10. TestReadyMol
# ======================================================================


class TestReadyMol:
    """Unit tests for BdClient.ready_mol."""

    @pytest.mark.asyncio
    async def test_args(self) -> None:
        client = BdClient()
        client._run = AsyncMock(return_value=[])  # type: ignore[method-assign]
        await client.ready_mol("mol-1")
        client._run.assert_awaited_once_with("ready", "--mol", "mol-1")

    @pytest.mark.asyncio
    async def test_parses_list(self) -> None:
        client = BdClient()
        client._run = AsyncMock(  # type: ignore[method-assign]
            return_value=[
                {"id": "s1", "title": "Step", "status": "open"},
            ]
        )
        result = await client.ready_mol("mol-1")
        assert len(result) == 1
        assert isinstance(result[0], BeadDetail)
        assert result[0].bead_id == "s1"

    @pytest.mark.asyncio
    async def test_returns_empty_on_empty_dict(self) -> None:
        client = BdClient()
        client._run = AsyncMock(return_value={})  # type: ignore[method-assign]
        result = await client.ready_mol("mol-1")
        assert result == []

    @pytest.mark.asyncio
    async def test_parses_dict_with_steps(self) -> None:
        """bd v0.49+ returns ``{"steps": [{"issue": {...}, ...}]}``."""
        client = BdClient()
        client._run = AsyncMock(  # type: ignore[method-assign]
            return_value={
                "molecule_id": "mol-1",
                "steps": [
                    {
                        "issue": {"id": "s1", "title": "Step A", "status": "open"},
                        "parallel_info": {},
                    },
                    {
                        "issue": {"id": "s2", "title": "Step B", "status": "open"},
                        "parallel_info": {},
                    },
                ],
            }
        )
        result = await client.ready_mol("mol-1")
        assert len(result) == 2
        assert result[0].bead_id == "s1"
        assert result[1].bead_id == "s2"

    @pytest.mark.asyncio
    async def test_returns_empty_on_non_dict_non_list(self) -> None:
        client = BdClient()
        client._run = AsyncMock(return_value="unexpected")  # type: ignore[method-assign]
        result = await client.ready_mol("mol-1")
        assert result == []


# ======================================================================
# 11. TestComment
# ======================================================================


class TestComment:
    """Unit tests for BdClient.comment."""

    @pytest.mark.asyncio
    async def test_args(self) -> None:
        client = BdClient()
        client._run = AsyncMock(return_value={})  # type: ignore[method-assign]
        await client.comment("b1", "hello world")
        client._run.assert_awaited_once_with("comments", "add", "b1", "hello world")


# ======================================================================
# 12. TestDelete
# ======================================================================


class TestDelete:
    """Unit tests for BdClient.delete."""

    @pytest.mark.asyncio
    async def test_args_with_force(self) -> None:
        client = BdClient()
        client._run = AsyncMock(return_value={})  # type: ignore[method-assign]
        await client.delete("b1")
        client._run.assert_awaited_once_with("delete", "b1", "--force")


# ======================================================================
# 13. TestDepAdd
# ======================================================================


class TestDepAdd:
    """Unit tests for BdClient.dep_add."""

    @pytest.mark.asyncio
    async def test_args(self) -> None:
        client = BdClient()
        client._run = AsyncMock(return_value={})  # type: ignore[method-assign]
        await client.dep_add("src-1", "tgt-1", "parent")
        client._run.assert_awaited_once_with(
            "dep", "add", "src-1", "tgt-1", "--type", "parent"
        )


# ======================================================================
# 14. TestFindInProgressMolecules
# ======================================================================


class TestFindInProgressMolecules:
    """Unit tests for BdClient.find_in_progress_molecules."""

    @pytest.mark.asyncio
    async def test_args(self) -> None:
        client = BdClient()
        client._run = AsyncMock(return_value=[])  # type: ignore[method-assign]
        await client.find_in_progress_molecules()
        client._run.assert_awaited_once_with(
            "list",
            "--status",
            "in_progress",
            "--type",
            "epic",
        )

    @pytest.mark.asyncio
    async def test_parses_list(self) -> None:
        client = BdClient()
        client._run = AsyncMock(  # type: ignore[method-assign]
            return_value=[
                {"id": "m1", "title": "Mol 1", "status": "in_progress"},
                {"id": "m2", "title": "Mol 2", "status": "in_progress"},
            ]
        )
        result = await client.find_in_progress_molecules()
        assert len(result) == 2
        assert all(isinstance(r, BeadDetail) for r in result)

    @pytest.mark.asyncio
    async def test_returns_empty_on_non_list(self) -> None:
        client = BdClient()
        client._run = AsyncMock(return_value={"not": "a list"})  # type: ignore[method-assign]
        result = await client.find_in_progress_molecules()
        assert result == []


# ======================================================================
# 15. TestGetMoleculeWithSteps
# ======================================================================


# ======================================================================
# 13. TestCreateWorktree
# ======================================================================


class TestCreateWorktree:
    """Unit tests for BdClient.create_worktree."""

    @pytest.mark.asyncio
    async def test_create_worktree_args(self) -> None:
        proc = _make_mock_process()
        with patch(
            "asyncio.create_subprocess_exec", AsyncMock(return_value=proc)
        ) as mock_exec:
            client = BdClient()
            await client.create_worktree("feat-1", Path("/tmp/wt"))
            mock_exec.assert_called_once()
            positional = mock_exec.call_args[0]
            assert positional == (
                "bd",
                "worktree",
                "create",
                "/tmp/wt",
                "--branch",
                "feat-1",
            )

    @pytest.mark.asyncio
    async def test_create_worktree_raises_on_failure(self) -> None:
        proc = _make_mock_process(returncode=1, stderr=b"branch already exists")
        with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=proc)):
            client = BdClient()
            with pytest.raises(BdClientError) as exc_info:
                await client.create_worktree("feat-1", Path("/tmp/wt"))
            assert exc_info.value.exit_code == 1
            assert "branch already exists" in exc_info.value.stderr


# ======================================================================
# 14. TestRemoveWorktree
# ======================================================================


class TestRemoveWorktree:
    """Unit tests for BdClient.remove_worktree."""

    @pytest.mark.asyncio
    async def test_remove_worktree_args(self) -> None:
        proc = _make_mock_process()
        with patch(
            "asyncio.create_subprocess_exec", AsyncMock(return_value=proc)
        ) as mock_exec:
            client = BdClient()
            await client.remove_worktree(Path("/tmp/wt"))
            mock_exec.assert_called_once()
            positional = mock_exec.call_args[0]
            assert positional == (
                "bd",
                "worktree",
                "remove",
                "/tmp/wt",
                "--force",
            )

    @pytest.mark.asyncio
    async def test_remove_worktree_raises_on_failure(self) -> None:
        proc = _make_mock_process(returncode=1, stderr=b"worktree not found")
        with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=proc)):
            client = BdClient()
            with pytest.raises(BdClientError) as exc_info:
                await client.remove_worktree(Path("/tmp/wt"))
            assert exc_info.value.exit_code == 1
            assert "worktree not found" in exc_info.value.stderr


# ======================================================================
# 15. TestGetMoleculeWithSteps
# ======================================================================


class TestGetMoleculeWithSteps:
    """Unit tests for BdClient.get_molecule_with_steps.

    Uses a custom async side_effect function to simulate different
    responses for the root ``show`` call vs. individual step ``show`` calls.
    """

    @pytest.mark.asyncio
    async def test_hydrates_molecule_with_steps(self) -> None:
        root_data = {
            "id": "mol-1",
            "title": "My Molecule",
            "status": "in_progress",
            "assignee": "ralph-choochoo",
            "description": "desc",
            "acceptance_criteria": "ac",
            "dependents": [
                {"bead_id": "step-1", "dependency_type": "parent"},
                {"bead_id": "step-2", "dependency_type": "parent"},
            ],
            "dependencies": [],
        }
        step_1_data = {
            "id": "step-1",
            "title": "Step 1",
            "status": "closed",
            "close_reason": "done",
        }
        step_2_data = {
            "id": "step-2",
            "title": "Step 2",
            "status": "open",
        }

        async def mock_run(*args: str) -> Any:
            if args == ("show", "mol-1"):
                return root_data
            if args == ("show", "step-1", "step-2"):
                return [step_1_data, step_2_data]
            raise AssertionError(f"Unexpected _run call: {args}")

        client = BdClient()
        client._run = mock_run  # type: ignore[method-assign]

        mol = await client.get_molecule_with_steps("mol-1")

        assert isinstance(mol, Molecule)
        assert mol.root_id == "mol-1"
        assert mol.title == "My Molecule"
        assert mol.status is Status.IN_PROGRESS
        assert mol.assignee == "ralph-choochoo"
        assert mol.description == "desc"
        assert mol.acceptance_criteria == "ac"
        assert len(mol.steps) == 2
        assert mol.steps[0] == Step(
            step_id="step-1", title="Step 1", status=Status.CLOSED, close_reason="done"
        )
        assert mol.steps[1] == Step(
            step_id="step-2", title="Step 2", status=Status.OPEN, close_reason=None
        )

    @pytest.mark.asyncio
    async def test_excludes_blocks_and_needs_dependents(self) -> None:
        root_data = {
            "id": "mol-2",
            "title": "Molecule Two",
            "status": "open",
            "dependents": [
                {"bead_id": "step-a", "dependency_type": "parent"},
                {"bead_id": "other-mol", "dependency_type": "blocks"},
                {"bead_id": "another", "dependency_type": "needs"},
            ],
            "dependencies": [],
        }
        step_a_data = {"id": "step-a", "title": "Step A", "status": "open"}

        async def mock_run(*args: str) -> Any:
            if args == ("show", "mol-2"):
                return root_data
            if args == ("show", "step-a"):
                return [step_a_data]
            raise AssertionError(f"Unexpected _run call: {args}")

        client = BdClient()
        client._run = mock_run  # type: ignore[method-assign]

        mol = await client.get_molecule_with_steps("mol-2")

        assert len(mol.steps) == 1
        assert mol.steps[0].step_id == "step-a"

    @pytest.mark.asyncio
    async def test_handles_list_response_for_step_data(self) -> None:
        """When _run returns a list for a batched step show, items are parsed."""
        root_data = {
            "id": "mol-3",
            "title": "Molecule Three",
            "status": "open",
            "dependents": [
                {"bead_id": "step-x", "dependency_type": "parent"},
            ],
            "dependencies": [],
        }
        step_x_list = [{"id": "step-x", "title": "Step X", "status": "open"}]

        async def mock_run(*args: str) -> Any:
            if args == ("show", "mol-3"):
                return root_data
            if args == ("show", "step-x"):
                return step_x_list
            raise AssertionError(f"Unexpected _run call: {args}")

        client = BdClient()
        client._run = mock_run  # type: ignore[method-assign]

        mol = await client.get_molecule_with_steps("mol-3")

        assert len(mol.steps) == 1
        assert mol.steps[0].step_id == "step-x"

    @pytest.mark.asyncio
    async def test_handles_empty_list_response_for_step(self) -> None:
        """When _run returns an empty list for batched steps, no steps are parsed."""
        root_data = {
            "id": "mol-4",
            "title": "Molecule Four",
            "status": "open",
            "dependents": [
                {"bead_id": "step-z", "dependency_type": "parent"},
            ],
            "dependencies": [],
        }

        async def mock_run(*args: str) -> Any:
            if args == ("show", "mol-4"):
                return root_data
            if args == ("show", "step-z"):
                return []
            raise AssertionError(f"Unexpected _run call: {args}")

        client = BdClient()
        client._run = mock_run  # type: ignore[method-assign]

        mol = await client.get_molecule_with_steps("mol-4")

        # Empty list from batched show → no parseable dict items
        assert len(mol.steps) == 0

    @pytest.mark.asyncio
    async def test_handles_non_dict_response_for_step(self) -> None:
        """Non-dict/non-list _run response yields no parsed steps."""
        root_data = {
            "id": "mol-5",
            "title": "Molecule Five",
            "status": "open",
            "dependents": [
                {"bead_id": "step-q", "dependency_type": "parent"},
            ],
            "dependencies": [],
        }

        async def mock_run(*args: str) -> Any:
            if args == ("show", "mol-5"):
                return root_data
            if args == ("show", "step-q"):
                return "unexpected-string"
            raise AssertionError(f"Unexpected _run call: {args}")

        client = BdClient()
        client._run = mock_run  # type: ignore[method-assign]

        mol = await client.get_molecule_with_steps("mol-5")

        # Non-dict/non-list response → no parseable items
        assert len(mol.steps) == 0

    @pytest.mark.asyncio
    async def test_no_dependents(self) -> None:
        """A molecule with no dependents yields zero steps."""
        root_data = {
            "id": "mol-6",
            "title": "Lonely Molecule",
            "status": "open",
            "dependents": [],
            "dependencies": [],
        }

        async def mock_run(*args: str) -> Any:
            if args == ("show", "mol-6"):
                return root_data
            raise AssertionError(f"Unexpected _run call: {args}")

        client = BdClient()
        client._run = mock_run  # type: ignore[method-assign]

        mol = await client.get_molecule_with_steps("mol-6")

        assert mol.root_id == "mol-6"
        assert mol.steps == []
