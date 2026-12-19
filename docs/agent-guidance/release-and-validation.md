# Release And Validation

## Local Validation (manual fallback)

Use the feature `quickstart.md` first when working inside a Spec Kit slice.
For cabinet/settings changes, the shared selection can be inspected and run
locally before creating a PR:

```sh
infra/scripts/ci-local.sh --plan
infra/scripts/ci-local.sh --focused
```

The plan reads the existing Git diff and lists related groups, environment and
partial coverage without starting tests, Docker, an app, dependency installation
or network access. Focused uses an already prepared `apps/server/.venv` and
Node.js; prepare that checkout once with `uv sync --frozen --extra dev` from
`apps/server` if needed. It accepts dirty changes as local diagnostics, emits no
CI receipt and does not replace the exact-SHA GitHub check. Empty/unmatched
focused selection fails with guidance to the feature quickstart. Missing,
empty or skipped mandatory proof fails. The same map adds these checks to fast
while retaining its unit/changed/performance safety sets without repeating
mapped files. Mapping scope and validation: `specs/211-optimize-ci-cd/quickstart.md`.

The workstation does not run repository-wide CI automatically. For explicit
diagnosis or offline fallback, use one local lane:

```sh
# Optional bounded diagnosis or offline fallback.
infra/scripts/ci-local.sh --fast

# Optional broad local diagnosis, never authoritative release evidence.
infra/scripts/ci-local.sh --full
```

The lane is mandatory: a bare command exits before tests instead of silently
choosing evidence strength. `--fast` derives the changed paths from the merge
base with `GRAF_CI_BASE_REF` (default `origin/master` locally) and always remains bounded:
server, macOS,
infrastructure/tooling and documentation run their component checks; changed
server contract/integration files run focused. Calendar performance paths run a
focused required proof without changing the lane; a missing/renamed proof is
reported as partial instead of being passed to pytest. Deployment evidence runs
its dedicated secret/verdict scanner in fast. Shared/high-risk/unknown
paths or an unavailable diff report `coverage=partial` and
`next_gate=full_before_release` instead of silently starting the full suite.
Shared governance documents use the same partial marker, and the whitespace
stage covers both committed/working-tree changes and selected untracked files.
Canonical `changes/unreleased/F<digits>.yaml` and
`changes/releases/vYYYY.MM.DD.N/F<digits>.yaml` are metadata paths: adding the
required fragment or archiving it does not select infrastructure tests by
itself. Product and infrastructure changes still select their applicable tests.
The existing process preflight always runs, including clean PR/release
checkouts without `.specify/feature.json`; it validates unreleased fragments
and changed specifications. Archive validation remains in `prepare-release.sh`.
Fast is for iteration and PR feedback, never a release gate. Focused tests
remain the first check during implementation.

Strict PostgreSQL proofs that build their own disposable cluster run in the
parallel phase beside the shard workers. Only proofs that share the strict
database (`migrated_postgres_urls` or `postgres_advisory_lock`) stay in the
serialized strict phase; unknown or conflicting fixture closures remain strict,
and wall-clock-sensitive proofs keep the serial lane through
`serial_performance`.
The phase inventory still proves that the union of the phases equals the full
collected set, and the shard union proof is unchanged. The governance suite and
the runner contract suite run with four xdist workers (`pytest-xdist==3.8.0` in
the CI toolchain); a local environment without xdist runs the same suite
serially and prints `governance_tests_parallel=serial`, and on a hosted runner
the same fallback also emits a `::warning` annotation so a drifted toolchain pin
cannot pass unnoticed. The xdist probe must not be a `| grep -q` pipeline:
`ci-local.sh` runs under `pipefail`, where it fails with SIGPIPE.

Server API, schema, main application and committed-contract changes also select
the OpenAPI drift proof; template and copy changes select the copy-convention
and account-route proofs. These release blockers therefore fail on the pull
request with the same exact-SHA check instead of surfacing only in the release
run. The release gate still runs the complete suites.

GitHub requires `governance-fast`, `macos-pr` and `pr-metadata` for every PR.
Code and native results bind the exact head and checked base; metadata binds the
current description to the same identity. Local focused tests remain the normal
development loop. Local `ci-local.sh --fast` / `--full` are optional diagnostics,
not additional pre-PR gates. One complete GitHub `release-full` remains required
for the frozen release candidate.

For PR and `merge_group` runs, the workflow pins `GRAF_CI_BASE_REF` to the
event `base_sha` recorded in the receipt. Missing, invalid or unavailable bases
and a missing merge base fail before tests; moving `origin/master` cannot change
the selected diff. Manual dispatch retains a null event base and diagnostic
default selection, not PR/merge-group provenance. Server lint and compile run
once before selected server tests with the same commands and scope; a static
failure stops before those tests. Since F304 the code workflows no longer start on
title/body edits; the text-reuse path below remains only so that older runs in
release history still verify. Proven title/body-only edits run a cheap scope
step, trusted metadata and source-proof verification in the existing fixed-name
`governance-fast` and `macos-pr` checks. They do not enter code-job concurrency,
install test resources, repeat product tests or create new source receipts.
Scope and text-reuse tools come from the exact running workflow SHA in a
separate sparse checkout; Git still reads the exact primary PR head, including
older heads that do not contain the newer helpers. For a merged PR, text scope and reuse recover the checked base from the actual
linear squash/rebase history and retain the real merge SHA; advancing master
does not invalidate that immutable history. The fixed-name check passes only after verifying the latest actual source
execution for the exact PR/head/base, workflow and run attempt. A running source
may be waited on within the job's timeout; failure, cancellation, timeout,
missing/expired proof or an API error fails the text check without an older-success fallback.
Retarget, empty/unknown changes and code edits retain the complete applicable checks.

This reuse requires the workflow version selected by GitHub to contain the F211
cutover. Editing a historical merged PR can execute its older workflow, even
after master has advanced. Record closeout for such PRs in issue comments and
release evidence without editing their title/body. Do not weaken current-check
validation or claim that the newer workflow ran for a historical event.

The required metadata check uses `pull_request_target` from the trusted `github.workflow_sha`. The validator
runs in isolated Python; it only reads PR Git objects and never checks out or
executes PR code. Two API snapshots must agree on repository, PR, head/base/ref,
state/merge identity and title/body digest. Its separate concurrency cancels only
older metadata runs. A snapshot PASS is not atomic merge-time approval. API,
identity, history and policy errors fail; no stale event-text fallback exists.
Evidence contains identity/digests only and is retained for 90 days. A merged
PR's checked base comes from its exact linear squash/rebase history, rather
than today's master; closed/unmerged PRs are rejected.

The required `macos-pr` checks the exact diff conservatively. Swift build,
tests and ContractValidation run for native/API/cabinet/shared/unknown changes;
only proven independent paths can omit native execution. If the exact scope
requires native execution, a skipped execution fails the required check. Proven
title/body-only events retain the `macos-pr` required name and verify the actual
native source proof on Ubuntu. They never enter native execution concurrency,
including when a retarget check is already running. Verified text scopes are
excluded from source selection even while their result jobs are running, so
text checks neither become new source proofs nor wait on each other.

