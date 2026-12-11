"""Quality rules: one test per failure mode the pipeline is built to prevent.

Every case feeds the bad input a news pipeline typically meets (a preview written as a
result, an update about something else, a restart that loses state, ...) and checks
the rule handles it. All names and organisations not in the public-institution
examples are fictional; all dates are relative to now.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

from newsdesk.approval import actions
from newsdesk.approval.state import State
from newsdesk.features.focus import Focus
from newsdesk.monitoring import health, heartbeat
from newsdesk.monitoring.notify import Notifier
from newsdesk.processing import normalise, signals, timeparse
from newsdesk.publishing import publisher
from newsdesk.publishing.base import PublishResult, payload_for
from newsdesk.quality import classify, corrections, dedup, events, figures, validators
from newsdesk.sources import calendar as calsrc
from newsdesk.sources import rss
from newsdesk.storage import iso, utcnow

from .conftest import insert, make_item
from .helpers import FakeAdapter

NOW = utcnow().replace(hour=13, minute=30, second=0, microsecond=0)
T = NOW.isoformat()
DAY = NOW.strftime("%Y-%m-%d")
CPI_KEY = f"cpi:US:{DAY}"
PREV_MONTH = (NOW.replace(day=1) - timedelta(days=1)).strftime("%B")
THIS_MONTH = NOW.strftime("%B")


def fig(head, title, summary="", body=""):
    return figures.check_figures({"headline": head, "summary": body}, {"title": title, "summary": summary})


def integrity(cfg, **kw):
    return [g for g, _ in validators.check_integrity(make_item(**kw), cfg, {})]


def key(title, summary=""):
    return dedup.event_key_for(make_item(title=title, headline=title, summary=summary, published_at=T, tags=[]))


# ── LLM output: figures, names, dates, invented content ─────────────────────


def test_preview_figures_not_published_as_actual(cfg):
    it = make_item(
        title="US CPI seen at 3.5% ahead of Friday's data",
        summary="Economists expect inflation of 3.5% in the report due Friday; a preview.",
        headline="US Inflation Seen at 3.5% Ahead of Friday's Data",
        klass="data-release",
    )
    fields, _ = corrections.correct(it, cfg)
    it.update(fields)
    assert "preview_as_result" in [g for g, _ in validators.check_integrity(it, cfg, {})]


def test_private_payroll_estimate_not_labelled_as_official_report():
    r = fig(f"US Payrolls Rise by 150K in {PREV_MONTH}", f"ADP: private employers added 150,000 jobs in {PREV_MONTH}")
    assert "ADP" in r["headline"]


def test_comparison_uses_revised_prior():
    r = fig("US Retail Sales Rise to 0.5% From 0.3%", "US Retail Sales 0.5% vs Prev: 0.3% Prev R: 0.1%")
    assert "0.1%" in r["headline"] and "0.3%" not in r["headline"]


def test_holds_corrected_when_figure_moved():
    r = fig("Canada Unemployment Rate Holds at 6.5%", "Canada unemployment rate 6.5%, previous 6.3%")
    assert r["headline"] == "Canada Unemployment Rate Rises to 6.5%"


def test_direction_verb_matches_figures():
    assert fig("UK Inflation Rises from 3.8% to 3.6%", "UK CPI 3.6% vs 3.8% prior")["headline"].startswith(
        "UK Inflation Slows"
    )


def test_headline_uses_reference_month_not_release_month():
    out = fig("US CPI Rises 3.4% in December", "US CPI rose 3.4% in November")["headline"]
    assert "November" in out and "December" not in out


def test_unsourced_first_name_removed(cfg):
    r = fig(
        "Fed's Hale Speaks",
        "Hale says inflation",
        "Hale said inflation stalled",
        body="Federal Reserve Governor John Hale said inflation stalled and policy must stay tight for now.",
    )
    assert "John" not in r["summary"] and "Hale" in r["summary"]


def test_unsourced_year_corrected_against_publish_time(cfg):
    last = NOW.year - 1
    tok = figures.REFERENCE_TIME.set(NOW)
    try:
        r = fig(
            "Grain Exports Fall",
            "Regional grain exports fell this year",
            "exports this year down",
            body=f"Regional grain exports fell in {last}, the ministry said.",
        )
    finally:
        figures.REFERENCE_TIME.reset(tok)
    assert str(NOW.year) in r["summary"] and str(last) not in r["summary"]


def test_unsourced_cause_removed():
    out, removed = corrections.strip_unsourced_causes(
        "Euro Falls as Traders Fear Recession", "Euro falls 0.3% against dollar"
    )
    assert out == "Euro Falls" and removed


def test_ai_source_disclaimer_removed():
    text = (
        "ECB Executive Board member Maria Lindqvist said risks to the euro area inflation "
        "outlook are balanced. The source gives no further detail."
    )
    assert "source" not in figures.strip_source_disclaimers(text).lower()


def test_market_impact_boilerplate_removed():
    out, removed = corrections.strip_impact_boilerplate(
        "Hale said inflation stalled. The dollar faces upside pressure.", "Hale said inflation stalled", False
    )
    assert "upside pressure" not in out and removed


def test_quotes_must_appear_in_source(cfg):
    assert "unverified_quote" in integrity(
        cfg,
        title="Lindqvist says risks balanced",
        summary="Lindqvist said risks are balanced",
        headline="Lindqvist: “We Will Cut Soon”",
    )


def test_placeholder_feed_title_held(cfg):
    title = f"Press release {NOW:%d/%m/%Y}"
    assert "placeholder_title" in integrity(cfg, title=title, headline=title.title())


def test_headline_numbers_must_appear_in_source(cfg):
    assert "unsourced_figure" in integrity(
        cfg,
        title="National bank policy rate 0%",
        summary="The national bank kept its policy rate at 0%",
        headline="National Bank Keeps Policy Rate at 1.0%",
    )


def test_research_publication_is_not_news(cfg):
    gates = integrity(cfg, title="ECB Working Paper: deposit dynamics", headline="(ECB Working Paper) Deposit Dynamics")
    assert gates == ["not_news"]


def test_private_forecast_change_must_name_the_institution(cfg):
    cfg.data["quality"]["forecasters"] = ["northbridge capital", "northbridge"]
    assert "unattributed_forecast" in integrity(
        cfg,
        title="Northbridge Capital raises its euro area forecast",
        summary="Northbridge Capital raises euro area GDP forecast to 1.2%",
        headline="Euro Area GDP Forecast Raised to 1.2%",
    )
    assert "unattributed_forecast" not in integrity(
        cfg,
        title="Northbridge Capital raises its euro area forecast",
        summary="Northbridge Capital raises euro area GDP forecast to 1.2%",
        headline="Northbridge Raises Euro Area GDP Forecast to 1.2%",
    )


def test_two_releases_in_one_headline_held(cfg):
    assert "two_events" in integrity(
        cfg,
        title="Germany CPI 2.1%; Italy GDP 0.3%",
        summary="Germany CPI 2.1%; Italy GDP 0.3%",
        headline="German CPI Rises 2.1%; Italian GDP Grows 0.3%",
    )


def test_country_print_not_extrapolated_to_region(cfg):
    assert "region_not_in_source" in integrity(
        cfg, title="PMI rises to 51.2", summary="Manufacturing PMI rose to 51.2", headline="Eurozone PMI Rises to 51.2"
    )


def test_labour_headline_names_its_series(cfg):
    assert "series_unnamed" in integrity(
        cfg,
        title="UK unemployment",
        summary="The claimant count unemployment rate rose to 4.9%",
        headline="UK Unemployment Rises to 4.9%",
    )


def test_prompt_context_must_not_leak_into_summary(cfg):
    ctx = "the dollar has rallied for three straight sessions on strong data today and more"
    assert "context_leak" in integrity(
        cfg,
        title="Fed holds",
        summary="Fed holds",
        headline="Fed Holds",
        body="The dollar has rallied for three straight sessions on strong data today",
        meta={"prompt_context": ctx},
    )


def test_live_blog_roundup_is_not_one_story(cfg):
    assert "roundup" in integrity(
        cfg,
        title="UK economy stagnated in October; oil price hits lowest since August – business live",
        headline="UK Economy Stagnated in October; Oil Price Hits Lowest Since August",
    )
    assert "roundup" not in integrity(
        cfg, title="UK economy stagnated in October", headline="UK Economy Stagnated in October"
    )


# ── dedup and event grouping ────────────────────────────────────────────────


def test_event_key_ignores_summary_mentions():
    assert key("Federal Reserve meeting minutes released", "Officials discussed CPI and payrolls").startswith(
        "minutes:US"
    )


def test_speech_event_key_includes_speaker():
    assert key("Fed's Hale says inflation progress stalled") != key("Fed's Renner says policy well positioned")
    assert "HALE" in key("Fed's Hale says inflation progress stalled")


def test_speaker_from_config_entity_without_bank_named():
    assert "HALE" in (
        events.event_key(
            {"original_title": "Hale says rates stay high", "llm_headline": "", "published": T, "relevant_pairs": []}
        )
        or ""
    )


def test_possessive_country_is_not_a_speaker():
    assert key("Iran's Gulf shipping threat rattles oil") is None


def test_flash_pmi_releases_keyed_per_country():
    keys = {
        key("German manufacturing PMI rises to 49.1"),
        key("Italian manufacturing PMI rises to 48.2"),
        key("Eurozone manufacturing PMI rises to 49.5"),
    }
    assert len(keys) == 3


def test_sibling_series_of_one_release_grouped_into_one_event():
    assert (
        key("UK unemployment rate rises to 4.9%")
        == key("UK claimant count rises by 20K")
        == key("UK average earnings growth slows to 4.4%")
    )


def _story(store, cfg, ekey=CPI_KEY, updates=0, headline="US CPI Rises to 3.4%"):
    parent = insert(
        store, "PUBLISHED", title=headline, headline=headline, body="US consumer prices rose 3.4%.", event_key=ekey
    )
    sid = store.new_id()
    store.add_story(
        {
            "id": sid,
            "event_key": ekey,
            "item_id": parent["id"],
            "ref": "ref-1",
            "url": "",
            "headline": headline,
            "region": "US",
            "tier": 1,
            "published_at": iso(),
            "updates": updates,
        }
    )
    return store.story_for_event(ekey)


def test_update_cap_holds_never_drops(cfg, store):
    _story(store, cfg, updates=5)
    it = insert(
        store,
        "APPROVED",
        title="US core CPI rises 3.1%",
        headline="US Core CPI Rises 3.1%",
        event_key=CPI_KEY,
        is_update=1,
    )
    publisher.run(cfg, store, FakeAdapter(cfg))
    got = store.get_item(it["id"])
    assert got["state"] == "HELD" and got["gate"] == "update_cap"


def test_existing_post_found_before_creating(cfg, store):
    it = insert(store, "APPROVED", title="Spain budget", headline="Spain Unveils Budget")
    ad = FakeAdapter(cfg, existing=lambda i: PublishResult.ok("already-there"))
    publisher.run(cfg, store, ad)
    assert ad.created == [] and store.get_item(it["id"])["state"] == "PUBLISHED"


def test_every_update_path_runs_the_attach_check(cfg, store):
    _story(store, cfg)
    it = insert(
        store,
        "APPROVED",
        title="Acme Corp earnings beat",
        headline="Acme Corp Earnings Beat Estimates",
        body="Acme Corp reported record revenue.",
        tags=["USD"],
        event_key=CPI_KEY,
        is_update=1,
    )
    ad = FakeAdapter(cfg)
    publisher.run(cfg, store, ad)
    assert ad.updated == [] and store.get_item(it["id"])["state"] == "HELD"


def test_update_about_something_else_held_and_overridable(cfg, store):
    _story(store, cfg)
    bad = insert(
        store,
        "APPROVED",
        title="Acme Corp earnings",
        headline="Acme Corp Earnings Beat Estimates",
        body="Acme Corp reported record revenue.",
        event_key=CPI_KEY,
        is_update=1,
    )
    publisher.run(cfg, store, FakeAdapter(cfg))
    assert store.get_item(bad["id"])["gate"] == "update_mismatch"
    actions.approve(store, bad["id"], "test")  # a person can override
    publisher.run(cfg, store, FakeAdapter(cfg))
    assert store.get_item(bad["id"])["state"] == "PUBLISHED"


def test_update_restating_the_story_held(cfg, store):
    _story(store, cfg, headline=f"US Consumer Prices Rise 3.4% in {PREV_MONTH}, Above Forecast")
    dup = insert(
        store,
        "APPROVED",
        title="US CPI rises to 3.4%",
        headline=f"US Consumer Prices Rise 3.4% in {PREV_MONTH}",
        body="US consumer prices rose 3.4%.",
        event_key=CPI_KEY,
        is_update=1,
    )
    publisher.run(cfg, store, FakeAdapter(cfg))
    assert store.get_item(dup["id"])["gate"] == "redundant_update"


# ── relevance and approval ──────────────────────────────────────────────────


def test_landmark_entities_are_market_moving(cfg):
    it = make_item(title="OPEC+ agrees to extend output cuts", summary="")
    assert any(s.startswith("landmark") for s in signals.relevance_signals(it, cfg))


def test_supply_chokepoint_disruption_is_a_development(cfg):
    it = make_item(title="Tanker traffic through the Suez Canal halted", summary="")
    assert any(s.startswith(("chokepoint", "landmark")) for s in signals.relevance_signals(it, cfg))


def test_faded_theme_never_suppresses_a_release_and_expires(cfg, store):
    f = Focus(store, cfg)
    f.fade("inflation")
    release = make_item(title="US inflation rises to 3.4%", headline="US Inflation Rises to 3.4%", klass="data-release")
    comment = make_item(
        title="Analyst says inflation sticky", headline="Analyst Says Inflation Sticky", klass="official-comment"
    )
    assert validators.check_value(release, cfg, {}, faded=f) == []
    assert validators.check_value(comment, cfg, {}, faded=f)[0][0] == "faded_theme"
    store.kv_set("focus:faded", '{"inflation": "2000-01-01T00:00:00+00:00"}')
    assert Focus(store, cfg).matches("US Inflation Rises") in (None, "")


def test_fiscal_vocabulary_is_a_relevance_signal(cfg):
    it = make_item(title="Spain unveils budget with deficit target", summary="")
    assert any(s.startswith("fiscal") for s in signals.relevance_signals(it, cfg))


def test_every_item_passes_the_gate_with_a_trail(cfg, store):
    it = insert(
        store,
        "PROCESSED",
        title="Spain budget deficit",
        headline="Spain Budget Deficit Target Set at 3%",
        summary="Spain set a deficit target of 3%.",
        body="Spain set a deficit target of 3%.",
        tags=["EUR"],
        klass="breaking",
        placement="story",
    )
    from newsdesk.approval import review

    review.run(cfg, store, Notifier(cfg))
    trail = [d["stage"] for d in store.decisions(it["id"])]
    assert "approval" in trail or "validate" in trail


def test_held_item_released_by_approve(cfg, store):
    it = insert(store, "HELD", title="X", headline="Fed Holds Rates", tags=["USD"])
    assert actions.approve(store, it["id"], "test")["state"] == "APPROVED"


def test_nothing_is_dropped_silently():
    assert State.HELD in {
        t for t in __import__("newsdesk.approval.state", fromlist=["TRANSITIONS"]).TRANSITIONS[State.PROCESSED]
    }
    assert "DROPPED" not in State.__members__


def test_single_decision_with_future_effective_date_is_one_event(cfg):
    assert "two_events" not in integrity(
        cfg,
        title="Kuwait raises January crude prices for Asia",
        summary="Kuwait raised its January selling price to Asia, effective January 1",
        headline="Kuwait Raises Crude Prices for Asia — Effective January 1",
    )


def test_analysis_must_name_a_covered_topic(cfg):
    it = make_item(
        klass="analysis",
        placement="hold",
        category="Fundamental Analysis",
        headline="Healthcare Stocks: A Long-Term View",
        body="Hospital operators look cheap.",
    )
    assert validators.choose_category(it, cfg) is None
    it2 = make_item(
        klass="analysis",
        placement="hold",
        category="Fundamental Analysis",
        headline="Why the ECB Will Keep Rates on Hold",
        body="Inflation is close to target.",
    )
    assert validators.choose_category(it2, cfg) == "Fundamental Analysis"


def test_lane_source_feeds_only_its_lane(cfg):
    news = make_item(klass="breaking", headline="US Senate to Vote on Government Funding", meta={"lane": "technical"})
    assert validators.choose_category(news, cfg) is None
    ta = make_item(
        klass="technical-analysis", placement="hold", headline="EUR/USD Daily Outlook", meta={"lane": "technical"}
    )
    assert validators.choose_category(ta, cfg) == "Technical Analysis"


def test_rate_action_with_named_rate_is_breaking():
    assert classify.classify_item("ECB Holds Deposit Facility Rate at 2.00%")[0] == "breaking"
    assert classify.classify_item("ECB May Cut Deposit Rate in March")[1] != "story"


def test_unknown_official_check_reads_the_full_name(cfg):
    ok = integrity(
        cfg,
        title="Regional Fed President Jonas Renner said",
        summary="Renner said policy is well positioned",
        headline="Fed's Renner Says Policy Is Well Positioned",
        body="Regional Fed President Jonas Renner said policy is well positioned.",
    )
    assert "unknown_cb_official" not in ok
    bad = integrity(
        cfg,
        title="Fed Governor Smithfield says",
        summary="Smithfield said",
        headline="Fed Governor Smithfield Signals Patience",
    )
    assert "unknown_cb_official" in bad


# ── publishing ──────────────────────────────────────────────────────────────


def test_ledger_records_only_confirmed_publishes(cfg, store):
    ok = insert(store, "APPROVED", title="A", headline="Spain Unveils Budget")
    bad = insert(store, "APPROVED", title="B", headline="Portugal Unveils Budget")
    ad = FakeAdapter(
        cfg,
        create=lambda it: (
            PublishResult.ok("r") if it["id"] == ok["id"] else PublishResult.held("refused", gate="publish_refused")
        ),
    )
    publisher.run(cfg, store, ad)
    assert [r["item_id"] for r in store.ledger()] == [ok["id"]]
    assert store.get_item(bad["id"])["state"] == "HELD"


class _Resp:
    def __init__(self, data):
        self._d = data

    def json(self):
        return self._d


def test_write_is_verified_by_reading_it_back(cfg, monkeypatch):
    """Some CMSs answer success for a write that did not happen; only a read-back proves it."""
    from newsdesk import net
    from newsdesk.publishing.webhook import WebhookPublisher

    cfg.data["publishing"]["webhook"] = {
        "create_url": "https://cms.test/stories",
        "update_url": "https://cms.test/stories/{ref}/updates",
        "read_url": "https://cms.test/stories/{ref}",
    }
    site = {}

    def fake_request(method, url, **kw):
        if method == "POST":
            return _Resp({"id": "42"})  # the endpoint claims success...
        return _Resp(site.get(url, {}))  # ...but nothing was stored

    monkeypatch.setattr(net, "request", fake_request)
    pub = WebhookPublisher(cfg)
    assert pub.create_story(make_item(headline="Spain Unveils Budget")).status == "FAILED"
    site["https://cms.test/stories/42"] = {"headline": "Spain Unveils Budget"}
    assert pub.create_story(make_item(headline="Spain Unveils Budget")).status == "PUBLISHED"


def test_failed_publish_retries_then_holds(cfg, store):
    it = insert(store, "APPROVED", title="A", headline="Spain Unveils Budget")
    ad = FakeAdapter(cfg, create=lambda i: PublishResult.failed("500 from endpoint"))
    for _ in range(5):
        store.conn.execute("UPDATE items SET meta = '{}' WHERE id = ?", (it["id"],))  # skip backoff
        publisher.run(cfg, store, ad)
    got = store.get_item(it["id"])
    assert got["state"] == "HELD" and got["gate"] == "publish_failed"


def test_failed_update_never_becomes_a_story(cfg, store):
    _story(store, cfg)
    it = insert(
        store,
        "APPROVED",
        title="US core CPI rises 3.1%",
        headline="US Core CPI Rises 3.1%",
        body="US core consumer prices rose 3.1%.",
        event_key=CPI_KEY,
        is_update=1,
    )
    ad = FakeAdapter(cfg, update=lambda s, i: PublishResult.failed("boom"))
    publisher.run(cfg, store, ad)
    assert ad.created == [] and store.get_item(it["id"])["state"] in ("APPROVED", "FAILED")


def test_no_tag_is_held_never_defaulted(cfg):
    it = make_item(headline="Press Statement", tags=[])
    assert validators.check_tags(it, cfg, {})[0][0] == "no_tag"


def test_missing_image_uses_configured_default(cfg):
    cfg.data["publishing"]["default_image_url"] = "https://img.example/default.png"
    assert payload_for(make_item(headline="X"), cfg)["image_url"] == "https://img.example/default.png"


def test_third_party_image_not_rehosted_by_default(cfg):
    assert payload_for(make_item(headline="X", meta={"image": "https://third.party/p.jpg"}), cfg)["image_url"] == ""


def test_restart_recovers_stuck_publish_backlog(cfg, store):
    stuck = insert(store, "PUBLISHING", title="A", headline="Spain Unveils Budget")
    store.conn.execute(
        "UPDATE items SET lock_expires = ? WHERE id = ?", (iso(utcnow() - timedelta(hours=1)), stuck["id"])
    )
    publisher.run(cfg, store, FakeAdapter(cfg))
    assert store.get_item(stuck["id"])["state"] == "PUBLISHED"


def test_no_edit_or_delete_path_on_published_stories():
    # Published stories are append-only (updates are new entries), so there is no
    # destructive operation whose safety checks could be wrong.
    from newsdesk.publishing.base import Publisher

    assert not any(hasattr(Publisher, m) for m in ("delete_story", "edit_story"))


# ── ingestion ───────────────────────────────────────────────────────────────


def test_seen_state_persists_across_restarts(tmp_path):
    from newsdesk.storage import Store

    url = f"sqlite:///{tmp_path / 'seen.db'}"
    first = Store(url)
    first.init()
    assert first.mark_seen("Wire", "guid-1") is True
    again = Store(url)  # a restart: new process, same database
    again.init()
    assert again.mark_seen("Wire", "guid-1") is False


def test_word_boundary_matching():
    assert signals.find_terms("Europe turmoil deepens", ["eur", "oil"]) == []
    assert signals.find_terms("EUR falls as oil jumps", ["eur", "oil"]) == ["eur", "oil"]


def test_aggregator_link_resolves_to_real_url():
    desc = '<a href="https://real.example.com/story?id=1" target="_blank">Story</a>'
    assert (
        rss.extract_real_url("https://news.google.com/rss/articles/abc", desc) == "https://real.example.com/story?id=1"
    )


def test_timestamps_are_aware_utc():
    t = timeparse.parse_time(NOW.isoformat() + "Z")  # "+00:00Z" double suffix
    assert t is not None and t.tzinfo is not None and t.utcoffset() == timedelta(0)
    local = NOW.astimezone(timezone(timedelta(hours=-5)))
    assert timeparse.to_iso(local.strftime("%a, %d %b %Y %H:%M:%S -0500")) == NOW.isoformat()


def test_placeholder_dash_is_missing_not_a_figure():
    assert calsrc._s("-") is None and calsrc._s("") is None and calsrc._s("3.4%") == "3.4%"


def test_url_normalisation():
    a = normalise.normalise_url("https://www.wire.example.com/us-cpi/?utm_source=feed&utm_medium=rss")
    assert a == normalise.normalise_url("https://wire.example.com/us-cpi")


# ── monitoring ──────────────────────────────────────────────────────────────


def test_alert_found_during_cooldown_stays_pending(cfg, store):
    n = Notifier(cfg)
    store.kv_set("alert:last", iso(utcnow()))
    store.conn.execute(
        "INSERT INTO calendar_events (id, title, region, currency, event_type, scheduled_at, impact, source, fetched_at)"
        " VALUES ('e1', 'CPI y/y', 'US', 'USD', 'cpi', ?, 'High', 'cal', ?)",
        (iso(utcnow() - timedelta(minutes=45)), iso()),
    )
    health.check(cfg, store, n)
    first = len(n.sent)
    health.check(cfg, store, n)
    assert first >= 1 and len(n.sent) == first  # not re-sent during cooldown
    assert any("CPI" in a["text"] for a in n.sent)


def test_published_counts_come_from_the_ledger(cfg, store):
    insert(store, "APPROVED", title="A", headline="Spain Unveils Budget")
    s = heartbeat.summary(store)
    assert s["published_stories"] == 0 and s["published_updates"] == 0
    assert s["nothing_publishing"] is True  # approved > 0 but the ledger is empty → alarm


def test_every_stage_reports_a_heartbeat(cfg, store, tmp_path):
    from newsdesk.pipeline import Pipeline
    from newsdesk.processing.llm import RulesProvider

    cfg.data["sources"] = []
    p = Pipeline(cfg, store, provider=RulesProvider(cfg), adapter=FakeAdapter(cfg), notifier=Notifier(cfg))
    p.cycle()
    stages = {r["stage"] for r in store.q("SELECT stage FROM stage_heartbeat")}
    assert {"ingest", "normalise", "dedup", "summarise", "review", "publish"} <= stages


def test_timestamp_reference_is_relative(cfg):
    assert datetime.now(UTC) - NOW < timedelta(days=1)
