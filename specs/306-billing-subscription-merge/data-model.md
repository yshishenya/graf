# Data Model: F306

Новых таблиц, колонок, индексов, миграций, моделей и публичных API нет. Фича меняет только шаблоны, сборку контекста страницы и адреса ответов.

Используются без изменений:

| Сущность | Где читается | Зачем |
|---|---|---|
| `WorkspaceSubscription` | `/billing` | тариф, срок `paid_through`, `recurring_allowed`, `recurring_authority_version`, `renewal_resolution`, `next_capacity_bytes` |
| `BillingPaymentMethod` | `/billing` | маска карты, `method_available` |
| `BillingInvoice`, `BillingOperation` | `/billing` | ожидающий платёж, подготовленное списание, нерешённое продление |
| `BillingPurchaseQuote` | `/billing` (создаётся при тех же условиях, что и сегодня на «Подписке») | предложение для «Включить автопродление» (10 минут, повторное использование) |

Новый ключ контекста шаблона (не хранимый): `subscription_result` расширяется значениями из [contracts/routes-and-redirects.md](contracts/routes-and-redirects.md).
