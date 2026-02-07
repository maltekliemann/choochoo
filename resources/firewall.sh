#!/usr/bin/env bash
set -euo pipefail

# Sandbox egress firewall
# Blocks all outbound traffic except whitelisted domains.
# Re-resolves DNS every REFRESH_INTERVAL seconds to track CDN IP rotation.
# Restores full access on exit (Ctrl+C, script end, or error).
#
# Usage: sudo ./firewall.sh

# ---------------------------------------------------------------------------
# Whitelisted domains — edit this list for your stack.
# ---------------------------------------------------------------------------
WHITELIST_DOMAINS=(
  # --- Anthropic API (Claude) ---
  api.anthropic.com

  # --- GitHub ---
  github.com
  api.github.com
  objects.githubusercontent.com
  raw.githubusercontent.com
  codeload.github.com
  gist.github.com
  gist.githubusercontent.com
  github.githubassets.com
  avatars.githubusercontent.com

  # --- Rust / Cargo ---
  crates.io
  static.crates.io
  index.crates.io
  docs.rs
  doc.rust-lang.org
  static.rust-lang.org

  # --- Python / pip ---
  pypi.org
  files.pythonhosted.org
  docs.python.org
  packaging.python.org

  # --- Node / npm ---
  registry.npmjs.org
  www.npmjs.com

  # --- Documentation / Q&A ---
  stackoverflow.com
  docs.rs
  doc.rust-lang.org
  docs.python.org
  deepwiki.com

  # --- Claude / Anthropic docs ---
  www.anthropic.com
  claude.ai
  code.claude.com

  # --- Cursor ---
  cursor.sh
  www.cursor.com
  api2.cursor.sh
  repo42.cursor.sh
  marketplace.cursorapi.com

  # --- Ubuntu / apt ---
  archive.ubuntu.com
  security.ubuntu.com
  ppa.launchpadcontent.net
  keyserver.ubuntu.com

  # --- Common CDNs (used by registries above) ---
  fastly.net
  cloudfront.net
  amazonaws.com

  # --- OpenAI / Codex ---
  api.openai.com        # required (Codex hits /v1/models and /v1/responses)
  auth.openai.com       # required for ChatGPT/OAuth login flow
  chatgpt.com           # required for ChatGPT-backed auth/cloud paths

  # Optional (nice to have)
  ab.chatgpt.com        # telemetry endpoint (Codex still works without it)
  persistent.oaistatic.com  # only needed for `codex app` installer/downloads
)

# How often to re-resolve domains (seconds)
REFRESH_INTERVAL=300

# ---------------------------------------------------------------------------
# Implementation
# ---------------------------------------------------------------------------

if [[ $EUID -ne 0 ]]; then
  echo "Error: must run as root (sudo)." >&2
  exit 1
fi

CHAIN_A="RALPH_EGRESS_A"
CHAIN_B="RALPH_EGRESS_B"
STATE_FILE=$(mktemp)
REFRESH_PID=""

cleanup_chains() {
  iptables -D OUTPUT -j "$CHAIN_A" 2>/dev/null || true
  iptables -D OUTPUT -j "$CHAIN_B" 2>/dev/null || true
  iptables -F "$CHAIN_A" 2>/dev/null || true
  iptables -X "$CHAIN_A" 2>/dev/null || true
  iptables -F "$CHAIN_B" 2>/dev/null || true
  iptables -X "$CHAIN_B" 2>/dev/null || true
}

restore() {
  echo ""
  echo "Restoring network access..."

  if [[ -n "$REFRESH_PID" ]] && kill -0 "$REFRESH_PID" 2>/dev/null; then
    kill "$REFRESH_PID" 2>/dev/null || true
    wait "$REFRESH_PID" 2>/dev/null || true
  fi

  cleanup_chains
  rm -f "$STATE_FILE"

  echo "Network restored."
}
trap restore EXIT

# Clean up any leftover chains from a previous unclean exit
cleanup_chains

