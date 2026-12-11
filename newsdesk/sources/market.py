"""Market data: latest prices for the symbols market pulse and reaction watch.

Providers (``features.pulse.provider``):

- ``yahoo``      public chart endpoint, no key, no per-symbol cap (default)
- ``twelvedata`` needs TWELVEDATA_API_KEY; the key is sent in a header, never the URL

Each provider returns ``{symbol: (iso_time, price)}``. A symbol that fails is left
out and logged; it never stops the others. Prices are not news items, so these
providers are not in the item-source registry.
"""

from __future__ import annotations

import logging
import os
from datetime import UTC, datetime

from newsdesk import net

log = logging.getLogger(__name__)

YAHOO_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval=1m&range=1d"
TWELVEDATA_URL = "https://api.twelvedata.com/price?symbol={sym}"


def _yahoo_symbol(sym: str) -> str:
    return f"{sym}=X" if len(sym) == 6 and sym.isalpha() else sym


def yahoo(symbols: list[str], timeout: float = 10) -> dict[str, tuple[str, float]]:
    out = {}
    for sym in symbols:
        try:
            data = net.get(YAHOO_URL.format(sym=_yahoo_symbol(sym)), timeout=timeout, rate_per_minute=120).json()
            meta = data["chart"]["result"][0]["meta"]
            price = float(meta["regularMarketPrice"])
            ts = datetime.fromtimestamp(int(meta["regularMarketTime"]), UTC)
            out[sym] = (ts.isoformat(timespec="seconds"), price)
        except Exception as e:  # noqa: BLE001
            log.warning("market data %s failed: %s", sym, e)
    return out


def twelvedata(symbols: list[str], timeout: float = 10) -> dict[str, tuple[str, float]]:
    key = os.environ.get("TWELVEDATA_API_KEY", "")
    if not key:
        raise RuntimeError("features.pulse.provider is twelvedata but TWELVEDATA_API_KEY is not set")
    now = datetime.now(UTC).isoformat(timespec="seconds")
    out = {}
    for sym in symbols:
        pair = f"{sym[:3]}/{sym[3:]}" if len(sym) == 6 else sym
        try:
            data = net.get(
                TWELVEDATA_URL.format(sym=pair),
                timeout=timeout,
                rate_per_minute=8,
                headers={"Authorization": f"apikey {key}"},
            ).json()
            out[sym] = (now, float(data["price"]))
        except Exception as e:  # noqa: BLE001
            log.warning("market data %s failed: %s", sym, e)
    return out


PROVIDERS = {"yahoo": yahoo, "twelvedata": twelvedata}


def quotes(provider: str, symbols: list[str]) -> dict[str, tuple[str, float]]:
    if provider not in PROVIDERS:
        raise ValueError(f"unknown market data provider {provider!r}; use one of {sorted(PROVIDERS)}")
    return PROVIDERS[provider](symbols)
