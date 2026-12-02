#!/bin/bash
# StonePi network backup (F26): send the latest local backup to an SMB share or an SFTP
# server.
#
#   stonepi-network-backup              send /var/backups/stonepi/current (runs after a
#                                       successful local backup, or from Send now); a local
#                                       copy already on the share is only checked
#   stonepi-network-backup --force      send even if this local copy was sent before
#   stonepi-network-backup --test       connect, write + read back + delete a 1 MiB test
#                                       file, report free space (works while Network is off)
#   stonepi-network-backup --scan-host  SFTP: print the server's host key fingerprints
#   stonepi-network-backup --list       JSON list of the copies on the share
#   stonepi-network-backup --fetch NAME download NAME, check its SHA-256, unpack it under
#                                       /var/backups/stonepi/network-restore/ and print that path
#
# The local backup is never touched: this job has its own unit, lock and stamp
# (/var/lib/stonepi/last-network-backup.txt). Nothing on the share is deleted until a new
# copy has been uploaded, read back over the network and its SHA-256 matched.
#
# Settings: NETWORK_* in /etc/stonepi/backup.conf (written by stonepi-backup-helper
# network-config). Sign-in, root 0600 in /etc/stonepi/backup-network/: smb.cred (SMB), or
# sftp_ed25519 + known_hosts (SFTP, key only; the server is mounted with sshfs, which speaks
# SFTP, so both protocols share the same upload, read-back and retention code).
set -euo pipefail

CONF="${STONEPI_BACKUP_CONF:-/etc/stonepi/backup.conf}"
SECRETS_DIR="${STONEPI_NETWORK_SECRETS:-/etc/stonepi/backup-network}"
BACKUP_KEY_FILE="${STONEPI_BACKUP_KEY:-/etc/stonepi/backup.key}"
STAMP="${STONEPI_NETWORK_STAMP:-/var/lib/stonepi/last-network-backup.txt}"
LOG="${STONEPI_NETWORK_LOG:-/var/log/stonepi-backup.log}"
LOCK="${STONEPI_NETWORK_LOCK:-/run/lock/stonepi-network-backup.lock}"
MOUNT="${STONEPI_NETWORK_MOUNT:-/mnt/stonepi-network}"
# Testing only: use this folder as the share instead of mounting one.
DEST_DIR_OVERRIDE="${STONEPI_NETWORK_DEST_DIR:-}"
# Waits between attempts (seconds): "60 300" = 3 attempts, 1 and 5 minutes apart.
RETRY_WAITS="${STONEPI_NETWORK_RETRY_WAITS:-60 300}"
HOST_SHORT="${STONEPI_NETWORK_HOSTNAME:-$(hostname -s 2>/dev/null || hostname)}"
ENC_EXT=".enc"

LOCAL_ROOT=/var/backups/stonepi
NETWORK_ENABLED=0
NETWORK_PROTOCOL=smb
NETWORK_HOST=
NETWORK_PORT=
NETWORK_SHARE=
NETWORK_PATH=stonepi
NETWORK_SMB_VERSION=3.0
NETWORK_SFTP_USER=
NETWORK_ENCRYPT=0
NETWORK_KEEP_COUNT=4
NETWORK_KEEP_DAYS=0

MOUNTED_ROOT=""
STAGING=""
REASON=""

log() {
  mkdir -p "$(dirname "$LOG")" 2>/dev/null || true
  echo "$(date -Is) [network] $*" | tee -a "$LOG" >&2
}

is_true() { [[ "${1:-}" =~ ^(1|true|yes|on)$ ]]; }

load_conf() {
  if [[ -f "$CONF" ]]; then
    # shellcheck disable=SC1090
    source "$CONF"
  fi
  LOCAL_ROOT="${STONEPI_LOCAL_ROOT:-${LOCAL_ROOT:-/var/backups/stonepi}}"
}

