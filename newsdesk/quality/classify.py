import re

PLACEMENT = {
    "breaking": "story",
    "data-release": "story",
    "official-comment": "story",
    "bank-forecast-change": "story",
    "market-reaction": "update",
    "preview": "update",
    "analysis": "hold",
    "technical-analysis": "hold",
    "background": "hold",
    "irrelevant": "drop",
}
_TECHNICAL = (
    "elliott wave",
    "wave count",
    "buy signal",
    "sell signal",
    "long signal",
    "short signal",
    "support",
    "resistance",
    "moving average",
    "rsi",
    "macd",
    "fibonacci",
    "double bottom",
    "double top",
    "head and shoulders",
    "descending channel",
    "ascending channel",
    "descending triangle",
    "ascending triangle",
    "bearish trend",
    "bullish trend",
    "breakout",
    "retracement",
    "pivot",
    "oversold",
    "overbought",
    "chart",
    "candlestick",
    "trendline",
    "price target",
    "extreme zone",
    "wave cycle",
    "impulse wave",
)
_SPECULATIVE = (
    "may hike",
    "may cut",
    "may rise",
    "may fall",
    "may break",
    "could hike",
    "could cut",
    "could rise",
    "could fall",
    "could break",
    "should rise",
    "should fall",
    "likely to",
    "expected to",
    "is expected",
    "are expected",
    "forecast to",
    "set to rise",
    "set to fall",
    "poised",
    "on track to",
    "seen rising",
    "seen falling",
    "predicts",
    "eyes ",
    "braces for",
    "may not",
    "might",
    "suggests action",
    "hinges on",
    "faces critical",
)
_COMPLETED = (
    "raises rates",
    "raised rates",
    "cuts rates",
    "cut rates",
    "holds rates",
    "held rates",
    "hikes rates",
    "hiked rates",
    "leaves rates",
    "keeps rates",
    "raises rate",
    "cuts rate",
    "holds rate",
    "issues",
    "issued",
    "announces",
    "announced",
    "publishes",
    "published",
    "reports",
    "reported",
    "releases",
    "released",
    "said",
    "says",
    "told",
    "confirmed",
    "confirms",
    "denied",
    "denies",
    "resigned",
    "resigns",
    "signed",
    "signs",
    "vetoed",
    "fired",
    "rises to",
    "rose to",
    "falls to",
    "fell to",
    "climbs to",
    "climbed to",
    "drops to",
    "dropped to",
    "holds at",
    "held at",
    "steady at",
    "accelerates",
    "accelerated",
    "slows to",
    "slowed to",
    "eases to",
    "eased to",
    "unchanged at",
    "signals",
    "signalled",
    "signaled",
    "warns",
    "warned",
    "urges",
    "urged",
    "calls for",
    "called for",
    "pledges",
    "pledged",
    "vows",
    "vowed",
    "testifies",
    "testified",
    "tells",
    "rules out",
    "ruled out",
    "hints",
    "votes",
    "voted",
    "intervened",
    "intervenes",
)
_MARKET_SUBJECT = (
    "dollar",
    "euro",
    "sterling",
    "yen",
    "loonie",
    "aussie",
    "kiwi",
    "franc",
    "usd",
    "eur",
    "gbp",
    "jpy",
    "cad",
    "aud",
    "nzd",
    "chf",
    "greenback",
    "yields",
    "yield",
    "bonds",
    "equities",
    "stocks",
    "shares",
    "gold",
    "oil",
    "crude",
    "futures",
    "index",
    "markets",
    "treasuries",
    "bunds",
    "gilts",
    "ftse",
    "dax",
    "cac",
    "nikkei",
    "topix",
    "s&p",
    "s&p 500",
    "nasdaq",
    "dow",
    "dow jones",
    "stoxx",
    "ibex",
    "mib",
    "asx",
    "hang seng",
    "kospi",
    "sensex",
    "russell",
    "vix",
    "crypto",
    "bitcoin",
    "ether",
)
_MOVE_VERB = (
    "rally",
    "rallies",
    "surges",
    "surge",
    "slides",
    "slide",
    "jumps",
    "jump",
    "sinks",
    "sink",
    "tumbles",
    "tumble",
    "sell off",
    "sells off",
    "selloff",
    "lifts",
    "lift",
    "gains",
    "gain",
    "retreats",
    "retreat",
    "slips",
    "slip",
    "strengthens",
    "weakens",
    "firms",
    "steadies",
    "drops",
    "falls",
    "rises",
    "climbs",
    "climb",
    "advances",
    "advance",
    "declines",
    "decline",
    "soars",
    "soar",
    "plunges",
    "plunge",
    "spikes",
    "spike",
    "edges",
    "eases",
    "ease",
    "ends higher",
    "ends lower",
    "closes higher",
    "closes lower",
    "extends",
    "pares",
    "recovers",
    "rebounds",
    "reverses",
    "steadied",
    "wobbles",
)
_SHOCK = (
    "supply disruption",
    "supply outage",
    "outage",
    "attack",
    "attacked",
    "strike",
    "strikes",
    "sanctions",
    "embargo",
    "blockade",
    "war",
    "invasion",
    "missile",
    "drone",
    "explosion",
    "fire",
    "hurricane",
    "earthquake",
    "pipeline",
    "refinery",
    "opec",
    "production cut",
    "output cut",
    "quota",
    "export ban",
    "shutdown",
    "coup",
    "election result",
    "default",
    "intervention",
    "downgrade",
    "ratings cut",
    "hack",
    "cyberattack",
)
_FORECAST_CHANGE = re.compile(
    "\\b(cuts?|raises?|lifts?|lowers?|trims?|slashes|revises?|downgrades?|upgrades?|brings? forward|pushes? back)\\b(?:\\s+\\S+){0,3}\\s+\\b(forecast|outlook|call|projection|estimate|target|view)s?\\b"
)
_PREVIEW = re.compile(
    "\\b(expected to|due (today|tomorrow|this week|next week|out|monday|tuesday|wednesday|thursday|friday|saturday|sunday|later|at \\d|\\d|january|february|march|april|june|july|august|september|october|november|december|jan|feb|mar|apr|may|jun|jul|aug|sept|sep|oct|nov|dec)|due(?=\\s*[;:,.\\-\\u2013\\u2014]|\\s*$)|looms?|preview|to watch|watch for|awaits?|on tap|in focus|what to expect|week ahead|day ahead|coming up|ahead of the|scheduled for|eyes turn to|set for|to be released|decision (due|today|tomorrow))\\b",
    re.I,
)
_NUM = re.compile("\\d")
_AGENCY_TITLE = re.compile(
    "[,:(]\\s*(?:Q[1-4]\\s+)?(?:January|February|March|April|May|June|July|August|September|October|November|December)?\\s*\\d{4}\\s*\\)?\\s*$",
    re.I,
)
_STATISTIC_NAMES = (
    "consumer price index",
    "producer price index",
    "retail sales",
    "gross domestic product",
    "gdp",
    "labour market",
    "labor market",
    "employment",
    "unemployment",
    "inflation",
    "trade balance",
    "industrial production",
    "balance of payments",
    "public sector finances",
    "house price index",
    "average weekly earnings",
    "flow of funds",
    "money market operations",
    "national accounts",
    "business investment",
    "labour force survey",
    "labor force survey",
    "employment insurance",
    "tankan",
    "business outlook survey",
    "job vacancies",
    "payroll employment",
    "price indexes",
    "price index",
    "consumer confidence",
    "business climate",
    "retail trade",
    "wholesale trade",
    "factory orders",
    "industrial output",
    "current account",
    "capacity utilization",
    "capacity utilisation",
    "consumer sentiment",
    "inflation expectations",
    "university of michigan",
    "uom",
    "michigan sentiment",
    "durable goods",
    "core durable",
    "empire state",
    "philadelphia fed",
    "philly fed",
    "dallas fed",
    "richmond fed",
    "kansas city fed",
    "chicago pmi",
    "ism manufacturing",
    "ism services",
    "ism",
    "pmi",
    "services activity",
    "manufacturing activity",
    "business activity",
    "factory activity",
)
_NOT_MARKET_DATA = (
    "well-being",
    "wellbeing",
    "social trends",
    "public opinions",
    "opinions and",
    "life satisfaction",
    "loneliness",
    "crime",
    "homelessness",
    "life expectancy",
    "births",
    "deaths",
    "marriages",
    "divorces",
    "migration",
    "census",
    "childcare",
    "school",
    "education",
    "obesity",
    "smoking",
    "drug misuse",
    "domestic abuse",
    "charitable",
    "volunteering",
    "leisure",
    "tourism visits",
    "internet users",
    "vehicle licensing",
    "woodland",
    "biodiversity",
    "ridership",
    "passenger numbers",
    "public transport",
    "rail travel",
    "air passengers",
    "tourism",
    "hotel stays",
    "library",
    "museum",
    "recycling",
    "waste",
    "agriculture output",
    "livestock",
    "fisheries",
    "harvest",
    "crop yield",
    "cherry",
    "apple",
    "potato",
    "vineyard",
    "slaughter",
    "milk production",
    "egg production",
)
_RELEASE_NOTICE = re.compile(
    "\\b(release scheduled|scheduled for release|to be (published|released)|release date|forthcoming release|upcoming release|will be published)\\b",
    re.I,
)
_PUBLICATION_NOTICE = re.compile(
    "(\\bdata portal\\b|\\b(portal|dashboard|database|catalogue|catalog|table|tables)\\s+(updated|refreshed|published|released)\\b|\\b(publishes|releases|updates)\\b[^.]*\\b(portal|framework|methodology|handbook|classification|guidance|dashboard|database|catalogue|catalog)\\b|\\b(statistics|data|figures|tables?|bulletin|dataset)\\b[\\w\\s,'-]{0,24}?\\s(released|published|updated|available|out now)\\b|\\b(released|published|updated)\\s+for\\s+(january|february|march|april|may|june|july|august|september|october|november|december|q[1-4]|h[12]|\\d{4})\\b|\\bframework for measuring\\b|\\bmethodological note\\b|\\bdata release\\b|\\bstatistical release\\b(?!\\s*:))",
    re.I,
)
_SPEECH_EVENT = (
    "press conference",
    "presser",
    "speech",
    "speaks",
    "remarks",
    "testimony",
    "testifies",
    "address",
    "addresses",
    "briefing",
    "q&a",
    "interview",
    "summary of opinions",
    "minutes",
    "statement",
)
_CB_WORDS = (
    "federal reserve",
    "fomc",
    "ecb",
    "bank of england",
    "bank of japan",
    "boj",
    "boe",
    "bank of canada",
    "boc",
    "rba",
    "rbnz",
    "snb",
    "central bank",
    "governor",
    "president of the ecb",
    "chair",
    "chairman",
    "mpc",
)
_SUPPLY_ACTOR = (
    "opec",
    "opec+",
    "russia",
    "russian",
    "gazprom",
    "rosneft",
    "iran",
    "iranian",
    "iraq",
    "uae",
    "abu dhabi",
    "adnoc",
    "kuwait",
    "qatar",
    "venezuela",
    "libya",
    "nigeria",
    "norway",
    "kazakhstan",
    "algeria",
    "angola",
    "nord stream",
    "houthi",
    "houthis",
    "opec cartel",
    "kyiv",
    "moscow",
    "venezuelan",
    "libyan",
    "nigerian",
)
_SUPPLY_ACTION = (
    "halts",
    "halt",
    "halted",
    "stops",
    "stopped",
    "suspends",
    "suspended",
    "cuts",
    "cut",
    "curbs",
    "curbed",
    "restricts",
    "restricted",
    "bans",
    "banned",
    "blocks",
    "blocked",
    "seizes",
    "seized",
    "shuts",
    "shut",
    "closes",
    "closed",
    "disrupts",
    "disrupted",
    "reduces",
    "reduced",
    "slashes",
    "slashed",
    "boosts",
    "boosted",
    "raises",
    "raised",
    "lifts",
    "lifted",
    "resumes",
    "resumed",
    "releases",
    "released",
    "diverts",
    "diverted",
    "redirects",
    "nationalises",
    "nationalizes",
    "embargo",
    "tells",
    "told",
    "informs",
    "informed",
    "notifies",
    "notified",
    "will not receive",
    "will not supply",
    "will not deliver",
    "will get no",
    "get no",
    "no longer supply",
    "no longer receive",
    "hit",
    "hits",
    "struck",
    "strikes",
    "attacked",
    "attacks",
    "bombed",
    "shelled",
    "damaged",
    "destroyed",
    "set ablaze",
    "set on fire",
    "explore",
    "explores",
    "exploring",
    "discuss",
    "discusses",
    "discussing",
    "negotiate",
    "negotiates",
    "negotiating",
    "agree",
    "agrees",
    "agreed",
    "reopen",
    "reopens",
    "reopening",
    "lift",
    "lifts",
    "lifting",
    "ease",
    "eases",
    "easing",
    "restore",
    "restores",
    "restoring",
)
_SUPPLY_FLOW = (
    "crude",
    "oil",
    "gas",
    "lng",
    "diesel",
    "gasoline",
    "petrol",
    "petroleum",
    "fuel",
    "barrels",
    "exports",
    "export",
    "shipments",
    "cargoes",
    "cargo",
    "supply",
    "supplies",
    "output",
    "production",
    "pipeline",
    "refiners",
    "refinery",
    "refineries",
    "tanker",
    "tankers",
    "flows",
    "wheat",
    "grain",
    "shipping",
    "vessel",
    "vessels",
    "strait",
    "canal",
    "convoy",
    "loadings",
    "terminal",
    "berth",
    "port",
    "traffic",
    "transit",
    "transits",
    "bab el-mandeb",
    "bab al-mandab",
    "suez",
    "bosphorus",
    "dardanelles",
    "malacca",
    "panama canal",
    "red sea",
    "persian gulf",
    "blockade",
    "embargo",
    "sea lane",
    "shipping lane",
    "chokepoint",
)
_FLOW_DISRUPTED = (
    "disrupted",
    "disruption",
    "halted",
    "suspended",
    "blocked",
    "blockaded",
    "closed",
    "shut",
    "severed",
    "cut off",
    "stopped",
    "paralysed",
    "paralyzed",
    "restricted",
    "curtailed",
    "diverted",
    "rerouted",
    "restored",
    "resumed",
    "reopened",
    "seized",
    "attacked",
    "struck",
    "damaged",
    "offline",
)


