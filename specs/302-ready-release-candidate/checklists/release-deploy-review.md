# F302 — отчёт независимой проверки чеклиста `release-deploy.md`

**Владелец отметок — независимый проверяющий.** Проверялся срез изменений ветки
`claude/brave-hamilton-57fcdb` (PR #8253, база `master`), последняя открытая
задача реализации — T003. Отметки не заменяют приёмку T005, реальный выпуск,
CI или разрешение на выкладку.

## Что прочитано и что запущено

- `git diff master...HEAD` и полный diff последнего коммита `a3010f4a9`
  (T003): `infra/scripts/release-images.py`, `infra/scripts/cd-remote.sh`,
  `scripts/release.sh`, `scripts/release_candidate_state.py`,
  `scripts/release_timing.py`, `scripts/release_metrics.py`, тесты, документы,
  changelog-фрагмент.
- `specs/302-ready-release-candidate/{spec,plan,tasks}.md`,
  `docs/agent-guidance/release-and-validation.md`.
- `infra/scripts/cd-remote.sh`, `infra/scripts/cd-remote-runtime.sh`,
  `scripts/release-images.py`, `scripts/release_candidate_state.py`,
  `scripts/release_metrics.py`, `scripts/release_timing.py`.
- Разрешённый набор тестов:
  `python3 -m pytest tests/governance/test_release_images.py
  tests/governance/test_release_ready_candidate.py
  tests/governance/test_release_timing.py -q` → **261 passed in 22.69s**.
- `tests/governance/test_release_metrics.py` прочитан как источник, но не
  запускался: файл вне разрешённого набора. На него ниже дана ссылка только как
  на наличие проверки, без заявления о результате.

Не выполнялись: `release.sh`/`cd-remote.sh` с реальной версией, `ssh`,
docker build на хосте, GitHub, git-состояние, коммиты, ветки.

## Отметки и основания

| Пункт | Итог | Доказательство |
| --- | --- | --- |
| CHK001 | `[x]` | Подготовка строит образы вне пути выкладки, а выкладка их не пересобирает и не подменяет. `scripts/release.sh:990-993` вызывает подготовку образов только в режиме `prepare`, до `record_ready_state` (`scripts/release.sh:995-996`). `infra/scripts/cd-remote.sh:425-441` собирает образы на хосте выкладки в отдельном временном worktree и не двигает боевой checkout; тест `test_remote_prepare_images_builds_in_a_detached_worktree` подтверждает `prepare_images_result=pass`, неизменный `HEAD` и единственный worktree. `infra/scripts/cd-remote.sh:506-520` до `git reset --hard` (`:537`) и до вызова runtime (`:538-540`) сверяет digest из снимка с кешем хоста через `cache-status --expect`; расхождение/пропажа кеша дают `prepared_images_mismatch` до production-действий (`test_remote_refuses_a_changed_image_cache_before_the_predecessor_check`). При повторном использовании `build_targets` заново проверяет каждый образ и при несовпадении падает жёстко, а не пересобирает (`infra/scripts/release-images.py:389-395`, `test_prepared_image_cache_builds_once_then_confirms_without_rebuild`). Источник образов (build/cache) пишется в журнал: `release-images.py:562`, `cd-remote-runtime.sh:1176`, поэтому пересборка не «незаметна». |
| CHK002 | `[x]` | Отказ при `stale`: `scripts/release_candidate_state.py:151-152` (предел `MAX_AGE` 24 ч, `:28`), тест `test_stale_snapshot_blocks`. Подмена SHA: `release_candidate_state.py:145-146` (`belongs to another source SHA`), `test_move_of_source_sha_blocks`; выкладка сверяет `source_sha` кандидата с выкатываемым SHA (`cd-remote.sh:262-263`). Подмена/пропажа кандидата, решения и доказательства: пересчёт `sha256` в `release_candidate_state.py:153-163`, тесты `test_substituted_input_blocks` (три параметра) и `test_missing_input_blocks`. Подмена digest образов: `release-images.py:474-490` (`expected == identities`), тест `test_prepared_image_cache_builds_once_then_confirms_without_rebuild` (чужой digest → «differ from the prepared snapshot») и `test_remote_refuses_a_changed_image_cache_before_the_predecessor_check`. Прежний полный путь сохранён: образы готовятся только при `prepare_mode` (`release.sh:990`), есть аварийный `--skip-image-prepare` (`release.sh:801-805`), снимок без образов проходит проверку (`test_snapshot_without_images_still_verifies`), тогда выкладка собирает образы в своей попытке с `images_source=build` (`test_prepared_image_cache_builds_once_then_confirms_without_rebuild`, первый вызов), это же зафиксировано в `changes/unreleased/F302.yaml`. Ограничение: старый путь `<версия> --deploy` сохранён структурно (композиция режимов), но сквозного прогона в CI нет — покрытие юнит-уровневое. |
| CHK003 | `[x]` | Измеримость: `scripts/release_timing.py:16-24` объявляет шаги `images`, `ready`, `images:prepare`, `ready:record`, `deploy:ready`; без этого (исправлено в T003) журнал молча выключался после решения и терял время выкладки — тест `test_ready_and_image_steps_are_typed` проходит. Разделение фаз: `scripts/release_metrics.py:229-248` относит `prep/train/ci/decide/images/ready` к подготовке, `deploy/publish` — к выкладке, и печатает `prepare_seconds`/`deploy_seconds` отдельно (`release_metrics.py:285-286`). Полный путь от изменения не подменяется: `prepare_seconds` содержит весь путь подготовки, а `release_path`/`lead_hours` в том же модуле меряет срок от изменения до выпуска; цель 5 минут относится только к `deploy_seconds`. Ограничение: фактическое p95 ≤ 5 минут на трёх последовательных выпусках — это T005, в `tasks.md` он ещё `[ ]`; в изменении есть только офлайн-проверка измеримости, реальных замеров нет. Пункт отмечен за измеримость и не-подмену полного пути, а не за достижение p95. |

## Итог

- Отмечено: **3 из 3**.
- Открытых пунктов: **0**.
- Это допуск по чеклисту требований к срезу T003, а не результат реального
  выпуска и не разрешение на выкладку.

## Влияние на защитные свойства (проверено)

- **exact-SHA**: не ослаблен. Кешированные образы проверяются с привязкой к SHA
  (`release-images.py:187-200` требует метку и переменную `GRAF_DEV_SOURCE_SHA`),
  `cache-status` вызывается с `--source-sha "$expected_sha"`.
- **Единственный `release-full`**: не ослаблен. Шаг образов не запускает Full;
  подготовка по-прежнему делает один шаг `ci`, выкладка переиспользует
  авторитетное доказательство (`cd-remote.sh:327-328`).
- **backup, миграции, smoke, готовность после smoke, rollback**: не изменялись.
  `cd-remote-runtime.sh` в T003 не тронут (`git show --name-only`), проверка
  образов стоит до вызова runtime (`cd-remote.sh:506-540`).
- **подпись и нотаризация macOS**: не затронуты; macOS-файлы в T003 не менялись,
  подготовка по-прежнему дожидается сборки приложения и вызывает
  `start_app_sign` после записи снимка (`release.sh:989-997`).

## Остаточные замечания (не блокируют отметки)

1. Между `cache-status --expect` (`cd-remote.sh:510`) и последующей пересборкой
   в `build_targets` (`release-images.py:389`) есть узкое окно: если файл кеша
   исчезнет между этими вызовами, выкладка пересоберёт образы из того же точного
   SHA. Окно закрыто блокировкой выкладки (`flock`), а журнал покажет
   `image_prepare_source=build`, поэтому это не «незаметная» подмена SHA.
2. `--skip-ready-snapshot` (появился раньше, в T002) полностью обходит проверку
   входов; `--skip-image-prepare` пропускает только заблаговременную сборку
   образов и возвращает прежнее поведение. Оба флага — документированные
   аварийные, T003 их не вводил.
3. p95 ≤ 5 минут (T005) и любой реальный выпуск этим отчётом не подтверждены.
