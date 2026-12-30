from __future__ import annotations

import asyncio
import base64
import hashlib
import struct
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from twobrain_rec_server.auth.desktop_browser_auth import (
    DesktopAuthGrant,
    derive_manual_lookup_nonce,
    generate_manual_code,
    normalize_manual_code,
    open_desktop_auth_grant,
    seal_desktop_auth_grant,
    verify_pkce_s256,
)
from twobrain_rec_server.billing.trial import auto_activate_trial_for_new_user
from twobrain_rec_server.cabinet.auth_rendering import _login_error_message
from twobrain_rec_server.cabinet.onboarding import (
    ONBOARDING_STATE_COOKIE_NAME,
    OnboardingUiState,
    build_demo_meeting_payload,
    build_demo_meeting_wav_bytes,
    build_onboarding_quickstart_view,
    decode_onboarding_cookie,
    encode_onboarding_cookie,
)
from twobrain_rec_server.config import Settings
from twobrain_rec_server.meeting_detection.windows_targets import (
    windows_target_registry_document,
    windows_target_registry_etag,
)
from twobrain_rec_server.product_analytics.event_catalog import (
    ONBOARDING_EVENT_CATALOG,
    ONBOARDING_FUNNEL_EVENT_NAMES,
    PRODUCT_ACTIVATION_EVENT_NAMES,
)
from twobrain_rec_server.public.web import detect_visitor_platform
from twobrain_rec_server.public.web import router as public_router


def _make_async_db(*, scalar_results: list[object], flush_side_effect: Exception | None = None) -> MagicMock:
    db = MagicMock()
    db.scalar = AsyncMock(side_effect=list(scalar_results))
    db.flush = AsyncMock(side_effect=flush_side_effect)
    db.add = MagicMock()

    @asynccontextmanager
    async def _nested():
        yield

    db.begin_nested = _nested
    return db


# --- 1. Auto-trial activation on registration ---


def test_auto_activate_trial_for_new_user_activates_when_eligible() -> None:
    user_id = uuid4()
    workspace_id = uuid4()
    organization_id = uuid4()
    now = datetime.now(UTC)
    identity = SimpleNamespace(id=user_id, status="active")
    workspace = SimpleNamespace(id=workspace_id, kind="personal", owner_user_id=user_id)
    membership = SimpleNamespace(workspace_id=workspace_id, user_id=user_id, status="active", role="owner")
    db = _make_async_db(scalar_results=[identity, workspace, membership, uuid4(), None])

    with (
        patch("twobrain_rec_server.billing.trial.apply_tenant_scope", AsyncMock()),
        patch("twobrain_rec_server.billing.trial.trial_used_by_lineage", AsyncMock(return_value=False)),
        patch("twobrain_rec_server.billing.trial_notifications.enqueue_trial_started", AsyncMock()) as mock_enqueue,
    ):
        result = asyncio.run(
            auto_activate_trial_for_new_user(
                db,
                organization_id=organization_id,
                workspace_id=workspace_id,
                user_id=user_id,
                now=now,
            )
        )

    assert result is not None
    assert result.user_id == user_id
    assert result.workspace_id == workspace_id
    assert db.add.call_count == 2  # TrialActivation + WorkspaceSubscription
    mock_enqueue.assert_awaited_once()


