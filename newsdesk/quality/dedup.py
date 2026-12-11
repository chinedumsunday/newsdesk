"""Event grouping and dedup (runs on NORMALISED items, before any LLM spend).

Three questions, in order, against live items inside the dedup window:

1. Same canonical URL (any source)            → DUPLICATE of the earlier item.
2. Near-identical headline (token containment) → DUPLICATE (first source wins).
3. Same real-world event (event key)           → kept, marked as an UPDATE of the
   event's canonical story, so one event = one story + live updates.

"Live" excludes HELD / REJECTED / DUPLICATE items: if the first copy was held,
a later copy from a better source still gets judged on its own.
"""

from __future__ import annotations

import re
from datetime import timedelta

from newsdesk.approval.state import State
from newsdesk.quality import events as ev
from newsdesk.storage import Store, iso, parse_iso, utcnow

_STOP = {
    "the",
    "a",
    "an",
    "to",
    "of",
    "in",
    "on",
    "for",
    "and",
    "or",
    "as",
    "at",
    "by",
    "with",
    "from",
    "is",
    "are",
    "was",
    "were",
    "be",
    "its",
    "it",
    "that",
    "this",
    "after",
    "amid",
    "says",
    "said",
    "say",
    "over",
    "into",
    "than",
    "vs",
}
DEAD = (State.HELD.value, State.REJECTED.value, State.DUPLICATE.value)


def tokens(s: str) -> frozenset:
    words = re.findall(r"[a-z0-9]+(?:\.[0-9]+)?%?", (s or "").lower())
    return frozenset(w for w in words if w not in _STOP)


def similarity(a: frozenset, b: frozenset) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def is_near_duplicate(t1: str, t2: str, threshold: float = 0.8, min_tokens: int = 5) -> bool:
    a, b = tokens(t1), tokens(t2)
    if min(len(a), len(b)) < min_tokens:
        return a == b and bool(a)
    return similarity(a, b) >= threshold


def event_key_for(item: dict) -> str | None:
    """the key comes from the headline / source title, never the summary."""
    meta = item.get("meta") or {}
    return ev.event_key(
        {
            "original_title": item.get("title") or "",
            "llm_headline": item.get("headline") or "",
            "published": item.get("published_at") or item.get("fetched_at"),
            "source_name": item.get("source"),
            "source_region": meta.get("source_region") or "",
            "relevant_pairs": item.get("tags") or [],
        }
    )


def run(cfg, store: Store, limit: int = 500) -> dict:
    window = timedelta(hours=float(cfg.get("dedup.window_hours", 12)))
    thr = float(cfg.get("dedup.title_similarity", 0.8))
    min_tok = int(cfg.get("dedup.min_tokens", 5))
    stats = {"duplicates": 0, "updates": 0, "grouped": 0}
    # Within one fetch the earliest-published copy is the original; later copies are
    # the duplicates or updates (same order is used for the peer comparison below).
    order = lambda r: (r["fetched_at"] or "", r["published_at"] or "", r["id"])  # noqa: E731
    pending = sorted(
        (i for i in store.items(state=State.NORMALISED.value, limit=limit) if not (i.get("meta") or {}).get("grouped")),
        key=order,
    )
    for it in pending:
        since = (parse_iso(it["published_at"]) or utcnow()) - window
        peers = [
            p
            for p in store.q(
                "SELECT id, source, title, headline, norm_url, event_key, state, published_at, fetched_at"
                " FROM items WHERE id != ? AND fetched_at >= ? AND state NOT IN (?, ?, ?)"
                " ORDER BY fetched_at",
                (it["id"], iso(since), *DEAD),
            )
            if p["state"] != State.NORMALISED.value or order(p) < order(it)
        ]
        dup_of = None
        for p in peers:
            if it.get("norm_url") and p.get("norm_url") == it["norm_url"]:
                dup_of, why = p, f"same URL as {p['id'][:8]} ({p['source']})"
                break
            if is_near_duplicate(it["title"], p.get("headline") or p["title"], thr, min_tok) or is_near_duplicate(
                it["title"], p["title"], thr, min_tok
            ):
                dup_of, why = p, f"same headline as {p['id'][:8]} ({p['source']}): {p['title'][:70]}"
                break
        if dup_of:
            store.transition(
                it["id"], State.DUPLICATE, stage="dedup", gate="duplicate", reason=why, canonical_id=dup_of["id"]
            )
            stats["duplicates"] += 1
            continue

        known = {
            r["event_key"]
            for r in store.q("SELECT event_key FROM stories WHERE published_at >= ?", (iso(since - timedelta(days=2)),))
        }
        known |= {p["event_key"] for p in peers if p.get("event_key")}
        # An item created for a known story (market reaction, a manual post with --event)
        # carries its event key; everything else is grouped by its own headline.
        ekey = (it.get("meta") or {}).get("event_key") or ev.resolve_event_key(event_key_for(it), known, it["title"])
        canonical = None
        if ekey:
            story = store.story_for_event(ekey)
            if story:
                canonical = story["item_id"]
            else:
                first = next((p for p in peers if p.get("event_key") == ekey), None)
                canonical = first["id"] if first else None
        meta = dict(it.get("meta") or {}, grouped=True)
        store.update_fields(
            it["id"], event_key=ekey, canonical_id=canonical, is_update=1 if canonical else 0, meta=meta
        )
        if canonical:
            store.note(it["id"], "dedup", "event", f"update of {canonical[:8]} ({ekey})")
            stats["updates"] += 1
        stats["grouped"] += 1
    store.beat("dedup")
    return stats
