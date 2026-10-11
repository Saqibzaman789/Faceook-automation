# Facebook Page Auto-Post System — Full Build Spec

> **Roman Urdu note:** Ye file OpenCode (ya kisi bhi AI coding agent) ko do aur bolo:
> *"Read FB_AUTOPOST_SYSTEM.md fully and build the project step by step. After each phase, run the tests listed and tell me the result."*
> Neeche sab kuch English mein hai taake agent ko clear instructions milein.

---

## 0. Goal

A local Python project (built in VS Code) that, every day:

1. Picks a fresh topic for my niche (no repeats).
2. Uses an LLM to generate: **image prompt, title, hook, caption, hashtags, CTA, alt-text**.
3. Generates the image from that prompt (or loads a manual image).
4. Optionally shows it for my approval.
5. Publishes it to my Facebook Page through the **official Graph API** (immediately or scheduled).
6. Logs everything in SQLite and never posts the same topic twice.

**Hard rules**
- Use only the official Meta Graph API. No scraping, no logging in with a password, no browser automation.
- Secrets only in `.env`. Never commit `.env`. Never print tokens in logs.
- Every external call has timeout, retry with backoff, and clear error messages.
- Must support `--dry-run` (generate everything, post nothing).

---

## 1. Architecture

```
            ┌────────────┐
 config.yaml│  scheduler │  (Task Scheduler / cron / GitHub Actions)
            └─────┬──────┘
                  ▼
        ┌───────────────────┐
        │ main.py (CLI)     │ commands: run | generate | publish | schedule-week | check-token
        └─────┬─────────────┘
              ▼
  topic picker ──► LLM content generator ──► image generator ──► (overlay text, optional)
        │                  │                       │
        └──────────────────┴───────────┬───────────┘
                                       ▼
                              approval (optional)
                                       ▼
                         Facebook publisher (Graph API)
                                       ▼
                               SQLite log (db)
```

---

## 2. Prerequisites (what I must prepare myself)

| Item | Notes |
|---|---|
| Python 3.11+ | `python --version` |
| VS Code | with Python extension |
| Facebook **Page** | I must be Admin (or have full control) of it |
| Meta developer app | created at developers.facebook.com (free) |
| LLM API key | Gemini (has a free tier), OpenAI, Anthropic, or local Ollama — pick one |
| Image provider | Gemini image, OpenAI image, Replicate/Flux, Pollinations (free, no key, lower quality control), or local Stable Diffusion/ComfyUI — pick one |

> API free-tier limits and model names change often. Keep model names in `.env`, never hard-code them.

---

## 3. Facebook setup (do this once)

Meta's dashboard UI changes, so follow the idea if labels differ slightly.

### 3.1 Create the app
1. Go to **developers.facebook.com → My Apps → Create App**.
2. Choose the use case that lets you **manage your Page** (e.g. "Manage everything on your Page").
3. Note the **App ID** and **App Secret** (Settings → Basic).

### 3.2 Permissions needed
- `pages_show_list`
- `pages_read_engagement`
- `pages_manage_posts`

**No App Review needed** while the app stays in *Development mode* and you (the app admin/developer/tester) manage the Page yourself. App Review is only needed if other people's Pages will use the app.

### 3.3 Get a long-lived Page token
1. Open **Graph API Explorer** (developers.facebook.com/tools/explorer).
2. Select your app → **Get User Access Token** → tick the 3 permissions above → select your Page in the dialog.
3. Copy the short-lived user token.
4. Run the project script: `python scripts/setup_token.py` (spec in §8.1). It will:
   - exchange the short token for a **long-lived user token** (~60 days),
   - call `/me/accounts` to get the **Page ID** and **Page access token**,
   - a Page token obtained from a long-lived user token does **not** expire by time (it can still be invalidated if you change your password, remove the app, or lose Page role),
   - write `FB_PAGE_ID` and `FB_PAGE_TOKEN` into `.env`.
5. Run `python main.py check-token` — it must show the token as valid with the 3 scopes.

### 3.4 Posting endpoints used
- Photo post: `POST https://graph.facebook.com/{version}/{PAGE_ID}/photos`
  - fields: `source` (file upload) **or** `url`, `message` (the caption), `access_token`
  - optional: `published=false` + `scheduled_publish_time=<unix>` for scheduling
