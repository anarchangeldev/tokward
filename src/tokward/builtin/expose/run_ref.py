"""expose plugin `run-ref` (live): a file that asks tok for the token:
`tok run`, `tok get` or `tok emit` (a script, a config's command, an app).

Arguments: `path` (`~` expanded), an optional `pattern` (literal text that must be in the
file) and an optional `note`. Nothing is written anywhere and the token stays sealed; the
record keeps the consumer on the map of places that use the token.

status  missing when `path` does not exist, is a directory, or (a text file) no longer
        contains `pattern`, or without one no longer names the token as a whole word;
        unknown (exit 2) for a binary file or a read error; otherwise ok. apply answers the
        same; remove has nothing to undo.
"""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

from tokward.builtin import _contract
from tokward.builtin._words import names

_SNIFF = 8192
_MAX_SCAN = 4 * 1024 * 1024


def _fail(message: str, code: int = 2):
    _contract.reply({"state": "unknown", "message": message}, code)


def _missing(message: str):
    _contract.reply({"state": "missing", "message": message}, 1)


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
    pattern, note = _contract.arg("pattern"), _contract.arg("note")
    try:
        st = path.stat()
    except (FileNotFoundError, NotADirectoryError):
        _missing(f"{path} does not exist")
    except OSError as e:  # e.g. a directory on the way that we may not search
        _fail(f"cannot check {path}: {e.strerror or type(e).__name__}")
    if stat.S_ISDIR(st.st_mode):
        _missing(f"{path} is a directory; run-ref needs a file")
    try:
        with path.open("rb") as f:
            data = f.read(_MAX_SCAN)
    except OSError as e:
        _fail(f"cannot read {path}: {e.strerror or type(e).__name__}")
    if b"\0" in data[:_SNIFF]:
        _fail("cannot check a binary file")
    text = data.decode("utf-8", errors="replace")
    if pattern:
        if pattern not in text:
            _missing(f"{path} no longer contains '{pattern}'")
    elif not names(text, name):
        _missing(f"{path} no longer names {name}")
    _contract.reply({"state": "ok", "message": f"{path} ({note})" if note else str(path)})


if __name__ == "__main__":
    main()
