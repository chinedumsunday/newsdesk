"""Optional features: pulse, reaction, macro chain, release racer, official calendar,
reports, beats, topics, ad-hoc posts, setup and log rotation."""

from __future__ import annotations

import logging
import os
import stat
from datetime import timedelta

import pytest

from newsdesk import config as config_mod
from newsdesk.features import adhoc, beats, macro_chain, pulse, racer, reaction, reports
from newsdesk.features.focus import Focus, suggest
from newsdesk.processing.llm import LLMError, RulesProvider
from newsdesk.processing.topics import topic_for
from newsdesk.sources.official_calendar import DEFAULT_RELEASES, rows_from
from newsdesk.storage import iso, utcnow

from .conftest import ROOT, insert

_NOON = utcnow().replace(hour=14, minute=0, second=0, microsecond=0)
WED = _NOON - timedelta(days=(_NOON.weekday() - 2) % 7)  # the latest Wednesday: FX market open
WDAY = WED.strftime("%Y-%m-%d")
PREV_MONTH = (WED.replace(day=1) - timedelta(days=1)).strftime("%B")


def _enable(cfg, **features):
    for k, v in features.items():
        cfg.data["features"][k] = {**cfg.data["features"][k], **v}
    return cfg


def _story(store, sid, item_id, headline, when, event_key="", tier=1, region="US"):
    store.add_story(
        {
            "id": sid,
            "event_key": event_key,
            "item_id": item_id,
            "ref": sid,
            "url": "",
            "headline": headline,
            "region": region,
            "tier": tier,
            "published_at": iso(when),
        }
    )


# ── pulse ────────────────────────────────────────────────────────────────────
def test_pip_size_and_market_hours():
    assert pulse.pip_size("USDJPY") == 0.01 and pulse.pip_size("EURUSD") == 0.0001
    assert pulse.fx_market_open(WED)
    assert not pulse.fx_market_open(WED + timedelta(days=3, hours=-2))  # Saturday
    assert not pulse.fx_market_open(WED + timedelta(days=4, hours=6))  # Sunday before open
    assert pulse.fx_market_open(WED + timedelta(days=4, hours=7, minutes=30))  # Sunday after open
    assert not pulse.fx_market_open(WED + timedelta(days=2, hours=7, minutes=30))  # Friday close


def _series(start, n, step, base, wiggle, jump=0.0):
    out = [(start + step * i, base + (wiggle if i % 2 else -wiggle)) for i in range(n)]
    if jump:
        t, p = out[-1]
        out.append((t + step, p + jump))
    return out


def test_detect_flags_only_an_outsized_move():
    step = timedelta(minutes=5)
    calm = _series(WED - step * 60, 60, step, 1.1000, 0.0003)
    assert pulse.detect("EURUSD", calm, window=step, baseline=50, k=5, min_pips=15) is None
    spike = _series(WED - step * 60, 60, step, 1.1000, 0.0003, jump=-0.0040)
    f = pulse.detect("EURUSD", spike, window=step, baseline=50, k=5, min_pips=15)
    assert f and f["pips"] == pytest.approx(-40, abs=1) and f["sigma"] >= 5
    warming = spike[-5:]
    assert pulse.detect("EURUSD", warming, window=step, baseline=50, k=5, min_pips=15) is None


def test_implicated_currency_vote():
    flags = [{"symbol": "EURUSD", "pips": -30}, {"symbol": "GBPUSD", "pips": -25}, {"symbol": "USDJPY", "pips": 40}]
    assert pulse.implicated(flags, 3) == ("USD", "strengthened", 3)
    assert pulse.implicated(flags[:2], 3) is None