- Scheduled time rule: must be **at least 10 minutes and at most 75 days** in the future.
- Test safely: `published=false` without a schedule creates an unpublished post only Page admins can see.
- First comment (optional, used for hashtags): `POST /{post_id}/comments` with `message`.
- Graph version is set in `.env` (`FB_GRAPH_VERSION`, start with `v23.0` or newer; check Meta's changelog).

---

## 4. Project structure

```
fb-autopost/
├── FB_AUTOPOST_SYSTEM.md        # this file
├── .env                         # secrets (NOT committed)
├── .env.example
├── .gitignore                   # .env, .venv, output/, data/*.db, __pycache__
├── config.yaml                  # niche, language, schedule, style
├── requirements.txt
├── main.py                      # CLI entry
├── scripts/
│   └── setup_token.py
├── src/
│   ├── config.py                # loads .env + config.yaml
│   ├── db.py                    # sqlite helpers
│   ├── topics.py                # topic picking / dedupe
│   ├── llm/
│   │   ├── base.py              # LLMProvider interface
│   │   ├── gemini.py
│   │   ├── openai_provider.py
│   │   ├── anthropic_provider.py
│   │   └── ollama.py
│   ├── content.py               # builds prompt, validates JSON output
│   ├── images/
│   │   ├── base.py              # ImageProvider interface
│   │   ├── gemini_image.py
│   │   ├── openai_image.py
│   │   ├── pollinations.py
│   │   └── manual.py            # reads image from ./manual_images/
│   ├── overlay.py               # optional title text on image (Pillow)
│   ├── approval.py              # CLI y/n (optional Telegram later)
│   ├── facebook.py              # Graph API publisher
│   └── logger.py
├── output/                      # generated images + JSON per day
├── data/                        # posts.db
└── tests/
    ├── test_content_schema.py
    ├── test_topics_dedupe.py
    └── test_facebook_mock.py
```

---

## 5. Config files

### 5.1 `.env.example`
```ini
# --- Facebook ---
FB_APP_ID=
FB_APP_SECRET=
FB_PAGE_ID=
FB_PAGE_TOKEN=
FB_GRAPH_VERSION=v23.0

# --- LLM (choose one: gemini | openai | anthropic | ollama) ---
LLM_PROVIDER=gemini
LLM_MODEL=gemini-2.5-flash
GEMINI_API_KEY=
OPENAI_API_KEY=
ANTHROPIC_API_KEY=
OLLAMA_HOST=http://localhost:11434

# --- Image (gemini | openai | pollinations | manual) ---
IMAGE_PROVIDER=pollinations
IMAGE_MODEL=

# --- Behaviour ---
TIMEZONE=Asia/Karachi
REQUIRE_APPROVAL=true
```

### 5.2 `config.yaml`
```yaml
page_name: "My Page"
niche: "Islamic quotes and motivation"      # <- change to my niche
audience: "Urdu/English speaking youth in Pakistan"
language: "roman_urdu"                        # english | urdu | roman_urdu | mixed
tone: "warm, positive, short sentences"
content_pillars:                              # rotate through these
  - "daily motivation"
  - "life lessons"
  - "short stories"
  - "tips and facts"
image_style: "clean modern poster, soft lighting, no text in image, 4:5 portrait"
hashtags_count: 6                             # Facebook: 3–8 is plenty
post_time: "20:00"                            # local time (Asia/Karachi)
avoid_topics: ["politics", "sectarian content", "medical claims"]
cta_options:
  - "Share with someone who needs this."
  - "Comment your thoughts below."
  - "Follow the page for daily posts."
image_size: [1080, 1350]
```

### 5.3 `requirements.txt`
```
requests>=2.32
python-dotenv>=1.0
pyyaml>=6.0
pydantic>=2.7
Pillow>=10.3
tenacity>=8.3
pytest>=8.0
google-genai>=1.0          # only if using Gemini
openai>=1.40               # only if using OpenAI
anthropic>=0.40            # only if using Anthropic
```

---

## 6. Content generation spec

### 6.1 Output schema (validate with pydantic; retry up to 3 times if invalid)
```json
{
  "topic": "string, short",
  "pillar": "string, one of config.content_pillars",
  "image_prompt": "string, 40-120 words, English, ends with: no text, no watermark, no logo",
  "title": "string, max 70 chars",
  "hook": "string, first line, max 120 chars, makes people stop scrolling",
  "caption": "string, 60-200 words, includes the hook as first line, ends with a CTA",
  "hashtags": ["#tag1", "#tag2"],
  "cta": "string",
  "alt_text": "string, max 125 chars, describes the image"
}
```

### 6.2 System prompt template (put in `src/content.py`)
```
You are a social media content writer for a Facebook Page.
Niche: {niche}
Audience: {audience}
Language of caption: {language}
Tone: {tone}
Avoid: {avoid_topics}

Recent topics (do NOT repeat or paraphrase): {last_30_topics}

Produce ONE post for today. Pillar for today: {pillar}.
Return ONLY valid JSON matching this schema, no markdown fences, no extra text:
{schema}

Rules:
- image_prompt must always be in English, visual and concrete (subject, setting, lighting, mood, composition, style: {image_style}). It must NOT ask for any text/letters in the image.
- hook is one punchy line; caption starts with the hook.
- hashtags: exactly {hashtags_count}, relevant, no banned/spammy tags, mix of broad and niche.
- No false claims, no medical/financial promises, no copyrighted quotes or lyrics, no real celebrity names.
```

### 6.3 Final caption assembly (`content.py::build_fb_message`)
```
{hook}

{caption body}

{cta}

{hashtags joined by space}
```
(Option in config: put hashtags in first comment instead of the caption.)

### 6.4 Topic dedupe
- SQLite table `posts(id, post_date, pillar, topic, image_prompt, caption, hashtags, image_path, status, fb_post_id, error, created_at)`.
- Pass the last 30 topics to the LLM.
- After generation, reject if the topic is too similar to a recent one (simple lowercase token-overlap ≥ 0.7) and regenerate (max 3 tries).
- Pillar rotation: use `day_index % len(pillars)`.

---

## 7. Image generation spec

- Interface: `generate(prompt: str, out_path: Path, size: tuple[int,int]) -> Path`.
- Providers are swappable via `IMAGE_PROVIDER`.
- `manual` provider: waits for/reads a file in `manual_images/` and just uses it (useful as fallback).
- **AI models garble text**, so prompts say "no text". If I want the title on the image, `overlay.py` draws it with Pillow (font file in `assets/fonts/`, semi-transparent bar, auto-wrap, safe margins).
- Validate output: file exists, is a real image (open with Pillow), at least 800px on the short side, under 8 MB; resize/convert to JPEG quality 90 if needed.
- Fallback: if generation fails 3 times → fall back to `manual` provider or skip the day and log an error (never post a broken/empty image).

---

## 8. Key code (agent: use these as the base, do not weaken the error handling)

### 8.1 `scripts/setup_token.py`
```python
"""Exchange a short-lived user token for a long-lived Page token and save to .env"""
import os, sys, requests
from dotenv import load_dotenv, set_key

load_dotenv()
V = os.getenv("FB_GRAPH_VERSION", "v23.0")
G = f"https://graph.facebook.com/{V}"
APP_ID, APP_SECRET = os.getenv("FB_APP_ID"), os.getenv("FB_APP_SECRET")

def main():
    if not (APP_ID and APP_SECRET):
        sys.exit("Fill FB_APP_ID and FB_APP_SECRET in .env first.")
    short = input("Paste short-lived USER token from Graph API Explorer: ").strip()

    r = requests.get(f"{G}/oauth/access_token", params={
        "grant_type": "fb_exchange_token",
        "client_id": APP_ID, "client_secret": APP_SECRET,
        "fb_exchange_token": short}, timeout=30)
    r.raise_for_status()
    long_user = r.json()["access_token"]

    r = requests.get(f"{G}/me/accounts", params={"access_token": long_user}, timeout=30)
    r.raise_for_status()
    pages = r.json().get("data", [])
    if not pages:
        sys.exit("No Pages returned. Check permissions and that you selected the Page.")

    for i, p in enumerate(pages):
        print(f"[{i}] {p['name']}  (id={p['id']})")
    idx = int(input("Choose Page number: "))
    page = pages[idx]

    set_key(".env", "FB_PAGE_ID", page["id"])
    set_key(".env", "FB_PAGE_TOKEN", page["access_token"])
    print(f"Saved token for Page: {page['name']}. Now run: python main.py check-token")

if __name__ == "__main__":
    main()
```

### 8.2 `src/facebook.py`
```python
import os, time, requests
from pathlib import Path

V = os.getenv("FB_GRAPH_VERSION", "v23.0")
G = f"https://graph.facebook.com/{V}"
PAGE_ID = os.getenv("FB_PAGE_ID")
TOKEN = os.getenv("FB_PAGE_TOKEN")

RATE_LIMIT_CODES = {4, 17, 32, 613}   # retry with backoff
TOKEN_CODES = {190}                    # invalid/expired token -> stop, tell user
BLOCK_CODES = {368}                    # temporarily blocked for policy -> stop

class FacebookError(Exception):
    def __init__(self, msg, code=None, retryable=False):
        super().__init__(msg); self.code = code; self.retryable = retryable

def _raise_for_fb(resp: requests.Response):
    if resp.ok:
        return resp.json()
    try:
        err = resp.json().get("error", {})
    except Exception:
        err = {}
    code = err.get("code")
    msg = err.get("message", resp.text[:300])
    retryable = resp.status_code >= 500 or code in RATE_LIMIT_CODES
    raise FacebookError(f"FB error {code}: {msg}", code=code, retryable=retryable)

def _post(url, **kw):
    delay = 5
    for attempt in range(1, 4):
        try:
            return _raise_for_fb(requests.post(url, timeout=120, **kw))
        except FacebookError as e:
            if not e.retryable or attempt == 3:
                raise
        except requests.Timeout:
            # IMPORTANT: a timeout may mean the post actually succeeded.
            # Do not blindly retry photo uploads; check recent page posts first.
            raise FacebookError("Timeout while posting. Check the Page before retrying.", retryable=False)
        time.sleep(delay); delay *= 3

def publish_photo(image_path: Path, message: str, schedule_ts: int | None = None,
                  unpublished_test: bool = False) -> dict:
    data = {"message": message, "access_token": TOKEN}
    if schedule_ts:
        now = int(time.time())
        if not (now + 600 <= schedule_ts <= now + 75 * 86400):
            raise ValueError("scheduled_publish_time must be 10 min to 75 days in the future")
        data.update({"published": "false", "scheduled_publish_time": str(schedule_ts)})
    elif unpublished_test:
        data["published"] = "false"
    with open(image_path, "rb") as f:
        return _post(f"{G}/{PAGE_ID}/photos", data=data, files={"source": f})
    # response contains "id" (photo id) and "post_id"

def add_first_comment(post_id: str, text: str) -> dict:
    return _post(f"{G}/{post_id}/comments", data={"message": text, "access_token": TOKEN})

def check_token() -> dict:
    app_token = f"{os.getenv('FB_APP_ID')}|{os.getenv('FB_APP_SECRET')}"
    r = requests.get(f"{G}/debug_token",
                     params={"input_token": TOKEN, "access_token": app_token}, timeout=30)
    return _raise_for_fb(r)["data"]   # check is_valid, scopes, expires_at
```

> Implementation note: the shipped `src/facebook.py` wraps this logic in a
> `FacebookClient` class so a `requests.Session` can be injected for tests.

### 8.3 Scheduling math (`main.py`)
```python
from zoneinfo import ZoneInfo
from datetime import datetime, timedelta

def next_post_ts(hhmm: str, tz="Asia/Karachi", day_offset=0) -> int:
    h, m = map(int, hhmm.split(":"))
    now = datetime.now(ZoneInfo(tz))
    t = now.replace(hour=h, minute=m, second=0, microsecond=0) + timedelta(days=day_offset)
    if t <= now + timedelta(minutes=15):      # must be >=10 min ahead; keep a safe margin
        t += timedelta(days=1)
    return int(t.timestamp())
```

---

## 9. CLI commands (`main.py`, use `argparse`)

| Command | What it does |
|---|---|
| `python main.py check-token` | Validates Page token, prints scopes and expiry |
| `python main.py generate` | Generates content + image, saves to `output/YYYY-MM-DD/` and DB (status `draft`) |
| `python main.py publish --id N` | Publishes a saved draft now |
| `python main.py run` | generate → (approval) → publish now |
| `python main.py run --dry-run` | generate everything, post nothing |
| `python main.py run --test-unpublished` | posts as unpublished (only admins see it) to test safely |
| `python main.py schedule-week` | generates 7 posts and schedules each on Facebook for `post_time` on the next 7 days (PC does not need to be on at post time) |
| `python main.py list` | shows last 20 posts and their status |

**Exit codes:** 0 = ok, 1 = generation failed, 2 = Facebook error, 3 = token invalid.

---

## 10. Running it daily

Pick one:

**A) Windows Task Scheduler (PC must be on)**
```
schtasks /create /sc daily /st 19:30 /tn "FBAutoPost" ^
 /tr "C:\path\fb-autopost\.venv\Scripts\python.exe C:\path\fb-autopost\main.py run"
```
(Set `REQUIRE_APPROVAL=false` for unattended runs. Run at 19:30 if posting target is 20:00 and use the schedule option, or just post immediately.)

