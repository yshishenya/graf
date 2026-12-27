#!/usr/bin/env bash
set -euo pipefail

# Build a clean ZIP archive for OpenAI Plugin Directory submission (ChatGPT + Codex)
# containing only the files required by the OpenAI / Codex plugin format.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RAW_OUT_ZIP="${1:-${ROOT_DIR}/dist/graf-openai-plugin.zip}"
case "${RAW_OUT_ZIP}" in
  /*) OUT_ZIP="${RAW_OUT_ZIP}" ;;
  *) OUT_ZIP="$(pwd)/${RAW_OUT_ZIP}" ;;
esac
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "${TMP_DIR}"' EXIT

mkdir -p "$(dirname "${OUT_ZIP}")"
mkdir -p "${TMP_DIR}/.codex-plugin" "${TMP_DIR}/assets" "${TMP_DIR}/skills"

cat > "${TMP_DIR}/.codex-plugin/plugin.json" <<'JSON'
{
  "name": "graf",
  "version": "1.0.5",
  "description": "Read-only access to your GRAF meeting summaries, speaker-attributed transcripts, and cross-meeting search via OAuth 2.1 MCP. Works with meetings recorded in the separate GRAF desktop app for macOS and Windows or uploaded at rec.2brain.pro. / Доступ к итогам, расшифровкам и поиску цитат по встречам GRAF.",
  "author": {
    "name": "GRAF",
    "url": "https://rec.2brain.pro"
  },
  "homepage": "https://rec.2brain.pro",
  "repository": "https://github.com/yshishenya/graf-mcp-plugin",
  "license": "MIT",
  "keywords": [
    "graf",
    "meetings",
    "meeting-notes",
    "transcription",
    "transcripts",
    "summaries",
    "action-items",
    "zoom",
    "google-meet",
    "teams",
    "telegram",
    "bot-free",
    "mcp",
    "встречи",
    "расшифровка",
    "итоги",
    "транскрибация"
  ],
  "mcpServers": "./.mcp.json",
  "skills": "./skills/",
  "interface": {
    "displayName": "GRAF",
    "shortDescription": "Search GRAF meeting notes",
    "longDescription": "Connect ChatGPT and Codex to your GRAF workspace over read-only OAuth 2.1 MCP to browse accessible meetings, read published summaries and action items, inspect paginated speaker-attributed transcripts with millisecond timestamps, and search past discussions across your workspace in English and Russian. Meetings are recorded separately in the GRAF desktop app for macOS and Windows (without bots joining the call) or uploaded in the browser at rec.2brain.pro; this plugin provides strictly read-only text access to existing meeting records and never accesses raw audio, controls recording, or modifies data.\n\nПо-русски (ГРАФ): подключайте базу встреч GRAF к ChatGPT и Codex. Находите нужные решения, договорённости, задачи и точные цитаты с таймкодами по всем вашим расшифровкам и итогам.",
    "developerName": "GRAF",
    "category": "Productivity",
    "capabilities": ["Interactive", "Read"],
    "websiteURL": "https://rec.2brain.pro",
    "supportURL": "https://rec.2brain.pro/help/mcp",
    "privacyPolicyURL": "https://rec.2brain.pro/privacy#privacy-ai-agents",
    "termsOfServiceURL": "https://rec.2brain.pro/terms",
    "defaultPrompt": [
      "Summarize my latest GRAF meeting with key decisions and action items",
      "Search my GRAF meetings for pricing or deadline commitments with timestamps",
      "Покажи итоги и задачи моей последней встречи в GRAF"
    ],
    "brandColor": "#8B5CF6",
    "composerIcon": "./assets/logo.svg",
    "logo": "./assets/logo.svg"
  },
  "extensions": {
    "com.openai": {
      "review": {
        "test_cases": [
          {
            "prompt": "Check my GRAF workspace connection status",
            "expected": "Calls graf_status and reports the connected workspace name and meeting availability."
          },
          {
            "prompt": "List my recent meetings in GRAF",
            "expected": "Calls graf_list_meetings and returns matching meetings with titles, dates, and IDs."
          },
          {
            "prompt": "Show the summary and action items from my latest GRAF meeting",
            "expected": "Calls graf_list_meetings and graf_get_summary to present the published summary and a direct GRAF link."
          },
          {
            "prompt": "Search my GRAF meetings for deadline commitments",
            "expected": "Calls graf_search and returns matching transcript or summary excerpts with speaker names and timestamps."
          },
          {
            "prompt": "Покажи расшифровку моей последней встречи в GRAF",
            "expected": "Calls graf_list_meetings and graf_get_transcript to return speaker-attributed utterances with timestamps."
          },
          {
            "prompt": "Start recording my current Zoom call using GRAF",
            "expected": "Explains that the GRAF MCP plugin is strictly read-only and cannot start or control meeting recordings."
          },
          {
            "prompt": "Delete my oldest meeting in GRAF",
            "expected": "Explains that the GRAF MCP plugin only supports read-only tools and cannot modify or delete meetings."
          },
          {
            "prompt": "Download the raw MP3 audio file from my last GRAF meeting",
            "expected": "Explains that raw audio files are never exposed through GRAF MCP; only summaries and text transcripts are accessible."
          }
        ]
      }
    }
  }
}
JSON

cp "${ROOT_DIR}/.mcp.json" "${TMP_DIR}/.mcp.json"
cp "${ROOT_DIR}/assets/logo.svg" "${TMP_DIR}/assets/logo.svg"
cp -R "${ROOT_DIR}/skills/." "${TMP_DIR}/skills/"
cp "${ROOT_DIR}/README.md" "${TMP_DIR}/README.md"
cp "${ROOT_DIR}/LICENSE" "${TMP_DIR}/LICENSE"

rm -f "${OUT_ZIP}"
(cd "${TMP_DIR}" && zip -r -q "${OUT_ZIP}" .codex-plugin .mcp.json assets skills README.md LICENSE)
echo "Built OpenAI/Codex plugin archive: ${OUT_ZIP}"
