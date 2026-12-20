import Foundation
@testable import TwoBrainRecAppCore

#if canImport(XCTest)
import XCTest

final class DesktopCabinetRoutePolicyTests: XCTestCase {
    func testBillingPurchaseActionsStayWithinExactRoutesAndSessionOrigin() throws {
        let policy = DesktopCabinetRoutePolicy(baseURL: try url("/"))
        for path in [
            "/billing/storage/preview",
            "/billing/storage/cancel-selection",
            "/billing/subscription/early-preview",
            "/billing/purchases/confirm"
        ] {
            let result = policy.decision(for: try url(path))
            XCTAssertEqual(result.decision, .allow, path)
            XCTAssertEqual(result.route.kind, .billing, path)
            for invalid in [
                "https://rec.2brain.dev\(path)/extra",
                "https://rec.2brain.dev\(path)-all",
                "https://foreign.example\(path)",
                "https://rec.2brain.dev:444\(path)",
                "https://user@rec.2brain.dev\(path)",
                "http://rec.2brain.dev\(path)"
            ] {
                XCTAssertEqual(policy.decision(for: try XCTUnwrap(URL(string: invalid))).decision, .blockWithMessage, invalid)
            }
        }
    }

    func testRetiredNotificationSettingsRouteIsRejectedWithoutAlias() throws {
        let policy = DesktopCabinetRoutePolicy(baseURL: try url("/"))
        XCTAssertEqual(policy.decision(for: try url("/desktop/settings/notifications")).decision, .allow)
        for path in ["/desktop/settings/notifications/mac", "/desktop/settings/notifications/mac?x=1", "/desktop/settings/notifications/mac#x", "/desktop/settings/notifications/mac/", "/desktop/settings/notifications/%6dac", "/desktop/settings/notifications/../notifications/mac", "/desktop/settings/notifications%2fmac"] {
            XCTAssertEqual(policy.decision(for: try url(path)).decision, .blockWithMessage, path)
        }
    }

    func testAuditSettingsLegalAndSharedRoutesAreExact() throws {
        let policy = DesktopCabinetRoutePolicy(baseURL: try url("/"))
        for tail in ["preferences", "close", "close/cancel"] {
            XCTAssertEqual(policy.decision(for: try url("/desktop/settings/account/\(tail)")).route.kind, .settings)
            XCTAssertEqual(policy.decision(for: try url("/desktop/settings/account/\(tail)/extra")).decision, .blockWithMessage)
        }
        for path in ["/offer", "/terms", "/privacy"] {
            let target = try url(path + "?token=synthetic#private")
            XCTAssertEqual(policy.decision(for: target).decision, .openExternally)
            XCTAssertEqual(policy.sanitizedExternalURL(for: target), try url(path))
            XCTAssertEqual(policy.decision(for: try url(path + "/extra")).decision, .blockWithMessage)
            XCTAssertEqual(policy.decision(for: try XCTUnwrap(URL(string: "http://rec.2brain.dev" + path))).decision, .blockWithMessage)
        }
        let id = "7f3d6f9f-0f7f-4c13-a9af-000000000033"
        let workspace = "7f3d6f9f-0f7f-4c13-a9af-000000000034"
        for (path, kind) in [
            ("/shared-meetings/\(id)", DesktopCabinetRouteKind.meetingDetail),
            ("/api/v1/cabinet/shared-meetings/\(id)/downloads/audio", .artifactDownload)
        ] {
            let target = try url(path + "?workspace_id=\(workspace)")
            XCTAssertEqual(policy.decision(for: target).decision, .allow)
            XCTAssertEqual(policy.decision(for: target).route.kind, kind)
            XCTAssertEqual(policy.decision(for: target).route.meetingId, id)
            for tab in ["outcomes", "recording"] {
                let tabURL = try url(path + "?workspace_id=\(workspace)#\(tab)")
                XCTAssertEqual(
                    policy.decision(for: tabURL).decision,
                    kind == .meetingDetail ? .allow : .blockWithMessage,
                    "Shared detail tabs must remain reloadable; downloads never accept fragments."
                )
            }
            for suffix in ["", "?workspace_id=bad", "?workspace_id=\(workspace)&token=x", "?workspace_id=\(workspace)&workspace_id=\(workspace)", "?workspace_id=\(workspace)#private"] {
                XCTAssertEqual(policy.decision(for: try url(path + suffix)).decision, .blockWithMessage, path + suffix)
            }
            for invalid in [
                "https://user@rec.2brain.dev\(path)?workspace_id=\(workspace)",
                "https://foreign.example\(path)?workspace_id=\(workspace)",
                "https://rec.2brain.dev\(path.replacingOccurrences(of: id, with: "invalid"))?workspace_id=\(workspace)",
                "https://rec.2brain.dev\(path)/?workspace_id=\(workspace)"
            ] {
                XCTAssertEqual(policy.decision(for: try XCTUnwrap(URL(string: invalid))).decision, .blockWithMessage, invalid)
            }
        }
    }

