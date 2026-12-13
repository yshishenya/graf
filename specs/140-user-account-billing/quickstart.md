# Quickstart and validation matrix

## MRC: ложное отсутствие карты и незавершённый результат — 12.11.2026

До реализации: scoped checklist независимого reviewer полностью PASS,
tasks/analyze и sync существующих #4922/#4926. Диагностические семь случаев
от 12.11 не повторять вместо причинной регрессии. Lane high-risk-product;
дальше только synthetic fixtures и изолированная disposable PostgreSQL,
без .env/рабочей БД/реальных provider API/почты. Сеть provider запрещена,
разрешён только локальный MockTransport. Перед крупной сборкой проверить диск.

1. **Causal RED → GREEN** в `tests/integration/test_billing_renewal_planner_postgres.py`:
   настоящий planner создаёт одну операцию/счёт, commit, новая AsyncSession,
   настоящий charge получает ValueError до POST (неверная валюта/ключ/authority)
   и после единственного синтетического POST (невалидный строковый provider ID).
   После commit ещё одна session видит manual_resolution и pending, исходные
   деньги/права/согласие/key неизменны. Повтор charge сохраняет результат,
   число POST=0 до отправки либо 1 после отправки; старый handler должен
   причинно провалить ожидание pending. TypeError отдельно покрывается unit.
2. **Planner**: сохранённые manual_resolution/unknown/sent и старый
   method_required при отсутствующем методе, новой цене/неподтверждённом
   каталоге и адресе чека. В новом окне не возникает operation/invoice/POST;
   resolution=pending. Rollback не сохраняет новую проекцию. Другой период,
   canceled/succeeded и scheduled без provider_id не считаются незавершёнными;
   нормальный метод и три окна не теряют прежнее поведение.
3. **Обе настоящие страницы** через page handlers с сохранёнными PG строками:
   manual_resolution без ID после POST, старый method_required, каждый blocker,
   recurring_allowed true/false, result=method_required. Основной статус и
   баннер показывают проверку, нет совета о карте/новой оплате, nominal-first
   и ложного обещания отсутствия списания. История/помощь и cancel доступны;
   resume quote/новый платеж не создаются. Query reuse не меняет tuple2/string
   контракт projection/wrapper и storage preview/resume callers.
4. **Fail closed и границы**: SQL/read error не становится пустой историей;
   same/cross workspace, другой период/kind, scheduled с ID, confirmed fail,
   success, unsent scheduled и без paid_through. Проверять снимки настоящих
   исходных invoice/operation/subscription/grants/method/authority и audit,
   разрешая только ожидаемые state/status/resolution и прежний audit перехода.

Адресные команды из `apps/server` после настройки disposable PG штатным
`scripts/run_local_postgres_tests.sh --help` (не использовать рабочую DSN):

```sh
uv run pytest tests/unit/test_renewal_charge.py tests/unit/test_billing_purchases.py -q
uv run pytest tests/contract/test_billing_ui.py tests/contract/test_billing_accessibility.py -q
uv run pytest tests/integration/test_billing_renewal_planner_postgres.py -q
```

Сохранить exact pre/post source hashes, команды/exit/logs и отличить unit,
PG/handlers, CI и ручную приёмку. GRAF Dev проверять только после доказанной
свободности и по local-development.md; темы/клавиатура/VoiceOver/200%/360px
не считаются пройденными из Jinja или автоматических assertions. Их отсутствие
сохранять явно. Выпуск/развёртывание, настоящее получение #7524 и полный
T068/T070 этим срезом не принимаются; #7899 последняя.

## T077/O16 J5/J6: независимое наблюдение и почта — 03.11.2026

Дизайн A1–A7 [контракта](contracts/operator-observation.md), ещё не результаты.
J1–J4/PR7914 приняты отдельно; прежние68 тестов без причины не повторять.
Полоса high-risk-product/active Spec Kit slice. Сначала independent checklist
observation-alerts/scoped analyze/та же #4932. Адрес только в закрытой
конфигурации; до разрешённой установки настоящий Postal не вызывается.

1. RED новых source projection/controller. Owned `.venv`, PYTHONPATH=src:.,
   проверить импорт __file__; перед контейнерами место≥80GB, при<50GB тяжёлую
   проверку не запускать. Synthetic PostgreSQL17 с полным head/FORCE RLS.
   Новые cases в tests/integration/test_billing_monitoring_postgres.py:
   exact maintenance/неверные роли/SET ROLE/schema/read-only до hooks/RR/
   no-write; failed/conflict counts, old timestamp/late commit, пустой source,
   finite times/overflow/output limit/SQL-deadline/cleanup. Старый CLI contract
   неизменен, финансовые функции/provider calls не вызываются.
2. tests/unit/test_billing_observation_alerts.py: source success/last event/
   durable tick раздельно; bootstrap без success, исторические failures,
   899/900/901с, future/clock rollback, counters drop/generation change,
   unresolved start после300с, source/producer/peer gaps. При рестарте old
   detected/deadline сохраняются; old accepted/risk не покрывают new basis.
   Bootstrap started+succeeded/event_count2/failed0/conflict0 не создаёт
   failure/conflict. Historical failed1/conflict1 создаёт обе тревоги; затем
   success-only рост event_count/last_event_at/as_of не меняет их basis/key
   и допустимость owner manifest. Late commit с failed increment меняет только
   failure, conflict increment — только conflict. Продолжающийся gap сохраняет
   anchor, recovery не закрывает incident, повторный gap имеет новое основание.
   Closure плюс неизменные counts не создаёт generation заново; новое основание
   создаёт следующий incident_generation с basis_revision1.
   Никакой автоматической financial failure/closure по возрасту или recovery.
3. tests/integration/test_billing_observation_alerts.py: настоящее файловое
   хранилище/новый процесс/конкуренция flock; reservation fsync до synthetic
   POST; crash до/после fsync/POST/accepted, unknown retry299/300с и accepted
   dedup после restart. One POST per tick/min(queue_seq,incident key);
   новые основания сохраняются до выбора, reservation переносит выбранное
   сообщение в конец до POST. A unknown в t0; в t300 появляются B и eligible A:
   даже если A снова получает unknown, B получает слот в t600. Повторить с
   restart после reservation, failed вместо unknown, равными queue_seq/tie;
   новые basis/binding не ускоряют retry до300с. Expected message
   key меняется только при новом основании/получатель binding version.
   M1 unknown и отдельно failed → смена basis_revision, затем отдельные случаи
   смены binding_version → M2 accepted → restart: к POST допускается только
   текущая identity открытого incident, M1 больше не POST, M2 dedup. Сохранены
   прежние attempts/reservations/accepted/queue_seq и исходный next_allowed_at
   incident≥last reservation+300с; смена версии не сокращает паузу. Поздний
   accepted M1 до/после accepted M2 не делает M2 notified и не возвращает M1
   в очередь. Смена binding не аннулирует решение по неизменному basis.
   Synthetic MockTransport использует существующий Postal classifier;
   customer financial sender/retry не изменяются. Проверить текст без PII.
4. FS boundary: symlink/hardlink/nonregular/owner/mode/ancestors/TOCTOU,
   duplicate JSON keys/nonfinite/oversize, lock timeout, partial tail/hash
   corruption/sequence gap/disk-full/fsync errors, полный limit journal/500
   generations/clock rollback. Нет POST при hold; хвост и история сохраняются.
   Backup под lock→restore на отдельный путь→full chain/consumed refs/accepted/
   retry deadlines сверка; stale/missing restore остаётся hold/no-send.
   Временные synthetic backup/containers удалить finally, baseline sets равны.
5. Local relay: неверные source/incident/generation/version/basis/message/hash,
   replay/consumed ref/writable manifest/arbitrary actor denied. Expected
   basis_revision не journal sequence: новые ticks/mail/lifecycle не делают
   manifest устаревшим, новое основание A2 делает. Один synthetic
   конкретный owner decision→одна durable запись transfer+consumed ref.
   Investigating не закрывает; resolved имеет отдельную evidence устранения.
   Тестовая фикстура решения не является настоящим принятием риска владельцем.
6. tests/contract/test_billing_observation_infra.py и изолированный runner:
   fixed forced SSH/no shell/PTY/forwarding/env/stdin/arbitrary command/image;
   no Docker socket/общие secrets/Settings; exact image ID/platform/source
   label+env, no pull/build/start/restart. Missing/wrong image, oversize stdout,
   hung/disconnected SSH/Docker/child — bounded outcome/cleanup без rawstderr.
   Whole tick≤60с/source wrapper≤25с/DB15с/mail10с; remote cleanup после обрыва,
   отсутствие surviving tasks/процессов/owned containers. Непроверенный cleanup
   не считать PASS; kernel/daemon outage не выдавать за гарантию удаления.
7. Двухузловой synthetic стенд: stopped/absent maintenance при живом source,
   DB outage до старта/в середине, Temporal/producer outage; внешний journal
   и MockTransport работают без этих зависимостей. Остановка primary/timer→
   witness observer_gap; остановка witness→primary witness_gap. Status read
   не освежает tick. После recovery истории сохраняют реальные времена;
   общая потеря узлов/сети/Postal остаётся unavailable без выдуманной доставки.
8. После реализации independent code review/converge A1–A7/J5/J6 и исходных
   границ J1–J4; процесс/fragments/Ruff/diff и exact source/base PR gates.
   Scoped PASS не даёт completed T077/полного O6; исходные87 lines/58 gaps
   и все старые checklist markers сохраняются.

Отдельная установка по `infra/docs/billing-observation.md` (будущий run guide):
заранее доставленные проверенные images, host keys/forced commands, non-root
UID/state custody, locked backup/restore rehearsal, enabled timers/actual
durable ticks и Postal route с обоих узлов независимо от основной БД/process.
Учебное письмо требует эксплуатационного разрешения и подтверждения получения
владельцем. Accepted в журнале не mailbox/read. Настоящие службы ради проверки
не останавливать. Rollback отключает только собственные timers/keys/launchers,
сохраняет journal/accepted/consumed/backup и прежние финансовые процессы.
Нет Full/CD/release/Dev/финансовых действий или почтовой приёмки этим дизайном.

## T077/O16: постоянные наблюдения попыток — 03.11.2026

J1–J6, первый шаг — журнал/агрегаты, без запуска тревог. High-risk-product;
сначала независимый checklists/reconciliation-observations.md и scoped analyze.
Ниже сценарии, не результаты. Использовать owned apps/server/.venv,
PYTHONPATH=src:.; перед тестами проверить twobrain_rec_server.__file__.
До контейнеров проверить свободное место; только одноразовая PostgreSQL17
с полным Alembic head и настоящими ролями/FORCE RLS, synthetic данные.

1. RED отсутствующего recorder/агрегата; затем проверки actual identity через
   temporalio.testing.ActivityEnvironment (dataclasses.replace(default_info)),
   разные execution run ID одного workflow ID, attempt1/2 с пропущенным1,
   повтор того же события и разные terminal outcomes. Payload UUID не ключ;
   неверные namespace/pattern/run/activity/attempt и отсутствие activity
   context не создают поддельную запись или новый financial failure.
2. Unit activity: настоящий прежний порядок maintenance→COMMIT→webhook→initial
   checkout→COMMIT/cleanup и тот же возвращаемый counters dict; отказ до/между/
   после двух COMMIT, payload rejection, cancellation. Перехват recorder
   timeout/schema/guard failure не меняет исходный result/exception; никакого
   повторного вызова финансового тела. Внешняя и повторная отмена не теряется.
3. PG: старт/исход фиксируются разными транзакциями, новый сеанс и новый процесс
   видят журнал после финансового rollback/crash gap. Одинаковая доставка и
   конкурентный INSERT не увеличивают unique attempt; success+failure/cancel
   сохраняют оба свидетельства/conflict. Terminal без start даёт missing_start.
   Нет terminal после аварии —unknown, неfailed; attempt>1 не создаёт прошлое.
4. Настоящие роли: maintenance с точным контекстом SELECT/INSERT; app/worker/
   request/SETROLE/неверные operation/area denied; guard отвергает superuser,
   BYPASSRLS и row_securityoff. Проверить CHECK/NOTNULL и запрет UPDATE/DELETE.
   Empty downgrade→upgrade проходит; nonempty downgrade отказывает до потери
   истории. Dump/restore synthetic журнала сохраняет строки/PK/RLS/запреты;
   временный дамп убрать finally. Реальные backups/production не трогать.
5. Общий2с deadline recorder при connect/setup/guard/lock/query/commit/close:
   driver.terminate, Connection.invalidate→Session.invalidate, нет shield
   close/фоновой задачи/пула с checkout после выхода. Отдельные сбой записи,
   обрыв/ошибка COMMIT (unknown), недостаток места через изолированную fault
   injection: не ложный успех и не money retry. Синтетические SQL/URL/PII
   sentinels не появляются в stderr/logs; фиксированный закрытый код разрешён.
6. Реальный CLI/newprocess/RR: empty0 против missing-schema/error; groups
   sorted, count/observed retry/missing start/conflict точны, разные report_date
   не фильтруют журнал. Старый снимок согласован, новый видит поздний commit.
   READONLY до hooks/15с/5с/2с/500gaps/64KiB/no-write и остальные families прежние.
   Ни Temporal RPC, ни почта, ни новые financial mutations не вызываются.
7. Пути проверок: tests/unit/test_billing_reconciliation_activity.py и
   tests/unit/test_billing_monitoring.py; новые PG cases в существующем
   tests/integration/test_billing_monitoring_postgres.py и затронутый
   tests/contract/test_billing_reconciliation_workflow.py. Сначала зафиксировать
   точные новые nodeids, затем узкий runner/XML/log/actual exit/cleanup.
   Принятые O1–O15 не повторять без затронутой зависимости. После independent
   code/converge, процесс/Ruff/fragments и три exact source/base PR gates.

Полная приёмка T077 дополнительно требует регулярности/heartbeat, остальных
источников, внутренних email alerts/retry и сохраняемой реакции O6. Политика
владельца уже принята и не спрашивается вновь. Настоящее письмо/почтовое
подтверждение/получение человеком/рабочая конфигурация этим набором не приняты.
T077/T070[ ],87 task lines/58 прежних gaps/исходные сроки сохранены; Refs#4932.

## T077: storage projection — 02.11.2026

