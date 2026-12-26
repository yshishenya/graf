import Foundation
import TwoBrainRecShared
#if canImport(AVFoundation)
import AVFoundation
#endif
#if canImport(CoreMedia)
import CoreMedia
#endif
#if canImport(AudioToolbox)
import AudioToolbox
#endif
#if canImport(CoreAudio)
import CoreAudio
#endif

public extension Notification.Name {
    static let twoBrainRecMicrophoneCaptureDegraded = Notification.Name("twoBrainRecMicrophoneCaptureDegraded")
    static let twoBrainRecMicrophoneDefaultRouteRebound = Notification.Name("twoBrainRecMicrophoneDefaultRouteRebound")
}

public protocol MicrophonePermissionAuthorizing: Sendable {
    func currentPermissionState() -> CapturePermissionState
    func requestPermission() async -> CapturePermissionState
}

public protocol RecordingMicrophoneInputProviding: Sendable {
    func availableInputs() -> [PhysicalAudioDevice]
    func defaultInputDevice() -> PhysicalAudioDevice?
    func inputDevice(id: String) -> PhysicalAudioDevice?
}

public enum RecordingMicrophoneSampleSourceError: Error {
    case selectionNotAccepted
    case runtimeUnavailable
    case runtimeStartFailed
}

public final class AppOwnedMicrophoneSampleSource: TimestampedLocalRecordingSampleSource, @unchecked Sendable {
    public let inputDeviceId: String?
    public let selectionMode: RecordingMicrophoneSelectionMode
    public let followsSystemDefault: Bool
    public var followsSystemDefaultInput: Bool { followsSystemDefault || fallbackToDefaultActive }
    public var muteTargetDeviceId: String? { effectiveDeviceUIDForMute }
    public var onMicrophoneRouteChanged: (@Sendable (_ deviceName: String?) -> Void)?
    public var onMicrophoneUnavailable: (@Sendable () -> Void)?

    private static let captureQueueKey = DispatchSpecificKey<UInt8>()
    private static let maxRebindAttempts = 6
    private static let rebindRetryDelayMs = 250
    private let bufferedSource: BufferedLocalRecordingSampleSource
    private let onTerminalRuntimeFailure: (@Sendable () -> Void)?
    private let stateLock = NSLock()
    private var routeGeneration = RecordingAudioRouteGeneration.next()
    private var lastPresentationTime: RecordingAudioPresentationTimestamp?
    private var lastFormat: RecordingAudioFormat?
    private var terminalFailurePublished = false
    private var stoppedByOwner = false
    private var fallbackToDefaultActive = false
    private var activeDeviceUID: String?
    private var rebindGeneration: UInt64 = 0
    #if canImport(AVFoundation) && canImport(CoreMedia) && canImport(AudioToolbox)
    private let captureQueue = DispatchQueue(label: "com.2brain.rec.microphone-sample-source")
    private var session: AVCaptureSession?
    private var audioOutput: AVCaptureAudioDataOutput?
    private var captureDelegate: AppOwnedMicrophoneCaptureDelegate?
    private var notificationObservers: [NSObjectProtocol] = []
    private var defaultInputRouteListener: AudioObjectPropertyListenerBlock?
    private var lastRouteChangeHostTime: TimeInterval?
    #endif

    public init(
        bufferCapacity: Int = 48_000 * 30,
        inputDeviceId: String? = nil,
        followsSystemDefault: Bool = false,
        selectionMode: RecordingMicrophoneSelectionMode? = nil,
        onTerminalRuntimeFailure: (@Sendable () -> Void)? = nil
    ) {
        let sanitizedInputDeviceId = Self.normalizeInputDeviceId(inputDeviceId)
        self.inputDeviceId = sanitizedInputDeviceId
        let resolvesDefault = followsSystemDefault || selectionMode == .macOSDefaultFallback || (sanitizedInputDeviceId == nil)
        self.followsSystemDefault = resolvesDefault
        self.selectionMode = selectionMode ?? (resolvesDefault ? .macOSDefaultFallback : .userSelected)
        self.activeDeviceUID = sanitizedInputDeviceId
        self.onTerminalRuntimeFailure = onTerminalRuntimeFailure
        self.bufferedSource = BufferedLocalRecordingSampleSource(
            capacity: bufferCapacity,
            channelCount: 1
        )
        #if canImport(AVFoundation) && canImport(CoreMedia) && canImport(AudioToolbox)
        captureQueue.setSpecific(key: Self.captureQueueKey, value: 1)
        #endif
    }

