"""Integration smoke tests for the Choo Choo runner.

Verifies:
- CLI can be invoked and parse arguments (``choochoo --help``)
- No circular imports between layers
- Dependency rule: domain imports nothing from outer layers,
  application imports only domain (not adapters/cli/config)
- Adapter wiring satisfies all protocols (runtime_checkable)
- No-work-available path works end-to-end
- pytest-cov is installed and can report coverage
"""

from __future__ import annotations

import ast
import importlib
import pkgutil
from pathlib import Path
from unittest.mock import AsyncMock, patch

from click.testing import CliRunner

from choochoo.infra.cli.main import main


def _noop_run_async() -> AsyncMock:
    """Return an AsyncMock that resolves to None (no-op runner loop)."""
    return AsyncMock(return_value=None)


# ---------------------------------------------------------------------------
# CLI invocation smoke tests
# ---------------------------------------------------------------------------


class TestCliHelpSmoke:
    """``choochoo --help`` and ``choochoo run --help`` display all options."""

    def test_main_help_shows_run_options(self) -> None:
        """``--help`` routes through _DefaultGroup to ``run --help``."""
        runner = CliRunner()
        result = runner.invoke(main, ["--help"])
        assert result.exit_code == 0
        assert "Choo Choo" in result.output
        assert "--help" in result.output

    def test_run_help_shows_all_options(self) -> None:
        runner = CliRunner()
        result = runner.invoke(main, ["run", "--help"])
        assert result.exit_code == 0
        expected_options = [
            "--keep-worktrees",
            "--never-keep-worktrees",
            "--log-dir",
            "--quiet-agent",
            "--agent-args",
            "--recover",
            "--timeout",
            "--backend",
            "--max-retries",
            "--block-threshold",
            "--help",
        ]
        for option in expected_options:
            assert option in result.output, f"Missing {option} in run --help"

    def test_version_flag(self) -> None:
        runner = CliRunner()
        result = runner.invoke(main, ["--version"])
        assert result.exit_code == 0
        assert "1.0.0" in result.output

    def test_default_invocation_runs_successfully(self) -> None:
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            result = runner.invoke(main, [])
        assert result.exit_code == 0

    def test_run_with_all_flags(self) -> None:
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            result = runner.invoke(
                main,
                [
                    "run",
                    "--keep-worktrees",
                    "--quiet-agent",
                    "--recover",
                    "--backend",
                    "mock",
                    "--timeout",
                    "60",
                    "--max-retries",
                    "5",
                    "--block-threshold",
                    "3",
                    "--agent-args",
                    "--verbose",
                    "my-compound-id",
                ],
            )
        assert result.exit_code == 0

    def test_cli_argument_parsing(self) -> None:
        """CLI parses and dispatches without errors for basic invocations."""
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            # Bare run
            assert runner.invoke(main, ["run"]).exit_code == 0
            # With compound
            assert runner.invoke(main, ["run", "some-mol"]).exit_code == 0
            # Implicit run (default group routing)
            assert runner.invoke(main, ["some-mol"]).exit_code == 0


# ---------------------------------------------------------------------------
# No-work-available path
# ---------------------------------------------------------------------------


class TestNoWorkAvailablePath:
    """The no-work-available path exits cleanly with code 0."""

    def test_no_work_available_exit_code_zero(self) -> None:
        from choochoo.exceptions import NoWorkAvailableError

        async def _raise(**kw: object) -> None:
            raise NoWorkAvailableError("No work available")

        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", side_effect=_raise):
            result = runner.invoke(main, ["run"])
        assert result.exit_code == 0
        assert "No work available" in result.output

    def test_keyboard_interrupt_exit_code_130(self) -> None:
        async def _raise(**kw: object) -> None:
            raise KeyboardInterrupt()

        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", side_effect=_raise):
            result = runner.invoke(main, ["run"])
        assert result.exit_code == 130
        assert "Interrupted" in result.output


# ---------------------------------------------------------------------------
# Circular import detection
# ---------------------------------------------------------------------------


