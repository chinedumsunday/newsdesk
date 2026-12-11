"""Configuration: `.env` (secrets, deployment) + `config.yaml` (behaviour), validated.

Secrets never live in config.yaml. Config entries that need a credential name the
environment variable that holds it (``token_env: WEBHOOK_TOKEN``), and the value is
read with :meth:`Config.secret`. Nothing in this module ever prints a secret value.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

PACKAGE_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG = PACKAGE_DIR.parent / "config.yaml"

SECRET_ENV_NAMES = (
    "ANTHROPIC_API_KEY",
    "TELEGRAM_BOT_TOKEN",
    "DASHBOARD_TOKEN",
    "WEBHOOK_TOKEN",
    "WP_APP_PASSWORD",
    "PROXY_URLS",
    "DATABASE_URL",
    "FRED_API_KEY",
    "BLS_API_KEY",
    "TWELVEDATA_API_KEY",
)

DEFAULTS: dict[str, Any] = {
    "app": {"mode": "dry-run", "database": "sqlite:///data/newsdesk.db", "poll_seconds": 60, "max_item_age_hours": 12},
    "llm": {
        "provider": "anthropic",
        "model": "claude-haiku-5-5",
        "effort": "low",
        "max_tokens": 2048,
        "max_attempts": 3,
        "hourly_budget": 120,
        "timeout_seconds": 30,
    },
    "sources": [],
    "calendar": {
        "source": "",
        "match_window_minutes": 180,
        "release_tolerance_minutes": 2,
        "verify_classes": ["data-release"],
    },
    "keywords": {"high_impact": [], "fiscal": [], "data_print": []},
    "relevance": {"landmark_entities": [], "supply_chokepoints": [], "supply_producers": [], "require_signal": True},
    "entities": [],
    "categories": {},
    "tags": {"valid": ["USD", "EUR", "GBP", "JPY", "CAD", "AUD", "NZD", "CHF", "CNY"]},
    "tiers": {"tier1_event_types": [], "tier1_regions": [], "tier2_classes": []},
    "approval": {"auto_approve_tiers": [], "notify_holds": "important", "approval_sla_minutes": 30},
    "publishing": {
        "adapter": "console",
        "max_updates_per_story": 5,
        "max_attempts": 3,
        "lock_ttl_seconds": 300,
        "default_image_url": "",
        "targets": [],
        "rehost_og_images": False,
        "webhook": {},
        "wordpress": {},
    },
    "featured": {
        "enabled": True,
        "max_regular": 6,
        "ttl_hours": 3,
        "super_max_hours": 12,
        "window_hours": 6,
        "region_priority": ["US", "EU", "GB", "JP", "CA", "CN"],
    },
    "monitoring": {
        "heartbeat_minutes": 120,
        "source_fail_threshold": 3,
        "alert_cooldown_minutes": 60,
        "stage_stale_minutes": 15,
        "sla_minutes": 20,
    },
    "dashboard": {"host": "127.0.0.1", "port": 8080},
    "dedup": {"window_hours": 12, "title_similarity": 0.8, "min_tokens": 5},
    "quality": {"series_qualifiers": {}, "boilerplate_patterns": [], "forecasters": []},
    "focus": {"faded": [], "faded_ttl_days": 14},
    "retention": {"days": 30},
    "beats": {},
    "beats_priority": [],
    "topics": {"keywords": []},
    "features": {
        "macro_chain": {"enabled": True, "days": 42},
        "pulse": {
            "enabled": False,
            "provider": "yahoo",
            "symbols": [],
            "window_seconds": 300,
            "baseline": 120,
            "min_baseline": 20,
            "k_sigma": 5.0,
            "min_pips": 15,
            "min_pairs": 3,
            "cooldown_seconds": 900,
            "attribution_minutes": 30,
        },
        "reaction": {"enabled": False, "window_minutes": 30, "tiers": [1]},
        "racer": {"enabled": False, "window_minutes": 20, "races": []},
    },
}

VALID_SOURCE_TYPES = {"rss", "json_api", "x", "calendar", "fred_calendar"}
VALID_PUBLISHERS = {"console", "webhook", "wordpress", "multi"}


class ConfigError(ValueError):
    pass


def _deep_merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_dotenv(path: Path | str = ".env", environ: dict | None = None) -> dict:
    """Minimal .env reader: KEY=VALUE lines, # comments, optional quotes.
    Existing environment variables win over the file."""
    environ = os.environ if environ is None else environ
    p = Path(path)
    if not p.exists():
        return {}
    loaded = {}
    for raw in p.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        else:
            val = re.split(r"\s+#", val, maxsplit=1)[0].strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            continue
        loaded[key] = val
        environ.setdefault(key, val)
    return loaded


@dataclass
class Config:
    data: dict
    env: dict = field(default_factory=lambda: dict(os.environ))
    path: Path | None = None

    def get(self, dotted: str, default: Any = None) -> Any:
        cur: Any = self.data
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    def secret(self, name: str) -> str:
        """Read a secret from the environment. Returns '' when unset."""
        return (self.env.get(name) or "").strip()

    @property
    def mode(self) -> str:
        return (self.env.get("NEWSDESK_MODE") or self.get("app.mode") or "dry-run").lower()

    @property
    def database_url(self) -> str:
        return self.env.get("DATABASE_URL") or self.get("app.database")

    def sources(self, kind: str | None = None) -> list[dict]:
        out = [s for s in self.get("sources", []) if s.get("enabled", True)]
        return [s for s in out if kind is None or s.get("type") == kind]

    def redacted_summary(self) -> dict:
        """What is configured, with every secret reduced to set/unset."""
        return {
            "mode": self.mode,
            "config_file": str(self.path) if self.path else None,
            "database": re.sub(r"//[^@/]+@", "//***@", self.database_url or ""),
            "llm": f"{self.get('llm.provider')}:{self.get('llm.model')}",
            "publisher": self.get("publishing.adapter"),
            "sources_enabled": len(self.sources()),
            "secrets": {n: ("set" if self.secret(n) else "unset") for n in SECRET_ENV_NAMES},
        }


def validate(data: dict) -> list[str]:
    errors: list[str] = []
    if data["app"]["mode"] not in ("dry-run", "live"):
        errors.append("app.mode must be 'dry-run' or 'live'")
    names = set()
    for i, s in enumerate(data.get("sources") or []):
        where = f"sources[{i}]"
        if not s.get("name"):
            errors.append(f"{where}: name is required")
        elif s["name"] in names:
            errors.append(f"{where}: duplicate source name {s['name']!r}")
        names.add(s.get("name"))
        if s.get("type") not in VALID_SOURCE_TYPES:
            errors.append(f"{where}: type must be one of {sorted(VALID_SOURCE_TYPES)}")
        if s.get("type") in ("rss", "json_api", "calendar") and not s.get("url"):
            errors.append(f"{where}: url is required")
        if s.get("type") == "json_api" and not isinstance(s.get("fields"), dict):
            errors.append(f"{where}: json_api needs a 'fields' mapping")
        for key in ("api_key", "token", "password", "secret"):
            if key in s:
                errors.append(f"{where}: '{key}' must not be in config.yaml; use '{key}_env'")
    cal = data["calendar"].get("source")
    if cal and cal not in names:
        errors.append(f"calendar.source {cal!r} is not a configured source")
    auto = data["approval"].get("auto_approve_tiers") or []
    if 1 in auto:
        errors.append("approval.auto_approve_tiers may not include tier 1 (top stories need a human)")
    if any(t not in (1, 2, 3) for t in auto):
        errors.append("approval.auto_approve_tiers entries must be 1, 2 or 3")
    if data["publishing"]["adapter"] not in VALID_PUBLISHERS:
        errors.append(f"publishing.adapter must be one of {sorted(VALID_PUBLISHERS)}")
    if data["publishing"]["adapter"] == "multi":
        targets = data["publishing"].get("targets") or []
        if not targets:
            errors.append("publishing.targets must list at least one target when adapter is 'multi'")
        bad = [t for t in targets if t not in VALID_PUBLISHERS - {"multi"}]
        if bad:
            errors.append(f"publishing.targets: unknown {bad}; use console, webhook, wordpress")
        if len(set(targets)) != len(targets):
            errors.append("publishing.targets lists a target twice")
    valid_tags = set(data["tags"].get("valid") or [])
    if not valid_tags:
        errors.append("tags.valid must list at least one tag")
    for name, rule in (data.get("categories") or {}).items():
        if not isinstance(rule, dict) or not rule.get("classes"):
            errors.append(f"categories.{name}: needs a 'classes' list")
    for i, e in enumerate(data.get("entities") or []):
        if not e.get("canonical") or not e.get("surname"):
            errors.append(f"entities[{i}]: canonical and surname are required")
    f = data.get("features") or {}
    if (f.get("pulse") or {}).get("provider") not in ("yahoo", "twelvedata"):
        errors.append("features.pulse.provider must be 'yahoo' or 'twelvedata'")
    if (f.get("pulse") or {}).get("enabled") and not (f["pulse"].get("symbols")):
        errors.append("features.pulse.symbols must list at least one symbol when pulse is enabled")
    if (f.get("reaction") or {}).get("enabled") and not (f.get("pulse") or {}).get("enabled"):
        errors.append("features.reaction needs features.pulse enabled (it reads the prices pulse stores)")
    from newsdesk.features.racer import ADAPTERS

    for i, r in enumerate((f.get("racer") or {}).get("races") or []):
        if r.get("adapter") not in ADAPTERS:
            errors.append(f"features.racer.races[{i}]: adapter must be one of {sorted(ADAPTERS)}")
        if not r.get("event_type"):
            errors.append(f"features.racer.races[{i}]: event_type is required")
    for ccy, b in (data.get("beats") or {}).items():
        if not isinstance(b, dict):
            errors.append(f"beats.{ccy}: must be a mapping")
    if data["llm"]["provider"] not in ("anthropic", "rules"):
        errors.append("llm.provider must be 'anthropic' or 'rules'")
    return errors


def load(path: str | Path | None = None, env_file: str | Path | None = ".env", environ: dict | None = None) -> Config:
    # With no explicit environ (the CLI), .env is exported into the process environment
    # so every component (proxies, JSON-API auth, logging) sees the same values.
    if environ is None:
        if env_file:
            load_dotenv(env_file, os.environ)
        environ = dict(os.environ)
    elif env_file:
        load_dotenv(env_file, environ)
    path = Path(path or environ.get("NEWSDESK_CONFIG") or DEFAULT_CONFIG)
    if not path.exists():
        raise ConfigError(f"config file not found: {path}")
    raw = yaml.safe_load(path.read_text()) or {}
    if not isinstance(raw, dict):
        raise ConfigError(f"{path}: top level must be a mapping")
    data = _deep_merge(DEFAULTS, raw)
    errors = validate(data)
    if errors:
        raise ConfigError("invalid configuration:\n  - " + "\n  - ".join(errors))
    cfg = Config(data=data, env=environ, path=path)
    apply_runtime(cfg)
    return cfg


def apply_runtime(cfg: Config) -> None:
    """Push config-held dictionaries into the rule modules that use them."""
    from newsdesk.quality import events, figures

    surnames = [e["surname"] for e in cfg.get("entities", []) if e.get("surname")]
    figures.configure_officials(surnames)
    events.configure_entities(cfg.get("entities", []))
