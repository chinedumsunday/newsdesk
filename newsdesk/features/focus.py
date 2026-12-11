"""Desk focus: faded themes with an expiry.

A faded theme only HOLDS non-result stories (commentary, reaction); a data release,
a landmark event or a scheduled result is never suppressed by it. Every hold is
counted, and a theme that holds more than ``alarm_per_hour`` items in an hour
raises an alert — a busy faded theme usually means the market is trading it again.
"""

from __future__ import annotations

import json
from datetime import timedelta

from newsdesk.processing.signals import find_terms
from newsdesk.storage import Store, iso, parse_iso, utcnow


class Focus:
    def __init__(self, store: Store, cfg):
        self.store = store
        self.cfg = cfg

    def _load(self) -> dict:
        raw = self.store.kv_get("focus:faded")
        if raw:
            return json.loads(raw)
        ttl = int(self.cfg.get("focus.faded_ttl_days", 14))
        until = iso(utcnow() + timedelta(days=ttl))
        return {t: until for t in self.cfg.get("focus.faded") or []}

    def active(self) -> dict:
        now = utcnow()
        return {t: u for t, u in self._load().items() if (parse_iso(u) or now) > now}

    def fade(self, term: str, days: int | None = None) -> None:
        d = self._load()
        d[term.lower()] = iso(utcnow() + timedelta(days=days or int(self.cfg.get("focus.faded_ttl_days", 14))))
        self.store.kv_set("focus:faded", json.dumps(d))

    def unfade(self, term: str) -> None:
        d = self._load()
        d.pop(term.lower(), None)
        self.store.kv_set("focus:faded", json.dumps(d))

    def matches(self, text: str) -> str:
        hits = find_terms(text, list(self.active()))
        return hits[0] if hits else ""

    def record_hold(self, term: str) -> int:
        key = f"faded_holds:{term}:{utcnow():%Y%m%d%H}"
        n = int(self.store.kv_get(key, "0")) + 1
        self.store.kv_set(key, str(n))
        return n


def suggest(store: Store, cfg, hours: int = 24, baseline_days: int = 7, limit: int = 8) -> list[dict]:
    """Themes the desk should focus on: high-impact terms and entities whose share of
    intake in the last ``hours`` is well above their share over ``baseline_days``.
    A suggestion is advice for an editor; nothing changes until someone fades or
    focuses a theme."""
    now = utcnow()
    terms = list(cfg.get("keywords.high_impact") or []) + [e["canonical"] for e in cfg.get("entities") or []]

    def share(since, until):
        rows = store.q("SELECT title FROM items WHERE fetched_at BETWEEN ? AND ?", (iso(since), iso(until)))
        n = len(rows) or 1
        counts: dict[str, int] = {}
        for r in rows:
            for t in set(find_terms(r["title"], terms)):
                counts[t] = counts.get(t, 0) + 1
        return {t: c / n for t, c in counts.items()}, counts

    recent, recent_n = share(now - timedelta(hours=hours), now)
    base, _ = share(now - timedelta(days=baseline_days), now - timedelta(hours=hours))
    faded = set(Focus(store, cfg).active())
    out = []
    for t, s in recent.items():
        if recent_n[t] < 3 or t.lower() in faded:
            continue
        lift = s / max(base.get(t, 0), 0.005)
        if lift >= 2:
            out.append({"term": t, "mentions": recent_n[t], "lift": round(lift, 1)})
    return sorted(out, key=lambda x: (x["lift"], x["mentions"]), reverse=True)[:limit]
