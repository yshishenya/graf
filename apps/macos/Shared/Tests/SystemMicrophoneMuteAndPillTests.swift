import Foundation
import Testing
@testable import TwoBrainRecAppCore
import TwoBrainRecShared

private final class FakeMuteBackend: SystemMicrophoneMuteBackend, @unchecked Sendable {
    var defaultUID: String? = "mic-1"
    var mutedByDevice: [String: Bool] = [:]
    var channelMutedByDevice: [String: [UInt32: Bool]] = [:]
    var supportsMuteByDevice: [String: Bool] = ["mic-1": true, "mic-2": true]
    var volumesByDevice: [String: [UInt32: Float]] = ["mic-1": [1: 0.72, 2: 0.48]]
    var supportsVolumeByDevice: [String: Bool] = ["mic-1": true, "mic-2": true]
    var muteElementsToReturn: [UInt32] = [0]
    var lockExternalMute = false
    var failSetMuted = false
    var failSetChannelMuted = false
    var failSetUniformVolume = false
    var setMutedCalls: [(device: String, muted: Bool)] = []
    var setChannelVolumesCalls: [(device: String, volumes: [UInt32: Float])] = []
    var setUniformVolumeCalls: [(device: String, volume: Float)] = []
    var observeCalls: [(device: String, followDefault: Bool, observeVolume: Bool)] = []
    var stopObservingCount = 0

    func defaultInputDeviceUID() -> String? { defaultUID }

    func readMuted(deviceUID: String) -> Bool? {
        guard supportsMuteByDevice[deviceUID] == true else { return nil }
        if let channels = channelMutedByDevice[deviceUID], !channels.isEmpty {
            return channels.values.allSatisfy { $0 }
        }
        return mutedByDevice[deviceUID] ?? false
    }

    func readChannelMuted(deviceUID: String) -> [UInt32: Bool] {
        guard supportsMuteByDevice[deviceUID] == true else { return [:] }
        return channelMutedByDevice[deviceUID] ?? [:]
    }

    func setChannelMuted(_ mutedByElement: [UInt32: Bool], deviceUID: String) -> Bool {
        guard supportsMuteByDevice[deviceUID] == true, !failSetChannelMuted else { return false }
        channelMutedByDevice[deviceUID] = mutedByElement
        mutedByDevice[deviceUID] = mutedByElement.values.allSatisfy { $0 }
        return true
    }

    func setMuted(_ muted: Bool, deviceUID: String, elements: [UInt32]?) -> [UInt32]? {
        setMutedCalls.append((deviceUID, muted))
        guard supportsMuteByDevice[deviceUID] == true, !failSetMuted else { return nil }
        if !muted && lockExternalMute {
            return muteElementsToReturn
        }
        if var channels = channelMutedByDevice[deviceUID], !channels.isEmpty {
            for key in channels.keys { channels[key] = muted }
            channelMutedByDevice[deviceUID] = channels
        }
        mutedByDevice[deviceUID] = muted
        return elements ?? muteElementsToReturn
    }

    func readChannelVolumes(deviceUID: String) -> [UInt32: Float] {
        guard supportsVolumeByDevice[deviceUID] == true else { return [:] }
        return volumesByDevice[deviceUID] ?? [:]
    }

    func setChannelVolumes(_ volumes: [UInt32: Float], deviceUID: String) -> Bool {
        setChannelVolumesCalls.append((deviceUID, volumes))
        guard supportsVolumeByDevice[deviceUID] == true else { return false }
        volumesByDevice[deviceUID] = volumes
        return true
    }

    func setUniformVolume(_ volume: Float, deviceUID: String, preferredElements: [UInt32]?) -> [UInt32]? {
        setUniformVolumeCalls.append((deviceUID, volume))
        guard supportsVolumeByDevice[deviceUID] == true, !failSetUniformVolume else { return nil }
        let elems = preferredElements ?? Array((volumesByDevice[deviceUID] ?? [:]).keys.sorted())
        guard !elems.isEmpty else { return nil }
        var updated = volumesByDevice[deviceUID] ?? [:]
        for el in elems { updated[el] = volume }
        volumesByDevice[deviceUID] = updated
        return elems
    }

    func startObserving(
        deviceUID: String,
        followDefaultInput: Bool,
        observeVolume: Bool,
        handler: @escaping @Sendable (SystemMicrophoneExternalEvent) -> Void
    ) {
        observeCalls.append((deviceUID, followDefaultInput, observeVolume))
    }

    func stopObserving() {
        stopObservingCount += 1
    }
}

private final class InMemoryRecoveryStore: SystemMicrophoneMuteRecoveryStoring, @unchecked Sendable {
    var saved: SystemMicrophoneMuteSnapshot?
    var saveHistory: [SystemMicrophoneMuteSnapshot] = []
    var clearCount = 0

    func loadSnapshot() -> SystemMicrophoneMuteSnapshot? { saved }

    func saveSnapshot(_ snapshot: SystemMicrophoneMuteSnapshot) {
        saved = snapshot
        saveHistory.append(snapshot)
    }

    func clearSnapshot() {
        saved = nil
        clearCount += 1
    }
}

private final class FakeHotkeyRegistrar: GlobalHotkeyRegistering {
    var occupiedLabels: Set<String> = []
    var registeredBinding: GlobalHotkeyBinding?
    var unregisterCount = 0
    var handler: (@MainActor () -> Void)?

    func register(binding: GlobalHotkeyBinding, handler: @escaping @MainActor () -> Void) -> Bool {
        if occupiedLabels.contains(binding.displayLabel) { return false }
        registeredBinding = binding
        self.handler = handler
        return true
    }

    func unregister() {
        registeredBinding = nil
        handler = nil
        unregisterCount += 1
    }
}

