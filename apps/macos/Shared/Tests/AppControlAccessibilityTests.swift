@testable import TwoBrainRecAppCore
import TwoBrainRecShared

#if canImport(XCTest)
import Foundation
import XCTest

@MainActor
final class AppControlAccessibilityTests: XCTestCase {
    func testRecordingContainersAreAssistiveTargetsWithoutExtraKeyboardStops() throws {
        let source = try String(
            contentsOf: Self.repositoryRoot().appendingPathComponent("apps/macos/RecApp/Sources/Cabinet/DesktopMeetingShellView.swift"),
            encoding: .utf8
        )
        XCTAssertFalse(source.contains(".focusable()"), "Informational recording groups have no keyboard action")
        XCTAssertTrue(source.contains("@AccessibilityFocusState private var focusedRecordingSessionID"))
        XCTAssertEqual(source.components(separatedBy: ".accessibilityFocused($focusedRecordingSessionID").count - 1, 2)
        XCTAssertTrue(source.contains("proxy.scrollTo(target, anchor: .center)"))
        XCTAssertTrue(source.contains("focusedRecordingSessionID = target"))
        XCTAssertTrue(source.contains(".task(id: controlModel.recordingNavigationRequest)"))
        XCTAssertTrue(source.contains("desktop-meeting-shell-stop-recording-button"))
        XCTAssertTrue(source.contains("desktop-meeting-shell-start-recording-button"))
    }

    func testDesktopCabinetWorkspaceUsesProductLabelsNotImplementationLabels() {
        XCTAssertEqual(DesktopCabinetWorkspaceView.loadingTitle, "Загружаем встречи…")
        XCTAssertEqual(
            DesktopCabinetWorkspaceView.workspaceAccessibilityLabel,
            "Встречи и обзор записей"
        )
        XCTAssertFalse(DesktopCabinetWorkspaceView.workspaceAccessibilityLabel.localizedCaseInsensitiveContains("webview"))
        XCTAssertFalse(DesktopCabinetWorkspaceView.workspaceAccessibilityLabel.localizedCaseInsensitiveContains("api"))
    }

    func testDesktopCabinetLayoutStartsWithNativeCaptureThenMeetings() {
        XCTAssertEqual(
            DesktopCabinetLayoutPolicy.defaultSectionOrder,
            [.meetings, .capture, .localAudioReadiness]
        )
        XCTAssertGreaterThanOrEqual(DesktopCabinetWorkspaceView.shellEmbeddedSurfaceMinHeight, 520)
        XCTAssertEqual(DesktopMeetingShellChrome.collapsedInspectorWidth, 52)
        XCTAssertEqual(DesktopMeetingShellChrome.expandedInspectorWidth, 308)
        XCTAssertEqual(DesktopMeetingShellChrome.webButtonHeight, 32)
        XCTAssertEqual(DesktopMeetingShellChrome.webButtonCornerRadius, 8)
        XCTAssertEqual(DesktopMeetingShellChrome.webButtonHorizontalPadding, 12)
        XCTAssertEqual(DesktopMeetingShellChrome.compactRailLabels, ["Статус записи", "Локальная сохранность"])
        XCTAssertEqual(DesktopMeetingShellChrome.recordingStripHeight, 44)
        XCTAssertGreaterThanOrEqual(
            DesktopMeetingShellChrome.recordingStripHeight,
            DesktopMeetingShellChrome.inspectorToggleHitSize
        )
        XCTAssertEqual(DesktopMeetingShellChrome.inspectorToggleHitSize, 44)
        XCTAssertGreaterThanOrEqual(DesktopMeetingShellChrome.inspectorToggleHitSize, 40)
        XCTAssertEqual(DesktopMeetingShellChrome.inspectorToggleCornerRadius, 12)
        XCTAssertEqual(DesktopMeetingShellChrome.inspectorToggleTopInset, 10)
        XCTAssertEqual(DesktopMeetingShellChrome.inspectorToggleTrailingInset, 4)
        XCTAssertEqual(DesktopMeetingShellChrome.inspectorToggleCollapsedSymbol, "chevron.left.2")
        XCTAssertEqual(DesktopMeetingShellChrome.inspectorToggleExpandedSymbol, "chevron.right.2")
        XCTAssertEqual(DesktopMeetingShellChrome.inspectorToggleCollapsedLabel, "Показать панель управления")
        XCTAssertEqual(DesktopMeetingShellChrome.inspectorToggleExpandedLabel, "Скрыть панель управления")
        XCTAssertEqual(DesktopMeetingShellChrome.compactRailStartLabel, "Начать запись")
        XCTAssertEqual(DesktopMeetingShellChrome.compactRailStopLabel, "Остановить запись")
        XCTAssertEqual(DesktopMeetingShellChrome.compactRailActionHitSize, 40)
        XCTAssertGreaterThanOrEqual(DesktopMeetingShellChrome.compactRailActionHitSize, 40)
    }

    func testInspectorDisclosureKeepsAccessibilityContract() {
        XCTAssertEqual(
            DesktopMeetingShellChrome.inspectorToggleLabel(isExpanded: false),
            "Показать панель управления"
        )
        XCTAssertEqual(
            DesktopMeetingShellChrome.inspectorToggleHint(isExpanded: false),
            "Раскрывает правую панель"
        )
        XCTAssertEqual(
            DesktopMeetingShellChrome.inspectorToggleLabel(isExpanded: true),
            "Скрыть панель управления"
        )
        XCTAssertEqual(
            DesktopMeetingShellChrome.inspectorToggleHint(isExpanded: true),
            "Сворачивает правую панель"
        )
    }