The three required contexts were activated on 2026-09-13 at 13:18:40 UTC,
after foundation PR #6987 merged as `a3f5f72e994e7872ee175ebafd9f7699a2d4ffca`.
Strict base freshness, app IDs and linear history remained enabled then; strict base
freshness was switched off on 2026-12-11 (F304, see «Выпуск одной командой»). The canonical
activation record is `.github/pr-check-policy.json`. Code receipts, native scope
and metadata artifacts are retained for 90 days. Before merging or accepting
closeout evidence, use the common current-check validator:

```sh
python3 scripts/validate-pr-checks.py --repository yshishenya/graf --pr <number>
```

It validates both the actual source proofs and the latest corresponding required
gate runs, including title/body runs. Each gate needs exactly one successful job
with its fixed required name. Source selection uses actual execution time/run ID
and attempt, never the latest success. Before PASS, it rechecks every selected
source and gate attempt as well as the current PR identity. It rejects missing,
expired, unsuccessful, stale or mixed-attempt proof, including a later failed
rerun of an older run ID. New governance artifacts include run ID and attempt.
The former artifact name is read only if the exact name is absent, the legacy
artifact is unique/unexpired and its internal run/attempt matches. A merged PR must match its actual squash
or linear-rebase history and final tree. Only PRs merged before the recorded
activation use historical combined evidence; old open PRs receive no exemption.
Release freeze/decision verifies the PR range after the latest published stable
GitHub Release; train input must cover that actual range. These operations read
existing results and do not execute product tests. The personal repository keeps
serial merges because native merge queue is unavailable.

For an iterative macOS-only failure, manually dispatch `macos-diagnostic` on
the exact SHA instead of rerunning `release-full`. It runs no server component
job (`server-static`, `server-phases`, `server-parallel`),
publishes no authoritative evidence and cannot approve a release. After the
macOS problem is resolved, the frozen candidate still needs exactly one complete
`release-full` with both server and macOS components.

After Feature 227 is merged and the operator has enabled the required checks,
the remote workflow must validate PR and `merge_group` target identity before
merge-queue enforcement. A synthetic merge SHA is provenance only; the release
candidate is frozen on the resulting exact `master` SHA.

For a batched release window, first resolve the latest published non-draft,
non-prerelease GitHub Release by `publishedAt`; its tag is the only valid base
for the included commit/PR range. A newer local tag or prepared changelog
heading is not a release. Create a metadata-only train manifest with
`infra/scripts/release-candidate.sh train-freeze`, then run
`train-validate <manifest> --current`. A train must include the synthetic
merge SHA, post-merge `source_sha`, included PRs, Feature IDs, receipt
references and the changelog digest. Freeze the linked candidate with
`freeze ... --train <manifest>`, run the one authoritative Full CI, and bind
that receipt with `train-attest <manifest> --candidate <candidate> --evidence
.dev/ci-evidence/authoritative-<candidate-id>.json`. Only the resulting
`*-go.json` train may be passed to
`decide ... --train <train-go>`. Every record is create-once; if `master` or
the changelog changes, validation fails and a new train must be frozen.

Use targeted tests during development, but do not replace the feature
quickstart or canonical GitHub gate with a narrow command when the change touches
shared behavior, privacy, auth, storage, infrastructure, user-facing flows,
UX/QA expectations, operations, release readiness, or shared code paths.

## Ready candidate (F302)

Подготовка и выкладка — два режима одного драйвера. После подготовки драйвер
пишет `.dev/release/ready-<версия>.json`: точный SHA, digest кандидата, решения
`go`, доказательства Full, ZIP и PKG macOS и идентичность среды подготовки.
Выкладка начинается с проверки этого снимка (`deploy:ready`) и отказывает без
production-действий, если вход изменился, исчез или снимку больше 24 часов.
`--skip-ready-snapshot` существует только для аварийного возобновления и
печатается в журнале. Прежний путь `<версия> --deploy` по-прежнему выполняет
подготовку и выкладку подряд.

Режим `prepare` дополнительно готовит серверные образы: `cd-remote.sh
--prepare-images` собирает оба образа для точного SHA на хосте выкладки в
отдельном временном worktree, не трогая сервисы, и возвращает их digest. Снимок
записывает эти digest в поле `images`. Выкладка не пересобирает образы: до любых
production-действий `cd-remote.sh` сверяет digest из снимка с кешем на хосте
(`release-images.py cache-status --expect`) и отказывает при расхождении. Если
снимок образов не содержит (старый путь или `--skip-image-prepare`), выкладка
ведёт себя как раньше и собирает образы в своей попытке, а журнал показывает
`images_source=build`.

Режим `prepare` также подписывает обновление приложения (Sparkle) и загружает
файлы в **черновой** выпуск: шаг `app-attach:draft`. Публичным при этом ничего
не становится. Снимок записывает digest каждого файла черновика в поле
`draft_assets`. Выкладка (`deploy:ready`) сверяет этот набор с черновиком на
GitHub и с локальными подписанными файлами и отказывает до production-действий
при лишнем, пропавшем или изменённом файле. Публикация идёт в прежнем порядке и
только после `deploy_result=pass`: повторная сверка черновика
(`publish:draft-check`), снятие черновика, затем appcast последним. Если
После `deploy_result=pass` драйвер пишет `.dev/release/deploy-pass-<версия>.json`
с точным SHA; без этой записи подготовленный черновик не публикуется, в том
числе при `--from publish`. `cd-remote.sh` перепроверяет снимок с
`--server-inputs-only`: файлы черновика сверяет сам драйвер. Если снимку больше
24 часов к моменту публикации, публикация отказывает и нужна новая подготовка.
Если выпуск уже стал публичным, а appcast или проверка ленты упали, повторный
`--from publish` сверяет со снимком файлы опубликованного выпуска и доводит
appcast без новой подписи.
Если `deploy:execute` начался и не прошёл, драйвер удаляет черновик (тег остаётся);
следующая попытка начинается с новой подготовки. Повторная подготовка не
подписывает заново, если черновик уже содержит полный набор для того же SHA.
С `--skip-ready-snapshot` черновик не принимается как готовый: публикация
подписывает обновление как раньше и отказывает, если в черновике другие байты —
тогда черновик удаляют вручную и запускают подготовку заново.

## Validation Lanes

Every change must record one risk/validation lane in the final response or PR.

- **Read-only investigation**: no tests required; report inspected sources and
  limits.
- **Docs-only / mechanical**: review the rendered wording or template diff; run
  a focused markdown/template check when one exists.
- **Tiny low-risk code**: run the focused test or lint command for the touched
  path. Add one small runnable check when the change adds non-trivial logic.
- **Active Spec Kit slice**: use `quickstart.md` and focused tests during
  development, then require GitHub `governance-fast`, `macos-pr` and `pr-metadata` on exact PR SHA. Local
  wide lanes are diagnostic/fallback only; release uses GitHub `release-full`.
