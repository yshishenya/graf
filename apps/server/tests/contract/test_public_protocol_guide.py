import json
import re
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree

from fastapi.testclient import TestClient

from twobrain_rec_server.config import Settings
from twobrain_rec_server.main import create_app

PATH = "/guides/protokol-vstrechi-iz-zapisi"


class Parser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.canonical = []
        self.meta = {}
        self.links = []
        self.ids = set()
        self.h1 = 0
        self.scripts = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("id"):
            self.ids.add(a["id"])
        if tag == "h1":
            self.h1 += 1
        if tag == "script":
            self.scripts += 1
        if tag == "a":
            self.links.append(a["href"])
        if tag == "link" and a.get("rel") == "canonical":
            self.canonical.append(a["href"])
        if tag == "meta":
            self.meta[a.get("name") or a.get("property")] = a.get("content", "")


def test_protocol_guide_is_indexable_and_links_resolve_without_tracking():
    with TestClient(create_app(Settings(public_base_url="https://rec.2brain.pro", public_analytics_enabled=True))) as c:
        r = c.get(PATH + "?utm_source=example")
        assert r.status_code == 200
        p = Parser()
        p.feed(r.text)
        assert p.canonical == ["https://rec.2brain.pro" + PATH]
        assert p.meta["og:url"] == p.canonical[0]
        assert p.meta["description"] == p.meta["og:description"]
        assert "учебный диалог" in p.meta["description"]
        assert "Протокол встречи из записи: пример решений и задач — GRAF" in r.text
        assert p.h1 == 1 and p.scripts == 1
        assert "noindex" not in p.meta.get("robots", "")
        assert "noindex" not in r.headers.get("x-robots-tag", "")
        for link in set(p.links):
            if link.startswith("#"):
                assert link[1:] in p.ids
            else:
                linked = c.get(link, headers={"accept": "text/html"})
                assert linked.status_code == 200
                if link == "/meetings":
                    assert len(linked.history) == 1 and linked.history[0].status_code == 303
                    assert linked.url.path == "/login" and linked.url.params["next"] == "/meetings"
        assert "/meetings" in p.links
        assert "/guides/zapis-vstrechi-na-mac-bez-bota" in p.links
        sitemap = ElementTree.fromstring(c.get("/sitemap.xml").text)
        urls = [x.text for x in sitemap.findall("{*}url/{*}loc")]
        assert urls.count(p.canonical[0]) == 1
        assert "https://rec.2brain.pro/guides/zapis-vstrechi-na-mac-bez-bota" in urls
        assert len(urls) == len(set(urls))


def test_example_keeps_unknowns_conditions_and_plaintext_template_order():
    template = Path(__file__).parents[2] / "src/twobrain_rec_server/public/templates/public/meeting_protocol_guide.html"
    text = template.read_text()
    assert "диалог, участники и ситуация вымышлены" in text
    assert "Протокол составлен вручную" in text
    assert text.index("Это не результат обработки записи в GRAF") < text.index('id="dialogue"')
    alexey = text.split('id="task-alexey"')[1].split("</div>")[0]
    irina = text.split('id="task-irina"')[1].split("</div>")[0]
    safari = text.split('id="task-safari"')[1].split("</div>")[0]
    assert "13 ноября 2026 года, до 15:00 по Москве" in alexey
    assert "После получения макета" in irina and "Не согласован" in irina
    assert "15:00" not in irina and "Не назначен" in safari
    assert "предложено Алексеем, дата не утверждена" in text
    copy = text.split("<pre>")[1].split("</pre>")[0]
    headings = ["Протокол встречи\nДата:", "Краткий итог:", "Решения:", "Задачи:", "Открытые вопросы:", "Предложения без решения:", "Уточнения после встречи:"]
    offsets = [copy.index(h) for h in headings]
    assert offsets == sorted(offsets)
    assert "[имя / не назначен]" in copy and "[дата и время / не согласован]" in copy
    assert "<" not in copy


