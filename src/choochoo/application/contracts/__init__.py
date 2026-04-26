"""Application-layer contracts (Protocol interfaces)."""

from choochoo.application.contracts.backend import BackendProtocol
from choochoo.application.contracts.beads import BeadsProtocol
from choochoo.application.contracts.git import GitProtocol
from choochoo.application.contracts.output_formatter import OutputFormatterProtocol
from choochoo.application.contracts.shell import ShellProtocol

__all__ = [
    "BackendProtocol",
    "BeadsProtocol",
    "GitProtocol",
    "OutputFormatterProtocol",
    "ShellProtocol",
]
