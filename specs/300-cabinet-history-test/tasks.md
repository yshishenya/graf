# Задачи F300: стабильная проверка истории кабинета macOS

- **Режим**: `significant-feature`
- **Основная задача**: [yshishenya/graf#8186](https://github.com/yshishenya/graf/issues/8186)
- **Сценарий**: US1 из [спецификации](spec.md). Независимо проверяется целевым нативным тестом. Порядок: T001 → T002 → T003 → T004 → T005.

## US1 — Проверка истории на первом запуске (P1)

- [X] T001 [US1] Добавить воспроизводимую проверку разделённого POST и принимать только полный запрос в `apps/macos/Shared/Tests/DesktopCabinetWorkspaceTests.swift` (FR-003, SC-002).
- [X] T002 [US1] В `apps/macos/Shared/Tests/DesktopCabinetWorkspaceTests.swift` ждать события текущего перехода в пределах 5 с, сохранив исходные предметные проверки (FR-001, FR-002, FR-004).

## Доказательства

- [X] T003 [US1] Выполнить две серии по 50+ прогонов, ещё 5 целевых и 1 полный прогон класса под нагрузкой, а также штатный запуск полного набора по `specs/300-cabinet-history-test/quickstart.md`; записать результаты и ограничения в `specs/300-cabinet-history-test/validation.md` (SC-001, SC-002).
- [X] T004 [US1] Подготовить `changes/unreleased/F300.yaml` и PR с обязательными проверками на точном SHA. Не считать PR или выпуск принятыми до подтверждения ворот из `specs/300-cabinet-history-test/quickstart.md` (SC-003).
- [X] T005 [US1] Сверить результаты T001–T004 из `specs/300-cabinet-history-test/validation.md` с PR #8192, задачей #8190 и записью выпуска `changes/releases/v2026.12.10.1/F300.yaml` в режиме `significant-feature`. (Issue #8186)

## GitHub issue links

- T001 (Issue #8190)
- T002 (Issue #8190)
- T003 (Issue #8190)
- T004 (Issue #8190)
- T005 (Issue #8186)

В PR #8192 и выпуске [v2026.12.10.1](https://github.com/yshishenya/graf/releases/tag/v2026.12.10.1) совпадает содержимое файла тестов. [Полная проверка](https://github.com/yshishenya/graf/actions/runs/48417451297) прошла на коммите `e2243d9eaf2c986e388e8c2fad199598337f19f2`.
