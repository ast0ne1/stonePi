#!/bin/bash
# Privileged helper for Dashboard backup/restore actions.
# Usage:
#   stonepi-backup-helper list
#   stonepi-backup-helper drill [BACKUP_DIR]
#   stonepi-backup-helper drill-network [NAME]       (downloads a copy, checks it, removes it)
#   stonepi-backup-helper restore BACKUP_DIR         (waits; Recover)
#   stonepi-backup-helper restore-start BACKUP_DIR   (own unit; Dashboard; result in last-restore.txt)
#   stonepi-backup-helper drill-status
#   stonepi-backup-helper backup-now local|usb|network [--force]   (--force: network Send again)
#   stonepi-backup-helper network-config KEY=VALUE...   (NETWORK_* in backup.conf)
#   stonepi-backup-helper network-smb-cred-set          (username, password[, domain] on stdin)
#   stonepi-backup-helper network-smb-cred-clear
#   stonepi-backup-helper network-test
#   stonepi-backup-helper network-status
#   stonepi-backup-helper network-key-create [--replace]   (SFTP key; prints the public key)
#   stonepi-backup-helper network-scan-host                (SFTP host key fingerprints)
#   stonepi-backup-helper network-trust-host SHA256:...    (pin that host key)
#   stonepi-backup-helper network-forget-host
#   stonepi-backup-helper network-list                     (JSON: copies on the share)
#   stonepi-backup-helper network-restore NAME             (download, verify, restore; own unit)
#   stonepi-backup-helper usb-config USB_FRESH_MAX_HOURS=N
#   stonepi-backup-helper local-schedule
#   stonepi-backup-helper local-schedule-status
#   stonepi-backup-helper recover-passwd-set   (password on stdin)
#   stonepi-backup-helper recover-passwd-clear
#   stonepi-backup-helper failover-on|failover-off|failover-status
set -euo pipefail

MOUNT="/mnt/stonepi-backup"
LABEL="STONEPI-BACKUP"
LOCAL_ROOT="/var/backups/stonepi"
CONF="/etc/stonepi/backup.conf"
FAILOVER_FLAG="/var/lib/stonepi/failover"
NGINX_FAILOVER="/etc/nginx/snippets/stonepi-failover.conf"
TIMER_UNIT="/etc/systemd/system/stonepi-local-backup.timer"
NETWORK_SECRETS="/etc/stonepi/backup-network"
NETWORK_STAMP="/var/lib/stonepi/last-network-backup.txt"
NETWORK_RESTORE_STAMP="/var/lib/stonepi/last-network-restore.txt"
RESTORE_STAMP="/var/lib/stonepi/last-restore.txt"
RESTORE_REASON_FILE="/run/stonepi-restore.reason"

# Set one key in backup.conf in place, keeping every other line. backup.conf is sourced
# by root, so callers validate VALUE first; it is written single-quoted.
conf_set() {
  local key="$1" val="$2" tmp
  if [[ "$val" == *"'"* || "$val" == *$'\n'* || "$val" == *$'\r'* ]]; then
    echo "Refusing $key: quotes and line breaks aren't allowed" >&2
    return 1
  fi
  mkdir -p "$(dirname "$CONF")"
  touch "$CONF"
  tmp="$(mktemp "${CONF}.XXXXXX")"
  grep -v -E "^${key}=" "$CONF" > "$tmp" || true
  printf "%s='%s'\n" "$key" "$val" >> "$tmp"
  chmod 644 "$tmp"
  mv -f "$tmp" "$CONF"
}

network_host_key_name() {
  if [[ -n "${NETWORK_PORT:-}" && "${NETWORK_PORT:-}" != "22" ]]; then
    echo "[${NETWORK_HOST}]:${NETWORK_PORT}"
  else
    echo "${NETWORK_HOST}"
  fi
}

