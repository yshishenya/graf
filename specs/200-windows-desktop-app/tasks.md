# Tasks: Windows desktop-приложение GRAF (Feature 200)

**Input**: [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/](contracts/), [quickstart.md](quickstart.md)

**Risk/validation lane**: `high-risk-feature`. Capture, privacy, local custody,
WebView trust boundary, tray UX and packaging gates are mandatory.

**Release boundary**: no deploy, public release or Microsoft Store publication in
this slice. Implementation commits require explicit user approval after
validation.

**Общий порядок доведения до готовности (2026-11-09):**
[цель, критерии завершения и этапы](release-execution-plan.md).
Этот документ не заменяет задачи и не отмечает независимую приёмку выполненной.

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: создать минимальный Windows solution, pin dependencies and test
surfaces without reviving a driver or second web UI.

- [X] T001 Создать `apps/windows/GrafWindows.sln` и базовые `apps/windows/Directory.Build.props` для C++/WinRT, stable Windows App SDK, Windows 10 22H2 x64 и standard-user процесса.
- [X] T002 [P] Создать `apps/windows/Directory.Packages.props` с pinned Windows App SDK/WebView2 SDK versions и явным запретом preview API.
- [X] T003 [P] Создать `apps/windows/Native/GrafAEC3/upstream.lock`, `apps/windows/Native/GrafAEC3/notices/README.md` и `apps/windows/scripts/build-graf-aec3.ps1` для pinned WebRTC AEC3 source/license identity.
- [X] T004 [P] Создать проекты `apps/windows/Tests/GrafWindowsCoreTests/`, `apps/windows/Tests/GrafWindowsContractTests/` и `apps/windows/Tests/GrafWindowsPackageTests/` с общим test configuration.
- [X] T005 [P] Создать `apps/windows/scripts/README.md` с reproducible build, synthetic fixture, evidence-redaction и x64-only/ARM64-gate правилами.

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: общие контракты и safety boundaries, без которых ни одна user story
не может начинать реализацию.

- [X] T006 Создать `apps/windows/RecApp/Contracts/WindowsDesktopContracts.h` с session states, reason codes, exact v5 wire values (`local-recording-manifest.v5`, `canonical-mix.v1`, `initial_mixed_recording`, `single_wav_v1`, `manifest/media/playback`), queue version и bridge envelope constants из contracts/.
- [X] T007 [P] Создать `apps/windows/RecApp/Core/WindowsDesktopSession.h` и `.cpp` с одним active-session invariant и idempotent transition validation.
- [X] T008 [P] Создать `apps/windows/RecApp/Diagnostics/MetadataSafeDiagnostics.h` и `.cpp` с allowlist полей, redacted endpoint fingerprint и запретом raw/content-bearing fields.
- [X] T009 [P] Создать `apps/windows/RecApp/Storage/AtomicFileStore.h` и `.cpp` для temp-write, flush, atomic-rename и bounded failure codes.
- [X] T010 Создать `apps/windows/RecApp/Permissions/WindowsReadinessGate.h` и `.cpp` для microphone privacy, endpoint, storage, WebView runtime и AAC readiness без смешения reason codes.
- [X] T011 Создать foundation `apps/windows/RecApp/Upload/DesktopApiClient.h` и `.cpp` с exact existing GRAF meeting/upload request builders, без MediaScribe/MinIO credentials; transport execution remains in the queue slice.
- [X] T012 Создать `specs/200-windows-desktop-app/parity-matrix.md` с mapping macOS Features 057/058/177/193/194/197 к Windows ownership, state, copy, accessibility и evidence.
- [X] T013 [P] Добавить `apps/windows/Tests/GrafWindowsCoreTests/ContractFixtures.cpp` с metadata-only fixtures для session, manifest, queue, bridge и safe error states.
- [X] T014 Провести Constitution/contract re-check и зафиксировать итоговую проверку в `specs/200-windows-desktop-app/plan.md` до старта user story phases.

## Phase 3: User Story 1 — Нативно записать встречу (Priority: P1) 🎯 First Windows slice

**Goal**: native Record/Pause/Resume/Stop и локальный v5-пакет работают при
недоступном WebView и не выдают неподтверждённую запись за нормальную.

**Independent test**: core/contract tests плюс synthetic audio запускают native
session, WebView stub недоступен, выполняют Record/Pause/Resume/Stop и проверяют
indicator, state machine, package integrity и idempotent finalization.

### Tests for User Story 1

- [X] T015 [P] [US1] Написать state/transition tests в `apps/windows/Tests/GrafWindowsCoreTests/WindowsDesktopSessionTests.cpp` для readiness, Record/Pause/Resume/Stop, duplicate Stop и finalization states.
- [X] T016 [P] [US1] Написать native/web independence contract tests в `apps/windows/Tests/GrafWindowsContractTests/NativeCaptureWebFailureTests.cpp` для WebView offline/reload/close во время capture.
- [X] T017 [P] [US1] Написать synthetic framing/AEC contract fixtures в `apps/windows/Tests/GrafWindowsCoreTests/RecordingAudioTimelineTests.cpp` для 480-sample frames, clock/gap/overflow и no-raw-fallback.

### Implementation for User Story 1

- [X] T018 [US1] Реализовать `apps/windows/RecApp/Audio/WasapiEndpointEnumerator.h` и `.cpp` для default/selected render и physical microphone endpoint snapshots без Stereo Mix/virtual driver.
- [X] T019 [US1] Реализовать `apps/windows/RecApp/Audio/WasapiCaptureWorker.h` и `.cpp` с event-driven shared-mode workers, bounded batches, QPC/WASAPI position и callback no-I/O правилами.
- [X] T020 [US1] Реализовать `apps/windows/Native/GrafAEC3/GrafAEC3.h` и `.cpp` как минимальный pinned C ABI wrapper с reference-before-microphone order и explicit process errors.
- [X] T021 [US1] Реализовать `apps/windows/RecApp/Audio/RecordingAudioTimeline.h` и `.cpp` как единственный PTS/route-generation owner с canonical 48 kHz mono, exact 10 ms framing и trusted-prefix policy.
- [X] T022 [US1] Реализовать `apps/windows/RecApp/Recording/V5LocalRecordingWriter.h` и `.cpp` для PCM 16 kHz mono WAV, AAC-LC 48 kHz mono M4A, hash/byte/duration validation и atomic package finalization.
- [X] T023 [US1] Реализовать `apps/windows/RecApp/Capture/WindowsCaptureSessionController.h` и `.cpp` для readiness gate, worker lifetime, Pause zero-mic semantics, Stop idempotency и finalization result.
- [X] T024 [US1] Реализовать `apps/windows/RecApp/Shell/RecordingIndicator.h` и `.cpp` с persistent native strip, tray state и one-action Stop вне WebView.
- [X] T025 [US1] Реализовать `apps/windows/RecApp/Permissions/WindowsPermissionRecovery.h` и `.cpp` для microphone/privacy/endpoint/storage recovery и bounded user-facing reason actions.
- [X] T026 [US1] Добавить integration scenario в `apps/windows/Tests/GrafWindowsPackageTests/NativeRecordingOfflineWebViewTests.cpp` и прогнать acceptance matrix из User Story 1.

## Phase 4: User Story 2 — Тот же кабинет, что на macOS (Priority: P1)

**Goal**: WebView2 загружает server-owned cabinet routes с exact-origin policy.
Мост принимает только `request_app_quit` и действия `local_recording` над
известной записью с повторной проверкой нативного состояния. В обратном
направлении передаются `native_ready` и строки `local_recordings`. Настройки,
диагностика и восстановление доступны через нативные элементы и разрешённую
навигацию, без устаревших команд моста.

**Independent test**: route/bridge contract matrix сравнивает Windows WebView2 и
macOS route/state matrix, включая hostile navigation/message cases, без запуска
capture.

### Tests for User Story 2

- [X] T027 [P] [US2] Написать route policy tests в `apps/windows/Tests/GrafWindowsContractTests/WebViewRoutePolicyTests.cpp` для approved routes, redirects, external browser, file/data/javascript и native-only paths.
- [X] T028 [P] [US2] Написать bridge schema/security tests в `apps/windows/Tests/GrafWindowsContractTests/WebViewBridgeEnvelopeTests.cpp` для origin, nonce, replay, payload limits, direction и denied commands.

### Implementation for User Story 2

- [X] T029 [US2] Реализовать `apps/windows/RecApp/Web/WebViewRoutePolicy.h` и `.cpp` с normalized exact origin и route-kind allowlist, не используя broad substring matching.
- [X] T030 [US2] Реализовать `apps/windows/RecApp/Web/WebView2Host.h` и `.cpp` с Evergreen readiness, standard-user settings, disabled generic host objects и lifecycle isolation.
- [X] T031 [US2] Реализовать `apps/windows/RecApp/Web/WebViewBridge.h` и `.cpp` с versioned JSON envelope, ephemeral nonce, 64 KiB/depth limits, typed allowlist и ограниченными внутренними кодами отказа проверки. Уточнение T083 от 2026-09-06: `ack`/`ack_display` не поддерживаются и не доказывают сохранение, отправку или удаление.
- [X] T032 [US2] Подключить `apps/windows/RecApp/Shell/CabinetWindow.h` и `.cpp` к `/desktop/meetings`, detail, settings, auth recovery, review/deletion-report routes без копирования server business logic.
- [X] T033 [US2] Добавить runtime/unavailable/recovery UI в `apps/windows/RecApp/Web/WebRuntimeState.h` и `.cpp`, сохранив native capture/custody при WebView/network failure.
- [X] T034 [US2] Добавить parity/route smoke в `apps/windows/Tests/GrafWindowsPackageTests/WebViewCabinetParityTests.cpp` по `specs/200-windows-desktop-app/parity-matrix.md`.

## Phase 5: User Story 3 — Сохранить локально и догрузить после сбоя (Priority: P1)

**Goal**: запись сначала попадает в локальную custody, затем queue v2 безопасно
возобновляет upload после offline/relaunch/auth/network/wake без дублей.

**Independent test**: fault-injection test завершает synthetic package offline,
перезапускает app, частично принимает диапазон и проверяет server-truth
reconciliation, duplicate prevention и purge semantics.

### Tests for User Story 3

- [X] T035 [P] [US3] Написать queue/ledger contract tests в `apps/windows/Tests/GrafWindowsCoreTests/DesktopUploadQueueV2Tests.cpp` для atomic write, quarantine, immutable identity, accepted ranges и retry owner.
- [X] T036 [P] [US3] Написать custody recovery tests в `apps/windows/Tests/GrafWindowsContractTests/DesktopUploadRecoveryTests.cpp` для offline/relaunch/auth/wake, partial accept и duplicate meeting/upload prevention.

### Implementation for User Story 3