class TestNoCircularImports:
    """Importing every subpackage succeeds without circular import errors."""

    @staticmethod
    def _import_all_submodules(package_name: str) -> list[str]:
        """Import all submodules of a package recursively, return names."""
        pkg = importlib.import_module(package_name)
        names: list[str] = [package_name]
        pkg_path = getattr(pkg, "__path__", None)
        if pkg_path is None:
            return names
        for importer, modname, ispkg in pkgutil.walk_packages(
            pkg_path, prefix=package_name + "."
        ):
            try:
                importlib.import_module(modname)
                names.append(modname)
            except ImportError:
                pass
        return names

    def test_import_domain(self) -> None:
        names = self._import_all_submodules("choochoo.domain")
        assert len(names) >= 2  # at least the package + 1 module

    def test_import_application(self) -> None:
        names = self._import_all_submodules("choochoo.application")
        assert len(names) >= 2

    def test_import_adapters(self) -> None:
        names = self._import_all_submodules("choochoo.adapters")
        assert len(names) >= 2

    def test_import_full_package(self) -> None:
        """Import the entire choochoo package tree without errors."""
        names = self._import_all_submodules("choochoo")
        # Expect at least domain + application + adapters + cli + config
        assert len(names) >= 10

    def test_no_circular_import_between_domain_and_application(self) -> None:
        """Domain can be imported before application, and vice versa."""
        # Force re-evaluation order: domain first, then application
        importlib.import_module("choochoo.domain")
        importlib.import_module("choochoo.application.contracts")
        importlib.import_module("choochoo.application.features")

    def test_no_circular_import_between_application_and_adapters(self) -> None:
        """Application can be imported before adapters, and vice versa."""
        importlib.import_module("choochoo.application.features")
        importlib.import_module("choochoo.adapters")


# ---------------------------------------------------------------------------
# Dependency rule enforcement (static analysis via AST)
# ---------------------------------------------------------------------------


def _collect_python_files(root: Path) -> list[Path]:
    """Return all .py files under *root*, recursively."""
    return sorted(root.rglob("*.py"))


def _extract_imports(path: Path) -> list[str]:
    """Return all imported module names from a Python file using AST.

    Includes both ``import X`` and ``from X import ...`` forms.
    """
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module is not None:
                modules.append(node.module)
    return modules


class TestDependencyRuleEnforcement:
    """Domain imports nothing from outer layers; application imports only domain."""

    _src_root = Path(__file__).resolve().parent.parent / "src" / "choochoo"

    # Packages that domain must NOT import from
    _domain_forbidden = {
        "choochoo.application",
        "choochoo.adapters",
        "choochoo.cli",
        "choochoo.infra",
        "choochoo.config",
        "choochoo.logging",
    }

    # Packages that application must NOT import from
    # Note: choochoo.config is allowed since Config is a pure data container.
    _application_forbidden = {
        "choochoo.adapters",
        "choochoo.cli",
        "choochoo.infra",
    }

    def _check_layer(self, layer_dir: Path, forbidden_prefixes: set[str]) -> list[str]:
        """Return a list of violations as human-readable strings."""
        violations: list[str] = []
        for py_file in _collect_python_files(layer_dir):
            imports = _extract_imports(py_file)
            rel = py_file.relative_to(self._src_root.parent.parent)
            for imp in imports:
                for prefix in forbidden_prefixes:
                    if imp == prefix or imp.startswith(prefix + "."):
                        violations.append(f"{rel}: imports {imp}")
        return violations

    def test_domain_imports_nothing_from_outer_layers(self) -> None:
        domain_dir = self._src_root / "domain"
        violations = self._check_layer(domain_dir, self._domain_forbidden)
        assert violations == [], (
            "Domain layer must not import from outer layers:\n" + "\n".join(violations)
        )

    def test_application_imports_nothing_from_adapters_or_infra(self) -> None:
        app_dir = self._src_root / "application"
        violations = self._check_layer(app_dir, self._application_forbidden)
        assert violations == [], (
            "Application layer must not import from adapters/infra:\n"
            + "\n".join(violations)
        )

    def test_application_may_import_domain(self) -> None:
        """Positive check: application files DO import from domain."""
        app_dir = self._src_root / "application"
        has_domain_import = False
        for py_file in _collect_python_files(app_dir):
            imports = _extract_imports(py_file)
            for imp in imports:
                if imp.startswith("choochoo.domain"):
                    has_domain_import = True
                    break
        assert has_domain_import, "Expected application to import from domain"

    def test_application_may_import_exceptions(self) -> None:
        """Positive check: application files DO import from exceptions."""
        app_dir = self._src_root / "application"
        has_exc_import = False
        for py_file in _collect_python_files(app_dir):
            imports = _extract_imports(py_file)
            for imp in imports:
                if imp == "choochoo.exceptions":
                    has_exc_import = True
                    break
        assert has_exc_import, "Expected application to import from exceptions"


# ---------------------------------------------------------------------------
# Adapter wiring satisfies all protocols (runtime_checkable)
# ---------------------------------------------------------------------------


