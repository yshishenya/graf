import re
from html.parser import HTMLParser
from pathlib import Path
from struct import unpack

from fastapi.testclient import TestClient

from twobrain_rec_server.config import Settings
from twobrain_rec_server.main import create_app
from twobrain_rec_server.public.templates import PUBLIC_STATIC_URL, public_static_asset_url

ROOT = Path(__file__).resolve().parents[2]
PUBLIC_STATIC_DIR = ROOT / "src" / "twobrain_rec_server" / "public" / "static" / "public"
PUBLIC_TEMPLATE_DIR = ROOT / "src" / "twobrain_rec_server" / "public" / "templates" / "public"
REPOSITORY_ROOT = ROOT.parents[1]


def test_public_product_panels_have_valid_roles_and_reciprocal_tab_links() -> None:
    class Elements(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.elements: list[tuple[str, dict[str, str | None]]] = []

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            self.elements.append((tag, dict(attrs)))

    parser = Elements()
    parser.feed((PUBLIC_TEMPLATE_DIR / "landing.html").read_text(encoding="utf-8"))
    ids = [attrs["id"] for _, attrs in parser.elements if "id" in attrs]
    assert len(ids) == len(set(ids))
    tabs = [attrs for _, attrs in parser.elements if attrs.get("role") == "tab"]
    panels = [(tag, attrs) for tag, attrs in parser.elements if attrs.get("role") == "tabpanel"]
    assert len(tabs) == len(panels) == 3
    assert len({tab["aria-controls"] for tab in tabs}) == 3
    for tag, panel in panels:
        assert tag == "div", "tabpanel needs a generic container, not article semantics"
        tab = next(tab for tab in tabs if tab["id"] == panel["aria-labelledby"])
        assert tab["aria-controls"] == panel["id"]
        assert tab["data-tab"] == panel["data-panel"]
        assert "hidden" not in panel  # All panels remain readable without JavaScript.


def test_public_landing_assets_and_templates_are_local() -> None:
    for asset in (
        "landing.css",
        "landing.js",
        "analytics.js",
        "graf-hero-packshot.png",
        "graf-hero-packshot-mobile.png",
        "graf-recording-landing.png",
        "graf-transcript-landing.png",
        "graf-transcript-landing-mobile.png",
        "graf-summary-landing.png",
        "fonts/onest-cyrillic.woff2",
        "fonts/onest-latin.woff2",
        "fonts/OFL.txt",
        "downloads/graf.pkg",
    ):
        assert (PUBLIC_STATIC_DIR / asset).is_file()
    for template in ("landing.html", "download.html", "_analytics.html"):
        assert (PUBLIC_TEMPLATE_DIR / template).is_file()


def test_public_product_assets_have_expected_dimensions_and_no_metadata() -> None:
    expected = {
        "graf-hero-packshot.png": (1600, 1000),
        "graf-hero-packshot-mobile.png": (1200, 900),
        "graf-recording-landing.png": (1600, 1000),
        "graf-transcript-landing.png": (1600, 1000),
        "graf-transcript-landing-mobile.png": (1200, 900),
        "graf-summary-landing.png": (1600, 1000),
    }
    for name, dimensions in expected.items():
        content = (PUBLIC_STATIC_DIR / name).read_bytes()
        assert content[:8] == b"\x89PNG\r\n\x1a\n"
        assert unpack(">II", content[16:24]) == dimensions
        assert b"tEXt" not in content
        assert b"iTXt" not in content
        assert b"zTXt" not in content
        assert b"eXIf" not in content


def test_public_static_assets_are_mounted_by_app() -> None:
    app = create_app(Settings())
    assert any(route.path == PUBLIC_STATIC_URL for route in app.routes)


def test_public_download_template_exposes_one_universal_installer() -> None:
    content = (PUBLIC_TEMPLATE_DIR / "download.html").read_text(encoding="utf-8")

    assert content.count("downloads/graf.pkg") == 1
    assert "graf-local.pkg" not in content
    assert "arm64" not in content.lower()
    assert "x86_64" not in content.lower()
    assert content.count('data-platform-status="planned"') == 1
    assert 'data-platform="linux"' not in content


def test_public_downloads_use_read_only_runtime_mount_outside_git() -> None:
    compose = (REPOSITORY_ROOT / "infra" / "docker-compose.yml").read_text()
    gitignore = (REPOSITORY_ROOT / ".gitignore").read_text()

    assert (
        "./runtime/public-downloads:"
        "/usr/local/lib/python3.13/site-packages/"
        "twobrain_rec_server/public/static/public/downloads:ro"
    ) in compose
    assert "infra/runtime/" in gitignore


def test_public_landing_css_and_scripts_are_local_accessible_and_progressive() -> None:
    css = (PUBLIC_STATIC_DIR / "landing.css").read_text(encoding="utf-8").lower()
    scripts = "\n".join(
        (PUBLIC_STATIC_DIR / name).read_text(encoding="utf-8").lower()
        for name in ("landing.js", "analytics.js")
    )
    forbidden = ("cdn.", "cdnjs", "jsdelivr", "googleapis", "fonts.gstatic", "tailwind", "react", "vue")

    assert not [marker for marker in forbidden if marker in css + scripts]
    assert ":focus-visible" in css
    assert "prefers-reduced-motion: reduce" in css
    assert ".reveal { opacity: 1" in css
    assert ".enhanced .walkthrough-panel:not(.active)" in css
    assert "html:not(.enhanced) .mobile-nav" in css
    assert "html:not(.enhanced) .menu-button" in css
    assert "graf:product-tab-selected" in scripts
    assert "graf:pricing-cycle-selected" in scripts
    assert "threshold: 0.12" in scripts
    landing_template = (PUBLIC_TEMPLATE_DIR / "landing.html").read_text(encoding="utf-8")
    assert "noscript-pricing" in landing_template
    assert '"url": "{{ canonical_url }}"' in landing_template
    assert "overflow-x: hidden" in css
    assert "transition: all" not in css
    assert "cookieconsent.orestbida.com" not in scripts


def test_public_html_security_headers_discovery_and_canonical_are_shared() -> None:
    settings = Settings(public_base_url="https://rec.2brain.pro")
    app = create_app(settings)

    with TestClient(app) as client:
        for path in ("/", "/download", "/privacy", "/cookies", "/terms", "/offer", "/analytics-consent"):
            response = client.get(path)
            assert response.status_code == 200
            assert response.headers["x-content-type-options"] == "nosniff"
            assert response.headers["x-frame-options"] == "DENY"
            assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
            assert response.headers["permissions-policy"] == "camera=(), microphone=(), geolocation=()"
            assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
            assert f'<link rel="canonical" href="https://rec.2brain.pro{path}">' in response.text
            assert 'property="og:title"' in response.text
            assert 'property="og:locale" content="ru_RU"' in response.text
            assert 'name="twitter:title"' in response.text

        robots = client.get("/robots.txt")
        sitemap = client.get("/sitemap.xml")

    assert robots.status_code == 200
    assert "Sitemap: https://rec.2brain.pro/sitemap.xml" in robots.text
    assert sitemap.status_code == 200
    for path in ("/", "/download", "/privacy", "/cookies", "/terms", "/offer", "/analytics-consent"):
        assert f"https://rec.2brain.pro{path}" in sitemap.text


def test_public_stylesheet_uses_the_preloaded_font_fingerprints() -> None:
    css = (PUBLIC_STATIC_DIR / "landing.css").read_text(encoding="utf-8")

    with TestClient(create_app(Settings())) as client:
        for subset in ("cyrillic", "latin"):
            url = public_static_asset_url(f"fonts/onest-{subset}.woff2")
            css_url = url.removeprefix(f"{PUBLIC_STATIC_URL}/")
            assert f"url('{css_url}')" in css

            font = client.get(url)
            assert font.status_code == 200
            assert font.headers["cache-control"] == "public, max-age=31536000, immutable"


def test_fingerprinted_public_static_assets_have_immutable_cache_only_with_version() -> None:
    app = create_app(Settings())
    with TestClient(app) as client:
        fingerprinted = client.get(public_static_asset_url("landing.css"))
        stable = client.get("/static/public/landing.css")

    assert fingerprinted.status_code == stable.status_code == 200
    assert fingerprinted.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert stable.headers["cache-control"] == "no-cache"


def _hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))


