# Матрица для проверки выбора тестов

32 файла из исторической классификации. Путь причины — гипотеза по коммитам, не доказательство падения на конкретном PR. Длительность — сумма наблюдений по файлу в одном Full, не бюджет задания. Для приёмки каждой строки нужны точный diff PR и фактическое исполнение; неизвестное не считать успехом.

| Файл относительно apps/server | Возможный вход | Сейчас | Работа, с |
|---|---|---|---:|
| `tests/contract/test_account_routes.py` | apps/macos/** (3b8abbec1, F295 *Footprint*.swift; тест ищет 'otp' в именах .swift) | нет | 3.0 |
| `tests/contract/test_activation_milestone_delivery.py` | db/migrations 0112 storage_notification_states, scripts/bootstrap_runtime_database_roles.py (04f175c52) | нет | 155.3 |
| `tests/contract/test_activation_milestone_ledger.py` | db/migrations 0107_billing_registry, db/models (6a485e031) | нет | 30.0 |
| `tests/contract/test_copy_convention_contract.py` | public/templates/*.html, cabinet/templates/*.html (7 событий: d567a7dc5, 2340d6d2f, beb610d4e, 71a3d75d3, a1e11dfd2, bf0b98bde, ba23c52af) | да | 0.3 |
| `tests/contract/test_meeting_sharing_contract.py` | cabinet/static/summary-sharing.js, templates/meeting_share.html, api/cabinet.py (23d089550) | нет | 9.0 |
| `tests/contract/test_openapi_contract_drift.py` | api/auth.py, api/product_analytics.py (fc8fc32f1); api/cabinet.py (bf0b98bde); api/* (f2c5b8bc5) | да | 21.3 |
| `tests/contract/test_playback_normalization_contract.py` | api/cabinet.py, public playback (bf0b98bde) | нет | 4.2 |
| `tests/contract/test_product_analytics_measurement_contract.py` | public/consent.py, public/web.py, analytics.js, cabinet/templates/auth/analytics.html, migration 0108 (8d189785b) | нет | 2.4 |
| `tests/contract/test_product_analytics_provider_rollback.py` | infra/scripts/posthog-runtime-guard.sh (2df314e5c, d800cacec) | нет | 2.3 |
| `tests/contract/test_product_analytics_provider_smoke_contract.py` | product_analytics/provider_readiness.py и др. (8d189785b), вероятно | нет | 3.0 |
| `tests/contract/test_product_analytics_provider_smoke_output.py` | то же (8d189785b), вероятно | нет | 2.8 |
| `tests/contract/test_public_analytics_consent_enforcement.py` | нет: тот же SHA 2c82da906 прошёл в 42362802875 | неизвестно | 31.4 |
| `tests/contract/test_public_guide_navigation.py` | public/templates/zoom_recording_guide.html JSON-LD (beb610d4e) | нет | 2.6 |
| `tests/contract/test_public_guides_hub.py` | public/templates landing/guides JSON-LD (516710667) | нет | 10.0 |
| `tests/contract/test_public_organic_measurement.py` | public/templates (beb610d4e) | нет | 35.8 |
| `tests/contract/test_public_traffic_measurement_contract.py` | 40609630585: кода нет (между 5fe5bc711 и 200570770 только openapi.yaml/docs); 41311924603: 8d189785b | нет | 18.2 |
| `tests/contract/test_public_yandex_webmaster_verification.py` | public/* (8d189785b) | нет | 0.3 |
| `tests/contract/test_recording_workflow_accessibility.py` | cabinet templates/static (bf0b98bde) | нет | 0.0 |
| `tests/contract/test_rls_table_inventory_contract.py` | migrations 0107 (6a485e031), 0109 (e00ffe326), 0112/0113 (04f175c52, cbdbae725) | нет | 0.0 |
| `tests/integration/test_billing_fair_use_operator.py` | 43879019850: ошибка времени в самом тесте (fix d03114b6a); 44067188639: очистка тестовой БД при повторе (fix tests/fixtures/postgres_test_database.py) | нет | 1557.3 |
| `tests/integration/test_billing_notification_flow.py` | billing/fair_use.py, billing/notifications.py (cbdbae725); 2-е событие как выше | нет | 1271.4 |
| `tests/integration/test_billing_return.py` | billing/renewal_charge.py, cabinet/web_routes/billing.py (b74b77da0) | нет | 114.0 |
| `tests/integration/test_billing_rls.py` | изоляция strict-фикстур (fix e66c9ff3d только тесты); вход cbdbae725 migration 0113 | нет | 5.2 |
| `tests/integration/test_billing_usability.py` | cabinet billing templates (2340d6d2f); docs/evidence/140.../landing-review.md (686e4bb59) | нет | 0.0 |
| `tests/integration/test_deployment_backup_snapshot.py` | migrations 0112/0113 (head ревизии) | нет | 175.4 |
| `tests/integration/test_meeting_comments_browser.py` | cabinet sharing UI (bf0b98bde, 23d089550, aceb382e1/dcced785d) | нет | 12.0 |
| `tests/integration/test_playback_normalization_postgres.py` | скрытая ошибка порядка в тесте (fix cc7d47cb6 только тест) | нет | 18.4 |
| `tests/integration/test_postgres_migrations.py` | migrations 0112/0113 | нет | 57.2 |
| `tests/integration/test_product_analytics_autocapture_pages.py` | public/* (8d189785b) | нет | 7.8 |
| `tests/integration/test_provider_refund_observation.py` | изоляция strict-фикстур; файл менялся в 25e00393e, 914a99563 | частично | 11.7 |
| `tests/integration/test_smoke_cleanup_deadlock.py` | scripts/cleanup_smoke_artifacts.py + migration 0113 (cbdbae725) | нет | 68.4 |
| `tests/unit/test_billing_reconciliation_activity.py` | billing/reconciliation_observation.py (e00ffe326) | да | 0.3 |
