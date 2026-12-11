"""Source adapter contract.

A source turns a configured feed into raw items:

    {"key": stable id within the source, "url": str, "title": str, "summary": str,
     "published": str (any format), "image": str | None}

Adapters do no filtering and no dedup; the pipeline owns every judgement so that
every rejection is recorded. Register a new adapter with ``@register("type")``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

REGISTRY: dict[str, Callable[[dict], Source]] = {}


class Source(Protocol):
    name: str

    def fetch(self) -> list[dict]: ...


def register(kind: str):
    def deco(cls):
        REGISTRY[kind] = cls
        return cls

    return deco


def build(cfg_source: dict) -> Source:
    kind = cfg_source.get("type")
    if kind not in REGISTRY:
        raise ValueError(f"no source adapter for type {kind!r}")
    return REGISTRY[kind](cfg_source)


def load_adapters() -> None:
    """Import the built-in adapters so they register themselves."""
    import importlib

    for mod in ("calendar", "jsonapi", "official_calendar", "rss", "x"):
        importlib.import_module(f"newsdesk.sources.{mod}")
