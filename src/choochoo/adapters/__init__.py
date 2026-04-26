"""Adapter implementations."""

from choochoo.adapters.beads import BeadsAdapter
from choochoo.adapters.beads_client import BdClient
from choochoo.adapters.claude_backend import ClaudeBackend
from choochoo.adapters.claude_stream_parser import parse_ndjson_line
from choochoo.adapters.codex_backend import CodexBackend
from choochoo.adapters.codex_stream_parser import CodexStreamParser, parse_codex_line
from choochoo.adapters.cursor_backend import CursorBackend
from choochoo.adapters.git import GitAdapter
from choochoo.adapters.git_client import GitClient
from choochoo.adapters.mock_backend import MockBackend, MockConfig, MockScenario
from choochoo.adapters.plain_output import PlainOutputFormatter
from choochoo.adapters.rich_output import RichOutputFormatter
from choochoo.adapters.shell import ShellAdapter

__all__ = [
    "BeadsAdapter",
    "BdClient",
    "ClaudeBackend",
    "CodexBackend",
    "CodexStreamParser",
    "CursorBackend",
    "GitAdapter",
    "GitClient",
    "MockBackend",
    "MockConfig",
    "MockScenario",
    "PlainOutputFormatter",
    "RichOutputFormatter",
    "ShellAdapter",
    "parse_codex_line",
    "parse_ndjson_line",
]
