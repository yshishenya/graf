import AppKit
import TwoBrainRecShared

@MainActor
enum AppMenuBuilder {
    static func install(on app: NSApplication, zoomTarget: AnyObject) {
        let menu = makeMenu(zoomTarget: zoomTarget)
        app.mainMenu = menu
        app.windowsMenu = menu.items.first { $0.submenu?.title == "Окно" }?.submenu
        app.helpMenu = menu.items.first { $0.submenu?.title == helpMenuTitle }?.submenu
    }

    static let helpMenuTitle = "Справка"

    /// Меню значка в Dock: те же действия, что в меню «Запись». Состояние пунктов
    /// берется из `RecordingMenuState`, поэтому остановка доступна, только пока идет запись.
    static func makeDockMenu(target: AnyObject, state: RecordingMenuState) -> NSMenu {
        let menu = NSMenu(title: "GRAF")
        menu.autoenablesItems = false
        let start = menu.addItem(
            withTitle: RecordingMenuState.startTitle,
            action: #selector(AppLifecycleDelegate.startRecordingFromMenu(_:)),
            keyEquivalent: ""
        )
        start.target = target
        start.isEnabled = state.canStart
        let stop = menu.addItem(
            withTitle: RecordingMenuState.stopTitle,
            action: #selector(AppLifecycleDelegate.stopRecordingFromMenu(_:)),
            keyEquivalent: ""
        )
        stop.target = target
        stop.isEnabled = state.canStop
        let microphone = menu.addItem(
            withTitle: state.microphoneTitle,
            action: #selector(AppLifecycleDelegate.toggleMicrophoneFromMenu(_:)),
            keyEquivalent: ""
        )
        microphone.target = target
        microphone.isEnabled = state.canToggleMicrophone
        return menu
    }