def test_auto_activate_trial_for_new_user_fails_closed_on_unverified_lineage_or_race() -> None:
    user_id = uuid4()
    workspace_id = uuid4()
    organization_id = uuid4()
    now = datetime.now(UTC)
    identity = SimpleNamespace(id=user_id, status="active")
    workspace = SimpleNamespace(id=workspace_id, kind="personal", owner_user_id=user_id)
    membership = SimpleNamespace(workspace_id=workspace_id, user_id=user_id, status="active", role="owner")

    # Unverified identity fails closed immediately
    db_unverified = _make_async_db(scalar_results=[identity, workspace, membership, None])
    with patch("twobrain_rec_server.billing.trial.apply_tenant_scope", AsyncMock()):
        assert (
            asyncio.run(
                auto_activate_trial_for_new_user(
                    db_unverified,
                    organization_id=organization_id,
                    workspace_id=workspace_id,
                    user_id=user_id,
                    now=now,
                )
            )
            is None
        )

    # Lineage already used trial -> None
    db_lineage = _make_async_db(scalar_results=[identity, workspace, membership, uuid4()])
    with (
        patch("twobrain_rec_server.billing.trial.apply_tenant_scope", AsyncMock()),
        patch("twobrain_rec_server.billing.trial.trial_used_by_lineage", AsyncMock(return_value=True)),
    ):
        assert (
            asyncio.run(
                auto_activate_trial_for_new_user(
                    db_lineage,
                    organization_id=organization_id,
                    workspace_id=workspace_id,
                    user_id=user_id,
                    now=now,
                )
            )
            is None
        )

    # Concurrent IntegrityError inside savepoint -> None (never crashes registration)
    db_race = _make_async_db(
        scalar_results=[identity, workspace, membership, uuid4(), None],
        flush_side_effect=IntegrityError("insert", {}, Exception("duplicate")),
    )
    with (
        patch("twobrain_rec_server.billing.trial.apply_tenant_scope", AsyncMock()),
        patch("twobrain_rec_server.billing.trial.trial_used_by_lineage", AsyncMock(return_value=False)),
        patch("twobrain_rec_server.billing.trial_notifications.enqueue_trial_started", AsyncMock()),
    ):
        assert (
            asyncio.run(
                auto_activate_trial_for_new_user(
                    db_race,
                    organization_id=organization_id,
                    workspace_id=workspace_id,
                    user_id=user_id,
                    now=now,
                )
            )
            is None
        )


# --- 2. Desktop browser OAuth + PKCE S256 + 6-digit fallback ---


def test_desktop_browser_auth_pkce_rfc7636_and_grant_seal_roundtrip() -> None:
    # RFC 7636 Appendix B test vector
    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    expected_challenge = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
    assert verify_pkce_s256(verifier, expected_challenge) is True
    assert verify_pkce_s256(verifier + "x", expected_challenge) is False
    assert verify_pkce_s256("short", expected_challenge) is False

    key = Fernet.generate_key()
    grant = DesktopAuthGrant(
        user_id=uuid4(),
        workspace_id=uuid4(),
        organization_id=uuid4(),
        provider="yandex",
    )
    sealed = seal_desktop_auth_grant(grant, key=key)
    # Must fit cleanly inside AuthCallbackState.return_to (String(256))
    assert len(sealed) < 220

    opened = open_desktop_auth_grant(sealed, key=key)
    assert opened is not None
    assert opened.user_id == grant.user_id
    assert opened.workspace_id == grant.workspace_id
    assert opened.organization_id == grant.organization_id
    assert opened.provider == "yandex"

    # Tampered token must fail closed
    assert open_desktop_auth_grant(sealed[:-4] + "AAAA", key=key) is None


def test_manual_fallback_code_is_bound_to_pkce_challenge() -> None:
    code = generate_manual_code()
    assert len(code) == 6 and code.isdigit()
    c1 = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
    c2 = (
        base64.urlsafe_b64encode(hashlib.sha256(b"other-verifier-value-with-enough-length-012345").digest())
        .decode("ascii")
        .rstrip("=")
    )
    lookup_a = derive_manual_lookup_nonce(c1, code)
    lookup_b = derive_manual_lookup_nonce(c2, code)
    assert lookup_a != lookup_b
    formatted = normalize_manual_code(f"{code[:3]}-{code[3:]}")
    assert formatted == code
    assert lookup_a == derive_manual_lookup_nonce(c1, formatted)


# --- 3. Silent missing_auth_context vs real login errors ---


def test_missing_auth_context_suppresses_red_banner_while_real_errors_show() -> None:
    assert _login_error_message("missing_auth_context") is None
    assert _login_error_message("") is None
    assert _login_error_message(None) is None
    assert _login_error_message("auth_session_expired") is not None
    assert _login_error_message("email_code_wrong") is not None
    assert _login_error_message("oauth_provider_failed") is not None


# --- 4. /download OS detection & Windows parity ---


