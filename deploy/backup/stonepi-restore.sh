#!/bin/bash
# Restore application data and configuration from a StonePi backup: the local copy
# (/var/backups/stonepi/current), a USB one (RaspberryPi-Backup/TIMESTAMP) or an unpacked
# network copy. For a dead SD card: flash Raspberry Pi OS, run deploy/install.sh, copy
# backup.key back, then run this.
#
#   stonepi-restore DIR [--no-library-content] [--no-safety-copy] [--force]
#   stonepi-restore --undo      put back what was there before the last restore
#
# 1. The backup is checked first (databases open, secrets decrypt). If it can't be restored,
#    nothing is stopped or changed. --force restores a backup that failed its check anyway.
# 2. Apps stop and the live data is copied to /var/backups/stonepi/before-restore (root only,
#    one copy kept; Library ZIMs, speech models and cached art are left where they are).
# 3. The backup is copied in. If a step fails, the safety copy is put back and apps start.
#
# Exit: 0 done; 1 failed (nothing changed, or put back); 3 restored, but something didn't
# start. The reason is also in /run/stonepi-restore.reason (Dashboard shows it).
set -euo pipefail

ROOT="${STONEPI_RESTORE_ROOT:-}"   # tests only: a folder standing in for /
DATA="$ROOT/var/lib/stonepi"
CONF="$ROOT/etc/stonepi"
NGINX_SITE="$ROOT/etc/nginx/sites-available/stonepi"
CODE="$ROOT/opt/stonepi"
BACKUPS="$ROOT/var/backups/stonepi"
SAFETY="$BACKUPS/before-restore"
REASON_FILE="$ROOT/run/stonepi-restore.reason"
LOCK="$ROOT/run/lock/stonepi-restore.lock"
BACKUP_KEY_FILE="${STONEPI_BACKUP_KEY:-$CONF/backup.key}"
START_WAIT="${STONEPI_RESTORE_START_WAIT:-60}"
ENC_SUFFIX=".stonepi-enc"

if [[ -z "$ROOT" && "$(id -u)" -ne 0 ]]; then
  echo "Run as root: sudo stonepi-restore /var/backups/stonepi/current" >&2
  echo "         or: sudo stonepi-restore /mnt/stonepi-backup/RaspberryPi-Backup/TIMESTAMP" >&2
  exit 1
fi

SRC=""
LIBRARY_CONTENT=1
SAFETY_COPY=1
FORCE=0
UNDO=0
for arg in "$@"; do
  case "$arg" in
    --no-library-content) LIBRARY_CONTENT=0 ;;
    --no-safety-copy) SAFETY_COPY=0 ;;
    --force) FORCE=1 ;;
    --undo) UNDO=1 ;;
    -*) echo "Unknown option: $arg" >&2; exit 1 ;;
    *) SRC="$arg" ;;
  esac
done
if [[ "$UNDO" == "0" && ( -z "$SRC" || ! -d "$SRC" ) ]]; then
  echo "Usage: sudo stonepi-restore /path/to/backup [--no-library-content] [--no-safety-copy] [--force]" >&2
  echo "       sudo stonepi-restore --undo" >&2
  exit 1
fi

mkdir -p "$(dirname "$LOCK")"
exec 9>"$LOCK"
if ! flock -n 9; then
  echo "A restore is already running" >&2
  exit 1
fi
: > "$REASON_FILE"

die() {
  echo "$1" >&2
  printf '%s\n' "$1" > "$REASON_FILE" 2>/dev/null || true
  exit 1
}

# A backup job stops and starts the apps itself and rewrites the local copy.
for unit in stonepi-local-backup stonepi-backup stonepi-network-backup stonepi-network-backup-force; do
  state="$(systemctl is-active "$unit.service" 2>/dev/null || true)"
  if [[ "$state" == "active" || "$state" == "activating" ]]; then
    die "A backup is running ($unit); try again when it's done"
  fi
done

