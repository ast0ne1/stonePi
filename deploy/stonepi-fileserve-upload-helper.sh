#!/usr/bin/env bash
# Privileged helper for FileServe → Settings → upload size (sudo, stonepi-fileserve).
# Writes client_max_body_size for /files/ and reloads nginx.
# Usage:
#   stonepi-fileserve-upload-helper apply MB
#   stonepi-fileserve-upload-helper install-check
# MB is an integer from 10 to 512.
#
# The live file is /etc/nginx/snippets/stonepi-fileserve-body.conf, outside /opt/stonepi, so a
# reinstall or update (which rsyncs the shipped tree) never resets the admin's setting. The
# installer seeds it from deploy/nginx/stonepi-fileserve-body.conf only when it is missing.
#
# Lock-down (FileServe runs with NoNewPrivileges=no only for this helper):
#   - sudoers allows only "apply <2-3 digits>" for stonepi-files (install.sh);
#   - this script accepts exactly one integer, only from root or sudo by stonepi-files;
#   - the target path is fixed (no environment overrides) and must not be a symlink;
#   - one run at a time (flock), every change logged to the journal (tag stonepi-fileserve-upload).
set -euo pipefail
umask 022

export PATH=/usr/sbin:/usr/bin:/sbin:/bin

readonly CONF=/etc/nginx/snippets/stonepi-fileserve-body.conf
readonly LOCK=/run/stonepi-fileserve-upload-helper.lock
readonly ALLOWED_CALLER=stonepi-files
readonly MIN_MB=10
readonly MAX_MB=512

usage() {
  echo "Usage: stonepi-fileserve-upload-helper apply MB" >&2
  echo "       stonepi-fileserve-upload-helper install-check" >&2
  echo "MB must be an integer from ${MIN_MB} to ${MAX_MB}." >&2
  exit 2
}

audit() {
  logger -t stonepi-fileserve-upload -- "$*" 2>/dev/null || true
}

# Swap a new file in, keep it only if nginx -t passes; otherwise put the old one back so a
# later reload anywhere never trips over a broken snippet.
swap_in() {
  local tmp="$1" prev="${CONF}.prev"
  local had_prev=0
  if [[ -f "$CONF" ]]; then
    cp -a "$CONF" "$prev"
    had_prev=1
  fi
  mv -f "$tmp" "$CONF"
  if ! nginx -t; then
    if (( had_prev )); then
      mv -f "$prev" "$CONF"
    else
      rm -f "$CONF"
    fi
    echo "nginx rejected the new upload limit; kept the previous one." >&2
    exit 1
  fi
  rm -f "$prev"
}

cmd="${1:-}"
case "$cmd" in
  install-check)
    [[ $# -eq 1 ]] || usage
    command -v nginx >/dev/null 2>&1 || { echo "nginx missing" >&2; exit 1; }
    echo "ok"
    exit 0
    ;;
  apply)
    [[ $# -eq 2 ]] || usage
    mb="$2"
    if [[ ! "$mb" =~ ^[0-9]{2,3}$ ]] || (( 10#$mb < MIN_MB || 10#$mb > MAX_MB )); then
      usage
    fi
    mb=$((10#$mb))
    if [[ "$(id -u)" -ne 0 ]]; then
      echo "Run as root: sudo stonepi-fileserve-upload-helper apply MB" >&2
      exit 1
    fi
    caller="${SUDO_USER:-root}"
    if [[ "$caller" != "root" && "$caller" != "$ALLOWED_CALLER" ]]; then
      audit "refused apply ${mb} from ${caller}"
      echo "Not allowed for ${caller}." >&2
      exit 1
    fi
    if [[ -L "$CONF" || -L "$(dirname "$CONF")" ]]; then
      audit "refused apply ${mb}: ${CONF} is a symlink"
      echo "Refusing to write through a symlink: $CONF" >&2
      exit 1
    fi
    exec 9>"$LOCK"
    flock -w 20 9 || { echo "Another upload-limit change is running." >&2; exit 1; }
    mkdir -p "$(dirname "$CONF")"
    tmp="$(mktemp "${CONF}.XXXXXX.tmp")"
    trap 'rm -f "$tmp"' EXIT  # gone after swap_in; cleans up on any earlier failure
    cat > "$tmp" <<EOF
# FileServe upload body limit for location /files/ (backlog U44).
# Written by stonepi-fileserve-upload-helper from FileServe → Settings.
client_max_body_size ${mb}m;
EOF
    chown root:root "$tmp"
    chmod 644 "$tmp"
    swap_in "$tmp"
    systemctl reload nginx 2>/dev/null || systemctl restart nginx
    audit "upload limit set to ${mb} MB by ${caller}"
    echo "ok ${mb}"
    ;;
  ""|-h|--help)
    usage
    ;;
  *)
    usage
    ;;
esac
