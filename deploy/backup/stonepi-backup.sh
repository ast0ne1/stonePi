#!/bin/bash
# StonePi platform backup — USB (default) or local single-copy.
# Usage:
#   stonepi-backup            # USB (udev / stonepi-backup.service)
#   stonepi-backup --usb
#   stonepi-backup --local    # /var/backups/stonepi/current (one retained copy)
#   stonepi-backup --usb-full # USB without copying the local backup (old full run)
set -euo pipefail

CONF="/etc/stonepi/backup.conf"
BACKUP_KEY_FILE="${STONEPI_BACKUP_KEY:-/etc/stonepi/backup.key}"
# Plaintext secrets in the stamp are replaced with AES-256-CBC siblings (*.stonepi-enc).
ENC_SUFFIX=".stonepi-enc"
STAMP_LEGACY="/var/lib/stonepi/last-backup.txt"
STAMP_LOCAL="/var/lib/stonepi/last-local-backup.txt"
STAMP_USB="/var/lib/stonepi/last-usb-backup.txt"
APPS="stonepi-auth stonepi-dashboard stonepi-notify stonepi-newscast stonepi-fileserve stonepi-eventtrakr stonepi-pinboard stonepi-studio stonepi-pricescout stonepi-sportguide stonepi-pricewatch stonepi-library stonepi-ripple stonepi-radio"
INCLUDE_LIBRARY_CONTENT=0
LIBRARY_MANIFEST="/var/lib/stonepi/library/backup-manifest.json"
LIBRARY_COPY="/usr/local/sbin/stonepi-backup-library"
LABEL="STONEPI-BACKUP"
UUID=""
LOCAL_ROOT="/var/backups/stonepi"
LOG="/var/log/stonepi-backup.log"
MODE="usb"
USB_FULL=0
USB_FRESH_MAX_HOURS=24

for arg in "$@"; do
  case "$arg" in
    --local) MODE="local" ;;
    --usb) MODE="usb" ;;
    --usb-full) MODE="usb"; USB_FULL=1 ;;
    -h|--help)
      echo "Usage: stonepi-backup [--usb|--local|--usb-full]"
      exit 0
      ;;
  esac
done

if [[ -f "$CONF" ]]; then
  # shellcheck disable=SC1090
  source "$CONF"
fi
# backup.conf from older installs pins APPS without newer apps.
if [[ " $APPS " != *" stonepi-library "* ]] && systemctl cat stonepi-library.service >/dev/null 2>&1; then
  APPS="$APPS stonepi-library"
fi
if [[ " $APPS " != *" stonepi-radio "* ]] && systemctl cat stonepi-radio.service >/dev/null 2>&1; then
  APPS="$APPS stonepi-radio"
fi
if [[ " $APPS " != *" stonepi-agentlink "* ]] && systemctl cat stonepi-agentlink.service >/dev/null 2>&1; then
  APPS="$APPS stonepi-agentlink"
fi

STAMP="$STAMP_USB"
if [[ "$MODE" == "local" ]]; then
  STAMP="$STAMP_LOCAL"
fi

log() {
  echo "$(date -Is) $*" | tee -a "$LOG"
}

write_stamp() {
  local dest="$1"
  mkdir -p "$(dirname "$dest")"
  cat > "$dest"
  chmod 644 "$dest" 2>/dev/null || true
  # Legacy single stamp for older Dashboard readers — do not overwrite with USB skipped.
  if [[ "$dest" != "$STAMP_LEGACY" ]]; then
    if grep -q '^STATUS=skipped$' "$dest" 2>/dev/null; then
      return 0
    fi
    cp "$dest" "$STAMP_LEGACY" 2>/dev/null || true
    chmod 644 "$STAMP_LEGACY" 2>/dev/null || true
  fi
}

fail() {
  local reason="$1"
  log "BACKUP FAILED: $reason"
  write_stamp "$STAMP" <<EOF
STATUS=failed
TIMESTAMP=$(date -Is)
KIND=$MODE
REASON=$reason
EOF
  exit 1
}

# While the apps are stopped this marker tells Recover ("Backup in progress") and the
# failover monitor that it's on purpose. Both ignore it once this process is gone or it is
# 30 minutes old, so a stuck backup still looks like a problem.
BACKUP_MARK="${STONEPI_BACKUP_MARK:-/run/stonepi-backup.running}"

