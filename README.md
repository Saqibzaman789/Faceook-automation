# fb-autopost

A local Python tool that, every day, generates a fresh AI post (image + caption)
for your Facebook Page and publishes it through the **official Meta Graph API**.
No scraping, no password login, no browser automation.

> **Desktop app (Windows `.exe` + macOS `.dmg`)** — dark professional GUI with
> Facebook Page Connect (App ID + App Secret + Page Token), approval preview,
> scheduling and AI voice-over Reels. See **[DESKTOP_APP.md](DESKTOP_APP.md)**.
> Launch from source with `python desktop_app.py`, or build installers with
> `python scripts/build_desktop.py`.

## What it does

1. Picks a fresh topic (rotates through content pillars, never repeats).
2. Uses an LLM to generate: image prompt, title, hook, caption, hashtags, CTA, alt-text.
3. Generates the image (or uses a manual one).
4. Optionally shows it for approval.
5. Publishes immediately or schedules it via the Graph API.
6. Logs everything in SQLite and never posts the same topic twice.

## Requirements

- Python 3.11+
- A Facebook **Page** you administer
- A Meta developer app (free) with `pages_show_list`, `pages_read_engagement`,
  `pages_manage_posts` (no App Review needed while in Development mode and you
  manage the Page yourself)
- One LLM API key (Gemini / OpenAI / Anthropic) or local Ollama
- An image provider (Pollinations is free and needs no key)

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env               # then edit .env
```

### 1. Fill in `.env`

```ini
FB_APP_ID=...
FB_APP_SECRET=...
FB_GRAPH_VERSION=v23.0
LLM_PROVIDER=gemini                # gemini | openai | anthropic | ollama
LLM_MODEL=gemini-2.5-flash
GEMINI_API_KEY=...
IMAGE_PROVIDER=pollinations        # gemini | openai | pollinations | manual
TIMEZONE=Asia/Karachi
REQUIRE_APPROVAL=true
```

Never commit `.env`. It is already in `.gitignore`.

### 2. Get a long-lived Page token

1. Go to <https://developers.facebook.com/tools/explorer>, pick your app,
   **Get User Access Token** and tick the 3 permissions above, then select your Page.
2. Copy the short-lived user token.
3. Run:

```bash
python scripts/setup_token.py
```

It exchanges the short token for a long-lived user token, lists your Pages, and
writes `FB_PAGE_ID` + `FB_PAGE_TOKEN` into `.env`.

### 3. Verify

```bash
python main.py check-token
```

Must show `is_valid: True` and the 3 scopes.

## Daily use

| Command | What it does |
|---|---|
| `python main.py check-token` | Validates the Page token, prints scopes/expiry |
| `python main.py generate` | Generates content + image, saves a draft |
| `python main.py publish --id N` | Publishes a saved draft now |
| `python main.py run` | generate -> (approval) -> publish now |
| `python main.py run --dry-run` | generate everything, post nothing |
| `python main.py run --test-unpublished` | posts unpublished (admins only) for a safe test |
| `python main.py schedule-week` | generates 7 posts and schedules each on Facebook |
| `python main.py list` | shows the last 20 posts and their status |

Exit codes: `0` ok, `1` generation failed, `2` Facebook error, `3` token invalid.

### Running it every day

- **Windows Task Scheduler** (PC must be on):
  `schtasks /create /sc daily /st 19:30 /tn "FBAutoPost" /tr "C:\path\.venv\Scripts\python.exe C:\path\main.py run"`
- **PC often off:** run `python main.py schedule-week` once a week. Facebook
  publishes at the scheduled time, so the PC can be off.
- **Linux/VPS cron:**
  `30 19 * * * cd /opt/fb-autopost && .venv/bin/python main.py run >> logs/cron.log 2>&1`
- **GitHub Actions** (free, cloud): cron is UTC (Karachi 20:00 = 15:00 UTC). Use a private repo.

## Configuration

Edit `config.yaml` for your niche, audience, language, tone, content pillars,
image style, posting time, `avoid_topics`, and CTAs. Set `overlay_title: true` to
bake the title onto the image with Pillow (fonts in `assets/fonts/`).

Set `HASHTAGS_IN_COMMENT=true` in `.env` to post hashtags as the first comment.

## Multiple Pages

Each Page gets its own folder under `sites/<name>/` with its own `.env`,
`config.yaml`, database, and output. Shared keys (`FB_APP_ID`, `FB_APP_SECRET`,
`GEMINI_API_KEY`, ...) stay in the root `.env`.

1. Create the folder (skip if it already exists):

   ```bash
   ./fb new-site page2
   ```

2. Get a Page token for that Page. In Graph API Explorer request
   `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, then run:

   ```bash
   python scripts/setup_token.py --site page2
   ```

   This writes `FB_PAGE_ID` + `FB_PAGE_TOKEN` into `sites/page2/.env` and leaves
   the main Page's token untouched.

3. Edit `sites/page2/config.yaml` (page name, URL, brand colors, times, ...).

4. Verify and schedule:

   ```bash
   ./fb token --site page2
   ./fb smart --site page2
   ```

`scripts/post_all.sh` (run daily by the LaunchAgent) loops over every site that
has a token, so once step 2 is done that Page auto-posts too.

## Safety notes

- Keep `REQUIRE_APPROVAL=true` for the first 1-2 weeks and read what the AI writes.
- Post ~1-3 times/day max; near-identical posts can be treated as spam.
- Don't present fake events, fake quotes of real people, or health/money claims.
- If `check-token` fails with code `190`, redo the token setup.
- If you see code `368`, Facebook blocked posting for policy reasons. Stop for 24-48h.
- Back up `data/posts.db` occasionally.

## Project layout

```
main.py                 CLI entry
desktop_app.py          Desktop GUI entry
desktop/                Dark Tkinter desktop app (connect, approval, schedule, voice)
desktop.spec            PyInstaller spec (Windows .exe / macOS .app)
scripts/build_desktop.py Builds Windows installer + macOS .dmg
installer/windows_setup.iss  Inno Setup installer script
scripts/setup_token.py  Token exchange helper
src/config.py           .env + config.yaml loader
src/db.py               SQLite helpers
src/topics.py           topic picking / similarity dedupe
src/llm/                LLM providers (gemini/openai/anthropic/ollama)
src/content.py          prompt + JSON schema validation + caption assembly
src/images/             image providers (gemini/openai/pollinations/manual)
src/overlay.py          optional Pillow title overlay
src/approval.py         CLI y/n approval
src/facebook.py         Graph API publisher
tests/                  pytest suite
```

## Tests

```bash
pytest
```
