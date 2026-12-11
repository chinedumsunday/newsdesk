"""Featured reconciler: applies the selector's choice through the publisher, one
verified change at a time; the ``featured`` table changes only after the adapter
confirms the write."""

from __future__ import annotations

import logging
from datetime import timedelta

from newsdesk.features.featured.selector import choose
from newsdesk.publishing.base import Publisher
from newsdesk.storage import Store, iso, utcnow

log = logging.getLogger(__name__)


def reconcile(cfg, store: Store, adapter: Publisher) -> dict:
    stats = {"added": 0, "removed": 0, "failed": 0}
    if not cfg.get("featured.enabled", True) or not adapter.supports_featured:
        return stats
    now = utcnow()
    window = timedelta(hours=float(cfg.get("featured.window_hours", 6)) + 24)
    stories = store.q("SELECT * FROM stories WHERE published_at >= ?", (iso(now - window),))
    current = {r["story_id"]: r for r in store.q("SELECT * FROM featured")}
    blocked = {r["k"].split(":", 1)[1] for r in store.q("SELECT k FROM kv WHERE k LIKE 'featured_expired:%'")}
    want = choose(stories, current, now, cfg, blocked)
    by_id = {s["id"]: s for s in stories}
    desired = {want["super"]: "super"} if want["super"] else {}
    desired.update({sid: "regular" for sid in want["regular"]})

    for sid, row in current.items():
        if desired.get(sid) != row["slot"]:
            story = by_id.get(sid) or store.one("SELECT * FROM stories WHERE id = ?", (sid,))
            if story is None or adapter.clear_featured(story):
                store.conn.execute("DELETE FROM featured WHERE story_id = ?", (sid,))
                if sid in want["expired"]:
                    store.kv_set(f"featured_expired:{sid}", iso(now))
                stats["removed"] += 1
            else:
                stats["failed"] += 1
    for sid, slot in desired.items():
        if current.get(sid, {}).get("slot") == slot:
            continue
        if adapter.set_featured(by_id[sid], slot):
            store.conn.execute(
                "INSERT INTO featured (story_id, slot, since) VALUES (?, ?, ?)"
                " ON CONFLICT(story_id) DO UPDATE SET slot = excluded.slot, since = excluded.since",
                (sid, slot, iso(now)),
            )
            stats["added"] += 1
        else:
            stats["failed"] += 1
            log.warning("featuring %s as %s was not confirmed", sid, slot)
    store.beat("featured")
    return stats
