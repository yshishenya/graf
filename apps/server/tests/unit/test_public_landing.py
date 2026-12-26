import json
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient

from twobrain_rec_server.config import Settings
from twobrain_rec_server.db.models import BillingPlanVersion
from twobrain_rec_server.main import create_app
from twobrain_rec_server.public.macos_installer import MacosInstaller
from twobrain_rec_server.public.offers import (
    PUBLIC_APPROVED_OFFER_VERSION,
    PublicOfferView,
    build_public_offer_view,
)
from twobrain_rec_server.public.templates import render_template


class _OfferDb:
    def __init__(self, catalog_rows):
        self._catalog_rows = catalog_rows

    async def scalars(self, _query):
        if "billing_storage_price_versions" in str(_query):
            return []
        return self._catalog_rows


class _UnavailableOfferDb:
    async def scalars(self, _query):
        raise OSError("catalog database unavailable")


class _StructuredDataParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.documents: list[str] = []
        self._capture = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script" and dict(attrs).get("type") == "application/ld+json":
            self._capture = True
            self.documents.append("")

    def handle_data(self, data: str) -> None:
        if self._capture:
            self.documents[-1] += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._capture:
            self._capture = False


def _public_catalog_rows(*, annual_amount_minor: int = 1_000_000):
    common = {
        "plan_code": "personal",
        "version": 1,
        "currency": "RUB",
        "storage_bytes": 5_000_000_000,
        "processing_mode": "unlimited",
        "enabled_for_checkout": True,
        "policy_snapshot": {"offer_version": PUBLIC_APPROVED_OFFER_VERSION},
        "effective_from": datetime(2026, 8, 1, tzinfo=UTC),
    }
    return [
        BillingPlanVersion(cycle="month", amount_minor=100_000, **common),
        BillingPlanVersion(cycle="year", amount_minor=annual_amount_minor, **common),
    ]


@pytest.mark.anyio
async def test_public_offer_uses_exact_catalog_and_runtime_safety_flags() -> None:
    settings = Settings.model_construct(
        billing_checkout_enabled=True,
        billing_yookassa_shop_id="shop-1",
    )

    offer = await build_public_offer_view(
        _OfferDb(_public_catalog_rows()),
        settings,
    )

    assert offer.sale_ready is True
    assert offer.monthly_label == "1 000 ₽"
    assert offer.annual_label == "10 000 ₽"
    assert offer.annual_saving_label == "2 000 ₽"
    assert offer.trial_days == 7


@pytest.mark.anyio
async def test_public_offer_fails_closed_for_wrong_price() -> None:
    settings = Settings.model_construct(billing_checkout_enabled=True)
    offer = await build_public_offer_view(
        _OfferDb(_public_catalog_rows(annual_amount_minor=999_000)),
        settings,
        now=datetime(2026, 8, 21, tzinfo=UTC),
    )

    assert offer.catalog_ready is False
    assert offer.sale_ready is False


@pytest.mark.anyio
async def test_public_offer_uses_latest_effective_catalog_version() -> None:
    now = datetime(2026, 8, 21, tzinfo=UTC)
    common = {
        "plan_code": "personal",
        "currency": "RUB",
        "storage_bytes": 5_000_000_000,
        "processing_mode": "unlimited",
        "enabled_for_checkout": True,
        "policy_snapshot": {"offer_version": PUBLIC_APPROVED_OFFER_VERSION},
    }
    future_common = {**common, "policy_snapshot": {"offer_version": "personal-future"}}
    rows = [
        BillingPlanVersion(
            cycle="month",
            version=2,
            amount_minor=100_000,
            effective_from=now + timedelta(days=1),
            **future_common,
        ),
        BillingPlanVersion(
            cycle="month",
            version=1,
            amount_minor=100_000,
            effective_from=now - timedelta(days=1),
            **common,
        ),
        BillingPlanVersion(
            cycle="year",
            version=1,
            amount_minor=1_000_000,
            effective_from=now - timedelta(days=1),
            **common,
        ),
    ]

    offer = await build_public_offer_view(
        _OfferDb(rows),
        Settings.model_construct(billing_checkout_enabled=False),
        now=now,
    )

    assert offer.catalog_ready is True
    assert offer.offer_version == PUBLIC_APPROVED_OFFER_VERSION
    assert offer.annual_monthly_equivalent_label == "833 ₽"