**B) Best for a PC that is often off: `schedule-week`**
Run once a week manually. Facebook itself publishes at the scheduled time, so the PC can be off.

**C) Linux/VPS cron**
```
30 19 * * * cd /opt/fb-autopost && .venv/bin/python main.py run >> logs/cron.log 2>&1
```

**D) GitHub Actions (free, cloud)** — a workflow with a `schedule:` cron trigger, secrets stored in repo Secrets. (Cron there is in UTC: Karachi 20:00 = 15:00 UTC.) Use a **private** repo.

---

## 11. Build phases for the agent (do in order, test after each)

**Phase 1 – Skeleton:** folders, `requirements.txt`, `.gitignore`, `.env.example`, `config.py`, `logger.py`, `db.py`.
✅ Test: `python -c "from src.config import load; print(load())"` works.

**Phase 2 – Facebook:** `scripts/setup_token.py`, `src/facebook.py`, `check-token`.
✅ Test: `check-token` shows `is_valid: True` and the 3 scopes.

**Phase 3 – Content:** LLM providers + `content.py` + schema validation + dedupe.
✅ Test: `pytest tests/test_content_schema.py tests/test_topics_dedupe.py` passes; `generate` (text part) prints valid JSON.

**Phase 4 – Images:** providers + validation + optional overlay.
✅ Test: an image appears in `output/<date>/post.jpg`, opens fine, correct size.