def test_protocol_guide_counts_visits_and_preserves_campaign_without_optional_tracking(
    client, postgres_seeded_database_url, monkeypatch, tmp_path,
):
    import asyncio
    import json

    import sqlalchemy as sa
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    from twobrain_rec_server.public.analytics import PUBLIC_VISIT_ATTRIBUTION_COOKIE

    monkeypatch.setenv("GRAF_PRODUCT_ANALYTICS_LEGAL_BASIS_STATE_FILE", str(tmp_path / "missing.json"))

    async def read_rows(table):
        engine = create_async_engine(postgres_seeded_database_url, poolclass=NullPool)
        try:
            async with engine.connect() as connection:
                result = await connection.execute(sa.text(f"select * from {table}"))
                return [dict(row._mapping) for row in result]
        finally:
            await engine.dispose()

    response = client.get(PATH + "?utm_source=example&utm_medium=organic&utm_campaign=protocol&token=synthetic-secret")
    assert response.status_code == 200
    without_schema = re.sub(r'<script type="application/ld\+json">.*?</script>', "", response.text, flags=re.S)
    assert "<script" not in without_schema
    assert PUBLIC_VISIT_ATTRIBUTION_COOKIE in response.cookies
    assert client.get(PATH).status_code == 200
    buckets = asyncio.run(read_rows("anonymous_page_aggregate_buckets"))
    assert len(buckets) == 1 and buckets[0]["visits"] == 2
    assert buckets[0]["surface"] == "public_protocol_guide"
    assert buckets[0]["landing_path"] == PATH
    assert buckets[0]["source"] == "example" and buckets[0]["campaign"] == "protocol"
    visits = asyncio.run(read_rows("public_visit_attributions"))
    assert len(visits) == 1
    assert visits[0]["landing_path"] == PATH and visits[0]["campaign"] == "protocol"
    assert "synthetic-secret" not in json.dumps([buckets, visits], default=str)
    client.get("/download")
    downloads = [row for row in asyncio.run(read_rows("anonymous_page_aggregate_buckets")) if row["surface"] == "public_download"]
    assert len(downloads) == 1 and downloads[0]["landing_path"] == PATH
    assert downloads[0]["campaign"] == "protocol"
    client.app.state.settings.product_analytics_anonymous_aggregate_enabled = False
    assert client.get(PATH).status_code == 200
    guide_rows = [row for row in asyncio.run(read_rows("anonymous_page_aggregate_buckets")) if row["surface"] == "public_protocol_guide"]
    assert guide_rows[0]["visits"] == 2


def test_guide_schema_matches_visible_article_and_navigation():
    paths = {PATH: ("2026-11-01", "1 ноября 2026", "2026-10-01", "1 октября 2026"),
             "/guides/rasshifrovka-zapisi-zoom": ("2026-10-27", "27 октября 2026", "2026-10-10", "10 октября 2026")}
    with TestClient(create_app(Settings(public_base_url="https://rec.2brain.pro"))) as client:
        sitemap = client.get("/sitemap.xml", headers={"host": "wrong.example"})
        entries = ElementTree.fromstring(sitemap.text).findall("{*}url")
        dates = {
            entry.findtext("{*}loc"): entry.findtext("{*}lastmod")
            for entry in entries
            if entry.find("{*}lastmod") is not None
        }
        for path, (modified, *_) in paths.items():
            assert dates["https://rec.2brain.pro" + path] == modified
        for path, (modified, visible_date, published, visible_published) in paths.items():
            response = client.get(
                path + "?utm_source=example&token=synthetic-secret",
                headers={"host": "wrong.example"},
            )
            assert response.status_code == 200
            html = response.text
            scripts = re.findall(r"<script([^>]*)>(.*?)</script>", html, re.S)
            assert len(scripts) == 1
            attrs, data = scripts[0]
            assert attrs.strip() == 'type="application/ld+json"'
            schema = json.loads(data)
            assert schema["@context"] == "https://schema.org"
            article, breadcrumbs = schema["@graph"]
            headline = re.search(r"<h1>(.*?)</h1>", html, re.S).group(1)
            assert article == {
                "@type": "Article", "headline": headline,
                "mainEntityOfPage": "https://rec.2brain.pro" + path,
                "inLanguage": "ru",
                "datePublished": published,
                "dateModified": modified,
                "author": {"@type": "Organization", "name": "Редакция GRAF"},
            }
            visible_html = re.sub(r"<script[^>]*>.*?</script>", "", html, flags=re.S)
            assert re.findall(r'<time datetime="([^"]+)">([^<]+)</time>', visible_html) == [
                (published, visible_published), (modified, visible_date)]
            assert "редакция graf" in visible_html.casefold() and 'href="/guides"' in visible_html
            assert breadcrumbs == {
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "Руководства",
                     "item": "https://rec.2brain.pro/guides"},
                    {"@type": "ListItem", "position": 2, "name": headline,
                     "item": "https://rec.2brain.pro" + path},
                ],
            }
            assert not any(value in data for value in ("wrong.example", "synthetic-secret", "utm_source"))


def test_protocol_video_is_guest_accessible_with_native_media_headers():
    from twobrain_rec_server.public.templates import public_static_asset_url

    with TestClient(create_app(Settings())) as client:
        html = client.get(PATH).text
        video = re.search(r"<video\b([^>]*)>(.*?)</video>", html, re.S)
        assert video is not None
        attrs, body = video.groups()
        assert 'controls preload="none" playsinline' in attrs
        assert 'width="1080" height="1920"' in attrs
        assert "autoplay" not in attrs and "iframe" not in body
        for ext, content_type in (("mp4", "video/mp4"), ("vtt", "text/vtt"), ("txt", "text/plain"), ("png", "image/png")):
            url = public_static_asset_url(f"graf-demo-20261101.{ext}")
            assert url in html
            response = client.get(url)
            assert response.status_code == 200
            assert response.headers["content-type"].startswith(content_type)
            assert response.headers["cache-control"] == "public, max-age=31536000, immutable"
            assert "set-cookie" not in response.headers
            if ext == "mp4":
                partial = client.get(url, headers={"Range": "bytes=0-31"})
                assert partial.status_code == 206
                assert partial.headers["content-range"] == f"bytes 0-31/{len(response.content)}"
                assert partial.content == response.content[:32]
            if ext == "txt":
                assert "все данные вымышлены" in response.text
                assert "Выпуской записи" in response.text