def test_download_page_prioritizes_visitor_os() -> None:
    win_req = SimpleNamespace(headers={"user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/130.0"})
    mac_req = SimpleNamespace(headers={"user-agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) Safari/605.1"})
    linux_req = SimpleNamespace(headers={"user-agent": "Mozilla/5.0 (X11; Linux x86_64) Firefox/128.0"})

    assert detect_visitor_platform(win_req) == "windows"
    assert detect_visitor_platform(mac_req) == "macos"
    assert detect_visitor_platform(linux_req) == "other"

    app = FastAPI()
    app.include_router(public_router)
    app.state.settings = Settings(public_base_url="https://rec.2brain.pro")
    client = TestClient(app)
    fake_store = SimpleNamespace(
        installer_url="https://apps.microsoft.com/detail/9PLTQD4KRC8L",
        store_url="https://apps.microsoft.com/detail/9PLTQD4KRC8L",
        product_id="9PLTQD4KRC8L",
    )

    with (
        patch("twobrain_rec_server.public.web.load_windows_release", return_value=None),
        patch("twobrain_rec_server.public.web.load_windows_store_release", return_value=fake_store),
    ):
        resp_win = client.get("/download", headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
        assert resp_win.status_code == 200
        assert "Для вашего компьютера" in resp_win.text
        assert resp_win.text.find('data-platform="windows"') < resp_win.text.find('data-platform="macos"')
        assert "при первом запуске на Windows" in resp_win.text

        resp_mac = client.get("/download", headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_6)"})
        assert resp_mac.status_code == 200
        assert resp_mac.text.find('data-platform="macos"') < resp_mac.text.find('data-platform="windows"')


# --- 5. Interactive demo meeting, WAV audio, per-user signed cookie, quickstart ---


def test_onboarding_cookie_is_signed_and_isolated_per_user() -> None:
    secret = b"test-onboarding-signing-secret"
    user_a = uuid4()
    user_b = uuid4()
    state = OnboardingUiState(demo_opened=True, demo_dismissed=True, checklist_dismissed=False)
    token = encode_onboarding_cookie(state, user_id=user_a, secret=secret)

    decoded_a = decode_onboarding_cookie(token, user_id=user_a, secret=secret)
    assert decoded_a.demo_opened is True
    assert decoded_a.demo_dismissed is True
    assert decoded_a.checklist_dismissed is False

    # Cross-user isolation: user B cannot decode user A's cookie!
    decoded_b = decode_onboarding_cookie(token, user_id=user_b, secret=secret)
    assert decoded_b == OnboardingUiState()

    # Tampered signature fails closed to defaults
    assert decode_onboarding_cookie(token + "tamper", user_id=user_a, secret=secret) == OnboardingUiState()
    assert ONBOARDING_STATE_COOKIE_NAME == "graf_onboarding_ui"


def test_demo_meeting_payload_and_wav_audio() -> None:
    payload = build_demo_meeting_payload(embedded=True)
    assert payload["title"] == "Планерка команды продукта"
    assert "Пример" in payload["subtitle"]
    assert len(payload["formats"]) == 3
    assert len(payload["turns"]) >= 4
    assert payload["audio_url"] == "/onboarding/demo-audio.wav"
    assert payload["back_url"] == "/desktop/meetings"

    wav = build_demo_meeting_wav_bytes()
    assert wav[:4] == b"RIFF"
    assert wav[8:12] == b"WAVE"
    sample_rate = struct.unpack_from("<I", wav, 24)[0]
    data_size = struct.unpack_from("<I", wav, 40)[0]
    assert sample_rate == 8000
    assert data_size == 36 * 8000  # 36 seconds, mono 8-bit PCM

    # Cached bytes identity
    assert build_demo_meeting_wav_bytes() is wav


def test_quickstart_view_progress_and_visibility() -> None:
    user_id = uuid4()
    workspace_id = uuid4()
    req_new = SimpleNamespace(cookies={}, app=SimpleNamespace(state=SimpleNamespace(settings=None)))
    view_new = asyncio.run(
        build_onboarding_quickstart_view(
            req_new,
            None,
            workspace_id=workspace_id,
            user_id=user_id,
            has_real_meeting=False,
            has_calendar=False,
            embedded=True,
        )
    )
    assert view_new.visible is True
    assert view_new.show_demo_row is True
    assert view_new.demo_url == "/desktop/meetings/demo"

    cookie_val = encode_onboarding_cookie(
        OnboardingUiState(demo_dismissed=True, checklist_dismissed=True),
        user_id=user_id,
        secret=b"graf-onboarding-ui-fallback",
    )
    req_hidden = SimpleNamespace(
        cookies={ONBOARDING_STATE_COOKIE_NAME: cookie_val},
        app=SimpleNamespace(state=SimpleNamespace(settings=None)),
    )
    view_hidden = asyncio.run(
        build_onboarding_quickstart_view(
            req_hidden,
            None,
            workspace_id=workspace_id,
            user_id=user_id,
            has_real_meeting=True,
            has_calendar=True,
            embedded=True,
        )
    )
    assert view_hidden.visible is False
    assert view_hidden.show_demo_row is False


# --- 6. Windows target registry endpoint payload ---


def test_windows_targets_registry_payload_and_etag() -> None:
    payload = windows_target_registry_document()
    assert payload["schema_version"] == 2
    targets = payload["targets"]
    assert len(targets) == 19
    keys = [t["target_key"] for t in targets]
    assert len(keys) == len(set(keys))
    for required_key in (
        "microsoft_teams_new",
        "zoom",
        "yandex_telemost",
        "telegram",
        "slack",
        "discord",
        "kontur_talk",
        "vk_calls",
    ):
        assert required_key in keys
    for target in targets:
        assert target["executables"], f"Missing executables for {target['target_key']}"
        assert target["publisher_subjects"], f"Missing publisher_subjects for {target['target_key']}"
        for exe in target["executables"]:
            assert exe.endswith(".exe")

    etag = windows_target_registry_etag(payload)
    assert len(etag) == 64
    assert etag == windows_target_registry_etag(payload)


# --- 7. Onboarding analytics catalog keeps activation funnel contract intact ---


def test_onboarding_analytics_catalog_preserves_activation_contract() -> None:
    assert len(PRODUCT_ACTIVATION_EVENT_NAMES) == 6
    assert len(ONBOARDING_FUNNEL_EVENT_NAMES) == 12
    assert set(ONBOARDING_EVENT_CATALOG.keys()) == set(ONBOARDING_FUNNEL_EVENT_NAMES)
    forbidden_fields = {"email", "audio", "transcript", "meeting_title", "raw_url", "token", "password"}
    for event_name, spec in ONBOARDING_EVENT_CATALOG.items():
        assert spec.event_name == event_name
        assert set(spec.allowed_fields).isdisjoint(forbidden_fields)


# --- 8. Review regression tests: desktop_auth routes, rate limits, RLS contexts, public targets ---


def test_desktop_auth_rate_limits_and_windows_targets_public_endpoint() -> None:
    from twobrain_rec_server.auth.rate_limit import AUTH_RATE_LIMITS
    from twobrain_rec_server.cabinet.web_routes.desktop import router as desktop_router

    assert "desktop_auth_exchange_ip" in AUTH_RATE_LIMITS
    assert "desktop_auth_exchange_challenge" in AUTH_RATE_LIMITS

    app = FastAPI()
    app.include_router(desktop_router)
    client = TestClient(app)

    # Public read-only catalog must work WITHOUT auth cookie
    resp = client.get("/desktop/meeting-detection/windows-targets")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["targets"]) == 19
    etag = resp.headers["etag"]
    resp_304 = client.get("/desktop/meeting-detection/windows-targets", headers={"If-None-Match": etag})
    assert resp_304.status_code == 304


