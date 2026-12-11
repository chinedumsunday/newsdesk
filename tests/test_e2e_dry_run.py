"""End to end: the bundled sample feeds through the whole pipeline in dry-run mode,
offline (rules provider), with nothing in the environment."""

from __future__ import annotations

import json

import pytest

from newsdesk.approval import actions
from newsdesk.cli import sample_config
from newsdesk.monitoring.notify import Notifier
from newsdesk.pipeline import Pipeline
from newsdesk.processing.llm import RulesProvider
from newsdesk.publishing.console import ConsolePublisher


@pytest.fixture
def run(cfg, store, tmp_path):
    sample_config(cfg, tmp_path / "samples")
    out = tmp_path / "published.jsonl"
    p = Pipeline(
        cfg,
        store,
        provider=RulesProvider(cfg),
        adapter=ConsolePublisher(cfg, path=out, echo=False),
        notifier=Notifier(cfg),
    )
    p.drain()
    return p, store, out


def _by_title(store):
    return {r["title"]: r for r in store.items(limit=1000)}


def test_samples_end_to_end(run):
    p, store, out = run
    items = _by_title(store)

    def state(fragment):
        hits = [r for t, r in items.items() if fragment.lower() in t.lower()]
        assert hits, fragment
        return hits

    cpi = state("rises from 3.2% to 3.4%")
    assert sorted(r["state"] for r in cpi) == ["DUPLICATE", "PENDING_APPROVAL"]  # dedup + tier 1
    assert state("Seen at 3.5%")[0]["state"] == "HELD"  # preview
    assert state("Smithfield")[0]["gate"] == "unknown_cb_official"
    assert state("Five Things")[0]["state"] == "HELD"
    assert state("Bakery")[0]["gate"] == "relevance_prefilter"
    assert state("50 Basis Points")[0]["gate"] == "age"  # resurfaced story
    assert state("Press Release")[0]["state"] == "HELD"
    assert state("Working Paper")[0]["state"] == "HELD"
    assert state("ECB holds")[0]["state"] == "PENDING_APPROVAL"
    assert state("Unveils Budget")[0]["state"] == "PUBLISHED"
    renner = state("Renner")[0]
    hale = sorted(state("Hale"), key=lambda r: r["published_at"])
    assert renner["state"] == "PUBLISHED" and all(r["state"] == "PUBLISHED" for r in hale)
    assert hale[1]["story_id"] == hale[0]["story_id"] and hale[1]["is_update"] == 1  # one event, one story
    assert renner["story_id"] != hale[0]["story_id"]

    # nothing vanished: every item is in a named state, every HELD has a gate and reason
    for r in store.items(limit=1000):
        assert r["state"] in {"PUBLISHED", "PENDING_APPROVAL", "HELD", "DUPLICATE"}
        if r["state"] == "HELD":
            assert r["gate"] and r["reason"]

    # the ledger and the output file agree
    recs = [json.loads(line) for line in out.read_text().splitlines()]
    assert len(recs) == len(store.ledger()) == 4

    # a person approves the tier-1 items; the board member's remarks attach to the ECB decision
    for r in cpi + state("ECB holds") + state("Lindqvist"):
        if r["state"] == "PENDING_APPROVAL":
            actions.approve(store, r["id"], "test")
    p.drain()
    items = _by_title(store)
    ecb = next(r for t, r in items.items() if t.lower().startswith("ecb holds"))
    lag = next(r for t, r in items.items() if "Lindqvist" in t)
    assert ecb["state"] == lag["state"] == "PUBLISHED" and lag["story_id"] == ecb["story_id"]
    kinds = [r["kind"] for r in store.ledger()]
    assert kinds.count("story") == 5 and kinds.count("update") == 2


def test_rerun_is_idempotent(run):
    p, store, out = run
    before = len(store.ledger())
    p.drain()
    assert len(store.ledger()) == before and len(out.read_text().splitlines()) == before
