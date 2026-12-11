"""Outbound notifications. Telegram when configured, otherwise the log.

Messages are plain text (no Markdown parse mode): model-written headlines contain
underscores and asterisks, and a Markdown parse error would lose the message.
"""

from __future__ import annotations

import logging

from newsdesk import net

log = logging.getLogger("newsdesk.notify")
API = "https://api.telegram.org"


class Notifier:
    def __init__(self, cfg):
        self.token = cfg.secret("TELEGRAM_BOT_TOKEN")
        ids = cfg.secret("TELEGRAM_CHAT_IDS")
        self.chat_ids = [int(x) for x in ids.replace(" ", "").split(",") if x.lstrip("-").isdigit()]
        self.enabled = bool(self.token and self.chat_ids)
        self.sent: list[dict] = []  # kept for dry runs and tests

    def send(self, text: str, item_id: str | None = None, actions: bool = False) -> bool:
        payload = {"text": text[:4000], "disable_web_page_preview": True}
        if actions and item_id:
            payload["reply_markup"] = {
                "inline_keyboard": [
                    [
                        {"text": "Approve", "callback_data": f"approve:{item_id}"},
                        {"text": "Reject", "callback_data": f"reject:{item_id}"},
                    ]
                ]
            }
        self.sent.append({"text": text, "item_id": item_id, "actions": actions})
        if not self.enabled:
            log.info("[notify] %s", text.replace("\n", " | ")[:300])
            return False
        ok = True
        for chat in self.chat_ids[:1] if actions else self.chat_ids:
            try:
                self.call("sendMessage", {**payload, "chat_id": chat})
            except net.FetchError as e:
                log.warning("telegram send failed: %s", e)
                ok = False
        return ok

    def call(self, method: str, payload: dict, timeout: float = 20):
        r = net.request(
            "POST", f"{API}/bot{self.token}/{method}", json=payload, timeout=timeout, retries=2, rate_per_minute=60
        )
        return r.json()
