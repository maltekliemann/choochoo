"""Tests for RunCompoundLoop — enabled guard and max_retries."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from choochoo.application.features.run_compound import CompoundSelection
from choochoo.application.features.run_loop import run_compound_loop
from choochoo.application.features.work_molecule import AgentResult, SignalState
from choochoo.config import Config, VerificationConfig
from choochoo.domain.agent_session import TokenUsage
from choochoo.domain.bead_detail import BeadDetail
from choochoo.domain.compound import Compound
from choochoo.domain.exit_diagnosis import ExitDiagnosis
from choochoo.domain.inspector_result import Passed, VerificationFailed
from choochoo.domain.molecule import Molecule
from choochoo.domain.refinery_result import Merged
from choochoo.domain.status import Status
from choochoo.domain.step import Step

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _zero_tokens() -> TokenUsage:
    return TokenUsage(
        input_tokens=0,
        output_tokens=0,
        cache_read_tokens=0,
        cache_write_tokens=0,
        cost_usd=0.0,
    )


def _mol_all_closed(mol_id: str = "mol-1") -> Molecule:
    return Molecule(
        root_id=mol_id,
        title="Test Molecule",
        status=Status.IN_PROGRESS,
        steps=[
            Step(
                step_id="s1",
                title="Step 1",
                status=Status.CLOSED,
                close_reason="done",
            ),
        ],
    )


def _completion_result(mol_id: str = "mol-1") -> AgentResult:
    return AgentResult(
        diagnosis=ExitDiagnosis.COMPLETION,
        molecule=_mol_all_closed(mol_id),
        exit_code=0,
        duration_seconds=10.0,
        token_usage=_zero_tokens(),
        steps_closed_this_session=["s1"],
    )


def _make_selection(mol_id: str = "mol-1") -> CompoundSelection:
    detail = BeadDetail(bead_id=mol_id, title="Test", status="in_progress")
    return CompoundSelection(
        compound=Compound(molecules=[mol_id]),
        molecule_detail=detail,
        feature_branch="choochoo/mol-1",
        skip_claim=False,
        molecule_details={mol_id: detail},
    )


# Patch targets (module where they're imported into run_loop)
_LOOP = "choochoo.application.features.run_loop"
_PATCHES = {
    "setup_worktree": f"{_LOOP}.setup_worktree",
    "configure_precompact_hook": f"{_LOOP}.configure_precompact_hook",
    "build_agent_env": f"{_LOOP}.build_agent_env",
    "handle_handoff": f"{_LOOP}.handle_handoff",
    "inspect_molecule": f"{_LOOP}.inspect_molecule",
    "refine_molecule": f"{_LOOP}.refine_molecule",
    "cleanup_compound": f"{_LOOP}.cleanup_compound",
    "session_log_path": f"{_LOOP}.session_log_path",
}


# ---------------------------------------------------------------------------
# Tests: verification.enabled = False skips inspector
# ---------------------------------------------------------------------------


class TestVerificationEnabledGuard:
    """verification.enabled=False skips inspector entirely."""

    @pytest.mark.asyncio
    async def test_disabled_skips_inspector(self, tmp_path: Path) -> None:
        """COMPLETION goes straight to Refinery when disabled."""
        config = Config(
            verification=VerificationConfig(enabled=False),
        )

        beads = AsyncMock()
        beads.get_molecule_with_steps = AsyncMock(return_value=_mol_all_closed())
        beads.claim = AsyncMock()

        output = MagicMock()

        with (
            patch(
                _PATCHES["setup_worktree"],
                new_callable=AsyncMock,
                return_value=tmp_path,
            ),
            patch(_PATCHES["configure_precompact_hook"]),
            patch(_PATCHES["build_agent_env"], return_value={}),
            patch(
                _PATCHES["handle_handoff"],
                new_callable=AsyncMock,
                return_value=_completion_result(),
            ),
            patch(
                _PATCHES["inspect_molecule"],
                new_callable=AsyncMock,
            ) as mock_inspect,
            patch(
                _PATCHES["refine_molecule"],
                new_callable=AsyncMock,
                return_value=Merged(commit_sha="abc123"),
            ),
            patch(
                _PATCHES["cleanup_compound"],
                new_callable=AsyncMock,
            ),
            patch(
                _PATCHES["session_log_path"],
                return_value=tmp_path / "log.jsonl",
            ),
        ):
            result = await run_compound_loop(
                beads=beads,
                git=MagicMock(),
                shell=MagicMock(),
                backend=MagicMock(),
                output=output,
                selection=_make_selection(),
                config=config,
                signal_state=SignalState(),
                log_dir=tmp_path,
                agent_args=None,
            )

            mock_inspect.assert_not_called()
            assert result.success is True
            assert result.statuses == {"mol-1": "done"}

    @pytest.mark.asyncio
    async def test_enabled_calls_inspector(self, tmp_path: Path) -> None:
        """With verification enabled (default), inspector IS called."""
        config = Config(
            verification=VerificationConfig(enabled=True, checks=["just check"]),
        )

        beads = AsyncMock()
        beads.get_molecule_with_steps = AsyncMock(return_value=_mol_all_closed())
        beads.claim = AsyncMock()

        with (
            patch(
                _PATCHES["setup_worktree"],
                new_callable=AsyncMock,
                return_value=tmp_path,
            ),
            patch(_PATCHES["configure_precompact_hook"]),
            patch(_PATCHES["build_agent_env"], return_value={}),
            patch(
                _PATCHES["handle_handoff"],
                new_callable=AsyncMock,
                return_value=_completion_result(),
            ),
            patch(
                _PATCHES["inspect_molecule"],
                new_callable=AsyncMock,
                return_value=Passed(),
            ) as mock_inspect,
            patch(
                _PATCHES["refine_molecule"],
                new_callable=AsyncMock,
                return_value=Merged(commit_sha="abc123"),
            ),
            patch(
                _PATCHES["cleanup_compound"],
                new_callable=AsyncMock,
            ),
            patch(
                _PATCHES["session_log_path"],
                return_value=tmp_path / "log.jsonl",
            ),
        ):
            result = await run_compound_loop(
                beads=beads,
                git=MagicMock(),
                shell=MagicMock(),
                backend=MagicMock(),
                output=MagicMock(),
                selection=_make_selection(),
                config=config,
                signal_state=SignalState(),
                log_dir=tmp_path,
                agent_args=None,
            )

            mock_inspect.assert_called_once()
            assert result.success is True


# ---------------------------------------------------------------------------
# Tests: verification.max_retries controls retry count
# ---------------------------------------------------------------------------


class TestVerificationMaxRetries:
    """verification.max_retries controls verification retry count."""

    @pytest.mark.asyncio
    async def test_uses_verification_max_retries(self, tmp_path: Path) -> None:
        """Retries use verification.max_retries, not config.max_retries."""
        config = Config(
            max_retries=10,  # top-level: should NOT be used
            verification=VerificationConfig(
                enabled=True,
                checks=["just check"],
                max_retries=1,  # should reject after 1 retry
            ),
        )

        call_count = 0

        async def _handle_handoff_side_effect(
            **kwargs: Any,
        ) -> AgentResult:
            return _completion_result()

        async def _inspect_side_effect(
            **kwargs: Any,
        ) -> VerificationFailed:
            nonlocal call_count
            call_count += 1
            return VerificationFailed(
                errors=["fail"],
                retry_count=int(kwargs.get("retry_count", 0)),
            )

        beads = AsyncMock()
        beads.get_molecule_with_steps = AsyncMock(return_value=_mol_all_closed())
        beads.claim = AsyncMock()
        beads.update_status = AsyncMock()
        beads.comment = AsyncMock()

        with (
            patch(
                _PATCHES["setup_worktree"],
                new_callable=AsyncMock,
                return_value=tmp_path,
            ),
            patch(_PATCHES["configure_precompact_hook"]),
            patch(_PATCHES["build_agent_env"], return_value={}),
            patch(
                _PATCHES["handle_handoff"],
                new_callable=AsyncMock,
                side_effect=_handle_handoff_side_effect,
            ),
            patch(
                _PATCHES["inspect_molecule"],
                new_callable=AsyncMock,
                side_effect=_inspect_side_effect,
            ),
            patch(
                _PATCHES["refine_molecule"],
                new_callable=AsyncMock,
                return_value=Merged(commit_sha="abc123"),
            ),
            patch(
                _PATCHES["cleanup_compound"],
                new_callable=AsyncMock,
            ),
            patch(
                _PATCHES["session_log_path"],
                return_value=tmp_path / "log.jsonl",
            ),
        ):
            with pytest.raises(Exception, match="Compound failed"):
                await run_compound_loop(
                    beads=beads,
                    git=MagicMock(),
                    shell=MagicMock(),
                    backend=MagicMock(),
                    output=MagicMock(),
                    selection=_make_selection(),
                    config=config,
                    signal_state=SignalState(),
                    log_dir=tmp_path,
                    agent_args=None,
                )

            # Rejected after 1 verification failure
            assert call_count == 1

            # Rejection comment uses verification.max_retries
            beads.comment.assert_called_once()
            comment_text = beads.comment.call_args[0][1]
            assert "max_retries=1" in comment_text
