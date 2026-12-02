#!/bin/bash
# Tests for the USB "copy the local backup" path in stonepi-backup (F26) without a USB
# drive, root or systemd: the function is lifted out of the script and run against temp
# folders, with systemctl stubbed to fake a fresh local backup.
#   bash deploy/backup/test_usb_copy.sh
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
SCRIPT="$HERE/stonepi-backup.sh"
T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
export TZ=UTC
# Git Bash has no rsync: a test-only stand-in for "rsync -a SRC/ DEST/".
if ! command -v rsync >/dev/null 2>&1; then
  mkdir -p "$T/bin"
  printf '#!/bin/bash\nsrc="${@: -2:1}"; dst="${@: -1}"; mkdir -p "$dst" && cp -a "$src/." "$dst/"\n' > "$T/bin/rsync"
  chmod +x "$T/bin/rsync"
  export PATH="$T/bin:$PATH"
fi

# Lift usb_copy_from_local out of the script (CRLF-safe).
sed 's/\r$//' "$SCRIPT" | sed -n '/^usb_copy_from_local() {/,/^}/p' > "$T/fn.sh"
grep -q 'usb_copy_from_local' "$T/fn.sh" || { echo "FAIL could not extract usb_copy_from_local" >&2; exit 1; }

pass=0
ok() { echo "ok $1"; pass=$((pass + 1)); }
die() { echo "FAIL $1" >&2; exit 1; }

# One scenario per subshell: $1 = name, then the body runs with the function loaded.
scenario() {
  local name="$1"
  rm -rf "$T/local" "$T/usb" "$T/stamp" "$T/fresh-called"
  mkdir -p "$T/local/current/databases" "$T/usb/RaspberryPi-Backup/2026-12-02_1000"
  head -c 50000 /dev/urandom > "$T/local/current/databases/users.sqlite"
  echo "cfg" > "$T/local/current/config.txt"
  (
    LOCAL_ROOT="$T/local"
    MOUNT="$T/usb"
    STAMP_DIR="$T/usb/RaspberryPi-Backup/2026-12-02_1000"
    STAMP="$T/stamp"
    LABEL=STONEPI-BACKUP
    UUID=TEST-UUID
    USB_FRESH_MAX_HOURS="${MAX_HOURS:-24}"
    log() { :; }
    fail() { echo "FAILED: $1" > "$T/stamp"; exit 1; }
    write_stamp() { cat > "$1"; }
    systemctl() {
      [[ "$1" == "is-active" ]] && return 3
      # Fake "start stonepi-local-backup.service": write a new good local backup.
      touch "$T/fresh-called"
      printf 'STATUS=ok\nKIND=local\nTIMESTAMP=%s\n' "$(date -Is)" > "$T/local/current/backup-info.txt"
      [[ "${FRESH_FAILS:-0}" == "1" ]] && return 1
      return 0
    }
    # shellcheck disable=SC1090
    source "$T/fn.sh"
    "$name"
  )
}

info_ts() { printf 'STATUS=%s\nKIND=local\nTIMESTAMP=%s\n' "$1" "$2" > "$T/local/current/backup-info.txt"; }

recent() {
  info_ts ok "$(date -Is -d '-2 hours')"
  usb_copy_from_local
  echo "$USB_SOURCE" > "$T/source"
}
scenario recent
grep -q '^SOURCE=copied$' "$T/stamp" || die "recent_copied ($(cat "$T/stamp"))"
ok "recent_copied"
[[ ! -f "$T/fresh-called" ]] || die "recent_no_fresh_backup"
ok "recent_no_fresh_backup"
cmp -s "$T/local/current/databases/users.sqlite" "$T/usb/RaspberryPi-Backup/2026-12-02_1000/databases/users.sqlite" || die "files_copied"
ok "files_copied"
[[ -s "$T/usb/RaspberryPi-Backup/2026-12-02_1000/manifests/files.sha256" ]] || die "manifest_written"
ok "manifest_written"
grep -q '^KIND=usb$' "$T/usb/RaspberryPi-Backup/2026-12-02_1000/backup-info.txt" || die "usb_info_kind"
ok "usb_info_kind"
grep -q '^UUID=TEST-UUID$' "$T/stamp" || die "stamp_has_uuid"
ok "stamp_has_uuid"

old() {
  info_ts ok "$(date -Is -d '-3 days')"
  usb_copy_from_local
}
scenario old
[[ -f "$T/fresh-called" ]] || die "old_makes_fresh"
ok "old_makes_fresh"
grep -q '^SOURCE=fresh$' "$T/stamp" || die "old_source_fresh"
ok "old_source_fresh"

MAX_HOURS=0
scenario old
[[ ! -f "$T/fresh-called" ]] || die "never_limit_copies_old"
grep -q '^SOURCE=copied$' "$T/stamp" || die "never_limit_source"
ok "never_limit_copies_old"
MAX_HOURS=168
scenario old
[[ ! -f "$T/fresh-called" ]] || die "seven_day_limit"
ok "seven_day_limit"
unset MAX_HOURS

missing() {
  rm -f "$T/local/current/backup-info.txt"
  usb_copy_from_local
}
scenario missing
[[ -f "$T/fresh-called" ]] || die "missing_makes_fresh"
ok "missing_makes_fresh"

failed_local() {
  info_ts failed "$(date -Is -d '-1 hour')"
  usb_copy_from_local
}
scenario failed_local
[[ -f "$T/fresh-called" ]] || die "bad_local_makes_fresh"
ok "bad_local_makes_fresh"

FRESH_FAILS=1
set +e
scenario old
rc=$?
set -e
unset FRESH_FAILS
[[ "$rc" != "0" ]] || die "fresh_failure_exits"
grep -q '^FAILED: Fresh local backup failed' "$T/stamp" || die "fresh_failure_reason ($(cat "$T/stamp"))"
ok "fresh_failure_reported"

echo "all $pass USB copy checks passed"
