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
The existing process preflight validates unreleased changelog fragments.
Archive catch-up runs via `scripts/ship_changelog.py`.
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

GitHub runs `governance-fast`, `macos-pr` and (when Windows or shared paths
change) `windows-pr` on PRs. Editing a PR title or description does not rerun
code checks. Local focused tests remain the normal development loop. Local
`infra/scripts/ci-local.sh --fast` / `infra/scripts/ci-local.sh --full` are
optional diagnostics, not additional pre-PR gates. One complete GitHub
`release-full` verifies the exact `master` commit before release via
`scripts/ship.py`.

For PR and `merge_group` runs, the workflow pins `GRAF_CI_BASE_REF` to the
event `base_sha` recorded in the receipt. Missing, invalid or unavailable bases
and a missing merge base fail before tests; moving `origin/master` cannot change
the selected diff. Manual dispatch retains a null event base and diagnostic
default selection, not PR/merge-group provenance. Server lint and compile run
once before selected server tests with the same commands and scope; a static
failure stops before those tests.

The `macos-pr` check runs Swift build, tests and ContractValidation for
native/API/cabinet/shared/unknown changes; only proven independent paths omit
native execution. If the scope requires native execution, a skipped execution
fails the check. Cancelled PR runs do not report a spurious failure in
`macos-pr` or `windows-pr`.

Strict base freshness and required PR checks on `master` were turned off on
2026-12-11/2026-12-12 by owner decision (see «Выпуск одной командой» and
«Ручная выкладка владельца»). Code receipts are retained for 90 days.

For an iterative macOS-only failure, manually dispatch `macos-diagnostic` on
the exact SHA instead of rerunning `release-full`. It runs no server component
job (`server-static`, `server-phases`, `server-parallel`),
publishes no authoritative evidence and cannot approve a release. After the
macOS problem is resolved, the release commit still needs one complete
`release-full` with both server and macOS components.

Use targeted tests during development, and rely on `governance-fast`,
`macos-pr` / `windows-pr`, and `release-full` before release.

## Validation Lanes

Every change records one lane from `docs/agent-guidance/development-flow.md`:

- **`scoped`**: ordinary product, UI, copy, infra, and bugfix changes — direct
  branch edit, focused tests, plain Russian PR description, and GitHub PR
  checks. Local `infra/scripts/ci-local.sh --fast` / `--full` are optional
  diagnostics only.
- **`high-risk`**: billing, deletion, migrations, audio capture, permissions,
  auth, privacy, deployment, and backups — document scope/risks, run targeted
  and integration tests, obtain one independent read-only code review, and run
  GitHub PR checks. Production rollout always requires explicit approval and
  `infra/scripts/cd-remote.sh --dry-run`.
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

Описание PR пишется коротким понятным русским текстом без SHA коммита.
Правка заголовка или описания не перезапускает `governance-fast`, `macos-pr` или `windows-pr`: их результат остаётся привязан к коммиту.
Смена целевой ветки PR тоже не запускает их сама — после неё нужен новый коммит или
ручной перезапуск проверок; до этого проверка перед слиянием отказывает из-за
несовпадения основы.

The PR must record the selected risk/validation lane, commands, result, and
commit SHA. The required `governance-fast` and `macos-pr` GitHub checks must agree
on that exact SHA and checked base; local evidence may supplement it but cannot replace it. Do not
run full CI after every local edit or every small commit.

Before merging a significant or high-risk slice, required GitHub fast and the feature
quickstart must pass. If the change affects capture, privacy, auth, storage,
infrastructure, deletion, diagnostics, deployment, UX/QA expectations, or a
shared code path, focused tests alone are insufficient.

### 3. Release candidate

Канонический выпуск сервера и приложения macOS выполняется одной командой `scripts/ship.py` (см. раздел «Выпуск одной командой (F304)» ниже):

```sh
scripts/ship.py                       # проверки и пробный прогон, без изменений в production
scripts/ship.py --deploy              # серверный выпуск в production + тег и GitHub Release
scripts/ship.py --deploy --with-macos # единый выпуск сервера + macOS (graf.pkg + graf-appcast.xml)
```

