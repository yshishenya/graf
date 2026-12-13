from __future__ import annotations

import asyncio
import re
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from tests.contract.test_ingest_openapi_contract import auth_headers
from tests.fakes.auth_contexts import DEVICE_ID, USER_ID, WORKSPACE_ID
from tests.fixtures.admin import (
    DEFAULT_MEMBER_USER_ID,
    seed_default_workspace_admin_roles,
)
from tests.fixtures.cabinet import seed_cabinet_meetings
from twobrain_rec_server.auth import email_delivery
from twobrain_rec_server.auth.csrf import issue_csrf_token
from twobrain_rec_server.auth.dependencies import AUTH_SESSION_COOKIE_NAME
from twobrain_rec_server.auth.sessions import hash_token
from twobrain_rec_server.db.models import (
    AuthSession,
    AuthSessionDeviceBinding,
    MeetingDetectionCandidate,
    WorkspaceInvitation,
    WorkspaceMembership,
)

SESSION_TOKEN = "admin-web-forms-session-token"
MEMBERSHIP_URL = "/admin/users/{}/membership"


async def _seed_roles(client) -> None:
    async with client.app_state["sessionmaker"]() as db:
        await seed_default_workspace_admin_roles(db)


async def _seed_owner_session(client) -> AuthSession:
    async with client.app_state["sessionmaker"]() as db:
        session = AuthSession(
            id=uuid4(),
            user_id=USER_ID,
            workspace_id=WORKSPACE_ID,
            device_id=DEVICE_ID,
            provider="admin_web_forms_test",
            session_token_hash=hash_token(SESSION_TOKEN),
            status="active",
            issued_at=datetime.now(UTC) - timedelta(minutes=1),
            expires_at=datetime.now(UTC) + timedelta(minutes=30),
            claims_fingerprint="admin-web-forms",
        )
        db.add(session)
        await db.flush()
        db.add(
            AuthSessionDeviceBinding(
                auth_session_id=session.id,
                registered_device_id=DEVICE_ID,
                device_state="trusted",
            )
        )
        await db.commit()
        return session


async def _seed_candidate(client) -> UUID:
    async with client.app_state["sessionmaker"]() as db:
        candidate = MeetingDetectionCandidate(
            workspace_id=WORKSPACE_ID,
            platform="macos",
            state="new",
            bundle_id="ru.example.vks",
            display_name="Example VKS",
            candidate_score=6,
            candidate_reasons_json=["stable_mic_duration", "vks_name_token"],
        )
        db.add(candidate)
        await db.commit()
        return candidate.id


async def _membership_status(client, user_id: UUID) -> tuple[str, str]:
    async with client.app_state["sessionmaker"]() as db:
        membership = await db.get(
            WorkspaceMembership, {"workspace_id": WORKSPACE_ID, "user_id": user_id}
        )
        assert membership is not None
        return membership.role, membership.status


async def _invitation(client, contact: str) -> WorkspaceInvitation:
    async with client.app_state["sessionmaker"]() as db:
        invitation = await db.scalar(
            select(WorkspaceInvitation).where(WorkspaceInvitation.target_contact == contact)
        )
        assert invitation is not None
        return invitation


def _session_csrf(client) -> str:
    session = client.portal.call(_seed_owner_session, client)
    client.cookies.set(AUTH_SESSION_COOKIE_NAME, SESSION_TOKEN)
    return issue_csrf_token(session_id=session.id, secret=str(client.app.state.web_csrf_secret))


def _follow(client, response) -> str:
    """Open the page a form redirected to, the way a browser does."""
    assert response.status_code == 303, response.text
    page = client.get(response.headers["location"], headers=auth_headers())
    assert page.status_code == 200
    return page.text


