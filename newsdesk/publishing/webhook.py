"""Generic REST / webhook publisher.

publishing:
  adapter: webhook
  webhook:
    create_url: https://cms.example.com/api/stories          # POST payload, returns {"id": ...}
    update_url: https://cms.example.com/api/stories/{ref}/updates
    read_url:   https://cms.example.com/api/stories/{ref}     # GET, used to verify every write
    lookup_url: https://cms.example.com/api/stories?external_id={external_id}   # optional
    featured_url: https://cms.example.com/api/stories/{ref}/featured            # optional PUT/DELETE
    token_env: WEBHOOK_TOKEN                                  # sent as Authorization: Bearer
"""

from __future__ import annotations

from newsdesk import net
from newsdesk.publishing.base import Publisher, PublishResult, payload_for


class WebhookPublisher(Publisher):
    name = "webhook"

    def __init__(self, cfg):
        super().__init__(cfg)
        self.c = cfg.get("publishing.webhook") or {}
        tok = cfg.secret(self.c.get("token_env", "WEBHOOK_TOKEN"))
        self.headers = {"Authorization": f"Bearer {tok}"} if tok else {}
        self.supports_featured = bool(self.c.get("featured_url"))

    def _call(self, method: str, url: str, **kw):
        return net.request(method, url, headers=self.headers, retries=2, timeout=float(self.c.get("timeout", 20)), **kw)

    def _read(self, ref: str) -> dict | None:
        try:
            return self._call("GET", self.c["read_url"].format(ref=ref)).json()
        except (net.FetchError, ValueError):
            return None

    @staticmethod
    def _classify_error(e: net.FetchError) -> PublishResult:
        if e.status and 400 <= e.status < 500 and e.status not in (408, 429):
            return PublishResult.held(f"endpoint refused it ({e.status}): needs a person")
        return PublishResult.failed(str(e), outage=e.status is None or e.status >= 500)

    def find_existing(self, item: dict) -> PublishResult | None:
        if not self.c.get("lookup_url"):
            return None
        try:
            data = self._call("GET", self.c["lookup_url"].format(external_id=item["id"])).json()
        except (net.FetchError, ValueError):
            return None
        rows = data if isinstance(data, list) else (data.get("items") or [])
        if rows:
            return PublishResult.ok(str(rows[0].get("id")), rows[0].get("url", ""))
        return None

    def create_story(self, item: dict) -> PublishResult:
        body = payload_for(item, self.cfg)
        try:
            data = self._call("POST", self.c["create_url"], json=body).json()
        except net.FetchError as e:
            return self._classify_error(e)
        except ValueError:
            return PublishResult.failed("create returned no JSON")
        ref = str(data.get("id") or data.get("ref") or "")
        if not ref:
            return PublishResult.failed("create returned no id")
        got = self._read(ref)
        if not got or (got.get("headline") or got.get("title")) != body["headline"]:
            return PublishResult.failed(f"write not confirmed by read-back of {ref}")
        return PublishResult.ok(ref, got.get("url", ""))

    def add_update(self, story: dict, item: dict) -> PublishResult:
        body = payload_for(item, self.cfg)
        before = (self._read(story["ref"]) or {}).get("updates") or []
        if any(isinstance(u, dict) and u.get("external_id") == item["id"] for u in before):
            return PublishResult.ok(f"{story['ref']}#{item['id'][:10]}")  # a retry: already there
        try:
            data = self._call("POST", self.c["update_url"].format(ref=story["ref"]), json=body).json()
        except net.FetchError as e:
            return self._classify_error(e)
        except ValueError:
            data = {}
        got = self._read(story["ref"]) or {}
        updates = got.get("updates") or []
        if not any(
            (u.get("external_id") == item["id"]) or (u.get("headline") == body["headline"])
            for u in updates
            if isinstance(u, dict)
        ):
            return PublishResult.failed("update not confirmed by read-back")
        return PublishResult.ok(str(data.get("id") or f"{story['ref']}#{item['id'][:10]}"))

    def set_featured(self, story: dict, slot: str) -> bool:
        try:
            self._call("PUT", self.c["featured_url"].format(ref=story["ref"]), json={"slot": slot})
        except net.FetchError:
            return False
        return (self._read(story["ref"]) or {}).get("featured") == slot

    def clear_featured(self, story: dict) -> bool:
        try:
            self._call("DELETE", self.c["featured_url"].format(ref=story["ref"]))
        except net.FetchError:
            return False
        return not (self._read(story["ref"]) or {}).get("featured")
