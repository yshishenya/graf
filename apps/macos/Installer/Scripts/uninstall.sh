#!/usr/bin/env sh
set -eu

APP_PATH="/Applications/GRAF.app"

if [ -d "$APP_PATH" ]; then
  rm -rf "$APP_PATH"
fi

echo "uninstall-succeeded"