def _starts_with_market_subject(lead: str) -> bool:
    t = (lead or "").lower().strip()
    for name in _MARKET_SUBJECT + ("yield curve", "curve", "spread", "basis", "volatility", "positioning", "flows"):
        if re.match(f"^(?:[a-z][\\w.'-]*\\s+){{0,1}}{re.escape(name)}\\b", t):
            return True
    return False


_FLOW_VOLUME = (
    "traffic",
    "transit",
    "transits",
    "shipments",
    "loadings",
    "cargoes",
    "volumes",
    "throughput",
    "flows",
    "arrivals",
    "departures",
    "exports",
    "imports",
    "vessel",
    "vessels",
    "tanker",
    "tankers",
    "shipping",
)
_VOLUME_DOWN = (
    "falls",
    "fall",
    "fell",
    "drops",
    "drop",
    "dropped",
    "declines",
    "decline",
    "declined",
    "plunges",
    "plunge",
    "plunged",
    "slumps",
    "slump",
    "slumped",
    "collapses",
    "collapse",
    "collapsed",
    "halves",
    "sink",
    "sinks",
    "lowest",
    "low",
    "down",
    "suspended",
    "curtailed",
)


def _starts_with_supply_flow(lead: str) -> bool:
    t = (lead or "").lower().strip()
    for name in _SUPPLY_FLOW:
        if re.match(f"^(?:[a-z][\\w.'-]*\\s+){{0,4}}{re.escape(name)}\\b", t):
            return True
    return False