- **Significant or high-risk feature**: run focused quickstart/domain checks
  and require GitHub `governance-fast`, `macos-pr` and `pr-metadata` on exact PR SHA before merge. A local
  broad diagnostic is optional when needed to investigate risk, not a second
  routine gate and not authoritative release evidence.
- **Release / deploy**: run the CD dry-run and execute only after the release
  gate is met and approved. The release operator runs exactly one authoritative
  Full CI for the frozen candidate before `decide`; `--execute` synchronizes the
  approved SHA and verifies/reuses that immutable evidence before remote
  production actions. It must not launch a second Full CI for the same candidate.
  Dry-run reports `local_ci=authoritative_full_required` until a validated candidate
  is supplied, then `local_ci=authoritative_full_reused`; this is the existing
  GitHub evidence gate, not another local test run.

Do not rerun full local CI after every small edit inside a slice. Accumulate
focused checks while developing, use required GitHub fast for PR feedback, and
rely on the full exact-SHA gate during the approved production deployment.

## Development-To-Release Workflow

Use this sequence for every batch of work. A release may happen rarely; the
validation boundary does not become weaker because several changes were
accumulated.

### 1. Local development

1. Start with the feature `quickstart.md` when one exists.
2. Run focused tests for the files and behavior being changed.
3. Push the branch and wait for all three required GitHub checks;
   local CI is a manual fallback only.

Focused local checks and required GitHub fast form the normal feedback loop.
Fast is not a release approval and does not replace the full lane for a release
candidate.

### 2. PR and merge

Перед отправкой PR проверь его описание локально на финальном SHA:

```sh
python3 scripts/validate-pr-metadata.py /path/to/pr-body.md \
  --feature-id scoped --scoped \
  --expected-sha <полный-40-символьный-SHA> \
  --title "<точный заголовок PR>"
```

Строка `Exact source SHA` в описании больше не обязательна и не сверяется (F304):
точный коммит уже записан в доказательстве проверки `pr-metadata`. Старую строку можно
оставить, после нового коммита править её не нужно.

Правка заголовка или описания запускает только `pr-metadata`. `governance-fast` и
`macos-pr` на правку текста не запускаются: их результат остаётся привязан к коммиту.
Смена целевой ветки PR тоже не запускает их сама — после неё нужен новый коммит или
ручной перезапуск проверок; до этого проверка перед слиянием отказывает из-за
несовпадения основы.

The PR must record the selected risk/validation lane, commands, result, and
commit SHA. The required `governance-fast`, `macos-pr` and `pr-metadata` GitHub checks must agree
on that exact SHA and checked base; local evidence may supplement it but cannot replace it. Do not
run full CI after every local edit or every small commit.

Before merging a significant or high-risk slice, required GitHub fast and the feature
quickstart must pass. If the change affects capture, privacy, auth, storage,
infrastructure, deletion, diagnostics, deployment, UX/QA expectations, or a
shared code path, focused tests alone are insufficient.

### 3. Release candidate

When the batch is approved for release, confirm the latest published GitHub
Release and prepare the CalVer release metadata before the final validation:

```sh
GRAF_RELEASE_OPERATOR=<release-operator> ./scripts/prepare-release.sh YYYY.MM.DD.N
```

`prepare-release.sh` queries GitHub and folds every later prepared-but-
unpublished changelog section and its archived fragments into this one release.
It fails closed when an entry has no matching fragment or one Feature ID has
multiple pending fragments; merge the duplicate fragments explicitly and rerun.

Review the changelog and release metadata, commit that release-prep change, and
use the resulting commit as the candidate. The full lane must run after this
step, because release metadata is part of what will be shipped.

The release operator may make one metadata-only follow-up commit after that
preparation when a release note must be corrected before freezing the candidate.
The source validator accepts this exception only once per release range, when the
commit has one parent and its subject identifies release notes. Its complete diff
may contain only `CHANGELOG.md` plus modified
archived fragments under one `changes/releases/vYYYY.MM.DD.N/` directory. The
fragment version must be newer than the latest published tag and equal the newest
release section in `CHANGELOG.md`; every feature in the release marker must have
a valid matching `F<id>.yaml` fragment with non-empty Russian summary and release
notes. Duplicate structural fields, changed headings or markers, old release
fragments, code paths, added/deleted/renamed files, credentials (including known
token prefixes) or other forbidden content are rejected. Structural fields
(`schema`, feature, issue, tasks and category) must be unchanged; only prose
fields may change. A failed content check is a no-go and requires a normal PR.
The exception does not add a PR to the train: the train still lists every merged
PR, and the metadata commit remains part of the exact source SHA and changelog
digest.

Freeze the exact release boundary before starting Full CI:

    infra/scripts/release-candidate.sh freeze \
      --sha <exact-HEAD-40-hex> \
      --features <feature[,feature,...]> \
      --operator <release-operator> \
      --output .dev/release/candidates/rc-<sha12>.json
    infra/scripts/release-candidate.sh validate \
      .dev/release/candidates/rc-<sha12>.json --current

\`freeze\` requires a clean checkout, records the exact HEAD and changelog
digest, and refuses to overwrite an existing candidate. It never creates a tag
or GitHub Release. Full evidence must include \`candidate_id\`,
\`authoritative_full=true\`, component SHA checks and artifact digests. Attach
that evidence to a separate immutable decision record:

    infra/scripts/release-candidate.sh decide .dev/release/candidates/rc-<sha12>.json \
      --evidence .dev/ci-evidence/authoritative-<candidate-id>.json \
      --calver YYYY.MM.DD.N \
      --output .dev/release/decisions/<candidate-id>.decision.json

`decide` validates the Full CI evidence, checks its candidate ID and exact SHA,
and writes a separate create-once decision record; it never overwrites the
frozen candidate. Only `go` from this decision record may proceed to tag/release
preparation. A failed, stale, interrupted or mismatched run produces `no-go`.
Changed HEAD or changelog, a failed/interrupted run, a component mismatch, or
skipped gates produces \`no-go\`; create a new candidate after correction.

After the GitHub Release is published, record the immutable link without
editing either the candidate or decision:

```sh
infra/scripts/release-candidate.sh attest \
  .dev/release/decisions/<candidate-id>.decision.json \
  --release-url https://github.com/<owner>/<repo>/releases/tag/vYYYY.MM.DD.N \
  --release-sha <exact-tag-commit-40-hex> \
  --operator <release-operator> \
  --output .dev/release/attestations/<candidate-id>.publication.json
