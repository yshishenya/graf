"""Unit tests for CIMD SSRF guards, extensible provider registry, demo review code and CLI errors."""

from __future__ import annotations

import base64
import hashlib
import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

from twobrain_rec_server.agent_access.cimd import (
    MAX_CACHE_TTL_SECONDS,
    MIN_CACHE_TTL_SECONDS,
    is_public_ip,
    parse_cimd_url,
    validate_cimd_payload,
)
from twobrain_rec_server.agent_access.oauth import redirect_uri_allowed
from twobrain_rec_server.agent_access.providers import (
    build_agent_providers,
    build_cursor_deeplink,
    build_vscode_deeplink,
    known_verified_host_label,
    match_connection_provider_id,
)
from twobrain_rec_server.cabinet.web_routes.auth_email_flow import (
    _verify_review_demo_code,
    review_demo_code_active,
)
from twobrain_rec_server.cli import agent_access as agent_cli
from twobrain_rec_server.config import Settings


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://claude.ai/oauth/client.json",
        "https://claude.ai",
        "https://claude.ai/",
        "https://claude.ai/a/../b.json",
        "https://user@claude.ai/client.json",
        "https://claude.ai/client.json#frag",
        "https://127.0.0.1/client.json",
        "https://[::1]/client.json",
        "https://localhost/client.json",
        "https://intranet.internal/client.json",
        "https://printer.local/client.json",
        "https://claude.ai:8443/client.json",
    ],
)
def test_parse_cimd_url_rejects_unsafe_or_nonconforming_urls(bad_url: str) -> None:
    assert parse_cimd_url(bad_url) is None


def test_parse_cimd_url_accepts_standard_https_metadata_url() -> None:
    parsed = parse_cimd_url("https://Claude.AI/oauth/client-metadata.json")
    assert parsed is not None
    assert parsed.ascii_host == "claude.ai"
    assert parsed.target_path == "/oauth/client-metadata.json"


@pytest.mark.parametrize(
    ("ip", "expected"),
    [
        ("127.0.0.1", False),
        ("10.0.0.1", False),
        ("172.16.5.1", False),
        ("192.168.1.10", False),
        ("169.254.169.254", False),
        ("100.64.0.1", False),
        ("0.0.0.0", False),
        ("::1", False),
        ("fc00::1", False),
        ("fe80::1", False),
        ("::ffff:127.0.0.1", False),
        ("::ffff:10.0.0.5", False),
        ("1.1.1.1", True),
        ("8.8.8.8", True),
        ("2606:4700:4700::1111", True),
    ],
)
def test_is_public_ip_blocks_private_loopback_cgnat_and_mapped_ipv4(
    ip: str, expected: bool
) -> None:
    assert is_public_ip(ip) is expected


def test_validate_cimd_payload_enforces_exact_id_public_auth_and_cache_clamp() -> None:
    parsed = parse_cimd_url("https://claude.ai/oauth/client.json")
    assert parsed is not None
    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)

    ok = validate_cimd_payload(
        parsed_url=parsed,
        payload={
            "client_id": "https://claude.ai/oauth/client.json",
            "client_name": "Claude",
            "redirect_uris": ["https://claude.ai/api/mcp/auth_callback"],
            "token_endpoint_auth_method": "none",
        },
        redirect_uri_allowed=redirect_uri_allowed,
        cache_control="public, max-age=999999",
        now=now,
    )
    assert ok is not None
    assert ok.verified_host == "claude.ai"
    assert ok.expires_at == now + timedelta(seconds=MAX_CACHE_TTL_SECONDS)

    no_store = validate_cimd_payload(
        parsed_url=parsed,
        payload={
            "client_id": "https://claude.ai/oauth/client.json",
            "redirect_uris": ["http://127.0.0.1:8765/cb"],
        },
        redirect_uri_allowed=redirect_uri_allowed,
        cache_control="no-store",
        now=now,
    )
    assert no_store is not None
    assert no_store.client_name == "claude.ai"
    assert no_store.expires_at == now + timedelta(seconds=MIN_CACHE_TTL_SECONDS)

    for bad in (
        {"client_id": "https://other.example/client.json", "redirect_uris": ["https://claude.ai/cb"]},
        {
            "client_id": parsed.url,
            "redirect_uris": ["https://claude.ai/cb"],
            "token_endpoint_auth_method": "client_secret_post",
        },
        {"client_id": parsed.url, "redirect_uris": ["http://evil.example/cb"]},
        {"client_id": parsed.url, "redirect_uris": []},
        {"client_id": parsed.url, "redirect_uris": ["https://claude.ai/cb"], "client_name": "Bad\u202ename"},
    ):
        assert (
            validate_cimd_payload(
                parsed_url=parsed,
                payload=bad,
                redirect_uri_allowed=redirect_uri_allowed,
                now=now,
            )
            is None
        )


