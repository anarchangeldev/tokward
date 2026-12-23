"""expose plugin `file-ref` (live): a file or script that reads <name>.tkn directly.

Arguments: `path` (`~` expanded) and an optional `note`. Nothing is written anywhere; the
record only keeps the consumer on the map of places that use the token.

status  missing when `path` does not exist, or when it is a text file (no NUL byte in the
        first 8 KiB) that mentions neither the token name (as a whole word) nor the path of
        its .tkn file;
        otherwise ok. apply answers the same; remove has nothing to undo.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from tokward.builtin import _contract
from tokward.builtin._words import names

_SNIFF = 8192
_MAX_SCAN = 4 * 1024 * 1024


def _fail(message: str, code: int = 2):
    _contract.reply({"state": "unknown", "message": message}, code)


def main() -> None:
    op = sys.argv[1] if len(sys.argv) > 1 else ""
    if op == "describe":
        _contract.reply({"kind": "live"})
    if op not in ("apply", "status", "remove"):
        _fail("unsupported op")
    raw, name = _contract.arg("path"), os.environ.get("TOK_NAME", "")
    if not raw or not name:
        _fail("missing argument: path is required")
    if op == "remove":
        _contract.reply({"state": "ok", "message": "nothing to remove"})
    path = Path(raw).expanduser()
    note = _contract.arg("note")
    suffix = f" ({note})" if note else ""
    if not path.exists():
        _contract.reply({"state": "missing", "message": f"{path} does not exist"}, 1)
    if path.is_file():
        try:
            with path.open("rb") as f:
                data = f.read(_MAX_SCAN)
        except OSError as e:
            _fail(f"cannot read {path}: {e.strerror or type(e).__name__}")
        if b"\0" not in data[:_SNIFF]:
            tkn = str(_contract.home().token_file(name))
            text = data.decode("utf-8", errors="replace")
            if not names(text, name) and tkn not in text:
                _contract.reply({"state": "missing",
                                 "message": f"{path} does not mention {name} or {tkn}"}, 1)
    _contract.reply({"state": "ok", "message": f"{path}{suffix}"})


if __name__ == "__main__":
    main()
