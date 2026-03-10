"""
main.py — ADB Phone Controller GUI  +  PC Automation Mode
Two tabs:
  📱 Phone Mode  — ADB phone control + screen mirror
  💻 PC Mode     — Click saved PC location, type keyword, Enter, wait, Ctrl+A+Backspace, repeat
"""

import os
import sys
import threading
import time
import json

import pygame
import imgui
import imgui.integrations.pygame as imgui_pygame
from OpenGL import GL
from PIL import Image

import adb_helper
from screen_mirror import ScreenMirror
from automation import AutomationEngine
from pc_automation import PCAutoEngine, capture_mouse_position_after

# ─── Constants ───────────────────────────────────────────────────────────────
WIN_W, WIN_H = 1280, 760
SIDEBAR_W     = 290
PREVIEW_PANEL_W = WIN_W - SIDEBAR_W * 2
DARK_BG  = (0.08, 0.09, 0.12, 1.0)
ACCENT   = (0.18, 0.52, 0.98, 1.0)
GREEN    = (0.20, 0.82, 0.51, 1.0)
RED      = (0.92, 0.30, 0.30, 1.0)
YELLOW   = (0.98, 0.82, 0.18, 1.0)
CYAN     = (0.18, 0.88, 0.98, 1.0)
APP_TITLE = "ADB Phone Controller  |  PC Automation"

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(_SCRIPT_DIR, "config.json")

# ─── Config ──────────────────────────────────────────────────────────────────

def load_config() -> dict:
    d = {
        "tap_x": None, "tap_y": None,
        "press_enter": True,
        "wait_after_type": 0.45,
        "wait_after_back": 0.30,
        "tap_settle": 0.30,
        "keywords": "",
        # PC mode
        "pc_x": None, "pc_y": None,
        "pc_press_enter": True,
        "pc_wait_after_type": 0.45,
        "pc_wait_after_clear": 0.30,
        "pc_click_settle": 0.20,
        "pc_keywords": "",
        "active_tab": 0,
    }
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                d.update(json.load(f))
        except Exception:
            pass
    return d


def save_config(cfg: dict):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except Exception:
        pass

# ─── OpenGL helpers ──────────────────────────────────────────────────────────

def create_texture():
    tid = GL.glGenTextures(1)
    GL.glBindTexture(GL.GL_TEXTURE_2D, tid)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
    GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
    return tid

def upload_texture(tid, img: Image.Image):
    data = img.tobytes("raw", "RGB")
    GL.glBindTexture(GL.GL_TEXTURE_2D, tid)
    GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGB,
                    img.width, img.height, 0,
                    GL.GL_RGB, GL.GL_UNSIGNED_BYTE, data)
    GL.glBindTexture(GL.GL_TEXTURE_2D, 0)

# ─── App State ────────────────────────────────────────────────────────────────

