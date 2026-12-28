import Foundation
import TwoBrainRecShared
#if canImport(Carbon)
import Carbon.HIToolbox
#endif

/// Режим глобальной горячей клавиши управления микрофоном.
public enum GlobalHotkeyMode: String, Codable, Equatable, Sendable {
    case `default`
    case custom
    case disabled
}

/// Описание глобального сочетания клавиш для быстрого выключения/включения микрофона поверх любых окон.
public struct GlobalHotkeyBinding: Codable, Equatable, Sendable {
    public let keyCode: UInt32
    public let carbonModifiers: UInt32
    public let displayLabel: String

    public init(keyCode: UInt32, carbonModifiers: UInt32, displayLabel: String) {
        self.keyCode = keyCode
        self.carbonModifiers = carbonModifiers
        self.displayLabel = displayLabel
    }

    #if canImport(Carbon)
    public static let controlMask = UInt32(controlKey)
    public static let optionMask = UInt32(optionKey)
    public static let shiftMask = UInt32(shiftKey)
    public static let commandMask = UInt32(cmdKey)

    /// Основное сочетание `⌃⌥M`: простое, нажимается одной рукой, не конфликтует
    /// с Zoom, Teams, Meet, Telegram, Chrome, VS Code и меню окна `⌘M`.
    public static let primary = GlobalHotkeyBinding(
        keyCode: UInt32(kVK_ANSI_M),
        carbonModifiers: controlMask | optionMask,
        displayLabel: "⌃⌥M"
    )
    /// Запасное сочетание только для режима «по умолчанию», если `⌃⌥M` уже занято.
    public static let fallback = GlobalHotkeyBinding(
        keyCode: UInt32(kVK_ANSI_M),
        carbonModifiers: controlMask | optionMask | shiftMask,
        displayLabel: "⌃⌥⇧M"
    )
    #else
    public static let controlMask: UInt32 = 1 << 0
    public static let optionMask: UInt32 = 1 << 1
    public static let shiftMask: UInt32 = 1 << 2
    public static let commandMask: UInt32 = 1 << 3

    public static let primary = GlobalHotkeyBinding(
        keyCode: 46,
        carbonModifiers: controlMask | optionMask,
        displayLabel: "⌃⌥M"
    )
    public static let fallback = GlobalHotkeyBinding(
        keyCode: 46,
        carbonModifiers: controlMask | optionMask | shiftMask,
        displayLabel: "⌃⌥⇧M"
    )
    #endif

    public static let candidates: [GlobalHotkeyBinding] = [.primary, .fallback]

    /// Разбивка на отдельные клавиши для отображения аккуратных `<kbd>`-чипов в настройках.
    public var keyCaps: [String] {
        var caps: [String] = []
        if (carbonModifiers & Self.controlMask) != 0 { caps.append("⌃") }
        if (carbonModifiers & Self.optionMask) != 0 { caps.append("⌥") }
        if (carbonModifiers & Self.shiftMask) != 0 { caps.append("⇧") }
        if (carbonModifiers & Self.commandMask) != 0 { caps.append("⌘") }
        caps.append(Self.keyTitle(for: keyCode) ?? displayLabel)
        return caps
    }

    public static func makeBinding(
        code: String,
        ctrl: Bool,
        alt: Bool,
        shift: Bool,
        meta: Bool
    ) -> Result<GlobalHotkeyBinding, GlobalHotkeyValidationError> {
        guard let keyCode = keyCode(forWebCode: code),
              let keyTitle = keyTitle(for: keyCode) else {
            return .failure(.unsupportedKey)
        }
        var mods: UInt32 = 0
        if ctrl { mods |= controlMask }
        if alt { mods |= optionMask }
        if shift { mods |= shiftMask }
        if meta { mods |= commandMask }
        let label = modifierSymbols(for: mods) + keyTitle
        let binding = GlobalHotkeyBinding(keyCode: keyCode, carbonModifiers: mods, displayLabel: label)
        if let error = validate(binding) {
            return .failure(error)
        }
        return .success(binding)
    }

