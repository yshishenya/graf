# GRAF (ГРАФ)

Official read-only MCP plugin for **GRAF**, a bot-free meeting capture and transcription workspace for macOS and Windows. Capture calls in Zoom, Google Meet, Microsoft Teams, Telegram, Yandex Telemost, or browser meetings via the separate GRAF desktop app (or upload recordings in your browser), then query summaries, action items, and speaker-attributed transcripts directly in Claude.

Get started at [rec.2brain.pro](https://rec.2brain.pro).

## По-русски (ГРАФ)

Подключите ваши встречи GRAF к Claude. Отдельное настольное приложение GRAF для macOS и Windows записывает звонки в любом приложении без ботов в списке участников и готовит расшифровки по спикерам, итоги и задачи с таймкодами. Этот плагин даёт Claude безопасный доступ только на чтение по OAuth 2.1.

Подробности и установка приложения: [rec.2brain.pro](https://rec.2brain.pro).

## Included Skills

- **Meeting Summary** — pull the published summary, key decisions, action items, owners, and direct GRAF meeting link by title or date.
- **Search Decisions** — search across accessible transcripts and summaries to find exact speaker quotes, dates, and timestamps.

## Included Tools (Strictly Read-Only)

- `graf_status` — verify the connected GRAF workspace and available meeting materials.
- `graf_list_meetings` — browse and filter accessible meetings by title or date range.
- `graf_get_meeting` — inspect meeting metadata, speakers, and summary/transcript readiness.
- `graf_get_summary` — read published meeting summaries with direct links back to GRAF.
- `graf_get_transcript` — read paginated transcripts with speaker labels and timestamps.
- `graf_search` — search across summaries and transcripts in English and Russian.

## Participant Notice, Security & Privacy

- Meeting capture is performed solely by the separate GRAF desktop app when explicitly started by the user with a persistent visible recording indicator; before recording begins, GRAF Terms of Service (Section 5) and the in-app recording notice require informing all meeting participants and obtaining their consent.
- All MCP tools in this plugin are strictly read-only. Raw audio files are never exposed over MCP, and the plugin cannot record, modify, share, or delete meetings.
- Access requires explicit OAuth 2.1 authorization with PKCE and can be revoked immediately in GRAF Settings → AI Agents.

## Documentation & Support

- [GRAF Website](https://rec.2brain.pro)
- [MCP Setup Guide](https://rec.2brain.pro/help/mcp)
- [Privacy Policy](https://rec.2brain.pro/privacy#privacy-ai-agents)
- [Terms of Service](https://rec.2brain.pro/terms)
- Support: support@2brain.pro
