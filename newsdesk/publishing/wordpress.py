"""WordPress REST publisher (application passwords).

    publishing:
      adapter: wordpress
      wordpress:
        base_url: https://blog.example.com
        user_env: WP_USER
        app_password_env: WP_APP_PASSWORD
        status: draft            # or publish
        category_ids: {"Breaking": 3, "Fundamental Analysis": 4}
        tag_ids: {"USD": 10, "EUR": 11}

Live updates are appended to the post body; featured = sticky. Every write is
read back (``context=edit``) before it counts.
"""

from __future__ import annotations

import html

import requests

from newsdesk import net
from newsdesk.publishing.base import Publisher, PublishResult, payload_for
from newsdesk.storage import utcnow


def _slug(item_id: str) -> str:
    return f"nd-{item_id[:16]}"


class WordPressPublisher(Publisher):
    name = "wordpress"
    supports_featured = True

    def __init__(self, cfg):
        super().__init__(cfg)
        self.c = cfg.get("publishing.wordpress") or {}
        self.base = (self.c.get("base_url") or "").rstrip("/") + "/wp-json/wp/v2"
        self.auth = requests.auth.HTTPBasicAuth(
            cfg.secret(self.c.get("user_env", "WP_USER")), cfg.secret(self.c.get("app_password_env", "WP_APP_PASSWORD"))
        )

    def _call(self, method: str, path: str, **kw):
        return net.request(
            method, f"{self.base}{path}", auth=self.auth, retries=2, timeout=float(self.c.get("timeout", 20)), **kw
        )

    def _get(self, post_id: str) -> dict | None:
        try:
            return self._call("GET", f"/posts/{post_id}", params={"context": "edit"}).json()
        except (net.FetchError, ValueError):
            return None

    def find_existing(self, item: dict) -> PublishResult | None:
        try:
            rows = self._call(
                "GET", "/posts", params={"slug": _slug(item["id"]), "status": "any", "context": "edit"}
            ).json()
        except (net.FetchError, ValueError):
            return None
        if rows:
            return PublishResult.ok(str(rows[0]["id"]), rows[0].get("link", ""))
        return None

    def create_story(self, item: dict) -> PublishResult:
        p = payload_for(item, self.cfg)
        cats = [self.c.get("category_ids", {}).get(p["category"])] if p["category"] else []
        tags = [self.c.get("tag_ids", {}).get(t) for t in p["tags"]]
        body = {
            "title": p["headline"],
            "slug": _slug(item["id"]),
            "status": self.c.get("status", "draft"),
            "content": f"<p>{html.escape(p['summary'])}</p>"
            + (
                f'<p>Source: <a href="{html.escape(p["source_url"])}">{html.escape(p["source_name"] or "")}</a></p>'
                if p["source_url"]
                else ""
            ),
            "excerpt": p["summary"][:300],
            "categories": [c for c in cats if c],
            "tags": [t for t in tags if t],
        }
        try:
            data = self._call("POST", "/posts", json=body).json()
        except net.FetchError as e:
            if e.status and 400 <= e.status < 500 and e.status not in (408, 429):
                return PublishResult.held(f"WordPress refused it ({e.status})")
            return PublishResult.failed(str(e), outage=e.status is None or e.status >= 500)
        got = self._get(str(data.get("id")))
        if not got or (got.get("title") or {}).get("raw") != body["title"]:
            return PublishResult.failed("post not confirmed by read-back")
        return PublishResult.ok(str(got["id"]), got.get("link", ""))

    def add_update(self, story: dict, item: dict) -> PublishResult:
        cur = self._get(story["ref"])
        if not cur:
            return PublishResult.failed("could not read the story to update", outage=True)
        p = payload_for(item, self.cfg)
        marker = f"<!-- nd-update {item['id'][:16]} -->"
        block = (
            f"{marker}<h3>Update {utcnow():%H:%M} UTC: {html.escape(p['headline'])}</h3>"
            f"<p>{html.escape(p['summary'])}</p>"
        )
        content = (cur.get("content") or {}).get("raw") or ""
        if marker not in content:
            try:
                self._call("POST", f"/posts/{story['ref']}", json={"content": content + block})
            except net.FetchError as e:
                return PublishResult.failed(str(e), outage=e.status is None or e.status >= 500)
        after = self._get(story["ref"]) or {}
        if marker not in ((after.get("content") or {}).get("raw") or ""):
            return PublishResult.failed("update not confirmed by read-back")
        return PublishResult.ok(f"{story['ref']}#{item['id'][:10]}")

    def _sticky(self, story: dict, on: bool) -> bool:
        try:
            self._call("POST", f"/posts/{story['ref']}", json={"sticky": on})
        except net.FetchError:
            return False
        return bool((self._get(story["ref"]) or {}).get("sticky")) == on

    def set_featured(self, story: dict, slot: str) -> bool:
        return self._sticky(story, True)

    def clear_featured(self, story: dict) -> bool:
        return self._sticky(story, False)
