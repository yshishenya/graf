#!/usr/bin/env bash
# One command for a product release.
#
# The release was a dozen hand-typed steps, and each one had its own argument
# format that was easy to get wrong (synthetic merge SHA, per-pull-request
# receipts, the attested train file, the canonical evidence path).  This script
# runs the whole documented sequence and derives every argument from the
# repository itself, so the operator only decides two things: whether the
# release-preparation pull request may be merged, and whether production may be
# deployed.  Everything else is measured, printed and stopped on failure.

set -euo pipefail

usage() {
  cat <<'EOF'
usage: scripts/release.sh <YYYY.MM.DD.N> [options]

  --operator <name>   release operator identity (default: git config user.name)
  --merge             merge the release-preparation pull request after checks pass
  --deploy            deploy to production after a clean dry run
  --no-app            skip building and attaching the macOS app update
  --from <step>       resume at a step: prep, train, ci, decide, deploy, publish
  prepare             prepare the ready candidate and stop before any deploy
                      (equivalent to --stop-after decide)
  --stop-after <step> stop once this step is done and preserve resumable state
  --skip-ready-snapshot deploy without the ready-candidate snapshot (emergency only)
  --skip-image-prepare prepare without building the server images ahead of the deploy
                      (emergency only; the deploy then builds them itself)

The macOS app update is built in the background while the release train runs
and is attached to the release before it becomes public; --no-app skips it.

Only confirmed hosted-runner failures retry failed jobs of the same CI run (at most twice).
Driver events: .dev/release/driver-<version>.log; step and CI timings:
.dev/release/release-timing-<version>.json. External command output stays in the terminal.

Steps: prep, train, ci, decide, deploy, publish.
Without --merge the script stops after the release-preparation pull request is
verified and prints the command to continue.  Without --deploy it stops after the
mandatory dry run of the production deploy.
EOF
}

version=""
operator="${GRAF_RELEASE_OPERATOR:-$(git config user.name || true)}"
merge=false
deploy=false
with_app=true
resume_step=""
stop_after=""
skip_ready_state=false
skip_image_prepare=false

prepare_mode=false
if [[ "${1:-}" == "prepare" ]]; then
  # One explicit word for the first half of the release: everything up to the
  # go decision and the ready-candidate record, and nothing on production.
  prepare_mode=true
  shift
  [[ "${1:-}" =~ ^[0-9]{4}\.[0-9]{2}\.[0-9]{2}\.[0-9]+$ ]] \
    || { printf 'release: prepare needs a version like YYYY.MM.DD.N\n' >&2; exit 2; }
fi

while [[ $# -gt 0 ]]; do
  case "$1" in
    --help|-h) usage; exit 0 ;;
    --operator) operator="${2:-}"; shift 2 ;;
    --merge) merge=true; shift ;;
    --deploy) deploy=true; shift ;;
    --no-app) with_app=false; shift ;;
    --from) resume_step="${2:-}"; shift 2 ;;
    --stop-after) stop_after="${2:-}"; shift 2 ;;
    --skip-ready-snapshot) skip_ready_state=true; shift ;;
    --skip-image-prepare) skip_image_prepare=true; shift ;;
    -*) printf 'release: unknown option %s\n' "$1" >&2; usage >&2; exit 2 ;;
    *) version="$1"; shift ;;
  esac
done

if [[ "$prepare_mode" == true ]]; then
  [[ -z "$stop_after" ]] || { printf 'release: prepare does not combine with --stop-after\n' >&2; exit 2; }
  [[ "$deploy" != true ]] || { printf 'release: prepare cannot deploy\n' >&2; exit 2; }
  stop_after=decide
fi

[[ "$version" =~ ^[0-9]{4}\.[0-9]{2}\.[0-9]{2}\.[0-9]+$ ]] \
  || { printf 'release: version must look like YYYY.MM.DD.N, got %s\n' "${version:-<empty>}" >&2; exit 2; }
[[ -n "$operator" ]] || { printf 'release: set --operator or GRAF_RELEASE_OPERATOR\n' >&2; exit 2; }

root="$(git rev-parse --show-toplevel)"
cd "$root"
tag="v${version}"
release_published=false
release_was_public_before_run=false
release_tag_owned_by_run=false
release_publication_started=false
release_stop_requested=false
# A deploy that started production actions and did not report pass leaves no
# signed draft behind: the next attempt prepares a fresh one.
deploy_execute_started=false
deploy_execute_passed=false
candidate_file=""

# Only driver-owned events enter the journal. Do not tee arbitrary tool output:
# build and deploy failures may include private paths, settings or signed URLs.
timing_invocation="$(date -u +%s)-$$"
timing_enabled=true
release_completed=false
record_timing() {
  [[ "$timing_enabled" == true ]] || return 0
  if ! python3 scripts/release_timing.py "$version" "$timing_invocation" "$@" 2>/dev/null; then
    timing_enabled=false
    printf 'release: не удалось записать журнал или время шагов; выпуск продолжается без записи\n' >&2
  fi
}

# Only the parser's typed facts reach the journal; the deployment log itself is
# command output and never stored. Measurement failure must not change the
# deployment result, so every write here is optional.
record_deploy_measurements() {
  local log="$1" line
  [[ -f "$log" ]] || return 0
  while IFS= read -r line; do
    case "$line" in
      deploy_source=build|deploy_source=cache)
        record_timing deploy-source "${line#deploy_source=}" || true ;;
      deploy_step=*)
        # The parser guarantees "<allowed_name> <integer_seconds>".
        record_timing deploy-step ${line#deploy_step=} || true ;;
    esac
  done < <(python3 scripts/release_deploy_measurements.py "$log" 2>/dev/null || true)
}

cleanup_unpublished_release() {
  local status=$? outcome=failed
  if [[ "${timing_enabled:-false}" == true ]]; then
    if [[ "$status" == 0 ]]; then
      if [[ "$release_completed" == true ]]; then outcome=pass; else outcome=stopped; fi
    fi
    record_timing finish "$status" "$outcome"
  fi
  if [[ -n "${app_sign_pid:-}" ]]; then
    kill "$app_sign_pid" >/dev/null 2>&1 || true
    wait "$app_sign_pid" >/dev/null 2>&1 || true
    app_sign_pid=""
  fi
  if [[ -n "${app_build_pid:-}" ]]; then
    kill "$app_build_pid" >/dev/null 2>&1 || true
    wait "$app_build_pid" >/dev/null 2>&1 || true
    app_build_pid=""
  fi
  [[ -n "${app_build_log:-}" ]] && rm -f "$app_build_log" || true
  [[ -n "${app_sign_log:-}" ]] && rm -f "$app_sign_log" || true
  [[ -n "${release_notes_file:-}" ]] && rm -f "$release_notes_file" || true
  delete_draft_after_failed_deploy "$status"
  [[ "$release_published" == "true" || "$release_was_public_before_run" == "true" || "$release_publication_started" == "true" || "$release_stop_requested" == "true" ]] && return "$status"
  abandon_unpublished_candidate
  [[ "$release_tag_owned_by_run" == "true" ]] || return "$status"
  # The tag is created early so the app update can be signed and uploaded next
  # to the release train instead of after the deploy.  A release that fails
  # before it becomes public must not leave that tag behind: an unpublished tag
  # is visible to everyone and would have to be removed by hand.
  if git ls-remote --tags origin "refs/tags/$tag" 2>/dev/null | grep -q .; then
    printf 'release_cleanup=deleting_unpublished_tag tag=%s\n' "$tag" >&2
    git push origin ":refs/tags/$tag" >/dev/null 2>&1 || true
    git tag -d "$tag" >/dev/null 2>&1 || true
  fi
  return "$status"
}

