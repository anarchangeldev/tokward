"""Process-wide registry of secret values to scrub from any text we emit."""

from __future__ import annotations

_secrets: set[str] = set()


def register(value: str) -> None:
    if value:
        _secrets.add(value)


def redact(text: str) -> str:
    for secret in sorted(_secrets, key=len, reverse=True):
        text = text.replace(secret, "***")
    return text


def clear() -> None:
    _secrets.clear()
