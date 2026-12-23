"""The token name as a whole word: no [A-Za-z0-9_] right next to it, and no hyphen that
joins it to one (`svc-other`, `my-svc`); a hyphen of `${X:-svc}` does not join.

Shared by the file-ref and run-ref expose plugins and by tok rename, so `svc` does not
match inside `svc-other` or `my_svc`. Stdlib only (plugins import it)."""

from __future__ import annotations

import re


def _word(name: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![A-Za-z0-9_])(?<![A-Za-z0-9_]-){re.escape(name)}"
                      r"(?![A-Za-z0-9_])(?!-[A-Za-z0-9_])")


def names(text: str, name: str) -> bool:
    """True when `text` contains `name` as a whole word (case-sensitive)."""
    return _word(name).search(text) is not None


def replace_name(text: str, old: str, new: str) -> str:
    """`text` with every whole-word `old` replaced by `new`."""
    return _word(old).sub(lambda _: new, text)
