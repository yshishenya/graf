# Проверка F306

## T001 — условия старта (2026-12-13)

- PR 8319 (фича 305) слит в `master`, коммит `0f3329dbb`; свежий `master` влит в ветку `claude/306-billing-subscription-merge` обычным слиянием (без rebase и force-push), конфликтов не было.
- Подтверждение владельца трёх вопросов из [ux-preview.md](ux-preview.md): «Да, все три» (2026-12-13) — основной адрес `/billing` с перенаправлением 307; слово «тариф» вместо «подписка»; письма и уведомления отдельной задачей позже.
- Ограничения владельца на реализацию: не менять предотмеченное согласие на автопродление, платёжную логику и суммы, текст пробного периода, написание ГРАФ/GRAF; не включать автослияние, не выкладывать, не выпускать; живую проверку в GRAF Dev (T022) без отдельного разрешения не выполнять.

## T002 — эталон «до»

Снимки `/billing` и `/billing/subscription` на синтетических данных: `evidence/baseline/` (восемь состояний). Генератор: `apps/server/tests/integration/test_billing_snapshot_306.py` (работает только при заданной `F306_SNAPSHOT_DIR`).

## T013 — нативные клиенты и страница оформления не менялись

`git diff origin/master -- apps/macos apps/windows` и `git diff origin/master -- …/billing_checkout_content.html` пусты (2026-12-13). Адреса POST (`/billing/subscription/cancel`, `/resume`, `/early-preview`) не менялись; нативные тесты правок не потребовали.

## T017/T018 — тесты (2026-12-13)

Проверенное состояние: ветка `claude/306-billing-subscription-merge` после слияния свежего `origin/master` (коммит слияния `61adbf72a`, обычное слияние, без rebase и force-push). Запуск штатным скриптом `apps/server/scripts/run_local_postgres_tests.sh --focused …` (изолированная PostgreSQL в контейнере).

| Что | Результат |
|---|---|
| 22 файла: `tests/contract/test_billing_merge_306.py`, `test_billing_ui.py`, `test_billing_security.py`, `test_billing_clarity.py`, `test_payment_history_support.py`, `test_product_analytics_page_inventory_096.py`, `test_billing_accessibility.py` (включая браузерный `billing-accessibility.test.cjs`), `test_cabinet_js_parts_contract.py`; `tests/unit/test_billing_renewal_context_306.py`, `test_billing_money_path_e2e.py`, `test_billing_purchases.py`, `test_billing_notifications.py`; `tests/integration/test_billing_merge_306.py`, `test_billing_snapshot_306.py`, `test_billing_return.py`, `test_billing_review_regressions.py`, `test_billing_renewal_planner_postgres.py`, `test_billing_purchase_journey.py`, `test_billing_overview_controls.py`, `test_billing_usability.py`, `test_billing_clarity.py`, `test_billing_canary.py` | пройдено 1496, провалов нет |
| `tests/contract/test_billing_payment_return_browser.py` (с `GRAF_PAYMENT_RETURN_BROWSER=1`) и `test_billing_promo_refresh_browser.py` (с `GRAF_PROMO_BROWSER=1`) | 82 пройдено, 2 провала: `provider_rejection-uncertain-320` и `-1280` (`billing-promo-refresh.test.cjs:511`, страница статуса оплаты, которую F306 не менял). Тот же провал воспроизведён на чистом `origin/master` — к F306 не относится |

Ранее при проверке ветки, отставшей от `master`, падали четыре теста про «GB»/«ГБ» на странице счёта. После слияния свежего `master` они проходят: причина была в отставании ветки, не в F306.

Не запускалось: `scripts/check_spec_kit_governance.py` (локально падает из-за версии `specify`, не связано с F306); `node --test` напрямую (тесты требуют окружения, которое готовит pytest); нативные тесты macOS/Windows (код не менялся).

## T019 — сверка «до/после»

Снимки «после» получены тем же генератором (`F306_SNAPSHOT_DIR`) на тех же восьми состояниях и сравнены по тексту с эталоном. Суммы, даты, поля форм и тексты согласий не менялись (это же проверяют `test_billing_renewal_context_306.py` и интеграционные тесты). Допустимые различия по контракту [page-layout.md](contracts/page-layout.md):

- строка «Точный срок доступа:» вместо отдельного блока «Способ оплаты, условия и история»; блоки «Период оплаты» и «Цена следующего периода» заменены строкой автопродления и ценой в разделе «Тариф»;
- «Продлить подписку» → «Продлить тариф»; заголовок «Подписка» исчез вместе с отдельной страницей;
- «Следующая попытка» → «Следующее списание»;
- при ожидающем платеже один общий текст и кнопка «Проверить оплату» (вместо «Проверить платеж»); текст «Автоматических списаний не будет.» в этом состоянии не показывается, чтобы не противоречить ожидающему платежу;
- результаты `cancelled/already_cancelled` и `resumed/already_active` показываются только если они соответствуют текущему состоянию, иначе общий текст «Не удалось изменить автопродление. Проверьте текущее состояние или повторите позже.»;
- ссылка на возврат к странице ведёт на `/billing#billing-renewal-settings`.

## T022 — живая проверка

**Не выполнялась.** Проверка в `/Applications/GRAF Dev.app` требует отдельного разрешения владельца, которого нет. В PR это указано.
