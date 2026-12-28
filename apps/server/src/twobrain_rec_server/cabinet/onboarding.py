from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import math
import wave
from dataclasses import dataclass
from functools import lru_cache
from typing import Any
from uuid import UUID

from fastapi import Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.auth.dependencies import auth_session_cookie_secure
from twobrain_rec_server.billing.entitlements import effective_plan_code
from twobrain_rec_server.db.models import (
    Meeting,
    MeetingShareGrant,
    SummarySharingPreference,
    SummaryTemplate,
    WorkspaceSubscription,
)
from twobrain_rec_server.domain.languages import current_ui_lang

ONBOARDING_STATE_COOKIE_NAME = "graf_onboarding_ui"
ONBOARDING_COOKIE_MAX_AGE_SECONDS = 180 * 24 * 3600


@dataclass(frozen=True, slots=True)
class OnboardingUiState:
    demo_opened: bool = False
    demo_dismissed: bool = False
    checklist_dismissed: bool = False
    first_result_hint_dismissed: bool = False

    def with_updates(
        self,
        *,
        demo_opened: bool | None = None,
        demo_dismissed: bool | None = None,
        checklist_dismissed: bool | None = None,
        first_result_hint_dismissed: bool | None = None,
    ) -> OnboardingUiState:
        return OnboardingUiState(
            demo_opened=self.demo_opened if demo_opened is None else demo_opened,
            demo_dismissed=self.demo_dismissed if demo_dismissed is None else demo_dismissed,
            checklist_dismissed=(
                self.checklist_dismissed if checklist_dismissed is None else checklist_dismissed
            ),
            first_result_hint_dismissed=(
                self.first_result_hint_dismissed
                if first_result_hint_dismissed is None
                else first_result_hint_dismissed
            ),
        )

    def as_dict(self) -> dict[str, bool]:
        return {
            "demo_opened": self.demo_opened,
            "demo_dismissed": self.demo_dismissed,
            "checklist_dismissed": self.checklist_dismissed,
            "first_result_hint_dismissed": self.first_result_hint_dismissed,
        }


@dataclass(frozen=True, slots=True)
class OnboardingQuickstartView:
    embedded: bool
    visible: bool
    show_demo_row: bool
    demo_url: str
    calendar_url: str
    summaries_url: str
    state_action_url: str
    trial_active: bool
    has_real_meeting: bool
    has_calendar: bool
    has_summary_or_share: bool
    demo_opened: bool
    completed_count: int
    total_count: int


def _signing_secret(request: Request) -> bytes:
    app_state = getattr(getattr(request, "app", None), "state", None)
    cfg = getattr(app_state, "settings", None)
    raw = (
        getattr(cfg, "share_identity_hash_secret", None)
        or getattr(app_state, "web_csrf_secret", None)
        or "graf-onboarding-ui-fallback"
    )
    return str(raw).encode("utf-8")


def _user_tag(user_id: UUID) -> str:
    return hashlib.sha256(user_id.bytes).hexdigest()[:16]


def encode_onboarding_cookie(
    state: OnboardingUiState,
    *,
    user_id: UUID,
    secret: bytes,
) -> str:
    payload = {
        "v": 1,
        "u": _user_tag(user_id),
        "d": int(state.demo_opened),
        "x": int(state.demo_dismissed),
        "c": int(state.checklist_dismissed),
        "r": int(state.first_result_hint_dismissed),
    }
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("ascii")
    encoded = base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")
    sig = hmac.new(secret, encoded.encode("ascii"), hashlib.sha256).hexdigest()[:24]
    return f"{encoded}.{sig}"