    private static func normalizeInputDeviceId(_ inputDeviceId: String?) -> String? {
        let normalizedInputDeviceId = inputDeviceId?.trimmingCharacters(in: .whitespacesAndNewlines)
        return normalizedInputDeviceId?.isEmpty == true ? nil : normalizedInputDeviceId
    }

    deinit {
        stop()
    }

    public var effectiveDeviceUIDForMute: String? {
        stateLock.lock()
        let follows = followsSystemDefault || fallbackToDefaultActive
        stateLock.unlock()
        return follows ? nil : inputDeviceId
    }

    public var activeInputDeviceUID: String? {
        stateLock.lock()
        let uid = activeDeviceUID
        stateLock.unlock()
        return uid
    }

    public var channelCount: Int {
        1
    }

    public func start() throws {
        #if canImport(AVFoundation) && canImport(CoreMedia) && canImport(AudioToolbox)
        try captureQueue.sync {
            stateLock.lock()
            stoppedByOwner = false
            fallbackToDefaultActive = followsSystemDefault
            rebindGeneration &+= 1
            stateLock.unlock()
            try startCaptureSession(preferredDeviceId: followsSystemDefault ? nil : inputDeviceId)
        }
        #else
        throw RecordingMicrophoneSampleSourceError.runtimeUnavailable
        #endif
    }

    public func stop() {
        #if canImport(AVFoundation) && canImport(CoreMedia) && canImport(AudioToolbox)
        let stopBlock = { [self] in
            stateLock.lock()
            stoppedByOwner = true
            rebindGeneration &+= 1
            stateLock.unlock()
            onMicrophoneRouteChanged = nil
            onMicrophoneUnavailable = nil
            stopCaptureSession()
        }
        if DispatchQueue.getSpecific(key: Self.captureQueueKey) != nil {
            stopBlock()
        } else {
            captureQueue.sync(execute: stopBlock)
        }
        #endif
    }

    public func stats() -> (frameCount: Int64, lastFrameAt: Date?) {
        bufferedSource.stats()
    }

    public func readTimestampedBatch(maximumFrameCount: Int) -> RecordingAudioBatch? {
        bufferedSource.readTimestampedBatch(maximumFrameCount: maximumFrameCount)
    }

    public func withQueuedFrameCountSnapshot(_ body: (Int64) -> Bool) -> Bool {
        bufferedSource.withQueuedFrameCountSnapshot(body)
    }

    public var timestampedDiagnostics: RecordingSampleSourceDiagnostics? {
        bufferedSource.timestampedDiagnostics
    }

    public var hasTimestampedOverflow: Bool {
        bufferedSource.hasTimestampedOverflow
    }

    /// Exposed for the native capture boundary and deterministic tests. It keeps
    /// the original PTS, source format and route generation intact for the v5
    /// timeline instead of reconstructing them while draining a FIFO.
    public func appendCapturedBatch(_ batch: RecordingAudioBatch) {
        bufferedSource.append(batch)
    }

    func recordRuntimeFailure(_ discontinuity: RecordingAudioDiscontinuity) {
        stateLock.lock()
        guard !terminalFailurePublished else {
            stateLock.unlock()
            return
        }
        terminalFailurePublished = true
        let presentationTime = lastPresentationTime
        let generation = routeGeneration
        let format = lastFormat ?? RecordingAudioFormat(sampleRate: 48_000, channelCount: 1)
        stateLock.unlock()
        bufferedSource.append(RecordingAudioBatch(
            samples: [],
            format: format,
            presentationTime: presentationTime ?? RecordingAudioPresentationTimestamp(
                seconds: ProcessInfo.processInfo.systemUptime,
                clockDomain: .hostTime
            ),
            discontinuity: discontinuity,
            routeGeneration: generation
        ))
        if discontinuity == .sourceStopped {
            onTerminalRuntimeFailure?()
        }
    }

