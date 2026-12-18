"""Exchange a short-lived user token for a long-lived Page token and save to .env.

Usage:
    1. developers.facebook.com/tools/explorer -> your app -> Get User Access Token
       with pages_show_list, pages_read_engagement, pages_manage_posts,
       pages_manage_engagement (first-comment answer key)
    2. python scripts/setup_token.py                 # main page (root .env)
       python scripts/setup_token.py --site page2    # sites/page2/.env

With ``--site`` the token is written to that site's .env, so the main page's
token is left untouched. Shared keys (FB_APP_ID, FB_APP_SECRET, ...) are still
read from the root .env.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import requests
from dotenv import dotenv_values, load_dotenv, set_key

ROOT = Path(__file__).resolve().parent.parent
ROOT_ENV = ROOT / ".env"
load_dotenv(ROOT_ENV)

V = os.getenv("FB_GRAPH_VERSION", "v23.0")
G = f"https://graph.facebook.com/{V}"


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Save a long-lived Facebook Page token")
    p.add_argument(
        "--site",
        help="site folder name under sites/ (writes sites/<name>/.env)",
    )
    return p.parse_args()


def main() -> None:
    args = _parse_args()

    load_dotenv(ROOT_ENV)
    env_path = ROOT_ENV
    if args.site:
        env_path = ROOT / "sites" / args.site / ".env"
        if not env_path.exists():
            sys.exit(f"Site .env not found: {env_path} (run ./fb new-site {args.site})")
        load_dotenv(env_path, override=True)

    app_id = os.getenv("FB_APP_ID")
    app_secret = os.getenv("FB_APP_SECRET")
    if not (app_id and app_secret):
        sys.exit("Fill FB_APP_ID and FB_APP_SECRET in the root .env first.")

    short = (os.getenv("FB_SHORT_TOKEN") or "").strip()
    if not short:
        short = input("Paste short-lived USER token from Graph API Explorer: ").strip()
    if not short:
        sys.exit("No token pasted.")

    r = requests.get(
        f"{G}/oauth/access_token",
        params={
            "grant_type": "fb_exchange_token",
            "client_id": app_id,
            "client_secret": app_secret,
            "fb_exchange_token": short,
        },
        timeout=30,
    )
    r.raise_for_status()
    long_user = r.json()["access_token"]

    r = requests.get(f"{G}/me/accounts", params={"access_token": long_user}, timeout=30)
    r.raise_for_status()
    pages = r.json().get("data", [])
    if not pages:
        sys.exit("No Pages returned. Check permissions and that you selected the Page.")

    for i, p in enumerate(pages):
        print(f"[{i}] {p['name']}  (id={p['id']})")

    wanted_id = (dotenv_values(env_path).get("FB_PAGE_ID") or "").strip()
    page = None
    if wanted_id:
        page = next((p for p in pages if str(p["id"]) == wanted_id), None)
    if page is None:
        env_idx = os.getenv("FB_PAGE_INDEX")
        if env_idx is not None and env_idx != "":
            idx = int(env_idx)
        elif len(pages) == 1:
            idx = 0
        else:
            idx = int(input("Choose Page number: "))
        page = pages[idx]

    set_key(str(env_path), "FB_PAGE_ID", page["id"])
    set_key(str(env_path), "FB_PAGE_TOKEN", page["access_token"])
    where = f"sites/{args.site}/.env" if args.site else ".env"
    suffix = f" --site {args.site}" if args.site else ""
    print(f"Saved token for Page: {page['name']} -> {where}")
    print(f"Now run: python main.py check-token{suffix}")


if __name__ == "__main__":
    main()
