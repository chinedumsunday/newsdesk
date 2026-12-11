"""Weekly report (desk performance) and weekly recap (what happened), from the database.

``weekly_report`` answers "did we cover what mattered, and how fast": tier-1
releases matched to stories (covered / late / missed), market moves matched to
the first story after them, duplicate and hold rates, and beat completeness.

``weekly_recap`` is the reader-facing week in review. With the Claude provider it
is written by the model from the published headlines only; without one it is a
plain list per beat. It is a draft for an editor — it is never published on its own.
"""

from __future__ import annotations

import statistics
from datetime import datetime, timedelta

from newsdesk.features import beats as beats_mod
from newsdesk.features.reaction import has_measured_reaction
from newsdesk.processing.llm import LLMError
from newsdesk.storage import Store, iso, parse_iso, utcnow


def _story_for_event(store: Store, e: dict) -> dict | None:
    return store.one(
        "SELECT * FROM stories WHERE event_key LIKE ? ORDER BY published_at LIMIT 1",
        (f"{e['event_type']}:{e['region']}%:{e['scheduled_at'][:10]}",),
    )


def weekly_report(cfg, store: Store, end: datetime | None = None, days: int = 7) -> str:
    end = end or utcnow()
    start = end - timedelta(days=days)
    lo, hi = iso(start), iso(end)
    sla = int(cfg.get("monitoring.sla_minutes", 20))
    tiers = cfg.get("tiers") or {}
    t1_types, t1_regions = set(tiers.get("tier1_event_types") or []), set(tiers.get("tier1_regions") or [])

    out = [f"# Weekly desk report: {start:%d %b} to {end:%d %b %Y}", ""]
    counts = {
        r["state"]: r["n"]
        for r in store.q(
            "SELECT state, COUNT(*) AS n FROM items WHERE fetched_at BETWEEN ? AND ? GROUP BY state", (lo, hi)
        )
    }
    total = sum(counts.values())
    stories = store.q("SELECT * FROM stories WHERE published_at BETWEEN ? AND ?", (lo, hi))
    updates = store.one("SELECT COUNT(*) AS n FROM ledger WHERE kind = 'update' AND ts BETWEEN ? AND ?", (lo, hi))["n"]
    out += [
        "## Volume",
        "",
        f"- Items ingested: {total}",
        f"- Stories published: {len(stories)} (plus {updates} live updates)",
        f"- Duplicates folded: {counts.get('DUPLICATE', 0)}"
        + (f" ({counts.get('DUPLICATE', 0) / total:.0%} of intake)" if total else ""),
        f"- Held: {counts.get('HELD', 0)}; rejected: {counts.get('REJECTED', 0)}; "
        f"awaiting approval: {counts.get('PENDING_APPROVAL', 0)}",
        "",
    ]
    gates = store.q(
        "SELECT gate, COUNT(*) AS n FROM items WHERE state = 'HELD' AND fetched_at BETWEEN ? AND ?"
        " GROUP BY gate ORDER BY n DESC LIMIT 8",
        (lo, hi),
    )
    if gates:
        out += ["Top hold reasons: " + ", ".join(f"{g['gate']} {g['n']}" for g in gates), ""]

    out += [
        "## Tier-1 releases",
        "",
        "| scheduled (UTC) | release | story | delay | verdict |",
        "|---|---|---|---|---|",
    ]
    delays, covered, due = [], 0, 0
    for e in store.q(
        "SELECT * FROM calendar_events WHERE scheduled_at BETWEEN ? AND ? ORDER BY scheduled_at", (lo, hi)
    ):
        if e["event_type"] not in t1_types or e["region"] not in t1_regions:
            continue
        due += 1
        st = _story_for_event(store, e)
        if not st:
            out.append(f"| {e['scheduled_at'][:16]} | {e['region']} {e['title']} | — | — | **missed** |")
            continue
        d = (parse_iso(st["published_at"]) - parse_iso(e["scheduled_at"])).total_seconds() / 60
        delays.append(d)
        covered += 1
        verdict = "covered" if d <= sla else "late"
        out.append(
            f"| {e['scheduled_at'][:16]} | {e['region']} {e['title']} | {st['headline'][:60]} |"
            f" {d:.0f} min | {verdict} |"
        )
    if not due:
        out.append("| — | no tier-1 releases in the calendar this week | | | |")
    out.append("")

    moves = store.q("SELECT * FROM market_moves WHERE ts BETWEEN ? AND ? ORDER BY ts", (lo, hi))
    if moves:
        out += ["## Market moves", "", "| time | move | driver | verdict |", "|---|---|---|---|"]
        for inc in moves:
            t = parse_iso(inc["ts"])
            first = store.one(
                "SELECT published_at, headline FROM stories WHERE published_at BETWEEN ? AND ?"
                " ORDER BY published_at LIMIT 1",
                (iso(t - timedelta(minutes=30)), iso(t + timedelta(minutes=60))),
            )
            if first:
                lag = (parse_iso(first["published_at"]) - t).total_seconds() / 60
                verdict = "covered" if lag <= 15 else "late"
                driver = f"{first['headline'][:60]} ({lag:+.0f} min)"
            else:
                verdict, driver = "missed", "—"
            out.append(f"| {inc['ts'][5:16]} | {inc['currency']} {inc['direction']} | {driver} | {verdict} |")
        out.append("")

    texts = [
        f"{r['headline']} {r['body'] or ''}"
        for r in store.q(
            "SELECT i.headline, i.body FROM ledger l JOIN items i ON i.id = l.item_id WHERE l.ts BETWEEN ? AND ?",
            (lo, hi),
        )
    ]
    measured = sum(1 for t in texts if has_measured_reaction(t))
    out += [
        "## Indicators",
        "",
        f"- Tier-1 coverage: {covered}/{due}" + (f" ({covered / due:.0%})" if due else ""),
        f"- Median delay after release: {statistics.median(delays):.0f} min"
        if delays
        else "- Median delay after release: n/a",
        f"- Posts with a measured market reaction: {measured}/{len(texts)}",
        "",
    ]
    out += ["## Beats", "", "```", beats_mod.format_coverage(beats_mod.coverage(cfg, store, days)), "```", ""]
    return "\n".join(out)


