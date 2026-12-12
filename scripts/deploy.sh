#!/usr/bin/env bash
# Ручная выкладка master в production: одна команда, без ожидания CI.
#
#   scripts/deploy.sh            выложить текущий master
#   scripts/deploy.sh --dry-run  только проверить, ничего не менять
#   scripts/deploy.sh --no-release  выложить без тега и GitHub Release
#
# После успешной выкладки команда ставит тег vГГГГ.ММ.ДД.N и публикует GitHub Release
# с русскими заметками (scripts/publish_manual_release.py).
#
# Нужен чистый checkout ветки master, равный origin/master. Дальше всё делает
# infra/scripts/cd-remote.sh: резервная копия, сборка образов, запуск, проверки
# работоспособности. Решение о том, что коммит годится, принимает владелец.
set -euo pipefail

cd "$(dirname "$0")/.."
dry_run=0
release=1
case "${1:-}" in
  "") ;;
  --dry-run) dry_run=1 ;;
  --no-release) release=0 ;;
  *) echo "usage: scripts/deploy.sh [--dry-run|--no-release]" >&2; exit 2 ;;
esac

git fetch --quiet origin master
if [[ "$(git branch --show-current)" != "master" ]]; then
  echo "deploy: нужна ветка master (сейчас $(git branch --show-current))" >&2
  exit 1
fi
if [[ -n "$(git status --porcelain --untracked-files=all)" ]]; then
  echo "deploy: в рабочей папке есть несохранённые изменения" >&2
  exit 1
fi
if [[ "$(git rev-parse HEAD)" != "$(git rev-parse origin/master)" ]]; then
  echo "deploy: master не совпадает с origin/master; выполните git pull --ff-only" >&2
  exit 1
fi

started=$SECONDS
echo "deploy: коммит $(git rev-parse --short HEAD)"
infra/scripts/cd-remote.sh --dry-run --branch master
if [[ "$dry_run" == "1" ]]; then
  exit 0
fi
infra/scripts/cd-remote.sh --execute --manual --branch master
echo "deploy_result=pass total_seconds=$((SECONDS - started)) sha=$(git rev-parse HEAD)"
if [[ "$release" == "1" ]]; then
  if ! python3 scripts/publish_manual_release.py; then
    echo "deploy: выкладка прошла, но тег и выпуск не опубликованы; повторите: python3 scripts/publish_manual_release.py" >&2
    exit 3
  fi
fi
