"""Validators. Each returns a list of (gate, reason); an empty list means pass.

Run in the order the pipeline specifies — tags, category, calendar, boilerplate /
integrity, value — and ALL of them run, so a held story shows every reason, not
just the first.
"""

from __future__ import annotations

import re
from datetime import timedelta

from newsdesk.processing.signals import find_terms
from newsdesk.processing.timeparse import parse_time
from newsdesk.quality import classify, figures

Result = list[tuple[str, str]]

# ── tags ─────────────────────────────────────────────────────────────────────


def check_tags(item: dict, cfg, ctx: dict) -> Result:
    valid = set(cfg.get("tags.valid") or [])
    tags = item.get("tags") or []
    if not tags:
        return [("no_tag", "no currency could be tagged from what the story names (no default tags)")]
    bad = [t for t in tags if t not in valid]
    return [("invalid_tag", f"tags not in tags.valid: {bad}")] if bad else []


# ── category ─────────────────────────────────────────────────────────────────


def category_fits(name: str, rule: dict, item: dict) -> bool:
    if item.get("klass") not in (rule.get("classes") or []):
        return False
    need = rule.get("require_any") or []
    text = f"{item.get('headline', '')} {item.get('body', '')}"
    return not need or bool(find_terms(text, need))


def choose_category(item: dict, cfg) -> str | None:
    cats = cfg.get("categories") or {}
    want = item.get("category") or ""
    lane = (item.get("meta") or {}).get("lane") or ""
    if lane and any(r.get("lane") == lane for r in cats.values()):
        # A lane source (e.g. an analysis site) feeds only its lane's categories: its news
        # commentary is not a primary report and must not be posted as Breaking.
        cats = {n: r for n, r in cats.items() if r.get("lane") == lane}
    if want in cats and category_fits(want, cats[want], item):
        return want
    for name, rule in cats.items():
        if rule.get("lane") and rule["lane"] != lane:
            continue
        if category_fits(name, rule, item):
            return name
    return None


def check_category(item: dict, cfg, ctx: dict) -> Result:
    if not cfg.get("categories"):
        return []
    cat = choose_category(item, cfg)
    lane = (item.get("meta") or {}).get("lane") or ""
    if cat is None and lane:
        return [
            (
                "category_mismatch",
                f"from a '{lane}' lane source, which feeds only its lane's category; "
                f"a {item.get('klass')} item from it is commentary, not a primary report",
            )
        ]
    if cat is None:
        return [
            (
                "category_mismatch",
                f"no category accepts a {item.get('klass')} item with this content "
                f"(model suggested {item.get('category') or 'none'!r})",
            )
        ]
    ctx["category"] = cat
    return []


# ── calendar verification ────────────────────────────────────────────────────

_NUM = re.compile(r"-?\d+(?:[.,]\d+)*")


def _nums(s: str) -> set[str]:
    out = set()
    for tok in _NUM.findall(s or ""):
        t = tok.replace(",", "")
        try:
            out.add(f"{float(t):g}")
        except ValueError:
            pass
    return out


def region_of(item: dict) -> str:
    ek = item.get("event_key") or ""
    if ek.count(":") >= 2:
        return ek.split(":")[1].split("-")[0]
    return ""


def check_calendar(item: dict, cfg, ctx: dict, store=None) -> Result:
    meta = item.get("meta") or {}
    if item.get("klass") not in (cfg.get("calendar.verify_classes") or ["data-release"]):
        return []
    head = item.get("headline") or ""
    if meta.get("official") or not (figures._INDICATOR.search(head) and re.search(r"\d", head)):
        return []
    if store is None:
        return []
    if not store.one("SELECT 1 AS x FROM calendar_events LIMIT 1"):
        return [("calendar_unverified", "no economic calendar loaded, so the release cannot be verified")]
    ek = item.get("event_key") or ""
    etype = ek.split(":")[0] if ek else ""
    region = region_of(item)
    pub = parse_time(item.get("published_at"))
    if not (etype and region and pub):
        return [("calendar_unverified", "could not tell which scheduled release this reports")]
    win = timedelta(minutes=int(cfg.get("calendar.match_window_minutes", 180)))
    rows = store.q(
        "SELECT * FROM calendar_events WHERE event_type = ? AND region = ?"
        " AND scheduled_at BETWEEN ? AND ? ORDER BY scheduled_at",
        (etype, region, (pub - win).isoformat(timespec="seconds"), (pub + win).isoformat(timespec="seconds")),
    )
    if not rows:
        return [
            ("calendar_unverified", f"no {etype} release for {region} on the calendar near {pub:%Y-%m-%d %H:%M} UTC")
        ]
    tol = timedelta(minutes=int(cfg.get("calendar.release_tolerance_minutes", 2)))
    released = [r for r in rows if parse_time(r["scheduled_at"]) <= pub + tol]
    if not released:
        nxt = rows[0]
        return [
            (
                "before_release",
                f"reports a result for {nxt['title']!r} scheduled {nxt['scheduled_at']}, before it was released",
            )
        ]
    ev = released[-1]
    ctx["calendar_event"] = ev["id"]
    if ev.get("actual"):
        actual = _nums(ev["actual"])
        if actual and not (actual & _nums(head)):
            src = f"{item.get('title', '')} {item.get('summary', '')}".lower()
            if not (_nums(src) & actual):
                return [
                    (
                        "figure_mismatch",
                        f"headline figures {sorted(_nums(head))} do not include the "
                        f"released actual {ev['actual']} for {ev['title']!r}",
                    )
                ]
            return [("figure_mismatch", f"headline omits the released actual {ev['actual']}")]
    return []