@pytest.mark.anyio
async def test_public_offer_fails_closed_for_unapproved_offer_revision() -> None:
    rows = _public_catalog_rows()
    for row in rows:
        row.policy_snapshot = {"offer_version": "personal-legacy"}

    offer = await build_public_offer_view(
        _OfferDb(rows),
        Settings.model_construct(billing_checkout_enabled=False),
        now=datetime(2026, 8, 21, tzinfo=UTC),
    )

    assert offer.catalog_ready is False
    assert offer.sale_ready is False


@pytest.mark.anyio
async def test_public_offer_keeps_landing_available_when_catalog_database_is_down() -> None:
    offer = await build_public_offer_view(
        _UnavailableOfferDb(),
        Settings.model_construct(billing_checkout_enabled=True),
    )

    assert offer.catalog_ready is False
    assert offer.sale_ready is False


def test_public_landing_explains_product_and_download_path(client) -> None:
    response = client.get("/")

    assert response.status_code == 200
    for copy in (
        "Записывайте звонки",
        "в любом приложении",
        "Без ботов",
        "Без VPN",
        "Расшифровка по спикерам и итоги",
        "Много встреч",
        "Важно не упустить главное",
        "Собственники и руководители",
        "Фрилансеры и консультанты",
        "Продажи, HR, проекты и продукты",
        "GRAF встраивается",
        "Итоги и действия",
        "Будьте в разговоре",
    ):
        assert copy in response.text
    assert response.text.count('href="/download"') >= 3
    assert 'href="/login?next=/meetings"' in response.text
    assert 'href="#how"' in response.text
    assert '<main id="main">' in response.text
    assert 'role="tablist"' in response.text
    assert response.text.count('role="tabpanel"') == 3
    assert 'data-panel="transcript" hidden' not in response.text
    assert 'data-panel="outcomes" hidden' not in response.text


def test_public_landing_explains_google_calendar_data_use() -> None:
    html = render_template(
        "public/landing.html",
        page_title="GRAF",
        canonical_url="https://rec.2brain.pro/",
        social_title="GRAF",
        social_description="GRAF",
        public_offer=PublicOfferView(),
        public_analytics={"enabled": False},
    )

    assert 'href="#calendar"' not in html
    assert 'id="calendar"' not in html
    faq_marker = '<details data-faq-id="google_calendar">'
    assert faq_marker in html
    # The long legal answer follows the product questions, not before them.
    assert html.index('data-faq-id="recognition"') < html.index(faq_marker)
    assert html.index('data-faq-id="storage"') < html.index(faq_marker)
    faq_item = html.split(faq_marker, 1)[1].split("</details>", 1)[0]
    for copy in (
        "Как GRAF использует Google Calendar",
        "только в тех календарях, которые вы выбрали",
        "ближайшие встречи",
        "напоминать о них",
        "контекст для записи",
        "не создает, не изменяет и не удаляет события",
        "можете отключить календарь от GRAF",
        "не начинает запись и не подключает GRAF к звонку",
        "Доступ для всех пользователей откроется после проверки Google",
    ):
        assert copy in faq_item
    assert 'href="/privacy"' in faq_item

    parser = _StructuredDataParser()
    parser.feed(html)
    structured_data = [json.loads(document) for document in parser.documents]
    faq = next(document for document in structured_data if document["@type"] == "FAQPage")
    google_calendar = next(
        item for item in faq["mainEntity"] if item["name"] == "Как GRAF использует Google Calendar?"
    )
    assert (
        "только в тех календарях, которые вы выбрали" in google_calendar["acceptedAnswer"]["text"]
    )


