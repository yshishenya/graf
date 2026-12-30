import ast
import inspect
import json
import logging
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.routing import APIRoute
from starlette.requests import Request

from twobrain_rec_server.billing.audit import metadata_only
from twobrain_rec_server.billing.yookassa import YooKassaClient, YooKassaConfigurationError
from twobrain_rec_server.cabinet.web_routes.account_merge import router as account_merge_router
from twobrain_rec_server.cabinet.web_routes.billing import (
    _billing_owner_subscription,
    activate_billing_trial,
    billing_browser_handoff,
    billing_checkout_return_url,
    continue_billing_checkout,
    start_billing_checkout,
)
from twobrain_rec_server.cabinet.web_routes.billing import (
    router as billing_web_router,
)
from twobrain_rec_server.cabinet.web_routes.deletion import router as deletion_router
from twobrain_rec_server.cabinet.web_routes.fair_use import router as fair_use_router
from twobrain_rec_server.cabinet.web_routes.referrals import router as referrals_router
from twobrain_rec_server.cabinet.web_routes.settings import router as settings_router
from twobrain_rec_server.observability.logging import (
    JsonFormatter,
    is_share_token_path,
    template_path,
)
from twobrain_rec_server.observability.redaction import (
    contains_forbidden_evidence_content,
    redact_mapping,
)
from twobrain_rec_server.product_analytics.forbidden_fields import (
    ForbiddenFieldViolation,
    assert_no_forbidden_fields,
)
from twobrain_rec_server.product_analytics.page_inventory import get_page_class_policy

FINANCIAL_PAGE_CLASSES = (
    "fair_use",
    "billing_overview",
    "billing_plans",
    "billing_discounts",
    "billing_checkout_status",
    "billing_usage",
    "billing_payment_method",
    "billing_storage_addons",
    "billing_checkout",
    "billing_history",
    "billing_invoice",
    "billing_referrals",
)
BASE_TEMPLATE = (
    Path(__file__).parents[2] / "src/twobrain_rec_server/cabinet/templates/cabinet/base.html"
)


def test_billing_mutations_require_csrf() -> None:
    missing: list[str] = []
    for route in billing_web_router.routes:
        if not isinstance(route, APIRoute) or not route.methods.intersection(
            {"POST", "PUT", "PATCH", "DELETE"}
        ):
            continue
        dependency_names = {
            getattr(dependency.call, "__name__", "") for dependency in route.dependant.dependencies
        }
        if "require_web_csrf" not in dependency_names:
            missing.append(f"{','.join(sorted(route.methods))} {route.path}")

    assert missing == []


def test_personal_checkout_cannot_run_for_corporate_workspace() -> None:
    source = inspect.getsource(start_billing_checkout)

    assert 'workspace.kind != "personal"' in source
    assert "workspace.owner_user_id != principal.user_id" in source


def test_checkout_persists_operation_before_invoice_foreign_key() -> None:
    source = inspect.getsource(start_billing_checkout)
    operation_add = source.index("db.add(operation)")
    operation_flush = source.index("await db.flush()", operation_add)

    assert operation_add < operation_flush
    assert operation_flush < source.index("invoice = BillingInvoice")


def test_checkout_continuation_rejects_a_different_persisted_actor() -> None:
    source = inspect.getsource(continue_billing_checkout)

    actor_guard = source.index("billing_actor_user_id != str(principal.user_id)")
    provider_call = source.index("_create_initial_checkout_payment")

    assert actor_guard < provider_call


def test_trial_serializes_with_checkout_before_checking_payment_operations() -> None:
    source = inspect.getsource(activate_billing_trial)

    assert source.index("select(UserIdentity)") < source.index("lock_storage_workspace")
    identity_guard = source[
        source.index("select(UserIdentity)") : source.index("lock_storage_workspace")
    ]
    assert ".with_for_update()" in identity_guard
    assert source.index("select(Workspace)") < source.index("_blocking_payment_operation_query")
    workspace_guard = source[
        source.index("select(Workspace)") : source.index("_blocking_payment_operation_query")
    ]
    assert ".with_for_update()" in workspace_guard
    assert "workspace.owner_user_id != principal.user_id" in workspace_guard


def test_subscription_mutations_share_personal_owner_gate() -> None:
    source = inspect.getsource(_billing_owner_subscription)

    assert 'workspace.kind != "personal"' in source
    assert "workspace.owner_user_id != principal.user_id" in source


