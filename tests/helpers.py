"""Test doubles."""

from __future__ import annotations

from newsdesk.publishing.base import Publisher, PublishResult


class FakeAdapter(Publisher):
    """Records calls; behaviour scripted per test."""

    name = "fake"

    def __init__(self, cfg, create=None, update=None, existing=None):
        super().__init__(cfg)
        self.created, self.updated = [], []
        self._create = create or (lambda it: PublishResult.ok(f"ref-{it['id'][:6]}", "https://site/x"))
        self._update = update or (lambda st, it: PublishResult.ok(f"upd-{it['id'][:6]}"))
        self._existing = existing or (lambda it: None)

    def find_existing(self, item):
        return self._existing(item)

    def create_story(self, item):
        self.created.append(item["id"])
        return self._create(item)

    def add_update(self, story, item):
        self.updated.append(item["id"])
        return self._update(story, item)
