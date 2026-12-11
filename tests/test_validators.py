from __future__ import annotations

from datetime import timedelta

from newsdesk.approval.review import evaluate
from newsdesk.quality import validators
from newsdesk.storage import iso, utcnow

from .conftest import make_item


def gates(fails):
    return [g for g, _ in fails]


def test_category_must_match_content(cfg):
    it = make_item(klass="market-reaction", placement="update", category="Breaking", headline="Dollar Slips")
    assert gates(validators.check_category(it, cfg, {})) == ["category_mismatch"]


def test_category_lane_only_for_lane_sources(cfg):
    ta = make_item(
        klass="technical-analysis",
        placement="hold",
        headline="EUR/USD Tests 1.10 Resistance",
        meta={"lane": "technical"},
    )
    ctx = {}
    assert validators.check_category(ta, cfg, ctx) == [] and ctx["category"] == "Technical Analysis"
    ta2 = make_item(klass="technical-analysis", placement="hold", headline="EUR/USD Tests 1.10 Resistance")
    assert gates(validators.check_category(ta2, cfg, {})) == ["category_mismatch"]


def test_lane_item_is_not_low_value(cfg):
    ta = make_item(
        klass="technical-analysis",
        placement="hold",
        headline="EUR/USD Tests 1.10 Resistance",
        meta={"lane": "technical"},
    )
    ctx = {"category": "Technical Analysis"}
    assert validators.check_value(ta, cfg, ctx) == []


def test_value_gate(cfg):
    assert gates(validators.check_value(make_item(placement="drop", klass="irrelevant"), cfg, {})) == ["irrelevant"]
    assert gates(validators.check_value(make_item(placement="update", klass="preview"), cfg, {})) == [
        "update_without_story"
    ]
    assert gates(validators.check_value(make_item(market_impact=False), cfg, {})) == ["not_market_moving"]
    assert validators.check_value(make_item(market_impact=False, meta={"official": True}), cfg, {}) == []


def _cal(store, etype="cpi", region="US", minutes_ago=30, actual="3.4%"):
    store.conn.execute(
        "INSERT INTO calendar_events (id, title, region, currency, event_type, scheduled_at, impact, actual, source, fetched_at)"
        " VALUES (?, 'CPI y/y', ?, 'USD', ?, ?, 'High', ?, 'cal', ?)",
        (f"e{minutes_ago}{etype}", region, etype, iso(utcnow() - timedelta(minutes=minutes_ago)), actual, iso()),
    )


def _cpi(**kw):
    base = dict(
        klass="data-release",
        title="US CPI rises to 3.4%",
        summary="US consumer prices rose 3.4% y/y",
        headline="US CPI Rises to 3.4%",
        event_key="cpi:US:" + utcnow().strftime("%Y-%m-%d"),
        published_at=iso(utcnow() - timedelta(minutes=20)),
    )
    base.update(kw)
    return make_item(**base)


def test_calendar_verified(cfg, store):
    _cal(store)
    ctx = {}
    assert validators.check_calendar(_cpi(), cfg, ctx, store=store) == [] and ctx["calendar_event"]


def test_calendar_no_event_held(cfg, store):
    _cal(store, etype="gdp")
    assert gates(validators.check_calendar(_cpi(), cfg, {}, store=store)) == ["calendar_unverified"]


def test_calendar_result_before_release_held(cfg, store):
    _cal(store, minutes_ago=-60)
    assert gates(validators.check_calendar(_cpi(), cfg, {}, store=store)) == ["before_release"]


def test_calendar_figure_mismatch_held(cfg, store):
    _cal(store, actual="3.6%")
    assert gates(validators.check_calendar(_cpi(), cfg, {}, store=store)) == ["figure_mismatch"]


def test_calendar_empty_calendar_held(cfg, store):
    assert gates(validators.check_calendar(_cpi(), cfg, {}, store=store)) == ["calendar_unverified"]


def test_official_source_needs_no_calendar(cfg, store):
    assert validators.check_calendar(_cpi(meta={"official": True}), cfg, {}, store=store) == []


def test_boilerplate_held(cfg):
    it = make_item(
        title="Fed holds",
        summary="Fed holds",
        headline="Fed Holds Rates",
        body="Fed held rates. This article is for informational purposes only.",
    )
    assert "boilerplate" in gates(validators.check_integrity(it, cfg, {}))


def test_clean_item_passes_everything(cfg, store):
    it = make_item(
        title="Spain unveils budget with 12 billion euros of measures",
        summary="Spain presented its budget with 12 billion euros of new measures.",
        headline="Spain Unveils Budget With 12 Billion Euros of Measures",
        body="Spain presented its budget with 12 billion euros of new measures.",
        tags=["EUR"],
        meta={"signals": ["fiscal:budget"]},
    )
    fails, ctx = evaluate(it, cfg, store)
    assert fails == [] and ctx["category"] == "Breaking"


def test_all_failures_reported_not_just_first(cfg, store):
    stamp = utcnow().strftime("%d/%m/%Y")
    it = make_item(
        title=f"Press release {stamp}", headline=f"Press Release {stamp}", tags=[], klass="background", placement="hold"
    )
    fails, _ = evaluate(it, cfg, store)
    assert {"no_tag", "placeholder_title"} <= set(gates(fails))
