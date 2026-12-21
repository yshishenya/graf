// Native Messaging stdio <-> user-scoped Windows Named Pipe forwarder for GRAF Desktop.
// Built as graf-browser-bridge-host.exe and copied to %LOCALAPPDATA%\GRAF\BrowserBridge\
// on app launch and every update so MSIX versioned paths never break browser registration.
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <string>
#include <vector>

namespace {

constexpr uint32_t kMaxFrameBytes = 16U * 1024U;

bool readExact(HANDLE handle, void* buffer, DWORD count) {
    auto* dest = static_cast<uint8_t*>(buffer);
    DWORD offset = 0;
    while (offset < count) {
        DWORD readBytes = 0;
        if (!ReadFile(handle, dest + offset, count - offset, &readBytes, nullptr) || readBytes == 0) {
            return false;
        }
        offset += readBytes;
    }
    return true;
}

bool writeExact(HANDLE handle, const void* buffer, DWORD count) {
    const auto* src = static_cast<const uint8_t*>(buffer);
    DWORD offset = 0;
    while (offset < count) {
        DWORD written = 0;
        if (!WriteFile(handle, src + offset, count - offset, &written, nullptr) || written == 0) {
            return false;
        }
        offset += written;
    }
    return true;
}

std::wstring currentModulePath() {
    std::wstring buf(MAX_PATH, L'\0');
    for (int attempt = 0; attempt < 5; ++attempt) {
        DWORD len = GetModuleFileNameW(nullptr, buf.data(), static_cast<DWORD>(buf.size()));
        if (len == 0) return {};
        if (len < buf.size()) {
            buf.resize(len);
            return buf;
        }
        buf.resize(buf.size() * 2);
    }
    return {};
}

std::wstring resolvePipeName() {
    wchar_t overrideBuf[64]{};
    DWORD n = GetEnvironmentVariableW(L"GRAF_APP_CHANNEL", overrideBuf, 64);
    if (n > 0 && n < 64) {
        std::wstring ch(overrideBuf, n);
        if (ch == L"dev") return L"\\\\.\\pipe\\GRAF.Dev.MeetingDetection.Bridge";
        if (ch == L"prod") return L"\\\\.\\pipe\\GRAF.MeetingDetection.Bridge";
    }
    const std::wstring modulePath = currentModulePath();
    if (!modulePath.empty()) {
        std::filesystem::path p(modulePath);
        for (const auto& part : p) {
            if (part == L"GRAF Dev") {
                return L"\\\\.\\pipe\\GRAF.Dev.MeetingDetection.Bridge";
            }
        }
    }
    return L"\\\\.\\pipe\\GRAF.MeetingDetection.Bridge";
}

bool forwardToPipe(const std::vector<uint8_t>& payload, const std::wstring& pipeName) {
    HANDLE pipe = INVALID_HANDLE_VALUE;
    for (int attempt = 0; attempt < 3; ++attempt) {
        pipe = CreateFileW(
            pipeName.c_str(),
            GENERIC_WRITE,
            0,
            nullptr,
            OPEN_EXISTING,
            0,
            nullptr
        );
        if (pipe != INVALID_HANDLE_VALUE) break;
        DWORD err = GetLastError();
        if (err == ERROR_PIPE_BUSY || err == ERROR_FILE_NOT_FOUND) {
            if (!WaitNamedPipeW(pipeName.c_str(), 400)) {
                Sleep(50);
            }
            continue;
        }
        return false;
    }
    if (pipe == INVALID_HANDLE_VALUE) return false;
    const uint32_t len = static_cast<uint32_t>(payload.size());
    bool ok = writeExact(pipe, &len, sizeof(len)) && writeExact(pipe, payload.data(), static_cast<DWORD>(payload.size()));
    CloseHandle(pipe);
    return ok;
}

void writeReply(HANDLE stdoutHandle, bool ok) {
    const char* reply = ok ? "{\"ok\":true}" : "{\"ok\":false}";
    const uint32_t len = static_cast<uint32_t>(std::strlen(reply));
    (void)writeExact(stdoutHandle, &len, sizeof(len));
    (void)writeExact(stdoutHandle, reply, len);
    FlushFileBuffers(stdoutHandle);
}

}  // namespace

int wmain() {
    HANDLE stdinHandle = GetStdHandle(STD_INPUT_HANDLE);
    HANDLE stdoutHandle = GetStdHandle(STD_OUTPUT_HANDLE);
    if (stdinHandle == INVALID_HANDLE_VALUE || stdoutHandle == INVALID_HANDLE_VALUE) {
        return 0;
    }

    uint32_t length = 0;
    if (!readExact(stdinHandle, &length, sizeof(length)) || length == 0 || length > kMaxFrameBytes) {
        return 0;
    }

    std::vector<uint8_t> payload(length);
    if (!readExact(stdinHandle, payload.data(), length)) {
        return 0;
    }

    const bool ok = forwardToPipe(payload, resolvePipeName());
    writeReply(stdoutHandle, ok);
    return 0;
}
