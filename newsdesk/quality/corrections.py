"""Entity + date + figure correction (after the LLM, before validators).

Deterministic text fixes. Each change is recorded as a decision note naming the
correction, so ``newsdesk inspect`` shows what was rewritten and why:

- private payroll estimates relabelled (never presented as the official report)
- comparisons against the revised prior; "holds" only when the figure did not move
- direction verbs that agree with the from → to figures; the source's reference month
- first names and years the source never gave; notes about the source itself
- causal clauses and market-impact claims the source never made
- entity aliases → canonical names; relative dates → the weekday they refer to
"""

from __future__ import annotations

import re
from datetime import timedelta

from newsdesk.processing.timeparse import parse_time
from newsdesk.quality import figures

_STOP = {
    "the",
    "a",
    "an",
    "of",
    "and",
    "or",
    "to",
    "in",
    "on",
    "for",
    "its",
    "their",
    "with",
    "as",
    "amid",
    "due",
    "because",
    "driven",
    "by",
    "back",
    "fuelled",
    "fueled",
    "after",
    "that",
    "this",
    "which",
    "while",
    "more",
    "less",
    "over",
    "from",
}

_CAUSAL = re.compile(r",?\s+\b(amid|due to|because of|driven by|on the back of|fuel+ed by|as)\s+([^,.;:]{6,90})", re.I)

# generic market-impact closers the source did not say.
_IMPACT_BOILERPLATE = re.compile(
    r"\b(faces?|facing) (upside|downside|renewed|further) pressure\b|"
    r"\b(could|may|might|is likely to|are likely to) (weigh on|support|underpin|pressure|lift|boost)\b|"
    r"\btraders (will )?(watch|eye|look to)\b|\bmarkets? (have|has) (already )?priced\b|"
    r"\bspillover\b|\bpriced as (structural|transitory)\b|\bkeeps? (the )?(focus|spotlight) on\b",
    re.I,
)

_WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _content_words(s: str) -> list[str]:
    return [w for w in re.findall(r"[a-z]{4,}", s.lower()) if w not in _STOP]


def strip_unsourced_causes(text: str, source: str) -> tuple[str, list[str]]:
    """drop a causal clause whose content words are mostly absent from the source."""
    src = source.lower()
    removed = []

    def sub(m):
        words = _content_words(m.group(2))
        if len(words) < 2:
            return m.group(0)
        missing = [w for w in words if w not in src and w.rstrip("s") not in src]
        if len(missing) / len(words) >= 0.6:
            removed.append(m.group(0).strip(" ,"))
            return ""
        return m.group(0)

    return _CAUSAL.sub(sub, text), removed


def strip_impact_boilerplate(summary: str, source: str, has_measured_reaction: bool) -> tuple[str, list[str]]:
    """remove closing sentences asserting a market effect the source never stated."""
    if has_measured_reaction:
        return summary, []
    src = source.lower()
    kept, removed = [], []
    for sent in re.split(r"(?<=[.!?])\s+", summary.strip()):
        m = _IMPACT_BOILERPLATE.search(sent)
        if m and m.group(0).lower() not in src:
            removed.append(sent)
        else:
            kept.append(sent)
    if not kept:
        return summary, []
    return " ".join(kept), removed


def canonicalise_entities(text: str, entities: list[dict]) -> tuple[str, list[str]]:
    changes = []
    for e in entities or []:
        for alias in e.get("aliases") or []:
            rx = re.compile(rf"(?<![\w-]){re.escape(alias)}(?![\w-])")
            if rx.search(text):
                text = rx.sub(e["canonical"] if " " in alias else e["surname"], text)
                changes.append(f"{alias} → {e['canonical'] if ' ' in alias else e['surname']}")
    return text, changes


def resolve_relative_dates(text: str, published) -> tuple[str, list[str]]:
    pub = parse_time(published)
    if not pub:
        return text, []
    changes = []
    for word, delta in (("yesterday", -1), ("today", 0), ("tomorrow", 1)):
        rx = re.compile(rf"\b{word}\b", re.I)
        if rx.search(text):
            day = _WEEKDAYS[(pub + timedelta(days=delta)).weekday()]
            text = rx.sub(f"on {day}", text)
            changes.append(f"{word} → on {day}")
    return text, changes


def correct(item: dict, cfg) -> tuple[dict, list[tuple[str, str]]]:
    """Return (fields to update, [(rule, description)])."""
    source = f"{item.get('title') or ''} {item.get('summary') or ''}"
    meta = dict(item.get("meta") or {})
    res = {
        "headline": item.get("headline") or item.get("title") or "",
        "summary": item.get("body") or "",
        "market_impact": bool(item.get("market_impact")),
        "impact_level": (meta.get("llm") or {}).get("impact_level"),
    }
    before = dict(res)
    notes: list[tuple[str, str]] = []
    token = figures.REFERENCE_TIME.set(parse_time(item.get("published_at")))
    try:
        res = figures.check_figures(res, {"title": item.get("title") or "", "summary": item.get("summary") or ""})
    finally:
        figures.REFERENCE_TIME.reset(token)
    if res["headline"] != before["headline"]:
        notes.append(("figures", f"headline {before['headline']!r} → {res['headline']!r}"))
    if res["summary"] != before["summary"]:
        notes.append(("summary", "summary corrected (names, years or source disclaimers)"))
    for flag, rule in (("preview_as_result", "preview_check"), ("off_source", "source_figures")):
        if res.get(flag):
            meta[flag] = True
            notes.append((rule, f"flagged {flag}"))

    head, rm = strip_unsourced_causes(res["headline"], source)
    summ, rm2 = strip_unsourced_causes(res["summary"], source)
    if rm or rm2:
        notes.append(("unsourced_cause", "removed unsourced cause: " + "; ".join(rm + rm2)))
    measured = "measured reaction" in (meta.get("prompt_context") or "").lower()
    summ, rm3 = strip_impact_boilerplate(summ, source, measured)
    if rm3:
        notes.append(("impact_claim", "removed market-impact claim not in source: " + " | ".join(rm3)))
    ents = cfg.get("entities") or []
    head, c1 = canonicalise_entities(head, ents)
    summ, c2 = canonicalise_entities(summ, ents)
    if c1 or c2:
        notes.append(("entities", ", ".join(c1 + c2)))
    summ, c3 = resolve_relative_dates(summ, item.get("published_at"))
    if c3:
        notes.append(("dates", ", ".join(c3)))
    head = re.sub(r"\s{2,}", " ", head).strip(" ,;")
    summ = re.sub(r"\s{2,}", " ", summ).strip()
    fields = {"headline": head, "body": summ, "market_impact": bool(res.get("market_impact")), "meta": meta}
    return fields, notes
