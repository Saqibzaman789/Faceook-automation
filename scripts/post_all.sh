#!/usr/bin/env bash
# Keep a rolling 7-day buffer of scheduled posts for the main page (root) AND
# every site in sites/*. Called daily by the LaunchAgent; already-scheduled
# slots are skipped, so a missed run / network hiccup does not stop posting.
set -u
setopt null_glob 2>/dev/null || true
cd "$(dirname "$0")/.."
# launchd gives a minimal PATH (/usr/bin:/bin:/usr/sbin:/sbin), so Homebrew's
# ffmpeg was invisible and every reel build died with FileNotFoundError.
export PATH="/usr/local/bin:/opt/homebrew/bin:$PATH"
PY=".venv/bin/python"
[ -x "$PY" ] || PY="python3"

# Expired tokens are exit code 3. Skip generation in that case instead of
# burning ~5 minutes of Gemini TTS per slot only to fail at upload time.
token_dead() {
  "$PY" main.py check-token "$@" >/dev/null 2>&1
  [ $? -eq 3 ]
}

if grep -q '^FB_PAGE_TOKEN=' .env; then
  echo "===== main page ====="
  if token_dead; then
    echo "!! FB_PAGE_TOKEN expired/invalid - run: python scripts/setup_token.py"
  else
    "$PY" main.py schedule-days --days 7 || echo "!! scheduling failed for main page"
  fi
fi

for env in sites/*/.env; do
  [ -e "$env" ] || continue
  name="$(basename "$(dirname "$env")")"
  if ! grep -q '^FB_PAGE_TOKEN=.\+' "$env"; then
    echo "===== $name (no token yet - skipping) ====="
    continue
  fi
  echo "===== $name ====="
  if token_dead --site "$name"; then
    echo "!! token expired/invalid for $name - run: python scripts/setup_token.py --site $name"
  else
    "$PY" main.py schedule-days --days 7 --site "$name" || echo "!! scheduling failed for $name"
  fi
done

echo "post_all.sh done"