    public static func validate(_ binding: GlobalHotkeyBinding) -> GlobalHotkeyValidationError? {
        let isFnKey = isFunctionKey(binding.keyCode)
        let hasCtrl = (binding.carbonModifiers & controlMask) != 0
        let hasOpt = (binding.carbonModifiers & optionMask) != 0
        let hasShift = (binding.carbonModifiers & shiftMask) != 0
        let hasCmd = (binding.carbonModifiers & commandMask) != 0

        if !isFnKey && !hasCtrl && !hasOpt && !hasCmd {
            return .missingModifier
        }
        // Голый Option + буква/цифра мешает вводу спецсимволов и диакритики на macOS.
        if !isFnKey && hasOpt && !hasCtrl && !hasCmd {
            return .optionOnlyBreaksTyping
        }
        if isReservedSystemShortcut(keyCode: binding.keyCode, ctrl: hasCtrl, opt: hasOpt, shift: hasShift, cmd: hasCmd) {
            return .reservedSystemShortcut
        }
        return nil
    }

    public static func modifierSymbols(for modifiers: UInt32) -> String {
        var result = ""
        if (modifiers & controlMask) != 0 { result += "⌃" }
        if (modifiers & optionMask) != 0 { result += "⌥" }
        if (modifiers & shiftMask) != 0 { result += "⇧" }
        if (modifiers & commandMask) != 0 { result += "⌘" }
        return result
    }

    private static func isReservedSystemShortcut(
        keyCode: UInt32,
        ctrl: Bool,
        opt: Bool,
        shift: Bool,
        cmd: Bool
    ) -> Bool {
        #if canImport(Carbon)
        if cmd && !ctrl && !opt && !shift {
            let blocked: Set<UInt32> = [
                UInt32(kVK_ANSI_C), UInt32(kVK_ANSI_V), UInt32(kVK_ANSI_X),
                UInt32(kVK_ANSI_Z), UInt32(kVK_ANSI_A), UInt32(kVK_ANSI_Q),
                UInt32(kVK_ANSI_W), UInt32(kVK_ANSI_M), UInt32(kVK_ANSI_H),
                UInt32(kVK_ANSI_S), UInt32(kVK_Tab), UInt32(kVK_Space),
            ]
            if blocked.contains(keyCode) { return true }
        }
        if cmd && shift && !ctrl && !opt {
            let screenshots: Set<UInt32> = [
                UInt32(kVK_ANSI_3), UInt32(kVK_ANSI_4), UInt32(kVK_ANSI_5), UInt32(kVK_ANSI_Q),
            ]
            if screenshots.contains(keyCode) { return true }
        }
        if ctrl && cmd && !opt && !shift && keyCode == UInt32(kVK_ANSI_Q) {
            return true
        }
        if ctrl && !opt && !shift && !cmd && keyCode == UInt32(kVK_Space) {
            return true
        }
        #endif
        return false
    }

    public static func isFunctionKey(_ keyCode: UInt32) -> Bool {
        #if canImport(Carbon)
        let fnKeys: Set<UInt32> = [
            UInt32(kVK_F1), UInt32(kVK_F2), UInt32(kVK_F3), UInt32(kVK_F4),
            UInt32(kVK_F5), UInt32(kVK_F6), UInt32(kVK_F7), UInt32(kVK_F8),
            UInt32(kVK_F9), UInt32(kVK_F10), UInt32(kVK_F11), UInt32(kVK_F12),
            UInt32(kVK_F13), UInt32(kVK_F14), UInt32(kVK_F15), UInt32(kVK_F16),
            UInt32(kVK_F17), UInt32(kVK_F18), UInt32(kVK_F19), UInt32(kVK_F20),
        ]
        return fnKeys.contains(keyCode)
        #else
        return false
        #endif
    }