class AppState:
    def __init__(self):
        cfg = load_config()

        # ── Phone ──────────────────────────────────────────────────────────
        self.adb_started   = False
        self.adb_message   = ""
        self.devices       = []
        self.sel_dev_idx   = 0
        self.connected_serial = ""

        self.mirror  = ScreenMirror(fps=4)
        self.tex_id  = None
        self.tex_w   = 1
        self.tex_h   = 1
        self.phone_w = 1080
        self.phone_h = 1920

        self.set_location_mode = False
        self.tap_x: int | None = cfg.get("tap_x")
        self.tap_y: int | None = cfg.get("tap_y")

        self.do_press_enter  = bool(cfg.get("press_enter", True))
        self.wait_after_type = float(cfg.get("wait_after_type", 0.45))
        self.wait_after_back = float(cfg.get("wait_after_back", 0.30))
        self.tap_settle      = float(cfg.get("tap_settle",      0.30))

        kw_phone = cfg.get("keywords", "")
        self.phone_kw_buf = bytearray(8192)
        enc = kw_phone.encode("utf-8", errors="replace")
        self.phone_kw_buf[:len(enc)] = enc

        self.phone_engine = AutomationEngine()
        self.phone_engine.log_callback = self._on_log
        self.phone_engine.progress_callback = self._on_phone_progress
        self.phone_progress = (0, 0)

        self.preview_rect = (0, 0, 0, 0)

        # ── PC ─────────────────────────────────────────────────────────────
        self.pc_x: int | None = cfg.get("pc_x")
        self.pc_y: int | None = cfg.get("pc_y")

        self.pc_do_enter      = bool(cfg.get("pc_press_enter",   True))
        self.pc_wait_type     = float(cfg.get("pc_wait_after_type",  0.45))
        self.pc_wait_clear    = float(cfg.get("pc_wait_after_clear", 0.30))
        self.pc_click_settle  = float(cfg.get("pc_click_settle",     0.20))

        pc_kw = cfg.get("pc_keywords", "")
        self.pc_kw_buf = bytearray(8192)
        enc2 = pc_kw.encode("utf-8", errors="replace")
        self.pc_kw_buf[:len(enc2)] = enc2

        self.pc_engine = PCAutoEngine()
        self.pc_engine.log_callback = self._on_log
        self.pc_engine.progress_callback = self._on_pc_progress
        self.pc_progress = (0, 0)

        # Countdown capture
        self.pc_capture_countdown = 0.0   # time.time() of when capture starts
        self.pc_capture_delay     = 3.0   # seconds
        self.pc_capturing         = False

        # ── Shared ─────────────────────────────────────────────────────────
        self.active_tab      = int(cfg.get("active_tab", 0))  # 0=Phone, 1=PC
        self.log_lines       = []
        self._log_lock       = threading.Lock()
        self._saved_timer    = 0.0

    # ── Callbacks ─────────────────────────────────────────────────────────
    def _on_log(self, msg):
        with self._log_lock:
            ts = time.strftime("%H:%M:%S")
            self.log_lines.append(f"[{ts}] {msg}")
            if len(self.log_lines) > 200:
                self.log_lines = self.log_lines[-200:]

    def push_log(self, msg): self._on_log(msg)
    def _on_phone_progress(self, c, t): self.phone_progress = (c, t)
    def _on_pc_progress(self, c, t):    self.pc_progress    = (c, t)

    # ── Helpers ────────────────────────────────────────────────────────────
    def get_phone_keywords(self):
        raw = bytes(self.phone_kw_buf).decode("utf-8", errors="replace").rstrip("\x00")
        return [l.strip() for l in raw.splitlines() if l.strip()]

    def get_pc_keywords(self):
        raw = bytes(self.pc_kw_buf).decode("utf-8", errors="replace").rstrip("\x00")
        return [l.strip() for l in raw.splitlines() if l.strip()]

    def connect_device(self, serial):
        self.connected_serial = serial
        self.mirror.start(serial)
        pw, ph = self.mirror.get_phone_size()
        self.phone_w, self.phone_h = pw, ph
        self.push_log(f"Connected to {serial} ({pw}×{ph})")

    def disconnect(self):
        self.mirror.stop()
        self.connected_serial = ""
        self.push_log("Disconnected.")

    def screen_to_phone(self, sx, sy, px, py, pw, ph):
        rx = max(0.0, min(1.0, (sx - px) / pw))
        ry = max(0.0, min(1.0, (sy - py) / ph))
        return int(rx * self.phone_w), int(ry * self.phone_h)

    def start_pc_capture(self):
        """Start a countdown; after pc_capture_delay seconds, capture mouse position."""
        self.pc_capturing = True
        self.pc_capture_countdown = time.time()
        def _done(x, y):
            self.pc_x, self.pc_y = x, y
            self.pc_capturing = False
            self.push_log(f"PC location saved: ({x}, {y})")
            self.save_config_now()
        capture_mouse_position_after(self.pc_capture_delay, _done)

    def save_config_now(self):
        phone_kw = bytes(self.phone_kw_buf).decode("utf-8", errors="replace").rstrip("\x00")
        pc_kw    = bytes(self.pc_kw_buf   ).decode("utf-8", errors="replace").rstrip("\x00")
        cfg = {
            "tap_x": self.tap_x, "tap_y": self.tap_y,
            "press_enter": self.do_press_enter,
            "wait_after_type": round(self.wait_after_type, 3),
            "wait_after_back": round(self.wait_after_back, 3),
            "tap_settle":      round(self.tap_settle,      3),
            "keywords": phone_kw,
            "pc_x": self.pc_x, "pc_y": self.pc_y,
            "pc_press_enter":    self.pc_do_enter,
            "pc_wait_after_type":  round(self.pc_wait_type,    3),
            "pc_wait_after_clear": round(self.pc_wait_clear,   3),
            "pc_click_settle":     round(self.pc_click_settle, 3),
            "pc_keywords": pc_kw,
            "active_tab": self.active_tab,
        }
        save_config(cfg)
        self._saved_timer = time.time()
        self.push_log(f"✅ Config saved → config.json")


# ─── Style helpers ────────────────────────────────────────────────────────────

def _btn3(r, g, b):
    imgui.push_style_color(imgui.COLOR_BUTTON,         r,       g,       b,       1.0)
    imgui.push_style_color(imgui.COLOR_BUTTON_HOVERED, min(r+0.12,1), min(g+0.12,1), min(b+0.12,1), 1.0)
    imgui.push_style_color(imgui.COLOR_BUTTON_ACTIVE,  max(r-0.10,0), max(g-0.10,0), max(b-0.10,0), 1.0)

def push_accent_btn(): _btn3(0.18, 0.52, 0.98)
def push_green_btn():  _btn3(0.18, 0.70, 0.45)
def push_red_btn():    _btn3(0.80, 0.20, 0.20)
def push_yellow_btn(): _btn3(0.70, 0.58, 0.08)
def push_cyan_btn():   _btn3(0.08, 0.65, 0.78)


# ─── Shared widgets ───────────────────────────────────────────────────────────

