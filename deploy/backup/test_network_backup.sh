#!/bin/bash
# Tests for stonepi-network-backup (F26) without root, SMB or systemd: the "share" is a
# temp folder (STONEPI_NETWORK_DEST_DIR). Runs on the Pi or in Git Bash; where zstd or
# flock are missing, test-only shims stand in (gzip / no-op).
#   bash deploy/backup/test_network_backup.sh
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
SCRIPT="$HERE/stonepi-network-backup.sh"
T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT

mkdir -p "$T/bin"
if ! command -v zstd >/dev/null 2>&1; then
  printf '#!/bin/bash\n[[ " $* " == *" -d "* ]] && exec gzip -dc\nexec gzip -c\n' > "$T/bin/zstd"
fi
if ! command -v flock >/dev/null 2>&1; then
  printf '#!/bin/bash\nexit 0\n' > "$T/bin/flock"
fi
# No systemctl in tests: the "local backup running" check must not fire.
printf '#!/bin/bash\nexit 3\n' > "$T/bin/systemctl"
chmod +x "$T/bin/"*
export PATH="$T/bin:$PATH"

export STONEPI_BACKUP_CONF="$T/backup.conf"
export STONEPI_NETWORK_SECRETS="$T/secrets"
export STONEPI_NETWORK_STAMP="$T/last-network-backup.txt"
export STONEPI_NETWORK_LOG="$T/backup.log"
export STONEPI_NETWORK_LOCK="$T/lock"
export STONEPI_LOCAL_ROOT="$T/local"
export STONEPI_NETWORK_DEST_DIR="$T/share"
export STONEPI_NETWORK_HOSTNAME="stonepi"
export STONEPI_NETWORK_RETRY_WAITS="0 0"
export TZ=UTC
SHARE_DIR="$T/share/stonepi/stonepi"

pass=0
ok() { echo "ok $1"; pass=$((pass + 1)); }
die() { echo "FAIL $1" >&2; exit 1; }
assert_eq() { [[ "$1" == "$2" ]] || die "$3: got '$1' want '$2'"; ok "$3"; }
stamp() { sed -n "s/^$1=//p" "$STONEPI_NETWORK_STAMP" 2>/dev/null | head -n1; }

write_conf() {
  cat > "$STONEPI_BACKUP_CONF" <<EOF
NETWORK_ENABLED=${1:-1}
NETWORK_PROTOCOL=smb
NETWORK_HOST=proxmox.home
NETWORK_SHARE=backups
NETWORK_PATH=stonepi
NETWORK_SMB_VERSION=3.0
NETWORK_ENCRYPT=0
NETWORK_KEEP_COUNT=${2:-4}
NETWORK_KEEP_DAYS=${3:-0}
EOF
}

make_local() {  # timestamp [status]
  rm -rf "$T/local/current"
  mkdir -p "$T/local/current/databases" "$T/local/current/config"
  head -c 200000 /dev/urandom > "$T/local/current/databases/users.sqlite"
  echo "hello" > "$T/local/current/config/note.txt"
  cat > "$T/local/current/backup-info.txt" <<EOF
STATUS=${2:-ok}
KIND=local
TIMESTAMP=$1
EOF
}

