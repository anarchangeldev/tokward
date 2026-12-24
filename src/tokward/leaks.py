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
    unreadable: list[str]  # tokens whose value could not be read
    short: int  # values below MIN_LENGTH, which nothing looks for


def known_values(ctx: Ctx, names: Iterable[str]) -> Values:
    """Every active and archived value (registered for redaction by storage)."""
    active, archived, unreadable = [], [], []
    short = 0
    seen: set[str] = set()
    for name in names:
        try:
            current = ctx.storage.read(name) if ctx.storage.exists(name) else None
            old = [ctx.storage.read_version(name, e.id) for e in ctx.storage.versions(name)]
        except Exception:  # noqa: BLE001 -- a locked vault or a damaged file; the caller tells
            unreadable.append(name)
            continue
        for value, is_old in [(current, False), *((v, True) for v in old)]:
            if value is None or value in seen:
                continue
            seen.add(value)
            if forms := _forms(value):
                (archived if is_old else active).append(Known(name, is_old, forms))
            else:
                short += 1
    return Values(active + archived, unreadable, short)


def in_home(ctx: Ctx, known: list[Known]) -> list[tuple[Path, Known]]:
    """Files of the tok home outside vault/ (the only place for values) that hold one."""
    found = []
    for path in sorted(ctx.home.root.rglob("*")):
        if path.is_symlink() or not path.is_file() or ctx.home.vault_dir in path.parents:
            continue
        data = path.read_bytes()
        found += [(path, k) for k in known if k.within(data, ctx.manifest.tokens)]
    return found