def decode_onboarding_cookie(
    raw_cookie: str | None,
    *,
    user_id: UUID,
    secret: bytes,
) -> OnboardingUiState:
    if not raw_cookie or "." not in raw_cookie:
        return OnboardingUiState()
    encoded, sig = raw_cookie.rsplit(".", 1)
    expected = hmac.new(secret, encoded.encode("ascii"), hashlib.sha256).hexdigest()[:24]
    if not hmac.compare_digest(sig, expected):
        return OnboardingUiState()
    try:
        padding = "=" * (-len(encoded) % 4)
        parsed = json.loads(base64.urlsafe_b64decode(encoded + padding).decode("ascii"))
    except (ValueError, UnicodeDecodeError):
        return OnboardingUiState()
    if not isinstance(parsed, dict) or parsed.get("v") != 1 or parsed.get("u") != _user_tag(user_id):
        return OnboardingUiState()
    return OnboardingUiState(
        demo_opened=bool(parsed.get("d")),
        demo_dismissed=bool(parsed.get("x")),
        checklist_dismissed=bool(parsed.get("c")),
        first_result_hint_dismissed=bool(parsed.get("r")),
    )


def read_onboarding_ui_state(request: Request, *, user_id: UUID) -> OnboardingUiState:
    return decode_onboarding_cookie(
        request.cookies.get(ONBOARDING_STATE_COOKIE_NAME),
        user_id=user_id,
        secret=_signing_secret(request),
    )


def write_onboarding_ui_state(
    response: Response,
    request: Request,
    *,
    user_id: UUID,
    state: OnboardingUiState,
) -> None:
    response.set_cookie(
        key=ONBOARDING_STATE_COOKIE_NAME,
        value=encode_onboarding_cookie(state, user_id=user_id, secret=_signing_secret(request)),
        max_age=ONBOARDING_COOKIE_MAX_AGE_SECONDS,
        httponly=True,
        secure=auth_session_cookie_secure(request),
        samesite="lax",
        path="/",
    )


async def build_onboarding_quickstart_view(
    request: Request,
    db: AsyncSession | None,
    *,
    workspace_id: UUID,
    user_id: UUID,
    has_real_meeting: bool,
    has_calendar: bool,
    embedded: bool,
) -> OnboardingQuickstartView:
    ui_state = read_onboarding_ui_state(request, user_id=user_id)
    has_summary_or_share = False
    trial_active = False
    if db is not None:
        from datetime import UTC, datetime

        if not has_real_meeting:
            any_meeting = await db.scalar(
                select(Meeting.id)
                .where(
                    Meeting.workspace_id == workspace_id,
                    Meeting.deleted_at.is_(None),
                    Meeting.deletion_state == "none",
                )
                .limit(1)
            )
            has_real_meeting = any_meeting is not None

        custom_template = await db.scalar(
            select(SummaryTemplate.id)
            .where(SummaryTemplate.workspace_id == workspace_id)
            .limit(1)
        )
        sharing_pref = await db.scalar(
            select(SummarySharingPreference.id)
            .where(
                SummarySharingPreference.workspace_id == workspace_id,
                SummarySharingPreference.owner_user_id == user_id,
            )
            .limit(1)
        )
        shared_meeting = await db.scalar(
            select(MeetingShareGrant.id)
            .where(MeetingShareGrant.workspace_id == workspace_id)
            .limit(1)
        )
        has_summary_or_share = bool(custom_template or sharing_pref or shared_meeting)
        subscription = await db.scalar(
            select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == workspace_id)
        )
        if subscription is not None:
            now = datetime.now(UTC)
            trial_active = (
                effective_plan_code(
                    plan_code=subscription.plan_code,  # type: ignore[arg-type]
                    state=subscription.state,
                    now=now,
                    paid_through=subscription.paid_through,
                    trial_ends_at=subscription.trial_ends_at,
                )
                == "trial"
            )
    demo_done = ui_state.demo_opened or has_real_meeting
    completed = sum(
        (
            1 if demo_done else 0,
            1 if has_real_meeting else 0,
            1 if has_calendar else 0,
        )
    )
    prefix = "/desktop" if embedded else ""
    visible = not ui_state.checklist_dismissed and not has_real_meeting
    show_demo_row = not ui_state.demo_dismissed and not has_real_meeting
    return OnboardingQuickstartView(
        embedded=embedded,
        visible=visible,
        show_demo_row=show_demo_row,
        demo_url=f"{prefix}/meetings/demo",
        calendar_url=f"{prefix}/settings/integrations/calendar",
        summaries_url=f"{prefix}/settings/summaries",
        state_action_url=f"{prefix}/onboarding/state",
        trial_active=trial_active,
        has_real_meeting=has_real_meeting,
        has_calendar=has_calendar,
        has_summary_or_share=has_summary_or_share,
        demo_opened=demo_done,
        completed_count=completed,
        total_count=3,
    )