private final class FakeClock: @unchecked Sendable {
    var current = Date(timeIntervalSince1970: 1_700_000_000)
    func now() -> Date { current }
}

@MainActor
struct SystemMicrophoneMuteAndPillTests {
    @Test func mutePropertySavesJournalBeforeMutationAndRestoresOnResume() {
        let backend = FakeMuteBackend()
        let store = InMemoryRecoveryStore()
        let clock = FakeClock()
        let controller = SystemMicrophoneMuteController(backend: backend, recoveryStore: store, now: clock.now)

        controller.beginMonitoring(selectedDeviceUID: nil)
        let result = controller.applyMute(selectedDeviceUID: nil, origin: .userControl)

        #expect(result == .mutedSystemAndRecording(method: .muteProperty))
        #expect(controller.activeScope == .systemAndRecording)
        #expect(backend.mutedByDevice["mic-1"] == true)
        #expect(store.saveHistory.count == 2)
        #expect(store.saved?.deviceUID == "mic-1")
        #expect(store.saved?.method == .muteProperty)

        let restored = controller.restoreForResume(selectedDeviceUID: nil, origin: .userControl)
        #expect(restored)
        #expect(backend.mutedByDevice["mic-1"] == false)
        #expect(store.saved == nil)
        #expect(controller.activeScope == .none)
        #expect(controller.ownedSnapshot == nil)
    }

    @Test func volumeFallbackPreservesPerChannelBalanceAndReassertsAgcWithCap() {
        let backend = FakeMuteBackend()
        backend.supportsMuteByDevice["mic-1"] = false
        backend.volumesByDevice["mic-1"] = [1: 0.72, 2: 0.48]
        let store = InMemoryRecoveryStore()
        let clock = FakeClock()
        let controller = SystemMicrophoneMuteController(backend: backend, recoveryStore: store, now: clock.now)
        var conflicts = 0
        controller.onExternalUnmuteConflict = { conflicts += 1 }

        controller.beginMonitoring(selectedDeviceUID: "mic-1")
        let result = controller.applyMute(selectedDeviceUID: "mic-1", origin: .userControl)

        #expect(result == .mutedSystemAndRecording(method: .volumeFallback))
        #expect(backend.volumesByDevice["mic-1"] == [1: 0.0, 2: 0.0])
        #expect(backend.observeCalls.last?.observeVolume == true)

        // Выходим из окна подавления собственных изменений (0.6 с).
        clock.current = clock.current.addingTimeInterval(1.0)
        for _ in 0..<3 {
            controller.handleExternalEvent(.volumeRaisedWhileMuted(volume: 0.6))
            clock.current = clock.current.addingTimeInterval(1.0)
        }
        #expect(conflicts == 0)
        #expect(backend.setUniformVolumeCalls.count == 4) // 1 начальный + 3 повторных

        // 4-я попытка AGC в окне 10 секунд должна перевести состояние в конфликт.
        controller.handleExternalEvent(.volumeRaisedWhileMuted(volume: 0.6))
        #expect(conflicts == 1)
        #expect(controller.activeScope == .externalUnmuteConflict)

        let restored = controller.restoreForResume(selectedDeviceUID: "mic-1", origin: .userControl)
        #expect(restored)
        #expect(backend.volumesByDevice["mic-1"] == [1: 0.72, 2: 0.48])
    }

    @Test func doesNotTakeOwnershipWhenAlreadyMutedExternally() {
        let backend = FakeMuteBackend()
        backend.mutedByDevice["mic-1"] = true
        let store = InMemoryRecoveryStore()
        let controller = SystemMicrophoneMuteController(backend: backend, recoveryStore: store)

        controller.beginMonitoring(selectedDeviceUID: "mic-1")
        let result = controller.applyMute(selectedDeviceUID: "mic-1", origin: .userControl)

        #expect(result == .alreadyMutedExternally)
        #expect(controller.ownedSnapshot == nil)
        #expect(controller.activeScope == .externalSystem)
        #expect(backend.setMutedCalls.isEmpty)

        // Остановка записи не должна снимать чужой аппаратный Mute.
        controller.endMonitoringAndRestore(reason: "stop")
        #expect(backend.mutedByDevice["mic-1"] == true)
    }

    @Test func explicitUserUnmuteAttemptsExternalUnmuteAndWarnsWhenLocked() {
        let backend = FakeMuteBackend()
        backend.mutedByDevice["mic-1"] = true
        backend.lockExternalMute = true
        let store = InMemoryRecoveryStore()
        let controller = SystemMicrophoneMuteController(backend: backend, recoveryStore: store)

        _ = controller.applyMute(selectedDeviceUID: "mic-1", origin: .externalSystemMute)
        let restored = controller.restoreForResume(selectedDeviceUID: "mic-1", origin: .userControl)

        #expect(!restored)
        #expect(backend.setMutedCalls.count == 1)
        #expect(backend.setMutedCalls[0].muted == false)
    }

    @Test func rollbackAfterFailedPauseRestoresOsMute() {
        let backend = FakeMuteBackend()
        let store = InMemoryRecoveryStore()
        let controller = SystemMicrophoneMuteController(backend: backend, recoveryStore: store)

        _ = controller.applyMute(selectedDeviceUID: "mic-1", origin: .userControl)
        #expect(backend.mutedByDevice["mic-1"] == true)

        controller.rollbackAfterFailedPause()
        #expect(backend.mutedByDevice["mic-1"] == false)
        #expect(controller.ownedSnapshot == nil)
        #expect(controller.activeScope == .none)
        #expect(store.saved == nil)
    }

