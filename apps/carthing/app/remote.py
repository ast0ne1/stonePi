"""IR remote (F24): a USB receiver on the Pi (a Flirc) drives the panel and playback.

The Flirc is a USB keyboard: it was taught once (Flirc's own app, on a PC) to type a key for
each remote button. This module reads those keys straight from ``/dev/input/event*`` (plain
Python: no python-evdev, so nothing to compile on the Pi) and grabs the device, so the
presses never reach the Pi's console login.

Each key maps to a Car Thing action in the active config (``remote.keys``):

- Playback (``music:*`` / ``radio:*``) runs here on the Pi, so it works with the panel asleep
  or the Car Thing unplugged. The panel is told afterwards (toast, refresh).
- Everything else goes to the panel, which long-polls ``/remote/wait`` and runs it through
  the same path as its own buttons.

Linux only; elsewhere (run-dev on Windows) the reader never starts and ``press()`` stands in.
"""

from __future__ import annotations

import errno
import logging
import os
import select
import struct
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger("carthing.remote")

# USB vendors whose input devices we read. 20a0 = Flirc (Gen1 is 20a0:0001, Gen2 20a0:0006).
VENDORS = {v.strip().lower() for v in os.environ.get("CARTHING_REMOTE_VENDORS", "20a0").split(",") if v.strip()}
SYS_INPUT = Path("/sys/class/input")
RESCAN_S = 3.0
DEBOUNCE_S = 0.15
LEARN_S = 20.0
EVENT_TTL_S = 3.0  # the panel drops screen actions older than this (no replay after a reconnect)
MAX_EVENTS = 50

EV_KEY = 0x01
EVIOCGRAB = 0x40044590  # _IOW('E', 0x90, int)
_EVENT = struct.Struct("llHHi")  # struct input_event: timeval, type, code, value

# Linux key codes (input-event-codes.h) → names. Unknown codes become "KEY_<code>".
KEY_NAMES: dict[int, str] = {
    1: "KEY_ESC", 14: "KEY_BACKSPACE", 15: "KEY_TAB", 28: "KEY_ENTER", 57: "KEY_SPACE",
    12: "KEY_MINUS", 13: "KEY_EQUAL", 26: "KEY_LEFTBRACE", 27: "KEY_RIGHTBRACE", 39: "KEY_SEMICOLON",
    40: "KEY_APOSTROPHE", 41: "KEY_GRAVE", 43: "KEY_BACKSLASH", 51: "KEY_COMMA", 52: "KEY_DOT", 53: "KEY_SLASH",
    29: "KEY_LEFTCTRL", 42: "KEY_LEFTSHIFT", 54: "KEY_RIGHTSHIFT", 56: "KEY_LEFTALT", 58: "KEY_CAPSLOCK",
    97: "KEY_RIGHTCTRL", 100: "KEY_RIGHTALT", 125: "KEY_LEFTMETA", 126: "KEY_RIGHTMETA", 127: "KEY_COMPOSE",
    102: "KEY_HOME", 103: "KEY_UP", 104: "KEY_PAGEUP", 105: "KEY_LEFT", 106: "KEY_RIGHT", 107: "KEY_END",
    108: "KEY_DOWN", 109: "KEY_PAGEDOWN", 110: "KEY_INSERT", 111: "KEY_DELETE",
    113: "KEY_MUTE", 114: "KEY_VOLUMEDOWN", 115: "KEY_VOLUMEUP", 116: "KEY_POWER", 119: "KEY_PAUSE",
    128: "KEY_STOP", 139: "KEY_MENU", 142: "KEY_SLEEP", 143: "KEY_WAKEUP", 158: "KEY_BACK", 159: "KEY_FORWARD",
    161: "KEY_EJECTCD", 163: "KEY_NEXTSONG", 164: "KEY_PLAYPAUSE", 165: "KEY_PREVIOUSSONG", 166: "KEY_STOPCD",
    167: "KEY_RECORD", 168: "KEY_REWIND", 172: "KEY_HOMEPAGE", 173: "KEY_REFRESH", 174: "KEY_EXIT",
    200: "KEY_PLAYCD", 201: "KEY_PAUSECD", 207: "KEY_PLAY", 208: "KEY_FASTFORWARD", 217: "KEY_SEARCH",
    226: "KEY_MEDIA", 352: "KEY_OK", 353: "KEY_SELECT", 358: "KEY_INFO",
    398: "KEY_RED", 399: "KEY_GREEN", 400: "KEY_YELLOW", 401: "KEY_BLUE", 402: "KEY_CHANNELUP", 403: "KEY_CHANNELDOWN",
    55: "KEY_KPASTERISK", 74: "KEY_KPMINUS", 78: "KEY_KPPLUS", 83: "KEY_KPDOT", 96: "KEY_KPENTER", 98: "KEY_KPSLASH",
    71: "KEY_KP7", 72: "KEY_KP8", 73: "KEY_KP9", 75: "KEY_KP4", 76: "KEY_KP5", 77: "KEY_KP6",
    79: "KEY_KP1", 80: "KEY_KP2", 81: "KEY_KP3", 82: "KEY_KP0",
}
KEY_NAMES.update({2 + i: f"KEY_{(i + 1) % 10}" for i in range(10)})  # 2..11 = 1..9, 0
KEY_NAMES.update({c: f"KEY_{ch}" for c, ch in zip(range(16, 26), "QWERTYUIOP")})
KEY_NAMES.update({c: f"KEY_{ch}" for c, ch in zip(range(30, 39), "ASDFGHJKL")})
KEY_NAMES.update({c: f"KEY_{ch}" for c, ch in zip(range(44, 51), "ZXCVBNM")})
KEY_NAMES.update({59 + i: f"KEY_F{i + 1}" for i in range(10)})  # F1-F10
KEY_NAMES.update({87: "KEY_F11", 88: "KEY_F12"})
KEY_NAMES.update({183 + i: f"KEY_F{13 + i}" for i in range(12)})  # F13-F24


