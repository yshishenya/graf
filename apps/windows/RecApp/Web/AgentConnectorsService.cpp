#include "AgentConnectorsService.h"

#include "../Contracts/JsonReader.h"
#include "../Support/AppStrings.h"

#include <algorithm>
#include <cctype>
#include <chrono>
#include <cwctype>
#include <fstream>
#include <iterator>
#include <map>
#include <sstream>

#ifdef _WIN32
#include <windows.h>
#include <shellapi.h>
#include <shlobj.h>
#endif

namespace graf::windows {
namespace {

constexpr std::uintmax_t kMaxConfigFileBytes = 2U * 1024U * 1024U;

std::string escapeJsonString(std::string_view value) {
    std::string out;
    out.reserve(value.size() + 8);
    for (const char ch : value) {
        switch (ch) {
        case '"': out += "\\\""; break;
        case '\\': out += "\\\\"; break;
        case '\n': out += "\\n"; break;
        case '\r': out += "\\r"; break;
        case '\t': out += "\\t"; break;
        default:
            if (static_cast<unsigned char>(ch) < 0x20) {
                constexpr char hex[] = "0123456789abcdef";
                out += "\\u00";
                out += hex[(static_cast<unsigned char>(ch) >> 4) & 0x0F];
                out += hex[static_cast<unsigned char>(ch) & 0x0F];
            } else {
                out += ch;
            }
        }
    }
    return out;
}

std::string quoteJsonString(std::string_view value) {
    std::string out = "\"";
    out += escapeJsonString(value);
    out += "\"";
    return out;
}

std::string base64Encode(std::string_view input) {
    static constexpr char kAlphabet[] =
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    std::string out;
    out.reserve(((input.size() + 2) / 3) * 4);
    std::size_t i = 0;
    while (i + 3 <= input.size()) {
        const std::uint32_t triple =
            (static_cast<std::uint32_t>(static_cast<unsigned char>(input[i])) << 16) |
            (static_cast<std::uint32_t>(static_cast<unsigned char>(input[i + 1])) << 8) |
            static_cast<std::uint32_t>(static_cast<unsigned char>(input[i + 2]));
        out.push_back(kAlphabet[(triple >> 18) & 0x3F]);
        out.push_back(kAlphabet[(triple >> 12) & 0x3F]);
        out.push_back(kAlphabet[(triple >> 6) & 0x3F]);
        out.push_back(kAlphabet[triple & 0x3F]);
        i += 3;
    }
    const std::size_t rem = input.size() - i;
    if (rem == 1) {
        const std::uint32_t triple =
            static_cast<std::uint32_t>(static_cast<unsigned char>(input[i])) << 16;
        out.push_back(kAlphabet[(triple >> 18) & 0x3F]);
        out.push_back(kAlphabet[(triple >> 12) & 0x3F]);
        out.push_back('=');
        out.push_back('=');
    } else if (rem == 2) {
        const std::uint32_t triple =
            (static_cast<std::uint32_t>(static_cast<unsigned char>(input[i])) << 16) |
            (static_cast<std::uint32_t>(static_cast<unsigned char>(input[i + 1])) << 8);
        out.push_back(kAlphabet[(triple >> 18) & 0x3F]);
        out.push_back(kAlphabet[(triple >> 12) & 0x3F]);
        out.push_back(kAlphabet[(triple >> 6) & 0x3F]);
        out.push_back('=');
    }
    return out;
}

std::string percentEncodeQueryValue(std::string_view input) {
    static constexpr char kHex[] = "0123456789ABCDEF";
    std::string out;
    out.reserve(input.size() * 2);
    for (const char ch : input) {
        const auto byte = static_cast<unsigned char>(ch);
        const bool unreserved =
            (byte >= 'A' && byte <= 'Z') || (byte >= 'a' && byte <= 'z') ||
            (byte >= '0' && byte <= '9') || byte == '-' || byte == '_' ||
            byte == '.' || byte == '~';
        if (unreserved) {
            out.push_back(ch);
        } else {
            out.push_back('%');
            out.push_back(kHex[(byte >> 4) & 0x0F]);
            out.push_back(kHex[byte & 0x0F]);
        }
    }
    return out;
}

bool isAllowedExternalScheme(std::string_view url) noexcept {
    if (url.empty() || url.size() > 4096) return false;
    for (const char ch : url) {
        if (static_cast<unsigned char>(ch) < 0x20 || ch == '\x7F') return false;
    }
    return url.rfind("https://", 0) == 0 ||
           url.rfind("cursor://", 0) == 0 ||
           url.rfind("vscode:", 0) == 0;
}

std::string trimWhitespace(std::string_view text) {
    std::size_t first = 0;
    while (first < text.size() &&
           (text[first] == ' ' || text[first] == '\t' || text[first] == '\r' || text[first] == '\n')) {
        ++first;
    }
    std::size_t last = text.size();
    while (last > first &&
           (text[last - 1] == ' ' || text[last - 1] == '\t' || text[last - 1] == '\r' || text[last - 1] == '\n')) {
        --last;
    }
    return std::string(text.substr(first, last - first));
}

std::string renderFormattedServersObject(const std::map<std::string, std::string>& servers) {
    if (servers.empty()) return "{}";
    std::string out = "{\n";
    bool first = true;
    for (const auto& [key, rawValue] : servers) {
        if (!first) out += ",\n";
        first = false;
        out += "    ";
        out += quoteJsonString(key);
        out += ": ";
        out += rawValue;
    }
    out += "\n  }";
    return out;
}

std::string renderRootJsonObject(const std::map<std::string, std::string>& root) {
    if (root.empty()) return "{}\n";
    std::string out = "{\n";
    bool first = true;
    for (const auto& [key, rawValue] : root) {
        if (!first) out += ",\n";
        first = false;
        out += "  ";
        out += quoteJsonString(key);
        out += ": ";
        out += rawValue;
    }
    out += "\n}\n";
    return out;
}

std::optional<std::string> readWholeFile(const std::filesystem::path& path) {
    std::error_code ec;
    const auto fileSize = std::filesystem::file_size(path, ec);
    if (ec || fileSize > kMaxConfigFileBytes) return std::nullopt;
    std::ifstream stream(path, std::ios::binary);
    if (!stream) return std::nullopt;
    std::string content(static_cast<std::size_t>(fileSize), '\0');
    if (fileSize > 0) {
        stream.read(content.data(), static_cast<std::streamsize>(fileSize));
        if (!stream.good() && !stream.eof()) return std::nullopt;
        content.resize(static_cast<std::size_t>(stream.gcount()));
    }
    return content;
}

bool writeFileAtomicWithBackup(const std::filesystem::path& configPath, std::string_view content) {
    std::error_code ec;
    const auto parent = configPath.parent_path();
    if (!parent.empty()) {
        std::filesystem::create_directories(parent, ec);
        if (ec) return false;
    }
    const bool existed = std::filesystem::exists(configPath, ec) && !ec;
    if (existed) {
        auto backupPath = configPath;
        backupPath += ".bak";
        std::filesystem::copy_file(
            configPath, backupPath, std::filesystem::copy_options::overwrite_existing, ec);
        if (ec) return false;
    }

    const auto stamp = std::chrono::steady_clock::now().time_since_epoch().count();
    auto tempPath = configPath;
    tempPath += ".tmp." + std::to_string(stamp);
    {
        std::ofstream out(tempPath, std::ios::binary | std::ios::trunc);
        if (!out) return false;
        out.write(content.data(), static_cast<std::streamsize>(content.size()));
        out.flush();
        if (!out.good()) {
            out.close();
            std::filesystem::remove(tempPath, ec);
            return false;
        }
    }

#ifdef _WIN32
    if (!MoveFileExW(tempPath.c_str(), configPath.c_str(),
                     MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
        std::filesystem::remove(tempPath, ec);
        return false;
    }
    return true;
#else
    std::filesystem::rename(tempPath, configPath, ec);
    if (ec) {
        std::error_code cleanupEc;
        std::filesystem::remove(tempPath, cleanupEc);
        return false;
    }
    return true;
#endif
}

#ifdef _WIN32
std::wstring utf8ToWide(std::string_view text) {
    if (text.empty()) return {};
    const int needed = MultiByteToWideChar(
        CP_UTF8, MB_ERR_INVALID_CHARS, text.data(), static_cast<int>(text.size()), nullptr, 0);
    if (needed <= 0) return {};
    std::wstring wide(static_cast<std::size_t>(needed), L'\0');
    if (MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, text.data(),
                            static_cast<int>(text.size()), wide.data(), needed) <= 0) {
        return {};
    }
    return wide;
}

std::optional<std::wstring> envString(const wchar_t* name) {
    const DWORD needed = GetEnvironmentVariableW(name, nullptr, 0);
    if (needed == 0 || needed > 65536) return std::nullopt;
    std::wstring buffer(needed, L'\0');
    const DWORD written = GetEnvironmentVariableW(name, buffer.data(), needed);
    if (written == 0 || written >= needed) return std::nullopt;
    buffer.resize(written);
    return buffer;
}

std::optional<std::filesystem::path> envDirectory(const wchar_t* name) {
    const auto val = envString(name);
    if (!val || val->empty()) return std::nullopt;
    return std::filesystem::path(*val);
}

bool registryKeyExists(HKEY root, const wchar_t* subkey) noexcept {
    HKEY handle = nullptr;
    const LONG status = RegOpenKeyExW(root, subkey, 0, KEY_READ, &handle);
    if (status == ERROR_SUCCESS) {
        RegCloseKey(handle);
        return true;
    }
    return false;
}

std::optional<std::filesystem::path> findWindowsCliBinary(std::string_view binaryName) {
    if (binaryName.empty() || binaryName.size() > 32) return std::nullopt;
    for (const char ch : binaryName) {
        const auto byte = static_cast<unsigned char>(ch);
        if (!((byte >= 'a' && byte <= 'z') || (byte >= '0' && byte <= '9') || byte == '-')) {
            return std::nullopt;
        }
    }
    const std::wstring base = utf8ToWide(binaryName);
    const std::vector<std::wstring> candidateNames = {base + L".exe", base + L".cmd"};

    std::vector<std::filesystem::path> searchDirs;
    if (const auto profile = envDirectory(L"USERPROFILE")) {
        searchDirs.push_back(*profile / L".local" / L"bin");
        searchDirs.push_back(*profile / L".npm-global");
        searchDirs.push_back(*profile / L"scoop" / L"shims");
    }
    if (const auto appData = envDirectory(L"APPDATA")) {
        searchDirs.push_back(*appData / L"npm");
    }
    if (const auto localAppData = envDirectory(L"LOCALAPPDATA")) {
        searchDirs.push_back(*localAppData / L"Programs" / L"Claude");
        searchDirs.push_back(*localAppData / L"Microsoft" / L"WinGet" / L"Links");
    }

    std::error_code ec;
    for (const auto& dir : searchDirs) {
        for (const auto& name : candidateNames) {
            const auto candidate = dir / name;
            if (std::filesystem::is_regular_file(candidate, ec) && !ec) {
                return candidate;
            }
        }
    }

    // Search explicit PATH only (never nullptr, which searches CWD and allows binary planting).
    if (const auto pathEnv = envString(L"PATH"); pathEnv && !pathEnv->empty()) {
        for (const auto& name : candidateNames) {
            wchar_t found[MAX_PATH * 4]{};
            const DWORD len = SearchPathW(
                pathEnv->c_str(), name.c_str(), nullptr,
                static_cast<DWORD>(std::size(found)), found, nullptr);
            if (len > 0 && len < std::size(found)) {
                const std::filesystem::path candidate(std::wstring(found, len));
                if (std::filesystem::is_regular_file(candidate, ec) && !ec) {
                    return candidate;
                }
            }
        }
    }
    return std::nullopt;
}

bool isWindowsCursorInstalled() {
    std::error_code ec;
    if (const auto localAppData = envDirectory(L"LOCALAPPDATA")) {
        if (std::filesystem::is_regular_file(*localAppData / L"Programs" / L"cursor" / L"Cursor.exe", ec) && !ec) {
            return true;
        }
    }
    return registryKeyExists(HKEY_CURRENT_USER, L"Software\\Classes\\cursor") ||
           registryKeyExists(HKEY_CLASSES_ROOT, L"cursor");
}

bool isWindowsVsCodeInstalled() {
    std::error_code ec;
    if (const auto localAppData = envDirectory(L"LOCALAPPDATA")) {
        if (std::filesystem::is_regular_file(*localAppData / L"Programs" / L"Microsoft VS Code" / L"Code.exe", ec) && !ec) {
            return true;
        }
    }
    if (const auto programFiles = envDirectory(L"ProgramFiles")) {
        if (std::filesystem::is_regular_file(*programFiles / L"Microsoft VS Code" / L"Code.exe", ec) && !ec) {
            return true;
        }
    }
    return registryKeyExists(HKEY_CURRENT_USER, L"Software\\Classes\\vscode") ||
           registryKeyExists(HKEY_CLASSES_ROOT, L"vscode");
}

std::filesystem::path windowsAntigravityConfigPath() {
    if (const auto profile = envDirectory(L"USERPROFILE")) {
        return *profile / L".gemini" / L"config" / L"mcp_config.json";
    }
    return {};
}

std::filesystem::path windowsClaudeConfigPath() {
    if (const auto profile = envDirectory(L"USERPROFILE")) {
        return *profile / L".claude.json";
    }
    return {};
}

std::filesystem::path windowsCodexConfigPath() {
    if (const auto profile = envDirectory(L"USERPROFILE")) {
        return *profile / L".codex" / L"config.toml";
    }
    return {};
}

bool openWindowsAntigravityApp() {
    std::error_code ec;
    if (const auto localAppData = envDirectory(L"LOCALAPPDATA")) {
        const auto exe = *localAppData / L"Programs" / L"Antigravity" / L"Antigravity.exe";
        if (std::filesystem::is_regular_file(exe, ec) && !ec) {
            const auto result = reinterpret_cast<std::intptr_t>(
                ShellExecuteW(nullptr, L"open", exe.c_str(), nullptr, nullptr, SW_SHOWNORMAL));
            return result > 32;
        }
    }
    if (registryKeyExists(HKEY_CURRENT_USER, L"Software\\Classes\\antigravity") ||
        registryKeyExists(HKEY_CLASSES_ROOT, L"antigravity")) {
        const auto result = reinterpret_cast<std::intptr_t>(
            ShellExecuteW(nullptr, L"open", L"antigravity://", nullptr, nullptr, SW_SHOWNORMAL));
        return result > 32;
    }
    return false;
}

std::filesystem::path windowsGeminiSettingsPath() {
    if (const auto profile = envDirectory(L"USERPROFILE")) {
        return *profile / L".gemini" / L"settings.json";
    }
    return {};
}

bool openWindowsUrl(std::string_view url) {
    if (!isAllowedExternalScheme(url)) return false;
    const std::wstring wide = utf8ToWide(url);
    if (wide.empty()) return false;
    const auto result = reinterpret_cast<std::intptr_t>(
        ShellExecuteW(nullptr, L"open", wide.c_str(), nullptr, nullptr, SW_SHOWNORMAL));
    return result > 32;
}

AgentConnectorProcessResult runWindowsProcess(
    const std::filesystem::path& executable,
    const std::vector<std::string>& arguments,
    std::uint32_t timeoutSeconds,
    std::optional<std::uint64_t> expectedCancelGen,
    const std::shared_ptr<std::atomic<std::uint64_t>>& cancelGeneration,
    const std::shared_ptr<std::mutex>& processMutex,
    const std::shared_ptr<AgentConnectorsService::ActiveHandles>& activeHandles) {
    if (expectedCancelGen && cancelGeneration->load() != *expectedCancelGen) {
        return {-1, false, true};
    }
    for (const auto& arg : arguments) {
        if (!AgentConnectorsService::isSafeCliArgument(arg)) {
            return {-1, false, false};
        }
    }

    auto ext = executable.extension().wstring();
    std::transform(ext.begin(), ext.end(), ext.begin(), [](wchar_t ch) {
        return static_cast<wchar_t>(std::towlower(ch));
    });
    const bool isCmdShim = (ext == L".cmd" || ext == L".bat");

    std::wstring applicationPath;
    std::wstring commandLine;
    if (isCmdShim) {
        const auto exeWide = executable.wstring();
        if (!AgentConnectorsService::isSafeWindowsCmdPath(exeWide)) {
            return {-1, false, false};
        }
        const auto sysRoot = envDirectory(L"SystemRoot");
        if (!sysRoot) return {-1, false, false};
        const auto cmdExe = *sysRoot / L"System32" / L"cmd.exe";
        applicationPath = cmdExe.wstring();
        // Both executable path (isSafeWindowsCmdPath) and every argument (isSafeCliArgument)
        // are free of cmd.exe metacharacters, %, quotes, and control characters.
        commandLine = L"\"" + applicationPath + L"\" /d /c \"\"" + exeWide + L"\"";
        for (const auto& arg : arguments) {
            commandLine += L" ";
            commandLine += utf8ToWide(arg);
        }
        commandLine += L"\"";
    } else {
        applicationPath = executable.wstring();
        commandLine = L"\"" + applicationPath + L"\"";
        for (const auto& arg : arguments) {
            commandLine += L" ";
            commandLine += utf8ToWide(AgentConnectorsService::quoteWindowsArgument(arg));
        }
    }

    HANDLE job = CreateJobObjectW(nullptr, nullptr);
    if (job) {
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION limitInfo{};
        limitInfo.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        SetInformationJobObject(job, JobObjectExtendedLimitInformation, &limitInfo, sizeof(limitInfo));
    }

    STARTUPINFOW startupInfo{};
    startupInfo.cb = sizeof(startupInfo);
    PROCESS_INFORMATION procInfo{};
    std::vector<wchar_t> mutableCmd(commandLine.begin(), commandLine.end());
    mutableCmd.push_back(L'\0');

    const BOOL started = CreateProcessW(
        applicationPath.c_str(),
        mutableCmd.data(),
        nullptr,
        nullptr,
        FALSE,
        CREATE_NO_WINDOW | CREATE_SUSPENDED,
        nullptr,
        nullptr,
        &startupInfo,
        &procInfo);
    if (!started) {
        if (job) CloseHandle(job);
        return {-1, false, false};
    }

    if (job) {
        AssignProcessToJobObject(job, procInfo.hProcess);
    }
    if (expectedCancelGen) {
        std::lock_guard<std::mutex> lock(*processMutex);
        if (cancelGeneration->load() != *expectedCancelGen) {
            if (job) {
                TerminateJobObject(job, 1);
                CloseHandle(job);
            } else {
                TerminateProcess(procInfo.hProcess, 1);
            }
            CloseHandle(procInfo.hThread);
            CloseHandle(procInfo.hProcess);
            return {-1, false, true};
        }
        activeHandles->process = reinterpret_cast<std::uintptr_t>(procInfo.hProcess);
        activeHandles->job = reinterpret_cast<std::uintptr_t>(job);
    }

    ResumeThread(procInfo.hThread);
    if (procInfo.hThread) {
        CloseHandle(procInfo.hThread);
    }

    const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(timeoutSeconds);
    bool timedOut = false;
    bool cancelled = false;
    for (;;) {
        const DWORD waitResult = WaitForSingleObject(procInfo.hProcess, 100);
        if (waitResult == WAIT_OBJECT_0) {
            break;
        }
        if (expectedCancelGen && cancelGeneration->load() != *expectedCancelGen) {
            cancelled = true;
            if (job) TerminateJobObject(job, 1);
            TerminateProcess(procInfo.hProcess, 1);
            WaitForSingleObject(procInfo.hProcess, 1000);
            break;
        }
        if (std::chrono::steady_clock::now() >= deadline) {
            timedOut = true;
            if (job) TerminateJobObject(job, 1);
            TerminateProcess(procInfo.hProcess, 1);
            WaitForSingleObject(procInfo.hProcess, 1000);
            break;
        }
    }

    DWORD exitCode = 1;
    GetExitCodeProcess(procInfo.hProcess, &exitCode);
    if (expectedCancelGen) {
        std::lock_guard<std::mutex> lock(*processMutex);
        if (activeHandles->process == reinterpret_cast<std::uintptr_t>(procInfo.hProcess)) {
            activeHandles->process = 0;
            activeHandles->job = 0;
        }
    }
    CloseHandle(procInfo.hProcess);
    if (job) CloseHandle(job);
    return {static_cast<int>(exitCode), timedOut, cancelled};
}
#endif

} // namespace

AgentConnectorsService::AgentConnectorsService(
    std::string mcpEndpointUrl,
    std::string claudeDirectoryUrl,
    std::string chatgptDirectoryUrl,
    Hooks hooks)
    : mcpEndpointUrl_(std::move(mcpEndpointUrl)),
      descriptors_(defaultDescriptors(mcpEndpointUrl_, claudeDirectoryUrl, chatgptDirectoryUrl)),
      hooks_(std::move(hooks)) {
    const auto defaults = nativeHooks(cancelGeneration_, processMutex_, activeHandles_, hooks_.bringAppToFront);
    if (!hooks_.findCliBinary) hooks_.findCliBinary = defaults.findCliBinary;
    if (!hooks_.isCursorInstalled) hooks_.isCursorInstalled = defaults.isCursorInstalled;
    if (!hooks_.isVsCodeInstalled) hooks_.isVsCodeInstalled = defaults.isVsCodeInstalled;
    if (!hooks_.antigravityConfigPath) hooks_.antigravityConfigPath = defaults.antigravityConfigPath;
    if (!hooks_.antigravityDirExists) hooks_.antigravityDirExists = defaults.antigravityDirExists;
    if (!hooks_.openAntigravityApp) hooks_.openAntigravityApp = defaults.openAntigravityApp;
    if (!hooks_.claudeConfigPath) hooks_.claudeConfigPath = defaults.claudeConfigPath;
    if (!hooks_.codexConfigPath) hooks_.codexConfigPath = defaults.codexConfigPath;
    if (!hooks_.geminiSettingsPath) hooks_.geminiSettingsPath = defaults.geminiSettingsPath;
    if (!hooks_.openUrl) hooks_.openUrl = defaults.openUrl;
    if (!hooks_.runProcess) hooks_.runProcess = defaults.runProcess;
    if (!hooks_.cancelActiveProcess) hooks_.cancelActiveProcess = defaults.cancelActiveProcess;
    if (!hooks_.bringAppToFront) hooks_.bringAppToFront = defaults.bringAppToFront;
}

AgentConnectorsService::Hooks AgentConnectorsService::nativeHooks(
    const std::shared_ptr<std::atomic<std::uint64_t>>& cancelGeneration,
    const std::shared_ptr<std::mutex>& processMutex,
    const std::shared_ptr<ActiveHandles>& activeHandles,
    std::function<void()> bringAppToFront) {
    Hooks hooks;
#ifdef _WIN32
    hooks.findCliBinary = [](std::string_view name) { return findWindowsCliBinary(name); };
    hooks.isCursorInstalled = [] { return isWindowsCursorInstalled(); };
    hooks.isVsCodeInstalled = [] { return isWindowsVsCodeInstalled(); };
    hooks.antigravityConfigPath = [] { return windowsAntigravityConfigPath(); };
    hooks.antigravityDirExists = [](const std::filesystem::path& configPath) {
        if (configPath.empty()) return false;
        std::error_code ec;
        return std::filesystem::is_directory(configPath.parent_path(), ec) && !ec;
    };
    hooks.openAntigravityApp = [] { return openWindowsAntigravityApp(); };
    hooks.claudeConfigPath = [] { return windowsClaudeConfigPath(); };
    hooks.codexConfigPath = [] { return windowsCodexConfigPath(); };
    hooks.geminiSettingsPath = [] { return windowsGeminiSettingsPath(); };
    hooks.openUrl = [](std::string_view url) { return openWindowsUrl(url); };
    hooks.runProcess = [cancelGeneration, processMutex, activeHandles](
                           const std::filesystem::path& executable,
                           const std::vector<std::string>& arguments,
                           std::uint32_t timeoutSeconds,
                           std::optional<std::uint64_t> expectedCancelGen) {
        return runWindowsProcess(
            executable, arguments, timeoutSeconds, expectedCancelGen,
            cancelGeneration, processMutex, activeHandles);
    };
    hooks.cancelActiveProcess = [cancelGeneration, processMutex, activeHandles] {
        cancelGeneration->fetch_add(1);
        std::lock_guard<std::mutex> lock(*processMutex);
        if (activeHandles->job != 0) {
            TerminateJobObject(reinterpret_cast<HANDLE>(activeHandles->job), 1);
        }
        if (activeHandles->process != 0) {
            TerminateProcess(reinterpret_cast<HANDLE>(activeHandles->process), 1);
        }
    };
#else
    (void)processMutex;
    (void)activeHandles;
    hooks.findCliBinary = [](std::string_view) -> std::optional<std::filesystem::path> { return std::nullopt; };
    hooks.isCursorInstalled = [] { return false; };
    hooks.isVsCodeInstalled = [] { return false; };
    hooks.antigravityConfigPath = [] { return std::filesystem::path{}; };
    hooks.antigravityDirExists = [](const std::filesystem::path&) { return false; };
    hooks.openAntigravityApp = [] { return false; };
    hooks.claudeConfigPath = [] { return std::filesystem::path{}; };
    hooks.codexConfigPath = [] { return std::filesystem::path{}; };
    hooks.geminiSettingsPath = [] { return std::filesystem::path{}; };
    hooks.openUrl = [](std::string_view) { return false; };
    hooks.runProcess = [](const std::filesystem::path&, const std::vector<std::string>&,
                          std::uint32_t, std::optional<std::uint64_t>) {
        return AgentConnectorProcessResult{-1, false, false};
    };
    hooks.cancelActiveProcess = [cancelGeneration] { cancelGeneration->fetch_add(1); };
#endif
    hooks.bringAppToFront = bringAppToFront ? std::move(bringAppToFront) : std::function<void()>([] {});
    return hooks;
}

std::string AgentConnectorsService::buildCursorDeeplink(std::string_view mcpEndpointUrl) {
    const std::string innerJson = "{\"url\":" + quoteJsonString(mcpEndpointUrl) + "}";
    const std::string encoded = base64Encode(innerJson);
    return "cursor://anysphere.cursor-deeplink/mcp/install?name=graf&config=" +
           percentEncodeQueryValue(encoded);
}

std::string AgentConnectorsService::buildVsCodeDeeplink(std::string_view mcpEndpointUrl) {
    const std::string payload =
        "{\"name\":\"graf\",\"type\":\"http\",\"url\":" + quoteJsonString(mcpEndpointUrl) + "}";
    return "vscode:mcp/install?" + percentEncodeQueryValue(payload);
}

bool AgentConnectorsService::isSafeCliArgument(std::string_view argument) noexcept {
    if (argument.empty() || argument.size() > 512) return false;
    for (const char ch : argument) {
        const auto byte = static_cast<unsigned char>(ch);
        const bool ok =
            (byte >= 'A' && byte <= 'Z') ||
            (byte >= 'a' && byte <= 'z') ||
            (byte >= '0' && byte <= '9') ||
            byte == '-' || byte == '_' || byte == '.' || byte == '/' || byte == ':';
        if (!ok) return false;
    }
    return true;
}

bool AgentConnectorsService::isSafeWindowsCmdPath(std::wstring_view path) noexcept {
    if (path.empty() || path.size() > 1024) return false;
    for (const wchar_t ch : path) {
        if (ch < 0x20 || ch == 0x7F) return false;
        switch (ch) {
        case L'%':
        case L'"':
        case L'&':
        case L'|':
        case L'<':
        case L'>':
        case L'^':
        case L'!':
        case L';':
        case L'`':
            return false;
        default:
            break;
        }
    }
    return true;
}

std::string AgentConnectorsService::quoteWindowsArgument(std::string_view argument) {
    if (argument.empty()) return "\"\"";
    const bool needsQuotes = argument.find_first_of(" \t\n\v\"") != std::string_view::npos;
    if (!needsQuotes) return std::string(argument);
    std::string out = "\"";
    std::size_t backslashes = 0;
    for (const char ch : argument) {
        if (ch == '\\') {
            ++backslashes;
        } else if (ch == '"') {
            out.append(backslashes * 2 + 1, '\\');
            out.push_back('"');
            backslashes = 0;
        } else {
            out.append(backslashes, '\\');
            backslashes = 0;
            out.push_back(ch);
        }
    }
    out.append(backslashes * 2, '\\');
    out.push_back('"');
    return out;
}

std::vector<AgentConnectorDescriptor> AgentConnectorsService::defaultDescriptors(
    std::string_view mcpEndpointUrl,
    std::string_view claudeDirectoryUrl,
    std::string_view chatgptDirectoryUrl) {
    const std::string endpoint(mcpEndpointUrl);
    return {
        {
            "claude_web",
            "Claude",
            AgentConnectorKind::catalogLink,
            std::string(claudeDirectoryUrl),
            {}, {}, {}, {}, {}, {}
        },
        {
            "chatgpt_web",
            "ChatGPT",
            AgentConnectorKind::catalogLink,
            std::string(chatgptDirectoryUrl),
            {}, {}, {}, {}, {}, {}
        },
        {
            "claude_code",
            "Claude Code",
            AgentConnectorKind::cliAddAndLogin,
            {},
            "claude",
            {"mcp", "add", "--transport", "http", "--scope", "user", "graf", endpoint},
            {"mcp", "login", "graf"},
            {"mcp", "logout", "graf"},
            {"mcp", "remove", "--scope", "user", "graf"},
            {}
        },
        {
            "codex",
            "Codex",
            AgentConnectorKind::cliAddBuiltInLogin,
            {},
            "codex",
            {"mcp", "add", "graf", "--url", endpoint},
            {},
            {"mcp", "logout", "graf"},
            {"mcp", "remove", "graf"},
            {}
        },
        {
            "cursor",
            "Cursor",
            AgentConnectorKind::ideDeeplink,
            buildCursorDeeplink(endpoint),
            {}, {}, {}, {}, {}, {}
        },
        {
            "vscode",
            "VS Code",
            AgentConnectorKind::ideDeeplink,
            buildVsCodeDeeplink(endpoint),
            {}, {}, {}, {}, {}, {}
        },
        {
            "gemini_cli",
            "Gemini CLI",
            AgentConnectorKind::cliAddOnly,
            {},
            "gemini",
            {"mcp", "add", "--scope", "user", "--transport", "http", "graf", endpoint},
            {},
            {},
            {"mcp", "remove", "--scope", "user", "graf"},
            "/mcp auth graf"
        },
        {
            "antigravity",
            "Antigravity",
            AgentConnectorKind::jsonConfigFile,
            {},
            {}, {}, {}, {}, {}, {}
        },
    };
}

bool AgentConnectorsService::hasAntigravityServer(std::string_view existingJson) {
    const std::string trimmed = trimWhitespace(existingJson);
    if (trimmed.empty()) return false;
    json_detail::JsonReader<> rootReader(trimmed, 32, true);
    const auto rootFields = rootReader.read();
    if (!rootFields) return false;
    const auto serversIt = rootFields->find("mcpServers");
    if (serversIt == rootFields->end()) return false;
    json_detail::JsonReader<> serversReader(serversIt->second, 32, true);
    const auto serverFields = serversReader.read();
    return serverFields && serverFields->find("graf") != serverFields->end();
}

bool AgentConnectorsService::hasCodexGrafSection(std::string_view existingToml) {
    std::size_t pos = 0;
    while (pos <= existingToml.size()) {
        const std::size_t nl = existingToml.find('\n', pos);
        const std::size_t end = (nl == std::string_view::npos) ? existingToml.size() : nl;
        const std::string line = trimWhitespace(existingToml.substr(pos, end - pos));
        if (line == "[mcp_servers.graf]" || line == "[mcp_servers.\"graf\"]") {
            return true;
        }
        if (nl == std::string_view::npos) break;
        pos = nl + 1;
    }
    return false;
}

std::optional<std::string> mergeServerIntoMcpConfig(
    std::string_view existingJson, std::string_view serverEntryJson) {
    if (serverEntryJson.empty()) return std::nullopt;
    std::map<std::string, std::string> root;
    std::map<std::string, std::string> servers;
    const std::string trimmed = trimWhitespace(existingJson);
    if (!trimmed.empty()) {
        json_detail::JsonReader<> rootReader(trimmed, 32, true);
        const auto rootFields = rootReader.read();
        if (!rootFields) return std::nullopt;
        for (const auto& [key, rawValue] : *rootFields) {
            if (key == "mcpServers") {
                json_detail::JsonReader<> serversReader(rawValue, 32, true);
                const auto serverFields = serversReader.read();
                if (!serverFields) return std::nullopt;
                for (const auto& [serverKey, serverVal] : *serverFields) {
                    servers.emplace(std::string(serverKey), std::string(serverVal));
                }
            } else {
                root.emplace(std::string(key), std::string(rawValue));
            }
        }
    }
    servers["graf"] = std::string(serverEntryJson);
    root["mcpServers"] = renderFormattedServersObject(servers);
    return renderRootJsonObject(root);
}

std::optional<std::string> AgentConnectorsService::mergeAntigravityMcpConfig(
    std::string_view existingJson, std::string_view mcpEndpointUrl) {
    if (mcpEndpointUrl.empty()) return std::nullopt;
    return mergeServerIntoMcpConfig(
        existingJson, "{\"disabled\":false,\"serverUrl\":" + quoteJsonString(mcpEndpointUrl) + "}");
}

std::optional<std::string> AgentConnectorsService::removeAntigravityMcpConfig(
    std::string_view existingJson) {
    const std::string trimmed = trimWhitespace(existingJson);
    if (trimmed.empty()) return std::string("{}\n");
    json_detail::JsonReader<> rootReader(trimmed, 32, true);
    const auto rootFields = rootReader.read();
    if (!rootFields) return std::nullopt;
    std::map<std::string, std::string> root;
    for (const auto& [key, rawValue] : *rootFields) {
        if (key == "mcpServers") {
            json_detail::JsonReader<> serversReader(rawValue, 32, true);
            const auto serverFields = serversReader.read();
            if (!serverFields) return std::nullopt;
            std::map<std::string, std::string> servers;
            for (const auto& [serverKey, serverVal] : *serverFields) {
                if (serverKey == "graf") continue;
                servers.emplace(std::string(serverKey), std::string(serverVal));
            }
            root["mcpServers"] = renderFormattedServersObject(servers);
        } else {
            root.emplace(std::string(key), std::string(rawValue));
        }
    }
    return renderRootJsonObject(root);
}

bool AgentConnectorsService::upsertAntigravityConfigFile(
    const std::filesystem::path& configPath, std::string_view mcpEndpointUrl) {
    if (configPath.empty()) return false;
    std::string existing;
    std::error_code ec;
    if (std::filesystem::exists(configPath, ec) && !ec) {
        const auto content = readWholeFile(configPath);
        if (!content) return false;
        existing = *content;
    }
    const auto merged = mergeAntigravityMcpConfig(existing, mcpEndpointUrl);
    if (!merged) return false;
    return writeFileAtomicWithBackup(configPath, *merged);
}

bool AgentConnectorsService::removeAntigravityConfigFile(const std::filesystem::path& configPath) {
    if (configPath.empty()) return false;
    std::error_code ec;
    if (!std::filesystem::exists(configPath, ec) || ec) return true;
    const auto content = readWholeFile(configPath);
    if (!content) return false;
    const auto updated = removeAntigravityMcpConfig(*content);
    if (!updated) return false;
    return writeFileAtomicWithBackup(configPath, *updated);
}

bool AgentConnectorsService::upsertGeminiSettingsFile(
    const std::filesystem::path& settingsPath, std::string_view mcpEndpointUrl) {
    if (settingsPath.empty() || mcpEndpointUrl.empty()) return false;
    std::string existing;
    std::error_code ec;
    if (std::filesystem::exists(settingsPath, ec) && !ec) {
        const auto content = readWholeFile(settingsPath);
        if (!content) return false;
        existing = *content;
    }
    const auto merged = mergeServerIntoMcpConfig(
        existing, "{\"type\":\"http\",\"url\":" + quoteJsonString(mcpEndpointUrl) + "}");
    if (!merged) return false;
    return writeFileAtomicWithBackup(settingsPath, *merged);
}

bool AgentConnectorsService::removeGeminiSettingsFile(const std::filesystem::path& settingsPath) {
    return removeAntigravityConfigFile(settingsPath);
}

std::vector<NativeSettingsBridge::AgentProviderCapability> AgentConnectorsService::detectProviders() const {
    std::string activeBusy;
    {
        std::lock_guard<std::mutex> lock(stateMutex_);
        activeBusy = busyProviderId_;
    }

    std::vector<NativeSettingsBridge::AgentProviderCapability> result;
    result.reserve(descriptors_.size());
    for (const auto& descriptor : descriptors_) {
        NativeSettingsBridge::AgentProviderCapability cap;
        cap.id = descriptor.id;
        cap.supported = true;
        cap.busy = (!activeBusy.empty() && activeBusy == descriptor.id);
        switch (descriptor.kind) {
        case AgentConnectorKind::catalogLink:
            cap.installed = true;
            cap.configured = false;
            cap.canConnect = true;
            cap.canAutoLogin = false;
            cap.canDisconnectLocal = false;
            break;
        case AgentConnectorKind::ideDeeplink:
            cap.installed = (descriptor.id == "cursor")
                ? hooks_.isCursorInstalled()
                : hooks_.isVsCodeInstalled();
            cap.configured = false;
            cap.canConnect = cap.installed;
            cap.canAutoLogin = false;
            cap.canDisconnectLocal = false;
            break;
        case AgentConnectorKind::cliAddAndLogin:
            cap.installed = hooks_.findCliBinary(descriptor.binaryName).has_value();
            if (descriptor.id == "claude_code") {
                const auto cfg = hooks_.claudeConfigPath();
                if (!cfg.empty()) {
                    if (const auto raw = readWholeFile(cfg)) {
                        cap.configured = hasAntigravityServer(*raw);
                    }
                }
            }
            cap.canConnect = cap.installed;
            cap.canAutoLogin = true;
            cap.canDisconnectLocal = cap.configured;
            break;
        case AgentConnectorKind::cliAddBuiltInLogin:
            cap.installed = hooks_.findCliBinary(descriptor.binaryName).has_value();
            if (descriptor.id == "codex") {
                const auto cfg = hooks_.codexConfigPath();
                if (!cfg.empty()) {
                    if (const auto raw = readWholeFile(cfg)) {
                        cap.configured = hasCodexGrafSection(*raw);
                    }
                }
            }
            cap.canConnect = cap.installed;
            cap.canAutoLogin = true;
            cap.canDisconnectLocal = cap.configured;
            break;
        case AgentConnectorKind::cliAddOnly:
            cap.installed = hooks_.findCliBinary(descriptor.binaryName).has_value();
            if (descriptor.id == "gemini_cli") {
                const auto cfg = hooks_.geminiSettingsPath();
                if (!cfg.empty()) {
                    if (const auto raw = readWholeFile(cfg)) {
                        cap.configured = hasAntigravityServer(*raw);
                    }
                }
            }
            cap.canConnect = cap.installed;
            cap.canAutoLogin = false;
            cap.canDisconnectLocal = cap.configured;
            break;
        case AgentConnectorKind::jsonConfigFile: {
            const auto configPath = hooks_.antigravityConfigPath();
            cap.installed = !configPath.empty() && hooks_.antigravityDirExists(configPath);
            if (cap.installed) {
                if (const auto raw = readWholeFile(configPath)) {
                    cap.configured = hasAntigravityServer(*raw);
                }
            }
            cap.canConnect = cap.installed;
            cap.canAutoLogin = false;
            cap.canDisconnectLocal = cap.configured;
            break;
        }
        }
        result.push_back(std::move(cap));
    }
    return result;
}

std::string AgentConnectorsService::connectProvider(const AgentConnectorDescriptor& descriptor) {
    using NativeSettingsBridge::agentConnectorsActionReply;
    switch (descriptor.kind) {
    case AgentConnectorKind::catalogLink: {
        const bool opened = isAllowedExternalScheme(descriptor.targetUrl) && hooks_.openUrl(descriptor.targetUrl);
        return agentConnectorsActionReply(
            opened ? "opened" : "error",
            opened
                ? AppStrings::FormatUtf8(StringId::AgentCatalogOpened, {descriptor.displayName})
                : std::string(AppStrings::TextUtf8(StringId::AgentBrowserOpenFailed)));
    }
    case AgentConnectorKind::ideDeeplink: {
        const bool opened = isAllowedExternalScheme(descriptor.targetUrl) && hooks_.openUrl(descriptor.targetUrl);
        return agentConnectorsActionReply(
            opened ? "opened" : "error",
            opened
                ? AppStrings::FormatUtf8(StringId::AgentIdeOpened, {descriptor.displayName})
                : AppStrings::FormatUtf8(StringId::AgentIdeOpenFailed, {descriptor.displayName}));
    }
    case AgentConnectorKind::cliAddAndLogin: {
        const auto binary = hooks_.findCliBinary(descriptor.binaryName);
        if (!binary) {
            return agentConnectorsActionReply(
                "not_installed",
                AppStrings::FormatUtf8(StringId::AgentAppNotFoundComputer, {descriptor.displayName}));
        }
        std::uint64_t opGen = 0;
        {
            std::lock_guard<std::mutex> lock(stateMutex_);
            if (!busyProviderId_.empty()) {
                return agentConnectorsActionReply(
                    "error", AppStrings::TextUtf8(StringId::AgentAnotherConnectionBusy));
            }
            busyProviderId_ = descriptor.id;
            opGen = cancelGeneration_->load();
        }
        struct BusyReset {
            std::mutex& mutex;
            std::string& id;
            std::string expected;
            ~BusyReset() {
                std::lock_guard<std::mutex> lock(mutex);
                if (id == expected) id.clear();
            }
        } guard{stateMutex_, busyProviderId_, descriptor.id};

        auto addResult = hooks_.runProcess(*binary, descriptor.addArguments, 15, opGen);
        if (addResult.cancelled || cancelGeneration_->load() != opGen) {
            return agentConnectorsActionReply(
                "cancelled", AppStrings::TextUtf8(StringId::AgentConnectionCancelled));
        }
        if (!addResult.timedOut && addResult.exitCode != 0 && !descriptor.removeArguments.empty()) {
            (void)hooks_.runProcess(*binary, descriptor.removeArguments, 15, opGen);
            if (cancelGeneration_->load() != opGen) {
                return agentConnectorsActionReply(
                    "cancelled", AppStrings::TextUtf8(StringId::AgentConnectionCancelled));
            }
            addResult = hooks_.runProcess(*binary, descriptor.addArguments, 15, opGen);
            if (addResult.cancelled || cancelGeneration_->load() != opGen) {
                return agentConnectorsActionReply(
                    "cancelled", AppStrings::TextUtf8(StringId::AgentConnectionCancelled));
            }
        }
        if (addResult.timedOut || addResult.exitCode != 0) {
            return agentConnectorsActionReply(
                "error",
                AppStrings::FormatUtf8(StringId::AgentCliAddFailed, {descriptor.displayName}));
        }
        const auto loginResult = hooks_.runProcess(*binary, descriptor.loginArguments, 180, opGen);
        if (loginResult.cancelled || cancelGeneration_->load() != opGen) {
            return agentConnectorsActionReply(
                "cancelled", AppStrings::TextUtf8(StringId::AgentConnectionCancelled));
        }
        if (loginResult.timedOut) {
            return agentConnectorsActionReply(
                "timeout",
                AppStrings::TextUtf8(StringId::AgentLoginTimedOut));
        }
        if (loginResult.exitCode != 0) {
            return agentConnectorsActionReply(
                "error",
                AppStrings::FormatUtf8(StringId::AgentLoginFailed, {descriptor.displayName}));
        }
        if (cancelGeneration_->load() == opGen) {
            hooks_.bringAppToFront();
        }
        return agentConnectorsActionReply(
            "connected", AppStrings::FormatUtf8(StringId::AgentCliConnected, {descriptor.displayName}));
    }
    case AgentConnectorKind::cliAddBuiltInLogin: {
        const auto binary = hooks_.findCliBinary(descriptor.binaryName);
        if (!binary) {
            return agentConnectorsActionReply(
                "not_installed",
                AppStrings::FormatUtf8(StringId::AgentAppNotFoundComputer, {descriptor.displayName}));
        }
        std::uint64_t opGen = 0;
        {
            std::lock_guard<std::mutex> lock(stateMutex_);
            if (!busyProviderId_.empty()) {
                return agentConnectorsActionReply(
                    "error", AppStrings::TextUtf8(StringId::AgentAnotherConnectionBusy));
            }
            busyProviderId_ = descriptor.id;
            opGen = cancelGeneration_->load();
        }
        struct BusyReset {
            std::mutex& mutex;
            std::string& id;
            std::string expected;
            ~BusyReset() {
                std::lock_guard<std::mutex> lock(mutex);
                if (id == expected) id.clear();
            }
        } guard{stateMutex_, busyProviderId_, descriptor.id};

        const auto cfg = hooks_.codexConfigPath();
        bool alreadyConfigured = false;
        if (!cfg.empty()) {
            if (const auto raw = readWholeFile(cfg)) {
                alreadyConfigured = hasCodexGrafSection(*raw);
            }
        }
        if (alreadyConfigured && !descriptor.removeArguments.empty()) {
            (void)hooks_.runProcess(*binary, descriptor.removeArguments, 15, opGen);
            if (cancelGeneration_->load() != opGen) {
                return agentConnectorsActionReply(
                    "cancelled", AppStrings::TextUtf8(StringId::AgentConnectionCancelled));
            }
        }
        // `codex mcp add --url` сам сразу запускает OAuth в браузере (180 сек).
        auto addResult = hooks_.runProcess(*binary, descriptor.addArguments, 180, opGen);
        if (addResult.cancelled || cancelGeneration_->load() != opGen) {
            return agentConnectorsActionReply(
                "cancelled", AppStrings::TextUtf8(StringId::AgentConnectionCancelled));
        }
        if (!addResult.timedOut && addResult.exitCode != 0 && !descriptor.removeArguments.empty()) {
            (void)hooks_.runProcess(*binary, descriptor.removeArguments, 15, opGen);
            if (cancelGeneration_->load() != opGen) {
                return agentConnectorsActionReply(
                    "cancelled", AppStrings::TextUtf8(StringId::AgentConnectionCancelled));
            }
            addResult = hooks_.runProcess(*binary, descriptor.addArguments, 180, opGen);
            if (addResult.cancelled || cancelGeneration_->load() != opGen) {
                return agentConnectorsActionReply(
                    "cancelled", AppStrings::TextUtf8(StringId::AgentConnectionCancelled));
            }
        }
        if (addResult.timedOut) {
            return agentConnectorsActionReply(
                "timeout", AppStrings::TextUtf8(StringId::AgentLoginTimedOut));
        }
        if (addResult.exitCode != 0) {
            return agentConnectorsActionReply(
                "error",
                AppStrings::FormatUtf8(StringId::AgentCliAddFailed, {descriptor.displayName}));
        }
        if (cancelGeneration_->load() == opGen) {
            hooks_.bringAppToFront();
        }
        return agentConnectorsActionReply(
            "connected", AppStrings::FormatUtf8(StringId::AgentCliConnected, {descriptor.displayName}));
    }
    case AgentConnectorKind::cliAddOnly: {
        const auto binary = hooks_.findCliBinary(descriptor.binaryName);
        if (!binary) {
            return agentConnectorsActionReply(
                "not_installed",
                AppStrings::FormatUtf8(StringId::AgentAppNotFoundComputer, {descriptor.displayName}));
        }
        std::uint64_t opGen = 0;
        {
            std::lock_guard<std::mutex> lock(stateMutex_);
            if (!busyProviderId_.empty()) {
                return agentConnectorsActionReply(
                    "error", AppStrings::TextUtf8(StringId::AgentAnotherConnectionBusy));
            }
            busyProviderId_ = descriptor.id;
            opGen = cancelGeneration_->load();
        }
        struct BusyReset {
            std::mutex& mutex;
            std::string& id;
            std::string expected;
            ~BusyReset() {
                std::lock_guard<std::mutex> lock(mutex);
                if (id == expected) id.clear();
            }
        } guard{stateMutex_, busyProviderId_, descriptor.id};

        auto addResult = hooks_.runProcess(*binary, descriptor.addArguments, 15, opGen);
        if (addResult.cancelled || cancelGeneration_->load() != opGen) {
            return agentConnectorsActionReply(
                "cancelled", AppStrings::TextUtf8(StringId::AgentConnectionCancelled));
        }
        if (!addResult.timedOut && addResult.exitCode != 0 && !descriptor.removeArguments.empty() &&
            !(descriptor.id == "gemini_cli" && addResult.exitCode == 41)) {
            (void)hooks_.runProcess(*binary, descriptor.removeArguments, 15, opGen);
            if (cancelGeneration_->load() != opGen) {
                return agentConnectorsActionReply(
                    "cancelled", AppStrings::TextUtf8(StringId::AgentConnectionCancelled));
            }
            addResult = hooks_.runProcess(*binary, descriptor.addArguments, 15, opGen);
            if (addResult.cancelled || cancelGeneration_->load() != opGen) {
                return agentConnectorsActionReply(
                    "cancelled", AppStrings::TextUtf8(StringId::AgentConnectionCancelled));
            }
        }
        bool addedViaFallback = false;
        if ((addResult.timedOut || addResult.exitCode != 0) && descriptor.id == "gemini_cli") {
            const auto settingsPath = hooks_.geminiSettingsPath();
            if (!settingsPath.empty() && upsertGeminiSettingsFile(settingsPath, mcpEndpointUrl_)) {
                addedViaFallback = true;
            }
        }
        if (!addedViaFallback && (addResult.timedOut || addResult.exitCode != 0)) {
            return agentConnectorsActionReply(
                "error",
                AppStrings::FormatUtf8(StringId::AgentCliAddFailed, {descriptor.displayName}));
        }
        return agentConnectorsActionReply(
            "configured",
            AppStrings::FormatUtf8(
                StringId::AgentCliConfiguredFollowup,
                {descriptor.displayName, descriptor.manualFollowupCommand}),
            descriptor.manualFollowupCommand);
    }
    case AgentConnectorKind::jsonConfigFile: {
        const auto configPath = hooks_.antigravityConfigPath();
        if (configPath.empty() || !upsertAntigravityConfigFile(configPath, mcpEndpointUrl_)) {
            return agentConnectorsActionReply(
                "error",
                AppStrings::FormatUtf8(StringId::AgentJsonUpdateFailed, {descriptor.displayName}));
        }
        return agentConnectorsActionReply(
            "configured",
            AppStrings::FormatUtf8(StringId::AgentJsonUpdatedRestart, {descriptor.displayName}));
    }
    }
    return agentConnectorsActionReply("error", AppStrings::TextUtf8(StringId::AgentUnknownApp));
}

std::string AgentConnectorsService::disconnectLocalProvider(const AgentConnectorDescriptor& descriptor) {
    using NativeSettingsBridge::agentConnectorsActionReply;
    switch (descriptor.kind) {
    case AgentConnectorKind::cliAddAndLogin:
    case AgentConnectorKind::cliAddBuiltInLogin:
    case AgentConnectorKind::cliAddOnly: {
        const auto binary = hooks_.findCliBinary(descriptor.binaryName);
        if (!binary) {
            return agentConnectorsActionReply(
                "not_installed", AppStrings::FormatUtf8(StringId::AgentAppNotFoundShort, {descriptor.displayName}));
        }
        if (!descriptor.logoutArguments.empty()) {
            (void)hooks_.runProcess(*binary, descriptor.logoutArguments, 15, std::nullopt);
        }
        const auto result = hooks_.runProcess(*binary, descriptor.removeArguments, 15, std::nullopt);
        bool ok = !result.timedOut && result.exitCode == 0;
        if (!ok && descriptor.id == "gemini_cli") {
            const auto settingsPath = hooks_.geminiSettingsPath();
            if (!settingsPath.empty() && removeGeminiSettingsFile(settingsPath)) {
                ok = true;
            }
        }
        return agentConnectorsActionReply(
            ok ? "disconnected" : "error",
            ok
                ? AppStrings::FormatUtf8(StringId::AgentLocalConfigRemoved, {descriptor.displayName})
                : AppStrings::FormatUtf8(StringId::AgentLocalConfigRemoveFailed, {descriptor.displayName}));
    }
    case AgentConnectorKind::jsonConfigFile: {
        const auto configPath = hooks_.antigravityConfigPath();
        const bool removed = !configPath.empty() && removeAntigravityConfigFile(configPath);
        return agentConnectorsActionReply(
            removed ? "disconnected" : "error",
            removed
                ? AppStrings::FormatUtf8(StringId::AgentJsonRemoved, {descriptor.displayName})
                : AppStrings::FormatUtf8(StringId::AgentJsonRemoveFailed, {descriptor.displayName}));
    }
    case AgentConnectorKind::catalogLink:
    case AgentConnectorKind::ideDeeplink:
        return agentConnectorsActionReply("error", AppStrings::TextUtf8(StringId::AgentLocalCleanupNotNeeded));
    }
    return agentConnectorsActionReply("error", AppStrings::TextUtf8(StringId::AgentUnknownApp));
}

std::string AgentConnectorsService::handle(const NativeSettingsBridge::AgentConnectorRequest& request) {
    using NativeSettingsBridge::AgentConnectorAction;
    if (request.action == AgentConnectorAction::detect) {
        return NativeSettingsBridge::agentConnectorsDetectReply(detectProviders());
    }
    if (request.action == AgentConnectorAction::cancel) {
        cancelActive();
        return NativeSettingsBridge::agentConnectorsActionReply(
            "cancelled", AppStrings::TextUtf8(StringId::AgentConnectionCancelled));
    }
    const auto it = std::find_if(descriptors_.begin(), descriptors_.end(),
        [&](const AgentConnectorDescriptor& item) { return item.id == request.provider; });
    if (it == descriptors_.end()) {
        return NativeSettingsBridge::agentConnectorsActionReply(
            "error", AppStrings::TextUtf8(StringId::AgentUnknownApp));
    }
    if (request.action == AgentConnectorAction::connect) {
        return connectProvider(*it);
    }
    if (request.action == AgentConnectorAction::openApp) {
        if (it->id == "antigravity") {
            const bool opened = hooks_.openAntigravityApp && hooks_.openAntigravityApp();
            return NativeSettingsBridge::agentConnectorsActionReply(
                opened ? "opened" : "error",
                opened
                    ? AppStrings::FormatUtf8(StringId::AgentAppOpened, {it->displayName})
                    : AppStrings::FormatUtf8(StringId::AgentAppOpenFailed, {it->displayName}));
        }
        return NativeSettingsBridge::agentConnectorsActionReply(
            "error", AppStrings::TextUtf8(StringId::AgentUnknownApp));
    }
    return disconnectLocalProvider(*it);
}

void AgentConnectorsService::cancelActive() noexcept {
    try {
        {
            std::lock_guard<std::mutex> lock(stateMutex_);
            busyProviderId_.clear();
        }
        if (hooks_.cancelActiveProcess) hooks_.cancelActiveProcess();
    } catch (...) {}
}

} // namespace graf::windows
