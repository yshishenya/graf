import AppKit
import SwiftUI

/// One editable field; the query never becomes a stored setting without a choice.
struct NativeSettingsComboBox: NSViewRepresentable {
    struct Option: Equatable {
        let id: String
        let label: String
    }

    static func matchesSearch(_ text: String, query: String) -> Bool {
        func normalized(_ value: String) -> String {
            value.lowercased().precomposedStringWithCompatibilityMapping
                .replacingOccurrences(of: "−", with: "-").replacingOccurrences(of: "–", with: "-")
                .split(whereSeparator: \.isWhitespace).joined(separator: " ")
        }
        let query = normalized(query)
        return query.isEmpty || normalized(text).contains(query)
    }

    let title: String
    var options: [Option]
    var selectedID: String? = nil
    var placeholder = "Выберите или начните вводить"
    var filter: Binding<String>? = nil
    var onSelect: (String) -> Void = { _ in }
    @Environment(\.isEnabled) private var isEnabled

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeNSView(context: Context) -> Control {
        let control = Control()
        context.coordinator.update(self, control: control, enabled: isEnabled)
        return control
    }

    func updateNSView(_ control: Control, context: Context) {
        context.coordinator.update(self, control: control, enabled: isEnabled)
    }

    static func dismantleNSView(_ control: Control, coordinator: Coordinator) {
        coordinator.detach()
    }

    /// Geometry uses actual table row ends, including variable-height labels.
    static func popupFrame(anchor: NSRect, screen: NSRect, rowEnds: [CGFloat]) -> NSRect {
        let available = screen.insetBy(dx: 8, dy: 8)
        let below = min(available.height, max(0, anchor.minY - 4 - available.minY))
        let above = min(available.height, max(0, available.maxY - anchor.maxY - 4))
        let desired = (rowEnds.prefix(8).last ?? 32) + 2
        let opensAbove = below < desired && above > below
        let room = opensAbove ? above : below
        let fullHeight = rowEnds.prefix(8).last(where: { $0 + 2 <= room }).map { $0 + 2 }
        // Only a screen shorter than one row requires a partially visible row.
        let height = min(room, fullHeight ?? desired)
        let width = min(anchor.width, max(0, available.width))
        let y = opensAbove ? anchor.maxY + 4 : anchor.minY - 4 - height
        return NSRect(x: min(max(anchor.minX, available.minX), available.maxX - width),
                      y: min(max(y, available.minY), available.maxY - height),
                      width: width, height: height)
    }
}
