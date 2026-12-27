# GRAF

Official read-only plugin for **GRAF**, a meeting capture and transcription workspace for macOS and Windows that turns calls in Zoom, Google Meet, Microsoft Teams, and Telegram into structured summaries and speaker-attributed transcripts.

## По-русски (ГРАФ)

Официальный плагин GRAF с доступом только на чтение по OAuth 2.1: читайте итоги встреч, задачи и расшифровки по спикерам с таймкодами прямо в Claude.

## Participant Notice & Consent

Before recording begins in the separate GRAF desktop app, a built-in recording notice and consent step (and GRAF Terms of Service, Section 5) requires the user to clearly inform all meeting participants that the call is being recorded and obtain their consent. Recording starts only on explicit user action and displays a persistent visible recording indicator for the entire duration of the call.

## Included Tools (Read-Only)

- `graf_status` — verify your connected workspace and available capabilities.
- `graf_list_meetings` — browse and filter meetings by title or date range.
- `graf_get_meeting` — inspect meeting metadata, speakers, and summary/transcript readiness.
- `graf_get_summary` — read published meeting summaries with direct links back to GRAF.
- `graf_get_transcript` — read paginated transcripts with speaker labels and millisecond timestamps.
- `graf_search` — search across accessible summaries and transcripts for specific topics, quotes, or decisions.

## Included Skills

- **Meeting Summary** — fetch a published meeting summary with key decisions, action items, owners, and a direct meeting link.
- **Search Decisions** — locate where a topic, agreement, or decision was discussed across meetings with speaker quotes and timestamps.

## Security & Privacy

- All tools are strictly read-only. GRAF never modifies, deletes, records, or shares meetings through this integration, and raw audio files are never exposed.
- Access requires explicit OAuth 2.1 sign-in and user consent. Connections can be revoked at any time in GRAF Settings → AI Agents.

## Documentation & Support

- [Documentation](https://rec.2brain.pro/help/mcp)
- [Privacy Policy](https://rec.2brain.pro/privacy#privacy-ai-agents)
- [Terms of Service](https://rec.2brain.pro/terms)
- Support: support@2brain.pro
