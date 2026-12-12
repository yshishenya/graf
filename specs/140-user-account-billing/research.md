## MRC: результат продления и ложный совет о карте — 12.11.2026

- **Decision**: общая ветка `ValueError|TypeError` в `charge_renewal_operation`
  сохраняет `manual_resolution` у operation/invoice и существующее `pending`
  у subscription. Она не доказывает отсутствие карты или отсутствие отправки.
  Диагностика от 12.11.2026 воспроизвела четыре причины при
  active/default/verified методе, включая неверный ID после синтетического POST.
- **Decision**: planner и кабинет используют один workspace/kind/paid_through
  запрос и один предикат незавершённого результата. `canceled|succeeded`
  завершены, `scheduled` без provider_id ещё не отправлена; остальные состояния,
  включая `manual_resolution` и `scheduled` с provider_id, требуют проверки.
  Отсутствие provider_id само по себе не доказывает отсутствие отправки.
- **Rationale**: сначала читается фактическая операция периода, затем причины
  запрета будущего платежа. Planner читает под прежним workspace lock и
  FOR UPDATE до catalog/method/receipt; UI — без нового lock. Ошибка чтения
  проходит прежним путём ошибки, не превращается в пустую историю.
- **Alternatives considered**: заменить одну строку текста; считать любой
  method_required отсутствием метода; скрыть баннер только на одной странице;
  добавить отдельную классификацию каждому потребителю. Отвергнуты: остаются
  ложный совет, старые строки или расхождение состояний. Новая таблица,
  миграция, новое письмо и дублирование `saved_method_missing → attempt_failed`
  не нужны. Источник нового письма method_required остаётся отдельным.

Источники: FR-110/MRC1–MRC6 spec.md; F278 FR-007–014/028/041;
`billing/renewal_charge.py`, `cabinet/web_routes/billing.py`, оба billing
шаблона; внешнее исследование `f140-method-required-root-diagnosis-20261112.md`
и семь диагностических случаев. Это не PostgreSQL/Dev/почтовая приёмка.
Неизвестных продуктовых решений в MRC нет; SSN retention этим решением не выбран.

## T077/O16 J5/J6: Phase0 решения независимого контроля — 03.11.2026

- **Уточнение после независимого ревью R1/R2:** стабильный basis по каждому
  kind задаёт A2, отдельно от source_sample. Failure/conflict используют только
  свой накопленный счётчик; bootstrap success-only и новые времена чтения
  не вызывают письма и не аннулируют owner manifest. Gap привязан к эпизоду,
  а source/incident generations, basis_revision и journal sequence различены.
  **Rationale:** одна и та же тревога сохраняет identity и границу конкретного
  решения владельца. **Alternatives:** hash всего sample/общий event_count
  для failure отвергнуты как источник ложных повторов.
- **Уточнение R2:** один POST/tick выбирается по durable queue_seq; reservation
  до POST переставляет выбранное сообщение за ожидающими. Retry≥300с действует
  и при смене basis/binding. **Rationale:** failed/unknown старого письма не
  лишает новые конечного доступа к отправке; crash/restart не сбрасывает
  порядок. **Alternatives:** detected_at как старшинство и очередь только
  в памяти отвергнуты. Это технические уточнения принятого порядка, не новые
  ответы владельца или PASS повторного ревью; A7 требует предметных сценариев.
- **Уточнение R3:** отправлять только текущие basis_revision/binding_version
  открытого incident. Прежние identities/attempts/reservations/accepted
  сохраняются вне очереди; поздний исход прежнего key не подтверждает notified
  текущего. Next_allowed_at incident сохраняется при смене обеих версий.
  **Rationale:** accepted нового письма не должен оставлять старый unknown/
  failed key доступным для повторов. **Alternatives:** повтор всех старых
  key и удаление истории отвергнуты; отдельная сущность superseded не нужна.
- **Decision:** вариант A: основной systemd запуск на существующем
  astraglobal, fixed SSH source probe2brain.dev, встречный witness на целевой
  ОС. Разовые контейнеры существующего закреплённого application image;
  никаких новых server/service/dependency/DB/public endpoints. **Rationale:**
  остановка rec-maintenance/общей БД не уничтожает внешний journal/почтовую
  reservation, а witness обнаруживает отсутствие внешнего durable tick.
  **Alternatives:** внутренний loop не переживает общую остановку; HTTPS
  heartbeat создаёт лишнюю публичную границу; готовый F273 mechanism не
  установлен/не доказан и имеет другое назначение. Его права/канал не брать.
- **Decision:** отдельная ограниченная read-only projection0109 и cumulative
  counts, три отдельных свидетельства source-check/producer-event/observer-tick.
  **Rationale:** старый aggregate не измеряет freshness; MAX(timestamp) cursor
  пропускает поздний commit. Counts/generation/drop обнаруживают часть restore,
  но не все: любой restore проходит recovery hold и сверку lineage. Первый
  ненулевой historical failure не становится resolved baseline. SQL/права и
  целые пределы фиксируются в плане/модели/A1, без новой таблицы или Temporal RPC.
- **Decision:** один защищённый FS append-only journal на узел, hash-chain,
  единая блокировка, fsync и replay; source incidents принадлежат primary,
  observer_gap — witness. **Rationale:** POST reservation/next_allowed_at и
  реакция должны сохраняться без основной PostgreSQL. Не выдавать несколько
  atomic replace за одну транзакцию; partial tail/лимит/ошибка — hold, не reset.
  Модель задаёт конечные пределы и backup/restore с сохранением всей истории.
  **Alternatives:** tenant outbox/fake workspace, generic incident service,
  новая БД/зависимость/почтовая служба и молчаливое удаление истории отвергнуты.
- **Decision:** mail-only Postal dataclass без global Settings/customer retry,
  один POST и отдельная internal policy failed/unknown≥300с, accepted dedup.
  Приём до durable outcome остаётся unknown с возможным физическим дублем.
  **Rationale:** существующий classifier переиспользуется без финансовых
  изменений; Postal acceptance не mailbox/read. Endpoint/key/recipient только
  в закрытой конфигурации. Independent route с обоих узлов пока не доказан:
  это обязательная эксплуатационная приёмка, не предположение Phase0.
- **Decision:** root-custodian перенос конкретного решения из этого чата,
  create-once manifest со source/incident/version/basis/message ref/time/hash,
  consumed ref и переход в одной durable записи. **Rationale:** владелец
  выбрал решение здесь; DB role или имя actor не удостоверяют его. Hash
  проверяет байты, не автора; доверенная эксплуатационная передача явно
  ограничена custody root, без выдуманной подписи или новой системы ролей.
- **Phase0 outcome:** технический вариант и границы выбраны для Phase1;
  новых неразрешённых product clarifications нет. Неизвестные installed route,
  custody/keys/pinned images и live delivery остаются named installation gates
  A7, не подставленными значениями и не разрешением production. Источник
  рекомендаций — независимый391-строчный source report с29 сверенными hashes;
  это research, не checklist/analyze/code/converge PASS.

## T077/O16: решения первого шага после исследования — 03.11.2026

- Уточнение следующего шага J5/J6 после принятого PR7914: владелец выбрал
  отдельное явное решение в этом чате для принятия конкретного риска.
  В журнале сохраняются связь с данной тревогой, ссылка на основание и время;
  письмо/молчание/строка owner/служебная DB role не заменяют его решение.
  Это принятое требование, не приёмка механизма переноса или принятие риска.
- Новое независимое исследование исходников: соседний цикл существующего
  rec-maintenance может работать вне Temporal, но общая остановка процесса
  или БД лишает его возможности сохранить heartbeat/попытку до POST.
  API health/live и внешний HTTPS availability probe подтверждают доступность
  API, не работу maintenance; CD running/restart check выполняется при выпуске.
  Обнаружение прошлого gap после восстановления не доказывает своевременную
  доставку. Постоянный независимый контроль этого случая и доверенная граница
  переноса решения владельца разрешены дизайном J5/J6 выше; их установленная
  работа требует отдельной приёмки A7.
  F273/SupportIncident/customer outbox не назначаются автоматически;
  новая служба или общая система ролей из исследования не следуют.
  Это research/design, не checklist/analyze или допуск к коду.
  Полный O6, сроки и исходная T077 остаются открытыми.