def build_demo_meeting_payload(*, embedded: bool) -> dict[str, Any]:
    """Синтетическая демо-встреча для первого знакомства с функциями GRAF."""
    prefix = "/desktop" if embedded else ""
    if current_ui_lang() == "en":
        return {
            "title": "Product Team Standup",
            "subtitle": "Today · 0:36 · Sample meeting (does not count toward limits)",
            "duration_seconds": 36,
            "duration_label": "0:36",
            "audio_url": "/onboarding/demo-audio.wav",
            "back_url": f"{prefix}/meetings",
            "summaries_url": f"{prefix}/settings/summaries",
            "state_action_url": f"{prefix}/onboarding/state",
            "speakers": [
                {"id": "spk_0", "initial": "A", "name": "Anna (PM)", "color_index": 1, "share": "38%", "segments": [[2, 10], [26, 33]]},
                {"id": "spk_1", "initial": "D", "name": "Dmitry (Engineering)", "color_index": 2, "share": "34%", "segments": [[10, 19], [33, 36]]},
                {"id": "spk_2", "initial": "O", "name": "Olga (Design)", "color_index": 3, "share": "28%", "segments": [[19, 26]]},
            ],
            "turns": [
                {
                    "id": "turn-1",
                    "speaker_id": "spk_0",
                    "speaker_name": "Anna (PM)",
                    "color_index": 1,
                    "start": 2,
                    "timestamp": "00:02",
                    "text": "Team, let's lock in the rollout plan for the new onboarding before the end of the week. The main goal is getting every new user through audio setup and their first call with zero friction.",
                },
                {
                    "id": "turn-2",
                    "speaker_id": "spk_1",
                    "speaker_name": "Dmitry (Engineering)",
                    "color_index": 2,
                    "start": 10,
                    "timestamp": "00:10",
                    "text": "System-browser sign-in and automatic 7-day full-access activation are ready. Today we're finishing the live audio test on macOS and Windows without saving stray files.",
                },
                {
                    "id": "turn-3",
                    "speaker_id": "spk_2",
                    "speaker_name": "Olga (Design)",
                    "color_index": 3,
                    "start": 19,
                    "timestamp": "00:19",
                    "text": "I prepared a compact floating helper card next to OS Settings—it stays clear of the permission toggles and brings the user straight back to GRAF as soon as access is enabled.",
                },
                {
                    "id": "turn-4",
                    "speaker_id": "spk_0",
                    "speaker_name": "Anna (PM)",
                    "color_index": 1,
                    "start": 26,
                    "timestamp": "00:26",
                    "text": "Great. On Thursday we'll run a quick check on clean Mac and Windows machines, and I'll email this meeting's summary to the whole team right away.",
                },
            ],
            "formats": [
                {
                    "id": "protocol",
                    "label": "Auto",
                    "summary": "The team aligned on the final scope of the new macOS and Windows onboarding: automatic trial activation, system-browser sign-in, live audio check, and the compact settings helper.",
                    "decisions": [
                        {"text": "Run release verification on clean Mac and Windows installs on Thursday.", "ts": 26, "ts_label": "00:26"},
                        {"text": "Keep the floating helper card next to OS Settings without covering toggles.", "ts": 19, "ts_label": "00:19"},
                    ],
                    "actions": [
                        {"owner": "Dmitry", "text": "Finish the local audio test on macOS and Windows without saving files.", "ts": 10, "ts_label": "00:10"},
                        {"owner": "Anna", "text": "Send the meeting summary to the team and coordinate Thursday's check.", "ts": 26, "ts_label": "00:26"},
                    ],
                },
                {
                    "id": "topics",
                    "label": "By topic",
                    "summary": "Discussion covered three areas: launch goals, engineering readiness, and the visual design of the permissions step.",
                    "decisions": [
                        {"text": "Product target: take a new user from install to first recording in under 2 minutes.", "ts": 2, "ts_label": "00:02"},
                        {"text": "Engineering baseline: system-browser sign-in and 7-day auto-trial are complete.", "ts": 10, "ts_label": "00:10"},
                    ],
                    "actions": [
                        {"owner": "Olga", "text": "Hand off the floating helper card layout with the macOS drag-and-drop hint.", "ts": 19, "ts_label": "00:19"},
                        {"owner": "Team", "text": "Walk through the full clean-install flow on Thursday.", "ts": 26, "ts_label": "00:26"},
                    ],
                },
                {
                    "id": "brief",
                    "label": "Brief",
                    "summary": "Sync on the new onboarding launch: engineering is nearly done, design is ready, release verification is set for Thursday.",
                    "decisions": [
                        {"text": "Focus on a direct path with no extra windows or blank post-login screens.", "ts": 2, "ts_label": "00:02"},
                    ],
                    "actions": [
                        {"owner": "Dmitry", "text": "Wrap up the audio test today.", "ts": 10, "ts_label": "00:10"},
                        {"owner": "Anna", "text": "Share the summary with participants.", "ts": 26, "ts_label": "00:26"},
                    ],
                },
            ],
        }
    return {
        "title": "Планерка команды продукта",
        "subtitle": "Сегодня · 0:36 · Пример встречи (не тратит лимиты)",
        "duration_seconds": 36,
        "duration_label": "0:36",
        "audio_url": "/onboarding/demo-audio.wav",
        "back_url": f"{prefix}/meetings",
        "summaries_url": f"{prefix}/settings/summaries",
        "state_action_url": f"{prefix}/onboarding/state",
        "speakers": [
            {"id": "spk_0", "initial": "А", "name": "Анна (PM)", "color_index": 1, "share": "38%", "segments": [[2, 10], [26, 33]]},
            {"id": "spk_1", "initial": "Д", "name": "Дмитрий (Разработка)", "color_index": 2, "share": "34%", "segments": [[10, 19], [33, 36]]},
            {"id": "spk_2", "initial": "О", "name": "Ольга (Дизайн)", "color_index": 3, "share": "28%", "segments": [[19, 26]]},
        ],
        "turns": [
            {
                "id": "turn-1",
                "speaker_id": "spk_0",
                "speaker_name": "Анна (PM)",
                "color_index": 1,
                "start": 2,
                "timestamp": "00:02",
                "text": "Коллеги, давайте зафиксируем план запуска нового онбординга до конца недели. Главная цель — чтобы новый пользователь проходил настройку звука и первый созвон без лишних шагов.",
            },
            {
                "id": "turn-2",
                "speaker_id": "spk_1",
                "speaker_name": "Дмитрий (Разработка)",
                "color_index": 2,
                "start": 10,
                "timestamp": "00:10",
                "text": "Вход через системный браузер и автоматический запуск 7 дней полного доступа уже готовы. Сегодня добьем проверку звука на macOS и Windows без сохранения лишних файлов.",
            },
            {
                "id": "turn-3",
                "speaker_id": "spk_2",
                "speaker_name": "Ольга (Дизайн)",
                "color_index": 3,
                "start": 19,
                "timestamp": "00:19",
                "text": "Я подготовила компактную плавающую карточку рядом с настройками ОС — она не перекрывает переключатели и сразу возвращает в GRAF, когда доступ включен.",
            },
            {
                "id": "turn-4",
                "speaker_id": "spk_0",
                "speaker_name": "Анна (PM)",
                "color_index": 1,
                "start": 26,
                "timestamp": "00:26",
                "text": "Отлично. Тогда в четверг проводим короткую проверку на чистых Mac и Windows, а итоги этой встречи я сразу отправлю всей команде на почту.",
            },
        ],
        "formats": [
            {
                "id": "protocol",
                "label": "Авто",
                "summary": "Команда согласовала финальный состав нового онбординга для macOS и Windows: автоматический пробный период, вход через системный браузер, живая проверка звука и компактный помощник настроек.",
                "decisions": [
                    {"text": "Проводить проверку на чистых Mac и Windows в четверг перед выпуском.", "ts": 26, "ts_label": "00:26"},
                    {"text": "Оставить плавающую карточку помощника рядом с настройками ОС без перекрытия переключателей.", "ts": 19, "ts_label": "00:19"},
                ],
                "actions": [
                    {"owner": "Дмитрий", "text": "Завершить локальную проверку звука на macOS и Windows без сохранения файла.", "ts": 10, "ts_label": "00:10"},
                    {"owner": "Анна", "text": "Отправить итоги встречи команде и организовать проверку в четверг.", "ts": 26, "ts_label": "00:26"},
                ],
            },
            {
                "id": "topics",
                "label": "По темам",
                "summary": "Обсуждение разделилось на три блока: цель обновления, готовность технической части и визуальная подача шага разрешений.",
                "decisions": [
                    {"text": "Продуктовая цель — довести новичка от установки до первой записи менее чем за 2 минуты.", "ts": 2, "ts_label": "00:02"},
                    {"text": "Техническая база: вход через системный браузер и автоактивация 7 дней готовы.", "ts": 10, "ts_label": "00:10"},
                ],
                "actions": [
                    {"owner": "Ольга", "text": "Передать макет плавающей карточки с подсказкой перетаскивания на macOS.", "ts": 19, "ts_label": "00:19"},
                    {"owner": "Команда", "text": "Пройти полный сценарий на чистой установке в четверг.", "ts": 26, "ts_label": "00:26"},
                ],
            },
            {
                "id": "brief",
                "label": "Коротко",
                "summary": "Синхронизация по запуску нового онбординга: разработка почти завершена, дизайн готов, релизная проверка — в четверг.",
                "decisions": [
                    {"text": "Главный акцент — простой путь без лишних окон и пустого экрана после входа.", "ts": 2, "ts_label": "00:02"},
                ],
                "actions": [
                    {"owner": "Дмитрий", "text": "Доделать проверку звука сегодня.", "ts": 10, "ts_label": "00:10"},
                    {"owner": "Анна", "text": "Разослать протокол участникам.", "ts": 26, "ts_label": "00:26"},
                ],
            },
        ],
    }


@lru_cache(maxsize=1)
def build_demo_meeting_wav_bytes() -> bytes:
    """Генерирует лёгкий синтетический WAV (36 с, 8 кГц, 8-бит) для интерактивного плеера демо-встречи."""
    sample_rate = 8000
    duration_seconds = 36
    total_frames = sample_rate * duration_seconds
    # Мягкие тональные маркеры на начале каждой реплики, без резких звуков.
    cue_notes = (
        (2.0, 2.55, 392.0),   # G4 — Анна
        (10.0, 10.55, 329.6), # E4 — Дмитрий
        (19.0, 19.55, 440.0), # A4 — Ольга
        (26.0, 26.65, 523.2), # C5 — Анна (финал)
    )
    samples = bytearray(total_frames)
    for idx in range(total_frames):
        t = idx / sample_rate
        value = 0.0
        for start, end, freq in cue_notes:
            if start <= t <= end:
                rel = (t - start) / (end - start)
                envelope = math.sin(math.pi * rel)
                value = 0.22 * envelope * math.sin(2.0 * math.pi * freq * t)
                break
        # 8-bit unsigned PCM centered at 128
        samples[idx] = max(0, min(255, int(128 + value * 110)))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(1)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(bytes(samples))
    return buf.getvalue()
