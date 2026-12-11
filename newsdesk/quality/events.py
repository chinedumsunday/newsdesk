import re
from datetime import UTC, datetime

REGION_PRIORITY = {"US": 6, "EU": 5, "GB": 4, "JP": 3, "CA": 2, "CN": 1, "AU": 1, "NZ": 1, "CH": 1}
REGION_KEYWORDS = {
    "US": [
        "federal reserve",
        "fed",
        "fomc",
        "powell",
        "united states",
        "us",
        "u s",
        "treasury",
        "nonfarm",
        "non farm",
        "nfp",
        "ism",
        "richmond fed",
        "uom",
        "university of michigan",
        "michigan",
        "durable goods",
        "conference board",
        "adp",
        "jolts",
        "philly fed",
        "philadelphia fed",
        "empire state",
        "chicago pmi",
        "kansas city fed",
        "dallas fed",
    ],
    "EU": [
        "ecb",
        "lagarde",
        "eurozone",
        "euro zone",
        "european central bank",
        "euro area",
        "germany",
        "german",
        "france",
        "french",
        "bundesbank",
        "euro",
    ],
    "GB": [
        "bank of england",
        "boe",
        "bailey",
        "united kingdom",
        "uk",
        "britain",
        "british",
        "sterling",
        "pound",
        "starmer",
        "downing street",
        "gilts",
    ],
    "JP": ["bank of japan", "boj", "ueda", "japan", "japanese", "yen"],
    "CA": ["bank of canada", "boc", "canada", "canadian", "loonie"],
    "CN": ["china", "chinese", "pboc", "yuan", "renminbi", "beijing"],
    "AU": ["australia", "australian", "aussie", "rba", "reserve bank of australia", "aud"],
    "NZ": ["new zealand", "nz", "nzd", "kiwi", "rbnz", "reserve bank of new zealand"],
    "CH": ["switzerland", "swiss", "chf", "franc", "snb", "swiss national bank"],
}
# Built-in speakers: one example per central bank. The config entity dictionary adds
# the rest at startup (configure_speakers), so the roster is maintained in config.yaml.
CB_SPEAKERS = {
    "US": ["powell"],
    "EU": ["lagarde"],
    "GB": ["bailey"],
    "JP": ["ueda"],
    "CA": ["macklem"],
    "CH": ["schlegel"],
    "AU": ["bullock"],
}
_CCY_REGION = {
    "USD": "US",
    "EUR": "EU",
    "GBP": "GB",
    "JPY": "JP",
    "CAD": "CA",
    "CNY": "CN",
    "CNH": "CN",
    "AUD": "AU",
    "NZD": "NZ",
    "CHF": "CH",
}
for _r, _names in CB_SPEAKERS.items():
    REGION_KEYWORDS.setdefault(_r, []).extend(n for n in _names if n not in REGION_KEYWORDS.get(_r, []))