    #if canImport(AVFoundation) && canImport(CoreMedia) && canImport(AudioToolbox)
    private func startCaptureSession(preferredDeviceId: String?) throws {
        stateLock.lock()
        let isAlreadyRunning = session != nil
        stateLock.unlock()
        guard !isAlreadyRunning else { return }

        guard let captureDevice = Self.captureDevice(id: preferredDeviceId)
            ?? (fallbackToDefaultActive ? Self.resolveFallbackCaptureDevice() : nil) else {
            throw RecordingMicrophoneSampleSourceError.runtimeUnavailable
        }

        let session = AVCaptureSession()
        let input: AVCaptureDeviceInput
        do {
            input = try AVCaptureDeviceInput(device: captureDevice)
        } catch {
            throw RecordingMicrophoneSampleSourceError.runtimeUnavailable
        }

        let output = AVCaptureAudioDataOutput()
        let captureDelegate = AppOwnedMicrophoneCaptureDelegate { [weak self] sampleBuffer in
            self?.append(sampleBuffer)
        }

        session.beginConfiguration()
        var committedConfiguration = false
        defer {
            if !committedConfiguration {
                session.commitConfiguration()
            }
        }

        guard session.canAddInput(input) else {
            throw RecordingMicrophoneSampleSourceError.runtimeStartFailed
        }
        session.addInput(input)

        guard session.canAddOutput(output) else {
            throw RecordingMicrophoneSampleSourceError.runtimeStartFailed
        }
        session.addOutput(output)
        output.setSampleBufferDelegate(captureDelegate, queue: captureQueue)

        session.commitConfiguration()
        committedConfiguration = true
        session.startRunning()
        guard session.isRunning else {
            output.setSampleBufferDelegate(nil, queue: nil)
            throw RecordingMicrophoneSampleSourceError.runtimeStartFailed
        }

        stateLock.lock()
        terminalFailurePublished = false
        self.session = session
        self.audioOutput = output
        self.captureDelegate = captureDelegate
        self.activeDeviceUID = Self.normalizeInputDeviceId(captureDevice.uniqueID)
        stateLock.unlock()

        final class WeakServiceBox: @unchecked Sendable {
            weak var service: AppOwnedMicrophoneSampleSource?
            init(_ service: AppOwnedMicrophoneSampleSource) { self.service = service }
        }
        let queue = captureQueue
        let serviceBox = WeakServiceBox(self)
        notificationObservers = [
            NotificationCenter.default.addObserver(
                forName: NSNotification.Name.AVCaptureSessionRuntimeError,
                object: session,
                queue: nil
            ) { _ in
                queue.async {
                    serviceBox.service?.handleSessionInterruptionOrDisconnect(forceFallbackToDefault: false)
                }
            },
            NotificationCenter.default.addObserver(
                forName: NSNotification.Name.AVCaptureDeviceWasDisconnected,
                object: captureDevice,
                queue: nil
            ) { _ in
                // При отключении Bluetooth-наушников (или USB-гарнитуры) автоматически
                // переключаемся на системный/встроенный микрофон, не останавливая запись.
                queue.async {
                    serviceBox.service?.handleSessionInterruptionOrDisconnect(forceFallbackToDefault: true)
                }
            }
        ]
        if followsSystemDefault || fallbackToDefaultActive {
            installDefaultInputRouteListener()
        }
    }

