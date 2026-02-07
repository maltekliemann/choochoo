---
title: "Choochoo Runner"
created: 2026-01-29
poured:
  - choo-choo-ralph-mol-hwnl
  - choo-choo-ralph-mol-3fyp
  - choo-choo-ralph-mol-ozk3
  - choo-choo-ralph-mol-0vgf
  - choo-choo-ralph-mol-mzzn
  - choo-choo-ralph-mol-n45j
  - choo-choo-ralph-mol-tded
  - choo-choo-ralph-mol-fs6p
  - choo-choo-ralph-mol-vcuf
  - choo-choo-ralph-mol-h2h2
  - choo-choo-ralph-mol-jvd8
  - choo-choo-ralph-mol-rr5i
  - choo-choo-ralph-mol-qyx7
  - choo-choo-ralph-mol-4thj
  - choo-choo-ralph-mol-fozd
  - choo-choo-ralph-mol-pwhs
  - choo-choo-ralph-mol-t70s
  - choo-choo-ralph-mol-oz23
  - choo-choo-ralph-mol-nm1z
  - choo-choo-ralph-mol-sjpo
  - choo-choo-ralph-mol-7lvk
  - choo-choo-ralph-mol-6xo8
  - choo-choo-ralph-mol-uqcd
  - choo-choo-ralph-mol-9swn
  - choo-choo-ralph-mol-ftb6
  - choo-choo-ralph-mol-ppns
  - choo-choo-ralph-mol-b38y
  - choo-choo-ralph-mol-uq4z
  - choo-choo-ralph-mol-65bc
  - choo-choo-ralph-mol-6mp1
  - choo-choo-ralph-mol-tqc7
  - choo-choo-ralph-mol-8m5u
  - choo-choo-ralph-mol-jaew
  - choo-choo-ralph-mol-4s3t
  - choo-choo-ralph-mol-u9ok
  - choo-choo-ralph-mol-wrcd
  - choo-choo-ralph-mol-g9ea
  - choo-choo-ralph-mol-s0fx
  - choo-choo-ralph-mol-78ao
  - choo-choo-ralph-mol-aosm
  - choo-choo-ralph-mol-brpv
  - choo-choo-ralph-mol-p0de
  - choo-choo-ralph-mol-px6p
  - choo-choo-ralph-mol-mnkt
  - choo-choo-ralph-mol-9z5m
  - choo-choo-ralph-mol-yg6f
  - choo-choo-ralph-mol-je5c
  - choo-choo-ralph-mol-bdpa
  - choo-choo-ralph-mol-en36
  - choo-choo-ralph-mol-viff
  - choo-choo-ralph-mol-nu77
  - choo-choo-ralph-mol-1mp3
  - choo-choo-ralph-mol-l7u9
  - choo-choo-ralph-mol-i1x1
  - choo-choo-ralph-mol-ifxi
