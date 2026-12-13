import AppKit

/// Части выпадающего списка: подложка, строки, панель и таблица вариантов.
extension NativeSettingsComboBox {
    final class ControlBackground: NSView {
        override init(frame: NSRect) {
            super.init(frame: frame)
            wantsLayer = true
            layer?.cornerRadius = 6
            layer?.borderWidth = 1
            layer?.masksToBounds = true
            updateColors()
        }
        required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }
        override func viewDidChangeEffectiveAppearance() { super.viewDidChangeEffectiveAppearance(); updateColors() }
        private func updateColors() {
            effectiveAppearance.performAsCurrentDrawingAppearance {
                layer?.backgroundColor = NSColor.controlBackgroundColor.cgColor
                layer?.borderColor = NSColor.separatorColor.cgColor
            }
        }
    }

    final class OptionCell: NSButton {
        override init(frame: NSRect) {
            super.init(frame: frame)
            title = ""
            isBordered = false
            setButtonType(.momentaryChange)
            refusesFirstResponder = true
            focusRingType = .none
            target = self
            action = #selector(choose)
        }
        required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }
        // Labels must not request keyboard focus from the non-key popup panel.
        override func hitTest(_ point: NSPoint) -> NSView? { super.hitTest(point) == nil ? nil : self }
        override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
        override var needsPanelToBecomeKey: Bool { false }
        @objc private func choose() { onChoose?() }
        var onChoose: (() -> Void)?
        var savedSelection = false
        override func isAccessibilitySelected() -> Bool { savedSelection }
        override func accessibilityPerformPress() -> Bool {
            guard let onChoose else { return false }
            onChoose()
            return true
        }
    }

    final class OptionRow: NSTableRowView {
        var active = false { didSet { needsDisplay = true } }
        var savedSelection = false
        override func isAccessibilitySelected() -> Bool { savedSelection }
        override func drawBackground(in dirtyRect: NSRect) {
            if active {
                NSColor.unemphasizedSelectedContentBackgroundColor.setFill()
                bounds.fill()
            }
        }
    }

    final class OptionsPanel: NSPanel {
        override var canBecomeKey: Bool { false }
        override var canBecomeMain: Bool { false }
    }

    final class OptionsTable: NSTableView {
        override func accessibilityChildren() -> [Any]? {
            (0..<numberOfRows).compactMap { view(atColumn: 0, row: $0, makeIfNecessary: true) }
        }
        // Arrow/Return handling belongs to the one text field, not the popup.
        override var acceptsFirstResponder: Bool { false }
    }
}
