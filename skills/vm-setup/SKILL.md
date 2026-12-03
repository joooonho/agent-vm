---
name: vm-setup
description: Create or repair the isolated agent VM that the agent-vm MCP server drives - install lume, download a macOS restore image, create the VM, get through Setup Assistant over VNC, enable SSH with a key, and trust a corporate TLS root certificate. Use when the user asks to set up, create, rebuild or reset the agent VM, when vm_status reports that the VM does not exist, or when SSH or VNC to the VM stops working.
---

# Setting up the agent VM

**Default path: run the script.** On a macOS 15+ host,
`bash ${CLAUDE_PLUGIN_ROOT}/scripts/create-vm.sh [--with-citrix] [--trust-cert <pem>]`
pulls a prebuilt image from cua (user `lume` / password `lume`, SSH on), sets up key login,
passwordless sudo, no sleep and the time zone, and writes `~/.config/agent-vm/config.json`.
It takes 5–15 minutes, mostly download. Then run `vm_doctor`. If `--trust-cert` was used,
approve the trust prompt on the VM screen (password `lume`).

Use the manual steps below only when the host runs macOS 13–14 (no prebuilt image fits) or
the script fails.

Target: a macOS VM named `agent-mac` (change with `AGENT_VM_NAME`) managed by
[lume](https://github.com/trycua/cua/tree/main/libs/lume), with VNC enabled, a guest user
reachable over SSH with a key, and passwordless sudo for that user.

Requirements: Apple silicon Mac, about 8 GB free memory and 80 GB free disk while
building (the restore image alone is ~17 GB), `uv` for the MCP server.

## 1. Install lume and uv

Run the plugin's `scripts/install-deps.sh` (path: `${CLAUDE_PLUGIN_ROOT}/scripts/install-deps.sh`).
It installs uv and lume (without lume's LaunchAgent, telemetry off) and reports whether
the VM exists. `--check` only reports.

## 2. Download the restore image once, keep it

`lume create --ipsw latest` deletes the downloaded image when creation fails, so a retry
downloads it again. Download it yourself to a folder you keep:

```sh
URL=$(~/.local/bin/lume ipsw 2>/dev/null | tail -1)
mkdir -p ~/.lume-ipsw && curl -L -C - -o ~/.lume-ipsw/$(basename "$URL") "$URL"
```

Behind a TLS-intercepting proxy the download fails with an SSL error. Ask the user to
switch networks, or trust the proxy's root in the tool you use.

## 3. Create the VM without unattended setup

lume 0.9's `--unattended sequoia` preset is unreliable on macOS 15 guests: it stops at
the Accessibility page of Setup Assistant, or fails at its final
`diskutil apfs updatePreboot /` step, and in both cases lume deletes the VM. Create a
plain VM and do Setup Assistant yourself:

```sh
~/.local/bin/lume create agent-mac --ipsw ~/.lume-ipsw/<image>.ipsw \
  --cpu 4 --memory 6GB --disk-size 60GB --display 2560x1600
~/.local/bin/lume run agent-mac --display none --detach
```

Use 2560x1600 or larger. At 1920x1080 the bottom of the Setup Assistant window,
including its Continue button, is off screen.

## 4. Setup Assistant over VNC

With the MCP server connected, use `vm_screenshot`, `vm_click`, `vm_type`. Each page
takes 30–90 s to appear on a busy host; screenshot again before clicking twice.

- Language: English is easiest to read later. Region: the user's country.
- Migration: "Set up as new". Accessibility: "Not Now". Data & Privacy: Continue.
- Create a local account. Default user name in this plugin is `agent`; pick a password
  and store it on the host (macOS: `security add-generic-password -s agent-mac-vm -a agent -w`).
  Uncheck "Allow user to reset password using Apple Account".
- Apple Account: "Set Up Later" → Skip. Terms: Agree → Agree.
- Analytics off, Screen Time "Set Up Later", Siri off,
  Updates "Only Download Automatically" (the VM should not reboot on its own).

## 5. SSH, key, sudo

In the guest Terminal (open it with Spotlight: click the magnifier in the menu bar,
type `Terminal`, enter):

```sh
sudo launchctl enable system/com.openssh.sshd
sudo launchctl bootstrap system /System/Library/LaunchDaemons/ssh.plist
```

Then from the host:

```sh
ssh-keygen -t ed25519 -N "" -f ~/.ssh/agent-mac_ed25519
IP=$(~/.local/bin/lume get agent-mac --format json | python3 -c 'import json,sys;print(json.load(sys.stdin)[0]["ipAddress"])')
ssh-copy-id -i ~/.ssh/agent-mac_ed25519.pub agent@$IP          # asks for the guest password once
ssh -i ~/.ssh/agent-mac_ed25519 agent@$IP 'echo "<password>" | sudo -S sh -c "echo \"agent ALL=(ALL) NOPASSWD: ALL\" > /etc/sudoers.d/agent && chmod 440 /etc/sudoers.d/agent"'
```

Then with `vm_ssh`:

```sh
sudo systemsetup -settimezone <Area/City>
sudo pmset -a sleep 0 displaysleep 0 disksleep 0
```

## 6. Corporate TLS interception (only if needed)

If `vm_ssh("curl -sv https://www.apple.com -o /dev/null")` shows
`self signed certificate in certificate chain`, the network re-signs HTTPS. Copy the
proxy's root certificate from the host keychain and trust it in the guest. Trusting needs
an on-screen approval, so run it in the guest Terminal, not over SSH:

```sh
# host
security find-certificate -c "<root CN>" -p /Library/Keychains/System.keychain > /tmp/root.pem
scp -i ~/.ssh/agent-mac_ed25519 /tmp/root.pem agent@$IP:/tmp/root.pem
# guest Terminal (via vm_type), then approve the password dialog
sudo security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain /tmp/root.pem
```

## 7. Snapshot

Once the VM works, stop it and keep an APFS clone so a broken VM can be restored in
seconds:

```sh
~/.local/bin/lume stop agent-mac
cp -c -R ~/.lume/agent-mac ~/.lume-snap/agent-mac-$(date +%Y%m%d)
```

Restore by stopping the VM, deleting `~/.lume/agent-mac` and copying the snapshot back
with `cp -c -R`.
