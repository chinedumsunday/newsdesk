"""Telegram approval bot (long polling; no webhook to leave behind).

Commands (from an allowed chat only): /status, /held, /pending, /approve <id>,
/reject <id>, /fade <term>, /unfade <term>, /focus. Buttons on approval and hold
messages call approve/reject. Every update — commands AND button taps — is checked
against TELEGRAM_CHAT_IDS before anything happens.
"""

from __future__ import annotations

import logging

from newsdesk import net
from newsdesk.approval import actions
from newsdesk.features.focus import Focus
from newsdesk.monitoring.notify import Notifier
from newsdesk.storage import Store

log = logging.getLogger(__name__)


def format_item(it: dict, why: str = "") -> str:
    lines = [it.get("headline") or it.get("title") or "(no headline)"]
    if it.get("body"):
        lines.append(it["body"][:600])
    lines.append(
        f"Source: {it.get('source')}  ·  tier {it.get('tier') or '-'}  ·  tags {','.join(it.get('tags') or []) or '-'}"
    )
    if it.get("url"):
        lines.append(it["url"])
    if why:
        lines.append(why)
    lines.append(f"id {it['id'][:12]}")
    return "\n".join(lines)


def handle_update(upd: dict, store: Store, cfg, notifier: Notifier) -> str | None:
    """Process one Telegram update. Returns the reply text (for tests), or None."""
    cq = upd.get("callback_query")
    msg = upd.get("message") or (cq or {}).get("message") or {}
    chat = (msg.get("chat") or {}).get("id")
    if chat not in notifier.chat_ids:
        log.warning("ignored telegram update from a chat that is not allowed")
        return None
    who = ((cq or msg).get("from") or {}).get("username") or "telegram"
    if cq:
        action, _, item_id = (cq.get("data") or "").partition(":")
        try:
            if action == "approve":
                it = actions.approve(store, item_id, f"telegram:{who}")
                reply = f"Approved: {it.get('headline', '')[:80]}"
            elif action == "reject":
                it = actions.reject(store, item_id, f"telegram:{who}")
                reply = f"Rejected: {(it.get('headline') or it.get('title', ''))[:80]}"
            else:
                reply = "Unknown action"
        except actions.ActionError as e:
            reply = f"Not done: {e}"
        if notifier.enabled:
            try:
                notifier.call("answerCallbackQuery", {"callback_query_id": cq.get("id"), "text": reply[:190]})
            except net.FetchError:
                pass
        return reply

    text = (msg.get("text") or "").strip()
    cmd, _, arg = text.partition(" ")
    cmd = cmd.split("@")[0].lower()
    focus = Focus(store, cfg)
    if cmd == "/status":
        c = store.counts()
        reply = "\n".join(f"{k}: {v}" for k, v in sorted(c.items())) or "no items"
    elif cmd in ("/held", "/pending"):
        state = "HELD" if cmd == "/held" else "PENDING_APPROVAL"
        rows = store.items(state=state, limit=10)
        reply = (
            "\n".join(
                f"{r['id'][:12]}  [{r.get('gate') or '-'}] {(r.get('headline') or r['title'])[:70]}" for r in rows
            )
            or f"nothing {state.lower()}"
        )
    elif cmd in ("/approve", "/reject") and arg:
        try:
            fn = actions.approve if cmd == "/approve" else actions.reject
            it = fn(store, arg.strip(), f"telegram:{who}")
            reply = f"{it['state']}: {(it.get('headline') or it['title'])[:80]}"
        except actions.ActionError as e:
            reply = f"Not done: {e}"
    elif cmd == "/fade" and arg:
        focus.fade(arg.strip())
        reply = f"Faded: {arg.strip()}"
    elif cmd == "/unfade" and arg:
        focus.unfade(arg.strip())
        reply = f"Un-faded: {arg.strip()}"
    elif cmd == "/focus":
        act = focus.active()
        reply = "Faded themes:\n" + ("\n".join(f"{t} (until {u[:10]})" for t, u in act.items()) or "none")
    else:
        reply = "Commands: /status /held /pending /approve <id> /reject <id> /fade <term> /unfade <term> /focus"
    if notifier.enabled:
        try:
            notifier.call("sendMessage", {"chat_id": chat, "text": reply[:4000]})
        except net.FetchError as e:
            log.warning("telegram reply failed: %s", e)
    return reply


def poll(store: Store, cfg, notifier: Notifier, timeout: int = 0) -> int:
    """Fetch and handle pending updates once. Returns how many were handled."""
    if not notifier.enabled:
        return 0
    offset = int(store.kv_get("telegram:offset", "0"))
    try:
        data = notifier.call(
            "getUpdates",
            {"offset": offset, "timeout": timeout, "allowed_updates": ["message", "callback_query"]},
            timeout=timeout + 15,
        )
    except net.FetchError as e:
        log.warning("telegram poll failed: %s", e)
        return 0
    n = 0
    for upd in data.get("result") or []:
        store.kv_set("telegram:offset", str(int(upd["update_id"]) + 1))
        try:
            handle_update(upd, store, cfg, notifier)
        except Exception:  # noqa: BLE001
            log.exception("telegram update failed")
        n += 1
    return n