    func testAllowsMeetingListDetailAndLoginRoutes() throws {
        let policy = DesktopCabinetRoutePolicy(baseURL: try XCTUnwrap(URL(string: "https://rec.2brain.dev")))

        XCTAssertEqual(policy.decision(for: try url("/desktop/meetings")).decision, .allow)
        let sharedWithMe = policy.decision(for: try url("/desktop/shared-with-me"))
        XCTAssertEqual(sharedWithMe.decision, .allow)
        XCTAssertEqual(sharedWithMe.route.kind, .meetingList)
        XCTAssertEqual(sharedWithMe.reason, .allowedMeetingList)
        XCTAssertEqual(
            policy.decision(for: try url("/desktop/shared-with-me/unexpected")).decision,
            .blockWithMessage
        )
        let detail = policy.decision(for: try url("/desktop/meetings/meeting-033"))
        XCTAssertEqual(detail.decision, .allow)
        XCTAssertEqual(detail.route.kind, .meetingDetail)
        XCTAssertEqual(detail.route.meetingId, "meeting-033")

        let deletionReport = policy.decision(for: try url("/desktop/meetings/meeting-033/deletion-report"))
        XCTAssertEqual(deletionReport.decision, .allow)
        XCTAssertEqual(deletionReport.route.kind, .meetingDeletionReport)
        XCTAssertEqual(deletionReport.route.meetingId, "meeting-033")
        XCTAssertEqual(deletionReport.reason, .allowedMeetingDeletionReport)

        let calendarSettings = policy.decision(for: try url("/desktop/settings/integrations/calendar"))
        XCTAssertEqual(calendarSettings.decision, .allow)
        XCTAssertEqual(calendarSettings.route.kind, .calendarSettings)
        XCTAssertEqual(calendarSettings.reason, .allowedCalendarSettings)
        for route in [
            "/desktop/settings/integrations/calendar/provider-result?provider_family=caldav_yandex&result=success",
            "/desktop/settings/integrations/calendar/preferences",
            "/desktop/settings/integrations/calendar/providers/caldav_yandex/connect",
            "/desktop/settings/integrations/calendar/sources/source-033/calendars",
            "/desktop/settings/integrations/calendar/sources/source-033/sync",
            "/desktop/settings/integrations/calendar/sources/source-033/disconnect"
        ] {
            let decision = policy.decision(for: try url(route))
            XCTAssertEqual(decision.decision, .allow, route)
            XCTAssertEqual(decision.route.kind, .calendarSettings, route)
            XCTAssertEqual(decision.reason, .allowedCalendarSettings, route)
        }

        for route in ["/billing", "/billing/plans", "/billing/usage", "/billing/subscription", "/billing/payment-method", "/billing/storage", "/billing/discounts", "/billing/checkout", "/billing/checkout/return", "/billing/checkout/status/INV-2026-0001", "/billing/history", "/billing/invoices/INV-2026-0001"] {
            let billing = policy.decision(for: try url(route))
            XCTAssertEqual(billing.decision, .allow, route)
            XCTAssertEqual(billing.route.kind, .billing, route)
            XCTAssertEqual(billing.reason, .allowedBilling, route)
        }

        let meetingDetectionSettings = policy.decision(for: try url("/desktop/settings/meeting-detection"))
        XCTAssertEqual(meetingDetectionSettings.decision, .allow)
        XCTAssertEqual(meetingDetectionSettings.route.kind, .meetingDetectionSettings)
        XCTAssertEqual(meetingDetectionSettings.reason, .allowedMeetingDetectionSettings)

        for route in [
            "/desktop/settings",
            "/desktop/settings/recording",
            "/desktop/settings/summaries",
            "/desktop/settings/workspace",
            "/desktop/settings/account",
            "/desktop/settings/account/profile",
            "/desktop/settings/account/security",
            "/desktop/settings/account/notifications",
            "/desktop/settings/account/providers/7f3d6f9f-0f7f-4c13-a9af-000000000033/unlink",
            "/desktop/settings/account/email-link/start",
            "/desktop/settings/account/email-link/verify",
            "/desktop/settings/account/merge/7f3d6f9f-0f7f-4c13-a9af-000000000033",
            "/desktop/settings/account/merge/7f3d6f9f-0f7f-4c13-a9af-000000000033/confirm",
            "/desktop/settings/account/merge/7f3d6f9f-0f7f-4c13-a9af-000000000033/cancel",
            "/desktop/settings/account/sessions/7f3d6f9f-0f7f-4c13-a9af-000000000033/revoke",
            "/desktop/settings/account/sessions/revoke-others",
            "/desktop/settings/notifications",
            "/desktop/account",
            "/desktop/account/profile",
            "/desktop/account/security",
            "/desktop/account/notifications",
            "/desktop/account/fair-use",
            "/desktop/account/fair-use/7f3d6f9f-0f7f-4c13-a9af-000000000033/appeal",
            "/desktop/settings/provider-links/7f3d6f9f-0f7f-4c13-a9af-000000000033",
            "/desktop/settings/provider-links/7f3d6f9f-0f7f-4c13-a9af-000000000033/confirm",
            "/desktop/settings/account/devices/7f3d6f9f-0f7f-4c13-a9af-000000000033/revoke",
            "/desktop/settings/account/devices/revoke-others",
            "/desktop/settings/spaces/7f3d6f9f-0f7f-4c13-a9af-000000000033/activate",
            "/desktop/settings/join-offers/7f3d6f9f-0f7f-4c13-a9af-000000000033/accept"
        ] {
            let settings = policy.decision(for: try url(route))
            XCTAssertEqual(settings.decision, .allow, route)
            XCTAssertEqual(settings.route.kind, .settings, route)
            XCTAssertEqual(settings.reason, .allowedSettings, route)
        }

        let providerLinkStart = policy.decision(
            for: try url("/desktop/settings/provider-links/yandex/start")
        )
        XCTAssertEqual(providerLinkStart.decision, .allow)
        XCTAssertEqual(providerLinkStart.route.kind, .authProvider)
        XCTAssertEqual(providerLinkStart.reason, .allowedAuthProvider)
        XCTAssertEqual(
            policy.decision(
                for: try XCTUnwrap(URL(string: "https://oauth.yandex.ru/authorize")),
                allowExternalAuthProvider: true
            ).decision,
            .allow
        )

        for route in [
            "/desktop/settings/unknown",
            "/desktop/account/fair-use/unsafe provider/appeal",
            "/desktop/account/fair-use/7f3d6f9f-0f7f-4c13-a9af-000000000033/delete",
            "/desktop/settings/provider-links/unsafe provider/start",
            "/desktop/settings/provider-links/./start",
            "/desktop/settings/provider-links/../start",
            "/desktop/settings/provider-links/%2E/start",
            "/desktop/settings/provider-links/%2E%2E/start",
            "/desktop/settings/join-offers/7f3d6f9f-0f7f-4c13-a9af-000000000033/delete"
        ] {
            XCTAssertEqual(policy.decision(for: try url(route)).decision, .blockWithMessage, route)
        }

        let login = policy.decision(for: try url("/login?next=/desktop/meetings"))
        XCTAssertEqual(login.decision, .allow)
        XCTAssertEqual(login.route.kind, .authLogin)
        XCTAssertEqual(login.reason, .allowedAuthLogin)
        XCTAssertEqual(policy.decision(for: try url("/login/email/start")).decision, .allow)
        XCTAssertEqual(policy.decision(for: try url("/login/email/verify")).decision, .allow)
        let logout = policy.decision(for: try url("/logout"))
        XCTAssertEqual(logout.decision, .allow)
        XCTAssertEqual(logout.route.kind, .authLogin)
        XCTAssertEqual(logout.reason, .allowedAuthLogin)
        for route in [
            "/api/v1/auth/callback/yandex?state=state&code=code",
            "/api/v1/auth/callback/future-provider_1?state=state&code=code"
        ] {
            let callback = policy.decision(for: try url(route))
            XCTAssertEqual(callback.decision, .allow, route)
            XCTAssertEqual(callback.route.kind, .authCallback, route)
            XCTAssertEqual(callback.reason, .allowedAuthCallback, route)
        }

        let signup = policy.decision(for: try url("/sign-up?next=/desktop/meetings"))
        XCTAssertEqual(signup.decision, .allow)
        XCTAssertEqual(signup.route.kind, .authSignup)
        XCTAssertEqual(signup.reason, .allowedAuthSignup)
        XCTAssertEqual(policy.decision(for: try url("/sign-up?next=/desktop/meetings&mode=email")).decision, .allow)
        XCTAssertEqual(policy.decision(for: try url("/sign-up/email/start")).decision, .allow)
        XCTAssertEqual(policy.decision(for: try url("/sign-up/email/verify")).decision, .allow)
    }

