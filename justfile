runner := "runner"

# install choochoo globally
install:
    uv tool install --editable {{runner}}

# unit tests
test *ARGS:
    uv run --directory {{runner}} pytest -m 'not codex and not e2e' {{ARGS}}

# codex e2e tests (requires `codex login` + network)
codex *ARGS:
    uv run --directory {{runner}} pytest -m codex {{ARGS}}

# cursor e2e tests (requires `agent login` or CURSOR_API_KEY + network)
cursor *ARGS:
    uv run --directory {{runner}} pytest -m cursor {{ARGS}}

# mypy and check formatting
lint *ARGS:
    uv run --directory {{runner}} black --check src tests
    uv run --directory {{runner}} mypy src {{ARGS}}

# format code
fmt *ARGS:
    uv run --directory {{runner}} black src tests {{ARGS}}

# lint and unit tests
check: lint test
