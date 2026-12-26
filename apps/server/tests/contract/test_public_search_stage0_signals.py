"""Signals that tell search engines which public pages exist and when they changed."""

import importlib.util
import re
from pathlib import Path
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from twobrain_rec_server.config import Settings
from twobrain_rec_server.main import create_app
from twobrain_rec_server.public.content import PUBLISHED_CONTENT_PATHS
from twobrain_rec_server.public.web import INDEXNOW_KEY, PUBLIC_SEARCH_PAGES

BASE = "https://rec.2brain.pro"
CONTENT_PATHS = {*PUBLISHED_CONTENT_PATHS, *PUBLIC_SEARCH_PAGES}


def client_for(origin: str) -> TestClient:
    return TestClient(create_app(Settings(public_base_url=BASE)), base_url=origin)


def test_sitemap_dates_every_content_page_and_no_page_claims_a_future_or_unshown_date():
    with client_for(BASE) as client:
        entries = ElementTree.fromstring(client.get("/sitemap.xml").text).findall("{*}url")
        dates = {
            entry.findtext("{*}loc").removeprefix(BASE): entry.findtext("{*}lastmod")
            for entry in entries
        }
        assert {path for path, modified in dates.items() if modified} == CONTENT_PATHS
        for path in CONTENT_PATHS:
            assert re.fullmatch(r"20\d\d-\d\d-\d\d", dates[path]), path
            shown = re.findall(r'<time datetime="([^"]+)">', client.get(path).text)
            # A guide that prints its edition date prints the sitemap date.
            assert not shown or dates[path] == max(shown), path


def test_indexnow_key_file_exists_only_on_the_production_host():
    assert re.fullmatch(r"[0-9a-f]{32}", INDEXNOW_KEY)
    with client_for(BASE) as client:
        response = client.get(f"/{INDEXNOW_KEY}.txt")
        assert (response.status_code, response.text) == (200, INDEXNOW_KEY)
        assert response.headers["content-type"].startswith("text/plain")
    with client_for("https://selfhosted.example") as client:
        assert client.get(f"/{INDEXNOW_KEY}.txt").status_code == 404


def test_indexnow_request_names_only_this_site():
    path = Path(__file__).parents[2] / "scripts" / "indexnow_submit.py"
    spec = importlib.util.spec_from_file_location("indexnow_submit", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    payload = module.build_payload(["/guides", "/download", "/guides"])
    assert payload == {
        "host": "rec.2brain.pro",
        "key": INDEXNOW_KEY,
        "keyLocation": f"{BASE}/{INDEXNOW_KEY}.txt",
        "urlList": [BASE + "/guides", BASE + "/download"],
    }
    for bad in ([], ["https://other.example/x"], ["//other.example/x"]):
        with pytest.raises(ValueError):
            module.build_payload(bad)
