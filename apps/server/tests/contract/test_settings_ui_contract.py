import re
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from fastapi.routing import APIRoute

from twobrain_rec_server.cabinet.rendering import render_settings_page
from twobrain_rec_server.cabinet.view_models import (
    AccountDeviceView,
    AccountProfileView,
    AccountProviderView,
    AccountSettingsSurface,
    account_settings_surface,
)
from twobrain_rec_server.cabinet.web_routes.settings import router as settings_router
from twobrain_rec_server.db.models import ExternalIdentity


def test_settings_overview_exposes_supported_categories_in_primary_sidebar() -> None:
    browser = render_settings_page()
    embedded = render_settings_page(embedded=True)

    for page, prefix in ((browser, "/settings"), (embedded, "/desktop/settings")):
        assert "<h1>Аккаунт</h1>" in page
        assert f'href="{prefix}/recording"' in page
        assert f'href="{prefix}/summaries"' in page
        assert f'href="{prefix}/integrations/calendar"' in page
        assert f'href="{prefix}/workspace"' in page
        assert f'href="{prefix}/account"' in page
        assert page.count("data-settings-primary-nav>") == 1
        assert page.count("data-settings-primary-nav-item") == 10
        assert '<span class="cabinet-sidebar-nav__section-label">Личное</span>' in page
        assert f'<a href="{prefix}/account">Настройки</a>' not in page
        assert 'class="settings-navigation"' not in page
        assert "provider_subject" not in page
        assert "candidate_identity_subject" not in page


def test_settings_sidebar_exposes_canonical_links_and_active_state() -> None:
    expected_ids = ("meetings", "account", "referrals", "billing", "workspace", "recording", "summaries", "calendar", "notifications", "fair-use")
    expected_icons = {
        "recording": "video",
        "summaries": "transcript",
        "calendar": "calendar-days",
        "workspace": "users-round",
        "account": "settings",
        "billing": "activity",
    }
    expected_suffixes = {
        "recording": "/recording",
        "summaries": "/summaries",
        "calendar": "/integrations/calendar",
        "workspace": "/workspace",
        "account": "/account",
        "billing": "/billing",
    }

    for category in ("overview", "recording", "summaries", "workspace", "account"):
        for embedded, prefix in ((False, "/settings"), (True, "/desktop/settings")):
            page = render_settings_page(embedded=embedded, category=category)
            navigation = re.search(
                r'<nav class="cabinet-sidebar-nav cabinet-sidebar-nav--settings".*?</nav>',
                page,
                flags=re.DOTALL,
            )

            assert navigation is not None
            markup = navigation.group(0)
            assert (
                tuple(re.findall(r'data-settings-primary-nav-item="([^"]+)"', markup))
                == expected_ids
            )
            if category == "overview":
                assert markup.count('aria-current="page"') == 1
                assert 'data-settings-primary-nav-item="account"' in markup
            else:
                assert markup.count('aria-current="page"') == 1
                assert f'data-settings-primary-nav-item="{category}"' in markup
            assert "<small>" not in markup
            assert 'class="settings-navigation"' not in markup
            for category_id, suffix in expected_suffixes.items():
                expected_href = (
                    "/billing" if embedded and category_id == "billing" else prefix + suffix
                )
                assert re.search(
                    rf'<a[^>]+href="{re.escape(expected_href)}"[^>]*'
                    rf'data-settings-primary-nav-item="{category_id}"[^>]*>',
                    markup,
                ) or re.search(
                    rf'<a[^>]+data-settings-primary-nav-item="{category_id}"[^>]*'
                    rf'href="{re.escape(expected_href)}"[^>]*>',
                    markup,
                )
                assert re.search(
                    rf'data-settings-primary-nav-item="{category_id}"[^>]*>.*?'
                    rf'data-icon="{expected_icons[category_id]}"',
                    markup,
                    flags=re.DOTALL,
                )


