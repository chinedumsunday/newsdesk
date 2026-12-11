"""Release racer: fetch an official print from the agency at release time.

For each calendar event that matches a configured race and is due (from one minute
before release to ``window_minutes`` after), the race's adapter asks the agency
for the figure. When the agency has published the *expected period* — never an
older print still on the feed — the adapter returns the story, and the racer adds
it as an ordinary item from an official source. It then goes through every gate
(figure checks, calendar verification, tiering, approval) like any other item.

    features:
      racer:
        enabled: true
        window_minutes: 20
        races:
          - {event_type: cpi, region: US, adapter: bls, series: cpi}
          - {event_type: nfp, region: US, adapter: bls, series: nfp}

Add an adapter with ``@adapter("name")``: a function ``(race, event, fetch) ->
dict | None`` returning ``{"title", "summary", "url"}`` or None if not out yet.
"""

from __future__ import annotations

import hashlib
import logging
import os
from collections.abc import Callable
from datetime import datetime, timedelta

from newsdesk import net
from newsdesk.storage import Store, iso, parse_iso, utcnow

log = logging.getLogger(__name__)

ADAPTERS: dict[str, Callable] = {}


def adapter(name: str):
    def deco(fn):
        ADAPTERS[name] = fn
        return fn

    return deco


# ── BLS ─────────────────────────────────────────────────────────────────────
BLS_URL = "https://api.bls.gov/publicAPI/v2/timeseries/data/"
BLS_SERIES = {
    "cpi": {"sa": "CUSR0000SA0", "nsa": "CUUR0000SA0", "label": "US CPI"},
    "ppi": {"sa": "WPSFD4", "nsa": None, "label": "US PPI (final demand)"},
    "nfp": {"sa": "CES0000000001", "nsa": "LNS14000000", "label": "US Nonfarm Payrolls"},
}


def bls_fetch(series_ids: list[str], year: int) -> dict[str, list[dict]]:
    """seriesID → observations, newest first. BLS_API_KEY (optional) raises the daily cap."""
    payload = {"seriesid": series_ids, "startyear": str(year - 1), "endyear": str(year)}
    if os.environ.get("BLS_API_KEY"):
        payload["registrationkey"] = os.environ["BLS_API_KEY"]
    data = net.request("POST", BLS_URL, json=payload, timeout=20, rate_per_minute=20).json()
    if data.get("status") != "REQUEST_SUCCEEDED":
        raise RuntimeError(f"BLS status {data.get('status')}: {data.get('message')}")
    return {s["seriesID"]: s.get("data", []) for s in data.get("Results", {}).get("series", [])}


def expected_period(release: datetime) -> tuple[str, str, str]:
    """A monthly print released in month M covers M-1: (year, BLS period code such as "M" + month, label such as "June 2026")."""
    prev = release.replace(day=1) - timedelta(days=1)
    return str(prev.year), f"M{prev.month:02d}", prev.strftime("%B %Y")


def num(v) -> float | None:
    """BLS writes '-' for a value it has not got; that is missing, not an error."""
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


def pct(cur, prev) -> float | None:
    if cur is None or prev in (None, 0):
        return None
    return round((cur / prev - 1) * 100, 1)


@adapter("bls")
def bls_adapter(race: dict, event: dict, fetch=bls_fetch) -> dict | None:
    spec = BLS_SERIES[race.get("series") or event["event_type"]]
    release = parse_iso(event["scheduled_at"])
    want_year, want_period, label = expected_period(release)
    ids = [spec["sa"]] + ([spec["nsa"]] if spec["nsa"] else [])
    obs = fetch(ids, release.year)
    sa = obs.get(spec["sa"], [])
    if not sa or sa[0]["year"] != want_year or sa[0]["period"] != want_period:
        return None  # not out yet (or still last month's)
    if spec["label"].endswith("Payrolls"):
        a, b = num(sa[0]["value"]), num(sa[1]["value"]) if len(sa) > 1 else None
        jobs = a - b if a is not None and b is not None else None
        un = obs.get(spec["nsa"], [])
        u = un[0]["value"] if un and un[0]["period"] == want_period and un[0]["year"] == want_year else None
        if jobs is None:
            return None
        title = f"US Nonfarm Payrolls ({label}): {jobs:+,.0f}K jobs" + (f", unemployment {u}%" if u else "")
        summary = (
            f"The US economy added {jobs:+,.0f}K nonfarm jobs in {label}"
            + (f"; the unemployment rate is {u}%" if u else "")
            + ". Source: BLS Employment Situation."
        )
    else:
        mm = pct(num(sa[0]["value"]), num(sa[1]["value"])) if len(sa) > 1 else None
        yy = None
        nsa = obs.get(spec["nsa"], []) if spec["nsa"] else []
        cur = next((o for o in nsa if o["period"] == want_period and o["year"] == want_year), None)
        ago = next((o for o in nsa if o["period"] == want_period and o["year"] == str(int(want_year) - 1)), None)
        if cur and ago:
            yy = pct(num(cur["value"]), num(ago["value"]))
        parts = [f"{mm:+.1f}% m/m"] if mm is not None else []
        parts += [f"{yy:+.1f}% y/y"] if yy is not None else []
        if not parts:
            return None
        title = f"{spec['label']} ({label}): {', '.join(parts)}"
        summary = (
            f"{spec['label']} for {label} printed {', '.join(parts)} (index {sa[0]['value']}). "
            "Source: US Bureau of Labor Statistics."
        )
    return {"title": title, "summary": summary, "url": f"https://data.bls.gov/timeseries/{spec['sa']}"}


