"""
screen_mirror.py — Captures phone screen frames in a background thread
and exposes them as a Pillow Image for the GUI to display.
"""

import threading
import time
import io
from PIL import Image
import adb_helper


class ScreenMirror:
    def __init__(self, fps=4):
        self._serial = None
        self._fps = fps
        self._interval = 1.0 / fps
        self._thread = None
        self._running = False
        self._lock = threading.Lock()
        self._frame: Image.Image | None = None
        self._error = ""
        self._phone_w = 1080
        self._phone_h = 1920

    def start(self, serial: str):
        self.stop()
        self._serial = serial
        w, h = adb_helper.get_screen_size(serial)
        self._phone_w = w
        self._phone_h = h
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False
        if self._thread:
            self._thread.join(timeout=3)
            self._thread = None
        with self._lock:
            self._frame = None

    def _loop(self):
        while self._running:
            t0 = time.time()
            try:
                png_bytes = adb_helper.capture_screen(self._serial)
                if png_bytes:
                    img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
                    with self._lock:
                        self._frame = img
                        self._error = ""
                else:
                    with self._lock:
                        self._error = "Screen capture returned empty data."
            except Exception as e:
                with self._lock:
                    self._error = str(e)
            elapsed = time.time() - t0
            sleep_time = self._interval - elapsed
            if sleep_time > 0:
                time.sleep(sleep_time)

    def get_frame(self) -> Image.Image | None:
        """Returns the latest captured frame (PIL Image) or None."""
        with self._lock:
            return self._frame.copy() if self._frame else None

    def get_error(self) -> str:
        with self._lock:
            return self._error

    def get_phone_size(self):
        return self._phone_w, self._phone_h

    @property
    def is_running(self):
        return self._running
