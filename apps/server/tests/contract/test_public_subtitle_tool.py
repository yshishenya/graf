import os
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from twobrain_rec_server.config import Settings
from twobrain_rec_server.main import create_app
from twobrain_rec_server.public.templates import public_static_asset_url

GUIDE = '/guides/tajmkody-dlya-video'


def test_public_tool_and_training_sheet_are_linked_without_signin():
    with TestClient(create_app(Settings(public_base_url='https://rec.2brain.pro'))) as client:
        html = client.get(GUIDE + '?utm_source=test', headers={'host': 'untrusted.example'})
        assert html.status_code == 200 and 'set-cookie' not in html.headers
        assert 'untrusted.example' not in html.text and 'utm_source=test' not in html.text
        assert 'id="subtitles"' in html.text and '<form' not in html.text
        script = public_static_asset_url('subtitle-tool.js')
        assert f'<script defer src="{script}"></script>' in html.text
        assert client.get(script).status_code == 200
        sheet = public_static_asset_url('graf-sales-workshop.pdf')
        assert client.get(sheet).content.startswith(b'%PDF-')
        demo = client.get('/transcription').text
        assert 'id="example"' in demo and 'Проверить договоренность' in demo
        assert sheet in demo and sheet in client.get('/guides/vozrazhenie-dorogo').text
        assert GUIDE + '#subtitles' in demo
        assert GUIDE + '#subtitles' in client.get('/guides/scenarij-podkasta').text


@pytest.mark.browser
def test_subtitles_are_processed_in_the_browser_only(tmp_path):
    root = Path(__file__).resolve().parents[2]
    fixture = tmp_path / 'guide.html'
    with TestClient(create_app(Settings(public_base_url='https://rec.2brain.pro'))) as client:
        fixture.write_text(client.get(GUIDE).text, encoding='utf-8')
    modules = os.environ.get('GRAF_NODE_MODULES', str(root / 'tests/browser/node_modules'))
    subprocess.run(
        ['node', 'tests/browser/public-subtitle-tool.test.cjs', str(fixture)],
        cwd=root, env={**os.environ, 'NODE_PATH': modules}, check=True, timeout=60,
    )