- Decision: первый шаг — одна append-only таблица наблюдений actual Temporal
  attempts с уникальностью identity+event_kind и агрегатами; независимые2с
  транзакции вокруг существующей activity. Rationale: переживает restart,
  сохраняет конфликт и unknown после финансового commit, без UPDATE истории,
  нового service и подмены tenant audit. Model/plan/quickstart задают точную
  форму и проверки. Это проект, ещё не reviewer-owned допуск к коду.
- Decision: реальные namespace/workflow_id/workflow_run_id/activity_id/attempt
  из SDK1.30.0 ActivityInfo; workflow_namespace deprecated, использовать
  namespace. ActivityEnvironment предоставляет официальный synthetic context.
  Payload UUID/номер bucket, last_failure и retained history не заменяют
  постоянный журнал всех наблюдений; внешнего Temporal RPC в CLI нет.
- Decision: уже существующие rec-maintenance и Postal _post_message пригодны
  для дальнейших внутренних тревог. Независимое исследование почты завершено;
  транспорт выполняет один POST и различает known rejection и unknown
  timeout/network/5xx/malformed. Customer financial sender не возвращает
  acceptance ID, customer outbox требует workspace/user, unknown не повторяет.
  Новый internal unknown retry≥5мин должен быть отдельной caller policy;
  общий классификатор и клиентские письма не менять. X-2brain-Delivery-Key
  не доказательство Postal dedup; accepted не mailbox delivery/read.
- Alternatives rejected: fake tenant, generic incident/outbox, новый mail
  service/dependency, изменение финансового retry, пересбор истории через
  Temporal RPC и claims exactly-once. Реакция O6 требует собственного
  узкого сохраняемого состояния/попытки до POST и next_allowed_at; crash после
  приёма до commit остаётся unknown. Этот дальнейший шаг остаётся в T077,
  принятие owner/email/порядка не выдаётся за настроенную доставку.

## T077/O16: источник попыток и принятые ответы — 03.11.2026

- Исследован существующий scheduler worker.py608–630, workflow
  billing_reconciliation_workflow.py и activity worker.py910–956. Период5мин,
  ALLOW_DUPLICATE, один workflow/одна activity, retry policy12 — описания кода,
  а не приёмка постоянных metrics, heartbeat или отсутствия пропущенных циклов.
  Два финансовых COMMIT не отменяются последующей ошибкой activity.
- Candidate: узкий журнал наблюдаемых фактических попыток в существующей
  PostgreSQL/maintenance. Actual identity берётся из Temporal ActivityInfo;
  bucket UUID не execution run ID. Повтор доставки/противоречащий исход и
  авария после финансового commit должны сохранять неизвестность и прежние
  подтверждения, а не повторять деньги. Это выбор для уточнения, не дизайн
  модели/миграции и не принятое разрешение новой записи.
- Alternatives: retained Temporal execution/history пригодны для bounded
  наблюдения, но не доказывают постоянную полную историю errors/retries.
  Installed SDK1.30.0 предоставляет attempt/last_failure, не все ошибки;
  Compose Temporal1.27.2 сам по себе не подтверждает live retention/visibility/
  read-only ACL. Describe без exactrun может описать latest unrelated run;
  fetch_history собирает все события. Новый retained-execution inventory
  не включается в этот срез. Настройки retry и строки grant/operation не
  принимаются за постоянные показатели заданий.
- Исследование02.11 не подтвердило owner/channel в проверенных feature/config
  и соседнем операторском контексте; это не доказывало отсутствия решения везде.
  Ответы03.11 закрыли этот вопрос: оператор — сам владелец GRAF, канал — почта
  на указанный им адрес, который не публикуется. Приняты проверка5мин,
  подтверждённый failure/противоречие и gap15мин, повтор failed/unknown отправки
  не чаще5мин без повторения одинакового принятого почтовым сервером сообщения,
  сохраняемые owner/severity/evidence/deadline и реакция до resolved либо явно
  accepted_risk. Unknown исход не financial failure; прежние сроки сохранены.
- Это решение требований, не configured/delivered evidence. F273 analytics
  channel/tenant SupportIncident не переносятся; финансовые mail retry правила
  не меняются. До реализации — согласованные plan/model/quickstart/tasks,
  независимый reviewer-owned checklist и scoped analyze. FR-089/O6 остаётся
  открытым, старые результаты не повторяются.

## T077: источники storage projection — 02.11.2026

- Decision: существующие effective_paid_storage (purchases.py311–408),
  _active_reserved_bytes (storage.py184–202) и project_active_playback_storage
  (storage.py81–115), общий as_of/явные аргументы, прежний collector. Rationale:
  O4 требует настоящие источники capacity/reserved/used; один count таблицы
  storage этого не выполняет. Узкое исследование helpers/callers после PR7897
  выполнено отдельно, прежние source fingerprints совпали; старый общий audit
  не повторён. Новая схема/duplicate object inventory не нужны.
- Decision: outer join всех видимых Workspace, максимум500/SELECT501 с отказом
  целого отчёта. Missing subscription/неизвестный plan/nonfinite нужная дата/
  неположительный capacity явно unavailable. Нельзя известный subtotal назвать
  итогом; null всех byte totals при неполноте источника. Rationale: guard15с
  остаётся общим, per-workspace helpers могут делать несколько SELECT; это
  явный ограниченный полный inventory, не молчаливый maintenance batch100.
- Decision: state/count/expired-active/invalid values SQL-агрегация отдельно от
  byte projections. Текущие model/writers storage.py используют active,
  committed, released; старый data-model pending не новый runtime state.
  NULL/nonfinite/неположительные/перерасходованные bytes не скрываются clamp.
- Decision: capacity сохраняет действующую семантику trial/free/bonus/grants/
  invoice/cache fallback без её переопределения. Helper выбирает финансовый
  JSON в Python; нельзя утверждать обратное. Snapshot/ref не пересекают
  monitoring output/log boundary. Существующая falsy-нормализация обоих
  plan_snapshot/catalog_snapshot через `or {}` сохраняется. Только форма,
  которую helper не может обработать, например truthy nonobject без `.get`,
  завершает отчёт прежним безопасным report_unavailable/exit1; отдельный
  более строгий валидатор финансового JSON не вводится.
- Alternatives rejected: maintenance.py330–375 — writer release-expired/cache
  mutation и defaultreserved0, не read-only источник; кабинетная IA/HTTP не
  нужны. Молчаливый limit100, Free/default1 для отсутствующей подписки,
  произвольные counts, собственная копия capacity расчёта и MinIO egress
  отвергнуты. Общие alarm/job/reconciliation механизмы остаются O6, не
  имитируются этим чтением. Источники и acceptance — O15/S1–S6/quickstart.

## T077: источник запросов удаления — 01.11.2026

- Decision: только MeetingDeletionRequest/meeting_deletion_requests, state/count,
  D1–D6/O14. Это следующая узкая область, старый source audit не повторяется.
- Evidence: db/models/deletion.py11–29; migrations0007 (полностью прочитана)
  сохраняет NOT NULLstate/defaultrequested и FORCE RLS/rec_maintenance_allowed.
  Модель сама не отмечает nullable=False для state; положительная fixture
  остаётся по настоящим миграциям. Billing operation разрешён текущей общей
  maintenance policy; новые grants/политики не требуются в продукте.
- Writers: единственный constructor deletion/service.py225 создаёт deleting;
  присваивания371/685/1673 дают retryable_failed,433/797 active_purge_complete.
  requested — объявленный default схемы/модели. DeletionState шире; остальные
  значения безопасно unrecognized, не proof завершения. Поиск по server source
  не доказывает отсутствия динамических/historical writers или liveinventory.
- Truth: service.py430–439/794–802 отдельно сохраняет active purge, не все
  артефакты. ConstitutionIV/PRD25 требуют различать backup/local/external и
  сохраняемую observability; timestamps не подтверждают фактический результат.