def _save_btn(state: AppState):
    push_yellow_btn()
    if imgui.button("💾 Save Config", width=-1):
        state.save_config_now()
    imgui.pop_style_color(3)
    if state._saved_timer > 0 and (time.time() - state._saved_timer) < 2.0:
        imgui.push_style_color(imgui.COLOR_TEXT, *GREEN)
        imgui.text("✅ Saved!")
        imgui.pop_style_color()


def _keyword_box(state: AppState, buf_attr: str, label_prefix: str):
    """Draw keyword multiline input. Returns list of keywords."""
    buf    = getattr(state, buf_attr)
    imgui.push_style_color(imgui.COLOR_TEXT, *YELLOW)
    imgui.text(f"📋 {label_prefix} Keywords")
    imgui.pop_style_color()
    imgui.push_style_color(imgui.COLOR_TEXT, 0.55, 0.55, 0.55, 1.0)
    imgui.text("One keyword per line:")
    imgui.pop_style_color()
    imgui.spacing()
    imgui.push_style_color(imgui.COLOR_FRAME_BACKGROUND, 0.06, 0.07, 0.10, 1.0)
    changed, val = imgui.input_text_multiline(
        f"##{buf_attr}", bytes(buf).decode("utf-8", errors="replace").rstrip("\x00"),
        buffer_length=8192, width=-1, height=130,
    )
    imgui.pop_style_color()
    if changed:
        enc = val.encode("utf-8", errors="replace")
        buf[:len(enc)] = enc
        buf[len(enc):] = b"\x00" * (8192 - len(enc))
    kws = [l.strip() for l in bytes(buf).decode("utf-8", errors="replace").rstrip("\x00").splitlines() if l.strip()]
    imgui.push_style_color(imgui.COLOR_TEXT, 0.5, 0.5, 0.5, 1.0)
    imgui.text(f"{len(kws)} keyword(s)")
    imgui.pop_style_color()
    return kws


def _log_panel(state: AppState):
    imgui.push_style_color(imgui.COLOR_TEXT, *YELLOW)
    imgui.text("📝 Log")
    imgui.pop_style_color()
    imgui.push_style_color(imgui.COLOR_CHILD_BACKGROUND, 0.06, 0.07, 0.10, 1.0)
    imgui.begin_child("##log", width=-1, height=-1, border=True)
    imgui.pop_style_color()
    with state._log_lock:
        lines = list(state.log_lines)
    imgui.push_style_color(imgui.COLOR_TEXT, 0.82, 0.82, 0.82, 1.0)
    for ln in lines:
        imgui.text_wrapped(ln)
    imgui.pop_style_color()
    if imgui.get_scroll_y() >= imgui.get_scroll_max_y() - 20:
        imgui.set_scroll_here_y(1.0)
    imgui.end_child()


def _timing_slider(label, id, val, lo, hi):
    imgui.push_style_color(imgui.COLOR_TEXT, 0.70, 0.70, 0.70, 1.0)
    imgui.text(label)
    imgui.pop_style_color()
    imgui.push_item_width(-1)
    changed, new_val = imgui.slider_float(id, val, lo, hi, format="%.2f s")
    imgui.pop_item_width()
    imgui.spacing()
    return new_val


def _progress_and_start_stop(engine, progress_attr, can_start, start_fn, state):
    cur, total = getattr(state, progress_attr)
    if total > 0:
        imgui.progress_bar(cur / total, (-1, 0), f"{cur}/{total}")
        imgui.spacing()

    if not engine.is_running():
        push_green_btn()
        if not can_start:
            imgui.push_style_color(imgui.COLOR_TEXT, 0.5, 0.5, 0.5, 1.0)
        label = "▶ Start Automation"
        if imgui.button(label, width=-1) and can_start:
            start_fn()
        if not can_start:
            imgui.pop_style_color()
        imgui.pop_style_color(3)
    else:
        imgui.push_style_color(imgui.COLOR_TEXT, *GREEN)
        imgui.text("● Running …")
        imgui.pop_style_color()
        push_red_btn()
        if imgui.button("⏹ Stop", width=-1):
            engine.stop()
        imgui.pop_style_color(3)


# ─── Left panel (shared: tabs + ADB + device list) ────────────────────────────