_FULL_HEADLINE: dict = {}
_MODAL = re.compile(
    "\\b(may|might|could|would|should|plans to|aims to|is set to|expected to|reportedly (?:may|could)|is considering|weighs|weighing|mulls|mulling|fears?|at risk|risk of|concerns?|worries|worried|stokes|stoke|raises fears|sparks fears|jitters)\\b",
    re.I,
)


def _starts_with_supply_actor(lead: str) -> bool:
    t = (lead or "").lower().strip()
    if len(t.split()) <= 2 and _FULL_HEADLINE.get("h"):
        t = _FULL_HEADLINE["h"]
    for name in _SUPPLY_ACTOR:
        if re.match(f"^(?:[a-z][\\w.'-]*\\s+){{0,1}}{re.escape(name)}\\b", t):
            return True
        if re.match(f"^[a-z][\\w.'-]*\\s*(?:and|&|,)\\s+{re.escape(name)}\\b", t):
            return True
    return False


def _starts_with_statistic(lead: str) -> bool:
    t = (lead or "").lower().strip()
    for name in _STATISTIC_NAMES:
        if re.match(f"^(?:[a-z][\\w.'-]*\\s+){{0,2}}{re.escape(name)}\\b", t):
            return True
    return False


def _names_official(text: str) -> bool:
    from newsdesk.quality.events import SPEAKERS

    t = (text or "").lower()
    return any(len(p) > 3 and re.search(f"\\b{re.escape(p)}\\b", t) for p in SPEAKERS)