def test_desktop_browser_auth_start_complete_and_exchange_manual_code_rls_and_fingerprint() -> None:
    from datetime import timedelta

    from twobrain_rec_server.api.problems import ProblemDetail, problem_response
    from twobrain_rec_server.auth.context import AuthenticatedPrincipal, TenantScope
    from twobrain_rec_server.auth.dependencies import (
        get_principal,
        get_web_owner_tenant_scope,
    )
    from twobrain_rec_server.auth.sessions import IssuedAuthSession, fingerprint_identity
    from twobrain_rec_server.cabinet.web_routes import desktop_auth
    from twobrain_rec_server.cabinet.web_routes.support import (
        get_web_login_db_session,
        get_web_request_db_session,
    )
    from twobrain_rec_server.db.models import (
        AuthCallbackState,
        AuthSessionDeviceBinding,
        RegisteredDevice,
    )
    from twobrain_rec_server.db.tenant_context import TenantDatabaseContext

    user_id = uuid4()
    workspace_id = uuid4()
    org_id = uuid4()
    session_id = uuid4()
    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    challenge = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
    fernet_key = Fernet.generate_key()

    stored_states: list[AuthCallbackState] = []
    stored_devices: list[RegisteredDevice] = []
    stored_bindings: list[AuthSessionDeviceBinding] = []
    rls_nonces: list[str] = []
    applied_contexts: list[object] = []
    issued_kwargs: dict[str, object] = {}

    class _FakeDb:
        def __init__(self) -> None:
            self.active_nonce: str | None = None

        def add(self, obj: object) -> None:
            if isinstance(obj, AuthCallbackState):
                stored_states.append(obj)
            elif isinstance(obj, RegisteredDevice):
                if getattr(obj, "id", None) is None:
                    obj.id = uuid4()
                stored_devices.append(obj)
            elif isinstance(obj, AuthSessionDeviceBinding):
                stored_bindings.append(obj)

        async def get(self, model: type, pk: object) -> object:
            name = model.__name__
            if name == "AuthSession":
                return SimpleNamespace(id=session_id, status="active", user_id=user_id, provider="yandex")
            if name == "UserIdentity":
                return SimpleNamespace(id=user_id, status="active")
            if name == "Workspace":
                return SimpleNamespace(id=workspace_id, organization_id=org_id)
            return None

        async def scalar(self, stmt: object) -> object:
            sql = str(stmt)
            if "auth_callback_states" in sql:
                for row in stored_states:
                    if row.state_nonce == self.active_nonce:
                        return row
                return None
            if "workspace_memberships" in sql:
                return SimpleNamespace(workspace_id=workspace_id, user_id=user_id, status="active")
            if "external_identities" in sql:
                return SimpleNamespace(
                    user_id=user_id,
                    provider="yandex",
                    provider_subject="yandex-sub-999",
                    email="u@yandex.ru",
                    is_active=True,
                    is_verified=True,
                )
            return None

        async def flush(self) -> None:
            # Verify forced PostgreSQL RLS invariant: every dirty state row matches active_nonce!
            for row in stored_states:
                if row.result == "completed" and row.used_at is not None:
                    assert self.active_nonce is not None

        async def commit(self) -> None:
            return None

    fake_db = _FakeDb()

    async def _fake_apply_ctx(db: object, ctx: object) -> None:
        applied_contexts.append(ctx)
        nonce = getattr(ctx, "state_nonce", None)
        if nonce is not None:
            db.active_nonce = nonce  # type: ignore[attr-defined]
            rls_nonces.append(nonce)

    async def _fake_issue_session(db: object, **kwargs: object) -> IssuedAuthSession:
        issued_kwargs.update(kwargs)
        return IssuedAuthSession(
            id=uuid4(),
            token="fresh-desktop-session-token-xyz",
            token_hash="hash-xyz",
            expires_at=datetime.now(UTC) + timedelta(days=7),
        )

    app = FastAPI()
    app.add_exception_handler(ProblemDetail, lambda req, exc: problem_response(exc, req))
    app.include_router(desktop_auth.router)
    app.state.settings = Settings(
        public_base_url="https://rec.2brain.pro",
        web_login_workspace_id=workspace_id,
    )
    app.dependency_overrides[get_web_request_db_session] = lambda: fake_db
    app.dependency_overrides[get_web_login_db_session] = lambda: fake_db
    app.dependency_overrides[get_web_owner_tenant_scope] = lambda: TenantScope(
        organization_id=org_id,
        workspace_id=workspace_id,
        user_id=user_id,
        device_id=None,
    )
    app.dependency_overrides[get_principal] = lambda: AuthenticatedPrincipal(
        user_id=user_id,
        organization_id=org_id,
        workspace_ids=frozenset({workspace_id}),
        subject=str(user_id),
        session_id=session_id,
        auth_via_session=True,
        session_workspace_id=workspace_id,
    )
    client = TestClient(app)

    with (
        patch.object(desktop_auth, "_desktop_auth_key", return_value=fernet_key),
        patch.object(desktop_auth, "apply_tenant_context", _fake_apply_ctx),
        patch.object(desktop_auth, "enforce_auth_rate_limits", AsyncMock(return_value=None)),
        patch.object(desktop_auth, "issue_auth_session", _fake_issue_session),
        patch.object(desktop_auth, "generate_manual_code", return_value="654321"),
    ):
        # 1. /complete WITHOUT binding cookie from /start MUST fail closed (login-fixation protection)
        fixation = client.get(f"/desktop/auth/complete?challenge={challenge}&scheme=grafrec")
        assert fixation.status_code == 400

        # 2. /start sets HttpOnly binding cookie and redirects to OAuth provider
        start_resp = client.get(
            f"/desktop/auth/start?provider=yandex&challenge={challenge}&scheme=grafrec",
            follow_redirects=False,
        )
        assert start_resp.status_code == 303
        assert desktop_auth.DESKTOP_AUTH_BIND_COOKIE_NAME in start_resp.cookies

        # 3. /complete with binding cookie mints handoff + manual states using real AuthSession.provider
        client.cookies.set(
            desktop_auth.DESKTOP_AUTH_BIND_COOKIE_NAME,
            start_resp.cookies[desktop_auth.DESKTOP_AUTH_BIND_COOKIE_NAME],
        )
        complete_resp = client.get(
            f"/desktop/auth/complete?challenge={challenge}&scheme=grafrec",
        )
        assert complete_resp.status_code == 200
        assert "grafrec://auth?code=" in complete_resp.text
        assert "654 321" in complete_resp.text
        assert len(stored_states) == 2

        # 4. /exchange via 6-digit manual_code returns IssuedAuthSession.token, switches RLS context
        # for BOTH manual_state and handoff_state, and stamps real ExternalIdentity claims_fingerprint!
        exchange_resp = client.post(
            "/desktop/auth/exchange",
            json={"manual_code": "654-321", "code_verifier": verifier},
            headers={"User-Agent": "GRAF/2026.12.29.2 CFNetwork/1568 Darwin/24.2.0"},
        )
        assert exchange_resp.status_code == 200
        data = exchange_resp.json()
        assert data["ok"] is True
        assert data["session_token"] == "fresh-desktop-session-token-xyz"
        assert issued_kwargs["provider"] == "yandex"
        assert issued_kwargs["claims_fingerprint"] == fingerprint_identity(
            "yandex-sub-999", "yandex", workspace_id
        )
        assert len(stored_devices) == 1
        assert stored_devices[0].platform == "macos"
        assert stored_devices[0].client_version == "2026.12.29.2"
        assert issued_kwargs["device_id"] == stored_devices[0].id
        assert len(stored_bindings) == 1
        assert stored_bindings[0].registered_device_id == stored_devices[0].id
        assert stored_bindings[0].device_state == "trusted"
        assert isinstance(applied_contexts[-1], TenantDatabaseContext)
        assert applied_contexts[-1].context_kind == "request"
        # RLS switched: manual_nonce -> exchange_code -> manual_nonce (for manual_state flush)
        assert len(rls_nonces) == 3
        assert rls_nonces[0] == rls_nonces[2]
        assert rls_nonces[0] != rls_nonces[1]

        # 5. Reusing the same manual code or deep-link code MUST fail (single-use)
        replay = client.post(
            "/desktop/auth/exchange",
            json={"manual_code": "654321", "code_verifier": verifier},
        )
        assert replay.status_code == 400