def draw_left_panel(state: AppState):
    imgui.set_next_window_position(0, 0)
    imgui.set_next_window_size(SIDEBAR_W, WIN_H)
    flags = (imgui.WINDOW_NO_TITLE_BAR | imgui.WINDOW_NO_RESIZE |
             imgui.WINDOW_NO_MOVE | imgui.WINDOW_NO_COLLAPSE)
    imgui.push_style_color(imgui.COLOR_WINDOW_BACKGROUND, 0.10, 0.11, 0.15, 1.0)
    imgui.begin("##left", flags=flags)
    imgui.pop_style_color()

    # ── Mode Tab Bar ─────────────────────────────────────────────────────
    imgui.push_style_color(imgui.COLOR_TAB,        0.12, 0.14, 0.18, 1.0)
    imgui.push_style_color(imgui.COLOR_TAB_HOVERED,*ACCENT)
    imgui.push_style_color(imgui.COLOR_TAB_ACTIVE, 0.18, 0.52, 0.98, 1.0)
    if imgui.begin_tab_bar("##mode_tabs"):
        if imgui.begin_tab_item("📱 Phone")[0]:
            if state.active_tab != 0:
                state.active_tab = 0
            imgui.end_tab_item()
        if imgui.begin_tab_item("💻 PC")[0]:
            if state.active_tab != 1:
                state.active_tab = 1
            imgui.end_tab_item()
        imgui.end_tab_bar()
    imgui.pop_style_color(3)
    imgui.spacing()
    imgui.separator()
    imgui.spacing()

    if state.active_tab == 0:
        # ── Phone: ADB + Devices ─────────────────────────────────────────
        imgui.text("ADB Server")
        if not state.adb_started:
            push_accent_btn()
            if imgui.button("▶ Start ADB Server", width=-1):
                ok, msg = adb_helper.start_server()
                state.adb_started = ok
                state.adb_message = msg
                state.push_log(msg)
                if ok:
                    state.devices = adb_helper.list_devices()
            imgui.pop_style_color(3)
        else:
            imgui.push_style_color(imgui.COLOR_TEXT, *GREEN)
            imgui.text("● Server running")
            imgui.pop_style_color()

        if state.adb_message:
            imgui.push_style_color(imgui.COLOR_TEXT, 0.65, 0.65, 0.65, 1.0)
            imgui.text_wrapped(state.adb_message)
            imgui.pop_style_color()

        imgui.spacing(); imgui.separator(); imgui.spacing()
        imgui.text("Connected Phones")
        imgui.spacing()

        push_accent_btn()
        if imgui.button("🔄 Refresh Devices", width=-1):
            state.devices = adb_helper.list_devices()
            state.push_log(f"Found {len(state.devices)} device(s).")
        imgui.pop_style_color(3)
        imgui.spacing()

        if not state.devices:
            imgui.push_style_color(imgui.COLOR_TEXT, 0.55, 0.55, 0.55, 1.0)
            imgui.text_wrapped("No devices found.\nConnect via USB with USB Debugging on.")
            imgui.pop_style_color()
        else:
            for i, dev in enumerate(state.devices):
                lbl = f"{dev['model'] or dev['serial']}\n{dev['serial']} [{dev['state']}]"
                is_sel = (i == state.sel_dev_idx)
                if is_sel:
                    imgui.push_style_color(imgui.COLOR_HEADER, *ACCENT)
                    imgui.push_style_color(imgui.COLOR_HEADER_HOVERED, 0.28, 0.62, 1.0, 1.0)
                clicked, _ = imgui.selectable(lbl, is_sel, height=40)
                if is_sel:
                    imgui.pop_style_color(2)
                if clicked:
                    state.sel_dev_idx = i

            imgui.spacing()
            sel = state.devices[state.sel_dev_idx] if state.devices else None
            if sel:
                is_conn = (state.connected_serial == sel["serial"])
                if not is_conn:
                    push_green_btn()
                    if imgui.button("🔌 Connect", width=-1):
                        state.connect_device(sel["serial"])
                    imgui.pop_style_color(3)
                else:
                    imgui.push_style_color(imgui.COLOR_TEXT, *GREEN)
                    imgui.text("● Connected")
                    imgui.pop_style_color()
                    push_red_btn()
                    if imgui.button("⏏ Disconnect", width=-1):
                        state.disconnect()
                    imgui.pop_style_color(3)

    else:  # PC tab left panel info
        imgui.push_style_color(imgui.COLOR_TEXT, *CYAN)
        imgui.text("💻 PC Automation Mode")
        imgui.pop_style_color()
        imgui.spacing()
        imgui.push_style_color(imgui.COLOR_TEXT, 0.60, 0.60, 0.65, 1.0)
        imgui.text_wrapped(
            "This mode automates typing on YOUR PC.\n\n"
            "Steps per keyword:\n"
            "  1. Click saved location\n"
            "  2. Type keyword\n"
            "  3. Press Enter (optional)\n"
            "  4. Wait configured time\n"
            "  5. Ctrl+A → Backspace (clear)\n"
            "  6. Repeat\n\n"
            "⚠ Move mouse to top-left\ncorner to abort (failsafe)."
        )
        imgui.pop_style_color()

    imgui.end()


# ─── Right panel ─────────────────────────────────────────────────────────────

def draw_right_panel(state: AppState):
    x = SIDEBAR_W + PREVIEW_PANEL_W
    imgui.set_next_window_position(x, 0)
    imgui.set_next_window_size(SIDEBAR_W, WIN_H)
    flags = (imgui.WINDOW_NO_TITLE_BAR | imgui.WINDOW_NO_RESIZE |
             imgui.WINDOW_NO_MOVE | imgui.WINDOW_NO_COLLAPSE)
    imgui.push_style_color(imgui.COLOR_WINDOW_BACKGROUND, 0.10, 0.11, 0.15, 1.0)
    imgui.begin("##right", flags=flags)
    imgui.pop_style_color()

    if state.active_tab == 0:
        _draw_phone_right(state)
    else:
        _draw_pc_right(state)

    imgui.end()