При редких миграциях объектного хранилища добавьте `--with-minio-backup`, чтобы деплой-бэкап включил полную копию MinIO (по умолчанию выполняется быстрый проверенный Postgres-only бэкап с `pg_dump`, `schema.sql`, `pg_restore --list` и `checksums.sha256`, а объектное хранилище защищено внешним Restic на Hetzner).

После выпуска журнал `CHANGELOG.md` и архив `changes/releases/` дополняет `scripts/ship_changelog.py --apply` обычным PR (отдельного PR подготовки перед выкладкой нет).

Прямой запуск `infra/scripts/ci-local.sh --full` всегда носит только диагностический характер (`next_gate=full_diagnostic_only`): единственным авторитетным полным CI для выпуска служит GitHub `release-full`.

Перед выкладкой в production выполняется `infra/scripts/cd-remote.sh --dry-run --branch master`; рабочий каталог при выкладке должен быть чистым.

### Closeout

После успешной выкладки сохраняйте метаданные о точном SHA, результате `release-full`, результате выкладки, smoke-проверках и статусе отката. Тег CalVer и GitHub Release создаёт `scripts/ship.py` (или `scripts/deploy.sh` / `scripts/publish_manual_release.py` при ручной выкладке владельца).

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

Неиспользуемые вспомогательные workflow (`ci-retry.yml`, `full-failure-report.yml`,
`governance-fast-shadow.yml` и `backup-restore-rehearsal.yml`) удалены, чтобы не
создавать лишний шум в Actions.

Рекомендуемый ритм серверных выпусков — 1–2 раза в неделю (плюс срочные
хотфиксы). Отдельный продакшен-деплой только ради обновления `CHANGELOG.md` не
выполняется.

- Красный `release-full` на коммите master перед выпуском чинится обычным PR.
- Если master ушёл вперёд раньше, чем запуск `master-full` стартовал, запуск
  пропускается (`master_full=superseded`).
- `scripts/ship.py` и `scripts/publish_manual_release.py` проверяют статус
  авторитетного `release-full` для точного SHA.

### Выпуск одной командой (F304)

Единый выпуск текущего коммита master (сервер или сервер + macOS):