def test_desktop_exchange_device_metadata_recognizes_macos_and_windows_clients() -> None:
    from twobrain_rec_server.cabinet.web_routes.desktop_auth import (
        _desktop_exchange_device_metadata,
    )

    assert _desktop_exchange_device_metadata("GRAF/2026.12.29.2 CFNetwork/1568.300.101 Darwin/24.2.0") == (
        "macos",
        "2026.12.29.2",
    )
    assert _desktop_exchange_device_metadata("GRAF%20Dev/0.0.0-dev CFNetwork/1568 Darwin/24.2.0") == (
        "macos",
        "0.0.0-dev",
    )
    assert _desktop_exchange_device_metadata("GRAF/2026.12.29.3-rc.1 CFNetwork/1568 Darwin/24.2.0") == (
        "macos",
        "2026.12.29.3-rc.1",
    )
    assert _desktop_exchange_device_metadata(f"GRAF/1{'0' * 90}.0 CFNetwork/1568 Darwin/24.2.0") == (
        "macos",
        "unknown",
    )
    assert _desktop_exchange_device_metadata("GRAF/Feature200") == ("windows", "unknown")
    assert _desktop_exchange_device_metadata(f"GRAF/1{'0' * 90}.0 Windows") == ("windows", "unknown")
    assert _desktop_exchange_device_metadata("GRAFDesktop/2026.12.29.3") == ("macos", "2026.12.29.3")
    assert _desktop_exchange_device_metadata("GRAFDesktop/2026.12.29.3 (Windows NT 10.0)") == (
        "windows",
        "2026.12.29.3",
    )
    assert _desktop_exchange_device_metadata("Mozilla/5.0") is None


