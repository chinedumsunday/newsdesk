"""Bundled sample feeds for `newsdesk dry-run --samples` and the end-to-end test.

Templates use time tokens relative to the moment of rendering:
  {T-20m}      ISO-8601 UTC time 20 minutes ago     ({T+2d}, {T-3h}, ...)
  {R-20m}      the same as an RFC-2822 date (RSS pubDate)
  {PREV_MONTH} name of the previous calendar month
  {DMY}        today's date as dd/mm/yyyy

The sample officials are fictional; ``SAMPLE_ENTITIES`` adds them to the entity
dictionary for sample runs only.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
SAMPLE_ENTITIES = [
    {"canonical": "Avery Hale", "surname": "Hale", "institution": "Federal Reserve"},
    {"canonical": "Jonas Renner", "surname": "Renner", "institution": "Federal Reserve"},
    {"canonical": "Maria Lindqvist", "surname": "Lindqvist", "institution": "European Central Bank"},
]
_TOKEN = re.compile(r"\{([TR])([+-])(\d+)([mhd])\}")


def render_text(text: str, now: datetime | None = None) -> str:
    now = now or datetime.now(UTC)

    def sub(m):
        n = int(m.group(3)) * (1 if m.group(2) == "+" else -1)
        delta = {"m": timedelta(minutes=n), "h": timedelta(hours=n), "d": timedelta(days=n)}[m.group(4)]
        t = (now + delta).replace(microsecond=0)
        return t.isoformat() if m.group(1) == "T" else format_datetime(t)

    prev = (now.replace(day=1) - timedelta(days=1)).strftime("%B")
    return _TOKEN.sub(sub, text).replace("{PREV_MONTH}", prev).replace("{DMY}", now.strftime("%d/%m/%Y"))


def render(out_dir: Path, now: datetime | None = None) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    for tmpl in HERE.glob("*.tmpl"):
        (out_dir / tmpl.stem).write_text(render_text(tmpl.read_text(), now))
    return out_dir
