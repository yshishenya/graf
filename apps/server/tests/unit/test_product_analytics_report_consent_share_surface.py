"""Protected R11 stays unavailable without proven comparable input; R07 remains independent."""

import asyncio
import json
import os
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from twobrain_rec_server.db.models.product_analytics import AnonymousPageAggregateBucket
from twobrain_rec_server.product_analytics.anonymous_aggregate import (
    INSTALLER_DELIVERY_SURFACE,
)
from twobrain_rec_server.product_analytics.report_surface import (
    REPORT_COUNTS_VERSION,
    build_product_report_surface,
)

BUCKET_DATE = date(2026, 9, 1)
PERIOD = {"period_start": BUCKET_DATE.isoformat(), "period_end": BUCKET_DATE.isoformat()}

SPEND_EXPORT_SAMPLE = """date,campaign,ad,spend_rub,clicks
2026-09-01,brand-search,ad-brand,20000,50
2026-09-01,generic-search,ad-generic,30000,80
"""


async def _reset_aggregate(database_url: str) -> None:
    engine = create_async_engine(database_url, poolclass=NullPool)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                AnonymousPageAggregateBucket.__table__.delete()
            )
    finally:
        await engine.dispose()


async def _seed_buckets(database_url: str, buckets: list[dict]) -> None:
    engine = create_async_engine(database_url, poolclass=NullPool)
    try:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            for bucket in buckets:
                session.add(
                    AnonymousPageAggregateBucket(
                        id=uuid4(),
                        bucket_date=bucket.get("bucket_date", BUCKET_DATE),
                        surface=bucket.get("surface", "public_landing"),
                        landing_path=bucket.get("landing_path", "/"),
                        campaign=bucket.get("campaign"),
                        device_class="desktop",
                        referrer_category="paid",
                        traffic_class=bucket.get("traffic_class", "external"),
                        visits=bucket["visits"],
                    )
                )
            await session.commit()
    finally:
        await engine.dispose()


async def _surface(database_url: str, environ: dict[str, str]) -> dict:
    engine = create_async_engine(database_url, poolclass=NullPool)
    try:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            return await build_product_report_surface(session, environ=environ)
    finally:
        await engine.dispose()


@pytest.fixture
def report_database_url(postgres_schema_database_url: str) -> str:
    asyncio.run(_reset_aggregate(postgres_schema_database_url))
    return postgres_schema_database_url


def _write_counts(tmp_path: Path, payload: dict) -> str:
    path = tmp_path / "report-counts.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return str(path)


def _write_spend(tmp_path: Path, text: str = SPEND_EXPORT_SAMPLE) -> str:
    path = tmp_path / "ad-cabinet-spend.csv"
    path.write_text(text, encoding="utf-8")
    return str(path)


def _counts_payload(**overrides) -> dict:
    payload = {
        "version": REPORT_COUNTS_VERSION,
        "consent_visits": 41,
        "conversions": {},
        **PERIOD,
    }
    payload.update(overrides)
    return payload


@pytest.mark.parametrize(
    ("buckets", "reported_count", "claimed_surfaces"),
    [
        ([], 0, ["public_landing"]),
        ([(100, "/")], 41, ["public_landing"]),
        ([(100, "/")], 101, ["public_landing"]),
        ([(100, "/")], 41, ["public_signup_completed"]),
        ([(3, "/"), (1, "/download")], 3, ["public_landing", "public_download"]),
    ],
)
def test_file_counts_do_not_establish_a_consent_ratio(
    report_database_url: str, tmp_path: Path, buckets, reported_count, claimed_surfaces,
) -> None:
    asyncio.run(_seed_buckets(report_database_url, [
        {"visits": visits, "landing_path": path, "surface": "public_landing" if path == "/" else "public_download"}
        for visits, path in buckets
    ]))
    environ = {
        "TWOBRAIN_PRODUCT_ANALYTICS_REPORT_COUNTS_FILE": _write_counts(
            tmp_path, _counts_payload(consent_visits=reported_count, source_surfaces=claimed_surfaces),
        )
    }

    surface = asyncio.run(_surface(report_database_url, environ))
    share = surface["consent_share"]

    assert surface["counts_state"]["usable"] is True
    assert share["published"] is False
    assert share["blocked_reason"] == "consent_source_unverified"
    for field in (
        "aggregate_visits", "consent_visits", "consent_share", "consent_share_percent",
        "consent_share_label", "numerator_source", "denominator_source",
    ):
        assert share[field] is None
    assert "consent_visits" not in surface["counts_state"]


