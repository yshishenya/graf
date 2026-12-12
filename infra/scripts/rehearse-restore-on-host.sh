#!/usr/bin/env sh
# Weekly restore rehearsal that runs ON the production host (systemd timer).
#
# It needs no SSH secret and no GitHub runner: it picks the newest complete
# dated backup under <deploy path>/backups/ and runs
# `infra/scripts/rehearse-rec-restore.sh --execute` for it. The rehearsal only
# restores into disposable targets and drops them afterwards.
#
# Result: the full output goes to <log dir>/rehearse-<UTC stamp>.log, the last
# verdict to <log dir>/last-result (`pass` or `blocked`), and the exit code is
# non-zero unless the rehearsal printed `restore_rehearsal_result=pass`, so a
# failed run is visible as a failed systemd unit.
set -eu

path="${TWOBRAIN_DEPLOY_PATH:-/opt/projects/2brain-rec}"
log_dir="${TWOBRAIN_REHEARSAL_LOG_DIR:-/var/log/graf-restore-rehearsal}"
script="${TWOBRAIN_REHEARSAL_SCRIPT:-$path/infra/scripts/rehearse-rec-restore.sh}"
keep_logs="${TWOBRAIN_REHEARSAL_KEEP_LOGS:-8}"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"

mkdir -p "$log_dir"
log="$log_dir/rehearse-$stamp.log"

blocked() {
  echo "restore_rehearsal_host_result=blocked"
  echo "reason=$1"
  printf 'blocked %s %s\n' "$stamp" "$1" > "$log_dir/last-result"
  exit 1
}

reference=""
for entry in $(ls -1r "$path/backups" 2>/dev/null); do
  case "$entry" in
    [0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]T[0-9][0-9][0-9][0-9][0-9][0-9]Z) ;;
    *) continue ;;
  esac
  dir="$path/backups/$entry"
  [ ! -L "$dir" ] && [ -d "$dir" ] || continue
  [ ! -L "$dir/postgres.dump" ] && [ -s "$dir/postgres.dump" ] || continue
  [ ! -L "$dir/minio-objects" ] && [ -d "$dir/minio-objects" ] || continue
  reference="$dir"
  break
done

[ -n "$reference" ] || blocked backup_reference_missing
[ -x "$script" ] || blocked rehearsal_script_missing

echo "backup_reference=$reference"
status=0
(cd "$path" && RESTORE_BACKUP_REFERENCE="$reference" "$script" --execute) > "$log" 2>&1 || status=$?
cat "$log"

if [ "$status" -ne 0 ] || ! grep -qx 'restore_rehearsal_result=pass' "$log"; then
  blocked restore_rehearsal_failed
fi

printf 'pass %s %s\n' "$stamp" "$reference" > "$log_dir/last-result"
echo "restore_rehearsal_host_result=pass"
echo "backup_reference=$reference"

# Keep only the newest logs.
ls -1r "$log_dir"/rehearse-*.log 2>/dev/null | tail -n +"$((keep_logs + 1))" | while read -r old; do
  rm -f -- "$old"
done
