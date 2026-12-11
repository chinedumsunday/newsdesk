import contextvars
import logging
import re
from datetime import UTC, datetime

logger = logging.getLogger(__name__)
REFERENCE_TIME: contextvars.ContextVar = contextvars.ContextVar("REFERENCE_TIME", default=None)


def _ref_now() -> datetime:
    t = REFERENCE_TIME.get()
    return t if t is not None else datetime.now(UTC)


_UP_VERB = "(?:Rises?|Rose|Climbs?|Increases?|Jumps?|Gains?|Accelerates?|Surges?|Grows?)"
_DOWN_VERB = "(?:Falls?|Fell|Drops?|Declines?|Slows?|Eases?|Decreases?|Slips?|Dips?|Cools?)"
_FROM_TO = re.compile(
    f"\\b({_UP_VERB}|{_DOWN_VERB})(\\s+from\\s+)(-?\\d+(?:\\.\\d+)?)(%?\\s+to\\s+)(-?\\d+(?:\\.\\d+)?)", re.I
)
_INDICATOR = re.compile(
    "\\b(retail sales|sales|inflation|cpi|ppi|gdp|unemployment|jobless|employment|payrolls?|pmi|production|output|orders|confidence|sentiment|prices|trade (balance|surplus|deficit)|exports|imports|spending|wages|earnings|job growth|jobs|job openings|hiring|participation|labou?r force|claims|current account|housing starts|building permits|home sales)\\b",
    re.I,
)
_DIRECTION = re.compile(f"\\b({_UP_VERB}|{_DOWN_VERB})\\b", re.I)
_SMALL_WORDS = {
    "a",
    "an",
    "and",
    "as",
    "at",
    "but",
    "by",
    "for",
    "in",
    "of",
    "on",
    "or",
    "the",
    "to",
    "vs",
    "via",
    "per",
    "from",
    "with",
    "nor",
}


def title_case(head: str) -> str:
    words = head.split(" ")
    out = []
    for i, w in enumerate(words):
        prev = words[i - 1] if i else ""
        starts = i == 0 or prev.endswith((":", ";", "—", "–", "-"))
        if not w or not w[0].isalpha() or (not w.islower()):
            out.append(w)
        elif w in _SMALL_WORDS and (not starts) and (i != len(words) - 1):
            out.append(w)
        else:
            out.append(w[0].upper() + w[1:])
    return " ".join(out)


_REVISED_SRC = re.compile(
    "prev(?:ious)?\\.?\\s*:?\\s*(-?[\\d.,]+\\s*[km%]?)[^a-z0-9]{0,4}prev(?:ious)?\\.?\\s*(?:r\\b|rev\\b|revised)\\.?\\s*:?\\s*(-?[\\d.,]+\\s*[km%]?)",
    re.I,
)
_HEAD_NUM = re.compile("-?\\d[\\d,]*(?:\\.\\d+)?\\s*[KkMm%]?(?![\\w])")


def _val(tok: str) -> float | None:
    t = tok.strip().lower().replace(",", "")
    mult = 1000 if t.endswith("k") else 1000000 if t.endswith("m") else 1
    try:
        return float(t.rstrip("km%").strip()) * mult
    except ValueError:
        return None


def _fmt_like(tok: str, value: float) -> str:
    t = tok.strip()
    if t[-1:] in "Kk":
        return f"{value / 1000:g}{t[-1]}"
    if t[-1:] in "Mm":
        return f"{value / 1000000:g}{t[-1]}"
    if t.endswith("%"):
        return f"{value:g}%"
    return f"{value:,.0f}" if "," in t or value >= 10000 else f"{value:g}"


