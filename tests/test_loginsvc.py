"""The one-shot login service behind `tok login`."""

import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

import pytest

from tokward.loginsvc import Armed, LoginServer

ORIGIN = "https://login.demo.example.com"
PASSWORD = "SECRET_pw_4242_value"
CODE = "c0de-0123456789abcdef-xyz"


@pytest.fixture
def server():
    calls = []

    def start(deadline_in=30.0):
        armed = Armed(token="svc", fingerprint="fp", origin=ORIGIN, code=CODE,
                      username="bot", password=PASSWORD, selectors={"submit": "#go"},
                      deadline=time.monotonic() + deadline_in)
        srv = LoginServer(armed, lambda action, details: calls.append((action, details)))
        t = threading.Thread(target=srv.serve_until_done, daemon=True)
        t.start()
        srv.thread = t
        return srv

    start.calls = calls
    return start


def request(srv, path, *, method="POST", body=None, origin=ORIGIN, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"http://127.0.0.1:{srv.port}/__tok_login/{path}", data=data,
                                 method=method)
    if origin:
        req.add_header("Origin", origin)
    req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, dict(r.headers), r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read().decode()


def test_fill_returns_values_to_armed_origin(server):
    srv = server()
    status, headers, body = request(srv, "fill", body={"code": CODE})
    assert status == 200
    assert json.loads(body) == {"username": "bot", "password": PASSWORD, "user_field": "",
                                "password_field": "", "submit": "#go"}
    assert headers["Access-Control-Allow-Origin"] == ORIGIN
    assert headers["Cache-Control"] == "no-store"
    srv.thread.join(5)
    assert srv.reason == "filled"
    assert ("login", {"origin": ORIGIN, "via": "fetch"}) in server.calls


def test_fill_is_single_use(server):
    srv = server()
    assert request(srv, "fill", body={"code": CODE})[0] == 200
    srv.thread.join(5)
    assert not srv.thread.is_alive()
    with pytest.raises(urllib.error.URLError):
        request(srv, "fill", body={"code": CODE})


def test_fill_wrong_origin_refused(server):
    srv = server()
    status, headers, body = request(srv, "fill", body={"code": CODE}, origin="https://evil.example.net")
    assert status == 403 and json.loads(body) == {"error": "refused: origin"}
    assert "Access-Control-Allow-Origin" not in headers
    assert PASSWORD not in body
    assert ("login-refused", {"origin": "https://evil.example.net", "reason": "origin"}) in server.calls


def test_fill_wrong_code_refused(server):
    srv = server()
    status, _, body = request(srv, "fill", body={"code": "nope"})
    assert status == 403 and json.loads(body) == {"error": "refused: code"}
    assert srv.thread.is_alive()


def test_five_refusals_end_it(server):
    srv = server()
    for _ in range(5):
        assert request(srv, "fill", body={"code": "nope"})[0] == 403
    srv.thread.join(5)
    assert srv.reason == "refused"


def test_expires(server):
    srv = server(deadline_in=0.2)
    srv.thread.join(5)
    assert srv.reason == "expired"
    assert ("login-expired", {"origin": ORIGIN}) in server.calls


def test_probe_204_counts_nothing(server):
    srv = server()
    for _ in range(6):
        status, headers, body = request(srv, "probe")
        assert status == 204 and body == ""
    assert headers["Access-Control-Allow-Origin"] == ORIGIN
    assert srv.thread.is_alive()
    assert server.calls == []


def test_preflight_armed_origin_headers(server):
    srv = server()
    status, headers, _ = request(srv, "fill", method="OPTIONS",
                                 headers={"Access-Control-Request-Method": "POST"})
    assert status == 204
    assert headers["Access-Control-Allow-Origin"] == ORIGIN
    assert headers["Vary"] == "Origin"
    assert headers["Access-Control-Allow-Private-Network"] == "true"
    assert headers["Access-Control-Allow-Methods"] == "POST"
    assert headers["Access-Control-Allow-Headers"] == "content-type"


