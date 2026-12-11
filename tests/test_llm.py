from __future__ import annotations

from types import SimpleNamespace

import pytest

from newsdesk.cli import preflight
from newsdesk.processing import llm


class _Messages:
    def __init__(self, reply, stop="end_turn"):
        self.reply, self.stop, self.kwargs = reply, stop, None

    def create(self, **kw):
        self.kwargs = kw
        return SimpleNamespace(
            stop_reason=self.stop,
            content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=self.reply)],
        )


def _provider(cfg, reply, stop="end_turn"):
    p = llm.AnthropicProvider(cfg)
    p.client = SimpleNamespace(messages=_Messages(reply, stop))
    return p


def test_request_shape_and_parse(cfg):
    p = _provider(
        cfg,
        '```json\n{"headline": "Fed Holds Rates", "summary": "S", "market_impact": true,'
        ' "relevant_pairs": ["EUR/USD"]}\n```',
    )
    out = p.rewrite("prompt", {})
    kw = p.client.messages.kwargs
    assert kw["model"] == cfg.get("llm.model") and kw["output_config"] == {"effort": cfg.get("llm.effort")}
    assert "thinking" not in kw and "temperature" not in kw
    assert out["headline"] == "Fed Holds Rates" and out["market_impact"] is True


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_unusable_stop_reasons_raise(cfg, stop):
    with pytest.raises(llm.LLMError):
        _provider(cfg, "{}", stop).rewrite("p", {})


def test_bad_json_raises():
    with pytest.raises(llm.LLMError):
        llm.parse_json_reply("not json at all")


def test_dry_run_without_key_uses_rules(cfg):
    assert isinstance(llm.get_provider(cfg), llm.RulesProvider)


def test_live_without_key_refuses_to_start(cfg):
    cfg.env = {"NEWSDESK_MODE": "live"}
    assert any("ANTHROPIC_API_KEY" in p for p in preflight(cfg))


def test_prompt_carries_the_publish_date(cfg):
    from newsdesk.storage import iso, utcnow

    now = utcnow()
    prompt = llm.build_prompt(
        cfg, {"title": "Fed holds", "summary": "", "published_at": iso(now), "source": "Wire", "meta": {}}
    )
    assert str(now.year) in prompt and "Fed holds" in prompt
