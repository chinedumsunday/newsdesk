"""Ingest stage: poll due sources, record source health, insert NEW items.

Seen-state lives in the database and is never cleared, so a restart resumes where
it stopped instead of seeding away whatever arrived while it was down.
"""

from __future__ import annotations

import hashlib
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from newsdesk.sources.base import build, load_adapters
from newsdesk.storage import Store, iso, parse_iso, utcnow

log = logging.getLogger(__name__)

CALENDAR_TYPES = {"calendar", "fred_calendar"}  # rows go to calendar_events, not items


def item_id(source: str, key: str) -> str:
    return hashlib.sha1(f"{source}\x1f{key}".encode()).hexdigest()[:20]


def _due(store: Store, src: dict, force: bool) -> bool:
    hold = parse_iso(store.kv_get(f"backoff:{src['name']}"))
    if hold and hold > utcnow():
        return False  # the server asked us to wait (Retry-After); even --force respects it
    if force:
        return True
    last = parse_iso(store.kv_get(f"poll:{src['name']}"))
    every = int(src.get("poll_seconds", 300))
    return last is None or utcnow() - last >= timedelta(seconds=every)


def _fetch(src: dict):
    try:
        return src, build(src).fetch(), None
    except Exception as e:  # noqa: BLE001 - every adapter failure is recorded, never raised
        return src, getattr(e, "retry_after", None), f"{type(e).__name__}: {e}"


def ingest(cfg, store: Store, force: bool = False) -> dict:
    load_adapters()
    due = [s for s in cfg.sources() if _due(store, s, force)]
    stats = {"sources": len(due), "new": 0, "errors": 0, "calendar_events": 0}
    if not due:
        store.beat("ingest")  # alive, just nothing due yet (no false stage_stale alarm)
        return stats
    with ThreadPoolExecutor(max_workers=min(8, len(due))) as pool:
        results = list(pool.map(_fetch, due))
    for src, rows, err in results:
        name = src["name"]
        store.kv_set(f"poll:{name}", iso())
        if err:
            if rows:  # on failure the second slot carries the server's Retry-After
                store.kv_set(f"backoff:{name}", iso(utcnow() + timedelta(seconds=float(rows))))
            stats["errors"] += 1
            store.source_result(name, ok=False, error=err)
            log.warning("source %s failed: %s", name, err)
            continue
        if src["type"] in CALENDAR_TYPES:
            stats["calendar_events"] += _store_calendar(store, rows)
            store.source_result(name, ok=True, new_items=len(rows))
            continue
        new = 0
        for raw in rows:
            key = str(raw.get("key") or raw.get("url") or raw.get("title"))
            if not raw.get("title") or not store.mark_seen(name, key):
                continue
            item = {
                "id": item_id(name, key),
                "source": name,
                "source_type": src["type"],
                "url": raw.get("url") or "",
                "title": raw.get("title") or "",
                "summary": raw.get("summary") or "",
                "published_at": raw.get("published") or None,
                "meta": {
                    "source_region": src.get("region") or "",
                    "official": bool(src.get("official")),
                    "source_category": src.get("category") or "",
                    "lane": src.get("lane") or "",
                    "image": raw.get("image"),
                },
            }
            if store.insert_item(item):
                new += 1
        stats["new"] += new
        store.source_result(name, ok=True, new_items=new)
    store.beat("ingest")
    return stats


def _store_calendar(store: Store, rows: list[dict]) -> int:
    now = iso()
    for e in rows:
        store.conn.execute(
            "INSERT INTO calendar_events (id, title, region, currency, event_type, scheduled_at,"
            " impact, actual, forecast, previous, source, fetched_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(id) DO UPDATE SET actual = COALESCE(excluded.actual, calendar_events.actual),"
            " scheduled_at = excluded.scheduled_at, forecast = excluded.forecast,"
            " previous = excluded.previous, fetched_at = excluded.fetched_at",
            (
                e["id"],
                e["title"],
                e["region"],
                e["currency"],
                e["event_type"],
                e["scheduled_at"],
                e["impact"],
                e["actual"],
                e["forecast"],
                e["previous"],
                e["source"],
                now,
            ),
        )
    return len(rows)
