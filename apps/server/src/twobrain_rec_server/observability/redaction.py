import re
from collections.abc import Mapping
from typing import Any

SECRET_KEYS = {
    "authorization",
    "bearer",
    "cookie",
    "password",
    "secret",
    "token",
    "minio_secret_key",
    "mediascribe_api_key",
    "signed_url",
    "raw_audio",
    "transcript",
    "meeting_content",
    "api_key",
    "x-api-key",
    "access_key",
    "device_token",
    "auth_header",
    "raw_log",
    "object_key",
    "mic_file",
    "incoming_file",
    "media_file",
    "playback_file",
    "diarization",
    "mediascribe_result",
    "transcript_segment",
    "session",
    "provider",
    "provider_subject",
    "provider_username",
    "external_subject",
    "external_identity_id",
    "claims_fingerprint",
    "session_token",
    "session_token_hash",
    "registration_state",
    "workspace_auth_policy",
    "auth_callback_state",
    "id_token",
    "attendee",
    "calendar_passcode",
    "conference_url",
    "credential",
    "description",
    "meeting_url",
    "passcode",
    "provider_payload",
    "raw_event_payload",
    "card_number",
    "card_pan",
    "cvc",
    "cvv",
    "promo_code",
    "referral_token",
    "receipt_contact",
    "receipt_email",
    "payment_method_id",
    "payment_method_ref",
    "webhook_secret",
    "x-billing-webhook-secret",
    "support_email_body",
    "email_body",
    "raw_webhook",
    "yookassa_secret",
    "billing_secret",
}

FORBIDDEN_EVIDENCE_PATTERNS = (
    re.compile(r"bearer\s+[a-z0-9._~+/-]+=*", re.IGNORECASE),
    re.compile(r"authorization\s*[:=]", re.IGNORECASE),
    re.compile(r"password\s*[:=]", re.IGNORECASE),
    re.compile(r"secret\s*[:=]", re.IGNORECASE),
    re.compile(r"api[_-]?key\s*[:=]", re.IGNORECASE),
    re.compile(r"aws[_-]?access[_-]?key[_-]?id\s*[:=]", re.IGNORECASE),
    re.compile(r"access[_-]?key\s*[:=]", re.IGNORECASE),
    re.compile(r"minio.*(secret|password|credential)", re.IGNORECASE),
    re.compile(r"mediascribe.*(secret|token|credential|api[_-]?key)", re.IGNORECASE),
    re.compile(r"x-api-key\s*[:=]", re.IGNORECASE),
    re.compile(r"x-billing-webhook-secret\s*[:=]", re.IGNORECASE),
    re.compile(r"(mic_file|incoming_file|media_file|playback_file)\s*[:=]", re.IGNORECASE),
    re.compile(r"(transcript|diarization|mediascribe_result).*text\s*[:=]", re.IGNORECASE),
    re.compile(r"langfuse.*(secret|token|credential|api[_-]?key)", re.IGNORECASE),
    re.compile(r"yookassa[_-]?(?:secret|token|credential|api[_-]?key|password)\s*[:=]", re.IGNORECASE),
    re.compile(r"https?://[^\s]+X-Amz-Signature=", re.IGNORECASE),
    re.compile(r"(refresh_token|app_password|signed_url|attendee_email_dump|raw_event_payload|passcode)\s*[:=]", re.IGNORECASE),
    re.compile(r"(promo_code|referral_token|receipt_contact|receipt_email|card_number|card_pan|payment_method_id|payment_method_ref|cvc|cvv|email_body|support_email_body|raw_webhook)\s*[:=]", re.IGNORECASE),
    re.compile(r"/(?:r|referral)/r1_[A-Za-z0-9._-]{8,}"),
    re.compile(r"/billing/handoff/?\?[^\s]*state=", re.IGNORECASE),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)

_PAN_CANDIDATE_RE = re.compile(r"(?<![0-9A-Za-z])(?:\d[ -]?){13,19}(?![0-9A-Za-z])")


def _luhn_valid(digits: str) -> bool:
    if not 13 <= len(digits) <= 19 or len(set(digits)) == 1:
        return False
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        num = ord(ch) - 48
        if idx % 2 == 1:
            num *= 2
            if num > 9:
                num -= 9
        total += num
    return total % 10 == 0


def _contains_luhn_pan(text: str) -> bool:
    for match in _PAN_CANDIDATE_RE.finditer(text):
        raw = match.group(0).strip()
        # Require either contiguous 13-19 digits or card-like 4-digit groupings
        if " " in raw or "-" in raw:
            groups = [g for g in re.split(r"[ -]+", raw) if g]
            if not (3 <= len(groups) <= 5 and all(3 <= len(g) <= 6 for g in groups)):
                continue
        digits = "".join(ch for ch in raw if ch.isdigit())
        if _luhn_valid(digits):
            return True
    return False


def _redact_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return redact_mapping(value)
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_redact_value(item) for item in value)
    return value


def redact_mapping(values: Mapping[str, Any]) -> dict[str, Any]:
    redacted: dict[str, Any] = {}
    for key, value in values.items():
        lowered = str(key).lower()
        if any(secret in lowered for secret in SECRET_KEYS):
            redacted[key] = "[REDACTED]"
        else:
            redacted[key] = _redact_value(value)
    return redacted


def contains_forbidden_evidence_content(text: str) -> bool:
    lowered = text.lower()
    literal_markers = (
        "raw audio",
        "transcript text",
        "diarization text",
        "mediascribe result text",
        "meeting content",
        "set-cookie:",
        "x-amz-signature=",
    )
    return (
        any(marker in lowered for marker in literal_markers)
        or any(pattern.search(text) for pattern in FORBIDDEN_EVIDENCE_PATTERNS)
        or _contains_luhn_pan(text)
    )
