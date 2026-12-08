"""Отчётная поверхность продукта отвечает и считает (FR-012, FR-041).

Проверяется не только арифметика, но и то, что код продукта действительно
вызывается: доля согласия и стоимость результата приходят с поверхности
``GET /api/v1/product-analytics/reports``. Поверхность закрыта аутентификацией,
потому что стоимость активации по кампании — это расход рекламного бюджета.
"""

import asyncio
import json
from datetime import date
from pathlib import Path
from uuid import uuid4

from tests.contract.test_ingest_openapi_contract import auth_headers
from twobrain_rec_server.db.models.product_analytics import AnonymousPageAggregateBucket
from twobrain_rec_server.product_analytics.report_surface import REPORT_COUNTS_VERSION

BUCKET_DATE = date(2026, 9, 1)
SPEND_EXPORT_SAMPLE = """date,campaign,ad,spend_rub,clicks
2026-09-01,brand-search,ad-brand,20000,50
2026-09-01,generic-search,ad-generic,30000,80
"""


async def _seed_buckets(client, buckets: list[dict]) -> None:
    async with client.app_state["sessionmaker"]() as session:
        for bucket in buckets:
            session.add(
                AnonymousPageAggregateBucket(
                    id=uuid4(),
                    bucket_date=BUCKET_DATE,
                    surface=bucket.get("surface", "public_landing"),
                    landing_path=bucket.get("landing_path", "/"),
                    campaign=bucket.get("campaign"),
                    device_class="desktop",
                    referrer_category="paid",
                    traffic_class="external",
                    visits=bucket["visits"],
                )
            )
        await session.commit()


def _write_report_inputs(
    monkeypatch, tmp_path: Path, *, consent_visits: int | None, with_period: bool = True
) -> None:
    counts_path = tmp_path / "report-counts.json"
    counts_path.write_text(
        json.dumps(
            {
                "version": REPORT_COUNTS_VERSION,
                **(
                    {"period_start": BUCKET_DATE.isoformat(), "period_end": BUCKET_DATE.isoformat()}
                    if with_period
                    else {}
                ),
                **({"consent_visits": consent_visits} if consent_visits is not None else {}),
                "conversions": {"brand-search": {"first_value": 4}},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    spend_path = tmp_path / "ad-cabinet-spend.csv"
    spend_path.write_text(SPEND_EXPORT_SAMPLE, encoding="utf-8")
    monkeypatch.setenv("TWOBRAIN_PRODUCT_ANALYTICS_REPORT_COUNTS_FILE", str(counts_path))
    monkeypatch.setenv("TWOBRAIN_PRODUCT_ANALYTICS_AD_CABINET_EXPORT_FILE", str(spend_path))


def test_reports_endpoint_hides_unverified_consent_but_computes_the_cost(
    client,
    monkeypatch,
    tmp_path: Path,
) -> None:
    asyncio.run(
        _seed_buckets(
            client,
            [
                {"visits": 60},
                {"visits": 40, "surface": "public_download", "landing_path": "/download"},
                {"visits": 30, "surface": "public_signup_completed", "landing_path": "/sign-up"},
                {"visits": 70, "surface": "public_installer_delivery", "campaign": "brand-search"},
                {
                    "visits": 2,
                    "surface": "public_installer_delivery",
                    "landing_path": "/download",
                    "campaign": "brand-search",
                },
            ],
        )
    )
    _write_report_inputs(monkeypatch, tmp_path, consent_visits=41)

    response = client.get("/api/v1/product-analytics/reports", headers=auth_headers())

    assert response.status_code == 200
    payload = response.json()
    share = payload["consent_share"]
    assert share["blocked_reason"] == "consent_source_unverified"
    assert share["consent_share_label"] is None
    assert share["aggregate_visits"] is None
    assert share["consent_visits"] is None
    assert share["numerator_source"] is None
    assert share["denominator_source"] is None
    assert share["published"] is False
    assert payload["aggregate_state"] == "measured"
    assert payload["minimum_bucket_size"]["minimum_bucket_size"] == 3
    assert payload["minimum_bucket_size"]["suppressed_buckets"] is None
    assert payload["cost_per_result"]["results_by_campaign"]["brand-search"]["installer_downloads"] == 70
    rows = {row["label"]: row for row in payload["cost_per_result"]["report"]["rows"]}
    assert rows["brand-search"]["cost_per_result"] == 5000.0
    assert rows["generic-search"]["results"] is None
    assert rows["generic-search"]["state"] == "results_not_measured"
    assert rows["generic-search"]["cost_per_result"] is None
    assert rows["generic-search"]["rendered_cost"] == "нет данных"
    assert payload["cost_per_result"]["report"]["spend_period_complete"] is True


def test_reports_endpoint_hides_a_ratio_with_only_installer_downloads(
    client,
    monkeypatch,
    tmp_path: Path,
) -> None:
    asyncio.run(_seed_buckets(client, [{"visits": 70, "surface": "public_installer_delivery"}]))
    _write_report_inputs(monkeypatch, tmp_path, consent_visits=0)

    response = client.get("/api/v1/product-analytics/reports", headers=auth_headers())

    assert response.status_code == 200
    share = response.json()["consent_share"]
    assert share["published"] is False
    assert share["consent_share"] is None
    assert share["consent_share_label"] is None
    assert share["blocked_reason"] == "consent_source_unverified"


def test_reports_endpoint_hides_unbounded_consent_share(client, monkeypatch, tmp_path: Path) -> None:
    asyncio.run(_seed_buckets(client, [{"visits": 100}]))
    _write_report_inputs(monkeypatch, tmp_path, consent_visits=41, with_period=False)

    response = client.get("/api/v1/product-analytics/reports", headers=auth_headers())

    assert response.status_code == 200
    share = response.json()["consent_share"]
    assert share["blocked_reason"] == "report_period_unknown"
    assert share["published"] is False
    assert share["aggregate_visits"] is None
    assert share["consent_visits"] is None
    assert share["consent_share_label"] is None


def test_reports_endpoint_keeps_cost_data_when_consent_count_is_missing(client, monkeypatch, tmp_path: Path) -> None:
    asyncio.run(_seed_buckets(client, [{"visits": 100}]))
    _write_report_inputs(monkeypatch, tmp_path, consent_visits=None)

    response = client.get("/api/v1/product-analytics/reports", headers=auth_headers())

    assert response.status_code == 200
    payload = response.json()
    share = payload["consent_share"]
    assert share["blocked_reason"] == "consent_counts_unavailable"
    assert share["published"] is False
    assert share["aggregate_visits"] is None
    assert share["consent_visits"] is None
    assert share["consent_share_percent"] is None
    cost = payload["cost_per_result"]
    assert cost["blocked_reason"] is None
    rows = {row["label"]: row for row in cost["report"]["rows"]}
    assert rows["brand-search"]["cost_per_result"] == 5000.0

    _write_report_inputs(monkeypatch, tmp_path, consent_visits=0)
    response = client.get("/api/v1/product-analytics/reports", headers=auth_headers())
    assert response.status_code == 200
    share = response.json()["consent_share"]
    assert share["published"] is False
    assert share["blocked_reason"] == "consent_source_unverified"
    assert share["consent_visits"] is None
    assert share["consent_share_percent"] is None
    assert response.json()["cost_per_result"]["report"]["rows"][0]["cost_per_result"] == 5000.0


def test_reports_endpoint_requires_an_authenticated_operator(client) -> None:
    response = client.get("/api/v1/product-analytics/reports")

    assert response.status_code == 401