def use_revised_previous(head: str, source: str) -> str:
    m = _REVISED_SRC.search(source or "")
    if not m:
        return head
    old_v, new_v = (_val(m.group(1)), _val(m.group(2)))
    if old_v is None or new_v is None or old_v == new_v:
        return head
    toks = list(_HEAD_NUM.finditer(head))
    hit = next((t for t in toks[1:] if _val(t.group()) == old_v), None)
    if not hit:
        return head
    rep = m.group(2).strip()
    if rep[-1:].lower() not in "km%" or rep[-1:].lower() != hit.group().strip()[-1:].lower():
        rep = _fmt_like(hit.group(), new_v)
    out = head[: hit.start()] + rep + head[hit.end() :]
    cur = next((_val(t.group()) for t in toks if t is not hit), None)
    if cur is not None:
        up = cur > new_v
        out = re.sub("\\b(Slower|Faster) Than\\b", "Faster Than" if up else "Slower Than", out)
        out = re.sub("\\b(Down|Up) From\\b", "Up From" if up else "Down From", out)
        swap = (
            {
                "fall": "Rise",
                "falls": "Rises",
                "fell": "Rose",
                "slow": "Rise",
                "slows": "Rises",
                "slowed": "Rose",
                "drop": "Rise",
                "drops": "Rises",
                "dropped": "Rose",
                "decline": "Rise",
                "declines": "Rises",
            }
            if up
            else {
                "rise": "Slow",
                "rises": "Slows",
                "rose": "Slowed",
                "climb": "Slow",
                "climbs": "Slows",
                "jump": "Slow",
                "jumps": "Slows",
                "increase": "Slow",
                "increases": "Slows",
                "accelerate": "Slow",
                "accelerates": "Slows",
            }
        )
        out = re.sub(
            "\\b([A-Za-z]+)(?=\\s+to\\s+-?\\d)", lambda m: swap.get(m.group(1).lower(), m.group(1)), out, count=1
        )
    return out


_MONTHS = [
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
]
_MON_SRC = re.compile(
    "\\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)(?:uary|ruary|ch|il|e|y|ust|tember|ober|ember)?\\b\\.?",
    re.I,
)
_MON_HEAD = re.compile("\\b(" + "|".join(m.title() for m in _MONTHS) + ")\\b")
_STOP = {
    "says",
    "said",
    "with",
    "from",
    "after",
    "amid",
    "over",
    "into",
    "year",
    "month",
    "week",
    "high",
    "rise",
    "rises",
    "falls",
    "fall",
    "data",
    "than",
}
_NUM_TOK = re.compile("-?\\d[\\d,]*(?:\\.\\d+)?")


def _nums(t: str) -> set:
    t = re.sub("\\b(19|20)\\d\\d\\b", " ", t or "")
    t = re.sub("(\\d),(\\d{1,2})(?!\\d)", "\\1.\\2", t)
    out = set()
    for m in _NUM_TOK.finditer(t):
        try:
            out.add(round(abs(float(m.group().replace(",", ""))), 1))
        except ValueError:
            pass
    return out


def off_source(head: str, source: str) -> bool:
    src = (source or "").lower()
    if len(src.strip()) < 25:
        return False
    letters = re.findall("[^\\W\\d_]", src)
    if letters and sum(c.isascii() for c in letters) / len(letters) < 0.9:
        return False
    if len(re.findall("\\b(der|die|das|und|im|gegenüber|wird|des|von)\\b", src)) >= 2:
        return False
    hw = {w[:5] for w in re.findall("[a-z]{4,}", head.lower()) if w not in _STOP}
    sw = {w[:5] for w in re.findall("[a-zäöüß]{4,}", src)}
    if hw & sw:
        return False
    hn = {n for n in _nums(head) if n >= 10 or n != int(n)}
    return not hn & _nums(src)


