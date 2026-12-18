# Implementation Plan: Быстрый и доказуемый CI/CD

## Active A4 — 2026-09-13

**Lane**: high-risk CI/governance. **Branch**: `codex/211-delivery-optimization`.
**Authority**: user requests completion of the delivery optimization program; validated implementation and the necessary delivery steps are in scope. Research for later trust/artifact changes is separate from this first code slice.
**Constitution pre/post-design**: compatible with 7.0.0, no principle amendment. Product data, permission, release identity and deployment safety remain unchanged. No real app launch is needed for A4's runner contracts.

1. Reorder the two existing lint/compile commands in `.github/workflows/release-full.yml` before `pytest -q tests/governance` and before PostgreSQL. Keep the same commands, all other commands, the shell failure boundary and authoritative aggregation. Extend the existing validator only for the new ordering invariant; prove actual workflow shell with stub commands and failures.
2. In `infra/scripts/ci-local.sh`, remove the two infra-owned CI contract paths from `changed_server_tests` when `has_infra=1`. Reuse the existing deduplication loop; the existing `CI contracts` stage remains the sole owner, with its original failure propagation. No general cache, parser, scheduler or extra test framework.
3. Make CD dry-run say `authoritative_full_required` without candidate and `authoritative_full_reused` for a validated candidate. Keep incident text and all execute gates. Mark nearby historical documentation as historical without rewriting recorded evidence.
4. Add only focused regression cases to `test_ci_cd_contract.py`; use its existing runner fixture. Run both CI contract files and the affected workflow validator/self-test, Bash syntax, Ruff, actionlint and Spec Kit checks once after the slice is complete.
5. Review/converge, record actual results, publish a reviewed PR with exact-SHA GitHub fast. No claim that this small slice reduces the 33-minute successful PostgreSQL phase; E02/E03 own that measured work.

Full program work remains tracked by subsequent tasks, not silently declared complete by this slice. The current research covers resource/fixture minimization, trusted PR metadata/macOS checks, images and packaging.


## Active follow-up A3 / E01 — 2026-09-12

**Anchor**: F211, `codex/211-behavior-test-selection`, base `ad71f2ce4db68d846d7c333213961c5f5f7d5e89` (current master verified by GitHub). A1/A2 merged in #6851; #6845/#6850 closed. Historical text below is preserved as evidence, not current status.
**Lane**: high-risk CI/governance, active Spec Kit continuation. US7, FR-025–030, SC-014–015. Requirements review, analyze and task ownership precede code. Local implementation/tests completed; after validation the user authorized the implementation commit and publication of a PR ready for release inclusion on 2026-09-12. Merge and release gates remain separate.
**Constitution check before/after design**: compatible with version 7.0.0; no principle amendment, product/source/data/secret/publication change. Existing exact-SHA, release-full, deploy and macOS gates remain. No application install or full diagnostic is needed for selector acceptance.
**Tooling**: Bash/Git/Python stdlib and existing pytest/Node. The shared Specify is 1.0.6 but this checkout pins 1.0.1; isolated ignored installation at the pinned commit passes `speckit-bootstrap . --doctor --frozen`. Generated files and lock stay unchanged.

### Smallest shared selection

1. Keep existing `merge_base_commit`/`changed_files` in `infra/scripts/ci-local.sh`. Decode Git NUL-delimited output before the existing line-based classifier, sort/deduplicate and reject control characters explicitly. Include both rename ends and dirty/untracked files. Propagate a bad explicit base or unsafe path as a failure; the unavailable implicit diagnostic base retains bounded fast fallback. Do not copy event-identity logic or change workflow guards.
2. Add one stdlib helper, `scripts/ci-behavior-tests.py`, called by this runner for both local focused and GitHub fast. It owns only the following small map; no dependency graph or separate configuration file.

| Source scope | Required group | Existing targets (server-relative) |
|---|---|---|
| `cabinet/static/**`, `cabinet/templates/**`, `cabinet/rendering*.py` | cabinet-shell and settings | all three files below |
| `cabinet/view_models*.py`, `cabinet/web_routes/settings.py` | settings | `tests/unit/test_settings_view_models.py`, `tests/contract/test_settings_ui_contract.py` |
| A mapped test file, including deletion/rename | its owning group | same group as production selection |
| cabinet-shell group | shared normal/embedded behavior | `tests/contract/test_cabinet_static_assets_contract.py` including the existing rail regression |

All production paths above start with `apps/server/src/twobrain_rec_server/`. Use the whole existing static-asset file to cover neighboring shared behavior, rather than copying selected assertions. Check mapped files contain tests and retain the named rail regression; missing or empty mandatory proof fails before product tests.

3. Public entrypoints: `infra/scripts/ci-local.sh --plan` prints a JSON plan only; `--focused` prints the same plan and runs only these groups in the already prepared server environment. Both reuse the existing diff function and are diagnostic, including dirty trees. A missing diagnostic base gives a partial empty plan; focused execution then fails with guidance. Plan exit 0 means a valid plan, never passing tests. It does not write evidence, install dependencies, start Docker/app or access the network. Empty/unmatched focused execution exits 2. Git/path/proof errors exit nonzero, without a success result.
4. Plan fields: input paths, head SHA, base ref, group names/reasons/targets, `tests`, `covered_tests`, required environment, dirty diagnostic state, partial coverage and next GitHub/release gates. Fast receives `--covered tests/unit` when its existing unit set is selected; remove those covered targets from added execution. Mapped contract files execute in the behavior stage with execution-proof validation; remove them from the later changed-file stage to avoid duplicate execution. Preserve all pre-existing unit/changed/performance/components. Local focused runs the union once. An empty added group starts no behavior stage, while all prior safety stages still run.
5. Fast runs added tests after existing lint/compile and before broad server tests. Use prepared `apps/server/.venv/bin/python -m pytest` and explicit `PYTHONPATH`, argument arrays only; no `uv sync`, Docker or custom environment manager inside the helper. A missing interpreter/Node fails clearly. Clear pytest addopts for this mandatory group and inspect temporary standard JUnit output: each selected file and the named rail test (when selected) must actually execute, with zero skips. Missing/deselected/skipped mandatory proof is failure, not PASS. Existing fast lint still prepares its own server environment as before; full execution remains unchanged.
6. Reuse `run_stubbed_ci` plus real temporary Git repositories in existing CI contracts. First prove unchanged rail test omission. Then verify union/coverage, absent/empty required proof, deletion/rename, spaces/shell metacharacters/Unicode, rejected control characters, no plan side effects, unknown/dirty identity and exact PR/MG/manual behavior. Exercise actual selected tests; negative control reads bad `cabinet.js` from `4fbddd00de10f89fa5644d581f32b6b4d19a7bbd` into a temporary copy, never replacing working source.
7. Update this quickstart, F6792 quickstart and the focused paragraph in release guidance; add the owned F211 changelog fragment. Update existing `check_active_docs` and its contract to accept all explicit supported modes (`--plan`, `--focused`, `--fast`, `--full`) while still rejecting bare CI commands. Align the existing help assertion in `apps/server/tests/contract/test_local_postgres_test_runner.py` with those same public modes. Record measurements and converge locally. Commit/PR/GitHub-fast/merge/live acceptance remain outstanding until their actual gates, never inferred from local PASS.

Optional agent-context hooks are skipped because the ignored feature pointer already identifies F211 and root AGENTS stays stable. The once-per-feature branch creation hook is not repeated for this existing feature. All commit hooks are disabled. Mandatory issue-canon hooks run at task sync.

## Historical follow-up A2 — 2026-09-09

**Feature/branch**: `211-optimize-ci-cd` on `6789-pr-metadata-check`, based on A1 commit `5b436a7a771bd2ff14f47df2e0e328678ad1b066`. The branch number is not a new Feature ID. A1 PR #6846 remains untouched; synchronization with current master is a later publication gate.
**Scope**: US6, FR-019–FR-024, SC-012–SC-013. Additive PR metadata only; current combined workflow, receipts, release and closeout consumers stay unchanged.
**Lane/authority**: high-risk-product (CI/governance). User approved local work and, after its validation, continuation with commit, synchronization with current master, push, draft PR and GitHub checks. No merge, protection update, Full CI or release. A1 stays unchanged in PR #6846; the new publication branch includes A1 + A2.
**Technical context**: Python stdlib and existing Git/gh/pytest; GitHub-hosted Ubuntu; existing actions/checkout v4 pinned to its verified commit. No package installation, application data, new persistent evidence store or runtime dependency.

### Constitution check before research and after design

PASS: current A2 clarify defines scope and authority; spec/checklist/tasks/analyze/issue gates preceded code. No capture, consent, AI, storage, deletion, public distribution or production change. PR text remains untrusted data; only read permissions, no secrets, no privileged pull_request_target. Existing required checks and release evidence are retained. No principle amendment or legacy exception is needed. Independent requirements review passed 10/10, analyze and issue sync passed; T038–T042 are locally complete. Quickstart records tests/review/converge evidence; publication and live acceptance remain pending.

### Design

