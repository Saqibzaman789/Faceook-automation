"""Pipeline tests with the LLM + image providers mocked out."""
import json

import pytest
from PIL import Image

import main as main_mod
from src import db
from src.config import Config, FacebookConfig, ImageConfig, LLMConfig
from src.content import PostContent

CONTENT = PostContent(
    topic="Patience pays off",
    pillar="life lessons",
    image_prompt=" ".join(["warm"] * 45) + " no text, no watermark, no logo",
    title="Sabr ka phal meetha hota hai",
    hook="Har mushkil ke baad asaani hai.",
    caption=" ".join(["body"] * 70),
    hashtags=["#Sabr", "#motivation", "#life"],
    cta="Share with someone who needs this.",
    alt_text="A calm sunrise over mountains",
)


@pytest.fixture()
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "posts.db")
    db.init_db()
    return tmp_path / "posts.db"


@pytest.fixture()
def cfg(tmp_path):
    return Config(
        facebook=FacebookConfig(page_id="PAGE1", page_token="TOKEN1"),
        llm=LLMConfig(),
        image=ImageConfig(provider="manual"),
        niche="test",
        hashtags_count=3,
        content_pillars=["life lessons"],
        require_approval=False,
        root=tmp_path,
        database_path=tmp_path / "posts.db",
        site_name="test",
    )


@pytest.fixture()
def fake_providers(monkeypatch):
    monkeypatch.setattr(main_mod, "generate_content", lambda cfg, day_index=0, **k: CONTENT)


def test_run_dry_run_creates_draft_and_posts_nothing(
    isolated_db, cfg, fake_providers, monkeypatch
):
    monkeypatch.setattr(main_mod, "load", lambda **k: cfg)
    published = []
    monkeypatch.setattr(main_mod, "publish_row", lambda *a, **k: published.append(1))

    rc = main_mod.main(["run", "--dry-run"])

    assert rc == main_mod.EXIT_OK
    assert published == []
    rows = db.list_posts()
    assert len(rows) == 1
    assert rows[0]["status"] == "draft"
    assert rows[0]["topic"] == "Patience pays off"


def test_run_publishes_when_not_dry_run(isolated_db, cfg, fake_providers, monkeypatch):
    monkeypatch.setattr(main_mod, "load", lambda **k: cfg)
    monkeypatch.setattr(main_mod, "approve", lambda *a, **k: True)
    calls = {}

    def fake_publish(cfg, row, test_unpublished=False, schedule_ts=None):
        calls["row"] = row
        db.update_post(row["id"], status="published", fb_post_id="FB1")
        return {"post_id": "FB1", "status": "published"}

    monkeypatch.setattr(main_mod, "publish_row", fake_publish)

    rc = main_mod.main(["run", "--yes"])

    assert rc == main_mod.EXIT_OK
    assert calls["row"]["caption"]
    assert db.list_posts()[0]["status"] == "published"


def test_generate_command_saves_json(isolated_db, cfg, fake_providers, monkeypatch, capsys):
    monkeypatch.setattr(main_mod, "load", lambda **k: cfg)
    rc = main_mod.main(["generate"])
    assert rc == main_mod.EXIT_OK
    out = capsys.readouterr().out
    data = json.loads(out)
    assert data["topic"] == "Patience pays off"
    assert data["image_path"].endswith("post.jpg")
