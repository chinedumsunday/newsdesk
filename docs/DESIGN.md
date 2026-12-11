# Design

This document explains what newsdesk guards against, how its main parts fit together, and which editorial lists an operator maintains. For setup and commands, see the [README](../README.md). For the settings to choose before going live, see [CONFIGURATION_DECISIONS.md](CONFIGURATION_DECISIONS.md).

## Design principles

1. **Nothing is dropped silently.** Every item that fails a check moves to `HELD` with the gate name and a reason. There is no "discard" state. A person can release or reject any held item.
2. **Nothing is published silently.** Only the publisher writes `PUBLISHED`, and it writes the publish-ledger row in the same database transaction. The ledger is the only record that a story reached the site.
3. **The model drafts; deterministic code decides.** The LLM writes the headline and summary. The checks that decide whether the text may go out are plain code, and each one has its own test.
4. **Editorial knowledge lives in configuration.** Names, lists and thresholds are in `config.yaml`, not in code paths.

## Failure modes this pipeline prevents

Each entry names the failure, then the mechanism that blocks it and the module that implements it. A hold reason in backticks (`like_this`) is the gate name shown in Telegram, on the dashboard and in `newsdesk inspect`.

### Ingestion

| failure | prevented by |
|---|---|
| The same item is processed again after a restart | Seen state is stored in the database, not in memory (`storage.py`, `sources/runner.py`). |
| An old story resurfaces in a feed and is posted as new | Items older than `app.max_item_age_hours` are held (`processing/normalise.py`). |
| A keyword matches inside another word ("fed up" read as the Fed, "oil" inside "turmoil") | Word-boundary matching for every keyword list (`processing/signals.py`, `processing/tagging.py`). |
| An aggregator link is posted instead of the original article | The real URL is extracted from the aggregator's markup (`sources/rss.py`). |
| Mixed time zones produce wrong ordering or wrong "today" | Every timestamp is converted to timezone-aware UTC ISO-8601 at ingestion (`processing/timeparse.py`). |
| A calendar placeholder ("-", "n/a") is read as a value | Placeholders are treated as missing (`sources/calendar.py`). |
| A broken feed fails quietly | Per-source health tracking and alerts; `newsdesk audit-feeds` fetches each source once and reports `OK` / `EMPTY` / `FAIL` (`monitoring/health.py`). |

### Dedup and event grouping

| failure | prevented by |
|---|---|
| Several sources reporting one event become several stories | Cross-source event keys (`type:region:date`) plus title similarity group them into one story with updates (`quality/events.py`, `quality/dedup.py`). |
| A passing mention in a summary ("ahead of the minutes") groups unrelated items | The event key is built from the headline and source title only, never from the LLM summary. |
| Every central-bank speaker on one day shares a single event | A speech key includes the speaker's surname, from the entity dictionary. |
| A possessive country ("Japan's …") is read as a speaker | Possessive country names are excluded from speaker detection. |
| Flash PMIs for several euro-area countries and the bloc collapse into one story, or one release is split into several | PMI keys are per country; sibling series of one release (headline and core, m/m and y/y) coalesce into one key. |
| A decision and its effective date become two events | A single decision with an effective date is one event (`quality/validators.py`). |

### LLM output

| failure | prevented by |
|---|---|
| A preview or consensus figure is published as the actual result | The release-verification gate checks figure headlines against the official calendar and holds preview sources as `preview_as_result` (`quality/figures.py`, `quality/validators.py`). |
| A private payroll survey is labelled as the official payrolls report | A private-payroll source relabels the headline to name the survey (`quality/figures.py`). |
| The headline compares against an unrevised prior when the source gives a revision | The revised prior is used when the source states one. |
| "Holds at X" when the figure moved, or a direction verb that contradicts the numbers | The verb is recomputed from the from/to figures (`correct_hold_vs_previous`, `correct_to_from_verb`). |
| The headline uses the publication month instead of the data's reference month | The headline month is corrected to the source's reference month (`correct_unreleased_month`). |
| The model invents a first name the source never gave | First names absent from the source are stripped, using the surname dictionary (`quality/figures.py`). |
| "This year" becomes a stale year | The prompt carries the publish date, and years absent from the source are corrected against publish time (`processing/llm.py`, `correct_unsourced_years`). |
| An invented cause ("as investors …", "amid …") | A causal clause whose content words are not in the source is removed (`quality/corrections.py`). |
| Boilerplate about the source or the model ("the source gives no further detail") | Disclaimers are stripped (`quality/figures.py`, `quality.boilerplate_patterns`). |
| Generic market-impact claims not in the source | Stripped unless a measured price reaction exists (`quality/corrections.py`). |
| Paraphrased or invented quotations | Quoted text must appear in the source, otherwise `unverified_quote`. |
| The summary copies the background brief given to the model | Held as `context_leak`. |

