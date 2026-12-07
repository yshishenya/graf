# План органического продвижения ГРАФ

Обновлён: **7 декабря 2026**. Сайт: <https://rec.2brain.pro>.
Исполнитель: агент текущей задачи; владелец принимает коммерческий результат и разрешает конкретные внешние публикации.
Период: **21.10.2026–19.01.2027**, контрольные точки на 7/14/28/56/90 дней.
Бюджет: **0 ₽ на рекламу, инструменты и размещения**. Аудитория: русскоязычные руководители и специалисты в России.

Это основной план исполнения. `[x]` означает проверенное выполнение указанного действия, а не завершение всего направления. Неполное действие остаётся `[ ]`; рядом пишутся состояние, препятствие и следующий шаг. Дата ожидания не считается выполнением. Подготовка, проверка, коммит, PR, слияние, выпуск, индексирование, трафик и продажа — отдельные результаты.

## Возобновление 7 декабря

Владелец возобновил цель. `get_goal` подтвердил `active`. Получены оба
независимых заключения по сценарию потери подтверждения `COMMIT`, и один
локальный опыт с PostgreSQL прошёл. Пока ответ базы был задержан, отдельное
соединение увидело обе сохранённые строки. Первый запрос полностью вернул
`unavailable`, неисправное соединение освободилось, следующий запрос вернул
`accepted` и подтвердил неизменность обеих строк.
[Результат T112 и контрольные суммы](https://github.com/yshishenya/graf/blob/8a0e949d0f30482b7108f0a0c07f23f0106ccaa3/specs/273-paid-traffic-analytics/validation/t112-native-fault-validation-20261207.md).

GitHub показывает опубликованный `v2026.11.20.1` на
`aae5fce2d1897d3cb1722afd7dc49c3183d0dda8`. Штатная проверка
`release-full` этого коммита прошла. PR #8057 и черновик #8011 открыты.
[Выпуск](https://github.com/yshishenya/graf/releases/tag/v2026.11.20.1) ·
[Проверка выпуска](https://github.com/yshishenya/graf/actions/runs/44654169494).

Рабочее измерение, T0 и публикации Product Radar остаются открытыми.
Для чтения исходной недели 9–15 ноября открылась страница входа Яндекса.
Отчёт Метрики и полный подтверждённый агрегат регистраций пока отсутствуют.
Неизвестные численные значения сохраняются.

### Рабочая Метрика и G023 — 7 декабря

- [x] Сверить чистые адреса `/` и `/download` с ноябрьской приёмкой. 7 декабря
  обе страницы отдали `automatic_configured=false`, `automatic_enabled=false`,
  `enabled=false`, `external_counter_allowed=false`. Скрипт `metrica.js`
  и идентификатор счётчика браузеру не переданы. Продуктовый каталог
  отдельно показал выключенный сбор и закрытый допуск к кампании.
- [x] Установить причину состояния публичной Метрики. 20 ноября владелец
  решил выключить публичную аналитику. Документ выпуска #8145 фиксирует
  выключенные флаги и проверку сайта без счётчика и Вебвизора. Декабрьское
  наблюдение с этим согласуется. [Запись и наблюдение](public-metrica-readback-2026-12-07.md).
- [ ] T121/#8056. Исторический кабинет читать при наличии доступа. Рабочая
  приёмка Метрики возможна после отдельного решения владельца о включении.
  Продолжать согласованный локальный учёт продуктовых вех через T113 с
  выключенными получателями. Допустимую единицу счёта визитов подтвердить
  отдельно. До приёмки измерения T0 и публикации остаются открытыми.
- [x] Проверить G023 после нового опубликованного выпуска. Три варианта со
  слешем по-прежнему отдают 307 на HTTP. Исправление и его приёмка открыты.
- [ ] Для T123 получить воспроизводимый результат по точному окну. В #8114
  описаны закрытые чтения за 90 и 365 дней. Подтверждённых чисел за нужную
  неделю и сопоставления с новыми внешними аккаунтами здесь нет.

## История — препятствие 17 ноября

`update_goal` вернул **blocked** после трёх последовательных продолжений
без нового принятого результата после подготовки `9399cb73d`/плана `a45a738e3`.
Это новый аудит данного продолжения; прежние счёты ноября не переносились.
Цель роста не достигнута. Сохранение этого статуса не считается продвижением.

- Обязательные окончательные независимые заключения по selfcheck `32ce8387…`
  и команде запуска `60af34b1…` отсутствуют. Новое поручение существующему
  проверяющему не имеет подтверждённой доставки; живого задания ожидания нет.
  Запрос подготовлен, файлы прежние. Ошибочные вызовы wait без действительного
  cell ID не являлись поручением, проверкой агента или среды; их не повторять.
  Причина отсутствия заключений и состояние проверяющего не диагностированы.
- Новый fault collection/native не выполнялся. Не запускать его без отдельных
  допусков и не повторять normal. Настоящий `_result_period_context` остаётся
  `yield None`; T112/T113/restore/readiness/T0 открыты.
- Нового отчёта по соседним маршрутам T098 и полного агрегата регистраций нет;
  ранее отправленные запросы не дублируются. Почта ГРАФ — Postal, перехода на
  Stalwart нет. Рабочие службы, DNS/nginx и настройки аналитики не менялись.
- Завершённая неделя Метрики 9–15 ноября остаётся непрочитанной. В доступном
  Node-контексте `cua` не определён; это не диагноз кабинета, сайта или Mac.
  Чтение авторизованного интерфейса не обходится через shell/Playwright/API.
- SEO/GEO уже выпущено и принято отдельно. Пакет Product Radar разрешён после
  принятого измерения и T0; условия не выполнены. Других публикаций не поручено.
  Недоступные визиты/регистрации/продажи не заменяются нулями.

Действительный вход для продолжения: восстановленный разрешённый способ
передать существующему проверяющему конкретное поручение и получить FINAL,
либо восстановленное чтение необходимого авторизованного интерфейса/новый
операторский отчёт. Допусков владельца повторно не запрашивать. Таймер сам
по себе не возобновляет цель, не начинает новый аудит и не оправдывает повторы.
Расписание 09:00 Europe/Istanbul сохраняется без дубля. Полоса записи — docs-only;
код, тесты, выпуск и коммерческие критерии этой записью не закрываются.

## SEO/GEO — 11 ноября: без изменения контента и вёрстки

- [x] По новому поручению проверить все 17 адресов карты: 200, совпадающий
  canonical, уникальные title/description, достижимость от главной; исходный
  HTML доступен, robots разрешает обход. Это технические запросы, не трафик.
- [x] На отдельной ветке от `04f175c526caa8f6b5ee2ca5dfa75f51f0dc122b`
  добавить WebSite главной и Article/BreadcrumbList двум руководствам.
  Три шаблона после удаления новых блоков побайтово равны основе;
  39 профильных проверок и независимое ревью P1/P2=0 прошли.
  [PR #8017](https://github.com/yshishenya/graf/pull/8017), исходник
  `4b6f6894d0c5251e122f2f725d7531ed4ae50d81`.
- [x] Принять исходные и окончательные GitHub-проверки точного SHA общим
  валидатором; замечаний и открытых веток ревью нет. PR #8017 штатно слит
  11.11 в 12:14 UTC: `5167106677299805aa515e7fc2c3ee16a582804a`.
  Parent равен проверенной основе, tree совпадает с исходником PR.
- [x] Принять штатную публикацию и чтение рабочего HTML: 15.11 подтверждены
  WebSite главной и Article/BreadcrumbList обоих руководств. Выпуск
  `v2026.11.12.4` / `c8c2c149f9d07829df187f22b1e8faa7627d349a`
  включает merge #8017; его `release-full` завершился успешно на том же SHA.
  [Рабочая приёмка и ограничения](seo-geo-release-readback-2026-11-15.md).
- [ ] G023: устранить подтверждённый 307 HTTPS→HTTP у `/guides/`,
  `/transcription/`, `/download/` через допустимый инфраструктурный путь.
  Основные адреса карты открываются напрямую; nginx/ворота не менялись.
- [x] Подготовить порядок бесплатных опытов и подпись к готовому видео;
  Product Radar сохраняет прежнее разрешение и условия, новые публикации
  не отправлены. [Отчёт и заготовка](https://github.com/yshishenya/graf/blob/4b6f6894d0c5251e122f2f725d7531ed4ae50d81/docs/growth/seo-geo-2026-11-11.md).

### Возобновление 15 ноября

Владелец возобновил цель; `get_goal` вернул `active`. Прежний счёт проходов
без результата не переносится. Предыдущий проход по таймеру не дал
продвижения и не был проверенным ожиданием. Текущий проход дал новое
доказательство рабочей публикации SEO/GEO; цель роста остаётся открытой.

- [x] Проверить новый выпуск и принять рабочую публикацию разметки трёх страниц.
- [x] После нового выпуска проверить G023: все три варианта со слешем по-прежнему
  дают 307 на HTTP. Пункт остаётся открытым; переходы на HTTP не выполнялись.
- [x] Прочитать актуальный публичный каталог аналитики: `enabled=false`,
  `validation_mode=disabled`, `provider_mode=disabled`, допуск `blocked`.
  Сервис отвечает `ok` / `ready`; это не приёмка измерения.
- [ ] Снять реальные препятствия T098/T113 и принять измерение, затем назначить
  один T0 и выполнить уже разрешённый пакет Product Radar. Состояние почты,
  операторский агрегат регистраций и восстановление в этом проходе не получены;
  прежние запросы владельцу не дублировались.


### Уточнение владельца и параллельная аналитика — 16 ноября

Владелец выбрал «Продолжать аналитику параллельно» и уточнил:
«Stalwart мы не ставили. у нас другой почтовый сервис же». Для ГРАФ
последняя подтверждённая интеграция — **Postal**. Текущие исходники также
содержат `TWOBRAIN_POSTAL_API_URL`, сеть `postal-network` и пример
`http://postal-web:5000` в `infra/env/rec.production.env.example`.
Это сверка кода и прежнего наблюдения, не свежее чтение рабочей конфигурации.
Нового отчёта оператора нет; повторный запрос о Stalwart не нужен.

Исторические наблюдения контейнера и почтовых маршрутов сохраняются как
факты общего сервера. Они не доказывают выбор Stalwart почтовым сервисом
ГРАФ и не означают согласованную миграцию с Postal. Маршруты не удалять
на основании этого уточнения. T098 — задача общего входа сервера: передать
реальный адрес клиента, исключить подмену заголовков и сохранить соседние
направления. Она остаётся открытой, но не запрещает независимую разработку.

- [x] Уточнить порядок: код и изолированные проверки аналитики идут
  параллельно; рабочее включение остаётся за отдельными воротами T098/T113.
- [x] Проследить точки завершения регистрации в исходнике
  `e44aae0a3c174249b72db77894ff761e67e2d962`: email-вход создаёт аккаунт
  без записи `public_signup_completed`; OAuth имеет `profile.registered`
  до окончательного commit, но не записывает этот шаг после commit.
  Явная форма регистрации уже считает этот шаг. В исходном исследовании
  рабочих регистраций, писем и изменений кода не было; реализация ниже.
- [x] В отдельной рабочей копии подготовить и локально проверить исправление
  охвата FR-020/T078. Только успешно сохранённый новый аккаунт через email-вход,
  явную регистрацию или OAuth добавляет completed. Existing/replay/link/error/
  rollback не добавляют шаг; отказ аналитики сохраняет успешный вход.
  Требования/checklist12 из12/analyze пройдены до кода; RED3 → GREEN139 на
  изолированном PostgreSQL17, Ruff, общая проверка правил и независимое ревью
  P1/P2=0 приняты. Временный контейнер удалён runner. Сбор не включался.
  [PR #8057](https://github.com/yshishenya/graf/pull/8057), исходник
  `98fd43f7599a8512f799fa712bb1de42d20f4349`, отдельная ветка
  `codex/f273-analytics-followup-20261115` от `e44aae0a3`.
  [Отчёт и пределы](https://github.com/yshishenya/graf/blob/98fd43f7599a8512f799fa712bb1de42d20f4349/specs/273-paid-traffic-analytics/validation/t078-signup-completed-validation-20261116.md).
- [ ] Принять обязательные GitHub checks точного SHA/base и merge PR #8057.
  Первый ноябрьский `governance-fast` обнаружил истёкшее исключение T098.
  23 ноября новый `governance-fast` прошёл для `53bd7bcb8` на основе `f5d37f891`.
  К 7 декабря эта основа устарела. Ветка обновлена обычным push до
  `74ae1ce33ea8ef6ccdc6819eae0f5fedfba989a0` на основе
  `edd9a8e6a12cc5014969d67d21b19effbb5beddd`. Все 13 файлов изменения и сам
  патч T078 совпали с прежней версией. Проверки описания, Legacy Impact и
  `git diff --check` прошли локально. GitHub подтвердил обновлённые SHA,
  основу и описание. Независимое ревью подтвердило прежний патч с P1/P2=0
  и прежний список требований 12/12. Полный двоичный diff имеет SHA-256
  `f8fe9840b82726b51bd2f5ff3d7503b1dc23ade7a95c4ec07b1aa6fd0b9e8d8e`.
  Исходные [governance-fast](https://github.com/yshishenya/graf/actions/runs/47862617800),
  [macos-pr](https://github.com/yshishenya/graf/actions/runs/47862617476) и
  [проверка Windows](https://github.com/yshishenya/graf/actions/runs/47862617738)
  завершились успешно. Оба запуска `pr-metadata` получили `STARTUP_FAILURE`.
  В аннотации GitHub указал политику, блокирующую `pull_request_target` в
  публичных репозиториях. Защита `master` по-прежнему требует проверку
  `pr-metadata`. Владелец должен подтвердить узкое разрешение для одного
  файла `.github/workflows/pr-metadata.yml` перед изменением политики.
  Чтение API 7 декабря вернуло 0 собственных правил Actions. Официальная схема
  API допускает выбор точного пути файла. Запрос разрешения уже отправлен.
  [Аннотация GitHub](https://github.com/yshishenya/graf/actions/runs/47862709232) ·
  [Документация политики](https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target#default-policy-for-pull_request_target).
  T078 и [#8054](https://github.com/yshishenya/graf/issues/8054) остаются
  открыты до приёмки текущих проверок и слияния. Рабочий сбор и исключение
  T098 этим обновлением не менялись.
- [ ] Отдельно подтвердить полный агрегат новых внешних аккаунтов через
  уже запрошенный разрешённый источник. Счётчик шагов не является полным
  реестром клиентов; внутренние и неизвестные аккаунты не считать внешними.
- [ ] T099/R11: сначала согласовать общую единицу и охват. Обезличенный
  знаменатель считает HTTP-запросы, поэтому браузерные события нельзя
  делить на него и называть результат долей посетителей. Исправление
  регистраций не закрывает T099, T112/T113, рабочее измерение или T0.

### T112 — проект достоверного показа результата, 16 ноября

- [x] Получить независимый предварительный разбор: семь пробелов D1–D7
  требуют конкретного проекта до кода. Граница T113 сохранена; полная рабочая
  приёмка не запрещает изолированную разработку выключенного триггера.
- [x] Подготовить проект нового ingest/audit/source после неизменного начала
  периода, показа конкретного непустого блока browser/native, повторной
  проверки владельца/версии/удаления и атомарной пары result/value.
  Capture и статус нового внешнего клиента не выводятся из одной загрузки.
  Матрица содержит25 причинных случаев; команды тестов пока не исполнялись.
  Срез сохранён/pushed отдельно: `71ae570ef8c73f2864e475495fd9c0c59911d25e`,
  `codex/f273-result-visibility-20261116` от `e44aae0a3`.
  [Проект и границы](https://github.com/yshishenya/graf/blob/71ae570ef8c73f2864e475495fd9c0c59911d25e/specs/273-paid-traffic-analytics/validation/t112-design-draft-20261116.md).
- [x] Проверить связи GitHub: T112 явно входит в открытую #7698; T113 имеет
  отдельную #7804. Новые issues, комментарии и закрытия не создавались.
- [x] Получить новое независимое ревью проекта: D1–D7 и все четыре checklist
  приняты,124 подтверждённых вопроса/0 открытых, P1/P2=0. Scoped analyze
  FR-021/025/SC-006 не выявил critical/high; явный владелец T112 — открытая
  #7698, дубль не создан. Это новый PASS требований, не старый PASS117/0.
- [x] Начать реализацию с исправления свойства локальной записи: builder
  требует явный bool/None, сохраняет false/true и опускает неизвестное поле,
  неверный тип отвергает. RED12 → GREEN50, Ruff/diff/fragment PASS. Ранее
  производственных callers не было; это ещё не реальный триггер просмотра.
  Сохранено/pushed `503805cb6` в отдельной ветке T112.
  [Проверка требований](https://github.com/yshishenya/graf/blob/503805cb6/specs/273-paid-traffic-analytics/validation/t112-requirements-review-20261116.md),
  [analyze/mapping](https://github.com/yshishenya/graf/blob/503805cb6/specs/273-paid-traffic-analytics/validation/t112-analyze-20261116.md),
  [первый шаг кода и остаток](https://github.com/yshishenya/graf/blob/503805cb6/specs/273-paid-traffic-analytics/validation/t112-capture-property-20261116.md).
- [x] Получить независимое ревью первого изменения кода на `503805cb6`:
  P1/P2=0, обязательное явное свойство capture и прежние защитные отказы
  сохранены. Хеши кода и теста совпали с проверенными; неизменные тесты
  повторно не запускались. Отчёт сохранён/pushed отдельно в `f8c560c0e`.
  [Ревью и его границы](https://github.com/yshishenya/graf/blob/f8c560c0e8afc5c425b7767613519f33ab3e673c/specs/273-paid-traffic-analytics/validation/t112-capture-property-implementation-review-20261116.md).
- [x] Подготовить внутреннюю проверку полной ingest/audit/source цепочки и
  краткого HMAC proof с привязкой к owner/session/device/result/deletion/block.
  Используется существующий общий критерий готовности; нормальные NULL revision
  в audit не отвергают корректную upload session. Старый разговор при новом
  приёме допускается; capture и внешний статус не выдумываются. Новый
  поведенческий RED4 на неполной обработке устранён общим продуктовым правилом.
  Итог137 PASS/1 прежний warning/0 skips на изолированной PostgreSQL,
  Ruff/diff/fragment и независимое ревью P1/P2=0; runner удалил свой контейнер.
  Сохранено/pushed `f2e06822db8df2cd60de5c8a06e2d30f0603ec66` отдельно.
  [Проверки и остаток](https://github.com/yshishenya/graf/blob/f2e06822db8df2cd60de5c8a06e2d30f0603ec66/specs/273-paid-traffic-analytics/validation/t112-source-proof-20261116.md),
  [независимое ревью](https://github.com/yshishenya/graf/blob/f2e06822db8df2cd60de5c8a06e2d30f0603ec66/specs/273-paid-traffic-analytics/validation/t112-source-proof-review-20261116.md).
- [x] Связать подготовку подтверждения с общим выбором действительно
  отрисовываемого текста. Каждый turn/item/строка протокола получает свой
  кандидат; metadata/heading/placeholder/пустое тело исключаются без изменения
  исходного непустого текста. Binding использует собственные result/version/
  outcome: настоящий общий query сохранил закреплённые итогиv2 рядом с
  transcriptv3 и более новым незакреплённым выводом. Ledger не меняется.
  Итог280 PASS/1 прежний warning/0 skips на disposable PostgreSQL,24 из24
  HTML page/fragment browser/embedded побайтово равны исходным. Ruff/diff/
  fragment и независимое ревью P1/P2=0; runner удалил свой контейнер.
  Сохранено отдельно `09228887cfe66b1ee2b79f3cbfb4c0828cd24134`.
  [Проверки и оставшийся объём](https://github.com/yshishenya/graf/blob/09228887cfe66b1ee2b79f3cbfb4c0828cd24134/specs/273-paid-traffic-analytics/validation/t112-projection-20261116.md),
  [независимое ревью](https://github.com/yshishenya/graf/blob/09228887cfe66b1ee2b79f3cbfb4c0828cd24134/specs/273-paid-traffic-analytics/validation/t112-projection-review-20261116.md).
- [x] Провести необязательную карту подтверждений через оба detail renderer
  к конкретному непустому текстовому телу. Ключи совпадают с общей проекцией,
  включая несколько тем/частей протокола, next steps и разрывы индексов при
  whitespace. Атрибут экранируется; неизвестные ключи и пустые/недоступные тела
  его не получают. При отсутствии карты и с пустой картой прежний HTML сохранён.
  Итог156 PASS/1 прежний warning/0 skips, включая Chromium-регрессию; все24
  baseline HTML-хеша прежние, Ruff/diff/fragment PASS. Независимое ревью
  P1/P2=0, два точных хеша совпали. Новый код сохранён/pushed отдельно
  `13edb699c1cee3c9b40808b44d3d8d3b0ba01852`.
  [Проверки и оставшийся объём](https://github.com/yshishenya/graf/blob/13edb699c1cee3c9b40808b44d3d8d3b0ba01852/specs/273-paid-traffic-analytics/validation/t112-proof-attributes-20261116.md),
  [независимое ревью](https://github.com/yshishenya/graf/blob/13edb699c1cee3c9b40808b44d3d8d3b0ba01852/specs/273-paid-traffic-analytics/validation/t112-proof-attributes-review-20261116.md).
- [x] Реализовать и независимо проверить общий наблюдатель видимого тела и
  узкую проверку текущего окна macOS. Только непустой body с подтверждением,
  видимые предки/viewport/активный документ и два кадра; после асинхронного
  ответа заново проверяются root, node, proof, CSRF, путь/query и native nonce.
  Встроенный кабинет требует main-frame того же origin, canonical собственного
  detail, текущую сессию после reconciliation cookies и активное видимое окно.
  Старый клиент сохраняет просмотр без нового учёта. Нет timer retry, beacon,
  постоянного хранения или очереди после ухода; одно renewal за настоящий
  переход видимости. Рабочие callers ещё не выдают proof; серверный POST и
  admission этим шагом не подключены.
  Итог:158 серверных проверок PASS/1 прежний warning/0 skips, включая Chromium
  и WebKit;69 Swift/WK тестов PASS/0 failures. Независимое ревью P1/P2=0,
  семь точных хешей совпали, требования124/0 сохранены.12/24 HTML совпали
  буквально;12 страниц отличаются только cache-version cabinet.js,
  после нормализации этого URL24/24 равны исходным. Контент и вёрстка прежние.
  Код сохранён/pushed `d6299eafc8f1453d63df5fd90653f81fa7745e0f`, итоговый
  отчёт ревью — `a3ff5b8709dc5da61f4751c4eb3145eb84d9fc9e` в отдельной ветке.
  [Проверки и оставшийся объём](https://github.com/yshishenya/graf/blob/a3ff5b8709dc5da61f4751c4eb3145eb84d9fc9e/specs/273-paid-traffic-analytics/validation/t112-observer-native-20261116.md),
  [независимое ревью](https://github.com/yshishenya/graf/blob/a3ff5b8709dc5da61f4751c4eb3145eb84d9fc9e/specs/273-paid-traffic-analytics/validation/t112-observer-native-review-20261116.md).
- [x] Сохранить выбранную показанную проекцию при observer POST: browser
  переносит только summary_format/source_result_id, embedded — только
  summary_format как его действующий GET. Последнее значение, включая пустое,
  и кодирование сохранены; proof остаётся в JSON, остальные query/fragment
  исключены. Добавлены7 browser+3 embedded причинных случая на каждый движок.
  Итог16 PASS/1 прежний warning/0 skips,28.16s, Chromium/WebKit и detail
  контракты; node/diff/fragment/context PASS. Независимое ревью P1/P2=0,
  два кодовых хеша совпали, требования124/0 без изменения отметок.
  Сохранено/pushed отдельно `46c989b959856c836ab0c2fc5ef0aeb255992a07`,
  remote readback совпал; PR/CI/release нет. С этим же срезом сохранены
  серверный проект и его независимый preflight PASS; server-кода ещё нет.
  [Проверки и остаток](https://github.com/yshishenya/graf/blob/46c989b959856c836ab0c2fc5ef0aeb255992a07/specs/273-paid-traffic-analytics/validation/t112-selection-query-20261116.md),
  [независимое ревью](https://github.com/yshishenya/graf/blob/46c989b959856c836ab0c2fc5ef0aeb255992a07/specs/273-paid-traffic-analytics/validation/t112-view-selectors-review-20261116.md).
- [x] Сохранить общий владелец транзакции и атомарную пару первых result/value
  вех в существующем ingest. Прежний authenticated ingress использует ту же
  границу и SQL-примитив; новый внутренний вызов не подключён к HTTP.
  Настоящий источник периода остаётся закрытым, без даты или флага допуска.
  На изолированном PostgreSQL итог106 PASS/1 прежний warning/0 skips;
  ошибки второй вставки, отзыв перед commit, replay/concurrency, неизвестный
  commit, чужой binding, timeout/cancellation проверены. Независимое ревью
  P1=0/P2=0 относится только к этому подшагу, не к полному fresh verifier/T113.
  Сохранено/pushed отдельно `41fdf6c11475819993a3584aa869496034a391e2`,
  remote readback совпал; PR/merge/выпуска нет.
  [Проверки и границы](https://github.com/yshishenya/graf/blob/41fdf6c11475819993a3584aa869496034a391e2/specs/273-paid-traffic-analytics/validation/t112-account-pair-20261116.md),
  [независимое ревью](https://github.com/yshishenya/graf/blob/41fdf6c11475819993a3584aa869496034a391e2/specs/273-paid-traffic-analytics/validation/t112-account-pair-review-20261116.md).
- [x] В том же общем admission добавить свежие session/membership/device locks,
  штатный request tenant context и повторный общий review выбранного результата
  под Meeting FOR UPDATE. Срок сессии перепроверяется перед INSERT/commit;
  parent session lock защищает и появление новой device binding.
  RED на отозванной session → итог190 PASS/1 прежний warning/0 skips,
  включая реальный SQL-конфликт writers, истечение между вставками и
  положительный сценарий ограниченной роли с RLS. Это синтетическая роль,
  не доказательство прав рабочего login или всей межтенантной изоляции.
  Независимое ревью P1=0/P2=0 именно этого изолированного шага.
  Сохранено/pushed `9f37adc897217ea2416cf3ebeccb4373efbe1c70`, remote readback
  совпал; новый код не включён в рабочий сбор, PR/merge/выпуска нет.
  [Проверки и предел](https://github.com/yshishenya/graf/blob/9f37adc897217ea2416cf3ebeccb4373efbe1c70/specs/273-paid-traffic-analytics/validation/t112-fresh-access-20261116.md),
  [ревью](https://github.com/yshishenya/graf/blob/9f37adc897217ea2416cf3ebeccb4373efbe1c70/specs/273-paid-traffic-analytics/validation/t112-fresh-verifier-review-20261116.md).
- [x] В существующем внешнем `ProductAnalyticsIngressGuard` подготовить
  ограничение будущих двух POST, включая body, auth/CSRF, post-response
  продление сессии, выданное DB-соединение и отправку собственного ответа.
  Причинные RED: задержка настоящего renewal вышла за2s; SQL cancel оставлял
  close task; независимое H2 нашло отправку415/413/fallback вне общего срока.
  Исправления прошли67 PASS/1 прежний warning/0 skips, runner37s/EXIT0;
  изолированный PostgreSQL контейнер штатно удалён. Независимое повторное
  ревью P1=0/P2=0, общий124/0 checklist качества требований без изменений.
  Сохранено/pushed отдельно `7ece19e783ff844319f2ab88b8d3e796f318de5f`,
  remote readback совпал; рабочая копия чистая. Полоса high-risk-product.
  [Граница и доказательства](https://github.com/yshishenya/graf/blob/7ece19e783ff844319f2ab88b8d3e796f318de5f/specs/273-paid-traffic-analytics/validation/t112-http-boundary-design-20261116.md),
  [ревью](https://github.com/yshishenya/graf/blob/7ece19e783ff844319f2ab88b8d3e796f318de5f/specs/273-paid-traffic-analytics/validation/t112-http-boundary-review-20261116.md).
  Это узкая внешняя граница: DB handler синтетический и не пишет ledger.
  Connect/pre-ping/slow-close, полная очистка ресурсов и настоящий HTTP-приём
  ещё не приняты; PR/CI/merge/выпуска этого шага нет. T112/T113 не закрываются.
- [x] Принять отдельное расширение отмены до получения DB-соединения: код
  сохранён/pushed отдельно `5ed913c6292c143f7d8799b6902c5406f39097f7`,
  remote readback совпал. Публичные SessionEvents связывают корневую
  транзакцию с её task до connect/pre-ping; точный invalidate завершает
  только собственное соединение, после чего штатный checkin освобождает pool.
  Настоящий сетевой сбой auth/renewal, независимое наблюдение PostgreSQL,
  сохранение чужого соединения того же pool и один startup cancellation
  входят в85 PASS/1 прежний warning/0 skips, runner42s/EXIT0;
  изолированный контейнер штатно удалён. Полоса high-risk-product.
  Независимое ревью точного исходника дало P1=0/P2=0 в границах этого этапа;
  основной агент прочитал полный отчёт. Он сохранён/pushed отдельно
  `41ff49078c30d02d8c6c626018ae1a3c0584e68f`, remote readback совпал.
  Initialization,
  slow rollback/close и остальные исходы commit/cleanup ещё открыты.
  Передача уже начатой Session другой task также не принята.
  [Проверки и предел](https://github.com/yshishenya/graf/blob/41ff49078c30d02d8c6c626018ae1a3c0584e68f/specs/273-paid-traffic-analytics/validation/t112-precheckout-validation-20261116.md),
  [независимое ревью](https://github.com/yshishenya/graf/blob/41ff49078c30d02d8c6c626018ae1a3c0584e68f/specs/273-paid-traffic-analytics/validation/t112-precheckout-review-20261116.md).
  Рабочий сбор выключен; PR/CI/merge/выпуска этого расширения нет.
- [x] Принять следующее отдельное расширение: отмена native rollback внутри
  штатного Session.close/__aexit__. Исходный сетевой RED: три контроля PASS,
  три fault не завершали HTTP-ответ до2s. Публичные SQLAlchemy события теперь
  передают владение actual close task, сохраняя точные owner/entry/DBAPI/driver
  и root association. После join/checkin удаляется только завершённая
  собственная metadata; неизвестный commit не повторяется.
  Новый изменённый профиль120 PASS/1 прежний warning/0 skips,
  runner48s/EXIT0; PostgreSQL контейнер штатно удалён. Включены35 новых случаев
  и85 прежних регрессий, независимый DB observer и сохранение чужого соединения.
  Сохранено/pushed промежуточным кодом
  `afa72de5deb2f2d335df62b9b178092a441e201f`, remote readback совпал.
  Полоса high-risk-product; независимое ревью реализации точного checkpoint
  завершено: P1=0/P2=0 в пределах этого этапа. Основной агент прочитал весь
  отчёт и сверил хеши кода и журнала120; успешные тесты не повторялись.
  Ревью сохранено/pushed отдельным docs-only коммитом
  `fb221efc9c0f54480cfc2b1cf50a2fd01fd1fdc4`, remote readback совпал.
  PR/CI/merge/выпуска нет, рабочий сбор выключен.
  Pool reset/raw driver.close/init/остальные commit и весь T112/T113
  остаются открытыми.
  [Проверки и границы](https://github.com/yshishenya/graf/blob/fb221efc9c0f54480cfc2b1cf50a2fd01fd1fdc4/specs/273-paid-traffic-analytics/validation/t112-close-validation-20261116.md),
  [независимое ревью](https://github.com/yshishenya/graf/blob/fb221efc9c0f54480cfc2b1cf50a2fd01fd1fdc4/specs/273-paid-traffic-analytics/validation/t112-close-review-20261116.md).
- [ ] Исправить следующий доказанный отказ: начальные запросы холодного
  SQLAlchemy engine после native DBAPI connect и до checkout. Независимый
  проект четырёх тестов принят до кода;124/0 требований, P1=0/P2=0 только
  в проекте тестов. На неизменном guard два normal прошли, два network fault
  не завершили HTTP-ответ до2s; native initialize marker и независимый DB
  observer подтвердили фазу. Профиль4:2 PASS/2 FAIL, runner12s/EXIT1,
  изолированный PostgreSQL контейнер штатно удалён. Прежний120 не повторялся.
  Тесты и исходные отказы сохранены/pushed WIP
  `d4dc1bfb963a18a9e22c8680ff720ee8a31443da`, remote readback совпал.
  Это воспроизведение дефекта, не готовый к merge код. Отдельный public
  runtime проект подготовлен; его повторное независимое согласование после
  baseline ещё не получено, успешная отправка поручения не подтверждена.
  Подготовленный текст не является живым ожиданием. Guard не менялся;
  поздние fault cleanup assertions ещё не пройдены. Требуются отдельный
  допуск до runtime правки, новый GREEN и implementation review.
  [Исходный отказ и границы](https://github.com/yshishenya/graf/blob/d4dc1bfb963a18a9e22c8680ff720ee8a31443da/specs/273-paid-traffic-analytics/validation/t112-init-validation-20261116.md).
- [x] Получить отдельный независимый runtime-design допуск после init RED:
  один initialization marker того же lease/registry принят до runtime кода,
  P1/P2=0 в проектной области. Дополнение `t112-init-preflight-20261116.md`
  с SHA-256 `4952a0e9fe19f4bb48e87cb7e4203d8c9e9a030577c37e13a985ac59ddba9bf8`
  прочитано полностью; требования и checklist124/0 не менялись.
- [x] Подготовить минимальное раннее владение и пройти новый изменённый
  профиль197:164 unit+25 contract+8 integration, без пропусков и ошибок,
  1 прежний warning,47.93s/runner51s/EXIT0; контейнер удалён runner.
  Native4 теперь проходят с unavailable около1.58s при задержке initialization,
  проверкой actual runtime marker до initialize, closed driver/backend/locks/
  tasks/root/pool/relay до teardown и новым checkout после ответа.
  Код/тесты/отчёт сохранены/pushed `8f3302da5adbb61f72e6a57b6dd6880d732b503d`,
  remote readback совпал. Это checkpoint, не merge/выпуск и не полная T112.
  [Новый профиль и ограничения](https://github.com/yshishenya/graf/blob/8f3302da5adbb61f72e6a57b6dd6880d732b503d/specs/273-paid-traffic-analytics/validation/t112-init-validation-20261116.md).
- [x] Получить первый независимый implementation review initialization:
  P1=0/P2=1. I1 причинно подтвердил accepted при чужом marker и отсутствующем
  entry current owner; основной агент прочитал весь отчёт. Полный197 не
  покрывал этот случай и не был выдан за итоговую приёмку.
- [x] Исправить I1 по минимальному проекту reviewer: sticky failed bool только
  текущего owner сохраняет отказ до конца запроса, без callback исключения,
  изменения чужих mappings/driver и повторного commit. Новые10 тестов сначала
  дали7 FAIL/3 PASS, затем полный изменённый профиль207 прошёл:174 unit+
  25 contract+8 integration,0 skips,1 прежний warning,49.10s/runner53s/EXIT0,
  isolated_container_removed. Настоящие Session/Pool на обоих aliases
  подтверждают unavailable, пустые свои registry, неизменный чужой driver и
  сохранение отказа после следующей обычной Session.
  Checkpoint `78cd1ea855b77726c75b5877cf8a094d226a8684` сохранён/pushed;
  [Результаты и границы](https://github.com/yshishenya/graf/blob/78cd1ea855b77726c75b5877cf8a094d226a8684/specs/273-paid-traffic-analytics/validation/t112-init-validation-20261116.md).
- [x] Получить повторное независимое ревью исправленного I1: P1=0/P2=0.
  Проверяющий прочитал новый diff и законченные red/focused/full207 журналы;
  повторных тестов без нового основания не запускал. Подтверждены сохраняющийся
  отказ текущего owner и неизменность чужих metadata/driver; checklist124/0
  без переотметок. Основной агент прочитал всё дополнение и сверил его SHA-256
  `646633c73276bfb6c91db6ebde5be4c7b049cc4722fbd0f05f6d50b0c88c01db`.
  Документальный checkpoint `662d07367937903cf95d677ddeaac90c00148719`
  сохранён/pushed; remote readback совпал. Это приёмка ограниченного этапа,
  не полная T112, merge или выпуск.
  [Независимое заключение](https://github.com/yshishenya/graf/blob/662d07367937903cf95d677ddeaac90c00148719/specs/273-paid-traffic-analytics/validation/t112-init-review-20261116.md).
- [x] Независимо принять только проект двух причинных проверок штатного
  завершения соединения через public invalidate(None): P1=0/P2=0.
  Основной агент прочитал весь новый `t112-driver-close-preflight-20261116.md`;
  SHA-256 `a94840a222362b123096234fd72369461698d0b13ab10e3e505017b0421567cd`.
  Проверяющий уточнил удержание серверного EOF, ёмкость отдельного пула
  наблюдателя и доказательство завершённых задач/сокетов до снятия задержки.
  Тесты, сетевые опыты и runtime правки на этом этапе не выполнялись;
  прежний207 не повторялся. Это проект теста, не его успешный результат.
  Отчёт сохранён/pushed `e9eb5076197bbac912aa0f5b9118ded0f35f6edd`,
  remote readback совпал.
  [Проект close-проверок](https://github.com/yshishenya/graf/blob/e9eb5076197bbac912aa0f5b9118ded0f35f6edd/specs/273-paid-traffic-analytics/validation/t112-driver-close-preflight-20261116.md).
- [x] Получить исходный результат двух согласованных close-проверок на
  неизменном guard: normal PASS, delayed EOF FAIL около2.004s на отсутствии
  полного ASGI ответа. До отмены подтверждены native graceful close,
  удержанный EOF и исчезнувшие backend/locks. Преждевременный is_closed=True
  не оказался доказательством освобождённого сокета. Reviewer независимо принял
  причинный RED C1/P2 и отдельно согласовал проект минимального исправления;
  весь addendum прочитан до кода, SHA-256
  `eece78510fec7918b0a89faa44e6cb89f9857d9a6489f134ffb010a0f070dd77`.
- [x] Локально исправить только hard invalidate(None) точного собственного
  checked-out idle native соединения: public terminate до graceful close,
  без private API, изменения пула, retry и отмены всех дочерних задач.
  Противоречие сохраняет failed только текущего owner; CancelledError/DB-first
  ветвь прежняя. Новые24 unit:21 FAIL/3 PASS до кода →24 PASS после.
  Native2 GREEN с полным ответом/ресурсами около0.094/0.077s. Полный изменённый
  профиль233 PASS:198 unit+27 contract+8 integration,0 skips,1 прежний warning,
  48.58s/runner53s/EXIT0, isolated_container_removed/result pass.
  До gate.set доказаны законченные owner/close/relay/pumps/wait_closed,
  пустые pool/backend/locks, сохранённые renewal/ledger0/foreign PID и новый
  checkout другого поколения. После исправления client EOF заканчивает relay
  до upstream EOF; это отдельный честно наблюдённый путь preemptive_abort.
  Checkpoint `37274e642820ef87ba52a6dd6e8cd8ed185fe595` committed/pushed,
  readback совпал; это локальный GREEN, не независимая приёмка реализации.
  [Исходный отказ, исправление и границы](https://github.com/yshishenya/graf/blob/37274e642820ef87ba52a6dd6e8cd8ed185fe595/specs/273-paid-traffic-analytics/validation/t112-driver-close-validation-20261116.md).
- [x] Получить независимое ревью реализации исправленного C1 на checkpoint
  `37274e642820ef87ba52a6dd6e8cd8ed185fe595`: SCOPED PASS, P1=0/P2=0.
  Существующий проверяющий сверил фактический diff и законченный профиль233;
  основной агент полностью прочитал новый addendum и подтвердил SHA-256
  `fe303b41d68c2a65369d8f1635259b9d5d5e13df45d68d688a8cc1e34132acbf`,
  три исходных файла, четыре журнала и18 неизменных входных хешей. Checklist
  124/0 без переотметок. Повторных тестов нет: код и находки не изменились.
  Принят только own idle hard invalidate(None), с полным ответом и окончанием
  socket/task/backend cleanup в исходном2s. Заключение сохранено в
  `b573c49e050bff010f95ce91a1fed674103f99aa`.
  [Независимое заключение C1](https://github.com/yshishenya/graf/blob/b573c49e050bff010f95ce91a1fed674103f99aa/specs/273-paid-traffic-analytics/validation/t112-driver-close-preflight-20261116.md).
- [x] Проследить исходники обычного close/возврата в пул до новых опытов:
  SQLAlchemy2.0.51/asyncpg0.31.0 и реальные auth/renewal/ingest callers.
  Обычный close возвращает исправное соединение в пул; постоянный idle socket
  не является утечкой запроса. Активная transaction и отдельная shielded
  close-task требуют собственного доказательства завершения. Штатная фабрика
  задаёт только pre_ping, возрастной recycle не включён; другие причины
  library invalidation/recycle этим не исключены. Это сверка исходников,
  не PASS новых тестов. [Разбор путей](https://github.com/yshishenya/graf/blob/3bb4f81cac072ead06f3498447d488d358a26d84/specs/273-paid-traffic-analytics/validation/t112-pool-return-source-20261116.md).
- [x] Получить независимый проект двух native случаев замены старого поколения
  пула до checkout: normal и адресная задержка EOF. Проект принят до тестов,
  checklist124/0; runtime guard не менялся. Выполненный причинный baseline:
  normal PASS около0.064s; fault FAIL около2.002s на отсутствии полного ASGI
  ответа. Старый backend и его locks исчезли до отмены, но graceful close
  оставался pending. Поздние fault cleanup/reuse и сохранность чужих ресурсов
  не достигнуты и не считаются PASS; нормальный случай проверил их в исходном2s.
  Итог1PASS/1FAIL,27deselected, прежний warning; runner завершён, временные
  контейнеры удалены. Первый normal test-count defect исправлен по реальному
  auth/tenant/renewal пути; итоговый журнал отделён от первой попытки.
  Checkpoint `c420927a7633596ca392799b61e46022ae7234d2` committed/pushed,
  remote readback совпал. Прежний233 без изменения не повторялся.
  [Опыт и ограничения](https://github.com/yshishenya/graf/blob/c420927a7633596ca392799b61e46022ae7234d2/specs/273-paid-traffic-analytics/validation/t112-pool-return-validation-20261116.md).
- [x] Независимо принять новый baseline: reviewer подтвердил причинный
  P1-R1, P2=0; поздние fault cleanup/reuse не приняты. Отдельный проект
  public Pool.close прочитан до кода, SHA-256
  `b3d65ee4365f506fd66da3ad0a35aae0e20eba3abcee3657606273acd83afd96`.
  Проект использует решение пула физически закрыть exact idle поколение,
  не выдумывает request lease или recycle-specific reservation.
- [x] Испытать допущенный проект и сохранить отрицательный результат.
  Unit3FAIL/27PASS →30PASS не подтвердили настоящий Session root.
  Native-попытка зависла и остановлена только в собственном pytest;
  terminalEXIT2/runner94s, временный контейнер удалён. Ни один native случай
  не принят. Source и настоящий Session/in-memory SQLite/public do_connect
  показали: при получении соединения и root.is_active, и Session.is_active
  временно False, хотя текущий root существует. Требуемое проектом True
  исключает нужную фазу. Точное место native зависания отдельно не доказано.
  Свой пробный diff трёх файлов сохранён вне дерева и только он отменён;
  guard/unit/contract снова побайтово равны c420927a. Прежний233 не повторялся.
  Отчёт и reviewer addendum committed/pushed в
  `3ab916f2439d86914c83d22a78d1a518a6b21ebf`.
  [Проверка проекта и ограничения](https://github.com/yshishenya/graf/blob/3ab916f2439d86914c83d22a78d1a518a6b21ebf/specs/273-paid-traffic-analytics/validation/t112-idle-close-design-validation-20261116.md).
- [x] Получить и прочитать исправленный независимый проект public root:
  отдельный exact witness из after_transaction_create AUTOBEGIN с True/True,
  необратимый отзыв при child/after_begin/commit/rollback/end и текущие
  False/False только вместе с доказанной историей. Прежний DESIGN PASS,
  требовавший True при checkout, отозван; простой отказ от active-проверки
  не принят. Исправленный report SHA-2564b9b5f5a… прочитан до нового кода.
- [x] Изолированно реализовать и проверить новый проект. Реальные public
  Session/do_connect/after_begin события подтвердили переходы и отзыв,
  включая partial rollback/чужой Context/no-rearm и прежний list3 lease.
  Unit44 PASS, расширенный unit243 PASS; первый native observer дал2FAIL
  на необязательном upstream EOF при POST~0.05s. Принятый проект допускает
  client EOF/prevented wait; исправленный observer получил2PASS. Первый
  FAIL сохранён отдельно и не выдаётся за PASS или новый runtime-дефект.
- [x] Получить независимый разбор реализации: P1=0 новых runtime-дефектов,
  P2=3, итог HOLD, checksum3653b057…. Он принял client EOF доказательство,
  потребовал проверки формы root/witness и живой witness в finished-root
  cleanup. Все три исправлены локально:59 адресных unit PASS и2 native PASS
  с тем же исходным абсолютным2s; F/P сохраняют PID/SELECT1/commit,
  старые backend/locks/relay/tasks завершены, новое T idle/noTX/no locks,
  три reset/checkin, committed renewal и ledger0. Gate остаётся закрытым,
  watchdog не срабатывал; затем reuse PASS. Собственные контейнеры удалены.
  [История и точные входы](https://github.com/yshishenya/graf/blob/127a1ca5596df097526ef17d5a0ba282da3e12e4/specs/273-paid-traffic-analytics/validation/t112-root-history-validation-20261116.md).
- [x] Получить повторное независимое ревью N1–N3: SCOPED implementation PASS,
  P1/P2=0, report SHA-256
  `1316131eedeccb03abc2f1333e3d86ae3daf0b74010db0568b429d1c9c554862`.
  Приняты окончательные257unitPASS и2nativePASS; три кодовых хеша неизменны.
  Затем один общий PostgreSQL-профиль **294 PASS /0 skips /1 прежний warning /
  50.50s /EXIT0**, runner54s, свой контейнер удалён. Журнал
  `/private/tmp/graf-t112-root-history-regression294-20261116.log`, SHA-256
  `57900f094db18ab00e6e04934af61e0a64d740d7bb3e1b271d27a1836cc982e1`.
  Сверка завершения конкретного исправления не выявила новых пробелов в нём;
  полный T112/T113 не принят, задачи и checklist не закрывались.
- [x] Сохранить проверенный кодовый кандидат отдельным commit/push:
  `eea992190c92e57b2cceaa199c2bcbd94ff71614`, ветка
  `codex/f273-result-visibility-20261116`; удалённый readback exact SHA совпал.
  agent-context/changelog-fragments/diff PASS, кодовая копия clean.
  [Итоговая приёмка и профиль294](https://github.com/yshishenya/graf/blob/eea992190c92e57b2cceaa199c2bcbd94ff71614/specs/273-paid-traffic-analytics/validation/t112-root-history-validation-20261116.md).
- [x] Сверить зависимости следующего ограничения объёма проекции: клиентский
  перенос selectors уже принят и не требует нового proof format. Проверены
  вложенные calendar candidate/roster и previous-recurring-meeting чтения,
  grants/invitations/grantee identities, полные текстовые коллекции и большие
  scalar/JSON у limit1/limit50 ORM запросов. Guard только текущей встречи или
  только transcript count неполон; согласованность агрегатов с последующим
  чтением требует отдельного доказательства. Это source investigation, не
  выявленный рабочий отказ и не утверждение production isolation.
  Исследование сохранено в кодовом кандидате:
  `specs/273-paid-traffic-analytics/validation/t112-projection-budget-map-20261116.md`.
- [x] Получить и принять окончательный независимый вывод первоначального
  проекта: **HOLD, P1=0/P2=1, H1**, проверяющий завершён. Отчёт в кодовой
  копии `validation/t112-projection-budget-preflight-20261116.md`, SHA-256
  `b3f5344650831ed104af19a108bbc870de0813659723f3ca44f644b5302f2356`.
  Два одинаковых LIMIT SELECT в RR могут выбрать разные tied rows; известный
  пример — activity_response50 по created_at без id. Промежуточный допуск
  отменён окончательным выводом. Это design finding, не рабочий отказ.
  Код/RED этого варианта не начинались, прежний294 не повторялся.
- [x] Получить окончательный независимый допуск минимального устранения H1:
  SCOPED DESIGN PASS, P1/P2=0, отчёт кодовой копии
  `validation/t112-projection-determinism-preflight-20261116.md`, SHA-256
  `295ce2c82c8638ddb9df1fbd5d478f0fefa53ea4b13ef34b6a3b760378a10326`.
  Разрешены ровно три PK последними ключами общих readers: workflow,
  dependency и activity. Другой обязательной сортировки не найдено.
  Прежний HOLD сохранён как история; проектный PASS не открывает T113.
- [x] Добавить три ключа и причинные проверки настоящего PostgreSQL:
  RED3FAILED/6PASS → GREEN9PASS; окончательный затронутый профиль61PASS,
  0пропусков,1прежний warning,111.40s/runner116s/EXIT0, свой контейнер удалён.
  Проверены совпадения, сохранение приоритета ordinal/времени, фактический
  activity LIMIT50 при Seq Scan/Index Scan в одной RR транзакции.
  Ruff PASS; старые294/257/native2 не повторялись. Журнал regression SHA-256
  `3debdf33cb353b79e18f6d34f9b77cf15f87ed008ab7dae43dcde9bf2184ec2e`.
- [x] Принять письменное независимое ревью точной реализации трёх сортировок:
  SCOPED IMPLEMENTATION PASS, P1/P2=0, SHA-256 отчёта
  `593eef895e93a57a3df01e4d775739f4c0ac762aa843e7843fe01ea7467548ee`.
  Четыре хеша code/test/fragment совпали; проверяющий прочитал окончательный
  профиль61, тесты не повторял. Agent-context/changelog-fragments/diff PASS.
- [x] Сохранить узкий проверенный кандидат commit/push с точным удалённым
  чтением: `13fde51d1dbda80d0b06279f44c2248e24c5d714`, ветка
  `codex/f273-result-visibility-20261116`. При сохранении копия была clean,
  удалённый SHA совпал. [Итог и пределы](https://github.com/yshishenya/graf/blob/13fde51d1dbda80d0b06279f44c2248e24c5d714/specs/273-paid-traffic-analytics/validation/t112-projection-determinism-validation-20261116.md).
  Нового PR/слияния/выпуска нет; весь план не сливать.
  Полный T112/T113 остаётся открыт.
- [ ] Реализовать следующий числовой raw-byte/raw-shape Session guard.
  Два завершённых изолированных SQL-опыта подтвердили: одинаковые LIMIT без
  полного порядка выбирают разные строки; jsonb убирает исходные пробелы,
  повторные ключи и их глубокие значения. Нужны исходные JSON::text bytes,
  затем обход исходной глубины/узлов до передачи частных полей драйверу.
  Эти опыты не являются испытанием ещё отсутствующей защиты приложения.
  `_result_period_context` остаётся yield None; HTTP/T113/сбор/T0 закрыты.
- [x] Выполнить локальный профиль отдельного числового компонента до передачи
  исходных данных Python:31PASS, затем независимый HOLD/P2=1 N1 обнаружил
  недооценку Numeric выражений. Проверенная исходная константа пропустила
  два настоящих превышения строки (coalesce и семь квадратов):2FAIL с
  DID NOT RAISE. После измерения pg_catalog.numeric_send полный текущий
  профиль34PASS/0skips/1прежний warning/11.68s/runner16s/EXIT0, свой контейнер
  удалён. Ruff/context/fragment/diff PASS; прежние61/294/257/native2 не повторялись.
  Кандидат с исходным HOLD и отчётом сохранён/pushed отдельно:
  `78744cd6bf8a066201271ee3a1ec36b84be6c559`, удалённый SHA совпал,
  файлы побайтно совпали с commit. Независимая приёмка отдельного компонента
  получена ниже; PR merge, выпуск и рабочий сбор этим не принимаются.
- [x] Получить независимое повторное ревью точных файлов числового компонента
  в `/private/tmp/graf-f273-result-visibility-20261116`: module SHA-256
  `3017498c3ae23d897671ae7cc67432b36ffcfbedc9b96a0ab442610b4ef2d18b`, test
  `7b36f0c99cee98af4b867f05bd01ab2117ed589b0dbb8b8cc35531986ce9828a`.
  Отчёт основного исполнителя `validation/t112-numeric-projection-validation-20261116.md`;
  исходный reviewer HOLD сохранён в `validation/t112-numeric-projection-review-20261116.md`
  с SHA-256 `8deb1db80100f28a22981b821eafb293edad2ef18cd76f6e49cf0cbd72e2946f`.
  Получен FINAL от существующего `/root/public_counter_readiness_review`:
  SCOPED PASS/P1=0/P2=0, N1 устранён. Новый reviewer-owned отчёт
  `validation/t112-numeric-projection-rereview-20261116.md`, SHA-256
  `2e85b70398859d758ccb3b63adb2cd3ae728444d992441944ecf8f8c74d3e5cd`.
  Основной исполнитель перечитал отчёт, сверил файлы и18 неизменных входов.
  [Принятое заключение сохранено отдельно](https://github.com/yshishenya/graf/blob/3fd1de03b342d85537784db98b213dfc1553edbd/specs/273-paid-traffic-analytics/validation/t112-numeric-projection-rereview-20261116.md).
  Тесты без изменения кода не повторялись. Полная Session/RR/interception/bypass/SQL128/2s/
  locks/freshness/очистка и обычный30–60мин путь не реализованы этим компонентом.
- [x] Уточнить фактические чтения до кода: найден существующий ранний snapshot
  pattern `notification_snapshot_db`; previous-meeting revision/result и
  historical summary-attempt могут идти через `scalar()` без SQL LIMIT.
  Это не измеренное число строк драйвера и не рабочий отказ. Ранняя Meeting
  fence действительно загружает ORM, но текущая модель имеет только
  ограниченные scalar поля. Статический инвентарь193/91/31 — указатель,
  не доказательство полного runtime read set. Новый локальный отчёт в кодовой
  копии `validation/t112-projection-read-stability-20261116.md`, SHA-256
  `0fb2bc8abad8f15127e3b719c09625eb0514feb3d0708c9e65415b1d3871b464`;
  переданная reviewer карта8f3e811… не изменена. Все18 прежних требований
  совпали по SHA-256; следующий числовой guard пока не реализован.
- [x] Подготовить отдельную сессию только для чтения и завершить её локальные
  проверки: **24 PASS**, без пропусков,17.52s/runner22s, временный PostgreSQL
  контейнер удалён. Настоящие общие readers проверены на60мин встрече,
  600+600 сегментах, четырёх участниках, предыдущей встрече и закреплённых
  итогах v2 при расшифровке v3. Полный ответ совпал с исходным reader:
  review56SQL/1212строк/1214494байта; bindings71SQL/1216строк/1221872байта.
  Отдельно проверены отказ после числового превышения и сохранность соединения,
  уже переданного другой сессии: причинные RED5 и RED1, затем текущий GREEN24.
  Числовые пределы не повышались. Ruff/context/fragment/diff PASS;
  старые34/61/294/257/native2 не повторялись без изменения.
- [x] Сохранить подготовленный код, тесты и отчёт отдельно от приёмки:
  `f59c1f70ff97d7ac94fd32c330599aa4eed8b889`, ветка
  `codex/f273-result-visibility-20261116`, push и точное удалённое чтение приняты.
  [Проверки и границы](https://github.com/yshishenya/graf/blob/f59c1f70ff97d7ac94fd32c330599aa4eed8b889/specs/273-paid-traffic-analytics/validation/t112-session-owner-validation-20261116.md).
  Это контрольное сохранение кандидата, не одобрение к слиянию или выпуску.
- [x] Получить первое независимое заключение отдельной сессии: **HOLD,
  P1=0/P2=3**, R1–R3. Проверяющий обнаружил обход через другую привязку БД,
  изменяющий CTE внутри SELECT и динамический набор SKIP LOCKED. Отчёт
  `validation/t112-session-owner-review-20261116.md`, SHA-256
  `e191171386080b31f2db39cb6f02b23d3897845bbe5165216736b45e6f4a75c6`.
  Прежние24 PASS не закрывали эти случаи; исходный HOLD сохранён.
- [x] Исправить три замечания и проверить локально: окончательные
  **75 PASS/0 skips**,1прежний warning,27.09s/runner31s/EXIT0, свой контейнер
  удалён. Новые17 случаев:5routing,1borrowed nested Connection,6DML CTE,
  2SKIP LOCKED,3допустимых row lock. Чужая привязка отказывает до получения
  соединения/SAVEPOINT, числовой visitor закрывает DML/skip_locked во всём дереве.
  Пределы не повышены; ответы обоих полных штатных readers совпали с исходными.
  В окончательном запуске review56SQL/bindings67SQL; число динамических SET
  зависит от времени и учитывается в прежнем128, строки/байты не изменились.
- [x] Проверить окончательные отрицательные случаи на исходных source/budget
  blobs f59c1f70f: **14 FAIL**,27deselected,8.24s. Родитель был прерван после
  pytest summary, до восстановления исходников/очистки; EXIT runner не наблюдался.
  Старые файлы сверены, собственные исправления восстановлены; точный оставшийся
  tmpfs-контейнер сопоставлен с suffix БД, остановлен и автоматически удалён.
  После этого выполнен окончательный GREEN75. Первые13 случаев11FAIL/2PASS
  имели ошибку размещения двух assert внутри общего обработчика отказа; она
  исправлена перед причинным14RED. Дополнительный1RED доказал, что одного
  after_begin мало: чужой SAVEPOINT успевал исполниться; итоговый отказ перенесён раньше.
- [x] Сохранить исходный HOLD, исправления, тесты и новый отчёт commit/push:
  `45c068813ed7bdadbe5e90ab82b48cab0f28b1c9`, удалённый SHA совпал.
  [Полная история и границы](https://github.com/yshishenya/graf/blob/45c068813ed7bdadbe5e90ab82b48cab0f28b1c9/specs/273-paid-traffic-analytics/validation/t112-session-owner-r1-r3-validation-20261116.md).
  Ruff/context/fragment/diff PASS. Это сохранение кандидата, не приёмка к слиянию.
- [x] Получить повторное независимое заключение точных R1–R3 исправлений:
  все три закрыты; в настоящем отчёте `validation/t112-session-owner-rereview-20261116.md`
  выявлен R4, HOLD P1=0/P2=1. Ошибка original SQL/JSON decoder, перехваченная
  reader внутри контекста, позволяла продолжение. Прежний GREEN75 не покрывал
  этот случай; отчёт сохранён без подмены предварительным именем.
- [x] Исправить R4 в общем `_permit`: при любом BaseException сохранить оба
  failed до повторной передачи исходной ошибки. Три новых случая на точном
  source45c068813 дали **3 FAIL**,41deselected,4.87s/runner9s/EXIT1; после
  исправления весь Session-файл дал **44 PASS/0 skips**,21.05s/runner25s/EXIT0.
  Оба runner удалили свои контейнеры. В каждом случае reader действительно
  перехватывает ValueError исходного JSON decoding после прошедших числовых
  фаз; checkpoint, новое чтение и выход больше не позволяют успех.
  Состояние и числовой расход проверяются за пределами sanitizing context.
  Обычные полные readers сохранили ответ: review56SQL/bindings71SQL,
  прежние строки/байты/JSON и600+600 сегментов. Пределы не повышены.
  Неизменные34 numeric tests повторно не запускались; нового общего78PASS нет.
- [x] Получить независимую приёмку R4 от существующего reviewer:
  **scoped PASS, P1=0/P2=0**; точные source/test/log hashes совпали.
  [Проверки и границы](https://github.com/yshishenya/graf/blob/c78a3222c/specs/273-paid-traffic-analytics/validation/t112-session-owner-r4-validation-20261116.md),
  [независимое ревью](https://github.com/yshishenya/graf/blob/c78a3222c/specs/273-paid-traffic-analytics/validation/t112-session-owner-r4-review-20261116.md).
  Код сохранён в `adb0329159ac495a13e129483762bdf08a06bd62`, заключение
  в `c78a3222c5f3f5a622f7d9c4eb56aea29967d77e`; push и точное
  удалённое чтение приняты.
  Ruff/context/fragment/diff PASS,124checked/0unchecked и18inputs SAME.
  Новый обработчик сохраняет тип отмены по коду; отдельной новой пробы
  отмены внутри зависшего SQL нет. В продукте компонент не подключён;
  полная сессия с двумя INSERT/commit, readiness/freshness, HTTP/source/proof
  и максимальная нагрузка остаются открытыми. PR/merge/CI/release нет.
- [x] По исходникам `c78a3222c` определить конкретное подключение ограниченной
  сессии к общей транзакции: фиксированные две вехи, сохранение Session/RR/
  connection/счётчика/срока до единственного commit, DB SH advisory(273,3)
  после внешнего filesystem SH. Выбран RETURNING только UUID и обычный
  guarded SELECT полной строки, чтобы не обходить raw/JSON budget для INSERT.
  Server-auth callers сохраняют контракт row/created; после успешного INSERT
  появляется один дополнительный SELECT. RR40001 закрывает конкурентный
  вызов без retry, следующая новая видимость разрешает authoritative keys.
  [Проект подключения](https://github.com/yshishenya/graf/blob/33d4c993424c855c4d26eab83f0c335d705f9296/specs/273-paid-traffic-analytics/validation/t112-admission-session-integration-design-20261116.md),
  SHA-256 `07f285be119006510607d4e68930c068a1cc5c46540256f6ea016d0c29cf9bba`.
- [x] Получить и полностью прочитать независимый разбор нового проекта:
  **HOLD, P1=0/P2=2**, D1/D2. Принят RETURNING UUID и последующий bounded
  SELECT; не определены exact API исполнения INSERT и пара абсолютных сроков.
  [Независимый разбор](https://github.com/yshishenya/graf/blob/8a7b43955e6abc1dcdac8d47f8cbfb16ff359ae7/specs/273-paid-traffic-analytics/validation/t112-admission-session-integration-preflight-review-20261116.md),
  SHA-256 `2e7d172ee05216a7f2cc4737e84bd196789cd00f9b72f40cbe184061089d36a5`.
- [x] Конкретизировать D1/D2 в проекте без изменения кода: exact statement
  исполняется через public AsyncConnection той же Session, поскольку ORM
  создаёт копию INSERT; callback исполнения доступен только owner. Единая
  пара work_deadline/cleanup_deadline создаётся до входа в период, передаётся
  без нового2s и повторного вычитания0.5; read-only wrapper сохраняет свой
  прежний end. [Дополнение к проекту](https://github.com/yshishenya/graf/blob/8a7b43955e6abc1dcdac8d47f8cbfb16ff359ae7/specs/273-paid-traffic-analytics/validation/t112-admission-session-integration-design-20261116.md),
  SHA-256 `1723f68cc452487f7db8c7869b8718d47a68db4712e994edbc1b731ff9e0ccb8`.
  Изменение и исходный HOLD сохранены/pushed, удалённый SHA совпал.
- [x] Получить повторную независимую приёмку конкретных D1/D2 до кода:
  [DESIGN PASS](https://github.com/yshishenya/graf/blob/16323bc9336f7955a7d8f9f07730f76add1b6615/specs/273-paid-traffic-analytics/validation/t112-admission-session-d1-d2-rereview-20261116.md),
  SHA-256 `8af7b866817aba3dfc2fd83872583d6728a3433563f0c71b33cbd0359a703217`.
- [x] Подключить отдельный ResultAdmissionSession к внутреннему приёму пары
  вех: одна RR-сессия/соединение/бюджет, exact INSERT прежнего примитива,
  guarded SELECT, общие абсолютные сроки. Настоящий `_result_period_context`
  остаётся `yield None`; рабочая готовность не подменяется тестовым периодом.
  Независимый разбор нашёл C1: перехваченный отказ перед commit позволял
  продолжить операцию. Причинный RED1 воспроизведён; исправление сохраняет
  failed/terminal. Последующее [scoped implementation PASS, P1=0/P2=0](https://github.com/yshishenya/graf/blob/16323bc9336f7955a7d8f9f07730f76add1b6615/specs/273-paid-traffic-analytics/validation/t112-admission-session-precommit-rereview-20261116.md),
  SHA-256 `ff6249cb0dd7160b94d20664d303a06be03776106569f0da0d766f2708c1eafb`,
  полностью прочитан, девять source hashes совпали. Общий профиль до C1:
  486PASS; после исправления:87 admission/access PASS и1 PASS после
  эквивалентной линтерной правки теста. Нового общего487PASS нет.
  Обычная60мин цепочка600+600 сегментов:94SQL/1228rows/1224672bytes/1909nodes,
  без повышения ограничений.18 requirement inputs SAME, reviewer checklist124/0
  не менялся. Ruff0.15.20/context/fragment/diff PASS. Код, отчёты и фрагмент
  сохранены/pushed `16323bc9336f7955a7d8f9f07730f76add1b6615`, точный remote
  readback принят. [Проверки и пределы](https://github.com/yshishenya/graf/blob/16323bc9336f7955a7d8f9f07730f76add1b6615/specs/273-paid-traffic-analytics/validation/t112-admission-session-integration-validation-20261116.md).
- [x] Сохранить инженерный разбор выдачи и обновления подтверждения просмотра
  и конкретный проект полного HTTP-пути, без нового кода и тестов.
  [Разбор существующего проверяющего](https://github.com/yshishenya/graf/blob/dc275273e11ddedf26b9dccad647091159f951a4/specs/273-paid-traffic-analytics/validation/t112-http-issuance-renewal-preflight-review-20261116.md),
  SHA-256 `759e774834bf68b5c30035300ad42d4c65949955e2966038b647017a517a0887`,
  предлагает отдельную строго читающую сессию и сохраняет прежний приём пары
  событий. Это исследование, не независимая приёмка выбранного проекта.
  [Проект HTTP-пути](https://github.com/yshishenya/graf/blob/dc275273e11ddedf26b9dccad647091159f951a4/specs/273-paid-traffic-analytics/validation/t112-http-integration-design-20261116.md),
  SHA-256 `a03427e1b19ac587b530b102648271c7063be2118e0a17d4625a4ae8702180d4`:
  GET выдаёт подтверждение только после сверки именно отображаемого текста
  и версии; истёкшее подтверждение обновляется без записи событий; POST
  заранее выбирает единственную сессию без повторной попытки. Сохраняются
  прежняя авторизация, сроки, очистка соединений и закрытая настоящая T113.
  Два Markdown-файла сохранены в отдельной ветке
  `codex/f273-result-visibility-20261116`, коммит `dc275273e11ddedf26b9dccad647091159f951a4`;
  push завершён, контрольные суммы и локальная ссылка проверены.
- [x] Получить отдельный независимый DESIGN PASS существующего
  `/root/public_counter_readiness_review` по проекту `a03427e1…`:
  [заключение по проекту](https://github.com/yshishenya/graf/blob/237d368b94c61908f853262ec1be545504951dc8/specs/273-paid-traffic-analytics/validation/t112-http-integration-design-review-20261116.md),
  SHA-256 `59da96d15eebace69d02b74040399b31b184c777f2f96648af29ea2cfb01f0db`.
- [x] Подключить и проверить изолированный HTTP-срез T112: два защищённых POST
  alias используют один обработчик; действительное подтверждение проходит одну
  транзакцию приёма, истёкшее обновляется строго чтением; GET сверяет исходный
  показанный текст и версии со свежей проверкой. Авторизация, CSRF, ограничения
  времени/размера и очистка соединений сохранены. Настоящий источник периода
  `_result_period_context` остаётся `yield None` для обоих видов операции.
  [Окончательное независимое ревью](https://github.com/yshishenya/graf/blob/237d368b94c61908f853262ec1be545504951dc8/specs/273-paid-traffic-analytics/validation/t112-http-integration-final-review-20261116.md):
  **SCOPED IMPLEMENTATION PASS, P1=0/P2=0**, SHA-256
  `1d9d5e15dc98c204fc94447324db6c338b80971bf8e100456233eb0054cfd8c6`.
  13 source/test/fragment хешей совпали. Итог:317 unit PASS,312 PostgreSQL PASS
  без диагностического plugin,46 browser PASS; причинные size4/expiry2 PASS,
  отрицательный expiry-контроль дал2 ожидаемых FAIL. Первоначальные300PASS/12FAIL
  сохранены; их причина не установлена. Промежуточный311PASS/1FAIL выявил
  смешение сроков в тесте: исправлена только причинная проверка expiry, runtime
  source после первых12 FAIL не менялся. [Проверки, ограничения и ограниченная
  сверка реализации](https://github.com/yshishenya/graf/blob/237d368b94c61908f853262ec1be545504951dc8/specs/273-paid-traffic-analytics/validation/t112-http-integration-validation-20261116.md).
  18 requirement inputs SAME, reviewer checklist124/0; tasks.md не изменён.
  Ruff/context/fragment/diff/локальные ссылки PASS. Код и7 отчётов сохранены/pushed
  `237d368b94c61908f853262ec1be545504951dc8`, точный remote readback принят.
  Полоса `high-risk-product`; это приёмка только HTTP-среза, не всей T112/T113.
  Слияния в master приостановлены по поручению владельца до завершения выпуска
  Метрики. Новый PR, GitHub gates, merge, Full/CD и рабочее включение не выполнены.
  Свежая независимая сверка GitHub16.11 в15:36UTC: прежний
  [Full43879019850](https://github.com/yshishenya/graf/actions/runs/43879019850)
  для `910e805cbef4125d53691208b387143a5a4b2e02` завершился failure; draft
  `v2026.11.16.1` уже указывает на `d03114b6ade9750154186cc6bedffe2235921628`.
  Его [Full43894088412](https://github.com/yshishenya/graf/actions/runs/43894088412)
  фактически in_progress: strict/performance выполняется, остальные показанные
  компоненты success. `isDraft=true`, `publishedAt=null`; публикация и рабочая
  приёмка этим не подтверждены, freeze сохраняется. Это чтение статуса, не
  новый запуск Full/CD и не разрешение слияния.
- [x] Получить новый независимый проект ordinary return/неизвестного COMMIT
  до тестового кода: `t112-ordinary-return-design-review-20261116.md`,
  SHA-256 `04f10392b802ffd769dcd95324de4f1070f125ac29385f121547475611ad9c6f`,
  TEST DESIGN PASS/P1=0/P2=0/checklist124/0. Ранее подготовленный preflight
  сохранён. Искусственный медленный default reset не создавался.
- [x] Выполнить два native опыта через настоящий GET/POST на неизменном
  рабочем коде: normal сохраняет исправный driver/reset/checkin; fault
  удерживает адресный COMMIT-ответ после доказанного сохранения двух строк.
  До отмены M1 подтверждает присутствующий idle backend/noTX/locks0 и
  работающий F того же пула; до gate.set/teardown проверены завершение старого
  поколения/relay/tasks, новый borrower B и сохранность F/B. Следующий явный
  POST сверяет прежние строки без дублей. Baseline2PASS; первый общий
  профиль85PASS/2FAIL сохранён. Runtime source/fragment не менялись.
- [x] Причинно исправить старый TTL-тест по независимому допуску: route clock
  от issued_at конкретной подписи599s до настоящего чтения и604s после;
  verifier/DB/монотонные сроки сохранены. Прежний тест мог войти сразу expired,
  что подтверждено renewed и диагностическим trace. Временный observer
  впоследствии обошёл base callback near-total теста: observed86PASS/1FAIL
  с KeyError не принят как общий PASS, observer удалён.
- [x] Завершить весь затронутый профиль без plugin:87PASS/0skips/1прежний
  warning,150.46s/runner154s/EXIT0, isolated_container_removed/resultpass.
  Normal0.992s/fault1.550s, оба со следующимPOST и без watchdog; TTL599→604
  подтверждён. Журнал `graf-t112-native-commit-final-20261116.log`, SHA-256
  `5bbd2af489357de43a880b7739b6f219983ecb8caf8478c833af85f16e2fa28e`.
- [ ] Снять независимый implementation HOLD/P1=0/P2=1 ordinary-среза:
  P2-01 требует точных assertions fault invalidate→checkin(None) и нового
  DBAPI при B. Отдельно исходная причина unavailable следующего POST в первом
  общем профиле не установлена. Финальный87PASS не объясняет этот отказ; переносить на него
  причину TTL или прежних12FAIL нельзя. Не делать массовых повторов до PASS;
  следующий опыт должен наблюдать исходное исключение/первый отказ точной
  операции, сохраняя существующие callback и бюджеты. Scoped converge
  оставляет эти работы в существующей T112, tasks.md/124отметки не менялись.
  Полная F273/T112/T113 не принята.
- [x] Дополнить ровно четыре assertion строки по допустимому проекту P2-01:
  exact invalidate→checkin(None), normal прежний DBAPI/fault новый. Адресный
  профиль2PASS/56deselected/10.74s/runner15s/EXIT0, свой контейнер удалён;
  normal0.690/fault1.548s. Runtime/стенд/fixtures/бюджеты не менялись.
  Независимое повторное ревью именно этого дополнения пока не получено;
  прежний HOLD/P2=1 не объявляется снятым.87PASS относится к source до
  дополнения, с новым2 он не суммируется. Кандидат с обоими тестами и четырьмя
  отчётами сохранён/pushed под открытым HOLD:
  `50c9ecab6586a39650e78039775311278a7d2ba9`, exact remote readback PASS,
  agent-context PASS. [Результаты и все ограничения](https://github.com/yshishenya/graf/blob/50c9ecab6586a39650e78039775311278a7d2ba9/specs/273-paid-traffic-analytics/validation/t112-ordinary-return-validation-20261116.md).
  Это контрольное сохранение, не допуск к PR/merge/release; требуется отдельное
  ревью P2 и причинное решение по исходному repeated unavailable.
- [x] Сверить новый действующий Full выпуска Метрики:43894088412 завершён
  completed/success на `d03114b6ade9750154186cc6bedffe2235921628`, все13jobs
  success. Draft `v2026.11.16.1` всё ещё isDraft=true/publishedAt=null;
  публикация и рабочая приёмка не подтверждены, запрет слияний сохраняется.
  Нового Full/CD этот чат не запускал.
- [x] Получить и полностью прочитать повторное независимое ревью P2-01:
  `4618fe7668ef0feef4732cda697049827c4ac82d9d5e4d02b448ab41777ab5f7`.
  Вердикт HOLD/P1=0/P2=1: порядок/None/DBAPI приняты, но collector заранее
  отбрасывал повторные checkin и count1 не доказывал уникальность.
- [x] Завершить уже запущенную ограниченную chain-диагностику:87PASS,
  150.37s/runner155s/EXIT0, контейнер удалён. Оба вторых POST accepted;
  исходный repeated unavailable не воспроизведён, причина неизвестна.
  Ожидаемая цепочка ProjectionBudgetExceeded→TimeoutError→CancelledError
  относится только к намеренно задержанному первому fault COMMIT.
  Временный plugin удалён из дерева, маленькая копия/хеш сохранены внеGit.
- [x] Уточнить тестовый подсчёт без подмены native/Session и изменения сроков.
  Простое снятие фильтра дало2FAIL: два возврата одного slot не обязательно
  принадлежат одной выдаче. Теперь COMMIT фиксирует публичный checkout ordinal,
  raw collector сохраняет все возвраты, count1 проверяется для этой выдачи
  до B. Дубли внутри одной выдачи больше не подавляются. Наблюдение `[0,1]`
  подтвердило: второй checkin относится к следующей выдаче; точный caller
  второго возврата отдельно не доказан. Адресно2PASS/56deselected/10.30s/
  runner15s/EXIT0, контейнер удалён; normal0.720/fault1.554s, watchdogFalse,
  следующие POST и полные строки PASS. Прежний87 не приписывается этому коду.
  Runtime/fragment SAME237d368b. Изменения и полученные отчёты сохранены/pushed
  `3b1c23e7a85a77b8861ae18ed174232835587a32`, exact remote readback PASS;
  Ruff/context/diff PASS. [Новые результаты и пределы](https://github.com/yshishenya/graf/blob/3b1c23e7a85a77b8861ae18ed174232835587a32/specs/273-paid-traffic-analytics/validation/t112-ordinary-return-checkout-validation-20261116.md).
- [x] Независимо принять нынешнюю checkout-корреляцию: существующий
  `/root/public_counter_readiness_review` завершил отдельную проверку,
  новый64-строчный отчёт полностью прочитан и сверён:
  SHA-256 `868e6607171826153c9708d6558601457a37979b2a5640516382bb65e2fdd056`.
  **SCOPED IMPLEMENTATION PASS, P2-01 закрыт, P1=0/P2=0** именно для поправки
  корреляции. Несжатый collector сохраняет дубли одной выдачи; checkout ordinal
  допустим в этом стенде с удержанным F. Exact entry/поколения/M1/cleanup/F/B/
  следующий POST сохранены.18inputs SAME, checklist124/0; отметки не менялись.
  Предыдущие2FAIL и ограничения87/2 сохранены, новых тестов reviewer не запускал.
  Отчёт сохранён/pushed `f8eabd30c5e11b9ccb28284c8559142d3a6f366d`, exact remote
  readback/context/diff PASS. [Независимое заключение](https://github.com/yshishenya/graf/blob/f8eabd30c5e11b9ccb28284c8559142d3a6f366d/specs/273-paid-traffic-analytics/validation/t112-ordinary-return-checkout-review-20261116.md).
- [ ] Установить причину первоначального repeated unavailable; это отдельный
  **unknown repeated HOLD**, не оставшийся P2-дефект collector. Последующие
  PASS и закрытие P2-01 не принимают весь кандидат. Runtime без установленной
  причины и нового независимого проекта не менять. T112/T113 открыты.
- [x] Сохранить единственную неуспешную попытку ограниченного trace16.11:
  текущий integration `1a326735…`, collection87,65PASS/22FAIL,EXIT1,
  258.22s/runner288s, временная PostgreSQL удалена. Нужный fault POST2 не
  достигнут: первый сценарий остановился на ожидании response_held. В normal
  настоящий POST2:1262 завершился в httpx ASGITransport:181 без полного
  ответа; trace для normal не включался. Это новый исход, не доказанная
  причина исторического JSON unavailable. Нагрузку причиной не объявлять.
  Автор начал запуск до получения нового ревью observer; ревью вернуло
  HOLD/P2-D01 по разбору JSON в finally. Ошибка порядка и FAIL сохранены,
  допуск не заявлен. [Отчёт и ограничения](https://github.com/yshishenya/graf/blob/47944415aa979b468ca0d9ce7a4c32ef2adc075f/specs/273-paid-traffic-analytics/validation/t112-repeat-trace-attempt-20261116.md).
- [x] Сохранить промежуточную v2 observer: семь случаев no-network/DB
  selfcheck PASS; SHA99881be3… вне дерева, plugin снят. Это частичное
  исправление: последующее независимое ревью вернуло HOLD/P2-D01 по
  необработанному возможному RecursionError. V2 в общем профиле не исполнялась.
- [x] Получить законченный FINAL повторного независимого ревью v2 и проект
  normal POST2/раннего fault POST1. Отчёт полностью прочитан, hash6f689f61…
  сверен;18inputs SAME, checklist124/0. V2 P1=0/P2=1, статический риск
  декодера не установлен причиной HTTP-отказов. Проект требует metadata
  branch/deadline/cleanup и attempted/completed ASGI-send, сохраняет пустой
  Context() у независимых M1/relay. Не является допуском будущего исполнения.
- [x] Удалить ненужный разбор тела ответа из внешнего observer v3 и получить
  его отдельное независимое ревью: SHA0569dbb7…, **SCOPED OBSERVER V3 PASS,
  P1=0/P2=0; P2-D01 CLOSED только для v3**. FINAL/report полностью прочитаны,
  hashce01a291… сверен. Запрещающий response.json probe дал RED на v2 и
  8PASS/EXIT0 на v3 без сети/БД с тем же response/original exception, двумя
  исходными вызовами и restored tracer. Локальный опыт глубины не воспроизвёл
  RecursionError; старый файл depth-red фактически PASS, не выдавать его за RED.
  [Точные артефакты и границы](https://github.com/yshishenya/graf/blob/0b87d4a468f31035ec52cada7f342a5fe482c5dd/specs/273-paid-traffic-analytics/validation/t112-observer-no-parse-validation-20261117.md).
  Три отчёта сохранены/pushed0b87d4a46; runtime/changes SAME237d368b,
  текущие integration/budget не менялись. Это docs-only сохранение, не выпуск.
- [x] Подготовить черновик причинного наблюдения v4 normal POST2/fault POST1
  по проекту reviewer. Источник SHA57f5b851…, фиксированные sourcepins;
  guard/cleanup/ASGI attempted-completed и независимые M1/relay metadata,
  snapshot до finally1271, максимум96records+dropped. Context() сохраняется,
  app/DB/Pool/native tests не меняются. Selfcheck AST-извлечённых функций дал
  10PASS/EXIT0 без сети/БД; это adapter/delegation, не реальная трассировка.
  Ruff/context/diff PASS. Код и отчёт сохранены/pushed eef65dc70 в отдельную
  ветку: [проект и ограничения](https://github.com/yshishenya/graf/blob/eef65dc7082d5fe40156829376b32e3e8af747e3/specs/273-paid-traffic-analytics/validation/t112-causal-v4-draft-validation-20261117.md).
- [x] Получить независимое точное ревью v4 и закрыть собственный дефект
  observer P2-V4-01. Первое FINAL вернуло HOLD: trace читал response_bytes
  до присваивания. Старый observer дал воспроизводимый RED KeyError;
  ранняя фильтрация и local.get дали GREEN8 без сети/БД. Повторный FINAL
  **SCOPED PASS/P1=0/P2=0**, P2-V4-01 CLOSED только для SHA0117e400…;
  18inputs SAME/checklist124/0, отметки не менялись. Точный допуск получен
  **до** одного адресного HTTP/PG опыта, не перенесён с v3.
- [x] Завершить единственный допущенный опыт2 native параметризаций:
  **2FAIL/EXIT1**, pytest15.85s/runner21s/внешний26.322s, один warning,
  collection2/digest0563dc20…. Оба сценария остановились ещё на GET:1159:
  HTTP200, но0proofs вместо2. Normal POST2/fault POST1 и M1 не достигнуты;
  в каждом trace2записи, droppedнет, tracer_restored=True. Причина раннего
  отсутствияproofs и исторического repeated unavailable остаётся неизвестной;
  влияние tracing/нагрузка причиной не доказаны. Сроки/проверки/runtime не
  менялись. Штатная PostgreSQL удалена, временный plugin снят, повторов нет.
  [Результат, ревью и ограничения](https://github.com/yshishenya/graf/blob/6ecc7335962b0c1728fdab911f6b76c3321b4e80/specs/273-paid-traffic-analytics/validation/t112-causal-v4-native-validation-20261117.md).
  Сохранено в отдельной кодовой ветке6ecc73359; unknown HOLD и полные
  T112/T113/T098/restore/T0 остаются открытыми. Это прогресс диагностики,
  не работающий сбор и не внешний трафик. Новый87 не назначен.
- [x] Получить независимый проект отдельного одного GET без global tracing:
  семь редких границ, actual deadlines/тип исключений/len(dict),32records и
  отдельная terminal summary. FINAL полностью прочитан; hash49fa99b0…,
  18inputs SAME/checklist124/0. ElapsedV4 относился ко всему сценарию,
  не к proof-проверке; tracing причиной не доказан.
- [x] Подготовить draft prefix-only пробник по этому проекту и synthetic
  selfcheck15PASS/EXIT0 без сети/БД: identity/args/одинcall, None/empty/count,
  original error/cancel/context suppression/cleanup, cap/terminal summary.
  Пробник не в обычном наборе, не conftest. Ruff/context/diff PASS.
  [Код, проект и ограничения](https://github.com/yshishenya/graf/blob/ef9f5047a/specs/273-paid-traffic-analytics/validation/t112-early-proof-draft-validation-20261117.md).
  Это черновик, не HTTP/PG-приёмка. Рабочий код/исходные тесты не менялись.
- [x] Передать точную реализацию существующему reviewer и получить FINAL:
  SCOPED IMPLEMENTATION PASS/P1=0/P2=0, report55cda55e… для прежнего
  probe e3c5f0d… и selfcheck c73fa8b…. Принято ограничение одного GET/PG;
  это не приёмка выдачи proof или рабочего измерения.
- [x] Получить FINAL invocation-review072eacd9…: SCOPED PASS/P1=0/P2=0
  для явного -p tests.conftest. После исходного EXIT4 до БД/GET отдельно
  принята исправленная загрузка: collect-only EXIT0/ровно1/inventory_only/
  container_not_started; digest1f961a21…. Код runner/probe не менялся.
- [x] Выполнить ровно один GET/PG по новому допуску: pytest1PASS1warning6.79s,
  phase11s/wrapper18.33111s. HTTP200/1.458918s,16records/все7stages,
  dropped0/incompletefalse/исключений0; bindings/inspect/issue/operation/optional
  вернулиcount2, inspection owner верный, account exitfinished. Optional0.843491s,
  loader0.786548s, на выходеwork0.656518/hard1.156518s. Это положительная
  серверная предпосылка, не проверка HTML proof/видимости/принятия вех.
  [Доказательство и пределы](https://github.com/yshishenya/graf/blob/959d43d0b9f7ece86e01e88c45b31d9bafe8ca41/specs/273-paid-traffic-analytics/validation/t112-early-proof-get-validation-20261117.md).
  Изолированная PostgreSQL удалена runner, временная копия снята finally.
  POST/M1/V4/87 не исполнялись. Допуск одногоGET использован.
- [x] Получить и полностью прочитать независимый проект следующего опыта:
  TEST DESIGN PASS/P1=0/P2=0; отчёт SHA-256
  `8f59e2eacbe72fb0dcf3a553869c001141eeeb4fac6032f4938e449f137c1e3d`.
  Выбран один normal `[False]` исходного native-теста: реальный GET/HTML,
  оба прежних POST, COMMIT, ранняя очистка/F/B и исходные assertions/сроки.
  Только редкие отметки и attempted/completed ASGI-send в тестовой копии,
  без глобальной трассировки/добавочных HTTP/SQL. Независимо подтверждены
  узкие пределы выполненного oneGET; новый native опыт не запускался.
  [Проект и критерии остановки](https://github.com/yshishenya/graf/blob/d33d9cfc49253bea4a3f207c1000ec56a5d55c85/specs/273-paid-traffic-analytics/validation/t112-native-response-next-design-20261117.md).
  Отчёт сохранён/pushed `d33d9cfc4`, exact remote readback/context/diff PASS
  в кодовой копии; `apps/server` и `changes` побайтово прежние `ef9f5047a`.
  Общий agent-context плановой ветки отказал из-за прежних файлов за пределами
  ownership; область не расширялась. Новый diff содержит только этот план.
- [x] Подготовить точную инертную диагностическую копию и selfcheck без
  HTTP/БД: полный integration-модуль вне обычного набора,14 обратимых правок
  только одного native-теста и локальные помощники. Конструктор допускает
  только точный False. Итоговый selfcheck EXIT0: исходный модуль побайтово/AST
  восстановлен,3 мутации отвергнуты; identity/args/error/cancel/ContextVar,
  ASGI attempted/completed, proof count/short-circuit, отдельные deadlines,
  cap и partial snapshot проверены искусственными объектами. Ruff selfcheck
  PASS; у копии ровно4 прежних I001 как у основы, новых0. Runtime/исходный
  integration и apps/server/changes прежние; HTTP/PG ещё не запускались.
  [Реализация и пределы](https://github.com/yshishenya/graf/blob/25c033bfc8b7a968f6d6823f081252b409c8a9a2/specs/273-paid-traffic-analytics/validation/t112-native-normal-implementation-20261117.md).
  Кодовая ветка `25c033bfc`, probe20bf2ba1…/selfcheckdc1e6eda…;
  итоговый чистый журнал2fafadd8…. Предварительное независимое чтение
  подтвердило14 правок/45 исходных await/18 SAME/checklist124/0, но это
  ещё не FINAL implementation PASS окончательных хешей.
- [x] Получить отдельное независимое FINAL implementation review окончательных
  probe20bf2ba1… и selfcheckdc1e6eda…: **SCOPED IMPLEMENTATION PASS/P1=0/P2=0**.
  [Отчёт](https://github.com/yshishenya/graf/blob/1514803209d4d619d406219edf0c633f63652082/specs/273-paid-traffic-analytics/validation/t112-native-normal-implementation-review-20261117.md)
  полностью прочитан, SHA65dbb8557d407953acef697d058b9be3f54771cf40283f6c6391a18c1e958bd0
  совпал. Независимо подтверждены14 обратимых правок/45 await/18 SAME/124/0,
  итоговый pure selfcheck EXIT0 принят. Сохранено в кодовой ветке151480320;
  это приёмка инструмента, ещё не запуск GET/POST/PG.
- [x] Получить отдельный действительный FINAL invocation review:
  **SCOPED INVOCATION PASS/P1=0/P2=0**, отчётdce7edb8… полностью прочитан.
  Приняты точный рецептbbe0e009…/9pins/4зависимости/окружениебездобавлений,
  один False/-p tests.conftest и раздельный порядок collection→native.
  Ревью сохранило исходные сроки/ограничения и отдельную приёмку результата;
  никакого исполнения проверяющий не выполнял.
- [x] По этому допуску выполнить один collect-only: EXIT0/collection1/False,
  digest08511b1a…/inventory_only/container_not_started/observationsпуст/
  TEMPremoved. Полная квитанция и журнал приняты до единственного native.
  Один normal `[False]` **PASS/EXIT0**, pytest1PASS1warning8.06s,
  phase13s/wrapper19.160003s;28records/dropped0/исключений0. GET200/2HTMLproof;
  обаPOST start200/terminalbodycompleted/appreturn/postreturn, исходные
  accepted/writes2/commits1/ранняяcleanup/F/B/POST2JSON/fullsavedpair/provider0/
  pool0 assertions прошли, watchdogfalse. POST1 и POST2 имели разные actual
  deadlines; остатки в finalsnapshot work/hard0.058190/0.558190 и
  0.822613/1.322613s. Snapshotnormalstreamdonefalse доfinally — здоровое
  поколение, не fault/M1/утечка. Runner удалил ownPG, TEMP снятfinally,
  9pins послеSAME, runtime/исходныйтест/changes не менялись.
  [Доказательство и пределы](https://github.com/yshishenya/graf/blob/734ffb1509e88e7ea0f2f59bc19b4f3e48e23cde/specs/273-paid-traffic-analytics/validation/t112-native-normal-validation-20261117.md).
  Native receipt9596a6f6…/log1b4fe28a… сохранены внеGit; допуск использован.
  Это проход normal в одном опыте, не объяснение старого repeatedHOLD и
  не browser/native/production/внешняя приёмка. True/M1/V4/87 не запускались.
- [x] Принять независимый разбор завершённого обычного сценария и проект
  одного следующего исходного `[True]`: оба заключения PASS, P1/P2=0.
  Отчёт `8d9d703f…` прочитан полностью; обычный сценарий не повторялся.
  Проект требует доказать полный M1 до отмены и внутри прежнего окна:
  настоящий ответ БД удержан закрытым шлюзом целевого потока, запрос ещё ждёт,
  две строки сохранены, backend свободен без транзакции и блокировок,
  другое соединение того же пула работает. Это проект, не допуск к запуску
  и не объяснение исторического repeated HOLD.
- [x] Подготовить отдельную инертную копию для fault и самопроверку без
  HTTP/SQL/PostgreSQL. Обратные преобразования восстанавливают исходный модуль
  побайтово и по AST; сохранены все 45 исходных await, SQL, порядок, сроки,
  relay, пул и очистка. Итоговые selfcheck и Ruff PASS.
  Probe `a2f7477e…`, окончательный selfcheck `32ce8387…`.
  Первоначальное независимое implementation review `8d30108a…` — PASS,
  P1/P2=0, для selfcheck `74fe6bea…`. После него исправлено только оформление
  21 однострочной ветви без изменения AST; итоговая самопроверка снова PASS.
  Новый точный хеш требует отдельного подтверждения.
  Сохранено и pushed в отдельной кодовой ветке `9399cb73d`.
  [Доказательства и пределы](https://github.com/yshishenya/graf/blob/9399cb73d7d6e84dd879421635d91b95c260bb4a/specs/273-paid-traffic-analytics/validation/t112-native-fault-preparation-20261117.md).
- [x] Принять независимые заключения по окончательному файлу самопроверки
  `32ce8387…` и команде `60af34b1…`. Оба прошли с P1=0 и P2=0.
  Отдельный сбор отобрал ровно один `[True]` без запуска контейнера.
  Последующий опыт завершён с кодом 0. Проверены M1 до отмены, полный ответ
  первого запроса, очистка старого соединения и неизменность двух строк после
  следующего запроса. Штатный запуск удалил свой контейнер и временный файл.
  [Отчёт 7 декабря](https://github.com/yshishenya/graf/blob/8a0e949d0f30482b7108f0a0c07f23f0106ccaa3/specs/273-paid-traffic-analytics/validation/t112-native-fault-validation-20261207.md).
- [ ] Завершить чтение нового завершённого недельного отчёта Метрики. В IAB2
  авторизованный кабинет действительно открылся; показал предупреждение
  технических работ и возможной задержки. Единственный увиденный прямой визит
  относится к10–16ноября с незавершённым16-м, допустимость/происхождение
  неизвестны, в цель не засчитан. Завершённые даты не применены; это не
  доказательство визитов за новую неделю, отсутствия трафика или отказа CUA.
- [x] После нового сообщения выпуска самостоятельно подтвердить в GitHub:
  [v2026.11.16.1](https://github.com/yshishenya/graf/releases/tag/v2026.11.16.1)
  опубликован16.11 в16:34:19UTC, isDraft=false/isPrerelease=false,
  targetCommitish `d03114b6ade9750154186cc6bedffe2235921628`;
  Full43894088412 completed/success, все13jobs success на том же SHA.
  По прямому сообщению задачи выпуска пауза master снята. Её runtime/deploy/
  health/HTTP200 Метрики сообщены другой задачей, нашим чатом повторно не
  проверены. T121/#8056 сохраняет отдельную приёмку Вебвизора/кабинета;
  технический сеанс webvisor.recp=0 не внешний визит. Собственный HOLD,
  T098/T113 и закрытый `_result_period_context` сохраняются. Утверждение
  о выключенности всей публичной Метрики относилось к периоду до того выпуска.
  Декабрьское состояние зафиксировано [отдельно](public-metrica-readback-2026-12-07.md).
  T112-аналитика этим выпуском не принимается. Новый Full/CD не запускался.
- [ ] Продолжить реальные HTTP/source/proof/admission границы T112/T113 и
  остальные непокрытые close/commit/cleanup исходы; `_result_period_context`
  по-прежнему `yield None`. HTTP-путь подключён и проверен в отдельной ветке;
  настоящая готовность, выпуск и рабочее включение не приняты. Большую плановую
  ветку не сливать.
- [ ] Проверить остальные реальные границы: обычный close/возврат в пул,
  TLS/reset/recycle и прочие commit/cleanup исходы. Упреждённый hard invalidate
  и foreign direct connection не доказывают ordinary close или same-pool
  foreign coverage. Перед новыми тестами/кодом восстановить применимые
  оригинальные требования и получить независимый проект следующего опыта.
- [x] Сверить следующий отдельный сценарий T112. В прежних доказательствах
  нет подтверждения TLS. На точном кандидате и `master` движок включает
  `pool_pre_ping`, принудительное обновление по возрасту не задано. Первое
  независимое ревью нашло три пробела проекта TLS, уточнены отдельная учебная
  база, три соединения того же пула и признаки законченной очистки. Уточнённый
  проект сохранён отдельно.
  [Проект проверки](https://github.com/yshishenya/graf/blob/a32497eee9e876a225190b4c5b379900b6f472fc/specs/273-paid-traffic-analytics/validation/t112-tls-close-design-20261207.md).
- [x] Принять повторное ревью уточнённого проекта TLS с P1/P2=0 и подготовить
  изолированную проверку. Сбор без PostgreSQL выбрал ровно два новых случая.
  Десять проверок ошибок и очистки фикстуры прошли с подменой Docker-команд.
  [Подготовка и хеши](https://github.com/yshishenya/graf/blob/c661d7b4298b060f2671e11006c8c41d4e339893/specs/273-paid-traffic-analytics/validation/t112-tls-close-preparation-20261207.md).
- [x] Проверить учебный сертификат и выполнить оба новых TLS-сценария на
  изолированной PostgreSQL 17. Строгая проверка TLS выявила отсутствующие
  расширения сертификата, после исправления ожидаемый IP прошёл, чужой CA и
  другой IP отклонены. Оба сценария завершились с HTTP 200, освобождением
  выбранного соединения и сохранением двух остальных. TLS подтверждён по PID
  до и после замены, строк в журнале не добавилось. Два теста прошли, контейнеры
  и временная копия удалены.
  [Результат прогона](https://github.com/yshishenya/graf/blob/904c4d3d0b348bfe89be52fc4277adc401b85da8/specs/273-paid-traffic-analytics/validation/t112-tls-close-validation-20261207.md).
- [ ] Принять независимое ревью реализации, точной команды и законченного
  TLS-прогона. Результат относится к транспортной границе с синтетическим
  обработчиком. Рабочий учёт, T112/T113 и T0 остаются открытыми.
  Применимые целые оригинальные разделы восстановлены,18 прежних hashes
  совпали; live issue7698 OPEN и содержит T112/T113. Проект двух случаев
  принят, исходный результат зафиксирован выше; остальные пути не закрыты.
- [ ] Выполнить полный source/audit/projection/proof, browser/native visibility, защищённый
  POST и общую admission boundary с причинной DB/browser/Swift/failure матрицей.
  Renderer использует общий чистый выбор строк и принимает необязательную карту
  для невидимых атрибутов; HTTP-выдача/обновление и защищённый приём проверены
  в отдельной ветке, без рабочего включения. Следующие шаги: оставшаяся ручная
  GRAF Dev/native/failure матрица и подключение через настоящую T113 после
  приёмки готовности и восстановления. Source fact/подпись/
  snapshot не доказывают показ или свежий доступ после fences. T112/T113 и
  внешний счёт остаются открытыми; частичные шаги не закрывают задачу.

Проверка первоначального проекта:11 путей только Markdown F273, локальные ссылки существуют,
diff check PASS; в нём код не менялся. Последующие правки builder/source/proof/проекции/наблюдателя
описаны выше; рабочие настройки, контент и вёрстка сохраняются. Новый PR T112,
Full/CD, повтор live-проверок, отправка событий и публикации не выполнялись.
Это результат проектирования и частичной реализации, не проверенное ожидание и не трафик.

Полоса уточнения порядка и этого плана: docs-only; кодовые срезы T078/T112 —
`high-risk-product` в существующем Spec Kit. Контент,
вёрстка, настройки почты, nginx/DNS и рабочий сбор не менялись.

## Проверка аналитики — 10 ноября

- [x] На рабочем сайте подтвердить запись обезличенных сигналов: за 2–8 ноября UTC
  в агрегате 194 сигнала `external` и 39 `automated`. Эти количества не входят
  в коммерческие цели: из них не подтверждены визиты людей, источники,
  регистрации или оплаты.
- [x] Сверить тот же период по штатному фильтру обезличенного отчёта:
  3 сигнала `organic` за один день; один источник в двух днях не подтверждён.
  [Разрез и границы](analytics-runtime-validation-2026-11-10.md#обезличенные-просмотры-по-категориям-перехода).
- [x] На точном исходнике выпуска `v2026.11.09.1` пройти цепочку «HTTP-запросы →
  PostgreSQL → защищённый отчёт» с учебными данными и проверить сценарии
  согласия в браузере. Отчёт показал 4 сигнала тестовой кампании, исключив
  ботов и малую группу.
- [x] Проверить запись и повторное чтение одного учебного отказа в рабочем API:
  `unknown` → `revoked` → `known`, тот же маркер версии выбора через новое
  HTTPS-соединение. Рабочий маршрут событий отдельно вернул 403
  `consent_revision_mismatch`.
- [x] Проверить отказ через интерфейс отдельного Chromium: кнопка «Только
  необходимые» сохранила отказ, после перезагрузки сервер вернул тот же выбор,
  а браузер оставил только необходимые cookies. Запросов к провайдерам не было.
- [x] Выяснить, почему после загрузки дважды читается сохранённый отказ.
  В учебном браузере подтверждены `onConsent` и обычный `pageshow`; при
  успешном первом и неуспешном втором чтении появляется предложение повтора.
  [Причина и критерий исправления](analytics-runtime-validation-2026-11-10.md#почему-после-загрузки-дважды-читается-сохранённый-отказ).
- [x] Проверить узкое исправление на точном исходнике в Chrome. Обычная
  загрузка оставила одно чтение, смена выбора в другой вкладке подтвердила
  отзыв, но настоящий возврат из кэша снова дал два конкурирующих чтения.
  [Проверка возврата и смены выбора](analytics-runtime-validation-2026-11-10.md#что-показал-настоящий-возврат-кнопкой-назад).
- [x] В локальном Chrome проверить вариант с одним чтением при загрузке и
  возврате из кэша без смены выбора. Старый ответ после нового отзыва
  доставлен, но не восстановил разрешение. Если отзыв пришёл во время
  нахождения страницы в кэше, отложенное `storage` вызвало второе чтение
  без повторного включения сбора.
  [Сценарии и границы](analytics-runtime-validation-2026-11-10.md#одно-чтение-при-возврате-и-проверка-позднего-ответа).
- [ ] Принять изменение F273 в коде и в штатном выпуске: одно чтение при
  загрузке и возврате с прежним выбором, прекращение сбора при 503 и
  сохранение нового отзыва при позднем старом ответе. Пройти эти сценарии
  на рабочем сайте после допуска. [PR #8011](https://github.com/yshishenya/graf/pull/8011)
  остаётся черновиком: [проверка текущего исходника](https://github.com/yshishenya/graf/actions/runs/42837842890/job/129904852970)
  остановилась до тестов из-за истёкшего исключения T098. Срок и проверка
  не изменены. Локальная проверка и независимое ревью реализации прошли на
  `a24330ed7d1df41ef90cb7e53adb8bde41520a25`.
  [Результаты и границы](analytics-runtime-validation-2026-11-10.md#исправление-чтения-отказа-состояние-pr-8011).
- [x] Собрать исправления отказа и отчётов R07/R11 на актуальной базе
  `914a99563`, сохранив один фрагмент F273. На отдельной ветке прошли
  70 целевых проверок и браузерный набор. T098 и рабочая приёмка открыты.
  [Сверка кандидата](analytics-runtime-validation-2026-11-10.md#совместная-проверка-исправлений-выбора-и-отчётов).
- [x] Проследить один технический запрос с отдельной меткой от рабочей главной
  до PostgreSQL. Появился ровно один сигнал `automated`; под штатным фильтром
  отчёта найдено 0 строк для этой метки. [Рабочие проверки и границы](analytics-runtime-validation-2026-11-10.md#рабочая-цепочка-отказа-и-обезличенного-сигнала).
- [x] Прочитать авторизованный отчёт Метрики за завершённые 7/14/28 дней по
  9 ноября. Во всех трёх окнах в отчёте 0 записанных визитов; общий допустимый
  трафик неизвестен. [Периоды и границы](search-measurement-2026-11-04.md#метрика-10-ноября-три-завершённых-периода).
- [x] Прочитать защищённый отчёт ГРАФ в рабочей среде. Обезличенный агрегат
  доступен; в `rec-api` нет файла счётчиков для доли согласия и стоимости
  результата. [Ответ отчёта и проверка файла](analytics-runtime-validation-2026-11-10.md#авторизованный-рабочий-отчёт).
- [ ] Подключить реальные счётчики из утверждённого источника и сверить
  защищённый отчёт за один завершённый период.
- [x] Проверить, различает ли R07 отсутствие счётчика и явный ноль. На
  опубликованном исходнике обе ситуации дают `0 / no_results`; при
  недоступном источнике скачиваний строка также показывает ноль.
  [Пять контрольных случаев](analytics-runtime-validation-2026-11-10.md#r07-отсутствующий-счётчик-выглядит-как-измеренный-ноль).
- [x] Исправить и проверить на учебной PostgreSQL: пропущенный счётчик R07
  отображается как «нет данных», явный ноль остаётся нулём. Отдельный
  коммит `578151f9d5694dd1cf432f6dc700e2363851621b`; 68 проверок прошли.
- [ ] После допуска к выпуску принять R07 на рабочем защищённом отчёте с
  подтверждёнными источниками расхода и конверсий. T098 открыт.
- [x] На точном исходнике `v2026.11.10.4` проверить границы периода R11:
  без дат отчёт включает в знаменатель дни за пределами периода числителя.
  [Учебная проба и границы](analytics-runtime-validation-2026-11-10.md#r11-проверка-периода-в-двух-источниках).
- [x] Исправить расчёт R11 без периода: защищённый отчёт не показывает долю
  и счётчики, если даты неизвестны; данные вне указанного периода на долю
  не влияют. [Проверка кандидата](analytics-runtime-validation-2026-11-10.md#r11-исправление-для-отчёта-без-периода).
- [x] Проверить, дают ли отправленные браузерные события локальный числитель
  R11: повтор доходит до транспорта, а защищённый отчёт без файла счётчиков
  не получает числитель. [Сценарий](analytics-runtime-validation-2026-11-10.md#r11-что-остаётся-после-принятия-браузерного-события).
- [x] Проверить состав знаменателя R11 через защищённый отчёт и PostgreSQL:
  он включает завершения регистрации и выдачи установщика даже при совпавших
  датах. [Проверка](analytics-runtime-validation-2026-11-10.md#r11-что-фактически-входит-в-знаменатель).
- [x] Проверить границу страниц R11 на коде `v2026.11.20.1`. Поле
  `source_surfaces` не влияет на охват. При пяти вариантах поля результат
  остался 40 из 260, а фильтр по конкретной странице отдельно дал 100 и 60.
  В знаменателе остаются регистрации и выдачи из других поверхностей.
  [Учебная проверка](visit-unit-validation-2026-12-07.md#охват-страниц-в-r11).
- [x] Подготовить и проверить в отдельной ветке ограничение знаменателя R11
  просмотрами публичных страниц. Регрессионный тест на PostgreSQL показал
  ошибку на основе и прошёл после фильтра. R07 отдельно учитывает выдачи
  установщика, порог раскрытия сохранён. 49 проверок прошли.
  [Кандидат и проверка](visit-unit-validation-2026-12-07.md#исправление-состава-знаменателя).
- [x] Проверить на PostgreSQL пригодность таблицы выбора для исторического
  числителя R11. Согласие с последующим отзывом и отказ с самого начала
  дают одинаковое действующее решение. Отдельно исправить локальный кандидат:
  пропуск числителя оставляет долю скрытой и сохраняет расчёт R07. Явный 0
  отличим от пропуска. 49 профильных проверок прошли.
  [Результат и кандидат](visit-unit-validation-2026-12-07.md#история-согласий-и-отдельный-отчёт-расходов).
- [ ] В T099 принять числитель R11 из фактических событий с согласием и
  проверить совпадение периода, единицы счёта и набора страниц. События
  регистрации и выдачи установщика не должны менять знаменатель просмотров,
  при этом самостоятельный счёт выдач остаётся доступен для R07. Если охват
  или единица счёта не подтверждены, доля остаётся неизвестной. Независимая
  приёмка и выпуск локального исправления остаются открытыми.
- [x] Проверить независимый от Метрики сигнал завершения веб-регистрации:
  за 2–8 ноября UTC записано 0. Общие регистрации неизвестны: обычная роль
  БД ограничена правилами видимости строк. [Границы сверки](analytics-runtime-validation-2026-11-10.md#регистрации-и-платежи-в-рабочем-учёте).
- [x] Проверить охват сигнала на трёх путях создания аккаунта. Он появляется
  в форме регистрации по коду, но отсутствует при создании аккаунта из формы
  входа по коду и при входе через Яндекс.
  [Сценарии](analytics-runtime-validation-2026-11-10.md#какие-новые-аккаунты-охватывает-счётчик).
- [ ] Сверить полный агрегат новых аккаунтов за один завершённый период
  через разрешённый источник: все способы регистрации, без дублей, с отдельным
  учётом аккаунтов, для которых не подтверждён внешний статус, и неизвестной
  атрибуции. [Запрос для оператора и проверка на учебной PostgreSQL](registration-reconciliation-2026-11-10.md).
- [x] Проверить единицу обезличенного счётчика: повторные открытия и
  предварительные загрузки проходят в отчёт, переход внутри сайта попадает
  в `referral`. [Пять сценариев](analytics-runtime-validation-2026-11-10.md#что-именно-считает-обезличенный-агрегат).
- [x] Проверить `view_id` как возможный ключ визита: новая независимая вкладка
  того же браузера меняет ключ, а прежняя вкладка не меняет его при сдвиге
  часов на 31 минуту. Уникальные `view_id` не использовать как число визитов.
  [Браузерная проверка и границы](analytics-runtime-validation-2026-11-10.md#подходит-ли-view_id-для-подсчёта-визитов).
- [ ] Для M01/AC02 принять источник сессий, проверив повторное открытие,
  предварительную загрузку, внутренние переходы и исключение собственных
  визитов. HTTP-агрегат оставить отдельным показателем просмотров.
- [x] Проверить, что обезличенный отчёт может доказать для недельной цели.
  На коде опубликованного выпуска 25 учебных HTTP-сигналов в малых корзинах
  дали раскрытую сумму 0. Ряд источник × день отсутствует в R07/R11, а
  `suppressed_buckets=0` в этом ответе не подтверждает полноту. Ключ корзины
  совпал для 25 повторов одной сессии и 25 самостоятельных сессий.
  [Учебная проверка и критерии](visit-unit-validation-2026-12-07.md).
- [x] G014: сверить запись источников за 2–8 ноября UTC. В рабочих таблицах
  3 записи источника перехода и 0 новых записей связи с аккаунтом.
  [Границы сверки](analytics-runtime-validation-2026-11-10.md#источник-перехода-и-связь-с-аккаунтом).
- [x] G014: в изоляции пройти переход, регистрацию и повторный вход.
  `/download` сохраняет метки; руководство о Zoom считает переход обезличенно,
  источник аккаунта остаётся неизвестным. Повторный вход не меняет запись.
  [Четыре сценария](analytics-runtime-validation-2026-11-10.md#g014-переход-регистрация-и-повторный-вход).
- [x] G014 / Product Radar: на опубликованном коде пройти согласованную ссылку
  к протоколу, переход в кабинет и создание аккаунта через вход по коду.
  Четыре метки дошли до записи аккаунта; без меток и реферера источник остался
  неизвестным. [Учебная проверка](analytics-runtime-validation-2026-11-10.md#product-radar-переход-из-протокола-до-нового-аккаунта).
- [x] Проверить атрибуцию при переходах между руководствами до регистрации.
  Метки со страницы протокола пережили два перехода; вход через Zoom с теми же
  метками остался неизвестным даже после перехода к протоколу.
  [Три сценария](analytics-runtime-validation-2026-11-10.md#переходы-между-руководствами-до-регистрации).
- [x] Для R11 и Product Radar сверить охват рабочего HTML: каталог и четыре
  руководства не подключают браузерный контроллер. Их обезличенные просмотры
  нельзя сопоставлять с числом согласий из этого контроллера.
  [Проверка страниц и кода](analytics-runtime-validation-2026-11-10.md#какие-публичные-страницы-подключают-браузерный-счётчик).
- [x] На опубликованной версии проверить приём событий первого результата.
  Оба серверных маршрута отвергают эти события, даже если передать признаки
  готового результата. Контрольное событие о завершении записи принимается
  один раз. [Трассировка и проверки](analytics-runtime-validation-2026-11-10.md#t112-почему-первый-результат-не-попадает-в-учёт).
- [ ] После допуска T113 провести T112: пройти новую браузерную загрузку и
  запись из приложения до видимого готового результата; проверить единственную
  запись на аккаунт и исключение предзагрузки, повторного открытия и старых
  результатов. До этого число первых результатов неизвестно.
- [x] Сверить рабочий магазин ЮKassa за 2–8 ноября UTC по датам списания и
  создания возврата: оба списка пусты и прочитаны полностью. [Проверка и границы](analytics-runtime-validation-2026-11-10.md#регистрации-и-платежи-в-рабочем-учёте).
- [ ] Проверить появление отдельного учебного события в Метрике после допуска.
  Продуктовая аналитика выключена; T0 и Product Radar открыты.
- [x] Сверить кабинет Метрики и запрет в опубликованном коде: Вебвизор и
  запись всех полей настроены в кабинете, но сервер не разрешает внешний
  счётчик даже при смоделированном допуске. [Проверка](analytics-runtime-validation-2026-11-10.md#метрика-настройки-счётчика-и-запрет-в-коде).
- [ ] Принять режим счётчика без записи сеансов и форм и границу отзыва T106
  до реальной учебной отправки. Настройки кабинета и сервера ещё не менялись.
- [x] T106: на точном исходнике выпуска проверить два HTTP-клиента с
  PostgreSQL. Старое событие не доставляется после отзыва и после нового
  согласия; HTTP 202 сам по себе доставку не подтверждает.
  [Изолированная проверка](analytics-runtime-validation-2026-11-10.md#t106-старое-событие-после-отзыва-и-нового-согласия).
- [x] Найти источник старой редакции: `.env` рабочего checkout задаёт
  `2026-08-13.1`, как и контейнер. Замена только в памяти на `2026-10-22.1`
  выявила следующую блокировку `public_basis_unavailable`; внешняя Метрика и
  запись сеансов остались запрещены. [Проверка допуска](analytics-runtime-validation-2026-11-10.md#источник-старой-редакции-и-проверка-допуска-без-изменения-сервера).
- [x] Сверить фактическое подключение рабочих реестров: `rec-api` использует
  пути по умолчанию; подходящих монтирований нет, на хосте эти пути тоже
  отсутствуют. [Договор и порядок приёмки](analytics-runtime-validation-2026-11-10.md#рабочий-источник-реестров-и-подключение).
- [x] T105: сверить четыре опубликованных текста согласия с точным исходником
  выпуска и рабочей настройкой. Тексты указывают `2026-10-22.1`; сверка
  блокируется настройкой `2026-08-13.1`. [Результат и границы](analytics-runtime-validation-2026-11-10.md#t105-опубликованные-тексты-и-рабочая-редакция-согласия).
- [ ] Установить утверждённый источник записей вне Git, принять штатное
  подключение и проверить допуск без отправки, отдельно от смены редакции.

[Проверка рабочего сайта и точного исходника выпуска](analytics-runtime-validation-2026-11-10.md).

- [x] Прочитать результат заявки на индексирование руководства о протоколе:
  Search Console показывает «Страница просканирована, но пока не
  проиндексирована». [Детали проверки Google](search-measurement-2026-11-04.md#продолжение-10-ноября-руководство-о-протоколе).
- [x] Прочитать индекс остальных руководств и каталога в Google: все четыре
  руководства просканированы, но не в индексе; для `/guides` Google сообщает
  «URL неизвестен Google». [Результаты](search-measurement-2026-11-04.md#индекс-руководств-и-яндексвебмастер-10-ноября).
- [x] Сверить в Google отчёт уже поданной карты сайта: обработка 9 ноября
  успешна, обнаружено 17 страниц. Временная ошибка в трёх карточках URL
  остаётся отдельным наблюдением. [Отчёт по карте](search-measurement-2026-11-04.md#обработка-карты-сайта-google-10-ноября).
- [x] Прочитать последний доступный в Google недельный график: 2–8 ноября,
  0 кликов, 3 показа по ресурсу; руководств среди страниц с показами нет.
  [Даты, таблицы и границы](search-measurement-2026-11-04.md#google-за-неделю-до-8-ноября).
- [ ] Получить свежие данные Яндекс.Вебмастера: ноябрь не выбирается,
  инструмент проверки URL отключён площадкой.

Следующее исполнение должно закрыть один из оставшихся разрывов в измерении;
прежние чтения и успешные тесты повторять только при изменении входных данных,
рабочего выпуска или настроек.

## Приёмка материалов на рабочем сайте — 10 ноября

Общий выпуск [`v2026.11.10.3`](https://github.com/yshishenya/graf/releases/tag/v2026.11.10.3)
(`813e9dabba35c546a782852795e921bd325f3689`) содержит все три принятые правки.

- [x] F281/T025: новые подписи и переход к разделу Word работают, прежний
  DOCX скачивается без изменений.
- [x] F281/T027: видео, обложка, подписи и текстовая версия доступны; MP4
  поддерживает частичную загрузку и воспроизвёлся до конца в браузере.
- [x] F281/T029: обе даты редакции видны, совпадают с `Article.dateModified`;
  существующие учебные материалы сохранены.
- [x] G038, часть проверки: в рабочем Chrome список и две статьи помещаются
  в 320/390 CSS px. С клавиатуры открываются карточки, нужные разделы и
  форма входа с сохранённым адресом «Мои встречи». Дальний переход в протоколе
  завершается с заметной прокруткой; в режиме уменьшенного движения — сразу.

[Проверка опубликованных материалов](guide-release-validation-2026-11-10.md).
Приёмка этих изменений не закрывает общую редакционную проверку G038,
индексирование или коммерческие критерии.

## Исходное состояние входных маршрутов — 7 ноября

Владелец предоставил новую административную авторизацию для необходимого
чтения. Она исполнена: прежний отказ доступа к nginx снят, запрашивать
отчёт другой серверной задачи для этой описи больше не требуется.
[Свежая опись и ограничения](t098-ingress-observation-2026-11-07.md).

- [x] Получить привилегированную опись конфигурации на диске: nginx -T EXIT0,
  31 подключённый файл; сохранить выбранные контрольные суммы, три маршрута,
  пять mail SNI, слушатели и процессы. Пароль/полную конфигурацию не сохранять.
- [x] Проверить конкретное расхождение: special по-прежнему направлен на
  loopback443, там TCP отказ errno111; Xray слушает9433. Нынешние файлы и
  процессы не выданы за доказанное тождество загруженной конфигурации.
- [x] Проверить пять mail имён: обычный DNS на Mac отказал, Google Public DNS
  вернул NXDOMAIN для всех пяти; при явном общем адресе и настоящих SNI
  проверка TLS каждого имени дала hostname mismatch/code62. Это исходные
  отказы до каких-либо изменений этой задачи, а не принятая mail baseline.
- [x] 10.11 подтвердить отсутствие пяти имён на обоих авторитетных DNS и
  проверить, изменился ли операторский путь в `v2026.11.10.4`. Оба NS дают
  NXDOMAIN; опубликованный набор nginx не менялся.
  [Результат](t098-ingress-observation-2026-11-07.md#10-ноября-авторитетная-зона-и-текущий-выпуск).
- [x] 10.11 проверить TLS каждого из пяти имён напрямую на `10445`:
  сертификат не проходит проверку имени во всех пяти случаях.
  [Результат](t098-ingress-observation-2026-11-07.md#10-ноября-проверка-tls-напрямую-у-почтового-приёмника).
- [x] 10.11 проверить шесть TXT/SRV имён политики и автонастройки почты:
  ни на одном из двух авторитетных DNS эти записи не опубликованы.
  [Наблюдения и опись для оператора](t098-ingress-observation-2026-11-07.md#10-ноября-публикация-настроек-почтовых-клиентов).
- [x] В изоляции проверить настоящее VLESS/REALITY при восстановлении special:
  замена назначения на loopback9433 восстановила обмен через общий вход.
  Обмен сохранился на кандидате с 10447 и при возврате к исправленной схеме.
  [Четыре этапа и границы](t098-ingress-observation-2026-11-07.md#10-ноября-восстановление-special-проверено-с-настоящим-vlessreality-в-изоляции).
- [x] Подготовить для оператора одну правку special, контроль блокировки,
  проверку поколения и возврат. На стенде reload вернул 0 без смены
  поколения; затем проверены успешное применение и возврат.
  [Операторский порядок и доказательство](t098-special-operator-preflight-2026-11-10.md).
- [x] Изолированно проверить этап D: тот же образ, пересоздание только
  `rec-api`, сохранность соседней службы и явный возврат после ошибки
  `--wait`. Сверить влияние оболочки на точном Compose-файле выпуска.
  [Проверка и рабочие ворота](t098-api-env-rehearsal-2026-11-10.md).
- [x] Прочитать рабочую привязку файла блокировки и штатный закреплённый
  образ `rec-api`: `current-override` и `validate-override` прошли.
  Блокировку не захватывали, среду и контейнеры не меняли.
  [Снимок и границы](t098-api-env-rehearsal-2026-11-10.md#10-ноября-чтение-закреплённого-рабочего-образа).
- [ ] Подготовить допустимое восстановление special443/9433 и полного
  mail DNS/TLS в рамках существующей T098, затем принять исходную доступность
  и набор A–D/возврат. Не удалять реальные направления ради PASS.

Сервер/DNS/конфигурация не менялись, службы не перезапускались. T098/T113,
полное восстановление, измерение/T0 и три сообщения Product Radar открыты.
Аудит05.11 ниже остаётся историей; его ограничение доступа не повторять
как текущий факт. Статус цели отдельно ведётся через get_goal; опись не
означает достижение коммерческой цели.

## Состояние и аудит — 5 ноября (история)

**После принятого результата Postal выполнен повторный аудит препятствия.**
Три последовательных продолжения не дали нового принятого результата T098
или независимого законченного отчёта. Отсутствует необходимая свежая
привилегированная опись nginx; уже отправлен один запрос безопасного отчёта
из серверной задачи. [Текущий аудит](#аудит-препятствия--5-ноября)
поддерживает `blocked`, а не завершение цели. Авторитетный статус — `get_goal`.
Ниже сохранены принятые результаты05.11; они не отменяются остановкой:

- [x] Выбрать разрешённый существующий узел Karing `2brain-9433` и выполнить
  одну штатную Net Check. Клиент сообщил `connection succeeded`, DNS через
  текущий прокси успешен. Контекстное меню без открытия конфигурации показало
  `vless;kvn.2brain.pro;9433`. Это прямой9433, а не приёмка TCP443/REALITY T098.
  [Наблюдения и границы](karing-baseline-2026-11-05.md).
- [x] Применить недостающие точные14дней Google19.10–01.11 и прочитать
  готовый график/таблицы:0кликов/4показа/CTR0%/позиция3,3; только главная.
  Страны: Россия3показа, Украина1; таблица запросов сообщает «Нет данных».
  [Продолжение G061](search-measurement-2026-11-04.md#продолжение-5-ноября-точные14дней-приняты).
- [ ] Продолжить T098 с фактическим рабочим клиентом: разрешить различие
  прямого9433 и прежнего special→loopback443, принять полный исходный mail
  маршрут и допустимый переход/возврат. Наличие клиента больше не является
  прежним препятствием; публичный TCP443/REALITY ещё не принят.
- [ ] Прочитать текущий индекс остальных руководств и свежие Яндекс/Метрику.
  Результат по протоколу после единственного запроса 03.11 прочитан 10.11;
  новый запрос индексирования не нужен.

Первое чтение05.11 подтвердило зависимость API/worker ГРАФ от остановленного
Postal. **Новое чтение03:15UTC уже показало все четыре Postal running**:
их запуск произошёл03:01–03:03UTC вне этой задачи. Из обоих контейнеров
ГРАФ DNS/TCP кPostal успешны, GET `/` возвращает302; SMTP2525 отвечает
220/250/221 без письма. Stalwart сохраняет прежний запуск и healthy.
Это восстановленная сетевая доступность Postal, не миграция и не приёмка
доставки. [Факты и границы](server-cleanup-audit-2026-11-03.md#postal-снова-доступен--наблюдение-5-ноября).
Свежий запас корневой ФС402228719616/1880373706752байт=21,3909%, над20%
примерно26,15ГБ; полная restore/staging ёмкость ещё не принята.
T098/T113, измерение/T0 и три сообщения Product Radar остаются открытыми.

### Предыдущий аудит — 4 ноября

**Повторный аудит остановки:** после разрешения владельца самостоятельно
подключить Karing несколько последовательных продолжений не дали принятого
теста соединения. Документы и открытые окна не заменяют такой результат.
[Аудит оставшихся действий](#повторный-аудит-препятствий-после-проверки-karing)
поддерживает перевод цели в `blocked`, а не её завершение. Авторитетный
статус — `get_goal`; прежние сообщения об активной цели ниже являются историей.
Не повторять те же попытки от таймера без нового фактического входа.

**Актуальный приоритет — полностью закрыть T098 по решению владельца.
04.11 владелец разрешил запуск существующего Stalwart; запуск выполнен
в05:13:52UTC. В05:14:55UTC контейнер healthy, loopback10445 принимает TCP,
SMTP отвечает220/250 без отправки письма.** Это устраняет прежний отказ
приёмника, но не доказывает все пять внешних mail SNI и доставку.
Остаются настоящий REALITY baseline, полный почтовый маршрут и допустимый
порядок перехода T098. Запрос о запуске почты исполнен, повторять его не надо.
После нового ответа владельца найден запущенный Karing на текущем Mac,
версия1.2.24/build2709. Название клиента больше не ожидается;
[следующая проверка и границы](#karing--новый-вход-4-ноября).
[Результат и границы](server-cleanup-audit-2026-11-03.md#возобновление-stalwart--4-ноября).
Независимый G030 сохранён в `ac77842a3`; G061 начат04.11: Google за05.10–01.11
показывает0кликов/4показа, за26.10–01.11 —0кликов/2показа; только главная.
14дней, запросы/индекс,
свежие Яндекс/Метрика ещё не прочитаны; [частичный отчёт](search-measurement-2026-11-04.md).
Коммерческая цель не достигнута, ежедневное расписание сохраняется.
04.11 после нескольких проходов без новых доказательств выполнен свежий
[аудит препятствий](#аудит-продолжения--4-ноября): продолжение зависит
от действительных входов T098 и восстановления чтения кабинетов.

Ниже сохранены факты и история текущего этапа.

Продолжение после описи: [адресная классификация](platform-inventory-2026-11-03.md#адресная-классификация-после-описи)
подтвердила needrestart -m u, два --no-block delegate и дополнительный
apt CLI Upgrade hook. Полный цикл восстановления ещё не принят.
По новому поручению владельца выполнен [аудит освобождения места](server-cleanup-audit-2026-11-03.md):
копии ГРАФ442,94ГБ, отдельный BuildKit cache около99,90ГБ, default nonshared
около14,33ГБ. После точного предложения владелец выбрал сохранить
последние2комплекта (24,41ГБ); условные38занимают418,51ГБ.
[Список и незавершённые условия](backup-retention-proposal-2026-11-03.md):
удаления ещё нет, восстановление сохраняемых копий открыто.
Разрешённая очистка только отдельного кэша
завершенаEXIT0: BuildKit99,39ГБ; прирост доступного места100,35ГБ.
Сразу после очистки14:43UTC:351469719552байт/18,6915%.
После возобновления служб14:54UTC:349439811584байт/18,5835%;
до20% ещё26,63ГБ без дополнительной ёмкости восстановления.
246 image IDs и108 контейнеров
с их состояниями совпали до/после. Других удалений не было.

**Новое состояние после свежего поручения владельца:** цель активна,
административный доступ подтверждён; прежний blocked audit13:23UTC — история.
Ограниченная привилегированная опись получена13:37–13:45UTC. Снят барьер
доступа для этого чтения, но полнота T113, восстановление и ёмкость ещё
не приняты. [Факты, неизвестные и следующий адресный разбор](platform-inventory-2026-11-03.md).

- [x] Получить свежую разрешённую привилегированную опись: системные и пользовательские
  точки запуска, cron,14 таймеров и33 выбранные службы/таймера, менеджер UID1003,
  обработчики APT, блокировки, принадлежность файлов пакетам, журнал и расписания.
  Секреты и исходные закрытые команды не сохранялись; это сбор фактов,
  не приёмка всей платформы.
- [x] Выполнить разрешённую очистку только кэша отдельного сборщика и
  сравнить свободное место, image IDs и container IDs/состояния до/после.
  [Результат, границы и остальные кандидаты](server-cleanup-audit-2026-11-03.md#разрешённая-операция-и-проверка-после-неё).
- [x] Обнаружить отдельную остановку служб с14:11UTC до очистки, проверить
  отсутствие планового обслуживания с владельцем и возобновить прежние
  контейнеры под общей блокировкой. Root/live/ready снова200; это техническое
  восстановление доступности, не измерение/трафик/приёмка recovery F273.
- [x] Подготовить [точный вариант хранения копий](backup-retention-proposal-2026-11-03.md):
  первоначально7/33; владелец выбрал последние2/24,41ГБ. Условные
  38/418,51ГБ пока не удалялись, автоматическая ротация не включалась.
  Три новых комплекта прошли native verifier; их1687файлов/12,16ГБ
  хранилища в каждом прочитаны и совпали. Схемы0106/0107/0108 различаются,
  сохраняются0107/0108. Исходная полнота и настоящее восстановление не доказаны.
- [ ] После закрытия T098 и штатного выпуска проверяющего кода выполнить
  настоящее восстановление обоих актуальных сохраняемых комплектов:
  сверить байты восстановленных объектов, изоляцию и очистку собственных
  целей. Подключение readback к shell-сценарию уже принято локально:
  `78ae56fd52c1ee3cd4551d401487ee07b2df71a5`,165PASS, независимое scoped
  ревью PASS. Это ещё не выпущенный код и не восстановление рабочих копий;
  прежнее описание сценария без readback относится к опубликованной версии.
- [ ] Классифицировать конкретные оставшиеся cron/hooks/delegates, принять
  полный preflight, достаточную ёмкость и настоящее восстановление.
  Последний available349439811584байт/18,5835%, ниже20%.
  Аналитика/T0 и три разрешённые публикации Product Radar остаются открытыми.

03.11 авторизованная Search Console доступна во встроенном браузере.
Один отложенный живой тест протокола успешен: «URL доступен Google»,
сканирование и индексирование разрешены. Один запрос индексирования
принят: URL добавлен в приоритетную очередь сканирования. Это ещё не
индексирование и не трафик. Настройки локального браузера не менялись;
состояние блокировки Mac не устанавливалось. Публичный catalog по-прежнему
disabled/blocked. [Подтверждение и следующий шаг](search-measurement-2026-11-01.md#продолжение-3-ноября--запрос-индексирования-принят).

**Текущий шаг — принять рабочее измерение и один фиксированный T0.
Серверный v2026.11.01.3 завершён и опубликован; повторять его Full/CD не нужно.**
[Рабочая приёмка v3](release-v3-deployed-2026-11-01.md): source/tag/Release/deployed/runtime
`e447407328f63ab7102e18718b0be9f3a487f526`, Full41331078229 SUCCESS,
штатный CD и публикация PASS; опубликован17:41:56UTC. Рабочие стили и три
мобильных режима проверены; окно слияний явно освобождено. Измерение/T0
по-прежнему HOLD; после очистки и возобновления служб03.11:
349439811584байт/18,5835%, ниже20%. До минимального порога недостаёт
26,63ГБ ещё до дополнительного места для
восстановления. Прежние114,63ГБ относятся к замеру до очистки.
В замере03.11 до очистки прежнее предложение уменьшить ext4-резерв
до4ГиБ давало бы лишь18,76%; прогноз22,22% от31.10 устарел.
Текущий резерв заново не подтверждён; его изменение не разрешено.
[Новый расчёт и границы](server-space-2026-10-31.md#новый-замер-3-ноября-прежний-вариант-больше-не-достигает-20).
Следующая последовательность остаётся измерение → три разрешённых сообщения
Product Radar → проверенные внешние визиты/регистрации/продажи. Служебные
запросы не засчитываются. Последующее чтение завершённых периодов Метрики
описано ниже; принятого сквозного измерения по-прежнему нет.

Последующее чтение17:45UTC: кэш сборки не покрывает дефицит94,23ГБ до20%; очистки не было. Доступ к списку/обзору Метрики восстановился частично, но законченные7/14/28дней не приняты: период включал01.11, затем активное окно сменилось и управление остановлено. Нулевые сводные виджеты не считаются допустимым нулевым трафиком. [Факты и границы](measurement-baseline-2026-11-01.md#после-v3-предел-очистки-и-частичный-доступ-к-метрике--1745-utc).

Ниже сохранена история завершённого v2 и его прежних остановок.

- [x] Прочитать Метрику за завершённые7/14/28дней с подтверждением часового
  поясаGMT+03:00. За25–31.10 и18–31.10 зарегистрировано0визитов/нет данных;
  за04–31.10 —1прямой заход на главную с неизвестным происхождением.
  Это неполный учёт, допустимый внешний трафик не определён.
  [Отчёт, цели и границы фильтрации](measurement-baseline-2026-11-01.md#завершённые-периоды-метрики--повторное-чтение-1-ноября).
- [x] Прочитать Google Search Console за завершённые7/14/28дней:
  0кликов и2/4/4показа; за28дней только главная в таблице страниц,
  запросы недоступны. Два руководства просканированы28.10, пока не в индексе;
  карта успешно прочитана30.10,17обнаруженныхURL. Новых заявок не отправляли.
  [Отчёт и ограничения](search-measurement-2026-11-01.md).
  G061 остаётся на04.11, внешний трафик и продажи этим не подтверждены.
- [x] 03.11 один раз повторить живой тест протокола после ошибки01.11
  и остановки доступа02.11; проверить свежий статус и отсутствие видимого
  принятого запроса. Тест успешен, один запрос индексирования принят
  Google. Основание — Word-шаблон опубликован после обхода28.10.
  [Подтверждение очереди](search-measurement-2026-11-01.md#продолжение-3-ноября--запрос-индексирования-принят).
- [ ] По G061 04.11 проверить фактический индекс и законченные периоды;
  принятый запрос повторно не отправлять. Очередь не доказывает индекс,
  внешний трафик, регистрации или продажи.
- [ ] Принять внешний трафик, новые регистрации, первые результаты и оплаты:
  девять публичных целей Метрики этого не доказывают. «Не учитывать мои визиты»
  выключено; единичный прямой заход не засчитывается в цель. Прежняя проба
  sudo-n без авторизации завершаласьEXIT1. После свежего поручения03.11
  административный доступ подтверждён; остаются классификация найденных
  входов, достаточная ёмкость, полный preflight и настоящее восстановление.

Независимый редакционный шаг: [вход к Word-шаблону](word-template-entry-2026-11-01.md).
Проверено конкретное несоответствие оглавления опубликованному DOCX;
подготовлены три текстовых уточнения в отдельной F281-ветке. Существующие
HTML/example проверки2PASS и браузерные70сочетаний PASS. Независимое ревью
PASS,P1/P2=0; после переноса на актуальную основу проверки повторены3PASS.
Принят и штатно слит [PR #7891](https://github.com/yshishenya/graf/pull/7891),
source770eccd8/base d1ac5511/merge1d92f88e от18:07:04UTC. Три проверки
и общий валидатор до/после PASS, source/merge tree/parent PASS. Формулировки
приняты на рабочем сайте 10 ноября; трафик этим не подтверждён.

Следующий независимый шаг G039: готовое видео подключено к существующему
руководству протокола в [PR #7893](https://github.com/yshishenya/graf/pull/7893).
Source `ea43ebbc468e68c80a8436291e421b5c7e1362d0`, основа
`4625146710762f12fb2f854fbbd41d8900146b6b`. Локально13PASS, включая БД,
70 браузерных сочетаний, настоящее Play/Pause без JavaScript, отсутствие
запроса MP4 до Play, перемотку,6 полных подписей и настоящий StaticFiles
MIME/Range206. Требования и код независимо приняты,P1/P2=0; общие стили,
прежний текст, metadata/H1 и DOCX сохранены. Три обязательные проверки и
общий валидатор до/после защищённого слияния PASS; merge
`416e62fc16b31642a4ca2f3194f67c10a4c55bfd` от19:20:20UTC. Source/merge
tree и parent PASS. Видео принято на рабочем сайте 10 ноября в общем
выпуске. [Отчёт о выпуске](guide-release-validation-2026-11-10.md).

[PR #7878](https://github.com/yshishenya/graf/pull/7878) принят на точном
source `5639f1e32a84d89c04bcaf724a0618d5a0770195` и слит12:43:35UTC в
`8d189785be2b5dca00beb1677cd346cee592231f`. Три обязательные проверки и
общий валидатор до/после слияния PASS. Это ещё не рабочее включение измерения.

Независимое ревью подготовки v2026.11.01.2 обнаружило потерю ошибки отката
БД. Исправление F211/T116 сохранено в [PR #7881](https://github.com/yshishenya/graf/pull/7881),
source `745f28853babffb5b2349e3ccad9da9f9ff06580`: настоящий RED4FAIL/1PASS,
GREEN readiness85PASS и связанные95PASS без пропусков; независимые требования,
review/converge PASS. Три обязательные проверки и общий валидатор до/после
защищённого слияния PASS; merge `3d3cb6aea119795492ddaa4ef8455374e61ddd5d`
от 13:25:21 UTC. T116 принята по этой границе; общая #6989 остаётся открытой.

- [x] Принять подготовку F140/F211/F273 в
  [PR #7882](https://github.com/yshishenya/graf/pull/7882): source
  `36af295f0eb04e2831bf04eba61ae12cf7bbeb42`, защищённый merge
  `9605d29340d296a7dc1ea9cb0f02646b04ad9592` от 13:31:50 UTC.
  Три обязательные проверки и общий валидатор до/после PASS. Ограничения
  миграции 0108 и выключенной аналитики сохранены.
- [x] Независимо прочитать полный итоговый diff подготовки: P1/P2 — 0,
  обязательных исправлений нет;
  [отчёт](release-v2-metadata-independent-review-2026-11-01.md).
  Это отдельная проверка метаданных, а не приёмка рабочего выпуска.
- [x] Заморозить состав `train-20261101T133354Z-9605d29340d2` и кандидат
  `rc-20261101T133433Z-a2f5d3dfd2d2` на чистой master. Один matching draft
  v2026.11.01.2, ID 430605508, содержит честные pending notes на точном source.
- [x] Дочитать единственный [Full 41311924603](https://github.com/yshishenya/graf/actions/runs/41311924603):
  окончательный FAILURE,10 тестовых отказов, driver57143 EXIT1.
  Кандидат abandoned; CD и публикации v2 нет. Окно слияний явно освобождено,
  соседняя задача подтвердила получение. Повторный Full не запускался.
- [x] Причинно разобрать отказы: прежние ожидания интерфейса согласия,
  отсутствующая учебная категория хранения, прежний relay-запрос без принятого
  серверного выбора и двойной загрузчик на входе/регистрации.
  [Доказательства и чекбоксы исправления](release-v2-full-failure-2026-11-01.md).
- [x] Сверить неизменные требования T106 с действующим requirements gate6/0
  и analyze C/H/M0; сохранить все восемь закреплённых хешей и четыре общих.
- [x] Исправить четыре причины в `codex/f273-consent-contracts-20261101`
  на основе `ad65b8f5dbbe8ff1ccceb998823e1ded203af965`: один loader, актуальные
  проверки отказа, учебная категория хранения и настоящее API-согласие FR058.
  Общий профиль56PASS; затем полный integration-модуль4PASS с одним новым
  сценарием (всего57 различных проверок), без пропусков. Ruff/bash/fragments/
  governance/diff PASS. Временные контейнеры очищены.
- [x] Принять независимое source review исправления: PASS, P1/P2=0,
  checklist6/0. Отдельный отчёт `public-consent-regressions-review-20261101.md`
  прочитан; SHA25621f35fb0f6c0c6b7088d45ab4de09e2c8d9d5d26eb3f1c1deb505c0ffde347d1.
- [x] Сохранить и открыть [PR #7883](https://github.com/yshishenya/graf/pull/7883),
  source `fa38ba1773514955f6fcf82aa0c8cbef2a99a473`, base ad65b8f5.
  Метаданные проверены локально, PR прикреплён к текущей задаче.
- [x] Принять три обязательные проверки точного head/base и common validator
  до/после защищённого squash #7883: merge
  `af04214f992d3e0d00a4be0f8fc1fb020ff12220`,14:45:19 UTC. Governance41314839831,
  native41314839718 и актуальная metadata41317647509 SUCCESS; изменение
  описания переиспользовало прежние доказательства кода без повторного прогона.
  GitHub Code Review source завершён без замечаний. Security Review не
  завершился из-за лимита аккаунта и не считается PASS; оплачиваемые проверки
  не включались. Независимое source review сохранено отдельно.
- [x] Согласовать новое непрерывное окно без слияний с соседней задачей:
  оно явно подтверждено, её #7884 ожидает и в текущую попытку не включается.
- [x] Независимо принять обновлённую подготовку F140/F211/F263/F273:
  P1/P2=0, [отчёт](release-v2-consent-metadata-review-2026-11-01.md) прочитан,
  SHA256d6ad2a8d23885a3a53e56162de87d6d54baede1a1684a9fff8b5028d68eddae9.
  Редактура объединения F273 сохранила ограничения0108/T0/HOLD;
  F140/F211/F263 побайтово сохранены. Штатная подготовка/процесс/governance/diff
  PASS; прежний ignored pointer обновлён после диагностической остановки.
- [x] Commit/push подготовки `5f7ce8b6b83046f5edf2a413befc80347b23efe0`,
  [PR #7885](https://github.com/yshishenya/graf/pull/7885), body validation PASS,
  PR прикреплён. Это только журнал/архивы, код продукта не менялся.
- [x] Принять exact-SHA/base проверки подготовки #7885 и common validator
  до/после protected merge: source5f7ce8b6, baseaf04214f, merge
  `e2cb26bead913c076a443c8c0085935400fb81bc` от14:59:23UTC. Актуальные
  governance41318565052/native41318565061/metadata41318565414 SUCCESS;
  source proofs41318271214/41318271215 приняты общим валидатором.
  Старый metadata41318271431 FAILURE сохранён: feature identity должен
  соответствовать изменённым путям F263/F273; полный состав F140/F211/F263/F273
  сохранён отдельно. Исправлены только title/body, source не менялся.
- [x] Обновить существующий draft ID430605508 на окончательный source e2cb26be
  и честные pending notes. Точные target/body/assets/draft readback PASS,
  `gh release view` видит совпадающий черновик; дубля нет.
- [x] После защищённого слияния подготовки заморозить новый train
  `train-20261101T150010Z-e2cb26bead91` и кандидат
  `rc-20261101T150101Z-f9ad6ca2fcf9`. Штатная проверка состава7PR PASS,
  включает #7880/F263, исключает #7884. История прежнего отказа сохранена.
- [x] Принять единственный новый
  [Full41319041634](https://github.com/yshishenya/graf/actions/runs/41319041634).
  Все компоненты и общий итог SUCCESS; driver9055 завершился EXIT0 после
  decision/dry-run. Единственный полный прогон длился725с. Старый отказ
  другого кандидата сохранён и не перезапускался.
- [x] После настоящего CD проверить рабочую версию, миграцию, публичные URL
  и сохранность pkg/appcast; заменить pending notes реальными результатами,
  опубликовать выпуск и сверить tag/source/runtime/attestation. Явно освободить
  окно слияний соседней задаче: сообщение отправлено после публикации.
  CD2699 EXIT0/deploy_result=pass, миграция0108/smoke/final readiness PASS;
  публикация84256 EXIT0. Exact source/tag/Release target/runtime image
  `e2cb26bead913c076a443c8c0085935400fb81bc`. Опубликован15:19:34UTC;
  [доказательства и открытые ограничения](release-v2-deployed-2026-11-01.md).
- [ ] Отдельно принять измерение и один фиксированный T0; только затем
  отправить ровно три уже разрешённых сообщения Product Radar.

Следующий порядок: фактические доступ/ёмкость/полное восстановление →
приёмка измерения и фиксированного T0 → три согласованных сообщения Product
Radar → законченные периоды и внешние визиты/регистрации/оплаты. Подробные
ограничения и история отказов сохранены. Выпуск не считается трафиком или
продажами; Mac остаётся заблокированным, новых достоверных чисел нет.

Последняя сверка — **12:41 по Стамбулу (09:41 UTC)**: точная ссылка Product
Radar и опубликованный Word проверены, официальная форма рубрики прочитана
повторно. [Пакет и пределы проверки](productradar-final-package-2026-10-31.md#повторная-подготовка--1-ноября-1241-по-стамбулу).
Измерение остаётся выключенным; Google SEO API не настроен. Кабинет Метрики
прочитан лишь частично до блокировки Mac: сводные виджеты не приняты за
согласованный отчёт, чисел трафика из них не переносим. Независимая повторная
проверка ограниченного восстановления публичной Метрики после #7857 завершена:
узкий серверный срез T106 можно продолжать отдельно от полного T113, однако
опрос из браузера не закрывает самостоятельные передачи SDK и не добавляется.
В **12:49 по Стамбулу** [снимок настроек приложения](public-counter-diagnosis-2026-10-31.md#новый-снимок-после-выпуска--1-ноября-1249-по-стамбулу)
подтвердил ещё недоступный реестр оснований и replay flag=true; смены одной
даты недостаточно. Индивидуальный отзыв в существующем server relay уже
реализован и слит в #7878; его рабочая проверка после нового выпуска,
T113/T0 и Product Radar остаются открытыми.

**Прежняя принятая основа перед v2:** [v2026.11.01.1](https://github.com/yshishenya/graf/releases/tag/v2026.11.01.1)
опубликован и принят на рабочем сервере. Word-шаблон доступен из руководства.
Полный прогон, резервная копия, штатная выкладка, все 17 публичных страниц
и сохранность установщика/ленты обновлений проверены. Измерение/T0 ещё
не принято; сообщения Product Radar не отправлены, коммерческие критерии открыты.

- [x] Получить текущий безопасный снимок public Settings без изменения сервера:
  подтверждены stale revision, недоступный реестр оснований и replay flag=true.
  Проверены обе прежние поверхности `/` и `/download`;
  [результат и пределы](public-counter-diagnosis-2026-10-31.md#новый-снимок-после-выпуска--1-ноября-1249-по-стамбулу).
- [x] Независимо уточнить границу восстановления публичного счётчика после
  выпуска. [Итог](public-counter-release-review-2026-11-01.md#завершающее-уточнение-направления-t106-01112026):
  не добавлять опрос, который не закрывает самостоятельные передачи SDK.
- [x] В существующей T106 конкретизировать и локально проверить серверный
  приём индивидуального отзыва с существующим server relay: прежнее разрешение
  и отложенное событие не обходят принятый отзыв. Требования, независимый
  checklist/analyze, связь с задачей и ревью реализации приняты. Код в PR #7878;
  рабочее включение и полный T113 остаются отдельными открытыми шагами.
- [x] Повторно проверить все 17 URL опубликованной карты сайта: 200 без
  перенаправлений, по одному H1, непустые title и самостоятельные canonical;
  запрета индексации в проверенных полях нет. [Снимок 01:53 UTC](measurement-baseline-2026-11-01.md#последняя-проверка-доступности--0153-utc).
  Рабочий catalog по-прежнему blocked/disabled, Mac locked. SSH позднее
  восстановился, но sudo -n недоступен; подробности ниже. Это не прирост
  трафика. #7861/#7864 уже приняты; просьба разблокировать Mac отправлена один раз.
- [x] Принять исправление отзыва согласия с настоящим SDK в PR #7857;
  merge `ca02e2cf9bb4d761cc1d24bde230a8071c078361`, обязательные проверки PASS.
  Рабочая версия сайта этим слиянием не обновлена.
- [x] Уточнить фактические APT callers для T113:
  [ограниченное исследование](../../specs/273-paid-traffic-analytics/validation/t113-apt-callers-20261101.md).
  Условная ветвь прямого dpkg требует доказательства недостижимости либо
  защиты всего входа; исполнения ветви на рабочем сервере не наблюдали.
- [ ] Закончить конечный проект J1 и независимую проверку до кода T113;
  обеспечить чтение фактических закрытых scheduler roots штатным оператором.
  Проба `sudo -n true` требует пароль; один интерактивный вход для
  чтения 01.11 отвергнут аутентификацией и остановлен без повтора.
  Подходящий привилегированный путь чтения не подтверждён. Общий HOLD не снят.
  Независимо принят только принцип долговечного запрета готовности при
  незавершённом обслуживании: смерть родителя не снимает запрет. Точная схема,
  завершение процессов и возврат в рабочее состояние ещё требуют проверки;
  [разбор и конечный список наблюдений](../../specs/273-paid-traffic-analytics/validation/t113-platform-trust-review-20261031.md#дополнение-01112026-durable-maintenance-pending-и-смерть-родителя).
  Повторно изучать уже закреплённые исходники ОС без нового конкретного входа
  не требуется; следующий необходимый шаг — фактические настройки установки.
- [x] Проверить защищённое слияние [PR #7860](https://github.com/yshishenya/graf/pull/7860)
  в `208e0aee20629c0770ad6ce0457fc1ebfcb6a631`: три обязательные проверки и
  общий валидатор до/после PASS. Этот PR проверил модель root/native;
  фактическую подготовку серверного окружения он не исполнял.
- [x] Устранить фактический отказ подготовки CI в
  [PR #7863](https://github.com/yshishenya/graf/pull/7863): source
  `e977e4cb7536e87f9927be6385dc83aeb55e6d1f`, merge
  `724a937507b42f10f3c0e45e38c72166a3cd549f` от 01.11, 01:29:15 UTC.
  Настоящий Prepare, три обязательные проверки и общий валидатор до/после
  защищённого слияния PASS. Неизвестные ключи/небезопасные root/usr и ошибки
  остаются отказами; история неуспешных запусков сохранена в отчёте.
- [x] Сверить принятые T112–T114 и issue #7859: документальный
  [PR #7865](https://github.com/yshishenya/graf/pull/7865) слит в
  `aab1387785e1fc430de150ffa9cae2e5e6dc97a7`, общий валидатор до/после PASS.
  Закрывающий комментарий проверен с GitHub; #7859 закрыта как completed.
- [x] Принять последовательные PR #7861/#7864 оплаты и подготовку
  [PR #7866](https://github.com/yshishenya/graf/pull/7866): окончательный
  master `e4762f64ba7bab08e2a06f51a15bf370d30d3295`, общий валидатор до/после
  каждого слияния PASS. Подготовлен серверный CalVer `2026.11.01.1`,
  архив 11 фрагментов; границы приложения, аналитики и миграции сохранены.
- [x] Принять доподготовку [PR #7871](https://github.com/yshishenya/graf/pull/7871):
  source `732033b3759b26d8ae99081e2ac02c4d01a56e45`, проверенная основа
  `6cac29f987b9c2604d7aa6ce841bb202549b5254`; обязательные проверки и общий
  валидатор до/после PASS. Защищённый merge
  `17e7dc8299bfb83e084fde7ebca78ba876bcdb07`, 03:42:07 UTC.
- [x] Принять последовательные документальные PR #7868/#7872/#7870/#7867:
  согласованная задача подтвердила обязательные проверки до/после каждого
  merge и master `125b51042ff39a1a7b1d4d051ce2503ea8d1250c`.
  Повторный штатный prepare-release PASS и не изменил выпускные метаданные;
  дополнительный PR подготовки не требуется.
- [x] Дочитать единственный Full41273275580: итог FAILURE, driver EXIT1,
  candidate abandoned; CD/публикации нет. Восемь postgres shards, static
  и macOS PASS. Окно125b освобождено, сосед уведомлён.
- [x] Детерминированно воспроизвести ложный отказ inventory:51 предшествующий
  workspace, исходный test assert0==1,1failed/3.82s, cleanupPASS.
  Независимое ревью требований F211/T115:3/0 PASS; issue #7873.
- [x] Принять узкую правку T115: [PR #7874](https://github.com/yshishenya/graf/pull/7874)
  source `0d22863abeefdb632477799747cb2849af595b46`, merge
  `cc7d47cb67cdebdff4ecd79be49abcf2c6f2fa6e`; три обязательные проверки
  и общий валидатор до/после PASS. Тот же wrapper: GREEN1passed/3.90s;
  весь профиль33passed/0skipped/18.30s, cleanupPASS, независимое ревью принято.
- [x] Принять подготовку [PR #7876](https://github.com/yshishenya/graf/pull/7876)
  на основе принятого #7875: source `62db5187245ba3535c529ad3a0c74ac291dda80b`,
  base `31785b570311f27bf2ccc5ed16f24836bcb657b5`, merge
  `d7d87beec52a8f71b36cf53eca30dd31158eb643`; три проверки и общий
  валидатор до/после PASS. Сохранены прежние заметки и все6 целых ограничений
  F211; F206 архивирован без изменения. Новый состав содержит12 фич.
- [x] Принять полный состав:61 PR/12 фич, строгая проверка всех PR PASS.
  Состав `train-20261101T051512Z-d7d87beec52a`, кандидат
  `rc-20261101T052055Z-4c20f326ece6`; train/candidate validate --current PASS.
- [x] Принять единственный новый [Full41276607334](https://github.com/yshishenya/graf/actions/runs/41276607334)
  на `d7d87beec52a8f71b36cf53eca30dd31158eb643`: все компоненты и
  итоговый aggregate PASS, skipped_gates пуст, driver EXIT0,785 секунд.
  Запущен штатный decide/CD; рабочая приёмка и публикация ещё впереди.
  Пауза новых слияний подтверждена соседней задачей; draft обновлён на
  окончательный SHA, pending notes прочитаны обратно. Ниже сохранена история
  подготовки source `125b51042ff39a1a7b1d4d051ce2503ea8d1250c`:
  GitHub Actions endpoint восстановился: 04:11:25 UTC, HTTP 200,
  core remaining 4927/5000. В прежнем driver обнаружено ограничение
  `gh pr list --limit 50`; весь диапазон после stable содержит 62 коммита
  первой родительской цепочки и предварительно 58 PR. Проход с неполным
  списком остановлен EXIT143 до состава/кандидата/Full.
  Запущен один документированный `release-candidate.sh train-freeze` с полным
  списком: существующий строгий валидатор самостоятельно проверяет диапазон,
  каждый PR и равенство состава. Расширенная предварительная выборка сама
  по себе не является приёмкой. Код и защитные проверки не меняются.
  Строгая проверка всех 58 PR PASS; закреплён состав `train-20261101T042330Z-125b51042ff3`
  и связанный кандидат `rc-20261101T042905Z-e980dd0d1ef7`. Проверки неизменности PASS.
  Запущен один Full через `--from ci`; второй verifier/Full не запускать.
  После принятого Full нужны dry-run и штатная выкладка.
  Draft `v2026.11.01.1` на новой основе содержит честные
  pending notes с проверенным обратным чтением; рабочего выпуска ещё нет.
  Соседняя задача подтвердила новое окно без слияний. Этот чат остаётся
  единственным оператором Full/CD; окно освобождается отдельным сообщением
  после фактического завершения или остановки.
- [x] Воспроизвести и локально устранить три отказа public scope/provider
  smoke: 53 и 36 проверок прошли, независимая проверка 5/0; защиты сохранены.
  Коммит `86f63bf6863f0fb2c2d5361eec80936401a56053` отправлен отдельной веткой;
  [результаты и границы](measurement-baseline-2026-11-01.md#три-отказа-проверки-устранены-локально--0301-utc).
  [PR #7869](https://github.com/yshishenya/graf/pull/7869) принят: три проверки
  и общий валидатор до/после PASS, защищённый merge
  `6cac29f987b9c2604d7aa6ce841bb202549b5254`, 03:36:20 UTC.
  Новый общий выпуск ещё впереди.
- [ ] Принять полный backup/restore и достаточное место. Последний нижний
  дефицит 81,72 ГБ после очистки старого кэша сборки и по прежнему набору объектов
  не является верхним безопасным бюджетом. Последний снимок всех постоянных
  файловых систем: доступно 331,68 ГБ / 17,64%, отдельного тома для копий нет;
  порог 20% не достигнут. Данные/образы не удалялись; F211 сам по себе
  не снимает эти ограничения измерения. После CD на корневой ФС доступно
  около308,02 ГБ/16,38%; порог20% по-прежнему не достигнут.
- [x] Принять штатный выпуск v2026.11.01.1 на source
  `d7d87beec52a8f71b36cf53eca30dd31158eb643`: Full41276607334 PASS,
  dry-run/backup/CD PASS, runtime SHA совпадает, публичные проверки PASS.
  Выпуск опубликован 05:44:02 UTC; финальные заметки прочитаны обратно,
  подтверждение публикации принято. Окно без слияний освобождено.
- [ ] Принять рабочее измерение и один фиксированный T0; затем повторно
  проверить правила, дубли и ссылку и отправить ровно три уже разрешённых
  сообщения Product Radar. Повторное разрешение не требуется.
- [ ] После семи завершённых дней сопоставить реальные внешние переходы,
  новые регистрации и оплаты с M01–M03/AC01–AC06. Прирост пока не подтверждён.

## 1. Цель и критерии приёмки

**Коммерческая цель:** за 90 дней получить не менее **3 первых оплат от 3 новых внешних клиентов**, пришедших из бесплатных источников, и воспроизводимый способ привлечения, который можно продолжать. Это рабочая цель эксперимента, а не прогноз или обещание. Прежний план от 16 октября хранится в истории Git; цели ниже заменяют его ориентиры, не меняя исторические результаты.

### Текущее направление с 31 октября

Владелец исключил личные приглашения конкретным людям. Привлечение строим
через доступные всем страницы и публикации, которые могут приводить новых
посетителей повторно. Поиск контактов и личные сообщения больше не выполняем.
Прежние черновики приглашений сняты с исполнения, люди не приглашены.

**Ближайший результат:** первые 25 подтверждённых целевых внешних визитов
за любые семь завершённых дней и минимум 3 новых внешних регистрации из
этих источников. Это промежуточная цель, а не замена AC01–AC06.
**Цель масштаба к 19.01.2027:** 300 целевых визитов и 20 новых внешних
регистраций за последние 28 завершённых дней, при сохранении цели 3 оплаты.
Цифры — критерии эксперимента при бюджете 0 ₽, не прогноз.

- [ ] **M01 · Трафик начался.** 25 допустимых визитов за 7 завершённых дней;
  хотя бы один источник дал визиты в два разных дня. Собственные проверки,
  боты и повторы технических запросов исключены. Источник/период сохранены.
- [ ] **M02 · Первые лиды.** 3 новых внешних регистрации с проверенным источником
  за те же 7 завершённых дней, что и M01, после принятого T0. Скачивание,
  чтение, комментарий и намерение купить регистрацией не считаются. Старый
  аккаунт не считается новым лидом.
- [ ] **M03 · Масштаб.** 300 допустимых визитов и 20 новых внешних регистраций
  за 28 дней к 19.01.2027; оплаты и первые результаты приняты по AC01/AC04.

Поисковые клики оцениваем независимо через Search Console и Вебмастер.
Работы над содержанием и проверкой разрешённых публичных форматов идут
параллельно F273. Полная аналитика до оплаты остаётся обязательной для её
приёмки, но не запрещает подготовку полезного материала или отдельный
проверяемый отчёт поисковика. Недоступное измерение не заменяем числом 0.
Публичная публикация от имени владельца требует конкретного поручения;
разрешение на личную рассылку не запрашиваем.

30.10 владелец принял **один фиксированный T0 для новых аккаунтов**. В AC01/AC04
новый аккаунт создан строго после T0 по серверному времени; для активации нужна
новая запись, принятая после T0, готовый непустой результат и его видимое
открытие владельцем. T0 фиксируется после проверки готовности под общим
барьером и ещё не установлен. После сбоя или восстановления он не сдвигается.
Старые/служебные/неизвестные аккаунты и неполная история показаны отдельно;
проверки удаления, оснований, доступа и восстановления сохраняются. Дата
19.01.2027 и цель 3 оплаты не переносятся. Несколько аккаунтов одного клиента
не равны нескольким новым клиентам.

### Приёмка результата продвижения

- [ ] **AC01 — Продажи.** Не менее 3 новых платящих клиентов с подтверждённой оплатой в рабочем платёжном учёте. Исключены владелец, сотрудники, служебные аккаунты, тестовые операции, бесплатные выдачи и полностью возвращённые платежи. Дата оплаты и сумма после возвратов подтверждены; повторные оплаты одного клиента не увеличивают число новых клиентов.
- [ ] **AC02 — Привлечение.** За последние завершённые 28 дней к дню 90 — не менее 100 целевых визитов из бесплатного поиска и внешних материалов после проверки счётчика и фильтров. Сессии не складываются с кликами поисковых кабинетов или серверными HTTP-запросами. Боты и собственные проверки исключены; неизвестная доля показана отдельно.
- [ ] **AC03 — Поиск.** Не менее 30 подтверждённых небрендовых кликов за те же 28 дней по доступным строкам запросов Google и Яндекса. Отчёты поисковиков представлены раздельно; скрытые запросы не объявлены небрендовыми. Общие клики дополнительно показаны отдельно.
- [ ] **AC04 — Первое использование.** Не менее 10 новых внешних аккаунтов из бесплатных источников получили первую успешно обработанную запись и открыли результат. Отдельно собрана обратная связь о пригодности результата минимум по 3 случаям; обработка сама по себе не называется доказанной пользой.
- [ ] **AC05 — Связь источника с результатом.** У каждой из 3 засчитанных продаж есть допустимая проверенная связь с бесплатным источником. Самоотчёт клиента, если используется, помечен отдельно от технической атрибуции. Неизвестные источники не распределяются предположением по IP или близости времени.
- [ ] **AC06 — Повторяемость.** Хотя бы один источник дал целевые визиты в двух разных завершённых неделях; есть инструкция продолжения, фактические трудозатраты и хотя бы одна подтверждённая активация из него. Один вирусный всплеск не объявлен устойчивым каналом.

Итоговая приёмка включает M01–M03 и AC01–AC06. Порог AC02 проверяет визиты
из бесплатного поиска и внешних материалов, а M03 сохраняет целевые 300 визитов
и 20 новых внешних регистраций за 28 дней. На 28/56/90-й день разбираем причину
отклонения и меняем гипотезу. Число страниц, PR и размещений цели не закрывает.

### Приёмка качества выполненных работ

- [ ] **Q01.** Закрыты все применимые обязательные P0/P1 текущего этапа; по зависимостям от пользователя, площадки и времени указаны точные причины и следующее действие.
- [ ] **Q02.** Измерение прошло проверку допустимого источника, согласия/отзыва, успешной обработки, оплаты, ошибок доставки и повторов без дублей; синтетические проверки отделены от клиентов.
- [ ] **Q03.** Опубликованные изменения имеют проверенную версию, обязательные проверки проекта и публичное чтение после выпуска. Непроверенных обещаний о платформах, точности, скорости и клиентах нет.
- [ ] **Q04.** У каждой опубликованной страницы и внешнего материала есть задача человека, основной URL, действие к продукту, правило измерения и дата повторной оценки.
- [ ] **Q05.** На финальной проверке нет известных неисправленных критических/высоких дефектов в пределах выполненного среза; каждый существенный комментарий разобран по доказательствам. При требовании независимого ревью проектом проверяющий не совпадает с исполнителем.
- [ ] **Q06.** В двух последовательных оценках завершённых периодов выполнены все обоснованные улучшения с высоким ожидаемым эффектом; следующие эксперименты ранжированы по данным. Это критерий достаточного качества этапа, а не утверждение, что улучшение сайта вообще невозможно.

## 2. Подтверждённая исходная точка

Свежий снимок 27.10.2026: [measurement-baseline-2026-10-27.md](measurement-baseline-2026-10-27.md): Google Web28.09–25.10 —0 кликов/3 показа только главной; индекс на23.10 —5 URL, обе инструкции среди просканированных без индекса. Noindex относится к форме входа. Метрика28.09–27.10 —1 прямой визит при непроверенной полноте охвата. Это не доказательство роста. Предыдущий снимок22.10: [measurement-baseline-2026-10-22.md](measurement-baseline-2026-10-22.md). Таблица ниже сохраняет исходную точку 21.10: [measurement-baseline-2026-10-21.md](measurement-baseline-2026-10-21.md). Исторические материалы: [аудит 16 октября](audit-2026-10-16.md), [проверка измерения](measurement-recheck-2026-10-16.md), [журнал продвижения](promotion-execution-2026-10-16.md).

| Показатель | Наблюдение | Что из него можно заключить |
|---|---|---|
| Google Web, 21.09–18.10 | 0 кликов, 1 показ; строка главной | Подтверждённого поискового притока пока нет |
| Карта сайта Google | Успешно обработана 21.10, 17 адресов | Обнаружение адресов, а не включение всех в индекс |
| `/transcription` и Zoom-инструкция | Просканированы 16.10, пока вне индекса; получение и indexability успешны | Технический запрет не обнаружен; нужны полезность, связи и последующая оценка |
| Общий отчёт индекса | 2 в индексе / 13 вне; обновлён 12.10 | Устаревший снимок; новые страницы проверять отдельно |
| Метрика, 12–18.10 | 1 визит / 1 посетитель / 1 просмотр главной; direct | Часть измерения, не полный трафик и не подтверждённый внешний человек |
| Цели Метрики | 9 целей лендинга/скачивания; регистрации и оплаты нет | Счётчик не даёт принятой воронки до продажи |
| Продуктовая аналитика | `enabled=false`, `provider_mode=disabled`, readiness blocked | Сквозное измерение не принято; отдельный обезличенный счётчик существует |
| Исключение собственных посещений | `TWOBRAIN_PRODUCT_ANALYTICS_INTERNAL_HOSTS` пуст | Категория external может включать наши проверки |
| TenChat | Один согласованный материал опубликован 19.10 | Публикация подтверждена; внешний охват/переходы/продажи пока не доказаны |

## 3. Границы и порядок работы

- Основная страница сохраняет утверждённый смысл и первый экран. Изменения цен, оплаты, записи, входа и приватности ведутся через соответствующие проектные задачи.
- Владелец разрешил сохранять IP и разрешённую продуктовую аналитику **без удаления по возрасту**, с удалением по отдельному решению или обязательному требованию. Это решение проверяется отдельно от его фактической реализации, правового основания и раскрытия. IP не переносится в обезличенные бакеты и не является единственным способом связывания людей.
- Пароли, ключи, токены, cookies и содержимое частных встреч не попадают в маркетинговую аналитику, планы и отчёты. Публичные примеры используют учебные данные. Синтетический диалог не выдаётся за результат ГРАФ или отзыв клиента.
- Telegram-канал владельца исключён. Новые письма, публикации и обращения от имени владельца выполняются по конкретному прямому поручению после готового текста, адресата и проверки правил; прошлые разовые разрешения не расширяются.
- Каталоги: не более 10% времени продвижения и 30 минут на одну бесплатную карточку. Не покупаем ссылки, не создаём массовые аккаунты, не рассылаем одинаковые обращения.
- Подготовка/редактура/проверки идут сейчас. Индексация, ответы площадок и зрелые когорты требуют времени; до их наступления выполняются независимые следующие пункты.
- Этот план — маркетинговый список действий. Реализация кода ведётся в `specs/<feature>/tasks.md`; этот документ не заменяет Spec Kit и не позволяет самому отмечать reviewer-owned чеклисты. Новая фича не создаётся ради плана.

## 4. Порядок исполнения и контрольные даты

| Этап | Срок | Обязательный результат |
|---|---|---|
| 0. Организация и исходная точка | 21.10 | План, определения метрик, проверенные исходные числа, ближайшие действия |
| 1. Измерение и доступность | 21–28.10 | Разобраны препятствия воронки, выполнены доступные исправления, проверены индексируемые входы |
| 2. Доказательство пользы и распространение | 22.10–04.11 | Два сильных существующих материала, демонстрация, подготовленная публичная публикация |
| 3. Проверка спроса | 29.10–18.11 | Первое сопоставимое окно, решения по страницам/каналам, улучшение первой обработки |
| 4. Повторение работающего | 19.11–16.12 | Только обоснованные новые материалы, повторный канал, когорта возврата |
| 5. Коммерческая приёмка | 17.12–19.01 | Итог AC01–AC06, экономика трудозатрат, план следующего цикла |

Контрольные даты от старта: **28.10, 04.11, 18.11, 16.12, 19.01**. Дата начала надёжного измерения воронки фиксируется отдельно и не переносит автоматически коммерческий срок.

## 5. Этап 0 — Организация и исходные данные

- [x] **G001 · P0.** Зафиксировать аудиторию, бюджет, цель и измеримые критерии — разделы 1–4; подтверждённые решения владельца из текущего диалога.
- [x] **G002 · P0.** Снять текущие Search Console, Метрику, readiness и обезличенные агрегаты без частных данных — снимок 21.10 и исходные SQL/JSON текущей проверки.
- [x] **G003 · P0.** Различить HTTP-запросы, сессии, пользователей, действия, активации и оплаты; unknown не заменять нулём — раздел 10.
- [x] **G004 · P0.** Сохранить состояние опубликованного Zoom-исправления — новый текст подтверждён на сайте 21.10; прежнее «ожидает выпуска» отменено как текущий статус.
- [x] **G005 · P1.** Проверить план: 67 уникальных пунктов, AC01–AC06/Q01–Q06, сроки, зависимости, относительные ссылки и смысл каждой отметки проверены 21.10; непроверенные публикации и коммерческие результаты остаются открытыми. Состояние после проверки — в журнале раздела 13.

## 6. Этап 1 — Метрики и техническая основа

### 6.1. Достоверное измерение

- [ ] **G010 · P0 · F273 T098 · частично.** 22.10 полный разбор установленной nginx-конфигурации — 30/30 файлов; изолированная сетевая матрица — 14/14 и независимое ревью PASS. Проверены подмена заголовков, HTTPS, соседи обеих сетей, смена посредника и запись → отчёт. Рабочий host→container peer наблюдался и не входит в текущее доверие; конфигурация активных workers и безопасное рабочее доверие ещё не приняты. [Доказательства и границы](../../specs/273-paid-traffic-analytics/validation/t098-implementation-2026-10-22.md). 27.10 код доставлен в v2026.10.27.1; повторное наблюдение подтвердило peer вне доверия и HTTP-переход со слешем. Дополнительно подтверждена потеря IP ещё на SNI443→loopback10444; [снимок27.10](measurement-ingress-2026-10-27.md). Далее: решение для полного ingress, его проверка, затем закрытая настройка точного peer и рабочая приёмка; не исключать общий прокси как внутреннего посетителя.
- [ ] **G011 · P0 · зависит G010.** Настроить исключение собственных, служебных и автоматических посещений штатным способом. Приёмка: контрольные operator/external/automated запросы правильно классифицируются; адреса и ключи вне Git; обычный посетитель сохраняется в отчёте.

  [Чтение настроек Метрики29.10](measurement-settings-2026-10-29.md): домен и
  часовой пояс подтверждены; «Не учитывать мои визиты» выключено. Все9 целей
  относятся к лендингу/скачиванию, целей регистрации/результата/оплаты нет.
  Настройки не менялись; G011 и приёмка полной воронки остаются открыты.

  Продолжение G010 от27.10:117/117 требований приняты независимым проверяющим,
  analyze и синхронизация #7698 пройдены. Подготовлен кандидат полного ingress;
  32 проверки Compose и первая изолированная ресурсная проба прошли. Исправление
  очистки процессов проходит конечный прогон и ревью. [Подробности и границы](measurement-ingress-2026-10-27.md#реализация-кандидата-и-изолированные-проверки).
  G010/G011 и AC01–AC06 остаются открытыми; production не менялся.

- [x] **G012 · P0.** Сверены ветки, PR и задачи F273/F096: #7477 закрыт без слияния; исправление peer/фильтров ведётся в существующем F273 T098. Снят digest production; соответствие его исходному SHA пока не доказано, это отдельно отмечено в снимке. Проверка состояния завершена, реализация/выпуск G010–G019 остаются открытыми.
- [ ] **G013 · P0 · F273/F096.** Определить минимальную цепочку: бесплатный источник → регистрация → первая готовая запись → открытие результата → оплаченный результат. Для каждой вехи указать производственный вызов, ключ дедупликации, основание, источник истины и правило отказа. Начальная карта исходного кода в снимке 21.10: браузерные builders результата не имеют найденного производственного вызова; границы ledger/retry требуют исправления и приёмки.
- [ ] **G014 · P0 · зависит G012–G013.** Устранить разрывы сохранения последнего допустимого непрямого источника и его связи с аккаунтом. Приёмка: синтетические organic/referral/direct/unknown, отказ от согласия и отзыв проверены; происхождение не придумано.
- [ ] **G015 · P0 · зависит G013.** Подключить реальную первую обработку и открытие результата к отчёту; отделить ошибку, повтор, прежний аккаунт и служебный сценарий. Доставку провайдеру не объявлять успешной по одному HTTP 2xx. 28.10 подготовлена [основа устойчивого первого счёта T113](../../specs/273-paid-traffic-analytics/validation/t113-ledger-implementation-2026-10-28.md): 89 профильных проверок, конкурентные повторы, отдельные состояния доставки, удаление и защита отката. 29.10 [файловая блокировка допуска](../../specs/273-paid-traffic-analytics/validation/t113-activation-fence-20261029.md) прошла32 проверки, настоящую Linux-пробу и независимое повторное ревью после исправления найденного дефекта. 29.10 блокировка локально подключена к общему приёму до полного закрытия транзакции. 30.10 подготовлены проверка версии/базы и фильтр created_at > T0; рабочий допуск закрыт до доверенного initial verifier и восстановления. Реальные триггеры и рабочий отчёт не приняты, пункт остаётся открытым.
- [ ] **G016 · P0 · зависит G013.** В рабочем магазине ЮKassa за 2–8 ноября UTC не найдено созданных платёжных объектов, списаний и созданных возвратов. [Проверка и границы](analytics-runtime-validation-2026-11-10.md#регистрации-и-платежи-в-рабочем-учёте). Для приёмки продаж сверить источник оплаты, завершение возвратов и связь с новыми внешними клиентами после T0. Начало оформления, счёт и тестовый платёж не засчитывать. Проверка без новых платежей, возвратов или смены настроек.
- [ ] **G017 · P0.** Проверить согласие, раскрытие, актуальные основания и записи одобрений, доступ, резервное копирование и восстановление для включаемого измерения. Состояние 22.10: независимые проверки требований приняты — infra 25/25, security 25/25, privacy-measurement 45/45, requirements 16/16. Решение владельца — хранение без удаления по возрасту, копии на существующем узле без отдельного backup-сервера. Миграция T109–T111, согласованное восстановление T117/T118, внешний наблюдатель T119 и операторское принятие остаются открытыми. 111 принятых пунктов требований не означают работающую аналитику. [Текущее состояние](execution-status-2026-10-22.md).
- [ ] **G018 · P0 · зависит G014–G017.** Провести изолированную приёмку: событие ровно один раз при повторе, отказ/недоступность провайдера, восстановление доставки, отказ/отзыв согласия, внутренний трафик. Сохранить только безопасные метаданные и точную версию.
- [ ] **G019 · P0 · зависит G018.** Собрать рабочий отчёт «источник → регистрация → результат → оплата» и неизвестная доля. Приёмка: свежесть, пустой период, знаменатели, единицы и ограничения видны; один отчёт воспроизводится без ручной подстановки чисел.

### 6.2. Поиск, ссылки и скорость

- [x] **G020 · P1.** Проверить Google sitemap и отдельно два целевых URL — 21.10: 17 адресов обнаружено; `/transcription` и Zoom просканированы, пока не индексированы. Это выполненная проверка, не достижение индексации.
- [ ] **G021 · P1 · частично.** Повторно открыт 01.11: подключение работает, но сводка/диагностика не обновляются; sitemap в очереди с04.10, добавление/переобход недоступны; все/исключённые страницы и выгрузка отключены. Статистика остаётся06.09–06.10, проверка URL недоступна. Рабочие robots/sitemap/favicon200; старые предупреждения не обосновывают изменение кода. [Свежие факты и ограничения](search-measurement-2026-11-01.md#яндекс-доступ-восстановлен-инструменты-ограничены-площадкой). Следующая проверка G06104.11; свежие страницы/запросы пока не получены.
- [x] **G022 · P1.** Проверены все 17 адресов sitemap: 200, HTTPS canonical, один H1, уникальные title/description, нет noindex, есть HTML и входящие ссылки; неизвестный URL даёт 404. Найдены переход на HTTP у вариантов со слешем и отсутствие OG-картинок; детали в снимке 21.10, исправления G023/G042 открыты.
- [ ] **G023 · P1.** 7 декабря подтверждено, что три адреса со слешем по-прежнему возвращают 307 с HTTPS на HTTP. [Рабочее наблюдение](public-metrica-readback-2026-12-07.md#перенаправления-g023). На изолированной цепочке nginx → Uvicorn 10 ноября все три пути с точным доверием к прокси дали 307 на HTTPS и затем 200; без доверия — 307 на HTTP. Параметры сохранились в обоих случаях. Адрес соединения в рабочем контейнере для конкретного запроса не подтверждён. [Проверка и границы](measurement-baseline-2026-10-21.md#перенаправления-g023--10-ноября). Рабочая приёмка: один переход к каноническому HTTPS, параметры ссылки сохраняются, вход и защищённые страницы работают. Инфраструктурные изменения проходят ворота Spec Kit и выпуска.
- [x] **G024 · P1.** Четыре контекстные ссылки из трех поисковых страниц опубликованы в [v2026.10.22.1](https://github.com/yshishenya/graf/releases/tag/v2026.10.22.1), source `8e37e0e3570372d7375151bf6624d5f0dcc3e627`. Общий Full, штатная выкладка и публичное чтение всех четырех ссылок PASS. [Приемка выпуска](../deployments/2brain-rec/release-v2026.10.22.1.md). Индексация и переходы оцениваются отдельно.
- [ ] **G025 · P1 · частично.** [Проверка 10.11](mobile-performance-2026-10-21.md#10-ноября-текущая-загрузка-и-штатный-масштаб-200): мобильный Lighthouse 13.5 дал 100/100/100, LCP 1,67/1,07/1,22 с; штатный масштаб 200% сохранил ширину документа 320 CSS px на трёх страницах. Отклонение CLS на главной в старом Lighthouse не повторилось; причина неизвестна. Полевые показатели и оставшиеся ручные проверки открыты. При достаточных полевых данных цели: LCP ≤2,5 с, INP ≤200 мс, CLS ≤0,1 на p75.
- [ ] **G026 · P1 · частично; зависит G022/G025.** Исправление F179 сохранено в [PR #7888](https://github.com/yshishenya/graf/pull/7888), source `68dd6789a53f8cb7df017f59e9848bfdb333ba5d`, base `458e874ddb40b3eb56dbc6535d84ef2e6bd2f8df`. Длинные слова переносятся, значок FAQ не расширяет страницу, три панели имеют допустимые контейнеры, мобильное меню без JavaScript не перекрывает H1. Проверено:27тестов,72/72основных сценария,72/72специальных режимов,6/6настоящего масштаба200%; минимальный контраст4,88:1. Независимое окончательное ревью PASS, P1/P2=0. Общие стили:204текущих против204исходных сценариев, новых переполнений нет;13прежних дефектов других страниц сохранены в T041. Три обязательные проверки и общий валидатор до/после слияния PASS; защищённый merge `3bf154995bae65093bbcdc050aa7e2fc5a2a3357` от17:07:54UTC. T055–T059/#7886 приняты. Опубликован отдельный серверныйv2026.11.01.3, source `e447407328f63ab7102e18718b0be9f3a487f526`: Full41331078229/CD/publication/attestation PASS; рабочие CSS/JS совпали побайтово, три режима320px прочитаны. Прежние T041/13дефектов других страниц остаются открытыми; [приёмка](release-v3-deployed-2026-11-01.md). [Итог и следующие ворота](landing-readability-implementation-2026-11-01.md). G026 не задерживает измерение/T0 и не считается трафиком.

## 7. Этап 2 — Содержание, которому есть смысл доверять

### 7.1. Спрос и конкуренты

- [ ] **G030 · P1 · частично.** Проверены 8 русскоязычных фраз, бренд отделён, [карта задач сохранена](search-intents-2026-10-21.md). Wordstat, Россия: три широких семейства за 08.09–07.10 и отдельный замер всех восьми формулировок за 20.09–20.10. Шесть заголовков — 0, «записать встречу без бота» — 15, «расшифровка записи Яндекс Телемост» — 10; предупреждение неполных данных сохранено. Не создавать страницы под длинные фразы без спроса; усилить существующие входы. 03.11 проверен один сеанс Google по «протокол встречи из записи»: интерфейс подтверждает Россию и неперсонализированные результаты, город неизвестен; восемь обычных результатов и их страницы прочитаны, доминирующего формата нет. [Состав и решение](search-intents-2026-10-21.md#региональная-выдача-протокола--3-ноября-2026). Дополнительно проверена [выдача «записать встречу без бота»](search-intents-2026-10-21.md#выдача-записи-без-бота--3-ноября-2026): девять обычных результатов, шесть страниц прочитаны, три не классифицированы; Россия/неперсонализированная выдача подтверждены, город неизвестен. Существующая страница ГРАФ соответствует сочетанию объяснения и действия; ограничение macOS находится ниже основного перехода к скачиванию. Сохраняем карту страниц, дубликат не создаём. Остальные фразы, устойчивые позиции и конкурентность ещё не измерены; частотность не прогноз трафика.
- [x] **G031 · P1.** Разобраны 5 первоисточников конкурентов: сценарий, представление результата, путь начала и переходы к сервису. Функции аккаунтов и рекламные обещания не объявлены проверенными; выводы и ссылки — в [исследовании 21.10](search-intents-2026-10-21.md).
- [x] **G032 · P1 · предварительно по доступной части G030/G031.** Закреплены задачи за существующими URL; первыми усиливаем Zoom и протокол, остальные связываем контекстными ссылками. Новые платформенные страницы отложены до проверки сценария и спроса. [Карта намерений](search-intents-2026-10-21.md); приоритет пересмотреть после региональных данных G030.

Практическое исполнение и состояние заявок: [promotion-execution-2026-10-16.md](promotion-execution-2026-10-16.md). Приоритет результата дополнен подтверждёнными покупками; просмотры тарифа и начало оплаты продажами не считаются.

### Сверка выпуска — 22.10.2026

Статусы «F289 ещё требует выпуска» выше описывают подготовку 16.10 до публикации и теперь исторические. F289 опубликована 16.10.2026 в v2026.10.16.6, source `834bdc87e3c83ebd86e1afd2c6e7760229b7297d`: release-full 38933940635, действительный артефакт 12061095483 и серверная приёмка зафиксированы в [отчёте выпуска](../deployments/2brain-rec/release-v2026.10.16.6.md). Повторная сверка [F289](../../specs/289-organic-measurement/evidence/closeout-20261022.md) отделяет этот результат от незавершённой воронки F096/F273. День 0 опубликованного среза — 16.10.2026; контрольные даты 28/56/90 дней — 13.11.2026, 11.12.2026 и 14.01.2027. Это календарь проверки, а не подтверждение роста. Сопоставимые окна и наличие достоверных данных нужно проверить в сами даты; отсутствие измерения не равно нулю.
### 7.2. Первые два материала и демонстрация

- [x] **G033 · P1.** Подготовлено учебное аудио 74,38 с (WAV, 16 кГц, mono), контрольная сумма и отдельный эталон в локальном `.dev/growth/demo/`. В нём есть число, отрицание, решение, задача и открытый вопрос. Один синтезированный голос не проверяет разделение участников или шумную встречу; при подготовке результат ещё не был получен; одно согласованное испытание завершено в G034; разрешённый текстовый разбор опубликован27.10 в Zoom-инструкции.
- [x] **G034 · P1 · зависит G033.** 21.10 по прямому разрешению один учебный WAV загружен в существующий аккаунт через браузер: расшифровка и итоги готовы, шесть смысловых условий эталона соблюдены; найдена ошибка одной фразы расшифровки, проверен переход к источнику 00:42. Записаны длительность аудио, формат «Авто», неизвестные модель/точное время обработки и digest трёх работающих образов; Git SHA из runtime не установлен. [Разбор и ограничения](search-intents-2026-10-21.md#настоящий-учебный-результат-граф--2110). Внешняя активация/продажа не засчитываются; разрешённые учебные фрагменты опубликованы27.10, сам файл и закрытая встреча не публикуются.
- [x] **G035 · P1 · зависит G034.** Zoom-инструкция усилена выбором M4A/MP4, загрузкой через браузер и настоящим учебным результатом: сохранены ошибка, проверка спикеров/цифр и ограничения одного синтезированного голоса. Опубликована27.10 в v2026.10.27.1: точные PR proofs, Full40491725053, CD и публичное браузерное чтение PASS. [Доказательства F281/T021](../../specs/281-mac-meeting-guide/zoom-demo-evidence-2026-10-22.md). 28.10 руководство повторно прочитано: пример и четыре ссылки на справку Zoom доступны; [проверка содержания](geo-content-review-2026-10-28.md). Дополнение протокола G036 принято отдельно в v2026.10.27.2. Трафик и конверсия этим не подтверждены.
- [x] **G036 · P1 · зависит G034.** В [v2026.10.27.2](../deployments/2brain-rec/release-v2026.10.27.2.md) опубликован и прочитан в браузере раздел `#graf-result`: пять сопоставлений записи и настоящих итогов, ручная проверка, ошибка и ограничения учебного примера. PR #7766, точные обязательные проверки, полный CI и CD приняты. CTA открывает «Мои встречи». [Отчёт](protocol-result-2026-10-27.md). Закрытая встреча и исходный файл не публиковались; трафик/продажи этим не подтверждены.
- [x] **G037 · P1 · зависит G034.** 01.11 подготовлен72-секундный разбор по кадрам настоящего интерфейса: форма загрузки → прежние учебные итоги → задачи → проверка ошибки в готовом тексте. Это не непрерывная запись новой обработки: повторной загрузки нет, результат21.10 обозначен явно. MP4/H.2641080×1920/30кадров/с,2160кадров, без исходного аудио; крупные подписи,6блоковWebVTT иTXT. Независимое ревью PASS,P1/P2=0, все6сцен проверены при360×640; ошибкаVTT исправлена и перепроверена. Личные данные/почта/чужие встречи/закрытыйURL исключены. [Файл, проверки и границы](demo-video-2026-11-01.md). Публикация и трафик остаются открытыми.
- [ ] **G038 · P1 · зависит G035–G037 · частично.** Проверить материалы на факты, понятность, мобильное чтение, безопасность снимков и соответствие рабочему пути. Редактор/автор и дата указываются правдиво; пользовательский отзыв только с разрешением клиента. Пробел видимых дат из GEO-проверки устранён в [PR #7895](https://github.com/yshishenya/graf/pull/7895): Zoom27.10 и протокол01.11, пометка «Редакция от …» и совпадающий Article.dateModified. Основания дат и реализация независимо приняты,P1/P2=0;13 профильных PASS с70browser/no-JS/media, остальной текст/metadata/assets побайтово сохранены. После согласованного7894→7895 обновлена основа: source `da9d0eb0f8b65f03ef15262855386a3b196e125f`, base `5dc3a97f97cb9387771fccefe2a1a8b310e5e307`; повторены13PASS/15,18с и независимая сверка сохранности17 чужих файлов F140. Все три исходные GitHub проверки, окончательные text gates и общий валидатор до/после PASS; штатное слияние01.11 в19:50:15UTC: `a139c07581668adb269bb7960ad8b15c87668233`. Parent совпал с checked base, source/merge trees равны. Публичные даты/T029 и общая приёмка материалов остаются открытыми; отдельного Full/CD нет.
- [ ] **G039 · P1 · зависит G038 · частично.** Zoom с настоящим учебным результатом опубликован и прочитан в браузере27.10, v2026.10.27.1; [приёмка](../deployments/2brain-rec/release-v2026.10.27.1.md). Протокол G036 принят в v2026.10.27.2; подготовка видео G037 принята01.11. Его интеграция в существующий протокол принята и штатно слита в [PR #7893](https://github.com/yshishenya/graf/pull/7893):13 профильных проверок, независимое ревью, три exact-SHA CI и общий валидатор до/после PASS. [Состояние интеграции](video-integration-2026-11-01.md); публикация видео/T027 и общая приёмка G038 открыты, слияние и локальный файл не считаются публикацией.

### 7.3. SEO и GEO

- [ ] **G040 · P1 · частично.** 21.10 сверены главная, оферта, политика, скачивание и две карточки: основные цены/условия совпадают; исправление оператора/Google Calendar в AIList ещё в очереди. Полный перечень языков и фактический результат продукта не приняты; [подробности проверки](promotion-execution-2026-10-16.md#проверка-размещений-и-публичных-фактов--21102026). Проверить единые факты о ГРАФ: название, оператор, контакты, цена, пробные условия, языки, платформы и путь загрузки. Главная, инструкции, скачивание и карточки не противоречат фактическому продукту; Windows не объявлен выпущенным без доказательства.
- [x] G040: 10.11 сверены цены, лимиты и платформы на рабочих страницах с
  опубликованным кодом. Для новых материалов уточнено: пробный период
  запускается явным подтверждением в кабинете и не повторяется. [Сверка и границы](promotion-execution-2026-10-16.md#10-ноября-сверка-условий-с-опубликованным-кодом).
- [x] **G041 · P1.** Article/BreadcrumbList двух руководств опубликованы в v2026.10.22.1 после исправления старых контрактов в #7703. Публичный JSON синтаксически верен; типы, canonical, видимые заголовки, редакция и путь раздела согласованы. Исполняемые скрипты и вымышленные рейтинги не добавлены. [Приемка](../deployments/2brain-rec/release-v2026.10.22.1.md); [исходная проверка](schema-report-2026-10-21.md). Наличие разметки не доказывает расширенный результат или цитирование.
- [ ] **G042 · P1 · частично.** 22.10 проверены все 17 страниц карты сайта: HTTP 200, явные `og:image` и `twitter:image` отсутствуют. [Отчет и приемка](social-images-2026-10-22.md). 27.10 готовые PNG подключены локально к двум руководствам: абсолютные версионные HTTPS URL, MIME, размеры, подписи и доступ по robots проверены;13 профильных тестов PASS,1 тест БД вне этого среза. HTML14 страниц, включая главную, сохранён; download — после нормализации случайного bridge ID. PR #7766 и v2026.10.27.2 приняты; публичные HTML/PNG, хеши и размеры проверены. Далее реальный показ площадкой; техническая доступность не считается таким показом. Главная и ее защищенные метаданные в этот срез не входят; отсутствие картинки само по себе не означает запрет индексации.
  10.11 [в существующем материале TenChat](social-images-2026-10-22.md#гостевая-карточка-в-существующей-публикации-tenchat--10-ноября-2026) видна текстовая карточка протокола; PNG и карточка Zoom пока не подтверждены.
- [x] **G043 · P1.** В обоих ключевых руководствах подтверждены короткий самостоятельный ответ, шаги, настоящий учебный пример и ограничения. Основной текст доступен без JavaScript; robots разрешает проверенные пути поисковым/ИИ-роботам. [Проверка28.10](geo-content-review-2026-10-28.md). Доступ по правилам сайта не выдаётся за фактический обход или цитирование. `llms.txt` не требуется для приёмки этого пункта; видимость в ответах ИИ проверяется отдельно в G044.
- [ ] **G044 · P2 · частично.** [12 вопросов и начальные наблюдения](geo-baseline-2026-10-28.md) сохранены. 01.11 дополнены прежние пропуски Q03/Q04 в гостевом Perplexity Search: два законченных ответа, по10 показанных источников,0/2 упоминаний ГРАФ и0/2 ссылок на домен. Q05 перекрыт обязательным входом и не принят; Q06–Q12 после ограничения не отправлялись. Это дополнение, не общий срез России или повтор Q01/Q02. Контрольные даты13.11/11.12/14.01 сохраняются. Остальные доступные вопросы и повторы ещё открыты; видимость, фактические ошибки, ссылки и переходы считаются отдельно, балльная оценка не выдумывается.

Отдельная проверка G044 от 10.11: за 12 октября – 8 ноября отчёт Google
по функциям поиска с ИИ показывает один показ главной. Это наблюдение
видимости, без данных о цитировании и переходах.
[Даты и границы проверки](geo-baseline-2026-10-28.md#отчёт-google-по-функциям-поиска-с-ии).

## 8. Этап 2 — Доставить материал аудитории

- [x] **G050 · P1.** [Проверка 26.10 после семи полных дней](tenchat-seven-day-review-2026-10-26.md): авторизованная и гостевая страницы показывают 7 просмотров и 0 комментариев; собственная доля неизвестна. В гостевом тексте нет кликабельной ссылки ГРАФ. Переходы, регистрации и продажи не подтверждены. Выполнена проверка периода; повтор того же формата без новых оснований не приоритетен.
- [ ] **G051 · P1 · частично.** Проверены первоисточники правил vc.ru, Хабра, RB.RU и Executive.ru; [ограничения и Product Radar сохранены](search-intents-2026-10-21.md). Подтверждён один бесплатный формат: #мойпродукт в сообществе Product Radar, с содержательными ответами двум другим проектам и проверкой правил/дублей перед отправкой. [Проверка Spark и Timeweb 29.10](editorial-platforms-2026-10-29.md): Spark остаётся кандидатом с неподтверждённым форматом, общий авторский поток Timeweb исключён для продвижения собственного продукта. Три площадки ещё не выбраны; не обходить ограничения на ИИ-авторство, коммерческие ссылки и метки.
- [ ] **G052 · P1 · зависит G035–G038/G051.** Подготовить 2 самостоятельных публичных материала и 1 предложение редакции: конкретная польза, проверенный пример, одна уместная ссылка и UTM без личных данных. Адресат, текст, правила и причина выбора готовы к просмотру.
- [ ] **G053 · P1 · зависит G052.** Получить конкретное поручение для новых внешних отправок; затем отправить согласованное ровно один раз. По каждому сохранить адрес, дату, контрольную сумму текста, статус и срок проверки ответа; не обещать ещё не готовую демонстрацию.
- [x] **G054 · P1.** 21.10 проверены прежние согласованные обращения: Нейрокаталог опубликован со ссылкой на сайт; AIList принял исправление в бесплатную очередь до 60 дней; Aiforia — одна неуспешная попытка, приём/частичное сохранение неизвестны. [Доказательства, ограничения и даты следующей проверки](promotion-execution-2026-10-16.md#проверка-размещений-и-публичных-фактов--21102026). Заявки не дублировались, платные условия не принимались. Проверка обращений завершена; переходы/продажи и ожидаемые действия площадок не объявлены доказанными.
- [ ] **G055 · P1 · публичное привлечение.** Подготовить один открытый полезный материал с рабочим шаблоном протокола и одним переходом к руководству. Дать самостоятельную пользу до перехода, явно указать связь автора с ГРАФ; выбрать площадку с разрешённым форматом и проверить гостевой переход. Личные приглашения отменены решением владельца 31.10.
- [ ] **G056 · P1 · зависит G055.** После согласованной публикации разобрать её публичный охват, целевые переходы, новые регистрации и первые результаты на 7/14/28-й день. Обратную связь принимать добровольно; не писать читателям лично. Неизвестный источник и отказы учитывать отдельно.
- [ ] **G057 · P1 · зависит G050/G053/G056.** Определить, какой канал стоит повторить: фактический охват → переход → первое использование → оплата, с отдельными неизвестными. Нельзя выбирать победителя по единичному клику или числу публикаций.

## 9. Этапы 3–5 — Улучшать то, что даёт результат

- [ ] **G060 · P1 · 29.10 · частично.** [Недельный разбор](weekly-review-2026-10-28.md) выполнен: подтверждённого притока и продаж пока нет, повтор TenChat не обоснован; подготовлены начальный замер ИИ-поиска и адресное предложение редакции. Самый сильный текущий барьер — непринятое измерение. PR #7803 и общий [выпуск v2026.10.29.1](../deployments/2brain-rec/release-v2026.10.29.1.md) приняты, обычная репетиция восстановления новой копии прошла. Полная сверка первых событий и удалений, защищённая готовность локального периода и рабочая воронка остаются открытыми; G060 не закрыта.
- [ ] **G061 · P1 · 04.11 · частично.** Прочитан Google за05.10–01.11:0кликов/4показа; за26.10–01.11:0кликов/2показа, одна главная. [Отчёт и оставшиеся проверки](search-measurement-2026-11-04.md). Проверить индексирование, внешние размещения и первые пути использования. Если нет показов — исследовать доступность/полезность/связи; если есть показы без кликов — запрос и сниппет; если есть переходы без результата — путь загрузки и ожидания.
- [ ] **G062 · P1 · 18.11.** Сравнить первые 28 завершённых дней с исходным периодом, учитывая задержки источников и дату включения надёжного измерения. Посчитать абсолютные значения, неизвестную долю и трудозатраты; пересмотреть очередь экспериментов без заднего изменения результата.
- [ ] **G063 · P1.** Сделать до 2 новых материалов по подтверждённому самостоятельному намерению. Телемост/Meet — только после проверки реального сценария. Если намерение совпадает с существующим материалом, улучшить его вместо новой страницы.
- [ ] **G064 · P2.** Подготовить одно честное сравнение под выявленный запрос: одинаковая задача, первоисточники, дата, ограничения, критерии выбора. Не добавлять страницу только ради названия конкурента.
- [x] **G065 · P1.** В v2026.10.22.1 опубликованы три перехода к существующему `/meetings` и абзац загрузки готового файла в протоколе. После выкладки: анонимный HTML-запрос → 303 с `/login` и `next`; личная проверка Zoom и протокола с действующей сессией → «Мои встречи», действие «Загрузить запись» видно без повторного входа. Новая загрузка не выполнялась. [Приемка](../deployments/2brain-rec/release-v2026.10.22.1.md). Рост конверсии этим не подтвержден.
- [ ] **G066 · P1.** Проверить повторное использование: D7 = хотя бы одна новая успешная запись с открытием результата в дни 7–13 после первой активации. Когорта должна созреть; рядом указать её размер и долю неизвестного источника.
- [ ] **G067 · P1 · 16.12.** Повторить работающий бесплатный канал и 28-дневный отчёт. Остановить форматы без охвата/переходов после двух законченных попыток с разбором причин; изменить одну существенную гипотезу, а не выпускать копии.
- [ ] **G068 · P1.** Получить разрешённую историю реального применения либо небольшой воспроизводимый разбор качества; публиковать только факты и ограничения. Если клиентов ещё нет — честный учебный разбор, без приписывания результата рынку.
- [ ] **G069 · P0 · 19.01.** Проверить AC01–AC06 и Q01–Q06 по доказательствам; перечислить достигнутое, недостигнутое и следующий эксперимент. Не закрывать коммерческую цель по одному завершению списка работ.

## 10. Определения метрик и отчёт

| Метрика | Источник истины | Правило |
|---|---|---|
| Показы/клики/запросы | Search Console и Вебмастер | Полные даты, обновление, страна/устройство; бренд и скрытые запросы отдельно |
| Целевой визит | Принятый счётчик сессий | Бесплатный внешний источник и релевантная входная страница; технический трафик исключён; не доказывает профессию посетителя |
| HTTP-запросы | Обезличенные бакеты PostgreSQL | Не люди/сессии; малые бакеты подавлены до суммирования; нижние границы не используются как точная конверсия |
| Регистрация | Подтверждённый новый аккаунт | Просмотр формы и вход старого пользователя не увеличивают счётчик |
| Активация | Успешная обработка + открытие результата | Одна первая активация на новый допустимо связанный аккаунт; повтор/ошибка отдельно |
| Польза | Обезличенная обратная связь | Не подменяется статусом обработки или красивым учебным примером |
| Продажа | Рабочий платёжный учёт и возвраты | Успешная оплата, отдельные test/live, новый клиент, чистая сумма |
| Атрибуция | Проверенный acquisition/согласие | Технический источник, самоотчёт и неизвестное раздельно; IP не склейка личности |
| Эффективность канала | Визиты → активации → оплаты | Одинаковые определения и окно; указывать числитель/знаменатель и трудозатраты |
| GEO | Фиксированная ручная выборка и отчёты | Упоминание, цитата и переход раздельно; без выдуманного охвата всех ответов ИИ |

Недельная строка: **период / дата обновления / страница / источник / показы / клики / визиты / регистрации / первые результаты / оплаты / сумма после возвратов / неизвестная доля / трудозатраты / решение / следующий шаг**. Недоступное значение — «не измерено», не 0. Google обычно использует собственный часовой пояс суток; серверный SQL — UTC, Метрика — проверенный часовой пояс счётчика. При сравнении это указать; не соединять людей только по совпадению дней.

Конверсию считать только на совместимой когорте. При менее 20 допустимых наблюдениях показывать исходные числа и считать вывод предварительным. Это рабочее правило осторожности, не статистическая гарантия. Изменения без достаточного сигнала принимать по явным проблемам сценария, а не по фиктивному A/B-победителю.

## 11. Правила изменения приоритетов

1. Недоступен сайт, нарушена безопасность или не работает ключевой путь → устранить это до распространения соответствующего материала.
2. Нет полной аналитики → чинить минимальную воронку и параллельно готовить полезность/распространение; не ждать включения всех второстепенных отчётов.
3. Нет индекса/показов → проверить причину, намерение, содержательность и внутренние/внешние связи. Не отправлять повторное индексирование лишь из-за ожидания.
4. Есть показы, нет кликов → проверить соответствие запроса, позицию и заголовок; не обещать продуктом то, чего в нём нет.
5. Есть целевые переходы, нет загрузок/готовых результатов → разобрать вход, доступность браузерной загрузки, ограничения, ошибки и ожидания.
6. Есть пригодные результаты, нет оплат → собрать причины, проверить предложение и путь оплаты; изменения коммерческих условий согласовываются отдельно.
7. Канал не даёт охвата → не тратить недели на редактуру ссылки. После двух законченных попыток сменить площадку/формат с записанной причиной.
8. Следующее улучшение спорно и дорого → сначала короткая проверка гипотезы. Количество страниц и каталогов не является целью.

## 12. Проверки и выпуск по виду работы

| Работа | Путь | Приёмка |
|---|---|---|
| План, безопасные отчёты, текст и обычные ссылки без изменения поведения | docs-only / mechanical | Проверка содержания/ссылок, соответствующий существующий тест при наличии, чистый diff |
| Источник, события, согласие, IP/сроки, доступ, провайдеры и инфраструктура | существующие F273/F096 либо обоснованный новый срез | Полный применимый Spec Kit, reviewer-owned чеклисты, анализ и задачи до реализации; профильные проверки |
| Материал с новым сценарием или публичным контрактом | определить по фактическому объёму | Не маскировать новый продуктовый путь под редактуру |
| PR | правила проекта | `governance-fast`, `macos-pr`, `pr-metadata` на точных head/base; общий валидатор |
| Выпуск | общий оператор выпуска | Зафиксированный SHA, обязательная Full CI, dry-run, разрешение на production, CalVer/заметки и публичное чтение |
| Внешняя отправка | конкретное поручение владельца | Готовый текст/адресат/правила, одна отправка, подтверждение результата |

## 13. Журнал исполнения

| Дата | Пункты | Сделано и доказательства | Открыто / следующий шаг |
|---|---|---|---|
| 21.10 | G001–G004, G020 | План с AC; сохранён текущий снимок; подтверждены карта и два URL, рабочий Zoom-текст | G005 — проверка плана; G010 — граница доверия; G021–G022 — Яндекс и полный обход |
| 21.10 | G005, G012, G022, G031, G032 | Проверены структура/ссылки плана, состояние F273/F096, 17 публичных адресов и пять конкурентов; сохранена карта намерений | G010/G021/G030 частично: доверенный peer, ограничения Яндекса и региональные данные; G023/G042 — подтверждённые находки |
| 21.10 | G033; G013/G051 — частично | Подготовлено безопасное аудио с эталоном; найдены неподключённые браузерные builders и ограничения повторов; проверены правила четырёх площадок | G034 — реальный результат ГРАФ; G013–G019 — реализация/приёмка воронки; G051 — подходящие разрешённые площадки |
| 21.10 | G025 — частично | Проверены три страницы на 320 CSS px; главная и Zoom просмотрены визуально. PageSpeed API: 429, метрик не получено | Увеличение 200%, скорость и полевая выборка остаются открытыми; не заменять их собственной оценкой |
| 21.10 | G024 — частично | Четыре контекстные ссылки готовы локально; 4 контрактных теста PASS; 37 защищённых файлов неизменны; changelog/diff PASS | Коммит и PR #7684 созданы по разрешению владельца; обязательные GitHub проверки, выпуск и публичная проверка остаются отдельными этапами |
| 21.10 | G034; G024 — частично | Один разрешённый учебный WAV обработан в существующем аккаунте; шесть условий эталона соблюдены, ошибка расшифровки сохранена как ограничение; переход к источнику работает. План и четыре ссылки сохранены в PR #7684 | G035/G036 — подготовить усиление инструкций; GitHub проверки PR, выпуск и публичная публикация результата ещё не приняты |
| 21.10 | G054; G040/G050 — частично | Проверены публичные факты и исход прежних обращений: Нейрокаталог опубликован, AIList в бесплатной очереди, Aiforia ответила ошибкой формы; TenChat найден поиском | Исправление AIList, неизвестное сохранение Aiforia и измерение переходов/продаж остаются открытыми; TenChat — полный период после 26.10 07:27 UTC |
| 21.10 | G030/G035/G036 — частично | В Wordstat получен российский ориентир трёх семейств за 08.09–07.10; выбраны релевантные уточнения. Подготовлены два локальных дополнения к существующим инструкциям на основе настоящего учебного результата | G030 не закрыт по всем исходным формулировкам; публичное использование примера и выпуск дополнений ещё не разрешены. Числа не используются как прогноз трафика |
| 21.10 | G010/G017 — частично | Получены три независимых отчёта F273. Внесены ранее одобренный режим хранения без удаления по возрасту и граница доверия прокси; T098 получил матрицу реального middleware/transport, T109–T111 открыты для миграции/приёмки. Проверены 62 уникальных FR, 111 уникальных задач и diff | Общий reviewer-гейт остаётся FAIL: конкретное IP-хранилище/основание, внешняя копия, нагрузка/ёмкость и другие открытые пункты. Код и production в этом срезе не менялись; повторные проверки подтвердили основные уточнения, общий PASS ещё не получен |

Следующий исполняемый порядок по решению владельца: **завершить выпуск G024/G041/G065 → измерение G010/G011/G013–G019 → Product Radar**. G024/G041/G065 приняты на рабочем сайте в v2026.10.22.1; следующий этап — достоверное измерение. Разрешена одна заявка на вступление в чат Product Radar; публикация поста и ответов требует отдельного поручения. Если один пункт ждёт основания, разрешения, площадки или периода, он остаётся открытым; выполняется следующий независимый пункт. Новые существенные находки добавляются сюда с причиной и зависимостями, без отметки неподтверждённого завершения.

### Исторические промежуточные состояния 21.10

Следующие записи сохраняют ход проверок. Актуальное состояние на 22.10 указано в пунктах выше и в [отчете](execution-status-2026-10-22.md); старые требования внешней копии, FAIL требований и ожидание разрешения на учебный пример больше не являются текущими препятствиями.

- PR #7684: общий валидатор подтвердил обязательные governance-fast/macOS/pr-metadata
  на source `dec518f2862442af41277d581eb0a0bcd4d7be29` и base
  `8b54e518e46961a75b067eb4e3ee0a70a9068f88`; PR открыт, не выпущен.
- F273: независимое measurement-ревью после уточнения общего диска — 44/45;
  requirements — 12/16. В этой области остаётся принятое именованное внешнее
  хранилище копий; общий gate F273 остаётся FAIL. T116 открыт, код/production
  не менялись. Повторное infra-ревью после уточнения нагрузки — 21/25;
  CHK011/012 приняты по качеству требований, все 22 хеша входного снимка
  совпали. Открыты CHK001/005/019/023: внешняя копия, ротация архивов,
  независимый контроль потери узла и принятые численные пределы ёмкости.
  T097 не выполнена, нагрузочный прогон и операторская приёмка не проведены.
- G041: два локальных блока JSON-LD проверены; они ещё не входят в проверенный
  коммит PR. Разрешение на публичный учебный пример остаётся ожидаемым.
  AC01–AC06 не закрываются этими техническими результатами.
- G025/G026: получены три мобильных отчёта PageSpeed, сохранены числа,
  исходные отчёты и ограничения. Серьёзного препятствия загрузке не найдено;
  выявлены конкретные замечания доступности главной. Текстовая имитация x2
  не заменяет штатный масштаб браузера. [Результаты и приоритеты](mobile-performance-2026-10-21.md).
- G041/G065: дополнительная проверка выявила несовместимость JSON-LD со старым
  тестом страницы на БД; после узкой правки теста все 5 проверок двух файлов
  прошли на изолированном PostgreSQL. Проверка пути к загрузке выявила лишний
  вход для действующей сессии и отсутствие действия внутри статьи протокола;
  подготовлен неприменённый diff трёх ссылок и одного абзаца. Новых загрузок,
  активаций, публикаций и продаж этим не подтверждено.
- G030: завершён отдельный российский замер восьми исходных формулировок
  Wordstat за 20.09–20.10, сохранены показатели и предупреждение неполных
  данных. Решение — усиление существующих страниц вместо восьми новых.
  Позиции и конкурентность остаются открытыми; коммерческие AC не изменены.
- G051/G052: проверен бесплатный формат Product Radar #мойпродукт, подготовлен
  короткий текст с одним переходом и вопросом о рабочем барьере. Перед
  отправкой нужны проверка чата, два настоящих адресных ответа и поручение
  владельца. Spark пока не принят; новых внешних сообщений нет.
- G065/T020: редакционный diff применён локально, шаг входа уточнён; полный
  профильный прогон двух файлов — 5 PASS с изолированной БД. Проверены
  штатный HTML-редирект, восемь сочетаний страница/ширина, сохранение текста
  вне разрешённых строк и 81 прочего файла. Ruff/fragment/diff PASS.
  Ожидаются сохранение, текущий CI и выпуск; внешняя активация
  и рост конверсии не заявлены.

- 21.10: владелец отменил отдельное подтверждение коммитов. Итоговый профильный
  прогон search/Zoom/протокол — **9 PASS**, изолированная БД удалена штатно.
  Это разрешение не отменяет CI, проверки выпуска и прямые поручения на новые
  внешние сообщения. Коммерческие критерии остаются открытыми.

### Продолжение исполнения 22.10

- Владелец выбрал порядок: сначала выпуск и достоверное измерение, затем новая площадка. Telegram-канал владельца исключен. Заявка в чат Product Radar разрешена, но пока не отправлена.
- PR #7684 и подготовка выпуска #7695 слиты. Первый кандидат `rc-20261021T213348Z-e33cf3b153d7` дал FAIL в Full CI 39679802785; сохранена отдельная запись об отказе от кандидата. Исправления в #7703 требуют нового source SHA, нового кандидата и его полной проверки. Рабочий сервер пока не обновлен.
- Требования F273 приняты четырьмя независимыми проверками, снимок 17 файлов неизменен. 119 уникальных задач: 85 исторически отмечены и 34 открыты. Исторические отметки не принимают новый режим хранения или рабочее включение. Все 34 открытые задачи распределены по #7696–#7702 без пропусков.
- Отдельного хранилища копий нет по решению владельца. Требуются проверенные локальные копии и восстановление на существующем узле; потеря диска может уничтожить всю историю. Наблюдение с существующего astraglobal выбрано в требованиях, еще не установлено.
- AC01–AC06 остаются открытыми: технический выпуск и готовые требования не подтверждают трафик, активации или продажи.


### Обновление 22.10: устранение возрастной очистки

G010/G017 остаются открытыми. Для T109 готовы код и 690 успешных проверок,
включая сохранение PostgreSQL-истории старше 1500 дней, отдельное удаление,
настоящий ClickHouse с миграцией и восстановлением старой учебной схемы.
[Отчет](../../specs/273-paid-traffic-analytics/validation/retention-implementation-2026-10-22.md)
отделяет это от приемки рабочих политик и полного восстановления.
#7703 прошел общий валидатор и слит; #7705 обновляется для общего выпуска.
F273 готовится отдельно и не добавляется в состав до своих обязательных проверок.

### Проверенный выпуск и свежие наблюдения — 22.10

- G024/G041/G065 закрыты по Full CI 39687378196, неизменяемому решению go, штатной выкладке и публикации v2026.10.22.1. После всех переключений повторены 17 адресов, четыре ссылки, JSON-LD и путь к загрузке. Подробности и ограничения — в отчете выпуска.
- Свежая исходная точка: Google Web 22.09–19.10 — 0 кликов/1 показ; Метрика 15–21.10 — 0 зарегистрированных визитов. Это разные источники; общие визиты и сквозная конверсия остаются не приняты. Яндекс не дал свежего отчета.
- G042: отсутствуют явные картинки предпросмотра у 17 страниц; подготовка превью двух руководств остается открытой и не расширяла состоявшийся выпуск.
- Независимое ревью кода T109 — PASS в пределах реализации; F273 не входила в выпуск. Расширенное измерение, рабочее хранение, копии/восстановление и коммерческие AC01–AC06 остаются открытыми.


### Продолжение измерения — T111, 22.10

- Подготовлена согласованная редакция раскрытия аналитики `2026-10-22.1`;
  новые браузерные контексты и два серверных relay требуют текущей редакции
  согласия и env. Уже загруженный внешний скрипт и рекламные/offline согласия
  остаются границей T106. 189 тестов PASS, 1 пропуск реального модального окна
  в первом окружении; затем реальное окно отдельно PASS на готовом Playwright.
  Node harness PASS; независимое ревью реализации — PASS в пределах кода.
  Текущие PR/выпускные проверки остаются отдельными этапами.
- [Подробности](../../specs/273-paid-traffic-analytics/validation/t111-implementation-2026-10-22.md).
  T111/T105, G010/G011/G013–G019 и AC01–AC06 не закрыты. Следующий практический
  приоритет измерения — проверенная граница прокси и исключение собственного
  трафика T098, затем фактические браузерные вехи, источник и платежный учет.


### Исправления измерения перед выпуском — 22.10

- T115: фиксированный порог раскрытия 3 и закрытый регион подготовлены отдельно в [PR #7718](https://github.com/yshishenya/graf/pull/7718). 162 теста с настоящей PostgreSQL и независимое ревью PASS. Публичный путь сохраняет unknown; PR/выпуск и рабочая приёмка ещё открыты.
- В PR #7707 воспроизведены и исправлены устаревшее учебное подтверждение хранения и повторное согласие после смены редакции. Найденный при независимом ревью обход повторным вызовом обработчика также исправлен; окончательное независимое ревью PASS, текущие GitHub проверки ещё обязательны. 81 профильный тест и три теста провайдера прошли; это учебные проверки, не посещения клиентов.
- Порядок сохраняется: выпуск и достоверное измерение, затем Product Radar. G010/G011/G013–G019 и коммерческие AC01–AC06 остаются открытыми.


### Аналитика: два оставшихся замечания PR #7707 — 22.10.2026

- [x] Исправлен путь отдельно назначенных сроков удаления через реестр отзыва и план исполнения.
- [x] Условия хранения в API и личном кабинете согласованы с новой редакцией: без возрастного удаления, отдельные обязательные удаления сохраняются.
- [x] 65 профильных проверок с изолированной PostgreSQL прошли; учебные события не учитываются как трафик.
- [ ] Новый точный SHA PR и актуальная база прошли обязательные проверки; затем слияние, выпуск и проверка фактической воронки.

Включение расширенной аналитики пока не подтверждено. Порядок владельца сохраняется: сначала выпуск и измерение, затем Product Radar. Коммерческие AC01–AC06 остаются открытыми.


### Измерение — подтверждённое продолжение 22.10

Защита ёмкости аналитики T116 принята независимым локальным ревью v2:
175 проверок PASS, 1 пропуск, исправлены G1/G2. Существующие guard, проверка
готовности и оповещения используют единое постоянное состояние; восстановление
после защиты требует ручного подтверждения. [Доказательства](../../specs/273-paid-traffic-analytics/validation/t116-guard-implementation-2026-10-22.md).

PR #7714 с границей доверия прокси слит; nginx -t на рабочем узле успешен.
Это не рабочее включение: интеграция T116, T097, копии/восстановление T117–T118,
внешний монитор T119, выпуск и проверка воронки остаются впереди.
G010 и AC01–AC06 не закрыты; наблюдаемый рост и продажи не подтверждены.


### Копии аналитики — локальный кандидат 22.10

- [x] Подготовить и независимо проверить локальный writer T117: полный inventory,
  атомарное завершение, проверенные наборы, keep7/min2, закрытые границы возраста.
  Исправлены ранние отказы и обнаружение анонимных томов; 210 профильных тестов PASS, 1 skip,
  временная БД удалена. [Доказательства](../../specs/273-paid-traffic-analytics/validation/t117-local-backup-implementation-2026-10-22.md).
- [ ] Получить собственные проверки PR и применить через общий выпуск; затем
  классифицировать три обнаруженных анонимных тома, подтвердить реальные копии,
  согласованное восстановление T118 и воронку.

T117/G017 не объявлены завершёнными. Локальные копии на том же узле не спасают
историю при потере диска. G010, расширенное измерение и коммерческие AC01–AC06
сохраняют открытый статус. Для PR #7718 потребовался новый перенос на master
после #7722; проверки прежнего SHA не принимаются за новую версию.


### Согласованное восстановление — этап потребителей, 22.10

- [x] Подготовить проверку API/оповещений, которая отвергает старый tar-only
  результат, неполные подтверждения и небезопасное время. 222 профильных проверки
  PASS, 1 skip; независимая повторная проверка потребителей v3 — PASS, включая 23 собственные пробы проверяющего.
- [ ] Реализовать согласованный cold комплект и подтвердить чтение всех классов
  данных через соответствующий PostHog после изолированного восстановления.
  Старый writer остаётся v1; рабочая готовность не открыта.

[Доказательства и точный остаток](../../specs/273-paid-traffic-analytics/validation/t118-consumers-implementation-2026-10-22.md).
PR #7718 слит в master как `fea2b23246d5e38e51ad83b423b3ccd99e06fbdc`.
Общий validator принял точный SHA `baaaa90fbe3aefa27f5ea25ce7bdf79cc559dde5`
и базу `eb929969fd9323b7b6489d1d25c245562f2d7e7c`; дополнительно исправлен
случай нулевого знаменателя (62 проверки, независимое ревью PASS).
PR #7721 перенесён на эту принятую базу; собственные CI ожидаются.
Рабочая приёмка, трафик, активации и продажи этим слиянием не подтверждены;
AC01–AC06 открыты.


### Независимое наблюдение — локальная подготовка T119

Подготовлены проверка доступности, отдельный timer на существующем astraglobal
и режимы существующего отправителя без зависимости от целевого guard.
Профиль: 92 passed, 1 warning; независимое ревью реализации v2 — PASS.
Монитор не установлен, реальные сообщения не отправлялись; T119, G017
и коммерческие AC01–AC06 остаются открытыми.


### Проверка подготовки выпуска — 22.10.2026

Подготовлен и слит PR #7732 для server-only v2026.10.22.2 (master
`4ab1fd49786c72bee7d86afe46919b17dd7fb97d`): учебный пример F281,
базовые F273 и F262. Открытый #7727 не включён; расширенная аналитика/IP
не включаются. Черновик GitHub Release не является публикацией.

Проверка до заморозки отвергла историю #7714: общий проверяющий пытался
восстановить весь PR поверх родителя, уже содержащего три из четырёх переносов.
Поэтапная диагностика подтвердила точные деревья всех 4/4 переносов. Нужны
отдельное уточнение и исправление общего проверяющего F211 с отрицательными
сценариями; защиты выпуска не обходятся. Full CI и выкладка ещё не начинались.

Параллельно исправлены две локальные ошибки #7727: ложная неполнота замера
при закрытом бюджете и принятие самодекларированного восстановления. Проверены
197 случаев (129 оповещения, 21 готовность, 47 соседние потребители); независимое
ревью и актуальные GitHub проверки остаются обязательными. T118 не реализован
этим закрытым отказом. Коммерческие AC01–AC06 остаются открытыми; новые
переходы и продажи этим шагом не подтверждены.

| Дата | Работа | Проверено | Вывод / следующий шаг |
|---|---|---|---|
| 26.10 | G050 | Завершена семидневная проверка TenChat: 7 просмотров, 0 комментариев, внешняя доля неизвестна; гостевая ссылка некликабельна | Привлечение и продажи не подтверждены. Сначала выпуск и измерение, затем Product Radar; простой повтор TenChat не обоснован |
| 26.10 | G010/G017 — частично | PR #7727 слит; его окончательные head/base и три обязательных proof повторно проверены общим validator. Рабочий source пока 8e37e0e, product measurement=false | Слияние не означает выпуск. Следующий шаг — исправление общего F211 checked_base, новый frozen кандидат, Full/CD и рабочая приёмка; коммерческие AC остаются открытыми |
| 26.10 | G039 — подготовка выпуска | Исправление F211 #7745 и подготовка #7746 слиты; исходник8037c448935441051998995c7a5444a4f9a549ad сохраняется в согласованном окне без слияний | T101 принята, T102 открыта. Общая сверка диапазона остановлена лимитом GitHub HTTP403; Full/CD ещё не начинались. Исторический PASS отдельных PR не заменяет общую приёмку |
| 26.10 | G042 — локальная подготовка | Два текстовых PNG1200×630,32026/31149 байтов; формат, размеры и уменьшенное чтение проверены | Изображения и новые метаданные на сайт ещё не выложены; G042 открыт. [Подробности и хеши](social-images-2026-10-22.md) |
| 27.10 | G039 — исправление после проверки | Полный GitHub прогон [40370027007](https://github.com/yshishenya/graf/actions/runs/40370027007) на8037 завершился FAIL: четыре «ё» Zoom и два устаревших теста rollback | CD и публикации не было. В отдельной чистой ветке исправлен текст и тестовая обвязка без изменения guard;222 профильных проверки PASS, окончательный модуль9 PASS и Zoom1 PASS. Новый кандидат/Full обязательны; T102 и коммерческие AC открыты |
| 27.10 | G010 — свежая Метрика | Счетчик110519381, период28.09–27.10:1 просмотр/1 визит/1 посетитель, прямой источник, только главная; в списке9 целей верхней части воронки | Это наблюдение ограниченного измерения по согласию; полнота охвата не принята; «Не учитывать мои визиты» выключено, единственный фильтр оставляет домен сайта и дополнительные адреса. Регистрация, активация и оплата в списке целей не представлены. Числа нельзя выдавать за весь трафик или продажи |

| 27.10 | G039 — PR исправления | [PR #7750](https://github.com/yshishenya/graf/pull/7750), source `e83cd4c296dbd3d69e8a4783ae072cf9e3048fd3`; независимое ревью принято | Обязательные GitHub проверки и новый общий кандидат остаются отдельными условиями; CD ещё не выполнен |


### Завершённый общий выпуск —27.10.2026

| Дата | Пункт | Подтверждение | Остаток |
|---|---|---|---|
|27.10|G035/G039 — частично; F281/T021 завершена|v2026.10.27.1 опубликован на source7e32f0da25db5d78d742f9cde1ed59a49ffcaf1a:32 PR, Full40491725053 SUCCESS, штатные dry-run/backup/CD и publication attestation. Все17 URL/unknown404 и учебный Zoom-раздел/CTA приняты; браузерный переход работает|Протокол G036, дальнейшее распространение и коммерческие AC01–AC06 открыты|
|27.10|G010/G017 — частично|Код F273 доставлен; расширенная аналитика/IP остаются выключенными. Read-only ClickHouse: TTL событий отсутствует; raw IP не сохранены в доказательствах|Рабочий peer вне доверия,307 со слешем ведёт на HTTP; T098, полное восстановление T118 и ежедневный контроль/наблюдение T119 не приняты|

[Полный выпускной отчёт](../deployments/2brain-rec/release-v2026.10.27.1.md).
Уточнение после read-only проверки27.10: перед nginx обнаружен общий
SNI-вход443, который передаёт ГРАФ на loopback10444 без исходного IP.
Env-only доверие к Docker peer недостаточно; [доказательства и продолжение](measurement-ingress-2026-10-27.md).
Первый следующий шаг — дополнить существующий T098 полным ingress-путём,
проверить решение, затем принять HTTPS-нормализацию и классификацию operator/external/automated.
Фильтрацию отчётов отделяем от удаления исходных событий. Затем — реальная
цепочка источник→регистрация→готовый результат→оплата, проверка хранения и
восстановления; только после принятия измерения возвращаемся к Product Radar.
Telegram-канал владельца исключён, новое публичное сообщение не отправлялось.


| 27.10 | G010 — проектирование полного входа | Уточнены F273/T098 plan/research/scenario8: отдельный PROXY/TLS receiver и два relay на текущем nginx; протокольный v2 имеет 13 учебных PASS с явно перечисленными ограничениями | Новый independent checklist gate, исполняемый стенд, конфигурация/переход/возврат и рабочая приёмка ещё впереди. Цель 3 оплаты и AC01–AC06 открыты; Product Radar ждёт достоверного измерения |

|27.10|G010 — реализация полного входа|Независимый gate117/117 и анализ0CRITICAL/0HIGH;32 профильных теста PASS; исправленный исполняемый стенд29/29, включая очистку дочерних процессов; прирост p95 около1,1мс|Ограниченный кандидат проходит PR-проверки. Рабочий переход, настоящие соседи/special, T098, сквозное измерение и AC01–AC06 открыты|

### Продолжение G042 — 27 октября

| Дата | Пункт | Выполнено | Следующий шаг |
| --- | --- | --- | --- |
|27.10|G042 — локальное подключение|Два PNG добавлены в существующую статику; метаданные выбраны только для Zoom и протокола.13 профильных проверок PASS, Ruff PASS; содержимое статей и защищённые страницы сохранены. [Приёмка и ограничения](social-images-2026-10-22.md#подключение-к-руководствам--27-октября-2026)|GitHub PR/выпуск/публичная выдача и настоящее превью ещё не приняты; G042 и коммерческие AC остаются открыты|

### Проверка учебного протокола — 27.10.2026

| Дата | Пункт | Подтверждение | Остаток |
|---|---|---|---|
| 27.10 | G036 — редакционное дополнение | В руководство протокола включён настоящий учебный результат: пять проверок условий, ошибка расшифровки и ограничения; 3 профильных PASS, сохранность остальных 16 страниц, браузер 320/390/768/1440 и временное увеличение 200% проверены локально | GitHub-проверки, выпуск, публичная приёмка и коммерческие AC01–AC06 открыты; [отчёт](protocol-result-2026-10-27.md) |


### Публикация второго выпуска и следующий барьер — 27.10.2026

- [x] v2026.10.27.2 опубликован, source/runtime `c4a742eb9fb3f9c9d62d8c4f6e5b9bd12c0a62c4`;
  Full40576128669, CD и publication attestation PASS. [Полная приёмка](../deployments/2brain-rec/release-v2026.10.27.2.md).
- [x] G036 принята: настоящий учебный результат протокола и переход к загрузке прочитаны публично.
- [ ] G042: изображения двух руководств опубликованы и доступны; настоящая карточка площадкой не подтверждена.
- [ ] G013–G019: [карта вызовов, источников истины, повторов и оснований](measurement-chain-2026-10-27.md)
  сохранена. T112/T113 остаются необходимыми: builders просмотра без производственного вызова,
  первые вехи только в памяти процесса и неопределённый исход передачи не дают достоверной воронки.
- [ ] T098: nginx не применялся, рабочая приёмка special-протокола остаётся отдельной.
  Независимое продолжение T112/T113 не ждёт этого клиента там, где зависимости позволяют.

Окно выпуска освобождено, временная копия удалена с сохранением журналов.
Расширенная аналитика/IP выключены. Product Radar ожидает принятого измерения
по выбранному владельцем порядку. AC01–AC06 и Q01–Q06 остаются открытыми.


### Продолжение достоверного счёта — 28.10.2026

- [x] Основа T113 слита штатно: [PR #7774](https://github.com/yshishenya/graf/pull/7774),
  merge `4604cb2a616374903773a200330e8606deae59c1`. Общий валидатор подтвердил
  три обязательных GitHub gate на head `ec196e9e2a7973eb3c1dfd3ecd34015e8d92abcc`
  и base `b6f179c6e9a8d87fb9d9949849b80c9c30bcf19a`. Согласованное окно
  слияний освобождено; новая таблица отдельно не выкатывается.
- [ ] G013–G019 / T113: оба HTTP-пути и server-auth переведены локально на общий
  авторизованный приём в БД. 107 профильных проверок PASS, в том числе
  конкурентный повтор, сбой commit и запрет подмены аккаунта. Прямая отправка
  провайдеру и принятие решения только в памяти исключены из этих путей.
  Независимое ревью, точные PR-проверки и выпуск следующего среза ещё нужны.
- [ ] T112: обычный браузерный вход больше не объявляется desktop-подключением;
  общий клиентский запрос не доказывает просмотр готового результата.
  Настоящий owner/ready/visible-триггер ещё предстоит подключить.
- [ ] T110/T113: до проверенного восстановления всей GRAF DB и сверки пропуска
  после точки копии admission явно закрыт `activation_recovery_unverified`.
  Одного успешного PostHog backup/restore недостаточно. Ограниченная служебная
  доставка и свежие основания перед каждым внешним запросом остаются открытыми.
- [x] Публичный каталог повторно прочитан 27.10 в21:43:48UTC (28.10 местного
  времени): `enabled=false`, `validation_mode=disabled`, `provider_mode=disabled`,
  `verdict=blocked`. Включения аналитики/IP не происходило.

Это исполнение минимальной измеримой цепочки, а не доказательство нового
трафика или продаж. AC01–AC06 остаются открытыми; следующий внешний канал
Product Radar по решению владельца ждёт выпуска и достоверного измерения.


### Доставка измерения — 28.10.2026

- [x] Общий авторизованный приём принят в master: [PR #7775](https://github.com/yshishenya/graf/pull/7775),
  merge `fc8fc32f1f48bb677ee3618e8dd9df6384a94164`. Три обязательные проверки
  подтверждены общим валидатором на head2968b175d13b1d4132178c12ae54e6010731afd2
  и base1cd847d934a1d8070ff218b925fa5a688127ed78. Это ещё не рабочий выпуск.
- [ ] G013–G019 / T113: ограниченная доставка подготовлена;100 профильных тестов
  PASS. Один запрос получателю,20 строк,5с timeout,60с пауза; неизвестный
  исход не повторяется. Атомарное закрытие аккаунта останавливает ожидающие
  отправки до удаления содержимого. [Реализация, проверки и остатки](../../specs/273-paid-traffic-analytics/validation/t113-delivery-implementation-2026-10-28.md).
  Независимое повторное ревью PASS, включая точный запрет передачи Яндексу.
  [PR #7776](https://github.com/yshishenya/graf/pull/7776) ожидает актуальных
  GitHub/merge/release доказательств.
- [ ] Следующий участок: подтверждение точного события чтением у получателя,
  затем T112 и проверка полного восстановления GRAF DB. До этого расширенное
  измерение не включать и источник→активация→оплата не объявлять проверенным.
- [x] Публичный catalog повторно прочитан28.10 местного времени
  (27.10 в22:13:28UTC): enabled=false, validation/provider mode=disabled,
  readiness=blocked. Рабочие флаги не менялись.

Новые внешние обращения не отправлялись. Product Radar остаётся после выпуска
и достоверного измерения по выбору владельца; AC01–AC06 открыты.


### Поисковая точка отсчёта — 28.10.2026

- [x] Search Console прочитана в существующей авторизованной сессии.
  Выбраны **28 дней, веб-поиск, 28.09–25.10.2026**, без дополнительных
  фильтров; отчёт показывает обновление4 часа назад: **0 кликов,3 показа,
  CTR0%, средняя позиция1,7**. Все3 показа у главной `/`; таблица запросов
  «Нет данных». Малый объём не позволяет оценить спрос, позиции или CTR
  материалов; пустая таблица не доказывает отсутствие всех запросов.
- [x] Отчёт индексирования прочитан отдельно, его дата **23.10.2026**:
  5 страниц в индексе,15 исключены. В индексе `/`, `/help`, `/download`,
  `/privacy`, `/cookies`. Это историческое состояние отчёта, а не проверка
  результата выпуска27.10.
- [x] Основная причина:12 URL «просканирована, но пока не проиндексирована».
  Среди них `/transcription`, `/meeting-minutes`, `/record-without-bot`,
  инструкции Zoom/протокола/качества/записи на Mac и справка об одной стороне.
  Остальные4 — `/terms`, `/offer`, `/analytics-consent` и URL установщика.
  Последний обход инструкций5–16.10 предшествует улучшениям27.10.
- [x] Продолжение G020/G022: отдельно прочитана проверка URL. Zoom обходился
  26.10 в14:23:19, протокол5.10 в22:14:19 (время интерфейса); оба отсутствуют
  в индексе, получение успешно, robots и индексирование разрешены, canonical
  соответствует URL. Live-проверки28.10 в01:28/01:30: URL доступен Google,
  один breadcrumb без ошибок. После содержательных улучшений27.10 по одной
  заявке для каждого URL приняты в приоритетную очередь. Снимки подтверждения
  сохранены локально вне Git; индексация и будущий обход ещё не доказаны.
- [x] Sitemap успешно обработан25.10:17 обнаруженных страниц,0 видео; исходная
  отправка16.10. В отдельной проверке URL показана «временная ошибка при
  обработке» sitemap; это расхождение не скрыто и не приравнено к полному
  отказу sitemap либо технической недоступности страниц.
- [ ] Проверить новый обход и индексацию этих двух изменённых материалов после
  обработки очереди. Повторные заявки не ускоряют её и сейчас не нужны.
- [x] Остальные3 исключения прочитаны: HTTP-главная переадресуется,
  `/login?next=/meetings` имеет ожидаемый noindex; `/guides` обнаружена,
  но не обходилась. Запрет входа не снимать ради SEO. Индексация каталога
  руководств остаётся отдельным наблюдением.
- [ ] G021: кабинет Яндекса повторно прочитан28.10. Сводка не обновляется;
  статистика показывает только06.09–06.10, даты начиная07.10 недоступны,
  выгрузка отключена, есть предупреждение задержки. Доступная строка
  «graf запись звонков»:1 показ/0 кликов — бренд и старое окно. Сопоставимая
  свежая исходная точка Яндекса отсутствует; эти числа и Google не описывают
  весь текущий трафик сайта.

Следующий приоритет поиска — принятие уже опубликованных полезных страниц,
затем адресное распространение. Добавлять новые однотипные страницы без
данных о существующих сейчас не обосновано. Коммерческие AC01–AC06 открыты.

### Доставка измерения — проверка очереди 28.10.2026

- [x] В PR #7776 воспроизведено замечание R05: старые20 событий с временно
  недоступным получателем задерживали новые события здорового. До исправления
  проверка получила20 вместо23; порядок теперь использует существующее время
  последней обработки, сохраняя приоритет прерванных отправок.
- [x] Профиль V7:107 проверок пройдены. Шесть сценариев подтверждают продвижение
  обоих получателей, снятие причины и отсутствие дублей; время принятия,
  идентификатор события и исходные данные решения сохранены. Это изолированные
  учебные данные, не новые посетители или клиенты.
- [x] Независимое повторное ревью R05: scoped PASS,117 вопросов качества
  требований проверены; это не приёмка включения.
- [x] [PR #7776](https://github.com/yshishenya/graf/pull/7776) слит штатно:
  `8c1e7c3a80292de5f4f592afb93f121a761c40c9`, исходники
  `ed158434707bf499afe60925aade6c8ae90c386e`, проверенная база
  `f6b611e106f1d605b6d58debd4740ec8b24bafc9`. Три обязательные проверки и
  общий проверяющий до/после слияния пройдены; все15 файлов итогового дерева
  сохранили проверенные контрольные суммы. Окно согласованного слияния
  освобождено; частичный результат записан в #7698, задача остаётся открытой.
- [ ] Общий выпуск и рабочая приёмка. Измерение по-прежнему выключено;
  точное чтение доставки, видимый результат T112 и проверка восстановления
  остаются обязательными. Слияние не является доказательством роста.

### Контроль первой недели — 28.10.2026

- [x] G016 — выполнена дополнительная проверка только чтением платёжной БД:
  согласованный снимок `REPEATABLE READ READ ONLY`, ограничение5с, `ROLLBACK`;
  прочитаны только агрегаты, без контактов, идентификаторов, содержимого
  платёжных снимков и секретов. С21.10 00:00 Europe/Istanbul до28.10 02:16
  новых счетов и записей выдачи подписки по оплате —0.
- [ ] G016/AC01/AC05: полная приёмка продаж остаётся открытой. Исторические
  три успешных `initial_checkout` с пометкой production не засчитаны как
  три новых внешних клиента нынешнего эксперимента. Отдельно обнаружены
  тестовые операции и неизвестная среда. Дата создания счёта не равна дате
  списания; нужны актуальная сверка получателя платежа, возвраты, исключение
  собственных/служебных клиентов и допустимая связь с источником. Без этого
  новые продажи из продвижения не подтверждены.
- [x] Подготовлена следующая малая редакция `/transcription`: назвать вход
  перед загрузкой, поднять существующее пояснение браузерного пути и дать
  ссылку на опубликованный учебный результат. Рабочая главная прочитана
  28.10: отображены7 дней без карты,1 000₽/месяц либо10 000₽/год,
  500МБ в пробе/5ГБ на «Личном». Это опубликованное предложение, не новая
  проверка активации пробы или платежа. Запасные константы кода не становятся
  источником текущих цен страницы; для цифр нужен штатный `public_offer`.
- [ ] Применить и проверить малую редакцию отдельным срезом после текущей
  доставки. Новая форма загрузки, изменение главной или коммерческих условий
  не требуются. Сначала закончить минимальную принятую воронку, затем
  согласованный формат Product Radar. Повтор TenChat без новых оснований
  не приоритетен: его завершённая проверка26.10 остаётся в G050.

G060 частично выполнена: первая неделя разобрана, основной подтверждённый
барьер — достоверная воронка — исправляется. Его рабочая приёмка и AC01–AC06
не закрыты. Недельный разбор не подменяет подтверждённый трафик и продажи.


### Ясный вход к расшифровке — 28 октября

- [x] G035/G040: применена узкая редакция существующего `/transcription`.
  Кнопка сообщает «Войти и загрузить запись», перед ней объяснена загрузка
  через браузер; добавлена ссылка на опубликованный учебный результат с
  найденной ошибкой. Адрес входа и условия предложения сохранены.
- [x] 4 профильные проверки, сравнение остальных 16 публичных страниц и
  проверка без JavaScript на 320/390/768/1440 пройдены. Главная, стили,
  обработчик и соседние страницы сохранены; переходы к входу и примеру нажаты.
  [Результаты и границы](transcription-entry-2026-10-28.md).
- [x] Независимая приёмка реализации: ограниченный PASS, без замечаний;
  требования перепроверены, 9 отмеченных пунктов / 0 открытых.
- [x] Обязательные проверки #7781, общий выпуск v2026.10.28.1 и чтение новой
  редакции на рабочем сайте приняты28.10. [Приёмка выпуска](../deployments/2brain-rec/release-v2026.10.28.1.md).
  Поисковый рост и AC01–AC06 остаются отдельными результатами.


### Выпуск и следующая граница измерения — 28 октября

- [x] v2026.10.28.1 опубликован: source/runtime/tag
  `0cecb0b47b006bdf5cfff4f568d8b90aee230201`, Full40620162666 SUCCESS,
  go/dry-run/backup/CD и publication attestation приняты. Все17 URL,
  новый вход и пример на четырёх ширинах, сохранность главной проверены.
- [x] G035 и G043 закрыты в своих границах содержания и технического доступа;
  [повторная проверка двух руководств](geo-content-review-2026-10-28.md).
- [ ] G010–G019/F273: расширенная аналитика/IP/получатели по-прежнему выключены.
  Нет принятого производственного события видимого открытия результата;
  нужны точные триггеры T112 и проверенное локальное восстановление T113.
  Новый Full и технический выпуск этот пробел не закрывают.
- [ ] После принятого ограниченного измерения — один согласованный опыт
  Product Radar. Новое сообщение пока не отправлялось. Авторизованные
  поисковые кабинеты28.10 недоступны из-за блокировки Mac; последний
  подтверждённый снимок27.10 остаётся историческим, не свежим результатом.

Коммерческая цель и AC01–AC06 открыты. Технические проверочные посещения
не засчитываются как приток аудитории, активации или продажи.

### Продолжение 28.10: закрытость копий перед приёмкой измерения

- [x] Проверены и исправлены только права прежнего дерева копий GRAF:
  111224 каталога 0700 и 53990 файлов 0600. Полный охват 165214 объектов,
  владельцы/идентичность/размеры/mtime сохранены; содержимое не читалось,
  удаления/переноса не было. Отдельные ревью процедуры и результата — PASS.
- [x] Подготовлен новый helper с уникальным PostgreSQL staging, закрытым
  новым каталогом и проверяемой очисткой. Профиль24PASS, независимое ревью
  без блокирующих замечаний; [отчёт и границы](../../specs/273-paid-traffic-analytics/validation/t110-private-graf-backups-2026-10-28.md).
- [x] [PR #7795](https://github.com/yshishenya/graf/pull/7795) слит штатно:
  `2b361954a7f19a8017fccea7d4e4063039aa5180`, исходники
  `cd0d1d876c66d9478f31f48af11acc457175be35`, проверенная база
  `811bf17413cad3e307fe74d5a95acb6afd7a3523`. После исправления тестовой
  гонки все три обязательные проверки и общий проверяющий до/после слияния
  пройдены. Старый неуспешный run не использован.
- [ ] Установить новый helper общим штатным выпуском после готовности F281.
  До установки будущие копии ещё могут получить прежние права. Окно слияния
  передано соседней задаче; новый кандидат/Full ещё не запускался.
- [ ] G010–G019/F273: проверенное восстановление и производственный видимый
  триггер результата остаются следующими шагами. Измерение/IP/получатели
  выключены, нового подтверждённого отчёта Search Console нет из-за блокировки Mac.

Порядок сохраняется: достоверное ограниченное измерение, затем один опыт
Product Radar; публикаций от имени владельца в этом продолжении не было.


### Выпуск, публичная проверка и восстановление — 29 октября

- [x] Опубликован [серверный выпуск v2026.10.29.1](../deployments/2brain-rec/release-v2026.10.29.1.md): source/runtime/tag `976f310f9fff09b96a1e6fcec99cb43f4bb706ae`, единственный Full 40873789634 SUCCESS, 13/13 заданий. Общий выпуск содержит 13 принятых PR; новая полная проверка и выкладка не дублировались.
- [x] Публично проверены все 17 адресов карты сайта, заголовки, описания, canonical, входящие ссылки и 404. Семь страниц руководств/помощи прошли 70 сочетаний ширины и размера текста без JavaScript, с клавиатурой. Исправление обрезки текста доставлено; главная, её ресурсы, sitemap, robots и канал обновлений сохранены по контрольным суммам. Это техническая доступность, а не доказанное индексирование или рост.
- [x] Новая рабочая копия резервного комплекта закрыта: 3407 каталогов 0700, 1660 файлов 0600. Штатная репетиция развернула её только во временные цели и завершилась `restore_rehearsal_result=pass`, `cleanup_result=pass`. На Mac комплект не переносился; рабочие данные не заменялись. Это ещё не полная сверка схемы/ролей/RLS/первых событий/удалений F273 T113.
- [x] [Повторно проверены внешние точки обнаружения](external-presence-2026-10-29.md): AIList доступен; отдельное чтение TenChat показывает 9 просмотров/0 комментариев и ссылку с меткой источника. Собственная доля неизвестна; посещения сайта, активации и продажи из этих просмотров не доказаны. Новых внешних сообщений не отправлено.
- [x] Локально подготовлен режим аналитики без внешней доставки: оба HTTP-формата и серверный вход сохраняют одно решение, повторы не создают отправок. [138 проверок на временной PostgreSQL прошли](../../specs/273-paid-traffic-analytics/validation/t113-local-only-20261029.md); рабочий допуск остаётся закрытым, отдельного выпуска нет. Повторный технический обход17 URL29.10 подтвердил доступность для поиска; это не индексирование или трафик.
- [ ] G010–G019/F273: расширенная аналитика, IP и внешние получатели выключены. Следующий обязательный шаг — полная проверка восстановления GRAF DB с первыми событиями и удалениями, защищённая готовность первого локального периода, затем оба входа и видимый результат T112. Обычная репетиция восстановления не снимает эту границу.
- [ ] После принятого измерения — один опыт Product Radar с проверенными правилами, текстом и отдельным поручением на публикацию. Повторять каталоги или TenChat без новых оснований не требуется.

G060 остаётся частично выполненной. Критерии AC01–AC06 открыты: технические посещения, служебная загрузка и учебные данные не засчитываются как целевой трафик, новые внешние клиенты или оплаты.

### Продолжение 29.10 UTC: правила площадок и защита аналитики

- [x] [Проверены Spark и Timeweb](editorial-platforms-2026-10-29.md): общий
  авторский поток Timeweb не подходит для продвижения своего сервиса; условия
  конкретного бесплатного формата Spark не подтверждены. G051/G052 открыты.
- [x] [Локально подключён файловый SH к общему ingest](../../specs/273-paid-traffic-analytics/validation/t113-ingest-fence-20261029.md):
  до создания сессии и до полного её закрытия, включая повторную отмену запроса.
  15 причинных сценариев сначала упали на прежнем коде; итоговый профиль89PASS,
  временная PostgreSQL удалена. Это часть T113, не рабочая воронка.
- [x] С согласия владельца соседней задаче передано согласование окна выпуска:
  текущая подготовительная ветка не требует заморозки master, Full/CD не начаты.
- [ ] Доверенные readiness/bindings/verifier, общий drain/actual restore и T112
  остаются следующим объёмом F273. Реальный gate закрыт; IP/получатели не включены.

Новых внешних сообщений для продвижения не отправлено. Поисковое индексирование,
приток, активации и продажи этим продолжением не подтверждены; AC01–AC06 открыты.

### Проверка поискового обхода — 30 октября

- [x] [Повторно прочитана Search Console](search-followup-2026-10-30.md):
  30.09–27.10 — 0 кликов/3 показа, все у главной; таблица запросов без данных. Проверка
  двух URL теперь показывает обход28.10 после опубликованных улучшений,
  но Zoom и протокол всё ещё не в индексе. Новых заявок не отправлено.
- [ ] G021: свежая проверка Яндекса не получена из-за ошибки подключения
  `PR_END_OF_FILE_ERROR`; настройки сети не менялись. Следующий плановый
  поисковый разбор G061 сохраняется на04.11.
- [x] Изолированная PostgreSQL17-проба подтвердила7 свойств атомарной смены
  имён и отказа при поздней сессии; собственный кластер удалён.
  [Границы доказательства T113](../../specs/273-paid-traffic-analytics/validation/t113-native-cutover-20261030.md).
- [x] Выбран и безопасно проверен способ исполнения оператора на сервере:
  временная Python3.13/frozen-среда, прямой вход в PostgreSQL через существующую
  частную сеть и пониженная одноразовая сессия —9/9 PASS. Среда удалена;
  служб/данных не меняли. Это проверка предпосылок, не actual restore.
- [ ] Доверенный оператор восстановления и T112 остаются обязательными до
  рабочего измерения и опыта Product Radar. T0 ещё не установлен; результаты
  поиска, технические пробы и учебные данные не засчитываются в AC01–AC06.

### Проверка безопасного включения измерения — 30 октября

- [x] Локально реализованы остановка продуктовых служб и закрытие новых
  подключений к БД с ожиданием всех незавершённых сессий/транзакций. Настоящие
  PostgreSQL17 и Docker-проверки, отмена/timeout и сохранность блокировок:
  62PASS; собственные временные ресурсы удалены.
  [Отчёт T113](../../specs/273-paid-traffic-analytics/validation/t113-product-drain-20261030.md).
- [ ] Завершить верхний оператор initial/восстановления/повтора удалений и
  однократного T0, затем проверить видимое открытие результата T112 и выпустить
  законченный кандидат. Подготовленный helper сам измерение не открывает.
- [x] Выполнена внутренняя репетиция восстановления до очистки: полная учебная
  БД и объекты, повтор удаления и новое чтение сохранённого результата.
  Общая проверка131PASS; проверены отмена и неизвестный исход процессов,
  временные стенды удалены. [Отчёт и остаток T113](../../specs/273-paid-traffic-analytics/validation/t113-rehearsal-stages-20261030.md).
- [x] Реализована согласованная копия закрытого источника: полный native
  snapshot базы, полное чтение объектов до/после, текущая проверка удалений,
  журнал попыток и подтверждение записи комплекта на диск. Основной локальный
  профиль172PASS +7PASS (175 уникальных случаев); [результаты и границы](../../specs/273-paid-traffic-analytics/validation/t113-coherent-backup-20261030.md).
  Это внутренняя стадия, без рабочего включения и нового T0.
- [x] Физически проверены два полных комплекта и журнал последней попытки;
  просроченная, повреждённая или незавершённая копия закрывает допуск.
  Общий профиль201PASS и окончательные повторы88+1PASS:204 уникальных случая,
  включая native создание двух копий и восстановление. Замечания независимого
  ревью устранены; [доказательства и остаток](../../specs/273-paid-traffic-analytics/validation/t113-backup-verification-20261030.md).
  Это локальная стадия; рабочее измерение ещё закрыто. Перед рабочими копиями
  требуется свежая проверка места: последний замер сервера19,64% ниже20% guard.
- [x] На сервере проверена подготовка закреплённой среды будущего оператора:
  Python3.13/frozen lock,603 установленных файла из точного Git-коммита,
  15/15PASS и очистка временных материалов. [Отчёт](../../specs/273-paid-traffic-analytics/validation/t113-immutable-runtime-20261030.md).
  Верхний оператор ещё не реализован; рабочий допуск закрыт. Новый замер
  свободного места19,3991% ниже20% guard; полный inventory архивов остаётся
  отдельной проверкой, удаления не выполнялись.
- [x] Подготовлен код закреплённого запуска оператора и общего замка выпуска;
  исправлены три замечания независимого ревью. Локально158PASS/1LinuxSKIP,
  отдельный Linux-сценарий PASS. Подтверждено чтение защищённого состояния
  непривилегированным UID100 на собственном стенде.
  [Доказательства](../../specs/273-paid-traffic-analytics/validation/t113-bootstrap-20261030.md).
  Полная предварительная проверка ещё не подключена: эта стадия всегда
  закрывает допуск. Текущий состав серверной группы ждёт подтверждения
  второго участника; рабочие права и службы не менялись.
- [ ] После достоверного рабочего измерения — согласованный опыт Product Radar
  и сравнение источников по новым клиентам, активациям и оплатам с возвратами.

Цель:3 оплаты от3 новых внешних клиентов до19.01.2027 остаётся открытой.


### Продолжение подготовки измерения — 30 октября

- [x] Пройдено независимое ревью локальной проверки runtime bindings:
  версия/образы, реальная конфигурация/сети и UID/maps/PID процессов, всё до
  остановки продукта.207 локальных проверок и Linux/Docker пробы прошли;
  [отчёт](../../specs/273-paid-traffic-analytics/validation/t113-runtime-binding-preflight-20261030.md).
  Ревью принято, открытых P1/P2 нет; код сохраняется в существующей ветке.
  Полный допуск, T0, выпуск
  и измерение новых внешних клиентов остаются следующими обязательными шагами.

- [x] Проверены реальные настройки и файлы работающих служб внутри локальной
  подготовки T113:357 профильных проверок,38 проверок на Linux и причинная
  проба устаревшего подключённого файла. [Доказательства и остаток](../../specs/273-paid-traffic-analytics/validation/t113-settings-preflight-20261030.md).
  Повторное независимое ревью принято после двух исправлений, новых P1/P2 нет.
  Это подготовка измерения; рабочий T0, приёмка воронки, трафик и оплаты открыты.

30.10.2026,03:23UTC: публичные главная, robots.txt и sitemap.xml ответили200
по HTTPS; карта содержит17 адресов, robots.txt разрешает обход. Это проверка
доступности, не индексирования или трафика. Собственные технические запросы
не считаются привлечёнными посетителями.

- [x] Подготовлена сверка фактического запуска служб перед включением измерения:
  433 профильных проверки,69 проверок на Linux, проверка настоящих настроек
  двух собственных Compose-контейнеров; временные ресурсы удалены.
  [Результат и ограничения](../../specs/273-paid-traffic-analytics/validation/t113-runtime-policy-20261030.md).
  Три замечания первого независимого ревью исправлены;
  [повторное ревью](../../specs/273-paid-traffic-analytics/validation/t113-policy-code-rereview-20261030.md)
  принято без P1/P2. Полный допуск T113, рабочее измерение и коммерческие
  критерии остаются открытыми.

- [x] В рамках F273/T113 связать проверку работающих служб с реальной БД:
  фактический PostgreSQL IP и файл пароля, физические подключения всех ролей,
  права и версия схемы. Проверены отказы и закрытие соединений при отмене и
  превышении срока. Это учебная техническая проверка, а не запуск измерения.
  [Отчёт и оставшиеся работы](../../specs/273-paid-traffic-analytics/validation/t113-database-preflight-20261030.md).
- [ ] Завершить полный допуск T113, единый выпуск и проверку T112; затем начать
  измерение новых внешних клиентов с единственного T0 и вернуться к Product Radar.
  Сроки и коммерческая цель прежние; новых подтверждённых клиентов и оплат
  этот этап не добавляет.

- [x] Проверить на учебных стендах фактические файлы основания, доступа и
  ресурсной защиты работающих служб: одинаковые копии, актуальные сроки,
  установленный код и отказ при подмене файла/каталога. [Результат](../../specs/273-paid-traffic-analytics/validation/t113-operations-preflight-20261030.md).
  Полное хранение/удаление, допуск T113, выпуск и измерение новых клиентов
  остаются открытыми; новые посещения или продажи этим пунктом не засчитываются.
- [x] В T113 локально проверены четыре категории и их таблицы; семь штатных
  обработчиков БД сверены с точными телами функций из миграций. Повторная
  сверка выполняется после снижения прав. [Проверки и ревью](../../specs/273-paid-traffic-analytics/validation/t113-retention-catalog-20261030.md).
  Полный контроль хранения/удаления/установленных заданий и рабочий допуск
  остаются открытыми; этот учебный этап не подтверждает трафик или продажи.

- [x] На учебной PostgreSQL проверить фактическое отсутствие данных закрытого
  аккаунта и удалённой категории до резервного копирования, включая запрет
  скрытых строк, противоречивой истории и неподтверждённого удаления.
  [Проверки и границы](../../specs/273-paid-traffic-analytics/validation/t113-source-lifecycle-20261030.md).
  Полное измерение, выпуск, T0 и коммерческие критерии остаются открытыми.

- [x] На учебной PostgreSQL проверить общее удаление и восстановление четырёх
  локальных категорий аналитики, включая полную очистку атрибуции и защиту
  закрытого аккаунта от поздней записи:392PASS/37LinuxSKIP/48deselected. [Текущий результат](../../specs/273-paid-traffic-analytics/validation/t113-four-category-20261030.md).
  Это часть достоверного измерения перед выпуском; новых внешних клиентов и
  продаж этап не подтверждает. T0, выпуск и Product Radar ещё впереди.

- [x] На чистой учебной PostgreSQL сверить все31 штатные функции БД и проверить
  отказ при появлении или подмене исполняемых определений:343PASS/37LinuxSKIP,
  ещё5 native проверок создания копии и восстановления PASS.
  [Проверки и границы](../../specs/273-paid-traffic-analytics/validation/t113-functions-20261030.md).
  ACL/зависимости/установленные задания и общий допуск остаются открытыми;
  рабочий T0, выпуск, Product Radar и коммерческие критерии впереди.

- [x] Проверить на учебной PostgreSQL фактические права и зависимости четырёх
  локальных таблиц аналитики, включая внутренние ограничения связей:348
  профильных проверок/37 пропусков Linux и окончательные17 проверок PostgreSQL
  прошли. [Отчёт](../../specs/273-paid-traffic-analytics/validation/t113-access-20261030.md).
  Установленные задания обслуживания и полный оператор остаются следующими
  работами; T0, выпуск, проверка воронки и коммерческие критерии ещё открыты.

- [x] Завершить независимую проверку общего чтения обязательных локальных
  удалений для backup/runtime:358PASS/37LinuxSKIP, отдельно106LinuxPASS и
  3PASS конечной проверки отмены. Код и отчёты отправлены в рабочую ветку;
  [доказательства](../../specs/273-paid-traffic-analytics/validation/t113-shared-lifecycle-20261030.md).
  Полный допуск, выпуск и коммерческие критерии остаются открытыми.
- [x] 30.10 около14:40UTC повторно проверить17адресов карты: все доступны,
  canonical согласован, все достижимы от главной; запрета обхода не найдено.
  [Свежий отчёт и ограничения](public-sitemap-check-2026-10-30.md).
  Работоспособность продукта подтверждена; продуктовая аналитика выключена.
  Для серверной сверки остаются административный доступ и подтверждение
  доверия учётной записи alex; отсутствие SSH не приравнивается к отказу сайта.

- [x] Подготовить проверку двух серверных заданий защиты: сверять установленные
  файлы и фактически загруженные настройки до/после проверки БД. Linux:167
  проверок без пропусков; полный unit operator:287PASS/96LinuxSKIP; договоры
  эксплуатации:222PASS. Эти наборы пересекаются и не складываются.
  [Результат и ограничения](../../specs/273-paid-traffic-analytics/validation/t113-guard-units-20261030.md),
  [независимое ревью](../../specs/273-paid-traffic-analytics/validation/t113-guard-units-code-review-20261030.md)
  принято без P1/P2,117/0. Рабочая установка, локальное измерение, T0, выпуск
  и AC01–AC06 остаются открытыми.

- [x] Реализовать локальный ресурсный путь F273 без обязательного запуска
  PostHog: проверить остаточные тома, отдельные архивы, настоящий ресурс
  полных копий GRAF, область инцидента и запрет чужих/старых подтверждений.
  [Результат и границы](../../specs/273-paid-traffic-analytics/validation/t113-local-resource-20261030.md).
  Изолированные проверки не включают рабочую аналитику и не засчитываются
  как трафик/продажи; независимое ревью и точная версия фиксируются в отчёте.
- [ ] Перед рабочим включением принять запас диска: [последнее чтение](server-space-2026-10-31.md)31.10 —
  около17,36%, ниже20%. Проверить безопасный способ получить минимум
  49,59 ГБ до20% и дополнительное место для двух копий, восстановления и staging.
  Docker reclaimable не считать разрешением на удаление образов/томов/копий.
- [ ] Завершить installed jobs/staging и верхний оператор, отдельно сохранить
  историю при переходе protection v1, выполнить единый выпуск, проверить
  новую внешнюю воронку и назначить один защищённый T0; затем Product Radar.


### Привязка временных копий и часы стенда — 31 октября

- [x] Завершить [проверку защищённых временных файлов](../../specs/273-paid-traffic-analytics/validation/t113-staging-20261031.md).
  Код готов, независимое ревью исходников не нашло P1/P2; Linux25/118,
  полный unit290 и native snapshot8/replay12/preservation1 прошли (наборы
  пересекаются). Прежнее отставание часов Docker на2523с исчезло без нашего
  вмешательства. Все12 failure/cancellation случаев отдельно прошли
  последовательно с очисткой стенда; чистый coherent-copy18 также прошёл
  с controller PASS и очисткой своего контейнера.
  Параллельный повтор остановлен из-за гонки выделения тестовой подсети,
  за PASS не принят. DB/SHOW профиль24 PASS с очисткой своего стенда.
  Окончательное независимое ревью этого среза PASS, P1/P2=0;16/16 контрольных
  сумм исходников совпали. Восемь условий привязки выполнены.
  Выпуск, T0, трафик и продажи этим пунктом не приняты.

- [ ] Проверить весь фактически установленный путь резервного копирования
  и хранения. 31.10 только чтением systemd подтверждено отсутствие
  `graf-posthog-backup.timer`, `graf-posthog-restore-verify.timer` и
  `graf-posthog-retention-enforce.timer`; runtime-guard.timer активен.
  В11 прочитанных системных cron-файлах и crontab текущего оператора ссылок
  на ГРАФ не найдено. Дополнительным административным чтением проверен root
  spool: два crontab, три задания, сохранены только безопасные хеши/метаданные.
  Прямых продуктовых ссылок нет, но отсутствие косвенного доступа этим
  не доказано. Это предварительная инвентаризация,
  а не отказ локального пути ГРАФ или основание устанавливать PostHog.
  Публичный каталог аналитики повторно прочитан31.10 в11:34UTC:
  `enabled=false`, `validation_mode=disabled`, `provider_mode=disabled`,
  готовность `blocked`. Рабочего включения и T0 по-прежнему нет.

- [x] Провести [независимый разбор следующего полного этапа](../../specs/273-paid-traffic-analytics/validation/t113-installed-jobs-design-review-20261031.md).
  Первый разбор нашёл два проектных пробела: конечный проверенный список host jobs с
  косвенными вызовами и охват планировщиков всего PG-кластера. Требования
  ясны,117/0, но исходный проект HOLD/HIGH2; реализация требует уточнения этих
  двух алгоритмов. Установка прежних PostHog timers не заменит локальный цикл.
- [ ] Уточнить оба алгоритма и выполнить цельный цикл T113:
  initial/backup/verify/restore, ежедневные команды03:10/03:15UTC,
  действительные подтверждения/возврат продукта/CD и только затем admission.
  Не подменять рабочий путь очередным отдельным helper или ручным PASS.
- [ ] Принять способ увеличить доступное место без удаления данных: подтверждён
  аварийный резерв ext4 около 95,58 ГБ, подготовлен вариант 4 ГиБ с условиями
  возврата прежнего значения. Это добавит около 91,28 ГБ обычным процессам; физические
  данные/свободные блоки не меняются. [Независимый разбор](../../specs/273-paid-traffic-analytics/validation/t116-ext4-reserve-review-20261031.md)
  подтвердил расчёт и проект для решения владельца; достаточность именно 4 ГиБ
  для аварии общего узла не доказана. Решение запрошено, резерв не менялся;
  запас для копий, восстановления и временных файлов принимается отдельно.
- [x] Снять [предварительный каталог всех баз PostgreSQL](../../specs/273-paid-traffic-analytics/validation/t113-cluster-inventory-20261031.md).
  Шесть баз, каталоги пяти прочитаны без изменения прав; закрытая `template0`
  не открывалась. Предварительная загрузка библиотек и её переопределения пусты.
  `btree_gin` и `convert_ts` Temporal учтены в проекте J2; их полная проверка
  в рабочем операторе ещё нужна.
- [x] [Повторно принять проект J2](../../specs/273-paid-traffic-analytics/validation/t113-cluster-design-review-20261031.md).
  Независимый разбор PASS, P1/P2/CRITICAL/HIGH0,117/0. Учтены сохранённые
  базы для отката после восстановления; удалять их ради проверки не требуется.
- [ ] Реализовать J2 в общем цикле T113 после закрытия J1.
  Дополнительно прочитан список объектов systemd: 523 установленных файла,
  1206 загруженных объектов, в том числе 24 установленных и 14 загруженных
  таймеров. Это исходная инвентаризация, не проверка всех косвенных вызовов
  и не закрытие J1. Фактический пояс сервера `Europe/Amsterdam`; запуск
  в 03:10 UTC нельзя выводить из локального времени cron или одной строки `CRON_TZ`.
  Документация установленного cron прямо указывает: `TZ` меняет окружение
  команды, но не время её запуска. Перед установкой нужно принять рабочий
  способ запуска в UTC; общий пояс сервера ради этого не меняется.

### Измеримость существующего размещения — 31 октября

- [x] Принять [уточнение UTC-расписания/attempt](../../specs/273-paid-traffic-analytics/validation/t113-scheduled-attempt-design-review-20261031.md):
  независимый проектный PASS, P1/P2/CRITICAL/HIGH0,117/0. Это ещё не код,
  установка или полный J1; косвенные задания и недоступные административные
  user-systemd корни остаются открытыми. Автоматические apt обновления включены;
  их hooks требуют проверки, настройки не менялись.

- [x] Выполнить просроченный контроль ссылки Нейрокаталога: карточка HTTP200,
  ссылка на сайт есть; без UTM и с noreferrer источник может теряться.
  [Наблюдение и проверенный черновик](promotion-execution-2026-10-16.md#нейрокаталог-контроль-существующей-ссылки--31102026).
  Три публичные метки прошли существующий sanitizer локально, без записи событий.
- [ ] После рабочего включения измерения решить вопрос отправки просьбы
  заменить только href; письмо пока не отправлено, прежние визиты каталогу
  не приписываем. Оценить будущие подтверждённые переходы/активацию/оплаты
  15.11 и13.12; нет данных об эффективности — не считать их нулём.

### TenChat: гостевой путь после полного периода — 31 октября

- [x] Выполнить отложенный контроль G050 в публичном браузере с JavaScript:
  [нажатие на карточку требует входа](promotion-execution-2026-10-16.md#tenchat-настоящий-гостевой-переход--31102026),
  переход на ГРАФ не состоялся. Показанные9 просмотров не являются9 людьми
  или визитами; наши проверки могли влиять на число. Пост/сообщения не менялись.
- [x] 01.11 проверить обнаружение прежнего поста поисковым сервисом:
  найден текст с адресом руководства и меткой TenChat; извлечение страницы
  не доказывает гостевой переход или визиты. Подробности и ограничения —
  [в текущем отчёте](measurement-baseline-2026-11-01.md#дополнительное-публичное-наблюдение--1-ноября).
- [ ] Подтверждённые целевые переходы/активации/оплаты из TenChat остаются
  неизвестными; G050 и AC06 не закрываются. Новый пост/повтор сейчас не обоснован.
  Для следующего согласованного Product Radar до публикации проверить гостевой
  переход к руководству, затем измерять внешние результаты после выпуска.

### Основание запуска измерения — 31 октября

- [x] Проверить происхождение выбранных файлов APT, обслуживающего обновления
  сервера: официальный ключ, подписанный индекс, пакет и установленные bytes
  совпали для шести файлов и пяти служебных файлов пакета.
  [Доказательство и границы](../../specs/273-paid-traffic-analytics/validation/t113-full-operator-design-20261030.md#j1-проверенная-поставка-и-следующий-проект-блокировок--31102026).
  Это подготовка достоверного измерения, не трафик или продажи.
- [ ] Завершить конечный разбор установленной платформы и модель блокировок
  по [независимому разбору](../../specs/273-paid-traffic-analytics/validation/t113-platform-trust-review-20261031.md).
  Подключённые сторонние источники и noble-proposed не считаются автоматически
  принятыми. Обновления безопасности не отключены. P1a/P1b, полный цикл F273,
  ресурсы и T112 остаются открытыми; рабочий T0 ещё не назначен.

- [x] Проверить выбранные штатные блокировки на пустой временной базе:
  пять причинных Linux-проверок прошли; при занятом lists lock служебный
  Pre-Invoke не запускался. Исходники точных apt/dpkg подтверждены через
  подписанный источник. [Результат и границы](../../specs/273-paid-traffic-analytics/validation/t113-full-operator-design-20261030.md#l1-аутентифицированные-исходники-и-пять-native-проверок--31102026).
  Это исследование до реализации общего оператора, не выпуск/включение
  аналитики, не полная независимая приёмка платформы и не коммерческий результат.

- [x] Отдельно проверить публичную доступность при потере SSH: 31.10 в
  13:44:56–13:44:57 UTC главная и robots.txt ответили HTTP 200. SSH отклонён
  до входа (`Connection refused`); дополнительная серверная проба не исполнилась.
  Это доступность двух адресов, не проверка входа, результата, оплаты или трафика.
- [ ] Завершить L6 current generation/admission и полный J1: выбран
  [один owner L2/L5](../../specs/273-paid-traffic-analytics/validation/t113-full-operator-design-20261030.md#l2l5-один-владелец-в-существующем-runtime-child),
  но после изменения серверного окружения старое подтверждение готовности
  не должно разрешать аналитические события. Это условие ещё не реализовано.

- [x] Выбрать и независимо проверить [архитектурный способ отзыва допуска при изменении окружения](../../specs/273-paid-traffic-analytics/validation/t113-platform-invalidation-design-20261031.md):
  I1/I2 закрыты, новых P1/P2 нет. Это решение до реализации, без root-доступа
  из API и новой службы. Фактический охват серверных обновлений/отложенных
  действий, полный допуск, выпуск, T0 и коммерческие критерии остаются открытыми.

### G055: подготовка трёх проверок продукта — 31 октября — снято с исполнения

**Историческая подготовка.** После ответа владельца 31.10 личные приглашения
отменены. Список кандидатов не используется для рассылки. Отправок не было.
Оставшиеся ниже шаги этой прежней схемы больше не исполняются.

31.10.2026. Полоса: **docs-only / mechanical**; подготовка по плану
продвижения, без изменения продукта, настроек или отправки сообщений.

#### Проверенные факты

- Поиск сохранённых деловых контактов дал три предварительных кандидата:
  две коммерческие и одну техническую руководящую роль. Это поля адресной
  книги, а не доказанные текущие должности или согласие участвовать.
- Подготовлены три коротких адресных приглашения и три вопроса после проверки:
  прежний способ работы, первый барьер/исправления и причина готовности платить.
- Имена и тексты с обращениями сохранены только в закрытом локальном файле:
  каталог 0700, файл 0600, исключение из Git проверено. Номера телефонов,
  почта, фотографии и идентификаторы контактов туда не копировались.
- Ссылка на опубликованный учебный результат с общей меткой `pilot_protocol`
  проверена техническим HTTP-запросом 31.10: HTTP 200, раздел `graf-result`
  и путь к встречам присутствуют. Это не визит участника или приёмка загрузки.
  В метке нет личности получателя; по ней нельзя приписать переход одному человеку.
- Отправлено **0** приглашений, получено **0** ответов. Регистрации, активации
  и оплаты не измерены. Действий с аккаунтами кандидатов не было.

#### Границы проверки

Один опубликованный учебный пример не доказывает качество на рабочей записи
участника. Приглашение предлагает обратную связь по его сценарию; загрузка
допустима только для разрешённой ему записи. Содержание разговора для
маркетингового разбора не требуется. Участие не даёт разрешения публиковать
цитату, имя или отзыв; такое разрешение нужно отдельно.

Подарочный доступ и новые коммерческие условия не обещаны. Намерение платить
не считается оплатой. До принятого рабочего T0 действия не относятся к новой
когорте; источник и ранние данные нельзя восстановить догадкой.

#### Оставшаяся последовательность

- [x] Найти три предварительных деловых контакта по целевым ролям.
- [x] Подготовить приглашения и три вопроса без обещаний точности и продаж.
- [x] Проверить публичную ссылку и отсутствие персональных данных в её метках.
- [x] Исключить персональные сведения из отслеживаемых Git файлов.
- [ ] Владелец подтверждает уместность обращения и актуальность роли кандидатов.
- [ ] Принять выпуск и измерение; выбрать конкретные каналы и получателей.
- [ ] Получить прямое поручение на финальные адресные отправки; затем отправить
  каждое согласованное приглашение один раз и сохранить проверяемый исход.
- [ ] Провести минимум три разбора фактических ответов; отказ и отсутствие
  ответа сохранить отдельно от положительного результата.

**G055 остаётся частично выполненной; G056, трафик и продажи не закрыты.**
Приоритет выпуска и измерения перед Product Radar сохранён.

### Масштабируемое привлечение — очередь с 31 октября

| Порядок | Работа и результат | Дата проверки | Зависимость |
|---|---|---|---|
| 1 | Собственный редактируемый шаблон рабочего протокола и самостоятельный публичный разбор | 31.10 | Факты руководства и проверка файла; без контактов |
| 2 | Проверить доступные кабинеты: источник, целевые страницы и индексирование двух руководств | 04.11 | Доступ к кабинетам; без новой настройки IP/провайдера |
| 3 | Один согласованный публичный опыт со ссылкой на шаблон; до отправки проверить правила и переход гостем | После готового текста и поручения | Условия площадки; измеримость визитов отдельно от полной воронки |
| 4 | Усилить существующее руководство скачиваемым файлом, не создавать дубли под синонимы | Ближайший штатный выпуск | Проверка документа, изолированный PR и выпускные ворота |
| 5 | По фактическому запросу/барьеру улучшить второй вход — расшифровку готового файла | После данных 04.11 | Не обещать бесплатность, отсутствие входа и непроверенные форматы |
| 6 | Оценить опубликованный опыт за 7/14/28 полных дней; повторить только источник с подтверждёнными переходами | От даты публикации | Совместимые определения метрик, неизвестное отдельно |

Новый массовый контент не означает массовую рассылку. Платные размещения,
покупка ссылок, накрутки и сообщения читателям лично в этот план не входят.
При отсутствии поисковых показов работаем с индексацией и полезностью страницы;
при показах без кликов — с запросом и заголовком; при визитах без регистраций —
с предложением и путём начала; при регистрациях без результата — с продуктовым
барьером. Для каждого решения нужны соответствующие данные, не число коммитов.


### Шаблон рабочего протокола — проверенная подготовка 31 октября

Полоса **docs-only / mechanical**. Подготовлен собственный редактируемый
Word-шаблон: первая страница для заполнения, вторая — инструкция и вымышленный
пример. Сторонние шаблоны и частные записи не использованы. Файл содержит
один адрес публичного руководства с метками источника; макросов, вложений,
комментариев и личных метаданных нет. Две финальные страницы просмотрены,
таблицы и переносы читаемы. Проверка доступности: 0 замечаний.

- [x] Подготовить и проверить файл Word, 39 652 байта;
  SHA-256 `db3382c12973eaa95a4c1737094386c77a6c5877faf0e630cad914a5c4906692`.
- [x] Подготовить самостоятельный публичный разбор с формой, примером и одним
  переходом на руководство. Скачивание еще не опубликованного файла не обещается.
- [x] Проверить существующее участие в `t.me/productradar_chat`: в карточке
  есть действие «Покинуть» и поле сообщения. Новая заявка не нужна и не подана.
- [x] Добавить файл и ссылку к существующему разделу `#template` отдельным
  редакционным PR от свежего `origin/master`; не смешивать с F273.
  Подготовлен [PR #7833](https://github.com/yshishenya/graf/pull/7833),
  source `0a68dd30b85d78929d7e749ffc5bff6cffc77c19`. PR открыт, слияния
  и публикации файла на сайте ещё не было на31.10; выпуск принят01.11 ниже.
- [x] После штатного выпуска v2026.11.01.1 проверить гостевое скачивание:
  HTTP200,39652 байта, SHA-256 совпал. Публичный адрес обратной ссылки из
  DOCX проверен HTTP-запросом:200. Макет двух страниц принят31.10;
  нового ручного открытия в Word этой проверкой не выполнялось.
- [ ] Перед новым публичным сообщением завершить проверку правил, отсутствия
  дубля и измерения. Конкретное поручение на пакет Product Radar получено ниже.

Локальные материалы находятся в закрытом ignored-каталоге
`.dev/growth/mass-traffic-20261031/`. Самостоятельный разбор не выдается за
разрешенный формат #мойпродукт: для него нужен текст по форме площадки.
G055/G056, M01–M03 и AC01–AC06 остаются открытыми. Нового внешнего сообщения,
публичного скачивания, подтвержденного визита или регистрации этот срез не доказывает.

### Product Radar: готовые тексты и продолжение — 31 октября

- [x] Завершить [пакет из трёх окончательных текстов](productradar-final-package-2026-10-31.md):
  пост по форме #мойпродукт, публичный ответ revovoxAI и публичный ответ
  «Досмете». Две исходные публикации прочитаны целиком; ответы не изображают
  использование продукта и не рекламируют ГРАФ.
- [x] Повторно прочитать официальную форму рубрики; проверить поиск «ГРАФ»
  в чате. Явного поста о сервисе среди выданных результатов не обнаружено;
  домен ранее не дал результатов. Перед отправкой проверка повторяется.
- [x] Проверить целевое руководство с метками источника: HTTP 200; текст
  сверён с открытой страницей. Скачивание невыпущенного Word не обещается.
- [x] Проверить свежие результаты PR #7833: `governance-fast` и `pr-metadata`
  прошли; `macos-pr` не принят из-за отсутствия native proof во время
  официального отключения macos-14. Общую миграцию F211/#7834 ведёт другая
  задача; CI параллельно не меняем. Замороженного общего кандидата нет.
- [x] По прямому разрешению владельца включить ежедневное продолжение
  в этой задаче в 09:00 Europe/Istanbul: проверка PR/доступных метрик и
  выполнение независимых пунктов плана. Без уведомлений при неизменном
  состоянии. Конкретное разрешение на три текста получено отдельно ниже.
- [x] Получить разрешение владельца именно на готовый пакет: «Да, эти три текста
  разрешаю после проверок». Разрешены два публичных ответа (revovoxAI, «Досмета»)
  и один пост #мойпродукт из связанного файла, каждый ровно один раз,
  после принятых выпуска и измерения и повторной проверки правил, дубля и ссылки.
  Повторное разрешение не требуется; отправка пока не выполнена.
- [ ] После принятых измерения и выпуска опубликовать согласованный пакет
  один раз, затем оценить результат за 7/14/28 завершённых дней.

Полоса этого дополнения — **docs-only / mechanical**. Коммерческие результаты
не подтверждены; M01–M03, G055/G056 и AC01–AC06 остаются открытыми.

Проверка Метрики 31.10: счётчик `110519381`, семь завершённых дней
**24–30 октября**, 100% данных, сегмент и цель не выбраны. Обзор показывает
0 просмотров / 0 визитов / 0 посетителей; стандартный отчёт «По источникам
трафика» подтверждает «Визиты за отчётный период: 0» и «Нет данных для
выбранного периода». Это ноль зарегистрированных счётчиком визитов, а не
доказанный ноль всех посетителей: полнота охвата ещё не принята. Нули списка
счётчиков не использованы — там есть предупреждение о временном сбое.
Регистрации и оплаты этим отчётом не установлены; T0 не установлен.

Обновление выпуска 31.10 после слияния #7835: PR #7833 перенесён без
конфликтов на `e1bdbc06485010068b4abb0e426fb9908207188c`; новый source —
`5cd60ea8c22a3aaea3acc09f3d6a64405035b7a5`. Повторно прошли 82 профильные
проверки (1 проверка PostgreSQL остаётся полному прогону), GET/HEAD, MIME,
размер и точные байты DOCX. Метаданные PR обновлены и проверены.
Исходный `governance-fast` 41225935177 остановился до тестов:
`CI APT preparation: unsupported Ubuntu mirror source`. Ошибка передана
в согласованную задачу CI; этот чат общий CI параллельно не меняет.
Слияния, Full и выпуска шаблона пока нет.

Итог проверки и слияния 31.10, 21:19 по Стамбулу:

- [x] Повторить исходный `governance-fast` 41225935177 без изменения CI:
  attempt 2 прошёл; отказ APT attempt 1 сохранён как история.
- [x] Принять окончательный source `0170642b74bc700431156371fa638071e3e78287`
  на базе `79a490e4c626c379470942d20bdf7c827caee278`: source checks
  `governance-fast` 41228038503, `macos-pr` 41228038459 и `pr-metadata`
  41228046146 успешны; общий `validate-pr-checks.py` перед слиянием — PASS.
- [x] Слить PR #7833 обычным защищённым squash:
  `0a61a0c46c3f88a36f9ccd9c77e6a71a75131edf`. Согласованное окно слияний
  освобождено; CI, GRAF Dev и production этим действием не изменялись.
- [ ] Включить шаблон в штатный выпуск с его Full/CD и проверить скачивание
  на рабочем сайте. Слияние не означает публикацию файла или внешний визит.

### Серверное измерение — чтение 31 октября после восстановления SSH

За **24–30 октября по UTC** обезличенные счётчики сохранили 313 запросов
категории `external` и 329 категории `automated`. Из первой категории:
главная — 100, руководство протокола — 30, Zoom-руководство — 26 запросов.
Это обращения к страницам с возможными повторами, а не люди или сессии.
Их нельзя складывать с Метрикой или считать выполнением M01/AC02.
Период Метрики использует московский часовой пояс, поэтому прямое сравнение
суточных границ также некорректно. Малые корзины менее трёх не раскрывались.

Действующая конфигурация: публичная аналитика включена, обезличенный счётчик
включён, продуктовая аналитика выключена, провайдеры отключены. Собственные
адреса для классификации не настроены. Категория `external` поэтому может
включать наши проверки и нераспознанных ботов; `filters_verified=false`.
Присутствует малая корзина с меткой TenChat, но она не доказывает нового
внешнего человека или регистрацию. Подтверждённые целевые визиты остаются
неизвестными, а не приравниваются к 313 или к нулю.

Выполнены только чтение настроек и ограниченные запросы в транзакции
`READ ONLY` с таймаутом. Настройки, учётные записи и рабочие данные не менялись;
T0 не установлен. Сначала принимаются измерение и штатный выпуск, затем
разрешённая владельцем публичная публикация и оценка завершённых периодов.

### Причина отсутствия клиентского измерения — 31 октября, 19:12 UTC

- [x] Установить фактическую причину: общий флаг публичной аналитики `true`,
  но версия согласия в runtime `2026-08-13.1` не совпадает с требуемой кодом
  `2026-10-22.1`. Итоговые `enabled` и `consent_ui_enabled` — `false`;
  выбор согласия и контроллер Метрики не подключаются. Прежняя запись
  «публичная аналитика включена» означает только общий флаг, не работающее
  клиентское измерение. [Доказательство и конечная проверка исправления](public-counter-diagnosis-2026-10-31.md).
- [ ] После штатного выпуска принять и восстановить публичное измерение
  по актуальному добровольному согласию; существующую проверку версии
  не удалять. До независимой приёмки настройки не меняются.
- [ ] Отдельно завершить общий допуск F273/T113 и T112, назначить единственный
  T0 и только после условий отправить разрешённый пакет Product Radar.

Ноль в Метрике не подтверждает отсутствие трафика. Внешние визиты,
новые регистрации и оплаты по-прежнему не приняты.

### Выпуск и измерение — 31 октября, 19:31 UTC

- [x] Подготовить и слить серверный выпуск `v2026.10.31.1`: [PR #7843](https://github.com/yshishenya/graf/pull/7843),
  итоговый source `914dc291bf4e3b832c1575b657280f9e1ebbd1b8`.
  Проверены все 33 PR диапазона, заморожены общий состав и кандидат;
  `train-validate --current` и `validate --current` прошли повторно.
- [x] Выполнить единственный `release-full` кандидата
  `rc-20261031T191750Z-f4a3d15c43fb`: [run 41236519294](https://github.com/yshishenya/graf/actions/runs/41236519294),
  начат 31.10 в 19:56:14 UTC после восстановления Actions API. Результат —
  **FAIL**: пять отказов тестовых предусловий в трёх частях серверного набора;
  macOS, статические проверки и остальные части прошли. Это завершённое
  диагностическое действие, не приёмка выпуска. Повтор этого кандидата запрещён.
- [x] Исправить предусловия без ослабления защит, принять новые PR-проверки
  и заморозить новый source/train/candidate. [PR #7846](https://github.com/yshishenya/graf/pull/7846):
  собственные тестовые БД на 0106, две существующие таблицы 0107 в описи RLS,
  актуальное требование независимого кода и прав на материалы. 44 профильных
  теста и независимое ревью прошли; обязательные GitHub-проверки выполняются.
  Рабочий код и миграции не изменены. Окно выпуска согласовано и сохраняется.
- [ ] После одного успешного Full нового кандидата выполнить штатные
  dry-run/CD, публикацию и публичную приёмку. Рабочий сервер пока на
  `976f310f9fff09b96a1e6fcec99cb43f4bb706ae`; DOCX этим ещё не опубликован.
- [x] Сверить настоящие юридические страницы и опубликованный контроллер
  каноническим проверяющим модулем: одно расхождение версии конфигурации;
  тексты и контроллер согласованы. [Хеши, флаги и настройки кабинета](public-counter-diagnosis-2026-10-31.md#сверка-опубликованных-текстов--1930-utc).
- [ ] Принять относящийся к публичной Метрике остаток T105/T106/T111 и
  сценарии добровольного выбора/отзыва; до этого версия и сбор не включаются.
- [ ] После принятия измерения/T0 повторить правила, поиск дубля и целевую
  ссылку, отправить три уже разрешённых текста Product Radar по одному разу.

Подготовленный выпуск не включает новую сборку macOS и не включает
продуктовую аналитику/IP. Эти проверки не подтверждают трафик или продажи;
M01–M03 и AC01–AC06 сохраняют прежнее состояние.


### Новый кандидат и повторный отказ — 31 октября, 20:44 UTC

- [x] Слить исправления тестовых предусловий PR #7846 после трёх обязательных
  проверок точного SHA/base; merge9984260a3b9e455fe1fdb78f823ca41f554bc460.
- [x] Принять подготовку PR #7848 и source
  `4a6220af6f74d29eb2186ded8e1e247e621d9a15`, проверить все35 PR диапазона,
  заморозить train/candidate и проверить их неизменность.
- [x] Выполнить один Full нового кандидата
  `rc-20261031T203234Z-f8be76f40a99`:
  [run41239402369](https://github.com/yshishenya/graf/actions/runs/41239402369)
  завершён **FAILURE**. Десять частей static/macOS/PostgreSQL успешны,
  shard2 остановился до тестов на `unsupported Ubuntu mirror source`;
  aggregate отказал из-за неполного набора. Это не приёмка выпуска.
- [x] Сохранить причины и окончательные метаданные; запретить повтор данного
  кандидата и CD. Окно слияний освобождено согласованной задаче репозитория.
- [ ] Получить фактический формат APT на AWS, исправить узкую несовместимость
  без ослабления доверия и тестов. Владелец F211/T110 —
  [#7849](https://github.com/yshishenya/graf/issues/7849); предварительное
  независимое ревью5/0 PASS разрешает только временное чтение безопасных
  метаданных. Ссылка образа в upstream возвращает404; URI пока не угадан.
- [ ] На свежей согласованной основе принять новый кандидат, один успешный
  Full и штатный выпуск. Runtime, DOCX, измерение/T0 и Product Radar пока
  не изменены; внешних отправок нет.

Полоса этого дополнения — docs-only / mechanical. Технические проверки
не считаются целевыми визитами, регистрациями или продажами. M01–M03 и
AC01–AC06 открыты. Автоматическое продолжение обновлено с новым отказом;
при неизменном состоянии уведомления не требуются.


Обновление01.11 по Стамбулу: открыт диагностический [PR #7850](https://github.com/yshishenya/graf/pull/7850).
Два безопасных набора по8 исполнителей завершены, но все16 оказались Azure
с прежним форматом. Источник AWS не установлен; это не исправление APT.
Новые выборки не планируются. F211/T111 добавляет безопасное объяснение в
уже существующую точку отказа; неизвестный источник остаётся запрещённым,
временный workflow удалён. T110/#7849 и выпуск открыты.
T111 прошла независимое ревью требований и реализации:5/0, P1/P2/HIGH0.
Причинная проверка: до изменения30failed, после него полный существующий
профиль273passed за87,33с; bash/actionlint/Ruff/process/governance/fragment/
diff PASS. Коммит сохранён, PR #7850 обновлён на свежей основе `c1d8c31690ea27050952b82c62413cd019181614`,
source `4445a3f234f857eadc9c046e41ded7d5618a0330`; обязательные проверки точной
версии следуют отдельно. Это диагностическое сообщение, а не исправление
AWS или успешный выпуск. Новых выборок и повторов failed кандидата нет.
Публикации Product Radar ещё не отправлены.


### Проверка поиска и серверная граница аналитики — 1 ноября

- [x] Повторно прочитан живой Google Search Console: 02–29.10 — 0 кликов,
  4 показа, только главная. За3месяца6показов/0 кликов — другое окно.
  Индекс всё ещё датирован 23.10: 5/15.
  [Подробный снимок и пределы](measurement-baseline-2026-11-01.md).
- [x] Подготовлена и независимо проверена серверная часть F273/T106: context,
  relay и delivery перечитывают действующий реестр перед отправкой;
  неизвестное или отозванное основание закрывает public передачу.
  Существующая последняя проверка PostHog сохранена.
  Код сохранён и отправлен в ветку, source
  `7efde18cbbaa59e9d564389b9aa9d72d982bd190`. Независимый checklist 5/0,
  focused 30 passed / 0 skips, modal 1 passed, PostHog 8 passed, Node PASS.
- [ ] Принять PR этой серверной части на актуальной основе после PR #7850;
  рабочие флаги/SDK/редакция не менялись. Этот срез не принимает весь T106/T0.
- [ ] Закрыть оставшиеся проверки старых вкладок, отзыва согласия и настоящего
  внешнего SDK. Официальный метод Яндекса `destruct` найден; наличие метода
  ещё не доказывает отсутствие сетевых передач после отзыва.

Прирост трафика и продажи этим проходом не подтверждены. Разрешение на ровно 3 сообщения
Product Radar сохранено; отправка ждёт принятых выпуска/измерения/T0.


Продолжение 01.11: согласовано окно без новых слияний, чтобы принять
PR #7850 и затем готовую T106 последовательно. В T106 дополнительно
исправлен актуальный локальный выбор открытой вкладки:

- [x] Воспроизвести отправку после чужого отзыва до storage event.
- [x] Проверять сохранённый выбор перед управляемой отправкой, при изменении
  хранилища и возврате страницы; старое уведомление не перезаписывает отказ.
- [x] Использовать штатный destruct с сохранением запретов при ошибке,
  очищать только собственную очередь данного счётчика; повторное явное
  согласие не создаёт дополнительных обработчиков.
- [x] Принять Node18 сценариев/0skips и focused53passed/0skips с настоящей
  формой CookieConsent; независимое review/converge5/0,P1/P2/HIGH0.
  Код сохранён и отправлен: `0330441c5ef3d6dbedc71bbd58db9f69ef144724`.
- [ ] Принять точные PR проверки и штатный выпуск. Серверный global
  permission для активной вкладки, индивидуальный server revoke, настоящая
  автономная сетевая остановка SDK, полный T106 и T0 остаются открытыми.

Проверки не используют частные встречи или реальные рекламные цели.
Рабочие SDK/флаги/редакция не включены. Это подготовка достоверного
измерения, а не подтверждение роста посетителей или продаж.


### Последовательное принятие исправлений — 1 ноября, 21:54 UTC 31 октября

- [x] Принять PR #7850: три обязательные проверки source
  `4445a3f234f857eadc9c046e41ded7d5618a0330` / base
  `c1d8c31690ea27050952b82c62413cd019181614` прошли; общий validator
  до и после защищённого squash — PASS. Merge
  `f4d68a10d9bbe091dadfede8da1a9c3880e61f3a`. Это безопасная диагностика
  прежнего отказа, фактический источник AWS и T110 остаются открытыми.
- [x] Перенести оба готовых среза T106 на этот master без конфликтов,
  сверить прежние контрольные суммы JS/Node/server и создать
  [PR #7853](https://github.com/yshishenya/graf/pull/7853), source
  `84a7ba4bd450f61c3042a7c15427d49c07deffd2`. PR прикреплён к задаче.
- [ ] Принять обязательные проверки PR #7853 точного source/base,
  выполнить защищённое слияние и освободить согласованное окно.
- [ ] Повторить точечную проверку индекса руководств: Mac сейчас
  заблокирован, интерфейс Search Console в этом проходе недоступен.
  Нового вывода о состоянии индекса и заявок на индексирование нет.

Штатного выпуска, рабочего включения измерения и T0 пока нет. Ровно три
разрешённых сообщения Product Radar сохраняются в очереди без повторного
запроса разрешения. Трафик и продажи этими действиями не подтверждаются.
Полоса дополнения: docs-only / mechanical.


### Приёмка серверной и браузерной частей T106 — 1 ноября

- [x] Принять обязательные проверки PR #7853 source
  `84a7ba4bd450f61c3042a7c15427d49c07deffd2` / checked base
  `f4d68a10d9bbe091dadfede8da1a9c3880e61f3a`: governance-fast41245762014,
  macos-pr41245761999 и metadata41245762023 — PASS. Общий validator
  до и после защищённого squash — PASS; merge
  `5c630a0f3381fd9a3ea4dae155b0acc0148f285a` в22:02:24UTC31.10.
- [x] Освободить согласованное окно двух PR и сообщить задаче репозитория.
  Она принимает свои документальные #7852/#7854, затем согласована наша
  сверка статуса T111: [PR #7855](https://github.com/yshishenya/graf/pull/7855),
  без кода. Основу #7855 обновить один раз после обоих соседних слияний.
- [x] Сверить свежий ресурсный снимок:327118155776байт доступны из
  1880373706752,17,40%; inode11%. Ниже действующего порога20%.
  Файлы/резерв/порог не менялись.
- [ ] Получить проверенный пиковый расчёт полного backup/restore/staging
  и принять достаточное место по T113/T116; текущие размеры старых копий
  и гипотеза root reserve4ГиБ этого не доказывают.
- [ ] Принять оставшуюся T106, T112/T113, рабочий выпуск/измерение/T0.

Принятые два среза не закрывают весь T106. Runtime, внешний SDK, редакция
согласия и T0 не менялись. Три сообщения Product Radar ещё не отправлены.
Коммерческие M01–M03/AC01–AC06 открыты. Полоса дополнения — docs-only.


### Достоверность SDK и место — 1 ноября, продолжение

- [x] После обоих соседних документальных слияний один раз перенести
  #7855 на master02cbe14b8470cd76dfba9bed1fafbad425638a24; три точные
  проверки и общий validator до/после PASS. Merge
  `3aa38ce2568e5bb89c8a5a763c19ae51d5f82d29`,22:13:06UTC31.10.
  T111 отмечена выполненной; фактический AWS/T110/#7849 открыты.
- [x] Уточнить только metadata объектов:1687,12159601083байта, два
  одинаковых списка. Нижний дефицит с порогом20% и тремя объектными
  наборами —85,44ГБ ещё без БД/временных файлов/роста других служб.
  Это не верхняя безопасная оценка; reserve/файлы не менялись.
- [x] Проверить настоящий SDK отдельно в изолированном браузере:
  официальный tag.js208600байт, SHA72dadb1a319174bf611e44d0a70ed9569fb3c72fdd685223ac6091fc3ef0db9e.
  До отзыва3watch attempts и созданный instance; после destruct0новых
  attempts за20с, instance удалён. Все HTTP/WebSocket локально обработаны
  или заблокированы. Это analytics-only с учебными backend replies,
  без контроллера ГРАФ, не приёмка всего SDK/runtime/T0.
- [x] Выполнить focused профиль настоящего SDK с GRAF/CookieConsent:
  4/4 сценария PASS (/, /download × same/cross-tab), до отказа3/6watch,
  после0attempts20s и instance удалён. Все HTTP/WS локально перехвачены.
  Найден и исправлен настоящий дефект замены ym.a: SDK push сохраняется
  обратным splice. Node RED/GREEN и67 прежних проверок0skips PASS;
  negative destruct и closed-page controls PASS. Independent requirements5/0,
  implementation/converge P1/P2/HIGH0.
- [x] Принять [PR #7857](https://github.com/yshishenya/graf/pull/7857):
  source66e705ec22f5346f6b42befffac94d18d864c36d,
  base638cf598269a717258e77140d7e28801257b06d0;
  governance-fast41249428787, macos-pr41249428785, metadata41249429009 PASS.
  Общий validator до/после merge PASS. Merge
  ca02e2cf9bb4d761cc1d24bde230a8071c078361,31.10 22:50:55UTC.
  Окно слияний освобождено; #7696/T106 остаются открытыми.

Публичный tag.js с Mac вернул404; с рабочего сервера тот же адрес200.
Причина различия не установлена, общий сбой SDK не объявляется.
Ровно три Product Radar сообщения остаются неотправленными до принятых
выпуска/измерения/T0. M01–M03 и AC01–AC06 не закрываются этими проверками.


Ограничение нового SDK профиля: analytics-only, учебные backend replies,
конечные20s. Replay, настоящие settings/readback, global/individual server
revoke, runtime/T0 и весьT106 остаются HOLD. Три Product Radar сообщения
по-прежнему не отправлены. Последний read-only Docker system df показал
build cache65,51ГБ, reclaimable18,74ГБ; это меньше прежнего нижнего дефицита
85,44ГБ. Images91,32ГБ reclaimable не приняты как мусор: rollback/источники
не проверены, удаления/очистки не выполнялись. Полоса дополнения docs-only.

## Дополнение 1 ноября: открытая поисковая видимость

- [x] Проверены запросы `"rec.2brain.pro"`, `site:rec.2brain.pro/guides/`
  и `ГРАФ расшифровка встреч протокол` через доступный веб-поиск.
  В общей выдаче найдены существующие [карточка ailist](https://ailist.ru/tools/graf/)
  и [статья TenChat](https://tenchat.ru/media/6259494-neyroset-sostavila-protokol-chto-proverit-pered-otpravkoy-komande).
  Отдельный запрос `site:rec.2brain.pro/guides/` вернул пустой результат.
  Это ограниченный снимок одного поискового инструмента: он не доказывает
  отсутствие индексации во всех поисковиках, позиции, переходы или продажи.
- [ ] После доступа к кабинетам сопоставить текущие страницы и запросы с GSC
  и Вебмастером. Повторная проверка доступа: Mac locked, поэтому новых чисел
  визитов/регистраций/оплат нет; недоступное измерение не записано нулём.

Повтор TenChat и новые каталоги без доказанного результата не назначаются.
Приоритет сохраняется: текущий выпуск → измерение/T0 → уже разрешённый
опыт Product Radar → разбор завершённых периодов.

## Приёмка рабочего выпуска 1 ноября

- [x] Серверный [v2026.11.01.1](https://github.com/yshishenya/graf/releases/tag/v2026.11.01.1)
  опубликован на принятом source d7d87beec; точные доказательства сохранены в
  [отчёте](measurement-baseline-2026-11-01.md#рабочий-выпуск-принят--0544-utc).
- [x] Шаблон из руководства скачивается гостем и ведёт обратно на руководство;
  17 страниц/404/health проверены, pkg/appcast побайтово сохранены.
- [ ] Измерение/T0: catalog disabled/blocked; полный профиль восстановления,
  доступ для служебной описи и достаточная ёмкость остаются открытыми.
- [ ] Разрешённые три сообщения Product Radar ожидают измерения; новых
  внешних сообщений в этом проходе не было. Трафик/регистрации/оплаты не приняты.

Дальнейший приоритет — измерение и один публичный опыт привлечения. Повтор
полного прогона, каталогов или общей статьи без новой причины не назначается.


## 1 ноября: индивидуальный серверный выбор T106 — промежуточный результат

- [x] Независимо принят точный договор public-consent-control:6/6 требований.
  Scoped analyze C/H0, существующий владелец #7696 синхронизирован, канон243issues PASS.
- [x] В отдельной ветке codex/f273-public-permission-20261101 сохранён серверный
  WIP21c2c088a: control API/commit/CAS, forced RLS, межпроцессный lock у transport,
  deadline6с, ограничение подготовок, правдивый unknown без автоматического повтора.
  Проверены реальные роли, отдельный процесс, отмена, ошибки/cap и настоящий
  PostHog wrapper с учебным транспортом без экспорта consentId/digest/epoch.
- [x] После устранения трёх замечаний scoped source review не нашёл новых P1/P2.
  Профили:50PASS/1deselected, новый модуль11PASS, отмена2PASS;
  ruff/governance/changelog/diff PASS. Это локальная приёмка серверной границы.
- [ ] Завершить browser handshake/доступный pending/retry/actual CookieConsent,
  until_decision и restore всех epoch, итоговую независимую приёмку и PR gates.
- [ ] Принять рабочие измерение/T0 и операционные ограничения; затем проверить
  правила/дубли и отправить ровно три разрешённых Product Radar сообщения.

[Подробный промежуточный отчёт](https://github.com/yshishenya/graf/blob/21c2c088a/specs/273-paid-traffic-analytics/validation/public-consent-control-implementation-20261101.md).
Код не готов к выпуску, PR/merge/CD этого среза не выполнены; большая F273
не переносится. Mac остаётся locked, новые кабинеты не прочитаны. Трафик,
регистрации и оплаты неизвестны, не равны нулю. Цель и её критерии открыты.

## T106: локальная реализация и PR #7878

- [x] Завершить явный браузерный revoke→CAS grant с настоящей CookieConsent,
  доступным pending/retry, неизменяющим чтением и проверкой двух вкладок.
  Кнопка отказа не выдаёт прежнее положительное разрешение; новые grant
  возможны только после отдельного явного действия.8 браузерных сценариев PASS.
- [x] Включить контроль согласия в until_decision/lifecycle/restore:
  после настоящего dump/restore меняются epoch всех строк, включая отрицательные;
  отдельный случай удаления повторяется после восстановления. Профиль40PASS.
- [x] Проверить ежедневную готовность и доставку:179PASS. Найденные независимым
  ревью старые ожидания числа категорий и склеенная строка исправлены;
  полные модули retention/alerting222PASS.
- [x] Сохранить историю общего прогона113PASS/2FAIL, исправить обе ошибки
  проверочных ожиданий/данных и выполнить целевой повтор4PASS. Эти результаты
  не объявляются единым зелёным прогоном115тестов.
- [x] Независимое server/browser/lifecycle review: конкретных открытых P1/P2 нет.
  Ruff изменённых Python-файлов, governance/fragments/diff PASS; временные
  контейнеры очищены. Рабочие данные и настройки не менялись.
- [x] Сохранить код `dedd8dd1e1ea77edafadb8e6c714175be553bc25`, отправить ветку
  codex/f273-public-permission-20261101 и открыть
  [PR #7878](https://github.com/yshishenya/graf/pull/7878).
- [x] Сохранить отказ первого governance-fast: unit-профиль 2561 PASS/1 FAIL
  остановил дальнейшие проверки. На новом SHA исправлены четыре ожидания head
  и две строки оформления миграции 0108; три полных модуля дали **35 PASS,
  2 предупреждения, 0 пропусков**. Независимое ревью: конкретных P1/P2 нет.
  Журнал SHA256 `b336b317f910cd7ae20d9a24816e7fdb470973ce71641761a288489a3e5667aa`.
- [x] Отправить исправление `85fb682fffcbd0f7ffb940fa6ef965620a4d0d25`;
  обновить описание PR через REST и побайтово сверить результат чтения.
  Свежий `pr-metadata` 41302261109 PASS. Первое metadata этого SHA отказало
  до обновления описания; история сохранена. Source governance-fast 41302067610
  и macos-pr 41302067609 ещё выполняются, text-проверки ждут их доказательств.
- [ ] Дождаться трёх обязательных exact-SHA PR checks, общего валидатора,
  защищённого слияния и принятия результата слияния. Full/CD этого нового
  среза не запускались; прежний завершённый выпуск повторять не требуется.
- [ ] Принять рабочее измерение/T0 и отдельные операционные требования;
  затем проверить правила/дубли и отправить ровно три согласованных сообщения
  Product Radar. Доступ к кабинетам пока закрыт: новая проба CUA — Mac locked.

[Полный отчёт среза](https://github.com/yshishenya/graf/blob/85fb682fffcbd0f7ffb940fa6ef965620a4d0d25/specs/273-paid-traffic-analytics/validation/public-consent-control-implementation-20261101.md).
Измерение, T0, T106/T113 и коммерческие критерии открыты. Новых подтверждённых
визитов/регистраций/оплат этот технический этап не устанавливает. Повторных
заявок, статей, личных сообщений или публикаций в канале владельца не было.


## T106: два замечания GitHub устранены — 1 ноября, 14:43 по Стамбулу

- [x] Воспроизвести оба P2 до исправления: отсутствующий status/retry на
  auth-пути и реальную отправку после закрытия provider gate во время DB lock wait.
- [x] Добавить доступный status/retry в настоящий auth-шаблон; проверить
  `/login` и `/sign-up` с настоящей CookieConsent, revoke503 и повтором Enter.
- [x] Повторять public basis и полный PostHog gate после DB lock перед HTTP;
  вынести чтение из event loop, максимум4незавершённых reader на процесс,
  слот удерживается до фактического завершения. Прежние6с deadline,
  транспорт≤5с и отсутствие поздней сети сохранены.
- [x] Причинно проверить lock wait, stalled reader, сохранение revoke,
  отсутствие late send и восстановление ёмкости. Полный control module13PASS.
- [x] Полный повтор6связанных модулей69PASS/2warnings/25.43s/0skips;
  runnerPASS, временный контейнер удалён. Первый67PASS/2browserSKIP сохранён
  отдельно; повтор использует установленный Playwright. Браузер отдельно10PASS.
- [x] Независимое review/convergence: обаP2 закрыты, новыхP1/P2 нет.
  Ruff/governance/fragments/diffPASS. Требования8+baseline4hash совпали;
  задачи и checklist не изменялись, повторных IDs не добавляли.
- [x] Сохранить и отправить `afc48aa93fd3a843012d115fe72dc4b6807342fa`;
  body локально принят и побайтово прочитан после REST PATCH.
- [ ] Принять обязательные проверки нового SHA и common validator;
  только затем защищённое слияние, отдельный новый выпуск и рабочая приёмка.
  Source governance41303116058 ожидает, native41303116057 выполняется;
  text governance41303136910/native41303136900 ждут source proof,
  metadata41303137232 выполняется. Старое metadata до обновления body отказало;
  не использовать успехи прежнего85fb… для текущего commit.

[Текущий отчёт реализации](https://github.com/yshishenya/graf/blob/afc48aa93fd3a843012d115fe72dc4b6807342fa/specs/273-paid-traffic-analytics/validation/public-consent-control-implementation-20261101.md).
Общий журнал SHA256 `4d2908e6493442dc07231f9e3fdf53458df189ad647cbb4496514e054c5c8904`;
независимый lifecycle report SHA256
`03b943bcdbe31f0861e003e82835e0e1202a8752815a350fb99a3a3143afcae4`.
Mac по-прежнему locked; повторная просьба не отправлялась. Рабочие флаги,
T0 и Product Radar не менялись; новых подтверждённых коммерческих данных нет.


### PR #7878: защита ветки и окно выпуска

- [x] На текущем `afc48aa93fd3a843012d115fe72dc4b6807342fa` завершились
  source macos-pr41303116057 и текущий gate41303136900 — SUCCESS;
  metadata41303137232 — SUCCESS. Governance source41303116058 и
  текущий gate41303136910 остаются действующими процессами, не перезапускались.
- [x] Сверить защиту master: строгая актуальность базы, линейная история,
  три обязательных check с app15368 и закрытие обсуждений обязательны.
  К двум исправленным P2 добавлены [ответ об auth](https://github.com/yshishenya/graf/pull/7878#discussion_r4435472532)
  и [ответ о provider gate](https://github.com/yshishenya/graf/pull/7878#discussion_r4435472631);
  оба обсуждения закрыты после независимого ревью и69PASS.
- [x] Согласовать новое короткое окно без слияний с задачей
  «Проверь порядок в репозитории»: подтверждение получено. Её PR #7880
  готов и зелёный, но пока не сливается. Это новое окно; прежнее послеv1
  было освобождено. По завершении нужного окна сообщить об освобождении.
- [x] Сверить будущий диапазон от опубликованного v2026.11.01.1:
  единственный нынешний master-коммит c6f42… — PR #7877/F140;
  common validator этого слитого PR PASS. Следующий состав ожидается
  F140+F273, после защищённого слияния #7878 и подготовки выпуска.
- [ ] Принять оставшийся governance, общий validator до/после слияния;
  затем подготовить новый серверный v2026.11.01.2 по штатному процессу.
  Тег, ветка подготовки и Release такой версии при проверке ещё отсутствовали.
  Подготовка/Full/CD не запускались. Установщик и appcast сохраняются.

Вне Git подготовлен русский черновик заметок выпуска с явными pending
проверками. Он не опубликован и не является доказательством выпуска.
Цель трафика, рабочее измерение/T0 и сообщения Product Radar открыты.

### PR #7878: исправления после окончательного отказа CI

- [x] Зафиксировать терминальный FAILURE source41303116058 на afc48aa:
  changed server4FAILED/316PASS. Прежний локальный69PASS не заменяет отказ.
- [x] Исправить изоляцию четырёх коротких тестовых бюджетов и истории browser
  без изменений рабочего consent.py/6с budget/5с transport. Startup60с
  только до начала race; IPC/pg_locks и запрет поздней передачи сохранены.
- [x] Окончательный4workers повтор69PASS/10warnings/0skips/23.46s, Ruff,
  governance, diff и независимое source review PASS. Сохранено и отправлено
  `5639f1e32a84d89c04bcaf724a0618d5a0770195`. PR body exact readback PASS.
- [ ] Принять новые PR gates этого SHA: source governance41305806033 выполняется,
  source native41305805870 ожидает; текущие governance41305823375,
  native41305823466 и metadata41305823694 выполняются. Общий валидатор
  честно возвращает PendingProof; слияния/Full/CD ещё нет.
- [x] Передать задаче «Проверь порядок в репозитории» конкретную причину
  задержки; получено явное подтверждение продолжения окна. #7880 не сливать
  и не включать в v2026.11.01.2; после Full/CD явно освободить окно.

Измерение/T0, привилегированная опись T113 и достаточная ёмкость остаются
открытыми. Три разрешённых сообщения Product Radar ещё не отправлены.
Коммерческая цель остаётся активной, новые визиты/регистрации/оплаты не доказаны.


### 01.11.2026 — PR7878 принят; подготовка v2 и исправление отката

- [x] Принять три обязательные проверки `5639f1e32a84d89c04bcaf724a0618d5a0770195`
  и common validator до/после защищённого squash PR #7878. Merge
  `8d189785be2b5dca00beb1677cd346cee592231f`,12:43:35UTC. Source
  governance41305806033/native41305805870 и current
  governance41305823375/native41305823466/metadata41305823694 SUCCESS.
- [x] Подготовить журнал и архив F140/F273 для v2026.11.01.2; сохранить
  полный текст ограничения F140 и запрет удаления решений ради отката0108.
  Ветка `release-prep-2026.11.01.2`, commit
  `d5d1d022525f40d2c5b58bcb6856a0bbc512099d`. PR подготовки ещё не создан.
  Две остановки driver до PR сохранены: parser stop-after и объединение140273.
  Повторять prep вслепую нельзя; готовая ветка существует.
- [x] Независимо обнаружить и воспроизвести P1 существующего CD: отказ
  downgrade маскируется последующими командами при условном вызове helper и
  set +e. Реальная изолированная функция вернула0 после отказа17 и опросила
  три роли. Рабочая выкладка удержана до исправления.
- [x] Уточнить F211/T116 в существующих spec/plan/tasks/quickstart и #6989;
  независимый checklist3/0 и scoped analyze C/H/M0 приняты. Реализация
  ограничена тремя явными возвратами ошибки downgrade/query/drop.
  RED4FAIL/1PASS; весь readiness85PASS/1warning/1.86s, связанные
  image/smoke/backup/RLS95PASS/0skips/30.88s. Bash/Ruff/process/fragments/
  governance PASS.
- [ ] Принять независимые code review/converge T116; сохранить PR и пройти
  required exact-SHA проверки и защищённое слияние. Рабочая копия
  `/Users/yshishenya/.codex/worktrees/growth-protocol-result/crisp`, ветка
  `codex/f211-downgrade-error-20261101`. Новых агентов не создавали.
- [ ] После слияния T116 обновить готовую metadata-ветку состава F140/F211/F273,
  создать PR подготовки и выполнить один новый Full и штатный серверный CD.
  **v2026.11.01.2 пока не выпущен; Full/CD нового кандидата не начинались.**
  На production остаётся v2026.11.01.1/d7d87bee.
- [x] Сообщить задаче «Проверь порядок в репозитории» о P1 и точной причине
  удержания выпуска; она подтвердила продолжение окна. #7880 в выпуск
  не включать; окно освободить явно после выпуска или изменения плана.

Измерение/T0 и допустимые внешние визиты, регистрации и оплаты не приняты.
Привилегированная опись T113 и полная ёмкость остаются неизвестными/недостаточными;
не повторять отвергнутую sudo-авторизацию и не обходить через Docker. Три
разрешённых сообщения Product Radar по-прежнему ждут приёмки измерения.
Новых данных о коммерческом росте этим исправлением не получено.


### 03.11.2026 — две сохраняемые копии и проект полного чтения объектов

- [x] Зафиксировать выбор владельца: сохранять два последних комплекта
  `20261101T151338Z` и `20261101T173314Z`, всего24408305664байта по исходной
  du-описи. Остальные38 остаются условными кандидатами; удаления не было.
  Подробности: [предложение](backup-retention-proposal-2026-11-03.md).
- [x] Проверить свежую master eab30ac17aa676e25fd367735cbdb39a48eaf40c:
  рабочий rehearsal после mirror по-прежнему не читает восстановленные байты.
  Повтор его прежней проверки не закрывает этот пробел.
- [x] Завершить clarify и проект узкого T113/T116 readback через существующий
  SDK в закреплённом серверном образе, без второго полного object staging.
  Новый пакет/сервис не нужен; исходные копии остаются неизменными.
- [x] Независимое requirements review: новый список10/0, P1/P2=0. Прежние
  четыре списка117/0 сохранены; это проверка влияния дельты, не новая полная
  приёмка F273. Противоречие R1 матрицы исправлено и повторно прочитано.
  [Проект](../../specs/273-paid-traffic-analytics/validation/t113-object-readback-design-20261103.md),
  [независимый отчёт](../../specs/273-paid-traffic-analytics/validation/t113-object-readback-design-review-20261103.md).
- [x] Уточнить существующую T113 точными путями и порядком, проверить открытую
  #7804; новая issue не нужна. Scoped analyze проекта: O1–O8 покрыты T113,
  незакрытых Critical/High/Medium0. Проверка пробелов пройдена.
- [x] Создать отдельную одноразовую рабочую копию на свежей master и перенести
  только новую документационную дельту. Контекстный конфликт spec при
  git apply --check остановлен до записи; перенесён только новый Session03.11,
  прежний текст master сохранён. Большая F273-ветка не сливалась.
- [ ] Перед кодом подтвердить применимость требований/ревью к фактическим
  документам узкой рабочей копии и завершить её scoped analyze/issue-sync.
- [ ] Реализовать и причинно проверить byte readback, настоящий учебный MinIO,
  отмену/timeout/владение/cleanup; независимое code review, convergence, PR gates
  и штатный выпуск остаются впереди. Код продукта в этом шаге не менялся.
- [ ] После выпуска отдельно восстановить обе сохраняемые копии при свежем
  ресурсном допуске; cleanup и здоровье продукта до перехода ко второй.
- [ ] После этих доказательств получить окончательное решение на точный список
  и свежую проверку references/использования до удаления.

Изменения относятся к проектированию существующего инфраструктурного среза,
полоса high-risk-product. Рабочий сервер, копии, аналитику и T0 не меняли.
Технические чтения и документы не дали доказанного внешнего трафика,
регистраций или оплат. Цель активна; три сообщения Product Radar не отправлены.


### 03.11.2026 — проверяющий код и настоящий учебный MinIO

- [x] Подтвердить применимость проекта/checklist к узкой копии на
  eab30ac17aa676e25fd367735cbdb39a48eaf40c; O1–O8 и существующая открытая
  T113/#7804 сохранены, прежние разрешения не менялись.
- [x] Реализовать отдельный `rec-object-verify.py`, host snapshot/source и
  полное сравнение объектов. Независимый reviewer нашёл gzip P1; исправление
  `decode_content=False` проверено, checker получил scoped PASS,P1/P2=0.
- [x] Выполнить38unit-случаев и прежние shell/backup регрессии:
  общий итог121PASS/0skip/119,22с,2прежних предупреждения. Ruff/пробелы PASS.
- [x] Настоящий MinIO:9сценариев PASS, включая1003объекта/пагинацию,
  Unicode/пробелы/нулевой файл, same-size/missing/extra, обе gzip-стороны,
  отсутствие скрытых HTTP retry и сетевой отказ. Cleanup учебного стенда PASS.
- [x] Сохранить контрольную версию кода на отдельной
  `codex/f273-object-readback-20261103`; интеграция в rehearsal ещё не выполнена.
  Коммит `2f36c09d4ef2612c9bd221c179dfb654e54bfe4a` отправлен; точное чтение
  удалённой ветки совпало, рабочее дерево чистое. PR и CI не запускались.
  [Отчёт](../../specs/273-paid-traffic-analytics/validation/t113-object-readback-validation-20261103.md),
  [независимое ревью checker](../../specs/273-paid-traffic-analytics/validation/t113-object-readback-code-review-20261103.md).
- [ ] Подключить checker к штатному shell: подтверждённое владение/завершение
  своего контейнера до очистки корзины, конечные сроки и сигналы, host source-check
  полного дерева, общая блокировка до очистки; причинные shell-тесты.
- [ ] Восстановить соответствие закреплённой среды инструмента: общий doctor
  обнаружил specify1.2.6 вместо1.0.7. Отдельно сверить истёкшее03.11 исключение
  Legacy Impact F273/T098; без доказательств срок не продлевать. Общие ворота
  сейчас FAIL, это не результат тестов checker и не готовность PR.
- [ ] Итоговое независимое ревью всех файлов, convergence/fragment, exact-SHA
  PR/защищённое слияние/штатный выпуск, затем ресурсный допуск и восстановление
  двух серверных копий по очереди.
- [ ] Только после этих доказательств — отдельное решение на точный список38
  и свежая проверка под блокировкой до исполнения удаления.

Серверные копии сохранены; удаления и новая ротация не выполнялись.
Старые пункты выше остаются историей проходов; актуальные незакрытые этапы
перечислены здесь. T113/T116/T0, сообщения Product Radar и трафик открыты.

### 03.11.2026 — интеграция восстановления принята локально; приоритет T098

- [x] Подключить byte checker к штатному rehearsal: закрытый snapshot до mirror,
  чтение восстановленных байтов, проверка identity, точного image и пяти
  read-only mounts; подтверждённое завершение своего контейнера до cleanup.
- [x] Причинно проверить тайм-ауты/сигналы/смерть supervisor и подмену parent:
  общий абсолютный cleanup60с без продления, уведомление через pipe,
  удержанный FD9 журнала; неизвестный исход оставляет ресурсы и исключает PASS.
- [x] Окончательный профиль165PASS/0FAIL/0skip/2warnings/201.27с/exit0;
  настоящий MinIO9сценариев и cleanupPASS. Пять исходных хешей до/после равны.
  Независимое итоговое ревью scoped PASS,P1=0/P2=0. Convergence O1–O8 не
  выявила новых buildable gaps; полная F273 этим не принята.
- [x] Frozen doctor выполнен в своей закреплённой среде specify1.0.7;
  среда удалена после завершения проверок, итоговые журналы сохранены.
- [x] Контрольная узкая версия commit/push
  `78ae56fd52c1ee3cd4551d401487ee07b2df71a5`, ветка
  `codex/f273-object-readback-20261103`, дерево чистое.
  [Проверки](../../specs/273-paid-traffic-analytics/validation/t113-object-readback-integration-validation-20261103.md),
  [независимое ревью](../../specs/273-paid-traffic-analytics/validation/t113-object-readback-integration-review-20261103.md).
- [x] Зафиксировать решение владельца: сначала полностью закрыть T098;
  исключение до06.11 НЕ принято, срок03.11/classification не менялись.
- [x] Прочитать свежий полный nginx graph с привилегиями:31 файл,
  snapshot2154bf0e…; три прежних направления, пять mail SNI, Stalwart уже
  использует10445. Прежний двухмаршрутный кандидат конфликтует с текущей
  конфигурацией. Старый rec10444 сохраняется; рабочего изменения не было.
  [Безопасный отчёт](../../specs/273-paid-traffic-analytics/validation/t098-current-topology-20261103.md).
- [x] Уточнить проект существующей T098 под все три направления: отдельный
  rec receiver10446 и один strip relay10447 с неизменным прежним map.
  Это проект для независимого допуска, код ещё не реализован.
- [ ] Независимо принять новый проект/checklist/analyze и доказать законный
  путь рабочего retirement при истёкшем исключении без фиктивной классификации.
- [ ] Получить успешные исходные настоящие проверки соседей/special:
  loopback443/10445 сейчас не принимают, stalwart остановлен03.11 в14:11UTC.
  Эти исходные отказы не являются последствиями T098 и не принимаются как
  сохранённая доступность. Нужен разрешённый настоящий VLESS/REALITY-клиент.
- [ ] Завершить реализацию/матрицу T098, exact-SHA PR/CI/защищённое слияние и
  полный штатный выпуск/поэтапный переход с доказанным отсутствием rec10444.
- [ ] После действительного выпуска проверки восстановления — свежая
  ёмкость/доступ/образы и поочерёдное настоящее восстановление двух сохраняемых
  копий с cleanup/health каждой. Затем отдельное решение по точному списку
  остальных копий под блокировкой. Удаления/новой ротации не было.

На17:31UTC доступно356751986688 из1880373706752байт (около18,97%);
до20% недостаёт19322754663байт, ещё без полного restore/staging допуска.
Один замер места не принимает ёмкость F273. PR/выпуска нового среза нет,
всю большую плановую ветку не сливать. T0 и Product Radar открыты; свежие
внешние визиты/регистрации/оплаты не подтверждены и не объявляются нулём.


### 03.11.2026 — новый код T098 принят изолированно, рабочие ворота открыты

- [x] Независимо принять требования I1–I8/checklist:10checked/0unchecked,
  P1/P2=0. Scoped analyze до кода без новых блокирующих противоречий.
- [x] Реализовать rec10446 и один strip relay10447 с прежним map всех трёх
  upstream; сохранить пять mail SNI без дублирования, старые upstream
  не получают PROXY envelope. Новые PP-входы защищены от parser error-log.
- [x] Проверить причинный отказ старого кода (2FAIL), затем весь структурный
  профиль33PASS/0FAIL/0SKIP/2warnings, Ruff/py_compile/fragment/context/diffPASS.
- [x] Исправить два замечания независимого CODE review: отдельная fragmentedPP
  fail-closed проба на обоих receivers и захватываемый родительский HTTP log
  с двумя отрицательными контролями снятия соответствующих guard.
- [x] Окончательные88protocol/91full checks PASS, full233,242с, hashes
  до/после равны, свои процессы/каталоги удалены.120heldTLS/31выборка,
  600новых запросов/≥75с; FD31,45%/socketFD40,76%<70%,
  прирост p95 по3маршрутам1,071/0,840/1,289мс<10мс.
- [x] Независимый CODE/ISOLATED VALIDATION PASS,P1=0/P2=0. Сверка I1–I8
  не выявила новых неописанных частей кода в локальном срезе; существующие
  рабочие ворота T098 не продублированы и не отмечены выполненными.
- [x] Сохранить/push узкую ветку `codex/f273-ingress-retirement-20261103`,
  commit `1e913806725fb7b4796b28143abf4cc5c62fe5c9`.
  [Проверки](../../specs/273-paid-traffic-analytics/validation/t098-three-route-validation-20261103.md),
  [независимое ревью](../../specs/273-paid-traffic-analytics/validation/t098-implementation-review-20261103.md).
- [x] Уточнить исходный special-сбой только чтением: процесс Xray работает,
  VLESS/TCP/REALITY на9433; старый nginx special указываетTCP443.
  Это расхождение и остановленный Stalwart10445 предшествуют новому коду.
- [ ] Получить успешные настоящие baseline Stalwart и VLESS/REALITY. Вопрос
  о запуске только существующего Stalwart без смены конфигурации уже отправлен,
  ответа нет; не дублировать и не считать молчание разрешением обработки почты.
- [ ] Разрешить выпускную блокировку законным retirement-путём: текущий
  Legacy validator EXIT1 по expiry03.11; продление владелец не принял.
  Classification/expiry/валидатор не менялись, фиктивное remove не заявлено.
- [ ] Завершить exact-SHA PR/CI/Full/CD и всю рабочую scenario8/A–D/возврат,
  включая точный Docker peer, оба внешних выхода и writer→DB→report.
  T098 остаётся `[ ]`; rec10444 на рабочем сервере ещё не снят.
- [ ] После настоящего выпуска readback-кода и допуска ёмкости поочерёдно
  восстановить обе актуальные сохраняемые копии, затем отдельно принять
  точный список удаления под блокировкой.38копий не удалены.

Первый protocol FAIL capture-фазы и первый review HOLD P2=2 сохранены.
Рабочий nginx не менялся/reload не выполнялся; HTTPS fixtures не выданы за
настоящие REALITY/Stalwart. PR/CI/выпуска нового среза нет. Большую F273-ветку
не сливать; локальная приёмка T113165PASS остаётся действующей отдельно.
T0/измерение/ProductRadar/внешний трафик и коммерческие критерии открыты.


### 03.11.2026 — проверена возможность retirement опубликованными средствами

- [x] Проверить опубликованные средства вместо предположения о допустимом
  ручном применении:9файлов v2026.11.01.3/e4474073 сравнены с принятым
  кандидатом1e9138067. Оба nginx-шаблона и helper отличаются;6остальных равны.
  [Конечная карта возможностей](../../specs/273-paid-traffic-analytics/validation/t098-published-operation-feasibility-20261103.md).
- [x] Установить границу существующего current-override: он сохраняет точные
  образы для будущей D, но не выполняет общий host nginx A/B/C/drain.
  Старые edge installers заменяют конфигурацию одним действием и запрещены
  plan во время перехода; новый кандидат ими не устанавливался.
- [x] Обычным SSH повторно подтвердить исходный блокер: Stalwart всё ещё
  exited с14:11:02UTC,443/10445/10446/10447не принимаютTCP,9433принимает.
  Это TCP-наблюдение, не настоящий REALITY/почтовый тест. Sudo/мутаций нет.
- [ ] Получить уже зарегистрированные настоящие входы: решение о запуске
  существующей почты, действующий разрешённый REALITY-клиент и допустимый
  путь выпуска retirement-кандидата. Повторно тот же вопрос не отправлять.

Полный retirement только исследованными опубликованными средствами не
подтверждён; условная возможность теперь проверена конечным набором файлов.
Не повторять чтение тех же installers/правил и прежние88/91тесты без нового
основания. До изменения входов рабочая T098 и зависимые действия ждут;
истёкшее исключение не продлено,38backup не удалены, измерение не включено.

Независимая проверка именно опубликованных Git objects подтвердила конечный
вывод: [отчёт](../../specs/273-paid-traffic-analytics/validation/t098-published-operator-path-review-20261103.md),
SHA256 `98298f7c3608c233e90165d0ced20f3fbfd8a4b175bc564647fe9913a02759c2`.
Готового допустимого A–D в предъявленных средствах нет. Это не требование
обязательно создавать новый образ: отсутствуют конкретный актуальный
операторский набор A–C/возврата, его допустимый допуск и ограниченная D
только rec-api на том же образе. Обычные nginx/Compose команды сами по себе
не заменяют проверенный набор/допуск и исходные клиентские проверки.

### 03.11.2026 — независимый шаг G030: запись без бота

- [x] Прочитать первую страницу одного Google-сеанса по «записать встречу
  без бота»: подтверждены Россия/неперсонализированные результаты,
  девять обычных результатов; город неизвестен. ГРАФ среди девяти не показан.
- [x] Прочитать шесть целевых страниц и действующую страницу ГРАФ;
  три оставшиеся не классифицировать по одному поисковому описанию.
  [Разбор, задачи читателя и ограничения](search-intents-2026-10-21.md#выдача-записи-без-бота--3-ноября-2026).
- [x] Сохранить соответствие существующего входа задаче: источники звука,
  разрешения, уведомление участников, видимое управление, обработка и
  готовый файл уже описаны. Дублирующая статья не обоснована.
- [ ] При следующей обоснованной работе над этим входом оценить краткое
  указание macOS 14.5+ рядом с основным переходом к скачиванию: сейчас
  ограничение есть в нижнем разделе. Это гипотеза удобства, не измеренная
  причина потерь и не новое условие завершения T098.

Режим этого изменения — только документация: сайт, сервер, почта и аналитика
не менялись. Численные рейтинги SXO, спрос и устойчивые позиции не выдуманы;
штатные скрипты навыка остаются недоступны без beautifulsoup4/помощников
проверки адреса. Кэш дополнен с сохранением прежнего разбора протокола.
G030 остаётся частичным. Независимый шаг дал новые факты, поэтому цель
не объявлена заблокированной только по повторению зависимостей T098.
Следующий плановый поисковый контроль — G06104.11, принятый запрос
индексирования не повторять. T098, измерение/T0, Product Radar, внешние
визиты, регистрации и оплаты остаются открытыми.

### Аудит блокировки — 3 ноября

Предыдущий проход — **прогресс**: G030 дал новый поисковый срез и решение,
сохранённые/pushed в `ac77842a38cf26763bdbe86d5a12b8ced9c85a06`.
Этот проход — адресная перепроверка оставшегося барьера, без нового
продуктового результата. Тот же барьер сохраняется не менее трёх
последовательных проходов: при проверке опубликованного пути T098,
при независимом G030 и при настоящей перепроверке ниже. Ожидающий ответ
владельца не объявляется работающим процессом или подтверждённым ожиданием job.

- [x] Проверить текущие источники: плановая ветка на `ac77842a3` чистая;
  после `4d145529d` изменены только два документа роста. Узкая реализация
  T098 по-прежнему на `1e913806725fb7b4796b28143abf4cc5c62fe5c9`, дерево
  чистое. Повтора88/91тестов и выпуска не было.
- [x] Перепроверить именно внешний вход барьера обычным SSH,03.11
  в18:51:52UTC: Stalwart `exited`, `Running=false`, `ExitCode=0`,
  `FinishedAt=2026-11-03T14:11:02.596845637Z`; TCP443/10445 возвращают
  отказ соединения,9433 принимает TCP. Это не успешные почтовый/REALITY
  сеансы. Sudo, запуск служб, смена конфигурации и Docker restart не выполнялись.
- [x] Сверить конечный список недостающего с
  [независимой проверкой](../../specs/273-paid-traffic-analytics/validation/t098-published-operator-path-review-20261103.md):
  успешные реальные baseline, точный согласованный A–C/возврат и ограниченный D,
  применимый допуск, затем вся рабочая приёмка. Наличие системных команд
  не заменяет эти условия; истёкшее исключение не продлевается по умолчанию.
- [x] Проверить независимую очередь: G030 уже выполнен в доступной части;
  G061 назначен04.11; выпускные T025/T027/T029 ждут ближайшего общего выпуска;
  Product Radar ждёт измерения. Spark требует редакционного согласования,
  уже описанного31.10; новый поиск не дал нового официального основания.
  Дубли статей, повтор каталогов и новые обращения не стали обоснованным
  следующим действием. Подготовка T113 не подменяет решение владельца
  сначала полностью закрыть T098.
- [ ] Получить отсутствующие реальные входы T098: решение по уже заданному
  вопросу о возобновлении существующего Stalwart, разрешённый действующий
  REALITY-клиент/оператор и допустимое основание рабочего retirement-перехода.
  Не повторять вопрос о почте, не просить прислать секретный профиль в чат,
  не принимать молчание за разрешение и не устанавливать непрошедший кандидат.

Условия перевода цели в `blocked` выполнены: прежний реальный барьер
подтверждён снова, необходимых входов нет, независимых обоснованных действий
для исполнения сейчас не осталось. Это блокировка продолжения, не завершение
цели и не отказ от исходных критериев. После нового действительного входа
возобновить существующую задачу; G06104.11 и ежедневное09:00Europe/Istanbul
сохранить. До этого не накапливать одинаковые отчёты и не повторять проверки.
T098, восстановление двух копий,38условных удалений, измерение/T0,
публикации Product Radar и коммерческие критерии остаются открытыми.

### 04.11.2026 — разрешённый запуск Stalwart выполнен

- [x] Получить явное согласие владельца на запуск существующего контейнера
  с возобновлением обычной обработки и возможной очереди отправки.
- [x] Под существующей блокировкой выпуска проверить точный ID/состояние
  и выполнить только `docker start` этого ID. EXIT0; тот же контейнер,
  image ID и отпечаток Config/HostConfig/Mounts сохранены. Docker,
  конфигурация и nginx не перезапускались/не менялись.
- [x] Проверить готовность: running+healthy, restart_count0;10445/2526/1465/1993
  принимают TCP. SMTP greeting220 и EHLO250; MAIL FROM/RCPT TO/DATA не отправлялись.
- [ ] Принять полноценный исходный почтовый маршрут по всем пяти SNI и
  остальным условиям scenario8; здоровый контейнер и прямой SMTP этого
  не заменяют. REALITY baseline/допуск перехода и T098 остаются открытыми.

Доказательства: [дополнение к отчёту](server-cleanup-audit-2026-11-03.md#возобновление-stalwart--4-ноября),
безопасный receipt `.dev/growth/stalwart-resume-20261104.json` вне Git.
Содержимое очереди и писем не читалось, учебное письмо не отправлялось;
обычная обработка почты могла возобновиться согласно разрешению владельца.
Это не проверка Postal, не новое развёртывание и не приёмка восстановления
копий, измерения/T0 или коммерческих критериев.

### Аудит продолжения — 4 ноября

После возобновления цели получены и сохранены настоящие7/28дней Google;
ошибочный выбор14черезURL отвергнут. Затем не менее трёх последовательных
проходов не дали нового принятого результата. Открытый календарь и
ожидающий ответ не являются работающим фоновым заданием или проверенным
ожиданием. Текущий барьер T098 всё это время оставался прежним.

- [x] Сверить оставшиеся пункты плана и прежний независимый операторский
  разбор T098. Готовый допустимый A–D и настоящий REALITY baseline
  не появились; истёкшее исключение не продлено, удалить старый путь
  только на основании локальных тестов нельзя.
- [x] Сохранить факт запуска Stalwart отдельно от полной приёмки почты.
  Запуск не повторять; пять внешнихSNI/доставка остаются открытыми.
- [ ] Получить действительный вход для проверки настроенного VLESS/REALITY
  клиента. Первоначальное ожидание названия снято новым ответом владельца:
  Karing найден запущенным на текущем Mac. Настроенный маршрут к2brain.dev,
  выбранный протокол и настоящее соединение ещё не проверены; следующий шаг
  указан ниже. Секреты/профили не требуются и не запрашиваются.
- [ ] Восстановить штатное чтение кабинетов и закончить G061.
  [Сохранённая точка продолжения](search-measurement-2026-11-04.md#предел-текущего-продолжения):
  ошибка управления браузером до изменения дат,14дней не приняты.
- [ ] Принять полный T098/T113/recovery, назначить одинT0 и только затем
  отправить три разрешённых сообщения Product Radar.

Новых внешних обращений, новой общей статьи или служебного выпуска без
основания этот аудит не разрешает. Не накапливать одинаковые проверки
и вопросы. Цель не достигнута; основание для продолжения — ответ по клиенту
или действительное восстановление необходимого доступа/проверяемого пути.
Аудит не утверждает завершение G061, измерения, трафика или продаж.

### Karing — новый вход 4 ноября

Владелец подтвердил наличие настроенного клиента и назвал Karing.
Цель возобновлена владельцем; свежий `get_goal` сообщил `active`.
Прежний счёт проходов без результата после этого возобновления не переносится.

- [x] Получить название клиента и проверить его наличие на текущем Mac.
  Штатная опись приложений: `com.nebula.karing`, Karing, isRunning=true.
  Метаданные установленного приложения:1.2.24/build2709; один процесс.
- [x] Прочитать только безопасные метаданные состояния без изменения сети.
  Системные HTTPEnable/HTTPSEnable/SOCKSEnable равны0; у процесса один
  TCP-приёмник на loopback. Его назначение не установлено, считать его
  HTTP/SOCKS-прокси и посылать в него пробы нельзя.
- [x] Прочитать главный экран и список сохранённых узлов без открытия
  конфигурации/секретов. На экране Connect, Run Duration0:00:00,
  счётчики0B: клиент отключён. Выбран RU-Moscow-VLESS. В списке есть
  2brain-9433 с меткой vless и 2brain-hy2-udp443 с меткой hy2.
  Показанные задержки не подтверждают аутентификацию или передачу запроса.
- [ ] Проверить фактическое назначение существующего VLESS-узла и подключить
  нужный маршрут: владелец прямо поручил самостоятельно посмотреть и
  подключить его. Повторный вопрос о статусе профиля не требуется.
  Название 2brain-9433 не доказывает прохождение через общий nginx443;
  успешный прямой тест9433 не закроет исходный маршрут T098.
- [ ] Выполнить настоящий разрешённый исходный тест VLESS/REALITY и сопоставить
  его с T098. Наличие процесса, версия и TCP-приёмник этого не доказывают.

В этом срезе Karing не запускался заново, соединение/правила/профиль не
переключались, конфигурация не читалась и не копировалась. Обновление
клиента не выполнялось; несовместимость версий не диагностирована.
Безопасный receipt `.dev/growth/karing-client-presence-20261104.json` внеGit.
Сервер, nginx, аналитика/IP, T0 и Product Radar этим действием не менялись.

Продолжение после разрешения подключения: подключение ещё не выполнено.
В предыдущем ответе причина «управление окном прервалось» была сформулирована
слишком уверенно: в текущем продолжении после чтения документации новый
вызов управления Karing не выполнен, ошибка самого приложения не установлена. Отдельный запрос
службы подключений Codex фактически вернул HTTP403/Unable to load site;
это не проверка Karing, Google или сервера и не доказательство их отказа.
Нельзя объявлять Mac заблокированным, настройку браузера выключенной или
туннель неисправным по этому результату. Новый доступ не обходился;
соединение, профиль, системный прокси и TUN не переключались. Следующее
нужное действие — реальное управление существующим окном, проверка
назначения узла и настоящий запрос через выбранное подключение.
Полоса этого уточнения: docs-only; продуктовые ворота и T098 не меняются.

[Независимое наблюдение Karing04.11 в07:48UTC](../../specs/273-paid-traffic-analytics/validation/t098-karing-client-observation-review-20261104.md)
также не подтвердило переход к сведениям узла или настоящий TCP443 baseline.
Проверяющий соединение и настройки не менял. В его снимке время0:00:00/
трафик0B, тогда как в более раннем снимке основного исполнителя были
17:27/197,4MB. Это разные наблюдения состояния, а не подтверждённая
непрерывная сессия; причину различия не установили. Ни один снимок не
доказывает соединение именно через нужный nginx/VLESS/REALITY маршрут.

### Повторный аудит препятствий после проверки Karing

Проверены действующие открытые пункты G010–G069 и актуальные результаты
продолжения после разрешения подключения. Как минимум три последовательных
продолжения не дали принятого результата соединения или нового законченного
отчёта. Повторное чтение документации, открытие окна и сохранение того же
статуса — не продвижение к коммерческой цели и не проверенное ожидание.

| Направление | Реальное оставшееся условие |
| --- | --- |
| G010/G011, T098 | Назначение существующего клиента и успешный обмен VLESS/REALITY через публичный TCP443 не подтверждены. Навигация Karing не дала перехода также у независимого проверяющего. Разрешение владельца сохраняется; повторного согласия не требуется. |
| G013–G019, T113 | Сохраняются полный предварительный допуск, жизненный цикл служб, настоящее восстановление и достаточная ёмкость. Рабочий измерительный допуск не принят; включать аналитику и назначать T0 нельзя. |
| G021/G030/G044/G061 | Новая вкладка Search Console открылась, но точные14дней, индекс руководств и свежие Яндекс/Метрика не прочитаны. Открытая вкладка не подтверждает исполнение следующих действий; текущего живого задания или процесса ожидания нет. Ошибка Google, нулевой трафик или блокировка Mac этим не установлены. |
| G023/G025/G026/G038/G039/G042 | Остальные изменения требуют своих применимых проверок интерфейса либо общего выпуска. Свежий GitHub latest по-прежнему v2026.11.01.3/e447407328f63ab7102e18718b0be9f3a487f526. Повторный Full/CD ради обхода препятствия не требуется. |
| G051–G057 | Три конкретных текста Product Radar готовы и разрешены после приёмки измерения; условие ещё не выполнено. Другие обращения не поручены. |
| G062–G069 | Требуются реальные измеренные когорты, подтверждённый спрос/сценарий или будущая контрольная дата. Новые общие статьи, каталоги и ещё один учебный пример не заменяют отсутствующее основание. |

Аудит поддерживает перевод цели в `blocked` до нового действительного входа:
восстановления надёжного управления нужными интерфейсами либо получения
проверяемого несекретного подтверждения существующего маршрута клиента и
успешного обмена. Пароли, ключи, UUID и экспорт профиля не запрашиваются.
Коммерческая цель не достигнута; T098, T113, T0 и публикации не закрыты.
Расписание09:00Europe/Istanbul сохраняется без дубля; неизменное состояние
не должно запускать очередную серию одинаковых действий и уведомлений.

### Аудит препятствия — 5 ноября

После принятого наблюдения Postal/ёмкости (`fecd5a8ae`) три последовательных
goal-продолжения не дали нового принятого результата. Первый проход
подтвердил ограничение чтения, второй проверил оставшиеся независимые пункты,
третий повторно сопоставил их условия с текущими доказательствами.
Перечитывание плана и этот отчёт не считаются продвижением или verified wait.

| Направление | Текущий необходимый вход и граница |
| --- | --- |
| G010/G011, T098 | SSH доступен, но чтение корневого nginx.conf вернуло PermissionError; прочитанных файлов0 означает отказ доступа, а не пустую конфигурацию. Единственный новый sudo-n запрос потребовал пароль. Нужна свежая metadata-only опись карты/3направлений/5mail SNI/портов/хешей/поколения; запрос уже отправлен и не дублируется. Рабочий прямой9433 подтверждён, требуемыйTCP443 и полный mail baseline ещё не приняты. |
| G013–G019, T113 | Сохраняются полный preflight, lifecycle/jobs, настоящее восстановление, достаточная полная ёмкость и рабочая приёмка. Замер21,3909% уже выше20%; старый дефицит не используется как текущий барьер. Сам этот запас и доступность Postal не принимают recovery или измерение. |
| G021/G030/G044/G061 | Точные14дней приняты и остаются в отчёте. Текущий индекс и свежие Яндекс/Метрика ещё не прочитаны, нового проверенного живого задания нет. Нельзя объявлять ошибку Google/кабинета, Maclocked или настройкуdisabled по отсутствию нового чтения. Открытый поиск05.11 пуст и не заменяет авторизованный индекс. |
| G023/G025/G026/G038/G039/G042 | Проверки интерфейса и публикационная приёмка остаются в своих воротах. Свежий GitHub latest по-прежнему v2026.11.01.3/e447407328f63ab7102e18718b0be9f3a487f526; повторный Full/CD не устраняет препятствие. |
| G051–G057 | Измерение/T0 ещё не приняты; ровно три разрешённых сообщения Product Radar не отправлены. Иных новых обращений не поручено. |
| G062–G069 | Требуются действительные когорты, новое подтверждённое основание или будущая контрольная дата. Общая статья, каталог или повторный учебный разбор не заменяют эти входы. |

Повторный аудит поддерживает перевод цели в `blocked`, не `complete`.
Действительный вход для продолжения — безопасный привилегированный отчёт
текущего nginx/применимый операторский путь либо восстановленное исполнение
независимых необходимых проверок. Пароли, секреты и полная конфигурация в чат
не запрашиваются; интерактивная авторизация и обход через Docker не повторялись.
Ожидающий ответ не является verified wait. При явном возобновлении владельцем
счёт начинается заново. Расписание09:00Europe/Istanbul сохраняется без дубля;
неизменное состояние не является основанием для новой серии попыток.