_PAIR = re.compile("\\b[A-Z]{3}/[A-Z]{3}\\b")
_PAIR_LEAD = re.compile("^\\s*[A-Z]{3}/[A-Z]{3}\\b")


def lead_of(h: str) -> str:
    return re.split("[;–—]|(?<=\\w),\\s+(?=[A-Za-z]{4,}\\s)", h or "")[0].strip() or (h or "")


def _hit(text: str, terms) -> str:
    for t in terms:
        if re.search(f"\\b{re.escape(t.strip())}\\b", text):
            return t
    return ""


_NOT_A_SPEAKER = {
    "analysis",
    "opinion",
    "preview",
    "review",
    "exclusive",
    "update",
    "updates",
    "breaking",
    "comment",
    "commentary",
    "poll",
    "watch",
    "chart",
    "charts",
    "video",
    "live",
    "recap",
    "wrap",
    "outlook",
    "forecast",
    "report",
    "alert",
    "just in",
    "developing",
    "explainer",
    "factbox",
    "timeline",
    "reaction",
}
_ATTRIBUTED = re.compile("^\\s*([A-Z][\\w.'-]+(?:\\s+(?:[a-z]{2,4}\\s+)?[A-Z][\\w.'-]+){0,3})\\s*:\\s*\\S")
_DATELINE_TAIL = {"today", "live", "now", "latest", "update", "updates", "recap", "roundup", "close", "open", "session"}
_MARKET_NAMES = {
    "sensex",
    "nifty",
    "ftse",
    "dax",
    "cac",
    "nikkei",
    "topix",
    "kospi",
    "sensex30",
    "hangseng",
    "nasdaq",
    "dow",
    "s&p",
    "stoxx",
    "ibex",
    "asx",
    "bovespa",
    "bse",
    "nse",
    "index",
    "futures",
    "gold",
    "silver",
    "brent",
    "wti",
    "bitcoin",
    "ether",
    "crypto",
    "forex",
    "markets",
    "market",
}
_POLICY_DOC = (
    "statement",
    "minutes",
    "summary of opinions",
    "deliberations",
    "monetary policy account",
    "account of the monetary policy meeting",
    "monetary policy report",
    "outlook report",
    "beige book",
    "communique",
    "staff projections",
    "economic projections",
    "dot plot",
    "rate decision",
    "policy decision",
    "monetary policy decisions",
)


def is_publication_notice(headline: str) -> str:
    h = (headline or "").strip()
    if not h:
        return ""
    if _PUBLICATION_NOTICE.search(h):
        return "announces that data exists, not what the data says"
    if re.search("\\b(released|published|out now|now available)\\s*[.]?$", h, re.I):
        if not _hit(h.lower(), _POLICY_DOC):
            return "a data series announced as published, with no finding"
    return ""


