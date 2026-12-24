"""Process-wide registry of secret values to scrub from any text we emit."""

from __future__ import annotations

import re
from collections.abc import Collection, Iterator
from contextlib import contextmanager

_secrets: set[str] = set()


def register(value: str) -> None:
    if value:
        _secrets.add(value)


def redact(text: str, names: Collection[str] = ()) -> str:
    """`names`: token names to leave whole. A value that is also a word in one would be given
    away by a mask inside the name."""
    for secret in sorted(_secrets, key=len, reverse=True):
        if secret not in text:
            continue
        whole = sorted((n for n in names if secret in n), key=len, reverse=True)
        if not whole:
            text = text.replace(secret, "***")
            continue
        parts = re.split("(" + "|".join(map(re.escape, whole)) + ")", text)
        parts[::2] = [part.replace(secret, "***") for part in parts[::2]]
        text = "".join(parts)
    return text


@contextmanager
def scoped() -> Iterator[None]:
    """Forget the values registered inside, for a command that reads many and prints none:
    masking a value that is also a word in a token's name would give that value away. All
    text that may hold a value must be redacted before the block ends."""
    before = set(_secrets)
    try:
        yield
    finally:
        _secrets.intersection_update(before)


def clear() -> None:
    _secrets.clear()