def test_pulse_run_records_move_with_driver_and_cooldown(cfg, store):
    _enable(cfg, pulse={"enabled": True, "symbols": ["EURUSD", "GBPUSD", "USDJPY"], "baseline": 30, "min_baseline": 20})
    insert(
        store,
        "PUBLISHED",
        title="Fed's Powell signals faster rate cuts",
        headline="Fed's Powell Signals Faster Rate Cuts",
        fetched_at=iso(WED - timedelta(minutes=3)),
        meta={"official": True},
    )
    step = timedelta(minutes=5)
    for i in range(40):
        t = WED - step * (40 - i)
        w = 0.0003 if i % 2 else -0.0003
        pulse.record_prices(
            store, {"EURUSD": (iso(t), 1.10 + w), "GBPUSD": (iso(t), 1.30 + w), "USDJPY": (iso(t), 150 + w * 100)}
        )
    jump = {"EURUSD": (iso(WED), 1.0960), "GBPUSD": (iso(WED), 1.2960), "USDJPY": (iso(WED), 150.6)}
    sent = []

    class N:
        def send(self, text, **kw):
            sent.append(text)

    out = pulse.run(cfg, store, N(), quotes_fn=lambda syms: jump, now=WED)
    assert out["currency"] == "USD" and out["status"] == "attributed"
    assert "Powell" in sent[0] and "USD strengthened" in sent[0]
    again = pulse.run(cfg, store, N(), quotes_fn=lambda syms: jump, now=WED + timedelta(minutes=1))
    assert again.get("cooldown") == "USD" and len(sent) == 1


def test_pulse_unexplained_move_is_flagged_as_possible_miss(cfg, store):
    out = pulse.explain(cfg, store, "USD", WED)
    assert out == {"confident": False, "item": None, "score": 0}


def test_pulse_off_and_closed_market_do_nothing(cfg, store):
    assert pulse.run(cfg, store, now=WED) == {"skipped": True}
    _enable(cfg, pulse={"enabled": True, "symbols": ["EURUSD"]})
    sat = WED + timedelta(days=3, hours=-2)
    assert pulse.run(cfg, store, quotes_fn=lambda s: pytest.fail("fetched on a closed market"), now=sat) == {
        "skipped": True
    }


# ── reaction ─────────────────────────────────────────────────────────────────
def test_reaction_text_and_detector():
    assert reaction.has_measured_reaction("EURUSD moved -23 pips (3.1σ)")
    assert not reaction.has_measured_reaction("the dollar rose after the data")


def test_reaction_update_attaches_to_story(cfg, store):
    _enable(cfg, pulse={"enabled": True, "symbols": ["EURUSD"]}, reaction={"enabled": True})
    pub = WED - timedelta(minutes=40)
    it = insert(
        store,
        "PUBLISHED",
        title="US CPI rises 0.4% in November",
        headline=f"US CPI Rises 0.4% in {PREV_MONTH}",
        body="The Bureau of Labor Statistics said CPI rose.",
        event_key=f"cpi:US:{WDAY}",
    )
    _story(store, "s1", it["id"], f"US CPI Rises 0.4% in {PREV_MONTH}", pub, f"cpi:US:{WDAY}")
    for i in range(60):
        t = pub - timedelta(minutes=5 * (50 - i))
        pulse.record_prices(store, {"EURUSD": (iso(t), 1.1000 if t <= pub else 1.0975)})
    assert "USD strengthened" in reaction.reaction_for(store, "USD", pub, ["EURUSD"], 30)
    assert reaction.run(cfg, store, now=WED) == {"reactions": 1}
    upd = store.get_item("reaction-s1")
    assert upd["state"] == "NEW" and upd["meta"]["event_key"] == f"cpi:US:{WDAY}"
    assert "-25 pips" in upd["summary"]
    assert reaction.run(cfg, store, now=WED) == {"reactions": 0}  # once per story


def test_reaction_never_guesses_without_prices(store):
    assert reaction.reaction_for(store, "USD", WED, ["EURUSD"], 30) == ""


# ── macro chain ──────────────────────────────────────────────────────────────
def test_stage_of():
    assert macro_chain.stage_of(f"cpi:US:{WDAY}") == "inflation"
    assert macro_chain.stage_of(None, "Unemployment rate falls to 4.1%") == "labour"
    assert macro_chain.stage_of(None, "Company opens new office") is None


