#!/usr/bin/env python3
"""Tell IndexNow search engines (Yandex, Bing) which public pages changed.

Run after a production deploy that changed public pages:

    indexnow_submit.py                    # print the request, send nothing
    indexnow_submit.py --send             # send every address from the sitemap
    indexnow_submit.py --send /guides     # send only the named pages

The key file is served by the site itself, see ``public_indexnow_key``.
"""

from __future__ import annotations

import json
import sys
import urllib.request
from xml.etree import ElementTree

from twobrain_rec_server.public.web import INDEXNOW_KEY, PRODUCTION_HOST

ENDPOINT = "https://yandex.com/indexnow"
ORIGIN = f"https://{PRODUCTION_HOST}"


def build_payload(paths: list[str]) -> dict[str, object]:
    """IndexNow accepts only addresses of the host that serves the key file."""
    if not paths or any(not path.startswith("/") or "//" in path for path in paths):
        raise ValueError("pass site paths such as /guides")
    return {
        "host": PRODUCTION_HOST,
        "key": INDEXNOW_KEY,
        "keyLocation": f"{ORIGIN}/{INDEXNOW_KEY}.txt",
        "urlList": [ORIGIN + path for path in dict.fromkeys(paths)],
    }


def sitemap_paths() -> list[str]:
    with urllib.request.urlopen(f"{ORIGIN}/sitemap.xml", timeout=20) as response:
        tree = ElementTree.fromstring(response.read())
    return [
        node.text.removeprefix(ORIGIN) or "/" for node in tree.findall("{*}url/{*}loc") if node.text
    ]


def main(argv: list[str]) -> int:
    send = "--send" in argv
    paths = [argument for argument in argv if argument != "--send"] or sitemap_paths()
    payload = build_payload(paths)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if not send:
        print("dry run: nothing sent; add --send", file=sys.stderr)
        return 0
    request = urllib.request.Request(
        ENDPOINT,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    # 200 and 202 both mean accepted; urlopen raises on 4xx (403 = key file not reachable yet).
    with urllib.request.urlopen(request, timeout=20) as response:
        print(f"{ENDPOINT}: {response.status}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