    @Test func recoverIfNeededRestoresOnlyIfStillMutedAndClearsJournal() {
        let backend = FakeMuteBackend()
        backend.mutedByDevice["mic-1"] = true
        let store = InMemoryRecoveryStore()
        store.saved = SystemMicrophoneMuteSnapshot(
            deviceUID: "mic-1",
            method: .muteProperty,
            previousMuted: false,
            channelElements: [0]
        )
        let controller = SystemMicrophoneMuteController(backend: backend, recoveryStore: store)

        #expect(controller.recoverIfNeeded())
        #expect(backend.mutedByDevice["mic-1"] == false)
        #expect(store.saved == nil)

        // Если пользователь уже сам включил микрофон — не отправляем лишний setMuted.
        backend.setMutedCalls.removeAll()
        backend.mutedByDevice["mic-1"] = false
        store.saved = SystemMicrophoneMuteSnapshot(
            deviceUID: "mic-1",
            method: .muteProperty,
            previousMuted: false,
            channelElements: [0]
        )
        #expect(controller.recoverIfNeeded())
        #expect(backend.setMutedCalls.isEmpty)
        #expect(store.saved == nil)

        // Недоступное устройство (readMuted/readChannelVolumes == nil/[]) сохраняет журнал до переподключения.
        backend.supportsMuteByDevice["usb-offline"] = false
        store.saved = SystemMicrophoneMuteSnapshot(
            deviceUID: "usb-offline",
            method: .muteProperty,
            previousMuted: false,
            channelElements: [0]
        )
        #expect(!controller.recoverIfNeeded())
        #expect(store.saved != nil)
        store.saved = SystemMicrophoneMuteSnapshot(
            deviceUID: "usb-offline",
            method: .volumeFallback,
            previousMuted: false,
            previousChannelVolumes: [1: 0.7],
            channelElements: [1]
        )
        #expect(!controller.recoverIfNeeded())
        #expect(store.saved != nil)
    }

    @Test func externalMuteAndUnmuteEventsFollowFailClosedPrivacy() {
        let backend = FakeMuteBackend()
        let store = InMemoryRecoveryStore()
        let clock = FakeClock()
        let controller = SystemMicrophoneMuteController(backend: backend, recoveryStore: store, now: clock.now)

        var muteRequests = 0
        var unmuteRequests = 0
        var conflicts = 0
        controller.onExternalMuteRequested = { _ in muteRequests += 1 }
        controller.onExternalUnmuteRequested = { _ in unmuteRequests += 1 }
        controller.onExternalUnmuteConflict = { conflicts += 1 }

        controller.beginMonitoring(selectedDeviceUID: nil)
        controller.handleExternalEvent(.muted)
        #expect(muteRequests == 1)
        #expect(controller.activeScope == .externalSystem)

        controller.handleExternalEvent(.unmuted)
        #expect(unmuteRequests == 1)
        #expect(conflicts == 0)

        // Теперь владеет GRAF: собственное событие .muted подавляется, а внешнее .unmuted сразу даёт конфликт.
        _ = controller.restoreForResume(selectedDeviceUID: nil, origin: .externalSystemMute)
        _ = controller.applyMute(selectedDeviceUID: nil, origin: .userControl)
        controller.handleExternalEvent(.muted)
        #expect(conflicts == 0)

        controller.handleExternalEvent(.unmuted)
        #expect(conflicts == 1)
        #expect(unmuteRequests == 1)
        #expect(controller.activeScope == .externalUnmuteConflict)

        // Смена устройства по умолчанию возвращает старый микрофон и честно переводит область в recordingOnly.
        var switchedDevice: String?
        controller.onDefaultInputChangedWhileMuted = { switchedDevice = $0 }
        controller.handleExternalEvent(.defaultInputChanged(newDeviceUID: "mic-2"))
        #expect(backend.mutedByDevice["mic-1"] == false)
        #expect(controller.ownedSnapshot == nil)
        #expect(controller.activeScope == .recordingOnly)
        #expect(switchedDevice == "mic-2")
        #expect(controller.monitoringDeviceUID == "mic-2")
    }

    @Test func selfMutationGuardSuppressesOnlyExpectedEvent() {
        let backend = FakeMuteBackend()
        let store = InMemoryRecoveryStore()
        let clock = FakeClock()
        let controller = SystemMicrophoneMuteController(backend: backend, recoveryStore: store, now: clock.now)
        var conflicts = 0
        var muteRequests = 0
        controller.onExternalUnmuteConflict = { conflicts += 1 }
        controller.onExternalMuteRequested = { _ in muteRequests += 1 }

        controller.beginMonitoring(selectedDeviceUID: "mic-1")
        _ = controller.applyMute(selectedDeviceUID: "mic-1", origin: .userControl)

        // В пределах 0.6 с после Mute: повторный .muted гасится, а реальный .unmuted обязан вызвать конфликт!
        clock.current = clock.current.addingTimeInterval(0.1)
        controller.handleExternalEvent(.muted)
        #expect(conflicts == 0)
        controller.handleExternalEvent(.unmuted)
        #expect(conflicts == 1)
        #expect(controller.activeScope == .externalUnmuteConflict)

        // В пределах 0.6 с после Unmute: внешний .muted снимает подавление,
        // поэтому последующий внешний .unmuted обязан снова включить запись.
        var unmuteRequests = 0
        controller.onExternalUnmuteRequested = { _ in unmuteRequests += 1 }
        _ = controller.restoreForResume(selectedDeviceUID: "mic-1", origin: .userControl)
        clock.current = clock.current.addingTimeInterval(0.1)
        controller.handleExternalEvent(.muted)
        #expect(muteRequests == 1)
        controller.handleExternalEvent(.unmuted)
        #expect(unmuteRequests == 1)
    }