def test_context_cites_what_led_here_and_whats_next(cfg, store):
    it = insert(store, "PUBLISHED", title="US nonfarm payrolls rise 200K", headline="US Nonfarm Payrolls Rise 200K")
    _story(store, "s1", it["id"], "US Nonfarm Payrolls Rise 200K", utcnow() - timedelta(days=5), "nfp:US:x")
    store.conn.execute(
        "INSERT INTO calendar_events (id, title, region, currency, event_type, scheduled_at, impact)"
        " VALUES ('e1', 'FOMC rate decision', 'US', 'USD', 'rate-decision', ?, 'High')",
        (iso(utcnow() + timedelta(days=3)),),
    )
    ctx = macro_chain.context_for(
        cfg, store, {"title": "US CPI rises 0.3% as Fed weighs cuts", "event_key": "cpi:US:x"}
    )
    assert "'inflation' stage" in ctx and "Nonfarm Payrolls" in ctx and "FOMC rate decision" in ctx
    assert "never take figures" in ctx
    assert "blind spot" in macro_chain.narrate(cfg, store, "USD")


# ── release racer ────────────────────────────────────────────────────────────
REL = utcnow().replace(day=10, hour=13, minute=30, second=0, microsecond=0)  # a release this month
YEAR, PERIOD, LABEL = racer.expected_period(REL)
_last = REL.replace(day=1) - timedelta(days=1)
LAST_PERIOD = racer.expected_period(_last)[1]  # the month before


def _bls(period=PERIOD, year=YEAR, sa=("310.0", "308.8"), nsa=None):
    nsa = nsa or [
        {"year": year, "period": period, "value": "311.0"},
        {"year": str(int(year) - 1), "period": period, "value": "302.0"},
    ]
    return lambda ids, y: {
        "CUSR0000SA0": [
            {"year": year, "period": period, "value": sa[0]},
            {"year": year, "period": LAST_PERIOD, "value": sa[1]},
        ],
        "CUUR0000SA0": nsa,
    }


def test_bls_adapter_expected_period_only():
    ev = {"event_type": "cpi", "scheduled_at": iso(REL), "region": "US"}
    got = racer.bls_adapter({"series": "cpi"}, ev, fetch=_bls())
    assert got["title"] == f"US CPI ({LABEL}): +0.4% m/m, +3.0% y/y"
    assert racer.bls_adapter({"series": "cpi"}, ev, fetch=_bls(period=LAST_PERIOD)) is None  # last month's print


def test_bls_dash_value_is_missing_not_a_crash():
    ev = {"event_type": "cpi", "scheduled_at": iso(REL), "region": "US"}
    got = racer.bls_adapter({"series": "cpi"}, ev, fetch=_bls(sa=("310.0", "-")))
    assert "m/m" not in got["title"] and "y/y" in got["title"]
    assert racer.num("-") is None and racer.num("1,234") == 1234.0


def test_racer_emits_once_as_official_item(cfg, store):
    _enable(
        cfg,
        racer={"enabled": True, "races": [{"event_type": "cpi", "region": "US", "adapter": "bls", "series": "cpi"}]},
    )
    rel = REL
    store.conn.execute(
        "INSERT INTO calendar_events (id, title, region, currency, event_type, scheduled_at, impact)"
        " VALUES ('e1', 'CPI m/m', 'US', 'USD', 'cpi', ?, 'High')",
        (iso(rel),),
    )
    early = racer.run(cfg, store, now=rel - timedelta(minutes=10), fetchers={"bls": _bls()})
    assert early["due"] == 0
    out = racer.run(cfg, store, now=rel + timedelta(minutes=1), fetchers={"bls": _bls()})
    assert out["emitted"] == 1
    item = store.q("SELECT * FROM items WHERE source_type = 'racer'")[0]
    assert '"official": true' in item["meta"] and item["state"] == "NEW"
    assert racer.run(cfg, store, now=rel + timedelta(minutes=2), fetchers={"bls": _bls()})["due"] == 0


def test_racer_agency_error_is_recorded_not_raised(cfg, store):
    _enable(cfg, racer={"enabled": True, "races": [{"event_type": "cpi", "region": "US", "adapter": "bls"}]})
    rel = utcnow()
    store.conn.execute(
        "INSERT INTO calendar_events (id, title, region, currency, event_type, scheduled_at, impact)"
        " VALUES ('e1', 'CPI', 'US', 'USD', 'cpi', ?, 'High')",
        (iso(rel),),
    )

    def boom(ids, y):
        raise RuntimeError("agency down")

    assert racer.run(cfg, store, fetchers={"bls": boom})["errors"] == 1
    assert store.one("SELECT state FROM races")["state"] == "error"


