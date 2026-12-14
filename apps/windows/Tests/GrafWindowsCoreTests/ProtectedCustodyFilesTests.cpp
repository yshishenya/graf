#include "../../RecApp/Storage/ProtectedCustodyFiles.h"
#include "../../RecApp/Storage/ProtectedCustodyMetadata.h"
#include "../../RecApp/Upload/DesktopUploadQueueService.h"
#include "../../RecApp/Storage/ProtectedCustodyPrimitives.h"
#include "../../RecApp/Storage/Sha256.h"
#ifdef _WIN32
#include "../../RecApp/Storage/ProtectedCustodyReader.h"
#include "../../RecApp/Storage/ProtectedCustodyWriter.h"
#include "../../RecApp/Storage/ProtectedPackedCustodyTree.h"
#include "../../RecApp/Recording/LocalRecordingPackage.h"
#include <mfapi.h>
#include <mfidl.h>
#include <windows.h>
#include <sddl.h>
#include <objbase.h>
#include <aclapi.h>
#include <bcrypt.h>
#include <winternl.h>
#include <winioctl.h>
#endif
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <cassert>
#include "../GeneratedRecordingFixtures.h"
#include <algorithm>
#include <fstream>
#include <string>
#include <cstdio>
#include <cstring>
#include <new>
#include <limits>
#include <thread>
#include <functional>
#include <array>
#include <chrono>
#include <system_error>
#include <cstdlib>
#include <exception>
#include <clocale>
#include <type_traits>

static_assert(std::is_same_v<decltype(std::declval<graf::windows::ProtectedCustodyStoreOwner&>().queryStoragePressure()),
    graf::windows::CustodyFileResult<unsigned>>);
#ifdef _MSC_VER
#include <crtdbg.h>
#endif

#ifdef _WIN32
// Executable-only allocation cuts, armed only around candidate, Birth or factory calls.
// No threads/sleeps or product hooks; ordinary std::allocator still allocates.
namespace {
struct QueueAllocationHook {
    bool active = false, hit = false;
    std::size_t calls = 0, failAt = 0, cancelAt = 0;
    std::atomic<bool>* cancellation = nullptr;
    const wchar_t* queueIdentity = nullptr;
    const wchar_t* bootstrapIdentity = nullptr;
    bool pureCodec = false; // Birth owns neither a native job nor queue identity leases.
};
thread_local QueueAllocationHook queueAllocation;
}
void* operator new(std::size_t bytes) {
    if (queueAllocation.active) {
        const auto ordinal = ++queueAllocation.calls;
        if (ordinal == queueAllocation.failAt || ordinal == queueAllocation.cancelAt) {
            queueAllocation.hit = true;
            if (!queueAllocation.pureCodec) {
                std::array<graf::windows::CustodyNativeJob, 3> remaining;
                for (const auto& job : remaining) assert(job);
                graf::windows::CustodyNativeJob overflow; assert(!overflow);
                for (const auto path : {queueAllocation.queueIdentity, queueAllocation.bootstrapIdentity}) {
                    const auto file = CreateFileW(path, GENERIC_WRITE,
                        FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr, OPEN_EXISTING, 0, nullptr);
                    assert(file == INVALID_HANDLE_VALUE && GetLastError() == ERROR_SHARING_VIOLATION);
                }
            }
            if (ordinal == queueAllocation.cancelAt) queueAllocation.cancellation->store(true);
            if (ordinal == queueAllocation.failAt) { queueAllocation.failAt = 0; throw std::bad_alloc(); }
        }
    }
    if (auto* memory = std::malloc(bytes ? bytes : 1)) return memory;
    throw std::bad_alloc();
}
void operator delete(void* memory) noexcept { std::free(memory); }
void operator delete(void* memory, std::size_t) noexcept { std::free(memory); }

// TU-local native failures compile the REAL file layer. No production fault knob.
namespace {
enum class FileFault { none, shortWrite, zeroWrite, write, flush, rename, renameCompletion, read, readFailed, identityMismatch, hashCreate, allocation, readAborted };
FileFault fileFault = FileFault::none;
unsigned flushOrdinal = 1, flushes = 0, writes = 0, reads = 0, hashCreates = 0;
unsigned opens = 0, renames = 0, searches = 0, diskChecks = 0, creates = 0;
bool attributeOnlyLocks = false;
std::function<void()> afterFlush, afterRename, afterRead;
HANDLE afterReadFile = INVALID_HANDLE_VALUE; // Borrowed only during the existing afterRead callback.
bool findFailure = false, nextFailure = false, diskOverride = false;
bool pressureAllocationOverride = false;
std::uint64_t pressureAllocation = 0;
DWORD nextFailureError = ERROR_ACCESS_DENIED;
HRESULT diskFailure = S_OK;
DISK_SPACE_INFORMATION diskInfo{};
// One cold-admission cut: remove only the generated child AFTER its appearance
// was observed by the real root search, before the coordinator can fall back.
const wchar_t* coldAbsencePattern = nullptr;
HANDLE coldAbsenceSearch = INVALID_HANDLE_VALUE;
bool coldAbsenceObserved = false;
std::function<void()> afterColdAbsenceClose;
void observeColdAbsence(HANDLE search, const WIN32_FIND_DATAW* data) {
    if (search != coldAbsenceSearch || search == INVALID_HANDLE_VALUE ||
        CompareStringOrdinal(data->cFileName, -1, L"package-missing", -1, TRUE) != CSTR_EQUAL) return;
    assert((data->dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) && !(data->dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT));
    coldAbsenceObserved = true;
}
HANDLE WINAPI fileTestFindFirstEx(LPCWSTR pattern, FINDEX_INFO_LEVELS level, LPVOID data,
    FINDEX_SEARCH_OPS operation, LPVOID filter, DWORD flags) {
    const auto search = FindFirstFileExW(pattern, level, data, operation, filter, flags);
    const auto error = GetLastError();
    if (coldAbsencePattern && CompareStringOrdinal(pattern, -1, coldAbsencePattern, -1, TRUE) == CSTR_EQUAL) {
        assert(search != INVALID_HANDLE_VALUE && coldAbsenceSearch == INVALID_HANDLE_VALUE);
        coldAbsenceSearch = search; observeColdAbsence(search, static_cast<const WIN32_FIND_DATAW*>(data));
    }
    SetLastError(error); return search;
}
BOOL WINAPI fileTestFindClose(HANDLE search) {
    const auto closed = FindClose(search); const auto error = GetLastError();
    if (search == coldAbsenceSearch && search != INVALID_HANDLE_VALUE) {
        assert(closed && coldAbsenceObserved && afterColdAbsenceClose);
        coldAbsenceSearch = INVALID_HANDLE_VALUE; coldAbsencePattern = nullptr;
        afterColdAbsenceClose();
    }
    SetLastError(error); return closed;
}
HANDLE WINAPI fileTestFindFirst(LPCWSTR pattern, LPWIN32_FIND_DATAW data) {
    ++searches;
    if (findFailure) { SetLastError(ERROR_ACCESS_DENIED); return INVALID_HANDLE_VALUE; }
    return FindFirstFileW(pattern, data);
}
BOOL WINAPI fileTestFindNext(HANDLE search, LPWIN32_FIND_DATAW data) {
    ++searches;
    if (findFailure || nextFailure) { SetLastError(nextFailure ? nextFailureError : ERROR_ACCESS_DENIED); return FALSE; }
    const auto found = FindNextFileW(search, data); const auto error = GetLastError();
    if (found) observeColdAbsence(search, data);
    SetLastError(error); return found;
}
BOOL WINAPI fileTestInformation(HANDLE file, FILE_INFO_BY_HANDLE_CLASS kind, LPVOID output, DWORD size) {
    const auto result = GetFileInformationByHandleEx(file, kind, output, size);
    if (result && pressureAllocationOverride && kind == FileStandardInfo) {
        wchar_t path[32768]{};
        const auto length = GetFinalPathNameByHandleW(file, path, 32768, FILE_NAME_NORMALIZED | VOLUME_NAME_DOS);
        assert(length && length < 32768);
        const std::wstring_view name(path, length);
        constexpr std::wstring_view suffix = L"store.id";
        auto& info = *static_cast<FILE_STANDARD_INFO*>(output);
        info.AllocationSize.QuadPart = name.size() >= suffix.size() && name.substr(name.size()-suffix.size()) == suffix ?
            static_cast<LONGLONG>(pressureAllocation) : 0;
    }
    return result;
}
HRESULT WINAPI fileTestDiskInfo(LPCWSTR root, DISK_SPACE_INFORMATION* info) {
    ++diskChecks;
    if (FAILED(diskFailure)) return diskFailure;
    if (diskOverride) { *info = diskInfo; return S_OK; }
    return GetDiskSpaceInformationW(root, info);
}
HANDLE WINAPI fileTestOpen(LPCWSTR path, DWORD access, DWORD share, LPSECURITY_ATTRIBUTES security,
    DWORD disposition, DWORD flags, HANDLE templateFile) {
    ++opens;
    if (disposition != OPEN_EXISTING) ++creates;
    if (attributeOnlyLocks && (flags & FILE_FLAG_BACKUP_SEMANTICS)) access &= ~FILE_LIST_DIRECTORY;
    return CreateFileW(path, access, share, security, disposition, flags, templateFile);
}
void inject(FileFault selected, unsigned ordinal = 1) {
    fileFault = selected; flushOrdinal = ordinal; flushes = writes = reads = hashCreates = 0;
    opens = renames = searches = diskChecks = creates = 0;
}
BOOL WINAPI fileTestWrite(HANDLE file, LPCVOID bytes, DWORD count, LPDWORD written, LPOVERLAPPED overlapped) {
    ++writes;
    PACL acl = nullptr; PSECURITY_DESCRIPTOR descriptor = nullptr;
    assert(GetSecurityInfo(file, SE_FILE_OBJECT, DACL_SECURITY_INFORMATION, nullptr, nullptr, &acl, nullptr, &descriptor) == ERROR_SUCCESS);
    SECURITY_DESCRIPTOR_CONTROL control{}; DWORD revision = 0;
    assert(acl && acl->AceCount == 1 && GetSecurityDescriptorControl(descriptor, &control, &revision) && (control & SE_DACL_PROTECTED));
    LocalFree(descriptor); // Proven at EACH content-write boundary, including identity creation.
    if (fileFault == FileFault::zeroWrite) { *written = 0; return TRUE; }
    if (fileFault == FileFault::write) { SetLastError(ERROR_WRITE_FAULT); return FALSE; }
    return WriteFile(file, bytes, fileFault == FileFault::shortWrite ? std::min<DWORD>(count, 7) : count, written, overlapped);
}
BOOL WINAPI fileTestFlush(HANDLE file) {
    ++flushes;
    if (fileFault == FileFault::flush && flushes == flushOrdinal) { SetLastError(ERROR_WRITE_FAULT); return FALSE; }
    const auto flushed = FlushFileBuffers(file);
    if (flushed && afterFlush) afterFlush();
    return flushed;
}
using NativeRename = NTSTATUS (NTAPI*)(HANDLE, PIO_STATUS_BLOCK, PVOID, ULONG, FILE_INFORMATION_CLASS);
NTSTATUS NTAPI fileTestRename(HANDLE file, PIO_STATUS_BLOCK io, PVOID info, ULONG size, FILE_INFORMATION_CLASS kind) {
    const bool rename = static_cast<unsigned>(kind) == 10;
    assert(rename || static_cast<unsigned>(kind) == 64);
    if (rename) {
        ++renames;
        if (fileFault == FileFault::rename) { io->Status = static_cast<NTSTATUS>(0xC0000022UL); return io->Status; }
    }
    const auto procedure = GetProcAddress(GetModuleHandleW(L"ntdll.dll"), "NtSetInformationFile"); assert(procedure);
    NativeRename real = nullptr; static_assert(sizeof(real) == sizeof(procedure));
    std::memcpy(&real, &procedure, sizeof(real));
    const auto result = real(file, io, info, size, kind);
    if (rename && result == 0 && afterRename) afterRename();
    if (rename && fileFault == FileFault::renameCompletion && result == 0) io->Status = static_cast<NTSTATUS>(0xC0000022UL);
    return result;
}
FARPROC WINAPI fileTestProcedure(HMODULE module, LPCSTR name) {
    if (std::strcmp(name, "NtSetInformationFile") != 0) return GetProcAddress(module, name);
    const NativeRename test = fileTestRename; FARPROC procedure = nullptr;
    static_assert(sizeof(procedure) == sizeof(test)); std::memcpy(&procedure, &test, sizeof(test)); return procedure;
}
BOOL WINAPI fileTestRead(HANDLE file, LPVOID bytes, DWORD count, LPDWORD got, LPOVERLAPPED overlapped) {
    ++reads;
    if (fileFault == FileFault::read) { *got = 0; return TRUE; }
    if ((fileFault == FileFault::readFailed || fileFault == FileFault::readAborted) && reads == flushOrdinal) {
        SetLastError(fileFault == FileFault::readAborted ? ERROR_OPERATION_ABORTED : ERROR_READ_FAULT); return FALSE;
    }
    const auto result = ReadFile(file, bytes, count, got, overlapped);
    if (result && fileFault == FileFault::identityMismatch && reads == flushOrdinal && count == 16 && *got == 16)
        static_cast<PUCHAR>(bytes)[0] ^= 1; // Different observed store IDs, without weakening native leases.
    if (result && afterRead) {
        const auto previous = afterReadFile; afterReadFile = file;
        afterRead(); afterReadFile = previous;
    }
    return result;
}
NTSTATUS WINAPI fileTestHashCreate(BCRYPT_ALG_HANDLE algorithm, BCRYPT_HASH_HANDLE* hash,
    PUCHAR object, ULONG objectBytes, PUCHAR secret, ULONG secretBytes, ULONG flags) {
    ++hashCreates;
    assert(algorithm == BCRYPT_SHA256_ALG_HANDLE);
    if (fileFault == FileFault::allocation && hashCreates == flushOrdinal) throw std::bad_alloc();
    if (fileFault == FileFault::hashCreate && hashCreates == flushOrdinal) return static_cast<NTSTATUS>(0xC0000001UL);
    return BCryptCreateHash(algorithm, hash, object, objectBytes, secret, secretBytes, flags);
}
}
#define BCryptCreateHash fileTestHashCreate
#include "../../RecApp/Storage/Sha256.cpp"
#undef BCryptCreateHash
#define WriteFile fileTestWrite
#define FlushFileBuffers fileTestFlush
#define GetProcAddress fileTestProcedure
#define CreateFileW fileTestOpen
#define ReadFile fileTestRead
#define FindFirstFileW fileTestFindFirst
#define FindFirstFileExW fileTestFindFirstEx
#define FindClose fileTestFindClose
#define FindNextFileW fileTestFindNext
#define GetDiskSpaceInformationW fileTestDiskInfo
#define GetFileInformationByHandleEx fileTestInformation
#include "../../RecApp/Storage/ProtectedCustodyFiles.cpp"
#undef WriteFile
#undef FlushFileBuffers
#undef GetProcAddress
#undef CreateFileW
#undef ReadFile
#undef FindFirstFileW
#undef FindFirstFileExW
#undef FindClose
#undef FindNextFileW
#undef GetDiskSpaceInformationW
#undef GetFileInformationByHandleEx
#endif

