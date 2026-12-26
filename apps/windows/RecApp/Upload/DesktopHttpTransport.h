#pragma once

#include "DesktopApiClient.h"
#include "DesktopUploadQueueService.h"
#include "../Storage/ProtectedCustodyCodec.h"
#ifdef _WIN32
#include "../Recording/LocalRecordingPackage.h"
#endif

#include <cstddef>
#include <array>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <functional>
#include <map>
#include <optional>
#include <memory>
#include <string>
#include <string_view>
#include <vector>

namespace graf::windows {

enum class DesktopTransportStatus {
    uploaded,
    authRequired,
    retryableFailure,
    serverRejected,
    invalidPackage,
    unsupportedPlatform,
};

template<class String> struct BasicDesktopTransportResult {
    using StringType = String;
    DesktopTransportStatus status = DesktopTransportStatus::retryableFailure;
    std::optional<BasicUploadServerTruth<String>> serverTruth;
    String safeReason = {};
    // Server-owned retry classification from custody or an allowlisted HTTP 400
    // source rejection. Empty keeps the ordinary retry path.
    String retryClass = {};
    // Server-requested pause, in seconds, from a Retry-After header on a 429.
    // Zero means the server asked for nothing and the ordinary schedule applies.
    // A pause is not a failed attempt: the server is asking the client to wait,
    // not reporting that the work cannot be done.
    std::uint32_t retryAfterSeconds = 0;
    // Server-owned session deadline, in seconds since the epoch, from
    // `X-GRAF-Auth-Expires-At` on an answered authenticated request. The server
    // renewed its session while answering, and the cabinet's own cookie has to
    // learn that deadline or the cabinet signs out while the app's calls still
    // work. Empty means the server named no deadline.
    std::optional<std::int64_t> authExpiresAt = std::nullopt;
};
using DesktopTransportResult = BasicDesktopTransportResult<std::string>;
using ProtectedDesktopTransportResult = BasicDesktopTransportResult<CustodyString>;

template<class String> struct BasicDesktopRemoteUploadState {
    String meetingId;
    String sessionId;
    String sessionStatus;
    BasicUploadServerTruth<String> truth;
    bool blockedByConflict = false;
    bool needsNewUploadSession = false;
    // custody.retry_class, normalized. The server decides whether another
    // automatic attempt can succeed; retrying against its own classification
    // only burns the budget and hides the real reason from the owner.
    String retryClass;
};
using DesktopRemoteUploadState = BasicDesktopRemoteUploadState<std::string>;

template<class String> struct BasicDesktopHttpConfig {
    String baseOrigin = "https://rec.2brain.pro";
    String workspaceId;
    String deviceId;
    String clientVersion = "windows-feature-200";
    std::size_t partSizeBytes = 4 * 1024 * 1024;
    // Copied on the UI thread before dispatch; never persisted. No UI callbacks.
    String sessionToken = {};
    // Account the shell already confirmed with GET /api/v1/auth/me for exactly
    // this session token. Present means the transport does not ask the server
    // again for every attempt; the owner check still runs against it. A token
    // change clears the snapshot before any upload can start.
    std::optional<BasicDesktopAccountIdentity<String>> confirmedIdentity = {};
    // Actor a scoped mutation is requested for. The server compares these two
    // headers with the confirmed session before it changes anything, so an
    // invalid scope means no request is made at all.
    std::optional<BasicDeletionScope<String>> scopedAccount = {};
    std::shared_ptr<const std::atomic_bool> cancellation = {};
};
using ProtectedDesktopHttpConfig = BasicDesktopHttpConfig<CustodyString>;

// One deletion-protocol call. Kept apart from the upload result: a server that
// answered "no" is not a transport failure, and an unavailable server must not
// be read as permission to delete anything.
template<class String> struct BasicDesktopDeletionResponse {
    std::uint32_t status = 0;
    String body;
    bool transportFailed = false;
    std::uint32_t retryAfterSeconds = 0;
    // Server-owned session deadline from `X-GRAF-Auth-Expires-At`, when the
    // server renewed the session while answering this call.
    std::optional<std::int64_t> authExpiresAt;
    // Set only when the call was never sent: the scope or the target did not
    // describe something this client may name.
    String safeReason;
    std::uint32_t nativeError = 0;
    [[nodiscard]] bool answered() const noexcept { return safeReason.empty() && !transportFailed && status != 0; }
    [[nodiscard]] bool accepted() const noexcept { return answered() && (status == 200 || status == 202); }
};
using DesktopDeletionResponse = BasicDesktopDeletionResponse<std::string>;
using ProtectedDeletionResponse = BasicDesktopDeletionResponse<CustodyString>;

enum class CalendarJoinResolutionState {
    resolved, authRequired, eventUnavailable, dependencyUnavailable, invalidTarget, cancelled,
};

// Data, not permission to launch. The consumer must still check current context
// and URL policy; neither this result nor 401 changes auth/UI state here.
struct CalendarJoinResolution {
    CalendarJoinResolutionState state = CalendarJoinResolutionState::dependencyUnavailable;
    std::optional<CalendarJoinTarget> target = {};
    std::optional<std::int64_t> authExpiresAt = {};
};

enum class CalendarMatchReceiptState { unproved, recordingNotFound, proved };
struct CalendarMatchReceipt {
    CalendarMatchReceipt() = default;
    CalendarMatchReceipt(CalendarMatchReceiptState status, std::optional<CustodyString> meeting)
        : state(status), meetingId(std::move(meeting)) {}
    CalendarMatchReceiptState state = CalendarMatchReceiptState::unproved;
    std::optional<CustodyString> meetingId; // Raw response evidence; never queue authority by itself.
    // Borrowed from this receipt. Empty for legacy or unscoped evidence.
    [[nodiscard]] std::string_view provedServerMediaRevisionId() const noexcept {
        return state == CalendarMatchReceiptState::proved && proof_ && meetingId &&
            *meetingId == proof_->meetingId && proof_->serverMediaRevisionId
            ? std::string_view(*proof_->serverMediaRevisionId) : std::string_view{};
    }
private:
    // Only the scoped GET issues this proof, with the exact verified UUID.
    struct Proof {
        CustodyString origin, userId, workspaceId, deviceId, recordingId, revisionId, attemptId, meetingId;
        CalendarMatchIntent intent;
        std::array<std::uint8_t, 32> sessionDigest;
        std::optional<CustodyString> serverMediaRevisionId;
    };
    std::optional<Proof> proof_;
    friend class DesktopHttpTransport;
    friend class NativeCapture;
};

// Views borrow the already-owned attempt snapshot for this synchronous call.
struct CalendarMatchReceiptQuery {
    std::string_view origin, userId, workspaceId, deviceId, recordingId, revisionId, attemptId;
    CalendarMatchIntent intent;
    std::string_view knownMeetingId = {};
};

struct CalendarMatchReplay;

struct LocalCacheProofQuery {
    std::string_view origin, userId, workspaceId, deviceId, recordingId, revisionId, meetingId;
};

// Response-scoped server evidence only. No package/queue/effect authority and
// no serialization; the worker still owes current local integrity/lifecycle gates.
class LocalCacheServerProof final {
public:
    LocalCacheServerProof() = default;
    [[nodiscard]] std::string_view serverMediaRevisionId() const noexcept {
        return evidence_ ? std::string_view(evidence_->serverRevision) : std::string_view{};
    }
    [[nodiscard]] std::string_view finalizedUploadSessionId() const noexcept {
        return evidence_ ? std::string_view(evidence_->finalizedSession) : std::string_view{};
    }
private:
    friend class DesktopHttpTransport;
    struct Evidence {
        std::array<CustodyString, 7> scope;
        CustodyString serverRevision, finalizedSession;
        std::array<std::uint8_t, 32> sessionDigest;
        std::shared_ptr<const std::atomic<bool>> cancellation;
        std::uint64_t fetchedAtMs;
        std::chrono::steady_clock::time_point fetchedAt;
        // UTC seconds and nanoseconds; do not round freshness/retention bounds.
        std::array<std::array<std::uint64_t, 2>, 3> times;
    };
    std::optional<Evidence> evidence_;
};

class DesktopHttpTransport final {
public:
    explicit DesktopHttpTransport(DesktopHttpConfig config = {});

