"""Facebook Page auto-post CLI.

Commands:
    check-token     Validate the Page token and print scopes/expiry
    generate        Generate content + image, save as a draft (no posting)
    publish --id N  Publish a saved draft now
    reel --id N     Build (and publish) a narrated 9:16 reel from a draft
    run             generate -> (approval) -> publish now
    schedule-week   Generate 7 posts and schedule each on Facebook
    list            Show the last 20 posts and their status

Exit codes: 0 ok, 1 generation failed, 2 Facebook error, 3 token invalid.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import traceback
from datetime import date, datetime, time as dt_time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from src import db
from src.approval import approve
from src.config import Config, load
from src.content import ContentError, build_fb_message, generate_content
from src.facebook import FacebookClient, FacebookError
from src.images import ImageError
from src.llm.base import LLMError
from src.logger import get_logger
from src.reels import build_reel, load_record

log = get_logger("main")

EXIT_OK = 0
EXIT_GENERATION = 1
EXIT_FB = 2
EXIT_TOKEN = 3


def _configure(args=None, require_token: bool = False) -> Config:
    """Load the active site's config and point the DB at its own file."""
    site = getattr(args, "site", None) or os.getenv("FB_SITE")
    cfg = load(require_token=require_token, site=site)
    db.set_db_path(cfg.database_path)
    return cfg


# --------------------------------------------------------------------------- #
# Scheduling helpers
# --------------------------------------------------------------------------- #
def next_post_ts(hhmm: str, tz: str = "Asia/Karachi", day_offset: int = 0) -> int:
    """Unix timestamp for ``HH:MM`` local time, at least 15 min in the future."""
    h, m = map(int, hhmm.split(":"))
    now = datetime.now(ZoneInfo(tz))
    t = now.replace(hour=h, minute=m, second=0, microsecond=0)
    if t <= now + timedelta(minutes=15):
        t += timedelta(days=1)
    t += timedelta(days=day_offset)
    return int(t.timestamp())


def slot_ts(hhmm: str, tz: str, day: date) -> int | None:
    """Timestamp for a slot on ``day``, or None when that time already passed.

    Used by the multi-post scheduler: past slots are skipped instead of being
    pushed to tomorrow, so each day's folder + weekday plan stays correct.
    """
    h, m = map(int, hhmm.split(":"))
    tzinfo = ZoneInfo(tz)
    t = datetime.combine(day, dt_time(h, m), tzinfo=tzinfo)
    if t <= datetime.now(tzinfo) + timedelta(minutes=15):
        return None
    return int(t.timestamp())


def plan_slots(times: list[str], tz: str, today: date, days: int) -> list[tuple[int, date, int]]:
    """Return ``(timestamp, target_date, slot_index)`` for the next N days.

    Past slots on day 0 roll to tomorrow (so an early 08:00 slot is never
    lost), while future days use their own date. The target date is returned
    explicitly so callers use the correct folder and weekday plan.
    """
    out: list[tuple[int, date, int]] = []
    seen: set[int] = set()
    for offset in range(days):
        day = today + timedelta(days=offset)
        for slot_index, slot in enumerate(times):
            ts = slot_ts(slot, tz, day)
            if ts is None and offset == 0:
                ts = slot_ts(slot, tz, day + timedelta(days=1))
            if ts is None or ts in seen:
                continue
            seen.add(ts)
            target = datetime.fromtimestamp(ts, ZoneInfo(tz)).date()
            out.append((ts, target, slot_index))
    return out


def _today(cfg: Config) -> date:
    return datetime.now(ZoneInfo(cfg.timezone)).date()


def _day_index(cfg: Config) -> int:
    return _today(cfg).toordinal()


def _out_dir(cfg: Config, day: date, fb_date: str | None = None) -> Path:
    name = fb_date or day.isoformat()
    d = Path(cfg.root) / "output" / name
    d.mkdir(parents=True, exist_ok=True)
    return d


