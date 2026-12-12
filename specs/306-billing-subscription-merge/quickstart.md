# Quickstart и проверки: F306

Lane: **high-risk** (см. [plan.md](plan.md)). Выполняется после реализации. Все команды из `apps/server` с подготовленным окружением (`uv sync --frozen --extra dev`). Результат записывается в `validation.md` (создаётся при реализации) с точным SHA.

## 0. Перед стартом реализации

```sh
git fetch origin master
gh pr view 8319 --json state,mergedAt   # state должен быть MERGED
```

Если PR 8319 ещё не слит, реализацию не начинать.

## 1. Снимок «до» (на `master` с PR 8319, до правок)

Рендер `/billing/subscription` и `/billing` на фикстурах из таблицы состояний [contracts/page-layout.md](contracts/page-layout.md) сохраняется как эталон: суммы, даты, поля форм (`name`, `type`, скрытые поля), тексты согласий, ссылки. Эталон используется для сверки в сценарии 4.

## 2. Целевые тесты сервера

```sh
cd apps/server
uv run pytest tests/contract/test_billing_ui.py tests/contract/test_billing_accessibility.py \
  tests/contract/test_billing_clarity.py tests/contract/test_payment_history_support.py \
  tests/contract/test_billing_security.py tests/contract/test_product_analytics_page_inventory_096.py -q
uv run pytest tests/integration/test_billing_return.py tests/integration/test_billing_overview_controls.py \
  tests/integration/test_billing_review_regressions.py tests/integration/test_billing_purchase_journey.py \
  tests/integration/test_billing_clarity.py tests/integration/test_billing_usability.py \
  tests/integration/test_billing_canary.py -q
uv run pytest tests/unit/test_billing_money_path_e2e.py tests/unit/test_billing_notifications.py -q
uv run pytest tests/integration/test_billing_renewal_planner_postgres.py -q   # нужна изолированная PostgreSQL штатным способом
node --test tests/browser/billing-accessibility.test.cjs tests/browser/billing-promo-refresh.test.cjs tests/browser/billing-payment-return.test.cjs
```

Новые тесты фичи (создаются в задачах): `tests/unit/test_billing_renewal_context_306.py` (общая сборка контекста), `tests/contract/test_billing_merge_306.py` (перенаправления, словарь, один главный шаг, поля форм) и `tests/integration/test_billing_merge_306.py` (состояния, возвраты после POST, подготовка предложения).

## 3. Сценарии

1. **Перенаправления.** GET `/billing/subscription` → 307 `/billing`; с `?result=cancelled|resumed|conflict|already_cancelled|already_active|consent_required|method_required|unavailable` → `/billing?subscription_result=…#billing-renewal-settings`; `?result=evil`, `?next=https://x`, дополнительные параметры → `/billing`; не плательщик → 303 `/billing?result=owner_only`.
2. **Состояния.** По одной проверке на каждую из строк 0–14 таблицы состояний.
3. **Деньги.** В каждом состоянии с формой: те же `action`, `method`, поля, CSRF, `expected_authority_version`; `resume_consent` обязателен и не отмечен; `recurring_consent` страницы оформления не изменён (diff файла пуст).
4. **До/после.** Суммы, даты, тексты согласий идентичны эталону сценария 1.
5. **Ожидающий платёж.** Нет кнопок «Продлить тариф», «Включить автопродление», «Оплатить заранее»; ровно один `data-billing-primary`.
6. **Предложение на GET.** Создаётся только при прежних условиях; два GET подряд дают одну запись; в состояниях без условий записей нет.
7. **Словарь.** На `/billing*` нет «Подписка» (кроме разрешённых исключений), «автосписание», «разрешение на автопродление».
8. **Возвраты.** Ошибка промокода → `/billing` с раскрытым блоком и кодом; нет почты для чека → ссылка в аккаунт; после подтверждения почты `next=/billing/subscription` приводит на `/billing`.
9. **Нативные клиенты.** `git diff origin/master -- apps/macos apps/windows` пуст; списки разрешённых адресов по-прежнему содержат `/billing/subscription` и четыре POST.
10. **Живая проверка в GRAF Dev** (до слияния PR, на SHA ветки через существующий `dev-harness`, с разрешения владельца): открыть «Тариф и оплата», ссылку/закладку `/billing/subscription`, отключить и включить автопродление на тестовом аккаунте, убедиться, что режим приложения (боковая панель, ссылки на `/desktop/...`) сохранён после перенаправления.

## 4. Закрытие

- `infra/scripts/ci-local.sh --plan` показывает выбранные группы; обязательные проверки на PR запускаются автоматически и не блокируют слияние.
- Фрагмент журнала `changes/unreleased/F306.yaml` на русском.
- PR на русском: разделы `Feature identity`, `Как проверено`, `Risk / validation lane`, `Issues`, `Legacy Impact`, `Перед merge`.
- Reconcile: отметить задачи `[X]` и закрыть issues с подробным комментарием только после доказательств.
