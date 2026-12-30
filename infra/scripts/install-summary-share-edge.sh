#!/usr/bin/env bash
set -euo pipefail
mode="${1:---dry-run}"
[[ "$mode" == --dry-run || "$mode" == --execute ]] || { echo 'usage: install-summary-share-edge.sh --dry-run|--execute' >&2; exit 2; }
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
site_source="$repo_root/infra/nginx/rec.2brain.pro.conf"
limit_source="$repo_root/infra/nginx/graf-summary-share-limit.conf"
site_target=/etc/nginx/sites-available/rec.2brain.pro.conf
limit_target=/etc/nginx/conf.d/graf-summary-share-limit.conf
api_host_port="${TWOBRAIN_API_HOST_PORT:-18081}"
[[ "$api_host_port" =~ ^[1-9][0-9]{0,4}$ ]] && (( api_host_port <= 65535 )) || {
  echo 'summary_share_edge=invalid_api_host_port' >&2
  exit 1
}
[[ -f "$site_source" && -f "$limit_source" ]] || { echo 'summary_share_edge=missing_config' >&2; exit 1; }
if [[ "$mode" == --dry-run ]]; then
  echo 'summary_share_edge=dry_run'
  echo "api_host_port=$api_host_port"
  echo 'checks=backup,compare_existing_site,install,nginx_test,reload,headers,health,rollback_on_failure'
  exit 0
fi
[[ "$(id -u)" == 0 ]] || { echo 'summary_share_edge=root_required' >&2; exit 1; }
umask 077
backup_dir="$(mktemp -d /etc/nginx/graf-summary-backup.XXXXXX)"
rendered_site="$backup_dir/site.rendered.conf"
python3 - "$site_source" "$rendered_site" "$api_host_port" <<'PY'
import sys
from pathlib import Path
src = Path(sys.argv[1]).read_text(encoding='utf-8')
port = sys.argv[3]
needle = 'http://127.0.0.1:18081;'
if src.count(needle) != 3:
    raise SystemExit(f'summary_share_edge=unexpected_upstream_count:{src.count(needle)}')
Path(sys.argv[2]).write_text(src.replace(needle, f'http://127.0.0.1:{port};'), encoding='utf-8')
PY
cp -a "$site_target" "$backup_dir/site.conf"
[[ ! -e "$limit_target" ]] || cp -a "$limit_target" "$backup_dir/limit.conf"
# Refuse to overwrite unrelated live edits. Only the two owned locations differ.
python3 - "$site_target" "$rendered_site" <<'PY'
import re,sys
from pathlib import Path
live=Path(sys.argv[1]).read_text();target=Path(sys.argv[2]).read_text()
if live.strip()==target.strip():
 sys.exit(0)
owned=r'    location ~ \^/(?:\(\?:)*\(?api/v1/cabinet/\((?:\?:)?public-shares.*?\n    }\n\n'
live_stripped=re.sub(owned,'',live,flags=re.S)
target_stripped=re.sub(owned,'',target,flags=re.S)
if live_stripped.strip()!=target_stripped.strip():
 raise SystemExit('summary_share_edge=live_site_drift; inspect before installation')
PY
rollback() {
  cp -a "$backup_dir/site.conf" "$site_target"
  if [[ -f "$backup_dir/limit.conf" ]]; then cp -a "$backup_dir/limit.conf" "$limit_target"; else rm -f "$limit_target"; fi
  nginx -t >/dev/null 2>&1 && systemctl reload nginx >/dev/null 2>&1 || true
}
trap 'rollback' ERR
install -m 0644 "$limit_source" "$limit_target"
install -m 0644 "$rendered_site" "$site_target"
nginx -t
systemctl reload nginx
python3 - <<'PY'
import urllib.request,urllib.error
url='https://rec.2brain.pro/api/v1/cabinet/public-shares/synthetic-invalid-edge-check?workspace_id=00000000-0000-0000-0000-000000000000'
try: response=urllib.request.urlopen(url,timeout=15)
except urllib.error.HTTPError as error: response=error
assert response.status in (404,429,503), 'unexpected public probe state'
for key,value in [('Cache-Control','no-store'),('Referrer-Policy','no-referrer'),('X-Robots-Tag','noindex')]:
 assert value in response.headers.get(key,''), 'missing protected error header'
assert urllib.request.urlopen('https://rec.2brain.pro/api/v1/health/live',timeout=15).status==200
print('summary_share_edge=pass; invalid_token_headers=pass; health=pass')
PY
trap - ERR
