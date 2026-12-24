"""Process-wide registry of secret values to scrub from any text we emit."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

_secrets: set[str] = set()


def register(value: str) -> None:
    if value:
        _secrets.add(value)


def redact(text: str) -> str:
    for secret in sorted(_secrets, key=len, reverse=True):
        text = text.replace(secret, "***")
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
