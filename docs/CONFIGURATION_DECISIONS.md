# Configuration decisions

newsdesk runs end to end in dry-run with the shipped defaults. Before switching to `NEWSDESK_MODE=live`, go through this checklist. Each item is a judgement call or needs an account you own. Run `NEWSDESK_MODE=live newsdesk config-check` when you are done: it lists anything an enabled option still needs.

## 1. Publisher

- [ ] **Adapter.** Set `publishing.adapter` to one of:
  - `console` (default): a local JSONL file.
  - `webhook`: any REST endpoint.
  - `wordpress`.
  - `multi`: every entry in `targets` at once.
- [ ] **Endpoints and secrets.** Fill in the endpoints (`create_url` / `read_url`, or the WordPress `base_url`) and set the matching secrets in `.env`.
- [ ] **Read-back.** Publish a test post and confirm that it reads back.
- [ ] **Lookup endpoint.** Optionally set `publishing.webhook.lookup_url`, so stories posted by hand or before a crash are found before a new one is created.
- [ ] **Default image.** Set `publishing.default_image_url`. Re-hosting third-party images (`publishing.rehost_og_images`) is off by default because it is a licensing question.
- [ ] **Taxonomy.** Make `categories` and `tags` match the target site exactly.

## 2. Approval

- [ ] **Auto-approve tiers.** Choose `approval.auto_approve_tiers`:

  | setting | effect |
  |---|---|
  | `[2, 3]` | Only tier 1 needs a person. |
  | `[3]` | Tiers 1 and 2 need a person. |
  | `[]` | A person reviews everything. |

  Tier 1 can never be auto-approved.
- [ ] **Telegram.** Set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_IDS`, then press Approve on a dry-run item to confirm it works.
- [ ] **Dashboard.** Set `DASHBOARD_TOKEN` (16+ characters). Reach the dashboard only through an SSH tunnel or a TLS reverse proxy.
- [ ] **SLA and alerts.** Review `approval.approval_sla_minutes` (pending approvals) and `monitoring.sla_minutes` (tier-1 releases with no story) and the hold-notification policy.

## 3. Model

- [ ] **Provider.** Set `llm.provider: anthropic` with `ANTHROPIC_API_KEY`, or `rules` for no model.
- [ ] **Model and budget.** Pick `llm.model` and `llm.effort`: a larger model costs more and writes better. Set the hourly budget. Official sources and data prints bypass the budget.

## 4. Sources and editorial lists

- [ ] **Sources.** Run `newsdesk audit-feeds` and confirm every source shows `OK`. Add licensed wires through the `json_api` adapter if you have them.
- [ ] **Calendar.** Choose the calendar source. `fred_calendar` gives official US release dates with a free `FRED_API_KEY`.
- [ ] **Editorial lists.** Review `entities`, `relevance.landmark_entities`, `relevance.supply_chokepoints` / `supply_producers`, `quality.series_qualifiers` and `quality.forecasters` (see [DESIGN.md](DESIGN.md#editorial-configuration-operators-maintain)).

## 5. Optional features

Each feature is off unless noted. Turn it on with its settings block.

| feature | setting | needs | consider |
|---|---|---|---|
| Market pulse: FX move alerts with the story that explains them, or a "possible miss" | `features.pulse` | network access; `TWELVEDATA_API_KEY` only for the `twelvedata` provider | Polls once per cycle, so a move is noticed within about one cycle. Tune `k_sigma` and `min_pips` on recorded data before relying on alerts. |
| Measured reaction: price reaction added as an update to top-tier stories | `features.reaction` | pulse | Adds an update after `window_minutes`. |
| Release racer: drafts official prints from the agency at release time | `features.racer` | network access; `BLS_API_KEY` optional | Ships with a BLS adapter. Other agencies need an adapter and a fixture test (see the README). |
| Macro chain: background brief for the model (on by default) | `features.macro_chain` | nothing | A summary that copies the brief is held as `context_leak`. |
| Featured slots | `featured` | a publisher that supports featuring | Set slot count and TTL. |
| X sources | `sources` with `type: x` | the `x` extra and an account | Optional; RSS sources cover most needs. |

## 6. Deployment

- [ ] **Mode.** Use Docker (`docker compose up -d`) or systemd (`deploy/`).
- [ ] **Secrets.** Set `.env` to mode 600. Keep no secrets in images, user-data or the repository.
- [ ] **Database.** Choose SQLite (default) or Postgres via `DATABASE_URL`. The test suite runs on SQLite, so test Postgres in staging before relying on it.
- [ ] **Retention.** Set `retention` and enable the maintenance timer.
