# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "mcp>=1.2,<2",
#   "vncdotool>=1.2",
#   "pillow>=10",
# ]
# ///
"""agent-vm MCP server.

Lets an agent see and operate an isolated macOS VM managed by lume
(https://github.com/trycua/cua/tree/main/libs/lume) over VNC, plus run shell
commands in it over SSH. Nothing here touches the host's own screen, mouse or
keyboard focus.

Configuration (environment variables):
  Environment variables override ~/.config/agent-vm/config.json (keys in brackets),
  which scripts/create-vm.sh writes.
  AGENT_VM_NAME       [name]       lume VM name                (default: agent-mac)
  AGENT_VM_SSH_USER   [ssh_user]   guest user for SSH          (default: lume)
  AGENT_VM_SSH_KEY    [ssh_key]    private key for SSH         (default: ~/.ssh/<vm name>_ed25519)
  AGENT_VM_SHOT_WIDTH [shot_width] width of screenshots        (default: 1280)
  AGENT_VM_LUME                    path to the lume binary     (default: lume on PATH, then ~/.local/bin/lume)
  AGENT_VM_OTPBAR                  path to the OTPBar CLI      (default: /opt/homebrew/opt/otpbar/bin/otp)
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from urllib.parse import urlparse

from mcp.server.fastmcp import FastMCP, Image
from PIL import Image as PILImage

# Settings: environment variables win, then ~/.config/agent-vm/config.json
# (written by scripts/create-vm.sh), then defaults.
CONFIG_PATH = os.path.expanduser(os.environ.get("AGENT_VM_CONFIG", "~/.config/agent-vm/config.json"))
try:
    with open(CONFIG_PATH) as _f:
        _CFG = json.load(_f)
except (FileNotFoundError, json.JSONDecodeError):
    _CFG = {}


def _setting(env: str, key: str, default: str) -> str:
    return os.environ.get(env) or str(_CFG.get(key) or default)


VM_NAME = _setting("AGENT_VM_NAME", "name", "agent-mac")
SSH_USER = _setting("AGENT_VM_SSH_USER", "ssh_user", "lume")
SSH_KEY = os.path.expanduser(_setting("AGENT_VM_SSH_KEY", "ssh_key", f"~/.ssh/{VM_NAME}_ed25519"))
SHOT_WIDTH = int(_setting("AGENT_VM_SHOT_WIDTH", "shot_width", "1280"))

mcp = FastMCP("agent-vm")

# One VNC connection and one screenshot scale shared by all tools.
_lock = threading.Lock()
_client = None
_scale = None  # guest pixels per screenshot pixel, set by vm_screenshot

# ---------------------------------------------------------------- driver lease
# The VM has one screen, one mouse and one keyboard. Two agents clicking and typing
# at once corrupt each other's work (and whatever app is in front). The first server
# process that sends input takes a lease file; other processes may still look
# (screenshot, status, ssh) but are refused input until the lease is released or the
# holder exits.

LEASE_DIR = os.path.expanduser(os.environ.get("AGENT_VM_LEASE_DIR", "~/.cache/agent-vm"))
LEASE_PATH = os.path.join(LEASE_DIR, f"{VM_NAME}.lease.json")


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _read_lease() -> dict | None:
    try:
        with open(LEASE_PATH) as f:
            lease = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return None
    if not _pid_alive(int(lease.get("pid", 0))):
        return None  # holder is gone; treat as free
    return lease


def _write_lease(note: str) -> None:
    os.makedirs(LEASE_DIR, exist_ok=True)
    tmp = LEASE_PATH + f".{os.getpid()}"
    with open(tmp, "w") as f:
        json.dump({"pid": os.getpid(), "ppid": os.getppid(), "since": time.strftime("%Y-%m-%d %H:%M:%S"),
                   "cwd": os.getcwd(), "note": note}, f)
    os.replace(tmp, LEASE_PATH)


def _require_lease() -> None:
    lease = _read_lease()
    if lease is None:
        _write_lease("")
        return
    if lease.get("pid") == os.getpid():
        return
    raise RuntimeError(
        "Another agent is driving this VM (pid {pid}, since {since}, cwd {cwd}{n}). "
        "Input is refused so the two of you do not type into each other's windows. "
        "Ask the user; only if they agree, call vm_takeover.".format(
            n=f", note: {lease['note']}" if lease.get("note") else "", **lease))


def _release_lease() -> None:
    lease = _read_lease()
    if lease and lease.get("pid") == os.getpid():
        try:
            os.remove(LEASE_PATH)
        except FileNotFoundError:
            pass


import atexit  # noqa: E402
atexit.register(_release_lease)


# ---------------------------------------------------------------- lume helpers

def _lume() -> str:
    explicit = os.environ.get("AGENT_VM_LUME")
    if explicit:
        return os.path.expanduser(explicit)
    found = shutil.which("lume")
    if found:
        return found
    fallback = os.path.expanduser("~/.local/bin/lume")
    if os.path.exists(fallback):
        return fallback
    raise RuntimeError("lume not found. Run the plugin's scripts/install-deps.sh (installs lume and uv), or set AGENT_VM_LUME.")


def _vm_info() -> dict:
    out = subprocess.run([_lume(), "get", VM_NAME, "--format", "json"],
                         capture_output=True, text=True, timeout=30)
    if out.returncode != 0:
        raise RuntimeError(f"lume get {VM_NAME} failed: {out.stderr.strip() or out.stdout.strip()}")
    data = json.loads(out.stdout)
    return data[0] if isinstance(data, list) else data


def _vnc_target() -> tuple[str, str | None]:
    info = _vm_info()
    if info.get("status") != "running":
        raise RuntimeError(f"VM {VM_NAME} is {info.get('status')}. Call vm_start first.")
    url = info.get("vncUrl")
    if not url:
        raise RuntimeError("VM has no VNC URL. Start it with vm_start (VNC enabled).")
    u = urlparse(url)
    password = u.password or (u.username if u.username and not u.password else None)
    return f"{u.hostname}::{u.port}", password


# ---------------------------------------------------------------- VNC helpers

def _connect():
    global _client
    if _client is not None:
        return _client
    from vncdotool import api
    server, password = _vnc_target()
    _client = api.connect(server, password=password, timeout=20)
    return _client


def _drop():
    global _client
    try:
        if _client is not None:
            _client.disconnect()
    except Exception:
        pass
    _client = None


def _with_vnc(fn):
    """Run fn(client), reconnecting once if the connection went stale."""
    with _lock:
        for attempt in (1, 2):
            try:
                return fn(_connect())
            except Exception:
                _drop()
                if attempt == 2:
                    raise


def _to_guest(x: float, y: float) -> tuple[int, int]:
    if _scale is None:
        raise RuntimeError("Call vm_screenshot first: click coordinates are in screenshot pixels.")
    return round(x * _scale), round(y * _scale)


# US-layout keys that need Shift, mapped to the unshifted key.
_SHIFTED = {'!': '1', '@': '2', '#': '3', '$': '4', '%': '5', '^': '6', '&': '7', '*': '8',
            '(': '9', ')': '0', '_': '-', '+': '=', '{': '[', '}': ']', '|': '\\',
            ':': ';', '"': "'", '<': ',', '>': '.', '?': '/', '~': '`'}
_NAMED = {' ': 'space', '\n': 'enter', '\t': 'tab'}


def _press_char(c, ch: str, delay: float):
    # vncdotool's own type() drops Shift, so uppercase letters and shifted
    # symbols come out wrong. Hold Shift explicitly instead.
    if ch.isascii() and ch.isupper():
        c.keyDown('shift'); c.keyPress(ch.lower()); c.keyUp('shift')
    elif ch in _SHIFTED:
        c.keyDown('shift'); c.keyPress(_SHIFTED[ch]); c.keyUp('shift')
    elif ch in _NAMED:
        c.keyPress(_NAMED[ch])
    else:
        c.keyPress(ch)
    if delay:
        time.sleep(delay)


# ---------------------------------------------------------------- tools

@mcp.tool()
def vm_status() -> str:
    """Show the VM's state: running or stopped, IP address, display size, whether SSH answers."""
    info = _vm_info()
    keep = {k: info.get(k) for k in ("name", "status", "ipAddress", "display", "sshAvailable", "os", "cpuCount")}
    keep["memoryGB"] = round((info.get("memorySize") or 0) / 2**30, 1)
    return json.dumps(keep, ensure_ascii=False)