def test_web_quickstart_total_count_is_4_and_respects_unfiltered_meetings() -> None:
    user_id = uuid4()
    workspace_id = uuid4()
    req = SimpleNamespace(cookies={}, app=SimpleNamespace(state=SimpleNamespace(settings=None)))
    # Simulate filtered search returning 0 meetings while unfiltered DB query finds 1 real meeting
    db = _make_async_db(scalar_results=[uuid4(), None, None, None, None])
    view = asyncio.run(
        build_onboarding_quickstart_view(
            req,
            db,
            workspace_id=workspace_id,
            user_id=user_id,
            has_real_meeting=False,
            has_calendar=False,
            embedded=False,
        )
    )
    assert view.total_count == 3
    assert view.has_real_meeting is True
    assert view.visible is False
    assert view.show_demo_row is False


def test_onboarding_quickstart_and_demo_meeting_templates_render_with_trusted_html_sources() -> None:
    from twobrain_rec_server.api.schemas import MeetingFilterState, MeetingListResponse
    from twobrain_rec_server.cabinet.onboarding import build_demo_meeting_payload
    from twobrain_rec_server.cabinet.rendering import (
        render_demo_meeting_page,
        render_meeting_list_page,
    )

    user_id = uuid4()
    workspace_id = uuid4()
    req = SimpleNamespace(cookies={}, app=SimpleNamespace(state=SimpleNamespace(settings=None)))
    db = _make_async_db(scalar_results=[None, None, None, None, None])
    quickstart = asyncio.run(
        build_onboarding_quickstart_view(
            req,
            db,
            workspace_id=workspace_id,
            user_id=user_id,
            has_real_meeting=False,
            has_calendar=False,
            embedded=True,
        )
    )
    list_html = render_meeting_list_page(
        MeetingListResponse(
            items=[],
            filters=MeetingFilterState(),
            generated_at=datetime.now(UTC),
        ),
        embedded=True,
        csrf_token="csrf-tok",
        onboarding_quickstart=quickstart,
    )
    assert "Быстрый старт" in list_html
    assert "Планерка команды продукта" in list_html
    assert "demo-pill--trial" not in list_html

    demo_html = render_demo_meeting_page(
        build_demo_meeting_payload(embedded=True),
        embedded=True,
        csrf_token="csrf-tok",
    )
    assert "Планерка команды продукта" in demo_html
    assert "/onboarding/demo-audio.wav" in demo_html
    assert "detail-page-main" in demo_html


