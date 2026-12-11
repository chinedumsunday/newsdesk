"""Measured market reaction for a published story.

``reaction_for`` reads the stored prices (market pulse must be enabled to collect
them) and describes the largest move in a pair containing the story's currency over
the ``window_minutes`` after publication, in pips and in standard deviations of that
pair's usual move. No prices, no sentence — the text is never guessed.

With ``features.reaction.enabled``, a story in ``features.reaction.tiers`` gets the
reaction as an UPDATE once the window has passed. The update is an ordinary item:
it goes through the same gates and approval as everything else.
"""

from __future__ import annotations

import re
import statistics
from datetime import datetime, timedelta

from newsdesk.features import beats as beats_mod
from newsdesk.features.pulse import _price_at, _series, pip_size, window_moves
from newsdesk.storage import Store, iso, parse_iso, utcnow

_MEASURED = re.compile(r"\b\d+(\.\d+)?\s*(pips?|bps|basis points)\b|\d(\.\d+)?\s*σ", re.I)


def has_measured_reaction(text: str) -> bool:
    return bool(_MEASURED.search(text or ""))


def reaction_for(store: Store, ccy: str, when: datetime, symbols: list[str], window_minutes: int = 30) -> str:
    window = timedelta(minutes=window_minutes)
    best = None
    for sym in symbols:
        if ccy not in (sym[:3], sym[3:]):
            continue
        series = _series(store, sym, when - window * 40)
        a, b = _price_at(series, when), _price_at(series, when + window)
        if a is None or b is None:
            continue
        pips = (b - a) / pip_size(sym)
        moves = window_moves([s for s in series if s[0] <= when], window, 30)
        sigma = statistics.pstdev(moves) / pip_size(sym) if len(moves) >= 5 else 0
        if best is None or abs(pips) > abs(best[1]):
            best = (sym, pips, sigma)
    if not best or abs(best[1]) < 1:
        return ""
    sym, pips, sigma = best
    stronger = (pips > 0) == (sym[:3] == ccy)
    sig = f" ({abs(pips) / sigma:.1f}σ)" if sigma else ""
    return (
        f"Measured reaction: {ccy} {'strengthened' if stronger else 'weakened'} — "
        f"{sym} moved {pips:+.0f} pips{sig} in the {window_minutes} minutes after the news."
    )


def run(cfg, store: Store, now: datetime | None = None) -> dict:
    r = cfg.get("features.reaction") or {}
    if not r.get("enabled"):
        return {"skipped": True}
    now = now or utcnow()
    win = int(r.get("window_minutes", 30))
    tiers = r.get("tiers") or [1]
    symbols = cfg.get("features.pulse.symbols") or []
    lo, hi = iso(now - timedelta(minutes=win + 120)), iso(now - timedelta(minutes=win))
    made = 0
    for s in store.q(
        "SELECT s.*, i.title, i.body FROM stories s JOIN items i ON i.id = s.item_id"
        " WHERE s.published_at BETWEEN ? AND ?",
        (lo, hi),
    ):
        if s["tier"] not in tiers or store.kv_get(f"reaction:{s['id']}"):
            continue
        store.kv_set(f"reaction:{s['id']}", iso(now))
        ccy = beats_mod.beat_for(f"{s['headline']} {s['body'] or ''}", cfg)
        text = reaction_for(store, ccy, parse_iso(s["published_at"]), symbols, win) if ccy else ""
        if not text:
            continue
        store.insert_item(
            {
                "id": f"reaction-{s['id']}"[:40],
                "source": "Market reaction",
                "source_type": "feature",
                "url": "",
                "title": f"{s['headline']}: market reaction",
                "summary": text,
                "published_at": iso(now),
                "meta": {
                    "event_key": s["event_key"],
                    "source_region": s.get("region") or "",
                    "official": False,
                    "source_category": "market",
                    "lane": "",
                },
            }
        )
        made += 1
    return {"reactions": made}