@mcp.tool()
def vm_start() -> str:
    """Boot the VM headless (no window on the host) with VNC enabled. Safe to call if it is already running."""
    _require_lease()
    info = _vm_info()
    if info.get("status") == "running":
        return f"{VM_NAME} is already running at {info.get('ipAddress')}."
    log = os.path.join(tempfile.gettempdir(), f"lume-{VM_NAME}.log")
    out = subprocess.run([_lume(), "run", VM_NAME, "--display", "none", "--detach", "--log-file", log],
                         capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip() or out.stdout.strip())
    for _ in range(60):
        time.sleep(2)
        info = _vm_info()
        if info.get("status") == "running" and info.get("ipAddress"):
            break
    _drop()
    return f"Started {VM_NAME}: status={info.get('status')} ip={info.get('ipAddress')}. Wait ~30s for the desktop, then vm_screenshot."


@mcp.tool()
def vm_stop() -> str:
    """Shut the VM down."""
    _require_lease()
    _drop()
    out = subprocess.run([_lume(), "stop", VM_NAME], capture_output=True, text=True, timeout=120)
    return (out.stdout + out.stderr).strip().splitlines()[-1] if (out.stdout + out.stderr).strip() else "stopped"


@mcp.tool()
def vm_screenshot(region: list[int] | None = None) -> list:
    """Capture the VM screen. Returns the image plus its size.

    All click/scroll coordinates you pass later are in pixels of the FULL screenshot
    returned without `region` (top-left is 0,0). `region` = [x, y, width, height] in
    those same pixels returns a zoomed crop for reading small text; it does not change
    the coordinate system.
    """
    global _scale

    def grab(c):
        c.refreshScreen()
        return c.screen.copy()

    img = _with_vnc(grab).convert("RGB")
    gw, gh = img.size
    scale = gw / SHOT_WIDTH if gw > SHOT_WIDTH else 1.0
    _scale = scale
    if region:
        x, y, w, h = region
        img = img.crop((round(x * scale), round(y * scale), round((x + w) * scale), round((y + h) * scale)))
        note = f"Crop of region {region} (screenshot pixels), shown at guest resolution."
    else:
        if scale != 1.0:
            img = img.resize((round(gw / scale), round(gh / scale)), PILImage.LANCZOS)
        note = f"Screenshot {img.size[0]}x{img.size[1]} (guest {gw}x{gh}). Use these pixel coordinates for clicks."
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return [note, Image(data=buf.getvalue(), format="jpeg")]


