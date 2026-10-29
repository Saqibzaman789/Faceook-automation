#!/usr/bin/env bash
# Schedule the next day of posts for the main page (root) AND every site in
# sites/*. Called daily by the LaunchAgent so all connected pages post.
set -u
setopt null_glob 2>/dev/null || true
cd "$(dirname "$0")/.."
PY=".venv/bin/python"
[ -x "$PY" ] || PY="python3"

if grep -q '^FB_PAGE_TOKEN=' .env; then
  echo "===== main page ====="
  "$PY" main.py schedule-days --days 1 || echo "!! scheduling failed for main page"
fi

for env in sites/*/.env; do
  [ -e "$env" ] || continue
  name="$(basename "$(dirname "$env")")"
  if ! grep -q '^FB_PAGE_TOKEN=.\+' "$env"; then
    echo "===== $name (no token yet - skipping) ====="
    continue
  fi
  echo "===== $name ====="
  "$PY" main.py schedule-days --days 1 --site "$name" || echo "!! scheduling failed for $name"
done

echo "post_all.sh done"