def _draw_phone_right(state: AppState):
    # ── Location ──────────────────────────────────────────────────────────
    imgui.push_style_color(imgui.COLOR_TEXT, *YELLOW)
    imgui.text("📍 Phone Search Box Location")
    imgui.pop_style_color()
    imgui.separator(); imgui.spacing()

    if state.tap_x is not None:
        imgui.push_style_color(imgui.COLOR_TEXT, *GREEN)
        imgui.text(f"Saved: ({state.tap_x}, {state.tap_y})")
        imgui.pop_style_color()
    else:
        imgui.push_style_color(imgui.COLOR_TEXT, 0.60, 0.60, 0.60, 1.0)
        imgui.text("Not set — connect device first,\nthen click Set button.")
        imgui.pop_style_color()

    imgui.spacing()
    if state.set_location_mode:
        imgui.push_style_color(imgui.COLOR_TEXT, *YELLOW)
        imgui.text("🖱 Click on screen preview …")
        imgui.pop_style_color()
        push_red_btn()
        if imgui.button("Cancel", width=-1): state.set_location_mode = False
        imgui.pop_style_color(3)
    else:
        push_accent_btn()
        can = bool(state.connected_serial)
        if not can: imgui.push_style_color(imgui.COLOR_TEXT, 0.5, 0.5, 0.5, 1.0)
        if imgui.button("📍 Set Search Box Location", width=-1) and can:
            state.set_location_mode = True
            state.push_log("Click on screen preview to set tap location.")
        if not can: imgui.pop_style_color()
        imgui.pop_style_color(3)

    imgui.spacing(); imgui.separator(); imgui.spacing()

    # ── Settings ──────────────────────────────────────────────────────────
    imgui.push_style_color(imgui.COLOR_TEXT, *YELLOW)
    imgui.text("⚙ Settings")
    imgui.pop_style_color()
    imgui.spacing()
    _, state.do_press_enter  = imgui.checkbox("Press Enter after typing", state.do_press_enter)
    imgui.spacing()
    state.wait_after_type = _timing_slider("Wait after typing (s):",  "##wt",  state.wait_after_type,  0.1, 5.0)
    state.wait_after_back = _timing_slider("Wait after Back key (s):", "##wb", state.wait_after_back, 0.1, 5.0)
    state.tap_settle      = _timing_slider("Tap settle delay (s):",    "##ts", state.tap_settle,       0.05, 2.0)
    _save_btn(state)

    imgui.spacing(); imgui.separator(); imgui.spacing()

    # ── Keywords ──────────────────────────────────────────────────────────
    kws = _keyword_box(state, "phone_kw_buf", "Phone")

    imgui.spacing(); imgui.separator(); imgui.spacing()

    # ── Automation ────────────────────────────────────────────────────────
    imgui.push_style_color(imgui.COLOR_TEXT, *YELLOW)
    imgui.text("🤖 Automation")
    imgui.pop_style_color()
    imgui.spacing()

    can_start = bool(state.connected_serial) and state.tap_x is not None and len(kws) > 0

    def _start_phone():
        state.phone_progress = (0, len(kws))
        state.phone_engine.start(
            serial=state.connected_serial,
            tap_x=state.tap_x, tap_y=state.tap_y,
            keywords=kws,
            press_enter=state.do_press_enter,
            wait_after_type=state.wait_after_type,
            wait_after_back=state.wait_after_back,
            tap_settle=state.tap_settle,
        )

    _progress_and_start_stop(state.phone_engine, "phone_progress", can_start, _start_phone, state)

    if not can_start and not state.phone_engine.is_running():
        imgui.push_style_color(imgui.COLOR_TEXT, 0.50, 0.50, 0.50, 1.0)
        hints = []
        if not state.connected_serial: hints.append("• Connect a device")
        if state.tap_x is None:        hints.append("• Set search box location")
        if not kws:                    hints.append("• Add keywords")
        imgui.text_wrapped("\n".join(hints))
        imgui.pop_style_color()

    imgui.spacing(); imgui.separator(); imgui.spacing()
    _log_panel(state)


