"""Topics: a stable slug per story so a site can group coverage ("us-cpi",
"fed-rate-decision", "usd-trade-policy").

An event story takes its topic from the event key (type + region); anything else
from its beat plus the first configured topic keyword it names. Publishers send
the topic with the story; a site that has no use for it ignores it.
"""

from __future__ import annotations

import re

from newsdesk.processing.signals import find_terms


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")


def topic_for(item: dict, cfg) -> str:
    ekey = item.get("event_key") or ""
    if ekey:
        parts = ekey.split(":")
        etype, region = parts[0], (parts[1] if len(parts) > 1 else "")
        return slug(f"{region}-{etype}" if region else etype)
    from newsdesk.features.beats import beat_for

    text = f"{item.get('headline') or item.get('title') or ''} {item.get('body') or ''}"
    beat = beat_for(text, cfg)
    words = find_terms(text, list((cfg.get("topics") or {}).get("keywords") or []))
    if beat and words:
        return slug(f"{beat}-{words[0]}")
    return slug(beat) if beat else ""