# --------------------------------------------------------------------------- #
# Core steps
# --------------------------------------------------------------------------- #
def _card_description(content) -> str:
    """Clean teaching text for the card image.

    The image must NOT contain hashtags or the call-to-action -- those belong in
    the post caption at publish time. Card = hook + the teaching body only.
    """
    body = (content.caption or "").strip()
    hook = (content.hook or "").strip()
    if hook and body.lower().startswith(hook.lower()):
        body = body[len(hook):]
    # drop the CTA (it goes in the caption, not the image)
    cta = (content.cta or "").strip()
    if cta:
        body = body.replace(cta, " ")
    # drop any hashtags the model leaked into the caption
    body = re.sub(r"#\w+", " ", body)
    # tidy whitespace / blank lines
    body = re.sub(r"[ \t]+", " ", body)
    body = re.sub(r"\n\s*\n+", "\n\n", body).strip(" \n-–—:.")
    words = body.split()
    if len(words) > 90:
        body = " ".join(words[:90]).rstrip(" ,;") + " ..."
    return hook if not body else f"{hook}\n\n{body}"


def _card_text(content) -> str:
    """Prefer the model's structured card text; fall back to the caption."""
    card = (getattr(content, "card_description", "") or "").strip()
    return card if card else _card_description(content)


def generate_draft(cfg: Config, day_index: int, post_date: str, out_dir: Path, slot_index: int = 0) -> dict:
    """Generate content + image and store a draft row. Returns a record dict."""
    content = generate_content(cfg, day_index=day_index, slot_index=slot_index)
    log.info("Generated topic: %s", content.topic)

    # Branded card image (offline, fast, format-aware design).
    from src.overlay import lesson_card

    # One image file per post: multiple posts share a day folder, so a fixed
    # name would overwrite earlier cards and every DB row would point to the
    # last one.
    image_path = out_dir / "post.jpg"
    n = 2
    while image_path.exists():
        image_path = out_dir / f"post-{n}.jpg"
        n += 1
    description = _card_text(content)
    is_quiz = cfg.is_quiz_format(content.format)
    card_title = (content.series or content.title) if is_quiz else content.title
    card_kicker = (
        str(content.format or "").replace("_", " ").title()
        if is_quiz
        else (content.series or content.format or "")
    )
    lesson_card(
        image_path,
        cfg,
        title=card_title,
        description=description,
        page_name=cfg.page_name,
        tagline=cfg.tagline,
        variant=content.format or "",
        kicker=card_kicker,
    )

    # Short caption: the lesson already lives in the image.
    fb_post = build_fb_message(content, cfg)
    caption_short = content.hook
    if content.cta:
        caption_short += "\n\n" + content.cta
    if content.hashtags:
        caption_short += "\n\n" + " ".join(content.hashtags)

    post_id = db.insert_post(
        post_date=post_date,
        topic=content.topic,
        pillar=content.pillar,
        title=content.title,
        hook=content.hook,
        image_prompt=content.image_prompt,
        caption=caption_short,
        hashtags=content.hashtags,
        alt_text=content.alt_text,
        image_path=str(image_path),
        first_comment=fb_post.first_comment,
        status="draft",
    )

    record = {
        "id": post_id,
        "topic": content.topic,
        "pillar": content.pillar,
        "series": content.series,
        "format": content.format,
        "title": content.title,
        "overlay_text": content.overlay_text,
        "hook": content.hook,
        "caption": caption_short,
        "card_description": description,
        # Structured quiz data is the single source of truth for the reel's
        # per-question reveal (correct label + text + explanation).
        "questions": [q.model_dump() for q in (content.questions or [])],
        "hashtags": content.hashtags,
        "cta": content.cta,
        "practice_prompt": content.practice_prompt,
        "alt_text": content.alt_text,
        "image_prompt": content.image_prompt,
        "image_path": str(image_path),
        "first_comment": fb_post.first_comment,
    }
    (out_dir / f"post-{post_id}.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return record


def _find_scheduled_at(fb: FacebookClient, ts: int) -> str | None:
    """Return the id of a scheduled post at exactly ``ts`` (dedupe after retry)."""
    try:
        for p in fb.scheduled_posts():
            if int(p.get("scheduled_publish_time", 0)) == int(ts):
                return p.get("id")
    except FacebookError:
        pass
    return None


def _publish_photo_safe(
    fb: FacebookClient,
    image_path: str,
    caption: str,
    schedule_ts: int | None,
    test_unpublished: bool,
    attempts: int = 3,
) -> dict:
    """Upload a photo, retrying connection drops safely.

    For *scheduled* posts a retry cannot duplicate: before retrying we check
    whether a post already exists at the exact timestamp. For immediate posts we
    verify against recent page posts by message text.
    """
    last: FacebookError | None = None
    for attempt in range(1, attempts + 1):
        try:
            return fb.publish_photo(
                image_path, caption,
                schedule_ts=schedule_ts, unpublished_test=test_unpublished,
            )
        except FacebookError as e:
            last = e
            if e.is_token_error or e.is_blocked:
                raise
            # did it actually land despite the dropped connection?
            if schedule_ts:
                found = _find_scheduled_at(fb, schedule_ts)
                if found:
                    log.warning("Post already scheduled at %s after connection drop.", schedule_ts)
                    return {"id": found, "post_id": found}
            else:
                try:
                    for p in fb.recent_page_posts(5):
                        if (p.get("message") or "").strip() == caption.strip():
                            log.warning("Post already published after connection drop.")
                            return {"id": p.get("id"), "post_id": p.get("id")}
                except FacebookError:
                    pass
            if attempt == attempts:
                raise
            log.warning("Connection dropped (attempt %s/%s); retrying.", attempt, attempts)
            time.sleep(5)
    raise last  # pragma: no cover


def reel_path_for(row: dict, image_path: str | Path) -> Path:
    """Deterministic MP4 path next to the quiz image."""
    return Path(image_path).with_name(f"reel-{row['id']}.mp4")


def cleanup_published_files(cfg: Config, row: dict) -> int:
    """Remove the local image/JSON once Facebook has the post.

    The small SQLite row is kept (topic/title/history) so dedupe still works;
    only the generated files, which are the actual disk load, are deleted.
    Files outside the site's ``output`` folder are never touched (e.g. manual
    images supplied by the user).
    """
    image = row.get("image_path")
    if not image:
        return 0
    output_root = (Path(cfg.root) / "output").resolve()
    try:
        path = Path(image).resolve()
        path.relative_to(output_root)
    except (ValueError, OSError):
        return 0

    removed = 0
    for target in (path, path.parent / f"post-{row['id']}.json", reel_path_for(row, path)):
        try:
            if target.is_file():
                target.unlink()
                removed += 1
        except OSError as e:
            log.warning("Could not remove %s: %s", target, e)
    try:
        if path.parent.is_dir() and not any(path.parent.iterdir()):
            path.parent.rmdir()
    except OSError:
        pass
    # Keep the history row, but drop the now-dead path.
    db.update_post(row["id"], image_path="")
    return removed


def publish_row(
    cfg: Config,
    row: dict,
    test_unpublished: bool = False,
    schedule_ts: int | None = None,
) -> dict:
    """Publish a stored draft. Raises FacebookError on failure."""
    fb = FacebookClient(cfg)
    image_path = row.get("image_path")
    if not image_path or not Path(image_path).exists():
        raise FacebookError(f"Image missing for post #{row['id']}: {image_path}")

    reels_cfg = getattr(cfg, "reels", None)
    reels_on = bool(reels_cfg and reels_cfg.enabled)
    reel_only = reels_on and str(getattr(reels_cfg, "mode", "both")).lower() == "reel_only"
    reel_result: dict | None = None

    if reel_only:
        # Reel replaces the photo post; a failure here must not be swallowed.
        reel = build_reel(image_path, load_record(row), cfg, reel_path_for(row, image_path))
        reel_result = fb.publish_reel(
            reel,
            description=row["caption"],
            title=row.get("topic"),
            schedule_ts=schedule_ts,
        )
        result = reel_result
    else:
        result = _publish_photo_safe(
            fb,
            image_path,
            row["caption"],
            schedule_ts=schedule_ts,
            test_unpublished=test_unpublished,
        )
        if reels_on and not test_unpublished:
            # Photo is already live: a reel failure is non-fatal.
            try:
                reel = build_reel(image_path, load_record(row), cfg, reel_path_for(row, image_path))
                reel_result = fb.publish_reel(
                    reel,
                    description=row["caption"],
                    title=row.get("topic"),
                    schedule_ts=schedule_ts,
                )
            except Exception as e:  # noqa: BLE001 - photo must stay published
                log.warning("Reel failed for post #%s (photo posted fine): %s", row["id"], e)

    post_id = result.get("post_id") or result.get("id")

    first_comment = row.get("first_comment")
    if not first_comment:
        hashtags = row.get("hashtags") or []
        if cfg.hashtags_in_comment and hashtags:
            first_comment = " ".join(hashtags)
    if first_comment and post_id:
        try:
            fb.add_first_comment(post_id, first_comment)
        except FacebookError as e:  # non-fatal
            log.warning("Could not add first comment: %s", e)

    if schedule_ts:
        status = "scheduled"
    elif test_unpublished:
        status = "unpublished_test"
    else:
        status = "published"
    db.update_post(row["id"], status=status, fb_post_id=str(post_id), scheduled_ts=schedule_ts)
    if reel_result:
        log.info("Reel for post #%s -> video_id=%s", row["id"], reel_result.get("video_id"))
    if getattr(cfg, "cleanup_after_publish", True):
        removed = cleanup_published_files(cfg, row)
        if removed:
            log.info("Cleaned up %s local file(s) for post #%s", removed, row["id"])
    return {"post_id": post_id, "status": status}


# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #
def cmd_check_token(args) -> int:
    cfg = _configure(args)
    if not cfg.facebook.page_token:
        print("FB_PAGE_TOKEN not set. Run: python scripts/setup_token.py")
        return EXIT_TOKEN
    try:
        data = FacebookClient(cfg).check_token()
    except FacebookError as e:
        print(f"Token check failed: {e}")
        return EXIT_TOKEN
    valid = data.get("is_valid")
    scopes = data.get("scopes", [])
    print(f"is_valid : {valid}")
    print(f"type     : {data.get('type')}")
    print(f"app_id   : {data.get('app_id')}")
    print(f"expires  : {data.get('expires_at') or 'never (page token)'}")
    print(f"scopes   : {', '.join(scopes) if scopes else '(none)'}")
    needed = {
        "pages_show_list", "pages_read_engagement", "pages_manage_posts",
        "pages_manage_engagement",  # first-comment answer key
    }
    missing = needed - set(scopes)
    if missing:
        print(f"WARNING  : missing scopes: {', '.join(sorted(missing))}")
    return EXIT_OK if valid else EXIT_TOKEN


def cmd_generate(args) -> int:
    cfg = _configure(args)
    day = _today(cfg)
    out_dir = _out_dir(cfg, day)
    try:
        record = generate_draft(cfg, _day_index(cfg), day.isoformat(), out_dir)
    except (ContentError, ImageError, LLMError) as e:
        log.error("Generation failed: %s", e)
        return EXIT_GENERATION
    print(json.dumps(record, ensure_ascii=False, indent=2))
    return EXIT_OK


def cmd_publish(args) -> int:
    cfg = _configure(args, require_token=True)
    row = db.get_post(args.id)
    if not row:
        print(f"No post with id {args.id}")
        return EXIT_GENERATION
    try:
        res = publish_row(cfg, row, test_unpublished=args.test_unpublished)
    except FacebookError as e:
        db.update_post(args.id, status="failed", error=str(e))
        log.error("Publish failed: %s", e)
        return EXIT_TOKEN if e.is_token_error else EXIT_FB
    print(f"Published post #{args.id} -> fb_post_id={res['post_id']} ({res['status']})")
    return EXIT_OK


def cmd_reel(args) -> int:
    """Build (and optionally publish) a narrated reel from an existing draft."""
    cfg = _configure(args, require_token=not args.dry_run)
    row = db.get_post(args.id)
    if not row:
        print(f"No post with id {args.id}")
        return EXIT_GENERATION
    image = row.get("image_path")
    if not image or not Path(image).is_file():
        print(f"Image missing for post #{args.id}; generate a fresh draft first.")
        return EXIT_GENERATION
    audio = args.audio or (getattr(getattr(cfg, "reels", None), "audio_path", "") or "")
    if audio and not Path(audio).is_file():
        print(f"Audio file not found: {audio}")
        return EXIT_GENERATION

    out = reel_path_for(row, image)
    try:
        build_reel(image, load_record(row), cfg, out, audio_override=audio or None)
    except Exception as e:  # noqa: BLE001 - CLI reports any build failure
        log.error("Reel build failed: %s", e)
        return EXIT_GENERATION
    print(f"Reel built: {out} ({out.stat().st_size} bytes)")

    if args.dry_run:
        return EXIT_OK
    try:
        res = FacebookClient(cfg).publish_reel(
            out, description=row["caption"], title=row.get("topic")
        )
    except FacebookError as e:
        log.error("Reel publish failed: %s", e)
        return EXIT_TOKEN if e.is_token_error else EXIT_FB
    print(f"Reel published for post #{args.id} -> video_id={res['video_id']}")
    return EXIT_OK


def cmd_run(args) -> int:
    cfg = _configure(args)
    day = _today(cfg)
    out_dir = _out_dir(cfg, day)
    try:
        record = generate_draft(cfg, _day_index(cfg), day.isoformat(), out_dir)
    except (ContentError, ImageError, LLMError) as e:
        log.error("Generation failed: %s", e)
        return EXIT_GENERATION

    print(f"\nTopic : {record['topic']}\nTitle : {record['title']}\nImage : {record['image_path']}")

    if args.dry_run:
        print("\n[DRY RUN] Post assembled but NOT published:\n")
        print(record["caption"])
        return EXIT_OK

    if cfg.require_approval and not args.yes:
        if not approve(record["caption"], record["image_path"], open_preview=not args.no_open):
            print("Not approved. Draft saved.")
            return EXIT_OK

    try:
        res = publish_row(cfg, record, test_unpublished=args.test_unpublished)
    except FacebookError as e:
        db.update_post(record["id"], status="failed", error=str(e))
        log.error("Publish failed: %s", e)
        if e.is_token_error:
            print("Token invalid (code 190). Redo the token setup.")
            return EXIT_TOKEN
        if e.is_blocked:
            print("Facebook blocked posting (code 368). Stop automation for 24-48h.")
        return EXIT_FB
    print(f"Done -> fb_post_id={res['post_id']} ({res['status']})")
    return EXIT_OK


def cmd_schedule_week(args) -> int:
    cfg = _configure(args, require_token=True)
    existing = db.scheduled_timestamps()
    failures = 0
    for offset in range(7):
        ts = next_post_ts(cfg.post_time, cfg.timezone, day_offset=offset)
        when = datetime.fromtimestamp(ts, ZoneInfo(cfg.timezone))
        target = when.date()
        if ts in existing:
            print(f"[{offset + 1}/7] {when:%Y-%m-%d %H:%M} -> already scheduled, skipping")
            continue
        out_dir = _out_dir(cfg, target)
        try:
            record = generate_draft(
                cfg, target.toordinal(), target.isoformat(), out_dir
            )
            res = publish_row(cfg, record, schedule_ts=ts)
            existing.add(ts)
            print(f"[{offset + 1}/7] {when:%Y-%m-%d %H:%M} -> post_id={res['post_id']} :: {record['topic']}")
        except (ContentError, ImageError, LLMError) as e:
            failures += 1
            log.error("Day %s generation failed: %s", target, e)
        except FacebookError as e:
            failures += 1
            log.error("Day %s publish failed: %s", target, e)
            if e.is_token_error:
                return EXIT_TOKEN
    return EXIT_OK if failures == 0 else EXIT_FB


def cmd_schedule_days(args) -> int:
    """Schedule several posts per day (best times) for the next ``days`` days."""
    cfg = _configure(args, require_token=True)
    today = _today(cfg)
    days = max(1, args.days)
    times = cfg.posting_times()
    # Self-heal: drop DB rows for scheduled posts that no longer exist on FB
    # (e.g. deleted manually), so freed slots can be re-filled.
    # scheduled_posts only lists photo posts. In reel_only mode the stored
    # fb_post_id is a video id, so reconciling here would wrongly mark every
    # scheduled reel as stale and duplicate it on the next run.
    reels_cfg = getattr(cfg, "reels", None)
    reel_only = bool(
        reels_cfg
        and reels_cfg.enabled
        and str(getattr(reels_cfg, "mode", "both")).lower() == "reel_only"
    )
    if not reel_only:
        try:
            live = [p["id"] for p in FacebookClient(cfg).scheduled_posts()]
            cleared = db.reconcile_scheduled(live)
            if cleared:
                print(f"Reconciled {cleared} stale scheduled row(s).")
        except FacebookError as e:
            log.warning("Could not verify scheduled posts on Facebook: %s", e)
    existing = db.scheduled_timestamps()
    failures = 0
    made = 0
    for ts, target, slot_index in plan_slots(times, cfg.timezone, today, days):
        slot = times[slot_index]
        if ts in existing:
            when = datetime.fromtimestamp(ts, ZoneInfo(cfg.timezone))
            print(f"{when:%Y-%m-%d %H:%M} -> already scheduled, skipping")
            continue
        out_dir = _out_dir(cfg, target)
        try:
            record = generate_draft(
                cfg, target.toordinal(), target.isoformat(), out_dir, slot_index
            )
            res = publish_row(cfg, record, schedule_ts=ts)
            existing.add(ts)
        except (ContentError, ImageError, LLMError) as e:
            failures += 1
            log.error("Slot %s (%s) generation failed: %s", slot, target, e)
            time.sleep(12)
            continue
        except FacebookError as e:
            failures += 1
            log.error("Slot %s (%s) publish failed: %s", slot, target, e)
            if e.is_token_error:
                return EXIT_TOKEN
            if e.is_blocked:
                print("Facebook blocked posting (code 368). Stop automation for 24-48h.")
                return EXIT_FB
            time.sleep(12)
            continue
        made += 1
        when = datetime.fromtimestamp(ts, ZoneInfo(cfg.timezone))
        print(f"{when:%Y-%m-%d %H:%M} -> post_id={res['post_id']} :: {record['topic']}")
        time.sleep(12)  # respect Gemini free-tier per-minute quota (5 req/min)
    print(f"\nScheduled {made} post(s) across {days} day(s).")
    return EXIT_OK if failures == 0 else EXIT_FB


def _slot_for_ts(ts: int, cfg: Config, today: date) -> tuple[int, str, int]:
    """Map a scheduled timestamp back to (day_offset, iso_date, slot_index)."""
    local = datetime.fromtimestamp(ts, ZoneInfo(cfg.timezone))
    day_offset = (local.date() - today).days
    slot_index = 0
    for i, s in enumerate(cfg.posting_times()):
        try:
            hh, mm = (int(x) for x in str(s).split(":"))
        except Exception:
            continue
        if local.hour == hh and local.minute == mm:
            slot_index = i
            break
    return day_offset, local.date().isoformat(), slot_index


def cmd_refresh(args) -> int:
    """Replace *our own* upcoming scheduled posts with freshly generated unique
    ones (new card design), keeping the exact same time slots.

    Posts we did not create (e.g. legacy manual ones) are left untouched.
    """
    cfg = _configure(args, require_token=True)
    days = max(1, args.days)
    now = int(time.time())
    horizon = now + days * 86400
    fb = FacebookClient(cfg)
    try:
        scheduled = fb.scheduled_posts()
    except FacebookError as e:
        log.error("Could not list scheduled posts: %s", e)
        return EXIT_FB

    ours = db.scheduled_fb_ids()
    targets = [
        p for p in scheduled
        if now < int(p.get("scheduled_publish_time", 0)) <= horizon
        and db._norm_pid(p.get("id")) in ours
    ]
    skipped = len([
        p for p in scheduled
        if now < int(p.get("scheduled_publish_time", 0)) <= horizon
        and db._norm_pid(p.get("id")) not in ours
    ])
    print(f"Found {len(targets)} of our scheduled post(s) in the next {days} day(s) "
          f"(leaving {skipped} non-system post(s) untouched).")

    removed_ids: list[str] = []
    slots: list[int] = []
    for p in sorted(targets, key=lambda x: int(x.get("scheduled_publish_time", 0))):
        ts = int(p["scheduled_publish_time"])
        when = datetime.fromtimestamp(ts, ZoneInfo(cfg.timezone))
        try:
            fb.delete_post(p["id"])
            removed_ids.append(p["id"])
            slots.append(ts)
            print(f"  deleted {p['id']} @ {when:%Y-%m-%d %H:%M}")
        except FacebookError as e:
            log.warning("Could not delete %s: %s", p["id"], e)
        time.sleep(1)

    cleared = db.delete_by_fb_ids(removed_ids)
    print(f"Cleared {cleared} DB row(s). Regenerating fresh posts at the same times...\n")

    today = _today(cfg)
    failures = 0
    made = 0
    for ts in sorted(slots):
        day_offset, iso, slot_index = _slot_for_ts(ts, cfg, today)
        out_dir = _out_dir(cfg, date.fromisoformat(iso))
        when = datetime.fromtimestamp(ts, ZoneInfo(cfg.timezone))
        try:
            record = generate_draft(
                cfg, today.toordinal() + day_offset, iso, out_dir, slot_index
            )
            res = publish_row(cfg, record, schedule_ts=ts)
        except (ContentError, ImageError, LLMError) as e:
            failures += 1
            log.error("Slot %s generation failed: %s", when, e)
            time.sleep(12)
            continue
        except FacebookError as e:
            failures += 1
            log.error("Slot %s publish failed: %s", when, e)
            if e.is_token_error:
                return EXIT_TOKEN
            if e.is_blocked:
                print("Facebook blocked posting (code 368). Stop automation for 24-48h.")
                return EXIT_FB
            time.sleep(12)
            continue
        made += 1
        print(f"{when:%Y-%m-%d %H:%M} -> post_id={res['post_id']} :: {record['topic']}")
        time.sleep(12)  # respect Gemini free-tier per-minute quota

    print(f"\nRescheduled {made} post(s); {failures} failed.")
    return EXIT_OK if failures == 0 else EXIT_FB


def cmd_list(args) -> int:
    rows = db.list_posts(20)
    if not rows:
        print("No posts yet.")
        return EXIT_OK
    print(f"{'id':>4}  {'date':<10}  {'status':<17}  topic")
    for r in rows:
        print(f"{r['id']:>4}  {r['post_date']:<10}  {r['status']:<17}  {r['topic']}")
    return EXIT_OK


# --------------------------------------------------------------------------- #
# Argument parsing
# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="main.py", description="Facebook Page auto-poster")
    p.add_argument(
        "--site",
        default=None,
        help="site folder name under sites/ (default: root single-page setup)",
    )
    # Also allow --site after the command, e.g. `main.py generate --site page2`.
    site_opt = argparse.ArgumentParser(add_help=False)
    site_opt.add_argument(
        "--site",
        default=argparse.SUPPRESS,
        help="site folder name under sites/ (default: root single-page setup)",
    )
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("check-token", parents=[site_opt], help="Validate the Page token")

    sub.add_parser("generate", parents=[site_opt], help="Generate content + image as a draft")
    sub.add_parser("list", parents=[site_opt], help="List the last 20 posts")

    pub = sub.add_parser("publish", parents=[site_opt], help="Publish a saved draft now")
    pub.add_argument("--id", type=int, required=True)
    pub.add_argument("--test-unpublished", action="store_true")

    reel = sub.add_parser(
        "reel", parents=[site_opt],
        help="Build (and publish) a narrated 9:16 reel from an existing draft",
    )
    reel.add_argument("--id", type=int, required=True)
    reel.add_argument("--audio", default=None, help="local Islamic audio file (overrides config)")
    reel.add_argument("--dry-run", action="store_true", help="build the MP4 but do not upload")

    run = sub.add_parser("run", parents=[site_opt], help="generate -> (approval) -> publish now")
    run.add_argument("--dry-run", action="store_true", help="generate but post nothing")
    run.add_argument("--test-unpublished", action="store_true", help="post as unpublished (admins only)")
    run.add_argument("--yes", action="store_true", help="skip the approval prompt")
    run.add_argument("--no-open", action="store_true", help="do not open the image viewer for approval")

    sub.add_parser(
        "schedule-week", parents=[site_opt],
        help="Generate 7 posts and schedule them on Facebook",
    )
    sd = sub.add_parser(
        "schedule-days",
        parents=[site_opt],
        help="Schedule posts at best times for the next N days (uses post_times)",
    )
    sd.add_argument("--days", type=int, default=1, help="number of days to schedule (default 1)")
    rf = sub.add_parser(
        "refresh",
        parents=[site_opt],
        help="Delete OUR upcoming scheduled posts and reschedule fresh ones (same times)",
    )
    rf.add_argument("--days", type=int, default=7, help="days ahead to replace (default 7)")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handler = {
        "check-token": cmd_check_token,
        "generate": cmd_generate,
        "publish": cmd_publish,
        "reel": cmd_reel,
        "run": cmd_run,
        "schedule-week": cmd_schedule_week,
        "schedule-days": cmd_schedule_days,
        "refresh": cmd_refresh,
        "list": cmd_list,
    }[args.command]
    try:
        return handler(args)
    except FacebookError as e:
        log.error("Facebook error: %s", e)
        return EXIT_TOKEN if e.is_token_error else EXIT_FB
    except Exception as e:  # noqa: BLE001 - top-level guard
        log.error("Unexpected error: %s\n%s", e, traceback.format_exc())
        return EXIT_GENERATION


if __name__ == "__main__":
    sys.exit(main())
