"""Search pages stay consistent with the product and are joined by internal links."""

import re
from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient

from twobrain_rec_server.config import Settings
from twobrain_rec_server.main import create_app
from twobrain_rec_server.public.content import (
    GUIDE_PATH,
    GUIDES_PATH,
    PROTOCOL_GUIDE_PATH,
    QUALITY_GUIDE_PATH,
    ZOOM_GUIDE_PATH,
)
from twobrain_rec_server.public.windows_feed import WindowsStoreRelease

SEARCH_PAGES = ("/transcription", "/meeting-minutes", "/record-without-bot")
STORE = WindowsStoreRelease(store_id="9PLTQD4KRC8L")
STALE_WINDOWS_TEXT = "Приложение для Windows находится в разработке"
# Each guide points at the product page of its own topic.
GUIDE_PRODUCT_PAGE = {
    GUIDE_PATH: "/record-without-bot",
    PROTOCOL_GUIDE_PATH: "/meeting-minutes",
    QUALITY_GUIDE_PATH: "/transcription",
    ZOOM_GUIDE_PATH: "/transcription",
}


class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.zone = []
        self.links = {"header": [], "main": []}
        self.headings = []
        self._heading = None

    def handle_starttag(self, tag, attrs):
        if tag in self.links:
            self.zone.append(tag)
        if tag == "a" and self.zone:
            self.links[self.zone[-1]].append(dict(attrs).get("href"))
        if tag in ("h1", "h2"):
            self._heading = ""

    def handle_endtag(self, tag):
        if tag in self.links and self.zone and self.zone[-1] == tag:
            self.zone.pop()
        if tag in ("h1", "h2") and self._heading is not None:
            self.headings.append(self._heading)
            self._heading = None

    def handle_data(self, data):
        if self._heading is not None:
            self._heading += data


def parse(html: str) -> Page:
    page = Page()
    page.feed(html)
    return page


@pytest.fixture
def client():
    with TestClient(create_app(Settings(public_base_url="https://rec.2brain.pro"))) as client:
        yield client


@pytest.mark.parametrize("published", [False, True])
def test_search_pages_follow_the_published_windows_state(client, monkeypatch, published):
    monkeypatch.setattr("twobrain_rec_server.public.web.load_windows_release", lambda: None)
    monkeypatch.setattr(
        "twobrain_rec_server.public.web.load_windows_store_release",
        lambda: STORE if published else None,
    )
    for path in SEARCH_PAGES:
        text = client.get(path).text
        assert (STALE_WINDOWS_TEXT in text) is not published
        assert ("в бета-версии для Windows 10 и 11" in text) is published
        assert "macOS 14.5" in text


def test_search_pages_header_links_to_the_guides_list(client):
    for path in SEARCH_PAGES:
        assert GUIDES_PATH in parse(client.get(path).text).links["header"]


def test_guides_list_and_guides_link_to_the_product_pages(client):
    assert set(SEARCH_PAGES) <= set(parse(client.get(GUIDES_PATH).text).links["main"])
    for guide, product_page in GUIDE_PRODUCT_PAGE.items():
        assert product_page in parse(client.get(guide).text).links["main"], guide


@pytest.mark.parametrize("store", [STORE, None])
def test_pages_link_to_the_store_listing_only_while_it_is_published(client, monkeypatch, store):
    monkeypatch.setattr("twobrain_rec_server.public.web.load_windows_release", lambda: None)
    monkeypatch.setattr("twobrain_rec_server.public.web.load_windows_store_release", lambda: store)
    for path in ("/", GUIDES_PATH, *SEARCH_PAGES, *GUIDE_PRODUCT_PAGE):
        response = client.get(path)
        assert response.status_code == 200, path
        assert (STORE.store_url in parse(response.text).links["main"]) is bool(store), path
        assert ("apps.microsoft.com" in response.text) is bool(store), path


@pytest.mark.parametrize(
    "store,title",
    [
        (
            STORE,
            "Скачать GRAF для macOS и Windows — запись звонков без бота",
        ),
        (None, "Скачать GRAF для macOS — запись звонков без бота"),
    ],
)
def test_download_title_and_description_name_what_the_app_does(client, monkeypatch, store, title):
    monkeypatch.setattr("twobrain_rec_server.public.web.load_windows_release", lambda: None)
    monkeypatch.setattr("twobrain_rec_server.public.web.load_windows_store_release", lambda: store)
    text = client.get("/download").text
    assert f"<title>{title}</title>" in text
    description = re.search(r'name="description"\s+content="([^"]+)"', text).group(1)
    assert "запись звонков без бота" in description and len(description) >= 100
    assert ("Windows (бета)" in description) is bool(store)


def test_landing_headings_keep_words_apart_for_text_readers(client):
    headings = [" ".join(text.split()) for text in parse(client.get("/").text).headings]
    assert headings[0] == "Записывайте звонки в любом приложении"
    assert not [text for text in headings if re.search(r"[а-яё][А-ЯЁ]|звонкив|встречВажно", text)]
