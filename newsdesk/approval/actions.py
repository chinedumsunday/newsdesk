"""Human decisions: approve or reject a HELD / PENDING_APPROVAL item.

Releasing a held item is how a person overrides a gate; the decision trail
records who did it.
"""

from __future__ import annotations

from newsdesk.approval.state import State
from newsdesk.storage import Store


class ActionError(RuntimeError):
    pass


# Gates applied before the model writes a headline; approving such an item re-processes it.
REPROCESS_GATES = {"relevance_prefilter", "llm_failed", "age"}


def approve(store: Store, item_id: str, actor: str) -> dict:
    it = store.find_item(item_id)
    if not it:
        raise ActionError(f"no item {item_id!r}")
    if it["state"] not in (State.HELD.value, State.PENDING_APPROVAL.value):
        raise ActionError(f"item is {it['state']}; only HELD or PENDING_APPROVAL items can be approved")
    if not it.get("headline"):
        if it["state"] == State.HELD.value and it.get("gate") in REPROCESS_GATES:
            # Held before the model ran: send it through processing and review, which
            # skip the gate the person overrode. It is not published unreviewed.
            meta = dict(it.get("meta") or {})
            meta["overrides"] = sorted(set(meta.get("overrides") or []) | {it["gate"]})
            store.transition(
                it["id"],
                State.NORMALISED,
                stage="approval",
                gate="human",
                reason=f"released by {actor} for processing (overriding {it['gate']})",
                meta=meta,
                llm_attempts=0,
            )
            return store.get_item(it["id"])
        raise ActionError("item has no headline yet; it cannot be published as is")
    if not it.get("tags"):
        raise ActionError("item has no tags; add a tag before approving (no default tags)")
    reason = f"approved by {actor}" + (
        f" (overriding {it['gate']}: {it['reason']})" if it["state"] == State.HELD.value else ""
    )
    fields = {}
    if it["state"] == State.HELD.value and it.get("gate"):
        # Remember which gate a person overrode, so a later stage (e.g. the publisher's
        # attach check) does not hold the item again for the same reason.
        meta = dict(it.get("meta") or {})
        meta["overrides"] = sorted(set(meta.get("overrides") or []) | {it["gate"]})
        fields["meta"] = meta
    store.transition(it["id"], State.APPROVED, stage="approval", reason=reason, gate="human", **fields)
    return store.get_item(it["id"])


def reject(store: Store, item_id: str, actor: str, why: str = "") -> dict:
    it = store.find_item(item_id)
    if not it:
        raise ActionError(f"no item {item_id!r}")
    if it["state"] not in (State.HELD.value, State.PENDING_APPROVAL.value):
        raise ActionError(f"item is {it['state']}; only HELD or PENDING_APPROVAL items can be rejected")
    store.transition(
        it["id"],
        State.REJECTED,
        stage="approval",
        gate="human",
        reason=f"rejected by {actor}" + (f": {why}" if why else ""),
    )
    return store.get_item(it["id"])