# Same rules as stonepi-backup-helper network-config; repeated here because the file is
# sourced by root and could have been edited by hand.
validate_conf() {
  case "$NETWORK_PROTOCOL" in smb|sftp) ;; *)
    REASON="Protocol must be smb or sftp"; return 1 ;;
  esac
  if [[ -z "$NETWORK_HOST" || ! "$NETWORK_HOST" =~ ^[A-Za-z0-9._-]+$ || "$NETWORK_HOST" == -* ]]; then
    REASON="Set the server address (NETWORK_HOST)"; return 1
  fi
  if [[ "$NETWORK_PROTOCOL" == "smb" ]]; then
    if [[ -z "$NETWORK_SHARE" || ! "$NETWORK_SHARE" =~ ^[A-Za-z0-9._\ \$-]+$ ]]; then
      REASON="Set the share name (NETWORK_SHARE)"; return 1
    fi
  else
    if [[ -z "$NETWORK_SFTP_USER" || ! "$NETWORK_SFTP_USER" =~ ^[A-Za-z0-9._][A-Za-z0-9._-]{0,63}$ ]]; then
      REASON="Set the SFTP username (NETWORK_SFTP_USER)"; return 1
    fi
  fi
  if [[ ! "$NETWORK_PATH" =~ ^[A-Za-z0-9._/\ -]*$ || "$NETWORK_PATH" == *..* ]]; then
    REASON="Folder (NETWORK_PATH) may only use letters, digits, . _ - / and spaces"; return 1
  fi
  if [[ -n "$NETWORK_PORT" ]] && { [[ ! "$NETWORK_PORT" =~ ^[0-9]{1,5}$ ]] || (( 10#$NETWORK_PORT < 1 || 10#$NETWORK_PORT > 65535 )); }; then
    REASON="Port must be 1-65535"; return 1
  fi
  case "$NETWORK_SMB_VERSION" in 3.1.1|3.0|2.1) ;; *)
    REASON="SMB version must be 3.1.1, 3.0 or 2.1"; return 1 ;;
  esac
  if [[ ! "$NETWORK_KEEP_COUNT" =~ ^[0-9]+$ ]] || (( 10#$NETWORK_KEEP_COUNT < 1 || 10#$NETWORK_KEEP_COUNT > 52 )); then
    REASON="Keep count must be 1-52"; return 1
  fi
  if [[ ! "$NETWORK_KEEP_DAYS" =~ ^[0-9]+$ ]] || (( 10#$NETWORK_KEEP_DAYS > 3650 )); then
    REASON="Keep days must be 0-3650"; return 1
  fi
  NETWORK_KEEP_COUNT=$((10#$NETWORK_KEEP_COUNT))
  NETWORK_KEEP_DAYS=$((10#$NETWORK_KEEP_DAYS))
  return 0
}

destination_label() {
  local port="" path="${NETWORK_PATH#/}"
  path="${path%/}"
  [[ -n "$NETWORK_PORT" ]] && port=":$NETWORK_PORT"
  if [[ "$NETWORK_PROTOCOL" == "sftp" ]]; then
    # Relative folder = under the account's home on the server.
    echo "sftp://${NETWORK_SFTP_USER}@${NETWORK_HOST}${port}/${path:+$path/}${HOST_SHORT}"
  else
    echo "smb://${NETWORK_HOST}${port}/${NETWORK_SHARE}${path:+/$path}/${HOST_SHORT}"
  fi
}

# known_hosts entry name for the server ("[host]:port" when not 22).
host_key_name() {
  if [[ -n "$NETWORK_PORT" && "$NETWORK_PORT" != "22" ]]; then
    echo "[${NETWORK_HOST}]:${NETWORK_PORT}"
  else
    echo "$NETWORK_HOST"
  fi
}

host_is_trusted() {
  [[ -f "$SECRETS_DIR/known_hosts" ]] && ssh-keygen -F "$(host_key_name)" -f "$SECRETS_DIR/known_hosts" >/dev/null 2>&1
}

# "SHA256:… (ED25519)" lines for the server's host keys, newest algorithms first.
scan_host_keys() {
  local port="${NETWORK_PORT:-22}" keys
  keys="$(ssh-keyscan -T 10 -p "$port" -t ed25519,ecdsa,rsa "$NETWORK_HOST" 2>/dev/null)" || true
  [[ -n "$keys" ]] || return 1
  ssh-keygen -lf - <<<"$keys" 2>/dev/null | awk '{print $2" "$NF}'
}

dest_dir() {
  local path="${NETWORK_PATH#/}"
  path="${path%/}"
  echo "${MOUNTED_ROOT}${path:+/$path}/${HOST_SHORT}"
}

# --- connection -----------------------------------------------------------
# share_mount sets MOUNTED_ROOT; on failure sets REASON and returns 1 (worth retrying)
# or 2 (won't fix itself: sign-in, missing share, unsupported version, host key).
share_mount() {
  if [[ -n "$DEST_DIR_OVERRIDE" ]]; then
    if ! mkdir -p "$DEST_DIR_OVERRIDE" 2>/dev/null; then
      REASON="Couldn't reach the test share ($DEST_DIR_OVERRIDE)"
      return 1
    fi
    MOUNTED_ROOT="$DEST_DIR_OVERRIDE"
    return 0
  fi
  mkdir -p "$MOUNT"
  if findmnt -rn "$MOUNT" >/dev/null 2>&1; then
    umount "$MOUNT" 2>/dev/null || umount -l "$MOUNT" 2>/dev/null || true
  fi
  if [[ "$NETWORK_PROTOCOL" == "sftp" ]]; then
    sftp_mount
  else
    smb_mount
  fi
}

sftp_mount() {
  if [[ ! -f "$SECRETS_DIR/sftp_ed25519" ]]; then
    REASON="No SFTP key yet (create one and add it to the server's authorized_keys)"
    return 2
  fi
  if ! host_is_trusted; then
    REASON="The server's host key isn't confirmed yet (run Test connection and confirm it)"
    return 2
  fi
  if ! command -v sshfs >/dev/null 2>&1; then
    REASON="SFTP support missing on the Pi (install sshfs)"
    return 2
  fi
  local opts out
  opts="IdentityFile=$SECRETS_DIR/sftp_ed25519,IdentitiesOnly=yes,UserKnownHostsFile=$SECRETS_DIR/known_hosts"
  opts="$opts,StrictHostKeyChecking=yes,BatchMode=yes,PasswordAuthentication=no,ConnectTimeout=15"
  opts="$opts,ServerAliveInterval=15,ServerAliveCountMax=4,nosuid,nodev,noexec"
  [[ -n "$NETWORK_PORT" ]] && opts="$opts,port=$NETWORK_PORT"
  if out="$(sshfs "${NETWORK_SFTP_USER}@${NETWORK_HOST}:" "$MOUNT" -o "$opts" 2>&1)"; then
    MOUNTED_ROOT="$MOUNT"
    return 0
  fi
  log "sshfs failed: ${out//$'\n'/ }"
  case "$out" in
    *"Host key verification failed"*|*"REMOTE HOST IDENTIFICATION HAS CHANGED"*)
      REASON="${NETWORK_HOST}'s host key has changed; confirm it again only if you expected that"; return 2 ;;
    *"Permission denied"*)
      REASON="Sign-in refused by ${NETWORK_HOST} (is the Pi's key in ${NETWORK_SFTP_USER}'s authorized_keys?)"; return 2 ;;
    *"fuse: device not found"*|*"fusermount"*)
      REASON="SFTP support missing on the Pi (FUSE isn't available)"; return 2 ;;
    *"Could not resolve hostname"*)
      REASON="Couldn't find ${NETWORK_HOST} on the network (name not resolved)"; return 1 ;;
    *"Connection refused"*)
      REASON="${NETWORK_HOST} refused the connection (is SSH running on port ${NETWORK_PORT:-22}?)"; return 1 ;;
    *)
      REASON="Couldn't reach ${NETWORK_HOST} (${out%%$'\n'*})"; return 1 ;;
  esac
}

smb_mount() {
  if [[ ! -f "$SECRETS_DIR/smb.cred" ]]; then
    REASON="No SMB username and password saved"
    return 2
  fi
  local opts out
  opts="credentials=$SECRETS_DIR/smb.cred,vers=${NETWORK_SMB_VERSION},nosuid,nodev,noexec,uid=0,gid=0,file_mode=0600,dir_mode=0700"
  [[ -n "$NETWORK_PORT" ]] && opts="$opts,port=$NETWORK_PORT"
  if out="$(mount -t cifs "//${NETWORK_HOST}/${NETWORK_SHARE}" "$MOUNT" -o "$opts" 2>&1)"; then
    MOUNTED_ROOT="$MOUNT"
    return 0
  fi
  log "mount failed: ${out//$'\n'/ }"
  case "$out" in
    *"error(13)"*|*"Permission denied"*)
      REASON="Sign-in refused by ${NETWORK_HOST} (check the SMB username and password)"; return 2 ;;
    *"error(2)"*|*"No such file"*)
      REASON="Share '${NETWORK_SHARE}' not found on ${NETWORK_HOST}"; return 2 ;;
    *"error(95)"*|*"Operation not supported"*)
      REASON="${NETWORK_HOST} doesn't accept SMB ${NETWORK_SMB_VERSION}"; return 2 ;;
    *"unknown filesystem type"*|*"wrong fs type"*)
      REASON="SMB support missing on the Pi (install cifs-utils)"; return 2 ;;
    *"could not resolve"*|*"resolve address"*)
      REASON="Couldn't find ${NETWORK_HOST} on the network (name not resolved)"; return 1 ;;
    *)
      REASON="Couldn't reach ${NETWORK_HOST} (${out%%$'\n'*})"; return 1 ;;
  esac
}