    @Test func userDefaultsRecoveryStoreRoundTripsSnapshot() throws {
        let suiteName = "pro.2brain.graf.tests.\(UUID().uuidString)"
        let defaults = try #require(UserDefaults(suiteName: suiteName))
        defer { defaults.removePersistentDomain(forName: suiteName) }

        let store = UserDefaultsMicrophoneMuteRecoveryStore(defaults: defaults)
        #expect(store.loadSnapshot() == nil)
        let snapshot = SystemMicrophoneMuteSnapshot(
            deviceUID: "usb-mic-42",
            method: .volumeFallback,
            previousMuted: false,
            previousChannelVolumes: [1: 0.8, 2: 0.55],
            channelElements: [1, 2],
            appliedAt: Date(timeIntervalSince1970: 1_700_000_000)
        )
        store.saveSnapshot(snapshot)
        #expect(store.loadSnapshot() == snapshot)
        store.clearSnapshot()
        #expect(store.loadSnapshot() == nil)
    }

    @Test func globalHotkeyRegistersOnlyWhenActiveAndFallsBack() {
        let registrar = FakeHotkeyRegistrar()
        registrar.occupiedLabels = ["⌃⌥M"]
        var labels: [String?] = []
        var toggles = 0
        let controller = GlobalMicrophoneHotkeyController(registrar: registrar)
        controller.onStatusChanged = { labels.append($0) }
        controller.onToggle = { toggles += 1 }

        controller.setRecordingActive(false)
        #expect(controller.activeBinding == nil)
        #expect(registrar.registeredBinding == nil)

        controller.setRecordingActive(true)
        #expect(controller.activeBinding?.displayLabel == "⌃⌥⇧M")
        #expect(labels == ["⌃⌥⇧M"])

        controller.triggerForTesting()
        #expect(toggles == 1)

        controller.setRecordingActive(false)
        #expect(controller.activeBinding == nil)
        #expect(registrar.unregisterCount == 1)
        #expect(labels == ["⌃⌥⇧M", nil])

        // Когда оба сочетания заняты — честно возвращаем nil.
        registrar.occupiedLabels = ["⌃⌥M", "⌃⌥⇧M"]
        #expect(controller.activate() == nil)
        #expect(controller.activeBinding == nil)
    }

    @Test func floatingPillLayoutSnapsClampsAndPlacesCalloutInward() {
        let visible = NSRect(x: 0, y: 0, width: 1440, height: 900)
        let def = FloatingRecordingPillLayout.defaultFrame(in: visible)
        #expect(def.width == CGFloat(48))
        #expect(def.height == CGFloat(148))
        #expect(def.maxX == CGFloat(1440 - 16))

        // Прилипание к левому и правому краям, свободная позиция в центре.
        let leftSnap = FloatingRecordingPillLayout.snappedFrame(afterDrag: NSPoint(x: 12, y: 400), in: visible)
        #expect(leftSnap.minX == CGFloat(16))
        let rightSnap = FloatingRecordingPillLayout.snappedFrame(afterDrag: NSPoint(x: 1380, y: 400), in: visible)
        #expect(rightSnap.maxX == CGFloat(1440 - 16))
        let middle = FloatingRecordingPillLayout.snappedFrame(afterDrag: NSPoint(x: 600, y: 400), in: visible)
        #expect(middle.minX == CGFloat(600))

        // Выход за границы экрана зажимается.
        let clamped = FloatingRecordingPillLayout.clampedOrigin(NSPoint(x: -100, y: 2000), in: visible)
        #expect(clamped.minX == 0)
        #expect(clamped.maxY == 900)

        // Всплывающая плашка открывается внутрь экрана.
        let calloutLeft = FloatingRecordingPillLayout.calloutFrame(nextTo: rightSnap, in: visible)
        #expect(calloutLeft.maxX <= rightSnap.minX)
        let calloutRight = FloatingRecordingPillLayout.calloutFrame(nextTo: leftSnap, in: visible)
        #expect(calloutRight.minX >= leftSnap.maxX)

        // Видимость кнопки по состояниям записи.
        #expect(FloatingRecordingPillLayout.shouldShowPill(sessionState: .starting, hiddenForSession: false))
        #expect(FloatingRecordingPillLayout.shouldShowPill(sessionState: .active, hiddenForSession: false))
        #expect(FloatingRecordingPillLayout.shouldShowPill(sessionState: .paused, hiddenForSession: false))
        #expect(FloatingRecordingPillLayout.shouldShowPill(sessionState: .degraded, hiddenForSession: false))
        #expect(!FloatingRecordingPillLayout.shouldShowPill(sessionState: .active, hiddenForSession: true))
        #expect(!FloatingRecordingPillLayout.shouldShowPill(sessionState: .idle, hiddenForSession: false))
        #expect(!FloatingRecordingPillLayout.shouldShowPill(sessionState: .stopping, hiddenForSession: false))
        #expect(!FloatingRecordingPillLayout.shouldShowPill(sessionState: .finalized, hiddenForSession: false))
        #expect(!FloatingRecordingPillLayout.shouldShowPill(sessionState: nil, hiddenForSession: false))
    }

