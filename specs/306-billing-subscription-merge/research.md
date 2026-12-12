# Research: слияние «Тариф и оплата» и «Подписка» (F306)

Факты установлены чтением кода `master` на 72aafbb31 и ветки PR 8319 (фича 305). Запуск не выполнялся.

## 1. Что именно дублируется

- `/billing` рисуется `billing_overview_page` (`cabinet/web_routes/billing.py` ~1476–1918) шаблоном `billing_overview_content.html` (133 строки).
- `/billing/subscription` рисуется `billing_subscription_page` (~2909–3089) шаблоном `billing_subscription_content.html` (91 строка).
- Общие факты: тариф, «Оплачено до», состояние автопродления, следующее списание, «Продлить подписку», «Отключить автопродление», маска карты, ссылка на историю, ожидающий платёж, нерешённое продление.
- Только на «Подписке»: форма «Включить автопродление» с согласием (`resume_quote_id`), «Оплатить следующий период заранее» (промокод), тексты приостановки по `renewal_resolution`, «поздний успех», «подготовлено списание», точное время срока, сумма в тексте ожидающего платежа.
- Только на обзоре: хранилище, способ оплаты, платежи, пробный период, бонус, сравнение тарифов.
- Обзор уже содержит ссылку «Проверить условия продления» на `/billing/subscription#billing-subscription-state-title`: именно этот переход пользователь делает, чтобы включить автопродление.

## 2. Где используется адрес `/billing/subscription`

| Место | Как используется | Решение |
|---|---|---|
| `billing.py` (формы `resume`, `cancel` без `return_to`) | редирект после POST на `/billing/subscription?result=` | вести на `/billing?subscription_result=…#billing-renewal-settings` |
| `billing.py:4997` (`preview_early_renewal` при ошибке) | вызывает `billing_subscription_page` и показывает её на адресе POST | вызывать `billing_overview_page` |
| `billing.py:3064`, `4714` (`next_path` для подтверждения почты) | `next=/billing/subscription` | оставить: попадает на перенаправление; `safe_billing_return_path` не трогаем |
| `billing.py:2312` (`retry_payment_url`), `3411`, `3531` (payload уведомлений `action_path`) | данные уведомлений F140/F280 | не менять |
| `billing_payment_method_content.html:17`, `billing_overview_content.html:56`, `billing_invoice_content.html:46` | ссылки «Управлять автопродлением» / «Проверить условия продления» | на `/billing#billing-renewal-settings` |
| `billing_purchase_content.html:36` (кнопка «Назад» для `early_renewal`), `billing.py:5116` (`recovery_url`) | возврат после покупки | на `/billing#billing-renewal-settings` |
| `billing.py:5239` (`next_path` при отсутствии почты) | `next=/billing/subscription` | оставить (разрешённый список возвратов), попадает на перенаправление |
| `product_analytics/page_inventory.py:344` | запись `billing_subscription` | удалить, адрес становится перенаправлением (проверить контрактные тесты `test_product_analytics_page_inventory_096.py`) |
| macOS `DesktopCabinetRoutePolicy`, `DesktopCabinetBillingHandoff`; Windows `WebViewRoutePolicy.cpp` | списки разрешённых адресов GET и POST | не менять: перенаправление проходит через разрешённый адрес |
| письма (F140 `notifications-support.md`) | `/billing/subscription` | не менять |

## 3. Нашли важное: GET «Подписки» пишет в базу

`billing_subscription_page` при определённых условиях вызывает `create_purchase_quote(... purpose="resume_renewal")` и делает `db.commit()` прямо в GET. Объединив страницы, мы переносим эту запись на `/billing`, которую открывают гораздо чаще.

Проверено: `create_purchase_quote` (`billing/purchases.py`) удаляет только просроченные неиспользованные предложения, повторно возвращает существующее с тем же слепком, срок жизни 10 минут. То есть запись идемпотентна и не накапливается.

Решение: оставить прежние условия (активный тариф, автопродление выключено, `billing_checkout_allowed`, пользователь — плательщик (`billing_owner`; старый адрес перенаправлял не плательщика до любой записи), есть карта, нет ожидающего платежа и нерешённого продления, `renewal_resolution` не в `pending|unknown|unknown_pending|receipt_contact_required`) и вынести подготовку в общую функцию, вызываемую только при выполнении всех условий. Добавить тест: в остальных состояниях предложение не создаётся, и повторное открытие не плодит записи. Альтернатива «готовить предложение только после нажатия на раскрытие» отвергнута: потребовала бы нового GET-потока и новых проверок, то есть изменения платёжной логики.