O15/S1–S6, исходная T077/#4932/high-risk-product. Ниже план, ещё не результаты.
До кода reviewer-owned checklists/storage-projection.md и scoped analyze;
остальные принятые O1–O14 не повторять без затронутой зависимости/отказа.
Команды из owned apps/server: PYTHONPATH=src:. .venv/bin/python -m pytest
tests/unit/test_billing_monitoring.py -k storage; PG/CLI — существующий
одноразовый runner tests/integration/test_billing_monitoring_postgres.py
(узкие новые storage nodeids/затронутые CLI identity/SETROLE, не весь корпус).
Проверить twobrain_rec_server.__file__, не чужой /tmp editable. Журналы/XML,
точные nodeids/exit status и cleanup сохраняются отдельно; failed→final
заменяет тот же nodeid, результаты не складывать с принятыми прежними наборами.

1. RED отсутствующего collector; затем unit: explicit workspace/capacity/
   reserved/as_of helper args, точные integer суммы без float, missing
   subscription/unknown plan/nonfinite relevant date/nonpositive capacity,
   пустой inventory; missing subscription даёт unavailable1/unknown0 и reason
   capacity_unavailable, NULL/unknown plan существующей строки — оба1 и reason
   unrecognized. Реальную NOTNULL схему не ослаблять, NULLplan — отдельным
   защитным SQL-входом. Неизвестность не становится нулём/subtotal. Граница500
   принимается полностью,501 даёт ReportLimitError до per-workspace helpers.
2. Настоящий PG17/Alembic head/FORCE RLS/NOTNULL, restricted maintenance и
   CLI/newprocess: workspace без subscription, Free/Trial до/на expiry,
   paid до/на cutoff; active bonus/storage grant/base invoice schema2/legacy
   catalog snapshot/cache fallback. Явные now и reserved включают active
   future/NULLexpiry, исключают expiry==as_of/expired-active. Used включает
   canonical playback и исключает WAV/deleted/wrong suffix/profile и
   finalized archive_audio=False; точная expected сумма фиксируется заранее.
3. Закрытые active/committed/released/unrecognized, SQL NULLstate защитно
   отдельно от настоящего NOTNULL; expired-active, malformed declared/
   committed и ±infinity expiry. Все counts полные, invalid counted once,
   группы sorted; unknown приоритетнее invalid/недоказанной capacity.
   Invalid/unknown reserves обнулять нельзя: все byte totalsnull.
4. Приватные синтетические refs/JSON/keys/контакты/денежные поля отсутствуют
   в stdout/stderr; разрешены counts/байты. Falsy plan_snapshot и вложенный
   catalog_snapshot (JSON null/[]/0/false/пустая строка) сохраняют существующий
   fallback. Отдельно truthy nonobject, который helper не может обработать,
   missing schema/helper exception — прежний безопасный CLI отказ целиком
   report_unavailable/exit1,
   без SQL/URL/traceback/сырых значений. Внутренний JSON helper читается,
   поэтому проверка не заявляет «JSON никогда не выбирается в Python».
5. Два RR snapshot с поздним commit storage/reservation/entitlement: старый
   отчёт согласован со своим снимком, новый процесс видит новый; разные дни
   report_date не фильтруют storage. Один UTC as_of, READONLY до hooks;
   no-write fingerprints до/после включают новые source tables, mutation
   probe запрещена. App/worker/superuser/SETROLE/неверный контекст denied.
6. Реальный >500 workspace inventory отказывает whole CLI, не усечённый
   итог; прежний общий deadline/statement/lock/64KiB сохраняется. Для нового
   helper проверить cancellation/timeout в штатном wrapper без нового15с
   бюджета на workspace. Свои контейнеры удалить finally, чужие сохранить.
7. Независимые code review/converge, Ruff/process/governance/fragments и
   точные PR source/base gates до/после merge. Refs4932, не closure; T077/
   T070/все87 полных task lines/58gaps/O6 и сроки остаются открытыми.
   Financial/object reconciliation не доказывается; Full/CD/Dev/реальных
   денег/данных/новых служб/зависимостей здесь нет.

## T077: внутренний отчёт — 01.11.2026

Первый шаг [O1–O8](contracts/operator-observation.md); пока требования,
не выполненная проверка. Active Spec Kit slice/high-risk. До кода —
независимый reviewer-owned checklists/operator-observation.md и analyze.
Все исходные 87 задач сохраняются, T077/#4932 остаются открытыми.

1. Штатный одноразовый PostgreSQL runner: unit/test_billing_monitoring.py
   и integration/test_billing_monitoring_postgres.py. Реальные restricted
   logins/forced RLS, не подмена guard. Сначала RED отсутствующего CLI;
   затем `python -m twobrain_rec_server.cli.billing_monitoring --date 2026-10-31`
   из apps/server с синтетической конфигурацией через штатное окружение.
2. Пустые подключённые источники дают нули, неподключённые семейства null.
   Набор с разными состояниями/опасными snapshot полями подтверждает
   закрытые группы, unrecognized, operation age/received queue age,
   отсутствие ложного transport lag/unknown duration/суточных успехов.
3. Под настоящими app/worker/superuser/SET ROLE и неверными контекстами
   получить отказ до предметных чтений. Верные maintenance identity/context
   проходят только в READ ONLY REPEATABLE READ. Mutation probe запрещена БД.
4. Два соединения: читатель закрепляет снимок; writer держит registry lock,
   заменяет принятый результат и коммитит. Читатель после lock видит прежний
   согласованный снимок, новый процесс — новый. Единый as_of, отдельный
   finished_at; будущая дата не становится ложным нулевым возрастом.
5. Ошибка подключения/identity, lock/query timeout, >500 detected gaps,
   >64 KiB stdout или несовместимая схема дают exit 1 и только безопасный
   отказ целого отчёта, без частичного результата. Успешно прочитанные
   неизвестные состояния и будущие времена дают завершённый JSON с exit 0,
   coverage=partial, закрытыми unrecognized/null и reason_code по O3/O4.
   В обоих случаях SQL/URL/traceback и сырые значения не выводятся.
6. Новый процесс повторяет чтение без provider HTTP/почты и без изменения
   строк/финансов/прав/согласий. Registry missing/unverified, files_complete
   против financial_status=not_checked, исходные owner/deadline сохранены;
   чужой магазин не попадает в текущую registry-область.
7. Сохранить команды/versions/SHA/counts/ограничения, провести независимое
   кодовое ревью/converge и три точных PR gates. Не повторять прежние498
   тестов PR7877 без новой причины. Full/CD/Dev/реальные деньги не требуются.

O6 сохраняет полный обязательный остаток источников, регулярности, тревог
и реакции. Финансовые/приватностные сроки действуют независимо от того,
подключено ли семейство к первому отчёту. Один удачный JSON не закрывает T077.

## T077: следующий срез free_projection — 01.11.2026