# Who owns what under /var/lib/stonepi (same list as deploy/install.sh).
APP_DATA_OWNERS=(auth:stonepi-auth dashboard:stonepi-dash notify:stonepi-notify newscast:stonepi-news
  fileserve:stonepi-files eventtrakr:stonepi-events pinboard:stonepi-pin studio:stonepi-studio
  pricescout:stonepi-prices sportguide:stonepi-sport pricewatch:stonepi-watch library:stonepi-library
  ripple:stonepi-ripple radio:stonepi-radio carthing:stonepi-carthing agentlink:stonepi-agentlink)

# Big or re-downloadable: never in a backup, so not in the safety copy and never touched here.
KEEP_IN_PLACE=(library/zim agentlink/models agentlink/voices radio/art)
RSYNC_KEEP=(--exclude '.partial/')
DU_KEEP=()
for d in "${KEEP_IN_PLACE[@]}"; do
  RSYNC_KEEP+=(--exclude "/$d/")
  DU_KEEP+=(--exclude="$DATA/$d")
done

# Start again only what was running or is switched on (Car Thing and AgentLink are optional).
UNITS=()
START_UNITS=()
for pair in "${APP_DATA_OWNERS[@]}"; do
  unit="stonepi-${pair%%:*}"
  systemctl cat "$unit.service" >/dev/null 2>&1 || continue
  UNITS+=("$unit")
  if systemctl is-active --quiet "$unit" 2>/dev/null || systemctl is-enabled --quiet "$unit" 2>/dev/null; then
    START_UNITS+=("$unit")
  fi
done
if systemctl is-active --quiet stonepi-kiwix 2>/dev/null; then START_UNITS+=(stonepi-kiwix); fi

start_apps() {
  local unit
  for unit in "${START_UNITS[@]+"${START_UNITS[@]}"}"; do
    systemctl start "$unit" 2>/dev/null || echo "WARN: $unit didn't start" >&2
  done
}

safety_get() { sed -n "s/^$1=//p" "$SAFETY/state" 2>/dev/null | head -n1 || true; }

set_safety_state() {
  [[ -d "$SAFETY" ]] || return 0
  local taken
  taken="$(safety_get TAKEN)"
  printf 'STATE=%s\nTIMESTAMP=%s\nTAKEN=%s\nSOURCE=%s\n' "$1" "$(date -Is)" "$taken" "$SRC" > "$SAFETY/state.tmp"
  mv -f "$SAFETY/state.tmp" "$SAFETY/state"
}

# --ignore-times on every copy into the live folders: rsync otherwise skips a file whose size and
# modified second match, even when its contents differ.
put_back_safety_copy() {
  [[ -d "$SAFETY/data" && -d "$SAFETY/etc" ]] || return 1
  rsync -a --ignore-times --delete "${RSYNC_KEEP[@]}" "$SAFETY/data/" "$DATA/" || return 1
  rsync -a --ignore-times --delete --exclude 'backup.key' "$SAFETY/etc/" "$CONF/" || return 1
  if [[ -f "$SAFETY/nginx-stonepi" ]]; then
    cp -p "$SAFETY/nginx-stonepi" "$NGINX_SITE" || return 1
  fi
}

STAGE=before   # before (nothing touched) | stopped | changing | undoing | done
SAFETY_READY=0
on_exit() {
  local rc=$? reason
  trap - EXIT
  set +e
  if [[ "$STAGE" == "before" || "$STAGE" == "done" ]]; then exit "$rc"; fi
  (( rc == 0 )) && rc=1
  if [[ "$STAGE" == "undoing" ]]; then
    start_apps
    echo "Putting the old data back was interrupted; the copy is still in $SAFETY. Run --undo again" | tee "$REASON_FILE" >&2
    exit "$rc"
  fi
  reason="$(head -n1 "$REASON_FILE" 2>/dev/null)"
  reason="${reason:-Restore stopped partway}"
  if [[ "$STAGE" == "changing" ]]; then
    if (( SAFETY_READY == 1 )) && put_back_safety_copy; then
      set_safety_state put-back
      systemctl reload nginx 2>/dev/null
      reason="$reason. Everything was put back as it was before"
    elif (( SAFETY_READY == 1 )); then
      reason="$reason. Putting the old data back failed too: it is safe in $SAFETY, run: sudo stonepi-restore --undo"
    else
      reason="$reason. There is no safety copy, so data may be half restored"
    fi
  else
    reason="$reason. Nothing was changed"
  fi
  start_apps
  echo "RESTORE FAILED: $reason" >&2
  printf '%s\n' "$reason" > "$REASON_FILE" 2>/dev/null
  exit "$rc"
}
trap on_exit EXIT
trap 'exit 143' TERM INT HUP

