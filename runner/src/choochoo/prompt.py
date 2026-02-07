"""Prompt construction for choochoo iterations.

Provides an ABC hierarchy for composable, section-based prompts used by
the runner-driven orchestration loop (v2).  The old ``build_prompt()``
function is preserved as a **deprecated** wrapper for backward
compatibility during the transition period.
"""

from __future__ import annotations

import warnings
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from choochoo.state_file import StateFile

# ---------------------------------------------------------------------------
# Context dataclasses
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class StepContext:
    """A single step (child bead) within an epic."""

    step_id: str
    bead_id: str
    title: str
    description: str
    status: str  # "open", "closed", "in_progress", …


@dataclass(frozen=True)
class TaskContext:
    """The epic-level task the agent is working on."""

    epic_id: str
    epic_title: str
    epic_description: str
    acceptance_criteria: str
    category: str
    steps: list[StepContext] = field(default_factory=list)


@dataclass(frozen=True)
class IterationContext:
    """Everything the prompt builder needs for one iteration."""

    task: TaskContext
    state: StateFile | None
    current_commit_hash: str
    retry_attempt: int = 0
    retry_error_context: str | None = None
    files_from_previous: list[str] = field(default_factory=list)
    result_file_path: str = ""


# ---------------------------------------------------------------------------
# Abstractions
# ---------------------------------------------------------------------------


class PromptSection(ABC):
    """A single composable section of the agent prompt."""

    @abstractmethod
    def render(self, ctx: IterationContext) -> str:
        """Return the rendered text for this section."""
        ...


class Prompt(ABC):
    """Base class for prompt builders."""

    @abstractmethod
    def build(self, ctx: IterationContext) -> str:
        """Assemble the full prompt from the given context."""
        ...


# ---------------------------------------------------------------------------
# Concrete sections
# ---------------------------------------------------------------------------


class RoleSection(PromptSection):
    """Static preamble defining the agent's role and constraints."""

    def render(self, ctx: IterationContext) -> str:
        return (
            "You are a coding agent working on a software project. "
            "The runner has pre-selected your task and injected all context below.\n\n"
            "CONSTRAINTS:\n"
            "- Do NOT run `bd` commands for task discovery or lifecycle management.\n"
            "- Do NOT run `git add` or `git commit` — the runner handles git.\n"
            "- Focus exclusively on implementation, testing, and self-verification.\n"
        )


class TaskSection(PromptSection):
    """Epic title, description, acceptance criteria, and step listing."""

    def render(self, ctx: IterationContext) -> str:
        t = ctx.task
        lines = [
            f"## Task: {t.epic_title}",
            f"**Bead ID:** `{t.epic_id}`",
            "",
        ]
        if t.epic_description:
            lines += [t.epic_description, ""]
        if t.acceptance_criteria:
            lines += ["**Acceptance Criteria:**", t.acceptance_criteria, ""]
        if t.steps:
            lines.append("**Steps:**")
            for step in t.steps:
                lines.append(f"- `{step.step_id}` ({step.status}): {step.title}")
            lines.append("")
        return "\n".join(lines)


class StateSection(PromptSection):
    """Injects the state.md body or instructs the agent to create it."""

    def render(self, ctx: IterationContext) -> str:
        if ctx.state is None:
            return (
                "## State\n"
                "No state file exists yet. After completing your work, create "
                "`.choochoo/state.md` with notes about the environment, "
                "project structure, and anything useful for the next iteration.\n"
            )

        header = "## State (from previous iteration)\n"
        body = ctx.state.body.strip()
        if not body:
            return header + "_State file exists but is empty._\n"

        stale = ""
        if ctx.state.commit_hash != ctx.current_commit_hash:
            stale = (
                "\n> **WARNING:** The state file was written at commit "
                f"`{ctx.state.commit_hash}` but HEAD is now "
                f"`{ctx.current_commit_hash}`. Some information may be stale.\n"
            )
        return header + body + "\n" + stale


class StepInstructionsSection(PromptSection):
    """Inlines step descriptions so the agent doesn't need to query."""

    def render(self, ctx: IterationContext) -> str:
        if not ctx.task.steps:
            return ""
        lines = ["## Step Details\n"]
        for step in ctx.task.steps:
            lines.append(f"### {step.step_id} ({step.status})")
            if step.description:
                lines.append(step.description)
            lines.append("")
        return "\n".join(lines)


class ResultFileSection(PromptSection):
    """Instructs the agent to write result.json before exiting."""

    def render(self, ctx: IterationContext) -> str:
        return (
            "## Result File\n"
            f"Before exiting, you MUST write a JSON file to `{ctx.result_file_path}`.\n\n"
            "Schema:\n"
            "```json\n"
            "{\n"
            f'  "bead_id": "{ctx.task.epic_id}",\n'
            '  "outcome": "done | not_done | blocked",\n'
            '  "steps_completed": ["bearings", "implement", "verify"],\n'
            '  "files_changed": ["path/to/file.py"],\n'
            '  "commit_message": "feat: description of change",\n'
            '  "notes": "[LEARNING] anything useful for future iterations"\n'
            "}\n"
            "```\n\n"
            "- `outcome`: `done` = task complete, `not_done` = partial progress, "
            "`blocked` = cannot proceed.\n"
            "- `files_changed`: list every file you created or modified.\n"
            "- `commit_message`: the runner will use this for the git commit.\n"
        )