# Rules match stonepi-network-backup's validate_conf.
network_value_ok() {
  local key="$1" val="$2"
  case "$key" in
    NETWORK_ENABLED|NETWORK_ENCRYPT) [[ "$val" =~ ^[01]$ ]] ;;
    NETWORK_PROTOCOL) [[ "$val" == "smb" || "$val" == "sftp" ]] ;;
    NETWORK_SFTP_USER) [[ -z "$val" || "$val" =~ ^[A-Za-z0-9._][A-Za-z0-9._-]{0,63}$ ]] ;;
    NETWORK_HOST) [[ "$val" =~ ^[A-Za-z0-9._-]{1,253}$ && "$val" != -* ]] ;;
    NETWORK_PORT) [[ -z "$val" ]] || { [[ "$val" =~ ^[0-9]{1,5}$ ]] && (( 10#$val >= 1 && 10#$val <= 65535 )); } ;;
    NETWORK_SHARE) [[ "$val" =~ ^[A-Za-z0-9._\ \$-]{1,80}$ ]] ;;
    NETWORK_PATH) [[ "$val" =~ ^[A-Za-z0-9._/\ -]{0,200}$ && "$val" != *..* ]] ;;
    NETWORK_SMB_VERSION) [[ "$val" == "3.1.1" || "$val" == "3.0" || "$val" == "2.1" ]] ;;
    NETWORK_KEEP_COUNT) [[ "$val" =~ ^[0-9]{1,2}$ ]] && (( 10#$val >= 1 && 10#$val <= 52 )) ;;
    NETWORK_KEEP_DAYS) [[ "$val" =~ ^[0-9]{1,4}$ ]] && (( 10#$val <= 3650 )) ;;
    *) return 1 ;;
  esac
}

ensure_mount() {
  mkdir -p "$MOUNT"
  if findmnt "$MOUNT" >/dev/null 2>&1; then
    return 0
  fi
  if blkid -L "$LABEL" >/dev/null 2>&1; then
    mount "LABEL=$LABEL" "$MOUNT"
  fi
}

load_conf() {
  LOCAL_ENABLED="${LOCAL_ENABLED:-0}"
  LOCAL_CADENCE="${LOCAL_CADENCE:-weekly}"
  LOCAL_WEEKDAY="${LOCAL_WEEKDAY:-Sun}"
  LOCAL_TIME="${LOCAL_TIME:-03:30}"
  LOCAL_ROOT="${LOCAL_ROOT:-/var/backups/stonepi}"
  if [[ -f "$CONF" ]]; then
    # shellcheck disable=SC1090
    source "$CONF"
  fi
}

cmd="${1:-}"
case "$cmd" in
  list)
    ensure_mount || true
    load_conf
    LOCAL_ROOT="${LOCAL_ROOT:-/var/backups/stonepi}"
    export LOCAL_ROOT
    python3 - <<'PY'
import json, os
from pathlib import Path

rows = []

def add_dir(p: Path, kind: str, name=None):
    if not p.is_dir():
        return
    info = p / "backup-info.txt"
    meta = {
        "path": str(p),
        "name": name or p.name,
        "kind": kind,
        "status": "unknown",
        "size": "",
        "timestamp": "",
    }
    if info.is_file():
        for line in info.read_text(encoding="utf-8", errors="ignore").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                meta[k.strip().lower()] = v.strip()
    meta["kind"] = kind
    rows.append(meta)

local_root = Path(os.environ.get("LOCAL_ROOT", "/var/backups/stonepi"))
add_dir(local_root / "current", "local", "local-current")

usb_root = Path("/mnt/stonepi-backup/RaspberryPi-Backup")
if usb_root.is_dir():
    for p in sorted(usb_root.iterdir(), reverse=True):
        if p.is_dir():
            add_dir(p, "usb")

def sort_key(row):
    return row.get("timestamp") or row.get("name") or ""

