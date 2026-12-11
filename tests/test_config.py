from __future__ import annotations

import copy

import pytest
import yaml

from newsdesk import config as config_mod

from .conftest import ROOT


def _write(tmp_path, data):
    p = tmp_path / "config.yaml"
    p.write_text(yaml.safe_dump(data))
    return p


def _base():
    return yaml.safe_load((ROOT / "config.yaml").read_text())


def test_shipped_config_is_valid(cfg):
    assert cfg.mode == "dry-run"
    assert 1 not in cfg.get("approval.auto_approve_tiers")


def test_env_overrides_mode_and_database(tmp_path):
    cfg = config_mod.load(
        _write(tmp_path, _base()), env_file=None, environ={"NEWSDESK_MODE": "live", "DATABASE_URL": "sqlite:///x.db"}
    )
    assert cfg.mode == "live" and cfg.database_url == "sqlite:///x.db"


def test_tier1_auto_approve_rejected(tmp_path):
    d = _base()
    d["approval"]["auto_approve_tiers"] = [1, 2]
    with pytest.raises(config_mod.ConfigError, match="tier 1"):
        config_mod.load(_write(tmp_path, d), env_file=None, environ={})


def test_secret_in_config_rejected(tmp_path):
    d = _base()
    d["sources"].append({"name": "X", "type": "json_api", "url": "https://a", "fields": {}, "api_key": "nope"})
    with pytest.raises(config_mod.ConfigError, match="api_key"):
        config_mod.load(_write(tmp_path, d), env_file=None, environ={})


@pytest.mark.parametrize(
    "mutate,msg",
    [
        (
            lambda d: d["sources"].append(
                {"name": "Federal Reserve press releases", "type": "rss", "url": "https://a"}
            ),
            "duplicate",
        ),
        (lambda d: d["sources"].append({"name": "Bad", "type": "ftp", "url": "x"}), "type"),
        (lambda d: d["sources"].append({"name": "J", "type": "json_api", "url": "https://a"}), "fields"),
        (lambda d: d["publishing"].update(adapter="carrier-pigeon"), "publishing.adapter"),
        (lambda d: d["tags"].update(valid=[]), "tags.valid"),
        (lambda d: d["calendar"].update(source="Missing"), "calendar.source"),
        (lambda d: d["entities"].append({"canonical": "No Surname"}), "entities"),
    ],
)
def test_invalid_config_rejected(tmp_path, mutate, msg):
    d = copy.deepcopy(_base())
    mutate(d)
    with pytest.raises(config_mod.ConfigError, match=msg):
        config_mod.load(_write(tmp_path, d), env_file=None, environ={})


def test_dotenv_parsing(tmp_path):
    p = tmp_path / ".env"
    p.write_text("# c\nA=1\nexport B='two words'\nC=3 # trailing\nbad line\n")
    env = {"A": "keep"}
    config_mod.load_dotenv(p, env)
    assert env == {"A": "keep", "B": "two words", "C": "3"}


def test_redacted_summary_never_contains_values(tmp_path):
    fake = "not-a-real-key-" + "0" * 24
    cfg = config_mod.load(_write(tmp_path, _base()), env_file=None, environ={"ANTHROPIC_API_KEY": fake})
    s = str(cfg.redacted_summary())
    assert fake not in s and "'ANTHROPIC_API_KEY': 'set'" in s


def test_env_example_documents_every_secret():
    text = (ROOT / ".env.example").read_text()
    for name in config_mod.SECRET_ENV_NAMES:
        assert f"\n{name}=" in text, name
    for line in text.splitlines():
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            assert v in ("", "dry-run", "INFO", "text"), f"{k} has a value in .env.example"