EVENT_TYPES = [
    (
        "election",
        [
            "election",
            "elections",
            "election results",
            "senate race",
            "house race",
            "governor race",
            "governor's race",
            "senate seat",
            "house seat",
            "congressional district",
            "control of the house",
            "control of the senate",
            "control of us house",
            "control of us senate",
            "house control",
            "senate control",
            "senate majority",
            "house majority",
            "flips senate",
            "flips house",
            "defeats republican",
            "defeats democrat",
            "beats republican",
            "beats democrat",
            "exit poll",
            "polls close",
            "referendum",
        ],
    ),
    ("cb-speech", ["fomc member", "testifies", "testify"]),
    (
        "minutes",
        [
            "meeting minutes",
            "monetary policy meeting minutes",
            "fomc minutes",
            "policy minutes",
            "meeting accounts",
            "monetary policy meeting accounts",
            "minutes",
            "summary of opinions",
        ],
    ),
    (
        "rate-decision",
        [
            "rate decision",
            "interest rate decision",
            "fomc",
            "policy decision",
            "monetary policy decision",
            "rate verdict",
            "holds rates",
            "hold rates",
            "keeps rates",
            "raises rates",
            "cuts rates",
            "leaves rates",
            "rate hold",
            "overnight rate",
            "rate statement",
            "holds rate",
            "hold rate",
            "keeps rate",
            "raises rate",
            "cuts rate",
            "leaves rate",
            "rate unchanged",
            "rate steady",
            "raises interest rate",
            "raised interest rate",
            "cuts interest rate",
            "cut interest rate",
            "holds interest rate",
            "held interest rate",
            "lifts interest rate",
            "raises interest rates",
            "cuts interest rates",
            "holds interest rates",
            "raises policy rate",
            "cuts policy rate",
            "holds policy rate",
            "rates hold",
            "rate hold at",
            "rates held",
            "rate held",
            "rates unchanged",
            "rates steady",
            "rates on hold",
            "rate maintained",
            "rates maintained",
            "maintained at",
            "official bank rate",
            "bank rate",
            "federal funds rate",
            "policy rate",
            "monetary policy statement",
            "monetary policy summary",
            "main refinancing rate",
            "refinancing rate",
            "deposit facility rate",
            "cash rate",
            "official cash rate",
            "guideline for money market operations",
            "money market operations",
            "statement on monetary policy",
            "monetary policy meeting",
            "policy board decision",
            "dot plot",
            "dot plots",
            "economic projections",
            "summary of economic projections",
            "rate projections",
            "median forecast",
            "policy projections",
        ],
    ),
    ("cb-speech", [n for _names in CB_SPEAKERS.values() for n in _names]),
    ("pmi", ["pmi", "ism", "purchasing managers", "flash manufacturing", "flash services", "flash composite"]),
    (
        "durable-goods",
        [
            "durable goods",
            "core durable",
            "ex-transportation",
            "ex transportation",
            "capital goods orders",
            "nondefense capital goods",
            "non-defense capital goods",
        ],
    ),
    (
        "sentiment",
        [
            "zew",
            "ifo",
            "sentix",
            "gfk",
            "consumer confidence",
            "consumer sentiment",
            "economic sentiment",
            "business climate",
            "investor confidence",
            "michigan sentiment",
            "consumer climate",
            "uom",
            "university of michigan",
            "inflation expectations",
        ],
    ),
    (
        "cpi",
        [
            "cpi",
            "consumer price",
            "inflation rate",
            "core inflation",
            "headline inflation",
            "annual inflation",
            "inflation rises",
            "inflation rose",
            "inflation increases",
            "inflation falls",
            "inflation fell",
            "inflation drops",
            "inflation dips",
            "inflation holds",
            "inflation held",
            "inflation eases",
            "inflation eased",
            "inflation slows",
            "inflation slowed",
            "inflation cools",
            "inflation cooled",
            "inflation accelerates",
            "inflation accelerated",
            "inflation quickens",
            "inflation climbs",
            "inflation jumps",
            "inflation steady",
            "inflation unchanged",
            "inflation at",
            "verbraucherpreise",
            "inflationsrate",
        ],
    ),
    ("pce", ["pce", "personal consumption"]),
    ("ppi", ["ppi", "producer price", "erzeugerpreise", "factory gate price", "factory gate prices"]),
    ("nfp", ["nonfarm", "non farm", "non-farm", "nfp", "payroll", "payrolls"]),
    (
        "gdp",
        [
            "gdp grows",
            "gdp grew",
            "gdp increases",
            "gdp increased",
            "gdp declines",
            "gdp declined",
            "gdp shrinks",
            "gdp shrank",
            "gdp slows",
            "gdp accelerates",
            "gdp unchanged",
            "gdp growth",
            "gdp rises",
            "gdp falls",
            "gdp m/m",
            "gdp q/q",
            "gdp y/y",
            "gross domestic product",
            "bruttoinlandsprodukt",
            "gdp expands",
            "gdp contracts",
            "quarterly gdp",
            "monthly gdp",
            "gdp monthly estimate",
            "gdp estimate",
            "gdp first quarterly estimate",
            "gdp preliminary",
        ],
    ),
    (
        "jobless-claims",
        ["jobless claims", "unemployment claims", "initial claims", "continuing claims", "weekly claims"],
    ),
    (
        "employment",
        [
            "claimant count",
            "average earnings",
            "earnings growth",
            "regular pay",
            "labour force survey",
            "employment insurance",
            "unemployment",
            "jobless",
            "employment change",
            "jobs report",
            "wage growth",
            "employment growth",
            "hourly earnings",
            "employment",
            "vacancies",
            "job vacancies",
            "payrolled",
            "labour market",
            "labor market",
        ],
    ),
    ("retail-sales", ["retail sales", "einzelhandelsumsatz", "retail trade"]),
    (
        "industrial-production",
        [
            "industrial production",
            "capacity utilization",
            "capacity utilisation",
            "industrieproduktion",
            "factory output",
            "industrial output",
        ],
    ),
    (
        "current-account",
        ["current account", "trade balance", "leistungsbilanz", "balance of trade", "trade deficit", "trade surplus"],
    ),
    (
        "politics",
        [
            "president trump",
            "trump speaks",
            "potus",
            "president of the united states",
            "prime minister speaks",
            "chancellor speaks",
            "white house",
        ],
    ),
    (
        "cb-speech",
        [
            "speech",
            "speaks",
            "testimony",
            "remarks",
            "press conference",
            "lagarde",
            "powell",
            "bailey",
            "ueda",
            "macklem",
            "warsh",
            "waller",
            "schnabel",
        ],
    ),
    (
        "politics",
        [
            "resign",
            "resignation",
            "election",
            "no confidence",
            "prime minister",
            "pm",
            "cabinet",
            "government collapse",
            "snap poll",
        ],
    ),
    ("geopolitics", ["ceasefire", "sanctions", "invasion", "missile", "air strike", "nuclear", "war", "conflict"]),
]