    [[nodiscard]] DesktopTransportResult upload(const UploadCustodyItem& item) const;
    template<class String> struct BasicUploadRequest {
        String method;
        String path;
        String body;
        bool jsonBody = true;
        String idempotencyKey = {};
        std::optional<std::uint64_t> byteOffset = std::nullopt;
        String contentSha256 = {};
        std::shared_ptr<const CustodyBytes> protectedBody = {};
        [[nodiscard]] std::optional<std::string_view> bodyView() const noexcept {
            if (!protectedBody) return std::string_view(body);
            if (!body.empty()) return std::nullopt;
            if (protectedBody->empty()) return std::string_view{};
            return std::string_view(reinterpret_cast<const char*>(protectedBody->data()), protectedBody->size());
        }
    };
    using UploadRequest = BasicUploadRequest<std::string>;
    using ProtectedUploadRequest = BasicUploadRequest<CustodyString>;
    template<class String> struct BasicUploadResponse {
        using StringType = String;
        std::uint32_t status = 0;
        String body;
        bool transportFailed = false;
        String retryAfter = {};
        String authExpiresAt = {};
        std::uint32_t nativeError = 0;
        String cacheControl = {};
    };
    using UploadResponse = BasicUploadResponse<std::string>;
    using ProtectedUploadResponse = BasicUploadResponse<CustodyString>;
    // Response evidence only; the caller still owns request scope and retry decisions.
    [[nodiscard]] static CalendarMatchReceipt decodeCalendarMatchReceipt(
        const ProtectedUploadResponse& response, std::string_view recordingId, std::string_view revisionId,
        std::string_view attemptId, CalendarMatchIntent intent, std::string_view knownMeetingId = {},
        const std::atomic<bool>* cancellation = nullptr);
    using ProtectedCalendarReceiptGet = std::function<ProtectedUploadResponse(
        const ProtectedDesktopHttpConfig&, const ProtectedUploadRequest&, std::chrono::steady_clock::time_point)>;
    // Same authenticated bounded GET transport, independent of upload/loadTracks.
    [[nodiscard]] static LocalCacheServerProof localCacheProof(
        const ProtectedDesktopHttpConfig&, const LocalCacheProofQuery&, std::chrono::steady_clock::time_point,
        const ProtectedCalendarReceiptGet& get = {}, const std::function<std::uint64_t()>& utcNowMs = {});
    // Server half of eligibility only; potentially_eligible is never delete permission.
    [[nodiscard]] static std::string_view localCacheProofEligibility(
        const ProtectedDesktopHttpConfig&, const LocalCacheProofQuery&, const LocalCacheServerProof&, std::uint64_t nowMs);
    [[nodiscard]] static CalendarMatchReceipt calendarMatchReceipt(
        const ProtectedDesktopHttpConfig&, const CalendarMatchReceiptQuery&, std::chrono::steady_clock::time_point,
        const ProtectedCalendarReceiptGet& get = {});
    // Wire proof for this exact candidate session and protected package sizes (kV5WireRoles order).
    // Expected scope comes from the independently selected current row and journal.
    // The caller still owns the queue generation, package and cancellation fences.
    [[nodiscard]] static bool verifyCalendarUploadSession(
        const ProtectedDesktopHttpConfig&, const CalendarMatchReceiptQuery& expected,
        const CalendarMatchReceipt&, std::string_view sessionId,
        const std::array<std::uint64_t, 3>& expectedTrackSizes, std::chrono::steady_clock::time_point,
        const ProtectedCalendarReceiptGet& get = {});
    // Worker-side admission only. The caller must retain its current row, journal and package fences.
    [[nodiscard]] static std::optional<CustodyString> admitCalendarUploadSession(
        const ProtectedDesktopHttpConfig&, const CalendarMatchReceiptQuery& expected,
        const CalendarMatchReceipt&, const std::array<std::uint64_t, 3>& expectedTrackSizes,
        std::chrono::steady_clock::time_point, const ProtectedCalendarReceiptGet& wire = {});
    // Requires the original journal value from the live protected queue owner.
    // A receipt confirms only the calendar decision, not media or queue authority.
    [[nodiscard]] static CalendarMatchReceipt replayCalendarMeeting(
        const ProtectedDesktopHttpConfig&, const CalendarMatchReceiptQuery&, const CalendarMatchReplay&,
        std::chrono::steady_clock::time_point, const ProtectedCalendarReceiptGet& wire = {});
    using CalendarJoinGet = std::function<UploadResponse(const DesktopHttpConfig&,
        std::string_view, std::chrono::steady_clock::time_point)>;
    // Pass the ORIGINAL operation deadline, including time spent awaiting dispatch.
    [[nodiscard]] CalendarJoinResolution calendarJoinTarget(std::string_view eventId,
        std::chrono::steady_clock::time_point deadline) const;
    [[nodiscard]] CalendarJoinResolution calendarJoinTarget(std::string_view eventId,
        std::chrono::steady_clock::time_point deadline, const CalendarJoinGet& get) const;
    // Replace only the wire in portable tests; all upload/recovery decisions
    // still run through the production sequence. The app uses WinHTTP above.
    using UploadSend = std::function<UploadResponse(const DesktopHttpConfig&, const UploadRequest&)>;
    using ProtectedUploadSend = std::function<ProtectedUploadResponse(const ProtectedDesktopHttpConfig&, const ProtectedUploadRequest&)>;
    [[nodiscard]] DesktopTransportResult upload(const UploadCustodyItem& item, const UploadSend& send) const;
#ifdef _WIN32
    // Worker-only retained semantic proof, not queue/account authority. No
    // plaintext fallback; all wire decisions are shared with the ordinary path.
    // Allocate the result/control block and truth before any network effect;
    // return that same immutable owner, never a late value copy/move. Null means
    // preparation failed before the first request (including account lookup).
    // Config and queue snapshot are charged before background dispatch; the
    // operation retains both through completion. No ordinary copies here.
    [[nodiscard]] static std::shared_ptr<const ProtectedDesktopTransportResult> uploadProtected(
        const ProtectedDesktopHttpConfig& config, const ProtectedUploadQueueValue::Item& item,
        std::shared_ptr<const LocalRecordingPackage::ProtectedInspection> proof,
        const ProtectedUploadSend& send = {});
#endif
    [[nodiscard]] std::optional<DesktopAccountIdentity> accountIdentity() const;
    struct IdentityResponse {
        std::uint32_t status = 0;
        std::string body;
        bool transportFailed = false;
    };
    template<class String> struct BasicIdentityResult {
        std::optional<BasicDesktopAccountIdentity<String>> identity;
        DesktopTransportStatus status = DesktopTransportStatus::authRequired;
    };
    using IdentityResult = BasicIdentityResult<std::string>;
    // Read-only, bounded, no-redirect WinHTTP GET; retain HTTP/transport failure
    // separately so an unavailable server does not require a new login.
    using IdentityGet = std::function<IdentityResponse(const DesktopHttpConfig&, std::string_view)>;
    [[nodiscard]] IdentityResult accountIdentity(const IdentityGet& get) const;
    // The identity that authorises an upload. A snapshot the shell confirmed for
    // this exact session token is used as it is, so a flight does not repeat the
    // question the server already answered; without one the client asks the
    // server, which is what the contract requires of the first confirmation.
    [[nodiscard]] static IdentityResult resolveAccountIdentity(
        const DesktopHttpConfig& config, const IdentityGet& get);
    [[nodiscard]] static std::optional<std::string> decodeActiveWorkspace(std::string_view json);
    [[nodiscard]] static std::optional<DesktopAccountIdentity> decodeAccountIdentity(std::string_view json);
    [[nodiscard]] static std::string_view ownerBlockReason(
        const UploadCustodyItem& item, const std::optional<DesktopAccountIdentity>& identity);
    // The production sync-state decoder is portable so recovery decisions can
    // be tested without WinHTTP or a live recording/account.
    [[nodiscard]] static std::optional<DesktopRemoteUploadState> decodeSyncState(
        std::string_view json, std::string_view localRecordingId);
    // How long the server asked the client to wait, in seconds, for a response it
    // answered with 429. macOS honours the same header and falls back to 60 s, so
    // an unreadable value never turns into "retry immediately". Any other status
    // returns zero: an unavailable endpoint keeps the client's own schedule.
    [[nodiscard]] static std::uint32_t rateLimitPauseSeconds(
        std::uint32_t status, std::string_view retryAfter);
    // Seconds since the epoch from `X-GRAF-Auth-Expires-At`, or nothing when the
    // value is not exactly a run of ASCII digits. macOS applies the same rule, so
    // a decorated, negative or empty value is not a deadline on either platform.
    [[nodiscard]] static std::optional<std::int64_t> epochSecondsFromHeader(std::string_view raw);
    [[nodiscard]] static std::string replacementUploadSessionKey(
        const UploadCustodyItem& item, std::string_view expiredSessionId);

