"""`tok scan`: find tokens written straight into config files.

Two ways to know one: it is a value tok manages (active or archived), or it looks like a
secret. What was found is never printed, only where and of what kind.

Every pattern is bounded, so the time grows with the size of a file and not with its square.
"""

from __future__ import annotations

import os
import re
from bisect import bisect_left
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from tokward import expose, leaks, migrate
from tokward.context import Ctx

_WALK_LIMIT = 1_000_000  # bytes; a bigger file in a tree is data, not configuration
_FILE_LIMIT = 50_000_000  # a file in a usual place or named by the user
_SKIP_DIRS = frozenset({
    "node_modules", ".venv", "venv", "__pycache__", "target", "build", "dist", ".gradle",
    ".tox", ".cache", ".mypy_cache", ".pytest_cache", "vendor"})

# Where tools keep credentials, relative to the home directory (zsh and git files are added
# from where this machine has them).
_PLACES = (
    ".bashrc", ".bash_profile", ".bash_history", ".profile", ".git-credentials",
    ".netrc", ".npmrc", ".yarnrc", ".yarnrc.yml", ".pypirc", ".env", ".aws/credentials",
    ".aws/config", ".docker/config.json", ".kube/config", ".config/gh/hosts.yml",
    ".cargo/credentials", ".cargo/credentials.toml", ".gem/credentials", ".m2/settings.xml",
    ".gradle/gradle.properties", ".terraformrc", ".claude.json", ".claude/settings.json",
    ".claude/settings.local.json", ".cursor/mcp.json", ".codex/config.toml",
    "Library/LaunchAgents/*.plist",
    "Library/Application Support/Claude/claude_desktop_config.json")
_ZSH = (".zshenv", ".zprofile", ".zlogin", ".zsh_history")

VARIABLE, XML, URL, HEADER, NETRC, KEY = (
    "secret in a variable", "secret in XML", "password in a URL", "Authorization header",
    "password in .netrc", "private key")
_SECRET_NAME = re.compile(r"(?i)token|secret|passw(?:or)?d|passphrase|api[_-]?key"
                          r"|access[_-]?key|private[_-]?key|^_auth$")
# A name that says where a secret is or what it is called, not what it is.
_POINTER = re.compile(r"(?i)[_-](?:url|uri|file|path|dir|name|id|type)$")

# (kind, pattern); group "v" is the secret, group "name" (if any) must be a secret's name.
# The first pattern to claim a stretch of text wins.
_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (kind, re.compile(pattern)) for kind, pattern in (
        (KEY, r"(?P<v>-----BEGIN [A-Z ]{0,40}PRIVATE KEY(?: BLOCK)?-----)"),
        ("GitHub token", r"\b(?P<v>gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,})"),
        ("GitLab token", r"\b(?P<v>glpat-[\w\-]{20,})"),
        ("Slack token", r"\b(?P<v>xox[abeoprs]-[\w\-]{10,})"),
        ("Anthropic key", r"\b(?P<v>sk-ant-[\w\-]{20,})"),
        ("OpenAI key", r"\b(?P<v>sk-(?:proj-|svcacct-)?[A-Za-z0-9_\-]{32,})"),
        ("AWS key id", r"\b(?P<v>(?:AKIA|ASIA)[A-Z0-9]{16})\b"),
        ("Google key", r"\b(?P<v>AIza[\w\-]{35}|ya29\.[\w\-]{20,})"),
        ("Atlassian token", r"\b(?P<v>AT(?:ATT|BB|CTT)[\w\-=]{20,})"),
        ("npm token", r"\b(?P<v>npm_[A-Za-z0-9]{36})\b"),
        ("PyPI token", r"\b(?P<v>pypi-[\w\-]{40,})"),
        ("Hugging Face token", r"\b(?P<v>hf_[A-Za-z0-9]{30,})"),
        (URL, r"(?<![a-z0-9+.\-])[a-z][a-z0-9+.\-]{0,20}://[^\s/:@'\"]{0,200}"
              r":(?P<v>[^\s/@'\"]{1,500})@"),
        ("token in a URL", r"(?<![a-z0-9+.\-])[a-z][a-z0-9+.\-]{0,20}://"
                           r"(?P<v>[^\s/:@'\"]{20,500})(?::[^\s/@'\"]{0,20})?@"),
        (HEADER, r"(?i)\bauthorization[\"']?[ \t]{0,9}[:=][ \t]{0,9}[\"']?"
                 r"(?:bearer|basic|token)[ \t]{1,9}(?P<v>[^\s\"']{8,500})"),
        ("Docker login", r"\"auth\"\s{0,9}:\s{0,99}\"(?P<v>[A-Za-z0-9+/=]{12,2000})\""),
        (XML, r"(?i)<key>(?P<name>[^<\n]{1,128})</key>\s{0,200}<string>(?P<v>[^<]{8,2000})<"),
        (XML, r"(?i)<(?:password|passphrase|privateKey)>(?P<v>[^<]{4,2000})</"),
        # The value is only looked at, not consumed: `url=https://h?api_key=…` has two names.
        (VARIABLE, r"(?<![\w.\-])(?P<name>[\w.\-]{1,128})[\"']?[ \t]{0,20}[:=][ \t]{0,20}"
                   r"[\"']?(?=(?P<v>[^\s\"'`,;&]{8,200}))"),
    ))
