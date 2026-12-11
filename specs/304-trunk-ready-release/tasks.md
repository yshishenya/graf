# F304 — задачи

- [X] T001 Разбор процесса с цифрами и целевая схема: `analysis.md`, `spec.md`, `plan.md`.
- [X] T002 [US1] Workflow `.github/workflows/master-full.yml`: на `push` в master запускать `release-full` с идентификатором `rc-sha-<коммит>`; пропуск, если master уже ушёл вперёд; тест `tests/governance/test_master_full_workflow.py`. (FR-001, FR-002, SC-001)
- [ ] T003 [US2] `governance-fast` и `macos-pr` не запускаются на `edited`; `validate-pr-checks.py` берёт последний запуск кода. (FR-007, SC-004)
- [ ] T004 [US2] Убрать `Exact source SHA` из `validate-pr-metadata.py`, шаблонов PR и сценариев синхронизации. (FR-008)
- [ ] T005 [US3] `scripts/ship.py`: выпуск зелёного коммита без PR подготовки; приложение — по необходимости. (FR-002–FR-006, SC-002, SC-003, SC-005)
- [ ] T006 [US3] Автоматический PR с журналом изменений после выпуска. (FR-003)
- [ ] T007 [US2] Снять требование строгой основы в защите ветки master; обновить `docs/agent-guidance/release-and-validation.md` и `AGENTS.md`.
- [ ] T008 [US4] Список нестабильных тестов с задачами и ночной повторный прогон master. (FR-010)
- [ ] T009 [US3] Приёмка: три выпуска подряд через новый путь с замерами. (SC-002, SC-003)
- [ ] T010 [US3] Удалить прежний путь выпуска и его тесты. (FR-009)
