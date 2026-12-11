"""The approval / hold state machine.

    NEW ──▶ NORMALISED ──▶ PROCESSED ──▶ PENDING_APPROVAL ──▶ APPROVED ──▶ PUBLISHING ──▶ PUBLISHED
     │          │   │           │               │                ▲   │           │
     │          │   └▶ DUPLICATE│               └──▶ REJECTED    │   │           ├─▶ FAILED ──▶ APPROVED (retry)
     └──────────┴───────────────┴──▶ HELD ──▶ APPROVED (a person releases it)   │           └─▶ HELD (attempts used up)
                                     HELD ──▶ REJECTED                           └─▶ HELD (the publisher refused: no tag, update cap…)

Rules this enforces:
- an item can only reach PUBLISHING from APPROVED, and that move is a compare-and-set
  (``Store.transition(..., expect=APPROVED)``), so it can never be released twice;
- PUBLISHED, REJECTED and DUPLICATE are terminal;
- every failure lands in HELD with a reason — there is no transition to "dropped".
"""

from __future__ import annotations

from enum import Enum


class State(str, Enum):
    NEW = "NEW"
    NORMALISED = "NORMALISED"
    DUPLICATE = "DUPLICATE"
    PROCESSED = "PROCESSED"
    HELD = "HELD"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    PUBLISHING = "PUBLISHING"
    PUBLISHED = "PUBLISHED"
    FAILED = "FAILED"


TERMINAL = {State.PUBLISHED, State.REJECTED, State.DUPLICATE}

TRANSITIONS: dict[State, set[State]] = {
    State.NEW: {State.NORMALISED, State.HELD},
    State.NORMALISED: {State.DUPLICATE, State.PROCESSED, State.HELD},
    State.PROCESSED: {State.HELD, State.PENDING_APPROVAL, State.APPROVED},
    State.PENDING_APPROVAL: {State.APPROVED, State.REJECTED, State.HELD},
    # HELD → NORMALISED: a person releases an item held before the model ran; it is
    # processed and reviewed like any other (the overridden gate is skipped).
    State.HELD: {State.APPROVED, State.REJECTED, State.NORMALISED},
    State.APPROVED: {State.PUBLISHING, State.HELD},
    State.PUBLISHING: {State.PUBLISHED, State.FAILED, State.HELD},
    State.FAILED: {State.APPROVED, State.HELD},
    State.PUBLISHED: set(),
    State.REJECTED: set(),
    State.DUPLICATE: set(),
}


def check_transition(src: State, dst: State) -> bool:
    return dst in TRANSITIONS.get(src, set())