    @Test func perChannelMutePreservesOriginallyMutedChannelsAndLegacySnapshotDecodes() throws {
        let backend = FakeMuteBackend()
        backend.channelMutedByDevice["mic-1"] = [1: true, 2: false]
        backend.muteElementsToReturn = [1, 2]
        let store = InMemoryRecoveryStore()
        let controller = SystemMicrophoneMuteController(backend: backend, recoveryStore: store)

        controller.beginMonitoring(selectedDeviceUID: "mic-1")
        let result = controller.applyMute(selectedDeviceUID: "mic-1", origin: .userControl)
        #expect(result == .mutedSystemAndRecording(method: .muteProperty))
        #expect(backend.channelMutedByDevice["mic-1"] == [1: true, 2: true])
        #expect(store.saved?.previousChannelMuted == [1: true, 2: false])

        #expect(controller.restoreForResume(selectedDeviceUID: "mic-1", origin: .userControl))
        #expect(backend.channelMutedByDevice["mic-1"] == [1: true, 2: false])

        // Старый журнал без previousChannelMuted продолжает декодироваться (Swift кодирует [UInt32: Float] как массив).
        let legacyJSON = #"{"deviceUID":"mic-1","method":"muteProperty","previousMuted":false,"previousChannelVolumes":[],"channelElements":[0],"appliedAt":0}"#
        let decoded = try JSONDecoder().decode(SystemMicrophoneMuteSnapshot.self, from: Data(legacyJSON.utf8))
        #expect(decoded.previousChannelMuted.isEmpty)
    }

    @Test func retainsSnapshotAndRecoveryWhenRestoreFails() {
        let backend = FakeMuteBackend()
        let store = InMemoryRecoveryStore()
        let controller = SystemMicrophoneMuteController(backend: backend, recoveryStore: store)

        controller.beginMonitoring(selectedDeviceUID: "mic-1")
        _ = controller.applyMute(selectedDeviceUID: "mic-1", origin: .userControl)
        backend.failSetMuted = true

        #expect(!controller.restoreForResume(selectedDeviceUID: "mic-1", origin: .userControl))
        #expect(controller.ownedSnapshot != nil)
        #expect(store.saved != nil)

        controller.restoreIfOwned(reason: "stop")
        #expect(controller.ownedSnapshot != nil)
        #expect(store.saved != nil)

        #expect(!controller.recoverIfNeeded())
        #expect(controller.ownedSnapshot != nil)
        #expect(store.saved != nil)

        backend.failSetMuted = false
        #expect(controller.recoverIfNeeded())
        #expect(controller.ownedSnapshot == nil)
        #expect(store.saved == nil)
    }

    @Test func volumeReassertionFailureImmediatelyReportsConflict() {
        let backend = FakeMuteBackend()
        backend.supportsMuteByDevice["mic-1"] = false
        backend.volumesByDevice["mic-1"] = [1: 0.7]
        let store = InMemoryRecoveryStore()
        let controller = SystemMicrophoneMuteController(backend: backend, recoveryStore: store)
        var conflicts = 0
        controller.onExternalUnmuteConflict = { conflicts += 1 }

        controller.beginMonitoring(selectedDeviceUID: "mic-1")
        let result = controller.applyMute(selectedDeviceUID: "mic-1", origin: .userControl)
        #expect(result == .mutedSystemAndRecording(method: .volumeFallback))

        backend.failSetUniformVolume = true
        controller.handleExternalEvent(.volumeRaisedWhileMuted(volume: 0.75))
        #expect(conflicts == 1)
        #expect(controller.activeScope == .externalUnmuteConflict)
    }

    @Test func resumeWithExternallyZeroedVolumeReturnsFalse() {
        let backend = FakeMuteBackend()
        backend.supportsMuteByDevice["mic-1"] = false
        backend.volumesByDevice["mic-1"] = [1: 0.0]
        let store = InMemoryRecoveryStore()
        let controller = SystemMicrophoneMuteController(backend: backend, recoveryStore: store)

        controller.beginMonitoring(selectedDeviceUID: "mic-1")
        #expect(controller.applyMute(selectedDeviceUID: "mic-1", origin: .userControl) == .alreadyMutedExternally)
        #expect(controller.ownedSnapshot == nil)
        #expect(!controller.restoreForResume(selectedDeviceUID: "mic-1", origin: .userControl))
    }

    @Test func hotkeyValidationHandlesLayoutIndependentKeysAndReservedChords() throws {
        // Русская и английская раскладки дают одинаковый физический `code: "KeyM"`.
        let defaultLike = try GlobalHotkeyBinding.makeBinding(
            code: "KeyM",
            ctrl: true,
            alt: true,
            shift: false,
            meta: false
        ).get()
        #expect(defaultLike == .primary)
        #expect(defaultLike.displayLabel == "⌃⌥M")
        #expect(defaultLike.keyCaps == ["⌃", "⌥", "M"])

        let fnKey = try GlobalHotkeyBinding.makeBinding(
            code: "F13",
            ctrl: false,
            alt: false,
            shift: false,
            meta: false
        ).get()
        #expect(fnKey.displayLabel == "F13")

        #expect(GlobalHotkeyBinding.makeBinding(code: "KeyM", ctrl: false, alt: false, shift: true, meta: false) == .failure(.missingModifier))
        #expect(GlobalHotkeyBinding.makeBinding(code: "KeyM", ctrl: false, alt: true, shift: false, meta: false) == .failure(.optionOnlyBreaksTyping))
        #expect(GlobalHotkeyBinding.makeBinding(code: "KeyC", ctrl: false, alt: false, shift: false, meta: true) == .failure(.reservedSystemShortcut))
        #expect(GlobalHotkeyBinding.makeBinding(code: "Space", ctrl: true, alt: false, shift: false, meta: false) == .failure(.reservedSystemShortcut))
        #expect(GlobalHotkeyBinding.makeBinding(code: "Digit4", ctrl: false, alt: false, shift: true, meta: true) == .failure(.reservedSystemShortcut))
        #expect(GlobalHotkeyBinding.makeBinding(code: "KeyQ", ctrl: false, alt: false, shift: true, meta: true) == .failure(.reservedSystemShortcut))
        #expect(GlobalHotkeyBinding.makeBinding(code: "KeyQ", ctrl: true, alt: false, shift: false, meta: true) == .failure(.reservedSystemShortcut))
        #expect(GlobalHotkeyBinding.makeBinding(code: "Escape", ctrl: true, alt: true, shift: false, meta: false) == .failure(.unsupportedKey))
    }