share_umount() {
  if [[ -n "$DEST_DIR_OVERRIDE" || -z "$MOUNTED_ROOT" ]]; then
    MOUNTED_ROOT=""
    return 0
  fi
  if findmnt -rn "$MOUNT" >/dev/null 2>&1; then
    umount "$MOUNT" 2>/dev/null || umount -l "$MOUNT" 2>/dev/null || true
  fi
  MOUNTED_ROOT=""
}

# Unmount and mount again so the read-back is a real network read, not page cache.
share_remount() {
  share_umount
  share_mount
}

sha_of() { sha256sum "$1" | awk '{print $1}'; }

human_kb() {
  local kb="${1:-0}"
  if command -v numfmt >/dev/null 2>&1; then
    numfmt --to=iec --suffix=B "$((kb * 1024))"
  else
    echo "$((kb / 1024))MiB"
  fi
}

info_get() {  # file key
  [[ -f "$1" ]] || return 0
  sed -n "s/^$2=//p" "$1" | head -n1
}

# --- retention ------------------------------------------------------------
# Committed copies only: our name pattern *and* a .sha256 next to it.
list_committed() {  # dir
  local d="$1" f n
  local re="^stonepi-${HOST_SHORT}-[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{4}\.tar\.zst(\.enc)?$"
  for f in "$d"/stonepi-"$HOST_SHORT"-*; do
    [[ -f "$f" ]] || continue
    n="$(basename "$f")"
    [[ "$n" =~ $re ]] || continue
    [[ -f "$f.sha256" ]] || continue
    echo "$n"
  done
}

