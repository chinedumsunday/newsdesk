"""Review stage: PROCESSED → HELD | PENDING_APPROVAL | APPROVED.

entity + date correction → validators (tags, category, calendar, integrity, value)
→ tiering → approval (auto only for the tiers config allows; never tier 1)
"""

from __future__ import annotations

import logging

from newsdesk.approval.state import State
from newsdesk.approval.telegram import format_item
from newsdesk.features.focus import Focus
from newsdesk.monitoring.notify import Notifier
from newsdesk.processing.tiering import tier_of
from newsdesk.quality import corrections, validators
from newsdesk.storage import Store

log = logging.getLogger(__name__)


def evaluate(item: dict, cfg, store: Store | None = None, focus: Focus | None = None):
    """Pure-ish evaluation used by the pipeline and the tests: returns
    (failures, ctx). ``item`` must already be corrected."""
    ctx: dict = {}
    failures = []
    failures += validators.check_tags(item, cfg, ctx)
    failures += validators.check_category(item, cfg, ctx)
    failures += validators.check_calendar(item, cfg, ctx, store=store)
    failures += validators.check_integrity(item, cfg, ctx)
    failures += validators.check_value(item, cfg, ctx, faded=focus)
    return failures, ctx


def _important(item: dict) -> bool:
    return (
        (item.get("tier") or 3) <= 2
        or bool(item.get("market_impact"))
        or bool((item.get("meta") or {}).get("official"))
    )


def run(cfg, store: Store, notifier: Notifier, limit: int = 200) -> dict:
    stats = {"held": 0, "pending": 0, "approved": 0}
    focus = Focus(store, cfg)
    auto = set(cfg.get("approval.auto_approve_tiers") or [])
    policy = cfg.get("approval.notify_holds", "important")
    for it in reversed(store.items(state=State.PROCESSED.value, limit=limit)):
        fields, notes = corrections.correct(it, cfg)
        store.update_fields(it["id"], **fields)
        for rule, text in notes:
            store.note(it["id"], "correct", rule, text)
        it = store.get_item(it["id"])
        failures, ctx = evaluate(it, cfg, store, focus)
        tier = tier_of(it, cfg)
        updates = {"tier": tier}
        if ctx.get("category"):
            updates["category"] = ctx["category"]
        if ctx.get("calendar_event") and not failures:
            store.note(it["id"], "validate", "calendar", f"verified against calendar event {ctx['calendar_event']}")
        if failures:
            gate, reason = failures[0]
            store.transition(
                it["id"],
                State.HELD,
                stage="validate",
                gate=gate,
                reason=reason,
                detail=[{"gate": g, "reason": r} for g, r in failures],
                **updates,
            )
            stats["held"] += 1
            if gate == "faded_theme":
                term = focus.matches(it.get("headline") or "") or focus.matches(it.get("title") or "")
                if term and focus.record_hold(term) == int(cfg.get("focus.alarm_per_hour", 6)):
                    notifier.send(
                        f"Faded theme {term!r} has held {cfg.get('focus.alarm_per_hour', 6)} "
                        "stories this hour — is the market trading it again? /unfade " + term
                    )
            it = store.get_item(it["id"])
            if policy == "all" or (policy == "important" and _important(it)):
                why = "HELD — " + "; ".join(f"{g}: {r}" for g, r in failures)
                notifier.send(format_item(it, why), item_id=it["id"], actions=True)
            continue
        if tier in auto:
            store.transition(
                it["id"],
                State.APPROVED,
                stage="approval",
                gate="auto",
                reason=f"auto-approved (tier {tier} is in approval.auto_approve_tiers)",
                **updates,
            )
            stats["approved"] += 1
        else:
            store.transition(
                it["id"], State.PENDING_APPROVAL, stage="approval", reason=f"tier {tier}: needs a person", **updates
            )
            notifier.send(format_item(store.get_item(it["id"]), "Awaiting approval"), item_id=it["id"], actions=True)
            stats["pending"] += 1
    store.beat("review")
    return stats