def _luminance(rgb: tuple[float, float, float]) -> float:
    def channel(v: float) -> float:
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(foreground: str, background: tuple[float, float, float]) -> float:
    lighter, darker = sorted(
        (_luminance(_hex_to_rgb(foreground)), _luminance(background)), reverse=True
    )
    return (lighter + 0.05) / (darker + 0.05)


def test_public_landing_css_has_no_text_below_12px() -> None:
    css = (PUBLIC_STATIC_DIR / "landing.css").read_text(encoding="utf-8")

    sizes = [int(size) for size in re.findall(r"font-size:\s*(\d+)px", css)]
    assert sizes and min(sizes) >= 12


def test_public_price_condition_text_is_readable() -> None:
    css = (PUBLIC_STATIC_DIR / "landing.css").read_text(encoding="utf-8")
    rule = re.search(r"\.price-foot\s*\{([^}]*)\}", css)
    assert rule
    size = re.search(r"font-size:\s*(\d+)px", rule.group(1))
    color = re.search(r"color:\s*(#[0-9a-fA-F]{6})", rule.group(1))
    assert size and color
    # Price card background: rgba(255,255,255,.82) over the pale purple section.
    card = tuple(255 * 0.82 + c * 0.18 for c in _hex_to_rgb("#eee7ff"))
    assert int(size.group(1)) >= 13
    assert _contrast(color.group(1), card) >= 4.5


