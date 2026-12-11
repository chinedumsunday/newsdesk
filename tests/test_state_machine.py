from __future__ import annotations

import threading

import pytest

from newsdesk.approval import actions
from newsdesk.approval.state import TERMINAL, TRANSITIONS, State, check_transition
from newsdesk.storage import InvalidTransition

from .conftest import insert


def test_every_state_has_an_entry():
    assert set(TRANSITIONS) == set(State)


def test_terminal_states_have_no_exit():
    for s in TERMINAL:
        assert TRANSITIONS[s] == set()


def test_every_non_terminal_state_can_reach_held_or_is_held():
    for s in State:
        if s in TERMINAL or s == State.HELD:
            continue
        reach, todo = set(), [s]
        while todo:
            for n in TRANSITIONS[todo.pop()]:
                if n not in reach:
                    reach.add(n)
                    todo.append(n)
        assert State.HELD in reach, s


def test_review_cannot_be_skipped():
    # Nothing reaches PUBLISHING except from APPROVED, and APPROVED only via review/approval.
    assert [s for s in State if State.PUBLISHING in TRANSITIONS[s]] == [State.APPROVED]
    sources = {s for s in State if State.APPROVED in TRANSITIONS[s]}
    assert sources == {State.PROCESSED, State.PENDING_APPROVAL, State.HELD, State.FAILED}


def test_invalid_transition_raises(store):
    it = insert(store, "NEW", title="x")
    with pytest.raises(InvalidTransition):
        store.transition(it["id"], State.PUBLISHED, stage="test")
    assert not check_transition(State.NEW, State.PUBLISHED)


def test_ledger_and_story_only_on_published(store):
    it = insert(store, "APPROVED", title="x", headline="X")
    with pytest.raises(InvalidTransition):
        store.transition(
            it["id"], State.HELD, stage="t", ledger={"story_id": "s", "kind": "story", "ref": "r", "adapter": "a"}
        )
    assert store.ledger() == []


def test_compare_and_set_prevents_double_release(store):
    it = insert(store, "APPROVED", title="x", headline="X")
    results = []
    barrier = threading.Barrier(4)

    def worker():
        barrier.wait()
        results.append(store.transition(it["id"], State.PUBLISHING, stage="t", expect=State.APPROVED))

    ts = [threading.Thread(target=worker) for _ in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert results.count(True) == 1


def test_cannot_approve_twice(store):
    it = insert(store, "PENDING_APPROVAL", title="x", headline="Fed Holds Rates", tags=["USD"])
    actions.approve(store, it["id"], "a")
    with pytest.raises(actions.ActionError):
        actions.approve(store, it["id"], "b")


def test_cannot_approve_published_or_rejected(store):
    for st in ("PUBLISHED", "REJECTED", "DUPLICATE"):
        it = insert(store, st, title="x", headline="X", tags=["USD"])
        with pytest.raises(actions.ActionError):
            actions.approve(store, it["id"], "a")


def test_approve_without_tags_refused(store):
    it = insert(store, "HELD", title="x", headline="Fed Holds Rates", tags=[])
    with pytest.raises(actions.ActionError):
        actions.approve(store, it["id"], "a")


def test_prefilter_hold_released_for_processing(cfg, store):
    it = insert(store, "HELD", title="Local news", headline="", tags=[])
    store.conn.execute("UPDATE items SET gate = 'relevance_prefilter', headline = NULL WHERE id = ?", (it["id"],))
    got = actions.approve(store, it["id"], "a")
    assert got["state"] == "NORMALISED" and "relevance_prefilter" in got["meta"]["overrides"]


def test_every_decision_is_recorded(store):
    it = insert(store, "PENDING_APPROVAL", title="x", headline="Fed Holds Rates", tags=["USD"])
    actions.reject(store, it["id"], "a", "not ours")
    trail = store.decisions(it["id"])
    assert trail[-1]["to_state"] == "REJECTED" and "not ours" in trail[-1]["reason"]