# How long the last pause took: Recover's progress bar goes by it.
PAUSE_FILE="${STONEPI_BACKUP_PAUSE_FILE:-/var/lib/stonepi/last-backup-pause.txt}"
MARK_STARTED=""
MARK_STEP=""

mark_apps_stopping() {
  MARK_STARTED="$(date +%s)"
  mark_step stopping
}

mark_step() {
  MARK_STEP="$1"
  printf 'STARTED=%s\nPID=%s\nKIND=%s\nSTEP=%s\n' "$MARK_STARTED" "$$" "$MODE" "$MARK_STEP" > "$BACKUP_MARK.tmp" 2>/dev/null \
    && chmod 644 "$BACKUP_MARK.tmp" && mv -f "$BACKUP_MARK.tmp" "$BACKUP_MARK" || true
}

restart_apps() {
  systemctl start $APPS || true
  [[ -f "$BACKUP_MARK" ]] || return 0
  # Keep the marker until the Dashboard answers, so visitors go straight back to it.
  local waited=0
  while (( waited < 60 )); do
    curl -fsS --max-time 2 http://127.0.0.1:8010/healthz >/dev/null 2>&1 && break
    sleep 1
    waited=$((waited + 1))
  done
  rm -f "$BACKUP_MARK"
  # Only a pause that got through every step says anything about the next one.
  if [[ "$MARK_STEP" == "starting" ]]; then
    { echo "SECONDS=$(( $(date +%s) - MARK_STARTED ))" > "$PAUSE_FILE" && chmod 644 "$PAUSE_FILE"; } 2>/dev/null || true
  fi
}

mkdir -p "$(dirname "$LOG")"
# A restore has the apps stopped and is reading (or replacing) the same files.
RESTORE_LOCK="/run/lock/stonepi-restore.lock"
if [[ -e "$RESTORE_LOCK" ]] && ! flock -n "$RESTORE_LOCK" true; then
  fail "A restore is running; try again when it's done"
fi

trap restart_apps EXIT

log "Raspberry Pi Full Backup starting (mode=$MODE)"