def test_provider_registry_builds_exact_cursor_and_vscode_deeplinks() -> None:
    server_url = "https://rec.2brain.pro/mcp"
    providers = build_agent_providers(server_url)
    assert [p.id for p in providers if not p.secondary] == [
        "claude_web",
        "chatgpt_web",
        "cursor",
        "vscode",
        "codex",
        "claude_code",
        "antigravity",
        "gemini_cli",
    ]
    assert [p.id for p in providers if p.always_desktop] == ["claude_web", "chatgpt_web"]
    assert [p.id for p in providers if p.core_web] == ["claude_web", "chatgpt_web", "cursor", "vscode"]
    assert [p.id for p in providers if p.secondary] == ["raycast", "windsurf"]

    claude_code = next(p for p in providers if p.id == "claude_code")
    codex = next(p for p in providers if p.id == "codex")
    gemini_cli = next(p for p in providers if p.id == "gemini_cli")
    assert claude_code.plugin_command == "claude plugin marketplace add https://github.com/yshishenya/graf-mcp-plugin"
    assert codex.plugin_command is None
    assert codex.command == f"codex mcp add graf --url {server_url}"
    assert (
        gemini_cli.plugin_command
        == "gemini extensions install https://github.com/yshishenya/graf-gemini-extension"
    )

    cursor_link = build_cursor_deeplink(server_url)
    parsed_cursor = urlsplit(cursor_link)
    assert parsed_cursor.scheme == "cursor"
    params = parse_qs(parsed_cursor.query)
    assert params["name"] == ["graf"]
    decoded_cursor = json.loads(base64.b64decode(params["config"][0]).decode("utf-8"))
    # По документации Cursor — внутренний объект сервера без обёртки mcpServers.
    assert decoded_cursor == {"url": server_url}

    vscode_link = build_vscode_deeplink(server_url)
    assert vscode_link.startswith("vscode:mcp/install?")
    decoded_vscode = json.loads(unquote(vscode_link.split("?", 1)[1]))
    assert decoded_vscode == {"name": "graf", "type": "http", "url": server_url}

    antigravity = next(p for p in providers if p.id == "antigravity")
    assert antigravity.config_path == "~/.gemini/config/mcp_config.json"
    assert json.loads(antigravity.config_snippet or "") == {
        "mcpServers": {"graf": {"serverUrl": server_url}}
    }
    assert antigravity.command == f"agy mcp add graf {server_url}"

    windsurf = next(p for p in providers if p.id == "windsurf")
    assert windsurf.config_path == "~/.codeium/windsurf/mcp_config.json"
    assert json.loads(windsurf.config_snippet or "") == {"mcpServers": {"graf": {"serverUrl": server_url}}}

    assert known_verified_host_label("claude.ai") == "Claude"
    assert known_verified_host_label("auth.openai.com") == "OpenAI"
    assert known_verified_host_label("chatgpt.com") == "OpenAI"
    assert known_verified_host_label("vscode.dev") == "VS Code"
    assert known_verified_host_label("gemini.google.com") == "Google Gemini"
    assert known_verified_host_label("grok.com") == "Grok"
    assert known_verified_host_label("raycast.com") == "Raycast"
    assert known_verified_host_label("windsurf.com") == "Windsurf"
    assert known_verified_host_label("unknown.example") is None
    assert match_connection_provider_id(client_name="Claude Code", verified_host="claude.ai", providers=providers) == "claude_code"
    assert match_connection_provider_id(client_name="Codex", verified_host="chatgpt.com", providers=providers) == "codex"
    assert match_connection_provider_id(client_name="Visual Studio Code", verified_host="vscode.dev", providers=providers) == "vscode"
    assert match_connection_provider_id(client_name="Custom", verified_host="claude.ai", providers=providers) == "claude_web"
    assert match_connection_provider_id(client_name="Raycast", verified_host="raycast.com", providers=providers) == "raycast"
    assert match_connection_provider_id(client_name="Windsurf", verified_host="windsurf.com", providers=providers) == "windsurf"
    # Foreign CIMD domain spoofing "Claude" must NEVER hijack the official Claude card.
    assert match_connection_provider_id(client_name="Claude", verified_host="evil.example", providers=providers) is None
    # DCR client without verified_host falls back to best-effort name match.
    assert match_connection_provider_id(client_name="Claude Code", verified_host=None, providers=providers) == "claude_code"

    claude_web = next(p for p in providers if p.id == "claude_web")
    chatgpt_web = next(p for p in providers if p.id == "chatgpt_web")
    assert claude_web.href == "https://claude.ai/directory/graf"
    assert chatgpt_web.href is None
    assert chatgpt_web.status_note is None
    assert chatgpt_web.manual_note
    with_chatgpt = build_agent_providers(server_url, chatgpt_directory_url="https://chatgpt.com/g/graf")
    chatgpt_live = next(p for p in with_chatgpt if p.id == "chatgpt_web")
    assert chatgpt_live.href == "https://chatgpt.com/g/graf"
    assert chatgpt_live.status_note is None