def test_unknown_racer_adapter_fails_config(tmp_path):
    import yaml

    data = yaml.safe_load((ROOT / "config.yaml").read_text())
    data["features"]["racer"]["races"] = [{"event_type": "cpi", "adapter": "nope"}]
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(data))
    with pytest.raises(config_mod.ConfigError, match="adapter must be one of"):
        config_mod.load(p, env_file=None, environ={})


# ── official calendar ────────────────────────────────────────────────────────
def test_fred_rows_use_new_york_release_time():
    day = f"{utcnow().year + 1}-01-15"  # a winter date: New York is UTC-5
    rows = rows_from(
        {
            "release_dates": [
                {"release_name": "Consumer Price Index", "date": day},
                {"release_name": "Some Other Release", "date": day},
            ]
        },
        DEFAULT_RELEASES,
        "FRED",
    )
    assert len(rows) == 1
    assert rows[0]["scheduled_at"] == f"{day}T13:30:00+00:00" and rows[0]["event_type"] == "cpi"


def test_fred_calendar_needs_key(monkeypatch):
    from newsdesk.sources.official_calendar import FredCalendarSource

    monkeypatch.delenv("FRED_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="FRED_API_KEY"):
        FredCalendarSource({"name": "FRED"}).fetch()


# ── beats, topics, focus ─────────────────────────────────────────────────────
def test_beat_for(cfg):
    assert beats.beat_for("ECB's Lagarde says inflation is under control", cfg) == "EUR"
    assert beats.beat_for("Powell testifies to Congress", cfg) == "USD"
    assert beats.beat_for("Investors fed up with slow growth in Japan", cfg) == "JPY"
    assert beats.beat_for("Local bakery wins award", cfg) == ""


def test_beat_coverage_lists_missed_tier1(cfg, store):
    store.conn.execute(
        "INSERT INTO calendar_events (id, title, region, currency, event_type, scheduled_at, impact)"
        " VALUES ('e1', 'CPI y/y', 'US', 'USD', 'cpi', ?, 'High')",
        (iso(utcnow() - timedelta(hours=3)),),
    )
    cov = beats.coverage(cfg, store, 7)
    assert cov["USD"]["missed"] and "missed: " in beats.format_coverage(cov)


def test_topic_for(cfg):
    assert topic_for({"event_key": f"cpi:US:{WDAY}"}, cfg) == "us-cpi"
    assert topic_for({"headline": "US tariffs on steel widen, Treasury says"}, cfg) == "usd-tariffs"
    assert topic_for({"headline": "Local bakery wins award"}, cfg) == ""


def test_focus_suggestions(cfg, store):
    for i in range(4):
        insert(store, "PUBLISHED", title=f"Tariff threat number {i} rattles markets")
    tips = suggest(store, cfg)
    assert tips and tips[0]["term"].lower() == "tariff"
    Focus(store, cfg).fade("tariff")
    assert not [t for t in suggest(store, cfg) if t["term"].lower() == "tariff"]


# ── reports ──────────────────────────────────────────────────────────────────
def test_weekly_report_covered_and_missed(cfg, store):
    now = utcnow()
    rel = now - timedelta(days=1)
    for eid, etype, title in (("e1", "cpi", "CPI y/y"), ("e2", "nfp", "Non-Farm Employment Change")):
        store.conn.execute(
            "INSERT INTO calendar_events (id, title, region, currency, event_type, scheduled_at, impact)"
            " VALUES (?, ?, 'US', 'USD', ?, ?, 'High')",
            (eid, title, etype, iso(rel)),
        )
    it = insert(store, "PUBLISHED", title="US CPI rises", headline="US CPI Rises 0.3%")
    _story(store, "s1", it["id"], "US CPI Rises 0.3%", rel + timedelta(minutes=4), f"cpi:US:{rel:%Y-%m-%d}")
    text = reports.weekly_report(cfg, store)
    assert "| 4 min | covered |" in text and "**missed**" in text and "Tier-1 coverage: 1/2 (50%)" in text


def test_recap_uses_model_and_falls_back(cfg, store):
    it = insert(store, "PUBLISHED", title="ECB holds rates", headline="ECB Holds Rates at 2%")
    _story(store, "s1", it["id"], "ECB Holds Rates at 2%", utcnow() - timedelta(days=1), region="EU")

    class Good:
        def complete(self, prompt, max_tokens=None):
            assert "ECB Holds Rates at 2%" in prompt
            return "## EUR\nThe ECB held."

    class Bad:
        def complete(self, prompt, max_tokens=None):
            raise LLMError("down")

    assert "The ECB held." in reports.weekly_recap(cfg, store, provider=Good())
    fallback = reports.weekly_recap(cfg, store, provider=Bad())
    assert "## EUR" in fallback and "- " in fallback
    with pytest.raises(LLMError):
        RulesProvider(cfg).complete("x")


# ── ad-hoc posts ─────────────────────────────────────────────────────────────
def test_adhoc_post_validation_and_entry(store):
    with pytest.raises(adhoc.PostError):
        adhoc.submit(store, title="short")
    with pytest.raises(adhoc.PostError):
        adhoc.submit(store, title="A long enough title", url="javascript:alert(1)")
    iid = adhoc.submit(
        store, title="Example finance ministry announces budget plan", region="es", event=f"budget:ES:{WDAY}"
    )
    it = store.get_item(iid)
    assert it["state"] == "NEW" and it["meta"]["source_region"] == "ES" and it["meta"]["manual"]
    assert it["meta"]["event_key"] == f"budget:ES:{WDAY}"


def test_adhoc_post_passes_the_gates(cfg, store, tmp_path):
    from newsdesk.pipeline import Pipeline
    from newsdesk.publishing.console import ConsolePublisher

    cfg.data["sources"] = []
    iid = adhoc.submit(
        store,
        title="Federal Reserve raises interest rate by 25 basis points",
        body="The Federal Reserve raised its policy rate by 25 basis points on Wednesday.",
    )
    nobody = adhoc.submit(store, title="Local bakery wins regional award for bread")
    Pipeline(cfg, store, provider=RulesProvider(cfg), adapter=ConsolePublisher(cfg, path=tmp_path / "o.jsonl")).drain()
    stages = {d["stage"] for d in store.decisions(iid)}
    assert {"normalise", "summarise"} <= stages
    assert store.get_item(nobody)["state"] == "HELD"  # no relevance: held with a reason, not posted
    assert store.get_item(nobody)["gate"] == "relevance_prefilter"


# ── setup and logging ────────────────────────────────────────────────────────
def test_setup_writes_env_privately_and_never_overwrites(tmp_path):
    from newsdesk.setup import write_env

    ex = tmp_path / ".env.example"
    ex.write_text("# comment\nNEWSDESK_MODE=dry-run\nANTHROPIC_API_KEY=\n")
    env = tmp_path / ".env"
    asked_secret = []
    rc = write_env(env, ex, ask=lambda p: "", ask_secret=lambda p: asked_secret.append(p) or "dummy-value")
    assert rc == 0 and asked_secret == ["ANTHROPIC_API_KEY: "]
    assert "ANTHROPIC_API_KEY=dummy-value" in env.read_text() and "NEWSDESK_MODE=dry-run" in env.read_text()
    assert stat.S_IMODE(os.stat(env).st_mode) == 0o600
    assert write_env(env, ex, interactive=False) == 1


def test_log_file_rotation_and_redaction(tmp_path, monkeypatch):
    from newsdesk.monitoring import log as logsetup

    f = tmp_path / "logs" / "newsdesk.log"
    monkeypatch.setenv("LOG_FILE", str(f))
    monkeypatch.setenv("LOG_MAX_BYTES", "300")
    monkeypatch.setenv("LOG_BACKUPS", "2")
    monkeypatch.setenv("EXAMPLE_TOKEN", "secret-value-123456")
    logsetup.setup(fmt="json")
    try:
        for i in range(20):
            logging.getLogger("t").warning("line %d secret-value-123456", i)
        text = f.read_text()
        assert "secret-value-123456" not in text and "***" in text
        assert (tmp_path / "logs" / "newsdesk.log.1").exists()
        assert not (tmp_path / "logs" / "newsdesk.log.3").exists()
    finally:
        monkeypatch.delenv("LOG_FILE")
        logsetup.setup()