def test_settings_css_has_reduced_motion_and_narrow_reflow_guards() -> None:
    root = Path(__file__).resolve().parents[2]
    css = (root / "src/twobrain_rec_server/cabinet/static/cabinet/cabinet.css").read_text(
        encoding="utf-8"
    )
    reduced_motion = css[css.index("@media (prefers-reduced-motion: reduce)") :].split("}", 1)[0]
    narrow = css[css.index("@media (max-width: 640px)") :]

    for property_name in ("transition-duration", "animation-duration"):
        duration = re.search(rf"{property_name}:\s*(\d*\.?\d+)ms\s*!important\s*;", reduced_motion)
        assert duration is not None
        assert 0 < float(duration.group(1)) <= 0.01
    assert "grid-template-columns: 1fr" in narrow
    desktop_reflow = css[css.index(".settings-page,") : css.index("@media (max-width: 640px)")]
    assert "overflow-x: auto" not in desktop_reflow


def test_settings_templates_use_primary_sidebar_and_single_content_column() -> None:
    root = Path(__file__).resolve().parents[2]
    css = (root / "src/twobrain_rec_server/cabinet/static/cabinet/cabinet.css").read_text(
        encoding="utf-8"
    )

    single_column_css = css[css.index(".settings-page,") : css.index(".settings-section {")]
    assert "grid-template-columns: minmax(0, 1fr)" in single_column_css
    assert "grid-column: 1" in single_column_css
    assert "gap: 0" in single_column_css
    assert "width: min(var(--settings-content-width), 100%);" in single_column_css
    assert "margin-inline: auto;" in single_column_css
    assert re.search(
        r"\.settings-page > \.settings-page__content,\s*"
        r"\.calendar-settings > \.calendar-settings__content\s*\{[^}]*margin-inline: auto;",
        single_column_css,
    )
    assert ".settings-navigation" not in css
    assert ".settings-page {\n  grid-template-columns" not in css

    for page in (
        render_settings_page(category="summaries"),
        render_settings_page(category="recording", embedded=True),
    ):
        assert page.count('aria-label="Навигация кабинета"') == 1
        assert page.count('aria-current="page"') == 1
        assert 'class="settings-page__content"' in page

    templates = root / "src/twobrain_rec_server/cabinet/templates/cabinet"
    content_templates = [*templates.glob("pages/*_content.html")]
    content_templates.extend(
        templates / fragment
        for fragment in (
            "fragments/calendar_settings.html",
            "fragments/provider_link_settings.html",
        )
    )
    for template in content_templates:
        source = template.read_text(encoding="utf-8")
        assert "components/settings_navigation.html" not in source, template
        assert "settings_ui.navigation(" not in source, template

    calendar_template = content_templates[-2].read_text(encoding="utf-8")
    provider_template = content_templates[-1].read_text(encoding="utf-8")
    assert (
        'id="calendar-settings-region" data-cabinet-fragment="calendar-settings"'
        in calendar_template
    )
    assert 'class="calendar-settings__content"' in calendar_template
    assert '<main id="cabinet-main" class="cabinet-main" tabindex="-1">' in provider_template
    assert 'class="settings-page__content"' in provider_template
    assert not (templates / "components/settings_navigation.html").exists()
    assert "settings_mode=" not in (
        root / "src/twobrain_rec_server/cabinet/rendering_shared.py"
    ).read_text(encoding="utf-8")


def test_settings_overview_keeps_navigation_primary_and_copy_compact() -> None:
    page = render_settings_page()

    assert 'data-settings-category="' not in page
    assert page.count('data-settings-primary-nav-item="') == 10
    assert 'account-notifications-title' not in page


def test_settings_overview_matches_product_reference_geometry() -> None:
    css = (Path(__file__).resolve().parents[2] / "src/twobrain_rec_server/cabinet/static/cabinet/cabinet.css").read_text()
    assert "max-width: 760px" in css
    assert "grid-template-columns: minmax(0, 1fr) 172px" in css