- Alternatives: generic _groups/возраст, полный DeletionState allowlist,
  чтение request/report JSON, запуск purge, новая служба/таблица/права отвергнуты.
  Одна агрегация/повторное _closed/_source достаточны. Сроки/attempts/details/
  reaction остаются null; всегда partial. До кода независимый допуск/analyze.

## T077: источник наблюдений чеков — 01.11.2026

- **Decision**: читать существующую invoice.plan_snapshot.receipt_observations,
  которую сохраняют record_observed_receipt/merge_receipt_observation_snapshot
  (billing/reconciliation.py324–499); текущий writer ограничивает map16entries,
  payment/refund сосуществуют. Это не доказательство формы всей исторической БД.
- **Rationale**: parent_kind/status/source дают закрытые совместные группы;
  ключ/ID/shop/JSON не выбираются. Две SQL-агрегации отдельно учитывают invoice
  containers и entries; CASE перед json_each сохраняет безопасный malformed
  исход без JSON parsing в Python. Missing map и invalid container не ноль.
  Число entries не число уникальных чеков, immutable связи здесь не проверяются.
- **Decision**: не использовать observed_at/registered_at/created_at как
  pending_since; duplicate status не обновляет observed_at. Возраст/эскалация/
  финансовая сверка null, canceled немедленно/pending3дня остаются O6.
- **Alternatives**: top-level receipt_registration теряет отдельные refund
  observations и не заменяет map; новая таблица/служба/JSONB миграция/полный
  Python JSON и ложная shop привязка отвергнуты. Старый source audit не повторён.
  Уточнения Q1–Q6/O13 требуют независимого допуска и analyze до кода.

# Research: личный кабинет, биллинг и growth mechanics

## Дополнение T075 — 2026-10-30

- Решение B1: переиспользовать `billing/database.py` и фиксированную реальную
  maintenance role/context; общий отчёт магазина хранить отдельно от workspace
  с узкой RLS. Существующие audit/incident таблицы требуют workspace и для
  общего receipt не подходят. Не ослаблять их ограничение и не создавать API.