    func testDesktopInspectorExpansionStaysStableAndOpensOnlyForIntentOrActionableProblem() {
        XCTAssertFalse(
            DesktopMeetingShellChrome.shouldShowExpandedInspector(
                manualExpanded: false,
                hasActionableProblem: false
            )
        )
        XCTAssertTrue(
            DesktopMeetingShellChrome.shouldShowExpandedInspector(
                manualExpanded: true,
                hasActionableProblem: false
            )
        )
        XCTAssertTrue(
            DesktopMeetingShellChrome.shouldShowExpandedInspector(
                manualExpanded: false,
                hasActionableProblem: true
            )
        )
        XCTAssertTrue(
            DesktopMeetingShellChrome.shouldShowExpandedInspector(
                manualExpanded: true,
                hasActionableProblem: true
            )
        )
    }

    func testDesktopCaptureRailUsesDirectAccessibleActionsAndHonorsReduceMotion() throws {
        let source = try String(
            contentsOf: Self.repositoryRoot()
                .appendingPathComponent("apps/macos/RecApp/Sources/Cabinet/DesktopMeetingShellView.swift"),
            encoding: .utf8
        )

        XCTAssertTrue(source.contains("@Environment(\\.accessibilityReduceMotion)"))
        XCTAssertTrue(source.contains("accessibilityReduceMotion ? nil : .easeInOut"))
        XCTAssertTrue(source.contains("DesktopMeetingShellChrome.compactRailActionHitSize"))
        XCTAssertTrue(source.contains("desktop-meeting-shell-start-recording-button"))
        XCTAssertTrue(source.contains("desktop-meeting-shell-stop-recording-button"))
        XCTAssertTrue(source.contains("DesktopMeetingShellChrome.compactRailStartLabel"))
        XCTAssertTrue(source.contains("DesktopMeetingShellChrome.compactRailStopLabel"))
    }

    func testCaptureStatusKeepsPauseResumeAndStopAsSeparateAccessibilityActions() throws {
        let source = try String(
            contentsOf: Self.repositoryRoot()
                .appendingPathComponent("apps/macos/RecApp/Sources/Capture/CaptureStatusItem.swift"),
            encoding: .utf8
        )
        let shellSource = try String(
            contentsOf: Self.repositoryRoot()
                .appendingPathComponent("apps/macos/RecApp/Sources/Cabinet/DesktopMeetingShellView.swift"),
            encoding: .utf8
        )

        XCTAssertTrue(source.contains(".accessibilityElement(children: .contain)"))
        XCTAssertTrue(source.contains(".accessibilityElement(children: .combine)"))
        XCTAssertTrue(source.contains(".accessibilityIdentifier(SystemAudioAccessibilityIdentifier.statusSurface)"))
        XCTAssertFalse(source.contains(".lineLimit(1)"), "Capture actions must not truncate in the narrow widget")
        XCTAssertTrue(source.contains(".fixedSize(horizontal: false, vertical: true)"))
        XCTAssertTrue(source.contains(".accessibilityRemoveTraits(.isSelected)"))
        XCTAssertTrue(source.contains("VStack(alignment: .leading, spacing: 8)"))
        XCTAssertGreaterThanOrEqual(
            source.components(
                separatedBy: ".frame(maxWidth: .infinity, minHeight: DesktopMeetingShellChrome.controlHeight)"
            ).count - 1,
            3
        )
        // Значок остановки теперь берется из CaptureStatusPresentation (У1).
        let presentationSource = try String(
            contentsOf: Self.repositoryRoot()
                .appendingPathComponent("apps/macos/RecApp/Sources/Capture/CaptureStatusPresentation.swift"),
            encoding: .utf8
        )
        XCTAssertTrue(presentationSource.contains("stop.circle"))
        XCTAssertTrue(source.contains("CaptureStatusPresentation.indicatorSystemImage(for: session)"))
        XCTAssertFalse(source.contains("checkmark.circle.fill"), "Остановка не доказывает сохранение")
        XCTAssertFalse(presentationSource.contains("checkmark.circle.fill"), "Остановка не доказывает сохранение")
        XCTAssertFalse(source.contains("SystemAudioAccessibilityIdentifier.recordingSource"))
        XCTAssertTrue(shellSource.contains("CaptureStatusItem.sourceIndicatorLabel(for: session)"))
        XCTAssertTrue(shellSource.contains("SystemAudioAccessibilityIdentifier.recordingSource"))
        XCTAssertTrue(shellSource.contains("CaptureStatusItem.sourceAccessibilityLabel(for: session)"))
        XCTAssertTrue(shellSource.contains(".help(CaptureStatusItem.sourceAccessibilityLabel(for: session)"))
        XCTAssertTrue(shellSource.contains(".truncationMode(.tail)"))
        XCTAssertTrue(shellSource.contains("maxWidth: 180, alignment: .leading"))
        XCTAssertFalse(source.contains(".keyboardShortcut(.escape, modifiers: [])"))
    }

    func testRecordingSourceUsesSharedAccessibilityContract() {
        XCTAssertEqual(SystemAudioAccessibilityIdentifier.recordingSource, "systemAudio.status.source")
        XCTAssertEqual(SystemAudioStatusLabels.recordingSourceTitle, "Источник")
        XCTAssertEqual(SystemAudioStatusLabels.recordingSourceSystemAudio, "Системный звук")
        XCTAssertEqual(SystemAudioStatusLabels.recordingSourceUnknown, "Источник не определен")
        XCTAssertEqual(
            SystemAudioStatusLabels.recordingSourceAccessibilityLabel("Zoom"),
            "Источник: Zoom"
        )
    }

