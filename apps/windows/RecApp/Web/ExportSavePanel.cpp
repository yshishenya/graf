#include "ExportSavePanel.h"

#ifdef _WIN32
#include "ExportSaveCommit.h"
#include "../Support/AppStrings.h"

#include <knownfolders.h>
#include <shlobj.h>
#include <shobjidl.h>
#include <winrt/base.h>

#include <algorithm>
#include <filesystem>
#include <memory>
#include <utility>

namespace graf::windows {
namespace {

constexpr wchar_t kHostClass[] = L"GrafExportSaveDialogHost";
constexpr UINT kShowDialogMsg = WM_APP + 1;

std::wstring itemPath(IShellItem* item) {
    PWSTR raw = nullptr;
    const auto result = item ? item->GetDisplayName(SIGDN_FILESYSPATH, &raw) : E_POINTER;
    const std::unique_ptr<wchar_t, decltype(&CoTaskMemFree)> path(raw, CoTaskMemFree);
    return SUCCEEDED(result) && path ? path.get() : L"";
}

bool localAddress(std::wstring_view path) {
    if (path.size() < 3 || path.size() >= MAX_PATH || path[1] != L':' || path[2] != L'\\' ||
        !((path[0] >= L'A' && path[0] <= L'Z') || (path[0] >= L'a' && path[0] <= L'z')) ||
        path.find(L':', 2) != path.npos) {
        return false;
    }
    return GetDriveTypeW(std::wstring(path.substr(0, 3)).c_str()) == DRIVE_FIXED;
}

std::wstring sanitizeSuggestedName(std::wstring_view raw) {
    std::wstring clean;
    clean.reserve(raw.size());
    for (wchar_t ch : raw) {
        if (ch < 32 || ch == L'<' || ch == L'>' || ch == L':' || ch == L'"' ||
            ch == L'/' || ch == L'\\' || ch == L'|' || ch == L'?' || ch == L'*') {
            continue;
        }
        clean.push_back(ch);
    }
    while (!clean.empty() && (clean.front() == L' ' || clean.front() == L'.')) clean.erase(clean.begin());
    while (!clean.empty() && (clean.back() == L' ' || clean.back() == L'.')) clean.pop_back();
    if (!validExportFilename(clean)) return L"export";
    return clean;
}

winrt::com_ptr<IShellItem> resolveInitialFolder(const std::filesystem::path& preferred) {
    winrt::com_ptr<IShellItem> item;
    if (!preferred.empty()) {
        if (SUCCEEDED(SHCreateItemFromParsingName(preferred.c_str(), nullptr, IID_PPV_ARGS(item.put()))) && item) {
            return item;
        }
        item = nullptr;
    }
    (void)SHGetKnownFolderItem(FOLDERID_Downloads, KF_FLAG_DONT_VERIFY, nullptr, IID_PPV_ARGS(item.put()));
    return item;
}

} // namespace

struct ExportSavePanel::State : std::enable_shared_from_this<State> {
    HWND owner{};
    HWND hostWindow{};
    HWND dialogWindow{};
    std::wstring suggestedName;
    std::filesystem::path lastFolder;
    std::wstring retryMessage;
    Result result;
    std::shared_ptr<ExportSaveWorker> saveWorker;
    bool retrying = false;
    bool showing = false;
    bool waitingResult = false;
    bool revoked = false;
    bool closing = false;

    [[nodiscard]] bool active() const noexcept { return !closing && !revoked; }

    void invokeResult(std::optional<std::wstring> path, bool fromUser) {
        if (closing) return;
        if (auto callback = result) callback(std::move(path), fromUser);
    }

    struct DialogEvents : winrt::implements<DialogEvents, IFileDialogEvents, winrt::non_agile> {
        std::weak_ptr<State> weakState;

        explicit DialogEvents(std::weak_ptr<State> state) : weakState(std::move(state)) {}

        void captureDialogHandle(IFileDialog* pfd) noexcept {
            const auto locked = weakState.lock();
            if (!locked || !pfd) return;
            winrt::com_ptr<IOleWindow> oleWindow;
            HWND handle = nullptr;
            if (SUCCEEDED(pfd->QueryInterface(IID_PPV_ARGS(oleWindow.put()))) && oleWindow &&
                SUCCEEDED(oleWindow->GetWindow(&handle)) && handle) {
                locked->dialogWindow = handle;
                if (!locked->active()) PostMessageW(handle, WM_CLOSE, 0, 0);
            }
        }

