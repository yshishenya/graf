# Implementation Plan: Одна страница «Тариф и оплата» (F306)

**Branch**: `claude/306-billing-subscription-merge` | **Date**: 2026-12-13 | **Spec**: [spec.md](spec.md)

**Input**: [spec.md](spec.md), [research.md](research.md), [contracts/](contracts/), [ux-preview.md](ux-preview.md)

## Summary

Страница `/billing` принимает всё содержимое страницы «Подписка», а `GET /billing/subscription` становится временным перенаправлением 307. Меняются шаблон, сборка контекста страницы и адреса ответов после POST. Платёжная логика, суммы, формы согласий, адреса POST, миграции и нативные клиенты не меняются.

## Technical Context

**Language/Version**: Python 3.12, FastAPI, Jinja2 (шаблоны кабинета), HTML/CSS кабинета.

**Primary Dependencies**: существующие `twobrain_rec_server.cabinet.web_routes.billing`, `billing/purchases.py`, `billing/subscription.py`; новых зависимостей нет.

**Storage**: PostgreSQL без изменений схемы.

**Testing**: pytest (unit, contract, integration, `test_billing_money_path_e2e`, `test_billing_renewal_planner_postgres`), Node-тест `browser/billing-accessibility.test.cjs`, живая проверка в `/Applications/GRAF Dev.app` для режима приложения.

**Risk / Validation Lane**: high-risk (оплата, автопродление, переходы из писем и нативных клиентов), полный Spec Kit с обязательными clarify, checklist и analyze. Валидация: целевые тесты из [quickstart.md](quickstart.md) локально; на PR обязательные проверки не блокируют слияние (решение владельца 2026-12-12), доказательство привязывается к точному SHA через `scripts/validate-pr-checks.py`.

**Release Gate**: выкладка вручную владельцем через `scripts/deploy.sh` (чистый `master`, без ожидания CI) после слияния. Выкладка и выпуск версии не входят в подготовку и в реализацию PR без отдельной просьбы владельца; выпуск приложения macOS не нужен.

**Target Platform**: веб-кабинет сервера, браузер и встроенное окно macOS/Windows.

**Project Type**: web-service (серверные шаблоны).

**Performance Goals**: не хуже сегодняшнего `/billing`; число запросов к базе на `/billing` растёт не более чем на запросы, которые сегодня делает `/billing/subscription` (в основном `_period_renewals` уже вызывается).

**Constraints**: только русские тексты, без буквы «ё»; не менять суммы, согласия, API; реализация только после слияния PR 8319.

**Scale/Scope**: 1 шаблон расширяется, 1 удаляется, 1 обработчик заменяется перенаправлением, ~15 файлов тестов обновляются (точный список в T017).

## Constitution Check

| Принцип | Результат |
|---|---|
| I. Capture-First | Не затрагивается (оплата, не запись). |
| II. Visible Capture And User Control | Не затрагивается; управление автопродлением остаётся явным и видимым. |
| III. Plaintext Observability | Новых журналов нет; тексты и суммы не попадают в аналитику (аналитика в проде выключена, запись `billing_subscription` удаляется). |
| IV. Deletion Truth | Не затрагивается. |
| V. macOS Distribution | Нативные клиенты не меняются, выпуск приложения не нужен. |
| VI. Spec-Driven Delivery | Полный путь Spec Kit, ревью чек-листа независимым агентом, analyze без критичных и высоких замечаний. |
| VII. Reference-Fidelity | Используются существующие компоненты и стили кабинета; новых образцов и сторонних материалов нет. |
| Продуктовые ворота (`product-gates.md`) | Согласие на автосписание не ослабляется и не усиливается; удаления и данные карт не затрагиваются; секреты в приложение не попадают. |

Результат: ворота пройдены, нарушений для обоснования нет. Повторная проверка после проектирования (Phase 1: контракты, макет) выполнена: вывод не изменился.

## Решения проектирования

