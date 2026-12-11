"""Featured selection (pure; no I/O).

One super slot + ``max_regular`` regular slots, chosen from recent tier-1/2 stories.
Importance = tier, then region priority. The super changes only when something
strictly more important arrives or it has been up ``super_max_hours``. A regular
slot comes down after ``ttl_hours`` and that story does not come straight back.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from newsdesk.storage import parse_iso


def importance(story: dict, region_priority: list[str]) -> int:
    tier = story.get("tier") or 3
    reg = story.get("region") or ""
    rp = len(region_priority) - region_priority.index(reg) if reg in region_priority else 0
    return (4 - tier) * 100 + rp


def choose(stories: list[dict], current: dict[str, dict], now: datetime, cfg, blocked: set | None = None) -> dict:
    """``current`` maps story_id → {"slot", "since"}. Returns
    {"super": id | None, "regular": [ids], "expired": [ids]}."""
    rp = list(cfg.get("featured.region_priority") or [])
    window = timedelta(hours=float(cfg.get("featured.window_hours", 6)))
    ttl = timedelta(hours=float(cfg.get("featured.ttl_hours", 3)))
    super_max = timedelta(hours=float(cfg.get("featured.super_max_hours", 12)))
    max_regular = int(cfg.get("featured.max_regular", 6))
    by_id = {s["id"]: s for s in stories}

    expired = [
        sid for sid, c in current.items() if c["slot"] == "regular" and now - (parse_iso(c["since"]) or now) >= ttl
    ]
    pool = [
        s
        for s in stories
        if (s.get("tier") or 3) <= 2
        and now - (parse_iso(s["published_at"]) or now) <= window
        and s["id"] not in expired
        and s["id"] not in (blocked or set())
    ]
    pool.sort(key=lambda s: (importance(s, rp), s["published_at"]), reverse=True)

    cur_super = next((sid for sid, c in current.items() if c["slot"] == "super"), None)
    new_super = cur_super
    best = pool[0] if pool else None
    if best:
        if cur_super is None or cur_super not in by_id:
            new_super = best["id"]
        else:
            age = now - (parse_iso(current[cur_super]["since"]) or now)
            cur_imp = importance(by_id[cur_super], rp)
            if best["id"] != cur_super and (importance(best, rp) > cur_imp or age >= super_max):
                new_super = best["id"]

    keep = [
        sid
        for sid, c in current.items()
        if c["slot"] == "regular" and sid not in expired and sid != new_super and sid in by_id
    ]
    if cur_super and new_super != cur_super and cur_super in by_id:
        keep.append(cur_super)  # a replaced super is demoted, not dropped
    for s in pool:
        if len(keep) >= max_regular:
            weakest = min(keep, key=lambda k: importance(by_id[k], rp))
            if importance(s, rp) > importance(by_id[weakest], rp) and s["id"] not in keep and s["id"] != new_super:
                keep.remove(weakest)
                keep.append(s["id"])
            continue
        if s["id"] not in keep and s["id"] != new_super:
            keep.append(s["id"])
    return {"super": new_super, "regular": keep[:max_regular], "expired": expired}
