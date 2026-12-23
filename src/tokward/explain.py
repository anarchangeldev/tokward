"""`tok explain`: concept topics (data/explain/*.md), manifest and settings fields and
built-in plugins (schema.py), looked up by one name."""

from __future__ import annotations

import difflib
import textwrap
from pathlib import Path

from tokward import schema

_DIR = Path(__file__).with_name("data") / "explain"
_WIDTH = 88

# Topic -> what is listed under it: field prefix or plugin type.
_LISTS = {"token": "token", "manifest": "token", "settings": "settings", "expose": "expose",
          "check": "check", "notify": "notify", "rotation": "rotate", "plugins": ""}


class UnknownEntry(Exception):
    pass


def topics() -> dict[str, str]:
    """Topic name -> its one-line title (the first heading, after the dash)."""
    out = {}
    for path in sorted(_DIR.glob("*.md")):
        if path.name != "overview.md":
            title = path.read_text(encoding="utf-8").splitlines()[0].lstrip("# ")
            out[path.name[:-3]] = title.split(" — ", 1)[-1]
    return out


def entries() -> list[str]:
    """Every name `explain` accepts."""
    return [*topics(), *(f"token.{k}" for k in schema.TOKEN_FIELDS),
            *(f"settings.{k}" for k in schema.SETTINGS_FIELDS), *schema.PLUGINS]


def explain(name: str | None) -> str:
    if not name:
        return _topic("overview") + "\nTopics:\n" + _rows(topics()) + "\n"
    name = name.strip().lower()
    if name in topics():
        return _topic(name) + _listing(_LISTS.get(name))
    kind, _, key = name.partition(".")
    if kind == "token" and key in schema.TOKEN_FIELDS:
        return _field(name, schema.TOKEN_FIELDS[key])
    if kind == "settings" and key in schema.SETTINGS_FIELDS:
        return _field(name, schema.SETTINGS_FIELDS[key])
    if name in schema.PLUGINS:
        return _plugin(name, schema.PLUGINS[name])
    close = difflib.get_close_matches(name, entries(), n=3, cutoff=0.6)
    hint = f"; did you mean {', '.join(close)}?" if close else "; see 'tok explain'"
    raise UnknownEntry(f"nothing to explain under {name!r}{hint}")


def _topic(name: str) -> str:
    return (_DIR / f"{name}.md").read_text(encoding="utf-8")


def _rows(items: dict[str, str]) -> str:
    width = max(map(len, items)) + 2
    return "\n".join(f"  {k:<{width}}{v}" for k, v in items.items())


def _listing(what: str | None) -> str:
    if what is None:
        return ""
    if what in ("token", "settings"):
        fields = schema.TOKEN_FIELDS if what == "token" else schema.SETTINGS_FIELDS
        items = {f"{what}.{k}": _short(f.meaning) for k, f in fields.items()}
        return "\nFields (tok explain NAME):\n" + _rows(items) + "\n"
    items = {k: _short(p.summary) for k, p in schema.PLUGINS.items()
             if not what or k.startswith(what + ".")}
    return "\nBuilt-in plugins (tok explain NAME):\n" + _rows(items) + "\n"


def _short(text: str) -> str:
    """First sentence, cut to fit one row of a listing."""
    return textwrap.shorten(text.split(". ")[0].rstrip("."), 60, placeholder="…")


def _wrap(text: str) -> str:
    return textwrap.fill(text, _WIDTH)


def _field(name: str, f: schema.Field) -> str:
    return (f"{name} — {f.type}, default {f.default}\n\n{_wrap(f.meaning)}\n\n"
            f"{_wrap('Change: ' + f.change)}\n")


def _plugin(name: str, p: schema.Plugin) -> str:
    kind = f"{p.kind} expose" if name.startswith("expose.") else f"{p.kind} plugin"
    out = f"{name} — {kind}\n\n{_wrap(p.summary)}\n"
    if p.args:
        width = max(map(len, p.args)) + 2
        out += "\nArguments:\n" + "\n".join(f"  {k:<{width}}{v}" for k, v in p.args.items())
        out += "\n"
    if p.example:
        out += "\nExample:\n" + "\n".join(f"  {line}" for line in p.example.splitlines()) + "\n"
    return out