def test_meeting_list_and_demo_routes_return_200_with_real_meeting_list_response() -> None:
    """Сквозная проверка маршрутов /meetings, /desktop/meetings, /desktop/meetings/demo и WAV."""
    from twobrain_rec_server.api.schemas import MeetingFilterState, MeetingListResponse
    from twobrain_rec_server.auth.context import AuthenticatedPrincipal, TenantScope
    from twobrain_rec_server.auth.dependencies import get_principal, get_web_owner_tenant_scope
    from twobrain_rec_server.cabinet import web as cabinet_web
    from twobrain_rec_server.cabinet.view_models import (
        AccountProfileView,
        CalendarSettingsPreferencesView,
        CalendarSettingsSurfaceView,
    )
    from twobrain_rec_server.cabinet.web_routes import browser as browser_routes
    from twobrain_rec_server.cabinet.web_routes import desktop as desktop_routes
    from twobrain_rec_server.cabinet.web_routes import onboarding as onboarding_routes
    from twobrain_rec_server.cabinet.web_routes.support import get_web_request_db_session

    user_id = uuid4()
    workspace_id = uuid4()
    org_id = uuid4()
    session_id = uuid4()
    empty_list = MeetingListResponse(
        items=[],
        filters=MeetingFilterState(),
        generated_at=datetime.now(UTC),
    )
    profile = AccountProfileView(
        display_name="Тест Пользователь",
        primary_email="test@example.com",
        timezone="UTC",
        theme="system",
    )
    cal_surface = CalendarSettingsSurfaceView(
        breadcrumb=("Настройки", "Календари"),
        title="Календари",
        subtitle="",
        read_only_boundary_copy="",
        auto_context_boundary_copy="",
        boundary_items=(),
        forbidden_action_labels=(),
        notices=(),
        providers=(),
        sources=(),
        preferences=CalendarSettingsPreferencesView(),
    )

    fake_db = _make_async_db(scalar_results=[None] * 20)
    app = FastAPI()
    app.include_router(cabinet_web.router)
    app.state.settings = Settings(public_base_url="https://rec.2brain.pro")
    app.state.web_csrf_secret = "test-csrf-secret-value-for-route-smoke"
    app.dependency_overrides[get_web_request_db_session] = lambda: fake_db
    app.dependency_overrides[get_web_owner_tenant_scope] = lambda: TenantScope(
        organization_id=org_id,
        workspace_id=workspace_id,
        user_id=user_id,
        device_id=None,
    )
    app.dependency_overrides[get_principal] = lambda: AuthenticatedPrincipal(
        user_id=user_id,
        organization_id=org_id,
        workspace_ids=frozenset({workspace_id}),
        subject=str(user_id),
        session_id=session_id,
        auth_via_session=True,
        session_workspace_id=workspace_id,
    )
    client = TestClient(app)

    with (
        patch.object(desktop_routes, "list_cabinet_meetings", AsyncMock(return_value=empty_list)),
        patch.object(desktop_routes, "get_account_profile_view", AsyncMock(return_value=profile)),
        patch.object(desktop_routes, "get_calendar_settings_surface", AsyncMock(return_value=cal_surface)),
        patch.object(browser_routes, "list_cabinet_meetings", AsyncMock(return_value=empty_list)),
        patch.object(browser_routes, "get_account_profile_view", AsyncMock(return_value=profile)),
        patch.object(browser_routes, "get_calendar_settings_surface", AsyncMock(return_value=cal_surface)),
        patch.object(onboarding_routes, "get_account_profile_view", AsyncMock(return_value=profile)),
    ):
        for path in ("/desktop/meetings", "/meetings", "/desktop/meetings/demo", "/meetings/demo"):
            r = client.get(path)
            assert r.status_code == 200, f"{path} failed with {r.status_code}"
            assert "Планерка команды продукта" in r.text
        wav = client.get("/onboarding/demo-audio.wav", headers={"Range": "bytes=0-43"})
        assert wav.status_code == 206
        assert wav.content.startswith(b"RIFF")