    // Recording deletion, the protocol the cabinet bridge drives. The gate comes
    // first: a client that mutates before reading it cannot tell an older server
    // that ignores the expected-account headers from one that honours them, and
    // a receipt that fails to decode would arrive after the recording was gone.
    [[nodiscard]] DesktopDeletionResponse notificationContext(const DeletionScope& scope) const;
    // One worker-owned selection step. Gate once per unchanged batch, exact
    // canonical target/body, preallocated charged result; no native UI owner.
    [[nodiscard]] static std::shared_ptr<const ProtectedDeletionResponse> deletionProtected(
        const ProtectedDesktopHttpConfig&, const BasicDeletionRequestPlan<CustodyString>&,
        bool readProtocolGate, const ProtectedUploadSend& send = {});
    [[nodiscard]] static std::shared_ptr<const ProtectedDeletionResponse> recordingLifecycleProtected(
        const ProtectedDesktopHttpConfig&, const CustodyVector<CustodyString>& origins,
        bool readProtocolGate, const ProtectedUploadSend& send = {});
    // Purge tasks: the server asks this device to remove the local copies of a
    // meeting it has deleted. The answer carries what could actually be proven,
    // never that a request was merely sent.
    // Worker-only charged variants. A batch may reuse its unchanged protocol
    // gate; the continuation still owns current epoch/adopted local proof.
    [[nodiscard]] static std::shared_ptr<const ProtectedDeletionResponse> localPurgeTasksProtected(
        const ProtectedDesktopHttpConfig&, bool readProtocolGate, const ProtectedUploadSend& send = {});
    [[nodiscard]] static std::shared_ptr<const ProtectedDeletionResponse> ensureLocalPurgeTaskProtected(
        const ProtectedDesktopHttpConfig&, std::string_view meetingId, bool readProtocolGate,
        const ProtectedUploadSend& send = {});
    [[nodiscard]] static std::shared_ptr<const ProtectedDeletionResponse> acknowledgeLocalPurgeTaskProtected(
        const ProtectedDesktopHttpConfig&, std::string_view taskId, LocalPurgeAckState,
        std::string_view reasonCode, std::string_view completedAtIso, bool readProtocolGate,
        const ProtectedUploadSend& send = {});
    // Same bound the server enforces (1..100 targets, extra fields forbidden).
    static constexpr std::size_t kLifecycleSelectionLimit = 100;
    static constexpr std::size_t kMaxSummarySyncTargets = 8;
    static constexpr std::uint64_t kSummarySyncTailMs = 300000;
    static constexpr std::uint64_t kSummarySyncIdleMaxAgeMs = 86400000;