@mcp.tool()
def vm_click(x: float, y: float, button: str = "left", double: bool = False) -> str:
    """Click at (x, y) in screenshot pixels. button: left | right | middle. double: double-click."""
    _require_lease()
    gx, gy = _to_guest(x, y)
    btn = {"left": 1, "middle": 2, "right": 3}[button]

    def act(c):
        c.mouseMove(gx, gy)
        time.sleep(0.15)
        c.mousePress(btn)
        if double:
            time.sleep(0.08)
            c.mousePress(btn)

    _with_vnc(act)
    return f"Clicked {button}{' x2' if double else ''} at ({x}, {y}). Take a screenshot to confirm the result."


@mcp.tool()
def vm_move(x: float, y: float) -> str:
    """Move the mouse to (x, y) in screenshot pixels without clicking (hover menus, reveal close buttons)."""
    _require_lease()
    gx, gy = _to_guest(x, y)
    _with_vnc(lambda c: c.mouseMove(gx, gy))
    return f"Moved to ({x}, {y})."


@mcp.tool()
def vm_scroll(x: float, y: float, direction: str = "down", amount: int = 3) -> str:
    """Scroll at (x, y) in screenshot pixels. direction: up | down. amount: wheel notches."""
    _require_lease()
    gx, gy = _to_guest(x, y)
    btn = 4 if direction == "up" else 5

    def act(c):
        c.mouseMove(gx, gy)
        for _ in range(max(1, amount)):
            c.mousePress(btn)
            time.sleep(0.05)

    _with_vnc(act)
    return f"Scrolled {direction} {amount} at ({x}, {y})."


