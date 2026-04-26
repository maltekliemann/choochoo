"""Backwards-compatibility shim — re-exports from ``choochoo.infra.cli.main``.

The real implementation now lives in ``choochoo.infra.cli.main``.
This module exists so that existing ``from choochoo.cli import ...``
statements continue to work.
"""

import asyncio  # noqa: F401
import sys  # noqa: F401

from choochoo.adapters import (  # noqa: F401
    BdClient,
    BeadsAdapter,
    GitAdapter,
    GitClient,
    ShellAdapter,
)
from choochoo.application.features.run_compound import select_compound  # noqa: F401

# Re-export names that tests import for patching
from choochoo.application.features.work_molecule import (  # noqa: F401
    SignalState,
)
from choochoo.config import load_config, merge_cli_overrides  # noqa: F401
from choochoo.infra.cli.main import (  # noqa: F401
    VALID_BACKENDS,
    _DefaultGroup,
    _run_async,
    create_backend,
    create_output_formatter,
    main,
    run,
)
from choochoo.logging import (  # noqa: F401
    resolve_log_dir,
    setup_diagnostic_logging,
)
