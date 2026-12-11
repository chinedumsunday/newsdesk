"""Market pulse: notice a sharp FX move, name the currency behind it, and say which
story (if any) explains it.

Each cycle (when ``features.pulse.enabled``) the latest prices are stored. A symbol
is *flagged* when its move over ``window_seconds`` exceeds ``k_sigma`` standard
deviations of its own recent window moves and at least ``min_pips``. When
``min_pairs`` symbols are flagged together, the currency they share is the one
moving (a cross-section vote: EURUSD down + USDJPY up + GBPUSD down = USD up).

The move is recorded and sent to the desk with the best-scoring recent story
for that currency, or "no story yet" — a probable miss. Pulse never publishes on
its own; an editor decides.
"""

from __future__ import annotations

import hashlib
import logging
import math
import statistics
from bisect import bisect_right
from datetime import datetime, timedelta

from newsdesk.processing.signals import find_terms
from newsdesk.storage import Store, iso, parse_iso, utcnow

log = logging.getLogger(__name__)


def pip_size(symbol: str) -> float:
    return 0.01 if "JPY" in symbol.upper() else 0.0001


def fx_market_open(now: datetime) -> bool:
    """Spot FX trades Sunday 21:00 UTC to Friday 21:00 UTC."""
    wd = now.weekday()
    if wd == 5:
        return False
    if wd == 6:
        return now.hour >= 21
    if wd == 4:
        return now.hour < 21
    return True


def _price_at(series: list[tuple[datetime, float]], when: datetime) -> float | None:
    times = [t for t, _ in series]
    i = bisect_right(times, when)
    return series[i - 1][1] if i else None


def window_moves(series: list[tuple[datetime, float]], window: timedelta, n: int) -> list[float]:
    """Moves over consecutive, non-overlapping windows ending at the latest sample."""
    if not series:
        return []
    end = series[-1][0]
    out = []
    for k in range(1, n + 1):
        b = _price_at(series, end - window * (k - 1))
        a = _price_at(series, end - window * k)
        if a is None or b is None:
            break
        out.append(b - a)
    return out


def detect(
    symbol: str,
    series: list[tuple[datetime, float]],
    *,
    window: timedelta,
    baseline: int,
    k: float,
    min_pips: float,
    min_baseline: int = 20,
) -> dict | None:
    moves = window_moves(series, window, baseline + 1)
    if len(moves) < min_baseline + 1:
        return None  # still warming up
    current, past = moves[0], moves[1:]
    sigma = statistics.pstdev(past) or 0.0
    pips = current / pip_size(symbol)
    if abs(pips) < min_pips or sigma == 0 or abs(current) < k * sigma:
        return None
    return {"symbol": symbol, "pips": round(pips, 1), "sigma": round(abs(current) / sigma, 1)}


def implicated(flags: list[dict], min_pairs: int) -> tuple[str, str, int] | None:
    """The currency every flagged pair agrees on: (ccy, 'strengthened'|'weakened', votes)."""
    votes: dict[str, int] = {}
    for f in flags:
        sym, sign = f["symbol"].upper(), (1 if f["pips"] > 0 else -1)
        if len(sym) != 6:
            continue
        votes[sym[:3]] = votes.get(sym[:3], 0) + sign
        votes[sym[3:]] = votes.get(sym[3:], 0) - sign
    if not votes:
        return None
    ccy = max(votes, key=lambda c: abs(votes[c]))
    n = abs(votes[ccy])
    if n < min_pairs:
        return None
    return ccy, ("strengthened" if votes[ccy] > 0 else "weakened"), n


def explain(cfg, store: Store, ccy: str, when: datetime, minutes: int = 30) -> dict:
    """Score recent stories as the cause of a move in ``ccy``."""
    beat = (cfg.get("beats") or {}).get(ccy) or {}
    strong = (beat.get("institutions") or []) + (beat.get("people") or []) + (beat.get("releases") or [])
    weak = beat.get("country_terms") or []
    hi = cfg.get("keywords.high_impact") or []
    rows = store.q(
        "SELECT id, title, headline, summary, fetched_at, meta FROM items"
        " WHERE fetched_at BETWEEN ? AND ? AND state != 'DUPLICATE'",
        (iso(when - timedelta(minutes=minutes)), iso(when + timedelta(minutes=5))),
    )
    scored = []
    for r in rows:
        text = f"{r['headline'] or r['title']} {r['summary'] or ''}"
        s = 3.0 * len(find_terms(text, strong)) + 0.4 * len(find_terms(text, weak))
        if not s:
            continue
        age = max(0.0, (when - (parse_iso(r["fetched_at"]) or when)).total_seconds() / 60)
        s *= math.exp(-age / 15)
        if '"official": true' in (r["meta"] or ""):
            s *= 1.5
        if find_terms(text, hi):
            s *= 1.4
        scored.append((round(s, 2), r))
    scored.sort(key=lambda x: x[0], reverse=True)
    if not scored:
        return {"confident": False, "item": None, "score": 0}
    top = scored[0][0]
    runner = scored[1][0] if len(scored) > 1 else 0
    return {"confident": top >= 4 and top >= 1.3 * runner, "item": scored[0][1], "score": top}