    func testDesktopCaptureChromeUsesFeature104DensityAndContrastContracts() throws {
        XCTAssertEqual(DesktopMeetingShellChrome.spacingSmall, 8)
        XCTAssertEqual(DesktopMeetingShellChrome.spacingMedium, 16)
        XCTAssertEqual(DesktopMeetingShellChrome.spacingLarge, 16)
        XCTAssertEqual(DesktopMeetingShellChrome.spacingXLarge, 24)
        XCTAssertEqual(DesktopMeetingShellChrome.controlHeight, 32)
        XCTAssertEqual(DesktopMeetingShellChrome.minimumInteractiveTarget, 40)

        let root = try Self.repositoryRoot()
        let shellSource = try String(
            contentsOf: root.appendingPathComponent("apps/macos/RecApp/Sources/Cabinet/DesktopMeetingShellView.swift"),
            encoding: .utf8
        )
        let captureSource = try String(
            contentsOf: root.appendingPathComponent("apps/macos/RecApp/Sources/Capture/CaptureControlViewCore.swift"),
            encoding: .utf8
        )
        let settingsSource = try String(
            contentsOf: root.appendingPathComponent("apps/macos/RecApp/Sources/MeetingDetection/MeetingDetectionSettingsView.swift"),
            encoding: .utf8
        )

        XCTAssertTrue(shellSource.contains("@Environment(\\.colorSchemeContrast)"))
        XCTAssertTrue(captureSource.contains("@Environment(\\.colorSchemeContrast)"))
        XCTAssertTrue(shellSource.contains("colorSchemeContrast == .increased"))
        XCTAssertTrue(captureSource.contains("colorSchemeContrast == .increased"))
        XCTAssertTrue(shellSource.contains("DesktopMeetingShellChrome.spacingSmall"))
        XCTAssertTrue(shellSource.contains("DesktopMeetingShellChrome.spacingMedium"))
        XCTAssertTrue(captureSource.contains("DesktopMeetingShellChrome.spacingMedium"))
        XCTAssertTrue(shellSource.contains(".contentShape(Rectangle())"))
        XCTAssertTrue(shellSource.contains("DesktopWebButtonStyle"))
        XCTAssertTrue(shellSource.contains(".tint(DesktopMeetingShellChrome.shellAccentColor)"))
        XCTAssertFalse(shellSource.contains("buttonStyle(.borderedProminent)"))
        XCTAssertFalse(captureSource.contains("buttonStyle(.borderedProminent)"))
        XCTAssertTrue(settingsSource.contains(".tint(DesktopMeetingShellChrome.shellAccentColor)"))
    }

    func testFeature191NativeProductAccentsUseSharedVioletToken() throws {
        let root = try Self.repositoryRoot()
        let paths = [
            "apps/macos/RecApp/Sources/Cabinet/DesktopMeetingShellView.swift",
            "apps/macos/RecApp/Sources/Capture/CaptureStatusItem.swift",
            "apps/macos/RecApp/Sources/Capture/CaptureControlViewCore.swift",
        ]

        for path in paths {
            let source = try String(
                contentsOf: root.appendingPathComponent(path),
                encoding: .utf8
            )
            XCTAssertTrue(source.contains("DesktopMeetingShellChrome.shellAccentColor"), path)
            XCTAssertFalse(source.contains(".blue"), path)
        }
    }

    func testFeature121NarrowKeyboardContrastAndMotionContract() throws {
        let root = try Self.repositoryRoot()
        let shellSource = try String(
            contentsOf: root.appendingPathComponent(
                "apps/macos/RecApp/Sources/Cabinet/DesktopMeetingShellView.swift"
            ),
            encoding: .utf8
        )
        let captureSource = try String(
            contentsOf: root.appendingPathComponent(
                "apps/macos/RecApp/Sources/Capture/CaptureControlViewCore.swift"
            ),
            encoding: .utf8
        )

        XCTAssertLessThan(
            DesktopMeetingShellChrome.collapsedInspectorWidth,
            DesktopMeetingShellChrome.expandedInspectorWidth
        )
        XCTAssertGreaterThanOrEqual(
            DesktopMeetingShellChrome.compactRailActionHitSize,
            DesktopMeetingShellChrome.minimumInteractiveTarget
        )
        XCTAssertTrue(shellSource.contains(".frame(maxWidth: .infinity, maxHeight: .infinity"))
        XCTAssertTrue(shellSource.contains("compactInspector"))
        XCTAssertTrue(shellSource.contains(".keyboardShortcut(\"r\", modifiers: [.command, .shift])"))
        XCTAssertTrue(captureSource.contains(".keyboardShortcut(\"r\", modifiers: [.command, .shift])"))
        XCTAssertFalse(shellSource.contains(".keyboardShortcut(.escape, modifiers: [])"))
        XCTAssertFalse(captureSource.contains(".keyboardShortcut(.escape, modifiers: [])"))
        XCTAssertTrue(shellSource.contains("@Environment(\\.accessibilityReduceMotion)"))
        XCTAssertTrue(shellSource.contains("accessibilityReduceMotion ? nil : .easeInOut"))
        XCTAssertTrue(shellSource.contains("@Environment(\\.colorSchemeContrast)"))
        XCTAssertTrue(captureSource.contains("@Environment(\\.colorSchemeContrast)"))
        XCTAssertTrue(shellSource.contains("colorSchemeContrast == .increased"))
        XCTAssertTrue(captureSource.contains("colorSchemeContrast == .increased"))
        let joinPrompt = DesktopCalendarPrompt(
            id: "join-prompt",
            kind: .join,
            eventId: "event",
            title: "Встреча началась",
            message: "Открыть встречу?",
            primaryActionTitle: "Открыть встречу",
            accessibilityLabel: "Встреча началась"
        )
        XCTAssertTrue(
            CaptureControlView.shouldShowDirectRecordButton(
                for: nil,
                calendarPrompt: joinPrompt
            )
        )
    }

