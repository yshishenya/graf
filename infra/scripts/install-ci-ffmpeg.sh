#!/usr/bin/env bash
# Install ffmpeg on a GitHub-hosted runner when it is missing (F304).
#
#   source infra/scripts/install-ci-ffmpeg.sh && install_ci_ffmpeg
#
# The package lists come from the runner's own sources, among them third-party
# repositories that now and then answer with a transient error (for example
# "403 Forbidden" for a signed index). One such answer used to fail the whole
# full check although no test had run. The same commands are therefore tried
# again a few times with a pause. Nothing is weakened: signatures and checksums
# stay checked by apt, and no source is skipped or trusted without a signature
# (no --fix-missing, no allow-unauthenticated, no allow-insecure-repositories).
# It is a function so that a failure ends only the caller's step, with status 100.

install_ci_ffmpeg() {
  local attempts="${GRAF_APT_ATTEMPTS:-3}" pause="${GRAF_APT_PAUSE_SECONDS:-20}" attempt
  if [[ ! "$attempts" =~ ^[1-5]$ || ! "$pause" =~ ^[0-9]{1,3}$ ]]; then
    echo 'ci_ffmpeg=blocked reason=invalid_retry_settings' >&2
    return 2
  fi
  if command -v ffmpeg >/dev/null 2>&1 && command -v ffprobe >/dev/null 2>&1; then
    echo 'ci_ffmpeg=present'
    return 0
  fi
  for attempt in $(seq 1 "$attempts"); do
    if sudo apt-get update && sudo apt-get install -y --no-install-recommends ffmpeg; then
      echo "ci_ffmpeg=installed attempts=$attempt"
      return 0
    fi
    if [[ "$attempt" -lt "$attempts" ]]; then
      echo "ci_ffmpeg=retry attempt=$attempt reason=apt_failed" >&2
      sleep "$pause"
    fi
  done
  echo "ci_ffmpeg=failed attempts=$attempts" >&2
  return 100
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  set -euo pipefail
  install_ci_ffmpeg
fi