```

The command resolves the repository from `origin`, queries GitHub to confirm
that the non-draft Release and tag exist, and verifies that the tag resolves
to the approved commit before creating a write-once attestation. The schema is
`infra/release/publication-attestation.schema.json`.

Download the successful GitHub artifact `graf-full-ci-<candidate-id>` and keep
its authoritative record only at
`.dev/ci-evidence/authoritative-<candidate-id>.json`. This is the sole path
accepted by `train-attest`, `decide` and production execution. The artifact is
create-once; never rename a local diagnostic receipt into this path.

The producer records the requested/start/end SHA, run identity, timestamps,
lane, commands, scope, skipped gates, component SHAs and artifact digests.
The record is written atomically and remains invalid for release if the target
SHA changes, a stage fails, or the run is interrupted. It contains metadata
only: never add logs, credentials, raw audio, transcripts or private paths.

Run the local full lane directly only for broad diagnosis:

```sh
infra/scripts/ci-local.sh --full
```

The local full lane is always diagnostic, even when `GRAF_CI_CANDIDATE_FILE` is
set. It never creates authoritative candidate evidence or a `release_ready`
result. The normal release path does not run a separate local preflight full;
GitHub `release-full` is the only authoritative Full CI source. After review
and merge, run the CD dry-run and pass the immutable decision record explicitly
to the execute step:

For a train-linked decision, `train-attest` and `decide` resolve the cited
GitHub run, require the successful `workflow_dispatch` execution of
`.github/workflows/release-full.yml` on the exact candidate SHA, and verify its
live `graf-full-ci-<candidate-id>` artifact.

```sh
infra/scripts/cd-remote.sh --dry-run --branch master
infra/scripts/cd-remote.sh --execute --branch master \
  --candidate .dev/release/decisions/<candidate-id>.decision.json \
  --evidence .dev/ci-evidence/authoritative-<candidate-id>.json
```

The execute step synchronizes and pins the exact SHA, then re-checks the
unchanged worktree/local/remote SHA immediately before remote production
actions. Production must already have the storage recovery binding described in
`docs/runbooks/storage-recovery-binding.md`; without it `--execute` stops with
`reason=storage_recovery_binding_unverified` before any migration runs. Release candidates and decisions are operator evidence and should
remain under the ignored `.dev/release/` path (or an explicit external evidence
directory). A direct full run prints `next_gate=full_diagnostic_only` when no
candidate is supplied; it remains available for diagnosis, but it is not the
authoritative release run.

### 4. Production gate

Run the dry-run first:

```sh
infra/scripts/cd-remote.sh --dry-run --branch <branch>
```

After explicit production approval, run:

```sh
infra/scripts/cd-remote.sh --execute --branch master \
  --candidate .dev/release/decisions/<candidate-id>.decision.json \
  --evidence .dev/ci-evidence/authoritative-<candidate-id>.json
```

For a production execution, pass the immutable decision record:

```sh
infra/scripts/cd-remote.sh --execute --branch master \
  --candidate .dev/release/decisions/<candidate-id>.decision.json \
  --evidence .dev/ci-evidence/authoritative-<candidate-id>.json