_IN_NETRC = re.compile(r"\bpassword[ \t]{1,20}(?P<v>\S{1,500})")
# Told from a reference or a placeholder by _looks_secret; the others have a shape of their own.
_GUESSED = frozenset({VARIABLE, XML, URL, "token in a URL", HEADER, NETRC})
_PLACEHOLDER = re.compile(r"(?i)example|placeholder|changeme|your[_-]|x{4}|\*{3}|dummy")
_PATH = re.compile(r"/(?:etc|usr|var|opt|tmp|private|home|root|run|srv|mnt|dev|bin|Users|Library"
                   r"|Applications|System|Volumes)/|\.{0,2}/[\w.\-]+/[\w.\-]+/|\.{1,2}/|~")
_VERSION = re.compile(r"[\^~<>=v]{0,3}\d+\.\d+\.\d+")
_FILLER = "\0"  # stands where a value tok knows was: no pattern may report it again


@dataclass(frozen=True)
class Finding:
    path: Path
    line: int
    kind: str
    token: str | None = None  # the token of tok whose value it is


@dataclass
class Report:
    findings: list[Finding]
    files: int
    unreadable: list[str]  # files and directories that were not looked into
    locked: list[str]  # tokens with a value that could not be read, so not looked for


def default_files() -> list[Path]:
    home = Path.home()
    zshrc = expose.zshrc_path()
    out: list[Path] = []
    for path in (zshrc, *(zshrc.with_name(n) for n in _ZSH), *(home / n for n in _ZSH),
                 *migrate.gitconfig_files()):
        out += [path, *sorted(path.parent.glob(f"{path.name}.bak-*"))]
    for place in _PLACES:
        out += sorted(home.glob(place))
    return [path for path in out if path.is_file()]


def walk(root: Path, failed: Callable[[OSError], None]) -> Iterator[Path]:
    """Files of a tree without dependencies, build output and, of .git, all but its config."""
    for folder, dirs, names in os.walk(root, onerror=failed):
        here = Path(folder)
        if here.name == ".git":
            dirs[:] = []
            names = [n for n in names if n == "config"]
        dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS)
        for name in sorted(names):
            path = here / name
            try:
                if path.is_file() and path.stat().st_size <= _WALK_LIMIT:
                    yield path
            except OSError as e:
                failed(e)


def _looks_secret(kind: str, value: str) -> bool:
    if _FILLER in value:
        return False
    if kind not in _GUESSED:
        return True
    if value[0] in "$<{(%" or any(part in value for part in ("$(", "${", "(", "://")) \
            or _PLACEHOLDER.search(value):
        return False
    if kind not in (VARIABLE, "token in a URL"):
        return True
    # A guess by a name or a length: ask for letters and digits, else every
    # `token = something` in a program would be one.
    return bool(re.search(r"\d", value) and re.search(r"[A-Za-z]", value)
                and not _PATH.match(value) and not _VERSION.match(value))