    /// Перевод физического `KeyboardEvent.code` в macOS `kVK_*` — не зависит от русской/английской раскладки.
    public static func keyCode(forWebCode code: String) -> UInt32? {
        #if canImport(Carbon)
        switch code {
        case "KeyA": return UInt32(kVK_ANSI_A)
        case "KeyB": return UInt32(kVK_ANSI_B)
        case "KeyC": return UInt32(kVK_ANSI_C)
        case "KeyD": return UInt32(kVK_ANSI_D)
        case "KeyE": return UInt32(kVK_ANSI_E)
        case "KeyF": return UInt32(kVK_ANSI_F)
        case "KeyG": return UInt32(kVK_ANSI_G)
        case "KeyH": return UInt32(kVK_ANSI_H)
        case "KeyI": return UInt32(kVK_ANSI_I)
        case "KeyJ": return UInt32(kVK_ANSI_J)
        case "KeyK": return UInt32(kVK_ANSI_K)
        case "KeyL": return UInt32(kVK_ANSI_L)
        case "KeyM": return UInt32(kVK_ANSI_M)
        case "KeyN": return UInt32(kVK_ANSI_N)
        case "KeyO": return UInt32(kVK_ANSI_O)
        case "KeyP": return UInt32(kVK_ANSI_P)
        case "KeyQ": return UInt32(kVK_ANSI_Q)
        case "KeyR": return UInt32(kVK_ANSI_R)
        case "KeyS": return UInt32(kVK_ANSI_S)
        case "KeyT": return UInt32(kVK_ANSI_T)
        case "KeyU": return UInt32(kVK_ANSI_U)
        case "KeyV": return UInt32(kVK_ANSI_V)
        case "KeyW": return UInt32(kVK_ANSI_W)
        case "KeyX": return UInt32(kVK_ANSI_X)
        case "KeyY": return UInt32(kVK_ANSI_Y)
        case "KeyZ": return UInt32(kVK_ANSI_Z)
        case "Digit0": return UInt32(kVK_ANSI_0)
        case "Digit1": return UInt32(kVK_ANSI_1)
        case "Digit2": return UInt32(kVK_ANSI_2)
        case "Digit3": return UInt32(kVK_ANSI_3)
        case "Digit4": return UInt32(kVK_ANSI_4)
        case "Digit5": return UInt32(kVK_ANSI_5)
        case "Digit6": return UInt32(kVK_ANSI_6)
        case "Digit7": return UInt32(kVK_ANSI_7)
        case "Digit8": return UInt32(kVK_ANSI_8)
        case "Digit9": return UInt32(kVK_ANSI_9)
        case "Space": return UInt32(kVK_Space)
        case "Minus": return UInt32(kVK_ANSI_Minus)
        case "Equal": return UInt32(kVK_ANSI_Equal)
        case "BracketLeft": return UInt32(kVK_ANSI_LeftBracket)
        case "BracketRight": return UInt32(kVK_ANSI_RightBracket)
        case "Backslash": return UInt32(kVK_ANSI_Backslash)
        case "Semicolon": return UInt32(kVK_ANSI_Semicolon)
        case "Quote": return UInt32(kVK_ANSI_Quote)
        case "Comma": return UInt32(kVK_ANSI_Comma)
        case "Period": return UInt32(kVK_ANSI_Period)
        case "Slash": return UInt32(kVK_ANSI_Slash)
        case "Backquote": return UInt32(kVK_ANSI_Grave)
        case "F1": return UInt32(kVK_F1)
        case "F2": return UInt32(kVK_F2)
        case "F3": return UInt32(kVK_F3)
        case "F4": return UInt32(kVK_F4)
        case "F5": return UInt32(kVK_F5)
        case "F6": return UInt32(kVK_F6)
        case "F7": return UInt32(kVK_F7)
        case "F8": return UInt32(kVK_F8)
        case "F9": return UInt32(kVK_F9)
        case "F10": return UInt32(kVK_F10)
        case "F11": return UInt32(kVK_F11)
        case "F12": return UInt32(kVK_F12)
        case "F13": return UInt32(kVK_F13)
        case "F14": return UInt32(kVK_F14)
        case "F15": return UInt32(kVK_F15)
        case "F16": return UInt32(kVK_F16)
        case "F17": return UInt32(kVK_F17)
        case "F18": return UInt32(kVK_F18)
        case "F19": return UInt32(kVK_F19)
        case "F20": return UInt32(kVK_F20)
        case "ArrowLeft": return UInt32(kVK_LeftArrow)
        case "ArrowRight": return UInt32(kVK_RightArrow)
        case "ArrowUp": return UInt32(kVK_UpArrow)
        case "ArrowDown": return UInt32(kVK_DownArrow)
        default: return nil
        }
        #else
        return nil
        #endif
    }