#ifdef _WIN32
namespace graf::windows {
struct ProtectedUploadQueueValueTestPeer {
    static auto decode(std::string_view json, const std::atomic<bool>* cancellation) {
        return ProtectedUploadQueueValue::decode(json, cancellation);
    }
};
struct ProtectedCustodyMigrationTestPeer {
    static auto pressureGroup(ProtectedCustodyStoreOwner& owner, std::uint64_t peak) {
        return owner.queue_->checkWriteReserve(peak, 0);
    }
};
}
#endif
using namespace graf::windows;
namespace {
#ifdef _WIN32
struct Fixture {
    std::filesystem::path root;
    PSECURITY_DESCRIPTOR descriptor = nullptr;
    SECURITY_ATTRIBUTES security{sizeof(SECURITY_ATTRIBUTES), nullptr, FALSE};
    CustodyContext context{{}, {}, CustodyRole::queue};
    std::wstring roleDirectory;
    bool service;
    Fixture(CustodyRole role = CustodyRole::queue, std::wstring directory = L"queue")
        : roleDirectory(std::move(directory)), service(role == CustodyRole::queue || role == CustodyRole::bootstrap || role == CustodyRole::migrationIntent) {
        context.role = role;
        HANDLE token = nullptr; assert(OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &token));
        DWORD size = 0; GetTokenInformation(token, TokenUser, nullptr, 0, &size);
        std::vector<std::uint8_t> bytes(size);
        assert(GetTokenInformation(token, TokenUser, bytes.data(), size, &size)); CloseHandle(token);
        LPWSTR sid = nullptr; assert(ConvertSidToStringSidW(reinterpret_cast<TOKEN_USER*>(bytes.data())->User.Sid, &sid));
        const auto sddl = std::wstring(L"D:P(A;OICI;FA;;;") + sid + L")"; LocalFree(sid);
        assert(ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl.c_str(), SDDL_REVISION_1, &descriptor, nullptr));
        security.lpSecurityDescriptor = descriptor;
        wchar_t temporary[MAX_PATH]{}; assert(GetTempPathW(MAX_PATH, temporary));
        // GetTempPath can contain 8.3 aliases; use the actual long namespace for
        // this fixture. Product IO must not waive actual-handle path comparison.
        wchar_t longTemporary[MAX_PATH]{}; assert(GetLongPathNameW(temporary, longTemporary, MAX_PATH));
        GUID id{}; assert(CoCreateGuid(&id) == S_OK); wchar_t text[40]{}; assert(StringFromGUID2(id, text, 40));
        root = std::filesystem::path(longTemporary) / (std::wstring(L"graf-custody-files-") + text);
        assert(CreateDirectoryW(root.c_str(), &security));
        assert(CreateDirectoryW((root / L".custody-v1").c_str(), &security));
        context.storeId[0] = 7; context.objectId[15] = 9;
        write(root / L".custody-v1" / L"store.id", CustodyBytes(context.storeId.begin(), context.storeId.end()));
        if (!service) assert(CreateDirectoryW((root / L"package-a").c_str(), &security));
    }
    void write(const std::filesystem::path& path, const CustodyBytes& bytes) {
        const auto file = CreateFileW(path.c_str(), GENERIC_WRITE, 0, &security, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, nullptr);
        assert(file != INVALID_HANDLE_VALUE); DWORD written = 0;
        assert(WriteFile(file, bytes.data(), static_cast<DWORD>(bytes.size()), &written, nullptr) && written == bytes.size());
        assert(FlushFileBuffers(file)); CloseHandle(file);
    }
    ~Fixture() {
        // Only the generated synthetic fixture, after all object handles close.
        std::error_code error; std::filesystem::remove_all(root, error); assert(!error);
        LocalFree(descriptor);
    }
    std::filesystem::path object() const { return (service ? root : root / L"package-a") / L".custody-v1" / roleDirectory; }
    auto open(CustodyFileAccess access) { return ProtectedCustodyFiles::open(root, service ? "" : "package-a", context, access); }
};
void publish(Fixture& fixture, ProtectedCustodyFiles& files, unsigned slot, const CustodyIndex& index) {
    const auto cipher = ProtectedCustodyCodec::sealIndex(fixture.context, slot, index); assert(cipher.ok());
    assert(files.publishIndex(slot, *cipher.value).state == CustodyPublishState::published);
}
auto writerIoCounts() {
    return std::array<unsigned, 8>{writes, reads, flushes, hashCreates, opens, renames, searches, diskChecks};
}
auto writerArtifacts(const Fixture& fixture) {
    std::vector<std::pair<std::filesystem::path, std::uintmax_t>> artifacts;
    for (const auto& entry : std::filesystem::directory_iterator(fixture.object()))
        artifacts.emplace_back(entry.path(), entry.file_size());
    std::sort(artifacts.begin(), artifacts.end());
    return artifacts;
}
void assertStickyWriter(ProtectedCustodyWriter& writer, const CustodyWriterCommit& failed) {
    const auto calls = writerIoCounts();
    const auto owned = CustodyOwnedMemory::usedBytes();
    const auto length = writer.size(), generation = writer.generation();
    for (unsigned attempt = 0; attempt < 2; ++attempt) {
        std::uint8_t output = 0xee;
        const std::uint8_t input = 9;
        const auto written = writer.writeAt(0, &input, 1);
        const auto resized = writer.setSize(length + 1);
        const auto read = writer.readAt(0, &output, 1);
        assert(!written.ok() && written.error == CustodyFileError::writerFailed);
        assert(!resized.ok() && resized.error == CustodyFileError::writerFailed);
        assert(!read.ok() && read.error == CustodyFileError::writerFailed && output == 0xee);
        const auto repeated = writer.checkpoint();
        assert(repeated.state == failed.state && repeated.error == CustodyFileError::writerFailed);
        assert(repeated.baseGeneration == failed.baseGeneration && repeated.targetGeneration == failed.targetGeneration);
        assert(repeated.nativeError == failed.nativeError);
        assert(writer.size() == length && writer.generation() == generation);
        assert(writerIoCounts() == calls && CustodyOwnedMemory::usedBytes() == owned);
    }
}
void protectedMediaWriterRegressions() {
    const auto before = CustodyOwnedMemory::usedBytes();
    const auto block = ProtectedCustodyCodec::blockBytes;
    auto cancelled = std::make_shared<std::atomic<bool>>(false);
    const std::uint8_t byte = 7;
    for (const auto fault : {FileFault::flush, FileFault::hashCreate, FileFault::renameCompletion}) {
        Fixture fixture(CustodyRole::media, L"media");
        auto opened = ProtectedCustodyWriter::open(fixture.root, "package-a", fixture.context, 0, cancelled); assert(opened.ok());
        auto& writer = **opened.value;
        assert(writer.writeAt(0, &byte, 1).ok());
        inject(fault);
        const auto failed = writer.checkpoint();
        assert(failed.state == (fault == FileFault::renameCompletion ? CustodyCommitState::ambiguous : CustodyCommitState::notCommitted));
        assert(failed.error == (fault == FileFault::hashCreate ? CustodyFileError::hashFailed : CustodyFileError::ioFailed));
        assert(failed.baseGeneration == 0 && failed.targetGeneration == 1 && writer.generation() == 0);
        assert(renames == (fault == FileFault::renameCompletion ? 1U : 0U));
        if (fault == FileFault::renameCompletion) assert(std::filesystem::exists(fixture.object() / L"index.0"));
        if (fault != FileFault::hashCreate) assert(std::filesystem::exists(fixture.object() / L"block.0.1"));
        const auto artifacts = writerArtifacts(fixture);
        inject(FileFault::none);
        assertStickyWriter(writer, failed);
        assert(writerArtifacts(fixture) == artifacts);
        assert(!fixture.open(CustodyFileAccess::writeExisting).ok());
        opened.value->reset();
        assert(CustodyOwnedMemory::usedBytes() == before);
        auto released = fixture.open(CustodyFileAccess::writeExisting); assert(released.ok());
    }
    for (const unsigned ordinal : {1U, 2U}) {
        Fixture fixture(CustodyRole::media, L"media");
        auto opened = ProtectedCustodyWriter::open(fixture.root, "package-a", fixture.context, 0, cancelled); assert(opened.ok());
        auto& writer = **opened.value;
        assert(writer.writeAt(0, &byte, 1).ok());
        inject(FileFault::none);
        afterRename = [ordinal] { inject(FileFault::readFailed, ordinal); };
        const auto failed = writer.checkpoint();
        afterRename = {};
        assert(reads == ordinal && failed.state == CustodyCommitState::ambiguous);
        assert(failed.error == CustodyFileError::ioFailed && failed.nativeError == ERROR_READ_FAULT);
        assert(failed.baseGeneration == 0 && failed.targetGeneration == 1 && writer.generation() == 0);
        assert(std::filesystem::exists(fixture.object() / L"index.0"));
        assert(std::filesystem::exists(fixture.object() / L"block.0.1"));
        const auto artifacts = writerArtifacts(fixture);
        inject(FileFault::none);
        assertStickyWriter(writer, failed);
        assert(writerArtifacts(fixture) == artifacts);
        assert(!fixture.open(CustodyFileAccess::writeExisting).ok());
        opened.value->reset();
        auto released = fixture.open(CustodyFileAccess::readExisting); assert(released.ok());
        auto recovered = (*released.value)->readValidatedSnapshot();
        assert(recovered.ok() && recovered.value->state == CustodySnapshotState::verified && recovered.value->index.generation == 1);
    }
    {
        Fixture fixture(CustodyRole::media, L"media");
        auto opened = ProtectedCustodyWriter::open(fixture.root, "package-a", fixture.context, 0, cancelled); assert(opened.ok());
        auto& writer = **opened.value;
        assert(writer.writeAt(0, &byte, 1).ok() && writer.checkpoint().state == CustodyCommitState::committed);
        const auto previous = writerArtifacts(fixture);
        const std::uint8_t replacement = 8;
        assert(writer.writeAt(0, &replacement, 1).ok());
        inject(FileFault::none);
        afterFlush = [&] { cancelled->store(true); };
        const auto failed = writer.checkpoint();
        afterFlush = {}; cancelled->store(false);
        assert(failed.state == CustodyCommitState::notCommitted && failed.nativeError == ERROR_OPERATION_ABORTED);
        assert(failed.error == CustodyFileError::writerFailed && failed.baseGeneration == 1 && failed.targetGeneration == 2);
        assert(writer.generation() == 1 && writes == 1 && flushes == 1 && renames == 0);
        assert(!std::filesystem::exists(fixture.object() / L"index.1"));
        const auto artifacts = writerArtifacts(fixture);
        for (const auto& artifact : previous) assert(std::find(artifacts.begin(), artifacts.end(), artifact) != artifacts.end());
        assertStickyWriter(writer, failed);
        assert(writerArtifacts(fixture) == artifacts);
        assert(!fixture.open(CustodyFileAccess::writeExisting).ok());
        opened.value->reset();
        auto reader = openProtectedCustodyReader(fixture.root, "package-a", fixture.context, cancelled); assert(reader.ok());
        std::uint8_t output = 0; ULONG got = 0;
        assert(reader.value->stream->Read(&output, 1, &got) == S_OK && got == 1 && output == byte);
    }
    for (unsigned operation = 0; operation < 3; ++operation) {
        Fixture fixture(CustodyRole::media, L"media");
        auto opened = ProtectedCustodyWriter::open(fixture.root, "package-a", fixture.context, 0, cancelled); assert(opened.ok());
        auto& writer = **opened.value;
        const auto limit = ProtectedCustodyCodec::logicalLimit(fixture.context.role);
        const std::uint8_t bytes[]{1, 2};
        inject(FileFault::none);
        const auto owned = CustodyOwnedMemory::usedBytes();
        const auto calls = writerIoCounts();
        const auto denied = operation == 0 ? writer.setSize(limit + 1)
            : writer.writeAt(operation == 1 ? limit - 1 : UINT64_MAX, bytes, sizeof(bytes));
        assert(!denied.ok() && denied.error == CustodyFileError::invalidInput);
        assert(writerIoCounts() == calls && CustodyOwnedMemory::usedBytes() == owned);
        assert(writer.size() == 0 && writer.generation() == 0);
        const auto failed = writer.checkpoint();
        assert(failed.state == CustodyCommitState::notCommitted && failed.error == CustodyFileError::writerFailed);
        assert(failed.baseGeneration == 0 && failed.targetGeneration == 0);
        assertStickyWriter(writer, failed);
    }
    for (unsigned operation = 0; operation < 3; ++operation) {
        Fixture fixture(CustodyRole::media, L"media");
        auto opened = ProtectedCustodyWriter::open(fixture.root, "package-a", fixture.context, 0, cancelled); assert(opened.ok());
        auto& writer = **opened.value;
        assert(writer.setSize(1).ok());
        if (operation != 0) assert(writer.writeAt(0, &byte, 1).ok());
        const auto ownerBytes = CustodyOwnedMemory::usedBytes() - before;
        {
            CustodyBytes reservation;
            reservation.reserve(CustodyOwnedMemory::limit - CustodyOwnedMemory::usedBytes());
            assert(CustodyOwnedMemory::usedBytes() == CustodyOwnedMemory::limit);
            inject(FileFault::none);
            CustodyWriterCommit failed;
            if (operation == 2) {
                failed = writer.checkpoint();
                assert(failed.state == CustodyCommitState::notCommitted && failed.error == CustodyFileError::allocationFailed);
                assert(failed.baseGeneration == 0 && failed.targetGeneration == 1);
            } else {
                const auto denied = operation == 0 ? writer.writeAt(0, &byte, 1) : writer.setSize(2ULL * block);
                assert(!denied.ok() && denied.error == CustodyFileError::allocationFailed);
                failed = writer.checkpoint();
                assert(failed.state == CustodyCommitState::notCommitted && failed.error == CustodyFileError::writerFailed);
                assert(failed.baseGeneration == 0 && failed.targetGeneration == 0);
            }
            assert(writes == 0 && flushes == 0 && renames == 0 && writer.generation() == 0 && writer.size() == 1);
            assertStickyWriter(writer, failed);
            assert(CustodyOwnedMemory::usedBytes() == CustodyOwnedMemory::limit);
            opened.value->reset();
            assert(CustodyOwnedMemory::usedBytes() == CustodyOwnedMemory::limit - ownerBytes);
        } // Release pressure and its Debug proxy before checking the baseline.
        assert(CustodyOwnedMemory::usedBytes() == before);
    }
    {
        Fixture fixture(CustodyRole::media, L"media");
        const CustodyBytes original(block + 3, 0x73);
        auto first = ProtectedCustodyWriter::open(fixture.root, "package-a", fixture.context, 0, cancelled); assert(first.ok());
        assert((*first.value)->writeAt(0, original.data(), original.size()).ok());
        assert((*first.value)->checkpoint().state == CustodyCommitState::committed);
        auto retained = openProtectedCustodyReader(fixture.root, "package-a", fixture.context, cancelled); assert(retained.ok());
        first.value->reset();
        auto next = ProtectedCustodyWriter::open(fixture.root, "package-a", fixture.context, 1, cancelled); assert(next.ok());
        assert((*next.value)->generation() == 1);
        const std::uint8_t header[]{1, 2, 3}, tail[]{8, 9};
        assert((*next.value)->writeAt(0, header, sizeof(header)).ok());
        assert((*next.value)->writeAt(block + 1, tail, sizeof(tail)).ok());
        const auto committed = (*next.value)->checkpoint();
        assert(committed.state == CustodyCommitState::committed && committed.baseGeneration == 1 && committed.targetGeneration == 2);
        assert((*next.value)->generation() == 2);
        CustodyBytes oldBytes(original.size()); ULONG got = 0;
        assert(retained.value->stream->Read(oldBytes.data(), static_cast<ULONG>(oldBytes.size()), &got) == S_OK);
        assert(got == oldBytes.size() && oldBytes == original);
        next.value->reset();
        inject(FileFault::none);
        const auto owned = CustodyOwnedMemory::usedBytes();
        const auto stale = ProtectedCustodyWriter::open(fixture.root, "package-a", fixture.context, 1, cancelled);
        assert(!stale.ok() && stale.error == CustodyFileError::conflict && writes == 0 && flushes == 0 && renames == 0);
        assert(CustodyOwnedMemory::usedBytes() == owned);
        auto current = ProtectedCustodyWriter::open(fixture.root, "package-a", fixture.context, 2, cancelled); assert(current.ok());
        CustodyBytes latest(original.size());
        auto read = (*current.value)->readAt(0, latest.data(), latest.size());
        assert(read.ok() && *read.value == latest.size());
        assert(std::equal(std::begin(header), std::end(header), latest.begin()));
        assert(latest[block] == 0x73 && latest[block + 1] == 8 && latest[block + 2] == 9);
    }
    inject(FileFault::none);
    assert(CustodyOwnedMemory::usedBytes() == before);
}
const char* writerProbeErrorName(CustodyFileError error) {
    switch (error) {
    case CustodyFileError::none: return "none";
    case CustodyFileError::unsupportedPlatform: return "unsupportedPlatform";
    case CustodyFileError::invalidInput: return "invalidInput";
    case CustodyFileError::unsafePath: return "unsafePath";
    case CustodyFileError::unsafeFile: return "unsafeFile";
    case CustodyFileError::identityMismatch: return "identityMismatch";
    case CustodyFileError::ioFailed: return "ioFailed";
    case CustodyFileError::invalidContent: return "invalidContent";
    case CustodyFileError::conflict: return "conflict";
    case CustodyFileError::writerFailed: return "writerFailed";
    case CustodyFileError::allocationFailed: return "allocationFailed";
    case CustodyFileError::hashFailed: return "hashFailed";
    case CustodyFileError::protectionFailed: return "protectionFailed";
    case CustodyFileError::recoveryRequired: return "recoveryRequired";
    }
    return "unknown";
}
int writerThroughputProbe(bool extended) {
    constexpr std::uint64_t mebibyte = 1024 * 1024;
    const std::uint64_t maximum = (extended ? 64 : 16) * mebibyte;
    constexpr auto block = ProtectedCustodyCodec::blockBytes;
    const auto before = CustodyOwnedMemory::usedBytes();
    std::array<unsigned, static_cast<std::size_t>(CustodyFileError::recoveryRequired) + 1> failures{};
    unsigned committed = 0, notCommitted = 0, ambiguous = 0;
    const auto fail = [&](const char* stage, CustodyFileError error, std::uint32_t native, std::uint64_t offset) {
        ++failures[static_cast<std::size_t>(error)];
        std::printf("writer-throughput failure stage=%s error=%s native=%u offset=%llu owned_bytes=%zu\n",
            stage, writerProbeErrorName(error), native, static_cast<unsigned long long>(offset), CustodyOwnedMemory::usedBytes());
        return 1;
    };
    const auto run = [&]() -> int {
        inject(FileFault::none);
        Fixture fixture(CustodyRole::canonical, L"canonical");
        auto cancellation = std::make_shared<std::atomic<bool>>(false);
        auto opened = ProtectedCustodyWriter::open(fixture.root, "package-a", fixture.context, 0, cancellation);
        if (!opened.ok()) return fail("open", opened.error, opened.nativeError, 0);
        auto& writer = **opened.value;
        CustodyBytes synthetic(block);
        for (std::size_t position = 0; position < synthetic.size(); ++position)
            synthetic[position] = static_cast<std::uint8_t>((position * 37 + 0x6d) & 0xff);
        std::printf("writer-throughput synthetic_only=1 role=canonical block_bytes=%u maximum_bytes=%llu "
            "elapsed_scope=sequential_writes checkpoint_timing=writeAt_including_automatic_checkpoint owned_before_bytes=%zu\n",
            block, static_cast<unsigned long long>(maximum), before);
        const auto started = std::chrono::steady_clock::now();
        const auto initialReads = reads, initialHashes = hashCreates;
        std::uint64_t milestone = mebibyte;
        for (std::uint64_t offset = 0; offset < maximum; offset += block) {
            const auto sequence = offset / block;
            for (unsigned position = 0; position < 8; ++position)
                synthetic[position] = static_cast<std::uint8_t>(sequence >> (position * 8));
            const auto checkpointStarted = std::chrono::steady_clock::now();
            const auto written = writer.writeAt(offset, synthetic.data(), synthetic.size());
            const auto checkpointFinished = std::chrono::steady_clock::now();
            if (!written.ok()) {
                const auto terminal = writer.checkpoint();
                if (terminal.state == CustodyCommitState::ambiguous) ++ambiguous;
                else if (terminal.state == CustodyCommitState::notCommitted) ++notCommitted;
                else ++committed;
                return fail("writeAt", written.error, written.nativeError, offset);
            }
            if (*written.value != block || writer.size() != offset + block || writer.generation() != sequence + 1)
                return fail("checkpointInvariant", CustodyFileError::conflict, 0, offset);
            ++committed;
            if (offset + block == milestone) {
                const auto elapsed = std::chrono::duration<double, std::milli>(checkpointFinished - started).count();
                const auto lastCheckpoint = std::chrono::duration<double, std::milli>(checkpointFinished - checkpointStarted).count();
                std::printf("writer-throughput mib=%llu cumulative_elapsed_ms=%.3f last_write_checkpoint_ms=%.3f "
                    "generation=%llu committed=%u owned_bytes=%zu cumulative_native_reads=%u cumulative_native_hash_creates=%u\n",
                    static_cast<unsigned long long>(milestone / mebibyte), elapsed, lastCheckpoint,
                    static_cast<unsigned long long>(writer.generation()), committed, CustodyOwnedMemory::usedBytes(),
                    reads - initialReads, hashCreates - initialHashes);
                std::fflush(stdout);
                milestone *= 2;
            }
        }
        return 0;
    };
    int status = 0;
    try { status = run(); }
    catch (const std::bad_alloc&) { status = fail("allocation", CustodyFileError::allocationFailed, 0, 0); }
    catch (const std::system_error& error) {
        status = fail("filesystem", CustodyFileError::ioFailed, static_cast<std::uint32_t>(error.code().value()), 0);
    }
    if (CustodyOwnedMemory::usedBytes() != before) status = fail("ownerRelease", CustodyFileError::allocationFailed, 0, maximum);
    std::printf("writer-throughput summary committed=%u notCommitted=%u ambiguous=%u owned_after_release_bytes=%zu status=%d\n",
        committed, notCommitted, ambiguous, CustodyOwnedMemory::usedBytes(), status);
    for (std::size_t index = 1; index < failures.size(); ++index)
        std::printf("writer-throughput failure_count error=%s count=%u\n", writerProbeErrorName(static_cast<CustodyFileError>(index)), failures[index]);
    return status;
}
void protectedMediaWriter() {
    const auto before = CustodyOwnedMemory::usedBytes();
    protectedMediaWriterRegressions();
    const auto block = ProtectedCustodyCodec::blockBytes;
    auto cancelled = std::make_shared<std::atomic<bool>>(false);
    for (const auto role : {CustodyRole::media, CustodyRole::playback}) {
        Fixture fixture(role, role == CustodyRole::media ? L"media" : L"playback");
        auto opened = ProtectedCustodyWriter::open(fixture.root, "package-a", fixture.context, 0, cancelled); assert(opened.ok());
        auto& writer = **opened.value;
        CustodyBytes original(block + 3, 0x73);
        assert(writer.writeAt(0, original.data(), original.size()).ok() && writer.generation() == 0);
        assert(writer.checkpoint().state == CustodyCommitState::committed && writer.generation() == 1);
        auto old = openProtectedCustodyReader(fixture.root, "package-a", fixture.context, cancelled); assert(old.ok());
        assert(writer.setSize(3ULL * block + 5).ok());
        CustodyBytes gap(block + 5, 0xff);
        auto read = writer.readAt(2ULL * block, gap.data(), gap.size());
        assert(read.ok() && *read.value == gap.size() && std::all_of(gap.begin(), gap.end(), [](auto b) { return b == 0; }));
        const std::uint8_t header[]{1, 2, 3};
        assert(writer.writeAt(0, header, 3).ok());
        assert(writer.checkpoint().state == CustodyCommitState::committed && writer.generation() == 2);
        assert(writer.setSize(block + 2).ok());
        assert(writer.checkpoint().state == CustodyCommitState::committed && writer.generation() == 3);
        CustodyBytes retained(original.size()); ULONG got = 0;
        assert(old.value->stream->Read(retained.data(), static_cast<ULONG>(retained.size()), &got) == S_OK && retained == original);
        opened.value->reset();
        auto files = fixture.open(CustodyFileAccess::readExisting); assert(files.ok());
        auto snapshot = (*files.value)->readValidatedSnapshot(); assert(snapshot.ok() && snapshot.value->index.logicalLength == block + 2);
        auto current = openProtectedCustodyReader(fixture.root, "package-a", fixture.context, cancelled); assert(current.ok());
        CustodyBytes value(block + 8, 0xff);
        assert(current.value->stream->Read(value.data(), static_cast<ULONG>(value.size()), &got) == S_FALSE && got == block + 2);
        assert(std::equal(std::begin(header), std::end(header), value.begin()) && value[block] == 0x73 && value[block + 1] == 0x73);
    }
    {
        Fixture fixture(CustodyRole::canonical, L"canonical");
        auto opened = ProtectedCustodyWriter::open(fixture.root, "package-a", fixture.context, 0, cancelled); assert(opened.ok());
        auto& writer = **opened.value;
        CustodyBytes bytes(block + 7, 0x5a);
        assert(writer.writeAt(0, bytes.data(), bytes.size()).ok() && writer.generation() == 1 && writer.size() == bytes.size());
        auto prefix = openProtectedCustodyReader(fixture.root, "package-a", fixture.context, cancelled); assert(prefix.ok());
        STATSTG stat{}; assert(prefix.value->stream->Stat(&stat, STATFLAG_NONAME) == S_OK && stat.cbSize.QuadPart == block);
        assert(writer.checkpoint().state == CustodyCommitState::committed && writer.generation() == 2);
        assert(writer.setSize(0).ok() && writer.checkpoint().state == CustodyCommitState::committed && writer.generation() == 3);
        assert(writer.readAt(UINT64_MAX, nullptr, 0).ok());
        assert(!writer.writeAt(UINT64_MAX, bytes.data(), 1).ok());
        assert(writer.checkpoint().error == CustodyFileError::writerFailed);
    }
    for (const auto fault : {FileFault::flush, FileFault::renameCompletion, FileFault::hashCreate}) {
        Fixture fixture(CustodyRole::media, L"media");
        auto opened = ProtectedCustodyWriter::open(fixture.root, "package-a", fixture.context, 0, cancelled); assert(opened.ok());
        const std::uint8_t byte = 7; assert((*opened.value)->writeAt(0, &byte, 1).ok());
        inject(fault);
        const auto commit = (*opened.value)->checkpoint();
        assert(commit.state != CustodyCommitState::committed && commit.error != CustodyFileError::none);
        inject(FileFault::none); const auto calls = writes;
        assert(!(*opened.value)->writeAt(0, &byte, 1).ok() && writes == calls);
        assert((*opened.value)->checkpoint().error == CustodyFileError::writerFailed && writes == calls);
        assert(!fixture.open(CustodyFileAccess::writeExisting).ok());
    }
    {
        Fixture fixture(CustodyRole::media, L"media");
        auto opened = ProtectedCustodyWriter::open(fixture.root, "package-a", fixture.context, 0, cancelled); assert(opened.ok());
        const std::uint8_t byte = 9; assert((*opened.value)->writeAt(0, &byte, 1).ok());
        afterRename = [&] { cancelled->store(true); };
        assert((*opened.value)->checkpoint().state == CustodyCommitState::committed);
        afterRename = {}; assert(!(*opened.value)->writeAt(0, &byte, 1).ok()); cancelled->store(false);
    }
    {
        std::vector<std::unique_ptr<Fixture>> fixtures;
        std::vector<std::unique_ptr<ProtectedCustodyWriter>> writers;
        const std::uint8_t byte = 4;
        for (unsigned i = 0; i < 5; ++i) {
            fixtures.emplace_back(new Fixture(CustodyRole::media, L"media"));
            auto opened = ProtectedCustodyWriter::open(fixtures.back()->root, "package-a", fixtures.back()->context, 0, cancelled); assert(opened.ok());
            writers.push_back(std::move(*opened.value));
            const auto result = writers.back()->writeAt(0, &byte, 1);
            assert(result.ok() == (i < 4));
        }
        Fixture queue;
        const auto calls = writes;
        assert(commitProtectedCustodyMetadata(queue.root, "", queue.context, 0, CustodyBytes{1}, cancelled).error == CustodyFileError::allocationFailed);
        assert(writes == calls); // Dirty admission is shared with metadata, before IO.
        writers.clear(); fixtures.clear();
        assert(commitProtectedCustodyMetadata(queue.root, "", queue.context, 0, CustodyBytes{1}, cancelled).state == CustodyCommitState::committed);
    }
    {
        Fixture fixture(CustodyRole::media, L"media");
        auto opened = ProtectedCustodyWriter::open(fixture.root, "package-a", fixture.context, 0, cancelled); assert(opened.ok());
        auto& writer = **opened.value;
        CustodyBytes expected;
        for (unsigned i = 0; i < 24; ++i) {
            if (i % 3 == 0) {
                const auto length = i % 6 == 0 ? 0 : (i % 4) * block + i + 1;
                assert(writer.setSize(length).ok()); expected.resize(length, 0);
            } else {
                const auto offset = (i % 3) * block + (i % 2 ? block - 3 : 11);
                const CustodyBytes part(7 + i, static_cast<std::uint8_t>(i));
                assert(writer.writeAt(offset, part.data(), part.size()).ok());
                if (offset + part.size() > expected.size()) expected.resize(offset + part.size(), 0);
                std::copy(part.begin(), part.end(), expected.begin() + offset);
            }
            CustodyBytes actual(expected.size() + 7, 0xee);
            auto read = writer.readAt(0, actual.data(), actual.size());
            assert(read.ok() && *read.value == expected.size() && std::equal(expected.begin(), expected.end(), actual.begin()));
            assert(actual.back() == 0xee);
            if (i % 4 == 3) assert(writer.checkpoint().state == CustodyCommitState::committed);
        }
        assert(writer.checkpoint().state == CustodyCommitState::committed);
        CustodyBytes output(expected.size(), 0xff);
        inject(FileFault::readFailed, 3); // First full DATA envelope takes two native reads; the next fails.
        auto read = writer.readAt(0, output.data(), output.size());
        assert(!read.ok() && read.nativeError == ERROR_READ_FAULT);
        assert(std::all_of(output.begin(), output.begin() + 2 * block, [](auto b) { return b == 0; }));
        assert(output[2 * block] == 0xff); // No partial-byte acknowledgment on failure.
        inject(FileFault::none);
        assert(writer.checkpoint().error == CustodyFileError::writerFailed);
    }
    {
        std::vector<std::unique_ptr<Fixture>> fixtures;
        std::vector<std::unique_ptr<ProtectedCustodyWriter>> writers;
        for (unsigned i = 0; i < 33; ++i) {
            fixtures.emplace_back(new Fixture(CustodyRole::media, L"media"));
            const auto calls = writes;
            auto opened = ProtectedCustodyWriter::open(fixtures.back()->root, "package-a", fixtures.back()->context, 0, cancelled);
            assert(opened.ok() == (i < 32));
            if (i < 32) writers.push_back(std::move(*opened.value));
            else assert(opened.error == CustodyFileError::allocationFailed && calls == writes);
        }
        assert(writers.front()->checkpoint().state == CustodyCommitState::committed);
        assert(openProtectedCustodyReader(fixtures.front()->root, "package-a", fixtures.front()->context, cancelled).error == CustodyFileError::allocationFailed);
        writers.clear(); fixtures.clear();
    }
    assert(CustodyOwnedMemory::usedBytes() == before);
}
void protectedMetadata() {
    const auto before = CustodyOwnedMemory::usedBytes();
    {
        Fixture fixture;
        auto cancellation = std::make_shared<std::atomic<bool>>(false);
        const CustodyBytes initial{1, 2, 3};
        std::optional<CustodyMetadataCommit> birth;
        birth.emplace(commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 0, initial, cancellation));
        assert(birth->state == CustodyCommitState::committed && birth->baseGeneration == 0 && birth->targetGeneration == 1);
        assert(birth->lease && birth->snapshot && birth->snapshot->index.generation == 1);
        for (unsigned slot = 0; slot < 2; ++slot) {
            auto cipher = birth->lease->readIndex(slot); assert(cipher.ok());
            auto index = ProtectedCustodyCodec::openIndex(fixture.context, slot, *cipher.value);
            assert(index.ok() && index.value->generation == 1 && index.value->logicalLength == initial.size());
        }
        auto held = fixture.open(CustodyFileAccess::writeExisting); assert(!held.ok());
        birth.reset();
        auto reader = openProtectedCustodyReader(fixture.root, "", fixture.context, cancellation); assert(reader.ok());
        CustodyBytes replacement(ProtectedCustodyCodec::blockBytes + 1, 0x71);
        std::optional<CustodyMetadataCommit> update;
        update.emplace(commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 1, replacement, cancellation));
        assert(update->state == CustodyCommitState::committed && update->targetGeneration == 2);
        assert(update->snapshot->index.entries.size() == 2);
        const auto lastVersion = update->snapshot->index.entries[0].version;
        std::array<std::uint8_t, 3> old{}; ULONG got = 0;
        assert(reader.value->stream->Read(old.data(), 3, &got) == S_OK && got == 3 && old[0] == 1 && old[2] == 3);
        update.reset();
        inject(FileFault::none);
        std::optional<CustodyMetadataCommit> stale;
        stale.emplace(commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 1, initial, cancellation));
        assert(stale->state == CustodyCommitState::notCommitted && stale->error == CustodyFileError::conflict && writes == 0);
        stale.reset();
        cancellation->store(true); inject(FileFault::none);
        auto cancelled = commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 2, initial, cancellation);
        assert(cancelled.state == CustodyCommitState::notCommitted && cancelled.nativeError == ERROR_OPERATION_ABORTED && writes == 0);
        cancellation->store(false);
        auto smaller = commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 2, initial, cancellation);
        assert(smaller.state == CustodyCommitState::committed && smaller.targetGeneration == 3);
        assert(smaller.snapshot->index.logicalLength == 3 && smaller.snapshot->index.entries.size() == 1);
        assert(smaller.snapshot->index.entries[0].version > lastVersion);
    }
    assert(CustodyOwnedMemory::usedBytes() == before);
    {
        Fixture fixture;
        auto cancelled = std::make_shared<std::atomic<bool>>(false);
        const CustodyBytes value{1, 2, 3};
        assert(commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 0, value, cancelled).state == CustodyCommitState::committed);
        afterFlush = [&] { cancelled->store(true); };
        {
            auto interrupted = commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 1, value, cancelled);
            assert(interrupted.state == CustodyCommitState::notCommitted && interrupted.nativeError == ERROR_OPERATION_ABORTED);
            assert(interrupted.lease && std::filesystem::exists(fixture.object() / L"block.0.2"));
        }
        afterFlush = {}; cancelled->store(false);
        auto retry = commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 1, value, cancelled);
        assert(retry.state == CustodyCommitState::committed && retry.snapshot->index.entries[0].version == 3);
        assert(std::filesystem::exists(fixture.object() / L"block.0.1") && std::filesystem::exists(fixture.object() / L"block.0.2"));
    }
    {
        Fixture fixture;
        auto cancelled = std::make_shared<std::atomic<bool>>(false);
        afterRename = [&] { cancelled->store(true); };
        auto birth = commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 0, CustodyBytes{5}, cancelled);
        afterRename = {};
        assert(cancelled->load() && birth.state == CustodyCommitState::committed && birth.snapshot->index.generation == 1);
        assert(birth.lease->readIndex(0).ok() && birth.lease->readIndex(1).ok());
    }
    {
        Fixture fixture;
        auto cancelled = std::make_shared<std::atomic<bool>>(false);
        unsigned published = 0;
        afterRename = [&] { if (++published == 1) inject(FileFault::hashCreate, 2); };
        {
            auto result = commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 0, CustodyBytes{7}, cancelled);
            afterRename = {}; inject(FileFault::none);
            assert(result.state == CustodyCommitState::ambiguous && result.error == CustodyFileError::hashFailed && !result.snapshot);
            assert(result.lease && result.lease->nextBlockVersion(0).error == CustodyFileError::writerFailed);
            const auto plain = CustodyBytes{8};
            auto block = ProtectedCustodyCodec::sealBlock(fixture.context, 0, 2, plain); assert(block.ok());
            const auto writesBefore = writes;
            assert(result.lease->writeBlock(0, 2, 1, *block.value).error == CustodyFileError::writerFailed && writes == writesBefore);
            auto slot0 = result.lease->readIndex(0); assert(slot0.ok());
            auto index = ProtectedCustodyCodec::openIndex(fixture.context, 0, *slot0.value); assert(index.ok());
            index.value->generation = 2;
            auto index1 = ProtectedCustodyCodec::sealIndex(fixture.context, 1, *index.value); assert(index1.ok());
            const auto denied = result.lease->publishIndex(1, *index1.value);
            assert(denied.state == CustodyPublishState::notPublished && denied.error == CustodyFileError::writerFailed && writes == writesBefore);
            assert(!fixture.open(CustodyFileAccess::writeExisting).ok());
            assert(std::filesystem::exists(fixture.object() / L"block.0.1") && !std::filesystem::exists(fixture.object() / L"index.1"));
        }
        auto restarted = fixture.open(CustodyFileAccess::readExisting); assert(restarted.ok());
        assert(!(*restarted.value)->readValidatedSnapshot().ok());
    }
    for (unsigned failAt : {3U, 4U, 5U, 6U}) {
        Fixture fixture;
        auto cancelled = std::make_shared<std::atomic<bool>>(false);
        inject(FileFault::flush, failAt); // id, block, index0-temp, index0-published, index1-temp, index1-published.
        {
            auto failed = commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 0, CustodyBytes{7}, cancelled);
            assert(failed.state == (failAt == 3 ? CustodyCommitState::notCommitted : CustodyCommitState::ambiguous));
            assert(failed.error == CustodyFileError::ioFailed && failed.nativeError == ERROR_WRITE_FAULT && !failed.snapshot);
            assert(failed.lease && !failed.lease->nextBlockVersion(0).ok());
        }
        inject(FileFault::none);
        auto preserved = fixture.open(CustodyFileAccess::readExisting); assert(preserved.ok());
        const auto recovered = (*preserved.value)->readValidatedSnapshot();
        if (failAt < 6) assert(!recovered.ok());
        else assert(recovered.ok() && recovered.value->state == CustodySnapshotState::verified); // Physical truth != prior ACK.
    }
    for (const auto fault : {FileFault::rename, FileFault::renameCompletion, FileFault::write, FileFault::hashCreate}) {
        Fixture fixture;
        auto cancelled = std::make_shared<std::atomic<bool>>(false);
        assert(commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 0, CustodyBytes{1}, cancelled).state == CustodyCommitState::committed);
        inject(fault);
        {
            auto result = commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 1, CustodyBytes{2}, cancelled);
            assert(result.state == ((fault == FileFault::rename || fault == FileFault::renameCompletion)
                ? CustodyCommitState::ambiguous : CustodyCommitState::notCommitted));
            assert(result.error != CustodyFileError::none && !result.snapshot);
        }
        inject(FileFault::none);
    }
    {
        Fixture fixture;
        auto cancelled = std::make_shared<std::atomic<bool>>(false);
        afterRename = [] { inject(FileFault::readFailed, 1); };
        auto result = commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 0, CustodyBytes{1}, cancelled);
        afterRename = {}; inject(FileFault::none);
        assert(result.state == CustodyCommitState::ambiguous && result.nativeError == ERROR_READ_FAULT && !result.snapshot);
    }
    {
        Fixture fixture;
        auto cancelled = std::make_shared<std::atomic<bool>>(false);
        unsigned published = 0;
        afterRename = [&] { if (++published == 2) inject(FileFault::readFailed, 2); };
        auto result = commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 0, CustodyBytes{1}, cancelled);
        afterRename = {}; inject(FileFault::none);
        assert(published == 2 && result.state == CustodyCommitState::ambiguous && result.nativeError == ERROR_READ_FAULT && !result.snapshot);
    }
    {
        Fixture fixture;
        auto cancelled = std::make_shared<std::atomic<bool>>(false);
        assert(commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 0, CustodyBytes{1}, cancelled).state == CustodyCommitState::committed);
        assert(commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 1, CustodyBytes{2}, cancelled).state == CustodyCommitState::committed);
        assert(DeleteFileW((fixture.object() / L"index.1").c_str()));
        inject(FileFault::none);
        auto lost = commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 2, CustodyBytes{3}, cancelled);
        assert(lost.state == CustodyCommitState::notCommitted && lost.error == CustodyFileError::recoveryRequired && writes == 0);
        auto noHealing = commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 0, CustodyBytes{3}, cancelled);
        assert(noHealing.state == CustodyCommitState::notCommitted && noHealing.error == CustodyFileError::conflict && writes == 0);
    }
    {
        Fixture fixture;
        auto cancelled = std::make_shared<std::atomic<bool>>(false);
        assert(commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 0, CustodyBytes{1}, cancelled).state == CustodyCommitState::committed);
        fixture.write(fixture.object() / L"block.0.41", CustodyBytes{0}); // Orphan need not decrypt to be occupied.
        fixture.write(fixture.object() / L"block.0.0042", CustodyBytes{0}); // Unknown filename preserved, not authority.
        {
            auto next = commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 1, CustodyBytes{2}, cancelled);
            assert(next.state == CustodyCommitState::committed && next.snapshot->index.entries[0].version == 42);
        }
        assert(std::filesystem::exists(fixture.object() / L"block.0.41") && std::filesystem::exists(fixture.object() / L"block.0.0042"));
        for (unsigned mode = 0; mode < 2; ++mode) {
            inject(FileFault::none); findFailure = mode == 0; nextFailure = mode == 1;
            auto fail = commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 2, CustodyBytes{3}, cancelled);
            findFailure = nextFailure = false;
            assert(fail.state == CustodyCommitState::notCommitted && fail.nativeError == ERROR_ACCESS_DENIED && writes == 0);
        }
        fixture.write(fixture.object() / L"block.0.18446744073709551615", CustodyBytes{0});
        inject(FileFault::none);
        {
            auto full = commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 2, CustodyBytes{3}, cancelled);
            assert(full.state == CustodyCommitState::notCommitted && full.error == CustodyFileError::invalidInput && writes == 0);
        }
        fixture.write(fixture.object() / L"block.0.18446744073709551616", CustodyBytes{0});
        auto overflow = commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 2, CustodyBytes{3}, cancelled);
        assert(overflow.state == CustodyCommitState::notCommitted && overflow.error == CustodyFileError::invalidContent && writes == 0);
    }
    {
        Fixture fixture;
        auto cancelled = std::make_shared<std::atomic<bool>>(false);
        const CustodyBytes value{1};
        const CustodyBytes oversize(4 * 1024 * 1024 + 1, 0);
        inject(FileFault::none);
        assert(commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 0, oversize, cancelled).error == CustodyFileError::invalidInput);
        assert(commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 0, CustodyBytes{}, cancelled).error == CustodyFileError::invalidInput);
        assert(commitProtectedCustodyMetadata(fixture.root, "", fixture.context, UINT64_MAX, value, cancelled).error == CustodyFileError::invalidInput);
        assert(commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 0, value, {}).error == CustodyFileError::invalidInput && writes == 0);
        {
            // Include the Debug iterator proxy before filling remaining capacity.
            CustodyBytes budget;
            budget.reserve(CustodyOwnedMemory::limit - CustodyOwnedMemory::usedBytes());
            auto denied = commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 0, value, cancelled);
            assert(denied.state == CustodyCommitState::notCommitted && denied.error == CustodyFileError::allocationFailed && writes == 0);
        }
        CustodyBytes maximum(4 * 1024 * 1024, 0x52);
        auto accepted = commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 0, maximum, cancelled);
        assert(accepted.state == CustodyCommitState::committed && accepted.snapshot->index.entries.size() == 16);
        auto reader = openProtectedCustodyReader(fixture.root, "", fixture.context, cancelled); assert(reader.ok());
        std::array<std::uint8_t, 7> tail{}; ULONG got = 0; LARGE_INTEGER last{}; last.QuadPart = -7;
        assert(reader.value->stream->Seek(last, STREAM_SEEK_END, nullptr) == S_OK);
        assert(reader.value->stream->Read(tail.data(), 7, &got) == S_OK && got == 7 && tail[0] == 0x52 && tail[6] == 0x52);
    }
    for (const auto& role : {std::pair{CustodyRole::manifest, L"manifest"}, std::pair{CustodyRole::recovery, L"recovery"},
        std::pair{CustodyRole::packageState, L"package-state"}, std::pair{CustodyRole::bootstrap, L"bootstrap"},
        std::pair{CustodyRole::migrationIntent, L"migration-intent"}}) {
        Fixture fixture(role.first, role.second);
        auto cancelled = std::make_shared<std::atomic<bool>>(false);
        const auto limit = ProtectedCustodyCodec::logicalLimit(role.first);
        assert(limit == 64 * 1024U);
        CustodyBytes over(static_cast<std::size_t>(limit) + 1, 1);
        inject(FileFault::none);
        assert(commitProtectedCustodyMetadata(fixture.root, fixture.service ? "" : "package-a", fixture.context, 0, over, cancelled).error
            == CustodyFileError::invalidInput && writes == 0);
        over.pop_back();
        auto accepted = commitProtectedCustodyMetadata(fixture.root, fixture.service ? "" : "package-a", fixture.context, 0, over, cancelled);
        assert(accepted.state == CustodyCommitState::committed && accepted.snapshot->index.logicalLength == limit);
        auto reader = openProtectedCustodyReader(fixture.root, fixture.service ? "" : "package-a", fixture.context, cancelled);
        assert(reader.ok());
        STATSTG stat{};
        assert(reader.value->stream->Stat(&stat, STATFLAG_NONAME) == S_OK && stat.cbSize.QuadPart == limit);
        CustodyBytes restored(static_cast<std::size_t>(limit)); ULONG got = 0;
        assert(reader.value->stream->Read(restored.data(), static_cast<ULONG>(limit), &got) == S_OK && got == limit);
        assert(restored == over);
    }
    {
        Fixture fixture, second;
        auto cancelled = std::make_shared<std::atomic<bool>>(false);
        std::optional<CustodyMetadataCommit> held;
        held.emplace(commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 0, CustodyBytes{1}, cancelled));
        assert(held->state == CustodyCommitState::committed);
        auto reader = openProtectedCustodyReader(fixture.root, "", fixture.context, cancelled); assert(reader.ok());
        std::vector<Microsoft::WRL::ComPtr<IStream>> clones;
        for (unsigned i = 0; i < 30; ++i) {
            Microsoft::WRL::ComPtr<IStream> clone;
            assert(reader.value->stream->Clone(clone.GetAddressOf()) == S_OK); clones.push_back(std::move(clone));
        }
        Microsoft::WRL::ComPtr<IStream> refused;
        assert(reader.value->stream->Clone(refused.GetAddressOf()) == STG_E_INSUFFICIENTMEMORY);
        inject(FileFault::none);
        auto denied = commitProtectedCustodyMetadata(second.root, "", second.context, 0, CustodyBytes{1}, cancelled);
        assert(denied.error == CustodyFileError::allocationFailed && writes == 0 && !denied.lease);
        held.reset(); // Actual result release, not an independently reset public pin.
        auto afterRelease = commitProtectedCustodyMetadata(second.root, "", second.context, 0, CustodyBytes{1}, cancelled);
        assert(afterRelease.state == CustodyCommitState::committed);
    }
    {
        Fixture fixture;
        auto opened = fixture.open(CustodyFileAccess::createNew); assert(opened.ok());
        diskOverride = true;
        diskInfo = {}; diskInfo.SectorsPerAllocationUnit = 8; diskInfo.BytesPerSector = 512;
        diskInfo.ActualTotalAllocationUnits = 1'000'000;
        diskInfo.CallerTotalAllocationUnits = 1; // Must NOT become the 10% base.
        diskInfo.ActualAvailableAllocationUnits = diskInfo.CallerAvailableAllocationUnits = 100'001;
        assert((*opened.value)->checkWriteReserve(1, 1).ok()); // Exactly one 4KiB rounded file above actual 10% reserve.
        diskInfo.CallerAvailableAllocationUnits = 100'000;
        auto full = (*opened.value)->checkWriteReserve(1, 1); assert(!full.ok() && full.nativeError == ERROR_DISK_FULL);
        diskInfo.CallerAvailableAllocationUnits = 100'001;
        assert(!(*opened.value)->checkWriteReserve(UINT64_MAX, 1).ok());
        diskInfo.BytesPerSector = 0; assert(!(*opened.value)->checkWriteReserve(1, 1).ok());
        diskFailure = E_ACCESSDENIED;
        auto query = (*opened.value)->checkWriteReserve(1, 1); assert(!query.ok() && query.nativeError == static_cast<std::uint32_t>(E_ACCESSDENIED));
        diskFailure = S_OK; diskOverride = false;
    }
    assert(CustodyOwnedMemory::usedBytes() == before);
}
CustodyIndex snapshotData(Fixture&, ProtectedCustodyFiles&, std::uint64_t);
// Test-only COM destination: accepts a prefix, then runs a real synchronous
// callback. No product fault knob, file output or content retained by the sink.
class CallbackSink final : public IStream {
public:
    std::function<void()> afterWrite;
    ULONG limit = (std::numeric_limits<ULONG>::max)(), largest = 0;
    HRESULT result = S_OK;
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID iid, void** output) override {
        if (!output) return E_POINTER;
        *output = nullptr;
        if (iid != __uuidof(IUnknown) && iid != __uuidof(ISequentialStream) && iid != __uuidof(IStream)) return E_NOINTERFACE;
        *output = static_cast<IStream*>(this); AddRef(); return S_OK;
    }
    ULONG STDMETHODCALLTYPE AddRef() override { return ++refs_; }
    ULONG STDMETHODCALLTYPE Release() override { const auto count = --refs_; if (!count) delete this; return count; }
    HRESULT STDMETHODCALLTYPE Write(const void*, ULONG count, ULONG* written) override {
        assert(count <= ProtectedCustodyCodec::blockBytes);
        largest = std::max(largest, count);
        if (written) *written = std::min(count, limit);
        if (afterWrite) afterWrite();
        return result;
    }
    HRESULT STDMETHODCALLTYPE Read(void*, ULONG, ULONG*) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE Seek(LARGE_INTEGER, DWORD, ULARGE_INTEGER*) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE SetSize(ULARGE_INTEGER) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE CopyTo(IStream*, ULARGE_INTEGER, ULARGE_INTEGER*, ULARGE_INTEGER*) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE Commit(DWORD) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE Revert() override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE LockRegion(ULARGE_INTEGER, ULARGE_INTEGER, DWORD) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE UnlockRegion(ULARGE_INTEGER, ULARGE_INTEGER, DWORD) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE Stat(STATSTG*, DWORD) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE Clone(IStream**) override { return E_NOTIMPL; }
