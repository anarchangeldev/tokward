"""The one-shot local service behind `tok login`.

Runs as `python -m tokward.loginsvc`: reads its config, value included, as one JSON object on
stdin, binds 127.0.0.1 on a free port, prints {"port": N} and serves until the first fill,
the deadline, or MAX_REFUSALS refused requests. It answers only the armed origin.
"""

from __future__ import annotations

import hmac
import json
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer

PREFIX = "/__tok_login/"
MAX_REFUSALS = 5
SELECTOR_KEYS = ("user_field", "password_field", "submit")

# The popup page holds no value and no code: it gets the code from its opener by postMessage,
# asks /popup-fill (same origin) with the opener's origin as the browser reports it, and posts
# the answer back to exactly that origin.
POPUP = """<!doctype html><meta charset="utf-8"><title>tok login</title><p>tok login</p><script>
window.addEventListener("message", async (e) => {
  if (!e.data || typeof e.data.tokLoginCode !== "string") return;
  let answer;
  try {
    const r = await fetch("/__tok_login/popup-fill", {method: "POST",
      headers: {"content-type": "application/json"},
      body: JSON.stringify({code: e.data.tokLoginCode, origin: e.origin})});
    answer = await r.json();
  } catch (err) { answer = {error: "unreachable"}; }
  e.source.postMessage({tokLogin: answer}, e.origin);
  setTimeout(() => window.close(), 100);
});
if (window.opener) window.opener.postMessage({tokLoginReady: true}, "*");
</script>"""


@dataclass
class Armed:
    token: str
    fingerprint: str
    origin: str
    code: str
    username: str
    password: str
    selectors: dict[str, str] = field(default_factory=dict)
    deadline: float = 0.0  # time.monotonic()