_COUNTRY_WORDS = {
    "canada",
    "canadian",
    "us",
    "usa",
    "america",
    "american",
    "uk",
    "britain",
    "british",
    "japan",
    "japanese",
    "germany",
    "german",
    "france",
    "french",
    "italy",
    "italian",
    "spain",
    "spanish",
    "switzerland",
    "swiss",
    "australia",
    "australian",
    "china",
    "chinese",
    "eu",
    "europe",
    "european",
    "eurozone",
    "netherlands",
    "dutch",
    "belgium",
    "austria",
    "ireland",
    "portugal",
    "greece",
    "poland",
    "norway",
    "sweden",
    "denmark",
    "finland",
    "india",
    "brazil",
    "mexico",
    "russia",
    "korea",
    "indonesia",
    "turkey",
    "and",
    "the",
}
_MARKET_INDICATOR = tuple(_STATISTIC_NAMES) + (
    "cpi",
    "ppi",
    "pce",
    "nfp",
    "payrolls",
    "jobless claims",
    "claimant count",
    "interest rate",
    "policy rate",
    "bank rate",
    "rate decision",
    "money supply",
    "pmi",
    "ifo",
    "zew",
    "sentix",
    "tertiary industry",
    "machine orders",
    "building permits",
    "housing starts",
    "durable goods",
    "wage growth",
    "earnings growth",
    "productivity",
    "terms of trade",
    "budget balance",
    "deficit",
    "debt",
    "bond yield",
    "yield curve",
    "reserves",
    "intervention",
    "factory gate price",
    "factory gate prices",
    "consumer prices",
    "producer prices",
    "import prices",
    "export prices",
    "wholesale prices",
    "unemployment rate",
    "jobs report",
    "manufacturing output",
    "services output",
    "construction output",
    "business confidence",
    "economic sentiment",
    "bank lending",
    "credit growth",
    "house prices",
    "trade surplus",
    "trade deficit",
    "exports",
    "imports",
    "lending rate",
    "benchmark rate",
    "prime rate",
    "repo rate",
    "deposit rate",
    "cash rate",
    "discount rate",
    "refi rate",
    "overnight rate",
    "loan prime",
    "fed funds",
    "federal funds",
    "sofr",
    "estr",
    "sonia",
    "euribor",
    "libor",
    "bank rate",
    "base rate",
    "official rate",
    "key rate",
    "main refinancing",
    "spread",
    "spreads",
    "bps",
    "basis point",
    "basis points",
    "yields",
    "services activity",
    "manufacturing activity",
    "business activity",
    "factory activity",
    "activity index",
    "diffusion index",
    "philadelphia fed",
    "philly fed",
    "empire state",
    "ism",
    "chicago pmi",
    "richmond fed",
    "dallas fed",
    "kansas city fed",
    "sentiment index",
    "new orders",
    "shipments",
    "backlog",
    "inventories",
)


def is_off_beat_agency_release(headline: str) -> str:
    h = (headline or "").lower()
    if not h:
        return ""
    if _hit(h, _OFFICIAL_DOC) or _hit(h, _POLICY_DOC):
        return ""
    if _hit(h, _MARKET_INDICATOR):
        return ""
    return "an agency release naming no indicator this desk trades"


def _attributed_speaker(headline: str) -> str:
    m = _ATTRIBUTED.match(headline or "")
    if not m:
        return ""
    who = m.group(1).strip()
    words = who.lower().split()
    if who.lower() in _NOT_A_SPEAKER or words[0] in _NOT_A_SPEAKER:
        return ""
    if words[-1] in _DATELINE_TAIL or any(w in _MARKET_NAMES for w in words):
        return ""
    if all(w in _COUNTRY_WORDS for w in words):
        return ""
    return who


_OFFICIAL_DOC = (
    "minutes",
    "summary of opinions",
    "deliberations",
    "outlook report",
    "monetary policy report",
    "beige book",
    "business outlook survey",
    "staff projections",
    "statement",
    "communique",
    "accounts",
    "monetary policy assessment",
    "policy assessment",
    "monetary policy decision",
    "monetary policy decisions",
    "guideline for money market operations",
    "introductory remarks",
    "news conference",
    "press conference",
    "monetary policy statement",
    "rate statement",
    "policy statement",
    "monetary policy summary",
    "policy summary",
    "bank rate decision",
)
_WRAP_MARKERS = (
    "dow jones futures",
    "stock market today",
    "stocks to watch",
    "buy point",
    "buy points",
    "futures rise",
    "futures fall",
    "futures slip",
    "market wrap",
    "markets wrap",
    "stocks close",
    "stocks slip",
    "what to watch today",
    "movers",
    "premarket",
    "pre-market",
    "earnings watch",
    "eye buy",
    "stocks rise",
    "stocks fall",
    "here's what",
    "things to know",
    "market-overview",
    "market overview",
    "market-update",
    "daily-report",
    "daily report",
    "week-ahead",
    "weekly-outlook",
    "session-recap",
)
_HAWKISH = (
    "hawkish",
    "hike",
    "hikes",
    "raises rates",
    "raised rates",
    "tightening",
    "tighten",
    "higher for longer",
    "more hikes",
)
_DOVISH = (
    "dovish",
    "pause",
    "pauses",
    "cut",
    "cuts rates",
    "easing",
    "ease",
    "hold steady",
    "holds rates",
    "on hold",
    "rate pause",
)


def is_market_wrap(source_title: str = "", url: str = "") -> bool:
    t = f"{source_title or ''} {url or ''}".lower()
    return any(m in t for m in _WRAP_MARKERS)


