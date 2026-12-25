"""Bridge between the Tkinter UI and the existing CLI/pipeline modules.

All long-running work runs on a worker thread; results are delivered back to the
Tk main loop through a Queue so the UI never freezes.
"""
from __future__ import annotations

import contextlib
import io
import json
import queue
import re
import time
import tkinter as tk
from pathlib import Path
from typing import Any, Callable

import yaml

import main as cli
from src import db
from src.config import CONFIG_PATH, load

from . import pages
from .credentials import load_credentials, save_credentials, save_env_values, verify_connection


class JobRunner:
    """Run callables off the UI thread and marshal completion onto Tk.

    Battery friendly: no idle polling timer. The 150 ms drain timer only runs
    while a job is in flight and stops as soon as the queue is empty.
    """

    def __init__(self, root: tk.Tk, interval: int = 150):
        self.root = root
        self.interval = interval
        self.queue: queue.Queue[tuple[Callable, tuple]] = queue.Queue()
        self.busy = False
        self._after: str | None = None

    def _schedule(self) -> None:
        if self._after is not None or self.busy is False and self.queue.empty():
            return
        try:
            self._after = self.root.after(self.interval, self._drain)
        except tk.TclError:
            self._after = None

    def _drain(self) -> None:
        self._after = None
        try:
            while True:
                callback, args = self.queue.get_nowait()
                try:
                    callback(*args)
                finally:
                    self.queue.task_done()
        except queue.Empty:
            pass
        if self.busy or not self.queue.empty():
            self._schedule()

    def submit(
        self,
        fn: Callable[[], Any],
        on_start: Callable[[], None] | None = None,
        on_done: Callable[[Any], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        if self.busy:
            return
        self.busy = True
        if on_start:
            on_start()

        def work() -> None:
            try:
                result = fn()
                self.queue.put((self._finish(on_done, on_error, None), (result,)))
            except Exception as e:  # noqa: BLE001 - surface to UI
                self.queue.put((self._finish(on_done, on_error, e), (None,)))

        import threading

        threading.Thread(target=work, daemon=True, name="fb-autopost-job").start()
        self._schedule()

    def _finish(self, on_done, on_error, error):
        def callback(result):
            self.busy = False
            if error is not None:
                if on_error:
                    on_error(error)
            elif on_done:
                on_done(result)
        return callback


def _argv(command: str, **kwargs) -> list[str]:
    """Translate keyword args into CLI flags (``dry_run`` → ``--dry-run``)."""
    argv = [command]
    for key, value in kwargs.items():
        flag = "--" + key.replace("_", "-")
        if value is None or value is False:
            continue
        if value is True:
            argv.append(flag)
        else:
            argv.extend((flag, str(value)))
    return argv


def run_cli_argv(argv: list[str]) -> tuple[int, str]:
    """Execute one CLI command from an argv list and capture its printed output."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = cli.main(list(argv))
    return code, out.getvalue().strip()


def run_cli(command: str, **kwargs) -> tuple[int, str]:
    """Execute one existing CLI command and capture its printed output."""
    return run_cli_argv(_argv(command, **kwargs))


def connect_facebook(
    app_id: str,
    app_secret: str,
    page_token: str,
    page_id: str = "",
    graph_version: str = "v23.0",
    save: bool = True,
) -> dict[str, Any]:
    """Verify credentials against Graph API and give this Page its own config.yaml."""
    result = verify_connection(app_id, app_secret, page_token, page_id, graph_version)
    if result.get("ok") and save:
        meta = pages.upsert_page(
            page_name=result.get("page_name") or "",
            page_id=result.get("page_id") or page_id,
            app_id=app_id,
            app_secret=app_secret,
            page_token=page_token,
            graph_version=graph_version,
        )
        pages.set_active(meta["slug"])
        result["slug"] = meta["slug"]
        result["yaml_path"] = str(pages.config_path())
        result["env_path"] = str(pages.env_path())
    return result


def status() -> dict[str, Any]:
    creds = load_credentials()
    connected = bool(creds["FB_APP_ID"] and creds["FB_APP_SECRET"] and creds["FB_PAGE_TOKEN"])
    cfg = load()
    db.set_db_path(cfg.database_path)
    rows = db.list_posts(30)
    return {
        "connected": connected,
        "app_id": creds["FB_APP_ID"],
        "page_id": creds["FB_PAGE_ID"] or cfg.facebook.page_id or "",
        "page_name": cfg.page_name,
        "page_slug": pages.active_slug(),
        "page_yaml": str(pages.config_path()),
        "page_token": bool(creds["FB_PAGE_TOKEN"]),
        "llm_provider": cfg.llm.provider,
        "image_provider": cfg.image.provider,
        "reels_enabled": bool(cfg.reels.enabled),
        "post_times": cfg.posting_times(),
        "timezone": cfg.timezone,
        "posts": rows,
    }


def generate_draft() -> dict[str, Any]:
    cfg = load()
    db.set_db_path(cfg.database_path)
    code, output = run_cli("generate")
    if code != 0:
        raise RuntimeError(output or "Draft generation failed. Check logs/autopost.log for details.")
    rows = db.list_posts(1)
    if not rows:
        raise RuntimeError("Draft generated but could not be loaded from the database.")
    row = dict(rows[0])
    json_file = Path(row["image_path"]).with_name(f"post-{row['id']}.json") if row.get("image_path") else None
    if json_file and json_file.is_file():
        try:
            row.update(json.loads(json_file.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
    return row


def publish_draft(post_id: int, test_unpublished: bool = False) -> str:
    code, output = run_cli("publish", id=post_id, test_unpublished=test_unpublished)
    if code != 0:
        raise RuntimeError(output or "Publishing failed. Check logs/autopost.log.")
    return output


def schedule_days(days: int = 1) -> str:
    code, output = run_cli("schedule-days", days=days)
    if code not in (0, cli.EXIT_FB):
        raise RuntimeError(output or "Scheduling failed. Check logs/autopost.log.")
    return output


def schedule_week() -> str:
    code, output = run_cli("schedule-week")
    if code not in (0, cli.EXIT_FB):
        raise RuntimeError(output or "Scheduling failed. Check logs/autopost.log.")
    return output


def build_reel(post_id: int, publish: bool = False, audio: str | None = None) -> str:
    kwargs: dict[str, Any] = {"id": post_id, "dry_run": not publish}
    if audio:
        kwargs["audio"] = audio
    code, output = run_cli("reel", **kwargs)
    if code != 0:
        raise RuntimeError(output or "Voice Reel build failed. Check logs/autopost.log.")
    return output


def facebook_scheduled_posts() -> list[dict[str, Any]]:
    cfg = load(require_token=True)
    from src.facebook import FacebookClient

    return FacebookClient(cfg).scheduled_posts()


def delete_scheduled_post(post_id: str) -> str:
    cfg = load(require_token=True)
    from src.facebook import FacebookClient

    fb = FacebookClient(cfg)
    fb.delete_post(post_id)
    db.set_db_path(cfg.database_path)
    db.reconcile_scheduled([p["id"] for p in fb.scheduled_posts()])
    return f"Deleted scheduled post {post_id}."


# --------------------------------------------------------------------------- #
# Settings persistence (comment-preserving .env and YAML edits)
# --------------------------------------------------------------------------- #
_YAML_LINE = re.compile(r"^(\s*)([A-Za-z0-9_-]+)\s*:(.*)$")


def _literal(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return json.dumps(list(value), ensure_ascii=False)
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value).strip()
    if text.startswith('"') and text.endswith('"'):
        return text
    return json.dumps(text, ensure_ascii=False)


def patch_yaml(path: Path, updates: dict[str, str | Any]) -> list[str]:
    """Update dotted keys such as ``reels.voice.style`` while keeping comments.

    Returns the list of keys that were not found (so callers can report them).
    """
    path = Path(path)
    if not path.is_file():
        return list(updates)
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    missing: list[str] = []

    for dotted, value in updates.items():
        parts = [p.strip() for p in dotted.split(".") if p.strip()]
        if not parts:
            continue
        start = 0
        indent = 0
        found = False
        for depth, part in enumerate(parts):
            last = depth == len(parts) - 1
            level_found = False
            for i in range(start, len(lines)):
                m = _YAML_LINE.match(lines[i].rstrip("\r\n"))
                if not m:
                    continue
                spaces, key, rest = m.groups()
                if len(spaces) != indent or key != part:
                    continue
                level_found = True
                if last:
                    comment = ""
                    if "#" in rest:
                        comment = "  " + rest[rest.index("#"):].rstrip("\r\n")
                    value_only = rest.split("#", 1)[0].strip()
                    if isinstance(value, (list, tuple)) and not value_only:
                        # Replace a block sequence ("- item" lines) in place.
                        item_indent = " " * (len(spaces) + 2)
                        end = i + 1
                        while end < len(lines):
                            raw = lines[end].rstrip("\r\n")
                            stripped = raw.lstrip()
                            lead = len(raw) - len(stripped)
                            if stripped.startswith("- ") and lead == len(spaces) + 2:
                                end += 1
                            elif not stripped:
                                end += 1
                            else:
                                break
                        lines[i + 1:end] = [f"{item_indent}- {_literal(v)}\n" for v in value]
                    else:
                        lines[i] = f"{spaces}{key}: {_literal(value)}{comment}\n"
                    found = True
                else:
                    indent = len(spaces) + 2
                    start = i + 1
                break
            if not level_found:
                missing.append(dotted)
                break

    path.write_text("".join(lines), encoding="utf-8")
    # Sanity check: still valid YAML.
    yaml.safe_load(path.read_text(encoding="utf-8"))
    return missing


def tail_log(limit: int = 120) -> str:
    from src.config import ROOT

    log_file = Path(ROOT) / "logs" / "autopost.log"
    if not log_file.is_file():
        return "No log file yet. Actions will appear here."
    lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
    return "\n".join(lines[-limit:])
