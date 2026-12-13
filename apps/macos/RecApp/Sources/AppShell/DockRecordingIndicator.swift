import Foundation

/// Признак записи на значке в Dock: виден, даже когда окно закрыто, а значок
/// в строке меню скрыт. Сама запись и ее управление от значка не зависят.
enum DockRecordingIndicator {
    static let badge = "Запись"

    static func badgeLabel(for state: GrafTrayRecordingState) -> String? {
        switch state {
        case .recording, .paused, .degraded:
            return badge
        case .idle, .starting, .failed, .stopping:
            return nil
        }
    }
}