_FUTURE_MARKERS = (
    "tomorrow",
    "next week",
    "next month",
    "later today",
    "this afternoon",
    "this evening",
    "tonight",
    "on monday",
    "on tuesday",
    "on wednesday",
    "on thursday",
    "on friday",
    "due today",
    "later this week",
    "upcoming",
)
_EXPECTATION = (
    "is expected to",
    "are expected to",
    "expected to keep",
    "expected to hold",
    "expected to raise",
    "expected to cut",
    "expected to leave",
    "is set to",
    "are set to",
    "will likely",
    "is likely to",
    "forecast to",
    "due to announce",
    "ahead of",
    "preview",
    "what to expect",
    "looks set to",
    "poised to",
)


def states_expectation_as_fact(headline: str, source_title: str, source_summary: str = "") -> str:
    src = f"{source_title or ''} {source_summary or ''}".lower()
    if not src.strip():
        return ""
    exp = _hit(src, _EXPECTATION)
    if not exp:
        return ""
    if _hit(src, _COMPLETED):
        return ""
    if _hit((headline or "").lower(), _COMPLETED):
        return f"the source is still expecting this ({exp!r}) — it has not happened yet"
    return ""


def contradicts_source(headline: str, source_title: str) -> str:
    h, src = ((headline or "").lower(), (source_title or "").lower())
    if not src:
        return ""
    h_hawk, h_dove = (_hit(h, _HAWKISH), _hit(h, _DOVISH))
    s_hawk, s_dove = (_hit(src, _HAWKISH), _hit(src, _DOVISH))
    if s_hawk and (not s_dove) and h_dove and (not h_hawk):
        return f"source is hawkish ({s_hawk!r}) but the headline says {h_dove!r}"
    if s_dove and (not s_hawk) and h_hawk and (not h_dove):
        return f"source is dovish ({s_dove!r}) but the headline says {h_hawk!r}"
    return ""


# A policy-rate action with the rate's name in between ("holds deposit facility rate at 2%",
# "cuts official cash rate"): the fixed phrases in _COMPLETED only cover "holds rates".
_RATE_ACTION = re.compile(
    "\\b(holds|held|keeps|kept|leaves|left|raises|raised|cuts|cut|lowers|lowered|hikes|hiked|lifts|lifted|reduces|reduced)\\s+(?:(?:its|the|key|main|benchmark|policy|official|deposit|facility|refinancing|bank|cash|overnight|interest|three|lending|base|federal|funds)\\s+){1,4}rates?\\b"
)