def test_financial_page_classes_disable_browser_collection() -> None:
    for page_class in FINANCIAL_PAGE_CLASSES:
        policy = get_page_class_policy(page_class)

        assert policy.sensitivity == "financial"
        assert policy.posthog_autocapture_state == "disabled"
        assert policy.posthog_replay_allowed is False
        assert policy.page_view_allowed is False
        assert policy.yandex_state == "blocked"
        assert policy.yandex_webvisor_allowed is False
        assert policy.click_map_allowed is False
        assert policy.scroll_map_allowed is False
        assert policy.form_analytics_allowed is False


def test_cabinet_shell_masks_financial_content_from_browser_providers() -> None:
    template = BASE_TEMPLATE.read_text(encoding="utf-8")

    assert 'data-graf-analytics-private="true"' in template
    assert 'data-ph-mask="true"' in template
    assert 'data-ym-hide-content="true"' in template
    assert 'data-ym-disable-keys="true"' in template


def test_product_has_no_yookassa_refund_mutation() -> None:
    source = inspect.getsource(YooKassaClient)

    assert not hasattr(YooKassaClient, "create_refund")
    assert '"POST", "/v3/refunds' not in source


def test_billing_audit_writers_filter_financial_metadata() -> None:
    assert metadata_only({"amount_minor": 79000, "currency": "RUB", "cycle": "monthly"}) == {
        "cycle": "monthly"
    }
    source_root = Path(__file__).parents[2] / "src/twobrain_rec_server"
    for path in source_root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                not isinstance(node, ast.Call)
                or getattr(node.func, "id", None) != "BillingAuditEvent"
            ):
                continue
            metadata = next(
                (item.value for item in node.keywords if item.arg == "metadata_json"), None
            )
            if not isinstance(metadata, ast.Dict):
                continue
            for key in metadata.keys:
                assert isinstance(key, ast.Constant) and isinstance(key.value, str)
                assert metadata_only({key.value: "value"}), (
                    f"unsafe audit metadata key {key.value!r} in {path}"
                )


def test_billing_callback_url_uses_configured_public_origin_not_request_host() -> None:
    app = SimpleNamespace(
        state=SimpleNamespace(settings=SimpleNamespace(public_base_url="https://rec.2brain.pro")),
        url_path_for=lambda _name: "/billing/checkout/return",
    )
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/billing/checkout/return",
            "headers": [(b"host", b"attacker.example")],
            "query_string": b"",
            "app": app,
        }
    )

    assert billing_checkout_return_url(request) == "https://rec.2brain.pro/billing/checkout/return"

    request.app.state.settings.public_base_url = "https://[invalid"
    with pytest.raises(YooKassaConfigurationError, match="callback URL is invalid"):
        billing_checkout_return_url(request)


def _all_dependency_names(dependant) -> set[str]:
    names: set[str] = set()
    if dependant.call is not None:
        names.add(getattr(dependant.call, "__name__", ""))
    for sub in dependant.dependencies:
        names.update(_all_dependency_names(sub))
    return names


def test_all_account_billing_and_destructive_mutations_require_csrf() -> None:
    missing: list[str] = []
    routers = (
        ("billing", billing_web_router, set()),
        ("referrals", referrals_router, set()),
        ("fair_use", fair_use_router, set()),
        ("account_merge", account_merge_router, set()),
        ("deletion", deletion_router, set()),
        ("settings", settings_router, {"/locale"}),
    )
    for router_name, router, public_exempt in routers:
        for route in router.routes:
            if not isinstance(route, APIRoute) or not route.methods.intersection(
                {"POST", "PUT", "PATCH", "DELETE"}
            ):
                continue
            if route.path in public_exempt:
                continue
            if "require_web_csrf" not in _all_dependency_names(route.dependant):
                missing.append(f"{router_name}:{','.join(sorted(route.methods))} {route.path}")

    assert missing == []


