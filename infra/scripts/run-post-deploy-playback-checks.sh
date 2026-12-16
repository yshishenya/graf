#!/usr/bin/env bash
# F307: the four post-deploy playback checks on one synthetic smoke recording.
#
#   --prepare   after the production smoke, before the media worker is recreated:
#               upload one short synthetic recording and record one retryable
#               interruption of its normalization job (nothing shared is touched)
#   --verify    after the deploy is recorded as done: new token, observe the job,
#               Range requests, read-only backfill snapshot, cleanup, report
#   --cleanup   remove what a prepared run left behind (rollback / interruption)
#
# Spec: specs/307-post-deploy-playback-checks (contract: contracts/post-deploy-output.md).
# Every command runs under `timeout` inside one shared budget (default 60 seconds).
# stderr of every subprocess goes to a private file that is removed on exit: only
# closed result lines reach the deploy log. This script never aborts the deploy by
# itself: --prepare always exits 0, --verify exits 1 only when a check failed.
set -uo pipefail

mode="${1:-}"
case "$mode" in
  --prepare | --verify | --cleanup) ;;
  *) echo "usage: $0 --prepare|--verify|--cleanup" >&2; exit 2 ;;
esac
if [[ "${TWOBRAIN_PRODUCTION_RELEASE_GATE:-}" != "1" ]]; then
  echo "post_deploy_checks=blocked"
  exit 1
fi
cd "$(dirname "$0")/../.." || exit 1

budget="${GRAF_POST_DEPLOY_BUDGET_SECONDS:-60}"
[[ "$budget" =~ ^[0-9]+$ ]] || budget=60
state_file="${GRAF_POST_DEPLOY_STATE_FILE:-$(git rev-parse --git-path graf-post-deploy-state 2>/dev/null)}"
if [[ -z "$state_file" ]]; then
  echo "post_deploy_checks=blocked"
  exit 1
fi
origin="${TWOBRAIN_PUBLIC_BASE_URL:-https://rec.2brain.pro}"
checks_py="scripts/post_deploy_playback_checks.py"

compose=(docker compose -f infra/docker-compose.yml)
if [[ -n "${GRAF_RELEASE_IMAGE_OVERRIDE:-}" ]]; then
  compose+=(-f "$GRAF_RELEASE_IMAGE_OVERRIDE")
fi
api=("${compose[@]}" exec -T rec-api)
media=("${compose[@]}" exec -T rec-media-worker)
maintenance=("${compose[@]}" run --pull never --rm --no-deps -T rec-maintenance)

trap 'exit 130' INT
trap 'exit 143' TERM
umask 077
work="$(mktemp -d "${TMPDIR:-/tmp}/graf-post-deploy.XXXXXX")" || exit 1
errlog="$work/stderr"
: >"$errlog"
started=$SECONDS
spent_before=0
run_id=""
meeting_id=""
session_id=""
held=0
cleanup_done=0
failed_steps="" # closed facts "<step>:<exit code>" of failed sub-steps; never any command output
cleanup_ok=0 # 1 only after the last cleanup_run removed everything; the state file outlives a failed one

finish_work() { rm -rf -- "$work"; }

# --- state file (private, outside the deploy log) ---------------------------------------------
state_get() { sed -n "s/^$1=//p" "$state_file" 2>/dev/null | tail -n 1; }
state_write() {
  local temporary="$state_file.tmp.$$"
  {
    printf 'run_id=%s\nmeeting_id=%s\nsession_id=%s\nheld=%s\nprepare_ok=%s\nspent=%s\n' \
      "$run_id" "$meeting_id" "$session_id" "$held" "$1" "$(( SECONDS - started ))"
  } >"$temporary" && mv -f -- "$temporary" "$state_file"
}

# --- budget helpers ------------------------------------------------------------------------------
# Prints min(cap, seconds left in the shared budget); fails when nothing is left
# (`timeout 0` would mean "no limit").
cap_for() {
  local left=$(( budget - spent_before - (SECONDS - started) ))
  (( left > 0 )) || return 1
  (( $1 < left )) && echo "$1" || echo "$left"
}
# step <name> <cap> <command...>: facts JSON to $work/<name>.json; a step that
# fails, times out or prints something else than a JSON object leaves an error fact.
step() {
  local name="$1" cap="$2" t code=0
  shift 2
  if ! t="$(cap_for "$cap")"; then
    printf '{"error":"timeout"}\n' >"$work/$name.json"
    failed_steps+="${failed_steps:+,}budget:124"
    return 124
  fi
  timeout --kill-after=2s "${t}s" "$@" >"$work/$name.json" 2>>"$errlog" || code=$?
  if [[ "$code" != 0 ]] || ! python3 -c 'import json,sys; assert isinstance(json.load(open(sys.argv[1])), dict)' "$work/$name.json" 2>>"$errlog"; then
    if [[ "$code" == 124 || "$code" == 137 ]]; then
      printf '{"error":"timeout"}\n' >"$work/$name.json"
    else
      printf '{"error":"check_error"}\n' >"$work/$name.json"
    fi
    failed_steps+="${failed_steps:+,}$name:$(( code == 0 ? 1 : code ))"
    return $(( code == 0 ? 1 : code ))
  fi
}
json_get() { python3 -c 'import json,sys; v=json.load(open(sys.argv[1])).get(sys.argv[2]); print("" if v is None else v)' "$1" "$2" 2>>"$errlog"; }

