# FB AutoPost — Desktop App (Windows + macOS)

A professional, dark-themed desktop control center for your Facebook Page.
Built on the same official Meta Graph API pipeline as the CLI — **no password
login, no scraping, no browser automation**.

## What you get

| Feature | Details |
|---|---|
| **Facebook Connect** | Paste App ID, App Secret (Client Secret) and Page Access Token → verify live with `debug_token`, detect Page name, scopes and expiry; optional short → long-lived token exchange |
| **Approval preview** | Generate caption + branded card image, review both in the app, tick "I approve", then publish or schedule |
| **Scheduled auto-posting** | Schedule the next 1–7 days on Facebook's servers; your PC can be switched off. View / delete upcoming scheduled posts |
| **Voice-over Reels (TTS)** | AI-narrated 9:16 Reels (Gemini TTS with local voice fallback), optional background audio, build for preview or publish directly |
| **Content YAML (`config.yaml`)** | Full control inside the app: which Page/brand, content pillars, day-by-day weekly calendar, formats, hooks/captions/hashtags, voice settings, auto-publish and schedule times — structured forms + raw YAML editor with validation and automatic `.bak` backup |
| **Auto-Pilot** | Background check every 5 minutes: when upcoming scheduled posts drop below your chosen number, automatically generates and schedules fresh posts from `config.yaml` |
| **Settings** | LLM provider/key, image provider, timezone, daily post times, approval toggle, voice settings — saved without destroying YAML comments |
| **One YAML per Page** | Every connected Facebook Page gets its own `sites/<Page>/config.yaml` + `.env` + `data/posts.db` + `output/`; switch Pages from the top-right dropdown or the **Facebook Connect → Your Connected Pages** list |
| **Eco Mode (low battery)** | No idle polling — background timers only run while the app is visible and a job/Auto-Pilot is active; logs refresh only on the Logs tab; pauses checks when minimized |
| **Security** | Credentials stored in local `.env` (chmod 600 on macOS/Linux), masked previews, automatic secret redaction in logs |

---

## Install (Roman Urdu / Easy Steps)

### Windows

1. Download **`FBAutoPost-Setup.exe`** from **Releases** (or build it yourself below).
2. Double-click → install → launch **FB AutoPost** from Desktop or Start Menu.
3. App khulne par **Facebook Connect** tab par jayein.
4. App ID, App Secret (Client Secret), aur Page Access Token paste karein → **Connect & Verify Page**.
5. **Create & Approve** → **Generate New Draft** → image aur caption dekhein → approve tick karein → **Publish Now** ya **Schedule**.

> Portable single-file **`FB-AutoPost-2.0.0-Windows.exe`** bhi available hai (installer ki zaroorat nahi).
> Data `%APPDATA%\FBAutoPost` me save hota hai (`.env`, `config.yaml`, `data/posts.db`, `logs/`, `output/`).

### macOS

1. Download **`FB-AutoPost-2.0.0-macOS.dmg`**, open it, aur **FB AutoPost.app** ko Applications me drag karein.
2. Pehli baar open karte waqt macOS Gatekeeper age "Open" dabayein (ad-hoc signed build).
3. Upar wale step 3–5 follow karein.
4. Data `~/Library/Application Support/FBAutoPost` me save hota hai.

> Running from source? `python desktop_app.py` — yahan repository ka apna `.env` / `config.yaml` use hota hai.

---

## Getting App ID, Client Secret & Page Token

1. **Meta for Developers** → <https://developers.facebook.com/apps> → create or select your App.
   - Copy **App ID** and **App Secret** (this is the "Client Secret").
2. **Graph API Explorer** → <https://developers.facebook.com/tools/explorer> → choose your App →
   **Get User Access Token** → tick:
   - `pages_show_list`
   - `pages_read_engagement`
   - `pages_manage_posts`
   - `pages_manage_engagement` (recommended, for first-comment answer keys)
3. Copy the token and paste it into **Page Access Token**.
   - Short-lived user token? Click **Exchange Short Token** first — the app exchanges it using your
     App ID + App Secret and saves the long-lived Page token automatically.
4. Click **Connect & Verify Page**. Green badge = ready.