def test_missing_counts_file_leaves_the_share_unmeasured(
    report_database_url: str,
    tmp_path: Path,
) -> None:
    asyncio.run(_seed_buckets(report_database_url, [{"visits": 100}]))
    environ = {
        "TWOBRAIN_PRODUCT_ANALYTICS_REPORT_COUNTS_FILE": str(tmp_path / "absent.json")
    }

    surface = asyncio.run(_surface(report_database_url, environ))
    share = surface["consent_share"]

    assert share["published"] is False
    assert share["blocked_reason"] == "counts_unavailable"
    assert share["consent_share_label"] is None
    assert "report_counts_unavailable" in share["counts_file_errors"]


def test_cost_per_installer_download_uses_the_level_1_download_counter(
    report_database_url: str,
    tmp_path: Path,
) -> None:
    asyncio.run(
        _seed_buckets(
            report_database_url,
            [
                {"visits": 60, "campaign": "brand-search"},
                {"visits": 40, "campaign": "generic-search"},
                {"surface": INSTALLER_DELIVERY_SURFACE, "visits": 5, "campaign": "brand-search"},
                {"surface": INSTALLER_DELIVERY_SURFACE, "visits": 2, "campaign": "generic-search"},
                {"surface": INSTALLER_DELIVERY_SURFACE, "visits": 70, "campaign": "brand-search",
                 "bucket_date": BUCKET_DATE - timedelta(days=1)},
            ],
        )
    )
    environ = {
        "TWOBRAIN_PRODUCT_ANALYTICS_REPORT_COUNTS_FILE": _write_counts(
            tmp_path,
            _counts_payload(
                consent_visits=41,
                conversions={"brand-search": {"first_value": 4}},
            ),
        ),
        "TWOBRAIN_PRODUCT_ANALYTICS_AD_CABINET_EXPORT_FILE": _write_spend(tmp_path),
    }

    surface = asyncio.run(_surface(report_database_url, environ))
    cost = surface["cost_per_result"]

    assert cost["blocked_reason"] is None
    downloads = next(
        report for report in cost["companion_reports"] if report["metric_id"] == "cost_per_installer_download"
    )
    by_campaign = {row["label"]: row for row in downloads["rows"]}

    # Знаменатель взят из обезличенного счёта уровня 1, а не из файла оператора.
    assert by_campaign["brand-search"]["results"] == 5
    assert by_campaign["brand-search"]["cost_per_result"] == 4000.0
    # Корзина меньше минимального размера не раскрывается: кампания без
    # раскрытых скачиваний получает «нет данных», а не выдуманный ноль.
    assert by_campaign["generic-search"]["results"] is None
    assert by_campaign["generic-search"]["state"] == "results_not_measured"
    assert by_campaign["generic-search"]["cost_per_result"] is None
    assert by_campaign["generic-search"]["rendered_cost"] == "нет данных"
    assert cost["report"]["rows"][0]["cost_per_result"] == 20000.0 / 4


def test_reports_require_a_period_to_compare_counts(
    report_database_url: str,
    tmp_path: Path,
) -> None:
    asyncio.run(_seed_buckets(report_database_url, [{"visits": 100}]))
    payload = _counts_payload()
    payload.pop("period_start")
    payload.pop("period_end")
    environ = {
        "TWOBRAIN_PRODUCT_ANALYTICS_REPORT_COUNTS_FILE": _write_counts(tmp_path, payload),
        "TWOBRAIN_PRODUCT_ANALYTICS_AD_CABINET_EXPORT_FILE": _write_spend(tmp_path),
    }

    surface = asyncio.run(_surface(report_database_url, environ))
    cost = surface["cost_per_result"]

    assert cost["blocked_reason"] == "report_period_unknown"
    assert cost["report"] is None
    share = surface["consent_share"]
    assert share["published"] is False
    assert share["blocked_reason"] == "report_period_unknown"
    for field in (
        "aggregate_visits", "consent_visits", "consent_share",
        "consent_share_percent", "consent_share_label",
    ):
        assert share[field] is None


