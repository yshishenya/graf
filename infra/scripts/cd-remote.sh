#!/usr/bin/env bash
set -euo pipefail

MODE=""
FORWARD_ARGS=()
SKIP_LOCAL_CI=0
MANUAL_DEPLOY=0
SKIP_LOCAL_CI_EVIDENCE="${GRAF_SKIP_LOCAL_CI_EVIDENCE:-}"
BRANCH="${TWOBRAIN_DEPLOY_BRANCH:-$(git branch --show-current)}"
REMOTE_HOST="${TWOBRAIN_DEPLOY_HOST:-2brain.dev}"
REMOTE_PATH="${TWOBRAIN_DEPLOY_PATH:-/opt/projects/2brain-rec}"
CANDIDATE_PATH="${GRAF_RELEASE_CANDIDATE:-}"
EVIDENCE_PATH="${GRAF_RELEASE_EVIDENCE:-}"
SHA_PROOF_PATH="${GRAF_RELEASE_SHA_PROOF:-}"
READY_SNAPSHOT_PATH="${GRAF_RELEASE_READY_SNAPSHOT:-}"
READY_VERSION=""
EXPECTED_IMAGES=""
IMAGE_CANDIDATE_ID=""
IMAGE_DECISION_DIGEST=""
IMAGE_FULL_DIGEST=""
REUSE_AUTHORITATIVE_FULL=0

