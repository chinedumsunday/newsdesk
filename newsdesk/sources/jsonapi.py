"""Generic JSON API adapter.

- name: Example wire
  type: json_api
  url: https://api.example.com/news?category=forex
  auth_header: Authorization          # optional
  auth_env: EXAMPLE_API_TOKEN         # value sent in that header (never in the URL)
  auth_prefix: "Bearer "
  items_path: data.items              # where the list is in the response
  fields: {key: id, title: headline, summary: summary, url: url, published: datetime}
"""

from __future__ import annotations

import os

from newsdesk import net
from newsdesk.sources.base import register


def dig(obj, path: str):
    for part in [p for p in (path or "").split(".") if p]:
        if isinstance(obj, dict):
            obj = obj.get(part)
        elif isinstance(obj, list) and part.isdigit():
            obj = obj[int(part)] if int(part) < len(obj) else None
        else:
            return None
    return obj


@register("json_api")
class JsonApiSource:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.name = cfg["name"]

    def fetch(self) -> list[dict]:
        headers = {}
        if self.cfg.get("auth_env"):
            val = os.environ.get(self.cfg["auth_env"], "")
            if val:
                headers[self.cfg.get("auth_header", "Authorization")] = self.cfg.get("auth_prefix", "") + val
        r = net.get(
            self.cfg["url"],
            headers=headers,
            timeout=self.cfg.get("timeout", 20),
            rate_per_minute=self.cfg.get("rate_limit_per_minute"),
        )
        data = r.json()
        rows = dig(data, self.cfg.get("items_path", "")) if self.cfg.get("items_path") else data
        f = self.cfg["fields"]
        out = []
        for row in rows or []:
            title = dig(row, f.get("title", "title"))
            if not title:
                continue
            out.append(
                {
                    "key": str(dig(row, f.get("key", "id")) or dig(row, f.get("url", "url")) or title),
                    "url": dig(row, f.get("url", "url")) or "",
                    "title": str(title),
                    "summary": str(dig(row, f.get("summary", "summary")) or ""),
                    "published": str(dig(row, f.get("published", "published")) or ""),
                    "image": dig(row, f.get("image", "image")),
                }
            )
        return out