# --- retention_pick (pure) -------------------------------------------------
# shellcheck disable=SC1090
source "$SCRIPT"
names="$(printf 'stonepi-stonepi-2026-11-%s_0330.tar.zst\n' 01 08 15 22 29)"
NOW="$(date -d '2026-12-01 12:00' +%s)"
assert_eq "$(retention_pick 4 0 "$NOW" <<<"$names" | tr '\n' ' ')" "stonepi-stonepi-2026-11-01_0330.tar.zst " "keep4_drops_oldest"
assert_eq "$(retention_pick 1 0 "$NOW" <<<"$names" | wc -l | tr -d ' ')" "4" "keep1_keeps_only_newest"
assert_eq "$(retention_pick 52 10 "$NOW" <<<"$names" | tr '\n' ' ')" "stonepi-stonepi-2026-11-15_0330.tar.zst stonepi-stonepi-2026-11-08_0330.tar.zst stonepi-stonepi-2026-11-01_0330.tar.zst " "age_limit_10_days"
assert_eq "$(retention_pick 4 1 "$(date -d '2027-06-01' +%s)" <<<"$names" | grep -c 2026-11-29 || true)" "0" "newest_survives_age_limit"
assert_eq "$(retention_pick 4 0 "$NOW" </dev/null | wc -l | tr -d ' ')" "0" "empty_folder"
set +e
REASON=""
NETWORK_PROTOCOL=smb NETWORK_HOST='bad host;rm' NETWORK_SHARE=b NETWORK_PATH=x NETWORK_SMB_VERSION=3.0 NETWORK_KEEP_COUNT=4 NETWORK_KEEP_DAYS=0 validate_conf
rc=$?
set -e
assert_eq "$rc" "1" "rejects_bad_host"
NETWORK_PATH="../etc"; NETWORK_HOST=ok
if validate_conf; then die "rejects_dotdot_path"; else ok "rejects_dotdot_path"; fi

run() { bash "$SCRIPT" "$@" 2>>"$T/stderr"; }

# --- off: nothing happens -------------------------------------------------
write_conf 0
make_local "2026-11-29T03:31:10+00:00"
run
[[ ! -f "$STONEPI_NETWORK_STAMP" ]] || die "off_writes_no_stamp"
ok "off_writes_no_stamp"

# --- no local backup: failed stamp, exit 1 --------------------------------
write_conf 1
rm -rf "$T/local/current"
set +e; run; rc=$?; set -e
assert_eq "$rc" "1" "no_local_exit1"
assert_eq "$(stamp STATUS)" "failed" "no_local_stamp_failed"
assert_eq "$(stamp KIND)" "network" "stamp_kind_network"
[[ ! -f "$T/local/last-local-backup.txt" ]] || die "local_stamp_untouched"
ok "local_stamp_untouched"

# --- local backup not good -------------------------------------------------
make_local "2026-11-29T03:31:10+00:00" failed
set +e; run; rc=$?; set -e
assert_eq "$rc" "1" "bad_local_refused"

# --- happy path ------------------------------------------------------------
make_local "2026-11-29T03:31:10+00:00"
run
NAME="stonepi-stonepi-2026-11-29_0331.tar.zst"
[[ -f "$SHARE_DIR/$NAME" ]] || die "archive_on_share (missing $SHARE_DIR/$NAME)"
ok "archive_on_share"
assert_eq "$(stamp STATUS)" "ok" "stamp_ok"
assert_eq "$(stamp DESTINATION)" "smb://proxmox.home/backups/stonepi/stonepi" "destination_label"
want_sha="$(sha256sum "$SHARE_DIR/$NAME" | awk '{print $1}')"
assert_eq "$(awk '{print $1}' "$SHARE_DIR/$NAME.sha256")" "$want_sha" "sidecar_sha_matches"
assert_eq "$(stamp SHA256)" "$want_sha" "stamp_sha_matches"
grep -q '"source_timestamp": "2026-11-29T03:31:10+00:00"' "$SHARE_DIR/stonepi-stonepi-2026-11-29_0331.json" || die "json_sidecar"
ok "json_sidecar"
mkdir -p "$T/unpack"
zstd -d -c < "$SHARE_DIR/$NAME" | tar -C "$T/unpack" -xf -
cmp -s "$T/unpack/databases/users.sqlite" "$T/local/current/databases/users.sqlite" || die "archive_round_trip"
ok "archive_round_trip"
[[ ! -d "$T/local/network-staging" ]] || die "staging_removed"
ok "staging_removed"
ls "$SHARE_DIR" | grep -q partial && die "no_partial_left"
ok "no_partial_left"

assert_eq "$(stamp RESULT)" "sent" "result_sent"
assert_eq "$(stamp BYTES)" "$(stat -c %s "$SHARE_DIR/$NAME")" "stamp_bytes"
[[ -n "$(stamp CHECKED_AT)" ]] || die "checked_at_on_send"
ok "checked_at_on_send"

