import Foundation
#if canImport(CoreAudio)
import CoreAudio
#endif
#if canImport(AVFAudio)
import AVFAudio
#endif

/// Область действия выключения микрофона во время записи.
public enum MicrophoneMuteScope: String, Codable, Equatable, Sendable {
    case none
    /// Микрофон выключен одновременно на уровне системы (для всех встреч) и внутри записи GRAF.
    case systemAndRecording
    /// Устройство не позволило выключить себя в системе: заглушена только дорожка в записи GRAF.
    case recordingOnly
    /// Микрофон был выключен вне GRAF (клавиша на устройстве, гарнитура или настройки системы).
    case externalSystem
    /// GRAF заглушил микрофон, но внешняя программа снова включила его в системе; запись микрофона остаётся на паузе.
    case externalUnmuteConflict
}

/// Причина перехода микрофона на паузу или обратно.
public enum MicrophoneMuteOrigin: String, Equatable, Sendable {
    case userControl
    case externalSystemMute
    case airPodsGesture
}

/// Способ программного заглушения входного устройства ОС.
public enum SystemMicrophoneMuteMethod: String, Codable, Equatable, Sendable {
    case muteProperty
    case volumeFallback
}

/// Снимок исходного состояния микрофона ОС для безопасного возврата после остановки или сбоя.
public struct SystemMicrophoneMuteSnapshot: Codable, Equatable, Sendable {
    public let deviceUID: String
    public let method: SystemMicrophoneMuteMethod
    public let previousMuted: Bool
    /// Исходное состояние флага Mute по каналам (например `[1: true, 2: false]`).
    public let previousChannelMuted: [UInt32: Bool]
    /// Исходная громкость по каналам (например `element -> 0.85`). Сохраняет баланс каналов при возврате.
    public let previousChannelVolumes: [UInt32: Float]
    public let channelElements: [UInt32]
    public let appliedAt: Date

    private enum CodingKeys: String, CodingKey {
        case deviceUID
        case method
        case previousMuted
        case previousChannelMuted
        case previousChannelVolumes
        case channelElements
        case appliedAt
    }

    public init(
        deviceUID: String,
        method: SystemMicrophoneMuteMethod,
        previousMuted: Bool,
        previousChannelMuted: [UInt32: Bool] = [:],
        previousChannelVolumes: [UInt32: Float] = [:],
        channelElements: [UInt32],
        appliedAt: Date = Date()
    ) {
        self.deviceUID = deviceUID
        self.method = method
        self.previousMuted = previousMuted
        self.previousChannelMuted = previousChannelMuted
        self.previousChannelVolumes = previousChannelVolumes
        self.channelElements = channelElements
        self.appliedAt = appliedAt
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        deviceUID = try container.decode(String.self, forKey: .deviceUID)
        method = try container.decode(SystemMicrophoneMuteMethod.self, forKey: .method)
        previousMuted = try container.decode(Bool.self, forKey: .previousMuted)
        previousChannelMuted = try container.decodeIfPresent([UInt32: Bool].self, forKey: .previousChannelMuted) ?? [:]
        previousChannelVolumes = try container.decodeIfPresent([UInt32: Float].self, forKey: .previousChannelVolumes) ?? [:]
        channelElements = try container.decode([UInt32].self, forKey: .channelElements)
        appliedAt = try container.decode(Date.self, forKey: .appliedAt)
    }
}

public enum SystemMicrophoneMuteApplyResult: Equatable, Sendable {
    case mutedSystemAndRecording(method: SystemMicrophoneMuteMethod)
    case alreadyMutedExternally
    case recordingOnly(reason: String)
}

public enum SystemMicrophoneExternalEvent: Equatable, Sendable {
    case muted
    case unmuted
    case volumeRaisedWhileMuted(volume: Float)
    case defaultInputChanged(newDeviceUID: String?)
}

/// Хранилище журнала восстановления после аварийного завершения процесса.
public protocol SystemMicrophoneMuteRecoveryStoring: AnyObject, Sendable {
    func loadSnapshot() -> SystemMicrophoneMuteSnapshot?
    func saveSnapshot(_ snapshot: SystemMicrophoneMuteSnapshot)
    func clearSnapshot()
}

public final class UserDefaultsMicrophoneMuteRecoveryStore: SystemMicrophoneMuteRecoveryStoring, @unchecked Sendable {
    public static let storageKey = "pro.2brain.graf.osMicMuteRecovery"
    private let defaults: UserDefaults
    private let lock = NSLock()

    public init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
    }

    public func loadSnapshot() -> SystemMicrophoneMuteSnapshot? {
        lock.withLock {
            guard let data = defaults.data(forKey: Self.storageKey) else { return nil }
            return try? JSONDecoder().decode(SystemMicrophoneMuteSnapshot.self, from: data)
        }
    }

    public func saveSnapshot(_ snapshot: SystemMicrophoneMuteSnapshot) {
        lock.withLock {
            guard let data = try? JSONEncoder().encode(snapshot) else { return }
            defaults.set(data, forKey: Self.storageKey)
        }
    }

    public func clearSnapshot() {
        lock.withLock {
            defaults.removeObject(forKey: Self.storageKey)
        }
    }
}

/// Абстракция над CoreAudio HAL для проверяемого модульного тестирования без реального микрофона.
public protocol SystemMicrophoneMuteBackend: AnyObject, Sendable {
    func defaultInputDeviceUID() -> String?
    /// Текущее состояние флага mute на входном устройстве (`nil`, если устройство его не поддерживает).
    func readMuted(deviceUID: String) -> Bool?
    /// Исходное состояние флага mute по каждому поддерживаемому каналу.
    func readChannelMuted(deviceUID: String) -> [UInt32: Bool]
    /// Восстанавливает индивидуальные флаги mute по каналам.
    func setChannelMuted(_ mutedByElement: [UInt32: Bool], deviceUID: String) -> Bool
    /// Устанавливает флаг mute на входном устройстве. Возвращает список изменённых элементов (`0` или `1...N`) либо `nil` при отказе.
    func setMuted(_ muted: Bool, deviceUID: String, elements: [UInt32]?) -> [UInt32]?
    /// Текущая громкость по каналам (`[element: scalar]`), либо пустой словарь, если свойство недоступно.
    func readChannelVolumes(deviceUID: String) -> [UInt32: Float]
    /// Устанавливает громкость по указанным каналам (при `elements == nil` пытается `Main`, затем `1...N`).
    func setChannelVolumes(_ volumes: [UInt32: Float], deviceUID: String) -> Bool
    /// Устанавливает одинаковое значение громкости и возвращает затронутые элементы.
    func setUniformVolume(_ volume: Float, deviceUID: String, preferredElements: [UInt32]?) -> [UInt32]?
    func startObserving(
        deviceUID: String,
        followDefaultInput: Bool,
        observeVolume: Bool,
        handler: @escaping @Sendable (SystemMicrophoneExternalEvent) -> Void
    )
    func stopObserving()
}