# ── racer loop ───────────────────────────────────────────────────────────────
def race_key(race: dict, event: dict) -> str:
    return f"{race.get('adapter')}:{event['event_type']}:{event['region']}:{event['scheduled_at'][:16]}"


def due_races(cfg, store: Store, now: datetime) -> list[tuple[dict, dict]]:
    r = cfg.get("features.racer") or {}
    win = timedelta(minutes=int(r.get("window_minutes", 20)))
    rows = store.q(
        "SELECT * FROM calendar_events WHERE scheduled_at BETWEEN ? AND ?",
        (iso(now - win), iso(now + timedelta(minutes=1))),
    )
    out, seen = [], set()
    for race in r.get("races") or []:
        for e in rows:
            if e["event_type"] != race.get("event_type") or e["region"] != race.get("region", e["region"]):
                continue
            key = race_key(race, e)
            if key in seen or store.one("SELECT 1 AS x FROM races WHERE key = ? AND state = 'done'", (key,)):
                continue
            seen.add(key)
            out.append((race, e))
    return out


def run(cfg, store: Store, now: datetime | None = None, fetchers: dict | None = None) -> dict:
    r = cfg.get("features.racer") or {}
    if not r.get("enabled"):
        return {"skipped": True}
    now = now or utcnow()
    stats = {"due": 0, "emitted": 0, "errors": 0}
    for race, event in due_races(cfg, store, now):
        stats["due"] += 1
        key = race_key(race, event)
        fn = ADAPTERS.get(race.get("adapter", ""))
        if fn is None:
            log.error("race %s: no adapter %r", key, race.get("adapter"))
            stats["errors"] += 1
            continue
        try:
            kw = {"fetch": fetchers[race["adapter"]]} if fetchers and race["adapter"] in fetchers else {}
            got = fn(race, event, **kw)
        except Exception as e:  # noqa: BLE001 - one agency failing never stops the others
            log.warning("race %s failed: %s", key, e)
            store.conn.execute(
                "INSERT INTO races (key, state, ts, detail) VALUES (?, 'error', ?, ?)"
                " ON CONFLICT(key) DO UPDATE SET ts = excluded.ts, detail = excluded.detail",
                (key, iso(now), f"{type(e).__name__}: {e}"[:300]),
            )
            stats["errors"] += 1
            continue
        if not got:
            continue
        iid = "race-" + hashlib.sha1(key.encode()).hexdigest()[:16]
        store.insert_item(
            {
                "id": iid,
                "source": f"Release racer ({race['adapter']})",
                "source_type": "racer",
                "url": got.get("url", ""),
                "title": got["title"],
                "summary": got.get("summary", ""),
                "published_at": iso(now),
                "meta": {
                    "source_region": event["region"],
                    "official": True,
                    "source_category": "data",
                    "lane": "",
                    "race": key,
                    "calendar_event": event["id"],
                },
            }
        )
        store.conn.execute(
            "INSERT INTO races (key, state, ts, item_id) VALUES (?, 'done', ?, ?)"
            " ON CONFLICT(key) DO UPDATE SET state = 'done', ts = excluded.ts,"
            " item_id = excluded.item_id",
            (key, iso(now), iid),
        )
        stats["emitted"] += 1
        log.info("race %s: %s", key, got["title"])
    store.beat("racer")
    return stats
