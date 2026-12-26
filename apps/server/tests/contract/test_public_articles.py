"""Every search article: one file, served, listed, mapped and marked up from its own header."""

import json
import re
from html.parser import HTMLParser
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from tests.contract.test_public_guide_social_images import assert_public_png
from twobrain_rec_server.main import create_app
from twobrain_rec_server.product_analytics.anonymous_aggregate import (
    ANONYMOUS_PAGE_SURFACES,
    PUBLIC_PAGE_SURFACES,
)
from twobrain_rec_server.public.content import PUBLIC_ARTICLES, load_article
from twobrain_rec_server.public.windows_feed import WindowsStoreRelease


class Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []
        self.ids: set[str] = set()
        self.h1: list[str] = []
        self.times: list[str] = []
        self.meta: dict[str, str] = {}
        self._in_h1 = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.add(attrs["id"])
        if tag == "a" and attrs.get("href"):
            self.links.append(attrs["href"])
        if tag == "h1":
            self._in_h1 = True
            self.h1.append("")
        if tag == "time":
            self.times.append(attrs["datetime"])
        if tag == "meta" and "content" in attrs:
            self.meta[attrs.get("name") or attrs.get("property")] = attrs["content"]

    def handle_endtag(self, tag):
        if tag == "h1":
            self._in_h1 = False

    def handle_data(self, data):
        if self._in_h1:
            self.h1[-1] += data


@pytest.fixture(scope="module")
def client():
    return TestClient(create_app())


def test_there_are_articles_with_unique_addresses():
    assert len(PUBLIC_ARTICLES) >= 4
    assert len({article.path for article in PUBLIC_ARTICLES}) == len(PUBLIC_ARTICLES)
    assert len({article.order for article in PUBLIC_ARTICLES}) == len(PUBLIC_ARTICLES)


@pytest.mark.parametrize("article", PUBLIC_ARTICLES, ids=lambda article: article.path)
def test_article_page_matches_its_header(client, article):
    response = client.get(article.path)
    assert response.status_code == 200
    page = Page()
    page.feed(response.text)
    assert page.h1 == [article.title]
    assert f"<title>{article.page_title}</title>" in response.text
    assert page.meta["description"] == article.description
    assert len(article.description) <= 170 and len(article.page_title) <= 80
    assert page.meta["og:url"] == "https://rec.2brain.pro" + article.path
    assert article.published in page.times and (article.modified == article.published or article.modified in page.times)
    graph = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', response.text, re.S).group(1))["@graph"]
    schema = graph[0]
    assert (schema["headline"], schema["datePublished"], schema["dateModified"]) == (article.title, article.published, article.modified)
    assert schema["publisher"]["@id"] == "https://rec.2brain.pro/#organization"
    assert schema["isPartOf"] == {"@id": "https://rec.2brain.pro/#website"}
    assert page.meta["og:type"] == "article"
    assert page.meta["twitter:card"] == "summary_large_image"
    assert page.meta["og:image"] == page.meta["twitter:image"] == schema["image"]
    assert page.meta["og:image:alt"] == page.meta["twitter:image:alt"] == article.title + " — Редакция GRAF"
    assert (page.meta["og:image:width"], page.meta["og:image:height"]) == ("1200", "630")
    assert_public_png(client, schema["image"], f"covers/{article.path.split('/')[-1]}.png", (1200, 630), 100000)
    assert graph[1]["itemListElement"][-1]["item"] == page.meta["og:url"]
    for href in set(page.links):
        if href.startswith("#"):
            assert href[1:] in page.ids, href
        elif href.startswith("/"):
            assert client.get(href, headers={"accept": "text/html"}).status_code < 400, href
    assert "/download" in page.links
    # Editorial pages stay outside the anonymous counter, like help pages.
    assert article.path not in ANONYMOUS_PAGE_SURFACES and article.path not in PUBLIC_PAGE_SURFACES


def test_articles_are_listed_and_mapped(client):
    guides = client.get("/guides").text
    sitemap = client.get("/sitemap.xml").text
    entries = {
        node.findtext("{*}loc"): node.findtext("{*}lastmod")
        for node in ElementTree.fromstring(sitemap).findall("{*}url")
    }
    llms = client.get("/llms.txt").text
    for article in PUBLIC_ARTICLES:
        assert guides.count(f'href="{article.path}"') == 1
        assert entries["https://rec.2brain.pro" + article.path] == article.modified
        assert "https://rec.2brain.pro" + article.path in llms
        assert client.get(article.path + "/", follow_redirects=False).headers["location"] == article.path


def test_protocol_product_page_links_to_every_document_template(client):
    # Templates are found from search; the product page of the section is their second way in.
    # shortcut: every article is a document template today, narrow the list when another section gets articles.
    page = client.get("/meeting-minutes").text
    for article in PUBLIC_ARTICLES:
        assert f'href="{article.path}"' in page, article.path


def test_article_header_is_validated(tmp_path):
    good = "{#\norder: 9\nlabel: x\ntitle: t\npage_title: p\ndescription: d\nsummary: s\nlead: l\npublished: 2026-12-23\nmodified: 2026-12-24\n#}\n"
    (tmp_path / "ok-article.html").write_text(good)
    assert load_article(tmp_path / "ok-article.html").path == "/guides/ok-article"
    (tmp_path / "bad-date.html").write_text(good.replace("2026-12-24", "24.12.2026"))
    with pytest.raises(ValueError):
        load_article(tmp_path / "bad-date.html")
    (tmp_path / "missing.html").write_text(good.replace("lead: l\n", ""))
    with pytest.raises(KeyError):
        load_article(tmp_path / "missing.html")


def test_windows_is_named_only_while_a_release_is_confirmed(client, monkeypatch):
    assert "Windows" not in client.get("/llms.txt").text
    for article in PUBLIC_ARTICLES:
        page = client.get(article.path).text
        assert "Windows" not in page and "на Mac без бота" in page
    store = WindowsStoreRelease(store_id="9PLTQD4KRC8L")
    monkeypatch.setattr("twobrain_rec_server.public.web.load_windows_store_release", lambda: store)
    assert "macOS и Windows (бета)" in client.get("/llms.txt").text
    for article in PUBLIC_ARTICLES:
        assert "на Mac или Windows без бота" in client.get(article.path).text


def test_related_articles_are_short_reciprocal_topic_groups(client):
    related = {}
    for article in PUBLIC_ARTICLES:
        html = client.get(article.path).text
        section = html.split('<section class="content-related"', 1)[1].split("</section>", 1)[0]
        links = re.findall(r'href="([^"]+)"', section)
        assert 3 <= len(links) <= 5 and len(links) == len(set(links))
        assert article.path not in links
        related[article.path] = links
    for path, links in related.items():
        assert all(path in related[other] for other in links)
    assert set(related["/guides/vozrazhenie-dorogo"]) == {
        "/guides/spin-prodazhi", "/guides/skript-vhodyashchego-zvonka",
        "/guides/vstrecha-s-klientom", "/guides/protokol-peregovorov",
    }