        HRESULT STDMETHODCALLTYPE OnFileOk(IFileDialog* pfd) noexcept override {
            captureDialogHandle(pfd);
            const auto locked = weakState.lock();
            if (!locked || !locked->active() || !pfd) return E_ABORT;
            winrt::com_ptr<IShellItem> item;
            if (FAILED(pfd->GetResult(item.put())) || !item) return S_FALSE;
            const auto pathText = itemPath(item.get());
            const std::filesystem::path path(pathText);
            const auto name = path.filename().native();
            if (pathText.empty() || !localAddress(pathText) || !validExportFilename(name)) {
                const HWND parent = locked->dialogWindow ? locked->dialogWindow : locked->owner;
                MessageBoxW(parent,
                    std::wstring(AppStrings::Text(StringId::ExportSaveInvalidPath)).c_str(),
                    std::wstring(AppStrings::Text(StringId::ExportSaveMessageTitle)).c_str(),
                    MB_OK | MB_ICONWARNING);
                return S_FALSE;
            }
            if (GetFileAttributesW(pathText.c_str()) != INVALID_FILE_ATTRIBUTES) {
                const HWND parent = locked->dialogWindow ? locked->dialogWindow : locked->owner;
                MessageBoxW(parent,
                    std::wstring(AppStrings::Text(StringId::ExportSaveFileExists)).c_str(),
                    std::wstring(AppStrings::Text(StringId::ExportSaveMessageTitle)).c_str(),
                    MB_OK | MB_ICONWARNING);
                return S_FALSE;
            }
            return S_OK;
        }

        HRESULT STDMETHODCALLTYPE OnFolderChanging(IFileDialog* pfd, IShellItem*) noexcept override {
            captureDialogHandle(pfd);
            return S_OK;
        }
        HRESULT STDMETHODCALLTYPE OnFolderChange(IFileDialog* pfd) noexcept override {
            captureDialogHandle(pfd);
            return S_OK;
        }
        HRESULT STDMETHODCALLTYPE OnSelectionChange(IFileDialog* pfd) noexcept override {
            captureDialogHandle(pfd);
            return S_OK;
        }
        HRESULT STDMETHODCALLTYPE OnShareViolation(IFileDialog*, IShellItem*,
            FDE_SHAREVIOLATION_RESPONSE* response) noexcept override {
            if (response) *response = FDESVR_DEFAULT;
            return S_OK;
        }
        HRESULT STDMETHODCALLTYPE OnTypeChange(IFileDialog*) noexcept override { return S_OK; }
        HRESULT STDMETHODCALLTYPE OnOverwrite(IFileDialog*, IShellItem*,
            FDE_OVERWRITE_RESPONSE* response) noexcept override {
            if (response) *response = FDEOR_DEFAULT;
            return S_OK;
        }
    };

    static LRESULT CALLBACK hostProc(HWND window, UINT message, WPARAM wParam, LPARAM lParam) noexcept {
        if (message == WM_NCCREATE) {
            const auto* created = reinterpret_cast<const CREATESTRUCTW*>(lParam);
            SetWindowLongPtrW(window, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(created->lpCreateParams));
            return TRUE;
        }
        auto* weak = reinterpret_cast<std::weak_ptr<State>*>(GetWindowLongPtrW(window, GWLP_USERDATA));
        if (message == WM_NCDESTROY) {
            SetWindowLongPtrW(window, GWLP_USERDATA, 0);
            delete weak;
            return 0;
        }
        if (message == kShowDialogMsg && weak) {
            if (const auto locked = weak->lock()) locked->runDialog();
            return 0;
        }
        return DefWindowProcW(window, message, wParam, lParam);
    }

    bool startHostWindow() {
        HINSTANCE instance = GetModuleHandleW(nullptr);
        WNDCLASSEXW cls{};
        cls.cbSize = sizeof(cls);
        cls.lpfnWndProc = hostProc;
        cls.hInstance = instance;
        cls.lpszClassName = kHostClass;
        (void)RegisterClassExW(&cls);

        auto* weak = new std::weak_ptr<State>(shared_from_this());
        hostWindow = CreateWindowExW(0, kHostClass, L"", 0, 0, 0, 0, 0, HWND_MESSAGE, nullptr, instance, weak);
        if (!hostWindow) {
            delete weak;
            return false;
        }
        if (!PostMessageW(hostWindow, kShowDialogMsg, 0, 0)) {
            DestroyWindow(std::exchange(hostWindow, nullptr));
            return false;
        }
        return true;
    }