def test_counts_file_with_personal_data_is_refused(
    report_database_url: str,
    tmp_path: Path,
) -> None:
    asyncio.run(_seed_buckets(report_database_url, [{"visits": 100}]))
    environ = {
        "TWOBRAIN_PRODUCT_ANALYTICS_REPORT_COUNTS_FILE": _write_counts(
            tmp_path,
            _counts_payload(conversions={"client@example.com": {"first_value": 3}}),
        )
    }

    surface = asyncio.run(_surface(report_database_url, environ))

    assert surface["counts_state"]["usable"] is False
    assert "report_counts_campaign_label_forbidden" in surface["counts_state"]["file_errors"]
    # Сама метка с контактом в отчёт не попадает.
    assert "client@example.com" not in json.dumps(surface, ensure_ascii=False)
    assert surface["consent_share"]["published"] is False
    assert surface["consent_share"]["blocked_reason"] == "counts_unavailable"


def test_surface_without_a_database_names_the_gap_instead_of_a_zero(tmp_path: Path) -> None:
    environ = {
        "TWOBRAIN_PRODUCT_ANALYTICS_REPORT_COUNTS_FILE": _write_counts(tmp_path, _counts_payload())
    }

    surface = asyncio.run(build_product_report_surface(None, environ=environ))
    share = surface["consent_share"]

    # База недоступна: знаменателя нет. Это пробел измерения, и он называется
    # своим именем, а не превращается в ноль процентов.
    assert surface["aggregate_state"] == "unavailable"
    assert share["published"] is False
    assert share["blocked_reason"] == "aggregate_unavailable"
    assert share["aggregate_visits"] is None
    assert share["consent_share"] is None
    assert share["consent_share_label"] is None


def test_report_surface_names_its_sources_and_owners(
    report_database_url: str,
    tmp_path: Path,
) -> None:
    environ = {
        "TWOBRAIN_PRODUCT_ANALYTICS_REPORT_COUNTS_FILE": _write_counts(tmp_path, _counts_payload()),
        "TWOBRAIN_PRODUCT_ANALYTICS_AD_CABINET_EXPORT_FILE": _write_spend(tmp_path),
    }

    surface = asyncio.run(_surface(report_database_url, environ))

    assert surface["owners"] == {
        "R07": "growth analytics operator",
        "R11": "privacy/security reviewer",
    }
    assert surface["reports"] == {
        "R11_consent_coverage": "consent_share",
        "R07_cost_per_result": "cost_per_result",
    }
    assert surface["counts_state"]["usable"] is True
    assert any("одинаковой единицей счёта" in caveat for caveat in surface["caveats"])
    assert os.path.basename(surface["counts_state"]["state_path"]) == "report-counts.json"


@pytest.mark.parametrize("consent_visits", [1, 2, 41])
def test_suppressed_real_buckets_do_not_disclose_consent_counts(
    report_database_url: str, tmp_path: Path, consent_visits: int,
) -> None:
    asyncio.run(_seed_buckets(report_database_url, [
        {"visits": 1}, {"visits": 2, "landing_path": "/download"},
    ]))
    surface = asyncio.run(_surface(report_database_url, {
        "TWOBRAIN_PRODUCT_ANALYTICS_REPORT_COUNTS_FILE": _write_counts(
            tmp_path, _counts_payload(consent_visits=consent_visits),
        ),
    }))
    share = surface["consent_share"]
    assert share["aggregate_visits"] is None
    assert share["consent_visits"] is None
    assert share["published"] is False
    assert share["blocked_reason"] == "consent_source_unverified"
    assert "consent_visits" not in surface["counts_state"]