    func testAllowsServerMediatedMeetingArtifactDownloads() throws {
        let policy = DesktopCabinetRoutePolicy(baseURL: try XCTUnwrap(URL(string: "https://rec.2brain.dev")))

        for artifact in ["audio", "transcript", "summary"] {
            let decision = policy.decision(
                for: try url("/api/v1/cabinet/meetings/meeting-033/downloads/\(artifact)")
            )
            XCTAssertEqual(decision.decision, .allow, artifact)
            XCTAssertEqual(decision.route.kind, .artifactDownload, artifact)
            XCTAssertEqual(decision.route.meetingId, "meeting-033", artifact)
            XCTAssertEqual(decision.reason, .allowedArtifactDownload, artifact)
        }

        let unknown = policy.decision(
            for: try url("/api/v1/cabinet/meetings/meeting-033/downloads/package")
        )
        XCTAssertEqual(unknown.decision, .blockWithMessage)
    }

    func testAllowsEmbeddedLogoutCompatibilityTarget() throws {
        let policy = DesktopCabinetRoutePolicy(baseURL: try XCTUnwrap(URL(string: "https://rec.2brain.dev")))
        let decision = policy.decision(for: try url("/desktop/meetings"))

        XCTAssertEqual(decision.decision, .allow)
        XCTAssertEqual(decision.route.kind, .meetingList)
        XCTAssertEqual(decision.reason, .allowedMeetingList)
    }

