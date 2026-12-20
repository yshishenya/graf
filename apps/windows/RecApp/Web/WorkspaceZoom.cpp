#include "WorkspaceZoom.h"

#include "../Storage/AtomicFileStore.h"

#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <fstream>
#include <system_error>

#ifdef _WIN32
#include <windows.h>
#include <combaseapi.h>
#include <knownfolders.h>
#include <shlobj.h>
#endif

namespace graf::windows {
namespace {

constexpr std::size_t kMaxZoomFileBytes = 256;

} // namespace

double WorkspaceZoomPreference::normalized(double rawValue) noexcept {
    if (!std::isfinite(rawValue)) return defaultValue;
    const double stepped = std::round(rawValue / step) * step;
    const double clamped = std::clamp(stepped, minimumValue, maximumValue);
    return std::round(clamped * 10.0) / 10.0;
}

WorkspaceZoomPreference WorkspaceZoomPreference::applying(WorkspaceZoomCommand command) const noexcept {
    switch (command) {
    case WorkspaceZoomCommand::increase:
        return WorkspaceZoomPreference(value + step);
    case WorkspaceZoomCommand::decrease:
        return WorkspaceZoomPreference(value - step);
    case WorkspaceZoomCommand::reset:
        return WorkspaceZoomPreference();
    }
    return WorkspaceZoomPreference();
}

int WorkspaceZoomPreference::percentage() const noexcept {
    return static_cast<int>(std::lround(value * 100.0));
}

std::string WorkspaceZoomPreference::cssZoomValue() const {
    const int tenths = static_cast<int>(std::lround(value * 10.0));
    if (tenths == 10) return "";
    return std::to_string(tenths / 10) + "." + std::to_string(tenths % 10);
}

std::filesystem::path WorkspaceZoomStore::defaultStoragePath() {
#ifdef _WIN32
    PWSTR raw = nullptr;
    if (FAILED(SHGetKnownFolderPath(FOLDERID_LocalAppData, KF_FLAG_DEFAULT, nullptr, &raw)) || raw == nullptr) {
        return {};
    }
    std::filesystem::path root(raw);
    CoTaskMemFree(raw);
    return root / L"GRAF" / L"workspace-zoom.txt";
#else
    return {};
#endif
}

WorkspaceZoomStore::WorkspaceZoomStore(std::filesystem::path storagePath)
    : storagePath_(std::move(storagePath)), preference_(load(storagePath_)) {}

void WorkspaceZoomStore::apply(WorkspaceZoomCommand command) {
    set(preference_.applying(command));
}

void WorkspaceZoomStore::set(WorkspaceZoomPreference preference) {
    preference_ = preference;
    persist();
}

WorkspaceZoomPreference WorkspaceZoomStore::load(const std::filesystem::path& path) {
    if (path.empty()) return {};
    std::error_code ec;
    const auto status = std::filesystem::symlink_status(path, ec);
    if (ec || std::filesystem::is_symlink(status) || !std::filesystem::is_regular_file(status)) {
        return {};
    }
    const auto size = std::filesystem::file_size(path, ec);
    if (ec || size == 0 || size > kMaxZoomFileBytes) return {};

    std::ifstream input(path, std::ios::binary);
    if (!input.is_open()) return {};
    std::string raw(static_cast<std::size_t>(size), '\0');
    input.read(raw.data(), static_cast<std::streamsize>(size));
    raw.resize(static_cast<std::size_t>(input.gcount()));

    while (!raw.empty() && (raw.back() == '\n' || raw.back() == '\r' || raw.back() == ' ')) raw.pop_back();
    std::size_t start = 0;
    while (start < raw.size() && raw[start] == ' ') ++start;
    if (start >= raw.size()) return {};

    const std::string trimmed = raw.substr(start);
    double parsed = 0.0;
    bool seenDot = false;
    double fracScale = 0.1;
    bool hasDigit = false;
    for (char ch : trimmed) {
        if (ch >= '0' && ch <= '9') {
            hasDigit = true;
            const int digit = ch - '0';
            if (!seenDot) {
                parsed = parsed * 10.0 + digit;
            } else {
                parsed += digit * fracScale;
                fracScale *= 0.1;
            }
        } else if (ch == '.' && !seenDot) {
            seenDot = true;
        } else {
            return {};
        }
    }
    if (!hasDigit || !std::isfinite(parsed)) return {};
    if (parsed < WorkspaceZoomPreference::minimumValue || parsed > WorkspaceZoomPreference::maximumValue) {
        return {};
    }
    return WorkspaceZoomPreference(parsed);
}

void WorkspaceZoomStore::persist() const {
    if (storagePath_.empty()) return;
    const int tenths = static_cast<int>(std::lround(preference_.value * 10.0));
    const std::string serialized = std::to_string(tenths / 10) + "." + std::to_string(tenths % 10) + "\n";
    (void)AtomicFileStore::write(storagePath_, serialized, kMaxZoomFileBytes);
}

} // namespace graf::windows
