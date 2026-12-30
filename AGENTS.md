# Agent Operating Guide

This repository uses GitHub Spec Kit for spec-driven development. Classify the
risk and validation lane before changing files. Significant or high-risk product
and implementation work must follow the Spec Kit flow; low-risk direct lanes are
allowed only when `docs/agent-guidance/spec-kit-flow.md` says the scoped
validation is enough.

Codex reads `AGENTS.md` automatically. Keep this file as the short operating
router; put long-lived details in `docs/agent-guidance/`. Do not add a parallel
root `RULES.md` for Codex unless a separate tool explicitly requires it.

Context policy: keep always-on rules and pointers here; put task-specific
procedures in one scoped guidance file and read that file only when relevant.
Do not duplicate a detailed rule between this file and `docs/agent-guidance/`.

## Общение с пользователем

Отвечай на языке пользователя, если он не попросил иначе. Пиши просто и
понятно. В русскоязычных ответах не используй англицизмы, если есть точное и
привычное русское слово. Сохраняй названия продуктов, команды, пути,
программные обозначения и необходимые технические термины, когда перевод
ухудшает точность. Непонятный термин кратко объясняй при первом использовании.

## Project context and routing

Product: `GRAF`, a self-hosted meeting capture and transcription product with a
macOS system-audio-first MVP. Removed legacy audio routing is not recoverable.

- Product baseline: `docs/prd-voice-layer-final.md`.
- Merged implementation status: `docs/current-product-status.md`.
- Guidance index: `docs/agent-guidance/README.md`.

Read the guidance index first, then only the file for the task:

- `codex-worktrees.md` — project root and worktree source of truth.
- `spec-kit-flow.md` — risk lanes and Spec Kit sequence.
- `product-gates.md` — capture, privacy, AI, deletion, reference-fidelity and
  third-party provenance gates.
- `tracker-policy.md` and `github-issue-canon.md` — tasks and GitHub issues.
- `release-and-validation.md` — CI, deployment, release, and evidence.
- `macos-notarization.md` — Developer ID, notarization, stapling, and Sparkle.

Closer nested `AGENTS.md` files govern their subtree. This file and
`docs/agent-guidance/` provide the shared project guidance.

## Workspace and source of truth

Start new Crisp Codex sessions from `/Users/yshishenya/Documents/crisp`.
Do not infer active work from a physical `.codex/worktrees` folder name. Anchor
work from the current branch, `specs/<number>-<slug>/`, `.specify/feature.json`,
and the active `tasks.md`. Use permanent worktrees only when explicitly asked;
otherwise Codex worktrees are disposable.

Use the Codex skill names for Spec Kit, including `$speckit-specify`,
`$speckit-plan`, `$speckit-analyze`, `$speckit-taskstoissues`, and
`$speckit-implement`; the guidance index has the complete sequence.

## Единственное приложение для локальных проверок macOS

Все ручные и сквозные проверки выполняй в `/Applications/GRAF Dev.app`.
Перед сборкой или запуском приложения прочитай `docs/agent-guidance/local-development.md`.
Не создавай и не запускай отдельные GRAF Local/Preview/Test или копии приложения
из worktree и `/tmp`; не запускай исполняемый файл через `swift run`.
Обновляй единственный GRAF Dev через существующий `dev-harness` с сохранением
bundle ID, подписи и разрешений. Ошибка этого пути не разрешает обход:
исправь причину, сохрани защитные проверки. Исключение — только прямое
указание пользователя на отдельную копию; общее разрешение на тесты им не является.

## Режим фокуса на продажи (решение владельца от 2026-12-19, обновлено 2026-12-20)

- **Упрощённые две дорожки разработки:** обычные продуктовые, интерфейсные, витринные, текстовые правки и точечные исправления ошибок идут прямым коротким PR (`scoped` lane) с автотестом и понятным русским описанием — без создания новой папки `specs/308+`, без 10-шагового Spec Kit и без лишних дочерних issues. Для опасных изменений (деньги/оплата, удаление данных, миграции БД, аудиозахват, права доступа) обязательны краткая фиксация границ, автотесты и независимое ревью кода.
- **Инфраструктура без запрета (обновление от 2026-12-20):** мораторий на доработку CI, релизного пайплайна, harness, PostHog-инфраструктуры и системной консоли (`F254`) снят по решению владельца — такие изменения разрешены, когда нужны для нормальной доработки и выпуска продукта. Лишнюю церемонию при этом не возвращаем: работаем короткими PR с автотестами и независимым ревью для рискованных правок.
- **Ритм выпусков и CI:** серверные выпуски — 1–2 раза в неделю (или срочный хотфикс); продакшен-выкладки только ради обновления `CHANGELOG.md` не делаются. `master-full` работает раз в сутки ночью и вручную (не на каждый коммит).
- **Заметки для пользователей:** описания обновлений (включая Sparkle) пишутся коротким человеческим языком (3–5 пунктов), без внутренних ID задач, имён тестов и служебных логов.
- **Защитные границы не ослабляются:** публичная сборка macOS — только Developer ID + нотаризация + stapling; секреты и приватные данные запрещены в коде и логах; без автослияния и без продакшен-деплоя без явного разрешения владельца.