**Phase 5 – Pipeline:** `run`, `--dry-run`, approval, DB logging.
✅ Test: `python main.py run --dry-run` creates a full draft and posts nothing.

**Phase 6 – Safe live test:** `python main.py run --test-unpublished`.
✅ Test: post is visible in Page → Publishing tools → unpublished/drafts (admins only), image and caption correct. Delete it afterwards.

**Phase 7 – Go live:** `python main.py run` (with approval ON for the first week), then `schedule-week` / Task Scheduler.

**Phase 8 – Polish (optional):** Telegram approval bot, first-comment hashtags, weekly performance report via `GET /{post_id}/insights`, multiple pillars with different image styles.

---

## 12. Rules to keep the Page safe and healthy

- Keep **approval ON** for the first 1–2 weeks and read what the AI writes.
- Don't post more than ~1–3 times/day; repeated near-identical posts can be treated as spam.
- AI images/captions: don't present fake events, fake quotes of real people, or health/money claims. Meta may add an "AI info" label to AI-generated images; that is normal.
- Never commit `.env`. If a token leaks: Facebook → Settings → Apps and Websites → remove app, regenerate App Secret, redo §3.3.
- If `check-token` fails with code 190 → token is invalid; redo §3.3.
- If you see code 368 → Facebook temporarily blocked posting for policy reasons; stop automation for 24–48 hours and review recent posts.
- Back up `data/posts.db` occasionally.

---

## 13. Definition of done

- [ ] `check-token` valid with the 3 scopes
- [ ] `run --dry-run` produces: topic, image, title, hook, caption, hashtags, alt-text
- [ ] `run --test-unpublished` creates a correct unpublished post
- [ ] Same topic never repeats (test with 10 consecutive generations)
- [ ] `schedule-week` creates 7 scheduled posts visible in Meta Business Suite
- [ ] Errors are logged, tokens never appear in logs
- [ ] README with setup steps exists

---

## 14. How to start with OpenCode (quick)

1. Install: `npm i -g opencode-ai` (check opencode.ai/docs for the latest install steps) and connect any model/provider inside it.
2. Create folder `fb-autopost`, put this file inside, open it in VS Code.
3. In the terminal: `opencode`
4. Send this prompt:

```
Read FB_AUTOPOST_SYSTEM.md completely. Build the project in the exact phases listed in section 11.
Ask me only when you need a key or a decision. After each phase run the listed test and show me the result.
Do not skip error handling. Do not hardcode secrets.
```