# F302/T007: preparation signs the app update into the draft release.  When the
# production deploy then fails, that signed draft must not survive: it would be
# published by a later run against a deploy that never passed.  Only a draft is
# deleted, never a public release, and the tag stays (gh keeps it by default);
# a refusal before production actions keeps the draft.
delete_draft_after_failed_deploy() {
  local status="$1"
  [[ "$status" != 0 && "$deploy_execute_started" == true && "$deploy_execute_passed" != true ]] || return 0
  [[ "$release_published" != true && "$release_publication_started" != true \
     && "$release_was_public_before_run" != true ]] || return 0
  [[ "$(gh release view "$tag" --json isDraft --jq .isDraft 2>/dev/null || true)" == "true" ]] || return 0
  printf 'release_cleanup=deleting_draft tag=%s reason=deploy_failed\n' "$tag" >&2
  gh release delete "$tag" --yes >/dev/null 2>&1 \
    || printf 'release_cleanup=draft_delete_failed tag=%s\n' "$tag" >&2
}

# A frozen candidate is an immutable record and is never rewritten.  Preparing
# a release refuses to start while a frozen candidate still targets the current
# tree, which is correct while a release is running but blocks the retry after a
# failure.  Record the abandonment as a separate file next to the candidate so
# the retry can proceed without touching the frozen record or its identity
# digest.
abandon_unpublished_candidate() {
  [[ -n "$candidate_file" && -f "$candidate_file" ]] || return 0
  python3 - "$candidate_file" "$tag" <<'PY' || true
import datetime as dt
import json
import pathlib
import sys

path = pathlib.Path(sys.argv[1])
tag = sys.argv[2]
try:
    candidate = json.loads(path.read_text(encoding="utf-8"))
except (OSError, UnicodeError, json.JSONDecodeError):
    raise SystemExit(0)
if candidate.get("status") != "frozen":
    raise SystemExit(0)
record = path.with_name("." + path.name + ".abandoned.json")
if record.exists():
    raise SystemExit(0)
identity = path.with_name("." + path.name + ".identity.json")
record.write_text(
    json.dumps(
        {
            "candidate_id": candidate.get("candidate_id"),
            "candidate_path": str(path.resolve()),
            "candidate_digest": identity.read_text(encoding="utf-8").strip()
            if identity.exists()
            else None,
            "release_tag": tag,
            "reason": f"выпуск {tag} не дошёл до публикации; кандидат оставлен без выпуска",
            "abandoned_at": dt.datetime.now(dt.timezone.utc)
            .replace(microsecond=0)
            .isoformat()
            .replace("+00:00", "Z"),
        },
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    )
    + "\n",
    encoding="utf-8",
)
print(
    f"release_cleanup=abandoned_candidate candidate={path.name} record={record.name}",
    file=sys.stderr,
)
PY
}
trap cleanup_unpublished_release EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
record_timing start

step_index=0
step_started=0
step() {
  step_index=$((step_index + 1))
  printf '\n=== [%s] %s\n' "$step_index" "$1"
  step_started="$(date -u +%s)"
  printf 'release_step=%s started_at=%s\n' "$1" "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  record_timing step-start "${1%%:*}"
}
step_done() {
  local finished elapsed
  finished="$(date -u +%s)"
  elapsed=$((finished - step_started))
  printf 'release_step=%s duration_seconds=%s status=done\n' "$1" "$elapsed"
  total_elapsed=$((total_elapsed + elapsed))
  record_timing step-done "$1"
}
# The three checks that branch protection requires, as "name=STATE" pairs.  An
# empty result means the check runs do not exist yet.
read_required_checks() {
  gh pr checks "$1" --json name,state \
    --jq '[.[]|select(.name=="governance-fast" or .name=="macos-pr" or .name=="pr-metadata")|"\(.name)=\(.state)"]|join(" ")' \
    2>/dev/null || true
}
# The previous release base comes from published GitHub Releases rather than
# from tags.  A stray or future-dated tag would otherwise move the release base
# and make the release compare itself against the wrong history.
latest_published_tag() {
  gh release list --limit 100 --json tagName,isDraft,isPrerelease,publishedAt \
    --jq '[.[]|select(.isDraft==false and .isPrerelease==false and .publishedAt!=null and .tagName!="")]|max_by(.publishedAt)|.tagName' \
    2>/dev/null || true
}
# The release candidate takes numeric feature IDs, while the changelog marker
# spells them as F271.  Convert one into the other so the operator never has to
# retype the list.
numeric_feature_ids() {
  # Canonical feature IDs are three-digit, zero-padded strings: labels are
  # `feature:099`, directories are `specs/099-*`, and release-candidate.sh
  # rejects anything shorter. Normalize here so a marker written as
  # "F99 F297" still yields "099,297".
  python3 -c '
import re, sys
ids = [f"{int(value):03d}" for value in re.findall(r"[0-9]{1,4}", sys.argv[1])]
print(",".join(dict.fromkeys(ids)))
' "$1"
}
total_elapsed=0
started_all="$(date -u +%s)"

step_order=(prep train ci decide deploy publish)
step_index_of() {
  local name="$1" index=0
  for candidate in "${step_order[@]}"; do
    [[ "$candidate" == "$name" ]] && { printf '%s' "$index"; return 0; }
    index=$((index + 1))
  done
  return 1
}
should_run() {
  # Resume support: --from skips earlier steps, --stop-after stops later ones.
  local name="$1" index
  index="$(step_index_of "$name")" || return 0
  if [[ -n "$resume_step" ]]; then
    local resume_index
    resume_index="$(step_index_of "$resume_step")" \
      || { printf 'release: unknown --from step %s\n' "$resume_step" >&2; exit 2; }
    (( index >= resume_index )) || return 1
  fi
  if [[ -n "$stop_after" ]]; then
    local stop_index
    stop_index="$(step_index_of "$stop_after")" \
      || { printf 'release: unknown --stop-after step %s\n' "$stop_after" >&2; exit 2; }
    (( index <= stop_index )) || return 1
  fi
  return 0
}

resolve_publish_identity() {
  if [[ -z "${decision_file:-}" || ! -f "$decision_file" ]]; then
    decision_file="$(python3 - "$tag" <<'PY'
import json
import pathlib
import sys

tag = sys.argv[1]
matches = []
for path in sorted(pathlib.Path(".dev/release/decisions").glob("*.decision.json")):
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        continue
    if record.get("tag") == tag and record.get("status") == "go" and record.get("decision") == "go":
        matches.append(path)
if len(matches) != 1:
    raise SystemExit(f"expected exactly one go decision for {tag}, found {len(matches)}")
print(matches[0])
PY
)" || { printf 'release: cannot resolve immutable decision for %s\n' "$tag" >&2; exit 1; }
  fi
  source_sha="$(python3 - "$decision_file" "$tag" <<'PY'
import json
import pathlib
import re
import sys

path, tag = sys.argv[1:]
try:
    record = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
except (OSError, UnicodeError, json.JSONDecodeError) as exc:
    raise SystemExit(f"cannot read release decision: {exc}")
if record.get("tag") != tag or record.get("status") != "go" or record.get("decision") != "go":
    raise SystemExit("release decision is not an approved decision for this tag")
source_sha = record.get("source_sha")
if not isinstance(source_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", source_sha):
    raise SystemExit("release decision has no exact source SHA")
print(source_sha)
PY
)" || { printf 'release: invalid immutable decision for %s\n' "$tag" >&2; exit 1; }
  current_sha="$(git rev-parse HEAD)"
  [[ "$current_sha" == "$source_sha" ]] \
    || { printf 'release: current HEAD %s differs from approved source %s\n' "${current_sha:0:12}" "${source_sha:0:12}" >&2; exit 1; }
  printf 'release_source_sha=%s source=immutable-decision\n' "$source_sha"
}