def _guess(name: str, text: str) -> list[tuple[int, str]]:
    """(offset, kind) of everything in `text` that looks like a secret."""
    patterns = list(_PATTERNS)
    if name in (".netrc", "_netrc"):
        patterns.append((NETRC, _IN_NETRC))
    taken = bytearray(len(text))
    out = []
    for kind, pattern in patterns:
        for m in pattern.finditer(text):
            named = m.groupdict().get("name")
            if named is not None and (not _SECRET_NAME.search(named) or _POINTER.search(named)):
                continue
            start, end = m.span("v")
            if 1 in taken[start:end] or not _looks_secret(kind, m["v"]):
                continue
            taken[start:end] = b"\1" * (end - start)
            out.append((m.start(), kind))
    return out


def _lines(data: str | bytes) -> Callable[[int], int]:
    """Offset -> line number."""
    newline = "\n" if isinstance(data, str) else b"\n"
    ends = [m.start() for m in re.finditer(newline, data)]  # type: ignore[call-overload]
    return lambda at: bisect_left(ends, at) + 1


def scan_text(path: Path, data: bytes, known: Iterable[leaks.Known],
              managed: frozenset[str] = frozenset()) -> list[Finding]:
    """`managed`: tokens whose value belongs in this file (tok writes it there)."""
    found = set()
    line = _lines(data)
    # Longest first: one value may be a part of another.
    forms = sorted(((form, k) for k in known for form in k.forms), key=lambda f: -len(f[0]))
    headers = set()
    for form, k in forms:
        if form not in data:
            continue
        for m in re.finditer(re.escape(form), data):
            at = m.start()
            if k.key:  # one finding per copy of the key, at its first line
                at = max(data.rfind(b"-----BEGIN ", 0, at), 0)
                headers.add(at)
            if not managed & (k.tokens | {k.token}):
                kind = f"{'an old' if k.old else 'the'} value of {k.token}"
                found.add(Finding(path, line(at), kind, k.token))
        data = data.replace(form, _FILLER.encode() * len(form))
    if headers:  # nor is the "private key" of the patterns a second finding
        blank = bytearray(data)
        for at in headers:
            blank[at:at + 11] = _FILLER.encode() * len(blank[at:at + 11])
        data = bytes(blank)
    text = data.decode("utf-8", "replace")
    line = _lines(text)
    found |= {Finding(path, line(at), kind) for at, kind in _guess(path.name, text)}
    return sorted(found, key=lambda f: (f.line, f.kind))


def _managed(ctx: Ctx) -> dict[Path, frozenset[str]]:
    """File -> tokens an expose of theirs names it for (a template's target)."""
    out: dict[Path, frozenset[str]] = {}
    for name, spec in ctx.manifest.tokens.items():
        for ref in spec.expose:
            target = ref.args.get("target")
            if isinstance(target, str) and target:
                try:
                    path = Path(target).expanduser().resolve()
                except (RuntimeError, OSError, ValueError):  # ~nobody, a symlink loop, a NUL
                    continue
                out[path] = out.get(path, frozenset()) | {name}
    return out


def run(ctx: Ctx, paths: list[Path]) -> Report:
    """Scan `paths` (directories with everything in them), or the usual places when empty."""
    values = leaks.known_values(ctx, ctx.manifest.tokens)
    managed = _managed(ctx)
    root = ctx.home.root.resolve()
    findings: list[Finding] = []
    unreadable: list[str] = []
    seen: set[Path] = set()

    def failed(e: OSError) -> None:
        unreadable.append(str(e.filename))

    files = (f for p in paths for f in (walk(p, failed) if p.is_dir() else [p])) if paths \
        else iter(default_files())
    for path in files:
        try:
            real = path.resolve()
            if real in seen or root in real.parents:
                continue
            seen.add(real)
            if path.stat().st_size > _FILE_LIMIT:
                unreadable.append(f"{path} (over {_FILE_LIMIT // 1_000_000} MB)")
                continue
            data = path.read_bytes()
        except (OSError, RuntimeError):
            unreadable.append(str(path))
            continue
        if b"\0" in data[:8192]:
            continue
        findings += scan_text(path, data, values.known, managed.get(real, frozenset()))
    return Report(findings, len(seen), unreadable, values.unreadable)