def test_public_landing_and_download_present_windows_beta_and_browser_upload_cta() -> None:
    from twobrain_rec_server.public.windows_feed import WindowsStoreRelease

    landing_html = render_template(
        "public/landing.html",
        page_title="GRAF",
        canonical_url="https://rec.2brain.pro/",
        social_title="GRAF",
        social_description="GRAF",
        public_offer=PublicOfferView(),
        public_analytics={"enabled": False},
    )
    assert "Windows и Linux пока не поддерживаются" not in landing_html
    assert "Windows (бета)" in landing_html
    assert "Загрузить запись в браузере" in landing_html
    assert 'href="/login?next=/meetings"' in landing_html

    download_html = render_template(
        "public/download.html",
        page_title="Скачать GRAF",
        canonical_url="https://rec.2brain.pro/download",
        social_title="Скачать GRAF",
        social_description="Скачать GRAF",
        start_url="/login?next=/meetings",
        windows_store=WindowsStoreRelease(store_id="9PLTQD4KRC8L"),
        public_analytics={"enabled": False, "product_activation_bridge": None},
    )
    assert "Windows (бета)" in download_html
    assert "Бета-версия" in download_html


def test_public_landing_uses_fingerprinted_local_assets(client) -> None:
    response = client.get("/")

    for asset in (
        "landing.css",
        "landing.js",
        "graf-hero-packshot.png",
        "graf-hero-packshot-mobile.png",
        "graf-recording-landing.png",
        "graf-transcript-landing.png",
        "graf-transcript-landing-mobile.png",
        "graf-summary-landing.png",
        "fonts/onest-cyrillic.woff2",
        "fonts/onest-latin.woff2",
    ):
        assert f"/static/public/{asset}?v=" in response.text
    assert "assets/screenshots" not in response.text
    assert "styles.css" not in response.text
    assert "script.js" not in response.text


def test_public_landing_price_is_fail_closed_without_catalog(client) -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert 'id="price"' not in response.text
    assert "10 000 ₽" not in response.text
    assert "1 000 ₽" not in response.text


def test_sale_ready_template_renders_exact_price_and_annual_saving() -> None:
    offer = PublicOfferView(
        catalog_ready=True,
        sale_ready=True,
        monthly_amount_minor=100_000,
        annual_amount_minor=1_000_000,
        monthly_label="1 000 ₽",
        annual_label="10 000 ₽",
        annual_saving_minor=200_000,
        annual_saving_label="2 000 ₽",
        annual_monthly_equivalent_label="833 ₽",
        offer_version=PUBLIC_APPROVED_OFFER_VERSION,
    )
    html = render_template(
        "public/landing.html",
        page_title="GRAF",
        canonical_url="https://rec.2brain.pro/",
        social_title="GRAF",
        social_description="GRAF",
        public_offer=offer,
        public_analytics={"enabled": False},
    )

    assert 'id="price"' in html
    assert "1 000 ₽" in html
    assert "10 000 ₽" in html
    assert "2 000 ₽ экономии" in html
    assert "≈ 833 ₽ в месяц" in html
    assert "−20%" not in html
    assert "price-notice" not in html.split('<article class="price-card', 1)[1]

    parser = _StructuredDataParser()
    parser.feed(html)
    structured_data = [json.loads(document) for document in parser.documents]
    software = next(
        document for document in structured_data if document["@type"] == "SoftwareApplication"
    )
    assert software["downloadUrl"] == "https://rec.2brain.pro/download"
    assert [offer["price"] for offer in software["offers"]] == ["1000", "10000"]