    func testAllowsProviderLegsOnlyDuringAuthContinuation() throws {
        let policy = DesktopCabinetRoutePolicy(baseURL: try XCTUnwrap(URL(string: "https://rec.2brain.dev")))

        for target in [
            "https://oauth.yandex.ru/authorize?state=state&redirect_uri=https%3A%2F%2Frec.2brain.dev%2Fapi%2Fv1%2Fauth%2Fcallback%2Fyandex",
            "https://passport.yandex.ru/auth?retpath=https%3A%2F%2Foauth.yandex.ru%2Fauthorize",
            "https://id.vk.ru/authorize?state=state",
            "https://id.future-provider.example/authorize?state=state"
        ] {
            let url = try XCTUnwrap(URL(string: target))
            XCTAssertEqual(policy.decision(for: url).decision, .blockWithMessage, target)
            let decision = policy.decision(for: url, allowExternalAuthProvider: true)
            XCTAssertEqual(decision.decision, .allow, target)
            XCTAssertEqual(decision.route.kind, .authProvider, target)
            XCTAssertEqual(decision.reason, .allowedAuthProvider, target)
        }

        XCTAssertEqual(
            policy.decision(for: try XCTUnwrap(URL(string: "https://unknown.example/authorize?state=state"))).decision,
            .blockWithMessage
        )
    }

    func testOAuthProviderAndCallbackRoutesDoNotReplaceSwiftUIRequestIdentity() {
        XCTAssertFalse(EmbeddedCabinetWebView.shouldTrackSwiftUIRequestIdentity(for: .authProvider))
        XCTAssertFalse(EmbeddedCabinetWebView.shouldTrackSwiftUIRequestIdentity(for: .authCallback))
        XCTAssertTrue(EmbeddedCabinetWebView.shouldTrackSwiftUIRequestIdentity(for: .authLogin))
        XCTAssertTrue(EmbeddedCabinetWebView.shouldTrackSwiftUIRequestIdentity(for: .meetingList))
    }

