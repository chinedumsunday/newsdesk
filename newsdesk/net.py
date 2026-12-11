"""One HTTP client for every outbound call: retries with backoff, Retry-After,
per-host rate limiting, timeouts, and URLs logged without credentials."""

from __future__ import annotations

import logging
import random
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import requests

from newsdesk.monitoring.log import redact

log = logging.getLogger(__name__)

USER_AGENT = "newsdesk/1.0 (+https://github.com/; editorial monitoring)"
RETRY_STATUS = {429, 500, 502, 503, 504}


class RateLimiter:
    """Minimum interval between requests to one host (thread-safe)."""

    def __init__(self):
        self._next: dict[str, float] = {}
        self._lock = threading.Lock()

    def wait(self, host: str, per_minute: float | None) -> None:
        if not per_minute:
            return
        interval = 60.0 / per_minute
        with self._lock:
            now = time.monotonic()
            at = max(now, self._next.get(host, 0.0))
            self._next[host] = at + interval
        delay = at - now
        if delay > 0:
            time.sleep(delay)


_limiter = RateLimiter()
_session = requests.Session()
_session.headers["User-Agent"] = USER_AGENT


class FetchError(RuntimeError):
    def __init__(self, msg: str, status: int | None = None):
        super().__init__(msg)
        self.status = status
        self.retry_after: float | None = None


def request(
    method: str,
    url: str,
    *,
    retries: int = 3,
    backoff: float = 1.0,
    timeout: float = 20,
    rate_per_minute: float | None = None,
    proxies: dict | None = None,
    sleep=time.sleep,
    session=None,
    max_wait: float = 30.0,
    **kw,
) -> requests.Response:
    """HTTP with retry. Retries connection errors and 429/5xx with exponential backoff
    and jitter; honours Retry-After up to ``max_wait`` seconds. A server asking for a
    longer pause gets it by failing now (FetchError.retry_after is set) so the caller
    can skip the source until then, instead of stalling the whole pipeline.
    Raises FetchError (message redacted) when attempts are exhausted or on 4xx."""
    if url.startswith("file://"):
        return _file_response(url)
    sess = session or _session
    host = urlparse(url).netloc
    last = ""
    for attempt in range(retries + 1):
        _limiter.wait(host, rate_per_minute)
        try:
            r = sess.request(method, url, timeout=timeout, proxies=proxies, **kw)
        except requests.RequestException as e:
            last = f"{type(e).__name__}"
            status = None
        else:
            if r.status_code < 400:
                return r
            status = r.status_code
            last = f"HTTP {status}"
            if status not in RETRY_STATUS:
                raise FetchError(redact(f"{method} {url} -> {last}"), status)
        if attempt == retries:
            break
        delay = backoff * (2**attempt) + random.uniform(0, backoff)
        if status == 429 or status == 503:
            ra = r.headers.get("Retry-After") if status else None
            if ra and ra.isdigit():
                if float(ra) > max_wait:
                    err = FetchError(redact(f"{method} {url} -> {last}; server asks to wait {ra}s"), status)
                    err.retry_after = float(ra)
                    raise err
                delay = max(delay, float(ra))
        log.warning(
            "retrying %s %s after %s (attempt %d/%d, %.1fs)", method, redact(url), last, attempt + 1, retries, delay
        )
        sleep(delay)
    raise FetchError(
        redact(f"{method} {url} failed after {retries + 1} attempts: {last}"),
        status if last.startswith("HTTP") else None,
    )


def get(url: str, **kw) -> requests.Response:
    return request("GET", url, **kw)


def _file_response(url: str) -> requests.Response:
    path = Path(url[len("file://") :])
    if not path.is_absolute() and not path.exists():
        path = Path(__file__).resolve().parent.parent / path
    r = requests.Response()
    r.url = url
    if not path.exists():
        r.status_code = 404
        raise FetchError(f"GET {url} -> file not found", 404)
    r.status_code = 200
    r._content = path.read_bytes()
    r.encoding = "utf-8"
    return r
