# newsdesk

**A real-time financial news pipeline: it ingests market and macro news, drafts stories with an LLM, checks every claim against the source and the official calendar, and publishes only after approval.**

[![CI](../../actions/workflows/ci.yml/badge.svg)](../../actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

![Dashboard: held items, each with the gate and reason that stopped it](docs/screenshot.png)

## What it does and why

A markets desk needs to be fast and right. Central-bank decisions, data releases and supply shocks move prices within seconds, and a story that reports a consensus forecast as the actual result does more harm than no story.

newsdesk automates the fast part and puts deterministic checks around the risky part:

1. **Ingest.** It polls RSS/Atom feeds, JSON APIs, official release calendars, and optionally X accounts and market prices.
2. **Group.** Items from different sources about the same event are grouped into one story, so ten wire headlines about one rate decision become one story with updates.
3. **Draft.** An LLM (Claude, or an offline rules provider) writes a short headline and summary.
4. **Verify.** Quality gates compare the draft with the source and with the official calendar: figures, dates, names, quotes, regions and causes.
5. **Approve.** Low tiers can publish automatically. Top-tier stories always go to a person, through Telegram buttons, the dashboard or the CLI.
6. **Publish.** One worker holds a publish lock, writes to the site, reads the post back to confirm it, and records it in a ledger.

High-priority events have an SLA. If a scheduled tier-1 release has no story within `monitoring.sla_minutes`, or an approval waits longer than `approval.approval_sla_minutes`, the desk is alerted.

Anything that fails a check is **held with a reason** that you can see in Telegram, on the dashboard and in the CLI. Nothing is published silently, and nothing is dropped silently.

## Architecture

```mermaid
flowchart LR
    subgraph ingest["Ingestion"]
        RSS[RSS / Atom]
        JSON[JSON APIs]
        X[X accounts<br/>optional]
        CAL[Official calendars]
        MKT[Market prices]
    end

    subgraph process["Processing"]
        N[Normalise<br/>URL, title, UTC time, age]
        D{{Dedup and<br/>event grouping}}
        S[LLM draft<br/>Claude or offline rules]
        C[Corrections<br/>entities, dates, verbs,<br/>months, causes]
    end

    subgraph gates["Quality gates"]
        V{{Validators<br/>figures, quotes, regions,<br/>series, tags, boilerplate}}
        RV{{Release verification<br/>against the calendar}}
        T[Tiering]
    end

    subgraph approve["Approval"]
        SM[(State machine)]
        TG[Telegram / dashboard / CLI]
        AUTO[Auto-approve<br/>tiers 2-3 only]
    end

    subgraph publish["Publishing"]
        L{{Publish lock}}
        W[Adapter write<br/>webhook / WordPress / console]
        RB{{Read-back check}}
        LED[(Publish ledger)]
    end

    MON[Monitoring<br/>heartbeat, source health,<br/>SLA alerts]
    HELD[[HELD with gate + reason]]

    RSS & JSON & X --> N --> D --> S --> C --> V --> RV --> T --> SM
    CAL -.-> RV
    MKT -.->|pulse alerts| TG
    D -->|duplicate| SM
    V & RV -->|fail| HELD
    HELD --> SM
    SM -->|tier 1 or held| TG
    SM --> AUTO
    TG -->|approve| L
    AUTO --> L --> W --> RB -->|confirmed| LED
    RB -->|fail| HELD
    LED --> MON
    SM --> MON --> TG
```

Every item moves through one state machine. Each transition is a compare-and-set in the database, and each decision is recorded:

```
NEW → NORMALISED → PROCESSED → PENDING_APPROVAL → APPROVED → PUBLISHING → PUBLISHED
            ↘ DUPLICATE        ↘ HELD (gate + reason) ⇄ approve / reject → REJECTED
```

[docs/DESIGN.md](docs/DESIGN.md) lists every failure mode the pipeline prevents, layer by layer, and the trade-offs behind the design.

## Key features

- **Cross-source event grouping and dedup.** Items get event keys (`cpi:US:<date>`, per-speaker keys for central-bank speeches, per-country PMI keys) and title-similarity matching, so many sources about one event become one story with updates. Updates must share an entity with their story and must not repeat it.
- **Release verification against official calendars.** A data story is published only when the economic calendar, or the official agency calendar, shows the release. Preview and consensus figures are never published as actual results.
- **Entity and date correction.** A name dictionary strips invented first names and flags unknown officials. Years and reference months are corrected against the source and the publish time. Direction verbs ("rises", "holds") are recomputed from the figures.
- **Source-grounded checks.** Every number, quotation and region in a headline must appear in the source. Invented causes and generic market-impact lines are removed.
- **Boilerplate filtering.** Publication notices, research papers, round-ups, placeholder titles and model disclaimers are filtered or held.
- **Approval state machine.** Hold-with-reason, a full decision trail per item, Telegram approve/reject buttons, and a rule that tier 1 always needs a person.
- **Publish lock with read-back.** Only one worker can publish an item. Every write is read back before it counts. Recovery after a crash checks for an existing post. Outages retry with backoff.
- **Source health and SLA alerts.** Per-source failure tracking, stage heartbeats, an alarm when stories are approved but none are published, and tier-1 SLA alerts from the calendar.
- **Secret redaction in logs.** Secret values from the environment are scrubbed from every log line and HTTP error, including API keys passed in query strings.
- **Pluggable everything.** Source types, LLM providers, publishers (including `multi` for several targets at once) and release-racer adapters register through small interfaces.
- **Optional desk tools.**
  - Release racer: drafts the official print as soon as the agency publishes it.
  - Market pulse: FX move alerts with the story that explains each move.
  - Measured price reaction.
  - Macro-chain background brief for the model.
  - Per-currency beat coverage.
  - Weekly report and recap.
  - Ad-hoc stories that pass the same gates.

## Quickstart

### Local

Requires Python 3.11 or later.

```bash
git clone <repository-url> newsdesk && cd newsdesk
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
cp .env.example .env               # nothing is required for a dry run

newsdesk dry-run --samples --reset # offline: bundled sample feeds, no network, no API key
newsdesk inspect <id> --db data/dryrun.db                     # decision trail of one item
newsdesk approve <id> --db data/dryrun.db && newsdesk dry-run --samples   # release a pending item
```

`dry-run` uses its own database (`data/dryrun.db`) and writes what it would publish to `data/dry_run_published.jsonl`. With real feeds:

```bash
newsdesk audit-feeds               # fetch every configured source once
newsdesk dry-run --reset           # uses Claude if ANTHROPIC_API_KEY is set, otherwise offline rules
```

### Docker

```bash
cp .env.example .env && chmod 600 .env
docker compose build
docker compose run --rm newsdesk dry-run --samples --reset
docker compose up -d               # pipeline, plus the dashboard on 127.0.0.1:8080
```

## Configuration reference

Configuration has two layers:

- **`.env`** holds secrets and deployment settings.
- **`config.yaml`** holds behaviour. Every key has a default in `newsdesk/config.py`.

`newsdesk config-check` validates both and shows which secrets are set, never their values. Before going live, go through [docs/CONFIGURATION_DECISIONS.md](docs/CONFIGURATION_DECISIONS.md).

### `.env`

| variable | purpose |
|---|---|
| `NEWSDESK_MODE` | `dry-run` (default) or `live`. |
| `NEWSDESK_CONFIG` | Path to `config.yaml`. |
| `DATABASE_URL` | Default `sqlite:///data/newsdesk.db`. `postgresql://…` needs the `postgres` extra. |
| `LOG_LEVEL`, `LOG_FORMAT` | `INFO` and `text` by default. Use `json` for log shipping. |
| `LOG_FILE`, `LOG_MAX_BYTES`, `LOG_BACKUPS` | Optional log file with built-in rotation (default 10 MB × 5). |
| `ANTHROPIC_API_KEY` | Claude. Without it, dry-run uses the offline `rules` provider, and live mode refuses to start unless `llm.provider: rules`. |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_IDS` | Approvals and alerts. Commands from any other chat are ignored. |
| `DASHBOARD_TOKEN` | Bearer token for the dashboard (16+ characters). |
| `WEBHOOK_TOKEN` | Bearer token for the webhook publisher. |
| `WP_USER`, `WP_APP_PASSWORD` | WordPress application password. |
| `FRED_API_KEY` | Official US release dates (`type: fred_calendar`). |
| `BLS_API_KEY` | Optional. Raises the BLS daily cap for the release racer. |
| `TWELVEDATA_API_KEY` | Only for `features.pulse.provider: twelvedata`. |
| `PROXY_URLS` | Optional proxies for sources marked `use_proxy: true`. |

### `config.yaml`

| section | controls |
|---|---|
| `app` | Mode, database, cycle length, and `max_item_age_hours` (older items are held, so a resurfaced story is never posted as new). |
| `llm` | Provider (`anthropic` / `rules`), model, effort, `max_tokens`, attempts, and the hourly budget (official sources and data prints bypass it). |
| `sources` | Each source's `type` (`rss`, `json_api`, `x`, `calendar`, `fred_calendar`), `url`, `poll_seconds`, `official`, `region`, `lane`, `use_proxy` and `rate_limit_per_minute`. JSON sources add `items_path`, `fields` and `auth_env`. |
| `calendar` | The calendar source, match window and release tolerance. |
| `keywords`, `relevance` | Relevance signals: high-impact and fiscal terms, landmark entities, supply chokepoints and producers. |
| `entities` | The name dictionary: canonical name, surname, aliases, institution, region, and whether the person is a speaker. |
| `categories`, `tags` | The target site's taxonomy, with classifier classes, lanes, `require_any` terms and `topic_map`. |
| `tiers` | Tier-1 event types and regions, and tier-2 classes. |
| `approval` | `auto_approve_tiers` (tier 1 is never allowed), hold notifications and the approval SLA. |
| `publishing` | Adapter (`console`, `webhook`, `wordpress` or `multi`), update cap, retries, lock TTL, default image, and endpoint settings. |
| `quality` | Series qualifiers, forecasters and boilerplate patterns. |
| `beats` | Per-currency desks: institutions, people, releases and country terms. |
| `features.*` | `macro_chain` (on), and `pulse`, `reaction` and `racer` (off by default). |
| `featured`, `monitoring`, `dedup`, `focus`, `retention`, `topics` | Featured slots, alert thresholds and SLAs, similarity thresholds, faded themes, retention, and topic slugs. |

## CLI reference

| command | what it does |
|---|---|
| `newsdesk run [--once]` | Run the pipeline. Live mode refuses to start while anything it needs is missing. |
| `newsdesk dry-run [--samples] [--offline] [--reset]` | Full pipeline with the console publisher and a separate database. |
| `newsdesk audit-feeds` | Fetch each enabled source once and report `OK` / `EMPTY` / `FAIL`. |
| `newsdesk today` | Today's tier-1 calendar against coverage, plus holds by gate. |
| `newsdesk inspect <id>` | One item and every decision about it. An id prefix is enough. |
| `newsdesk approve <id>` / `reject <id>` | Human decisions. |
| `newsdesk export --csv [--state HELD] [--days 7] [--out f.csv]` | Items as CSV. |
| `newsdesk post --title "…" [--body …] [--url …] [--region US] [--event KEY]` | Submit an ad-hoc story. It passes every gate and the normal approval. |
| `newsdesk report weekly\|recap [--days 7] [--out f.md] [--send]` | Desk report (tier-1 coverage, market moves, delays, holds, beats) or a week-in-review draft. |
| `newsdesk beats [--days 7]` | Stories per currency beat, and missed tier-1 releases. |
| `newsdesk chain [USD EUR …]` | The macro chain per currency. |
| `newsdesk focus [--fade T] [--unfade T]` | Faded themes and suggested focus. |
| `newsdesk dashboard [--host] [--port]` | Web dashboard and API. Needs `DASHBOARD_TOKEN`. |
| `newsdesk config-check` | Validate the configuration. |
| `newsdesk maintenance` | Apply retention. |
| `newsdesk setup [--x-account]` | Write `.env` interactively (secrets are read without echo, file mode 600). |

In Telegram, every pending or important held item arrives with **Approve / Reject** buttons. The commands are `/status`, `/held`, `/pending`, `/approve <id>`, `/reject <id>`, `/fade <term>`, `/unfade <term>` and `/focus`.

## Extending

### Adding a source adapter

```python
# newsdesk/sources/mysource.py
from newsdesk.sources.base import register


@register("mytype")
class MySource:
    def __init__(self, cfg: dict):  # the source's entry from config.yaml
        self.cfg, self.name = cfg, cfg["name"]

    def fetch(self) -> list[dict]:
        # dicts with: key (stable id), url, title, summary, published, image (optional)
        ...
```

Then:

1. Add `"mytype"` to `VALID_SOURCE_TYPES` in `config.py` and to `sources/base.py::load_adapters`.
2. Use `newsdesk.net.get()` for HTTP. It retries with backoff, honours rate limits and `Retry-After`, and redacts secrets from errors. Read credentials with `os.environ[cfg["auth_env"]]`, never from `config.yaml`.
3. Add a fixture test, then run `newsdesk audit-feeds`.

Most JSON APIs need no code: use `type: json_api` with `items_path` and a `fields` mapping.

### Adding a publisher adapter

Subclass `newsdesk.publishing.base.Publisher`:

| method | contract |
|---|---|
| `create_story(item) → PublishResult` | Write, **read back** and compare, then return `PublishResult.ok(ref, url)`. |
| `add_update(story, item) → PublishResult` | Same read-back rule. |
| `find_existing(item) → PublishResult \| None` | Return the existing post if this item was already written, for idempotency after a crash. |
| `set_featured` / `clear_featured` | Optional. Return `True` only when a read-back confirms it. |

Return `PublishResult.held(reason, gate)` when the endpoint refuses (4xx); that needs a person. Return `PublishResult.failed(reason, outage=True)` for 5xx or network errors; those retry with backoff. Register the adapter in `publishing/base.py::get_adapter` and `VALID_PUBLISHERS`.

### Adding a release-racer adapter

```python
from newsdesk.features.racer import adapter


@adapter("myagency")
def my_agency(race: dict, event: dict, fetch=None) -> dict | None:
    # Return None until the agency shows the expected period, never an older print.
    return {"title": "...", "summary": "... Source: ...", "url": "https://..."}
```

Then add `{event_type: ..., region: ..., adapter: myagency}` to `features.racer.races`. The story it returns passes every gate. Test it with a recorded response passed as `fetch`, as `tests/test_features.py` does for BLS.

## Deployment

**Docker.** Use `docker compose up -d` (see Quickstart). The dashboard binds to loopback only.

**systemd** on any Linux host:

```bash
sudo useradd --system --home /opt/newsdesk newsdesk
sudo git clone <repository-url> /opt/newsdesk && cd /opt/newsdesk
sudo python3 -m venv .venv && sudo .venv/bin/pip install .
sudo cp .env.example .env && sudo chmod 600 .env && sudo chown newsdesk .env   # fill in
sudo mkdir -p data && sudo chown newsdesk data
sudo -u newsdesk .venv/bin/newsdesk dry-run --samples --reset                  # smoke test
sudo cp deploy/*.service deploy/*.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now newsdesk newsdesk-maintenance.timer
sudo systemctl enable --now newsdesk-dashboard                                 # optional
```

Before setting `NEWSDESK_MODE=live`:

- `newsdesk audit-feeds` shows every source `OK`.
- A test post reads back from the publisher.
- Telegram approvals work.
- `auto_approve_tiers` is what you intend.
- The dashboard is reachable only through an SSH tunnel or a TLS reverse proxy.
- No secrets are in images, user-data or the repository.

## Testing

```bash
pytest                          # unit, regression and end-to-end tests
ruff check . && ruff format --check .
gitleaks detect --source .
```

The suite includes:

- an end-to-end dry run over the bundled sample feeds;
- one regression test per quality rule (`tests/test_quality_rules.py`);
- concurrency tests for the state machine and publish lock;
- security tests for log redaction and the dashboard;
- a repository-hygiene scan.

CI runs all of it on every push and pull request.

## Project structure

```
newsdesk/
├── cli.py, pipeline.py, config.py, storage.py, net.py
├── sources/        rss, json_api, x, calendar, official_calendar, market, runner
├── processing/     normalise, llm, summarise, signals, tagging, tiering, timeparse, topics
├── quality/        dedup, events, classify, corrections, figures, validators
├── approval/       state machine, review, actions, telegram
├── publishing/     publisher (lock, retries), console, webhook, wordpress, multi
├── monitoring/     heartbeat, source health and SLA, notifications, logging
├── features/       racer, pulse, reaction, macro_chain, beats, reports, focus, adhoc, featured/
├── dashboard/      API and single-page UI
├── prompts/        LLM prompt templates
└── samples/        synthetic feeds for offline dry runs
tests/              pytest suite
docs/               DESIGN.md, CONFIGURATION_DECISIONS.md, screenshot.png
deploy/             systemd units
config.yaml         default behaviour
.env.example        secrets template
```

## Troubleshooting

**`No module named 'newsdesk'` on macOS.** Python 3.13+ ignores `.pth` files that carry the macOS "hidden" flag, and some synced folders (such as `~/Documents`) set that flag on files inside `.venv`. Run `python -m newsdesk …` from the repository root, or create the venv outside the synced folder.

**A data story stays held as `calendar_unverified`.** The calendar has not confirmed the release yet, or the calendar source is rate-limited. Check `newsdesk audit-feeds`, then release the item with `newsdesk approve <id>` once you have confirmed the print.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)
