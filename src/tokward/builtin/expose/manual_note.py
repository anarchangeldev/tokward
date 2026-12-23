"""expose plugin `manual-note` (manual): a place tok cannot reach, described by `where`.

apply / status  ok when the recorded confirmation is for the active version
                (recorded.fingerprint == TOK_FINGERPRINT), else unknown. A rotation changes
                the fingerprint, so every manual place becomes unknown on its own.
confirm         recorded = {"fingerprint", "by": TOK_ACTOR, "at": UTC ISO time}.
remove          nothing to undo.
"""

from __future__ import annotations

import os
import sys
from datetime import UTC, datetime

from tokward.builtin import _contract


def _fail(message: str, code: int = 2):
    _contract.reply({"state": "unknown", "message": message}, code)


def main() -> None:
    op = sys.argv[1] if len(sys.argv) > 1 else ""
    if op == "describe":
        _contract.reply({"kind": "manual"})
    if op not in ("apply", "status", "confirm", "remove"):
        _fail("unsupported op")
    where = _contract.arg("where")
    if not where:
        _fail("missing argument: where is required")
    fp = os.environ.get("TOK_FINGERPRINT", "")
    if op == "remove":
        _contract.reply({"state": "ok", "message": f"{where}: no longer tracked"})
    if op == "confirm":
        if not fp:
            _fail("the token has no active value to confirm")
        _contract.reply({"state": "ok", "message": f"{where}: confirmed",
                         "recorded": {"fingerprint": fp,
                                      "by": os.environ.get("TOK_ACTOR", ""),
                                      "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}})
    recorded = _contract.recorded()
    if fp and recorded.get("fingerprint") == fp:
        _contract.reply({"state": "ok", "message": f"{where}: confirmed {recorded.get('at', '')} "
                                                   f"by {recorded.get('by') or '?'}".rstrip()})
    # apply cannot reach a manual place: answering unknown is not a failure (exit 0).
    _contract.reply({"state": "unknown", "message": f"{where}: not confirmed for this version"},
                    0 if op == "apply" else 1)


if __name__ == "__main__":
    main()
