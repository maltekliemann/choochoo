# choochoo

Backend-agnostic runner for Choo Choo Ralph workflows. Orchestrates autonomous iteration loops where AI agents discover ready tasks, claim them, and execute them to completion.

## Architecture

The runner uses a **protocol-first, event-driven** design with three layers:

1. **Backends** (`backend.py`, `backends/`) — Launch AI agent subprocesses (Claude, Codex, Cursor) and stream their output as typed events. Any backend implementing the `Backend` protocol (`launch()` + `is_available()`) can be plugged in via the registry.

2. **Event pipeline** (`events.py`, `stream_parser.py`, `codex_stream_parser.py`) — Backends emit NDJSON which backend-specific parsers convert into typed `Event` dataclasses: `TextEvent`, `ThinkingEvent`, `ToolUseEvent`, `ToolResultEvent`, `UsageEvent`, and `ResultEvent`.

3. **Runner loop** (`runner.py`) — Each iteration: check for ready work via beads, build a prompt, launch a backend, consume events, track token usage/cost, and log results. Exits on no work, max iterations, or shutdown signal (SIGINT/SIGTERM).

### Task management

The runner integrates with the **beads** issue tracker through `beads_client.py`. It queries for ready tasks via direct SQLite access (preferred) or the `bd` CLI (fallback). Agents avoid conflicts by checking what other agents have in progress.

### Logging & output

The runner maintains two independent output channels:

| Channel | Destination | Controlled by | Purpose |
|---|---|---|---|
| **Program output** | stdout | `--verbose` / `--quiet` | Agent text, tool use, iteration markers, run summaries |
| **Diagnostic logging** | stderr | `LOGLEVEL` env var | Startup info, config tracing, warnings, errors, debug traces |

**Program output** is written by `RichOutputFormatter` (coloured, when stdout is a TTY) or `PlainOutputFormatter` (plain text, for pipes and CI). Neither formatter touches Python's `logging` module.

**Diagnostic logging** uses Python's standard `logging` module with a `RichHandler` writing to stderr. It is configured once in `cli.py:setup_logging()` and controlled exclusively by the `LOGLEVEL` environment variable (default: `WARNING`). At `INFO` or `DEBUG`, a Rich-formatted handler is attached; at `WARNING` and above, a `NullHandler` silences diagnostics.

These channels are fully independent — `--verbose` does not affect diagnostic logging, and `LOGLEVEL` does not affect program output.

```bash
# Normal usage — program output on stdout, diagnostics silent
choochoo

# Verbose program output, still no diagnostics
choochoo --verbose

# Full diagnostic traces on stderr, normal program output
LOGLEVEL=DEBUG choochoo

# Separate both streams to files
LOGLEVEL=DEBUG choochoo --verbose 2>diag.log | tee output.log
```

### Structured run logging

`logging.py` writes append-only JSONL run logs with metadata, per-iteration stats, and run summaries for post-run analytics. This is separate from both program output and diagnostic logging.

## Modules

| Module | Purpose |
|---|---|
| `cli.py` | Click-based CLI entry point with config loading |
| `runner.py` | Core iteration loop, signal handling, token tracking |
| `backend.py` | `Backend` protocol definition |
| `backends/claude.py` | Claude CLI subprocess backend |
| `backends/codex.py` | Codex CLI subprocess backend |
| `backends/cursor.py` | Cursor CLI backend with timeout watchdog |
| `backends/__init__.py` | Backend registry and `get_backend()` factory |
| `events.py` | Typed event dataclasses for the streaming pipeline |
| `stream_parser.py` | NDJSON-to-Event async parser |
| `codex_stream_parser.py` | Codex JSONL-to-Event async parser |
| `beads_client.py` | Beads integration (SQLite + CLI backends) |
| `prompt.py` | Prompt construction for agent iterations |
| `config.py` | TOML config loading and CLI override merging |
| `output_formatter.py` | Program output formatters (Rich + plain text) |
| `logging.py` | Structured JSONL run logger |

## Development setup

Requires **Python 3.10+** and [uv](https://docs.astral.sh/uv/).

```bash
# Install dependencies and run any command (uv handles the venv automatically)
uv run --directory runner pytest
```

## Commands

All commands are available via the [justfile](../justfile) at the project root:

```bash
just test            # Run pytest test suite
just test -k "name"  # Run specific tests
just lint            # Run mypy type checking (strict mode)
just fmt             # Format code with black
just fmt-check       # Check formatting without modifying
just check           # Run all checks: lint + fmt-check + test
```

### Configuration

- **black**: line-length 100, target Python 3.10
- **mypy**: strict mode enabled
- **pytest**: async tests via `pytest-asyncio` with `asyncio_mode = "auto"`

See `pyproject.toml` for full configuration.
