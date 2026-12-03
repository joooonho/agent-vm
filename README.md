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
  `vm_click`, `vm_move`, `vm_scroll`, `vm_type`, `vm_key`, `vm_ssh`,
  `vm_lease`, `vm_release`, `vm_takeover`.
  Only one agent session may click and type at a time (a lease file under
  `~/.cache/agent-vm/`); others can still look and run SSH commands.
  `vm_type` keeps upper case and shifted symbols intact (plain vncdotool `type` drops Shift).
- **Skill `vm-operate`**: how to work through the screen reliably.
- **Skill `vm-setup`**: how to build the VM, including workarounds for lume's macOS 15
  unattended-setup failures and corporate TLS interception.

## Requirements

- Apple silicon Mac, macOS 13+
- [lume](https://cua.ai/docs/lume) from the [cua](https://github.com/trycua/cua) project (MIT) and
  [uv](https://docs.astral.sh/uv/). `scripts/install-deps.sh` installs both
  (`--check` only reports). lume is installed without its background LaunchAgent and with
  telemetry off.
- A lume VM with VNC enabled and SSH key access. After installing the plugin, ask Claude
  "set up the agent VM" (`skills/vm-setup`).

## Install

This repository is private. You need read access to it, and git on your machine must
be able to clone it (for example `gh auth login` and `gh auth setup-git`).

```sh
claude plugin marketplace add joooonho/agent-vm
claude plugin install agent-vm@agent-vm
bash ~/.claude/plugins/marketplaces/agent-vm/scripts/install-deps.sh
```

If the last path differs on your machine, run the script from wherever
`claude plugin details agent-vm` says the plugin lives.

Then ask Claude: "set up the agent VM", and later "open Safari in the VM and …".

## Configuration

Set in `.mcp.json` (`env`) or your environment:

| Variable | Default |
|---|---|
| `AGENT_VM_NAME` | `agent-mac` |
| `AGENT_VM_SSH_USER` | `agent` |
| `AGENT_VM_SSH_KEY` | `~/.ssh/<AGENT_VM_NAME>_ed25519` |
| `AGENT_VM_LUME` | `lume` on PATH, then `~/.local/bin/lume` |
| `AGENT_VM_SHOT_WIDTH` | `1280` |

## Security notes

- The VNC server lume starts listens on all interfaces with a random password. Keep the
  VM on a trusted network, or firewall the port.
- The guest user gets passwordless sudo. Treat the VM as disposable and keep secrets you
  type into it in your host keychain, not in prompts or files.

## License

MIT