# --- same local copy again, still on the share: skipped, details kept ------
before="$(stamp TIMESTAMP)"
checked_before="$(stamp CHECKED_AT)"
sleep 1
out="$(run)"
assert_eq "$out" "result=already_sent" "already_sent_output"
assert_eq "$(stamp TIMESTAMP)" "$before" "already_sent_keeps_timestamp"
assert_eq "$(stamp STATUS)" "ok" "already_sent_stays_ok"
assert_eq "$(stamp SHA256)" "$want_sha" "already_sent_keeps_sha"
assert_eq "$(stamp ARCHIVE)" "$NAME" "already_sent_keeps_archive"
assert_eq "$(stamp RESULT)" "already_sent" "result_already_sent"
[[ "$(stamp CHECKED_AT)" != "$checked_before" ]] || die "already_sent_updates_checked_at"
ok "already_sent_updates_checked_at"
assert_eq "$(grep -c '^RESULT=' "$STONEPI_NETWORK_STAMP")" "1" "stamp_has_one_result_line"

# --- copy deleted on the share: sent again ---------------------------------
rm -f "$SHARE_DIR/$NAME"
out="$(run)"
assert_eq "$out" "result=resent_missing" "deleted_copy_resent"
[[ -f "$SHARE_DIR/$NAME" ]] || die "deleted_copy_back"
ok "deleted_copy_back"
assert_eq "$(stamp RESULT)" "resent_missing" "result_resent_missing"

# --- sidecar changed on the share: sent again ------------------------------
echo "0000  $NAME" > "$SHARE_DIR/$NAME.sha256"
out="$(run)"
assert_eq "$out" "result=resent_missing" "changed_sidecar_resent"
assert_eq "$(awk '{print $1}' "$SHARE_DIR/$NAME.sha256")" "$(stamp SHA256)" "sidecar_restored"

# --- share unreachable during the check: failed, not skipped ---------------
echo "a file, not a folder" > "$T/blocked"
set +e
STONEPI_NETWORK_DEST_DIR="$T/blocked/share" run >/dev/null
rc=$?
set -e
assert_eq "$rc" "1" "unreachable_check_exit1"
assert_eq "$(stamp STATUS)" "failed" "unreachable_check_failed"
grep -q "^REASON=Couldn't check the copy on the share" "$STONEPI_NETWORK_STAMP" || die "unreachable_check_reason"
ok "unreachable_check_reason"
# Next run (share back) sends again, because the last result was a failure.
out="$(run)"
assert_eq "$out" "result=sent" "after_failure_sends"

# --- --force sends it again (Send again) -----------------------------------
before="$(stamp TIMESTAMP)"
sleep 1
out="$(run --force)"
assert_eq "$out" "result=resent" "force_output"
[[ "$(stamp TIMESTAMP)" != "$before" ]] || die "force_resends"
ok "force_resends"

# --- retention on the share -----------------------------------------------
for d in 01 08 15 22; do
  n="stonepi-stonepi-2026-11-${d}_0330.tar.zst"
  echo "old $d" > "$SHARE_DIR/$n"
  echo "x  $n" > "$SHARE_DIR/$n.sha256"
  echo "{}" > "$SHARE_DIR/stonepi-stonepi-2026-11-${d}_0330.json"
