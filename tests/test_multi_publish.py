from __future__ import annotations

import json

import pytest
import yaml

from newsdesk import config as config_mod
from newsdesk.cli import preflight
from newsdesk.publishing import publisher
from newsdesk.publishing.base import Publisher, PublishResult
from newsdesk.publishing.console import ConsolePublisher
from newsdesk.publishing.multi import MultiPublisher
from newsdesk.storage import utcnow

from .conftest import ROOT, insert

CPI_KEY = f"cpi:US:{utcnow():%Y-%m-%d}"


class Flaky(Publisher):
    """A target that fails the first `fail` create calls, then works; remembers what it holds."""

    name = "flaky"
    supports_featured = True

    def __init__(self, cfg, fail=0, refuse=False):
        super().__init__(cfg)
        self.fail, self.refuse, self.posts, self.updates, self.featured = fail, refuse, {}, {}, set()

    def find_existing(self, item):
        return PublishResult.ok(self.posts[item["id"]]) if item["id"] in self.posts else None

    def create_story(self, item):
        if self.refuse:
            return PublishResult.held("422 invalid category")
        if self.fail:
            self.fail -= 1
            return PublishResult.failed("503", outage=True)
        self.posts[item["id"]] = f"p{len(self.posts) + 1}"
        return PublishResult.ok(self.posts[item["id"]], "https://flaky/" + self.posts[item["id"]])

    def add_update(self, story, item):
        self.updates.setdefault(story["ref"], set()).add(item["id"])
        return PublishResult.ok(f"{story['ref']}#u")

    def set_featured(self, story, slot):
        self.featured.add(story["ref"])
        return True


def test_publishes_everywhere_with_a_ref_per_target(cfg, store, tmp_path):
    a, b = Flaky(cfg), ConsolePublisher(cfg, path=tmp_path / "c.jsonl", echo=False)
    multi = MultiPublisher(cfg, {"site": a, "console": b})
    it = insert(store, "APPROVED", title="Spain budget", headline="Spain Unveils Budget")
    publisher.run(cfg, store, multi)
    story = store.q("SELECT * FROM stories")[0]
    refs = json.loads(story["ref"])
    assert set(refs) == {"site", "console"} and it["id"] in a.posts
    assert len(store.ledger()) == 1


def test_partial_outage_retries_without_double_posting(cfg, store, tmp_path):
    good, flaky = Flaky(cfg), Flaky(cfg, fail=1)
    multi = MultiPublisher(cfg, {"good": good, "flaky": flaky})
    it = insert(store, "APPROVED", title="Spain budget", headline="Spain Unveils Budget")
    publisher.run(cfg, store, multi)
    assert store.get_item(it["id"])["state"] == "APPROVED"  # waiting to retry
    store.conn.execute("UPDATE items SET meta = '{}' WHERE id = ?", (it["id"],))  # skip the backoff
    publisher.run(cfg, store, multi)
    assert store.get_item(it["id"])["state"] == "PUBLISHED"
    assert len(good.posts) == 1 and len(flaky.posts) == 1  # nothing posted twice
    assert len(store.ledger()) == 1


def test_refusal_on_one_target_holds_with_target_named(cfg, store):
    multi = MultiPublisher(cfg, {"good": Flaky(cfg), "wp": Flaky(cfg, refuse=True)})
    it = insert(store, "APPROVED", title="Spain budget", headline="Spain Unveils Budget")
    publisher.run(cfg, store, multi)
    got = store.get_item(it["id"])
    assert got["state"] == "HELD" and got["reason"].startswith("wp:") and store.ledger() == []


def test_updates_and_featuring_reach_every_target(cfg, store):
    a, b = Flaky(cfg), Flaky(cfg)
    multi = MultiPublisher(cfg, {"a": a, "b": b})
    parent = insert(
        store,
        "APPROVED",
        title="US CPI",
        headline="US CPI Rises to 3.4%",
        body="US consumer prices rose 3.4%.",
        event_key=CPI_KEY,
    )
    publisher.run(cfg, store, multi)
    upd = insert(
        store,
        "APPROVED",
        title="US core CPI",
        headline="US Core CPI Rises to 3.1%",
        body="US core consumer prices rose 3.1%.",
        event_key=CPI_KEY,
        is_update=1,
        canonical_id=parent["id"],
    )
    publisher.run(cfg, store, multi)
    assert store.get_item(upd["id"])["state"] == "PUBLISHED"
    assert any(upd["id"] in s for s in a.updates.values()) and any(upd["id"] in s for s in b.updates.values())
    story = store.q("SELECT * FROM stories")[0]
    assert multi.set_featured(story, "super") and a.featured and b.featured


def test_console_update_is_idempotent(cfg, tmp_path):
    c = ConsolePublisher(cfg, path=tmp_path / "c.jsonl", echo=False)
    item = {"id": "u1", "headline": "H", "body": "", "tags": ["USD"]}
    c.add_update({"ref": "s"}, item)
    c.add_update({"ref": "s"}, item)
    assert len((tmp_path / "c.jsonl").read_text().splitlines()) == 1


def _cfg(tmp_path, **pub):
    d = yaml.safe_load((ROOT / "config.yaml").read_text())
    d["publishing"].update(pub)
    p = tmp_path / "config.yaml"
    p.write_text(yaml.safe_dump(d))
    return p


@pytest.mark.parametrize(
    "targets,msg",
    [([], "at least one"), (["ftp"], "unknown"), (["console", "console"], "twice"), (["multi"], "unknown")],
)
def test_multi_config_validated(tmp_path, targets, msg):
    with pytest.raises(config_mod.ConfigError, match=msg):
        config_mod.load(_cfg(tmp_path, adapter="multi", targets=targets), env_file=None, environ={})


def test_live_preflight_checks_every_target(tmp_path):
    cfg = config_mod.load(
        _cfg(tmp_path, adapter="multi", targets=["wordpress", "webhook"]),
        env_file=None,
        environ={"NEWSDESK_MODE": "live", "ANTHROPIC_API_KEY": "x"},
    )
    problems = " ".join(preflight(cfg))
    assert "wordpress.base_url" in problems and "WP_APP_PASSWORD" in problems
    assert "create_url" in problems and "WEBHOOK_TOKEN" in problems


def test_dry_run_never_reaches_real_targets(tmp_path):
    from newsdesk.publishing.base import get_adapter

    cfg = config_mod.load(_cfg(tmp_path, adapter="multi", targets=["wordpress", "webhook"]), env_file=None, environ={})
    assert get_adapter(cfg).name == "console"