rows.sort(key=sort_key, reverse=True)
print(json.dumps(rows[:20]))
PY
    ;;
  drill)
    shift || true
    /usr/local/sbin/stonepi-restore-drill "$@"
    ;;
  drill-network)
    NAME_ARG="${2:-}"
    if [[ -n "$NAME_ARG" && ! "$NAME_ARG" =~ ^stonepi-[A-Za-z0-9-]+-[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{4}\.tar\.zst(\.enc)?$ ]]; then
      echo "Usage: stonepi-backup-helper drill-network [stonepi-<host>-YYYY-MM-DD_HHMM.tar.zst]" >&2
      exit 1
    fi
    /usr/local/sbin/stonepi-restore-drill --network ${NAME_ARG:+"$NAME_ARG"}
    ;;
  drill-status)
    if [[ -f /var/lib/stonepi/last-restore-drill.txt ]]; then
      cat /var/lib/stonepi/last-restore-drill.txt
    else
      echo "STATUS=none"
    fi
    ;;
  restore|restore-start|restore-run)
    # restore:       runs here and waits (Recover, which a restore doesn't stop).
    # restore-start: Dashboard. The restore stops the Dashboard too, so it runs as its own unit
    #                (stonepi-restore-job) and records the result in $RESTORE_STAMP.
    SRC="${2:-}"
    if [[ -z "$SRC" || ! -d "$SRC" ]]; then
      echo "Usage: stonepi-backup-helper $cmd /path/to/backup" >&2
      exit 1
    fi
    # Check the real path, so ".." can't step out of the allowed trees.
    SRC="$(realpath -e -- "$SRC")"
    # Safety: local current, the USB tree, or a verified network download only
    case "$SRC" in
      /var/backups/stonepi/current) ;;
      /mnt/stonepi-backup/RaspberryPi-Backup/?*) ;;
      /var/backups/stonepi/network-restore/stonepi-?*) ;;
      *)
        echo "Refusing restore outside local current or USB backup tree" >&2
        exit 1
        ;;
    esac
    if [[ "$cmd" == "restore" ]]; then
      /usr/local/sbin/stonepi-restore "$SRC"
      exit 0
    fi
    if [[ "$cmd" == "restore-start" ]]; then
      if systemctl is-active --quiet stonepi-restore-job.service \
        || systemctl is-active --quiet stonepi-network-restore.service; then
        echo "A restore is already running" >&2
        exit 1
      fi
      systemctl reset-failed stonepi-restore-job.service >/dev/null 2>&1 || true
      systemd-run --unit=stonepi-restore-job --no-block --collect \
        --description="StonePi restore from a snapshot" -p TimeoutStartSec=2h \
        /usr/local/sbin/stonepi-backup-helper restore-run "$SRC" >/dev/null
      echo "started=stonepi-restore-job"
      exit 0
    fi
    snapshot_stamp() {
      ( umask 022; printf 'STATUS=%s\nPATH=%s\nTIMESTAMP=%s\nREASON=%s\n' "$1" "$SRC" "$(date -Is)" "${2:-}" \
          > "$RESTORE_STAMP.tmp" )
      mv -f "$RESTORE_STAMP.tmp" "$RESTORE_STAMP"
    }
    snapshot_stamp running "Restoring (apps stopped)"
    trap 'rc=$?; if (( rc != 0 )); then why="$(head -n1 "$RESTORE_REASON_FILE" 2>/dev/null || true)"; snapshot_stamp failed "${why:-stonepi-restore failed; see journalctl -u stonepi-restore-job}"; fi' EXIT
    /usr/local/sbin/stonepi-restore "$SRC"
    snapshot_stamp ok ""
    ;;
  backup-now)
    KIND="${2:-local}"
    case "$KIND" in
      local)
        # Never wait: the backup stops the Dashboard, which is waiting for this answer.
        systemctl start --no-block stonepi-local-backup.service
        echo "started=stonepi-local-backup"
        ;;
      usb)
        systemctl start stonepi-backup.service
        echo "started=stonepi-backup"
        ;;
      network)
        # Can take a while (packing + upload); read network-status afterwards
        # (LAST_RESULT: sent | already_sent | resent_missing | resent).
        if [[ "${3:-}" == "--force" ]]; then
          # Send again: same job, forced past the "already on the share" check.
          if systemctl is-active --quiet stonepi-network-backup.service \
            || systemctl is-active --quiet stonepi-network-backup-force.service; then
            echo "A network backup is already running" >&2
            exit 1
          fi
          systemctl reset-failed stonepi-network-backup-force.service >/dev/null 2>&1 || true
          systemd-run --unit=stonepi-network-backup-force --no-block --collect \
            --description="StonePi network backup (send again)" \
            -p Nice=10 -p IOSchedulingClass=idle -p TimeoutStartSec=4h \
            -p Wants=network-online.target -p After=network-online.target \
            /usr/local/sbin/stonepi-network-backup --force >/dev/null
          echo "started=stonepi-network-backup-force"
        else
          systemctl start --no-block stonepi-network-backup.service
          echo "started=stonepi-network-backup"
        fi
        ;;
      *)
        echo "Usage: stonepi-backup-helper backup-now local|usb|network [--force]" >&2
        exit 1
        ;;
    esac
    ;;
  local-schedule)
    load_conf
    # Persist schedule knobs from env if provided by Dashboard via helper args.
    # Usage: local-schedule [enabled] [cadence] [time] [weekday]
    if [[ $# -ge 2 ]]; then
      LOCAL_ENABLED="${2}"
      LOCAL_CADENCE="${3:-$LOCAL_CADENCE}"
      LOCAL_TIME="${4:-$LOCAL_TIME}"
      LOCAL_WEEKDAY="${5:-$LOCAL_WEEKDAY}"
      mkdir -p "$(dirname "$CONF")"
      if [[ -f "$CONF" ]]; then
        # shellcheck disable=SC1090
        source "$CONF"
      fi
      # Re-apply overrides after source
      LOCAL_ENABLED="${2}"
      LOCAL_CADENCE="${3:-weekly}"
      LOCAL_TIME="${4:-03:30}"
      LOCAL_WEEKDAY="${5:-Sun}"
      LOCAL_ROOT="${LOCAL_ROOT:-/var/backups/stonepi}"
      LABEL="${LABEL:-STONEPI-BACKUP}"
      UUID="${UUID:-}"
      APPS="${APPS:-stonepi-auth stonepi-dashboard stonepi-notify stonepi-newscast stonepi-fileserve stonepi-eventtrakr stonepi-pinboard stonepi-studio stonepi-pricescout stonepi-sportguide stonepi-pricewatch stonepi-library stonepi-ripple stonepi-radio}"
      if [[ " $APPS " != *" stonepi-library "* ]] && systemctl cat stonepi-library.service >/dev/null 2>&1; then
        APPS="$APPS stonepi-library"
      fi
      # Owned by Library → Settings → Backup (stonepi-library-helper); keep it.
      INCLUDE_LIBRARY_CONTENT="${INCLUDE_LIBRARY_CONTENT:-0}"
      # Keep Network (F26) and USB settings, which this rewrite doesn't own.
      KEEP_LINES="$(grep -E '^(NETWORK_|USB_)[A-Z_]*=' "$CONF" 2>/dev/null || true)"
      cat > "$CONF" <<EOF
LABEL=$LABEL
UUID=$UUID
APPS="$APPS"
LOCAL_ENABLED=$LOCAL_ENABLED
LOCAL_CADENCE=$LOCAL_CADENCE
LOCAL_WEEKDAY=$LOCAL_WEEKDAY
LOCAL_TIME=$LOCAL_TIME
LOCAL_ROOT=$LOCAL_ROOT
INCLUDE_LIBRARY_CONTENT=$INCLUDE_LIBRARY_CONTENT
EOF
      if [[ -n "$KEEP_LINES" ]]; then
        printf '%s\n' "$KEEP_LINES" >> "$CONF"
      fi
      chmod 644 "$CONF"
    fi
    load_conf
    hour="${LOCAL_TIME%%:*}"
    minute="${LOCAL_TIME##*:}"
    hour="${hour#0}"
    minute="${minute#0}"
    hour="${hour:-0}"
    minute="${minute:-0}"
    if [[ "${LOCAL_CADENCE}" == "daily" ]]; then
      calendar="*-*-* ${hour}:${minute}:00"
    else
      wd="${LOCAL_WEEKDAY:-Sun}"
      calendar="${wd} *-*-* ${hour}:${minute}:00"
    fi
    cat > "$TIMER_UNIT" <<EOF
[Unit]
Description=Scheduled StonePi local backup

[Timer]
Unit=stonepi-local-backup.service
OnCalendar=${calendar}
Persistent=true
RandomizedDelaySec=10m

[Install]
WantedBy=timers.target
EOF
    systemctl daemon-reload
    if [[ "${LOCAL_ENABLED}" == "1" || "${LOCAL_ENABLED}" == "true" || "${LOCAL_ENABLED}" == "yes" ]]; then
      # enable + start timer only (avoid Requires=oneshot deactivating the timer;
      # avoid enable --now surprise Persistent catch-up on Save).
      systemctl enable stonepi-local-backup.timer
      systemctl start stonepi-local-backup.timer
      echo "local-schedule=enabled calendar=${calendar}"
    else
      systemctl disable --now stonepi-local-backup.timer >/dev/null 2>&1 || true
      echo "local-schedule=disabled"
    fi
    ;;
  recover-passwd-set|recovery-passwd-set)
    # Password on stdin keeps it out of ps/argv; the argv form stays for older Dashboards.
    if [[ $# -ge 2 ]]; then
      PW="$2"
    else
      IFS= read -r PW || true
    fi
    if [[ -z "$PW" || "$PW" == *$'\r'* ]]; then
      echo "Usage: echo PASSWORD | stonepi-backup-helper recover-passwd-set" >&2
      exit 1
    fi
    mkdir -p /etc/stonepi
    ( umask 077; printf 'stonepi:%s\n' "$PW" > /etc/stonepi/recover.passwd.tmp )
    chown root:root /etc/stonepi/recover.passwd.tmp
    mv -f /etc/stonepi/recover.passwd.tmp /etc/stonepi/recover.passwd
    rm -f /etc/stonepi/recovery.passwd
    echo "recover-passwd=set"
    ;;
  recover-passwd-clear|recovery-passwd-clear)
    rm -f /etc/stonepi/recover.passwd /etc/stonepi/recovery.passwd
    echo "recover-passwd=cleared"
    ;;
  network-config)
    shift
    if [[ $# -eq 0 ]]; then
      echo "Usage: stonepi-backup-helper network-config NETWORK_HOST=nas.home NETWORK_SHARE=backups ..." >&2
      exit 1
    fi
    # Check everything before writing anything.
    for pair in "$@"; do
      key="${pair%%=*}"
      val="${pair#*=}"
      if [[ "$pair" != *=* ]] || ! network_value_ok "$key" "$val"; then
        echo "Invalid setting: $key" >&2
        exit 1
      fi
    done
    for pair in "$@"; do
      conf_set "${pair%%=*}" "${pair#*=}"
    done
    echo "network-config=saved"
    ;;
  network-smb-cred-set)
    # stdin: username, password, optional domain (one per line) - never on argv.
    IFS= read -r SMB_USER || true
    IFS= read -r SMB_PASS || true
    IFS= read -r SMB_DOMAIN || true
    SMB_USER="${SMB_USER%$'\r'}"
    SMB_PASS="${SMB_PASS%$'\r'}"
    SMB_DOMAIN="${SMB_DOMAIN%$'\r'}"
    if [[ -z "$SMB_USER" || -z "$SMB_PASS" || "$SMB_USER" =~ [[:cntrl:]] || "$SMB_PASS" =~ [[:cntrl:]] ]]; then
      echo "Usage: printf 'user\npassword\n[domain]\n' | stonepi-backup-helper network-smb-cred-set" >&2
      exit 1
    fi
    if [[ -n "$SMB_DOMAIN" && ! "$SMB_DOMAIN" =~ ^[A-Za-z0-9._-]{1,64}$ ]]; then
      echo "Invalid domain" >&2
      exit 1
    fi
    install -d -m 700 -o root -g root "$NETWORK_SECRETS"
    (
      umask 077
      {
        printf 'username=%s\n' "$SMB_USER"
        printf 'password=%s\n' "$SMB_PASS"
        if [[ -n "$SMB_DOMAIN" ]]; then
          printf 'domain=%s\n' "$SMB_DOMAIN"
        fi
      } > "$NETWORK_SECRETS/smb.cred.tmp"
    )
    chown root:root "$NETWORK_SECRETS/smb.cred.tmp"
    mv -f "$NETWORK_SECRETS/smb.cred.tmp" "$NETWORK_SECRETS/smb.cred"
    echo "network-smb-cred=set"
    ;;
  network-smb-cred-clear)
    rm -f "$NETWORK_SECRETS/smb.cred"
    echo "network-smb-cred=cleared"
    ;;
  network-key-create)
    install -d -m 700 -o root -g root "$NETWORK_SECRETS"
    if [[ -f "$NETWORK_SECRETS/sftp_ed25519" && "${2:-}" != "--replace" ]]; then
      echo "SFTP key already exists (use --replace for a new one)" >&2
      head -n1 "$NETWORK_SECRETS/sftp_ed25519.pub"
      exit 0
    fi
    rm -f "$NETWORK_SECRETS/sftp_ed25519" "$NETWORK_SECRETS/sftp_ed25519.pub"
    ssh-keygen -q -t ed25519 -N "" -C "stonepi-backup@$(hostname -s)" -f "$NETWORK_SECRETS/sftp_ed25519"
    chmod 600 "$NETWORK_SECRETS/sftp_ed25519"
    chmod 644 "$NETWORK_SECRETS/sftp_ed25519.pub"
    head -n1 "$NETWORK_SECRETS/sftp_ed25519.pub"
    ;;
  network-scan-host)
    /usr/local/sbin/stonepi-network-backup --scan-host
    ;;
  network-trust-host)
    # Pin the host key whose fingerprint the admin confirmed (as shown by Test connection).
    WANT="${2:-}"
    if [[ ! "$WANT" =~ ^SHA256:[A-Za-z0-9+/=]{20,64}$ ]]; then
      echo "Usage: stonepi-backup-helper network-trust-host SHA256:..." >&2
      exit 1
    fi
    load_conf
    if [[ -z "${NETWORK_HOST:-}" ]]; then
      echo "Set NETWORK_HOST first" >&2
      exit 1
    fi
    keys="$(ssh-keyscan -T 10 -p "${NETWORK_PORT:-22}" -t ed25519,ecdsa,rsa "$NETWORK_HOST" 2>/dev/null || true)"
    match=""
    while IFS= read -r line; do
      [[ -n "$line" && "$line" != \#* ]] || continue
      fp="$(ssh-keygen -lf - <<<"$line" 2>/dev/null | awk '{print $2}')"
      if [[ "$fp" == "$WANT" ]]; then
        match="$line"
        break
      fi
    done <<<"$keys"
    if [[ -z "$match" ]]; then
      echo "The server didn't offer a key with that fingerprint; nothing saved" >&2
      exit 1
    fi
    install -d -m 700 -o root -g root "$NETWORK_SECRETS"
    touch "$NETWORK_SECRETS/known_hosts"
    chmod 600 "$NETWORK_SECRETS/known_hosts"
    ssh-keygen -R "$(network_host_key_name)" -f "$NETWORK_SECRETS/known_hosts" >/dev/null 2>&1 || true
    rm -f "$NETWORK_SECRETS/known_hosts.old"
    printf '%s\n' "$match" >> "$NETWORK_SECRETS/known_hosts"
    echo "network-host=trusted $WANT"
    ;;
  network-forget-host)
    load_conf
    if [[ -f "$NETWORK_SECRETS/known_hosts" && -n "${NETWORK_HOST:-}" ]]; then
      ssh-keygen -R "$(network_host_key_name)" -f "$NETWORK_SECRETS/known_hosts" >/dev/null 2>&1 || true
      rm -f "$NETWORK_SECRETS/known_hosts.old"
    fi
    echo "network-host=forgotten"
    ;;
  network-list)
    /usr/local/sbin/stonepi-network-backup --list
    ;;
  network-restore|network-restore-run)
    NAME_ARG="${2:-}"
    if [[ ! "$NAME_ARG" =~ ^stonepi-[A-Za-z0-9-]+-[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{4}\.tar\.zst(\.enc)?$ ]]; then
      echo "Usage: stonepi-backup-helper network-restore stonepi-<host>-YYYY-MM-DD_HHMM.tar.zst" >&2
      exit 1
    fi
    if [[ "$cmd" == "network-restore" ]]; then
      # The restore stops every app, including the Dashboard that asked for it: run it as its
      # own unit so stopping the caller doesn't kill it halfway. Result: network-status RESTORE_*.
      if systemctl is-active --quiet stonepi-network-restore.service \
        || systemctl is-active --quiet stonepi-restore-job.service; then
        echo "A restore is already running" >&2
        exit 1
      fi
      systemctl reset-failed stonepi-network-restore.service >/dev/null 2>&1 || true
      systemd-run --unit=stonepi-network-restore --no-block --collect \
        --description="StonePi restore from the network share" -p TimeoutStartSec=6h \
        -p Wants=network-online.target -p After=network-online.target \
        /usr/local/sbin/stonepi-backup-helper network-restore-run "$NAME_ARG" >/dev/null
      echo "started=stonepi-network-restore"
      exit 0
    fi
    restore_stamp() {
      ( umask 022; printf 'STATUS=%s\nNAME=%s\nTIMESTAMP=%s\nREASON=%s\n' "$1" "$NAME_ARG" "$(date -Is)" "${2:-}" \
          > "$NETWORK_RESTORE_STAMP.tmp" )
      mv -f "$NETWORK_RESTORE_STAMP.tmp" "$NETWORK_RESTORE_STAMP"
    }
    # Shares its download folder with stonepi-restore-drill --network: one at a time.
    mkdir -p /run/lock
    exec 8>/run/lock/stonepi-network-restore.lock
    if ! flock -n 8; then
      restore_stamp failed "A copy from the share is being checked; restore again when that's done"
      exit 1
    fi
    restore_stamp running "Downloading and checking"
    trap 'rc=$?; rm -rf /var/backups/stonepi/network-restore; if (( rc != 0 )); then restore_stamp failed "${RESTORE_REASON:-Restore failed; see journalctl -u stonepi-network-restore}"; fi' EXIT
    if ! FETCHED="$(/usr/local/sbin/stonepi-network-backup --fetch "$NAME_ARG" 2>"$NETWORK_RESTORE_STAMP.err")"; then
      RESTORE_REASON="$(tail -n1 "$NETWORK_RESTORE_STAMP.err" 2>/dev/null || true)"
      rm -f "$NETWORK_RESTORE_STAMP.err"
      exit 1
    fi
    rm -f "$NETWORK_RESTORE_STAMP.err"
    case "$FETCHED" in
      /var/backups/stonepi/network-restore/stonepi-*) ;;
      *) RESTORE_REASON="Unexpected fetch result"; exit 1 ;;
    esac
    restore_stamp running "Restoring (apps stopped)"
    RESTORE_REASON="stonepi-restore failed; see journalctl -u stonepi-network-restore"
    if ! /usr/local/sbin/stonepi-restore "$FETCHED"; then
      why="$(head -n1 "$RESTORE_REASON_FILE" 2>/dev/null || true)"
      RESTORE_REASON="${why:-$RESTORE_REASON}"
      exit 1
    fi
    restore_stamp ok ""
    ;;
  usb-config)
    shift
    for pair in "$@"; do
      key="${pair%%=*}"
      val="${pair#*=}"
      if [[ "$key" != "USB_FRESH_MAX_HOURS" || ! "$val" =~ ^[0-9]{1,4}$ ]] || (( 10#$val > 8760 )); then
        echo "Invalid setting: $key" >&2
        exit 1
      fi
    done
    for pair in "$@"; do
      conf_set "${pair%%=*}" "$((10#${pair#*=}))"
    done
    echo "usb-config=saved"
    ;;
  network-test)
    /usr/local/sbin/stonepi-network-backup --test
    ;;
  network-status)
    load_conf
    cred=0
    [[ -f "$NETWORK_SECRETS/smb.cred" ]] && cred=1
    echo "NETWORK_ENABLED=${NETWORK_ENABLED:-0}"
    echo "NETWORK_PROTOCOL=${NETWORK_PROTOCOL:-smb}"
    echo "NETWORK_HOST=${NETWORK_HOST:-}"
    echo "NETWORK_PORT=${NETWORK_PORT:-}"
    echo "NETWORK_SHARE=${NETWORK_SHARE:-}"
    echo "NETWORK_PATH=${NETWORK_PATH:-stonepi}"
    echo "NETWORK_SMB_VERSION=${NETWORK_SMB_VERSION:-3.0}"
    echo "NETWORK_ENCRYPT=${NETWORK_ENCRYPT:-0}"
    echo "NETWORK_KEEP_COUNT=${NETWORK_KEEP_COUNT:-4}"
    echo "NETWORK_KEEP_DAYS=${NETWORK_KEEP_DAYS:-0}"
    echo "SMB_CREDENTIALS=$cred"
    echo "NETWORK_SFTP_USER=${NETWORK_SFTP_USER:-}"
    if [[ -f "$NETWORK_SECRETS/sftp_ed25519.pub" ]]; then
      echo "SFTP_KEY=1"
      echo "SFTP_PUBKEY=$(head -n1 "$NETWORK_SECRETS/sftp_ed25519.pub")"
    else
      echo "SFTP_KEY=0"
    fi
    trusted=0
    if [[ -n "${NETWORK_HOST:-}" && -f "$NETWORK_SECRETS/known_hosts" ]]; then
      if ssh-keygen -F "$(network_host_key_name)" -f "$NETWORK_SECRETS/known_hosts" >/dev/null 2>&1; then
        trusted=1
      fi
    fi
    echo "HOST_TRUSTED=$trusted"
    echo "USB_FRESH_MAX_HOURS=${USB_FRESH_MAX_HOURS:-24}"
    if systemctl is-active --quiet stonepi-network-backup.service 2>/dev/null \n      || systemctl is-active --quiet stonepi-network-backup-force.service 2>/dev/null; then
      echo "RUNNING=1"
    else
      echo "RUNNING=0"
    fi
    if [[ -f "$NETWORK_RESTORE_STAMP" ]]; then
      sed 's/^/RESTORE_/' "$NETWORK_RESTORE_STAMP"
    fi
    if [[ -f "$NETWORK_STAMP" ]]; then
      sed 's/^/LAST_/' "$NETWORK_STAMP"
    else
      echo "LAST_STATUS=none"
    fi
    ;;
  local-schedule-status)
    load_conf
    enabled=0
    if systemctl is-enabled --quiet stonepi-local-backup.timer 2>/dev/null; then
      enabled=1
    fi
    next=""
    if systemctl list-timers stonepi-local-backup.timer --no-pager 2>/dev/null | awk 'NR==2{print $1" "$2}' | grep -qv '^$'; then
      next="$(systemctl list-timers stonepi-local-backup.timer --no-legend 2>/dev/null | awk '{print $1,$2,$3,$4}' | head -n1)"
    fi
    python3 - <<PY
