"""Official release calendar from FRED release dates (``type: fred_calendar``).

The agency schedule is the authority for *when* a US release happens; a third-party
calendar can be late or wrong. Rows land in ``calendar_events`` next to the main
calendar, so calendar verification, the tier-1 SLA monitor and the release racer
all see them.

    - name: FRED release dates
      type: fred_calendar
      api_key_env: FRED_API_KEY       # FRED only accepts the key as a query parameter;
                                      # every log line and error message is redacted
      days_ahead: 14
      releases:                       # FRED release name → event type / impact / local time
        Employment Situation: {event_type: nfp, impact: High, time: "08:30"}

FRED gives the date only; the time comes from ``releases`` (America/New_York).
"""

from __future__ import annotations

import hashlib
import os
from datetime import date, datetime, timedelta
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from newsdesk import net
from newsdesk.sources.base import register

FRED_URL = "https://api.stlouisfed.org/fred/releases/dates"
NY = ZoneInfo("America/New_York")

DEFAULT_RELEASES = {
    "Employment Situation": {"event_type": "nfp", "impact": "High", "time": "08:30"},
    "Consumer Price Index": {"event_type": "cpi", "impact": "High", "time": "08:30"},
    "Producer Price Index": {"event_type": "ppi", "impact": "Medium", "time": "08:30"},
    "Gross Domestic Product": {"event_type": "gdp", "impact": "High", "time": "08:30"},
    "Personal Income and Outlays": {"event_type": "pce", "impact": "High", "time": "08:30"},
    "Advance Monthly Sales for Retail and Food Services": {
        "event_type": "retail-sales",
        "impact": "High",
        "time": "08:30",
    },
    "Unemployment Insurance Weekly Claims Report": {
        "event_type": "jobless-claims",
        "impact": "Medium",
        "time": "08:30",
    },
}


def rows_from(payload: dict, releases: dict, source: str) -> list[dict]:
    out = []
    for r in payload.get("release_dates") or []:
        spec = releases.get(r.get("release_name", ""))
        if not spec:
            continue
        hh, mm = (int(x) for x in spec.get("time", "08:30").split(":"))
        d = date.fromisoformat(r["date"])
        when = datetime(d.year, d.month, d.day, hh, mm, tzinfo=NY).astimezone(ZoneInfo("UTC"))
        title = r["release_name"]
        out.append(
            {
                "id": hashlib.sha1(f"fred|{title}|{d}".encode()).hexdigest()[:16],
                "title": title,
                "currency": "USD",
                "region": "US",
                "event_type": spec.get("event_type", ""),
                "scheduled_at": when.isoformat(timespec="seconds"),
                "impact": spec.get("impact", ""),
                "actual": None,
                "forecast": None,
                "previous": None,
                "source": source,
            }
        )
    return out


@register("fred_calendar")
class FredCalendarSource:
    calendar = True

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.name = cfg["name"]

    def fetch(self) -> list[dict]:
        key = os.environ.get(self.cfg.get("api_key_env", "FRED_API_KEY"), "")
        if not key:
            raise RuntimeError(f"{self.cfg.get('api_key_env', 'FRED_API_KEY')} is not set")
        today = date.today()
        q = {
            "api_key": key,
            "file_type": "json",
            "include_release_dates_with_no_data": "true",
            "realtime_start": (today - timedelta(days=1)).isoformat(),
            "realtime_end": (today + timedelta(days=int(self.cfg.get("days_ahead", 14)))).isoformat(),
            "limit": 1000,
            "sort_order": "asc",
        }
        payload = net.get(f"{self.cfg.get('url') or FRED_URL}?{urlencode(q)}", timeout=20, rate_per_minute=30).json()
        return rows_from(payload, self.cfg.get("releases") or DEFAULT_RELEASES, self.name)
