"""LLM summarise/classify stage: NORMALISED (grouped) → PROCESSED, or HELD.

- No relevance signal at all → HELD 'relevance_prefilter' before any spend (visible
  and releasable with `newsdesk approve`).
- Hourly LLM budget: items over budget wait for the next cycle; data prints and
  official sources are never made to wait.
- A failing model call is retried on later cycles up to ``llm.max_attempts``,
  then HELD 'llm_failed' — never retried forever.
"""

from __future__ import annotations

import logging

from newsdesk.approval.state import State
from newsdesk.processing.llm import LLMError, build_prompt, get_provider
from newsdesk.processing.signals import is_data_print, relevance_signals
from newsdesk.processing.tagging import tags_for
from newsdesk.quality import classify
from newsdesk.storage import Store, utcnow

log = logging.getLogger(__name__)


def _budget_ok(store: Store, cfg, urgent: bool) -> bool:
    if urgent:
        return True
    key = "llm_calls:" + utcnow().strftime("%Y%m%d%H")
    return int(store.kv_get(key, "0")) < int(cfg.get("llm.hourly_budget", 120))


def _count_call(store: Store) -> None:
    key = "llm_calls:" + utcnow().strftime("%Y%m%d%H")
    store.kv_set(key, str(int(store.kv_get(key, "0")) + 1))


def run(cfg, store: Store, provider=None, limit: int = 200, context_fn=None) -> dict:
    provider = provider or get_provider(cfg)
    max_attempts = int(cfg.get("llm.max_attempts", 3))
    stats = {"processed": 0, "held": 0, "deferred": 0, "failed": 0}
    items = [
        i
        for i in reversed(store.items(state=State.NORMALISED.value, limit=limit))
        if (i.get("meta") or {}).get("grouped")
    ]
    for it in items:
        meta = dict(it.get("meta") or {})
        signals = relevance_signals(it, cfg)
        overridden = set(meta.get("overrides") or [])
        if (
            not signals
            and cfg.get("relevance.require_signal", True)
            and not it.get("is_update")
            and "relevance_prefilter" not in overridden
        ):
            store.transition(
                it["id"],
                State.HELD,
                stage="summarise",
                gate="relevance_prefilter",
                reason="no keyword, entity, official source or data print — "
                "release with `newsdesk approve` if it matters",
            )
            stats["held"] += 1
            continue
        urgent = bool(meta.get("official")) or is_data_print(f"{it['title']} {it.get('summary', '')}")
        if not _budget_ok(store, cfg, urgent):
            stats["deferred"] += 1
            continue
        context = context_fn(it) if context_fn else ""
        prompt = build_prompt(cfg, it, context)
        try:
            _count_call(store)
            res = provider.rewrite(prompt, {**it, "_signal": bool(signals)})
        except (LLMError, Exception) as e:  # noqa: BLE001
            n = int(it.get("llm_attempts") or 0) + 1
            store.update_fields(it["id"], llm_attempts=n)
            if n >= max_attempts:
                store.transition(
                    it["id"], State.HELD, stage="summarise", gate="llm_failed", reason=f"model failed {n} times: {e}"
                )
                stats["held"] += 1
            else:
                store.note(it["id"], "summarise", "llm_retry", f"attempt {n}/{max_attempts} failed: {e}")
                stats["failed"] += 1
            continue
        text = f"{res['headline']} {res.get('summary', '')} {it['title']}"
        tags = tags_for(
            text, res.get("relevant_pairs", []), cfg.get("tags.valid") or [], cfg.get("tags.topic_map") or {}
        )
        klass, placement, why = classify.gate_verdict(
            res["headline"],
            res.get("summary", ""),
            market_impact=res["market_impact"],
            source_category=meta.get("source_category", ""),
            source_title=it["title"],
            url=it.get("url") or "",
        )
        meta.update(
            signals=signals,
            llm={k: res.get(k) for k in ("impact_level", "relevant_pairs", "category")},
            classify_reason=why,
            prompt_context=context or "",
        )
        store.transition(
            it["id"],
            State.PROCESSED,
            stage="summarise",
            reason=f"{klass} → {placement} ({why})",
            headline=res["headline"],
            body=res.get("summary", ""),
            market_impact=res["market_impact"],
            tags=tags,
            klass=klass,
            placement=placement,
            category=res.get("category") or "",
            meta=meta,
        )
        stats["processed"] += 1
    store.beat("summarise")
    return stats
