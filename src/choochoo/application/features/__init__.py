"""Application features for the Choo Choo runner."""

from choochoo.application.features.cleanup_compound import (
    cleanup_compound,
    kill_orphan_pids,
    tombstone_compound,
    tombstone_molecule,
)
from choochoo.application.features.inspect_molecule import (
    inspect_molecule,
    inspect_vote,
    run_verification,
)
from choochoo.application.features.recover_crash import (
    OrphanedWorktree,
    RecoverySelection,
    detect_orphaned_worktrees,
    reconstruct_compound,
    recover_crash,
    resolve_recovery_compound,
)
from choochoo.application.features.refine_molecule import refine_molecule
from choochoo.application.features.run_compound import (
    CompoundSelection,
    detect_feature_branch,
    resolve_compound,
    select_compound,
    select_molecule_normal,
    select_molecule_recover,
)
from choochoo.application.features.run_loop import CompoundResult, run_compound_loop
from choochoo.application.features.work_molecule import (
    AgentResult,
    SignalState,
    build_agent_env,
    configure_precompact_hook,
    handle_handoff,
    run_agent,
    setup_worktree,
)
from choochoo.exceptions import CompoundSelectionError, NoWorkAvailableError

__all__ = [
    "AgentResult",
    "CompoundResult",
    "CompoundSelection",
    "OrphanedWorktree",
    "RecoverySelection",
    "cleanup_compound",
    "CompoundSelectionError",
    "NoWorkAvailableError",
    "SignalState",
    "build_agent_env",
    "configure_precompact_hook",
    "detect_feature_branch",
    "detect_orphaned_worktrees",
    "handle_handoff",
    "inspect_molecule",
    "inspect_vote",
    "kill_orphan_pids",
    "reconstruct_compound",
    "recover_crash",
    "refine_molecule",
    "resolve_compound",
    "resolve_recovery_compound",
    "run_agent",
    "run_compound_loop",
    "run_verification",
    "select_compound",
    "select_molecule_normal",
    "select_molecule_recover",
    "setup_worktree",
    "tombstone_compound",
    "tombstone_molecule",
]
