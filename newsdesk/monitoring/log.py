"""Structured logging with secret redaction.

Every record passes through :class:`RedactFilter`, which masks the values of the
secret environment variables and anything that looks like a credential in a URL
(``api_key=…``, ``token=…``, Telegram ``bot<id>:<secret>`` paths). Third-party HTTP
loggers are capped at WARNING so request URLs are never written at INFO.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
from datetime import UTC, datetime

from newsdesk.config import SECRET_ENV_NAMES

_URL_SECRET = re.compile(r"(?i)((?:api_?key|apikey|token|access_token|password|secret|key)=)[^&\s\"']+")
_TG_TOKEN = re.compile(r"bot\d{6,}:[A-Za-z0-9_-]{20,}")
_BEARER = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{8,}")


def redact(text: str, secrets: list[str] | None = None) -> str:
    if not text:
        return text
    for s in secrets if secrets is not None else _secret_values():
        if s and len(s) >= 6:
            text = text.replace(s, "***")
    text = _URL_SECRET.sub(r"\1***", text)
    text = _TG_TOKEN.sub("bot***", text)
    return _BEARER.sub(r"\1***", text)


def _secret_values() -> list[str]:
    vals = [os.environ.get(n, "") for n in SECRET_ENV_NAMES]
    vals += [v for k, v in os.environ.items() if k.endswith(("_TOKEN", "_KEY", "_PASSWORD", "_SECRET")) and v]
    return sorted({v for v in vals if v}, key=len, reverse=True)


class RedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        record.msg = redact(msg)
        record.args = ()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="seconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for k in ("item", "stage", "gate", "source"):
            v = getattr(record, k, None)
            if v is not None:
                out[k] = v
        if record.exc_info:
            out["exc"] = redact(self.formatException(record.exc_info))
        return json.dumps(out, ensure_ascii=False)


def setup(level: str | None = None, fmt: str | None = None) -> None:
    level = (level or os.environ.get("LOG_LEVEL") or "INFO").upper()
    fmt = (fmt or os.environ.get("LOG_FORMAT") or "text").lower()
    root = logging.getLogger()
    for h in list(root.handlers):
        root.removeHandler(h)
    handler = logging.StreamHandler(sys.stderr)
    handler.addFilter(RedactFilter())
    if fmt == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")
        )
    root.addHandler(handler)
    log_file = os.environ.get("LOG_FILE")
    if log_file:
        # Size-based rotation is built in; no external log-trimming job is needed.
        from logging.handlers import RotatingFileHandler
        from pathlib import Path

        Path(log_file).parent.mkdir(parents=True, exist_ok=True)
        fh = RotatingFileHandler(
            log_file,
            maxBytes=int(os.environ.get("LOG_MAX_BYTES") or 10_485_760),
            backupCount=int(os.environ.get("LOG_BACKUPS") or 5),
            encoding="utf-8",
        )
        fh.addFilter(RedactFilter())
        fh.setFormatter(JsonFormatter() if fmt == "json" else handler.formatter)
        root.addHandler(fh)
    root.setLevel(level)
    for noisy in ("urllib3", "httpx", "httpcore", "anthropic", "httpx2"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
