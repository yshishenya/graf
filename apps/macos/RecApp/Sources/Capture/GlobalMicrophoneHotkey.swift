import Foundation
#if canImport(Carbon)
import Carbon.HIToolbox
#endif

/// Описание глобального сочетания клавиш для быстрого выключения/включения микрофона поверх любых окон.
public struct GlobalHotkeyBinding: Equatable, Sendable {
    public let keyCode: UInt32
    public let carbonModifiers: UInt32
    public let displayLabel: String

    public init(keyCode: UInt32, carbonModifiers: UInt32, displayLabel: String) {
        self.keyCode = keyCode
        self.carbonModifiers = carbonModifiers
        self.displayLabel = displayLabel
    }

    #if canImport(Carbon)
    /// Основное сочетание `⌃⌥M`: не конфликтует с Zoom, Teams, Meet, Telegram и меню окна `⌘M`.
    public static let primary = GlobalHotkeyBinding(
        keyCode: UInt32(kVK_ANSI_M),
        carbonModifiers: UInt32(controlKey | optionKey),
        displayLabel: "⌃⌥M"
    )
    /// Запасное сочетание, если `⌃⌥M` уже занято другим приложением.
    public static let fallback = GlobalHotkeyBinding(
        keyCode: UInt32(kVK_ANSI_M),
        carbonModifiers: UInt32(controlKey | optionKey | shiftKey),
        displayLabel: "⌃⌥⇧M"
    )
    #else
    public static let primary = GlobalHotkeyBinding(keyCode: 46, carbonModifiers: 1, displayLabel: "⌃⌥M")
    public static let fallback = GlobalHotkeyBinding(keyCode: 46, carbonModifiers: 2, displayLabel: "⌃⌥⇧M")
    #endif

    public static let candidates: [GlobalHotkeyBinding] = [.primary, .fallback]
}

@MainActor
public protocol GlobalHotkeyRegistering: AnyObject {
    func register(binding: GlobalHotkeyBinding, handler: @escaping @MainActor () -> Void) -> Bool
    func unregister()
}

#if canImport(Carbon)
@MainActor
public final class CarbonGlobalHotkeyRegistrar: GlobalHotkeyRegistering {
    private static let signature: OSType = 0x47524146 // 'GRAF'
    private static var nextHotKeyID: UInt32 = 1
    private static var callbacks: [UInt32: @MainActor () -> Void] = [:]
    private static var handlerRef: EventHandlerRef?

    private var hotKeyRef: EventHotKeyRef?
    private var hotKeyIDNumber: UInt32?

    public init() {}

    public func register(binding: GlobalHotkeyBinding, handler: @escaping @MainActor () -> Void) -> Bool {
        unregister()
        Self.ensureEventHandlerInstalled()
        let idNumber = Self.nextHotKeyID
        Self.nextHotKeyID &+= 1
        if Self.nextHotKeyID == 0 { Self.nextHotKeyID = 1 }
        let id = EventHotKeyID(signature: Self.signature, id: idNumber)
        var ref: EventHotKeyRef?
        let status = RegisterEventHotKey(
            binding.keyCode,
            binding.carbonModifiers,
            id,
            GetApplicationEventTarget(),
            0,
            &ref
        )
        guard status == noErr, let ref else { return false }
        hotKeyRef = ref
        hotKeyIDNumber = idNumber
        Self.callbacks[idNumber] = handler
        return true
    }

    public func unregister() {
        if let hotKeyRef {
            UnregisterEventHotKey(hotKeyRef)
            self.hotKeyRef = nil
        }
        if let hotKeyIDNumber {
            Self.callbacks.removeValue(forKey: hotKeyIDNumber)
            self.hotKeyIDNumber = nil
        }
    }

    private static func ensureEventHandlerInstalled() {
        guard handlerRef == nil else { return }
        var eventType = EventTypeSpec(
            eventClass: OSType(kEventClassKeyboard),
            eventKind: UInt32(kEventHotKeyPressed)
        )
        var ref: EventHandlerRef?
        let status = InstallEventHandler(
            GetApplicationEventTarget(),
            { _, event, _ in
                guard let event else { return noErr }
                var hotKeyID = EventHotKeyID()
                let size = MemoryLayout<EventHotKeyID>.size
                let getStatus = GetEventParameter(
                    event,
                    EventParamName(kEventParamDirectObject),
                    EventParamType(typeEventHotKeyID),
                    nil,
                    size,
                    nil,
                    &hotKeyID
                )
                guard getStatus == noErr,
                      hotKeyID.signature == CarbonGlobalHotkeyRegistrar.signature else {
                    return noErr
                }
                let matchedID = hotKeyID.id
                MainActor.assumeIsolated {
                    CarbonGlobalHotkeyRegistrar.callbacks[matchedID]?()
                }
                return noErr
            },
            1,
            &eventType,
            nil,
            &ref
        )
        if status == noErr {
            handlerRef = ref
        }
    }
}
#endif

/// Регистрирует глобальное сочетание только на время активной записи (не мешает другим программам вне звонка).
/// Не требует разрешений «Универсальный доступ» или «Мониторинг ввода».
@MainActor
public final class GlobalMicrophoneHotkeyController {
    private let registrar: GlobalHotkeyRegistering
    private let candidates: [GlobalHotkeyBinding]
    public private(set) var activeBinding: GlobalHotkeyBinding?
    public var onToggle: (() -> Void)?
    public var onStatusChanged: ((String?) -> Void)?

    public init(
        registrar: GlobalHotkeyRegistering = CarbonGlobalHotkeyRegistrar(),
        candidates: [GlobalHotkeyBinding] = GlobalHotkeyBinding.candidates
    ) {
        self.registrar = registrar
        self.candidates = candidates
    }

    public func setRecordingActive(_ active: Bool) {
        if active {
            activate()
        } else {
            deactivate()
        }
    }

    @discardableResult
    public func activate() -> GlobalHotkeyBinding? {
        if let activeBinding { return activeBinding }
        for binding in candidates {
            let registered = registrar.register(binding: binding) { [weak self] in
                self?.onToggle?()
            }
            if registered {
                activeBinding = binding
                onStatusChanged?(binding.displayLabel)
                return binding
            }
        }
        activeBinding = nil
        onStatusChanged?(nil)
        return nil
    }

    public func deactivate() {
        guard activeBinding != nil else { return }
        registrar.unregister()
        activeBinding = nil
        onStatusChanged?(nil)
    }

    public func triggerForTesting() {
        guard activeBinding != nil else { return }
        onToggle?()
    }
}