    func testDesktopCabinetCopyStaysCleanRoomAndProductFacing() {
        let copy = [
            DesktopCabinetWorkspaceView.loadingTitle,
            DesktopCabinetWorkspaceView.workspaceAccessibilityLabel,
            DesktopCabinetState.offline.unavailableTitle,
            DesktopCabinetState.offline.userMessage,
            DesktopMeetingShellChrome.compactRailStartLabel,
            DesktopMeetingShellChrome.compactRailStopLabel
        ]

        for text in copy {
            XCTAssertFalse(text.localizedCaseInsensitiveContains("krisp"))
            XCTAssertFalse(text.localizedCaseInsensitiveContains("webview"))
            XCTAssertFalse(text.localizedCaseInsensitiveContains("api"))
            XCTAssertFalse(text.localizedCaseInsensitiveContains("route"))
            XCTAssertFalse(text.localizedCaseInsensitiveContains("@"))
            XCTAssertFalse(text.localizedCaseInsensitiveContains("/Users/"))
        }
    }

    func testUnavailableWorkspaceCentersHumanRecoveryAtShellSize() throws {
        let source = try String(
            contentsOf: Self.repositoryRoot()
                .appendingPathComponent("apps/macos/RecApp/Sources/Cabinet/DesktopCabinetWorkspaceView.swift"),
            encoding: .utf8
        )

        XCTAssertTrue(source.contains("VStack(alignment: .center"))
        XCTAssertTrue(source.contains(".multilineTextAlignment(.center)"))
        XCTAssertTrue(source.contains("maxHeight: .infinity,\n            alignment: .center"))
        XCTAssertTrue(source.contains("DesktopMeetingShellChrome.minimumInteractiveTarget"))
        XCTAssertTrue(source.contains("activeCabinetState.recoverySystemImage"))
        XCTAssertTrue(source.contains("accessibilityElement(children: recoveryTarget == nil ? .combine : .contain)"))
        XCTAssertEqual(DesktopCabinetState.offline.recoveryActionTitle, "Повторить")
        XCTAssertFalse(DesktopCabinetState.offline.userMessage.localizedCaseInsensitiveContains("сервером rec"))
        XCTAssertFalse(DesktopCabinetState.offline.userMessage.localizedCaseInsensitiveContains("пароли календаря"))
    }

    func testStartupPermissionOnboardingTracksBothMacPermissions() {
        XCTAssertTrue(
            DesktopPermissionOnboardingStatus(
                microphone: .granted,
                systemAudio: .granted
            ).isReady
        )
        XCTAssertFalse(
            DesktopPermissionOnboardingStatus(
                microphone: .granted,
                systemAudio: .unknown
            ).isReady
        )
        XCTAssertEqual(
            DesktopPermissionOnboardingSettings.microphoneURL.scheme,
            "x-apple.systempreferences"
        )
        XCTAssertEqual(
            DesktopPermissionOnboardingSettings.screenAndSystemAudioURL.scheme,
            "x-apple.systempreferences"
        )
        XCTAssertEqual(
            DesktopPermissionOnboardingAccessibilityIdentifier.page,
            "desktop.permissionOnboarding.page"
        )
    }

    func testStartupPermissionOnboardingCopyKeepsManualRecordingBoundary() {
        let copy = [
            DesktopPermissionOnboardingView.title,
            DesktopPermissionOnboardingView.subtitle,
            DesktopPermissionOnboardingView.systemAudioStepDetail,
            DesktopPermissionOnboardingView.startStepTitle,
            DesktopPermissionOnboardingView.startStepDetail
        ]

        XCTAssertTrue(DesktopPermissionOnboardingView.recordingBoundaryDetail.contains("запись не идет"))
        XCTAssertTrue(DesktopPermissionOnboardingView.systemAudioStepDetail.contains("не сохраняет видео экрана"))
        XCTAssertTrue(DesktopPermissionOnboardingView.restartDetail.contains("можно перезапустить"))
        XCTAssertTrue(DesktopPermissionOnboardingView.startStepDetail.contains("кнопку записи"))
        XCTAssertEqual(DesktopPermissionOnboardingView.openSettingsTitle, "Открыть настройки")
        XCTAssertEqual(DesktopPermissionOnboardingView.retryTitle, "Проверить еще раз")
        XCTAssertEqual(DesktopPermissionOnboardingView.restartTitle, "Перезапустить GRAF")
        XCTAssertTrue(DesktopPermissionOnboardingView.microphoneDeniedDetail.contains("Откройте настройки"))
        XCTAssertEqual(
            DesktopPermissionOnboardingAccessibilityIdentifier.restartButton,
            "desktop.permissionOnboarding.restart"
        )
        XCTAssertEqual(
            DesktopPermissionOnboardingAccessibilityIdentifier.laterButton,
            "desktop.permissionOnboarding.later"
        )
        for text in copy {
            XCTAssertFalse(text.localizedCaseInsensitiveContains("krisp"))
            XCTAssertFalse(text.localizedCaseInsensitiveContains("api"))
            XCTAssertFalse(text.localizedCaseInsensitiveContains("@"))
            XCTAssertFalse(text.localizedCaseInsensitiveContains("/Users/"))
        }
    }

