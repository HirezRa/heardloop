#!/bin/sh
# Backup service entrypoint.
#   (no argument)       sleep until the next BACKUP_HOUR_UTC:00, run backup.sh, repeat (default service mode)
#                       Also wakes every 30s to honour /data/staging/run-backup-now from the API.
#   now                 one backup, then exit with its status (manual script and CI)
#   restore <set>       restore a set (see restore.sh; needs CONFIRM_RESTORE=yes)
# One JSON line per event on stdout. Never logs the passphrase or the database password.
set -eu

# Compose passes POSTGRES_PASSWORD (same as the db service). libpq reads PGPASSWORD; never echo it.
# `?` (no colon): the variable must be set; empty is allowed (throwaway CI databases with trust auth).
export PGPASSWORD="${POSTGRES_PASSWORD?POSTGRES_PASSWORD is not set}"

BACKUP_ROOT="${BACKUP_ROOT:-/backups}"
STAGING_ROOT="${STAGING_ROOT:-/data/staging}"
TRIGGER_FILE="${STAGING_ROOT}/run-backup-now"
# Owned by the backup user (uid 70). Never mutate the API's trigger file (sticky staging).
LAST_TRIGGER_STATE="${BACKUP_ROOT}/.last-trigger"
LAST_TRIGGER_RUN="${BACKUP_ROOT}/.last-trigger-run"
TRIGGER_MIN_INTERVAL_SEC=600

jlog() {
  # jlog <event> [extra JSON members, each starting with a comma]
  printf '{"at":"%s","event":"%s"%s}\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$1" "${2:-}"
}

mode="${1:-run}"

case "$mode" in
  now)
    exec /usr/local/bin/backup.sh
    ;;
  restore)
    shift
    exec /usr/local/bin/restore.sh "$@"
    ;;
  run) ;;
  *)
    jlog "backup.usage" ',"error":"unknown argument; use: now | restore <set> | (none)"'
    exit 2
    ;;
esac

hour="${BACKUP_HOUR_UTC:-01}"
case "$hour" in
  [0-9] | 0[0-9] | 1[0-9] | 2[0-3]) ;;
  *)
    jlog "backup.config_error" ',"error":"BACKUP_HOUR_UTC must be 0-23"'
    exit 2
    ;;
esac
hour=$(printf '%s' "$hour" | sed 's/^0*//')
hour="${hour:-0}"

if [ ! -d "$BACKUP_ROOT" ] || [ ! -w "$BACKUP_ROOT" ]; then
  jlog "backup.config_error" ',"error":"backup directory is missing or not writable for the backup user (uid 70)"'
  exit 1
fi

stop=0
child=""
on_term() {
  stop=1
  if [ -n "$child" ]; then kill -TERM "$child" 2>/dev/null || true; fi
}
trap on_term TERM INT

seconds_until_next_run() {
  now=$(date -u +%s)
  target=$(( now - now % 86400 + hour * 3600 ))
  if [ "$target" -le "$now" ]; then target=$(( target + 86400 )); fi
  echo $(( target - now ))
}

run_backup_once() {
  /usr/local/bin/backup.sh &
  child=$!
  status=0
  wait "$child" || status=$?
  child=""
  if [ "$status" -ne 0 ] && [ "$stop" -eq 0 ]; then
    jlog "backup.run_failed" ",\"exit_code\":$status"
  fi
}

trigger_mtime() {
  if [ -f "$TRIGGER_FILE" ]; then
    stat -c %Y "$TRIGGER_FILE" 2>/dev/null || echo 0
  else
    echo 0
  fi
}

# Stale trigger from an older release must not fire after upgrade: seed state, do not run.
if [ ! -f "$LAST_TRIGGER_STATE" ]; then
  init_mtime=$(trigger_mtime)
  if ! printf '%s\n' "$init_mtime" >"$LAST_TRIGGER_STATE"; then
    jlog "backup.trigger_state_failed" ',"error":"cannot create .last-trigger"'
    exit 1
  fi
fi

jlog "backup.service_started" ",\"hour_utc\":$hour"
next_due=$(date -u +%s)
next_due=$(( next_due + $(seconds_until_next_run) ))
jlog "backup.scheduled" ",\"in_seconds\":$(( next_due - $(date -u +%s) ))"

while [ "$stop" -eq 0 ]; do
  sleep 30 &
  child=$!
  wait "$child" || true
  child=""
  [ "$stop" -eq 0 ] || break

  # Honour a new API trigger by mtime only. Never rewrite or unlink the API file (sticky 1777).
  if [ -f "$TRIGGER_FILE" ]; then
    mtime=$(trigger_mtime)
    last=0
    if [ -f "$LAST_TRIGGER_STATE" ]; then
      last=$(cat "$LAST_TRIGGER_STATE" 2>/dev/null || echo 0)
    fi
    case "$last" in
      '' | *[!0-9]*) last=0 ;;
    esac
    if [ "$mtime" -gt "$last" ]; then
      # Record the mtime first so a crash mid-backup does not re-fire forever.
      if ! printf '%s\n' "$mtime" >"$LAST_TRIGGER_STATE"; then
        jlog "backup.trigger_state_failed"
        continue
      fi
      now=$(date -u +%s)
      last_run=0
      if [ -f "$LAST_TRIGGER_RUN" ]; then
        last_run=$(cat "$LAST_TRIGGER_RUN" 2>/dev/null || echo 0)
      fi
      case "$last_run" in
        '' | *[!0-9]*) last_run=0 ;;
      esac
      if [ "$last_run" -gt 0 ] && [ $(( now - last_run )) -lt "$TRIGGER_MIN_INTERVAL_SEC" ]; then
        jlog "backup.trigger_ignored" ',"reason":"rate_limit"'
        continue
      fi
      if ! printf '%s\n' "$now" >"$LAST_TRIGGER_RUN"; then
        jlog "backup.trigger_state_failed" ',"error":"cannot write .last-trigger-run"'
        continue
      fi
      jlog "backup.trigger_received"
      run_backup_once
      # Keep the nightly schedule; do not shift next_due.
      continue
    fi
  fi

  now=$(date -u +%s)
  if [ "$now" -ge "$next_due" ]; then
    run_backup_once
    next_due=$(( $(date -u +%s) + $(seconds_until_next_run) ))
    jlog "backup.scheduled" ",\"in_seconds\":$(( next_due - $(date -u +%s) ))"
  fi
done
jlog "backup.service_stopped"
exit 0
