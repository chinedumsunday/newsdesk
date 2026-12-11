"""Dashboard: a small JSON API plus one static page, on the standard library.

Security model: binds to 127.0.0.1 by default (put a reverse proxy with TLS in front
to expose it); every /api call needs ``Authorization: Bearer $DASHBOARD_TOKEN``,
compared in constant time; the server refuses to start without a token; no CORS
headers are sent, so browsers on other origins cannot read the API; item text is
rendered with textContent in the page, never as HTML.
"""

from __future__ import annotations

import hmac
import json
import logging
import re
import socketserver
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from newsdesk.approval import actions
from newsdesk.approval.state import State
from newsdesk.storage import utcnow

log = logging.getLogger(__name__)
STATIC = Path(__file__).resolve().parent / "static"
_ITEM_PATH = re.compile(r"^/api/items/([A-Za-z0-9_-]{4,64})(?:/(approve|reject))?$")
_PUBLIC_FIELDS = (
    "id",
    "state",
    "source",
    "title",
    "summary",
    "headline",
    "body",
    "url",
    "tags",
    "category",
    "klass",
    "placement",
    "tier",
    "event_key",
    "canonical_id",
    "story_id",
    "is_update",
    "gate",
    "reason",
    "published_at",
    "fetched_at",
    "updated_at",
)


def _public(item: dict) -> dict:
    return {k: item.get(k) for k in _PUBLIC_FIELDS if k in item}


def make_handler(cfg, store, token: str):
    class Handler(BaseHTTPRequestHandler):
        server_version = "newsdesk"
        sys_version = ""

        def log_message(self, fmt, *args):  # route through logging (redacted)
            log.info("dashboard %s", fmt % args)

        def _send(self, code: int, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                "style-src 'self' 'unsafe-inline'; connect-src 'self'",
            )
            self.end_headers()
            self.wfile.write(data)

        def _authed(self) -> bool:
            got = self.headers.get("Authorization", "")
            ok = got.startswith("Bearer ") and hmac.compare_digest(got[7:].encode(), token.encode())
            if not ok:
                self._send(401, {"error": "unauthorised"})
            return ok

        def do_GET(self):
            u = urlparse(self.path)
            if u.path in ("/", "/index.html"):
                return self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
            if not u.path.startswith("/api/"):
                return self._send(404, {"error": "not found"})
            if not self._authed():
                return
            qs = parse_qs(u.query)
            if u.path == "/api/summary":
                since = utcnow() - timedelta(hours=24)
                return self._send(
                    200,
                    {"counts_24h": store.counts(since), "published_24h": len(store.ledger(since)), "mode": cfg.mode},
                )
            if u.path == "/api/items":
                state = (qs.get("state") or [None])[0]
                if state and state not in {s.value for s in State}:
                    return self._send(400, {"error": "unknown state"})
                limit = min(int((qs.get("limit") or ["200"])[0] or 200), 500)
                return self._send(200, [_public(i) for i in store.items(state=state, limit=limit)])
            m = _ITEM_PATH.match(u.path)
            if m and not m.group(2):
                it = store.find_item(m.group(1))
                if not it:
                    return self._send(404, {"error": "no such item"})
                return self._send(200, {"item": _public(it), "decisions": store.decisions(it["id"])})
            return self._send(404, {"error": "not found"})

        def do_POST(self):
            u = urlparse(self.path)
            if not self._authed():
                return
            m = _ITEM_PATH.match(u.path)
            if u.path != "/api/post" and (not m or not m.group(2)):
                return self._send(404, {"error": "not found"})
            length = min(int(self.headers.get("Content-Length") or 0), 20_000)
            try:
                body = json.loads(self.rfile.read(length) or b"{}") if length else {}
            except ValueError:
                return self._send(400, {"error": "bad json"})
            if u.path == "/api/post":
                # New story: enters the pipeline as a NEW item and passes every gate.
                from newsdesk.features import adhoc

                try:
                    iid = adhoc.submit(
                        store,
                        title=str(body.get("title", "")),
                        body=str(body.get("body", "")),
                        url=str(body.get("url", "")),
                        region=str(body.get("region", "")),
                        event=str(body.get("event", "")),
                        by="dashboard",
                    )
                except adhoc.PostError as e:
                    return self._send(400, {"error": str(e)})
                return self._send(201, {"id": iid, "state": "NEW"})
            try:
                if m.group(2) == "approve":
                    it = actions.approve(store, m.group(1), "dashboard")
                else:
                    it = actions.reject(store, m.group(1), "dashboard", str(body.get("reason", ""))[:300])
            except actions.ActionError as e:
                return self._send(409, {"error": str(e)})
            return self._send(200, {"item": _public(it)})

        def do_PUT(self):
            self._send(405, {"error": "method not allowed"})

        do_DELETE = do_PATCH = do_PUT

    return Handler


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self):
        # Skip HTTPServer's reverse-DNS getfqdn() lookup, which can stall start-up for
        # tens of seconds on hosts with slow resolvers.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def build_server(cfg, store, host: str | None = None, port: int | None = None) -> ThreadingHTTPServer:
    token = cfg.secret("DASHBOARD_TOKEN")
    if len(token) < 16:
        raise RuntimeError("DASHBOARD_TOKEN must be set (16+ characters) to start the dashboard")
    host = host or cfg.get("dashboard.host", "127.0.0.1")
    port = int(port if port is not None else cfg.get("dashboard.port", 8080))
    return _Server((host, port), make_handler(cfg, store, token))


def serve(cfg, store, host: str | None = None, port: int | None = None) -> int:
    try:
        srv = build_server(cfg, store, host, port)
    except RuntimeError as e:
        print(e)
        return 2
    h, p = srv.server_address[:2]
    print(f"dashboard on http://{h}:{p}/  (Ctrl-C to stop)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0
