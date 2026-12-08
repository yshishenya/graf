# Сверка новых аккаунтов за 2–8 ноября 2026 UTC

`public_signup_completed` охватывает только форму регистрации по коду. В
`v2026.11.10.4` карточка «Активные пользователи» в `/admin/metrics` тоже не
подходит: это текущие активные участники одной корпоративной рабочей области;
даты фильтруют дневные показатели использования, а не дату создания аккаунта.

Ниже разовый запрос для штатной роли с полной видимостью обеих таблиц.
Он не запрашивает имена, адреса, идентификаторы или строки пользователей.
Перед исполнением оператор подтверждает рабочую БД и область видимости роли.
`excluded_ids` и `external_ids` — UUID-массивы из разрешённой операторской
классификации, которую не нужно прикладывать к отчёту. Если такой классификации
нет, оставить оба пустыми: новые аккаунты будут в группе с неизвестным
статусом, даже если для них есть метка кампании. Реальные списки подставляются
только через разрешённый закрытый сеанс оператора, где параметры не попадут
в командную строку или журналы клиента и сервера. Если такой путь не
подтверждён, исполнить без списков и сохранить статус как неизвестный.

Запрос объединяет известные слияния и относит аккаунт к дате самой ранней
записи в его цепочке. Исключение любой записи цепочки имеет приоритет над
подтверждением внешнего статуса. Источник признаётся связанным, только если
на оставшемся аккаунте к концу периода записан непустой `source` с признаком
`linked`; слабая, отсутствующая или слишком поздняя запись остаётся неизвестной.
Это сверка по сохранившимся записям и известным слияниям: она не восстанавливает
стёртые записи и не объединяет аккаунты по предполагаемому общему владельцу.

```sql
\set ON_ERROR_STOP on
\if :{?excluded_ids}
\else
    \set excluded_ids '{}'
\endif
\if :{?external_ids}
\else
    \set external_ids '{}'
\endif

BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL row_security = on;
SET LOCAL statement_timeout = '15s';
SET LOCAL lock_timeout = '2s';
SELECT has_table_privilege('public.user_identities', 'SELECT')
   AND has_table_privilege('public.client_acquisition_attributes', 'SELECT')
   AND NOT row_security_active('public.user_identities')
   AND NOT row_security_active('public.client_acquisition_attributes') AS full_read
\gset
\if :full_read
WITH RECURSIVE lineage(account_id, member_id, created_at) AS (
    SELECT id, id, created_at
    FROM public.user_identities
    WHERE merged_into_user_id IS NULL
      AND created_at >= TIMESTAMPTZ '2026-11-02 00:00:00+00'
    UNION ALL
    SELECT l.account_id, u.id, u.created_at
    FROM lineage l
    JOIN public.user_identities u ON u.merged_into_user_id = l.member_id
), cohort AS (
    SELECT account_id,
           CASE
               WHEN bool_or(member_id = ANY (:'excluded_ids'::uuid[])) THEN 'excluded'
               WHEN bool_or(member_id = ANY (:'external_ids'::uuid[])) THEN 'external_verified'
               ELSE 'status_unknown'
           END AS account_class
    FROM lineage
    GROUP BY account_id
    HAVING min(created_at) >= TIMESTAMPTZ '2026-11-02 00:00:00+00'
       AND min(created_at) <  TIMESTAMPTZ '2026-11-09 00:00:00+00'
)
SELECT account_class, count(c.account_id) AS accounts,
       count(a.account_id) AS source_linked,
       count(c.account_id) - count(a.account_id) AS source_unknown
FROM (VALUES ('excluded'), ('external_verified'), ('status_unknown')) AS classes(account_class)
LEFT JOIN cohort c USING (account_class)
LEFT JOIN public.client_acquisition_attributes a ON a.account_id = c.account_id
   AND a.attribution_confidence = 'linked'
   AND nullif(btrim(a.source), '') IS NOT NULL
   AND a.captured_at < TIMESTAMPTZ '2026-11-09 00:00:00+00'
GROUP BY account_class
ORDER BY account_class;
\else
    \echo unavailable: role does not have full table visibility
\endif
ROLLBACK;
```

