from __future__ import annotations

from pathlib import Path

import pytest

from newsdesk import config as config_mod
from newsdesk.storage import Store, iso, utcnow

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def cfg():
    """The shipped config.yaml, with an empty environment (no secrets at all), plus the
    fictional officials the tests and sample feeds use."""
    from newsdesk.samples import SAMPLE_ENTITIES

    c = config_mod.load(ROOT / "config.yaml", env_file=None, environ={})
    c.data["entities"] = list(c.data["entities"]) + SAMPLE_ENTITIES
    config_mod.apply_runtime(c)
    return c


@pytest.fixture
def store(tmp_path):
    s = Store(f"sqlite:///{tmp_path / 'test.db'}")
    s.init()
    return s


def make_item(**kw) -> dict:
    """A processed item as the validators see it."""
    base = {
        "id": "it000000000000000001",
        "source": "Test wire",
        "source_type": "rss",
        "url": "https://wire.example.com/a",
        "norm_url": "https://wire.example.com/a",
        "title": "",
        "summary": "",
        "headline": "",
        "body": "",
        "published_at": iso(utcnow()),
        "klass": "breaking",
        "placement": "story",
        "category": "Breaking",
        "tags": ["USD"],
        "market_impact": True,
        "event_key": None,
        "is_update": 0,
        "meta": {},
    }
    base.update(kw)
    if not base["headline"]:
        base["headline"] = base["title"]
    return base


def insert(store: Store, state: str = "NEW", **kw) -> dict:
    it = make_item(**kw)
    it["id"] = kw.get("id") or store.new_id()
    it.setdefault("fetched_at", iso(utcnow()))
    store.insert_item({k: v for k, v in it.items() if k != "state"})
    if state != "NEW":
        store.conn.execute("UPDATE items SET state = ? WHERE id = ?", (state, it["id"]))
    return store.get_item(it["id"])
