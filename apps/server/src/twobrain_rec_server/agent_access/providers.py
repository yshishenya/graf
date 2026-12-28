"""Declarative registry of supported AI agent providers (extensible pool for web & desktop)."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from typing import Literal
from urllib.parse import quote

from twobrain_rec_server.i18n import t

ProviderKind = Literal["web_catalog", "ide_deeplink", "local_cli", "local_config"]

# Проверенные официальные домены CIMD для понятной подписи на экране согласия и в списке.
KNOWN_VERIFIED_HOSTS: dict[str, str] = {
    "claude.ai": "Claude",
    "anthropic.com": "Anthropic",
    "chatgpt.com": "OpenAI",
    "openai.com": "OpenAI",
    "cursor.com": "Cursor",
    "cursor.sh": "Cursor",
    "code.visualstudio.com": "VS Code",
    "visualstudio.com": "VS Code",
    "vscode.dev": "VS Code",
    "antigravity.google": "Antigravity",
    "raycast.com": "Raycast",
    "windsurf.com": "Windsurf",
    "codeium.com": "Windsurf",
}


def known_verified_host_label(verified_host: str | None) -> str | None:
    if not verified_host:
        return None
    host = verified_host.strip().lower()
    if host in KNOWN_VERIFIED_HOSTS:
        return KNOWN_VERIFIED_HOSTS[host]
    for domain, label in KNOWN_VERIFIED_HOSTS.items():
        if host.endswith(f".{domain}"):
            return label
    return None


@dataclass(frozen=True, slots=True)
class AgentProviderCard:
    id: str
    name: str
    subtitle: str
    kind: ProviderKind
    action_label: str
    desktop_action_label: str
    href: str | None = None
    command: str | None = None
    followup_command: str | None = None
    followup_hint: str | None = None
    config_path: str | None = None
    config_snippet: str | None = None
    plugin_command: str | None = None
    manual_note: str | None = None
    status_note: str | None = None
    verified_hosts: tuple[str, ...] = ()
    name_markers: tuple[str, ...] = ()
    secondary: bool = False


def build_cursor_deeplink(server_url: str) -> str:
    # По официальной документации Cursor в config передаётся внутренний объект сервера без обёртки mcpServers.
    raw = json.dumps({"url": server_url}, separators=(",", ":")).encode("utf-8")
    encoded = quote(base64.b64encode(raw).decode("ascii"), safe="")
    return f"cursor://anysphere.cursor-deeplink/mcp/install?name=graf&config={encoded}"


def build_vscode_deeplink(server_url: str) -> str:
    payload = json.dumps(
        {"name": "graf", "type": "http", "url": server_url},
        separators=(",", ":"),
    )
    return f"vscode:mcp/install?{quote(payload, safe='')}"


def build_agent_providers(
    server_url: str,
    *,
    claude_directory_url: str | None = None,
    chatgpt_directory_url: str | None = None,
    plugin_repo_url: str = "https://github.com/yshishenya/graf-mcp-plugin",
) -> tuple[AgentProviderCard, ...]:
    """Build the ordered provider catalog. Adding a new agent only appends one descriptor here."""
    claude_href = (claude_directory_url or "https://claude.ai/directory/graf").strip()
    chatgpt_href = chatgpt_directory_url.strip() if chatgpt_directory_url else None
    antigravity_snippet = json.dumps(
        {"mcpServers": {"graf": {"url": server_url}}},
        indent=2,
        ensure_ascii=False,
    )
    windsurf_snippet = json.dumps(
        {"mcpServers": {"graf": {"serverUrl": server_url}}},
        indent=2,
        ensure_ascii=False,
    )
    return (
        AgentProviderCard(
            id="claude_web",
            name="Claude",
            subtitle=t(
                "Сайт, приложение на компьютере и мобильный Claude.",
                "Web, desktop, and mobile Claude.",
            ),
            kind="web_catalog",
            action_label=t("Открыть в Claude", "Open in Claude"),
            desktop_action_label=t("Открыть в Claude", "Open in Claude"),
            href=claude_href,
            manual_note=t(
                "Если подключаете вручную: Customize → Connectors → Add custom connector и вставьте адрес сервера ниже.",
                "To connect manually: Customize → Connectors → Add custom connector and paste the server URL below.",
            ),
            verified_hosts=("claude.ai", "anthropic.com"),
            name_markers=("claude",),
        ),
        AgentProviderCard(
            id="chatgpt_web",
            name="ChatGPT",
            subtitle=t(
                "Веб-версия и приложение ChatGPT (общий каталог с Codex).",
                "ChatGPT web and desktop apps (shared catalog with Codex).",
            ),
            kind="web_catalog",
            action_label=t("Открыть в ChatGPT", "Open in ChatGPT"),
            desktop_action_label=t("Открыть в ChatGPT", "Open in ChatGPT"),
            href=chatgpt_href,
            status_note=None
            if chatgpt_href
            else t("Плагин на проверке OpenAI", "Plugin under OpenAI review"),
            manual_note=(
                t(
                    "Откройте GRAF в каталоге плагинов OpenAI и подтвердите вход. "
                    "В корпоративном пространстве установку может разрешать только администратор.",
                    "Open GRAF in the OpenAI plugin directory and confirm sign-in. "
                    "In enterprise ChatGPT workspaces, installation may require an administrator.",
                )
                if chatgpt_href
                else t(
                    "Пока плагин проходит проверку OpenAI, подключите GRAF вручную: "
                    "в настройках ChatGPT откройте Connectors / Apps → Add custom connector и вставьте адрес сервера ниже.",
                    "While the plugin is under OpenAI review, connect GRAF manually: "
                    "open ChatGPT Settings → Connectors / Apps → Add custom connector and paste the server URL below.",
                )
            ),
            verified_hosts=("chatgpt.com", "openai.com"),
            name_markers=("chatgpt", "openai"),
        ),
        AgentProviderCard(
            id="claude_code",
            name="Claude Code",
            subtitle=t(
                "Агент в терминале от Anthropic.",
                "Anthropic's terminal coding agent.",
            ),
            kind="local_cli",
            action_label=t("Скопировать команду", "Copy command"),
            desktop_action_label=t("Подключить", "Connect"),
            command=f"claude mcp add --transport http --scope user graf {server_url} ; claude mcp login graf",
            plugin_command=f"claude plugin marketplace add {plugin_repo_url}",
            verified_hosts=("claude.ai", "anthropic.com"),
            name_markers=("claude code", "claude-code"),
        ),
        AgentProviderCard(
            id="codex",
            name="Codex",
            subtitle=t(
                "Приложение и терминальный агент OpenAI.",
                "OpenAI's desktop and terminal agent.",
            ),
            kind="local_cli",
            action_label=t("Скопировать команду", "Copy command"),
            desktop_action_label=t("Подключить", "Connect"),
            command=f"codex mcp add graf --url {server_url} && codex mcp login graf",
            verified_hosts=("chatgpt.com", "openai.com"),
            name_markers=("codex",),
        ),
        AgentProviderCard(
            id="cursor",
            name="Cursor",
            subtitle=t(
                "Редактор кода с поддержкой MCP в один клик.",
                "Code editor with one-click MCP support.",
            ),
            kind="ide_deeplink",
            action_label=t("Подключить в Cursor", "Connect in Cursor"),
            desktop_action_label=t("Подключить", "Connect"),
            href=build_cursor_deeplink(server_url),
            verified_hosts=("cursor.com", "cursor.sh"),
            name_markers=("cursor",),
        ),
        AgentProviderCard(
            id="vscode",
            name="VS Code",
            subtitle=t(
                "GitHub Copilot и встроенный MCP в VS Code.",
                "GitHub Copilot and built-in MCP in VS Code.",
            ),
            kind="ide_deeplink",
            action_label=t("Подключить в VS Code", "Connect in VS Code"),
            desktop_action_label=t("Подключить", "Connect"),
            href=build_vscode_deeplink(server_url),
            verified_hosts=("code.visualstudio.com", "visualstudio.com", "vscode.dev"),
            name_markers=("visual studio code", "vs code", "vscode"),
        ),
        AgentProviderCard(
            id="gemini_cli",
            name="Gemini CLI",
            subtitle=t(
                "Терминальный агент Google.",
                "Google's terminal agent.",
            ),
            kind="local_cli",
            action_label=t("Скопировать команду", "Copy command"),
            desktop_action_label=t("Добавить в Gemini CLI", "Add to Gemini CLI"),
            command=f"gemini mcp add --scope user --transport http graf {server_url}",
            followup_command="/mcp auth graf",
            followup_hint=t(
                "После добавления откройте Gemini CLI и выполните команду входа:",
                "After adding, open Gemini CLI and run the sign-in command:",
            ),
            plugin_command="gemini extensions install https://github.com/yshishenya/graf-gemini-extension",
            name_markers=("gemini",),
        ),
        AgentProviderCard(
            id="antigravity",
            name="Antigravity",
            subtitle=t(
                "Агентная среда Google Antigravity.",
                "Google Antigravity agentic environment.",
            ),
            kind="local_config",
            action_label=t("Скопировать конфиг", "Copy config"),
            desktop_action_label=t("Добавить в Antigravity", "Add to Antigravity"),
            config_path="~/.gemini/config/mcp_config.json",
            config_snippet=antigravity_snippet,
            followup_hint=t(
                "После добавления откройте Plugins → Installed → MCP Servers и нажмите Authenticate у GRAF.",
                "After adding, open Plugins → Installed → MCP Servers and click Authenticate next to GRAF.",
            ),
            verified_hosts=("antigravity.google",),
            name_markers=("antigravity",),
        ),
        AgentProviderCard(
            id="raycast",
            name="Raycast",
            subtitle=t(
                "Лаунчер на macOS с поддержкой удаленных MCP-серверов.",
                "macOS launcher with remote MCP server support.",
            ),
            kind="local_config",
            action_label=t("Скопировать адрес", "Copy URL"),
            desktop_action_label=t("Скопировать адрес", "Copy URL"),
            manual_note=t(
                "Откройте Raycast → Manage Servers → Install Server (Remote MCP), "
                "укажите название GRAF и адрес сервера ниже. Вход пройдет через браузер по OAuth.",
                "Open Raycast → Manage Servers → Install Server (Remote MCP), "
                "enter GRAF as the name and paste the server URL below. Sign-in completes in your browser via OAuth.",
            ),
            verified_hosts=("raycast.com",),
            name_markers=("raycast",),
            secondary=True,
        ),
        AgentProviderCard(
            id="windsurf",
            name="Windsurf",
            subtitle=t(
                "Редактор кода с поддержкой Streamable HTTP MCP.",
                "Code editor with Streamable HTTP MCP support.",
            ),
            kind="local_config",
            action_label=t("Скопировать конфиг", "Copy config"),
            desktop_action_label=t("Скопировать конфиг", "Copy config"),
            config_path="~/.codeium/windsurf/mcp_config.json",
            config_snippet=windsurf_snippet,
            followup_hint=t(
                "После сохранения откройте панель Cascade MCP, нажмите Refresh и подтвердите вход в браузере.",
                "After saving, open the Cascade MCP panel, click Refresh, and confirm sign-in in your browser.",
            ),
            verified_hosts=("windsurf.com", "codeium.com"),
            name_markers=("windsurf", "codeium"),
            secondary=True,
        ),
    )


def match_connection_provider_id(
    *,
    client_name: str,
    verified_host: str | None,
    providers: tuple[AgentProviderCard, ...],
) -> str | None:
    """Link an active connection row to a catalog provider card without letting spoofed names hijack verified hosts."""
    lowered_name = client_name.strip().lower()
    lowered_host = (verified_host or "").strip().lower()
    if lowered_host:
        matching_by_host = [
            provider
            for provider in providers
            if any(
                lowered_host == domain or lowered_host.endswith(f".{domain}")
                for domain in provider.verified_hosts
            )
        ]
        if not matching_by_host:
            # Foreign CIMD domain: never match an official provider card by spoofable client_name.
            return None
        if len(matching_by_host) == 1:
            return matching_by_host[0].id
        # Multiple providers share a verified vendor domain (e.g. claude.ai / openai.com): disambiguate by name.
        for provider in matching_by_host:
            if any(marker in lowered_name for marker in provider.name_markers):
                if provider.id == "claude_web" and "code" in lowered_name:
                    continue
                if provider.id == "chatgpt_web" and "codex" in lowered_name:
                    continue
                return provider.id
        return matching_by_host[0].id

    # DCR connection without verified_host: best-effort name match.
    for provider in providers:
        if any(marker in lowered_name for marker in provider.name_markers):
            if provider.id == "claude_web" and "code" in lowered_name:
                continue
            if provider.id == "chatgpt_web" and "codex" in lowered_name:
                continue
            return provider.id
    return None
