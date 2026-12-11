"""Relevance signals. Terms match on word boundaries only, so "eur" never matches
"Europe" and "oil" never matches "turmoil"."""

from __future__ import annotations

import re
from functools import lru_cache

_DATA_PRINT = re.compile(
    r"\b(actual|act\.?)\b[^.]{0,80}\b(forecast|fcst|est\.?|estimate|expected|exp\.?|consensus|prev\.?|previous|prior)\b"
    r"|\b(vs\.?|versus)\s+(est\.?|exp\.?|forecast|consensus|expected)\b"
    r"|\bprev(?:ious)?\.?\s*:?\s*-?\d",
    re.I,
)


@lru_cache(maxsize=4096)
def _pattern(term: str) -> re.Pattern:
    return re.compile(rf"(?<![\w-]){re.escape(term.lower())}(?![\w-])")


def find_terms(text: str, terms) -> list[str]:
    t = (text or "").lower()
    return [term for term in terms or () if term and _pattern(str(term)).search(t)]


def is_data_print(text: str) -> bool:
    return bool(_DATA_PRINT.search(text or ""))


def relevance_signals(item: dict, cfg) -> list[str]:
    """Why this item deserves a look. Empty list = no signal at all."""
    text = f"{item.get('title', '')} {item.get('summary', '')}"
    meta = item.get("meta") or {}
    out = []
    if meta.get("official"):
        out.append("official source")
    if meta.get("lane"):
        out.append(f"lane:{meta['lane']}")
    if is_data_print(text):
        out.append("data print")
    for key, label in (
        ("keywords.high_impact", "keyword"),
        ("keywords.fiscal", "fiscal"),
        ("relevance.landmark_entities", "landmark"),
        ("relevance.supply_chokepoints", "chokepoint"),
        ("relevance.supply_producers", "producer"),
    ):
        hits = find_terms(text, cfg.get(key) or [])
        if hits:
            out.append(f"{label}:{hits[0]}")
    names = [e["surname"] for e in cfg.get("entities") or [] if e.get("surname")]
    hits = find_terms(text, names)
    if hits:
        out.append(f"official:{hits[0]}")
    return out
