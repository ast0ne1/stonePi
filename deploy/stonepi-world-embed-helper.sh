#!/usr/bin/env bash
# Privileged helper for Dashboard → Settings → Pixel World (sudo, stonepi-dash).
# Writes the Homepage iframe CSP allowlist into stonepi-world-embed.conf and reloads nginx.
# Usage:
#   stonepi-world-embed-helper apply [ORIGIN ...]
#   stonepi-world-embed-helper install-check
# Each ORIGIN is http://host[:port] or https://host[:port] (no path, no quotes).
#
# The live file is /etc/nginx/snippets/stonepi-world-embed.conf, outside /opt/stonepi, so a
# reinstall or update (which rsyncs the shipped tree) never resets the allowlist. The installer
# seeds it from deploy/nginx/stonepi-world-embed.conf only when it is missing.
#
# Lock-down: only root or sudo by stonepi-dash; at most 10 origins, each checked against a strict
# pattern (no path, quotes, spaces or ;); fixed target path (no environment overrides), never
# through a symlink; one run at a time (flock); every change logged (tag stonepi-world-embed).
set -euo pipefail
umask 022

export PATH=/usr/sbin:/usr/bin:/sbin:/bin

readonly CONF=/etc/nginx/snippets/stonepi-world-embed.conf
readonly LOCK=/run/stonepi-world-embed-helper.lock
readonly ALLOWED_CALLER=stonepi-dash
readonly MAX_ORIGINS=10

audit() {
  logger -t stonepi-world-embed -- "$*" 2>/dev/null || true
}

usage() {
  echo "Usage: stonepi-world-embed-helper apply [ORIGIN ...]" >&2
  echo "       stonepi-world-embed-helper install-check" >&2
  exit 2
}

valid_origin() {
  local o="$1"
  # scheme://host or scheme://host:port — no path, query, fragment, spaces, or quotes
  (( ${#o} <= 270 )) || return 1
  [[ "$o" =~ ^https?://[A-Za-z0-9._-]+(:([0-9]{1,5}))?$ ]] || return 1
  if [[ -n "${BASH_REMATCH[2]:-}" ]] && (( 10#${BASH_REMATCH[2]} < 1 || 10#${BASH_REMATCH[2]} > 65535 )); then
    return 1
  fi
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
    echo "nginx rejected the new embed allowlist; kept the previous one." >&2
    exit 1
  fi
  rm -f "$prev"
}

# Writes the new conf into the temp file given as $1; the rest are origins.
write_conf() {
  local tmp="$1"
  shift
  local ancestors="'self'"
  local o
  for o in "$@"; do
    ancestors="${ancestors} ${o}"
  done
  cat > "$tmp" <<EOF
# Pixel World Homepage iframe (https://gethomepage.dev/).
# Written by stonepi-world-embed-helper from Settings → Pixel World.
# More specific than location / so these headers replace the server-level CSP /
# X-Frame-Options. Do not set X-Frame-Options here - SAMEORIGIN would block the
# cross-origin iframe; CSP frame-ancestors is the allowlist.
location ^~ /world {
    proxy_pass http://stonepi_dashboard;
    proxy_intercept_errors on;
    error_page 502 503 504 = @dashboard_down;
    add_header X-Content-Type-Options nosniff;
    add_header Referrer-Policy same-origin;
    add_header Permissions-Policy "camera=(), microphone=(), geolocation=(), payment=()" always;
    add_header Content-Security-Policy "default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors ${ancestors}; form-action 'self' https:; script-src 'self' 'unsafe-inline' https://trmnl.com; style-src 'self' 'unsafe-inline' https://trmnl.com; img-src 'self' data: blob: https: http:; font-src 'self' data: https://trmnl.com; connect-src 'self' https: http:; media-src 'self' blob: data: https: http:; frame-src 'self' blob:" always;
}
EOF
  chmod 644 "$tmp"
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
    shift || true
    origins=()
    for o in "$@"; do
      o="$(printf '%s' "$o" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')"
      [[ -z "$o" ]] && continue
      if ! valid_origin "$o"; then
        echo "Invalid origin (use http://host or https://host:port, no path): $o" >&2
        exit 2
      fi
      origins+=("$o")
    done
    if (( ${#origins[@]} > MAX_ORIGINS )); then
      echo "At most ${MAX_ORIGINS} origins." >&2
      exit 2
    fi
    if [[ "$(id -u)" -ne 0 ]]; then
      echo "Run as root: sudo stonepi-world-embed-helper apply …" >&2
      exit 1
    fi
    caller="${SUDO_USER:-root}"
    if [[ "$caller" != "root" && "$caller" != "$ALLOWED_CALLER" ]]; then
      audit "refused apply from ${caller}"
      echo "Not allowed for ${caller}." >&2
      exit 1
    fi
    if [[ -L "$CONF" || -L "$(dirname "$CONF")" ]]; then
      audit "refused apply: ${CONF} is a symlink"
      echo "Refusing to write through a symlink: $CONF" >&2
      exit 1
    fi
    exec 9>"$LOCK"
    flock -w 20 9 || { echo "Another embed allowlist change is running." >&2; exit 1; }
    mkdir -p "$(dirname "$CONF")"
    tmp="$(mktemp "${CONF}.XXXXXX.tmp")"
    trap 'rm -f "$tmp"' EXIT  # gone after swap_in; cleans up on any earlier failure
    write_conf "$tmp" "${origins[@]}"
    chown root:root "$tmp"
    swap_in "$tmp"
    systemctl reload nginx 2>/dev/null || systemctl restart nginx
    audit "embed origins set to [${origins[*]}] by ${caller}"
    echo "ok"
    ;;
  ""|-h|--help)
    usage
    ;;
  *)
    usage
    ;;
esac
