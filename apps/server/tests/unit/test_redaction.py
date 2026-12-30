from twobrain_rec_server.observability.logging import template_path
from twobrain_rec_server.observability.redaction import (
    contains_forbidden_evidence_content,
    redact_mapping,
)


def test_redacts_secret_like_keys_recursively() -> None:
    payload = {
        "status": "failed",
        "authorization": "Bearer secret",
        "nested": {"minio_secret_key": "secret", "byte_count": 10},
    }
    redacted = redact_mapping(payload)
    assert redacted["authorization"] == "[REDACTED]"
    assert redacted["nested"]["minio_secret_key"] == "[REDACTED]"
    assert redacted["nested"]["byte_count"] == 10


def test_templates_resource_identifiers_in_request_paths() -> None:
    path = "/api/v1/meetings/11111111-1111-1111-1111-111111111111/upload-sessions"

    assert template_path(path) == "/api/v1/meetings/{uuid}/upload-sessions"


def test_redacts_calendar_sensitive_keys_recursively() -> None:
    payload = {
        "calendar": {
            "attendee_email_dump": ["person@example.test"],
            "conference_url": "https://meet.example.test/private",
            "raw_event_payload": {"description": "private agenda"},
        },
        "safe_event_count": 2,
    }

    redacted = redact_mapping(payload)

    assert redacted["calendar"]["attendee_email_dump"] == "[REDACTED]"
    assert redacted["calendar"]["conference_url"] == "[REDACTED]"
    assert redacted["calendar"]["raw_event_payload"] == "[REDACTED]"
    assert redacted["safe_event_count"] == 2


def test_forbidden_evidence_scan_catches_calendar_secret_markers() -> None:
    assert contains_forbidden_evidence_content("app_password: synthetic")
    assert contains_forbidden_evidence_content("raw_event_payload: {...}")
    assert contains_forbidden_evidence_content("passcode: 123456")


def test_redacts_billing_sensitive_keys_and_catches_billing_evidence_markers() -> None:
    redacted = redact_mapping(
        {
            "card_number": "4111111111111111",
            "cvc": "123",
            "promo_code": "SPRING50",
            "referral_token": "tok_secret_value",
            "receipt_contact": "user@example.test",
            "support_email_body": "private refund message",
            "raw_webhook": {"event": "payment.succeeded"},
            "x-billing-webhook-secret": "whsec_synthetic",
            "safe_state": "pending",
        }
    )
    for key in (
        "card_number",
        "cvc",
        "promo_code",
        "referral_token",
        "receipt_contact",
        "support_email_body",
        "raw_webhook",
        "x-billing-webhook-secret",
    ):
        assert redacted[key] == "[REDACTED]"
    assert redacted["safe_state"] == "pending"

    assert contains_forbidden_evidence_content("X-Billing-Webhook-Secret: synthetic")
    assert contains_forbidden_evidence_content("yookassa_secret=synthetic")
    assert contains_forbidden_evidence_content("promo_code=SPRING50")
    assert contains_forbidden_evidence_content("referral_token: synthetic-token")
    assert contains_forbidden_evidence_content("receipt_contact=user@example.test")
    assert contains_forbidden_evidence_content("card_pan=4111")
    assert contains_forbidden_evidence_content("receipt_email=user@example.test")
    assert contains_forbidden_evidence_content("payment_method_id=pm_123")
    assert contains_forbidden_evidence_content("raw_webhook={}")
    assert contains_forbidden_evidence_content("GET /r/r1_synthetic_token_12345")
    assert contains_forbidden_evidence_content("GET /billing/handoff?state=synthetic_state")
    assert contains_forbidden_evidence_content("test card 4111 1111 1111 1111")
    assert contains_forbidden_evidence_content("4111111111111111")
    assert not contains_forbidden_evidence_content("release sha d5a2b08e6af8281d count 140/143")

    nested = redact_mapping(
        {
            "nested_lists": [[{"promo_code": "ABC", "ok": 1}]],
            "nested_tuples": ({"referral_token": "tok", "ok": 2},),
        }
    )
    assert nested["nested_lists"] == [[{"promo_code": "[REDACTED]", "ok": 1}]]
    assert nested["nested_tuples"] == ({"referral_token": "[REDACTED]", "ok": 2},)
