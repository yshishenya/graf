import AppKit
import SwiftUI

/// Связывает поле, панель вариантов и клавиатуру; сохраняет выбор только по явному действию.
extension NativeSettingsComboBox {
    @MainActor
    final class Coordinator: NSObject, NSTextFieldDelegate, NSTableViewDataSource, NSTableViewDelegate {
        private var owner: NativeSettingsComboBox
        private weak var control: Control?
        private var query = ""
        private var isEditing = false
        private var isOpen = false
        private var isCommitting = false
        private var isPresenting = false
        private var mouseMonitor: Any?
        private var observers: [NSObjectProtocol] = []
        private let panel = OptionsPanel(contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: true)
        let scroll = NSScrollView()
        private let surface = ControlBackground()
        private var contentWidth: CGFloat = 158
        private let table = OptionsTable()
        var rowRects: [NSRect] { (0..<table.numberOfRows).map { table.rect(ofRow: $0) } }
        var viewport: NSRect { scroll.contentView.bounds }
        private(set) var visibleOptions: [Option] = []
        private(set) var activeIndex: Int?

        init(_ owner: NativeSettingsComboBox) {
            self.owner = owner
            super.init()
            let column = NSTableColumn(identifier: NSUserInterfaceItemIdentifier("option"))
            table.addTableColumn(column)
            table.headerView = nil
            table.autoresizingMask = [.width]
            table.columnAutoresizingStyle = .uniformColumnAutoresizingStyle
            table.style = .plain
            table.intercellSpacing = .zero
            table.selectionHighlightStyle = .none
            table.backgroundColor = .clear
            table.dataSource = self
            table.delegate = self
            table.setAccessibilityElement(true)
            table.setAccessibilityRole(.list)
            scroll.hasVerticalScroller = true
            scroll.drawsBackground = false
            scroll.documentView = table
            scroll.borderType = .noBorder
            scroll.scrollerStyle = .overlay
            scroll.automaticallyAdjustsContentInsets = false
            scroll.contentInsets = NSEdgeInsetsZero
            scroll.autoresizingMask = [.width, .height]
            surface.addSubview(scroll)
            panel.contentView = surface
            panel.isOpaque = false
            panel.backgroundColor = .clear
            panel.hasShadow = true
            panel.hidesOnDeactivate = true
            panel.isReleasedWhenClosed = false
        }

        func update(_ owner: NativeSettingsComboBox, control: Control, enabled: Bool) {
            self.owner = owner
            self.control = control
            control.field.delegate = self
            control.field.onClick = { [weak self] editor in
                guard let self else { return }
                // AppKit places the caret during mouseDown; replace the saved label on typing.
                if !self.isEditing, self.owner.filter == nil, !editor.hasMarkedText(),
                   self.owner.options.contains(where: { $0.id == self.owner.selectedID && $0.label == editor.string }) {
                    editor.selectAll(nil)
                }
                self.scheduleOpen()
            }
            control.arrow.target = self
            control.arrow.action = #selector(toggleOptions(_:))
            control.field.isEnabled = enabled
            control.arrow.isEnabled = enabled
            control.field.placeholderString = owner.placeholder
            control.field.popupCell?.popupAttributes[.description] = owner.title
            control.field.popupCell?.popupAttributes[.help] = "Введите текст для фильтрации. Стрелки выбирают вариант, Return подтверждает, Escape отменяет."
            control.field.popupCell?.popupAttributes[.linkedUIElements] = [table]
            table.setAccessibilityLabel("Варианты: " + owner.title)
            if !enabled { close() }
            if !isEditing && !isOpen { restoreLabel() }
            refresh()
        }