RECAP_PROMPT = """You are a markets editor writing the week-in-review for {start} to {end}.
Use ONLY the published headlines below. Do not add figures, names or events that are
not in them. For each currency section write 2-3 sentences on what moved the story
this week, then one line "Next week:" naming the scheduled releases listed. Plain text,
no markdown headings except "## <CCY>" per section.

{body}
"""


def _recap_material(cfg, store: Store, start: datetime, end: datetime) -> dict[str, dict]:
    by: dict[str, dict] = {}
    for r in store.q(
        "SELECT s.published_at, i.headline, i.body FROM stories s JOIN items i ON i.id = s.item_id"
        " WHERE s.published_at BETWEEN ? AND ? ORDER BY s.published_at",
        (iso(start), iso(end)),
    ):
        ccy = beats_mod.beat_for(f"{r['headline']} {r['body'] or ''}", cfg) or "Other"
        by.setdefault(ccy, {"headlines": [], "next": []})["headlines"].append(
            f"{r['published_at'][:10]} {r['headline']}"
        )
    for e in store.q(
        "SELECT * FROM calendar_events WHERE scheduled_at BETWEEN ? AND ? ORDER BY scheduled_at",
        (iso(end), iso(end + timedelta(days=7))),
    ):
        if (e["impact"] or "").title() == "High" and e["currency"] in by:
            by[e["currency"]]["next"].append(f"{e['scheduled_at'][:16]} {e['title']}")
    return by


def weekly_recap(cfg, store: Store, provider=None, end: datetime | None = None, days: int = 7) -> str:
    end = end or utcnow()
    start = end - timedelta(days=days)
    material = _recap_material(cfg, store, start, end)
    if not material:
        return f"# Week in review: {start:%d %b} to {end:%d %b %Y}\n\nNo stories this week."
    body = "\n\n".join(
        f"## {ccy}\n"
        + "\n".join(m["headlines"][-25:])
        + ("\nScheduled next week: " + "; ".join(m["next"][:5]) if m["next"] else "")
        for ccy, m in material.items()
    )
    head = f"# Week in review: {start:%d %b} to {end:%d %b %Y} (draft for an editor)\n\n"
    if provider is not None:
        try:
            return (
                head
                + provider.complete(
                    RECAP_PROMPT.format(start=f"{start:%d %b}", end=f"{end:%d %b %Y}", body=body), max_tokens=4096
                ).strip()
            )
        except LLMError:
            pass
    lines = [head.rstrip(), ""]
    for ccy, m in material.items():
        lines.append(f"## {ccy}")
        lines += [f"- {h}" for h in m["headlines"][-10:]]
        if m["next"]:
            lines.append("Next week: " + "; ".join(m["next"][:5]))
        lines.append("")
    return "\n".join(lines)
