"""Signing an agent in to a web page: `web-login` URL patterns, picking the expose for a
login page, and the browser snippet.

A pattern is `scheme://host[:port][/path-prefix]`. `*` stands for one whole DNS label and may
not be in the last two labels; the path is a prefix on whole segments.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from importlib import resources
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from tokward.manifest import Manifest

PLUGIN = "web-login"
SELECTOR_ARGS = ("user_field", "password_field", "submit")
_DEFAULT_PORTS = {"https": 443, "http": 80}
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "[::1]")
_WILD = "tok-wildcard-label"
# Python's idna codec (IDNA 2003) maps these; browsers (UTS 46) keep them: another domain.
_IDNA_DEVIATIONS = ("ß", "ς", "\u200c", "\u200d")


class PatternError(ValueError):
    pass


def _host(raw: str) -> str:
    host = raw.rstrip(".").lower()
    if host.startswith("["):
        return host
    try:
        return host.encode("idna").decode("ascii")
    except UnicodeError:
        raise PatternError(f"invalid host: {raw}") from None


def _split(url: str) -> tuple[str, str, int, str]:
    """scheme, IDNA host (lowercase, `[...]` kept for IPv6), port, path of a URL."""
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        raise PatternError(f"invalid URL: {url}") from None
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS or not parts.hostname:
        raise PatternError(f"not an http(s) URL: {url}")
    if parts.username is not None or parts.password is not None:
        raise PatternError(f"a URL with user@ is not allowed: {url}")
    netloc_host = parts.netloc.rsplit("@", 1)[-1]
    raw_host = netloc_host.split("]")[0] + "]" if netloc_host.startswith("[") else parts.hostname
    return scheme, _host(raw_host), port or _DEFAULT_PORTS[scheme], parts.path


def _segments(path: str) -> tuple[str, ...]:
    return tuple(s for s in path.split("/") if s)


def origin(url: str) -> str:
    """`scheme://host[:port]`, lowercase IDNA host, default port omitted."""
    scheme, host, port, _ = _split(url)
    return f"{scheme}://{host}" + ("" if port == _DEFAULT_PORTS[scheme] else f":{port}")


@dataclass(frozen=True)
class Pattern:
    scheme: str
    labels: tuple[str, ...]
    port: int
    path: str  # no trailing "/", "" = any path

    def matches(self, url: str) -> bool:
        try:
            scheme, host, port, path = _split(url)
        except PatternError:
            return False
        labels = tuple(host.split("."))
        if scheme != self.scheme or port != self.port or len(labels) != len(self.labels):
            return False
        if any(p != "*" and p != h for p, h in zip(self.labels, labels)):
            return False
        want = _segments(self.path)
        return _segments(path)[:len(want)] == want


def parse_pattern(raw: str) -> Pattern:
    """Parse a web-login `url` pattern; PatternError says what is wrong."""
    if "*" in raw.split("://", 1)[0]:
        raise PatternError("no * in the scheme")
    host_part = raw.split("://", 1)[-1].split("/", 1)[0]
    if any(c in host_part for c in _IDNA_DEVIATIONS):
        raise PatternError("the host has a character browsers encode differently (ß, ς, "
                           "zero-width joiners): write it in its xn-- form")
    # `*` is not a valid host character: parse with a placeholder label, then put it back.
    scheme, host, port, path = _split(raw.replace("*", _WILD))
    if _WILD in path:
        raise PatternError("no * in the path")
    labels = tuple("*" if lab == _WILD else lab for lab in host.split("."))
    if any(_WILD in lab for lab in labels):
        raise PatternError("* must be a whole label, e.g. login.*.example.com")
    if "*" in labels[-2:]:
        raise PatternError("* may not be in the last two labels of the host")
    if scheme == "http" and host not in _LOCAL_HOSTS:
        raise PatternError("only https, or http for localhost, 127.0.0.1 and [::1]")
    return Pattern(scheme, labels, port, "/".join(("",) + _segments(path)))


def render_snippet(port: int, code: str, path: str) -> str:
    """The browser snippet as one line, armed for PORT, CODE and the expose's PATH prefix."""
    text = resources.files("tokward.data").joinpath("login_snippet.js").read_text()
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    one_line = " ".join(line.strip() for line in text.splitlines() if line.strip())
    return (one_line.replace("__TOK_PORT__", str(int(port)))
            .replace("__TOK_CODE__", json.dumps(code))
            .replace("__TOK_PATH__", json.dumps(path)))


@dataclass(frozen=True)
class Target:
    token: str
    index: int  # 0-based into the token's exposes
    pattern: Pattern
    username: str
    selectors: dict[str, str] = field(default_factory=dict)


def pick(manifest: Manifest, url: str, name: str | None) -> Target:
    """The one web-login expose whose pattern matches URL (only NAME's when given)."""
    found: list[tuple[str, int, Pattern]] = []
    for token, spec in manifest.tokens.items():
        if name is not None and token != name:
            continue
        for i, ref in enumerate(spec.expose):
            if ref.plugin != PLUGIN:
                continue
            try:
                pattern = parse_pattern(str(ref.args.get("url", "")))
            except PatternError:
                continue
            if pattern.matches(url):
                found.append((token, i, pattern))
    if not found:
        who = name or "NAME"
        raise PatternError(f"no web-login expose matches {origin(url)}; add one with "
                           f"'tok expose add {who} web-login url=...'")
    if len(found) > 1:
        listed = ", ".join(f"{t} #{i + 1}" for t, i, _ in found)
        raise PatternError(f"several web-login exposes match ({listed}); narrow a pattern")
    token, index, pattern = found[0]
    spec = manifest.tokens[token]
    args = spec.expose[index].args
    username = str(args.get("username") or spec.meta.get("username") or "")
    if not username:
        raise PatternError(f"no username for {token}: 'tok edit {token} meta.username=...' "
                           f"or a username= argument on the expose")
    selectors = {k: str(args[k]) for k in SELECTOR_ARGS if args.get(k)}
    return Target(token, index, pattern, username, selectors)
