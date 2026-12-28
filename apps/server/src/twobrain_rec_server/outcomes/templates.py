from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

from twobrain_rec_server.domain.languages import current_ui_lang, locale_to_lang

OUTCOME_CATEGORIES: Final[tuple[str, ...]] = (
    "summary",
    "key_points",
    "decisions",
    "action_items",
    "followups",
    "risks",
    "questions",
    "evidence",
)
MAX_TEMPLATE_NAME_LENGTH: Final = 80
MAX_TEMPLATE_SECTIONS: Final = len(OUTCOME_CATEGORIES)


@dataclass(frozen=True, slots=True)
class SummaryTemplateDefinition:
    key: str
    name: str
    purpose: str
    sections: tuple[str, ...]
    prompt_name: str
    version: int = 1
    name_en: str = ""
    purpose_en: str = ""


def _built_in(
    key: str,
    name: str,
    purpose: str,
    sections: tuple[str, ...],
    *,
    name_en: str = "",
    purpose_en: str = "",
) -> SummaryTemplateDefinition:
    return SummaryTemplateDefinition(
        key=f"graf-{key}-v1",
        name=name,
        purpose=purpose,
        sections=sections,
        prompt_name=f"graf/meeting-outcome/{key}",
        name_en=name_en or name,
        purpose_en=purpose_en or purpose,
    )


_BUILT_IN_TEMPLATE_CATALOG_V1: Final[tuple[SummaryTemplateDefinition, ...]] = (
    _built_in(
        "auto",
        "Авто",
        "Главное после встречи: решения, действия, риски и открытые вопросы",
        OUTCOME_CATEGORIES,
        name_en="Auto",
        purpose_en="Key takeaways after the meeting: decisions, action items, risks, and open questions",
    ),
    _built_in(
        "outline",
        "По темам",
        "Темы разговора по порядку и вывод по каждой",
        ("summary", "key_points", "evidence"),
        name_en="By topic",
        purpose_en="Discussion topics in order with a takeaway for each",
    ),
    _built_in(
        "meeting-minutes",
        "Протокол встречи",
        "Цель, принятые решения, обязательства и следующие шаги",
        ("summary", "decisions", "action_items", "followups", "evidence"),
        name_en="Meeting minutes",
        purpose_en="Objective, decisions made, commitments, and next steps",
    ),
    _built_in(
        "project-sync",
        "Синхронизация проекта",
        "Прогресс проекта, вехи, блокеры, зависимости и запросы",
        ("summary", "key_points", "decisions", "action_items", "risks"),
        name_en="Project sync",
        purpose_en="Project progress, milestones, blockers, dependencies, and asks",
    ),
    _built_in(
        "weekly-team-meeting",
        "Еженедельная встреча команды",
        "Изменения за неделю, приоритеты, блокеры и командные действия",
        ("summary", "key_points", "action_items", "risks", "questions"),
        name_en="Weekly team sync",
        purpose_en="Weekly updates, priorities, blockers, and team action items",
    ),
    _built_in(
        "one-to-one",
        "Один на один",
        "Темы сотрудника, нагрузка, обратная связь и взаимные договорённости",
        ("summary", "key_points", "action_items", "followups", "questions"),
        name_en="1:1 meeting",
        purpose_en="Employee topics, workload, feedback, and mutual agreements",
    ),
    _built_in(
        "client-status-update",
        "Статус для клиента",
        "Достигнутая ценность, подтверждённый прогресс, риски и следующие шаги",
        ("summary", "key_points", "decisions", "action_items", "risks"),
        name_en="Client status update",
        purpose_en="Value delivered, confirmed progress, risks, and next steps",
    ),
    _built_in(
        "interview",
        "Интервью с кандидатом",
        "Вопросы, фактические ответы кандидата и темы для уточнения",
        ("summary", "key_points", "questions", "evidence"),
        name_en="Candidate interview",
        purpose_en="Questions, factual candidate answers, and follow-up areas",
    ),
    _built_in(
        "sales-discovery",
        "Выявление потребностей",
        "Потребности клиента, влияние, ограничения и согласованный следующий шаг",
        ("summary", "key_points", "action_items", "risks", "questions", "evidence"),
        name_en="Sales discovery",
        purpose_en="Customer needs, impact, constraints, and agreed next step",
    ),
)

# Keep this immutable v1 fixture separate from the mutable current catalog
# alias.  A future catalog release appends new versioned definitions without
# rewriting the historical rows used by existing outcomes.
BUILT_IN_VERSIONED_TEMPLATES: Final[tuple[SummaryTemplateDefinition, ...]] = _BUILT_IN_TEMPLATE_CATALOG_V1
BUILT_IN_TEMPLATES: Final[tuple[SummaryTemplateDefinition, ...]] = _BUILT_IN_TEMPLATE_CATALOG_V1
BUILT_IN_TEMPLATE_REGISTRY: Final = MappingProxyType(
    {(template.key, template.version): template for template in BUILT_IN_VERSIONED_TEMPLATES}
)
BUILT_IN_BY_KEY: Final = {template.key: template for template in BUILT_IN_TEMPLATES}
PROMPT_NAME_BY_TEMPLATE_KEY: Final = {
    **{template.key: template.prompt_name for template in BUILT_IN_VERSIONED_TEMPLATES},
    "personal": "graf/meeting-outcome/custom",
}


def built_in_template_for_version(
    template_key: str,
    template_version: int,
) -> SummaryTemplateDefinition | None:
    return BUILT_IN_TEMPLATE_REGISTRY.get((template_key, template_version))


def built_in_template_for_key(template_key: str) -> SummaryTemplateDefinition | None:
    current = BUILT_IN_BY_KEY.get(template_key)
    if current is not None:
        return current
    return next(
        (template for template in BUILT_IN_VERSIONED_TEMPLATES if template.key == template_key),
        None,
    )


def prompt_name_for_template(template_key: str, *, built_in: bool) -> str:
    if built_in:
        definition = built_in_template_for_key(template_key)
        if definition is None:
            raise ValueError("unknown built-in template")
        return definition.prompt_name
    return PROMPT_NAME_BY_TEMPLATE_KEY["personal"]


def localized_template_name(
    definition: SummaryTemplateDefinition,
    locale: str | None = None,
) -> str:
    lang = locale_to_lang(locale) if locale is not None else current_ui_lang()
    return (definition.name_en or definition.name) if lang == "en" else definition.name


def localized_template_purpose(
    definition: SummaryTemplateDefinition,
    locale: str | None = None,
) -> str:
    lang = locale_to_lang(locale) if locale is not None else current_ui_lang()
    return (definition.purpose_en or definition.purpose) if lang == "en" else definition.purpose
