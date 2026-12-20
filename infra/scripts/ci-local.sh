#!/usr/bin/env bash

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

# Frozen Spec Kit extension digests must be independent of Python's runtime
# caches.  Governance imports must not dirty the checkout during a gate.
export PYTHONDONTWRITEBYTECODE=1

usage() {
  echo "usage: $0 --fast|--full|--plan|--focused|--help" >&2
}

classify_path() {
  if [[ "$1" =~ ^changes/(unreleased|releases/v[0-9]{4}\.[0-9]{2}\.[0-9]{2}\.[0-9]+)/F[0-9]+\.yaml$ ]]; then
    echo docs
    return
  fi
  case "$1" in
    specs/012-server-ingest-foundation/contracts/openapi.yaml)
      echo server-contract
      ;;
    apps/server/*)
      echo server
      ;;
    apps/macos/*)
      echo macos
      ;;
    infra/docker-compose.yml|infra/server/*|infra/dev/*|infra/release/*|infra/scripts/*.sh|infra/scripts/*.py|\
    harness/*|tests/governance/*|changes/unreleased/*|\
    docs/deployments/*|\
    scripts/*|.specify/*|.github/workflows/*|.github/actions/*|\
    Dockerfile*|docker-compose*|Makefile|pyproject.toml)
      echo infra
      ;;
    AGENTS.md|.github/pull_request_template.md|docs/agent-guidance/*|\
    infra/scripts/README.md)
      echo governance
      ;;
    CHANGELOG.md|README.md|CONTRIBUTING.md|docs/*|specs/*)
      echo docs
      ;;
    *)
      echo unknown
      ;;
  esac
}

performance_path() {
  case "$1" in
    apps/server/src/twobrain_rec_server/calendar/*|\
    apps/server/src/twobrain_rec_server/api/calendar.py|\
    apps/server/src/twobrain_rec_server/db/models/calendar.py|\
    apps/server/src/twobrain_rec_server/db/migrations/versions/0021_calendar_auto_context_match.py|\
    apps/server/tests/integration/test_calendar_auto_context_match.py)
      return 0
      ;;
    *)
      return 1
      ;;
  esac
}

calendar_performance_test_path() {
  printf '%s\n' 'tests/integration/test_calendar_auto_context_match.py'
}

bounded_server_path() {
  case "$1" in
    apps/server/src/twobrain_rec_server/calendar/*|\
    apps/server/src/twobrain_rec_server/domain/*|\
    apps/server/tests/unit/*)
      return 0
      ;;
    *)
      return 1
      ;;
  esac
}

merge_base_commit() {
  local base_ref="${GRAF_CI_BASE_REF:-origin/master}"
  git -C "$repo_root" rev-parse --verify "$base_ref^{commit}" >/dev/null 2>&1 || return 1
  git -C "$repo_root" merge-base HEAD "$base_ref"
}

changed_files() (
  set -o pipefail
  local merge_base
  merge_base="$(merge_base_commit)" || return 1
  {
    # Status 1 is reserved for an unavailable implicit base, never a partial diff.
    git -C "$repo_root" diff --no-renames --name-only -z "$merge_base" -- || exit 2
    git -C "$repo_root" ls-files --others --exclude-standard -z || exit 2
  } | python3 -c '
import sys
try:
    paths = sorted(set(filter(None, sys.stdin.buffer.read().decode("utf-8").split("\0"))))
except UnicodeError:
    sys.exit(2)
if any(ord(c) < 32 or ord(c) == 127 for path in paths for c in path):
    print("unsupported_changed_path: control characters are not supported", file=sys.stderr)
    sys.exit(2)
if paths:
    print("\n".join(paths))
'
)

behavior_tests() {
  local paths="$1"
  shift
  printf '%s\n' "$paths" | python3 "$repo_root/scripts/ci-behavior-tests.py" "$@"
}

focused_main() {
  local paths=""
  local status
  local args=(--plan)
  [[ "$1" == "--focused" ]] && args=(--run)
  if paths="$(changed_files)"; then
    :
  else
    status=$?
    if [[ "$status" -ne 1 || -n "${GRAF_CI_BASE_REF:-}" ]]; then
      printf 'ci_selection_error=invalid_diff_or_explicit_base\n' >&2
      return 2
    fi
    args+=(--diff-unavailable)
  fi
  behavior_tests "$paths" "${args[@]}"
}

run_step() {
  local name="$1"
  local started_at
  local completed_at
  local duration_seconds
  local status
  shift
  printf '\n==> %s\n' "$name"
  started_at="$(date +%s)"
  if "$@"; then
    status=0
    completed_at="$(date +%s)"
    duration_seconds=$((completed_at - started_at))
    printf 'ci_stage=%s status=pass duration_seconds=%s\n' "$name" "$duration_seconds"
  else
    status=$?
    completed_at="$(date +%s)"
    duration_seconds=$((completed_at - started_at))
    printf 'ci_stage=%s status=fail duration_seconds=%s\n' "$name" "$duration_seconds" >&2
  fi
  return "$status"
}

# `main` runs under `pipefail`.  `pytest --help | grep -q ...` then fails with
# SIGPIPE as soon as grep exits on its first match, which reported an installed
# pytest-xdist as missing and silently kept the governance suite serial on the
# hosted runner.  Capture the help text first so no pipeline is involved.
pytest_supports_xdist() {
  local help_text
  help_text="$(pytest --help 2>/dev/null || true)"
  [[ "$help_text" == *"--numprocesses"* ]]
}

check_active_docs() {
  python3 - "$repo_root" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])
active = [
    root / "AGENTS.md",
    root / ".github/pull_request_template.md",
    root / "docs/agent-guidance/release-and-validation.md",
    root / "docs/agent-guidance/spec-kit-flow.md",
    root / "infra/scripts/README.md",
]
active.extend(path for path in (root / "README.md", root / "CONTRIBUTING.md") if path.is_file())
active.extend(sorted((root / "docs/agent-guidance").rglob("*.md")))
ambiguous = []
for path in dict.fromkeys(active):
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if "infra/scripts/ci-local.sh" in line and not any(mode in line for mode in ("--fast", "--full", "--plan", "--focused")):
            ambiguous.append(f"{path.relative_to(root)}:{number}")
if ambiguous:
    print("ambiguous_ci_commands=" + ",".join(ambiguous), file=sys.stderr)
    raise SystemExit(1)
print("ci_documentation_consistency=pass")
PY
}

run_server_tests() {
  local mode="$1"
  local performance_gate="$2"
  shift 2
  # The full lane must not silently skip the MinIO restore tests: a missing pinned
  # image is a failure there (set GRAF_REQUIRE_MINIO_IMAGES=0 to opt out).
  local require_minio="${GRAF_REQUIRE_MINIO_IMAGES:-0}"
  [[ "$mode" == "full" ]] && require_minio="${GRAF_REQUIRE_MINIO_IMAGES:-1}"
  local fast_targets_str="${GRAF_FAST_UNIT_TARGETS:-}"
  env GRAF_TEST_WORKERS="${GRAF_TEST_WORKERS:-4}" GRAF_PERFORMANCE_GATE="$performance_gate" \
    GRAF_REQUIRE_MINIO_IMAGES="$require_minio" \
    GRAF_FAST_UNIT_TARGETS="$fast_targets_str" \
    bash apps/server/scripts/run_local_postgres_tests.sh "--${mode}" -q "$@"
}

run_changed_server_tests() {
  local performance_gate="$1"
  local changed_test_list="$2"
  local test_files=()
  local path
  while IFS= read -r path; do
    [[ -n "$path" ]] && test_files+=("${path#apps/server/}")
  done <<<"$changed_test_list"
  run_server_tests focused "$performance_gate" --partitioned "${test_files[@]}"
}

check_shell_syntax() {
  local changed_file_list="$1"
  local shell_files=()
  local path
  while IFS= read -r path; do
    [[ "$path" == *.sh && -f "$repo_root/$path" ]] && shell_files+=("$path")
  done < <(
    { git -C "$repo_root" ls-files '*.sh'; printf '%s\n' "$changed_file_list"; } \
      | LC_ALL=C sort -u
  )
  for path in "${shell_files[@]}"; do
    bash -n "$path" || return $?
  done
}

check_diff_whitespace() {
  local changed_file_list="${1:-}"
  local merge_base
  local path
  local status
  if merge_base="$(merge_base_commit)"; then
    git -C "$repo_root" diff --check "$merge_base" -- || return $?
  else
    git -C "$repo_root" diff --check || return $?
  fi
  while IFS= read -r path; do
    [[ -n "$path" && -f "$repo_root/$path" ]] || continue
    if git -C "$repo_root" ls-files --error-unmatch -- "$path" >/dev/null 2>&1; then
      continue
    fi
    git -C "$repo_root" diff --no-index --check -- /dev/null "$path"
    status=$?
    [[ "$status" -le 1 ]] || return "$status"
  done <<<"$changed_file_list"
}

check_final_cleanliness() {
  local status
  status="$(git -C "$repo_root" status --porcelain --untracked-files=all)"
  if [[ "$status" != "$initial_tree_state" ]]; then
    printf 'ci_evidence_status=ambiguous reason=tree_changed_during_run\n' >&2
    evidence_status_override="ambiguous"
    evidence_reason_override="tree_changed_during_run"
    pipeline_result="fail"
    return 2
  fi
}

main() (
  set -uo pipefail
  if [[ "$#" -eq 1 && ( "$1" == "--plan" || "$1" == "--focused" ) ]]; then
    focused_main "$1"
    return $?
  fi
  local requested_sha="${GRAF_CI_REQUESTED_SHA:-}"
  local observed_sha_start=""
  local observed_sha_end=""
  local requested_mode="unselected"
  local effective_mode="unselected"
  local components="none"
  local selection_reason="explicit_full"
  local pipeline_result="fail"
  local pipeline_started
  local pipeline_completed
  local pipeline_duration
  local changed_list=""
  local changed_server_tests=""
  local behavior_args=(--allow-empty)
  local behavior_targets=""
  local has_server=0
  local needs_server_unit=0
  local has_macos=0
  local has_infra=0
  local has_docs=0
  local has_unknown=0
  local has_governance_tests=0
  local coverage="complete"
  local next_gate="unselected"
  local performance_required=0
  local performance_covered_by_changed_tests=0
  local performance_gate="report"
  local run_id=""
  local candidate_id="${GRAF_CI_CANDIDATE_ID:-}"
  local started_at=""
  local skipped_gates=""
  local evidence_status_override=""
  local evidence_reason_override=""
  local dirty_worktree=0
  local worktree_snapshot_start=""
  local evidence_path_override="${GRAF_CI_EVIDENCE_PATH:-}"
  local initial_tree_state=""
  local candidate_file="${GRAF_CI_CANDIDATE_FILE:-}"
  local candidate_source_sha=""
  local candidate_metadata=""
  local path
  local classification
  local performance_proof
  pipeline_started="$(date +%s)"

  finish_ci() {
    local exit_status=$?
    observed_sha_end="$(git rev-parse HEAD 2>/dev/null || true)"
    local evidence_status="${evidence_status_override:-failed}"
    local evidence_reason="${evidence_reason_override:-}"
    if [[ -n "$observed_sha_start" && "$observed_sha_end" != "$observed_sha_start" ]]; then
      printf 'ci_evidence_status=stale requested_sha=%s observed_sha_start=%s observed_sha_end=%s reason=target_changed_during_run\n' "${requested_sha:-$observed_sha_start}" "$observed_sha_start" "$observed_sha_end" >&2
      exit_status=2
      pipeline_result="fail"
      evidence_status="stale"
      evidence_reason="target_changed_during_run"
    elif [[ "$evidence_status_override" == "stale" ]]; then
      exit_status=2
      pipeline_result="fail"
    elif [[ "$exit_status" -eq 130 || "$exit_status" -eq 143 ]]; then
      evidence_status="cancelled"
      evidence_reason="ci_runner_interrupted"
    elif [[ "$exit_status" -eq 0 && "$pipeline_result" == "pass" && -z "$evidence_status_override" ]]; then
      evidence_status="passed"
    else
      evidence_reason="ci_stage_failed"
    fi
    trap - EXIT INT TERM
    pipeline_completed="$(date +%s)"
    pipeline_duration=$((pipeline_completed - pipeline_started))
    local worktree_snapshot_end
    if [[ "$effective_mode" != "help" ]]; then
      worktree_snapshot_end="$(git status --porcelain --untracked-files=all)"
      if [[ "$worktree_snapshot_end" != "$worktree_snapshot_start" ]]; then
        exit_status=2
        pipeline_result="fail"
        evidence_status="ambiguous"
        evidence_reason="worktree_changed_during_run"
      fi
    fi
    if [[ "$requested_mode" == "full" && -n "$candidate_id" && -n "$skipped_gates" \
      && "$pipeline_result" == "pass" ]]; then
      pipeline_result="fail"
      exit_status=1
      evidence_status="failed"
      evidence_reason="full_candidate_skipped_gates"
    fi
    if [[ -n "$observed_sha_start" && "$effective_mode" != "help" ]]; then
      local finished_at
      local evidence_path
      local evidence_args
      finished_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
      # Local CI is always diagnostic, including when it is pointed at a
      # release-candidate file. GitHub Actions release-full is the only
      # authoritative Full CI source, so local runs must never publish the
      # canonical authoritative evidence path.
      evidence_path="${evidence_path_override:-.dev/ci-evidence/${run_id}.json}"
      if [[ "$requested_mode" == "full" && "$(basename "$evidence_path")" == authoritative-*.json ]]; then
        printf 'ci_diagnostic=evidence_path_rewritten reason=local_full_never_authoritative\n' >&2
        evidence_path=".dev/ci-evidence/${run_id}.json"
      fi
      evidence_args=(
        --output "$evidence_path" --run-id "$run_id" --lane "$effective_mode"
        --requested-sha "${requested_sha:-$observed_sha_start}"
        --observed-sha-start "$observed_sha_start" --observed-sha-end "$observed_sha_end"
        --status "$evidence_status" --started-at "$started_at" --finished-at "$finished_at"
        --command "infra/scripts/ci-local.sh --$requested_mode"
        --scope "components=$components;reason=$selection_reason;coverage=$coverage"
        --component-sha "repository=$observed_sha_start"
      )
      if [[ "$requested_mode" == "full" ]]; then
        evidence_args+=(
          --component-sha "backend=$observed_sha_start"
          --component-sha "frontend=$observed_sha_start"
          --component-sha "worker=$observed_sha_start"
          --component-sha "macos_app=$observed_sha_start"
        )
      fi
      if [[ "$dirty_worktree" -eq 1 ]]; then
        evidence_args[${#evidence_args[@]}-2]="--scope"
        evidence_args[${#evidence_args[@]}-1]="components=$components;reason=$selection_reason;coverage=$coverage;dirty_worktree=1"
      fi
      # Bind evidence to bytes produced by the run when available. The source
      # revision digest remains a lightweight identity anchor; build outputs
      # provide the artifact-level provenance required for release decisions.
      [[ -f "$repo_root/CHANGELOG.md" ]] && evidence_args+=(--artifact "changelog=$repo_root/CHANGELOG.md")
      # Feature 269: bind macOS evidence to the compiled products instead of the
      # whole cache-like .build tree; intermediates and local installer caches
      # are not CI products and made every run re-read gigabytes. Only products
      # the package actually builds are listed: the .build tree persists between
      # runs, so a leftover from an older checkout must not become evidence.
      for entry in \
        "macos-product-two-brain-rec-app:TwoBrainRecApp" \
        "macos-product-contract-validation:ContractValidation" \
        "macos-tests:TwoBrainRecMacOSPackageTests.xctest"; do
        artifact_name="${entry%%:*}"
        artifact_path="$repo_root/apps/macos/.build/debug/${entry#*:}"
        [[ -e "$artifact_path" ]] && evidence_args+=(--artifact "$artifact_name=$artifact_path")
      done
      [[ -n "$evidence_reason" ]] && evidence_args+=(--reason "$evidence_reason")
      [[ -n "$candidate_id" ]] && evidence_args+=(--candidate-id "$candidate_id")
      while IFS= read -r skipped; do
        [[ -n "$skipped" ]] && evidence_args+=(--skipped-gate "$skipped")
      done <<< "$skipped_gates"
      if python3 scripts/emit-ci-evidence.py "${evidence_args[@]}" >/dev/null; then
        printf 'ci_evidence_path=%s run_id=%s status=%s\n' "$evidence_path" "$run_id" "$evidence_status"
      else
        printf 'ci_evidence_status=failed reason=evidence_write_failed\n' >&2
        [[ "$exit_status" -eq 0 ]] && exit_status=1
      fi
    fi
    if [[ "$exit_status" -eq 0 && "$pipeline_result" == "pass" ]]; then
      if [[ "$requested_mode" == "full" ]]; then
        # The local full lane is a broad diagnostic only. The GitHub
        # release-full workflow is the sole release-authorizing gate.
        next_gate="full_diagnostic_only"
      fi
      printf '\nci_local_result=pass mode=%s requested_mode=%s duration_seconds=%s next_gate=%s\n' \
        "$effective_mode" "$requested_mode" "$pipeline_duration" "$next_gate"
    else
      [[ "$requested_mode" == "full" ]] && next_gate="full_failed"
      printf '\nci_local_result=fail mode=%s requested_mode=%s duration_seconds=%s next_gate=%s\n' \
        "$effective_mode" "$requested_mode" "$pipeline_duration" "$next_gate" >&2
    fi
    exit "$exit_status"
  }
  trap finish_ci EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM

  if [[ "$#" -ne 1 ]]; then
    usage
    return 2
  fi
  case "$1" in
    --fast)
      requested_mode="fast"
      effective_mode="fast"
      ;;
    --full)
      requested_mode="full"
      effective_mode="full"
      ;;
    --help|-h)
      requested_mode="help"
      effective_mode="help"
      usage
      pipeline_result="pass"
      return 0
      ;;
    *)
      usage
      return 2
      ;;
  esac

  cd "$repo_root" || return 1
  observed_sha_start="$(git rev-parse HEAD)"
  initial_tree_state="$(git status --porcelain --untracked-files=all)"
  worktree_snapshot_start="$initial_tree_state"
  started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  run_nonce="$(python3 -c 'import secrets; print(secrets.token_hex(6))')"
  run_id="ci-${requested_mode}-${observed_sha_start:0:12}-${run_nonce}"
  if [[ "$requested_mode" == "full" && -n "$candidate_id" && -z "$candidate_file" ]]; then
    printf 'ci_evidence_status=ambiguous reason=candidate_file_required\n' >&2
    evidence_status_override="ambiguous"
    evidence_reason_override="candidate_file_required"
    pipeline_result="fail"
    return 2
  fi
  if [[ -n "$candidate_file" ]]; then
    if [[ ! -f "$candidate_file" ]]; then
      printf 'ci_evidence_status=ambiguous reason=candidate_file_missing\n' >&2
      evidence_status_override="ambiguous"
      evidence_reason_override="candidate_file_missing"
      pipeline_result="fail"
      return 2
    fi
candidate_metadata="$(python3 - "$candidate_file" <<'PY'
import json
import re
import sys
try:
    value = json.loads(open(sys.argv[1], encoding="utf-8").read())
except (OSError, UnicodeError, json.JSONDecodeError):
    raise SystemExit(1)
if not isinstance(value, dict):
    raise SystemExit(1)
candidate_id = value.get("candidate_id")
source_sha = value.get("source_sha")
if not isinstance(candidate_id, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,160}", candidate_id):
    raise SystemExit(1)
if not isinstance(source_sha, str) or len(source_sha) != 40 or any(char not in "0123456789abcdefABCDEF" for char in source_sha):
    raise SystemExit(1)
print(candidate_id)
print(source_sha.lower())
PY
    )" || {
      printf 'ci_evidence_status=ambiguous reason=candidate_file_invalid\n' >&2
      evidence_status_override="ambiguous"
      evidence_reason_override="candidate_file_invalid"
      pipeline_result="fail"
      return 2
    }
    candidate_id="${candidate_metadata%%$'\n'*}"
    candidate_source_sha="${candidate_metadata#*$'\n'}"
    if [[ -n "${GRAF_CI_CANDIDATE_ID:-}" && "$candidate_id" != "$GRAF_CI_CANDIDATE_ID" ]]; then
      printf 'ci_evidence_status=ambiguous reason=candidate_id_mismatch\n' >&2
      evidence_status_override="ambiguous"
      evidence_reason_override="candidate_id_mismatch"
      pipeline_result="fail"
      return 2
    fi
    if [[ -z "$requested_sha" ]]; then
      requested_sha="$candidate_source_sha"
    elif [[ "${requested_sha,,}" != "${candidate_source_sha,,}" ]]; then
      printf 'ci_evidence_status=stale requested_sha=%s candidate_source_sha=%s reason=candidate_source_sha_mismatch\n' "$requested_sha" "$candidate_source_sha" >&2
      evidence_status_override="stale"
      evidence_reason_override="candidate_source_sha_mismatch"
      pipeline_result="fail"
      return 2
    fi
    if [[ "${candidate_source_sha,,}" != "${observed_sha_start,,}" ]]; then
      printf 'ci_evidence_status=stale candidate_source_sha=%s observed_sha_start=%s reason=candidate_source_sha_mismatch\n' "$candidate_source_sha" "$observed_sha_start" >&2
      evidence_status_override="stale"
      evidence_reason_override="candidate_source_sha_mismatch"
      pipeline_result="fail"
      return 2
    fi
  fi
  if [[ -n "$requested_sha" && "${requested_sha,,}" != "${observed_sha_start,,}" ]]; then
    printf 'ci_evidence_status=stale requested_sha=%s observed_sha_start=%s reason=target_changed\n' "$requested_sha" "$observed_sha_start" >&2
    pipeline_result="fail"
    evidence_status_override="stale"
    evidence_reason_override="target_changed"
    return 2
  fi
  # Do not leak this invocation's candidate controls into nested contract
  # tests; those tests must be able to exercise their own stale-SHA cases.
  unset GRAF_CI_REQUESTED_SHA GRAF_CI_CANDIDATE_FILE GRAF_CI_CANDIDATE_ID
  if [[ -n "$initial_tree_state" ]]; then
    if [[ "${GRAF_CI_ALLOW_DIRTY:-}" == "1" ]]; then
      printf 'ci_evidence_status=ambiguous requested_sha=%s observed_sha_start=%s reason=dirty_worktree_opt_in\n' \
        "${requested_sha:-$observed_sha_start}" "$observed_sha_start" >&2
      dirty_worktree=1
      evidence_status_override="ambiguous"
      evidence_reason_override="dirty_worktree"
    elif [[ "$requested_mode" == "full" && -n "$candidate_id" && -n "$initial_tree_state" ]]; then
      printf 'ci_evidence_status=ambiguous reason=dirty_worktree_before_run\n' >&2
      evidence_status_override="ambiguous"
      evidence_reason_override="dirty_worktree_before_run"
      pipeline_result="fail"
      return 2
    elif [[ "$requested_mode" == "full" && -z "$candidate_id" ]]; then
      printf 'ci_diagnostic=dirty_worktree reason=release_candidate_required_for_clean_gate\n' >&2
    else
      printf 'ci_evidence_status=ambiguous requested_sha=%s observed_sha_start=%s reason=dirty_worktree\n' \
        "${requested_sha:-$observed_sha_start}" "$observed_sha_start" >&2
      evidence_status_override="ambiguous"
      evidence_reason_override="dirty_worktree"
      pipeline_result="fail"
      return 2
    fi
  fi
  unset GRAF_CI_ALLOW_DIRTY GRAF_CI_EVIDENCE_PATH
  performance_proof="$(calendar_performance_test_path)" || return 1

  local diff_status=0
  changed_list="$(changed_files)" || diff_status=$?
  if [[ "$diff_status" -ne 0 ]]; then
    if [[ "$diff_status" -ne 1 || -n "${GRAF_CI_BASE_REF:-}" ]]; then
      printf 'ci_selection_error=invalid_diff_or_explicit_base\n' >&2
      return 2
    fi
    if [[ "$requested_mode" == "full" ]]; then
      performance_required=1
    else
      has_unknown=1
      coverage="partial"
      selection_reason="diff_unavailable"
      printf 'ci_fast_coverage reason=%s\n' "$selection_reason"
    fi
  elif [[ -n "$changed_list" ]]; then
    while IFS= read -r path; do
      [[ -z "$path" ]] && continue
      [[ "$path" == tests/governance/* ]] && has_governance_tests=1
      if performance_path "$path"; then
        performance_required=1
        if [[ "$requested_mode" == "fast" ]]; then
          has_server=1
          selection_reason="performance_path_requires_focused_proof"
          printf 'ci_fast_coverage reason=%s path=%s\n' "$selection_reason" "$path"
        fi
      fi
      if [[ "$requested_mode" == "full" ]]; then
        continue
      fi
      classification="$(classify_path "$path")"
      case "$classification" in
        server-contract)
          # Run the existing mapped proof, not the unit/browser suites for an unrelated code change.
          has_server=1
          coverage="partial"
          selection_reason="api_contract_requires_drift_proof"
          ;;
        server)
          has_server=1
          if ! bounded_server_path "$path"; then
            coverage="partial"
            selection_reason="high_risk_or_shared_path"
            printf 'ci_fast_coverage reason=%s path=%s\n' "$selection_reason" "$path"
          fi
          case "$path" in
            apps/server/tests/contract/*.py|apps/server/tests/integration/*.py|apps/server/tests/unit/*.py)
              if [[ -f "$repo_root/$path" ]]; then
                changed_server_tests="${changed_server_tests}${changed_server_tests:+$'\n'}${path}"
                [[ "$path" == "apps/server/tests/integration/test_calendar_auto_context_match.py" ]] \
                  && performance_covered_by_changed_tests=1
              else
                needs_server_unit=1
                selection_reason="removed_server_test_path"
                printf 'ci_fast_coverage reason=%s path=%s\n' "$selection_reason" "$path"
              fi
              ;;
            apps/server/src/twobrain_rec_server/cabinet/templates/*|\
            apps/server/src/twobrain_rec_server/public/static/*|\
            apps/server/src/twobrain_rec_server/public/templates/*)
              # Covered by related behavior tests without running all 4,600+ unit tests.
              ;;
            *) needs_server_unit=1 ;;
          esac
          ;;
        macos)
          has_macos=1
          coverage="partial"
          selection_reason="high_risk_or_shared_path"
          printf 'ci_fast_coverage reason=%s path=%s\n' "$selection_reason" "$path"
          ;;
        infra)
          has_infra=1
          coverage="partial"
          selection_reason="high_risk_or_shared_path"
          printf 'ci_fast_coverage reason=%s path=%s\n' "$selection_reason" "$path"
          ;;
        governance)
          has_docs=1
          coverage="partial"
          selection_reason="high_risk_or_shared_path"
          printf 'ci_fast_coverage reason=%s path=%s\n' "$selection_reason" "$path"
          ;;
        docs) has_docs=1 ;;
        unknown)
          has_unknown=1
          coverage="partial"
          selection_reason="unknown_path"
          printf 'ci_fast_coverage reason=%s path=%s\n' "$selection_reason" "$path"
          ;;
      esac
    done <<<"$changed_list"
  else
    if [[ "$requested_mode" == "fast" ]]; then
      has_docs=1
      selection_reason="no_changes"
    else
      performance_required=1
      selection_reason="synchronized_full_requires_performance"
    fi
  fi

  case "${GRAF_PERFORMANCE_GATE:-auto}" in
    auto) ;;
    required)
      performance_required=1
      if [[ "$requested_mode" == "fast" ]]; then
        has_server=1
        selection_reason="explicit_performance_requires_focused_proof"
        printf 'ci_fast_coverage reason=%s\n' "$selection_reason"
      fi
      ;;
    report) ;;
    *)
      echo "GRAF_PERFORMANCE_GATE must be auto, report or required." >&2
      return 2
      ;;
  esac

  if [[ "$requested_mode" == "fast" && "$performance_required" -eq 1 && \
        "$performance_covered_by_changed_tests" -eq 0 && \
        ! -f "$repo_root/apps/server/$performance_proof" ]]; then
    coverage="partial"
    selection_reason="performance_proof_unavailable"
    printf 'ci_fast_coverage reason=%s path=%s\n' "$selection_reason" "$performance_proof"
  fi

  if [[ "$requested_mode" == "full" ]]; then
    effective_mode="full"
    components="full"
    next_gate="full_in_progress"
  else
    effective_mode="fast"
    [[ "$coverage" == "complete" ]] && coverage="bounded"
    next_gate="full_before_release"
    if [[ -z "$changed_list" && "$selection_reason" != "diff_unavailable" ]]; then
      has_docs=1
    fi
    [[ "$selection_reason" == "explicit_full" ]] && selection_reason="component_diff"
    [[ "$has_server" -eq 1 ]] && components="server"
    if [[ "$has_macos" -eq 1 ]]; then
      [[ "$components" == "none" ]] && components="macos" || components="$components,macos"
    fi
    if [[ "$has_infra" -eq 1 ]]; then
      [[ "$components" == "none" ]] && components="infra" || components="$components,infra"
    fi
    if [[ "$has_docs" -eq 1 ]]; then
      [[ "$components" == "none" ]] && components="docs" || components="$components,docs"
    fi
    if [[ "$has_unknown" -eq 1 ]]; then
      [[ "$components" == "none" ]] && components="unknown" || components="$components,unknown"
    fi
  fi

  [[ "$performance_required" -eq 1 ]] && performance_gate="required"

  if [[ "$effective_mode" == "fast" && "$has_server" -eq 1 ]]; then
    [[ "$needs_server_unit" -eq 1 ]] && behavior_args+=(--covered tests/unit)
    behavior_targets="$(behavior_tests "$changed_list" --targets "${behavior_args[@]}")" || return $?
    # The behavior stage runs this whole file with its required timing gate.
    if [[ $'\n'"$behavior_targets"$'\n' == *$'\n'"$performance_proof"$'\n'* ]]; then
      performance_covered_by_changed_tests=1
    fi
    # Whole behavior files execute in the added stage, not again in changed tests.
    local remaining_tests=""
    while IFS= read -r path; do
      [[ -n "$path" ]] || continue
      if [[ "$has_infra" -eq 1 ]]; then
        case "$path" in
          apps/server/tests/contract/test_ci_cd_contract.py|apps/server/tests/contract/test_local_postgres_test_runner.py)
            continue ;; # The mandatory CI contracts stage owns these whole files.
        esac
      fi
      if [[ $'\n'"$behavior_targets"$'\n' != *$'\n'"${path#apps/server/}"$'\n'* ]]; then
        remaining_tests="${remaining_tests}${remaining_tests:+$'\n'}${path}"
      fi
    done <<<"$changed_server_tests"
    changed_server_tests="$remaining_tests"
  fi

  printf 'ci_lane requested=%s effective=%s components=%s reason=%s performance_gate=%s coverage=%s next_gate=%s\n' \
    "$requested_mode" "$effective_mode" "$components" "$selection_reason" "$performance_gate" \
    "$coverage" "$next_gate"

  process_preflight=(python3 scripts/check-development-process.py)
  if [[ -n "${GRAF_PR_BODY_FILE:-}" ]]; then
    process_preflight+=(--pr-body "$GRAF_PR_BODY_FILE" --pr-title "${GRAF_PR_TITLE:-}")
  fi
  run_step "Development process preflight" "${process_preflight[@]}" || return $?
  run_step "Spec Kit governance" python3 scripts/check_spec_kit_governance.py || return $?

  if [[ "$effective_mode" == "full" || "$has_server" -eq 1 ]]; then
    run_step "server lint" bash -c "cd apps/server && PYTHONPATH=src uv run --extra dev ruff check ." || return $?
    run_step "python compile" python3 -m compileall -q apps/server/src apps/server/tests apps/server/scripts || return $?
  fi

  if [[ "$effective_mode" == "full" || "$has_governance_tests" -eq 1 || "$has_infra" -eq 1 ]]; then
    if [[ "$effective_mode" == "full" || "${GRAF_SKIP_GOVERNANCE_TESTS:-}" != "1" ]]; then
      # The suite spawns subprocesses per case; xdist keeps the required gate
      # bounded.  A local environment without xdist still runs the same suite
      # serially instead of failing the lane.
      governance_pytest=(pytest -q)
      if pytest_supports_xdist; then
        governance_pytest+=(-n 4)
      else
        printf 'governance_tests_parallel=serial reason=pytest-xdist_unavailable\n'
        # The hosted toolchain pins xdist, so serial execution there means the pin
        # drifted; make that visible in the run summary instead of passing silently.
        if [[ "${GITHUB_ACTIONS:-}" == true ]]; then
          printf '::warning title=governance tests run serially::pytest-xdist is not available on this hosted runner\n'
        fi
      fi
      run_step "governance tests" "${governance_pytest[@]}" tests/governance || return $?
    else
      printf 'governance_tests=delegated_to_workflow_matrix\n'
    fi
    run_step "portable harness self-test" env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=harness/src \
      python3 -c 'from dev_harness.validators import self_test; raise SystemExit(self_test())' || return $?
  fi

  if [[ "$effective_mode" == "full" ]]; then
    # Local full CI is a broad diagnostic. The GitHub release-full workflow is
    # the authoritative release gate. Check every tracked shell script
    # regardless of path classification, including macOS helpers.
    run_step "shell syntax" check_shell_syntax "$changed_list" || return $?
    run_step "macOS legacy audio architecture guard" sh apps/macos/Scripts/validate-no-legacy-audio-driver.sh || return $?
    if [[ "$(uname -s)" == "Darwin" ]]; then
      run_step "macOS Swift build" swift build --package-path apps/macos || return $?
      run_step "macOS Swift tests" bash apps/macos/Scripts/run-swift-tests.sh || return $?
      run_step "macOS contract validation" swift run --package-path apps/macos ContractValidation || return $?
    else
      printf '\n==> macOS Swift validation skipped (requires Darwin)\n'
      skipped_gates="${skipped_gates}${skipped_gates:+$'\n'}macOS Swift validation (requires Darwin)"
    fi
    run_step "server tests" run_server_tests full "$performance_gate" || return $?
    run_step "rls hardening validation boundary" bash -c "cd apps/server && PYTHONPATH=src uv run python scripts/verify_rls_hardening.py" || return $?
    run_step "production compose config" bash -c 'docker compose -f infra/docker-compose.yml config >/dev/null' || return $?
    run_step "deployment evidence scan" infra/scripts/scan-deployment-evidence.sh docs/deployments/2brain-rec || return $?
    run_step "active CI documentation consistency" check_active_docs || return $?
  else
    if [[ "$has_macos" -eq 1 ]]; then
      run_step "macOS legacy audio architecture guard" sh apps/macos/Scripts/validate-no-legacy-audio-driver.sh || return $?
      if [[ "$(uname -s)" == "Darwin" ]]; then
        run_step "macOS Swift build" swift build --package-path apps/macos || return $?
        run_step "macOS Swift tests" bash apps/macos/Scripts/run-swift-tests.sh || return $?
        run_step "macOS contract validation" swift run --package-path apps/macos ContractValidation || return $?
      else
        printf '\n==> macOS Swift validation skipped (requires Darwin)\n'
        skipped_gates="${skipped_gates}${skipped_gates:+$'\n'}macOS Swift validation (requires Darwin)"
      fi
    fi
    if [[ "$has_server" -eq 1 ]]; then
      if [[ -n "$behavior_targets" ]]; then
        run_step "related behavior tests" behavior_tests "$changed_list" --run "${behavior_args[@]}" || return $?
      fi
      if [[ "$needs_server_unit" -eq 1 ]]; then
        local fast_unit_targets=()
        local fast_targets_str=""
        local target_path
        if [[ "$has_unknown" -eq 0 && "$has_infra" -eq 0 && -f "$repo_root/scripts/ci_fast_unit_scope.py" ]]; then
          while IFS= read -r target_path; do
            [[ -n "$target_path" ]] && fast_unit_targets+=("$target_path")
          done < <(printf '%s\n' "$changed_list" | python3 "$repo_root/scripts/ci_fast_unit_scope.py" --root "$repo_root")
        fi
        if (( ${#fast_unit_targets[@]} > 0 )); then
          fast_targets_str="${fast_unit_targets[*]}"
        fi
        GRAF_FAST_UNIT_TARGETS="$fast_targets_str" run_step "server tests" run_server_tests fast report || return $?
      fi
      if [[ -n "$changed_server_tests" ]]; then
        run_step "changed server tests" run_changed_server_tests "$performance_gate" \
          "$changed_server_tests" || return $?
      fi
      if [[ "$performance_required" -eq 1 && "$performance_covered_by_changed_tests" -eq 0 && \
            -f "$repo_root/apps/server/$performance_proof" ]]; then
        run_step "calendar performance proof" run_server_tests focused required \
          "$performance_proof" -m serial_performance || return $?
      fi
    fi
    if [[ "$has_infra" -eq 1 || "$has_macos" -eq 1 ]]; then
      run_step "shell syntax" check_shell_syntax "$changed_list" || return $?
    fi
    if [[ "$has_infra" -eq 1 ]]; then
      run_step "CI contracts" bash -c "cd apps/server && PYTHONPATH=src uv run --extra dev pytest -v --durations=15 -n 4 \
        tests/contract/test_ci_cd_contract.py \
        tests/contract/test_local_postgres_test_runner.py" || return $?
      run_step "production compose config" bash -c \
        'docker compose -f infra/docker-compose.yml config >/dev/null' || return $?
      run_step "deployment evidence scan" \
        infra/scripts/scan-deployment-evidence.sh docs/deployments/2brain-rec || return $?
    fi
    run_step "diff whitespace check" check_diff_whitespace "$changed_list" || return $?
    run_step "active CI documentation consistency" check_active_docs || return $?
  fi

  # All tests, builds and artifact-producing stages have completed.  Evidence
  # must never claim success if any tracked or non-ignored file appeared after
  # the initial clean-worktree gate.
  run_step "final cleanliness" check_final_cleanliness || return $?
  pipeline_result="pass"
  return 0
)

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  main "$@"
fi