ensure_release_tag() {
  local remote_sha local_sha
  remote_sha="$(git ls-remote --tags origin "refs/tags/$tag^{}" 2>/dev/null | awk 'NR == 1 { print $1 }')"
  if [[ -z "$remote_sha" ]]; then
    remote_sha="$(git ls-remote --tags origin "refs/tags/$tag" 2>/dev/null | awk 'NR == 1 { print $1 }')"
  fi
  if [[ -n "$remote_sha" ]]; then
    [[ "$remote_sha" == "$source_sha" ]] \
      || { printf 'release: remote tag %s points at %s, expected %s\n' \
        "$tag" "${remote_sha:0:12}" "${source_sha:0:12}" >&2; exit 1; }
    local_sha="$(git rev-parse --verify "refs/tags/$tag^{}" 2>/dev/null || true)"
    if [[ -z "$local_sha" ]]; then
      git fetch --no-tags origin "refs/tags/$tag:refs/tags/$tag" >/dev/null
      local_sha="$(git rev-parse --verify "refs/tags/$tag^{}" 2>/dev/null || true)"
    fi
    [[ "$local_sha" == "$source_sha" ]] \
      || { printf 'release: local tag %s is not bound to approved source %s\n' \
        "$tag" "${source_sha:0:12}" >&2; exit 1; }
    printf 'release_tag=exists tag=%s source=%s\n' "$tag" "${source_sha:0:12}"
    return 0
  fi

  local_sha="$(git rev-parse --verify "refs/tags/$tag^{}" 2>/dev/null || true)"
  if [[ -n "$local_sha" ]]; then
    [[ "$local_sha" == "$source_sha" ]] \
      || { printf 'release: local tag %s points at %s, expected %s\n' \
        "$tag" "${local_sha:0:12}" "${source_sha:0:12}" >&2; exit 1; }
  else
    git tag -a "$tag" -m "Релиз ${version}" "$source_sha"
  fi
  release_tag_owned_by_run=true
  git push origin "$tag"
  printf 'release_tag=created tag=%s source=%s\n' "$tag" "${source_sha:0:12}"
}

require_clean_master() {
  [[ -z "$(git status --porcelain)" ]] || { printf 'release: worktree is not clean\n' >&2; exit 1; }
  git fetch --no-tags origin master
  local head master
  head="$(git rev-parse HEAD)"
  master="$(git rev-parse origin/master)"
  [[ "$head" == "$master" ]] \
    || { printf 'release: HEAD %s is not origin/master %s\n' "${head:0:12}" "${master:0:12}" >&2; exit 1; }
}

# ---------------------------------------------------------------- step: prep

if should_run prep; then
  step "prep: собрать раздел журнала и открыть пул-реквест"
  require_clean_master
  previous_tag="$(latest_published_tag)"
  [[ -n "$previous_tag" ]] \
    || { printf 'release: cannot resolve the latest published release\n' >&2; exit 1; }
  base_sha="$(git rev-list -n 1 "$previous_tag")"
  printf 'release_base=%s base_sha=%s\n' "$previous_tag" "$base_sha"

  branch="release-prep-${version}"
  # An abandoned earlier attempt at this exact version can leave the branch and
  # its pull request behind.  The version has no published release yet, so the
  # preparation is rebuilt from scratch instead of failing on a raw git error.
  for stale_pr in $(gh pr list --head "$branch" --state open --json number --jq '.[].number' 2>/dev/null); do
    [[ -n "$stale_pr" ]] || continue
    gh pr close "$stale_pr" \
      --comment "Подготовка релиза ${version} выполняется заново: прошлая попытка была прервана." >/dev/null
    printf 'release: закрыт прерванный пул-реквест подготовки %s\n' "$stale_pr"
  done
  if git show-ref --verify --quiet "refs/heads/${branch}"; then
    git branch -D "$branch" >/dev/null
    printf 'release: местная ветка подготовки %s пересобрана с нуля\n' "$branch"
  fi
  if git ls-remote --exit-code --heads origin "$branch" >/dev/null 2>&1; then
    git push -q origin --delete "$branch"
    printf 'release: ветка подготовки %s удалена на сервере и пересобрана\n' "$branch"
  fi
  git switch -c "$branch"
  GRAF_RELEASE_OPERATOR="$operator" ./scripts/prepare-release.sh "$version"

  features="$(python3 - "$version" <<'PY'
import pathlib
import re
import sys

text = pathlib.Path("CHANGELOG.md").read_text(encoding="utf-8")
heading = re.search(rf"^## \[{re.escape(sys.argv[1])}\]", text, re.MULTILINE)
if not heading:
    raise SystemExit("release section missing from CHANGELOG.md")
tail = text[heading.end():]
next_heading = re.search(r"^## \[", tail, re.MULTILINE)
section = tail[: next_heading.start()] if next_heading else tail
marker = re.search(r"<!-- Release features: ([^>]*?)-->", section)
if not marker:
    raise SystemExit("release features marker missing")
print(marker.group(1).strip())
PY
)"
  [[ -n "$features" ]] || { printf 'release: release features marker is empty\n' >&2; exit 1; }
  feature_ids="$(numeric_feature_ids "$features")"
  [[ -n "$feature_ids" ]] \
    || { printf 'release: release features marker has no numeric IDs\n' >&2; exit 1; }
  printf 'release_features=%s feature_ids=%s\n' "$features" "$feature_ids"

  git add -A
  if git diff --cached --quiet; then
    # Прошлая попытка уже влила подготовку этого выпуска в мастер. Собирать
    # нечего — это не ошибка.  Раньше здесь стоял `git commit`, который при
    # отсутствии изменений молча убивал выпуск: оператор видел только
    # "нечего коммитить" и не понимал, что делать дальше.
    source_sha="$(git rev-parse HEAD)"
    printf 'release_prep=already_merged version=%s sha=%s\n' "$version" "${source_sha:0:12}"
    printf 'Подготовка выпуска %s уже влита в мастер прошлой попыткой.\n' "$version"
    printf 'Дальше: продолжить выпуск с готового состояния командой\n'
    printf '  scripts/release.sh %s --from train%s\n' "$version" \
      "$([[ "$deploy" == true ]] && printf ' --deploy')"
    exit 0
  fi
  git commit -m "Подготовка релиза ${version}

Раздел CHANGELOG.md собран из фрагментов выпуска, фрагменты перенесены в
архив выпуска."
  source_sha="$(git rev-parse HEAD)"
  git push -u origin "$branch"

  # A release can name several features (for example "F99 F297"). Resolve the
  # umbrella from the numeric ID list, never by concatenating the raw marker.
  feature_prefixes=""
  for feature_number in $(printf '%s' "$feature_ids" | tr ',' ' '); do
    feature_prefixes="${feature_prefixes}[F${feature_number}]"
  done
  feature_declaration="$(printf 'F%s' "$(printf '%s' "$feature_ids" | sed 's/,/, F/g')")"
  umbrella=""
  for candidate_feature in $(printf '%s' "$feature_ids" | tr ',' ' '); do
    umbrella="$(grep -oE "Фича ${candidate_feature}, issue #[0-9]+" CHANGELOG.md | head -1 | grep -oE '[0-9]+$' || true)"
    [[ -n "$umbrella" ]] || umbrella="$(gh issue list --label "feature:${candidate_feature}" --state all --limit 1 --json number --jq '.[0].number')"
    [[ -n "$umbrella" ]] && break
  done
  [[ -n "$umbrella" ]] || { printf 'release: umbrella issue for feature %s not found\n' "$feature_ids" >&2; exit 1; }

  body_file="$(mktemp)"
  cat > "$body_file" <<EOF