while [[ "$#" -gt 0 ]]; do
  case "$1" in
    --dry-run|--execute|--prepare-images|--forward-preflight|--forward-execute|--forward-confirm)
      if [[ -n "$MODE" ]]; then
        echo "reason=conflicting_release_modes" >&2
        exit 2
      fi
      MODE="${1#--}"
      shift
      if [[ "$MODE" == forward-* ]]; then
        if [[ "$#" -lt 3 || ! "$1" =~ ^[a-f0-9]{32}$ || ! "$2" =~ ^[a-f0-9]{32}$ || "$3" != /* ]]; then
          echo "reason=invalid_forward_preflight_arguments" >&2
          exit 2
        fi
        FORWARD_ARGS=("$1" "$2" "$3")
        shift 3
        if [[ "$MODE" != "forward-preflight" ]]; then
          if [[ "$#" -lt 4 || "$1" != /* || ! "$2" =~ ^sha256:[0-9a-f]{64}$ || "$3" != /* || "$4" != /* ]]; then
            echo "reason=invalid_forward_channel_approval" >&2
            exit 2
          fi
          FORWARD_ARGS+=("$1" "$2" "$3" "$4")
          shift 4
        fi
      fi
      ;;
    --manual)
      # Owner deploy of the exact master commit with no CI proof: the owner has
      # decided the commit is good. Everything on the server side still runs
      # (backup, image build, smoke checks, health checks).
      MANUAL_DEPLOY=1
      shift
      ;;
    --skip-local-ci)
      SKIP_LOCAL_CI=1
      shift
      ;;
    --skip-local-ci-evidence)
      SKIP_LOCAL_CI_EVIDENCE="${2:-}"
      shift 2
      ;;
    --branch)
      BRANCH="${2:-}"
      shift 2
      ;;
    --candidate)
      CANDIDATE_PATH="${2:-}"
      shift 2
      ;;
    --evidence)
      EVIDENCE_PATH="${2:-}"
      shift 2
      ;;
    --sha-proof)
      SHA_PROOF_PATH="${2:-}"
      shift 2
      ;;
    --ready-snapshot)
      READY_SNAPSHOT_PATH="${2:-}"
      shift 2
      ;;
    --version)
      READY_VERSION="${2:-}"
      shift 2
      ;;
    *)
      echo "usage: $0 [--dry-run|--execute|--forward-preflight <failed-id> <staged-id> <remote-archive>|--forward-execute/--forward-confirm <failed-id> <staged-id> <remote-archive> <remote-public-approval> <sha256:digest> <remote-decision> <remote-full-evidence>] [--skip-local-ci --skip-local-ci-evidence <json>] [--branch <name>] [--sha-proof <decision.json>|--candidate <decision.json>] [--evidence <full-evidence.json>] [--ready-snapshot <ready.json> --version <YYYY.MM.DD.N>]" >&2
      exit 2
      ;;
  esac
done
MODE="${MODE:-dry-run}"

if [[ "$MANUAL_DEPLOY" == "1" && ( -n "$CANDIDATE_PATH" || -n "$SHA_PROOF_PATH" || "$SKIP_LOCAL_CI" == "1" || "$MODE" == forward-* ) ]]; then
  echo "deploy_result=blocked"
  echo "reason=manual_deploy_conflicts_with_other_approvals"
  exit 1
fi

if [[ -n "$CANDIDATE_PATH" && -n "$SHA_PROOF_PATH" ]]; then
  echo "deploy_result=blocked"
  echo "reason=conflicting_release_approvals"
  exit 1
fi

if [[ "$MODE" == forward-* ]]; then
  if [[ "$BRANCH" != "master" || ( -z "$CANDIDATE_PATH" && -z "$SHA_PROOF_PATH" ) || "$SKIP_LOCAL_CI" == "1" ]]; then
    echo "${MODE//-/_}_result=blocked"
    echo "reason=${MODE//-/_}_requires_master_candidate_and_full_ci"
    exit 1
  fi
fi

if [[ -z "$BRANCH" ]]; then
  echo "deploy_result=blocked"
  echo "reason=missing_branch"
  exit 2
fi

if [[ ( "$MODE" == "execute" || "$MODE" == "prepare-images" ) && "$BRANCH" != "master" ]]; then
  echo "deploy_result=blocked"
  echo "reason=production_deploy_requires_master"
  echo "requested_branch=$BRANCH"
  exit 1
fi

if [[ "$MODE" == "execute" && -z "$CANDIDATE_PATH" && -z "$SHA_PROOF_PATH" && "$MANUAL_DEPLOY" != "1" ]]; then
  echo "deploy_result=blocked"
  echo "reason=release_candidate_required"
  exit 1
fi

if [[ "$MODE" == "execute" && "$SKIP_LOCAL_CI" == "1" && -z "$SKIP_LOCAL_CI_EVIDENCE" ]]; then
  echo "deploy_result=blocked"
  echo "reason=skip_local_ci_approval_evidence_required"
  exit 1
fi

if [[ "$MODE" == "execute" && "$SKIP_LOCAL_CI" == "1" ]]; then
  if ! python3 - "$SKIP_LOCAL_CI_EVIDENCE" <<'PY'
import json
import pathlib
import sys

path = pathlib.Path(sys.argv[1])
try:
    value = json.loads(path.read_text(encoding="utf-8"))
except (OSError, UnicodeError, json.JSONDecodeError) as exc:
    raise SystemExit(f"invalid skip-local-ci approval evidence: {exc}")
if not isinstance(value, dict):
    raise SystemExit("skip-local-ci approval evidence must be a JSON object")
required = ("reason", "approved_by", "approved_at")
if any(not isinstance(value.get(key), str) or not value[key].strip() for key in required):
    raise SystemExit("skip-local-ci approval evidence requires reason, approved_by and approved_at")
PY
  then
    echo "deploy_result=blocked"
    echo "reason=skip_local_ci_approval_evidence_invalid"
    exit 1
  fi
fi

cd "$(dirname "$0")/../.."

fetch_origin_retry() {
  local attempt delay=3
  for attempt in 1 2 3 4 5; do
    if git fetch "$@"; then
      [[ "$attempt" -gt 1 ]] && printf 'deploy_fetch_attempts=%s\n' "$attempt"
      return 0
    fi
    printf 'deploy: git fetch attempt %s of 5 failed; retrying in %ss\n' "$attempt" "$delay" >&2
    sleep "$delay"
    delay=$((delay * 2))
  done
  printf 'deploy: git fetch failed after 5 attempts\n' >&2
  return 1
}

if [[ "$MODE" != "dry-run" ]]; then
  if ! WORKTREE_STATUS="$(git status --porcelain --untracked-files=all)"; then
    echo "deploy_result=blocked"
    echo "reason=worktree_status_failed"
    exit 1
  fi
  if [[ -n "$WORKTREE_STATUS" ]]; then
    echo "deploy_result=blocked"
    echo "reason=dirty_worktree"
    exit 1
  fi

  CURRENT_BRANCH="$(git branch --show-current)"
  if [[ "$MODE" != "forward-confirm" && "$CURRENT_BRANCH" != "$BRANCH" ]]; then
    echo "deploy_result=blocked"
    echo "reason=branch_mismatch"
    echo "current_branch=$CURRENT_BRANCH"
    echo "deploy_branch=$BRANCH"
    exit 1
  fi

  if [[ "$MODE" != "forward-confirm" ]]; then
    fetch_origin_retry origin "$BRANCH"
  fi
  EXPECTED_SHA="$(git rev-parse HEAD)"
  if [[ "$MODE" != "forward-confirm" ]]; then
    ORIGIN_SHA="$(git rev-parse "origin/$BRANCH")"
    if [[ "$EXPECTED_SHA" != "$ORIGIN_SHA" ]]; then
      echo "deploy_result=blocked"
      echo "reason=origin_sha_mismatch"
      echo "local_sha=$EXPECTED_SHA"
      echo "origin_sha=$ORIGIN_SHA"
      exit 1
    fi
  fi
fi

if [[ -n "$CANDIDATE_PATH" ]]; then
  [[ -f "$CANDIDATE_PATH" ]] || { echo "deploy_result=blocked"; echo "reason=release_candidate_missing"; exit 1; }
  if ! CANDIDATE_VALIDATION_OUTPUT="$(infra/scripts/release-candidate.sh validate "$CANDIDATE_PATH" --current 2>&1)"; then
    printf '%s\n' "$CANDIDATE_VALIDATION_OUTPUT" >&2
    echo "deploy_result=blocked"
    echo "reason=release_candidate_invalid"
    exit 1
  fi
  printf '%s\n' "$CANDIDATE_VALIDATION_OUTPUT"
  candidate_status="$(python3 - "$CANDIDATE_PATH" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as handle:
    data = json.load(handle)
print(data.get("status", ""))
PY
)"
  if [[ "$candidate_status" != "go" ]]; then
    echo "deploy_result=blocked"
    echo "reason=release_candidate_not_go"
    echo "candidate_status=$candidate_status"
    exit 1
  fi
  if [[ -z "$EVIDENCE_PATH" ]]; then
    candidate_id="$(python3 - "$CANDIDATE_PATH" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as handle:
    print(json.load(handle).get("candidate_id", ""))
PY
)"
    [[ -n "$candidate_id" ]] && EVIDENCE_PATH=".dev/ci-evidence/authoritative-${candidate_id}.json"
  fi
  [[ -n "$EVIDENCE_PATH" && -f "$EVIDENCE_PATH" ]] || {
    echo "deploy_result=blocked"
    echo "reason=authoritative_full_evidence_missing"
    exit 1
  }
  if ! IMAGE_RELEASE_IDENTITY="$(python3 - "$CANDIDATE_PATH" "$EVIDENCE_PATH" "${EXPECTED_SHA:-}" <<'PY'
import hashlib
import importlib.util
import json
import pathlib
import sys

candidate_path, evidence_path = map(pathlib.Path, sys.argv[1:3])
deploy_sha = sys.argv[3].lower()
candidate_bytes = candidate_path.read_bytes()
evidence_bytes = evidence_path.read_bytes()
candidate = json.loads(candidate_bytes)
evidence = json.loads(evidence_bytes)
if candidate.get("status") != "go":
    raise SystemExit("the exact release decision bytes do not grant go")
expected = candidate.get("full_evidence_digest")
actual = "sha256:" + hashlib.sha256(evidence_bytes).hexdigest()
if expected != actual:
    raise SystemExit("authoritative Full CI evidence digest differs from the decision record")
validator_path = pathlib.Path("scripts/validate-ci-evidence.py")
spec = importlib.util.spec_from_file_location("ci_evidence", validator_path)
if spec is None or spec.loader is None:
    raise SystemExit("CI evidence validator is unavailable")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
errors = module.validate(evidence)
if errors:
    raise SystemExit("authoritative Full CI evidence is invalid: " + "; ".join(errors))
if evidence.get("candidate_id") != candidate.get("candidate_id"):
    raise SystemExit("authoritative Full CI evidence candidate ID differs from the decision record")
if evidence.get("requested_sha") != candidate.get("source_sha"):
    raise SystemExit("authoritative Full CI evidence SHA differs from the decision record")
if deploy_sha and candidate.get("source_sha", "").lower() != deploy_sha:
    raise SystemExit("candidate source SHA differs from the deployed SHA")
if evidence.get("lane") != "full" or evidence.get("authoritative_full") is not True:
    raise SystemExit("decision evidence is not an authoritative Full CI record")
print(candidate["candidate_id"], "sha256:" + hashlib.sha256(candidate_bytes).hexdigest(), actual)
PY
)"; then
    echo "deploy_result=blocked"
    echo "reason=authoritative_full_evidence_invalid"
    exit 1
  fi
  read -r IMAGE_CANDIDATE_ID IMAGE_DECISION_DIGEST IMAGE_FULL_DIGEST <<<"$IMAGE_RELEASE_IDENTITY"
  echo "authoritative_full_evidence=$EVIDENCE_PATH"
  REUSE_AUTHORITATIVE_FULL=1
  echo "release_candidate=go"
fi

if [[ -n "$SHA_PROOF_PATH" ]]; then
  # Proof by commit (F304): the full check ran for this exact master commit
  # under the key rc-sha-<commit>. The decision record and the evidence are
  # checked against each other, and the evidence bytes against GitHub itself,
  # before the dry run or any production command.
  PROOF_SHA="${EXPECTED_SHA:-$(git rev-parse HEAD)}"
  [[ -f "$SHA_PROOF_PATH" ]] || { echo "deploy_result=blocked"; echo "reason=sha_proof_missing"; exit 1; }
  [[ -n "$EVIDENCE_PATH" ]] || EVIDENCE_PATH=".dev/ci-evidence/authoritative-rc-sha-${PROOF_SHA}.json"
  [[ -f "$EVIDENCE_PATH" ]] || {
    echo "deploy_result=blocked"
    echo "reason=authoritative_full_evidence_missing"
    exit 1
  }
  if ! IMAGE_RELEASE_IDENTITY="$(python3 - "$SHA_PROOF_PATH" "$EVIDENCE_PATH" "$PROOF_SHA" <<'PY'
import hashlib
import json
import pathlib
import sys

decision_path, evidence_path = map(pathlib.Path, sys.argv[1:3])
sha = sys.argv[3].lower()
decision_bytes = decision_path.read_bytes()
evidence_bytes = evidence_path.read_bytes()
decision = json.loads(decision_bytes)
evidence = json.loads(evidence_bytes)
full_digest = "sha256:" + hashlib.sha256(evidence_bytes).hexdigest()
if not isinstance(decision, dict) or decision.get("status") != "go":
    raise SystemExit("the release decision does not grant go")
if decision.get("candidate_id") != f"rc-sha-{sha}" or decision.get("source_sha") != sha:
    raise SystemExit("the release decision belongs to another commit")
if decision.get("full_evidence_digest") != full_digest:
    raise SystemExit("the full-check evidence digest differs from the decision record")
if evidence.get("candidate_id") != decision["candidate_id"] or evidence.get("requested_sha") != sha:
    raise SystemExit("the full-check evidence belongs to another commit")
print(decision["candidate_id"], "sha256:" + hashlib.sha256(decision_bytes).hexdigest(), full_digest)
PY
)"; then
    echo "deploy_result=blocked"
    echo "reason=sha_proof_invalid"
    exit 1
  fi
  if ! python3 scripts/release_sha_proof.py verify --sha "$PROOF_SHA" --evidence "$EVIDENCE_PATH" >/dev/null; then
    echo "deploy_result=blocked"
    echo "reason=sha_proof_not_confirmed_by_github"
    exit 1
  fi
  read -r IMAGE_CANDIDATE_ID IMAGE_DECISION_DIGEST IMAGE_FULL_DIGEST <<<"$IMAGE_RELEASE_IDENTITY"
  echo "authoritative_full_evidence=$EVIDENCE_PATH"
  REUSE_AUTHORITATIVE_FULL=1
  echo "release_sha_proof=go"
fi

if [[ -n "$READY_SNAPSHOT_PATH" ]]; then
  # Re-check the prepared candidate here, before the dry run or any production
  # command, so a deploy invoked directly also refuses a moved or aged input.
  if [[ -z "$READY_VERSION" ]]; then
    echo "deploy_result=blocked"
    echo "reason=ready_snapshot_version_required"
    exit 1
  fi
  READY_SHA="${EXPECTED_SHA:-$(git rev-parse HEAD)}"
  # The signed app draft is not a server input: the release driver checks its
  # files against the snapshot itself before and after the deploy.
  if ! python3 scripts/release_candidate_state.py --output "$READY_SNAPSHOT_PATH" verify \
      --version "$READY_VERSION" --source-sha "$READY_SHA" --server-inputs-only; then
    echo "deploy_result=blocked"
    echo "reason=ready_snapshot_invalid"
    exit 1
  fi
  echo "release_ready_snapshot=$READY_SNAPSHOT_PATH"
  EXPECTED_IMAGES="$(python3 - "$READY_SNAPSHOT_PATH" <<'IMAGES'
import json
import sys

record = json.load(open(sys.argv[1], encoding="utf-8"))
images = record.get("images") or {}
print(",".join(f"{name}={digest}" for name, digest in sorted(images.items())))
IMAGES
)"
  [[ -z "$EXPECTED_IMAGES" ]] || echo "release_ready_images=$EXPECTED_IMAGES"
fi

if [[ "$MODE" == "dry-run" ]]; then
  cat <<EOF
deploy_result=dry_run
remote_host=$REMOTE_HOST
remote_path=$REMOTE_PATH
branch=$BRANCH
candidate=${CANDIDATE_PATH:-${SHA_PROOF_PATH:-$([[ "$MANUAL_DEPLOY" == "1" ]] && echo manual_owner_deploy || echo required_for_execute)}}
local_ci=$([[ "$MANUAL_DEPLOY" == "1" ]] && echo manual_owner_deploy || [[ "$SKIP_LOCAL_CI" == "1" ]] && echo skipped_incident_only || { [[ "$REUSE_AUTHORITATIVE_FULL" == "1" ]] && echo authoritative_full_reused || echo authoritative_full_required; })
posthog_stack_handoff=dry_run_metadata_only
posthog_stack_contract=infra/posthog/docker-compose.posthog.yml
posthog_stack_runtime_source=official_posthog_hobby_generated_compose_required
posthog_stack_execute=requires_explicit_release_approval
candidate_gates=$([[ -n "$CANDIDATE_PATH" ]] && echo passed || { [[ -n "$SHA_PROOF_PATH" ]] && echo sha_proof_full_check_only || echo not_supplied; })
steps=clean_worktree,branch_sync,pinned_sha,local_ci,remote_fetch,backup,runtime_secret_group,runtime_service_secret_permissions,runtime_db_secret_provision,media_storage_secret_provision,compose_config_secret_scan,migration_head,runtime_db_role_bootstrap,runtime_db_identity,initial_dispatch_closed,temporal_readiness,processing_worker_readiness,image_capability,profile_contract,media_worker_readiness_control,production_smoke,automatic_dispatch_open,guarded_rollback,runtime_secret_env_scan,public_health,automatic_retry_post_deploy,backfill_inventory_post_deploy,range_playback_post_deploy,normalization_cleanup_post_deploy,candidate_validation,authoritative_full_evidence_validation
EOF
  exit 0
fi

if [[ "$MODE" == "prepare-images" ]]; then
  echo "local_ci=not_required_for_image_preparation"
elif [[ "$REUSE_AUTHORITATIVE_FULL" == "1" ]]; then
  echo "local_ci=authoritative_full_reused"
elif [[ "$MANUAL_DEPLOY" == "1" ]]; then
  # The identity the server records is derived from the commit alone, so a manual
  # release is visibly manual in every attempt record.
  IMAGE_CANDIDATE_ID="rc-manual-$EXPECTED_SHA"
  IMAGE_DECISION_DIGEST="sha256:$(printf 'manual-owner-deploy:decision:%s' "$EXPECTED_SHA" | shasum -a 256 | cut -d' ' -f1)"
  IMAGE_FULL_DIGEST="sha256:$(printf 'manual-owner-deploy:full:%s' "$EXPECTED_SHA" | shasum -a 256 | cut -d' ' -f1)"
  echo "local_ci=manual_owner_deploy"
elif [[ "$SKIP_LOCAL_CI" != "1" ]]; then
  infra/scripts/ci-local.sh --full
  if ! POST_CI_WORKTREE_STATUS="$(git status --porcelain --untracked-files=all)"; then
    echo "deploy_result=blocked"
    echo "reason=worktree_status_failed_after_full"
    exit 1
  fi
  if [[ -n "$POST_CI_WORKTREE_STATUS" ]]; then
    echo "deploy_result=blocked"
    echo "reason=candidate_changed_during_full"
    exit 1
  fi
  POST_CI_SHA="$(git rev-parse HEAD)"
  fetch_origin_retry origin "$BRANCH"
  POST_CI_ORIGIN_SHA="$(git rev-parse "origin/$BRANCH")"
  if [[ "$POST_CI_SHA" != "$EXPECTED_SHA" || "$POST_CI_ORIGIN_SHA" != "$EXPECTED_SHA" ]]; then
    echo "deploy_result=blocked"
    echo "reason=candidate_changed_during_full"
    echo "expected_sha=$EXPECTED_SHA"
    echo "local_sha=$POST_CI_SHA"
    echo "origin_sha=$POST_CI_ORIGIN_SHA"
    exit 1
  fi
  echo "local_ci=full_passed"
else
  echo "local_ci=skipped_incident_only"
fi

remote_script=$(cat <<'SH'
set -eu
if [ "${6:-}" = "execute" ] && [ "${GRAF_DEPLOY_DETACHED:-}" != "1" ]; then
  # A production deploy must not depend on the operator's connection. The real
  # run starts in its own session with its output in a file under the git
  # directory; this shell only waits for it and prints that file. When the
  # connection is lost the run still finishes and records its result, and
  # remote-deploy-session.sh reads the file after it reconnects.
  run_id="${GRAF_DEPLOY_RUN_ID:-}"
  # No `case` here: its unbalanced parenthesis would end this script early when
  # the operator's bash is the old one shipped with macOS.
  if ! printf '%s' "$run_id" | grep -Eq '^[A-Za-z0-9._-]+$'; then
    echo "deploy_result=blocked"
    echo "reason=invalid_deploy_run_id"
    exit 1
  fi
  log_dir="$(git rev-parse --git-path graf-deploy-logs)"
  mkdir -p "$log_dir"
  chmod 700 "$log_dir"
  # Old runs are removed by age, never by count: a run that is still going
  # must keep its file however many attempts arrive meanwhile.
  find "$log_dir" -type f -mtime +30 -exec rm -f -- {} +
  log="$log_dir/$run_id.log"
  if [ -e "$log" ]; then
    echo "deploy_result=blocked"
    echo "reason=deploy_run_id_reused"
    exit 1
  fi
  (umask 077 && : >"$log")
  # The end marker starts on its own line even when the run stopped mid-line.
  GRAF_DEPLOY_DETACHED=1 setsid --wait nohup bash -c \
    'bash "$@"; code=$?; printf "\ndeploy_remote_run=finished status=%s\n" "$code"; exit "$code"' \
    deploy "$0" "$@" >>"$log" 2>&1 </dev/null &
  # With this number a reconnected operator can tell a run that is still going
  # from one that ended without leaving its result (reboot, out of memory).
  printf '%s\n' "$!" >"$log_dir/$run_id.pid"
  set +e
  wait "$!"
  detached_status=$?
  set -e
  cat "$log"
  exit "$detached_status"
fi
# --- end of the detached-run prologue ---
branch="$1"
expected_sha="$2"
candidate_id="$3"
decision_digest="$4"
full_digest="$5"
mode="$6"
expected_images="$7"
shift 7
deploy_lock="$(git rev-parse --git-path twobrain-rec-deploy.lock)"
exec 9>"$deploy_lock"
if ! /usr/bin/flock -n 9; then
  echo "deploy_result=blocked"
  echo "reason=deploy_already_running"
  exit 1
fi
previous_sha="$(git rev-parse HEAD)"

worktree_status="$(git status --porcelain --untracked-files=all)"
unexpected_worktree_status="$(printf '%s\n' "$worktree_status" | grep -v -F -x "?? twobrain-rec-deploy.lock" || true)"
if [ -n "$unexpected_worktree_status" ]; then
  echo "deploy_result=blocked"
  echo "reason=remote_worktree_dirty"
  exit 1
fi

fetch_remote_origin_retry() {
  local attempt delay=3
  for attempt in 1 2 3 4 5; do
    if git fetch origin "$branch"; then
      [[ "$attempt" -gt 1 ]] && echo "deploy_remote_fetch_attempts=$attempt"
      return 0
    fi
    echo "deploy: remote git fetch attempt $attempt of 5 failed; retrying in ${delay}s" >&2
    sleep "$delay"
    delay=$((delay * 2))
  done
  echo "deploy: remote git fetch failed after 5 attempts" >&2
  return 1
}
if [ "$mode" = "forward-confirm" ]; then
  if [ "$previous_sha" != "$expected_sha" ]; then
    echo "forward_confirm_result=blocked"
    echo "reason=remote_active_source_mismatch"
    exit 1
  fi
else
  fetch_remote_origin_retry
  origin_sha="$(git rev-parse "origin/$branch")"
  if [ "$origin_sha" != "$expected_sha" ]; then
    echo "deploy_result=blocked"
    echo "reason=remote_origin_sha_mismatch"
    echo "expected_sha=$expected_sha"
    echo "origin_sha=$origin_sha"
    exit 1
  fi
fi
remote_branch="$(git branch --show-current)"
if [ "$remote_branch" != "$branch" ]; then
  echo "deploy_result=blocked"
  echo "reason=remote_branch_mismatch"
  echo "current_branch=$remote_branch"
  echo "deploy_branch=$branch"
  exit 1
fi
git cat-file -e "$expected_sha^{commit}"
release_images_source="$(git show "$expected_sha:infra/scripts/release-images.py")"
if [ "$mode" = "prepare-images" ]; then
  # Build or confirm both application images for the exact SHA in a detached
  # worktree: the deploy then reuses this cache and never rebuilds. No service,
  # container, override or attempt is touched here.
  build_dir="$(mktemp -d /tmp/graf-images.XXXXXX)"
  cleanup_build_dir() {
    git worktree remove --force "$build_dir" >/dev/null 2>&1 || {
      rm -rf "$build_dir"
      git worktree prune >/dev/null 2>&1 || true
    }
  }
  trap cleanup_build_dir EXIT
  git worktree add --detach "$build_dir" "$expected_sha" >/dev/null
  python3 -c "$release_images_source" cache-images --source-sha "$expected_sha" --build-dir "$build_dir"
  echo "prepare_images_result=pass"
  exit 0
fi
if [[ "$mode" == forward-* ]]; then
  forward_result="${mode//-/_}_result"
  forward_args=(--deployment-lock-fd 9 --failed-attempt "$1" --attempt-id "$2" --backup-directory "$3"
                --source-sha "$expected_sha" --candidate-id "$candidate_id"
                --decision-digest "$decision_digest" --full-digest "$full_digest")
  forward_run() {
    set -e
    python3 -c "$release_images_source" check-deployment-lock --deployment-lock-fd 9 >/dev/null
    set -a
    . ./.env >/dev/null 2>&1
    set +a
    if [ "$mode" = "forward-preflight" ]; then
      checked="$(python3 -c "$release_images_source" check-forward-claim "${forward_args[@]}" --checkout-sha "$previous_sha")"
      [ "$checked" = "forward_claim_verified" ]
      echo "forward_preflight_result=pass"
    else
      forward_args+=(--public-channel "$4" --public-channel-digest "$5" --release-decision "$6" --full-evidence "$7")
      if [ "$mode" = "forward-confirm" ]; then
        TWOBRAIN_PRODUCTION_RELEASE_GATE=1 \
          exec python3 infra/scripts/release-images.py confirm-forward "${forward_args[@]}"
      fi
      checked="$(python3 -c "$release_images_source" check-forward-execution "${forward_args[@]}" --checkout-sha "$previous_sha")"
      [ "$checked" = "forward_execution_verified" ]
      if [ "$previous_sha" != "$expected_sha" ]; then
        git reset --hard "$expected_sha" >/dev/null
      fi
      TWOBRAIN_PRODUCTION_RELEASE_GATE=1 \
        exec python3 infra/scripts/release-images.py start-forward "${forward_args[@]}"
    fi
  }
  set +e
  if [ "$mode" = "forward-preflight" ]; then
    forward_output="$(forward_run "$@")"
    forward_status=$?
    if [ "$forward_status" -eq 0 ] && [ "$forward_output" = "$forward_result=pass" ]; then
      printf '%s\n' "$forward_output"
      exit 0
    fi
  else
    forward_pid=
    stop_forward_run() {
      trap '' TERM HUP INT
      if [ -n "$forward_pid" ]; then
        kill -TERM "$forward_pid" 2>/dev/null || true
        wait "$forward_pid" || true
      fi
      echo "$forward_result=blocked"
      echo "reason=forward_execution_interrupted"
      exit 1
    }
    trap stop_forward_run TERM HUP INT
    forward_run "$@" &
    forward_pid=$!
    wait "$forward_pid"
    forward_status=$?
    trap - TERM HUP INT
    if [ "$forward_status" -eq 0 ]; then
      exit 0
    fi
  fi
  echo "$forward_result=blocked"
  echo "reason=forward_evidence_unverified"
  exit 1
fi
if [ -n "${expected_images:-}" ]; then
  # The prepared images must be exactly the ones this deploy will reuse; a
  # changed cache is refused before the checkout moves or a service stops.
  set +e
  images_check="$(python3 -c "$release_images_source" cache-status --source-sha "$expected_sha" --expect "$expected_images" 2>&1)"
  images_status=$?
  set -e
  if [ "$images_status" -ne 0 ]; then
    printf '%s\n' "$images_check"
    echo "deploy_result=blocked"
    echo "reason=prepared_images_mismatch"
    exit 1
  fi
  printf '%s\n' "$images_check"
fi
set +e
predecessor_check="$(
  set -e
  set -a
  . ./.env >/dev/null 2>&1
  set +a
  python3 -c "$release_images_source" check-predecessor --previous-sha "$previous_sha" >/dev/null
  echo "release_predecessor_verified"
)"
predecessor_status=$?
set -e
if [ "$predecessor_status" -ne 0 ] || [ "$predecessor_check" != "release_predecessor_verified" ]; then
  echo "deploy_result=blocked"
  echo "reason=release_predecessor_unverified"
  exit 1
fi
git reset --hard "$expected_sha"
TWOBRAIN_PRODUCTION_RELEASE_GATE=1 \
TWOBRAIN_PRODUCTION_RELEASE_LOCK_HELD=1 \
  bash infra/scripts/cd-remote-runtime.sh "$branch" "$expected_sha" "$previous_sha" "$candidate_id" "$decision_digest" "$full_digest"
SH
)

remote_payload="$(printf '%s' "$remote_script" | base64 | tr -d '\n')"
remote_arguments="$(printf ' %q' "$BRANCH" "$EXPECTED_SHA" "$IMAGE_CANDIDATE_ID" "$IMAGE_DECISION_DIGEST" "$IMAGE_FULL_DIGEST" "$MODE" "$EXPECTED_IMAGES" ${FORWARD_ARGS[@]+"${FORWARD_ARGS[@]}"})"
deploy_run_id="$(date -u +%Y%m%dT%H%M%SZ)-${EXPECTED_SHA:0:12}-$$"
remote_command="cd $(printf '%q' "$REMOTE_PATH") && tmp=\$(mktemp /tmp/twobrain-rec-deploy.XXXXXX) && trap 'rm -f \"\$tmp\"' EXIT && printf '%s' $(printf '%q' "$remote_payload") | base64 -d > \"\$tmp\" && GRAF_DEPLOY_RUN_ID=$deploy_run_id bash \"\$tmp\"$remote_arguments"

set +e
if [[ "$MODE" == "execute" ]]; then
  # The deploy runs detached on the server; a lost connection is reattached.
  # (The working directory is the repository root since the `cd` above.)
  remote_output="$(bash infra/scripts/remote-deploy-session.sh \
    "$REMOTE_HOST" "$REMOTE_PATH" "$deploy_run_id" "$remote_command" 2>&1)"
else
  # These modes are not detached, so a short network gap must not end them:
  # the connection is given up only after five silent minutes, where it used
  # to hang without end.
  remote_output="$(ssh -o ServerAliveInterval=30 -o ServerAliveCountMax=10 "$REMOTE_HOST" "$remote_command" 2>&1)"
fi
remote_status=$?
set -e
printf '%s\n' "$remote_output"

if [[ "$remote_status" -ne 0 ]]; then
  exit "$remote_status"
fi

if [[ "$MODE" == "prepare-images" ]]; then
  if ! grep -Fxq 'prepare_images_result=pass' <<<"$remote_output"; then
    echo "deploy_result=blocked"
    echo "reason=remote_prepare_images_missing"
    exit 1
  fi
  exit 0
fi

if [[ "$MODE" == forward-* ]]; then
  forward_result="${MODE//-/_}_result"
  if ! grep -Fxq "$forward_result=pass" <<<"$remote_output"; then
    echo "$forward_result=blocked"
    echo "reason=remote_${forward_result}_missing"
    exit 1
  fi
  exit 0
fi

if ! printf '%s\n' "$remote_output" | grep -Eq '^deploy_result=(pass|blocked)$'; then
  echo "deploy_result=blocked"
  echo "reason=remote_deploy_result_missing"
  exit 1
fi