    private func installDefaultInputRouteListener() {
        guard defaultInputRouteListener == nil else { return }
        var address = AudioObjectPropertyAddress(
            mSelector: kAudioHardwarePropertyDefaultInputDevice,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        let listener: AudioObjectPropertyListenerBlock = { [weak self] _, _ in
            self?.handleDefaultInputRouteChange()
        }
        if AudioObjectAddPropertyListenerBlock(
            AudioObjectID(kAudioObjectSystemObject),
            &address,
            captureQueue,
            listener
        ) == noErr {
            stateLock.lock()
            defaultInputRouteListener = listener
            lastRouteChangeHostTime = nil
            stateLock.unlock()
        }
    }

    private func removeDefaultInputRouteListener() {
        stateLock.lock()
        let listener = defaultInputRouteListener
        defaultInputRouteListener = nil
        stateLock.unlock()
        guard let listener else { return }
        var address = AudioObjectPropertyAddress(
            mSelector: kAudioHardwarePropertyDefaultInputDevice,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        AudioObjectRemovePropertyListenerBlock(
            AudioObjectID(kAudioObjectSystemObject),
            &address,
            captureQueue,
            listener
        )
    }

    private func handleDefaultInputRouteChange() {
        dispatchPrecondition(condition: .onQueue(captureQueue))
        stateLock.lock()
        let isActive = session != nil && !stoppedByOwner && !terminalFailurePublished
        let follows = followsSystemDefault || fallbackToDefaultActive
        let currentUID = activeDeviceUID
        let now = ProcessInfo.processInfo.systemUptime
        if let lastRouteChangeHostTime, now - lastRouteChangeHostTime < 0.35 {
            stateLock.unlock()
            return
        }
        stateLock.unlock()
        guard isActive, follows else { return }
        if let candidate = Self.resolveFallbackCaptureDevice(), candidate.uniqueID == currentUID {
            return
        }
        stateLock.lock()
        lastRouteChangeHostTime = now
        stateLock.unlock()
        beginRebindSequence(attempt: 0)
    }

    private func handleSessionInterruptionOrDisconnect(forceFallbackToDefault: Bool) {
        dispatchPrecondition(condition: .onQueue(captureQueue))
        stateLock.lock()
        let isActive = !stoppedByOwner && !terminalFailurePublished
        if forceFallbackToDefault {
            fallbackToDefaultActive = true
        }
        stateLock.unlock()
        guard isActive else { return }
        beginRebindSequence(attempt: 0)
    }

    private func beginRebindSequence(attempt: Int) {
        dispatchPrecondition(condition: .onQueue(captureQueue))
        stateLock.lock()
        if stoppedByOwner || terminalFailurePublished {
            stateLock.unlock()
            return
        }
        if attempt == 0 {
            rebindGeneration &+= 1
        }
        let expectedGeneration = rebindGeneration
        stateLock.unlock()

        stopCaptureSession()

        guard let replacement = Self.resolveFallbackCaptureDevice() else {
            scheduleRebindRetryOrFail(attempt: attempt, generation: expectedGeneration)
            return
        }
        do {
            try startCaptureSession(preferredDeviceId: replacement.uniqueID)
            stateLock.lock()
            if replacement.uniqueID != inputDeviceId {
                fallbackToDefaultActive = true
            }
            let shouldFollowDefault = followsSystemDefault || fallbackToDefaultActive
            routeGeneration = RecordingAudioRouteGeneration.next()
            let generation = routeGeneration
            let presentationTime = lastPresentationTime
            let format = lastFormat ?? RecordingAudioFormat(sampleRate: 48_000, channelCount: 1)
            stateLock.unlock()
            if shouldFollowDefault {
                installDefaultInputRouteListener()
            }
            bufferedSource.append(RecordingAudioBatch(
                samples: [],
                format: format,
                presentationTime: presentationTime ?? RecordingAudioPresentationTimestamp(
                    seconds: ProcessInfo.processInfo.systemUptime,
                    clockDomain: .hostTime
                ),
                discontinuity: .routeChanged,
                routeGeneration: generation
            ))
            onMicrophoneRouteChanged?(replacement.localizedName)
        } catch {
            scheduleRebindRetryOrFail(attempt: attempt, generation: expectedGeneration)
        }
    }

    private func scheduleRebindRetryOrFail(attempt: Int, generation: UInt64) {
        if attempt + 1 < Self.maxRebindAttempts {
            captureQueue.asyncAfter(deadline: .now() + .milliseconds(Self.rebindRetryDelayMs)) { [weak self] in
                guard let self else { return }
                self.stateLock.lock()
                let stillCurrent = !self.stoppedByOwner && !self.terminalFailurePublished && self.rebindGeneration == generation
                self.stateLock.unlock()
                guard stillCurrent else { return }
                self.beginRebindSequence(attempt: attempt + 1)
            }
            return
        }
        recordRuntimeFailure(.sourceStopped)
        onMicrophoneUnavailable?()
    }

    internal func completeDefaultRouteRebind(reboundDeviceId: String?, displayName: String? = nil) {
        let normalizedId = Self.normalizeInputDeviceId(reboundDeviceId)
        stateLock.lock()
        activeDeviceUID = normalizedId
        if let normalizedId, normalizedId != inputDeviceId {
            fallbackToDefaultActive = true
        }
        routeGeneration = RecordingAudioRouteGeneration.next()
        let generation = routeGeneration
        let presentationTime = lastPresentationTime
        let format = lastFormat ?? RecordingAudioFormat(sampleRate: 48_000, channelCount: 1)
        stateLock.unlock()
        bufferedSource.append(RecordingAudioBatch(
            samples: [],
            format: format,
            presentationTime: presentationTime ?? RecordingAudioPresentationTimestamp(
                seconds: ProcessInfo.processInfo.systemUptime,
                clockDomain: .hostTime
            ),
            discontinuity: .routeChanged,
            routeGeneration: generation
        ))
        onMicrophoneRouteChanged?(displayName ?? normalizedId)
    }

    private func stopCaptureSession() {
        removeDefaultInputRouteListener()
        stateLock.lock()
        let session = self.session
        let output = self.audioOutput
        let observers = notificationObservers
        self.session = nil
        self.audioOutput = nil
        self.captureDelegate = nil
        self.activeDeviceUID = nil
        notificationObservers = []
        stateLock.unlock()

        observers.forEach(NotificationCenter.default.removeObserver)
        output?.setSampleBufferDelegate(nil, queue: nil)
        session?.stopRunning()
    }

    private func append(_ sampleBuffer: CMSampleBuffer) {
        guard let batch = SystemAudioSampleExtractor.extractRecordingAudioBatch(from: sampleBuffer) else { return }
        stateLock.lock()
        let generation = routeGeneration
        lastPresentationTime = batch.presentationTime
        lastFormat = batch.format
        stateLock.unlock()
        let routedBatch = RecordingAudioBatch(
            samples: batch.samples,
            format: batch.format,
            presentationTime: batch.presentationTime,
            discontinuity: batch.discontinuity,
            routeGeneration: generation
        )
        appendCapturedBatch(routedBatch)
    }

    private static func isAllowedFallbackDevice(_ device: AVCaptureDevice) -> Bool {
        guard device.isConnected else { return false }
        let name = device.localizedName.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        let uid = device.uniqueID.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        let blocked = ["virtual", "blackhole", "soundflower", "aggregate", "multi-output", "multi output"]
        return !blocked.contains(where: { name.contains($0) || uid.contains($0) })
    }

    private static func resolveFallbackCaptureDevice() -> AVCaptureDevice? {
        if let defaultDevice = AVCaptureDevice.default(for: .audio), isAllowedFallbackDevice(defaultDevice) {
            return defaultDevice
        }
        let discovery = AVCaptureDevice.DiscoverySession(
            deviceTypes: [.microphone, .external],
            mediaType: .audio,
            position: .unspecified
        ).devices
        return discovery.first(where: isAllowedFallbackDevice)
    }

    private static func captureDevice(id: String?) -> AVCaptureDevice? {
        let normalizedId = id?.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let normalizedId, !normalizedId.isEmpty else {
            return AVCaptureDevice.default(for: .audio)
        }
        if let discoveredDevice = AVCaptureDevice.DiscoverySession(
            deviceTypes: [.microphone, .external],
            mediaType: .audio,
            position: .unspecified
        ).devices.first(where: { $0.uniqueID == normalizedId }) {
            return discoveredDevice
        }

        let defaultDevice = AVCaptureDevice.default(for: .audio)
        return defaultDevice?.uniqueID == normalizedId ? defaultDevice : nil
    }

    private final class AppOwnedMicrophoneCaptureDelegate: NSObject, AVCaptureAudioDataOutputSampleBufferDelegate {
        private let sampleHandler: (CMSampleBuffer) -> Void

        init(sampleHandler: @escaping (CMSampleBuffer) -> Void) {
            self.sampleHandler = sampleHandler
        }

        func captureOutput(
            _ output: AVCaptureOutput,
            didOutput sampleBuffer: CMSampleBuffer,
            from connection: AVCaptureConnection
        ) {
            sampleHandler(sampleBuffer)
        }
    }
    #endif
}

public struct AVFoundationMicrophonePermissionAuthorizer: MicrophonePermissionAuthorizing {
    public init() {}

    public func currentPermissionState() -> CapturePermissionState {
        #if canImport(AVFoundation)
        switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .authorized:
            return .granted
        case .denied:
            return .denied
        case .restricted:
            return .restricted
        case .notDetermined:
            return .unknown
        @unknown default:
            return .unknown
        }
        #else
        return .unknown
        #endif
    }

    public func requestPermission() async -> CapturePermissionState {
        #if canImport(AVFoundation)
        let granted = await AVCaptureDevice.requestAccess(for: .audio)
        return granted ? .granted : currentPermissionState()
        #else
        return .unknown
        #endif
    }
}

public struct AVFoundationRecordingMicrophoneInputProvider: RecordingMicrophoneInputProviding {
    public init() {}