1. Add `--event <event.json> --current-pr <pr.json>` to existing `scripts/validate-pr-metadata.py`. Keep the body-file CLI, `validate()` contract and self-test compatible. The adapter validates object/field types, open state, matching positive PR number, full head/base SHAs, base ref and checkout HEAD before resolving a real Git diff. Parse NUL-delimited `git diff --name-only --no-renames -z base...head`, including both sides of renames/deletions. Derive Feature IDs using the same spec/changelog ownership rules; call existing `validate()` on current title/body.
2. The current PR JSON is fetched once by authenticated `gh api` from the repository PR endpoint. Use current text even if event text differs; identity drift fails. The result covers that fetched snapshot, not a transactional guarantee against later edits. A stale same-SHA event cannot validate its older body instead of current data. No raw body/API response or token is printed.
3. Add `.github/workflows/pr-metadata.yml`: `pull_request` to master with opened/synchronize/reopened/ready_for_review/edited, one unconditional `pr-metadata` job, five-minute timeout, exact head checkout with full history and no persisted credentials. Permissions are contents:read and pull-requests:read; token only on the API-fetch step. Separate `graf-pr-metadata-<PR number>` concurrency cancels only older runs of this workflow. Body/title never enter shell expressions. API failure is a hard failure with a bounded generic message.
4. This is deliberately PR-only and non-required. Do not modify `.github/workflows/governance-fast.yml`, release workflows, branch protection or receipt/closeout validators. Keeping the combined metadata extractor temporarily avoids changing the current authoritative path during introduction; both paths share the same description validator, not a second set of rules.
5. Add focused cases in `tests/governance/test_pr_metadata_event.py`, reuse existing validator tests in `test_validator_safety.py` and current workflow tests. Exercise actual new workflow shell with a local gh fixture and real Git, including API error, edited current text, fork metadata, invalid identity/JSON/types, scoped/multiple features and rename/deletion ownership. No real API writes, test database or product tests are needed.
6. Add a concise additive-stage note to `docs/agent-guidance/release-and-validation.md` and extend the owned `changes/unreleased/F211.yaml` after issue sync. Record commands/evidence in quickstart. No new user skill, required development stage or installation command.

### Gate for the later cutover (not authorized in A2)

Before making pr-metadata required: implement and test merge_group metadata/identity, current-body freshness, base retargets and code evidence/closeout compatibility; obtain successful exact-input live checks on PRs (including external PRs) and merge groups. Separately authorize and verify both required contexts with strict base protection, without any gap. Only then remove edited-body code reruns; base retarget or changed integrated inputs still require code checks. Failed, missing, skipped, cancelled, stale or ambiguous results are not evidence. Existing Full CI/artifact trust is not broadened. No general result cache or new receipt scheme is introduced here.

### Optional hooks

`after_specify` / `after_plan` agent-context hooks are optional and not invoked: the ignored feature pointer routes this slice and root AGENTS stays stable. Documentation auto-commit hooks are disabled. Requirements review, task sync and its mandatory canon hooks remain separate explicit stages.

## Historical follow-up A1 — 2026-09-09

**Feature**: `211-optimize-ci-cd`; work branch `codex/reduce-delivery-overhead`.
**Scope**: US5, FR-015–FR-018; no application, database, dependency, installed-skill or deploy changes.
**Lane**: high-risk CI/governance. Independent checklist, clean analyze and issue sync precede implementation.
**Authority**: local implementation, requirements reviewer and T033–T037 issue sync approved; no Full CI, commit/push, release, production or live branch-protection change.

Use existing Bash 3.2, Git, Python/pytest and helpers; no new dependency, command or evidence store. Constitution design check: no principle changes or conflicts; spec-first gates must actually pass, not inherit old marks. Privacy/runtime/production gates remain intact.

### Design and validation

1. Add a failing real-Git contract using different event base and `origin/master`. Selection must follow event base and remain stable when the default ref moves; an unavailable explicit base must not fall back.
2. In `.github/workflows/governance-fast.yml`, pass `identity.base_sha` through existing `GRAF_CI_BASE_REF`. Existing identity validation rejects malformed/missing PR/MG SHA; verify that the base commit is available before tests. Manual dispatch retains `base_sha=null` and diagnostic default. Extend `scripts/validate-governance-workflow.py` and `tests/governance/test_governance_workflow.py` to reject a missing binding/guard, covering PR, MG and dispatch.
3. In `apps/server/tests/contract/test_ci_cd_contract.py`, reuse `run_stubbed_ci`: same lint/compile commands execute once before all selected server/changed/performance test stages in fast/full; either static failure prevents tests. Move existing commands in `infra/scripts/ci-local.sh`, preserving selection, performance/RLS and final evidence semantics.
4. Align `docs/agent-guidance/spec-kit-flow.md` and `docs/agent-guidance/release-and-validation.md` with already-correct AGENTS/development-process/infra README: local focused → mandatory GitHub fast; local wide fast only diagnostic/fallback. Review `.github/pull_request_template.md` unchanged: it already names GitHub fast as mandatory and local CI as diagnostic/fallback. Its installed extension owns the template; do not patch generated copies. Add `changes/unreleased/F211.yaml`, not root CHANGELOG.
5. Run focused CLI contracts, workflow tests/validator/self-test, Bash syntax, Ruff, whitespace and active-doc consistency. Stubbed full is not real Full CI. Report ordering and fail-fast proof, not an invented speed percentage or a new SC-009 benchmark.
6. After separately approved publication, GitHub `governance-fast` on exact PR SHA remains mandatory. Existing authoritative GitHub `release-full` and immutable evidence reuse at deploy remain separate release gates; no deploy command is run in A1.

### Deferred metadata-check migration

Keep check names, events, permissions, concurrency and closeout trust unchanged in A1. A later slice first adds metadata checks while retaining the combined required gate; with separate approval it activates and verifies both required contexts; only then removes duplicate edited-code runs. Cover separate concurrency, base retargeting, forks, merge_group, failed/skipped/cancelled runs, expired/ambiguous artifacts and workflow/closeout validators. A skipped required job is not code PASS. A1 does not claim to eliminate edited reruns.

## Historical plan — 2026-08-30 (not current instructions)

The remaining plan describes completed T001–T032. Its full-inside-execute design and release approval are superseded; do not use them for A1. Current contract: one authoritative GitHub `release-full` result, verified and reused by deploy. Historical validation/evidence is preserved.

**Branch**: `211-optimize-ci-cd` | **Date**: 2026-08-30 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/211-optimize-ci-cd/spec.md`

## Summary

Убрать три причины лишнего времени: неявный `full` без выбранного lane, скрытое расширение явно запрошенного `fast` до full и ручной full перед тем же deploy. Общий runner требует явный lane, `fast` всегда остаётся ограниченным и выбирает затронутые компоненты, а `cd-remote.sh --execute` после синхронизации exact SHA выполняет один authoritative full. Все остальные production gates остаются без изменений.

## Technical Context

**Language/Version**: Bash 3.2-compatible shell; existing Swift and Python application toolchains unchanged

**Primary Dependencies**: Git, `shasum`, existing `uv`, pytest, SwiftPM, Docker Compose; no new dependency

**Storage**: No new storage

**Testing**: pytest contract tests invoking the CLIs in disposable repositories; focused shell syntax checks; feature quickstart; explicit `--fast`; final `--full`

**Risk / Validation Lane**: high-risk feature — infrastructure, validation governance and production preflight behavior change

**Release Gate**: user approved commit, push, PR, merge, tag, release and production execute

**Target Platform**: trusted macOS release workstation plus Linux-compatible shell paths used by server test/deploy helpers

**Project Type**: monorepo with macOS desktop app, Python server, local CI and SSH-driven production CD

**Performance Goals**: every explicit fast run avoids the repository full suite; small server-only changes avoid Swift validation; macOS-only changes avoid PostgreSQL/server validation; component-only fast p50 is at most 25% of the `1406.36s` full baseline; the normal execute flow runs full CI once before remote production actions

**Constraints**: unknown/shared/high-risk fast runs must report partial coverage and a required release full without starting full; preserve security/privacy/RLS/backup/smoke/rollback/notarization gates; Bash 3.2 compatibility

**Scale/Scope**: one local CI entrypoint, one deploy entrypoint, one server test runner, active operator guidance and contract tests; immutable image registry delivery excluded

## Constitution Check

*GATE: Passed before Phase 0 and re-checked after Phase 1.*

- **Spec-first / high-risk governance**: PASS — specification, clarification scan, plan, contracts, quickstart, checklist, tasks and analyze precede implementation.
- **Privacy and secret custody**: PASS — no new persisted evidence or sensitive data path.
- **Security and trust boundaries**: PASS — authoritative full runs only after exact-SHA sync and cannot bypass the remaining production gates.
- **Testability and evidence**: PASS — CLI/deploy ordering and failure paths have runnable contracts; final full repository gate remains required.
- **Minimality / dependency policy**: PASS — receipt helper and local attestation complexity are deleted; no dependency is added.
- **Release integrity**: PASS — exact-SHA, backup, restore, RLS, secret, health, smoke and rollback rules remain untouched.

Post-design re-check: PASS. The design uses the existing deploy entrypoint for the single authoritative full and preserves the remote runtime path.

## Validation Plan

1. Static/focused: `bash -n` for changed shell scripts; Ruff/Python compile; CLI contract and documentation consistency tests.
2. Contract scenarios: missing mode, component mapping, invariant that fast never becomes full, partial-coverage reporting for unknown/shared paths, dirty-tree rejection, post-full candidate drift and deploy ordering.
3. Feature quickstart: exercise real CLI help/error and deploy dry-run without production access.
4. Repository fast lane: run explicit `infra/scripts/ci-local.sh --fast`; this infrastructure diff must stay fast, run its bounded CI-contract/static checks and report that release full is still required.
5. Repository full lane: run once on the frozen PR candidate after review.
6. CD: after merge, run dry-run and approved execute from synchronized `master`; execute owns the authoritative full.
7. Consistency: compare active guidance, PR template, `--help`, contract and actual output; scan active docs for bare ambiguous CI invocation.

## Project Structure

### Documentation (this feature)

```text
specs/211-optimize-ci-cd/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── ci-cd-cli.md
├── checklists/
│   ├── requirements.md
│   └── operational-readiness.md
└── tasks.md
```

### Source Code (repository root)

```text
infra/scripts/
├── ci-local.sh
├── cd-remote.sh
└── README.md

apps/server/
├── scripts/run_local_postgres_tests.sh
└── tests/contract/test_ci_cd_contract.py

