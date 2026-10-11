#!/usr/bin/env bash
# Create a new site folder so a second Facebook Page can auto-post too.
#
# Usage:  ./scripts/new_site.sh <name>
#
# After running this you MUST fill in the new page's ID + token:
#   1. Open  sites/<name>/.env   and set FB_PAGE_ID + FB_PAGE_TOKEN
#      (get the page token from the Meta Graph API Explorer, or by re-running
#       scripts/setup_token.py with FB_PAGE_ID set to the new page)
#   2. Edit  sites/<name>/config.yaml  (page name, series, captions, ...)
#   3. Test:  ./fb token --site <name>
#   4. Go live: ./fb smart --site <name>
#
# Shared secrets (GEMINI_API_KEY, FB_APP_ID, FB_APP_SECRET) stay in the root
# .env and are reused; only page-specific values live in sites/<name>/.env.
set -eu
cd "$(dirname "$0")/.."

name="${1:-}"
if [ -z "$name" ]; then
  echo "Usage: $0 <site-name>" >&2
  exit 1
fi
dir="sites/$name"
if [ -e "$dir" ]; then
  echo "Site folder already exists: $dir" >&2
  exit 1
fi
mkdir -p "$dir"
cp config.yaml "$dir/config.yaml"

{ grep -vE '^(FB_PAGE_ID|FB_PAGE_TOKEN)=' .env || true; } > "$dir/.env"
{
  echo "FB_PAGE_ID="
  echo "FB_PAGE_TOKEN="
} >> "$dir/.env"

echo
echo "Created: $dir"
echo "  .env         ->  set FB_PAGE_ID and FB_PAGE_TOKEN for the new page"
echo "  config.yaml  ->  edit page name / weekly plan / captions"
echo
echo "Next:"
echo "  ./fb token --site $name     (verify the token)"
echo "  ./fb smart --site $name     (start scheduling)"