def key_name(code: int) -> str:
    return KEY_NAMES.get(code) or f"KEY_{code}"


def is_playback(action: str | None) -> bool:
    return bool(action) and (action.startswith("music:") or action.startswith("radio:"))


class Remote:
    """Reader thread + learn mode + the panel's event queue. One per process (``remote``)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._devices: dict[str, dict[str, Any]] = {}  # path -> {fd, name}
        self._error = ""
        self._last_key: dict[str, Any] | None = None
        self._learn_until = 0.0
        self._learned: dict[str, Any] | None = None
        self._last_press: dict[str, float] = {}
        self._seq = 0
        self._events: list[dict[str, Any]] = []
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="remote-play")
        # Set by routes: (config) for the active panel, and (config, action) → result for playback.
        self.get_config: Callable[[], dict | None] = lambda: None
        self.run_playback: Callable[[dict, str], dict] = lambda cfg, action: {"ok": False, "message": ""}

    # ── reader ────────────────────────────────────────────────────────────
    def start(self) -> None:
        if not sys.platform.startswith("linux") or os.environ.get("CARTHING_REMOTE", "1") == "0":
            logger.info("IR remote reader off (not Linux, or CARTHING_REMOTE=0)")
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="carthing-remote", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
        for path in list(self._devices):
            self._close(path)

    def _scan(self) -> None:
        found: dict[str, str] = {}
        error = ""
        try:
            entries = sorted(SYS_INPUT.glob("event*"))
        except OSError:
            entries = []
        for entry in entries:
            try:
                vendor = (entry / "device" / "id" / "vendor").read_text().strip().lower()
            except OSError:
                continue
            if vendor not in VENDORS:
                continue
            try:
                name = (entry / "device" / "name").read_text().strip()
            except OSError:
                name = entry.name
            found[f"/dev/input/{entry.name}"] = name
        for path in list(self._devices):
            if path not in found:
                self._close(path)
        for path, name in found.items():
            if path in self._devices:
                continue
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            except OSError as exc:
                error = (
                    f"Can't read {path} (permission denied: is the udev rule installed?)"
                    if exc.errno in (errno.EACCES, errno.EPERM)
                    else f"Can't read {path}: {exc.strerror}"
                )
                continue
            grabbed = True
            try:
                import fcntl

                fcntl.ioctl(fd, EVIOCGRAB, 1)
            except OSError:
                grabbed = False  # still readable; the keys may also reach the console
            with self._lock:
                self._devices[path] = {"fd": fd, "name": name, "grabbed": grabbed}
            logger.info("IR receiver: %s (%s)%s", name, path, "" if grabbed else " (not grabbed)")
        with self._lock:
            self._error = error

    def _close(self, path: str) -> None:
        with self._lock:
            dev = self._devices.pop(path, None)
        if dev:
            try:
                os.close(dev["fd"])
            except OSError:
                pass
            logger.info("IR receiver gone: %s", path)

    def _run(self) -> None:
        next_scan = 0.0
        while not self._stop.is_set():
            now = time.monotonic()
            if now >= next_scan:
                self._scan()
                next_scan = now + RESCAN_S
            with self._lock:
                fds = {d["fd"]: p for p, d in self._devices.items()}
            if not fds:
                self._stop.wait(1.0)
                continue
            try:
                ready, _, _ = select.select(list(fds), [], [], 1.0)
            except OSError:
                self._stop.wait(0.5)
                continue
            for fd in ready:
                try:
                    data = os.read(fd, _EVENT.size * 64)
                except BlockingIOError:
                    continue
                except OSError:
                    self._close(fds[fd])  # unplugged
                    continue
                for i in range(0, len(data) - _EVENT.size + 1, _EVENT.size):
                    _s, _us, etype, code, value = _EVENT.unpack_from(data, i)
                    if etype == EV_KEY and value == 1:  # key down; 0 = up, 2 = repeat (ignored)
                        self.press(key_name(code))

    # ── a key arrived (from the reader, or press() in dev and tests) ──────
    def press(self, key: str) -> dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            if now - self._last_press.get(key, 0.0) < DEBOUNCE_S:
                return {"ok": True, "ignored": "repeat"}
            self._last_press[key] = now
            self._last_key = {"key": key, "at": time.time()}
            if self._learn_until > now:
                self._learn_until = 0.0
                self._learned = {"key": key, "at": time.time()}
                return {"ok": True, "learned": key}
        cfg = self.get_config()
        if not cfg:
            return {"ok": False, "message": "The Car Thing panel is off."}
        row = next((r for r in (cfg.get("remote") or {}).get("keys") or [] if r.get("key") == key), None)
        action = row.get("action") if row else None
        if not action or action not in set(cfg.get("allowed_actions") or []):
            return {"ok": False, "message": f"{key} isn't mapped."}
        if is_playback(action):
            self._pool.submit(self._playback, cfg, action)
            return {"ok": True, "action": action, "where": "pi"}
        self._push({"input": action})
        return {"ok": True, "action": action, "where": "panel"}

    def _playback(self, cfg: dict, action: str) -> None:
        try:
            result = self.run_playback(cfg, action) or {}
        except Exception:  # noqa: BLE001 - a failed command must not kill the worker
            logger.exception("remote playback %s failed", action)
            result = {"ok": False, "message": "That didn't work."}
        event = {"done": action, "ok": bool(result.get("ok")), "message": str(result.get("message") or "")}
        if result.get("volume") is not None:
            event["volume"] = result["volume"]
        self._push(event)

    # ── the panel's queue ─────────────────────────────────────────────────
    def push(self, event: dict[str, Any]) -> None:
        """One event for the panel's long poll. The NFC reader uses this as well as the remote."""
        self._push(event)

    def _push(self, event: dict[str, Any]) -> None:
        with self._cond:
            self._seq += 1
            self._events.append({**event, "seq": self._seq, "t": time.monotonic()})
            del self._events[:-MAX_EVENTS]
            self._cond.notify_all()

    def wait(self, since: int, timeout: float) -> dict[str, Any]:
        """Events after ``since`` (blocking up to ``timeout``). ``since`` < 0: just the current seq."""
        with self._cond:
            if since < 0 or since > self._seq:
                return {"seq": self._seq, "events": []}
            self._cond.wait_for(lambda: self._seq > since, timeout=timeout)
            cutoff = time.monotonic() - EVENT_TTL_S
            events = [
                {k: v for k, v in e.items() if k != "t"} for e in self._events if e["seq"] > since and e["t"] >= cutoff
            ]
            return {"seq": self._seq, "events": events}

    # ── learn + status (Notify's Remote tab) ──────────────────────────────
    def learn(self) -> dict[str, Any]:
        with self._lock:
            self._learn_until = time.monotonic() + LEARN_S
            self._learned = None
        return {"ok": True, "seconds": int(LEARN_S)}

    def status(self) -> dict[str, Any]:
        with self._lock:
            learning = self._learn_until > time.monotonic()
            return {
                "ok": True,
                "reader": bool(self._thread and self._thread.is_alive()),
                "devices": [
                    {"path": p, "name": d["name"], "grabbed": d["grabbed"]} for p, d in sorted(self._devices.items())
                ],
                "error": self._error,
                "last_key": self._last_key,
                "learning": learning,
                "learned": self._learned,
            }


remote = Remote()
