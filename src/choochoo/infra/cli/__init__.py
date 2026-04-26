"""CLI infrastructure — thin shell around application features."""

from choochoo.infra.cli.main import (
    VALID_BACKENDS,
    _DefaultGroup,
    _run_async,
    create_backend,
    create_output_formatter,
    main,
    run,
)

__all__ = [
    "VALID_BACKENDS",
    "_DefaultGroup",
    "_run_async",
    "create_backend",
    "create_output_formatter",
    "main",
    "run",
]