def test_catalog_ready_template_publishes_tariff_before_payment_is_enabled() -> None:
    offer = PublicOfferView(
        catalog_ready=True,
        sale_ready=False,
        monthly_amount_minor=100_000,
        annual_amount_minor=1_000_000,
        monthly_label="1 000 ₽",
        annual_label="10 000 ₽",
        annual_saving_minor=200_000,
        annual_saving_label="2 000 ₽",
        offer_version=PUBLIC_APPROVED_OFFER_VERSION,
    )
    html = render_template(
        "public/landing.html",
        page_title="GRAF",
        canonical_url="https://rec.2brain.pro/",
        social_title="GRAF",
        social_description="GRAF",
        public_offer=offer,
        public_analytics={"enabled": False},
    )

    assert 'id="price"' in html
    assert "1 000 ₽" in html
    assert "10 000 ₽" in html
    assert "Оплата временно недоступна" in html
    # Unavailable payment is a visible note under the price, not a footnote.
    assert '<p class="price-notice" role="note">' in html
    assert 'class="price-foot">Оплата' not in html
    # The trial and the paid renewal are described separately.
    assert "Пробный период — без карты и без списаний." in html
    assert "Автопродление платного тарифа можно отключить до оплаты" in html
    assert "на «Личном»" not in html

    parser = _StructuredDataParser()
    parser.feed(html)
    structured_data = [json.loads(document) for document in parser.documents]
    software = next(
        document for document in structured_data if document["@type"] == "SoftwareApplication"
    )
    assert "offers" not in software


def test_public_landing_sanitizes_unsafe_utm_values(client) -> None:
    response = client.get(
        "/?utm_source=Yandex_Direct&utm_medium=CPC&utm_campaign=2026q3_b2c_launch_ru"
        "&utm_content=customer@example.com"
    )

    assert response.status_code == 200
    assert "customer@example.com" not in response.text


def test_public_landing_analytics_has_opt_in_consent_widget(
    postgres_worker_database_url: str,
    public_basis_register,
) -> None:
    settings = Settings(
        database_url=postgres_worker_database_url,
        minio_access_key="test",
        minio_secret_key="test",
        minio_bucket="test-bucket",
        public_analytics_enabled=True,
        public_analytics_validation_mode="render_only",
        public_analytics_yandex_metrica_id="12345678",
        public_analytics_replay_enabled=True,
    )
    app = create_app(settings)

    with TestClient(app) as test_client:
        response = test_client.get("/")

    assert response.status_code == 200
    assert "graf-public-analytics-config" in response.text
    assert "analytics.js?v=" in response.text
    assert "cookieconsent.umd.js" in response.text
    assert "cookieconsent.css" in response.text
    assert "show-preferencesModal" in response.text
    assert '"replay_allowed": false' in response.text
    assert '"webvisor_allowed": false' in response.text


