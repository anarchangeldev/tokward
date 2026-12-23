"""expose plugin `web-login` (live): a login page an agent signs in to with `tok login`.

The value is read from the vault at login time and never copied, so there is nothing to
apply or remove. status/apply  ok when `url` is a valid pattern, else unknown with why.
"""

from __future__ import annotations

import sys

from tokward.builtin import _contract
from tokward.login import PatternError, parse_pattern


def main() -> None:
    op = sys.argv[1] if len(sys.argv) > 1 else ""
    if op == "describe":
        _contract.reply({"kind": "live"})
    if op not in ("apply", "status", "remove"):
        _contract.reply({"state": "unknown", "message": "unsupported op"}, 2)
    url = _contract.arg("url") or ""
    if op == "remove":
        _contract.reply({"state": "ok", "message": f"{url}: no longer a login page"})
    try:
        parse_pattern(url)
    except PatternError as e:
        _contract.reply({"state": "unknown", "message": f"url {url!r}: {e}"},
                        0 if op == "apply" else 1)
    _contract.reply({"state": "ok", "message": f"login page {url}"})


if __name__ == "__main__":
    main()