    func testExternalPaymentPagesDoNotReplaceSwiftUIRequestIdentity() {
        XCTAssertFalse(EmbeddedCabinetWebView.shouldTrackSwiftUIRequestIdentity(for: .external))
    }

    func testBlocksNonHTTPSProviderLegsEvenWhenAuthContinuationIsActive() throws {
        let policy = DesktopCabinetRoutePolicy(baseURL: try XCTUnwrap(URL(string: "https://rec.2brain.dev")))
        let insecureProvider = try XCTUnwrap(URL(string: "http://id.future-provider.example/authorize?state=state"))

        XCTAssertEqual(policy.decision(for: insecureProvider, allowExternalAuthProvider: true).decision, .blockWithMessage)
    }

    func testAllowsExternalPaymentHopsOnlyWhileAConfirmationChainIsLive() throws {
        let policy = DesktopCabinetRoutePolicy(baseURL: try XCTUnwrap(URL(string: "https://rec.2brain.dev")))
        let checkout = try XCTUnwrap(URL(string: "https://rec.2brain.dev/billing/checkout"))
        let targetSources: [String] = [
            "https://yookassa.ru/checkout/abc",
            "https://yookassa.test/checkout/abc",
            "https://yoomoney.ru/checkout/abc",
            "https://3ds.issuer-bank-one.example/acs/challenge",
            "https://acs.another-bank.example/3ds2/auth"
        ]
        let provider = try XCTUnwrap(URL(string: targetSources[0]))
        let evil = try XCTUnwrap(URL(string: "https://evil.example/checkout/abc"))
        let bank = try XCTUnwrap(URL(string: "https://3ds.issuer-bank-one.example/acs/challenge"))

        // A billing document may hand off only to an exact provider host. It
        // must not become a blanket allowance for arbitrary external HTTPS.
        var chain = DesktopCabinetPaymentNavigation(sessionOrigin: policy.cabinetBaseURL)
        XCTAssertFalse(chain.isActive)
        XCTAssertEqual(
            policy.decision(
                for: provider,
                allowExternalPaymentProviderHandoff: true
            ).decision,
            .allow
        )
        XCTAssertEqual(
            policy.decision(
                for: evil,
                allowExternalPaymentProviderHandoff: true
            ).decision,
            .blockWithMessage
        )
        chain = chain.begin(isBillingCheckoutDocument: true, destination: provider)
        XCTAssertTrue(chain.isActive)

        // After the exact provider handoff, bank domains may be arbitrary for
        // the duration of the bounded confirmation chain.
        for target in targetSources {
            let url = try XCTUnwrap(URL(string: target))
            let decision = policy.decision(
                for: url,
                allowExternalPaymentProvider: chain.externalProviderNavigationAllowed()
            )
            XCTAssertEqual(decision.decision, .allow, target)
            XCTAssertEqual(decision.route.kind, .external, target)
            XCTAssertEqual(decision.reason, .openExternalSafeLink, target)
        }

        // Nothing about the open chain loosens same-origin routing or other
        // external policy, and a stopped chain restores the strict sandbox.
        XCTAssertEqual(policy.decision(for: checkout).decision, .allow)
        XCTAssertEqual(policy.cabinetBaseURL, try XCTUnwrap(URL(string: "https://rec.2brain.dev")))
        let stopped = policy.decision(
            for: bank,
            allowExternalPaymentProvider: chain.stopped().externalProviderNavigationAllowed()
        )
        XCTAssertEqual(stopped.decision, .blockWithMessage)
        XCTAssertEqual(stopped.reason, .blockedUnknownRoute)
    }

    func testPaymentChainScopeIsTheCabinetOriginOnly() throws {
        let policy = DesktopCabinetRoutePolicy(baseURL: try XCTUnwrap(URL(string: "https://rec.2brain.dev")))

        XCTAssertTrue(policy.sharesSessionOrigin(with: try XCTUnwrap(URL(string: "https://rec.2brain.dev/billing"))))
        XCTAssertTrue(policy.sharesSessionOrigin(with: try XCTUnwrap(URL(string: "https://rec.2brain.dev:443/billing"))))
        for foreign in [
            "https://yookassa.ru/checkout/abc",
            "https://rec.2brain.dev.evil.example/billing",
            "http://rec.2brain.dev/billing",
            "https://rec.2brain.dev:8443/billing",
            "https://other.2brain.dev/billing"
        ] {
            XCTAssertFalse(
                policy.sharesSessionOrigin(with: try XCTUnwrap(URL(string: foreign))),
                foreign
            )
        }
    }

