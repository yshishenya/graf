# Контракт: адреса и перенаправления

Фича 306. Что меняется, что нет, и кто пользуется каждым адресом. Все адреса сервера `apps/server`, кабинет в браузере и во встроенном окне приложений.

## Карта «старый адрес → новый»

| Адрес | Метод | Сегодня | После F306 | Кто пользуется |
|---|---|---|---|---|
| `/billing` | GET | страница «Тариф и оплата» | **та же страница, теперь с автопродлением и досрочной оплатой** | меню настроек, приложения, письма |
| `/billing/subscription` | GET | страница «Подписка» | **307 → `/billing`** (см. правила ниже) | старые письма, закладки, `next` после подтверждения почты, приложения |
| `/billing/subscription/cancel` | POST | отключает автопродление | **без изменений** (адрес и тело); ответ ведёт на `/billing?subscription_result=…#billing-renewal-settings` | формы страницы, приложения |
| `/billing/subscription/resume` | POST | включает автопродление | **без изменений**; ответ ведёт на `/billing?subscription_result=…#billing-renewal-settings` (сегодня на `/billing/subscription?result=…`) | форма страницы, приложения |
| `/billing/subscription/early-preview` | POST | считает досрочную оплату | **без изменений**; ошибка перерисовывает `/billing` (сегодня перерисовывает «Подписку») | форма страницы, приложения |
| `/billing/purchases/confirm` | POST | подтверждает покупку | **без изменений** | форма подтверждения |
| `/settings/billing`, `/account/billing` | GET | 307 → `/billing` | без изменений | старые ссылки |
| `/billing/payment-method`, `/billing/storage`, `/billing/plans`, `/billing/history`, `/billing/usage`, `/billing/discounts`, `/billing/checkout*`, `/billing/invoices/*` | любой | как есть | без изменений (только ссылки внутри них на автопродление ведут на `#billing-renewal-settings`) | все |

## Правила перенаправления GET `/billing/subscription`

1. Права проверяются как раньше: не плательщик получает `303 → /billing?result=owner_only` (прежний ответ), плательщик получает 307.
2. Код ответа 307 (временное). Постоянные 301/308 запрещены: браузер их запоминает, и откатить фичу будет нельзя.
3. Параметр `result` из списка `cancelled, resumed, conflict, already_cancelled, already_active, consent_required, method_required, unavailable` переходит в `subscription_result=<то же значение>`, адрес получает якорь `#billing-renewal-settings`. Любое другое значение и любые другие параметры отбрасываются.
4. Без параметров: просто `/billing`.
5. Внешних адресов, параметра `next`, схем и обратных косых черт в `Location` нет: адрес строится только из фиксированного пути и значения из списка.
6. Режим приложения (заголовок `X-GRAF-Client: desktop`) сохраняется: тест на уровне приложения и живая проверка в GRAF Dev (прецедент: `/settings/billing`).
7. Ответ не содержит данных пользователя в теле.

## Все внутренние ссылки на старый адрес

| Место | Было | Станет | Эффект для пользователя |
|---|---|---|---|
| `billing_payment_method_content.html:17` | `/billing/subscription` | `/billing#billing-renewal-settings` | ссылка ведёт сразу к автопродлению |
| `billing_overview_content.html:56` | `/billing/subscription#billing-subscription-state-title` | встроенный блок на той же странице | нет лишнего перехода |
| `billing_invoice_content.html:46` | `/billing/subscription` | `/billing#billing-renewal-settings` | ссылка ведёт на единую страницу |
| `billing_purchase_content.html:36` («Назад», `early_renewal`) | `/billing/subscription` | `/billing#billing-renewal-settings` | «Назад» возвращает на единую страницу |
| `billing.py` `recovery_url` (~5116) | `/billing/subscription` | `/billing#billing-renewal-settings` | после ошибки покупки пользователь на единой странице |
| `billing.py` `next_path` (~3064, 4714, 5239) | `/billing/subscription` | без изменений (разрешённый список возвратов), приходит на перенаправление | возврат после подтверждения почты идёт через перенаправление, виден `/billing` |
| `billing.py` `action_path` уведомлений (~2312, 3411, 3531) | `/billing/subscription` | без изменений (F140/F280) | старые и новые письма открывают единую страницу через перенаправление |
| `auth/redirects.py` `safe_billing_return_path` | допускает `/billing/subscription` | без изменений | без изменений |

Тексты уведомлений и писем (`billing/renewal_charge.py`, F140) не меняются и словарём не затрагиваются.

## Что не меняется (и почему)

- `safe_billing_return_path` принимает `/billing/subscription` как `next` после подтверждения почты. Оставлен: возврат приземляется на перенаправление. Список не расширяется.
- Уведомления и письма (`action_path: /billing/subscription`, F140/F280) не меняются; перевод на `/billing` — отдельная задача.
- Нативные списки адресов: macOS `DesktopCabinetRoutePolicy` и Windows `WebViewRoutePolicy.cpp` продолжают разрешать `/billing/subscription` и четыре POST-адреса. Эти файлы не редактируются; тесты `DesktopCabinetRoutePolicyTests`, `DesktopCabinetBillingHandoffTests`, `WebViewRoutePolicyTests` служат проверкой.
- Страница оформления `/billing/checkout`, включая предотмеченное согласие, не редактируется.

## Значения `subscription_result` на `/billing`

| Значение | Откуда | Роль / тон | Сообщение (текст сегодня на «Подписке») |
|---|---|---|---|
| `cancelled` | отмена | status / success | «Автопродление отключено.» + «Доступ сохранится до окончания оплаченного периода.» (если активен) |
| `already_cancelled` | отмена | status / нейтральный | «Автопродление уже отключено.» |
| `resumed` | включение | status / success | «Автопродление снова включено.» |
| `already_active` | включение | status / нейтральный | «Автопродление уже включено.» |
| `consent_required` | включение | alert / warning | «Подтвердите согласие на автоматическое списание.» (блок «Включить автопродление» раскрыт) |
| `method_required` | включение | alert / warning | «Автопродление не включено. Проверьте способ оплаты.» (если нет нерешённого продления) |
| `conflict` | любое | alert / error (как на «Подписке»; на обзоре сегодня warning, берётся error) | «Подписка изменилась…» → «Тариф изменился. Обновите страницу и проверьте условия заново.» (слово «Подписка» уходит из текста) |
| `unavailable` | любое | alert / warning | «Управление автопродлением временно недоступно.» |

Любое иное значение: нейтральное «Не удалось изменить автопродление. Проверьте текущее состояние или повторите позже.» (как сегодня в обзоре).
