"""Tests for the desktop connection and settings helpers."""
from __future__ import annotations

import os
import pytest
import yaml
from dotenv import dotenv_values

from desktop import analytics, app as desktop_app, bridge, credentials, pages, yaml_config
from src import config as core_config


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

    def get(self, url, **kw):
        self.calls.append((url, kw))
        return self.responses.pop(0)


def test_save_and_load_credentials(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    credentials.save_credentials("APP1", "SECRET1", "TOKEN_LONG_1234", "PAGE9", env_path=env)
    values = dotenv_values(env)
    assert values["FB_APP_ID"] == "APP1"
    assert values["FB_APP_SECRET"] == "SECRET1"
    assert values["FB_PAGE_TOKEN"] == "TOKEN_LONG_1234"
    assert values["FB_PAGE_ID"] == "PAGE9"
    monkeypatch.delenv("FB_APP_ID", raising=False)
    loaded = credentials.load_credentials(env)
    assert loaded["FB_APP_ID"] == "APP1"
    assert loaded["FB_PAGE_TOKEN"] == "TOKEN_LONG_1234"


def test_save_env_values_keeps_existing_keys(tmp_path):
    env = tmp_path / ".env"
    credentials.save_credentials("APP1", "SECRET1", "TOKEN1", env_path=env)
    bridge.save_env_values({"LLM_PROVIDER": "openai", "REQUIRE_APPROVAL": "false"}, env)
    values = dotenv_values(env)
    assert values["FB_APP_ID"] == "APP1"
    assert values["LLM_PROVIDER"] == "openai"
    assert values["REQUIRE_APPROVAL"] == "false"


def test_verify_connection_page_token(tmp_path):
    session = FakeSession([
        FakeResponse(payload={
            "data": {
                "is_valid": True,
                "type": "page",
                "app_id": "APP1",
                "user_id": "PAGE9",
                "scopes": ["pages_show_list", "pages_read_engagement", "pages_manage_posts"],
                "expires_at": 0,
            }
        }),
        FakeResponse(status_code=400, payload={"error": {"code": 190, "message": "No user access token"}}),
        FakeResponse(payload={"id": "PAGE9", "name": "My Awesome Page"}),
    ])
    result = credentials.verify_connection(
        "APP1", "SECRET1", "PAGE_TOKEN_XYZ", "PAGE9", "v23.0", session=session
    )
    assert result["ok"] is True
    assert result["page_id"] == "PAGE9"
    assert result["page_name"] == "My Awesome Page"
    assert result["token_type"] == "page"
    assert "TOKEN_XYZ" not in result["message"]


def test_verify_connection_missing_scopes():
    session = FakeSession([FakeResponse(payload={
        "data": {"is_valid": True, "scopes": ["pages_show_list"]}
    })])
    result = credentials.verify_connection("APP1", "SECRET1", "TOKEN", session=session)
    assert result["ok"] is False
    assert "pages_manage_posts" in result["message"]


def test_verify_connection_invalid_token():
    session = FakeSession([FakeResponse(payload={"data": {"is_valid": False, "scopes": []}})])
    result = credentials.verify_connection("APP1", "SECRET1", "TOKEN", session=session)
    assert result["ok"] is False
    assert "invalid" in result["message"].lower()


def test_patch_yaml_preserves_comments_and_nested_keys(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(
        "# top comment\n"
        "reels:\n"
        "  enabled: true\n"
        "  voice:\n"
        '    provider: "gemini"  # keep this note\n'
        '    style: "Calm female"\n'
        "posting:\n"
        '  post_times: ["08:00", "14:00"]\n',
        encoding="utf-8",
    )
    missing = bridge.patch_yaml(path, {
        "reels.enabled": False,
        "reels.voice.style": "Warm narrator",
        "posting.post_times": ["09:00", "18:00"],
    })
    assert missing == []
    text = path.read_text(encoding="utf-8")
    assert "# top comment" in text
    assert "# keep this note" in text
    assert "enabled: false" in text
    assert 'style: "Warm narrator"' in text
    assert yaml.safe_load(text)["posting"]["post_times"] == ["09:00", "18:00"]
    assert yaml.safe_load(text)["reels"]["voice"]["provider"] == "gemini"


def test_patch_yaml_reports_missing_key(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("posting:\n  timezone: Asia/Karachi\n", encoding="utf-8")
    assert bridge.patch_yaml(path, {"reels.voice.style": "x"}) == ["reels.voice.style"]


def test_patch_yaml_block_list_and_deep_key(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(
        "content:\n"
        "  pillars:\n"
        '    - "Old One"\n'
        "weekly_plan:\n"
        "  monday:\n"
        '    topic: "Synonyms Quiz"\n'
        '    format: "multiple_choice"\n',
        encoding="utf-8",
    )
    missing = bridge.patch_yaml(path, {
        "content.pillars": ["Grammar", "Vocabulary"],
        "weekly_plan.monday.topic": "Daily Vocabulary",
    })
    assert missing == []
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert data["content"]["pillars"] == ["Grammar", "Vocabulary"]
    assert data["weekly_plan"]["monday"]["topic"] == "Daily Vocabulary"
    assert data["weekly_plan"]["monday"]["format"] == "multiple_choice"


def test_save_yaml_text_validates_and_backs_up(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("brand:\n  name: Old\n", encoding="utf-8")
    ok, _ = yaml_config.save_yaml_text(path, "brand: [unclosed\n")
    assert ok is False
    assert path.read_text(encoding="utf-8").startswith("brand:")

    ok, msg = yaml_config.save_yaml_text(path, "brand:\n  name: New Page\n")
    assert ok is True
    assert yaml.safe_load(path.read_text(encoding="utf-8"))["brand"]["name"] == "New Page"
    assert list(tmp_path.glob("config.yaml.bak-*"))


def test_structured_updates_builds_yaml_and_env():
    yaml_updates, env_updates = yaml_config.structured_updates(
        "My Page", "https://facebook.com/mypage", "Tagline", "English Quizzes",
        "Vocabulary, Grammar", "Students, Beginners", "English",
        "09:00, 18:00", "Asia/Karachi", "2", "scheduled",
        {"monday": ("Daily Vocabulary", "vocabulary_quiz")},
        True, "reel_only", "Calm female", True,
    )
    assert yaml_updates["brand.name"] == "My Page"
    assert yaml_updates["content.pillars"] == ["Vocabulary", "Grammar"]
    assert yaml_updates["weekly_plan.monday.topic"] == "Daily Vocabulary"
    assert yaml_updates["posting.max_posts_per_day"] == 2
    assert env_updates["REQUIRE_APPROVAL"] == "false"
    assert env_updates["REELS_ENABLED"] == "true"


def test_gui_builds_all_pages(tmp_path, monkeypatch):
    tkinter = pytest.importorskip("tkinter")
    monkeypatch.setattr(desktop_app, "UI_STATE_FILE", tmp_path / "ui_state.json")
    try:
        root = desktop_app.App()
    except tkinter.TclError:
        pytest.skip("No display available for Tk GUI")
    errors = []
    root.report_callback_exception = lambda exc, val, tb: errors.append(str(val))
    try:
        for key, _, _ in desktop_app.PAGES:
            root.select_page(key)
            root.update()
            assert root.page_frames[key].winfo_ismapped()
        assert len(desktop_app.PAGES) == 11
    finally:
        root.destroy()
    assert not errors


@pytest.fixture
def isolated_pages(tmp_path, monkeypatch):
    """Point per-Page profiles and core config loading at a temporary folder."""
    snapshot = dict(os.environ)
    default_yaml = core_config.CONFIG_PATH
    monkeypatch.setattr(pages, "ROOT", tmp_path)
    monkeypatch.setattr(pages, "SITES_DIR", tmp_path / "sites")
    monkeypatch.setattr(pages, "CONFIG_PATH", tmp_path / "config.yaml")
    monkeypatch.setattr(pages, "ENV_PATH", tmp_path / ".env")
    monkeypatch.setattr(pages, "bundle_default_config", lambda: default_yaml)
    for mod in (core_config,):
        monkeypatch.setattr(mod, "ROOT", tmp_path)
        monkeypatch.setattr(mod, "SITES_DIR", tmp_path / "sites")
        monkeypatch.setattr(mod, "CONFIG_PATH", tmp_path / "config.yaml")
        monkeypatch.setattr(mod, "ENV_PATH", tmp_path / ".env")
    (tmp_path / "config.yaml").write_text(default_yaml.read_text(encoding="utf-8"),
                                          encoding="utf-8")
    try:
        yield tmp_path
    finally:
        os.environ.clear()
        os.environ.update(snapshot)


def test_each_connected_page_has_its_own_yaml(isolated_pages):
    a = pages.upsert_page("English Learning", "111", "APP", "SECRET", "TOKEN_A")
    b = pages.upsert_page("Urdu Poetry", "222", "APP", "SECRET", "TOKEN_B")
    assert a["slug"] != b["slug"]

    ya, yb = isolated_pages / "sites" / a["slug"] / "config.yaml", isolated_pages / "sites" / b["slug"] / "config.yaml"
    assert ya.is_file() and yb.is_file()
    assert yaml.safe_load(ya.read_text(encoding="utf-8"))["brand"]["name"] == "English Learning"
    assert yaml.safe_load(yb.read_text(encoding="utf-8"))["brand"]["name"] == "Urdu Poetry"

    pages.set_active(a["slug"])
    assert pages.config_path() == ya
    assert "TOKEN_A" in pages.env_path().read_text(encoding="utf-8")

    # Editing one Page's YAML never touches the other Page's YAML.
    text = ya.read_text(encoding="utf-8").replace("English Learning", "My Custom Brand")
    assert yaml_config.save_yaml_text(ya, text)[0] is True
    assert yaml.safe_load(yb.read_text(encoding="utf-8"))["brand"]["name"] == "Urdu Poetry"

    # Reconnecting the same Page refreshes its token but keeps its edited YAML.
    pages.upsert_page("English Learning", "111", "APP", "SECRET", "TOKEN_A2")
    assert "My Custom Brand" in ya.read_text(encoding="utf-8")
    assert "TOKEN_A2" in pages.env_path(a["slug"]).read_text(encoding="utf-8")

    pages.set_active(b["slug"])
    assert pages.config_path() == yb
    assert yaml_config.summary()["page_name"] == "Urdu Poetry"
    pages.delete_page(b["slug"])
    assert not yb.parent.exists()
    assert len(pages.list_pages()) == 1


def test_connect_facebook_creates_page_profile(isolated_pages, monkeypatch):
    monkeypatch.setattr(bridge, "verify_connection",
                        lambda *a, **kw: {"ok": True, "page_id": "999",
                                          "page_name": "My Page", "debug": {}})
    res = bridge.connect_facebook("APP", "SECRET", "TOKEN", "999", save=True)
    assert res["ok"] is True
    slug = res["slug"]
    assert (isolated_pages / "sites" / slug / "config.yaml").is_file()
    assert pages.active_slug() == slug
    assert pages.config_path() == isolated_pages / "sites" / slug / "config.yaml"


def test_backup_includes_all_page_configs(isolated_pages):
    first = pages.upsert_page("Page One", "111", "APP", "SECRET", "TOKEN_1")
    pages.upsert_page("Page Two", "222", "APP", "SECRET", "TOKEN_2")
    archive = analytics.backup_data(isolated_pages)
    with __import__("zipfile").ZipFile(archive) as zf:
        names = set(zf.namelist())
    assert f"sites/{first['slug']}/config.yaml" in names
    assert f"sites/{first['slug']}/.env" in names
    assert any(n.endswith("/config.yaml") for n in names if n.startswith("sites/"))
    # Restore into a clean folder
    clean = isolated_pages / "clean"
    restored = analytics.restore_config(archive, clean)
    assert f"sites/{first['slug']}/config.yaml" in restored


def test_gui_page_switcher_and_no_idle_timers(isolated_pages, monkeypatch):
    tkinter = pytest.importorskip("tkinter")
    monkeypatch.setattr(desktop_app, "UI_STATE_FILE", isolated_pages / "data" / "ui.json")
    a = pages.upsert_page("Page A", "111", "APP", "SECRET", "TOKEN_A")
    pages.upsert_page("Page B", "222", "APP", "SECRET", "TOKEN_B")
    pages.set_active(None)
    try:
        app = desktop_app.App()
    except tkinter.TclError:
        pytest.skip("No display available for Tk GUI")
    errors = []
    app.report_callback_exception = lambda exc, val, tb: errors.append(str(val))
    try:
        app.update()
        assert not app.tk.call("after", "info"), "No idle timers should run while idle"
        assert len(app.pages_tree.get_children()) == 2
        app.switch_page(a["slug"])
        assert pages.config_path().parent.name == a["slug"]
        assert a["slug"] in app.yaml_file_label.cget("text")
        app.select_page("logs")
        assert app._log_timer is not None
        app.select_page("dashboard")
        assert app._log_timer is None
        assert app._autopilot_timer is None
        assert app.runner._after is None
    finally:
        app.destroy()
    assert not errors