### Validation

| failure | prevented by |
|---|---|
| A raw feed title ("Press release 03/02") published as a headline | Held as `placeholder_title`. |
| A number in the headline that the source does not contain | Held as `unsourced_figure`. |
| Publication notices, research papers and non-market statistics treated as news | Held as `not_news` (`quality/classify.py`). |
| A bank's forecast change written as an official revision | A private institution's forecast change must name the institution, otherwise `unattributed_forecast`. |
| Two releases joined into one headline | Held as `two_events`. |
| A country print extrapolated to a whole region | A region named in the headline must be in the source, otherwise `region_not_in_source`. |
| A labour headline that does not say which series it reports | Held as `series_unnamed` (`quality.series_qualifiers`). |
| Live blogs and round-ups posted as stories | Held as `roundup`. |
| A data story posted when the calendar does not show the release | Held as `calendar_unverified` until the calendar confirms it. |
| A specialist source feeding unrelated categories, or analysis on topics the desk does not cover | Lane sources feed only their lane's categories; analysis categories can require covered terms (`require_any`). |
| A story with no tag, or a default tag that hides a mistake | Held as `no_tag`; there are no default tags. |

### Approval

| failure | prevented by |
|---|---|
| A top-tier story goes out without a person seeing it | Tier 1 can never be auto-approved; `config-check` rejects a config that tries. |
| An item is approved twice, or approved and rejected at once | Every state change is a compare-and-set in the database (`approval/state.py`). |
| Rejected items vanish with only a log line | Every rejection is `HELD` with gate and reason, and every decision is in the trail (`newsdesk inspect`). |
| Faded themes suppress an important release | Faded themes expire and never suppress a data release or a landmark entity (`features/focus.py`). |

### Publishing

| failure | prevented by |
|---|---|
| A story is published twice by concurrent workers | A publish lock with a TTL; the item moves `APPROVED → PUBLISHING` by compare-and-set (`publishing/publisher.py`). |
| A redirect or error page is counted as success | Every write is read back and compared before `PUBLISHED` is recorded (`publishing/webhook.py`, `wordpress.py`, `console.py`). |
| A crash between write and record causes a duplicate post | Before creating, the adapter is asked for an existing post (`find_existing`, optional `lookup_url`). |
| A transient outage burns retries or drops the story | 5xx and network errors retry with backoff without using up attempts; repeated failure holds `publish_failed`. |
| A failed update is posted as a new story | An update that fails stays an update and is held. |
| An unrelated item is attached as an update, or a restatement is posted as a new update | Updates must share a named entity with the story (`update_mismatch`) and must not repeat it (`redundant_update`). |
| A busy story accumulates unlimited updates | The update cap holds further updates as `update_cap`. |
| An item is stuck in `PUBLISHING` after a crash | Items whose lock expired are recovered, and the backlog is always drained. |
| A missing image blocks or drops a post | The configured default image is used; re-hosting third-party images is off by default. |

### Monitoring

| failure | prevented by |
|---|---|
| Items are approved but nothing reaches the site | Published counts come from the ledger; the heartbeat alarms when approved > 0 and published = 0 (`monitoring/heartbeat.py`). |
| A stage stops without anyone noticing | Every stage writes a heartbeat row. |
| A scheduled top-tier release has no story | Tier-1 SLA alerts compare the calendar with published stories (`monitoring/health.py`). |
| Alerts are lost during a cooldown | Alerts found during cooldown stay pending and are sent afterwards. |

### Security

| failure | prevented by |
|---|---|
| A secret appears in a log line or an error message | Secret values from the environment are redacted from every log record and HTTP error (`monitoring/log.py`, `net.py`). |
| Anyone can approve through the bot | Telegram commands are accepted only from `TELEGRAM_CHAT_IDS`. |
| The dashboard is open to the internet | It needs a bearer token of at least 16 characters and binds to `127.0.0.1` by default. |
| Secrets are committed | `.gitignore` excludes every env file except the template; CI runs gitleaks; a repository-hygiene test scans tracked files. |
| An ad-hoc post bypasses review | Ad-hoc stories enter as `NEW` and pass every gate and the normal approval. |