    void runDialog() {
        if (showing || !active()) {
            if (!closing && !showing) invokeResult(std::nullopt, false);
            return;
        }
        if (!retrying && (GetForegroundWindow() != owner || !IsWindowVisible(owner))) {
            invokeResult(std::nullopt, false);
            return;
        }
        showing = true;
        if (retrying && !retryMessage.empty()) {
            const auto text = std::exchange(retryMessage, L"");
            MessageBoxW(owner, text.c_str(),
                std::wstring(AppStrings::Text(StringId::ExportSaveMessageTitle)).c_str(),
                MB_OK | MB_ICONWARNING);
            if (!active()) {
                showing = false;
                if (!closing) invokeResult(std::nullopt, false);
                return;
            }
        }
        retrying = false;

        std::optional<std::wstring> selectedPath;
        bool cancelledByUser = false;

        winrt::com_ptr<IFileSaveDialog> dialog;
        if (SUCCEEDED(CoCreateInstance(CLSID_FileSaveDialog, nullptr, CLSCTX_INPROC_SERVER, IID_PPV_ARGS(dialog.put()))) && dialog) {
            DWORD options = 0;
            if (SUCCEEDED(dialog->GetOptions(&options))) {
                (void)dialog->SetOptions((options & ~static_cast<DWORD>(FOS_OVERWRITEPROMPT)) |
                    FOS_FORCEFILESYSTEM | FOS_PATHMUSTEXIST | FOS_NOCHANGEDIR | FOS_NOREADONLYRETURN);
            }
            (void)dialog->SetTitle(std::wstring(AppStrings::Text(StringId::ExportSaveDialogTitle)).c_str());
            (void)dialog->SetFileName(suggestedName.c_str());
            const auto extPos = suggestedName.rfind(L'.');
            if (extPos != std::wstring::npos && extPos + 1 < suggestedName.size()) {
                (void)dialog->SetDefaultExtension(suggestedName.substr(extPos + 1).c_str());
            }
            if (const auto folder = resolveInitialFolder(lastFolder)) {
                (void)dialog->SetFolder(folder.get());
            }
            auto events = winrt::make_self<DialogEvents>(shared_from_this());
            DWORD cookie = 0;
            const bool advised = SUCCEEDED(dialog->Advise(events.get(), &cookie));
            const HRESULT hr = dialog->Show(owner);
            dialogWindow = nullptr;
            if (advised) (void)dialog->Unadvise(cookie);

            if (hr == HRESULT_FROM_WIN32(ERROR_CANCELLED)) {
                cancelledByUser = true;
            } else if (SUCCEEDED(hr) && active()) {
                winrt::com_ptr<IShellItem> item;
                if (SUCCEEDED(dialog->GetResult(item.put())) && item) {
                    const auto picked = itemPath(item.get());
                    if (!picked.empty() && localAddress(picked) &&
                        validExportFilename(std::filesystem::path(picked).filename().native())) {
                        selectedPath = picked;
                        lastFolder = std::filesystem::path(picked).parent_path();
                        suggestedName = std::filesystem::path(picked).filename().wstring();
                    }
                }
            }
        }

        showing = false;
        if (!active()) {
            if (!closing) invokeResult(std::nullopt, false);
            return;
        }
        if (selectedPath) {
            waitingResult = true;
            invokeResult(std::move(selectedPath), false);
            return;
        }
        invokeResult(std::nullopt, cancelledByUser);
    }

    void revoke() noexcept {
        revoked = true;
        if (saveWorker) saveWorker->revoke();
        if (const auto dialog = dialogWindow) PostMessageW(dialog, WM_CLOSE, 0, 0);
    }

    bool retryAfter(ExportSaveResult outcome) noexcept {
        if (!active() || !hostWindow || showing || !waitingResult || !retryableExportSave(outcome)) {
            return false;
        }
        waitingResult = false;
        retrying = true;
        retryMessage = std::wstring(AppStrings::Text(outcome == ExportSaveResult::nameConflict
            ? StringId::ExportSaveConflictRetry
            : StringId::ExportSaveFolderUnavailable));
        return PostMessageW(hostWindow, kShowDialogMsg, 0, 0) != FALSE;
    }

    void close() noexcept {
        revoke();
        closing = true;
        result = {};
        if (const auto wnd = std::exchange(hostWindow, nullptr)) {
            DestroyWindow(wnd);
        }
    }
};

ExportSavePanel::ExportSavePanel(std::shared_ptr<State> state) : state_(std::move(state)) {}
ExportSavePanel::~ExportSavePanel() { close(); }

std::unique_ptr<ExportSavePanel> ExportSavePanel::open(HWND owner, const std::wstring& suggestedName, Result result) {
    if (!owner || !IsWindow(owner) || GetForegroundWindow() != owner ||
        GetWindowThreadProcessId(owner, nullptr) != GetCurrentThreadId()) {
        return {};
    }
    auto state = std::make_shared<State>();
    state->owner = owner;
    state->suggestedName = sanitizeSuggestedName(suggestedName);
    state->result = std::move(result);
    if (!state->startHostWindow()) return {};
    return std::unique_ptr<ExportSavePanel>(new ExportSavePanel(std::move(state)));
}

void ExportSavePanel::revoke() noexcept { state_->revoke(); }
void ExportSavePanel::close() noexcept { state_->close(); }
void ExportSavePanel::watch(const std::shared_ptr<ExportSaveWorker>& worker) noexcept {
    if (!worker) return;
    if (state_->revoked || state_->closing) worker->revoke();
    else state_->saveWorker = worker;
}
bool ExportSavePanel::retryAfter(ExportSaveResult result) noexcept {
    const auto state = state_;
    return state->retryAfter(result);
}
bool ExportSavePanel::acceptsResult() const noexcept {
    return state_->active();
}

} // namespace graf::windows
#endif