def _draw_pc_right(state: AppState):
    # ── PC Location ───────────────────────────────────────────────────────
    imgui.push_style_color(imgui.COLOR_TEXT, *CYAN)
    imgui.text("🖱 PC Search Box Location")
    imgui.pop_style_color()
    imgui.separator(); imgui.spacing()

    if state.pc_x is not None:
        imgui.push_style_color(imgui.COLOR_TEXT, *GREEN)
        imgui.text(f"Saved: ({state.pc_x}, {state.pc_y})")
        imgui.pop_style_color()
    else:
        imgui.push_style_color(imgui.COLOR_TEXT, 0.60, 0.60, 0.60, 1.0)
        imgui.text("Not set yet.")
        imgui.pop_style_color()

    imgui.spacing()

    if state.pc_capturing:
        elapsed  = time.time() - state.pc_capture_countdown
        remain   = max(0.0, state.pc_capture_delay - elapsed)
        imgui.push_style_color(imgui.COLOR_TEXT, *YELLOW)
        imgui.text(f"⏳ Move mouse to the search box … {remain:.1f}s")
        imgui.pop_style_color()
        imgui.progress_bar(elapsed / state.pc_capture_delay, (-1, 0), "")
    else:
        push_cyan_btn()
        if imgui.button("🖱 Capture PC Location (3s)", width=-1):
            state.push_log("Move your mouse to the search box on your PC screen in 3s …")
            state.start_pc_capture()
        imgui.pop_style_color(3)
        imgui.push_style_color(imgui.COLOR_TEXT, 0.5, 0.5, 0.5, 1.0)
        imgui.text_wrapped("Click button, then hover mouse\nover the search box within 3s.")
        imgui.pop_style_color()

    imgui.spacing(); imgui.separator(); imgui.spacing()

    # ── Settings ──────────────────────────────────────────────────────────
    imgui.push_style_color(imgui.COLOR_TEXT, *CYAN)
    imgui.text("⚙ PC Automation Settings")
    imgui.pop_style_color()
    imgui.spacing()

    _, state.pc_do_enter   = imgui.checkbox("Press Enter after typing##pc", state.pc_do_enter)
    imgui.spacing()
    state.pc_wait_type   = _timing_slider("Wait after typing (s):",  "##pc_wt",  state.pc_wait_type,   0.1, 10.0)
    state.pc_wait_clear  = _timing_slider("Wait after clearing (s):", "##pc_wc",  state.pc_wait_clear,  0.1, 5.0)
    state.pc_click_settle= _timing_slider("Click settle delay (s):",  "##pc_cs",  state.pc_click_settle,0.05, 2.0)
    _save_btn(state)

    imgui.spacing(); imgui.separator(); imgui.spacing()

    # ── Keywords ──────────────────────────────────────────────────────────
    kws = _keyword_box(state, "pc_kw_buf", "PC")

    imgui.spacing(); imgui.separator(); imgui.spacing()

    # ── Automation ────────────────────────────────────────────────────────
    imgui.push_style_color(imgui.COLOR_TEXT, *CYAN)
    imgui.text("🤖 PC Automation")
    imgui.pop_style_color()
    imgui.spacing()

    can_start = state.pc_x is not None and len(kws) > 0

    def _start_pc():
        state.pc_progress = (0, len(kws))
        state.pc_engine.start(
            x=state.pc_x, y=state.pc_y,
            keywords=kws,
            press_enter=state.pc_do_enter,
            wait_after_type=state.pc_wait_type,
            wait_after_clear=state.pc_wait_clear,
            click_settle=state.pc_click_settle,
        )

    _progress_and_start_stop(state.pc_engine, "pc_progress", can_start, _start_pc, state)

    if not can_start and not state.pc_engine.is_running():
        imgui.push_style_color(imgui.COLOR_TEXT, 0.50, 0.50, 0.50, 1.0)
        hints = []
        if state.pc_x is None: hints.append("• Capture PC location")
        if not kws:             hints.append("• Add keywords")
        imgui.text_wrapped("\n".join(hints))
        imgui.pop_style_color()

    imgui.spacing(); imgui.separator(); imgui.spacing()
    _log_panel(state)


# ─── Center panel ─────────────────────────────────────────────────────────────

