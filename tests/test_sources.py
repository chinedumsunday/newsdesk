from __future__ import annotations

import json
from datetime import timedelta
from email.utils import format_datetime

from newsdesk.sources import calendar as calsrc
from newsdesk.sources.rss import parse_feed
from newsdesk.storage import utcnow

# Feed fixtures are rendered relative to now: D is yesterday's date.
_D = (utcnow() - timedelta(days=1)).replace(hour=13, minute=30, second=0, microsecond=0)
D = _D.strftime("%Y-%m-%d")

RSS1 = b"""<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/"
         xmlns:dc="http://purl.org/dc/elements/1.1/">
  <channel rdf:about="https://bank.example/feed"><title>Bank</title></channel>
  <item rdf:about="https://bank.example/press/1">
    <title>Bank holds policy rate at 2.25%</title>
    <link>https://bank.example/press/1</link>
    <description>The Governing Council held the policy rate.</description>
    <dc:date>{D}T09:45:00-05:00</dc:date>
  </item>
</rdf:RDF>""".replace(b"{D}", D.encode())

RSS2 = b"""<rss version="2.0"><channel><item><title>A <b>bold</b> title</title><link>https://x.example/a</link>
<guid>g1</guid><pubDate>{RFC}</pubDate><description>&lt;p&gt;Body&lt;/p&gt;</description>
</item></channel></rss>""".replace(b"{RFC}", format_datetime(_D).encode())

ATOM = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Atom item</title>
<link rel="alternate" href="https://x.example/atom"/><id>tag:1</id><updated>{D}T10:00:00Z</updated>
<summary>S</summary></entry></feed>""".replace(b"{D}", D.encode())


def test_rss1_rdf_feeds_parse():
    rows = parse_feed(RSS1)
    assert len(rows) == 1 and rows[0]["title"] == "Bank holds policy rate at 2.25%"
    assert rows[0]["url"] == "https://bank.example/press/1" and rows[0]["published"].startswith(D)


def test_rss2_and_atom_parse():
    r2, a = parse_feed(RSS2)[0], parse_feed(ATOM)[0]
    assert r2["title"] == "A bold title" and r2["summary"] == "Body" and r2["key"] == "g1"
    assert a["url"] == "https://x.example/atom" and a["key"] == "tag:1"


def test_calendar_rows(tmp_path):
    p = tmp_path / "cal.json"
    p.write_text(
        json.dumps(
            [
                {
                    "title": "CPI y/y",
                    "country": "USD",
                    "date": f"{D}T08:30:00-05:00",
                    "impact": "High",
                    "forecast": "3.3%",
                    "previous": "3.2%",
                    "actual": "-",
                },
                {"title": "", "country": "USD", "date": f"{D}T08:30:00-05:00"},
            ]
        )
    )
    rows = calsrc.CalendarSource({"name": "c", "url": f"file://{p}"}).fetch()
    assert len(rows) == 1
    e = rows[0]
    assert e["region"] == "US" and e["event_type"] == "cpi" and e["actual"] is None
    assert e["scheduled_at"] == f"{D}T13:30:00+00:00"


def test_calendar_id_stable_when_time_moves_within_day(tmp_path):
    def one(when):
        p = tmp_path / "c.json"
        p.write_text(json.dumps([{"title": "GDP q/q", "country": "GBP", "date": when}]))
        return calsrc.CalendarSource({"name": "c", "url": f"file://{p}"}).fetch()[0]["id"]

    assert one(f"{D}T07:00:00+00:00") == one(f"{D}T09:30:00+00:00")


class _R:
    def __init__(self, code, headers=None):
        self.status_code, self.headers = code, headers or {}


class _Sess:
    def __init__(self, *codes, headers=None):
        self.codes, self.headers, self.calls = list(codes), headers or {}, 0

    def request(self, *a, **k):
        self.calls += 1
        return _R(self.codes.pop(0), self.headers)


def test_retry_with_backoff_then_success():
    from newsdesk import net

    slept = []
    s = _Sess(503, 502, 200)
    assert net.request("GET", "https://h.test/x", session=s, sleep=slept.append).status_code == 200
    assert s.calls == 3 and len(slept) == 2 and slept[1] >= slept[0] * 0.9


def test_long_retry_after_fails_fast_instead_of_stalling():
    import pytest

    from newsdesk import net

    slept = []
    with pytest.raises(net.FetchError) as ei:
        net.request("GET", "https://h.test/x", session=_Sess(429, headers={"Retry-After": "300"}), sleep=slept.append)
    assert slept == [] and ei.value.retry_after == 300 and ei.value.status == 429


def test_4xx_is_not_retried():
    import pytest

    from newsdesk import net

    s = _Sess(404)
    with pytest.raises(net.FetchError):
        net.request("GET", "https://h.test/x", session=s, sleep=lambda _: None)
    assert s.calls == 1


def test_rate_limited_source_is_skipped_until_retry_after(cfg, store, monkeypatch):
    from newsdesk import net
    from newsdesk.sources import runner

    def boom(*a, **k):
        e = net.FetchError("429", 429)
        e.retry_after = 600
        raise e

    monkeypatch.setattr(net, "get", boom)
    cfg.data["sources"] = [{"name": "Cal", "type": "rss", "url": "https://h.test/feed"}]
    assert runner.ingest(cfg, store, force=True)["errors"] == 1
    assert runner.ingest(cfg, store, force=True)["sources"] == 0  # still backing off
