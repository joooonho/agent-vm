---
name: vm-operate
description: Operate apps inside the isolated agent VM (a lume macOS VM) by screenshot, click and type, without touching the user's own screen, mouse or keyboard focus. Use when the user asks to do GUI work "in the VM", "in the agent VM", "without taking my screen", to drive a remote-desktop client (Citrix, RDP, VNC viewer) or any native app that has no API, or when a previous attempt at screen control stole the user's focus. Also use when the user asks whether the VM is running or to start or stop it.
---

# Operating the agent VM

The `agent-vm` MCP server gives you a separate macOS computer: a lume VM reached over
VNC (screen, mouse, keyboard) and SSH (shell). Everything you do there stays inside the
VM, so the user can keep working on the host.

## Tools

| Tool | Use |
|---|---|
| `vm_status` | Is the VM running, its IP and display size. |
| `vm_start` / `vm_stop` | Boot headless with VNC / shut down. |
| `vm_screenshot` | See the screen. Pass `region=[x,y,w,h]` to zoom into small text. |
| `vm_click`, `vm_move`, `vm_scroll` | Mouse, in screenshot pixels. |
| `vm_type` | ASCII text with correct upper case and symbols. |
| `vm_type_secret` | A password from the host keychain or a one-time code from OTPBar, typed without the value entering the conversation. |
| `vm_key` | Keys and chords: `enter`, `esc`, `cmd-q`, `ctrl-a bsp`. |
| `vm_ssh` | Shell commands that do not need the screen. |
| `vm_lease`, `vm_release`, `vm_takeover` | Who may click and type right now. |

## The loop

1. `vm_screenshot` before acting. Coordinates for every mouse tool are pixels of the
   full screenshot (not of a `region` crop).
2. Do one action.
3. `vm_screenshot` again and check the result before the next action. Remote
   desktops and first-launch apps are slow; if nothing changed, wait a few seconds and
   look again before repeating a click. A repeated click can toggle something back.
4. Prefer `vm_ssh` whenever the screen is not needed: launching apps
   (`open -a Safari URL`), reading files, killing a hung process.

## One driver at a time

The VM has one mouse and keyboard. The first agent session that clicks or types takes a
lease; other sessions can still screenshot and use `vm_ssh`, but their input is refused
with the holder's pid and working directory. When you finish a GUI task, call
`vm_release`. Never call `vm_takeover` on your own: the other agent may be typing into a
terminal on a production server. Ask the user first.

## Things that go wrong

- **Text that is not ASCII** (Korean, emoji) cannot be typed as VNC key events.
  - In a macOS app in the VM, put it on the guest clipboard and paste:
    `vm_ssh("printf '%s' '한글' | pbcopy")`, then `vm_key("cmd-v")`.
  - Inside a remote desktop (Citrix, RDP) the clipboard may not reach the remote side.
    Switch the remote input method to Korean (taskbar "A/가"), type the keys at their
    2-beolsik positions (e.g. 시험 = `tlgja`), pause ~0.5 s and press `right` after each
    word to commit the syllable before `space`, then switch back to English.
- **Notification banners** pile up in the top-right and swallow clicks meant for the
  window behind them. Hover a banner (`vm_move`) to reveal its close button at its
  top-left corner and click it, or move your target away from that corner.
- **Full-screen remote desktops freeze.** A Citrix Viewer window switched to macOS full
  screen (green button) stopped repainting in testing. Keep remote-desktop clients
  windowed; to make them bigger, double-click the title bar (zoom) instead. If one freezes, `vm_ssh("pkill -f 'Citrix Viewer.app/Contents/MacOS/Citrix Viewer'")`
  and relaunch it.
- **On-screen approvals over SSH fail.** `security add-trusted-cert`, privacy
  permission changes and similar commands are refused without user interaction. Run them
  in the guest Terminal through the screen (`vm_type` + `vm_key("enter")`) and approve
  the dialog by clicking.
- **One remote-desktop session per user.** Opening a Citrix/RDP session in the VM
  usually disconnects the same user's session on the host, and the reverse. Tell the
  user before you open one.
- **Typing into the wrong field.** After a click that should open a dialog, confirm the
  dialog is on screen before typing a password. Otherwise the text lands in whatever
  field had focus. Idle-lock windows ("you have been inactive") appear without warning
  and take focus; text typed into them counts as a failed password attempt.
- **Scripts bypass the lease.** Only the MCP tools honour the one-driver lease. If you
  drive VNC another way (vncdotool directly), check `vm_lease` first.

## Secrets

Type passwords with `vm_type_secret(source="keychain", name=<service>)`: the server reads
the host keychain itself, so the value never appears in tool arguments, results or the
transcript. Do not read a password with a shell command and pass it to `vm_type`.
One-time codes stored in OTPBar go through `vm_type_secret(source="otpbar", ...)`; the
user sees a notification each time. Ask the user for one-time codes (OTP) when the screen asks
for one; do not guess.