## Development flow

Choose a risk/validation lane from `docs/agent-guidance/spec-kit-flow.md` and
record it in the final response or PR. Docs-only and tiny low-risk changes may
use the scoped lane. New features, architectural slices, and high-risk work
use the full Spec Kit sequence; `$speckit-constitution` is for governance
changes. Clarify is mandatory for capture, privacy, auth, backend,
infrastructure, deletion, diagnostics, and high-risk UX work.

The canonical significant/high-risk GRAF path is `specify → clarify → plan →
checklist → tasks → analyze → taskstoissues → implement → converge →
validation/release gates`. The shorter upstream six-step workflow is not a
complete GRAF path. Custom checklist state is reviewer-owned; implementation
must read it as a gate and must not mark review items complete. Before
implementation, automatically start an independent read-only reviewer agent for
every reviewer-owned checklist without waiting for separate user confirmation.
That reviewer may mark `[x]` only evidence-backed items, must leave unsupported
items unchecked with reasons, must reread the checklist and report checked and
unchecked totals, and may edit only the checklist plus its review report; it
must not change code, specs, plans, tasks, governance, PRs, GitHub state,
commits, releases or deployments.

<!-- SPECKIT START -->
For feature-specific context, read only the active paths reported by
`.specify/feature.json` and `.specify/scripts/bash/check-prerequisites.sh
--json --paths-only`. Do not infer a feature from file mtime, a physical
worktree folder name, or a plan pointer in this file. Read the active feature's
`spec.md`, `plan.md`, `tasks.md` and `quickstart.md` plus only the guidance
files required by its risk lane. Keep this root file stable across features.
<!-- SPECKIT END -->

## Tracking and product gates

`tasks.md` is the implementation source of truth. GitHub issues are the external
tracker. Use `$speckit-taskstoissues` after planning when executable tasks and a
GitHub remote exist; follow the tracker policy and managed issue-canon block
below. Do not use Linear.

For capture, transcription, storage, AI, auth, deletion, diagnostics,
deployment, or user-facing workflow, read the constitution, product baseline,
current status, and `product-gates.md` before editing. Keep the MVP
system-audio-first, preserve visible manual capture controls, never put
MediaScribe credentials in the desktop app, and keep deletion copy within GRAF's
control. UI may faithfully reproduce the approved Krisp UX/UI/IA reference, but
must pass accessibility, reference-fidelity, independent-implementation and
third-party asset-provenance review.

## Validation and release

Use `release-and-validation.md` for the selected lane and closeout evidence.
Since 2026-12-12 `governance-fast` and `macos-pr` (plus `windows-pr` when Windows/shared paths change) still run on PRs but no
longer block merge (owner decision; protection backup in `.dev/`). When their evidence is
wanted, it is bound to the exact PR SHA and checked base. Use the common
`scripts/validate-pr-checks.py` for current evidence; text-only edits do not rerun code. `infra/scripts/ci-local.sh --fast` / `--full` remain
available as local diagnostic/fallback lanes; `infra/scripts/cd-remote.sh
--dry-run` is required before production execution.

Ручная выкладка владельца: `scripts/deploy.sh` (чистый master, без ожидания CI, около 5 минут);
не возвращай блокирующие проверки и ожидание CI без прямой просьбы владельца.

Выпуск с полным CI, тегом и GitHub Release — одна команда `scripts/ship.py`:
- `scripts/ship.py` — проверки и пробный прогон без изменений в production;
- `scripts/ship.py --deploy` — выкладка сервера в production и публикация;
- `scripts/ship.py --deploy --with-macos` — единый выпуск сервера и приложения macOS (Developer ID, нотаризация, Sparkle и атомарная публикация `graf.pkg` + `graf-appcast.xml`);
- `--with-minio-backup` — опционально включает полную копию MinIO при редких миграциях хранилища (по умолчанию деплой делает быстрый проверенный Postgres-only бэкап, а MinIO защищён внешним Restic на Hetzner).

`scripts/ship.py` берёт текущий коммит master и его полный CI (`release-full`: использует готовый ночной/ручной прогон или запускает новый).
С 2026-12-19 `master-full` не запускается автоматически на каждый push в master (работает раз в сутки
ночью и вручную).
Отдельного PR подготовки и ручной заморозки кандидата нет; продакшен-выкладки только ради
обновления `CHANGELOG.md` не делаются. Красный полный CI на master чинится обычным PR.
Ветка PR не обязана быть на самом свежем master: строгая основа в защите ветки снята.
Журнал изменений после выпуска дополняет `scripts/ship_changelog.py --apply` обычным PR.
Описание PR пишется коротким понятным русским текстом без SHA коммита; правка заголовка или описания не перезапускает проверки кода (`pr-metadata` удалена).

Auto-fix в приложении Claude Code включён по умолчанию. После `gh pr create`
агент проверяет `get_status`, при необходимости привязывает PR через `bind_pr`
и включает `set_monitor` с `auto_fix: true` и URL PR, не спрашивая отдельно.
Если приложение отказывает (PR открыт не аккаунтом владельца), агент называет
причину в отчёте. Это разрешение только на Auto-fix: автослияние
(`auto_merge`) без прямой просьбы не включать, PR не сливать и CI вручную не
опрашивать.

