"""X (Twitter) adapter via the optional ``twscrape`` extra.

    - name: Example squawk
      type: x
      handle: example_handle
      limit: 20

twscrape keeps its own account pool (``accounts.db``); set it up with twscrape's CLI.
If the extra is not installed the source reports an error on every poll, which
source health turns into an alert — it never fails silently.
"""

from __future__ import annotations

import asyncio

from newsdesk.sources.base import register


@register("x")
class XSource:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.name = cfg["name"]

    def fetch(self) -> list[dict]:
        try:
            from twscrape import API  # type: ignore
        except ImportError as e:
            raise RuntimeError("X sources need the 'x' extra: pip install 'newsdesk[x]'") from e

        async def run():
            api = API(self.cfg.get("accounts_db", "data/x_accounts.db"))
            user = await api.user_by_login(self.cfg["handle"])
            if user is None:
                raise RuntimeError(f"X handle not found: {self.cfg['handle']}")
            out = []
            async for t in api.user_tweets(user.id, limit=int(self.cfg.get("limit", 20))):
                out.append(
                    {
                        "key": str(t.id),
                        "url": t.url,
                        "title": t.rawContent.split("\n")[0][:280],
                        "summary": t.rawContent,
                        "published": t.date.isoformat(),
                        "image": None,
                    }
                )
            return out

        return asyncio.run(run())