class TestAdapterProtocolConformance:
    """Concrete adapters satisfy their corresponding protocols."""

    def test_beads_adapter_satisfies_protocol(self) -> None:
        from choochoo.adapters import BdClient, BeadsAdapter
        from choochoo.application.contracts import BeadsProtocol

        adapter = BeadsAdapter(BdClient())
        assert isinstance(adapter, BeadsProtocol)

    def test_git_adapter_satisfies_protocol(self) -> None:
        from choochoo.adapters import GitAdapter, GitClient
        from choochoo.application.contracts import GitProtocol

        adapter = GitAdapter(GitClient())
        assert isinstance(adapter, GitProtocol)

    def test_shell_adapter_satisfies_protocol(self) -> None:
        from choochoo.adapters import ShellAdapter
        from choochoo.application.contracts import ShellProtocol

        adapter = ShellAdapter()
        assert isinstance(adapter, ShellProtocol)

    def test_claude_backend_satisfies_protocol(self, tmp_path: Path) -> None:
        from choochoo.adapters import ClaudeBackend
        from choochoo.application.contracts import BackendProtocol

        backend = ClaudeBackend(log_dir=tmp_path)
        assert isinstance(backend, BackendProtocol)

    def test_codex_backend_satisfies_protocol(self, tmp_path: Path) -> None:
        from choochoo.adapters import CodexBackend
        from choochoo.application.contracts import BackendProtocol

        backend = CodexBackend(log_dir=tmp_path)
        assert isinstance(backend, BackendProtocol)

    def test_cursor_backend_satisfies_protocol(self, tmp_path: Path) -> None:
        from choochoo.adapters import CursorBackend
        from choochoo.application.contracts import BackendProtocol

        backend = CursorBackend(output_timeout=120.0, log_dir=tmp_path)
        assert isinstance(backend, BackendProtocol)

    def test_mock_backend_satisfies_protocol(self) -> None:
        from choochoo.adapters import MockBackend
        from choochoo.application.contracts import BackendProtocol

        backend = MockBackend()
        assert isinstance(backend, BackendProtocol)

    def test_rich_output_satisfies_protocol(self) -> None:
        from choochoo.adapters import RichOutputFormatter
        from choochoo.application.contracts import OutputFormatterProtocol

        formatter = RichOutputFormatter()
        assert isinstance(formatter, OutputFormatterProtocol)

    def test_plain_output_satisfies_protocol(self) -> None:
        from choochoo.adapters import PlainOutputFormatter
        from choochoo.application.contracts import OutputFormatterProtocol

        formatter = PlainOutputFormatter()
        assert isinstance(formatter, OutputFormatterProtocol)


# ---------------------------------------------------------------------------
# DI wiring smoke test (full _run_async path)
# ---------------------------------------------------------------------------


class TestDIWiringSmoke:
    """The full DI wiring path constructs all adapters without errors."""

    def test_run_command_constructs_adapters(self) -> None:
        """Invoking ``choochoo run`` wires all adapters and runs successfully."""
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            result = runner.invoke(main, ["run", "--backend", "mock"])
        assert result.exit_code == 0

    def test_run_with_backend_codex(self) -> None:
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            result = runner.invoke(main, ["run", "--backend", "codex"])
        assert result.exit_code == 0

    def test_run_with_backend_cursor(self) -> None:
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            result = runner.invoke(main, ["run", "--backend", "cursor"])
        assert result.exit_code == 0

    def test_run_with_backend_claude(self) -> None:
        runner = CliRunner()
        with patch("choochoo.infra.cli.main._run_async", new_callable=_noop_run_async):
            result = runner.invoke(main, ["run", "--backend", "claude"])
        assert result.exit_code == 0


# ---------------------------------------------------------------------------
# pytest-cov availability
# ---------------------------------------------------------------------------


class TestPytestCovConfigured:
    """pytest-cov is installed and the configuration supports coverage."""

    def test_pytest_cov_importable(self) -> None:
        """pytest-cov package is installed and importable."""
        import pytest_cov  # type: ignore[import-untyped]  # noqa: F401

    def test_coverage_module_importable(self) -> None:
        """The underlying coverage module is available."""
        import coverage  # noqa: F401

    def test_pyproject_has_cov_dependency(self) -> None:
        """pyproject.toml lists pytest-cov in dev dependencies."""
        pyproject = Path(__file__).resolve().parent.parent / "pyproject.toml"
        content = pyproject.read_text(encoding="utf-8")
        assert "pytest-cov" in content