    public func availableInputs() -> [PhysicalAudioDevice] {
        #if canImport(AVFoundation)
        return AVCaptureDevice.DiscoverySession(
            deviceTypes: [.microphone, .external],
            mediaType: .audio,
            position: .unspecified
        ).devices.map(Self.physicalDevice)
        #else
        return []
        #endif
    }

    public func defaultInputDevice() -> PhysicalAudioDevice? {
        #if canImport(AVFoundation)
        return AVCaptureDevice.default(for: .audio).map(Self.physicalDevice)
        #else
        return nil
        #endif
    }

    public func inputDevice(id: String) -> PhysicalAudioDevice? {
        availableInputs().first { $0.id == id }
    }

    #if canImport(AVFoundation)
    private static func physicalDevice(from device: AVCaptureDevice) -> PhysicalAudioDevice {
        PhysicalAudioDevice(
            id: device.uniqueID,
            displayName: device.localizedName,
            direction: .input,
            deviceClass: deviceClass(id: device.uniqueID, name: device.localizedName),
            availabilityState: .available
        )
    }
    #endif

    public static func deviceClass(
        id: String,
        name: String,
        coreAudioTransportType: UInt32? = nil
    ) -> PhysicalDeviceClass {
        let normalized = "\(id) \(name)".lowercased()
        let normalizedName = name.lowercased()
        let normalizedId = id.lowercased()

        if normalized.contains("multi-output") ||
            normalized.contains("multi output") ||
            normalized.contains("multi_output") {
            return .multiOutput
        }
        if normalized.contains("aggregate") {
            return .aggregate
        }
        if normalized.contains("virtual") ||
            normalized.contains("blackhole") ||
            normalized.contains("soundflower") ||
            normalized.contains("loopback") {
            return .otherVirtual
        }

        let resolvedTransport = coreAudioTransportType ?? lookupCoreAudioTransportType(forUID: id)
        if let transport = resolvedTransport {
            // CoreAudio FourCC transport constants (AudioHardwareBase.h)
            switch transport {
            case 0x76697274: // kAudioDeviceTransportTypeVirtual ('virt')
                return .otherVirtual
            case 0x67727570: // kAudioDeviceTransportTypeAggregate ('grup')
                return .aggregate
            case 0x626C746E: // kAudioDeviceTransportTypeBuiltIn ('bltn')
                if normalizedId.contains("headphone") ||
                    normalizedName.contains("external") ||
                    normalizedName.contains("внешн") ||
                    normalizedName.contains("headset") {
                    return .wired
                }
                return .builtIn
            case 0x75736220: // kAudioDeviceTransportTypeUSB ('usb ')
                return .usb
            case 0x626C7565, // kAudioDeviceTransportTypeBluetooth ('blue')
                 0x626C6561: // kAudioDeviceTransportTypeBluetoothLE ('blea')
                return normalized.contains("airpods") ? .airpodsClass : .bluetooth
            case 0x7468756E, // kAudioDeviceTransportTypeThunderbolt ('thun')
                 0x70636920, // kAudioDeviceTransportTypePCI ('pci ')
                 0x31333934, // kAudioDeviceTransportTypeFireWire ('1394')
                 0x65617662, // kAudioDeviceTransportTypeAVB ('eavb')
                 0x64707274, // kAudioDeviceTransportTypeDisplayPort ('dprt')
                 0x68646D69, // kAudioDeviceTransportTypeHDMI ('hdmi')
                 0x63636170, // kAudioDeviceTransportTypeContinuityCapture ('ccap')
                 0x63637764, // kAudioDeviceTransportTypeContinuityCaptureWired ('ccwd')
                 0x6363776C: // kAudioDeviceTransportTypeContinuityCaptureWireless ('ccwl')
                return .wired
            case 0x61697270: // kAudioDeviceTransportTypeAirPlay ('airp')
                return .hdmiAirplay
            default:
                break
            }
        }

        if normalized.contains("airpods") {
            return .airpodsClass
        }
        if normalized.contains("bluetooth") {
            return .bluetooth
        }
        if normalized.contains("usb") {
            return .usb
        }
        if normalizedId.contains("headphone") ||
            normalized.contains("headset") ||
            normalized.contains("external microphone") ||
            normalized.contains("внешний микрофон") {
            return .wired
        }
        if normalized.contains("built-in") ||
            normalized.contains("built in") ||
            normalized.contains("builtin") ||
            normalized.contains("macbook") ||
            normalized.contains("imac") ||
            normalized.contains("mac mini") ||
            normalized.contains("mac studio") ||
            normalized.contains("mac pro") {
            return .builtIn
        }
        return .unknown
    }

