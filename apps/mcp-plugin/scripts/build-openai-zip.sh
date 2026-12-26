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
  "version": "1.0.0",
  "description": "Read-only access to your GRAF meeting summaries, transcripts, and full-text search via OAuth MCP.",
  "author": {
    "name": "GRAF",
    "url": "https://rec.2brain.pro"
  },
  "homepage": "https://rec.2brain.pro/help/mcp",
  "repository": "https://github.com/yshishenya/graf-mcp-plugin",
  "license": "MIT",
  "keywords": [
    "graf",
    "meetings",
    "transcripts",
    "summaries",
    "mcp"
  ],
  "mcpServers": "./.mcp.json",
  "skills": "./skills/",
  "interface": {
    "displayName": "GRAF",
    "shortDescription": "Summaries, transcripts, and search across your GRAF meetings",
    "longDescription": "Connect your GRAF account over read-only OAuth MCP to search meetings, read published summaries, and inspect speaker-attributed transcripts.",
    "developerName": "GRAF",
    "category": "Productivity",
    "capabilities": ["Interactive", "Read"],
    "websiteURL": "https://rec.2brain.pro",
    "privacyPolicyURL": "https://rec.2brain.pro/privacy#privacy-ai-agents",
    "termsOfServiceURL": "https://rec.2brain.pro/terms",
    "defaultPrompt": [
      "Show the summary and action items from my latest GRAF meeting",
      "Find where we discussed deadlines in recent GRAF meetings",
      "List my GRAF meetings from this week"
    ],
    "brandColor": "#14B8A6",
    "composerIcon": "./assets/logo.svg",
    "logo": "./assets/logo.svg"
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
