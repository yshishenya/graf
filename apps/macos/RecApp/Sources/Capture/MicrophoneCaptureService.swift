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

    private let bufferedSource: BufferedLocalRecordingSampleSource
    private let stateLock = NSLock()
    private let routeGeneration = RecordingAudioRouteGeneration.next()
    private var lastPresentationTime: RecordingAudioPresentationTimestamp?
    private var terminalFailurePublished = false
    #if canImport(AVFoundation) && canImport(CoreMedia) && canImport(AudioToolbox)
    private let captureQueue = DispatchQueue(label: "com.2brain.rec.microphone-sample-source")
    private var session: AVCaptureSession?
    private var audioOutput: AVCaptureAudioDataOutput?
    private var captureDelegate: AppOwnedMicrophoneCaptureDelegate?
    private var notificationObservers: [NSObjectProtocol] = []
    #endif

    public init(
        bufferCapacity: Int = 48_000 * 30,
        inputDeviceId: String? = nil
    ) {
        let normalizedInputDeviceId = inputDeviceId?.trimmingCharacters(in: .whitespacesAndNewlines)
        self.inputDeviceId = normalizedInputDeviceId?.isEmpty == true ? nil : normalizedInputDeviceId
        self.bufferedSource = BufferedLocalRecordingSampleSource(
            capacity: bufferCapacity,
            channelCount: 1
        )
    }

    deinit {
        stop()
    }

    public var channelCount: Int {
        1
    }

    public func start() throws {
        #if canImport(AVFoundation) && canImport(CoreMedia) && canImport(AudioToolbox)
        try captureQueue.sync {
            try startCaptureSession()
        }
        #else
        throw RecordingMicrophoneSampleSourceError.runtimeUnavailable
        #endif
    }

    public func stop() {
        #if canImport(AVFoundation) && canImport(CoreMedia) && canImport(AudioToolbox)
        captureQueue.sync {
            stopCaptureSession()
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
        stateLock.unlock()
        bufferedSource.append(RecordingAudioBatch(
            samples: [],
            format: RecordingAudioFormat(sampleRate: 48_000, channelCount: 1),
            presentationTime: presentationTime ?? RecordingAudioPresentationTimestamp(
                seconds: ProcessInfo.processInfo.systemUptime,
                clockDomain: .hostTime
            ),
            discontinuity: discontinuity,
            routeGeneration: routeGeneration
        ))
    }

    #if canImport(AVFoundation) && canImport(CoreMedia) && canImport(AudioToolbox)
    private func startCaptureSession() throws {
        stateLock.lock()
        let isAlreadyRunning = session != nil
        stateLock.unlock()
        guard !isAlreadyRunning else { return }

        guard let captureDevice = Self.captureDevice(id: inputDeviceId) else {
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
        stateLock.unlock()

        notificationObservers = [
            NotificationCenter.default.addObserver(
                forName: NSNotification.Name.AVCaptureSessionRuntimeError,
                object: session,
                queue: nil
            ) { [weak self] _ in
                self?.recordRuntimeFailure(.sourceStopped)
            },
            NotificationCenter.default.addObserver(
                forName: NSNotification.Name.AVCaptureDeviceWasDisconnected,
                object: captureDevice,
                queue: nil
            ) { [weak self] _ in
                // A disconnected microphone is a real source stop, not a
                // recoverable output-route change. Treat it fail-closed so the
                // writer preserves an honest prefix instead of continuing as if
                // the microphone still existed.
                self?.recordRuntimeFailure(.sourceStopped)
            }
        ]
    }

    private func stopCaptureSession() {
        stateLock.lock()
        let session = self.session
        let output = self.audioOutput
        let observers = notificationObservers
        self.session = nil
        self.audioOutput = nil
        self.captureDelegate = nil
        notificationObservers = []
        stateLock.unlock()

        observers.forEach(NotificationCenter.default.removeObserver)
        output?.setSampleBufferDelegate(nil, queue: nil)
        session?.stopRunning()
    }

    private func append(_ sampleBuffer: CMSampleBuffer) {
        guard let batch = SystemAudioSampleExtractor.extractRecordingAudioBatch(from: sampleBuffer) else { return }
        let routedBatch = RecordingAudioBatch(
            samples: batch.samples,
            format: batch.format,
            presentationTime: batch.presentationTime,
            discontinuity: batch.discontinuity,
            routeGeneration: routeGeneration
        )
        stateLock.lock()
        lastPresentationTime = routedBatch.presentationTime
        stateLock.unlock()
        appendCapturedBatch(routedBatch)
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
        for selection: RecordingMicrophoneSelection
    ) throws -> AppOwnedMicrophoneSampleSource {
        guard selection.isAccepted else {
            throw RecordingMicrophoneSampleSourceError.selectionNotAccepted
        }
        return AppOwnedMicrophoneSampleSource(inputDeviceId: selection.inputDeviceId)
    }

    public func startAppOwnedMicrophoneSampleSource(
        for selection: RecordingMicrophoneSelection
    ) throws -> AppOwnedMicrophoneSampleSource {
        let source = try makeAppOwnedMicrophoneSampleSource(for: selection)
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
