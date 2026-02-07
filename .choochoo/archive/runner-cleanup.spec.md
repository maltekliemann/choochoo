---
title: "Runner Cleanup"
created: 2026-01-30
poured:
  - choo-choo-ralph-mol-mol-5qm
  - choo-choo-ralph-mol-mol-k3g
  - choo-choo-ralph-mol-mol-byc
  - choo-choo-ralph-mol-mol-316
  - choo-choo-ralph-mol-mol-pmx
  - choo-choo-ralph-mol-mol-8ds
  - choo-choo-ralph-mol-mol-ne5
  - choo-choo-ralph-mol-mol-c9a
  - choo-choo-ralph-mol-mol-oi9
  - choo-choo-ralph-mol-mol-ns0
  - choo-choo-ralph-mol-mol-f53
  - choo-choo-ralph-mol-mol-0u8
  - choo-choo-ralph-mol-mol-ygx
  - choo-choo-ralph-mol-mol-rxk
  - choo-choo-ralph-mol-mol-45w
  - choo-choo-ralph-mol-mol-5ro
  - choo-choo-ralph-mol-mol-451
  - choo-choo-ralph-mol-mol-m4y
  - choo-choo-ralph-mol-mol-izc
  - choo-choo-ralph-mol-mol-1n7
  - choo-choo-ralph-mol-mol-1dw
  - choo-choo-ralph-mol-mol-y5t
  - choo-choo-ralph-mol-mol-6ji
  - choo-choo-ralph-mol-mol-v4z
  - choo-choo-ralph-mol-mol-ezp
  - choo-choo-ralph-mol-mol-3af
  - choo-choo-ralph-mol-mol-bzp
  - choo-choo-ralph-mol-mol-clp
  - choo-choo-ralph-mol-mol-mjy