## Кратко

Подготовка релиза \`${version}\`: раздел \`CHANGELOG.md\` собран из фрагментов
выпуска (${features}), фрагменты перенесены в архив выпуска.

## Feature identity

- Feature ID: ${feature_declaration}
- Spec task IDs: \`T001\`
- Exact source SHA: \`${source_sha}\`

## Как проверено

- \`scripts/prepare-release.sh ${version}\` — pass: раздел \`CHANGELOG.md\` собран,
  фрагменты выпуска проверены и перенесены в архив
- \`git diff --stat origin/master...HEAD\` — pass: меняются только журнал
  изменений, архив фрагментов и записанный номер версии
- Обязательные проверки GitHub \`governance-fast\`, \`macos-pr\` и
  \`pr-metadata\` на точном SHA — этот пул-реквест

## Risk / validation lane

Lane: release-deploy. Меняются только журнал изменений и архив фрагментов.

## Issues

Umbrella issue: #${umbrella}

Refs #${umbrella}

## Legacy Impact

- Classification: untouched

## Перед merge

- [x] Раздел журнала собран оператором релиза
- [ ] Обязательные проверки GitHub на точном SHA
EOF
  pr_url="$(gh pr create --base master --head "$branch" \
    --title "${feature_prefixes} Подготовка релиза ${version}" --body-file "$body_file")"
  rm -f "$body_file"
  pr_number="${pr_url##*/}"
  printf 'release_pr=%s\n' "$pr_number"
  step_done prep

  if [[ "$merge" != true ]]; then
    cat <<EOF

Пул-реквест подготовки релиза: $pr_url

Дальше: дождаться проверок и продолжить командой
  scripts/release.sh ${version} --from train$([[ "$deploy" == true ]] && printf ' --deploy')
EOF
    exit 0
  fi

  step "prep: дождаться обязательных проверок и влить"
  required_checks="governance-fast macos-pr pr-metadata"
  checks=""
  # A freshly created pull request has no check runs for the first seconds, and
  # `gh pr checks` reports that as an error rather than an empty list.  Wait for
  # the checks to exist before watching them, otherwise the release stops on a
  # pull request that is perfectly healthy.
  for attempt in $(seq 1 40); do
    checks="$(read_required_checks "$pr_number")"
    [[ -n "$checks" ]] && break
    printf 'release: обязательные проверки ещё не появились, ожидание %s/40\n' "$attempt"
    sleep 15
  done
  [[ -n "$checks" ]] \
    || { printf 'release: обязательные проверки так и не появились на пул-реквесте %s\n' "$pr_number" >&2; exit 1; }
  gh pr checks "$pr_number" --watch --interval 30 || true
  checks="$(read_required_checks "$pr_number")"
  printf 'release_pr_checks=%s\n' "$checks"
  for required in $required_checks; do
    printf '%s' "$checks" | grep -q "${required}=SUCCESS" \
      || { printf 'release: required check %s is not successful\n' "$required" >&2; exit 1; }
  done
  head_sha="$(gh pr view "$pr_number" --json headRefOid --jq '.headRefOid')"
  [[ "$head_sha" == "$source_sha" ]] \
    || { printf 'release: pull request head %s moved away from %s\n' "${head_sha:0:12}" "${source_sha:0:12}" >&2; exit 1; }
  gh pr merge "$pr_number" --squash \
    --subject "${feature_prefixes} Подготовка релиза ${version}" \
    --body "Обязательные проверки governance-fast, macos-pr и pr-metadata пройдены на точном SHA ${source_sha}."
  step_done "prep:merge"

  step "prep: вернуться на master"
  git switch master
  git fetch --no-tags origin master
  git reset --hard origin/master
  source_sha="$(git rev-parse HEAD)"
  printf 'release_source_sha=%s\n' "$source_sha"
  step_done "prep:sync"
else
  previous_tag="$(latest_published_tag)"
  [[ -n "$previous_tag" ]] \
    || { printf 'release: cannot resolve the latest published release
' >&2; exit 1; }
  base_sha="$(git rev-list -n 1 "$previous_tag")"
  features="$(python3 - <<'PY'
import pathlib, re
text = pathlib.Path("CHANGELOG.md").read_text(encoding="utf-8")
match = re.search(r"<!-- Release features: ([^>]*?)-->", text)
print(match.group(1).strip() if match else "")
PY
)"
  source_sha="$(git rev-parse HEAD)"
  feature_ids="$(numeric_feature_ids "$features")"
  [[ -n "$feature_ids" ]] \
    || { printf 'release: release features marker has no numeric IDs\n' >&2; exit 1; }
  printf 'release_features=%s feature_ids=%s\n' "$features" "$feature_ids"
fi

# The app update needs a build, a notarization wait and Apple trust checks, and
# it does not depend on the release train.  Starting it here lets that work
# overlap the train, the full check and the deploy instead of adding to them.
app_build_pid=""
app_build_log=""
app_sign_pid=""
app_sign_log=""
# Digests of the server images prepared for this exact SHA, when preparation
# built them ahead of the deploy.
image_args=()
# F302/T007: the files of the draft release that preparation signed and
# uploaded, as snapshot arguments, and whether this run accepted them.
draft_args=()
app_attached_ready=false
upload_release_input() {
  # The signer reads the candidate archive and the release notes from the release
  # itself, so both must be attached before it runs.  The asset name is set by
  # the target file name, because gh keeps the local basename otherwise.
  local source_path="$1" asset_name="$2" staging existing_json local_sha remote_sha remote_api_url
  [[ -f "$source_path" && ! -L "$source_path" ]] || { printf 'release: missing release input %s\n' "$source_path" >&2; exit 1; }
  local_sha="$(shasum -a 256 "$source_path" | awk '{print $1}')"
  existing_json="$(gh release view "$tag" --json assets --jq '.assets[]|select(.name=="'"$asset_name"'")|{name,size,apiUrl}' 2>/dev/null || true)"
  if [[ -n "$existing_json" ]]; then
    remote_api_url="$(printf '%s' "$existing_json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["apiUrl"])')"
    remote_sha="$(gh api --header 'Accept: application/octet-stream' "$remote_api_url" 2>/dev/null | shasum -a 256 | awk '{print $1}' || true)"
    [[ "$remote_sha" == "$local_sha" ]] || {
      printf 'release: existing asset %s conflicts with prepared bytes\n' "$asset_name" >&2
      exit 1
    }
    printf 'release_input=already_present asset=%s sha256=%s\n' "$asset_name" "$local_sha"
    return 0
  fi
  staging="$(mktemp -d)"
  cp "$source_path" "$staging/$asset_name"
  gh release upload "$tag" "$staging/$asset_name" >/dev/null
  rm -rf "$staging"
  printf 'release_input_uploaded=%s sha256=%s\n' "$asset_name" "$local_sha"
}

app_notary_dir() {
  # Two-phase preparation keeps the stapled app and the candidate archive in the
  # app attempt directory; releases prepared before it used one shared directory.
  local base="$root/apps/macos/.build/notary/$version-$source_sha-app"
  [[ -d "$base" ]] || base="$root/apps/macos/.build/notary/$version-$source_sha"
  printf '%s\n' "$base"
}

app_build() {
  # The build and the notarization wait need no tag, so they start right after
  # the preparation and overlap the whole train and full check.
  if [[ -f "$(app_notary_dir)/final/GRAF-$version-candidate.zip" \
     && -f "$root/apps/macos/.build/release-state/$version.handoff" ]]; then
    printf 'release_app_prepare=reused source=%s\n' "$source_sha"
  else
    bash apps/macos/Installer/Scripts/release-app-update.sh \
      --version "$version" --phase prepare || return 1
  fi
  printf 'release_app_build=done version=%s\n' "$version"
}

app_sign() {
  # Signing and uploading need the release tag, and the tag may only exist after
  # the train is attested, so this half runs next to the production deploy.
  app_candidate_zip="$(app_notary_dir)/final/GRAF-$version-candidate.zip"
  [[ -f "$app_candidate_zip" ]] \
    || { printf 'release: the app build produced no candidate archive\n'; return 1; }
  upload_release_input "$app_candidate_zip" "GRAF-$version-candidate.zip" || return 1
  if [[ -z "${release_notes_file:-}" || ! -f "$release_notes_file" ]]; then
    release_notes_file="$(mktemp)"
    notes_python
  fi
  upload_release_input "$release_notes_file" "release-notes-v$version.md" || return 1
  bash apps/macos/Installer/Scripts/release-app-update.sh \
    --version "$version" --phase publish || return 1
  [[ -n "${release_notes_file:-}" ]] && rm -f "$release_notes_file"
  printf 'release_app_update=done version=%s\n' "$version"
}

start_app_build() {
  [[ "$with_app" == "true" ]] || return 0
  [[ -n "${source_sha:-}" ]] || return 0
  app_build_log="$(mktemp)"
  app_build >"$app_build_log" 2>&1 &
  app_build_pid="$!"
  printf 'release_app_build=started pid=%s\n' "$app_build_pid"
}

start_app_sign() {
  [[ "$with_app" == "true" ]] || return 0
  [[ -n "${source_sha:-}" ]] || return 0
  app_sign_log="$(mktemp)"
  app_sign >"$app_sign_log" 2>&1 &
  app_sign_pid="$!"
  printf 'release_app_sign=started pid=%s\n' "$app_sign_pid"
}

open_draft_release() {
  # The update signer can only attach to a draft release, and preparing the
  # draft here lets the app signing and upload overlap the release train, the
  # full check and the deploy instead of running after them.  A draft release
  # does not create the tag: GitHub creates it when the release goes public, so
  # a failed release leaves no stray tag behind.
  [[ -n "${source_sha:-}" ]] || return 0
  draft_json="$(gh release view "$tag" --json isDraft,targetCommitish 2>/dev/null || true)"
  if [[ -n "$draft_json" ]]; then
    draft_is_draft="$(python3 -c 'import json,sys; print(str(json.load(sys.stdin)["isDraft"]).lower())' <<<"$draft_json")"
    draft_target="$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("targetCommitish") or "")' <<<"$draft_json")"
    if [[ "$draft_is_draft" != "true" ]]; then
      release_was_public_before_run=true
      printf 'release_public=already_published tag=%s\n' "$tag"
      return 0
    fi
    if [[ "$draft_target" != "$source_sha" ]]; then
      # A previous failed attempt may have left a draft pointing at its old
      # preparation commit.  Reusing it unchanged would publish the wrong
      # source and keep stale app assets attached to the next release.
      release_notes_file="$(mktemp)"
      notes_python
      gh release edit "$tag" --draft --title "${tag}" \
        --notes-file "$release_notes_file" --target "$source_sha" >/dev/null
      printf 'release_draft=retargeted tag=%s from=%s to=%s\n' \
        "$tag" "${draft_target:0:12}" "${source_sha:0:12}"
    else
      printf 'release_draft=exists tag=%s target=%s\n' "$tag" "${source_sha:0:12}"
    fi
    return 0
  fi
  release_notes_file="$(mktemp)"
  notes_python
  gh release create "$tag" --draft --title "${tag}" --notes-file "$release_notes_file" --target "$source_sha" >/dev/null
  printf 'release_draft=created tag=%s\n' "$tag"
}

notes_python() {
  python3 - "$version" "$release_notes_file" <<'NOTES'
import pathlib
import re
import sys

version, output = sys.argv[1], sys.argv[2]
text = pathlib.Path("CHANGELOG.md").read_text(encoding="utf-8")
heading = re.search(rf"^## \[{re.escape(version)}\]", text, re.MULTILINE)
if not heading:
    raise SystemExit("release section missing from CHANGELOG.md")
line_end = text.index("\n", heading.start())
tail = text[line_end + 1:]
next_heading = re.search(r"^## \[", tail, re.MULTILINE)
section = tail[: next_heading.start()] if next_heading else tail
section = re.sub(r"<!--.*?-->", "", section, flags=re.DOTALL).strip()
pathlib.Path(output).write_text(
    "## Что изменилось\n\n" + section + "\n\n## Проверка\n\nПолная проверка GitHub "
    "`release-full` на точном SHA прошла. Обязательные проверки `governance-fast`, "
    "`macos-pr` и `pr-metadata` пройдены. Выкатка подтверждена отчётом `deploy_result=pass`.\n",
    encoding="utf-8",
)
NOTES
}

open_draft_release

# ----------------------------------------------------- ready-candidate record

record_ready_state() {
  # F302: every input the deploy later trusts is frozen into one record right
  # after preparation, so a stale or substituted candidate is refused before any
  # production action instead of being noticed mid-flight.
  local state=".dev/release/ready-${version}.json" candidate_file decision app
  app="$(app_notary_dir)/final"
  candidate_file="$(ls -t .dev/release/candidates/rc-*.json | head -1)"
  decision="$(ls -t .dev/release/decisions/*.decision.json | head -1)"
  local cid
  cid="$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['candidate_id'])" "$candidate_file")"
  python3 scripts/release_candidate_state.py --output "$state" write \
    --version "$version" --source-sha "$source_sha" \
    --candidate "$candidate_file" --decision "$decision" \
    --evidence ".dev/ci-evidence/authoritative-${cid}.json" \
    ${image_args[@]+"${image_args[@]}"} \
    ${draft_args[@]+"${draft_args[@]}"} \
    --app-zip "$app/GRAF-${version}-candidate.zip" \
    --app-pkg "$app/GRAF-${version}.pkg"
  step_done "ready:record"
}

# ------------------------------------------------- F302/T007: signed draft

# The signed files the publish step serves later; the signer leaves them here
# and uploads the same bytes to the draft release.
signed_asset_names() {
  printf '%s\n' "GRAF-${version}.zip" graf-appcast.xml \
    "GRAF-${version}.sha256" "GRAF-${version}-signing-attestation.json"
}

# Every file on the draft release as name=sha256:<digest>.  GitHub reports the
# digest of an uploaded asset; an asset without one is downloaded and hashed,
# never trusted by name.  A missing draft or a failed request is an error.
# Which release the snapshot is compared with: the draft (true) until it is
# published, then the published release itself (false), so a retried
# publication after a failed appcast step checks the very same files.
release_assets_draft=true
draft_asset_records() {
  local repo rows name digest url
  repo="$(gh repo view --json nameWithOwner --jq .nameWithOwner)" || return 1
  rows="$(gh api --paginate "repos/${repo}/releases?per_page=100" \
    --jq '.[]|select(.tag_name=="'"$tag"'" and .draft=='"$release_assets_draft"')|.assets[]|[.name, (.digest // "none"), .url]|join(" ")')" \
    || return 1
  [[ -n "$rows" ]] || return 1
  # Space-separated with an explicit "none": names, digests and URLs hold no
  # spaces, and read must not merge an empty middle field the way it merges
  # repeated tabs.
  while read -r name digest url; do
    [[ -n "$name" && -n "$digest" && -n "$url" ]] || return 1
    if [[ "$digest" == none ]]; then
      digest="sha256:$(gh api --header 'Accept: application/octet-stream' "$url" | shasum -a 256 | awk '{print $1}')" \
        || return 1
    fi
    printf '%s=%s\n' "$name" "$digest"
  done <<<"$rows"
}

# Snapshot arguments for the draft: every live draft file plus the local signed
# files that must hold the same bytes.
collect_draft_args() {
  local records line name dir="$root/apps/macos/.build/updates"
  draft_args=()
  records="$(draft_asset_records)" || return 1
  while IFS= read -r line; do
    if [[ -n "$line" ]]; then
      draft_args+=(--draft-asset "$line")
    fi
  done <<<"$records"
  while IFS= read -r name; do
    draft_args+=(--local-asset "${name}=${dir}/${name}")
  done < <(signed_asset_names)
}

# True when the draft already carries the complete signed set for this exact
# source: every signed file equals the local bytes, the signing attestation
# names the source SHA and the candidate archive on the draft is the one built
# for it.  Only then may a repeated preparation skip signing; a draft left by an
# older attempt never passes for the current one.
draft_signed_set_matches() {
  local records name local_digest dir="$root/apps/macos/.build/updates" candidate
  records="$(draft_asset_records 2>/dev/null)" || return 1
  while IFS= read -r name; do
    [[ -f "$dir/$name" && ! -L "$dir/$name" ]] || return 1
    local_digest="sha256:$(shasum -a 256 "$dir/$name" | awk '{print $1}')"
    grep -Fxq "${name}=${local_digest}" <<<"$records" || return 1
  done < <(signed_asset_names)
  python3 -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1])).get("commit") == sys.argv[2] else 1)' \
    "$dir/GRAF-${version}-signing-attestation.json" "${source_sha:-}" 2>/dev/null || return 1
  candidate="$(app_notary_dir)/final/GRAF-${version}-candidate.zip"
  [[ -f "$candidate" ]] || return 1
  local_digest="sha256:$(shasum -a 256 "$candidate" | awk '{print $1}')"
  grep -Fxq "GRAF-${version}-candidate.zip=${local_digest}" <<<"$records" || return 1
  return 0
}

attach_app_to_draft() {
  # Signing and upload touch only the draft release: nothing becomes public
  # here.  The release itself and the appcast follow the passed deploy.
  if [[ "$with_app" != true ]]; then
    printf 'release_app_attach=skipped reason=no_app\n'
    return 0
  fi
  if draft_signed_set_matches; then
    printf 'release_app_attach=reused tag=%s\n' "$tag"
  else
    # A child process keeps errexit active inside app_sign (a condition would
    # switch it off), and the exit trap still stops it on interruption.
    app_sign &
    app_sign_pid="$!"
    if ! wait "$app_sign_pid"; then
      app_sign_pid=""
      printf 'release: не удалось подписать обновление и загрузить его в черновик %s\n' "$tag" >&2
      exit 1
    fi
    app_sign_pid=""
  fi
  draft_signed_set_matches \
    || { printf 'release: черновик %s не содержит полный подписанный набор\n' "$tag" >&2; exit 1; }
  app_attached_ready=true
  collect_draft_args \
    || { printf 'release: не удалось прочитать файлы черновика %s\n' "$tag" >&2; exit 1; }
  local count=0 item
  for item in "${draft_args[@]}"; do
    if [[ "$item" == --draft-asset ]]; then count=$((count + 1)); fi
  done
  printf 'release_app_attach=draft tag=%s files=%s\n' "$tag" "$count"
}

# A signed draft is published only after a deploy of the same source passed.
# The record survives between runs, so a resumed "--from publish" cannot make
# a prepared draft public without a passed deploy.
deploy_pass_record=".dev/release/deploy-pass-${version}.json"
record_deploy_pass() {
  python3 - "$deploy_pass_record" "$version" "$source_sha" <<'PY'
import datetime as dt
import json
import pathlib
import sys

path, version, source = sys.argv[1:]
pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
pathlib.Path(path).write_text(json.dumps({
    "version": version,
    "source_sha": source,
    "deploy_result": "pass",
    "recorded_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
}, indent=2) + "\n", encoding="utf-8")
PY
}
require_deploy_pass() {
  python3 - "$deploy_pass_record" "$version" "$source_sha" <<'PY' \
    || { printf 'release: черновик %s подписан при подготовке, но выкладка этого SHA не прошла; публикация остановлена\n' "$tag" >&2; exit 1; }
import json
import sys

path, version, source = sys.argv[1:]
try:
    record = json.load(open(path, encoding="utf-8"))
except (OSError, ValueError):
    raise SystemExit(1)
ok = record.get("version") == version and record.get("source_sha") == source and record.get("deploy_result") == "pass"
raise SystemExit(0 if ok else 1)
PY
}

ready_snapshot_has_draft() {
  python3 -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1])).get("draft_assets") else 1)' \
    ".dev/release/ready-${version}.json" 2>/dev/null
}

require_ready_state() {
  [[ "$skip_ready_state" == true ]] && { printf 'release_ready_snapshot=skipped_by_operator\n'; return 0; }
  local state=".dev/release/ready-${version}.json" app decision prepared_draft=false
  app="$(app_notary_dir)/final"
  decision="$(ls -t .dev/release/decisions/*.decision.json | head -1)"
  if [[ -z "${source_sha:-}" ]]; then
    source_sha="$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['source_sha'])" "$decision")"
  fi
  draft_args=()
  if ready_snapshot_has_draft; then
    prepared_draft=true
    collect_draft_args \
      || { printf 'release: не удалось прочитать файлы черновика %s\n' "$tag" >&2; exit 1; }
  fi
  python3 scripts/release_candidate_state.py --output "$state" verify \
    --version "$version" --source-sha "$source_sha" --require-environment \
    ${draft_args[@]+"${draft_args[@]}"} \
    --app-zip "$app/GRAF-${version}-candidate.zip" \
    --app-pkg "$app/GRAF-${version}.pkg"
  [[ "$prepared_draft" == true ]] && app_attached_ready=true
  return 0
}

prepare_server_images() {
  # F302/T003: the two server images are built (or confirmed) for the exact SHA
  # during preparation, so the deploy reuses the cache and never rebuilds.  The
  # build runs on the deployment host in a detached worktree and touches no
  # service.  A failure stops the preparation: an unconfirmed image input must
  # not reach production silently.
  image_args=()
  if [[ "$skip_image_prepare" == true ]]; then
    printf 'release_images_prepare=skipped_by_operator\n'
    return 0
  fi
  local log line name digest seen_runtime=false seen_media=false count=0
  log="$(mktemp)"
  if ! infra/scripts/cd-remote.sh --prepare-images --branch master | tee "$log" | tail -4; then
    rm -f "$log"
    printf 'release: не удалось подготовить серверные образы по точному SHA\n' >&2
    exit 1
  fi
  while IFS= read -r line; do
    case "$line" in
      release_image=*)
        name="${line#release_image=}"
        digest="${name#* }"
        name="${name%% *}"
        if [[ -n "$name" && -n "$digest" ]]; then
          image_args+=(--image "${name}=${digest}")
          count=$((count + 1))
          case "$name" in
            runtime) seen_runtime=true ;;
            media-runtime) seen_media=true ;;
          esac
        fi
        ;;
    esac
  done < "$log"
  rm -f "$log"
  # Exactly the two release targets, each once.  Count images, not array
  # elements: every image adds two entries (--image and name=digest).
  if [[ "$count" -ne 2 || "$seen_runtime" != true || "$seen_media" != true ]]; then
    printf 'release: подготовка серверных образов вернула неполный набор\n' >&2
    exit 1
  fi
  printf 'release_images_prepared=%s\n' "$count"
}

if [[ "$resume_step" != "publish" && "$resume_step" != "deploy" ]]; then
  start_app_build
fi

# --------------------------------------------------------------- step: train

if should_run train; then
  step "train: заморозить поезд и кандидата"
  require_clean_master

  # The helper finds the exact merged PR set and reports missing preliminary
  # proofs. The authoritative proof, including all required checks and receipt
  # identities, is produced once by train-freeze below.
  train_collection="$(python3 scripts/collect_release_train.py \
    --base-sha "$base_sha" --source-sha "$source_sha")" \
    || { printf 'release: не удалось собрать поезд пул-реквестов\n' >&2; exit 1; }
  pr_list="$(python3 -c 'import json,sys; print(",".join(json.load(sys.stdin)["prs"]))' <<<"$train_collection")"
  [[ -n "$pr_list" ]] || { printf 'release: no merged pull requests found between %s and HEAD\n' "$previous_tag" >&2; exit 1; }
  printf 'release_prs=%s\n' "$pr_list"

  # A synthetic merge SHA is a real commit object whose tree is the released
  # tree, so the train references an object that exists rather than a guess.
  tree="$(git rev-parse 'HEAD^{tree}')"
  synthetic_sha="$(git commit-tree "$tree" -p "$base_sha" -p "$source_sha" -m "synthetic train merge for ${tag}")"
  printf 'release_synthetic_merge=%s\n' "$synthetic_sha"

  train_output="$(infra/scripts/release-candidate.sh train-freeze \
    --source-sha "$source_sha" --base-sha "$base_sha" \
    --synthetic-merge-sha "$synthetic_sha" \
    --prs "$pr_list" --features "$feature_ids" --operator "$operator" )"
  printf '%s\n' "$train_output" | tail -3
  train_file="$(ls -t .dev/release/trains/train-*.json | grep -v -- '-go.json' | head -1)"
  printf 'release_train=%s\n' "$train_file"

  infra/scripts/release-candidate.sh freeze \
    --sha "$source_sha" --features "$feature_ids" --operator "$operator" --train "$train_file" | tail -3
  candidate_file="$(ls -t .dev/release/candidates/rc-*.json | head -1)"
  candidate_id="$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['candidate_id'])" "$candidate_file")"
  printf 'release_candidate=%s\n' "$candidate_id"
  step_done train
fi

download_evidence() {
  # GitHub intermittently fails this download with a TLS handshake timeout, and
  # that transient failure used to end the whole release after every check had
  # already passed.  Retry with a growing pause before giving up.
  local run_id="$1" artifact="$2" work="$3" attempt delay=5
  for attempt in 1 2 3 4 5; do
    if gh run download "$run_id" -n "$artifact" -D "$work"; then
      [[ "$attempt" -gt 1 ]] && printf 'release_evidence_attempts=%s\n' "$attempt"
      return 0
    fi
    printf 'release: evidence download attempt %s of 5 failed; retrying in %ss\n' "$attempt" "$delay" >&2
    sleep "$delay"
    delay=$((delay * 2))
  done
  printf 'release: could not download %s after 5 attempts\n' "$artifact" >&2
  return 1
}

# ------------------------------------------------------------------ step: ci

watch_release_full() {
  local id="$1" max_reruns=2 used=0 status report helper_status line action reason
  local job_pattern='^release_ci_job=([0-9]+) role=(infrastructure|derived|unexplained) reason=([a-z_]+)$'
  local decision_pattern='^release_ci_rerun=(started|declined) reason=([a-z_]+)$'
  local -a helper_args
  while (( used <= max_reruns )); do
    record_timing ci-start "$id" "$((used + 1))"
    status=0
    gh run watch "$id" --exit-status --interval 60 || status=$?
    record_timing ci-end "$status"
    [[ "$status" != 0 ]] || return 0

    helper_args=("$id" "$candidate_id" "$source_sha" "$used")
    if (( used >= max_reruns )); then helper_args=(--explain-only "${helper_args[@]}"); fi
    # Success means the new attempt was observed, not just that a request was sent.
    helper_status=0
    report="$(python3 scripts/release_ci_retry.py "${helper_args[@]}")" || helper_status=$?
    action=declined reason=unavailable
    while IFS= read -r line; do
      if [[ "$line" =~ $job_pattern ]]; then
        record_timing ci-job "${BASH_REMATCH[1]}" "${BASH_REMATCH[2]}" "${BASH_REMATCH[3]}"
        printf '%s\n' "$line"
      elif [[ "$line" =~ $decision_pattern ]]; then
        action="${BASH_REMATCH[1]}" reason="${BASH_REMATCH[2]}"
      fi
    done <<< "$report"
    if (( used >= max_reruns )); then
      action=declined reason=rerun_limit
    elif [[ "$helper_status" != 0 && "$action" == started ]]; then
      action=declined reason=unavailable
    fi
    record_timing ci-decision "$action" "$reason"
    if [[ "$action" != started ]]; then
      printf 'release_ci_rerun=declined reason=%s\n' "$reason"
      return "$status"
    fi
    used=$((used + 1))
    printf 'release_ci_rerun=started reason=%s attempt=%s reruns=%s/%s\n' "$reason" "$((used + 1))" "$used" "$max_reruns"
  done
}

if should_run ci; then
  step "ci: полная проверка релиза"
  if [[ -z "${candidate_id:-}" ]]; then
    candidate_file="$(ls -t .dev/release/candidates/rc-*.json | head -1)"
    candidate_id="$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['candidate_id'])" "$candidate_file")"
  fi
  [[ -n "${source_sha:-}" ]] || source_sha="$(git rev-parse HEAD)"
  gh workflow run release-full.yml --ref master \
    -f "candidate_id=${candidate_id}" -f "requested_sha=${source_sha}"
  sleep 20
  run_id="$(gh run list --workflow=release-full.yml --limit 5 --json databaseId,headSha,status \
    --jq "[.[]|select(.headSha==\"${source_sha}\")][0].databaseId")"
  [[ -n "$run_id" && "$run_id" != "null" ]] || { printf 'release: release-full run not found\n' >&2; exit 1; }
  printf 'release_full_run=%s\n' "$run_id"
  watch_release_full "$run_id"
  mkdir -p .dev/ci-evidence
  work="$(mktemp -d)"
  download_evidence "$run_id" "graf-full-ci-${candidate_id}" "$work"
  cp "$work/authoritative-${candidate_id}.json" ".dev/ci-evidence/authoritative-${candidate_id}.json"
  rm -rf "$work"
  printf 'release_evidence=.dev/ci-evidence/authoritative-%s.json\n' "$candidate_id"
  step_done ci
fi

# -------------------------------------------------------------- step: decide

if should_run decide; then
  step "decide: подтвердить поезд и вынести решение"
  candidate_file="$(ls -t .dev/release/candidates/rc-*.json | head -1)"
  train_file="$(ls -t .dev/release/trains/train-*.json | grep -v -- '-go.json' | head -1)"
  evidence=".dev/ci-evidence/authoritative-$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['candidate_id'])" "$candidate_file").json"
  infra/scripts/release-candidate.sh train-attest "$train_file" \
    --candidate "$candidate_file" --evidence "$evidence" | tail -2
  train_go="${train_file%.json}-go.json"
  [[ -f "$train_go" ]] || train_go="$(ls -t .dev/release/trains/*-go.json | head -1)"
  infra/scripts/release-candidate.sh decide "$candidate_file" \
    --evidence "$evidence" --train "$train_go" --calver "$version" --tag "$tag" | tail -3
  decision_file="$(ls -t .dev/release/decisions/*.decision.json | head -1)"
  printf 'release_decision=%s\n' "$decision_file"
  step_done decide
  # The tag may only exist once the train is attested, and the update signer
  # requires it, so the tag is created here: late enough for the attestation,
  # early enough for the signing to overlap the production deploy.  A release
  # that fails before it becomes public removes the tag again.
  if [[ -n "${source_sha:-}" ]]; then
    ensure_release_tag
  fi
  if [[ -n "${app_build_pid:-}" ]]; then
    if ! wait "$app_build_pid"; then
      printf 'release: app build failed; log %s\n' "$app_build_log" >&2
      cat "$app_build_log" >&2 || true
      exit 1
    fi
    cat "$app_build_log"
    app_build_pid=""
  fi
  if [[ "$prepare_mode" == true ]]; then
    step "images: подготовить серверные образы по точному SHA"
    prepare_server_images
    step_done "images:prepare"
    step "app-attach: подписать обновление и загрузить в черновик"
    attach_app_to_draft
    step_done "app-attach:draft"
  fi
  step "ready: записать снимок готового кандидата"
  record_ready_state
  # The legacy one-run path still signs next to the deploy.  Preparation has
  # already signed into the draft and stops here, so nothing runs in the
  # background that the exit would cut off.
  [[ "$app_attached_ready" == true ]] || start_app_sign
fi


# -------------------------------------------------------------- step: deploy

if should_run deploy; then
  step "deploy: проверить готового кандидата"
  require_ready_state
  step_done "deploy:ready"
  step "deploy: предварительный прогон"
  decision_file="${decision_file:-$(ls -t .dev/release/decisions/*.decision.json | head -1)}"
  candidate_id="$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['candidate_id'])" "$decision_file")"
  evidence=".dev/ci-evidence/authoritative-${candidate_id}.json"
  ready_args=()
  [[ "$skip_ready_state" == true ]] \
    || ready_args=(--ready-snapshot ".dev/release/ready-${version}.json" --version "$version")
  infra/scripts/cd-remote.sh --dry-run --branch master \
    --candidate "$decision_file" --evidence "$evidence" \
    ${ready_args[@]+"${ready_args[@]}"} | tee /tmp/release-dry-run.log | tail -6
  grep -q '^deploy_result=dry_run$' /tmp/release-dry-run.log \
    || { printf 'release: dry run did not report deploy_result=dry_run\n' >&2; exit 1; }
  step_done "deploy:dry-run"

  if [[ "$deploy" != true ]]; then
    release_stop_requested=true
    finished_all="$(date -u +%s)"
    printf '\nrelease_result=stopped after=deploy version=%s total_duration_seconds=%s\n' \
      "$version" "$((finished_all - started_all))"
    cat <<EOF

Предварительный прогон чист. Дальше — выкатка в прод:
  scripts/release.sh ${version} --from deploy --deploy
EOF
    exit 0
  fi

  step "deploy: выкатка в прод"
  deploy_execute_started=true
  rm -f "$deploy_pass_record"
  if ! infra/scripts/cd-remote.sh --execute --branch master \
      --candidate "$decision_file" --evidence "$evidence" \
      ${ready_args[@]+"${ready_args[@]}"} | tee /tmp/release-deploy.log | tail -8; then
    record_deploy_measurements /tmp/release-deploy.log || true
    printf 'release: production deploy failed\n' >&2
    exit 1
  fi
  record_deploy_measurements /tmp/release-deploy.log || true
  grep -q '^deploy_result=pass$' /tmp/release-deploy.log \
    || { printf 'release: production deploy did not report deploy_result=pass\n' >&2; exit 1; }
  deploy_execute_passed=true
  record_deploy_pass
  step_done "deploy:execute"

fi

# ------------------------------------------------------------- step: publish

if should_run publish; then
  step "publish: тег, выпуск и подтверждение"
  resolve_publish_identity
  # A resumed run may reach this step without having opened the draft: the draft
  # and the tag are created together right after the preparation, and that only
  # happens when the source is known.
  if ! gh release view "$tag" >/dev/null 2>&1; then
    open_draft_release
    gh release view "$tag" >/dev/null 2>&1 \
      || { printf 'release: could not open the release draft %s\n' "$tag" >&2; exit 1; }
  fi
  ensure_release_tag
  if [[ "$with_app" == "true" && "$skip_ready_state" != true ]] && ready_snapshot_has_draft; then
    # The draft was signed during preparation.  Check it against the snapshot
    # once more right before it becomes public: a file changed since the deploy
    # check must stop the publication, not ship.  A retry after the release
    # already went public (the appcast step failed) checks the published files
    # instead: they must still be exactly the prepared ones.
    if [[ "$(gh release view "$tag" --json isDraft --jq .isDraft 2>/dev/null || true)" == "false" ]]; then
      release_assets_draft=false
      printf 'release_publish_retry=already_public tag=%s check=published_assets\n' "$tag"
    fi
    step "publish: сверить черновик с готовым кандидатом"
    require_deploy_pass
    require_ready_state
    step_done "publish:draft-check"
  fi
  if [[ "$with_app" == "true" && "$app_attached_ready" != true && -z "${app_sign_pid:-}" \
     && "$(gh release view "$tag" --json isDraft --jq .isDraft 2>/dev/null || true)" == "true" ]]; then
    start_app_sign
  fi
  if [[ -n "${app_sign_pid:-}" ]]; then
    step "publish: дождаться обновления приложения"
    if ! wait "$app_sign_pid"; then
      printf 'release: app update failed; log %s\n' "$app_sign_log" >&2
      cat "$app_sign_log" >&2 || true
      exit 1
    fi
    cat "$app_sign_log"
    app_sign_pid=""
    step_done "publish:app-attach"
  fi
  if [[ "$(gh release view "$tag" --json isDraft --jq .isDraft 2>/dev/null || true)" == "true" ]]; then
    release_publication_started=true
    gh release edit "$tag" --draft=false
    release_published=true
    printf 'release_published=%s\n' "$tag"
  else
    release_published=true
    printf 'release_publish=already_published tag=%s\n' "$tag"
  fi
  if [[ "$with_app" == "true" ]]; then
    app_archive="$root/apps/macos/.build/updates/GRAF-$version.zip"
    appcast_file="$root/apps/macos/.build/updates/graf-appcast.xml"
    step "publish: опубликовать подписанный appcast"
    infra/scripts/publish-appcast-remote.sh \
      --version "$version" --archive "$app_archive" --appcast "$appcast_file" \
      --source-sha "$source_sha"
    step_done "publish:appcast"
    bash apps/macos/Installer/Scripts/release-app-update.sh \
      --version "$version" --verify-feed-only "$version"
  fi
  decision_file="${decision_file:-$(ls -t .dev/release/decisions/*.decision.json | head -1)}"
  infra/scripts/release-candidate.sh attest "$decision_file" \
    --release-url "https://github.com/$(gh repo view --json nameWithOwner --jq '.nameWithOwner')/releases/tag/${tag}" \
    --release-sha "$source_sha" --operator "$operator" | tail -6
  step_done publish
fi

finished_all="$(date -u +%s)"
if [[ -n "$stop_after" ]]; then
  release_stop_requested=true
  printf '\nrelease_result=stopped after=%s version=%s total_duration_seconds=%s\n' \
    "$stop_after" "$version" "$((finished_all - started_all))"
else
  release_completed=true
  printf '\nrelease_result=pass version=%s total_duration_seconds=%s\n' "$version" "$((finished_all - started_all))"
fi