resolve_usb_stamp_dir() {
  mapfile -t devices < <(lsblk -lnpo NAME,LABEL,UUID,TYPE | awk -v label="$LABEL" -v uuid="$UUID" '
    $4=="part" {
      if (uuid != "" && $3==uuid) { print $1" "$3; exit }
      if (uuid == "" && $2==label) { print $1" "$3; exit }
    }
  ')
  if [[ ${#devices[@]} -eq 0 ]]; then
    log "BACKUP SKIPPED: USB drive with label $LABEL${UUID:+ or UUID $UUID} not found"
    write_stamp "$STAMP_USB" <<EOF
STATUS=skipped
TIMESTAMP=$(date -Is)
KIND=usb
REASON=USB drive with label $LABEL not found
EOF
    # Not an error — exit quietly if started without the stick.
    trap - EXIT
    exit 0
  fi
  DEVICE="${devices[0]%% *}"
  UUID="${devices[0]#* }"
  log "USB drive detected: $DEVICE label=$LABEL uuid=$UUID"

  MOUNT="/mnt/stonepi-backup"
  mkdir -p "$MOUNT"
  if ! findmnt "$MOUNT" >/dev/null 2>&1; then
    mount "UUID=$UUID" "$MOUNT" || fail "Could not mount backup disk"
  fi
  if [[ ! -w "$MOUNT" ]]; then
    fail "Backup disk is not writable"
  fi

  avail_kb=$(df -Pk "$MOUNT" | awk 'NR==2{print $4}')
  if [[ "${avail_kb:-0}" -lt 1048576 ]]; then
    fail "Insufficient space"
  fi
  log "Correct backup disk confirmed"
  log "$((avail_kb/1024/1024)) GB available"

  STAMP_DIR="$MOUNT/RaspberryPi-Backup/$(date +%Y-%m-%d_%H%M)"
  mkdir -p "$STAMP_DIR"
}

resolve_local_stamp_dir() {
  LOCAL_ROOT="${LOCAL_ROOT:-/var/backups/stonepi}"
  mkdir -p "$LOCAL_ROOT"
  CURRENT="$LOCAL_ROOT/current"
  NEXT="$LOCAL_ROOT/current.next"
  PREV="$LOCAL_ROOT/current.prev"

  # Recover an interrupted promote so we never leave zero restorable copies.
  if [[ ! -d "$CURRENT" && -d "$NEXT" ]]; then
    log "Recovering interrupted local backup promote (current.next → current)"
    mv "$NEXT" "$CURRENT"
  fi
  if [[ ! -d "$CURRENT" && -d "$PREV" ]]; then
    log "Restoring previous local backup (current.prev → current)"
    mv "$PREV" "$CURRENT"
  fi

  avail_kb=$(df -Pk "$LOCAL_ROOT" | awk 'NR==2{print $4}')
  need_kb=1048576
  if [[ -d "$CURRENT" ]]; then
    # Staging + existing current may coexist briefly — require current size + 1 GiB.
    cur_kb=$(du -sk "$CURRENT" 2>/dev/null | awk '{print $1}')
    need_kb=$(( ${cur_kb:-0} + 1048576 ))
  fi
  if [[ "${avail_kb:-0}" -lt "$need_kb" ]]; then
    fail "Insufficient local space for backup (need ~$((need_kb/1024)) MiB free)"
  fi
  log "Local backup root $LOCAL_ROOT ($((avail_kb/1024/1024)) GB available)"

  STAGING="$LOCAL_ROOT/staging"
  rm -rf "$STAGING" "$NEXT"
  mkdir -p "$STAGING"
  STAMP_DIR="$STAGING"
}

if [[ "$MODE" == "local" ]]; then
  resolve_local_stamp_dir
else
  resolve_usb_stamp_dir
fi

# USB copies the latest local backup (F26, agreed 2026-12-02): no second app stop. If the
# local copy is older than USB_FRESH_MAX_HOURS (0 = never too old), missing or not good, a
# fresh local backup runs first (its own unit, so the network copy follows it too), then
# that is copied. --usb-full keeps the old separate full run.
usb_copy_from_local() {
  # Apps are never stopped on this path: don't restart (or start disabled) apps on exit.
  trap - EXIT
  local current="$LOCAL_ROOT/current" info status ts age_h max fresh=0 now_s ts_s waited=0
  # A scheduled local backup may be replacing current right now: let it finish first.
  while systemctl is-active --quiet stonepi-local-backup.service 2>/dev/null; do
    (( waited == 0 )) && log "A local backup is running; waiting for it before copying to USB"
    sleep 10
    waited=$((waited + 10))
    (( waited < 7200 )) || fail "Local backup still running after 2 hours; nothing copied to USB"
  done
  info="$current/backup-info.txt"
  max="${USB_FRESH_MAX_HOURS:-24}"
  [[ "$max" =~ ^[0-9]+$ ]] || max=24
  status="$(sed -n 's/^STATUS=//p' "$info" 2>/dev/null | head -n1 || true)"
  ts="$(sed -n 's/^TIMESTAMP=//p' "$info" 2>/dev/null | head -n1 || true)"
  if [[ "$status" != "ok" && "$status" != "partial" ]] || [[ -z "$ts" ]]; then
    log "No good local backup to copy: making a fresh local backup first"
    fresh=1
  elif (( 10#$max > 0 )); then
    now_s="$(date +%s)"
    ts_s="$(date -d "$ts" +%s 2>/dev/null || echo 0)"
    age_h=$(( (now_s - ts_s) / 3600 ))
    if (( age_h > 10#$max )); then
      log "Local backup is ${age_h}h old (limit ${max}h): making a fresh local backup first"
      fresh=1
    fi
  fi
  if (( fresh == 1 )); then
    if ! systemctl start stonepi-local-backup.service; then
      fail "Fresh local backup failed; nothing copied to USB"
    fi
    status="$(sed -n 's/^STATUS=//p' "$info" 2>/dev/null | head -n1 || true)"
    ts="$(sed -n 's/^TIMESTAMP=//p' "$info" 2>/dev/null | head -n1 || true)"
    [[ "$status" == "ok" || "$status" == "partial" ]] || fail "Fresh local backup didn't finish cleanly; nothing copied to USB"
    USB_SOURCE="fresh"
  else
    USB_SOURCE="copied"
  fi

  local cur_kb avail_kb tmpman
  cur_kb="$(du -sk "$current" | awk '{print $1}')"
  avail_kb="$(df -Pk "$MOUNT" | awk 'NR==2{print $4}')"
  if (( ${avail_kb:-0} < cur_kb + 102400 )); then
    fail "Insufficient space"
  fi
  log "Copying local backup from $ts to the USB drive ($((cur_kb / 1024)) MiB)"
  rsync -a "$current/" "$STAMP_DIR/" || fail "Copy to USB failed"
  # Check every file arrived intact (backup-info.txt is rewritten below).
  tmpman="$(mktemp)"
  ( cd "$current" && find . -type f ! -path ./backup-info.txt -print0 | sort -z | xargs -0 -r sha256sum ) > "$tmpman" \
    || { rm -f "$tmpman"; fail "Couldn't checksum the local backup"; }
  if ! ( cd "$STAMP_DIR" && sha256sum --quiet -c "$tmpman" ) >/dev/null 2>&1; then
    rm -f "$tmpman"
    fail "USB copy didn't match the local backup (checksum)"
  fi
  mkdir -p "$STAMP_DIR/manifests"
  mv -f "$tmpman" "$STAMP_DIR/manifests/files.sha256"
  log "USB copy verified ($(wc -l < "$STAMP_DIR/manifests/files.sha256") files)"

  SIZE=$(du -sh "$STAMP_DIR" | awk '{print $1}')
  SIZE_KB=$(du -sk "$STAMP_DIR" | awk '{print $1}')
  DESTINATION="$STAMP_DIR"
  cat > "$STAMP_DIR/backup-info.txt" <<EOF
STATUS=ok
KIND=usb
TIMESTAMP=$(date -Is)
DESTINATION=$DESTINATION
SIZE=$SIZE
SIZE_KB=$SIZE_KB
SECRETS=encrypted
SECRETS_CIPHER=aes-256-cbc-pbkdf2
SOURCE=$USB_SOURCE
SOURCE_TIMESTAMP=$ts
LABEL=$LABEL
UUID=$UUID
EOF
  write_stamp "$STAMP" < "$STAMP_DIR/backup-info.txt"
}

USB_SOURCE="full"
if [[ "$MODE" == "usb" && "$USB_FULL" != "1" ]]; then
  usb_copy_from_local
fi

if [[ "$USB_SOURCE" == "full" ]]; then
mkdir -p "$STAMP_DIR"/{system,boot,applications,databases,config,manifests}

backup_sqlite() {
  local src="$1"
  local dest="$2"
  if [[ -f "$src" ]]; then
    sqlite3 "$src" ".backup '$dest'"
    sqlite3 "$dest" "PRAGMA integrity_check;" | grep -qx ok || fail "SQLite integrity check failed for $src"
  fi
}

ensure_backup_key() {
  if [[ -f "$BACKUP_KEY_FILE" ]]; then
    return 0
  fi
  mkdir -p "$(dirname "$BACKUP_KEY_FILE")"
  umask 077
  # Hex, not raw bytes: openssl reads a key file only up to the first newline or NUL.
  openssl rand -hex -out "$BACKUP_KEY_FILE" 32 || fail "Could not create backup key"
  chmod 600 "$BACKUP_KEY_FILE"
  chown root:root "$BACKUP_KEY_FILE" 2>/dev/null || true
  log "Created $BACKUP_KEY_FILE — keep an offline copy for SD-card disaster recovery"
}

encrypt_backup_file() {
  local src="$1"
  [[ -f "$src" ]] || return 0
  local dest="${src}${ENC_SUFFIX}"
  openssl enc -aes-256-cbc -pbkdf2 -iter 600000 -salt \
    -in "$src" -out "$dest" \
    -pass "file:${BACKUP_KEY_FILE}" \
    || fail "Could not encrypt ${src#"$STAMP_DIR/"}"
  shred -u "$src" 2>/dev/null || rm -f "$src"
}

encrypt_sensitive_in_stamp() {
  ensure_backup_key
  # Never put the unwrap key on the stick (or in the local stamp tree).
  rm -f "$STAMP_DIR/config/stonepi/backup.key"
  encrypt_backup_file "$STAMP_DIR/applications/vault/vault.key"
  local f
  for f in "$STAMP_DIR/config/stonepi/"*.env \
           "$STAMP_DIR/config/stonepi/recover.passwd" \
           "$STAMP_DIR/config/stonepi/recover-proxy.token" \
           "$STAMP_DIR/config/stonepi/initial-admin.txt"; do
    encrypt_backup_file "$f"
  done
  # Network backup sign-in (F26): SMB credentials, later the SFTP key and pinned host key.
  for f in "$STAMP_DIR/config/stonepi/backup-network/"*; do
    [[ -f "$f" && "$f" != *.pub && "$f" != *"$ENC_SUFFIX" ]] || continue
    encrypt_backup_file "$f"
  done
}

log "Applications stopping"
mark_apps_stopping
systemctl stop $APPS

log "SQLite databases backing up"
mark_step databases
backup_sqlite /var/lib/stonepi/auth/users.sqlite "$STAMP_DIR/databases/users.sqlite"
backup_sqlite /var/lib/stonepi/newscast/newscast.sqlite "$STAMP_DIR/databases/newscast.sqlite"
backup_sqlite /var/lib/stonepi/fileserve/fileserve.sqlite "$STAMP_DIR/databases/fileserve.sqlite"
backup_sqlite /var/lib/stonepi/eventtrakr/eventtrakr.sqlite "$STAMP_DIR/databases/eventtrakr.sqlite"
backup_sqlite /var/lib/stonepi/library/library.sqlite "$STAMP_DIR/databases/library.sqlite"
backup_sqlite /var/lib/stonepi/ripple/ripple.sqlite "$STAMP_DIR/databases/ripple.sqlite"
backup_sqlite /var/lib/stonepi/radio/radio.sqlite "$STAMP_DIR/databases/radio.sqlite"
backup_sqlite /var/lib/stonepi/pinboard/pinboard.sqlite "$STAMP_DIR/databases/pinboard.sqlite"

log "Application data copying"
mark_step data
# Library ZIM files are re-downloadable and can be 100+ GB: never in the per-run copy.
# (The opt-in content backup copies them once into a shared store — see below.)
# AgentLink's speech models and voices are re-downloadable too (stonepi-speech-setup),
# and so are Radio's cached station logos.
rsync -a --delete --exclude '/library/zim/' --exclude '.partial/' \
  --exclude '/agentlink/models/' --exclude '/agentlink/voices/' --exclude '/radio/art/' \
  /var/lib/stonepi/ "$STAMP_DIR/applications/" || fail "Application data copy failed"
rsync -a /opt/stonepi/ "$STAMP_DIR/system/opt-stonepi/" --exclude '.venv' --exclude '__pycache__' || fail "Application code copy failed"

log "Configuration copying"
mark_step settings
# Exclude backup.key so a stolen USB stick cannot unwrap the encrypted secrets below.
rsync -a /etc/stonepi/ "$STAMP_DIR/config/stonepi/" --exclude 'backup.key'
rsync -a /etc/nginx/sites-available/stonepi "$STAMP_DIR/config/nginx-stonepi" || true
mkdir -p "$STAMP_DIR/config/systemd"
rsync -a /etc/systemd/system/stonepi-*.service "$STAMP_DIR/config/systemd/" || true
rsync -a /boot/firmware/ "$STAMP_DIR/boot/" 2>/dev/null || rsync -a /boot/ "$STAMP_DIR/boot/" || true
hostnamectl > "$STAMP_DIR/manifests/hostname.txt" || true
dpkg --get-selections > "$STAMP_DIR/manifests/dpkg-selections.txt"
systemctl list-unit-files 'stonepi*' > "$STAMP_DIR/manifests/units.txt"
rsync -a /etc/systemd/system/stonepi-kiwix.service.d/ "$STAMP_DIR/config/systemd/stonepi-kiwix.service.d/" 2>/dev/null || true
grep -- '# stonepi-library' /etc/fstab > "$STAMP_DIR/manifests/fstab-library.txt" 2>/dev/null || true

# Everything live is copied; the rest works on the copy, so the apps don't have to wait for it.
log "Applications restarting"
mark_step starting
restart_apps
trap - EXIT

log "Encrypting vault key and config secrets"
encrypt_sensitive_in_stamp

# Kiwix reader packages, so a restore works without internet.
if dpkg -s kiwix-tools >/dev/null 2>&1; then
  mkdir -p "$STAMP_DIR/packages/kiwix"
  (
    cd "$STAMP_DIR/packages/kiwix"
    deps="$(apt-cache depends kiwix-tools 2>/dev/null | awk '/^  Depends:/{print $2}' | grep -E '^lib(kiwix|zim|xapian|microhttpd|pugixml|mustache)' | tr '\n' ' ' || true)"
    # shellcheck disable=SC2086
    apt-get download kiwix-tools $deps >/dev/null 2>&1 || log "Kiwix packages not cached (offline?) — restore will use apt"
  ) || true
fi

# Finalize local destination (safe single-copy rotate).
DESTINATION="$STAMP_DIR"
if [[ "$MODE" == "local" ]]; then
  CURRENT="$LOCAL_ROOT/current"
  NEXT="$LOCAL_ROOT/current.next"
  PREV="$LOCAL_ROOT/current.prev"
  # Staging is complete — park as current.next before touching current.
  rm -rf "$NEXT"
  mv "$STAMP_DIR" "$NEXT"
  if [[ -d "$CURRENT" ]]; then
    rm -rf "$PREV"
    mv "$CURRENT" "$PREV"
  fi
  mv "$NEXT" "$CURRENT"
  # Only drop the previous copy after the new current is in place.
  rm -rf "$PREV"
  DESTINATION="$CURRENT"
  STAMP_DIR="$CURRENT"
fi

SIZE=$(du -sh "$STAMP_DIR" | awk '{print $1}')
SIZE_KB=$(du -sk "$STAMP_DIR" | awk '{print $1}')
INFO_EXTRA=""
if [[ "$MODE" == "usb" ]]; then
  INFO_EXTRA="LABEL=$LABEL
UUID=$UUID"
fi
cat > "$STAMP_DIR/backup-info.txt" <<EOF
STATUS=ok
KIND=$MODE
TIMESTAMP=$(date -Is)
DESTINATION=$DESTINATION
SIZE=$SIZE
SIZE_KB=$SIZE_KB
SECRETS=encrypted
SECRETS_CIPHER=aes-256-cbc-pbkdf2
$INFO_EXTRA
EOF
write_stamp "$STAMP" < "$STAMP_DIR/backup-info.txt"

log "Backup verified"
fi  # USB_SOURCE == full

# Library content (opt-in, USB only). Runs after apps restart so downtime is
# unchanged; a skipped/failed copy marks the run partial, never failed.
LIBRARY_CONTENT="off"
LIBRARY_CONTENT_BYTES=0
if [[ "$MODE" == "usb" && "${INCLUDE_LIBRARY_CONTENT:-0}" =~ ^(1|true|yes)$ && -f "$LIBRARY_MANIFEST" && -x "$LIBRARY_COPY" ]]; then
  log "Library content copying"
  lib_result="$("$LIBRARY_COPY" backup "$LIBRARY_MANIFEST" "$MOUNT/RaspberryPi-Backup/library-content" "$LOG" || echo "failed 0")"
  LIBRARY_CONTENT="${lib_result%% *}"
  LIBRARY_CONTENT_BYTES="${lib_result##* }"
  log "Library content: $LIBRARY_CONTENT"
fi
# Destination facts, so Library can check capacity while the drive is unplugged.
DEST_TOTAL_KB=$(df -Pk "$STAMP_DIR" | awk 'NR==2{print $2}')
DEST_AVAIL_KB=$(df -Pk "$STAMP_DIR" | awk 'NR==2{print $4}')
cat >> "$STAMP_DIR/backup-info.txt" <<EOF
DEST_TOTAL_KB=$DEST_TOTAL_KB
DEST_AVAIL_KB=$DEST_AVAIL_KB
LIBRARY_CONTENT=$LIBRARY_CONTENT
LIBRARY_CONTENT_BYTES=$LIBRARY_CONTENT_BYTES
EOF
if [[ "$LIBRARY_CONTENT" == "skipped" || "$LIBRARY_CONTENT" == "failed" ]]; then
  sed -i 's/^STATUS=ok$/STATUS=partial/' "$STAMP_DIR/backup-info.txt"
fi
write_stamp "$STAMP" < "$STAMP_DIR/backup-info.txt"

log "BACKUP COMPLETE Kind=$MODE Size=$SIZE Destination=$DESTINATION"
echo
echo "Raspberry Pi Full Backup"
if [[ "$MODE" == "usb" ]]; then
  echo "✓ USB drive detected"
  echo "✓ Correct backup disk confirmed"
else
  echo "✓ Local backup written (single copy)"
fi
if [[ "$USB_SOURCE" == "full" ]]; then
  echo "✓ Applications stopped safely"
  echo "✓ SQLite databases backed up"
  echo "✓ Application data copied"
  echo "✓ System configuration copied"
  echo "✓ Backup verified"
  echo "✓ Applications restarted"
else
  [[ "$USB_SOURCE" == "fresh" ]] && echo "✓ Fresh local backup made"
  echo "✓ Local backup copied to USB (apps kept running)"
  echo "✓ Every file checked (SHA-256)"
fi
echo
echo "BACKUP COMPLETE"
echo "Kind: $MODE"
echo "Size: $SIZE"
echo "Destination: $DESTINATION"
echo "Timestamp: $(date '+%Y-%m-%d %H:%M')"