def _series(store: Store, symbol: str, since: datetime) -> list[tuple[datetime, float]]:
    return [
        (parse_iso(r["ts"]), r["price"])
        for r in store.q("SELECT ts, price FROM prices WHERE symbol = ? AND ts >= ? ORDER BY ts", (symbol, iso(since)))
    ]


def record_prices(store: Store, quotes: dict[str, tuple[str, float]]) -> None:
    with store.tx() as c:
        for sym, (ts, price) in quotes.items():
            c.execute(
                "INSERT INTO prices (symbol, ts, price) VALUES (?, ?, ?) ON CONFLICT(symbol, ts) DO NOTHING",
                (sym, ts, price),
            )


def run(cfg, store: Store, notifier=None, quotes_fn=None, now: datetime | None = None) -> dict:
    p = cfg.get("features.pulse") or {}
    now = now or utcnow()
    if not p.get("enabled") or not fx_market_open(now):
        return {"skipped": True}
    symbols = p.get("symbols") or []
    if quotes_fn is None:
        from newsdesk.sources import market

        quotes_fn = lambda syms: market.quotes(p.get("provider", "yahoo"), syms)  # noqa: E731
    record_prices(store, quotes_fn(symbols))
    window = timedelta(seconds=int(p.get("window_seconds", 300)))
    baseline = int(p.get("baseline", 120))
    history = now - window * (baseline + 2)
    store.conn.execute("DELETE FROM prices WHERE ts < ?", (iso(history - window * baseline),))
    flags = [
        f
        for f in (
            detect(
                s,
                _series(store, s, history),
                window=window,
                baseline=baseline,
                k=float(p.get("k_sigma", 5)),
                min_pips=float(p.get("min_pips", 15)),
                min_baseline=int(p.get("min_baseline", 20)),
            )
            for s in symbols
        )
        if f
    ]
    hit = implicated(flags, int(p.get("min_pairs", 3))) if flags else None
    store.beat("pulse")
    if not hit:
        return {"flags": len(flags)}
    ccy, direction, votes = hit
    cool = parse_iso(store.kv_get(f"pulse:cooldown:{ccy}"))
    if cool and cool > now:
        return {"flags": len(flags), "cooldown": ccy}
    store.kv_set(f"pulse:cooldown:{ccy}", iso(now + timedelta(seconds=int(p.get("cooldown_seconds", 900)))))
    why = explain(cfg, store, ccy, now, int(p.get("attribution_minutes", 30)))
    item = why["item"]
    iid = hashlib.sha1(f"{ccy}|{iso(now)}".encode()).hexdigest()[:16]
    syms = ", ".join(f"{f['symbol']} {f['pips']:+} pips ({f['sigma']}σ)" for f in flags)
    status = "attributed" if why["confident"] else ("possible" if item else "unexplained")
    store.conn.execute(
        "INSERT INTO market_moves (id, ts, currency, direction, symbols, detail, item_id, status)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (iid, iso(now), ccy, direction, syms, f"{votes} pairs agree", item["id"] if item else None, status),
    )
    if item and why["confident"]:
        cause = f"Likely driver: {item['headline'] or item['title']} ({item['id'][:8]})"
    elif item:
        cause = f"Possible driver (low confidence): {item['headline'] or item['title']} ({item['id'][:8]})"
    else:
        cause = "No story explains it yet — check the wires; this may be a miss."
    msg = f"Market pulse: {ccy} {direction} — {syms}.\n{cause}"
    log.info(msg)
    if notifier:
        notifier.send(msg)
    return {"flags": len(flags), "move": iid, "currency": ccy, "status": status}