    private static func lookupCoreAudioTransportType(forUID uid: String) -> UInt32? {
        #if canImport(CoreAudio)
        let trimmed = uid.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return nil }
        guard let deviceID = lookupCoreAudioDeviceID(forUID: trimmed),
              deviceID != kAudioObjectUnknown
        else {
            return nil
        }
        var address = AudioObjectPropertyAddress(
            mSelector: kAudioDevicePropertyTransportType,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        var transportType: UInt32 = 0
        var size = UInt32(MemoryLayout<UInt32>.size)
        let status = AudioObjectGetPropertyData(deviceID, &address, 0, nil, &size, &transportType)
        guard status == noErr, size == MemoryLayout<UInt32>.size, transportType != 0 else {
            return nil
        }
        return transportType
        #else
        return nil
        #endif
    }

    #if canImport(CoreAudio)
    private static func lookupCoreAudioDeviceID(forUID uid: String) -> AudioObjectID? {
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
            Int(dataSize) % MemoryLayout<AudioObjectID>.size == 0
        else {
            return nil
        }
        let count = Int(dataSize) / MemoryLayout<AudioObjectID>.size
        var devices = [AudioObjectID](repeating: kAudioObjectUnknown, count: count)
        let listStatus = devices.withUnsafeMutableBufferPointer { buffer in
            AudioObjectGetPropertyData(
                AudioObjectID(kAudioObjectSystemObject),
                &devicesAddress,
                0,
                nil,
                &dataSize,
                buffer.baseAddress!
            )
        }
        guard listStatus == noErr else { return nil }

        var uidAddress = AudioObjectPropertyAddress(
            mSelector: kAudioDevicePropertyDeviceUID,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        for device in devices where device != kAudioObjectUnknown {
            var cfUID: Unmanaged<CFString>?
            var uidSize = UInt32(MemoryLayout.size(ofValue: cfUID))
            let uidStatus = withUnsafeMutablePointer(to: &cfUID) { pointer in
                AudioObjectGetPropertyData(device, &uidAddress, 0, nil, &uidSize, pointer)
            }
            guard uidStatus == noErr,
                  let resolvedUID = cfUID?.takeRetainedValue() as String?
            else {
                continue
            }
            if resolvedUID == uid {
                return device
            }
        }
        return nil
    }
    #endif
}

public final class MicrophoneCaptureService: @unchecked Sendable {
    public typealias Clock = @Sendable () -> Date