    public static func keyTitle(for keyCode: UInt32) -> String? {
        #if canImport(Carbon)
        switch Int(keyCode) {
        case kVK_ANSI_A: return "A"
        case kVK_ANSI_B: return "B"
        case kVK_ANSI_C: return "C"
        case kVK_ANSI_D: return "D"
        case kVK_ANSI_E: return "E"
        case kVK_ANSI_F: return "F"
        case kVK_ANSI_G: return "G"
        case kVK_ANSI_H: return "H"
        case kVK_ANSI_I: return "I"
        case kVK_ANSI_J: return "J"
        case kVK_ANSI_K: return "K"
        case kVK_ANSI_L: return "L"
        case kVK_ANSI_M: return "M"
        case kVK_ANSI_N: return "N"
        case kVK_ANSI_O: return "O"
        case kVK_ANSI_P: return "P"
        case kVK_ANSI_Q: return "Q"
        case kVK_ANSI_R: return "R"
        case kVK_ANSI_S: return "S"
        case kVK_ANSI_T: return "T"
        case kVK_ANSI_U: return "U"
        case kVK_ANSI_V: return "V"
        case kVK_ANSI_W: return "W"
        case kVK_ANSI_X: return "X"
        case kVK_ANSI_Y: return "Y"
        case kVK_ANSI_Z: return "Z"
        case kVK_ANSI_0: return "0"
        case kVK_ANSI_1: return "1"
        case kVK_ANSI_2: return "2"
        case kVK_ANSI_3: return "3"
        case kVK_ANSI_4: return "4"
        case kVK_ANSI_5: return "5"
        case kVK_ANSI_6: return "6"
        case kVK_ANSI_7: return "7"
        case kVK_ANSI_8: return "8"
        case kVK_ANSI_9: return "9"
        case kVK_Space: return "Space"
        case kVK_ANSI_Minus: return "-"
        case kVK_ANSI_Equal: return "="
        case kVK_ANSI_LeftBracket: return "["
        case kVK_ANSI_RightBracket: return "]"
        case kVK_ANSI_Backslash: return "\\"
        case kVK_ANSI_Semicolon: return ";"
        case kVK_ANSI_Quote: return "'"
        case kVK_ANSI_Comma: return ","
        case kVK_ANSI_Period: return "."
        case kVK_ANSI_Slash: return "/"
        case kVK_ANSI_Grave: return "`"
        case kVK_F1: return "F1"
        case kVK_F2: return "F2"
        case kVK_F3: return "F3"
        case kVK_F4: return "F4"
        case kVK_F5: return "F5"
        case kVK_F6: return "F6"
        case kVK_F7: return "F7"
        case kVK_F8: return "F8"
        case kVK_F9: return "F9"
        case kVK_F10: return "F10"
        case kVK_F11: return "F11"
        case kVK_F12: return "F12"
        case kVK_F13: return "F13"
        case kVK_F14: return "F14"
        case kVK_F15: return "F15"
        case kVK_F16: return "F16"
        case kVK_F17: return "F17"
        case kVK_F18: return "F18"
        case kVK_F19: return "F19"
        case kVK_F20: return "F20"
        case kVK_LeftArrow: return "←"
        case kVK_RightArrow: return "→"
        case kVK_UpArrow: return "↑"
        case kVK_DownArrow: return "↓"
        default: return nil
        }
        #else
        return keyCode == 46 ? "M" : nil
        #endif
    }
}

