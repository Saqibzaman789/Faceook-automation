"""Exchange a short-lived user token for a long-lived Page token and save to .env.

Usage:
    1. developers.facebook.com/tools/explorer -> your app -> Get User Access Token
       with pages_show_list, pages_read_engagement, pages_manage_posts
    2. python scripts/setup_token.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv, set_key

ROOT = Path(__file__).resolve().parent.parent
ENV = ROOT / ".env"
load_dotenv(ENV)

V = os.getenv("FB_GRAPH_VERSION", "v23.0")
G = f"https://graph.facebook.com/{V}"
APP_ID = os.getenv("FB_APP_ID")
APP_SECRET = os.getenv("FB_APP_SECRET")


def main() -> None:
    if not (APP_ID and APP_SECRET):
        sys.exit("Fill FB_APP_ID and FB_APP_SECRET in .env first.")
    short = (os.getenv("FB_SHORT_TOKEN") or "").strip()
    if not short:
        short = input("Paste short-lived USER token from Graph API Explorer: ").strip()
    if not short:
        sys.exit("No token pasted.")

    r = requests.get(
        f"{G}/oauth/access_token",
        params={
            "grant_type": "fb_exchange_token",
            "client_id": APP_ID,
            "client_secret": APP_SECRET,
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

    wanted_id = os.getenv("FB_PAGE_ID")
    page = None
    if wanted_id:
        page = next((p for p in pages if str(p["id"]) == str(wanted_id)), None)
    if page is None:
        env_idx = os.getenv("FB_PAGE_INDEX")
        if env_idx is not None and env_idx != "":
            idx = int(env_idx)
        elif len(pages) == 1:
            idx = 0
        else:
            idx = int(input("Choose Page number: "))
        page = pages[idx]

    set_key(str(ENV), "FB_PAGE_ID", page["id"])
    set_key(str(ENV), "FB_PAGE_TOKEN", page["access_token"])
    print(f"Saved token for Page: {page['name']}. Now run: python main.py check-token")


if __name__ == "__main__":
    main()
