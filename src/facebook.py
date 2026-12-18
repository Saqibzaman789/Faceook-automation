"""Official Meta Graph API client (Page posting only).

Design notes:
- No scraping, no password login, no browser automation.
- Every call has a timeout and bounded retry with backoff.
- A photo-upload timeout is treated as *possibly succeeded* -> we stop and tell
  the user to check the Page instead of blindly re-posting.
- Tokens are never logged.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .config import Config, load
from .logger import get_logger

log = get_logger("fb")

# Error codes grouped by how we should react.
RATE_LIMIT_CODES = {4, 17, 32, 613}  # retry with backoff
TOKEN_CODES = {190}                  # invalid/expired token -> stop, tell user
BLOCK_CODES = {368}                  # temporarily blocked for policy -> stop

SCHEDULE_MIN_SECONDS = 10 * 60
SCHEDULE_MAX_SECONDS = 75 * 86400


class FacebookError(Exception):
    def __init__(self, msg: str, code: int | None = None, retryable: bool = False):
        super().__init__(msg)
        self.code = code
        self.retryable = retryable

    @property
    def is_token_error(self) -> bool:
        return self.code in TOKEN_CODES

    @property
    def is_blocked(self) -> bool:
        return self.code in BLOCK_CODES


class FacebookClient:
    def __init__(
        self,
        cfg: Config | None = None,
        session: requests.Session | None = None,
        timeout: int = 120,
    ):
        self.cfg = cfg or load(require_token=True)
        self.fb = self.cfg.facebook
        if session is not None:
            self.session = session
        else:
            self.session = requests.Session()
            # connection-level retries for idempotent calls only (never POST,
            # which could duplicate a photo upload).
            retry = Retry(
                total=5,
                connect=5,
                read=5,
                backoff_factor=0.8,
                status_forcelist=(500, 502, 503, 504),
                allowed_methods=frozenset({"GET", "DELETE"}),
                raise_on_status=False,
            )
            adapter = HTTPAdapter(max_retries=retry)
            self.session.mount("https://", adapter)
            self.session.mount("http://", adapter)
        self.timeout = timeout

    # -- low level -------------------------------------------------------
    @property
    def graph(self) -> str:
        return self.fb.graph_base

    def _raise_for_fb(self, resp: requests.Response) -> dict:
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

    def _post(self, url: str, **kw: Any) -> dict:
        delay = 5
        for attempt in range(1, 4):
            try:
                resp = self.session.post(url, timeout=self.timeout, **kw)
                return self._raise_for_fb(resp)
            except FacebookError as e:
                if not e.retryable or attempt == 3:
                    raise
                log.warning("Retryable FB error (attempt %s/3): %s", attempt, e)
            except requests.Timeout as e:
                # A timeout may mean the post actually succeeded. Do NOT blindly
                # retry photo uploads; check recent page posts first.
                raise FacebookError(
                    "Timeout while posting. Check the Page before retrying.",
                    retryable=False,
                ) from e
            except requests.exceptions.ConnectionError as e:
                raise FacebookError(
                    "Connection dropped while posting. Check the Page before retrying.",
                    retryable=False,
                ) from e
            time.sleep(delay)
            delay *= 3
        raise FacebookError("Unreachable retry state")  # pragma: no cover

    def _get(self, url: str, **kw: Any) -> dict:
        delay = 4
        for attempt in range(1, 6):
            try:
                resp = self.session.get(url, timeout=self.timeout, **kw)
                return self._raise_for_fb(resp)
            except FacebookError as e:
                if not e.retryable or attempt == 5:
                    raise
                log.warning("Retryable FB error (attempt %s/5): %s", attempt, e)
            except requests.Timeout as e:
                raise FacebookError("Timeout calling Graph API.", retryable=True) from e
            except requests.exceptions.ConnectionError as e:
                log.warning("Connection error (attempt %s/5): %s", attempt, e)
                if attempt == 5:
                    raise FacebookError("Could not reach Facebook (network unstable).", retryable=True) from e
            time.sleep(delay)
            delay = min(delay * 2, 20)
        raise FacebookError("Unreachable retry state")  # pragma: no cover

    def _delete(self, url: str, **kw: Any) -> dict:
        delay = 4
        for attempt in range(1, 6):
            try:
                resp = self.session.delete(url, timeout=self.timeout, **kw)
                return self._raise_for_fb(resp)
            except FacebookError as e:
                if not e.retryable or attempt == 5:
                    raise
                log.warning("Retryable FB error (attempt %s/5): %s", attempt, e)
            except requests.Timeout as e:
                raise FacebookError("Timeout deleting on Graph API.", retryable=True) from e
            except requests.exceptions.ConnectionError as e:
                log.warning("Connection error (attempt %s/5): %s", attempt, e)
                if attempt == 5:
                    raise FacebookError("Could not reach Facebook (network unstable).", retryable=True) from e
            time.sleep(delay)
            delay = min(delay * 2, 20)
        raise FacebookError("Unreachable retry state")  # pragma: no cover

    # -- public API ------------------------------------------------------
    def publish_photo(
        self,
        image_path: Path | str,
        message: str,
        schedule_ts: int | None = None,
        unpublished_test: bool = False,
    ) -> dict:
        image_path = Path(image_path)
        if not image_path.exists():
            raise FileNotFoundError(f"Image not found: {image_path}")

        data: dict[str, str] = {
            "message": message,
            "access_token": self.fb.page_token or "",
        }
        if schedule_ts is not None:
            now = int(time.time())
            if not (now + SCHEDULE_MIN_SECONDS <= schedule_ts <= now + SCHEDULE_MAX_SECONDS):
                raise ValueError(
                    "scheduled_publish_time must be 10 min to 75 days in the future"
                )
            data.update(
                {"published": "false", "scheduled_publish_time": str(schedule_ts)}
            )
        elif unpublished_test:
            data["published"] = "false"

        with open(image_path, "rb") as fh:
            files = {"source": (image_path.name, fh, "image/jpeg")}
            # response contains "id" (photo id) and optionally "post_id"
            return self._post(
                f"{self.graph}/{self.fb.page_id}/photos", data=data, files=files
            )

    def publish_reel(
        self,
        video_path: Path | str,
        description: str | None = None,
        title: str | None = None,
        schedule_ts: int | None = None,
        is_ai_generated: bool = True,
    ) -> dict:
        """Publish (or schedule) a 9:16 MP4 as a Page Reel.

        Three phases: initialise on graph.facebook.com, transfer the bytes to
        rupload.facebook.com with an OAuth header, then finish/publish on Graph.
        See https://developers.facebook.com/docs/video-api/guides/reels-publishing
        """
        video_path = Path(video_path)
        if not video_path.is_file():
            raise FileNotFoundError(f"Reel video not found: {video_path}")
        token = self.fb.page_token or ""

        start = self._post(
            f"{self.graph}/{self.fb.page_id}/video_reels",
            data={"upload_phase": "start", "access_token": token},
        )
        video_id = start.get("video_id")
        if not video_id:
            raise FacebookError("Reel upload start did not return a video_id")

        upload_url = start.get("upload_url") or (
            f"https://rupload.facebook.com/video-upload/{self.fb.graph_version}/{video_id}"
        )
        if "/video-upload/v" not in upload_url:
            upload_url = upload_url.replace(
                "/video-upload/", f"/video-upload/{self.fb.graph_version}/"
            )

        file_size = video_path.stat().st_size
        headers = {
            "Authorization": f"OAuth {token}",
            "offset": "0",
            "file_size": str(file_size),
            "Content-Type": "application/octet-stream",
        }
        with open(video_path, "rb") as fh:
            resp = self.session.post(upload_url, headers=headers, data=fh, timeout=self.timeout)
        if not resp.ok:
            raise FacebookError(f"Reel transfer failed: HTTP {resp.status_code} {resp.text[:200]}")
        try:
            transfer = resp.json()
        except ValueError:
            transfer = {}
        if transfer and transfer.get("success") is False:
            raise FacebookError(f"Reel transfer rejected: {str(transfer)[:200]}")

        data: dict[str, str] = {
            "upload_phase": "finish",
            "video_id": str(video_id),
            "video_state": "SCHEDULED" if schedule_ts else "PUBLISHED",
            "access_token": token,
            "is_ai_generated": "true" if is_ai_generated else "false",
        }
        if description:
            data["description"] = description
        if title:
            data["title"] = title
        if schedule_ts:
            now = int(time.time())
            if not (now + SCHEDULE_MIN_SECONDS <= schedule_ts <= now + 29 * 86400):
                raise ValueError("Reel schedule time must be 10 minutes to 29 days ahead")
            data["scheduled_publish_time"] = str(schedule_ts)

        result = self._post(f"{self.graph}/{self.fb.page_id}/video_reels", data=data)
        return {
            "video_id": str(video_id),
            "post_id": str(video_id),
            "success": bool(result.get("success", True)),
        }

    def add_first_comment(self, post_id: str, text: str) -> dict:
        return self._post(
            f"{self.graph}/{post_id}/comments",
            data={"message": text, "access_token": self.fb.page_token or ""},
        )

    def delete_post(self, post_id: str) -> dict:
        """Delete a (scheduled or published) post by its Graph id."""
        return self._delete(
            f"{self.graph}/{post_id}",
            params={"access_token": self.fb.page_token or ""},
        )

    def scheduled_posts(self, limit: int = 100) -> list[dict]:
        """Currently scheduled (not yet published) posts on the Page."""
        return self._get(
            f"{self.graph}/{self.fb.page_id}/scheduled_posts",
            params={
                "fields": "id,message,scheduled_publish_time,created_time",
                "limit": limit,
                "access_token": self.fb.page_token or "",
            },
        ).get("data", [])

    def check_token(self) -> dict:
        """Return debug_token data: is_valid, scopes, expires_at, type."""
        r = self.session.get(
            f"{self.graph}/debug_token",
            params={"input_token": self.fb.page_token or "", "access_token": self.fb.app_token},
            timeout=30,
        )
        return self._raise_for_fb(r).get("data", {})

    def recent_page_posts(self, limit: int = 5) -> list[dict]:
        """Used to verify after a timeout whether a post actually landed."""
        return self._get(
            f"{self.graph}/{self.fb.page_id}/posts",
            params={"limit": limit, "access_token": self.fb.page_token or ""},
        ).get("data", [])