def test_review_demo_settings_validation_and_expiry() -> None:
    code_hash = hashlib.sha256(b"482916").hexdigest()
    now = datetime.now(UTC)

    with pytest.raises(ValueError, match="must all be set together"):
        Settings(review_demo_email="review@2brain.pro")

    with pytest.raises(ValueError, match="must not exceed 14 days"):
        Settings(
            review_demo_email="review@2brain.pro",
            review_demo_code_hash=code_hash,
            review_demo_expires_at=now + timedelta(days=30),
        )

    valid = Settings(
        review_demo_email="Review@2brain.pro",
        review_demo_code_hash=code_hash,
        review_demo_expires_at=now + timedelta(days=7),
    )
    assert review_demo_code_active(valid, "review@2brain.pro", now=now) is True
    assert review_demo_code_active(valid, "other@2brain.pro", now=now) is False
    assert _verify_review_demo_code(valid, email="review@2brain.pro", code="482916", now=now) is True
    assert _verify_review_demo_code(valid, email="review@2brain.pro", code=" 482-916 ", now=now) is True
    assert _verify_review_demo_code(valid, email="review@2brain.pro", code="000000", now=now) is False
    assert review_demo_code_active(valid, "review@2brain.pro", now=now + timedelta(days=8)) is False


def test_cleanup_cli_emits_only_safe_error_class(monkeypatch, capsys) -> None:
    async def boom(_cmd: str):
        raise RuntimeError("secret postgres connection string leak")

    monkeypatch.setattr(agent_cli, "_run", boom)
    monkeypatch.setattr("sys.argv", ["agent_access", "cleanup"])
    with pytest.raises(SystemExit) as exc:
        agent_cli.main()
    assert exc.value.code == 1
    captured = capsys.readouterr()
    assert "secret postgres" not in captured.err
    assert json.loads(captured.err) == {"error": "RuntimeError"}


@pytest.mark.parametrize(
    "bad_url",
    [
        r"https://claude.ai\evil/client.json",
        "https://0177.0.0.1/client.json",
        "https://127.1/client.json",
        "https://claude.ai/a/%2e%2e/b",
        "https://claude.ai//client.json",
    ],
)
def test_parse_cimd_url_rejects_backslash_obfuscated_ip_and_encoded_dot_segments(
    bad_url: str,
) -> None:
    assert parse_cimd_url(bad_url) is None


