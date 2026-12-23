#!/usr/bin/env python3
"""Tests for stonepi-restore (check first, safety copy, put back, --undo) and
stonepi-backup-verify, without root or systemd.

A temp folder stands in for / (STONEPI_RESTORE_ROOT); systemctl, chown and nginx are stubs.
Nothing outside the temp folder is read or written. Each scenario has its own folder and they
run side by side. Runs on the Pi (real rsync) or Windows with Git Bash (a stand-in).

  python3 deploy/backup/test_restore.py
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
WINDOWS = os.name == "nt"
BASH = r"C:\Program Files\Git\bin\bash.exe" if WINDOWS else "/bin/bash"
if WINDOWS and not Path(BASH).exists():
    BASH = shutil.which("bash") or "bash"

RSYNC_STAND_IN = r'''
import fnmatch, os, shutil, sys
from pathlib import Path
args, delete, always, excl, dirs = sys.argv[1:], False, False, [], []
while args:
    a = args.pop(0)
    if a == "--delete": delete = True
    elif a == "--ignore-times": always = True
    elif a == "--exclude": excl.append(args.pop(0))
    elif not a.startswith("-"): dirs.append(Path(a))
src, dst = dirs
def skipped(rel, is_dir):
    for p in excl:
        if p.endswith("/") and not is_dir: continue
        q = p.rstrip("/")
        if (rel == q[1:]) if q.startswith("/") else fnmatch.fnmatch(rel.rsplit("/", 1)[-1], q): return True
    return False
def same(a, b):  # like rsync: same size and same second means "unchanged"
    if always or not b.exists(): return False
    x, y = os.stat(a), os.stat(b)
    return x.st_size == y.st_size and int(x.st_mtime) == int(y.st_mtime)
def sync(rel):
    s, d = src / rel, dst / rel
    d.mkdir(parents=True, exist_ok=True)
    names = set()
    for e in os.scandir(s):
        r = f"{rel}/{e.name}".lstrip("/")
        names.add(e.name)
        if skipped(r, e.is_dir()): continue
        if e.is_dir(): sync(r)
        elif not same(e.path, d / e.name): shutil.copy2(e.path, d / e.name)
    if delete:
        for e in list(os.scandir(d)):
            r = f"{rel}/{e.name}".lstrip("/")
            if e.name in names or skipped(r, e.is_dir()): continue
            shutil.rmtree(e.path) if e.is_dir() else os.remove(e.path)
sync("")
'''

# @T@ = the scenario folder, @PY@ = python, @RSYNC@ = the real copy command.
STUBS = {
    # Fails one particular copy when the scenario asks for it.
    "rsync": '''src="${@: -2:1}"; dst="${@: -1}"
[[ -f "@T@/state/fail-config" && "$src" == *"/config/stonepi/" ]] && exit 23
[[ -f "@T@/state/fail-putback" && "$src" == *"/before-restore/data/" ]] && exit 23
[[ -f "@T@/state/fail-safety" && "$dst" == *"/before-restore.new/data/" ]] && exit 11
MSYS2_ARG_CONV_EXCL='*' exec @RSYNC@ "$@"''',
    # Units are files in state/running; Car Thing is installed but switched off.
    "systemctl": '''R="@T@/state/running"; cmd="$1"; shift
[[ "${1:-}" == "--quiet" ]] && shift
case "$cmd" in
  is-enabled) [[ "$1" != stonepi-carthing ]] ;;
  is-active) u="${1%.service}"; if [[ -f "$R/$u" ]]; then echo active; else echo inactive; exit 3; fi ;;
  stop) echo stop >> "@T@/state/stopped"; mkdir -p "@T@/state/off"
    for u in "$@"; do [[ ! -f "$R/$u" ]] || mv -f "$R/$u" "@T@/state/off/$u"; done ;;
  start) for u in "$@"; do [[ -f "@T@/state/broken-$u" ]] || : > "$R/$u"; done ;;
esac''',
    "nginx": '''[[ ! -f "@T@/state/nginx-bad" ]] || ! grep -q BAD "@T@/root/etc/nginx/sites-available/stonepi"''',
    "chown": '''echo "$*" >> "@T@/state/chown"''',
    **{name: "exit 0" for name in ("curl", "groupadd", "usermod", "id", "sync")},
}


def seal(path: Path, key: Path) -> None:
    subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "600000", "-salt", "-in", str(path),
                    "-out", f"{path}.stonepi-enc", "-pass", f"file:{key.as_posix()}"], check=True, capture_output=True)
    path.unlink()


def make_tree(root: Path, marker: str, user: str) -> None:
    """App data plus a Vault whose store matches its key."""
    for name in ("auth", "dashboard", "notify", "newscast", "vault", "carthing", "agentlink"):
        (root / name).mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(root / "auth" / "users.sqlite")
    con.execute("CREATE TABLE users (name TEXT)")
    con.execute("INSERT INTO users VALUES (?)", (user,))
    con.commit()
    con.close()
    (root / "newscast" / "marker.txt").write_text(marker)
    (root / "notify" / "destinations.json").write_text("[]")
    key = os.urandom(32)
    (root / "vault" / "vault.key").write_bytes(base64.urlsafe_b64encode(key))
    body = b"\x80" + b"\0" * 8 + os.urandom(48)
    sig = hmac.new(key[:16], body, hashlib.sha256).digest()
    (root / "vault" / "secrets.enc").write_bytes(base64.urlsafe_b64encode(body + sig))


class Case:
    """A live system ("new-data") and a backup of an older one ("old-data")."""

    def __init__(self, base: Path, name: str):
        self.t = t = base / name
        self.name, self.results = name, []
        self.root, self.backup, self.state = t / "root", t / "backup", t / "state"
        self.live = self.root / "var/lib/stonepi"
        self.conf = self.root / "etc/stonepi"
        self.site = self.root / "etc/nginx/sites-available/stonepi"
        self.safety = self.root / "var/backups/stonepi/before-restore"
        self.key = self.conf / "backup.key"
        self.rc, self.out = 0, ""
        for d in (self.state / "running", self.conf, self.site.parent, self.root / "run",
                  self.backup / "config/stonepi", t / "bin", self.live / "library/zim", self.live / "agentlink/models"):
            d.mkdir(parents=True)
        make_tree(self.live, "new-data", "now")
        (self.live / "library/zim/wiki.zim").write_text("zim")
        (self.live / "agentlink/models/tiny.bin").write_text("model")
        (self.live / "newscast/added-later.txt").write_text("only live")
        (self.live / "auth/users.sqlite-wal").write_text("stale")
        self.site.write_text("SITE=live\n")
        (self.conf / "auth.env").write_text("A=live\n")
        # openssl reads a key file up to the first newline or NUL, so none of those here.
        self.key_bytes = os.urandom(32).translate(bytes.maketrans(b"\0\n\r", b"abc"))
        self.key.write_bytes(self.key_bytes)
        make_tree(self.backup / "applications", "old-data", "before")
        (self.backup / "config/nginx-stonepi").write_text("SITE=backup\n")
        (self.backup / "config/stonepi/auth.env").write_text("A=backup\n")
        # Same size and same second, different contents: the restore must still copy these.
        for tree in (self.live, self.backup / "applications"):
            for rel in ("newscast/marker.txt", "auth/users.sqlite", "vault/secrets.enc"):
                os.utime(tree / rel, (1_700_000_000, 1_700_000_000))
        seal(self.backup / "applications/vault/vault.key", self.key)
        seal(self.backup / "config/stonepi/auth.env", self.key)
        for unit in ("auth", "dashboard", "notify", "newscast", "agentlink"):
            self.flag(f"running/stonepi-{unit}")
        real = shutil.which("rsync")
        if not real or WINDOWS:
            (t / "rsync.py").write_text(RSYNC_STAND_IN)
            real = f'"{Path(sys.executable).as_posix()}" "{(t / "rsync.py").as_posix()}"'
        stubs = dict(STUBS)
        if WINDOWS or not shutil.which("flock"):
            stubs["flock"] = "exit 0"
        for cmd, body in stubs.items():
            body = body.replace("@T@", t.as_posix()).replace("@RSYNC@", real)
            path = t / "bin" / cmd
            path.write_text(f"#!/bin/bash\n{body}\n", newline="\n")
            path.chmod(0o755)

    def flag(self, name: str) -> None:
        (self.state / name).write_text("")

    def restore(self, *args: str) -> None:
        env = {**os.environ, "STONEPI_RESTORE_ROOT": self.root.as_posix(), "STONEPI_RESTORE_START_WAIT": "0",
               "STONEPI_PYTHON": Path(sys.executable).as_posix(), "STONEPI_BACKUP_KEY": self.key.as_posix(),
               "STONEPI_BACKUP_VERIFY": (HERE / "stonepi-backup-verify.py").as_posix(), "PYTHONUTF8": "1"}
        # The stubs come first in PATH, set inside bash so Git Bash keeps the order.
        cmd = 'b="$1"; s="$2"; shift 2; command -v cygpath >/dev/null && b="$(cygpath -u "$b")"; PATH="$b:$PATH" exec bash "$s" "$@"'
        proc = subprocess.run([BASH, "-c", cmd, "_", (self.t / "bin").as_posix(),
                               (HERE / "stonepi-restore.sh").as_posix(), *args],
                              env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
        self.rc, self.out = proc.returncode, proc.stdout + proc.stderr

    def from_backup(self, *args: str) -> None:
        self.restore(self.backup.as_posix(), *args)

    def verify(self) -> int:
        proc = subprocess.run([sys.executable, str(HERE / "stonepi-backup-verify.py"), str(self.backup), "--checksums"],
                              env={**os.environ, "STONEPI_BACKUP_KEY": str(self.key)}, capture_output=True, text=True)
        self.out = proc.stdout + proc.stderr
        return proc.returncode

    def want(self, what: str, good: bool) -> None:
        self.results.append((f"{self.name}: {what}", bool(good), "" if good else self.out[-1500:]))

    @property
    def marker(self) -> str:
        return (self.live / "newscast/marker.txt").read_text()

    @property
    def user(self) -> str:
        con = sqlite3.connect(self.live / "auth/users.sqlite")
        try:
            return con.execute("SELECT name FROM users").fetchone()[0]
        finally:
            con.close()

    @property
    def reason(self) -> str:
        path = self.root / "run/stonepi-restore.reason"
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def running(self, unit: str) -> bool:
        return (self.state / "running" / f"stonepi-{unit}").exists()

    def refused(self) -> None:
        self.want("refused", self.rc == 1)
        self.want("apps not stopped", not (self.state / "stopped").exists())
        self.want("data untouched", self.marker == "new-data")
        self.want("says why", bool(self.reason.strip()))


def good_then_undo(c: Case) -> None:
    c.from_backup()
    c.want("exit 0", c.rc == 0)
    c.want("data restored", c.marker == "old-data")
    c.want("old write-ahead log set aside", (c.live / "auth/users.sqlite-wal.before-restore").exists())
    c.want("database restored", c.user == "before")
    c.want("settings decrypted", (c.conf / "auth.env").read_text() == "A=backup\n")
    c.want("no encrypted leftovers", not list(c.live.rglob("*.stonepi-enc*")) + list(c.conf.rglob("*.stonepi-enc*")))
    c.want("backup.key untouched", c.key.read_bytes() == c.key_bytes)
    c.want("ZIMs untouched", (c.live / "library/zim/wiki.zim").exists())
    c.want("nginx site restored", "backup" in c.site.read_text())
    c.want("AgentLink started", c.running("agentlink"))
    c.want("Car Thing left off", not c.running("carthing"))
    owners = (c.state / "chown").read_text()
    c.want("Car Thing ownership", "stonepi-carthing:stonepi-carthing" in owners)
    c.want("AgentLink ownership", "stonepi-agentlink:stonepi-agentlink" in owners)
    c.want("safety copy has the old data", (c.safety / "data/newscast/marker.txt").read_text() == "new-data")
    c.want("safety copy without ZIMs", not (c.safety / "data/library/zim").exists())
    c.want("safety copy without backup.key", not (c.safety / "etc/backup.key").exists())
    c.want("backup itself unchanged", (c.backup / "applications/vault/vault.key.stonepi-enc").exists())
    c.restore("--undo")
    c.want("undo exit 0", c.rc == 0)
    c.want("undo data", c.marker == "new-data")
    c.want("undo brings added file back", (c.live / "newscast/added-later.txt").exists())
    c.want("undo settings", (c.conf / "auth.env").read_text() == "A=live\n")
    c.want("undo nginx site", "live" in c.site.read_text())
    c.want("undo keeps ZIMs and models", (c.live / "library/zim/wiki.zim").exists() and (c.live / "agentlink/models/tiny.bin").exists())
    c.want("undo keeps backup.key", c.key.read_bytes() == c.key_bytes)
    c.want("undo starts apps", c.running("dashboard"))
    c.restore("--undo")
    c.want("second undo refused", c.rc == 1 and c.marker == "new-data")


def wrong_key(c: Case) -> None:
    c.key.write_bytes(os.urandom(32))
    c.from_backup()
    c.refused()


def missing_key(c: Case) -> None:
    c.key.unlink()
    c.from_backup()
    c.refused()
    c.want("names backup.key", "backup.key" in c.reason)


def damaged_database(c: Case) -> None:
    with open(c.backup / "applications/auth/users.sqlite", "r+b") as fh:
        fh.seek(100)
        fh.write(os.urandom(3000))
    c.from_backup()
    c.refused()


def damaged_vault(c: Case) -> None:
    (c.backup / "applications/vault/secrets.enc").write_text("junk")
    c.from_backup()
    c.refused()
    c.from_backup("--force")
    c.want("--force restores anyway", c.rc == 0 and c.marker == "old-data")


def not_a_backup(c: Case) -> None:
    (c.t / "empty").mkdir()
    c.restore((c.t / "empty").as_posix())
    c.refused()


def backup_running(c: Case) -> None:
    c.flag("running/stonepi-local-backup")
    c.from_backup()
    c.refused()


def fails_partway(c: Case) -> None:
    c.flag("fail-config")
    c.from_backup()
    c.want("exit 1", c.rc == 1)
    c.want("data put back", c.marker == "new-data")
    c.want("database put back", (c.live / "auth/users.sqlite").read_bytes() == (c.safety / "data/auth/users.sqlite").read_bytes())
    c.want("added file still there", (c.live / "newscast/added-later.txt").exists())
    c.want("no backup leftovers", not list(c.live.rglob("*.stonepi-enc")))
    c.want("apps running again", c.running("dashboard") and c.running("newscast"))
    c.want("says it was put back", "put back as it was" in c.reason)


def putting_back_fails_too(c: Case) -> None:
    c.flag("fail-config")
    c.flag("fail-putback")
    c.from_backup()
    c.want("exit 1", c.rc == 1)
    c.want("points to --undo", "--undo" in c.reason)
    (c.state / "fail-putback").unlink()
    c.from_backup()
    c.want("second try keeps the first safety copy", (c.safety / "data/newscast/marker.txt").read_text() == "new-data")
    c.want("second try puts the original back", c.marker == "new-data")


def undo_after_double_failure(c: Case) -> None:
    c.flag("fail-config")
    c.flag("fail-putback")
    c.from_backup()
    (c.state / "fail-putback").unlink()
    c.restore("--undo")
    c.want("undo works", c.rc == 0 and c.marker == "new-data" and (c.conf / "auth.env").read_text() == "A=live\n")


def safety_copy_fails(c: Case) -> None:
    c.flag("fail-safety")
    c.from_backup()
    c.want("exit 1", c.rc == 1)
    c.want("data untouched", c.marker == "new-data")
    c.want("apps running again", c.running("auth"))
    c.want("says nothing changed", "Nothing was changed" in c.reason)


def app_stays_down(c: Case) -> None:
    c.flag("broken-stonepi-newscast")
    c.from_backup()
    c.want("exit 3", c.rc == 3)
    c.want("names the app", "stonepi-newscast" in c.reason)


def no_safety_copy(c: Case) -> None:
    c.from_backup()
    c.restore("--undo")
    c.from_backup("--no-safety-copy")
    c.want("restores without one", c.rc == 0 and c.marker == "old-data")
    c.restore("--undo")
    c.want("an older restore's copy isn't offered as this one's", c.rc == 1 and c.marker == "old-data")


def bad_nginx_site(c: Case) -> None:
    (c.backup / "config/nginx-stonepi").write_text("SITE=BAD\n")
    c.flag("nginx-bad")
    c.from_backup()
    c.want("keeps the current site", "live" in c.site.read_text())
    c.want("still restores", c.rc == 0 and c.marker == "old-data")


def checksums(c: Case) -> None:
    lines = [f"{hashlib.sha256(p.read_bytes()).hexdigest()}  ./{p.relative_to(c.backup).as_posix()}"
             for p in sorted(c.backup.rglob("*")) if p.is_file()]
    (c.backup / "manifests").mkdir()
    (c.backup / "manifests/files.sha256").write_text("\n".join(lines) + "\n")
    c.want("good backup passes", c.verify() == 0)
    c.want("checksums compared", f"all {len(lines)} files match" in c.out)
    c.want("never prints secrets", "A=backup" not in c.out)
    with open(c.backup / "applications/newscast/marker.txt", "a") as fh:
        fh.write("changed")
    c.want("changed file found", c.verify() == 1 and "marker.txt" in c.out)


SCENARIOS = [good_then_undo, wrong_key, missing_key, damaged_database, damaged_vault, not_a_backup, backup_running,
             fails_partway, putting_back_fails_too, undo_after_double_failure, safety_copy_fails, app_stays_down,
             no_safety_copy, bad_nginx_site, checksums]


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="stonepi-restore-test-") as tmp:
        def run(scenario):
            case = Case(Path(tmp), scenario.__name__)
            try:
                scenario(case)
            except Exception as exc:  # noqa: BLE001
                case.want(f"crashed: {exc!r}", False)
            return case.results

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = [row for rows in pool.map(run, SCENARIOS) for row in rows]
    bad = [row for row in results if not row[1]]
    for name, _good, out in bad:
        print(f"FAIL {name}\n{out}\n")
    print(f"{len(results) - len(bad)} of {len(results)} restore checks passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
