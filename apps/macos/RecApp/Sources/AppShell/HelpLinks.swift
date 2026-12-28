import Foundation
import TwoBrainRecShared

/// Страницы справки, которые уже есть на публичном сайте GRAF.
/// Адрес берется из настроек кабинета, чтобы стенд открывал справку своего сервера.
enum HelpDestination: String, CaseIterable {
    case help
    case oneSidedAudio

    var title: String {
        switch self {
        case .help: return GrafL10n.tr("help.main")
        case .oneSidedAudio: return GrafL10n.tr("help.oneSidedAudio")
        }
    }

    var path: String {
        switch self {
        case .help: return "/help"
        case .oneSidedAudio: return "/help/na-mac-slyshno-tolko-odnu-storonu"
        }
    }
}

enum HelpLinks {
    /// Только адрес страницы без параметров: ссылка справки не несет данных пользователя.
    static func url(for destination: HelpDestination, baseURL: URL) -> URL? {
        guard let scheme = baseURL.scheme?.lowercased(), scheme == "https" || scheme == "http",
              let host = baseURL.host, !host.isEmpty else { return nil }
        var components = URLComponents()
        components.scheme = scheme
        components.host = host
        components.port = baseURL.port
        components.path = destination.path
        return components.url
    }

    static func defaultBaseURL() -> URL? {
        DesktopCabinetConfiguration.configuredFromEnvironment()?.baseURL
            ?? URL(string: DesktopCabinetConfiguration.packagedDefaultBaseURL)
    }
}