    @Test func hotkeyApplyPreferencePreservesPreviousOnConflictSupportsSuspendAndDisable() throws {
        let registrar = FakeHotkeyRegistrar()
        let controller = GlobalMicrophoneHotkeyController(registrar: registrar)
        var labels: [String?] = []
        controller.onStatusChanged = { labels.append($0) }

        controller.setRecordingActive(true)
        #expect(controller.activeBinding == .primary)

        let occupiedCustom = try GlobalHotkeyBinding.makeBinding(
            code: "KeyK",
            ctrl: true,
            alt: true,
            shift: false,
            meta: false
        ).get()
        registrar.occupiedLabels = [occupiedCustom.displayLabel]

        let conflictStatus = controller.applyPreference(GlobalHotkeyPreference(mode: .custom, customBinding: occupiedCustom))
        #expect(conflictStatus.conflict)
        #expect(conflictStatus.tone == .error)
        #expect(conflictStatus.conflictLabel == occupiedCustom.displayLabel)
        #expect(controller.preference == .default)
        #expect(controller.activeBinding == .primary)
        #expect(registrar.registeredBinding == .primary)

        let freeCustom = try GlobalHotkeyBinding.makeBinding(
            code: "KeyD",
            ctrl: true,
            alt: true,
            shift: false,
            meta: false
        ).get()
        let okStatus = controller.applyPreference(GlobalHotkeyPreference(mode: .custom, customBinding: freeCustom))
        #expect(!okStatus.conflict)
        #expect(okStatus.tone == .ok)
        #expect(controller.preference.customBinding == freeCustom)
        #expect(controller.activeBinding == freeCustom)

        controller.setSuspended(true)
        #expect(controller.activeBinding == nil)
        #expect(registrar.registeredBinding == nil)
        #expect(labels.last == .some(nil))
        controller.setSuspended(false)
        #expect(controller.activeBinding == freeCustom)

        // Вне режима default запасное сочетание не подставляется при конфликте.
        registrar.occupiedLabels = [freeCustom.displayLabel]
        controller.setRecordingActive(false)
        controller.setRecordingActive(true)
        #expect(controller.activeBinding == nil)
        #expect(controller.currentStatus.conflict)
        #expect(controller.currentStatus.tone == .error)

        let disabled = controller.applyPreference(.disabled)
        #expect(disabled.mode == .disabled)
        #expect(disabled.tone == .muted)
        #expect(controller.activeBinding == nil)
        #expect(controller.activate() == nil)
        #expect(labels.last == .some(nil))
    }

    @Test func hotkeyConflictWhenRestoreFailsReportsNilActiveBinding() throws {
        let registrar = FakeHotkeyRegistrar()
        let controller = GlobalMicrophoneHotkeyController(registrar: registrar)
        controller.setRecordingActive(true)
        #expect(controller.activeBinding == .primary)

        let custom = try GlobalHotkeyBinding.makeBinding(
            code: "KeyK",
            ctrl: true,
            alt: true,
            shift: false,
            meta: false
        ).get()
        // И ⌃⌥K, и прежнее ⌃⌥M заняты в момент возврата.
        registrar.occupiedLabels = [custom.displayLabel, GlobalHotkeyBinding.primary.displayLabel]
        let status = controller.applyPreference(GlobalHotkeyPreference(mode: .custom, customBinding: custom))
        #expect(status.conflict)
        #expect(status.activeBinding == nil)
        #expect(controller.activeBinding == nil)
    }

    @Test func interfacePreferencesRoundTripsHotkeyPreferenceAndRejectsInvalidCustom() throws {
        let suiteName = "pro.2brain.graf.tests.\(UUID().uuidString)"
        let defaults = try #require(UserDefaults(suiteName: suiteName))
        defer { defaults.removePersistentDomain(forName: suiteName) }

        let store = InterfacePreferencesStore(defaults: defaults)
        #expect(store.micMuteHotkeyPreference == .default)

        let custom = try GlobalHotkeyBinding.makeBinding(code: "KeyD", ctrl: true, alt: true, shift: false, meta: false).get()
        let pref = GlobalHotkeyPreference(mode: .custom, customBinding: custom)
        store.saveMicMuteHotkeyPreference(pref)
        #expect(store.micMuteHotkeyPreference == pref)

        store.saveMicMuteHotkeyPreference(.disabled)
        #expect(store.micMuteHotkeyPreference == .disabled)

        let invalid = GlobalHotkeyBinding(keyCode: custom.keyCode, carbonModifiers: GlobalHotkeyBinding.optionMask, displayLabel: "⌥D")
        store.saveMicMuteHotkeyPreference(GlobalHotkeyPreference(mode: .custom, customBinding: invalid))
        #expect(store.micMuteHotkeyPreference == .default)

        store.saveMicMuteHotkeyPreference(GlobalHotkeyPreference(mode: .custom, customBinding: nil))
        #expect(store.micMuteHotkeyPreference == .default)
    }