def draw_center_panel(state: AppState, mouse_clicked: bool, mouse_pos: tuple):
    imgui.set_next_window_position(SIDEBAR_W, 0)
    imgui.set_next_window_size(PREVIEW_PANEL_W, WIN_H)
    flags = (imgui.WINDOW_NO_TITLE_BAR | imgui.WINDOW_NO_RESIZE |
             imgui.WINDOW_NO_MOVE | imgui.WINDOW_NO_COLLAPSE |
             imgui.WINDOW_NO_SCROLLBAR)
    imgui.push_style_color(imgui.COLOR_WINDOW_BACKGROUND, *DARK_BG)
    imgui.push_style_var(imgui.STYLE_WINDOW_PADDING, (0, 0))
    imgui.begin("##center", flags=flags)
    imgui.pop_style_color()
    imgui.pop_style_var()

    win_x, win_y = imgui.get_window_position()
    win_w, win_h = imgui.get_window_size()

    if state.active_tab == 1:
        # PC mode: show instructions / status in center
        _draw_pc_center(state, win_w, win_h)
        imgui.end()
        return

    # ── Phone screen preview ───────────────────────────────────────────────
    if not state.connected_serial:
        imgui.set_cursor_pos((win_w * 0.20, win_h * 0.45))
        imgui.push_style_color(imgui.COLOR_TEXT, 0.3, 0.3, 0.35, 1.0)
        imgui.text("Connect a device to see the screen preview")
        imgui.pop_style_color()
    else:
        frame = state.mirror.get_frame()
        err   = state.mirror.get_error()

        if frame is not None:
            if state.tex_id is None:
                state.tex_id = create_texture()
            state.tex_w = frame.width
            state.tex_h = frame.height
            upload_texture(state.tex_id, frame)

        if state.tex_id is not None:
            avail_w = win_w - 4
            avail_h = win_h - 4
            pa = state.phone_w / state.phone_h
            aa = avail_w / avail_h
            if pa < aa:
                img_h = avail_h; img_w = int(img_h * pa)
            else:
                img_w = avail_w; img_h = int(img_w / pa)
            off_x = (win_w - img_w) // 2
            off_y = (win_h - img_h) // 2
            imgui.set_cursor_pos((off_x, off_y))
            imgui.image(state.tex_id, img_w, img_h)

            state.preview_rect = (win_x + off_x, win_y + off_y, img_w, img_h)

            # click-to-save
            if state.set_location_mode and mouse_clicked:
                mx, my = mouse_pos
                px, py, pw, ph = state.preview_rect
                if px <= mx <= px + pw and py <= my <= py + ph:
                    tx, ty = state.screen_to_phone(mx, my, px, py, pw, ph)
                    state.tap_x = tx; state.tap_y = ty
                    state.set_location_mode = False
                    state.push_log(f"Phone tap location saved: ({tx}, {ty})")
                    state.save_config_now()

            # crosshair
            if state.tap_x is not None:
                px, py, pw, ph = state.preview_rect
                cx = int(px + (state.tap_x / state.phone_w) * pw)
                cy = int(py + (state.tap_y / state.phone_h) * ph)
                dl = imgui.get_window_draw_list()
                col = imgui.get_color_u32_rgba(*YELLOW)
                dl.add_circle(cx, cy, 10, col, thickness=2)
                dl.add_line(cx-16, cy, cx+16, cy, col, thickness=1.5)
                dl.add_line(cx, cy-16, cx, cy+16, col, thickness=1.5)

            # overlay hint when setting
            if state.set_location_mode:
                px, py, pw, ph = state.preview_rect
                dl = imgui.get_window_draw_list()
                dl.add_rect_filled(px, py, px+pw, py+ph,
                                   imgui.get_color_u32_rgba(0.98, 0.82, 0.18, 0.18))
                dl.add_text(px + pw/2 - 110, py + ph/2 - 8,
                            imgui.get_color_u32_rgba(*YELLOW),
                            "Click here to save search box location")
        else:
            imgui.set_cursor_pos((win_w * 0.2, win_h * 0.45))
            if err:
                imgui.push_style_color(imgui.COLOR_TEXT, *RED)
                imgui.text_wrapped(f"Mirror error: {err}")
                imgui.pop_style_color()
            else:
                imgui.push_style_color(imgui.COLOR_TEXT, 0.4, 0.4, 0.5, 1.0)
                imgui.text("Waiting for first frame …")
                imgui.pop_style_color()

    imgui.end()


def _draw_pc_center(state: AppState, win_w, win_h):
    """PC mode center panel — show status box."""
    imgui.set_cursor_pos((win_w * 0.15, win_h * 0.30))
    imgui.push_style_color(imgui.COLOR_TEXT, *CYAN)
    imgui.text("💻 PC Automation Mode")
    imgui.pop_style_color()

    imgui.set_cursor_pos((win_w * 0.10, win_h * 0.40))
    imgui.push_style_color(imgui.COLOR_TEXT, 0.65, 0.65, 0.70, 1.0)

    if state.pc_engine.is_running():
        cur, total = state.pc_progress
        imgui.text(f"Running … keyword {cur}/{total}")
    elif state.pc_x is not None:
        imgui.text(
            f"Location ready: ({state.pc_x}, {state.pc_y})\n\n"
            "Set your keywords in the right panel\nand click ▶ Start Automation."
        )
    else:
        imgui.text(
            "Automation Steps:\n\n"
            "  1. Click  →  search box location\n"
            "  2. Type   →  keyword\n"
            "  3. Enter  →  trigger search\n"
            "  4. Wait   →  configurable delay\n"
            "  5. Ctrl+A →  select all\n"
            "  6. Backsp →  clear text\n"
            "  7. Repeat for next keyword\n\n"
            "Use the right panel to configure & start."
        )
    imgui.pop_style_color()


# ─── Theme ────────────────────────────────────────────────────────────────────

