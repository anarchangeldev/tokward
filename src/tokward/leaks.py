"""Finding known token values in files, without ever repeating one."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from tokward.context import Ctx

MIN_LENGTH = 8  # a shorter value would be found in half of all files by chance
_MIN_KEY_LINE = 32  # of a multi-line value (an SSH key), only long lines tell anything


@dataclass(frozen=True)
class Known:
    token: str
    old: bool  # an archived value, not the one in use
    forms: tuple[bytes, ...]  # any of them in a file means the value is there
    key: bool = False  # a multi-line value, found by single lines of it
    tokens: frozenset[str] = frozenset()  # every token with this value

    def within(self, data: bytes, names: Iterable[str] = ()) -> bool:
        """`names`: token names that do not count (a password may be a word in one)."""
        for form in self.forms:
            if form not in data:
                continue
            for name in names:
                if form in (raw := name.encode()):
                    data = data.replace(raw, b"")
            if form in data:
                return True
        return False


def _forms(value: str) -> tuple[bytes, ...]:
    """The value as it may stand in a file: raw or JSON-escaped; a multi-line one by its
    long lines (a config may hold it re-wrapped or with other line ends)."""
    lines = value.splitlines()
    if len(lines) > 1:
        parts = [ln.strip() for ln in lines if len(ln.strip()) >= _MIN_KEY_LINE
                 and not ln.startswith("-----")]
        # The first lines of an SSH key are its public header: shared by its .pub file.
        parts = parts[-2:]
    else:
        parts = [value] if len(value) >= MIN_LENGTH else []
    out = dict.fromkeys(parts)
    for part in parts:
        out[json.dumps(part)[1:-1]] = None
        out[json.dumps(part, ensure_ascii=False)[1:-1]] = None
    return tuple(form.encode() for form in out)


@dataclass
class Values:
    known: list[Known]  # the active ones first
    unreadable: list[str]  # tokens with a value that could not be read
    short: int  # values below MIN_LENGTH, which nothing looks for


def known_values(ctx: Ctx, names: Iterable[str]) -> Values:
    """Every active and archived value (registered for redaction by storage)."""
    unreadable: list[str] = []
    owners: dict[str, list[tuple[bool, str]]] = {}
    for name in names:
        values, damaged = ctx.storage.every_value(name)
        if damaged:
            unreadable.append(name)
        for value, archived in values:
            owners.setdefault(value, []).append((archived, name))
    known, short = [], 0
    for value, uses in owners.items():
        old, name = min(uses, key=lambda use: use[0])  # in use somewhere: that one is named
        if forms := _forms(value):
            known.append(Known(name, old, forms, len(value.splitlines()) > 1,
                               frozenset(n for _, n in uses)))
        else:
            short += 1
    return Values(sorted(known, key=lambda k: k.old), unreadable, short)


def in_home(ctx: Ctx, known: list[Known]) -> tuple[list[tuple[Path, Known]], list[Path]]:
    """Files of the tok home outside vault/ (the only place for values) that hold one, and
    those that could not be read."""
    found, unreadable = [], []
    for path in sorted(ctx.home.root.rglob("*")):
        if path.is_symlink() or not path.is_file() or ctx.home.vault_dir in path.parents:
            continue
        try:
            data = path.read_bytes()
        except OSError:
            unreadable.append(path)
            continue
        found += [(path, k) for k in known if k.within(data, ctx.manifest.tokens)]
    return found, unreadable