    private let authorizer: MicrophonePermissionAuthorizing
    private let inputProvider: RecordingMicrophoneInputProviding
    private let inputCacheLock = NSLock()
    private var cachedAvailableInputs: [PhysicalAudioDevice]?
    private let clock: Clock
    private let inputPolicy: RecordingMicrophoneInputPolicy

    public init(
        authorizer: MicrophonePermissionAuthorizing = AVFoundationMicrophonePermissionAuthorizer(),
        inputProvider: RecordingMicrophoneInputProviding = AVFoundationRecordingMicrophoneInputProvider(),
        clock: @escaping Clock = Date.init,
        inputPolicy: RecordingMicrophoneInputPolicy = RecordingMicrophoneInputPolicy()
    ) {
        self.authorizer = authorizer
        self.inputProvider = inputProvider
        self.clock = clock
        self.inputPolicy = inputPolicy
    }

    public func preflight(
        sessionId: String,
        inputDeviceId: String? = nil,
        inputDisplayName: String = SystemAudioStatusLabels.defaultMicrophoneName
    ) -> MicrophoneCaptureSession {
        MicrophoneCaptureSession(
            sessionId: sessionId,
            permissionState: authorizer.currentPermissionState(),
            inputDeviceId: inputDeviceId,
            inputDisplayName: inputDisplayName
        )
    }

    public func requestPermissionAndPreflight(
        sessionId: String,
        inputDeviceId: String? = nil,
        inputDisplayName: String = SystemAudioStatusLabels.defaultMicrophoneName
    ) async -> MicrophoneCaptureSession {
        let currentState = authorizer.currentPermissionState()
        let state = currentState == .unknown
            ? await authorizer.requestPermission()
            : currentState
        return MicrophoneCaptureSession(
            sessionId: sessionId,
            permissionState: state,
            inputDeviceId: inputDeviceId,
            inputDisplayName: inputDisplayName
        )
    }

    /// Re-register the native microphone request before opening macOS settings.
    /// This is explicit recovery only; normal preflight still avoids a second
    /// prompt after a denial.
    public func requestPermissionForSettings() async -> CapturePermissionState {
        await authorizer.requestPermission()
    }

    public func availableRecordingMicrophoneInputs() -> [PhysicalAudioDevice] {
        inputCacheLock.lock()
        defer { inputCacheLock.unlock() }
        if let cachedAvailableInputs { return cachedAvailableInputs }
        let inputs = inputProvider.availableInputs()
        cachedAvailableInputs = inputs
        return inputs
    }

    public func invalidateAvailableRecordingMicrophoneInputs() {
        inputCacheLock.lock()
        cachedAvailableInputs = nil
        inputCacheLock.unlock()
    }

    public func makeAppOwnedMicrophoneSampleSource(
        for selection: RecordingMicrophoneSelection,
        onTerminalRuntimeFailure: (@Sendable () -> Void)? = nil
    ) throws -> AppOwnedMicrophoneSampleSource {
        guard selection.isAccepted else {
            throw RecordingMicrophoneSampleSourceError.selectionNotAccepted
        }
        return AppOwnedMicrophoneSampleSource(
            inputDeviceId: selection.inputDeviceId,
            followsSystemDefault: selection.mode == .macOSDefaultFallback,
            selectionMode: selection.mode,
            onTerminalRuntimeFailure: onTerminalRuntimeFailure
        )
    }