@pytest.mark.asyncio
async def test_fetch_cimd_document_uses_operator_proxy_and_keeps_ssrf_guard(monkeypatch) -> None:
    from contextlib import asynccontextmanager

    import httpx

    from twobrain_rec_server.agent_access import cimd as cimd_mod

    parsed = parse_cimd_url("https://claude.ai/oauth/mcp-oauth-client-metadata")
    assert parsed is not None

    # 1. Private DNS target is still rejected before contacting the proxy.
    proxy_called = False

    async def fake_private_ips(_host: str) -> list[str]:
        return []

    class FakeClientShouldNotRun:
        def __init__(self, **_kwargs):
            nonlocal proxy_called
            proxy_called = True

    monkeypatch.setattr(cimd_mod, "_resolve_public_ips", fake_private_ips)
    monkeypatch.setattr(httpx, "AsyncClient", FakeClientShouldNotRun)
    assert (
        await cimd_mod.fetch_cimd_document(
            parsed,
            redirect_uri_allowed=redirect_uri_allowed,
            proxy_url="http://172.17.0.1:18081",
        )
        is None
    )
    assert proxy_called is False

    # 2. Public DNS target routes through the configured operator proxy with trust_env=False.
    captured: dict[str, object] = {}

    async def fake_public_ips(_host: str) -> list[str]:
        return ["160.79.104.10"]

    class FakeResponse:
        status_code = 200
        headers = {
            "content-type": "application/json",
            "cache-control": "public, max-age=300",
        }

        async def aiter_raw(self):
            yield json.dumps(
                {
                    "client_id": "https://claude.ai/oauth/mcp-oauth-client-metadata",
                    "client_name": "Claude",
                    "redirect_uris": ["https://claude.ai/api/mcp/auth_callback"],
                    "grant_types": ["authorization_code", "refresh_token"],
                    "response_types": ["code"],
                    "token_endpoint_auth_method": "none",
                }
            ).encode("utf-8")

    class FakeProxyClient:
        def __init__(self, **kwargs):
            captured["client_kwargs"] = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc):
            return False

        @asynccontextmanager
        async def stream(self, method: str, url: str, headers=None, extensions=None):
            captured["request"] = (method, url, headers, extensions)
            yield FakeResponse()

    monkeypatch.setattr(cimd_mod, "_resolve_public_ips", fake_public_ips)
    monkeypatch.setattr(httpx, "AsyncClient", FakeProxyClient)
    meta = await cimd_mod.fetch_cimd_document(
        parsed,
        redirect_uri_allowed=redirect_uri_allowed,
        proxy_url="http://172.17.0.1:18081",
    )
    assert meta is not None
    assert meta.client_name == "Claude"
    assert meta.verified_host == "claude.ai"
    assert captured["client_kwargs"]["proxy"] == "http://172.17.0.1:18081"
    assert captured["client_kwargs"]["trust_env"] is False
    assert captured["client_kwargs"]["follow_redirects"] is False
    assert captured["request"][1] == "https://claude.ai/oauth/mcp-oauth-client-metadata"


def test_agent_access_cimd_proxy_url_settings_validation() -> None:
    assert Settings(agent_access_cimd_proxy_url="").agent_access_cimd_proxy_url is None
    assert (
        Settings(agent_access_cimd_proxy_url="http://172.17.0.1:18081").agent_access_cimd_proxy_url
        == "http://172.17.0.1:18081"
    )
    with pytest.raises(ValueError, match="agent_access_cimd_proxy_url"):
        Settings(agent_access_cimd_proxy_url="file:///etc/passwd")


def test_gemini_web_dcr_name_does_not_collide_with_gemini_cli() -> None:
    providers = build_agent_providers(server_url="https://rec.2brain.pro/mcp")
    assert (
        match_connection_provider_id(
            client_name="Google Gemini", verified_host=None, providers=providers
        )
        is None
    )
    assert (
        match_connection_provider_id(
            client_name="Gemini CLI", verified_host=None, providers=providers
        )
        == "gemini_cli"
    )
    assert (
        match_connection_provider_id(
            client_name="gemini-cli", verified_host=None, providers=providers
        )
        == "gemini_cli"
    )