*Development mode is fine while you are the Page admin; no App Review needed for these permissions.*

---

## Daily workflow

1. **Create & Approve → Generate New Draft**: AI picks a fresh topic and renders the card image.
2. Review the image and caption. Tick the approval checkbox.
3. Choose:
   - **Approve & Publish Now** — immediate post (and optional voice Reel if enabled),
   - **Approve & Schedule** — pick a day, Facebook publishes at your configured `post_times`,
   - **Build Voice Reel** — generate the MP4 first and inspect it in `output/`.
4. **Schedule → Schedule Next N Days / Full Week** for hands-free posting all week.
5. **Logs** tab shows live activity (secrets redacted automatically).

## `config.yaml` — Page, Content, Auto-Publish & Schedule

`config.yaml` is bundled with the installer and copied to your writable data
folder on first launch. Open the **Content YAML** tab in the app to edit it:

| Tab section | What it controls (YAML / `.env` keys) |
|---|---|
| **1. Which Facebook Page & Brand** | `brand.name`, `brand.page_url`, `brand.tagline`, `brand.watermark`, `content.niche`, `audience.target`, `audience.language` |
| **2. What Content to Auto-Create** | `content.pillars`, `weekly_plan.<day>.topic`, `weekly_plan.<day>.format` (Monday → Sunday), plus available formats, quiz & hashtag settings in the raw editor |
| **3. Auto-Publish & Schedule** | `posting.post_times`, `posting.max_posts_per_day`, `posting.timezone`, `posting.publish_mode`, `reels.enabled`, `reels.mode`, `reels.voice.style`, and `.env` `REQUIRE_APPROVAL` (untick = fully automatic publishing), `REELS_ENABLED` |
| **4. Raw Editor** | Edit any advanced option (`hooks`, `captions`, `quiz_design`, `overlay`, `reels.worksheet`, `production`, `avoid_topics`), validate before saving, auto-backup, or restore the bundled default |

**Auto-Generate & Schedule Next 3 Days** reads these YAML settings and fills
Facebook's own scheduler — after that your PC can be off.
**Auto-Pilot** on the Schedule tab keeps the queue full automatically.

## Voice Reels (TTS)

Under **Voice Reels** you can:
- enable/disable automatic narrated Reels with every post,
- choose `reel_only` (only Reels) or `both` (photo + Reel),
- pick voice provider (`gemini`, `auto`, or local `say` on macOS), TTS model and voice style,
- attach an optional background audio file (`REELS_AUDIO_PATH`),
- build a preview MP4 or build & publish for any Post ID.

Settings are written to `config.yaml` and `.env` while preserving your comments.

---

## Build the installers yourself

```bash
pip install -r requirements-desktop.txt
python scripts/build_desktop.py
```

- **macOS** produces `dist/FB-AutoPost-2.0.0-macOS.dmg` (ad-hoc signed `.app` inside).
- **Windows** produces `dist/FB-AutoPost-2.0.0-Windows.exe`; if Inno Setup 6 is installed it also
  produces `dist/FBAutoPost-Setup.exe`.
- **GitHub Actions**: `.github/workflows/build-desktop.yml` builds both platforms automatically
  on `workflow_dispatch` or a `v*` tag, and attaches the files to the release.

## Troubleshooting

| Problem | Fix |
|---|---|
| "Token is invalid or expired" (code 190) | Re-run Graph API Explorer token generation, then **Connect & Verify Page** again |
| "Missing permissions: pages_manage_posts" | Re-generate the user token with all 4 scopes and exchange it |
| App opens but data folder is empty | Check `%APPDATA%\FBAutoPost` (Windows) or `~/Library/Application Support/FBAutoPost` (macOS); defaults are copied on first launch |
| Voice Reel fails | Check `GEMINI_API_KEY` / TTS quota; switch provider to `auto` for local fallback |
| macOS "App is damaged" | Run `codesign --force --deep --sign - "/Applications/FB AutoPost.app"` or rebuild with `scripts/build_desktop.py` |

## Safety

- Keep **Require approval** enabled until you trust the generated content.
- 1–3 posts/day maximum; near-identical posts may be treated as spam.
- Never share `.env`, your App Secret, or your Page Token.