private:
    ULONG refs_ = 1;
};
void protectedReader() {
    inject(FileFault::none);
    const auto baseline = CustodyOwnedMemory::usedBytes();
    {
        Fixture fixture(CustodyRole::canonical, L"canonical");
        const auto blockBytes = ProtectedCustodyCodec::blockBytes;
        CustodyBytes full(blockBytes, 0x42), tail{1, 2, 3, 4};
        CustodyIndex index{1, 2ULL * blockBytes + tail.size(), {}};
        {
            auto files = fixture.open(CustodyFileAccess::createNew); assert(files.ok());
            auto cipher = ProtectedCustodyCodec::sealBlock(fixture.context, 0, 1, full); assert(cipher.ok());
            auto first = (*files.value)->writeBlock(0, 1, blockBytes, *cipher.value); assert(first.ok());
            cipher = ProtectedCustodyCodec::sealBlock(fixture.context, 2, 1, tail); assert(cipher.ok());
            auto last = (*files.value)->writeBlock(2, 1, 4, *cipher.value); assert(last.ok());
            index.entries = {{1, *first.value, 0}, {0, 0, 1}, {1, *last.value, 0}};
            publish(fixture, **files.value, 0, index);
        }
        auto cancelled = std::make_shared<std::atomic<bool>>(false);
        for (unsigned attempt = 0; attempt < 40; ++attempt) {
            const auto invalid = openProtectedCustodyReader(fixture.root, "../outside", fixture.context, cancelled);
            assert(!invalid.ok() && invalid.error == CustodyFileError::invalidInput); // Failed-open admission rolls back.
        }
        auto opened = openProtectedCustodyReader(fixture.root, "package-a", fixture.context, cancelled);
        assert(opened.ok() && opened.value->state == CustodySnapshotState::verified);
        auto& stream = opened.value->stream;
        STATSTG stat{};
        assert(stream->Stat(&stat, STATFLAG_NONAME) == S_OK && stat.cbSize.QuadPart == index.logicalLength && stat.grfMode == STGM_READ);
        assert(stream->Stat(&stat, 0xffffffff) == STG_E_INVALIDFLAG);
        LARGE_INTEGER offset{}; ULARGE_INTEGER position{}; ULONG got = 99;
        std::array<std::uint8_t, 8> bytes{};
        inject(FileFault::none);
        assert(stream->Read(bytes.data(), 4, &got) == S_OK && got == 4 && bytes[0] == 0x42 && reads > 0);
        const auto cachedCharge = CustodyOwnedMemory::usedBytes();
        Microsoft::WRL::ComPtr<IStream> clone;
        assert(stream->Clone(&clone) == S_OK);
        const auto cloneCharge = CustodyOwnedMemory::usedBytes();
        assert(cloneCharge > cachedCharge); // Fixed COM object is charged, not another plaintext cache.
        const auto loaded = reads;
        assert(clone->Read(bytes.data(), 4, &got) == S_OK && got == 4 && reads == loaded); // Same cache, own cursor.
        assert(CustodyOwnedMemory::usedBytes() == cloneCharge);
        clone.Reset();
        assert(CustodyOwnedMemory::usedBytes() == cachedCharge); // Same live source/state/cache, actual COM release.
        assert(stream->Clone(&clone) == S_OK);
        assert(clone->Read(bytes.data(), 4, &got) == S_OK && got == 4 && reads == loaded);
        assert(CustodyOwnedMemory::usedBytes() == cloneCharge);
        assert(stream->Seek(offset, STREAM_SEEK_CUR, &position) == S_OK && position.QuadPart == 4);
        offset.QuadPart = blockBytes - 2;
        assert(stream->Seek(offset, STREAM_SEEK_SET, nullptr) == S_OK);
        assert(stream->Read(bytes.data(), 6, &got) == S_OK && got == 6 && bytes[0] == 0x42 && bytes[1] == 0x42 && bytes[2] == 0 && bytes[5] == 0);
        offset.QuadPart = -2;
        assert(stream->Seek(offset, STREAM_SEEK_END, nullptr) == S_OK);
        assert(stream->Read(bytes.data(), 8, &got) == S_FALSE && got == 2 && bytes[0] == 3 && bytes[1] == 4);
        assert(stream->Read(bytes.data(), 1, &got) == S_FALSE && got == 0);
        offset.QuadPart = -1;
        assert(stream->Seek(offset, STREAM_SEEK_SET, nullptr) == STG_E_INVALIDFUNCTION);
        offset.QuadPart = (std::numeric_limits<LONGLONG>::min)();
        assert(stream->Seek(offset, STREAM_SEEK_CUR, nullptr) == STG_E_INVALIDFUNCTION);
        offset.QuadPart = (std::numeric_limits<LONGLONG>::max)();
        assert(stream->Seek(offset, STREAM_SEEK_SET, nullptr) == S_OK);
        offset.QuadPart = 1;
        assert(stream->Seek(offset, STREAM_SEEK_CUR, nullptr) == STG_E_INVALIDFUNCTION);
        assert(stream->Read(bytes.data(), 1, &got) == S_FALSE && got == 0);
        assert(stream->Write(bytes.data(), 1, &got) == STG_E_ACCESSDENIED && got == 0);
        assert(stream->SetSize({}) == STG_E_ACCESSDENIED);
        assert(stream->Commit(STGC_DEFAULT) == S_OK && stream->Commit(STGC_OVERWRITE) == STG_E_INVALIDFLAG);
        assert(stream->Revert() == STG_E_INVALIDFUNCTION && stream->LockRegion({}, {}, 0) == STG_E_INVALIDFUNCTION);
        offset.QuadPart = 0;
        assert(stream->Seek(offset, STREAM_SEEK_SET, nullptr) == S_OK);
        Microsoft::WRL::ComPtr<IStream> destination;
        assert(CreateStreamOnHGlobal(nullptr, TRUE, &destination) == S_OK);
        ULARGE_INTEGER requested{}, read{}, written{}; requested.QuadPart = index.logicalLength + 1;
        assert(stream->CopyTo(destination.Get(), requested, &read, &written) == S_FALSE && read.QuadPart == index.logicalLength && written.QuadPart == read.QuadPart);
        assert(destination->Seek(offset, STREAM_SEEK_SET, nullptr) == S_OK);
        assert(destination->Read(bytes.data(), 4, &got) == S_OK && bytes[0] == 0x42);
        assert(stream->Seek(offset, STREAM_SEEK_SET, nullptr) == S_OK);
        requested.QuadPart = 4;
        assert(stream->CopyTo(clone.Get(), requested, &read, &written) == STG_E_ACCESSDENIED && read.QuadPart == 4 && written.QuadPart == 0);
        for (bool eof : {false, true}) {
            auto signal = std::make_shared<std::atomic<bool>>(false);
            auto source = openProtectedCustodyReader(fixture.root, "package-a", fixture.context, signal); assert(source.ok());
            Microsoft::WRL::ComPtr<CallbackSink> sink; sink.Attach(new CallbackSink);
            sink->afterWrite = [signal] { signal->store(true); };
            if (eof) { offset.QuadPart = -4; assert(source.value->stream->Seek(offset, STREAM_SEEK_END, nullptr) == S_OK); }
            requested.QuadPart = eof ? 8 : 4;
            assert(source.value->stream->CopyTo(sink.Get(), requested, &read, &written) == HRESULT_FROM_WIN32(ERROR_OPERATION_ABORTED));
            assert(read.QuadPart == 4 && written.QuadPart == 4); // Accepted target prefix did not roll back.
            signal->store(false);
            assert(FAILED(source.value->stream->Read(bytes.data(), 1, &got)) && got == 0);
        }
        {
            auto source = openProtectedCustodyReader(fixture.root, "package-a", fixture.context, cancelled); assert(source.ok());
            Microsoft::WRL::ComPtr<IStream> observer; assert(source.value->stream->Clone(&observer) == S_OK);
            Microsoft::WRL::ComPtr<CallbackSink> sink; sink.Attach(new CallbackSink);
            sink->afterWrite = [&] {
                LARGE_INTEGER end{}; end.QuadPart = -4; assert(observer->Seek(end, STREAM_SEEK_END, nullptr) == S_OK);
                inject(FileFault::readFailed, 1);
                assert(FAILED(observer->Read(bytes.data(), 4, &got)) && got == 0);
                inject(FileFault::none);
            };
            requested.QuadPart = 4;
            assert(FAILED(source.value->stream->CopyTo(sink.Get(), requested, &read, &written)) && read.QuadPart == 4 && written.QuadPart == 4);
        }
        {
            auto source = openProtectedCustodyReader(fixture.root, "package-a", fixture.context, cancelled); assert(source.ok());
            Microsoft::WRL::ComPtr<CallbackSink> sink; sink.Attach(new CallbackSink);
            requested.QuadPart = 4; sink->limit = 2;
            assert(source.value->stream->CopyTo(sink.Get(), requested, &read, &written) == STG_E_MEDIUMFULL && read.QuadPart == 4 && written.QuadPart == 2);
            sink->result = STG_E_WRITEFAULT;
            assert(source.value->stream->CopyTo(sink.Get(), requested, &read, &written) == STG_E_WRITEFAULT && read.QuadPart == 4 && written.QuadPart == 2);
            sink->result = S_FALSE; sink->limit = (std::numeric_limits<ULONG>::max)();
            assert(source.value->stream->CopyTo(sink.Get(), requested, &read, &written) == S_FALSE && read.QuadPart == 4 && written.QuadPart == 4);
            sink->result = S_OK; sink->limit = (std::numeric_limits<ULONG>::max)(); offset.QuadPart = 0;
            assert(source.value->stream->Seek(offset, STREAM_SEEK_SET, nullptr) == S_OK);
            requested.QuadPart = index.logicalLength + 1;
            assert(source.value->stream->CopyTo(sink.Get(), requested, &read, &written) == S_FALSE && read.QuadPart == index.logicalLength && written.QuadPart == read.QuadPart && sink->largest == blockBytes);
        }
        {
            const auto com = CoInitializeEx(nullptr, COINIT_MULTITHREADED); assert(SUCCEEDED(com));
            assert(MFStartup(MF_VERSION, MFSTARTUP_LITE) == S_OK);
            {
                Microsoft::WRL::ComPtr<IMFByteStream> native;
                assert(MFCreateMFByteStreamOnStream(stream.Get(), &native) == S_OK);
                DWORD capabilities = 0; QWORD length = 0;
                assert(native->GetCapabilities(&capabilities) == S_OK && (capabilities & MFBYTESTREAM_IS_READABLE) && (capabilities & MFBYTESTREAM_IS_SEEKABLE) && !(capabilities & MFBYTESTREAM_IS_WRITABLE));
                assert(native->GetLength(&length) == S_OK && length == index.logicalLength);
                assert(native->SetCurrentPosition(2ULL * blockBytes) == S_OK);
                assert(native->Read(bytes.data(), 4, &got) == S_OK && got == 4 && bytes[0] == 1 && bytes[3] == 4);
            } // Byte stream releases its actual COM ownership before MF shutdown.
            assert(MFShutdown() == S_OK); CoUninitialize();
        }

        // A new current index cannot change a previously pinned generation.
        {
            auto writer = fixture.open(CustodyFileAccess::writeExisting); assert(writer.ok());
            CustodyBytes changed(blockBytes, 0x77);
            auto cipher = ProtectedCustodyCodec::sealBlock(fixture.context, 0, 2, changed); assert(cipher.ok());
            auto size = (*writer.value)->writeBlock(0, 2, blockBytes, *cipher.value); assert(size.ok());
            index.generation = 2; index.entries[0] = {2, *size.value, 0};
            publish(fixture, **writer.value, 1, index);
        }
        auto current = openProtectedCustodyReader(fixture.root, "package-a", fixture.context, cancelled); assert(current.ok());
        assert(current.value->stream->Read(bytes.data(), 1, &got) == S_OK && bytes[0] == 0x77);
        assert(stream->Seek(offset, STREAM_SEEK_SET, nullptr) == S_OK);
        assert(stream->Read(bytes.data(), 1, &got) == S_OK && bytes[0] == 0x42); // No cross-state cache reuse.
        {
            inject(FileFault::none);
            const auto readKnown=[&](IStream* source,std::uint8_t expected) {
                LARGE_INTEGER beginning{};
                assert(source->Seek(beginning,STREAM_SEEK_SET,nullptr)==S_OK);
                assert(source->Read(bytes.data(),4,&got)==S_OK && got==4);
                assert(std::all_of(bytes.begin(),bytes.begin()+4,[&](auto byte){return byte==expected;}));
            };
            readKnown(current.value->stream.Get(),0x77);
            readKnown(stream.Get(),0x42);
            const auto warmReads=reads;
            for(unsigned pair=0;pair<8;++pair) {
                readKnown(current.value->stream.Get(),0x77);
                readKnown(stream.Get(),0x42);
            }
            const auto error=GetLastError();
            std::fprintf(stderr,"CUSTODY_CACHE_ALTERNATION pairs=8 additional_native_reads=%u audio=0 network=0\n",reads-warmReads);
            std::fflush(stderr);
            SetLastError(error);
            assert(reads==warmReads && "two_active_readers_must_not_reload_warmed_blocks");
            auto third = openProtectedCustodyReader(fixture.root, "package-a", fixture.context, cancelled);
            assert(third.ok());
            readKnown(third.value->stream.Get(), 0x77); // Current is least recently used.
            auto checkpoint = reads;
            readKnown(stream.Get(), 0x42);
            readKnown(third.value->stream.Get(), 0x77);
            assert(reads == checkpoint);
            readKnown(current.value->stream.Get(), 0x77);
            assert(reads > checkpoint); // Third state evicted current, not the more recent old generation.
            checkpoint = reads;
            readKnown(third.value->stream.Get(), 0x77);
            assert(reads == checkpoint);
            LARGE_INTEGER tailPosition{}; tailPosition.QuadPart = 2ULL * blockBytes;
            assert(current.value->stream->Seek(tailPosition, STREAM_SEEK_SET, nullptr) == S_OK);
            assert(current.value->stream->Read(bytes.data(), 4, &got) == S_OK && got == 4 && bytes[0] == 1 && bytes[3] == 4);
            checkpoint = reads;
            readKnown(current.value->stream.Get(), 0x77);
            assert(reads > checkpoint); // One state cannot retain two different blocks.
            checkpoint = reads;
            readKnown(third.value->stream.Get(), 0x77);
            assert(reads == checkpoint);
            third.value.reset(); // A free entry is preferred even when current is older.
            readKnown(stream.Get(), 0x42);
            checkpoint = reads;
            readKnown(current.value->stream.Get(), 0x77);
            assert(reads == checkpoint);
#ifdef _DEBUG
            // The last allocation of a successful flat Read is the cache's existing CustodyBytes move proxy.
            auto probe = openProtectedCustodyReader(fixture.root, "package-a", fixture.context, cancelled);
            assert(probe.ok());
            queueAllocation = {}; queueAllocation.pureCodec = true; queueAllocation.active = true;
            const auto measuredRead = probe.value->stream->Read(bytes.data(), 4, &got);
            queueAllocation.active = false;
            const auto allocations = queueAllocation.calls;
            assert(measuredRead == S_OK && got == 4 && allocations > 0);
            probe.value.reset();
            readKnown(current.value->stream.Get(), 0x77);
            probe = openProtectedCustodyReader(fixture.root, "package-a", fixture.context, cancelled);
            assert(probe.ok());
            Microsoft::WRL::ComPtr<IStream> failedClone;
            assert(probe.value->stream->Clone(&failedClone) == S_OK);
            const auto charged = CustodyOwnedMemory::usedBytes();
            queueAllocation = {}; queueAllocation.pureCodec = true;
            queueAllocation.failAt = allocations; queueAllocation.active = true;
            std::fill(bytes.begin(), bytes.end(), std::uint8_t{0xa5}); got = 99;
            const auto failedRead = probe.value->stream->Read(bytes.data(), 4, &got);
            queueAllocation.active = false;
            assert(queueAllocation.hit && failedRead == E_OUTOFMEMORY && got == 0);
            assert(bytes[0] == 0xa5 && CustodyOwnedMemory::usedBytes() == charged);
            assert(failedClone->Read(bytes.data(), 4, &got) == E_OUTOFMEMORY && got == 0);
            checkpoint = reads;
            readKnown(current.value->stream.Get(), 0x77);
            assert(reads == checkpoint); // Failed publication does not evict the other state's cache.
            queueAllocation = {};
#endif
        }
        current.value.reset();

        std::vector<Microsoft::WRL::ComPtr<IStream>> holders(30);
        for (auto& holder : holders) assert(stream->Clone(&holder) == S_OK); // Root + clone + 30 = process32.
        Microsoft::WRL::ComPtr<IStream> refused;
        assert(stream->Clone(&refused) == STG_E_INSUFFICIENTMEMORY && !refused);
        Fixture separate;
        {
            auto files = separate.open(CustodyFileAccess::createNew); assert(files.ok());
            publish(separate, **files.value, 0, CustodyIndex{1, 0, {}});
            publish(separate, **files.value, 1, CustodyIndex{1, 0, {}});
        }
        inject(FileFault::none);
        auto other = openProtectedCustodyReader(separate.root, "", separate.context, cancelled);
        assert(!other.ok() && other.error == CustodyFileError::allocationFailed && reads == 0);
        holders.pop_back();
        other = openProtectedCustodyReader(separate.root, "", separate.context, cancelled); assert(other.ok());
        other.value.reset(); holders.clear();
        stream.Reset(); // Clone retains the actual snapshot/handles, not only a counter.
        assert(clone->Seek(offset, STREAM_SEEK_SET, nullptr) == S_OK);
        assert(clone->Read(bytes.data(), 1, &got) == S_OK && bytes[0] == 0x42);

        // Concurrent Clone admission holds 31 new owners through the barrier,
        // not sequential counter-only calls that immediately release each pin.
        std::atomic<unsigned> attempted{0}, accepted{0}; std::atomic<bool> release{false};
        std::vector<std::thread> threads;
        for (unsigned i = 0; i < 40; ++i) threads.emplace_back([&] {
            Microsoft::WRL::ComPtr<IStream> holder;
            const auto result = clone->Clone(&holder);
            if (result == S_OK) ++accepted;
            else assert(result == STG_E_INSUFFICIENTMEMORY && !holder);
            ++attempted;
            while (!release.load()) std::this_thread::yield();
        });
        while (attempted.load() != 40) std::this_thread::yield();
        assert(accepted.load() == 31); release.store(true);
        for (auto& thread : threads) thread.join();
        cancelled->store(true);
        inject(FileFault::none);
        assert(clone->Read(bytes.data(), 1, &got) == HRESULT_FROM_WIN32(ERROR_OPERATION_ABORTED) && got == 0 && reads == 0);
        cancelled->store(false);
        assert(FAILED(clone->Read(bytes.data(), 1, &got)) && got == 0); // Sticky cancellation.
        clone.Reset(); opened.value.reset();

        auto failing = openProtectedCustodyReader(fixture.root, "package-a", fixture.context, cancelled); assert(failing.ok());
        Microsoft::WRL::ComPtr<IStream> failedClone; assert(failing.value->stream->Clone(&failedClone) == S_OK);
        CustodyBytes output(static_cast<std::size_t>(index.logicalLength), 0xaa);
        inject(FileFault::readFailed, 3); // First DATA copied (two native reads), then failed tail DATA.
        assert(FAILED(failing.value->stream->Read(output.data(), static_cast<ULONG>(output.size()), &got)) && got == 0);
        assert(std::all_of(output.begin(), output.begin() + blockBytes, [](auto byte) { return byte == 0; }));
        inject(FileFault::none);
        assert(FAILED(failing.value->stream->Read(bytes.data(), 1, &got)) && got == 0 && reads == 0);
        assert(FAILED(failedClone->Read(bytes.data(), 1, &got)) && got == 0 && reads == 0);
        failedClone.Reset(); failing.value.reset();
        auto exhausted = openProtectedCustodyReader(fixture.root, "package-a", fixture.context, cancelled); assert(exhausted.ok());
        {
            CustodyBytes fill; fill.reserve(CustodyOwnedMemory::limit - CustodyOwnedMemory::usedBytes());
            inject(FileFault::none);
            assert(exhausted.value->stream->Read(bytes.data(), 1, &got) == E_OUTOFMEMORY && got == 0 && reads == 0);
        }
        assert(exhausted.value->stream->Read(bytes.data(), 1, &got) == E_OUTOFMEMORY && got == 0);
        auto copyExhausted = openProtectedCustodyReader(fixture.root, "package-a", fixture.context, cancelled); assert(copyExhausted.ok());
        {
            CustodyBytes fill; fill.reserve(CustodyOwnedMemory::limit - CustodyOwnedMemory::usedBytes());
            inject(FileFault::none);
            requested.QuadPart = (std::numeric_limits<std::uint64_t>::max)();
            assert(copyExhausted.value->stream->CopyTo(destination.Get(), requested, &read, &written) == E_OUTOFMEMORY && read.QuadPart == 0 && written.QuadPart == 0 && reads == 0);
        }
        assert(copyExhausted.value->stream->Read(bytes.data(), 1, &got) == E_OUTOFMEMORY && got == 0);
    }
    {
        Fixture prefix(CustodyRole::canonical, L"canonical");
        {
            auto files = prefix.open(CustodyFileAccess::createNew); assert(files.ok());
            publish(prefix, **files.value, 0, snapshotData(prefix, **files.value, 1));
        }
        prefix.write(prefix.object() / L"index.1", CustodyBytes{1, 2, 3});
        auto cancelled = std::make_shared<std::atomic<bool>>(false);
        auto result = openProtectedCustodyReader(prefix.root, "package-a", prefix.context, cancelled);
        assert(result.ok() && result.value->state == CustodySnapshotState::trustedPrefix && result.value->recoveryError == CustodyFileError::invalidContent);
        std::array<std::uint8_t, 5> bytes{}; ULONG got = 0;
        assert(result.value->stream->Read(bytes.data(), 5, &got) == S_FALSE && got == 4 && bytes[0] == 1);
        cancelled->store(true); inject(FileFault::none);
        auto stopped = openProtectedCustodyReader(prefix.root, "package-a", prefix.context, cancelled);
        assert(!stopped.ok() && stopped.nativeError == ERROR_OPERATION_ABORTED && reads == 0);
    }
    assert(CustodyOwnedMemory::usedBytes() == baseline);
    inject(FileFault::none);
}
CustodyIndex snapshotData(Fixture& fixture, ProtectedCustodyFiles& files, std::uint64_t version = 1) {
    const auto cipher = ProtectedCustodyCodec::sealBlock(fixture.context, 0, version, CustodyBytes{1, 2, 3, 4}); assert(cipher.ok());
    const auto written = files.writeBlock(0, version, 4, *cipher.value); assert(written.ok());
    return {version, 4, {{version, *written.value, 0}}};
}
void coldCacheClose() {
    // First iteration is the FIRST reader/cache scenario, without Read/Clone.
    // The second also closes a populated cache at the same full memory limit.
    inject(FileFault::none);
    const auto before = CustodyOwnedMemory::usedBytes();
    std::size_t emptyProxyCharge = 0;
    {
        const auto measured = CustodyOwnedMemory::usedBytes();
        CustodyBytes empty;
        assert(empty.empty());
        emptyProxyCharge = CustodyOwnedMemory::usedBytes() - measured;
    }
    assert(CustodyOwnedMemory::usedBytes() == before);
    std::fprintf(stderr, "cold-cache-close empty_proxy_charge=%zu runtime=%s\n", emptyProxyCharge,
        emptyProxyCharge ? "charged-proxy-regression" : "no-charged-proxy-close-only");
    {
        Fixture fixture;
        {
            auto files = fixture.open(CustodyFileAccess::createNew); assert(files.ok());
            const auto index = snapshotData(fixture, **files.value);
            publish(fixture, **files.value, 0, index);
            publish(fixture, **files.value, 1, index);
        }
        auto cancelled = std::make_shared<std::atomic<bool>>(false);
        struct RawPressure {
            CustodyAllocator<std::uint8_t> allocator;
            std::size_t count;
            std::uint8_t* bytes;
            explicit RawPressure(std::size_t size) : count(size), bytes(allocator.allocate(size)) {}
            ~RawPressure() { allocator.deallocate(bytes, count); }
            RawPressure(const RawPressure&) = delete;
            RawPressure& operator=(const RawPressure&) = delete;
        };
        for (const bool filled : {false, true}) {
            auto reader = openProtectedCustodyReader(fixture.root, "", fixture.context, cancelled);
            assert(reader.ok() && reader.value->stream && reader.value->state == CustodySnapshotState::verified);
            if (filled) {
                std::uint8_t bytes[4]{}; ULONG got = 0;
                assert(reader.value->stream->Read(bytes, 4, &got) == S_OK && got == 4 && bytes[0] == 1 && bytes[3] == 4);
            }
            const auto used = CustodyOwnedMemory::usedBytes();
            assert(used < CustodyOwnedMemory::limit);
            // No default vector here: its Debug proxy would consume headroom
            // before reservation. This synthetic raw allocation is never read.
            RawPressure pressure(CustodyOwnedMemory::limit - used);
            assert(CustodyOwnedMemory::usedBytes() == CustodyOwnedMemory::limit);
            const auto calls = writerIoCounts();
            reader.value->stream.Reset(); // Old Debug: first cache init throws inside noexcept destruction.
            assert(!reader.value->stream);
            reader.value.reset();
            assert(writerIoCounts() == calls); // Closing never creates/reopens content.
            std::fputs("cold-cache-close stream_closed_under_pressure\n", stderr);
        }
    }
    // Both empty and populated entries release all capacity and Debug proxies.
    assert(CustodyOwnedMemory::usedBytes() == before);
    std::fprintf(stderr, "cold-cache-close cleanup_owned=%zu expected=%zu relevance=%s\n",
        CustodyOwnedMemory::usedBytes(), before,
        emptyProxyCharge ? "charged-proxy-path" : "SKIP-no-proxy-allocation-fault");
}
void writerOpenBudget() {
    const auto before = CustodyOwnedMemory::usedBytes();
    std::size_t proxy = 0;
    { CustodyIndex empty; proxy = CustodyOwnedMemory::usedBytes() - before; }
    assert(CustodyOwnedMemory::usedBytes() == before);
    if (!proxy) {
        std::fputs("writer-open-budget SKIP-no-proxy-allocation-fault\n", stderr);
        return;
    }
    {
        Fixture fixture(CustodyRole::media, L"media");
        auto cancelled = std::make_shared<std::atomic<bool>>(false);
        CustodyBytes pressure;
        pressure.reserve(CustodyOwnedMemory::limit - CustodyOwnedMemory::usedBytes());
        inject(FileFault::none);
        const auto calls = writerIoCounts();
        const auto opened = ProtectedCustodyWriter::open(fixture.root, "package-a", fixture.context, 0, cancelled);
        assert(!opened.ok() && opened.error == CustodyFileError::allocationFailed);
        assert(writerIoCounts() == calls && CustodyOwnedMemory::usedBytes() == CustodyOwnedMemory::limit);
    }
    assert(CustodyOwnedMemory::usedBytes() == before);
}
void metadataMoveBudget() {
    const auto before = CustodyOwnedMemory::usedBytes();
    std::size_t proxy = 0;
    {
        CustodyIndex empty;
        proxy = CustodyOwnedMemory::usedBytes() - before;
    }
    if (!proxy) {
        std::fputs("metadata-move-budget SKIP-no-proxy-allocation-fault\n", stderr);
        return;
    }
    {
        Fixture fixture;
        auto cancelled = std::make_shared<std::atomic<bool>>(false);
        const CustodyBytes value{7};
        CustodyBytes pressure;
        pressure.reserve(CustodyOwnedMemory::limit - CustodyOwnedMemory::usedBytes() - proxy);
        inject(FileFault::none);
        const auto calls = writerIoCounts();
        // The candidate proxy fits exactly; reserving its first entry must fail
        // normally before native open, without retaining object admission.
        auto denied = commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 0, value, cancelled);
        assert(denied.state == CustodyCommitState::notCommitted && denied.error == CustodyFileError::allocationFailed);
        assert(!denied.lease && !denied.snapshot && writerIoCounts() == calls);
        assert(CustodyOwnedMemory::usedBytes() == CustodyOwnedMemory::limit - proxy);
        std::array<std::optional<CustodyPin>, 32> pins;
        for (auto& pin : pins) { pin.emplace(); assert(*pin); }
        CustodyPin overflow; assert(!overflow);
    }
    assert(CustodyOwnedMemory::usedBytes() == before);
    {
        Fixture fixture;
        auto cancelled = std::make_shared<std::atomic<bool>>(false);
        auto result = commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 0, CustodyBytes{7}, cancelled);
        assert(result.state == CustodyCommitState::committed && result.lease && result.snapshot);
        {
            CustodyBytes pressure;
            pressure.reserve(CustodyOwnedMemory::limit - CustodyOwnedMemory::usedBytes());
            const auto calls = writerIoCounts();
            bool refused = false;
            try { CustodyMetadataCommit moved(std::move(result)); }
            catch (const std::bad_alloc&) { refused = true; }
            assert(refused && result.lease && result.snapshot && result.snapshot->index.entries.size() == 1);
            std::optional<CustodyMetadataCommit> target;
            refused = false;
            try { target.emplace(std::move(result)); }
            catch (const std::bad_alloc&) { refused = true; }
            assert(refused && !target && result.lease && result.snapshot);
            assert(result.state == CustodyCommitState::committed && result.snapshot->index.generation == 1);
            assert(writerIoCounts() == calls && CustodyOwnedMemory::usedBytes() == CustodyOwnedMemory::limit);
            std::array<std::optional<CustodyPin>, 31> pins;
            for (auto& pin : pins) { pin.emplace(); assert(*pin); }
            CustodyPin overflow; assert(!overflow); // Failed moves retained result's actual admission.
            const auto write = CreateFileW((fixture.object() / L"id.bin").c_str(), GENERIC_WRITE,
                FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr, OPEN_EXISTING, 0, nullptr);
            assert(write == INVALID_HANDLE_VALUE && GetLastError() == ERROR_SHARING_VIOLATION);
        }
        CustodyMetadataCommit moved(std::move(result));
        assert(moved.lease && moved.snapshot && !result.lease);
    }
    assert(CustodyOwnedMemory::usedBytes() == before);
    {
        Fixture fixture;
        auto cancelled = std::make_shared<std::atomic<bool>>(false);
        CustodyBytes pressure;
        unsigned published = 0;
        afterRename = [&] {
            if (++published == 2) pressure.reserve(CustodyOwnedMemory::limit - CustodyOwnedMemory::usedBytes());
        };
        auto failed = commitProtectedCustodyMetadata(fixture.root, "", fixture.context, 0, CustodyBytes{8}, cancelled);
        afterRename = {}; inject(FileFault::none);
        assert(published == 2 && failed.state == CustodyCommitState::ambiguous);
        assert(failed.error == CustodyFileError::allocationFailed && failed.lease && !failed.snapshot);
        assert(!fixture.open(CustodyFileAccess::writeExisting).ok()); // Return still holds the real lease.
        std::array<std::optional<CustodyPin>, 31> pins;
        for (auto& pin : pins) { pin.emplace(); assert(*pin); }
        CustodyPin overflow; assert(!overflow);
    }
    assert(CustodyOwnedMemory::usedBytes() == before);
}
void storagePressureQuery() {
    const auto baseline = CustodyOwnedMemory::usedBytes();
    {
        Fixture fixture;
        std::error_code error; std::filesystem::remove_all(fixture.root / L".custody-v1", error); assert(!error);
        auto cancellation = std::make_shared<std::atomic<bool>>(false);
        auto opened = ProtectedCustodyStoreOwner::open(fixture.root, cancellation); assert(opened.ok());
        auto& owner = **opened.value;
        const auto generation = owner.queueGeneration();
        auto noEffects = [] { assert(writes == 0 && flushes == 0 && renames == 0 && creates == 0); };
        diskOverride = true; diskInfo = {};
        diskInfo.SectorsPerAllocationUnit = diskInfo.BytesPerSector = 1;
        diskInfo.ActualTotalAllocationUnits = 200'000'000'000ULL;
        diskInfo.ActualAvailableAllocationUnits = diskInfo.CallerAvailableAllocationUnits = 20'000'000'000ULL;
        pressureAllocationOverride = true;
        for (const auto used : {3'999'999'999ULL, 4'000'000'000ULL, 4'750'000'000ULL, 4'750'000'001ULL}) {
            pressureAllocation = used; inject(FileFault::none);
            const auto result = owner.queryStoragePressure();
            assert(diskChecks == 1); noEffects();
            if (used <= 4'750'000'000ULL) assert(result.ok() && *result.value == used * 100 / 5'000'000'000ULL);
            else assert(!result.ok() && result.nativeError == ERROR_DISK_FULL);
        }
        // Zero peak is observation only: equality admits the query, not the next physical group.
        pressureAllocation = 4'750'000'000ULL;
        assert(owner.queryStoragePressure().ok());
        assert(ProtectedCustodyMigrationTestPeer::pressureGroup(owner, 1).nativeError == ERROR_DISK_FULL);
        pressureAllocation = 4'000'000'000ULL;
        diskInfo.ActualAvailableAllocationUnits = diskInfo.CallerAvailableAllocationUnits = 10'000'000'000ULL;
        assert(owner.queryStoragePressure().ok());
        assert(ProtectedCustodyMigrationTestPeer::pressureGroup(owner, 1).nativeError == ERROR_DISK_FULL);
        --diskInfo.CallerAvailableAllocationUnits;
        assert(owner.queryStoragePressure().nativeError == ERROR_DISK_FULL);
        diskInfo.ActualAvailableAllocationUnits = diskInfo.CallerAvailableAllocationUnits = 20'000'000'000ULL;
        diskFailure = E_ACCESSDENIED; inject(FileFault::none);
        const auto disk = owner.queryStoragePressure();
        assert(disk.error == CustodyFileError::ioFailed && disk.nativeError == static_cast<std::uint32_t>(E_ACCESSDENIED)); noEffects();
        diskFailure = S_OK; findFailure = true; inject(FileFault::none);
        const auto enumeration = owner.queryStoragePressure();
        assert(!enumeration.ok() && enumeration.nativeError == ERROR_ACCESS_DENIED); noEffects();
        findFailure = false; cancellation->store(true); inject(FileFault::none);
        const auto cancelled = owner.queryStoragePressure();
        assert(!cancelled.ok() && cancelled.nativeError == ERROR_OPERATION_ABORTED); noEffects();
        cancellation->store(false); pressureAllocationOverride = false; diskOverride = false;
        inject(FileFault::none);
        assert(owner.queryStoragePressure().ok()); noEffects();
        assert(owner.queueGeneration() == generation && owner.readQueueValue(cancellation).ok());
        // A failed observation must not poison a genuine owner or cause deletion.
        auto package = owner.createPackage("query-retry", cancellation); assert(package.ok());
    }
    assert(CustodyOwnedMemory::usedBytes() == baseline);
}
void junction(const std::filesystem::path&, const std::filesystem::path&, SECURITY_ATTRIBUTES&);
void protectedQueueCandidate() {
    using Candidate = ProtectedUploadQueueCandidate;
    static_assert(!std::is_default_constructible_v<Candidate> && !std::is_copy_constructible_v<Candidate>);
    static_assert(std::is_same_v<decltype(std::declval<const Candidate&>().items()), const CustodyVector<Candidate::Item>&>);
    static_assert(std::is_same_v<decltype(Candidate::Item::packageDirectory), CustodyString>);
    const auto before = CustodyOwnedMemory::usedBytes();
    {
        Fixture f(CustodyRole::bootstrap, L"bootstrap");
        auto cancelled = std::make_shared<std::atomic<bool>>(false);
        auto queue = f.context; queue.role = CustodyRole::queue; queue.objectId[0] = 31;
        // Synthetic logical data; path text is NOT filesystem/effect authority.
        const std::string json = R"({"schema_version":"desktop-upload-queue.v4","items":[{"local_recording_id":"recording-a","directory_id":"directory-a","session_id":"session-a","package_directory":"C:\\synthetic\\recording-a","status":1,"accepted_bytes":[2,4,6],"attempts":3,"safe_reason":"upload_interrupted","owner_user_id":"","owner_workspace_id":"","meeting_id":"","media_revision_id":"","upload_session_id":"","server_status":"","processing_status":"","media_revision_status":"","updated_at_ms":0,"access_state":null}],"updated_at_ms":17,"deletion_operations":[],"purge_acknowledgements":[],"last_authenticated_context":null})";
        const CustodyBytes payload(json.begin(), json.end());
        assert(commitProtectedCustodyMetadata(f.root, "", queue, 0, payload, cancelled).state == CustodyCommitState::committed);
        CustodyBootstrapValue bootstrap; bootstrap.context = f.context; bootstrap.generation = 1; bootstrap.queueObjectId = queue.objectId;
        auto encoded = writeCustodyBootstrap(bootstrap, f.context, 1, queue.objectId); assert(encoded.ok());
        assert(commitProtectedCustodyMetadata(f.root, "", f.context, 0, *encoded.value, cancelled).state == CustodyCommitState::committed);
        auto parent = ProtectedCustodyBootstrapPair::read(f.root, cancelled); assert(parent.ok());
        auto input = ProtectedCustodyQueueInput::read(*parent.value, cancelled); assert(input.ok());
        inject(FileFault::none);
        auto result = ProtectedUploadQueueCandidate::read(*input.value, cancelled);
        if (!result.ok()) std::fprintf(stderr, "logical-queue error=%u native=%u\n", static_cast<unsigned>(result.error), result.nativeError);
        assert(result.ok()); // RED: genuine input, not compile-only missing API.
        assert(result.value->get()->items().size() == 1);
        const auto& item = result.value->get()->items()[0];
        assert(std::string_view(item.localRecordingId) == "recording-a");
        assert(item.status == UploadQueueStatus::uploading && item.attempts == 3);
        assert((item.acceptedBytes == std::array<std::uint64_t,3>{2,4,6}));
        assert(result.value->get()->updatedAtMs() == 17);
        assert(!writes && !reads && !opens && !flushes && !renames);
    }
    auto cancelled = std::make_shared<std::atomic<bool>>(false);
    const auto replace = [](std::string json, std::string_view from, std::string_view to) {
        const auto at = json.find(from); assert(at != std::string::npos);
        json.replace(at, from.size(), to); return json;
    };
    const auto text = [](const CustodyBytes& bytes) {
        return std::string_view(reinterpret_cast<const char*>(bytes.data()), bytes.size());
    };
    const std::string item = R"({"local_recording_id":"recording-a","directory_id":"directory-a","session_id":"session-a","package_directory":"C:\\synthetic\\\u043f\u0430\u043f\u043a\u0430-\ud83d\ude00","status":4,"accepted_bytes":[18446744073709551615,4,6],"attempts":4294967295,"safe_reason":"upload_interrupted","owner_user_id":"11111111-1111-4111-8111-111111111111","owner_workspace_id":"22222222-2222-4222-8222-222222222222","meeting_id":"meeting-a","media_revision_id":"revision-a","upload_session_id":"upload-a","server_status":"uploaded","processing_status":"processing","media_revision_status":"accepted","updated_at_ms":123,"access_state":null})";
    const std::string operation = R"({"operation_id":"33333333-3333-4333-8333-333333333333","target":"meeting","target_id":"44444444-4444-4444-8444-444444444444","actor_user_id":"11111111-1111-4111-8111-111111111111","workspace_id":"22222222-2222-4222-8222-222222222222","server_origin":"https:\/\/example.test","phase":3,"requested_at_ms":100,"updated_at_ms":200,"attempts":3,"next_attempt_at_ms":300,"receipt_request_id":"55555555-5555-4555-8555-555555555555","safe_reason":"accepted"})";
    const std::string ack = R"({"task_id":"66666666-6666-4666-8666-666666666666","meeting_id":"44444444-4444-4444-8444-444444444444","acknowledged_at_ms":900})";
    const auto ledger = [&](std::string_view rows, std::string_view operations, std::string_view acks) {
        return std::string(R"({"schema_version":"desktop-upload-queue.v4","items":[)") + std::string(rows) +
            R"(],"updated_at_ms":17,"deletion_operations":[)" + std::string(operations) +
            R"(],"purge_acknowledgements":[)" + std::string(acks) + R"(],"last_authenticated_context":null})";
    };
    const auto full = ledger(item, operation, ack);
    // An older ledger version is never read: it is malformed input.
    const auto olderVersion = replace(full, "desktop-upload-queue.v4", "desktop-upload-queue.v3");
    const auto setup = [&](Fixture& f, std::initializer_list<std::string_view> documents) {
        auto queue = f.context; queue.role = CustodyRole::queue; queue.objectId[0] = 31;
        std::uint64_t generation = 0;
        for (const auto json : documents) {
            const CustodyBytes bytes(json.begin(), json.end());
            assert(commitProtectedCustodyMetadata(f.root, "", queue, generation, bytes, cancelled).state == CustodyCommitState::committed);
            ++generation;
        }
        CustodyBootstrapValue bootstrap; bootstrap.context = f.context; bootstrap.generation = 1; bootstrap.queueObjectId = queue.objectId;
        auto bytes = writeCustodyBootstrap(bootstrap, f.context, 1, queue.objectId); assert(bytes.ok());
        assert(commitProtectedCustodyMetadata(f.root, "", f.context, 0, *bytes.value, cancelled).state == CustodyCommitState::committed);
        return queue;
    };
    const auto readInput = [&](Fixture& f) {
        auto parent = ProtectedCustodyBootstrapPair::read(f.root, cancelled); assert(parent.ok());
        auto input = ProtectedCustodyQueueInput::read(*parent.value, cancelled); assert(input.ok());
        return input; // Genuine parent/leases are held by input after this local reset.
    };
    const auto artifacts = [](const Fixture& f) {
        std::vector<std::pair<std::filesystem::path, std::string>> result;
        for (const auto& directory : {f.object(), f.root / L".custody-v1" / L"queue"}) {
            for (const auto& entry : std::filesystem::directory_iterator(directory)) {
                std::ifstream stream(entry.path(), std::ios::binary); assert(stream);
                const std::string bytes(std::istreambuf_iterator<char>(stream), {});
                result.emplace_back(entry.path(), sha256(bytes));
            }
        }
        std::sort(result.begin(), result.end()); return result;
    };
    const auto assertFull = [](const Candidate& value) {
        assert(value.items().size() == 1 && value.deletionOperations().size() == 1 && value.purgeAcknowledgements().size() == 1);
        const auto& row = value.items()[0];
        assert(std::string_view(row.localRecordingId) == "recording-a" && std::string_view(row.directoryId) == "directory-a");
        assert(std::string_view(row.sessionId) == "session-a" && row.status == UploadQueueStatus::uploaded);
        assert((row.acceptedBytes == std::array<std::uint64_t, 3>{std::numeric_limits<std::uint64_t>::max(), 4, 6}));
        assert(row.attempts == std::numeric_limits<std::uint32_t>::max() && row.updatedAtMs == 123);
        assert(std::string_view(row.packageDirectory) == "C:\\synthetic\\\xd0\xbf\xd0\xb0\xd0\xbf\xd0\xba\xd0\xb0-\xf0\x9f\x98\x80");
        assert(std::string_view(row.safeReason) == "upload_interrupted");
        assert(std::string_view(row.ownerUserId) == "11111111-1111-4111-8111-111111111111");
        assert(std::string_view(row.ownerWorkspaceId) == "22222222-2222-4222-8222-222222222222");
        assert(std::string_view(row.meetingId) == "meeting-a" && std::string_view(row.mediaRevisionId) == "revision-a");
        assert(std::string_view(row.uploadSessionId) == "upload-a" && std::string_view(row.serverStatus) == "uploaded");
        assert(std::string_view(row.processingStatus) == "processing" && std::string_view(row.mediaRevisionStatus) == "accepted");
        const auto& op = value.deletionOperations()[0];
        assert(std::string_view(op.operationId) == "33333333-3333-4333-8333-333333333333" && op.target == DeletionTarget::meeting);
        assert(std::string_view(op.targetId) == "44444444-4444-4444-8444-444444444444");
        assert(std::string_view(op.actorUserId) == std::string_view(row.ownerUserId) && std::string_view(op.workspaceId) == std::string_view(row.ownerWorkspaceId));
        assert(std::string_view(op.serverOrigin) == "https://example.test" && op.phase == DeletionOperationPhase::accepted);
        assert(op.requestedAtMs == 100 && op.updatedAtMs == 200 && op.attemptCount == 3 && op.nextAttemptAtMs == 300);
        assert(std::string_view(op.receiptRequestId) == "55555555-5555-4555-8555-555555555555" && std::string_view(op.safeReason) == "accepted");
        const auto& a = value.purgeAcknowledgements()[0];
        assert(std::string_view(a.taskId) == "66666666-6666-4666-8666-666666666666");
        assert(std::string_view(a.meetingId) == std::string_view(op.targetId) && a.acknowledgedAtMs == 900);
        assert(value.updatedAtMs() == 17);
    };
    const auto check = [&](std::string_view json, bool valid, std::string_view omitted = {}) {
        const auto baseline = CustodyOwnedMemory::usedBytes();
        {
            Fixture f(CustodyRole::bootstrap, L"bootstrap"); setup(f, {json});
            auto input = readInput(f); const auto held = CustodyOwnedMemory::usedBytes();
            const auto snapshot = artifacts(f); inject(FileFault::none);
            auto result = Candidate::read(*input.value, cancelled);
            assert(result.ok() == valid);
            if (!valid) assert(!result.value && result.error == CustodyFileError::invalidContent && result.nativeError != ERROR_OPERATION_ABORTED);
            else {
                assert(result.value->get()->input() == *input.value);
                const auto& row = result.value->get()->items()[0];
                if (omitted == "updated_at_ms") assert(row.updatedAtMs == 0);
                for (const auto& field : std::array<std::pair<std::string_view, const CustodyString*>, 6>{{
                    {"meeting_id", &row.meetingId}, {"media_revision_id", &row.mediaRevisionId}, {"upload_session_id", &row.uploadSessionId},
                    {"server_status", &row.serverStatus}, {"processing_status", &row.processingStatus}, {"media_revision_status", &row.mediaRevisionStatus}}})
                    if (field.first == omitted) assert(field.second->empty());
            }
            assert(writerIoCounts() == (std::array<unsigned, 8>{}));
            assert(text(input.value->get()->payloads()[0]) == json && text(input.value->get()->payloads()[1]) == json);
            result.value.reset(); assert(CustodyOwnedMemory::usedBytes() == held && artifacts(f) == snapshot);
        }
        assert(CustodyOwnedMemory::usedBytes() == baseline);
    };
    assert(Candidate::read({}, cancelled).error == CustodyFileError::invalidInput);
    const auto g1 = replace(full, "\"updated_at_ms\":17", "\"updated_at_ms\":11");
    const auto g2 = replace(full, "\"updated_at_ms\":17", "\"updated_at_ms\":22");
    const auto g3 = replace(full, "\"updated_at_ms\":17", "\"updated_at_ms\":33");
    for (const auto generation : {1U, 2U, 3U}) {
        Fixture f(CustodyRole::bootstrap, L"bootstrap");
        const auto queue = generation == 1 ? setup(f, {g1}) : generation == 2 ? setup(f, {g1, g2}) : setup(f, {g1, g2, g3});
        auto parent = ProtectedCustodyBootstrapPair::read(f.root, cancelled); assert(parent.ok());
        auto input = ProtectedCustodyQueueInput::read(*parent.value, cancelled); assert(input.ok());
        const auto* genuine = input.value->get(); const auto held = CustodyOwnedMemory::usedBytes();
        const auto snapshot = artifacts(f); inject(FileFault::none);
        auto result = Candidate::read(*input.value, cancelled); assert(result.ok());
        const auto& value = **result.value; const auto& retained = *value.input();
        assert(&retained == genuine && value.updatedAtMs() == generation * 11);
        assert(retained.context().storeId == queue.storeId && retained.context().objectId == queue.objectId && retained.context().role == CustodyRole::queue);
        assert(retained.indices().selectedSlot == (generation == 2 ? 1U : 0U));
        assert(retained.indices().indices[0].generation == (generation == 3 ? 3U : 1U));
        assert(retained.indices().indices[1].generation == (generation == 1 ? 1U : 2U));
        assert(text(retained.payloads()[0]) == (generation == 3 ? g3 : g1));
        assert(text(retained.payloads()[1]) == (generation == 1 ? g1 : g2));
        assert(writerIoCounts() == (std::array<unsigned, 8>{}));
        result.value.reset(); assert(CustodyOwnedMemory::usedBytes() == held);
        result = Candidate::read(*input.value, cancelled); assert(result.ok());
        auto last = *result.value;
        input.value.reset(); parent.value.reset(); result.value.reset();
        assert(last->input().get() == genuine && last->items().size() == 1);
        assert(!ProtectedCustodyFiles::open(f.root, "", queue, CustodyFileAccess::writeExisting).ok());
        assert(!f.open(CustodyFileAccess::writeExisting).ok());
        assert(artifacts(f) == snapshot);
        last.reset();
        assert(ProtectedCustodyFiles::open(f.root, "", queue, CustodyFileAccess::writeExisting).ok());
        assert(f.open(CustodyFileAccess::writeExisting).ok());
    }
    // Logical malformed peer, with genuine DPAPI/index/hash validation already
    // successful. Both selected slots and either bad peer must reject all data.
    for (const bool third : {false, true}) for (const bool badSelected : {false, true}) for (const bool badOlder : {false, true}) {
        Fixture f(CustodyRole::bootstrap, L"bootstrap");
        const auto malformed = (badOlder ? olderVersion : full) + " trailing";
        const auto& previous = badSelected ? full : malformed;
        const auto& current = badSelected ? malformed : full;
        if (third) setup(f, {g1, previous, current}); else setup(f, {previous, current});
        auto input = readInput(f); const auto held = CustodyOwnedMemory::usedBytes();
        const auto snapshot = artifacts(f); inject(FileFault::none);
        const auto result = Candidate::read(*input.value, cancelled);
        assert(!result.ok() && !result.value && result.error == CustodyFileError::invalidContent);
        assert(CustodyOwnedMemory::usedBytes() == held && writerIoCounts() == (std::array<unsigned, 8>{}));
        assert(text(input.value->get()->payloads()[third ? 0 : 1]) == current);
        assert(text(input.value->get()->payloads()[third ? 1 : 0]) == previous && artifacts(f) == snapshot);
    }
    {
        Fixture f(CustodyRole::bootstrap, L"bootstrap"); setup(f, {full});
        auto input = readInput(f); auto result = Candidate::read(*input.value, cancelled); assert(result.ok()); assertFull(**result.value);
    }
    for (const bool olderSelected : {false, true}) {
        // A pair holding an older ledger version is refused as a whole.
        Fixture f(CustodyRole::bootstrap, L"bootstrap");
        if (olderSelected) setup(f, {full, olderVersion}); else setup(f, {olderVersion, full});
        auto input = readInput(f); const auto held = CustodyOwnedMemory::usedBytes();
        const auto snapshot = artifacts(f); inject(FileFault::none);
        const auto result = Candidate::read(*input.value, cancelled);
        assert(!result.ok() && !result.value && result.error == CustodyFileError::invalidContent);
        assert(CustodyOwnedMemory::usedBytes() == held && writerIoCounts() == (std::array<unsigned, 8>{}) && artifacts(f) == snapshot);
    }
    {
        const std::string minimal = R"({"local_recording_id":"minimal","directory_id":"directory","session_id":"session","package_directory":"../unadmitted","status":1,"accepted_bytes":[0,0,0],"attempts":0,"safe_reason":"","owner_user_id":"","owner_workspace_id":"","meeting_id":"","media_revision_id":"","upload_session_id":"","server_status":"","processing_status":"","media_revision_status":"","updated_at_ms":0,"access_state":null})";
        const auto json = ledger(minimal, "", "");
        Fixture f(CustodyRole::bootstrap, L"bootstrap"); setup(f, {json});
        auto input = readInput(f); const auto snapshot = artifacts(f); inject(FileFault::none);
        auto result = Candidate::read(*input.value, cancelled); assert(result.ok());
        const auto& row = result.value->get()->items()[0];
        assert(row.status == UploadQueueStatus::uploading && row.safeReason.empty() && !row.attempts && !row.updatedAtMs);
        assert(row.ownerUserId.empty() && row.ownerWorkspaceId.empty() && row.meetingId.empty() && row.mediaRevisionId.empty() && row.uploadSessionId.empty());
        assert(row.serverStatus.empty() && row.processingStatus.empty() && row.mediaRevisionStatus.empty());
        assert(result.value->get()->deletionOperations().empty() && result.value->get()->purgeAcknowledgements().empty());
        assert(writerIoCounts() == (std::array<unsigned, 8>{}) && artifacts(f) == snapshot);
        // A row that omits any current key is refused, not completed with defaults.
        const std::string shortRow = R"({"local_recording_id":"minimal","directory_id":"directory","session_id":"session","package_directory":"../unadmitted","status":1,"accepted_bytes":[0,0,0],"attempts":0,"safe_reason":""})";
        check(ledger(shortRow, "", ""), false);
    }
    // Missing owner fields are not proof of a signed-out Start. Exercise the
    // shared parser through genuine protected reads and the queue service.
    // Both owner keys are mandatory in the current ledger.
    for (const auto reason : {"", "capture_owner_unknown", "capture_prepared"}) {
        for (const auto owners : {"", R"(,"owner_user_id":"","owner_workspace_id":"")",
            R"(,"owner_user_id":"11111111-1111-4111-8111-111111111111","owner_workspace_id":"22222222-2222-4222-8222-222222222222")",
            R"(,"owner_user_id":"")", R"(,"owner_workspace_id":"")",
            R"(,"owner_user_id":null,"owner_workspace_id":"")"}) {
            const bool present = std::string_view(owners).find("owner_user_id") != std::string_view::npos &&
                std::string_view(owners).find("owner_workspace_id") != std::string_view::npos;
            const bool valid = present && std::string_view(owners).find("null") == std::string_view::npos;
            const auto baseline = CustodyOwnedMemory::usedBytes();
            {
                Fixture f(CustodyRole::bootstrap, L"bootstrap");
                const auto row = std::string(R"({"local_recording_id":"presence","directory_id":"directory","session_id":"session","package_directory":")") +
                    (f.root / L"package").generic_u8string() + R"(","status":5,"accepted_bytes":[0,0,0],"attempts":0,"safe_reason":")" + reason + '"' + owners +
                    R"(,"meeting_id":"","media_revision_id":"","upload_session_id":"","server_status":"","processing_status":"","media_revision_status":"","updated_at_ms":0,"access_state":null})";
                const auto json = ledger(row, "", "");
                std::fprintf(stderr, "owner-presence schema=4 reason=%s explicit_pair=%u valid=%u\n", reason,
                    static_cast<unsigned>(present), static_cast<unsigned>(valid));
                check(json, valid);
                const auto path = f.root / L"presence.json";
                f.write(path, CustodyBytes(json.begin(), json.end()));
                unsigned rewritten = 0;
                std::string serialized;
                DesktopUploadQueueService standard(path, f.root, [&](const auto&, const auto&, auto bytes) { ++rewritten; serialized = bytes; return true; });
                assert(standard.load() == valid && rewritten == 0U);
                if (valid) {
                    assert(standard.items().size() == 1 && standard.items()[0].safeReason == reason);
                    const bool owned = std::string_view(owners).find("11111111") != std::string_view::npos;
                    assert(standard.items()[0].ownerUserId == (owned ? "11111111-1111-4111-8111-111111111111" : ""));
                    assert(standard.items()[0].ownerWorkspaceId == (owned ? "22222222-2222-4222-8222-222222222222" : ""));
                } else {
                    assert(standard.items().empty() && !std::filesystem::exists(path));
                    std::ifstream preserved((std::filesystem::path(path) += ".quarantine"), std::ios::binary); assert(preserved);
                    assert(std::string(std::istreambuf_iterator<char>(preserved), {}) == json);
                }
                // Either malformed peer must reject the complete pair, even if
                // selection would otherwise choose the well-formed generation.
                if (std::string_view(reason) == "capture_prepared" && std::string_view(owners).empty()) {
                    for (const bool badSelected : {false, true}) {
                        Fixture peer(CustodyRole::bootstrap, L"bootstrap");
                        const auto good = replace(json, R"("safe_reason":"capture_prepared")", R"("safe_reason":"capture_owner_unknown")");
                        if (badSelected) setup(peer, {good, json}); else setup(peer, {json, good});
                        auto input = readInput(peer); const auto held = CustodyOwnedMemory::usedBytes();
                        const auto snapshot = artifacts(peer); inject(FileFault::none);
                        const auto result = Candidate::read(*input.value, cancelled);
                        assert(!result.ok() && !result.value && result.error == CustodyFileError::invalidContent);
                        assert(CustodyOwnedMemory::usedBytes() == held && writerIoCounts() == (std::array<unsigned, 8>{}));
                        assert(artifacts(peer) == snapshot);
                    }
                }
            }
            assert(CustodyOwnedMemory::usedBytes() == baseline);
        }
    }
    // The current ledger is a closed schema: a row that omits a key or carries a
    // nested extension is refused.
    for (const auto key : {"meeting_id", "media_revision_id", "upload_session_id", "server_status", "processing_status", "media_revision_status", "updated_at_ms"}) {
        const auto begin = item.find(std::string("\"") + key + "\":"); assert(begin != std::string::npos);
        const auto end = item.find(',', begin);
        const auto token = item.substr(begin, (end == std::string::npos ? item.size()-1 : end) - begin);
        check(ledger(replace(item, token, "\"extra\":{" + token + "}"), operation, ack), false);
        for (const auto invalid : {"null", "{}", "-1"})
            check(ledger(replace(item, token, std::string("\"") + key + "\":" + invalid), operation, ack), false);
    }
    for (const auto& change : std::initializer_list<std::pair<std::string, std::string>>{
        {"\"status\":4", "\"status\":7"}, {"\"attempts\":4294967295", "\"attempts\":4294967296"},
        {"[18446744073709551615,4,6]", "[18446744073709551616,4,6]"}, {"[18446744073709551615,4,6]", "[1,2]"},
        {"[18446744073709551615,4,6]", "[1,2,3,4]"}, {"[18446744073709551615,4,6]", "[1,-2,3]"},
        {"\"local_recording_id\":\"recording-a\"", "\"local_recording_id\":\"recording-a\",\"local_recording_id\":\"other\""},
        {"\"owner_workspace_id\":\"22222222-2222-4222-8222-222222222222\"", "\"owner_workspace_id\":\"\""},
        {"\"receipt_request_id\":\"55555555-5555-4555-8555-555555555555\"", "\"receipt_request_id\":\"\""},
        {"\"next_attempt_at_ms\":300", "\"next_attempt_at_ms\":199"},
        {"\"updated_at_ms\":200", "\"updated_at_ms\":99"},
        {"\"server_origin\":\"https:\\/\\/example.test\"", "\"server_origin\":\"https://example.test/path\""},
        {"\"task_id\":\"66666666-6666-4666-8666-666666666666\"", "\"task_id\":null"},
        {"\"acknowledged_at_ms\":900", "\"acknowledged_at_ms\":1.5"},
        {"],\"updated_at_ms\":17", "],\"updated_at_ms\":-1"},
        {"],\"updated_at_ms\":17", "],\"updated_at_ms\":1e0"},
        {"],\"updated_at_ms\":17", "],\"updated_at_ms\":1234567890123456789"},
        {"],\"updated_at_ms\":17", "],\"updated_at_ms\":"}}) check(replace(full, change.first, change.second), false);
    check(full.substr(0, full.find("],\"updated_at_ms\":17") + std::string_view("],\"updated_at_ms\":17").size()), false);
    check(ledger(item + ',' + item, operation, ack), false);
    check(ledger(item, operation + ',' + operation, ack), false);
    check(ledger(item, operation, ack + ',' + ack), false);
    check(replace(full, "],\"updated_at_ms\":17", "],\"updated_at_ms\":17,\"updated_at_ms\":17"), false);
    check(replace(full, "\"purge_acknowledgements\":[", "\"deletion_operations\":[],\"purge_acknowledgements\":["), false);
    check(ledger(replace(item, "\"local_recording_id\":\"recording-a\"", R"("extra":{"local_recording_id":"recording-a"})"), operation, ack), false);
    check(ledger(replace(item, "\"local_recording_id\":\"recording-a\"", R"("local_recording_id":"\u0072ecording-a")"), operation, ack), true);
    // The current reader decodes escapes before validating, so an escaped owner id that decodes to a valid id is accepted.
    check(replace(full, "\"owner_user_id\":\"11111111", "\"owner_user_id\":\"\\u00311111111"), true);
    for (const auto escaped : {R"(\n)", R"(\r)", R"(\t)", R"(\u0000)", R"(\ud800)", R"(\udc00)", R"(\q)"})
        check(ledger(replace(item, R"(\u043f\u0430\u043f\u043a\u0430-\ud83d\ude00)", escaped), operation, ack), false);
    for (const auto& path : {std::string(4097, 'a'), std::string("\xc0\xaf"), std::string("raw\nnewline")})
        check(ledger(replace(item, R"(\u043f\u0430\u043f\u043a\u0430-\ud83d\ude00)", path), operation, ack), false);
    check(ledger(replace(item, R"(C:\\synthetic\\\u043f\u0430\u043f\u043a\u0430-\ud83d\ude00)", "../outside"), operation, ack), true);
    check(replace(full, "\"updated_at_ms\":17", "\"updated_at_ms\":999999999999999999"), true);
    {
        // Compare the same v4 fixture with the existing std aliases. The path
        // belongs to this generated root so the load does not quarantine it.
        Fixture f(CustodyRole::bootstrap, L"bootstrap");
        const auto package = f.root / L"package";
        const auto parityItem = replace(item, R"(C:\\synthetic\\\u043f\u0430\u043f\u043a\u0430-\ud83d\ude00)", package.generic_u8string());
        const auto json = ledger(parityItem, operation, ack);
        setup(f, {json});
        const auto path = f.root / L"comparison.json"; f.write(path, CustodyBytes(json.begin(), json.end()));
        unsigned rewritten = 0;
        DesktopUploadQueueService standard(path, f.root, [&](const auto&, const auto&, auto) { ++rewritten; return true; });
        assert(standard.load() && rewritten == 0U);
        auto input = readInput(f); auto result = Candidate::read(*input.value, cancelled); assert(result.ok());
        const auto& a = result.value->get()->items()[0]; const auto& b = standard.items()[0];
        assert(std::string_view(a.localRecordingId) == b.localRecordingId && std::string_view(a.directoryId) == b.directoryId && std::string_view(a.sessionId) == b.sessionId);
        assert(std::filesystem::u8path(a.packageDirectory.begin(), a.packageDirectory.end()) == b.packageDirectory);
        assert(a.status == b.status && a.acceptedBytes == b.acceptedBytes && a.attempts == b.attempts && a.updatedAtMs == b.updatedAtMs);
        assert(std::string_view(a.safeReason) == b.safeReason && std::string_view(a.ownerUserId) == b.ownerUserId && std::string_view(a.ownerWorkspaceId) == b.ownerWorkspaceId);
        assert(std::string_view(a.meetingId) == b.meetingId && std::string_view(a.mediaRevisionId) == b.mediaRevisionId && std::string_view(a.uploadSessionId) == b.uploadSessionId);
        assert(std::string_view(a.serverStatus) == b.serverStatus && std::string_view(a.processingStatus) == b.processingStatus && std::string_view(a.mediaRevisionStatus) == b.mediaRevisionStatus);
        assert(result.value->get()->deletionOperations().size() == standard.deletionOperations().size());
        assert(result.value->get()->purgeAcknowledgements().size() == standard.localPurgeAcknowledgements().size());
        {
            const auto& op = result.value->get()->deletionOperations()[0]; const auto& old = standard.deletionOperations()[0];
            assert(std::string_view(op.operationId) == old.operationId && op.target == old.target && std::string_view(op.targetId) == old.targetId);
            assert(std::string_view(op.actorUserId) == old.actorUserId && std::string_view(op.workspaceId) == old.workspaceId && std::string_view(op.serverOrigin) == old.serverOrigin);
            assert(op.phase == old.phase && op.requestedAtMs == old.requestedAtMs && op.updatedAtMs == old.updatedAtMs && op.attemptCount == old.attemptCount && op.nextAttemptAtMs == old.nextAttemptAtMs);
            assert(std::string_view(op.receiptRequestId) == old.receiptRequestId && std::string_view(op.safeReason) == old.safeReason);
            const auto& purge = result.value->get()->purgeAcknowledgements()[0]; const auto& oldPurge = standard.localPurgeAcknowledgements()[0];
            assert(std::string_view(purge.taskId) == oldPurge.taskId && std::string_view(purge.meetingId) == oldPurge.meetingId && purge.acknowledgedAtMs == oldPurge.acknowledgedAtMs);
        }
    }
    {
        // Real non-SSO strings, parser array scratch and growth
        // of all three result vectors. Every operator-new ordinal is cut below;
        // semantic attribution of each ordinal still requires source review.
        std::string rows, operations, acks;
        for (unsigned i = 0; i < 4; ++i) {
            auto row = replace(item, "recording-a", "recording-" + std::to_string(i));
            row = replace(row, R"(C:\\synthetic\\\u043f\u0430\u043f\u043a\u0430-\ud83d\ude00)", std::string(2048, 'p'));
            row = replace(row, "directory-a", std::string(200, 'd'));
            if (i) { rows += ','; operations += ','; acks += ','; }
            rows += row;
            operations += replace(operation, "33333333", "3333333" + std::to_string(i));
            acks += replace(ack, "66666666", "6666666" + std::to_string(i));
        }
        const auto large = ledger(rows, operations, acks);
        Fixture f(CustodyRole::bootstrap, L"bootstrap"); const auto queue = setup(f, {full, large});
        auto input = readInput(f); const auto held = CustodyOwnedMemory::usedBytes();
        const auto snapshot = artifacts(f);
        const auto queueIdentity = f.root / L".custody-v1" / L"queue" / L"id.bin";
        const auto bootstrapIdentity = f.object() / L"id.bin";
        const auto assertLeases = [&] {
            for (const auto& path : {queueIdentity, bootstrapIdentity}) {
                const auto handle = CreateFileW(path.c_str(), GENERIC_WRITE,
                    FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr, OPEN_EXISTING, 0, nullptr);
                assert(handle == INVALID_HANDLE_VALUE && GetLastError() == ERROR_SHARING_VIOLATION);
            }
        };
        const auto assertFailure = [&](const auto& result, CustodyFileError error, std::uint32_t native = 0) {
            assert(!result.ok() && !result.value && result.error == error && result.nativeError == native);
            assert(CustodyOwnedMemory::usedBytes() == held && writerIoCounts() == (std::array<unsigned, 8>{}));
            assert(text(input.value->get()->payloads()[0]) == full && text(input.value->get()->payloads()[1]) == large);
            assertLeases();
            std::array<CustodyNativeJob, 4> jobs; for (const auto& job : jobs) assert(job); // Read really completed.
        };
        inject(FileFault::none);
        assertFailure(Candidate::read(*input.value, {}), CustodyFileError::invalidInput);
        cancelled->store(true);
        assertFailure(Candidate::read(*input.value, cancelled), CustodyFileError::ioFailed, ERROR_OPERATION_ABORTED);
        cancelled->store(false);
        {
            std::array<CustodyNativeJob, 4> jobs; for (const auto& job : jobs) assert(job);
            const auto refused = Candidate::read(*input.value, cancelled);
            assert(!refused.ok() && refused.error == CustodyFileError::allocationFailed && !refused.value);
            assert(CustodyOwnedMemory::usedBytes() == held && writerIoCounts() == (std::array<unsigned, 8>{}));
        }
        {
            // Reserve actual bytes, not a guessed input-size cost. Keep the BOTH
            // input alive; pressure releases to this baseline before retry.
            CustodyAllocator<std::uint8_t> allocator;
            const auto count = CustodyOwnedMemory::limit - held - 512;
            auto* pressure = allocator.allocate(count);
            const auto used = CustodyOwnedMemory::usedBytes();
            const auto failed = Candidate::read(*input.value, cancelled);
            assert(!failed.ok() && !failed.value && failed.error == CustodyFileError::allocationFailed);
            assert(CustodyOwnedMemory::usedBytes() == used && writerIoCounts() == (std::array<unsigned, 8>{}));
            assertLeases(); allocator.deallocate(pressure, count);
            assert(CustodyOwnedMemory::usedBytes() == held);
        }
        const auto invoke = [&](std::size_t failAt, std::size_t cancelAt) {
            queueAllocation = {true, false, 0, failAt, cancelAt, cancelled.get(), queueIdentity.c_str(), bootstrapIdentity.c_str()};
            auto result = Candidate::read(*input.value, cancelled);
            queueAllocation.active = false;
            return result;
        };
        auto retained = invoke(0, 0); assert(retained.ok());
        const auto allocations = queueAllocation.calls; assert(allocations > 4);
        assert(retained.value->get()->items().size() == 4 && retained.value->get()->deletionOperations().size() == 4 && retained.value->get()->purgeAcknowledgements().size() == 4);
        // A previous published snapshot remains unchanged across each refusal.
        retained.value.reset(); assert(CustodyOwnedMemory::usedBytes() == held);
        auto previous = Candidate::read(*input.value, cancelled); assert(previous.ok());
        const auto withPrevious = CustodyOwnedMemory::usedBytes();
        for (std::size_t ordinal = 1; ordinal <= allocations; ++ordinal) {
            const auto failed = invoke(ordinal, 0);
            assert(queueAllocation.hit && !failed.ok() && !failed.value && failed.error == CustodyFileError::allocationFailed);
            assert(CustodyOwnedMemory::usedBytes() == withPrevious && writerIoCounts() == (std::array<unsigned, 8>{}));
            assert(previous.value->get()->items()[0].packageDirectory.size() == 2048);
            assert(previous.value->get()->items()[0].status == UploadQueueStatus::uploaded && previous.value->get()->updatedAtMs() == 17);
            assert(previous.value->get()->input() == *input.value); assertLeases();
            {
                std::array<CustodyNativeJob, 4> jobs; for (const auto& job : jobs) assert(job);
            }
            auto retry = Candidate::read(*input.value, cancelled); assert(retry.ok());
            assert(retry.value->get()->items().size() == 4 && retry.value->get()->deletionOperations().size() == 4 && retry.value->get()->purgeAcknowledgements().size() == 4);
            retry.value.reset(); assert(CustodyOwnedMemory::usedBytes() == withPrevious);
        }
        previous.value.reset(); assert(CustodyOwnedMemory::usedBytes() == held);
        // Deterministic cancellation at first/middle/last actual allocation.
        // This does not observe allocation-free whitespace/digits/objectEnd/
        // duplicate-scan polling, or identify the exact final poll instruction.
        for (const auto ordinal : {std::size_t{1}, allocations / 2, allocations}) {
            const auto stopped = invoke(0, ordinal); assert(queueAllocation.hit);
            assertFailure(stopped, CustodyFileError::ioFailed, ERROR_OPERATION_ABORTED);
            cancelled->store(false);
            auto retry = Candidate::read(*input.value, cancelled); assert(retry.ok());
            retry.value.reset(); assert(CustodyOwnedMemory::usedBytes() == held);
        }
        assert(artifacts(f) == snapshot && input.value->get()->context().objectId == queue.objectId);
        queueAllocation = {};
        std::fprintf(stderr, "logical-queue actual allocation cuts=%zu; cancel cuts=first/middle/last; allocation-free polling requires source review\n", allocations);
    }
    assert(CustodyOwnedMemory::usedBytes() == before);
}

