from __future__ import annotations

import re

_MASKED_METHOD_PATTERNS = (
    re.compile(r"•••• \d{4}"),
    re.compile(r"card_ending_\d{4}"),
)


def mask_payment_method(label: str | None) -> str | None:
    if not label:
        return None
    normalized = label.strip()
    if any(pattern.fullmatch(normalized) for pattern in _MASKED_METHOD_PATTERNS):
        return normalized
    return None


def purchase_purpose_label(snapshot: dict) -> str:
    purpose = snapshot.get("purchase_purpose")
    if purpose == "storage_upgrade" or snapshot.get("storage_segments"):
        return "Увеличение объёма хранения"
    if purpose == "early_renewal":
        return "Досрочная оплата следующего периода"
    if purpose == "renewal" or snapshot.get("renewal_attempt"):
        return "Автопродление подписки"
    return "Оплата тарифа «Личный»"
