"""Delayed clipboard clearing for `tok copy`.

`schedule_clear` starts a detached `python -m tokward.clipboard FP DELAY KIND` that sleeps and
then empties the clipboard, but only if it still holds the value with fingerprint FP (keyed for
a password: the helper reads the key from the same TOK_HOME). Only the fingerprint crosses the
process boundary, never the value. All platform access goes through
`tokward.system.get_system()`.
"""

from __future__ import annotations

import math
import os
import subprocess
import sys
import time

from tokward.paths import TokHome
from tokward.system import get_system
from tokward.values import fingerprint_for

DEFAULT_DELAY = 30.0


def clear_delay(default: float = DEFAULT_DELAY) -> float:
    """Seconds until the clipboard is cleared: TOK_CLIP_DELAY (tests), else `default`
    (settings.toml `clipboard_clear_seconds`)."""
    try:
        delay = float(os.environ.get("TOK_CLIP_DELAY", default))
    except ValueError:
        return default
    return max(0.0, delay) if math.isfinite(delay) else default


def schedule_clear(fp: str, delay: float, kind: str = "token") -> None:
    # -I and cwd="/": neither the current directory nor PYTHONPATH may shadow tokward.
    subprocess.Popen([sys.executable, "-I", "-m", "tokward.clipboard", fp, str(delay), kind],
                     cwd="/", start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def clear_if_unchanged(fp: str, kind: str = "token") -> bool:
    system = get_system()
    pasted = system.clipboard_paste()
    # Only a token is stored trimmed; a password may begin or end with spaces.
    pasted = pasted.strip() if kind == "token" else pasted
    if fingerprint_for(TokHome.from_env(), kind, pasted) != fp:
        return False
    system.clipboard_copy("")
    return True


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 3):
        return 2
    fp, delay, kind = (*argv, "token") if len(argv) == 2 else argv
    try:
        time.sleep(max(0.0, float(delay)))
        clear_if_unchanged(fp, kind)
    except Exception:  # noqa: BLE001 -- detached helper: nobody to report to
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
