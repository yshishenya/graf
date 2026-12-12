#!/usr/bin/env bash
# Run the remote part of one production deploy and return its output and exit
# status even when the connection to the server is lost on the way.
#
#   remote-deploy-session.sh <host> <remote path> <run id> <remote command>
#
# The remote command starts the deploy in its own session on the server and
# keeps its output in <git dir>/graf-deploy-logs/<run id>.log (see the start of
# the remote script in cd-remote.sh).  A lost connection therefore does not stop
# the deploy.  When ssh itself fails (exit status 255) this script reconnects,
# waits for the run to finish and prints that file.  The exit status is the
# status of the remote run.  Nothing is guessed: if the result cannot be read,
# the deploy is reported as blocked with the place where the log is kept.
set -euo pipefail

if [[ "$#" -ne 4 ]]; then
  echo "usage: remote-deploy-session.sh <host> <remote path> <run id> <remote command>" >&2
  exit 2
fi
host="$1"
remote_path="$2"
run_id="$3"
remote_command="$4"
if [[ ! "$run_id" =~ ^[A-Za-z0-9._-]{1,120}$ ]]; then
  echo "deploy_result=blocked"
  echo "reason=invalid_deploy_run_id"
  exit 1
fi

# Keepalives stop a quiet connection from being dropped on the way and turn a
# dead one into an error within a minute instead of an endless wait.
ssh_options=(-o ServerAliveInterval=15 -o ServerAliveCountMax=4 -o ConnectTimeout=20)
reconnects="${GRAF_DEPLOY_RECONNECTS:-60}"
pause="${GRAF_DEPLOY_RECONNECT_SECONDS:-10}"
poll="${GRAF_DEPLOY_FOLLOW_SECONDS:-5}"
wait_limit="${GRAF_DEPLOY_WAIT_SECONDS:-2700}"
if [[ ! "$reconnects" =~ ^[0-9]+$ || ! "$pause" =~ ^[0-9]+$ || ! "$poll" =~ ^[0-9]+$ || ! "$wait_limit" =~ ^[0-9]+$ ]]; then
  echo "deploy_result=blocked"
  echo "reason=invalid_deploy_reconnect_settings"
  exit 1
fi
finished='^deploy_remote_run=finished status=[0-9][0-9]*$'

set +e
output="$(ssh "${ssh_options[@]}" "$host" "$remote_command" 2>&1)"
status=$?
set -e
if [[ "$status" -ne 255 ]]; then
  printf '%s\n' "$output"
  exit "$status"
fi

# 255 is ssh's own failure, not the deploy's. Say what ssh said, then wait for
# the run on the server.
echo "deploy_connection=lost"
if [[ -n "$output" ]]; then
  printf '%s\n' "$output"
fi
if printf '%s\n' "$output" | grep -Eq 'Permission denied|Host key verification failed'; then
  # ssh was refused before any command ran; waiting cannot change that.
  echo "deploy_result=blocked"
  echo "reason=deploy_connection_refused"
  exit 1
fi

# Runs on the server.  Exit status: 0 the run finished (its log is printed),
# 3 still running, 4 the server has no log of this run, 5 the run is gone and
# left no result (its log is printed).  No `case` and no unbalanced parenthesis:
# the old bash shipped with macOS would end the text early.
follow=$(cat <<FOLLOW
cd $(printf '%q' "$remote_path") || exit 6
dir="\$(git rev-parse --git-path graf-deploy-logs)" || exit 6
log="\$dir/${run_id}.log"
pid_file="\$dir/${run_id}.pid"
i=0
gone=0
while :; do
  if [ -f "\$log" ] && grep -q '${finished}' "\$log"; then cat "\$log"; exit 0; fi
  i=\$((i+1))
  if [ ! -f "\$log" ]; then
    if [ "\$i" -gt 6 ]; then exit 4; fi
  elif [ -f "\$pid_file" ] && ! kill -0 "\$(cat "\$pid_file")" 2>/dev/null; then
    gone=\$((gone+1))
    if [ "\$gone" -ge 3 ]; then cat "\$log"; exit 5; fi
  fi
  if [ "\$i" -gt 120 ]; then exit 3; fi
  sleep ${poll}
done
FOLLOW
)
errors="$(mktemp "${TMPDIR:-/tmp}/graf-deploy-session.XXXXXX")"
trap 'rm -f "$errors"' EXIT
last_error=""
attempt=0
deadline=$((SECONDS + wait_limit))
while [[ "$attempt" -lt "$reconnects" && "$SECONDS" -le "$deadline" ]]; do
  attempt=$((attempt + 1))
  set +e
  output="$(ssh "${ssh_options[@]}" "$host" "$follow" 2>"$errors")"
  status=$?
  set -e
  if [[ -s "$errors" ]]; then
    last_error="$(tail -n 1 "$errors")"
  fi
  if [[ "$status" -eq 0 ]]; then
    code="$(printf '%s\n' "$output" | sed -n 's/^deploy_remote_run=finished status=\([0-9][0-9]*\)$/\1/p' | tail -n 1)"
    if [[ -n "$code" ]]; then
      echo "deploy_connection=restored reconnects=$attempt"
      printf '%s\n' "$output"
      exit "$code"
    fi
  elif [[ "$status" -eq 4 ]]; then
    # The server has no log of this run: the connection failed before it began.
    echo "deploy_result=blocked"
    echo "reason=deploy_connection_lost_before_start"
    exit 1
  elif [[ "$status" -eq 5 ]]; then
    # The run is no longer there and never wrote its result.
    printf '%s\n' "$output"
    echo "deploy_result=blocked"
    echo "reason=deploy_run_ended_without_result"
    echo "deploy_remote_log=graf-deploy-logs/${run_id}.log"
    exit 1
  fi
  sleep "$pause"
done

echo "deploy_result=blocked"
echo "reason=deploy_connection_lost_result_unknown"
echo "deploy_remote_log=graf-deploy-logs/${run_id}.log"
if [[ -n "$last_error" ]]; then
  printf 'deploy_connection_error=%s\n' "$last_error"
fi
exit 1