def source_month(head: str, source: str) -> str:
    hm = set(_MON_HEAD.findall(head))
    if len(hm) != 1:
        return head
    found = set()
    src = re.sub(
        "\\b[A-Za-z]{3,9}\\.?\\s+\\d{1,2},?\\s+(19|20)\\d\\d\\b|\\b\\d{1,2}\\s+[A-Za-z]{3,9}\\.?\\s+(19|20)\\d\\d\\b",
        " ",
        source or "",
    )
    for m in _MON_SRC.finditer(src):
        k = m.group(1).lower()[:3]
        found.add(next(x for x in _MONTHS if x.startswith(k)))
    if len(found) != 1:
        return head
    want = found.pop().title()
    have = hm.pop()
    return head if want == have else re.sub(f"\\b{have}\\b", want, head)


_NAME_STOP = {
    "European",
    "Central",
    "Bank",
    "Federal",
    "Reserve",
    "Swiss",
    "National",
    "Governing",
    "Council",
    "Chief",
    "President",
    "Prime",
    "Minister",
    "Finance",
    "Treasury",
    "Secretary",
    "Vice",
    "Chair",
    "Chairman",
    "Governor",
    "Deputy",
    "Executive",
    "Board",
    "Member",
    "Official",
    "Policymaker",
    "Economist",
    "Senior",
    "Former",
    "New",
    "Fed",
    "The",
    "Says",
    "Said",
    "Warns",
    "Sees",
    "Signals",
    "Monetary",
    "Policy",
    "Committee",
    "Japan",
    "England",
    "Canada",
    "Australia",
    "Zealand",
    "Commissioner",
    "Director",
    "Head",
    "Spokesperson",
    "Spokesman",
    "Lawmaker",
    "Senator",
}
_OFFICIALS: set = set()


def configure_officials(surnames) -> None:
    _OFFICIALS.clear()
    _OFFICIALS.update(s.lower() for s in surnames)


def _surnames() -> set:
    return _OFFICIALS


def strip_unsourced_first_names(text: str, source: str) -> str:
    src = (source or "").lower()
    if not text or not src:
        return text

    def fix(m):
        first, last = (m.group(1), m.group(2))
        if (
            last.lower() in _surnames()
            and last.lower() in src
            and (first.lower() not in src)
            and (first not in _NAME_STOP)
        ):
            return ""
        return m.group(0)

    # Lookahead, so a title word before the first name ("Governor Jane Doe") cannot
    # consume the first name and hide it from the check.
    return re.sub("\\b([A-Z][a-z]{2,})\\s+(?=([A-Z][a-z]{2,})\\b)", fix, text)


_PREVIEW_SRC = re.compile(
    "\\b(ahead of|likely|is expected|are expected|expected to|forecast to|consensus|preview|outlook|in the spotlight|what to expect|due (?:on |out )?|out (?:on )?(?:monday|tuesday|wednesday|thursday|friday)|will be released|set to (?:show|report)|we track|we will receive|in focus today|we forecast|our forecast|we look for)\\b"
)
_ACTUAL_SRC = re.compile(
    "\\b(actual|rose|fell|added|adds|shed|sheds|came in|comes in|printed|prints|increased|decreased|climbed|dropped|jumped|slowed|accelerated|showed|shows|reported|reports|rises?|falls?|climbs?|drops?|jumps?|slows?|eases?|eased|accelerates?|contracts?|contracted|expands?|expanded|grows?|grew|holds?|held|hits?|unchanged|steady|surges?|surged|plunges?|plunged|tumbles?|tumbled|declines?|declined|revised|released (?:on|today|this))\\b|\\d[\\d.,]*\\s*[%kmb]?(?:\\s*(?:y/y|m/m|q/q|yoy|mom|qoq))?[^a-z0-9]{0,4}(?:vs\\.?|est\\b|exp\\b|expected|forecast|consensus|prior|prev|previous)[\\s:.(]*(?:(?:exp|est|expected|consensus|f'?cast)\\.?[\\s:]*)?[-+\\u2212]?\\d"
)
_YEAR = re.compile("\\b(19[5-9]\\d|20\\d\\d)\\b")
_REL_YEAR = re.compile(
    "\\b(this|last|next) year\\b|\\b(?:so far|to date) in the year\\b|\\bytd\\b|\\byear[- ]to[- ]date\\b", re.I
)


