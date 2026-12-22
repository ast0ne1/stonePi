#!/usr/bin/env python3
"""Check that a StonePi backup can really be restored. Reads only; changes nothing.

  stonepi-backup-verify DIR [--checksums]

Opens every SQLite database, decrypts every encrypted file with backup.key (in memory,
nothing is written or printed) and proves vault.key opens the Vault's secrets. --checksums
also checks every file against manifests/files.sha256 (USB copies have one).

Prints "OK: ..." / "WARN: ..." / "FAIL: ..." lines; exit 1 if anything failed. Used by
stonepi-restore-drill, and by stonepi-restore before it stops or changes anything.
Standard library only, so it also runs on a fresh card.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ENC_SUFFIX = ".stonepi-enc"
SQLITE_MAGIC = b"SQLite format 3\x00"
KEY_FILE = os.environ.get("STONEPI_BACKUP_KEY") or "/etc/stonepi/backup.key"

fails = 0


def say(kind: str, text: str) -> None:
    global fails
    if kind == "FAIL":
        fails += 1
    print(f"{kind}: {text}")


def decrypt(path: Path) -> bytes | None:
    proc = subprocess.run(
        ["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-iter", "600000",
         "-in", str(path), "-pass", f"file:{KEY_FILE}"],
        capture_output=True, check=False,
    )
    return proc.stdout if proc.returncode == 0 else None


def vault_opens(key_text: bytes, token_text: bytes) -> bool:
    """Fernet check without decrypting: the HMAC only matches with the right key and an
    undamaged store."""
    try:
        key = base64.urlsafe_b64decode(key_text.strip())
        token = base64.urlsafe_b64decode(token_text.strip())
    except (binascii.Error, ValueError):
        return False
    if len(key) != 32 or len(token) < 73 or token[0] != 0x80:
        return False
    want = hmac.new(key[:16], token[:-32], hashlib.sha256).digest()
    return hmac.compare_digest(want, token[-32:])


def query(db: Path, sql: str) -> list:
    """Run sql on a backup's database without writing next to it."""
    def run(path: Path, mode: str) -> list:
        con = sqlite3.connect(f"{path.resolve().as_uri()}?mode={mode}", uri=True)
        try:
            return con.execute(sql).fetchall()
        finally:
            con.close()

    wal = Path(f"{db}-wal")
    if not wal.exists() or wal.stat().st_size == 0:
        return run(db, "ro&immutable=1")
    # Unmerged writes: SQLite has to replay them, so do that on a private copy.
    with tempfile.TemporaryDirectory(prefix="stonepi-verify-") as tmp:
        for suffix in ("", "-wal"):
            Path(tmp, f"db{suffix}").write_bytes(Path(f"{db}{suffix}").read_bytes())
        return run(Path(tmp, "db"), "rw")


def check_databases(root: Path) -> None:
    good = 0
    for top in ("applications", "databases"):
        for path in sorted((root / top).rglob("*")):
            if path.suffix not in (".sqlite", ".sqlite3", ".db") or path.is_symlink() or not path.is_file():
                continue
            name = path.relative_to(root).as_posix()
            if path.stat().st_size == 0:
                say("WARN", f"{name} is empty")
                continue
            with open(path, "rb") as fh:
                magic = fh.read(16)
            if magic != SQLITE_MAGIC:
                say("FAIL", f"{name} isn't a readable database")
                continue
            try:
                result = query(path, "PRAGMA integrity_check")
            except (sqlite3.Error, OSError) as exc:
                say("FAIL", f"{name} doesn't open ({exc})")
                continue
            if result != [("ok",)]:
                say("FAIL", f"{name} is damaged (integrity check)")
                continue
            good += 1
    if good:
        say("OK", f"{good} databases open and pass their integrity check")
    users = root / "applications" / "auth" / "users.sqlite"
    try:
        count = query(users, "SELECT COUNT(*) FROM users")[0][0] if users.is_file() else 0
    except (sqlite3.Error, OSError):
        count = 0
    if count:
        say("OK", f"accounts found ({count})")
    else:
        say("FAIL", "no StonePi accounts in this backup (applications/auth/users.sqlite)")


def check_secrets(root: Path) -> None:
    encrypted = [p for p in sorted(root.rglob(f"*{ENC_SUFFIX}"))
                 if p.is_file() and p.relative_to(root).parts[0] in ("applications", "config")]
    vault = root / "applications" / "vault"
    key: bytes | None = None
    if encrypted and not Path(KEY_FILE).is_file():
        say("FAIL", f"{len(encrypted)} encrypted files but no {KEY_FILE}: copy backup.key from the Pi that made this backup")
        return
    if encrypted:
        bad = 0
        for path in encrypted:
            plain = decrypt(path)
            if plain is None:
                bad += 1
                say("FAIL", f"{path.relative_to(root).as_posix()} doesn't decrypt with {KEY_FILE}")
            elif path.name == f"vault.key{ENC_SUFFIX}" and path.parent == vault:
                key = plain
        if not bad:
            say("OK", f"{len(encrypted)} encrypted files decrypt with backup.key")
    if key is None and (vault / "vault.key").is_file():
        key = (vault / "vault.key").read_bytes()
    store = vault / "secrets.enc"
    if store.is_file():
        if key is not None and vault_opens(key, store.read_bytes()):
            say("OK", "Vault secrets open with this backup's key")
        else:
            say("FAIL", "Vault secrets don't open with this backup's key")
    else:
        say("WARN", "no saved Vault secrets in this backup")


def check_checksums(root: Path) -> None:
    manifest = root / "manifests" / "files.sha256"
    if not manifest.is_file():
        return
    total = 0
    bad: list[str] = []
    # sha256sum format; a leading backslash marks an escaped file name.
    for line in manifest.read_text(encoding="utf-8", errors="surrogateescape").split("\n"):
        if not line.strip():
            continue
        escaped = line.startswith("\\")
        line = line[1:] if escaped else line
        digest, name = line[:64], line[66:]
        if escaped:
            name = name.replace("\\\\", "\0").replace("\\n", "\n").replace("\0", "\\")
        total += 1
        sha = hashlib.sha256()
        try:
            with open(os.fsencode(root / name) if os.name == "posix" else root / name, "rb") as fh:
                for block in iter(lambda: fh.read(1 << 20), b""):
                    sha.update(block)
        except OSError:
            bad.append(name)
            continue
        if sha.hexdigest() != digest:
            bad.append(name)
    if bad:
        say("FAIL", f"{len(bad)} of {total} files are missing or changed since the backup, first: {bad[0]!r}")
    else:
        say("OK", f"all {total} files match their checksums")


def main(argv: list[str]) -> int:
    dirs = [a for a in argv if not a.startswith("--")]
    if len(dirs) != 1 or not Path(dirs[0]).is_dir():
        print(__doc__, file=sys.stderr)
        return 2
    root = Path(dirs[0]).resolve()
    for sub in ("applications", "config/stonepi"):
        if not (root / sub).is_dir():
            say("FAIL", f"missing {sub}/")
    destinations = root / "applications" / "notify" / "destinations.json"
    if destinations.is_file():
        try:
            json.loads(destinations.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            say("FAIL", "applications/notify/destinations.json isn't readable")
    check_databases(root)
    check_secrets(root)
    if "--checksums" in argv:
        check_checksums(root)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
