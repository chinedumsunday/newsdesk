"""Currency tags from what the text actually names ."""

from __future__ import annotations

import re

from newsdesk.processing.signals import find_terms

CURRENCY_WORDS = {
    "USD": [
        "united states",
        "american",
        "fed",
        "federal reserve",
        "fomc",
        "treasury",
        "dollar",
        "nonfarm",
        "payrolls",
        "wall street",
        "washington",
    ],
    "EUR": [
        "eurozone",
        "euro zone",
        "euro area",
        "ecb",
        "european central bank",
        "euro",
        "germany",
        "german",
        "france",
        "french",
        "italy",
        "italian",
        "spain",
        "spanish",
        "bund",
        "bunds",
    ],
    "GBP": ["britain", "british", "bank of england", "boe", "sterling", "pound", "gilt", "gilts", "ons"],
    "JPY": ["japan", "japanese", "bank of japan", "boj", "yen", "jgb", "jgbs", "tokyo"],
    "CAD": ["canada", "canadian", "bank of canada", "boc", "loonie", "ottawa"],
    "AUD": ["australia", "australian", "rba", "reserve bank of australia", "aussie"],
    "NZD": ["new zealand", "rbnz", "reserve bank of new zealand", "kiwi"],
    "CHF": ["switzerland", "swiss", "snb", "swiss national bank", "franc"],
    "CNY": ["china", "chinese", "pboc", "people's bank of china", "yuan", "renminbi", "beijing"],
}
_PAIR = re.compile(r"\b([A-Z]{3})\s*/\s*([A-Z]{3})\b")
# Upper-case only: the pronoun "us" must not tag USD.
_CASED = {"USD": re.compile(r"\b(US|U\.S\.)(?=[\s,.;:'’-]|$)"), "GBP": re.compile(r"\b(UK|U\.K\.)(?=[\s,.;:'’-]|$)")}


def tags_for(text: str, llm_pairs: list[str], valid: list[str], topic_map: dict | None = None) -> list[str]:
    found: list[str] = []
    for p in llm_pairs or []:
        for code in _PAIR.findall(str(p).upper()):
            found.extend(code)
    for a, b in _PAIR.findall(text or ""):
        found.extend((a, b))
    for code, rx in _CASED.items():
        if rx.search(text or ""):
            found.append(code)
    for code, words in CURRENCY_WORDS.items():
        if find_terms(text, words):
            found.append(code)
    for term, codes in (topic_map or {}).items():
        if find_terms(text, [term]):
            found.extend(codes)
    seen, out = set(), []
    for c in found:
        c = c.upper()
        if c in valid and c not in seen:
            seen.add(c)
            out.append(c)
    return out