# stdin: committed names. Prints the names to delete, given keep count, keep days
# (0 = no age limit) and now (epoch). The newest copy is never printed.
retention_pick() {
  local keep="$1" days="$2" now="$3" i=0 name when epoch
  sort -r | while IFS= read -r name; do
    [[ -n "$name" ]] || continue
    i=$((i + 1))
    (( i == 1 )) && continue
    if (( i > keep )); then
      echo "$name"
      continue
    fi
    if (( days > 0 )); then
      when="$(sed -E 's/.*-([0-9]{4}-[0-9]{2}-[0-9]{2})_([0-9]{2})([0-9]{2})\.tar\.zst(\.enc)?$/\1 \2:\3/' <<<"$name")"
      epoch="$(date -d "$when" +%s 2>/dev/null || echo "$now")"
      if (( now - epoch > days * 86400 )); then
        echo "$name"
      fi
    fi
  done
}

json_name() {  # archive name -> sidecar json name
  local n="$1"
  n="${n%"$ENC_EXT"}"
  echo "${n%.tar.zst}.json"
}

apply_retention() {  # dir ; sets PRUNED, KEPT
  local d="$1" n
  PRUNED=0
  while IFS= read -r n; do
    [[ -n "$n" ]] || continue
    rm -f -- "$d/$n" "$d/$n.sha256" "$d/$(json_name "$n")"
    log "Retention: removed $n"
    PRUNED=$((PRUNED + 1))
  done < <(list_committed "$d" | retention_pick "$NETWORK_KEEP_COUNT" "$NETWORK_KEEP_DAYS" "$(date +%s)")
  KEPT="$(list_committed "$d" | wc -l | tr -d ' ')"
}

# Leftovers from interrupted runs: .partial files, and archives that never got their
# .sha256 (crash between rename and sidecar). Only ours, only older than a day.
clean_leftovers() {  # dir
  local d="$1" f n
  local re="^stonepi-${HOST_SHORT}-[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{4}\.tar\.zst(\.enc)?(\.partial)?$"
  while IFS= read -r f; do
    n="$(basename "$f")"
    [[ "$n" =~ $re ]] || continue
    if [[ "$n" == *.partial || ! -f "$f.sha256" ]]; then
      rm -f -- "$f"
      log "Removed leftover $n"
    fi
  done < <(find "$d" -maxdepth 1 -type f -name "stonepi-${HOST_SHORT}-*" -mmin +1440 2>/dev/null)
}

# --- stamp ----------------------------------------------------------------
write_stamp() {
  mkdir -p "$(dirname "$STAMP")"
  local tmp="${STAMP}.tmp"
  cat > "$tmp"
  chmod 644 "$tmp" 2>/dev/null || true
  mv -f "$tmp" "$STAMP"
}

fail() {
  REASON="$1"
  log "NETWORK BACKUP FAILED: $REASON"
  write_stamp <<EOF
STATUS=failed
KIND=network
TIMESTAMP=$(date -Is)
SOURCE_TIMESTAMP=${SRC_TS:-}
DESTINATION=$(destination_label)
ATTEMPTS=${ATTEMPTS:-0}
REASON=$REASON
EOF
  exit 1
}

cleanup() {
  share_umount
  if [[ -n "$STAGING" ]]; then
    rm -rf -- "$STAGING"
  fi
}

take_lock() {
  mkdir -p "$(dirname "$LOCK")" 2>/dev/null || true
  exec 9>"$LOCK"
  flock -n 9
}

# --- pack -----------------------------------------------------------------
pack_archive() {  # src_dir out_file
  local src="$1" out="$2" st
  set +e
  if is_true "$NETWORK_ENCRYPT"; then
    tar --warning=no-file-ignored -C "$src" -cf - . | zstd -q -T2 -3 -c \
      | openssl enc -aes-256-cbc -pbkdf2 -iter 600000 -salt -pass "file:${BACKUP_KEY_FILE}" > "$out"
    st="${PIPESTATUS[*]}"
  else
    tar --warning=no-file-ignored -C "$src" -cf - . | zstd -q -T2 -3 -c > "$out"
    st="${PIPESTATUS[*]}"
  fi
  set -e
  local tar_rc="${st%% *}" rest="${st#* }" rc
  # tar 1 = "some files differ": the local copy is static, so treat as a warning.
  if (( tar_rc > 1 )); then
    return 1
  fi
  for rc in $rest; do
    (( rc == 0 )) || return 1
  done
  return 0
}

