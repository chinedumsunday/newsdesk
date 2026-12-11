"""Macro chain: where a story sits in the labour → inflation → policy → markets
chain for its currency, and what came before it.

``context_for`` gives the LLM a short brief ("what led here, what it must answer,
what is due next") so a CPI story is written knowing last week's payrolls and the
next decision date. ``narrate`` prints the chain per beat for an editor; a stage
with nothing on record is a blind spot.

The brief only cites stories already published and calendar rows already stored;
the model is told to use it as background, never as a source of figures.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from newsdesk.features import beats as beats_mod
from newsdesk.processing.signals import find_terms
from newsdesk.storage import Store, iso, parse_iso, utcnow

STAGES: list[tuple[str, list[str], list[str]]] = [
    (
        "labour",
        ["employment", "jobless-claims", "nfp"],
        [
            "employment",
            "unemployment",
            "jobless",
            "payroll",
            "payrolls",
            "claimant",
            "vacancies",
            "labour market",
            "labor market",
            "jobs",
        ],
    ),
    (
        "wages",
        [],
        [
            "wage",
            "wages",
            "earnings growth",
            "average earnings",
            "employment cost",
            "pay growth",
            "labour costs",
            "unit labour",
        ],
    ),
    (
        "demand",
        ["retail-sales", "pmi", "gdp"],
        [
            "retail sales",
            "consumer spending",
            "consumption",
            "services pmi",
            "household income",
            "industrial production",
            "gdp",
        ],
    ),
    (
        "inflation",
        ["cpi", "ppi", "pce"],
        ["inflation", "cpi", "ppi", "pce", "consumer price", "producer price", "price index", "deflator"],
    ),
    ("expectations", ["sentiment"], ["inflation expectations", "breakeven", "consumer confidence", "sentiment"]),
    (
        "reaction",
        ["cb-speech", "minutes"],
        ["speech", "testimony", "remarks", "minutes", "press conference", "hawkish", "dovish"],
    ),
    (
        "decision",
        ["rate-decision"],
        [
            "rate decision",
            "raises rates",
            "cuts rates",
            "holds rates",
            "dot plot",
            "economic projections",
            "bank rate",
            "policy rate",
        ],
    ),
    ("markets", [], ["yields", "treasuries", "bond market", "equities", "commodities"]),
    ("spillover", [], ["brings forward", "pushes back", "house view", "now expects", "no longer expects"]),
]
STAGE_NAMES = [s[0] for s in STAGES]
STAGE_QUESTION = {
    "labour": "does this tighten or loosen the labour market?",
    "wages": "does pay growth keep services inflation sticky?",
    "demand": "is demand strong enough to hold prices up?",
    "inflation": "does this move the central bank's reaction function?",
    "expectations": "are expectations still anchored?",
    "reaction": "what has the central bank signalled it will do?",
    "decision": "how do rates, FX and bonds reprice?",
    "markets": "which other central banks now get repriced?",
    "spillover": "which scheduled release resolves this next?",
}


def stage_of(event_key: str | None, headline: str = "") -> str | None:
    etype = (event_key or "").split(":")[0]
    if etype:
        for name, types, _ in STAGES:
            if etype in types:
                return name
    for name, _, words in STAGES:
        if find_terms(headline or "", words):
            return name
    return None


def _published(store: Store, days: float) -> list[dict]:
    return store.q(
        "SELECT s.published_at, s.event_key, i.headline, i.title, i.body FROM stories s"
        " JOIN items i ON i.id = s.item_id WHERE s.published_at >= ? ORDER BY s.published_at",
        (iso(utcnow() - timedelta(days=days)),),
    )


def chain_state(cfg, store: Store, beat: str, days: float = 42) -> dict[str, dict | None]:
    state: dict[str, dict | None] = {s: None for s in STAGE_NAMES}
    for r in _published(store, days):
        head = r["headline"] or r["title"]
        if beats_mod.beat_for(f"{head} {r['body'] or ''}", cfg) != beat:
            continue
        st = stage_of(r["event_key"], head)
        if st:
            state[st] = {"when": parse_iso(r["published_at"]), "headline": head}
    return state


def next_decisive(store: Store, beat: str, limit: int = 3, now: datetime | None = None) -> list[tuple]:
    rows = store.q(
        "SELECT scheduled_at, title, impact FROM calendar_events WHERE currency = ?"
        " AND scheduled_at > ? ORDER BY scheduled_at",
        (beat, iso(now or utcnow())),
    )
    return [
        (parse_iso(r["scheduled_at"]), r["title"]) for r in rows if (r["impact"] or "").title() in ("High", "Medium")
    ][:limit]


def context_for(cfg, store: Store, item: dict) -> str:
    head = item.get("headline") or item.get("title") or ""
    beat = beats_mod.beat_for(f"{head} {item.get('summary') or ''}", cfg)
    st = stage_of(item.get("event_key"), head)
    if not beat or not st:
        return ""
    days = float(cfg.get("features.macro_chain.days", 42))
    state = chain_state(cfg, store, beat, days)
    idx = STAGE_NAMES.index(st)
    now = utcnow()
    led = []
    for prev in reversed(STAGE_NAMES[:idx]):
        it = state.get(prev)
        if it:
            led.append(f"  - {prev}: {it['headline'][:80]} ({(now - it['when']).days}d ago)")
        if len(led) >= 3:
            break
    brief = [
        f"MACRO CHAIN for {beat}: this item sits at the '{st}' stage (background only; never take figures from it)."
    ]
    if led:
        brief += ["What led here:", *reversed(led)]
    brief.append(f"The question it must answer: {STAGE_QUESTION[st]}")
    if idx + 1 < len(STAGE_NAMES):
        brief.append(f"What it feeds next: {STAGE_NAMES[idx + 1]}")
    nxt = next_decisive(store, beat)
    if nxt:
        brief.append("Next decisive releases: " + "; ".join(f"{t:%d %b %H:%M} UTC {n[:40]}" for t, n in nxt))
    return "\n".join(brief)


def narrate(cfg, store: Store, beat: str, days: float = 42) -> str:
    state = chain_state(cfg, store, beat, days)
    out = [f"=== {beat}: the chain over the last {days:.0f} days"]
    for st in STAGE_NAMES:
        it = state[st]
        out.append(
            f"  {st:<12} {it['when']:%d %b}  {it['headline'][:64]}"
            if it
            else f"  {st:<12} --      nothing on record   <-- blind spot"
        )
    nxt = next_decisive(store, beat)
    if nxt:
        out.append("  next decisive: " + "; ".join(f"{t:%d %b %H:%M} {n[:30]}" for t, n in nxt))
    return "\n".join(out)
