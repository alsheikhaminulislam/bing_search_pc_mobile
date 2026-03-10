"""
automation.py — Micro-task automation engine.
Steps per keyword:
  1. Tap the saved search box location
  2. Clear existing text
  3. Type the keyword
  4. (Optional) Press Enter/Search key
  5. Wait `wait_after_type` seconds (user-configurable)
  6. Press Back
  7. Wait `wait_after_back` seconds (user-configurable)
  8. Repeat for next keyword
"""

import threading
import time
import adb_helper


class AutomationEngine:
    def __init__(self):
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self.log_callback = None        # callable(str) for GUI log
        self.progress_callback = None   # callable(current_idx, total)
        self._running = False

    def _log(self, msg: str):
        if self.log_callback:
            self.log_callback(msg)

    def start(
        self,
        serial: str,
        tap_x: int,
        tap_y: int,
        keywords: list,
        press_enter: bool = True,
        wait_after_type: float = 0.45,
        wait_after_back: float = 0.30,
        tap_settle: float = 0.30,
    ):
        if self._running:
            return
        self._stop_event.clear()
        self._running = True
        self._thread = threading.Thread(
            target=self._run,
            args=(serial, tap_x, tap_y, keywords,
                  press_enter, wait_after_type, wait_after_back, tap_settle),
            daemon=True,
        )
        self._thread.start()

    def stop(self):
        self._stop_event.set()
        self._running = False

    def is_running(self):
        return self._running

    def _run(self, serial, tap_x, tap_y, keywords,
             do_enter, wait_after_type, wait_after_back, tap_settle):
        total = len(keywords)
        self._log(f"[Auto] Starting — {total} keywords | "
                  f"enter={do_enter} | wait_type={wait_after_type}s | wait_back={wait_after_back}s")

        for i, kw in enumerate(keywords):
            if self._stop_event.is_set():
                self._log("[Auto] Stopped by user.")
                break
            kw = kw.strip()
            if not kw:
                continue

            self._log(f"[Auto] [{i+1}/{total}] Tapping search box …")
            adb_helper.tap(serial, tap_x, tap_y)
            time.sleep(tap_settle)

            if self._stop_event.is_set():
                break

            adb_helper.clear_text(serial)
            time.sleep(0.1)

            self._log(f"[Auto] [{i+1}/{total}] Typing: {kw}")
            adb_helper.type_text(serial, kw)
            time.sleep(0.15)

            if self._stop_event.is_set():
                break

            if do_enter:
                self._log(f"[Auto] [{i+1}/{total}] Pressing Enter/Search …")
                adb_helper.press_enter(serial)

            self._log(f"[Auto] [{i+1}/{total}] Waiting {wait_after_type}s …")
            time.sleep(wait_after_type)

            if self._stop_event.is_set():
                break

            self._log(f"[Auto] [{i+1}/{total}] Going back …")
            adb_helper.go_back(serial)
            time.sleep(wait_after_back)

            if self.progress_callback:
                self.progress_callback(i + 1, total)

        if not self._stop_event.is_set():
            self._log("[Auto] ✅ All keywords done!")
        self._running = False
