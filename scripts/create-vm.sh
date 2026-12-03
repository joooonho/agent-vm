#!/bin/bash
# Create the agent VM from a prebuilt macOS image published by the cua project
# (ghcr.io/trycua/macos-*-vanilla: user "lume", password "lume", SSH on), then
# prepare it for the agent-vm MCP server. No Setup Assistant clicking.
#
#   scripts/create-vm.sh [--name agent-mac] [--image <name:tag>] [--cpu 4] [--memory 6GB]
#                        [--display 2560x1600] [--with-citrix] [--trust-cert <file.pem>]
#
#   --with-citrix      download Citrix Workspace for Mac on the host and install it in the VM
#   --trust-cert PEM   copy a root certificate (e.g. a corporate TLS proxy's) into the VM and
#                      open the trust prompt; someone must approve it on the VM screen
#                      (the agent can, with vm_screenshot/vm_click/vm_type_secret).
#
# Writes ~/.config/agent-vm/config.json so the MCP server finds the VM, user and key.
set -euo pipefail

NAME=agent-mac; IMAGE=auto; CPU=4; MEMORY=6GB; DISPLAY_RES=2560x1600
WITH_CITRIX=0; TRUST_CERT=""
while [ $# -gt 0 ]; do
  case "$1" in
    --name) NAME=$2; shift 2;;
    --image) IMAGE=$2; shift 2;;
    --cpu) CPU=$2; shift 2;;
    --memory) MEMORY=$2; shift 2;;
    --display) DISPLAY_RES=$2; shift 2;;
    --with-citrix) WITH_CITRIX=1; shift;;
    --trust-cert) TRUST_CERT=$2; shift 2;;
    -h|--help) sed -n 2,16p "$0"; exit 0;;
    *) echo "unknown option: $1" >&2; exit 2;;
  esac
done

say()  { printf '\033[34m==>\033[0m %s\n' "$1"; }
ok()   { printf '  \033[32m✓\033[0m %s\n' "$1"; }
die()  { printf '  \033[31m✗\033[0m %s\n' "$1" >&2; exit 1; }

HERE="$(cd "$(dirname "$0")" && pwd)"
bash "$HERE/install-deps.sh" >/dev/null || die "install-deps.sh failed; run it to see why."
LUME=$(command -v lume || echo "$HOME/.local/bin/lume")
GUEST_USER=lume; GUEST_PASS=lume
KEY="$HOME/.ssh/${NAME}_ed25519"

# --- 1. pick an image the host can run -----------------------------------------
# A macOS guest cannot be newer than the host's Virtualization framework supports.
HOST_MAJOR=$(sw_vers -productVersion | cut -d. -f1)
if [ "$IMAGE" = auto ]; then
  if   [ "$HOST_MAJOR" -ge 26 ]; then IMAGE=macos-tahoe-vanilla:latest
  elif [ "$HOST_MAJOR" -ge 15 ]; then IMAGE=macos-sequoia-vanilla:latest
  else die "Host macOS $HOST_MAJOR: prebuilt images need macOS 15 or later on the host. Build from an IPSW instead (skills/vm-setup)."
  fi
fi
say "VM '$NAME' from ghcr.io/trycua/$IMAGE (host macOS $(sw_vers -productVersion))"

# --- 2. pull -------------------------------------------------------------------
if "$LUME" get "$NAME" --format json >/dev/null 2>&1; then
  ok "VM '$NAME' already exists, reusing it"
else
  say "Pulling image (about 18-21 GB; resumable if interrupted)"
  "$LUME" pull "$IMAGE" "$NAME"
  ok "pulled"
fi
"$LUME" set "$NAME" --cpu "$CPU" --memory "$MEMORY" --display "$DISPLAY_RES" >/dev/null 2>&1 || true

# --- 3. boot ------------------------------------------------------------------
state() { "$LUME" get "$NAME" --format json 2>/dev/null | python3 -c 'import json,sys;d=json.load(sys.stdin);d=d[0] if isinstance(d,list) else d;print(d.get("status",""),d.get("ipAddress") or "")'; }
read -r STATUS IP < <(state)
if [ "$STATUS" != running ]; then
  say "Booting headless"
  "$LUME" run "$NAME" --display none --detach --log-file "${TMPDIR:-/tmp}/lume-$NAME.log" >/dev/null
fi
for _ in $(seq 1 90); do
  read -r STATUS IP < <(state)
  if [ "$STATUS" = running ] && [ -n "$IP" ] && "$LUME" ssh "$NAME" -u "$GUEST_USER" -p "$GUEST_PASS" -t 10 true >/dev/null 2>&1; then break; fi
  sleep 4
done
"$LUME" ssh "$NAME" -u "$GUEST_USER" -p "$GUEST_PASS" -t 10 true >/dev/null 2>&1 || die "SSH to $NAME ($IP) did not come up. Check with: lume ls"
ok "running at $IP, SSH answers"

