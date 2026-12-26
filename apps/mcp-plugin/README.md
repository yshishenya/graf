# GRAF MCP Plugin

Official read-only MCP plugin for **GRAF** (`https://rec.2brain.pro/mcp`) — connect your AI agents to your meeting summaries, speaker-attributed transcripts, and full-text meeting search using OAuth 2.1 + PKCE.

## Capabilities (Read-Only)

- `graf_status` — verify connection and active workspace.
- `graf_list_meetings` — list meetings by title or date range.
- `graf_get_meeting` — read meeting metadata, speakers, and material states.
- `graf_get_summary` — read published meeting summaries.
- `graf_get_transcript` — read paginated transcripts with speakers and timestamps.
- `graf_search` — search across accessible summaries and transcripts.

GRAF MCP access is strictly read-only: agents cannot record, modify, delete, or share meetings, and audio files are never exposed.

## Install

### Claude Code

```bash
claude plugin marketplace add yshishenya/graf-mcp-plugin
claude plugin install graf@graf-mcp-plugin
```

Or add the remote MCP server directly:

```bash
claude mcp add --transport http --scope user graf https://rec.2brain.pro/mcp
claude mcp login graf
```

### Gemini CLI

```bash
gemini extensions install https://github.com/yshishenya/graf-mcp-plugin
```

Then run `/mcp auth graf` inside Gemini CLI.

### Antigravity

Install this plugin or add `https://rec.2brain.pro/mcp` under `mcpServers.graf.url` in `~/.gemini/config/mcp_config.json`.

### ChatGPT / Codex (OpenAI Plugin Directory)

Build the OpenAI submission archive locally:

```bash
./scripts/build-openai-zip.sh
```

Or add directly in Codex CLI:

```bash
codex mcp add graf --url https://rec.2brain.pro/mcp
codex mcp login graf
```

## Documentation & Privacy

- Setup guide: https://rec.2brain.pro/help/mcp
- Privacy policy (AI agents & cross-border transfer): https://rec.2brain.pro/privacy#privacy-ai-agents
- Support: support@2brain.pro