# B1: the "Save" form on the user card must not crash.
def test_membership_form_changes_status_of_path_user(client) -> None:
    asyncio.run(_seed_roles(client))

    response = client.post(
        MEMBERSHIP_URL.format(DEFAULT_MEMBER_USER_ID),
        headers=auth_headers(),
        data={"status": "blocked", "reason_code": "policy_violation", "confirm": "true"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"].startswith(f"/admin/users/{DEFAULT_MEMBER_USER_ID}")
    assert asyncio.run(_membership_status(client, DEFAULT_MEMBER_USER_ID)) == ("member", "blocked")


# B2: "not a meeting app" and "check" forms carry the CSRF token and pass with it.
def test_meeting_detection_forms_carry_csrf_token_and_post_passes(client) -> None:
    candidate_id = asyncio.run(_seed_candidate(client))
    csrf = _session_csrf(client)

    page = client.get("/admin/meeting-detection")

    assert page.status_code == 200
    forms = re.findall(
        r'<form[^>]*action="/admin/meeting-detection/candidates/[^"]+"[^>]*>(.*?)</form>',
        page.text,
        flags=re.S,
    )
    assert len(forms) == 2
    for form in forms:
        assert 'name="csrf_token"' in form
    token = re.search(r'name="csrf_token" value="([^"]+)"', page.text)
    assert token is not None and token.group(1)

    without_token = client.post(
        f"/admin/meeting-detection/candidates/{candidate_id}/request-validation",
        data={"validation_kind": "runtime"},
        follow_redirects=False,
    )
    assert without_token.status_code == 403

    with_token = client.post(
        f"/admin/meeting-detection/candidates/{candidate_id}/request-validation",
        data={"validation_kind": "runtime", "csrf_token": csrf},
        follow_redirects=False,
    )
    assert with_token.status_code == 303
    assert "notice=candidate_validation" in with_token.headers["location"]


# B20 + B8: Russian names, a confirmation for the permanent exclusion.
def test_meeting_detection_page_is_russian_and_non_target_needs_confirmation(client) -> None:
    candidate_id = asyncio.run(_seed_candidate(client))

    page = client.get("/admin/meeting-detection", headers=auth_headers())

    assert page.status_code == 200
    for text in (
        "Это не программа для встреч",
        "Запросить проверку",
        "Долго работает с микрофоном",
        "Идентификатор приложения",
        "Версии списка программ",
    ):
        assert text in page.text
    for raw in (
        "Health rows",
        "Registry",
        "Bundle",
        "Score",
        ">Unknown<",
        ">n/a<",
        "stable_mic_duration",
    ):
        assert raw not in page.text

    without_confirm = client.post(
        f"/admin/meeting-detection/candidates/{candidate_id}/mark-non-target",
        headers=auth_headers(),
        data={"reason_code": "admin_marked_non_target"},
        follow_redirects=False,
    )
    assert without_confirm.status_code == 303
    assert "error=confirm_required" in without_confirm.headers["location"]
    assert "Понимаю последствия" in _follow(client, without_confirm)

    confirmed = client.post(
        f"/admin/meeting-detection/candidates/{candidate_id}/mark-non-target",
        headers=auth_headers(),
        data={"reason_code": "admin_marked_non_target", "confirm": "true"},
        follow_redirects=False,
    )
    assert "notice=candidate_non_target" in confirmed.headers["location"]
    assert "Не программа для встреч" in _follow(client, confirmed)


# B6 + B9 + B17: page title, role label, current page, way back to the cabinet.
def test_pages_share_role_label_current_page_and_cabinet_link(client) -> None:
    for path in (
        "/admin",
        "/admin/users",
        "/admin/files",
        "/admin/balance",
        "/admin/metrics",
        "/admin/audit",
        "/admin/meeting-detection",
    ):
        response = client.get(path, headers=auth_headers())
        assert response.status_code == 200, path
        assert "роль: Владелец" in response.text, path
        assert "роль: owner" not in response.text, path
        assert response.text.count('aria-current="page"') == 1, path
        assert 'href="/meetings">В кабинет</a>' in response.text, path


# A way out of the admin: the same protected sign-out form as in the cabinet.
def test_every_admin_page_has_a_protected_sign_out_form(client) -> None:
    _session_csrf(client)

    for path in ("/admin", "/admin/users", "/admin/files", "/admin/balance", "/admin/audit"):
        page = client.get(path)
        assert page.status_code == 200, path
        logout = re.search(r'<form class="admin-nav__logout"([^>]*)>(.*?)</form>', page.text, re.S)
        assert logout is not None, path
        assert 'method="post"' in logout.group(1) and 'action="/logout"' in logout.group(1), path
        assert re.search(r'name="csrf_token" value="[^"]+"', logout.group(2)), path
        assert ">Выйти</button>" in logout.group(2), path


def test_error_pages_use_their_own_title_and_offer_a_way_back(client) -> None:
    seeds = seed_cabinet_meetings(client)

    unconfirmed = client.post(
        f"/admin/files/{seeds.ready_id}/deletion-requests",
        headers=auth_headers(),
        data={"reason_code": "user_request"},
        follow_redirects=False,
    )

    assert unconfirmed.status_code == 422
    assert "<h1>Подтвердите удаление</h1>" in unconfirmed.text
    assert "Нет доступа" not in unconfirmed.text
    assert f'href="/admin/files/{seeds.ready_id}"' in unconfirmed.text
    assert "Назад к встрече" in unconfirmed.text
    assert 'href="/meetings">В кабинет</a>' in unconfirmed.text
    assert 'aria-current="page"' in unconfirmed.text

    missing = client.get(f"/admin/files/{uuid4()}", headers=auth_headers())
    assert missing.status_code == 404
    assert "<h1>Файл не найден</h1>" in missing.text
    assert "К списку файлов" in missing.text


# Empty filters are what a browser really sends; they must not turn into 422.
def test_filter_forms_accept_empty_fields(client) -> None:
    files = client.get(
        "/admin/files?search=&owner_user_id=&type=&date_from=&date_to=&processing_state="
        "&deletion_state=&min_size=&min_duration=",
        headers=auth_headers(),
    )
    audit = client.get(
        "/admin/audit?date_from=&date_to=&user_id=&action=&object_kind=&outcome=",
        headers=auth_headers(),
    )

    users = client.get(
        "/admin/users?search=&role=&status=&invitation_status=", headers=auth_headers()
    )
    balance = client.get("/admin/balance?date_from=&date_to=", headers=auth_headers())
    metrics = client.get("/admin/metrics?family=&date_from=&date_to=", headers=auth_headers())

    assert files.status_code == 200
    assert audit.status_code == 200
    assert users.status_code == 200
    assert balance.status_code == 200
    assert metrics.status_code == 200


def test_filter_forms_explain_wrong_values_instead_of_json(client) -> None:
    for path, back in (
        ("/admin/files?date_from=not-a-date", "/admin/files"),
        ("/admin/files?min_size=-5", "/admin/files"),
        ("/admin/audit?user_id=not-a-uuid", "/admin/audit"),
        ("/admin/users?role=emperor", "/admin/users"),
        ("/admin/metrics?family=weather", "/admin/metrics"),
    ):
        response = client.get(path, headers=auth_headers())
        assert response.status_code == 422, path
        assert "<h1>Неверное значение фильтра</h1>" in response.text
        assert f'href="{back}">Сбросить фильтры</a>' in response.text


# B4 + B5: confirmation and visible result for dangerous membership changes.
def test_user_card_has_separate_confirmed_actions_and_explains_owner_payments(client) -> None:
    asyncio.run(_seed_roles(client))

    owner_page = client.get(f"/admin/users/{USER_ID}", headers=auth_headers())
    member_page = client.get(f"/admin/users/{DEFAULT_MEMBER_USER_ID}", headers=auth_headers())

    assert owner_page.status_code == member_page.status_code == 200
    for page in (owner_page, member_page):
        for text in ("Заблокировать", "Отозвать доступ", "Сменить роль", "Понимаю последствия"):
            assert text in page.text
        assert "policy_violation" not in page.text.replace('value="policy_violation"', "")
    assert "повторяющиеся платежи" in owner_page.text
    assert "повторяющиеся платежи" not in member_page.text


def test_membership_form_requires_confirmation_and_shows_result_messages(client) -> None:
    asyncio.run(_seed_roles(client))
    url = MEMBERSHIP_URL.format(DEFAULT_MEMBER_USER_ID)

    unconfirmed = client.post(
        url, headers=auth_headers(), data={"status": "blocked"}, follow_redirects=False
    )
    assert "error=confirm_required" in unconfirmed.headers["location"]
    assert asyncio.run(_membership_status(client, DEFAULT_MEMBER_USER_ID)) == ("member", "active")
    assert "Понимаю последствия" in _follow(client, unconfirmed)

    saved = client.post(
        url,
        headers=auth_headers(),
        data={"status": "blocked", "reason_code": "policy_violation", "confirm": "true"},
        follow_redirects=False,
    )
    assert "notice=membership_updated" in saved.headers["location"]
    assert "Изменения сохранены." in _follow(client, saved)

    unchanged = client.post(url, headers=auth_headers(), data={}, follow_redirects=False)
    assert "notice=membership_unchanged" in unchanged.headers["location"]


@pytest.mark.parametrize(
    "form",
    [
        {"status": "revoked"},
        {"status": "inactive"},
        {"role": "admin"},
        {"role": "member", "status": "blocked"},
    ],
)
def test_every_dangerous_membership_change_needs_server_side_confirmation(client, form) -> None:
    asyncio.run(_seed_roles(client))
    before = asyncio.run(_membership_status(client, DEFAULT_MEMBER_USER_ID))

    response = client.post(
        MEMBERSHIP_URL.format(DEFAULT_MEMBER_USER_ID),
        headers=auth_headers(),
        data=form,
        follow_redirects=False,
    )

    assert "error=confirm_required" in response.headers["location"]
    assert asyncio.run(_membership_status(client, DEFAULT_MEMBER_USER_ID)) == before


def test_last_owner_error_is_a_russian_message_not_json(client) -> None:
    response = client.post(
        MEMBERSHIP_URL.format(USER_ID),
        headers=auth_headers(),
        data={"role": "admin", "confirm": "true"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert "error=last_owner_protection" in response.headers["location"]
    page = _follow(client, response)
    assert "последнего активного владельца" in page
    assert 'role="alert"' in page
    assert "problem+json" not in page


# B5 + B15 + B16: invitations.
def test_invitation_form_lists_providers_warns_about_owner_and_reports_result(client) -> None:
    page = client.get("/admin/users", headers=auth_headers())
    assert page.status_code == 200
    for provider in ("Почта", "Яндекс", "ВКонтакте", "Любой способ входа"):
        assert provider in page.text
    assert 'name="target_provider"' in page.text and 'type="text" maxlength="64"' not in page.text
    assert "полный контроль, включая оплату" in page.text

    owner_without_confirm = client.post(
        "/admin/invitations",
        headers=auth_headers(),
        data={"target_contact": "boss@example.test", "invited_role": "owner"},
        follow_redirects=False,
    )
    assert "error=confirm_required" in owner_without_confirm.headers["location"]

    created = client.post(
        "/admin/invitations",
        headers=auth_headers(),
        data={
            "target_contact": "new.person@example.test",
            "invited_role": "member",
            "target_provider": "email",
        },
        follow_redirects=False,
    )
    assert "notice=invitation_created" in created.headers["location"]
    assert "Приглашение создано." in _follow(client, created)

    duplicate = client.post(
        "/admin/invitations",
        headers=auth_headers(),
        data={"target_contact": "new.person@example.test", "invited_role": "member"},
        follow_redirects=False,
    )
    assert "error=invitation_duplicate_active" in duplicate.headers["location"]
    assert "уже есть действующее приглашение" in _follow(client, duplicate)

    bad_provider = client.post(
        "/admin/invitations",
        headers=auth_headers(),
        data={"target_contact": "x@example.test", "target_provider": "faxx"},
        follow_redirects=False,
    )
    assert "error=status_422" in bad_provider.headers["location"]


def test_invitation_list_offers_resend_for_email_and_confirmed_revoke(client, monkeypatch) -> None:
    sent: list[str] = []

    async def fake_send(*, settings, recipient_email) -> None:
        sent.append(recipient_email)

    monkeypatch.setattr(email_delivery, "send_workspace_invitation_review_notice", fake_send)
    for contact in ("mail.person@example.test", "+79990001122"):
        client.post(
            "/admin/invitations",
            headers=auth_headers(),
            data={"target_contact": contact, "invited_role": "member"},
            follow_redirects=False,
        )

    page = client.get("/admin/users", headers=auth_headers())
    mail = asyncio.run(_invitation(client, "mail.person@example.test"))
    phone = asyncio.run(_invitation(client, "+79990001122"))
    assert f'action="/admin/invitations/{mail.id}/resend"' in page.text
    assert f'action="/admin/invitations/{phone.id}/resend"' not in page.text
    assert f'action="/admin/invitations/{mail.id}/revoke"' in page.text

    resent = client.post(
        f"/admin/invitations/{mail.id}/resend", headers=auth_headers(), follow_redirects=False
    )
    assert "notice=invitation_resent" in resent.headers["location"]
    assert sent == ["mail.person@example.test"]
    assert "Приглашение продлено" in _follow(client, resent)

    cannot_resend = client.post(
        f"/admin/invitations/{phone.id}/resend", headers=auth_headers(), follow_redirects=False
    )
    assert "error=invitation_resend_unavailable" in cannot_resend.headers["location"]
    assert "только приглашение на почту" in _follow(client, cannot_resend)

    unconfirmed = client.post(
        f"/admin/invitations/{mail.id}/revoke",
        headers=auth_headers(),
        data={"reason_code": "admin_revoke"},
        follow_redirects=False,
    )
    assert "error=confirm_required" in unconfirmed.headers["location"]
    assert asyncio.run(_invitation(client, "mail.person@example.test")).status == "pending"

    revoked = client.post(
        f"/admin/invitations/{mail.id}/revoke",
        headers=auth_headers(),
        data={"reason_code": "admin_revoke", "confirm": "true"},
        follow_redirects=False,
    )
    assert "notice=invitation_revoked" in revoked.headers["location"]
    assert asyncio.run(_invitation(client, "mail.person@example.test")).status == "revoked"


# B7 + B8 + B13 + B14: meeting card.
def test_file_card_has_danger_zone_russian_labels_and_readable_numbers(client) -> None:
    seeds = seed_cabinet_meetings(client)

    page = client.get(f"/admin/files/{seeds.ready_id}", headers=auth_headers())

    assert page.status_code == 200
    assert "admin-panel--danger" in page.text
    assert "будет удалена без возможности восстановления" in page.text
    danger_zone = page.text.split("admin-panel--danger", 1)[1]
    assert "Проектный синк" in danger_zone
    assert "владелец: Test User" in danger_zone
    assert "размер: " in danger_zone
    assert "Test User" in page.text
    assert "Удалить встречу" in page.text
    assert "Запросить удаление" not in page.text
    for raw in (
        ">user_request<",
        ">retention_expired<",
        "Длительность, сек",
        "Размер, байт",
        "Открыть review",
        "Создать export",
        "processed<",
    ):
        assert raw not in page.text
    for russian in ("По просьбе пользователя", "Истек срок хранения", "Готово"):
        assert russian in page.text


def test_file_actions_report_the_result_on_the_page(client) -> None:
    seeds = seed_cabinet_meetings(client)

    deleted = client.post(
        f"/admin/files/{seeds.ready_id}/deletion-requests",
        headers=auth_headers(),
        data={"confirm": "true", "reason_code": "user_request"},
        follow_redirects=False,
    )

    assert "notice=deletion_requested" in deleted.headers["location"]
    assert "Удаление встречи запрошено." in _follow(client, deleted)


def test_files_page_shows_names_counts_empty_state_and_reset(client) -> None:
    seed_cabinet_meetings(client)

    page = client.get("/admin/files", headers=auth_headers())
    empty = client.get("/admin/files?search=no-such-meeting-anywhere", headers=auth_headers())
    swapped = client.get(
        "/admin/files?date_from=2026-02-01&date_to=2026-01-01", headers=auth_headers()
    )

    assert page.status_code == empty.status_code == swapped.status_code == 200
    assert re.search(r"Показано \d+ из \d+", page.text)
    assert f'href="/admin/users/{USER_ID}">Test User</a>' in page.text
    assert 'href="/admin/files">Сбросить</a>' in page.text
    assert '<select name="processing_state">' in page.text
    assert "Идет обработка" in page.text
    assert "Ничего не найдено." in empty.text
    assert "позже даты" in swapped.text
    assert 'scope="col"' in page.text and "<caption" in page.text


# B10 + B8: the audit journal says who did what, to what and why.
def test_audit_journal_shows_who_what_and_reason_with_list_filters(client) -> None:
    asyncio.run(_seed_roles(client))
    client.post(
        MEMBERSHIP_URL.format(DEFAULT_MEMBER_USER_ID),
        headers=auth_headers(),
        data={"status": "blocked", "reason_code": "policy_violation", "confirm": "true"},
        follow_redirects=False,
    )

    page = client.get("/admin/audit", headers=auth_headers())

    assert page.status_code == 200
    for column in ("Кто", "Над чем", "Причина"):
        assert f'<th scope="col">{column}</th>' in page.text
    assert f'href="/admin/users/{USER_ID}">Test User</a>' in page.text
    assert f'href="/admin/users/{DEFAULT_MEMBER_USER_ID}">Workspace Member</a>' in page.text
    assert "Изменены роль или статус пользователя" in page.text
    assert "Нарушение правил" in page.text
    assert "Выполнено" in page.text
    for name in ("user_id", "action", "object_kind", "outcome"):
        assert f'<select name="{name}">' in page.text
    assert "membership_updated" not in page.text.replace('value="membership_updated"', "")
    assert re.search(r"Показано \d+ из \d+", page.text)
    assert 'href="/admin/audit">Сбросить</a>' in page.text


def test_balance_and_metrics_pages_use_units_names_and_russian_labels(client) -> None:
    balance = client.get("/admin/balance", headers=auth_headers())
    metrics = client.get("/admin/metrics", headers=auth_headers())
    overview = client.get("/admin", headers=auth_headers())

    assert balance.status_code == metrics.status_code == overview.status_code == 200
    assert "usage rows" not in balance.text and "Хранилище, байт" not in balance.text
    assert "Лимит не настроен" in balance.text
    assert "Источник: unavailable" not in overview.text
    assert 'href="/admin/users">Все пользователи</a>' in overview.text
    for raw in ("adoption", "usage_rollup", "workspace members", "source_backed"):
        assert raw not in metrics.text.replace(f'value="{raw}"', "")
    assert "Подключение" in metrics.text


# Two filters of one kind must read their own query field (they used to share one).
def test_filters_of_the_same_kind_read_their_own_query_fields(client) -> None:
    users = client.get(
        "/admin/users?status=blocked&invitation_status=pending", headers=auth_headers()
    )
    files = client.get(
        "/admin/files?processing_state=processed&deletion_state=none", headers=auth_headers()
    )

    assert '<option value="blocked" selected>' in users.text
    assert '<option value="pending" selected>' in users.text
    assert '<option value="processed" selected>' in files.text
    assert '<option value="none" selected>' in files.text
