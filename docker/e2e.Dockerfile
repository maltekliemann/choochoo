# E2E test container: dolt + bd + choochoo, all version-pinned.
#
# Build:  docker build -f docker/e2e.Dockerfile -t choochoo-e2e .
# Run:    docker run --rm -v "$PWD":/app:ro choochoo-e2e
#
# Override versions at build time:
#   --build-arg BD_VERSION=0.58.0
#   --build-arg DOLT_VERSION=1.83.2

FROM python:3.12-bookworm

ARG BD_VERSION=0.58.0
ARG DOLT_VERSION=1.83.2
ARG TARGETARCH

# ── system deps ──────────────────────────────────────────────────────
RUN apt-get update && apt-get install -y --no-install-recommends \
        git curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# ── dolt ─────────────────────────────────────────────────────────────
RUN curl -fsSL https://github.com/dolthub/dolt/releases/download/v${DOLT_VERSION}/install.sh | bash

# ── bd (beads CLI) ───────────────────────────────────────────────────
RUN set -e; \
    case "${TARGETARCH}" in \
        amd64) ARCH=amd64 ;; \
        arm64) ARCH=arm64 ;; \
        *)     echo "unsupported arch: ${TARGETARCH}" && exit 1 ;; \
    esac; \
    curl -fsSL "https://github.com/steveyegge/beads/releases/download/v${BD_VERSION}/beads_${BD_VERSION}_linux_${ARCH}.tar.gz" \
        | tar -xz -C /usr/local/bin bd

# ── uv (fast Python package manager) ────────────────────────────────
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

# ── Python deps (cached layer — only rebuilt when pyproject changes) ─
WORKDIR /app
COPY pyproject.toml ./
RUN uv pip install --system "click>=8.1" "rich>=13.0" "platformdirs>=4.0" \
        "pytest>=8.0" "pytest-asyncio>=0.24" "pytest-cov" "pytest-xdist" \
        "mypy>=1.0" "ruff>=0.8"

# ── choochoo CLI shim (source is bind-mounted via PYTHONPATH) ────────
ENV PYTHONPATH=/app/src
RUN printf '#!/usr/bin/env python3\nfrom choochoo.infra.cli import main\nmain()\n' \
        > /usr/local/bin/choochoo \
    && chmod +x /usr/local/bin/choochoo

# ── git + dolt config (tests need user.name/email for commits) ───────
RUN git config --global user.email "e2e@choochoo.dev" \
    && git config --global user.name "E2E Docker" \
    && dolt config --global --add user.email "e2e@choochoo.dev" \
    && dolt config --global --add user.name "E2E Docker"

# ── entrypoint starts dolt, then runs tests ──────────────────────────
COPY docker/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

ENTRYPOINT ["/entrypoint.sh"]
CMD ["python", "-m", "pytest", "tests/e2e/", "-x", "--tb=short"]
