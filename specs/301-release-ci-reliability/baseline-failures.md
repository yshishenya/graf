# F301 — исходный разбор отказов `release-full`

Снимок: 9 декабря 2026 года, только чтение GitHub API и журналов заданий. Период: запуски, созданные с 15 октября 2026 года. Классы выведены по истории коммитов, а не воспроизведением; ограничения — в `spec.md`.

## Попытки

| run_id / попытка | Создан (UTC) | Главная причина |
|---|---|---|
| 38813784597/1 | 2026-10-15 21:58 | defect |
| 38840326933/1 | 2026-10-16 02:25 | defect |
| 39679802785/1 | 2026-10-21 21:33 | defect |
| 40370027007/1 | 2026-10-26 17:35 | defect |
| 40573065595/1 | 2026-10-27 19:52 | defect |
| 40606039505/1 | 2026-10-28 00:01 | defect |
| 40609630585/1 | 2026-10-28 00:34 | defect |
| 40613955028/1 | 2026-10-28 01:15 | unknown |
| 40635614901/1 | 2026-10-28 05:01 | infra |
| 41236519294/1 | 2026-10-31 19:56 | defect |
| 41239402369/1 | 2026-10-31 20:32 | infra |
| 41273275580/1 | 2026-11-01 04:29 | defect |
| 41311924603/1 | 2026-11-01 13:34 | defect |
| 41810155228/1 | 2026-11-04 09:49 | defect |
| 42364185971/1 | 2026-11-07 10:29 | defect |
| 42707379660/1 | 2026-11-09 21:57 | defect |
| 43198595244/1 | 2026-11-12 10:14 | defect |
| 43242236185/1 | 2026-11-12 14:55 | defect |
| 43243102998/1 | 2026-11-12 15:00 | defect |
| 43599327958/1 | 2026-11-14 13:21 | defect |
| 43875043661/1 | 2026-11-16 13:21 | defect |
| 43879019850/1 | 2026-11-16 13:46 | defect |
| 44067188639/1 | 2026-11-17 10:41 | defect |
| 45066123531/1 | 2026-11-22 20:23 | defect |
| 45164571369/1 | 2026-11-23 11:22 | flaky |
| 47867139717/1 | 2026-12-07 16:29 | infra |
| 47867139717/2 | 2026-12-07 16:29 | infra |
| 48332070500/1 | 2026-12-09 15:06 | defect |
| 48352417438/1 | 2026-12-09 16:42 | infra |
| 48364949554/1 | 2026-12-09 17:42 | infra |

## Контрольный набор: файлы тестов с отказами

Для US1 и FR-001 берутся 32 файла с классом `defect`: каждый из них должен выбираться проверкой PR при изменении путей, которые внесли ошибку. Пути определяются на этапе плана.

| Файл теста | Запусков | Классы |
|---|---|---|
| `tests/contract/test_copy_convention_contract.py` | 7 | defect: 11 |
| `tests/contract/test_openapi_contract_drift.py` | 3 | defect: 3 |
| `tests/contract/test_rls_table_inventory_contract.py` | 3 | defect: 6 |
| `tests/integration/test_meeting_comments_browser.py` | 3 | defect: 3 |
| `tests/contract/test_public_traffic_measurement_contract.py` | 2 | defect: 2 |
| `tests/integration/test_billing_fair_use_operator.py` | 2 | defect: 2 |
| `tests/integration/test_billing_notification_flow.py` | 2 | defect: 2 |
| `tests/integration/test_billing_rls.py` | 2 | defect: 4 |
| `tests/integration/test_billing_usability.py` | 2 | defect: 3 |
| `tests/integration/test_provider_refund_observation.py` | 2 | defect: 22 |
| `tests/unit/test_processing_temporal_workflow.py` | 2 | infra: 2 |
| `apps/macos/Shared/Tests/DesktopCabinetWorkspaceTests.swift` | 1 | flaky: 1 |
| `tests/contract/test_account_routes.py` | 1 | defect: 1 |
| `tests/contract/test_activation_milestone_delivery.py` | 1 | defect: 1 |
| `tests/contract/test_activation_milestone_ledger.py` | 1 | defect: 2 |
| `tests/contract/test_meeting_sharing_contract.py` | 1 | defect: 1 |
| `tests/contract/test_playback_normalization_contract.py` | 1 | defect: 1 |
| `tests/contract/test_product_analytics_measurement_contract.py` | 1 | defect: 1 |
| `tests/contract/test_product_analytics_provider_rollback.py` | 1 | defect: 2 |
| `tests/contract/test_product_analytics_provider_smoke_contract.py` | 1 | defect: 2 |
| `tests/contract/test_product_analytics_provider_smoke_output.py` | 1 | defect: 2 |
| `tests/contract/test_public_analytics_consent_enforcement.py` | 1 | defect: 1 |
| `tests/contract/test_public_guide_navigation.py` | 1 | defect: 1 |
| `tests/contract/test_public_guides_hub.py` | 1 | defect: 2 |
| `tests/contract/test_public_organic_measurement.py` | 1 | defect: 1 |
| `tests/contract/test_public_yandex_webmaster_verification.py` | 1 | defect: 3 |
| `tests/contract/test_recording_workflow_accessibility.py` | 1 | defect: 1 |
| `tests/integration/test_billing_return.py` | 1 | defect: 1 |
| `tests/integration/test_deployment_backup_snapshot.py` | 1 | defect: 1 |
| `tests/integration/test_playback_normalization_postgres.py` | 1 | defect: 1 |
| `tests/integration/test_postgres_migrations.py` | 1 | defect: 2 |
| `tests/integration/test_product_analytics_autocapture_pages.py` | 1 | defect: 1 |
| `tests/integration/test_rls_postgres_migrations.py` | 1 | unknown: 1 |
| `tests/integration/test_smoke_cleanup_deadlock.py` | 1 | defect: 3 |
| `tests/unit/test_billing_reconciliation_activity.py` | 1 | defect: 1 |

## Сбои среды

| Признак | Заданий |
|---|---|
| apt_install | 8 |
| browser_prep_apt | 8 |
| network | 7 |
| runner_not_acquired | 3 |
| job_timeout | 1 |