def correct_unsourced_years(res: dict, source: str) -> list:
    rel = {m.group(1).lower() if m.group(1) else "this" for m in _REL_YEAR.finditer(source)}
    if len(rel) != 1:
        return []
    now = _ref_now().year
    want = now + {"this": 0, "last": -1, "next": 1}[rel.pop()]
    have = set(_YEAR.findall(source))
    changes = []
    for k in ("headline", "summary"):
        txt = res.get(k) or ""

        def _sub(m, txt=txt, k=k):
            y = m.group(1)
            if y in have or int(y) == want or abs(int(y) - want) > 3:
                return y
            if re.search(
                "\\b(since|from|than|before|after|until|till|vs\\.?|versus)\\s+$",
                txt[max(0, m.start() - 12) : m.start()],
                re.I,
            ):
                return y
            changes.append((k, y, str(want)))
            return str(want)

        new = _YEAR.sub(_sub, txt)
        if new != txt:
            res[k] = new
    return changes


_HOLD_AT = re.compile(
    "\\b(?:(?:Holds?|Held|Remains?|Remained|Stays?|Stayed)\\s+)?(Hold|Holds|Held|Steady|Unchanged|Flat)(\\s+at\\s+)(-?\\d+(?:\\.\\d+)?)",
    re.I,
)
_PREV_SRC = re.compile("\\b(?:previous|prev|prior)\\b[\\s:.]*(?:reading\\s*)?(-?\\d+(?:\\.\\d+)?)", re.I)


def correct_hold_vs_previous(head: str, source: str) -> str:
    m = _HOLD_AT.search(head)
    p = _PREV_SRC.search(source)
    if not m or not p:
        return head
    now, prev = (float(m.group(3)), float(p.group(1)))
    if abs(now - prev) < 1e-09:
        return head
    lead = m.group(0).split()[0].lower()
    up = now > prev
    verb = {
        "hold": ("Rise", "Fall"),
        "held": ("Rose", "Fell"),
        "remained": ("Rose", "Fell"),
        "stayed": ("Rose", "Fell"),
        "remain": ("Rise", "Fall"),
        "stay": ("Rise", "Fall"),
    }.get(lead, ("Rises", "Falls"))[0 if up else 1]
    return head[: m.start()] + f"{verb} to {m.group(3)}" + head[m.end() :]


_TO_FROM = re.compile(
    f"\\b({_UP_VERB}|{_DOWN_VERB})(\\s+to\\s+)(-?\\d+(?:\\.\\d+)?)(%?(?:\\s+in\\s+[A-Z][a-z]+)?\\s+from\\s+)(-?\\d+(?:\\.\\d+)?)",
    re.I,
)


def correct_to_from_verb(head: str) -> str:

    def _f(m):
        verb, b, a = (m.group(1), float(m.group(3)), float(m.group(5)))
        up = re.fullmatch(_UP_VERB, verb, re.I) is not None
        v = verb.lower()
        form = 2 if v in ("rose", "fell") or v.endswith("ed") else 1 if v.endswith("s") else 0
        if up and b < a:
            verb = ("Fall", "Falls", "Fell")[form]
        elif not up and b > a:
            verb = ("Rise", "Rises", "Rose")[form]
        return f"{verb}{m.group(2)}{m.group(3)}{m.group(4)}{m.group(5)}"

    return _TO_FROM.sub(_f, head)


_MONTH_NAMES = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]
_CURRENT_MONTH_OK = re.compile(
    "\\b(flash|prelim\\w*|advance|first estimate|michigan|umich|uom|empire|philly|philadelphia|zew|ifo|sentix|nahb|conference board|consumer confidence|gfk|tankan|richmond|kansas|dallas|chicago pmi|weekly|week)\\b",
    re.I,
)


