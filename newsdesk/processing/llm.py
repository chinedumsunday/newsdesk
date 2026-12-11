"""LLM providers. Claude (Anthropic SDK) by default; ``rules`` is an offline,
deterministic provider used for dry runs without an API key and in tests.

Add a provider by subclassing :class:`Provider` and registering it in PROVIDERS.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from newsdesk.quality.figures import title_case

log = logging.getLogger(__name__)
PROMPTS = Path(__file__).resolve().parent.parent / "prompts"


class LLMError(RuntimeError):
    pass


class Provider:
    name = "base"

    def rewrite(self, prompt: str, item: dict) -> dict:
        raise NotImplementedError

    def complete(self, prompt: str, max_tokens: int | None = None) -> str:
        """Free-text completion (weekly recap). Providers without one raise LLMError."""
        raise LLMError(f"provider {self.name!r} has no free-text completion")


def parse_json_reply(raw: str) -> dict:
    raw = (raw or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.S)
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        raise LLMError("reply contained no JSON object")
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError as e:
        raise LLMError(f"reply was not valid JSON: {e.msg}") from None
    if not isinstance(data, dict) or not data.get("headline"):
        raise LLMError("reply JSON has no headline")
    data["summary"] = str(data.get("summary") or "")
    data["market_impact"] = bool(data.get("market_impact"))
    data["relevant_pairs"] = [str(p) for p in (data.get("relevant_pairs") or []) if p]
    return data


class AnthropicProvider(Provider):
    name = "anthropic"

    def __init__(self, cfg):
        try:
            import anthropic
        except ImportError as e:  # pragma: no cover
            raise LLMError("the anthropic package is not installed") from e
        self._anthropic = anthropic
        self.model = cfg.get("llm.model")
        self.effort = cfg.get("llm.effort", "low")
        self.max_tokens = int(cfg.get("llm.max_tokens", 1024))
        key = cfg.secret("ANTHROPIC_API_KEY")
        self.client = anthropic.Anthropic(
            api_key=key or None, timeout=float(cfg.get("llm.timeout_seconds", 30)), max_retries=2
        )

    def complete(self, prompt: str, max_tokens: int | None = None) -> str:
        a = self._anthropic
        limit = max_tokens or self.max_tokens
        try:
            msg = self.client.messages.create(
                model=self.model,
                max_tokens=limit,
                output_config={"effort": self.effort},
                messages=[{"role": "user", "content": prompt}],
            )
        except a.RateLimitError as e:
            raise LLMError("rate limited after retries") from e
        except a.APIStatusError as e:
            raise LLMError(f"API error {e.status_code}") from e
        except a.APIConnectionError as e:
            raise LLMError("connection error") from e
        if msg.stop_reason == "refusal":
            raise LLMError("model declined the request")
        if msg.stop_reason == "max_tokens":
            # Thinking counts toward max_tokens; a cut-off reply is not usable.
            raise LLMError(f"reply cut off at max_tokens={limit}; raise llm.max_tokens in config.yaml")
        return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")

    def rewrite(self, prompt: str, item: dict) -> dict:
        return parse_json_reply(self.complete(prompt))


class RulesProvider(Provider):
    """No model: the source title becomes the headline, the first sentences the
    summary. Every downstream gate still runs, so a dry run exercises the real path."""

    name = "rules"

    def __init__(self, cfg):
        self.cfg = cfg

    def rewrite(self, prompt: str, item: dict) -> dict:
        title = item.get("title") or ""
        if not title:
            raise LLMError("empty title")
        text = item.get("summary") or ""
        sentences = re.split(r"(?<=[.!?])\s+", text)
        summary = " ".join(sentences[:2]).strip() or title
        return {
            "headline": title_case(title),
            "summary": summary,
            "market_impact": bool(item.get("_signal")),
            "impact_level": "medium",
            "relevant_pairs": [],
            "category": "",
        }


PROVIDERS = {"anthropic": AnthropicProvider, "rules": RulesProvider}


def get_provider(cfg) -> Provider:
    name = cfg.get("llm.provider", "anthropic")
    if name == "anthropic" and not cfg.secret("ANTHROPIC_API_KEY") and cfg.mode == "dry-run":
        log.info("no ANTHROPIC_API_KEY: dry run uses the offline 'rules' provider")
        name = "rules"
    return PROVIDERS[name](cfg)


def build_prompt(cfg, item: dict, context: str = "") -> str:
    from newsdesk.processing.timeparse import parse_time
    from newsdesk.storage import utcnow

    tmpl = (PROMPTS / "rewrite.txt").read_text()
    pub = parse_time(item.get("published_at")) or utcnow()
    cats = list((cfg.get("categories") or {}).keys()) or ["Breaking", "Fundamental Analysis"]
    return tmpl.format(
        today=utcnow().strftime("%A %d %B %Y"),
        published=pub.strftime("%d %B %Y %H:%M UTC"),
        year=pub.year,
        last_year=pub.year - 1,
        source_name=item.get("source", ""),
        source_category=(item.get("meta") or {}).get("source_category", ""),
        title=item.get("title", ""),
        summary=(item.get("summary") or "")[:1500],
        context=(f"CONTEXT (background, do not quote):\n{context}\n\n" if context else ""),
        categories=", ".join(f'"{c}"' for c in cats),
    )