    func testBlocksFutureGovernanceAndNativeCaptureRoutes() throws {
        let policy = DesktopCabinetRoutePolicy(baseURL: try XCTUnwrap(URL(string: "https://rec.2brain.dev")))

        let admin = policy.decision(for: try url("/admin"))
        XCTAssertEqual(admin.decision, .openExternally)
        XCTAssertEqual(admin.route.kind, .admin)
        XCTAssertEqual(admin.reason, .openBrowserOwnedAdmin)

        let share = policy.decision(for: try url("/desktop/meetings/meeting-033/share"))
        XCTAssertEqual(share.decision, .allow)
        XCTAssertEqual(share.route.kind, .meetingShare)
        XCTAssertEqual(share.route.meetingId, "meeting-033")
        XCTAssertEqual(share.reason, .allowedMeetingShare)
        XCTAssertEqual(policy.decision(for: try url("/desktop/meetings/meeting-033/download")).reason, .blockedFutureGovernance)
        XCTAssertEqual(policy.decision(for: try url("/desktop/meetings/meeting-033/delete")).reason, .blockedFutureGovernance)
        XCTAssertEqual(policy.decision(for: try url("/desktop/meetings/meeting-033/deletion")).reason, .blockedFutureGovernance)
        XCTAssertEqual(policy.decision(for: try url("/desktop/meetings/meeting-033/retention")).reason, .blockedFutureGovernance)
        XCTAssertEqual(policy.decision(for: try url("/desktop/capture/record")).reason, .blockedNativeCaptureControl)
        XCTAssertEqual(policy.decision(for: try url("/desktop/diagnostics/bundle")).reason, .blockedLocalFileOrDiagnostic)
    }

    func testRoutePolicyDoesNotUseBroadSubstringMatchingForSafeMeetingIds() throws {
        let policy = DesktopCabinetRoutePolicy(baseURL: try XCTUnwrap(URL(string: "https://rec.2brain.dev")))

        let detail = policy.decision(for: try url("/desktop/meetings/delete-retention-notes"))

        XCTAssertEqual(detail.decision, .allow)
        XCTAssertEqual(detail.route.kind, .meetingDetail)
        XCTAssertEqual(detail.route.meetingId, "delete-retention-notes")
    }

    func testBlocksLocalUploadDeviceAndPermissionRoutes() throws {
        let policy = DesktopCabinetRoutePolicy(baseURL: try XCTUnwrap(URL(string: "https://rec.2brain.dev")))

        XCTAssertEqual(policy.decision(for: try url("/desktop/upload")).reason, .blockedLocalFileOrDiagnostic)
        XCTAssertEqual(policy.decision(for: try url("/desktop/upload/picker")).reason, .blockedLocalFileOrDiagnostic)
        XCTAssertEqual(policy.decision(for: try url("/desktop/audio-devices")).reason, .blockedNativeCaptureControl)
        XCTAssertEqual(policy.decision(for: try url("/desktop/permissions/recover")).reason, .blockedNativeCaptureControl)
        XCTAssertEqual(policy.decision(for: try url("/desktop/driver")).reason, .blockedNativeCaptureControl)
    }

    func testExternalLinksDoNotEmbedByDefault() throws {
        let policy = DesktopCabinetRoutePolicy(baseURL: try XCTUnwrap(URL(string: "https://rec.2brain.dev")))

        XCTAssertEqual(policy.decision(for: try XCTUnwrap(URL(string: "https://docs.2brain.dev/help"))).decision, .openExternally)
        XCTAssertEqual(policy.decision(for: try XCTUnwrap(URL(string: "https://evil.example/desktop/meetings"))).decision, .blockWithMessage)
    }