Это план проверки P1–P6 [O9](contracts/operator-observation.md#o9-следующий-срез-события-free_projection),
не её результат. До кода — независимый PASS checklists/free-projection.md,
scoped analyze и существующая #4932. Использовать уже существующий runner
изолированной PostgreSQL/forced RLS, owned apps/server/.venv и PYTHONPATH=src:.
из apps/server; проверить __file__, не чужой editable checkout.

1. RED нового event_window в tests/unit/test_billing_monitoring.py и
   tests/integration/test_billing_monitoring_postgres.py. Затем focused pytest
   через этот же интерпретатор, только новые случаи и реально затронутые
   прежние. Окончательные 26 и 3 повтора PR7884 не складывать и не повторять
   без изменения/отказа. Стенд удалить штатным finally, сохранить XML/log/SHA.
2. В настоящем CLI → maintenance guard → PostgreSQL разместить синтетические
   audit-строки на start−1µs/start/end−1µs/end и as_of−1µs/as_of/as_of+1µs.
   Проверить счётчики, UTC полуночи, day elapsed, current partial и future
   unavailable; будущий день и непредставимые 0001-01-01/9999-12-31 не нули.
   Для исторического смещения Москвы обе полуночи переводятся отдельно.
3. Проверить три допустимые пары, невозможную blocked/unknown_pending,
   NULL reason и неожиданный target_kind; только закрытая unrecognized группа.
   Другой action не входит. Повторить пустой источник и приоритеты reason_code
   при нескольких признаках. count равен сумме групп наблюдаемого интервала.
4. Schema fixture должна повторять nullable created_at миграции0044,
   а не только предположение ORM. NULL создаёт inventory undated_count;
   строки выбранного дня >=as_of — отдельный счётчик без ошибки часов.
   В закрытом дне без gaps — настоящий ноль/complete_declared_source.
5. Два соединения: writer фиксирует PostgreSQL transaction_timestamp(),
   читатель закрепляет RR, writer сохраняет audit-событие с default now()
   и коммитит позднее. Старый снимок неизменен; новый видит новое число.
   Отличие времени начала/commit доказать настоящей транзакцией; закрытый
   отчётный день моделировать явным as_of после end в collector, без ожидания
   реальной полуночи. Это синтетическая временная граница, не реальное
   календарное наблюдение; clock/записи рабочей БД не менять.
   Отдельно видимая запись >=as_of
   остаётся вне основного count даже после подключения читателя.
6. Синтетические запрещённые metadata/target_ref/IDs не попадают в stdout/
   stderr; SQL этого семейства их не выбирает. Сравнить данные до/после,
   повтор из нового процесса, forced RLS/read-only mutation denied и
   отсутствие HTTP/почты. Ошибка схемы даёт безопасный отказ всего отчёта.
7. После фактического PASS — независимое кодовое review/converge, профильные
   repository checks и три точных SHA/base PR gates. PR только Refs #4932;
   O6/FR089/T077 [ ] остаются, Full/CD/Dev/финансовая приёмка отдельно.

## T077: сохраняемые запросы удаления — 01.11.2026

D1–D6/O14; новые проверки в прежних unit/integration monitoring файлах.
До кода независимый checklist/analyze, затем RED отсутствующего helper/source.
1. Пустая таблица: оба root/nested sources, inventory/current_state/partial,
   requestcount0/groups[], null artifact_completion/deadline_status/jobs/reaction.
   Ошибка схемы безопасно отвергает весь CLI без traceback/частичного отчёта.
2. Реальная PostgreSQL: четыре state, unknown/complete/terminal_failed/none,
   sorted groups/сумма; реальные NOT NULL/FORCE RLS. NULLstate отдельным SQL
   VALUES, не ослабляя положительную схему. Даты включая future/infinity/NULL
   не выбираются и не меняют counts; разные report_date дают тот же inventory.
3. Настоящие CLI/new process/два RR снимка; поздний commit виден новому запуску.
   Fingerprint до/после прежний. Синтетические private ID/reasons/boundary/metadata
   не выходят в stdout/stderr; SQL только state/count. Provider/почта/purge=0.
4. Fair-use count/buckets и root priorities: unknown любого источника выше
   invalid_schedule, затем deletion_details_and_reaction_uninstrumented.
   Затронутые unitfair-use и PG identity/SETROLE/READONLY/fair-use границы проверить;
   успешные неподверженные наборы не повторять и повторы не суммировать.
5. Owned apps/server/.venv/PYTHONPATH=src:./__file__, cleanup своего runner;
   nodeids/XML/log/hashes, independent review/converge и три exact SHA/base gates.
   T077[ ]/#4932OPEN/O6/T070/58gaps/исходные сроки/финансовые/приватностные/
   ручные/выпускные критерии остаются открытыми. Не запускать Full/CD/Dev.

## T077: сохраняемые наблюдения чеков — 01.11.2026

Q1–Q6 [O13](contracts/operator-observation.md#o13-следующий-срез-сохраняемые-наблюдения-чеков),
те же unit/integration файлы, настоящий CLI/изолированная PostgreSQL.
Это план до независимого допуска/кода, не результат проверок.

1. RED нового receipt inventory; пустой nested source partial с нулями/null,
   корневой refund count прежний. Отсутствующая/JSON-null map отличается от
   invalid root/map и явной пустой object map; invoice_count не count entries.
2. Все18совместных parent/status/source сочетаний, несколько entries на invoice,
   missing/null/нестроковые компоненты, scalar/array entries. Unknown tuple одна,
   сортировка/сумма/приоритеты. JSON root/map scalar/array/null безопасны для
   json_each; реальный NOT NULL отвергает SQL NULL. Его защитную SQL ветвь
   проверить отдельным синтетическим входом без ослабления реальной схемы.
3. Только payment top-level receipt_registration без map остаётся missing;
   строки не фильтруются по invoice status/дню/environment/времени. Разные даты
   отчёта не меняют current_state groups. Даты/возраст/решение не выводятся;
   pending_age_seconds/escalation_due и reconciliation_gaps null.
4. Настоящие CLI/maintenance/READ ONLY RR/FORCE RLS, два снимка/конкурентный
   commit/новый процесс. Private keys/IDs/контакты/URL/суммы/JSON timestamps
   с synthetic sentinels отсутствуют в Python output/stdout/stderr и SQL
   выбранных полях; fingerprints до/после прежние, provider/почта=0.
5. Несовместимая схема безопасно отвергает весь CLI. Повторить только новые
   и affected refund/identity/SET ROLE случаи; неизменные наборы не повторять.
   Owned apps/server/.venv, PYTHONPATH=src:., подтвердить __file__, сохранить
   XML/log/nodeids/hashes/cleanup. Независимые review/converge/exact PR gates.
   T077[ ]/#4932OPEN, весь O6/сроки/отдельные приёмки остаются открытыми.

## T077: сроки fair-use проверок — 01.11.2026

F1–F6 [O12](contracts/operator-observation.md#o12-следующий-срез-сроки-сохраняемых-fair-use-проверок),
те же unit/integration файлы, настоящий CLI и отдельная PostgreSQL.
Сначала независимый допуск/анализ; это план, ещё не результат тестов.

1. RED нового collector. Пустое: source fair_use_reviews/inventory/current_state,
   partial, count0/groups[], pending_review все0, deletion/reaction null;
   ошибка схемы должна давать отказ всего CLI без частичного JSON/traceback.
2. Все5state, сортировка/сумма; confirmed не включается в pending buckets.
   На едином as_of проверить start ±1мкс/равенство, review_by ±1мкс/равенство,
   нулевой срок, ровно24ч, будущее. Четыре buckets взаимно исключаются и
   суммируются в pending count, независимо от report_date; возраста/дат нет.
3. Реальная схема сохраняет NOT NULL/state/deadline CHECK и ENABLE/FORCE RLS.
   Проверить отказ неверных state/NULL/обратных/>24ч дат. Сохраняемые infinity
   проверить как invalid_schedule без subtraction error. Отдельный синтетический
   SQL-вход проверяет NULL/неизвестные/обратные/>24ч ветви и приоритет
   unrecognized→invalid_schedule→deletion_and_reaction_uninstrumented; не
   ослаблять положительную схему. Проверить24истекших часа на DST timezone.
4. Настоящие CLI/guard/new process/два снимка: конкурентный commit не меняет
   уже зафиксированный RR, новый запуск видит его; повтор не пишет. Fingerprint
   таблиц, частные synthetic sentinels в capability/evidence/appeal/IDs не
   выходят в stdout/stderr. В запросе нет частных столбцов; provider/почта=0.
   Затронутые прежние PG сценарии ролей/SET ROLE/READ ONLY/schema failure
   проверить минимально, сохранив лимиты O2 и cleanup.
5. Owned apps/server/.venv и PYTHONPATH=src:., проверить __file__. Сохранить
   окончательные nodeids/XML/log/hashes, не складывать повторы. Независимые
   review/converge и точные SHA/base PR gates. Только Refs #4932; T077 [ ],
   весь O6/FR089/сроки/финансовая/приватностная приёмка остаются открытыми.

## T077: сохранённые наблюдения возвратов — 01.11.2026

План R1–R6 [O11](contracts/operator-observation.md#o11-следующий-срез-сохранённые-наблюдения-возвратов),
не результат. До кода: независимый checklists/refund-inventory.md,
scoped analyze/прежняя #4932 и собственные чтения текущих оригиналов.
Из apps/server использовать owned .venv/PYTHONPATH=src:. с проверкой __file__;
новые unit/PG случаи выбираются через `-k refund_inventory` в существующих
tests/unit/test_billing_monitoring.py и
tests/integration/test_billing_monitoring_postgres.py. Использовать прежний
изолированный PG runner; не запускать всю старую приёмку без новой причины.

1. Сохранить RED отсутствующего источника. Настоящий CLI→guard→forced RLS
   PostgreSQL: пустое даёт count0/groups[], оба null, partial с причиной
   receipts_and_reconciliation_uninstrumented; это не unavailable/PASS денег.
2. Создать несколько синтетических частичных refund rows одного invoice,
   succeeded/provider_observation и неизвестные status/source, включая
   известный status с неизвестным source. Ровно закрытые sorted status/count,
   count=sum(groups), unrecognized приоритетнее причины неподключённых метрик.
   Реальные status/source NOT NULL не ослаблять; отказ NULL INSERT доказать
   отдельно. CASE NULL-защиту проверить на SQL-форме без изменения схемы.
3. Разные environments, report_date, NULL/будущие observed_at не фильтруют
   inventory и не создают возраст. Между двумя соединениями закрепить RR
   до commit новой строки: старый отчёт неизменен, новый снимок/новый CLI
   процесс видит строку. Повторное чтение не меняет fingerprint таблиц.
4. Синтетические суммы/валюта/IDs/связи/environment/JSON/даты не выбираются
   SQL семейства и не попадают в stdout/stderr. Provider GET/POST, reversal,
   почта=0. Несовместимая схема/нет доступа — безопасный отказ всего отчёта,
   без traceback/SQL/частичного JSON и без нулевой подстановки. Выполнить
   только затронутый минимальный прежний набор identity/SET ROLE/read-only.
5. Сохранить XML/log/hashes, удалить только свой одноразовый контейнер
   штатным finally. Независимые code review/converge и exact-SHA/base PR
   gates обязательны. T077[ ]/#4932 OPEN, весь O6/FR089/сроки и внешние
   приёмки сохраняются; чеков/тревог/финансовой сверки этот срез не принимает.

## T077: сохраняемый реестр бонусных дней — 01.11.2026

План C1–C6 [O10](contracts/operator-observation.md#o10-следующий-срез-сохраняемый-реестр-бонусных-дней),
не результат проверки. До кода обязательны независимый допуск
checklists/credit-ledger.md, scoped analyze и исходная #4932.
Owned apps/server/.venv/PYTHONPATH=src:. и существующий isolated PostgreSQL
runner/forced RLS, проверенный __file__; прежние10/26/3 PASS не повторять
без затронутой зависимости, не складывать новые и повторные случаи.

1. RED нового источника в существующих unit/test_billing_monitoring.py и
   integration/test_billing_monitoring_postgres.py; затем только новые и
   реально затронутые focused случаи. Сохранить XML/log/SHA, удалить свой
   одноразовый PostgreSQL штатным finally; рабочие данные/Dev не использовать.
2. Настоящий CLI→guard→PostgreSQL: пустой источник (count0/groups[], четыре
   нуля/возрастnull, family partial/jobs_uninstrumented), затем все шесть
   состояний, отрицательная reversal и неизвестные приватные строки/NULL
   state там, где это разрешает тест формы SQL. Реальную NOT NULL схему
   не ослаблять ради NULL: PostgreSQL должен отвергнуть такой INSERT.
3. Pending/available с maturity и expiry за1мкс до/ровно/после as_of,
   expires=maturity и expires<maturity, терминальные с совпавшими датами:
   четыре непересекающихся количества, сумма=count только pending/available,
   max возраст из допустимых достигнутых maturity, будущая maturity нормальна.
   Неизвестная группа приоритетнее invalid_schedule, затем jobs_uninstrumented;
   количества сохраняются независимо от выбранной причины.
4. Два соединения: закрепить старый RR-снимок до writer commit новой credit
   строки; прежний отчёт неизменен, новый снимок/новый CLI процесс видит новое.
   Зафиксировать общий as_of; report_date не фильтрует current_state реестр.
5. Синтетические days/source_ref/IDs/capacity/applied interval не выбираются
   SQL семейства и не попадают в stdout/stderr. Сравнить таблицы до/после,
   не запускать начисление/reversal/почту/provider. Настоящие identity/SET ROLE/
   forced RLS/read-only проверки повторить только затронутым минимальным набором.
   Несовместимый столбец/недоступная таблица даёт отказ всего отчёта, не нули.
6. Независимое кодовое review/converge и exact-SHA/base GitHub gates.
   Только Refs #4932; T077[ ], полный O6/FR089/исходные сроки и внешние
   финансовая/приватностная/ручная/выпускная приёмки сохраняются.

## Сверка требований интерфейса — 2026-10-30

Полоса: `active Spec Kit slice`, только согласование документации T079/T083
с действующей конституцией §VII. FR-081, plan, research R6 и два связанных
контракта проверяются вместе: допускаются наблюдаемые Krisp UX/UI/IA
и функциональные подписи; обязательны независимый код, права на материалы,
правдивые тексты GRAF и доступность. Прежний запрет совпадения исключён.
Исторические отчёты и исходные описания задач не переписываются.
Независимый reviewer проверяет четыре затронутых пункта существующих
чеклистов и считает весь набор. Эта правка не является новой визуальной
приёмкой, не завершает T079/T083 и не даёт допуска к реализации T062.
Остальные противоречия и неподтверждённые пункты остаются открытыми.

## Повторная проверка операторского импорта T075 — 2026-10-30

Ограниченная реализация [контракта B1–B3](contracts/registry-operator-import.md)
проверена на синтетических данных и отдельной одноразовой PostgreSQL.
Результаты, исправленные отказы и границы:
[отчёт реализации](t075-import-implementation-20261030.md).
GRAF Dev и рабочий магазин не затрагиваются. Следующие шаги позволяют
повторить приёмку файлов; они не заменяют финансовую сверку всей T075.

1. Выполнить профильные registry tests и проверки
   CLI/DB тем же Python окружением сервера. В argv/stdout/отчёт не выводить
   реальный DB URL, путь исходного экспорта или финансовые данные.
2. Сначала dry-run, затем `python -m twobrain_rec_server.cli.billing_registry
   import --date 2026-10-29 --payments <synthetic-file> --refunds <synthetic-file>
   --owner billing-operations --operator test-operator --execute` под фактической
   служебной ролью. Для корректного zero-row CSV добавить соответствующий
   `--expect-empty`. Указанные пути — условные обозначения, не секреты.
3. Завершить процесс. Новый процесс `...billing_registry status --date
   2026-10-29` обязан вернуть сохранённый receipt/counts/completeness/gaps,
   не читая CSV. Повтор импорта не создаёт второй receipt и не переносит срок.
4. Пропущенная часть/last/вид дают неполноту с owner/deadline; пустой файл без
   ожидания, чужая шапка, duplicate identity, footer mismatch и лишняя часть
   не заменяют предыдущий принятый набор. Исправление требует
   `--replace <current-digest> --reason corrected_export`; устаревший digest и
   два конкурирующих исправления не допускают потерянного обновления.
5. Проверить failure injection до commit и повтор после restart; owner,
   detected/deadline и история gap сохраняются. Только проверенное исправление
   даёт resolved с actor/reason/time/closing receipt. Ошибка сохраняет последний
   принятый набор, но остаётся видимой в последней попытке и открытых gaps.
6. Через настоящие подключения проверить request/worker/maintenance,
   `SET ROLE`, неверные operation/area и `row_security=off`. Отказ нужен до
   чтения входа; app/tenant не видит общие таблицы. Проверить inventory/RLS.
7. В stdout/DB/evidence отсутствуют provider object IDs, суммы, контакты,
   сырой CSV и исходные пути. `files_complete=true` при обоих наборах даёт
   только `financial_status=not_checked`. Для принятия всего T075 отдельно
   пройти CSV ↔ authenticated provider GET/list ↔ ledger, включая обратные
   пропуски, точный день, pagination, неизвестные объекты и provider outage.

После повторной проверки записать команды, версии, результаты и ограничения;
T075/#4930 остаётся открытой. Все исходные задачи и внешние launch gates
сохраняются. Новых issues для этого же остатка не создавать.

## Safety and prerequisites

Use only synthetic users, workspaces, codes, media metadata and provider
objects. Never place real credentials, account/payment ids, emails, receipt
contacts, raw webhook/CSV, screenshots, audio, transcript or meeting content in
committed evidence. Checkout remains disabled outside the isolated approved
environment.

```sh
.specify/scripts/bash/check-prerequisites.sh --json --require-tasks --include-tasks
git diff --check
rg -n 'NEEDS CLARIFICATION|\[FEATURE\]|\[DATE\]|TODO' \
  specs/140-user-account-billing/{spec.md,plan.md,research.md,data-model.md,contracts}
```

Expected: prerequisites resolve feature `140`, diff check is clean and the
implementation-placeholder scan returns no match. Product-market `TBD` markers
are intentionally retained in `research.md`/`plan.md` until external evidence
and approvals exist; they are launch gates, not implementation placeholders.

## Focused implementation validation

Run the smallest changed suite first. Before feature closeout run all four
server groups, the focused macOS handoff regression and the repository fast
lane:

```sh
cd apps/server
uv run playwright install chromium
uv run pytest tests/unit -q
uv run pytest tests/contract -q
uv run pytest tests/integration -q
uv run pytest tests/e2e -q
cd ../..
swift test --package-path apps/macos/Shared --filter DesktopCabinetRoutePolicyTests
infra/scripts/ci-local.sh --fast
```

Use disposable PostgreSQL for RLS/locking/concurrency tests. Provider tests use
YooKassa test shop where supported and synthetic doubles/official-format CSV
elsewhere; real-shop canary is a separate approved release step.

### Runtime verification (2026-08-13)

- Remote `/opt/projects/2brain-rec` is clean at deployed SHA
  `32ce03c2334bc842cbb9871f966432ecf0ac33ca`, migration head
  `0071_fair_use_capability_prefix`; live/ready/root probes return HTTP 200.
- Independent production smoke PASS: config validation, disposable RLS/migration
  probes and metadata-only cleanup (39 database rows, 3 object keys, no residue).
- Live production RLS metadata-only probe PASS: 106/106 application tables in
  the verifier scope are enabled and forced.
- Dedicated YooKassa webhook edge `:8443` PASS: `nginx -t`, TLS 1.2/1.3,
  official IPv4/IPv6 allowlist, `256k`, rate limit and server-side secret
  overwrite. Untrusted probe is 403; direct backend without secret is 401.
- Checkout remains disabled (`TWOBRAIN_BILLING_CHECKOUT_ENABLED=false`). This is
  runtime evidence only; controlled provider delivery/test-shop/real-shop canary and
  four-eyes product/finance/legal/security/QA sign-offs are still required.

### Исторические локальные результаты (2026-08-11)

- `infra/scripts/ci-local.sh --fast`: PASS, 1034 server tests, Ruff and
  Python compile; disposable PostgreSQL container removed after the run.
- `infra/scripts/ci-local.sh --full`: PASS on the current master baseline:
  653 Swift tests, ContractValidation PASS, 2873 server tests passed, 1
  skipped, strict PostgreSQL phase 42 passed (1 skipped), Ruff/Python compile,
  Compose config and deployment evidence scan passed. The local RLS-boundary
  verifier remains intentionally blocked without a production/test database;
  the independent production verifier is recorded above.
- Финальный полный прогон после hardening: PASS, 653 Swift-теста,
  ContractValidation PASS, 2873 серверных теста (1 skipped), strict PostgreSQL,
  Ruff/Python compile, Compose config и deployment evidence scan PASS.
  Дополнительно focused OpenAPI PostgreSQL contract: 10/10 PASS.
- Billing launch contracts and test-shop e2e: PASS, 8 tests. Focused billing
  account/checkout/security/UI contracts: PASS, 57 tests.
- Disposable-PostgreSQL billing lifecycle sample: PASS, 61 tests covering
  account lifecycle, RLS, checkout, webhooks, promos, referrals, renewals,
  storage and subscription controls; the isolated container was removed after
  the run.
- Focused billing lifecycle, notification and subscription tests: PASS; no
  checkout enablement was performed; evidence is committed on the feature
  branch and remains gated from public enablement.
- Latest hardening pass: UI/accessibility/usability contracts 23 passed; focused
  disposable-PostgreSQL billing/account/security suite 72 passed; provider
  refund observation regression test confirms referral reversal uses the
  original payer snapshot after ownership changes. Full fast unit/PostgreSQL
  contour after the latest changes: 1030 passed.
- Public launch remains blocked by the production gates below: real merchant
  test-shop/canary evidence, accessibility/usability and live security review,
  source-retention policy approval, Russia-first JTBD/WTP/COGS evidence and
  finance/legal approval.
- Cross-artifact analyze pass found no unresolved critical implementation blockers; the feature has
  87 tasks (80 validated complete, 7 still open). T036, T047, T053 and
  T075–T077 are implementation-complete with focused evidence; provider IDs and
  anonymous analytics ingress now have explicit boundary guards. T078 remains
  the controlled canary/sign-off gate, alongside T079–T080 and T083–T085/T087.
  This branch is not a public-launch completion claim.
- Billing ownership-loss guard revokes recurring authority under a subscription
  row lock; refund webhook backstop follows YooKassa cursor pages with a bounded
  20-page safety limit. These are covered by focused disposable-PostgreSQL and
  adapter/webhook tests; live provider evidence and manual sign-offs remain open.
- Production migration head is `0071_fair_use_capability_prefix`; fair-use persistence
  is deployed with checkout still disabled. Any future migration must update
  the exact-SHA evidence and rerun the direct RLS probe. Plan and promotion
  catalog rows remain readable in request/worker contexts,
  but inserts/updates require the maintenance role. Webhook bodies are read in
  bounded chunks without relying on `Content-Length`; enabling billing also
  requires non-empty provider, webhook and referral secret files plus a valid
  support address.
- Checkout keeps exact prices out of the rendered page while the store is
  disabled. The discounts screen validates a code without reserving it and
  offers `Применить`/`Удалить`; payment-method removal revokes only GRAF's
  local recurring authority and is refused while renewal remains enabled.
- Лендинг и публичные страницы проверяются отдельным ручным проходом по
  [landing-review.md](../../docs/evidence/140-user-account-billing/landing-review.md);
  серверные тесты не закрывают визуальную, accessibility и moderated-usability
  проверку.
- Registry primitives keep separate payments/refunds report identities,
  completeness hashes and owned metadata-only gaps; notification maintenance
  delivers only verified recipients through the existing Postal sender and
  marks delivery after provider success.
- The post-review hardening pass also passed the chunked-webhook bound,
  non-empty-secret/support-email configuration checks and catalog write-RLS
  contract. These are implementation evidence only; live proxy/RLS and
  merchant canary evidence remain required.
- Финальный локальный hardening-проход после этого evidence: 32 focused
  billing/renewal/maintenance/webhook/security tests passed; renewal не
  переводится generic-stale maintenance в `unknown`, resume требует
  подтверждённую карту и отдельное согласие, webhook без tenant metadata
  возвращает retryable `503`, а checkout CTA скрыт при неутверждённом каталоге.

## Required scenario evidence

### 1. Account, tenancy and trial

1. A new public signup idempotently creates one personal workspace and active
   Owner membership without sharing the configured technical workspace.
2. Owner/Admin/Member and same/cross-tenant matrices prove exact visibility and
   current-role/CSRF/session recheck for every mutation.
3. Unverified identity sees one `Подтвердить email` action and creates zero
   trial activations. After verification, concurrent tabs, linked login methods
   and two personal workspaces still create exactly one explicit seven-day
   activation, no invoice/card/recurring consent, and expiry → Free.
4. Profile/preferences, login methods, session/device revoke and seven-day
   account-close cooling work with re-auth; finalization reuses existing meeting
   deletion/purge and preserves truthful finance/backups/YooKassa boundaries.

### 2. Billing and YooKassa authority

5. Double click, two tabs, return reload and concurrent worker create one
   checkout intent/invoice/operation. Return URL and webhook body alone create
   zero entitlement grants.
6. Test-shop initial payment covers saved=true/false, canceled, 429, timeout/500,
   duplicate/out-of-order webhook, same-key recovery and provider-key expiry.
   Every success is validated through authenticated GET and receipt lines equal
   the provider amount exactly.
7. Zero-amount method replacement remains disabled unless the real/test shop
   proves the required capability; failed replacement preserves the old method.
8. Проверить отзыв согласия до новой отправки и сохранность оплаченного срока.
   Продление использует три окна FR-042. На каждое окно приходится не более
   одной новой попытки, пропущенные окна не догоняются. Подтверждённый отказ
   не сокращает срок. При неизвестном исходе нет новой попытки или ручной
   оплаты. Ровно на границе срока без подтверждённого продления применяется
   Free без льготного периода. Проверить окончательный неуспех с выключенным
   автопродлением и неизвестность с продолжающейся сверкой. Позднее
   подтверждение даёт один полный срок тому же уполномоченному плательщику без
   восстановления отозванного согласия. Независимая невозможность предоставить
   услугу проходит отдельную финансовую сверку.

### 3. Free usage, unlimited paid use and storage

9. One Moscow-month Free window is created at `00:00 Europe/Moscow`; timezone
   preference cannot move it. Admission reserves declared whole seconds and
   binds the reservation to that window across midnight; 80%/100% copy is
   separate from storage thresholds. Success commits only unique accepted
   source ranges, an overrun is rejected without negative remaining, overlap/
   retry/chunking adds zero duplicate seconds, and failed/canceled/rejected
   portions release.
10. Trial/`Личный` return `limit_mode=unlimited` for meetings/minutes/
    transcription/AI and never deny from a commercial remaining counter while
    still recording actual-use observability.
11. Каталог и допуск используют точное число десятичных байтов: Free
    `250_000_000`, Trial `500_000_000`, «Личный» `5_000_000_000` плюс
    0–99 пакетов по `5_000_000_000`. Проверить границы 0/1/99 и отказ
    для отрицательного, дробного или превышающего предел числа по F278 FR-019.
    Only active validated canonical
    `meeting-review.m4a` `TrackArtifact.byte_length` counts; current/legacy WAV,
    DB content, replicas, backups, transient/local/deleted artifacts contribute
    zero. Object-stat mismatch, invalid normalization and active-artifact
    supersede are atomic and preserve local custody on rejection; reservation
    races never exceed effective capacity.
12. At 80/95/100% the meter shows used/reserved/available/freshness and text +
    icon. Full/over-capacity preserves read/export/delete/local Record/Stop and
    offers delete, capacity recovery and `Обработать без сохранения аудио`.
    Free consumes accepted seconds; Trial/paid do not. Transient media purges
    within 15 minutes of terminal outcome and no later than 24 hours after
    admission across crash/restart/stuck work.
13. Meeting deletion/account-close finalization immediately revokes access and
    releases playback quota, then places `meeting-review.m4a`, current
    `meeting-transcription.wav` and legacy primary sources into mandatory purge
    without normal recovery-retention delay. Only a formally valid mandatory
    hold may defer physical purge; backups are not user recovery. Normal WAV
    purge starts only after transcript-import and active-playback verification;
    losing either gate reopens recovery and cancels the deadline.
14. Initial base+add-on, positive paid-interval pro-rata upgrade, bonus-interval
    scheduling, downgrade/removal at renewal, concurrent changes and target
    below used bytes all preserve one shared subscription anchor.

### 4. External refund boundary and reconciliation

15. History/invoice detail shows only configured email, safe invoice reference,
    `Написать письмо`, copy actions and warnings. Mailto contains no amount,
    provider id, card data or meeting content. Sending email creates no GRAF row
    or product notification and does not cancel renewal.
16. Source/route/schema tests prove there is no refund form, request/case/status,
    operator mutation endpoint/CLI or YooKassa refund POST in GRAF. The only
    provider refund contract is read-only webhook/GET/list/registry observation.
17. A manual merchant-cabinet full refund and partial refund are each observed
    exactly once via webhook or poll, confirmed by GET, linked to original
    payment/receipt and reconciled with the official refund registry. Missing
    webhook is repaired by poll/registry. No refund status/result appears in
    customer UI; zero refund API mutation calls are issued.
18. Provider-confirmed refund before referral maturity prevents reward; later
    confirmation creates at most one bounded append-only reversal. Entitlement/
    add-on remains unchanged unless a separate explicit audited correction is
    authorized, and recurring authority is never restored.

### 5. Growth, notifications, UX and operations

19. Promo expiry/caps/concurrency/normalization, best-one-only conflict with
    referral discount and payable floor all converge on one immutable invoice.
20. Referral first touch, self-referral/risk review, first monthly/annual
    payment, 14-day maturity, 7/30 days, 180-day rolling cap, Free expiry,
    cancel-scheduled application and reversal produce exactly one ledger truth
    without cash/wallet/negative debt.
21. Transactional notices dedupe by event/recipient/channel/template. Mandatory
    finance/security notices ignore marketing preference; refund correspondence
    is absent from the product outbox.
22. Keyboard-only, screen reader, visible focus, 24×24 targets, compact/mobile,
    200% zoom/reflow, reduced motion, long Russian copy and JS-off critical
    navigation pass. Hosted-provider accessibility blocker has support fallback.
23. Analytics/log/evidence scan finds no amount, raw code/referral token,
    provider/invoice/payment/refund id, method/contact, webhook/CSV payload,
    secret or meeting content. Yandex/session replay are absent on financial
    routes.
24. Без действующего тарифа или цены дополнения счёт не создаётся. Без
    обязательных внешних согласований рабочая оплата остаётся выключенной.
    Проверить [штатное выключение оплаты и восстановление](contracts/operations-reconciliation.md#payment-shutdown-and-recovery).
    Новые checkout, привязка и списания заблокированы, наблюдение за
    начатыми операциями продолжается. Сохраняются отмена, отказ от платёжных
    данных, история, поддержка, Record/Stop, удаление и экспорт. Для
    восстановления из копии, отката схемы, заполнения диска и пропуска
    реестра сохраняются только технические доказательства с ответственным.

### T068/T070: уведомления о пробном сроке

Запускать на одноразовой PostgreSQL штатным runner с
`tests/integration/test_account_lifecycle.py`,
`tests/integration/test_billing_notification_flow.py` и
`tests/unit/test_billing_notifications.py`.

1. Явное подтверждение от проверенного владельца сохраняет активацию,
   подписку и одно событие старта. Отмена транзакции, запрос без подтверждения
   и повтор не сохраняют нового события. Существующая Free-подписка без
   плательщика допускает письмо тому же доказанному владельцу без назначения
   плательщика. Ровно через 24 часа после старта письмо уже не отправляется.
2. На неизменном сроке проверить момент до T−72, ровно T−72, ровно T−24,
   ровно T и T+24. Только текущее окно создаёт уведомление, не более одного
   на фазу даже при повторном и конкурентном обслуживании. Пропущенные окна
   не догоняются; существующие старые окончания не ставятся в очередь.
   При 101 кандидате обработать 100, при следующем опросе обработать
   оставшегося, в том числе если среди первых есть подавленные записи.
3. Две разные сессии с действующим RLS: обслуживание записывает очередь,
   штатный обработчик вызывает только подставной транспорт. Проверить отказ
   при смене владельца, оплате, изменении срока, отсутствии подтверждённой
   личности или выхода из окна после постановки в очередь. Необязательные
   письма подчиняются настройке, окончание доходит при выключенной настройке.
   Проверить замену подтверждённого адреса того же пользователя и настройку
   после предварительной выборки. Известный временный отказ допускает новый
   вызов только при сохранении основания и после штатной задержки; для
   устаревшего основания и `postal_outcome_unknown` второго вызова нет.
4. Даты с зоной, отсутствие карты и автосписания, ссылка в кабинет и
   отсутствие личных полей. Переход в Free сохраняет действующие правила;
   уведомления не создают операций списания. Реальной почты нет.

## T078. Canary evidence packet (операционный runbook)

Этот раздел описывает, как собрать доказательства для controlled canary. Он не
является разрешением включить checkout и не заменяет подписи. До выполнения
всех gates `TWOBRAIN_BILLING_CHECKOUT_ENABLED` должен оставаться `false` в
защищённой production-конфигурации; выключенный checkout и есть штатный механизм
остановки оплаты.
В evidence нельзя писать
секреты, содержимое webhook/CSV, реальные payment/refund/provider IDs, номера
карт, email покупателей, аудио или текст встреч. Для связи используется только
локальный `evidence_ref` и хэш/точный SHA релиза.

### A. Разделение окружений

| Граница | Test shop | Production / controlled real shop |
| --- | --- | --- |
| YooKassa | Отдельный тестовый магазин и отдельные API/webhook secrets; идентификатор не коммитится | Магазин `1430118`, отдельные secrets; provider secrets монтируются только в server-side API и maintenance/processing roles |
| Приложение | Изолированный test host, callback и return URL; отдельные DB, object bucket и Temporal namespace | `https://rec.2brain.pro`, production DB/bucket/Temporal namespace; публичный callback принимает только production events |
| Конфигурация | `TWOBRAIN_BILLING_CHECKOUT_ENABLED=false` по умолчанию; включается на короткое окно теста | `TWOBRAIN_BILLING_CHECKOUT_ENABLED=false` до четырёх-eyes approval; выключение checkout остаётся готовым к немедленному применению |
| Данные | Только синтетические пользователи, планы, media metadata и provider doubles/test objects | Только заранее allowlisted synthetic/consented canary identity; не копировать test DB, secrets, receipts или webhook payload в production |
| Ротация | Ротировать test secret после завершения сессии или утечки | Ротировать перед первым включением и после любого инцидента; проверять права файлов (`0600`, владелец deploy operator) |

Перед каждой сессией оператор сверяет `release_sha`, migration head, target
environment и hostname. Несовпадение любой пары останавливает сессию. Test
shop не доказывает production capability: для real shop нужна отдельная запись
своего наблюдения и отдельная подпись.

### B. Формат capability evidence (metadata-only)

Одна запись на одну capability, без provider payload:

```text
evidence_ref: <local-random-ref>
release_sha: <40-char-git-sha>
environment: test-shop | controlled-real-shop
shop_ref: test-shop-<internal-ticket> | production-shop-1430118
observed_at_utc: <RFC3339>
operator_role: <role, no personal secret>
approver_role: <independent role>
capability: initial_payment | saved_method | recurring_charge |
  authoritative_get | webhook_ingest | receipt_observation |
  manual_full_refund_observation | manual_partial_refund_observation |
  zero_amount_binding | renewal_failure_to_free
result: pass | fail | blocked | not_tested
source: contract | provider_test_shop | controlled_real_shop | registry_poll
safe_observation: <bounded outcome, no IDs or payload>
revalidation_due_utc: <RFC3339>
incident_ref: <empty or metadata-only internal reference>
```

`zero_amount_binding` получает `blocked`, если возможность не подтверждена
самим shop; в этом случае self-service replacement остаётся выключенным. Для
каждого `pass` сохраняются только exact SHA, время, bounded result, hash
evidence-файла и владелец gap. Истёкшая запись, смена магазина/secret,
миграции, изменения receipt/VAT/recurring capability или incident автоматически
делают запись `stale` и возвращают checkout в fail-closed состояние.

### C. Test-shop sequence

1. Создать disposable test database/bucket/Temporal namespace и synthetic owner;
   подтвердить, что production hostname и production secret files недоступны.
2. На точном SHA выполнить автоматические проверки с подставным провайдером
   и профильный прогон на одноразовой PostgreSQL из корня репозитория:

   ```sh
   bash apps/server/scripts/run_local_postgres_tests.sh --focused \
     tests/contract/test_billing_safety_contract.py \
     tests/unit/test_renewal_charge.py \
     tests/integration/test_billing_renewal_planner_postgres.py \
     tests/e2e/test_billing_test_shop.py -q
   ```

   Этот прогон проверяет программные границы выключателя и сохранённое
   поведение продления. Действующие службы и возможности магазина
   подтверждаются отдельными шагами ниже.

3. В течение разрешённого окна проверить monthly и annual initial payment,
   duplicate/out-of-order webhook, browser timeout, saved-method consent,
   authoritative GET и receipt lines. Объект return URL или webhook сам по себе
   не создаёт entitlement.
4. Проверить успешное продление и подтверждённый отказ по FR-042.
   Отказ сохраняет оплаченный срок. На границе срока без подтверждённого
   продления применяется Free без льготного периода. Повтор той же операции
   сохраняет ключ, неизвестный исход запрещает новую оплату. Проверить
   однократное предоставление поздно подтверждённого срока и сохранение отзыва.
5. В merchant cabinet (не через GRAF) выполнить test-only full и partial refund,
   если shop это поддерживает. GRAF только наблюдает webhook/GET/list/registry;
   ожидается ноль refund mutation calls и отсутствие refund status в UI.
6. Зафиксировать каждую capability в форме B, провести независимую проверку
   redaction/RLS/CSRF и удалить disposable test data по штатной процедуре.

Остановка test-shop сессии обязательна при mismatch amount/currency, receipt,
shop/environment, duplicate grant, unexpected provider mutation, leaked
secret или попытке записать customer content. В таких случаях evidence имеет
`result=fail`, а не `pass`.

### D. Controlled real-shop sequence

Real-shop canary начинается только после заполненных sign-off полей в разделе
E, backup/restore reference и dry-run release gate. Cohort — одна заранее
allowlisted identity и один операторский слот; расширение cohort запрещено до
closeout записи. Обязательная последовательность:

1. Проверить exact SHA, migration/backup evidence, production secret mounts,
   webhook TLS/source filtering, выключенный флаг оплаты и read-only reconciliation.
2. Выполнить base plan + один разрешённый add-on payment. Подтвердить
   authoritative GET, webhook, exact receipt, entitlement и storage projection.
3. В разрешённом рабочем окне подтвердить досрочную разовую оплату
   сохранённым способом с отдельной скидкой по F278 FR-039 и
   [§8 runbook](../../docs/runbooks/billing-launch.md#8-ограниченная-приёмка-f278).
   Проверить один полный следующий период, сохранение текущего остатка и
   отсутствие второй оплаты или восстановления отозванного согласия.
   Календарные окна, окончательный отказ и переход в Free на границе, а
   также неопределённый и поздний исход проверяются в отдельно допущенной
   тестовой среде. Сохраняется отдельное окно тестового магазина на той же
   установке по §8. Управляемое время применяют только на изолированном
   стенде. Даты рабочих подписок сохраняются.
4. В merchant cabinet вручную выполнить full и partial refund. В GRAF проверить
   только read-only webhook/GET/list/registry convergence, bounded gap ownership
   и отсутствие customer-facing refund result/notification.
5. Сохранить metadata-only packet: exact SHA, capability rows, migration and
   backup references, metrics snapshot, stop/rollback rehearsal result and
   two-person decision. Любая незакрытая gap/неподтверждённая capability
   останавливает rollout и оставляет checkout disabled.

### E. Four-eyes sign-off record

| Gate | Required approver role | Status (`pending/pass/fail`) | `evidence_ref` | Valid until / trigger | Date + initials |
| --- | --- | --- | --- | --- | --- |
| Product: plan, storage ladder, fair-use and cohort | `product` | `pending` | `<ref>` | `<date/trigger>` | `<date / initials>` |
| Finance/accounting: COGS, VAT/54-ФЗ, receipt and ledger retention | `finance/accounting` | `pending` | `<ref>` | `<date/trigger>` | `<date / initials>` |
| Legal: offer, recurring consent, immediate-Free and email-only refund boundary | `legal` | `pending` | `<ref>` | `<date/trigger>` | `<date / initials>` |
| Security/QA: RLS, CSRF, redaction, provider boundary, accessibility and rollback | `security/qa` | `pending` | `<ref>` | `<date/trigger>` | `<date / initials>` |
| Infrastructure/on-call: backup, restore, TLS, secret rotation and stop path | `infrastructure/on-call` | `pending` | `<ref>` | `<date/trigger>` | `<date / initials>` |
| Canary decision: executor and independent approver are different people | `release owner + independent approver` | `pending` | `<ref>` | `<date/trigger>` | `<date / initials>` |

`pass` допустим только при наличии evidence_ref и независимого approver.
Подпись действует только для указанного SHA, магазина и cohort. При изменении
кода, схемы, цены, receipt/VAT, provider capability, secrets, cohort или
unresolved incident все записи становятся `stale`; checkout и renewal снова
выключаются.

### F. Stop/rollback rehearsal

До real-shop canary оператор в test shop выполняет dry-run остановки и записывает
результат. Выключение флага оплаты должно:

- выставить в защищённой deployment-конфигурации
  `TWOBRAIN_BILLING_CHECKOUT_ENABLED=false` и оставить
  `TWOBRAIN_BILLING_PROVIDER_OBSERVATION_ENABLED=true`, чтобы сверка с
  провайдером продолжалась, затем пройти
  `infra/scripts/cd-remote.sh --dry-run`; `--execute` разрешён только отдельным
  release approver;
- заблокировать новые checkout, zero-binding и automatic renewal mutations,
  сохранив cancel/refusal, payment history, support email, Record/Stop,
  deletion и export;
- сохранить только metadata-only incident (`incident_ref`, severity, owner,
  deadline, exact SHA); не удалять ledger, не менять entitlement задним числом
  и не запускать refund из GRAF;
- после устранения причины выполнить backup/restore и migration compatibility
  checks, затем вернуть checkout только новой парой подписей. Для rollback
  приложения использовать [общий rollback runbook](../../docs/deployments/2brain-rec/rollback-runbook.md);
  downgrade схемы без утверждённого backup запрещён.

Результат `pass` требует проверки обеих настроек и действующих API,
processing и maintenance по §6 runbook. Новые операции заблокированы,
webhook, GET/list и сверка начатых операций продолжаются. Выключение само
по себе не меняет оплаченный срок, а техническая запись об инциденте
не содержит идентификаторов провайдера, платежа, возврата или исходных
данных. Нарушение любого условия блокирует проверку рабочего магазина.

## Production gate — separate approved release step

After every product/unit-economics/finance/accounting/legal/security/privacy/
accessibility/QA approval, approved source-retention policy, real-shop recurring
and zero-binding confirmation, and closure of relevant global rollout blockers:

```sh
infra/scripts/cd-remote.sh --dry-run
```

Only explicit release authorization permits `--execute` and checkout enablement.
The controlled canary proves base + one enabled add-on payment, authoritative
GET/webhook, entitlement/storage, payment receipt, досрочную разовую оплату
сохранённым способом по F278 FR-039, manual merchant-cabinet full + partial
refunds outside GRAF, observed refund
receipt/list/registry convergence and zero product refund mutation.
Календарное продление, окончательный отказ и поздний исход проверяются
отдельной тестовой матрицей. Фактическое получение #7524 также имеет
собственную приёмку. Выпуск и развёртывание требуют отдельного разрешения.


## Сверка пяти открытых задач — 2026-10-27

Полоса: `Docs-only / mechanical`. Исправляется учёт после чтения текущих
исходников и исходных критериев GitHub; код, схема и настройки не меняются.
Прежние результаты выше сохранены как исторические. Их общий итог 80/7 и
утверждение о завершении T075–T077 не являются текущей приёмкой этих задач.
После снятия пяти неподтверждённых отметок: **75 отмечены / 12 открыты**;
это подсчёт отметок всех 87 задач, а не новая проверка остальных 82 задач.

| Задача и issue | Почему остаётся открытой |
| --- | --- |
| T062 / #4917 | Указанный `test_referral_rewards.py` проверяет вспомогательный расчёт месячного/годового начисления и истечение; полная сохраняемая цепочка выдержки 14 дней, предела 180 дней, непрерывного срока, отмены продления и подтверждённого возврата не доказана. |
| T068 / #4922 | `test_billing_notification_flow.py` проверяет тексты всех типов и сохранённую отправку, начиная с прямого помещения события чека/пробного срока в очередь. Полная цепочка от каждого исходного события из T068 до единственного уведомления не покрыта. |
| T070 / #4926 | `fair_use.py` сохраняет проверку и уведомление, принимает апелляцию; вызов `persist_review` из рабочего классификатора или обслуживающего процесса не найден. `resolve_review` меняет только объект в памяти. |
| T075 / #4930 | Функции импорта реестров, проверки полноты и формирования расхождения вызываются внутри `registry.py`, но рабочий вход, сохраняющий результат импорта и назначение ответственного, не найден. |
| T077 / #4932 | `monitoring.py` содержит снимок показателей и его объединение без найденных рабочих потребителей. Существующие ограниченные показатели административной страницы не доказывают весь исходный набор наблюдения и диагностики запуска. |

Для каждой строки перечитаны исходная issue и последние содержательные
комментарии, соответствующий тест или функция и найденные места вызова в
`apps/server/src/twobrain_rec_server/`. Тесты и приложение в этой сверке не
запускались; исторические результаты не выданы за новый прогон. Эти issues
уже открыты и не закрываются этим документальным изменением. Остальные
задачи, приёмка F140, включение оплаты и выпуск не принимаются.


## T074: PostgreSQL и три подтверждённых отказа — 2026-10-31

Переиспользовать одноразовую migrated PostgreSQL штатного test runner.
Запустить existing `test_billing_renewal_planner_postgres.py`,
`unit/test_renewal_charge.py` и `e2e/test_billing_test_shop.py`. Новый сценарий
проходит все три окна через настоящий planner/charge, читает commit из новых
sessions и проверяет ровно один transport POST/notification на отказ; повтор
того же operation не создаёт вторую отправку. Между окнами новой operation нет.
Проверить оплаченный срок и grant/method, после третьего отказа выключенное
согласие и отсутствие четвёртой попытки. HTTP разрешён только существующему
offline MockTransport, внешние сервисы/почта запрещены.

Сохранить числа PASS/SKIP/FAIL и границы. Это дополнение автоматической
матрицы; отсутствие настоящего test shop или другой части FR-090 не прятать
за зелёной PostgreSQL. T074/#4928 закрывается лишь после отдельной полной
сверки исходного объёма.

Предварительный scoped analyze T074: FR-090 recurring-decline + принятое
F278 FR-014/US3 AC4–5 → исходная T074 и один существующий test file.
Проверены6 критериев reviewer checklist,3 окна и границы idempotency/authority/
paid-access/offline. Покрытие100%, несвязанных задач0, CRITICAL/HIGH0,
новых финансовых решений0. Исторические58 открытых checklist items
не принимаются; применимость к test-only отдельно разобрана reviewer.
Baseline до нового тестового кода:116 PASS/0 SKIP/0 FAIL,5.04s;
одноразовый PostgreSQL контейнер штатно удалён.


## T048: UNKNOWN при cutoff — 01.11.2026

Использовать существующий `paid_workspace` и одноразовый PostgreSQL штатного
runner, maintenance role с forced RLS, запрет HTTP. Создать продление настоящим
planner, синтетически отметить неизвестный исход, вызвать cutoff до/ровно
на границе. До исправления отсутствие notification должно дать RED.
После исправления commit и новая session подтверждают Free/unknown_pending,
ровно один pending `renewal_unknown`, attempts=0, того же recipient/workspace,
стабильный event_id, только invoice/action_path; текст явно называет Free и
не предлагает повторно платить. Повтор не создаёт дубликат;
rollback сохраняет прежний тариф и не сохраняет письмо. Дополнительно проверить
sent/processing, отменённое согласие, старый период/другого плательщика,
отсутствующий/несвязанный счёт, неправильный workspace scope и оконченный/
неотправленный платёж. Результаты не заменяют реальные письма/#7524 и не
закрывают исходную совокупную T048. Запуск: существующий server test runner
с `tests/integration/test_billing_renewal_planner_postgres.py` и профильными
`unit/test_renewal_charge.py`, notification event/delivery tests.

Дополнительная проверка T048 перед merge: UNKNOWN должен описывать событие
окончания периода в прошлом. Письмо может доставляться после позднего успеха,
поэтому заголовок/тело не обещают текущий Free или текущую неопределённость.
В PostgreSQL planner cases проверяются исторический текст, отсутствие повторного
списания и указание посмотреть актуальный статус в кабинете.

### T048: подтверждённый отказ → Free

В одноразовом PostgreSQL проверить три синтетических отказа с настоящим
planner/charge и переход в cutoff; отдельно поздний отказ после UNKNOWN/Free
и поздний третий отказ. До cutoff сохранить только attempt notice, после
окончания — один PAYMENT_FAILED на invoice без второй attempt notice.
Отозванное согласие не включается; деньги/grants не меняются письмом.
Проверить оба снимка payer/paid_through и связи, active personal Owner,
отрицательные состояния, rollback/повтор/новый сеанс/конкуренцию и точную
историческую дату МСК в тексте. Никакой настоящей почты/оплаты.


### T048: напоминание до продления

Проверить в существующем PostgreSQL planner одно обязательное upcoming
событие текущему Owner после сохранения первой допустимой операции, точные
принятые сумму/цикл/маску и даты первого окна/конца периода МСК. До commit
событие откатывается вместе с операцией; новый сеанс видит его один раз.
Повтор/конкуренция/local retry и следующие окна не удваивают reminder.
Пропущенное первое окно не создаёт догоняющее письмо. Проверить прежние
отрицательные финансовые границы и безопасный исторический текст, который
не обещает текущего будущего списания при задержанной доставке. Реальных
провайдеров/почты нет; broad T048/T068/#7524 и выпуск остаются открытыми.


### T048/T068: право на напоминание после постановки

В одноразовом PostgreSQL использовать настоящие роли, штатный планировщик
`plan_due_renewals`, новый сеанс отправщика и подставной транспорт. Проверка
в `apps/server/tests/integration/test_billing_notification_flow.py` должна
проходить от источника очереди, без прямой записи события. Для уже поставленных
писем проверить следующие отдельные случаи.

1. Действующий владелец получает одно письмо. Отключённая необязательная
   почта и последующий отказ от продления не меняют получателя и содержание.
   Повторный проход отправщика не вызывает транспорт повторно.
2. Смена владельца подписки, потеря активного членства, объединение аккаунта
   или исчезновение последнего подтверждённого адреса до взятия дают
   `suppressed` без вызова транспорта. Соседняя строка обрабатывается.
   Новый владелец не получает старое письмо. При замене подтверждённого
   адреса до взятия используется только новый действующий адрес того же
   пользователя. Отдельно пройти начало и завершение финализации
   аккаунта штатными функциями. При уже закрытом профиле письмо
   подавляется даже с сохранившимся подтверждённым адресом. Контроль с
   ещё отменяемым запросом закрытия даёт одно письмо.
3. Два параллельных отправщика дают одну сохранённую попытку. Проверить оба
   порядка с изменением полномочий: изменение зафиксировано до взятия, либо
   взятие зафиксировано первым и использует свой подтверждённый адрес.
4. При ошибке чтения перезапуск отправщика непосредственно до и ровно
   через 60 секунд проверяет сохранённый срок повтора. Пятая ошибка даёт
   `failed`, обращений к транспорту нет. При восстановлении до предела
   проверяются текущие полномочия, ключ остаётся тем же. Неопределённый
   исход после обращения к транспорту не повторяется. При потере ответа
   на commit взятия проверить оба исхода новым сеансом. Сохранённый
   `failed/postal_outcome_unknown` не приводит к отправке. При
   `pending/retry` отправка возможна только после нового взятия.
5. Удержать блокировку на первых 50 строках либо на их пространстве.
   Доступная следующая строка доходит до транспорта, а занятые строки
   сохраняют получателя и счётчик попыток. После снятия блокировки они
   снова доступны к обработке.
6. Ответ Postal `429` в профиле подтверждённого непринятия оставляет
   `retry/1` и срок 60 секунд. Новый процесс проверяет за секунду и
   непосредственно до срока: повторных HTTP-запросов нет. Ровно в срок
   действующий владелец даёт один запрос с прежним ключом. При утрате
   права после первого отказа строка переходит в `suppressed/1` без
   повторного запроса. Пятый известный отказ завершает строку без шестой
   попытки. Отдельный ответ `503` с неопределённым приёмом оставляет
   `failed/1/postal_outcome_unknown` без последующего запроса, в том
   числе после 60 секунд.

Отдельная проверка совместимости для выпуска. Создать напоминание штатным
планировщиком и сохранить отложенный повтор. На точном образе отката
проверить, что до срока нет вызова транспорта и что подтверждённая утрата
права до взятия не приводит к отправке. Затем подтвердить восстановление обработки
после возвращения совместимого отправщика с прежним ключом и счётчиком.
Для пути с остановкой отдельно проверить отсутствие активного прежнего
потребителя, сохранность строки на всём интервале и возобновление только
совместимым обработчиком. Локальная имитация времени и транспорта
проверяет поведение кода. Фактическая смена образа проверяется отдельно.

Проверить отсутствие изменений в операциях продления и отдельно прогнать
штатные соседние финансовые сценарии. Приёмка #7524 требует фактического
получения, а здесь проверяется только синтетический транспорт.

### T048: сумма и сроки подтверждённых событий — 01.11.2026

В штатном одноразовом PostgreSQL runner выполнить существующие
integration/test_billing_purchase_journey.py и test_billing_return.py,
unit/test_billing_notifications.py и notification flow/event/delivery tests.

1. Реальный HTTP checkout/подтверждение и новые sessions: initial, early,
   storage upgrade дают по одному payment_succeeded. Сумма совпадает со
   счётом, фактические даты — с grant/segments; отдельные сегменты не
   объединяются. Плановый интервал FR-105 остаётся открытым. Service gap не получает ложного подтверждения предоставления.
2. Поздний unknown/sent renewal после cutoff/cancel даёт один сохранённый
   success с фактическим периодом восстановления, не прежним paid_through;
   recurring authority не возвращается. Повтор/новое чтение не меняют payload.
3. Resume до окна и внутри окна: сумма из потреблённого quote уже включает
   storage, срок точно соответствует принятой дате с зоной/фразе. Последующая
   отмена/изменение подписки не переписывает событие, текст остаётся прошлым.
4. Проверить rollback настоящего производителя, повтор/дубликат без второй
   строки, сохранённого получателя, прежние denial/mismatch/owner границы;
   некорректные поля и старый payload без сумм/сроков безопасны и честны.
5. Сохранить числа PASS/FAIL/SKIP, команды и SHA. Настоящие письма/деньги
   запрещены, MockTransport — только синтетический провайдер. Полные
   T048/T068/#7524 и выпуск сохраняют собственную незавершённую приёмку.


Итог местной проверки содержания 01.11.2026: 498 уникальных окончательных
PASS без окончательных FAIL/ERROR/SKIP; настоящие rollback/dedup/new-session,
раздельные storage periods и resume до/внутри окна. Ошибочные попытки и
контрольные суммы сохранены в
[отчёте](validation-notification-content-20261101.md). Это незакоммиченная
проверка данного среза, до независимого ревью и точных GitHub gates будущего PR;
полные T048/T068/#7524 и FR-105 planned interval остаются открытыми.

Независимое кодовое ревью после этих запусков: APPROVE; все 498 уникальных
окончательных PASS и неизменность четырёх файлов продукта подтверждены.
[Отчёт проверяющего](review-notification-content-code-20261101.md).
Далее допускается локальная фиксация проверенного среза; push/PR/merge
ожидают окончания согласованного окна выпуска. GitHub gates ещё не пройдены.


## T048/#4903 — итоговая проверка уведомлений и планового срока — 13.12.2026

Исходная задача T048 завершена в master после слияния PR #8364. Предыдущие
ограниченные записи в этом файле сохраняют свои границы и исторические
результаты. Текущий итог сопоставляет все производители с постоянной очередью
и ограниченным обработчиком.

- Напоминание `renewal_upcoming`, подтверждённый отказ → Free, `renewal_unknown`
  и поздний подтверждённый успех проверены через штатные планировщик/операции,
  commit и отдельное чтение очереди. Для позднего успеха grant начинается с
  фактического восстановления, а согласие на будущие списания не включается.
- Ручное возобновление создаёт `autorenewal_enabled` из принятого снимка
  предложения, сохраняет сумму и расписание, а последующая отмена не меняет
  историческое письмо.
- PR #8364 добавляет неизменяемые `planned_service_starts_at`,
  `planned_service_ends_at` и `purchased_duration` во все четыре пути счёта.
  Фактическая выдача хранится отдельно и показывается вместе с планом только
  при расхождении.
- Worker захватывает строку до вызова Postal, повторяет только известный
  временный отказ не более пяти раз с задержкой 60 секунд, а неизвестный исход
  завершает без повторной отправки. Проверены актуальный получатель, tenant/RLS,
  rollback, дедупликация и конкурирующие отправщики.

Точный исходный код проверки: `fc3965071540dd0f9639b387913c7433c22cb9ba`.
Локальный профиль `run_local_postgres_tests.sh --focused` охватил 1163 собранных
теста из планировщика продления, notification flow, пути покупки и возврата,
unit/contract тестов уведомлений и управления продлением. Внешний Postal,
реальные деньги, почта и рабочий Dev в этот профиль не входят. Фактическая
получательская приёмка по #7524 остаётся отдельным критерием.

Подробная квитанция с числом итоговых тестов, командами, контрольной суммой
журнала и списком непроверяемых внешних ворот сохранена в
`validation-t048-closeout-20261213.md`.


## T068/T070 — синтетические уведомления о реферальном бонусе

Будущая приёмка по [контракту](contracts/notifications-support.md#реферальный-бонус-постановка-и-доставка): штатная подтверждённая синтетическая оплата и атрибуция → обслуживающий переход → commit → отдельный сеанс читает очередь → подставной транспорт. Не подменять рабочий источник прямым enqueue. Покрыть отдельную доступность на Free, сразу применённый бонус, отложенное применение, год/месяц и лимит, ожидание и risk hold, истечение, отклонение и подтверждённую отмену бонуса; до commit письмо отсутствует для отправщика. Проверить неизменность оплаченного срока при отмене, отсутствие новой попытки списания при cancel-scheduled, rollback и повтор перехода.

На двух синтетических пространствах подтвердить получателя, отсутствие переадресации новому владельцу или плательщику, подавление при потере права до отправки, необязательную почтовую настройку, отсутствие сырых идентификаторов и проверенный адрес. Сохранить только безопасные результаты; реальных платежей, писем и провайдерских вызовов нет. Изолированная проба прав очереди отдельно: 1 PASS, результат не доказывает производитель события или доставку.

Проверить отдельно:
- Free: одно письмо о доступности с датой истечения, без обещания числа
  дней; при первом собственном подтверждённом платном периоде — одно
  применение. Если бонус истёк, письма об истечении нет. Частичный остаток
  лимита: письмо указывает фактически применённое число дней. Нулевой
  остаток, ожидание, открытая проверка и отклонение: писем нет.
- После смены владельца, отключения настройки или объединения аккаунта
  старое письмо подавляется до отправки; новый аккаунт, новый плательщик и
  новый владелец его не получают. Новый переход по прежней привязке
  объединённого аккаунта тоже не создаёт письма. Ссылка /referrals без
  параметров открывает выбранное пространство; переключение на другое
  не показывает чужую историю.
- Сбой проверки при постановке: переход и очередь не сохранены; повторный
  проход источника создаёт ровно одну запись. В очереди: ошибка проверки
  до транспорта даёт retry, перезапуск сохраняет счётчик; после
  восстановления проверки допускается отправка, после пяти попыток
  остаётся failed без обращения к транспорту. Отдельно проверить, что
  неопределённый исход после обращения к транспорту не отправляется повторно.


### T068 / #4922: от платёжного события до почтового обработчика

```sh
bash apps/server/scripts/run_local_postgres_tests.sh --focused \
  tests/integration/test_billing_renewal_planner_postgres.py \
  tests/integration/test_billing_notification_flow.py \
  tests/unit/test_billing_notifications.py -q
```

Постоянный сценарий `test_committed_billing_events_reach_one_delivery_each`
работает в отдельной базе с применёнными миграциями и ролью maintenance без
обхода RLS. Начальная оплата и готовый чек создаются штатной обработкой
синтетического подтверждения. Планировщик создаёт напоминание. Без номера
платежа на границе срока появляется только уведомление о неопределённости;
поздний подтверждённый отказ после восстановления номера той же операции
добавляет итоговое уведомление без сообщения о новой попытке.

Обработчик видит ровно эти пять записей, читает сохранённого подтверждённого
получателя и отправляет каждую один раз даже с выключенной необязательной
почтой. Тест наблюдает сохранённый захват из новой сессии и проверяет, что
повторный запуск не меняет записи и не вызывает транспорт снова.
Транспорт подставной; реальные платежи, письма и операции над рабочими
данными исключены. T068 и #7524 остаются открытыми.

Профильный прогон 10.11.2026 до объединения с реферальным срезом: **159 passed, 0 failed, 0 skipped** (31,63 с),
контейнер удалён. Тест прогнан после набора планировщика: его очередь
изолирована от накопленных записей соседних проверок. SHA-256 локального
журнала: `e6f09c6492e7d599f73952b74c6ffb5dc67bfb6f4d306fe162fd6e9906400f7e`.

[Ревью требований](review-billing-notification-flow-requirements.md): 6/6.
Анализ среза: требования FR-070–072, модель очереди, план и T068 согласованы;
0 критических и 0 высоких замечаний в пределах пяти сценариев. Проверка
полноты подтвердила их покрытие без изменений исходной T068. Этот прогон не покрывает
пробный срок, пороги 80/95/100%, другие состояния чека и поздний успех.
Реферальные сценарии описаны отдельно выше.

После объединения с реферальным срезом #7966 та же команда на базе
`5f90cf028e8c4a3590d23717b7a63930c00ba3b2` проверила оба набора:
**174 passed, 0 failed, 0 skipped** (42,86 с); контейнер удалён.
SHA-256 журнала: `0df076acf415b074b5a67b6dd86074a58e784aa7e86c8aca515b72b071d37d25`.

### T068 / #4922: опрос чека → сохранённое письмо

После расширения существующего сценария выполнить из корня:

```sh
bash apps/server/scripts/run_local_postgres_tests.sh --focused \
  tests/integration/test_billing_renewal_planner_postgres.py \
  tests/integration/test_provider_refund_observation.py \
  tests/integration/test_billing_notification_flow.py -q
```

У теста `test_receipt_poll_checks_provider_before_overdue_and_keeps_payment`
пять ответов подставного GET после порога 72 часов. Для подтверждённой
готовности новая сессия видит одну сохранённую запись. Отправщик до транспорта
фиксирует `failed / 1 / postal_outcome_unknown`, затем после успешного
подставного ответа сохраняет `delivered / 1`, время доставки и отсутствие ошибки.
Проверяются текущий подтверждённый плательщик, выключенная необязательная
почта, тема «Чек доступен» и безопасный переход. Повтор не вызывает транспорт.
Отмена, ожидание, недоступный и неполный ответы сохраняют прежние различия
сверки, но без клиентской записи или вызова. Во всех вариантах платёж
остаётся подтверждённым; к реальным провайдерам запросов нет. Отдельная
PostgreSQL с FORCE RLS защищает проверку всей очереди от соседних сценариев.
Проверить отсутствие пропусков и удаление одноразовых контейнеров.
Результат не закрывает T068, задачи операторской сверки или #7524.

Профильный прогон 10.11.2026: **173 прошли, 0 ошибок и 0 пропусков**
(84,41 с), одноразовые контейнеры удалены. Независимое
[ревью требований](review-late-receipt-delivery-requirements.md): 5/5.
Сверка полноты подтвердила перенос единственного теста; рабочий код и T068
не менялись. SHA-256 журнала: `e6c2280fe7ec61fdc56cc9e4f6707000f4138c35b2103e6163f45404a9b0b697`.

## T075/T077: проверка сроков регистрации чека — 10.11.2026

Выполнить в отдельной PostgreSQL с реальными миграциями и FORCE RLS,
синтетическим временем и подставным YooKassa; сеть к реальным провайдерам
запрещена. Сценарии в `apps/server/tests/integration/test_billing_receipt_escalation.py`
(путь для реализации); после добавления:
`cd apps/server && python -m pytest -q tests/integration/test_billing_receipt_escalation.py`.
Дополнительно — существующие проверки `test_billing_reconciliation.py`,
`test_billing_reconciliation_activity.py` и клиентских уведомлений.

1. GET платежа → GET того же чека и обратный порядок: одна запись времени,
   одно основание отмены, включая первичную покупку. Повтор и конфликт ID/
   родителя/магазина не меняют результат. Два возвратных чека не смешиваются.
   Один ID в одном магазине и среде: два конкурентных счёта получают
   ровно одну связь; повтор для победившего родителя проходит, смена
   родителя отклоняется без изменений. Одинаковые ID в разных магазинах
   или средах независимы. Откат освобождает ключ; удаление счёта удаляет
   связь. Проверить заполнение из старых карт, отказ миграции при дубликате
   или неверной связи, запрет чужих ролей и неверного контекста сверки,
   а также сохранение прав после повторного bootstrap. Сравнить карты и
   технические связи до и после цикла upgrade → downgrade → upgrade.
2. `72h−1μs`: основания нет; ровно `72h`: одно основание при сохранённом
   `pending`. Если перед захватом `succeeded`, нового основания нет.
   `canceled` сохраняется сразу; ранее поставленная просрочка остаётся в
   истории. Откат транзакции и новый процесс не теряют или не удваивают запись.
3. Старый `pending` без времени: возраст неизвестен, даже после
   переподтверждения нижней границы. Старый `canceled` без повторного GET
   не порождает событие; свежий подтверждённый GET того же старого canceled
   сохраняет одно основание. Не использовать timestamp webhook или платежа.
4. Опрос после 24ч, до 10 GET за 60с, устойчивый порядок и резервирование
   на 300с после ошибочного GET/отката; проверить конечную смешанную очередь,
   свежий terminal и timeout/429 на 72ч, откат часов, tenant/maintenance
   scopes, ноль POST к провайдеру и изменений grants/recurring/refund. Клиентский outbox получает
   только прежнее письмо о готовом чеке оплаты при подтверждении регистрации.
   Отдельные негативные случаи: второй ID чека оплаты, старые
   противоречащие payment entries, перепривязка ID возврата, неверный
   магазин/среда до GET, несовпадающий запрошенный ID, неверный optional
   payment hint, legacy без привязки и legacy с полной проверкой,
   повреждённая/полная карта. В каждом случае не потерять прежнее
   подтверждение; без проверенной связи нет нового основания. Полный legacy
   GET сохраняет привязку отдельно, после рестарта даёт законный опрос и
   проверку 72ч; смена магазина отключает этот GET. Неудача
   подтверждения чека не меняет результат уже подтверждённой оплаты.
   Проверить равные времена после нового процесса и конкурентный захват:
   одна резервация/попытка, терминальный ответ на пороге исключает
   просрочку, timeout сохраняет только последнее подтверждение. Счётчики
   неполноты и границы выборки видны в результате maintenance; отдельные
   tenant и неподходящая maintenance роль не получают глобальный проход.

5. Доказательство источника реакции не включает доставку. Отдельно:
   надёжное чтение O16, восстановление очереди, подставной Postal, test-shop
   и подтверждение фактического получения владельцем в разрешённом режиме.

## T077: проверка передачи чеков в O16

Подставной YooKassa/Postal, изолированная PostgreSQL с настоящим FORCE RLS,
без реального письма. Отдельно выполнить PostgreSQL тесты миграции/чтения
и прежние тесты `test_billing_observation_alerts.py` и
`test_billing_monitoring_postgres.py`. Ожидаемые результаты:

1. Принять отмену, оба класса просрочки, два чека возврата и повтор из новой
   сессии. Откат не даёт строки; один принятый факт даёт один прирост.
   Одновременные изменения разных счетов не блокируют друг друга на общей
   изменяемой строке. Прямой доступ app/tenant/неправильного контекста
   отклоняется; probe только читает. Проверить повторный bootstrap прав.
2. Перенос валидной истории при блокировке записи, отказ повреждённого
   основания без частичной записи, отказ удаления непустого источника
   при downgrade. Удалить исходный счёт между двумя чтениями и проверить
   точный сохранённый прирост, отсутствие идентификаторов в записи,
   снимке, выводе и письме. Поздний commit после более новой строки,
   повтор одного снимка, probe outage и следующий здоровый снимок.
3. Replay прежнего v1 журнала, первый v2 с нулями и с ненулевыми counts,
   только один изменившийся kind, позднее снижение числа, schema rollback
   после первого v2 и восстановление с тем же/другим поколением. Сверить
   прежние 0109 счётчики, producer heartbeat, записи accepted и сроки.
4. Три фискальных основания и старый incident делят прежнюю очередь:
   до одного POST за tick, ротация при unknown, сохранённый интервал
   ≥300с и отсутствие повторного POST для durable accepted после restart.
   Повреждённый/неполный журнал и failed/unknown не становятся принятием.
   Неизменный count после решения владельца не открывает новый incident.
5. Отдельно при выпуске: совместимые pinned source/controller и backup
   restore с удержанием рассылки, отсутствие доступа к данным клиентов,
   штатный независимый Postal маршрут, тестовый магазин и подтверждение
   получения назначенным владельцем. Без этой приёмки T077 остаётся открытой.


Дополнительные отрицательные сценарии для допуска:

- История в двух tenants: под неполной миграционной ролью второй счёт
  невидим; миграция обязана остановиться без таблицы/переноса. Под
  доверенной ролью сверить суммарное чтение. После установки и повторного
  bootstrap проверять effective grants, запрет runtime SET ROLE,
  прямой вызов, прямой INSERT и попытку привязать функцию к иной таблице;
  штатная атомарная запись через invoice остаётся допустимой.
- Прогнать допустимые смешанные пары: новый primary со старым
  witness/source v1, затем оба новых с прежним status peer. Старый
  primary с v2 source не является вариантом выпуска. Невалидный v2
  не фиксирует минимум. Восстановить совместимый journal с v2, показать
  отказ v1 после replay и после recovery; pre-v2 backup с доказанным
  более новым head не открывает повторный bootstrap.
- В первой generation записать принятый, неполученный и закрытый receipt
  basis. В новой generation при проверенном равном raw count сохранить
  accepted, паузу открытой попытки и отсутствие нового incident для
  закрытого. При приросте обновляется только соответствующий basis;
  при снижении остаётся hold для receipt-реакции. Авария после sample,
  до incident — следующий повтор завершает шаг. Прежние J5/J6 unaffected.
- Для confirmed/unknown/canceled проверить severity, раздельный текст,
  закрытый evidence class, отказ завершения по одному письму и по
  устаревшей ревизии. При неизвестной свежести пример успешного resolved
  содержит проверенный свежий исход для всего текущего basis. Без
  доказательства разрешение не выдумывается; неизменный count не
  создаёт следующий incident после принятого решения.

### T048/T068 — подтверждение поздно начавшегося оплаченного периода

- В согласованном файле T068 использовать отдельную PostgreSQL и рабочую
  роль RLS. Планировщик и отправка создают исходную операцию; подставной
  HTTP отвечает pending. Рабочий переход на Free фиксирует неизвестный
  исход. Проверенный GET той же операции сообщает захват денег до границы;
  GRAF применяет результат после неё. В новой сессии виден один полный
  grant; ранее отозванное согласие и его версия не меняются.
- Отдельной сессией в подставном отправщике проверить сохранённый захват
  одного подтверждения и точные фактические даты в МСК. Письмо сообщает о
  начале периода в GRAF, не о времени банковского списания. Проверить
  обязательность при выключенной необязательной почте и отсутствие нового
  платежа, права или письма на повторе.
- Применение раньше и ровно на границе, неполная/изменившаяся связь снимков,
  исторический payload и неизвестное значение признака сохраняют обычный
  текст. При неподтверждённом результате, непредоставленной услуге и откате
  подтверждения выданного срока нет. Связь с чеком не подменяет его отдельный
  источник. Реальные письма, платежи, данные и приёмка #7524 исключены.


## T070/T068: storage 80/95/100 — будущая приёмка

High-risk-product, S1–S9; до кода независимый storage-notices checklist,
Analyze и существующие #4926/#4922. Использовать owned серверный Python,
проверить __file__, свободное место и изолированный PostgreSQL runner с полным
migration head, настоящей maintenance ролью без BYPASSRLS/FORCE RLS. Сеть к
реальным провайдерам запрещена; только подставной Postal. Это сценарии,
ещё не результаты; команды выполняются после появления соответствующих tests.

1. В `tests/integration/test_billing_notification_flow.py` seed начальную
   синтетическую историю ниже порога и пересечь 80/95/100 штатной публикацией
   маленького M4A через upload/finalize/нормализацию. Переиспользовать
   FakeNormalizationPipeline и _accept_first_party_recording. Не создавать
   причинный переход прямой записью TrackArtifact либо enqueue.
   Точные bytes до/на/после каждой границы, резерв сам по себе не событие,
   Free без subscription, успешная замена без промежуточного двойного учёта.
2. Отдельно первое высокое, normal→100, 80→95→100, повтор, снижение и
   наблюдённый повторный подъём. Изменение capacity без публикации — настоящий
   expiry trial/paid или существующий подтверждённый entitlement transition,
   не ручная правка capacity cache. No-archive/deleted/WAV не меняют used.
3. До commit sender не видит outbox; новая session после commit видит одно
   pending/0 с неизменным recipient и snapshot. Подставной sender открывает
   отдельную session и видит прежний durable unknown claim до вызова; один
   успех → delivered/1, повтор observer+sender не даёт второго вызова.
   Rollback, неизвестный commit, новый процесс и конкуренция не удваивают event.
4. Verified address/preference/owner/member/billing owner/merged/closed:
   до постановки отсутствие не накапливает старые события; ошибка не
   поглощает подъём. Потеря каждого права после постановки и после первой
   sender выборки подавляет старую строку, включая потерю адреса. Новый
   owner не получает старое письмо; новое собственное наблюдение допускается.
   Cooling/cancel сохраняют право; начало finalizing и blocked после него
   исключают письмо. Begin-finalization чистит state всех frozen content_workspace_ids
   атомарно с identity=closed до fanout;
   следующий observer не воскрешает его. Workspace DELETE также cascade.
5. N=0/1/100/101/201, равные времена/разные UUID, новая вставка впереди и
   позади cursor, новые created_at после cutoff и поздний commit старого
   created_at; restart после каждого сохранения и конкурентные проходы.
   Каждый исходный кандидат конечной стабильной когорты пройден за
   ceil(N/100)+1 вызовов при полном успешном бюджете; измерить время партий.
   Ошибка одного кандидата/lock timeout не удерживает первый UUID навечно;
   прежний band сохранён, следующий цикл пробует снова. Savepoint failure
   одновременно с begin-finalization не воскрешает state; проверка блокировок
   различает Workspace row и advisory lock. Итог неполноты переживает новый цикл. Deadline/cancel/DB
   отказ дают явную неполноту без ложного нуля или продвижения commit.
6. Настоящие app/media/request/worker/неправильный operation/area/SET ROLE/
   superuser/row_security off denied; разрешён только точный контекст.
   Проверить schema CHECK, bootstrap повторно и очистку account context.
   Empty migration downgrade/upgrade; nonempty downgrade отказывает до потери
   состояния; backup/restore synthetic state/outbox/cursor сохраняет поколения.
   Удалить временные container/dump finally, сохранить logs/XML/SHA/выход.
7. Template/unit tests: точные historical used/capacity/МСК/путь; malformed
   payload/unknown level/несоответствующий процент не выдумывают снимок.
   Retry guard после ошибки >=60с и предел пяти сохраняется после restart;
   unknown Postal не повторяется. Большая задержка/новый уровень не стирают
   историческое событие и не создают текущих утверждений.

После реализации: профильные notification/связанные publication/account-close
наборы и RLS migration, independent code review, Converge, fragment/процесс,
три штатных PR gates точного SHA и актуальной основы. T068/T070 остаются [ ];
#7524, Dev/production/выпуск и остальные семейства сохраняют свою приёмку.

## T070/T068: будущая приёмка операторского источника fair-use

FU1–FU8 и [договор](contracts/fair-use-operator.md). Это план проверки,
не выполненные тесты. Сначала независимый checklist/Analyze/issue sync.
Только изолированная PostgreSQL, реальные bootstrap/FORCE RLS/LOGIN,
синтетические субъекты/непрозрачные основания и подставной транспорт.
Рабочая БД, настоящий операторский intake и реальная почта не используются.

1. Вызвать настоящий CLI create в READ ONLY по умолчанию: ни review, ни
   audit, ни outbox не записаны. Без evidence-reviewed, с неизвестной
   capability/reason, чужим субъектом, отсутствующей областью и закрытым
   аккаунтом — безопасный отказ без записи/echo. App/media/owner SET ROLE,
   неверный operation/feature, row_security=off также не полномочия.
2. Execute create → commit → новое соединение: notice и audit/queue видны
   вместе, срок ровно starts_at+24ч. Повтор/два конкурентных ввода сохраняют
   одну review и одно письмо на исходного адресата. Несовместимый повтор
   отклоняется. Принудительный rollback не оставляет следов нового действия.
3. Штатный sender → один подставной вызов; повтор процесса не дублирует.
   Необязательная почта отключена — обязательное письмо всё равно идёт.
   Письмо не содержит evidence/operator/UUID/встречи/контакты; ссылка только
   на /account/fair-use. После постановки unlink/смена owner/закрытие аккаунта
   не перенаправляют письмо и дают доказуемое подавление. Ошибка чтения
   даёт retry, не suppressed; неизвестный транспорт не повторяется.
4. Настоящий cabinet POST с session/CSRF и своей lineage → первая апелляция
   сохраняется и даёт отдельную очередь/одну отправку, повтор — без дубля.
   Чужой пользователь и неправильный CSRF не меняют строку. Deadline
   исходный; state appealed сохраняет существующий account-merge конфликт.
5. Execute resolve cleared/confirmed → commit → новое соединение видит
   state/resolved_at/resolution_code и audit/outbox. Повтор того же решения
   не меняет время или письмо; другое решение/код даёт конфликт. Откат
   сохраняет прежнее состояние. Позднее решение не стирает факт просрочки.
   Проверить существующий include_confirmed=False: restricted/appealed
   блокируют merge, notice/cleared/confirmed — нет. Не выдавать это за
   проверку всех операций объединения или фактического применения санкции.
6. Статически и предметно сохранить оплаченный срок/коммерческий баланс,
   local Record/Stop, existing read/export/delete; CLI не принимает urgent
   и protected capabilities. Нет provider/refund calls, новой службы,
   таблицы квот или самостоятельного почтового повтора.
7. После узкой миграции проверить прямым SQL под настоящими LOGIN, отдельно
   от Python helper: app/media не создают review, не разрешают её, не меняют
   исходные поля/первую дату; app сохраняет только допустимую subject/lineage
   апелляцию. Нельзя сфабриковать операторский audit, изменить/удалить новую
   историю или вывести её из защищённого action. Проверить bootstrap повторно,
   table/column grants, FORCE RLS, неправильные operation/feature, SET ROLE,
   row_security=off. Владелец миграций не является положительной runtime ролью.
8. Миграция со старыми notice/restricted/appealed/cleared/confirmed не меняет
   строки и не создаёт доказательство/письмо задним числом. Непроверяемое
   старое final решение не получает выдуманного actor. Destructive downgrade
   с новой историей отказывает. Существующий smoke cleanup не получает право
   стирать защищённый audit; штатное закрытие сохраняет retained metadata.
   При конфликте схемы — атомарный отказ, без частичной миграции.
9. Cabinet GET/POST сохраняет доступность/клавиатуру/CSRF/объявление результата,
   различает notice/appeal/сохранённый результат, показывает срок final как
   исторический. Старое confirmed не выдаётся за снятие ограничения, cleared
   не обещает снятие всех санкций. Notice→appeal→fair_use_conflict→resolution,
   lineage, stale preview и повтор нового intent проверяются по прежней F178.
   Необходимые NOWAIT/rollback не оставляют частичного audit/queue. Для retry
   проверить обе стороны delay: poll и claim до/после60сек, предел5 и unknown.
10. Автоматический audit: настоящий create/appeal/resolve через DB trigger
    даёт один canonical event, Python не делает reserved INSERT. App И
    maintenance не могут INSERT/COPY/UPSERT поддельный event, даже с правильным
    writer GUC/actor/depth/metadata; нельзя UPDATE reserved→ordinary или
    ordinary→reserved, actor/time/payload, DELETE/TRUNCATE. Ошибка audit
    trigger/INSERT/unique/commit откатывает source и outbox; no-op ничего не
    добавляет. Writer NOLOGIN имеет только INSERT нужных столбцов,0 SELECT/
    UPDATE/DELETE/membership; current_user внутри DEFINER — writer, исходный
    session_user сохранён отдельно. PUBLIC/runtime не могут EXECUTE/attach/
    REPLACE/disable функции/триггеры, shadow temp/public объекты или SET
    session_replication_role. Два bootstrap и новая login сессия сохраняют
    exact effective ACL/definitions/owner/ALWAYS/FORCE RLS; failed bootstrap
    не оставляет широких grants. Прежние nonreserved audit writers не ломаются.
    По точному контракту audit v1 проверить каждый required key/столбец,
    unknown-key, wrong-type/boolean-as-number, missing-key, forbidden SQL/JSON
    null, неверные enum/версию/UUID/time и межполевые несоответствия. Operator-ref
    `^op-[0-9a-f]{32}$` одинаково отклоняет empty/null/overlong/short/control/
    whitespace/Unicode/uppercase в CLI dry-run/execute и настоящем DB guard
    перехода, без записей/echo. Отсутствующий/не true evidence-reviewed
    также запрещает maintenance переход. App appeal с подставными operator
    GUC всё равно получает source=request и null заявления в audit.
    Невалидный автоматический envelope проверять отдельной trusted test
    setup транзакцией в изолированной БД, вызывая реальный INVOKER audit guard
    под настоящей минимальной NOLOGIN writer ролью; это отрицательная проверка
    функции, не положительный операторский путь. Положительные create/appeal/
    resolve выполняются только настоящими runtime LOGIN/рабочими входами;
    роль владельца не заменяет их. После каждого отказа source/audit/outbox
    сохраняют прежний снимок.
11. Под настоящим validated AccountMergeTenantContext SELECT FOR UPDATE
    должен действительно удерживать review до конца транзакции: второе
    соединение resolve/appeal ожидает либо безопасно перезапускается. При
    тех же merge proofs фактический UPDATE state/original/terminal запрещён.
    Не подменять доказательство обычным SELECT: UPDATE USING применяется и
    к блокирующему чтению. Include_confirmed=False и F178 stale preview прежние.
12. Cleanup без fair-use истории полностью удаляет прежний synthetic scope.
    С любой review/защищённым audit или ошибкой preflight возвращается
    protected_fair_use_history ДО DML/objects,0partial changes; DELETE review
    не выполняется даже для пустой таблицы. Принудительно проверить источник,
    конкурирующий с root preflight, без потери истории/объектов. Ни существующий
    cleanup context, ни actor/depth не открывают исключение. Временную БД
    целиком удаляет администратор тестового стенда после сохранения логов,
    а не продуктовая maintenance роль через снятие защиты.

Профильный запуск после реализации:

```sh
bash apps/server/scripts/run_local_postgres_tests.sh --focused \
  tests/integration/test_billing_notification_flow.py \
  tests/unit/test_fair_use.py tests/contract/test_fair_use_ui.py
```

Добавить в тот же scoped набор точные новые CLI/identity/merge-regression
случаи после их определения в tasks. Не называть отсутствие этих случаев
PASS и не запускать весь прежний набор без причины. После проверки сохранить
хеши/логи/cleanup, code review/Converge/fragment и три PR gate. T070/T068 `[ ]`,
полный FR-107, фактическое #7524, Dev, выпуск и сервер — отдельные условия.


## T070/T068: account-close notice ACN1–ACN6 — будущая приёмка

До кода независимый checklists/account-close-notices.md полностью принят,
Analyze без CRITICAL/HIGH и подтверждены существующие #4926/#4922.
Только disposable PostgreSQL17 и синтетические аккаунты; реальные данные,
платежи, Postal и службы не менять. Проверки выполняются production handlers,
сервисом и обычным sender с транспортом, ограниченным текущим тестом.

1. Browser session+CSRF+confirmation → schedule/commit → один snapshot; повтор
   запроса не меняет snapshot/recurring version. Cancel → второй historical
   snapshot; новое schedule → новый request/event. Rollback/ошибка enqueue
   не оставляют переход/письмо и не запускают транспорт.
2. Mandatory notice при отключённой optional email, точные исходные даты/МСК,
   один /settings/account, без UUID/token/email/meeting content в тексте/URL.
   Планирование, отменённое до доставки, читается исторически без ложного
   обещания активного закрытия/восстановления списаний/окончательной очистки.
3. Истинный worker LOGIN/NOBYPASSRLS: requester/owner/membership/address
   missing/closed/merged/foreign/changed, malformed/legacy/tampered snapshot,
   finalize boundary и несогласованные даты → ноль transport/terminal suppressed.
   Ошибку чтения отличать от подтверждённого отсутствия; poll→claim mutation
   не может отправить старый body. Другие tenant rows не затронуты.
4. Одновременные sender, source lock/новый worker restart: один сохранённый
   claim до HTTP, независимое соединение читает unknown+attempt до transport;
   попытки ≤5/пауза≥60с, future not-before не отправляет. Известный временный
   Postal отказ может повториться, unknown/crash не повторяются.
5. Профильные account-close/lifecycle/fanout/notification и затронутые F178
   регрессии; точные исходные хеши/результаты/пределы в внешнем каталоге.
   Converge и точные SHA/base PR gates отдельно, T068/T070 остаются [ ].
   Stub подтверждает приложение→transport boundary, #7524 требует inbox.


## SSN: будущая приёмка выбора хранилища — T070/T068

До кода обязательны новый reviewer-owned checklist, Analyze и существующие
#4922/#4926. Это план будущей проверки, не результат. Одна собственная
disposable PostgreSQL17, настоящие app/maintenance LOGIN/NOBYPASSRLS,
синтетические данные, прежний Postal sender с подставным транспортом.
Роли готовить штатным scripts/bootstrap_runtime_database_roles.py;
использовать apps/server/scripts/run_local_postgres_tests.sh --focused
с именованными SSN-сценариями в tests/integration/test_billing_notification_flow.py.
До тяжёлого запуска disk ≥80ГБ; реальные данные/платежи/почту/Dev не трогать.

1. Причинный RED: настоящий HTTP preview→consent confirmation от Owner для
   storage_schedule→commit→новое соединение→обычный sender не даёт требуемые
   исторические числа/фазу в текущем коде. После минимальной реализации тот
   же тест GREEN. Не создавать delivery вручную для доказательства producer.
2. Schedule→повтор consumed quote→cancel→повтор актуального пустого cancel→
   новое preview/confirmation: по одному источнику/письму на реальное действие,
   no-op без version/письма; старая версия при новом выборе не отменяет его.
   Только no-money операции, без invoice/provider вызова; права/согласия/grants
   не меняются ради письма. Проверить rollback source+outbox на ошибке enqueue.
   Отдельное соединение держит блокировку подтверждённого адреса. Оба
   запроса возвращают 409, выбор и очередь сохраняют прежнее состояние.
   После освобождения блокировки тот же запрос сохраняет действие один раз.
3. Month/year, базовые5ГБ/добавленные пакеты, уменьшение, bonus/prepaid и
   deferred below-floor: точные принятые цена/даты/байты, сохранённые paid rights.
   Позднее изменение каталога/применение/новый выбор не подменяет текст.
   Cancel при недоступном каталоге сохраняется и ничего не принимает по цене.
   Русский текст, секунды/МСК, точные копейки, один безопасный URL; нет
   provider IDs/контактов/UUID в body, ложного текущего лимита/следующего платежа.
4. Исходный Owner/marker/membership/billing owner, missing/closed/merged identity,
   email inactive/unverified/empty/changed, foreign source/tenant, неправильный
   quote/operation/version/snapshot/даты, legacy payload, finalization: ноль
   transport при suppression, без подмены получателя. Optional=false не мешает
   обязательному письму. Ошибка чтения отличается от подтверждённого отсутствия.
5. Два sender, source NOWAIT lock и poll→claim mutation; отдельная session видит
   failed/postal_outcome_unknown+attempt до callback; source locks свободны
   при transport. SQL/commit error → транспорт0, bounded retry≥60с/≤5,
   future due не отправляется. HTTP 429 допускает повтор. Прочие отказы
   Postal и unknown/crash/restart после claim завершаются без повтора.
   Проверка прежнего условия channel=email пропускает новые записи в
   pending и retry. Текущий worker доставляет после контрольного срока.
   Запись со старым каналом подавляется даже с полным снимком. При
   смене шаблона или канала после выборки проверяются взятие, подавление,
   ошибка чтения и сохранение результата транспорта.
6. Unit parser/render/privacy и профильные purchase/monitoring/notification/
   account-close/threshold регрессии. Новый kind узнаётся monitoring без
   unrecognized; одинаковые исходные hashes до/после, полные результаты/логи.
   После focused checks независимое code review/Converge, затем точные
   head/base GitHub gates. Container удалить штатно, журналы/хеши оставить
   внешне. Не складывать отдельные прогоны в выдуманную общую цифру.

Реальная получательская #7524, полные T068/T070, paid upgrade/method-required/
transient purge/FR107/O16 и выпуск/развёртывание/Dev отдельно.

### SSN8: проверка защиты исходной строки отмены в базе

Файл `apps/server/tests/integration/test_billing_operation_cancel_history.py`,
через `apps/server/scripts/run_local_postgres_tests.sh <файл> -q` (своя
disposable PostgreSQL17, настоящие app/maintenance LOGIN/NOBYPASSRLS и
штатный bootstrap, только синтетика). Доказывает: обе роли не могут DELETE и
менять id/workspace_id/kind/idempotency_key/request_snapshot/created_at строки
`storage_selection_cancel`, а state/provider_id/updated_at меняют; INSERT и
другие виды работают; нельзя присвоить чужой строке этот вид; триггер ENABLE
ALWAYS обходом `replica` не выключается, а роли не могут сменить режим;
bootstrap отклоняет выключенный/удалённый/подменённый триггер; откат и
повторный подъём миграции 0117 не меняют строки; единственная голова —
0117. Ручной шаг для оператора: после выкладки `\d+ billing_operations`
показывает триггер `billing_operations_storage_cancel_history` с режимом
Always.

### MRN: проверка письма «нужен способ оплаты»

Через `apps/server/scripts/run_local_postgres_tests.sh <файл> -q` (disposable
PostgreSQL17, синтетика, без реальной почты). Unit:
`apps/server/tests/unit/test_billing_notifications.py` и `test_renewal_charge.py`.
PostgreSQL: `test_billing_renewal_planner_postgres.py` (одно письмо после
commit; повтор planner, способ есть, незавершённая операция периода, продление
выключено, другая причина, откат — писем нет) и сквозной
`test_billing_notification_flow.py` (planner → commit → новая сессия →
настоящий обработчик с подставным транспортом: одна доставка плательщику,
текст и ссылка по контракту). Доставка учитывается монитором по состояниям (проверка в тесте). Получатель —
плательщик с подтверждённой почтой. Получение настоящего письма человеком (#7524) отдельно.

### MPN: проверка письма о просроченной очистке

Через `apps/server/scripts/run_local_postgres_tests.sh <файл> -q` (disposable
PostgreSQL17, синтетика). Unit: `tests/unit/test_billing_notifications.py`.
PostgreSQL: `tests/integration/test_billing_notification_flow.py` — просроченный
процесс (по сроку очистки и по жёсткому сроку) → одно письмо владельцу после
commit и одна доставка подставным транспортом; отрицательные случаи: срок
моложе 15 минут или старше 7 дней, очищено, не последняя попытка, архивный,
удалённая встреча или встреча в удалении, неактивный владелец, повтор цикла;
более 50 кандидатов за несколько циклов; сбой проверки письма не отменяет
очистку. Получение настоящего письма человеком (#7524) отдельно.

## FUN: проверка просрочки рассмотрения

```sh
apps/server/scripts/run_local_postgres_tests.sh --focused \
  apps/server/tests/integration/test_billing_fair_use_operator.py \
  -q -p no:cacheprovider -k "overdue or non_urgent or urgent"
PYTHONPATH=apps/server/src apps/server/.venv/bin/python -m pytest \
  apps/server/tests/unit/test_billing_notifications.py -q -p no:cacheprovider
```
Реальное письмо человеку (#7524) и работа оператора в срок проверяются отдельно.