def _norm(s) -> str:
    return re.sub("\\s+", " ", re.sub("[^a-z0-9 ]", " ", str(s or "").lower())).strip()


def _region_of(headline: str, pairs) -> str:
    text = f" {_norm(headline)} "
    for region in sorted(REGION_PRIORITY, key=REGION_PRIORITY.get, reverse=True):
        if any(f" {kw} " in text for kw in REGION_KEYWORDS[region]):
            return region
    regions, unmapped = ([], 0)
    for p in pairs or []:
        for ccy in re.split("[^A-Za-z]+", str(p).upper()):
            if ccy in _CCY_REGION:
                regions.append(_CCY_REGION[ccy])
            elif len(ccy) == 3 and ccy.isalpha():
                unmapped += 1
    codes = [set(re.split("[^A-Za-z]+", str(p).upper())) - {""} for p in pairs or []]
    if codes and (not unmapped):
        common = set.intersection(*codes) & set(_CCY_REGION)
        if len(common) == 1:
            return _CCY_REGION[common.pop()]
    non_us = [r for r in regions if r != "US"]
    if non_us:
        return max(non_us, key=lambda r: REGION_PRIORITY[r])
    if unmapped:
        return ""
    return "US" if regions else ""


def _event_type(text: str) -> str:
    t = f" {text} "
    if " adp " in t:
        return "adp"
    for etype, kws in EVENT_TYPES:
        if any(f" {kw} " in t for kw in kws):
            return etype
    return ""


_SAME_RELEASE = {
    "GB": {"jobless-claims": "employment", "nfp": "employment"},
    "CA": {"nfp": "employment"},
    "AU": {"nfp": "employment"},
    "NZ": {"nfp": "employment"},
}


def _merge_same_release(etype: str, region: str) -> str:
    merged = _SAME_RELEASE.get(region, {}).get(etype)
    return merged or etype


_EURO_MEMBER = (
    ("DE", ("germany", "german", "bundesbank", "destatis")),
    ("FR", ("france", "french", "insee", "banque de france")),
    ("IT", ("italy", "italian", "istat")),
    ("ES", ("spain", "spanish")),
    ("NL", ("netherlands", "dutch", "holland")),
    ("BE", ("belgium", "belgian")),
    ("AT", ("austria", "austrian")),
    ("IE", ("ireland", "irish")),
    ("PT", ("portugal", "portuguese")),
    ("FI", ("finland", "finnish")),
    ("GR", ("greece", "greek")),
)
_BLOC_WORDS = ("eurozone", "euro area", "euro-area", "euro zone", "ecb", "bloc-wide", "single currency")
_COMMENTARY_OVERRIDE_TYPES = {
    "employment",
    "unemployment",
    "jobless-claims",
    "nfp",
    "cpi",
    "ppi",
    "pce",
    "gdp",
    "pmi",
    "retail-sales",
    "industrial-production",
    "current-account",
    "sentiment",
    "trade-balance",
}
_MEMBER_SPLIT_TYPES = {
    "pmi",
    "cpi",
    "ppi",
    "gdp",
    "retail-sales",
    "employment",
    "unemployment",
    "industrial-production",
    "trade-balance",
    "current-account",
    "sentiment",
    "factory-orders",
    "business-climate",
}


def _euro_member(text: str) -> str:
    t = (text or "").lower()
    best_cc, best_at = ("", len(t) + 1)
    for cc, names in _EURO_MEMBER:
        for n in names:
            i = t.find(n)
            if i >= 0 and i < best_at:
                best_cc, best_at = (cc, i)
    bloc_at = min([t.find(w) for w in _BLOC_WORDS if t.find(w) >= 0] or [len(t) + 1])
    if best_cc and best_at < bloc_at:
        return best_cc
    return ""