def test_billing_audit_events_never_pass_unfiltered_dynamic_metadata() -> None:
    source_root = Path(__file__).parents[2] / "src/twobrain_rec_server"
    for path in source_root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                not isinstance(node, ast.Call)
                or getattr(node.func, "id", None) != "BillingAuditEvent"
            ):
                continue
            metadata = next(
                (item.value for item in node.keywords if item.arg == "metadata_json"), None
            )
            if metadata is None:
                continue
            if isinstance(metadata, ast.Dict):
                for key in metadata.keys:
                    assert isinstance(key, ast.Constant) and isinstance(key.value, str)
                    assert metadata_only({key.value: "value"}), (
                        f"unsafe audit metadata key {key.value!r} in {path}"
                    )
            else:
                assert (
                    isinstance(metadata, ast.Call)
                    and getattr(metadata.func, "id", None) == "metadata_only"
                ), f"non-literal BillingAuditEvent.metadata_json must use metadata_only() in {path}"


def test_all_billing_referral_and_fair_use_renders_use_financial_page_classes() -> None:
    routes_root = Path(__file__).parents[2] / "src/twobrain_rec_server/cabinet/web_routes"
    for filename in ("billing.py", "referrals.py", "fair_use.py"):
        src = (routes_root / filename).read_text(encoding="utf-8")
        tree = ast.parse(src)
        shell_calls = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "_page_shell"
        ]
        assert shell_calls, f"expected _page_shell calls in {filename}"
        for call in shell_calls:
            provider_kw = next(
                (kw.value for kw in call.keywords if kw.arg == "product_analytics_provider"),
                None,
            )
            assert isinstance(provider_kw, ast.Call) and (
                getattr(provider_kw.func, "id", None) == "build_request_browser_provider_context"
            ), f"{filename}:{call.lineno} _page_shell must pass explicit financial provider context"
            assert len(provider_kw.args) >= 2 and isinstance(provider_kw.args[1], ast.Constant)
            page_class = str(provider_kw.args[1].value)
            policy = get_page_class_policy(page_class)
            assert policy.sensitivity == "financial", f"{filename} used non-financial {page_class}"
            assert policy.posthog_autocapture_state == "disabled"
            assert policy.yandex_state == "blocked"


def test_short_and_long_referral_paths_are_redacted_in_logs_and_headers() -> None:
    assert template_path("/r/synthetic-ref-token-123") == "/r/{share_token}"
    assert template_path("/referral/synthetic-ref-token-123") == "/referral/{share_token}"
    assert template_path("/referral/skip") == "/referral/skip"
    assert is_share_token_path("/r/synthetic-ref-token-123") is True
    assert is_share_token_path("/referral/synthetic-ref-token-123") is True
    assert is_share_token_path("/referral/skip") is False
    assert is_share_token_path("/billing/handoff") is True
    assert is_share_token_path("/billing/handoff/") is True


def test_structured_logging_and_analytics_guards_redact_billing_secrets() -> None:
    record = logging.makeLogRecord(
        {
            "name": "twobrain_rec.billing",
            "levelno": logging.INFO,
            "levelname": "INFO",
            "msg": "billing.synthetic",
            "promo_code": "SPRING50",
            "referral_token": "tok-secret-123",
            "receipt_contact": "payer@example.test",
            "card_number": "4111111111111111",
            "nested": {"x-billing-webhook-secret": "whsec-synthetic", "safe_flag": True},
        }
    )
    payload = json.loads(JsonFormatter().format(record))
    assert payload["promo_code"] == "[REDACTED]"
    assert payload["referral_token"] == "[REDACTED]"
    assert payload["receipt_contact"] == "[REDACTED]"
    assert payload["card_number"] == "[REDACTED]"
    assert payload["nested"]["x-billing-webhook-secret"] == "[REDACTED]"
    assert payload["nested"]["safe_flag"] is True

    assert redact_mapping({"raw_webhook": {"id": "p1"}})["raw_webhook"] == "[REDACTED]"
    assert contains_forbidden_evidence_content("X-Billing-Webhook-Secret: synthetic")

    for forbidden_key in (
        "card_number",
        "my_card_pan",
        "pan",
        "card_cvc",
        "cvv_code",
        "promo_code",
        "referral_token",
        "receipt_contact",
        "user_receipt_email",
        "payment_method_ref",
        "raw_webhook",
        "email_body",
        "support_email_body",
    ):
        with pytest.raises(ForbiddenFieldViolation):
            assert_no_forbidden_fields({forbidden_key: "synthetic"})
    assert contains_forbidden_evidence_content("email_body: synthetic")