import json
print(json.dumps({
  "enabled": ${enabled},
  "conf_enabled": "${LOCAL_ENABLED}",
  "cadence": "${LOCAL_CADENCE}",
  "weekday": "${LOCAL_WEEKDAY}",
  "time": "${LOCAL_TIME}",
  "root": "${LOCAL_ROOT}",
  "next": """${next}""".strip(),
}))
PY
    ;;
  failover-on)
    mkdir -p /var/lib/stonepi /etc/nginx/snippets
    printf 'on\n' > "$FAILOVER_FLAG"
    cat > "$NGINX_FAILOVER" <<'EOF'
# StonePi failover mode — / goes to recover when dashboard stack is unhealthy.
location = / {
    return 302 /recover/backup-progress;
}
EOF
    nginx -t && systemctl reload nginx
    systemctl start stonepi-recover || true
    echo "failover=on"
    ;;
  failover-off)
    printf 'off\n' > "$FAILOVER_FLAG"
    mkdir -p /etc/nginx/snippets
    echo "# failover off" > "$NGINX_FAILOVER"
    nginx -t && systemctl reload nginx
    echo "failover=off"
    ;;
  failover-status)
    if [[ -f "$FAILOVER_FLAG" ]] && grep -qi '^on' "$FAILOVER_FLAG"; then
      echo "failover=on"
    else
      echo "failover=off"
    fi
    ;;
  *)
    echo "Usage: stonepi-backup-helper {list|drill|drill-status|restore|restore-start|backup-now|local-schedule|local-schedule-status|network-config|network-smb-cred-set|network-smb-cred-clear|network-test|network-status|network-key-create|network-scan-host|network-trust-host|network-forget-host|network-list|network-restore|usb-config|recover-passwd-set|recover-passwd-clear|failover-on|failover-off|failover-status}" >&2
    exit 1
    ;;
esac