class _Handler(BaseHTTPRequestHandler):
    server: LoginServer

    def log_message(self, *args) -> None:  # no request log on stderr
        pass

    def _send(self, status: int, body: dict | str | None = None, *, cors: bool = True,
              content_type: str = "application/json") -> None:
        data = b""
        if isinstance(body, dict):
            data = json.dumps(body).encode()
        elif isinstance(body, str):
            data = body.encode()
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        request_origin = self.headers.get("Origin")
        if cors and request_origin == self.server.armed.origin:
            self.send_header("Access-Control-Allow-Origin", request_origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Private-Network", "true")
            self.send_header("Access-Control-Allow-Methods", "POST")
            self.send_header("Access-Control-Allow-Headers", "content-type")
        if data:
            self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _path(self) -> str | None:
        path = self.path.split("?", 1)[0]
        return path[len(PREFIX):] if path.startswith(PREFIX) else None

    def do_OPTIONS(self) -> None:
        request_origin = self.headers.get("Origin")
        if request_origin and request_origin != self.server.armed.origin:
            self.server.note_foreign_preflight(request_origin)
        self._send(204)

    def do_GET(self) -> None:
        if self._path() == "popup":
            self._send(200, POPUP, cors=False, content_type="text/html; charset=utf-8")
        else:
            self._send(404, {"error": "not found"}, cors=False)

    def do_POST(self) -> None:
        name = self._path()
        if name == "probe":
            self._send(204)
            return
        if name not in ("fill", "popup-fill"):
            self._send(404, {"error": "not found"}, cors=False)
            return
        try:
            length = min(int(self.headers.get("Content-Length") or 0), 4096)
            body = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            body = {}
        if not isinstance(body, dict):
            body = {}
        if name == "fill":
            claimed, via = self.headers.get("Origin") or "", "fetch"
            caller_ok = True
        else:  # the popup page asks for its opener; only the popup itself may ask
            claimed, via = str(body.get("origin") or ""), "popup"
            caller_ok = self.headers.get("Origin") == self.server.own_origin
        answer = self.server.answer(str(body.get("code") or ""), claimed, caller_ok, via)
        if "error" in answer:
            self._send(403, answer, cors=name == "fill")
        else:
            self._send(200, answer, cors=name == "fill")


class LoginServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, armed: Armed, audit: Callable[[str, dict], None], port: int = 0):
        super().__init__(("127.0.0.1", port), _Handler)
        self.armed = armed
        self.audit = audit
        self.port: int = self.server_address[1]
        self.own_origin = f"http://127.0.0.1:{self.port}"
        self.done = threading.Event()
        self.reason = ""
        self._lock = threading.Lock()
        self._refusals = 0

    def server_bind(self) -> None:
        """Bind without HTTPServer's DNS lookup of the host name: nothing here uses the name,
        and on a Mac with slow DNS the lookup outlasts the start timeout and the deadline."""
        TCPServer.server_bind(self)
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]

    def _finish(self, reason: str) -> None:
        """Under the lock: the first reason wins."""
        if not self.done.is_set():
            self.reason = reason
            self.done.set()

    def answer(self, code: str, claimed: str, caller_ok: bool, via: str) -> dict:
        with self._lock:
            if self.done.is_set():
                return {"error": f"refused: {'used' if self.reason == 'filled' else 'expired'}"}
            if time.monotonic() >= self.armed.deadline:
                self._expire()
                return {"error": "refused: expired"}
            if not hmac.compare_digest(code.encode(), self.armed.code.encode()):
                reason = "code"
            elif not caller_ok or claimed != self.armed.origin:
                reason = "origin"
            else:
                self.audit("login", {"origin": self.armed.origin, "via": via})
                self._finish("filled")
                a = self.armed
                return {"username": a.username, "password": a.password,
                        **{k: a.selectors.get(k, "") for k in SELECTOR_KEYS}}
            self._refusals += 1
            self.audit("login-refused", {"origin": claimed, "reason": reason})
            if self._refusals >= MAX_REFUSALS:
                self._finish("refused")
            return {"error": f"refused: {reason}"}

    def note_foreign_preflight(self, request_origin: str) -> None:
        """A browser stops a wrong-origin fill at the preflight, before any POST: audit it,
        but do not count it (preflights are cheap to repeat and carry no code)."""
        with self._lock:
            if not self.done.is_set():
                self.audit("login-refused", {"origin": request_origin, "reason": "origin"})

    def _expire(self) -> None:
        if not self.done.is_set():
            self.audit("login-expired", {"origin": self.armed.origin})
            self._finish("expired")

    def serve_until_done(self) -> str:
        """Serve until a fill, the deadline or too many refusals; return why it ended."""
        def on_deadline() -> None:
            with self._lock:
                self._expire()

        timer = threading.Timer(max(0.0, self.armed.deadline - time.monotonic()), on_deadline)
        timer.daemon = True
        timer.start()
        loop = threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.1},
                                daemon=True)
        loop.start()
        self.done.wait()
        time.sleep(0.2)  # let the answer that ended it reach the browser
        self.shutdown()
        self.server_close()
        timer.cancel()
        return self.reason


def main() -> None:
    from tokward.audit import AuditLog
    from tokward.paths import TokHome

    config = json.loads(sys.stdin.read())
    audit_log = AuditLog(TokHome(Path(config["tok_home"])).audit_log)
    token, fp = config["token"], config["fingerprint"]
    armed = Armed(token=token, fingerprint=fp, origin=config["origin"], code=config["code"],
                  username=config["username"], password=config["password"],
                  selectors=config.get("selectors") or {},
                  deadline=time.monotonic() + float(config["ttl"]))
    del config

    def audit(action: str, details: dict) -> None:
        audit_log.append(action, token=token, fingerprint=fp,
                         result="ok" if action == "login" else "refused", details=details)

    server = LoginServer(armed, audit)
    sys.stdout.write(json.dumps({"port": server.port}) + "\n")
    sys.stdout.flush()
    sys.stdout.close()
    server.serve_until_done()


if __name__ == "__main__":
    main()
