"""Facebook Page connection helpers used by the desktop app.

Everything goes through the official Meta Graph API. Tokens are written only to
the local .env file (chmod 600 on POSIX) and never logged or shown in full.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv, set_key

from src.config import ENV_PATH, mask

from . import pages

REQUIRED_SCOPES = {
    "pages_show_list",
    "pages_read_engagement",
    "pages_manage_posts",
}
OPTIONAL_SCOPES = {"pages_manage_engagement"}


CREDENTIAL_KEYS = (
    "FB_APP_ID", "FB_APP_SECRET", "FB_PAGE_ID", "FB_PAGE_TOKEN",
    "FB_GRAPH_VERSION", "GEMINI_API_KEY", "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY", "LLM_PROVIDER", "LLM_MODEL", "IMAGE_PROVIDER",
)


def load_credentials(env_path: Path | None = None) -> dict[str, str]:
    path = Path(env_path or pages.env_path())
    pages.reload_env(pages.active_slug()) if env_path is None else load_dotenv(path, override=True)
    return {k: (os.getenv(k) or "").strip() for k in CREDENTIAL_KEYS}


def _save_env_map(path: Path, values: dict[str, str], *, sync_env: bool) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text("", encoding="utf-8")
    for key, value in values.items():
        set_key(str(path), key, str(value).strip())
        if sync_env:
            os.environ[key] = str(value).strip()
    _lock_file(path)
    return path


def save_credentials(
    app_id: str,
    app_secret: str,
    page_token: str,
    page_id: str = "",
    graph_version: str = "v23.0",
    env_path: Path | None = None,
) -> Path:
    path = Path(env_path or pages.env_path())
    values = {
        "FB_APP_ID": app_id.strip(),
        "FB_APP_SECRET": app_secret.strip(),
        "FB_PAGE_TOKEN": page_token.strip(),
        "FB_GRAPH_VERSION": graph_version.strip() or "v23.0",
    }
    if page_id.strip():
        values["FB_PAGE_ID"] = page_id.strip()
    for key, value in values.items():
        if not value:
            raise ValueError(f"{key} is required")
    return _save_env_map(path, values, sync_env=env_path is None)


def save_env_values(values: dict[str, str], env_path: Path | None = None) -> Path:
    """Save arbitrary .env settings to the active Page's .env without touching other keys."""
    path = Path(env_path or pages.env_path())
    return _save_env_map(path, {k: str(v).strip() for k, v in values.items()},
                         sync_env=env_path is None)


def _lock_file(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass  # Windows uses ACLs; ignore


def _graph(version: str) -> str:
    return f"https://graph.facebook.com/{version.strip() or 'v23.0'}"


def _safe_error(resp: requests.Response) -> str:
    try:
        err = resp.json().get("error", {})
        msg = err.get("message") or resp.text[:200]
        code = err.get("code")
        return f"Graph API error {code}: {msg}" if code else str(msg)
    except Exception:
        return f"HTTP {resp.status_code}"


def debug_token(
    app_id: str,
    app_secret: str,
    page_token: str,
    graph_version: str = "v23.0",
    session: requests.Session | None = None,
) -> dict[str, Any]:
    """Return debug_token ``data`` for the supplied token."""
    s = session or requests
    r = s.get(
        f"{_graph(graph_version)}/debug_token",
        params={
            "input_token": page_token.strip(),
            "access_token": f"{app_id.strip()}|{app_secret.strip()}",
        },
        timeout=25,
    )
    if not r.ok:
        raise RuntimeError(_safe_error(r))
    return r.json().get("data", {})


def fetch_pages(
    token: str,
    graph_version: str = "v23.0",
    session: requests.Session | None = None,
) -> list[dict[str, Any]]:
    """List Pages managed by the token (or resolve one Page by its token)."""
    s = session or requests
    r = s.get(
        f"{_graph(graph_version)}/me/accounts",
        params={"access_token": token.strip(), "limit": "50"},
        timeout=25,
    )
    if r.ok:
        return r.json().get("data", [])

    # A Page Access Token cannot call /me/accounts; look up its own Page id.
    r2 = s.get(
        f"{_graph(graph_version)}/me",
        params={"fields": "id,name", "access_token": token.strip()},
        timeout=25,
    )
    if r2.ok:
        data = r2.json()
        if data.get("id"):
            return [{"id": str(data["id"]), "name": str(data.get("name") or "Facebook Page")}]
    return []


def verify_connection(
    app_id: str,
    app_secret: str,
    page_token: str,
    page_id: str = "",
    graph_version: str = "v23.0",
    session: requests.Session | None = None,
) -> dict[str, Any]:
    """Validate credentials and return a UI-friendly connection summary."""
    for label, value in (("App ID", app_id), ("App Secret", app_secret), ("Page Token", page_token)):
        if not value.strip():
            return {"ok": False, "message": f"{label} is required."}

    try:
        data = debug_token(app_id, app_secret, page_token, graph_version, session)
    except (requests.RequestException, RuntimeError) as e:
        return {"ok": False, "message": str(e), "debug": {}}

    if not data.get("is_valid"):
        return {"ok": False, "message": "Token is invalid or expired. Generate a new token.", "debug": data}

    scopes = set(data.get("scopes") or [])
    missing = sorted(REQUIRED_SCOPES - scopes)
    if missing:
        return {
            "ok": False,
            "message": "Missing permissions: " + ", ".join(missing),
            "debug": data,
            "missing_scopes": missing,
        }

    # A page token's user_id is the Page id itself.
    effective_page_id = page_id.strip() or str(data.get("user_id") or "")
    pages = fetch_pages(page_token, graph_version, session)
    if pages and effective_page_id:
        matching = next((p for p in pages if str(p.get("id")) == effective_page_id), None)
        page_name = matching.get("name", "") if matching else ""
    else:
        page_name = pages[0].get("name", "") if pages else ""

    return {
        "ok": True,
        "message": "Connected to Facebook Page successfully."
        + (f" ({page_name})" if page_name else ""),
        "debug": data,
        "pages": pages,
        "page_id": effective_page_id,
        "page_name": page_name,
        "token_type": data.get("type", ""),
        "expires_at": data.get("expires_at", 0),
        "scopes": sorted(scopes),
        "page_token_preview": mask(page_token.strip()),
    }


def exchange_short_token(
    app_id: str,
    app_secret: str,
    short_token: str,
    graph_version: str = "v23.0",
    session: requests.Session | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Exchange a short-lived user token for a long-lived token and list Pages."""
    s = session or requests
    r = s.get(
        f"{_graph(graph_version)}/oauth/access_token",
        params={
            "grant_type": "fb_exchange_token",
            "client_id": app_id.strip(),
            "client_secret": app_secret.strip(),
            "fb_exchange_token": short_token.strip(),
        },
        timeout=25,
    )
    if not r.ok:
        raise RuntimeError(_safe_error(r))
    long_token = r.json().get("access_token", "")
    if not long_token:
        raise RuntimeError("Facebook did not return a long-lived token.")
    return long_token, fetch_pages(long_token, graph_version, s)