def test_settings_binary_controls_use_shared_switches_and_segmented_theme() -> None:
    root = Path(__file__).resolve().parents[2]
    account = render_settings_page(category="account", profile=AccountProfileView("Synthetic"))
    notifications = render_settings_page(category="notifications")

    assert 'class="theme-picker"' in account
    assert account.count('type="radio" name="theme"') == 6  # settings page + profile menu
    assert 'value="system" checked' in account
    for icon in ("sun", "moon", "laptop"):
        assert f'data-icon="{icon}"' in account
    autosave = (root / "src/twobrain_rec_server/cabinet/static/cabinet/settings-autosave.js").read_text()
    assert "document.documentElement.removeAttribute('data-theme')" in autosave

    assert notifications.count('role="switch"') == 1
    assert 'name="optional_email_enabled"' in notifications
    assert 'name="optional_in_app_enabled"' not in notifications
    assert notifications.count('class="settings-control-row"') == 1
    assert "Письма о пробном периоде, хранилище и бонусах" in notifications
    assert "Чеки, оплаты и важные уведомления аккаунта приходят всегда." in notifications
    assert "Письма с новостями и советами" not in notifications
    assert "Подсказки в GRAF" not in notifications
    assert "Новости и помощь в использовании GRAF." not in notifications
    assert "В приложении GRAF" in notifications
    assert "Результаты встреч и записи, которыми с вами поделились, сохраняются в истории без звука." not in notifications
    assert 'href="/notifications"' in notifications


def test_profile_menu_uses_semantic_disabled_actions_and_native_quit_marker() -> None:
    root = Path(__file__).resolve().parents[2]
    template = (
        root / "src/twobrain_rec_server/cabinet/templates/cabinet/components/sections.html"
    ).read_text(encoding="utf-8")
    css = (root / "src/twobrain_rec_server/cabinet/static/cabinet/cabinet.css").read_text(
        encoding="utf-8"
    )

    assert 'aria-disabled="true"' not in template
    assert 'data-graf-app-quit' in template
    assert 'data-settings-autosave' in template
    assert '.sidebar-profile-menu__item--disabled' in css
    assert '.sidebar-profile-menu__separator' in css


def test_recording_settings_keep_native_boundary_copy_compact() -> None:
    page = render_settings_page(category="recording")
    embedded_page = render_settings_page(category="recording", embedded=True)

    assert "Откройте приложение GRAF на вашем компьютере" in page
    assert "settings-boundary-list" not in page
    assert "Здесь нельзя включить запись для всех встреч" not in page
    assert "Веб-интерфейс показывает результат записи" not in page
    assert "/desktop/settings/meeting-detection" not in page
    assert 'data-sidebar-download href="/download"' in page
    assert page.count("data-sidebar-download") == 1
    assert "data-sidebar-download" not in embedded_page
    assert 'href="/desktop/settings/meeting-detection"' not in embedded_page
    assert "data-recording-settings-search" in embedded_page
    assert "запись начнется через 8 секунд" in embedded_page
    assert "data-recording-settings" in embedded_page
    assert "data-recording-settings-controls hidden" in embedded_page
    assert "data-recording-settings" not in page
    assert "Всегда" in embedded_page and "Спрашивать" in embedded_page and "Никогда" in embedded_page
    assert 'aria-live="polite"' in embedded_page

    assert "Нет приложения GRAF?" not in embedded_page
    assert 'href="/download">Скачать приложение GRAF</a>' in page


def test_settings_forms_share_dirty_state_and_one_preferences_submit_handler() -> None:
    account = render_settings_page(
        category="account",
        account_surface=AccountSettingsSurface(profile=AccountProfileView("Synthetic")),
    )
    notifications = render_settings_page(category="notifications")
    assert account.count("data-settings-autosave") == 3
    assert account.count("data-settings-inputs disabled") == 3
    assert "data-settings-form-reset" not in account
    assert ">Сохранить</button>" not in account
    # Notifications own version-conflict recovery and must have one form handler.
    assert "data-notification-settings" in notifications
    assert "data-settings-form-disable-pristine" not in notifications
    root = Path(__file__).resolve().parents[2]
    script = (root / "src/twobrain_rec_server/cabinet/static/cabinet/cabinet.js").read_text()
    preferences = script.split("const initAccountPreferences =", 1)[1].split(
        "const initSettingsConfirmations =", 1
    )[0]
    assert 'form.addEventListener("submit"' not in preferences
    assert "data-settings-autosave" in notifications