- [X] T037 [US3] Реализовать `apps/windows/RecApp/Recording/LocalRecordingPackage.h` и `.cpp` для v5 manifest, package integrity, hashes, duration and local deletion registration.
- [X] T038 [US3] Реализовать `apps/windows/RecApp/Upload/DesktopUploadQueueService.h` и `.cpp` с existing `desktop-upload-queue.v2`, atomic ledger, quarantine и server-truth reconciliation.
- [X] T039 [US3] Реализовать `apps/windows/RecApp/Upload/DesktopUploadRecoveryScheduler.h` и `.cpp` для launch, activation, auth/network recovery, wake и scheduled bounded retry без WebView route.
- [X] T040 [US3] Реализовать `apps/windows/RecApp/Upload/DesktopLocalPurgeService.h` и `.cpp` с deletion/tombstone/unrecoverability gate и безопасной локальной очисткой.

  Историческое уточнение 2026-09-06: `[X]` относится к прежнему локальному
  прототипу, а не к проверенной серверной очистке. Удалённые API
  `purge(..., LocalPurgeProof)` и маркер `registerLocalPurge` не доказывали
  deletion/tombstone/unrecoverability. Серверная очистка и её ACK остаются
  заблокированы до достоверной авторизации конкретной установки и проверки
  по T083 (#6640); явное удаление локальной копии пользователем — отдельный
  сценарий, не подтверждение серверной очистки.

- [X] T041 [US3] Подключить `apps/windows/RecApp/Shell/CustodyStatusProjection.h` и `.cpp` к bounded native/web custody summary без paths, tokens, signed URLs или content.
- [X] T042 [US3] Добавить package/queue fault smoke в `apps/windows/Tests/GrafWindowsPackageTests/DesktopUploadCustodySmokeTests.cpp` и закрыть сценарии User Story 3.

## Phase 6: User Story 4 — Честно показать ограничения Windows audio (Priority: P1)

**Goal**: endpoint/clock/power/protected-audio failures fail closed or degrade
явно, сохраняя indicator/Stop и metadata-only diagnostics.

**Independent test**: synthetic and hardware fault matrix injects permission,
endpoint, clock, gap, overflow, sleep/wake, protected-audio and disk failures.

### Tests for User Story 4

- [X] T043 [P] [US4] Написать fault-state tests в `apps/windows/Tests/GrafWindowsCoreTests/CaptureFaultStateTests.cpp` для endpoint invalidation, clock discontinuity, overflow, protected audio, disk full и service restart.
- [X] T044 [P] [US4] Написать metadata-redaction tests в `apps/windows/Tests/GrafWindowsContractTests/WindowsDiagnosticsRedactionTests.cpp` для запретных fields, hashes, paths, transcript/audio content и reason-code bounds.

### Implementation for User Story 4

- [X] T045 [US4] Реализовать `apps/windows/RecApp/Audio/ClockMapper.h` и `.cpp` с QPC/WASAPI mapping, monotonicity, route generations, drift/gap validation и no-wall-clock-padding.
- [X] T046 [US4] Реализовать `apps/windows/RecApp/Capture/CaptureFaultRecovery.h` и `.cpp` для endpoint/service/power transitions, trusted-prefix finalization и explicit safe recovery actions.
- [X] T047 [US4] Реализовать `apps/windows/RecApp/Diagnostics/CaptureHealthProjection.h` и `.cpp` для bounded counters, safe reason codes и native indicator/bridge state projection.

  Историческое уточнение 2026-09-06: `CaptureHealthProjection.*` удалён как
  неиспользуемая заготовка. Рабочий путь состояния и причины ошибки:
  `apps/windows/RecApp/Capture/WindowsCaptureSessionController.cpp`
  (`record/pause/resume/pollHealth/stop`) →
  `apps/windows/RecApp/Shell/RecordingIndicator.h` (`snapshot`) и `.cpp`
  (`publish`) →
  `apps/windows/RecApp/AppMain.cpp` (`NativeCapture::indicator`, native UI/tray).
  Наличие этого пути не подтверждает полноту counters/bridge или аппаратную
  и визуальную приёмку; проверки T081/T084 остаются открытыми.

- [X] T048 [US4] Добавить `apps/windows/scripts/validate-audio-contract.ps1` для синтетических и custody-проверок из `specs/200-windows-desktop-app/quickstart.md`; аппаратная матрица выполняется вручную и учитывается в T071.
- [X] T049 [US4] Добавить `apps/windows/Tests/GrafWindowsPackageTests/WindowsHardwareEvidenceSchemaTests.cpp` для x64 OS matrix, source/device class, state and metadata-only evidence schema.

## Phase 7: User Story 5 — Автоматическая запись по verified target (Priority: P2)

**Goal**: target-scoped auto-record сохраняет macOS semantics: verified identity,
8-second countdown, explicit opt-in, reversible policy, prerequisites and Stop.

**Independent test**: registry fixtures distinguish immediate start, skip,
timeout, saved policy, unknown target, media playback and missing prerequisites.

### Tests for User Story 5

- [X] T050 [P] [US5] Написать target identity/policy tests в `apps/windows/Tests/GrafWindowsCoreTests/VerifiedTargetPolicyTests.cpp` для exact executable proof, registry version, unknown name и reversible opt-in.
- [X] T051 [P] [US5] Написать prompt/accessibility tests в `apps/windows/Tests/GrafWindowsContractTests/AutomaticRecordingPromptTests.cpp` для countdown, immediate start, skip, timeout и missing prerequisites.

### Implementation for User Story 5

- [X] T052 [US5] Реализовать `apps/windows/RecApp/MeetingDetection/VerifiedTargetRegistry.h` и `.cpp` с bounded executable identity/publisher proof, user-scoped policy и stable fingerprint.
- [X] T053 [US5] Реализовать `apps/windows/RecApp/MeetingDetection/WindowsTargetDetector.h` и `.cpp` без запуска по arbitrary process name или ordinary media playback.
- [X] T054 [US5] Реализовать `apps/windows/RecApp/MeetingDetection/AutomaticRecordingPolicy.h` и `.cpp` с 8-second countdown, «Записать сейчас», «Пропустить» и reversible «Всегда писать это приложение».
- [X] T055 [US5] Реализовать `apps/windows/RecApp/Shell/AutomaticRecordingPrompt.h` и `.cpp` с keyboard/screen-reader accessible actions и тем же readiness/indicator/Stop path, что у manual Record.
- [X] T056 [US5] Добавить `apps/windows/Tests/GrafWindowsPackageTests/AutomaticRecordingSmokeTests.cpp` с unknown target/media playback zero-start и explicit consent evidence.

Исторический T056 не задаёт текущие условия старта: Constitution 7 отменяет
проверку согласия. В T082 тесты заменены проверкой технических условий,
сохранённого выбора и отсутствия запуска для неизвестных приложений.

## Phase 8: Polish, accessibility, packaging and cross-cutting implementation

- [X] T057 [P] Реализовать `apps/windows/RecApp/Shell/AccessibilityState.h` и `.cpp` для keyboard focus, accessible names/descriptions, screen-reader state, High Contrast, 200% DPI и reduced-motion semantics.
- [X] T058 [P] Добавить `apps/windows/scripts/validate-webview-boundary.ps1` с hostile-origin, redirect, nonce, replay, oversized/deep-payload, denied-command и runtime-repair scenarios.
- [X] T059 [P] Создать `apps/windows/Installer/Package.appxmanifest`, `apps/windows/Installer/GrafWindows.Package.wapproj` и App Installer metadata для signed x64 MSIX without driver/service/elevation.
- [X] T060 Реализовать `apps/windows/scripts/validate-package-smoke.ps1` для install/update/interrupted-update/rollback/uninstall, WebView2 repair и preservation of local queue/recordings.
- [X] T061 Провести `apps/windows/Tests/GrafWindowsPackageTests/AccessibilityAndBrandDistanceTests.cpp` и оформить review evidence по `specs/200-windows-desktop-app/checklists/ux.md`.
- [X] T062 Обновить `CHANGELOG.md` на русском описанием Windows architecture/limitations/validation, не заявляя release, ARM64 или process-isolated capture без evidence.

## Dependencies & Execution Order

### Phase dependencies

- Phase 1 → Phase 2; foundational contracts block every user story.
- US1 → native capture/session primitives. US2 and US3 may start after Phase 2,
  but US3 consumes the package/queue contracts created by US1.
- US4 hardens US1 capture faults and must pass before release-readiness tasks.
- US5 consumes the native session and indicator from US1 and the parity/copy map
  from US2.
- Phase 8 follows the desired stories and contains implementation polish only.
- Phase 9 shell convergence and Phase 10 native runtime convergence must complete
  before the Phase 11 closeout tasks T063/T064.

### Parallel opportunities

- After T001: T002–T005 can run in parallel.
- After T006–T011: T007–T009, T012–T013 can run in parallel where file ownership
  does not overlap.
- In each story, contract tests marked `[P]` can be prepared before implementation.
- After Phase 2: US2 WebView policy and US5 registry fixtures can progress in
  parallel with US1 capture implementation; they cannot claim an independent
  product-support claim
  validation until their native contracts are integrated.

### First-slice strategy

1. Complete Phase 1 and Phase 2.
2. Complete US1 with synthetic audio and native/WebView independence proof.
3. Complete US2 and US3 before any user-facing Windows distribution claim.
4. Complete US4 fault/hardware evidence; add US5 only after manual capture truth
   is stable.
5. Complete accessibility, signed-package and repository gates. Stop before
   release/deploy until explicit approval.

## Notes

- `[P]` означает разные файлы и отсутствие зависимости от незавершённой задачи.
- `[US#]` связывает задачу с independently testable user story.
- Все path names — будущая Windows surface; не копировать macOS Swift UI или
  server business logic в эти файлы.
- Ни одна задача не разрешает raw-microphone fallback, direct MediaScribe/MinIO
  egress, driver/service installation или второй web frontend.

## Requirements traceability

| Requirement | Tasks |
|---|---|
| FR-001 | T001, T002, T059 |
| FR-002 | T012, T032, T057, T061, T062, T076 |
| FR-003 | T029, T032, T034, T066, T076 |
| FR-004 | T010, T023, T024, T033, T065, T076 |
| FR-005 | T027, T029, T058, T066, T076 |
| FR-006 | T028, T031, T058, T066, T076 |
| FR-007 | T018, T019, T048 |
| FR-008 | T010, T018, T025, T048 |
| FR-009 | T017, T019, T021, T048 |
| FR-010 | T017, T020, T021, T043 |
| FR-011 | T022, T037, T049 |
| FR-012 | T008, T009, T022, T037, T044 |
| FR-013 | T009, T035, T038, T069 |
| FR-014 | T011, T038, T039, T069 |
| FR-015 | T024, T026, T047, T057, T068 |
| FR-016 | T050, T051, T052, T053, T054, T055, T056 |
| FR-017 | T043, T046, T047, T048 |
| FR-018 | T017, T045 |
| FR-019 | T001, T030, T059, T065, T070 |
| FR-020 | T010, T030, T033, T059, T060, T066, T070 |
| FR-021 | T008, T013, T044, T049 |
| FR-022 | T040, T041, T060 |
| SC-001 | T010, T030, T063 |
| SC-002 | T012, T034, T061, T064, T076 |
| SC-003 | T017, T021, T022, T048, T063 |
| SC-004 | T016, T024, T043, T046, T047, T063, T068, T071 |
| SC-005 | T035, T036, T038, T039, T040, T041, T042, T063, T069, T071 |
| SC-006 | T028, T031, T044, T058, T076 |
| SC-007 | T050, T051, T054, T056 |
| SC-008 | T059, T060, T063, T070, T071 |
| SC-009 | T051, T055, T057, T061 |
| SC-010 | T002, T003, T049, T059, T063 |

## Phase 9: Convergence — реальная сборка Windows shell

Convergence review 2026-08-24 обнаружил, что текущий portable contract surface
не является запускаемым Windows-приложением: entry point и часть native-моделей
не подключены к WinUI/WebView2/capture runtime. Эти задачи продолжают Feature
200 и не отменяют открытые Windows x64, hardware, package и release gates.

- [X] T065 [US1] Подключить `apps/windows/RecApp/AppMain.cpp` к реальному WinUI 3/Windows App SDK lifecycle с одним standard-user окном и native session composition; убрать пустой Windows `wWinMain` stub (FR-004, FR-019; implementation complete, Windows host build remains T071).
- [X] T066 [US2] Реализовать фактический WebView2 control в `apps/windows/RecApp/Web/WebView2Host.*` и `apps/windows/RecApp/Shell/CabinetWindow.*`: Evergreen readiness, approved-origin navigation events, fresh nonce/web-message bridge events, runtime unavailable/recreate и загрузка `/desktop/meetings` (FR-003, FR-005, FR-006, FR-020; implementation complete, Windows host evidence remains T071).
- [X] T067 [US1] Собрать native capture pipeline в `apps/windows/RecApp/Capture/WindowsCaptureSessionController.*`: endpoint enumeration, pinned GrafAEC3 adapter, `RecordingAudioTimeline`, v5 writer/finalizer и WebView-independent local custody; сохранить fail-closed и idempotent Stop (FR-009–FR-012, US1/AC1–AC4; implementation and Windows x64 build complete; hardware capture matrix remains T071).
- [X] T068 [US1] Подключить `apps/windows/RecApp/Shell/RecordingIndicator.*` к persistent native WinUI status strip с accessible status и one-action Stop, переживающим WebView close/minimize/network failure (FR-015, SC-004; implementation complete, Windows UI matrix remains T071).
- [X] T069 [US3] Подключить реальный стандартный HTTP transport существующих GRAF desktop API к `apps/windows/RecApp/Upload/DesktopApiClient.*`, `apps/windows/RecApp/Upload/DesktopHttpTransport.*` и `DesktopUploadRecoveryScheduler.*`, включая auth/network/wake recovery, accepted ranges и server-truth reconciliation без MediaScribe/MinIO egress (FR-013–FR-014, SC-005; implementation complete: WinHTTP, sync-state, missing ranges, offset/length checks, expired-session recovery and bounded queue retry; Windows host validation remains T071, HIGH).
- [X] T070 [US2] Завершить `apps/windows/Installer/Package.appxmanifest`, `GrafWindows.Package.wapproj` и package assets/dependency declarations для собираемого signed x64 MSIX без elevation/driver/service; затем подтвердить clean-image install/update/rollback smoke (FR-019–FR-020, SC-008; partial, HIGH). Состояние на 2026-09-17: пакет собирается, подписывается отладочным сертификатом, проходит статический smoke-тест, устанавливается, запускается и доходит до рабочей инициализации (WebView2, корень хранения, очередь отправки); обновление 0.1.0.0 → 0.1.0.1 и откат 0.1.0.1 → 0.1.0.0 через `-ForceUpdateFromAnyVersion` проверены, приложение запускается после обеих операций; ложная зависимость `Microsoft.NET.CoreRuntime.1.1` устранена (T092 закрыта). Осталось: установка на образ, где нет распространяемого пакета Visual C++ (T093). Неиспользуемая `Microsoft.WindowsAppRuntime.Bootstrap.dll` в полезной нагрузке оставлена как известный остаток: её копирование не управляется свойством `AppxPackage`, на работу она не влияет. Подробности в `validation-2026-09-17.md`. Дополнено 2026-09-18: закрыта оставшаяся часть T070 вместе с T093 — пакет больше не требует ничего доустанавливать на чистом образе Windows. Распространяемый пакет Visual C++ (`vcruntime140`, `msvcp140` и спутники) кладётся рядом с исполняемым файлом элементами `Content` из установленного набора инструментов: упакованное приложение загружает app-local копию раньше системной, лицензия это разрешает, а в репозиторий двоичные файлы не попадают. Зависимость `Microsoft.WindowsAppRuntime.2` объявлена в манифесте, и сам framework-пакет лежит рядом с MSIX в `Dependencies\x64\`, поэтому чистый образ не ходит в сеть: скрипт проверки ставит его из этой папки, когда его нет в системе. Проверено на текущем образе: установка, обновление 0.1.0.0 → 0.1.0.1 и откат 0.1.0.1 → 0.1.0.0 проходят, приложение запускается после каждой операции (`title="GRAF"`), а в полезной нагрузке установленного пакета присутствуют все импортируемые библиотеки, кроме системных (`machine_vcredist_required=false`). Осталось: буквальный прогон на образе без среды разработки — доступна одна виртуальная машина, и ограничение записано в `quickstart.md`. Дополнено 2026-09-18: упаковочный проект решает инкрементально и мог оставить MSIX, собранный до последней сборки приложения — то есть в пакет попадал старый двоичный файл, а полоса сообщала успех. Теперь полоса упаковки сначала удаляет прежние артефакты, затем проверяет, что MSIX новее приложения, и подписывает его отладочным сертификатом внутри той же полосы. Свежий пакет `0.1.0.0` собран, подписан (`CN=GRAF`), установлен и запущен из пакета; в полезной нагрузке установленного пакета присутствуют новые маршруты кабинета.
- [ ] T071 [P] Провести Windows x64 validation из `specs/200-windows-desktop-app/quickstart.md` для T065–T070, зафиксировать exact SHA, hardware/AEC3/WebView2/Media Foundation/MSIX evidence и оставить ARM64 lane явно skipped до отдельного proof (SC-001/003/004/005/008/010; missing, HIGH). Состояние на 2026-09-17: прогнаны скрипты репозитория — граница WebView2 `-Contract` 5/5, аудиоконтракт `-Synthetic` 4/4 и `-CustodyFaults` 4/4+3/3, переносимая полоса 22/22, идентичность AEC3 `846fe90a289f58b7c9303a635142aa2c7caa93e5`, пакет собран, подписан, установлен и запускается; среда — сборка 26200, WebView2 Runtime `153.0.4234.32`, Media Foundation 10.0.26100.8521/8972; контейнер `meeting-review.m4a` разобран как MPEG-4 (`ftyp`/`mp42`). Зафиксированы хеш базы `4b25d6cd2`, отпечатки рабочего дерева и артефактов. Дополнено 2026-09-18: проверки выполнены заново на текущем срезе (точка отсчёта `4b25d6cd2745b89da7a44910d848b2cefc313230`, изменения в рабочем дереве). Граница WebView2 `-Contract` — 7/7 (`WebView2 boundary validation passed`), аудиоконтракт `-Synthetic` — 4/4, отказы хранилища `-CustodyFaults` — 4/4 и 3/3, идентичность AEC3 — `846fe90a289f58b7c9303a635142aa2c7caa93e5`, портируемая полоса 26/26, полоса приложения и полоса пакета пройдены, пакет установлен и запускается. Среда: сборка `26200.9168`, `ARM64` с эмуляцией x64, WebView2 Runtime `153.0.4234.32`, Media Foundation `10.0.26100.8521`/`8972`. Осталось: ARM64 явно пропущена (собственной сборки нет), реальная аппаратная матрица и SC-003 (60 минут) не выполнялись — нужен физический x64-компьютер с двумя источниками звука, кабинет под входом не проверялся — нужен аккаунт. Подробности в `validation-2026-09-17.md`. Дополнено 2026-09-18 (раунд 27): отказ любого источника ограничивает запись вместо обрыва (паритет с macOS `markDegraded(source:)`), причина называет отказавший источник. Живая проверка ограниченной записи по-прежнему требует физического компьютера: в ВМ оба источника нерабочие. Отложено решением владельца 2026-09-18: живая проверка AEC3 и Media Foundation на физическом x64-компьютере выполняется позже, отдельным заходом. До этого момента задача остаётся открытой и не считается закрытой модульными проверками.

Дополнено 2026-09-18 (раунд 26): установка, обновление и откат пройдены обычным
путём, без принудительного ключа. Приложение удалено полностью, установлено на
пустое место, обновлено до `0.1.1.0` (рост версии, то же семейство пакетов),
затем возвращено откатом на `0.1.0.0`; после каждой операции приложение
запускается. Отдельно зафиксированы отказ `0x80073D02` при работающем приложении
и отказ `0x80073D06` при понижении версии, а также сохранность данных приложения
и пользовательской настройки при обновлении. Остаток: образа без среды
разработки нет, предустановленный `Microsoft.WindowsAppRuntime.2` из-под
пользователя не удаляется; framework лежит рядом с MSIX и объявлен зависимостью.

## Phase 10: Convergence — оставшиеся native runtime gaps

Convergence review 2026-08-25 подтвердил, что portable contract surface и
fail-closed guards собраны, но четыре runtime composition gap-а нельзя закрыть
на macOS: реальный pinned AEC3 backend, нормализация произвольного WASAPI mix
format, microphone privacy preflight и подключение queue recovery к AppMain.

Validation re-check 2026-08-30 подтвердил current dirty-worktree host evidence:
native Release MSBuild и fresh Windows CMake/Ninja build проходят, CTest — 20/20,
synthetic/custody/WebView smoke — 2/2, 3/3 и 4/4, pinned AEC3 — 440/440,
а `GrafWindowsApp.exe` скомпилирован с native adapter и запускается с auth
cabinet. `.wapproj` формирует unsigned x64 MSIX, а static package smoke
проверяет manifest, entry point, capabilities и embedded certificate. Это не
закрывает T070/T071/T063: trusted release signature, cabinet auth, hardware
WASAPI capture и clean-image evidence отсутствуют.

- [X] T072 [US1] Подключить `apps/windows/scripts/build-graf-aec3.ps1` к реально собираемой pinned WebRTC AEC3 static library, добавить native adapter и wire-up в `apps/windows/RecApp/AppMain.cpp`, чтобы `aecReady` становился true только после create/process smoke (FR-010, US1/AC2; implementation complete; VM build 440/440 and x64 app link passed).
- [X] T073 [US1] Добавить bounded worker-side normalizer actual WASAPI mix format → 48 kHz mono float через Media Foundation или другой approved native path, обновить readiness и synthetic coverage без работы в capture callback (FR-009, FR-018, US1/AC1; implementation and synthetic coverage complete; hardware matrix remains T071).
- [X] T074 [US1] Заменить hardcoded `microphonePermissionGranted = false` в `apps/windows/RecApp/AppMain.cpp` на Windows microphone privacy/endpoint preflight с metadata-safe recovery action и повторной проверкой перед Record (FR-008, FR-017, US1/AC3; implementation complete; privacy-denial hardware scenario remains T071).
- [X] T075 [US3] Подключить `DesktopUploadQueueService`, `DesktopHttpTransport` и `DesktopUploadRecoveryScheduler` к native local finalization/launch/wake lifecycle в `apps/windows/RecApp/AppMain.cpp`, чтобы saved v5 package сразу получал queue item и восстанавливался без WebView route (FR-013–FR-014, US3/AC1–AC3; implementation and contract smoke complete; authenticated end-to-end upload remains T071).
- [X] T076 [US2] Перенести в Windows parity-срез последнюю macOS cabinet-доработку: общий embedded profile menu, marker `data-graf-app-quit`, exact-origin/nonce-bound `request_app_quit`, native close lifecycle и server/contract tests (FR-002–FR-006, SC-002/006; completed in current dirty worktree).

## Phase 10b: Native parity convergence (2026-08-30)

- [X] T077 [US2] Убрать ошибочную зависимость кабинета от MSIX identity: WebView2 получает user-scoped профиль в `apps/windows/RecApp/Web/WebView2Host.*`, сохраняет native download dialog и обновляет in-memory auth callback после успешного document boundary; runtime/package evidence остаётся в T071.
- [X] T078 [US1] Добавить Windows-native parity surfaces в `apps/windows/RecApp/AppMain.cpp` и `apps/windows/RecApp/Shell/WindowsTray.*`: верхний persistent indicator, tray Stop/open/quit, WinUI settings, permission onboarding и dynamic custody status.
- [X] T079 [US2] Исправить exact route classification в `apps/windows/RecApp/Web/WebViewRoutePolicy.cpp` и добавить regressions для meeting share/deletion-report и slash в query; portable contract evidence зафиксирована в quickstart.

## Phase 11: Closeout — evidence and final review

### Повторное сведение с master от 2026-09-06

Исторические `[X]` выше подтверждают только указанные там прежние этапы.
Новые расхождения покрыты следующими открытыми задачами до финального closeout.

Текущий срез T081/T082: скрытая подготовка существующего CompactOverlay и
проверка его показа перед фоновым стартом; перенос слежения за принятой
авто-записью в `MeetingDetection/AutomaticRecordingPolicy.*` с порогами
свежести/отсутствия/потери доказательств 2/15/600 секунд. Сначала расширить
`Tests/GrafWindowsPackageTests/AutomaticRecordingSmokeTests.cpp`, затем удалить
заменённые поля и ветви `AppMain.cpp`. US5/AC4–6; каталог/миграция предпочтений
и настоящая аппаратная встреча остаются незакрытыми частями T082/T084.

Продолжение T082, US5/AC7–9: сначала дополнить
`Tests/GrafWindowsCoreTests/VerifiedTargetPolicyTests.cpp`, затем разделить
постоянный targetKey и точный identityKey в `MeetingDetection/VerifiedTargetRegistry.*`,
`AutomaticRecordingPolicy.*`, `WindowsTargetDetector.cpp` и вызовах AppMain.
В существующий реестр добавить только подтверждённую Teams-запись; проверить
формат V2, единственную строку на продукт, сохранение всех режимов при обновлении,
отказ подменённому ключу/хешу и строгую идентичность слежения. Полный каталог,
реальные встречи и остальные версии/архитектуры всё ещё входят в T082/T084.

- [X] T080 [US2] Восстановить реальный WebView2 lifecycle, безопасный код ошибки, повторный запуск и навигацию в `apps/windows/RecApp/Web/WebView2Host.*` и `apps/windows/RecApp/Shell/CabinetWindow.*`; добавить regressions и проверить installed Runtime + offline/retry (FR-003–006/020, SC-001/006). Состояние на 2026-09-17: жизненный цикл, безопасный код отказа, повтор и навигация реализованы; добавлены регрессии `Tests/GrafWindowsContractTests/WebView2HostLifecycleTests.cpp` (переносимая полоса 22/22), закрепляющие состояние `closed`, цель повтора, отказ запрещённым и внешним адресам, устойчивость к исключению в обработчике и запрет действий вне состояния `ready`. В ВМ проверены установленный Runtime `153.0.4234.32` и поведение при недоступном источнике: приложение живо, профиль WebView2 создан и переиспользован, отчётов WER нет. Осталось: нажатие «Повторить загрузку» в живом интерфейсе — дерево автоматизации WinUI 3 на стенде отдаёт только окно и кнопки заголовка, поэтому нужна ручная приёмка. Подробности в `validation-2026-09-17.md`. Дополнено 2026-09-18 (оформление): живая проверка окна в двух системных темах нашла два дефекта — кнопки и текст оболочки брали цвета из системной темы, а тема кабинета не доходила до окна на старте. Исправлено: единый набор кистей в двух темах по значениям кабинета, рецепт кнопок и текста оболочки, чтение `data-theme` у страницы после рукопожатия, явный `prefers-color-scheme` кабинета. Проверено снимками (светлая и тёмная системные темы), портируемая полоса 27/27, сборка и установка пакета. Дополнено 2026-09-18: проверены две дополнительные возможности увидеть содержимое страницы, обе закрыты по объективной причине. Принудительная доступность (`WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--force-renderer-accessibility`) дерево не меняет: содержимое WebView2 в него не попадает. Отладочный порт WebView2 для пакетного приложения не работает (WebView2 не читает переменные среды упакованных приложений), а запуск «россыпью» завершается сразу. Зато снимок настоящего окна подтверждает, что пакетное приложение рисует нативную оболочку вместе с кабинетом («Мои встречи», «Поиск встреч», тёмное оформление). Нажатие «Повторить загрузку» остаётся за ручной приёмкой: кнопка живёт в содержимом кабинета. Инвентарь нативной части снят точно: три безымянных панели и четыре кнопки — «Назад в кабинете» (выключена), «Вперёд в кабинете» (выключена), «Открыть кабинет» (включена), «Встречи» (включена). Все четыре вызваны через UIA: ошибок нет, приложение живо, состояния не меняются, потому что история на старте пуста. Сценарий без сети (перенаправление `rec.2brain.pro` на `127.0.0.1` в каталоге хостов) дерево не меняет: экран отказа и его повтор находятся внутри веб-содержимого. Дополнено 2026-09-18 (живой клик): прежний вывод «кнопка живёт в содержимом кабинета» неверен — экран восстановления нативный, он виден на снимке всего окна, и кнопка «Повторить загрузку» нажата по координатам. Порядок: hosts → `127.0.0.1`, перезапуск, снимок экрана отказа (окно 1080×620 логических точек); затем hosts восстановлен, нажатие в центре кнопки (274, 580), ожидание 22 с — кабинет открылся в том же окне («Мои встречи», календарь, список записей, панель «Запись»). Снимки: `graf-offline-true.png` sha256 `64bcbf4763ea0221cfd6cd80c37164c1bba0ee05aa2af0c9d33f9ea78046c7e0`, `graf-after-retry.png` sha256 `0ffffa8de3437c1527face18b3fc97f169d165020edb7143037f1ebe6d2f19ec`; файл hosts очищен и проверен. Вместе с этим исправлены два дефекта оформления, найденных на снимках: размер окна задавался в физических пикселях (на экране с масштабом панель управления обрезалась) — теперь размер в логических точках ставится при первой активации и центрируется; акцентная кнопка и шкалы брали системный акцент Windows — добавлена кисть `AccentFillColorDefaultBrush` и рецепт акцентной кнопки. Осталось открытым: ручная приёмка на физическом x64-компьютере и работа под входом в аккаунт (T081/T082). Закрыто 2026-09-18: живая проверка без сети и с повтором загрузки выполнена в ВМ — приложение показало собственную поверхность с безопасным кодом отказа и рабочей панелью записи, а после возврата сети «Повторить загрузку» вернуло кабинет без перезапуска (`graf-r32-webview-offline.png`, `graf-r32-webview-retry.png`). Живой сценарий падения процесса WebView2 остаётся непроверенным.
- [X] T081 [P] [US1] Довести нативные окна и действия до текущей macOS версии: читаемые настройки, двустороннее сворачивание, навигация, микрофон, состояния с таймером и пауза/продолжение/остановка, recovery и очередь без статических заглушек — сверено по доказательствам раундов 25, 26, 31–36. Действия кабинета проверены живьём: переключение оформления (раунды 31, 34), меню учётной записи, а в раунде 38 — действие панели, открывающее нативное окно настроек. Сверка и доказательства: `specs/200-windows-desktop-app/validation-2026-09-17.md`, раздел раунда 38.
- [X] T082 [P] [US5] Перенести локальную трёхрежимную автозапись Constitution 7 в `apps/windows/RecApp/MeetingDetection/`, `apps/windows/RecApp/Shell/AutomaticRecordingPrompt.*` и соответствующие `apps/windows/Tests/`; подключить подтверждённый Windows detector и prompt к shell после T081, сохранить countdown/remember/negative cases (FR-016, SC-007). В совместном с T081 срезе удалить отменённые `recordingPolicyAllowed`/`consentSatisfied`, мёртвые reason/copy в `Permissions/WindowsReadinessGate.*` и `Contracts/WindowsDesktopContracts.h`; до изменения кода скорректировать тесты технических отказов и проверить все позиционные инициализации. Правки AppMain выполнять последовательно с T081. Состояние на 2026-09-17: отменённые поля и мёртвые причины удалены, `targetKey` и `identityKey` разделены, автозапись подключена к оболочке (выбор режима, условия, отсчёт, `AutomaticRecordingPrompt::view`); в упакованном приложении проверен отрицательный случай — за 90 секунд без активного подтверждённого источника запись не началась, приложение устойчиво. Осталось: положительный случай настоящей встречи, полный каталог приложений и миграция предпочтений. Дополнено 2026-09-18: живая проверка каталога и настроек упирается в отсутствие входа в аккаунт на стенде; содержимое страницы не читается ни деревом доступности, ни отладочным портом. Снимок окна показывает, что кабинет рисуется и тёмное оформление применяется. Дополнено 2026-09-18 (раунд 26): окно «Настройки GRAF» проверено живьём — у «Для всех приложений» и у «Microsoft Teams» стоит «Спрашивать», рядом пояснение про 8 секунд и «Запомнить выбор». Само поведение (обнаружение встречи → вопрос → отсчёт → запоминание) требует живого обнаружения встречи и остаётся открытым. Дополнено 2026-09-18 (раунд 37): настройки трёх режимов проверены живьём — список «Всегда»/«Спрашивать»/«Никогда», отдельная настройка для Teams, выбор сохраняется между открытиями окна. Живое срабатывание упирается в намеренное свойство: определитель доверяет только подписанному процессу (отпечатки файла и издателя), поэтому нужен настоящий Teams или Zoom в машине. Доказательства: `specs/200-windows-desktop-app/validation-2026-09-17.md`, раздел раунда 37. Дополнено 2026-09-18 (раунд 41): в машину поставлен Яндекс Телемост (2.42.4.9707, подпись YANDEX LLC), его точные хеши внесены второй записью каталога с ключом `yandex_telemost` из общего продуктового каталога; настройки показывают новую строку. Тогда же найдена настоящая причина паузы автозаписи: согласие на микрофон для упакованного приложения стояло в положении `Prompt`; после выдачи согласия панель пишет «Ожидаем встречу». Живого срабатывания нет: Teams требует входа, а окно Телемоста в этой машине не рисуется (x64-приложение под ARM64 через эмуляцию). Подробности в `validation-2026-09-17.md`, раздел раунда 41. Продолжение того же раунда: живая встреча в машине получена — приложение встречи создало комнату и держало активный микрофон (журнал: 48 кГц, `ConferenceSession`, качество `EXCELLENT`), но участник был один, поэтому потока воспроизведения не было и GRAF приглашение **не** показал. Это правильное поведение: определитель требует одновременно захвата и воспроизведения у проверенного процесса, и микрофон сам по себе встречей не считается. Для положительного случая в комнате должен говорить второй участник (второе устройство или веб-клиент с микрофоном; последнее отправило бы звук из комнаты на сторонний сервис, поэтому без разрешения владельца не выполняется). Дополнено 2026-09-19 (раунд 50): **положительный случай получен живьём**. В машине развёрнуто окно приложения Yandex Telemost, приложение вошло в комнату и держало оба потока; GRAF обнаружил встречу сам — в дереве доступности его окна появилось уведомление с обратным отсчётом («через 8 секунд», счётчик `0:06`) и кнопка «Открыть приложение GRAF». Запись началась **без нажатия** «Начать запись»: в режиме «Спрашивать» она стартует сама через 8 секунд, как и описано в настройках. В `%LOCALAPPDATA%\GRAF\recordings\` появился пакет `0ABCBDA5-9312-4DE6-B3A8-6B68F156EA39`: `schema_version=local-recording-manifest.v5`, `capture_status=degraded`, `capture_reason_code=clock_discontinuity`, `duration_ms=6430`, `trusted_prefix_frames=643`, медиа 205 804 байта `sha256=70b938f0…`, воспроизведение 79 262 байта `sha256=19624984…`. Каталог проверенных приложений закрыт двумя подписанными записями (`microsoft_teams_new`, `yandex_telemost`) — теми же ключами, что и в общем продуктовом каталоге; миграция предпочтений не нужна, потому что на Windows это первая версия и мигрировать нечего. Машинная граница (`degraded` / `clock_discontinuity`) записана в раунде 45 и относится к захвату, а не к срабатыванию. Согласие на микрофон было переведено в `Deny` до начала записи, тестовый пакет удалён после записи фактов, файлы владельца не трогались. Подробности: `validation-2026-09-17.md`, раздел раунда 50.
- [ ] T083 [P] [US3] Проверить и исправить несовместимость Windows upload/auth/bridge с актуальным master в `apps/windows/RecApp/Upload/`, `apps/windows/RecApp/Web/` и `apps/windows/Tests/GrafWindowsContractTests/`, не меняя server business logic; записать matrix в `specs/200-windows-desktop-app/parity-matrix.md` (FR-003/005/006/011/013/014/022, SC-005/006). Состояние на 2026-09-17: сверка с master выполнена и записана в `parity-matrix.md`, раздел «Проверка 2026-09-17». Корневая причина — master-коммит `977310d1a` (F262): схема очереди, мост удаления и серверные API жизненного цикла. Найдено двенадцать расхождений; порядок исправлений и минимальные правки записаны. Исправления внесены частично. Закрыт R3: `decodeSyncState` распознаёт уже принятую ревизию по `meeting.status` (`ingested_pending_processing`, `degraded`) с нормализацией регистра и пробелов, поэтому потерянный ответ `finalize` больше не порождает вторую сессию для неизменяемой ревизии. Закрыт R4: транспорт читает серверный класс повтора `custody.retry_class` и очередь действует по нему — `paused_until_user_action` переводит строку в `needsAuth`, `paused_until_admin_action` и `not_retryable` в новое состояние `blocked` без автоматических попыток с явной отправкой владельцем, `terminal` в карантин. Диапазон чтения реестра расширен без сдвига прежних значений, интерфейс показывает причину остановки. Регрессии в `DesktopUploadRecoveryTests.cpp`; портируемая полоса 22/22, полоса приложения собрана. Закрыт R5 в части идентификатора встречи: он сохраняется в реестре очереди, принимается один раз и передаётся кабинету, поэтому серверная строка замещает локальную, а не показывается рядом с ней. Закрыт R6: писатель пакета сохраняет время начала и окончания записи и смещение часового пояса в манифесте, читатель проверяет их и отбрасывает невозможную пару, транспорт отправляет `title`, `title_source`, `started_at`, `ended_at` и `recording_display_timezone_offset_minutes` в теле `POST /api/v1/meetings` — в тех же условиях, что и macOS. Заголовок строится из местного времени начала записи, источник `generic`. Поля манифеста добавлены как необязательные, поэтому пакеты прежних сборок остаются читаемыми и просто не сообщают время. `calendar_match_attempt_id` не отправляется: интеграция с календарём исключена из объёма Feature 200 (`spec.md:296`). Регрессии в `ContractFixtures.cpp` (`createMeetingBody` — точные байты тела) и `V5LocalRecordingWriterTests.cpp`; портируемая полоса 22/22, полоса приложения собрана. Дополнено 2026-09-18: закрыта часть строки R5, выводимая из локального пакета. Строка получает время начала в ISO-8601, префикс заголовка «Запись », длительность всей сессии и признак частичной записи, поэтому кабинет сам форматирует дату в часовом поясе читателя, а прежние пакеты без времени по-прежнему показывают «На этом компьютере». Соответствие полей проверено против `EmbeddedCabinetLocalRecordingRow` и `cabinet.js`: у macOS 16 полей, у Windows стало 13. Остаются R1, R2, R8, R9, R10, R11 и R12, а также `localDeletionPending`, `deletionIsLocalOnly` и `progressPercent` в строке R5 — порядок и минимальные правки записаны в `parity-matrix.md`. Дополнено 2026-09-18: R7 закрыт, кроме строки про `/desktop/settings/meeting-detection` — она решается вместе с R2. Кабинет снова открывает страницы уведомлений и удалений (раньше это были мёртвые ссылки: колокольчик уведомлений и переход к удалениям), а ссылка поддержки `mailto:` передаётся почтовой программе. Адрес при этом проверяется: один адрес, без темы, копий и вложений. `/api/v1/notifications/{id}/read` остаётся вне списка маршрутов осознанно: кабинет обращается к нему через `fetch`, а не переходом документа. До появления настоящей серверной операции мост удаления R1 включать нельзя: это было бы фиктивным подтверждением. Дополнено 2026-09-18: закрыта часть R10 — ответ 429 с заголовком `Retry-After` больше не превращается в немедленный повтор. Транспорт читает заголовок, планировщик держит паузу и не начинает попытку раньше срока, а строка остаётся в состоянии `retry` с причиной `rate_limited` без расхода лимита автоповторов: ожидание, которого потребовал сервер, не должно приближать запись к исчерпанию бюджета. Нечитаемое значение даёт 60 секунд, как в macOS, пауза длиннее суток не удерживается, а 408, 5xx и сетевой сбой идут прежним путём. Осталось чтение `X-GRAF-Auth-Expires-At`: ему нужно место в реестре очереди, которое появится вместе с R9. Регрессия `testRateLimitPause` в `DesktopUploadRecoveryTests.cpp`. Дополнено 2026-09-18: закрыт R12 — подтверждение аккаунта больше не повторяется на каждую попытку отправки. Оболочка подтверждает текущего пользователя и рабочее пространство через `GET /api/v1/auth/me` для текущей сессии и передаёт этот снимок в полёт, а транспорт использует его вместо нового запроса; смена токена сессии стирает снимок до начала любой отправки. Снимок не является полномочием сам по себе: он должен описывать настоящий аккаунт и совпадать с рабочим пространством, с которым едет, иначе отправка блокируется, а проверка совпадения владельца перед отправкой осталась на месте. Регрессия `testConfirmedIdentitySnapshot` считает запросы и проверяет порядок «сначала пространство, потом `/auth/me`» для первой проверки. Осталось чтение `X-GRAF-Auth-Expires-At` вместе с R9. Дополнено 2026-09-18: закрыт R10 — приложение читает срок сессии, который сервер называет в `X-GRAF-Auth-Expires-At`, и переписывает им срок cookie кабинета, как это делает macOS. Заголовок принимается тем же правилом (только цифры), срок доходит от рабочего полёта до потока владельца и ставится на ту же cookie `__Host-twobrain_rec_owner_session`, из которой приложение берёт токен. Переписывание происходит только при трёх условиях: токен есть, значение cookie всё ещё равно этому токену, срок в будущем — иначе старый ответ откатил бы уже продлённую сессию назад. Место в реестре очереди, о котором говорила матрица, не понадобилось: macOS тоже нигде не хранит этот срок, его хранит cookie. Ошибка переписывания не показывается пользователю. Регрессии: `WebView2HostLifecycleTests.cpp` (правило переписывания cookie) и `testSessionDeadlineHeader` в `DesktopUploadRecoveryTests.cpp` (разбор значения: только цифры, отказ на знаках, дроби, экспоненте и слишком длинном значении). Портируемая полоса 26/26, полоса приложения и полоса пакета пройдены, установленный пакет содержит строку `X-GRAF-Auth-Expires-At`. Последняя сборка: `sha256=D858D51F71A620A384DD1D05BA0BED7923AF2E9F00F79E5E72D341F138307746`, установка и запуск `hr=0x00000000`. Дополнено 2026-09-18: закрыта часть R8 — ворота протокола удаления, область запроса и чтение жизненного цикла. Перед любой мутацией транспорт читает `GET /api/v1/desktop/notification-context` и требует `recording_deletion_protocol_version == 1`: иначе клиент не отличит старый сервер, который молча игнорирует заголовки ожидаемого аккаунта, а нечитаемая квитанция пришла бы уже после удаления. Область передаётся заголовками `X-Graf-Expected-Actor` и `X-Graf-Expected-Workspace`, и запрос не уходит вовсе, если область не описывает настоящий аккаунт или сессии нет. `deletion-requests` для локальной записи и встречи и `recordings/lifecycle` собраны из точного контракта сервера: одна проверенная часть пути, литерал подтверждения `Delete this meeting everywhere GRAF controls.`, `extra="forbid"`, от 1 до 100 целей. Разбор ответов строгий: непонятное состояние, неизвестная цель или неподтверждённая квитанция отвергаются целиком, а не частично. Регрессия `DesktopDeletionProtocolTests.cpp`; портируемая полоса 23/23. Осталось в R8: `local-purge-tasks` (создание, список, подтверждение), затем мост R1 — версия моста не выставляется раньше настоящей серверной операции. Дополнено 2026-09-18: закрыта вторая часть R8 — контракт задач очистки локальных копий. Клиент адресует задачу по встрече (`/api/v1/desktop/meetings/{id}/local-purge-task`, без тела), читает список (`/api/v1/desktop/local-purge-tasks`) и подтверждает по идентификатору задачи; понимаются только типы и состояния, которые сервер действительно присылает, а одна непригодная задача отвергает весь список. Подтверждение несёт код доказательства из словаря клиента и говорит, что удалось доказать, а не что запрос отправлен. `ack_url` из ответа не используется как адрес: путь строится из проверенного идентификатора задачи (сознательно строже macOS). Найденная регрессией ошибка — кабинетный префикс вместо `/api/v1/desktop/meetings/` — исправлена до сборки приложения. Остался поток: сопоставление задач со строками очереди, очистка и подтверждение, затем мост R1. Версия моста не выставляется раньше настоящей серверной операции. Дополнено 2026-09-18: закрыта часть R9 — схема реестра очереди. Каждая строка получила отметку времени `updated_at_ms`, у документа появилась своя отметка, а запросы удаления живут в `deletion_operations`: серверное удаление не имеет локального пакета, за который можно было бы зацепиться, поэтому переживает перезапуск только в реестре. Запрос хранится один раз на цель и аккаунт, его имя выводится из цели и аккаунта, поэтому повтор после перезапуска — та же операция для сервера и ничего не удаляет дважды. Принятие удаления записывается только с квитанцией, назвавшей именно эту цель, а состояние монотонно: принятое удаление может стать только подтверждённым, и поздний сбой не возвращает запись в список. Реестры `v2` по-прежнему читаются и обновляются при первой же записи. Проверено в ВМ на настоящем реестре: приложение подняло существующий файл из одиннадцати строк и перезаписало его как `v3`, не потеряв ни строки. Регрессия `DesktopDeletionLedgerTests.cpp`; портируемая полоса 24/24. Дополнено 2026-09-18: закрыт R9 — отпечаток сервера пишется в строку реестра и читается после перезапуска. Строка хранит идентификатор принятой медиаревизии, идентификатор сессии загрузки, состояние встречи, состояние обработки и состояние ревизии; каждое значение проверяется перед записью, поэтому один негодный ответ не портит файл, а прежнее значение строки остаётся. Снимок заменяется новым целиком: он описывает то, что сервер держит сейчас. Поля объявлены последними, поэтому старые реестры читаются как прежде, а позиционные инициализаторы в тестах сохранили смысл. Проверено на настоящем реестре в ВМ: реестр версии 2 мигрирован установленным приложением в версию 3 со всеми новыми полями, исходные одиннадцать строк восстановлены после проверки. Конфликт и срок хранения остаются вне строки осознанно: конфликт приходит серверным классом повтора и превращается в `blocked` или `needsAuth` с причиной, а локальные копии удаляются только по задаче сервера. Регрессия в `DesktopUploadQueueV2Tests.cpp`; портируемая полоса 26/26. Дополнено 2026-09-18: закрыт R1 в части моста — кабинет может попросить приложение удалить выбранные записи, и это тот же запрос, который принимает macOS: версия 1, действие `deleteSelection`, идентификатор запроса в форме UUID, от одной до ста целей, без повторов, встречи только как UUID, локальные строки только те, которые приложение само предлагает удалять. Цель локальной записи берётся из каталога, который знает сервер, а не из идентификатора строки, которую показал кабинет. Ворота страницы повторяют macOS: список встреч принимает любой выбор, страница встречи — только эту встречу или одни локальные копии, общая встреча считается одной встречей, прочие страницы поверхностью удаления не являются. Ответ уходит только на ту страницу, которая спросила. Мост при этом ещё не выставлен странице: сценарий объявляет версию 1 только тогда, когда у приложения есть обработчик выбора, а его пока нет — иначе страница встречи отказалась бы от работающей веб-формы ради несуществующего исполнителя. Найденная проверкой ошибка: ворота требовали вид маршрута «одна встреча», из-за чего список встреч отверг бы любой выбор. Остался исполнитель: сохранить запросы в реестре R9, отправить транспортом с областью запроса и воротами R8, посчитать принятые, ожидающие и отклонённые, ответить странице и включить обработчик. Дополнено 2026-09-18: R1 закрыт целиком — исполнитель готов и включён, поэтому версия моста появилась в выпуске. Проход устроен в три фазы, потому что реестр очереди пишется только из потока владельца окна: выбор сохраняется на этом потоке, отправляется рабочим потоком без доступа к реестру, а ответы записываются снова на потоке владельца. Перед первой отправкой читается контекст уведомлений, и без объявленной поддержки `recording_deletion_protocol_version == 1` ни один запрос не уходит: старый сервер игнорирует заголовки области, а нечитаемая квитанция пришла бы уже после удаления. `saved` означает, что запросы durable, и никогда — что что-то удалено; принятым считается только запрос, названный квитанцией, а ответ читается обратно из фаз реестра. Счётчик попыток растёт при записи ответа, а не при планировании, поэтому сбой сети не сжигает расписание повторов у неотправленных запросов. Проход продолжается только на двух ответах про саму цель (`403 deletion_forbidden`, `404 meeting_not_found`), а сеть, истёкшая сессия, ограничение частоты и обновление сервера останавливают его: это одно и то же для всех запросов аккаунта. Копия, о которой сервер не знает, удаляется локально без запроса, а ответ `meeting_deletion`, назвавший локальную копию, подтверждает просьбу о ней и учит строку встрече — как `RecordingDeletionReceipt.matches` в macOS. Найдены и исправлены два дефекта: `decodeDeletionReceipt` не читал `meeting_id` у отмены копии, из-за чего встреча из ответа терялась, и правило общего сбоя останавливало проход на `403`, то есть отказ одной цели отменял остальные. Регрессии: девять наборов в `DesktopDeletionLedgerTests.cpp` (ворота, сохранение и отправка, обе цели, нечитаемый ответ, отказ и общий сбой, отказ до сети, `Retry-After`, локальная копия без сервера, проверка аккаунта и адреса) и чтение `meeting_id` с отрицательным `deletion_epoch` в `DesktopDeletionProtocolTests.cpp`; портируемая полоса 25/25, полоса приложения собрана. Дополнено 2026-09-18: закрыт R2 — страницы настроек отвечают кабинету. Страницы кабинета разговаривают с приложением так, как это устроено в macOS (`window.webkit.messageHandlers.<handler>.postMessage` возвращает обещание, ответ приходит телом `{version: 1, ...}`), и в WebView2 такого моста не было: обе страницы ждали ответ пятнадцать секунд и печатали «Не удалось загрузить настройки этого Mac». Теперь сценарий-переходник выставляет `window.webkit.messageHandlers`, при загрузке страницы настроек приложение отдаёт ей рукопожатие `connect(nonce)`, а запрос принимается только на своём маршруте и только со своим обработчиком. Правила автозаписи читаются и пишутся через то же хранилище, что у нативного окна настроек (`AutomaticRecordingPolicy`), поэтому две поверхности не расходятся; словарь правил общий с реестром (`always`, `ask`, `never`). Страница уведомлений получает правду о платформе (`canEdit: false`, нулевые настройки и причину): местных напоминаний о встречах в Windows нет, и обещать их было бы ложью. Строка `/desktop/settings/meeting-detection` остаётся расхождением осознанно: сервер такой страницы не отдаёт, а у Windows есть работающая нативная страница определения встреч. Регрессия в `NativeSettingsBridgeTests.cpp`. Дополнено 2026-09-18: закрыт R11 — тема кабинета решает оформление нативных окон. Сервер отдаёт выбранную тему в `<html data-theme>`, страница настроек меняет её на месте, и приложение теперь узнаёт её тем же объявлением, что macOS (`grafAppAppearance`): принимаются ровно `light`, `dark` и `system`, а `ElementTheme::Dark` в четырёх местах заменён на тему в силе. За страницей следует системная часть оформления — меню, диалоги, элементы управления, — а собственные цвета оболочки остаются утверждёнными тёмными токенами: у macOS оболочка тоже фиксированная, от темы зависит только системная часть, и выдумывать светлые токены значило бы менять макет без утверждённого образца. До объявления страницы оформление системное, как и в macOS; окна, созданные позже, берут тему в силе. Регрессия в `WebView2HostLifecycleTests.cpp` — принимаются три значения, отвергаются пустое, другой регистр, `high-contrast` и мусор. Дополнено 2026-09-18: закрыта оставшаяся часть R5 — кабинет получает удаления в работе и признак скрытых записей тем же вызовом, что и macOS (`update(rows, operations, recoveryRequired)`), а строка — `localDeletionPending` и `deletionIsLocalOnly`. До этого страница получала только строки, поэтому панель «Удаления» с состоянием сохранённого запроса и уведомление о скрытых записях не появлялись никогда. Фазы передаются именами реестра, причины ожидания переводятся в словарь страницы, цель — в форму перечисления, которую читает страница; ссылка на отчёт появляется только когда встречу назвала квитанция. `deletionIsLocalOnly` выводится из того же правила, по которому действует исполнитель удаления, поэтому диалог обещает ровно то, что приложение сделает. `localDeletionPending` показывает строку как незавершённую очистку, и удаление, прерванное между записью намерения и «Корзиной», доводится до конца в обычном проходе восстановления — иначе обещание «повторим автоматически» было бы неправдой. `recoveryRequired` на Windows всегда `false`: строки не скрываются, а показываются с причиной. Осталось `progressPercent`, который кабинет не читает. Регрессии — два набора в `DesktopDeletionLedgerTests.cpp` и словарь причин в `DesktopDeletionProtocolTests.cpp`; портируемая полоса 25/25. Дополнено 2026-09-18: закрыта третья часть R8 — выполнение задач очистки локальных копий. Задача сопоставляется со строками очереди только по идентификатору встречи, который вернул сервер, и удаляются лишь те копии, которые сервер уже считает своими (`uploaded`): незавершённая отправка не уничтожается, а ждёт. Файлы уходят тем же безопасным путём, что и подтверждённое пользователем удаление (проверка каталога внутри хранилища, отсутствие второго владельца пути, запись намерения в реестр до операции ОС, перенос в Корзину), но с другим доказательством — `serverRequestedPurge`, которое не может прийти из меню. Тип задачи, который клиент не может проверить (`purge_local_exports`, `confirm_local_expiry`), не трогает файлы и честно отвечает `failed` / `local_purge_unverified`: это то же правило, по которому из порта уже удаляли фиктивные подтверждения удаления. Достижимы три состояния проверки — `deleted`, `failed` и `unverified`; `tombstoned` и `cryptographicallyUnrecoverable` в порт не переносятся, потому что строка уходит вместе с копией, а локальные буферы не шифруются. Доказанное удаление записывается в реестр (`purge_acknowledgements`) до отправки ответа, поэтому потерянный ответ не превращает выполненную очистку в неудачу, когда сервер спросит снова; записываются только доказанные удаления, иначе неудача заморозила бы копию. Проход идёт в рабочем потоке по сети и на потоке владельца по файлам и реестру, запускается раз в минуту и сразу после принятого удаления; встречи с подтверждённым удалением без задачи запрашиваются адресно. Расхождение с macOS: macOS отвечает от терминальной строки, которую оставляет в очереди, а Windows хранит запись об ответе. Регрессии — семь наборов в `DesktopDeletionLedgerTests.cpp`; портируемая полоса 25/25, полоса приложения собрана, установленный пакет содержит `local-purge-tasks`, `purge_local_buffers`, `purge_acknowledgements`, `local_artifacts_deleted` и `local_purge_unverified`, запуск из пакета `hr=0x00000000`, процесс жив 30 секунд, `responding=True`.
- [X] T098 [P] Починить живое переключение оформления: смена темы внутри кабинета меняет страницу, но не оболочку — панель записи, рельс, панель инструментов и заголовок окна остаются прежними, пока не нажата перезагрузка. Мост `app_appearance` объявлен и в macOS, и в Windows; нужно найти, почему при живом изменении `data-theme` объявление не доходит, и закрыть расхождение. Доказательства: `specs/200-windows-desktop-app/validation-2026-09-17.md`, раздел раунда 30. Закрыто 2026-09-18: причина — объявление `app_appearance` не входило в список разрешённых команд моста, поэтому проверка конверта отбрасывала его как `commandDenied`; добавлено в `isAllowedWebCommand`, покрыто проверкой конверта, живая смена темы в обе стороны снята (`graf-r31-theme-live-light.png`, `graf-r31-theme-live-dark.png`).
- [X] T084 [US2] После T080–T083 собрать и запустить Windows приложение, пройти сценарии из актуального spec.md и `specs/200-windows-desktop-app/quickstart.md`, сохранить безопасные результаты в `specs/200-windows-desktop-app/validation-2026-09-06.md`, обновить `changes/unreleased/F200.yaml`; не закрывать непроверенные auth/hardware/signing сценарии (SC-001–010). Ручной `--run-unmuted` и повторный `--run` прошли Record/Pause/Resume/WebView reload/Stop до `saved_local`; auth/upload, hardware, signing и SC-003 оставлены открытыми.

- [ ] T063 После T067/T070/T071/T072/T073/T074/T075 выполнить полный `specs/200-windows-desktop-app/quickstart.md`, Windows x64 hardware/package evidence и `infra/scripts/ci-local.sh --fast`; зафиксировать exact SHA, skipped ARM64 lane и known limitations. Состояние на 2026-09-18: выполнимая часть зафиксирована. Точка отсчёта `4b25d6cd2745b89da7a44910d848b2cefc313230`; плановые серверные тесты для этого diff (`test_settings_ui_contract.py`, `test_settings_view_models.py`) — 36 passed; тесты управления репозиторием — 735 passed, 16 skipped; полосы Windows (портируемая 26/26, приложение, пакет) пройдены, пакет установлен и запускается. Диагностическая полоса `infra/scripts/ci-local.sh --focused` проходит: `ci_focused_result=pass scope=working_tree_diagnostic coverage=partial`, те же 36 плановых тестов. `--plan` показывает `dirty_worktree=true`, `next_gate=governance-fast_then_release-full`. Сам `--fast` доказательств не связывает и отвечает `ambiguous` / `fail` с причиной `dirty_worktree`: он отказывается привязывать доказательство к состоянию, которое нельзя назвать точным, пока изменения Feature 200 не закоммичены. Значит, ворота нужно запустить после согласованного коммита, и до этого момента задача остаётся открытой. `scripts/check_spec_kit_governance.py` сообщает о расхождении окружения: установлен `specify v1.0.4` вместо ожидаемого замком `v1.0.7`; это не связано с Feature 200. Аппаратная матрица и кабинет под входом (T080/T081/T082, SC-001/SC-003) не выполнялись: нужен физический x64-компьютер с двумя реальными источниками звука и аккаунт для входа. Виртуальная машина даёт только эмуляцию ARM64 с x64-приложением и кабинет без входа. Подробности в `validation-2026-09-17.md`. Дополнено 2026-09-18 (коммит и полоса): работа закоммичена в `4f8127615d7f86bcff702d657086a691106b1b59`, дерево чистое, и `infra/scripts/ci-local.sh --fast` впервые связал доказательство с точным коммитом: `ci_lane requested=fast effective=fast components=server,infra,docs,unknown coverage=partial next_gate=full_before_release`, доказательство `.dev/ci-evidence/ci-fast-4f8127615d7f-f513a6f0ebf8.json`. Проверки процесса пройдены (`development-process: OK feature=repository-only`, `changelog-fragments: OK`, `legacy-impact: OK`). Итог `fail` по единственной внешней причине: `spec-kit-governance` сообщает `doctor found specify v1.0.4, expected v1.0.7` (замок проекта ожидает `spec_kit.version = v1.0.7`, ref `fe1d00e3ccaf495880aaf90fb0e17679e82f065b`; установлен `v1.0.4`, ref `cb610277fdea781fcfa83d20522c2db37c94068d`, путь `~/.local/share/uv/tools/specify-cli`). Штатное исправление — `speckit-bootstrap . --frozen` без `--skip-cli-update`; это правка окружения вне репозитория и оставлена на решение владельца. Дополнено 2026-09-18 (раунд 41): владелец выбрал глобальный `specify`, и проверка показала, что расхождение окружения уже устранено — установлен `specify 1.0.7` из замка, `speckit-bootstrap . --doctor --frozen` отвечает 0, governance отвечает OK. Полоса `infra/scripts/ci-local.sh --fast` впервые прошла и связала доказательство с точным коммитом `ee72b36e08c6`: `ci_local_result=pass`, файл `.dev/ci-evidence/ci-fast-ee72b36e08c6-748d481025cc.json`. Остаётся единственный пункт — Windows x64 hardware evidence: он отложен владельцем вместе с T071 до физического компьютера x64, поэтому задача остаётся открытой. Дополнено 2026-09-19 (раунд 49): полоса `infra/scripts/ci-local.sh --fast` пройдена на замороженном дереве `49e21207ee7c` с итоговой сводкой паритета: `ci_local_result=pass mode=fast`, доказательство `.dev/ci-evidence/ci-fast-49e21207ee7c-9b323f1f6165.json`, `next_gate=full_before_release`. Сводка паритета по задачам с указанием доказательств добавлена в `parity-matrix.md`. Единственный открытый пункт остаётся неизменным: аппаратные доказательства Windows x64, отложенные владельцем вместе с T071.
- [X] T064 Провести финальный review `specs/200-windows-desktop-app/checklists/requirements.md`, `audio-capture.md`, `advanced-routing.md`, `security.md`, `ux.md`, `plan.md` и `tasks.md`; review 2026-08-29: 104/104 checklist items complete, T070/T071/T063 остаются открытыми до signed MSIX/clean-image и hardware/authenticated-cabinet evidence; deploy/release не запускать без отдельного approval.

## Phase 12: Convergence

- [X] T085 [US1] CRITICAL: исправить общую шкалу двух источников в `apps/windows/RecApp/Audio/ClockMapper.*`, `AudioNormalizer.*`, `RecordingAudioTimeline.*` и `WasapiCaptureWorker.cpp` per FR-009/FR-018/SC-003, plan: Audio pipeline (partial). Сначала воспроизвести независимые device origins, сдвиг начала источников, округлённые метки при ±100 ppm, краткое колебание, переменный размер пакетов, startup/midstream discontinuity и противоречие count/device delta в существующих `Tests/GrafWindowsCoreTests/`. Использовать QPC в 100-нс единицах для общей шкалы, отделить погрешность метки от устойчивого дрейфа, реализовать только обоснованную коррекцию в пределах 48 кадров по правилам macOS; недостоверные метки, смена устройства и невосстановимый разрыв по-прежнему прекращают нормальный сегмент. До реализации уточнить контракт и провести независимую проверку требований/analyze; после — portable/native tests и отдельную реальную проверку T084. Не заменять 60-минутную SC-003 коротким запуском VM. Реализованы bounded dispatch queue и `GetNextPacketSize`; portable/native 20/20 и ручной Windows-прогон PASS. SC-003 остаётся в T063.

Продолжение T085/T081 по контракту §5: ограниченная подготовка первого пакета
и точная безопасная диагностика через существующие
`Capture/WindowsCaptureSessionController.*`, `Diagnostics/MetadataSafeDiagnostics.*`
и `AppMain.cpp`. Отбрасывание учитывается, не меняет общий origin и не
ослабляет дальнейшие clock/count/flag gates. Тесты — существующие
`CaptureFaultStateTests`, `AudioNormalizerTests`, `WindowsDiagnosticsRedactionTests`.

Проверка startup-среза 2026-09-07: код/review и portable20/native20/ASan+UBSan4
прошли; первая попытка настоящего приложения после успешного отбрасывания
первого пакета отказала с render clock_drift / microphone sample_count_mismatch.
Эта запись историческая и дополнена последующим bounded-dispatch прогоном:
`--run-unmuted` и `--run` прошли до `saved_local`; тихий режим без пригодного
источника ожидаемо завершился fail-closed. Техническая часть T085 закрыта,
а SC-003 и аппаратные/пакетные ворота остаются в T063/T070/T071.
Evidence: последний раздел `validation-2026-09-06.md`.

## Phase 13: Сведение с master от 2026-09-17 (Windows parity)

Ветка Feature 200 отстала от master на 68 коммитов; сведение выполнено коммитом
`4b25d6cd2`. Всё, что master добавил в macOS-приложении, должно появиться и в
Windows-приложении, иначе «полная копия под Windows» неполна. Серверные фичи
(F266, F267, F268, F270) приходят через кабинет на WebView и отдельной нативной
работы не требуют. Задачи ниже закрываются только с evidence в
`specs/200-windows-desktop-app/`.

- [X] T086 [US1] Реализовать порог короткой записи F6796 в Windows: 30 секунд канонического аудио, отмена сохранения только при нормальной остановке, сохранение фрагмента при прерывании и сбое захвата, пассивное уведомление без прав на системные уведомления и подметание недоделанной очистки. Файлы: `apps/windows/RecApp/Contracts/WindowsDesktopContracts.h`, `Recording/V5LocalRecordingWriter.*`, `Upload/DesktopUploadQueueService.*`, `Capture/WindowsCaptureSessionController.*`, `Shell/RecordingNoticePresenter.*`, `AppMain.cpp`, тест `Tests/GrafWindowsPackageTests/ShortRecordingThresholdTests.cpp`. Порог выводится из 10-мс канонического кадра: 30 с = 3 000 кадров; выражение его в сырых отсчётах отвергало бы любую запись. Проверено в ВМ: portable 21/21 PASS, `GrafWindowsApp.exe` собирается.
- [ ] T087 [US2] Перенести жизненный цикл удаления записи F262 в Windows: удаление из кабинета, из очереди и из локального хранилища как одна операция с повторяемым результатом, без осиротевших каталогов и без воскрешения удалённой записи при восстановлении очереди. Файлы: `apps/windows/RecApp/Upload/DesktopLocalPurgeService.*`, `Upload/DesktopUploadQueueService.*`, `Web/WebViewRoutePolicy.*`, `AppMain.cpp`, тесты удаления. Дополнено 2026-09-19 (раунд 42): живые инварианты очереди и хранилища проверены — 12 записей очереди против 12 каталогов, совпадение один к одному, осиротевших каталогов 0, реестр удалений (`deletion_operations`, `purge_acknowledgements`) есть и пуст, у всех записей `attempts=0`. Не проверено живьём: само удаление из кабинета до конца — реестр пуст, потому что ни одна запись ещё не удалялась. Доказательства — в `validation-2026-09-17.md`, раздел раунда 42. Дополнено 2026-09-19 (раунд 43): найдена и исправлена причина, по которой удаление из кабинета не доходило до приложения — команды `native_settings` и `delete_selection` отсутствовали в списке разрешённых команд моста (`WebViewBridge::isAllowedWebCommand`), поэтому отбрасывались с `validation-rejected`. После правки журнал моста показывает `accepted native_settings`; сам путь «строка кабинета → задача очистки → локальное хранилище» живьём ещё не пройден из-за отсутствия кнопки удаления в строке. Доказательства — в `validation-2026-09-17.md`, раздел раунда 43. Дополнено 2026-09-19 (раунд 44): живьём открыт отчёт об удалении в кабинете Windows — жизненный цикл `active purge complete`, состояния файлов под контролем GRAF (два `purged`, три `purge requested`); найдены действия строки локальной записи (отметка выбора и красная корзина появляются после взаимодействия со строкой). Локальное подтверждение очистки всё ещё пусто: короткая ручная запись пакета не оставила, и это правильно — сработало правило T086 (F6796) о пороге короткой записи при нормальной остановке; для проверки удаления нужна запись длиннее порога. Удалять записи владельца ради проверки не стал. Доказательства — `validation-2026-09-17.md`, раздел раунда 44. Дополнено 2026-09-19 (раунд 45): новая локальная запись в этой машине сейчас не создаётся — приложение честно отвечает «Не удалось сохранить запись: системный звук недоступен» и ничего не сохраняет. При этом среда в принципе работает: два более ранних пакета лежат с `capture_status="normal"` и длительностью 9880 и 9600 мс. Объяснение «устройство простаивало» отброшено: заход на 45 секунд без постороннего звука дал тот же отказ. Точную причину можно назвать на физическом x64 — отложенный гейт T071. Путь удаления на своих данных поэтому не пройден; команда удаления проверку моста уже проходит, отчёт об удалении открывается. Дополнено 2026-09-19 (раунд 51): точная причина, по которой локальный путь не пройден. Запрет доступа к микрофону **отключает запись целиком**: панель пишет «Не удалось сохранить запись…», показывает «Разрешите доступ к микрофону в настройках Windows» и кнопку «Разрешить микрофон», строка автозаписи сообщает «Автозапись приостановлена», кнопка начала записи не отвечает. Это правильное поведение — приложение не подменяет отсутствующий источник тишиной, — но оно означает, что свою локальную запись для проверки очистки получить нельзя без разрешения на микрофон, а оно записало бы звук комнаты владельца. Разрешение ради теста не включалось; согласие возвращено в `Allow`, каталог пакетов не изменён (13 пакетов, файлы владельца не тронуты). Подробности: `validation-2026-09-17.md`, раздел раунда 51.
- [ ] T088 [US2] Перенести сохранение сессии приложения и аккаунта F6795/F6794 в Windows: сессия и выбранный аккаунт переживают перезапуск, выход очищает ровно своё, повторный вход не создаёт вторую сессию. Файлы: `apps/windows/RecApp/AppMain.cpp`, `Upload/DesktopApiClient.*`, `Storage/AtomicFileStore.*`, тесты. Дополнено 2026-09-19 (раунд 42): сессия и аккаунт проверены живьём — после переустановки пакета и перезапуска кабинет открылся со встречами аккаунта без повторного входа. Доказательства — в `validation-2026-09-17.md`, раздел раунда 42. Уточнение 2026-11-12: в существующем `Web/WebView2Host.*` и account lifecycle обеспечить результат bridge §6: оба DOM storage actual profile/origin очищены до принятой reload/new-account publication, старые capabilities отозваны немедленно, error/unknown/stale не success; сохранить регрессии T118/T121. API/реализация выбираются отдельно после gate.
- [X] T089 [P] [US2] Перенести управление уведомлениями F249 в Windows: пользователь может выключить уведомления, выключенное состояние переживает перезапуск и не ломает запись. Файлы: `apps/windows/RecApp/Shell/`, `AppMain.cpp`, настройки, тесты. Дополнено 2026-09-19 (раунд 42): живьём переключатель уведомлений в интерфейсе машины не найден, подтверждение остаётся на модульных тестах — это записано как граница в `parity-matrix.md`. Дополнено 2026-09-19 (раунд 48): исправлено в оболочке Windows — общая серверная страница больше не называет Windows «Маком»: слова приводятся к платформе, кнопка системных настроек скрыта (у этой страницы на Windows нет системного разрешения, которое она могла бы открыть). Серверная копия не трогалась, поэтому macOS не меняется. Правка покрыта проверкой `testTheSharedSettingsPageStopsClaimingToBeAMac`; полосы сборки, пакета и установки прошли. Граница: исправленный текст глазами на живой машине не перепроверен — боковой список разделов настроек не отзывается на щелчки по координатам (пять попыток, три набора координат), при этом щелчки по содержимому той же страницы работают. Дополнено 2026-09-19 (раунд 52): страница уведомлений открыта живьём, и она показала **обратное** записанному в раунде 48 — правка слов и кнопки на живой странице **не действует**: видно «На этом Mac» и кнопку «Настройки macOS», хотя честный ответ платформы («Windows: напоминания о встречах в приложении не поддерживаются») на месте, то есть оболочка и мост работают. Исключены исходники (в зеркале правка есть), сборка (портируемая полоса 30/30 с проверкой строки из собранного кода) и пакет (`sha256=0EB6DF6C…`, установлен, запущен). Под подозрением способ установки оболочки: скрипт ставится `ExecuteScriptAsync` после завершения навигации, а не `AddScriptToExecuteOnDocumentCreated`, поэтому к моменту установки `DOMContentLoaded` может быть позади, а `htmx:afterSwap` на этой странице больше не случается. Надёжная установка и проверка — следующий круг. Заодно найдена причина прежних неудач с навигацией: окно приложения смещается между запусками, а список разделов лежит у левого края окна (значки на `x≈250` при окне `180,9`). Подробности: `validation-2026-09-17.md`, раздел раунда 52. Дополнено 2026-09-19 (раунд 53): правка слов запускается теперь надёжно — сразу, на `DOMContentLoaded`, на подстановке `htmx` и ещё дважды по времени, замена обёрнута в `try/catch`, а отчёт о запуске уходит в тот же канал, что и запросы страницы, с числами в имени команды (хозяин пишет её в `bridge.log`). Портируемая полоса — 30/30. Главное: найдено, что промежуточная папка пакета (`Installer\out\x64\Release\Core`) лежала в дереве двухдневной давности, а охранник свежести сравнивал время MSIX со временем приложения, а не содержимое пакета. Сборочный сценарий пакета теперь удаляет и промежуточную копию; проверено, что в новом MSIX лежит файл **19.09 04:09 с правкой** (`MSIX_HAS_DIAG`, `MSIX_HAS_BODY`). Остаётся последнее звено: установка поверх версии `0.1.0.0` могла не заменять двоичные файлы, поэтому следующий круг ставит пакет после удаления прежнего — это решающая проверка. Подробности: `validation-2026-09-17.md`, раздел раунда 53. Закрыто 2026-09-19 (раунд 54): обе части правки подтверждены живьём после **чистой** установки (удаление, затем пакет `sha256=96B27500…`, `installed=0.1.0.0 signature=Valid`, запуск `pid=13296 responding=True`) — на странице «Уведомления» видно «На этом компьютере», кнопки «Настройки macOS» нет, честный ответ платформы на месте. Причина прежних неудач: пакет нёс старый двоичный файл (промежуточная папка упаковки не обновлялась, а охранник свежести сравнивал время MSIX со временем приложения, а не содержимое пакета). Проверять на версии `0.1.0.0` поверх прежней нельзя — нужна чистая установка. Доказательства: `validation-2026-09-17.md`, раздел раунда 54.
- [X] T099 [P] Довести оформление нативных окон до конца: заголовки окон, окно настроек и меню значка в области уведомлений совпадают с оформлением кабинета в обеих темах; живое переключение темы проверено с журналами обеих сторон. Причина расхождения раунда 33 — отключённая сеть при переключении: кабинет не сохранил настройку и не объявил тему. Доказательства: `specs/200-windows-desktop-app/validation-2026-09-17.md`, раздел раунда 34. Не снято живьём: окно записи и окно автозаписи (появляются только при записи и срабатывании автозаписи), их оформление задаётся тем же кодом.
- [X] T100 [P] Проверить живьём возврат окна из значка области уведомлений: закрытие окна скрывает его, приложение остаётся в значке, щелчок по значку возвращает то же окно (в журнале приложения `tray-open`, в перечислении окон `visible`). Значок в этой машине лежит в переполнении области уведомлений. Доказательства: `specs/200-windows-desktop-app/validation-2026-09-17.md`, раздел раунда 36.
- [X] T090 [P] [US1] Довести настройки, токены оформления и пользовательское время до текущего macOS: единый список выбора F6793, упрощение интерфейса F255, токены F240 и пользовательское время F252. Входит в срез T081 по `apps/windows/RecApp/AppMain.cpp`; сначала расширить тесты, затем удалить статические заглушки. Дополнено 2026-09-19 (раунд 42): живьём видны три режима автозаписи («Всегда», «Спрашивать», «Никогда»), отдельные строки приложений и местное время в кабинете; мост оформления подтверждён строками журналов `accepted app_appearance` и `received #F5F6F8 announced=system dark=0`. Доказательства — в `validation-2026-09-17.md`, раздел раунда 42. Дополнено 2026-09-19 (раунд 47): три темы проверены живьём вместе с нативной панелью и заголовком окна; «Системная» следует теме машины. Закрыто 2026-09-19 (раунд 54): статических заглушек в `AppMain.cpp` не осталось — проверено поиском (`stub`, «заглушк», `Placeholder`): единственное совпадение — пояснение к значку приложения и `PlaceholderText` у списка выбора, то есть подсказка интерфейса, а не заглушка. Живая проверка: три режима автозаписи, отдельные строки приложений, местное время в кабинете, три темы вместе с нативной панелью и заголовком окна (раунды 42 и 47), мост оформления подтверждён строками журналов `accepted app_appearance` и `received #F5F6F8 announced=system dark=0`. Доказательства: `validation-2026-09-17.md`, разделы раундов 42, 47 и 54.
- [X] T091 [P] [US3] Перенести мост настроек встроенного кабинета F264 в Windows и сверить совместимость моста загрузки, авторизации и кабинета с master, записав matrix в `specs/200-windows-desktop-app/parity-matrix.md`. Не менять серверную бизнес-логику. Расширяет T083. Дополнено 2026-09-19 (раунд 42): мост настроек кабинета проверен живьём по журналам (`bridge.log`, `appearance.log`); matrix обновлена в `parity-matrix.md`, раздел живых проверок раунда 42. Дополнено 2026-09-19 (раунд 43): живая проверка вскрыла мёртвую ветку моста — `native_settings` и `delete_selection` не были разрешены в конверте, поэтому страницы настроек кабинета не работали вовсе. Исправлено, проверки расширены, журнал моста подтверждает `accepted native_settings`. Осталось: маковский текст страницы уведомлений на Windows (общая серверная копия) — нужно решение владельца. Дополнено 2026-09-19 (раунд 47): живая смена темы проверена целиком — «Светлая», «Тёмная» и «Системная» меняют и кабинет, и нативную панель, то есть объявление оформления действительно доходит из страницы до оболочки. Там же подтверждён путь восстановления WebView2: после отказа процесса обозревателя кабинет показал честное сообщение «Не удалось открыть кабинет … browser-process · 0x80004005» и кнопку «Повторить загрузку», которая восстановила кабинет без перезапуска приложения. Закрыто 2026-09-19 (раунд 54): последний открытый пункт — маковский текст страницы уведомлений — решён и подтверждён живьём: оболочка приводит слова и убирает кнопку «Настройки macOS», общая серверная страница и macOS не меняются. Проверено после **чистой** установки: «На этом компьютере», кнопки нет, честный ответ платформы на месте (пакет `sha256=96B27500…`, запуск `pid=13296 responding=True`). Ранее подтверждены: мёртвая ветка моста исправлена (`native_settings`, `delete_selection`), живая смена трёх тем, путь восстановления WebView2, матрица — в `parity-matrix.md`. Доказательства: `validation-2026-09-17.md`, разделы раундов 42, 43, 47 и 54.
- [X] T092 [US2] Выяснить и устранить причину, по которой установленное из MSIX приложение завершается до точки входа: под идентичностью пакета процесс живёт около 54 мс и возвращает код 0, `wWinMain` не вызывается, при этом тот же файл вне пакета работает. Причина: `RecApp/GrafWindowsApp.vcxproj` задавал `WindowsPackageType=None`, то есть собирал приложение как распакованное для Windows App SDK; в образ вкомпоновывался загрузчик рантайма (`MddBootstrapAutoInitializer.obj`, импорт `Microsoft.WindowsAppRuntime.Bootstrap.dll`), который запускается из статического инициализатора до `wWinMain` и внутри пакета не может разрешить рантайм. Исправление: `WindowsPackageType` берётся из `GrafWindowsPackageType`, а `.wapproj` передаёт `MSIX` через `AdditionalProperties`; распакованная полоса остаётся на `None`. Файлы: `apps/windows/RecApp/GrafWindowsApp.vcxproj`, `Installer/GrafWindows.Package.wapproj`. Проверено в ВМ: импорта загрузчика в полезной нагрузке пакета нет, установка `STATUS: Ok`, приложение из пакета запускается и держит окно `GRAF` все 20 с наблюдения, распакованная сборка после пересборки тоже запускается. Доказательства — в `specs/200-windows-desktop-app/validation-2026-09-17.md`, раздел T092.
- [X] T093 [P] [US2] Закрыть зависимость распространяемого пакета Visual C++ в MSIX: в манифест добавлена зависимость `Microsoft.VCLibs.140.00.UWPDesktop`; до правки установленный пакет объявлял только `Microsoft.WindowsAppRuntime.2`, после — обе платформы, установка и запуск проверены. Пакет `sha256=0B1BBCB7…`. Доказательства: `specs/200-windows-desktop-app/validation-2026-09-17.md`, раздел раунда 40.

Дополнено 2026-09-18 (раунд 25): приложение больше не считает запрет доступа к
микрофону исправным состоянием. Согласие читается по имени семейства пакетов,
запись не начинается без доступа, у каждой причины отказа свой текст, а отказ
микрофона ограничивает запись вместо её обрыва. Доказательства: раздел «Раунд 25»
в `validation-2026-09-17.md`, портируемая полоса 30/30, живые снимки панели
«Запись» и системных настроек. Открыто: живое подтверждение ограниченной записи
и поведение при отказе только системного звука — нужен физический компьютер
(T071), в ВМ оба источника нерабочие.

## Phase 14: Convergence — gaps after the latest Windows parity slice

- [ ] T094 [US1] Разобрать свежий отказ реальной записи на текущем исходном срезе в `apps/windows/RecApp/Audio/WasapiCaptureWorker.*`, `Audio/ClockMapper.*`, `Capture/WindowsCaptureSessionController.*` и `specs/200-windows-desktop-app/validation-2026-09-17.md`: добавить только metadata-only trace для каждого wake/packet (`GetNextPacketSize`, `GetBuffer`, QPC/device position, flags, `ReleaseBuffer`, `IAudioClock` HRESULT/position/frequency), сопоставить его с exact Windows package SHA и устранить подтверждённую причину `capture_status=normal`/`capture_reason_code=none` без принятия произвольных разрывов и без wall-clock padding per FR-009/FR-018, SC-003 (partial, HIGH).
- [ ] T095 [US1] Закрепить полный порядок завершения захвата в `apps/windows/RecApp/Capture/WindowsCaptureSessionController.*`, `apps/windows/RecApp/Audio/WasapiCaptureWorker.*`, `apps/windows/RecApp/Audio/RecordingAudioTimeline.*` и `apps/windows/RecApp/AppMain.cpp`: добавить типизированный FIFO EOS/источник-завершение после последнего принятого блока, закрытие timeline до writer/finalizer, bounded dispatcher drain и ровно одну финализацию; не использовать пустой `AudioBatch` как маркер и не ослаблять строгий отказ микрофона per US1/AC2, FR-009/FR-010, plan: Audio pipeline (partial, HIGH).
- [ ] T096 [US1] Добавить и выполнить регрессии в `apps/windows/Tests/GrafWindowsCoreTests/`, `apps/windows/Tests/GrafWindowsPackageTests/` и `apps/windows/scripts/validate-audio-contract.ps1` для повторного `IAudioClock::GetPosition`, реального `AUDCLNT_BUFFERFLAGS_SILENT`, строгих микрофонных разрывов, границ очереди, EOS/dispatcher/finalizer ordering и отказа sink; если будет одобрен sparse render watermark, покрыть его отдельным типом с bounded interval coverage, deterministic overlap policy и запретом synthetic microphone coverage per FR-009/FR-010/FR-018, SC-003 (missing, HIGH).
- [ ] T097 [US2] Провести свежую приёмку текущего установленного MSIX после правок `apps/server/src/twobrain_rec_server/cabinet/static/cabinet/cabinet.css` и `apps/windows/RecApp/Web/NativeSettingsBridge.cpp`: подтвердить боковое открытие меню `Вид` на 1080×620/узком окне, отсутствие обеих неработающих Windows-кнопок уведомлений и сохранение macOS-поведения; связать результат с точным package SHA и обновить `validation-2026-09-17.md`/`parity-matrix.md` per FR-002, FR-015, SC-002, SC-009 (partial, MEDIUM). Уточнение 2026-11-12: на точном установленном MSIX принять матрицу Stop desktop contract §8 и T108/T110 с keyboard/AX и indicator readiness независимо от enabled Stop; сохранить T1251080×620/DPI/workarea и все прежние критерии.

В T097 исправить доступные имена «Вид», «Решение проблем»,
«Документация» и вариантов темы в общем CSS: декоративные стрелки
и галочка остаются видимыми, а состояния раскрытия и выбора передаются
прежними свойствами. Сначала регрессия и сравнение
в WebView2 и WebKit, затем проверка клавиатуры и дикторов в двух
установленных приложениях по Quickstart §5. FR-002, SC-002, SC-009;
сценарий и задача GitHub остаются общими с приёмкой меню.

В T097 отдельно исправить цвет подписи акцентных кнопок Windows,
включая «Остановить запись» в индикаторе. Приёмка включает сохранение
обновления кистей при переходе между контрастными палитрами. Сначала
независимое ревью требований и регрессия двух палитр, затем нативная
и установленная приёмка по Quickstart §5. FR-002, SC-009.

T123 владеет исправлением жизненного цикла и записи экспорта. T097
сохраняет приёмку точного установленного пакета по Quickstart §11:
выбор и отмена, сохранение или конфликт, смена окна и доступность
в GRAF Windows и Mac дополняют исходные проверки меню и уведомлений.
T097 остаётся открытой.

## Traceability addendum (2026-09-20)

Этот короткий addendum не переписывает историческую таблицу трассировки выше.
Он связывает последнюю append-only convergence-фазу с её источниками:

| Task | Источник требования/решения |
| --- | --- |
| T094 | US1, FR-009, FR-018, SC-003 |
| T095 | US1, FR-009, FR-010, план: Audio pipeline |
| T096 | US1, FR-009, FR-010, FR-018, SC-003 |
| T097 | US2, FR-002, FR-015, SC-002, SC-009 |
| T098 | US2, FR-002, SC-002, план: живое оформление кабинета |
| T099 | US2, SC-002, SC-009, план: оформление нативных окон |
| T100 | US2, SC-002, SC-009, план: возврат окна из области уведомлений |

## Phase 15: Convergence — полный паритет текущего macOS (2026-09-26)

Проверенный срез: `166fa8be0304c1d21f822286c9827151f995fde4`, включая master
`f5cca687a06dc57ad6ccbef840a0be897eaa6336`. Это продолжение FR-002/SC-002,
не замена незакрытой аппаратной и сквозной приёмки. Задачи T094–T097 остаются
открыты. Сначала T101; T102 и T103 выполняются последовательно в общем host;
T104 включает T105 в общий presenter. T106 не должен задерживать вход.

Актуальная цель US2 заменяет историческое ограничение двумя командами в Phase4:
FR-006/bridge§5 разрешают пять typed-команд request_app_quit/local_recording/
app_appearance/native_settings/delete_selection с отдельными проверками.
Ответы — native_ready, bounded local_recordings/operations/recoveryRequired,
typed replies настроек/удаления. Старые task IDs/отметки не переписываются.
Ссылки на queue v2 означают историческое имя файла; текущая схема v3 с чтением v2.

- [ ] T101 [US1] Запретить успешную сборку приложения/MSIX без настоящего закреплённого AEC3 в `apps/windows/RecApp/GrafWindowsApp.vcxproj` и `scripts/build-graf-aec3.ps1`; проверить pin, архитектуру, ошибки инструментов, отключение дополнительной обработки как в Mac и реальный native reverse-before-microphone вызов установленного EXE. Собрать и установить свежий пакет, записать package/EXE SHA и факт готовности записи; не считать fake/portable tests доказательством наличия backend. Связь с T094–T096, FR-009/FR-010/FR-020, SC-001/SC-003 (contradicts, CRITICAL).
- [ ] T102 [US3] Перенести ограниченную платёжную сессию текущего Mac в `Web/WebViewRoutePolicy.*`, `Web/WebView2Host.*` с тестами policy/host: billing → разрешённый provider → HTTPS bank/frame/popup → cabinet, предел 15 минут, завершение на ошибке/возврате; ни одного native bridge/cookie extraction на внешней странице. Неподтверждённый начальный host, схема, просроченная сессия и подмена frame отвергаются. FR-002/FR-005/FR-006, SC-002 (partial, HIGH).
- [ ] T103 [US3] Сохранить интерактивные auth HTML-ошибки 400/429 и разрешённые delivery-error формы, а также безопасное место возврата после входа (billing, meeting detail) в `Web/WebView2Host.*`/route policy. Не повторять POST оплаты, не открывать внешний next, не выдавать auth страницам native authority; genuine cabinet 5xx остаётся отказом. Добавить тесты response/recovery, выполнить живую проверку входа без раскрытия учётных данных. FR-002/FR-005/FR-006, SC-002 (partial, HIGH).
- [ ] T104 [US2] Реализовать местные напоминания F274: сохраняемые настройки и read/update/test в `Web/NativeSettingsBridge.*`, нативная карточка в `Shell/`, подключение проверенного account/calendar context в `AppMain.cpp`. Повторно проверять событие перед действием, исключать повторные напоминания/вторую запись, очищать account-bound состояние при выходе; показывать независимо от системного разрешения, закрывать через min(120 секунд, начало встречи), тест — через 6 секунд без поглощения настоящего события. Покрыть перенос/отмену встречи, смену аккаунта, перезапуск и отсутствие сети. FR-002/FR-006/FR-015/FR-021, SC-002/SC-009 (missing, HIGH).
  Уточнение 2026-11-08, тот же T104 / #7281: отдельно от карточки F277
  перенести подсказку панели записи, учитывающую `record_prompt_state`
  и `record_prompt_due_at`, включая пересечение встреч и три значения
  решения о контексте. Порядок: A — контракт и переносимый выбор кандидатов;
  B — нативная панель, повторная проверка действия, защищённое сохранение
  решения и штатное серверное сопоставление; затем приёмка обеих поверхностей.
  B2c: подтвердить принятие явного решения через существующую сверку
  записи, затем подключить защищённый повтор отправки и панель. Приёмка
  подтверждения: потеря ответа создания, просроченная или чужая попытка,
  другое устройство, удаление и прежний запрос без нового параметра.
  B2c.2: строгий маршрут создания, проверка атомарности и точного
  повтора, отказ старого маршрутизатора до записи. Подключение Windows
  с запретом обычного POST при ошибке остаётся отдельным срезом.
  B2c.3: две закрытые метки защищённой очереди v4 от резерва до
  восстановления или завершения; исчезновение журнала не разрешает
  обычную отправку. Перед включением панели проверить точный
  совместимый пакет отката при прерывании удаления до и после операции
  Windows; чтения очереди старым исходником для этого недостаточно.
  B2c.4: в `Upload/DesktopHttpTransport.*` и `DesktopUploadRecoveryTests.cpp`
  проверить точную квитанцию Windows и отличить её от отсутствия записи
  и неопределённого результата. До подключения строгого запроса и
  повтора ни один из исходов не открывает обычную отправку.
  B2c.5: в `Upload/DesktopHttpTransport.*` подключить B2c.4 к одному
  защищённому GET с проверкой исходных сервера, владельца, пространства
  и устройства; проверить запрос и отмену в `DesktopUploadRecoveryTests.cpp`,
  а фактическую границу WinHTTP — в `NativeCalendarJoinTransportTests.cpp`.
  B2c.6: добавить необязательное доказательство устройства текущей
  сессии в `api/auth.py`, передать его через подтверждённый снимок
  Windows в `DesktopHttpTransport` и проверить, что без него B2c.5
  не отправляет запрос, а обычная загрузка сохраняет старый путь.
  B2c.7: закрепить точные тело и ключ строгого создания, UUID попытки
  и срок в закрытом журнале с привязкой к исходному решению,
  устройству и ревизии. Проверить чтение в новом процессе, конфликт,
  повреждение и неподтверждённую публикацию до подключения сети.
  B2c.8: закрепить обязательность исходного пакета в защищённой
  очереди v4 без обычной отправки; проверить два порядка сбоя,
  закрытую строку после холодного открытия и сохранение локальных прав.
  [Проверки](quickstart.md#t104-нативная-подсказка-панели-записи).
  B2c.9: сетевой исполнитель в `DesktopHttpTransport.*` использует
  исходный запрос из B2c.8; только точное отсутствие разрешает один
  строгий POST до истечения срока, а продолжение — только по точной
  квитанции. Проверить последовательность, потерю ответа, срок,
  неизменность тела/ключа, отмену и отсутствие запасного POST.
  Подключение живого владельца и панели этим срезом не закрывается.

  B2c.10: владелец защищённой очереди закрепляет точный UUID встречи
  в закрытой строке v4 после перепроверки исходной области и журнала.
  Обычные отправка и повтор POST закрыты; проверить оба исхода
  публикации и запрет при удалении по UUID встречи. Подключение к
  рабочему расписанию, очистка журнала и передача аудио остаются открыты.

  B2c.11: закрепить UUID актуальной ревизии при создании сеанса
  и проверить его на устройстве-владельце до передачи аудио.
  Проверить смену ревизии после квитанции, чужое устройство,
  повтор после потери ответа, диапазоны и совместимость старого запроса.

  B2c.12: связать строгий POST с обязательным GET в клиенте Windows.
  Проверить повтор с тем же ключом после потери ответа, закрытие при
  отказе проверки и отсутствие запасной обычной отправки.

  B2c.13: сохранять признак строгого сеанса в БД и повторять допуск
  до приёма части и перед её публикацией под блокировкой. Проверить
  отказ для обычного сеанса и гонку смены ревизии. Включать запись
  новой строгой части только после готовности обоих совместимых
  очистителей и выпуска протокола B2c.14b.

  B2c.14: перепроверять допуск при успешном завершении и DEGRADED;
  сохранить одночастный B2c.14a. Для B2c.14b изолировать пробные
  объекты части и составной дорожки, закреплять ID до передачи байтов
  и атомарно передавать только `pending + settled` после позднего
  допуска. При неполной сверке после восстановления блокировать
  успех обоих путей очистки даже при пустом журнале. До включения
  строгого писателя проверить обновление, откат и
  [матрицу отказов](quickstart.md#t104b2c14-завершение-после-отзыва-допуска).
  B2c.14b, управляемый запуск после сбоя: в `infra/scripts/cd-remote.sh`,
  `release-images.py` и `cd-remote-runtime.sh` связать подготовку и
  принятие исправления с обычным выпускным допуском, журналом запуска
  и проверкой готовности без миграции или замены хранилищ. Добавить
  регрессии журнала, частичного запуска, обрыва, остановки и записи
  результата в `tests/governance/` и проверить одноразовый стенд по
  [Quickstart](quickstart.md#управляемый-запуск-исправления-t104).
  Строгий писатель остаётся закрыт до отдельной приёмки. T104 / #7281.

- [ ] T105 [US2] Привести `Shell/RecordingNoticePresenter.*` и `ShortRecordingThresholdTests.cpp` к общей карточке Mac: справа сверху, без захвата фокуса, 20 секунд для короткой записи, ручное закрытие и замена без стопки. Проверить границы срока и доступность клавиатурой; использовать presenter T104. FR-002/FR-015, SC-002/SC-009 (partial, MEDIUM).
- [ ] T106 [US3] Перенести F273 attribution handoff в Windows: валидировать только `grafrec://attribution`, сохранять один ограниченный по сроку набор разрешённых меток, использовать единый sign-in URL builder для первоначального/повторного входа; подключить штатную MSIX protocol activation без нового привилегированного моста. Пределы и 90 дней как в `ProductAttributionHandoff.swift`; malformed/expired/secret-like данные отклонять и не журналировать, неизвестную кампанию не объявлять известной; вход не зависит от аналитики. Тестировать parse/store/expiry/activation/recovery. FR-002/FR-005/FR-021, SC-002 (missing, MEDIUM).
- [ ] T107 [US3] Сохранять разрешённые постоянные причины отказа загрузки F275 в `Upload/DesktopHttpTransport.*`, `DesktopUploadQueueService.*` и проекции действий `AppMain.cpp`; `not_retryable` не допускает ручной requeue после перезапуска, но сохраняет чтение/удаление. Тестировать отказ create/part/finalize и restart; нормальный Windows v5 остаётся совместимым. FR-002/FR-013/FR-014, SC-002 (partial, MEDIUM).

## Phase 16: Convergence — устранение расхождений и итоговый паритет (2026-09-27)

Основание: проверка checkpoint `a9691d4d474d918f54493d55a3aba286c749b513`
и уточнение цели владельцем. Сверены 22 FR/10 SC, семь принципов constitution
и пять затронутых решений плана: lifecycle, представление платформы, tray,
фоновый фокус, обновление. Пять новых gaps: 3 contradicts/HIGH (T108–T110),
2 missing/MEDIUM (T111–T112); отсутствие новых constitution violations.
Напоминания offset/sound продолжаются в T104, popup — в T102, новая общая
визуальная приёмка — T097, полная доказательная матрица — T063/T071.
Эти открытые работы повторно не нумеруются и их критерии не сокращаются.

Сначала T108 и T109; T110/T111 идут после T108 в том же AppMain и не меняют
его параллельно. T112 и T102/T103 последовательно меняют WebView host. T104
может идти отдельно в модели/presenter до общей интеграции. Общие проверки
двух платформ описаны в quickstart §11 и остаются частью T097/T063.
Уточнение 2026-09-28: пользователь выбрал фактический GRAF Dev F277 на
`51bcff6b1abfdf2a01d59a7d3f00c831674c365c`. Для T104/T105 нормативен
`contracts/f277-notifications-parity.md`: единые компактные собственные карточки,
offset0/1/5, quiet, история≤50, notification v2, без системного канала/раннего
−15min показа. Эти критерии заменяют исторический двухканальный проект и сроки
карточки T104 выше, не добавляют дубли задач. T105 включает геометрию/доступность
общего presenter и повторный доступ к существенным результатам. T104 владеет
моделью/настройками/приоритетами/контекстом. T109 сохраняет адресную адаптацию
подписей, но canOpenSystemSettings не переносится в новый notification v2;
совместимость старого Mac относится к тексту, не к retired v1 протоколу.
Общие JS/templates F277 интегрируются после завершения T109. Старый draft
Scheduler не входит в сборку. Перед этой частью нужен повторный review/analyze
и сверка существующих issues #7281/#7282; T108–T111 сохраняют независимую область.

С этого раунда FR-006/bridge§5 добавляют шестой узкий intent request_app_update;
историческое описание пяти команд в Phase15 не является текущим allowlist.

- [ ] T108 [US1] Разделить закрытие окна и явный выход в `apps/windows/RecApp/AppMain.cpp` и минимальной тестируемой политике `Shell/`: крестик при рабочем трее скрывает главное окно без остановки текущей записи; при недоступном фоновом управлении сохраняет окно; Quit использует единственную bounded финализацию. Добавить регрессии idle/starting/recording/paused/finalizing, повторного закрытия, отсутствия трея и возврата той же сессии; проверить установленный MSIX с видимым Stop per FR-002/FR-004/FR-015, SC-002/SC-004 (contradicts, HIGH). Уточнение 2026-11-12: по desktop contract §8 Stop доступен в starting/recording/paused/degraded; stopping/finalizing видимы без enabled repeat Stop. Не приравнивать indicator readiness к enabled Stop; сохранить preparation cancellation/late READY, idempotence, actual drain/lease и отсутствие раннего Record.
- [ ] T109 [P] [US2] Заменить whole-body адаптацию `apps/windows/RecApp/Web/NativeSettingsBridge.cpp` явным маркером платформы в `WebView2Host.cpp`, адресными служебными подписями в общем `apps/server/src/twobrain_rec_server/cabinet/static/cabinet/cabinet.js` и соответствующих templates. Пользовательские названия/расшифровки/атрибуты неизменны; dynamic deletion, HTMX и canOpenSystemSettings корректны; старый Mac сохраняет поведение. Удалить TreeWalker/таймеры/старые тесты замен, добавить проверки Windows/Mac/старого Mac в Chromium/WebKit и нативный contract per FR-002/FR-003/FR-006/FR-022, SC-002/SC-006/SC-009 (contradicts, HIGH).
- [ ] T110 [US2] После T108 проверить и исправить фокус фоновой карточки и индикатора в `apps/windows/RecApp/AppMain.cpp`: показ не активирует GRAF и не меняет активное окно встречи; ручные действия и клавиатурный доступ к Stop сохранены. Один нативный F6 из оболочки и кабинета переводит фокус только на актуальную карточку/Stop; отложенный устаревший перевод отменяется. Покрыть automatic Ask/Always и manual Start, ошибки показа и повторное открытие, положительные и отрицательные сценарии F6 из quickstart §7. Проверить фокус на установленной сборке per FR-002/FR-015/FR-016, SC-002/SC-004/SC-009 (contradicts, HIGH). Уточнение 2026-11-12: ту же Stop-матрицу desktop contract §8 проверить на panel/strip/tray/indicator/keyboard/AX; выключенный repeat Stop не скрывает завершение и не ломает indicator readiness/fallback. Сохранить nonactivation/F6/stale focus; недоступный Stop не цель фокуса.
- [ ] T111 [US2] Добавить Start и Settings в `apps/windows/RecApp/Shell/WindowsTray.*`, подключить существующие действия `AppMain.cpp`, сохранять state/readiness gate и единственность записи. Регрессии состава/доступности меню и вызовов, живая проверка из скрытого главного окна, без дубля logic/UI per FR-002/FR-004/FR-015, SC-002/SC-009 (missing, MEDIUM).
- [ ] T112 [US2] Реализовать нативную проверку обновлений Windows в `apps/windows/RecApp/Shell/` с доверенным Package/App Installer источником и bounded UI; связать общий кабинет через узкий `request_app_update` в `Web/WebViewBridge.*`/`WebView2Host.*` и `AppMain.cpp`. Не принимать URL/пакеты из страницы, не устанавливать во время записи, не называть unknown актуальной версией. Проверить current/available/unavailable/error, stale callback, закрытие, nonce/route, явный нативный install, подпись и сохранность на тестовом подписанном канале; production feed не публиковать без release approval per FR-002/FR-005/FR-006/FR-020, SC-002/SC-006/SC-008 (missing, MEDIUM).

## Phase 17: Convergence — окончательный допуск автозаписи (2026-09-28)

Срез: текущий controller/policy/AppMain поверх a9691d4, сравнение поведения
F277 на 51bcff6b. Проверены FR-002/004/016, SC-002/004, решение нативного
допуска аудио и применимые принципы I/II/III/VI/VII; одно partial/HIGH.
Остальные открытые работы T001–T112 не дублируются. Windows до допуска
отбрасывает пакеты и не создаёт аудиофайл: Mac-схему manifest не переносим
без необходимости. Подтверждённый пробел — captureAccepted при starting,
за которым pollHealth открывает приём без повторной проверки решения.

- [ ] T113 [US1] Проверять окончательный допуск автоматического старта в `apps/windows/RecApp/Capture/WindowsCaptureSessionController.*`, `MeetingDetection/AutomaticRecordingPolicy.*` и `AppMain.cpp` непосредственно перед `starting → recording`/открытием приёма пакетов: решение относится к текущей сессии и поколению, цель/процесс/свежесть обнаружения/правило/готовность актуальны, отмена не принята. Не считать starting принятым стартом. Все пути pollHealth проходят один синхронный допуск; отказ завершает workers без writer append и без отправляемого пакета. Проверить задержанный второй worker со Stop/сменой правила/исчезновением или заменой процесса/устаревшим снимком; старое разрешение A не разрешает B, повтор не запускает дважды; после прерывания до допуска recovery и ручная отправка не вызывают transport; валидный старт/финализация/recovery сохраняются. Новое durable поле обязательно только если аудио допускается до окончательной проверки или появляется асинхронный промежуток: тогда pending/ошибка запрещают все upload/recovery пути. Выполнить автоматические регрессии и свежую проверку установленной сборки per FR-002/FR-004/FR-016, SC-002/SC-004, spec Session2026-09-28 / F277 FR-026–028 (partial, HIGH).

## Phase 18: Convergence — защита всей локальной цепочки (2026-10-01)

Самостоятельный high-risk срез хранения, отделённый от clock Phase0 по явному
решению владельца 2026-10-02. До собственных gates код не разрешён.
Проверены FR-012/013/014/022, SC-003/005/006/008, решения storage,
playback и migration в plan/research и принципы II/III/IV/VI. Полная F200
convergence не объявлена; прочие открытые задачи не дублируются.

| Пробел | Тип / важность | Проверенный источник | Оставшаяся работа |
| --- | --- | --- | --- |
| E1: encrypted-at-rest full pipeline отсутствует | missing / CRITICAL | FR-012; V5LocalRecordingWriter пишет canonical/WAV и AAC по URL, AtomicFileStore пишет открытые bytes | T116: подключить полный защищённый поток, а не только manifest |
| E2: combined storage/resource proof не закончен | partial / HIGH | plan: открытая Phase0; research: RQ30-H1 выбранный layout и арифметический proof | T114: проверить совместимость выбранного механизма и границы |
| E3: финальный format/authority/lifetime contract отсутствует | missing / HIGH | plan: Phase1 ещё не завершена; data-model/contracts не определяют защищённый format | T115: принять protocol и требования до кода |
| E4: restart-safe переход старого inventory отсутствует | missing / HIGH | FR-012/013/022; прямые file readers и существующие queue/deletion operations | T117: реализовать проверенный переход без потери старых данных |
| E5: сквозная приёмка защищённого installed клиента отсутствует | missing / HIGH | FR-012; SC-003/005/006/008; нынешние тесты не проверяют полный ciphertext-only путь | T118: доказать защиту, совместимость и отказы |

Итог: 5 находок (missing4/partial1; critical1/high4), 8 FR/SC, 3 решения
плана, 4 применимых принципа. Новая cryptographic-erasure гарантия не вводится.
T009/T022/T037/T038 остаются исторически выполненными в прежнем объёме;
их отметки не принимают полную редакцию FR-012. T083/T087/T088 и T094–T096
сохраняют своих владельцев. Это не повторная генерация прежних113 задач.

Порядок: T114 → T115 → independent checklist review → read-only analyze →
taskstoissues → T116 → T117 → T118. До завершения storage Phase0/Phase1 и
его gates T116–T118 **не исполняются**. Clock T094–T096 и календарный T119
не являются зависимостями реализации этого среза; их открытые проверки
по-прежнему блокируют общую приёмку Windows и выпуск, а не разработку хранения.
Analyze перед кодом проверяет весь storage-срез на отсутствие unresolved
CRITICAL/HIGH; остальные открытые срезы явно перечисляет отдельно, без выдачи
общего PASS. T114 — только disposable generated-data
исследование, T115 — документация, не новая product implementation. Нет [P]:
работы зависят друг от друга и затрагивают те же stream/queue boundaries.
Новые issues до принятия executable design не создавались; старые не закрыты.

Дополнение к исторической таблице Requirements traceability выше:

| Требование | Новое покрытие, не доказательство выполнения |
| --- | --- |
| FR-012 | T114–T118: полный encrypted-at-rest поток и переход старых копий |
| FR-013 | T114–T118: защищённая очередь, authority, quarantine и recovery |
| FR-014 | T115, T116, T118: исходные logical upload bytes/ranges |
| FR-022 | T115–T118: delete intent, pinned readers, подтверждённая очистка |
| SC-003 | T114, T116, T118: bounded IO/memory и неизменённые audio/resource gates |
| SC-005 | T115, T116, T117, T118: restart/reconcile и 100 циклов |
| SC-006 | T114, T115, T116, T118: key/content boundary и safe failures |
| SC-008 | T115, T117, T118: update/rollback и сохранность inventory |

Владельцы независимого storage-среза, сверены 2026-10-02:
[T115 — #7443](https://github.com/yshishenya/graf/issues/7443),
[T116 — #7444](https://github.com/yshishenya/graf/issues/7444),
[T117 — #7445](https://github.com/yshishenya/graf/issues/7445),
[T118 — #7446](https://github.com/yshishenya/graf/issues/7446).
Все issues открыты; связь не означает выполнение или приёмку реализации.

Поправка2026-10-03: владелец принял изменение detection-time при media ACK.
T115 переоткрывается для `contracts/windows-protected-packed-custody.md` и
согласованности spec/plan/data-model/quickstart; прежнее принятие v1 остаётся
историческим, но не принимает v2. Это reconciliation существующей задачи,
не повторная генерация/новый task ID. T116 использует новый media protocol
только после повторного scoped review/analyze, сначала wire/owner/tree tests
§14 quickstart; downstream versioned package/migration gates не считаются
пройденными по одному такому gate. T117/T118 и общая приёмка не сокращаются.

Уточнение T117 по откату: действующий [#7445](https://github.com/yshishenya/graf/issues/7445)
также требует, чтобы отказ настоящего старого reader не менял имена и
байты обоих защитных файлов и позволял холодный запуск новой версии.
См. [§8 контракта](contracts/windows-protected-local-custody.md),
[план](plan.md#t117--устойчивость-нового-карантина-очереди-к-откату) и
[приёмку](quickstart.md#t117--публикация-защитного-файла-и-откат).
Успешная публикация нового карантина не принимает ранее созданный
изменяемый карантин, полный T117, T118 или выпуск; порядок задач сохранён.

- [X] T114 [US3] Завершить ограниченное исследование RQ30-H1 в `specs/200-windows-desktop-app/research.md` и metadata-only validation: на disposable generated-data стенде проверить выбранные native user-scope DPAPI/256KiB immutable blocks/два protected indexes совместно с seek/rewrite IStream → IMFByteStream, AAC finalization и native playback/seek. Измерить combined IO, память, диск, короткий tail и Stop/fence; проверить partial block/index publish, key/integrity failure и сохранность последнего validated checkpoint. Bounds выбранного layout из research не заменяют runtime proof; SC-003 и 5s dispatcher drain не ослаблять. Не читать устройства, не мигрировать рабочие файлы и не вводить продуктовые классы. При неподтверждённом пути записать отказ и оставить Phase0 открытой; per FR-012/FR-013, SC-003/SC-006, plan: RQ30-H1 (partial, HIGH).
- [X] T115 [US3] После T114 определить окончательный защищённый protocol в `specs/200-windows-desktop-app/contracts/windows-protected-local-custody.md` и media поправке `contracts/windows-protected-packed-custody.md`, согласовать `data-model.md`, `plan.md` и `quickstart.md`: schema/version, explicit byte encoding, identity/block version/index generation/exact length/integrity, durable commit authority и ambiguous failure, ограниченные cache/IO/GC и pinned readers, callback/account/delete/shutdown fences, package/ledger migration intent и единственное restart-safe переключение. Для packed media определить continuous GuardOwner, проверенный delta ACK, обязательный cold full verify после ownership gap, fixed-head non-atomic publication, exact wire/structural diff и явно принятое время обнаружения старой порчи; v1 metadata no-rollback не ослаблять. Описать все временные media/metadata/quarantine пути, стандартного пользователя/offline/поддерживаемые редакции, запрет plaintext fallback и key-loss recovery claims, владеемый owner/expiry/removal trigger перехода старого reader. Сохранить logical v5 bytes/hash/ranges/UUID/delete intent, short-recording discard и прежние product limits; не объявлять исследовательские bounds доказанными. Получить независимую проверку затронутых reviewer-owned checklists и текущий analyze до taskstoissues/реализации; per FR-012/FR-013/FR-014/FR-022, SC-005/SC-006/SC-008, Constitution VI (design accepted 2026-10-03; round215 follow-up, HIGH).
- [X] T116 [US1] CRITICAL: только после T115 и обязательных gates подключить полный защищённый logical IO по принятому contract в `apps/windows/RecApp/Storage/`, `Recording/V5LocalRecordingWriter.*`, `Recording/LocalRecordingPackage.*`, `Storage/Sha256.*`, `Upload/DesktopUploadQueueService.*`, `Upload/DesktopHttpTransport.*` и существующем playback-пути `AppMain.cpp`. До дискового write защищены canonical temporary/WAV/AAC/manifest/recovery/queue/deletion/quarantine и atomic temporary bytes; writer/encoder/recovery/hash/upload/playback не создают открытые content-bearing копии. Переиспользовать native DPAPI/CNG, существующий lifecycle и MF adapter, заменить whole-file hashing bounded incremental logical read; UI/capture callback не выполняют disk/crypto IO. Сначала регрессии в `apps/windows/Tests/GrafWindowsCoreTests/`, `GrafWindowsContractTests/` и `GrafWindowsPackageTests/` на byte identity/ranges, seek/rewrite, cutoff и failure fences. При key/integrity/commit failure сохранять артефакты и блокировать unsafe writes/GC, не создавать пустой ledger или normal claim; per FR-012/FR-013/FR-014/FR-022, SC-003/SC-005/SC-006, plan: полный protected-storage поток (missing, CRITICAL).
  Уточнение T116 от 2026-11-16: владелец выбрал штатный FFmpeg вместо
  дальнейшей разработки собственного allocator. Для Windows AAC применять
  [контракт §5.1](contracts/windows-protected-local-custody.md), новый раздел
  плана и [приёмку](quickstart.md#t116--штатный-ffmpeg-и-измерение-памяти);
  MF adapter остаётся для действующих reader/playback consumers, заменённый
  AAC writer удаляется после проверки. GRAF owned64MiB/wipe и protected files
  сохраняются; память FFmpeg измеряется отдельно, её полное затирание не
  гарантируется. T118 включает короткие, 10/60-минутные и installed сценарии.
  Прежде кода: независимый checklist/analyze и sync существующих T116/T118 issues.
  Задачи не отмечены завершёнными этим решением или коротким стендовым тестом.
  Уточнение 2026-11-17: в этом же T116/T118 выполнить ограниченный фазовый
  замер задержки finalize по новым разделам plan/quickstart: один test TU
  `NativeCaptureStorageIntegrationTests.cpp`, 30/120/300 s, без изменения
  production guards; отдельные requirements/source/runner gates и реальные
  terminal/cleanup, без закрытия installed/hardware/SC-003 по диагностике.

- [ ] T117 [US3] После T116 реализовать принятый restart-safe переход прежних незашифрованных пакетов и реестров в существующих `apps/windows/RecApp/Upload/DesktopUploadQueueService.*`, `Upload/DesktopUploadRecoveryScheduler.*`, `Upload/DesktopLocalPurgeService.*`, `Recording/LocalRecordingPackage.*` и `Storage/` по contract T115. Streaming copy/hash/length verification и durable intent предшествуют смене единственного authority; UUID, exact v5 bytes, accepted ranges, deletion operations и purge acknowledgements сохраняются. Проверить прерывание на каждой границе и повторный launch без re-encode, дублей upload или утраты original; malformed encrypted object не читается как plaintext. Existing/oversized/key-loss копии не обрезать, не удалять автоматически и не считать защищёнными до проверенного перехода и безопасной очистки. Доказать retirement временного old-reader исключения; выполнить [приёмку T117](quickstart.md#t117--публикация-защитного-файла-и-откат) отдельно для нового карантина, прерванного переноса, перенесённой очереди до записи ожидающего пакета и завершённого профиля, включая новый сброс после неоднозначного отказа, запрет перехода в другую ветку после отказа подтверждения и два независимых запуска исторического читателя. Per FR-012/FR-013/FR-022, SC-005/SC-008, plan: migration authority (missing, HIGH). **Снято решением владельца 2026-12-13:** Windows не выпускался, прежних незашифрованных пакетов и реестров у пользователей нет, поэтому чтение очереди v2/v3 и перенос прежнего хранилища удалены из `apps/windows` (проверка и перечень удалённого — в PR с этим решением). Задача не реализована и не должна закрываться как выполненная; приёмка T118 и остальные пункты T116 остаются без изменений.
- [ ] T118 [US3] После T116/T117 выполнить полный protected-custody acceptance по `specs/200-windows-desktop-app/quickstart.md` в `apps/windows/Tests/GrafWindowsContractTests/`, `GrafWindowsPackageTests/` и существующем `apps/windows/scripts/validate-audio-contract.ps1`: generated v5 запись → encrypted checkpoint/finalize → restart → inspect/hash → playback/seek → partial upload/reconcile → controlled local deletion/recovery. Проверить disk snapshots на отсутствие plaintext media/metadata/temp/key, 100 циклов SC-005, повреждение/key loss/disk full/power-loss boundaries и ограниченность memory/IO/Stop на принятом формате; no empty ledger/no normal success/no plaintext fallback. Зафиксировать exact source/package/installed EXE и отдельно standard-user/offline/поддерживаемые редакции и install/update/rollback. Дополнить, не заменить T083/T087/T088/T063/T071: Parallels не принимает физическую x64/60min/AEC матрицу, device audio не нужен для generated-data регрессий; per FR-012/FR-013/FR-014/FR-022, SC-003/SC-005/SC-006/SC-008 (missing, HIGH). Уточнение 2026-11-12: как регрессию T088 account DOM доказать, что очистка browser storage не стирает native protected media/queue/keys/settings и не меняет ownership/epochs/leases; остальные критерии T118 сохраняются.

## Phase 19: Convergence — нативное подключение к календарной встрече

Область: общий пользовательский сценарий актуального Mac по FR-002 и SC-002,
точный WebView bridge по FR-005/006. Текущий Windows bridge принимает только
шесть прежних intents и не реализует `joinCalendarEvent`/`join-target`.
T103 покрывает auth HTML/recovery, T104 — напоминания: ни одна не владеет
общим нативным подключением из кабинета. Новая задача не заменяет их.
До кода нужны согласованные spec/bridge contract/plan, reviewer-owned review,
текущий analyze и issue sync; наличие задачи не расширяет runtime allowlist.
Звуковые и protected-custody gates остаются независимыми открытыми работами.

- [ ] T119 [US2] Восстановить нативное «Подключиться» к календарной встрече в Windows по актуальному общему сценарию Mac: сначала согласовать точный typed intent/route/capability/result в `specs/200-windows-desktop-app/spec.md`, `contracts/windows-native-web-bridge.md`, `plan.md` и `quickstart.md`, затем после обязательных gates реализовать в `apps/windows/RecApp/Web/WebViewBridge.*`, `WebView2Host.*`, `Upload/DesktopApiClient.*` и `AppMain.cpp` существующий authenticated GET `/api/v1/calendar/events/{event_id}/join-target` и один общий нативный opener для кабинета/напоминания/меню. Принимать только UUID события/request и явное актуальное действие доверенного главного документа; URL из сообщения не принимать. Перепроверять owner/session/document/operation после каждого ожидания, отменять при logout/navigation/замене действия; двойное нажатие не создаёт второй переход. Проверять HTTPS/server safe-host policy и Windows-native запуск Zoom/Teams/Телемоста с явным свежим «Открыть в браузере» при отказе, без передачи GRAF cookies/auth целевому адресу и без произвольных custom schemes. Возвращать resolving/opening/handed_off/failed/cancelled без URL/private content; HTMX сохраняет действие и доступный явный повтор, временная неготовность trusted document снимает pending конечной отменой. «Подключиться и начать запись» допускает Record только после успешной передачи и повторной проверки актуальности; общий backend/браузерная бизнес-логика не дублируются и сервер не меняется. Добавить регрессии strict payload/origin/route/nonce, stale callback, 401/404/503, смены аккаунта/документа, native отказа и browser recovery в `apps/windows/Tests/GrafWindowsContractTests/` и `GrafWindowsCoreTests/`; затем проверить точный установленный MSIX и тот же сценарий Mac в T097/T063, без раскрытия credentials/ссылок встреч. per FR-002/FR-005/FR-006/FR-015, SC-002/SC-006/SC-009, plan: shared cabinet/native ownership (missing, HIGH).

## Phase 20: Convergence — приватная пауза текущего Mac (2026-10-04)

Новая находка, не повторная генерация задач хранения и интерфейса. При
синтетическом выполнении настоящего RecordingAudioTimeline пауза не защищает
накопленные microphone samples после Resume: Pause → microphone без render →
Resume → render выдаёт microphone0.50 вместо0.00. Нынешний controller меняет
только bool; V5 writer не сохраняет privacy segments. Это не ошибка VM.
Действующий desktop contract §3 уже требует приватную паузу, а FR-002 требует
поведение Mac. Контракт F284 на c8d67c… уточняет точную FIFO границу Resume.
T097 — визуальная приёмка меню; T094–T096 — clocks/EOS/hardware; ни одна не
владеет этим исправлением. T083 продолжает владеть detail/native open;
для него новая задача не создаётся. T116–T118 остаются самостоятельными.

Сначала уточнить существующие contract/plan/quickstart, пройти независимый
requirements review, текущий analyze и issue sync; до этого продуктовый код
не меняется. Старые source acceptance не принимают новый capture-путь.

- [X] T120 [US1] CRITICAL: исправить приватную Pause/Resume по FR-002/FR-009, SC-002/SC-004 и plan в `apps/windows/RecApp/Capture/WindowsCaptureSessionController.*`, `Audio/RecordingAudioTimeline.*`, `Recording/V5LocalRecordingWriter.*` и текущем `AppMain.cpp` после desktop contract §3, независимого requirements review, текущего analyze и issue sync. Сначала RED в существующих `RecordingAudioTimelineTests.cpp`/`CaptureFaultStateTests.cpp`: delayed render, накопления timeline, queued/in-flight/prefetched microphone batches, частичный prefix, повторные Pause/Resume и непрерывный producer. Уже записанный pre-Pause участок не меняется; ожидающие данные паузы остаются подавленными после точной FIFO границы Resume, только новые возвращают микрофон; system/PTS/count/format/AEC/Stop сохранены. Защищённый OPEN обязателен до принятия Pause, недоступная граница отклоняет Resume с сохранением paused; отказ CLOSE после успешной границы не отменяет Resume, на диске остаётся прежний OPEN. Durable integration зависит от T116 и bytes-compatible logical v5 privacySegments/валидатора `Recording/LocalRecordingPackage.*`; новый plaintext journal запрещён. Точечная поправка manifest64KiB принадлежит T116 и требует собственного текущего gate/RED в `Storage/ProtectedCustodyCodec.*`/`ProtectedCustodyCodecTests.cpp` без увеличения остальных limits; полный сериализованный размер проверяется до OPEN, история не обрезается. Переиспользовать единственных owner/dispatcher/writer; file I/O не в callback/UI, late completion не возобновляет Stop/session, producer не ждёт пустую очередь. Synthetic/native/installed проверяются отдельно; prerequisite не закрывает T116/T120 или hardware/SC-003 (contradicts, CRITICAL).


## Phase 21: Convergence — открытие общей встречи текущего Mac (2026-11-04)

Сверка с master5485b92ec3489b8c39b8e6f23c8667d8fa286b5f выявила новый
непокрытый HIGH по FR-002/005/006/021, SC-002/006/009. F292 добавляет Mac
SharedMeetingHandoff и публичный/адресный reader общего проигрывателя.
Windows protocol activation принимает только attribution, а route policy
не принимает новые public-share/continue/playback, media_version и позицию.
T106 ограничена attribution; T119 — календарным join-target. Их смысл и
критерии не меняются. Новая задача не заменяет T097/T063 installed acceptance
и не даёт разрешения расширять runtime allowlist до Spec Kit gates.

- [ ] T121 [US2] Повторить открытие общей встречи GRAF macOS F292 в Windows: сначала уточнить `spec.md`, `contracts/windows-native-web-bridge.md`, `plan.md` и `quickstart.md`, пройти независимый requirements/design review, текущий analyze и issue sync; затем в `apps/windows/RecApp/AppMain.cpp`, `Web/WebViewRoutePolicy.*`, `Web/WebView2Host.*` и существующей protocol activation реализовать строгий ограниченный `grafrec://shared-meeting` intent, холодный/повторный запуск и один временный pending intent только в памяти. Переиспользовать текущий общий reader/проигрыватель и настроенный доверенный GRAF origin; поддержать адресную встречу либо share token, выбранную вкладку, позицию и media version с сохранением контекста после входа. Не переносить сессию браузера, не писать ссылку/token в настройки, логи или диагностику; ссылка не назначает владельца/рабочее пространство и не даёт local recording/deletion capabilities. Не принимать произвольные URL, дубликаты/неизвестные поля и несовместимые формы intent; public/read-only route не приравнивать к собственному privileged document. Сохранить auth/document/account fences, отмену устаревшего pending и безопасный возврат после отказа/отзыва ссылки/неподходящей версии записи. Проверить parser/route/capability/recovery, холодный и повторный запуск, смену аккаунта/документа, malformed/foreign origin, revoked link и version mismatch на искусственных данных; затем exact MSIX/WebView2 и одинаковый сценарий Mac в T097/T063. Серверную бизнес-логику не дублировать; исходная Mac реализация — эталон поведения, не новое разрешение на native effect. per FR-002/FR-005/FR-006/FR-021, SC-002/SC-006/SC-009, plan: shared cabinet/native ownership (missing, HIGH). Уточнение 2026-11-12: при account DOM cleanup T088 сохранить штатную cookie-политику входа/выхода/продолжения/CSRF, signed URL, origin/nonce/document/account/operation fences и public reader без native authority; повторить прежние continuations, без нового API/полномочий.

Публичный подсрез T121 / CHK022 ([#7933](https://github.com/yshishenya/graf/issues/7933)):
после независимого PASS [чеклиста](checklists/t121-public-pending-seek.md)
и analyze реализовать отмену устаревшей отложенной позиции в
`apps/server/src/twobrain_rec_server/cabinet/static/cabinet/public-sharing.js`.
Расширить `apps/server/tests/browser/public-sharing.test.cjs` матрицей
переходов до и после `hashchange`, фактической позиции после метаданных
и трёх ссылок. Сохранять уже достигнутое время и действующие правила
версии. Общая проверка T121 и точный установленный переход остаются открытыми.

## Phase 22: Опытная автоматическая проверка Windows в PR

Привязка к GitHub: [T122 — #7935](https://github.com/yshishenya/graf/issues/7935).

- [ ] T122 [US2] Добавить отдельное диагностическое задание `.github/workflows/windows-pr.yml` на GitHub Windows x64 для изменений настольных оболочек и общего кабинета. Переиспользовать `scripts/ci-pr-scope.py`, сверить точные head/base и идентификаторы запуска, собрать пять Release x64 целей, проверять полный результат CTest и сохранять отчёт. Подтвердить запуск, объяснимый пропуск, переименование, новый head/base и видимый отказ для упавшего и отсутствующего теста. Действующие обязательные задания, настройки защиты ветки и условия T063/T071/T097 сохраняются. Приёмка по [плану пилота](windows-pr-verification.md) и [чеклисту](checklists/windows-pr-verification.md); FR-002/006, SC-002/009 (инфраструктурная поддержка, без зачёта продуктовой приёмки).


## Phase 23: Convergence — нативное сохранение экспорта

Привязка к GitHub: [T123 — #7936](https://github.com/yshishenya/graf/issues/7936).

- [X] T123 [US2] Исправить нативное сохранение экспорта и отзыв фокуса в `apps/windows/RecApp/Web/WebView2Host.*` и небольшом нативном помощнике сохранения, после независимого review [контракта](contracts/windows-export-save.md), Spec Kit analyze и привязки задачи в GitHub. Внутри того же окна дать полный выбор папки и имени, клавиатуру и диктор. Сохранять по завершении скачивания в отдельный файл запроса; конфликт позднего имени не перезаписывает данные, явная замена связана с точным исходником, сбой оставляет его восстанавливаемым. До фиксации отзыв документа окончателен; поздний результат A не меняет B, активное чужое окно не теряет фокус. Добавить нативные регрессии хранения и WebView2, включая два тома, сбои, замену, смену источника и поздний отзыв. Передать проверенный пакет в установленную приёмку T097. Сервер, разрешения экспорта, macOS-код и текущая работа с записями не меняются. FR-002/005/006, SC-002/009 (contradicts, HIGH).

## Phase 24: Исправление канонического микса, выявленное при приёмке T071

- Подсрез открытой [T071 / #5783](https://github.com/yshishenya/graf/issues/5783):
  в `apps/windows/RecApp/Audio/RecordingAudioTimeline.cpp` исправить формулу
  `canonical-mix.v1` и отклонять неконечный результат AEC до выдачи кадра.
  Обновить ожидания и добавить регрессии в
  `apps/windows/Tests/GrafWindowsCoreTests/RecordingAudioTimelineTests.cpp`
  и сверить ожидания в
  `apps/windows/Tests/GrafWindowsCoreTests/CaptureFaultStateTests.cpp`.
  FR-010/011, SC-002/003/004; [чеклист](checklists/t071-canonical-mix.md),
  [Quickstart](quickstart.md#41-порядок-и-квитанция-t063t071-для-физического-x64).
  Не закрывать T071 до установленной и аппаратной приёмки.

- Подсрез [T071 / #5783](https://github.com/yshishenya/graf/issues/5783):
  сохранить причину `aec_unavailable` через
  `apps/windows/RecApp/Capture/WindowsCaptureSessionController.*`,
  `apps/windows/RecApp/Capture/CaptureReasonMapping.*`,
  `apps/windows/RecApp/Recording/NativeCapture.h` и
  `apps/windows/RecApp/Shell/RecordingOutcomeText.cpp`. Проверить
  диспетчер, финализатор и текст на искусственных данных; FR-010/017,
  SC-004, [чеклист](checklists/t071-aec-reason.md). T071 остаётся открытой.

## Phase 25: Convergence

- [ ] T124 [US2] Подтвердить публичную поставку Windows для внешних клиентов по FR-019/FR-020, SC-008 и плану обновлений (partial, HIGH). До реализации согласовать канал (прямой MSIX или Microsoft Store), постоянную идентичность пакета и поддерживаемые архитектуры; пройти независимое ревью, анализ и привязать задачу в GitHub. Выпускная проверка должна связать точный SHA исходников, SHA-256 MSIX и установленного EXE, утверждённый канал, издателя, семейство, версию и архитектуру. Проверить подпись и штатное доверие канала; для прямой поставки проверить также доверенную метку времени. Отклонять тестовую подпись `CN=GRAF`, повреждённый пакет, чужого издателя или семейство, неподдерживаемую архитектуру и неутверждённый канал. Подтвердить чистую установку обычным пользователем на поддерживаемом Windows x64 без ручного импорта сертификата. Если семейство меняется, проверить на искусственных данных, как сохраняются профиль, очередь и записи при переходе; установка другого семейства не считается обновлением поверх прежнего и не удаляет его данные автоматически. T070 остаётся доказательством тестовой упаковки, T117 отдельно проверяет перенос и исторический читатель, а T112 подключает обновление только после подтверждения публичной идентичности и канала. Ключи и рабочие учётные данные не хранятся в репозитории.

  Примечание к T124, 2026-11-12 (канал заменён 2026-12-12, см. следующее примечание): владелец выбирал первый публичный x64-выпуск
  прямым MSIX с сайта GRAF через системный App Installer; официальное легальное
  имя издателя — «ИП Шишеня Ян Александрович». Оно не является ещё не полученным
  CA-verified Subject сертификата; `CN=GRAF` остаётся тестовой подписью.
  Формулировка «до реализации» выше требует независимого допуска требований;
  точные параметры Package Name/Publisher/семейства, x64, ОС, версии/SHA,
  HTTPS-адресов и публичного способа подписи утверждает владелец GRAF / оператор
  выпуска до публичной производственной сборки по порядку T124. Регистрация,
  оплата, доступ к ключам и выпуск не входят в это решение; получение сертификата
  не становится новым предварительным условием разработки. Для выбранного
  канала T112 сохраняет ручное обновление после явного действия, блокировку
  установки при записи/незавершённом сохранении и запрет автоматического либо
  случайного понижения; публичный XML не включает `OnLaunch`,
  `AutomaticBackgroundTask` и `ForceUpdateFromAnyVersion`. CHK001/CHK006
  принимает независимый проверяющий. T124 остаётся открытой до всех требований
  к публичной подписи, каналу и установленной приёмке; T112/T117 не закрыты.

  Примечание к T124, 2026-12-12: владелец принял Microsoft Store основным
  публичным каналом Windows. Прямой MSIX с сайта остаётся отдельной целью:
  для него нужна собственная публичная подпись, а SignPath Foundation отказал
  2026-12-10, платные варианты не подтверждены. Постоянная идентичность выдана
  Partner Center: Package Name `2brain.pro.GRAF.REC`, Publisher
  `CN=BE57B037-6793-4CC8-A7C2-83C839A8B8EA`, семейство
  `2brain.pro.GRAF.REC_4hesr5pwne760`, Store ID `9PLTQD4KRC8L`, только x64.
  Для Store обновления идут только через магазин, T112 не подключается, а связка
  с исходниками описана в [выпускном плане](release-execution-plan.md#решение-владельца-2026-12-12-microsoft-store).
  Тестовая сборка `CN=GRAF` остаётся внутренней. Решение не отправляет заявку
  в Store и не публикует выпуск: отправку и карточку магазина выполняет владелец
  в Partner Center. T124 остаётся открытой до установленной приёмки из Store.

## Phase 26: Convergence

[T125 — #8010](https://github.com/yshishenya/graf/issues/8010). [Анализ требований](checklists/analyze-2026-11-10-t125.md).

- [ ] T125 [US2] Восстанавливать размер и положение главного окна Windows после перезапуска по FR-002 и SC-009 (partial, HIGH). Эталон: GRAF Dev `73fdf67f9bec371468093a6bc55410b06c1f4eab`, [матрица паритета](parity-matrix.md#сверка-установленного-graf-dev-и-общего-кабинета-2026-11-10), F293 FR-008. Сейчас `apps/windows/RecApp/AppMain.cpp` при первой активации каждого процесса задаёт 1080×620 и центрирует окно; открытия из трея в рамках процесса для приёмки недостаточно. Перед реализацией уточнить требования и план с выбором существующего локального хранилища настроек, пройти независимое ревью, analyze и привязать задачу в GitHub. Сохранять только пригодный обычный прямоугольник главного окна в профиле Windows, без облачной синхронизации и без зависимости от WebView2; не перезаписывать его временной геометрией при сворачивании, скрытии или разворачивании. Сохранить текущее начальное размещение для чистого профиля. Если прежний экран исчез, изменились масштаб или рабочая область либо сохранённые данные непригодны, открывать доступное окно с видимым заголовком и управлением записью. Проверить на точном установленном MSIX: два холодных запуска после перемещения/изменения размера, второй экран и его отключение, 100%/200% DPI, сворачивание и возврат из трея, чистый профиль и повреждённое значение; повторить обычный путь в GRAF Dev. Дочерние окна, веб-кабинет и настройки устройств в эту задачу не входят. T108 сохраняет приёмку крестика и выхода, T097 — итоговую визуальную приёмку.

## Phase 27: Convergence — продолжение системного звука

[T126 — #8012](https://github.com/yshishenya/graf/issues/8012). [Анализ требований](checklists/analyze-2026-11-10-t126.md).

- [ ] T126 [US4] Сохранить системный звук в той же записи при подтверждённой потере фактически активного микрофона (явный выбор или разрешённый default при старте, явное расширение владельца от 2026-11-12) (partial, HIGH; FR-002/009/015/017/018, SC-003/004). В `apps/windows/RecApp/Capture/WindowsCaptureSessionController.*` и `Audio/WasapiCaptureWorker.*` отличить доказанное отключение активного микрофона от общего сбоя; в `Audio/RecordingAudioTimeline.*` продолжить проверенный системный поток без нового микрофона, потери достоверного участка и дублирования кадров. В `Recording/NativeCapture.h` и нативных поверхностях показать ограничение и сохранить Stop и защищённый результат. Сначала пройти [чеклист](checklists/t126-selected-microphone-loss.md), анализ и связать задачу с GitHub; не менять исходники macOS в F200, согласовать отдельное исправление F293. Текущее 7/0 selected-only ревью не покрывает расширение: до исходников повторить независимый gate требований и analyze, сохранить прежние receipts. Закрыть после воспроизведения старого отказа для resolved-default, всех прежних регрессий границы и гонок с T120 в обоих режимах выбора, отрицательных смены default/ошибки перечисления, повторного подключения без возврата микрофона и отказа системного источника, сверки сохранённых WAV/M4A и приёмки [обоих установленных приложений](quickstart.md#t126-потеря-выбранного-микрофона), включая физический Windows x64. T063/T071 сохраняют общую аппаратную приёмку.


## Phase 28: T127 — предупреждение о локальном месте

[T127 — #8060](https://github.com/yshishenya/graf/issues/8060).

Цель US1: видимое неблокирующее предупреждение по существующей политике
5 GB/80%/95%/reserve. Авторская подготовка; независимый
[чеклист](checklists/t127-storage-warning.md), analyze и issue sync выполняет Main
до допуска к исходникам. Прежние task/checklist отметки не изменяются.

- [ ] T127 [US1] Показать доступное предупреждение о локальном месте по T127-R01–R06, FR-002/012/015/017 и desktop contract §10 (HIGH). После gates Main сначала добавить содержательные регрессии из Quickstart T127 в `apps/windows/Tests/GrafWindowsCoreTests/ProtectedCustodyFilesTests.cpp` и `apps/windows/Tests/GrafWindowsContractTests/NativeCaptureStorageIntegrationTests.cpp` (при необходимости `NativeCaptureStartupTests.cpp`), затем реализовать тонкий query в `apps/windows/RecApp/Storage/ProtectedCustodyMetadata.h/.cpp` и наблюдение/текст в `apps/windows/RecApp/Recording/NativeCapture.h`. Использовать held queue/rootLease и существующий worker; factory остаётся общей фактической проверкой manual/auto Start после ACK до audio. Не вводить probe/TTL, новых блокировок по last observation, очистки/миграции/уменьшения лимитов. Boole отдельно подключает текст в существующий `apps/windows/RecApp/AppMain.cpp::refreshNativeState()`; WebView2Host не нужен. Закрытие требует видимого предупреждения в idle/recording/paused, доступности, приоритета настоящих ошибок и сохранения Stop, подтверждённых владельцем подключения через `apps/windows/Tests/GrafWindowsPackageTests/RecordingIndicatorTests.cpp` и установленную проверку T097; backend-only getter недостаточен. Не менять T088/B31 и текущую validation Main; активный native127 snapshot не расширять.

Последовательность внутри T127: gates Main → регрессии → три существующих файла
→ подключение AppMain владельцем → целевые Windows и установленные проверки.
Параллельно с Boole допустима только работа в этих трёх согласованных файлах
после отдельного допуска; одна T127 не разрешает пересечение владения.


## Phase 29: F296 parity — защищённая очистка локального WAV

Задачи T128–T133 приняты Main 16.11.2026 после независимой проверки
[reviewer checklist](checklists/f296-local-cache-cleanup.md): 12/12, C0/H0/M0.
US2/US3, FR-012/013/014/022, SC-005/008 и критерии задач сохранены.
До исходников нужны актуальные analyze и issue sync Main; strict решение contract §2
зафиксировано: missing/null/mismatched finalized local ID → keep. Общие gates
допускают только неразрушающий T128 GET/parser/eligibility, без partial writers,
активации partial consumers, удаления или upload/WAV side effects. T129 сначала
фиксирует exact wire и проходит отдельное review до codec/reader/writer code.
Принятие задач не является реализацией или разрешением удаления данных.
T128 допускается после общих gates; отдельный T129 wire gate сохраняется.
[Spec F296-R01–R08](spec.md#session-2026-11-16--f296-локальный-кэш),
[contract](contracts/windows-local-cache-cleanup.md),
[Quickstart](quickstart.md#f296--защищённая-очистка-локального-wav).

- [ ] T128 [US3] Добавить fresh read-only F296 proof/eligibility в `apps/windows/RecApp/Upload/DesktopHttpTransport.h/.cpp` и `DesktopUploadQueueService.h/.cpp` без loadTracks/WAV/upload side effects и persisted permission (F296-R02/R07). Сначала регрессии old/new response, namespaces; otherwise-valid proof с missing/null/mismatched finalized local ID → keep/0effects и full exact proof → eligible; finalized-vs-active, точные120s/7days/30days/clock bounds и unknown/account/refusal →0deletions в `apps/windows/Tests/GrafWindowsContractTests/DesktopUploadRecoveryTests.cpp` и `DesktopUploadQueueV2Tests.cpp`. До кода пройти gates Phase29; close только по новым подтверждённым тестам, не server137PASS. (Issue #8107)
- [ ] T129 [US3] Определить точный новый protected partial package-state/receipt wire в `contracts/windows-local-cache-cleanup.md` и пройти независимый codec/consumer/rollback review, затем strict codec/reader изменения в `apps/windows/RecApp/Storage/ProtectedCustodyMetadata.h/.cpp`, `Recording/LocalRecordingPackage.h/.cpp`, при необходимости `ProtectedLocalRecordingPlayback.*` (F296-R01/R03/R04/R07). Предварительные adversarial regressions в `apps/windows/Tests/GrafWindowsCoreTests/ProtectedCustodyFilesTests.cpp` и `ProtectedCustodyCodecTests.cpp`: exact fields/limits, обе slots, foreign/malformed receipt, missing без intent, full-vs-playback proof, old binary refusal, packed/v1 retained hashes и unchanged full validator. Зависит от T128; сначала exact wire design/review, затем отдельный wire GO до codec/reader/writer исходников; не угадывать missing media. (Issue #8108)
- [ ] T130 [US3] Реализовать один WAV-only cleanup command через существующий worker/leases в `apps/windows/RecApp/Storage/ProtectedCustodyMetadata.*`, `ProtectedCustodyFiles.*`, `Upload/DesktopUploadQueueService.*` и `Recording/NativeCapture.h` (F296-R01/R03/R04/R07). До implementation failure-injection в `apps/windows/Tests/GrafWindowsContractTests/NativeCaptureStorageIntegrationTests.cpp`: pending ACK/readback → actual exact media delete/absence → completed ACK, epoch/queue/pins/scope races, every crash cut/частичный physical inventory, disk-full/ambiguous, повтор manual/auto и cold restart/playback без re-encode/нового UUID. Зависит от T129; полный Fixture/cleanup и purge criteria strict. Регрессия FR-013: квитанция и лог содержат только отпечатки, коды причин и байты, без локальных путей и названий встреч. (Issue #8109)
- [ ] T131 [US2] Подключить native «Освободить место»/confirmation/cancel/result и «Локальный кэш»/user toggle в `apps/windows/RecApp/AppMain.cpp`, `Web/WebView2Host.h/.cpp`, `Recording/NativeCapture.h` существующими nonce/auth capabilities (F296-R05/R07). Предварительные tests в `apps/windows/Tests/GrafWindowsContractTests/WebViewBridgeEnvelopeTests.cpp`, `WebView2HostLifecycleTests.cpp` и package/UIA suite: stale document/account,0effects Cancel, bytes/reasons/noop/failed, keyboard/UIA/Stop. Зависит от T130; кнопку Delete не переименовывать. (Issue #8110)
- [ ] T132 [US3] Подключить bounded auto eviction к тому же command в `apps/windows/RecApp/Recording/NativeCapture.h`, `AppMain.cpp`, существующему queue/recovery worker (F296-R06/R07). Regression в `apps/windows/Tests/GrafWindowsContractTests/DesktopUploadRecoveryTests.cpp` и `apps/windows/Tests/GrafWindowsContractTests/NativeCaptureStorageIntegrationTests.cpp`: default/user/operator effective, disable while awaiting, single-flight/debounce,20/50/200/5s/120s bounds, oldest-first,80%/reserve stop, unknown→keep, priority Stop/finalizer, same receipt/no double delete. Зависит от T130/T131, отдельное shared-file ownership согласование; без нового scheduler framework или cleanup по T127 warning alone. Baseline FR-028: 5 ГБ на устройство, warning 80%, critical 95%, резерв свободного диска min(10 ГБ, 10%), срок 7 дней; значения конфигурируемы. (Issue #8111)
- [ ] T133 [US2] Выполнить целевую Windows native и installed MSIX/GRAF Dev parity приёмку T128–T132 по `quickstart.md` F296, сохранить отдельный `validation-*-f296-local-cache.md` с source/artifact/build/hash/actual exit/JUnit/UIA evidence (F296-R08). Cold full/partial restart/playback/pause/seek/close, manual+auto, account/delete/purge/update/rollback и existing T088/T110/T116–T118 регрессии; отсутствие доказательства остаётся OPEN/UNKNOWN. Не дописывать принадлежащий Main `validation-2026-11-16-stock-ffmpeg-native.md`; не закрывать native/installed/release по source или историческому Mac PASS. (Issue #8112)

Дополнено 2026-12-10 (независимое ревью T129): exact wire v3 и канонический
кодек проверены исполнением на `master` — PASS. Гейт T129 в целом **не
закрыт**: до первого v3 writer и любого delete нужны BOTH-slot state machine
(§4), typed partial consumers (§5), native physical identity (§3.3/§3.4) и
фикстуры old-reader/rollback (§7). Ревью: `review-2026-12-10-t129-wire.md`.
T130 остаётся закрытой до этих пунктов. Сделана первая часть: чистая
классификация пар слотов по таблице §4 в `Storage/LocalCacheCleanupPair.*`
с тестами `LocalCacheCleanupPairTests.cpp` (портируемый набор, 54/54).
Чтение/публикация пары, partial consumers и physical identity открыты.

Порядок: T128 → T129 → T130 → T131 → T132 → T133. До source Phase29
независимый reviewer проверяет только новый checklist; автор не отмечает его.
Issue sync Main16.11.2026: T128=#8107, T129=#8108, T130=#8109, T131=#8110,
T132=#8111, T133=#8112. Задачи остаются открытыми до actual evidence.

Main 17.11.2026: **T128 implementation ready; tracker pending**. Локальная
реализация принята независимым completion review C0/H0/M0: native R3/R4,
настоящий HTTPS R2 и отдельный переносимый снимок для коммита прошли.
Состав временных сертификатов восстановлен. Подробные границы и контрольные
суммы — [отчёт T128](validation-2026-11-17-t128-completion.md).
Отметка задачи и закрытие #8107 ожидают обязательных проверок окончательного
PR SHA и merge. Зависимая T129 может продолжать отдельно принятый wire design
и узкую реализацию структурного codec; первый v3 writer, partial consumers,
удаление и native/installed приёмка этим результатом не разрешены.

Main 17.11.2026: **T129 structural codec ready; partial consumers pending**.
Независимый source review C0/H0/M0 и отдельная переносимая сборка 4/4
подтвердили точный трёхфайловый срез: closed v3 codec, неизменные acceptance
регрессии 36/776 и отказ полного reader. См.
[промежуточный отчёт](validation-2026-11-17-t129-codec.md).
Это не BOTH partial state machine, native/installed/rollback приёмка или
разрешение writer v3/T130. Задача и #8108 остаются открытыми.

## Phase 30: Тестовый канал Windows для пользователей (2026-11-23)

Канал нужен, чтобы передать сборку пользователям, когда Windows-машины у
команды нет. Выпуском он не является: подпись самоподписанная, установку,
запуск и запись проверяют пользователи на своих компьютерах, а публикация
остаётся за сертификатом удостоверяющего центра (T124). Порядок: T134 → T135 →
T136; T137 — отдельное улучшение состава пакета.

- [X] T134 [US1] Добавить ручную полосу `.github/workflows/windows-tester-build.yml`: на hosted Windows x64 собрать AEC3 и FFmpeg, поставить версию, собрать MSIX проектом упаковки, подписать самоподписанным `CN=GRAF`, выложить комплект (`msix`, `.cer`, SHA-256, `build-info.txt`, при `feed_base_url` — `.appinstaller`) и русскую инструкцию `tester-install-ru.md`. Evidence: PR #8152, артефакт `graf-windows-tester-2026.11.23.4`. (Refs #8149)
- [X] T135 [US1] Убрать зависимость проверки AEC3 в `apps/windows/scripts/build-graf-aec3.ps1` от автозагрузки модуля PowerShell: SHA-256 считать через .NET, вызовы в выражениях заключить в скобки, чтобы `ValidateGrafAEC3` не падал при вызове из MSBuild. Evidence: PR #8154. (Refs #8149)
- [X] T136 [US1] Собирать MSIX только проектом упаковки: `GenerateAppxPackageOnBuild` в `apps/windows/Installer/GrafWindows.Package.wapproj` задавать локально, проект приложения получать `false`; полосе искать ровно один пакет в выводе `wapproj`, проверять манифест, подпись и обязательные файлы запуска, копировать зависимости из `Dependencies\x64`. Evidence: `validation-2026-11-23-tester-msix.md`. (Issue #8155)
- [X] T137 [US2] Убрать лишний `System.Core.dll` из пакета: проект упаковки наследует неявные ссылки .NET и кладёт справочную сборку .NET 3.5 в native-пакет. Исправлено: `GrafWindows.Package.wapproj` очищает `ReferenceCopyLocalPaths` до копирования, полоса `windows-tester-build` проверяет отсутствие управляемых сборок по списку. Evidence: прогон `48391406358`, артефакт `graf-windows-tester-2026.12.9.11`, 50 записей вместо 51, `System.Core.dll` отсутствует. (Issue #8157)
- [ ] T138 [US1] Получить сертификат подписи кода (EKU `1.3.6.1.5.5.7.3.3`) и утвердить `Publisher` = `Subject`, постоянные `Name` и семейство пакета, поддерживаемые ОС, способ подписи со службой метки времени и HTTPS-адреса `.appinstaller`, пакета и зависимостей. Порядок и варианты: `public-release-runbook-ru.md`. До утверждения манифест и семейство не менять; самоподписанный пакет боевым не считается. (Issue #8159) Отложено 2026-12-12: прямой канал ждёт собственной публичной подписи (SignPath Foundation отказал 2026-12-10); основной канал — Store, см. T142–T145.
- [ ] T139 [US1] Собрать публичный MSIX из точного SHA `master`, подписать сертификатом удостоверяющего центра с доверенной меткой времени, сформировать `.appinstaller` через `prepare-public-appinstaller.ps1`, выложить канал по утверждённым адресам и приложить квитанцию: исходники, версия, хеши пакета и EXE, регистрация Windows, `signtool verify /pa /all /tw`. Зависит от T138. Приёмка установки и обновления на чистой Windows x64 — отдельный результат, не заменяется сборкой. Отложено 2026-12-12: прямой канал ждёт собственной публичной подписи (SignPath Foundation отказал 2026-12-10); основной канал — Store, см. T142–T145.
- [X] T140 [US2] Включить карточку Windows на `/download` по манифесту релиза и учитывать доставку `.msix`/`.appinstaller` в существующей аналитике скачиваний. Реализовано: `public/windows_feed.py` (строгий `release.json`, закрытый отказ), карточка в `templates/public/download.html`, расширенные расширения в `public/downloads.py`, CTA `download_page_installer` (таксономия аналитики не расширяется); тесты `tests/unit/test_public_windows_feed.py`. Кнопка появляется только когда пакет опубликован по утверждённому адресу; публикация — T139. Для основного канала Store карточка добавляется в T143; `windows_feed.py` остаётся для отложенного прямого канала.
- [ ] T141 [US1] Пройти бесплатный путь подписи: лицензия AGPL-3.0 добавлена (решение владельца 2026-11-24, `LICENSE`); подать заявку в SignPath Foundation по `signpath-application-ru.md`, встроить подпись MSIX в CI и приложить проверку `signtool verify /pa /all /tw` с цепочкой и меткой времени. Резерв: Certum Open Source в облаке. До T138 Publisher не утверждён. (Issue #8162) Отложено 2026-12-12: прямой канал ждёт собственной публичной подписи (SignPath Foundation отказал 2026-12-10); основной канал — Store, см. T142–T145.
- [ ] T142 [US1] Перевести Windows-сборку на идентичность Store: добавить ручной workflow `.github/workflows/windows-store-package.yml`, который при сборке подставляет `Name=2brain.pro.GRAF.REC`, `Publisher=CN=BE57B037-6793-4CC8-A7C2-83C839A8B8EA`, `PublisherDisplayName=2brain.pro` и `ProcessorArchitecture=x64`, собирает MSIX без самоподписи и выкладывает пакет с квитанцией (SHA исходников, версия, SHA-256 пакета и EXE); канал `-Channel Store` в `validate-package-smoke.ps1` отклоняет тестовую идентичность и подпись `CN=GRAF`, чужого издателя и не x64. Манифест в репозитории остаётся тестовой идентичности, чтобы не сломать `windows-tester-build`; это отличие от первоначального текста задачи. Реализовано в рабочей ветке; сборка и скрипт проверяются только Windows-CI. Не меняет данные тестового семейства.
- [ ] T143 [US2] Добавить на `/download` карточку Windows со ссылкой на Store (`https://apps.microsoft.com/detail/9PLTQD4KRC8L`), закрытую по умолчанию: её включает владелец записью `store.json` с `{"store_id": "9PLTQD4KRC8L", "published": true}` в каталог `windows` публичных загрузок после подтверждённой публикации. Допустим только этот идентификатор, любой другой адрес или лишний ключ отклоняется (`public/windows_feed.py`, `load_windows_store_release`); аналитика скачивания учитывает переход тем же CTA `download_page_installer`. Реализовано в рабочей ветке; серверные тесты `test_public_windows_feed.py` проходят локально (46).
- [ ] T144 [US1] Владелец отправляет пакет в Partner Center, заполняет карточку (описание, снимки, политика конфиденциальности, возрастной рейтинг, пояснение к `runFullTrust`) и записывает результат сертификации; при требовании аккаунта компании фиксирует решение.
- [ ] T145 [US1] Принять Store-установку на чистой Windows x64 по порядку выпускного плана: происхождение образа без тестовых сертификатов, отсутствие и восстановление WebView2, идентичность, хеши установленного и запущенного EXE, запуск и перезапуск, A → B → C тремя отправками, отказ при попытке понижения, обновление при активной записи и незавершённом сохранении (единственный проходной исход — данные целы, запись не прервана), отрицательные проверки, удаление, физическая матрица T063/T071 на доставленном пакете; результат в `.dev/f200-t124-store/receipt.json`.
- [ ] T146 [US1] Сделать выпуск обновлений в Microsoft Store без браузера: ручной workflow `.github/workflows/windows-store-release.yml` (проверки `master` и версии, сборка `windows-store-package` как вызываемого workflow, проверка расписки, вход через `msstore reconfigure`, `msstore publish` только в режиме `publish`, режим `check` по умолчанию) и `windows-store-status.yml` (чтение статуса). Описание, способы и шаги владельца: `store-release-automation-ru.md`. Реализовано, не проверено на реальных учётных данных. Владелец 2026-12-14 выбрал ручной выпуск через Partner Center, пока Store API недоступен (T147); workflow ждут доступа.
- [ ] T147 [US1] Владелец один раз заводит доступ к Store API: каталог Entra ID, приложение с ролью Manager в Partner Center, окружение GitHub `microsoft-store` (только `master`) и четыре секрета (`AZURE_AD_TENANT_ID`, `SELLER_ID`, `AZURE_AD_APPLICATION_CLIENT_ID`, `AZURE_AD_APPLICATION_SECRET`); запись срока жизни секрета. Значения секретов вносит только владелец. Отложено 2026-12-14: Microsoft не принял карту при создании каталога Entra (в окружении есть только `SELLER_ID`). Ручной выпуск описан в `store-release-automation-ru.md`.
- [ ] T148 [US1] Первый прогон `windows-store-release -f mode=check` и `windows-store-status`; по реальному выводу `msstore` поправить шаги и описать формат статуса; затем боевой `mode=publish` обновления по прямой просьбе владельца, с проверкой, что версия выросла и обновление дошло до Store.

Открыто по замечанию независимого ревью 2026-12-10: T101, T125 и T126 требуют приёмки на установленных приложениях (включая физический Windows x64), которая ещё не выполнена. Реализация и компонентные тесты остаются доказанными отдельно.
