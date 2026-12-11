from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request

import pytest

from newsdesk.approval import telegram
from newsdesk.dashboard.app import build_server
from newsdesk.monitoring.log import redact
from newsdesk.monitoring.notify import Notifier

from .conftest import insert

FAKE_TG = "bot" + "1" * 9 + ":" + "x" * 35  # built at runtime: no token-shaped literal in the repo
FAKE_DASH = "dashboard-test-token-" + "z" * 16


def test_redaction():
    secret = "sk-test-" + "a" * 30
    line = (
        f"GET https://api.example/x?api_key={secret}&q=1 Authorization: Bearer abcdefgh12345678 "
        f"https://api.telegram.org/{FAKE_TG}/sendMessage"
    )
    out = redact(line, secrets=[secret])
    assert secret not in out and "abcdefgh12345678" not in out and FAKE_TG not in out


def _cfg_with(cfg, **env):
    cfg.env = dict(env)
    return cfg


def test_telegram_ignores_other_chats(cfg, store):
    cfg = _cfg_with(cfg, TELEGRAM_BOT_TOKEN="", TELEGRAM_CHAT_IDS="1001")
    n = Notifier(cfg)
    it = insert(store, "PENDING_APPROVAL", title="x", headline="Fed Holds Rates", tags=["USD"])
    stranger = {
        "callback_query": {
            "id": "q",
            "data": f"approve:{it['id']}",
            "from": {"username": "eve"},
            "message": {"chat": {"id": 666}},
        }
    }
    assert telegram.handle_update(stranger, store, cfg, n) is None
    assert store.get_item(it["id"])["state"] == "PENDING_APPROVAL"
    cmd = {"message": {"chat": {"id": 666}, "text": f"/approve {it['id']}", "from": {"username": "eve"}}}
    assert telegram.handle_update(cmd, store, cfg, n) is None
    ok = {
        "callback_query": {
            "id": "q",
            "data": f"approve:{it['id']}",
            "from": {"username": "ed"},
            "message": {"chat": {"id": 1001}},
        }
    }
    assert telegram.handle_update(ok, store, cfg, n).startswith("Approved")
    assert store.get_item(it["id"])["state"] == "APPROVED"


def test_dashboard_refuses_to_start_without_token(cfg, store):
    cfg = _cfg_with(cfg)
    with pytest.raises(RuntimeError):
        build_server(cfg, store, port=0)


@pytest.fixture
def dash(cfg, store):
    cfg = _cfg_with(cfg, DASHBOARD_TOKEN=FAKE_DASH)
    srv = build_server(cfg, store, host="127.0.0.1", port=0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", store
    srv.shutdown()
    srv.server_close()


def _req(url, token=None, method="GET", body=None):
    r = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None)
    if token:
        r.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(r, timeout=5) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def test_dashboard_auth_and_actions(dash):
    base, store = dash
    it = insert(store, "PENDING_APPROVAL", title="x", headline="Fed Holds Rates", tags=["USD"])
    assert _req(f"{base}/api/items")[0] == 401
    assert _req(f"{base}/api/items", token="wrong-token")[0] == 401
    code, headers, body = _req(f"{base}/api/items?state=PENDING_APPROVAL", token=FAKE_DASH)
    assert code == 200 and json.loads(body)[0]["id"] == it["id"]
    assert "Access-Control-Allow-Origin" not in headers
    assert _req(f"{base}/api/items/{it['id']}/approve", method="POST", body={})[0] == 401
    assert store.get_item(it["id"])["state"] == "PENDING_APPROVAL"
    assert _req(f"{base}/api/items/{it['id']}/approve", token=FAKE_DASH, method="POST", body={})[0] == 200
    assert store.get_item(it["id"])["state"] == "APPROVED"
    assert _req(f"{base}/api/items/{it['id']}/approve", token=FAKE_DASH, method="POST", body={})[0] == 409
    code, _, body = _req(f"{base}/api/items/{it['id']}", token=FAKE_DASH)
    assert code == 200 and json.loads(body)["decisions"]


def test_dashboard_page_has_no_secrets_and_bad_state_rejected(dash):
    base, _ = dash
    code, _, page = _req(f"{base}/")
    assert code == 200 and FAKE_DASH.encode() not in page
    assert _req(f"{base}/api/items?state=DROP%20TABLE", token=FAKE_DASH)[0] == 400


def test_dashboard_post_enters_pipeline_as_new(dash):
    base, store = dash
    body = {"title": "Example ministry confirms new export controls", "body": "Details.", "region": "US"}
    assert _req(f"{base}/api/post", method="POST", body=body)[0] == 401
    code, _, out = _req(f"{base}/api/post", token=FAKE_DASH, method="POST", body=body)
    assert code == 201
    it = store.get_item(json.loads(out)["id"])
    assert it["state"] == "NEW" and it["source"] == "Manual" and it["meta"]["submitted_by"] == "dashboard"
    assert _req(f"{base}/api/post", token=FAKE_DASH, method="POST", body={"title": "x"})[0] == 400