    func testPermissionSetupIsExplicitAndCannotResumeARecordingCommand() throws {
        let source = try String(contentsOf: Self.repositoryRoot()
            .appendingPathComponent("apps/macos/RecApp/Sources/AppShell/ContentView.swift"), encoding: .utf8)
        func block(_ start: String, _ end: String) throws -> String {
            let a = try XCTUnwrap(source.range(of: start))
            let b = try XCTUnwrap(source[a.upperBound...].range(of: end))
            return String(source[a.lowerBound..<b.lowerBound])
        }
        let refresh = try block("    private func refreshPermissionOnboarding(", "    private func requestStartupMicrophonePermission")
        XCTAssertFalse(refresh.contains("permissionOnboardingPresented ="), "Refresh must never open or dismiss setup")
        XCTAssertFalse(refresh.contains("startManualRecording("))
        let setup = try block("    private func presentPermissionSetup()", "    private func refreshPermissionOnboarding(")
        XCTAssertTrue(setup.contains("dismissMeetingDetectionPrompt()"))
        XCTAssertTrue(setup.contains(".retryable(reason: \"permission_setup_in_progress\")"))
        let start = try block("    private func startManualRecording(", "    private func stopManualRecording(")
        XCTAssertFalse(start.contains("requestPermission"), "Recording must never request a permission and then continue capture")
        let preflight = try XCTUnwrap(start.range(of: "guard effectivePermissionOnboardingStatus.isReady"))
        let preparing = try XCTUnwrap(start.range(of: "captureController.beginPreparing("))
        XCTAssertLessThan(preflight.lowerBound, preparing.lowerBound)
        XCTAssertTrue(start.contains("guard !permissionSetupBlocksRecording"))
        XCTAssertTrue(source.contains("permissionOperationInProgress && effectivePermissionOnboardingStatus.isReady"), "Pending permission work must block Record, but leave the separate setup entry available")
        let restart = try block("    private func restartGRAFAfterPermissionChange()", "    private func refreshCalendarReminder(")
        XCTAssertTrue(restart.contains("guard !protectedUpdateWork.isProtected, !permissionOperationInProgress"))
        XCTAssertFalse(source.contains("systemAudioPermissionTransitionRequiresRestart"))
        XCTAssertFalse(source.contains("requestPermissionForSettings()"))
        let settings = try block("    private func openPermissionSettings(", "    private func restartGRAFAfterPermissionChange()")
        XCTAssertFalse(settings.contains("permissionRecoverySuggested = true"))
        XCTAssertTrue(settings.contains("NSWorkspace.shared.open(url) ? nil"))
        let authorizer = try String(contentsOf: Self.repositoryRoot()
            .appendingPathComponent("apps/macos/RecApp/Sources/Capture/SystemAudioCaptureService.swift"), encoding: .utf8)
        let consent = try XCTUnwrap(authorizer.range(of: "guard observedState == .granted else"))
        let query = try XCTUnwrap(authorizer.range(of: "SCShareableContent.getExcludingDesktopWindows"))
        XCTAssertLessThan(consent.lowerBound, query.lowerBound)
    }

    func testDesktopAppKeepsSetupIntentAndDismissesOtherSheetsBeforeTerminationCleanup() throws {
        let root = try Self.repositoryRoot()
        let content = try String(contentsOf: root.appendingPathComponent("apps/macos/RecApp/Sources/AppShell/ContentView.swift"), encoding: .utf8)
        let delegate = try String(contentsOf: root.appendingPathComponent("apps/macos/RecApp/Sources/AppShell/AppLifecycleDelegate.swift"), encoding: .utf8)

        XCTAssertTrue(content.contains("@AppStorage(\"permissionOnboarding.active\") private var permissionOnboardingPresented = false"))
        XCTAssertFalse(content.contains(".sheet(isPresented: $permissionOnboardingPresented)"))
        XCTAssertTrue(content.contains("permissionOnboardingPresented || firstRunWizardPresented"))
        XCTAssertTrue(content.contains(".disabled(isOnboardingOverlayVisible)"))
        XCTAssertTrue(content.contains(".accessibilityHidden(isOnboardingOverlayVisible)"))
        XCTAssertEqual(content.components(separatedBy: "permissionOnboardingPresented = false").count - 1, 3)
        let cleanupStart = try XCTUnwrap(content.range(of: ".onReceive(NotificationCenter.default.publisher(for: .twoBrainRecApplicationShouldTerminate))"))
        let cleanupEnd = try XCTUnwrap(content[cleanupStart.upperBound...].range(of: ".onReceive("))
        XCTAssertFalse(content[cleanupStart.lowerBound..<cleanupEnd.lowerBound].contains("permissionOnboardingPresented = false"))
        let restartStart = try XCTUnwrap(content.range(of: "private func restartGRAFAfterPermissionChange()"))
        let restartEnd = try XCTUnwrap(content[restartStart.upperBound...].range(of: "private func refreshCalendarReminder"))
        XCTAssertFalse(content[restartStart.lowerBound..<restartEnd.lowerBound].contains("permissionOnboardingPresented = false"))
        XCTAssertTrue(content.contains("permissionOnboardingRequestInProgress = false"))
        XCTAssertTrue(content.contains("dismissMeetingDetectionPrompt()"))
        XCTAssertTrue(delegate.contains("dismissModalWindowsForTermination()"))
        XCTAssertTrue(delegate.contains("window.endSheet(attachedSheet)"))
        XCTAssertTrue(delegate.contains("sheetParent.endSheet(window)"))
        XCTAssertTrue(delegate.contains("NSApp.modalWindow"))
        XCTAssertTrue(delegate.contains("NSApp.abortModal()"))
        XCTAssertTrue(delegate.contains("window.orderOut(nil)"))
        XCTAssertTrue(delegate.contains("window.close()"))
    }

