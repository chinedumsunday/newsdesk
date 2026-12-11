"""newsdesk command line.

newsdesk run [--once]            run the pipeline (mode from config / NEWSDESK_MODE)
newsdesk dry-run [--samples]     full pipeline, console publisher, separate database
newsdesk audit-feeds             fetch every enabled source once and report
newsdesk today                   today's tier-1 calendar vs coverage, and today's counts
newsdesk inspect <id>            an item and every decision taken about it
newsdesk export --csv [--state]  items as CSV
newsdesk dashboard               web dashboard (needs DASHBOARD_TOKEN)
newsdesk approve <id> / reject <id>
newsdesk config-check            validate config and show what is set (never secret values)
newsdesk maintenance             apply retention
newsdesk post --title ...        submit an ad-hoc story (passes every gate, like a feed item)
newsdesk report weekly|recap     desk performance report / week-in-review draft
newsdesk beats                   per-currency coverage and missed tier-1 releases
newsdesk chain [CCY ...]         macro chain per currency, with blind spots
newsdesk focus [--fade T|--unfade T]  faded themes and suggested focus
newsdesk setup [--x-account]     write .env from .env.example; add an X account
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import timedelta
from pathlib import Path

from newsdesk import config as config_mod
from newsdesk.monitoring import log as logsetup

SAMPLES = Path(__file__).resolve().parent / "samples"


def _load(args, force_mode: str | None = None):
    import os

    if force_mode:
        os.environ["NEWSDESK_MODE"] = force_mode
    cfg = config_mod.load(args.config, env_file=args.env_file)
    logsetup.setup(
        fmt=getattr(args, "log_format", None)
    )  # after .env is loaded, so LOG_LEVEL / LOG_FORMAT from .env apply
    return cfg


def _store(cfg, url: str | None = None):
    from newsdesk.storage import Store

    return Store(url or cfg.database_url)


def preflight(cfg) -> list[str]:
    """Problems that make a live run unsafe or pointless. Empty list = go."""
    out = []
    if cfg.mode != "live":
        return out
    if cfg.get("llm.provider") == "anthropic" and not cfg.secret("ANTHROPIC_API_KEY"):
        out.append("live mode needs ANTHROPIC_API_KEY (or set llm.provider: rules)")
    if not cfg.sources():
        out.append("no sources are enabled")
    adapter = cfg.get("publishing.adapter")
    targets = (cfg.get("publishing.targets") or []) if adapter == "multi" else [adapter]
    for adapter in targets:
        out += _target_problems(cfg, adapter)
    return out


def _target_problems(cfg, adapter: str) -> list[str]:
    out = []
    if adapter == "webhook":
        wh = cfg.get("publishing.webhook") or {}
        missing = [k for k in ("create_url", "update_url", "read_url") if not wh.get(k)]
        if missing:
            out.append(f"publishing.webhook needs {', '.join(missing)} (every write is read back)")
    if adapter == "wordpress":
        wp = cfg.get("publishing.wordpress") or {}
        if not wp.get("base_url"):
            out.append("publishing.wordpress.base_url is empty")
        for key, default in (("user_env", "WP_USER"), ("app_password_env", "WP_APP_PASSWORD")):
            if not cfg.secret(wp.get(key, default)):
                out.append(f"{wp.get(key, default)} is not set in .env")
    if adapter == "webhook":
        tok = (cfg.get("publishing.webhook") or {}).get("token_env", "WEBHOOK_TOKEN")
        if not cfg.secret(tok):
            out.append(f"{tok} is not set in .env (the webhook would be called without a token)")
    return out


def cmd_run(args) -> int:
    from newsdesk.pipeline import Pipeline

    cfg = _load(args)
    problems = preflight(cfg)
    if problems:
        print("not starting:\n  - " + "\n  - ".join(problems), file=sys.stderr)
        return 2
    p = Pipeline(cfg, _store(cfg))
    if args.once:
        print(json.dumps(p.cycle(force_poll=True), indent=2, default=str))
        return 0
    p.forever()
    return 0


def sample_config(cfg, out_dir: str | Path = "data/samples"):
    """Swap the configured sources for the bundled sample feeds, rendered with
    timestamps relative to now so the run behaves the same on any date."""
    from newsdesk.samples import SAMPLE_ENTITIES, render

    out = render(Path(out_dir))
    data = dict(cfg.data)
    data["entities"] = list(data.get("entities") or []) + SAMPLE_ENTITIES
    data["sources"] = [
        {"name": "Sample wire", "type": "rss", "url": f"file://{out / 'wire.xml'}", "poll_seconds": 60},
        {
            "name": "Sample central bank",
            "type": "rss",
            "url": f"file://{out / 'centralbank.xml'}",
            "official": True,
            "region": "EU",
            "category": "central_bank",
            "poll_seconds": 60,
        },
        {"name": "Sample calendar", "type": "calendar", "url": f"file://{out / 'calendar.json'}", "poll_seconds": 60},
    ]
    data["calendar"] = dict(data["calendar"], source="Sample calendar")
    cfg.data = data
    config_mod.apply_runtime(cfg)
    return cfg


def cmd_dry_run(args) -> int:
    from newsdesk.pipeline import Pipeline
    from newsdesk.processing.llm import RulesProvider
    from newsdesk.publishing.console import ConsolePublisher

    cfg = _load(args, force_mode="dry-run")
    if args.samples:
        sample_config(cfg)
    db = Path(args.db)
    if args.reset:
        for suffix in ("", "-wal", "-shm"):
            Path(str(db) + suffix).unlink(missing_ok=True)
        Path(args.out).unlink(missing_ok=True)
    store = _store(cfg, f"sqlite:///{db}")
    provider = RulesProvider(cfg) if args.samples or args.offline else None
    adapter = ConsolePublisher(cfg, path=args.out)
    p = Pipeline(cfg, store, provider=provider, adapter=adapter)
    counts = p.drain()
    print(report(store, counts))
    return 0


def report(store, counts: dict) -> str:
    lines = ["", "── dry-run result ──", "States: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))]
    pub = store.q(
        "SELECT l.kind, i.headline, i.category, i.tags, i.tier FROM ledger l"
        " JOIN items i ON i.id = l.item_id ORDER BY l.id"
    )
    lines.append(f"\nPublished ({len(pub)}):")
    for r in pub:
        lines.append(f"  [{r['kind']}] {r['headline']}  ({r['category'] or '-'}; tier {r['tier']}; tags {r['tags']})")
    for state, label in (("PENDING_APPROVAL", "Awaiting approval"), ("HELD", "Held"), ("DUPLICATE", "Duplicates")):
        rows = store.items(state=state, limit=200)
        if rows:
            lines.append(f"\n{label} ({len(rows)}):")
            for r in rows:
                lines.append(
                    f"  {r['id'][:10]}  {(r.get('headline') or r['title'])[:70]}"
                    + (f"  ← {r['gate']}: {r['reason'][:90]}" if r.get("gate") else "")
                )
    return "\n".join(lines)


def cmd_audit_feeds(args) -> int:
    from newsdesk.processing.timeparse import parse_time
    from newsdesk.sources.base import build, load_adapters

    cfg = _load(args)
    load_adapters()
    bad = 0
    for src in cfg.sources():
        try:
            rows = build(src).fetch()
        except Exception as e:  # noqa: BLE001
            bad += 1
            print(f"FAIL  {src['name']:<34} {type(e).__name__}: {str(e)[:120]}")
            continue
        times = [t for t in (parse_time(r.get("published") or r.get("scheduled_at")) for r in rows) if t]
        newest = max(times) if times else None
        if not rows:
            bad += 1
            print(f"EMPTY {src['name']:<34}    0 items  (reachable, but nothing parsed: check the format)")
            continue
        age = f"newest {newest:%Y-%m-%d %H:%M} UTC" if newest else "no item has a usable date"
        print(f"OK    {src['name']:<34} {len(rows):>4} items  {age}")
    return 1 if bad else 0


def cmd_today(args) -> int:
    from newsdesk.monitoring import health, heartbeat
    from newsdesk.storage import utcnow

    cfg = _load(args)
    store = _store(cfg, args.db and f"sqlite:///{args.db}")
    day = utcnow().strftime("%Y-%m-%d")
    tiers = cfg.get("tiers") or {}
    rows = store.q("SELECT * FROM calendar_events WHERE scheduled_at LIKE ? ORDER BY scheduled_at", (day + "%",))
    print(f"Tier-1 calendar for {day}:")
    for e in rows:
        if e["event_type"] in (tiers.get("tier1_event_types") or []) and e["region"] in (
            tiers.get("tier1_regions") or []
        ):
            st = store.one(
                "SELECT ref, published_at FROM stories WHERE event_key LIKE ?",
                (f"{e['event_type']}:{e['region']}%:{day}",),
            )
            mark = f"covered {st['published_at'][11:16]}" if st else "—"
            print(f"  {e['scheduled_at'][11:16]}  {e['region']:<3} {e['title']:<40} {mark}")
    gaps = health.tier1_gaps(cfg, store)
    for _, _, msg in gaps:
        print("  !", msg)
    print()
    print(heartbeat.format_summary(heartbeat.summary(store, hours=24)))
    return 0


def cmd_inspect(args) -> int:
    cfg = _load(args)
    store = _store(cfg, args.db and f"sqlite:///{args.db}")
    it = store.find_item(args.id)
    if not it:
        print(f"no item matching {args.id!r}", file=sys.stderr)
        return 1
    for k in (
        "id",
        "state",
        "gate",
        "reason",
        "source",
        "url",
        "published_at",
        "title",
        "headline",
        "body",
        "klass",
        "placement",
        "category",
        "tags",
        "tier",
        "event_key",
        "canonical_id",
        "is_update",
        "story_id",
    ):
        if it.get(k) not in (None, "", []):
            print(f"{k:>13}: {it[k]}")
    print("\nDecisions:")
    for d in store.decisions(it["id"]):
        arrow = f"{d['from_state'] or '·'} → {d['to_state']}" if d["from_state"] != d["to_state"] else "note"
        print(f"  {d['ts'][5:16]}  {d['stage']:<10} {arrow:<28} {d['gate'] or '':<20} {d['reason'] or ''}")
        if d.get("detail"):
            print(f"{'':>16}{d['detail']}")
    return 0


def cmd_export(args) -> int:
    from newsdesk.storage import utcnow

    cfg = _load(args)
    store = _store(cfg, args.db and f"sqlite:///{args.db}")
    since = utcnow() - timedelta(days=args.days) if args.days else None
    rows = store.items(state=args.state, since=since, limit=1_000_000)
    cols = [
        "id",
        "state",
        "gate",
        "reason",
        "source",
        "published_at",
        "title",
        "headline",
        "category",
        "tags",
        "tier",
        "event_key",
        "url",
    ]
    out = open(args.out, "w", newline="") if args.out else sys.stdout
    try:
        w = csv.writer(out)
        w.writerow(cols)
        for r in rows:
            w.writerow([",".join(r[c]) if c == "tags" else r.get(c) for c in cols])
    finally:
        if args.out:
            out.close()
    if args.out:
        print(f"wrote {len(rows)} rows to {args.out}", file=sys.stderr)
    return 0


def cmd_dashboard(args) -> int:
    from newsdesk.dashboard.app import serve

    cfg = _load(args)
    return serve(cfg, _store(cfg, args.db and f"sqlite:///{args.db}"), host=args.host, port=args.port)


def cmd_decide(args) -> int:
    from newsdesk.approval import actions

    cfg = _load(args)
    store = _store(cfg, args.db and f"sqlite:///{args.db}")
    try:
        fn = actions.approve if args.cmd == "approve" else actions.reject
        it = fn(store, args.id, "cli")
    except actions.ActionError as e:
        print(f"not done: {e}", file=sys.stderr)
        return 1
    print(f"{it['state']}: {(it.get('headline') or it['title'])[:90]}")
    return 0


def cmd_config_check(args) -> int:
    try:
        cfg = _load(args)
    except config_mod.ConfigError as e:
        print(e, file=sys.stderr)
        return 1
    print(json.dumps(cfg.redacted_summary(), indent=2))
    return 0


def cmd_maintenance(args) -> int:
    from newsdesk.storage import iso, utcnow

    cfg = _load(args)
    store = _store(cfg, args.db and f"sqlite:///{args.db}")
    cutoff = iso(utcnow() - timedelta(days=int(cfg.get("retention.days", 30))))
    with store.tx() as c:
        n = c.execute(
            "DELETE FROM items WHERE fetched_at < ? AND state IN ('PUBLISHED','REJECTED','DUPLICATE','HELD')", (cutoff,)
        ).rowcount
        c.execute("DELETE FROM decisions WHERE item_id NOT IN (SELECT id FROM items)")
        c.execute("DELETE FROM seen WHERE first_seen < ?", (cutoff,))
        c.execute("DELETE FROM alerts WHERE resolved = 1 AND first_ts < ?", (cutoff,))
    print(f"removed {n} items older than {cutoff}")
    return 0


def cmd_post(args) -> int:
    from newsdesk.features import adhoc

    cfg = _load(args)
    store = _store(cfg, args.db and f"sqlite:///{args.db}")
    body = args.body
    if args.body_file:
        body = Path(args.body_file).read_text()
    try:
        iid = adhoc.submit(
            store,
            title=args.title,
            body=body or "",
            url=args.url or "",
            region=args.region or "",
            event=args.event or "",
            official=args.official,
        )
    except adhoc.PostError as e:
        print(f"not submitted: {e}", file=sys.stderr)
        return 1
    print(f"submitted {iid}: it now goes through the pipeline (follow it with `newsdesk inspect {iid}`)")
    return 0


def cmd_report(args) -> int:
    from newsdesk.features import reports
    from newsdesk.monitoring.notify import Notifier
    from newsdesk.processing.llm import get_provider

    cfg = _load(args)
    store = _store(cfg, args.db and f"sqlite:///{args.db}")
    if args.kind == "weekly":
        text = reports.weekly_report(cfg, store, days=args.days)
    else:
        provider = None if args.offline else get_provider(cfg)
        text = reports.weekly_recap(cfg, store, provider=provider, days=args.days)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text)
        print(f"wrote {args.out}", file=sys.stderr)
    else:
        print(text)
    if args.send:
        Notifier(cfg).send(text[:3900])
    return 0


def cmd_beats(args) -> int:
    from newsdesk.features import beats

    cfg = _load(args)
    print(beats.format_coverage(beats.coverage(cfg, _store(cfg, args.db and f"sqlite:///{args.db}"), args.days)))
    return 0


def cmd_chain(args) -> int:
    from newsdesk.features import macro_chain

    cfg = _load(args)
    store = _store(cfg, args.db and f"sqlite:///{args.db}")
    for ccy in args.ccy or (cfg.get("beats_priority") or list(cfg.get("beats") or {})):
        print(macro_chain.narrate(cfg, store, ccy.upper()))
        print()
    return 0


def cmd_focus(args) -> int:
    from newsdesk.features.focus import Focus, suggest

    cfg = _load(args)
    store = _store(cfg, args.db and f"sqlite:///{args.db}")
    f = Focus(store, cfg)
    if args.fade:
        f.fade(args.fade, args.days)
    if args.unfade:
        f.unfade(args.unfade)
    active = f.active()
    print("Faded themes:" + ("" if active else " none"))
    for t, until in active.items():
        print(f"  {t:<30} until {until[:16]}")
    tips = suggest(store, cfg)
    print("\nSuggested focus (mentions in the last 24 h vs the week before):" + ("" if tips else " none"))
    for t in tips:
        print(f"  {t['term']:<30} {t['mentions']:>3} mentions, {t['lift']}x usual")
    return 0


def cmd_setup(args) -> int:
    from newsdesk import setup as setup_mod

    if args.x_account:
        return setup_mod.add_x_account(args.accounts_db)
    return setup_mod.write_env(
        Path(args.env_file), Path(args.example), interactive=not args.non_interactive, force=args.force
    )


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="newsdesk", description=__doc__.split("\n")[0])
    p.add_argument("--config", help="config.yaml path (default: NEWSDESK_CONFIG or ./config.yaml)")
    p.add_argument("--env-file", default=".env", help=".env path (default ./.env)")
    p.add_argument("--log-format", choices=["text", "json"])
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("run", help="run the pipeline")
    s.add_argument("--once", action="store_true", help="one cycle, then exit")
    s.set_defaults(fn=cmd_run)

    s = sub.add_parser("dry-run", help="full pipeline with the console publisher")
    s.add_argument("--samples", action="store_true", help="use the bundled sample feeds (offline)")
    s.add_argument("--offline", action="store_true", help="use the rules provider, never the LLM")
    s.add_argument("--db", default="data/dryrun.db")
    s.add_argument("--out", default="data/dry_run_published.jsonl")
    s.add_argument("--reset", action="store_true", help="start from an empty dry-run database")
    s.set_defaults(fn=cmd_dry_run)

    s = sub.add_parser("audit-feeds", help="fetch every enabled source once")
    s.set_defaults(fn=cmd_audit_feeds)

    for name, fn, hlp in (
        ("today", cmd_today, "today's tier-1 coverage"),
        ("maintenance", cmd_maintenance, "apply retention"),
    ):
        s = sub.add_parser(name, help=hlp)
        s.add_argument("--db")
        s.set_defaults(fn=fn)

    s = sub.add_parser("inspect", help="show an item and its decision trail")
    s.add_argument("id")
    s.add_argument("--db")
    s.set_defaults(fn=cmd_inspect)

    s = sub.add_parser("export", help="export items")
    s.add_argument("--csv", action="store_true", required=True)
    s.add_argument("--state")
    s.add_argument("--days", type=int)
    s.add_argument("--out")
    s.add_argument("--db")
    s.set_defaults(fn=cmd_export)

    s = sub.add_parser("dashboard", help="web dashboard")
    s.add_argument("--host")
    s.add_argument("--port", type=int)
    s.add_argument("--db")
    s.set_defaults(fn=cmd_dashboard)

    for name in ("approve", "reject"):
        s = sub.add_parser(name, help=f"{name} a held or pending item")
        s.add_argument("id")
        s.add_argument("--db")
        s.set_defaults(fn=cmd_decide)

    s = sub.add_parser("config-check", help="validate configuration")
    s.set_defaults(fn=cmd_config_check)

    s = sub.add_parser("post", help="submit an ad-hoc story (it passes every gate)")
    s.add_argument("--title", required=True)
    s.add_argument("--body", default="")
    s.add_argument("--body-file", help="read the body from a file")
    s.add_argument("--url")
    s.add_argument("--region", help="e.g. US, EU, GB")
    s.add_argument("--event", help="attach as a live update to this event key")
    s.add_argument("--official", action="store_true", help="the text is from an official source")
    s.add_argument("--db")
    s.set_defaults(fn=cmd_post)

    s = sub.add_parser("report", help="weekly desk report or week-in-review draft")
    s.add_argument("kind", choices=["weekly", "recap"])
    s.add_argument("--days", type=int, default=7)
    s.add_argument("--out")
    s.add_argument("--send", action="store_true", help="also send it to the notification chats")
    s.add_argument("--offline", action="store_true", help="recap without the model")
    s.add_argument("--db")
    s.set_defaults(fn=cmd_report)

    s = sub.add_parser("beats", help="per-currency coverage and missed tier-1 releases")
    s.add_argument("--days", type=int, default=7)
    s.add_argument("--db")
    s.set_defaults(fn=cmd_beats)

    s = sub.add_parser("chain", help="macro chain per currency")
    s.add_argument("ccy", nargs="*")
    s.add_argument("--db")
    s.set_defaults(fn=cmd_chain)

    s = sub.add_parser("focus", help="faded themes and suggested focus")
    s.add_argument("--fade")
    s.add_argument("--unfade")
    s.add_argument("--days", type=int)
    s.add_argument("--db")
    s.set_defaults(fn=cmd_focus)

    s = sub.add_parser("setup", help="write .env from .env.example; add an X account")
    s.add_argument("--example", default=".env.example")
    s.add_argument("--non-interactive", action="store_true", help="copy the template with empty values")
    s.add_argument("--force", action="store_true", help="overwrite an existing .env")
    s.add_argument("--x-account", action="store_true", help="add an X (twscrape) account instead")
    s.add_argument("--accounts-db", default="data/x_accounts.db")
    s.set_defaults(fn=cmd_setup)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logsetup.setup(fmt=args.log_format)
    try:
        return args.fn(args)
    except config_mod.ConfigError as e:
        print(e, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