# --- one send attempt -----------------------------------------------------
# Returns 0 ok, 1 worth retrying, 2 won't fix itself. Sets REASON on failure.
try_send() {
  local rc dest partial remote_sha avail_kb need_kb
  share_mount || { rc=$?; return "$rc"; }
  dest="$(dest_dir)"
  if ! mkdir -p "$dest" 2>/dev/null; then
    REASON="Couldn't create the folder on the share (check the account can write to it)"
    share_umount
    return 2
  fi
  avail_kb="$(df -Pk "$dest" | awk 'NR==2{print $4}')"
  need_kb=$(( ARCHIVE_BYTES / 1024 + 1024 ))
  if [[ -n "$avail_kb" ]] && (( avail_kb < need_kb )); then
    REASON="Share is full (needs $(human_kb "$need_kb"), $(human_kb "$avail_kb") free)"
    share_umount
    return 2
  fi
  partial="$dest/$NAME.partial"
  log "Uploading $NAME ($(human_kb $((ARCHIVE_BYTES / 1024)))) to $(destination_label)"
  if ! cp -- "$ARCHIVE" "$partial"; then
    REASON="Upload to ${NETWORK_HOST} failed"
    rm -f -- "$partial" 2>/dev/null || true
    share_umount
    return 1
  fi
  sync 2>/dev/null || true
  share_remount || { rc=$?; REASON="Lost the share before checking the upload: $REASON"; return "$rc"; }
  dest="$(dest_dir)"
  partial="$dest/$NAME.partial"
  if ! remote_sha="$(sha_of "$partial" 2>/dev/null)"; then
    REASON="Couldn't read the upload back from ${NETWORK_HOST}"
    rm -f -- "$partial" 2>/dev/null || true
    share_umount
    return 1
  fi
  if [[ "$remote_sha" != "$ARCHIVE_SHA" ]]; then
    REASON="Checksum didn't match after upload"
    log "SHA-256 mismatch: local $ARCHIVE_SHA remote $remote_sha"
    rm -f -- "$partial" 2>/dev/null || true
    share_umount
    return 1
  fi
  log "SHA-256 verified on the share ($ARCHIVE_SHA)"

  # Commit: final name, then the .sha256 that marks it as a good copy. (Runs with errexit off
  # under with_retries, so each step is checked.)
  if ! mv -f -- "$partial" "$dest/$NAME" \
    || ! printf '%s  %s\n' "$ARCHIVE_SHA" "$NAME" > "$dest/$NAME.sha256"; then
    REASON="Couldn't finish the upload on ${NETWORK_HOST} (rename or checksum file)"
    rm -f -- "$partial" "$dest/$NAME.sha256" 2>/dev/null || true
    share_umount
    return 1
  fi
  cat > "$dest/$(json_name "$NAME")" <<EOF
{
  "kind": "network",
  "host": "${HOST_SHORT}",
  "archive": "${NAME}",
  "sha256": "${ARCHIVE_SHA}",
  "bytes": ${ARCHIVE_BYTES},
  "encrypted": $(is_true "$NETWORK_ENCRYPT" && echo true || echo false),
  "source_timestamp": "${SRC_TS}",
  "source_status": "${SRC_STATUS}",
  "source_size_kb": ${SRC_KB},
  "sent_at": "$(date -Is)"
}
EOF

  apply_retention "$dest"
  clean_leftovers "$dest"
  DEST_TOTAL_KB="$(df -Pk "$dest" | awk 'NR==2{print $2}')"
  DEST_AVAIL_KB="$(df -Pk "$dest" | awk 'NR==2{print $4}')"
  share_umount
  return 0
}