# Are the apps back? Auth and Dashboard must answer; the others must be running.
check_started() {
  local unit waited=0 pending port
  while :; do
    pending=()
    for unit in "${START_UNITS[@]+"${START_UNITS[@]}"}"; do
      if ! systemctl is-active --quiet "$unit" 2>/dev/null; then pending+=("$unit"); continue; fi
      case "$unit" in stonepi-dashboard) port=8010 ;; stonepi-auth) port=8011 ;; *) continue ;; esac
      curl -fsS --max-time 3 "http://127.0.0.1:$port/healthz" >/dev/null 2>&1 || pending+=("$unit")
    done
    if (( ${#pending[@]} == 0 )); then return 0; fi
    if (( waited >= START_WAIT )); then break; fi
    sleep 3
    waited=$((waited + 3))
  done
  echo "${pending[*]}"
  return 1
}

finish() {  # what happened, e.g. "Restored"
  local slow
  STAGE=done
  start_apps
  if ! slow="$(check_started)"; then
    printf '%s, but not everything came back up: %s\n' "$1" "$slow" | tee "$REASON_FILE" >&2
    echo "Logs: journalctl -u ${slow%% *}" >&2
    [[ "$UNDO" == "1" || "$SAFETY_READY" == "0" ]] || echo "Go back with: sudo stonepi-restore --undo" >&2
    exit 3
  fi
}

if [[ "$UNDO" == "1" ]]; then
  case "$(safety_get STATE)" in
    restored|restoring) ;;
    put-back|undone) die "The last restore was already put back; nothing to undo" ;;
    *) die "No safety copy to go back to ($SAFETY)" ;;
  esac
  echo "Putting back the data from $(safety_get TAKEN). Changes made since then are lost."
  SRC="$(safety_get SOURCE)"
  STAGE=undoing
  systemctl stop "${UNITS[@]}" stonepi-kiwix 2>/dev/null || true
  if ! put_back_safety_copy; then
    STAGE=done
    start_apps
    die "Couldn't put everything back; the copy is still in $SAFETY. Fix the cause and run --undo again"
  fi
  set_safety_state undone
  if nginx -t 2>/dev/null; then systemctl reload nginx || true; fi
  finish "Put back"
  echo "Done: StonePi is as it was before the restore."
  exit 0
fi

# ---------- 1. Can this backup be restored at all? (nothing stopped yet) ----------
SRC="$(realpath -e -- "$SRC")"
[[ -d "$SRC/applications" ]] || die "Not a StonePi backup: $SRC has no applications folder"
if [[ -n "$(find "$SRC/applications" "$SRC/config" -type f -name "*$ENC_SUFFIX" -print -quit 2>/dev/null)" && ! -f "$BACKUP_KEY_FILE" ]]; then
  echo "Copy backup.key from the Pi that made this backup to $BACKUP_KEY_FILE (root, mode 600), then run this again." >&2
  die "This backup's secrets are encrypted and $BACKUP_KEY_FILE is missing"
fi
VERIFY="${STONEPI_BACKUP_VERIFY:-/usr/local/sbin/stonepi-backup-verify}"
if [[ -f "$VERIFY" ]]; then
  echo "Checking the backup"
  verify_rc=0
  verify_out="$(STONEPI_BACKUP_KEY="$BACKUP_KEY_FILE" "${STONEPI_PYTHON:-python3}" "$VERIFY" "$SRC" 2>&1)" || verify_rc=$?
  printf '%s\n' "$verify_out"
  if (( verify_rc != 0 )); then
    first_fail="$(sed -n 's/^FAIL: //p' <<<"$verify_out" | head -n1)"
    if [[ "$FORCE" == "1" ]]; then
      echo "WARN: restoring anyway (--force)"
    else
      echo "To restore it anyway: sudo stonepi-restore $SRC --force" >&2
      die "This backup didn't pass its check (${first_fail:-the check did not run}). Nothing was changed"
    fi
  fi