def _blend(foreground: str, alpha: float, background: str) -> tuple[float, float, float]:
    fg, bg = _hex_to_rgb(foreground), _hex_to_rgb(background)
    return tuple(fg[i] * alpha + bg[i] * (1 - alpha) for i in range(3))  # type: ignore[return-value]


def _hero_figure() -> str:
    template = (PUBLIC_TEMPLATE_DIR / "landing.html").read_text(encoding="utf-8")
    match = re.search(r"<figure[^>]*data-hero-product.*?</figure>", template, re.S)
    assert match, "the hero has no product illustration"
    return match.group(0)


def test_hero_product_packshot_uses_local_responsive_assets_and_honest_caption() -> None:
    figure = _hero_figure()

    # Local fingerprinted responsive <picture> only: no external URLs, iframes, videos, or inline styles.
    for forbidden in (
        "<video",
        "<iframe",
        "http://",
        "https://",
        "style=",
    ):
        assert forbidden not in figure
    assert "krisp" not in figure.lower()
    assert "graf-hero-packshot.png" in figure
    assert "graf-hero-packshot-mobile.png" in figure
    assert 'media="(max-width: 680px)"' in figure
    assert 'width="1600"' in figure and 'height="1000"' in figure

    # Descriptive Russian alt text and caption explicitly noting fictional demonstration data.
    alts = re.findall(r'alt="([^"]+)"', figure)
    assert len(alts) == 1
    assert re.search(r"[А-Яа-я]{4}", alts[0]) and "вымышлен" in alts[0]

    caption = re.search(r"<figcaption>(.*?)</figcaption>", figure, re.S)
    assert caption and "вымышлены" in caption.group(1)


def test_hero_product_packshot_keeps_the_public_spelling() -> None:
    # The public pages are written without the letter yo; the hero packshot markup follows.
    assert "ё" not in _hero_figure().lower()