    func testDesktopAppDoesNotRequestPermissionsDuringTerminationCleanup() throws {
        let source = try String(
            contentsOf: Self.repositoryRoot()
                .appendingPathComponent("apps/macos/RecApp/Sources/AppShell/ContentView.swift"),
            encoding: .utf8
        )
        let terminationStart = try XCTUnwrap(
            source.range(of: "private func beginApplicationTerminationCleanup()")
        )
        let terminationEnd = try XCTUnwrap(
            source[terminationStart.upperBound...].range(of: "private func synchronizeRecordingDeletionsLoop()")
        )
        let block = source[terminationStart.lowerBound..<terminationEnd.lowerBound]

        XCTAssertFalse(block.contains("requestStartupMicrophonePermission"))
        XCTAssertFalse(block.contains("requestStartupSystemAudioPermission"))
        XCTAssertFalse(block.contains("openPermissionSettings"))
        XCTAssertTrue(block.contains("releaseCaptureResourcesForAppExit()"))
    }

    func testCalendarPromptAccessibilityCopyPreservesManualRecordingBoundary() {
        let label = SystemAudioStatusLabels.calendarPromptAccessibilityLabel(
            title: SystemAudioStatusLabels.calendarGenericMeetingTitle,
            action: SystemAudioStatusLabels.calendarPromptRecordActionTitle
        )

        XCTAssertEqual(SystemAudioAccessibilityIdentifier.calendarPrompt, "systemAudio.calendar.prompt")
        XCTAssertEqual(SystemAudioAccessibilityIdentifier.calendarPromptPrimaryButton, "systemAudio.calendar.prompt.primary")
        XCTAssertEqual(SystemAudioAccessibilityIdentifier.calendarPromptDismissButton, "systemAudio.calendar.prompt.dismiss")
        XCTAssertTrue(label.contains("Запись не начинается автоматически"))
        XCTAssertFalse(label.localizedCaseInsensitiveContains("@"))
        XCTAssertFalse(label.localizedCaseInsensitiveContains("http"))
    }

    func testMeetingDetectionAccessibilityCopyDoesNotMentionRawLogsOrSecrets() {
        let label = SystemAudioStatusLabels.meetingDetectionAccessibilityLabel(
            status: "Определение включено",
            health: "Работает в фоне"
        )

        XCTAssertTrue(label.contains(SystemAudioStatusLabels.meetingDetectionSettingsTitle))
        XCTAssertFalse(label.localizedCaseInsensitiveContains("raw"))
        XCTAssertFalse(label.localizedCaseInsensitiveContains("log"))
        XCTAssertFalse(label.localizedCaseInsensitiveContains("token"))
        XCTAssertFalse(label.localizedCaseInsensitiveContains("@"))
    }