def correct_unreleased_month(head: str, source: str) -> str:
    if not _INDICATOR.search(head):
        return head
    now = _ref_now()
    src_months = {m.lower() for m in _MONTH_NAMES if re.search(f"\\b{m[:3]}", source, re.I)}
    for i, name in enumerate(_MONTH_NAMES):
        if not re.search(f"\\bin {name}\\b", head):
            continue
        ahead = (i + 1 - now.month) % 12
        if ahead > 5 or name.lower() in src_months or _CURRENT_MONTH_OK.search(source + " " + head):
            continue
        prev = _MONTH_NAMES[(now.month - 2) % 12]
        return re.sub(f"\\bin {name}\\b", f"in {prev}", head)
    return head


_SOURCE_DISCLAIMER = re.compile(
    "(?:^|(?<=[.!?]))\\s*[^.!?]*\\b(?:the |this )?(?:source|report|post|tweet|article|release|statement|squawk)s?\\s+(?:gives? no|gave no|gives? (?:any|further)|does not|doesn['\\u2019]t|did not|didn['\\u2019]t|provides? no|offers? no|has no|includes? no|names? no|says? nothing|contains? no|is silent|makes no|carries no|lists? no|mentions? no)\\b[^.!?]*[.!?]|(?:^|(?<=[.!?]))\\s*[^.!?]*\\bno further (?:detail|details|information)\\b[^.!?]*[.!?]",
    re.I,
)


def strip_source_disclaimers(text: str) -> str:
    out = _SOURCE_DISCLAIMER.sub("", text or "").strip()
    return out if len(out.split()) >= 12 else text or ""


