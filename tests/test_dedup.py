from __future__ import annotations

from datetime import timedelta

from newsdesk.approval.state import State
from newsdesk.processing.normalise import clean_title, normalise_url
from newsdesk.quality import dedup
from newsdesk.storage import utcnow

from .conftest import insert

_BASE = utcnow().replace(second=0, microsecond=0) - timedelta(hours=1)
T = (_BASE + timedelta(minutes=30)).isoformat()


def _at(minutes: int) -> str:
    """A publish time relative to now (minutes after a base one hour ago)."""
    return (_BASE + timedelta(minutes=minutes)).isoformat()


def test_url_normalisation_strips_tracking_and_variants():
    base = normalise_url("https://wire.example.com/a/b")
    for u in (
        "https://www.wire.example.com/a/b/",
        "https://m.wire.example.com/a/b?utm_source=x&fbclid=1",
        "http://wire.example.com/a/b#frag",
        "https://wire.example.com/a/b/amp",
    ):
        assert normalise_url(u) == base, u
    assert normalise_url("https://wire.example.com/a/b?id=2") != base


def test_clean_title_removes_wire_suffix():
    assert clean_title("Fed holds rates - Reuters") == "Fed holds rates"


def test_similarity():
    assert dedup.is_near_duplicate(
        "Fed holds rates steady at 4.5% as expected by markets", "Fed holds rates steady at 4.5%, as markets expected"
    )
    assert not dedup.is_near_duplicate(
        "Fed holds rates steady at 4.5% as expected", "ECB cuts rates to 2% in surprise move today"
    )


def _new(store, **kw):
    it = insert(store, "NORMALISED", published_at=kw.pop("published_at", T), **kw)
    return it


def test_same_url_cross_source_is_duplicate(cfg, store):
    a = _new(
        store,
        source="Wire A",
        title="US CPI rises 3.4% in November",
        url="https://x.example/cpi",
        norm_url="https://x.example/cpi",
    )
    b = _new(
        store,
        source="Wire B",
        title="Consumer prices up 3.4% in November",
        url="https://x.example/cpi?utm_source=b",
        norm_url="https://x.example/cpi",
    )
    dedup.run(cfg, store)
    states = {store.get_item(a["id"])["state"], store.get_item(b["id"])["state"]}
    assert states == {"NORMALISED", "DUPLICATE"}


def test_near_identical_title_cross_source_is_duplicate(cfg, store):
    a = _new(
        store,
        source="Wire A",
        title="Fed holds rates steady at 4.5% as expected by markets",
        norm_url="https://a.example/1",
        published_at=_at(0),
    )
    b = _new(
        store,
        source="Wire B",
        title="Fed holds rates steady at 4.5%, as expected by markets",
        norm_url="https://b.example/2",
        published_at=_at(2),
    )
    dedup.run(cfg, store)
    assert store.get_item(a["id"])["state"] == State.NORMALISED.value  # the earlier copy is kept
    assert store.get_item(b["id"])["state"] == State.DUPLICATE.value


def test_same_event_becomes_update_of_first(cfg, store):
    a = _new(
        store,
        source="Wire A",
        title="Fed's Hale says inflation progress has stalled",
        norm_url="https://a.example/1",
        published_at=_at(0),
    )
    b = _new(
        store,
        source="Wire B",
        title="Hale says he would not rule out further tightening",
        norm_url="https://b.example/2",
        published_at=_at(5),
    )
    dedup.run(cfg, store)
    gb = store.get_item(b["id"])
    assert gb["event_key"] == store.get_item(a["id"])["event_key"]
    assert gb["canonical_id"] == a["id"] and gb["is_update"] == 1


def test_different_speakers_are_different_events(cfg, store):
    a = _new(store, title="Fed's Hale says inflation progress has stalled", norm_url="https://a.example/1")
    b = _new(store, title="Fed's Renner says policy is well positioned", norm_url="https://a.example/2")
    dedup.run(cfg, store)
    assert store.get_item(b["id"])["is_update"] == 0
    assert store.get_item(a["id"])["event_key"] != store.get_item(b["id"])["event_key"]


def test_existing_story_makes_later_item_an_update(cfg, store):
    from newsdesk.storage import iso

    ekey = f"cb-speech:US-HALE:{_at(0)[:10]}"
    parent = insert(store, "PUBLISHED", title="Fed's Hale says inflation stalled", event_key=ekey)
    store.add_story(
        {
            "id": "s1",
            "event_key": ekey,
            "item_id": parent["id"],
            "ref": "r",
            "url": "",
            "headline": "Fed's Hale Says Inflation Stalled",
            "region": "US",
            "tier": 2,
            "published_at": iso(),
            "updates": 0,
        }
    )
    b = _new(store, title="Hale says rates must stay restrictive", norm_url="https://c.example/3", published_at=_at(10))
    dedup.run(cfg, store)
    assert store.get_item(b["id"])["canonical_id"] == parent["id"]


def test_dead_items_are_not_peers(cfg, store):
    a = _new(store, title="Fed holds rates steady at 4.5% as expected by markets", norm_url="https://a.example/1")
    store.conn.execute("UPDATE items SET state = 'REJECTED' WHERE id = ?", (a["id"],))
    b = _new(store, title="Fed holds rates steady at 4.5%, as expected by markets", norm_url="https://b.example/2")
    dedup.run(cfg, store)
    assert store.get_item(b["id"])["state"] == "NORMALISED"