1. **Один обработчик контекста.** Общая функция сборки данных об автопродлении (`_renewal_page_context`) используется обзором; выносится из обработчика «Подписки» без изменения вычислений (`_period_renewals`, `_next_renewal_projection`, `_resume_renewal_snapshot`, `create_purchase_quote`).
2. **Подготовка предложения** только при прежних условиях (см. research.md §3), под тестом «не создаётся в остальных состояниях» и «не плодит записи».
3. **Главный шаг** страницы — единая цепочка условий в шаблоне на основе объединённого условия `payment_pending` (контракт страницы): нерешённое продление → ожидающий платёж → «Продлить тариф»/«Выбрать тариф» → отсутствие оплаты. Не более одного `data-billing-primary`, ровно один при допустимом действии.
4. **Перенаправление** `GET /billing/subscription`: обработчик остаётся, проверка прав прежняя (`owner_only`), остальное — 307 по правилам [contracts/routes-and-redirects.md](contracts/routes-and-redirects.md) через таблицу допустимых значений (нет произвольной подстановки).
5. **Ответы POST** `cancel`/`resume` всегда ведут на `/billing` (`_control_result_redirect` теряет ветку «страница подписки»); `early-preview` при ошибке вызывает `billing_overview_page`.
6. **Словарь** меняется в шаблонах кабинета `/billing*` и в строках из `billing.py` (`early_preview_error`, пояснения расчёта); в `billing_purchase_content.html` «Подписка не продлевается» → «Срок тарифа не продлевается» (смысл сохраняется). Исключения перечислены в `contracts/page-layout.md`.
7. **Удаление**: `billing_subscription_content.html`, `billing_subscription_page`, запись инвентаря аналитики, неиспользуемые стили, тесты отдельной страницы.
8. **Нативные клиенты**: файлов не меняем; в тестах и квикстарте фиксируем, что адрес остаётся разрешённым.

## Validation Plan

- Целевые тесты сервера (список в [quickstart.md](quickstart.md)): контракт страницы по таблице состояний, перенаправления, денежный путь, безопасность, доступность, инвентарь аналитики.
- Сравнение «до/после»: один скрипт/тест рендерит `/billing/subscription` (до правки, на `master`) и `/billing` (после) на одних фикстурах и сверяет суммы, даты, поля форм и тексты согласий.
- Нативные клиенты: без правок; запуск существующих тестов политики адресов macOS (`DesktopCabinetRoutePolicyTests`, `DesktopCabinetBillingHandoffTests`) допустим по желанию, обязателен только просмотр, что файлы не менялись.
- Живая проверка в GRAF Dev (до слияния PR, на SHA ветки через существующий `dev-harness`, с разрешения владельца): открыть «Тариф и оплата», `/billing/subscription` из закладки и ссылки, отключить и включить автопродление на тестовых данных, режим приложения. Выполняется владельцем или с его разрешения после слияния; результат записывается в `validation.md` честно (выполнено / не выполнено).
- Широкие ворота не нужны сверх обязательных проверок на PR: изменений в схемах, миграциях и клиентах нет.

## Project Structure

### Documentation (this feature)

```text
specs/306-billing-subscription-merge/
├── spec.md
├── research.md
├── data-model.md
├── plan.md
├── quickstart.md
├── tasks.md
├── analysis.md                # отчёт $speckit-analyze
├── ux-preview.md
├── mockups/billing-merged.html
├── contracts/
│   ├── page-layout.md
│   └── routes-and-redirects.md
└── checklists/
    ├── ux.md
    └── billing-safety.md
```

### Source Code (repository root)

```text
apps/server/src/twobrain_rec_server/cabinet/
├── web_routes/billing.py                              # обзор принимает блоки «Подписки»; GET подписки → 307; адреса ответов POST
├── templates/cabinet/pages/billing_overview_content.html   # объединённая страница
├── templates/cabinet/pages/billing_subscription_content.html  # УДАЛЯЕТСЯ
├── templates/cabinet/pages/billing_payment_method_content.html # ссылка на автопродление
├── templates/cabinet/pages/billing_purchase_content.html   # словарь (при необходимости)
└── static/cabinet/cabinet.css                         # убрать неиспользуемое
apps/server/src/twobrain_rec_server/product_analytics/page_inventory.py  # убрать billing_subscription
apps/server/tests/                                     # тесты биллинга (см. research.md §5)
changes/unreleased/F306.yaml                           # фрагмент журнала изменений (русский)
```

**Structure Decision**: изменения только в серверном кабинете. Нативные приложения, миграции, `auth/redirects.py` и данные уведомлений не меняются.

## Complexity Tracking

Нарушений конституции нет. Единственное осознанное усложнение — сохранённое перенаправление; обоснование и условие снятия записаны в Legacy Impact спецификации.