def test_preflight_foreign_origin_has_no_acao(server):
    srv = server()
    status, headers, _ = request(srv, "fill", method="OPTIONS", origin="https://evil.example.net")
    assert status == 204
    assert not any(h.startswith("Access-Control-Allow") for h in headers)


def test_popup_page_has_no_secret(server):
    srv = server()
    status, headers, body = request(srv, "popup", method="GET", origin=None)
    assert status == 200 and headers["Content-Type"].startswith("text/html")
    assert PASSWORD not in body and CODE not in body and "bot" not in body
    assert "popup-fill" in body


def test_popup_fill_checks_claimed_origin(server):
    srv = server()
    own = f"http://127.0.0.1:{srv.port}"
    status, _, body = request(srv, "popup-fill", body={"code": CODE, "origin": "https://evil.net"},
                              origin=own)
    assert status == 403 and json.loads(body) == {"error": "refused: origin"}
    status, _, body = request(srv, "popup-fill", body={"code": CODE, "origin": ORIGIN},
                              origin="https://evil.net")
    assert status == 403
    status, _, body = request(srv, "popup-fill", body={"code": CODE, "origin": ORIGIN}, origin=own)
    assert status == 200 and json.loads(body)["password"] == PASSWORD
    srv.thread.join(5)
    assert ("login", {"origin": ORIGIN, "via": "popup"}) in server.calls


def test_audit_never_has_value(server):
    srv = server()
    request(srv, "fill", body={"code": "nope"}, origin="https://evil.net")
    request(srv, "fill", body={"code": CODE})
    srv.thread.join(5)
    assert server.calls and PASSWORD not in json.dumps(server.calls)
    assert CODE not in json.dumps(server.calls)


def test_main_prints_port_then_serves(tmp_path):
    config = {"token": "svc", "fingerprint": "fp", "origin": ORIGIN, "code": CODE,
              "username": "bot", "password": PASSWORD, "selectors": {}, "ttl": 30,
              "tok_home": str(tmp_path / "tokhome")}
    proc = subprocess.Popen([sys.executable, "-m", "tokward.loginsvc"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, env={**os.environ})
    proc.stdin.write(json.dumps(config).encode())
    proc.stdin.close()
    port = json.loads(proc.stdout.readline())["port"]
    assert PASSWORD not in " ".join(proc.args)

    class Srv:
        pass

    srv = Srv()
    srv.port = port
    status, _, body = request(srv, "fill", body={"code": CODE})
    assert status == 200, body
    assert json.loads(body)["username"] == "bot"
    assert proc.wait(5) == 0


def test_preflight_from_foreign_origin_is_audited_not_counted(server):
    srv = server()
    for _ in range(6):
        request(srv, "fill", method="OPTIONS", origin="https://evil.example.net")
    assert srv.thread.is_alive()
    assert ("login-refused", {"origin": "https://evil.example.net", "reason": "origin"}) in server.calls


def test_popup_fill_is_single_use(server):
    srv = server()
    own = f"http://127.0.0.1:{srv.port}"
    assert request(srv, "popup-fill", body={"code": CODE, "origin": ORIGIN}, origin=own)[0] == 200
    srv.thread.join(5)
    with pytest.raises(urllib.error.URLError):
        request(srv, "popup-fill", body={"code": CODE, "origin": ORIGIN}, origin=own)


def test_start_does_not_look_up_the_host_name(server, monkeypatch):
    """HTTPServer asks DNS for its own name when it binds; on a Mac with slow DNS that takes
    longer than the CLI waits for the service."""
    def lookup(*_):
        raise AssertionError("the service looked up its host name")

    monkeypatch.setattr("socket.getfqdn", lookup)
    srv = server()
    assert request(srv, "fill", body={"code": CODE})[0] == 200
