import SwiftUI
import TwoBrainRecShared

@MainActor
struct AppContentRoot: View {
    @ObservedObject private var workspaceZoomStore: WorkspaceZoomStore
    @ObservedObject private var appUpdateController: AppUpdateController
    @ObservedObject private var localeObserver = GrafLocaleObserver.shared

    init(
        workspaceZoomStore: WorkspaceZoomStore,
        appUpdateController: AppUpdateController
    ) {
        self.workspaceZoomStore = workspaceZoomStore
        self.appUpdateController = appUpdateController
    }

    var body: some View {
        let _ = localeObserver.locale
        ContentView(
            appUpdateController: appUpdateController,
            workspaceZoom: workspaceZoomStore.preference
        )
    }
}
