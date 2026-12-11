# Contributing

Thanks for your interest in newsdesk.

## Setup

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
cp .env.example .env
newsdesk dry-run --samples --reset
```

## Before opening a pull request

```bash
ruff check . && ruff format .
pytest
gitleaks detect --source .
```

CI runs the same checks on Python 3.11, 3.12 and 3.13.

## Guidelines

- **One behaviour, one test.** A new quality rule or gate comes with a test named after the behaviour it guarantees (for example `test_preview_figures_not_published_as_actual`).
- **Hold, don't drop.** A new gate returns a gate name and a reason, so the item is `HELD` and visible. Never add a path that discards an item silently.
- **Configuration over code.** Names, lists and thresholds that an editor might change belong in `config.yaml`, with a default in `newsdesk/config.py`.
- **No secrets anywhere in the repository.** Secrets come from the environment. Read them by the env-var name given in config (`auth_env`, `token_env`).
- **Synthetic fixtures.** Tests and sample feeds use fictional headlines and dates relative to now.
- **Adapters.** New sources, publishers and racer adapters follow the contracts in the README and need a fixture test.