SPEAKERS: set = {n for _names in CB_SPEAKERS.values() for n in _names}


INSTITUTION_REGION = {
    "federal reserve": "US",
    "european central bank": "EU",
    "deutsche bundesbank": "EU",
    "bank of england": "GB",
    "bank of japan": "JP",
    "bank of canada": "CA",
    "reserve bank of australia": "AU",
    "reserve bank of new zealand": "NZ",
    "swiss national bank": "CH",
    "people's bank of china": "CN",
}


def configure_speakers(names) -> None:
    """Add the config entity dictionary's surnames to the known speakers."""
    SPEAKERS.update(str(n).lower().strip() for n in names if n)


def configure_entities(entities) -> None:
    """Register config entities: each surname becomes a known speaker and, when the
    region is known (``region:`` or a recognised institution), a region keyword, so
    "<Surname> says ..." is placed without the bank being named."""
    for e in entities or []:
        name = str(e.get("surname") or "").lower().strip()
        if not name:
            continue
        if e.get("speaker", True):
            SPEAKERS.add(name)
        region = e.get("region") or INSTITUTION_REGION.get(str(e.get("institution") or "").lower())
        if region and name not in REGION_KEYWORDS.setdefault(region, []):
            REGION_KEYWORDS[region].append(name)


_SPEECH_VERB = re.compile(
    r"\b(says|said|signals|warns|sees|expects|backs|urges|calls for|would|will|tells|testifies|speaks)\b"
)


def _speaker_of(text: str) -> str:
    """The first KNOWN policymaker named in the text. Only names in the
    speaker list count, so a possessive like "Iran's" is never a speaker."""
    t = (text or "").lower()
    best, at = ("", len(t) + 1)
    for nm in SPEAKERS:
        if len(nm) < 3:
            continue
        m = re.search(f"\\b{re.escape(nm)}\\b", t)
        if m and m.start() < at:
            best, at = (nm.split()[-1], m.start())
    return re.sub("[^a-z]", "", best).upper()


def event_key(article: dict) -> str | None:
    head = article.get("llm_headline") or article.get("original_title") or ""
    hn = _norm(head)
    etype = _event_type(hn)
    _decided = bool(
        re.search(
            "\\b(rates?\\s+(hold|held|holds|maintained|unchanged|steady)|(holds?|held|keeps?|kept|raises?|raised|cuts?|lowers?)\\s+(the\\s+)?(interest\\s+)?rates?)\\b",
            hn,
        )
    ) and bool(re.search("\\d", hn))
    _from_cb_feed = bool(article.get("source_region") or SOURCE_REGION.get(article.get("source_name") or ""))
    if etype == "rate-decision" and (not _names_cb(hn)) and (not _decided) and (not _from_cb_feed):
        if not any(
            p in f" {hn} "
            for p in (" rate decision ", " interest rate decision ", " rate statement ", " overnight rate ")
        ):
            etype = ""
    if etype in _COMMENTARY_OVERRIDE_TYPES and _is_cb_subject(hn):
        etype = "cb-speech"
    if not etype and _is_cb_subject(hn):
        etype = "cb-speech"
    if not etype and _speaker_of(hn) and _SPEECH_VERB.search(hn):
        etype = "cb-speech"  # "<known policymaker> says ..." without the bank being named
    if not etype:
        etype = _event_type(_norm(article.get("original_title") or ""))
    if not etype:
        return None
    region = _region_of(head, article.get("relevant_pairs", []))
    if not region and etype == "election" and _US_POLITICS.search(_norm(head)):
        region = "US"
    if not region:
        region = article.get("source_region") or SOURCE_REGION.get(article.get("source_name") or "")
    if not region:
        return None
    day = ""
    for k in ("published", "detected_at", "processed_at", "auto_posted_at"):
        v = article.get(k)
        if v:
            day = _parse_day(str(v))
            if day:
                break
    if not day:
        day = datetime.now(UTC).strftime("%Y-%m-%d")
    etype = _merge_same_release(etype, region)
    if region == "EU" and etype in _MEMBER_SPLIT_TYPES:
        member = _euro_member(head)
        if member:
            region = f"EU-{member}"
    if etype == "cb-speech":
        who = _speaker_of(head)
        if who:
            region = f"{region}-{who}"
    return f"{etype}:{region}:{day}"


def _parse_day(s: str) -> str:
    if re.match("\\d{4}-\\d{2}-\\d{2}", s):
        return s[:10]
    try:
        from email.utils import parsedate_to_datetime

        return parsedate_to_datetime(s).strftime("%Y-%m-%d")
    except Exception:
        return ""