def apply_dark_theme():
    s = imgui.get_style()
    s.window_rounding    = 6.0
    s.frame_rounding     = 4.0
    s.scrollbar_rounding = 4.0
    s.grab_rounding      = 4.0
    s.item_spacing       = (8, 6)
    s.frame_padding      = (6, 4)
    s.window_padding     = (10, 10)
    c = s.colors
    c[imgui.COLOR_TEXT]                     = (0.92, 0.92, 0.92, 1.0)
    c[imgui.COLOR_TEXT_DISABLED]            = (0.44, 0.44, 0.44, 1.0)
    c[imgui.COLOR_WINDOW_BACKGROUND]        = (0.08, 0.09, 0.12, 1.0)
    c[imgui.COLOR_POPUP_BACKGROUND]         = (0.10, 0.11, 0.15, 1.0)
    c[imgui.COLOR_BORDER]                   = (0.20, 0.22, 0.30, 1.0)
    c[imgui.COLOR_FRAME_BACKGROUND]         = (0.12, 0.14, 0.18, 1.0)
    c[imgui.COLOR_FRAME_BACKGROUND_HOVERED] = (0.16, 0.18, 0.24, 1.0)
    c[imgui.COLOR_FRAME_BACKGROUND_ACTIVE]  = (0.20, 0.22, 0.30, 1.0)
    c[imgui.COLOR_TITLE_BACKGROUND_ACTIVE]  = (0.12, 0.14, 0.18, 1.0)
    c[imgui.COLOR_TITLE_BACKGROUND]         = (0.08, 0.09, 0.12, 1.0)
    c[imgui.COLOR_SCROLLBAR_BACKGROUND]     = (0.06, 0.07, 0.10, 1.0)
    c[imgui.COLOR_SCROLLBAR_GRAB]           = (0.24, 0.26, 0.34, 1.0)
    c[imgui.COLOR_SCROLLBAR_GRAB_HOVERED]   = (0.32, 0.34, 0.44, 1.0)
    c[imgui.COLOR_SCROLLBAR_GRAB_ACTIVE]    = (0.18, 0.52, 0.98, 1.0)
    c[imgui.COLOR_CHECK_MARK]               = (0.18, 0.52, 0.98, 1.0)
    c[imgui.COLOR_SLIDER_GRAB]              = (0.18, 0.52, 0.98, 1.0)
    c[imgui.COLOR_SLIDER_GRAB_ACTIVE]       = (0.28, 0.62, 1.00, 1.0)
    c[imgui.COLOR_BUTTON]                   = (0.18, 0.52, 0.98, 1.0)
    c[imgui.COLOR_BUTTON_HOVERED]           = (0.28, 0.62, 1.00, 1.0)
    c[imgui.COLOR_BUTTON_ACTIVE]            = (0.10, 0.40, 0.85, 1.0)
    c[imgui.COLOR_HEADER]                   = (0.18, 0.52, 0.98, 0.40)
    c[imgui.COLOR_HEADER_HOVERED]           = (0.18, 0.52, 0.98, 0.60)
    c[imgui.COLOR_HEADER_ACTIVE]            = (0.18, 0.52, 0.98, 0.80)
    c[imgui.COLOR_SEPARATOR]                = (0.20, 0.22, 0.30, 1.0)
    c[imgui.COLOR_RESIZE_GRIP]              = (0.18, 0.52, 0.98, 0.25)
    c[imgui.COLOR_RESIZE_GRIP_HOVERED]      = (0.18, 0.52, 0.98, 0.67)
    c[imgui.COLOR_RESIZE_GRIP_ACTIVE]       = (0.18, 0.52, 0.98, 0.95)
    c[imgui.COLOR_TAB]                      = (0.10, 0.12, 0.16, 1.0)
    c[imgui.COLOR_TAB_HOVERED]              = (0.18, 0.52, 0.98, 0.80)
    c[imgui.COLOR_TAB_ACTIVE]               = (0.18, 0.52, 0.98, 1.0)
    c[imgui.COLOR_PLOT_HISTOGRAM]           = (0.18, 0.52, 0.98, 1.0)
    c[imgui.COLOR_PLOT_HISTOGRAM_HOVERED]   = (0.28, 0.62, 1.00, 1.0)


# ─── Entry ────────────────────────────────────────────────────────────────────

def main():
    pygame.init()
    pygame.display.set_caption(APP_TITLE)
    pygame.display.set_mode((WIN_W, WIN_H),
                            pygame.DOUBLEBUF | pygame.OPENGL | pygame.RESIZABLE)

    imgui.create_context()
    impl = imgui_pygame.PygameRenderer()
    io = imgui.get_io()
    io.display_size = WIN_W, WIN_H
    apply_dark_theme()

    state = AppState()
    if state.tap_x is not None:
        state.push_log(f"Loaded phone tap location: ({state.tap_x}, {state.tap_y})")
    if state.pc_x is not None:
        state.push_log(f"Loaded PC click location: ({state.pc_x}, {state.pc_y})")

    clock = pygame.time.Clock()
    mouse_clicked = False
    mouse_pos = (0, 0)

    while True:
        mouse_clicked = False
        for event in pygame.event.get():
            impl.process_event(event)
            if event.type == pygame.QUIT:
                state.mirror.stop()
                state.phone_engine.stop()
                state.pc_engine.stop()
                pygame.quit()
                sys.exit()
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                mouse_clicked = True
                mouse_pos = event.pos

        impl.process_inputs()
        imgui.new_frame()

        draw_left_panel(state)
        draw_center_panel(state, mouse_clicked, mouse_pos)
        draw_right_panel(state)

        GL.glClearColor(*DARK_BG)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT)
        imgui.render()
        impl.render(imgui.get_draw_data())
        pygame.display.flip()
        clock.tick(30)


if __name__ == "__main__":
    main()
