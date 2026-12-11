"""Normalise stage: clean title/summary, canonical URL, UTC publish time, age check."""

from __future__ import annotations

import html
import re
from datetime import timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from newsdesk.approval.state import State
from newsdesk.processing.timeparse import parse_time
from newsdesk.storage import Store, parse_iso, utcnow

_TRACKING = re.compile(r"^(utm_|fbclid$|gclid$|mc_cid$|mc_eid$|ref$|ref_src$|cmpid$|ocid$|taid$|guccounter$)", re.I)
_WIRE_SUFFIX = re.compile(
    r"\s+[-–|]\s+(Reuters|Bloomberg|CNBC|AP|AFP|MarketWatch|Investing\.com|"
    r"Yahoo Finance|Financial Times|WSJ|The Wall Street Journal)\s*$",
    re.I,
)


def normalise_url(url: str) -> str:
    """Canonical form for dedup: lower-case host without www, no scheme, no
    fragment, no tracking parameters, no trailing slash, AMP paths folded."""
    if not url:
        return ""
    try:
        p = urlsplit(url.strip())
    except ValueError:
        return url.strip().lower()
    host = (p.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    path = re.sub(r"/amp/?$|/amp(?=/)", "", p.path or "").rstrip("/")
    if path.endswith(".amp"):
        path = path[:-4]
    query = urlencode(
        sorted(
            (k, v)
            for k, v in parse_qsl(p.query, keep_blank_values=False)
            if not _TRACKING.match(k) and k.lower() != "outputtype"
        )
    )
    return urlunsplit(("", host, path, query, "")).lstrip("/")


def clean_title(title: str) -> str:
    t = html.unescape(title or "")
    t = re.sub(r"\s+", " ", t).strip()
    t = _WIRE_SUFFIX.sub("", t)
    return t.strip(" -–|")


def run(cfg, store: Store, limit: int = 500) -> int:
    max_age = timedelta(hours=float(cfg.get("app.max_item_age_hours", 12)))
    n = 0
    for it in reversed(store.items(state=State.NEW.value, limit=limit)):
        title = clean_title(it["title"])
        if not title:
            store.transition(it["id"], State.HELD, stage="normalise", gate="empty", reason="no title after cleaning")
            continue
        pub = parse_time(it.get("published_at"))
        fetched = parse_iso(it["fetched_at"]) or utcnow()
        note = ""
        if pub is None:
            pub, note = fetched, "no publish time in source; using fetch time"
        elif pub > fetched + timedelta(minutes=10):
            pub, note = fetched, "publish time in the future; using fetch time"
        fields = dict(
            title=title,
            summary=re.sub(r"\s+", " ", it.get("summary") or "").strip(),
            norm_url=normalise_url(it.get("url") or ""),
            published_at=pub.isoformat(timespec="seconds"),
        )
        if fetched - pub > max_age:
            store.transition(
                it["id"],
                State.HELD,
                stage="normalise",
                gate="age",
                reason=f"published {pub:%Y-%m-%d %H:%M} UTC, older than {max_age} at ingest "
                "(an old story resurfacing is not news)",
                **fields,
            )
            continue
        store.transition(it["id"], State.NORMALISED, stage="normalise", reason=note, **fields)
        n += 1
    store.beat("normalise")
    return n
