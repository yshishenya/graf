from __future__ import annotations

import re

from twobrain_rec_server.i18n import t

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
        return t("Увеличение объёма хранения", "Storage upgrade")
    if purpose == "early_renewal":
        return t("Досрочная оплата следующего периода", "Early renewal for next period")
    if purpose == "renewal" or snapshot.get("renewal_attempt"):
        return t("Автопродление подписки", "Plan auto-renewal")
    return t("Оплата тарифа «Личный»", "Personal plan payment")
