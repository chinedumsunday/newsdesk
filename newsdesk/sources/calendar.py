"""Economic calendar adapter (generic JSON).

The default field names match the widely used weekly-calendar JSON layout
(title / country / date / impact / forecast / previous / actual). Override with
``fields:`` for another provider. Events feed calendar verification, the Tier-1
SLA monitor and ``newsdesk today``.
"""

from __future__ import annotations

import hashlib

from newsdesk import net
from newsdesk.processing.timeparse import to_iso
from newsdesk.quality import events as ev
from newsdesk.sources.base import register
from newsdesk.sources.jsonapi import dig

CCY_REGION = {
    "USD": "US",
    "EUR": "EU",
    "GBP": "GB",
    "JPY": "JP",
    "CAD": "CA",
    "AUD": "AU",
    "NZD": "NZ",
    "CHF": "CH",
    "CNY": "CN",
}

DEFAULT_FIELDS = {
    "title": "title",
    "currency": "country",
    "time": "date",
    "impact": "impact",
    "actual": "actual",
    "forecast": "forecast",
    "previous": "previous",
}


def event_type_of(title: str) -> str:
    return ev._event_type(ev._norm(title)) or ""


@register("calendar")
class CalendarSource:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.name = cfg["name"]

    def fetch(self) -> list[dict]:
        r = net.get(
            self.cfg["url"],
            timeout=self.cfg.get("timeout", 20),
            rate_per_minute=self.cfg.get("rate_limit_per_minute", 2),
        )
        data = r.json()
        rows = dig(data, self.cfg["items_path"]) if self.cfg.get("items_path") else data
        f = {**DEFAULT_FIELDS, **(self.cfg.get("fields") or {})}
        out = []
        for row in rows or []:
            title = str(dig(row, f["title"]) or "").strip()
            when = to_iso(dig(row, f["time"]))
            if not title or not when:
                continue
            ccy = str(dig(row, f["currency"]) or "").upper()
            region = CCY_REGION.get(ccy, ccy)
            etype = event_type_of(title)
            if etype:
                etype = ev._merge_same_release(etype, region)
            # Keyed by day, not minute: a release rescheduled within the day updates its row
            # instead of leaving a stale copy that would "verify" the wrong time.
            eid = hashlib.sha1(f"{title}|{ccy}|{when[:10]}".encode()).hexdigest()[:16]
            out.append(
                {
                    "id": eid,
                    "title": title,
                    "currency": ccy,
                    "region": region,
                    "event_type": etype,
                    "scheduled_at": when,
                    "impact": str(dig(row, f["impact"]) or ""),
                    "actual": _s(dig(row, f["actual"])),
                    "forecast": _s(dig(row, f["forecast"])),
                    "previous": _s(dig(row, f["previous"])),
                    "source": self.name,
                }
            )
        return out


_MISSING = {"", "-", "—", "–", "n/a", "na", "null", "none", "tbd", "."}


def _s(v):
    """A calendar value, or None when the feed marks it missing ."""
    if v is None:
        return None
    v = str(v).strip()
    return None if v.lower() in _MISSING else v