iteration: 2
auto_discovery: false
auto_learnings: false
---
<project_specification>
<project_name>Runner Cleanup</project_name>

  <overview>
    Clean up the choochoo Python runner after PR #1 review. Remove dead code and duplicates,
    fix backend wiring (registry, config args, cursor CLI name/flags), fix beads client fallback
    behavior, replace raw Python logging with Rich output, fix broken tests, add a justfile for
    CI, and create Cursor skill equivalents of all Claude commands/skills.
  </overview>

  <context>
    <existing_patterns>
      - Protocol-first design: Backend, Config, BeadsClient, OutputFormatter all defined as Protocols
      - Frozen dataclasses for immutable data (events, bead summaries, config entries)
      - `from __future__ import annotations` in every file
      - AsyncIterator-based event streaming from backends through stream_parser
      - Click-based CLI entry point with TOML config loading
      - Modules use `logger = logging.getLogger(__name__)` consistently
    </existing_patterns>
    <integration_points>
      - cli.py is the main wiring point: loads config, creates backend, beads client, formatter, runner
      - backends/__init__.py has a registry (get_backend) that cli.py currently ignores
      - config.py parses per-backend args into BackendConfig but cli.py never passes them through
      - runner.py consumes Backend, BeadsClient, OutputFormatter protocols
      - output.py (Rich) and output_formatter.py (logging) both implement the OutputFormatter protocol
      - beads_client.py has SQLiteBeadsBackend and CLIBeadsBackend behind a BeadsClient facade
    </integration_points>
    <new_technologies>
      - Cursor Agent CLI: binary is `agent`, print mode is `-p` (boolean flag), prompt is positional arg at end, auto-approve is `-f`/`--force`, output format is `--output-format stream-json`
      - Cursor Agent Skills: SKILL.md files under `.cursor/skills/<name>/SKILL.md`, same YAML frontmatter as Claude (name, description), supports `disable-model-invocation: true` for explicit-only slash commands, references/ subdirectory loaded on demand
      - Cursor reads skills from both `.cursor/skills/` and `.claude/skills/` (cross-tool compatibility)
      - `AGENTS.md` is the tool-agnostic equivalent of `CLAUDE.md` — both tools read it
      - rich.logging.RichHandler for pretty log output in verbose mode
      - just (justfile) for task runner
    </new_technologies>
    <conventions>
      - Tests in runner/tests/ with pytest + pytest-asyncio (asyncio_mode = "auto")
      - Test naming: test_<module>.py, Test<Feature> classes, test_<behavior> methods
      - Stubs/mocks: StubConfig, StubBeadsClient for protocol compliance; unittest.mock for patching
      - pyproject.toml uses poetry-core as build backend
      - Python >= 3.10 required
    </conventions>
  </context>

  <tasks>
    <task id="fix-tests" priority="0" category="infrastructure">
      <title>Fix test environment and get tests passing</title>
      <description>
        Tests currently crash during pytest collection with `TypeError: required field "lineno" missing from alias`.
        This is likely a pytest/pytest-asyncio version incompatibility. Fix the test environment so all
        existing tests collect and run. This must be done first as it gates all subsequent work.
      </description>
      <steps>
        - Diagnose the pytest collection error (check Python version, pytest version, pytest-asyncio version)
        - Fix the incompatibility (pin versions, update test code, or update dependencies)
        - Verify all existing tests collect and run (pass or fail is fine, they just need to execute)
        - Document the fix
      </steps>
      <test_steps>
        1. Run `cd runner && .venv/bin/python -m pytest tests/ -q` — must not crash during collection
        2. All test files should be collected successfully
        3. All existing tests must pass — no failures allowed
      </test_steps>
    </task>

    <task id="justfile" priority="0" category="infrastructure">
      <title>Add justfile with lint and test recipes</title>
      <description>
        Create a justfile at the repo root with recipes for running lints (mypy), formatting (black),
        and tests (pytest). Add black as a dev dependency in pyproject.toml and configure it there
        (line-length 100, target-version py310). This justfile will be referenced by formulas to
        ensure every molecule ends with passing checks.
      </description>
      <steps>
        - Add black to dev dependencies in runner/pyproject.toml
        - Configure black in runner/pyproject.toml: [tool.black] line-length = 100, target-version = ["py310"]
        - Create justfile at repo root
        - Add `test` recipe that runs pytest from the runner directory
        - Add `lint` recipe that runs mypy from the runner directory
        - Add `fmt` recipe that runs black on runner/src/ and runner/tests/
        - Add `fmt-check` recipe that runs black --check on runner/src/ and runner/tests/
        - Add `check` recipe that runs lint, fmt-check, and test in sequence
        - Run black on the codebase to establish a formatting baseline
        - Verify all recipes work
      </steps>
      <test_steps>
        1. Run `just test` — pytest runs and reports results
        2. Run `just lint` — mypy runs and reports results
        3. Run `just fmt` — black formats code in place
        4. Run `just fmt-check` — black checks formatting without modifying files
        5. Run `just check` — runs lint, fmt-check, and test in sequence
      </test_steps>
    </task>

    <task id="delete-dead-code" priority="1" category="infrastructure">
      <title>Delete dead code and duplicate files</title>
      <description>
        Remove files identified as dead, duplicate, or out of scope during PR #1 review:
        - runner/src/choochoo/claude_backend.py (duplicate of backends/claude.py)
        - runner/src/choochoo/output.py (duplicate of output_formatter.py)
        - runner/src/choochoo/install.py (reimplements pip)
        - runner/tests/test_install.py (tests for deleted install.py)
        - cursor/README.md (placeholder, backend lives in runner/)
        - claude/.claude/skills/release-skills/SKILL.md (no clear purpose)

        Keep runner/README.md but replace its contents with useful documentation (architecture
        overview, how to develop, how to run tests). Don't delete it.

        Update all imports that reference deleted modules. The CLI currently imports from
        claude_backend.py — change it to import from backends/claude.py.
      </description>
      <steps>
        - Delete the 6 files listed above (not runner/README.md — that's kept)
        - Rewrite runner/README.md with useful documentation (architecture, development, running tests)
        - Update cli.py to import ClaudeBackend from choochoo.backends.claude instead of choochoo.claude_backend
        - Delete the cursor/ top-level directory
        - Remove any other imports referencing deleted modules
        - Run tests to verify nothing is broken by the deletions
        - Run `just check`
      </steps>
      <test_steps>
        1. The 6 deleted files do not exist on disk
        2. runner/README.md exists with useful documentation (not the old folder structure listing)
        3. `cursor/` directory does not exist
        4. `from choochoo.claude_backend import ClaudeBackend` does NOT appear anywhere
        5. `from choochoo.output import` does NOT appear anywhere
        6. `from choochoo.install import` does NOT appear anywhere
        7. `just check` passes
      </test_steps>
    </task>

    <task id="simplify-backend-registry" priority="1" category="infrastructure">
      <title>Simplify backend registry and wire CLI to use it</title>
      <description>
        The backends/__init__.py uses a try/except ModuleNotFoundError pattern to conditionally
        register CursorBackend. Both backends exist in the same package — no conditional import
        needed. Simplify to a plain dict. Then wire cli.py to use get_backend() instead of
        hardcoding ClaudeBackend.
      </description>
      <steps>
        - Rewrite backends/__init__.py: plain dict mapping "claude" to ClaudeBackend, "cursor" to CursorBackend
        - Remove try/except pattern
        - Update cli.py to call get_backend(config.backend) instead of hardcoded if/else
        - Remove direct ClaudeBackend import from cli.py
        - Run `just check`
      </steps>
      <test_steps>
        1. `choochoo --backend claude` resolves ClaudeBackend
        2. `choochoo --backend cursor` resolves CursorBackend (even if `agent` CLI not installed, error should say backend not available)
        3. `choochoo --backend nonexistent` produces a clear error naming available backends
        4. `just check` passes
      </test_steps>
    </task>

    <task id="wire-backend-config-args" priority="1" category="functional">
      <title>Wire per-backend config args through to backend launch</title>
      <description>
        config.py parses [backends.claude] and [backends.cursor] sections with per-backend args
        lists, but cli.py never passes these to the backend. The runner calls
        backend.launch(prompt, ".", []) with an empty args list. Fix this so that config args
        are passed through.

        Default args from config:
        - claude: ["--dangerously-skip-permissions"]
        - cursor: ["--force"]
      </description>
      <steps>
        - In cli.py, after resolving the backend, look up config.backends[config.backend].args
        - Pass those args to the runner or directly to backend.launch()
        - Update runner.py to accept and forward backend_args
        - Verify default args are passed when no choochoo.toml exists
        - Verify choochoo.toml overrides work
        - Run `just check`
      </steps>
      <test_steps>
        1. With no choochoo.toml, Claude backend receives ["--dangerously-skip-permissions"]
        2. With choochoo.toml setting `[backends.claude] args = ["--model", "opus"]`, those args are passed
        3. Args appear in the subprocess command constructed by the backend
        4. `just check` passes
      </test_steps>
    </task>

    <task id="fix-cursor-backend" priority="1" category="functional">
      <title>Fix Cursor backend: binary name, prompt passing, availability check</title>
      <description>
        The Cursor backend has three bugs:
        1. Binary name is "cursor" — should be "agent"
        2. Prompt is passed as `-p prompt` (treating -p as prompt flag) — should be positional arg at end
        3. is_available() checks for "cursor" — should check for "agent"

        Correct invocation: `agent -p --output-format stream-json --force "the prompt"`
        (where -p is a boolean flag for print mode, prompt is positional at end)
      </description>
      <steps>
        - Change binary name from "cursor" to "agent" in command construction
        - Move prompt from `-p prompt` to a positional argument at the end of the command
        - Keep `-p` as a standalone boolean flag (no value)
        - Update is_available() to check shutil.which("agent")
        - Update default_args handling
        - Run `just check`
      </steps>
      <test_steps>
        1. Command constructed is `agent -p --output-format stream-json --force "prompt text"` (not `agent -p "prompt text" ...`)
        2. is_available() calls shutil.which("agent")
        3. `--force` appears in default args
        4. `-p` appears as a standalone flag without a value following it
        5. Prompt is the last argument in the command list
        6. `just check` passes
      </test_steps>
    </task>

    <task id="fix-beads-client" priority="1" category="functional">
      <title>Remove CLIBeadsBackend fallback, fail clearly when DB missing</title>
      <description>
        CLIBeadsBackend (line 197-301 of beads_client.py) is a full fallback that shells out to `bd`.
        It's the source of the "Database out of sync" runtime error. Remove it. If the SQLite DB
        works, use SQLiteBeadsBackend. If it doesn't, fail with a clear error telling the user
        to initialize beads (`bd init` and `bd sync`).

        Also fix class name: SqLiteBeadsBackend (PascalCase properly).
      </description>
      <steps>
        - Delete CLIBeadsBackend class and _json_to_bead_summary helper
        - Update BeadsClient.__init__ to raise a clear error if .beads/beads.db doesn't exist
        - Rename class to proper capitalization if needed (check current capitalization)
        - Update tests that reference CLIBeadsBackend
        - Run `just check`
      </steps>
      <test_steps>
        1. CLIBeadsBackend class does not exist in beads_client.py
        2. _json_to_bead_summary function does not exist
        3. When .beads/beads.db is missing, BeadsClient raises with a message mentioning `bd init` or `bd sync`
        4. When .beads/beads.db exists, SQLiteBeadsBackend is used
        5. No `bd` subprocess calls remain in beads_client.py
        6. `just check` passes
      </test_steps>
    </task>

    <task id="fix-logging" priority="1" category="functional">
      <title>Replace logging.basicConfig with environment-variable-driven logging</title>
      <description>
        cli.py calls logging.basicConfig(level=level) which leaks ugly log lines to the terminal.
        The CLI should NOT configure its own logging level. Like git (GIT_TRACE) or Rust (RUST_LOG),
        diagnostic logging is controlled from the outside via an environment variable.

        Python has no standard equivalent of RUST_LOG, but the community convention is `LOGLEVEL`
        (see: https://powerfulpython.com/blog/nifty-python-logging-trick/). Use that.

        Two separate concerns:
        1. **User-facing output** (progress, summaries, iteration headers) — controlled by
           `--verbose`/`--quiet` CLI flags, goes through the Rich OutputFormatter. This is what
           the user sees.
        2. **Diagnostic logging** (debug traces, internal state) — controlled by the `LOGLEVEL`
           environment variable. This is for developers troubleshooting the tool. Example:
           `LOGLEVEL=DEBUG choochoo`

        Setup in cli.py entry point:
        - Read `os.environ.get("LOGLEVEL", "WARNING").upper()`
        - Configure only `logging.getLogger("choochoo")` with that level
        - If LOGLEVEL is set to DEBUG or INFO: attach a `rich.logging.RichHandler`
          (show_time=False, show_path=False, markup=True, using same Console as OutputFormatter)
        - Otherwise: attach `logging.NullHandler()`
        - Never call `logging.basicConfig()`. Leave the root logger alone.
        - Remove --verbose/--quiet from controlling Python logging. Those flags only affect
          OutputFormatter verbosity.

        Individual modules keep using `logger = logging.getLogger(__name__)` as normal.
      </description>
      <steps>
        - Remove logging.basicConfig() call from cli.py
        - Add a setup_logging(console) function in cli.py that:
          1. Reads LOGLEVEL from os.environ.get("LOGLEVEL", "WARNING").upper()
          2. Gets logging.getLogger("choochoo")
          3. Clears any existing handlers
          4. If level is DEBUG or INFO: adds RichHandler(console=console, show_time=False, show_path=False, markup=True)
          5. Otherwise: adds NullHandler
          6. Sets the level from LOGLEVEL
        - Ensure --verbose/--quiet only affect OutputFormatter, not Python logging
        - Call setup_logging() early in the CLI entry point
        - Run `just check`
      </steps>
      <test_steps>
        1. Running `choochoo` (default) produces NO lines starting with INFO:, DEBUG:, WARNING:, or ERROR:
        2. Running `LOGLEVEL=DEBUG choochoo` shows diagnostic log output formatted by Rich
        3. Running `LOGLEVEL=WARNING choochoo` produces no diagnostic log output
        4. --verbose/--quiet affect Rich OutputFormatter output, not Python logging
        5. Library loggers (aiosqlite, asyncio) do not leak output in any mode
        6. `just check` passes
      </test_steps>
    </task>

    <task id="use-rich-formatter" priority="2" category="functional">
      <title>Use Rich OutputFormatter as default for interactive terminals</title>
      <description>
        cli.py creates LoggingOutputFormatter (plain text). The Rich-based OutputFormatter in
        output_formatter.py is fully implemented with verbosity modes, token tracking, iteration
        headers, and summary panels. Use it as the default for interactive terminals. Fall back
        to LoggingOutputFormatter only for non-TTY environments.
      </description>
      <steps>
        - In cli.py, check if stdout is a TTY (sys.stdout.isatty())
        - If TTY: use OutputFormatter (Rich) with appropriate Verbosity level
        - If not TTY: use LoggingOutputFormatter
        - Remove RunStats dataclass (replace with dict or inline the values at the call site)
        - Wire the runner to call print_summary() at the end of a run
        - Run `just check`
      </steps>
      <test_steps>
        1. Running choochoo in an interactive terminal shows Rich-formatted output (colored headers, panels)
        2. Running choochoo piped to a file uses LoggingOutputFormatter
        3. --verbose shows thinking blocks and full tool results
        4. --quiet suppresses per-event output but shows iteration headers and summary
        5. `just check` passes
      </test_steps>
    </task>

    <task id="fix-version" priority="3" category="infrastructure">
      <title>Remove hardcoded __version__, use importlib.metadata</title>
      <description>
        __init__.py has `__version__ = "0.1.0"` which duplicates pyproject.toml. Remove it.
        If version introspection is needed at runtime, use importlib.metadata.version("choochoo").
      </description>
      <steps>
        - Remove `__version__ = "0.1.0"` from __init__.py
        - If any code references __version__, replace with importlib.metadata.version("choochoo")
        - Run `just check`
      </steps>
      <test_steps>
        1. `__version__` does not appear in __init__.py
        2. No duplicate version strings exist (only pyproject.toml is source of truth)
        3. `just check` passes
      </test_steps>
    </task>

    <task id="fix-brittle-tests" priority="2" category="infrastructure">
      <title>Fix brittle string-matching tests across all test files</title>
      <description>
        test_cli.py checks exact error strings. Scan ALL test files for brittle string assertions
        and replace with exit code checks, structured output assertions, or pattern matching.
      </description>
      <steps>
        - Scan all test files for exact string comparisons against error messages or output text
        - Replace with assertions on exit codes, exception types, or partial string matching where appropriate
        - Ensure tests still verify meaningful behavior, not just string formatting
        - Run `just check`
      </steps>
      <test_steps>
        1. No test asserts on full error message strings (partial matches or exit codes instead)
        2. Tests still catch real regressions (not just cosmetic changes)
        3. `just check` passes
      </test_steps>
    </task>

    <task id="cursor-skills" priority="2" category="functional">
      <title>Create Cursor skill equivalents of all Claude commands and skills</title>
      <description>
        Translate all Claude Code commands and skills to Cursor Agent Skills format so the full
        Ralph workflow (spec, pour, harvest, install) works in Cursor.

        Claude commands become Cursor skills with `disable-model-invocation: true`.
        Claude skills become Cursor skills (same format, just path changes).
        `${CLAUDE_PLUGIN_ROOT}` references become relative paths.
        `CLAUDE.md` references become `AGENTS.md`.
        `argument-hint` frontmatter is removed (Cursor doesn't support it).
        Docs become references/ subdirectories within relevant skills.

        Target structure:
        cursor/.cursor/skills/{spec,spec-generation,pour,harvest,install,ralph-guide}/SKILL.md
      </description>
      <steps>
        - Create cursor/.cursor/skills/ directory structure
        - Convert commands/spec.md to cursor/.cursor/skills/spec/SKILL.md (add disable-model-invocation: true, remove argument-hint, replace CLAUDE_PLUGIN_ROOT with relative paths, replace CLAUDE.md with AGENTS.md)
        - Convert commands/pour.md to cursor/.cursor/skills/pour/SKILL.md (same treatment)
        - Convert commands/harvest.md to cursor/.cursor/skills/harvest/SKILL.md (same treatment, ensure harvest writes to AGENTS.md)
        - Convert commands/install.md to cursor/.cursor/skills/install/SKILL.md (same treatment, fix pip install path)
        - Convert skills/ralph-guide/SKILL.md to cursor/.cursor/skills/ralph-guide/SKILL.md (replace all CLAUDE_PLUGIN_ROOT/docs/ refs with relative references/ paths, replace CLAUDE.md with AGENTS.md)
        - Convert skills/spec-generation/SKILL.md to cursor/.cursor/skills/spec-generation/SKILL.md (copy references/ subdir)
        - Copy relevant docs into references/ subdirectories of the skills that reference them
        - Run `just check`
      </steps>
      <test_steps>
        1. All 6 skill directories exist under cursor/.cursor/skills/
        2. Each SKILL.md has valid YAML frontmatter with `name` and `description`
        3. spec, pour, harvest, install skills have `disable-model-invocation: true`
        4. No occurrences of `${CLAUDE_PLUGIN_ROOT}` in any Cursor skill file
        5. No occurrences of `CLAUDE.md` in any Cursor skill file (replaced with AGENTS.md)
        6. No occurrences of `argument-hint` in any Cursor skill frontmatter
        7. spec-generation skill has references/anthropic-spec-format.md
        8. `just check` passes
      </test_steps>
    </task>

  </tasks>

  <success_criteria>
    - No brittle error checking (in production or code)
    - `choochoo` runs without errors against a beads SQLite database
    - `choochoo --backend cursor` resolves the cursor backend
    - No duplicate files remain
    - No dead code remains
    - Per-backend args flow from choochoo.toml through to subprocess commands
    - Terminal output uses Rich formatting, no raw Python log lines
    - Justfile configured 
    - All tests pass via `just check`
    - Cursor skills mirror all Claude commands and skills
    - Cursor backend correctly implemented
    - Proper tests
    - High code quality
    - No placeholders
  </success_criteria>
</project_specification>
