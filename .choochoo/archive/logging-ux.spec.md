---
title: "Logging UX Improvements"
created: 2026-01-31
poured:
  - choo-mol-270
  - choo-mol-3no
  - choo-mol-gio
  - choo-mol-df2
  - choo-mol-dx8
  - choo-mol-juk
  - choo-mol-m94
  - choo-mol-wsb
  - choo-mol-31k
  - choo-mol-6sp
  - choo-mol-z3q
  - choo-mol-7gf
  - choo-mol-0vm
  - choo-mol-47m
  - choo-mol-xmu
  - choo-mol-84k
  - choo-mol-net
  - choo-mol-ad1
  - choo-mol-gul
  - choo-mol-fwc
  - choo-mol-iy8
  - choo-mol-7wu
  - choo-mol-1fb
  - choo-mol-uoe
  - choo-mol-6mq
  - choo-mol-t1i
  - choo-mol-vzc
  - choo-mol-80d
iteration: 2
auto_discovery: false
auto_learnings: false
---
<project_specification>
<project_name>Logging UX Improvements</project_name>

  <overview>
    Improve the user-facing logging experience in Choo Choo Ralph's runner.
    Add emoji indicators to make output more scannable, add informational logs
    for tool invocations, add timestamps to program output, and provide an
    example config in the README demonstrating allowlist/blocklist patterns.
  </overview>

  <context>
    <existing_patterns>
      - Output formatting handled by Python `RichOutputFormatter` / `PlainOutputFormatter` in `runner/src/choochoo/output_formatter.py`
      - Python formatters use Unicode symbols: ▶ (tool use), ✓ (success), ✗ (error) — no emoji currently
      - Three logging channels: program output (stdout), diagnostic logging (stderr), structured JSONL
      - Tool events flow: stream_parser.py → ToolUseEvent/ToolResultEvent → output_formatter
    </existing_patterns>
    <integration_points>
      - `runner/src/choochoo/output_formatter.py` — RichOutputFormatter and PlainOutputFormatter classes
      - `runner/src/choochoo/runner.py` — Runner.run() main loop, start/end messaging
      - `runner/src/choochoo/events.py` — ToolUseEvent (name, input, description), ToolResultEvent (content, is_error)
      - `runner/src/choochoo/cli.py` — CLI entry point, setup_logging()
      - `README.md` — Main project documentation
      - `runner/src/choochoo/config.py` — Config loading from choochoo.toml
    </integration_points>
    <new_technologies>
      - No new technologies required; all changes use existing Rich library and Python stdlib
    </new_technologies>
    <conventions>
      - Tests in `runner/tests/` using pytest, colocated by module name (e.g., `test_logging.py`)
      - Config via `choochoo.toml` with TOML format, loaded in `config.py:load_config()`
      - Rich markup used for TTY output (`[bold cyan]`, `[bold red]`, etc.)
      - Plain text fallback for piped/CI output in PlainOutputFormatter
      - Timestamps always UTC via `datetime.now(timezone.utc)`
      - Always run `just check` to verify nothing is broken after changes
    </conventions>
  </context>

  <tasks>
    <task id="locomotive-startup" priority="1" category="functional">
      <title>Add locomotive emoji on runner startup</title>
      <description>
        When the runner starts, print a "🚂 choo choo!" message to make it
        immediately clear the runner is alive and starting. This should appear
        in both Rich and Plain output formatters, and in the Runner.run() startup.
      </description>
      <steps>
        - Add a startup message "🚂 choo choo!" in Runner.run() before the main iteration loop
        - Ensure it prints via the output formatter so it respects --quiet flag
        - Add it to both RichOutputFormatter and PlainOutputFormatter if a new method is needed
        - Verify it appears in both TTY and piped output modes
      </steps>
      <test_steps>
        1. Run `just check` — verify all tests and checks pass
        2. Run the runner and verify "🚂 choo choo!" appears at startup
        3. Run with --quiet and verify the message is suppressed
        4. Pipe output and verify message appears in plain format
      </test_steps>
      <review></review>
    </task>

    <task id="emoji-logs" priority="1" category="functional">
      <title>Add emojis to user-facing log output</title>
      <description>
        Replace the plain Unicode symbols in the Python output formatters with
        emoji equivalents to make output more visually scannable.

        Mapping:
        - Tool use: ▶ → 🔧
        - Success: ✓ → ✅
        - Error: ✗ → ❌
        - Text output: add 🗣️ prefix
        - Thinking: add 🧠 prefix (verbose only)
        - Summary/stats: add 📊 prefix
      </description>
      <steps>
        - Update RichOutputFormatter to use emoji instead of Unicode symbols for tool use, success, error
        - Update PlainOutputFormatter similarly
        - Use 🗣️ for text output prefix
        - Ensure emoji render correctly in both Rich console and plain terminal output
      </steps>
      <test_steps>
        1. Run `just check` — verify all tests and checks pass
        2. Run the runner and observe tool invocations show 🔧 prefix
        3. Verify success shows ✅ and errors show ❌
        4. Verify text output shows 🗣️ prefix
        5. Run in verbose mode and verify thinking shows 🧠
      </test_steps>
      <review></review>
    </task>

    <task id="tool-info-logs" priority="1" category="functional">
      <title>Add info-level logs for tool invocations</title>
      <description>
        Log tool invocations with their parameters, return values, and
        success/failure status at INFO level. This gives visibility into what
        tools are being called without needing --verbose mode for the full output.

        Currently ToolUseEvent shows tool name + brief detail, and ToolResultEvent
        only shows errors. Add structured info-level logging that captures:
        - Tool name and key parameters (already partially done via _format_tool_detail)
        - Return value summary (truncated)
        - Success/failure status
      </description>
      <steps>
        - In the output formatter's tool_use handler, add a Python logging.info() call with tool name and parameters
        - In the tool_result handler, add a logging.info() call with truncated result content and is_error status
        - Use the existing _format_tool_detail() helper for parameter formatting
        - Truncate result content to a reasonable length (e.g., 200 chars) for the log line
        - Ensure these appear when LOGLEVEL=INFO is set
      </steps>
      <test_steps>
        1. Run `just check` — verify all tests and checks pass
        2. Write unit tests that verify logging.info() is called with correct arguments when handling ToolUseEvent
        3. Write unit tests that verify logging.info() is called with truncated content for ToolResultEvent
        4. Write unit tests that verify is_error status is included in log output
        5. Verify default LOGLEVEL=WARNING does not produce info-level output in unit tests
      </test_steps>
      <review></review>
    </task>

    <task id="timestamps" priority="2" category="functional">
      <title>Add timestamps to program output</title>
      <description>
        Add timestamps to the program's stdout output lines so users can see
        when each event occurred. This helps with debugging timing issues and
        understanding how long operations take.

        Timestamps should be relative (elapsed time from runner start) rather
        than absolute wall-clock time, to keep output compact. Format: [MM:SS]
        or [HH:MM:SS] if over an hour.
      </description>
      <steps>
        - Track runner start time in the output formatter (or pass it in)
        - Add elapsed timestamp prefix to each output line in both Rich and Plain formatters
        - Use format [MM:SS] for under an hour, [HH:MM:SS] for longer runs
        - Apply dim/gray styling to timestamps in Rich mode so they don't dominate
        - Consider making timestamps optional via a config flag or --timestamps CLI arg
      </steps>
      <test_steps>
        1. Run `just check` — verify all tests and checks pass
        2. Run the runner and verify timestamps appear on output lines
        3. Verify timestamps increment correctly over time
        4. Verify Rich mode shows timestamps in dim/gray style
        5. Verify Plain mode shows timestamps as plain text
        6. If optional, verify --no-timestamps suppresses them
      </test_steps>
      <review></review>
    </task>

    <task id="example-config" priority="2" category="documentation">
      <title>Add example config to README</title>
      <description>
        Add an example choochoo.toml configuration to the README that demonstrates:
        - Whitelisting all tool calls (permissive mode)
        - Blacklisting git push (safety guardrail)

        This helps users understand how to configure the runner for their
        security preferences.
      </description>
      <steps>
        - Review existing config.py to understand what config options exist for tool allowlists/blocklists
        - If allowlist/blocklist config doesn't exist yet, document the planned format
        - Add a "Configuration" or "Example Config" section to README.md
        - Include a complete choochoo.toml example with comments explaining each setting
        - Show the allowlist-all + blocklist-git-push pattern
      </steps>
      <test_steps>
        1. Run `just check` — verify all tests and checks pass
        2. Verify the example TOML in the README is valid TOML syntax
        3. Verify the config keys match what config.py actually supports
        4. Review the README section reads clearly for new users
      </test_steps>
      <review></review>
    </task>
  </tasks>

  <success_criteria>
    - Runner startup shows 🚂 emoji
    - Tool invocations and results show emoji indicators
    - LOGLEVEL=INFO shows tool parameters and results on stderr
    - Program output includes elapsed timestamps
    - README includes a working example choochoo.toml with allowlist/blocklist
    - `just check` passes after all changes
  </success_criteria>
</project_specification>