    public func startAppOwnedMicrophoneSampleSource(
        for selection: RecordingMicrophoneSelection,
        onTerminalRuntimeFailure: (@Sendable () -> Void)? = nil
    ) throws -> AppOwnedMicrophoneSampleSource {
        let source = try makeAppOwnedMicrophoneSampleSource(
            for: selection,
            onTerminalRuntimeFailure: onTerminalRuntimeFailure
        )
        try source.start()
        return source
    }

    public func blockedMicrophoneStreamEvidence(
        sessionId: String,
        selection: RecordingMicrophoneSelection,
        permissionState: CapturePermissionState,
        failureReason: LocalRecordingFailureReason
    ) -> (stream: AppOwnedMicrophoneStreamSession, health: MicrophoneStreamHealth) {
        let stream = AppOwnedMicrophoneStreamSession(
            sessionId: sessionId,
            selection: selection,
            permissionState: permissionState,
            streamKind: .appOwnedSampleSource,
            frameCount: 0,
            failureReason: failureReason
        )
        let health = MicrophoneStreamHealth(
            gateStatus: .blocked,
            failureReason: failureReason,
            framesObserved: false,
            timingConfidence: .missing,
            silenceStatus: .unknown,
            cleanupReadiness: .blocked,
            evidenceCodes: [
                permissionState.rawValue,
                failureReason.rawValue,
                FutureProcessingReadiness.blocked.rawValue
            ]
        )
        return (stream, health)
    }

    public func resolveRecordingMicrophoneSelection(
        selectedInputDeviceId: String?
    ) -> RecordingMicrophoneSelection {
        let selectedInputDeviceId = selectedInputDeviceId?.trimmingCharacters(in: .whitespacesAndNewlines)
        if let selectedInputDeviceId, !selectedInputDeviceId.isEmpty {
            guard let selected = availableRecordingMicrophoneInputs().first(where: {
                $0.id == selectedInputDeviceId
            }) else {
                return RecordingMicrophoneSelection(
                    selectionId: "recording-microphone-user-selected-\(selectedInputDeviceId)",
                    mode: .userSelected,
                    inputDeviceId: selectedInputDeviceId,
                    selectionResult: .unavailable,
                    rejectionReason: .deviceUnavailable,
                    resolvedAt: clock()
                )
            }
            return selection(for: selected, mode: .userSelected)
        }

        guard let defaultInput = inputProvider.defaultInputDevice() else {
            return RecordingMicrophoneSelection(
                selectionId: "recording-microphone-macos-default-missing",
                mode: .macOSDefaultFallback,
                selectionResult: .unavailable,
                rejectionReason: .deviceUnavailable,
                resolvedAt: clock()
            )
        }
        return selection(for: defaultInput, mode: .macOSDefaultFallback)
    }

    private func selection(
        for device: PhysicalAudioDevice,
        mode: RecordingMicrophoneSelectionMode
    ) -> RecordingMicrophoneSelection {
        let workingKind = inputPolicy.workingDeviceKind(for: device)
        if device.direction != .input {
            return selection(
                for: device,
                mode: mode,
                workingKind: workingKind,
                result: .rejected,
                rejectionReason: .inputIdentityUnproven
            )
        }

        if device.availabilityState != .available {
            return selection(
                for: device,
                mode: mode,
                workingKind: workingKind,
                result: .unavailable,
                rejectionReason: .deviceUnavailable
            )
        }

        if let rejectionReason = inputPolicy.rejectionReason(for: workingKind) {
            return selection(
                for: device,
                mode: mode,
                workingKind: workingKind,
                result: .rejected,
                rejectionReason: rejectionReason
            )
        }

        return selection(
            for: device,
            mode: mode,
            workingKind: workingKind,
            result: .accepted,
            rejectionReason: nil
        )
    }

    private func selection(
        for device: PhysicalAudioDevice,
        mode: RecordingMicrophoneSelectionMode,
        workingKind: PhysicalWorkingDeviceKind,
        result: RecordingMicrophoneSelectionResult,
        rejectionReason: RecordingMicrophoneSelectionRejectionReason?
    ) -> RecordingMicrophoneSelection {
        RecordingMicrophoneSelection(
            selectionId: "recording-microphone-\(mode.rawValue)-\(device.id)",
            mode: mode,
            inputDeviceId: device.id,
            inputDisplayName: device.displayName,
            deviceClass: device.deviceClass,
            workingDeviceKind: workingKind,
            selectionResult: result,
            rejectionReason: rejectionReason,
            resolvedAt: clock()
        )
    }

}
