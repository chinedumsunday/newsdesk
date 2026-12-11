"""Console / dry-run adapter: prints what would be published and keeps a JSONL
record (``data/dry_run_published.jsonl``) so re-runs stay idempotent."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from newsdesk.publishing.base import Publisher, PublishResult, payload_for
from newsdesk.storage import iso

log = logging.getLogger("newsdesk.publish.console")


class ConsolePublisher(Publisher):
    name = "console"
    supports_featured = True

    def __init__(self, cfg, path: str | None = None, echo: bool = True):
        super().__init__(cfg)
        self.path = Path(path or cfg.get("publishing.console_path", "data/dry_run_published.jsonl"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.echo = echo
        self.featured: dict[str, str] = {}

    def _records(self) -> list[dict]:
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text().splitlines() if line.strip()]

    def _write(self, rec: dict) -> None:
        with self.path.open("a") as f:
            f.write(json.dumps(rec) + "\n")

    def find_existing(self, item: dict) -> PublishResult | None:
        for r in self._records():
            if r.get("external_id") == item["id"]:
                return PublishResult.ok(r["ref"])
        return None

    def create_story(self, item: dict) -> PublishResult:
        p = payload_for(item, self.cfg)
        ref = f"story-{item['id'][:10]}"
        self._write({**p, "kind": "story", "ref": ref, "at": iso()})
        if self.echo:
            log.info(
                "PUBLISH story [%s] %s | %s | tags %s",
                p["category"] or "-",
                p["headline"],
                p["summary"][:120],
                ",".join(p["tags"]),
            )
        return PublishResult.ok(ref) if self.find_existing(item) else PublishResult.failed("not recorded")

    def add_update(self, story: dict, item: dict) -> PublishResult:
        done = self.find_existing(item)
        if done:  # already written (a retry): never write it twice
            return done
        p = payload_for(item, self.cfg)
        ref = f"{story['ref']}/update-{item['id'][:10]}"
        self._write({**p, "kind": "update", "story_ref": story["ref"], "ref": ref, "at": iso()})
        if self.echo:
            log.info("PUBLISH update → %s: %s", story["ref"], p["headline"])
        return PublishResult.ok(ref) if self.find_existing(item) else PublishResult.failed("not recorded")

    def set_featured(self, story: dict, slot: str) -> bool:
        self.featured[story["ref"]] = slot
        if self.echo:
            log.info("FEATURE %s → %s", slot, story.get("headline", "")[:80])
        return True

    def clear_featured(self, story: dict) -> bool:
        self.featured.pop(story["ref"], None)
        return True
