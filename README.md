# agent-vm

A Claude Code plugin that gives Claude its own macOS computer: an isolated
[lume](https://github.com/trycua/cua/tree/main/libs/lume) VM that Claude sees and
operates over VNC and SSH. Screen work happens inside the VM, so it never moves your
mouse, steals keyboard focus or covers your windows.

Useful when the official Computer Use is not available to you, or when you want GUI
automation (native apps, remote-desktop clients such as Citrix) to run while you keep
working.

## What you get

- **MCP server `agent-vm`**: `vm_status`, `vm_start`, `vm_stop`, `vm_screenshot`,
  `vm_click`, `vm_move`, `vm_scroll`, `vm_type`, `vm_type_secret`, `vm_key`, `vm_ssh`,
  `vm_lease`, `vm_release`, `vm_takeover`, `vm_doctor`.
  - `vm_type` keeps upper case and shifted symbols intact (plain vncdotool `type` drops Shift).
  - `vm_type_secret` types a password from the host keychain, or a one-time code from the
    OTPBar CLI, without the value ever entering the conversation.
  - Only one agent session may click and type at a time (a lease file under
    `~/.cache/agent-vm/`); others can still look and run SSH commands.
  - `vm_doctor` checks lume, the VM, SSH, VNC and the lease, and says what to do.
- **Skill `vm-operate`**: how to work through the screen reliably.
- **Skill `vm-setup`**: building or repairing the VM.
- **Scripts**: `install.sh` (everything), `scripts/install-deps.sh` (lume and uv),
  `scripts/create-vm.sh` (VM from a prebuilt image, no Setup Assistant).

## Requirements

- Apple silicon Mac. For the prebuilt VM images the host must run macOS 15 or later
  (see below); macOS 13–14 hosts can build a VM from an IPSW with `skills/vm-setup`.
- About 40 GB free disk and 6 GB free memory.
- Claude Code and the GitHub CLI (`gh`), logged in with an account that can read this
  private repository.

## Install

```sh
gh api repos/joooonho/agent-vm/contents/install.sh -H "Accept: application/vnd.github.raw" | bash
# options are passed to scripts/create-vm.sh, e.g.
#   | bash -s -- --with-citrix               install Citrix Workspace in the VM
#   | bash -s -- --trust-cert corp-root.pem  trust a corporate TLS root (approve once on the VM screen)
#   | bash -s -- --no-vm                     plugin and tools only
```

`install.sh` adds this repository as a Claude Code marketplace, installs the plugin,
installs [lume](https://github.com/trycua/cua/tree/main/libs/lume) (from the cua project,
MIT; without its LaunchAgent, telemetry off) and [uv](https://docs.astral.sh/uv/), pulls a
prebuilt macOS image published by cua (`ghcr.io/trycua/macos-*-vanilla`, 18–21 GB), and sets
up SSH key login, passwordless sudo, no sleep and the host's time zone. Restart Claude Code
and ask it to run `vm_doctor`.

Korean quick start for teammates: [`docs/QUICKSTART.ko.md`](docs/QUICKSTART.ko.md).

## macOS versions

| Host | VM image chosen by `create-vm.sh` |
|---|---|
| macOS 26 or later | `macos-tahoe-vanilla` (macOS 26) |
| macOS 15 | `macos-sequoia-vanilla` (macOS 15) |
| macOS 13–14 | none; build from an IPSW (`skills/vm-setup`) |

A macOS guest cannot be newer than what the host's Virtualization framework supports.
Screen control over VNC works the same on every guest version.

## Configuration

`scripts/create-vm.sh` writes `~/.config/agent-vm/config.json`; environment variables
override it.

| Variable | Config key | Default |
|---|---|---|
| `AGENT_VM_NAME` | `name` | `agent-mac` |
| `AGENT_VM_SSH_USER` | `ssh_user` | `lume` |
| `AGENT_VM_SSH_KEY` | `ssh_key` | `~/.ssh/<name>_ed25519` |
| `AGENT_VM_SHOT_WIDTH` | `shot_width` | `1280` |
| `AGENT_VM_LUME` | | `lume` on PATH, then `~/.local/bin/lume` |
| `AGENT_VM_OTPBAR` | | `/opt/homebrew/opt/otpbar/bin/otp` |

## Security notes

- The VNC server lume starts listens on all interfaces with a random password. Keep the
  VM on a trusted network, or firewall the port.
- The guest user gets passwordless sudo, and the prebuilt images ship with the password
  `lume`. Change it if the VM will hold anything sensitive. Keep the secrets the agent types
  in your host keychain and use `vm_type_secret`, not prompts or files.

## License

MIT