public enum GlobalHotkeyValidationError: Error, Equatable, Sendable {
    case unsupportedKey
    case missingModifier
    case optionOnlyBreaksTyping
    case reservedSystemShortcut

    public var userMessage: String {
        switch self {
        case .unsupportedKey:
            return GrafL10n.tr("hotkey.error.unsupportedKey")
        case .missingModifier:
            return GrafL10n.tr("hotkey.error.missingModifier")
        case .optionOnlyBreaksTyping:
            return GrafL10n.tr("hotkey.error.optionOnly")
        case .reservedSystemShortcut:
            return GrafL10n.tr("hotkey.error.reserved")
        }
    }
}

public struct GlobalHotkeyPreference: Codable, Equatable, Sendable {
    public let mode: GlobalHotkeyMode
    public let customBinding: GlobalHotkeyBinding?

    public init(mode: GlobalHotkeyMode, customBinding: GlobalHotkeyBinding? = nil) {
        self.mode = mode
        self.customBinding = customBinding
    }

    public static let `default` = GlobalHotkeyPreference(mode: .default, customBinding: nil)
    public static let disabled = GlobalHotkeyPreference(mode: .disabled, customBinding: nil)

    public var effectiveDisplayBinding: GlobalHotkeyBinding? {
        switch mode {
        case .default: return .primary
        case .custom: return customBinding
        case .disabled: return nil
        }
    }
}

public struct GlobalHotkeyStatus: Equatable, Sendable {
    public enum Tone: String, Equatable, Sendable {
        case ok
        case info
        case warning
        case error
        case muted
    }

    public let mode: GlobalHotkeyMode
    public let configuredBinding: GlobalHotkeyBinding?
    public let activeBinding: GlobalHotkeyBinding?
    public let fallbackUsed: Bool
    public let conflict: Bool
    public let conflictLabel: String?
    public let tone: Tone
    public let message: String

    public init(
        mode: GlobalHotkeyMode,
        configuredBinding: GlobalHotkeyBinding?,
        activeBinding: GlobalHotkeyBinding?,
        fallbackUsed: Bool = false,
        conflict: Bool = false,
        conflictLabel: String? = nil,
        tone: Tone,
        message: String
    ) {
        self.mode = mode
        self.configuredBinding = configuredBinding
        self.activeBinding = activeBinding
        self.fallbackUsed = fallbackUsed
        self.conflict = conflict
        self.conflictLabel = conflictLabel
        self.tone = tone
        self.message = message
    }
}

@MainActor
public protocol GlobalHotkeyRegistering: AnyObject {
    func register(binding: GlobalHotkeyBinding, handler: @escaping @MainActor () -> Void) -> Bool
    func probe(binding: GlobalHotkeyBinding) -> Bool
    func unregister()
}

public extension GlobalHotkeyRegistering {
    func probe(binding: GlobalHotkeyBinding) -> Bool {
        let ok = register(binding: binding) {}
        if ok { unregister() }
        return ok
    }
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