iteration: 7
auto_discovery: false
auto_learnings: false
---
<project_specification>
<project_name>Choochoo Runner</project_name>

  <overview>
    Replace the bash-based Ralph runner (ralph.sh, ralph-once.sh, ralph-format.sh) with a Python CLI (`choochoo`) that supports multiple agent backends. Both Claude and Cursor backends use subprocess integration with stream-json parsing for a uniform abstraction. The runner handles work discovery via a BeadsClient abstraction (SQLite primary, CLI fallback), loop orchestration, formatted terminal output, token tracking, and structured logging. Task mutation (claim, update, close, comment) remains inside the agent session via `bd` CLI calls -- the runner only reads.
  </overview>

  <context>
    <existing_patterns>
      - Runner is currently 3 bash scripts: ralph.sh (loop), ralph-once.sh (single iteration), ralph-format.sh (output formatting)
      - ralph.sh makes 1 direct `bd` call (pre-flight count) and embeds 2 `bd` calls in the Claude prompt
      - The prompt is hardcoded inline in ralph.sh (lines 44-58) as a string passed to `claude -p "..."`
      - ralph-format.sh parses Claude's `stream-json` output line-by-line with jq, applies ANSI colors, tracks token usage
      - Formulas (TOML) define multi-step workflows; the runner doesn't interact with formulas directly
      - Install command copies templates to user project root and `.beads/formulas/`
      - Plugin uses `${CLAUDE_PLUGIN_ROOT}` to locate template files
      - Known bug: original runner missed `--epic` flag in `bd ready` calls, causing "No tasks found" errors when using epic-based pouring. Fixed in latest commit. The Python runner must account for this.
    </existing_patterns>
    <integration_points>
      - Beads SQLite database at `.beads/beads.db` for read-only work discovery (Beads docs recommend SQLite for extensions)
      - `bd` CLI for all write operations (stays inside agent session, not the runner) and as fallback for reads
      - Claude Code CLI (`claude`) launched as subprocess with `--output-format stream-json`
      - Cursor CLI (`cursor`) launched as subprocess with `--output-format stream-json`
      - Existing formula TOML files in `.beads/formulas/` (unchanged)
      - Install command (`commands/install.md`) will need updating to install the Python runner instead of shell scripts
    </integration_points>
    <beads_schema>
      The Beads SQLite schema (from `internal/storage/sqlite/schema.go`) defines the tables the runner reads.

      **issues** -- core table (~40 columns). Key columns for the runner:
      - `id` TEXT PRIMARY KEY (e.g., "bd-a1b2")
      - `title` TEXT NOT NULL
      - `status` TEXT NOT NULL DEFAULT 'open' (open, in_progress, blocked, deferred, closed, tombstone, pinned, hooked)
      - `priority` INTEGER NOT NULL DEFAULT 2 (0=critical, 4=backlog)
      - `issue_type` TEXT NOT NULL DEFAULT 'task' (task, bug, feature, epic, chore, molecule, etc.)
      - `assignee` TEXT
      - `description` TEXT, `design` TEXT, `acceptance_criteria` TEXT, `notes` TEXT
      - `created_at`, `updated_at`, `closed_at` DATETIME
      - `pinned` INTEGER DEFAULT 0
      - `mol_type` TEXT DEFAULT '' (molecule type, relevant for formula workflows)

      **dependencies** -- typed relationships between issues:
      - `issue_id` TEXT NOT NULL
      - `depends_on_id` TEXT NOT NULL
      - `type` TEXT NOT NULL DEFAULT 'blocks' (blocks, parent-child, related, discovered-from)
      - PRIMARY KEY (issue_id, depends_on_id), FK to issues(id)

      **blocked_issues_cache** -- materialized view for 25x faster dependency queries. Used by `bd ready`. The runner should query this rather than computing blocking relationships manually.

      **labels** -- (issue_id TEXT, label TEXT), PK (issue_id, label)
      **comments** -- (id INTEGER PK, issue_id TEXT, author TEXT, text TEXT, created_at DATETIME)
      **events** -- (id INTEGER PK, issue_id TEXT, event_type TEXT, actor TEXT, old_value, new_value, created_at)

      **Ready-task query pattern** (from EXTENDING.md):
      ```sql
      SELECT i.* FROM issues i
      WHERE i.status = 'open'
      AND i.assignee = ?
      AND NOT EXISTS (
        SELECT 1 FROM blocked_issues_cache WHERE issue_id = i.id
      )
      ORDER BY i.priority ASC
      LIMIT ?
      ```

      **Key indexes**: idx_issues_status, idx_issues_priority, idx_issues_assignee, idx_dependencies_issue, idx_dependencies_depends_on
    </beads_schema>
    <new_technologies>
      - Claude CLI supports `--output-format stream-json` (NDJSON), `--dangerously-skip-permissions`, `-p` for prompt mode
      - Cursor CLI supports `--output-format stream-json` (same NDJSON format), `--force` for permission bypass, `-p` for print mode
      - Both CLIs emit the same stream-json event structure, enabling shared parsing logic
      - Claude Agent SDK (`claude-agent-sdk`) exists but is not used in v1 -- subprocess gives uniform abstraction across backends
    </new_technologies>
    <conventions>
      - Repository splits into runner/ (Python), claude/ (Claude Code plugin), cursor/ (Cursor equivalents)
      - Assignee conventions: `ralph` (loop-picked), `ralph-subagent-*` (spawns agent), `ralph-inline-*` (orchestrator handles)
      - Prompt to Claude includes: list ready tasks, list in-progress tasks (conflict avoidance), pick one, claim it, execute, exit after completion
      - High code quality expected: type hints throughout, clean abstractions, proper error handling, tests
    </conventions>
  </context>

  <tasks>
    <task id="repo-restructure" priority="0" category="infrastructure">
      <title>Restructure repository into runner/claude/cursor</title>
      <description>
        Move existing Claude-specific content under `claude/`. Create `cursor/` for future Cursor equivalents. `runner/` contains the Python package. Update internal references and README. This must happen first -- all other tasks target the new structure.
      </description>
      <steps>
        - Move commands/, skills/, templates/, docs/, .claude-plugin/, .claude/, .agents/ into claude/
        - Create cursor/ with placeholder
        - Update internal path references (install.md, plugin.json, etc.)
        - Update root README.md
      </steps>
      <test_steps>
        1. All Claude content is under claude/
        2. No broken internal references (grep for old paths)
        3. Plugin resolution still works (plugin.json discoverable)
        4. runner/ and cursor/ exist in expected locations
      </test_steps>
      <review></review>
    </task>

    <task id="project-scaffold" priority="0" category="infrastructure">
      <title>Scaffold Python package</title>
      <description>
        Create a Poetry-managed Python package at `runner/` with `src/choochoo/` layout. Dependencies: `click`, `rich`, `aiosqlite`. Dev dependencies: `pytest`, `pytest-asyncio`. Expose a `choochoo` CLI entry point. Depends on: repo-restructure.
      </description>
      <steps>
        - Poetry-managed pyproject.toml with src layout
        - CLI entry point (`choochoo`) with click
        - `python -m choochoo` support
        - Test infrastructure (pytest, conftest.py)
      </steps>
      <test_steps>
        1. Package installs cleanly
        2. `choochoo --help` shows usage with `--backend`, `--max-iterations`, `--verbose`, `--quiet` flags
        3. `python -m choochoo --help` produces the same output
        4. `pytest` discovers and runs tests
      </test_steps>
      <review></review>
    </task>

    <task id="config" priority="1" category="infrastructure">
      <title>Configuration loading</title>
      <description>
        Load configuration from optional `choochoo.toml` in the working directory. CLI flags override file values. All settings have sensible defaults so the config file is never required. Depends on: project-scaffold.
      </description>
      <steps>
        - Config model with defaults for all settings
        - TOML loading from working directory
        - CLI flag override merging (CLI wins over file)
        - Per-backend config sections with `args` list (permission flags are just args, no special handling)
      </steps>
      <test_steps>
        1. Without config file, defaults are used (claude backend, 100 iterations, default args)
        2. Config file values are loaded correctly
        3. CLI flags override config file values
        4. Per-backend args are passed through to the subprocess
      </test_steps>
      <review></review>
    </task>

    <task id="beads-client" priority="0" category="functional">
      <title>BeadsClient abstraction for work discovery</title>
      <description>
        A `BeadsClient` class for read-only work discovery against Beads. Primary path: SQLite queries against `.beads/beads.db` using the schema documented in `<beads_schema>` above (issues table, blocked_issues_cache, dependencies). Fallback: `bd` CLI subprocess if the database is unavailable. Must handle epic-aware task querying (the original runner had a bug with missing `--epic` flag). All methods return typed dataclasses. No write operations. Depends on: project-scaffold.
      </description>
      <steps>
        - `BeadSummary` dataclass (id, title, status, assignee, priority, parent_id, labels)
        - `ready_tasks(assignee, limit)` -- open tasks with no unresolved blockers, correct assignee, epic-aware
        - `in_progress_tasks(assignee)` -- for conflict detection
        - SQLite backend with read-only connection
        - CLI fallback via `bd ready --json` / `bd list --json`
        - Auto-detect: SQLite if db exists, CLI otherwise
      </steps>
      <test_steps>
        1. `ready_tasks` returns results consistent with `bd ready --assignee=ralph --json`
        2. Epic-based tasks (molecules from `bd mol pour`) are included correctly
        3. `in_progress_tasks` matches `bd list --status=in_progress --assignee=ralph --json`
        4. When `.beads/beads.db` is missing, falls back to CLI transparently
        5. `BeadSummary` fields are populated correctly
        6. SQLite connection is read-only
      </test_steps>
      <review></review>
    </task>

    <task id="backend-protocol" priority="0" category="functional">
      <title>Backend protocol and event model</title>
      <description>
        The abstract backend interface and normalized event model. All backends launch a subprocess, parse NDJSON stream-json output, and yield typed event objects. The NDJSON parser is shared across backends. Depends on: project-scaffold.
      </description>
      <steps>
        - Event types: TextEvent, ThinkingEvent, ToolUseEvent (name, input, description), ToolResultEvent (content, is_error), UsageEvent (input/output/cache tokens), ResultEvent (success, duration_ms, total_cost_usd)
        - Backend protocol: `launch(prompt, cwd, args) -> AsyncIterator[Event]`, `is_available() -> bool`
        - Shared NDJSON stream parser: async line reader from subprocess stdout, JSON parsing, event mapping
      </steps>
      <test_steps>
        1. All event types are constructible with correct fields
        2. Backend protocol passes type checking
        3. NDJSON parser correctly maps sample stream-json lines to typed events
      </test_steps>
      <review></review>
    </task>

    <task id="claude-backend" priority="1" category="functional">
      <title>Claude CLI subprocess backend</title>
      <description>
        Claude backend: launches `claude -p <prompt> --output-format stream-json` with configurable args (default: `["--dangerously-skip-permissions"]`). Uses the shared NDJSON parser. Handles subprocess lifecycle. Depends on: backend-protocol.
      </description>
      <steps>
        - Subprocess launch with correct flags
        - Shared NDJSON parser for event streaming
        - Subprocess error handling (non-zero exit, stderr)
        - `is_available()` check
      </steps>
      <test_steps>
        1. `is_available()` reflects whether `claude` is on PATH
        2. Launches successfully and yields events
        3. Configured args are passed to the subprocess
        4. Non-zero exit is reported as an error
      </test_steps>
      <review></review>
    </task>

    <task id="cursor-backend" priority="2" category="functional">
      <title>Cursor CLI subprocess backend</title>
      <description>
        Cursor backend: launches `cursor -p <prompt> --output-format stream-json` with configurable args (default: `["--force"]`). Uses the shared NDJSON parser. Includes a timeout watchdog for Cursor's known print-mode hang bug. Depends on: backend-protocol.
      </description>
      <steps>
        - Subprocess launch with correct flags
        - Shared NDJSON parser for event streaming
        - Timeout watchdog (kill subprocess if no output for configurable duration)
        - Subprocess error handling
        - `is_available()` check
      </steps>
      <test_steps>
        1. `is_available()` reflects whether `cursor` is on PATH
        2. NDJSON parsing produces correct event types (testable with mock subprocess)
        3. Watchdog kills a hung process after timeout
        4. Configured args are passed to the subprocess
      </test_steps>
      <review></review>
    </task>

    <task id="runner-loop" priority="0" category="functional">
      <title>Main runner loop and prompt construction</title>
      <description>
        The core orchestration loop. Each iteration: check for ready work via BeadsClient, build the prompt, launch the backend, consume events while formatting output, increment counter. Exit conditions: no ready work, max iterations reached, SIGINT/SIGTERM. On startup, detect orphaned in-progress tasks from a crashed previous run and warn. The prompt is hardcoded in the runner (same approach as ralph.sh) — it tells the agent to list ready tasks, check for conflicts, pick one, claim it, execute, and exit. Depends on: beads-client, config, backend-protocol, output-formatting.
      </description>
      <steps>
        - Iteration loop: check work -> build prompt -> launch backend -> consume events -> repeat
        - Hardcoded prompt matching ralph.sh semantics (bd ready, bd list --status=in_progress, pick, claim, execute, exit)
        - Signal handling: SIGINT/SIGTERM for graceful shutdown
        - Orphan detection: warn on startup if in-progress tasks exist from a previous crashed run
        - End-of-run summary: iterations, tasks completed, total tokens, total cost
      </steps>
      <test_steps>
        1. No ready tasks -> immediate exit with "no work" message
        2. `--max-iterations 1` -> single iteration then exit
        3. SIGINT -> graceful shutdown
        4. Orphaned in-progress tasks -> warning on startup
        5. Iteration counter increments and is displayed
        6. End-of-run summary shows iteration count and token totals
      </test_steps>
      <review></review>
    </task>

    <task id="output-formatting" priority="1" category="functional">
      <title>Terminal output formatting</title>
      <description>
        Formatted terminal output for the runner loop. The runner always produces colored output — formatting is built-in. Consumes the event stream and prints using `rich`. Verbosity is controlled via `--verbose` / `--quiet` CLI flags. Tracks token usage per iteration and cumulative. Depends on: backend-protocol.
      </description>
      <steps>
        - Color by event type: text, tool_use (show tool name + key input), tool_result (truncated), thinking (verbose only)
        - Tool-specific display: Bash shows command, Read/Edit shows path, Grep/Glob shows pattern, Task shows subagent type
        - Three verbosity levels: default (text + tool names), verbose (+ thinking, full tool results), quiet (iteration headers only)
        - Token tracking: per-iteration and cumulative totals
      </steps>
      <test_steps>
        1. Default mode shows text and tool names
        2. `--verbose` additionally shows thinking blocks and full tool results
        3. `--quiet` only shows iteration headers
        4. Token usage accumulates correctly across iterations
        5. End-of-run summary includes token totals
      </test_steps>
      <review></review>
    </task>

    <task id="run-logging" priority="2" category="functional">
      <title>Structured run logging</title>
      <description>
        A logging module imported by the runner loop. Writes a JSON Lines log file per run at `.choo-choo-ralph/logs/{iso-timestamp}.jsonl`. The runner loop calls into it after each iteration and at end-of-run. Depends on: runner-loop.
      </description>
      <steps>
        - RunLogger class: open log file, append iteration entry, write summary, close
        - Per-iteration JSONL entry: iteration number, timestamp, task ID if detectable, duration, token usage, outcome
        - Run summary as final entry: total iterations, total tokens, total cost, total duration
        - Config/backend metadata as first entry
      </steps>
      <test_steps>
        1. Log file is created in `.choo-choo-ralph/logs/`
        2. Each iteration produces a valid JSON line with expected fields
        3. Final line contains run summary
        4. Log file is valid JSONL
      </test_steps>
      <review></review>
    </task>

    <task id="install-update" priority="3" category="infrastructure">
      <title>Update install command for Python runner</title>
      <description>
        Update `commands/install.md` to install the Python runner instead of shell scripts. Check for Python 3.10+, install the choochoo package, copy formulas, create `.choo-choo-ralph/` directory. Warn (don't delete) if old shell scripts are present. Depends on: repo-restructure.
      </description>
      <steps>
        - Add Python 3.10+ prerequisite check
        - Replace shell script copy with package installation
        - Keep formula copy unchanged
        - Warn on old shell scripts (ralph.sh, ralph-once.sh, ralph-format.sh)
        - Verification step: `choochoo --help`
      </steps>
      <test_steps>
        1. Fresh project install: choochoo available, formulas registered
        2. Project with old shell scripts: warning displayed, scripts untouched
        3. `choochoo --help` works after install
      </test_steps>
      <review></review>
    </task>
  </tasks>

  <success_criteria>
    - `choochoo` runs the same workflow as `./ralph.sh` with identical behavior
    - Both backends use subprocess with stream-json -- uniform abstraction
    - Formatted terminal output is built into the runner with configurable verbosity
    - BeadsClient provides clean abstraction over beads with SQLite + CLI fallback
    - Structured logs are written per run
    - Existing formula system is unchanged
    - No breaking changes to spec/pour/harvest commands
    - High code quality: full type hints, clean abstractions, proper error handling, tested
  </success_criteria>
</project_specification>
