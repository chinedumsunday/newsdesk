"""Currency beats: which desk a story belongs to, and how complete each beat is.

A beat (``beats:`` in config.yaml) is a currency with its institutions, people,
releases and country terms. ``beat_for`` assigns a story to the beat whose terms it
names most often (word-boundary matched, so "fed up" is not the Fed). ``coverage``
reports, per beat, which stories went out and which scheduled tier-1 releases have no
story — the "missed or late" list an editor checks at the end of the day.
"""

from __future__ import annotations

import re
from datetime import timedelta

from newsdesk.processing.signals import find_terms
from newsdesk.storage import Store, iso, utcnow

_FED_IDIOM = re.compile(r"\bfed\s+(up|into|on|with)\b", re.I)


def beats(cfg) -> dict[str, dict]:
    return cfg.get("beats") or {}


def terms(beat: dict) -> list[str]:
    out = []
    for k in ("institutions", "people", "releases", "keywords", "country_terms"):
        out += beat.get(k) or []
    return out


def beat_for(text: str, cfg) -> str:
    """Currency code of the best-matching beat, or '' when nothing matches."""
    text = _FED_IDIOM.sub(" ", text or "")
    best, best_n = "", 0
    priority = cfg.get("beats_priority") or []
    for ccy, beat in beats(cfg).items():
        n = len(find_terms(text, terms(beat)))
        if n > best_n or (
            n == best_n
            and n
            and ccy in priority
            and (best not in priority or priority.index(ccy) < priority.index(best))
        ):
            best, best_n = ccy, n
    return best


def coverage(cfg, store: Store, days: int = 7) -> dict[str, dict]:
    since = iso(utcnow() - timedelta(days=days))
    now = iso()
    rows = store.q(
        "SELECT i.headline, i.body, i.title, s.published_at, s.event_key FROM stories s"
        " JOIN items i ON i.id = s.item_id WHERE s.published_at >= ?",
        (since,),
    )
    out = {ccy: {"name": b.get("name", ccy), "stories": 0, "last": None, "missed": []} for ccy, b in beats(cfg).items()}
    for r in rows:
        ccy = beat_for(f"{r['headline'] or r['title']} {r['body'] or ''}", cfg)
        if ccy in out:
            out[ccy]["stories"] += 1
            out[ccy]["last"] = max(out[ccy]["last"] or "", r["published_at"])
    tiers = cfg.get("tiers") or {}
    t1 = set(tiers.get("tier1_event_types") or [])
    for e in store.q("SELECT * FROM calendar_events WHERE scheduled_at BETWEEN ? AND ?", (since, now)):
        if e["event_type"] not in t1 or e["currency"] not in out:
            continue
        day = e["scheduled_at"][:10]
        hit = store.one(
            "SELECT 1 AS x FROM stories WHERE event_key LIKE ?", (f"{e['event_type']}:{e['region']}%:{day}",)
        )
        if not hit:
            out[e["currency"]]["missed"].append(f"{e['scheduled_at'][:16]} {e['title']}")
    return out


def format_coverage(cov: dict) -> str:
    lines = ["Beat coverage:"]
    for ccy, c in cov.items():
        last = c["last"][:16] if c["last"] else "never"
        lines.append(f"  {ccy}  {c['name']:<24} {c['stories']:>3} stories  last {last}")
        for m in c["missed"]:
            lines.append(f"       missed: {m}")
    return "\n".join(lines)