else
  echo "WARN: $VERIFY is missing; restoring without checking the backup first" >&2
fi

if [[ "$SAFETY_COPY" == "1" && "$(safety_get STATE)" != "restoring" ]]; then
  mkdir -p "$BACKUPS"
  need_kb="$(du -sk "${DU_KEEP[@]}" "$DATA" "$CONF" 2>/dev/null | awk '{s+=$1} END{print s+204800}' || true)"
  avail_kb="$(df -Pk "$BACKUPS" | awk 'NR==2{print $4}')"
  # The previous restore's safety copy is replaced, so its space counts as free.
  old_kb=0
  if [[ -d "$SAFETY" ]]; then old_kb="$(du -sk "$SAFETY" | awk '{print $1}')"; fi
  if (( ${avail_kb:-0} + old_kb < need_kb )); then
    die "Not enough space for a safety copy of the current data (needs about $((need_kb / 1024)) MB free). Free some space, or skip it with --no-safety-copy"
  fi
  REPLACE_FIRST=0
  if (( ${avail_kb:-0} < need_kb )); then REPLACE_FIRST=1; fi
fi

# ---------- 2. Stop the apps and keep a safety copy ----------
STAGE=stopped
echo "Stopping apps"
systemctl stop "${UNITS[@]}" stonepi-kiwix 2>/dev/null || true
if [[ "$SAFETY_COPY" == "1" ]]; then
  if [[ "$(safety_get STATE)" == "restoring" ]]; then
    # An earlier restore was cut off (power loss): its copy is the last good state, keep it.
    echo "Keeping the safety copy from the interrupted restore ($(safety_get TAKEN))"
  else
    echo "Copying the current data to $SAFETY"
    if [[ "$REPLACE_FIRST" == "1" ]]; then rm -rf -- "${BACKUPS:?}/before-restore"; fi
    rm -rf -- "${BACKUPS:?}/before-restore.new"
    ( umask 077; mkdir -p "$SAFETY.new/data" "$SAFETY.new/etc" )
    chmod 700 "$SAFETY.new"
    rsync -a "${RSYNC_KEEP[@]}" "$DATA/" "$SAFETY.new/data/" || die "Couldn't copy the current data"
    rsync -a --exclude 'backup.key' "$CONF/" "$SAFETY.new/etc/" || die "Couldn't copy the current settings"
    if [[ -f "$NGINX_SITE" ]]; then cp -p "$NGINX_SITE" "$SAFETY.new/nginx-stonepi"; fi
    printf 'STATE=restoring\nTAKEN=%s\nSOURCE=%s\n' "$(date -Is)" "$SRC" > "$SAFETY.new/state"
    rm -rf -- "${BACKUPS:?}/before-restore"
    mv "$SAFETY.new" "$SAFETY"
    sync
  fi
  SAFETY_READY=1
fi