send_main() {
  local force="$1"
  load_conf
  if ! is_true "$NETWORK_ENABLED"; then
    log "Network backup is off; nothing to send"
    return 0
  fi
  validate_conf || fail "$REASON"
  if ! take_lock; then
    log "A network backup is already running; leaving it to finish"
    return 0
  fi
  # Only the local backup rewrites what we read; USB just copies it too.
  if command -v systemctl >/dev/null 2>&1; then
    if systemctl is-active --quiet stonepi-local-backup.service 2>/dev/null; then
      log "A local backup is running; the network copy is sent after it finishes"
      return 0
    fi
  fi
  trap cleanup EXIT

  local current="$LOCAL_ROOT/current" info prev_status prev_src
  info="$current/backup-info.txt"
  [[ -f "$info" ]] || fail "No local backup to send (turn on Local, or run it first)"
  SRC_STATUS="$(info_get "$info" STATUS)"
  SRC_TS="$(info_get "$info" TIMESTAMP)"
  case "$SRC_STATUS" in ok|partial) ;; *)
    fail "The latest local backup isn't usable (status ${SRC_STATUS:-unknown})" ;;
  esac
  prev_status="$(info_get "$STAMP" STATUS)"
  prev_src="$(info_get "$STAMP" SOURCE_TIMESTAMP)"
  RESULT="sent"
  [[ "$force" == "1" ]] && RESULT="resent"
  if [[ "$force" != "1" && "$prev_status" == "ok" && -n "$SRC_TS" && "$prev_src" == "$SRC_TS" ]]; then
    # Our stamp says it's there; make sure the share agrees before skipping.
    PREV_ARCHIVE="$(info_get "$STAMP" ARCHIVE)"
    PREV_SHA="$(info_get "$STAMP" SHA256)"
    PREV_BYTES="$(info_get "$STAMP" BYTES)"
    CHECK_FOUND=0
    if [[ -n "$PREV_ARCHIVE" && -n "$PREV_SHA" ]]; then
      with_retries try_check || fail "Couldn't check the copy on the share: $REASON"
    fi
    if (( CHECK_FOUND == 1 )); then
      mark_already_sent
      log "Local backup from $SRC_TS is already on the share ($PREV_ARCHIVE); nothing to send (use --force to send again)"
      echo "result=already_sent"
      return 0
    fi
    log "Local backup from $SRC_TS was sent before, but the copy on the share is missing or changed; sending it again"
    RESULT="resent_missing"
  fi
  if is_true "$NETWORK_ENCRYPT" && [[ ! -f "$BACKUP_KEY_FILE" ]]; then
    fail "Backup key missing ($BACKUP_KEY_FILE); can't encrypt the copy"
  fi

  local when
  when="$(date -d "$SRC_TS" +%Y-%m-%d_%H%M 2>/dev/null || date +%Y-%m-%d_%H%M)"
  NAME="stonepi-${HOST_SHORT}-${when}.tar.zst"
  is_true "$NETWORK_ENCRYPT" && NAME="${NAME}${ENC_EXT}"

  STAGING="$LOCAL_ROOT/network-staging"
  rm -rf -- "$STAGING"
  mkdir -p "$STAGING"
  chmod 700 "$STAGING"
  SRC_KB="$(du -sk "$current" | awk '{print $1}')"
  local avail_kb need_kb
  avail_kb="$(df -Pk "$STAGING" | awk 'NR==2{print $4}')"
  need_kb=$(( SRC_KB + 102400 ))
  if (( ${avail_kb:-0} < need_kb )); then
    fail "Not enough space on the SD card to pack the network copy (needs about $(human_kb "$need_kb"))"
  fi

  log "Packing local backup from $SRC_TS ($(human_kb "$SRC_KB"))"
  ARCHIVE="$STAGING/$NAME"
  pack_archive "$current" "$ARCHIVE" || fail "Couldn't pack the local backup"
  ARCHIVE_BYTES="$(stat -c %s "$ARCHIVE")"
  ARCHIVE_SHA="$(sha_of "$ARCHIVE")"
  log "Packed $NAME ($(human_kb $((ARCHIVE_BYTES / 1024))), sha256 $ARCHIVE_SHA)"

  with_retries try_send || fail "$REASON"

  local now
  now="$(date -Is)"
  write_stamp <<EOF
STATUS=ok
KIND=network
TIMESTAMP=$now
SOURCE_TIMESTAMP=$SRC_TS
DESTINATION=$(destination_label)
ARCHIVE=$NAME
SIZE=$(human_kb $((ARCHIVE_BYTES / 1024)))
SIZE_KB=$((ARCHIVE_BYTES / 1024))
BYTES=$ARCHIVE_BYTES
SHA256=$ARCHIVE_SHA
ENCRYPTED=$(is_true "$NETWORK_ENCRYPT" && echo 1 || echo 0)
ATTEMPTS=$ATTEMPTS
KEPT=${KEPT:-0}
PRUNED=${PRUNED:-0}
DEST_TOTAL_KB=${DEST_TOTAL_KB:-}
DEST_AVAIL_KB=${DEST_AVAIL_KB:-}
CHECKED_AT=$now
RESULT=$RESULT
EOF
  log "NETWORK BACKUP COMPLETE $NAME -> $(destination_label) (kept ${KEPT:-0}, removed ${PRUNED:-0})"
  echo "result=$RESULT"
}

