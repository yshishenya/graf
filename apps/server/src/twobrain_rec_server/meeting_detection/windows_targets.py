from __future__ import annotations

import hashlib
import json
from typing import Any

WINDOWS_TARGET_REGISTRY_VERSION = "2026.12.26.1"

# Актуальный каталог приложений для Windows-автозаписи.
# Идентификация идёт по имени исполняемого файла и подписи издателя
# (Authenticode WinVerifyTrust), без хрупкой привязки к одному SHA-256 сборки.
WINDOWS_VERIFIED_TARGETS: tuple[dict[str, Any], ...] = (
    {
        "target_key": "microsoft_teams_new",
        "display_name": "Microsoft Teams",
        "executables": ["ms-teams.exe", "teams.exe"],
        "publisher_subjects": ["Microsoft Corporation"],
        "sha256_allowlist": [],
    },
    {
        "target_key": "zoom",
        "display_name": "Zoom",
        "executables": ["zoom.exe", "cpthost.exe"],
        "publisher_subjects": ["Zoom Video Communications", "Zoom Communications"],
        "sha256_allowlist": [],
    },
    {
        "target_key": "yandex_telemost",
        "display_name": "Яндекс Телемост",
        "executables": ["telemost.exe", "yandex telemost.exe", "yandextelemost.exe"],
        "publisher_subjects": ["YANDEX", "Yandex LLC", "Yandex Europe", "ООО «ЯНДЕКС»", "Yandex"],
        "sha256_allowlist": [],
    },
    {
        "target_key": "telegram",
        "display_name": "Telegram",
        "executables": ["telegram.exe"],
        "publisher_subjects": ["Telegram FZ-LLC", "Telegram Messenger"],
        "sha256_allowlist": [],
    },
    {
        "target_key": "slack",
        "display_name": "Slack",
        "executables": ["slack.exe"],
        "publisher_subjects": ["Slack Technologies"],
        "sha256_allowlist": [],
    },
    {
        "target_key": "discord",
        "display_name": "Discord",
        "executables": ["discord.exe", "discordptb.exe", "discordcanary.exe"],
        "publisher_subjects": ["Discord Inc."],
        "sha256_allowlist": [],
    },
    {
        "target_key": "kontur_talk",
        "display_name": "Контур Толк",
        "executables": ["kontur.talk.exe", "konturtalk.exe", "talk.exe"],
        "publisher_subjects": ["SKB Kontur", "СКБ Контур", "Kontur"],
        "sha256_allowlist": [],
    },
    {
        "target_key": "mts_link",
        "display_name": "МТС Линк",
        "executables": ["mts link.exe", "mtslink.exe", "webinar.exe"],
        "publisher_subjects": ["Webinar", "MTS", "МТС Линк"],
        "sha256_allowlist": [],
    },
    {
        "target_key": "vk_calls",
        "display_name": "VK Звонки",
        "executables": ["vk calls.exe", "vkcalls.exe"],
        "publisher_subjects": ["VK LLC", "V Kontakte", "VK Company", "ООО «ВК»"],
        "sha256_allowlist": [],
    },
    {
        "target_key": "vk_teams",
        "display_name": "VK Teams",
        "executables": ["vkteams.exe", "vk teams.exe"],
        "publisher_subjects": ["VK LLC", "V Kontakte", "VK Company", "ООО «ВК»"],
        "sha256_allowlist": [],
    },
    {
        "target_key": "trueconf",
        "display_name": "TrueConf",
        "executables": ["trueconf.exe"],
        "publisher_subjects": ["TrueConf"],
        "sha256_allowlist": [],
    },
    {
        "target_key": "webex",
        "display_name": "Webex",
        "executables": ["ciscoCollabHost.exe".lower(), "webexmta.exe", "ptoneclk.exe", "atmgr.exe"],
        "publisher_subjects": ["Cisco WebEx", "Cisco Systems"],
        "sha256_allowlist": [],
    },
    {
        "target_key": "salutejazz",
        "display_name": "SaluteJazz",
        "executables": ["salutejazz.exe", "jazz.exe"],
        "publisher_subjects": ["SberDevices", "Sber", "СберДевайсы", "SaluteJazz"],
        "sha256_allowlist": [],
    },
    {
        "target_key": "iva_connect",
        "display_name": "IVA Connect",
        "executables": ["ivaconnect.exe", "iva connect.exe"],
        "publisher_subjects": ["IVA Technologies", "ИВКС", "IVA"],
        "sha256_allowlist": [],
    },
    {
        "target_key": "express",
        "display_name": "eXpress",
        "executables": ["express.exe"],
        "publisher_subjects": ["Unlimited Production", "eXpress"],
        "sha256_allowlist": [],
    },
    {
        "target_key": "pachca",
        "display_name": "Пачка",
        "executables": ["pachca.exe"],
        "publisher_subjects": ["Pachca", "Примавера", "ООО «Примавера»"],
        "sha256_allowlist": [],
    },
    {
        "target_key": "dion",
        "display_name": "Dion",
        "executables": ["dion.exe"],
        "publisher_subjects": ["Dion", "InnoTech", "Иннотех", "Т1"],
        "sha256_allowlist": [],
    },
    {
        "target_key": "whatsapp",
        "display_name": "WhatsApp",
        "executables": ["whatsapp.exe"],
        "publisher_subjects": ["WhatsApp", "Meta Platforms"],
        "sha256_allowlist": [],
    },
    {
        "target_key": "signal",
        "display_name": "Signal",
        "executables": ["signal.exe"],
        "publisher_subjects": ["Signal Messenger"],
        "sha256_allowlist": [],
    },
)


def windows_target_registry_document() -> dict[str, Any]:
    return {
        "schema_version": 2,
        "registry_version": WINDOWS_TARGET_REGISTRY_VERSION,
        "targets": [dict(entry) for entry in WINDOWS_VERIFIED_TARGETS],
    }


def windows_target_registry_etag(document: dict[str, Any] | None = None) -> str:
    payload = document if document is not None else windows_target_registry_document()
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