Public GRAF macOS distribution is Developer ID-only. Notarization, stapling,
Gatekeeper, Sparkle signature, and live appcast checks are mandatory; the full
procedure is in `macos-notarization.md`. Never publish a non-notarized build.

Never reset or discard user changes. Feature work writes an owned changelog
fragment under `changes/unreleased/`; the release operator alone assembles root
`CHANGELOG.md` for a frozen release candidate.

For a sole-owner public repository with no independent collaborator, GitHub
required-approval count may be `0`; merge eligibility then comes from recorded
owner/agent review, reviewer-owned Spec Kit checklists, convergence and all
required checks. Agent review comments are evidence, not a reason to bypass
linear history, stale-SHA, status-check or release gates.

<!-- SPECKIT RELEASE VERSIONING START -->
## Правила релизов и версий

- Каждый релиз должен иметь tag, GitHub Release и понятный русский changelog/release notes.
- Product apps, deployed services и release-train bundles версионируй через CalVer: `vYYYY.MM.DD.N`.
- Libraries, CLI tools, reusable Spec Kit extensions и bootstrap wrappers версионируй через SemVer: `vMAJOR.MINOR.PATCH`.
- Человекочитаемый postfix релиза пиши в GitHub Release title, не в stable tag: например `v2026.06.18.1 - release-rules`.
- Prerelease suffix используй только для настоящих prerelease: `-alpha.N`, `-beta.N`, `-rc.N`.
- Release notes должны быть на русском и содержать: что изменилось, validation evidence, compatibility/migration impact, known limitations и ссылки на PR/issues.
<!-- SPECKIT RELEASE VERSIONING END -->

## Repository Hygiene

Do not commit secrets. Never write real credentials, API keys, tokens, signed
URLs, passwords, live secret paths, raw audio, transcript text, or private
meeting content into specs, plans, tasks, logs, screenshots, diagnostics, or
evidence.

Spec Kit project files expected in git (except ignored per-worktree state):

- `.specify/`
- `AGENTS.md`
- `specs/` once features are created
- `docs/agent-guidance/`

Generated Spec Kit skills are project-local under `.agents/skills/speckit-*`,
committed with the repository, recorded in the bootstrap lock, and verified by
`speckit-bootstrap . --doctor --frozen`. Legacy user-level copies are not the
project source of truth and must not be deleted automatically.

Keep generated build/cache/secret files out of git through `.gitignore`.

## Useful Local Commands

```sh
specify --version
specify version
specify self check
specify integration list
specify extension list
speckit-bootstrap . --doctor --frozen
python3 scripts/check_spec_kit_governance.py
.specify/scripts/bash/check-prerequisites.sh --json --paths-only
infra/scripts/ci-local.sh --fast
infra/scripts/ci-local.sh --full
scripts/ship.py
scripts/ship.py --deploy --with-macos
```

<!-- SPECKIT GITHUB ISSUE START -->
## Правила GitHub issues

- `tasks.md` остается источником правды по реализации.
- GitHub issues используются как внешний трекер выполнения, review, PR-связей и evidence.
- Все GitHub issues в этом репозитории следуют `docs/agent-guidance/github-issue-canon.md`.
- Все GitHub issue titles, issue bodies, PR descriptions, status comments, closure comments и sync notes по умолчанию пиши на русском.
- Пиши простым, понятным языком, чтобы текст был ясен не только инженерам, но и обычным участникам проекта.
- Для Spec Kit task-backed issues используй ровно один title format: `[<feature>][<priority>][<area>] T###: <русский результат>`.
- Не используй bare `T###: ...` titles в bootstrapped repositories с `github-issue-canon`; это fallback только для репозиториев без project canon.
- Не создавай дубли GitHub issues. Сначала ищи существующие issue по номеру фичи, task ID, ссылке и заголовку.
- В PR используй `Fixes #...`, `Closes #...` или `Resolves #...` только для issues, которые PR закрывает полностью; для частичной связи используй `Refs #...` или `Part of #...`.
- Когда задача отмечена `[X]` в `tasks.md`, закрывай соответствующий GitHub issue только после проверки evidence и добавляй подробный понятный closure comment: что закрыто, почему важно, как проверено, что не входит, какой PR и task закрыты.
- Если GitHub issue закрыт, но `tasks.md` еще открыт, сначала проверь реализацию и evidence, а не отмечай задачу выполненной молча.
<!-- SPECKIT GITHUB ISSUE END -->

Обязательные секции issue body, в таком порядке:

- `Кратко`
- `Контекст`
- `Проблема`
- `Проверенные факты`
- `Границы задачи`
- `Критерии приемки`
- `Что проверить перед закрытием`
- `Заметки по реализации`
- `Ссылки`

Используй labels как structured metadata: `feature:<number>`,
`priority:P0`-`priority:P3`, `area:<name>`, `gate:<name>` и `type:<name>`.
