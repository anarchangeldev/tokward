"""Output formats for `tok get`/`tok emit`: the token in the shape a consumer expects.

A format is a template. `{token}` is the value, `{username}` the user name, `{meta.KEY}` a
note from the token's `meta`, `{base64:TEXT}` the base64 of TEXT (which may hold the other
fields), `{{` and `}}` literal braces. Built-in formats are templates too; settings.toml
`[formats]` adds named ones. Errors name fields and formats, never a value.
"""

from __future__ import annotations

import base64
import re

PRESETS = {
    "raw": "{token}",
    "bearer": "Bearer {token}",
    "basic": "Basic {base64:{username}:{token}}",
}
NAME_RE = re.compile(r"[a-z0-9_-]+")
_FIELD_RE = re.compile(r"token|username|meta\.[A-Za-z0-9_-]+")


class FormatError(Exception):
    pass


def resolve(fmt: str, custom: dict[str, str]) -> str:
    """The template for `fmt`: a built-in or settings.toml name, or a template itself."""
    if fmt in custom:
        return custom[fmt]
    if fmt in PRESETS:
        return PRESETS[fmt]
    if "{" in fmt:
        check(fmt)
        return fmt
    known = ", ".join(sorted({*PRESETS, *custom}))
    raise FormatError(f"unknown format {fmt!r}; known: {known}, or a template with {{token}}")


def fields_of(template: str) -> set[str]:
    """Every field a template uses (raises FormatError on a syntax error)."""
    found: set[str] = set()
    _walk(template, lambda name: found.add(name) or "")
    return found


def check(template: str) -> None:
    """Raise FormatError unless the template is valid and uses {token}."""
    if "token" not in fields_of(template):
        raise FormatError("a format must contain {token}")


def render(template: str, fields: dict[str, str]) -> str:
    def value(name: str) -> str:
        if name not in fields:
            hint = " (give --username or set meta.username)" if name == "username" else ""
            raise FormatError(f"the format needs {{{name}}}, which this token does not have"
                              + hint)
        return fields[name]
    return _walk(template, value)


def _walk(template: str, field) -> str:
    out: list[str] = []
    i = 0
    while i < len(template):
        c = template[i]
        if template.startswith("{{", i) or template.startswith("}}", i):
            out.append(c)
            i += 2
        elif c == "{":
            end = _closing(template, i)
            inner = template[i + 1:end]
            if inner.startswith("base64:"):
                text = _walk(inner[len("base64:"):], field)
                out.append(base64.b64encode(text.encode()).decode())
            elif _FIELD_RE.fullmatch(inner):
                out.append(field(inner))
            else:
                raise FormatError(f"unknown field {{{inner}}}; fields: {{token}}, {{username}}, "
                                  "{meta.KEY}, {base64:...}")
            i = end + 1
        elif c == "}":
            raise FormatError("unmatched '}' in the format (write }} for a literal brace)")
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _closing(template: str, start: int) -> int:
    depth = 0
    for j in range(start, len(template)):
        if template[j] == "{":
            depth += 1
        elif template[j] == "}":
            depth -= 1
            if depth == 0:
                return j
    raise FormatError("unmatched '{' in the format")
