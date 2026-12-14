# Задачи F300: стабильная проверка истории кабинета macOS

- **Режим**: `significant-feature`
- **Основная задача**: [yshishenya/graf#8186](https://github.com/yshishenya/graf/issues/8186)
- **Сценарий**: US1 из [спецификации](spec.md). Независимо проверяется целевым нативным тестом. Порядок: T001 → T002 → T003 → T004.

## Umbrella

- [X] T005 [US1] Завершить связь umbrella #8186 с принятыми T001–T004 и зафиксировать итоговый closeout после проверки всех критериев. (Issue #8186)

## US1 — Проверка истории на первом запуске (P1)

- [X] T001 [US1] Добавить воспроизводимую проверку разделённого POST и принимать только полный запрос в `apps/macos/Shared/Tests/DesktopCabinetWorkspaceTests.swift` (FR-003, SC-002).
- [X] T002 [US1] В `apps/macos/Shared/Tests/DesktopCabinetWorkspaceTests.swift` ждать события текущего перехода в пределах 5 с, сохранив исходные предметные проверки (FR-001, FR-002, FR-004).

## Доказательства

- [X] T003 [US1] Выполнить две серии по 50+ прогонов, ещё 5 целевых и 1 полный прогон класса под нагрузкой, а также штатный запуск полного набора по `specs/300-cabinet-history-test/quickstart.md`; записать результаты и ограничения в `specs/300-cabinet-history-test/validation.md` (SC-001, SC-002).
- [X] T004 [US1] Подготовить `changes/unreleased/F300.yaml` и PR с обязательными проверками на точном SHA. Не считать PR или выпуск принятыми до подтверждения ворот из `specs/300-cabinet-history-test/quickstart.md` (SC-003).

## GitHub issue links

- T001 (Issue #8190)
- T002 (Issue #8190)
- T003 (Issue #8190)
- T004 (Issue #8190)
- T005 (Issue #8186)

T001–T004 образуют один сценарий реализации в [yshishenya/graf#8190](https://github.com/yshishenya/graf/issues/8190), а T005 фиксирует итоговую приёмку umbrella #8186.