decrypt_restored_secrets() {
  local encs enc dest
  mapfile -t encs < <(find "$DATA" "$CONF" -xdev -type f -name "*${ENC_SUFFIX}" 2>/dev/null || true)
  [[ ${#encs[@]} -gt 0 ]] || return 0
  # openssl -out follows umask; keep decrypted secrets root-only until the chown/chmod pass.
  for enc in "${encs[@]}"; do
    dest="${enc%"$ENC_SUFFIX"}"
    if ! ( umask 077; openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 \
        -in "$enc" -out "$enc.tmp" -pass "file:${BACKUP_KEY_FILE}" ); then
      die "Couldn't decrypt $(basename "$enc") (is this the right backup.key?)"
    fi
    chmod 600 "$enc.tmp"
    # Over the encrypted file first, then to its real name: nothing encrypted is left behind.
    mv -f "$enc.tmp" "$enc"
    mv -f "$enc" "$dest"
  done
  echo "Decrypted ${#encs[@]} secret file(s) with $BACKUP_KEY_FILE"
}

# ---------- 3. Copy the backup in ----------
STAGE=changing
echo "Restoring from $SRC"
# A write-ahead log left by the current database would be replayed into the restored one, so
# set those aside (renamed, not deleted).
while IFS= read -r -d '' db; do
  for suffix in -wal -shm -journal; do
    if [[ -e "$DATA/$db$suffix" && ! -e "$SRC/applications/$db$suffix" ]]; then
      mv -f -- "$DATA/$db$suffix" "$DATA/$db$suffix.before-restore"
    fi
  done
done < <(cd "$SRC/applications" && find . -type f \( -name '*.sqlite' -o -name '*.sqlite3' -o -name '*.db' \) -print0)
rsync -a --ignore-times "$SRC/applications/" "$DATA/" || die "Couldn't copy the application data"
if [[ -d "$SRC/config/stonepi" ]]; then
  # Never delete a live backup.key (stamps omit it on purpose).
  rsync -a --ignore-times --exclude 'backup.key' "$SRC/config/stonepi/" "$CONF/" || die "Couldn't copy the settings"
fi
if [[ -f "$SRC/config/nginx-stonepi" ]]; then
  site_before="$(cat "$NGINX_SITE" 2>/dev/null || true)"
  if grep -qE 'stonepi_(notifications|recovery)\b' "$SRC/config/nginx-stonepi" && [[ -f "$CODE/deploy/nginx/stonepi.conf" ]]; then
    # Pre-rename backup: its site routes to the old notifications/recovery paths.
    cp "$CODE/deploy/nginx/stonepi.conf" "$NGINX_SITE"
  else
    cp "$SRC/config/nginx-stonepi" "$NGINX_SITE"
  fi
  if ! nginx -t 2>/dev/null && [[ -n "$site_before" ]]; then
    # E.g. a backup from an older version, or certificates this card doesn't have.
    echo "WARN: the backup's web server settings don't work on this install; keeping the current ones" >&2
    printf '%s\n' "$site_before" > "$NGINX_SITE"
  fi
fi
# Pre-rename backups restore notifications/, notifications.env, recovery.passwd — move them forward.
if [[ -f "$CODE/deploy/stonepi-migrate-renames.sh" ]]; then
  bash "$CODE/deploy/stonepi-migrate-renames.sh" /opt/stonepi || die "Couldn't update this older backup's layout"
fi

decrypt_restored_secrets

# Same ownership and modes as install.sh (fix_data_ownership): files from another card carry
# that card's user ids.
for pair in "${APP_DATA_OWNERS[@]}"; do
  dir="$DATA/${pair%%:*}"
  user="${pair#*:}"
  if [[ -d "$dir" ]] && id -u "$user" >/dev/null 2>&1; then
    chown -R "$user:$user" "$dir"
    chmod 700 "$dir"
  fi
done
if [[ -d "$DATA/library" ]]; then chmod 2750 "$DATA/library"; fi
if [[ -d "$DATA/notify" ]]; then
  # Dashboard's Health page reads Notify's status files.
  chmod 750 "$DATA/notify"
  find "$DATA/notify" -maxdepth 1 -type f -name '*.json' -exec chmod 640 {} +
fi
if [[ -f "$DATA/exposure" ]]; then
  chown stonepi-dash:stonepi-dash "$DATA/exposure"
  chmod 644 "$DATA/exposure"
fi
if [[ -d "$DATA/vault" ]]; then
  groupadd --system stonepi-vault 2>/dev/null || true
  for pair in "${APP_DATA_OWNERS[@]}"; do
    user="${pair#*:}"
    if id -u "$user" >/dev/null 2>&1; then usermod -aG stonepi-vault "$user" || true; fi
  done
  # Same as install.sh: every service user reads and saves secrets (setgid group folder).
  chown -R stonepi-dash:stonepi-vault "$DATA/vault"
  chmod 2770 "$DATA/vault"
  find "$DATA/vault" -type f -exec chmod 660 {} +
fi

# ---------- Library: reader, drive mount, content ----------
# Runs after the data is in: a problem here is reported but doesn't undo the restore.
restore_library() {
  if [[ -f "$DATA/library/library.sqlite" ]]; then
    if ! command -v kiwix-serve >/dev/null 2>&1; then
      if compgen -G "$SRC/packages/kiwix/*.deb" >/dev/null; then
        echo "Installing Kiwix from the backup's packages"
        apt-get install -y -qq "$SRC"/packages/kiwix/*.deb >/dev/null 2>&1 || apt-get install -y -qq kiwix-tools || true
      else
        apt-get install -y -qq kiwix-tools || echo "Kiwix not installed — run Set up in the Library."
      fi
    fi
    if [[ -d "$SRC/config/systemd/stonepi-kiwix.service.d" ]]; then
      mkdir -p /etc/systemd/system/stonepi-kiwix.service.d
      rsync -a "$SRC/config/systemd/stonepi-kiwix.service.d/" /etc/systemd/system/stonepi-kiwix.service.d/
    fi
    # Library drive mount (only if that drive is plugged in and fstab lacks it).
    if [[ -s "$SRC/manifests/fstab-library.txt" ]]; then
      while read -r line; do
        uuid="$(awk '{print $1}' <<<"$line")"; uuid="${uuid#UUID=}"
        mp="$(awk '{print $2}' <<<"$line")"
        if blkid -U "$uuid" >/dev/null 2>&1 && ! grep -q "UUID=$uuid " /etc/fstab; then
          # exFAT lines carry the Library's numeric uid/gid from the old Pi;
          # on this one stonepi-library may have other ids.
          if id -u stonepi-library >/dev/null 2>&1; then
            line="$(sed -E "s/uid=[0-9]+/uid=$(id -u stonepi-library)/; s/gid=[0-9]+/gid=$(id -g stonepi-library)/" <<<"$line")"
          fi
          echo "$line" >> /etc/fstab
          mkdir -p "$mp"
        fi
      done < "$SRC/manifests/fstab-library.txt"
      systemctl daemon-reload
      mount -a 2>/dev/null || true
    fi
    # Content: USB backups keep ZIMs in a shared store beside the timestamped runs.
    STORE="$(dirname "$SRC")/library-content"
    MANIFEST="$DATA/library/backup-manifest.json"
    if [[ "$LIBRARY_CONTENT" == "1" && -f "$STORE/manifest.json" && -f "$MANIFEST" && -x /usr/local/sbin/stonepi-backup-library ]]; then
      # The manifest was written by the Library app, so the helper reads and
      # checks content_dir itself (allowed folders only, falls back to the
      # microSD when the drive is missing) and sets ownership file by file.
      echo "Restoring library content (this can take a while)"
      result="$(/usr/local/sbin/stonepi-backup-library restore "$STORE" "$MANIFEST" /var/log/stonepi-backup.log || true)"
      read -r status _bytes target <<<"$result"
      echo "Library content restore: ${status:-failed} → ${target:-/var/lib/stonepi/library/zim}"
    fi
    # The Library app reconciles on start (finds moved files, restarts the reader).
  fi
}
restore_library || echo "WARN: the Library reader or its content wasn't fully restored; open Library, Settings." >&2

# With --no-safety-copy an older restore's copy may still be there: don't pass it off as this one's.
if (( SAFETY_READY == 1 )); then set_safety_state restored; fi
if nginx -t 2>/dev/null; then systemctl reload nginx || true; fi
finish "Restored"
echo "Restore complete. Reboot if hostname or boot files were changed."
if (( SAFETY_READY == 1 )); then
  echo "The data from before is in $SAFETY. Go back with: sudo stonepi-restore --undo"
fi
echo "Verify Destinations: open /notify/settings?tab=destinations (ntfy / TRMNL)."
