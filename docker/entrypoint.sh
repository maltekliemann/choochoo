#!/usr/bin/env bash
set -euo pipefail

DOLT_PORT="${DOLT_PORT:-3306}"

# ── start dolt sql-server in background ──────────────────────────────
dolt_dir=$(mktemp -d)
cd "$dolt_dir"
dolt init --fun
dolt sql-server \
    --host 0.0.0.0 \
    --port "$DOLT_PORT" \
    &>/tmp/dolt.log &
DOLT_PID=$!
cd /app

# ── wait for dolt to be ready ────────────────────────────────────────
echo "Waiting for dolt sql-server on port $DOLT_PORT..."
for i in $(seq 1 30); do
    if grep -q "ready for connections" /tmp/dolt.log 2>/dev/null ||
       grep -q "Ready for connections" /tmp/dolt.log 2>/dev/null; then
        echo "Dolt ready (${i}s)."
        break
    fi
    sleep 1
done

if ! kill -0 "$DOLT_PID" 2>/dev/null; then
    echo "ERROR: dolt sql-server died. Logs:"
    cat /tmp/dolt.log
    exit 1
fi

# Export the port so conftest.py knows to skip Docker start
export CHOOCHOO_E2E_DOLT_PORT="$DOLT_PORT"

# ── run whatever command was passed ──────────────────────────────────
exec "$@"