def check_figures(res: dict, article: dict) -> dict:
    if not isinstance(res, dict):
        return res
    head = res.get("headline") or ""
    cased = title_case(head)
    if cased != head:
        logger.info(f"[headline] title case: {head!r} -> {cased!r}")
        res["headline"] = head = cased

    def _fix(m):
        verb, a, b = (m.group(1), float(m.group(3)), float(m.group(5)))
        up = re.fullmatch(_UP_VERB, verb, re.I) is not None
        v = verb.lower()
        form = 2 if v in ("rose", "fell") or v.endswith("ed") else 1 if v.endswith("s") else 0
        if up and b < a:
            verb = (("Slow", "Slows", "Slowed") if b > 0 else ("Fall", "Falls", "Fell"))[form]
        elif not up and b > a:
            verb = ("Rise", "Rises", "Rose")[form]
        return f"{verb}{m.group(2)}{m.group(3)}{m.group(4)}{m.group(5)}"

    fixed = _FROM_TO.sub(_fix, head)
    fixed = correct_hold_vs_previous(fixed, f"{article.get('title', '')} {article.get('summary', '')}")
    fixed = correct_to_from_verb(fixed)
    fixed = correct_unreleased_month(
        fixed,
        re.sub(
            "\\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\\w*\\.? \\d{1,2}, \\d{4}",
            " ",
            f"{article.get('title', '')} {article.get('summary', '')}",
        ),
    )
    if fixed != head:
        logger.warning(f"[figures] verb contradicted the figures: {head!r} -> {fixed!r}")
        res["headline"] = head = fixed
    source = f"{article.get('title') or ''} {article.get('summary') or ''}"
    src_l = source.lower()
    if re.search("\\badp\\b", src_l) and (not re.search("\\badp\\b", head, re.I)):
        fixed = re.sub(
            "\\b(?:Private\\s+)?(?:(?:Nonfarm|Non-Farm|NFP)\\s+)?Payrolls?\\b|\\bJob Growth\\b",
            "ADP Private Payrolls",
            head,
            count=1,
            flags=re.I,
        )
        if fixed == head:
            fixed = re.sub("^(US|U\\.S\\.)\\s+", "\\1 ADP ", head)
        fixed = re.sub(
            "(ADP Private Payrolls )(Slow|Rise|Fall|Jump|Climb|Drop|Hold|Surge|Grow|Accelerate|Increase|Decrease|Beat|Miss)(?:e?s)\\b",
            "\\1\\2",
            fixed,
        )
        logger.warning(f"[figures] ADP figure without ADP in the headline: {head!r} -> {fixed!r}")
        res["headline"] = head = fixed
    for field in ("headline", "summary"):
        v = res.get(field) or ""
        fixed = strip_unsourced_first_names(v, source)
        if fixed != v:
            logger.warning(f"[names] first name not in the source removed: {v[:90]!r} -> {fixed[:90]!r}")
            res[field] = fixed
    if res.get("summary"):
        cleaned = strip_source_disclaimers(res["summary"])
        if cleaned != res["summary"]:
            logger.info(f"[summary] removed a note about the source: {res['summary'][-90:]!r}")
            res["summary"] = cleaned
    for field, y, want in correct_unsourced_years(res, source):
        logger.warning(f"[years] {field}: {y} not in the source (which says this/last year) -> {want}")
    head = res.get("headline") or ""
    if off_source(head, source):
        logger.warning(f"[figures] headline shares nothing with its source — not published: {head!r} / {source[:80]!r}")
        res["market_impact"] = False
        res["impact_level"] = "low"
        res["off_source"] = True
        return res
    mon = source_month(head, source)
    if mon != head:
        logger.warning(f"[figures] month differs from the source: {head!r} -> {mon!r}")
        res["headline"] = head = mon
    revised = use_revised_previous(head, source)
    if revised != head:
        logger.warning(f"[figures] previous figure was revised: {head!r} -> {revised!r}")
        res["headline"] = head = revised
    speaker = re.search("\\b(says?|said|warns?|sees|expects?)\\b|^[^:]{2,40}:", head, re.I)
    if (
        _INDICATOR.search(head)
        and re.search("\\d", head)
        and (not speaker)
        and re.search(
            "\\d[\\d.,]*\\s*(?:%|[kmb]\\b|bn\\b)?\\s+(?:expected|seen|forecast|projected)\\b|\\b(?:expected|seen|forecast|projected)\\s+(?:at|of|near|around)\\s+-?\\d",
            head,
            re.I,
        )
        and (not re.search("\\b(beat|beats|miss|misses|tops|matches|in line)\\b", head, re.I))
        and _PREVIEW_SRC.search(src_l)
    ):
        logger.warning(f"[figures] headline states an expectation — not a release, not published: {head!r}")
        res["market_impact"] = False
        res["impact_level"] = "low"
        res["preview_as_result"] = True
        return res
    if _INDICATOR.search(head) and re.search("\\d", head) and (not speaker) and re.search("\\bpreview\\b", src_l):
        logger.warning(f"[figures] source is a preview — not a release, not published: {head!r}")
        res["market_impact"] = False
        res["impact_level"] = "low"
        res["preview_as_result"] = True
        return res
    if (
        _INDICATOR.search(head)
        and re.search("\\d", head)
        and (not speaker)
        and _PREVIEW_SRC.search(src_l)
        and (
            not _ACTUAL_SRC.search(
                re.sub("\\b(?:to|will|would|could|may|might|likely|probably|seen)\\s+\\w+", " ", src_l)
            )
        )
    ):
        logger.warning(f"[figures] figure from a preview — not a release, not published: {head!r}")
        res["market_impact"] = False
        res["impact_level"] = "low"
        res["preview_as_result"] = True
        return res
    if (
        _INDICATOR.search(head)
        and _DIRECTION.search(head)
        and (not re.search("\\d", re.sub("\\b(19|20)\\d\\d\\b", "", source)))
    ):
        logger.warning(f"[figures] direction with no figure in the source — not market-moving: {head!r}")
        res["market_impact"] = False
        res["impact_level"] = "low"
    return res