def test_public_download_handoff_is_available(client) -> None:
    class PlatformCards(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.articles: list[str | None] = []
            self.statuses: dict[str, str | None] = {}
            self.links: dict[str, list[str]] = {}

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            attributes = dict(attrs)
            if tag == "article":
                platform = attributes.get("data-platform")
                self.articles.append(platform)
                if platform:
                    assert platform not in self.statuses
                    self.statuses[platform] = attributes.get("data-platform-status")
                    self.links[platform] = []
            elif tag == "a" and "href" in attributes:
                for platform in self.articles:
                    if platform:
                        self.links[platform].append(attributes["href"] or "")

        def handle_endtag(self, tag: str) -> None:
            if tag == "article":
                self.articles.pop()

    response = client.get("/download")

    assert response.status_code == 200
    assert "Скачать GRAF" in response.text
    assert ">Скачать для macOS</a>" in response.text
    assert "универсальный установщик" not in response.text
    assert "Linux" not in response.text
    assert "запись экрана и системного звука" in response.text
    assert "GRAF записывает только звук и не сохраняет видео экрана" in response.text
    assert "доступ к микрофону" in response.text
    assert "Apple Silicon или Intel" in response.text
    assert "macOS 14.5 или новее" in response.text
    assert response.text.count("/static/public/downloads/graf.pkg?v=") == 1
    cards = PlatformCards()
    cards.feed(response.text)
    assert cards.statuses == {"macos": None, "windows": "planned"}
    assert sum(link.startswith("/static/public/downloads/graf.pkg?v=") for link in cards.links["macos"]) == 1
    assert cards.links["windows"] == []


def test_public_download_page_shows_the_installer_version_and_size_it_can_prove(
    client, monkeypatch
) -> None:
    monkeypatch.setattr(
        "twobrain_rec_server.public.web.load_macos_installer",
        lambda: MacosInstaller(version="2026.12.13.1", size_bytes=10_661_944),
    )

    response = client.get("/download")

    assert response.status_code == 200
    assert "Версия <span data-installer-version>2026.12.13.1</span>" in response.text
    assert "<span data-installer-size>10,7 МБ</span>" in response.text


def test_public_download_page_names_no_numbers_without_proof(client, monkeypatch) -> None:
    monkeypatch.setattr("twobrain_rec_server.public.web.load_macos_installer", lambda: None)

    response = client.get("/download")

    assert response.status_code == 200
    assert ">Скачать для macOS</a>" in response.text
    assert "data-installer-facts" not in response.text
    assert "МБ" not in response.text and "КБ" not in response.text


def test_public_landing_hero_shows_product_packshot(client) -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert response.text.count("data-hero-product") == 1
    assert "/static/public/graf-hero-packshot.png?v=" in response.text
    assert "/static/public/graf-hero-packshot-mobile.png?v=" in response.text
    assert "Название встречи, участники и задачи вымышлены." in response.text


def test_public_legal_and_discovery_routes_are_available(client) -> None:
    pages = {
        "/privacy": "Политика обработки персональных данных",
        "/cookies": "Политика cookies",
        "/terms": "Условия использования GRAF",
        "/offer": "Условия оплаты и возврата",
        "/analytics-consent": "Как GRAF использует аналитику",
    }
    for path, heading in pages.items():
        response = client.get(path)
        assert response.status_code == 200
        assert heading in response.text
        assert 'href="/privacy"' in response.text
        assert 'href="/cookies"' in response.text
        assert 'href="/terms"' in response.text
        assert 'href="/offer"' in response.text
        assert 'href="/analytics-consent"' in response.text
        config = json.loads(response.text.split(
            '<script id="graf-public-analytics-config" type="application/json">', 1,
        )[1].split("</script>", 1)[0])
        assert config["enabled"] is False
        assert config["consent_control_endpoint"] == "/analytics/public-consent"
        assert config["external_counter_allowed"] is False
        assert config["replay_allowed"] is False
        assert config["yandex_metrica_id"] is None

    sitemap = client.get("/sitemap.xml")
    assert sitemap.status_code == 200
    assert "https://rec.2brain.pro/offer" in sitemap.text


def test_public_legal_copy_matches_product_and_analytics_truth(client) -> None:
    privacy = client.get("/privacy").text
    privacy_copy = " ".join(privacy.split())
    terms = client.get("/terms").text
    cookies = client.get("/cookies").text
    analytics = client.get("/analytics-consent").text
    offer = client.get("/offer").text

    for required in (
        "предприниматель Шишеня Ян Александрович",
        "ИНН 667803118920",
        "ОГРНИП 320665800036109",
        "yan@shishenya.ru",
        "Редакция от 22 октября 2026 года",
        "поставщикам вычислительных ресурсов",
        "поставщикам распознавания речи",
        "могут передаваться материалы встречи, запросы и результаты обработки",
        "GRAF не продает персональные данные",
        "трансграничной передачи",
        "Данные Google Calendar",
        "доступ только для чтения",
        "Исходные (необезличенные) данные пользователя Google",
        "Исходные данные Google могут быть раскрыты только",
        "Агрегированные или обезличенные показатели",
        "поставщикам моделей искусственного интеллекта",
        "не создает, не изменяет и не удаляет события Google Calendar",
        "не отправляет участникам встречи итоги автоматически",
        "не используются для разработки, улучшения или обучения неперсонализированных",
        "Другим категориям третьих лиц исходные данные Google не передаются",
        "передаваться поставщикам внутренней аналитики",
        "Google API Services User Data Policy",
        "Limited Use",
        "При отдельной очистке календарного контекста GRAF удаляет связь с событием",
        "Название, уже присвоенное встрече, может сохраняться как название встречи",
        "не отзывает доступ на стороне Google",
        "сохраняются без автоматического удаления по возрасту",
        "удаление — по отдельному решению или обязательному требованию",
        "Окно применения источника — 90 дней",
        "могут сохраняться после удаления основной записи",
        "не передается этим журналом в PostHog, Метрику или рекламные платформы",
        "шифрование при передаче",
        "ограничения обязательны для сотрудников, подрядчиков и правопреемников",
    ):
        assert required in privacy_copy
    for internal_detail in (
        "MediaScribe",
        "LiteLLM",
        "Langfuse",
        "Temporal",
        "Яндекс",
        "AWS",
        "eu-west",
        "cloud.langfuse.com",
        "канонический текст",
        "модельный маршрут",
    ):
        assert internal_detail not in privacy_copy
    assert "как правило, до 90 дней" not in privacy_copy
    assert "законное основание" in terms
    assert "проинформировать участников о записи" in terms
    assert "До выбора пользователя" in analytics
    assert "Вебвизор" in analytics
    assert "Вебвизор" in cookies
    assert "Платежный интерфейс временно недоступен" in offer
    assert PUBLIC_APPROVED_OFFER_VERSION == "personal-2026-09-27"
    assert "Редакция от 27 сентября 2026 года" in offer


@pytest.mark.anyio
async def test_sale_ready_requires_a_live_production_shop() -> None:
    test_shop = Settings.model_construct(
        billing_checkout_enabled=True,
        billing_yookassa_shop_id="shop-test",
        billing_yookassa_environment="test",
    )

    offer = await build_public_offer_view(_OfferDb(_public_catalog_rows()), test_shop)

    # The tariffs stay published, but a test shop never promises a payment.
    assert offer.catalog_ready is True
    assert offer.sale_ready is False
    assert offer.monthly_label == "1 000 ₽"

    live_shop = Settings.model_construct(
        billing_checkout_enabled=True,
        billing_yookassa_shop_id="shop-live",
        billing_yookassa_environment="production",
    )
    live_offer = await build_public_offer_view(_OfferDb(_public_catalog_rows()), live_shop)

    assert live_offer.sale_ready is True


@pytest.mark.anyio
async def test_public_storage_price_is_the_same_versioned_total_as_checkout():
    from twobrain_rec_server.db.models import BillingStoragePriceVersion

    class Db(_OfferDb):
        async def scalars(self, query):
            if "billing_storage_price_versions" in str(query):
                return [
                    BillingStoragePriceVersion(
                        id=None,
                        version=1,
                        capacity_bytes=10_000_000_000,
                        cycle=cycle,
                        amount_minor=amount,
                        currency="RUB",
                    )
                    for cycle, amount in [("month", 25000), ("year", 250000)]
                ]
            return await super().scalars(query)

    offer = await build_public_offer_view(
        Db(_public_catalog_rows()), Settings.model_construct(billing_checkout_enabled=False)
    )
    assert offer.storage_options == (
        {
            "capacity_label": "10 ГБ",
            "monthly_addon_label": "250 ₽",
            "annual_addon_label": "2 500 ₽",
            "monthly_total_label": "1 250 ₽",
            "annual_total_label": "12 500 ₽",
        },
    )
    assert not offer.sale_ready