class EarlyExitSection(PromptSection):
    """Tells the agent it can exit early if the task is already done."""

    def render(self, ctx: IterationContext) -> str:
        return (
            "## Early Exit\n"
            "If the task is already complete (e.g. from a previous iteration), "
            'write the result file with `outcome: "done"` and an empty '
            "`files_changed` list, then exit immediately.\n"
        )


class RetryContextSection(PromptSection):
    """Provides context from a previous failed verification attempt."""

    def render(self, ctx: IterationContext) -> str:
        if ctx.retry_attempt == 0:
            return ""

        lines = [
            f"## Retry (attempt {ctx.retry_attempt + 1})\n",
            "A previous agent attempted this task but **failed post-verification**.",
            "The working tree still contains their changes.\n",
        ]
        if ctx.retry_error_context:
            lines += [
                "**Verification errors:**",
                "```",
                ctx.retry_error_context.strip(),
                "```\n",
            ]
        if ctx.files_from_previous:
            lines.append("**Files from previous attempt:**")
            for f in ctx.files_from_previous:
                lines.append(f"- `{f}`")
            lines.append("")
        lines.append("Fix the issues, then update the result file.\n")
        return "\n".join(lines)


class CaptureSection(PromptSection):
    """GAP and LEARNING capture instructions."""

    def render(self, ctx: IterationContext) -> str:
        return (
            "## Capture\n"
            "In the `notes` field of the result file, record:\n"
            "- `[LEARNING]` — anything you discovered that would help future iterations "
            "(e.g. project structure, test patterns, gotchas).\n"
            "- `[GAP]` — anything missing or unclear in the task description "
            "that blocked progress or required guessing.\n\n"
            "Also update `.choochoo/state.md` with any environment or "
            "project knowledge you gained.\n"
        )


# ---------------------------------------------------------------------------
# Concrete prompts
# ---------------------------------------------------------------------------


class ImplementationPrompt(Prompt):
    """Standard prompt: read state, implement, verify, report."""

    sections: list[type[PromptSection]] = [
        RoleSection,
        TaskSection,
        StateSection,
        StepInstructionsSection,
        ResultFileSection,
        EarlyExitSection,
        CaptureSection,
    ]

    def build(self, ctx: IterationContext) -> str:
        parts = [section().render(ctx) for section in self.sections]
        return "\n".join(part for part in parts if part)


class RetryPrompt(Prompt):
    """Retry prompt: includes verification failure context."""

    sections: list[type[PromptSection]] = [
        RoleSection,
        TaskSection,
        StateSection,
        RetryContextSection,
        StepInstructionsSection,
        ResultFileSection,
        CaptureSection,
    ]

    def build(self, ctx: IterationContext) -> str:
        parts = [section().render(ctx) for section in self.sections]
        return "\n".join(part for part in parts if part)


# ---------------------------------------------------------------------------
# Deprecated legacy wrapper
# ---------------------------------------------------------------------------


def build_prompt(assignee: str = "ralph") -> str:
    """Build the iteration prompt for an agent.

    .. deprecated::
        Use :class:`ImplementationPrompt` or :class:`RetryPrompt` instead.
        This wrapper exists for backward compatibility during the v1 → v2
        transition and will be removed once formula v2 is stable.
    """
    warnings.warn(
        "build_prompt() is deprecated; use ImplementationPrompt or RetryPrompt",
        DeprecationWarning,
        stacklevel=2,
    )
    return f"""\
Run `bd ready --assignee={assignee} --type=epic -n 100 --sort=priority` to see available tasks.

Also run `bd list --status=in_progress --assignee={assignee}` to see what tasks other Ralph agents are currently working on.

Decide which task to work on next. Selection criteria:
1. Priority - higher priority tasks are more important
2. Avoid conflicts - if other Ralph agents have tasks in_progress, you MUST pick a completely different epic. Do NOT work on any task that is a child, parent, or sibling of an in-progress task. Stay away from the entire epic tree that another Ralph is working on.
3. If all high-priority epics are being worked on by other Ralphs, pick a lower-priority epic that is completely unrelated

Pick ONE task, claim it with `bd update <id> --status in_progress`, then execute it according to its description.

One iteration = complete the task AND all its child tasks (if any).

IMPORTANT: After the task and all children are done (or if blocked), EXIT immediately. Do NOT pick up another top-level task. The outer loop will handle the next iteration.
"""