def classify_item(
    headline: str, summary: str = "", source_category: str = "", source_title: str = "", url: str = ""
) -> tuple:
    h = (headline or "").lower().strip()
    if not h:
        return ("irrelevant", "drop", "empty headline")
    _FULL_HEADLINE["h"] = h
    if _hit(h, _NOT_MARKET_DATA):
        return ("background", "hold", "a statistical release that does not move FX")
    if _RELEASE_NOTICE.search(headline or ""):
        return ("preview", PLACEMENT["preview"], "announces a release, does not report one")
    if _PUBLICATION_NOTICE.search(headline or ""):
        return ("background", "hold", "announces that data exists, not what the data says")
    bad = contradicts_source(headline, source_title)
    if bad:
        return ("irrelevant", "drop", f"contradicts its own source — {bad}")
    unfounded = states_expectation_as_fact(headline, source_title, summary)
    if unfounded:
        return ("irrelevant", "drop", f"reports a forecast as fact — {unfounded}")
    _future = _hit(h, _FUTURE_MARKERS)
    if _future:
        _tail = h[len(lead_of(h)) :]
        if _hit(_tail, _COMPLETED) or _hit(lead_of(h), _COMPLETED):
            return (
                "background",
                "hold",
                f"a future event ({_future!r}) written in the present tense — one event per headline",
            )
    if is_market_wrap(source_title, url):
        return ("background", "hold", "lifted from a retail equity round-up")
    if _PAIR_LEAD.match(headline or "") or (_PAIR.search(headline or "") and _NUM.search(lead_of(h))):
        return ("technical-analysis", PLACEMENT["technical-analysis"], "a currency pair is the subject, not an actor")
    if _hit(h, ("economic calendar", "calendar alert", "week ahead", "day ahead", "events to watch", "diary")):
        return ("preview", PLACEMENT["preview"], "a calendar notice, not a result")
    if re.search("\\b(forecast|outlook|prediction|price target)\\s*[:\\-]", headline or "", re.I) or re.match(
        "^[A-Za-z/\\- ]{3,28}\\s+forecast\\b", headline or "", re.I
    ):
        return ("analysis", PLACEMENT["analysis"], "a forecast column")
    tech = _hit(h, _TECHNICAL)
    if tech:
        return ("technical-analysis", PLACEMENT["technical-analysis"], f"chart material ({tech!r})")
    who = _attributed_speaker(headline)
    if who:
        return ("official-comment", PLACEMENT["official-comment"], f"attributed to {who}")
    doc = _hit(h, _OFFICIAL_DOC)
    if doc:
        return ("data-release", PLACEMENT["data-release"], f"official document ({doc!r})")
    lead = re.split("[;–—]|(?<=\\w),\\s+(?=[A-Za-z]{4,}\\s)", h)[0].strip() or h
    if _FORECAST_CHANGE.search(lead):
        return ("bank-forecast-change", PLACEMENT["bank-forecast-change"], "an institution revised its call")
    act = _RATE_ACTION.search(lead)
    if act and (not _hit(lead, _SPECULATIVE)) and (not _PREVIEW.search(h)):
        return ("breaking", PLACEMENT["breaking"], f"official rate action ({act.group(0)!r})")
    done = _hit(lead, _COMPLETED)
    spec = _hit(lead, _SPECULATIVE)
    if _starts_with_statistic(lead_of(h)) and (not (_PREVIEW.search(h) and (not done))):
        return ("data-release", PLACEMENT["data-release"], "a statistic is the subject")
    if not spec and (not _MODAL.search(h)) and (not _is_labelled_piece(h)) and _starts_with_supply_actor(lead_of(h)):
        act = _hit(h, _SUPPLY_ACTION)
        flow = _hit(h, _SUPPLY_FLOW)
        if act and flow:
            return ("breaking", PLACEMENT["breaking"], f"a producer acted on physical supply ({act!r} {flow!r})")
    if not spec and (not _MODAL.search(h)) and (not _is_labelled_piece(h)) and _starts_with_supply_flow(lead_of(h)):
        brk = _hit(h, _FLOW_DISRUPTED)
        if brk:
            return ("breaking", PLACEMENT["breaking"], f"physical supply was interrupted ({brk!r})")
        if _hit(lead_of(h), _FLOW_VOLUME) and _hit(h, _VOLUME_DOWN):
            return ("breaking", PLACEMENT["breaking"], "throughput through a supply route fell")
    subj = _hit(lead, _MARKET_SUBJECT)
    verb = _hit(lead, _MOVE_VERB)
    if subj and verb:
        shock = _hit(h, _SHOCK)
        if shock:
            return ("breaking", PLACEMENT["breaking"], f"price move on an external shock ({shock!r})")
        return ("market-reaction", PLACEMENT["market-reaction"], f"price move ({subj} {verb})")
    if _PREVIEW.search(lead) and (not done):
        return ("preview", PLACEMENT["preview"], "scheduled event, no result yet")
    if _PREVIEW.search(h) and (not done):
        return ("preview", PLACEMENT["preview"], "announces when something will happen")
    if spec and (not done):
        return ("analysis", PLACEMENT["analysis"], f"hedged claim ({spec!r})")
    if done:
        if _hit(
            lead,
            (
                "raises rates",
                "cuts rates",
                "holds rates",
                "raises rate",
                "cuts rate",
                "holds rate",
                "hikes rates",
                "leaves rates",
                "keeps rates",
                "issues",
                "votes",
                "voted",
                "intervened",
            ),
        ):
            return ("breaking", PLACEMENT["breaking"], f"official action ({done!r})")
        if _NUM.search(lead):
            return ("data-release", PLACEMENT["data-release"], f"figure reported ({done!r})")
        if re.search(
            "\\b(hawkish|dovish|mixed|conflicting|tightening|easing|policy|rate|market|technical)\\s+signals\\b", lead
        ):
            return ("market-reaction", PLACEMENT["market-reaction"], "a reading of signals, not a statement")
        if _starts_with_market_subject(lead):
            return ("analysis", PLACEMENT["analysis"], f"a market cannot make a statement ({done!r})")
        return ("official-comment", PLACEMENT["official-comment"], f"attributable statement ({done!r})")
    if _NUM.search(lead) and _hit(h, _MARKET_INDICATOR):
        return ("data-release", PLACEMENT["data-release"], "reports a figure")
    if _AGENCY_TITLE.search(headline or "") and _hit(h, _STATISTIC_NAMES):
        return ("data-release", PLACEMENT["data-release"], "an agency release title")
    if _hit(h, _SPEECH_EVENT) and (_names_official(h) or _hit(h, _CB_WORDS)):
        return ("official-comment", PLACEMENT["official-comment"], "a named official is speaking")
    return ("background", PLACEMENT["background"], "no new verifiable development")


def classify(headline: str, summary: str = "", source_category: str = "") -> tuple:
    k, place, why = classify_item(headline, summary, source_category)
    return ("news" if place == "story" else k, why)


def may_open_story(headline: str, summary: str = "", source_category: str = "") -> bool:
    return classify_item(headline, summary, source_category)[1] == "story"


_ENERGY_DOMAIN = (
    "oil",
    "crude",
    "gas",
    "lng",
    "brent",
    "wti",
    "opec",
    "opec+",
    "refinery",
    "refineries",
    "refiners",
    "pipeline",
    "tanker",
    "tankers",
    "barrels",
    "diesel",
    "gasoline",
    "fuel",
    "bab el-mandeb",
    "bab al-mandab",
    "suez",
    "red sea",
    "persian gulf",
    "strait",
    "blockade",
    "embargo",
    "shipping",
    "chokepoint",
    "gazprom",
    "rosneft",
    "adnoc",
    "houthi",
    "houthis",
    "nord stream",
)
_PRICE_SUBJECT = (
    "brent",
    "wti",
    "crude",
    "oil",
    "gas",
    "natural gas",
    "gasoline",
    "diesel",
    "futures",
    "prices",
    "price",
)


def is_energy_domain(headline: str) -> bool:
    return bool(_hit((headline or "").lower(), _ENERGY_DOMAIN))


