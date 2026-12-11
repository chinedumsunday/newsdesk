"""Publish to several destinations at once (``publishing.adapter: multi``).

    publishing:
      adapter: multi
      targets: [wordpress, webhook, console]

Each target keeps its own rules (read-back after every write). The story's reference
is a JSON map ``{target: ref}`` so later updates and featuring reach every target.

Partial failure is safe to retry: before writing, each target is asked whether it
already has this item (``find_existing``; updates are idempotent per target), so a
retry never posts twice where the first attempt already landed. The item counts as
PUBLISHED only when every target confirmed it; a refusal from any target holds it
with the target named; an outage on any target retries.
"""

from __future__ import annotations

import json
import logging

from newsdesk.publishing.base import Publisher, PublishResult

log = logging.getLogger(__name__)


def _refs(story: dict) -> dict:
    try:
        refs = json.loads(story.get("ref") or "{}")
        return refs if isinstance(refs, dict) else {}
    except ValueError:
        return {}


class MultiPublisher(Publisher):
    name = "multi"

    def __init__(self, cfg, children: dict[str, Publisher] | None = None):
        super().__init__(cfg)
        if children is None:
            from newsdesk.publishing.base import build_adapter

            children = {t: build_adapter(cfg, t) for t in cfg.get("publishing.targets") or []}
        if not children:
            raise ValueError("publishing.targets is empty")
        self.children = children
        self.supports_featured = any(c.supports_featured for c in children.values())

    def _combine(self, results: dict[str, PublishResult], refs: dict) -> PublishResult:
        held = {n: r for n, r in results.items() if r.status == "HELD"}
        failed = {n: r for n, r in results.items() if r.status == "FAILED"}
        if held:
            n, r = next(iter(held.items()))
            return PublishResult.held(f"{n}: {r.reason}", gate=r.gate or "publish_refused")
        if failed:
            why = "; ".join(f"{n}: {r.reason}" for n, r in failed.items())
            return PublishResult.failed(why, outage=all(r.outage for r in failed.values()))
        url = next((r.url for r in results.values() if r.url), "")
        return PublishResult.ok(json.dumps(refs, sort_keys=True), url)

    def find_existing(self, item: dict) -> PublishResult | None:
        refs, url = {}, ""
        for n, c in self.children.items():
            r = c.find_existing(item)
            if r is None or r.status != "PUBLISHED":
                return None
            refs[n], url = r.ref, url or r.url
        return PublishResult.ok(json.dumps(refs, sort_keys=True), url)

    def create_story(self, item: dict) -> PublishResult:
        results, refs = {}, {}
        for n, c in self.children.items():
            r = c.find_existing(item) or c.create_story(item)
            results[n] = r
            if r.status == "PUBLISHED":
                refs[n] = r.ref
            log.info("multi: %s → %s %s", n, r.status, r.reason)
        return self._combine(results, refs)

    def add_update(self, story: dict, item: dict) -> PublishResult:
        refs = _refs(story)
        results, out = {}, {}
        for n, c in self.children.items():
            if n not in refs:
                log.warning(
                    "multi: story %s has no %s copy (target added later); update skipped there", story.get("id"), n
                )
                continue
            r = c.add_update(dict(story, ref=refs[n]), item)
            results[n] = r
            if r.status == "PUBLISHED":
                out[n] = r.ref
        if not results:
            return PublishResult.failed("no target holds this story")
        return self._combine(results, out)

    def set_featured(self, story: dict, slot: str) -> bool:
        refs = _refs(story)
        oks = [
            c.set_featured(dict(story, ref=refs[n]), slot)
            for n, c in self.children.items()
            if c.supports_featured and n in refs
        ]
        return bool(oks) and all(oks)

    def clear_featured(self, story: dict) -> bool:
        refs = _refs(story)
        oks = [
            c.clear_featured(dict(story, ref=refs[n]))
            for n, c in self.children.items()
            if c.supports_featured and n in refs
        ]
        return all(oks)