public extension SystemMicrophoneMuteBackend {
    func readChannelMuted(deviceUID: String) -> [UInt32: Bool] { [:] }
    func setChannelMuted(_ mutedByElement: [UInt32: Bool], deviceUID: String) -> Bool { false }
}

#if canImport(CoreAudio)
public final class CoreAudioMicrophoneMuteBackend: SystemMicrophoneMuteBackend, @unchecked Sendable {
    private let lock = NSLock()
    private let listenerQueue = DispatchQueue(label: "pro.2brain.graf.os-mic-mute-listener", qos: .userInteractive)
    private var observedDeviceID: AudioObjectID = kAudioObjectUnknown
    private var observedDeviceUID: String?
    private var observedFollowsDefault = false
    private var observedVolume = false
    private var lastObservedMuted: Bool?
    private var observedMuteAddresses: [AudioObjectPropertyAddress] = []
    private var observedVolumeAddresses: [AudioObjectPropertyAddress] = []
    private var muteListenerBlock: AudioObjectPropertyListenerBlock?
    private var volumeListenerBlock: AudioObjectPropertyListenerBlock?
    private var defaultListenerBlock: AudioObjectPropertyListenerBlock?
    private var handler: (@Sendable (SystemMicrophoneExternalEvent) -> Void)?

    public init() {}

    deinit {
        stopObserving()
    }

    public func defaultInputDeviceUID() -> String? {
        guard let deviceID = defaultInputDeviceID(), deviceID != kAudioObjectUnknown else { return nil }
        return deviceUID(for: deviceID)
    }

    public func readMuted(deviceUID: String) -> Bool? {
        guard let deviceID = deviceID(forUID: deviceUID) else { return nil }
        let elements = readableMuteElements(for: deviceID)
        guard !elements.isEmpty else { return nil }
        var allMuted = true
        var anyRead = false
        for element in elements {
            var address = AudioObjectPropertyAddress(
                mSelector: kAudioDevicePropertyMute,
                mScope: kAudioObjectPropertyScopeInput,
                mElement: element
            )
            var value: UInt32 = 0
            var size = UInt32(MemoryLayout<UInt32>.size)
            if AudioObjectGetPropertyData(deviceID, &address, 0, nil, &size, &value) == noErr {
                anyRead = true
                if value == 0 { allMuted = false }
            }
        }
        return anyRead ? allMuted : nil
    }

    public func readChannelMuted(deviceUID: String) -> [UInt32: Bool] {
        guard let deviceID = deviceID(forUID: deviceUID) else { return [:] }
        var result: [UInt32: Bool] = [:]
        for element in readableMuteElements(for: deviceID) {
            var address = AudioObjectPropertyAddress(
                mSelector: kAudioDevicePropertyMute,
                mScope: kAudioObjectPropertyScopeInput,
                mElement: element
            )
            var value: UInt32 = 0
            var size = UInt32(MemoryLayout<UInt32>.size)
            if AudioObjectGetPropertyData(deviceID, &address, 0, nil, &size, &value) == noErr {
                result[element] = value != 0
            }
        }
        return result
    }

    public func setChannelMuted(_ mutedByElement: [UInt32: Bool], deviceUID: String) -> Bool {
        guard let deviceID = deviceID(forUID: deviceUID), !mutedByElement.isEmpty else { return false }
        var allSucceeded = true
        for (element, isMuted) in mutedByElement {
            var address = AudioObjectPropertyAddress(
                mSelector: kAudioDevicePropertyMute,
                mScope: kAudioObjectPropertyScopeInput,
                mElement: element
            )
            var settable: DarwinBoolean = false
            guard AudioObjectHasProperty(deviceID, &address),
                  AudioObjectIsPropertySettable(deviceID, &address, &settable) == noErr,
                  settable.boolValue else {
                allSucceeded = false
                continue
            }
            var flag: UInt32 = isMuted ? 1 : 0
            if AudioObjectSetPropertyData(
                deviceID,
                &address,
                0,
                nil,
                UInt32(MemoryLayout<UInt32>.size),
                &flag
            ) != noErr {
                allSucceeded = false
            }
        }
        return allSucceeded
    }

    public func setMuted(_ muted: Bool, deviceUID: String, elements: [UInt32]?) -> [UInt32]? {
        guard let deviceID = deviceID(forUID: deviceUID) else { return nil }
        let targets: [UInt32]
        if let elements {
            targets = elements
        } else {
            guard let resolved = settableMuteElements(for: deviceID), !resolved.isEmpty else { return nil }
            targets = resolved
        }
        guard !targets.isEmpty else { return nil }
        let previousValues = readChannelMuted(deviceUID: deviceUID)
        var flag: UInt32 = muted ? 1 : 0
        var updated: [UInt32] = []
        for element in targets {
            var address = AudioObjectPropertyAddress(
                mSelector: kAudioDevicePropertyMute,
                mScope: kAudioObjectPropertyScopeInput,
                mElement: element
            )
            var settable: DarwinBoolean = false
            guard AudioObjectHasProperty(deviceID, &address),
                  AudioObjectIsPropertySettable(deviceID, &address, &settable) == noErr,
                  settable.boolValue else {
                revertMutedElements(updated, previous: previousValues, fallback: !muted, on: deviceID)
                return nil
            }
            let status = AudioObjectSetPropertyData(
                deviceID,
                &address,
                0,
                nil,
                UInt32(MemoryLayout<UInt32>.size),
                &flag
            )
            if status == noErr {
                updated.append(element)
            } else {
                revertMutedElements(updated, previous: previousValues, fallback: !muted, on: deviceID)
                return nil
            }
        }
        return updated.count == targets.count ? updated : nil
    }