- Решение B2: один профиль официальных русских framed CSV, без SFTP/Excel и
  догадок о недокументированных столбцах. UTF-8 — явное ограничение GRAF;
  настройка/реальный экспорт магазина проверяются отдельно. Официальное
  [описание реестров](https://yookassa.ru/docs/support/merchant/payments/reports/reports-new)
  проверено 30.10; оно описывает раздельные виды, footer, multipart и даты,
  но не удостоверяет кодировку или test/production по содержимому файла.
- Решение B3: два небольших metadata store по [контракту](contracts/registry-operator-import.md),
  атомарный receipt/gaps и сравнение ожидаемого текущего digest. Альтернативы
  отклонены: случайный workspace нарушает изоляцию; память теряет результат
  после restart; blind replace теряет историю; raw CSV retention добавляет PII.
- Ограничение финансовой сверки: `PaymentObservation.captured_at` существует
  в памяти; сохранённый `provider_paid_at` допускает fallback на created time,
  а `ObservedProviderRefund.observed_at` — локальное время наблюдения.
  Эти поля не доказывают день операции. Текущий `list_payments` фильтрует
  создание, не подтверждение; `list_refunds` не принимает временной фильтр.
  Дальнейшая сверка должна расширять существующий адаптер authenticated
  captured/created filters и обходить все страницы с GET/scope проверками.
  Усечение, unknown object и недоступный API оставляют owned gap/pending.
  Импорт с `financial_status=not_checked` не закрывает T075.

Новая запись — исследование и принятый дизайн, не runtime/merchant evidence.
Исторические решения ниже применяются с заменами F199/F272/F278/конституции,
описанными в текущем `spec.md`. В R2 прежняя цена и вместимость относятся
к историческому каталогу, действующий каталог задаёт F278 FR-019. В R3
для продления применяется [договор трёх окон](contracts/operations-reconciliation.md#scheduled-operations).
Для выключения оплаты действует [штатный порядок с сохранением наблюдения](contracts/operations-reconciliation.md#payment-shutdown-and-recovery).
Порядок согласования запуска сохраняется по F199.

**Дата проверки**: 2026-08-06

**Метод**: официальная документация YooKassa, публичные pricing/help-страницы
продуктов, read-only clean-room аудит web-версии Krisp и свежего
`origin/master` GRAF (`8a405550`). Частные скриншоты, содержимое встреч,
идентификаторы и платёжные данные не сохранялись.

## R1. Product ownership и YooKassa

- **Decision**: GRAF владеет catalog, consent, checkout intent, invoice,
  subscription schedule, one-attempt renewal, entitlement, promo/referral и
  reconciliation. YooKassa выполняет hosted payment/binding, хранит opaque
  payment method и сообщает provider payment/receipt/refund truth.
- **Rationale**: YooKassa даёт payment primitives и recurring payment by saved
  method, но расписание и отказ от будущих списаний остаются обязанностью
  магазина. Hosted redirect не проводит PAN/CVC через GRAF.
- **Alternatives considered**: provider-owned subscription (нет нужного
  GRAF lifecycle); embedded card form/local vault (лишний PCI/security scope);
  generic PSP interface (один provider на launch, преждевременная абстракция).

Источники: [процесс платежа](https://yookassa.ru/developers/payment-acceptance/getting-started/payment-process),
[основы автоплатежей](https://yookassa.ru/developers/payment-acceptance/scenario-extensions/recurring-payments/basics),
[оплата сохранённым способом](https://yookassa.ru/developers/payment-acceptance/scenario-extensions/recurring-payments/pay-with-saved).

## R2. Hosted checkout, saved method и один renewal attempt

- **Decision**: launch использует server-created RUB payment с
  `confirmation.type=redirect`, `capture=true` и `save_payment_method=true`
  только после отдельного recurring consent. Доступ включается после
  authenticated provider read со статусом `succeeded`; return URL показывает
  только `Проверяем оплату`. Сохраняется лишь confirmed
  `payment_method.saved=true` opaque id и безопасная маска.
- **Decision**: GRAF создаёт ровно одну automatic renewal operation на период.
  Confirmed failure или отсутствие confirmed success к `paid_through` сразу
  проецирует `Free`; grace/dunning/new-key retries отсутствуют. Transport
  `unknown` разрешается тем же operation/key/GET и блокирует pay-again.
- **Rationale**: пользователь заранее видит сумму, периодичность и способ
  отказа; повторное списание — новый payment с saved method id. Успех без
  сохранённого метода честно даёт текущий период и `method_required`.
- **Alternatives considered**: активация по redirect/webhook body; T+1/T+3/T+5
  retry ladder; small-payment-and-refund binding. Все отклонены как источник
  дублирования или сюрприза. Zero-amount binding остаётся отдельным real-shop
  capability gate; если он недоступен, self-service replacement выключен.

Источники: [сохранение при платеже](https://yookassa.ru/developers/payment-acceptance/scenario-extensions/recurring-payments/save-payment-method/save-during-payment),
[отклонённые платежи](https://yookassa.ru/developers/payment-acceptance/after-the-payment/declined-payments).

## R3. Идемпотентность и provider truth

- **Decision**: перед каждым provider POST GRAF сохраняет бессрочный logical
  operation id, provider idempotence key, canonical request hash/snapshot и
  expected environment/shop/amount/currency. В течение provider window повтор
  использует тот же body/key; после expiry blind POST с новым key запрещён до
  GET/list/reconciliation proof или owned manual closure.
- **Decision**: webhook — bounded signal. Endpoint allowlists event/type/size,
  сохраняет dedupe reference и быстро отвечает; worker выполняет authenticated
  GET, проверяет context/amount/currency/metadata и применяет monotonic state
  под DB lock. IP allowlist — defense in depth, не authority.
- **Decision (2026-08-12)**: production webhook использует поддерживаемый
  YooKassa HTTPS-порт `8443`. Отдельный listener на существующем сервере
  сохраняет реальный source IP и применяет опубликованный provider allowlist,
  не меняя общий SNI-router сайта на `443`. Официальный notification envelope
  состоит из `type`, `event`, `object`; локальный dedupe key детерминированно
  выводится из `event + object.id`, поскольку верхнеуровневого event id нет.
- **Rationale**: YooKassa хранит idempotence result 24 часа, тогда как локальная
  exactly-once защита должна пережить этот срок, duplicate/out-of-order webhook
  и restart.
- **Alternatives considered**: webhook-body authority; новый idempotence key
  после timeout; хранение raw webhook. Они отклонены.

Источники: [формат и идемпотентность](https://yookassa.ru/developers/using-api/interaction-format),
[webhooks](https://yookassa.ru/developers/using-api/webhooks),
[списки объектов](https://yookassa.ru/developers/using-api/lists).

## R4. Возврат — только внешний merchant backoffice

- **Decision**: кабинет показывает configured refund/support email, safe invoice
  reference, предупреждение не отправлять card data/meeting content и
  `Написать письмо`. GRAF не принимает заявку, не создаёт case, не хранит
  переписку/основание, не обещает SLA, не рассчитывает сумму, не одобряет и не
  исполняет возврат, не вызывает `POST /v3/refunds`, не формирует refund receipt
  и не показывает status/timeline/result.
- **Decision**: support переписывается по email и вручную выполняет полный или
  частичный возврат в merchant cabinet YooKassa. Отключение будущих списаний —
  отдельное self-service действие `Отключить автопродление`; письмо ничего не
  меняет в recurring authority.
- **Decision**: GRAF хранит только read-only `observed_provider_refund`,
  подтверждённый через `refund.succeeded` signal + GET/list и ежедневный refund
  registry. Observation идемпотентно связывается с original payment и может
  служить входом в отдельно разрешённую entitlement/referral correction; это
  не calculation и не execution. Никакого user-facing refund state нет.
- **Rationale**: это соответствует прямому решению владельца и минимизирует
  product/trust boundary. Merchant cabinet официально поддерживает ручные
  полные/частичные возвраты и чековый состав.
- **Alternatives considered**: public refund form, GRAF refund case/status,
  operator UI/API/CLI и automated refund API. Они сознательно исключены.

Источники: [возвраты в кабинете YooKassa](https://yookassa.ru/docs/support/merchant/payments/refunds),
[refund API — изученная, но исключённая возможность](https://yookassa.ru/developers/payment-acceptance/after-the-payment/refunds).

**Важная проверка launch**: публичная webhook-страница не гарантирует отдельной
фразой доставку события для каждого ручного cabinet refund. Поэтому система не
зависит от webhook: периодический refund list и официальный ежедневный registry
обязательны. Canary должен доказать manual full + partial refund → observation
через webhook или poll → GET → receipt state → registry.

Источники: [API reference](https://yookassa.ru/developers/api),
[ежесуточные реестры](https://yookassa.ru/developers/payment-acceptance/after-the-payment/reports),
[реестры в кабинете](https://yookassa.ru/docs/support/merchant/payments/reports/overview).

## R5. Чеки и финансовая сверка

- **Decision**: payment receipt items являются immutable invoice snapshot; их
  positive totals после скидки точно равны provider amount. Verified primary
  login email используется только как restricted masked contact snapshot.
  `vat_code`, `payment_subject`, `payment_mode`, naming и rounding не
  угадываются — checkout default-off до finance/accounting/legal approval.
- **Decision**: money и fiscal state разделены. `payment.succeeded` подтверждает
  payment/access; `receipt_registration=pending|canceled` создаёт internal
  finance gap. Для ручного refund GRAF только читает refund receipt truth;
  состав и формирование принадлежат YooKassa backoffice.
- **Alternatives considered**: считать email delivery доказанным; создавать
  refund receipt из GRAF; включить checkout с placeholder VAT. Отклонены.

Источники: [чеки при платежах](https://yookassa.ru/developers/payment-acceptance/receipts/54fz/yoomoney/payments),
[чеки при возвратах](https://yookassa.ru/developers/payment-acceptance/receipts/54fz/yoomoney/refunds).

## R6. IA/UX и clean-room reference

- **Decision**: существующий GRAF shell получает один account menu:
  `Профиль`, `Безопасность`, `Уведомления`, `Тариф и оплата`, `Пригласить
  друзей`, `Выйти`. Внутри billing hub: `Обзор`, `Использование и хранение`,
  `Способ оплаты`, `История`, `Скидки`. Plans/checkout/storage — task pages из
  CTA, а не новые постоянные разделы.
- **Rationale**: Krisp объединяет plan, renewal, method и invoice history;
  Otter/Granola/Fireflies отделяют cancellation от конца уже оплаченного
  периода. По действующей конституции §VII наблюдаемые Krisp UX/UI/IA,
  включая композицию и функциональные подписи, разрешено воспроизводить
  точно. Первоначальный запрет совпадения интерфейса заменён этим решением;
  историческое исследование 06.08.2026 не объявляется новой приёмкой.
- **Alternatives considered**: отдельные `Подписка`/`Биллинг`/`Платежи` и team
  seats в personal launch отклонены. Заимствование исходников, извлечённых
  ресурсов или частных данных запрещено. Сторонние материалы требуют прав;
  согласия, юридические тексты, цены и обещания остаются применимыми к GRAF.

Источники: [Krisp subscription](https://help.krisp.ai/hc/en-us/articles/5626527210908-How-Krisp-subscription-works),
[Krisp pricing](https://krisp.ai/pricing/),
[Otter cancellation](https://help.otter.ai/hc/en-us/articles/360048593573-Cancel-your-Otter-Pro-subscription),
[Granola cancellation](https://docs.granola.ai/help-center/understanding-granolas-subscription-cancellation-terms),
[Fireflies cancellation](https://guide.fireflies.ai/articles/6637635140-how-to-cancel-fireflies-subscription).

## R7. Тарифы 2026: unlimited core + finite storage

- **Decision**: launch сохраняет предсказуемый `Free → explicit Trial →
  Личный`; paid meetings/minutes/transcription/AI имеют mode `unlimited`, а
  единственная коммерчески расходуемая paid dimension — playback storage.
  Второй paid tier только ради GB не создаётся; один add-on выбирает итоговую
  ёмкость.
- **Rationale**: AI SaaS движется к hybrid pricing, но hybrid/credit economy
  увеличивает cognitive load. Для personal meeting product subscription + один
  expansion metric проще. Krisp и Fireflies публично сочетают unlimited
  capabilities с конечным/расширяемым storage.
- **Alternatives considered**: minute overage, AI credit wallet, second paid
  storage tier, cash referral balance. Отклонены для launch.

Источники: [Stripe — AI pricing models](https://stripe.com/en-sg/resources/more/ai-pricing-models),
[Stripe — SaaS packaging](https://stripe.com/en-fr/resources/more/saas-pricing-and-packaging-strategy),
[Paddle — SaaS pricing](https://www.paddle.com/blog/saas-pricing-models-strategies-fltr),
[Fireflies storage pricing](https://fireflies.ai/pricing?slug=storage).

## R8. Storage и фактический capture package

- **Decision**: authoritative quota — decimal bytes active validated normalized
  `meeting-review.m4a` из существующего `TrackArtifact.byte_length`/lifecycle.
  Не создавать duplicate object inventory. Добавить только transactional
  reservation и reconciled projection/cache.
- **Decision**: Free = 250 MB, Trial = 500 MB, `Личный` = 2 GB; один co-termed
  add-on выбирает total 5/20/100/500 GB. Hour equivalents показываются только
  как non-authoritative estimates.
- **Evidence**: current v5 successful package содержит `manifest.json`,
  `meeting-review.m4a` и один `meeting-transcription.wav`; failed package может
  иметь только manifest. Internal provisional playback estimate ≈29.4 MB/h;
  reproducible benchmark evidence is still required. Поэтому 250 MB≈8.5h,
  500 MB≈17h, 2 GB≈68.1h. Transcription WAV ≈115.2 MB/h, но его customer quota
  contribution = 0; он остаётся lifecycle-accounted recovery artifact.
- **Decision**: accepted deletion/account-close finalization немедленно убирает
  access и quota и отправляет current/legacy primary artifacts в existing purge
  journal, bypassing normal source recovery retention. Backups истекают по
  policy и не являются user recovery.
- **Alternatives considered**: quota по минутам, combined WAV+M4A quota,
  display-only `WorkspaceUsageDaily` как enforcement, новый storage engine.
  Отклонены.

## R9. Trial, Free usage, promo и referral

- **Decision**: trial включается одной явной кнопкой ровно один раз на verified
  `UserIdentity`, без card/recurring consent; unverified identity получает один
  verification CTA. Expiry всегда → Free.
- **Decision**: Free window = 18 000 exact accepted whole seconds в календарный
  месяц с границей `00:00 Europe/Moscow`, без rollover/meeting rounding.
  Admission reserves declared duration; commit принимает только unique
  successful source ranges; failures/releases не списываются.
- **Decision**: promo уменьшает один invoice; referral intro discount не
  stack-ится с promo. Referrer получает не деньги, а 7 days monthly / 30 days
  annual после 14-day maturity, cap 180 days/rolling year. Provider-confirmed
  refund может остановить maturity или создать bounded append-only reversal.
- **Alternatives considered**: automatic trial at signup, card-required trial,
  cash payout, minute wallet и mutable reward balance. Отклонены.

## R10. Repository reuse и minimum architecture

- **Decision**: reuse `ensure_personal_workspace`, membership/session switch,
  `get_web_owner_tenant_scope`, `require_web_csrf`, current tenant context/RLS,
  cabinet `web_routes/settings.py`, templates/fragments/tokens, Temporal client,
  maintenance reconciler, deletion fence/purge journal, `TrackArtifact`, MinIO,
  Postal and `httpx`.
- **Decision**: один новый `billing/` package: catalog, lifecycle, entitlement,
  usage/storage reservation, direct `yookassa.py`, reconciliation and notices;
  DB entities в `db/models/billing.py`; webhook ingress только bounded enqueue.
- **Decision**: новая Alembic revision создаётся от актуальных heads после
  rebase. Старое имя `0020_user_account_billing.py` не использовать: fresh
  master уже содержит `0043_*`/merge revisions.
- **Alternatives considered**: second cabinet shell/SPA, customer identity,
  duplicate storage inventory, second deletion engine, Temporal workflow на
  каждый poll. Отклонены как дубли существующих patterns.

Точные reuse points: `auth/workspace_onboarding.py`, `auth/dependencies.py`,
`db/tenant_context.py`, `db/models/identity.py`, `db/models/admin.py`,
`db/models/ingest.py`, `db/models/deletion.py`, `db/models/lifecycle.py`,
`cabinet/web_routes/settings.py`, `workflows/temporal_client.py`,
`workflows/maintenance_worker.py`.

## R11. Независимая product/market перепроверка 2026

**Дата повторной проверки**: 2026-08-07.

Сравнительные страницы зафиксированы одной проверкой `observed_at_utc=
2026-08-07T17:27:43Z`. Для каждой строки учитываются locale/география, выбранный
monthly/annual или региональный selector, аудитория и seat semantics, cadence,
валюта/tax disclosure и точная единица лимита. Внешние страницы не дают
основания переносить FX/PPP или налоговые предположения в российскую цену.

- **Observed trial benchmark**: Krisp публикует 7-day trial без
  карты с unlimited transcription/recording. Это сопоставимо с
  GRAF Trial, но не с GRAF `Free`.
- **Observed perpetual-free benchmark**: Otter Basic публикует 300
  transcription minutes/month; Notta Free — 120 minutes/month и до
  3 minutes per conversation; Fireflies Free разделяет
  transcription credits/unlimited-transcript mode и total stored-meeting minutes,
  а его актуальная help page указывает 400 minutes storage. Эти
  единицы нельзя напрямую сравнивать с GRAF playback bytes без
  одинаковой retention и media-size модели.
- **Observed individual-paid benchmark**: на проверенных USD
  pages Krisp Core указывает $16 monthly/$8 monthly equivalent
  when billed annually и 10 GB; Otter Pro показывает несколько блоков
  регионального selector (в одном блоке $16.99/$8.49 и в другом $8.33/$4.17),
  1 200 in-app minutes и unlimited storage; Notta Pro — 1 800 minutes/month;
  Fireflies Pro — $18 monthly/$10 annual equivalent и 8 000 storage minutes.
  Это mutable per-seat offers другой географии/валюты, с неодинаковыми tax и
  unit semantics; они не доказывают Russian willingness-to-pay и не
  обосновывают FX/PPP вывод для 790 ₽/7 900 ₽.
- **Inference**: рыночный benchmark подтверждает паттерны,
  но не подтверждает GRAF price/packaging. `Free 300 минут`,
  `Личный` 2 GB, 5/20/100/500 GB ladder и ценность
  system-audio-first capture/privacy/control/no-archive continuation остаются
  гипотезами. Они требуют Russian target-segment/WTP и usability
  evidence, а add-on ladder — ещё и demand по capacity distribution.
- **Decision retained as launch hypothesis**: один paid plan и одна
  expansion dimension — storage — остаются самой простой
  моделью для проверки, а не доказанным value-metric fit. Stripe
  рекомендует начинать с простой модели, но отдельно
  предупреждает о flat-pricing risk для power users. Production gate
  поэтому должен включать p50/p90/p99 accepted minutes, compute,
  storage, egress и backup COGS per usage cohort, gross-margin floor и
  fair-use sensitivity, а не только стоимость archive bytes.
- **Decision retained**: trial запускается явно, без карты и
  автосписания; cancellation остаётся self-service без
  обязательной причины и с доступом до конца периода. Это
  совпадает с прозрачным pattern Krisp и избегает dark
  patterns. Refund не смешивается с cancellation: GRAF даёт
  safe reference/email, а merchant backoffice вручную делает полный
  или частичный возврат в YooKassa.

Источники: [Krisp pricing](https://krisp.ai/pricing/),
[Krisp subscription](https://help.krisp.ai/hc/en-us/articles/5626527210908-How-Krisp-subscription-works),
[Otter pricing](https://otter.ai/pricing),
[Notta pricing](https://www.notta.ai/en/pricing/),
[Fireflies pricing](https://fireflies.ai/pricing?slug=storage),
[Fireflies storage limits](https://guide.fireflies.ai/articles/2631950139-learn-about-transcription-credits-storage-and-rate-limits-for-meetings),
[Stripe AI pricing 2026](https://stripe.com/en-sg/resources/more/ai-pricing-models),
[YooKassa merchant refunds](https://yookassa.ru/docs/support/merchant/payments/refunds).

## R12. Россия-first proxy evidence (2026-08-07)

- Авито Работа × МТС Линк: опрос более 7 000 работающих показывает 16%
  постоянной удалённой работы, ещё 9% сезонного hybrid; видеоконференции
  нужны 26%, автоматическая запись/саммаризация — 15%. Это поддерживает
  сегмент digital-first специалистов, но не измеряет платную конверсию.
- Опрос Ventra/Купибилет, опубликованный «Ведомостями» (июль 2025, 1 250
  респондентов из 17 регионов): 30% тратят от 15 минут на итоги каждой
  встречи, 9% — более 30 минут; 82% готовы иногда делегировать это ИИ, 6%
  уже пользуются такими сервисами. Это подтверждает JTBD «не писать итоги
  вручную», но не доказывает WTP и preference к GRAF.
- Обзор ТеДо рынка транскрибации выделяет безопасность, скорость,
  устойчивость и интеграции, а также сегментацию МСБ/крупных заказчиков.
  Поэтому privacy/control остаются проверяемой гипотезой ценности, а
  enterprise исключён из self-service launch.
- AHD × Yandex B2B Tech оценивают рынок ПО РФ в 808 млрд ₽ за 2025 год и
  отмечают рост cloud/SaaS при требованиях к безопасности и предсказуемым
  расходам. Это макро-контекст и не является TAM/WTP GRAF.

Источники: [Авито Работа × МТС Линк](https://www.cnews.ru/news/line/2026-06-29_avito_rabota_i_mts_link),
[Ведомости](https://www.vedomosti.ru/society/news/2025/08/12/1130975-svoimi-delami),
[ТеДо, press-center](https://tedo.ru/press-center/news-031126),
[AHD × Yandex B2B Tech](https://yandex.ru/company/news/25-02-2026-01).

**Статус**: proxy evidence улучшает обоснование сегмента и JTBD, но T084/T085
не закрыты без интервью/comprehension/WTP и telemetry-backed COGS.

## Resolved unknowns and launch gates

### T077/fair-use inventory — 01.11.2026

- Decision: FairUseReviewRecord/fair_use_reviews, пять состояний и отдельные
  pending=notice/restricted/appealed; confirmed остаётся в _RESTRICTED_STATES.
  persist_review создаёт переданный state, но существующую строку им не
  обновляет; appeal_persisted_review сохраняет appealed. resolve_review меняет
  только dataclass, поэтому не доказывает сохраняемого решения. Поле state
  само по себе не доказывает owner/evidence/closure общего incident.
- Evidence: узко прочитаны fair_use.py, модель, migrations0068–0071 и текущая
  lineage/maintenance RLS policy0074, cabinet fair_use и account_merge reader.
  На base46251467 даты NOT NULL, deadline CHECK задаёт starts_at<=review_by
  <=starts_at+interval'24 hours'. PostgreSQL infinity может пройти этот CHECK;
  классификация чтения должна отделять не конечные даты без арифметической
  ошибки. Наличие такой строки в рабочей БД не утверждается.
- Decision: одна агрегирующая SQL-операция с CASE: конечность/NULL раньше
  numeric epoch difference, затем границы по единому as_of. 24ч=86400секунд
  независимо от timezone/DST; будущие starts/review_by нормальны. Без возраста,
  дат/частных полей в выходе, фильтра report_date, joins или запуска writers.
- Alternatives: generic _groups с future-invalid/возрастом created_at не
  подходит; новая таблица/служба/изменение ограничений/уведомления отвергнуты.
  Deletion и сохраняемая реакция остаются null; всегда partial. FR107,
  operations/security/deletion и F278 FR041/полный O6 сохраняют сроки и границы.

### T077/refund inventory — 01.11.2026

- Decision: читать только ObservedProviderRefund/observed_provider_refunds
  одной агрегацией status/source; известна пара succeeded/provider_observation.
  Прочие пары — unrecognized, без исходных значений. В модели/миграции0044
  status/source NOT NULL; observed_at nullable/default now(), shop_id нет.
- Rationale: record_observed_refund проверяет родительскую operation/invoice,
  сумму/валюту/дубли и создаёт именно эту пару после GET-подтверждения;
  webhook _reconcile_event вызывает этот writer для refund.succeeded.
  Это проверенный статический путь, не доказательство всех динамических
  writers или live inventory. Collector writer и его reversal не вызывает.
  Несколько частичных возвратов — несколько строк, не разные платежи.
- Decision: не выбирать observed_at и не строить возраст. Это локальное
  время наблюдения/начала транзакции, не provider/bank time. Inventory
  независимо от дня и environment; Settings не доказывает shop-привязку.
- Alternatives: сумму/дни/финансовую сверку из count отвергнуть. Receipt
  observations реально хранятся в ограниченном invoice.plan_snapshot JSON
  (до16), не в таблице BillingReceiptState; подключение требует отдельного
  контракта. Receipts/reconciliation_gaps остаются null, всегда partial.
  Нового старого source audit, provider/network/write или службы не нужно.
- Dependencies: исходные reconciliation.py record/extract_refund_observation,
  webhook_reconciliation.py _reconcile_event, db/models/billing.py и
  db/migrations/versions/0044_user_account_billing.py проверены узко;
  существующие O1–O10, operations/security/registry/lifecycle и F278 FR041
  сохраняют финансовые/приватностные границы и сроки полного O6.

### T077/credit ledger — 01.11.2026

- **Decision**: подключить только сохраняемый TimeCreditLedgerEntry внутри
  addon_and_time_credit, database_inventory/current_state. Семейство partial,
  add-on/job_attempts/errors/retries остаются null; источник не доказывает
  работу maintenance или готовность к применению награды.
- **Evidence**: на source458e874ddb40b3eb56dbc6535d84ef2e6bd2f8df
  referral_rewards.py создаёт pending, сохраняет available/applied/expired/
  rejected/reversed. matured — только TimeCredit вспомогательного расчёта,
  не writer состояния БД. Миграция0044 требует NOT NULL maturity_at/expires_at.
  Reversal может добавить отрицательные days и поменять прежнюю строку:
  count — строки, не награды/дни/денежный баланс. Историческое требование
  append-only не выдаётся за доказанную неизменность каждого поля writer.
- **Rationale**: maturity в будущем нормальна; достигнутая maturity не сбой:
  security hold, Free/отсутствующая подписка и cap влияют на применение.
  Четыре закрытых временных группы C3 не требуют joins/частных полей и
  не объявляют строки заданиями. Целая часть максимального возраста
  допустимой maturity — наблюдение, не SLA или доказательство eligibility.
- **Alternatives**: generic _groups с created_at/future-invalid не подходит
  к этой модели. Запуск mature_pending_credits ради наблюдения, сумма days,
  второй реестр/баланс, объединение storage/receipts и новая служба отвергнуты.
  Существующий maintenance вызывает mature_pending_credits; его возвращённое
  matured_credits — число применённых дней за проход, не постоянный счётчик
  успешных заданий. Здесь не инструментируется и остаётся отдельным O6.

### T077/free_projection — 01.11.2026

- **Decision**: подключить только видимый audit-event count точного
  renewal.cutoff_projected_free по P1–P6 контракта O9. Источники:
  renewal_charge.project_renewal_cutoffs, BillingAuditEvent и миграция0044.
  Три пары и target_kind проверяются совместно; NULL created_at допускается
  реальной миграцией. now() отражает начало транзакции, не commit/cutoff.
- **Rationale**: отдельное event_window честно измеряет сохраняемый источник,
  не меняет деньги и не выводит своевременность либо все Free paths из
  неполных данных. record_renewal_decline пишет другой action. as_of
  фиксируется CLI до подключения, поэтому поздняя видимая строка >=as_of
  не является доказанной ошибкой часов; прошлый дневной итог может измениться.
- **Alternatives considered**: месячный usage.moscow_window_for не подходит
  для дня; две полуночи stdlib/ZoneInfo достаточно. Объединение storage/
  receipts/time-credit требует иных источников и отложено внутри той же T077.
  Новые таблицы/служба/сохранение отчёта и чтение приватного JSON не нужны.
  Крайние непредставимые границы дают честный unavailable, не исключение
  всего отчёта или произвольное ограничение коммерческой даты.

Вывод исходного исследования 06–07.08.2026 об отсутствии архитектурных
неизвестных относится только к изученной тогда области. Для J5/J6 T077
технический дизайн независимого контроля наблюдателя/общей БД и переноса
решения владельца определён в Phase0/Phase1 J5/J6 выше; реализация,
независимые ворота и установленная работа ещё не приняты. Product-market hypotheses
о целевом сегменте/JTBD, WTP, base/add-on packaging, campaign economics и
launch business thresholds остаются неразрешёнными blocking research
questions. Ценностная иерархия уже зафиксирована как проверяемая гипотеза,
но её preference evidence ещё не собрана. Следующие технические
и внешние параметры также намеренно не придумываются и
блокируют production checkout: add-on prices/COGS/value, transcription-source
retention deadline, real-shop recurring/zero-binding/manual-refund observation,
merchant entity, public offer/recurring/refund-email wording, 54-ФЗ/VAT/receipt
mapping, security/RLS/privacy/accessibility/brand review и закрытие глобального
`pilot_blocked`. Это named approval/canary gates, а не разрешение браузеру или
коду подставить placeholder.

## T068/T070: источники уведомлений о пробном сроке

POST активации сохраняет одну строку `TrialActivation` вместе с подпиской.
`effective_plan_code` уже проецирует Free точно при окончании срока, а
`trial_phase` только отображает подсказку в кабинете. Ни один из этих путей
не создаёт письма. Поэтому начало привязывается к существующей транзакции
POST, а события по времени — к существующему пяти­минутному обслуживанию
биллинга. Чтение кабинета не используется как запуск; отдельный таймер,
новая таблица и изменение платёжного планировщика не нужны.

Изоляция источника: сопоставление текущего срока, владельца, роли и оплаты;
отдельная транзакция после основного обслуживания. Изоляция отправки:
повторное сопоставление и сохранённый захват до обращения к транспорту,
без удержания блокировок в сети. В тесте используются штатные роли RLS,
две сессии и подставная почта.

## T075/T077: источник времени и идентичность чека — 10.11.2026

- **Источник:** в текущем контракте нет проверенного времени начала
  `pending`. GET указывает состояние на момент подтверждения; время
  принятия вебхука и время регистрации не подходят. Нижнюю границу ведём
  отдельно в UTC и сохраняем известный пробел исторических данных.
- **Идентичность:** проверенная связка workspace/счёт/платёж достаточна для
  чека оплаты, даже если GET платежа не вернул ID чека. Вебхук сверяет ID
  запрошенного объекта с ответом и связывает чек с той же оплатой; отдельный
  возвратный чек получает собственную запись. При расхождении сигнал
  выделяется как конфликт, а не становится новым чеком оплаты.
- **Опрос:** использовать существующие GET платежа и GET известного чека.
  Не предполагать API списка чеков. Полнота обнаружения пропущенных событий
  по возвратным чекам требует отдельной сверки. `24h` для мутации и `72h`
  для ожидания регистрации — независимые часы.
- **Отправка:** существующий независимый журнал O16 имеет отдельное владение
  и модель отказов. Запись основания в счёте не заменяет его; расширение
  источника журнала проверяется как отдельный шаг в T077.

## T077: источник передачи в O16

Сравнены текущие `observation_probe.py`, `observation_alerts.py`, миграции
0109/0110 и четыре пути сохранения оснований. O16 читает 0109 под точной
maintenance-ролью в одном RR/READ ONLY снимке и восстанавливает историю
по накопительным счётчикам. Снимок самих invoice JSON не заменяет источник:
появившееся и удалённое между чтениями основание было бы потеряно.
MAX времени/ID не покрывает поздний commit. Вызов Postal из writer,
асинхронный best-effort после commit и общее использование 0109 для
чеков отклонены: соответственно нарушают независимость, теряют факт при
сбое и смешивают попытки сверки с состоянием фискальной регистрации.

Выбран узкий анонимный журнал приростов в той же PostgreSQL. Один append
за изменение счёта с ненулевым приростом; нет общего изменяемого счётчика,
который удерживает блокировку до конца платёжной транзакции. Атомарный
перехватчик на записи снимка покрывает оба writer-источника и таймер без
копий логики в каждом из них. Результат содержит только категориальные
приросты, поэтому удаление счёта не требует сохранять его связь.
Сравнение OLD/NEW по неизменному локальному ключу использует уже принятые
границы одного логического чека оплаты и отдельного чека возврата.
Недостаток: append-таблица растёт по числу фактических изменений с новым
основанием. Запрос должен укладываться в существующий предел probe;
превышение сигнализирует неполноту, не возвращает частичный count.


## T070/T068: выбор производителя storage-писем — 10.11.2026

- Decision: существующие projection/classifier/effective capacity, периодический
  storage шаг в прежнем billing reconciliation; без producer из просмотра UI.
  Rationale: публикация меняет bytes, но expiry/grants меняют capacity без неё;
  Free может не иметь subscription. O15 missing-subscription unknown — правило
  другого операторского отчёта, не правило клиентского Free.
- Decision: одна state таблица и один singleton cursor полного обхода с
  finite cycle cutoff/upper UUID. Rationale: независимое движение сохраняется
  после ошибки snapshot; новые обычные workspace идут в следующий цикл.
  Alternatives: первые100 subscription теряют Free/дальние UUID; order by
  last_observed без last_attempt застревает на ошибке; last_attempt с fallback
  created_at без фиксированного цикла усложняет доказательство новых вставок
  и поздних commit. Стабильная когорта даёт измеримый предел вызовов; формула
  five-minute delivery отвергнута как недоказанное продуктовое обещание.
- Decision: исторический снимок без TTL/supersede по новому уровню.
  Rationale: после commit подъём нельзя молча потерять. Alternatives:
  latest-only/подавление старого поколения могут потерять единственное письмо.
  Отсутствие fixed TTL не отменяет действующие privacy/account-close правила.
- Decision: существующий account_closure finalizer очищает state явно по
  frozen content_workspace_ids в begin-finalization. Rationale: он закрывает identity и memberships,
  но физически Workspace не удаляет. FK CASCADE одного state не выполняет
  требование удаления. Нового finalizer/движка удаления не создавать.
- Decision: расширить guarded sender только storage и сохранить оригинальный
  recipient. Missing verified address должен попасть в terminal suppression.
  Alternatives: inner email join теряет строки; текущая неподтверждённая
  переадресация/достройка старого payload нарушает историческую правду.

- Decision: cursor lock до savepoint; ошибка сохраняет только cursor aggregates,
  не пишет workspace-state после rollback. Rationale: rollback снимает
  Workspace row lock и иначе может воскресить state после finalizer.
  Успешный state/snapshot/outbox требуют Workspace row lock и свежий as_of;
  account-close блокирует эту строку до identity=closed. Не добавлять
  обратную блокировку closure request. Последний итог прохода сохраняется
  в той же singleton строке, attempted не называется успешным охватом.

Это проект до независимого checklist/analyze, не работающая реализация.
Необходимые product questions: 0; технические проверки и измерения — Quickstart.

## T070/T068: ручной источник fair-use — 11.11.2026

Решение проекта: существующий непрозрачный operator evidence reference
передаётся через защищённый внутренний CLI, как уже принятый импорт реестра.
Не добавлять автоматический классификатор по объёму/IP/device: это не
подтверждённые основания FR-107. Человек проверяет основание вне GRAF;
продукт хранит закрытый класс, ссылку и оператора, а не материалы проверки.
Это решение исполнителя, не новая цитата или ответ владельца.

Альтернативы: публичная/admin HTTP форма расширяет auth/CSRF/UI без нужды;
ручная SQL/прямой enqueue не образуют проверяемый рабочий источник;
периодический автоматический detector без утверждённых сигналов вводит
запрещённую скрытую квоту. Поэтому использовать существующий защищённый CLI
образец с READ ONLY по умолчанию и отдельным execute, без новых зависимостей.

В текущей схеме уже есть resolved_at/resolution_code, review unique по
workspace/evidence_ref, BillingAuditEvent и сохраняемый outbox. Это позволяет
спроектировать атомарный intake/decision без новых business columns.
Это не доказывает неизменяемость:0074 содержит FOR ALL policy,0044 — обычный
tenant audit, bootstrap возвращает SELECT/INSERT/UPDATE/DELETE app/maintenance.
Гипотеза «миграция не нужна» отвергнута независимым исследованием.
Решение проекта — узкая миграция SQL-защиты review/нового audit семейства
и постоянное ограничение grants в bootstrap; не новая таблица/служба.
Почему: Python guard проверяет программный вход, но не отвергает прямое
SQL создание/подмену решения и UPDATE/DELETE истории. FR-079 нельзя ослабить
до честного описания этого отсутствующего барьера.
Альтернатива «только helper» поэтому недостаточна; глобальная переработка
всех financial audit families выходит за этот срез. Конкретный SQL-механизм
атомарной связи перехода/audit и совместимость smoke cleanup вынесены в
дополнительное техническое исследование ниже. Полная защита остальных
семейств не доказана этим проектом. Фактические права и конкурентный повтор требуется
подтвердить в PostgreSQL; совпадение имён ролей в URL недостаточно.

Независимое Phase0 исследование выявило активного потребителя: апелляция
notice→appealed приводит к конфликту account merge через
fair_use_restricted_for_lineage(include_confirmed=False). confirmed, наоборот,
исключён этим конкретным потребителем. Существующая семантика сохраняется;
новый intake не является полностью не влияющим на продукт. Нужна отдельная
регрессия именно merge dependency, без мнимого доказательства полного
server capability enforcement. Окончательные выводы Phase0 и reviewer gate
остаются обязательными до кода.

Дополнительные выводы того же исследования: shared maintenance login не
аутентифицирует человека; operator-ref связывает заявление с существующим
закрытым операционным журналом. Sender сейчас не перепроверяет fair-use
recipient под claim и пропускает missing email на poll: это стык реализации,
не готовая гарантия. Нужны защищённое чтение источника/прав/адреса,
suppressed при подтверждённой утрате и bounded retry≤5/≥60сек при временном
отказе; selector и claim оба соблюдают delay. Старое confirmed могло
сопровождаться ограничением, поэтому новые copy/terminal deadline не должны
переписывать историю. Отчёт Phase0 сохранён вне git как
`f140-t070-fair-use-operator-research-20261111.md`; сам по себе это не PASS.

### Phase0: выбранная SQL-граница после исследования

- Decision: сохранить review и billing_audit_events; BEFORE SECURITY INVOKER
  guard review проверяет реальные session/current identities, mutable fields
  и переходы. AFTER SECURITY DEFINER trigger на review автоматически пишет
  canonical created/appealed/resolved, по принципу0111, от отдельной NOLOGIN
  роли с одним INSERT grant. BEFORE INVOKER guard audit резервирует namespace
  fair_use./target_kind и запрещает прямой INSERT даже maintenance, а также
  UPDATE/DELETE по OLD или NEW. UUID/time/db_login/db_writer задаёт DB;
  operator-ref остаётся объявленной человеком меткой, не authenticated identity.
- Rationale: обычный helper audit допускает подделку direct SQL; автоматическая
  запись не оставляет review transition без audit при ошибке. Одна дополнительная
  insert-only роль не требует нового секрета/таблицы/сервиса. Writer не читает
  источники: переход передан OLD/NEW, полномочие проверил BEFORE INVOKER.
  fixed search_path=pg_catalog,pg_temp, qualified public refs, row_security=on,
  no PUBLIC/runtime EXECUTE/ownership/role membership и bootstrap catalog/ACL
  verification закрывают способ подменить писателя. Runtime TRUNCATE/SET
  session_replication_role/trigger alteration не разрешены.
- Alternatives considered: новая типизированная event table всё равно требует
  guards/writer/ACL/cleanup, а новых бизнес-полей не нужно. Только Python guard
  не обеспечивает FR079, прямой audit INSERT maintenance допускает подделку,
  pg_trigger_depth/GUC не являются полномочием. Старую permissive FOR ALL
  нельзя сузить добавлением второй permissive policy.
- Dependency: PG17 UPDATE policy действует на SELECT FOR UPDATE/FOR SHARE.
  F178 `_lock_merge_domain_rows` блокирует review под AccountMergeTenantContext,
  поэтому split UPDATE USING сохраняет exact validated merge lock scope;
  WITH CHECK/INVOKER guard отвергают фактическую мутацию этим context.
  rec_maintenance_allowed включает valid app merge, поэтому alone недостаточен
  для operator create/resolve. SELECT legacy/Owner/subject/lineage сохраняется.
- Cleanup decision: actual maintenance+cleanup context → Workspace root lock →
  preflight exact synthetic scope на любые review/reserved audit до всех DML/
  objects. При истории/ошибке safe protected_fair_use_history,0 изменений.
  DELETE review удаляется из script, обычный smoke без истории сохраняется;
  GUC/depth исключений нет. Closure retained metadata не удаляет, destructive
  downgrade с новой историей не допускается; source/preflight race тестируется.
- Limits: audit автоматически доказывает фактический DB transition, не личность
  человека при полном захвате общей app роли, не подлинность внешнего основания,
  не полноту outbox при произвольной ручной SQL мутации. Рабочие CLI/кабинет
  ставят outbox атомарно, T068 доказывается только этим путём. Остальные audit
  families и trusted schema/cluster owner вне новой runtime гарантии.

Источник выбора: внешний `f140-t070-fair-use-db-design-20261111.md`,50373байта,
SHA256 `5cac358eea8109081951b15eaf0b28277bf6f1ff3696519c4011015bdcfcbee4`.
Root отдельно восстановил0111/receipt bootstrap, current maintenance helper,
valid merge proof/lock и cleanup transaction originals. Это технический
Phase1 проект, не checklist PASS/выполненная миграция/PostgreSQL приёмка.


## T070/T068: account-close notice — 12.11.2026

Decision: использовать сохраняемый AccountClosureRequest как единственный
источник истории scheduled/canceled; один прежний ACCOUNT_CLOSE с phase,
без нового статуса закрытия или migration. Rationale: реальные browser callers
уже коммитят этот сервис; повтор планирования возвращает ту же запись,
canceled_at доказывает отмену. Alternatives: письмо прямо из route потеряло бы
service callers/атомарность; generic enum без source gate мог бы отправить
чужую/устаревшую очередь. Ни один вариант не принимается.

Decision: source locks shared NOWAIT до delivery lock; bounded retry вместо
ожидания обратного порядка F178 identity→workspace→request и closure
request→workspace→identity. Финализация закрывает identity перед fanout.
Не следовать merged_into_user_id; новый владелец/плательщик не является
получателем старой очереди. Источник без адреса не создаёт backfill, почта
не становится условием сохранения права на отмену.

Decision: только историческая формулировка с явной МСК и авторизованным
/settings/account без параметров. Никаких recovery token, session bypass или
нового письма completed. Неполный старый snapshot подавляется; значения
не восстанавливаются из нынешней подписки. Postal/реальная почта не трогаются.


## SSN: исторический выбор хранилища — 12.11.2026

Decision: источник scheduled — существующие consumed quote и succeeded
storage_schedule operation с неизменным request_snapshot. Время операции
задаётся подтверждением предложения. Rationale: нужные принятые числа/даты,
Owner и идемпотентность уже сохраняются. Alternatives: чтение нынешнего
каталога при доставке подменяет согласие, новая таблица дублирует историю.

Decision: canceled получает одну no-money storage_selection_cancel operation
в той же транзакции с очисткой выбора и enqueue. Закрытый snapshot содержит
исходного actor, удалённый будущий объём и post-version; время — created_at.
Успешный повтор уже пустого выбора не пишет ничего. Rationale: mutable
subscription не доказывает прежнее действие, а обычный financial operation
уже защищён нужной областью. Alternatives: новая таблица/миграция не нужна;
широкий BillingAuditEvent не получает финансовый snapshot/текст письма.
Проверенный потребитель monitoring.OPERATION_KINDS должен узнать новый kind.

Decision (SSN8, владелец 12.12.2026): «immutable source» для canceled
доказывает PostgreSQL, а не код. Один уровень гарантии для SSN и ARN —
триггер BEFORE UPDATE OR DELETE (ENABLE ALWAYS) только на строках
`kind=storage_selection_cancel`: DELETE и смена id/workspace_id/kind/
idempotency_key/request_snapshot/created_at отклоняются, INSERT и смена
state/provider_id/provider_key_expires_at/updated_at разрешены. Rationale:
замечание P1 — у обычных ролей app/maintenance есть UPDATE/DELETE на всю
таблицу, а письмо строится из этой строки; проверка в коде при чтении не
мешает подмене. Alternatives: отдельная таблица/колонки — лишняя миграция
данных и дублирование истории; REVOKE UPDATE/DELETE на таблице — ломает
жизненный цикл других видов операций; защита всех видов — выходит за границы
среза. Проверено по коду: ни один путь не меняет защищённые поля этих строк
(state-циклы и maintenance работают с другими видами; account merge не
переносит operations; удаляет их только скрипт очистки синтетики smoke).

Decision: не включать next_attempt_label в это письмо. Quote содержит разные
закрытые фразы и календарное время, а renderer возобновления принимает иной
набор. SSN3 требует исторические дату следующего неоплаченного периода и
полную цену, не обещание будущего списания. Нет новой попытки, согласия или
расчёта. Cancel не показывает цену/дату/будущую capacity без принятого quote.

Decision: небольшой отдельный mandatory source gate и прежний bounded sender.
Threshold helper допускает Free без subscription и optional preference,
поэтому его изменение смешало бы разные права. Нового общего framework нет.
Source shared NOWAIT → delivery lock → durable claim → commit → HTTP:
этот уже принятый ACN/FU порядок избегает deadlock и повтора unknown.
Позднее историческое письмо допускается при сохранившихся исходных правах;
смена владельца/финализация запрещают новый claim. Реальный inbox отдельный.