    @Test func hotkeySettingsBridgeEnforcesRouteNonceMainFrameAndExactKeys() throws {
        let policy = DesktopCabinetRoutePolicy(
            baseURL: try #require(URL(string: "https://app.graf.test"))
        )
        let settingsURL = try #require(URL(string: "https://app.graf.test/desktop/settings/recording"))
        let otherURL = try #require(URL(string: "https://app.graf.test/meetings"))
        let nonce = "test-nonce-1"

        #expect(EmbeddedCabinetHotkeySettingsBridge.allowedRequest(
            ["version": 1, "nonce": nonce, "action": "read"],
            sourceURL: settingsURL,
            currentURL: settingsURL,
            isMainFrame: true,
            isLoading: false,
            nonce: nonce,
            routePolicy: policy
        ) != nil)

        #expect(EmbeddedCabinetHotkeySettingsBridge.allowedRequest(
            ["version": 1, "nonce": nonce, "action": "set", "code": "KeyD", "ctrl": true, "alt": true, "shift": false, "meta": false],
            sourceURL: settingsURL,
            currentURL: settingsURL,
            isMainFrame: true,
            isLoading: false,
            nonce: nonce,
            routePolicy: policy
        ) != nil)

        // Лишнее поле, чужой маршрут, подфрейм, неверный nonce или неполный set отклоняются.
        #expect(EmbeddedCabinetHotkeySettingsBridge.allowedRequest(
            ["version": 1, "nonce": nonce, "action": "read", "extra": true],
            sourceURL: settingsURL,
            currentURL: settingsURL,
            isMainFrame: true,
            isLoading: false,
            nonce: nonce,
            routePolicy: policy
        ) == nil)
        #expect(EmbeddedCabinetHotkeySettingsBridge.allowedRequest(
            ["version": 1, "nonce": nonce, "action": "read"],
            sourceURL: otherURL,
            currentURL: settingsURL,
            isMainFrame: true,
            isLoading: false,
            nonce: nonce,
            routePolicy: policy
        ) == nil)
        #expect(EmbeddedCabinetHotkeySettingsBridge.allowedRequest(
            ["version": 1, "nonce": nonce, "action": "read"],
            sourceURL: settingsURL,
            currentURL: settingsURL,
            isMainFrame: false,
            isLoading: false,
            nonce: nonce,
            routePolicy: policy
        ) == nil)
        #expect(EmbeddedCabinetHotkeySettingsBridge.allowedRequest(
            ["version": 1, "nonce": "wrong", "action": "read"],
            sourceURL: settingsURL,
            currentURL: settingsURL,
            isMainFrame: true,
            isLoading: false,
            nonce: nonce,
            routePolicy: policy
        ) == nil)
        #expect(EmbeddedCabinetHotkeySettingsBridge.allowedRequest(
            ["version": 1, "nonce": nonce, "action": "set", "code": "KeyD"],
            sourceURL: settingsURL,
            currentURL: settingsURL,
            isMainFrame: true,
            isLoading: false,
            nonce: nonce,
            routePolicy: policy
        ) == nil)
    }

    @Test func floatingPillCalloutGrowsForLongWrappedTextAndTracksDefaultMicMode() {
        let shortSize = FloatingRecordingPillLayout.calloutSize(
            title: "Микрофон выключен",
            subtitle: "Запись на паузе"
        )
        let longSize = FloatingRecordingPillLayout.calloutSize(
            title: "Микрофон переключён на встроенный",
            subtitle: "Запись встречи продолжается без остановки: проверьте уровень сигнала в окне GRAF и при необходимости переключите устройство"
        )
        #expect(shortSize.width >= FloatingRecordingPillLayout.calloutMinWidth)
        #expect(shortSize.width <= FloatingRecordingPillLayout.calloutMaxWidth)
        #expect(longSize.width <= FloatingRecordingPillLayout.calloutMaxWidth)
        #expect(longSize.height > shortSize.height)

        let defaultSource = AppOwnedMicrophoneSampleSource(inputDeviceId: "bt-headset-1", followsSystemDefault: true)
        #expect(defaultSource.followsSystemDefault)
        let explicitSource = AppOwnedMicrophoneSampleSource(inputDeviceId: "usb-mic-1", followsSystemDefault: false)
        #expect(!explicitSource.followsSystemDefault)
        let nilSource = AppOwnedMicrophoneSampleSource(inputDeviceId: nil, followsSystemDefault: false)
        #expect(nilSource.followsSystemDefault)
        #expect(nilSource.effectiveDeviceUIDForMute == nil)
        #expect(explicitSource.effectiveDeviceUIDForMute == "usb-mic-1")
    }

    @Test func hotkeySettingsBridgeResponsesHandleSetConflictResetDisableAndInvalidate() throws {
        let suiteName = "pro.2brain.graf.tests.\(UUID().uuidString)"
        let defaults = try #require(UserDefaults(suiteName: suiteName))
        defer { defaults.removePersistentDomain(forName: suiteName) }

        let registrar = FakeHotkeyRegistrar()
        let controller = GlobalMicrophoneHotkeyController(registrar: registrar)
        controller.setRecordingActive(true)
        let coordinator = GlobalHotkeyCoordinator.shared
        coordinator.attach(controller)
        defer { coordinator.attach(GlobalMicrophoneHotkeyController(registrar: FakeHotkeyRegistrar())) }

        let preferences = InterfacePreferencesStore(defaults: defaults)
        let policy = DesktopCabinetRoutePolicy(baseURL: try #require(URL(string: "https://app.graf.test")))
        let bridge = EmbeddedCabinetHotkeySettingsBridge(routePolicy: policy, preferences: preferences)

        let invalidSet = EmbeddedCabinetHotkeySettingsBridge.Request(
            version: 1, nonce: "n", action: "set", active: nil, code: "KeyM", ctrl: false, alt: true, shift: false, meta: false
        )
        let invalidReply = bridge.response(to: invalidSet)
        #expect(invalidReply["rejected"] as? Bool == true)
        #expect(invalidReply["conflict"] as? Bool == true)

        registrar.occupiedLabels = ["⌃⌥K"]
        let conflictSet = EmbeddedCabinetHotkeySettingsBridge.Request(
            version: 1, nonce: "n", action: "set", active: nil, code: "KeyK", ctrl: true, alt: true, shift: false, meta: false
        )
        let conflictReply = bridge.response(to: conflictSet)
        #expect(conflictReply["rejected"] as? Bool == true)
        #expect(preferences.micMuteHotkeyPreference == .default)

        let validSet = EmbeddedCabinetHotkeySettingsBridge.Request(
            version: 1, nonce: "n", action: "set", active: nil, code: "KeyD", ctrl: true, alt: true, shift: false, meta: false
        )
        let validReply = bridge.response(to: validSet)
        #expect(validReply["rejected"] == nil)
        #expect(preferences.micMuteHotkeyPreference.customBinding?.displayLabel == "⌃⌥D")

        let suspendOn = EmbeddedCabinetHotkeySettingsBridge.Request(
            version: 1, nonce: "n", action: "suspend", active: true, code: nil, ctrl: nil, alt: nil, shift: nil, meta: nil
        )
        _ = bridge.response(to: suspendOn)
        #expect(controller.activeBinding == nil)
        bridge.invalidate()
        #expect(controller.activeBinding?.displayLabel == "⌃⌥D")

        let disableReq = EmbeddedCabinetHotkeySettingsBridge.Request(
            version: 1, nonce: "n", action: "disable", active: nil, code: nil, ctrl: nil, alt: nil, shift: nil, meta: nil
        )
        let disableReply = bridge.response(to: disableReq)
        #expect(disableReply["mode"] as? String == "disabled")
        #expect(preferences.micMuteHotkeyPreference == .disabled)

        let resetReq = EmbeddedCabinetHotkeySettingsBridge.Request(
            version: 1, nonce: "n", action: "reset", active: nil, code: nil, ctrl: nil, alt: nil, shift: nil, meta: nil
        )
        let resetReply = bridge.response(to: resetReq)
        #expect(resetReply["mode"] as? String == "default")
        #expect(preferences.micMuteHotkeyPreference == .default)
    }

    @Test func timelineBridgesMicrophoneRouteSwitchGapUpToThreeSeconds() throws {
        let timeline = RecordingAudioTimeline(
            configuration: .init(reorderWindowFrames: 0, maximumKnownGapSeconds: 15, maximumBridgedGapSeconds: 0.5),
            processEchoFrame: { _, microphone in microphone },
            frameSink: { _ in }
        )
        let sysFormat = RecordingAudioFormat(sampleRate: 48_000, channelCount: 1)
        let btFormat = RecordingAudioFormat(sampleRate: 16_000, channelCount: 1)
        try timeline.append(
            source: .systemAudio,
            batch: RecordingAudioBatch(
                samples: Array(repeating: 0.1, count: 96_000),
                format: sysFormat,
                presentationTime: RecordingAudioPresentationTimestamp(seconds: 0, clockDomain: .hostTime, observedHostTimeSeconds: 0),
                discontinuity: .none,
                routeGeneration: 1
            )
        )
        try timeline.append(
            source: .microphone,
            batch: RecordingAudioBatch(
                samples: Array(repeating: 0.3, count: 1_600),
                format: btFormat,
                presentationTime: RecordingAudioPresentationTimestamp(seconds: 0, clockDomain: .hostTime, observedHostTimeSeconds: 0),
                discontinuity: .none,
                routeGeneration: 1
            )
        )
        try timeline.append(
            source: .microphone,
            batch: RecordingAudioBatch(
                samples: [],
                format: btFormat,
                presentationTime: RecordingAudioPresentationTimestamp(seconds: 0.1, clockDomain: .hostTime, observedHostTimeSeconds: 0.1),
                discontinuity: .routeChanged,
                routeGeneration: 2
            )
        )
        // Имитация переключения с Bluetooth (16 кГц) на встроенный микрофон (48 кГц) через 1.2 с.
        try timeline.append(
            source: .microphone,
            batch: RecordingAudioBatch(
                samples: Array(repeating: 0.25, count: 4_800),
                format: sysFormat,
                presentationTime: RecordingAudioPresentationTimestamp(seconds: 1.3, clockDomain: .hostTime, observedHostTimeSeconds: 1.3),
                discontinuity: .none,
                routeGeneration: 2
            )
        )
        #expect(timeline.metrics.continuityRouteChangeCount == 1)
        #expect(timeline.metrics.continuityGapBridgedFrames > 48_000)
    }

    @Test func explicitSelectedHeadsetReboundWhileMutedDowngradesScopeAndFollowsDefault() {
        let backend = FakeMuteBackend()
        let store = InMemoryRecoveryStore()
        let controller = SystemMicrophoneMuteController(backend: backend, recoveryStore: store)
        var switchedDevice: String?
        controller.onDefaultInputChangedWhileMuted = { switchedDevice = $0 }

        // Пользователь явно выбрал Bluetooth-гарнитуру mic-1 (не followDefault), замьютил её.
        controller.beginMonitoring(selectedDeviceUID: "mic-1")
        #expect(controller.applyMute(selectedDeviceUID: "mic-1", origin: .userControl) == .mutedSystemAndRecording(method: .muteProperty))
        #expect(controller.activeScope == .systemAndRecording)

        // Принудительное переключение на встроенный mic-2 должно сбросить scope в recordingOnly
        // и включить наблюдение за системным микрофоном по умолчанию, даже если раньше followDefault == false.
        controller.handleActiveInputRebound(to: "mic-2", followDefault: true)
        #expect(controller.activeScope == .recordingOnly)
        #expect(controller.monitoringDeviceUID == "mic-2")
        #expect(backend.observeCalls.last?.followDefault == true)
        #expect(switchedDevice == "mic-2")
    }
}