    private func revertMutedElements(_ elements: [UInt32], previous: [UInt32: Bool], fallback: Bool, on deviceID: AudioObjectID) {
        for element in elements {
            var flag: UInt32 = (previous[element] ?? fallback) ? 1 : 0
            var address = AudioObjectPropertyAddress(
                mSelector: kAudioDevicePropertyMute,
                mScope: kAudioObjectPropertyScopeInput,
                mElement: element
            )
            _ = AudioObjectSetPropertyData(
                deviceID,
                &address,
                0,
                nil,
                UInt32(MemoryLayout<UInt32>.size),
                &flag
            )
        }
    }

    public func readChannelVolumes(deviceUID: String) -> [UInt32: Float] {
        guard let deviceID = deviceID(forUID: deviceUID) else { return [:] }
        let elements = settableVolumeElements(for: deviceID)
        var result: [UInt32: Float] = [:]
        for element in elements {
            var address = AudioObjectPropertyAddress(
                mSelector: kAudioDevicePropertyVolumeScalar,
                mScope: kAudioObjectPropertyScopeInput,
                mElement: element
            )
            var value: Float32 = 0
            var size = UInt32(MemoryLayout<Float32>.size)
            if AudioObjectGetPropertyData(deviceID, &address, 0, nil, &size, &value) == noErr,
               value.isFinite {
                result[element] = max(0, min(1, value))
            }
        }
        return result
    }

    public func setChannelVolumes(_ volumes: [UInt32: Float], deviceUID: String) -> Bool {
        guard let deviceID = deviceID(forUID: deviceUID), !volumes.isEmpty else { return false }
        var allSucceeded = true
        for (element, scalar) in volumes {
            var address = AudioObjectPropertyAddress(
                mSelector: kAudioDevicePropertyVolumeScalar,
                mScope: kAudioObjectPropertyScopeInput,
                mElement: element
            )
            var settable: DarwinBoolean = false
            guard AudioObjectHasProperty(deviceID, &address),
                  AudioObjectIsPropertySettable(deviceID, &address, &settable) == noErr,
                  settable.boolValue else {
                allSucceeded = false
                continue
            }
            var clamped: Float32 = max(0, min(1, scalar))
            let status = AudioObjectSetPropertyData(
                deviceID,
                &address,
                0,
                nil,
                UInt32(MemoryLayout<Float32>.size),
                &clamped
            )
            if status != noErr { allSucceeded = false }
        }
        return allSucceeded
    }

    public func setUniformVolume(_ volume: Float, deviceUID: String, preferredElements: [UInt32]?) -> [UInt32]? {
        guard let deviceID = deviceID(forUID: deviceUID) else { return nil }
        let targets = preferredElements ?? settableVolumeElements(for: deviceID)
        guard !targets.isEmpty else { return nil }
        let previousVolumes = readChannelVolumes(deviceUID: deviceUID)
        var clamped: Float32 = max(0, min(1, volume))
        var updated: [UInt32] = []
        for element in targets {
            var address = AudioObjectPropertyAddress(
                mSelector: kAudioDevicePropertyVolumeScalar,
                mScope: kAudioObjectPropertyScopeInput,
                mElement: element
            )
            var settable: DarwinBoolean = false
            guard AudioObjectHasProperty(deviceID, &address),
                  AudioObjectIsPropertySettable(deviceID, &address, &settable) == noErr,
                  settable.boolValue else {
                rollbackVolumes(updated, previous: previousVolumes, on: deviceID)
                return nil
            }
            if AudioObjectSetPropertyData(
                deviceID,
                &address,
                0,
                nil,
                UInt32(MemoryLayout<Float32>.size),
                &clamped
            ) == noErr {
                updated.append(element)
            } else {
                rollbackVolumes(updated, previous: previousVolumes, on: deviceID)
                return nil
            }
        }
        return updated.count == targets.count ? updated : nil
    }

    private func rollbackVolumes(_ elements: [UInt32], previous: [UInt32: Float], on deviceID: AudioObjectID) {
        for element in elements {
            guard let original = previous[element] else { continue }
            var address = AudioObjectPropertyAddress(
                mSelector: kAudioDevicePropertyVolumeScalar,
                mScope: kAudioObjectPropertyScopeInput,
                mElement: element
            )
            var value: Float32 = max(0, min(1, original))
            _ = AudioObjectSetPropertyData(
                deviceID,
                &address,
                0,
                nil,
                UInt32(MemoryLayout<Float32>.size),
                &value
            )
        }
    }

