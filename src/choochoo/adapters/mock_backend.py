"""MockBackend — programmable test backend for e2e tests.

Does NOT launch a real agent subprocess.  Instead, it reads a
configuration from a JSON file (path in ``CHOOCHOO_MOCK_CONFIG`` env
var) and yields synthetic events according to the scenario.

**Scenario sequencing**: the config contains a ``scenarios`` list.
Each invocation of :meth:`launch` pops the next scenario from the
list.  When only one scenario remains, it is reused for all subsequent
invocations (last-scenario-sticks semantics).

**Config fields per scenario**:

- ``auto_close_steps`` (bool) — emit close events for all steps
- ``steps_to_close`` (list[str]) — specific step IDs to close
- ``steps_to_leave_open`` (list[str]) — step IDs to leave open
- ``steps_to_block`` (list[str]) — step IDs to mark as blocked
- ``steps_to_defer`` (list[str]) — step IDs to mark as deferred
- ``close_reasons`` (dict[str, str]) — step_id → close reason text
- ``exit_code`` (int) — simulated process exit code
- ``handoff_after_step`` (str | None) — send SIGUSR1 after this step
- ``timeout_behavior`` (bool) — if True, block indefinitely
- ``emit_events`` (list[dict]) — raw event dicts to emit
- ``post_complete_script`` (str | None) — shell command to run after steps,
  before ResultEvent (cwd = repo root); used to simulate concurrent commits
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import subprocess
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from choochoo.domain.events import (
    Event,
    ResultEvent,
    TextEvent,
    ThinkingEvent,
    ToolResultEvent,
    ToolUseEvent,
    UsageEvent,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MockScenario:
    """Configuration for a single mock invocation."""

    auto_close_steps: bool = False
    steps_to_close: list[str] = field(default_factory=list)
    steps_to_leave_open: list[str] = field(default_factory=list)
    steps_to_block: list[str] = field(default_factory=list)
    steps_to_defer: list[str] = field(default_factory=list)
    close_reasons: dict[str, str] = field(default_factory=dict)
    exit_code: int = 0
    handoff_after_step: str | None = None
    timeout_behavior: bool = False
    emit_events: list[dict[str, Any]] = field(default_factory=list)
    post_complete_script: str | None = None


@dataclass
class MockConfig:
    """Top-level configuration holding an ordered list of scenarios.

    When ``scenarios`` has more than one entry, each :meth:`MockBackend.launch`
    call pops the first.  The last remaining scenario is never popped so it can
    be reused indefinitely.
    """

    scenarios: list[MockScenario] = field(default_factory=list)

    def next_scenario(self) -> MockScenario:
        """Return the next scenario, consuming it if more than one remains."""
        if not self.scenarios:
            return MockScenario()
        if len(self.scenarios) == 1:
            return self.scenarios[0]
        return self.scenarios.pop(0)


def _parse_scenario(data: dict[str, Any]) -> MockScenario:
    """Parse a raw JSON dict into a :class:`MockScenario`."""
    return MockScenario(
        auto_close_steps=data.get("auto_close_steps", False),
        steps_to_close=data.get("steps_to_close", []),
        steps_to_leave_open=data.get("steps_to_leave_open", []),
        steps_to_block=data.get("steps_to_block", []),
        steps_to_defer=data.get("steps_to_defer", []),
        close_reasons=data.get("close_reasons", {}),
        exit_code=data.get("exit_code", 0),
        handoff_after_step=data.get("handoff_after_step", None),
        timeout_behavior=data.get("timeout_behavior", False),
        emit_events=data.get("emit_events", []),
        post_complete_script=data.get("post_complete_script"),
    )


def load_mock_config(path: str | Path) -> MockConfig:
    """Load a :class:`MockConfig` from a JSON file."""
    with open(path) as f:
        raw = json.load(f)
    scenarios_raw: list[dict[str, Any]] = raw.get("scenarios", [])
    # If no scenarios key, treat the whole file as a single scenario
    if not scenarios_raw and any(
        k in raw
        for k in (
            "auto_close_steps",
            "steps_to_close",
            "steps_to_leave_open",
            "steps_to_block",
            "steps_to_defer",
            "close_reasons",
            "exit_code",
            "handoff_after_step",
            "timeout_behavior",
            "emit_events",
        )
    ):
        scenarios_raw = [raw]
    scenarios = [_parse_scenario(s) for s in scenarios_raw]
    return MockConfig(scenarios=scenarios)


def _build_event(raw: dict[str, Any]) -> Event | None:
    """Convert a raw event dict into a domain Event, or None if invalid."""
    event_type = raw.get("type", "")
    if event_type == "text":
        return TextEvent(text=raw.get("text", ""))
    if event_type == "thinking":
        return ThinkingEvent(text=raw.get("text", ""))
    if event_type == "tool_use":
        return ToolUseEvent(
            tool_name=raw.get("tool_name", ""),
            tool_input=raw.get("tool_input", ""),
        )
    if event_type == "tool_result":
        return ToolResultEvent(
            output=raw.get("output", ""),
            is_error=raw.get("is_error", False),
        )
    if event_type == "usage":
        return UsageEvent(
            input_tokens=raw.get("input_tokens", 0),
            output_tokens=raw.get("output_tokens", 0),
            cache_read_tokens=raw.get("cache_read_tokens", 0),
            cache_write_tokens=raw.get("cache_write_tokens", 0),
        )
    if event_type == "result":
        return ResultEvent(
            duration_seconds=raw.get("duration_seconds", 0.0),
            cost_usd=raw.get("cost_usd", 0.0),
            is_success=raw.get("is_success", True),
        )
    return None


def _bd_discover_steps(mol_id: str, cwd: Path | None) -> list[str]:
    """Query bd to discover step IDs for a molecule.

    Returns an empty list if bd is not available or the query fails.
    """
    try:
        result = subprocess.run(
            ["bd", "show", mol_id, "--json"],
            capture_output=True,
            text=True,
            cwd=str(cwd) if cwd else None,
            timeout=10,
        )
        if result.returncode != 0:
            return []
        data = json.loads(result.stdout.strip())
        if isinstance(data, list):
            data = data[0] if data else {}
        if not isinstance(data, dict):
            return []
        dependents = data.get("dependents", [])
        return [
            d.get("bead_id", d.get("id", ""))
            for d in dependents
            if d and d.get("dependency_type") not in ("blocks", "needs")
        ]
    except (subprocess.TimeoutExpired, json.JSONDecodeError, OSError):
        return []


def _bd_close_step(step_id: str, cwd: Path | None) -> bool:
    """Close a step in the beads DB via ``bd close``.

    Returns ``True`` if the close succeeded, ``False`` otherwise.
    A real agent would call ``bd update <step> --status in_progress``
    then ``bd close <step>``.  We combine both for simplicity.

    Note: ``bd close`` may return exit code 0 even when the bead cannot
    be closed (e.g. blocked by open dependencies).  We check for the
    ``"cannot close"`` sentinel in stdout/stderr to detect this case.
    """
    try:
        # First set to in_progress (required before close)
        r1 = subprocess.run(
            ["bd", "update", step_id, "--status", "in_progress"],
            capture_output=True,
            text=True,
            cwd=str(cwd) if cwd else None,
            timeout=10,
        )
        if r1.returncode != 0:
            return False
        # Then close
        r2 = subprocess.run(
            ["bd", "close", step_id, "--reason", "done"],
            capture_output=True,
            text=True,
            cwd=str(cwd) if cwd else None,
            timeout=10,
        )
        if r2.returncode != 0:
            return False
        # bd close may exit 0 but print "cannot close" on stdout
        combined = (r2.stdout + r2.stderr).lower()
        if "cannot close" in combined:
            return False
        return True
    except (subprocess.TimeoutExpired, OSError):
        return False


def _bd_update_status(step_id: str, status: str, cwd: Path | None) -> None:
    """Update a step's status in the beads DB via ``bd update``.

    Silently ignores failures.
    """
    try:
        subprocess.run(
            ["bd", "update", step_id, "--status", status],
            capture_output=True,
            text=True,
            cwd=str(cwd) if cwd else None,
            timeout=10,
        )
    except (subprocess.TimeoutExpired, OSError):
        pass


class MockBackend:
    """Programmable test backend — no real agent subprocess.

    Parameters
    ----------
    config:
        A :class:`MockConfig` controlling scenario sequencing and
        per-invocation behaviour.  If ``None``, reads the config path
        from ``CHOOCHOO_MOCK_CONFIG`` env var at first launch.
    """

    def __init__(self, config: MockConfig | None = None) -> None:
        self._config = config
        self._invocation_count: int = 0
        self._last_return_code: int | None = None
        self._last_stderr: str = ""

    @property
    def invocation_count(self) -> int:
        """Number of completed launch() invocations."""
        return self._invocation_count

    @property
    def config(self) -> MockConfig | None:
        """The current config, if loaded."""
        return self._config

    @property
    def last_return_code(self) -> int | None:
        """Return code of the last simulated process."""
        return self._last_return_code

    @property
    def last_stderr(self) -> str:
        """Always empty for mock backend."""
        return self._last_stderr

    def _ensure_config(self) -> MockConfig:
        """Load config lazily from env var if not already set."""
        if self._config is None:
            config_path = os.environ.get("CHOOCHOO_MOCK_CONFIG", "")
            if config_path:
                self._config = load_mock_config(config_path)
            else:
                self._config = MockConfig()
        return self._config

    async def launch(
        self,
        prompt: str,
        worktree_path: Path,
        env: dict[str, str] | None = None,
        extra_args: list[str] | None = None,
        log_path: Path | None = None,
    ) -> AsyncIterator[Event]:
        """Yield events according to the current scenario.

        Each call consumes the next scenario from the config.  The last
        scenario is reused when all others are exhausted.

        When *log_path* is provided, each event is serialised as NDJSON
        to the file — mirroring what real backends do with raw subprocess
        output.
        """
        config = self._ensure_config()
        scenario = config.next_scenario()
        self._invocation_count += 1
        logger.debug(
            "MockBackend.launch invocation=%d mol_id=%s worktree=%s",
            self._invocation_count,
            prompt,
            worktree_path,
        )

        self._last_return_code = scenario.exit_code

        log_file = None
        if log_path is not None:
            try:
                log_file = open(log_path, "a")
            except OSError:
                pass

        # Extract mol_id from structured JSON prompt
        prompt_data = json.loads(prompt)
        mol_id = prompt_data["mol_id"]

        try:
            async for event in self._emit_scenario(
                scenario, mol_id=mol_id, worktree_path=worktree_path
            ):
                if log_file is not None:
                    log_file.write(json.dumps({"type": type(event).__name__}) + "\n")
                    log_file.flush()
                yield event
        finally:
            if log_file is not None:
                log_file.close()

    async def _emit_scenario(
        self,
        scenario: MockScenario,
        mol_id: str = "",
        worktree_path: Path | None = None,
    ) -> AsyncIterator[Event]:
        """Generate events for a single scenario."""
        logger.debug(
            "Emitting scenario: close=%s block=%s defer=%s exit_code=%d",
            scenario.steps_to_close,
            scenario.steps_to_block,
            scenario.steps_to_defer,
            scenario.exit_code,
        )
        # Handle timeout_behavior: block indefinitely
        if scenario.timeout_behavior:
            # Yield a text event to indicate blocking, then block forever
            yield TextEvent(text="[mock] blocking indefinitely")
            # Block forever (caller must kill/cancel)
            await asyncio.Event().wait()
            return

        # Emit scripted events
        for raw in scenario.emit_events:
            event = _build_event(raw)
            if event is not None:
                yield event

        # Build step action events
        all_step_ids: list[str] = []
        all_step_ids.extend(scenario.steps_to_close)
        all_step_ids.extend(scenario.steps_to_block)
        all_step_ids.extend(scenario.steps_to_defer)

        # Determine repo root for bd calls (worktree is at repo/.choochoo/worktrees/mol)
        repo_dir = worktree_path.parent.parent.parent if worktree_path else None

        # Emit step-close events as tool_use/tool_result pairs
        for step_id in scenario.steps_to_close:
            reason = scenario.close_reasons.get(step_id, "done")
            if mol_id and repo_dir:
                _bd_close_step(step_id, repo_dir)
            yield ToolUseEvent(
                tool_name="close_step",
                tool_input=json.dumps({"step_id": step_id, "reason": reason}),
            )
            yield ToolResultEvent(output=f"Step {step_id} closed", is_error=False)
            # Check if we should handoff after this step
            if scenario.handoff_after_step == step_id:
                os.kill(os.getpid(), signal.SIGUSR1)

        # Emit step-block events
        for step_id in scenario.steps_to_block:
            reason = scenario.close_reasons.get(step_id, "blocked")
            if mol_id and repo_dir:
                _bd_update_status(step_id, "blocked", repo_dir)
            yield ToolUseEvent(
                tool_name="block_step",
                tool_input=json.dumps({"step_id": step_id, "reason": reason}),
            )
            yield ToolResultEvent(output=f"Step {step_id} blocked", is_error=False)
            if scenario.handoff_after_step == step_id:
                os.kill(os.getpid(), signal.SIGUSR1)

        # Emit step-defer events
        for step_id in scenario.steps_to_defer:
            reason = scenario.close_reasons.get(step_id, "deferred")
            if mol_id and repo_dir:
                _bd_update_status(step_id, "deferred", repo_dir)
            yield ToolUseEvent(
                tool_name="defer_step",
                tool_input=json.dumps({"step_id": step_id, "reason": reason}),
            )
            yield ToolResultEvent(output=f"Step {step_id} deferred", is_error=False)
            if scenario.handoff_after_step == step_id:
                os.kill(os.getpid(), signal.SIGUSR1)

        # Auto-close: emit close for any steps not already handled
        if scenario.auto_close_steps:
            # steps_to_leave_open are excluded from auto-close
            already_handled = (
                set(scenario.steps_to_close)
                | set(scenario.steps_to_block)
                | set(scenario.steps_to_defer)
                | set(scenario.steps_to_leave_open)
            )
            # Emit a generic "auto-close" marker
            yield TextEvent(
                text=json.dumps(
                    {
                        "action": "auto_close",
                        "excluded": sorted(already_handled),
                    }
                )
            )
            # Actually close steps in bd when running in e2e mode
            # (i.e. when mol_id is provided and bd is accessible).
            # Steps may have dependencies (needs), so we iterate in
            # multiple passes until all closable steps are closed.
            if mol_id:
                repo_dir = worktree_path.parent.parent.parent if worktree_path else None
                auto_step_ids = _bd_discover_steps(mol_id, repo_dir)
                remaining = [sid for sid in auto_step_ids if sid not in already_handled]
                max_passes = len(remaining) + 1
                for _pass in range(max_passes):
                    still_open: list[str] = []
                    for step_id in remaining:
                        ok = _bd_close_step(step_id, repo_dir)
                        if ok:
                            yield ToolUseEvent(
                                tool_name="close_step",
                                tool_input=json.dumps(
                                    {"step_id": step_id, "reason": "done"}
                                ),
                            )
                            yield ToolResultEvent(
                                output=f"Step {step_id} closed",
                                is_error=False,
                            )
                        else:
                            still_open.append(step_id)
                    if not still_open:
                        break
                    remaining = still_open

        # Run post_complete_script if provided (e.g. to simulate concurrent
        # commits that cause merge conflicts).  Runs with cwd = repo root.
        if scenario.post_complete_script and repo_dir:
            subprocess.run(
                scenario.post_complete_script,
                shell=True,
                cwd=str(repo_dir),
                capture_output=True,
                timeout=30,
            )

        # Final result event
        yield ResultEvent(
            duration_seconds=0.0,
            cost_usd=0.0,
            is_success=scenario.exit_code == 0,
        )

    def kill(self) -> None:
        """No-op — MockBackend has no subprocess to kill."""
