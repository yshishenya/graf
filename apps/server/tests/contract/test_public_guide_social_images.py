import struct
from html.parser import HTMLParser
from urllib.parse import urlsplit

from fastapi.testclient import TestClient

from twobrain_rec_server.config import Settings
from twobrain_rec_server.main import create_app


class MetaParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = {}

    def handle_starttag(self, tag, attrs):
        if tag == "meta":
            attrs = dict(attrs)
            key = attrs.get("property") or attrs.get("name")
            assert key not in self.tags, f"duplicate meta: {key}"
            self.tags[key] = attrs.get("content")


def assert_public_png(client, address, filename, dimensions, size_limit):
    url = urlsplit(address)
    assert (url.scheme, url.netloc) == ("https", "rec.2brain.pro")
    assert url.query.startswith("v=") and len(url.query) == 14
    assert url.path == f"/static/public/{filename}"
    image = client.get(url.path + "?" + url.query)
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/png"
    assert "immutable" in image.headers["cache-control"]
    assert image.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert struct.unpack(">II", image.content[16:24]) == dimensions
    assert len(image.content) < size_limit
    assert "noindex" not in image.headers.get("x-robots-tag", "")


def test_public_previews_are_pngs_on_the_canonical_origin():
    previews = (
        ("/", "graf-summary-landing.png", "summary", (1600, 1000), 120000),
        ("/guides/rasshifrovka-zapisi-zoom", "zoom-recording-guide-1200x630.png",
         "summary_large_image", (1200, 630), 50000),
        ("/guides/protokol-vstrechi-iz-zapisi", "meeting-protocol-guide-1200x630.png",
         "summary_large_image", (1200, 630), 50000),
    )
    # Request Host and campaign parameters must never enter a cached preview URL.
    with TestClient(create_app(Settings(public_base_url="https://rec.2brain.pro")),
                    base_url="https://request.invalid") as client:
        for path, filename, card, dimensions, size_limit in previews:
            response = client.get(f"{path}?utm_source=example&token=synthetic-secret")
            assert response.status_code == 200
            parser = MetaParser()
            parser.feed(response.text)
            tags = parser.tags
            assert tags["twitter:card"] == card
            if path == "/":
                assert tags["twitter:image:alt"] == "Знак приложения ГРАФ"
                assert_public_png(client, tags["twitter:image"], "graf-app-icon-dark-512.png", (512, 512), 25000)
            else:
                assert tags["twitter:image"] == tags["og:image"]
                assert tags["twitter:image:alt"] == tags["og:image:alt"]
            assert "ГРАФ" in tags["og:image:alt"]
            assert (tags["og:image:width"], tags["og:image:height"]) == tuple(map(str, dimensions))
            assert tags["og:image:type"] == "image/png"
            assert_public_png(client, tags["og:image"], filename, dimensions, size_limit)
        for path in ("/download", "/privacy", "/guides", "/transcription"):
            parser = MetaParser()
            response = client.get(path)
            assert response.status_code == 200
            parser.feed(response.text)
            assert parser.tags["twitter:card"] == "summary"
            assert "og:image" not in parser.tags and "twitter:image" not in parser.tags
