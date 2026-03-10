"""
adb_helper.py — Wraps platform-tools/adb.exe for all ADB operations.
"""

import subprocess
import os
import sys

# Path to adb.exe relative to this script
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ADB_PATH = os.path.join(_SCRIPT_DIR, "platform-tools", "adb.exe")


def _run(*args, timeout=10, capture=True):
    """Run an adb command and return (stdout_bytes, stderr_str, returncode)."""
    cmd = [ADB_PATH] + list(args)
    try:
        result = subprocess.run(
            cmd,
            capture_output=capture,
            timeout=timeout,
        )
        return result.stdout, result.stderr.decode("utf-8", errors="replace"), result.returncode
    except subprocess.TimeoutExpired:
        return b"", "ADB command timed out.", -1
    except FileNotFoundError:
        return b"", f"adb.exe not found at: {ADB_PATH}", -1


def start_server():
    """Start the ADB server. Returns (success: bool, message: str)."""
    _, err, rc = _run("start-server")
    if rc == 0:
        return True, "ADB server started."
    return False, f"Failed to start ADB server: {err}"


def kill_server():
    """Kill the ADB server."""
    _run("kill-server")


def list_devices():
    """
    Returns a list of dicts: [{serial, state, model}]
    """
    stdout, _, _ = _run("devices", "-l")
    lines = stdout.decode("utf-8", errors="replace").strip().splitlines()
    devices = []
    for line in lines[1:]:  # skip "List of devices attached" header
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        serial = parts[0]
        state = parts[1]
        model = ""
        for part in parts[2:]:
            if part.startswith("model:"):
                model = part.split(":", 1)[1].replace("_", " ")
                break
        devices.append({"serial": serial, "state": state, "model": model or serial})
    return devices


def capture_screen(serial):
    """
    Capture a screenshot from the device.
    Returns raw PNG bytes, or None on failure.
    """
    stdout, err, rc = _run("-s", serial, "exec-out", "screencap", "-p", timeout=15)
    if rc != 0 or not stdout:
        return None
    # Sometimes adb on Windows corrupts line endings — fix \r\n -> \n in PNG
    # PNG magic: 89 50 4E 47 ...
    if len(stdout) > 8 and stdout[:4] == b'\x89PNG':
        return stdout
    # Try to fix CRLF corruption
    fixed = stdout.replace(b'\r\n', b'\n')
    if len(fixed) > 8 and fixed[:4] == b'\x89PNG':
        return fixed
    return stdout  # return as-is and let caller handle


def tap(serial, x, y):
    """Send a tap event at (x, y) in device coordinates."""
    _run("-s", serial, "shell", "input", "tap", str(int(x)), str(int(y)))


def type_text(serial, text):
    """Type text on the device via ADB input text."""
    # Escape special shell characters
    safe = text.replace("\\", "\\\\").replace('"', '\\"').replace("'", "\\'")
    safe = safe.replace(" ", "%s").replace("&", "\\&").replace("|", "\\|")
    safe = safe.replace(";", "\\;").replace("<", "\\<").replace(">", "\\>")
    safe = safe.replace("(", "\\(").replace(")", "\\)")
    _run("-s", serial, "shell", "input", "text", safe)


def go_back(serial):
    """Send the Android Back key (keyevent 4)."""
    _run("-s", serial, "shell", "input", "keyevent", "4")


def press_enter(serial):
    """Send the Enter / Search key (keyevent 66)."""
    _run("-s", serial, "shell", "input", "keyevent", "66")


def clear_text(serial):
    """Select all and delete (useful before typing)."""
    _run("-s", serial, "shell", "input", "keyevent", "KEYCODE_CTRL_A")
    _run("-s", serial, "shell", "input", "keyevent", "KEYCODE_DEL")


def get_screen_size(serial):
    """Returns (width, height) of device screen, or (1080, 1920) as fallback."""
    stdout, _, rc = _run("-s", serial, "shell", "wm", "size")
    if rc == 0:
        text = stdout.decode("utf-8", errors="replace")
        for line in text.splitlines():
            if "Physical size" in line or "Override size" in line or "size:" in line.lower():
                try:
                    size_part = line.split(":")[-1].strip()
                    w, h = size_part.split("x")
                    return int(w.strip()), int(h.strip())
                except:
                    pass
    return 1080, 1920
