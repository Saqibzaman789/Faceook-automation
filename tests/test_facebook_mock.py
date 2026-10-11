import time

import pytest
import requests
from PIL import Image

from src.config import Config, FacebookConfig, ImageConfig, LLMConfig
from src.facebook import FacebookClient, FacebookError


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.text = text

    @property
    def ok(self):
        return self.status_code < 400

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, **kw):
        self.calls.append(("post", url, kw))
        return self._next()

    def get(self, url, **kw):
        self.calls.append(("get", url, kw))
        return self._next()

    def _next(self):
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def make_cfg() -> Config:
    return Config(
        facebook=FacebookConfig(
            app_id="app", app_secret="secret", page_id="PAGE1", page_token="TOKEN1"
        ),
        llm=LLMConfig(),
        image=ImageConfig(),
    )


@pytest.fixture()
def image_file(tmp_path):
    p = tmp_path / "post.jpg"
    Image.new("RGB", (100, 100), (200, 100, 50)).save(p, "JPEG")
    return p


def test_publish_photo_success(image_file, monkeypatch):
    monkeypatch.setattr("src.facebook.time.sleep", lambda *_: None)
    session = FakeSession([FakeResponse(200, {"id": "P1", "post_id": "PAGE1_9"})])
    client = FacebookClient(make_cfg(), session=session)

    result = client.publish_photo(image_file, "hello world")

    assert result["post_id"] == "PAGE1_9"
    method, url, kw = session.calls[0]
    assert method == "post"
    assert url.endswith("/PAGE1/photos")
    assert kw["data"]["message"] == "hello world"
    assert kw["data"]["access_token"] == "TOKEN1"
    assert "source" in kw["files"]
    assert "published" not in kw["data"]


def test_unpublished_test_sets_published_false(image_file, monkeypatch):
    monkeypatch.setattr("src.facebook.time.sleep", lambda *_: None)
    session = FakeSession([FakeResponse(200, {"id": "P1"})])
    client = FacebookClient(make_cfg(), session=session)
    client.publish_photo(image_file, "hello", unpublished_test=True)
    assert session.calls[0][2]["data"]["published"] == "false"


def test_scheduling_too_soon_raises(image_file):
    client = FacebookClient(make_cfg(), session=FakeSession([]))
    with pytest.raises(ValueError):
        client.publish_photo(image_file, "x", schedule_ts=int(time.time()) + 60)


def test_scheduling_valid_sets_fields(image_file, monkeypatch):
    monkeypatch.setattr("src.facebook.time.sleep", lambda *_: None)
    session = FakeSession([FakeResponse(200, {"id": "P1"})])
    client = FacebookClient(make_cfg(), session=session)
    ts = int(time.time()) + 3600
    client.publish_photo(image_file, "x", schedule_ts=ts)
    data = session.calls[0][2]["data"]
    assert data["published"] == "false"
    assert data["scheduled_publish_time"] == str(ts)


def test_rate_limit_error_is_retried(monkeypatch):
    monkeypatch.setattr("src.facebook.time.sleep", lambda *_: None)
    session = FakeSession(
        [
            FakeResponse(400, {"error": {"code": 4, "message": "rate limited"}}),
            FakeResponse(200, {"id": "P1"}),
        ]
    )
    client = FacebookClient(make_cfg(), session=session)
    result = client._post("https://graph.facebook.com/v23.0/PAGE1/photos", data={})
    assert result["id"] == "P1"
    assert len(session.calls) == 2


def test_token_error_is_not_retried(monkeypatch):
    monkeypatch.setattr("src.facebook.time.sleep", lambda *_: None)
    session = FakeSession(
        [FakeResponse(400, {"error": {"code": 190, "message": "expired"}})]
    )
    client = FacebookClient(make_cfg(), session=session)
    with pytest.raises(FacebookError) as ei:
        client._post("https://graph.facebook.com/v23.0/PAGE1/photos", data={})
    assert ei.value.is_token_error is True
    assert len(session.calls) == 1


def test_timeout_is_not_retried_and_flagged_non_retryable(monkeypatch):
    monkeypatch.setattr("src.facebook.time.sleep", lambda *_: None)
    session = FakeSession([requests.Timeout("slow")])
    client = FacebookClient(make_cfg(), session=session)
    with pytest.raises(FacebookError) as ei:
        client._post("https://graph.facebook.com/v23.0/PAGE1/photos", data={})
    assert ei.value.retryable is False
    assert ei.value.is_token_error is False
    assert len(session.calls) == 1


def test_check_token_returns_data(monkeypatch):
    session = FakeSession(
        [
            FakeResponse(
                200,
                {
                    "data": {
                        "is_valid": True,
                        "scopes": ["pages_manage_posts"],
                        "type": "PAGE",
                    }
                },
            )
        ]
    )
    client = FacebookClient(make_cfg(), session=session)
    data = client.check_token()
    assert data["is_valid"] is True
    assert data["scopes"] == ["pages_manage_posts"]


def test_add_first_comment_url(monkeypatch):
    monkeypatch.setattr("src.facebook.time.sleep", lambda *_: None)
    session = FakeSession([FakeResponse(200, {"id": "C1"})])
    client = FacebookClient(make_cfg(), session=session)
    client.add_first_comment("PAGE1_9", "#a #b")
    method, url, kw = session.calls[0]
    assert url.endswith("/PAGE1_9/comments")
    assert kw["data"]["message"] == "#a #b"


def test_missing_image_raises_file_not_found(tmp_path):
    client = FacebookClient(make_cfg(), session=FakeSession([]))
    with pytest.raises(FileNotFoundError):
        client.publish_photo(tmp_path / "nope.jpg", "x")