docs/agent-guidance/release-and-validation.md
docs/current-product-status.md
.github/pull_request_template.md
AGENTS.md
CHANGELOG.md
```

**Structure Decision**: Keep orchestration in the two existing operator entrypoints and behavioral contracts in the existing server contract tests. Add no helper, service or dependency.

## Complexity Tracking

No constitution violations or new architectural layers require justification.


## A5 implementation design

Constitution 7.0.0 PASS: test infrastructure only; real RLS, transactions, deletion/privacy checks retained. Existing high-risk lane and F211 ownership. No new dependency.

1. Register `postgres` from pytest fixture dependency closure in existing `tests/conftest.py` (root resource fixtures `postgres_worker_database_url`, `postgres_clean_database_url`, `postgres_advisory_lock`). Run pure unit first with `-m 'not postgres and not browser'`, then resource unit with `-m 'postgres or browser' -n 4 --dist=loadfile`; preserve ordinary/performance/strict Full. Explicit marker covers future tests creating their own DB. Mark all three current skipped Playwright scenarios browser and fail before test execution if browser dependencies are missing; prepare pinned Playwright/Chromium in both hosted jobs, reuse one package-lock under tests/browser. Pure never needs Docker or browser installation. Remove account-close module skip; DB fixtures already fail closed. Inventory current collection and ensure the union and disjointness.
2. Move argument validation before Docker in the existing PostgreSQL runner. Explicit help and collection-only exit through prepared pytest before resource startup. One `--collect-only` is inventory, never release evidence. Keep generated names, loopback ports, cleanup, worker/role safeguards.
3. Rename existing `_create_ready_meeting` to public `create_ready_meeting`, retaining its original behavior and defaults. Replace only inspected single-ready families with that existing helper; keep list/foreign/multi-state cases unchanged. Measure before/after via same isolated runner and exact selected node IDs.
4. Pin Python 3.13 via server `.python-version` and hosted env/Node setup. Use frozen resolution. Add optional metadata-only JSONL directory to existing runner, unique file per phase. Existing pytest hooks write only relative file, hashed node ID, when/outcome/duration in controller; workers do not write reports. Never serialize longrepr, properties, output or SQL. Upload only that report directory. Assert actual collection union is nonempty and disjoint before Full.
5. Tests before implementation, focused DB acceptance, targeted runner/governance checks and review/converge. Final hosted Full on the final frozen candidate provides full regression coverage once; no repeated local Full after every edit.

A5 report identity: upload `graf-test-timings-<requested_sha>-<run_id>-<run_attempt>` from RUNNER_TEMP, with unique `<phase>.jsonl` names. Existing authoritative evidence continues to identify the same requested SHA/run/attempt. The reports never claim independent PASS. Collection can run once before Docker; pytest emits the actual marker-based phase inventory and the runner checks its nonempty disjoint union before execution, replacing repeated collection of the same suite.


## A6 implementation design

High-risk CI/governance; constitution 7.0.0 PASS, read-only permissions and existing owner trust retained. Research confirms native merge queue/required workflows unavailable for the personal repository; no migration or external service.

1. Reuse `ci-event-identity.py` in a small `scripts/ci-pr-scope.py`: validate exact head/base and NUL Git diff, classify only exact title/body edits as text-only, conservative native scope otherwise. Pure documentation means Markdown notes/specs/changelog and owned changelog fragments. Independent server modules can skip native, while API/cabinet/shared/unknown/native paths require it. Explicit reasons are outputs. Failure of scope causes a failed required final check.
2. Add `.github/workflows/macos-pr.yml`: scope on Ubuntu; conditional macos-15 Swift 6.0.3 build/tests/ContractValidation; unconditional result assertion with stable required name `macos-pr`. A proven text edit validates existing exact-head/base native proof instead of executing native again; a skipped native job alone never authorizes merge. Existing local/Full Swift runner and native execution concurrency are retained. No application installation or manual app launch.
3. Extend existing metadata validator with explicit trusted-policy SHA and optional second current snapshot/result output. Keep legacy event CLI requiring PR checkout. Trusted mode verifies checkout=policy SHA, repository identity, exact Git object availability and before/after snapshots, then reuses current title/body validation. Target workflow checks out `github.workflow_sha`, fetches only exact SHA Git objects (no PR code checkout), uses `python3 -I`, read-only GitHub token only for API, safe metadata artifact tied to run/attempt/head/base/policy/hash.
4. First publication retains combined governance-fast metadata execution. After the foundation merge, verify trusted target checks on the cutover PR, add `pr-metadata` and `macos-pr` to required GitHub contexts without removing governance-fast, read back strict/app IDs. After cutover, the existing governance-fast job keeps a stable required name: exact text-only events skip expensive steps/new receipts and validate existing source proof; genuine code events retain current receipt v1 and tests. Separate text concurrency never cancels code/native. A skipped job or an unconditional text PASS cannot replace source validation. The initial different-name design was disproved by GitHub's live expected-check state; FR-040 now specifies validated reuse.
5. Extend existing closeout/release consumers through one reusable live PR check validator. Pin the foundation commit as the historical policy boundary after it exists; do not invent its SHA. New PRs require correct workflow/event/head/conclusion for all three checks and fresh current body validation. Historical pre-cutover evidence remains valid; post-merge identity uses final head and merge ancestry. The current personal-repo train remains serial; no unsupported live merge-group claim.
6. Verify with existing metadata/event/workflow/closeout/train tests and executable shell/event fixtures. Use no new runtime dependency. Record actual activation and final-SHA hosted checks separately from local proofs; update active guidance and owned changelog only after the switch.

A6 consumer implementation details: one `.github/pr-check-policy.json` records the actual foundation SHA/PR and successful protection read-back UTC timestamp. Policy selection uses merged_at < activation only for already merged PRs; open PRs never qualify for the historical exemption. New policy requires code receipt + native scope + metadata snapshot at common head/base and correct run/attempt; current API base for open PRs; merged histories follow the current T101 per-tree replay and independent-prefix squash contract below. Trusted metadata refresh also supports verified merged closed PRs and derives the checked base from their immutable merge, retaining double snapshot checks; closed/unmerged is rejected. No missing artifact or ambiguous merge falls back to old policy. Consumers use existing Git/GitHub data and validators; no new external service.

### A6 исправление последнего набора GitHub checks (T080–T081)

Минимальный scope: две существующие workflow, `scripts/validate-pr-checks.py`, `scripts/validate-governance-workflow.py`, три целевых governance test modules и соответствующие A6 документы/фрагмент F211. A8/A9/A10, Full CI, состав продуктовых тестов и branch protection не меняются. До code edits обязательны независимый requirements PASS, чистый analyze и issue evidence.

1. В `.github/workflows/governance-fast.yml` сохранить существующий job ID и постоянное display name. После успешного scope общими остаются exact checkout и guards допустимого `text_only`; text-only step вызывает компонентную проверку. Все installation/fixture/browser/fast/terminal/receipt/upload steps получают условия ветви кода, включая `always()` cleanup/evidence steps. Scope failure/неизвестное значение завершают required check ошибкой. Текстовая concurrency уникальна по run ID и не отменяет существующую code group.
2. В `.github/workflows/macos-pr.yml` существующий `result` становится постоянным `macos-pr`; заменить `TEXT_ONLY=true → exit 0` на компонентную проверку. Сохранить `true:success|false:skipped` для обычного native scope. Native job/concurrency остаются прежними. Ожидание исходного native выполняется на Ubuntu с конечным timeout, покрывающим нынешние 30 минут native с запасом; нынешние 2 минуты result недостаточны для body edit во время тестов.
3. В `scripts/validate-pr-checks.py` выделить валидацию одного исходного компонента из `current_run()` / `validate_bundle()` и добавить узкий CLI для точного текущего text event/run. Использовать существующие metadata/scope/receipt helpers и stdlib. Выбор без фильтра success, по `run_started_at`/run ID, с точным run attempt. Исключать лишь проверенные text scope artifacts; не полагаться на `*-text-change` или невычисленное имя пропущенной задачи. Текущий self-run исключается только после собственной проверки scope/event/API identity.
4. Повторно используемый source всегда является реальным code/native run: текущий native scope `text_only=false` и фактические native jobs либо исходный code receipt. Не создавать new source receipts/новый reuse artifact format или цепочку text proofs. Публиковать в summary только source run/attempt/head/base и ссылку. Срок хранения и существующая artifact identity сохраняются.
5. Известный running/queued source проверять с ограниченным ожиданием: source terminal success → проверка proof; source failure/cancel/timeout/API failure → ошибка. Каждый проход обновляет актуальность; финальные PR identity и source run/attempt перечитываются перед PASS. Подтверждённые text scopes исключаются независимо от окончания их итогов, чтобы отсутствовало взаимное ожидание. Полный `verify()` выбирает последний соответствующий workflow run/attempt **включая text**, затем требует его terminal success и ровно один успешный job с fixed required name, точной repository/PR/head/base/workflow/event identity. Не использовать status rollup или поиск последнего success. Перед общим PASS повторно выбрать и сверить source attempts **и gate attempts всех компонентов**, а не только PR snapshot: same-SHA rerun во время проверки native/metadata должен блокировать старый набор. Текстовый компонентный режим не вызывает полный `verify()` и не ждёт metadata/другой компонент.
6. Права только `contents: read`, `pull-requests: read`, `actions: read`; никаких Checks/Actions write, dispatch, новых credentials или исполнения downloaded artifacts. Native result и text governance выполняют только Python/gh/API/scope работу; новые runtimes не устанавливаются. Для governance остаётся timeout 45 минут, внутреннее ожидание меньше бюджета job. Partial rerun не получает исключения для старого scope attempt; whole text rerun остаётся дешёвым.
7. Сначала T080: исполняемые API/selection/terminal-shell tests, включая later retry, two simultaneous text runs, self-run exclusion, required-gate failure и no heavy commands/new receipts. Затем T081: минимальная реализация, актуальный workflow validator, targeted suite/actionlint и reviewer. Hosted acceptance выполняет основной агент на новом exact SHA, наблюдая реальный merge box, отсутствие `expected` и отсутствие отмены/повтора source tests; локальный API mock этого не доказывает.

Не выбран простой отказ от `edited`: retarget/неизвестные события перестанут запускать код. Не выбраны job skip или `exit 0`: они могут разрешить merge после failed/running source. Отдельный dispatcher, статус через write API и новые result jobs не нужны для этого объёма.


## A7 implementation design

Constitution 7.0.0 PASS, existing high-risk test infrastructure lane. Reuse the already measured ready helper; no new dependency or test framework. Research traced every direct/indirect caller and embedded browser assertions.

1. Baseline the same 14 files using the existing isolated PostgreSQL runner, Python 3.13/frozen lock, xdist 4/loadfile and safe timing reports. Inspect collection parity.
2. Replace direct single-ready setup only within the research allowlist. Keep the six exact exclusions on the complete fixture. In comments use `setup_comments(client, *, full_seed=False)` returning the existing tuple; the minimal single-ready container is `types.SimpleNamespace(ready_id=create_ready_meeting(client))`. Missing non-ready attributes fail loudly; no widened optional CabinetSeed fields. Two negative callers explicitly use full_seed=True.
3. Run the same files and compare safe node hashes/outcomes with baseline; preserve original assertions and call sites for actual behavior. Review diff for exception identities, Ruff and existing fixture contracts. Existing Full later covers the full final candidate once.


## A8 implementation design

Constitution 7.0.0 PASS, high-risk infrastructure lane. Existing Docker/Compose, Python stdlib, deploy lock, candidate validation, backup and rollback functions remain the mechanism. No registry/credential/service is added.

1. Split Dockerfile into frozen dependencies, application install-prefix, media dependencies and the two existing final targets. Copy only the project install prefix into final images; retain /app scripts/src/config/resources. Attach requested SHA after costly layers. Preserve the base image pin and FFmpeg snapshot/version.
2. Add one small `infra/scripts/release-images.py` for Docker metadata preparation and create-once attempts. Read resolved Compose in memory, persist only safe image references/IDs. Capture previous before any builds from container IDs (checked project/service labels), prior manifest or individual previous refs. Derive previous Compose using git show without changing checkout. Existing top-level project name is twobrain-rec. All six runtime services and the one media service derive their targets from Compose; rec-minio-init is a third-party minio/mc image, not an application build. Reject unknown build targets.
3. Prepare/cached-validate runtime/media using --iidfile and source SHA labels, plus native Docker platform. Reuse an existing third-party image only when its old/new refs match; changed refs are pulled before downtime. Save candidate and previous overrides and hold IDs under explicit graf-release tags. An unfinished attempt causes a bounded failure, never overwrites its baseline.
4. `cd-remote.sh` forwards already validated candidate ID, decision digest and Full digest. Runtime copies the helper into its private attempt location before any reset, prepares images before backup/mutation, and appends the candidate override to existing compose array. Build/pull failure triggers source restoration while runtime_mutated=0.
5. Downgrade and compatibility remain candidate. Only restore_previous_services / restore_previous_safe_processing_runtime switch to previous override after permitted schema decisions and source reset; delete their rebuilds. Ensure explicit no-pull and correct CLI options. Capture/verify actual service IDs after recreate, retain existing readiness/network/poller/dispatch decisions.
6. Pass override to run-production-smoke.sh (including its cleanup), not only COMPOSE_FILE env, because it currently supplies explicit -f. Preserve standalone smoke without an override and validate supplied metadata-only mapping. Final attempt result is persisted before clearing the trap. Only verified unchanged runtime or successful recovery of all existing gates (including public download) closes a failed attempt. Failed rollback, compatibility/forward-fix or uncertain state preserves the active baseline and requires recovery. EXIT trap execution alone proves nothing. Failure to persist baseline/helper/overrides fails before stop; final-write failure never reports deploy_result=pass or unlocks the incomplete attempt (including disk-full).
7. Focused executable lifecycle tests with Docker CLI stubs, existing deployment/rollback/smoke contracts, real local two-target cache/resource check, review/converge; final exact-SHA Full and release dry-run separately. No production traffic is changed during local validation.

### A6 review correction T087

Reuse `metadata.checked_base` in `ci-pr-scope.resolve` and code snapshots,
preserve actual merged SHA, and allow valid merged title/body events through
the existing component verifier. Name governance uploads by run ID/attempt;
use exact-first legacy-compatible reading in the shared artifact loader.
Execute real Git history and fake-provider ZIP regressions before acceptance;
retain full-consumer metadata/source/gate validation. No workflow dispatcher,
new evidence schema, product-test change, or permission expansion is needed.

T090 completes the same historical-PR contract: keep the primary checkout at
the exact event head, but read scope/reuse tools from `github.workflow_sha` in
a second sparse `.ci-tools` checkout. Scope always uses those tools; result
jobs obtain them only for proven text events. The verifier resolves sibling
helpers/policy beside its own file while Git still reads the primary checkout.
The shared release PR-check subprocess runs with `cwd=root`, matching the
script's other Git readers. Regressions cover old heads without these tools,
real merged history, failure propagation and invocation from another directory.
Post-merge acceptance must exercise a merged PR whose selected workflow contains
the current text-reuse implementation. The historical #6991 edit executed its
older YAML; restored historical checks do not prove the newer workflow. Preserve
that result and record further historical closeout in issue comments without
editing #6991 again, as required by the current release guidance.


## A9 implementation design

High-risk macOS release infrastructure, constitution 7.0.0 PASS before research
and after design. Existing F211/US9 and public Developer ID/Sparkle gates; stdlib
only. Architecture research completed independently on current scripts.

1. Keep installer scratch under a separate `.build/installer-cache/<key>`;
   hash resolved checkout identity, Swift version, SDK version/build/path,
   Package.swift/resolved and fixed release build arguments. Derive per-triple
   scratch paths under that key. Never omit swift build on cache hit. One
   checkout lock covers shared packaging output and GRAF.app; retain both arch
   and all resource/license/signature checks. Emit a safe source/input/output
   build receipt for notarization from the public clean-source build.
2. Add one bounded Python stdlib helper `apps/macos/Installer/Scripts/release-artifacts.py`
   for content fingerprints and local prepared-state persistence. Reuse existing
   shell validators and platform commands for trust; do not implement cryptography
   or a release service. State remains under ignored `.build`, no secret paths or
   credentials in JSON. Atomic replace + file/directory fsync; no terminal success
   after a failed persistence acknowledgement. Lock/stale-state refusal explicit.
3. Move prepare-app-update.sh's current staging lock before existing-state checks.
   Same-version archive → verify saved full input identity/output hashes, rerun
   current signature/public-trust validation and return unchanged. Otherwise keep
   strict version increase and existing working/backup directory replacement.
   Produce checksum/public attestation with the signed files before recording the
   state, so the complete final output set is immutable and atomically staged.
4. sign-graf-app-update-local.sh keeps its lock and temporary safe extraction,
   Developer ID/team/designated requirement checks; packaged startup checks execute
   once inside the final upload boundary after public validation. Cache
   only checked Sparkle ZIP by the existing pinned hash; always rehash and extract
   into the same temporary replacement/restore path. Persist checked input asset
   IDs/release IDs/source/hash/size in local cache; on mismatch fail, not silently
   change the requested release. Fresh Keychain verifier remains every invocation;
   prepare also validates retained public attestation, including its original TTL.
5. Replace --clobber with a bounded helper upload of the existing four assets.
   Reuse `prepare-app-update.sh --verify-only` at the upload boundary for the
   complete public/Keychain/Sparkle validation, then lock/recheck prepared hashes
   and run both startup checks. It cannot sign or replace an absent version.
   Preflight all names before any mutation; same digest/size skips, absent uploads.
   If GitHub lacks digest, download and compare. Refetch exact draft/source identity
   before each upload and final readback. Interrupted upload reconciles matching
   remote bytes without overwrite. No automatic GitHub Release publication/feed
   switch, no claimed atomic transaction against a concurrent owner publication.
6. Add helper notarize subcommand around xcrun notarytool using the build receipt.
   Keep immutable submitted ZIP/PKG and safe state in one per-version/source local
   directory, copy app only as a packaging artifact, never launch/register it.
   Durable submitting intent precedes submit; durable ID precedes next submit.
   Submit both before waiting; known IDs use bounded info/wait. Unknown ID is a
   blocked ambiguous attempt, never guessed from history. Resume only with proven
   Apple log/response digest binding. Accepted stages staple separate working copies,
   run codesign/stapler/Gatekeeper, recreate final ZIP, atomically retain final hashes.
   Repeating a completed attempt validates the same public output without resubmission.
7. Existing shell signing tests + focused executable Python lifecycle regressions,
   shell syntax/Ruff and native packaging contracts; independent review/converge.
   Final hosted checks/Full and real notarized release validation are distinct.
   Keep operator commands and general MD plan aligned with the actual final path.


## A10 implementation design

Active high-risk F211 continuation, FR-055 / SC-023; constitution unchanged.
Reuse the existing runner collection and strict/performance marker partition.
An explicit --partitioned option is valid only with --focused; only the
run_changed_server_tests caller enables it. Preserve each selector unchanged; use an exact phase selector in the existing
test_resources.py plugin and the shared phase function for inventory. Avoid
prefix-based --deselect, which can drop similarly named cases. Reject conflicting xdist flags
before Docker. Use the existing worker databases and cleanup. Tests precede code.
No dependency, new general scheduler or product database change is required.

## A11 source-template correction

High-risk active F211 governance continuation, constitution unchanged. FR-056 /
SC-024 полностью определены существующим bootstrap install-if-missing contract.
В source extension изменить только условие копирования PR template, нейтрализовать
названия GRAF checks в общем шаблоне и добавить regression в существующий unittest.
Выпустить patch SemVer расширения и обновить GRAF штатным pinned bootstrap путём;
сохранить проектный template с тремя required checks и протестировать два ensure.
Исполняемый bootstrap уже сохраняет файл; его чужие dirty edits не менять.
Requirements reviewer → analyze → owner #6986 → implementation → review/checks.

## A12 — закрытие конкретных пробелов качества тестов

Existing high-risk F211; FR-057/058, SC-025, constitution unchanged. До кода:
requirements review → clean analyze → task ownership. В существующем
`test_cabinet_static_assets_contract.py` заменить только word-search CSRF test
на Node vm execution реального обработчика и объявления токена, с событием и
проверкой headers; переиспользовать текущий subprocess pattern. Не требуется
браузер для этой границы. Серверный `test_cabinet_csrf.py` остаётся настоящим
отрицательным HTTP/DB подтверждением. Из `test_config_validation.py` убрать один
AST-идентичный дубль, сохранив web/non-web/file cases. Дополнительно закрыть два
изначально найденных дубля E05.04: скалярный cookie-name из
`integration/test_web_owner_session_context.py` уже проверяется тем же импортом в
`unit/test_auth_web_session_context.py`; три forbidden-readiness вызова из
`contract/test_deployment_readiness_contract.py` уже проверяются в
`unit/test_deployment_helpers.py`. Доказать равенство AST/импортов/параметров,
оставить независимый буквальный список unit, прочие проверки/fixtures не менять.
В full ветке существующего
PostgreSQL runner только переставить strict → performance → parallel; selectors
и состав не менять. Расширить существующий synthetic pytest/Docker contract для
полного режима, порядка, отказов каждого раннего этапа и cleanup. Отдельно
выполнить реальную strict/performance группу и конечный Full на frozen source.

### A12 T088: remove hidden bootstrap skip

Add one narrowly used function fixture in tests/fixtures/postgres_test_database.py,
imported by test_playback_normalization_postgres.py. Reuse prepare_schema, URL
validation and stdlib subprocess; use existing Docker/postgres image with the
same bounded final-postmaster readiness criterion. Switch only the bootstrap
proof to this URL and turn impossible owned-cluster preconditions into FAIL.
Do not change phase scheduling or production scripts. Verify failed setup
cleanup and run the real media-before-bootstrap file and strict/performance
group with unchanged collection, expecting69 PASS/0SKIP instead of68/1.

### A12 T089: require the existing synthetic media tests

Replace only FFmpeg-related skips in media_matrix, workflow and authorized
TestRec integration files with a clear failure. Keep TestRec directory opt-in
first. Add conditional FFmpeg preparation to the existing resource steps in
`.github/workflows/release-full.yml` and `governance-fast.yml`; never install
for non-server PR paths. Reuse system packages and existing tests. One focused
contract file exercises the three real missing-tool entrypoints and retained
private opt-in; existing `test_governance_workflow.py` executes both actual
resource shell blocks with synthetic commands. Check working/missing/broken
tools, failed install, and non-server fast scope. Actual acceptance runs the
unchanged 49-case media matrix plus one dual-source workflow test exactly once,
with metadata-only collection/outcomes and no private audio. Requirements
review, issue6994 ownership and clean analyze precede implementation.

T091 convergence after hosted native failures is test-only: the existing signing
entrypoint contract follows the actual upload helper and its bound input record;
the notice test waits for panel removal with ContinuousClock and a finite10 s
deadline. Existing nonactivating/replacement/dismissal assertions stay; production
6 s notice lifetime and30 s capture threshold are unchanged. No new runtime
helper, injected clock or test framework is needed.

T092 addresses hosted evidence34770443870. Initial suspicion that only the
absolute corruption offset10700 differed was disproved by the independent
Ubuntu24 experiment: FFmpeg6.1.1 also reports actual interior-frame errors but
returns0 with -xerror; local8.1.2 returns183. The fixture must prove its strict
failure on both versions before testing unchanged recovery/output assertions.
The concrete corruption is selected from that evidence. Do not silently weaken
runtime policy or accept/skip a missing recovery. If a runtime defect is found,
reassess that scope before implementation.


T092 выбранный и принятый вариант: настоящий ffprobe находит первый аудиопакет,
helper сохраняет4-байтовый заголовок и повреждает следующие32 байта. Первый
пакет даёт подтверждённый strict failure и на6.1.1, и на8.1.2. Проверка5.1.9
из production-образа также прошла; recovery/выход/число subprocess проверяются
старыми assertions. Независимый review PASS, новые зависимости не требуются.


T093 integration convergence: A10 добавляет phase/xdist options после selectors.
Реальный существующий synthetic runner с `--focused --partitioned -q -- <path>`
завершился4: `file or directory not found: --graf-phase-file`, выполнено0 случаев.
Служебные options должны идти перед пользовательскими positional arguments;
это существующий FR-055, новый продуктовый scope отсутствует. После #6997 все
run_phase callers используют единый pytest/config/report entrypoint. Regression
fixture перенаправляет только стандартный project config в свой изолированный
config; реальные report tests отдельно проверяют неизменённый project config.
Все прежние selection/xdist/cleanup/phase-order assertions остаются. Clean analyze:
CRITICAL0/HIGH0, требование→T093→#6993, решение не требует новой зависимости.

T094 уточняет существующий FR-003/FR-008: обязательный changelog-фрагмент
ошибочно выбирает infra для любого продуктового PR и при переносе в архив.
В завершённом c670 run34777566897 governance tests и CI contracts заняли
261+253=514 с; это стоимость стадий этого широкого PR, не отдельный замер
подготовки релиза. В classify_path распознаются только прежние канонические
пути F<digits>.yaml, согласованные с native scope. Инфраструктурные скрипты,
workflows, validators/tests и произвольные changes/* сохраняют прежний выбор.
Существующий check-development-process.py вызывается независимо от наличия
feature.json; нового checker, зависимости или параллельного механизма нет.
Его валидатор проверяет unreleased, архивы по-прежнему проверяет prepare-release
при формировании выпуска. Проверить реальный no-renames перенос, одиночный
продуктовый путь с фрагментом, mixed infra, неизвестный путь и обязательный
отказ process preflight без feature pointer до дорогих стадий. Один реальный
валидный/невалидный fragment case исполняет существующий checker. Дополнение
входит в общий пакет #6990 перед следующим выпуском, без отмены текущих605 runs.
Соседний выпуск .3 требует нового master после найденных Full billing failures;
окончательный пакет согласуется с ним один раз до следующей hosted-проверки.

T094 analyze: FR-003/FR-008 → точная классификация/process preflight → четыре
исполняемых scenario и отрицательные path cases → T094/issue6986. Независимый
requirements review CHK007 PASS; CRITICAL0/HIGH0. Версия архива имеет форму
CalVer, более широкий native regex v[^/]+ не копируется. Код до этого review
не менялся; существующие release-full/deploy/архивные guards не заменяются.

T095 продолжает принятое A9 FR-050/FR-051/SC-022. Review4000732815 подтвердил
окно между os.replace(asset) и atomic_json(record): текущий повтор необратимо
останавливается на отсутствующем record. Независимый разбор обоих callers
cache_inputs/cache_sparkle подтвердил минимальную границу ремонта. Только
обычный файл без record повторно загружается по тому же текущему asset ID через
существующий download/verify путь; ни размер без digest, ни отсутствие record
не считаются доказательством байтов. Прежний файл заменяется только после
успешной проверки временного файла. Symlinks обоих путей, malformed/changed
record, записанный cache с изменёнными bytes и record без asset остаются FAIL.
Новая recovery-ветка для record без asset не нужна порядку этой транзакции.
Проверки воспроизводят interruption перед atomic_json, retry без remote digest,
неверный размер/pinned digest и сохранность прежнего файла при отказе. Общий
signing lock, доверие Apple/Sparkle и последующий validate_context сохраняются.
Это исправление существующего договора возобновления; новый helper, зависимость,
format или release gate не вводятся. Analyze: FR-050/051→T095→issue6992,
CRITICAL0/HIGH0; requirements подтверждены независимым разбором до кода.


T096 — механическое согласование подсказки с уже действующим FR-010.
Обе успешные ветви prepare-release.sh предлагают git tag до immutable GO,
тогда как decide требует свежий tag, а подсказка git add не включает переносы
фрагментов. Достаточно заменить обе строки вывода указанием проверить/сохранить
всю подготовку и перейти к единственной инструкции release-and-validation.md.
Это не изменение release policy, CLI/файлов/условий или новый риск; требования
FR-010 и анализ CRITICAL0/HIGH0 сохраняются. Нового helper/test framework нет.


T097 — исправление установленного preflight дефекта публикации. В существующем sync_public_download после проверки каталога/target обычный непустой runtime PKG выбирается как public_download_source и сохраняется. Отсутствующий target использует прежний исходник и atomic copy/rollback; некорректный существующий target отклоняется. Изменить только общий helper, существующий исполняемый тестовый блок и инструкции публикации. Изолированный тест сначала показывает перезапись newer PKG старым source, затем проверяет сохранность, bootstrap/restore и отрицательные ветки. Review требований и реализации независимый; tracked production PKG восстанавливается только после сохранения и сверки .3. Выпуск выполняется по новому окончательному SHA. FR-010/048→T097→#6989; новые инфраструктурные механизмы не вводятся.

T097 также устраняет наблюдённый process-long cache public_static_asset_url в apps/server/src/twobrain_rec_server/public/templates.py: один существующий cached calculation получает file identity; публичный wrapper делает stat и передаёт identity, сохраняя URL/sha256/maxsize. Старый тест, закреплявший stale URL после replace, заменяется поведением свежей ссылки и реальным ASGI static-response headers. Не менять cabinet static cache или иные продуктовые маршруты: они не публикуют canonical PKG. Дополнительная проверка требований этой границы предшествует коду. После review дополнительно доказано, что существующий опубликованный target сохраняется даже при недоступном tracked bootstrap source; source проверяется только на ветви initial copy.


## T098 — точная принадлежность PR диапазону выпуска, 2026-10-06

Lane: active Spec Kit slice / high-risk CI/governance; FR-008/FR-040/SC-019.
Конституция сохранена: точная identity, полный train, независимый proof,
отказ при неизвестном состоянии; поправки принципов не требуется.

1. Независимый reviewer проверяет `checklists/release-pr-identity.md` до кода.
   Analyze сопоставляет требования, задачу и отрицательные сценарии.
2. В существующем `test_pr_checks.py` переименовать ошибочный `rebase`
   в `overlapping-checked-ranges`, ожидая оба разных PR7/8. Сохранить
   mixed-prs отрицательным, parallel two-prs и прежние negatives. Добавить
   пропуск каждого PR, propagation ошибки раннего PR, настоящий Git linear
   rebase нескольких commits одного PR, missing terminal, ambiguous owner
   и changing merge identity. Сначала подтвердить регрессию старого кода.
3. В `verify_source` заменить broad base..merge coverage на набор точных
   проверенных PR numbers; уточнить только соответствующий комментарий.
   Существующие derivation, deferred owners, verify, pool и proof gates сохранить.
4. Focused pytest файла и соседних consumers release-candidate/train; Ruff,
   governance/process, changelog и diff. Независимое review/converge.
5. После проверок: commit, узкий PR, exact SHA/base required checks и общий
   live verifier. После merge поправку включить в новый train и подготовку
   v2026.10.07.1; единственный Full только после freeze.


## T099 — минимальная коррекция APT-подготовки CI

Lane: active Spec Kit slice, shared CI/infrastructure. До/после design:
Constitution VI PASS — требования, независимый checklist, analyze, задача
и issue предшествуют коду; V/III и release/data gates не затрагиваются.
Требования: новый раздел T099 spec, исходный T089 сохраняется.

Один `infra/scripts/prepare-ci-apt.sh`, без аргументов и новых зависимостей:
проверить GitHub Linux среду, точную deb822 ссылку и известный официальный
список зеркал; удалить только строку Azure через Python stdlib под sudo и
проверить результат. Принимать только плоские deb822 поля известного runner,
без продолжений и повторных ключей; все разделы используют ровно ожидаемый
URI и включены. Несколько таких разделов допустимы. Не переписывать deb822 или ключи. Уже исправленный список — no-op.
Не создавать selector зеркал, менеджер пакетов, конфигурационный формат или
поддержку недоказанных образов. Три caller в governance-fast/release-full
вызывают этот скрипт перед существующей условной установкой ffmpeg.

Расширить существующий `test_actual_media_resource_preparation`: исполнить
реальные три YAML блока и настоящий helper, перенаправив только `/etc/apt`
в fixture копии helper. Bash функции перехватывают sudo/apt/npm/Playwright
и записывают порядок; никаких host installs. Проверить доверенные параметры
источника побайтно, повтор и отказы. Новые задачи: T099 (реализация), T100 (hosted приёмка); исторические задачи
не переписываются. Независимый requirements review → analyze → issue sync
→ регрессия FAIL → код → focused/static → независимый code review/converge
→ коммит/PR → три exact-SHA/base проверки → merge → новый настоящий
server-change run и закрытие только этой задачи после live-валидации.
Общие F211/F263 не объявляются завершёнными.


## T101–T102 — исторический replay на продвинутую цель

Lane: active Spec Kit slice / high-risk CI/governance. Constitution7.1.0 check
до исследования и после дизайна: PASS; новые полномочия, данные, внешние сервисы,
продуктовые поведения и изменения принципов не нужны. T098 и её CHK004 остаются
исторической приёмкой другого исправления; текущий checklist — `rebase-proof.md`.

1. Общий `scripts/validate-pr-metadata.py::checked_base` уже используется trusted
   metadata, `ci-pr-scope.resolve`, `validate-pr-checks.code_snapshot/verify`.
   Исправление остаётся в нём. Переиспользовать `_git`, stdlib и текущие тесты.
2. Для линейного source получить N пар commit/parent и исходную базу. Попытаться
   доказать N target пар и каждое дерево через `git merge-tree --write-tree
   --merge-base=<source_parent> <target_parent> <source_commit>`. Возврат source
   base разрешён только после всех N точных tree SHA. Ни final equality, ни
   ancestry, ни ошибочный aggregate на parent последнего replay этого не заменяют.
3. Если replay не доказан, squash возможен только для линейного независимого
   target prefix от source base до merge parent. NUL Git diff каждого commit,
   `--no-renames`, обе стороны удаления/переименования; объединить пути без
   net-diff сокращения. Пересечение exact path или ancestor directory блокирует.
   Затем проверить ровно SHA полного aggregate tree с явной source base.
   Git failure/unknown output не трактуется как пустой prefix. Настоящий squash
   с пересечением путей может блокироваться как неоднозначный.
4. Existing non-linear source/sync и actual two-parent обработку не расширять;
   прежние отдельные доказательства и негативы сохраняются. API snapshots,
   identity, receipts, run/attempt/freshness/protection/Full/backup/CD не менять.
5. До source edits: уточнение spec/research, независимый reviewer checklist PASS,
   scoped analyze без CRITICAL/HIGH и issue sync. Затем сначала FAIL регрессии,
   минимальный fix, focused tests пяти consumers и Ruff, independent implementation
   review/converge, owned fragment. T102 остаётся отдельной приёмкой выпуска.

## T103/T104 — минимальная коррекция тестовых ресурсов,28.10.2026

Lane: existing high-risk F211, FR034/035/055/058. Реальные ошибки — Full40613955028;
код продукта и порядок существующих фаз не меняются.

1. В tests/fixtures/test_resources.py существующий collection hook добавляет
   strict_rls по полной зависимости migrated_postgres_urls, до postgres и inventory.
   tests/governance/test_test_resources.py проверяет непосредственный/косвенный
   caller, отсутствие ложного strict и сохранённую непересекающуюся коллекцию.
2. В unit/test_processing_temporal_workflow.py одна локальная функция подготовки
   оборачивает шесть прежних start_time_skipping calls. Максимум3, только точный
   download429, паузы5+15с. Никаких повторов workflow/assertions и новых ресурсов.
   Негативные unit-пробы подменяют только подготовку/паузы; настоящие шесть
   workflow остаются отдельным обязательным исполнением.
3. До кода independent requirements review/checklist, scoped analyze и issue sync.
   Затем red/green, профильные реальные проверки, Ruff, process/governance,
   independent code review/converge и фрагмент F211. T104 требует новых exact
   PR checks/merge и authoritative Full; не принимает ранее неуспешный кандидат.


## A14: перенос исполнителя CI без смены compiler

T105/T106, #7834; `active Spec Kit slice`. Конституция §V/VI сохраняется:
нет изменений приложения, публичных пакетов, доверия, обязательного набора
проверок, release candidate или production. FR038/059/060 → T105;
SC026 → T105/T106. Другие срезы и их незавершённые условия не принимаются.

1. Требования проверяет независимый reviewer в `checklists/runner-image.md`;
   до его PASS и ограниченного analyze реализация остановлена.
2. В трёх существующих workflow заменить образ на macos15 и закрепить
   `DEVELOPER_DIR=/Applications/Xcode_16.2.app/Contents/Developer` на уровне
   задания. В прежнем selector сохранить все отрицательные проверки и добавить
   arm64, actual developer path, SDK внутри выбранного Xcode и SDK version15.2. Никаких sudo,
   xcode-select --switch, загрузок Xcode или нового helper.
3. Primary/restore keys обоих caches отделить namespace macos15. Использовать
   прежние action pins, обязательные команды, concurrency, receipts и результат.
4. До кода воспроизвести старое отсутствие поддерживаемого runner и защиты
   среды существующими контрактами; расширить actual-shell проверку, затем
   согласовать Full validator/self-test и диагностический контракт.
5. Выполнить профильные тесты, actionlint и проектные проверки, независимый
   review/converge; получить настоящий native PR-прогон и общий validator.
   Защищённый merge завершает этот срез. Новый release-full, выпуск, GRAF Dev
   и production не запускаются. Следующий выпуск проверяет новый Full обычным
   единственным прогоном замороженного кандидата.

Источники: [отключение](https://github.com/actions/runner-images/issues/13518),
[закреплённый состав macos15 arm64](https://github.com/actions/runner-images/blob/4da2307112a0fad2fd2ecaca8ba7d08683b8c581/images/macos/macos-15-arm64-Readme.md).

### A14: T107 — устранение доказанного compile blocker

FR061/SC026 → T107 → T106. После независимого requirements review и analyze
удалить только старые ветви двух групп typealias, сохранить существующую
MainActor/Sendable ветвь, без изменения методов/прав/навигации/настроек.
Проверить все consumers этих alias и три conformance из настоящего отказа.
Hosted run41215353665 является RED; локальная компиляция/существующие XCTest
проверяют текущий SDK, новый native CI — именно Swift6.0.3/SDK15.2.
Достаточна существующая compilation + поведенческая матрица, новая обвязка
и изменение tests expectations не нужны. После независимого code review
получить новые exact-SHA checks. GRAF Dev, выпуск и production не запускаются.


### A14/T108 — подготовка существующих UI-проверок

Владение только двумя тестовыми файлами из FR062/063. Для трёх вариантов
shell использовать ограниченную область внутри настоящего visibleFrame
(не более1024×743pt), расположить исходное окно слева с запасом для карточки;
проверить эти предпосылки явно. Длинная карточка охватывает Y настоящего Stop;
перенос только по X не упирается в системное ограничение titlebar по Y и
оставляет место для компактного размещения ниже controls. После сужения
host дождаться заново найденного AX Stop в новой геометрии; повторно читать
AX controls, не хранить прежнюю виртуальную геометрию. Полное покрытие marker
и все safety assertions сохраняются. Предположение о свободном исходном якоре
должно воспроизводимо отказывать на прежней подготовке с небольшим viewport.

Для confirmation вернуть тесту navigation controller, дождаться didFinish
через его публичное isLoading вместе с URL/WebKit и отсутствием sheet.
Перед вторым запросом — bounded наблюдение завершённого AppKit dismissal.
При отказе писать key/состояние, не обходить guards и не перезапускать action.
Новых helpers/dependencies/workflows и продуктовых изменений нет.
SC026 → T105/T107/T108/T106; FR062/063 → T108.


Уточнение наблюдения AX после первого исполнения T108: на SDK26.5 кнопка
Stop при сужении600→520 меняет и положение, и ширину180→140.5pt; её центр
сдвигается на60.25pt, а не40pt. Поэтому подготовка ждёт новую ненулевую рамку,
отличную от прежней, вместе с точными bounds accessory, затем без изменений
проверяет полное покрытие Stop и его нахождение внутри окна. Фиксированный
сдвиг центра не является продуктовым требованием. Виртуальное дерево
перечитывается на каждой попытке; старый неизменный AX не разрешает ожидание.


### A14/T109: регистрация WKUIDelegate confirm

FR064/SC026 → T109 → T106. Уточнение после доказанного selector=false и
compiler nearly-matches в41222159260: удалить единственный confirm alias
и заменить callback-overload стандартным async requirement. Существующий
requestJavaScriptConfirmation вызывается из MainActor через
withCheckedContinuation; отмена/явное согласие разрешают continuation тем же
сохранённым однократным callback. Все consumers alias найдены: объявление
и один метод; остальные четыре alias не меняются. Продуктовый UI/guards,
входные URL и жизненный цикл не переписываются. Сначала независимый review
CHK008 и scoped analyze, затем существующие шесть confirm tests, полный
XCTest/ContractValidation и новый pinned native, независимое code review.
Продуктовые полномочия и данные не меняются; Constitution Check PASS
по сохранению guards/однократности/metadata-only evidence.


## T110 — ограниченная диагностика неизвестного APT

Текущий статус 01.11.2026: остаток исследования отменяется после принятого
T112–T114/PR #7863. Решение spec «Отмена дальнейшего исследования T110»
заменяет прежнее ожидание AWS URI; дальнейший диагностический код и новые
наборы runners не планируются. Фактический AWS URI остаётся неизвестным.
Владелец — основной агент F211. Исходная T110 сохраняет `[ ]`, T111 —
историческую приёмку; новый Full/выпуск и все защитные проверки обязательны
в своей области. Возврат — только при новом подтверждённом отказе текущего
helper и необходимости исследовать облачную конфигурацию. После принятого
документального PR перечитать #7849, сверить обе исходные задачи, добавить
русское обоснование и закрыть `NOT_PLANNED` с чтением результата.

Lane: active Spec Kit slice, CI diagnostics. Constitution III/VI до и после
планирования PASS: только публичные метаданные одноразовой машины, без секретов,
изменения APT, runtime и release gate. Исходный отказ и неопределённость — spec T110.

Временно добавить `.github/workflows/ubuntu-apt-diagnostic.yml`: pull_request
opened/synchronize только при изменении этого файла, восемь задач с matrix
0–7 и fail-fast=false, ubuntu-24.04, permissions={}, timeout5min. Один run
step с Python stdlib, без checkout/сети/sudo/зависимостей. Pathlib проверяет
is_symlink/is_file/размер до read_bytes; вывод JSON содержит hashes и только
allowlisted Ubuntu URIs без credentials/port/query/fragment. Для unknown
выводить лишь hash, не строку. Проверка не сообщает успех выпуска.

Локальный исполняемый профиль сохранить в `.dev/ci-apt-diagnosis/` вместе
с журналом: извлечь тот же inline run из YAML, перенаправить две константы
пути в временную директорию, выполнить положительные/отрицательные случаи.
Не создавать новую долговечную инфраструктуру. Временный workflow удалить
до окончательного merge. Reviewer-owned checklist: `checklists/ci-apt-diagnosis.md`.
Порядок: review требований → analyze → issue sync → код → focused/static →
независимое code review → draft PR/hosted diagnosis → запись фактов и удаление
workflow. Исправление helper только после доказанного формата и нового review.


### T110 — второй ограниченный набор с настоящей меткой Full

Первый [run41240805226](https://github.com/yshishenya/graf/actions/runs/41240805226),
source5d42971c40625997ccc49a8b0d438a263f7fc523:8/8 Azure, Ubuntu24.04
image20261025.353.1, прежний mirror_list. Фактический AWS остался неизвестным.
В отказавшем Full и всех трёх callers используется `ubuntu-latest`, тогда
как первый диагностический набор использовал `ubuntu-24.04`. Это разные
выборки; причина различия облаков не доказана. Следующий набор ровно8 jobs
использует ту же метку `ubuntu-latest`. Это разрешает только чтение той же
ограниченной пары файлов на актуальном GitHub Ubuntu, не установку пакетов
или изменение доверия. Всего в двух наборах не более16 jobs; остальные
ограничения, код вывода,5min/permissions и удаление до merge сохраняются.
До изменения runs-on требуется повторное независимое requirements review;
локально проверить точную метку и прежние14 сценариев. Если AWS снова не
встретится, не объявлять его формат установленным и не повторять Full.


## T111 — минимальный отказ с безопасным объяснением

Constitution III/VI до/после design PASS. Lane active Spec Kit slice, CI diagnostics.
Из временного inline кода T110 перенести describe в существующий Python
heredoc `infra/scripts/prepare-ci-apt.sh`: hashlib/json/urlsplit, DNS regex
через уже импортированный re. В точке неподдержанного URI/disabled раздела
сформировать bounded JSON и затем прежний SystemExit. Значение<=4096
разбить на URI tokens, для большего вывести лишь UNKNOWN/hash. Unknown raw
никогда не печатается. Разрешения APT, parse и список зеркал не меняются.
Без нового модуля/настройки/зависимости/caller. Удалить временный YAML.
Расширить существующий параметризованный shell harness resource preparation
с отказами на известной/неизвестной/credential/control/длинной строке; JSON
разбирать из stdout, проверять отсутствие опасного значения и отсутствие
побочных действий. Все прежние случаи сохраняются. Фактический AWS остаётся
отдельным открытым критерием T110; новое сообщение будет получено штатным
будущим caller, повторять Full ради диагностики нельзя. Before-code checklist
`checklists/ci-apt-failure-diagnosis.md`, analyze/issue sync, RED→GREEN,
focused/actionlint/bash/process/governance/fragment/diff, независимое review/
converge, коммит/PR exact gates. Успешная локальная/PR приёмка не равна Full.


## T112 — нормализация официальных источников CI

Constitution III/VI: до/после проекта PASS; прежние trust/required checks/
source SHA/base/production boundaries сохраняются. Точная policy и переход
исторических ограничений определены в spec T112; новых данных/API/зависимостей нет.

Существующий Python heredoc prepare-ci-apt.sh получает native platform через
/usr/lib/os-release (ID/VERSION_ID/VERSION_CODENAME) и dpkg --print-architecture /
--print-foreign-architectures. Проверяет files/parent/ownership/modes/размеры,
парсит все flat sections до побочных действий. Разрешены только поля/наборы
T112. Не пытается определить cloud по старому URI. На выходе один раздел на
suite с прежними остальными значениями, URIs — две HTTPS константы.
Кроме GITHUB_ACTIONS=true/RUNNER_OS=Linux требуется RUNNER_ENVIRONMENT=github-hosted.
Во всём входе запрещены C0 кроме TAB/LF и DEL, включая поле URI.

Stdlib pathlib/stat/subprocess/tempfile/os достаточно. tempfile в том же parent,
прежние uid/gid/mode, write/flush/fsync, os.replace и bytes readback; finally
удаляет только свой temp. Совпавшие bytes — no-op. Root-owned directory и
одноразовый runner — граница доверия; root compromise/злонамеренный kernel
не доказываются. Подмена/несовпадение перед replace отказывает, нет общего
parser/framework/обхода APT authentication. Сторонние files не меняются.

Три YAML callers остаются прежними. Расширить test_actual_media_resource_preparation:
реальные inline steps+helper, временные paths, fake native platform commands,
явная модель root stat/fchown для непривилегированного Mac fixture. Сам security
код исполняется; моделирование metadata не считается проверкой реального Mac/root.
Проверить отдельные отказы owner/mode/keys/platform и tuples до/после. Ни сети,
ни настоящего sudo/APT. До кода checklist ci-official-sources; затем узкий
analyze и taskstoissues; RED/GREEN всего прежнего профиля, static checks,
независимый implementation review/converge и обязательные PR gates. На hosted
runner тест также использует явную модель. При infra-only PR внешний шаг
Prepare в governance-fast может быть пропущен по прежнему server-scope:
required PR gates принимают hermetic профиль, а настоящий helper/root/native
проверяются при server-change либо штатном Full нового принятого кандидата.
Искусственного server diff или отдельного workflow ради этого не создаётся;
Full не используется ради определения облака.

## T113 — наблюдаемый отказ и проверка самого helper

Constitution III/VI до/после проекта: PASS; содержимое и доверие APT, данные
продукта и production не меняются. Новых прав или разрешений не требуется.

Область: прежний checked_read и один существующий selector в governance-fast;
без новой инфраструктуры/зависимостей/permission changes. checked_read получает
фиксированную категорию от своих двух callers и при прежнем отказе добавляет
только stat.S_IFMT, uid/gid, stat.S_IMODE и size. Источник и keyring не читаются
при неудачной metadata-проверке. Все safety-условия T112 сохраняются.

В прежнем цикле changed_files условие Prepare принимает server либо точное
имя helper. Другие infra/docs не выбираются новой ветвью. Существующий test
actual_media_resource_preparation исполняет YAML с helper-only/server/docs;
negative fixtures проверяют отсутствие содержимого/URI и дальнейших действий.
До кода checklist native-ci-metadata, analyze и sync #7859; далее RED/GREEN,
static/process, независимый code review, draft PR и фактические числа runner.
Без фактов не проектировать ослабление guard. Failed intermediate run остаётся
failed; требуемые exact gates для конечного изменения сохраняются.


## T114 — атомарное исправление только известного ключа

Constitution III/VI до/после проекта PASS: исправляем права конкретного
проверенного публичного ключа, не ослабляем подписи/trust/required checks.
Один существующий helper, stdlib hashlib/os/tempfile/stat; без сети,
зависимостей, новых workflow или product state.

Существующий checked_read получает узкую ветвь только для literal keyring
0777/root:root/regular/3607bytes. Parent проверяется до чтения. Остальные
ветви, включая source0777 и неизвестный ключ, отказывают. Ветвь читает
ограниченный snapshot с прежними fd fingerprints и сравнивает SHA256 с
официальной константой из spec. Возвращаются snapshot/key metadata; ключ ещё
не меняется. Source полностью парсится и canonical проходит size guard.
Только затем same-directory temp ключа, root:root0644,
write/flush/fsync. Перед replace повторно проверяются parent identity/mode/
owner и исходный fingerprint, при изменении отказ без replace. os.replace
отсекает старые fd к writable inode. После cleanup повторный checked_read
обязан подтвердить metadata, bytes и тот же hash. Безопасный обычный путь
не делает writes; ключи с уже безопасными правами не pin-ятся старой версией.

В existing root-model fixture exact known public hash заменяется только на
hash учебного ключа; отдельный tampered fixture не совпадает. Бинарные ключи
не коммитятся. Все три actual YAML caller остаются прежними. Новые кейсы
в этом же тесте сначала RED; затем весь модуль/static, independent code
review/converge и обновление того же draft PR7863 на exact source. Реальный
успех ещё не доказан; mismatch не обходится chmod. T112/#7859 открыты до
конечного принятия. F273 и коммерческая цель этим не закрываются.


### T114: диагностика уже прочитанного key_parent

Native run41256850185 отказал unsafe keyring directory до key read. Не
угадывать metadata и не исправлять каталог по предположению. Только прежняя
ветвь fail получает fixed keyring-directory/numeric stat format T113;
новых чтений/paths/guards/записей нет. Existing key-parent owner/mode/symlink
требуют exact stderr, сначала RED. Функциональное расширение отсутствует.

### T114: известный root:root0777 каталог

После native факта41257402120 проект уточняется по spec T114. Constitution
III/VI до/после PASS: только ужесточение прав фиксированного каталога и
атомарная копия тех же pinned public bytes; новое доверие отсутствует.
В том же helper stdlib stat/os: определить repair_parent только по exact
dir/root:root0777. Проверить `/usr` и `/usr/share` lstat, затем прежние key
snapshot/source parser/canonical. При repair_parent дополнительно exact
key metadata/pin. После полной проверки открыть directory fd NOFOLLOW/
DIRECTORY, сверить fingerprint, fchmod0755/fsync и fstat/path readback.
Повторно сверить source/key snapshots, обновить key_parent и использовать
прежнюю atomic key replacement даже для исходного0644. Не вводить helper
framework/новые dependencies/workflow. Корректный безопасный путь прежний.
Существующая root-model fixture моделирует ancestors/dir failures явно;
новые случаи в том же параметризованном test трёх настоящих callers.
Новый reviewer-owned `checklists/ci-keyring-directory.md`, before-code
review→analyze→sync #7859→RED→минимальный код→whole/static→independent
review/converge→тот же draft7863/exact gates. Full/T0/рост отдельно.

T114 после native41258326161: только diagnostic continuation T113.
Существующий unsafe-ancestor отказ добавляет bounded numeric metadata
фиксированных share/usr/root через lstat; три записи, никаких contents/
directory listing/записей/допуска. Исходный condition не меняется. Existing
unsafe-ancestor cases требуют точный stderr; прежде независимый review,
затем focused/static/review и один native Prepare. Следующая функциональная
адаптация остаётся заблокирована до этих фактов и своего review.

T114 share0777 после native41258703244: Constitution III/VI до/после PASS,
одна дополнительная fixed directory permission repair, без нового trust.
Всегда проверить root/usr, share exact unsafe exception и key parent.
Список требующих ремонта snapshots содержит только share и key parent,
в порядке сверху вниз. Переиспользовать прежний directory fd блок в цикле;
при любом repair exact key pin и full source до записи, затем повторные
snapshots и прежняя atomic key replacement. Защита root/usr никогда не
меняется. Existing fixture использует actual temp share0777 в новых случаях,
unsupported ancestor negative остаётся0775; shared I/O guards упражняются
прежними key-parent cases. Новый changed-child после первого fsync проверяет
отказ второго fd. Before-code checklist/analyze/sync, RED→whole/static→
independent review/converge и тот же draft7863/exact native. Новых модулей,
dependencies/workflow/configuration и ремонтов других каталогов нет.

Review P2 уточняет прежний prewrite guard: сразу после directory loop exact
fingerprint key_parent (включая safe child), до повторных reads/temp. Новый
safe-child-changed fsyncshare case записывает key-temp event через прежний
mock harness: любой temp до refusal проваливает assert только mirror event.
Отдельный fixture bug traceback устраняется только compile filename
`<prepare-ci-apt>` вместо относительного имени: loader root-model не должен
показывать чужие строки. Предыдущий whole с3missing-source FAIL сохраняется,
новый focused/whole проверяет прежний privacy assert без ослабления.


## T115 — целевой курсор учебного inventory

FR-057/SC-025; active Spec Kit slice. До реализации — независимый checklist
`inventory-test-cursor.md`, analyze и issue sync. В одном существующем тесте
заменить только `after_workspace_id=None` на UUID непосредственно перед
созданным workspace. UUID уже импортирован; общий helper/SQL не менять.

Доказательство до/после: отдельный временный pytest wrapper импортирует тот же
неизменный test и его две fixtures, autouse fixture задаёт последовательные
учебные UUID и через существующий `_seed_revision` создаёт51 предшествующий
workspace. Штатный runner выделяет disposable PostgreSQL и удаляет его после
отказа/успеха. Этот wrapper — диагностический инструмент, не новый product
или legacy path. Сохранить безопасный рецепт и итоги. Затем весь normalization
PostgreSQL module и maintenance-context file, Ruff/diff/process/fragment,
независимое code review/converge. Release clone failed125b не изменять.


## T116 — явная передача отказа rollback_feature_database

Lane: active Spec Kit, high-risk deployment. Constitution III/IV/VI
before/after design PASS: сохранность решений, запрет секретов в evidence,
backup/restore и независимое ревью сохраняются. Базовые четыре документа и
семь guidance сверены с принятыми хешами; требования FR-008/FR-048/SC-021 и
весь затронутый helper/caller перечитаны. Новых неоднозначных решений нет.

1. Дополнить существующие требования, quickstart и T116/#6989; получить
   независимый review нового checklist, затем scoped analyze и issue sync.
2. Добавить один параметризованный исполняемый тест в существующий
   `test_deployment_readiness_gates.py`: извлечь настоящее тело функции и
   `restore_previous_runtime`, подменить только внешние Compose/службы.
   Фиксировать отказы migration/query/drop и успех; отдельно failed
   compatibility. Получить RED прежнего тела до правки.
3. В `infra/scripts/cd-remote-runtime.sh` добавить явный `|| return` к
   downgrade, присвоению результата запроса роли и команде удаления роли.
   Не менять caller/миграцию/данные/флаги/образ или политику отката.
4. GREEN нового теста, весь модуль, связанные rollback/smoke/backup/image
   контракты, Bash/Ruff/process/fragment; независимые review и converge.
   Required checks на окончательном SHA, protected merge; новый Full/CD
   выполняет оператор выпуска отдельно. Срез не включает измерение и T0.

## T117/T118 — сверка F211 после принятия F298

Порядок для существующего инфраструктурного среза высокого риска. Уточнение владельца → независимое ревью требований → анализ связей → сверка существующих #8104 и #8105 → проверка → отдельное разрешение на публикацию и слияние. Каркас F298 и продуктовый код сохраняются.

1. Сопоставить старые и новые идентификаторы 24 файлов, сравнить замыкание зависимостей pytest и подтвердить все исходные платежные сценарии. Расхождения по измененным сценариям связать с их PR и доказательствами. Условие удержания блокировки при `SIGKILL` сохранять открытым по [сверке #8172](https://github.com/yshishenya/graf/issues/8104#issuecomment-7800937631), пока не подтверждено согласованное покрытие.
2. Через существующий `run_local_postgres_tests.sh --focused --partitioned` проверить обе версии распределителя на одном источнике. Исторический распределитель используется только в изолированной диагностической копии. Подсчитать длительность обеих сторон и сверить поотчетные результаты подготовки, исполнения и очистки.
3. В двух временных кластерах сверить связь фикстуры с локальным портом и контейнером. Проверить исчезновение соседа, чужой порт, отсутствие и неоднозначность своего контейнера. Использовать существующие проверки копирования и восстановления, проверить очистку файла и сброс кэша отдельно от успеха `dropdb`. Воспроизведенные дефекты очистки оформить явным результатом и пройти применимый порядок Spec Kit до правки. Фрагмент журнала нужен при изменении поведения.
4. T118 зависит от T117. Финальный PR проверяется штатным `scripts/validate-pr-checks.py` с актуальной основой и фактическим head. После штатного слияния обновить evidence в quickstart и пройти `scripts/validate-issue-closeout.py --verify-live` для каждой задачи.

## T119: восстановление подготовки системного пакета

Отдельный Python-помощник получает результат локального CLI из замороженного npm-набора. Только подтверждённая диагностическая последовательность APT 404 позволяет одну паузу и повтор. В `governance-fast` сам помощник входит в триггер подготовки. Обе серверные ветви `release-full` используют ту же команду. Контракты проверяют аргументы, число вызовов, код последнего отказа, смешанные ошибки и сохранение границы между системой и браузерным CDN. Не меняются доверие APT, общий повтор F299, сбор тестов и агрегирование результатов.