    func testMeetingDetectionSettingsExposeDetectAndAskAndAutoRecordList() throws {
        let source = try String(
            contentsOf: Self.repositoryRoot()
                .appendingPathComponent(
                    "apps/macos/RecApp/Sources/MeetingDetection/MeetingDetectionSettingsView.swift"
                ),
            encoding: .utf8
        )

        XCTAssertTrue(source.contains("ScrollView"))
        XCTAssertEqual(MeetingDetectionSettingsView.pageTitle, "Запись встреч")
        XCTAssertEqual(MeetingDetectionSettingsView.autoRecordSectionTitle, "Автозапись для приложений")
        XCTAssertEqual(MeetingDetectionSettingsView.applyToAllTitle, "Для всех приложений")
        XCTAssertTrue(source.contains("meetingDetection.settings.pageTitle"))
        XCTAssertTrue(source.contains("meetingDetection.settings.autoRecordSection"))
        XCTAssertTrue(source.contains("meetingDetection.settings.applyToAll"))
        XCTAssertFalse(source.contains("Не удалось прочитать сохраненные правила."))
        let askText = try XCTUnwrap(MeetingDetectionSettingsView.ruleExplanation(for: .ask))
        XCTAssertTrue(askText.contains("8 секунд"))
        XCTAssertTrue(askText.contains("запись начнется сама"), "Подпись не должна скрывать, что запись начнется без ответа")
        XCTAssertTrue(try XCTUnwrap(MeetingDetectionSettingsView.ruleExplanation(for: .always)).contains("без карточки и отсчета"))
        XCTAssertNotNil(MeetingDetectionSettingsView.ruleExplanation(for: .never))
        XCTAssertNil(MeetingDetectionSettingsView.ruleExplanation(for: nil))
        XCTAssertEqual(LocalSettingsSection.billing.title, "Оплата")
        XCTAssertFalse(source.contains("Изменения сохраняются автоматически"))
        XCTAssertTrue(source.contains("meetingDetection.settings.mixedRulesNote"))
        XCTAssertTrue(GrafL10n.tr("meetingDetection.settings.mixedRulesNote").contains("Для приложений выбраны разные правила"))
        XCTAssertFalse(source.contains("после загрузки реестра"))
        XCTAssertTrue(source.contains("Button(GrafL10n.tr(\"common.retry\"))"))
        XCTAssertEqual(GrafL10n.tr("common.retry"), "Повторить")
        XCTAssertTrue(source.contains("meetingDetection.settings.saveFailed"))
        XCTAssertTrue(GrafL10n.tr("meetingDetection.settings.saveFailed").contains("Не сохранено."))
        XCTAssertTrue(source.contains("ForEach(filteredTargets"))
        XCTAssertTrue(source.contains("AutomaticRecordingRulePicker"))
        XCTAssertTrue(source.contains("bulkRuleBinding"))
        XCTAssertTrue(source.contains("rule.displayName"))
        XCTAssertTrue(
            source.contains("selection: ruleBinding(for: target.id),\n                                        isDisabled: promptCapableTargets.isEmpty || !settingsAvailable")
                || source.components(separatedBy: "isDisabled: promptCapableTargets.isEmpty || !settingsAvailable").count == 3,
            "Per-app rules must be disabled while stored settings are unavailable"
        )
        XCTAssertTrue(source.contains("Text(GrafL10n.tr(\"meetingDetection.settings.mixedRulesOption\")).tag(nil as AutomaticRecordingRule?)"))
        XCTAssertEqual(GrafL10n.tr("meetingDetection.settings.mixedRulesOption"), "Разные правила")
        XCTAssertTrue(source.contains("Picker(title, selection: pickerSelection)"))
        XCTAssertTrue(source.contains("TextField(GrafL10n.tr(\"meetingDetection.settings.searchPlaceholder\"), text: $search)"))
        XCTAssertEqual(GrafL10n.tr("meetingDetection.settings.searchPlaceholder"), "Выберите приложение или начните вводить")
        XCTAssertTrue(source.contains("Self.matchesAppSearch($0.displayName, query: search)"))
        XCTAssertTrue(MeetingDetectionSettingsView.matchesAppSearch("Zoom Rooms", query: "  zoom   rooms "))
        XCTAssertTrue(MeetingDetectionSettingsView.matchesAppSearch("UTC−05:00", query: " utc–05 "))
        XCTAssertFalse(MeetingDetectionSettingsView.matchesAppSearch("Telemost", query: "zoom"))
        XCTAssertFalse(source.contains(".frame(width: 112"))
        XCTAssertFalse(source.contains("app.dashed"))
        XCTAssertTrue(source.contains(".disabled(isDisabled)"))
        XCTAssertFalse(source.contains(".disabled(currentPolicy?.isActive() != true)"))
        XCTAssertFalse(source.contains("settings.detectionMode"))
        XCTAssertFalse(source.contains("Разрешить запуск записи после таймера"))
        XCTAssertFalse(source.contains("Запрашивать запись"))
        XCTAssertTrue(source.contains("setRecordingRule"))
        XCTAssertTrue(source.contains("MeetingTargetRegistryStore"))
        XCTAssertTrue(source.contains("twoBrainRecMeetingTargetRegistryDidChange"))
        XCTAssertFalse(source.localizedCaseInsensitiveContains("diagnostic"))
    }

    func testEmbeddedSettingsRouteOpensNativeMeetingDetectionWindow() throws {
        let source = try String(
            contentsOf: Self.repositoryRoot()
                .appendingPathComponent(
                    "apps/macos/RecApp/Sources/Cabinet/EmbeddedCabinetWebView.swift"
                ),
            encoding: .utf8
        )

        XCTAssertTrue(source.contains("decision.route.kind == .meetingDetectionSettings"))
        XCTAssertFalse(source.contains("onOpenNotificationSettings"))
        XCTAssertTrue(source.contains("navigationController.cancelPendingNavigation(webView: webView)"))
        XCTAssertTrue(source.contains("onOpenMeetingDetectionSettings()"))
        XCTAssertTrue(source.contains("decisionHandler(.cancel)"))
    }

    @MainActor
    func testDesktopAppInstallsStandardEditMenuCommandsForEmbeddedCabinetFields() throws {
        let menu = AppMenuBuilder.makeMenu(zoomTarget: NSObject())
        let edit = try XCTUnwrap(menu.items.first { $0.submenu?.title == "Правка" }?.submenu)
        for command in [
            #selector(NSText.cut(_:)),
            #selector(NSText.copy(_:)),
            #selector(NSText.paste(_:)),
            #selector(NSText.selectAll(_:))
        ] {
            XCTAssertTrue(edit.items.contains { $0.action == command }, "Missing edit command \(command)")
        }
        XCTAssertTrue(menu.items.contains { $0.submenu?.title == "Вид" })
    }

