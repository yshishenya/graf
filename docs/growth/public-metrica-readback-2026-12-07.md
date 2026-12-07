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
показывает закрытый общий допуск для этих ответов.
[Построение публичной конфигурации](https://github.com/yshishenya/graf/blob/aae5fce2d1897d3cb1722afd7dc49c3183d0dda8/apps/server/src/twobrain_rec_server/public/analytics.py#L478-L552).

При сверке истории выпуска установлена причина. 20 ноября по решению владельца
публичная аналитика была выключена. В отчёте выпуска зафиксированы три выключенных
флага, перезапуск API и чтение рабочей страницы без счётчика и Вебвизора.
Запись вошла в `master` через PR #8145 20 ноября в 02:32 UTC. Декабрьский HTML
согласуется с этой записью. Точную минуту изменения и текущий коммит на сервере
это чтение не устанавливает. T121/#8056 открыт. Условие для его рабочей приёмки —
отдельное решение владельца о включении и затем подтверждение поступления данных.
Исторический кабинет можно читать штатно при доступе.
[Журнал выпуска](https://github.com/yshishenya/graf/blob/359f12cc9062c4298c5e31e4ab175b27a290d318/specs/297-launch-capture-retention/validation.md#L99-L122) ·
[Слияние #8145](https://github.com/yshishenya/graf/pull/8145).

Отдельно `/api/v1/product-analytics/catalog` вернул HTTP 200 с `enabled=false`,
`provider_mode=disabled`, `validation_mode=disabled`, `verdict=blocked`,
`product_rollout_allowed=false` и `campaign_launch_allowed=false`. Допустимые
визиты, регистрации и оплаты на основании этой проверки остаются неизвестными.
T0 не назначен. Запросов к Яндексу и изменений рабочих настроек в проверке не было.

Договор F273 предусматривает отдельный локальный учёт продуктовых вех в режиме
`local_only` с выключенной отправкой внешним получателям. Его приёмка остаётся
за T113 и связанными проверками. Для визитов нужен отдельно принятый источник
и проверенная единица счёта. Обезличенные HTTP-сигналы, собранные ранее, пока
не дают числа допустимых визитов. Порядок кампании сохраняется.
[Договор локального измерения](../../specs/273-paid-traffic-analytics/contracts/activation-milestones.md#режим-и-договор-настроек).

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
