# Parity matrix: macOS → Windows

Это контракт смысла, а не требование повторить Swift/AppKit implementation.
Windows может использовать WinUI 3/Win32 conventions, но пользовательское
состояние, privacy boundary, custody и server-owned cabinet должны иметь тот же
смысл.

## Как проверять новые функции на обеих платформах

Эта памятка применяет существующие FR-002, FR-006, SC-002 и SC-009 к работе
над одной функцией в macOS и Windows. Полные условия проверки установленных
приложений и выпуска остаются в [quickstart](quickstart.md).

1. В задаче Spec Kit описать один путь пользователя: исходное состояние,
   действие, ожидаемый результат, ошибку и способ вернуться к работе.
   Для общего кабинета указать один маршрут и шаблон. Если нужен нативный
   шаг, перечислить команды обеих оболочек и объяснить различия, которые
   требуются системой. Общие действия доступны на обеих платформах;
   команды, относящиеся только к одной ОС, видны только в ней.
2. Разрабатывать общий кабинет один раз. Изменения нативных оболочек вести
   параллельно по тому же сценарию и контракту. Если одна платформа
   опережает другую, в задаче явно указать, какая часть ещё открыта.
3. Пройти тот же путь на `/Applications/GRAF Dev.app` и на установленном
   Windows MSIX. Для общего интерфейса использовать одну версию кабинета,
   одинаковые тестовые данные, тему и сравнимый размер окна. Проверить
   мышь и клавиатуру; для изменённого интерфейса — доступность из SC-009.
   Пройти также все затронутые обязательные сценарии SC-002. Нативное
   действие проверить в ОС, которая его выполняет. При изменении моста
   на обеих платформах проверить, что запрос с неверным источником,
   маршрутом, одноразовым ключом страницы или данными не вызывает
   нативного действия.
4. В отчёте указывать SHA исходников, версию общего кабинета, версию
   приложения на каждой платформе, а для MSIX — также SHA-256 пакета.
   Результаты сборки, изолированного теста и установленного приложения
   записывать отдельно. Если сценарий не проверен, указывать, на какой
   платформе и какое подтверждение осталось получить.