_FISCAL_DOMAIN = (
    "budget",
    "deficit",
    "fiscal",
    "spending cuts",
    "austerity",
    "savings",
    "sovereign debt",
    "public debt",
    "debt crisis",
    "debt ceiling",
    "debt limit",
    "credit rating",
    "downgrade",
    "downgrades",
    "upgrade",
    "moody's",
    "fitch",
    "s&p global",
    "rating agency",
    "outlook to negative",
    "bond auction",
    "finance minister",
    "budget minister",
    "chancellor",
    "treasury secretary",
)


def is_fiscal_domain(headline: str) -> bool:
    return bool(_hit((headline or "").lower(), _FISCAL_DOMAIN))


_POLITICAL_RESULT = (
    "election",
    "elections",
    "referendum",
    "vote",
    "wins control",
    "win control",
    "majority",
    "house",
    "senate",
    "congress",
    "parliament",
    "coalition",
    "no-confidence",
    "no confidence",
    "resigns",
    "resignation",
    "impeach",
    "impeached",
    "sworn in",
    "snap election",
    "prime minister",
    "chancellor",
    "president-elect",
)
_CORPORATE_ACTION = re.compile(
    "\\b(reinstat\\w+|appoints?|appointed|names? (new )?(ceo|chief|chair)|resigns?|resigned|steps? down|ousts?|ousted|fires?|fired|sacks?|sacked|returns? as (ceo|chief|chair)|(ceo|chief executive)\\b[^.;]{0,30}\\breturns?|acquires?|acquired|agrees? to (buy|acquire|merge)|merger|takeover bid|files? for bankruptcy|bankruptcy filing|blacklists?|blacklisted|delist\\w*|dies|died|dead at \\d+|passes away|passed away)\\b",
    re.I,
)


def is_corporate_action(headline: str) -> bool:
    return bool(_CORPORATE_ACTION.search(headline or ""))


def is_political_result(headline: str) -> bool:
    return bool(_hit((headline or "").lower(), _POLITICAL_RESULT))


def _leads_with_price(headline: str) -> bool:
    t = (headline or "").lower().strip()
    for name in _PRICE_SUBJECT:
        if re.match(f"^(?:[a-z][\\w.'-]*\\s+){{0,2}}{re.escape(name)}\\b", t):
            rest = t[len(name) :].lstrip()
            if not rest.startswith(
                (
                    "tanker",
                    "refiner",
                    "pipeline",
                    "terminal",
                    "field",
                    "facility",
                    "infrastructure",
                    "shipment",
                    "export",
                    "supply",
                    "output",
                )
            ):
                return True
    return False


def _is_labelled_piece(headline: str) -> bool:
    t = (headline or "").lower().strip()
    m = re.match("^([a-z][a-z &'-]{1,24}):", t)
    if m and (m.group(1).strip() in _NOT_A_SPEAKER or m.group(1).split()[0] in _NOT_A_SPEAKER):
        return True
    return bool(re.match("^(what|why|how|who|when|where|is|are|can|could|should|will|does|do)\\b", t)) or "?" in t


_EMPTY_REMARKS = re.compile(
    "\\b(did not|didn't|does not|doesn't|declined to|failed to)\\s+(disclose|give|offer|provide|signal|comment on|discuss|address|reveal|share)\\b[^.]{0,60}\\b(policy|signals?|guidance|outlook|forecasts?|rates?|interest|monetary)\\b|\\b(no|without)\\s+(new\\s+|fresh\\s+|specific\\s+|clear\\s+)*(policy\\s+)?(signals?|guidance|hints?)\\b|\\bnothing new\\b",
    re.I,
)


def gate_verdict(
    headline: str,
    summary: str = "",
    *,
    market_impact: bool = False,
    source_category: str = "",
    source_title: str = "",
    url: str = "",
) -> tuple:
    klass, place, why = classify_item(headline, summary, source_category, source_title=source_title, url=url)
    if klass == "official-comment" and _EMPTY_REMARKS.search(summary or ""):
        return ("background", PLACEMENT["background"], "the summary says the remarks carried nothing new")
    if (
        place != "story"
        and klass == "background"
        and market_impact
        and (
            is_energy_domain(headline)
            or is_fiscal_domain(headline)
            or is_political_result(headline)
            or is_corporate_action(headline)
        )
        and (not _MODAL.search((headline or "").lower()))
        and (not _leads_with_price(headline))
        and (not _is_labelled_piece(headline))
    ):
        return (
            "breaking",
            PLACEMENT["breaking"],
            f"energy, sovereign debt, a political result or a corporate action the model rated market-moving; the rule did not recognise the phrasing ({why})",
        )
    return (klass, place, why)


_RESEARCH_PUBLICATION = re.compile(
    "(^\\s*\\((?:boj|bis|imf|ecb|fed|boe|snb|rba|boc)\\s+(?:review|research|working paper|discussion paper|economic letter|bulletin)\\)|\\b(working paper|discussion paper|staff paper|research paper|economic letter|economic commentary|research note|occasional paper|technical paper|staff report|research series|review series)\\b|^\\s*(boj|bis|imf|ecb) (review|research)\\s*:)",
    re.I,
)


def is_research_publication(headline: str) -> str:
    return "a research publication, not a policy release" if _RESEARCH_PUBLICATION.search(headline or "") else ""


def is_not_a_release(headline: str) -> str:
    return is_publication_notice(headline) or is_research_publication(headline)