        private func refresh() {
            let activeID = activeIndex.flatMap { visibleOptions.indices.contains($0) ? visibleOptions[$0].id : nil }
            visibleOptions = owner.options.filter { NativeSettingsComboBox.matchesSearch($0.label, query: query) || (owner.filter == nil && NativeSettingsComboBox.matchesSearch($0.id, query: query)) }
            activeIndex = activeID.flatMap { id in visibleOptions.firstIndex { $0.id == id } }
            layoutOptions()
            updateHighlight()
            if panel.isVisible && visibleOptions.isEmpty {
                NSAccessibility.post(element: table, notification: .announcementRequested, userInfo: [.announcement: emptyMessage, .priority: NSAccessibilityPriorityLevel.medium.rawValue])
            }
        }

        private var emptyMessage: String { owner.options.isEmpty ? "Список пока недоступен" : "Ничего не найдено" }

        private func scheduleOpen() {
            DispatchQueue.main.async { [weak self] in
                guard let self, self.control?.field.currentEditor() != nil else { return }
                self.open()
            }
        }

        func open() {
            guard let control, control.field.isEnabled else { return }
            if !isOpen && !isEditing {
                query = owner.filter?.wrappedValue ?? ""
                refresh()
                activeIndex = visibleOptions.firstIndex { $0.id == owner.selectedID }
                updateHighlight()
            }
            isOpen = true
            control.field.optionsList = table
            table.setAccessibilityParent(control.field.cell)
            NSAccessibility.post(element: control.field.cell as NSObject? ?? control.field, notification: .layoutChanged)
            updateHighlight()
            guard !panel.isVisible, let parent = control.window, parent.isVisible else { return }
            isPresenting = true
            layoutOptions()
            updateHighlight()
            parent.addChildWindow(panel, ordered: .above)
            panel.orderFront(nil)
            control.window?.makeKey()
            control.window?.makeFirstResponder(control.field)
            isPresenting = false
            // Outside clicks or scrolling cancel; keyboard input stays with the field.
            mouseMonitor = NSEvent.addLocalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown, .scrollWheel]) { [weak self] event in
                guard let self, let control = self.control else { return event }
                if event.window === self.panel { return event }
                if event.type != .scrollWheel && event.window === control.window && control.bounds.contains(control.convert(event.locationInWindow, from: nil)) { return event }
                self.close()
                return event
            }
            for name in [NSWindow.didMoveNotification, NSWindow.didResizeNotification,
                         NSWindow.willCloseNotification, NSWindow.didMiniaturizeNotification,
                         NSWindow.didResignKeyNotification] {
                observe(name, object: parent)
            }
            observe(NSApplication.didResignActiveNotification, object: nil)
        }

        @objc private func toggleOptions(_ sender: NSButton) {
            if panel.isVisible { close(); return }
            control?.window?.makeFirstResponder(control?.field)
            open()
        }

        func controlTextDidBeginEditing(_ notification: Notification) { control?.needsDisplay = true }

        func controlTextDidChange(_ notification: Notification) {
            guard let control, control.field.isEnabled, notification.object as? NSTextField === control.field else { return }
            isEditing = true
            query = control.field.stringValue
            owner.filter?.wrappedValue = query
            activeIndex = nil
            refresh()
            open()
        }

        func control(_ field: NSControl, textView: NSTextView, doCommandBy commandSelector: Selector) -> Bool {
            guard control?.field === field, !textView.hasMarkedText() else { return false }
            switch commandSelector {
            case #selector(NSResponder.moveDown(_:)), #selector(NSResponder.moveUp(_:)):
                open()
                guard !visibleOptions.isEmpty else { return true }
                let direction = commandSelector == #selector(NSResponder.moveDown(_:)) ? 1 : -1
                activeIndex = min(visibleOptions.count - 1, max(0, (activeIndex ?? (direction > 0 ? -1 : visibleOptions.count)) + direction))
                updateHighlight()
                if let activeIndex, let field = control?.field {
                    NSAccessibility.post(element: field.cell as NSObject? ?? field, notification: .announcementRequested, userInfo: [.announcement: visibleOptions[activeIndex].label, .priority: NSAccessibilityPriorityLevel.medium.rawValue])
                }
                return true
            case #selector(NSResponder.insertNewline(_:)):
                guard isOpen else { return false }
                choose(index: activeIndex ?? 0)
                return true
            case #selector(NSResponder.cancelOperation(_:)):
                close()
                return true
            case #selector(NSResponder.insertTab(_:)), #selector(NSResponder.insertBacktab(_:)):
                close()
                return false
            default: return false
            }
        }

        func controlTextDidEndEditing(_ notification: Notification) {
            control?.needsDisplay = true
            guard !isPresenting, !isCommitting, notification.object as? NSTextField === control?.field else { return }
            // Let an option's mouse/AX action finish before cancelling a blur.
            DispatchQueue.main.async { [weak self] in
                guard let self, self.control?.field.currentEditor() == nil else { return }
                self.close()
            }
        }

        private func updateHighlight() {
            for row in 0..<table.numberOfRows {
                (table.rowView(atRow: row, makeIfNecessary: false) as? OptionRow)?.active = row == activeIndex
            }
            if isOpen, let index = activeIndex, visibleOptions.indices.contains(index) {
                table.scrollRowToVisible(index)
                let active = table.view(atColumn: 0, row: index, makeIfNecessary: true)
                control?.field.popupCell?.popupAttributes[.sharedFocusElements] = active.map { [$0] } ?? []
            } else {
                control?.field.popupCell?.popupAttributes[.sharedFocusElements] = []
            }
        }

        private func observe(_ name: Notification.Name, object: Any?) {
            observers.append(NotificationCenter.default.addObserver(forName: name, object: object, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.close() }
            })
        }

        func layoutOptions() {
            let anchor = control.flatMap { view in view.window.map { $0.convertToScreen(view.convert(view.bounds, to: nil)) } }
                ?? NSRect(x: 0, y: 400, width: max(120, control?.bounds.width ?? 160), height: 32)
            let screen = control?.window?.screen?.visibleFrame ?? NSRect(x: -1000, y: -1000, width: 3000, height: 3000)
            contentWidth = max(1, min(anchor.width, screen.width - 16) - 2)
            table.frame.size.width = contentWidth
            table.tableColumns.first?.width = contentWidth
            table.reloadData()
            table.layoutSubtreeIfNeeded()
            let frame = NativeSettingsComboBox.popupFrame(anchor: anchor, screen: screen, rowEnds: rowRects.map(\.maxY))
            panel.setFrame(frame, display: false)
            scroll.frame = NSRect(origin: NSPoint(x: 1, y: 1), size: NSSize(width: contentWidth, height: max(0, frame.height - 2)))
            scroll.tile()
            // A new query must start at its first result, even after scrolling the old catalog.
            scroll.contentView.scroll(to: .zero)
            scroll.reflectScrolledClipView(scroll.contentView)
        }

        func choose(index: Int) {
            guard isOpen, let control, control.field.isEnabled,
                  (control.field.currentEditor() as? NSTextView)?.hasMarkedText() != true,
                  visibleOptions.indices.contains(index) else { return }
            let option = visibleOptions[index]
            guard owner.options.contains(where: { $0.id == option.id }) else { return }
            isCommitting = true
            isEditing = false
            query = ""
            control.field.stringValue = option.label
            if let filter = owner.filter { filter.wrappedValue = option.label }
            else if option.id != owner.selectedID {
                owner.selectedID = option.id
                owner.onSelect(option.id)
            }
            close()
            isCommitting = false
            control.window?.makeKey()
            control.window?.makeFirstResponder(control.field)
        }

        func close() {
            isOpen = false
            activeIndex = nil
            panel.parent?.removeChildWindow(panel)
            panel.orderOut(nil)
            stopObserving()
            control?.field.optionsList = nil
            table.setAccessibilityParent(nil)
            control?.field.popupCell?.popupAttributes[.sharedFocusElements] = []
            if let field = control?.field { NSAccessibility.post(element: field.cell as NSObject? ?? field, notification: .layoutChanged) }
            control?.needsDisplay = true
            if !isCommitting { restoreLabel() }
        }

        private func restoreLabel() {
            isEditing = false
            query = owner.filter?.wrappedValue ?? ""
            activeIndex = nil
            control?.field.stringValue = owner.filter?.wrappedValue ?? owner.options.first(where: { $0.id == owner.selectedID })?.label ?? ""
        }

        private func stopObserving() {
            if let mouseMonitor { NSEvent.removeMonitor(mouseMonitor); self.mouseMonitor = nil }
            observers.forEach(NotificationCenter.default.removeObserver)
            observers.removeAll()
        }

        func detach() {
            close()
            control?.field.onClick = nil
            control?.field.delegate = nil
            control = nil
        }

        func numberOfRows(in tableView: NSTableView) -> Int { max(1, visibleOptions.count) }
        func tableView(_ tableView: NSTableView, shouldSelectRow row: Int) -> Bool { visibleOptions.indices.contains(row) }
        func tableView(_ tableView: NSTableView, heightOfRow row: Int) -> CGFloat { rowHeight(row, width: contentWidth) }
        private func rowHeight(_ row: Int, width: CGFloat) -> CGFloat {
            let label = visibleOptions.indices.contains(row) ? visibleOptions[row].label : emptyMessage
            return max(32, ceil((label as NSString).boundingRect(with: NSSize(width: max(1, width - (owner.filter == nil ? 44 : 20)), height: .greatestFiniteMagnitude), options: [.usesLineFragmentOrigin], attributes: [.font: NSFont.systemFont(ofSize: 13)]).height) + 12)
        }
        func tableView(_ tableView: NSTableView, rowViewForRow row: Int) -> NSTableRowView? {
            let view = OptionRow()
            view.active = row == activeIndex
            view.savedSelection = isSaved(row)
            return view
        }

        private func isSaved(_ row: Int) -> Bool {
            owner.filter == nil && visibleOptions.indices.contains(row) && visibleOptions[row].id == owner.selectedID
        }

        func tableView(_ tableView: NSTableView, viewFor tableColumn: NSTableColumn?, row: Int) -> NSView? {
            let label = NSTextField(wrappingLabelWithString: visibleOptions.indices.contains(row) ? visibleOptions[row].label : emptyMessage)
            label.font = .systemFont(ofSize: 13)
            label.textColor = visibleOptions.isEmpty ? .secondaryLabelColor : .labelColor
            let cell = OptionCell()
            cell.savedSelection = isSaved(row)
            let check = NSTextField(labelWithString: isSaved(row) ? "✓" : "")
            check.font = .systemFont(ofSize: 13)
            check.setAccessibilityElement(false)
            check.translatesAutoresizingMaskIntoConstraints = false
            cell.addSubview(check)
            cell.setAccessibilityElement(true)
            cell.setAccessibilityParent(table)
            cell.setAccessibilityLabel(label.stringValue)
            if visibleOptions.indices.contains(row) {
                let id = visibleOptions[row].id
                cell.setAccessibilityRole(.button)
                cell.onChoose = { [weak self] in
                    guard let self, let index = self.visibleOptions.firstIndex(where: { $0.id == id }) else { return }
                    self.choose(index: index)
                }
            } else {
                cell.setAccessibilityRole(.staticText)
            }
            label.setAccessibilityElement(false)
            label.translatesAutoresizingMaskIntoConstraints = false
            cell.addSubview(label)
            NSLayoutConstraint.activate([
                check.leadingAnchor.constraint(equalTo: cell.leadingAnchor, constant: 10),
                check.widthAnchor.constraint(equalToConstant: 14),
                check.centerYAnchor.constraint(equalTo: cell.centerYAnchor),
                label.leadingAnchor.constraint(equalTo: cell.leadingAnchor, constant: owner.filter == nil ? 34 : 10),
                label.trailingAnchor.constraint(equalTo: cell.trailingAnchor, constant: -10),
                label.centerYAnchor.constraint(equalTo: cell.centerYAnchor),
            ])
            return cell
        }
    }
}