done
echo "not ours" > "$SHARE_DIR/holiday-photos.zip"
echo "no sidecar" > "$SHARE_DIR/stonepi-stonepi-2026-10-01_0330.tar.zst"
echo "half" > "$SHARE_DIR/stonepi-stonepi-2026-10-02_0330.tar.zst.partial"
touch -d '2026-10-03' "$SHARE_DIR/stonepi-stonepi-2026-10-01_0330.tar.zst" "$SHARE_DIR/stonepi-stonepi-2026-10-02_0330.tar.zst.partial"
make_local "2026-12-06T03:30:40+00:00"
run
kept="$(cd "$SHARE_DIR" && ls stonepi-stonepi-*.tar.zst | tr '\n' ' ')"
assert_eq "$kept" "stonepi-stonepi-2026-11-15_0330.tar.zst stonepi-stonepi-2026-11-22_0330.tar.zst stonepi-stonepi-2026-11-29_0331.tar.zst stonepi-stonepi-2026-12-06_0330.tar.zst " "retention_keeps_4"
[[ ! -f "$SHARE_DIR/stonepi-stonepi-2026-11-08_0330.tar.zst.sha256" && ! -f "$SHARE_DIR/stonepi-stonepi-2026-11-08_0330.json" ]] || die "retention_removes_sidecars"
ok "retention_removes_sidecars"
[[ -f "$SHARE_DIR/holiday-photos.zip" ]] || die "foreign_files_left_alone"
ok "foreign_files_left_alone"
[[ ! -f "$SHARE_DIR/stonepi-stonepi-2026-10-02_0330.tar.zst.partial" ]] || die "stale_partial_removed"
ok "stale_partial_removed"
assert_eq "$(stamp KEPT)" "4" "stamp_kept"
assert_eq "$(stamp PRUNED)" "2" "stamp_pruned"

# --- keep count from settings ---------------------------------------------
write_conf 1 2
make_local "2026-12-13T03:30:00+00:00"
run
assert_eq "$(cd "$SHARE_DIR" && ls stonepi-stonepi-*.tar.zst | wc -l | tr -d ' ')" "2" "keep_count_setting"

# --- encrypted copy --------------------------------------------------------
if command -v openssl >/dev/null 2>&1; then
  export STONEPI_BACKUP_KEY="$T/backup.key"
  # Git Bash: native openssl can't open /tmp paths inside "file:..." arguments.
  if command -v cygpath >/dev/null 2>&1; then
    STONEPI_BACKUP_KEY="$(cygpath -m "$STONEPI_BACKUP_KEY")"
  fi
  openssl rand -hex -out "$STONEPI_BACKUP_KEY" 32
  write_conf 1 4
  sed -i 's/^NETWORK_ENCRYPT=0/NETWORK_ENCRYPT=1/' "$STONEPI_BACKUP_CONF"
  make_local "2026-12-20T03:30:00+00:00"
  run
  ENC="stonepi-stonepi-2026-12-20_0330.tar.zst.enc"
  [[ -f "$SHARE_DIR/$ENC" ]] || die "encrypted_archive"
  rm -rf "$T/unpack2"; mkdir -p "$T/unpack2"
  openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -pass "file:$STONEPI_BACKUP_KEY" -in "$SHARE_DIR/$ENC" \
    | zstd -d -c | tar -C "$T/unpack2" -xf -
  cmp -s "$T/unpack2/config/note.txt" "$T/local/current/config/note.txt" || die "encrypted_round_trip"
  ok "encrypted_round_trip"
  assert_eq "$(stamp ENCRYPTED)" "1" "stamp_encrypted"
fi

# --- connection test --------------------------------------------------------
out="$(bash "$SCRIPT" --test 2>/dev/null)"
grep -q '^ok=1$' <<<"$out" || die "test_mode_ok ($out)"
ok "test_mode_ok"
ls -A "$SHARE_DIR" | grep -q stonepi-test && die "test_file_removed"
ok "test_file_removed"

# --- list the copies on the share -------------------------------------------
PY=python3
command -v python3 >/dev/null 2>&1 && python3 -c 'import sys' 2>/dev/null || PY=python
export STONEPI_PYTHON="$PY"
listing="$(bash "$SCRIPT" --list 2>/dev/null)"
"$PY" -c '
import json, sys
data = json.loads(sys.argv[1])
assert data["ok"], data
names = [c["name"] for c in data["copies"]]
assert names == sorted(names, reverse=True), names
assert "stonepi-stonepi-2026-12-20_0330.tar.zst.enc" in names, names
assert "holiday-photos.zip" not in names
enc = [c for c in data["copies"] if c["name"].endswith(".enc")][0]
assert enc["encrypted"] and enc["source_timestamp"] == "2026-12-20T03:30:00+00:00", enc
' "$listing" || die "list_copies ($listing)"
ok "list_copies"