void protectedQueueInput() {
    inject(FileFault::none);
    const auto before = CustodyOwnedMemory::usedBytes();
    auto cancelled = std::make_shared<std::atomic<bool>>(false);
    assert(ProtectedCustodyQueueInput::read({}, cancelled).error == CustodyFileError::invalidInput);
    {
        Fixture f(CustodyRole::bootstrap, L"bootstrap");
        auto queue = f.context; queue.role = CustodyRole::queue; queue.objectId[0] = 31;
        const CustodyBytes bytes{1, 2, 3}; // Physical input only; deliberately NOT semantic ledger proof.
        assert(commitProtectedCustodyMetadata(f.root, "", queue, 0, bytes, cancelled).state == CustodyCommitState::committed);
        CustodyBootstrapValue bootstrap; bootstrap.context = f.context; bootstrap.generation = 1;
        bootstrap.queueObjectId = queue.objectId;
        auto json = writeCustodyBootstrap(bootstrap, f.context, 1, queue.objectId); assert(json.ok());
        assert(commitProtectedCustodyMetadata(f.root, "", f.context, 0, *json.value, cancelled).state == CustodyCommitState::committed);
        auto parent = ProtectedCustodyBootstrapPair::read(f.root, cancelled); assert(parent.ok());
        auto input = ProtectedCustodyQueueInput::read(*parent.value, cancelled);
        if (!input.ok()) std::fprintf(stderr, "queue-input error=%u native=%u\n", static_cast<unsigned>(input.error), input.nativeError);
        assert(input.ok());
        assert(input.value->get()->payloads()[0] == bytes && input.value->get()->payloads()[1] == bytes);
        assert(input.value->get()->context().storeId == queue.storeId && input.value->get()->context().objectId == queue.objectId);
        parent.value.reset();
        assert(!ProtectedCustodyFiles::open(f.root, "", queue, CustodyFileAccess::writeExisting).ok());
        assert(!f.open(CustodyFileAccess::writeExisting).ok());
        input.value.reset();
        assert(ProtectedCustodyFiles::open(f.root, "", queue, CustodyFileAccess::writeExisting).ok());
    }
    const auto setup = [&](Fixture& f, std::size_t length, bool next) {
        auto queue = f.context; queue.role = CustodyRole::queue; queue.objectId[0] = 31;
        const CustodyBytes bytes{1, 2, 3};
        assert(commitProtectedCustodyMetadata(f.root, "", queue, 0, bytes, cancelled).state == CustodyCommitState::committed);
        if (next) {
            const CustodyBytes replacement(length, 7);
            assert(commitProtectedCustodyMetadata(f.root, "", queue, 1, replacement, cancelled).state == CustodyCommitState::committed);
        }
        CustodyBootstrapValue bootstrap; bootstrap.context = f.context; bootstrap.generation = 1; bootstrap.queueObjectId = queue.objectId;
        auto json = writeCustodyBootstrap(bootstrap, f.context, 1, queue.objectId); assert(json.ok());
        assert(commitProtectedCustodyMetadata(f.root, "", f.context, 0, *json.value, cancelled).state == CustodyCommitState::committed);
        return queue;
    };
    for (const auto length : {std::size_t(ProtectedCustodyCodec::blockBytes + 31), std::size_t(4 * 1024 * 1024)}) {
        Fixture f(CustodyRole::bootstrap, L"bootstrap"); const auto queue = setup(f, length, true);
        auto parent = ProtectedCustodyBootstrapPair::read(f.root, cancelled); assert(parent.ok());
        inject(FileFault::none);
        auto input = ProtectedCustodyQueueInput::read(*parent.value, cancelled); assert(input.ok());
        assert(input.value->get()->indices().selectedSlot == 1 && input.value->get()->indices().indices[1].generation == 2);
        assert(input.value->get()->payloads()[0] == CustodyBytes({1,2,3}));
        assert(input.value->get()->payloads()[1] == CustodyBytes(length, 7));
        assert(!writes && !flushes && !renames && !searches);
        input.value.reset(); parent.value.reset();
        const CustodyBytes oversized(4 * 1024 * 1024 + 1, 7);
        const auto refused = commitProtectedCustodyMetadata(f.root, "", queue, 2, oversized, cancelled);
        assert(refused.state == CustodyCommitState::notCommitted && refused.error == CustodyFileError::invalidInput);
    }
    {
        Fixture f(CustodyRole::bootstrap, L"bootstrap"); setup(f, 0, false);
        auto parent = ProtectedCustodyBootstrapPair::read(f.root, cancelled); assert(parent.ok());
        inject(FileFault::none);
        assert(ProtectedCustodyQueueInput::read(*parent.value, {}).error == CustodyFileError::invalidInput && !reads);
        cancelled->store(true); assert(ProtectedCustodyQueueInput::read(*parent.value, cancelled).nativeError == ERROR_OPERATION_ABORTED && !reads);
        cancelled->store(false);
        { std::array<CustodyNativeJob, 4> jobs; assert(ProtectedCustodyQueueInput::read(*parent.value, cancelled).error == CustodyFileError::allocationFailed && !reads); }
        { std::array<CustodyPin, 31> pins; assert(ProtectedCustodyQueueInput::read(*parent.value, cancelled).error == CustodyFileError::allocationFailed && !reads); }
        { CustodyBytes pressure; pressure.reserve(CustodyOwnedMemory::limit-CustodyOwnedMemory::usedBytes());
          assert(ProtectedCustodyQueueInput::read(*parent.value, cancelled).error == CustodyFileError::allocationFailed); }
        // Budget failure in physical validation is sticky: use a fresh owner, not reset.
        parent.value.reset(); parent = ProtectedCustodyBootstrapPair::read(f.root, cancelled); assert(parent.ok());
        inject(FileFault::none);
        auto input = ProtectedCustodyQueueInput::read(*parent.value, cancelled); assert(input.ok());
        const auto fullReads = reads; input.value.reset();
        for (const auto ordinal : {1U, fullReads}) {
            inject(FileFault::none); afterRead = [&] { if (reads == ordinal) cancelled->store(true); };
            const auto stopped = ProtectedCustodyQueueInput::read(*parent.value, cancelled);
            afterRead = {}; cancelled->store(false);
            assert(!stopped.ok() && stopped.nativeError == ERROR_OPERATION_ABORTED);
            assert(!writes && !flushes && !renames);
        }
        inject(FileFault::none);
        bool busy = false;
        afterRead = [&] {
            const auto readCount = reads;
            std::thread competing([&] {
                const auto nested = ProtectedCustodyQueueInput::read(*parent.value, cancelled);
                assert(!nested.ok() && nested.error == CustodyFileError::conflict && nested.nativeError == ERROR_BUSY);
                busy = true;
            });
            competing.join(); assert(reads == readCount);
        };
        assert(ProtectedCustodyQueueInput::read(*parent.value, cancelled).ok()); afterRead = {}; assert(busy);
        assert(ProtectedCustodyQueueInput::read(*parent.value, cancelled).ok());
    }
    for (const auto artifact : {L"index.0", L"index.1", L"block.0.1"}) {
        Fixture f(CustodyRole::bootstrap, L"bootstrap"); setup(f, 0, false);
        const auto damaged = f.root / L".custody-v1" / L"queue" / artifact;
        assert(DeleteFileW(damaged.c_str()));
        auto parent = ProtectedCustodyBootstrapPair::read(f.root, cancelled); assert(parent.ok());
        inject(FileFault::none);
        const auto input = ProtectedCustodyQueueInput::read(*parent.value, cancelled); assert(!input.ok());
        assert(!writes && !flushes && !renames && !std::filesystem::exists(damaged));
    }
    for (const auto artifact : {L"index.0", L"index.1", L"block.0.1", L"block.0.2"}) {
        Fixture f(CustodyRole::bootstrap, L"bootstrap"); setup(f, 5, true);
        const auto damaged = f.root / L".custody-v1" / L"queue" / artifact;
        CustodyBytes bytes;
        { std::ifstream stream(damaged, std::ios::binary); assert(stream);
          bytes.assign(std::istreambuf_iterator<char>(stream), {}); }
        assert(!bytes.empty()); bytes.back() ^= 1;
        assert(DeleteFileW(damaged.c_str())); f.write(damaged, bytes);
        auto parent = ProtectedCustodyBootstrapPair::read(f.root, cancelled); assert(parent.ok());
        inject(FileFault::none);
        const auto input = ProtectedCustodyQueueInput::read(*parent.value, cancelled);
        assert(!input.ok() && input.error == CustodyFileError::protectionFailed && input.nativeError != 0);
        assert(!writes && !flushes && !renames && std::filesystem::file_size(damaged) == bytes.size());
    }
    for (unsigned shape = 0; shape < 3; ++shape) {
        Fixture f(CustodyRole::bootstrap, L"bootstrap"); const auto queue = setup(f, 0, false);
        if (shape == 0) {
            for (const auto slot : {L"index.0", L"index.1"}) assert(DeleteFileW((f.root/L".custody-v1"/L"queue"/slot).c_str()));
        } else {
            CustodyIndex index{1, shape == 1 ? 0ULL : 3ULL, {}};
            if (shape == 2) index.entries.push_back({0, 0, 1}); // ZERO is not queue DATA.
            auto files = ProtectedCustodyFiles::open(f.root, "", queue, CustodyFileAccess::writeExisting); assert(files.ok());
            for (unsigned slot = 0; slot < 2; ++slot) {
                auto cipher = ProtectedCustodyCodec::sealIndex(queue, slot, index); assert(cipher.ok());
                assert((*files.value)->publishIndex(slot, *cipher.value).state == CustodyPublishState::published);
            }
        }
        auto parent = ProtectedCustodyBootstrapPair::read(f.root, cancelled); assert(parent.ok());
        inject(FileFault::none);
        const auto input = ProtectedCustodyQueueInput::read(*parent.value, cancelled);
        assert(!input.ok() && input.error == (shape == 0 ? CustodyFileError::recoveryRequired : CustodyFileError::invalidContent));
        assert(!writes && !flushes && !renames && !searches);
    }
    {
        Fixture f(CustodyRole::bootstrap, L"bootstrap"); setup(f, 0, false);
        auto parent = ProtectedCustodyBootstrapPair::read(f.root, cancelled); assert(parent.ok());
        inject(FileFault::none);
        auto input = ProtectedCustodyQueueInput::read(*parent.value, cancelled); assert(input.ok());
        const auto lastRead = reads; input.value.reset();
        {
            CustodyBytes pressure;
            inject(FileFault::none);
            afterRead = [&] { if (reads == lastRead) pressure.reserve(CustodyOwnedMemory::limit-CustodyOwnedMemory::usedBytes()); };
            const auto failed = ProtectedCustodyQueueInput::read(*parent.value, cancelled); afterRead = {};
            assert(!failed.ok() && failed.error == CustodyFileError::allocationFailed && !writes && !renames);
        }
        parent.value.reset();
        parent = ProtectedCustodyBootstrapPair::read(f.root, cancelled); assert(parent.ok());
        assert(ProtectedCustodyQueueInput::read(*parent.value, cancelled).ok());
    }
    {
        Fixture f(CustodyRole::bootstrap, L"bootstrap"); const auto queue = setup(f, 0, false);
        auto explicitParent = ProtectedCustodyBootstrapPair::read(f.root, f.context, queue.objectId, cancelled); assert(explicitParent.ok());
        inject(FileFault::none);
        assert(ProtectedCustodyQueueInput::read(*explicitParent.value, cancelled).error == CustodyFileError::invalidInput && !reads);
    }
    for (const auto fault : {FileFault::readFailed, FileFault::hashCreate, FileFault::allocation}) {
        Fixture f(CustodyRole::bootstrap, L"bootstrap"); setup(f, 0, false);
        auto parent = ProtectedCustodyBootstrapPair::read(f.root, cancelled); assert(parent.ok());
        inject(fault);
        const auto failed = ProtectedCustodyQueueInput::read(*parent.value, cancelled);
        assert(!failed.ok() && failed.error == (fault == FileFault::readFailed ? CustodyFileError::ioFailed :
            fault == FileFault::hashCreate ? CustodyFileError::hashFailed : CustodyFileError::allocationFailed));
        assert(!writes && !flushes && !renames); inject(FileFault::none);
    }
    assert(CustodyOwnedMemory::usedBytes() == before);
}
void protectedBootstrapDiscovery() {
    inject(FileFault::none);
    const auto before = CustodyOwnedMemory::usedBytes();
    auto cancelled = std::make_shared<std::atomic<bool>>(false);
    CustodyId queue{}; queue[0] = 31;
    const auto reserveQueue = [&](Fixture& f) {
        auto context = f.context; context.role = CustodyRole::queue; context.objectId = queue;
        assert(ProtectedCustodyFiles::open(f.root, "", context, CustodyFileAccess::createNew).ok());
    };
    const auto commit = [&](Fixture& f, std::uint64_t generation, bool migrating) {
        CustodyBootstrapValue v; v.context = f.context; v.generation = generation; v.queueObjectId = queue;
        if (migrating) {
            v.mode = CustodyBootstrapMode::migrating; v.transactionId = CustodyId{};
            v.subject = CustodyMigrationSubject::queue;
        }
        auto bytes = writeCustodyBootstrap(v, f.context, generation, queue); assert(bytes.ok());
        assert(commitProtectedCustodyMetadata(f.root, "", f.context, generation-1, *bytes.value, cancelled).state == CustodyCommitState::committed);
    };
    const auto open = [&](const Fixture& f) { return ProtectedCustodyBootstrapPair::read(f.root, cancelled); };
    for (bool migrating : {false, true}) {
        Fixture f(CustodyRole::bootstrap, L"bootstrap"); reserveQueue(f); commit(f, 1, migrating);
        {
            inject(FileFault::none); auto result = open(f); assert(result.ok());
            assert(result.value->get()->current().context.storeId == f.context.storeId);
            assert(result.value->get()->current().context.objectId == f.context.objectId);
            assert(result.value->get()->current().queueObjectId == queue);
            assert(result.value->get()->current().mode == (migrating ? CustodyBootstrapMode::migrating : CustodyBootstrapMode::protectedStore));
            auto held = *result.value; result.value.reset();
            for (const auto& path : {f.root/L".custody-v1"/L"store.id", f.object()/L"id.bin", f.root/L".custody-v1"/L"queue"/L"id.bin"}) {
                const auto write = CreateFileW(path.c_str(), GENERIC_WRITE, FILE_SHARE_READ|FILE_SHARE_WRITE|FILE_SHARE_DELETE,
                    nullptr, OPEN_EXISTING, 0, nullptr);
                assert(write == INVALID_HANDLE_VALUE && GetLastError() == ERROR_SHARING_VIOLATION);
                assert(!DeleteFileW(path.c_str()) && GetLastError() == ERROR_SHARING_VIOLATION);
            }
            assert(!f.open(CustodyFileAccess::writeExisting).ok());
            auto context = f.context; context.role = CustodyRole::queue; context.objectId = queue;
            assert(!ProtectedCustodyFiles::open(f.root, "", context, CustodyFileAccess::writeExisting).ok());
            // A reservation with no indices is NOT an empty or authorized queue.
            assert(!std::filesystem::exists(f.root/L".custody-v1"/L"queue"/L"index.0"));
            assert(writes == 0 && flushes == 0 && renames == 0 && searches == 0);
            held.reset();
            assert(f.open(CustodyFileAccess::writeExisting).ok());
            assert(ProtectedCustodyFiles::open(f.root, "", context, CustodyFileAccess::writeExisting).ok());
            const auto write = CreateFileW((f.root/L".custody-v1"/L"store.id").c_str(), GENERIC_WRITE,
                FILE_SHARE_READ|FILE_SHARE_WRITE, nullptr, OPEN_EXISTING, 0, nullptr);
            assert(write != INVALID_HANDLE_VALUE); CloseHandle(write);
        }
        commit(f, 2, !migrating);
        assert(open(f).value->get()->current().generation == 2);
        for (unsigned ordinal = 1; ordinal <= 10; ++ordinal) {
            inject(FileFault::readFailed, ordinal); const auto denied = open(f);
            assert(!denied.ok() && denied.error == CustodyFileError::ioFailed && denied.nativeError == ERROR_READ_FAULT);
            assert(writes == 0 && flushes == 0 && renames == 0 && searches == 0);
        }
        for (unsigned ordinal : {1U, 2U, 3U, 4U, 8U, 9U, 10U}) {
            inject(FileFault::none); afterRead = [&] { if (reads == ordinal) cancelled->store(true); };
            const auto denied = open(f); afterRead = {}; cancelled->store(false);
            assert(!denied.ok() && denied.nativeError == ERROR_OPERATION_ABORTED);
            if (ordinal <= 2) assert(reads == 2);
            if (ordinal == 3 || ordinal == 4) assert(reads == 4);
            assert(writes == 0 && flushes == 0 && renames == 0);
        }
        inject(FileFault::none); cancelled->store(true);
        assert(open(f).nativeError == ERROR_OPERATION_ABORTED && opens == 0); cancelled->store(false);
        assert(ProtectedCustodyBootstrapPair::read(f.root, {}).error == CustodyFileError::invalidInput && opens == 0);
        { std::array<CustodyNativeJob, 4> jobs; assert(open(f).error == CustodyFileError::allocationFailed && opens == 0); }
        { std::array<CustodyPin, 32> pins; assert(open(f).error == CustodyFileError::allocationFailed && opens == 0); }
        for (auto fault : {FileFault::hashCreate, FileFault::allocation}) {
            inject(fault); assert(open(f).error == (fault == FileFault::allocation ? CustodyFileError::allocationFailed : CustodyFileError::hashFailed));
        }
        inject(FileFault::none);
        { CustodyBytes pressure; pressure.reserve(CustodyOwnedMemory::limit-CustodyOwnedMemory::usedBytes());
          assert(open(f).error == CustodyFileError::allocationFailed); }
        assert(open(f).ok());
    }
    // Each fixed identity is bounded BEFORE read and never repaired/regenerated.
    {
        Fixture f(CustodyRole::bootstrap, L"bootstrap"); reserveQueue(f); commit(f, 1, true);
        inject(FileFault::identityMismatch, 3); // Second immutable store observation.
        const auto mismatch = open(f);
        assert(!mismatch.ok() && mismatch.error == CustodyFileError::identityMismatch && reads == 4);
        assert(writes == 0 && renames == 0 && flushes == 0);
        inject(FileFault::read); assert(open(f).error == CustodyFileError::identityMismatch && reads == 1);
        inject(FileFault::none); assert(open(f).ok());
    }
    for (unsigned slot : {0U, 1U}) {
        Fixture f(CustodyRole::bootstrap, L"bootstrap"); reserveQueue(f); commit(f, 1, true); commit(f, 2, false);
        assert(DeleteFileW((f.object()/(slot ? L"index.1" : L"index.0")).c_str()));
        inject(FileFault::none); const auto denied = open(f); assert(!denied.ok());
        assert(writes == 0 && renames == 0 && flushes == 0 && searches == 0);
    }
    for (unsigned identity = 0; identity < 3; ++identity) for (unsigned size : {0U, 15U, 17U}) {
        Fixture f(CustodyRole::bootstrap, L"bootstrap"); reserveQueue(f); commit(f, 1, true);
        const auto path = identity == 0 ? f.root/L".custody-v1"/L"store.id"
            : identity == 1 ? f.object()/L"id.bin" : f.root/L".custody-v1"/L"queue"/L"id.bin";
        assert(DeleteFileW(path.c_str())); f.write(path, CustodyBytes(size, 0));
        inject(FileFault::none); const auto denied = open(f);
        assert(!denied.ok() && denied.error == CustodyFileError::identityMismatch);
        assert(reads == (identity == 0 ? 0U : identity == 1 ? 1U : 3U));
        assert(writes == 0 && renames == 0 && flushes == 0 && std::filesystem::file_size(path) == size);
    }
    for (unsigned identity = 0; identity < 3; ++identity) {
        Fixture f(CustodyRole::bootstrap, L"bootstrap"); reserveQueue(f); commit(f, 1, true);
        const auto path = identity == 0 ? f.root/L".custody-v1"/L"store.id"
            : identity == 1 ? f.object()/L"id.bin" : f.root/L".custody-v1"/L"queue"/L"id.bin";
        assert(DeleteFileW(path.c_str())); inject(FileFault::none);
        const auto missing = open(f); assert(!missing.ok() && missing.error == CustodyFileError::ioFailed);
        assert(writes == 0 && renames == 0 && flushes == 0 && !std::filesystem::exists(path));
    }
    for (unsigned identity = 0; identity < 3; ++identity) {
        Fixture f(CustodyRole::bootstrap, L"bootstrap"); reserveQueue(f); commit(f, 1, true);
        const auto path = identity == 0 ? f.root/L".custody-v1"/L"store.id"
            : identity == 1 ? f.object()/L"id.bin" : f.root/L".custody-v1"/L"queue"/L"id.bin";
        const auto alias = f.root/L"alias";
        assert(CreateHardLinkW(alias.c_str(), path.c_str(), nullptr)); inject(FileFault::none);
        assert(open(f).error == CustodyFileError::unsafeFile);
        assert(writes == 0 && renames == 0 && flushes == 0); assert(DeleteFileW(alias.c_str()));
        assert(open(f).ok());
        BOOL present = FALSE, defaulted = FALSE; PACL dacl = nullptr;
        assert(GetSecurityDescriptorDacl(f.descriptor, &present, &dacl, &defaulted) && present && dacl);
        assert(SetNamedSecurityInfoW(path.wstring().data(), SE_FILE_OBJECT,
            DACL_SECURITY_INFORMATION|UNPROTECTED_DACL_SECURITY_INFORMATION, nullptr, nullptr, dacl, nullptr) == ERROR_SUCCESS);
        assert(open(f).error == CustodyFileError::unsafeFile);
    }
    {
        Fixture f(CustodyRole::bootstrap, L"bootstrap"); commit(f, 1, true);
        inject(FileFault::none); assert(!open(f).ok());
        assert(!std::filesystem::exists(f.root/L".custody-v1"/L"queue") && writes == 0);
    }
    {
        Fixture f(CustodyRole::bootstrap, L"bootstrap"); reserveQueue(f); commit(f, 1, true);
        const auto path = f.root/L".custody-v1"/L"queue"/L"id.bin";
        assert(DeleteFileW(path.c_str())); f.write(path, CustodyBytes(16, 42));
        inject(FileFault::none); assert(open(f).error == CustodyFileError::invalidContent);
        assert(writes == 0 && renames == 0 && flushes == 0);
    }
    {
        Fixture f(CustodyRole::bootstrap, L"bootstrap"), target;
        assert(target.open(CustodyFileAccess::createNew).ok()); commit(f, 1, true);
        junction(f.root/L".custody-v1"/L"queue", target.object(), f.security);
        inject(FileFault::none); assert(open(f).error == CustodyFileError::unsafePath);
        assert(writes == 0 && renames == 0 && flushes == 0);
        assert(RemoveDirectoryW((f.root/L".custody-v1"/L"queue").c_str()));
    }
    inject(FileFault::none); assert(CustodyOwnedMemory::usedBytes() == before);
}
void protectedBootstrapPairs() {
    inject(FileFault::none);
    const auto before = CustodyOwnedMemory::usedBytes();
    auto cancelled = std::make_shared<std::atomic<bool>>(false);
    CustodyId queue{}; queue[0] = 31;
    const auto value = [&](const Fixture& f, std::uint64_t generation, unsigned mode) {
        CustodyBootstrapValue v; v.context = f.context; v.generation = generation; v.queueObjectId = queue;
        if (mode) {
            v.mode = CustodyBootstrapMode::migrating; v.transactionId = CustodyId{}; v.transactionId->at(0) = 41;
            v.subject = mode == 1 ? CustodyMigrationSubject::queue : CustodyMigrationSubject::package;
            if (mode == 2) { v.directory = std::array<char, 301>{}; const std::string name = "package-a";
                std::copy(name.begin(), name.end(), v.directory->begin()); }
        }
        return v;
    };
    const auto commit = [&](Fixture& f, std::uint64_t generation, unsigned mode, bool padded = false) {
        auto bytes = writeCustodyBootstrap(value(f, generation, mode), f.context, generation, queue); assert(bytes.ok());
        if (padded) bytes.value->resize(65536, ' ');
        assert(commitProtectedCustodyMetadata(f.root, "", f.context, generation-1, *bytes.value, cancelled).state == CustodyCommitState::committed);
    };
    const auto open = [&](const Fixture& f) { return ProtectedCustodyBootstrapPair::read(f.root, f.context, queue, cancelled); };
    for (unsigned mode : {0U, 1U, 2U}) {
        Fixture f(CustodyRole::bootstrap, L"bootstrap");
        commit(f, 1, mode, true);
        {
            inject(FileFault::none); auto result = open(f); assert(result.ok());
            const auto& pair = **result.value;
            assert(pair.selectedSlot() == 0 && pair.current().generation == 1);
            assert(pair.slots()[0].generation == 1 && pair.slots()[1].generation == 1);
            assert(pair.current().queueObjectId == queue && pair.indices().indices[1].logicalLength == 65536);
            assert(pair.current().mode == (mode ? CustodyBootstrapMode::migrating : CustodyBootstrapMode::protectedStore));
            assert(!f.open(CustodyFileAccess::writeExisting).ok());
            auto held = *result.value; result.value.reset();
            assert(!f.open(CustodyFileAccess::writeExisting).ok());
            // This proves only own bootstrap provenance, NOT fixed-queue/intent authority.
            assert(!std::filesystem::exists(f.root / L".custody-v1" / L"queue"));
            assert(writes == 0 && renames == 0 && flushes == 0 && searches == 0 && diskChecks == 0);
            held.reset(); assert(f.open(CustodyFileAccess::writeExisting).ok());
        }
        commit(f, 2, 1); commit(f, 3, 0);
        {
            const auto artifacts = writerArtifacts(f); inject(FileFault::none);
            auto result = open(f); assert(result.ok());
            const auto& pair = **result.value;
            assert(pair.selectedSlot() == 0 && pair.current().mode == CustodyBootstrapMode::protectedStore);
            assert(pair.slots()[0].generation == 3 && pair.slots()[1].generation == 2);
            assert(pair.slots()[1].mode == CustodyBootstrapMode::migrating);
            assert(pair.indices().indices[1].generation == 2);
            assert(writes == 0 && renames == 0 && flushes == 0 && writerArtifacts(f) == artifacts);
        }
        for (unsigned ordinal : {1U, 2U, 3U, 4U, 5U, 6U, 7U, 8U}) {
            const auto artifacts = writerArtifacts(f); inject(FileFault::readFailed, ordinal);
            const auto failed = open(f);
            assert(!failed.ok() && failed.error == CustodyFileError::ioFailed && failed.nativeError == ERROR_READ_FAULT);
            assert(writes == 0 && renames == 0 && flushes == 0 && writerArtifacts(f) == artifacts);
        }
        for (unsigned ordinal : {1U, 6U, 7U, 8U}) {
            inject(FileFault::none);
            afterRead = [&] { if (reads == ordinal) cancelled->store(true); };
            const auto denied = open(f); afterRead = {}; cancelled->store(false);
            if (ordinal == 1) assert(reads == 2); // No index/DATA read after cancelled fixed-ID open.
            assert(!denied.ok() && denied.nativeError == ERROR_OPERATION_ABORTED && writes == 0 && renames == 0);
            assert(f.open(CustodyFileAccess::writeExisting).ok());
        }
        cancelled->store(true); inject(FileFault::none);
        assert(open(f).nativeError == ERROR_OPERATION_ABORTED && opens == 0);
        cancelled->store(false);
        for (const auto fault : {FileFault::hashCreate, FileFault::allocation}) {
            inject(fault); const auto denied = open(f);
            assert(!denied.ok() && denied.error == (fault == FileFault::allocation ? CustodyFileError::allocationFailed : CustodyFileError::hashFailed));
            assert(writes == 0 && renames == 0);
        }
        inject(FileFault::none);
        {
            std::array<CustodyPin, 32> pins;
            assert(open(f).error == CustodyFileError::allocationFailed && opens == 0);
        }
        {
            std::array<CustodyNativeJob, 4> jobs;
            assert(open(f).error == CustodyFileError::allocationFailed && opens == 0);
        }
        {
            CustodyBytes pressure; pressure.reserve(CustodyOwnedMemory::limit-CustodyOwnedMemory::usedBytes());
            assert(open(f).error == CustodyFileError::allocationFailed && writes == 0);
        }
        assert(open(f).ok());
        auto otherQueue = queue; otherQueue[0] ^= 1;
        assert(ProtectedCustodyBootstrapPair::read(f.root, f.context, otherQueue, cancelled).error == CustodyFileError::invalidContent);
        auto wrong = f.context; wrong.objectId[0] ^= 1;
        assert(ProtectedCustodyBootstrapPair::read(f.root, wrong, queue, cancelled).error == CustodyFileError::identityMismatch);
        wrong = f.context; wrong.storeId[0] ^= 1;
        assert(ProtectedCustodyBootstrapPair::read(f.root, wrong, queue, cancelled).error == CustodyFileError::identityMismatch);
        wrong = f.context; wrong.role = CustodyRole::queue; inject(FileFault::none);
        assert(ProtectedCustodyBootstrapPair::read(f.root, wrong, queue, cancelled).error == CustodyFileError::invalidInput && opens == 0);
        assert(ProtectedCustodyBootstrapPair::read(f.root, f.context, queue, {}).error == CustodyFileError::invalidInput && opens == 0);
        commit(f, 4, 2); assert(open(f).value->get()->current().generation == 4);
    }
    // Native DPAPI-authenticated LOWER payload failure still blocks a healthy higher slot.
    for (unsigned bad : {0U, 1U, 2U, 3U, 4U, 5U, 6U}) {
        inject(FileFault::none); Fixture f(CustodyRole::bootstrap, L"bootstrap");
        auto bytes = writeCustodyBootstrap(value(f, 1, 0), f.context, 1, queue); assert(bytes.ok());
        const auto replace = [&](std::string_view from, std::string_view to) {
            const std::string text(bytes.value->begin(), bytes.value->end()); const auto at = text.find(from);
            assert(at != std::string::npos && from.size() == to.size());
            std::copy(to.begin(), to.end(), bytes.value->begin()+at);
        };
        if (bad == 0) (*bytes.value)[0] = '[';
        if (bad == 1) replace("\"generation\":1", "\"generation\":2");
        if (bad == 2) replace("bootstrap.v1", "bootstrap.v2");
        if (bad == 3) { const std::string text(bytes.value->begin(), bytes.value->end());
            const auto at = text.find("\"queue_object_id\":\""); assert(at != std::string::npos); (*bytes.value)[at+19] = '0'; }
        assert(commitProtectedCustodyMetadata(f.root, "", f.context, 0, *bytes.value, cancelled).state == CustodyCommitState::committed);
        commit(f, 2, 0);
        if (bad == 4) assert(DeleteFileW((f.object()/L"index.0").c_str()));
        if (bad == 5) assert(DeleteFileW((f.object()/L"index.1").c_str()));
        if (bad == 6) assert(DeleteFileW((f.object()/L"block.0.1").c_str()));
        const auto artifacts = writerArtifacts(f); inject(FileFault::none);
        const auto denied = open(f); assert(!denied.ok());
        assert(writes == 0 && renames == 0 && flushes == 0 && writerArtifacts(f) == artifacts);
    }
    for (std::uint64_t length : {0ULL, 64ULL}) {
        Fixture f(CustodyRole::bootstrap, L"bootstrap"); auto files = f.open(CustodyFileAccess::createNew); assert(files.ok());
        CustodyIndex zero{1, length, {}}; if (length) zero.entries.push_back({0, 0, 1});
        publish(f, **files.value, 0, zero); publish(f, **files.value, 1, zero);
        files.value.reset(); assert(open(f).error == CustodyFileError::invalidContent);
    }
    inject(FileFault::none); assert(CustodyOwnedMemory::usedBytes() == before);
}
void protectedPackagePairs() {
    const auto before = CustodyOwnedMemory::usedBytes();
    auto cancelled = std::make_shared<std::atomic<bool>>(false);
    const auto value = [](const Fixture& f, unsigned schema, std::uint64_t generation, std::uint8_t member) {
        CustodyPackageValue v;
        v.schema = schema; v.context = f.context; v.generation = generation;
        const std::string directory = "package-a";
        std::copy(directory.begin(), directory.end(), v.directory.begin());
        v.refCount = 1; v.refs[0].objectId[0] = member;
        if (schema == 2) { v.refs[0].packed = true; v.refs[0].containerId = CustodyId{}; v.refs[0].containerId->at(0) = member; }
        return v;
    };
    const auto commit = [&](Fixture& f, const CustodyPackageValue& v, bool padded = false) {
        auto bytes = writeCustodyPackage(v, f.context, v.generation, "package-a"); assert(bytes.ok());
        if (padded) bytes.value->resize(65536, ' ');
        assert(commitProtectedCustodyMetadata(f.root, "package-a", f.context, v.generation-1, *bytes.value, cancelled).state == CustodyCommitState::committed);
    };
    const auto open = [&](const Fixture& f) { return ProtectedCustodyPackagePair::read(f.root, "package-a", f.context, cancelled); };
    for (unsigned schema : {1U, 2U}) {
        Fixture f(CustodyRole::packageState, L"package-state");
        commit(f, value(f, schema, 1, 1), true);
        {
            inject(FileFault::none); auto pair = open(f); assert(pair.ok());
            assert(pair.value->get()->selectedSlot() == 0 && pair.value->get()->current().generation == 1);
            assert(pair.value->get()->slots()[0].generation == 1 && pair.value->get()->slots()[1].generation == 1);
            assert(pair.value->get()->indices().indices[0].logicalLength == 65536);
            assert(!f.open(CustodyFileAccess::writeExisting).ok());
            auto held = *pair.value; pair.value.reset(); assert(!f.open(CustodyFileAccess::writeExisting).ok());
            assert(writes == 0 && renames == 0 && flushes == 0 && searches == 0 && diskChecks == 0);
            held.reset(); assert(f.open(CustodyFileAccess::writeExisting).ok());
        }
        commit(f, value(f, schema, 2, 2)); commit(f, value(f, schema, 3, 3));
        {
            const auto artifacts = writerArtifacts(f); inject(FileFault::none);
            auto pair = open(f); assert(pair.ok() && pair.value->get()->selectedSlot() == 0);
            const auto& slots = pair.value->get()->slots();
            assert(slots[0].generation == 3 && slots[1].generation == 2);
            assert(slots[0].refs[0].objectId[0] == 3 && slots[1].refs[0].objectId[0] == 2);
            assert(pair.value->get()->indices().indices[1].generation == 2);
            assert(writes == 0 && renames == 0 && flushes == 0 && writerArtifacts(f) == artifacts);
        }
        // Two native identity reads, then paired index/DATA reads, then each
        // package payload read. Never confuse IO failure with forged identity.
        for (unsigned ordinal : {1U, 2U, 3U, 4U, 5U, 6U, 7U, 8U}) {
            const auto artifacts = writerArtifacts(f); inject(FileFault::readFailed, ordinal);
            const auto failed = open(f);
            assert(!failed.ok() && failed.error == CustodyFileError::ioFailed && failed.nativeError == ERROR_READ_FAULT);
            assert(writes == 0 && renames == 0 && flushes == 0 && writerArtifacts(f) == artifacts);
        }
        inject(FileFault::none);
        for (unsigned ordinal : {6U, 7U, 8U}) {
            afterRead = [&] { if (reads == ordinal) cancelled->store(true); };
            inject(FileFault::none); const auto denied = open(f); afterRead = {}; cancelled->store(false);
            assert(!denied.ok() && denied.nativeError == ERROR_OPERATION_ABORTED && writes == 0 && renames == 0);
        }
        cancelled->store(true); inject(FileFault::none);
        assert(open(f).nativeError == ERROR_OPERATION_ABORTED && opens == 0);
        cancelled->store(false);
        for (const auto fault : {FileFault::hashCreate, FileFault::allocation}) {
            inject(fault); const auto denied = open(f);
            assert(!denied.ok() && denied.error == (fault == FileFault::allocation ? CustodyFileError::allocationFailed : CustodyFileError::hashFailed));
            assert(writes == 0 && renames == 0);
        }
        inject(FileFault::none);
        {
            std::array<CustodyPin, 32> pins;
            assert(open(f).error == CustodyFileError::allocationFailed && opens == 0);
        }
        {
            std::array<CustodyNativeJob, 4> jobs;
            assert(open(f).error == CustodyFileError::allocationFailed && opens == 0);
        }
        {
            CustodyBytes pressure; pressure.reserve(CustodyOwnedMemory::limit-CustodyOwnedMemory::usedBytes());
            assert(open(f).error == CustodyFileError::allocationFailed && writes == 0);
        }
        assert(open(f).ok());
        auto wrong = f.context; wrong.objectId[0] ^= 1;
        assert(ProtectedCustodyPackagePair::read(f.root, "package-a", wrong, cancelled).error == CustodyFileError::identityMismatch);
        wrong = f.context; wrong.role = CustodyRole::canonical;
        assert(ProtectedCustodyPackagePair::read(f.root, "package-a", wrong, cancelled).error == CustodyFileError::invalidInput);
        assert(ProtectedCustodyPackagePair::read(f.root, "../outside", f.context, cancelled).error == CustodyFileError::invalidInput);
        assert(ProtectedCustodyPackagePair::read(f.root, "package-a", f.context, {}).error == CustodyFileError::invalidInput);
        commit(f, value(f, schema, 4, 4)); assert(open(f).value->get()->current().generation == 4);
    }
    for (unsigned bad : {0U, 1U, 2U, 3U}) {
        Fixture f(CustodyRole::packageState, L"package-state");
        auto bytes = writeCustodyPackage(value(f, 2, 1, 1), f.context, 1, "package-a"); assert(bytes.ok());
        if (bad == 0) (*bytes.value)[0] = '['; // Authenticated but malformed LOWER payload.
        if (bad == 1) { const std::string text(bytes.value->begin(), bytes.value->end());
            const auto at = text.find("\"generation\":1"); assert(at != std::string::npos); (*bytes.value)[at+13] = '2'; }
        assert(commitProtectedCustodyMetadata(f.root, "package-a", f.context, 0, *bytes.value, cancelled).state == CustodyCommitState::committed);
        commit(f, value(f, 2, 2, 2));
        if (bad == 2) assert(DeleteFileW((f.object()/L"index.0").c_str()));
        if (bad == 3) assert(DeleteFileW((f.object()/L"block.0.1").c_str()));
        const auto artifacts = writerArtifacts(f); inject(FileFault::none);
        const auto failed = open(f); assert(!failed.ok());
        assert(writes == 0 && renames == 0 && flushes == 0 && writerArtifacts(f) == artifacts);
    }
    {
        Fixture f(CustodyRole::packageState, L"package-state");
        auto files = f.open(CustodyFileAccess::createNew); assert(files.ok());
        CustodyIndex zero{1, 64, {{0, 0, 1}}}; publish(f, **files.value, 0, zero); publish(f, **files.value, 1, zero);
        files.value.reset(); assert(!open(f).ok());
    }
    inject(FileFault::none); assert(CustodyOwnedMemory::usedBytes() == before);
}
void sealedFlatMembers() {
    inject(FileFault::none);
    const auto before = CustodyOwnedMemory::usedBytes();
    auto cancelled = std::make_shared<std::atomic<bool>>(false);
    for (unsigned schema : {1U, 2U}) for (std::size_t count : {0U, 1U, 65536U, 65537U}) {
        Fixture f(CustodyRole::packageState, L"package-state");
        auto member = f.context; member.role = CustodyRole::media; member.objectId[0] = 42;
        CustodyBytes plain(count, 0x57);
        const auto digest = custody_detail::digest(plain.data(), plain.size()); assert(digest);
        CustodyBytes nextPlain(count, 0x58);
        const auto nextDigest = custody_detail::digest(nextPlain.data(), nextPlain.size()); assert(nextDigest);
        {
            auto files = ProtectedCustodyFiles::open(f.root, "package-a", member, CustodyFileAccess::createNew); assert(files.ok());
            for (std::uint64_t generation : {1ULL, 2ULL}) {
                CustodyIndex index{generation, count, {}};
                if (count) {
                    auto cipher = ProtectedCustodyCodec::sealBlock(member, 0, generation, generation == 1 ? plain : nextPlain); assert(cipher.ok());
                    auto written = (*files.value)->writeBlock(0, generation, static_cast<std::uint32_t>(count), *cipher.value); assert(written.ok());
                    index.entries.push_back({generation, *written.value, 0});
                }
                auto cipher = ProtectedCustodyCodec::sealIndex(member, static_cast<std::uint32_t>(generation-1), index); assert(cipher.ok());
                assert((*files.value)->publishIndex(static_cast<std::uint32_t>(generation-1), *cipher.value).state == CustodyPublishState::published);
            }
        }
        const auto commit = [&](std::uint64_t generation, std::uint64_t memberGeneration, unsigned fault = 0) {
            CustodyPackageValue v; v.schema = schema; v.context = f.context; v.generation = generation;
            const std::string directory = "package-a"; std::copy(directory.begin(), directory.end(), v.directory.begin());
            v.phase = CustodyPackagePhase::sealedDegraded; v.reason = ReasonCode::clockDiscontinuity;
            v.refCount = 1; auto& ref = v.refs[0]; ref.role = member.role; ref.objectId = member.objectId;
            ref.sealed = true; ref.generation = memberGeneration; ref.length = count; ref.sha256 = memberGeneration == 1 ? *digest : *nextDigest;
            if (fault == 1) ref.sha256->at(0) ^= 1;
            if (fault == 2) ++*ref.length;
            if (fault == 3) ref.objectId[0] ^= 1;
            auto bytes = writeCustodyPackage(v, f.context, generation, directory); assert(bytes.ok());
            assert(commitProtectedCustodyMetadata(f.root, directory, f.context, generation-1, *bytes.value, cancelled).state == CustodyCommitState::committed);
        };
        commit(1, 1); commit(2, 2);
        const auto pair = [&] { auto p = ProtectedCustodyPackagePair::read(f.root, "package-a", f.context, cancelled); assert(p.ok()); return std::move(*p.value); };
        {
            auto held = pair(); inject(FileFault::none);
            {
                auto batch = openProtectedCustodyReaders(f.root, held, cancelled); assert(batch.ok());
                for (unsigned slot : {0U, 1U}) {
                    std::uint8_t byte = 0; ULONG got = 99;
                    assert((*batch.value)[slot][0].stream->Read(&byte, 1, &got) == (count ? S_OK : S_FALSE));
                    assert(got == (count ? 1U : 0U) && (!count || byte == (slot == 0 ? 0x57 : 0x58)));
                    assert(!(*batch.value)[slot][1].stream);
                } // Both generations coexist under ONE physical role owner.
            }
            assert(openProtectedCustodyReader(f.root, held, 2, 0, cancelled).error == CustodyFileError::invalidInput);
            assert(openProtectedCustodyReader(f.root, held, 0, 1, cancelled).error == CustodyFileError::invalidInput);
            assert(openProtectedCustodyReader(f.root, std::shared_ptr<const ProtectedCustodyPackagePair>{}, 0, 0, cancelled).error == CustodyFileError::invalidInput);
            {
                std::array<CustodyNativeJob, 4> jobs;
                assert(openProtectedCustodyReader(f.root, held, 0, 0, cancelled).error == CustodyFileError::allocationFailed);
            }
            for (unsigned slot : {0U, 1U}) {
                auto opened = openProtectedCustodyReader(f.root, held, slot, 0, cancelled); assert(opened.ok());
                STATSTG stat{}; assert(opened.value->stream->Stat(&stat, STATFLAG_NONAME) == S_OK && stat.cbSize.QuadPart == count);
                std::uint8_t byte = 0; ULONG got = 99;
                assert(opened.value->stream->Read(&byte, 1, &got) == (count ? S_OK : S_FALSE));
                assert(got == (count ? 1U : 0U) && (!count || byte == (slot == 0 ? 0x57 : 0x58))); // Exact old/new bytes, rewound after full hash.
                assert(opened.value->stream->Write(&byte, 1, &got) == STG_E_ACCESSDENIED);
            }
            auto opened = openProtectedCustodyReader(f.root, held, 0, 0, cancelled); assert(opened.ok());
            Microsoft::WRL::ComPtr<IStream> clone;
            assert(opened.value->stream->Clone(&clone) == S_OK);
            held.reset(); opened.value.reset();
            assert(!f.open(CustodyFileAccess::writeExisting).ok());
            assert(!ProtectedCustodyFiles::open(f.root, "package-a", member, CustodyFileAccess::writeExisting).ok());
            clone.Reset(); assert(f.open(CustodyFileAccess::writeExisting).ok());
            assert(ProtectedCustodyFiles::open(f.root, "package-a", member, CustodyFileAccess::writeExisting).ok());
            assert(writes == 0 && renames == 0 && flushes == 0);
        }
        for (unsigned fault = 1; fault <= 3; ++fault) {
            commit(fault+2, 2, fault); auto held = pair();
            const auto failed = openProtectedCustodyReader(f.root, held, static_cast<unsigned>((fault+1)%2), 0, cancelled);
            assert(!failed.ok() && failed.error == (fault == 3 ? CustodyFileError::identityMismatch : CustodyFileError::invalidContent));
        }
        commit(6, 3); // Unavailable actual generation is not synthesized from immutable blocks.
        // Strict batch preflight now notices the preceding wrong-ID sibling
        // before member IO. Keep that rejection AND the clean unavailable-index regression.
        { auto held = pair(); assert(openProtectedCustodyReader(f.root, held, 1, 0, cancelled).error == CustodyFileError::identityMismatch); }
        commit(7, 2); commit(8, 3);
        { auto held = pair(); assert(openProtectedCustodyReader(f.root, held, 1, 0, cancelled).error == CustodyFileError::recoveryRequired); }
        commit(9, 1);
        if (count) {
            assert(DeleteFileW((f.root/L"package-a"/L".custody-v1"/L"media"/L"block.0.2").c_str()));
            auto held = pair(); const auto failed = openProtectedCustodyReader(f.root, held, 0, 0, cancelled);
            assert(!failed.ok() && failed.error == CustodyFileError::ioFailed && failed.nativeError == ERROR_FILE_NOT_FOUND);
        } // Bad other slot keeps the original cause; no healthy-member partial result.
        assert(DeleteFileW((f.root/L"package-a"/L".custody-v1"/L"media"/L"index.1").c_str()));
        { auto held = pair(); assert(openProtectedCustodyReader(f.root, held, 0, 0, cancelled).error == CustodyFileError::recoveryRequired); }
    }
    assert(CustodyOwnedMemory::usedBytes() == before);
}
void sealedPackageGroup() {
    inject(FileFault::none);
    const auto before = CustodyOwnedMemory::usedBytes();
    Fixture f(CustodyRole::packageState, L"package-state");
    auto cancelled = std::make_shared<std::atomic<bool>>(false);
    std::array<CustodyContext, 5> contexts;
    for (unsigned role = 0; role < 5; ++role) {
        contexts[role] = {f.context.storeId, f.context.objectId, static_cast<CustodyRole>(role+1)};
        contexts[role].objectId[0] = static_cast<std::uint8_t>(role+42);
        auto files = ProtectedCustodyFiles::open(f.root, "package-a", contexts[role], CustodyFileAccess::createNew); assert(files.ok());
        for (std::uint64_t generation : {1ULL, 2ULL}) {
            CustodyBytes plain{static_cast<std::uint8_t>(role+generation)};
            auto cipher = ProtectedCustodyCodec::sealBlock(contexts[role], 0, generation, plain); assert(cipher.ok());
            auto block = (*files.value)->writeBlock(0, generation, 1, *cipher.value); assert(block.ok());
            CustodyIndex index{generation, 1, {{generation, *block.value, 0}}};
            const auto publishAt = [&](unsigned slot) {
                auto encoded = ProtectedCustodyCodec::sealIndex(contexts[role], slot, index); assert(encoded.ok());
                assert((*files.value)->publishIndex(slot, *encoded.value).state == CustodyPublishState::published);
            };
            publishAt(static_cast<unsigned>(generation-1));
            if (role >= 3 && generation == 1) publishAt(1); // Manifest/recovery metadata birth BOTH.
        }
    }
    const auto commit = [&](std::uint64_t generation, unsigned fault = 0) {
        CustodyPackageValue v; v.context = f.context; v.generation = generation;
        const std::string directory = "package-a"; std::copy(directory.begin(), directory.end(), v.directory.begin());
        v.phase = CustodyPackagePhase::sealedDegraded; v.reason = ReasonCode::clockDiscontinuity; v.refCount = 5;
        for (unsigned i = 0; i < 5; ++i) {
            const unsigned role = generation == 1 ? i : 4-i; // Physical slot order is not role order.
            auto& ref = v.refs[i]; ref.role = contexts[role].role; ref.objectId = contexts[role].objectId;
            ref.sealed = true; ref.generation = generation == 1 ? 1 : 2; ref.length = 1;
            const std::uint8_t byte = static_cast<std::uint8_t>(role+*ref.generation);
            ref.sha256 = custody_detail::digest(&byte, 1); assert(ref.sha256);
        }
        if (fault == 1) v.refs[0].sha256->at(0) ^= 1; // Recovery: nonrequested sibling after canonical serialization.
        if (fault == 5) v.refs[4].sha256->at(0) ^= 1; // Canonical will exist only in the lower slot.
        if (fault == 3) v.refCount = 3; // Old slot alone retains canonical/media.
        if (fault == 4) {
            v.schema = 2;
            auto& ref = v.refs[4]; assert(ref.role == CustodyRole::canonical);
            ref.packed = true; ref.containerId = contexts[0].objectId;
            ref.generation = 1; ref.length = 0; ref.sha256 = custody_detail::digest(nullptr, 0);
            ref.committedExtent = ProtectedPackedCustodyFormat::appendOffset;
            ref.rootRef = ProtectedPackedCustodyFormat::encodeReference(PackedReference{}); assert(ref.rootRef);
        }
        if (fault == 2) {
            v.phase = CustodyPackagePhase::capturing; v.reason = ReasonCode::none; v.refCount = 1;
            v.refs[0] = {}; v.refs[0].role = CustodyRole::canonical; v.refs[0].objectId = contexts[0].objectId;
        }
        auto bytes = writeCustodyPackage(v, f.context, generation, directory); assert(bytes.ok());
        if (generation == 2) {
            // The production serializer sorts roles. Supply a valid reversed
            // wire array to test the reader's actual ordinal/role distinction.
            const std::string json(bytes.value->begin(), bytes.value->end());
            auto at = json.find("\"refs\":["); assert(at != std::string::npos); at += 8;
            std::string reversed = json.substr(0, at); std::array<std::string, 5> objects;
            for (auto& object : objects) { const auto end = json.find('}', at); assert(end != std::string::npos); object = json.substr(at, end-at+1); at = end+2; }
            for (auto i = objects.rbegin(); i != objects.rend(); ++i) { if (i != objects.rbegin()) reversed += ','; reversed += *i; }
            reversed += "]}"; bytes.value->assign(reversed.begin(), reversed.end());
        }
        assert(commitProtectedCustodyMetadata(f.root, directory, f.context, generation-1, *bytes.value, cancelled).state == CustodyCommitState::committed);
    };
    commit(1); commit(2);
    {
        auto held = ProtectedCustodyPackagePair::read(f.root, "package-a", f.context, cancelled); assert(held.ok());
        assert((*held.value)->slots()[1].refs[0].role == CustodyRole::recovery && (*held.value)->slots()[1].refs[4].role == CustodyRole::canonical);
        {
            std::array<CustodyPin, 32> pressure; inject(FileFault::none);
            assert(openProtectedCustodyReaders(f.root, *held.value, cancelled).error == CustodyFileError::allocationFailed && opens == 0 && reads == 0);
        }
        {
            std::array<CustodyNativeJob, 4> pressure; inject(FileFault::none);
            assert(openProtectedCustodyReaders(f.root, *held.value, cancelled).error == CustodyFileError::allocationFailed && opens == 0 && reads == 0);
        }
        {
            CustodyBytes pressure; pressure.reserve(CustodyOwnedMemory::limit-CustodyOwnedMemory::usedBytes()); inject(FileFault::none);
            assert(openProtectedCustodyReaders(f.root, *held.value, cancelled).error == CustodyFileError::allocationFailed && opens == 0 && reads == 0);
        }
        auto batch = openProtectedCustodyReaders(f.root, *held.value, cancelled); assert(batch.ok());
        for (unsigned slot : {0U, 1U}) for (unsigned i = 0; i < 5; ++i) {
            std::uint8_t byte = 0; ULONG got = 0;
            assert((*batch.value)[slot][i].stream->Read(&byte, 1, &got) == S_OK && got == 1);
            const auto& ref = held.value->get()->slots()[slot].refs[i];
            assert(byte == static_cast<unsigned>(ref.role)-1+*ref.generation);
        }
        Microsoft::WRL::ComPtr<IStream> clone;
        assert((*batch.value)[0][0].stream->Clone(&clone) == S_OK);
        LARGE_INTEGER zero{};
        assert((*batch.value)[0][0].stream->Seek(zero, STREAM_SEEK_SET, nullptr) == S_OK);
        assert((*batch.value)[1][4].stream->Seek(zero, STREAM_SEEK_SET, nullptr) == S_OK);
        inject(FileFault::readFailed); flushOrdinal = 1;
        std::uint8_t byte = 0; ULONG got = 99;
        const auto firstFault = HRESULT_FROM_WIN32(ERROR_READ_FAULT);
        assert((*batch.value)[0][0].stream->Read(&byte, 1, &got) == firstFault && got == 0);
        assert((*batch.value)[1][4].stream->Read(&byte, 1, &got) == firstFault && got == 0 && reads == 1);
        cancelled->store(true);
        assert((*batch.value)[1][1].stream->Read(&byte, 1, &got) == firstFault && got == 0);
        assert(clone->Read(&byte, 1, &got) == firstFault && got == 0); // Shared fault wins over late cancel.
        cancelled->store(false); inject(FileFault::none);
        held.value.reset(); batch.value.reset();
        assert(!f.open(CustodyFileAccess::writeExisting).ok());
        for (const auto& context : contexts)
            assert(!ProtectedCustodyFiles::open(f.root, "package-a", context, CustodyFileAccess::writeExisting).ok());
        clone.Reset(); assert(f.open(CustodyFileAccess::writeExisting).ok());
        for (const auto& context : contexts)
            assert(ProtectedCustodyFiles::open(f.root, "package-a", context, CustodyFileAccess::writeExisting).ok());
    }
    commit(3, 3);
    {
        auto held = ProtectedCustodyPackagePair::read(f.root, "package-a", f.context, cancelled); assert(held.ok());
        auto batch = openProtectedCustodyReaders(f.root, *held.value, cancelled); assert(batch.ok());
        assert(!(*batch.value)[0][3].stream && !(*batch.value)[0][4].stream && (*batch.value)[1][4].stream);
        Microsoft::WRL::ComPtr<IStream> clone; assert((*batch.value)[0][0].stream->Clone(&clone) == S_OK);
        held.value.reset(); batch.value.reset();
        for (unsigned role : {0U, 1U})
            assert(!ProtectedCustodyFiles::open(f.root, "package-a", contexts[role], CustodyFileAccess::writeExisting).ok());
        clone.Reset();
    }
    commit(4, 1);
    {
        auto held = ProtectedCustodyPackagePair::read(f.root, "package-a", f.context, cancelled); assert(held.ok());
        assert(openProtectedCustodyReaders(f.root, *held.value, cancelled).error == CustodyFileError::invalidContent);
        assert(openProtectedCustodyReader(f.root, *held.value, 1, 0, cancelled).error == CustodyFileError::invalidContent);
    }
    commit(5, 2);
    {
        auto held = ProtectedCustodyPackagePair::read(f.root, "package-a", f.context, cancelled); assert(held.ok());
        inject(FileFault::none);
        // LIVE is now supported, but the preceding slot's bad sealed SHA still
        // rejects the whole group, including the otherwise healthy target.
        assert(openProtectedCustodyReaders(f.root, *held.value, cancelled).error == CustodyFileError::invalidContent && reads > 0 && opens > 0);
        assert(openProtectedCustodyReader(f.root, *held.value, 1, 0, cancelled).error == CustodyFileError::invalidContent);
    }
    commit(6); commit(7, 4);
    {
        auto held = ProtectedCustodyPackagePair::read(f.root, "package-a", f.context, cancelled); assert(held.ok());
        inject(FileFault::none);
        const auto batch = openProtectedCustodyReaders(f.root, *held.value, cancelled);
        assert(!batch.value && batch.error == CustodyFileError::identityMismatch && reads == 0 && opens == 0);
        const auto single = openProtectedCustodyReader(f.root, *held.value, 0, 1, cancelled); // Healthy selected media.
        assert(!single.value && single.error == CustodyFileError::identityMismatch && reads == 0 && opens == 0);
    }
    commit(8, 5); commit(9, 3);
    {
        auto held = ProtectedCustodyPackagePair::read(f.root, "package-a", f.context, cancelled); assert(held.ok());
        assert((*held.value)->selectedSlot() == 0 && (*held.value)->current().refCount == 3);
        const auto batch = openProtectedCustodyReaders(f.root, *held.value, cancelled);
        assert(!batch.value && batch.error == CustodyFileError::invalidContent);
        const auto single = openProtectedCustodyReader(f.root, *held.value, 0, 0, cancelled); // Healthy selected playback.
        assert(!single.value && single.error == CustodyFileError::invalidContent);
    }
    assert(CustodyOwnedMemory::usedBytes() == before);
}
void livePackageGroup() {
    inject(FileFault::none);
    const auto before = CustodyOwnedMemory::usedBytes();
    for (unsigned fault = 0; fault < 5; ++fault) {
        Fixture f(CustodyRole::packageState, L"package-state");
        auto cancelled = std::make_shared<std::atomic<bool>>(false);
        std::array<CustodyContext, 4> contexts;
        for (unsigned role = 0; role < 4; ++role) {
            contexts[role] = {f.context.storeId, f.context.objectId, static_cast<CustodyRole>(role+1)};
            contexts[role].objectId[0] = static_cast<std::uint8_t>(role+42);
            auto files = ProtectedCustodyFiles::open(f.root, "package-a", contexts[role], CustodyFileAccess::createNew); assert(files.ok());
            for (const auto generation : {2ULL, 3ULL}) {
                const CustodyBytes plain = generation == 2 ? CustodyBytes{1, 2, 3} : CustodyBytes{8, 9, 10, 11, 12};
                auto cipher = ProtectedCustodyCodec::sealBlock(contexts[role], 0, generation, plain); assert(cipher.ok());
                auto block = (*files.value)->writeBlock(0, generation, static_cast<std::uint32_t>(plain.size()), *cipher.value); assert(block.ok());
                CustodyIndex index{generation, plain.size(), {{generation, *block.value, 0}}};
                const auto slot = static_cast<unsigned>((generation-1)%2);
                auto encoded = ProtectedCustodyCodec::sealIndex(contexts[role], slot, index); assert(encoded.ok());
                assert((*files.value)->publishIndex(slot, *encoded.value).state == CustodyPublishState::published);
            }
        }
        const auto commit = [&](std::uint64_t generation, CustodyPackagePhase phase, bool badHash = false) {
            CustodyPackageValue v; v.context = f.context; v.generation = generation; v.phase = phase;
            const std::string directory = "package-a"; std::copy(directory.begin(), directory.end(), v.directory.begin());
            const bool live = phase == CustodyPackagePhase::capturing || phase == CustodyPackagePhase::finalizing;
            const bool normal = phase == CustodyPackagePhase::sealedNormal;
            v.reason = live || normal ? ReasonCode::none : ReasonCode::clockDiscontinuity;
            v.refCount = normal ? 3 : 1;
            for (unsigned i = 0; i < v.refCount; ++i) {
                const auto role = normal ? i+1 : 0;
                auto& ref = v.refs[i]; ref.role = contexts[role].role; ref.objectId = contexts[role].objectId;
                if (!live) {
                    ref.sealed = true; ref.generation = 2; ref.length = 3;
                    const CustodyBytes bytes{1, 2, 3}; ref.sha256 = custody_detail::digest(bytes.data(), bytes.size()); assert(ref.sha256);
                    if (badHash) ref.sha256->at(0) ^= 1;
                }
                if (fault == 4 && !live && !normal) ref.objectId[0] ^= 0x40;
            }
            auto bytes = writeCustodyPackage(v, f.context, generation, directory); assert(bytes.ok());
            assert(commitProtectedCustodyMetadata(f.root, directory, f.context, generation-1, *bytes.value, cancelled).state == CustodyCommitState::committed);
        };
        commit(1, CustodyPackagePhase::capturing); // Initial BOTH metadata slots are LIVE.
        if (!fault) {
            auto held = ProtectedCustodyPackagePair::read(f.root, "package-a", f.context, cancelled); assert(held.ok());
            auto batch = openProtectedCustodyReaders(f.root, *held.value, cancelled); assert(batch.ok());
            for (unsigned slot : {0U, 1U}) {
                STATSTG stat{}; assert((*batch.value)[slot][0].stream->Stat(&stat, STATFLAG_NONAME) == S_OK && stat.cbSize.QuadPart == 5);
                std::array<std::uint8_t, 6> bytes{}; ULONG got = 0;
                assert((*batch.value)[slot][0].stream->Read(bytes.data(), 6, &got) == S_FALSE && got == 5 && bytes[0] == 8);
                assert(openProtectedCustodyReader(f.root, *held.value, slot, 0, cancelled).error == CustodyFileError::invalidInput);
            }
        }
        commit(2, CustodyPackagePhase::sealedDegraded, fault == 3);
        const auto canonical = f.root/L"package-a"/L".custody-v1"/L"canonical";
        if (fault == 1) assert(DeleteFileW((canonical/L"block.0.3").c_str())); // LIVE current DATA, healthy sealed peer.
        if (fault == 2) assert(DeleteFileW((canonical/L"index.0").c_str())); // Singleton verified is NOT BOTH authority.
        {
            auto held = ProtectedCustodyPackagePair::read(f.root, "package-a", f.context, cancelled); assert(held.ok());
            inject(FileFault::none);
            auto batch = openProtectedCustodyReaders(f.root, *held.value, cancelled);
            if (fault) {
                assert(!batch.value && batch.error == (fault == 1 ? CustodyFileError::ioFailed : fault == 2 ? CustodyFileError::recoveryRequired
                    : fault == 3 ? CustodyFileError::invalidContent : CustodyFileError::identityMismatch));
                if (fault == 1) assert(batch.nativeError == ERROR_FILE_NOT_FOUND);
                if (fault == 4) assert(opens == 0 && reads == 0); // Identity preflight still precedes IO.
                assert(writes == 0 && flushes == 0 && renames == 0);
                continue;
            }
            assert(batch.ok());
            for (unsigned slot : {0U, 1U}) {
                std::array<std::uint8_t, 6> bytes{}; ULONG got = 0;
                assert((*batch.value)[slot][0].stream->Read(bytes.data(), 6, &got) == S_FALSE);
                assert(got == (slot ? 3U : 5U) && bytes[0] == (slot ? 1 : 8)); // LIVE highest; SEALED exact older g2.
                ULARGE_INTEGER size{}; assert((*batch.value)[slot][0].stream->SetSize(size) == STG_E_ACCESSDENIED);
                assert((*batch.value)[slot][0].stream->Write(bytes.data(), 1, &got) == STG_E_ACCESSDENIED && got == 0);
            }
            batch.value.reset(); // Independent factory must not reopen an already exclusively held role.
            auto single = openProtectedCustodyReader(f.root, *held.value, 1, 0, cancelled); assert(single.ok());
            assert(writes == 0 && flushes == 0 && renames == 0);
        }
        commit(3, CustodyPackagePhase::finalizing); // Same live/sealed transition, opposite physical order.
        {
            auto held = ProtectedCustodyPackagePair::read(f.root, "package-a", f.context, cancelled); assert(held.ok());
            auto batch = openProtectedCustodyReaders(f.root, *held.value, cancelled); assert(batch.ok());
        }
        commit(4, CustodyPackagePhase::sealedNormal); // Old LIVE canonical is lower-slot-only, never erased.
        {
            auto held = ProtectedCustodyPackagePair::read(f.root, "package-a", f.context, cancelled); assert(held.ok());
            auto batch = openProtectedCustodyReaders(f.root, *held.value, cancelled); assert(batch.ok());
            assert((*held.value)->current().phase == CustodyPackagePhase::sealedNormal && !(*batch.value)[0][1].stream);
            Microsoft::WRL::ComPtr<IStream> clone; assert((*batch.value)[1][0].stream->Clone(&clone) == S_OK);
            inject(FileFault::readFailed);
            std::uint8_t byte = 0; ULONG got = 99;
            const auto firstFault = HRESULT_FROM_WIN32(ERROR_READ_FAULT);
            assert((*batch.value)[0][0].stream->Read(&byte, 1, &got) == firstFault && got == 0);
            cancelled->store(true);
            assert(clone->Read(&byte, 1, &got) == firstFault && got == 0);
            inject(FileFault::none); cancelled->store(false);
            held.value.reset(); batch.value.reset();
            assert(!f.open(CustodyFileAccess::writeExisting).ok());
            for (const auto& context : contexts)
                assert(!ProtectedCustodyFiles::open(f.root, "package-a", context, CustodyFileAccess::writeExisting).ok());
            clone.Reset(); assert(f.open(CustodyFileAccess::writeExisting).ok());
            for (const auto& context : contexts)
                assert(ProtectedCustodyFiles::open(f.root, "package-a", context, CustodyFileAccess::writeExisting).ok());
        }
    }
    assert(CustodyOwnedMemory::usedBytes() == before);
}
CustodyPackageReference protectRecordingMember(Fixture& f, CustodyRole role, const CustodyBytes& bytes,
    const std::shared_ptr<std::atomic<bool>>& cancelled) {
    CustodyPackageReference ref; ref.role = role; ref.objectId[0] = static_cast<std::uint8_t>(40+static_cast<unsigned>(role)); ref.sealed = true;
    const CustodyContext context{f.context.storeId,ref.objectId,role};
    const bool audio = static_cast<unsigned>(role) <= static_cast<unsigned>(CustodyRole::playback);
    if (audio) {
        auto writer = ProtectedCustodyWriter::open(f.root,"package-a",context,0,cancelled); assert(writer.ok());
        assert((*writer.value)->writeAt(0,bytes.data(),bytes.size()).ok());
        assert((*writer.value)->checkpoint().state == CustodyCommitState::committed);
        assert((*writer.value)->writeAt(0,bytes.data(),1).ok());
        assert((*writer.value)->checkpoint().state == CustodyCommitState::committed);
    } else assert(commitProtectedCustodyMetadata(f.root,"package-a",context,0,bytes,cancelled).state == CustodyCommitState::committed);
    ref.generation = audio ? 2 : 1; ref.length = bytes.size(); ref.sha256 = custody_detail::digest(bytes.data(),bytes.size()); assert(ref.sha256);
    return ref;
}
void protectedPlayback(bool shortOnly = false) {
    inject(FileFault::none);
    const auto before = CustodyOwnedMemory::usedBytes();
    for (const auto& sampleCase : std::array<std::pair<bool, unsigned>, 7>{{{false, 10}, {true, 10}, {false, 20}, {false, 30}, {false, 1000}, {true, 1000}, {false, 30'000}}}) {
        const auto damaged = sampleCase.first;
        const auto durationMs = sampleCase.second;
        if (shortOnly && durationMs >= 1000) continue;
        Fixture f(CustodyRole::packageState, L"package-state");
        auto cancelled = std::make_shared<std::atomic<bool>>(false);
        const auto plain = f.root / L"generated-audio";
        const auto encoded = testing::makeGeneratedLegacyPackage(plain, durationMs/10);
        assert(encoded.durationMs == durationMs);
        CustodyPackageValue package; package.context = f.context; package.generation = 1;
        package.phase = CustodyPackagePhase::sealedNormal; package.refCount = 3;
        const std::string directory = "package-a";
        std::copy(directory.begin(), directory.end(), package.directory.begin());
        const std::array<const wchar_t*, 3> names{L"meeting-transcription.wav", L"meeting-review.m4a", L"manifest.json"};
        for (unsigned i = 0; i < names.size(); ++i) {
            std::ifstream input(plain / names[i], std::ios::binary); assert(input);
            const std::vector<char> fixture{std::istreambuf_iterator<char>(input), {}};
            CustodyBytes bytes(fixture.begin(), fixture.end());
            if (damaged && i == 1) {
                // Test-only MP4 mutation, preserving all header/sample tables.
                const auto big = [&](std::size_t at, unsigned count) {
                    assert(at <= bytes.size() && count <= bytes.size()-at);
                    std::uint64_t n = 0; for (unsigned j = 0; j < count; ++j) n = (n << 8) | bytes[at+j]; return n;
                };
                bool changed = false;
                for (std::size_t at = 0; at < bytes.size();) {
                    assert(bytes.size()-at >= 8);
                    auto size = big(at, 4); const auto header = size == 1 ? 16U : 8U;
                    if (size == 1) size = big(at+8, 8);
                    if (size == 0) size = bytes.size()-at;
                    assert(size >= header && size <= bytes.size()-at);
                    if (std::memcmp(bytes.data()+at+4, "mdat", 4) == 0) {
                        assert(size > header);
                        std::fill(bytes.begin()+static_cast<std::ptrdiff_t>(at+header),
                            bytes.begin()+static_cast<std::ptrdiff_t>(at+size), std::uint8_t{255}); changed = true;
                    }
                    at += static_cast<std::size_t>(size);
                }
                assert(changed);
            }
            if (damaged && i == 2) {
                // The semantic counterexample also has a correct manifest SHA.
                // A descriptor mismatch must not stand in for real AAC rejection.
                std::string json(bytes.begin(), bytes.end());
                const auto at = json.find(encoded.playbackSha256); assert(at != std::string::npos);
                std::string hash;
                for (auto byte : *package.refs[1].sha256) { hash += "0123456789abcdef"[byte >> 4]; hash += "0123456789abcdef"[byte & 15]; }
                json.replace(at, 64, hash); bytes.assign(json.begin(), json.end());
            }
            package.refs[i] = protectRecordingMember(f,static_cast<CustodyRole>(i+2),bytes,cancelled);
        }
        const auto metadata = writeCustodyPackage(package, f.context, 1, directory); assert(metadata.ok());
        assert(commitProtectedCustodyMetadata(f.root, directory, f.context, 0, *metadata.value, cancelled).state == CustodyCommitState::committed);
        auto pair = ProtectedCustodyPackagePair::read(f.root, directory, f.context, cancelled); assert(pair.ok());
        auto semantic = LocalRecordingPackage::inspectProtected(f.root, *pair.value, "synthetic-session", cancelled);
        if (damaged) assert(!semantic.ok() && semantic.error == CustodyFileError::invalidContent);
        else {
            assert(semantic.ok());
            assert((*semantic.value)->evidence().integrity == PackageIntegrity::valid);
            assert((*semantic.value)->evidence().durationMs == durationMs);
            assert(!(*semantic.value)->evidence().manifestSessionMatched); // Known no-session Windows legacy.
            assert(!ProtectedCustodyFiles::open(f.root, directory,
                {f.context.storeId, package.refs[0].objectId, CustodyRole::media}, CustodyFileAccess::writeExisting).ok());
        }
        semantic.value.reset();
        const auto result = LocalRecordingPackage::readProtectedPlayback(f.root, *pair.value, durationMs, cancelled);
        std::printf("protected-aac damaged=%u duration_ms=%u accepted=%u error=%u native=0x%08x frames=%llu\n",
            static_cast<unsigned>(damaged), durationMs, static_cast<unsigned>(result.ok()), static_cast<unsigned>(result.error),
            result.nativeError, static_cast<unsigned long long>(result.ok() ? result.value->decodedFrames : 0));
        std::fflush(stdout);
        if (damaged) assert(!result.ok() && result.error == CustodyFileError::invalidContent);
        else {
            assert(result.ok() && result.value->decodedFrames > 0 && result.value->decodedFrames <= (durationMs+100ULL)*48);
            if (!result.value->containerDuration100ns) {
                assert(durationMs < 22 && result.value->decodedFrames == 1024);
                // Same real AAC and protected refs: a longer logical duration must not use the exception.
                assert(!LocalRecordingPackage::readProtectedPlayback(f.root, *pair.value, 30, cancelled).ok());
            }
            cancelled->store(true);
            assert(LocalRecordingPackage::readProtectedPlayback(f.root, *pair.value, durationMs, cancelled).nativeError == ERROR_OPERATION_ABORTED);
            cancelled->store(false);
            {
                std::array<CustodyNativeJob, 4> jobs;
                assert(LocalRecordingPackage::readProtectedPlayback(f.root, *pair.value, durationMs, cancelled).error == CustodyFileError::allocationFailed);
            }
            assert(LocalRecordingPackage::readProtectedPlayback(f.root, *pair.value, durationMs, cancelled).ok());
            inject(FileFault::none);
            auto batch = openProtectedCustodyReaders(f.root, *pair.value, cancelled); assert(batch.ok());
            const auto beforeDecoder = reads; batch.value.reset();
            inject(FileFault::none);
            afterRead = [&] { if (reads == beforeDecoder+1) cancelled->store(true); };
            const auto interrupted = LocalRecordingPackage::readProtectedPlayback(f.root, *pair.value, durationMs, cancelled);
            afterRead = {};
            assert(cancelled->load() && !interrupted.ok() && interrupted.nativeError != 0);
            cancelled->store(false); inject(FileFault::none);
            assert(LocalRecordingPackage::readProtectedPlayback(f.root, *pair.value, durationMs, cancelled).ok());
            inject(FileFault::readFailed);
            assert(!LocalRecordingPackage::readProtectedPlayback(f.root, *pair.value, durationMs, cancelled).ok());
            inject(FileFault::none);
            afterRead = [&] { if (reads == beforeDecoder+1) throw std::bad_alloc(); };
            const auto noMemory = LocalRecordingPackage::readProtectedPlayback(f.root, *pair.value, durationMs, cancelled);
            afterRead = {};
            assert(!noMemory.ok() && noMemory.error == CustodyFileError::allocationFailed);
            inject(FileFault::none);
            assert(LocalRecordingPackage::readProtectedPlayback(f.root, *pair.value, durationMs, cancelled).ok());
            // Corrupt a sibling's real encrypted DATA, not the AAC being decoded.
            const auto sibling = f.root/L"package-a"/L".custody-v1"/L"media"/L"block.0.2";
            std::fstream mutate(sibling, std::ios::in | std::ios::out | std::ios::binary); assert(mutate);
            char original = 0; mutate.read(&original, 1); assert(mutate.good());
            const auto wrong = static_cast<char>(original ^ 1);
            mutate.seekp(0); mutate.write(&wrong, 1); mutate.flush(); assert(mutate.good()); mutate.close();
            const auto badSibling = LocalRecordingPackage::readProtectedPlayback(f.root, *pair.value, durationMs, cancelled);
            assert(!badSibling.ok() && badSibling.error == CustodyFileError::invalidContent);
            assert(LocalRecordingPackage::inspectProtected(f.root,*pair.value,"synthetic-session",cancelled).error == CustodyFileError::invalidContent);
            mutate.open(sibling, std::ios::in | std::ios::out | std::ios::binary); assert(mutate);
            mutate.seekp(0); mutate.write(&original, 1); mutate.close();
            assert(LocalRecordingPackage::readProtectedPlayback(f.root, *pair.value, durationMs, cancelled).ok());
        }
        pair.value.reset();
        assert(f.open(CustodyFileAccess::writeExisting).ok());
    }
    assert(CustodyOwnedMemory::usedBytes() == before);
}
void protectedRecordingSemantics() {
    inject(FileFault::none); const auto before = CustodyOwnedMemory::usedBytes();
    {
        Fixture generated(CustodyRole::packageState,L"package-state");
        const auto normalResult = testing::makeGeneratedLegacyPackage(generated.root/L"normal", 100);
        const auto degradedResult = testing::makeGeneratedLegacyPackage(generated.root/L"degraded", 100, ReasonCode::clockDiscontinuity);
        testing::writeGeneratedPrefix(generated.root/L"prefix", 100, ReasonCode::clockDiscontinuity);
        assert(!std::filesystem::exists(generated.root/L"prefix"/L"manifest.json"));
        const auto read = [](const std::filesystem::path& path) { std::ifstream input(path,std::ios::binary); assert(input); return std::string(std::istreambuf_iterator<char>(input),{}); };
        const auto change = [](std::string text,std::string_view from,std::string_view to) { const auto at = text.find(from); assert(at != std::string::npos); text.replace(at,from.size(),to); return text; };
        const auto append = [](std::string text,std::string_view field) { assert(text.back() == '}'); text.pop_back(); text += ','; text += field; text += '}'; return text; };
        const auto base = read(normalResult.manifestPath);
        const auto normalArtifactsAt = base.find(",\"artifacts\":"); assert(normalArtifactsAt != std::string::npos);
        const auto normalWithoutArtifacts = base.substr(0,normalArtifactsAt)+"}";
        const std::string open = "{\"segmentId\":\"seg-a\",\"sessionId\":\"synthetic-session\",\"control\":\"pause\",\"startedAt\":\"2026-01-02T09:00:00Z\",\"startMonotonicMs\":100,\"durationMs\":0,\"localMicTreatment\":\"silenced\",\"initiator\":\"user\",\"diagnosticSafe\":true}";
        const auto closed = append(change(open,"\"durationMs\":0","\"durationMs\":150"),"\"endedAt\":\"2026-01-02T08:00:00Z\",\"endMonotonicMs\":250");
        const auto withSegment = [&](std::string segment) { return append(base,"\"privacySegments\":["+segment+"]"); };
        struct Case { const char* name; std::string json; bool accepted, sessionMatched = false; };
        std::vector<Case> cases{
            {"current_legacy",base,true},
            {"normal_without_artifacts",append(append(normalWithoutArtifacts,"\"sessionId\":\"synthetic-session\""),"\"privacySegments\":[]"),false},
            {"pre_status",change(base,"\"capture_status\":\"normal\",\"capture_reason_code\":\"none\",",""),true},
            {"escaped_schema_key",change(base,"schema_version","sch\\u0065ma_version"),true},
            {"session_present",append(base,"\"sessionId\":\"synthetic-session\""),true,true},
            {"session_mismatch",append(base,"\"sessionId\":\"other-session\""),false},
            {"privacy_open",withSegment(open),true},
            {"privacy_closed_wall_rollback",withSegment(closed),true},
            {"privacy_unicode",withSegment(change(open,"seg-a","\\u6bb5-\\ud83d\\ude00")),true},
            {"privacy_leap_date",withSegment(change(open,"2026-01-02","2024-02-29")),true},
            {"short_false",append(base,"\"short_recording_discarded\":false"),true},
            {"short_true",append(base,"\"short_recording_discarded\":true"),false},
            {"short_wrong_alias",append(base,"\"shortRecordingDiscarded\":false"),false},
            {"unknown_key",append(base,"\"unknown\":true"),false},
            {"decoded_duplicate_key",append(base,"\"duration_\\u006ds\":1000"),false},
            {"schema_null",change(base,"\"local-recording-manifest.v5\"","null"),false},
            {"duration_exponent",change(base,"\"duration_ms\":1000","\"duration_ms\":1e3"),false},
            {"duration_leading_zero",change(base,"\"duration_ms\":1000","\"duration_ms\":01000"),false},
            {"duration_overflow",change(base,"\"duration_ms\":1000","\"duration_ms\":18446744073709551616"),false},
            {"time_partial",change(base,"\"started_at_ms\":"+std::to_string(normalResult.startedAtMs)+",",""),false},
            {"time_impossible",change(base,"\"stopped_at_ms\":"+std::to_string(normalResult.stoppedAtMs),"\"stopped_at_ms\":1"),false},
            {"offset_outside",change(base,"\"display_timezone_offset_minutes\":"+std::to_string(normalResult.displayTimezoneOffsetMinutes),"\"display_timezone_offset_minutes\":841"),false},
            {"offset_minus_space",change(base,"\"display_timezone_offset_minutes\":"+std::to_string(normalResult.displayTimezoneOffsetMinutes),"\"display_timezone_offset_minutes\":- 1"),false},
            {"status_without_reason",change(base,"\"capture_reason_code\":\"none\",",""),false},
            {"media_descriptor_mismatch",change(base,"\"bytes\":"+std::to_string(normalResult.wavBytes),"\"bytes\":1"),false},
            {"privacy_wrong_session",withSegment(change(open,"synthetic-session","other-session")),false},
            {"privacy_end_null",withSegment(append(open,"\"endedAt\":null")),false},
            {"privacy_end_one_only",withSegment(append(open,"\"endMonotonicMs\":200")),false},
            {"privacy_open_duration",withSegment(change(open,"\"durationMs\":0","\"durationMs\":1")),false},
            {"privacy_negative",withSegment(change(open,"\"startMonotonicMs\":100","\"startMonotonicMs\":-1")),false},
            {"privacy_int64_overflow",withSegment(change(open,"\"startMonotonicMs\":100","\"startMonotonicMs\":9223372036854775808")),false},
            {"privacy_duration_mismatch",withSegment(change(closed,"\"durationMs\":150","\"durationMs\":149")),false},
            {"privacy_end_before_start",withSegment(change(closed,"\"endMonotonicMs\":250","\"endMonotonicMs\":99")),false},
            {"privacy_missing_initiator",withSegment(change(open,"\"initiator\":\"user\",","")),false},
            {"privacy_unknown_enum",withSegment(change(open,"\"pause\"","\"PAUSE\"")),false},
            {"privacy_invalid_date",withSegment(change(open,"2026-01-02","2026-02-30")),false},
            {"privacy_isolated_surrogate",withSegment(change(open,"seg-a","\\ud800")),false},
            {"privacy_invalid_escape",withSegment(change(open,"seg-a","\\uqqqq")),false},
            {"privacy_invalid_utf8",withSegment(change(open,"seg-a",std::string(1,static_cast<char>(255)))),false},
            {"privacy_decoded_duplicate_id",withSegment(open+","+change(open,"seg-a","seg-\\u0061")),false},
            {"privacy_duplicate_field",withSegment(append(open,"\"duration\\u004ds\":0")),false},
            {"privacy_bool_wrong_type",withSegment(change(open,"\"diagnosticSafe\":true","\"diagnosticSafe\":1")),false},
            {"manifest_bom",std::string("\xef\xbb\xbf")+base,false},
            {"manifest_trailing",base+"x",false}
        };
        std::string history;
        for (unsigned i = 0; i < 40; ++i) { if (i) history += ','; history += change(open,"seg-a","segment-"+std::to_string(i)); }
        const auto longManifest = withSegment(history); assert(longManifest.size() > 4096 && longManifest.size() < 65536);
        cases.push_back({"privacy_history_above_4096",longManifest,true});
        auto limitManifest = longManifest; limitManifest.append(65536-limitManifest.size(),' ');
        cases.push_back({"manifest_exact_65536",limitManifest,true});
        const std::array<std::string,2> audio{read(normalResult.wavPath),read(normalResult.playbackPath)};
        for (const auto& test : cases) {
            Fixture f(CustodyRole::packageState,L"package-state"); auto cancel = std::make_shared<std::atomic<bool>>(false);
            CustodyPackageValue package; package.context = f.context; package.generation = 1; package.phase = CustodyPackagePhase::sealedNormal;
            std::copy_n("package-a",9,package.directory.begin()); package.refCount = 3;
            for (unsigned i = 0; i < 3; ++i) { const auto& content = i == 2 ? test.json : audio[i];
                package.refs[i] = protectRecordingMember(f,static_cast<CustodyRole>(i+2),CustodyBytes(content.begin(),content.end()),cancel); }
            const auto value = writeCustodyPackage(package,f.context,1,"package-a"); assert(value.ok());
            assert(commitProtectedCustodyMetadata(f.root,"package-a",f.context,0,*value.value,cancel).state == CustodyCommitState::committed);
            auto pair = ProtectedCustodyPackagePair::read(f.root,"package-a",f.context,cancel); assert(pair.ok());
            auto result = LocalRecordingPackage::inspectProtected(f.root,*pair.value,"synthetic-session",cancel);
            std::printf("protected-v5 case=%s accepted=%u error=%u native=0x%08x\n",test.name,static_cast<unsigned>(result.ok()),static_cast<unsigned>(result.error),result.nativeError); std::fflush(stdout);
            assert(result.ok() == test.accepted);
            if (test.accepted) {
                assert((*result.value)->evidence().durationMs == 1000 && (*result.value)->evidence().manifestSessionMatched == test.sessionMatched);
                result.value.reset();
                cancel->store(true); assert(LocalRecordingPackage::inspectProtected(f.root,*pair.value,"synthetic-session",cancel).nativeError == ERROR_OPERATION_ABORTED); cancel->store(false);
                { std::array<CustodyNativeJob,4> jobs; assert(LocalRecordingPackage::inspectProtected(f.root,*pair.value,"synthetic-session",cancel).error == CustodyFileError::allocationFailed); }
                if (std::string_view(test.name) == "current_legacy") {
                    { CustodyBytes pressure; pressure.reserve(CustodyOwnedMemory::limit-CustodyOwnedMemory::usedBytes());
                      assert(LocalRecordingPackage::inspectProtected(f.root,*pair.value,"synthetic-session",cancel).error == CustodyFileError::allocationFailed); }
                    inject(FileFault::none); afterRead = [&] { if (reads == 1) cancel->store(true); };
                    assert(!LocalRecordingPackage::inspectProtected(f.root,*pair.value,"synthetic-session",cancel).ok());
                    afterRead = {}; cancel->store(false); inject(FileFault::none);
                }
                result = LocalRecordingPackage::inspectProtected(f.root,*pair.value,"synthetic-session",cancel); assert(result.ok());
            } else assert(result.error == CustodyFileError::invalidContent);
            pair.value.reset();
            if (result.ok()) assert(!f.open(CustodyFileAccess::writeExisting).ok());
            result.value.reset(); assert(f.open(CustodyFileAccess::writeExisting).ok());
            for (unsigned i = 0; i < 3; ++i) assert(ProtectedCustodyFiles::open(f.root,"package-a",
                {f.context.storeId,package.refs[i].objectId,package.refs[i].role},CustodyFileAccess::writeExisting).ok());
        }
        {
            Fixture f(CustodyRole::manifest,L"manifest"); auto cancel = std::make_shared<std::atomic<bool>>(false);
            CustodyBytes tooLarge(65537,32); inject(FileFault::none);
            const auto refused = commitProtectedCustodyMetadata(f.root,"package-a",f.context,0,tooLarge,cancel);
            assert(refused.state == CustodyCommitState::notCommitted && refused.error != CustodyFileError::none && writes == 0);
        }
        const auto canonicalBase = read(generated.root/L"prefix"/L".canonical-mix.f32.tmp");
        const auto recoveryBase = read(generated.root/L"prefix"/L"capture-recovery.json");
        const auto degradedManifest = read(degradedResult.manifestPath);
        const auto artifactsAt = degradedManifest.find(",\"artifacts\":"); assert(artifactsAt != std::string::npos);
        const auto degradedPrivacy = append(append(degradedManifest.substr(0,artifactsAt)+"}",
            "\"sessionId\":\"synthetic-session\""),"\"privacySegments\":["+open+"]");
        const std::array<std::string,2> degradedAudio{read(degradedResult.wavPath),read(degradedResult.playbackPath)};
        for (unsigned test = 0; test < 23; ++test) {
            Fixture f(CustodyRole::packageState,L"package-state"); auto cancel = std::make_shared<std::atomic<bool>>(false);
            auto canonical = canonicalBase, recovery = recoveryBase;
            if (test == 1) canonical += "xyz";
            if (test == 7) { const std::uint32_t nan = 0x7fc00000; std::memcpy(canonical.data(),&nan,4); }
            const auto digest = custody_detail::digest(reinterpret_cast<const std::uint8_t*>(canonical.data()),canonical.size()); assert(digest);
            std::string hash; for (auto byte : *digest) { hash += "0123456789abcdef"[byte >> 4]; hash += "0123456789abcdef"[byte & 15]; }
            constexpr std::string_view hashMarker = "\"canonical_sha256\":\"";
            const auto hashAt = recovery.find(hashMarker); assert(hashAt != std::string::npos);
            recovery.replace(hashAt+hashMarker.size(),64,hash);
            recovery = change(recovery,"\"canonical_bytes\":192000","\"canonical_bytes\":"+std::to_string(canonical.size()));
            if (test == 2) recovery = change(recovery,"\"trusted_prefix_frames\":100","\"trusted_prefix_frames\":99");
            if (test == 3) recovery = change(recovery,"clock_discontinuity","queue_overflow");
            if (test == 4) recovery = change(recovery,"\"trusted_prefix_frames\":100","\"trusted_prefix_frames\":101");
            if (test == 5) recovery = change(recovery,"\"trusted_prefix_frames\":100","\"trusted_prefix_frames\":0");
            if (test == 6) recovery = change(recovery,"\"canonical_bytes\":192000","\"canonical_bytes\":192001");
            if (test == 8) recovery[hashAt+hashMarker.size()] = recovery[hashAt+hashMarker.size()] == 'a' ? 'b' : 'a';
            CustodyPackageValue package; package.context = f.context; package.generation = 1; package.phase = CustodyPackagePhase::sealedDegraded; package.reason = ReasonCode::clockDiscontinuity;
            std::copy_n("package-a",9,package.directory.begin());
            package.refs[package.refCount++] = protectRecordingMember(f,CustodyRole::canonical,CustodyBytes(canonical.begin(),canonical.end()),cancel);
            package.refs[package.refCount++] = protectRecordingMember(f,CustodyRole::recovery,CustodyBytes(recovery.begin(),recovery.end()),cancel);
            if (test >= 14) {
                auto content = degradedPrivacy;
                if (test == 15) content = change(content,"\"sessionId\":\"synthetic-session\"","\"sessionId\":\"other-session\"");
                if (test == 16) content = append(content,"\"unknown\":true");
                if (test == 17) content = change(change(content,"\"capture_status\":\"degraded\"","\"capture_status\":\"normal\""),"clock_discontinuity","none");
                if (test == 18) content = change(content,"\"duration_ms\":1000","\"duration_ms\":990");
                if (test == 19) content = change(content,",\"privacySegments\":["+open+"]","");
                if (test == 20) content = change(content,",\"sessionId\":\"synthetic-session\"","");
                if (test == 22) content = change(content,"\"durationMs\":0","\"durationMs\":1");
                package.refs[package.refCount++] = protectRecordingMember(f,CustodyRole::manifest,CustodyBytes(content.begin(),content.end()),cancel);
                if (test == 21) package.refs[package.refCount++] = protectRecordingMember(f,CustodyRole::media,
                    CustodyBytes(degradedAudio[0].begin(),degradedAudio[0].end()),cancel);
            }
            for (unsigned i = 0; i < 3; ++i) if (test == 9 || ((test == 10 || test == 12) && i == 0) || ((test == 11 || test == 13) && i == 1)) {
                auto content = i == 2 ? degradedManifest : degradedAudio[i];
                if (test == 12) content[24] = 0; // Correct ref SHA, wrong WAV sample rate.
                if (test == 13) std::fill(content.begin(),content.end(),static_cast<char>(255)); // Real unreadable native final, no manifest substitute.
                package.refs[package.refCount++] = protectRecordingMember(f,static_cast<CustodyRole>(i+2),CustodyBytes(content.begin(),content.end()),cancel);
            }
            const auto value = writeCustodyPackage(package,f.context,1,"package-a"); assert(value.ok());
            assert(commitProtectedCustodyMetadata(f.root,"package-a",f.context,0,*value.value,cancel).state == CustodyCommitState::committed);
            auto pair = ProtectedCustodyPackagePair::read(f.root,"package-a",f.context,cancel); assert(pair.ok());
            auto result = LocalRecordingPackage::inspectProtected(f.root,*pair.value,"synthetic-session",cancel);
            std::printf("protected-v5 degraded_case=%u accepted=%u error=%u native=0x%08x\n",test,static_cast<unsigned>(result.ok()),static_cast<unsigned>(result.error),result.nativeError); std::fflush(stdout);
            assert(result.ok() == (test < 3 || (test >= 9 && test <= 11) || test == 14));
            if (result.ok()) { assert((*result.value)->evidence().integrity == PackageIntegrity::degraded);
                assert((*result.value)->evidence().trustedPrefixFrames == (test == 2 ? 99 : 100));
                assert((*result.value)->evidence().durationMs == (test == 2 ? 990 : 1000)); }
            else assert(result.error != CustodyFileError::none);
            pair.value.reset(); result.value.reset(); assert(f.open(CustodyFileAccess::writeExisting).ok());
        }
    }
    std::fprintf(stderr,"protected-v5 owned_before=%zu owned_after=%zu\n",before,CustodyOwnedMemory::usedBytes());
    std::fflush(stderr);
    assert(CustodyOwnedMemory::usedBytes() == before);
}
void readOnlyFilesAdmission() {
    const auto baseline = CustodyOwnedMemory::usedBytes();
    struct Result {
        CustodyFileError error = CustodyFileError::none, retry = CustodyFileError::none;
        std::uint32_t native = 0;
        bool control = false, quota = false, noWrites = false, artifactsUnchanged = false, released = false;
    };
    std::array<Result, 5> results{};
    for (unsigned test = 0; test != results.size(); ++test) {
        auto& result = results[test];
        {
            inject(FileFault::none); Fixture fixture;
            auto files = fixture.open(CustodyFileAccess::createNew); assert(files.ok());
            const auto index = snapshotData(fixture, **files.value);
            publish(fixture, **files.value, 0, index); publish(fixture, **files.value, 1, index);
            { const auto pair = (*files.value)->readValidatedMetadataPair(); result.control = pair.ok(); }
            if (test >= 3) assert(DeleteFileW((fixture.object() / L"index.0").c_str()));
            if (test == 4) fixture.write(fixture.object() / L"index.0", CustodyBytes(8, 0));
            const auto artifacts = writerArtifacts(fixture);
            {
                CustodyBytes pressure;
                inject(test == 1 ? FileFault::readFailed : test == 2 ? FileFault::readAborted : FileFault::none);
                if (test == 0) {
                    pressure.resize(CustodyOwnedMemory::limit - CustodyOwnedMemory::usedBytes());
                    result.quota = CustodyOwnedMemory::usedBytes() == CustodyOwnedMemory::limit;
                }
                if (test >= 3) afterRead = [&] {
                    wchar_t path[1024]{};
                    const auto count = GetFinalPathNameByHandleW(afterReadFile, path, 1024, FILE_NAME_NORMALIZED);
                    assert(count && count < 1024);
                    if (!result.quota && std::wstring_view(path, count).find(L"\\index.1") != std::wstring_view::npos) {
                        pressure.resize(CustodyOwnedMemory::limit - CustodyOwnedMemory::usedBytes());
                        result.quota = CustodyOwnedMemory::usedBytes() == CustodyOwnedMemory::limit;
                    }
                };
                const auto denied = (*files.value)->readValidatedMetadataPair();
                result.error = denied.error; result.native = denied.nativeError;
                afterRead = {};
                result.noWrites = !writes && !flushes && !renames && !creates;
            }
            inject(FileFault::none);
            { const auto pair = (*files.value)->readValidatedMetadataPair(); result.retry = pair.error; }
            result.noWrites = result.noWrites && !writes && !flushes && !renames && !creates;
            result.artifactsUnchanged = writerArtifacts(fixture) == artifacts;
        }
        result.released = CustodyOwnedMemory::usedBytes() == baseline;
        std::fprintf(stderr, "READ_ONLY_FILES case=%u control=%u quota=%u error=%u native=%u retry=%u no_writes=%u artifacts_unchanged=%u released=%u\n",
            test, result.control, result.quota, static_cast<unsigned>(result.error), result.native,
            static_cast<unsigned>(result.retry), result.noWrites, result.artifactsUnchanged, result.released);
    }
    std::fflush(stderr);
    for (const auto& result : results) {
        assert(result.control && result.released && result.noWrites && result.artifactsUnchanged &&
            "read_only_files_admission_requires_control_no_writes_and_release");
    }
    assert(results[0].quota && results[0].error == CustodyFileError::allocationFailed &&
        "read_only_files_quota_requires_exact_allocation_refusal");
    for (const unsigned test : {1U, 2U}) {
        assert(results[test].error == CustodyFileError::ioFailed &&
            results[test].native == static_cast<std::uint32_t>(test == 1 ? ERROR_READ_FAULT : ERROR_OPERATION_ABORTED) &&
            results[test].retry == CustodyFileError::writerFailed && "read_only_files_physical_fault_must_remain_sticky");
    }
    assert(results[3].quota && results[3].error == CustodyFileError::allocationFailed &&
        results[3].retry == CustodyFileError::writerFailed && "read_only_files_missing_slot_then_quota_must_remain_sticky");
    assert(results[4].quota && results[4].error == CustodyFileError::allocationFailed &&
        results[4].retry == CustodyFileError::writerFailed && "read_only_files_invalid_slot_then_quota_must_remain_sticky");
    assert(results[0].retry == CustodyFileError::none && "read_only_files_must_recover_after_transient_quota");
}

void readOnlyOwnerCancellation() {
    const auto baseline = CustodyOwnedMemory::usedBytes();
    struct Result {
        bool control = false, hit = false, actualCancellation = false, rootUncancelled = false;
        bool recovered = false, futureCreated = false, noWrites = false, released = false;
        CustodyFileError error = CustodyFileError::none, retry = CustodyFileError::none;
        std::uint32_t native = 0;
    };
    std::array<Result, 4> results{};
    for (unsigned test = 0; test != results.size(); ++test) {
        auto& result = results[test];
        const bool packageRead = test % 2 != 0, physical = test >= 2;
        {
            inject(FileFault::none); Fixture fixture;
            auto rootToken = std::make_shared<std::atomic<bool>>(false);
            auto opened = ProtectedCustodyStoreOwner::open(fixture.root / L"generated-store", rootToken); assert(opened.ok());
            auto owner = *opened.value;
            { auto package = owner->createPackage("generated-owner-cancel", rootToken); assert(package.ok()); }
            auto operationToken = std::make_shared<std::atomic<bool>>(false);
            unsigned validationRead = 0;
            const auto read = [&](const std::shared_ptr<std::atomic<bool>>& token) {
                if (packageRead) {
                    auto pair = owner->readPackage("generated-owner-cancel", token);
                    return std::pair{pair.error, pair.nativeError};
                }
                auto queue = owner->readQueueValue(token);
                return std::pair{queue.error, queue.nativeError};
            };
            {
                const auto queue = owner->readQueueValue(operationToken);
                const auto pair = owner->readPackage("generated-owner-cancel", operationToken);
                result.control = queue.ok() && pair.ok();
            }
            inject(FileFault::none);
            afterRead = [&] {
                wchar_t path[1024]{};
                const auto count = GetFinalPathNameByHandleW(afterReadFile, path, 1024, FILE_NAME_NORMALIZED);
                assert(count && count < 1024);
                if (std::wstring_view(path, count).find(L"\\bootstrap\\index.0") != std::wstring_view::npos) validationRead = reads;
            };
            const auto counted = read(operationToken); afterRead = {};
            assert(counted.first == CustodyFileError::none && validationRead);
            inject(physical ? FileFault::readAborted : FileFault::none, validationRead);
            if (!physical) afterRead = [&] {
                if (reads == validationRead) { result.hit = true; operationToken->store(true); }
            };
            const auto denied = read(operationToken); afterRead = {};
            if (physical) result.hit = reads == validationRead;
            result.actualCancellation = operationToken->load();
            result.rootUncancelled = !rootToken->load();
            result.error = denied.first; result.native = denied.second;
            result.noWrites = !writes && !flushes && !renames && !creates;
            inject(FileFault::none);
            auto freshToken = std::make_shared<std::atomic<bool>>(false);
            const auto retried = read(freshToken);
            result.retry = retried.first; result.recovered = retried.first == CustodyFileError::none;
            result.noWrites = result.noWrites && !writes && !flushes && !renames && !creates;
            { auto package = owner->createPackage("generated-after-owner-cancel", freshToken); result.futureCreated = package.ok(); }
        }
        result.released = CustodyOwnedMemory::usedBytes() == baseline;
        std::fprintf(stderr, "READ_ONLY_OWNER case=%u package=%u physical=%u control=%u hit=%u token_cancelled=%u root_uncancelled=%u error=%u native=%u retry=%u future_created=%u no_writes=%u released=%u\n",
            test, packageRead, physical, result.control, result.hit, result.actualCancellation, result.rootUncancelled,
            static_cast<unsigned>(result.error), result.native, static_cast<unsigned>(result.retry), result.futureCreated,
            result.noWrites, result.released);
    }
    std::fflush(stderr);
    for (unsigned test = 0; test != results.size(); ++test) {
        const auto& result = results[test];
        assert(result.control && result.hit && result.rootUncancelled && result.noWrites && result.released &&
            result.actualCancellation == (test < 2) && "read_only_owner_cancellation_requires_qualified_control_and_release");
        assert(result.error == CustodyFileError::ioFailed && result.native == ERROR_OPERATION_ABORTED &&
            "read_only_owner_cancellation_requires_exact_native_995");
        if (test >= 2) assert(result.retry == CustodyFileError::recoveryRequired && !result.futureCreated &&
            "read_only_owner_native_995_without_cancelled_token_must_remain_sticky");
    }
    for (unsigned test = 0; test != 2; ++test) assert(results[test].recovered && results[test].futureCreated &&
        "read_only_owner_must_recover_after_operation_token_cancellation");
}

void snapshotChecks() {
    {
        Fixture fixture;
        auto files = fixture.open(CustodyFileAccess::createNew); assert(files.ok());
        const auto index = snapshotData(fixture, **files.value);
        publish(fixture, **files.value, 0, index); publish(fixture, **files.value, 1, index);
        const auto cipher = ProtectedCustodyCodec::sealIndex(fixture.context, 0, index); assert(cipher.ok());
        const auto block = ProtectedCustodyCodec::sealBlock(fixture.context, 0, 2, CustodyBytes{1, 2, 3, 4}); assert(block.ok());
        {
            CustodyBytes full; full.reserve(CustodyOwnedMemory::limit - CustodyOwnedMemory::usedBytes());
            inject(FileFault::none);
            assert((*files.value)->readBlock(0, 1, 4, index.entries[0].envelopeBytes).error == CustodyFileError::allocationFailed);
            assert((*files.value)->readIndex(0).error == CustodyFileError::allocationFailed);
            assert((*files.value)->writeBlock(0, 2, 4, *block.value).error == CustodyFileError::allocationFailed);
            const auto publishResult = (*files.value)->publishIndex(0, *cipher.value);
            assert(publishResult.state == CustodyPublishState::notPublished && publishResult.error == CustodyFileError::allocationFailed);
            const auto snapshot = (*files.value)->readValidatedSnapshot();
            assert(!snapshot.ok() && snapshot.error == CustodyFileError::allocationFailed);
            assert(reads == 0 && writes == 0 && CustodyOwnedMemory::usedBytes() == CustodyOwnedMemory::limit);
        } // Releasing pressure must not allocate an empty replacement proxy.
        assert((*files.value)->publishIndex(0, *cipher.value).error == CustodyFileError::writerFailed);
        assert((*files.value)->readValidatedSnapshot().error == CustodyFileError::writerFailed);
    }
    for (const auto& role : {std::pair{CustodyRole::queue, L"queue"}, {CustodyRole::bootstrap, L"bootstrap"},
         {CustodyRole::packageState, L"package-state"}, {CustodyRole::migrationIntent, L"migration-intent"},
         {CustodyRole::manifest, L"manifest"}, {CustodyRole::recovery, L"recovery"}}) {
        Fixture fixture(role.first, role.second);
        auto files = fixture.open(CustodyFileAccess::createNew); assert(files.ok());
        auto index = snapshotData(fixture, **files.value);
        publish(fixture, **files.value, 0, index);
        const auto singleton = (*files.value)->readValidatedSnapshot();
        assert(!singleton.ok() && singleton.error == CustodyFileError::recoveryRequired);
        assert((*files.value)->publishIndex(1, *ProtectedCustodyCodec::sealIndex(fixture.context, 1, index).value).error == CustodyFileError::writerFailed);
        assert(!std::filesystem::exists(fixture.object() / L"index.1")); // No automatic completion of interrupted birth.
        files.value->reset(); files = fixture.open(CustodyFileAccess::writeExisting); assert(files.ok());
        publish(fixture, **files.value, 1, index);
        const auto pair = (*files.value)->readValidatedSnapshot();
        assert(pair.ok() && pair.value->state == CustodySnapshotState::verified && pair.value->index.generation == 1);
        const auto both = (*files.value)->readValidatedMetadataPair();
        assert(both.ok() && both.value->selectedSlot == 0 && both.value->indices[0].generation == 1 && both.value->indices[1].generation == 1);
        index.generation = 2; index.entries[0].version = 2; // Existing, decoded index references missing DATA.
        publish(fixture, **files.value, 1, index);
        const auto missingData = (*files.value)->readValidatedSnapshot();
        assert(!missingData.ok() && missingData.nativeError == ERROR_FILE_NOT_FOUND);
        assert(std::filesystem::exists(fixture.object() / L"index.0") && std::filesystem::exists(fixture.object() / L"index.1"));
    }
    {
        Fixture fixture; auto files = fixture.open(CustodyFileAccess::createNew); assert(files.ok());
        fixture.write(fixture.object() / L"index.tmp-orphan", CustodyBytes(16, 0));
        assert((*files.value)->readValidatedSnapshot().error == CustodyFileError::recoveryRequired);
        assert(std::filesystem::exists(fixture.object() / L"index.tmp-orphan"));
    }
    {
        Fixture fixture; auto files = fixture.open(CustodyFileAccess::createNew); assert(files.ok());
        auto first = snapshotData(fixture, **files.value);
        auto other = snapshotData(fixture, **files.value, 2); other.generation = 1;
        publish(fixture, **files.value, 0, first); publish(fixture, **files.value, 1, other);
        assert((*files.value)->readValidatedSnapshot().error == CustodyFileError::conflict); // Same g1, different decoded refs.
    }
    {
        Fixture fixture; auto files = fixture.open(CustodyFileAccess::createNew); assert(files.ok());
        auto first = snapshotData(fixture, **files.value);
        auto next = snapshotData(fixture, **files.value, 2);
        publish(fixture, **files.value, 0, first); publish(fixture, **files.value, 1, next);
        assert(DeleteFileW((fixture.object() / L"block.0.1").c_str()));
        assert(!(*files.value)->readValidatedSnapshot().ok()); // A good newer slot does not authorize a broken metadata context.
    }
    for (const auto& role : {std::pair{CustodyRole::canonical, L"canonical"}, {CustodyRole::media, L"media"}}) {
        Fixture fixture(role.first, role.second); auto files = fixture.open(CustodyFileAccess::createNew); assert(files.ok());
        auto first = snapshotData(fixture, **files.value);
        publish(fixture, **files.value, 0, first);
        const auto birth = (*files.value)->readValidatedSnapshot();
        assert(birth.ok() && birth.value->state == CustodySnapshotState::verified); // Byte checkpoint, not normal-package authority.
        auto next = first; next.generation = 2; next.entries[0].version = 2;
        publish(fixture, **files.value, 1, next);
        const auto prefix = (*files.value)->readValidatedSnapshot();
        assert(prefix.ok() && prefix.value->state == CustodySnapshotState::trustedPrefix && prefix.value->index.generation == 1);
        assert(prefix.value->recoveryError == CustodyFileError::ioFailed && prefix.value->nativeError == ERROR_FILE_NOT_FOUND);
        assert((*files.value)->publishIndex(0, *ProtectedCustodyCodec::sealIndex(fixture.context, 0, first).value).error == CustodyFileError::writerFailed);
    }
    {
        Fixture fixture(CustodyRole::canonical, L"canonical"); auto files = fixture.open(CustodyFileAccess::createNew); assert(files.ok());
        const auto index = snapshotData(fixture, **files.value);
        publish(fixture, **files.value, 1, index);
        assert(!(*files.value)->readValidatedSnapshot().ok()); // Metadata g1 exception must not leak into canonical slot placement.
    }
    {
        Fixture fixture(CustodyRole::canonical, L"canonical"); auto files = fixture.open(CustodyFileAccess::createNew); assert(files.ok());
        const auto index = snapshotData(fixture, **files.value);
        publish(fixture, **files.value, 0, index); publish(fixture, **files.value, 1, index);
        assert((*files.value)->readValidatedSnapshot().error == CustodyFileError::conflict);
    }
    {
        Fixture fixture; auto files = fixture.open(CustodyFileAccess::createNew); assert(files.ok());
        auto index = snapshotData(fixture, **files.value);
        publish(fixture, **files.value, 1, index); index.generation = 3; publish(fixture, **files.value, 0, index);
        const auto selected = (*files.value)->readValidatedSnapshot();
        assert(selected.ok() && selected.value->index.generation == 3); // No invented generation-gap threshold.
    }
    for (const auto fault : {FileFault::hashCreate, FileFault::readFailed, FileFault::allocation}) {
        for (unsigned ordinal = 1; ordinal <= 4; ++ordinal) {
            inject(FileFault::none); Fixture fixture(CustodyRole::canonical, L"canonical");
            auto files = fixture.open(CustodyFileAccess::createNew); assert(files.ok());
            auto first = snapshotData(fixture, **files.value), next = snapshotData(fixture, **files.value, 2);
            publish(fixture, **files.value, 0, first); publish(fixture, **files.value, 1, next);
            inject(fault, ordinal);
            const auto result = (*files.value)->readValidatedSnapshot();
            const auto expected = fault == FileFault::hashCreate ? CustodyFileError::hashFailed
                : fault == FileFault::readFailed ? CustodyFileError::ioFailed : CustodyFileError::allocationFailed;
            assert(!result.ok() && result.error == expected);
            assert(fault != FileFault::readFailed || result.nativeError == ERROR_READ_FAULT);
            inject(FileFault::none);
            assert((*files.value)->readValidatedSnapshot().error == CustodyFileError::writerFailed); // Fault is sticky, not cleared by a healthy second slot.
        }
    }
    {
        Fixture fixture(CustodyRole::canonical, L"canonical"); auto files = fixture.open(CustodyFileAccess::createNew); assert(files.ok());
        auto index = snapshotData(fixture, **files.value); publish(fixture, **files.value, 0, index);
        // Intentionally store a ciphertext with the wrong slot entropy, keeping valid ACL/outer framing.
        auto wrongSlot = ProtectedCustodyCodec::sealIndex(fixture.context, 0, index); assert(wrongSlot.ok());
        fixture.write(fixture.object() / L"index.1", *wrongSlot.value);
        const auto result = (*files.value)->readValidatedSnapshot();
        assert(!result.ok() && result.error == CustodyFileError::protectionFailed && result.nativeError != 0);
    }
    {
        Fixture fixture(CustodyRole::playback, L"playback"); auto files = fixture.open(CustodyFileAccess::createNew); assert(files.ok());
        assert((*files.value)->readValidatedMetadataPair().error == CustodyFileError::invalidInput);
        auto index = snapshotData(fixture, **files.value); publish(fixture, **files.value, 0, index);
        assert((*files.value)->readValidatedSnapshot().ok()); // Playback is not a metadata birth pair.
        index.generation = 2; index.entries[0].version = 2; publish(fixture, **files.value, 1, index);
        assert(!(*files.value)->readValidatedSnapshot().ok()); // No canonical/media fallback permission for playback.
    }
    {
        Fixture fixture(CustodyRole::canonical, L"canonical"); auto files = fixture.open(CustodyFileAccess::createNew); assert(files.ok());
        auto index = snapshotData(fixture, **files.value); publish(fixture, **files.value, 0, index);
        index.generation = 2;
        auto cipher = ProtectedCustodyCodec::sealIndex(fixture.context, 1, index); assert(cipher.ok());
        (*cipher.value)[0] ^= 1; fixture.write(fixture.object() / L"index.1", *cipher.value);
        const auto result = (*files.value)->readValidatedSnapshot();
        assert(result.ok() && result.value->state == CustodySnapshotState::trustedPrefix);
        assert(result.value->index.generation == 1 && result.value->recoveryError == CustodyFileError::invalidContent);
    }
    {
        Fixture fixture(CustodyRole::canonical, L"canonical"); auto files = fixture.open(CustodyFileAccess::createNew); assert(files.ok());
        const CustodyBytes full(ProtectedCustodyCodec::blockBytes, 42), tail{1, 2, 3, 4};
        auto first = ProtectedCustodyCodec::sealBlock(fixture.context, 0, 1, full), last = ProtectedCustodyCodec::sealBlock(fixture.context, 1, 1, tail);
        assert(first.ok() && last.ok());
        const auto a = (*files.value)->writeBlock(0, 1, static_cast<std::uint32_t>(full.size()), *first.value);
        const auto b = (*files.value)->writeBlock(1, 1, 4, *last.value); assert(a.ok() && b.ok());
        CustodyIndex index{1, ProtectedCustodyCodec::blockBytes + 4ULL, {{1, *a.value, 0}, {1, *b.value, 0}}};
        publish(fixture, **files.value, 0, index);
        assert((*files.value)->readValidatedSnapshot().ok());
        index.generation = 2; index.logicalLength = std::uint64_t{ProtectedCustodyCodec::blockBytes} * 2;
        publish(fixture, **files.value, 1, index); // The old short tail is NOT a full block after extension.
        const auto result = (*files.value)->readValidatedSnapshot();
        assert(result.ok() && result.value->state == CustodySnapshotState::trustedPrefix && result.value->index.generation == 1);
        assert(result.value->recoveryError == CustodyFileError::invalidContent);
    }
    inject(FileFault::none);
}
struct WorkingDirectory {
    wchar_t previous[32768]{};
    explicit WorkingDirectory(const std::filesystem::path& path) {
        assert(GetCurrentDirectoryW(32768, previous)); assert(SetCurrentDirectoryW(path.c_str()));
    }
    ~WorkingDirectory() { assert(SetCurrentDirectoryW(previous)); }
};
void junction(const std::filesystem::path& link, const std::filesystem::path& target, SECURITY_ATTRIBUTES& security) {
    assert(CreateDirectoryW(link.c_str(), &security));
    const auto file = CreateFileW(link.c_str(), GENERIC_WRITE, 0, nullptr, OPEN_EXISTING,
        FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, nullptr); assert(file != INVALID_HANDLE_VALUE);
    struct Reparse {
        DWORD tag; WORD length, reserved;
        WORD substituteOffset, substituteLength, printOffset, printLength;
        wchar_t names[1024];
    } record{};
    record.tag = IO_REPARSE_TAG_MOUNT_POINT;
    const auto substitute = std::wstring(L"\\??\\") + target.wstring(), print = target.wstring();
    const auto characters = substitute.size() + 1 + print.size() + 1; assert(characters <= 1024);
    record.substituteLength = static_cast<WORD>(substitute.size() * 2);
    record.printOffset = record.substituteLength + 2; record.printLength = static_cast<WORD>(print.size() * 2);
    record.length = static_cast<WORD>(8 + characters * 2);
    std::copy(substitute.begin(), substitute.end(), record.names);
    std::copy(print.begin(), print.end(), record.names + substitute.size() + 1);
    DWORD returned = 0;
    assert(DeviceIoControl(file, FSCTL_SET_REPARSE_POINT, &record, 8 + record.length, nullptr, 0, &returned, nullptr));
    CloseHandle(file);
}
#endif
}

int main(int argc, char** argv) {
#ifdef _MSC_VER
    // Isolated negative runs must report termination, not hang on a CRT dialog.
    _set_error_mode(_OUT_TO_STDERR);
    _set_abort_behavior(0, _WRITE_ABORT_MSG | _CALL_REPORTFAULT);
#ifdef _DEBUG
    _CrtSetReportMode(_CRT_ASSERT, _CRTDBG_MODE_FILE);
    _CrtSetReportFile(_CRT_ASSERT, _CRTDBG_FILE_STDERR);
#endif
#endif
    if (argc == 2 && std::string(argv[1]) == "--storage-pressure-query") {
#ifdef _WIN32
        storagePressureQuery();
        std::fputs("storage-pressure-query PASS native held-queue boundaries/errors/no-effects\n", stderr);
#else
        std::fputs("storage-pressure-query SKIP unsupportedPlatform; native cases not executed\n", stderr);
#endif
        return 0;
    }
    if (argc == 2 && std::string(argv[1]) == "--cold-cache-close") {
#ifdef _WIN32
        coldCacheClose();
#else
        std::fputs("cold-cache-close SKIP unsupportedPlatform\n", stderr);
#endif
        return 0;
    }
    if (argc == 2 && std::string(argv[1]) == "--writer-open-budget") {
#ifdef _WIN32
        writerOpenBudget();
#else
        std::fputs("writer-open-budget SKIP unsupportedPlatform\n", stderr);
#endif
        return 0;
    }
    if (argc == 2 && std::string(argv[1]) == "--metadata-move-budget") {
#ifdef _WIN32
        metadataMoveBudget();
#else
        std::fputs("metadata-move-budget SKIP unsupportedPlatform\n", stderr);
#endif
        return 0;
    }
    if (argc == 2 && (std::string(argv[1]) == "--writer-throughput-probe"
        || std::string(argv[1]) == "--writer-throughput-probe-64mib")) {
#ifdef _WIN32
        return writerThroughputProbe(std::string(argv[1]) == "--writer-throughput-probe-64mib");
#else
        std::printf("writer-throughput failure_count error=unsupportedPlatform count=1\n");
        return 1;
#endif
    }
#ifndef _WIN32
    (void)argc; (void)argv;
    const CustodyContext context{{}, {}, CustodyRole::queue};
    const auto result = ProtectedCustodyFiles::open("/tmp/not-a-custody-root", "", context, CustodyFileAccess::createNew);
    assert(!result.ok() && result.error == CustodyFileError::unsupportedPlatform);
    const CustodyContext package{{}, {}, CustodyRole::packageState};
    const CustodyContext bootstrap{{}, {}, CustodyRole::bootstrap};
    assert(ProtectedCustodyBootstrapPair::read("/tmp/not-a-custody-root", bootstrap, CustodyId{},
        std::make_shared<std::atomic<bool>>(false)).error == CustodyFileError::unsupportedPlatform);
    assert(ProtectedCustodyBootstrapPair::read("/tmp/not-a-custody-root",
        std::make_shared<std::atomic<bool>>(false)).error == CustodyFileError::unsupportedPlatform);
    assert(ProtectedCustodyPackagePair::read("/tmp/not-a-custody-root", "package-a", package,
        std::make_shared<std::atomic<bool>>(false)).error == CustodyFileError::unsupportedPlatform);
    const CustodyContext intent{{}, {}, CustodyRole::migrationIntent};
    const auto cancellation = std::make_shared<std::atomic<bool>>(false);
    assert(ProtectedCustodyMigrationPair::read("/tmp/not-a-custody-root", intent, CustodyId{},
        CustodyMigrationSubject::queue, "", cancellation).error == CustodyFileError::unsupportedPlatform);
    assert(ProtectedCustodyMigrationPair::read("/tmp/not-a-custody-root", intent, CustodyId{},
        CustodyMigrationSubject::package, "package-a", cancellation).error == CustodyFileError::unsupportedPlatform);
    assert(ProtectedCustodyMigrationPair::read("/tmp/not-a-custody-root", intent, CustodyId{},
        CustodyMigrationSubject::queue, "", {}).error == CustodyFileError::invalidInput);
    assert(ProtectedCustodyMigrationPair::read(std::shared_ptr<const ProtectedCustodyBootstrapPair>{}, cancellation).error == CustodyFileError::invalidInput);
    assert(ProtectedCustodyMigrationPair::read(std::shared_ptr<const ProtectedCustodyBootstrapPair>{}, {}).error == CustodyFileError::invalidInput);
#else
    if (argc == 2 && std::string(argv[1]) == "--recording-semantics") {
        // Check cold and populated cache closure before the repeated semantic runs.
        // Both runs must then return exactly to baseline; no leak allowance.
        coldCacheClose();
        protectedRecordingSemantics();
        protectedRecordingSemantics();
        return 0;
    }
    if (argc == 2 && std::string(argv[1]) == "--readonly-files-admission") { readOnlyFilesAdmission(); return 0; }
    if (argc == 2 && std::string(argv[1]) == "--readonly-owner-cancellation") { readOnlyOwnerCancellation(); return 0; }
    if (argc == 2 && std::string(argv[1]) == "--logical-queue") { protectedQueueCandidate(); return 0; }
    if (argc == 2 && std::string(argv[1]) == "--short-degraded") {
#ifdef _WIN32
        protectedPlayback(true);
        std::puts("SHORT_DEGRADED_PLAYBACK_PASS");
#else
        return 77;
#endif
        return 0;
    }
    // Explicit manual RED control, not a production option or a default CTest.
    attributeOnlyLocks = argc == 2 && std::string(argv[1]) == "--attribute-only-negative-control";
    if (!attributeOnlyLocks) {
        storagePressureQuery(); readOnlyFilesAdmission(); readOnlyOwnerCancellation();
        protectedQueueCandidate(); protectedQueueInput(); protectedBootstrapDiscovery(); protectedBootstrapPairs();
        coldCacheClose(); writerOpenBudget(); metadataMoveBudget(); protectedReader();
        protectedMetadata(); protectedMediaWriter(); protectedPackagePairs(); sealedFlatMembers();
        livePackageGroup(); sealedPackageGroup(); protectedPlayback(); protectedRecordingSemantics();
    }
    Fixture fixture;
    const auto outside = fixture.root / L"different-process-cwd";
    assert(CreateDirectoryW(outside.c_str(), &fixture.security));
    WorkingDirectory cwd(outside);
    assert(!ProtectedCustodyFiles::open(fixture.root, "../external", fixture.context, CustodyFileAccess::createNew).ok());
    assert(!ProtectedCustodyFiles::open(fixture.root.wstring() + L":stream", "", fixture.context, CustodyFileAccess::createNew).ok());
    assert(!ProtectedCustodyFiles::open(L"\\\\server\\share", "", fixture.context, CustodyFileAccess::createNew).ok());
    assert(!ProtectedCustodyFiles::open(fixture.root / L".." / fixture.root.filename(), "", fixture.context, CustodyFileAccess::createNew).ok());
    auto wrong = fixture.context; wrong.storeId[0] ^= 1;
    assert(!ProtectedCustodyFiles::open(fixture.root, "", wrong, CustodyFileAccess::createNew).ok());
    assert(!std::filesystem::exists(fixture.object()));
    auto opened = fixture.open(CustodyFileAccess::createNew);
    if (!opened.ok()) std::fprintf(stderr, "open error=%u native=%u\n", static_cast<unsigned>(opened.error), opened.nativeError);
    assert(opened.ok());
    auto files = std::move(*opened.value);
    for (const auto access : {static_cast<DWORD>(DELETE), static_cast<DWORD>(GENERIC_WRITE)}) {
        const auto attempt = CreateFileW(fixture.root.c_str(), access, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
            nullptr, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, nullptr);
        assert(attempt == INVALID_HANDLE_VALUE && GetLastError() == ERROR_SHARING_VIOLATION);
    }
    assert(!fixture.open(CustodyFileAccess::writeExisting).ok()); // Single writer lease.
    assert(!fixture.open(CustodyFileAccess::createNew).ok()); // Never reset an existing directory.
    wrong = fixture.context; wrong.objectId[0] ^= 1;
    assert(!ProtectedCustodyFiles::open(fixture.root, "", wrong, CustodyFileAccess::readExisting).ok());
    const CustodyBytes payload{1, 2, 3, 4};
    auto envelope = ProtectedCustodyCodec::sealBlock(fixture.context, 0, 1, payload); assert(envelope.ok());
    auto written = files->writeBlock(0, 1, 4, *envelope.value); assert(written.ok() && *written.value == envelope.value->size());
    auto read = files->readBlock(0, 1, 4, *written.value); assert(read.ok() && *read.value == *envelope.value);
    assert(!files->readBlock(0, 1, 4, *written.value + 1).ok());
    assert(!files->readBlock(0, 2, 4, *written.value).ok()); // Missing DATA is an error, not ZERO.
    const auto renamedRoot = fixture.root.wstring() + L"-renamed";
    assert(!MoveFileExW(fixture.root.c_str(), renamedRoot.c_str(), 0));
    auto reader = fixture.open(CustodyFileAccess::readExisting); assert(reader.ok());
    assert(!(*reader.value)->writeBlock(0, 2, 4, *envelope.value).ok());
    CustodyIndex index{1, 4, {{1, *written.value, 0}}};
    auto first = ProtectedCustodyCodec::sealIndex(fixture.context, 0, index); assert(first.ok());
    const auto firstPublish = files->publishIndex(0, *first.value);
    if (firstPublish.state != CustodyPublishState::published) std::fprintf(stderr, "publish state=%u error=%u native=%u\n",
        static_cast<unsigned>(firstPublish.state), static_cast<unsigned>(firstPublish.error), firstPublish.nativeError);
    assert(firstPublish.state == CustodyPublishState::published);
    assert(!std::filesystem::exists(outside / L"index.0")); // Simple rename is source-relative, NOT process-CWD-relative.
    auto second = ProtectedCustodyCodec::sealIndex(fixture.context, 1, index); assert(second.ok());
    assert(files->publishIndex(1, *second.value).state == CustodyPublishState::published);
    auto recovered = files->readIndex(1); assert(recovered.ok());
    auto decoded = ProtectedCustodyCodec::openIndex(fixture.context, 1, *recovered.value);
    assert(decoded.ok() && decoded.value->generation == 1 && decoded.value->logicalLength == 4);
    index.generation = 2;
    auto next = ProtectedCustodyCodec::sealIndex(fixture.context, 1, index); assert(next.ok());
    assert(files->publishIndex(1, *next.value).state == CustodyPublishState::published);
    assert(!files->readIndex(2).ok());
    // Before-write semantic corruption: no physical block created.
    auto broken = *envelope.value; broken[0] ^= 1;
    assert(!files->writeBlock(0, 2, 4, broken).ok());
    assert(!std::filesystem::exists(fixture.object() / L"block.0.2"));
    // A collision poisons this writer, never overwrites orphan/ciphertext.
    const auto collision = files->writeBlock(0, 1, 4, *envelope.value);
    assert(!collision.ok() && collision.error == CustodyFileError::conflict);
    assert(files->publishIndex(1, *next.value).error == CustodyFileError::writerFailed);
    assert(std::filesystem::file_size(fixture.object() / L"block.0.1") == *written.value);
    files.reset(); reader.value->reset();
    auto reopened = fixture.open(CustodyFileAccess::writeExisting); assert(reopened.ok());
    assert((*reopened.value)->readIndex(0).ok() && (*reopened.value)->readIndex(1).ok());
    reopened.value->reset();
    // Unknown files survive opening; this layer never performs GC or inventory repair.
    fixture.write(fixture.object() / L"unknown", CustodyBytes{42});
    auto unknown = fixture.open(CustodyFileAccess::readExisting); assert(unknown.ok()); unknown.value->reset();
    assert(std::filesystem::exists(fixture.object() / L"unknown"));
    // A hard-linked content object is rejected, even if its bytes/ACL would pass.
    assert(CreateHardLinkW((fixture.object() / L"alias").c_str(), (fixture.object() / L"block.0.1").c_str(), nullptr));
    auto links = fixture.open(CustodyFileAccess::readExisting); assert(links.ok());
    assert(!(*links.value)->readBlock(0, 1, 4, *written.value).ok()); links.value->reset();
    assert(DeleteFileW((fixture.object() / L"alias").c_str()));
    // Truncated identity is blocked, not regenerated.
    assert(DeleteFileW((fixture.object() / L"id.bin").c_str())); fixture.write(fixture.object() / L"id.bin", CustodyBytes{9});
    const auto badId = fixture.open(CustodyFileAccess::readExisting);
    assert(!badId.ok() && badId.error == CustodyFileError::identityMismatch);
    assert(std::filesystem::file_size(fixture.object() / L"id.bin") == 1);

    {
        Fixture outsideObject, redirected;
        auto target = outsideObject.open(CustodyFileAccess::createNew); assert(target.ok()); target.value->reset();
        junction(redirected.object(), outsideObject.object(), redirected.security);
        const auto rejected = redirected.open(CustodyFileAccess::readExisting);
        assert(!rejected.ok() && rejected.error == CustodyFileError::unsafePath);
        assert(RemoveDirectoryW(redirected.object().c_str())); // Remove the link, never its target.
        assert(std::filesystem::file_size(outsideObject.object() / L"id.bin") == 16);
    }
    {
        Fixture bounds; bounds.context.role = CustodyRole::canonical;
        assert(CreateDirectoryW((bounds.root / L"package-a").c_str(), &bounds.security));
        auto object = ProtectedCustodyFiles::open(bounds.root, "package-a", bounds.context, CustodyFileAccess::createNew); assert(object.ok());
        const CustodyBytes full(ProtectedCustodyCodec::blockBytes, 42);
        auto cipher = ProtectedCustodyCodec::sealBlock(bounds.context, 0, 1, full); assert(cipher.ok());
        auto writtenFull = (*object.value)->writeBlock(0, 1, static_cast<std::uint32_t>(full.size()), *cipher.value); assert(writtenFull.ok());
        assert((*object.value)->readBlock(0, 1, static_cast<std::uint32_t>(full.size()), *writtenFull.value).ok());
        // Explicit ZERO extension, not a missing DATA fallback. Exercise the
        // largest physical index and bounded multi-chunk file write/read.
        CustodyIndex maximum{1, std::uint64_t{64} << 30, {}}; maximum.entries.assign(262144, {0, 0, 1});
        auto indexCipher = ProtectedCustodyCodec::sealIndex(bounds.context, 0, maximum); assert(indexCipher.ok());
        assert((*object.value)->publishIndex(0, *indexCipher.value).state == CustodyPublishState::published);
        auto readMaximum = (*object.value)->readIndex(0); assert(readMaximum.ok() && *readMaximum.value == *indexCipher.value);
        const auto verifiedMaximum = (*object.value)->readValidatedSnapshot();
        assert(verifiedMaximum.ok() && verifiedMaximum.value->index.logicalLength == maximum.logicalLength);
        assert(verifiedMaximum.value->index.entries.size() == 262144); // No DATA reads/allocation for explicit ZERO extent.
        object.value->reset();
        const auto file = CreateFileW((bounds.root / L"package-a" / L".custody-v1" / L"canonical" / L"index.0").c_str(),
            GENERIC_WRITE, 0, nullptr, OPEN_EXISTING, 0, nullptr); assert(file != INVALID_HANDLE_VALUE);
        LARGE_INTEGER oversized{}; oversized.QuadPart = static_cast<LONGLONG>(ProtectedCustodyCodec::indexEnvelopeLimit(CustodyRole::canonical) + 1);
        assert(SetFilePointerEx(file, oversized, nullptr, FILE_BEGIN) && SetEndOfFile(file)); CloseHandle(file);
        object = ProtectedCustodyFiles::open(bounds.root, "package-a", bounds.context, CustodyFileAccess::readExisting); assert(object.ok());
        reads = 0;
        assert((*object.value)->readIndex(0).error == CustodyFileError::invalidContent && reads == 0); // Size before read/allocation.
        object.value->reset();
    }
    {
        Fixture role; role.context.role = CustodyRole::manifest;
        assert(CreateDirectoryW((role.root / L"package-a").c_str(), &role.security));
        auto object = ProtectedCustodyFiles::open(role.root, "package-a", role.context, CustodyFileAccess::createNew); assert(object.ok());
        reads = 0;
        const auto rejected = (*object.value)->readBlock(0, 1, 65537, 65537 + 4096);
        assert(rejected.error == CustodyFileError::invalidInput && reads == 0); // Role cap before disk/read allocation too.
        object.value->reset();
    }
    {
        Fixture acl;
        auto object = acl.open(CustodyFileAccess::createNew); assert(object.ok()); object.value->reset();
        // An inherited ACL, even for this user, is not the required protected ACL.
        BOOL present = FALSE, defaulted = FALSE; PACL dacl = nullptr;
        assert(GetSecurityDescriptorDacl(acl.descriptor, &present, &dacl, &defaulted) && present && dacl);
        assert(SetNamedSecurityInfoW((acl.object() / L"id.bin").wstring().data(), SE_FILE_OBJECT,
            DACL_SECURITY_INFORMATION | UNPROTECTED_DACL_SECURITY_INFORMATION, nullptr, nullptr, dacl, nullptr) == ERROR_SUCCESS);
        assert(!acl.open(CustodyFileAccess::readExisting).ok());
    }

    for (const auto fault : {FileFault::shortWrite, FileFault::zeroWrite, FileFault::write, FileFault::flush}) {
        inject(FileFault::none); Fixture boundary;
        auto object = boundary.open(CustodyFileAccess::createNew); assert(object.ok());
        auto cipher = ProtectedCustodyCodec::sealBlock(boundary.context, 0, 1, payload); assert(cipher.ok());
        inject(fault);
        auto result = (*object.value)->writeBlock(0, 1, 4, *cipher.value);
        if (fault == FileFault::shortWrite) assert(result.ok() && writes > 1 && flushes == 1);
        else {
            assert(!result.ok());
            assert((*object.value)->writeBlock(0, 2, 4, *cipher.value).error == CustodyFileError::writerFailed);
            assert(std::filesystem::exists(boundary.object() / L"block.0.1")); // Retain the uncertain immutable artifact.
        }
        object.value->reset(); inject(FileFault::none);
    }
    for (const auto fault : {FileFault::flush, FileFault::rename, FileFault::renameCompletion, FileFault::read}) {
        for (unsigned ordinal = 1; ordinal <= (fault == FileFault::flush ? 2U : 1U); ++ordinal) {
            inject(FileFault::none); Fixture boundary;
            auto object = boundary.open(CustodyFileAccess::createNew); assert(object.ok());
            const auto cipher = ProtectedCustodyCodec::sealIndex(boundary.context, 0, CustodyIndex{1, 0, {}}); assert(cipher.ok());
            inject(fault, ordinal);
            const auto result = (*object.value)->publishIndex(0, *cipher.value);
            const bool prePublish = fault == FileFault::flush && ordinal == 1;
            assert(result.state == (prePublish ? CustodyPublishState::notPublished : CustodyPublishState::ambiguous));
            assert((*object.value)->publishIndex(0, *cipher.value).error == CustodyFileError::writerFailed);
            assert(std::filesystem::exists(boundary.object() / L"index.0") == (!prePublish && fault != FileFault::rename));
            bool retained = false;
            for (const auto& entry : std::filesystem::directory_iterator(boundary.object()))
                if (entry.path().filename().wstring().find(L"index.") == 0) retained = true;
            assert(retained); // Ciphertext temp or published slot is never hidden cleanup.
            object.value->reset(); inject(FileFault::none);
        }
    }
    inject(FileFault::none);
    snapshotChecks();
#endif
}
