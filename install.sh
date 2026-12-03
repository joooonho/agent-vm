#!/bin/bash
# One-shot setup for the agent-vm Claude Code plugin.
#
# The repository is private, so fetch this script with your GitHub login:
#   gh api repos/joooonho/agent-vm/contents/install.sh -H "Accept: application/vnd.github.raw" | bash
#   ... | bash -s -- --with-citrix          # also install Citrix Workspace in the VM
#   ... | bash -s -- --no-vm                # plugin and tools only, create the VM later
#
# Any option other than --no-vm is passed to scripts/create-vm.sh.
set -euo pipefail

say() { printf '\033[34m==>\033[0m %s\n' "$1"; }
die() { printf '\033[31m✗\033[0m %s\n' "$1" >&2; exit 1; }

MAKE_VM=1; VM_ARGS=()
for a in "$@"; do
  if [ "$a" = --no-vm ]; then MAKE_VM=0; else VM_ARGS+=("$a"); fi
done

[ "$(uname -s)" = Darwin ] && [ "$(uname -m)" = arm64 ] || die "Needs an Apple silicon Mac."
command -v claude >/dev/null || die "Claude Code (claude) is not installed."
command -v gh >/dev/null || die "GitHub CLI (gh) is needed to read the private repository: brew install gh && gh auth login"
gh auth status >/dev/null 2>&1 || die "Log in first: gh auth login"

say "Letting git use your GitHub login (for the private plugin repository)"
gh auth setup-git >/dev/null

say "Adding the marketplace and installing the plugin"
claude plugin marketplace add joooonho/agent-vm >/dev/null 2>&1 || claude plugin marketplace update agent-vm >/dev/null
claude plugin install agent-vm@agent-vm >/dev/null 2>&1 || claude plugin update agent-vm@agent-vm >/dev/null 2>&1 || true

ROOT="$HOME/.claude/plugins/marketplaces/agent-vm"
[ -d "$ROOT/scripts" ] || die "Plugin files not found at $ROOT. Run: claude plugin details agent-vm"

say "Installing host tools (lume from cua, uv)"
bash "$ROOT/scripts/install-deps.sh"

if [ $MAKE_VM = 1 ]; then
  say "Creating the VM"
  bash "$ROOT/scripts/create-vm.sh" "${VM_ARGS[@]+"${VM_ARGS[@]}"}"
else
  echo "Skipped the VM. Create it later with: bash $ROOT/scripts/create-vm.sh"
fi

echo
echo "Restart Claude Code, then ask it to run vm_doctor."
