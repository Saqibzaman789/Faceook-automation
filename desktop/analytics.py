"""Pure analytics, token health, CSV export and backup helpers for the desktop UI."""
from __future__ import annotations

import csv
import json
import shutil
import zipfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

STATUS_COLORS = {
    "published": "#22C55E",
    "scheduled": "#1877F2",
    "draft": "#F59E0B",
    "failed": "#EF4444",
    "unpublished_test": "#8FA4BC",
}


def post_stats(posts: list[dict[str, Any]]) -> dict[str, int]:
    counts = Counter(str(r.get("status") or "unknown") for r in posts)
    return {
        "total": len(posts),
        "published": counts.get("published", 0),
        "scheduled": counts.get("scheduled", 0),
        "draft": counts.get("draft", 0),
        "failed": counts.get("failed", 0),
        "other": sum(v for k, v in counts.items() if k not in STATUS_COLORS),
    }


def daily_activity(posts: list[dict[str, Any]], days: int = 7) -> list[tuple[str, int]]:
    """Counts per day for the last ``days`` days (oldest first)."""
    counts = Counter(str(r.get("post_date") or "")[:10] for r in posts)
    today = datetime.now().date()
    out = []
    for offset in range(days - 1, -1, -1):
        day = (today - __import__("datetime").timedelta(days=offset)).isoformat()
        out.append((day, counts.get(day, 0)))
    return out


def token_health(debug: dict[str, Any]) -> dict[str, Any]:
    """Summarise debug_token data into a human-friendly health report."""
    if not debug:
        return {"label": "Not checked", "detail": "Verify your token to see health.", "ok": False}
    expires = int(debug.get("expires_at") or 0)
    if not expires:
        return {"label": "Healthy (never expires)", "detail": "Long-lived Page token.", "ok": True}
    now = int(datetime.now().timestamp())
    days = (expires - now) / 86400
    if days <= 0:
        return {"label": "Expired", "detail": "Generate a new Page token.", "ok": False}
    if days < 7:
        return {"label": f"Expiring in {days:.1f} days",
                "detail": "Refresh soon to avoid failed posts.", "ok": False}
    return {"label": f"Valid for {int(days)} days",
            "detail": datetime.fromtimestamp(expires).strftime("%Y-%m-%d"), "ok": True}


def export_csv(posts: list[dict[str, Any]], path: Path) -> Path:
    path = Path(path)
    fields = ["id", "post_date", "status", "pillar", "topic", "title",
              "fb_post_id", "scheduled_ts", "error", "created_at"]
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in posts:
            writer.writerow({k: row.get(k, "") for k in fields})
    return path


def backup_data(root: Path, destination: Path | None = None) -> Path:
    """Zip root settings plus every connected Page's own config.yaml/.env/database."""
    root = Path(root)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = Path(destination or (root / "backups")) / f"fb-autopost-backup-{stamp}.zip"
    target.parent.mkdir(parents=True, exist_ok=True)
    items = [root / ".env", root / "config.yaml", root / "data" / "posts.db",
             root / "logs" / "autopost.log"]
    sites_dir = root / "sites"
    if sites_dir.is_dir():
        for site in sorted(sites_dir.iterdir()):
            if not site.is_dir():
                continue
            for rel in ("config.yaml", ".env", "page.json", "data/posts.db"):
                items.append(site / rel)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for item in items:
            if item.is_file():
                zf.write(item, item.relative_to(root))
    try:
        target.chmod(0o600)
    except OSError:
        pass
    return target


def restore_config(backup_zip: Path, root: Path) -> list[str]:
    """Restore root and per-Page .env / config.yaml / posts.db from a backup zip."""
    root = Path(root)
    restored: list[str] = []
    allowed = {".env", "config.yaml", "data/posts.db"}
    site_files = {".env", "config.yaml", "page.json", "data/posts.db"}
    with zipfile.ZipFile(backup_zip) as zf:
        for name in zf.namelist():
            clean = Path(name)
            if clean.is_absolute() or ".." in clean.parts:
                continue
            if name in allowed:
                pass
            elif (clean.parts[0] == "sites" and len(clean.parts) >= 3
                  and "/".join(clean.parts[2:]) in site_files):
                pass
            else:
                continue
            dest = root / clean
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(zf.read(name))
            restored.append(name)
    return restored


def json_preview(value: Any, limit: int = 1200) -> str:
    text = json.dumps(value, indent=2, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[:limit] + "\n... (truncated)"
