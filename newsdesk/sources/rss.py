"""RSS 2.0 / RSS 1.0 (RDF) / Atom adapter (stdlib XML; no feed library needed)."""

from __future__ import annotations

import html
import os
import re
import xml.etree.ElementTree as ET

from newsdesk import net
from newsdesk.sources.base import register

_ATOM = "{http://www.w3.org/2005/Atom}"
_MEDIA = "{http://search.yahoo.com/mrss/}"
_DC = "{http://purl.org/dc/elements/1.1/}"
_RSS1 = "{http://purl.org/rss/1.0/}"  # RSS 1.0 / RDF (used by several central banks)
_RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
_TAG = re.compile(r"<[^>]+>")
# Captures the URL between the quotes (an aggregator item links to the real story).
_HREF = re.compile(r"""href=["']([^"']+)["']""", re.I)


def strip_html(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(_TAG.sub(" ", s or ""))).strip()


def extract_real_url(link: str, description: str) -> str:
    """Aggregator links (news.google.com/rss/articles/…) hide the publisher URL in
    the description's first anchor. Return it when present, else the link."""
    if "news.google." in (link or ""):
        m = _HREF.search(description or "")
        if m and "news.google." not in m.group(1):
            return html.unescape(m.group(1))
    return link


def _text(el, *names) -> str:
    for n in names:
        c = el.find(n)
        if c is not None:
            t = "".join(c.itertext()).strip()  # also text after stray inline tags
            if t:
                return t
    return ""


def parse_feed(data: bytes) -> list[dict]:
    root = ET.fromstring(data)
    out = []
    entries = root.findall(".//item") or root.findall(f".//{_RSS1}item") or root.findall(f".//{_ATOM}entry")
    for e in entries:
        if e.tag == f"{_ATOM}entry":
            link_el = e.find(f"{_ATOM}link[@rel='alternate']")
            if link_el is None:
                link_el = e.find(f"{_ATOM}link")
            link = link_el.get("href", "") if link_el is not None else ""
            title = _text(e, f"{_ATOM}title")
            desc = _text(e, f"{_ATOM}summary", f"{_ATOM}content")
            pub = _text(e, f"{_ATOM}published", f"{_ATOM}updated")
            guid = _text(e, f"{_ATOM}id") or link
        elif e.tag == f"{_RSS1}item":
            link = _text(e, f"{_RSS1}link") or e.get(f"{_RDF}about", "")
            title = _text(e, f"{_RSS1}title")
            desc = _text(e, f"{_RSS1}description", "{http://purl.org/rss/1.0/modules/content/}encoded")
            pub = _text(e, f"{_DC}date", "{http://purl.org/dc/terms/}issued")
            guid = e.get(f"{_RDF}about", "") or link
        else:
            link = _text(e, "link")
            title = _text(e, "title")
            desc = _text(e, "description", "{http://purl.org/rss/1.0/modules/content/}encoded")
            pub = _text(e, "pubDate", f"{_DC}date")
            guid = _text(e, "guid") or link
        image = None
        for tag in (f"{_MEDIA}content", f"{_MEDIA}thumbnail", "enclosure"):
            m = e.find(tag)
            if m is not None and m.get("url") and (tag != "enclosure" or "image" in m.get("type", "")):
                image = m.get("url")
                break
        out.append(
            {
                "key": guid or link or title,
                "url": extract_real_url(link, desc),
                "title": strip_html(title),
                "summary": strip_html(desc),
                "published": pub,
                "image": image,
            }
        )
    return out


@register("rss")
class RssSource:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.name = cfg["name"]

    def fetch(self) -> list[dict]:
        proxies = None
        if self.cfg.get("use_proxy"):
            p = (os.environ.get("PROXY_URLS") or "").split(",")[0].strip()
            proxies = {"http": p, "https": p} if p else None
        r = net.get(
            self.cfg["url"],
            timeout=self.cfg.get("timeout", 20),
            proxies=proxies,
            rate_per_minute=self.cfg.get("rate_limit_per_minute"),
        )
        return parse_feed(r.content)
