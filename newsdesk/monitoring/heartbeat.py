"""Heartbeat summary. "Published" comes from the ledger only, and every
pipeline stage reports its own last run."""

from __future__ import annotations

from collections import Counter
from datetime import timedelta

from newsdesk.storage import Store, utcnow


def summary(store: Store, hours: int = 24) -> dict:
    since = utcnow() - timedelta(hours=hours)
    counts = store.counts(since)
    ledger = store.ledger(since)
    held_by_gate = Counter(r["gate"] or "-" for r in store.items(state="HELD", since=since, limit=5000))
    stages = {r["stage"]: r["last_run"] for r in store.q("SELECT * FROM stage_heartbeat")}
    return {
        "hours": hours,
        "states": counts,
        "published_stories": sum(1 for r in ledger if r["kind"] == "story"),
        "published_updates": sum(1 for r in ledger if r["kind"] == "update"),
        "held_by_gate": dict(held_by_gate.most_common()),
        "stages": stages,
        "nothing_publishing": counts.get("APPROVED", 0) > 0 and not ledger,
    }


def format_summary(s: dict) -> str:
    lines = [
        f"Last {s['hours']}h: {s['published_stories']} stories + {s['published_updates']} updates published (ledger)"
    ]
    if s["nothing_publishing"]:
        lines.append("ALERT: items are approved but nothing reached the publisher")
    lines.append("States: " + ", ".join(f"{k} {v}" for k, v in sorted(s["states"].items())))
    if s["held_by_gate"]:
        lines.append("Held by gate: " + ", ".join(f"{k} {v}" for k, v in s["held_by_gate"].items()))
    return "\n".join(lines)