# --- fetch a copy for restore ----------------------------------------------------
PLAIN="stonepi-stonepi-2026-12-13_0330.tar.zst"
[[ -f "$SHARE_DIR/$PLAIN" ]] || die "fetch_fixture_present"
fetched="$(bash "$SCRIPT" --fetch "$PLAIN" 2>/dev/null)"
assert_eq "$fetched" "$T/local/network-restore/stonepi-stonepi-2026-12-13_0330" "fetch_path"
[[ -f "$fetched/backup-info.txt" && -f "$fetched/databases/users.sqlite" ]] || die "fetch_unpacked"
ok "fetch_unpacked"
[[ ! -f "$T/local/network-restore/$PLAIN" ]] || die "fetch_removes_archive"
ok "fetch_removes_archive"
if command -v openssl >/dev/null 2>&1; then
  fetched="$(bash "$SCRIPT" --fetch "$ENC" 2>/dev/null)"
  cmp -s "$fetched/config/note.txt" "$T/local/current/config/note.txt" || die "fetch_encrypted"
  ok "fetch_encrypted"
fi
# A copy whose checksum doesn't match is never unpacked.
cp "$SHARE_DIR/$PLAIN" "$T/plain.bak"
printf 'x' >> "$SHARE_DIR/$PLAIN"
set +e; bash "$SCRIPT" --fetch "$PLAIN" >/dev/null 2>"$T/fetch.err"; rc=$?; set -e
mv "$T/plain.bak" "$SHARE_DIR/$PLAIN"
assert_eq "$rc" "1" "fetch_bad_checksum_refused"
grep -q "Checksum didn't match" "$T/fetch.err" || die "fetch_bad_checksum_reason"
[[ ! -d "$T/local/network-restore" ]] || die "fetch_bad_checksum_cleans_up"
ok "fetch_bad_checksum_cleans_up"
set +e; bash "$SCRIPT" --fetch "../../etc/passwd" >/dev/null 2>&1; rc=$?; set -e
assert_eq "$rc" "2" "fetch_refuses_odd_names"

# --- SFTP settings --------------------------------------------------------------
cat >> "$STONEPI_BACKUP_CONF" <<'EOF'
NETWORK_PROTOCOL=sftp
NETWORK_SFTP_USER=
EOF
out="$(bash "$SCRIPT" --test 2>/dev/null || true)"
grep -q "SFTP username" <<<"$out" || die "sftp_needs_user ($out)"
ok "sftp_needs_user"
sed -i 's/^NETWORK_SFTP_USER=$/NETWORK_SFTP_USER=pi-backup/' "$STONEPI_BACKUP_CONF"
(
  # shellcheck disable=SC1090
  source "$SCRIPT"
  load_conf
  validate_conf || die "sftp_valid ($REASON)"
  assert_eq "$(destination_label)" "sftp://pi-backup@proxmox.home/stonepi/stonepi" "sftp_destination_label"
  NETWORK_PORT=2222
  assert_eq "$(host_key_name)" "[proxmox.home]:2222" "sftp_host_key_name_port"
  NETWORK_PORT=
  assert_eq "$(host_key_name)" "proxmox.home" "sftp_host_key_name"
)
# The SFTP path refuses to connect without a key or a confirmed host key.
(
  # shellcheck disable=SC1090
  source "$SCRIPT"
  load_conf
  validate_conf
  DEST_DIR_OVERRIDE=""
  MOUNT="$T/mnt"
  set +e; share_mount; rc=$?; set -e
  [[ "$rc" == "2" && "$REASON" == *"No SFTP key"* ]] || die "sftp_needs_key ($rc $REASON)"
  mkdir -p "$STONEPI_NETWORK_SECRETS"; touch "$STONEPI_NETWORK_SECRETS/sftp_ed25519"
  set +e; share_mount; rc=$?; set -e
  [[ "$rc" == "2" && "$REASON" == *"host key"* ]] || die "sftp_needs_trusted_host ($rc $REASON)"
)
ok "sftp_refuses_without_key_or_host_key"

echo "all $pass network backup checks passed"