# ── boilerplate / integrity ──────────────────────────────────────────────────

_AI_BOILERPLATE = re.compile(
    r"\bas an ai\b|\bi (cannot|can't|am unable to|'m unable to)\b|\blanguage model\b|"
    r"\bthe (source|article|report) (does not|doesn't|did not|gives no|provides no|offers no)\b|"
    r"\bno further (detail|details|information) (was|were) (given|provided)\b|"
    r"\bnot (specified|mentioned|provided) in the (source|article)\b|\[insert|lorem ipsum",
    re.I,
)

_PLACEHOLDER = re.compile(
    r"^\s*(press release|news release|statement|untitled|no title)\b|"
    r"^\s*\d{1,2}[./]\d{1,2}[./]\d{2,4}\b|\breleased\s*[—–-]\s*official source\b|"
    r"\b(latest )?data released\s*$|\s[—–-]\s*released\s*$",
    re.I,
)

_QUOTE = re.compile(r"[\"“”]([^\"“”]{12,300})[\"“”]")

# Live blogs and round-ups bundle several stories under one title.
_ROUNDUP = re.compile(
    r"[–—-]\s*(?:[A-Za-z]+\s+){0,2}live\s*$|\blive\s+(?:updates|blog|coverage)\b|"
    r"\bas it happened\b|\b(?:market|morning|sunrise|daily)\s+(?:commentary|wrap|briefing|bulletin)\b|"
    r"\bin focus today\b|\bwhat we know so far\b|\bthings to (?:know|watch)\b",
    re.I,
)

_FORECAST_CHANGE = re.compile(
    r"\b(revis\w*|raises?|cuts?|lowers?|lifts?|upgrades?|downgrades?)\b.*"
    r"\b(forecast|outlook|projection|call)s?\b"
    r"|\b(forecast|outlook|projection|call)s?\b.*"
    r"\b(revised|raised|cut|lowered|lifted|upgraded|downgraded|trimmed)\b",
    re.I,
)

_REGION_WORDS = {
    "eurozone": ("eurozone", "euro zone", "euro area", "euro-area", "eurostat", "ecb", "currency bloc"),
    "us": ("us", "u.s.", "united states", "american", "fed", "federal reserve", "bls", "bea", "census"),
    "uk": ("uk", "u.k.", "united kingdom", "britain", "british", "ons", "bank of england", "boe"),
    "germany": ("germany", "german", "destatis", "bundesbank"),
    "france": ("france", "french", "insee", "banque de france"),
    "japan": ("japan", "japanese", "boj", "bank of japan"),
    "canada": ("canada", "canadian", "statcan", "statistics canada", "bank of canada"),
    "australia": ("australia", "australian", "abs", "rba"),
    "china": ("china", "chinese", "nbs", "pboc"),
    "switzerland": ("switzerland", "swiss", "snb"),
    "new zealand": ("new zealand", "rbnz", "stats nz"),
}
_HEAD_REGION = {
    "eurozone": ("eurozone", "euro zone", "euro area"),
    "us": ("us", "u.s."),
    "uk": ("uk", "u.k."),
    "germany": ("germany", "german"),
    "france": ("france", "french"),
    "japan": ("japan", "japanese"),
    "canada": ("canada", "canadian"),
    "australia": ("australia", "australian"),
    "china": ("china", "chinese"),
    "switzerland": ("switzerland", "swiss"),
    "new zealand": ("new zealand",),
}