def test_billing_handoff_and_nginx_suppress_secret_url_logging() -> None:
    handoff_source = inspect.getsource(billing_browser_handoff)
    assert 'headers["Cache-Control"] = "private, no-store"' in handoff_source
    assert 'headers["Referrer-Policy"] = "no-referrer"' in handoff_source
    assert 'headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"' in handoff_source

    repo_root = Path(__file__).parents[4]
    cabinet_api = (
        repo_root / "apps/server/src/twobrain_rec_server/api/cabinet.py"
    ).read_text(encoding="utf-8")
    handoff_api = cabinet_api.split("async def create_desktop_billing_handoff", 1)[1].split(
        "async def _send_internal_share_notification", 1
    )[0]
    assert '"Cache-Control": "private, no-store"' in handoff_api

    nginx = (repo_root / "infra/nginx/rec.2brain.pro.conf").read_text(encoding="utf-8")
    assert "|r)/|referral/(?!skip(?:/|$))|billing/handoff/?$)" in nginx
    assert "access_log off;" in nginx
    share_edge = (repo_root / "infra/scripts/install-summary-share-edge.sh").read_text(
        encoding="utf-8"
    )
    owned_match = re.search(r"owned=r'([^']+)'", share_edge)
    assert owned_match is not None
    assert len(re.findall(owned_match.group(1), nginx, flags=re.S)) == 2
    legacy_location = (
        "    location ~ ^/(api/v1/cabinet/(public-shares|share-invitations|share|"
        "summary-sharing/opt-out)|share|share-invitations)/ {\n"
        "        access_log off;\n    }\n\n"
    )
    assert len(re.findall(owned_match.group(1), legacy_location, flags=re.S)) == 1

    product_gates = (repo_root / "docs/agent-guidance/product-gates.md").read_text(encoding="utf-8")
    assert "## Billing, Account, And Redaction Boundaries" in product_gates
    assert "RLS_BILLING_TABLES" in product_gates
    assert "/r/{token}" in product_gates


@pytest.mark.asyncio
async def test_billing_handoff_blocked_on_provider_links_api_and_agent_consent() -> None:
    from types import SimpleNamespace
    from uuid import uuid4

    from twobrain_rec_server.api.problems import ProblemDetail
    from twobrain_rec_server.auth.context import AuthenticatedPrincipal, TenantScope
    from twobrain_rec_server.auth.provider_links import (
        ProviderLinkError,
        confirm_provider_link,
        create_link_intent,
    )
    from twobrain_rec_server.cabinet.web_routes.agent_access import _require_site_session
    from twobrain_rec_server.cabinet.web_routes.provider_links import _require_link_session

    workspace_id = uuid4()
    handoff_principal = AuthenticatedPrincipal(
        user_id=uuid4(),
        organization_id=uuid4(),
        workspace_ids=frozenset({workspace_id}),
        subject="handoff-user",
        session_id=uuid4(),
        auth_via_session=True,
        session_workspace_id=workspace_id,
        session_device_id=uuid4(),
        session_via_billing_handoff=True,
    )
    request = SimpleNamespace(
        cookies={"__Host-twobrain_rec_owner_session": "synthetic-cookie"},
        headers={},
        url=SimpleNamespace(scheme="https"),
        scope={"app": SimpleNamespace(state=SimpleNamespace(settings=None))},
    )
    scope = TenantScope(
        organization_id=handoff_principal.organization_id,
        workspace_id=workspace_id,
        user_id=handoff_principal.user_id,
        device_id=handoff_principal.session_device_id,
    )

    with pytest.raises(ProblemDetail) as agent_err:
        _require_site_session(request, handoff_principal)
    assert agent_err.value.status == 403
    assert agent_err.value.code == "agent_consent_session_required"

    with pytest.raises(ProblemDetail) as link_err:
        _require_link_session(request, handoff_principal, scope)
    assert link_err.value.status == 403
    assert link_err.value.code == "provider_link_session_required"

    with pytest.raises(ProviderLinkError, match="provider_link_session_required"):
        await create_link_intent(
            SimpleNamespace(),
            principal=handoff_principal,
            workspace_id=workspace_id,
            provider="vk",
            callback_state=SimpleNamespace(),
        )
    with pytest.raises(ProviderLinkError, match="provider_link_session_required"):
        await confirm_provider_link(
            SimpleNamespace(),
            principal=handoff_principal,
            link_state_id=uuid4(),
        )
