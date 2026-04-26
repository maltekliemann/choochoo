dir := "."

# install choochoo globally
install:
    uv tool install --editable {{dir}}

# unit tests (excludes e2e and integration — use `just e2e` / `just integration`)
test *ARGS:
    uv run pytest --ignore=tests/e2e/ --ignore=tests/integration/ {{ARGS}}

# integration tests (requires bd + git on PATH)
integration *ARGS:
    uv run pytest tests/integration/ -x {{ARGS}}

# mypy and check formatting
lint *ARGS:
    uv run ruff check .
    uv run mypy .

# format code
fmt *ARGS:
    uv run ruff format .
    uv run ruff check --fix .

cov:
    uv run pytest --cov=choochoo --cov-branch --cov-report=term-missing

# start disposable dolt server for e2e tests
dolt-up:
    docker rm --force choochoo-dolt 2>/dev/null || true
    docker run --detach --name choochoo-dolt \
        -e DOLT_ROOT_HOST='%' \
        -p 3307:3306 \
        dolthub/dolt-sql-server:latest
    @echo "Waiting for dolt…" && sleep 3
    @docker logs choochoo-dolt 2>&1 | tail -1

# stop the dolt server
dolt-down:
    docker rm --force choochoo-dolt

# end-to-end tests (requires `just dolt-up` first)
e2e *ARGS:
    uv run pytest tests/e2e/ -x {{ARGS}}

# build e2e Docker image
e2e-build:
    docker build -f docker/e2e.Dockerfile -t choochoo-e2e .

# run e2e tests inside Docker (source bind-mounted read-only)
e2e-docker *ARGS:
    docker run --rm \
        -v "$PWD":/app:ro \
        choochoo-e2e \
        python -m pytest tests/e2e/ -x --tb=short {{ARGS}}

# run e2e in Docker, keep container alive for debugging
e2e-docker-debug *ARGS:
    docker run --rm -it \
        -v "$PWD":/app \
        choochoo-e2e \
        bash

# lint and unit tests
check: lint test