@mcp.tool()
def vm_type(text: str, delay_ms: int = 20) -> str:
    """Type ASCII text into the focused field, keeping upper case and shifted symbols intact.

    Non-ASCII text (Korean, emoji) cannot be typed over VNC key events; put it on the
    guest clipboard with vm_ssh ("printf ... | pbcopy") and paste with vm_key("cmd-v").
    Does not press Enter unless the text contains a newline.
    """
    _require_lease()
    bad = sorted({ch for ch in text if not ch.isascii()})
    if bad:
        raise ValueError(f"Non-ASCII characters cannot be typed: {''.join(bad)}. Use vm_ssh + pbcopy and vm_key('cmd-v').")

    def act(c):
        for ch in text:
            _press_char(c, ch, delay_ms / 1000)

    _with_vnc(act)
    return f"Typed {len(text)} characters."


def _secret_from_keychain(service: str, field: str) -> str:
    args = ["security", "find-generic-password", "-s", service]
    if field == "password":
        args.append("-w")
    out = subprocess.run(args, capture_output=True, text=True, timeout=15)
    if out.returncode != 0:
        raise RuntimeError(f"No keychain item with service '{service}' on the host.")
    if field == "password":
        return out.stdout.rstrip("\n")
    for line in out.stdout.splitlines():
        if '"acct"' in line:
            return line.split("=", 1)[1].strip().strip('"')
    raise RuntimeError(f"Keychain item '{service}' has no account name.")


def _otp_from_otpbar(account: str, purpose: str) -> str:
    otp = os.environ.get("AGENT_VM_OTPBAR", "/opt/homebrew/opt/otpbar/bin/otp")
    if not os.path.exists(otp) and not shutil.which(otp):
        raise RuntimeError("OTPBar CLI not found (set AGENT_VM_OTPBAR). Ask the user for the code instead.")
    out = subprocess.run([otp, "get", account, "--purpose", purpose], capture_output=True, text=True, timeout=45)
    code = (out.stdout.strip().splitlines() or [""])[-1].strip()
    if out.returncode != 0 or not code.isdigit():
        raise RuntimeError(f"OTPBar has no usable code for '{account}'.")
    return code


@mcp.tool()
def vm_type_secret(source: str, name: str, field: str = "password", purpose: str = "agent-vm login") -> str:
    """Type a secret into the focused field WITHOUT the value ever entering the conversation.

    source="keychain": macOS Keychain on the host, generic password with service `name`;
                       field="password" types the password, field="account" types the account name.
    source="otpbar":   one-time code from the OTPBar CLI for account id `name`; `purpose` is shown
                       in the user's notification. The code is typed right away.
    Confirm with vm_screenshot that the right field has focus BEFORE calling this.
    """
    _require_lease()
    if source == "keychain":
        if field not in ("password", "account"):
            raise ValueError("field must be 'password' or 'account'")
        value = _secret_from_keychain(name, field)
    elif source == "otpbar":
        value = _otp_from_otpbar(name, purpose)
    else:
        raise ValueError("source must be 'keychain' or 'otpbar'")
    bad = {ch for ch in value if not ch.isascii()}
    if bad:
        raise ValueError("The secret contains non-ASCII characters and cannot be typed over VNC.")

    def act(c):
        for ch in value:
            _press_char(c, ch, 0.02)

    _with_vnc(act)
    n = len(value)
    del value
    return f"Typed {field if source == 'keychain' else 'one-time code'} from {source}:{name} ({n} characters)."


@mcp.tool()
def vm_key(keys: str) -> str:
    """Press keys. Space-separated sequence of keys or chords, e.g. "enter", "esc", "cmd-q",
    "ctrl-a delete", "shift-tab", "cmd-shift-4". Names follow vncdotool: enter, esc, tab, bsp
    (backspace), del, up, down, left, right, home, end, pgup, pgdn, f1..f12, space."""
    _require_lease()

    def act(c):
        for k in keys.split():
            c.keyPress(k)
            time.sleep(0.05)

    _with_vnc(act)
    return f"Pressed: {keys}"


