# Tasks: Одна страница «Тариф и оплата» вместо «Обзора оплаты» и «Подписки»

**Feature**: 306. **Lane**: high-risk. **Source**: [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md), [contracts/](contracts/), [quickstart.md](quickstart.md).
**Umbrella issue**: [#8326](https://github.com/yshishenya/graf/issues/8326). Источник находки: [#8313](https://github.com/yshishenya/graf/issues/8313).

**Статус**: реализация выполнена (T001–T020), PR проверяется; T021–T023 — после проверки и разрешений владельца. Три вопроса из [ux-preview.md](ux-preview.md) подтверждены владельцем 2026-12-13 («Да, все три»). Старт после слияния PR 8319.

Формат: `- [ ] T### [P] [US#] Описание с путём`. `[P]` — задачи на разных файлах без зависимости. Каталог кабинета: `apps/server/src/twobrain_rec_server/cabinet/` (дальше `CAB/`). Тесты: `apps/server/tests/`.

## Phase 1: Подготовка

- [X] T001 Проверить, что PR 8319 (фича 305) слит в `master`, и создать ветку реализации от свежего `master`; если не слит, остановиться и сообщить владельцу. Файлы не меняются. Записать в `validation.md` дату и текст подтверждения владельцем трёх вопросов из [ux-preview.md](ux-preview.md) (без подтверждения реализацию не начинать). Gate для всех следующих задач. (Issue #8330)
- [X] T002 Снять эталон «до» (после слияния PR 8319, на нетронутом коде; блокирует T003): на синтетических фикстурах из таблицы состояний [contracts/page-layout.md](contracts/page-layout.md) сохранить рендер `/billing/subscription` и `/billing` (суммы, даты, поля форм, тексты согласий) в `specs/306-billing-subscription-merge/evidence/baseline/`; реальных данных не использовать. Нужен для T019. (Issue #8330)

## Phase 2: Общая основа (блокирует все истории)

- [X] T003 Вынести из `billing_subscription_page` в общую функцию (`_renewal_page_context`) сборку данных автопродления: `_period_renewals`, `_next_renewal_projection`, `_resume_renewal_snapshot`, подготовку `create_purchase_quote`, ожидающий и подготовленный платёж, карта. Вычисления и условия не менять. Файл: `CAB/web_routes/billing.py`. FR-005. Тест `tests/unit/test_billing_renewal_context_306.py`: до рефакторинга сохранить «золотой» контекст `billing_subscription_page` на фикстурах (в самом тесте), после рефакторинга результат функции равен ему. (Issue #8331)
- [X] T004 Подключить `_renewal_page_context` к `billing_overview_page` и передать в шаблон `resume_quote_id`, `resume_charge_label`, `method_available`, сумму ожидающего платежа, подготовленное списание, `renewal_resolution`, `early_preview_error`, `early_promo_code`, расширенный `subscription_result`. Ключи с разным смыслом на двух страницах не смешивать: завести `resume_payment_method_label`, `resume_next_charge_amount_label`, `early_receipt_contact_action_url`, а также `pending_charge_amount_label` и `pending_payment_url`; ввести единое условие `payment_pending` ([contracts/page-layout.md](contracts/page-layout.md)). Предложение готовить только при прежних условиях. Выполнять после красного теста T009. Файл: `CAB/web_routes/billing.py`. FR-001, FR-002. (Issue #8331)

## Phase 3: US1+US2 — всё про тариф и автопродление на одной странице (P1)

**Независимая проверка**: тесты состояний на `/billing` по таблице контракта.

- [X] T005 [US1] Написать тесты состояний (строки 0–14 таблицы [contracts/page-layout.md](contracts/page-layout.md), включая четыре условия `payment_pending`, текст карты и ссылку «Подтвердить email» в блоках включения и досрочной оплаты) до правки шаблона, убедиться, что они падают: `tests/integration/test_billing_merge_306.py`. FR-001, FR-002, FR-010. (Issue #8332)
- [X] T006 [US1] Раздел «Тариф» в `CAB/templates/cabinet/pages/billing_overview_content.html`: строка точного срока (и точного срока пробного периода), строка «Оплата временно недоступна» со ссылкой в поддержку, сообщение «поздний успех», сумма в сообщении об ожидающем платеже, «Проверить оплату». Тексты согласий и пробного периода не трогать; `git diff origin/master -- CAB/templates/cabinet/pages/billing_checkout_content.html` пуст. FR-001, FR-006. (Issue #8332)
- [X] T007 [US2] Раздел «Автопродление» в `CAB/templates/cabinet/pages/billing_overview_content.html` (строка «Автопродление включено» вместо «Разрешение на автопродление действует», период и цена следующего периода, ветка `cancelled` для неактивного тарифа): сообщения приостановки по `renewal_resolution`, подготовленное списание, форма «Включить автопродление» (поле `resume_consent` обязательное и не отмечено, поля `expected_authority_version` и `resume_quote_id` прежние), блок «Оплатить следующий период заранее» (проверка почты для чека, промокод, ошибка и введённый код), значения `subscription_result` из [contracts/routes-and-redirects.md](contracts/routes-and-redirects.md). Заменить ссылку «Проверить условия продления» на встроенный блок. FR-002, FR-009. (Issue #8332)
- [X] T008 [US2] Единая цепочка условий главного шага в том же шаблоне; не более одного `data-billing-primary` в любом состоянии и ровно один при допустимом действии; при ожидающем платеже и нерешённом продлении ни одной кнопки второго платежа. Тест: `tests/contract/test_billing_merge_306.py`. FR-010. (Issue #8332)
- [X] T009 [US2] (писать до T004, красным) Тест подготовки предложения на GET: создаётся только при прежних условиях и только для плательщика (у не плательщика записи нет), два GET подряд дают одну запись, в остальных состояниях записей нет: `tests/integration/test_billing_merge_306.py`. FR-005. (Issue #8332)

## Phase 4: US3 — старые адреса, письма и приложения не ломаются (P1)

**Независимая проверка**: сценарий 1 [quickstart.md](quickstart.md) и существующие нативные тесты без правок.

- [X] T010 [US3] Тесты перенаправления и возвратов после POST (`cancel`, `resume`, ошибка `early-preview` ведут на `/billing`; 307, перенос восьми значений `result`, отбрасывание остального, `owner_only` для неплательщика, сохранение режима приложения, в том числе для `/settings/billing`, отсутствие внешних адресов в `Location`): `tests/contract/test_billing_merge_306.py`. FR-003. (Issue #8333)
- [X] T011 [US3] Заменить `billing_subscription_page` обработчиком-перенаправлением по правилам контракта (проверка прав прежняя; значение берётся из закрытого списка). Файл: `CAB/web_routes/billing.py`. FR-003. (Issue #8333)
- [X] T012 [US3] Адреса ответов: `_control_result_redirect` для раздела подписки всегда ведёт на `/billing?subscription_result=…#billing-renewal-settings`; `resume_billing_subscription` вместо `/billing/subscription?result=…`; `preview_early_renewal` при ошибке вызывает `billing_overview_page`. Адреса POST не менять. Файл: `CAB/web_routes/billing.py`. T011 и T012 вести одним коммитом (иначе `preview_early_renewal` вызывает уже заменённую функцию). FR-004. (Issue #8333)
- [X] T013 [P] [US3] Убедиться, что нативные клиенты не меняются: `git diff origin/master -- apps/macos apps/windows` пуст; списки разрешённых адресов содержат `/billing/subscription` и четыре POST (`DesktopCabinetRoutePolicyTests.swift`, `DesktopCabinetBillingHandoffTests.swift`, `WebViewRoutePolicy.cpp`). Результат в `validation.md`. FR-008. (Issue #8333)

## Phase 5: US4+US5 — ссылки, возвраты и единый словарь (P2)

- [X] T014 [US4] Ссылки на автопродление ведут на `/billing#billing-renewal-settings`: `CAB/templates/cabinet/pages/billing_payment_method_content.html`, `billing_overview_content.html`, `billing_invoice_content.html:46`, кнопка «Назад» в `billing_purchase_content.html:36`, `recovery_url` в `CAB/web_routes/billing.py` (~5116); `next_path` для подтверждения почты остаётся `/billing/subscription` (список разрешённых возвратов не расширять). Тесты: возврат после ошибки промокода и после подтверждения почты (`next` приводит на `/billing`) в `tests/integration/test_billing_return.py`; ссылка в счёте в `tests/contract/test_payment_history_support.py`. FR-009. (Issue #8334)
- [X] T015 [US5] Единый словарь в шаблонах `CAB/templates/cabinet/pages/billing_*.html` и в строках из `CAB/web_routes/billing.py` (`early_preview_error`, пояснения расчёта): «Продлить подписку» → «Продлить тариф», «Подписка изменилась» → «Тариф изменился»; в `billing_purchase_content.html:22` «Подписка не продлевается» → «Срок тарифа не продлевается» (смысл сохранить). Юридические строки согласий, письма, публичный сайт и пробный период не менять; `billing_checkout_content.html` не трогать (FR-006); тест запрещённых слов с поимённым списком исключений: `tests/contract/test_billing_merge_306.py`. FR-007. (Issue #8334)

## Phase 6: US6 — удалить лишнее (P3)

- [X] T016 [US6] Удалить `CAB/templates/cabinet/pages/billing_subscription_content.html`, запись `billing_subscription` из `apps/server/src/twobrain_rec_server/product_analytics/page_inventory.py` (адрес `/billing/subscription` относится к перенаправлению), неиспользуемые стили `.billing-subscription-page*` из `CAB/static/cabinet/cabinet.css` (`.billing-plan-badge` используется страницей тарифов, не удалять; блоки переносятся с классом `billing-manage`); обновить `tests/contract/test_product_analytics_page_inventory_096.py`, `tests/contract/test_billing_security.py` (список `FINANCIAL_PAGE_CLASSES`) и `tests/integration/test_billing_canary.py`. Нового флага или запасного пути не добавлять. Legacy Impact. (Issue #8335)
- [X] T017 [US6] Итоговая сверка переписанных тестов (сами тесты переписываются вместе с правками T012, T014, T015, T016, чтобы между задачами не оставалось красных тестов); точный список найти поиском по `billing/subscription`, `billing_subscription`, «Подписка»; проверявшие отдельную страницу переписать на `/billing` с теми же ожидаемыми текстами и теми же проверками денег, без ослабления: `tests/integration/test_billing_return.py`, `tests/contract/test_billing_accessibility.py`, `tests/contract/test_billing_ui.py`, `tests/integration/test_billing_review_regressions.py`, `tests/integration/test_billing_renewal_planner_postgres.py`, `tests/integration/test_billing_purchase_journey.py`, `tests/integration/test_billing_overview_controls.py`, `tests/unit/test_billing_money_path_e2e.py`, `tests/integration/test_billing_usability.py`, `tests/integration/test_billing_clarity.py`, `tests/contract/test_billing_clarity.py`, `tests/contract/test_payment_history_support.py`, `tests/browser/billing-accessibility.test.cjs`. Данные уведомлений в `tests/unit/test_billing_notifications.py` не менять. (Issue #8335)

## Phase 7: Проверка и закрытие

- [X] T018 Выполнить целевые тесты и браузерные тесты из [quickstart.md](quickstart.md) §2 и записать результат с точным SHA в `specs/306-billing-subscription-merge/validation.md`. (Issue #8336)
- [X] T019 Сверка «до/после» с эталоном T002: суммы, даты, поля форм и тексты согласий идентичны; расхождение — дефект. Допустимые отличия (исчерпывающий список): скрытое поле `return_to=overview` в форме отключения; «Следующее списание» вместо «Следующая попытка»; «Продлить тариф» вместо «Продлить подписку»; тексты `conflict` («Тариф изменился»); единые тексты ожидающего платежа; расположение блоков. Результат в `validation.md`. SC-004. (Issue #8336)
- [X] T020 Фрагмент журнала `changes/unreleased/F306.yaml` на русском (что изменилось, совместимость: старые адреса работают через перенаправление, известные ограничения). (Issue #8336)
- [ ] T021 Открыть PR на русском с разделами `Feature identity`, `Как проверено`, `Risk / validation lane`, `Issues` (`Closes` только для полностью закрытых, `Refs` для частичных), `Legacy Impact`, `Перед merge`; включить Auto-fix по правилам репозитория; автослияние без просьбы не включать. (Issue #8337)
- [ ] T022 Живая проверка в `/Applications/GRAF Dev.app` по сценарию 10 [quickstart.md](quickstart.md) ДО слияния PR через существующий `dev-harness` на SHA ветки (порядок и защитные проверки по `docs/agent-guidance/local-development.md`, с разрешения владельца); результат записать честно (выполнено / не выполнено). Выкладку `scripts/deploy.sh` выполняет владелец, в задачи не входит. (Issue #8337)
- [ ] T023 Согласование и закрытие: `$speckit-converge`, отметить задачи `[X]` только после доказательств, закрыть issues подробным русским комментарием, затем umbrella [#8326](https://github.com/yshishenya/graf/issues/8326) и [#8313](https://github.com/yshishenya/graf/issues/8313); перед закрытием выполнить `scripts/validate-issue-closeout.py` (режим closeout `$speckit-taskstoissues`). (Issue #8337)

## Dependencies

- T001 блокирует всё. T002 после T001 и слияния PR 8319; T002 блокирует T003.
- T003 → T009 (красный) → T004 → T005–T008. T005 до T006–T008 (тесты первыми). T006, T007 на одном шаблоне: последовательно. T008 после T007.
- T010 до T011; T011 и T012 на одном файле `billing.py`: один коммит, после T004.
- T013 не меняет файлов и параллелен. T014 и T015 правят те же шаблоны, что T006–T007, и общий тестовый файл с T008/T010: выполнять последовательно после них.
- T016 после T011–T012 и T014–T015. T017 (итоговая сверка тестов) после T016.
- T018–T020 после T017. T021 после T018–T020. T022 после T021, но до слияния PR (на SHA ветки). T023 после слияния, последним.

## Parallel example

После T004 можно вести в параллель только T013 (проверка нативных клиентов, без правок) и составление тестов T010; правки `billing.py` и шаблонов идут последовательно.

## GitHub owners

Заполняется после `$speckit-taskstoissues`; задачи сгруппированы в issues по канону (в названии первый `T###`, остальные в теле как `Spec tasks:`). Приоритеты: US1–US3 и T003–T004 — P1, US4–US5 — P2, US6 — P3; область `billing`.

- T001, T002: https://github.com/yshishenya/graf/issues/8330
- T003, T004: https://github.com/yshishenya/graf/issues/8331
- T005–T009: https://github.com/yshishenya/graf/issues/8332
- T010–T013: https://github.com/yshishenya/graf/issues/8333
- T014, T015: https://github.com/yshishenya/graf/issues/8334
- T016, T017: https://github.com/yshishenya/graf/issues/8335
- T018–T020: https://github.com/yshishenya/graf/issues/8336
- T021–T023: https://github.com/yshishenya/graf/issues/8337
- Umbrella: https://github.com/yshishenya/graf/issues/8326; источник находки: https://github.com/yshishenya/graf/issues/8313
