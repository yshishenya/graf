"""F306: статические проверки объединённой страницы «Тариф и оплата».

Единый словарь (T015), отсутствие отдельного шаблона и адресов с внешним переходом (T010).
Состояния страницы и деньги проверяют интеграционные тесты `tests/integration/test_billing_merge_306.py`.
"""

import re
from pathlib import Path

CABINET = Path(__file__).resolve().parents[2] / "src/twobrain_rec_server/cabinet"
PAGES = CABINET / "templates/cabinet/pages"
BILLING_ROUTES = CABINET / "web_routes/billing.py"

# Поимённые исключения: файлы, где слово «подписка» сохраняется намеренно.
# Страница оформления (юридические строки согласий) не меняется по решению владельца (FR-006).
ALLOWED_FILES = {"billing_checkout_content.html"}
FORBIDDEN = re.compile(r"подписк|Продлить подписку", re.IGNORECASE)


def test_billing_ui_texts_use_plan_vocabulary_except_named_files():
    offenders = []
    files = [*sorted(PAGES.glob("billing_*.html")), BILLING_ROUTES]
    for path in files:
        if path.name in ALLOWED_FILES:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if FORBIDDEN.search(line):
                offenders.append(f"{path.name}:{number}: {line.strip()[:100]}")
    assert offenders == []


def test_separate_subscription_template_is_removed():
    assert not (PAGES / "billing_subscription_content.html").exists()


def test_old_address_redirect_builds_location_only_from_fixed_parts():
    source = BILLING_ROUTES.read_text(encoding="utf-8")
    block = source.split("async def billing_subscription_page", 1)[1].split("@router.get", 1)[0]
    assert "RedirectResponse(" in block
    # В адрес переноса нельзя подставлять ничего, кроме значения закрытого списка.
    for call in re.findall(r"RedirectResponse\((.*?)\)", block, re.DOTALL):
        assert "next" not in call and "query_params" not in call and "url" not in call.lower()
    assert 'request.query_params.get("result")' in block
    assert "_SUBSCRIPTION_REDIRECT_RESULTS" in block


def test_cabinet_text_has_no_letter_yo():
    for path in sorted(PAGES.glob("billing_*.html")):
        assert "ё" not in path.read_text(encoding="utf-8").lower(), path.name