token_file() { printf '/tmp/twobrain-rec-smoke-auth-token-%s' "$run_id"; }
artifact_dir() { printf '/tmp/twobrain-rec-smoke-artifact-%s' "$run_id"; }

# --- cleanup: by exact run_id; its own caps (it must reach zero residue) --------------------------
cleanup_run() {
  local meeting="$1" session="$2" cap_auth="$3" cap_artifacts="$4" cap_files="$5" ok=1
  local auth_args=(python scripts/cleanup_smoke_auth_session.py --run-id "$run_id" --execute)
  local artifact_args=(
    python scripts/cleanup_smoke_artifacts.py --run-id "$run_id" --execute
    --residue-owner deployment-operator --residue-follow-up-reason automatic-post-deploy-cleanup-incomplete
  )
  if [[ -n "$meeting" && -n "$session" ]]; then
    artifact_args+=(--meeting-id "$meeting" --session-id "$session")
  fi
  timeout --kill-after=2s "${cap_auth}s" "${maintenance[@]}" "${auth_args[@]}" >"$work/auth-cleanup.json" 2>>"$errlog" || ok=0
  timeout --kill-after=2s "${cap_artifacts}s" "${maintenance[@]}" "${artifact_args[@]}" >"$work/cleanup.json" 2>>"$errlog" || ok=0
  timeout --kill-after=2s "${cap_files}s" "${api[@]}" sh -c 'rm -rf -- "$1" "$2"' _ "$(artifact_dir)" "$(token_file)" >/dev/null 2>>"$errlog" || true
  # A zero exit is not enough: the cleanup scripts report residue as a verdict and still exit 0.
  python3 -c 'import json,sys
c=json.load(open(sys.argv[1])); a=json.load(open(sys.argv[2]))
sys.exit(0 if c.get("cleanup_result")=="pass" and not c.get("residue_records") and a.get("auth_cleanup_result")=="pass" else 1)' \
    "$work/cleanup.json" "$work/auth-cleanup.json" 2>>"$errlog" || ok=0
  cleanup_done=1
  cleanup_ok=$ok
  [[ "$ok" == 1 ]] || failed_steps+="${failed_steps:+,}cleanup:1"
  [[ "$ok" == 1 ]]
}

cleanup_from_state() {
  [[ -s "$state_file" ]] || return 0
  run_id="$(state_get run_id)"
  meeting_id="$(state_get meeting_id)"
  session_id="$(state_get session_id)"
  if [[ -n "$run_id" ]] && ! cleanup_run "$meeting_id" "$session_id" 4 6 2; then
    # The state file is the only record of run_id: keep it so a later --cleanup/--prepare can retry.
    echo "post_deploy_cleanup_result=warning"
    return 1
  fi
  rm -f -- "$state_file"
}

on_exit_verify() {
  local status=$?
  if [[ "$cleanup_done" != 1 && -n "$run_id" ]]; then
    cleanup_run "$meeting_id" "$session_id" 4 6 2 >/dev/null || true
  fi
  if [[ "$mode" == "--verify" && "$cleanup_ok" == 1 ]]; then rm -f -- "$state_file"; fi
  finish_work
  return "$status"
}

# --- --cleanup ---------------------------------------------------------------------------------
if [[ "$mode" == "--cleanup" ]]; then
  cleanup_status=0
  cleanup_from_state || cleanup_status=1
  finish_work
  exit "$cleanup_status"
fi