# Region by source name. Empty by default: sources declare `region:` in config.yaml,
# which arrives here as `source_region`. Fill this only for sources that cannot.
SOURCE_REGION: dict[str, str] = {}
CB_SUBJECT = {
    "US": ["fed", "fomc", "federal reserve", "powell", "federal funds rate", "fed funds"],
    "EU": ["ecb", "european central bank", "lagarde", "deposit facility rate", "main refinancing rate"],
    "GB": ["boe", "bank of england", "bailey", "bank rate", "official bank rate", "mpc"],
    "JP": ["boj", "bank of japan", "ueda"],
    "CA": ["boc", "bank of canada", "macklem", "overnight rate"],
    "CH": ["snb", "swiss national bank"],
    "AU": ["rba", "reserve bank of australia", "cash rate"],
    "NZ": ["rbnz", "reserve bank of new zealand", "official cash rate", "ocr"],
    "CN": ["pboc", "peoples bank of china"],
}
_DATA_WORDS = ("index", "survey", "outlook", "sentiment", "manufacturing", "pmi", "activity", "conditions")
_MARKET_MOVE_WORDS = (
    "falls",
    "fall",
    "rises",
    "rise",
    "surges",
    "surge",
    "slips",
    "slip",
    "climbs",
    "climb",
    "drops",
    "drop",
    "gains",
    "gain",
    "jumps",
    "jump",
    "weakens",
    "strengthens",
    "rallies",
    "rally",
    "tumbles",
    "slides",
    "extends",
    "steadies",
    "edges",
)
_INSTRUMENTS = (
    "dollar",
    "euro",
    "yen",
    "sterling",
    "pound",
    "gold",
    "silver",
    "oil",
    "crude",
    "brent",
    "wti",
    "bitcoin",
    "stocks",
    "equities",
    "yields",
    "treasuries",
    "bonds",
    "futures",
)


def _names_cb(head_norm: str, region: str | None = None) -> bool:
    t = f" {head_norm} "
    if " central bank " in t:
        return True
    kw_sets = [CB_SUBJECT[region]] if region in CB_SUBJECT else CB_SUBJECT.values()
    return any(f" {kw} " in t for kws in kw_sets for kw in kws)


def _is_cb_subject(head_norm: str, region: str | None = None) -> bool:
    t = f" {head_norm} "
    if any(w in t for w in _DATA_WORDS):
        return False
    if any(f" {w} " in t for w in _MARKET_MOVE_WORDS) and any(f" {i} " in t for i in _INSTRUMENTS):
        return False
    return _names_cb(head_norm, region)


_SPILLOVER_TYPES = {
    "minutes",
    "rate-decision",
    "cpi",
    "ppi",
    "pce",
    "nfp",
    "gdp",
    "employment",
    "jobless-claims",
    "retail-sales",
    "pmi",
    "election",
}
_US_POLITICS = re.compile(
    "\\b(democrat|democrats|democratic|republican|republicans|gop|senate|congress|congressional|alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|mississippi|missouri|montana|nebraska|nevada|new hampshire|new jersey|new mexico|new york|north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|south carolina|south dakota|tennessee|texas|utah|vermont|virginia|washington|west virginia|wisconsin|wyoming)\\b"
)
_SPILLOVER_UNTIL_HOUR = 12
_SPILLOVER_DAYS = 2


def resolve_event_key(ekey: str | None, known_keys, headline: str = "") -> str | None:
    if not ekey:
        return None
    known = set(known_keys or ())
    etype, _, rest = ekey.partition(":")
    if etype == "employment" and rest.startswith("US:"):
        nfp = f"nfp:{rest}"
        if nfp in known:
            return nfp
    if etype == "cb-speech":
        _reg, _, _day = rest.partition(":")
        rd = f"rate-decision:{_reg.split('-')[0]}:{_day}"
        if rd in known:
            return rd
    if headline and etype != "rate-decision":
        rd = f"rate-decision:{rest}"
        if rd in known:
            region = rest.split(":", 1)[0]
            if _is_cb_subject(_norm(headline), region):
                return rd
    if etype in _SPILLOVER_TYPES and ekey not in known:
        region, _, day = rest.partition(":")
        try:
            from datetime import datetime, timedelta

            base = datetime.strptime(day, "%Y-%m-%d")
            for back in range(1, _SPILLOVER_DAYS + 1):
                prev_key = f"{etype}:{region}:{(base - timedelta(days=back)).strftime('%Y-%m-%d')}"
                if prev_key in known:
                    return prev_key
        except ValueError:
            pass
    return ekey
