"""Pocket Tank helper process for the Car Thing panel.

One household tank lives in a C helper (``pocket-tank/host/tankhost``) on
loopback HTTP. The panel draws the helper's RGB565 frames; this module only
starts, restarts and proxies that helper.
"""

from __future__ import annotations

import http.client
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from app.config import DATA_DIR, ROOT_DIR

log = logging.getLogger("carthing.tank")

HOST = "127.0.0.1"
PORT = 8029
BASE = f"http://{HOST}:{PORT}"
TREE = ROOT_DIR / "pocket-tank"
HOST_DIR = TREE / "host"
MODEL_DIR = TREE / "model" / "out"
SAVE_DIR = DATA_DIR / "pocket-tank"
SAVE_FILE = SAVE_DIR / "tank.sav"

_lock = threading.RLock()
_proc: subprocess.Popen[bytes] | None = None
_watch: threading.Thread | None = None
_stop = threading.Event()
_last_error = ""
_ping_misses = 0


def binary_path() -> Path:
    name = "tankhost.exe" if sys.platform == "win32" else "tankhost"
    return HOST_DIR / name


def _http(method: str, path: str, body: bytes | None = None, timeout: float = 2.0) -> tuple[int, bytes, str]:
    req = urllib.request.Request(BASE + path, data=body, method=method)
    if body is not None:
        req.add_header("Content-Type", "text/plain")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read(), resp.headers.get("Content-Type") or ""
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read() if exc.fp else b""
        except (OSError, http.client.HTTPException):
            body = b""
        return exc.code, body, ""
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException):
        return 0, b"", ""


def ping() -> dict:
    code, raw, _ = _http("GET", "/status", timeout=2.0)
    if code != 200:
        return {"ok": False, "error": _last_error or "helper down"}
    try:
        import json
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {"ok": False, "error": "bad status"}
    if not isinstance(data, dict):
        return {"ok": False, "error": "bad status"}
    data["ok"] = True
    return data


def frame(since: int | None = None) -> bytes | None:
    """The tank now: whole (``PTF1``), or only what differs from the viewer's last frame (``PTD1``)."""
    path, magic = ("/frame", b"PTF1") if since is None else (f"/frame?since={int(since)}", b"PTD1")
    code, raw, _ = _http("GET", path, timeout=1.5)
    if code != 200 or len(raw) < 8 or raw[:4] != magic:
        return None
    return raw


def touch(line: str) -> bool:
    text = (line or "").strip()
    if not text:
        return False
    code, _, _ = _http("POST", "/touch", text.encode("ascii", "ignore") + b"\n", timeout=0.8)
    return code == 200


def sleep(asleep: bool) -> bool:
    code, _, _ = _http("POST", "/sleep", f"S {1 if asleep else 0}\n".encode("ascii"), timeout=0.8)
    return code == 200


def ensure_built() -> Path | None:
    exe = binary_path()
    if exe.is_file() and os.access(exe, os.X_OK if sys.platform != "win32" else os.R_OK):
        return exe
    # On the Pi the tree is root's (root builds it); only run-dev builds it from here.
    if not os.access(HOST_DIR, os.W_OK):
        if _last_error != "helper not built":  # the watcher asks every 2 s: say it once
            log.warning("Pocket Tank helper is missing; run deploy/install.sh to build it")
        return None
    gcc = shutil.which("gcc")
    if not gcc:
        log.warning("Pocket Tank helper is missing and gcc is not on PATH")
        return None
    try:
        if sys.platform == "win32":
            script = HOST_DIR / "build.ps1"
            cmd = ["powershell", "-NoProfile", "-File", str(script)]
        else:
            script = HOST_DIR / "build.sh"
            cmd = ["bash", str(script)]
        log.info("Building Pocket Tank helper")
        subprocess.run(cmd, cwd=str(HOST_DIR), check=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("Pocket Tank helper build failed: %s", exc)
        return None
    return exe if exe.is_file() else None


def _spawn() -> None:
    global _proc, _last_error
    exe = ensure_built()
    if exe is None:
        _last_error = "helper not built"
        return
    if not (MODEL_DIR / "model_q4.bin").is_file():
        _last_error = "model missing"
        log.warning("Pocket Tank model missing at %s", MODEL_DIR)
        return
    SAVE_DIR.mkdir(parents=True, exist_ok=True)
    args = [
        str(exe),
        "--model", str(MODEL_DIR),
        "--save", str(SAVE_FILE),
        "--http", f"{HOST}:{PORT}",
    ]
    log_path = SAVE_DIR / "tankhost.log"
    log_f = open(log_path, "ab")  # noqa: SIM115 - lives with the child
    try:
        _proc = subprocess.Popen(
            args,
            cwd=str(HOST_DIR),
            stdout=subprocess.DEVNULL,
            stderr=log_f,
        )
    except OSError as exc:
        log_f.close()
        _last_error = str(exc)
        log.warning("Pocket Tank helper failed to start: %s", exc)
        return
    deadline = time.time() + 8
    while time.time() < deadline:
        if ping().get("ok"):
            _last_error = ""
            log.info("Pocket Tank helper ready on %s:%s", HOST, PORT)
            return
        if _proc.poll() is not None:
            break
        time.sleep(0.15)
    _last_error = "helper did not answer"
    log.warning("Pocket Tank helper did not become ready")


def _watch_loop() -> None:
    global _ping_misses
    while not _stop.wait(2.0):
        with _lock:
            if _stop.is_set():  # stopped while this waited for the lock: don't start it again
                return
            alive = _proc is not None and _proc.poll() is None
            if ping().get("ok"):
                _ping_misses = 0
                continue
            _ping_misses += 1
            # A live helper can miss one ping while it draws; only recycle it
            # after several misses, or at once if the process has already died.
            if alive and _ping_misses < 5:
                continue
            if alive:
                _proc.terminate()
                try:
                    _proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    _proc.kill()
            _spawn()
            _ping_misses = 0


def start() -> None:
    global _watch
    if os.environ.get("CARTHING_TANK", "1") in ("0", "false", "no"):
        log.info("Pocket Tank helper disabled (CARTHING_TANK=0)")
        return
    _stop.clear()
    with _lock:
        if ping().get("ok"):
            log.info("Pocket Tank helper already answering on %s:%s", HOST, PORT)
        else:
            _spawn()
        if _watch is None or not _watch.is_alive():
            _watch = threading.Thread(target=_watch_loop, name="pocket-tank", daemon=True)
            _watch.start()


def stop() -> None:
    global _proc, _watch
    _stop.set()
    with _lock:
        proc = _proc
        _proc = None
    try:
        _http("POST", "/quit", b"Q\n", timeout=0.6)
    except Exception:
        pass
    if proc is not None and proc.poll() is None:
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
    _watch = None
