# Публичная Метрика и перенаправления ГРАФ — 7 декабря 2026

## Публичная Метрика и T121

В 15:59 UTC два GET к `https://rec.2brain.pro/` и `https://rec.2brain.pro/download`
без параметров URL, с `Cache-Control: no-cache`, вернули HTTP 200 и
`Cache-Control: private, no-store`. Заголовок `Age` отсутствовал. Клиент прочитал
HTML и JSON `graf-public-analytics-config` без исполнения JavaScript.

| Признак | Главная и скачивание |
| --- | --- |
| `automatic_configured`, `automatic_enabled`, `enabled` | `false` |
| `environment_allowed`, `consent_ui_enabled`, `yandex_metrica_id_present` | `true` |
| `external_counter_allowed`, `replay_allowed`, `webvisor_allowed` | `false` |
| `validation_mode`, `measurement_scope` | `disabled`, `all_public_pages_by_consent` |
| Идентификатор счётчика, `metrica.js`, `data-metrica-toggle`, поле `disabled_reason` | Отсутствуют |

16 ноября в задаче выпуска указаны автоматический режим, подключённый `metrica.js`
на тех же страницах и технический ответ провайдера HTTP 200. Приёмка кабинета и
Вебвизора оставалась открыта. [Обсуждение T121](https://github.com/yshishenya/graf/issues/8056).

В исходнике опубликованного `v2026.11.20.1` поле `automatic_configured`
передаёт значение `public_analytics_automatic_enabled`. На обеих страницах
рабочий HTML сообщил выключенное значение. Значение `enabled=false` отдельно
показывает закрытый общий допуск для этих ответов. Точная серверная причина,
момент изменения и живой коммит не установлены. Следующий шаг T121 — сверить
у действующего оператора ожидаемый режим и эффективный флаг, а при намерении
включать измерение пройти штатные проверки допуска и получения данных в кабинете.
[Построение публичной конфигурации](https://github.com/yshishenya/graf/blob/aae5fce2d1897d3cb1722afd7dc49c3183d0dda8/apps/server/src/twobrain_rec_server/public/analytics.py#L478-L552).

Отдельно `/api/v1/product-analytics/catalog` вернул HTTP 200 с `enabled=false`,
`provider_mode=disabled`, `validation_mode=disabled`, `verdict=blocked`,
`product_rollout_allowed=false` и `campaign_launch_allowed=false`. Допустимые
визиты, регистрации и оплаты на основании этой проверки остаются неизвестными.
T0 не назначен. Запросов к Яндексу и изменений рабочих настроек в проверке не было.

## Перенаправления G023

| HTTPS-адрес | Код | `Location` |
| --- | --- | --- |
| `/guides/` | 307 | `http://rec.2brain.pro/guides` |
| `/transcription/` | 307 | `http://rec.2brain.pro/transcription` |
| `/download/` | 307 | `http://rec.2brain.pro/download` |

Перенаправления не следовали. Адрес рабочего прокси для этих запросов остаётся
неподтверждённым. Исправление должно пройти проверенный инфраструктурный путь.
[Изолированная проверка от 10 ноября](measurement-baseline-2026-10-21.md#перенаправления-g023--10-ноября).

## Агрегат T123

В открытой #8114 описаны два закрытых чтения за 90 и 365 дней, независимая
сверка SQL и локальные проверки. Доступной версии кода отчёта и принятого
агрегата за нужную неделю у текущей задачи нет. Исключение учебных записей
само по себе не подтверждает, что оставшиеся аккаунты пришли извне. Действует
ранее отправленный запрос штатному оператору.
[Комментарий #8114](https://github.com/yshishenya/graf/issues/8114#issuecomment-6929750290).