    public func probe(binding: GlobalHotkeyBinding) -> Bool {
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
        if status == noErr, let ref {
            UnregisterEventHotKey(ref)
            return true
        }
        return false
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
    private let defaultCandidates: [GlobalHotkeyBinding]
    public private(set) var preference: GlobalHotkeyPreference
    public private(set) var activeBinding: GlobalHotkeyBinding?
    public private(set) var currentStatus: GlobalHotkeyStatus
    private var recordingActive = false
    private var suspended = false

    public var onToggle: (() -> Void)?
    public var onStatusChanged: ((String?) -> Void)?
    public var onDetailedStatusChanged: ((GlobalHotkeyStatus) -> Void)?

    public init(
        registrar: GlobalHotkeyRegistering = CarbonGlobalHotkeyRegistrar(),
        candidates: [GlobalHotkeyBinding] = GlobalHotkeyBinding.candidates,
        preference: GlobalHotkeyPreference = .default
    ) {
        self.registrar = registrar
        self.defaultCandidates = candidates
        self.preference = preference
        self.currentStatus = Self.idleStatus(for: preference, defaultPrimary: candidates.first ?? .primary)
    }

    public func setRecordingActive(_ active: Bool) {
        recordingActive = active
        if active && !suspended {
            _ = activate()
        } else {
            deactivate()
        }
    }

    public func setSuspended(_ suspended: Bool) {
        guard self.suspended != suspended else { return }
        self.suspended = suspended
        if suspended {
            let hadActive = activeBinding != nil
            unregisterSilently()
            if hadActive {
                onStatusChanged?(nil)
            }
        } else if recordingActive {
            _ = activate()
        }
    }

    /// Проверяет доступность нового сочетания в ОС без потери текущего рабочего сочетания.
    /// При успехе сохраняет новую настройку и сразу перерегистрирует её (если идёт запись).
    @discardableResult
    public func applyPreference(_ newPreference: GlobalHotkeyPreference) -> GlobalHotkeyStatus {
        switch newPreference.mode {
        case .disabled:
            preference = .disabled
            unregisterSilently()
            let status = GlobalHotkeyStatus(
                mode: .disabled,
                configuredBinding: nil,
                activeBinding: nil,
                tone: .muted,
                message: GrafL10n.tr("hotkey.status.disabled")
            )
            publish(status)
            return status

        case .custom:
            guard let binding = newPreference.customBinding else {
                return currentStatus
            }
            if let error = GlobalHotkeyBinding.validate(binding) {
                return GlobalHotkeyStatus(
                    mode: preference.mode,
                    configuredBinding: preference.effectiveDisplayBinding,
                    activeBinding: activeBinding ?? (preference.mode == .default ? .primary : preference.customBinding),
                    conflict: true,
                    conflictLabel: binding.displayLabel,
                    tone: .warning,
                    message: error.userMessage
                )
            }
            let wasRegistered = activeBinding != nil
            let previousBinding = activeBinding
            unregisterSilently()
            let isFree = registrar.probe(binding: binding)
            guard isFree else {
                var restoredBinding: GlobalHotkeyBinding?
                if wasRegistered, recordingActive, !suspended, let previousBinding {
                    if registerBinding(previousBinding) {
                        restoredBinding = previousBinding
                    } else {
                        publish(GlobalHotkeyStatus(
                            mode: preference.mode,
                            configuredBinding: preference.effectiveDisplayBinding,
                            activeBinding: nil,
                            conflict: true,
                            conflictLabel: binding.displayLabel,
                            tone: .error,
                            message: GrafL10n.format(
                                "hotkey.status.occupiedRestoreFailed",
                                ["shortcut": binding.displayLabel, "previous": previousBinding.displayLabel]
                            )
                        ))
                        return currentStatus
                    }
                }
                let activeHint = restoredBinding.map {
                    GrafL10n.format("hotkey.status.occupiedHintRestored", ["shortcut": $0.displayLabel])
                } ?? (preference.effectiveDisplayBinding.map {
                    GrafL10n.format("hotkey.status.occupiedHintKept", ["shortcut": $0.displayLabel])
                } ?? "")
                return GlobalHotkeyStatus(
                    mode: preference.mode,
                    configuredBinding: preference.effectiveDisplayBinding,
                    activeBinding: restoredBinding,
                    conflict: true,
                    conflictLabel: binding.displayLabel,
                    tone: .error,
                    message: GrafL10n.format(
                        "hotkey.status.occupiedWithHint",
                        ["shortcut": binding.displayLabel, "hint": activeHint]
                    )
                )
            }
            preference = newPreference
            if recordingActive && !suspended {
                let ok = registerBinding(binding)
                let status = ok
                    ? GlobalHotkeyStatus(
                        mode: .custom,
                        configuredBinding: binding,
                        activeBinding: binding,
                        tone: .ok,
                        message: GrafL10n.tr("hotkey.status.activeDuringRecording")
                    )
                    : GlobalHotkeyStatus(
                        mode: .custom,
                        configuredBinding: binding,
                        activeBinding: nil,
                        conflict: true,
                        conflictLabel: binding.displayLabel,
                        tone: .error,
                        message: GrafL10n.format("hotkey.status.occupied", ["shortcut": binding.displayLabel])
                    )
                publish(status)
                return status
            } else {
                let status = GlobalHotkeyStatus(
                    mode: .custom,
                    configuredBinding: binding,
                    activeBinding: binding,
                    tone: .ok,
                    message: GrafL10n.tr("hotkey.status.readyForRecording")
                )
                publish(status)
                return status
            }

        case .default:
            preference = .default
            unregisterSilently()
            if recordingActive && !suspended {
                _ = activate()
                return currentStatus
            }
            let status = inspectDefaultAvailability()
            publish(status)
            return status
        }
    }

    public func inspectCurrentStatus() -> GlobalHotkeyStatus {
        if preference.mode == .disabled {
            return GlobalHotkeyStatus(
                mode: .disabled,
                configuredBinding: nil,
                activeBinding: nil,
                tone: .muted,
                message: GrafL10n.tr("hotkey.status.disabled")
            )
        }
        if recordingActive && !suspended {
            return currentStatus
        }
        switch preference.mode {
        case .default:
            return inspectDefaultAvailability()
        case .custom:
            guard let binding = preference.customBinding else {
                return inspectDefaultAvailability()
            }
            let available = registrar.probe(binding: binding)
            if available {
                return GlobalHotkeyStatus(
                    mode: .custom,
                    configuredBinding: binding,
                    activeBinding: binding,
                    tone: .ok,
                    message: GrafL10n.tr("hotkey.status.readyForRecording")
                )
            }
            return GlobalHotkeyStatus(
                mode: .custom,
                configuredBinding: binding,
                activeBinding: nil,
                conflict: true,
                conflictLabel: binding.displayLabel,
                tone: .error,
                message: GrafL10n.format("hotkey.status.occupiedChooseOther", ["shortcut": binding.displayLabel])
            )
        case .disabled:
            return currentStatus
        }
    }

    @discardableResult
    public func activate() -> GlobalHotkeyBinding? {
        if let activeBinding { return activeBinding }
        guard !suspended else { return nil }
        switch preference.mode {
        case .disabled:
            publish(GlobalHotkeyStatus(
                mode: .disabled,
                configuredBinding: nil,
                activeBinding: nil,
                tone: .muted,
                message: GrafL10n.tr("hotkey.status.disabled")
            ))
            return nil

        case .custom:
            guard let binding = preference.customBinding else { return nil }
            if registerBinding(binding) {
                publish(GlobalHotkeyStatus(
                    mode: .custom,
                    configuredBinding: binding,
                    activeBinding: binding,
                    tone: .ok,
                    message: GrafL10n.tr("hotkey.status.activeDuringRecording")
                ))
                return binding
            }
            publish(GlobalHotkeyStatus(
                mode: .custom,
                configuredBinding: binding,
                activeBinding: nil,
                conflict: true,
                conflictLabel: binding.displayLabel,
                tone: .error,
                message: GrafL10n.format("hotkey.status.occupiedChooseInSettings", ["shortcut": binding.displayLabel])
            ))
            return nil

        case .default:
            for (index, binding) in defaultCandidates.enumerated() {
                if registerBinding(binding) {
                    let usedFallback = index > 0
                    let primaryLabel = defaultCandidates.first?.displayLabel ?? GlobalHotkeyBinding.primary.displayLabel
                    publish(GlobalHotkeyStatus(
                        mode: .default,
                        configuredBinding: defaultCandidates.first,
                        activeBinding: binding,
                        fallbackUsed: usedFallback,
                        conflict: usedFallback,
                        conflictLabel: usedFallback ? primaryLabel : nil,
                        tone: usedFallback ? .warning : .ok,
                        message: usedFallback
                            ? GrafL10n.format("hotkey.status.fallbackActive", ["primary": primaryLabel, "fallback": binding.displayLabel])
                            : GrafL10n.tr("hotkey.status.activeDuringRecording")
                    ))
                    return binding
                }
            }
            let primaryLabel = defaultCandidates.first?.displayLabel ?? GlobalHotkeyBinding.primary.displayLabel
            publish(GlobalHotkeyStatus(
                mode: .default,
                configuredBinding: defaultCandidates.first,
                activeBinding: nil,
                conflict: true,
                conflictLabel: primaryLabel,
                tone: .error,
                message: GrafL10n.tr("hotkey.status.defaultsOccupiedSettings")
            ))
            return nil
        }
    }

    public func deactivate() {
        let hadActive = activeBinding != nil
        unregisterSilently()
        currentStatus = Self.idleStatus(
            for: preference,
            defaultPrimary: defaultCandidates.first ?? .primary
        )
        if hadActive {
            onStatusChanged?(nil)
        }
    }

    public func triggerForTesting() {
        guard activeBinding != nil else { return }
        onToggle?()
    }

    private func registerBinding(_ binding: GlobalHotkeyBinding) -> Bool {
        let registered = registrar.register(binding: binding) { [weak self] in
            self?.onToggle?()
        }
        if registered {
            activeBinding = binding
        }
        return registered
    }

    private func unregisterSilently() {
        if activeBinding != nil {
            registrar.unregister()
            activeBinding = nil
        }
    }

    private func inspectDefaultAvailability() -> GlobalHotkeyStatus {
        for (index, binding) in defaultCandidates.enumerated() {
            if registrar.probe(binding: binding) {
                let usedFallback = index > 0
                let primaryLabel = defaultCandidates.first?.displayLabel ?? GlobalHotkeyBinding.primary.displayLabel
                return GlobalHotkeyStatus(
                    mode: .default,
                    configuredBinding: defaultCandidates.first,
                    activeBinding: binding,
                    fallbackUsed: usedFallback,
                    conflict: usedFallback,
                    conflictLabel: usedFallback ? primaryLabel : nil,
                    tone: usedFallback ? .warning : .ok,
                    message: usedFallback
                        ? GrafL10n.format("hotkey.status.fallbackReady", ["primary": primaryLabel, "fallback": binding.displayLabel])
                        : GrafL10n.tr("hotkey.status.readyForRecording")
                )
            }
        }
        let primaryLabel = defaultCandidates.first?.displayLabel ?? GlobalHotkeyBinding.primary.displayLabel
        return GlobalHotkeyStatus(
            mode: .default,
            configuredBinding: defaultCandidates.first,
            activeBinding: nil,
            conflict: true,
            conflictLabel: primaryLabel,
            tone: .error,
            message: GrafL10n.tr("hotkey.status.defaultsOccupied")
        )
    }

    private func publish(_ status: GlobalHotkeyStatus) {
        currentStatus = status
        onStatusChanged?(recordingActive && !suspended ? status.activeBinding?.displayLabel : nil)
        onDetailedStatusChanged?(status)
    }

    private static func idleStatus(
        for preference: GlobalHotkeyPreference,
        defaultPrimary: GlobalHotkeyBinding
    ) -> GlobalHotkeyStatus {
        switch preference.mode {
        case .default:
            return GlobalHotkeyStatus(
                mode: .default,
                configuredBinding: defaultPrimary,
                activeBinding: defaultPrimary,
                tone: .ok,
                message: GrafL10n.tr("hotkey.status.readyForRecording")
            )
        case .custom:
            return GlobalHotkeyStatus(
                mode: .custom,
                configuredBinding: preference.customBinding,
                activeBinding: preference.customBinding,
                tone: .ok,
                message: GrafL10n.tr("hotkey.status.readyForRecording")
            )
        case .disabled:
            return GlobalHotkeyStatus(
                mode: .disabled,
                configuredBinding: nil,
                activeBinding: nil,
                tone: .muted,
                message: GrafL10n.tr("hotkey.status.disabled")
            )
        }
    }
}