    static func makeMenu(zoomTarget: AnyObject) -> NSMenu {
        let displayName = GrafAppChannel.current.displayName
        let mainMenu = NSMenu()

        let appMenuItem = NSMenuItem()
        mainMenu.addItem(appMenuItem)
        let appMenu = NSMenu(title: displayName)
        appMenuItem.submenu = appMenu

        appMenu.addItem(
            withTitle: "О \(displayName)",
            action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)),
            keyEquivalent: ""
        )
        addItem(
            to: appMenu,
            title: "Проверить обновления…",
            action: #selector(AppLifecycleDelegate.checkForUpdates(_:)),
            target: zoomTarget
        )
        appMenu.addItem(.separator())
        addItem(
            to: appMenu,
            title: "Настройки…",
            action: #selector(AppLifecycleDelegate.openSettings(_:)),
            target: zoomTarget,
            keyEquivalent: ","
        )
        addItem(
            to: appMenu,
            title: "Настройка и проверка звука…",
            action: #selector(AppLifecycleDelegate.openOnboardingWizard(_:)),
            target: zoomTarget
        )
        let previewItem = appMenu.addItem(
            withTitle: "Предпросмотр всей настройки…",
            action: #selector(AppLifecycleDelegate.openOnboardingPreview(_:)),
            keyEquivalent: ""
        )
        previewItem.target = zoomTarget
        previewItem.isAlternate = true
        previewItem.keyEquivalentModifierMask = [.option]
        addItem(
            to: appMenu,
            title: "Перейти к уведомлению",
            action: #selector(AppLifecycleDelegate.focusNotification(_:)),
            target: zoomTarget,
            keyEquivalent: "n",
            modifiers: [.command, .option]
        )
        appMenu.addItem(.separator())
        addItem(
            to: appMenu,
            title: "Скрыть \(displayName)",
            action: #selector(NSApplication.hide(_:)),
            keyEquivalent: "h"
        )
        addItem(
            to: appMenu,
            title: "Скрыть остальные",
            action: #selector(NSApplication.hideOtherApplications(_:)),
            keyEquivalent: "h",
            modifiers: [.command, .option]
        )
        addItem(
            to: appMenu,
            title: "Показать все",
            action: #selector(NSApplication.unhideAllApplications(_:))
        )
        appMenu.addItem(.separator())
        addItem(
            to: appMenu,
            title: "Закрыть \(displayName)",
            action: #selector(NSApplication.terminate(_:)),
            keyEquivalent: "q"
        )

        let recordingMenuItem = NSMenuItem()
        mainMenu.addItem(recordingMenuItem)
        let recordingMenu = NSMenu(title: "Запись")
        recordingMenuItem.submenu = recordingMenu
        addItem(
            to: recordingMenu,
            title: RecordingMenuState.startTitle,
            action: #selector(AppLifecycleDelegate.startRecordingFromMenu(_:)),
            target: zoomTarget,
            keyEquivalent: "r",
            modifiers: [.command, .shift]
        )
        addItem(
            to: recordingMenu,
            title: RecordingMenuState.stopTitle,
            action: #selector(AppLifecycleDelegate.stopRecordingFromMenu(_:)),
            target: zoomTarget,
            keyEquivalent: "s",
            modifiers: [.command, .shift]
        )
        recordingMenu.addItem(.separator())
        addItem(
            to: recordingMenu,
            title: RecordingMenuState.muteTitle,
            action: #selector(AppLifecycleDelegate.toggleMicrophoneFromMenu(_:)),
            target: zoomTarget
        )

        let editMenuItem = NSMenuItem()
        mainMenu.addItem(editMenuItem)
        let editMenu = NSMenu(title: "Правка")
        editMenuItem.submenu = editMenu
        editMenu.addItem(withTitle: "Отменить", action: NSSelectorFromString("undo:"), keyEquivalent: "z")
        addItem(
            to: editMenu,
            title: "Повторить",
            action: NSSelectorFromString("redo:"),
            keyEquivalent: "z",
            modifiers: [.command, .shift]
        )
        editMenu.addItem(.separator())
        editMenu.addItem(withTitle: "Вырезать", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "Копировать", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "Вставить", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        addItem(
            to: editMenu,
            title: "Вставить и согласовать стиль",
            action: #selector(NSTextView.pasteAsPlainText(_:)),
            keyEquivalent: "v",
            modifiers: [.command, .option, .shift]
        )
        editMenu.addItem(withTitle: "Удалить", action: #selector(NSText.delete(_:)), keyEquivalent: "")
        editMenu.addItem(.separator())
        editMenu.addItem(withTitle: "Выбрать все", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")

        let viewMenuItem = NSMenuItem()
        mainMenu.addItem(viewMenuItem)
        let viewMenu = NSMenu(title: "Вид")
        viewMenuItem.submenu = viewMenu
        for item in WorkspaceZoomMenu.items {
            addItem(
                to: viewMenu,
                title: item.title,
                action: selector(for: item.command),
                target: zoomTarget,
                keyEquivalent: item.keyEquivalent
            )
        }

        let windowMenuItem = NSMenuItem()
        mainMenu.addItem(windowMenuItem)
        let windowMenu = NSMenu(title: "Окно")
        windowMenuItem.submenu = windowMenu
        // Закрывает только окно: запись и приложение продолжают работать.
        windowMenu.addItem(
            withTitle: "Закрыть",
            action: #selector(NSWindow.performClose(_:)),
            keyEquivalent: "w"
        )
        windowMenu.addItem(
            withTitle: "Свернуть",
            action: #selector(NSWindow.miniaturize(_:)),
            keyEquivalent: "m"
        )
        windowMenu.addItem(
            withTitle: "Масштаб",
            action: #selector(NSWindow.zoom(_:)),
            keyEquivalent: ""
        )

        // Справка ведет только на страницы, которые уже есть на сайте GRAF.
        let helpMenuItem = NSMenuItem()
        mainMenu.addItem(helpMenuItem)
        let helpMenu = NSMenu(title: helpMenuTitle)
        helpMenuItem.submenu = helpMenu
        addItem(
            to: helpMenu,
            title: HelpDestination.help.title,
            action: #selector(AppLifecycleDelegate.openHelp(_:)),
            target: zoomTarget
        )
        addItem(
            to: helpMenu,
            title: HelpDestination.oneSidedAudio.title,
            action: #selector(AppLifecycleDelegate.openOneSidedAudioHelp(_:)),
            target: zoomTarget
        )

        return mainMenu
    }

    private static func addItem(
        to menu: NSMenu,
        title: String,
        action: Selector?,
        target: AnyObject? = nil,
        keyEquivalent: String = "",
        modifiers: NSEvent.ModifierFlags = [.command]
    ) {
        let item = menu.addItem(withTitle: title, action: action, keyEquivalent: keyEquivalent)
        item.target = target
        if !keyEquivalent.isEmpty {
            item.keyEquivalentModifierMask = modifiers
        }
    }

    private static func selector(for command: WorkspaceZoomCommand) -> Selector {
        switch command {
        case .increase:
            return #selector(AppLifecycleDelegate.increaseWorkspaceZoom(_:))
        case .decrease:
            return #selector(AppLifecycleDelegate.decreaseWorkspaceZoom(_:))
        case .reset:
            return #selector(AppLifecycleDelegate.resetWorkspaceZoom(_:))
        }
    }
}