    public func startObserving(
        deviceUID: String,
        followDefaultInput: Bool,
        observeVolume: Bool,
        handler: @escaping @Sendable (SystemMicrophoneExternalEvent) -> Void
    ) {
        stopObserving()
        lock.lock()
        self.handler = handler
        self.observedDeviceUID = deviceUID
        self.observedFollowsDefault = followDefaultInput
        self.observedVolume = observeVolume
        self.lastObservedMuted = readMuted(deviceUID: deviceUID)

        if let deviceID = deviceID(forUID: deviceUID) {
            observedDeviceID = deviceID
            let muteAddresses = readableMuteElements(for: deviceID).map { element in
                AudioObjectPropertyAddress(
                    mSelector: kAudioDevicePropertyMute,
                    mScope: kAudioObjectPropertyScopeInput,
                    mElement: element
                )
            }
            let muteBlock: AudioObjectPropertyListenerBlock = { [weak self] _, _ in
                self?.handleMutePropertyChanged()
            }
            muteListenerBlock = muteBlock
            for var address in muteAddresses {
                if AudioObjectAddPropertyListenerBlock(deviceID, &address, listenerQueue, muteBlock) == noErr {
                    observedMuteAddresses.append(address)
                }
            }
            if observeVolume {
                let volumeAddresses = settableVolumeElements(for: deviceID).map { element in
                    AudioObjectPropertyAddress(
                        mSelector: kAudioDevicePropertyVolumeScalar,
                        mScope: kAudioObjectPropertyScopeInput,
                        mElement: element
                    )
                }
                let volumeBlock: AudioObjectPropertyListenerBlock = { [weak self] _, _ in
                    self?.handleVolumePropertyChanged()
                }
                volumeListenerBlock = volumeBlock
                for var address in volumeAddresses {
                    if AudioObjectAddPropertyListenerBlock(deviceID, &address, listenerQueue, volumeBlock) == noErr {
                        observedVolumeAddresses.append(address)
                    }
                }
            }
        }

        if followDefaultInput {
            var defaultAddress = AudioObjectPropertyAddress(
                mSelector: kAudioHardwarePropertyDefaultInputDevice,
                mScope: kAudioObjectPropertyScopeGlobal,
                mElement: kAudioObjectPropertyElementMain
            )
            let defaultBlock: AudioObjectPropertyListenerBlock = { [weak self] _, _ in
                self?.handleDefaultInputChanged()
            }
            defaultListenerBlock = defaultBlock
            _ = AudioObjectAddPropertyListenerBlock(
                AudioObjectID(kAudioObjectSystemObject),
                &defaultAddress,
                listenerQueue,
                defaultBlock
            )
        }
        lock.unlock()
    }

    public func stopObserving() {
        lock.lock()
        let deviceID = observedDeviceID
        let muteAddresses = observedMuteAddresses
        let volumeAddresses = observedVolumeAddresses
        let muteBlock = muteListenerBlock
        let volumeBlock = volumeListenerBlock
        let defBlock = defaultListenerBlock
        let hadDefault = observedFollowsDefault
        observedDeviceID = kAudioObjectUnknown
        observedDeviceUID = nil
        observedMuteAddresses = []
        observedVolumeAddresses = []
        observedFollowsDefault = false
        observedVolume = false
        lastObservedMuted = nil
        muteListenerBlock = nil
        volumeListenerBlock = nil
        defaultListenerBlock = nil
        handler = nil
        lock.unlock()

        if deviceID != kAudioObjectUnknown, let muteBlock {
            for var address in muteAddresses {
                _ = AudioObjectRemovePropertyListenerBlock(deviceID, &address, listenerQueue, muteBlock)
            }
        }
        if deviceID != kAudioObjectUnknown, let volumeBlock {
            for var address in volumeAddresses {
                _ = AudioObjectRemovePropertyListenerBlock(deviceID, &address, listenerQueue, volumeBlock)
            }
        }
        if hadDefault, let defBlock {
            var defaultAddress = AudioObjectPropertyAddress(
                mSelector: kAudioHardwarePropertyDefaultInputDevice,
                mScope: kAudioObjectPropertyScopeGlobal,
                mElement: kAudioObjectPropertyElementMain
            )
            _ = AudioObjectRemovePropertyListenerBlock(
                AudioObjectID(kAudioObjectSystemObject),
                &defaultAddress,
                listenerQueue,
                defBlock
            )
        }
    }

    private func handleMutePropertyChanged() {
        lock.lock()
        let uid = observedDeviceUID
        let callback = handler
        lock.unlock()
        guard let uid, let callback, let isMuted = readMuted(deviceUID: uid) else { return }
        lock.lock()
        if lastObservedMuted == isMuted {
            lock.unlock()
            return
        }
        lastObservedMuted = isMuted
        lock.unlock()
        callback(isMuted ? .muted : .unmuted)
    }

    private func handleVolumePropertyChanged() {
        lock.lock()
        let uid = observedDeviceUID
        let shouldCheckVolume = observedVolume
        let callback = handler
        lock.unlock()
        guard let uid, let callback, shouldCheckVolume else { return }
        let volumes = readChannelVolumes(deviceUID: uid)
        if let maxVolume = volumes.values.max(), maxVolume > 0.01 {
            callback(.volumeRaisedWhileMuted(volume: maxVolume))
        }
    }

    private func handleDefaultInputChanged() {
        lock.lock()
        let callback = handler
        lock.unlock()
        guard let callback else { return }
        callback(.defaultInputChanged(newDeviceUID: defaultInputDeviceUID()))
    }