    struct SummarySyncTarget {
        std::string sessionId;
        std::string directoryId;
        std::string localRecordingId;
        std::string meetingId;
        std::uint64_t updatedAtMs = 0;
    };
    struct SummarySyncResult {
        std::string sessionId;
        std::string meetingId;
        std::optional<std::string> summaryStatus;
        std::optional<std::string> deletionState;
        std::uint32_t status = 0;
        bool transportFailed = false;
        bool ok = false;
    };
    struct SummarySyncBatchResponse {
        std::vector<SummarySyncResult> results;
        std::optional<std::int64_t> authExpiresAt;
        std::uint32_t authErrorStatus = 0;
        std::uint32_t retryAfterSeconds = 0;
    };
    struct SummaryOutcomeValue {
        std::string sessionId;
        std::string meetingId;
        std::optional<std::string> summaryStatus;
        std::optional<std::string> deletionState;
    };
    // Tracks per-session sync-state polling so transient errors keep observations
    // alive, active rows rotate without starving older ones, and terminal/404/stale
    // rows stop polling.
    class SummarySyncTracker {
    public:
        bool prune(const std::vector<SummarySyncTarget>& currentUploaded);
        bool noteSnapshot(const std::vector<SummarySyncTarget>& currentUploaded);
        [[nodiscard]] std::vector<SummarySyncTarget> selectTargets(
            const std::vector<SummarySyncTarget>& currentUploaded,
            std::uint64_t nowMs,
            std::size_t maxBatch = kMaxSummarySyncTargets);
        void applyBatch(const SummarySyncBatchResponse& batch, std::uint64_t nowMs);
        [[nodiscard]] std::vector<SummaryOutcomeValue> buildObservations(
            const std::vector<SummarySyncTarget>& currentUploaded) const;
        void reset();
    private:
        struct Entry {
            std::string meetingId;
            std::optional<std::string> summaryStatus;
            std::optional<std::string> deletionState;
            std::optional<std::uint64_t> terminalObservedAtMs;
            std::optional<std::uint64_t> idleObservedAtMs;
            std::uint64_t lastPollAttemptMs = 0;
            bool stopPolling = false;
        };
        std::map<std::string, Entry> states_;
        std::map<std::string, bool> knownSessions_;
        bool initialized_ = false;
    };
    [[nodiscard]] static SummarySyncBatchResponse fetchSummarySyncBatch(
        const DesktopHttpConfig& config,
        const std::vector<SummarySyncTarget>& targets,
        std::chrono::steady_clock::time_point deadline = std::chrono::steady_clock::now() + std::chrono::seconds(20),
        const UploadSend& send = {});

    struct DesktopAuthExchangeResult {
        bool ok = false;
        std::uint32_t status = 0;
        std::string sessionToken;
        std::string cookieName = "__Host-twobrain_rec_owner_session";
        std::int64_t expiresAtUnix = 0;
        std::string error;
    };
    [[nodiscard]] static DesktopAuthExchangeResult exchangeDesktopAuthCode(
        std::string_view origin,
        std::string_view code,
        std::string_view codeVerifier,
        std::string_view manualCode = {},
        const UploadSend& send = {});

    struct WindowsTargetCatalogResult {
        bool ok = false;
        std::uint32_t status = 0;
        std::string bodyJson;
    };
    [[nodiscard]] static WindowsTargetCatalogResult fetchWindowsTargetCatalog(
        std::string_view origin,
        const UploadSend& send = {});

private:
    [[nodiscard]] static bool calendarUploadScopeMatches(
        const ProtectedDesktopHttpConfig&, const CalendarMatchReceiptQuery&, const CalendarMatchReceipt&);
    DesktopHttpConfig config_;
};

} // namespace graf::windows