```

Для production `--execute` обязательно передаётся `--candidate
<candidate.decision.json>` (или задаётся `GRAF_RELEASE_CANDIDATE`). Скрипт
проверяет текущий SHA и changelog digest, затем допускает только decision
`status=go`; frozen/no-go/stale candidate блокируется до удалённых действий.

`--execute` requires a clean tracked-and-untracked worktree, synchronizes and
pins the SHA, verifies the candidate's immutable Full CI evidence digest, and
only then proceeds to the unchanged backup, migration/RLS, secret, deployment,
health, smoke and guarded rollback gates. It does not run a second Full CI for a
candidate that already has authoritative evidence.
`--skip-local-ci` is an incident exception only: it requires
`--skip-local-ci-evidence <json>` containing non-empty `reason`, `approved_by`
and `approved_at` fields. The evidence is machine-readable and must identify
the accepted risk; it never bypasses candidate, SHA or production gates.

### 5. Closeout

After a successful deployment, retain metadata-only evidence for the exact SHA,
full-CI result, deploy result, health/smoke checks, and rollback status. Update
the Russian changelog and create the matching CalVer tag and GitHub Release.
Do not claim a release is complete when full CI, smoke, notarization, or
rollback evidence is missing.

Before closing a feature umbrella, run the live feature inventory mode of
`scripts/validate-issue-closeout.py` with the feature label, umbrella number,
`tasks.md`, exact candidate SHA and `--require-release-full`. Close task-backed issues first with both
GitHub run URLs, close the umbrella last, then rerun without
`--allow-open-umbrella`.

### Ручная выкладка владельца (F304)

Когда владелец сам решил, что коммит master годится, выкладка не ждёт CI и не требует
доказательства полного CI:

```sh
scripts/deploy.sh --dry-run   # только проверить
scripts/deploy.sh             # выложить текущий master
```

Скрипт требует чистую ветку `master`, равную `origin/master`, и вызывает
`infra/scripts/cd-remote.sh --execute --manual`. Режим `--manual` нельзя смешивать с
`--candidate`, `--sha-proof`, `--skip-local-ci` и с восстановлением вперёд. Всё, что идёт на
сервере, остаётся: резервная копия, сборка образов, запуск, проверка работоспособности и
откат. Номер кандидата в записи выкладки выглядит как `rc-manual-<коммит>`, поэтому ручная
выкладка всегда видна. После успешной выкладки команда ставит тег и публикует GitHub Release с русскими заметками (`scripts/publish_manual_release.py`; для уже выложенного коммита: `python3 scripts/publish_manual_release.py <полный SHA>`). Ключ `--no-release` отключает публикацию.

Обязательные проверки PR сняты с защиты ветки `master` 2026-12-12 по решению владельца: они
по-прежнему запускаются и показывают результат, но слияние не блокируют. Защита до снятия
сохранена в `.dev/master-protection-before-20261212.json` (локальная копия владельца).

Раз в неделю сервер сам проверяет, что хранимая копия восстанавливается: таймер
`graf-restore-rehearsal.timer` (воскресенье 03:10 UTC) запускает
`infra/scripts/rehearse-restore-on-host.sh`. Скрипт берёт новейшую полную копию, восстанавливает
её во временные цели и удаляет их. Журналы лежат в `/var/log/graf-restore-rehearsal/`, последний
вердикт — в файле `last-result` (`pass` или `blocked`). Сбой виден как упавший юнит:
`systemctl status graf-restore-rehearsal.service`. Юнит работает от пользователя выкладки `yan` (репозиторий принадлежит ему, а git отказывает root). Ключи GitHub не нужны. Установка
(один раз, через sudo): скопировать `infra/systemd/graf-restore-rehearsal.{service,timer}` в
`/etc/systemd/system/`, выполнить `systemctl daemon-reload` и
`systemctl enable --now graf-restore-rehearsal.timer`.

### Полный CI для master: ночной и по запросу (упрощение от 2026-12-19)

С 2026-12-19 по решению владельца (30-дневный режим фокуса на продажи) workflow
`master-full` больше не запускается автоматически на каждый `push` в `master`.
Он запускается:

- раз в сутки ночью по расписанию (`0 2 * * *` UTC);
- вручную (`workflow_dispatch`) перед плановым выпуском;
- автоматически через `scripts/ship.py`, который при отсутствии готового
  `rc-sha-<коммит>` сам запускает `release-full.yml`.

Вспомогательные `ci-retry.yml` и `full-failure-report.yml` переведены в ручной
запуск (`workflow_dispatch`), чтобы не создавать лишний шум в Actions.

Рекомендуемый ритм серверных выпусков — 1–2 раза в неделю (плюс срочные
хотфиксы). Отдельный продакшен-деплой только ради обновления `CHANGELOG.md` не
выполняется.

- Красный `release-full` на коммите master перед выпуском чинится обычным PR.
- Если master ушёл вперёд раньше, чем запуск `master-full` стартовал, запуск
  пропускается (`master_full=superseded`).
- `scripts/ship.py` и `scripts/publish_manual_release.py` проверяют статус
  авторитетного `release-full` для точного SHA.

### Выпуск одной командой (F304)

Серверный выпуск текущего коммита master:

```sh
scripts/ship.py            # проверки и пробный прогон, production не затрагивается
scripts/ship.py --deploy   # то же, затем выкладка в production и публикация
```

Команда выполняется из чистого checkout ветки master, совпадающего с `origin/master`.

1. Берёт полный CI этого коммита с ключом `rc-sha-<коммит>`. Идущий запуск ждёт,
   отсутствующий запускает, упавший не принимает никогда. Собственного полного CI выпуск
   не запускает, повторного на тот же коммит не бывает.
2. Номер версии — следующий свободный за сегодня (UTC), не раньше уже занятых номеров.
   Заметки собираются из фрагментов
   `changes/unreleased/`, появившихся или изменённых после предыдущего выпуска. Отдельного
   PR подготовки нет: выкладывается ровно тот коммит, который прошёл проверку.
3. `cd-remote.sh --dry-run`, затем `--execute` с входом `--sha-proof`. Сценарий выкладки сам
   сверяет запись решения, доказательство и байты артефакта на GitHub; расхождение
   блокирует выкладку до любых действий на сервере.
4. Только после `deploy_result=pass` ставится тег и публикуется выпуск GitHub.

Если команда прервалась после успешной выкладки, повторный `scripts/ship.py --deploy` не
выкладывает заново, а только доводит публикацию — даже если master уже ушёл вперёд. Номер
версии проверяется на занятость до выкладки: тег в этом checkout и на GitHub не должен
указывать на другой коммит, а выпуск GitHub с этим номером не должен быть черновиком или
предварительным. Номер считается свободным, только если GitHub сам ответил, что выпуска
нет; ошибка запроса останавливает команду до выкладки. Опубликован ли выпуск, решает
GitHub, а не местная запись о выкладке: запись уже опубликованного выпуска команда
дописывает сама и следующий выпуск не задерживает.
Сразу после слияния команда ждёт запуск, который стартует `master-full`, и не создаёт
второй.

Вход `--sha-proof` проверяет полный CI коммита. Доказательства проверок отдельных PR,
которые сверял прежний путь, здесь повторно не сверяются: их обязательность обеспечивает
защита ветки, а объединённый результат — полный CI самого коммита.

Сбой исполнителя GitHub не должен отнимать время человека. Бывает, что GitHub отменяет
задание, так и не выдав ему исполнитель («The job was not acquired by Runner»). Тесты при
этом не запускались, но проверка красная. Такие задания перезапускаются сами:

- полный CI коммита master — задание `watch` в `master-full` следит за запуском до конца и
  перезапускает только потерянные задания; `ship.py` делает то же, если застал сбой
  раньше. Решение принимает общий помощник `scripts/release_ci_retry.py` (исполнитель не
  выдан, остановлен или потерял связь). Итог `master-full` зелёный или красный вместе с
  полным CI коммита — это и есть состояние master;
- проверки PR (`governance-fast`, `macos-pr`, `windows-pr`) — workflow `ci-retry` и
  `scripts/retry_lost_jobs.py` (только «исполнитель не выдан»).

Везде не больше двух повторов на запуск и только упавшие задания. Ошибка теста, отмена
человеком, замена запуска новым коммитом и неясная причина не повторяются никогда.

Проверка macOS в PR не запускается, если правка касается только `scripts/`, `infra/scripts/`,
`tests/governance/`, документов и фрагментов журнала: сборка приложения их не читает. Файлы
`scripts/check_notification_retirement.py` и `infra/scripts/dev-harness.sh` читает, поэтому их
правка проверку запускает. Список охраняет тест `tests/governance/test_pr_scope.py`: он
сканирует исходники приложения и падает, если те начали читать что-то ещё из этих каталогов.
Полная проверка macOS по каждому коммиту master остаётся.

Выкладка не зависит от связи с сервером. Сценарий на сервере запускается отдельным
сеансом и пишет ход в журнал `.git/graf-deploy-logs/<номер запуска>.log`; обрыв SSH его не
останавливает. Локальная сторона (`infra/scripts/remote-deploy-session.sh`) держит связь
короткими проверками, при обрыве печатает `deploy_connection=lost`, подключается заново и
дочитывает итог из журнала (`deploy_connection=restored`). Если связь не вернулась за
отведённое время, команда завершается отказом `deploy_connection_lost_result_unknown` и
называет файл журнала: выкладка на сервере при этом доходит до конца или откатывается сама,
а повторный `scripts/ship.py --deploy` доводит публикацию. Остальные отказы:

- `deploy_connection_lost_before_start` — сервер ничего не начинал;
- `deploy_connection_refused` — сервер отказал во входе (ключ, смена ключа сервера); ждать
  бесполезно, команда останавливается сразу и показывает ответ SSH;
- `deploy_run_ended_without_result` — выкладка на сервере оборвалась, не записав итог
  (перезагрузка, нехватка памяти). Команда печатает журнал; состояние сервера проверяют
  вручную, а незавершённую попытку закрывают штатным восстановлением.

Общее ожидание после обрыва ограничено 45 минутами (`GRAF_DEPLOY_WAIT_SECONDS`). Журналы
старше 30 дней сервер удаляет сам. Режимы `--forward-*` отдельным сеансом не запускаются:
для них связь считается потерянной после пяти минут тишины.

Журнал изменений после выпуска дополняет отдельная команда; выпуск она не задерживает:

```sh
scripts/ship_changelog.py           # показать, что изменится
scripts/ship_changelog.py --apply   # изменить рабочий каталог, затем обычный PR
```

Для каждой выпущенной версии, которой ещё нет в `CHANGELOG.md`, команда добавляет раздел из
фрагментов, изменившихся между предыдущим тегом и тегом версии, кладёт эти фрагменты в
`changes/releases/<версия>/` ровно в том виде, в каком они были выпущены, и убирает из
`changes/unreleased/` фрагмент, текст которого уже лежит в архиве. Команду можно запускать
разом за несколько выпусков. Заметки самого выпуска всегда есть в выпуске GitHub.

Ветка PR не обязана быть на самом свежем master: требование строгой основы в защите ветки
снято 2026-12-11. Раньше каждое слияние делало остальные PR устаревшими и заставляло их
обновлять и проверять заново. Обязательные проверки на точном коммите PR, линейная история
и закрытые обсуждения остались. Смысловой конфликт двух PR, каждый из которых зелёный по
отдельности, ловит полный CI коммита master сразу после слияния; такой красный master
чинят немедленно обычным PR.

Обновление приложения macOS в такой выпуск не входит. Оно выпускается реже и пока идёт
прежним путём `scripts/release.sh`. Прежний путь целиком остаётся рабочим до приёмки
нового (три выпуска подряд).

### Full CI decision rule

Use this rule when deciding whether to spend the longer run:

- local edit: focused check;
- ready slice or PR: required GitHub `governance-fast`, `macos-pr` and `pr-metadata` on exact PR SHA;
- release candidate: reviewed and merged exact SHA;
- approved production execution: `cd-remote.sh --execute` verifies the one
  authoritative Full CI evidence record after synchronization and before remote
  actions;
- direct `--full` before execute: diagnostic only and not a release attestation.

При неудаче `release-full` драйвер может сам выполнить `gh run rerun <id> --failed` не более двух раз. Он ждёт завершения всего запуска и сверяет запись резервации с кандидатом, SHA и номером запуска. Допустимы только три причины GitHub: раннер не выделен, получил сигнал остановки или потерял связь с сервером. Если сводная задача упала вслед за компонентом, допустим лишь её отказ на шаге проверки результатов компонентов. Ошибка проверки самого доказательства повтор не разрешает. Тестовая ошибка, отмена запуска, смешанная причина или неполные сведения останавливают выпуск. Сбой запроса повтора не приводит ко второй отправке вслепую. Новый кандидат не создаётся; правила проверки доказательства не меняются.

В `.dev/release/driver-<версия>.log` сохраняются события драйвера и коды причин. Содержимое сторонних команд остаётся только в терминале. В `.dev/release/release-timing-<версия>.json` хранятся длительности шагов, число и длительность наблюдавшихся попыток CI. Это время ожидания на машине оператора, а не раздельные замеры очереди и работы раннера. При продолжении выпуска записи дополняются. Недоступность диагностики не меняет исход выпуска.

An interrupted run is not a passing full-CI result.
Focused tests and the fast lane must not be counted as full CI in release
evidence. Only the load-sensitive p95 threshold may become an expected
report-only result on unrelated shared-host runs; functional assertions,
collection/setup/database/import failures always remain hard. Calendar matching
changes, an explicit controlled run, or a synchronized-master full fallback set
the timing threshold to required.

## Public macOS Signing And Migration

The active public macOS path is Developer ID-only. A releasable app uses
`Developer ID Application`, a published package uses `Developer ID Installer`,
and both artifacts require Apple notarization, stapling and Gatekeeper
acceptance. Set `GRAF_REQUIRE_PUBLIC_UPDATE_TRUST=1` for the public candidate;
the builder and validator must fail closed before public files or the appcast
change when an identity is local, self-signed, ad-hoc, owner-only or missing.

The installer gate also covers the payload: `validate-pkg-payload.sh` expands the
final PKG and requires `stapler validate` and `syspolicy_check distribution` on
the `GRAF.app` **inside** it. `v2026.11.17.1` does not satisfy this, because the
builder creates the PKG before the app is stapled; the next candidate must build
the PKG from the already stapled app.

The current published reference is `v2026.07.26.8`: it passed Apple
notarization, stapling, Gatekeeper assessment and a real Developer ID →
Developer ID Sparkle update from `2026.07.26.7`. Use the [release note](../releases/v2026.07.26.8.md)
and [production receipt](../deployments/2brain-rec/release-v2026.07.26.8.md)
as the evidence template for the next release.

The published `v2026.07.26.6` is a one-time migration bootstrap from the
historical local/self-signed predecessor. Validate that transition with
`apps/macos/Installer/Scripts/validate-developer-id-bootstrap.sh` and install
the notarized `.pkg` manually. The migration validator forbids an update ZIP
and appcast; keep the live appcast unchanged for this step. After that manual
installation, use the ordinary `validate-app-updates.sh` path only with a
Developer ID predecessor and candidate, preserving bundle ID, team identity,
designated requirement, feed URL and Sparkle trust generation.

`build-trust-bootstrap.sh` and `validate-manual-update-bootstrap.sh` concern
Sparkle Ed25519 trust-generation custody/rotation. They are not Apple
code-signing migration tools. Local/self-signed/ad-hoc commands may remain in
historical receipts or disposable fixtures for negative tests, but are never a
public release fallback.

Sparkle update signing is also local-only. The active signer remains in the
named macOS Keychain account and is never exported to GitHub or a temporary key
file. Follow `docs/agent-guidance/macos-notarization.md` and run
`apps/macos/Installer/Scripts/sign-graf-app-update-local.sh` only from the clean
exact release tag on current `origin/master`.

### The app release runs beside the server train, not after it

The macOS build, notarization and Sparkle signing stay local and never export
signing keys. The release driver then publishes the already signed archive and
appcast through `infra/scripts/publish-appcast-remote.sh`: the archive is
installed first, `graf-appcast.xml` is replaced last, the previous feed is kept
for rollback, and a repeated identical publication is a no-op. There is no
manual owner copy step in the normal release path. The one-time Developer ID
migration above remains manual and never changes the live appcast.

`scripts/prepare-release.sh` touches release metadata only; the release driver
owns the final remote publication after deploy and its live-feed verification.

Measured on this workstation for `2026.09.17.1` from the retained release state
under `apps/macos/.build/`. Rows marked "measured" come from artifact
modification times, which the helpers write in a fixed order; the build rows are
bounded that way rather than timed by the builder itself.

| Phase | Measured | Note |
| --- | --- | --- |
| `swift build` arm64 release | 8 min 46 s | longest local step; bounded by the fixed build-start marker |
| `swift build` x86_64 release | 55 s | warm, after the arm64 build |
| packaging, signing, `pkgbuild`/`productbuild` | 9 s | |
| notary input preparation | 21 s | stored submitted copies |
| Apple notarization wait | 55 s | external; 49 s on the previous attempt |
| stapling and trust validation | 9 s | `stapler` + `spctl` |
| Sparkle signing, appcast, draft upload | ~4 min 30 s | upper bound; includes GitHub input download on a cold cache |

Apple waiting is about a minute per release, so the critical path is local work
and GitHub transfer, not Apple. `release-full` measured 17 min 54 s for the
server release (`docs/current-product-status.md`), so server alone is the longer
of the two lanes.

The overlap that matters: `--phase prepare` needs only the clean frozen commit,
and `--phase publish` needs only the published tag. Neither needs the server
release to finish, so both app phases can run beside the server train instead of
after it. Run in series the two gates add up; run this way the app is already
notarized and Gatekeeper-checked when the server side finishes.

```sh
# terminal 1 — start with the frozen commit, before the server train finishes
sh apps/macos/Installer/Scripts/release-app-update.sh \
  --version YYYY.MM.DD.N --phase prepare