resolve_domains() {
  local ips=()
  for domain in "${WHITELIST_DOMAINS[@]}"; do
    local resolved
    resolved=$(dig +short "$domain" A 2>/dev/null | grep -E '^[0-9]' || true)
    if [[ -n "$resolved" ]]; then
      while IFS= read -r ip; do
        ips+=("$ip")
      done <<< "$resolved"
    fi
  done
  printf '%s\n' "${ips[@]}"
}

build_chain() {
  local chain="$1"
  shift
  local ips=("$@")

  iptables -N "$chain" 2>/dev/null || iptables -F "$chain"

  iptables -A "$chain" -o lo -j ACCEPT
  iptables -A "$chain" -m state --state ESTABLISHED,RELATED -j ACCEPT
  iptables -A "$chain" -p udp --dport 53 -j ACCEPT
  iptables -A "$chain" -p tcp --dport 53 -j ACCEPT

  for ip in "${ips[@]}"; do
    iptables -A "$chain" -d "$ip" -j ACCEPT
  done

  iptables -A "$chain" -j DROP
}

# --- Initial setup ---

echo "Resolving whitelisted domains..."
mapfile -t RESOLVED_IPS < <(resolve_domains)

if [[ ${#RESOLVED_IPS[@]} -eq 0 ]]; then
  echo "Error: could not resolve any whitelisted domains." >&2
  exit 1
fi

echo "Building firewall (${#RESOLVED_IPS[@]} IPs whitelisted)..."
build_chain "$CHAIN_A" "${RESOLVED_IPS[@]}"
iptables -I OUTPUT 1 -j "$CHAIN_A"
echo "$CHAIN_A" > "$STATE_FILE"
echo "Firewall active. Only whitelisted domains are reachable."
echo "DNS re-resolution every ${REFRESH_INTERVAL}s."
echo ""

# --- Background refresh loop ---
# Runs in a subshell. Uses STATE_FILE to coordinate which chain is active.
# Errors inside this loop are caught so it never crashes.

refresh_loop() {
  while true; do
    sleep "$REFRESH_INTERVAL" || return 0

    local active new_chain
    active=$(cat "$STATE_FILE" 2>/dev/null) || continue
    if [[ "$active" == "$CHAIN_A" ]]; then
      new_chain="$CHAIN_B"
    else
      new_chain="$CHAIN_A"
    fi

    local new_ips
    mapfile -t new_ips < <(resolve_domains)
    if [[ ${#new_ips[@]} -eq 0 ]]; then
      echo "[refresh] Warning: resolved 0 IPs, keeping current rules." >&2
      continue
    fi

    # Build the new chain, then swap: insert new at top, delete old.
    # For the brief moment both exist, traffic hits the new chain first.
    if build_chain "$new_chain" "${new_ips[@]}" &&
       iptables -I OUTPUT 1 -j "$new_chain" &&
       iptables -D OUTPUT -j "$active"; then
      iptables -F "$active" 2>/dev/null || true
      echo "$new_chain" > "$STATE_FILE"
      echo "[refresh] Updated firewall (${#new_ips[@]} IPs)."
    else
      # Swap failed — clean up the half-built new chain, keep old one running
      iptables -D OUTPUT -j "$new_chain" 2>/dev/null || true
      iptables -F "$new_chain" 2>/dev/null || true
      echo "[refresh] Warning: refresh failed, keeping current rules." >&2
    fi
  done
}

refresh_loop &
REFRESH_PID=$!

# --- Run command or wait ---

has_separator=false
for arg in "$@"; do
  [[ "$arg" == "--" ]] && has_separator=true && break
done

if $has_separator; then
  CMD=()
  past_sep=false
  for arg in "$@"; do
    if $past_sep; then
      CMD+=("$arg")
    elif [[ "$arg" == "--" ]]; then
      past_sep=true
    fi
  done

  if [[ ${#CMD[@]} -gt 0 ]]; then
    echo "Running: ${CMD[*]}"
    echo "---"
    set +e
    "${CMD[@]}"
    exit_code=$?
    set -e
    echo "---"
    echo "Command exited with code $exit_code"
    exit $exit_code
  fi
fi

echo "Press Ctrl+C to restore network and exit."
while true; do sleep 86400 || break; done
