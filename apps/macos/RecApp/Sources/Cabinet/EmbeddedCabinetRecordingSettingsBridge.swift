import Foundation
import WebKit
import TwoBrainRecShared

typealias RecordingSettingsReply = @MainActor @Sendable (Any?, String?) -> Void

public struct EmbeddedCabinetMicrophoneInputSnapshot: Equatable, Sendable {
    public let id: String
    public let name: String

    public init(id: String, name: String) {
        self.id = id
        self.name = name
    }
}

public struct EmbeddedCabinetMicrophoneSettingsSnapshot: Equatable, Sendable {
    public let selectedID: String
    public let defaultLabel: String
    public let inputs: [EmbeddedCabinetMicrophoneInputSnapshot]
    public let status: String
    public let note: String?
    public let disabled: Bool

    public init(
        selectedID: String,
        defaultLabel: String = GrafL10n.tr("captureControl.macOSDefault"),
        inputs: [EmbeddedCabinetMicrophoneInputSnapshot],
        status: String,
        note: String? = nil,
        disabled: Bool = false
    ) {
        self.selectedID = selectedID
        self.defaultLabel = defaultLabel
        self.inputs = inputs
        self.status = status
        self.note = note
        self.disabled = disabled
    }

    func toDictionary() -> [String: Any] {
        var result: [String: Any] = [
            "selectedID": selectedID,
            "defaultLabel": defaultLabel,
            "inputs": inputs.map { ["id": $0.id, "name": $0.name] },
            "status": status,
            "disabled": disabled
        ]
        if let note, !note.isEmpty {
            result["note"] = note
        }
        return result
    }
}

public struct EmbeddedCabinetLocalCacheSettingsSnapshot: Equatable, Sendable {
    public let summary: String
    public let freeSpace: String?
    public let warning: String?
    public let canOpenManager: Bool

    public init(
        summary: String,
        freeSpace: String? = nil,
        warning: String? = nil,
        canOpenManager: Bool = true
    ) {
        self.summary = summary
        self.freeSpace = freeSpace
        self.warning = warning
        self.canOpenManager = canOpenManager
    }

    func toDictionary() -> [String: Any] {
        var result: [String: Any] = [
            "summary": summary,
            "canOpenManager": canOpenManager
        ]
        if let freeSpace, !freeSpace.isEmpty {
            result["freeSpace"] = freeSpace
        }
        if let warning, !warning.isEmpty {
            result["warning"] = warning
        }
        return result
    }
}

/// Only local recording preferences (auto-record rules, microphone selection, local copies view)
/// cross this boundary — never capture start/stop commands.
@MainActor
final class EmbeddedCabinetRecordingSettingsBridge: NSObject, @preconcurrency WKScriptMessageHandlerWithReply {
    static let handlerName = "grafRecordingSettings"

    struct Request: Decodable {
        let version: Int
        let nonce: String
        let action: String
        let targetID: String?
        let rule: AutomaticRecordingRule?
        let microphoneID: String?

        init(
            version: Int,
            nonce: String,
            action: String,
            targetID: String? = nil,
            rule: AutomaticRecordingRule? = nil,
            microphoneID: String? = nil
        ) {
            self.version = version
            self.nonce = nonce
            self.action = action
            self.targetID = targetID
            self.rule = rule
            self.microphoneID = microphoneID
        }
    }

    private let routePolicy: DesktopCabinetRoutePolicy
    private let store: MeetingDetectionSettingsStore
    private let targets: () throws -> [MeetingTargetRegistryTarget]
    var microphoneSettingsProvider: (() -> EmbeddedCabinetMicrophoneSettingsSnapshot?)?
    var onSelectMicrophone: ((String?) -> Void)?
    var localCacheSettingsProvider: (() -> EmbeddedCabinetLocalCacheSettingsSnapshot?)?
    var onOpenLocalCache: (() -> Void)?
    private weak var webView: WKWebView?
    private var nonce: String?