_CB_NAME = re.compile(
    r"\b(Fed|ECB|BoE|BOE|BoJ|BOJ|BoC|BOC|RBA|RBNZ|SNB|PBoC|PBOC)(?:'s|’s)?\s+"
    r"(?:(?:Vice Chair for Supervision|Vice Chair|Vice Chairman|Deputy Governor|"
    r"Governor|President|Chair|Chairman|Board Member|Executive Board member|"
    r"member|official|policymaker|economist|Chief Economist)\s+)?"
    r"((?:[A-Z][a-z]+\s+){0,2}[A-Z][a-z]{2,})\b"
)
_NOT_NAMES = {
    "Governor",
    "President",
    "Chair",
    "Chairman",
    "Minutes",
    "Rate",
    "Rates",
    "Decision",
    "Holds",
    "Raises",
    "Cuts",
    "Keeps",
    "Leaves",
    "Says",
    "Signals",
    "Sees",
    "Warns",
    "Policy",
    "Meeting",
    "Statement",
    "Survey",
    "Officials",
    "Members",
    "Board",
    "Bank",
    "Speech",
    "Balance",
    "Data",
    "Report",
    "Review",
    "Staff",
    "Paper",
    "Index",
    "Expected",
    "Remains",
    "Maintains",
    "Lifts",
    "Lowers",
    "Hikes",
    "Ends",
    "Begins",
    "Will",
    "May",
    "Could",
    "Should",
    "Vice",
    "Supervision",
    "Is",
    "Has",
    "Would",
    "Sets",
    "Chief",
    "Economist",
    "Deposit",
    "Facility",
    "Interest",
    "Inflation",
    "Official",
    "Said",
    "Speaks",
    "Testifies",
    "Urges",
    "Calls",
    "Backs",
    "Repeats",
    "Reiterates",
    "Sticks",
    "Stays",
    "Not",
    "No",
    "Working",
    "Research",
    "Bulletin",
    "Economic",
    "Blog",
    "Press",
    "Release",
    "Annual",
    "Monthly",
    "Financial",
    "Stability",
    "Account",
    "Accounts",
    "Opinion",
    "Publication",
    "Supervisory",
    "Banking",
    "Watchers",
    "Sources",
    "Source",
    "Insiders",
    "Hawks",
    "Doves",
}

_PRIVATE_BANKS = (
    "goldman",
    "morgan stanley",
    "jpmorgan",
    "jp morgan",
    "ing",
    "ubs",
    "barclays",
    "citi",
    "citigroup",
    "hsbc",
    "nomura",
    "deutsche bank",
    "bnp",
    "societe generale",
    "socgen",
    "commerzbank",
    "wells fargo",
    "bofa",
    "bank of america",
    "rabobank",
    "mufg",
    "natwest",
    "standard chartered",
    "capital economics",
    "oxford economics",
)


def _norm_ws(s: str) -> str:
    return re.sub(r"[\s’'`]+", " ", (s or "").lower()).strip()


def _source(item: dict) -> str:
    return f"{item.get('title') or ''} {item.get('summary') or ''}"


def figure_tokens(s: str) -> set[str]:
    """Figures in a headline as comparable strings, with K/M/bn expanded."""
    out = set()
    for m in re.finditer(r"(-?\d[\d,]*(?:\.\d+)?)\s*(k|m|bn|b|thousand|million|billion)?\b", s or "", re.I):
        raw, unit = m.group(1).replace(",", ""), (m.group(2) or "").lower()
        try:
            v = float(raw)
        except ValueError:
            continue
        out.add(f"{v:g}")
        mult = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "bn": 1e9, "b": 1e9, "billion": 1e9}.get(unit)
        if mult:
            out.add(f"{v * mult:g}")
    return out


def unsourced_figures(head: str, source: str) -> list[str]:
    """numbers in the headline that the source does not contain (years ignored)."""
    src = figure_tokens(source)
    missing = []
    for m in re.finditer(r"-?\d[\d,]*(?:\.\d+)?\s*(?:k|m|bn|b)?\b", head or "", re.I):
        tok = m.group(0).strip()
        digits = tok.replace(",", "")
        if re.fullmatch(r"(19|20)\d\d", digits):
            continue
        if not (figure_tokens(tok) & src):
            missing.append(tok)
    return missing


