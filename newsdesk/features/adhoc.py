"""Ad-hoc stories: one built-in way to post something no feed carries.

``newsdesk post`` and the dashboard's "New story" form both call :func:`submit`.
The story enters the pipeline as an ordinary NEW item from the ``Manual`` source
and passes every gate: dedup, the model rewrite, figure / name / date checks,
category and tag validators, tiering and approval. A manual story is never
published straight from the form, and a hold shows its reason like any other.

``event`` attaches the story to an existing event as a live update (the event key
shown by ``newsdesk inspect``).
"""

from __future__ import annotations

import hashlib

from newsdesk.storage import Store, iso, utcnow

MANUAL_SOURCE = "Manual"


class PostError(ValueError):
    pass


def submit(
    store: Store,
    *,
    title: str,
    body: str = "",
    url: str = "",
    region: str = "",
    category: str = "",
    event: str = "",
    official: bool = False,
    by: str = "cli",
) -> str:
    title = (title or "").strip()
    if len(title) < 8:
        raise PostError("a title of at least 8 characters is required")
    if len(title) > 300:
        raise PostError("title is longer than 300 characters")
    if url and not url.startswith(("http://", "https://")):
        raise PostError("url must start with http:// or https://")
    now = iso(utcnow())
    iid = "manual-" + hashlib.sha1(f"{title}|{now}".encode()).hexdigest()[:14]
    meta = {
        "source_region": region.upper(),
        "official": bool(official),
        "source_category": category,
        "lane": "",
        "manual": True,
        "submitted_by": by,
    }
    if event:
        meta["event_key"] = event
    store.insert_item(
        {
            "id": iid,
            "source": MANUAL_SOURCE,
            "source_type": "manual",
            "url": url,
            "title": title,
            "summary": (body or "").strip(),
            "published_at": now,
            "meta": meta,
        }
    )
    return iid