def test_settings_retire_unused_style_paths() -> None:
    root = Path(__file__).resolve().parents[2]
    css = (root / "src/twobrain_rec_server/cabinet/static/cabinet/cabinet.css").read_text()
    assert ".settings-handoff-card" not in css
    assert ".settings-choice-row--toggle" not in css
    assert ".settings-section { grid-template-columns:" not in css


def test_settings_account_close_phrase_is_described_to_confirmation_field() -> None:
    page = render_settings_page(category="account")

    assert 'for="account-close-confirm">Введите «Закрыть аккаунт»</label>' in page
    assert 'aria-describedby="account-close-help account-close-effects"' in page
    assert "доступ сохранится" in page


def test_calendar_settings_keeps_sidebar_content_gap_after_late_rules() -> None:
    root = Path(__file__).resolve().parents[2]
    css = (root / "src/twobrain_rec_server/cabinet/static/cabinet/cabinet.css").read_text(
        encoding="utf-8"
    )

    calendar_rules = re.findall(r"\.calendar-settings\s*\{([^}]*)\}", css)

    assert calendar_rules
    assert any("gap: var(--settings-gap);" in rule for rule in calendar_rules)
    assert "--settings-gap: 24px" in css


def test_calendar_provider_disclosure_preserves_keyboard_focus_target() -> None:
    root = Path(__file__).resolve().parents[2]
    template = (
        root / "src/twobrain_rec_server/cabinet/templates/cabinet/fragments/calendar_settings.html"
    ).read_text(encoding="utf-8")
    assert '<summary id="calendar-providers-title">' in template
    assert 'data-calendar-add-source' in template
    assert 'id="calendar-providers-title" tabindex="-1"' not in template


def test_settings_route_map_has_no_arbitrary_category_redirect() -> None:
    paths = {route.path for route in settings_router.routes if isinstance(route, APIRoute)}

    assert paths >= {
        "/settings",
        "/settings/recording",
        "/settings/summaries",
        "/settings/workspace",
        "/settings/account",
        "/desktop/settings",
        "/desktop/settings/recording",
        "/desktop/settings/summaries",
        "/desktop/settings/workspace",
        "/desktop/settings/account",
    }
    assert "/settings/{path}" not in paths


def test_settings_device_mutation_requires_web_csrf() -> None:
    paths = {
        "/settings/account/devices/{device_id}/revoke",
        "/desktop/settings/account/devices/{device_id}/revoke",
    }
    dependencies = {
        route.path: {
            getattr(dependency.call, "__name__", "")
            for dependency in route.dependant.dependencies
            if dependency.call is not None
        }
        for route in settings_router.routes
        if isinstance(route, APIRoute) and route.path in paths
    }

    assert set(dependencies) == paths
    assert all("require_web_csrf" in values for values in dependencies.values())


def test_account_profile_and_session_mutations_are_csrf_protected() -> None:
    expected = {
        "/settings/account/profile",
        "/desktop/settings/account/profile",
        "/settings/account/sessions/{session_id}/revoke",
        "/desktop/settings/account/sessions/{session_id}/revoke",
    }
    routes = {route.path: route for route in settings_router.routes if isinstance(route, APIRoute)}
    assert expected <= routes.keys()
    for path in expected:
        dependencies = {
            getattr(dependency.call, "__name__", "")
            for dependency in routes[path].dependant.dependencies
            if dependency.call is not None
        }
        assert "require_web_csrf" in dependencies


def test_account_preferences_and_provider_unlink_are_csrf_protected() -> None:
    expected = {
        "/settings/account/preferences",
        "/desktop/settings/account/preferences",
        "/settings/account/providers/{identity_id}/unlink",
        "/desktop/settings/account/providers/{identity_id}/unlink",
    }
    routes = {route.path: route for route in settings_router.routes if isinstance(route, APIRoute)}
    assert expected <= routes.keys()
    for path in expected:
        dependencies = {
            getattr(dependency.call, "__name__", "")
            for dependency in routes[path].dependant.dependencies
            if dependency.call is not None
        }
        assert "require_web_csrf" in dependencies


def test_account_surface_template_contains_profile_preference_and_session_controls() -> None:
    page = render_settings_page(category="account")
    for label in ("Профиль", ">Язык интерфейса<", "Часовой пояс", "Системная", "Где вы вошли"):
        assert label in page
    assert "data-account-preferences" in page
    assert "session_token_hash" not in page
    assert 'method="post"' in page
    assert "/settings/account/preferences" in page


