"""Publish stage: APPROVED → PUBLISHING (lock) → PUBLISHED | FAILED | HELD.

- Publish lock: the APPROVED→PUBLISHING move is compare-and-set, and an event lock
  (``event:<key>``) stops two workers opening two stories for one event.
- One event = one story: when the event already has a story, the item is posted as
  a live update — and a failed update NEVER falls back to a new story.
- Update cap reached → HELD 'update_cap', never dropped.
- Attach check, on every update path: the update must share a named
  entity with its story ('update_mismatch') and must not repeat the story or an
  earlier update ('redundant_update'). A person can approve past either.
- FAILED is retried with backoff; after ``publishing.max_attempts`` it is HELD
  'publish_failed'. Endpoint outages do not use up attempts.
- A PUBLISHING item whose lock expired (crash) is recovered: the adapter's
  ``find_existing`` is asked first, so a crash after the write is not published twice.
"""

from __future__ import annotations

import logging
import os
import re
import socket
from datetime import timedelta

from newsdesk.approval.state import State
from newsdesk.publishing.base import Publisher, PublishResult
from newsdesk.quality.dedup import is_near_duplicate
from newsdesk.storage import Store, iso, parse_iso, utcnow

log = logging.getLogger(__name__)


def worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def recover_stuck(store: Store) -> int:
    n = 0
    now = utcnow()
    for it in store.items(state=State.PUBLISHING.value):
        exp = parse_iso(it.get("lock_expires"))
        if exp is None or exp < now:
            store.transition(
                it["id"],
                State.FAILED,
                stage="publish",
                gate="lock_expired",
                reason="publisher stopped mid-publish; will check the endpoint before retrying",
            )
            store.transition(it["id"], State.APPROVED, stage="publish", reason="retry after crash recovery")
            n += 1
    return n


def _region(item: dict) -> str:
    ek = item.get("event_key") or ""
    return ek.split(":")[1].split("-")[0] if ek.count(":") >= 2 else ""


_NOT_ENTITY = {
    "The",
    "A",
    "An",
    "In",
    "On",
    "At",
    "As",
    "And",
    "But",
    "For",
    "With",
    "From",
    "After",
    "Before",
    "Says",
    "Said",
    "Will",
    "Would",
    "Could",
    "May",
    "Its",
    "His",
    "Her",
    "Their",
    "This",
    "That",
    "These",
    "Those",
    "He",
    "She",
    "It",
    "We",
    "They",
    "Rate",
    "Rates",
    "Holds",
    "Raises",
    "Cuts",
    "Rises",
    "Falls",
    "Data",
    "Policy",
    "Inflation",
    "Not",
    "Further",
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
}


def entities_of(text: str) -> set[str]:
    """Named things in a text: capitalised words and acronyms, possessives removed."""
    words = re.findall(r"\b[A-Z][A-Za-z]{1,}(?:['’]s)?\b", text or "")
    return {re.sub(r"['’]s$", "", w) for w in words} - _NOT_ENTITY


def attach_check(store: Store, story: dict, it: dict) -> PublishResult | None:
    """an update must be about the story and must add something."""
    overrides = set((it.get("meta") or {}).get("overrides") or [])
    parent = store.get_item(story["item_id"]) or {}
    earlier = store.q(
        "SELECT headline FROM items WHERE story_id = ? AND state = ? AND id != ?",
        (story["id"], State.PUBLISHED.value, it["id"]),
    )
    head = it.get("headline") or it.get("title") or ""
    if "redundant_update" not in overrides:
        for h in [story.get("headline") or ""] + [r["headline"] or "" for r in earlier]:
            if h and is_near_duplicate(head, h):
                return PublishResult.held(
                    f"repeats {'the story' if h == story.get('headline') else 'an earlier update'}: {h[:80]}",
                    gate="redundant_update",
                )
    if "update_mismatch" not in overrides:
        mine = entities_of(f"{head} {it.get('body') or ''}")
        theirs = entities_of(f"{story.get('headline') or ''} {parent.get('body') or ''}")
        theirs |= {r for r in (parent.get("tags") or []) if isinstance(r, str)}
        mine |= {r for r in (it.get("tags") or []) if isinstance(r, str)}
        named_mine = mine - set(it.get("tags") or [])
        if named_mine and not (named_mine & theirs):
            return PublishResult.held(
                f"shares no named entity with its story ({story.get('headline', '')[:70]})", gate="update_mismatch"
            )
    return None