g() { "$LUME" ssh "$NAME" -u "$GUEST_USER" -p "$GUEST_PASS" -t 300 "$@"; }

# --- 4. key login, sudo, no sleep, time zone ------------------------------------
[ -f "$KEY" ] || ssh-keygen -q -t ed25519 -N "" -C "agent-vm:$NAME" -f "$KEY"
PUB=$(cat "$KEY.pub")
TZ_NAME=$(readlink /etc/localtime | sed 's#.*/zoneinfo/##')
g "mkdir -p ~/.ssh && chmod 700 ~/.ssh && (grep -qxF '$PUB' ~/.ssh/authorized_keys 2>/dev/null || echo '$PUB' >> ~/.ssh/authorized_keys) && chmod 600 ~/.ssh/authorized_keys" >/dev/null
g "echo '$GUEST_PASS' | sudo -S -p '' sh -c 'echo \"$GUEST_USER ALL=(ALL) NOPASSWD: ALL\" > /etc/sudoers.d/$GUEST_USER && chmod 440 /etc/sudoers.d/$GUEST_USER'" >/dev/null
g "sudo -n pmset -a sleep 0 displaysleep 0 disksleep 0; defaults -currentHost write com.apple.screensaver idleTime 0; sudo -n systemsetup -settimezone '$TZ_NAME' >/dev/null 2>&1 || true" >/dev/null
ssh -i "$KEY" -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10 "$GUEST_USER@$IP" true \
  || die "key login failed"
ok "SSH key login (~/.ssh/${NAME}_ed25519), passwordless sudo, no sleep, time zone $TZ_NAME"

vmssh() { ssh -i "$KEY" -o BatchMode=yes "$GUEST_USER@$IP" "$@"; }

# --- 5. optional: Citrix Workspace -----------------------------------------------
if [ $WITH_CITRIX = 1 ]; then
  if vmssh 'test -d "/Applications/Citrix Workspace.app"'; then
    ok "Citrix Workspace already installed"
  else
    say "Downloading Citrix Workspace for Mac on the host"
    PAGE=https://www.citrix.com/downloads/workspace-app/mac/workspace-app-for-mac-latest.html
    REL=$(curl -fsSL -A "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15" -H "Accept: text/html" -H "Accept-Language: en-US" "$PAGE" | grep -oE 'downloads\.citrix\.com/[0-9]+/CitrixWorkspaceApp[^"]*\.dmg\?__gda__=[^"]+' | head -1 | sed 's/&amp;/\&/g')
    [ -n "$REL" ] || die "Could not find the download link on $PAGE. Download the .dmg yourself and copy it to the VM."
    DMG="${TMPDIR:-/tmp}/CitrixWorkspaceApp.dmg"
    curl -fsSL -o "$DMG" "https://$REL"
    scp -q -i "$KEY" "$DMG" "$GUEST_USER@$IP:/tmp/cwa.dmg"
    vmssh 'hdiutil attach -nobrowse -quiet /tmp/cwa.dmg && sudo -n installer -pkg "/Volumes/Citrix Workspace/Install Citrix Workspace.pkg" -target / >/dev/null && hdiutil detach -quiet "/Volumes/Citrix Workspace"; rm -f /tmp/cwa.dmg'
    ok "Citrix Workspace installed"
  fi
fi

# --- 6. optional: trust a root certificate ----------------------------------------
if [ -n "$TRUST_CERT" ]; then
  [ -f "$TRUST_CERT" ] || die "no such file: $TRUST_CERT"
  scp -q -i "$KEY" "$TRUST_CERT" "$GUEST_USER@$IP:/tmp/agent-vm-root.pem"
  # Trust settings need an on-screen approval; SSH alone is refused by macOS.
  vmssh "printf '#!/bin/sh\nsudo security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain /tmp/agent-vm-root.pem && echo TRUSTED\n' > /tmp/trust-root.command && chmod +x /tmp/trust-root.command && open /tmp/trust-root.command"
  ok "Opened the trust prompt in the VM. Approve it on the VM screen (user $GUEST_USER, password $GUEST_PASS)."
fi

# --- 7. tell the MCP server ------------------------------------------------------
mkdir -p "$HOME/.config/agent-vm"
cat > "$HOME/.config/agent-vm/config.json" <<JSON
{
  "name": "$NAME",
  "ssh_user": "$GUEST_USER",
  "ssh_key": "$KEY"
}
JSON
ok "wrote ~/.config/agent-vm/config.json"

echo
echo "Done. In Claude Code, run the vm_doctor tool to confirm, then ask for GUI work \"in the VM\"."
echo "Change the guest password from 'lume' if this VM will hold anything sensitive:"
echo "  ssh -i $KEY $GUEST_USER@$IP 'sudo -n dscl . -passwd /Users/$GUEST_USER <new>'"