def test_hero_product_caption_and_download_facts_are_readable() -> None:
    css = (PUBLIC_STATIC_DIR / "landing.css").read_text(encoding="utf-8")

    # The caption and the download facts sit on the page background.
    night = "#090b12"
    for selector in (r"\.hero-product figcaption", r"\.platform-description \.platform-file-facts"):
        rule = re.search(selector + r"\s*\{([^}]*)\}", css)
        assert rule, selector
        alpha = re.search(r"color:\s*rgba\(255,\s*255,\s*255,\s*([\d.]+)\)", rule.group(1))
        size = re.search(r"font-size:\s*(\d+)px", rule.group(1))
        assert alpha and size and int(size.group(1)) >= 12
        text = _blend("#ffffff", float(alpha.group(1)), night)
        lighter = _luminance(text)
        darker = _luminance(_hex_to_rgb(night))
        assert (lighter + 0.05) / (darker + 0.05) >= 4.5, selector


def test_hero_keeps_three_benefits_next_to_the_product_illustration() -> None:
    template = (PUBLIC_TEMPLATE_DIR / "landing.html").read_text(encoding="utf-8")
    hero = template[template.index('id="top"') : template.index('id="for-whom"')]

    assert hero.index("data-hero-product") < hero.index('class="hero-benefits"')
    assert hero.count("<li><span>0") == 3


def test_favicons_support_get_and_head_and_svg_asset() -> None:
    app = create_app(Settings(public_base_url="https://rec.2brain.pro"))
    with TestClient(app) as client:
        for path, expected_ct in (
            ("/favicon.ico", "image/x-icon"),
            ("/favicon.svg", "image/svg+xml"),
            ("/apple-touch-icon.png", "image/png"),
            ("/apple-touch-icon-precomposed.png", "image/png"),
        ):
            get_resp = client.get(path)
            assert get_resp.status_code == 200, path
            assert expected_ct in get_resp.headers["content-type"]
            assert get_resp.content

            head_resp = client.head(path)
            assert head_resp.status_code == 200, path
            assert expected_ct in head_resp.headers["content-type"]
            assert head_resp.content == b""


def test_public_mcp_landing_block_bilingual_help_and_catalog_redirects() -> None:
    app = create_app(Settings(public_base_url="https://rec.2brain.pro"))
    with TestClient(app) as client:
        landing = client.get("/")
        assert landing.status_code == 200
        assert 'id="mcp-showcase-title"' in landing.text
        assert 'href="/help/mcp"' in landing.text

        help_mcp = client.get("/help/mcp")
        assert help_mcp.status_code == 200
        assert "Подключение ИИ-агентов к встречам GRAF" in help_mcp.text
        assert 'id="en" lang="en"' in help_mcp.text
        assert "GRAF MCP Server — Connect Your Meetings to AI" in help_mcp.text
        assert "https://rec.2brain.pro/mcp" in help_mcp.text
        assert "cursor://anysphere.cursor-deeplink/mcp/install?name=graf&amp;config=" in help_mcp.text
        assert "vscode:mcp/install?" in help_mcp.text
        assert 'href="/download"' in help_mcp.text

        sitemap = client.get("/sitemap.xml")
        assert "https://rec.2brain.pro/help/mcp" in sitemap.text
        llms = client.get("/llms.txt")
        assert "https://rec.2brain.pro/help/mcp" in llms.text

        redirect_default = client.get("/go/claude", follow_redirects=False)
        assert redirect_default.status_code == 302
        assert redirect_default.headers["location"] == "/?utm_source=claude_directory&utm_medium=mcp_directory&utm_campaign=graf_mcp"
        assert redirect_default.headers["cache-control"] == "no-store"

        redirect_download = client.get("/go/mcp-registry?to=download", follow_redirects=False)
        assert redirect_download.status_code == 302
        assert redirect_download.headers["location"] == "/download?utm_source=mcp_registry&utm_medium=mcp_directory&utm_campaign=graf_mcp"

        redirect_mcp = client.get("/go/smithery?to=mcp", follow_redirects=False)
        assert redirect_mcp.status_code == 302
        assert redirect_mcp.headers["location"] == "/help/mcp?utm_source=smithery&utm_medium=mcp_directory&utm_campaign=graf_mcp"

        assert client.get("/go/unknown-channel", follow_redirects=False).status_code == 404
        assert client.get("/go/claude?to=https://evil.test", follow_redirects=False).status_code == 404
