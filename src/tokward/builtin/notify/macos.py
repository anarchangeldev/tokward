"""notify plugin `macos`: show the notice as a desktop notification."""

from __future__ import annotations

import json
import sys

from tokward.builtin import _contract
from tokward.system import get_system


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] != "send":
        _contract.reply({"message": "unsupported op"}, 2)
    try:
        notice = json.loads(sys.stdin.read())
        title, message = str(notice["title"]), str(notice["message"])
    except (ValueError, KeyError, TypeError):
        _contract.reply({"message": "invalid notice"}, 2)
    try:
        get_system().notify(title, message)
    except Exception:  # noqa: BLE001 -- the text must not leak into the reply
        _contract.reply({"message": "notification failed"}, 2)
    _contract.reply({})


if __name__ == "__main__":
    main()
