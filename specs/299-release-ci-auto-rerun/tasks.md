# Tasks: F299 — повтор проверок и журнал выпуска

Umbrella: #8184. У каждой истории отдельная проверка в `quickstart.md`.

- [X] T000 Сверить фичу и обязательные проверки PR на точном SHA по `specs/299-release-ci-auto-rerun/quickstart.md`. (Issue #8184)
- [X] T001 [US1] Написать положительные и отрицательные проверки в `tests/governance/test_release_ci_retry.py`, реализовать классификацию и ограниченный повтор в `scripts/release_ci_retry.py`; включая двух кандидатов на одном SHA и точную проверку записи резервации, производный отказ, недоступные данные и переход попытки без повторной мутации. (Issue #8187)
- [X] T002 [P] [US2] Проверить и реализовать журнал и замеры в `tests/governance/test_release_timing.py` и `scripts/release_timing.py`: вложенные шаги, код выхода, накапливаемый JSON, недоступная запись и закрытые права. (Issue #8188)
- [X] T003 [US3] Добавить сквозные сценарии в `tests/governance/test_release_driver_retry.py`, подключить ожидание и диагностику в `scripts/release.sh`, обновить `docs/agent-guidance/release-and-validation.md` и `changes/unreleased/F299.yaml`. Проверить все истории без выпуска и без изменения `decide`, `deploy`, `publish`. (Issue #8189)

Локальные доказательства и границы проверки: [validation.md](validation.md). T000 и приёмка GitHub остаются открытыми до проверок на точном SHA.
