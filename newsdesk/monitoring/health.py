"""Health checks and alerts.

Each problem has a stable alert key. A key is sent when first seen and repeated
after the cooldown while it persists; it is never marked "seen" without being sent.
When more alerts are due than ``max_alerts_per_cycle``, the rest stay pending for
the next cycle — a cooldown defers, it never swallows.
"""

from __future__ import annotations

from datetime import timedelta

from newsdesk.monitoring.notify import Notifier
from newsdesk.storage import Store, iso, parse_iso, utcnow

STAGES = ("ingest", "normalise", "dedup", "summarise", "review", "publish")


def _problems(cfg, store: Store) -> list[tuple[str, str, str]]:
    now = utcnow()
    out = []
    thr = int(cfg.get("monitoring.source_fail_threshold", 3))
    srcs = {s["name"]: s for s in cfg.sources()}
    for h in store.q("SELECT * FROM source_health"):
        if h["source"] not in srcs:
            continue
        if (h["consecutive_failures"] or 0) >= thr:
            out.append(
                (
                    f"source_down:{h['source']}",
                    "source",
                    f"Source {h['source']} has failed {h['consecutive_failures']} polls in a row: {h['last_error']}",
                )
            )
        silent = srcs[h["source"]].get("silent_after_hours")
        last = parse_iso(h.get("last_item_at")) or parse_iso(h.get("last_ok"))
        if silent and last and now - last > timedelta(hours=float(silent)):
            out.append(
                (
                    f"source_silent:{h['source']}",
                    "source",
                    f"Source {h['source']} has produced nothing new for "
                    f"{(now - last).total_seconds() / 3600:.0f}h (expected within {silent}h)",
                )
            )
    stale = timedelta(minutes=int(cfg.get("monitoring.stage_stale_minutes", 15)))
    beats = {r["stage"]: r for r in store.q("SELECT * FROM stage_heartbeat")}
    if beats:
        for st in STAGES:
            b = beats.get(st)
            last = parse_iso((b or {}).get("last_run"))
            if last is None or now - last > stale:
                out.append(
                    (
                        f"stage_stale:{st}",
                        "stage",
                        f"Pipeline stage {st} has not run for over {int(stale.total_seconds() // 60)} min",
                    )
                )
    sla = timedelta(minutes=int(cfg.get("approval.approval_sla_minutes", 30)))
    for it in store.items(state="PENDING_APPROVAL", limit=50):
        t = parse_iso(it["updated_at"])
        if t and now - t > sla:
            out.append(
                (
                    f"approval_sla:{it['id']}",
                    "approval",
                    f"Waiting {int((now - t).total_seconds() // 60)} min for approval: "
                    f"{(it.get('headline') or it['title'])[:90]} (id {it['id'][:12]})",
                )
            )
    out += tier1_gaps(cfg, store)
    return out


def tier1_gaps(cfg, store: Store) -> list[tuple[str, str, str]]:
    """Tier-1 calendar events released more than the SLA ago with no story."""
    now = utcnow()
    tiers = cfg.get("tiers") or {}
    types = set(tiers.get("tier1_event_types") or [])
    regions = set(tiers.get("tier1_regions") or [])
    sla = timedelta(minutes=int(cfg.get("monitoring.sla_minutes", 20)))
    rows = store.q(
        "SELECT * FROM calendar_events WHERE scheduled_at BETWEEN ? AND ?",
        (iso(now - timedelta(hours=12)), iso(now - sla)),
    )
    out = []
    for e in rows:
        if e["event_type"] not in types or e["region"] not in regions:
            continue
        day = e["scheduled_at"][:10]
        key = f"{e['event_type']}:{e['region']}"
        covered = store.one(
            "SELECT 1 AS x FROM stories WHERE event_key LIKE ? AND published_at >= ?",
            (f"{key}%:{day}", e["scheduled_at"]),
        )
        if not covered:
            held = store.one(
                "SELECT id, gate FROM items WHERE event_key LIKE ? AND state = 'HELD' LIMIT 1", (f"{key}%:{day}",)
            )
            extra = f" (a candidate is HELD: {held['gate']}, id {held['id'][:12]})" if held else ""
            out.append(
                (
                    f"tier1_sla:{e['id']}",
                    "sla",
                    f"Tier-1 SLA missed: {e['title']} ({e['region']}) released {e['scheduled_at'][11:16]} UTC, "
                    f"no story after {int(sla.total_seconds() // 60)} min{extra}",
                )
            )
    return out


def check(cfg, store: Store, notifier: Notifier, max_per_cycle: int = 5) -> list[str]:
    now = utcnow()
    cooldown = timedelta(minutes=int(cfg.get("monitoring.alert_cooldown_minutes", 60)))
    problems = _problems(cfg, store)
    active = {k for k, _, _ in problems}
    resolve = "UPDATE alerts SET resolved = 1, pending = 0 WHERE resolved = 0"
    if active:
        resolve += f" AND key NOT IN ({','.join('?' * len(active))})"
    store.conn.execute(resolve, tuple(active))
    sent = []
    for key, kind, msg in problems:
        row = store.one("SELECT * FROM alerts WHERE key = ?", (key,))
        if row is None or row["resolved"]:
            store.conn.execute(
                "INSERT INTO alerts (key, kind, message, first_ts, pending, resolved) VALUES (?, ?, ?, ?, 1, 0)"
                " ON CONFLICT(key) DO UPDATE SET message = excluded.message, pending = 1, resolved = 0,"
                " first_ts = excluded.first_ts, last_sent = NULL",
                (key, kind, msg, iso(now)),
            )
            row = {"last_sent": None}
        last = parse_iso(row.get("last_sent"))
        if last is None or now - last >= cooldown:
            if len(sent) >= max_per_cycle:
                continue  # stays pending; sent next cycle
            notifier.send(f"⚠ {msg}")
            store.conn.execute(
                "UPDATE alerts SET last_sent = ?, pending = 0, message = ? WHERE key = ?", (iso(now), msg, key)
            )
            sent.append(key)
    return sent