def publish_one(store: Store, cfg, adapter: Publisher, it: dict, owner: str) -> str:
    ttl = int(cfg.get("publishing.lock_ttl_seconds", 300))
    lock_key = f"event:{it.get('event_key') or it['id']}"
    if not store.acquire_lock(lock_key, owner, ttl):
        return "locked"
    try:
        expires = iso(utcnow() + timedelta(seconds=ttl))
        if not store.transition(
            it["id"],
            State.PUBLISHING,
            stage="publish",
            expect=State.APPROVED,
            reason=f"publishing via {adapter.name}",
            lock_owner=owner,
            lock_expires=expires,
        ):
            return "raced"
        story = store.story_for_event(it.get("event_key")) if it.get("event_key") else None
        kind = "update" if story and story["item_id"] != it["id"] else "story"
        res = adapter.find_existing(it)
        if res is None:
            if kind == "update":
                cap = int(cfg.get("publishing.max_updates_per_story", 5))
                if story["updates"] >= cap:
                    res = PublishResult.held(
                        f"the story already has {cap} updates; a person decides "
                        "whether this one replaces one or opens a follow-up",
                        gate="update_cap",
                    )
                else:
                    res = attach_check(store, story, it) or adapter.add_update(story, it)
            else:
                res = adapter.create_story(it)
        return _apply(store, cfg, adapter, it, res, kind, story)
    except Exception as e:  # noqa: BLE001 - an adapter bug must not lose the item
        log.exception("publish failed for %s", it["id"])
        return _apply(store, cfg, adapter, it, PublishResult.failed(f"{type(e).__name__}: {e}"), "story", None)
    finally:
        store.release_lock(lock_key, owner)


def _apply(store: Store, cfg, adapter: Publisher, it: dict, res: PublishResult, kind: str, story: dict | None) -> str:
    if res.status == "PUBLISHED":
        if kind == "update":
            store.transition(
                it["id"],
                State.PUBLISHED,
                stage="publish",
                reason=f"update on {story['ref']}",
                story_id=story["id"],
                bump_story=story["id"],
                lock_owner=None,
                ledger={"story_id": story["id"], "kind": "update", "ref": res.ref, "adapter": adapter.name},
            )
        else:
            sid = store.new_id()
            store.transition(
                it["id"],
                State.PUBLISHED,
                stage="publish",
                reason=f"story {res.ref}",
                story_id=sid,
                lock_owner=None,
                story={
                    "id": sid,
                    "event_key": it.get("event_key"),
                    "item_id": it["id"],
                    "ref": res.ref,
                    "url": res.url,
                    "headline": it.get("headline"),
                    "region": _region(it),
                    "tier": it.get("tier"),
                    "published_at": iso(),
                    "updates": 0,
                },
                ledger={"story_id": sid, "kind": "story", "ref": res.ref, "adapter": adapter.name},
            )
        return "published"
    if res.status == "HELD":
        store.transition(
            it["id"],
            State.HELD,
            stage="publish",
            gate=res.gate or "publish_refused",
            reason=res.reason,
            lock_owner=None,
        )
        return "held"
    attempts = int(it.get("publish_attempts") or 0) + (0 if res.outage else 1)
    store.transition(
        it["id"],
        State.FAILED,
        stage="publish",
        gate="outage" if res.outage else "publish_error",
        reason=res.reason,
        publish_attempts=attempts,
        lock_owner=None,
    )
    max_attempts = int(cfg.get("publishing.max_attempts", 3))
    if attempts >= max_attempts:
        store.transition(
            it["id"],
            State.HELD,
            stage="publish",
            gate="publish_failed",
            reason=f"publishing failed {attempts} times: {res.reason}",
        )
        return "held"
    meta = dict(it.get("meta") or {})
    delay = 60 if res.outage else 30 * (2**attempts)
    meta["next_attempt_at"] = iso(utcnow() + timedelta(seconds=delay))
    store.transition(it["id"], State.APPROVED, stage="publish", reason=f"retry in {delay}s", meta=meta)
    return "retry"


_PARENT_IN_FLIGHT = {
    State.PENDING_APPROVAL.value,
    State.APPROVED.value,
    State.PUBLISHING.value,
    State.PROCESSED.value,
    State.NORMALISED.value,
}


def run(cfg, store: Store, adapter: Publisher, owner: str | None = None) -> dict:
    owner = owner or worker_id()
    stats = {"published": 0, "held": 0, "retry": 0, "locked": 0, "raced": 0, "recovered": recover_stuck(store)}
    now = utcnow()
    # Originals before their updates, oldest first, so an update never opens the story.
    queue = sorted(
        store.items(state=State.APPROVED.value),
        key=lambda r: (bool(r.get("is_update")), r.get("published_at") or "", r["id"]),
    )
    for it in queue:
        nxt = parse_iso((it.get("meta") or {}).get("next_attempt_at"))
        if nxt and nxt > now:
            continue
        parent = store.get_item(it["canonical_id"]) if it.get("canonical_id") else None
        if parent and parent["state"] in _PARENT_IN_FLIGHT:
            # The original is still awaiting a decision or publishing: wait for it, so the
            # update attaches to it. (If the original is held or rejected, this one opens
            # the story.) The approval SLA alert covers an original nobody decides on.
            stats["waiting"] = stats.get("waiting", 0) + 1
            continue
        out = publish_one(store, cfg, adapter, it, owner)
        stats[out] = stats.get(out, 0) + 1
    store.beat("publish")
    return stats