# --- --prepare ---------------------------------------------------------------------------------
if [[ "$mode" == "--prepare" ]]; then
  trap finish_work EXIT
  if ! cleanup_from_state; then
    # The earlier run could not be cleaned: keep its identifiers (the only record of run_id), but mark the
    # preparation as failed so that --verify can never take that old run for this deployment's preparation.
    sed 's/^prepare_ok=.*/prepare_ok=0/' "$state_file" >"$state_file.tmp.$$" && mv -f -- "$state_file.tmp.$$" "$state_file"
    echo "post_deploy_prepare_result=fail"
    exit 0
  fi
  run_id="postdeploy-$(date -u +%Y%m%d-%H%M%S)-$(od -An -N4 -tx1 /dev/urandom | tr -d ' \n')"
  state_write 0 # run_id is recorded before any synthetic data exists

  prepare_failed() {
    # Partial synthetic data is removed here; this cleanup has its own caps and is not part of the budget.
    cleanup_run "$meeting_id" "$session_id" 4 6 2 || true
    if [[ "$cleanup_ok" == 1 ]]; then rm -f -- "$state_file"; fi
    [[ -z "$failed_steps" ]] || echo "post_deploy_prepare_failed_steps=$failed_steps"
    echo "post_deploy_prepare_result=fail"
    exit 0
  }

  artifact_cap="$(cap_for 5)" || { failed_steps="budget:124"; prepare_failed; }
  if ! { timeout --kill-after=2s "${artifact_cap}s" "${media[@]}" python scripts/create_test_artifact.py --stream --duration-seconds 3 2>>"$errlog" \
      | timeout --kill-after=2s "${artifact_cap}s" "${api[@]}" python scripts/create_test_artifact.py --receive --out "$(artifact_dir)" >"$work/artifact.json" 2>>"$errlog"; }; then
    failed_steps="artifact:1"
    prepare_failed
  fi
  step seed 15 "${maintenance[@]}" python scripts/seed_smoke_identity.py --run-id "$run_id" --execute || prepare_failed
  [[ "$(json_get "$work/seed.json" seed_result)" == "pass" ]] || prepare_failed
  step auth 3 "${api[@]}" python scripts/issue_smoke_auth_session.py --run-id "$run_id" --execute \
    --ttl-seconds 600 --token-file "$(token_file)" || prepare_failed
  step upload 5 "${api[@]}" python scripts/upload_test_artifact.py --api "$origin" \
    --organization "$(json_get "$work/auth.json" X-Organization-Id)" --workspace "$(json_get "$work/auth.json" X-Workspace-Id)" \
    --user "$(json_get "$work/auth.json" X-User-Id)" --device "$(json_get "$work/auth.json" X-Device-Id)" \
    --run-id "$run_id" --token-file "$(token_file)" --artifact "$(artifact_dir)" || prepare_failed
  meeting_id="$(json_get "$work/upload.json" meeting_id)"
  session_id="$(json_get "$work/upload.json" session_id)"
  [[ -n "$meeting_id" && -n "$session_id" ]] || prepare_failed
  state_write 0
  # A hold that did not stick is only automatic_retry's failure (Q8): the other checks still run.
  held=0
  if step hold 3 "${media[@]}" python "$checks_py" hold-retry --run-id "$run_id" \
    && [[ "$(json_get "$work/hold.json" held)" == "True" ]]; then
    held=1
  fi
  state_write 1
  echo "post_deploy_prepare_result=pass"
  exit 0
fi

# --- --verify ----------------------------------------------------------------------------------
trap on_exit_verify EXIT
if [[ ! -s "$state_file" || "$(state_get prepare_ok)" != "1" ]]; then
  cleanup_from_state
  python3 "apps/server/$checks_py" report --prepare-failed
  exit_code=$?
  echo "post_deploy_checks_seconds=$(( SECONDS - started ))"
  echo "post_deploy_checks_result=fail"
  exit "$exit_code"
fi
run_id="$(state_get run_id)"
meeting_id="$(state_get meeting_id)"
session_id="$(state_get session_id)"
spent="$(state_get spent)"
[[ "$spent" =~ ^[0-9]+$ ]] && spent_before="$spent"
if [[ "$(state_get held)" == "1" ]]; then printf '{"held":true}\n' >"$work/held.json"; else printf '{"held":false}\n' >"$work/held.json"; fi

# The api container was recreated since --prepare: its token file is gone, so issue a new one.
step auth 4 "${api[@]}" python scripts/issue_smoke_auth_session.py --run-id "$run_id" --execute \
  --ttl-seconds 600 --token-file "$(token_file)"
auth_ok=$?
step observe 12 "${media[@]}" python "$checks_py" observe --run-id "$run_id" --wait-seconds 9
if [[ "$auth_ok" == 0 ]]; then
  step range 6 "${api[@]}" python "$checks_py" range --run-id "$run_id" --api "$origin" \
    --token-file "$(token_file)" --meeting-id "$meeting_id"
else
  printf '{"error":"check_error"}\n' >"$work/range.json"
fi
step snapshot 4 "${media[@]}" python "$checks_py" snapshot --run-id "$run_id"
cleanup_run "$meeting_id" "$session_id" 4 6 2 || printf '{"cleanup_result":"fail"}\n' >"$work/cleanup.json"
for name in cleanup auth-cleanup; do
  [[ -s "$work/$name.json" ]] || printf '{}\n' >"$work/$name.json"
done

python3 "apps/server/$checks_py" report --held "$work/held.json" --observe "$work/observe.json" \
  --range "$work/range.json" --snapshot "$work/snapshot.json" --cleanup "$work/cleanup.json" \
  --auth-cleanup "$work/auth-cleanup.json" 2>>"$errlog"
report_code=$?
if [[ "$report_code" == 0 ]]; then
  result=pass
else
  result=fail
fi
[[ -z "$failed_steps" ]] || echo "post_deploy_failed_steps=$failed_steps"
echo "post_deploy_checks_seconds=$(( spent_before + SECONDS - started ))"
echo "post_deploy_checks_result=$result"
exit "$report_code"
