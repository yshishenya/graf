"""Published editorial pages; sections without content have no public navigation."""

import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path


class ContentSection(StrEnum):
    GUIDES = "guides"
    HELP = "help"
    NEWS = "news"


@dataclass(frozen=True)
class PublicContentPage:
    path: str
    title: str
    summary: str
    section: ContentSection
    analytics_surface: str | None = None


GUIDES_PATH = "/guides"
GUIDE_PATH = "/guides/zapis-vstrechi-na-mac-bez-bota"
PROTOCOL_GUIDE_PATH = "/guides/protokol-vstrechi-iz-zapisi"
MAC_MEETING_GUIDE = PublicContentPage(
    GUIDE_PATH,
    "Как записать встречу на Mac без бота и получить итоги",
    "Подготовьте Mac, проверьте обе стороны разговора и пройдите путь от записи к расшифровке и итогам.",
    ContentSection.GUIDES,
    "public_mac_meeting_guide",
)
MEETING_PROTOCOL_GUIDE = PublicContentPage(
    PROTOCOL_GUIDE_PATH,
    "Как составить протокол встречи из записи: пример решений и задач",
    "Разберите учебный диалог, отделите решения от предложений и соберите протокол по готовому шаблону.",
    ContentSection.GUIDES,
    "public_protocol_guide",
)
QUALITY_GUIDE_PATH = "/guides/proverka-kachestva-rasshifrovki-vstrechi"
TRANSCRIPTION_QUALITY_GUIDE = PublicContentPage(
    QUALITY_GUIDE_PATH,
    "Как проверить качество расшифровки встречи: спикеры, имена, числа и решения",
    "Сверьте важные реплики с записью, проверьте авторство и отличите принятые решения от предложений.",
    ContentSection.GUIDES,
    "public_transcription_quality_guide",
)
ZOOM_GUIDE_PATH = "/guides/rasshifrovka-zapisi-zoom"
ZOOM_RECORDING_GUIDE = PublicContentPage(
    ZOOM_GUIDE_PATH,
    "Расшифровка готовой записи Zoom",
    "Найдите нужный файл, загрузите его и проверьте текст по исходному разговору.",
    ContentSection.GUIDES,
)
PUBLIC_CONTENT_PAGES = (
    MAC_MEETING_GUIDE, MEETING_PROTOCOL_GUIDE, TRANSCRIPTION_QUALITY_GUIDE, ZOOM_RECORDING_GUIDE,
)


@dataclass(frozen=True, kw_only=True)
class PublicArticle(PublicContentPage):
    """A search article: one file in templates/public/articles, address /guides/<file name>.

    Articles are editorial like help pages: outside the measurement inventories.
    """

    label: str
    order: int
    page_title: str
    description: str
    lead: str
    published: str
    modified: str
    template: str


ARTICLES_DIR = Path(__file__).parent / "templates" / "public" / "articles"
_ARTICLE_HEADER = re.compile(r"\A\{#\n(.*?)\n#\}", re.S)
_ARTICLE_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def load_article(file: Path) -> PublicArticle:
    """Read the `key: value` lines of the leading Jinja comment; a missing key stops the start."""
    header = _ARTICLE_HEADER.match(file.read_text(encoding="utf-8"))
    if header is None:
        raise ValueError(f"{file.name}: no header comment")
    fields = dict(line.split(": ", 1) for line in header.group(1).splitlines())
    if not (_ARTICLE_DATE.fullmatch(fields["published"]) and _ARTICLE_DATE.fullmatch(fields["modified"])):
        raise ValueError(f"{file.name}: dates must be YYYY-MM-DD")
    return PublicArticle(
        path=f"{GUIDES_PATH}/{file.stem}",
        title=fields["title"],
        summary=fields["summary"],
        section=ContentSection.GUIDES,
        label=fields["label"],
        order=int(fields["order"]),
        page_title=fields["page_title"],
        description=fields["description"],
        lead=fields["lead"],
        published=fields["published"],
        modified=fields["modified"],
        template=f"public/articles/{file.name}",
    )


PUBLIC_ARTICLES = tuple(sorted((load_article(file) for file in ARTICLES_DIR.glob("*.html")), key=lambda article: article.order))
# Help is editorial-only: it is deliberately outside the measurement inventories.
HELP_PATH = "/help"
ONE_SIDED_AUDIO_PATH = "/help/na-mac-slyshno-tolko-odnu-storonu"
ONE_SIDED_AUDIO_HELP = PublicContentPage(
    ONE_SIDED_AUDIO_PATH,
    "В записи на Mac слышно только меня или только собеседника",
    "Проверьте микрофон, системный звук и разрешения macOS; отличите проблему записи от ошибки расшифровки.",
    ContentSection.HELP,
)
PUBLIC_HELP_PAGES = (ONE_SIDED_AUDIO_HELP,)
PUBLISHED_CONTENT_PATHS = (
    GUIDES_PATH,
    *(page.path for page in PUBLIC_CONTENT_PAGES),
    *(article.path for article in PUBLIC_ARTICLES),
    HELP_PATH,
    *(page.path for page in PUBLIC_HELP_PAGES),
)
PUBLIC_CONTENT_SURFACES = {
    GUIDES_PATH: "public_guides",
    **{page.path: page.analytics_surface for page in PUBLIC_CONTENT_PAGES if page.analytics_surface},
}
PUBLIC_ANONYMOUS_CONTENT_SURFACES = {
    "/transcription": "public_transcription",
    "/meeting-minutes": "public_meeting_minutes",
    "/record-without-bot": "public_record_without_bot",
    ZOOM_GUIDE_PATH: "public_zoom_recording_guide",
}


def content_for_section(section: ContentSection) -> tuple[PublicContentPage, ...]:
    return tuple(page for page in (*PUBLIC_CONTENT_PAGES, *PUBLIC_HELP_PAGES) if page.section == section)
