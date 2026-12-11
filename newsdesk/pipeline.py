"""The pipeline, in the order every item passes through it:

    ingest (+ release racer, market pulse) → normalise → event grouping / dedup → LLM summarise / classify
    → entity + date correction → validators (tags, category, calendar, boilerplate,
      value) → tiering → approval (or auto-approve where config allows)
    → publish lock → publish → post-publish log (ledger)

A failed gate HOLDS the item with a reason (dashboard, Telegram, ``inspect``);
nothing is dropped silently.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

from newsdesk.approval import review, telegram
from newsdesk.features import macro_chain, pulse, racer, reaction
from newsdesk.features.featured import manager as featured
from newsdesk.monitoring import health, heartbeat
from newsdesk.monitoring.notify import Notifier
from newsdesk.processing import normalise, summarise
from newsdesk.processing.llm import Provider, get_provider
from newsdesk.publishing import publisher
from newsdesk.publishing.base import Publisher, get_adapter
from newsdesk.quality import dedup
from newsdesk.sources import runner
from newsdesk.storage import Store, iso, parse_iso, utcnow

log = logging.getLogger("newsdesk.pipeline")


@dataclass
class Pipeline:
    cfg: object
    store: Store
    provider: Provider | None = None
    adapter: Publisher | None = None
    notifier: Notifier | None = None
    stats: dict = field(default_factory=dict)

    def __post_init__(self):
        self.provider = self.provider or get_provider(self.cfg)
        self.adapter = self.adapter or get_adapter(self.cfg)
        self.notifier = self.notifier or Notifier(self.cfg)

    def _stage(self, name: str, fn, *args, **kw):
        try:
            out = fn(*args, **kw)
            self.stats[name] = out
            return out
        except Exception as e:  # noqa: BLE001 - one broken stage must not stop the others
            log.exception("stage %s failed", name)
            self.store.beat(name, ok=False, error=f"{type(e).__name__}: {e}")
            self.stats[name] = {"error": str(e)}
            return None

    def _context(self, item: dict) -> str:
        """Background brief for the model (macro chain), when enabled."""
        if not self.cfg.get("features.macro_chain.enabled", True):
            return ""
        try:
            return macro_chain.context_for(self.cfg, self.store, item)
        except Exception:  # noqa: BLE001 - context is optional; the rewrite still runs without it
            log.exception("macro chain context failed")
            return ""

    def cycle(self, force_poll: bool = False, monitor: bool = True) -> dict:
        self.stats = {}
        cfg, st = self.cfg, self.store
        self._stage("telegram", telegram.poll, st, cfg, self.notifier)
        self._stage("ingest", runner.ingest, cfg, st, force=force_poll)
        self._stage("racer", racer.run, cfg, st)
        self._stage("pulse", pulse.run, cfg, st, self.notifier)
        self._stage("normalise", normalise.run, cfg, st)
        self._stage("dedup", dedup.run, cfg, st)
        self._stage("summarise", summarise.run, cfg, st, self.provider, context_fn=self._context)
        self._stage("review", review.run, cfg, st, self.notifier)
        self._stage("publish", publisher.run, cfg, st, self.adapter)
        self._stage("featured", featured.reconcile, cfg, st, self.adapter)
        self._stage("reaction", reaction.run, cfg, st)
        if monitor:
            self._stage("health", health.check, cfg, st, self.notifier)
            self._maybe_heartbeat()
        return self.stats

    def drain(self, max_cycles: int = 10) -> dict:
        """Run cycles until nothing moves (used by dry-run and tests)."""
        last = None
        for i in range(max_cycles):
            self.cycle(force_poll=(i == 0), monitor=False)
            snap = self.store.counts()
            if snap == last:
                break
            last = snap
        return self.store.counts()

    def _maybe_heartbeat(self) -> None:
        every = int(self.cfg.get("monitoring.heartbeat_minutes", 120))
        last = parse_iso(self.store.kv_get("heartbeat:last"))
        if last and (utcnow() - last).total_seconds() < every * 60:
            return
        self.store.kv_set("heartbeat:last", iso())
        self.notifier.send(heartbeat.format_summary(heartbeat.summary(self.store)))

    def forever(self) -> None:
        poll = int(self.cfg.get("app.poll_seconds", 60))
        log.info(
            "newsdesk running (%s mode, publisher %s, llm %s)", self.cfg.mode, self.adapter.name, self.provider.name
        )
        while True:
            started = time.monotonic()
            self.cycle()
            log.info("cycle: %s", {k: v for k, v in self.stats.items() if v})
            time.sleep(max(1.0, poll - (time.monotonic() - started)))