# publish the commit and tag, and let the server release train run
sh apps/macos/Installer/Scripts/release-app-update.sh \
  --version YYYY.MM.DD.N --phase publish --verify-feed YYYY.MM.DD.N
```

The entrypoint prints a measured duration per phase, so the next release is
planned from real numbers instead of estimates. Its final publication step
replaces the live appcast only after the signed archive is safely present on the
same host; the replacement is atomic and rollback-safe.

Server CD preserves an existing regular, nonempty runtime `graf.pkg`; its
public-download smoke verifies those preserved bytes. Only an absent runtime
file uses the tracked package for initial installation and rollback. Publish
new macOS packages through the runtime directory as specified in
`macos-notarization.md`, keeping the tracked source tree clean. Public static
version URLs use file identity to invalidate the bounded hash cache when the
canonical package is atomically replaced.

## Dependency Updates

Use the latest stable dependency versions by default. Before adding or updating
dependencies, refresh the package index with the project package manager instead
of relying on memory or old lockfile state.

For the server app:

- update `apps/server/pyproject.toml`, `apps/server/uv.lock`, and
  `apps/server/constraints.txt` together when runtime dependencies change;
- regenerate `apps/server/constraints.txt` from the lockfile so the production
  Docker image installs the same validated runtime package set without dev
  tools;
- run `uv lock --upgrade` and `uv tree --outdated` to prove whether direct
  dependencies are current;
- avoid prerelease versions unless the user explicitly accepts that risk;
- keep an older pin only with an adjacent reason, owner, and recheck trigger.

Runtime dependency upgrades are significant maintenance when they affect backend
frameworks, auth, storage, database, infra, or shared behavior. Use the relevant
Spec Kit lane, run focused checks locally and require GitHub `governance-fast`
on exact PR SHA before merge. Local wide fast is diagnostic/fallback only.
The fast result remains bounded and requires the separate exact-SHA
full gate before release.

## Production Deployment And Smoke

Deployment is remote-first and gate-driven:

```sh
infra/scripts/cd-remote.sh --dry-run
infra/scripts/cd-remote.sh --execute
```

Only run `--execute` when the release gate is met. Production deploy/smoke work
must preserve:

- clean tracked-and-untracked working tree;
- branch/ref sync with the intended remote;
- pinned commit SHA;
- backup evidence for the deployed SHA in every release, plus the recurring
  restore rehearsal that proves a backup can actually be restored;
- secret scans;
- health checks and smoke evidence;
- a repeated Temporal and processing-worker readiness check after the smoke
  test: the containers are the same, but the smoke test runs a real upload and
  a real processing workflow on them, so this second observation is what
  catches a crash, restart or unhealthy state introduced by that work;
- metadata-only evidence.

Use the exact production sequence:

1. Merge reviewed PRs, then start from a clean checkout of the intended branch
   synced with `origin/<branch>`.
2. Run `infra/scripts/cd-remote.sh --dry-run --branch <branch>`.
3. Obtain explicit user approval for production.
4. Run `infra/scripts/cd-remote.sh --execute --branch <branch> \
   --candidate .dev/release/decisions/<candidate-id>.decision.json \
   --evidence .dev/ci-evidence/authoritative-<candidate-id>.json`. It verifies the immutable
   Full CI record on the pinned commit before remote backup, migration,
   deployment and smoke checks.

`--skip-local-ci` bypasses the local Full CI invocation only; it does not bypass
production gates. It is reserved for an explicitly approved incident response
with machine-readable `--skip-local-ci-evidence <json>`; it is never a normal
speed optimization.

Batch small validated changes into an intentional release candidate when that
reduces repeated release overhead. Two planned release windows per day are a
useful operating rhythm, not a hard gate; an explicitly marked hotfix remains
available when production risk requires it.

### Четыре послевыкладочные проверки (F307)

После успешной выкладки сервер сам выполняет четыре проверки на синтетических
данных: `automatic_retry`, `backfill_inventory`, `range_playback`,
`normalization_cleanup`. Каждая печатает ровно `<имя>_result=pass|fail|not_applicable`
и `<имя>_reason=<код из закрытого списка>`, плюс `post_deploy_checks_seconds` и
`post_deploy_checks_result`. Строки `required_post_deploy` больше не выводятся.
Исполнитель — `infra/scripts/run-post-deploy-playback-checks.sh`
(`--prepare` до открытия обработки, `--verify` после `deployment_complete=1`,
`--cleanup` при откате или обрыве). Правила и коды — в
`specs/307-post-deploy-playback-checks/contracts/post-deploy-output.md`.

- Данные боевой базы только читаются; пишется лишь синтетическая запись с
  собственной очисткой (как в штатном smoke). Бюджет самих проверок — 60 с на обычном пути;
  жёсткий потолок (зависание) — (50 + 3) + (55 + 3) = 111 с; очистка остатка в начале подготовки входит во время проверок; замеры — шаги
  `post_deploy_prepare` и `post_deploy_verify`. Нужен `python3` не старше 3.9 на хосте.
- Если проверка упала, смотри закрытые строки `post_deploy_prepare_failed_steps=` и
  `post_deploy_failed_steps=<подшаг>:<код>`; текст ошибок в журнал не попадает.
  Остаток прежнего запуска убирает `run-post-deploy-playback-checks.sh --cleanup`.
- Пределы: `normalization_cleanup=pass` не доказывает работу
  `cleanup_unpublished_normalization_attempts` на реальной попытке (это тесты F290);
  загрузка синтетической записи запускает обработку так же, как штатный smoke.
- Сбой любой проверки: выкладка остаётся (автоматического отката нет), печатается
  `deploy_result=pass_with_failed_post_deploy` и код выхода 1. `ship.py` и
  `release.sh` принимают только точный `deploy_result=pass`, поэтому публикация
  выпуска не происходит; `release.sh` убирает черновик выпуска при коде 1.
- Что делает оператор после сбоя: прочитать `*_reason`, устранить причину и
  повторить `scripts/deploy.sh`; если выкладка уже верна, а нужен только выпуск —
  `python3 scripts/publish_manual_release.py` после ручной проверки причины.
- `not_applicable` допустим только с причиной (`no_backfill_run_recorded`).

### Restore rehearsal cadence

The restore rehearsal restores the whole Postgres dump and the whole object
store into disposable targets. It no longer runs inside every release, because
it dominated release time; the release still creates and reports its own fresh
backup and blocks without one. The rehearsal now runs weekly and on demand:

- `.github/workflows/backup-restore-rehearsal.yml` — schedule (Mondays 03:17
  UTC) and `workflow_dispatch`;
- `infra/scripts/rehearse-restore-scheduled.sh --dry-run|--execute` — the same
  check from a workstation, rehearsing the newest backup under
  `/opt/projects/2brain-rec/backups/` unless `--backup-reference` names one.

Backup retention is a separate operator job: `infra/scripts/prune-rec-backups.sh`
(dry-run default, `--execute` explicit, root `TWOBRAIN_BACKUP_ROOT`) and
`graf-rec-backup-prune.timer`. It deletes only dated GRAF backup directories
older than the configured window and never the newest copy. Install/disable and
rollback are documented in `docs/runbooks/backup-retention.md`.

CI has no production host access: every job runs on GitHub-hosted runners, no
workflow uses SSH and Actions holds no deploy key. The scheduled job therefore
fails closed with `reason=production_host_ssh_secret_missing` and prints the
manual command until `PROD_SSH_HOST`, `PROD_SSH_USER`, `PROD_SSH_KEY` and
`PROD_SSH_KNOWN_HOSTS` exist. A failing weekly run means the restore proof is
missing; treat it as a blocked rollout trigger, not as noise.

### Release-train checklist

- [ ] Release window, owner and included Feature IDs are recorded.
- [ ] Each included PR has fast evidence on its own exact SHA.
- [ ] \`prepare-release.sh YYYY.MM.DD.N\` assembled fragments and passed CalVer,
      Russian notes, compatibility, limitations and rollback review.
- [ ] \`release-candidate.sh freeze\` produced one immutable candidate manifest.
- [ ] Exactly one authoritative Full CI identity passed for that candidate;
      stale, cancelled, ambiguous and skipped-gate results do not qualify.
- [ ] Candidate SHA and changelog digest are unchanged after Full CI.
- [ ] CD dry-run passed; production execute and tag/GitHub Release wait for
      explicit approval.

## Changelog

Maintain `CHANGELOG.md` in the repository root, but do not make it a parallel
agent write target. During feature work each agent owns one
`changes/unreleased/F<feature-id>.yaml` fragment. The release operator alone
assembles fragments into `[Unreleased]` while freezing a release candidate.

Every implemented feature slice that changes behavior, architecture, UX, QA
expectations, operations, or release readiness must update its fragment before
merge. The fragment must contain a category, Russian summary, Feature ID,
issue/task links, compatibility impact and known limitations. The root file is
updated only by the release operator, preserving one writer and conflict-free
parallel work.

The release operator bases the batch on the latest actually published GitHub
Release. Prepared sections without a published non-draft, non-prerelease
Release are still unreleased and are folded into the next CalVer section.

Keep entries grouped by:

- `Added`
- `Changed`
- `Fixed`
- `Security`
- `Docs`
- `Ops`

Include feature, issue, or task references when available.

## Legacy Definition of Done

Every feature and PR must include a `Legacy Impact` classification (`remove`,
`retain-with-exception` or `untouched`). New aliases, fallback names, flags,
dependencies, fixtures, tests or documentation that preserve an old path are
not accepted. A compatibility exception must name an owner, expiry date,
removal trigger, risk, validation and retirement task. The release gate checks:

```text
legacy_new=0
unowned_legacy=0
expired_exceptions=0
```

Existing migrations, Temporal history, Sparkle/client compatibility and other
production boundaries are retired in separate features with cutover and
rollback evidence; this rule does not authorize mass deletion.

## Versioning

Every release must have a version tag, a GitHub Release, and a human-written
Russian changelog entry. Do not ship a release from a floating branch name or
from a tag that has no release notes.

Use this versioning policy:

- Product apps, deployed services, and release-train bundles use Calendar
  Versioning: `vYYYY.MM.DD.N`, where `N` starts at `1` and increments for
  multiple releases on the same day. Example: `v2026.06.18.1`.
- Libraries, CLI tools, reusable Spec Kit extensions, bootstrap wrappers, and
  anything consumed as a dependency use Semantic Versioning:
  `vMAJOR.MINOR.PATCH`.
- Use SemVer `MAJOR` for breaking API/CLI/workflow compatibility changes,
  `MINOR` for backward-compatible features or new capabilities, and `PATCH` for
  fixes, docs, reliability, or operational quality improvements.
- Do not put a descriptive slug in the stable tag. A tag such as
  `v2026.06.18.1-release-rules` is harder to sort and may be interpreted like a
  prerelease by tooling. Put the readable postfix in the GitHub Release title
  instead, for example `v2026.06.18.1 - release-rules`.
- Use prerelease suffixes only for real prereleases: `-alpha.N`, `-beta.N`, or
  `-rc.N`.
- If a repository already has a published versioning scheme, do not switch it
  silently. Document the migration in `CHANGELOG.md`, explain why the old scheme
  no longer fits, and make the next release notes explicit.

Product release command:

```sh
GRAF_RELEASE_OPERATOR=<release-operator> ./scripts/prepare-release.sh YYYY.MM.DD.N
```

For example:

```sh
GRAF_RELEASE_OPERATOR=<release-operator> ./scripts/prepare-release.sh 2026.06.18.1
```

Use `patch`, `minor`, or `major` only in repositories that are intentionally
still using SemVer. In a CalVer product release train, pass the full version
explicitly so the date and same-day release counter are deliberate.

Then review `CHANGELOG.md`, commit release prep, create the matching tag, and
push the branch and tags only when the user approves the release action.

## Release Notes

Каждый GitHub Release должен быть написан простым русским языком:

- не смешивай русский текст с английским инженерным жаргоном, кроме буквальных
  названий продуктов, команд, тегов, файлов, протоколов и внешних сервисов;
- пиши для пользователя, а не для внутренней команды разработки;
- избегай внутренних терминов вроде payload, fixture, dependency,
  status/reason, review surface, metadata-safe или benchmark.

В каждом GitHub Release должны быть:

- что изменилось, простыми словами;
- влияние на совместимость или миграции;
- чем проверяли релиз;
- ссылки на запросы на слияние и задачи, если они есть;
- заметки про выкатку, откат или эксплуатацию, если это важно;
- явные ограничения и следующая работа.

## Git Safety

- Never reset or discard user changes.
- Do not commit generated build outputs, secrets, or unrelated changes.
- Spec Kit documentation auto-commits may run only through user-approved Spec
  Kit hooks.

## Evidence Safety

Evidence must be metadata-only unless a spec explicitly allows more. Do not
commit raw audio, transcript text, credentials, tokens, signed URLs, passwords,
live local paths, private screenshots, private meeting content, or real account
identifiers.

## F301 trial selection, shadow run and flaky register

The F301 selection map is trial-only. It is enabled by `GRAF_CI_F301_SELECTION=1`
and never changes the default `governance-fast` set: it only adds proofs and
keeps the existing groups, strict database isolation and PostgreSQL
requirement. Do not enable it in a required check before the paired measurement
(20 comparable PRs per side; absolute p95 ≤ 32.6 min and ≤ +5 min) and a
successful shadow period.

`.github/workflows/governance-fast-shadow.yml` is manual-dispatch only. It runs
the trial path, uploads a measurement log, has no required check name, produces
no release receipt and cannot change the real decision. Its failure is data,
not a gate failure.

`scripts/flaky_test_register.py` records confirmed flaky tests without
quarantining them. A failure resets the consecutive-success counter; a record
reaches `verifying` only after 50 consecutive passes and can be marked
`observed` only with a recorded cause. The register never exempts a test from a
release gate.

The pinned resource set (`infra/ci/resources/`) remains deferred: the manifest
is empty until a trusted acquisition records real versions, sizes and SHA-256
values, and consumers must not switch to it earlier. Until then the existing
download-based preparation remains in force and its failures are not hidden.

`scripts/release.sh prepare <версия>` выполняет только подготовку: заморозку,
единственный `release-full`, решение `go` и снимок готового кандидата, без
production. Отчёт `scripts/release_metrics.py` печатает `driver_phase` с
раздельными `prepare_seconds` и `deploy_seconds`, чтобы быстрая выкладка за
медленной подготовкой не выглядела быстрой.
