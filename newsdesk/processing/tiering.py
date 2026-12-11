"""Tiering: 1 = top-tier release/decision or landmark event, 2 = other news, 3 = the rest
(lane content, updates of lower-tier events)."""

from __future__ import annotations


def tier_of(item: dict, cfg) -> int:
    t = cfg.get("tiers") or {}
    ek = item.get("event_key") or ""
    etype = ek.split(":")[0] if ek else ""
    region = ek.split(":")[1].split("-")[0] if ek.count(":") >= 2 else ""
    signals = (item.get("meta") or {}).get("signals") or []
    if etype in (t.get("tier1_event_types") or []) and region in (t.get("tier1_regions") or []):
        return 1
    if any(s.startswith("landmark") for s in signals):
        return 1
    if item.get("placement") == "story" and (
        item.get("klass") in (t.get("tier2_classes") or []) or item.get("market_impact")
    ):
        return 2
    return 3
