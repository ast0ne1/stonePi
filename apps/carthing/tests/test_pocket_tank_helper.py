"""The real Pocket Tank helper: it outlives viewers that hang up, and the keeper loop's own checks.

Runs only where the helper is built (or make and gcc are there); needs no model and uses a
scratch save and a free port, never the household tank.
"""

from __future__ import annotations

import os
import shutil
import socket
import struct
import subprocess
import sys
import time
import urllib.request

import pytest

from app import tank


def _status(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/status", timeout=2) as resp:
            return resp.status == 200
    except OSError:
        return False


@pytest.fixture
def helper(tmp_path):
    exe = tank.binary_path()
    if not exe.is_file():
        pytest.skip("tankhost is not built here")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen(
        [str(exe), "--model", str(tmp_path), "--save", str(tmp_path / "tank.sav"), "--http", f"127.0.0.1:{port}"],
        cwd=str(tmp_path),
        env={**os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path)},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.time() + 15
        while not _status(port):
            assert proc.poll() is None and time.time() < deadline, "helper did not start"
            time.sleep(0.1)
        yield proc, port
    finally:
        proc.kill()
        proc.wait()


@pytest.mark.parametrize("request_line", [b"GET /frame", b"GET /frame?since=0", b"POST /touch"])
def test_helper_survives_a_viewer_that_hangs_up(helper, request_line):
    proc, port = helper
    body = b"D 10 10\n" if request_line.startswith(b"POST") else b""
    for _ in range(20):
        s = socket.create_connection(("127.0.0.1", port))
        # Linger 0: close with a reset, so the helper writes to a connection that is gone.
        s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh" if sys.platform == "win32" else "ii", 1, 0))
        s.sendall(request_line + b" HTTP/1.1\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
        s.close()
        time.sleep(0.02)
    assert proc.poll() is None
    assert _status(port)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends a process without telling it")
def test_helper_saves_when_it_is_stopped(helper, tmp_path):
    proc, _ = helper
    assert not (tmp_path / "tank.sav").exists()
    proc.terminate()
    assert proc.wait(timeout=5) == 0
    assert (tmp_path / "tank.sav").stat().st_size > 1000


@pytest.mark.skipif(sys.platform == "win32" or not (shutil.which("make") and shutil.which("gcc")), reason="needs make and gcc")
def test_keeper_loop_checks():
    """Growth, sleep and saving against the author's rules (host/test_tankhost.c)."""
    if not os.access(tank.HOST_DIR, os.W_OK):
        pytest.skip("the helper's tree is read-only here")
    done = subprocess.run(
        ["make", "-f", "Makefile", "-j", str(os.cpu_count() or 2), "check"],
        cwd=str(tank.HOST_DIR), capture_output=True, text=True, timeout=900,
    )
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