def check_integrity(item: dict, cfg, ctx: dict) -> Result:
    out: Result = []
    meta = item.get("meta") or {}
    head = item.get("headline") or ""
    body = item.get("body") or ""
    src = _source(item)
    srcn = _norm_ws(src)
    if meta.get("preview_as_result") or classify.states_expectation_as_fact(
        head, item.get("title", ""), item.get("summary", "")
    ):
        out.append(("preview_as_result", "the source looks ahead to this release; it reports no result"))
    if meta.get("off_source"):
        out.append(("off_source", "the headline shares nothing with its source"))
    bad = classify.contradicts_source(head, item.get("title", ""))
    if bad:
        out.append(("contradicts_source", bad))
    missing = unsourced_figures(head, src)
    if missing:
        out.append(("unsourced_figure", f"figures not in the source: {missing}"))
    for q in _QUOTE.findall(f"{head} {body}"):
        if _norm_ws(q) not in srcn:
            out.append(("unverified_quote", f"quoted text not found in the source: “{q[:80]}”"))
    if _PLACEHOLDER.search(head):
        out.append(("placeholder_title", f"not a headline: {head[:80]!r}"))
    if _ROUNDUP.search(item.get("title", "")) or _ROUNDUP.search(head):
        out.append(("roundup", "a live blog or round-up of several stories, not one development"))
    notice = classify.is_not_a_release(head) or classify.is_not_a_release(item.get("title", ""))
    if notice:
        out.append(("not_news", notice))
    if _FORECAST_CHANGE.search(head):
        banks = find_terms(src, list(_PRIVATE_BANKS) + list(cfg.get("quality.forecasters") or []))
        if banks and not find_terms(head, banks):
            out.append(
                (
                    "unattributed_forecast",
                    f"a forecast change by {banks[0]} is presented without saying it is {banks[0]}'s call",
                )
            )
    segs = [s for s in re.split(r"\s*;\s*|\s+[—–]\s+", head) if s]
    if len(segs) >= 2 and sum(bool(figures._INDICATOR.search(s) and re.search(r"\d", s)) for s in segs) >= 2:
        out.append(("two_events", "the headline joins two separate releases"))
    head_l = f" {head.lower()} "
    for region, words in _HEAD_REGION.items():
        if any(re.search(rf"(?<![\w-]){re.escape(w)}(?![\w-])", head_l) for w in words):
            if not find_terms(src, _REGION_WORDS[region]) and not re.search(rf"\b{re.escape(region.upper())}\b", src):
                out.append(("region_not_in_source", f"the headline names {region} but the source does not"))
    quals = [q for qs in (cfg.get("quality.series_qualifiers") or {}).values() for q in qs]
    if quals and re.search(r"\b(unemployment|jobless|claimant)\b", head, re.I):
        in_src = find_terms(src, quals)
        if in_src and not find_terms(head, quals):
            out.append(("series_unnamed", f"the source reports {in_src[0]!r}; the headline must name the series"))
    context = (meta.get("prompt_context") or "").lower()
    if context:
        words = re.findall(r"[a-z0-9%.']+", body.lower())
        for i in range(len(words) - 7):
            if " ".join(words[i : i + 8]) in re.sub(r"\s+", " ", context):
                out.append(("context_leak", "the summary copies the background context"))
                break
    known = {e["surname"] for e in cfg.get("entities") or [] if e.get("surname")}
    for m in _CB_NAME.finditer(f"{head} {body}"):
        words = []
        for w in m.group(2).split():  # the name ends at the first non-name word ("Doe Says")
            if w in _NOT_NAMES:
                break
            words.append(w)
        name = " ".join(words)
        if words and not known.intersection(words):
            out.append(
                (
                    "unknown_cb_official",
                    f"{m.group(1)} {name} is not in the entity dictionary (config.yaml entities:); "
                    "check the name, then add it or approve",
                )
            )
    patterns = [_AI_BOILERPLATE] + [re.compile(p, re.I) for p in cfg.get("quality.boilerplate_patterns") or []]
    for rx in patterns:
        m = rx.search(f"{head} {body}")
        if m:
            out.append(("boilerplate", f"model boilerplate in the copy: {m.group(0)!r}"))
            break
    return out


# ── value / relevance ────────────────────────────────────────────────────────


def check_value(item: dict, cfg, ctx: dict, faded=None) -> Result:
    meta = item.get("meta") or {}
    placement, klass = item.get("placement"), item.get("klass")
    signals = meta.get("signals") or []
    landmark = any(s.startswith(("landmark", "chokepoint", "producer")) for s in signals)
    cats = cfg.get("categories") or {}
    cat = ctx.get("category")
    if placement == "drop":
        return [("irrelevant", meta.get("classify_reason") or "not news for this desk")]
    if placement == "hold" and not (
        cat and klass in (cats.get(cat, {}).get("classes") or []) and cats.get(cat, {}).get("lane")
    ):
        return [("low_value", f"{klass}: {meta.get('classify_reason', '')} — not a news story")]
    if placement == "update" and not item.get("is_update"):
        return [("update_without_story", f"{klass} belongs on an event page and none exists yet")]
    if (
        placement == "story"
        and not item.get("market_impact")
        and not landmark
        and not meta.get("official")
        and klass not in ("data-release",)
    ):
        return [("not_market_moving", "the model rated it not market-moving and no rule overrides that")]
    if faded:
        term = faded.matches(item.get("headline") or "") or faded.matches(item.get("title") or "")
        if term and klass not in ("data-release",) and not landmark:
            return [("faded_theme", f"the desk marked {term!r} as faded")]
    return []
