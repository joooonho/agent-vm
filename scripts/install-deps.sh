#!/bin/bash
# Install what the agent-vm plugin needs on the host (macOS, Apple silicon):
#   - uv    : runs the MCP server (server/agent_vm_mcp.py) with its Python deps
#   - lume  : the VM manager from the cua project (https://github.com/trycua/cua), MIT
# It does not create the VM; ask Claude "set up the agent VM" for that (skills/vm-setup).
#
# Options:
#   --check   only report what is missing, install nothing
set -euo pipefail

CHECK_ONLY=0
[ "${1:-}" = "--check" ] && CHECK_ONLY=1

ok()   { printf '  \033[32m✓\033[0m %s\n' "$1"; }
miss() { printf '  \033[33m!\033[0m %s\n' "$1"; }
fail() { printf '  \033[31m✗\033[0m %s\n' "$1"; exit 1; }

echo "agent-vm: host dependencies"

[ "$(uname -s)" = "Darwin" ] || fail "macOS only (lume uses Apple's Virtualization framework)."
[ "$(uname -m)" = "arm64" ]  || fail "Apple silicon only."
ok "macOS $(sw_vers -productVersion) on Apple silicon"

# --- uv -------------------------------------------------------------------
if command -v uv >/dev/null 2>&1; then
  ok "uv $(uv --version | awk '{print $2}')"
elif [ $CHECK_ONLY = 1 ]; then
  miss "uv is missing"
elif command -v brew >/dev/null 2>&1; then
  brew install uv && ok "uv installed (Homebrew)"
else
  curl -LsSf https://astral.sh/uv/install.sh | sh && ok "uv installed (astral.sh)"
fi

# --- lume -----------------------------------------------------------------
LUME=""
if command -v lume >/dev/null 2>&1; then LUME=$(command -v lume)
elif [ -x "$HOME/.local/bin/lume" ]; then LUME="$HOME/.local/bin/lume"; fi

if [ -n "$LUME" ]; then
  ok "lume $("$LUME" --version 2>/dev/null) ($LUME)"
elif [ $CHECK_ONLY = 1 ]; then
  miss "lume is missing"
else
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' EXIT
  curl -fsSL https://raw.githubusercontent.com/trycua/cua/main/libs/lume/scripts/install.sh -o "$tmp/install.sh"
  # No LaunchAgent: the plugin starts VMs itself when asked.
  LUME_TELEMETRY_ENABLED=0 bash "$tmp/install.sh" --no-background-service >/dev/null
  LUME="$HOME/.local/bin/lume"
  "$LUME" config telemetry disable >/dev/null 2>&1 || true
  ok "lume $("$LUME" --version 2>/dev/null) installed to $LUME (telemetry off)"
fi

# --- VM -------------------------------------------------------------------
VM="${AGENT_VM_NAME:-agent-mac}"
if [ -n "$LUME" ] && "$LUME" get "$VM" --format json >/dev/null 2>&1; then
  ok "VM '$VM' exists"
else
  miss "VM '$VM' does not exist yet. In Claude Code, ask: \"set up the agent VM\"."
fi
