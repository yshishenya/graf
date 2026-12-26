from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fastapi import APIRouter

from twobrain_rec_server.cabinet.web_routes import (
    account_merge,
    auth,
    billing,
    browser,
    calendar,
    deletion,
    desktop,
    desktop_auth,
    fair_use,
    notifications,
    onboarding,
    provider_links,
    referrals,
    result_views,
    settings,
    spaces,
    speakers,
    static,
    titles,
)
from twobrain_rec_server.product_analytics.events import build_activation_event
from twobrain_rec_server.product_analytics.milestones import (
    first_value_decision,
    milestone_attribution_properties,
)
from twobrain_rec_server.product_analytics.telemetry_gate import build_required_disclosure

router = APIRouter(tags=["cabinet-web"])
router.include_router(static.router)
router.include_router(notifications.router)
router.include_router(auth.router)
router.include_router(billing.router)
router.include_router(settings.router)
router.include_router(onboarding.router)
router.include_router(browser.router)
router.include_router(calendar.router)
router.include_router(provider_links.router)
router.include_router(account_merge.router)
router.include_router(referrals.router)
router.include_router(spaces.router)
router.include_router(speakers.router)
router.include_router(titles.router)
router.include_router(deletion.router)
router.include_router(desktop.router)
router.include_router(desktop_auth.router)
router.include_router(fair_use.router)
router.include_router(result_views.router)


def build_first_result_viewed_product_analytics_payload(
    *,
    stable_pseudonymous_user_id: str,
    result_state: str,
    useful_output_present: bool,
    surface: str = "cabinet_web",
    elapsed_bucket: str | None = None,
    campaign_context: Mapping[str, Any] | None = None,
) -> dict[str, object]:
    event = build_activation_event(
        "first_result_viewed",
        stable_pseudonymous_user_id=stable_pseudonymous_user_id,
        properties={
            "result_state": result_state,
            "useful_output_present": useful_output_present,
            "surface": surface,
            # The campaign of the visit travels with the milestone (FR-018); a
            # campaign nobody knows is reported as unknown, never as direct.
            **milestone_attribution_properties(campaign_context=campaign_context),
            **({"elapsed_bucket": elapsed_bucket} if elapsed_bucket else {}),
        },
    )
    return event.as_payload()


def build_first_value_product_analytics_payload(
    *,
    stable_pseudonymous_user_id: str,
    result_state: str,
    useful_output_present: bool,
    useful_result_type: str | None,
    first_recording_completed: bool | None,
    elapsed_bucket: str | None = None,
    campaign_context: Mapping[str, Any] | None = None,
) -> dict[str, object] | None:
    if first_recording_completed is not None and not isinstance(first_recording_completed, bool):
        raise ValueError("capture evidence must be a boolean or unknown")
    decision = first_value_decision(
        result_state=result_state,
        useful_output_present=useful_output_present,
        useful_result_type=useful_result_type,
    )
    if not decision.eligible:
        return None
    event = build_activation_event(
        "first_value_session_completed",
        stable_pseudonymous_user_id=stable_pseudonymous_user_id,
        properties={
            **(
                {"first_recording_completed": first_recording_completed}
                if first_recording_completed is not None else {}
            ),
            "first_result_viewed": True,
            "useful_output_present": True,
            "useful_result_type": decision.useful_result_type,
            # The level is derived from the campaign this event actually
            # carries: a fixed "linked" would claim a link the event cannot
            # show, and an event without a campaign must stay ``unknown``
            # (FR-018, FR-023, FR-024).
            **milestone_attribution_properties(campaign_context=campaign_context),
            **({"elapsed_bucket": elapsed_bucket} if elapsed_bucket else {}),
        },
    )
    return event.as_payload()


def cabinet_product_telemetry_gate_context(
    *, direct_desktop_egress: bool = False
) -> dict[str, object]:
    return build_required_disclosure(direct_desktop_egress=direct_desktop_egress)