    func testAllowsOnlyMetadataSafeSupportMailtoExternally() throws {
        let policy = DesktopCabinetRoutePolicy(baseURL: try XCTUnwrap(URL(string: "https://rec.2brain.dev")))
        let safe = try XCTUnwrap(URL(string: "mailto:support@example.test?subject=GRAF%3A%20AM-123"))

        XCTAssertEqual(policy.decision(for: safe).decision, .openExternally)
        let sanitized = try XCTUnwrap(policy.sanitizedExternalURL(for: safe))
        let sanitizedComponents = try XCTUnwrap(
            URLComponents(url: sanitized, resolvingAgainstBaseURL: false)
        )
        XCTAssertEqual(sanitizedComponents.scheme, "mailto")
        XCTAssertEqual(sanitizedComponents.path, "support@example.test")
        XCTAssertEqual(sanitizedComponents.queryItems, [URLQueryItem(name: "subject", value: "GRAF: AM-123")])
        XCTAssertEqual(
            policy.decision(for: try XCTUnwrap(URL(string: "mailto:support@example.test?body=private"))).decision,
            .blockWithMessage
        )
        XCTAssertNil(
            policy.sanitizedExternalURL(
                for: try XCTUnwrap(URL(string: "mailto:support@example.test?subject=ok&cc=other@example.test"))
            )
        )
    }

    func testAllowsBlobDownloadOnlyFromAnAllowedMainFrame() throws {
        let policy = DesktopCabinetRoutePolicy(baseURL: try XCTUnwrap(URL(string: "https://rec.2brain.dev")))
        let blob = try XCTUnwrap(URL(string: "blob:https://rec.2brain.dev/export-id"))
        let detail = try url("/desktop/meetings/meeting-033")

        XCTAssertTrue(EmbeddedCabinetWebView.allowsBlobDownload(
            requested: true,
            targetURL: blob,
            sourceURL: detail,
            sourceIsMainFrame: true,
            routePolicy: policy
        ))
        XCTAssertFalse(EmbeddedCabinetWebView.allowsBlobDownload(
            requested: false,
            targetURL: blob,
            sourceURL: detail,
            sourceIsMainFrame: true,
            routePolicy: policy
        ))
        XCTAssertFalse(EmbeddedCabinetWebView.allowsBlobDownload(
            requested: true,
            targetURL: blob,
            sourceURL: detail,
            sourceIsMainFrame: false,
            routePolicy: policy
        ))
        XCTAssertFalse(EmbeddedCabinetWebView.allowsBlobDownload(
            requested: true,
            targetURL: try url("/api/v1/cabinet/meetings/meeting-033/content-exports"),
            sourceURL: detail,
            sourceIsMainFrame: true,
            routePolicy: policy
        ))
        XCTAssertFalse(EmbeddedCabinetWebView.allowsBlobDownload(
            requested: true,
            targetURL: blob,
            sourceURL: try XCTUnwrap(URL(string: "https://evil.example/desktop/meetings/meeting-033")),
            sourceIsMainFrame: true,
            routePolicy: policy
        ))
        XCTAssertFalse(EmbeddedCabinetWebView.allowsBlobDownload(
            requested: true,
            targetURL: blob,
            sourceURL: try url("/login"),
            sourceIsMainFrame: true,
            routePolicy: policy
        ))
    }

    func testArtifactDownloadRequiresTheSameMeetingDetailAsTheSource() throws {
        let policy = DesktopCabinetRoutePolicy(baseURL: try XCTUnwrap(URL(string: "https://rec.2brain.dev")))
        let detail = try url("/desktop/meetings/meeting-033")
        let otherDetail = try url("/desktop/meetings/meeting-034")
        let download = try url("/api/v1/cabinet/meetings/meeting-033/downloads/audio")
        let otherDownload = try url("/api/v1/cabinet/meetings/meeting-034/downloads/audio")

        XCTAssertTrue(EmbeddedCabinetWebView.allowsArtifactDownload(
            targetURL: download,
            sourceURL: detail,
            sourceIsMainFrame: true,
            routePolicy: policy
        ))
        XCTAssertFalse(EmbeddedCabinetWebView.allowsArtifactDownload(
            targetURL: download,
            sourceURL: otherDetail,
            sourceIsMainFrame: true,
            routePolicy: policy
        ))
        XCTAssertFalse(EmbeddedCabinetWebView.allowsArtifactDownload(
            targetURL: otherDownload,
            sourceURL: detail,
            sourceIsMainFrame: true,
            routePolicy: policy
        ))
        XCTAssertFalse(EmbeddedCabinetWebView.allowsArtifactDownload(
            targetURL: download,
            sourceURL: nil,
            sourceIsMainFrame: true,
            routePolicy: policy
        ))
    }

