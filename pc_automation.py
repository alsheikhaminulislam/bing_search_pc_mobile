"""
pc_automation.py — PC-side keyword automation using pyautogui.

Steps per keyword:
  1. Click the saved PC screen location (search box)
  2. Type the keyword
  3. (Optional) Press Enter to search
  4. Wait `wait_after_type` seconds
  5. Ctrl+A  →  Backspace  (clear text)
  6. Wait `wait_after_clear` seconds cooldown
  7. Repeat for next keyword
"""

import threading
import time
import pyautogui

# Safety: allow moving mouse to corner to abort
pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.05   # tiny default pause between pyautogui calls


class PCAutoEngine:
    def __init__(self):
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self.log_callback = None        # callable(str)
        self.progress_callback = None   # callable(cur, total)
        self._running = False

    def _log(self, msg: str):
        if self.log_callback:
            self.log_callback(msg)

    def start(
        self,
        x: int,
        y: int,
        keywords: list,
        press_enter: bool = True,
        wait_after_type: float = 0.45,
        wait_after_clear: float = 0.30,
        click_settle: float = 0.20,
    ):
        if self._running:
            return
        self._stop_event.clear()
        self._running = True
        self._thread = threading.Thread(
            target=self._run,
            args=(x, y, keywords, press_enter,
                  wait_after_type, wait_after_clear, click_settle),
            daemon=True,
        )
        self._thread.start()

    def stop(self):
        self._stop_event.set()
        self._running = False

    def is_running(self):
        return self._running

    def _run(self, x, y, keywords, do_enter,
             wait_after_type, wait_after_clear, click_settle):
        total = len(keywords)
        self._log(
            f"[PC] Starting — {total} keywords | "
            f"enter={do_enter} | wait_type={wait_after_type}s | wait_clear={wait_after_clear}s"
        )

        for i, kw in enumerate(keywords):
            if self._stop_event.is_set():
                self._log("[PC] Stopped by user.")
                break
            kw = kw.strip()
            if not kw:
                continue

            self._log(f"[PC] [{i+1}/{total}] Clicking ({x}, {y}) …")
            try:
                pyautogui.click(x, y)
            except Exception as e:
                self._log(f"[PC] Click error: {e}")
                break
            time.sleep(click_settle)

            if self._stop_event.is_set():
                break

            self._log(f"[PC] [{i+1}/{total}] Typing: {kw}")
            try:
                pyautogui.typewrite(kw, interval=0.04)
            except Exception as e:
                self._log(f"[PC] Type error: {e}")
                break

            if self._stop_event.is_set():
                break

            if do_enter:
                self._log(f"[PC] [{i+1}/{total}] Pressing Enter …")
                pyautogui.press("enter")

            self._log(f"[PC] [{i+1}/{total}] Waiting {wait_after_type}s …")
            time.sleep(wait_after_type)

            if self._stop_event.is_set():
                break

            # Clear: click to focus → Ctrl+A → Backspace
            self._log(f"[PC] [{i+1}/{total}] Clicking to refocus …")
            pyautogui.click(x, y)
            time.sleep(0.10)
            self._log(f"[PC] [{i+1}/{total}] Clearing (Ctrl+A → Backspace) …")
            pyautogui.hotkey("ctrl", "a")
            time.sleep(0.05)
            pyautogui.press("backspace")
            time.sleep(wait_after_clear)

            if self.progress_callback:
                self.progress_callback(i + 1, total)

        if not self._stop_event.is_set():
            self._log("[PC] ✅ All keywords done!")
        self._running = False


def capture_mouse_position_after(delay: float, callback):
    """
    Wait `delay` seconds then capture current mouse position
    and call callback(x, y).
    """
    def _worker():
        time.sleep(delay)
        x, y = pyautogui.position()
        callback(x, y)
    t = threading.Thread(target=_worker, daemon=True)
    t.start()