```sh
scripts/ship.py                       # проверки и пробный прогон, production не затрагивается
scripts/ship.py --deploy              # серверный выпуск в production и публикация
scripts/ship.py --deploy --with-macos # сервер + macOS (нотаризация, Sparkle, graf.pkg и graf-appcast.xml)
scripts/ship.py --deploy --with-minio-backup # с полной копией MinIO для редких миграций хранилища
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
  полным CI коммита — это и есть состояние master.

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

С флагом `--with-macos` та же команда `scripts/ship.py --deploy --with-macos` после `deploy_result=pass` готовит (или переиспользует уже готовый) нотаризованный macOS-установщик и кандидат-архив, создаёт тег и черновой GitHub Release, загружает входы и запускает Sparkle-подпись (`release-app-update.sh --phase publish`), прикрепляет `GRAF-<V>.pkg`, публикует GitHub Release, атомарно обновляет `GRAF-<V>.zip`, `graf.pkg` (`/download`) и `graf-appcast.xml` через `infra/scripts/publish-appcast-remote.sh --pkg` и проверяет живую ленту (`--verify-feed-only`). При сбое проверки на `/download` или ленте откатываются все три файла.

### Full CI decision rule

Use this rule when deciding whether to spend the longer run:

- local edit: focused check;
- ready slice or PR: required GitHub `governance-fast` and `macos-pr` on exact PR SHA;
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
signing keys. `scripts/ship.py --deploy --with-macos` then publishes the signed
archive, verified `graf.pkg` and signed appcast atomically through
`infra/scripts/publish-appcast-remote.sh --pkg`: the versioned archive is
installed first, `graf.pkg` second, and `graf-appcast.xml` last; previous
`graf.pkg` and `graf-appcast.xml` copies are retained for rollback, a failed
live verification rolls back all three files, and a repeated identical
publication is a no-op. There is no manual owner copy step in the normal
release path. The one-time Developer ID migration above remains manual and
never changes the live appcast.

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
  `deploy_result=pass_with_failed_post_deploy` и код выхода 1. `ship.py`
  принимает только точный `deploy_result=pass`, поэтому публикация
  выпуска не происходит.
- Что делает оператор после сбоя: прочитать `*_reason`, устранить причину и
  повторить `scripts/deploy.sh`; если выкладка уже верна, а нужен только выпуск —
  `python3 scripts/publish_manual_release.py` после ручной проверки причины.
- `not_applicable` допустим только с причиной (`no_backfill_run_recorded`).

### Restore rehearsal cadence

The restore rehearsal restores the whole Postgres dump and the whole object
store into disposable targets. It no longer runs inside every release, because
it dominated release time; the release still creates and reports its own fresh
backup and blocks without one. The rehearsal now runs weekly and on demand:

- `graf-restore-rehearsal.timer` (`infra/scripts/rehearse-restore-on-host.sh`) и
  `hetzner-restic-verify.timer` на прод-хосте — еженедельная проверка по расписанию;
- `infra/scripts/rehearse-restore-scheduled.sh --dry-run|--execute` — the same
  check from a workstation, rehearsing the newest backup under
  `/opt/projects/2brain-rec/backups/` unless `--backup-reference` names one.

Backup retention is a separate operator job: `infra/scripts/prune-rec-backups.sh`
(dry-run default, `--execute` explicit, root `TWOBRAIN_BACKUP_ROOT`) and
`graf-rec-backup-prune.timer`. It deletes only dated GRAF backup directories
older than the configured window and never the newest copy. Install/disable and
rollback are documented in `docs/runbooks/backup-retention.md`.

CI has no production host access: every job runs on GitHub-hosted runners, no
workflow uses SSH and Actions holds no deploy key. Scheduled restore checks
therefore run directly on the host via systemd timers or from a workstation with
SSH access. A failing weekly run means the restore proof is missing; treat it as
a blocked rollout trigger, not as noise.

### Release checklist

- [ ] Release window, owner and included Feature IDs are recorded.
- [ ] Each included PR has fast evidence on its own exact SHA.
- [ ] Authoritative Full CI (`release-full`) passed on the exact `master` commit.
- [ ] `scripts/ship.py` dry-run passed; production execute (`scripts/ship.py --deploy` or `scripts/ship.py --deploy --with-macos`) waits for explicit approval.
- [ ] After release, `scripts/ship_changelog.py --apply` catches up `CHANGELOG.md` and `changes/releases/` in a normal PR.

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
- Libraries, CLI tools, and anything consumed as a dependency use Semantic
  Versioning: `vMAJOR.MINOR.PATCH`.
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
scripts/ship.py                       # dry-run
scripts/ship.py --deploy              # server release
scripts/ship.py --deploy --with-macos # server + macOS release
```

To pin a specific CalVer explicitly, pass `--version vYYYY.MM.DD.N`.

After publication, run `scripts/ship_changelog.py --apply` and commit the updated `CHANGELOG.md` and `changes/releases/` in a normal PR.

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

## Evidence Safety

Evidence must be metadata-only unless a spec explicitly allows more. Do not
commit raw audio, transcript text, credentials, tokens, signed URLs, passwords,
live local paths, private screenshots, private meeting content, or real account
identifiers.

## F301 trial selection and flaky register

The F301 selection map is trial-only. It is enabled by `GRAF_CI_F301_SELECTION=1`
and never changes the default `governance-fast` set: it only adds proofs and
keeps the existing groups, strict database isolation and PostgreSQL
requirement. Do not enable it in a required check before the paired measurement
(20 comparable PRs per side; absolute p95 ≤ 32.6 min and ≤ +5 min) and a
successful shadow period.

`scripts/flaky_test_register.py` records confirmed flaky tests without
quarantining them. A failure resets the consecutive-success counter; a record
reaches `verifying` only after 50 consecutive passes and can be marked
`observed` only with a recorded cause. The register never exempts a test from a
release gate.

The pinned resource set (`infra/ci/resources/`) remains deferred: the manifest
is empty until a trusted acquisition records real versions, sizes and SHA-256
values, and consumers must not switch to it earlier. Until then the existing
download-based preparation remains in force and its failures are not hidden.