def test_account_surface_exposes_unlink_only_for_recovery_safe_provider() -> None:
    first = ExternalIdentity(
        id=uuid4(), user_id=uuid4(), provider="yandex", provider_subject="one", is_verified=True
    )
    second = ExternalIdentity(
        id=uuid4(), user_id=first.user_id, provider="vk", provider_subject="two", is_verified=True
    )
    surface = account_settings_surface(
        identities=(first, second),
        can_unlink_provider=lambda identity: identity.is_verified,
    )
    page = render_settings_page(category="account", account_surface=surface)
    assert page.count("/settings/account/providers/") == 2


def test_account_markup_accepts_only_safe_presentation_fields() -> None:
    provider = AccountProviderView(
        provider="yandex",
        label="Яндекс",
        status_label="Подключён",
        primary=True,
        connected_at=datetime(2026, 7, 25, tzinfo=UTC),
    )
    device = AccountDeviceView(
        device_id=uuid4(),
        platform_label="Mac",
        version_label="1.2.3",
        status_label="Активно",
        last_seen_at=datetime(2026, 7, 25, tzinfo=UTC),
        current=True,
        can_revoke=False,
    )

    assert provider.provider == "yandex"
    assert provider.label == "Яндекс"
    assert device.platform_label == "Mac"
    assert "subject" not in provider.__dataclass_fields__
    assert "secret" not in device.__dataclass_fields__


def test_settings_templates_keep_security_copy_metadata_only() -> None:
    root = Path(__file__).resolve().parents[2]
    for path in root.glob(
        "src/twobrain_rec_server/cabinet/templates/cabinet/pages/settings*_content.html"
    ):
        source = path.read_text(encoding="utf-8")
        assert "provider_subject" not in source
        assert "candidate_identity_subject" not in source


def test_settings_accessibility_contract_preserves_dialog_focus_and_form_state() -> None:
    root = Path(__file__).resolve().parents[2]
    script = (root / "src/twobrain_rec_server/cabinet/static/cabinet/cabinet.js").read_text(
        encoding="utf-8"
    )
    calendar = (
        root / "src/twobrain_rec_server/cabinet/templates/cabinet/fragments/calendar_settings.html"
    ).read_text(encoding="utf-8")

    assert "dialogOpeners" in script
    assert 'dialog.addEventListener("close"' in script
    assert "initSettingsFormState" in script
    assert "window.GRAFSettings?.init()" in script
    assert "data-settings-form-status" in calendar
    assert "data-settings-autosave" in calendar


def test_product_settings_hide_new_destructive_form_and_preserve_locale() -> None:
    profile = AccountProfileView("Тест", "owner@example.test", locale="en-US")
    page = render_settings_page(category="account", account_surface=AccountSettingsSurface(profile=profile))
    assert '<select id="account-locale" name="locale"' in page
    assert '<option value="en-US" selected>English</option>' in page
    assert re.search(r'<details[^>]*>\s*<summary[^>]*><h2 id="account-close-title"[^>]*>Закрыть аккаунт</h2></summary>.*?name="confirm_close".*?</details>', page, re.DOTALL)
    assert 'IANA' not in page


def test_recording_list_is_bounded_keyboard_region_with_full_rules() -> None:
    page = render_settings_page(category="recording", embedded=True)
    browser_page = render_settings_page(category="recording", embedded=False)
    assert 'data-recording-settings-targets tabindex="0" role="region"' in page
    assert 'value="always"' in page and 'value="ask"' in page and 'value="never"' in page
    assert '8 секунд' in page
    assert 'data-recording-microphone-section hidden' in page
    assert 'data-settings-combobox' in page and 'data-recording-microphone-select' in page
    assert 'data-recording-local-cache-section hidden' in page
    assert 'data-recording-local-cache-open hidden' in page
    assert 'data-recording-microphone-section' not in browser_page
    assert 'data-recording-local-cache-section' not in browser_page
    assert 'кэш' not in page.lower()
    assert 'ё' not in page.lower()
