#!/bin/bash
# Unit test for failover_hysteresis (no curl / systemctl).
set -euo pipefail
SCRIPT="$(cd "$(dirname "$0")" && pwd)/stonepi-failover-monitor.sh"
run() { bash "$SCRIPT" --test-hysteresis "$@"; }

assert_eq() {
  local got="$1" want="$2" label="$3"
  if [[ "$got" != "$want" ]]; then
    echo "FAIL $label: got='$got' want='$want'" >&2
    exit 1
  fi
  echo "ok $label"
}

# miss 1/2/3 → trip on third
assert_eq "$(run 0 0 0 0 3 2)" "1 0 none" "miss1"
assert_eq "$(run 0 1 0 0 3 2)" "2 0 none" "miss2"
assert_eq "$(run 0 2 0 0 3 2)" "0 0 on" "miss3_trip"

# pass while on: need 2
assert_eq "$(run 1 0 0 1 3 2)" "0 1 none" "pass1_still_on"
assert_eq "$(run 1 0 1 1 3 2)" "0 0 off" "pass2_clear"

# success while off resets misses
assert_eq "$(run 1 2 0 0 3 2)" "0 1 none" "ready_resets_misses"

# miss while already on increments but does not re-trip
assert_eq "$(run 0 0 0 1 3 2)" "1 0 none" "miss_while_on"

# A running backup pauses the count; a finished, stale or broken marker doesn't.
MARK="$(mktemp)"
trap 'rm -f "$MARK"' EXIT
marker() { printf "$1" > "$MARK"; STONEPI_BACKUP_MARK="$MARK" bash "$SCRIPT" --backup-running; }
now="$(date +%s)"
assert_eq "$(marker "STARTED=$now\nPID=$$\n")" "yes" "backup_running"
assert_eq "$(marker "STARTED=$((now - 1801))\nPID=$$\n")" "no" "backup_stuck"
assert_eq "$(marker "STARTED=$now\nPID=99999999\n")" "no" "backup_process_gone"
assert_eq "$(marker "garbage\n")" "no" "backup_marker_garbage"
rm -f "$MARK"
assert_eq "$(STONEPI_BACKUP_MARK="$MARK" bash "$SCRIPT" --backup-running)" "no" "no_backup"

# stonepi-backup itself: marks before stopping, clears once the Dashboard answers, and has the
# apps back before the slow steps that only touch the copy.
BACKUP="$(dirname "$SCRIPT")/stonepi-backup.sh"
FN="$(sed 's/\r$//' "$BACKUP" | sed -n '/^mark_apps_stopping() {/,/^}/p;/^mark_step() {/,/^}/p;/^restart_apps() {/,/^}/p')"
got="$(
  BACKUP_MARK="$MARK" MODE=local APPS="a b" PAUSE_FILE="$MARK.pause"
  eval "$FN"
  tries=0
  systemctl() { echo "systemctl $*"; }
  sleep() { :; }
  curl() { tries=$((tries + 1)); (( tries >= 3 )); }
  mark_apps_stopping
  STONEPI_BACKUP_MARK="$MARK" bash "$SCRIPT" --backup-running
  mark_step data
  sed -n 's/^STEP=//p' "$MARK"
  [[ "$(sed -n 's/^STARTED=//p' "$MARK")" == "$MARK_STARTED" ]] && echo "same start"
  mark_step starting
  restart_apps
  grep -qE '^SECONDS=[0-9]+$' "$PAUSE_FILE" && echo "pause saved"
  rm -f "$PAUSE_FILE"
  [[ -e "$MARK" ]] && echo left || echo "cleared after $tries tries"
)"
assert_eq "$got" "$(printf 'yes\ndata\nsame start\nsystemctl start a b\npause saved\ncleared after 3 tries')" "backup_marks_and_clears"
order="$(sed 's/\r$//' "$BACKUP" | grep -nE '^(mark_apps_stopping|systemctl stop \$APPS|restart_apps|encrypt_sensitive_in_stamp|log "Configuration copying"|if dpkg -s kiwix-tools.*)$' | cut -d: -f2- | cut -c1-14 | tr '\n' '|')"
assert_eq "$order" 'mark_apps_stop|systemctl stop|log "Configura|restart_apps|encrypt_sensit|if dpkg -s kiw|' "apps_back_before_slow_steps"

echo "all failover hysteresis tests passed"