    init(
        routePolicy: DesktopCabinetRoutePolicy,
        store: MeetingDetectionSettingsStore = MeetingDetectionSettingsStore(),
        targets: @escaping () throws -> [MeetingTargetRegistryTarget] = {
            try MeetingTargetRegistryStore(
                cacheURL: MeetingDetectionAppModule.targetRegistryCacheURL(),
                bundledRegistryURL: MeetingDetectionAppModule.bundledTargetRegistryURL
            ).resolve().document.targets
        },
        microphoneSettingsProvider: (() -> EmbeddedCabinetMicrophoneSettingsSnapshot?)? = nil,
        onSelectMicrophone: ((String?) -> Void)? = nil,
        localCacheSettingsProvider: (() -> EmbeddedCabinetLocalCacheSettingsSnapshot?)? = nil,
        onOpenLocalCache: (() -> Void)? = nil
    ) {
        self.routePolicy = routePolicy
        self.store = store
        self.targets = targets
        self.microphoneSettingsProvider = microphoneSettingsProvider
        self.onSelectMicrophone = onSelectMicrophone
        self.localCacheSettingsProvider = localCacheSettingsProvider
        self.onOpenLocalCache = onOpenLocalCache
        super.init()
        for name in [
            Notification.Name.twoBrainRecMeetingDetectionSettingsDidChange,
            .twoBrainRecMeetingTargetRegistryDidChange,
            .twoBrainRecRecordingSettingsDidChange
        ] {
            NotificationCenter.default.addObserver(self, selector: #selector(refresh), name: name, object: nil)
        }
    }

    deinit { NotificationCenter.default.removeObserver(self) }

    func activate(_ webView: WKWebView) {
        self.webView = webView
        let nonce = UUID().uuidString
        self.nonce = nonce
        webView.evaluateJavaScript("window.GRAFRecordingSettings?.connect('\(nonce)')", completionHandler: nil)
    }

    func invalidate() {
        nonce = nil
        webView = nil
    }

    @objc private func refresh() {
        guard let webView, nonce != nil, !webView.isLoading,
              Self.isSettingsURL(webView.url, policy: routePolicy) else { return }
        webView.evaluateJavaScript("window.GRAFRecordingSettings?.refresh()", completionHandler: nil)
    }

    static func isSettingsURL(_ url: URL?, policy: DesktopCabinetRoutePolicy) -> Bool {
        guard let url, url.query == nil,
              url.path == "/desktop/settings/recording" else { return false }
        return policy.decision(for: url).decision == .allow
    }

    static func allowedRequest(
        _ body: Any, sourceURL: URL?, currentURL: URL?, isMainFrame: Bool,
        isLoading: Bool, nonce: String?, routePolicy: DesktopCabinetRoutePolicy
    ) -> Request? {
        guard let nonce, isMainFrame, !isLoading,
              isSettingsURL(sourceURL, policy: routePolicy), isSettingsURL(currentURL, policy: routePolicy),
              let object = body as? [String: Any],
              JSONSerialization.isValidJSONObject(object),
              let data = try? JSONSerialization.data(withJSONObject: object),
              let request = try? JSONDecoder().decode(Request.self, from: data),
              request.version == 1, request.nonce == nonce else { return nil }
        var keys: Set<String> = ["version", "nonce", "action"]
        switch request.action {
        case "read", "openLocalCache":
            break
        case "set":
            guard request.targetID != nil, request.rule != nil else { return nil }
            keys.formUnion(["targetID", "rule"])
        case "setAll":
            guard request.rule != nil else { return nil }
            keys.insert("rule")
        case "setMicrophone":
            guard let microphoneID = request.microphoneID,
                  microphoneID.utf8.count <= 512,
                  microphoneID == microphoneID.trimmingCharacters(in: .whitespacesAndNewlines),
                  !microphoneID.unicodeScalars.contains(where: { CharacterSet.controlCharacters.contains($0) }) else {
                return nil
            }
            keys.insert("microphoneID")
        default:
            return nil
        }
        return Set(object.keys) == keys ? request : nil
    }

    func response(to request: Request) throws -> [String: Any] {
        let targets = try targets().filter(\.isConfigurablePromptTarget)
            .sorted { $0.displayName.localizedCaseInsensitiveCompare($1.displayName) == .orderedAscending }
        var settings = try store.load()
        var errorMessage: String?

        switch request.action {
        case "read":
            break
        case "set", "setAll":
            guard let rule = request.rule,
                  request.action == "setAll" || targets.contains(where: { $0.id == request.targetID }) else {
                throw CocoaError(.validationMissingMandatoryProperty)
            }
            do {
                settings = try store.update { draft in
                    for target in targets where request.action == "setAll" || target.id == request.targetID {
                        draft.setRecordingRule(rule, for: target.id)
                    }
                }
                NotificationCenter.default.post(name: .twoBrainRecMeetingDetectionSettingsDidChange, object: nil)
            } catch {
                settings = try store.load()
                errorMessage = GrafL10n.tr("webview.recSettings.saveFailed")
            }
        case "setMicrophone":
            guard let rawMicrophoneID = request.microphoneID,
                  rawMicrophoneID.utf8.count <= 512,
                  rawMicrophoneID == rawMicrophoneID.trimmingCharacters(in: .whitespacesAndNewlines) else {
                throw CocoaError(.validationMissingMandatoryProperty)
            }
            if !rawMicrophoneID.isEmpty {
                guard let currentSnapshot = microphoneSettingsProvider?(),
                      currentSnapshot.inputs.contains(where: { $0.id == rawMicrophoneID }) else {
                    throw CocoaError(.validationMissingMandatoryProperty)
                }
            }
            onSelectMicrophone?(rawMicrophoneID.isEmpty ? nil : rawMicrophoneID)
        case "openLocalCache":
            onOpenLocalCache?()
        default:
            throw CocoaError(.validationMissingMandatoryProperty)
        }

        var result: [String: Any] = [
            "version": 1,
            "targets": targets.map { ["id": $0.id, "name": $0.displayName, "rule": settings.recordingRule(for: $0.id).rawValue] }
        ]
        if let microphoneSnapshot = microphoneSettingsProvider?() {
            result["microphone"] = microphoneSnapshot.toDictionary()
        }
        if let localCacheSnapshot = localCacheSettingsProvider?() {
            result["localCache"] = localCacheSnapshot.toDictionary()
        }
        if let errorMessage { result["error"] = errorMessage }
        return result
    }

    func userContentController(
        _ userContentController: WKUserContentController,
        didReceive message: WKScriptMessage,
        replyHandler: @escaping RecordingSettingsReply
    ) {
        guard let webView, message.webView === webView,
              message.name == Self.handlerName,
              let request = Self.allowedRequest(
                message.body, sourceURL: message.frameInfo.documentRequestURL, currentURL: webView.url,
                isMainFrame: message.frameInfo.isMainFrame, isLoading: webView.isLoading,
                nonce: nonce, routePolicy: routePolicy
              ) else {
            replyHandler(nil, GrafL10n.tr("webview.recSettings.unavailableHere"))
            return
        }
        do {
            replyHandler(try response(to: request), nil)
        } catch {
            replyHandler(nil, GrafL10n.tr("webview.recSettings.loadFailed"))
        }
    }
}