5. Для изменений общего кабинета или настольных оболочек сопоставлять
   проверки GitHub `macos-pr` и `windows-pr` по одному PR и одной паре
   head/base. Нужен результат самих тестов: зелёный статус после правки
   описания PR может означать, что Swift не запускался. В таком случае
   найти предыдущий полный прогон на той же паре. SHA базы в отчёте
   сверять с текущей целевой веткой, даже если список изменённых файлов
   совпадает. [Пример проверки пары](windows-pr-verification.md#проверка-пары-macos-и-windows).
   `windows-pr` остаётся диагностическим; ручные сценарии из пункта 3
   и условия слияния действуют отдельно.

Пример записи для общего меню: «Вид» → подменю открывается вправо, если
хватает места; клавиатурой можно открыть подменю, сменить тему и вернуться
к пункту «Вид». К записи приложить результаты macOS и Windows, отметив
сборку и версию кабинета. Отдельная проверка в обычном браузере полезна
для общего шаблона, но не подтверждает поведение двух оболочек.

[Пример прогона общего кабинета на двух движках](validation-2026-11-09-shared-cabinet.md):
список встреч, карточка, воспроизведение, восстановление после удаления
и адресная ссылка. Результаты браузеров отделены от приёмки оболочек.

Для общих настроек используйте существующую матрицу на локальном стенде
`tests.fixtures.settings_visual_ui_harness`. В `apps/server`, указав
адрес этого стенда в `SETTINGS_PREVIEW_URL`, выполните обе команды:

```sh
BROWSER=chromium node tests/browser/settings-consistency.test.cjs
BROWSER=webkit node tests/browser/settings-consistency.test.cjs
```

Обе команды используют настоящие шаблоны и стили, искусственные данные
и установленный Playwright с соответствующим движком. В отчёте указывать
два результата отдельно.

## Соответствие сценариев

| Область macOS | Source of truth | Windows owner | Обязательный смысл | Допустимое отличие |
|---|---|---|---|---|
| Manual Record/Pause/Resume/Stop | `apps/macos/RecApp/Sources/Capture/CaptureSessionController.swift`, `CaptureControlViewCore.swift` | `RecApp/Capture/WindowsCaptureSessionController.*` | One active session, explicit transitions, idempotent Stop, privacy Pause | Windows controls/tray placement |
| Native indicator | `CaptureStatusItem.swift` and Feature 197 surface | `RecApp/Shell/RecordingIndicator.*` | Visible active/degraded/paused state and one-action Stop outside web | Windows notification/tray conventions |
| Permission onboarding | `DesktopPermissionOnboardingView.swift`, `RecordingPrerequisiteGate.swift` | `RecApp/Permissions/*` + `RecApp/AppMain.cpp` | Separate microphone/system-audio/storage/runtime reasons and recovery | Windows Privacy Settings destination |
| System audio + microphone | `SystemAudioCaptureService.swift`, `MicrophoneCaptureService.swift` | `RecApp/Audio/*` | Native capture, separate sources, timestamped batches, no raw fallback | WASAPI shared render loopback replaces ScreenCaptureKit |
| AEC3/timeline | `RecordingEchoProcessor.swift`, `RecordingAudioTimeline.swift`, Feature 177 | `Native/GrafAEC3/*`, `RecApp/Audio/RecordingAudioTimeline.*` | Reference before mic, exact 10 ms frames, one alignment owner, trusted prefix | WASAPI/QPC clock mapping replaces Core Audio/PTS sources |
| Local package | `V5LocalRecordingWriter.swift`, `LocalRecordingManifestService.swift`, `LocalRecordingStore.swift` | `RecApp/Recording/*`, `RecApp/Storage/*` | v5-compatible manifest, ASR WAV, playback M4A, integrity before queue | User-scoped `%LOCALAPPDATA%\GRAF` and Windows ACL/atomic rename |
| Upload custody | `apps/macos/RecApp/Sources/Upload/DesktopUploadQueueService.swift`, `apps/macos/RecApp/Sources/Upload/DesktopUploadClient.swift`, Feature 193/194 | `RecApp/Upload/*` | `desktop-upload-queue.v2`, server truth, accepted ranges, retry/reconcile | Windows scheduler/power hooks |
| Cabinet routes | `apps/macos/RecApp/Sources/Cabinet/DesktopCabinetRoutePolicy.swift`, `apps/macos/RecApp/Sources/Cabinet/EmbeddedCabinetWebView.swift` | `RecApp/Web/*`, `CabinetWindow.*` | Same server origin/routes, exact allowlist, no duplicate meeting UI | WebView2 runtime and Windows navigation handoff |
| Profile menu / Close GRAF | macOS `EmbeddedCabinetQuitBridge` and shared embedded cabinet profile menu | server-owned embedded template + `WebView2Host.*` | Same profile actions and one explicit shell-close action; quit remains native and route-bound | WinUI window close lifecycle instead of `NSApp.terminate` |
| Native/web bridge | `apps/macos/RecApp/Sources/Cabinet/DesktopCabinetSessionBridge.swift`, upload/capture bridge contracts | `RecApp/Web/WebViewBridge.*` | Versioned bounded JSON, exact origin, session nonce, no generic host object | WebView2 web-message API instead of WKWebView bridge |
| Auth/review/deletion | server cabinet route and existing desktop API contracts | WebView cabinet + native custody | Server owns business truth; native owns local purge evidence | Windows runtime/offline state outside page |
| Automatic recording | `MeetingDetection*`, Constitution 7 | `RecApp/MeetingDetection/*` | Local Always/Ask/Never per target, default Ask, 8-second countdown, explicit-only Remember, same Stop; no legal-policy/participant-consent start gate | Windows executable identity/publisher proof |
| Diagnostics | `DiagnosticRedactor.swift`, `RecordingEvidenceService.swift` | `RecApp/Diagnostics/*` | Metadata-only, bounded reason/counters, no raw/content/private paths | Windows endpoint fingerprint class |
| Native settings | `MeetingDetectionSettingsView.swift`, app lifecycle settings window | `RecApp/AppMain.cpp` | Prompt preference, permission recovery and account-settings handoff remain discoverable | WinUI settings window and `ms-settings:` links |
| Tray / minimized capture | `CaptureStatusItem.swift`, capture indicator | `RecApp/Shell/WindowsTray.*` + native strip/CompactOverlay | Active capture keeps a visible status and one-action Stop outside the cabinet | Windows tray may be hidden in overflow; a separate native indicator is required |
| Packaging/update | macOS installer/release gates | `Installer/*`, scripts | Signed package, dependency/runtime check, rollback/preservation evidence | MSIX/App Installer; no macOS notarization semantics |

## Route/state acceptance mapping

| Cabinet surface | Windows acceptance | Native state that must survive navigation failure |
|---|---|---|
| `/desktop/meetings` | Same meetings list and Russian copy as browser/macOS | capture state, indicator, local custody |
| `/desktop/meetings/{id}` | Same detail/review and playback contract | local package/upload truth |
| `/desktop/settings/...` | Same server settings; native-only permissions/settings opened through bounded intent | permission/readiness state |
| Auth recovery | Same server-mediated login/recovery flow | local queue and pending package |
| Share/deletion-report | Same server lifecycle truth | local purge acknowledgement and safe status |

## Evidence rule

Parity is claimed only when the matrix has a route/state/copy/accessibility
evidence entry for every in-scope macOS action. A native Windows screenshot or
synthetic test cannot prove server route parity by itself; browser/WebView route
comparison and native ownership evidence are separate gates.

## Проверка после master от 2026-09-06

Подробные результаты: [validation-2026-09-06.md](validation-2026-09-06.md).
Ни одна строка исходной матрицы не закрывается только по наличию кода.

| Область | Текущий факт | Остаётся |
|---|---|---|
| Кабинет / WinUI | Release x64 сборка от 2026-09-06 запущена в Parallels. Подтверждены вход, раскрытие/сворачивание панели, нативные настройки, их прокрутка и переход в аккаунт. После устранения пересоздания списка внутри обработчика выбора микрофона шесть UIA-переключений прошли без завершения процесса, выбор пережил перезапуск; исходный default восстановлен | Все остальные страницы, клавиатура/диктор, отказы сохранения, другие размеры и оборудование. Эти проверки не подтверждают приватность очереди или полный UI-паритет |
| WebView lifecycle | Native MSBuild и portable/native contract tests проходят; исправлены same-document source, downloads/dialogs, bounded OAuth continuation и account routes | Реальные цепочки OAuth, сбой браузерного процесса, экспорт и пользовательские диалоги |
| Захват / пакет | Worker fault завершает сохранение; verified prefix не становится нормальным upload; настоящий Windows AAC/decoder test PASS | WASAPI с реальным оборудованием, AEC/route/sleep/device fault и качество звука |
| Локальный список | Подключён существующий server-owned список и bounded native open/send/delete; метаданные проверяются вне потока UI | Проверка показанных строк и действий в авторизованном кабинете |
| Локальное удаление | Windows IFileOperation synthetic proof PASS; занятый/сетевой файл не удаляется; подтверждение native | Нажатия/отмена/смена состояния в настоящем UI |
| Очередь / аккаунт | [Контракт §7](contracts/windows-desktop-contract.md#7-local-custody-and-upload) прошёл независимый review требований. Реализован путь `/desktop/settings/spaces` → `/api/v1/auth/me` с одним снимком сессии, строгими типами/лимитами и отменой; portable/native тесты PASS. Сервер не менялся | Реальная проверка в кабинете: Record фиксирует владельца; Send требует совпадения; A→B/выход/запоздалые ответы/сбой сохранения не допускают чужую отправку. Неизвестный владелец назначается только после отдельного нативного подтверждения Send; известный неизменяем. T083 остаётся открыт |
| Автозапись | Отменённые правовые условия удалены. Индикатор подготавливается скрытым, готовность не зависит от главного окна. Слежение с starting, точная identity и пороги 2/15/600 секунд проверены синтетически. V2 сохраняет все три режима по ключу продукта при одобренном обновлении; точный EXE нельзя подменить общим ключом. Первая запись Teams ARM64 подтверждена native WinVerifyTrust; переносимые и Windows-тесты 20/20 | Остальные приложения/версии, настоящие положительные/отрицательные сценарии встреч в фоне. Подпись одного Teams и синтетические проверки не являются приёмкой автозаписи |
| Серверная очистка | Неиспользуемый постоянный `DesktopLocalPurgeService::purge(..., LocalPurgeProof)` и маркер `LocalRecordingPackage::registerLocalPurge` удалены; enum/маркер не были доказательством очистки. Исторический T040 не означает приёмку FR-022 | SAFE-BLOCKED в T083: достоверная авторизация конкретной установки, соответствие записи и фактическое доказательство до purge/ACK. Нативное удаление локальной копии через Корзину — отдельный сценарий |
| Пакет / выпуск | Выпуска не было | T070/T071, подпись, clean image, update, физический x64, полный release gate |

Здесь SAFE-BLOCKED означает незакрытое условие приёмки и запрет действия по
контракту, а не доказательство, что выполняемая сейчас версия уже реализовала
все проверки. Сборка, singleton-smoke и удаление неиспользуемого кода не
закрывают T083/T084 и не подтверждают защиту записи A при входе в B.

После удаления `CaptureHealthProjection.*` состояние и reason code поступают
из `WindowsCaptureSessionController` в `RecordingIndicator::publish`, затем
через `NativeCapture::indicator()` в нативный UI/tray `AppMain.cpp`.
Исторический T047 уточнён ссылками на этот рабочий путь; аппаратные ошибки,
доступность и полнота counters/bridge остаются предметом отдельной приёмки.

### Проверка 2026-09-07

Отправка: реализованы явный повтор после исчерпания, сетевое восстановление
проверки аккаунта, восстановление uploading после перезапуска, устойчивый
ключ замены истёкшей сессии и выбор следующей доступной записи. Независимый
анализ одобрен; portable/native CTest 20/20. Реальный authenticated upload
E2E не подтверждён.

Запись: после перехода worker на `GetNextPacketSize` и добавления bounded
dispatch queue настоящий сценарий `--run-unmuted` прошёл Record/Pause/Resume/
WebView reload/Stop до локального сохранения: `state=saved_local`,
`reason_code=none`, 960 обработанных и 960 записанных блоков. Повторный
сценарий с временным Mute микрофона также прошёл и восстановил состояние
микрофона. В обоих прогонах стартовый `DATA_DISCONTINUITY` был ограниченно
отброшен (`render=480`, `microphone=482` кадров), дальнейших clock fault не
зафиксировано.

Ограниченная очередь не позволяет WASAPI callback выполнять timeline/AEC3/writer;
переполнение и сбой worker завершают запись fail-closed. Stop дожидается уже
принятых пакетов. Проверки неизвестных флагов, timestamp error, ReleaseBuffer,
монотонности часов и повторного разрыва сохранены. Подробные metadata-only
результаты и актуальный SHA EXE находятся в
`validation-2026-09-06.md`.

Отдельный `--quiet` в Parallels ожидаемо завершился с
`endpoint_invalidated`, 0 блоков и 0 пакетов: одновременно не было пригодного
непрерывного системного источника и микрофона до startup deadline. Это не
принимается как успешный тихий старт и не заменяет отдельную проверку
отсутствующего render на реальном устройстве.

| Область | Актуальный статус | Остаётся |
|---|---|---|
| Manual Record/Pause/Resume/Stop | Проверено в реальном Windows-приложении через native UIA и внешний metadata-safe helper; `saved_local` | 60 минут, физический x64, качество/AEC, другие устройства |
| Native indicator и WebView reload | Индикатор виден; перезагрузка WebView не остановила нативную запись; Stop вернул idle | Полная матрица окон, клавиатура/диктор, разные размеры |
| Захват / пакет | bounded WASAPI dispatch, локальная финализация и `reason_code=none` подтверждены | SC-003 и аппаратная матрица |
| Локальный список / очередь | Контрактные и локальные проверки PASS | Настоящая серверная отправка и auth A→B/выход |
| WebView / кабинет | Сборка, запуск, навигация и панель подтверждены | Все страницы, OAuth, экспорт и диалоги |
| Автозапись | Синтетические правила и проверенный Teams identity сохранены | Настоящие фоновые встречи, остальные приложения и версии |
| Пакет / выпуск | Release x64 EXE собран, SHA зафиксирован | Подписанный MSIX, clean-image install/update/rollback, физический x64 |

T084 и техническая часть T085 закрыты соответствующим evidence. T063, T070,
T071, authenticated upload, SC-003 и внешний выпуск остаются открытыми.

### Проверка 2026-09-17 — сверка upload/auth/моста с master (T083)

База: рабочее дерево ветки на коммите `4b25d6cd2`. Эталон — master.
Корневая причина большинства расхождений одна: master-коммит `977310d1a`
«[F262] Согласовать удаление локальных и серверных записей (#6911)» изменил и
схему очереди, и мост удаления, и добавил серверные API жизненного цикла.
Windows-порт этого среза не содержит.

Сверка выполнена чтением исходников обеих платформ и серверных маршрутов;
Windows-тесты при этом не запускались, а `deleteSelection` в живом кабинете не
проверялся. Это анализ кода, а не приёмка.

#### Совпадает

| Объект | Основание |
| --- | --- |
| `local_recording_id` = каталог, `local_media_revision_id` = `<каталог>--initial` | `DesktopHttpTransport.cpp:615,661`; `DesktopUploadClient.swift:1155-1156` |
| Ключ идемпотентности сессии `desktop-upload:upload-session:<каталог>:<сессия>` | `DesktopApiClient.cpp:169-177`; `DesktopUploadClient.swift:1037-1039` |
| Тело `POST .../upload-sessions`, `PUT` частей с offset/sha, `POST .../finalize` | `DesktopHttpTransport.cpp:731-733`; `ingest/finalize.py:506` |
| Заголовки идентичности `X-Device-Id`/`X-Workspace-Id` | обе платформы в проде полагаются на привязку из сессии (`auth/dependencies.py:513-529`) |
| `X-Auth-Session` как основной путь | `AppMain.cpp:377,559` |
| Команды моста `request_app_quit` и `local_recording` | `WebViewBridge.cpp:173`; эффект совпадает с macOS, форма различается по FR-006 |
| Проверка устройства/владельца при отправке | `DesktopHttpTransport.cpp` `ownerBlockReason`; тесты `DesktopUploadRecoveryTests.cpp:61-68` |

#### Расходится

| Объект | Windows | macOS (master) | Риск |
| --- | --- | --- | --- |
| Удаление записей из кабинета | мост выставляется только вместе с исполнителем: выбор из кабинета разбирается воротами, сохраняется в реестре, отправляется проходом из трёх фаз и подтверждается странице по квитанциям | `GRAFRecordingDeletionBridgeVersion = 1`, `grafLocalRecording` | R1 закрыт 2026-09-18: разбор запроса, ворота, исполнитель и ответ. Исполнитель читает контекст уведомлений перед первой отправкой, поэтому старый сервер не получает ни одного изменения, а копия, о которой сервер не знает, удаляется локально без запроса |
| Страницы нативных настроек | оба обработчика отвечают кабинету тем же протоколом, что macOS; правила автозаписи читаются и пишутся через общее хранилище, страница уведомлений получает правду о платформе | `grafRecordingSettings`, `grafNotificationSettings` | R2 закрыт 2026-09-18: до этого обе страницы ждали ответ пятнадцать секунд и печатали «Не удалось загрузить настройки этого Mac» |
| `deleteSelection`, `deletionCompleted` | разбор `deleteSelection` с теми же правилами, что в macOS; ответ уходит странице из `finishDeletionSelection` и читается обратно из реестра | есть | R1 закрыт 2026-09-18: ответ собирается из фаз, записанных квитанциями, а не из отправленных запросов |
| Поля строки локальной записи | 15 полей: те же 13 плюс `localDeletionPending`, `deletionIsLocalOnly` | 16 полей: те же плюс `progressPercent` | R5 закрыт 2026-09-18 целиком: `progressPercent` считается так же, как в macOS — принятые сервером байты по дорожкам против веса дорожек локального пакета; неизмеримый прогресс не отправляется вовсе, а не показывается нулём. Время начала, префикс заголовка, длительность сессии и признак частичной записи выводятся из локального пакета. `deletionIsLocalOnly` повторяет правило исполнителя удаления (`hasServerIdentity`), поэтому диалог удаления обещает ровно то, что приложение сделает: «Эти записи ещё не отправлялись на сервер». `localDeletionPending` показывает строку как незавершённую очистку и не даёт нарисовать её записью, а прерванное удаление доводится до конца в обычном проходе восстановления — поэтому обещание «повторим автоматически» правда. `progressPercent` не передаётся: кабинет его не читает, в macOS процент стоит в тексте состояния |
| `meetingId` в строке | есть | есть, используется 53 раза | R5 закрыт 2026-09-17 |
| `GRAFLocalRecordings.update` — арность | 3 аргумента: строки, удаления в работе, признак скрытых записей | 3 аргумента | R5 закрыт 2026-09-18: панель «Удаления» и уведомление о скрытых записях появляются; `recoveryRequired` на Windows всегда `false`, потому что строки не скрываются, а показываются с причиной |
| Тело `POST /api/v1/meetings` | 10 полей; календарного контекста нет | 11 полей, включая `calendar_match_attempt_id` | R6 закрыт 2026-09-18: набор полей совпадает везде, кроме календаря, а интеграция с календарём исключена из объёма Feature 200 (`spec.md:296`) |
| Поля манифеста локального пакета | snake_case, сокращённый набор: `schema_version`, `canonical_mix_profile`, `source_kind`, `media_scribe_source_mode`, `capture_status`, `capture_reason_code`, `duration_ms`, время записи, `artifacts` | camelCase, 23 обязательных поля по `tests/macos/contract/local-recording-manifest.json` | Не блокирует: сервер тело манифеста не разбирает, только сверяет `sha256` дорожки `manifest` с объявленным (`ingest/finalize.py:505`) и проверяет роли дорожек и их параметры (`ingest/manifest.py:18`, `MIXED_RECORDING_V5_DESCRIPTOR_CONTRACT`). Пакет отправляется и принимается; расхождение проявится только у инструмента проверки контракта macOS. Отдельная задача — свести имена и состав полей |
| Определение финализации | `upload_session.status` и `meeting.status` (`ingested_pending_processing`, `degraded`) | то же | R3 закрыт 2026-09-17: потерянный ответ `finalize` больше не порождает вторую сессию для неизменяемой ревизии |
| Классификация конфликтов sync-state | `custody.retry_class`: `paused_until_user_action` → `needsAuth`, `paused_until_admin_action`/`not_retryable` → `blocked`, `terminal` → карантин | то же | R4 закрыт 2026-09-17: причина остановки видна владельцу, автоповторы не тратятся на то, что сервер уже назвал неретраибельным |
| Схема очереди | `desktop-upload-queue.v3`: 16 полей строки с отметкой времени, отметка времени документа, `deletion_operations` и `purge_acknowledgements` | `v3`, `updatedAt`, `deletionOperations` | R9 закрыт 2026-09-18 в части схемы: у каждой строки есть `updated_at_ms`, у документа — своя отметка, а запросы удаления живут в реестре и переживают перезапуск. Старые реестры `v2` по-прежнему читаются и обновляются при первой же записи: очередь хранит записи, которых больше нигде нет. Вместе с отпечатком сервера строка содержит 16 полей; конфликт и срок хранения остаются вне строки осознанно — см. следующую строку |
| Server truth, конфликт и срок хранения в реестре | отпечаток сервера сохраняется в строке (`media_revision_id`, `upload_session_id`, `server_status`, `processing_status`, `media_revision_status`); конфликт и срок хранения — нет | сохраняются целиком (`ServerTruthFingerprint`, `syncConflictState`, `RetentionDecision`) | R9 закрыт 2026-09-18 в части отпечатка: приложение больше не теряет при перезапуске то, что сервер сказал о строке. Конфликт и срок хранения переносятся иначе и остаются расхождением: конфликт приходит серверным классом повтора (`custody.retry_class`) и превращается в `blocked` или `needsAuth` с причиной, а локальные копии удаляются только по задаче сервера (`local-purge-tasks`), а не по сроку хранения. Семнадцать значений `syncConflictState` macOS в Windows не нужны: у порта своя, более узкая лестница состояний, и каждая достижимая причина названа |
| `GET /api/v1/auth/me` в пути отправки | один раз на сессию: оболочка подтверждает аккаунт и передаёт снимок в полёт | нет | R12 закрыт 2026-09-18: попытка больше не спрашивает сервер заново. Снимок не является полномочием сам по себе — он должен описывать настоящий аккаунт и совпадать с рабочим пространством, с которым едет, а смена токена сессии стирает его до начала любой отправки |
| Состояние удаления в кабинете | передаются строки, удаления в работе и признак скрытых записей: `GRAFLocalRecordings.update(rows, operations, recoveryRequired)`, фазы теми же именами, причины ожидания в словаре страницы | то же | R5 закрыт 2026-09-18: до этого кабинет получал только строки, поэтому панель «Удаления» и уведомление о скрытых записях не появлялись никогда. `recoveryRequired` на Windows всегда `false`: macOS скрывает строки с недоступным жизненным циклом, Windows показывает строку с её причиной |
| Серверные API жизненного цикла и purge | ворота протокола с живым вызывающим, область запроса, чтение жизненного цикла, задачи очистки: адресация, разбор, подтверждение и выполнение | `deletion-requests`, `local-purge-tasks`, `recordings/lifecycle`, `notification-context` | R8 закрыт 2026-09-18 целиком: `notification-context`, `recordings/lifecycle`, `deletion-requests` для обеих целей и `local-purge-tasks` (создание, список, подтверждение) собраны из точного контракта сервера, локальные отказы не доходят до сети. Задача сопоставляется со строками очереди только по встрече, которую вернул сервер, локальные копии удаляются тем же безопасным путём, что и подтверждённые пользователем, а подтверждается только доказанное: непроверяемый тип задачи отвечает `local_purge_unverified` и не трогает файлы. Доказанное удаление записывается в реестр до отправки ответа, потому что строка уходит вместе с копией и ответить второй раз из неё нельзя. `ack_url` из ответа не используется как адрес — путь всегда строится из проверенного идентификатора задачи (сознательно строже macOS) |
| `Retry-After` | читается на 429: пауза не даёт начать попытку раньше срока и не расходует лимит | читается (`DesktopUploadClient.swift:1454`, только 429, секунды или HTTP-дата, по умолчанию 60 с) | R10 закрыт 2026-09-18 в части `Retry-After`: сервер GRAF всегда присылает секунды, поэтому форма HTTP-даты не разбирается и даёт те же 60 с. Пауза живёт в памяти планировщика |
| `X-GRAF-Auth-Expires-At` | читается и ставится на cookie кабинета | читается (`DesktopCabinetSessionBridge.swift:178`) | R10 закрыт 2026-09-18: транспорт читает заголовок только из цифр, срок доходит до потока владельца и переписывает `__Host-twobrain_rec_owner_session` через `WebView2Host::extendAuthCookieExpiry`. Переписывание отклоняется, если токена нет, значение cookie уже другое или срок в прошлом — три отказа macOS `renewalExpiry`/`renewalCookies`. Срок нигде не хранится: его хранит cookie, как и в macOS. Проверено на живом сервере не было — нет входа в аккаунт |
| `X-Graf-Expected-Actor`/`Expected-Workspace` | отправляются для scoped-операций удаления; без обоих заголовков запрос не уходит | отправляются для scoped-операций | R8 закрыт 2026-09-18: идентификаторы проверяются до сериализации, а запрос без полной области не отправляется вовсе |
| `/desktop/deletions`, `/desktop/notifications`, `/notifications` | разрешены как точные маршруты | разрешены | R7 закрыт 2026-09-18: колокольчик уведомлений и страница удалений были мёртвыми ссылками. Дочерние пути остаются закрытыми |
| `/api/v1/notifications/{id}/read` | отклоняется как навигация | разрешено | Осознанно уже: кабинет обращается к этому адресу через `fetch` (`cabinet.js:8988`), а `fetch` не становится переходом документа, поэтому политика маршрутов его не видит. Расширять список до изменяющего состояние GET не нужно |
| Ссылка поддержки `mailto:` | отклоняется | открывается, если адрес прошёл проверку | R7 закрыт 2026-09-18 в узком виде: разрешён один адрес без темы, копий и вложений. macOS допускает ещё одну тему письма; шаблоны кабинета её не задают |
| `/desktop/settings/meeting-detection` | нативное окно с отменой навигации | страница кабинета | Расхождение осознанное и остаётся (R2, 2026-09-18): сервер такой страницы не отдаёт — в `cabinet/web_routes/settings.py` есть `/desktop/settings/recording`, `/notifications`, `/summaries`, `/workspace`, `/account`, но не `meeting-detection`. macOS разрешает адрес как документ кабинета и получил бы ответ об отсутствующей странице; в Windows для определения встреч есть работающая нативная страница, и показывать вместо неё пустующую было бы шагом назад |
| Тема оформления | окно следует теме кабинета: страница объявляет `data-theme` (`app_appearance`), принимаются ровно `light`, `dark`, `system`; у оболочки две палитры — тёмная и светлая — по значениям кабинета и macOS `DesktopDesignTokens` | обработчик `grafAppAppearance` выставляет `NSApplication.appearance`, цвета токенов динамические | R11 закрыт 2026-09-18: окно читает `data-theme` у страницы после рукопожатия (объявление приходит только с одноразовым значением и на старте опаздывает), задаёт `prefers-color-scheme` кабинета явно, а собственные кисти оболочки берёт из набора в двух темах. Проверено снимками в светлой и тёмной системных темах |
| Повторная сессия при истечении — ключ | новый | прежний; оба варианта сервер принимает | Расхождение допустимое: ключ идемпотентности выводится из цели и аккаунта, поэтому повтор после истечения сессии создаёт новую операцию только у Windows. Сервер принимает оба варианта, и ни один не приводит к двойному удалению: удаление подтверждается квитанцией, а не отправкой |

#### Порядок исправлений

1. **R3 и R9** — читать `meeting.status` и хранить server truth в реестре. Без
   этого Windows не отличает уже принятую запись от новой и создаёт лишнюю
   сессию, получая `409 media_revision_immutable` и восемь бесполезных повторов.
   R3 закрыт 2026-09-17, часть R9 (идентификатор встречи в реестре) закрыта
   вместе с R5.
2. **R4** — различать классы конфликтов вместо общего авто-повтора. Закрыт
   2026-09-17: очередь действует по `custody.retry_class`.
3. **R5** — передавать `meetingId` и остальные поля строки; это следствие R3/R9.
   Закрыт 2026-09-17 в части идентификатора встречи: он сохраняется в реестре,
   принимается один раз и передаётся кабинету, поэтому серверная строка замещает
   локальную. 2026-09-18 закрыта часть, выводимая из локального пакета: строка
   получает время начала, префикс заголовка, длительность сессии и признак
   частичной записи, поэтому кабинет показывает «Запись 18.09.2026, 14:05» вместо
   «На этом компьютере» и умеет сообщать «Сохранено X из Y». Остальные поля
   требуют R8 и R9.
4. **R8** — серверные вызовы жизненного цикла удаления; только после них имеет
   смысл R1. Закрыт 2026-09-18 в части ворот, области и чтения:
   `notification-context` читается до любой мутации — иначе клиент не отличит
   старый сервер, который игнорирует заголовки ожидаемого аккаунта, от нового, а
   нечитаемая квитанция пришла бы уже после удаления. Запросы `deletion-requests`
   для локальной записи и встречи и `recordings/lifecycle` собираются из точного
   контракта сервера: одна проверенная часть пути, литерал подтверждения,
   `extra="forbid"`. Непригодная область или пустая сессия не доходят до сети.
   Дополнено 2026-09-18: контракт задач очистки закрыт — адресация по встрече и
   по задаче, разбор одной задачи и списка со всеми типами и состояниями,
   подтверждение с кодом доказательства из словаря клиента. `ack_url` из ответа
   не используется как адрес: путь строится из проверенного идентификатора
   задачи. Остался поток целиком: сопоставить задачу со строками очереди, удалить
   локальные копии, подтвердить доказанное. R1 закрыт, поэтому такой поток стал
   возможен: сервер создаёт задачи очистки после пользовательского удаления.
   Дополнено 2026-09-18: R8 закрыт целиком — у потока появился вызывающий,
   поэтому `local-purge-tasks`, `purge_local_buffers`, `purge_acknowledgements`,
   `local_artifacts_deleted` и `local_purge_unverified` есть в установленном
   приложении. Задача сопоставляется со строками только по встрече от сервера,
   удаляются лишь те копии, которые сервер уже считает своими, а доказанное
   удаление записывается в реестр раньше ответа.
5. **R1** — мост удаления. Закрыт 2026-09-18 целиком: версия моста выставляется
   странице только вместе с исполнителем, потому что до появления настоящей
   серверной операции это было бы фиктивным подтверждением удаления, которое из
   Windows-порта уже удаляли. Исполнитель ведёт проход в три фазы (сохранить выбор
   на потоке владельца — отправить рабочим потоком без доступа к реестру —
   записать ответы на потоке владельца), читает контекст уведомлений до первой
   отправки и подтверждает странице только то, что названо квитанциями. Осталось
   непроверенным живым сценарием нажатие «Удалить» в кабинете под настоящей
   сессией аккаунта: сквозного входа в кабинет на стенде пока нет (то же
   ограничение записано для T082).
6. **R6** — тело `POST /api/v1/meetings`. Закрыт 2026-09-18: писатель пакета
   сохраняет время начала и окончания записи и смещение часового пояса, читатель
   пакета их проверяет, а транспорт отправляет `title`, `title_source`,
   `started_at`, `ended_at` и `recording_display_timezone_offset_minutes` в тех же
   условиях, что и macOS. Заголовок строится из местного времени начала записи
   (`Meeting - ГГГГ-ММ-ДД ЧЧ:ММ`), источник — `generic`, как у общего заголовка
   macOS. `calendar_match_attempt_id` не отправляется, потому что интеграция с
   календарём исключена из объёма Feature 200; macOS тоже не отправляет это поле,
   когда попытки сопоставления не было.
7. **R2, R10, R11, R12** — по убыванию пользы.
   `Retry-After` закрыт 2026-09-18: 429 больше не превращается в немедленный
   повтор, который расходовал попытки и зря беспокоил сервер. `X-GRAF-Auth-Expires-At`
   закрыт тогда же: срок сессии ставится на cookie кабинета, а место в реестре
   очереди не понадобилось — macOS тоже хранит этот срок только в cookie.
   R12 закрыт 2026-09-18: подтверждение аккаунта больше не повторяется на каждую
   попытку отправки. Оболочка подтверждает аккаунт для текущей сессии и передаёт
   этот снимок в полёт, а транспорт использует его вместо нового `/auth/me`.
   Проверка владельца перед отправкой сохранена, порядок «сначала пространство,
   потом `/auth/me`» остаётся для первой проверки.
   R7 закрыт 2026-09-18, кроме строки ниже: страницы уведомлений и удалений
   открываются, ссылка поддержки ведёт в почтовую программу. Осталось поведение
   `/desktop/settings/meeting-detection`: Windows отменяет переход и показывает
   нативное окно, macOS оставляет страницу кабинета. Решено 2026-09-18 вместе с
   R2: сервер эту страницу не отдаёт, поэтому у Windows остаётся своя работающая
   нативная страница определения встреч; расхождение записано строкой выше.

#### Тестовые пробелы

Пробелы, записанные здесь 2026-09-17, закрыты вместе с исправлениями. Покрытие на
2026-09-18:

| Область | Проверка |
| --- | --- |
| `deleteSelection`, версия моста | `RecordingDeletionBridgeTests.cpp` — 6 проверок, включая объявление `GRAFRecordingDeletionBridgeVersion = 1` только вместе с исполнителем |
| Квитанции, типы и состояния удаления | `DesktopDeletionProtocolTests.cpp` — 13 проверок |
| Реестр удалений, задачи очистки, строки кабинета | `DesktopDeletionLedgerTests.cpp` — 27 проверок |
| Мосты настроек | `NativeSettingsBridgeTests.cpp` — 9 проверок |
| `GRAFLocalRecordings.update(rows, operations, recoveryRequired)` | `DesktopDeletionLedgerTests.cpp`: фазы, причины ожидания и цель передаются странице |
| `X-GRAF-Auth-Expires-At` | `DesktopUploadRecoveryTests.cpp::testSessionDeadlineHeader` (разбор строки) и `WebView2HostLifecycleTests.cpp` (правило переписывания cookie) |
| Server truth в реестре | `DesktopUploadQueueV2Tests.cpp`: круг «запись → перезапуск → чтение» и отказ записывать непригодное значение |
| Очередь, повторы, пауза `Retry-After`, классы конфликтов | `DesktopUploadRecoveryTests.cpp` — 13 проверок |

Остаётся одна неточность фикстуры: в `testSyncDecoder` есть строка
`metadata_mismatch`, а сервер выдаёт `server_expected_metadata_mismatch`.
Проверка ожидает блокировку для любого неизвестного конфликта, поэтому на
результат это не влияет, но имя в фикстуре не совпадает с серверным словарём.

### Доступ к микрофону и причины отказа (2026-09-18, раунд 25)

| Область | macOS | Windows | Состояние |
| --- | --- | --- | --- |
| Экран разрешений | `DesktopPermissionOnboardingView`: «Чтобы вас было слышно», шаги микрофона и системного звука, «Открыть настройки», «Проверить еще раз», «Позже» | Панель «Запись»: неактивная «Начать запись», строка «Разрешите доступ к микрофону в настройках Windows», кнопка «Разрешить микрофон» и диалог «Разрешите запись звука» с «Открыть настройки», «Повторить проверку», «Позже» | Паритет по смыслу; проверено живьём 2026-09-18 |
| Определение запрета | `AVCaptureDevice.authorizationStatus` | Согласие читается по имени семейства пакетов в `ConsentStore\microphone`, затем `NonPackaged` | Закрыто 2026-09-18: раньше читался только `NonPackaged`, поэтому запрет не замечался |
| Текст отказа | Причина называется прямо | У каждой причины свой текст и следующий шаг (`RecordingOutcomeText`) | Закрыто 2026-09-18: раньше любая неудача сводилась к «проверьте устройство и свободное место» |
| Меню значка в области уведомлений | Нативное меню macOS в оформлении приложения | Пункты меню рисуются приложением кистями `ShellPalette`; тема приходит из того же решения, что и у окон | Закрыто 2026-09-18: раньше меню использовало системные цвета |
| Значок окна | Знак GRAF из ресурсов приложения | Знак GRAF из `Installer/Assets/Graf.ico` через `AppWindow::SetIcon`; ставится всем окнам общим вызовом `applyWindowIcon` | Закрыто 2026-09-18: раньше в заголовке был системный значок-заглушка, а окна настроек, автозаписи и полосы записи оставались без знака |
| Отказ одного источника | `markDegraded(source:)` помечает сессию ограниченной для любого источника; `degradedSourceRecovery` называет отказавший | Отказ любого источника переводит сессию в `degraded`, второй источник продолжает писать, причина едет в `CaptureFinalization::degradedReason` и называет источник (`microphoneEndpointUnavailable` или `renderEndpointUnavailable`) | Закрыто 2026-09-18: паритет по обоим источникам; запись обрывается только когда писать нечем |

### Живые проверки раунда 42 (2026-09-19)

Проверялось на установленном из MSIX приложении в машине «Windows 11», а не на
модульных заглушках.

| Область | Что смотрели | Результат |
| --- | --- | --- |
| Мост оформления кабинета (T091) | `%LOCALAPPDATA%\Packages\com.graf.desktop_jqvfym1syd7bp\LocalState\bridge.log` и `appearance.log` | Кабинет прислал настройку, оболочка её приняла: `accepted app_appearance` / `appearance system`, затем `received #F5F6F8 announced=system dark=0`. Светлая тема доходит до нативных окон тем же путём, что и раньше |
| Сохранение сессии и аккаунта (T088) | Приложение переустановлено из нового пакета и запущено заново | Кабинет открылся со встречами аккаунта без повторного входа: сессия и выбранный аккаунт пережили и перезапуск, и переустановку пакета |
| Инварианты удаления (T087) | `%LOCALAPPDATA%\GRAF\recordings`: файл очереди `desktop-upload-queue.v2` против каталогов записей | 12 записей в очереди и 12 каталогов, ровно один к одному; **осиротевших каталогов 0**; у каждой записи каталог на месте; реестр удалений (`deletion_operations`, `purge_acknowledgements`) присутствует и пуст; у всех записей `attempts=0` — наружу не ушло ничего |
| Причины остановки записи | Поля `status` и `safe_reason` в очереди | `status=5` с `capture_interrupted` у девяти записей и `status=4` без причины у двух — причина сохраняется рядом с записью, а не теряется |
| Промежуточные файлы пакета | `.canonical-mix.f32.tmp` внутри каталогов записей | Это штатный файл пакета (`Recording/V5LocalRecordingWriter.cpp`, `Recording/LocalRecordingPackage.cpp`), а не мусор: прерванная запись сохраняется вместе с ним |
| Три режима автозаписи (T082) | Окно настроек, список «Для всех приложений» | Живые варианты «Всегда», «Спрашивать», «Никогда»; ниже отдельные строки «Microsoft Teams» и «Yandex Telemost» со значением «Спрашивать» |
| Пользовательское время (T090) | Строки кабинета | Время записи показывается в местном времени машины (`19.09.2026, 01:03`), а не в времени сервера |

Что **не** проверено живьём и остаётся границей:

- само удаление записи из кабинета до конца, то есть путь «строка кабинета →
  задача очистки → локальное хранилище»: реестр удалений пуст, потому что ни
  одна запись ещё не удалялась; в этом раунде дойти до кнопки удаления в
  кабинете не удалось;
- выключение уведомлений (T089): переключатель в интерфейсе машины не найден,
  проверено только модульными тестами;
- живое срабатывание автозаписи (T082): в комнате был один участник, потока
  воспроизведения не возникло — подробности в `validation-2026-09-17.md`,
  раздел раунда 41.

### Мёртвая ветка моста (2026-09-19, раунд 43)

| Область | macOS | Windows до правки | Состояние |
| --- | --- | --- | --- |
| Команды страниц кабинета | Оболочка принимает `native_settings` и удаление записи; страницы настроек и удаление работают | Конверт пропускал только `request_app_quit`, `local_recording` и `app_appearance`; `native_settings` и `delete_selection` отбрасывались с `validation-rejected` | Исправлено: обе команды разрешены, разбор полей остался строгим в обработчиках; журнал моста показывает `accepted native_settings` |
| Страница настроек уведомлений | Показывает предпочтения и разрешение системы | Показывала «Не удалось загрузить настройки этого Мака» вместо ответа | Исправлено: страница показывает правду платформы («Windows: напоминания о встречах в приложении не поддерживаются»), переключатели неактивны |
| Текст страницы уведомлений | «На этом Mac», кнопка «Настройки macOS» | Тот же маковский текст на Windows | Открыто: копия серверной страницы общая с macOS, правка затронет обе платформы — нужно решение владельца |
| Удаление записи из кабинета | Работает через мост | Команда не доходила до приложения | Команда проходит; полный путь «строка → задача очистки → локальное хранилище» живьём не пройден |

## Итог паритета (2026-09-19)

Сводка по задачам, которые определяют паритет Windows-приложения с macOS. Под
каждой строкой — не обещание, а то, чем состояние подтверждено.

| Задача | Состояние | Чем подтверждено |
| --- | --- | --- |
| T070 Установка, обновление, откат | закрыта | живые сценарии в машине: `INSTALL_OK`, обновление поверх, отказ при занятых ресурсах `0x80073D02`, отказ понижения `0x80073D06`, удаление и откат |
| T080, T081 Автозапись и её пороги | закрыта | портируемая полоса и проверки автозаписи; живьём видны три режима и строки приложений |
| T086 Порог короткой записи | закрыта | живьём: остановка через четыре секунды пакета не оставила, как и требует правило F6796 |
| T063 Полный quickstart и ворота | открыта по одному пункту | `quickstart-run-2026-09-19.md`: разделы 2, 3, 5, 6, 8, 9 пройдены; `ci_local_result=pass mode=fast` на замороженном дереве. Открыт единственный пункт — аппаратные доказательства Windows x64 |
| T071 Физический x64 | отложена владельцем | решение владельца: гейт до появления физического компьютера x64 |
| T082 Живое срабатывание автозаписи | **закрыта** | положительный случай получен живьём: развёрнутое окно Телемоста с обоими потоками → уведомление с обратным отсчётом → автоматическое начало записи → пакет `0ABCBDA5…` на диске (`duration_ms=6430`) |
| T083 Сверка upload/auth/моста с master | открыта по живому входу | матрица расхождений и двенадцать исправлений записаны в разделе «Проверка 2026-09-17»; кабинет под входом открывается, сессия переживает переустановку |
| T087 Жизненный цикл удаления | открыта по локальному пути | отчёт об удалении в кабинете открывается (`active purge complete`, `purged` / `purge requested`); команда удаления проходит проверку моста (раунд 43). Не пройден путь до локального хранилища: новую запись в машине создать нельзя, а записи владельца не трогались |
| T088 Сессия и данные | открыта по живому входу | кабинет под входом открылся после переустановки пакета и перезапуска без повторного входа |
| T089 Управление уведомлениями | открыта | страница отвечает правдой платформы («Windows: напоминания о встречах в приложении не поддерживаются»), кнопка системных настроек скрыта, слова приведены к платформе; подтверждение глазами на живой машине осталось открытым |
| T090 Оформление и темы | открыта по живой проверке | три темы живьём вместе с нативной панелью и заголовком окна; «Системная» следует теме машины |
| T091 Мост настроек и загрузки | открыта по живой проверке | найдена и исправлена мёртвая ветка моста (`native_settings`, `delete_selection` отбрасывались); журнал пишет `accepted native_settings`; подтверждён путь восстановления WebView2 без перезапуска приложения |

### Что исправлено за эти круги и почему это важно

| Дефект | Суть | Где живёт исправление |
| --- | --- | --- |
| Мёртвая ветка моста | `native_settings` и `delete_selection` не были разрешены в конверте, поэтому страницы настроек кабинета не работали, а удаление не доходило до приложения | `WebViewBridge.cpp`, проверки в `WebViewBridgeEnvelopeTests.cpp` |
| Windows назывался «Маком» | общая страница настроек говорила «На этом Mac» и предлагала «Настройки macOS» | `NativeSettingsBridge.cpp` (правка в оболочке, сервер и macOS не тронуты) |
| Телемост не распознавался | в каталоге не было записи для Яндекс Телемоста | `VerifiedTargetRegistry.cpp`, проверки политики |

### Границы, которые нельзя закрыть в этой машине

- физический x64 с двумя реальными источниками звука (T071, отложено владельцем);
- в машине остаётся 13 пакетов прежних проверок, среди них случайная запись владельца; удалять их без ответа владельца нельзя.
- захват системного звука в текущем состоянии виртуальной машины: приложение
  честно отвечает «Не удалось сохранить запись. Системный звук недоступен»;
- буквальный прогон на образе Windows без среды разработки.

Ни одна из этих границ не является заявлением о готовности к выпуску: публикация
и развёртывание не выполнялись и не заявлялись.

### Итог раунда 54 (2026-09-19)

- **T089 закрыт.** Правка маковских слов на странице настроек подтверждена живьём
  после **чистой** установки: «На этом компьютере», кнопки «Настройки macOS» нет.
- Причина прежних неудач: пакет нёс старый двоичный файл — промежуточная папка
  упаковки не обновлялась, а охранник свежести сравнивал время MSIX со временем
  приложения, а не содержимое пакета. Исправлено; чистая установка записана как
  обязательный шаг проверки Windows-сборки.
- Замороженная ревизия `0b49b86e2dfa`: `ci_local_result=pass mode=fast`,
  `next_gate=full_before_release`.

## Текущий пакетный и тестовый срез (2026-09-20)

Этот раздел дополняет предыдущие раунды и не переписывает их исторические
статусы. Текущая ревизия — ветка `codex/200-windows-followup` на базе
`f83a9c9414393492b6e9e83cfd8f9cf16f1e26f3`.

| Область паритета | Текущее состояние Windows | Доказательство и граница |
| --- | --- | --- |
| Нативный аудиоконтур | bounded WASAPI dispatch, typed EOS, единая финализация и fail-closed ошибки worker | Windows CMake/CTest **30/30**, synthetic audio **4/4**, custody faults **4/4 + 3/3**; физический x64 не доказан |
| WebView2 и кабинет | контрактная граница маршрутов/моста и offline native recording проходят | `validate-webview-boundary.ps1 -Contract` **7/7**; полный вход, восстановление Runtime и все пользовательские страницы остаются отдельными проверками |
| Локальная запись v5 | сборка, custody faults и writer-повторы проходят | `V5LocalRecordingWriterTests` **10/10**; нет 60-минутной реальной записи и аппаратной оценки AEC |
| MSIX | x64-пакет собран, подписан сертификатом `CN=GRAF`, содержимое и запуск проверены | последний пакет раунда 55: `GrafWindows.Package_0.1.0.0_x64.msix`, SHA-256 `CE0D64C8E9F248763594639036173C9DE85056C97C99001A17E38FC0C9D29F42`; ранее проверенный пакет `023023f7…` относится к предыдущему срезу и текущим не является. Это developer-проверка в ARM64 VM, не внешний релиз |
| Установка/обновление | установка раунда 55 поверх dev-пакета завершилась успешно и запустила свежий `GRAF` из `WindowsApps` | `INSTALL_EXIT=0`, `Status: Ok`, `Responding=True`, SHA-256 установленного `GrafWindowsApp.exe` совпал с файлом внутри MSIX (`ACD34D90…`); clean-image и rollback без среды разработки не закрыты |
| Сервер, macOS и выпуск | не изменялись в текущем кодовом diff; публикация не выполнялась | внешняя отправка, production/deploy, PR-гейты и `release-full` остаются отдельными воротами |

Уточнение по T089: отметка «закрыта» соответствует текущему `[X]` в
`tasks.md` для Windows-варианта. На Windows у приложения нет местных
напоминаний о встречах, поэтому принятый паритет — честный режим «только
просмотр», отсутствие маковской кнопки системных настроек и отсутствие
ложного обещания переключателя. Это не заявление о поддержке локальных
уведомлений Windows и не перенос маковского переключателя туда, где системного
разрешения нет.

Итог: Windows-пакетный контур и переносимая проверка текущего кода усилены,
но полная идентичность и готовность для внешних клиентов по-прежнему не
заявляются до закрытия аппаратных, живых пользовательских и release-гейтов.

## Текущая обязательная матрица после master 2026-09-26

База macOS/server: `f5cca687a06dc57ad6ccbef840a0be897eaa6336`.
Следующие строки дополняют исходную матрицу состояний и заменяют историческое
признание «только просмотр» эквивалентом напоминаний. «Открыто» означает отсутствие
приёмки, даже если отдельная часть кода уже есть. Допустимые платформенные отличия
— рамка окна, системные permissions, tray вместо menu bar, а не потеря действий.

| Сценарий macOS / обязательный результат Windows | Состояние и задачи |
| --- | --- |
| Сборка с реальным AEC3; Record доступен при корректных prerequisites | Открыто T101; старая успешная сборка могла не включать backend |
| Record/Pause/Resume/Stop, SILENT, отказ источника, закрытие timeline/finalizer | Открыто T094–T096/T071; строгий текущий audio contract §5 |
| Вход: неверный код, лимит попыток, ошибка отправки; сохранение формы и retry | Открыто T103 |
| Истёкший вход на billing/detail: возврат туда же, без повторной оплаты | Открыто T103 |
| Billing checkout/continue: provider, bank redirect, iframe, popup, возврат | Открыто T102. [Возврат в общий кабинет проверен в двух движках](validation-2026-11-09-shared-cabinet.md#возврат-после-оплаты-на-сведённом-дереве-с-f140); окно оплаты и передача управления в установленных приложениях ещё не приняты. |
| Payment timeout/failure/logout: сброс исключения, отсутствие native authority | Открыто T102 |
| Напоминание: сохранённые настройки, скрытие названий, смещение 0/1/5 минут | Открыто T104; нельзя объявлять заменой read-only интерфейс |
| Карточка календаря: Join/Record/Stop/Open, повторная проверка события/аккаунта | Открыто T104; не создаёт вторую запись |
| Отмена/перенос события, offline, logout, повтор, test preview | Открыто T104; preview 6 секунд, событие не поглощается |
| Короткая запись: одна закрываемая карточка справа сверху 20 секунд | Открыто T105; без захвата фокуса |
| Начальный/recovery sign-in с attribution или unknown, protocol activation | Открыто T106; bounded90 дней, без зависимости входа от аналитики |
| Обычный v5 single_wav_v1 upload, retry/offline/restart/auth | Код совместим F275; живой путь открыт T083/T088 |
| Постоянный server rejection: сохранение причины, запрет Send/requeue | Открыто T107, playback/delete сохраняются |
| Выбор удаления, подтверждение, отмена, purge, отчёт/ошибка/restart | Открыто T087; запрос не равен очистке |
| Меню Вид,1080×620, узкое окно, три темы, tray restore | Живая приёмка T097; T098–T100 не заменяют свежий пакет |
| Настройки уведомлений Windows | T097 проверяет отсутствие мёртвых кнопок; T104 возвращает test только с рабочей реализацией |
| Keyboard-only, screen reader,200%DPI,High Contrast,Reduce Motion | Открыто T063/T071/T104/T105; native карточка не закрывает Stop |
| x64 installer/update/rollback, clean image,60min,AEC hardware matrix | Открыто T063/T071; ARM64 эмуляция не эквивалент физическому x64 |

### Дополнение обязательной матрицы 2026-09-27

Все строки открыты до доказанной приёмки одинаковых сценариев двух платформ;
новые задачи не заменяют прежние аппаратные и сквозные проверки.

| Общий сценарий / обязательный результат Windows | Задача и различие ОС |
| --- | --- |
| Крестик скрывает окно с рабочим треем, та же запись продолжается; явный Quit финализирует; без трея окно остаётся | T108; tray вместо menu bar, не остановка записи |
| Системные подписи соответствуют ОС; пользовательские названия/текст/поля дословно сохранены, включая HTMX и старый Mac | T109; один общий кабинет, только адресные подписи |
| Фоновое предложение/индикатор не отбирают фокус; Stop и карточка доступны клавиатурой | T110/T097; штатный неактивирующий показ Windows |
| Start и Settings из трея с теми же проверками готовности; Settings открывает общий account маршрут | T111; пункты не доступны в неверном состоянии |
| Единая собственная карточка F277: offsets, звук/quiet, context/restart/sleep/wake, дедупликация; без раннего/системного дубля | T104/T105; эталон уточнён пользователем 28 сентября, процесс завершён — показа нет |
| Компактные пять вариантов, история≤50 без содержания, первый щелчок, keyboard/экранный диктор, приоритет prompt, hover информационных | T104/T105/T110; F277 51bcff6b, текущая Windows реализация ещё не принята |
| Общие notification settings v2: quiet, миграция значений, отказv1 и отсутствие системных разрешений | T104 после T109; общие ресурсы обновляются для обеих платформ, не отдельный Windows UI |
| Обновление: current/available/required/unknown/error, известный источник, явная установка, сохранность/отмена | T112; App Installer вместо Sparkle, неподтверждённый канал не считается готовым |

Проверка на физическом Windows x64 пока недоступна: пользователь располагает
только Parallels на Mac (27 сентября). Это ограничение среды, не исключение
из SC и не основание закрыть T063/T071.

## Свежая установленная development сборка — 2026-10-01, раунд128

GRAF0.1.0.12/x64 собран и установлен поверх0.1.0.11 в Parallels ARM64 без
uninstall/принудительного завершения; StatusOk. Исправление round125 ReleaseBuffer
при отказе памяти теперь есть в установленном payload. Windows CTest32/32,
sanitizer CaptureFault1/1, signed static smoke и точный installed AEC3 verifier
(AppUserModelID, exit73) прошли. Development сертификат прежний CN=GRAF,
truststore не менялся; публичный выпуск/clean-image/hardware не доказаны.
MSIX SHA256 `aaa7e812605d470e6400c73f9708e25ea8c411161bbe41a5525434534c5669a1`;
installed/payload EXE SHA256
`7c4193727f2653832da23e10641c3abe2686293d802ad5dd0edddac9ffff9994`.
Подробности source digest/проверок — validation-2026-10-01.md, раунд128.
GRAF оставлен закрытым; новая пользовательская запись/UI не проверялись из-за
блокировки Mac. T097, clock_drift и полная готовность T101 остаются открытыми.
Изменения master после текущей базы ещё не интегрированы; установленный пакет
не выдаётся за автоматически соответствующий всему новому master/Mac.

## Проверка нового master — 2026-10-01, раунд129

Целевой SHA `df3a91a01fc8e741a7ebe355ad098353c290770c` ещё не интегрирован.
Независимая сверка обнаружила новые расхождения поверх frozen F277:
T104/T105 — свежий calendar join-target/выбор установленного приложения,
bounded native intent, opening/retry карточки, transient calendar failure и
проверка неглобальных IP; T102 — четыре точных новых billing routes.
Исполнимый synthetic source check воспроизвёл deny четырёх маршрутов и допуск
локальных IPv6 адресов. Notification v2 contract37/37 прошёл. Это разбор причин
неполного паритета, не исправления и не установленная приёмка; детали и hashes
в validation-2026-10-01.md, раунд129. Общие ресурсы остаются едиными, второй
Windows кабинет не создаётся; T097 и остальные открытые задачи не закрывались.

## Владение календарным подключением — 2026-10-02

Общий native Join кабинета/меню/карточек, fresh join-target, Windows launcher,
browser recovery, current-operation fence и host policy теперь принадлежат
T119. Историческая привязка round129 к T104/T105 не покрывала кабинетный bridge;
T104/T105 сохраняют настройки/показ/сроки уведомлений и интегрируют общий opener,
не создают второй. Нормативны US2 и bridge §10; FR-002/005/006, SC-002/006/009.
Разрешение существующего события не новая интеграция календарного провайдера
и не calendar_match_attempt_id записи. Дизайн уточнён, implementation/live
Windows/Mac parity ещё OPEN. Текущий пакет0.1.0.12 этого изменения не содержит.

## Актуальная сверка и T104 — 2026-10-21

Read-only эталон master `c4dc6d470446f03acfbafb1d3d80d780f8159314`;
вливание в dirty Windows ветку не выполнялось. Четыре billing routes и native
notification settings v2 уже присутствуют в текущих исходниках Windows.
Ранние исторические строки об их отсутствии не описывают этот срез.

Подтверждённое отличие F277: temporary calendar failure закрывал обычную
видимую карточку. Исправлен current source T104: только текущая карточка до
исходного wall/steady срока, без второго звука/старой следующей встречи;
definitive/auth/context/quiet/capture остаются terminal. Native5 Debug6/6,
source216 `ce0eefe6314465e25c1e620358bc08047ff843f2768887e7252f5ee3b4e2d83d`;
focused Mac5/5, SOURCE review C0/H0/M0. Не installed/UI acceptance: T104 открыт.
Полный portable48 имеет2 отказа ожиданий manual-send/ownership; общего PASS нет.
Подробности — validation-2026-10-02.md, раздел 2026-10-21 T104.

Следующие подтверждённые границы: T120 непрочитанный native WASAPI prefix
Pause→Resume, T112 approved-release provisioning updater и T071 verified-target
hardware coverage. Это не наблюдённая утечка или разрешение расширять trust list.
Установленная версия, внешняя подпись, physical x64 и полный паритет не приняты.

### 2026-10-21 — повторная проверка полного portable набора

Старые ожидания назначения и отправки исправлены только в двух тестах по
принятому T116 contract: неизвестная/legacy owner pair не получает claim;
подтверждение prepared signed-out row и свежая проверка callback обязательны.
Short wiring проверяет retirement/adoption до physical discard и настоящий
keepablePackage guard. Итоговый portable CTest48/48 PASS; native Debug2/2 PASS,
включая10 actual native popup cases без timeout. Source216
`e84da3307ed78e4bd651f51aba5ba56147ae39daf7efa4d00cdfb59ccd2b334a`.
Это заменяет прежний итог46/48, но не installed/hardware acceptance или полную
T116. T120 native unread prefix остаётся OPEN; не доказана реальная утечка.

### 2026-10-21 — новый T120 unread RED после снимка48/48

Новый default CaptureFaultStateTests case воспроизводит ненулевой старый mic
после публичных Pause/Resume при первом чтении source packets после Resume.
Host и Windows Debug дали ожидаемый named RED после system/PTS/AEC/EOS/finalizer
guards; три прежних native async/fifo/prefetch controls проходят. Source216
`e13853cc5a3a374cd671413418558e2fdc5e328d141272c31e1529190ac286bb`.
Это synthetic consumer failure, не чтение микрофона/COM FIFO и не установленная
утечка. Предыдущий48/48 — исторический снимок до добавления этой регрессии;
текущий полный набор не GREEN. Production boundary/fix T120 ещё не приняты.

T120 partial-prefix prerequisite: input-only scalar и zero-before-resample
проходят full AudioNormalizerTests на host/Windows Debug (160 сочетаний и16
invalid/sticky случаев). System и свежий suffix сохранены. Source216
`63fae10e816fc005403783f243b7448a5cbae9ead16b9d9261125247768bbb0e`.
Текущий full portable47/48: единственный отказ — явный unread RED; три прежних
native controls проходят. Native frontier пока не подключён: общий T120 OPEN.

### 2026-10-21 — T120 same-stream Resume: synthetic unread GREEN

Worker/controller теперь согласуют logical native frame boundary до смены epoch,
между освобождёнными пакетами. Старые unread frames подавляются до resampling;
частичный пакет сохраняет свежий suffix. Exact S_OK/QPC/frequency/rate/overflow,
deadline/Stop/late ACK и прежние clock/PTS guards не ослаблены. CLOSE получает
receipt native measurement, не время UI ACK; защищённый OPEN остаётся обязательным.

Current source216 `45c9b7e02d3103260515f7161be45af4baa01b8300d559ea666e935951b6438c`:
portable48/48 PASS, Windows Debug build0 и7/7 serial groups PASS, включая полный
CaptureFaultStateTests. Unread/full/partial/delayed-ACK samples проходят после
EOS/finalizer;13 clock refusals/retry и Stop/late result/throwing handler покрыты.
Предыдущие47/48 и unread RED — исторические снимки, не текущий итог.

Это synthetic acquisition/clock/checkpoint proof, не actual COM capture или
durable/UI acceptance установленного MSIX. Actual native clock callback собран,
но в этих tests заменён источником metadata. T116/T120, physical x64/60min,
accessibility/install и полный визуальный/функциональный паритет остаются OPEN.
Подробности и exact hashes — validation-2026-10-02.md, T120 same-stream Resume.

Окончательный snapshot после удаления избыточного поля/условия: source216
`59ad0f4787682aa19fb7b30b5aa6297ad5b17dc6302b49a46fe8d1b29a34569c`.
Повторно portable48/48 и Windows Debug7/7, включая full controller; actual PE
hashes сверены в guest. NativeProtectedPrivacyFlow и actual COM clock ещё нужны:
старый generatedProducer не обслуживает новый mailbox. Не whole-app PASS.

Уточнение2026-10-21: existing NativeProtectedPrivacyFlow теперь отдельно
проверен actual RED→GREEN. После test-only opt-in настоящих consumePacket/
Resume mailbox прошли public Pause/Resume/Pause/Stop, два durable закрытых
сегмента, cold semantic/hash/AAC/30000ms и exact resources. Source216
`d995b9cfb313fd651d22c7c61b548cbefb148e787e82824bcfb12a8132a81e5b`;
production совпадает с native4. Не выдавать этот metadata consumer PASS
за fresh microphone после Resume: все3000 blocks в нём до Resume.
Unread/partial→fresh cold canonical proof, actual COM, installed/hardware/
accessibility/release остаются отдельными открытыми критериями T120/T116.

Уточнение2026-10-21, source216 `396766d44cf35e929a2abe91a2f345f347f2adef140490f93174053d010f5b2d`:
native sampler механически выделен в private Windows helper, общий для worker
и отдельной metadata-only диагностики. Windows Debug build/link и две pure
checks прошли без COM/device; portable48/48 и protected privacy metadata flow
повторно GREEN. Это подготовка actual-clock proof, не его результат: живой
запуск не выполнялся из-за locked Mac. Пакет/сервер не обновлялись; прежние
границы cold fresh audio, installed/hardware и T120/T116 остаются открытыми.

На этом же source216 отдельно завершилась Windows Debug regression7/7,
включая full controller, postflight216/owned0/outer0. Настоящая clock-проба
пока не активировала устройство: повторная проверка desktop всё ещё locked.

### 2026-10-21 — T120 synthetic cold fresh-audio proof

Existing protected privacy flow усилен без нового CLI: genuine public
Pause/Resume между pre-recorded frame0 и двумя unread source packets, checked
B1200, partial prefix240 и fresh suffix240. После EOS/finalizer/cold reopen
проверены все1440000 mixed canonical samples, точные length/EOF и прежние
две CLOSED metadata/30s/hash/AAC/restart/resource gates. Debug build0/test0,
postflight216/owned0/outer0; source216
`0de1d3b969115c42c9dc30db1c1a10704b6850206a12fd9f5483fe09cc1445c2`.
В отличие от прежнего metadata-only smoke свежий generated mic теперь
действительно достигает cold canonical, а старый участок остаётся подавленным.
Это не actual COM, отдельные сериализованные дорожки/PTS, реальный AEC или
installed/hardware/full T120 acceptance. Сервер/пакет не обновлялись.

### 2026-10-21 — новый эталон master: F136, проверка соответствия открыта

Live git ls-remote подтвердил master
`ec0f636543d939f627e8c124f59340240503e246`, новее утреннего c4dc6d470.
Изменение Mac `0648784cf9a5365220e421d77c8eb51e3bea6907` (#7668) сохраняет
кабинет при обычной форме и различает безопасную GET-историю/границу сессии.
Автоматического merge/cherry-pick в dirty F200 не было. В текущем Windows
WebView2Host safeRecoveryUrl проверяет метод для восстановления, но native
back/forward делегируют CoreWebView2 напрямую; этого чтения недостаточно для
подтверждения соответствия новым сценариям Mac. Нужна отдельная трассировка
форм, отмены до commit и истории после смены сессии в существующих T088/T103/T097.
Ни равенство поведения, ни наблюдавшийся повтор POST этой записью не заявлены.

### 2026-10-21 — F136/T103: actual Windows history RED и проверка native entry API

На текущем Windows Runtime fresh fixture собрана из54 TU с /W4 /WX.
Обычная GET-история A/B/C/B/A/B/C и интерактивный login POST400 проходят;
host Back после GET-A/POST-B/GET-C приводит к unavailable. Этот отказ повторён
после исправления oracle: cancelled/failed completion больше не считается
committed document. Повторного POST сервер не наблюдал.
Отдельный diagnostic case умеет восстановить A/C по настоящим Chromium entry IDs,
включая одинаковый URL GET-A/POST-B; POST остаётся1, штатный bootstrap проходит.
В одном PE history4 итог4PASS/1FAIL, общий exit1 сохранён. Это пригодность API,
не исправленный host Back. Нужны precommit/session/gesture/stale-callback proof
и production implementation в T103/T088, затем installed T097. Нормативы,
master, сервер и установленное приложение не менялись; подробности —
validation-2026-10-02.md, раздел T103 от2026-10-21.

### 2026-10-22 — подтверждённые препятствия, не приёмка

Тест отменённого перехода воспроизвёл потерю действующего кабинета (T103).
В общий NavigationStarting добавлена защита от уже выставленного Cancel;
проверка исправления завершена: cancel-before-start PASS против прежнего RED.
Свежая native x64 fixture выполнила19 сценариев:18PASS/1FAIL, общий exit1.
Прежний Back после POST остаётся RED; диагностический выбор browser entry ID
не подменяет его приёмку. Actual guest PE hash MATCH, profile-owned processes0.
Один настоящий замер часов микрофона в Parallels отклонён: paired QPC на3.4615ms
старше интервала вызова. Устройство освобождено за180ms, PCM не читался;
повтора или ослабления приватности не было. Это не прохождение T120/Resume.
Подробности и SHA — validation-2026-10-02.md, разделы от2026-10-22.

### 2026-10-22 — настоящий Back при одинаковом адресе, focused 5/7

В существующие тесты добавлен actual-host same-URL случай: GET-A и POST-B
имеют один URL, но browser IDs5/6; GET-C имеет ID8. Все три документа приняты
до настоящего host Back. Возврат приводит к unavailable/status0/document0,
даже когда оба source URL совпадают с ожидаемым. Повторный POST не наблюдался.
Свежая fixture x64:5PASS/2FAIL из семи выбранных сценариев; второй FAIL —
прежний history-post. Обычная GET-история, оба diagnostic entry-ID controls,
login POST400 и исправленная ранняя отмена проходят. Общий exit1 сохранён,
actual guest PE MATCH/owned0; default20 целиком не запускался. Это test-first
воспроизведение пробела, не изменение production navigation или установленного
пакета. T103/T088/T097 остаются открытыми; source/PE/log SHA и подробный oracle
зафиксированы в validation-2026-10-02.md, отдельный focused5/7 раздел.

### 2026-10-22 — отмена истории и same-document, focused 8/10

Свежая native x64 fixture добавила три положительных доказательства: отмена
actual host Back, отмена script history.go(-2), replaceState/hash без потери
native authority. Проверены retained entry, настоящий dispatch со старым nonce
и следующий новый документ; POST не повторяется. Из десяти выбранных cases
восемь PASS, оба прежних Back-after-POST FAIL сохраняют общий exit1. Default23
целиком не запускался. Actual guest PE MATCH, exact-profile owned0; installed
пакет не обновлялся. Подробности/SHA — validation-2026-10-02.md, focused8/10.

Чтение merged Mac F136 уточнило oracle: safe fresh meetings-list fallback с
synthetic forward допускается вместо original browser entry. Поэтому прежний
original-ID case — diagnostic, не единственный критерий Mac parity. Его
фактический unavailable/document0 всё ещё неисправность, не разрешённый fallback.
Новый production owner не реализован; T103/T088/T097 остаются открытыми.

2026-10-22 stage9: fresh native build PASS; три controls (entry-same-url,
cancel-host, same-document) PASS, два конкурирующих traversal опыта
INCONCLUSIVE/nonzero. В одном конкурент не исполнился из исходной встречи,
в другом кабинет завершился unavailable; unsafe POST restore не установлен.
Source216/PE/owned0 квалифицированы отдельно; default23/installed/full T103
не приняты. Совпадение URL/final GET не выдано за безопасную корреляцию.
Следующий research-кандидат — conservative unsafe/unknown URL veto с полезной
native GET history и Mac fallback, ещё не production implementation.

2026-10-22, продолжение T103: same-URL candidate заменён ALL-entries GET guard
из-за переименования unsafe POST. Portable SafeHistory реализован в existing
route policy с positive BF/meeting-filter и negative POST/lifetime/bounds tests.
Обычная сборка, optimized и ASan/UBSan PASS; guard-mutant ожидаемо RED.
Это не WebView2Host integration и не native/installed PASS. Pre-code C0/H0
portable-only, source review/API reset/fallback/singleForward следуют отдельно.
T103/T088/T097 и общий паритет остаются открытыми.

2026-10-22 stage10/11: fresh native x64 build PASS; первый запуск остановился
на synthetic server readiness до fixture (0 cases), причина не установлена.
Build-less replay того же exact PE прошёл4/4, включая новый reset mechanism:
тот же singleton current ID/document после history reset, реальный bridge,
новая GET-история и actual selected Back/Forward с методом/ID/DOM/latch proof.
Обычный/optimized policy suite прошёл также MSVC x64. Fixture ALL-navigation
fence не принимает production безопасность: SafeHistory ещё не подключён к
host, T103/T088/T097 и установленный пакет/общий паритет не приняты.

2026-10-22 stage12: новые production tests-first дали native build PASS,
all-GET actual host BF PASS и meaningful quarantine Back RED на прежнем host
после подтверждённых A/POST-B/C. Неверное начало возврата не считается safe
fresh-list fallback. Overall1/2, exit1; exact PE/source216/owned0 проверены.
Default23 migration сохранит все IDs, но заменит несовместимые unsafe traversal
ожидания production-denial/fresh-fallback oracles по approved plan matrix.
Actual host и установленный пакет ещё не исправлены; полный паритет открыт.

2026-10-22 stage18: SafeHistory подключён к actual host. После диагностических
RED исправлены лишний GET при привязке аккаунта и отмена разрешённой GET-истории
из-за сохранённого browser request marker. Frozen MSVC/WebView2 suite27/27 PASS:
ordinary useful BF, fresh-list/reset/singleForward/useful new BF без POST replay,
production unsolicited denial, сохранение authority после cancel и два настоящих
held-continuation контроля. Source2164b8f57ba…/PE3946e721…/owned0/input/runtime
проверены; installed пакет не менялся. Это узкий native функциональный результат,
не общий паритет: fresh-list302login, остальные session/reset/metadata/race
группы, T103/T088/T097/UI/hardware/E2E/release остаются открытыми.

Дополнение2026-10-22 stage21: host385b/source216cc95af66/PE6db47cee —
BUILD PASS,28/28 native PASS на одной сборке. Исправлен настоящий same-ID
fresh-list302→login GET200: видимая редактируемая форма/authRequired без новых
native прав, counts2 1 0 1 0 0. Прежние27 не ослаблены и прошли заново;
postterminal source/input/runtime/owned0 сверены. Пакет не устанавливался,
это не визуальная T097/сквозная/hardware или полная session/reset приёмка.

Stage22 после этого: source2163f375914…/fixturePE5a1b775b…/тот же host385b,
29/29 native PASS. Настоящее изменение browser current entry во время
удержанного post-reset readback отзывает права; старый ответ их не возвращает,
а явный новый GET восстанавливает рабочий кабинет/bridge. Прежние28 сохранены.
Это один отрицательный класс группы7, не вся session/reset матрица; actual
postterminal216/input/runtime/owned0 проверены, установленный пакет не менялся.

2026-10-22, T103 stage24: устранено подтверждённое native-тестом зависание
загрузки при смене workspace во время reset истории. Unchanged RED→GREEN:
старый readback не возвращает authority, public reload восстанавливает GET/
ready/bridge с новым контекстом; initial200 остаётся1GET. Полный30/30 Windows
SDK fixture и48/48 portable PASS, actual app Release/x64 заново compile/link
с genuine AEC3. Это узкий reset-boundary, не early navigating/все session
перестановки и не приёмка установленного MSIX/кнопок/звука/T097/внешнего выпуска.

Сверка master9b639a4930a3c7d49bc30d30f00f98f9ac0b06ff (2026-10-22):
новая кнопка локального прослушивания в карточке встречи ещё не перенесена
в общий JS этой ветки. T083/T097 остаются открытыми; при интеграции сохранить
checking/unavailable и неизвестную длительность, использовать платформенный
текст, проверить Windows native open на странице detail. Уведомления v2/quiet
уже перенесены, но это не доказательство полного соответствия новому master.

T103 stage25/26: ранний workspace bind на незавершённом HTTP воспроизвёл
отдельное зависание. Host9308 завершает его немедленно и отклоняет поздний
redirect, но новый сценарий пока FAIL из-за неожиданного запроса к synthetic
server. Старые30/30 и свежие portable48/48 прошли; общий31/31 НЕ заявляется.
Terminal/recovery нового случая, network boundary и redirected downloads
остаются открытыми. Новый host ещё не собран в real app/MSIX и не установлен.

T103 stage27→28: невмешивающееся измерение подтвердило лишний same-origin
GET-login Document после workspace bind. Один guard в existing Document veto
закрыл именно эту передачу: unchanged newcase + old30 =31/31 Windows SDK PASS,
same-ID terminal14 и public reload/ready/B/bridge4 подтверждены, counts4 0 0 0 0 1.
Свежие portable48/48 и shared mixed-list browser test PASS; actual appBuild5
Release/x64 compiled/linked с genuine AEC3 на том же source2164e7dd….
Stage27 FAIL/поздний AV сохранён, clean failure teardown не принят. Новый EXE
НЕ установлен/не запущен; живые окна, redirected downloads, оставшаяся session
матрица, master integration, реальные capture/Resume и внешний выпуск открыты.

### 2026-10-22 — уточнение текущего состояния T083/T097 и T103

Запись выше о неперенесённом detail local playback относится к снимку до
исправления. Общий `cabinet.js` теперь показывает действие локального
прослушивания в карточке встречи через прежний native `local_recording/open`.
Подпись различает Mac и Windows; отзыв доступа/удаление убирает кнопку,
неизменное состояние сохраняет её узел и фокус. Регрессии общей страницы
прошли Chromium и WebKit, изолированный pytest wrapper — 7/7. Исходники,
ограничения и точные SHA записаны в `validation-2026-10-02.md`, разделе
«T083/T097: прослушивание локальной копии из страницы встречи».
Это не живая проверка Windows native playback, не deploy и не закрытие T083/T097.

T103: неверное meeting-only ограничение Back из списков исправлено. Тест
политики сначала воспроизвёл отказ, затем прошёл clang++ и Windows MSVC.
На исправленном production снимке `558e8055…` заново прошли прежние 31 native
сценарий. Затем добавлен opt-in ordinary-back: настоящий путь
list→settings→shared→Back(settings)→Forward(shared) восстановил прежние ID,
порядок и рабочий bridge. Focused5 на `ef4d5f4c…` прошёл новый и четыре прежних
сценария; production байты не менялись, изменены только три тестовых файла.
Это не full32 и не полная приёмка семи групп истории. Отдельный контроль
намеренного завершения fixture с ошибкой прошёл, но не объясняет Stage27 AV.
Полные source/receipt/log SHA и независимое C0/H0 — в том же validation.

Установленная development `.14` этими проверками не обновлялась и не
запускалась; экран/запись/устройства/доступность/внешний выпуск остаются
непринятыми. T103/T088/T097 и общий паритет не закрываются по этим результатам.

T119: восстановлена отсутствующая метка нативного календарного действия
в настоящем HTML общей страницы. RED до исправления; оба варианта страницы
прошли Chromium/WebKit с настоящим Windows JS shim, вместе с прежними
календарными проверками — 40/40. Это не Mac native, не HTTP fallback,
не server deploy и не живая приёмка resolver/launcher; T119 открыт.

Пакет `.15` собран на отдельном снимке `f13a9b28…`, подписан прежним
development-сертификатом и прошёл статические проверки состава/ресурсов.
Независимый обзор фактического архива и журналов: C0/H0. Установленная `.14`
не изменена. Общая календарная страница и новые тесты дорабатывались после
сборки; source SHA пакета не является их доказательством. Установка, живая
проверка окон и публичный выпуск по-прежнему не приняты.

T109: исправлена подпись пустого календаря, которая называла строку меню macOS
в Windows. Использован прежний `data-platform-copy`; исходный Mac-текст и
пользовательское содержимое сохранены. RED → GREEN на настоящем HTML и
production-фрагменте helper для Windows/Mac/отсутствующего признака платформы,
оба embedded и Chromium/WebKit; объединённый финальный прогон 40/40 за 6.55с.
Это не весь кабинет, не живая Mac/Windows приёмка и не deploy; T109 открыт.

### 2026-10-22 — полный браузерный прогон подписей, меню и настроек

Исправлена только устаревшая оснастка извлечения native bootstrap в
`platform-copy.test.cjs`: RED на C++-разделителе → 29/29 проверок в каждом
из Chromium/WebKit. Неизменённое меню профиля — 33/33 в каждом движке,
в том числе 1080×620 и подменю вправо. Неизменённая согласованность настроек —
224 сочетания страницы/темы/ширины плюс диалоги, подсказки и перенос при
увеличении — PASS только в Chromium. Подробные границы и SHA — в validation.

Стенд использует настоящие общие templates/assets и искусственные данные;
после проверок штатно остановлен. Production-код в этом раунде не менялся.
Это усиливает проверку общих страниц, но не доказывает UI установленного
Windows MSIX, живой Mac native, устройства или выпуск; T109/T097 открыты.
Отдельно 37/37 проверок notification v2/пяти настроек/настоящей очереди
autosave прошли в Node VM с искусственными native-ответами; это не показ
системного уведомления и не приёмка Windows presenter.

### 2026-10-22 — T103: история с двумя GET одного адреса

Новый opt-in native сценарий GET A→B→A→Back→Back→Forward→Forward прошёл в
настоящем WebView2Host с IDs `5,6,8,6,5,6,8`, GET7/POST0 и bridge7.
Focused6 вместе с пятью прежними сценариями — 6/6, route policy — PASS;
default23 и production код сохранены. Source216 `5ab92566…`, точные SHA и
границы записаны в validation. Это не полная матрица T103/истории и не живая
приёмка установленного MSIX. Установленная `.14` не менялась/не запускалась,
микрофон не включался. T103/T097 и общий паритет остаются открытыми.

### 2026-10-22 — T116: текущие защищённые native регрессии

На source216 `5ab92566…` существующие recovery/normal и degraded privacy history/
privacy flow/manual send прошли5/5 в MSVC Debug x64 за483.04с. Искусственный
звук, настоящие локальные шифрование/хранение; без устройств, реальной сети и
установленного GRAF. Полные журналы, точные SHA и независимая квалификация
C0/H0 — в validation. Это не полный T116, не T117 и не полная T118; все27
открытых задач сохранены. Production-код и тесты в этом срезе не менялись.

### 2026-10-22 — T087: подтверждение удаления по новому Mac

Master `4ab1fd49…`, Mac3758e61d/#7726: обязательная сетевая фаза `accepted`
уже проверяется общим Windows-декодером в прямом ответе и lifecycle fallback.
Существующий `DesktopDeletionProtocolTests` — PASS в Windows Debug x64,
без реальной сети/удаления. Правка продукта не понадобилась; полная T087
остаётся открытой. Точные SHA, цепочка вызовов и границы — в validation.

### 2026-10-22 — T116: настоящее неполное чтение

Существующий terminal-sticky тест расширен одним native short-read после
recovery BOTH: ReadFile успешно возвращает count−1, production отклоняет
недобор. Все14 случаев прошли Debug и Release x64; повторные действия того же
writer/package не меняют артефакты и очередь. Независимые source/runtime
проверки C0/H0, точные SHA — в validation. Это не правка продукта, не вся
матрица отказов T116 и не приёмка установленного GRAF; задачи остаются открыты.

### 2026-10-22 — T116: сохранение новой сессии загрузки

Настоящий generated scheduler success выявил потерю нового upload-session ID
при записи результата. Общий transport теперь переносит проверенный ID в
server truth до последующих выделений памяти и не наследует ranges истёкшей
сессии. Debug x641/1: durable result/adoption, точные IDs/bytes и authenticated
cold restart без повторной отправки. Source216 `5bc725d9…`, точные hashes/RED/
границы — в validation. Это не реальный сервер, installed UI или весь T116;
Release и прежние direct/503 регрессии учитываются отдельно.

Тот же scheduler success отдельно прошёл Release x64:1/1 за33.22с на том же
source216, без пропусков и оставшихся процессов. Это по-прежнему generated
fresh-create, не live/installed приёмка; старые регрессии учитываются отдельно.

Прежние direct protected upload и scheduler503 CLI отдельно прошли Debug.
Широкий ordinary recovery Debug превысил240с и не принят; его TIMEOUT сохранён.
После остановки отдельная проверка подтвердила source216/PE и отсутствие
оставшихся процессов. Детали и ограничения — в validation; весь T116 открыт.

Отдельный полный ordinary recovery Release затем прошёл за191.22с в прежнем
лимите240с: весь existing main, source216/PE/inputs неизменны, процессов0.
Узкий --atomic-result Debug также прошёл. Это не превращает полный Debug
TIMEOUT в PASS и не принимает устройства, настоящую сеть или установленный UI.

T116, 2026-10-22: добавлен прямой large-parts тест с genuine защищённой записью
52500 generated кадров. Требует actual media16800044, четыре полных4MiB+tail22828
и одно полное16MiB+tail22828, exact wire и idle memory; не queue/account-grant E2E.
Debug и Release source21658032e10… оба превысили240с без HTTP-маркеров. Append
завершился, последняя метка stage=finalize; возврат finalize отдельно не наблюдался,
точный участок timeout не установлен. Ни один размер части не принят. Время append против
finalize пока не разделено; отдельные steady_clock метки добавлены без ослабления
oracle/64MiB/deadline. Подтверждены terminal failure, source216 до/после и
owned_processes0; штатный native drain/idle после forced timeout не доказан.
Полная проверка больших частей, mid-read faults и весь T116 остаются открыты.
Отдельный Release-профиль source2161ef7d488… также TIMEOUT240.067с: writer_open122мс,
append_done149505мс, то есть149383мс на создание кадров; возврат finalize и HTTP
markers не наблюдались в оставшиеся примерно90.6с. Это локализация границ времени,
не доказательство причины и не PASS отправки; прежние два RED остаются прежними.
2026-10-26 квалифицирован отдельный сохранённый diagnostic source1ef7d488…:
existing Release CLI завершился за509979мс в общем пределе600с, genuine normal
finalize и actual полные4/16MiB+tail22828 прошли, idle memory достигнут.
Append150566мс, finalize242591мс. Это exact прямой synthetic transport oracle,
не CTest240 PASS: три TIMEOUT и вопрос производительности остаются открытыми.
Receipt прямо ctest_acceptance=false. Данный старый source не принимает новый
nativeRead cut, durable queue/account grant, установленный UI или весь T116.

2026-10-26, source21683247e68…: Debug explicit `--protected-upload` прошёл
за83124мс. Новый native mid-read cut: первая DATA-запись дочитана, вторая
однократно отклонена; manifest ACK сохранён, media/playback PUT и finalize0.
Прежние fault cases и worker-drained idle PASS, source/PE неизменны, процессов0.
Это прямой synthetic transport, не queue adoption, CTest, текущие большие
части, реальная сеть/микрофон или весь T116. Три прежних TIMEOUT не переоценены.
Последующий Release на том же source прошёл за45192мс (внешний82569мс):
те же четыре общих marker, неизменные216/source/PE, owned0. Debug-only allocation
case не требовался. Приёмка остаётся scoped CLI, не CTest или installed E2E.

T120, 2026-10-26: новый отдельный probe использует настоящие WASAPI-метаданные
и generated samples через production consume/mailbox, без чтения device PCM.
Сборка и pure режимы прошли. Один разрешённый запуск завершился RED до Resume:
второй packet отвергнут с worker_error7, callbacks0/clock_reads0; точный ClockFault
не сохранён. Оба buffers освобождены, Stop S_OK, cleanup390мс, source216/owned0.
Это не доказательство причины в VM и не отказ/приёмка самого handshake.
Повтора не было; controller/durable/real-audio/installed/hardware и T120 открыты.
Отдельный C67 с расширенными безопасными полями затем также RED:4/4 packet
release, callbacks3, clock_fault0, cleanup35мс. Resume serial1 получил один
stale sample, но не accepted/witness; точное условие отказа неизвестно.
Это не объясняет старый nS fault и не принимает handshake. Absolute positions
не экспортировались, guard/лимиты не ослаблены, штатная очистка/source216/owned0
подтверждены. Нового product fix или закрытия T120 этим опытом нет.
Отдельный опыт vedenw выявил B<releasedEnd на первом sample при остальных
наблюдаемых проверках true. Resume остаётся RED;4/4 release, Stop S_OK,
cleanup41мс, source216/owned0. Изменение порядка stale/B проверок пока только
предложено для clarify; production, требования и installed acceptance неизменны.
T097, 2026-10-26: браузерный тест меню расширен до41 сценария/движок:
открытые light/dark/system-light/system-dark,1080×620/375×620, выбор темы
клавиатурой, ожидаемая ошибка сохранения, геометрия и Escape/focus. Chromium41
и WebKit41 PASS; платформенные подписи дополнительно29+29 PASS. Это общий
HTML с искусственными данными, не установленный MSIX/сохранение/native theme.
T097 и паритет установленного приложения остаются открытыми.
T116, 2026-10-26: отдельный Release `--protected-storage-profile` на1000
искусственных кадрах прошёл с настоящим шифрованием/finalize и idle memory.
Фазы суммарно11653411мкс; четыре инструментированные файловые операции —
331617 вызовов/5251301мкс. Source216/PE/input неизменны, exit0/owned0.
Охват ограничен одним потоком/четырьмя API и включает накладные расходы замера;
это не CTest acceptance, не причина/исправление прежних больших TIMEOUT,
не SC-003 или installed acceptance. Product guard/limits не изменены, T116 открыт.
T116, 2026-10-26: добавлены5 граничных проверок ответа API пути, точной длины,
ACL short-circuit и сохраняемого отказа. Финальный Debug path CLI и полный
Release owner PASS, source216/PE/input/owned0 подтверждены. Эксперимент удаления
обнуления буфера не дал подтверждённого ускорения и отменён побайтно; сохранены
только тесты. Большие TIMEOUT/SC-003/T116/installed acceptance не закрыты.
T116, 2026-10-26: измерены четыре настоящих этапа finalize в отдельной
тестовой сборке, без счётчиков в обычном writer. Release CLI1000 искусственных
кадров PASS: finalize5882632мкс, AAC2772267мкс (47,13%), WAV578554мкс,
canonical seal239764мкс, inspection1250505мкс; остаток1041542мкс не распределён.
Selfcheck возврата/исключения/GetLastError,216source/input/PE/owned0 PASS;
обычный переносимый writer и три локальных теста PASS. Это измерение, не
подтверждённое ускорение или PASS больших TIMEOUT; T116/installed остаются открытыми.
T116, 2026-10-26: bounded AAC read-ahead32 сохраняет отдельные10ms MF samples,
guards/квоты/отмену. На искусственных данных4 границы порций и3 отказа PASS;
обычный Release ProtectedRecoveryPlaybackPartial дошёл до финального маркера,
PASS142,014с при прежних180/child60. Исходный test-first RED и первая ошибка
ожидания теста сохранены. Подтверждено уменьшение файловых обращений, не
устойчивое ускорение. Debug TIMEOUT, полная матрица/T116/installed не закрыты.
Затем5 recovery suites PASS, включая24/24 crash cuts, на том же рабочем коде.
Новая Windows-only CTest-регистрация отдельноPASS16,05с на source0fc0…3a34;
общий запуск4 suites превысил240с: tree/files завершены, native interrupted,
batch тогда не начался. Общий TIMEOUT сохранён, полная матрица не принята.
Native default затем отдельноPASS221,83с при прежних240с: все7 случаев,
idle/source216/PE/input/owned0; source0fc0…3a34. Это scoped PASS, не общий
прогон всех consumers или приёмка T116/установленного приложения.

T097/T103, 2026-10-26: свежая полная MSBuild Rebuild Release/x64 exit0 на
source2160fc0…3a34, включая AppMain. Первый wrapperFAIL выбрал вместе с GRAF
четыре vendor dependency MSIX; отказ сохранён. Отдельное проверенное продолжение
без rebuild подписало точный GRAF и прошло статическую проверку. Новый MSIX
SHA64d8bc11…1b2d, EXE1a79ab81…4e84 до/после подписи,216pre/post/owned0;
установленная.14 неизменна, install/launch/device отсутствуют. Это development
signature, не публичный выпуск/живой UI PASS. Public cabinet CSS/JS отличаются
от local, но загруженные конкретным WebView bytes ещё не установлены; MSIX
не обновляет серверные ресурсы. Startup может восстанавливать старую очередь,
поэтому UI на рабочем профиле не считается безопасно изолированной проверкой.
T097, миграцияT117 и общая приёмка остаются открытыми.

T116, 2026-10-26: удалена временная копия строки Windows path без изменения
проверок. Test-first Release RED4 allocations → адресный candidate PASS2 при
двух прежних compare/ACL;5 path boundary cases PASS. Debug два CLI semantic
PASS отдельно. Полный Release Owner превысил прежние240с — FAIL сохранён,
кандидат пока не принят полной регрессией. Добавлены только тестовые метки
режима/группы вне активного внедрения отказов; один диагностический прогон
с прежним сроком начат. Это не приёмка приложения/скорости/T116; пакет.15
собран до новой строки и не является доказательством текущего кода.
Ограниченная диагностика затем тоже FAIL: внешний300с до logical append,
а не успешная локализация группы; owned0, оба CLI PASS. Во время прогона
наблюдалась высокая нагрузка Mac, причинность не доказана. Пределы сохранены;
полный Owner и принятие новой production-строки остаются HOLD.
Отдельная финальная инспекция exit0 подтвердила source216/input/PE/owned0
после остановки; исходный FAIL receipt неизменен и не стал PASS.

T116, 2026-10-26: один отдельный Owner без сборки на том же PE/source216
снова FAIL по прежним240с, elapsed243843мс; pre/post216/PE/input/owned0.
Достигнуты4/3 входа/выхода функций и31/30 групп; последняя начатая
interior262144/throwingRead не доказывает причину. JUnit/PASS отсутствуют,
полная приёмка прежней path-оптимизации остаётся HOLD.

T109/T097, 2026-10-26: исправлен общий выбор стороны подменю — сначала справа,
затем слева, inline только если обе стороны не подходят. Настоящий RED
существующего контракта и браузера сохранён, затем static76 PASS,
profile43/43 Chromium/WebKit, platform29/29, settings224 Chromium и F27737
PASS. Добавлена реальная геометрия/клавиатура при CSS zoom1/2; SOURCE/Ponytail
C0/H0. Только отдельный синтетический loopback, без установленного GRAF,
рабочего сервера, аккаунта, устройств и системного DPI. Mac bridge v1 этой рабочей
копии отстаёт от уже существующего F277/v2 в master; безопасная интеграция
остаётся необходимой, Mac-файлы не исправлялись. T097/T109 не закрыты.

T116, 2026-10-27: исправлена недопустимая fake-модель повторного part0 для
разных диапазонов; добавлен genuine14000-frame/4480044-byte/default4MiB
partial-resume case с неизменными server IDs и проверкой no-resend.
NXK build PASS, прежний short scheduler success PASS43,91с на том же PE;
новый resume FAIL176,20с до первого HTTP. Отдельный failure-only diagnostic
на новом PE также FAIL151,41с: generation4/queue error0/flight done0/wire0,
локальное10-секундное ожидание, не общий CTest240 timeout. Подготовка ещё
не завершилась; точная операция и причина не локализованы. Source216/PE/input
до/после и owned0 подтверждены отдельно для обоих этапов. Прежняя fake-модель
не является interop evidence; aligned/unaligned resume и полный T116 не приняты.
Production/установленный GRAF/сервер/Mac не обновлялись, звук не читался.

T116, 2026-10-27, уточнение: actual phase observation отделило проверку
readers/hash от AAC и HTTP. На aWIZ source216/PE большая проверка ещё
выполняла openProtectedCustodyReaders на10-секундной границе; transport
не начат. Это не доказательство повреждения или нарушения SC-005:10с
унаследованы от тестового помощника, а не от продуктового требования.
Обычные Sha256Tests/NativeHashFailureTests без diagnostic macro2/2 PASS.
Согласован отдельный30-секундный resultHeld только для нового большого
partialResume fixture при неизменных общем240/300, остальных ожиданиях
и всех ACK/байтовых/cold-resume оракулах. Результат этого отдельного
запуска не переносится из прежнего short PASS; T116 остаётся открыт.
Размер hash buffer64KiB, сервер/Mac и установленное приложение неизменны.

T116, тот же день: отдельный aligned partialResume на yb1IZa завершился
PASS176,76с в прежнем CTest240с. Genuine14000 frames, accepted media4MiB,
503/retry generation5 → cold remaining suffix285740 → uploaded generation7,
13 точных запросов, authenticated restart без повторной отправки.
Source216d1c5ea73… / PE3bb5858e… / pre/post216 / owned0. Только функциональный
fake-wire путь с локальным30с ожиданием, не real-server E2E или доказательство
быстродействия. Старые FAIL сохранены; полный T116/SC-005 остаётся открытым.
Тот же PE отдельно прошёл короткий scheduler success36,99с,9 запросов,
generation5/cold authenticated no-resend при прежнем10с ожидании.

T116, 2026-10-27: неизменённая полная interior262144-функция Owner отдельно
прошла за46,452с:8/8 fault-групп со всеми порядковыми номерами, итоговый
возврат учтённой памяти, native exit0, pre/post216, samePE и owned0.
Это прямой native CLI на source2166df03a22…/PEea1c4e96…, не CTest и
не весь Owner. Default main и продукт неизменны; прежний полный240с FAIL
не закрыт. Установленное приложение/сервер/звук не затронуты.

T116, тот же день: полный исходный Owner main без аргументов на том же
PE/source216 отдельно PASS138,88с:7 сочетаний/56 групп и весь хвост,
финальные assertions памяти/ресурсов, path cases5 и allocations2 при
двух прежних compare/ACL, pre/post216/samePE/inputs/owned0. Один настоящий
CTest/JUnit без пропуска; новый заранее ограниченный диагностический
бюджет600/620/660 не является продуктовой нормой. Старые240/300 FAIL
сохранены; новый PASS не устанавливает причину прежних задержек или
устойчивое ускорение. Полный Owner-пробел текущей функциональной
регрессии закрыт; T116 целиком, поздняя смена auth при успешном result,
невыравненный resume и прочие installed/hardware/release gates открыты.

T116, 2026-10-27: добавлен и пройден отдельный поздний logout **после**
настоящего successful result commit4→5, **до** UI adoption. Native CTest
PASS33,84с; account/epoch отозваны, physical5 принята без возврата прав,
cold original-auth и9 wire без повторной отправки. На том же новом
PE62577227…/source216e5b623a7… обычный success отдельно PASS33,93с.
Все pre/post216/input/PE/owned0/JUnit проверки пройдены; CTest240 сохранён.
Это test-only покрытие существующей нормы, не A→B, не prepublish cancel,
не настоящий сервер/установленное приложение и не закрытие T116.

T116, 2026-10-27: настоящий серверный `accept_part` в изолированном unit-тесте
подтвердил контрпример: принятые65 536 байт под part0 сохранены, а новый
диапазон с повторно вычисленным номером0 отклонён409/range_conflict.
Новый тест и два прежних range-теста —3/3 PASS (`ozH0D3`, exit0,11 source
hashes before/after неизменны). Формула сопоставлена с исходниками C++/Swift,
но клиенты не исполнялись; HTTP/БД/MinIO заменены прямым вызовом и doubles.
Сохранность ACK доказана в этой области, успешный невыравненный resume — нет.
Общий протокол выбора ключа требует clarify до продуктовых изменений;
T116 и полная приёмка обеих платформ остаются открытыми.

T097/T109, 2026-10-27: свежий `NbnqfC` с текущим synthetic settings harness
и проверенными HTTP-served JS/CSS: menu43 + platform29 сценариев на каждом
из Chromium/WebKit PASS, оба test exit0,556 выбранных source hashes неизменны.
Подтверждены боковое меню при достаточной ширине, темы/клавиатура/границы,
платформенные служебные подписи и неизменность пользовательского текста/HTMX.
Это не server persistence/native bridge/MSIX/DPI/accessibility acceptance;
Mac locked, installed0.1.0.14/Ok проверен только read-only CLI, процесс не найден.
T097/T109 открыты, продуктовый код и установленный пакет не менялись.

T083, 2026-10-27: fresh fetch подтвердил master0a1bce3505cd1582ccda552ba4ac10b4c4258d26;
HEAD...master70/230, basef5cca687a06dc57ad6ccbef840a0be897eaa6336.
Среди115 dirty tracked-путей4 пересечения с upstream paths: rendering.py,
cabinet.js, mixed-meeting-list.test.cjs, playback-refresh.test.cjs; это не
перечень доказанных текстовых конфликтов и не учёт untracked/branch commits.
Merge/rebase/stash не выполнялись. Современный master содержит новые Mac/common
изменения; предыдущие synthetic PASS не принимают их интеграцию. Формула
Mac part number и серверное правило конфликта сохраняются и в этом master,
но runtime обеих платформ по нему не выполнялся. T083 остаётся открытой.

T083, тот же master audit: подтверждено отсутствие в Windows native-потока
«Связаться с поддержкой» → номер/pending_sync → «Проверить синхронизацию»,
имеющегося в Mac ActionStrip/Queue/EmbeddedCabinetWebView. Windows сейчас
только копирует diagnostics последней завершённой записи. Это независимый
следующий срез T083, не дубль задачи: сначала scoped plan safe-report,
protected persistence и context fences, затем gates/реализация. Отправки
в поддержку и изменения allowlist/server не выполнялись; паритет не достигнут.


### 2026-11-04 — сверка видимых записей с master: найдено различие

В проверенном master `e00ffe326d9648732212a065177e6c660b366852` общий кабинет
передаёт до100 видимых IDs. Mac использует их только для приоритета следующей
ограниченной серверной сверки lifecycle, сохраняя продвижение фоновой истории;
подтверждённый ответ затем обновляет локальную очередь и проигрыватель.
Windows игнорирует этот сигнал; `recordingLifecycle` transport есть, но его
производственный вызов не найден. Локальная проверка файлов не заменяет этот
серверный путь. Игнорирование не разрешает удаление/доступ, но полным паритетом
не считается. После синхронизации master требуется convergence существующей
области T088/FR-013/FR-022: текущий документ/аккаунт/nonce, ограниченная фоновая
сверка, принятие внешнего receipt без создания намерения удаления. Не направлять
видимость в `planDeletionSelection`; до принятого плана это только обнаруженный
пробел, реализация и живая приёмка отсутствуют.

Уточнение на 2026-11-06: этот пробел относится к приведённому выше старому
master. В ветке F200 на `972af4762e7afc1a5a1c8d9025aec1eb6ce7127e` путь уже
подключён: `WebView2Host` проверяет видимость в текущем доверенном документе
и аккаунте, `AppMain` передаёт IDs в `NativeCapture`, а тот меняет приоритет
ограниченной фоновой сверки и вызывает `recordingLifecycleProtected`.
Публикация видимости не создаёт намерения удаления и не запускает свой
цикл сетевых запросов. Предыдущие проверки реализации
`a832dda2dc3a27f95175642a2cdb2c17858833e1` описаны в
[`validation-2026-11-03-partial-performance.md`](validation-2026-11-03-partial-performance.md).
На 2026-11-06 повторно подтверждён путь в исходниках; реальный сервер,
установленный пакет и полный T088 этим уточнением не приняты.

T097, 2026-11-06: в общем меню поправлена привязка подменю к внешней
рамке, чтобы полоса прокрутки в Windows не приводила к перекрытию.
Геометрия и выбор разметки уведомлений проверены на синтетических данных
в настоящем WebView2; подробности в
[журнале T097](validation-2026-11-06-t097-export-focus.md#меню-профиля-внешние-края-и-полоса-прокрутки-webview2).
Приёмка точного установленного пакета и нативная приёмка macOS остаются открытыми.

T097, 2026-11-07: отказ записи экспорта в выбранную папку теперь виден
в Windows-кабинете; штатная отмена не показывает ошибку. На отдельном
WinUI/WebView2 стенде пройдены отказ и повтор в доступную папку, с
сохранением фокуса клавиатуры. См.
[журнал T097](validation-2026-11-06-t097-export-focus.md#выбранная-папка-запрещает-запись).
Приёмка установленного пакета и позднее переключение приложений остаются
открытыми.

T097, 2026-11-07: опубликованные JS/CSS сравнены с исправленными на одной
синтетической странице в Chromium, WebKit и Windows WebView2. При 1080×620
и 744×400 опубликованные стили раскрывают «Вид» вниз; исправление
открывает вправо с зазором 8 px. При 375×620 раскрытие внутри меню
сохраняется. [Точные хеши и границы проверки](validation-2026-11-07-t097-profile-runtime.md).
Это не приёмка установленного пакета и не выкладка общего кабинета.

T123, 2026-11-08: в низком окне нативная панель сохранения Windows
прокручивается и показывает элемент, получивший фокус с клавиатуры.
На отдельном стенде пройдены 15 размеров, Tab/Shift+Tab, Escape,
сообщения смены DPI и отзыв при перекладке. Сохранение и выбор места
по-прежнему выполняет нативная панель каждой ОС. Для Windows остаются
живое сравнение с macOS, системные 200%, работа мышью и Narrator
в точном установленном MSIX. См. [журнал панели](validation-2026-11-06-t097-export-focus.md).

T109/T104, 2026-11-08: общие меню, подписи и настройки прошли проверку
в Chromium и WebKit. Найдено отдельное расхождение: Windows сохраняет
«Предлагать запись» как общую настройку, но собственную подсказку панели
записи по ней не показывает. Условия воспроизведения и критерии
приёмки записаны в [журнале календарной подсказки](validation-2026-11-08-t109-calendar-record-prompt.md).

## Сверка установленного GRAF Dev и общего кабинета 2026-11-10

На Mac установлен GRAF Dev `0.0.0-dev` с `GRAFSourceSHA`
`73fdf67f9bec371468093a6bc55410b06c1f4eab` (F292). SHA найден в GitHub;
его дерево `apps/macos/` совпадает с `master`
`a50cf9748cab05bff7eb5ce5a0696da18c64ade6`. Предыдущий зафиксированный
эталон F200 — `1c581d4555c5c0976e6b24746240181fc7befc4b`.
Старые результаты приёмки относятся к тому эталону. Установленный сейчас
Dev можно использовать для отдельного сравнения с текущим macOS-кодом,
указав в отчёте оба SHA; не подменять результат проверки старой сборки.

Для установленной сверки добавляются два явных сценария из F293:

| Сценарий | Что сравнить в T097/T071 |
| --- | --- |
| Перезапуск и смена монитора | Новый Dev сохраняет размер и позицию главного окна; Windows при первом открытии задаёт 1080×620. Отдельно проверить повторный запуск после перемещения, отключение второго монитора и доступность окна. |
| Отключение выбранного микрофона во время записи | F293 требует ограниченного состояния с продолжением записи системного звука. В штатной программе записи Mac искусственное событие потери микрофона воспроизвело отсутствие последующего сигнала в WAV. Windows при отказе рабочего потока инициирует остановку. Нужна проверка сохранённых файлов, индикатора и Stop на обеих платформах; FR-017 сохраняется. |

Для T125 отдельно проверен `InterfacePreferencesStore` из указанного
SHA GRAF Dev: **6/6** в изолированном наборе `UserDefaults`. Проверка
подтвердила восстановление размеров и отрицательных координат из нового
экземпляра хранилища, отказ от слишком малого и бесконечного размера,
возврат к отсутствующему значению при порче. Корректный по размеру
прямоугольник далеко за пределами экрана хранилище возвращает как есть.
Квитанция: `.dev/f200-t125/mac-frame-reference.json`.

Новый процесс Mac применяет сохранённый прямоугольник через `NSWindow.setFrame`;
обработка исчезнувшего монитора этим тестом не проверялась. Паритет здесь —
восстановление перемещённого окна при прежней конфигурации. Центрирование
на основном экране при исчезновении сохранённого и пересчёт при новом DPI —
отдельные требования к доступности Windows по [T125](quickstart.md#t125-восстановление-главного-окна-между-запусками).
На первом запуске численные размеры различаются: Mac создаёт область
содержимого 1280×760, Windows задаёт внешнему окну 1080×620 логических
точек. Это разные рамки измерения; сравнивать следует доступность общих
элементов, а при перезапуске — границы одного и того же окна на каждой ОС.
Ни окно GRAF Dev, ни Windows MSIX в этой проверке не запускались.

Штатные XCTest на том же исходнике Mac с Xcode 27.2 (27B52):
**4/4 выполненных**. Проверены сохранение геометрии в хранилище,
отбор только выбранного микрофона для ограниченного состояния,
сброс недоступного выбора и однократная публикация терминального
события источника. Эти тесты не имитируют физическое отключение.
В исходниках обработчик уведомления обновляет состояние интерфейса,
а источник записи отдельно публикует `.routeChanged`: звуковая шкала
отклоняет его, и программа записи фиксирует ошибку. Поэтому состояние
интерфейса не доказывает, что звук после отключения остался в файле.
Следующий проверяемый шаг — [двухплатформенный сценарий
T063/T071](quickstart.md#41-порядок-и-квитанция-t063t071-для-физического-x64).
Журнал `.dev/f200-parity/f293-mac/swift-test.log`, SHA-256
`50af244c12032d22353249abf0681b59f3a67ebabc44b89a97cc9182da5d4819`.

Контроль на штатной программе записи из этого же Git-снимка уточнил
сохранность данных. Во временный XCTest добавили только пробу: подали
две секунды системного сигнала и нулевого микрофона, затем ещё 0,4 с
различимого системного сигнала. Во второй попытке вместо новых данных
микрофона подали `.routeChanged` на границе 2 с. Производственные
исходники не менялись.

| Сценарий | Сохранённый WAV (16 кГц) | Результат |
| --- | ---: | --- |
| Контроль без события | 38 400 отсчётов | Оба сигнала присутствуют; запись полная. |
| Событие потери микрофона | 16 000 отсчётов | Сохранена первая секунда; поздний системный сигнал отсутствует. Запись неполная, `route_generation_changed`. |

XCTest прошёл: он проверял воспроизведение **текущего отказа**, а не
выполнение требования F293. После события сохраняется только уже
переданная программе записи часть; ожидающие данные звуковой шкалы
сбрасываются. Это основание проверять и сохранность до границы,
и запись после неё. Физическое отключение, установленный интерфейс
и M4A этим опытом не проверялись. Оснастка, журнал и квитанция:
`.dev/f200-parity/f293-writer-r3/`; SHA-256 журнала
`20308b7c61a5dcabea377db6e52daf0d176ffcbeee21912f8ce9d37637c43ce8`.

Сверка с `master` `250069314e52cfcd42413ea88904242d09a2e044`: дерево
`apps/macos` совпадает с зафиксированным эталоном. Закрытие
[F293](https://github.com/yshishenya/graf/pull/8009) зафиксировало выкладку
и не меняло этот код. Закрытая [T019 F293](https://github.com/yshishenya/graf/issues/7986)
не заменяет проверку сохранённого звука; для найденного случая нужна
отдельная приёмка исправления Mac.

Для Windows дополнительно собрали переносимую пробу на текущем
`RecordingAudioTimeline.cpp` без изменения исходника. При полном
микрофонном входе все 1 440 системных отсчётов и второй сигнал дошли
до микса. Если микрофон заканчивается внутри второго кадра, на выходе
остаются 480 системных отсчётов; второй сигнал отсутствует. Это
воспроизведение ограничения звуковой шкалы, без устройства WASAPI,
нативного AEC3 и установленного пакета. Оснастка и хеши трёх входов:
`.dev/f200-parity/t126-windows-timeline/`; SHA-256 журнала
`122ffa33fe987f4152dd45d02926006b9c88bd855289eaee38ceb3e97adc927e`.

На текущем дереве F200 (`3dfeaff5a6774ab12be781547e4a300f9ce2a46c`
плюс локальные изменения) заново проверены общие настройки на отдельном
локальном стенде с искусственными данными:

- `platform-copy.test.cjs`: 29/29 в Chromium и 29/29 в WebKit. Проверены
  подписи и ограничения Windows, macOS и старой Mac-оболочки, два размера
  и сохранность текста пользователя при локализации интерфейса.
- `settings-consistency.test.cjs`: 224 сценария в Chromium 153.0.8010.12
  и 224 в WebKit 26.6. Проверены страницы, темы, размеры, общие элементы
  управления, системная тёмная тема и диалоги. Отдельный контракт
  уведомлений — 41/41, включая ошибку сохранения и устаревший ответ
  после смены контекста.

Стенд остановлен. Это результаты браузеров и проверки исходников, без
запуска установленного MSIX, переключения GRAF Dev или выкладки.

## Актуализация паритета Windows ↔ macOS (2026-12-20)

Исторические заметки выше (2026-09 — 2026-11) сохранены как журнал прошлых
проверок; актуальное состояние исходников по состоянию на `2026-12-20`:

| Область | macOS | Windows (`apps/windows/RecApp`) | Статус и допустимые отличия ОС |
| --- | --- | --- | --- |
| Формат локального пакета | `v5` (защищенный контейнер `ProtectedCustody` / `v4` custody queue) | `V5LocalRecordingWriter` + `ProtectedPackedCustody` (v4 очередь и F296 `LocalCacheCleanupPair`; legacy `desktop-upload-queue.v2` и миграционные структуры сохраняются только по действующим контрактным тестам) | Синхронизировано по протоколу загрузки и локальной очистке (`54/54` переносимых CTest) |
| Календарь и напоминания | `CalendarTrayController` + `DesktopNotificationPresenter` | `MeetingReminderModel` (`recordCandidates`, T104) + `MeetingReminderPresenter` + `CalendarJoinOperation` | Календарь **реализован** и включен на обеих ОС (историческая ремарка 2026-09 про исключение календаря из F200 устарела) |
| Автозапись и настройки в кабинете | `/desktop/settings/recording` и `/desktop/settings/notifications` в `WKWebView` (выбор микрофона, правила автозаписи, локальные копии) + нативный локальный fallback (`«Спрашивать»`) | `/desktop/settings/recording` и `/desktop/settings/notifications` в WebView2 через `NativeSettingsBridge` (микрофон, автозапись, локальные копии) + меню записи `recordingFlyout_` открывает `/desktop/settings/recording`; кнопка «Локальные настройки» на `localFallback_` и URL `/desktop/settings/account` | Нативный UI Windows, macOS и веб синхронизированы: везде используется `«Спрашивать»`, `«Записать»`, пауза таймера при наведении (`AutomaticRecordingPromptTests`) и «Микрофон выключен...» (`AppMainStorageWarningUiLaunch.inc`) без буквы «е» с двумя точками; `test_windows_ui_text_contract.py` подтверждает соблюдение правил и индикатор |
| Выход, выходы из аккаунта и зум | `/logout` допускается `DesktopCabinetRoutePolicy` как маршрут входа (помечен транзитным в `EmbeddedCabinetWebView`, прямые не-редиректные ответы отклоняются `DesktopCabinetNavigationResponsePolicy`, сверка cookie идет на `didFinish` для `/login`); `QuitConfirmationPolicy` спрашивает подтверждение при активной записи; кнопка трея и меню — «Закрыть GRAF», логаут — «Выйти»; `WorkspaceZoom` в главном окне | `/logout` допускается `WebViewRoutePolicy` (с отклонением прямых не-редиректных ответов как `malformed`/`accessDenied`), а `WebView2Host` взводит `logoutNavigationId_` при `POST`/отправке формы на `/logout` и после редиректа на `/login` запускает `nativeActivateDocument_()` -> `reconcileAuthSessionForDocument` со сбросом `NativeCapture` и сохранением целевого `/login?...` после очистки хранилища; `confirmQuitDuringRecording()` спрашивает подтверждение при выходе из трея, `trayExitButton_` или кабинета («Закрыть GRAF» = закрытие, «Выйти» = логаут); `WorkspaceZoomStore` + titlebar-навигация и кнопки/горячие клавиши масштаба | Полный паритет выхода, очистки сессии, терминологии («Выйти» vs «Закрыть GRAF»), навигации и масштаба; titlebar-элементы и `Ctrl+=`/`Ctrl+-`/`Ctrl+0` подлежат живой проверке на Win x64 |
| Верхняя полоса записи и индикатор | Единая верхняя панель `DesktopWindowTitlebar` (без правой панели): в покое сплит-кнопка `Запись` (`⌘⇧R`) + `▾` (`RecordingControlPopover`), при записи — горизонтальная капсула (`CompactLiveMetersObservedView`, микрофон, красная `Остановить`, `DesktopNotificationProtectedRegion`) + контекстный однострочный баннер проблем `DesktopMeetingShellProblemBanner` (0 pt в норме) | Единая верхняя панель `titleBar_` (без правой панели): в покое сплит-кнопка `Запись` (`Ctrl+Shift+R`) + `▾` (`recordingFlyout_`), при записи — горизонтальная капсула `recordingCapsule_` (`recordingStripText_`, микрофон `pauseButton_`, красная `stopButton_` «Остановить», защищенная `notificationProtectedFrames()`) + `indicatorWindow_` (`CompactOverlay`) + контекстный баннер проблем `problemBanner_` (0 px в норме) | Полный UX/UI-паритет 2-колоночного окна без правой панели и моста `/desktop/settings/recording` (`setMicrophone`, `openLocalCache`). Живая проверка WinUI 3 / WebView2 / WASAPI / MSIX остается за хостом Windows x64 и `windows-pr` CI |
| Системный трей | `CalendarTrayController`: старт / «Повторить запись», пауза/микрофон, стоп, встречи, кликабельная «Мало места на Mac», обновления, до 5 последних уведомлений без `cancelTracking()`, «Закрыть GRAF» | `WindowsTray`: старт / «Повторить запись» (`.failed`), пауза/микрофон, стоп, встречи, обновления, до 50 пунктов истории (`RecordingIndicatorTests`), диффинг состояния (`refreshTrayAvailability` раз в 5 с в простое), «Закрыть GRAF»; предупреждение о месте показывается в контекстном баннере `problemBanner_` (`readinessText_`) | Функциональный паритет основных команд трея; отличия — 5 vs 50 пунктов истории в трее и панель локальных копий на Mac против контекстного баннера на Windows |
| Оформление и окна | `DesktopDesignTokens` (светлая/темная) | `ShellPalette` с кэшем `(isDark, highContrast)`, `WindowChrome` (`applyWindowChrome` + `applyTitleBarChrome`), единая полоса заголовка `titleBar_` (навигация + масштаб), декомпозированные `GrafAppActivation` / `GrafAppWidgets` / `GrafAppSecondaryWindows` | Приведено к паритету (живая визуальная проверка titlebar требуется на Win x64) |
| Экспорт и дистрибуция | `NSSavePanel`, Developer ID + нотаризация + Sparkle (`T127` / `.pkg` appcast) | `ExportSavePanel` на базе стандартного системного COM `IFileSaveDialog` (`IFileDialogEvents::OnFileOk` + `ExportSaveCommit` + `retryAfter`) + MSIX / `WindowsAppUpdateController` / Microsoft Store | **Требует живой приемки на Windows x64:** WinUI 3 XAML, WASAPI, WebView2 runtime, MSIX, titlebar и COM `IFileSaveDialog` |