@mcp.tool()
def vm_ssh(command: str, timeout_s: int = 120) -> str:
    """Run a shell command in the VM over SSH as the guest user and return its output.

    Use it for anything that does not need the screen: installing software, reading files,
    pbcopy/pbpaste, killing a hung app. Commands that need an on-screen approval
    (trusting a certificate, granting privacy permissions) are refused over SSH; run those
    in the guest Terminal through the screen instead.
    """
    ip = _vm_info().get("ipAddress")
    if not ip:
        raise RuntimeError("VM has no IP yet. Is it running?")
    out = subprocess.run(
        ["ssh", "-i", SSH_KEY, "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
         "-o", "StrictHostKeyChecking=accept-new", f"{SSH_USER}@{ip}", command],
        capture_output=True, text=True, timeout=timeout_s)
    text = out.stdout
    if out.stderr.strip():
        text += ("\n[stderr]\n" + out.stderr)
    return f"exit={out.returncode}\n{text[-20000:]}"


@mcp.tool()
def vm_lease() -> str:
    """Show which agent process currently holds the right to click and type in the VM."""
    lease = _read_lease()
    if lease is None:
        return "Free: no agent holds the VM."
    mine = " (this session)" if lease.get("pid") == os.getpid() else ""
    return json.dumps(lease, ensure_ascii=False) + mine


@mcp.tool()
def vm_release() -> str:
    """Give up the right to click and type, so another agent can drive the VM. Call it when you finish a GUI task."""
    lease = _read_lease()
    if lease is None or lease.get("pid") != os.getpid():
        return "This session does not hold the VM."
    _release_lease()
    return "Released."


@mcp.tool()
def vm_takeover(reason: str) -> str:
    """Take the VM from another agent. ONLY after the user explicitly agreed, because the other
    agent may be in the middle of typing into a sensitive window. `reason` is recorded."""
    previous = _read_lease()
    _write_lease(f"taken over: {reason}")
    return f"Took over from {json.dumps(previous, ensure_ascii=False) if previous else 'nobody'}."


@mcp.tool()
def vm_doctor() -> str:
    """Check everything the plugin needs and say what is missing: lume, the VM, its state,
    SSH key login, VNC, and the driver lease. Run this first when something does not work."""
    lines = []

    def check(label, fn):
        try:
            lines.append(f"OK   {label}: {fn()}")
            return True
        except Exception as e:  # noqa: BLE001
            lines.append(f"FAIL {label}: {e}")
            return False

    lines.append(f"config: {CONFIG_PATH if _CFG else 'none (using env/defaults)'}; vm={VM_NAME} user={SSH_USER} key={SSH_KEY}")
    if not check("lume", _lume):
        lines.append("     -> run scripts/install-deps.sh")
        return "\n".join(lines)
    info = {}

    def vm():
        info.update(_vm_info())
        return f"{info.get('status')} ip={info.get('ipAddress')} display={info.get('display')}"

    if not check("VM", vm):
        lines.append("     -> run scripts/create-vm.sh (or ask Claude to set up the agent VM)")
        return "\n".join(lines)
    if info.get("status") != "running":
        lines.append("     -> call vm_start")
        return "\n".join(lines)
    check("SSH key file", lambda: SSH_KEY if os.path.exists(SSH_KEY) else (_ for _ in ()).throw(RuntimeError(f"{SSH_KEY} not found")))
    check("SSH login", lambda: vm_ssh("echo ok", 20).splitlines()[1] if vm_ssh("echo ok", 20).startswith("exit=0") else (_ for _ in ()).throw(RuntimeError("key login failed")))
    check("VNC", lambda: "connected, screen %sx%s" % _with_vnc(lambda c: (c.refreshScreen(), c.screen.size)[1]))
    lease = _read_lease()
    lines.append(f"INFO lease: {'free' if lease is None else json.dumps(lease, ensure_ascii=False)}")
    return "\n".join(lines)


if __name__ == "__main__":
    mcp.run()
