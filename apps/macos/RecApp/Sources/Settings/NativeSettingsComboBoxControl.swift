import AppKit
import SwiftUI

/// Поле ввода и обертка с шевроном: то, что человек видит в настройках.
extension NativeSettingsComboBox {
    final class Field: NSTextField {
        var onClick: ((NSTextView) -> Void)?
        override class var cellClass: AnyClass? {
            get { FieldCell.self }
            set { }
        }
        var popupCell: FieldCell? { cell as? FieldCell }
        weak var optionsList: NSView? {
            didSet {
                popupCell?.popupAttributes[.children] = optionsList.map { [$0] } ?? []
                popupCell?.popupAttributes[.expanded] = optionsList != nil
            }
        }
        override func becomeFirstResponder() -> Bool {
            let accepted = super.becomeFirstResponder()
            if accepted { superview?.needsDisplay = true }
            return accepted
        }
        override func mouseDown(with event: NSEvent) {
            super.mouseDown(with: event)
            if let editor = currentEditor() as? NSTextView { onClick?(editor) }
        }
    }

    // Only popup metadata is custom; NSTextFieldCell still owns editing, value, selection and focus.
    final class FieldCell: NSTextFieldCell {
        var popupAttributes: [NSAccessibility.Attribute: Any] = [
            .role: NSAccessibility.Role.comboBox.rawValue,
            .roleDescription: NSAccessibility.Role.comboBox.description(with: nil) ?? "",
            .children: [Any](), .expanded: false,
        ]
        override func accessibilityAttributeNames() -> [NSAccessibility.Attribute] {
            MainActor.assumeIsolated {
                let inherited = super.accessibilityAttributeNames()
                return inherited + popupAttributes.keys.filter { !inherited.contains($0) }
            }
        }
        override func accessibilityAttributeValue(_ attribute: NSAccessibility.Attribute) -> Any? {
            // NSCell descendants are main-thread-only; Any stays in this synchronous call.
            nonisolated(unsafe) var value: Any?
            MainActor.assumeIsolated {
                value = popupAttributes[attribute] ?? super.accessibilityAttributeValue(attribute)
            }
            return value
        }
    }

    final class Control: NSView {
        let field = Field()
        let arrow = NSButton(image: NSImage(systemSymbolName: "chevron.down", accessibilityDescription: nil)!, target: nil, action: nil)

        override init(frame: NSRect) {
            super.init(frame: frame)
            wantsLayer = true
            layer?.cornerRadius = 5
            layer?.borderWidth = 1
            field.isBezeled = false
            field.drawsBackground = false
            field.focusRingType = .none
            field.lineBreakMode = .byTruncatingTail
            field.setContentHuggingPriority(.defaultLow, for: .horizontal)
            arrow.isBordered = false
            arrow.refusesFirstResponder = true
            arrow.setAccessibilityLabel("Показать варианты")
            for view in [field, arrow] {
                view.translatesAutoresizingMaskIntoConstraints = false
                addSubview(view)
            }
            NSLayoutConstraint.activate([
                field.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 8),
                field.centerYAnchor.constraint(equalTo: centerYAnchor),
                field.trailingAnchor.constraint(equalTo: arrow.leadingAnchor, constant: -4),
                arrow.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -4),
                arrow.centerYAnchor.constraint(equalTo: centerYAnchor),
                arrow.widthAnchor.constraint(equalToConstant: 22),
                arrow.heightAnchor.constraint(equalToConstant: 24),
            ])
            updateColors()
        }
        required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }
        override func draw(_ dirtyRect: NSRect) {
            super.draw(dirtyRect)
            updateColors()
            if field.currentEditor() != nil, window?.isKeyWindow == true {
                NSGraphicsContext.saveGraphicsState()
                NSColor(DesktopDesignTokens.focusRing).setStroke()
                let contour = NSBezierPath(roundedRect: bounds.insetBy(dx: 1, dy: 1), xRadius: 4, yRadius: 4)
                contour.lineWidth = 2
                contour.stroke()
                NSGraphicsContext.restoreGraphicsState()
            }
        }
        override var intrinsicContentSize: NSSize { NSSize(width: 160, height: 32) }
        override func viewDidChangeEffectiveAppearance() { super.viewDidChangeEffectiveAppearance(); updateColors() }
        private func updateColors() {
            effectiveAppearance.performAsCurrentDrawingAppearance {
                layer?.backgroundColor = NSColor.controlBackgroundColor.cgColor
                let active = field.currentEditor() != nil && window?.isKeyWindow == true
                layer?.borderColor = (active ? NSColor(DesktopDesignTokens.focusRing) : .separatorColor).cgColor
            }
        }
    }
}
