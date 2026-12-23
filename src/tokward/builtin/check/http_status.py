"""check plugin `http-status`: call a URL with the token and judge by the status code.

Exit 0 = status in ok_status, 1 = status in invalid_status, 2 = anything else (other status,
network error): a dead VPN must never look like an invalid token. Messages are built from
status codes and fixed strings only, never from server or library text.
"""

from __future__ import annotations

import sys
import urllib.error
import urllib.request

from tokward.builtin import _contract


def _codes(text: str) -> set[int]:
    return {int(p) for p in text.replace(" ", "").split(",") if p.isdigit()}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect: it would forward the token header to another host."""

    def redirect_request(self, *args, **kwargs):
        return None


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] != "check":
        _contract.reply({"message": "unsupported op"}, 2)
    url = _contract.arg("url")
    if not url:
        _contract.reply({"message": "missing argument: url"}, 2)
    method = _contract.arg("method", "GET")
    header = _contract.arg("header", "Authorization: Bearer {token}")
    ok = _codes(_contract.arg("ok_status", "200") or "")
    invalid = _codes(_contract.arg("invalid_status", "401,403") or "")
    token = _contract.read_value().rstrip("\n")
    name, sep, template = header.partition(":")
    try:
        if not sep:
            raise ValueError("header")
        req = urllib.request.Request(
            url, method=method, headers={name.strip(): template.strip().replace("{token}", token)})
        opener = urllib.request.build_opener(_NoRedirect)
        try:
            with opener.open(req, timeout=20) as resp:
                code = resp.status
        except urllib.error.HTTPError as e:
            code = e.code
    except ValueError:
        _contract.reply({"message": "invalid url or header"}, 2)
    except (urllib.error.URLError, OSError):
        _contract.reply({"message": "request failed"}, 2)
    if code in ok:
        _contract.reply({"valid": True, "message": f"HTTP {code}"})
    if code in invalid:
        _contract.reply({"valid": False, "message": f"HTTP {code}"}, 1)
    _contract.reply({"message": f"unexpected HTTP {code}"}, 2)


if __name__ == "__main__":
    main()