    func testNotificationControlsKeepLifecycleAndSettingsRoutesAfterIntegration() throws {
        let root = try Self.repositoryRoot()
        let app = try String(contentsOf: root.appendingPathComponent("apps/macos/RecApp/Sources/AppShell/ContentView.swift"), encoding: .utf8)
        func section(_ source: String, from start: String, to end: String) throws -> String {
            let opening = try XCTUnwrap(source.range(of: start), "Missing route boundary: \(start)")
            let closing = try XCTUnwrap(source.range(of: end, range: opening.upperBound..<source.endIndex),
                                       "Missing route boundary: \(end)")
            return String(source[opening.upperBound..<closing.lowerBound])
        }
        let warning = try XCTUnwrap(app.components(separatedBy: "private var meetingMuteTruthWarningText").last)
            .components(separatedBy: "\n    }").first ?? ""
        XCTAssertTrue(warning.contains("localRecordingActive || recordingStopInProgress"))
        XCTAssertFalse(warning.contains("localRecordingManifest"), "Historical truth must not keep an active-capture warning visible")
        let actions = try section(app, from: "private func syncControlPanel()", to: "private var trayRecordingState")
        let recordingRoute = try section(actions, from: "case .localRecording(let sessionID):",
                                         to: "DesktopControlModel.shared.update(controlPanelSnapshot)")
        XCTAssertTrue(recordingRoute.contains("guard captureSession?.id == sessionID || uploadQueueItems.contains(where: { $0.sessionId == sessionID }) else { return }"))
        XCTAssertTrue(recordingRoute.contains("DesktopControlModel.shared.showRecording(sessionID)"))
        XCTAssertTrue(recordingRoute.contains("openMeetingsFromTray()"))
        for retiredCase in ["case .settings:", "case .localRecordings:", "case .permissions:"] {
            XCTAssertFalse(actions.contains(retiredCase), "Settings and permissions no longer belong to the notification dispatcher")
        }
        XCTAssertFalse(actions.contains("permissionOnboardingPresented = true"))

        // These live capture controls own settings/permission recovery after T018.
        let capture = try section(app, from: "CaptureControlView(",
                                  to: ".accessibilityIdentifier(DesktopCabinetAccessibilityIdentifier.captureRegion)")
        let settingsRoute = try section(capture, from: "onMeetingDetectionSettings: {", to: "onPermissionRecovery: {")
        XCTAssertTrue(settingsRoute.contains("(NSApp.delegate as? AppLifecycleDelegate)?.openLocalRecordingSettings()"))
        let permissionRoute = try section(capture, from: "onPermissionRecovery: {", to: "}")
        XCTAssertTrue(permissionRoute.contains("presentPermissionSetup()"))
        XCTAssertFalse(permissionRoute.contains("permissionOnboardingPresented = true"), "Recovery must use the guarded entry point")
        let delegate = try String(contentsOf: root.appendingPathComponent("apps/macos/RecApp/Sources/AppShell/AppLifecycleDelegate.swift"), encoding: .utf8)
        XCTAssertTrue(delegate.contains("func openLocalRecordingSettings() { openSettingsSection(\"recording\") }"))
        let permissionSetup = try section(app, from: "private func presentPermissionSetup()", to: "private func refreshPermissionOnboarding(")
        XCTAssertTrue(permissionSetup.contains("guard !protectedUpdateWork.isProtected else { return }"))
        XCTAssertTrue(permissionSetup.contains("refreshPermissionOnboardingWithFunctionalProbe"))

        let captureView = try String(contentsOf: root.appendingPathComponent("apps/macos/RecApp/Sources/Capture/CaptureControlViewCore.swift"), encoding: .utf8)
        XCTAssertTrue(captureView.contains("Button(action: onMeetingDetectionSettings)"))
        XCTAssertTrue(captureView.contains("Button(action: readinessStatus.isReady ? onRecord : onPermissionRecovery)"))
        XCTAssertTrue(captureView.contains("Button(GrafL10n.tr(\"captureControl.configureAccess\"), action: onPermissionRecovery)"))
        XCTAssertEqual(GrafL10n.tr("captureControl.configureAccess"), "Настроить доступы")
        let settings = try String(contentsOf: root.appendingPathComponent("apps/macos/RecApp/Sources/MeetingDetection/MeetingDetectionSettingsView.swift"), encoding: .utf8)
        XCTAssertFalse(settings.contains(".frame(width: Self.windowSize.width, height: Self.windowSize.height)"))
    }

    func testNotificationSettingsUseOnlyCustomDeliveryAndPreserveSignInBoundary() throws {
        let source = try String(
            contentsOf: Self.repositoryRoot()
                .appendingPathComponent("apps/macos/RecApp/Sources/Notifications/DesktopNotificationPresenter.swift"),
            encoding: .utf8
        )

        XCTAssertFalse(source.contains("requestPermission"))
        XCTAssertFalse(source.contains("openSystemSettings"))
        XCTAssertTrue(source.contains("preference(\\.quiet)"))
        XCTAssertTrue(source.contains("notif.settings.signInRequired"))
        XCTAssertEqual(GrafL10n.tr("notif.settings.signInRequired"), "Войдите в GRAF, чтобы сохранить настройки для своего аккаунта.")
        XCTAssertTrue(source.contains(".disabled(!presenter.canEdit)"))
    }

    private static func repositoryRoot() throws -> URL {
        var candidate = URL(fileURLWithPath: #filePath)
        while candidate.path != "/" {
            let appSourceURL = candidate.appendingPathComponent("apps/macos/RecApp/Sources/AppShell/ContentView.swift")
            if FileManager.default.fileExists(atPath: appSourceURL.path) {
                return candidate
            }
            candidate.deleteLastPathComponent()
        }
        throw NSError(
            domain: "AppControlAccessibilityTests",
            code: 1,
            userInfo: [NSLocalizedDescriptionKey: "Repository root not found"]
        )
    }
}
#endif