## 3a. Одинаковые ключи шаблона с разным смыслом

На двух страницах совпадают имена, но не значения: `payment_method_label` (обзор без проверки `verified_at` и без маски, «Подписка» с проверкой и маской), `receipt_contact_action_url` (обзор ведёт в хранилище, досрочной оплате нужен `next=/billing/subscription`), `next_charge_amount_label`, `next_charge_label`. Решение: для переносимых блоков завести отдельные ключи (см. `contracts/page-layout.md`), существующие ключи обзора не менять; тест сверяет текст карты и ссылку.

Условие «платёж ожидает» тоже различалось (`payment_unresolved` на «Подписке» шире, чем `operation_pending` на обзоре); после слияния действует объединение (контракт страницы).

## 4. Режим приложения

`_is_embedded_request` смотрит заголовок `X-GRAF-Client: desktop`, а не адрес. Следовательно, перенаправление должно сохранять этот заголовок при переходе. Для `/settings/billing` → `/billing` (307) это только прецедент: отдельного теста на сохранение режима нет, поэтому он добавляется в T010. Тест: ответ-перенаправление не зависит от заголовка, а загруженная после него страница получает заголовок. Живая проверка в GRAF Dev обязательна (единственное приложение для проверок macOS по `AGENTS.md`).

## 5. Тесты, затрагиваемые слиянием

Числа ниже приблизительные (первый подсчёт занижен; реальные порядки: `test_billing_return.py` ~25, `test_billing_ui.py` ~24, `test_billing_review_regressions.py` ~12, браузерный тест ~12); точный список составляется в T017 поиском по `billing/subscription`, `billing_subscription`, «Подписка», «Управление подпиской». Затронуты: `integration/test_billing_return.py`, `contract/test_billing_accessibility.py`, `contract/test_billing_ui.py`, `integration/test_billing_review_regressions.py`, `integration/test_billing_renewal_planner_postgres.py`, `unit/test_billing_notifications.py` (данные уведомлений не меняются), `browser/billing-accessibility.test.cjs`, `contract/test_billing_security.py` (список `FINANCIAL_PAGE_CLASSES` содержит `billing_subscription`), `integration/test_billing_canary.py`, далее по 1–2 в `test_billing_purchase_journey`, `test_billing_overview_controls`, `test_billing_money_path_e2e`, `test_billing_usability`, `test_billing_clarity` (integration и contract), `test_payment_history_support`. Правило: тест, проверявший отдельную страницу, переписывается на `/billing` с тем же ожидаемым текстом и теми же проверками денег; ослабление проверок запрещено.

## 6. Почему не объединяем остальные страницы

`/billing/payment-method` и `/billing/storage` также частично повторяют обзор (карта, объём), но владелец назвал две страницы, а каждая отдельная страница имеет собственный платёжный поток (`return_to`, предпросмотр объёма). Это отдельное решение; в Out of Scope.

## 7. Риски

| Риск | Серьёзность | Мера |
|---|---|---|
| Потеря состояния при переносе блока | высокая | таблица состояний в [contracts/page-layout.md](contracts/page-layout.md), один тест на строку, сравнение «до/после» на тех же данных |
| Два главных шага на странице (два `data-billing-primary`) | средняя | единая сборка условий главного шага; браузерный тест доступности |
| Кнопка второго платежа при ожидающем платеже | высокая | единое объединённое условие `payment_pending` (контракт страницы); тест на каждый блок |
| Старые письма/закладки/приложения | высокая | 307 по карте адресов; список разрешённых адресов в нативных клиентах не трогаем |
| Потеря заголовка режима приложения при перенаправлении | средняя | тест + живая проверка в GRAF Dev |
| Конфликт с PR 8319 в `billing_overview_content.html` | средняя | реализация только поверх слитого 8319 |
| Расползание слов: «подписка» осталась в тексте | низкая | тест на запрещённые слова в `/billing*` с явным списком исключений |
| Нативные тесты Swift/C++ | низкая | файлы не меняются; запуск не обязателен, достаточно диффа |