# Run try_send / try_check with the retry waits. Sets ATTEMPTS; returns 0 or the last
# failure code with REASON set.
with_retries() {
  local fn="$1" waits=($RETRY_WAITS) max rc=1
  max=$(( ${#waits[@]} + 1 ))
  ATTEMPTS=0
  while (( ATTEMPTS < max )); do
    ATTEMPTS=$((ATTEMPTS + 1))
    REASON=""
    set +e
    "$fn"
    rc=$?
    set -e
    (( rc == 0 )) && return 0
    log "Attempt $ATTEMPTS/$max failed: $REASON"
    (( rc == 2 )) && break
    if (( ATTEMPTS < max )); then
      log "Trying again in ${waits[$((ATTEMPTS - 1))]}s"
      sleep "${waits[$((ATTEMPTS - 1))]}"
    fi
  done
  return "$rc"
}

# Is the copy our stamp names still on the share, with its .sha256 and size unchanged?
# Reads the sidecar and file size only (no download). Sets CHECK_FOUND=1 if so.
try_check() {
  local rc dest f sidecar_sha size
  share_mount || { rc=$?; return "$rc"; }
  dest="$(dest_dir)"
  f="$dest/$PREV_ARCHIVE"
  CHECK_FOUND=0
  if [[ -f "$f" && -f "$f.sha256" ]]; then
    sidecar_sha="$(awk '{print $1; exit}' "$f.sha256" 2>/dev/null || true)"
    size="$(stat -c %s "$f" 2>/dev/null || true)"
    if [[ "$sidecar_sha" == "$PREV_SHA" ]] && { [[ -z "$PREV_BYTES" ]] || [[ "$size" == "$PREV_BYTES" ]]; }; then
      CHECK_FOUND=1
    fi
  fi
  if [[ -d "$dest" ]]; then
    DEST_TOTAL_KB="$(df -Pk "$dest" | awk 'NR==2{print $2}')"
    DEST_AVAIL_KB="$(df -Pk "$dest" | awk 'NR==2{print $4}')"
  fi
  share_umount
  return 0
}

# Keep the good copy's details; record when we last confirmed it.
mark_already_sent() {
  local keep
  keep="$(grep -v -E '^(CHECKED_AT|RESULT|DEST_TOTAL_KB|DEST_AVAIL_KB)=' "$STAMP" || true)"
  write_stamp <<EOF
$keep
DEST_TOTAL_KB=${DEST_TOTAL_KB:-}
DEST_AVAIL_KB=${DEST_AVAIL_KB:-}
CHECKED_AT=$(date -Is)
RESULT=already_sent
EOF
}

# --- connection test ------------------------------------------------------
test_main() {
  load_conf
  say_fail() { echo "ok=0"; echo "reason=$1"; exit 1; }
  validate_conf || say_fail "$REASON"
  take_lock || say_fail "A network backup is running; try again when it's done"
  local tmp rc dest probe local_sha remote_sha
  if [[ "$NETWORK_PROTOCOL" == "sftp" && -z "$DEST_DIR_OVERRIDE" ]]; then
    if [[ ! -f "$SECRETS_DIR/sftp_ed25519" ]]; then
      echo "need_key=1"
      say_fail "Create the Pi's SFTP key first, then add it to the server's authorized_keys"
    fi
    if ! host_is_trusted; then
      # First connection: show the server's fingerprints for the admin to confirm.
      local fps
      fps="$(scan_host_keys)" || say_fail "Couldn't reach ${NETWORK_HOST} on port ${NETWORK_PORT:-22}"
      echo "need_trust=1"
      while IFS= read -r line; do
        [[ -n "$line" ]] && echo "fingerprint=$line"
      done <<<"$fps"
      say_fail "Confirm ${NETWORK_HOST}'s host key, then test again"
    fi
  fi
  tmp="$(mktemp)"
  TEST_TMP="$tmp"
  trap 'rm -f "${TEST_TMP:-}"; share_umount' EXIT
  share_mount || say_fail "$REASON"
  dest="$(dest_dir)"
  mkdir -p "$dest" 2>/dev/null || say_fail "Connected, but couldn't create the folder (check the account can write to it)"
  probe="$dest/.stonepi-test-$$"
  head -c 1048576 /dev/urandom > "$tmp"
  local_sha="$(sha_of "$tmp")"
  cp -- "$tmp" "$probe" 2>/dev/null || say_fail "Connected, but couldn't write a test file"
  sync 2>/dev/null || true
  share_remount || { rc=$?; say_fail "Lost the share after writing: $REASON"; }
  dest="$(dest_dir)"
  probe="$dest/.stonepi-test-$$"
  remote_sha="$(sha_of "$probe" 2>/dev/null || true)"
  rm -f -- "$probe" 2>/dev/null || true
  [[ "$remote_sha" == "$local_sha" ]] || say_fail "Test file didn't read back the same (checksum mismatch)"
  echo "ok=1"
  echo "destination=$(destination_label)"
  echo "total_kb=$(df -Pk "$dest" | awk 'NR==2{print $2}')"
  echo "avail_kb=$(df -Pk "$dest" | awk 'NR==2{print $4}')"
  echo "copies=$(list_committed "$dest" | wc -l | tr -d ' ')"
}

# --- SFTP host key --------------------------------------------------------
scan_main() {
  load_conf
  validate_conf || { echo "reason=$REASON"; exit 1; }
  local fps
  fps="$(scan_host_keys)" || { echo "reason=Couldn't reach ${NETWORK_HOST} on port ${NETWORK_PORT:-22}"; exit 1; }
  while IFS= read -r line; do
    [[ -n "$line" ]] && echo "fingerprint=$line"
  done <<<"$fps"
}

# --- list / fetch (restore from the share) -------------------------------
PYTHON="${STONEPI_PYTHON:-python3}"

list_main() {
  load_conf
  say_list_fail() { "$PYTHON" -c 'import json,sys; print(json.dumps({"ok": False, "reason": sys.argv[1], "copies": []}))' "$1"; exit 1; }
  validate_conf || say_list_fail "$REASON"
  take_lock || say_list_fail "A network backup is running; try again when it's done"
  trap share_umount EXIT
  local rc
  share_mount || say_list_fail "$REASON"
  local dest
  dest="$(dest_dir)"
  # Names and sizes come from the folder; the .json sidecars only add details.
  list_committed "$dest" | "$PYTHON" -c '
import json, os, sys
dest = sys.argv[1]
copies = []
for name in (line.strip() for line in sys.stdin):
    if not name:
        continue
    path = os.path.join(dest, name)
    row = {"name": name, "kind": "network", "bytes": os.path.getsize(path),
           "encrypted": name.endswith(".enc")}
    stem = name[:-4] if name.endswith(".enc") else name
    side = os.path.join(dest, stem[: -len(".tar.zst")] + ".json")
    try:
        with open(side, encoding="utf-8") as fh:
            meta = json.load(fh)
        for key in ("source_timestamp", "sent_at", "source_status", "sha256"):
            val = meta.get(key)
            if isinstance(val, str) and len(val) < 100:
                row[key] = val
    except (OSError, ValueError):
        pass
    copies.append(row)
copies.sort(key=lambda r: r["name"], reverse=True)
print(json.dumps({"ok": True, "copies": copies}))
' "$dest"
}

fetch_main() {
  local name="${1:-}"
  local re="^stonepi-${HOST_SHORT}-[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{4}\.tar\.zst(\.enc)?$"
  [[ "$name" =~ $re ]] || { echo "Not a StonePi copy name: $name" >&2; exit 2; }
  load_conf
  validate_conf || { echo "$REASON" >&2; exit 1; }
  take_lock || { echo "A network backup is running; try again when it's done" >&2; exit 1; }
  trap share_umount EXIT
  share_mount || { echo "$REASON" >&2; exit 1; }
  local dest src want_sha bytes root out archive got_sha avail_kb
  dest="$(dest_dir)"
  src="$dest/$name"
  [[ -f "$src" && -f "$src.sha256" ]] || { echo "$name isn't on the share (or has no .sha256)" >&2; exit 1; }
  want_sha="$(awk '{print $1; exit}' "$src.sha256")"
  bytes="$(stat -c %s "$src")"
  root="$LOCAL_ROOT/network-restore"
  rm -rf -- "$root"
  mkdir -p "$root"
  chmod 700 "$root"
  # Archive + unpacked copy: allow 4x the compressed size, plus 100 MiB.
  avail_kb="$(df -Pk "$root" | awk 'NR==2{print $4}')"
  if (( ${avail_kb:-0} < bytes / 1024 * 4 + 102400 )); then
    echo "Not enough space on the SD card to download and unpack $name" >&2
    exit 1
  fi
  archive="$root/$name"
  log "Downloading $name from $(destination_label)"
  cp -- "$src" "$archive" || { echo "Download failed" >&2; exit 1; }
  share_umount
  got_sha="$(sha_of "$archive")"
  if [[ "$got_sha" != "$want_sha" ]]; then
    rm -rf -- "$root"
    echo "Checksum didn't match after download; not restoring" >&2
    exit 1
  fi
  out="$root/${name%%.tar.zst*}"
  mkdir -p "$out"
  local st
  if [[ "$name" == *"$ENC_EXT" && ! -f "$BACKUP_KEY_FILE" ]]; then
    rm -rf -- "$root"
    echo "This copy is encrypted and $BACKUP_KEY_FILE is missing" >&2
    exit 1
  fi
  set +e
  if [[ "$name" == *"$ENC_EXT" ]]; then
    openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -pass "file:${BACKUP_KEY_FILE}" -in "$archive" \
      | zstd -q -d -c | tar -C "$out" -xf -
    st="${PIPESTATUS[*]}"
  else
    zstd -q -d -c < "$archive" | tar -C "$out" -xf -
    st="${PIPESTATUS[*]}"
  fi
  set -e
  rm -f -- "$archive"
  if [[ "$st" =~ [1-9] || ! -f "$out/backup-info.txt" ]]; then
    rm -rf -- "$root"
    echo "Couldn't unpack $name" >&2
    exit 1
  fi
  log "Fetched and verified $name into $out"
  echo "$out"
}

main() {
  case "${1:-}" in
    --test) test_main ;;
    --force) send_main 1 ;;
    ""|--send) send_main 0 ;;
    --scan-host) scan_main ;;
    --list) list_main ;;
    --fetch) fetch_main "${2:-}" ;;
    -h|--help)
      sed -n '2,23p' "$0" | sed 's/^# \{0,1\}//'
      ;;
    *)
      echo "Usage: stonepi-network-backup [--force|--test|--scan-host|--list|--fetch NAME]" >&2
      exit 2
      ;;
  esac
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  main "$@"
fi