    func testNativeSaveUsesAFlatSuggestedFilenameAndTreatsCancelAsNoDestination() throws {
        XCTAssertEqual(
            EmbeddedCabinetWebView.safeDownloadFilename("../../meeting.txt"),
            "meeting.txt"
        )
        XCTAssertEqual(EmbeddedCabinetWebView.safeDownloadFilename("/"), "GRAF export")

        let selectedURL = try XCTUnwrap(URL(string: "file:///tmp/meeting.txt"))
        XCTAssertEqual(
            EmbeddedCabinetWebView.nativeSaveDestination(response: .OK, selectedURL: selectedURL),
            selectedURL
        )
        XCTAssertNil(
            EmbeddedCabinetWebView.nativeSaveDestination(response: .cancel, selectedURL: selectedURL)
        )
    }

    func testReviewRouteRequiresReviewAvailableServerMeeting() throws {
        let policy = DesktopCabinetRoutePolicy(baseURL: try XCTUnwrap(URL(string: "https://rec.2brain.dev")))

        let unavailable = policy.reviewDecision(
            for: try url("/desktop/meetings/meeting-processing"),
            reviewAvailableMeetingIds: []
        )
        XCTAssertEqual(unavailable.decision, .blockWithMessage)
        XCTAssertEqual(unavailable.reason, .blockedReviewUnavailable)

        let available = policy.reviewDecision(
            for: try url("/desktop/meetings/meeting-ready"),
            reviewAvailableMeetingIds: ["meeting-ready"]
        )
        XCTAssertEqual(available.decision, .allow)
        XCTAssertEqual(available.reason, .allowedMeetingDetail)
    }

    func testForbiddenControlCopyRemainsOutOfEmbeddedPolicyMessages() throws {
        let policy = DesktopCabinetRoutePolicy(baseURL: try XCTUnwrap(URL(string: "https://rec.2brain.dev")))
        let decision = policy.decision(for: try url("/desktop/capture/record"))

        XCTAssertFalse(decision.userMessage.localizedCaseInsensitiveContains("record now"))
        XCTAssertFalse(decision.userMessage.localizedCaseInsensitiveContains("stop recording"))
        XCTAssertFalse(decision.userMessage.contains("/Users/"))
        XCTAssertTrue(decision.userMessage.contains("app shell"))
    }

    func testLivePaymentChainAllowsCrossOriginThreeDSSubframesOnlyWhileLive() throws {
        let policy = DesktopCabinetRoutePolicy(baseURL: try XCTUnwrap(URL(string: "https://rec.2brain.dev")))
        let now = Date()
        let provider = try XCTUnwrap(URL(string: "https://yookassa.ru/checkout/abc"))
        let bank = try XCTUnwrap(URL(string: "https://3ds.issuer-bank.example/acs/challenge"))
        let insecureBank = try XCTUnwrap(URL(string: "http://3ds.issuer-bank.example/acs/challenge"))
        let chain = DesktopCabinetPaymentNavigation(sessionOrigin: policy.cabinetBaseURL)
            .begin(isBillingCheckoutDocument: true, destination: provider, now: now)

        XCTAssertTrue(
            EmbeddedCabinetWebView.Coordinator.allowsPaymentSubframeNavigation(
                to: bank, routePolicy: policy, paymentNavigation: chain, now: now.addingTimeInterval(60)
            )
        )
        XCTAssertFalse(
            EmbeddedCabinetWebView.Coordinator.allowsPaymentSubframeNavigation(
                to: insecureBank, routePolicy: policy, paymentNavigation: chain, now: now.addingTimeInterval(60)
            )
        )
        XCTAssertFalse(
            EmbeddedCabinetWebView.Coordinator.allowsPaymentSubframeNavigation(
                to: bank, routePolicy: policy, paymentNavigation: chain.stopped(), now: now.addingTimeInterval(60)
            )
        )
        XCTAssertFalse(
            EmbeddedCabinetWebView.Coordinator.allowsPaymentSubframeNavigation(
                to: bank,
                routePolicy: policy,
                paymentNavigation: chain,
                now: now.addingTimeInterval(DesktopCabinetPaymentNavigation.defaultTimeLimit)
            )
        )
    }

    private func url(_ path: String) throws -> URL {
        try XCTUnwrap(URL(string: "https://rec.2brain.dev\(path)"))
    }
}
#endif