При `unavailable`, ошибке или неполном периоде числа в отчёт
не переносятся. При успешной сверке `external_verified` — подтверждённая
часть; ненулевая `status_unknown` оставляет итоговое число внешних регистраций
неизвестным. Метка источника сама по себе не делает аккаунт внешним.

Проверено на временной PostgreSQL 14.13 с учебными строками и ограниченной
ролью: границы окна одинаковы при UTC и Europe/Istanbul, слияния по обе
стороны границы не искажают когорту, исключение имеет приоритет, пустая
когорта даёт нули, ограничение видимости или отсутствие `SELECT` даёт
`unavailable` без чисел. На рабочей БД запрос не исполнялся.

## Сверка регистраций с источниками M01

Для недельной цели нужны три подтверждённых новых внешних аккаунта с
источниками из того же семидневного окна, в котором принят M01. Число
`source_linked` выше показывает наличие записи атрибуции. Сервер может сохранить
такую запись при более позднем входе. Даже `linked` и `captured_at` внутри
окна сами по себе не подтверждают, что источник был связан с первым созданием
аккаунта. `yclid` указывает на платный переход, даже если метки кампании пусты.

Сервер уже различает создание и вход в обработчиках авторизации. В email-пути
`EmailLoginCompletion.registered` есть до фиксации транзакции, но запись
атрибуции вызывается и при обычном входе. В обработчике OAuth запись атрибуции
вызывается до фиксации транзакции при `profile.registered`. Этот признак в
общей таблице атрибуции не сохраняется. Это места для проверки источника
подтверждения, если разрешённая операторская сверка его не предоставит.
[Email](https://github.com/yshishenya/graf/blob/9886e5e402acfb64d7231c1a684e8dfb9250c209/apps/server/src/twobrain_rec_server/cabinet/web_routes/auth.py#L1264-L1320) ·
[OAuth](https://github.com/yshishenya/graf/blob/9886e5e402acfb64d7231c1a684e8dfb9250c209/apps/server/src/twobrain_rec_server/api/auth.py#L1573-L1589).

Ниже правило подсчёта для двух подготовленных наборов, проверенное на учебной
базе. Это имена входов проверки, а не таблицы рабочего приложения.

- `registration_cohort` содержит по одной строке на итоговый аккаунт после
  объединения известных слияний. `first_created_at` — самая ранняя дата
  создания в цепочке. Класс `excluded` имеет приоритет, `external_verified`
  требует независимого подтверждения. Остальные получают `status_unknown`.
  `binding_at_creation` подтверждает источник именно при первом создании в
  цепочке, независимо от способа регистрации. При отсутствии доказательства
  или конфликте этот признак остаётся неизвестным. `paid_click` отражает
  доказательство платного перехода, включая `yclid`, без самого идентификатора.
- `accepted_m01_signatures` содержит только метки, для которых в этом же окне
  подтверждены допустимые внешние визиты. Для размеченной ссылки сверяются
  источник, канал, кампания и вариант ссылки, если он использован. Метки
  приводятся к формату хранения до сверки. `NULL` в `content` означает
  подтверждённое отсутствие варианта. Неполное или противоречивое чтение
  меток не даёт подтверждения привязки. Совпадение одного имени источника или
  технический переход по той же ссылке недостаточны.

```sql
WITH classified AS (
    SELECT CASE
               WHEN r.account_class = 'excluded' THEN 'excluded'
               WHEN r.account_class IS DISTINCT FROM 'external_verified' THEN 'status_unknown'
               WHEN r.binding_at_creation IS NOT TRUE THEN 'source_unknown'
               WHEN r.paid_click IS TRUE THEN 'known_other'
               WHEN r.paid_click IS NULL
                 OR nullif(btrim(r.source), '') IS NULL
                 OR nullif(btrim(r.medium), '') IS NULL
                 OR nullif(btrim(r.campaign), '') IS NULL THEN 'source_unknown'
               WHEN EXISTS (
                   SELECT 1
                   FROM accepted_m01_signatures m
                   WHERE (m.source, m.medium, m.campaign, m.content)
                         IS NOT DISTINCT FROM (r.source, r.medium, r.campaign, r.content)
               ) THEN 'matched_m01'
               ELSE 'known_other'
           END AS outcome
    FROM registration_cohort r
    WHERE r.first_created_at >= :'window_start'::timestamptz
      AND r.first_created_at <  :'window_end'::timestamptz
      AND r.first_created_at >  :'accepted_t0'::timestamptz
)
SELECT count(*) FILTER (WHERE outcome = 'matched_m01') AS matched_m01,
       count(*) FILTER (WHERE outcome = 'known_other') AS known_other,
       count(*) FILTER (WHERE outcome = 'source_unknown') AS source_unknown,
       count(*) FILTER (WHERE outcome = 'status_unknown') AS status_unknown,
       count(*) FILTER (WHERE outcome = 'excluded') AS excluded
FROM classified
HAVING EXISTS (SELECT 1 FROM accepted_m01_signatures);
```

На входе фиксируют одно окно с явным часовым поясом и принятый T0. Даты
указывают со смещением или `Z`. При ошибке доступа, отсутствии принятого
набора M01 или неподтверждённой дедупликации вывод для цели — «неизвестно».
Пустой набор M01 не возвращает строку. `known_other` означает доказанный
платный переход или источник вне принятого набора. Для источников без меток
нужно отдельно подтвердить способ сопоставления, иначе они остаются в
`source_unknown`. Пропуск статуса учитывается отдельно. Три доказанные
записи достаточны для абсолютного порога M02, если принят M01. При меньшем
числе и неполном охвате итог неизвестен. Строки аккаунтов и значения меток
отдельных регистраций в отчёт не включаются.

### Учебная проверка 7 декабря 2026

На изолированной PostgreSQL 17.12 прошли 12 примеров. Три допустимые
регистрации дали `matched_m01=3`. Подмена канала, кампании или варианта ссылки
при том же источнике, платный переход и источник с одними техническими
визитами не увеличили этот счётчик. Поздняя привязка, неполные метки,
неподтверждённый статус и исключённый аккаунт разнесены по своим категориям.
Проверены старый аккаунт, границы T0 и окна, часовой пояс сеанса,
объединённая когорта и дубли сигнатур. Пустой набор M01 и отказ в `SELECT`
не вернули чисел. Временная база удалена. SQL проверенного блока имеет
SHA-256 `6c066ab0e44a7e092fd3020dda8d4cea3d30008fbad1831c17ba2dd322e8d8c5`.

На рабочей базе правило не исполнялось. Для приёмки нужны подтверждённые M01
и T0, полный разрешённый агрегат аккаунтов и доказательства источника при
первом создании. Отдельное число реальных регистраций из источников M01
пока неизвестно.

### Можно ли подтвердить первое создание по журналу авторизации

На исходнике `998c0b0f90cd56e36aa787b789196d182a0b41ea` проверены три случая
через штатные маршруты и сохранённые строки учебной PostgreSQL:

| Путь | Что записано при первом создании и повторном входе |
| --- | --- |
| Форма регистрации по email | У обоих действий `email_auth_completed`, `success`, `flow=registration`. Если запись атрибуции при создании не состоялась, повторное прохождение формы сохраняет `linked` к существующему аккаунту. |
| Обычная форма входа по email | У обоих действий `email_auth_completed`, `success`, `flow=share_invitation` в проверенном маршруте. После пропуска первой записи повторный вход также может сохранить `linked`. |
| Вход через Яндекс | У создания и повторного входа `provider_callback_success` и одинаковый набор полей метаданных без признака создания. Метка кампании в опыте сохранена при создании и осталась единственной. |

В обоих email-сценариях первый пропуск записи был задан в проверке. Повтор
не создавал новый аккаунт. Прошли 3 проверки, временная база удалена.
Журнал применим для подтверждения успешной авторизации. Ни тип события,
ни `flow`, ни соединение этих полей с `linked` не дают `binding_at_creation`
для M02. Совпадение по времени тоже не принимается согласно FR-017.
[Журнал email](https://github.com/yshishenya/graf/blob/998c0b0f90cd56e36aa787b789196d182a0b41ea/apps/server/src/twobrain_rec_server/cabinet/web_routes/auth_email_flow.py#L568-L584) ·
[Журнал OAuth](https://github.com/yshishenya/graf/blob/998c0b0f90cd56e36aa787b789196d182a0b41ea/apps/server/src/twobrain_rec_server/auth/callbacks.py#L759-L790).

Если авторитетного сохранённого доказательства уже нет, для будущих
регистраций можно передать серверный `registered` при первой записи
атрибуции в той же транзакции. При записи сохраняются действующие правила об
основании обработки, отказе, сроке хранения и удалении атрибуции. Старая строка
без признака остаётся неизвестной. Поздний вход продолжает обслуживать
привязку при подключении приложения и не получает признак создания. Сбой
измерения не блокирует авторизацию. При слиянии принимается доказательство
первого создания в цепочке. Это проверяемый вариант изменения учета,
рабочие журналы и код авторизации в ходе проверки не менялись.

### Где брать блокировки для T124

8 декабря на серверных файлах выпуска
`edd9a8e6a12cc5014969d67d21b19effbb5beddd` пройдены форма регистрации по
email, обычный вход по email с созданием аккаунта и обратный вызов Яндекс ID
с учебным ответом провайдера. Во всех трёх маршрутах при входе в
`capture_client_acquisition_attribute` строка нового аккаунта уже видна в
транзакции авторизации. Отдельное соединение увидело аккаунт и его сессию
после штатной фиксации ответа. Значит, этот вызов подходит для сохранения
признака создания. Захват блокировок T113 для такого признака должен
стоять раньше создания аккаунта, чтобы соблюсти порядок файловая SH →
PostgreSQL SH → запись аккаунта. Файловая SH должна оставаться у владельца
до завершения очистки той же сессии.

Ещё два сценария прошли на форме регистрации. Учебная проверка допуска
перед обычной записью атрибуции получила `activation_lock_busy` при
удержании файловой EX, а при занятой PostgreSQL EX неблокирующий запрос SH
отказал. В обоих случаях исходный обработчик вернул 303 с сессионной cookie.
Отдельное соединение подтвердило сохранение аккаунта и одной сессии.
Проверялся отказ на проверке допуска к записи нового признака. Подключение
раннего захвата и постоянного признака к рабочим маршрутам ещё открыто.

Файловая проверка использовала точный модуль из
`c323c34873c4cf34e548015454b02acb3994c554` на учебном записываемом каталоге.
Прогон завершился с **5 успешными проверками**, временная PostgreSQL
удалена. Предупреждение pytest относится к повторному импорту оснастки.
Граница монтирования и рабочий допуск T113 в этом опыте не проверялись.

| Материал в закрытом каталоге `/private/tmp/graf-t124-auth-boundary.3uCpv4` | SHA-256 |
| --- | --- |
| `activation_fence_exact.py` | `142fcacf6f5a43c9fc2358b197245e7ef312ed57b0c3dd4dd2ad1f6da17e902b` |
| `test_registration_boundary.py` | `34f2ebd83318bf9c6dce082e132bda2640912e850885e90c2a8471f2ea139e9d` |
| `profile.log` | `9a73acfc3c0ddb84d16fb6868c922138e6bbcd2a02820f92d73c459ddb59efc9` |
