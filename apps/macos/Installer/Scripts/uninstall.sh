#!/usr/bin/env sh
set -eu

APP_PATH="/Applications/GRAF.app"
HOST_NAME="pro.2brain.graf.bridge.json"
APP_SUPPORT="${HOME}/Library/Application Support"

# Удаляем только манифесты Native Messaging, указывающие именно на /Applications/GRAF.app/
# (GRAF Dev.app и сторонние программы не затрагиваются).
for rel in \
  "Google/Chrome/NativeMessagingHosts" \
  "Yandex/YandexBrowser/NativeMessagingHosts" \
  "Microsoft Edge/NativeMessagingHosts" \
  "BraveSoftware/Brave-Browser/NativeMessagingHosts" \
  "Vivaldi/NativeMessagingHosts" \
  "com.operasoftware.Opera/NativeMessagingHosts" \
  "Arc/User Data/NativeMessagingHosts" \
  "Mozilla/NativeMessagingHosts"; do
  manifest="$APP_SUPPORT/$rel/$HOST_NAME"
  if [ -f "$manifest" ] &&
     grep -Fq "GRAF Desktop meeting metadata bridge" "$manifest" &&
     grep -Fq "/Applications/GRAF.app/Contents/Helpers/graf-browser-bridge-host" "$manifest"; then
    rm -f "$manifest"
  fi
done

STATE_FILE="$APP_SUPPORT/GRAF/MeetingDetection/browser-bridge-install-state.json"
if [ -f "$STATE_FILE" ]; then
  rm -f "$STATE_FILE"
fi

if [ -d "$APP_PATH" ]; then
  rm -rf "$APP_PATH"
fi

echo "uninstall-succeeded"