    private func defaultInputDeviceID() -> AudioObjectID? {
        var address = AudioObjectPropertyAddress(
            mSelector: kAudioHardwarePropertyDefaultInputDevice,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        var deviceID: AudioObjectID = kAudioObjectUnknown
        var size = UInt32(MemoryLayout<AudioObjectID>.size)
        guard AudioObjectGetPropertyData(
            AudioObjectID(kAudioObjectSystemObject),
            &address,
            0,
            nil,
            &size,
            &deviceID
        ) == noErr, deviceID != kAudioObjectUnknown else {
            return nil
        }
        return deviceID
    }

    private func deviceUID(for deviceID: AudioObjectID) -> String? {
        var address = AudioObjectPropertyAddress(
            mSelector: kAudioDevicePropertyDeviceUID,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        var cfUID: Unmanaged<CFString>?
        var size = UInt32(MemoryLayout.size(ofValue: cfUID))
        guard AudioObjectGetPropertyData(deviceID, &address, 0, nil, &size, &cfUID) == noErr,
              let uid = cfUID?.takeRetainedValue() as String?, !uid.isEmpty else {
            return nil
        }
        return uid
    }

    private func deviceID(forUID uid: String) -> AudioObjectID? {
        var devicesAddress = AudioObjectPropertyAddress(
            mSelector: kAudioHardwarePropertyDevices,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        var dataSize: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(
            AudioObjectID(kAudioObjectSystemObject),
            &devicesAddress,
            0,
            nil,
            &dataSize
        ) == noErr,
            dataSize >= MemoryLayout<AudioObjectID>.size,
            Int(dataSize) % MemoryLayout<AudioObjectID>.size == 0 else {
            return nil
        }
        let count = Int(dataSize) / MemoryLayout<AudioObjectID>.size
        var devices = [AudioObjectID](repeating: kAudioObjectUnknown, count: count)
        guard devices.withUnsafeMutableBufferPointer({ buffer in
            AudioObjectGetPropertyData(
                AudioObjectID(kAudioObjectSystemObject),
                &devicesAddress,
                0,
                nil,
                &dataSize,
                buffer.baseAddress!
            )
        }) == noErr else { return nil }
        for device in devices where device != kAudioObjectUnknown {
            if deviceUID(for: device) == uid { return device }
        }
        return nil
    }

    private func inputChannelElements(for deviceID: AudioObjectID) -> [UInt32] {
        var address = AudioObjectPropertyAddress(
            mSelector: kAudioDevicePropertyStreamConfiguration,
            mScope: kAudioObjectPropertyScopeInput,
            mElement: kAudioObjectPropertyElementMain
        )
        var size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(deviceID, &address, 0, nil, &size) == noErr,
              size >= MemoryLayout<AudioBufferList>.size else {
            return []
        }
        let raw = UnsafeMutableRawPointer.allocate(byteCount: Int(size), alignment: MemoryLayout<AudioBufferList>.alignment)
        defer { raw.deallocate() }
        guard AudioObjectGetPropertyData(deviceID, &address, 0, nil, &size, raw) == noErr else {
            return []
        }
        let listPtr = raw.assumingMemoryBound(to: AudioBufferList.self)
        let buffers = UnsafeMutableAudioBufferListPointer(listPtr)
        let channelCount = buffers.reduce(0) { $0 + Int($1.mNumberChannels) }
        guard channelCount > 0, channelCount <= 64 else { return [] }
        return (1...UInt32(channelCount)).map { $0 }
    }

    private func readableMuteElements(for deviceID: AudioObjectID) -> [UInt32] {
        var mainAddress = AudioObjectPropertyAddress(
            mSelector: kAudioDevicePropertyMute,
            mScope: kAudioObjectPropertyScopeInput,
            mElement: kAudioObjectPropertyElementMain
        )
        if AudioObjectHasProperty(deviceID, &mainAddress) {
            return [kAudioObjectPropertyElementMain]
        }
        return inputChannelElements(for: deviceID).filter { element in
            var addr = AudioObjectPropertyAddress(
                mSelector: kAudioDevicePropertyMute,
                mScope: kAudioObjectPropertyScopeInput,
                mElement: element
            )
            return AudioObjectHasProperty(deviceID, &addr)
        }
    }

    private func settableMuteElements(for deviceID: AudioObjectID) -> [UInt32]? {
        var mainAddress = AudioObjectPropertyAddress(
            mSelector: kAudioDevicePropertyMute,
            mScope: kAudioObjectPropertyScopeInput,
            mElement: kAudioObjectPropertyElementMain
        )
        var settable: DarwinBoolean = false
        if AudioObjectHasProperty(deviceID, &mainAddress),
           AudioObjectIsPropertySettable(deviceID, &mainAddress, &settable) == noErr,
           settable.boolValue {
            return [kAudioObjectPropertyElementMain]
        }
        // Если нет общего Mute, требуем поддержку Mute НА КАЖДОМ входном канале,
        // иначе не обещаем полное выключение микрофона в системе.
        let channels = inputChannelElements(for: deviceID)
        guard !channels.isEmpty else { return nil }
        for element in channels {
            var addr = AudioObjectPropertyAddress(
                mSelector: kAudioDevicePropertyMute,
                mScope: kAudioObjectPropertyScopeInput,
                mElement: element
            )
            var isSettable: DarwinBoolean = false
            guard AudioObjectHasProperty(deviceID, &addr),
                  AudioObjectIsPropertySettable(deviceID, &addr, &isSettable) == noErr,
                  isSettable.boolValue else {
                return nil
            }
        }
        return channels
    }

    private func settableVolumeElements(for deviceID: AudioObjectID) -> [UInt32] {
        var mainAddress = AudioObjectPropertyAddress(
            mSelector: kAudioDevicePropertyVolumeScalar,
            mScope: kAudioObjectPropertyScopeInput,
            mElement: kAudioObjectPropertyElementMain
        )
        var settable: DarwinBoolean = false
        if AudioObjectHasProperty(deviceID, &mainAddress),
           AudioObjectIsPropertySettable(deviceID, &mainAddress, &settable) == noErr,
           settable.boolValue {
            return [kAudioObjectPropertyElementMain]
        }
        let channels = inputChannelElements(for: deviceID)
        guard !channels.isEmpty else { return [] }
        for element in channels {
            var addr = AudioObjectPropertyAddress(
                mSelector: kAudioDevicePropertyVolumeScalar,
                mScope: kAudioObjectPropertyScopeInput,
                mElement: element
            )
            var isSettable: DarwinBoolean = false
            guard AudioObjectHasProperty(deviceID, &addr),
                  AudioObjectIsPropertySettable(deviceID, &addr, &isSettable) == noErr,
                  isSettable.boolValue else {
                return []
            }
        }
        return channels
    }
}
#endif

/// Единый контроллер системного выключения микрофона на macOS:
/// - выключает микрофон на уровне CoreAudio (глушит и встречу, и запись);
/// - сохраняет исходное состояние до переключения для восстановления после сбоя;
/// - отслеживает аппаратный/системный Mute и защищает volume-fallback от автоподъёма AGC браузера;
/// - обрабатывает жест AirPods / Beats / Пункта управления (macOS 14+).
@MainActor
public final class SystemMicrophoneMuteController {
    public static let shared = SystemMicrophoneMuteController()

    private let backend: SystemMicrophoneMuteBackend
    private let recoveryStore: SystemMicrophoneMuteRecoveryStoring
    private let now: @Sendable () -> Date

    /// Текущее владение системным Mute. `nil`, если GRAF не менял состояние ОС.
    public private(set) var ownedSnapshot: SystemMicrophoneMuteSnapshot?
    public private(set) var activeScope: MicrophoneMuteScope = .none
    public private(set) var pauseOrigin: MicrophoneMuteOrigin = .userControl
    public private(set) var monitoringDeviceUID: String?
    private enum SelfMutationKind {
        case muted
        case unmuted
        case volumeZero
    }

    private var monitoringFollowsDefault = false
    private var suppressedSelfMutation: (kind: SelfMutationKind, until: Date)?
    private var pendingAirPodsUnmuteUntil: Date = .distantPast
    private var agcReassertTimestamps: [Date] = []
    private var recordingSessionActive = false
    private var airPodsHandlerInstalled = false

    private static let maxAgcReassertionsPerWindow = 3
    private static let agcWindowSeconds: TimeInterval = 10
    private static let selfMutationGuardSeconds: TimeInterval = 0.6

    // Синхронизированный флаг для callback AVAudioApplication (может вызываться вне MainActor).
    private let airPodsLock = NSLock()
    private var airPodsCanHandleToggle = false

    public var onExternalMuteRequested: ((MicrophoneMuteOrigin) -> Void)?
    public var onExternalUnmuteRequested: ((MicrophoneMuteOrigin) -> Void)?
    public var onExternalUnmuteConflict: (() -> Void)?
    public var onDefaultInputChangedWhileMuted: ((_ newDeviceUID: String?) -> Void)?
    public var onLog: ((String, String) -> Void)?

    public init(
        backend: SystemMicrophoneMuteBackend = CoreAudioMicrophoneMuteBackend(),
        recoveryStore: SystemMicrophoneMuteRecoveryStoring = UserDefaultsMicrophoneMuteRecoveryStore(),
        now: @escaping @Sendable () -> Date = Date.init
    ) {
        self.backend = backend
        self.recoveryStore = recoveryStore
        self.now = now
    }

    /// Восстанавливает микрофон ОС, если предыдущий запуск завершился аварийно с активным Mute GRAF.
    @discardableResult
    public func recoverIfNeeded() -> Bool {
        guard let snapshot = recoveryStore.loadSnapshot() else { return false }
        let restored = restoreSnapshot(snapshot, onlyIfStillMuted: true)
        if restored {
            recoveryStore.clearSnapshot()
            if ownedSnapshot == snapshot {
                ownedSnapshot = nil
            }
        }
        onLog?("mic_os_mute.crash_recovered", "method=\(snapshot.method.rawValue) restored=\(restored)")
        return restored
    }

    /// Начинает наблюдение за выбранным (или системным по умолчанию) микрофоном на время записи.
    public func beginMonitoring(selectedDeviceUID: String?) {
        recordingSessionActive = true
        setAirPodsControllable(true)
        installAirPodsHandlerIfNeeded()
        let followsDefault = (selectedDeviceUID?.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ?? true)
        let resolvedUID = followsDefault ? backend.defaultInputDeviceUID() : selectedDeviceUID
        monitoringFollowsDefault = followsDefault
        monitoringDeviceUID = resolvedUID
        agcReassertTimestamps = []
        if let resolvedUID {
            startBackendObservation(deviceUID: resolvedUID, followDefaultInput: followsDefault, observeVolume: false)
        }
    }

    /// Останавливает наблюдение и гарантированно возвращает системный микрофон, если его заглушил GRAF.
    public func endMonitoringAndRestore(reason: String) {
        recordingSessionActive = false
        setAirPodsControllable(false)
        backend.stopObserving()
        monitoringDeviceUID = nil
        monitoringFollowsDefault = false
        agcReassertTimestamps = []
        pendingAirPodsUnmuteUntil = .distantPast
        suppressedSelfMutation = nil
        restoreIfOwned(reason: reason)
        activeScope = .none
        pauseOrigin = .userControl
    }

    /// Выключает микрофон в ОС до или вместе с локальной паузой записи.
    @discardableResult
    public func applyMute(
        selectedDeviceUID: String?,
        origin: MicrophoneMuteOrigin
    ) -> SystemMicrophoneMuteApplyResult {
        pauseOrigin = origin
        let targetUID = resolveTargetDeviceUID(selectedDeviceUID: selectedDeviceUID)

        if origin == .externalSystemMute {
            activeScope = .externalSystem
            return .alreadyMutedExternally
        }

        guard let targetUID else {
            activeScope = .recordingOnly
            onLog?("mic_os_mute.unavailable", "reason=no_device")
            return .recordingOnly(reason: "no_device")
        }

        // Если уже выключен самим GRAF — повторное нажатие идемпотентно.
        if let existing = ownedSnapshot, existing.deviceUID == targetUID {
            activeScope = .systemAndRecording
            return .mutedSystemAndRecording(method: existing.method)
        }

        // Если микрофон уже выключен пользователем в системе — не забираем владение,
        // чтобы на выходе из записи не включить чужой аппаратный Mute.
        let previousChannelMuted = backend.readChannelMuted(deviceUID: targetUID)
        if backend.readMuted(deviceUID: targetUID) == true ||
           (!previousChannelMuted.isEmpty && previousChannelMuted.values.allSatisfy({ $0 })) {
            ownedSnapshot = nil
            activeScope = .externalSystem
            onLog?("mic_os_mute.already_muted_externally", "method=mute_property")
            return .alreadyMutedExternally
        }

        // Попытка 1: штатный флаг kAudioDevicePropertyMute.
        let muteSnapshot = SystemMicrophoneMuteSnapshot(
            deviceUID: targetUID,
            method: .muteProperty,
            previousMuted: false,
            previousChannelMuted: previousChannelMuted,
            channelElements: [],
            appliedAt: now()
        )
        // Сохраняем журнал ДО переключения свойства ОС (защита от SIGKILL / сбоя питания).
        recoveryStore.saveSnapshot(muteSnapshot)
        markSelfMutation(.muted)
        if let updatedElements = backend.setMuted(true, deviceUID: targetUID, elements: nil) {
            let committed = SystemMicrophoneMuteSnapshot(
                deviceUID: targetUID,
                method: .muteProperty,
                previousMuted: false,
                previousChannelMuted: previousChannelMuted,
                channelElements: updatedElements,
                appliedAt: now()
            )
            ownedSnapshot = committed
            recoveryStore.saveSnapshot(committed)
            activeScope = .systemAndRecording
            onLog?("mic_os_mute.applied", "method=mute_property channels=\(updatedElements.count)")
            return .mutedSystemAndRecording(method: .muteProperty)
        }

        // Попытка 2: запасной вариант через громкость ввода (для USB-интерфейсов без Mute).
        let previousVolumes = backend.readChannelVolumes(deviceUID: targetUID)
        if !previousVolumes.isEmpty {
            let elements = previousVolumes.keys.sorted()
            if previousVolumes.values.allSatisfy({ $0 <= 0.001 }) {
                recoveryStore.clearSnapshot()
                activeScope = .externalSystem
                return .alreadyMutedExternally
            }
            let volumeSnapshot = SystemMicrophoneMuteSnapshot(
                deviceUID: targetUID,
                method: .volumeFallback,
                previousMuted: false,
                previousChannelVolumes: previousVolumes,
                channelElements: elements,
                appliedAt: now()
            )
            recoveryStore.saveSnapshot(volumeSnapshot)
            markSelfMutation(.volumeZero)
            if let updated = backend.setUniformVolume(0.0, deviceUID: targetUID, preferredElements: elements) {
                let committed = SystemMicrophoneMuteSnapshot(
                    deviceUID: targetUID,
                    method: .volumeFallback,
                    previousMuted: false,
                    previousChannelVolumes: previousVolumes,
                    channelElements: updated,
                    appliedAt: now()
                )
                ownedSnapshot = committed
                recoveryStore.saveSnapshot(committed)
                activeScope = .systemAndRecording
                if recordingSessionActive {
                    startBackendObservation(
                        deviceUID: targetUID,
                        followDefaultInput: monitoringFollowsDefault,
                        observeVolume: true
                    )
                }
                onLog?("mic_os_mute.applied", "method=volume_fallback channels=\(updated.count)")
                return .mutedSystemAndRecording(method: .volumeFallback)
            }
        }

        recoveryStore.clearSnapshot()
        activeScope = .recordingOnly
        onLog?("mic_os_mute.unavailable", "reason=property_not_settable")
        return .recordingOnly(reason: "property_not_settable")
    }

    /// Откатывает системный Mute, если локальная пауза в записи завершилась ошибкой.
    public func rollbackAfterFailedPause() {
        restoreIfOwned(reason: "pause_failed_rollback")
        activeScope = .none
        pauseOrigin = .userControl
    }

    /// Возвращает исходное состояние микрофона ОС после явного снятия паузы пользователем.
    /// Возвращает `true`, если микрофон теперь включён в системе.
    @discardableResult
    public func restoreForResume(selectedDeviceUID: String?, origin: MicrophoneMuteOrigin) -> Bool {
        defer {
            activeScope = .none
            pauseOrigin = .userControl
            agcReassertTimestamps = []
            pendingAirPodsUnmuteUntil = .distantPast
        }

        if let snapshot = ownedSnapshot {
            let method = snapshot.method
            let restored = restoreSnapshot(snapshot, onlyIfStillMuted: false)
            if restored {
                ownedSnapshot = nil
                recoveryStore.clearSnapshot()
                if recordingSessionActive, method == .volumeFallback, let uid = monitoringDeviceUID {
                    startBackendObservation(deviceUID: uid, followDefaultInput: monitoringFollowsDefault, observeVolume: false)
                }
            }
            onLog?("mic_os_mute.restored", "reason=resume restored=\(restored)")
            return restored
        }

        // Пользователь вручную нажал «Включить микрофон» в GRAF, когда микрофон был выключен в ОС:
        // пробуем снять системный Mute тоже, чтобы во встрече не было тишины.
        if origin != .externalSystemMute, let targetUID = resolveTargetDeviceUID(selectedDeviceUID: selectedDeviceUID) {
            if backend.readMuted(deviceUID: targetUID) == true {
                markSelfMutation(.unmuted)
                let updated = backend.setMuted(false, deviceUID: targetUID, elements: nil)
                let unmuted = updated != nil && backend.readMuted(deviceUID: targetUID) != true
                onLog?("mic_os_mute.external_unmute_attempt", "unmuted=\(unmuted)")
                return unmuted
            }
            let volumes = backend.readChannelVolumes(deviceUID: targetUID)
            if !volumes.isEmpty && volumes.values.allSatisfy({ $0 <= 0.001 }) {
                onLog?("mic_os_mute.external_zero_volume_on_resume", "unmuted=false")
                return false
            }
        }
        return true
    }

    /// Гарантированно снимает системный Mute, если им владел GRAF.
    public func restoreIfOwned(reason: String) {
        guard let snapshot = ownedSnapshot else { return }
        let restored = restoreSnapshot(snapshot, onlyIfStillMuted: false)
        if restored {
            ownedSnapshot = nil
            recoveryStore.clearSnapshot()
        }
        onLog?("mic_os_mute.restored", "reason=\(reason) restored=\(restored)")
    }

    /// Переключает наблюдение после принудительного ребинда захвата (например, при отключении
    /// явно выбранной Bluetooth-гарнитуры) без проверки `monitoringFollowsDefault`.
    public func handleActiveInputRebound(to newUID: String?, followDefault: Bool) {
        guard recordingSessionActive else { return }
        applyInputSwitch(to: newUID, followDefault: followDefault)
    }

    private func applyInputSwitch(to newUID: String?, followDefault: Bool) {
        let hadOwnedMute = ownedSnapshot != nil && ownedSnapshot?.deviceUID != newUID
        if hadOwnedMute {
            restoreIfOwned(reason: "default_input_changed")
            activeScope = .recordingOnly
        }
        monitoringFollowsDefault = followDefault
        monitoringDeviceUID = newUID
        if let newUID {
            startBackendObservation(deviceUID: newUID, followDefaultInput: followDefault, observeVolume: false)
        }
        if hadOwnedMute {
            onLog?("mic_os_mute.default_input_changed_while_muted", "scope=recording_only")
            onDefaultInputChangedWhileMuted?(newUID)
        }
    }

    /// Внутренняя обработка события внешнего изменения (публична для модульных тестов).
    public func handleExternalEvent(_ event: SystemMicrophoneExternalEvent) {
        guard recordingSessionActive else { return }
        switch event {
        case .defaultInputChanged(let newUID):
            guard monitoringFollowsDefault else { return }
            applyInputSwitch(to: newUID, followDefault: true)
        case .muted:
            if shouldSuppressSelfEvent(kind: .muted) { return }
            if ownedSnapshot != nil { return }
            if activeScope == .none {
                activeScope = .externalSystem
                pauseOrigin = .externalSystemMute
                onLog?("mic_os_mute.external_muted", "action=auto_pause")
                onExternalMuteRequested?(.externalSystemMute)
            }
        case .unmuted:
            if shouldSuppressSelfEvent(kind: .unmuted) { return }
            if ownedSnapshot != nil {
                if now() <= pendingAirPodsUnmuteUntil {
                    onLog?("mic_os_mute.airpods_unmute_in_flight", "conflict=suppressed")
                    return
                }
                // Fail-closed для приватности: GRAF не снимает паузу в записи автоматически,
                // если микрофон включила сторонняя программа.
                activeScope = .externalUnmuteConflict
                onLog?("mic_os_mute.external_unmute_conflict", "method=mute_property")
                onExternalUnmuteConflict?()
            } else if activeScope == .externalSystem, pauseOrigin == .externalSystemMute {
                onLog?("mic_os_mute.external_unmuted", "action=auto_resume")
                onExternalUnmuteRequested?(.externalSystemMute)
            }
        case .volumeRaisedWhileMuted(let volume):
            guard let snapshot = ownedSnapshot, snapshot.method == .volumeFallback, volume > 0.01 else { return }
            let currentTime = now()
            agcReassertTimestamps = agcReassertTimestamps.filter {
                currentTime.timeIntervalSince($0) < Self.agcWindowSeconds
            }
            if agcReassertTimestamps.count < Self.maxAgcReassertionsPerWindow {
                agcReassertTimestamps.append(currentTime)
                markSelfMutation(.volumeZero)
                let updated = backend.setUniformVolume(0.0, deviceUID: snapshot.deviceUID, preferredElements: snapshot.channelElements)
                if updated == nil {
                    activeScope = .externalUnmuteConflict
                    onLog?("mic_os_mute.external_unmute_conflict", "method=volume_fallback_reassert_failed")
                    onExternalUnmuteConflict?()
                } else {
                    onLog?("mic_os_mute.agc_reasserted", "count=\(agcReassertTimestamps.count)")
                }
            } else {
                activeScope = .externalUnmuteConflict
                onLog?("mic_os_mute.external_unmute_conflict", "method=volume_fallback")
                onExternalUnmuteConflict?()
            }
        }
    }

    private func resolveTargetDeviceUID(selectedDeviceUID: String?) -> String? {
        let trimmed = selectedDeviceUID?.trimmingCharacters(in: .whitespacesAndNewlines)
        if let trimmed, !trimmed.isEmpty { return trimmed }
        return monitoringDeviceUID ?? backend.defaultInputDeviceUID()
    }

    private func restoreSnapshot(_ snapshot: SystemMicrophoneMuteSnapshot, onlyIfStillMuted: Bool) -> Bool {
        markSelfMutation(.unmuted)
        switch snapshot.method {
        case .muteProperty:
            if onlyIfStillMuted {
                guard let current = backend.readMuted(deviceUID: snapshot.deviceUID) else {
                    return false
                }
                if !current {
                    return true
                }
            }
            if !snapshot.previousChannelMuted.isEmpty {
                return backend.setChannelMuted(snapshot.previousChannelMuted, deviceUID: snapshot.deviceUID)
            }
            let elements = snapshot.channelElements.isEmpty ? nil : snapshot.channelElements
            return backend.setMuted(snapshot.previousMuted, deviceUID: snapshot.deviceUID, elements: elements) != nil
        case .volumeFallback:
            if onlyIfStillMuted {
                let current = backend.readChannelVolumes(deviceUID: snapshot.deviceUID)
                guard let maxVol = current.values.max() else {
                    return false
                }
                if maxVol > 0.02 {
                    return true
                }
            }
            return backend.setChannelVolumes(snapshot.previousChannelVolumes, deviceUID: snapshot.deviceUID)
        }
    }

    private func startBackendObservation(deviceUID: String, followDefaultInput: Bool, observeVolume: Bool) {
        backend.startObserving(
            deviceUID: deviceUID,
            followDefaultInput: followDefaultInput,
            observeVolume: observeVolume
        ) { [weak self] event in
            Task { @MainActor [weak self] in
                self?.handleExternalEvent(event)
            }
        }
    }

    private func markSelfMutation(_ kind: SelfMutationKind) {
        suppressedSelfMutation = (kind: kind, until: now().addingTimeInterval(Self.selfMutationGuardSeconds))
    }

    private func shouldSuppressSelfEvent(kind: SelfMutationKind) -> Bool {
        guard let guardEntry = suppressedSelfMutation else { return false }
        suppressedSelfMutation = nil
        if now() > guardEntry.until {
            return false
        }
        return guardEntry.kind == kind
    }

    private func setAirPodsControllable(_ enabled: Bool) {
        airPodsLock.withLock {
            airPodsCanHandleToggle = enabled
        }
    }

    private func canHandleAirPodsToggle() -> Bool {
        airPodsLock.withLock {
            airPodsCanHandleToggle
        }
    }

    private func installAirPodsHandlerIfNeeded() {
        guard !airPodsHandlerInstalled else { return }
        #if canImport(AVFAudio)
        do {
            try AVAudioApplication.shared.setInputMuteStateChangeHandler { [weak self] shouldMute in
                guard let self, self.canHandleAirPodsToggle() else { return false }
                Task { @MainActor [weak self] in
                    guard let self, self.recordingSessionActive else { return }
                    if shouldMute {
                        self.pendingAirPodsUnmuteUntil = .distantPast
                        self.onExternalMuteRequested?(.airPodsGesture)
                    } else {
                        self.pendingAirPodsUnmuteUntil = self.now().addingTimeInterval(2.0)
                        self.onExternalUnmuteRequested?(.airPodsGesture)
                    }
                }
                return true
            }
            airPodsHandlerInstalled = true
        } catch {
            onLog?("mic_os_mute.airpods_handler_unavailable", "error=\(error)")
        }
        #endif
    }
}
