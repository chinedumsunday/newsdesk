"""Publisher adapter contract.

Every write must be VERIFIED by reading it back before it is reported as
PUBLISHED: some CMSs answer a redirect or 200 for a write that did not
happen. An adapter returns:

    PUBLISHED  the write is confirmed by a read-back          (ledger row written)
    HELD       the endpoint refused it for a content reason   (a person must look)
    FAILED     transient failure; ``outage=True`` if the endpoint itself is down
               (outages do not use up the item's retry budget)

Add an adapter by subclassing Publisher and adding it to ``ADAPTERS``.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class PublishResult:
    status: str
    ref: str = ""
    url: str = ""
    reason: str = ""
    outage: bool = False
    gate: str = ""

    @classmethod
    def ok(cls, ref: str, url: str = "") -> PublishResult:
        return cls("PUBLISHED", ref=ref, url=url)

    @classmethod
    def held(cls, reason: str, gate: str = "publish_refused") -> PublishResult:
        return cls("HELD", reason=reason, gate=gate)

    @classmethod
    def failed(cls, reason: str, outage: bool = False) -> PublishResult:
        return cls("FAILED", reason=reason, outage=outage)


def payload_for(item: dict, cfg) -> dict:
    from newsdesk.processing.topics import topic_for

    meta = item.get("meta") or {}
    image = meta.get("image") if cfg.get("publishing.rehost_og_images") else None
    return {
        "external_id": item["id"],
        "headline": item.get("headline") or item.get("title"),
        "summary": item.get("body") or "",
        "category": item.get("category") or "",
        "tags": item.get("tags") or [],
        "tier": item.get("tier"),
        "source_name": item.get("source"),
        "source_url": item.get("url") or "",
        "image_url": image or cfg.get("publishing.default_image_url") or "",
        "event_key": item.get("event_key") or "",
        "topic": topic_for(item, cfg),
        "published_at": item.get("published_at"),
    }


class Publisher:
    name = "base"
    supports_featured = False

    def __init__(self, cfg):
        self.cfg = cfg

    def find_existing(self, item: dict) -> PublishResult | None:
        """Idempotency: if this item was already published (e.g. a crash after the
        write but before the state change), return its PUBLISHED result."""
        return None

    def create_story(self, item: dict) -> PublishResult:
        raise NotImplementedError

    def add_update(self, story: dict, item: dict) -> PublishResult:
        raise NotImplementedError

    def set_featured(self, story: dict, slot: str) -> bool:
        return False

    def clear_featured(self, story: dict) -> bool:
        return False


def build_adapter(cfg, name: str) -> Publisher:
    from newsdesk.publishing.console import ConsolePublisher
    from newsdesk.publishing.multi import MultiPublisher
    from newsdesk.publishing.webhook import WebhookPublisher
    from newsdesk.publishing.wordpress import WordPressPublisher

    adapters = {
        "console": ConsolePublisher,
        "webhook": WebhookPublisher,
        "wordpress": WordPressPublisher,
        "multi": MultiPublisher,
    }
    return adapters[name](cfg)


def get_adapter(cfg) -> Publisher:
    """The configured publisher. Dry-run always publishes to the console only."""
    name = cfg.get("publishing.adapter", "console")
    if cfg.mode == "dry-run":
        name = "console"
    return build_adapter(cfg, name)