## Architecture decisions and trade-offs

### Human approval gate

Financial news is judged on accuracy more than speed: a wrong figure under a trusted name costs more than a story that is two minutes late. Tier 1 always needs a person, while tiers 2 and 3 can be auto-approved (`approval.auto_approve_tiers`). This keeps people's attention on the few stories where it matters. The cost is latency on the most important stories, so the pipeline works to shorten that path: approve buttons in Telegram, a pending-approval SLA alert, and the release racer, which drafts the official print as soon as the agency publishes it.

### Publish lock with read-back

The publisher claims an item with a compare-and-set from `APPROVED` to `PUBLISHING` and holds a lock with a TTL. Only one worker can publish an item, and an item whose worker died is recovered when the lock expires. After each write, the adapter reads the post back and compares it, because HTTP status codes from content systems are not reliable evidence of success. The trade-off is one extra request per write, which is cheap next to a phantom or duplicate story.

### Hold-with-reason state machine

A single state machine (`NEW → … → PUBLISHED`, with `DUPLICATE`, `HELD` and `REJECTED`) replaces separate queues and drop paths. Every gate has the same outcome on failure: `HELD`, plus a gate name and a reason. This gives operators one place to look, one way to release an item, and a full decision trail per item. The trade-off is that a misconfigured gate fills the held list rather than failing quietly. The dashboard groups holds by gate so that this is visible quickly.

### Offline rules fallback

`llm.provider: rules` runs the whole pipeline without a model or an API key. It copies the source title as the headline and uses keyword classification. It makes dry runs, CI and demos deterministic, and it keeps the pipeline running if the model provider is unavailable. Because it does not rewrite text, judgement-heavy gates behave more strictly than with the model. Live mode refuses to start without an API key unless the operator sets `llm.provider: rules` explicitly.

### Deterministic corrections after the model

Prompt instructions alone do not stop a model from inventing a first name or a cause. newsdesk lets the model write freely, then applies small, tested corrections (entities, dates, verbs, months, causes) and hard gates (figures, quotes, regions). Each rule is narrow, so a new failure pattern becomes a new rule with a new test.

### Pluggable sources, model and publishers

Sources register by type (`rss`, `json_api`, `x`, `calendar`, `fred_calendar`). Publishers implement a five-method contract. Release-racer adapters register per agency. Most JSON APIs need no code at all (`type: json_api` with a field mapping). The core pipeline does not import any adapter by name.

### One process, one database

The pipeline, approvals and scheduler run in one process against SQLite by default, with Postgres as an option. This is enough for the volume of a news desk (thousands of items a day) and keeps deployment to a single service plus an optional dashboard. Moving to Postgres is a configuration change.

## Editorial configuration operators maintain

Some judgements cannot be made general by code. newsdesk keeps them as short, reviewable lists in `config.yaml`. Review them when the desk's coverage changes.

| setting | what it is | guidance |
|---|---|---|
| `relevance.landmark_entities` | Names whose mention makes a story tier 1. | Keep it short. Each entry sends every matching story to a person, so add people or companies deliberately and remove them when they stop moving markets. |
| `relevance.supply_chokepoints`, `relevance.supply_producers` | Shipping routes and producers whose disruptions count as developments. | Add a route or producer when a disruption there would move prices. Matching is by word boundary. |
| `entities` | The name dictionary: canonical name, surname, aliases and misspellings, institution, region, and whether the person is a speaker. | Roles change, so review it regularly. An unknown name next to a central bank is held rather than guessed. Speakers get their own event keys. |
| `quality.series_qualifiers` | For each labour statistic, the names of the series a headline must choose between. | Each statistics office names its series differently. Add an office's series names when you add its feed. |
| `quality.forecasters` | Private institutions whose forecast changes must be attributed. | Add the banks and research houses your sources quote. |
| `quality.boilerplate_patterns` | Phrases to strip from model output. | Add a pattern when a new kind of filler appears. Each pattern should be specific enough not to match real reporting. |
| `publishing.webhook.lookup_url` | The target site's endpoint for finding a story by external id. | Without it, only stories in newsdesk's own database are found before creating a new one. Set it if people also post to the site by hand. |
| `beats` | Per-currency desks: institutions, people, releases, country terms. | Used by beat coverage, pulse attribution, the macro chain and topics. |
| `categories`, `tags` | The site's categories and tags, with classifier classes, lanes and topic maps. | They must match the target site's taxonomy exactly. |
