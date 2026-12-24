"""`tok scan`: find tokens written straight into config files.

Two ways to know one: it is a value tok manages (active or archived), or it looks like a
secret. What was found is never printed, only where and of what kind.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from tokward import expose, leaks, migrate
from tokward.context import Ctx

_WALK_LIMIT = 1_000_000  # bytes; a bigger file in a tree is data, not configuration
_SKIP_DIRS = frozenset({
    "node_modules", ".venv", "venv", "__pycache__", "target", "build", "dist", ".gradle",
    ".tox", ".cache", ".mypy_cache", ".pytest_cache", "vendor"})

# Where tools keep credentials, relative to the home directory (the zshrc and gitconfig files
# are added where this machine has them).
_PLACES = (
    ".zshenv", ".zprofile", ".zlogin", ".zshrc.bak-*", ".zsh_history", ".bashrc",
    ".bash_profile", ".bash_history", ".profile", ".gitconfig.bak-*", ".git-credentials",
    ".netrc", ".npmrc", ".yarnrc", ".yarnrc.yml", ".pypirc", ".env", ".aws/credentials",
    ".aws/config", ".docker/config.json", ".kube/config", ".config/gh/hosts.yml",
    ".cargo/credentials", ".cargo/credentials.toml", ".gem/credentials", ".m2/settings.xml",
    ".gradle/gradle.properties", ".terraformrc", ".claude.json", ".claude/settings.json",
    ".claude/settings.local.json", ".cursor/mcp.json", ".codex/config.toml",
    "Library/LaunchAgents/*.plist",
    "Library/Application Support/Claude/claude_desktop_config.json")

_NAME = (r"[\w.\-]*(?:token|secret|passw(?:or)?d|passphrase|api[_-]?key|access[_-]?key"
         r"|private[_-]?key)[\w.\-]*")
# kind -> pattern; group 1 is the secret. The first pattern to claim a stretch of text wins.
_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (kind, re.compile(pattern)) for kind, pattern in (
        ("private key", r"(-----BEGIN [A-Z ]*PRIVATE KEY-----)"),
        ("GitHub token", r"\b(gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,})"),
        ("GitLab token", r"\b(glpat-[\w\-]{20,})"),
        ("Slack token", r"\b(xox[abeoprs]-[\w\-]{10,})"),
        ("Anthropic key", r"\b(sk-ant-[\w\-]{20,})"),
        ("OpenAI key", r"\b(sk-(?:proj-|svcacct-)?[A-Za-z0-9_\-]{32,})"),
        ("AWS key id", r"\b((?:AKIA|ASIA)[A-Z0-9]{16})\b"),
        ("Google key", r"\b(AIza[\w\-]{35}|ya29\.[\w\-]{20,})"),
        ("Atlassian token", r"\b(AT(?:ATT|BB|CTT)[\w\-=]{20,})"),
        ("npm token", r"\b(npm_[A-Za-z0-9]{36})\b"),
        ("PyPI token", r"\b(pypi-[\w\-]{40,})"),
        ("Hugging Face token", r"\b(hf_[A-Za-z0-9]{30,})"),
        ("password in a URL", r"\b[a-z][a-z0-9+.\-]*://[^\s/:@'\"]*:([^\s/@'\"]+)@"),
        ("Authorization header",
         r"(?i)\bauthorization[\"']?[ \t]*[:=][ \t]*[\"']?(?:bearer|basic|token)[ \t]+"
         r"([^\s\"']{8,})"),
        ("Docker login", r"\"auth\"\s*:\s*\"([A-Za-z0-9+/=]{12,})\""),
        ("secret in XML", rf"(?i)<key>{_NAME}</key>\s*<string>([^<]{{8,}})</string>"),
        ("secret in XML", r"(?i)<(?:password|passphrase|privateKey)>([^<]{4,})</"),
        ("secret in a variable",
         rf"(?i)(?<![\w.\-]){_NAME}[\"']?[ \t]*[:=][ \t]*[\"']?([^\s\"'`,;]{{8,}})"),
    ))
_NETRC = re.compile(r"\bpassword[ \t]+(\S+)")
# Checked by _looks_secret; the others have a shape of their own.
_GUESSED = frozenset({"secret in a variable", "password in a URL", "Authorization header",
                      "secret in XML", "password in .netrc"})
_PLACEHOLDER = re.compile(r"(?i)example|placeholder|changeme|your[_-]|x{4}|\*{3}|dummy")
# A name that says where a secret is, not what it is.
_POINTER = re.compile(r"(?i)[_-](?:url|uri|file|path|dir|name|id|type)[\"']?[ \t]*[:=]")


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
    unreadable: list[str]  # files that could not be read
    locked: list[str]  # tokens whose value could not be read, so not looked for


def default_files() -> list[Path]:
    home = Path.home()
    files = [expose.zshrc_path(), *migrate.gitconfig_files()]
    for place in _PLACES:
        files += sorted(home.glob(place))
    return files


def walk(root: Path) -> Iterator[Path]:
    """Files of a tree without dependencies, build output and, of .git, all but its config."""
    for folder, dirs, names in os.walk(root):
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
            except OSError:
                continue


def _looks_secret(kind: str, value: str) -> bool:
    if kind not in _GUESSED:
        return True
    if value[0] in "$<{~/(%" or "$(" in value or "${" in value or "(" in value \
            or "://" in value or _PLACEHOLDER.search(value):
        return False
    if kind != "secret in a variable":
        return True
    # A guess by the variable's name: ask for letters and digits, else every
    # `token = something` in a program would be one.
    return bool(re.search(r"\d", value) and re.search(r"[A-Za-z]", value))


def _guess(name: str, text: str) -> list[tuple[int, str]]:
    """(offset, kind) of everything in `text` that looks like a secret."""
    patterns = list(_PATTERNS)
    if name in (".netrc", "_netrc"):
        patterns.append(("password in .netrc", _NETRC))
    taken: list[tuple[int, int]] = []
    out = []
    for kind, pattern in patterns:
        for m in pattern.finditer(text):
            start, end = m.span(1)
            if any(start < b and a < end for a, b in taken):
                continue
            if kind == "secret in a variable" and _POINTER.search(text[m.start():start]):
                continue
            if _looks_secret(kind, m.group(1)):
                taken.append((start, end))
                out.append((m.start(), kind))
    return out


def scan_text(path: Path, data: bytes, known: Iterable[leaks.Known],
              managed: frozenset[str] = frozenset()) -> list[Finding]:
    """`managed`: tokens whose value belongs in this file (tok writes it there)."""
    found = []
    for k in known:
        for form in k.forms:
            at = data.find(form)
            while at >= 0:
                if k.token not in managed:
                    kind = f"{'an old' if k.old else 'the'} value of {k.token}"
                    found.append(Finding(path, data.count(b"\n", 0, at) + 1, kind, k.token))
                # Blanked, so that no pattern reports it a second time.
                data = data[:at] + b" " * len(form) + data[at + len(form):]
                at = data.find(form, at + len(form))
    text = data.decode("utf-8", "replace")
    found += [Finding(path, text.count("\n", 0, at) + 1, kind)
              for at, kind in _guess(path.name, text)]
    return sorted(set(found), key=lambda f: (f.line, f.kind))


def _managed(ctx: Ctx) -> dict[Path, frozenset[str]]:
    """File -> tokens an expose of theirs names it for (a template's target)."""
    out: dict[Path, frozenset[str]] = {}
    for name, spec in ctx.manifest.tokens.items():
        for ref in spec.expose:
            target = ref.args.get("target")
            if isinstance(target, str) and target:
                path = Path(target).expanduser().resolve()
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
    files = (f for p in paths for f in (walk(p) if p.is_dir() else [p])) if paths \
        else iter(default_files())
    for path in files:
        real = path.resolve()
        if real in seen or root in real.parents or (not paths and not path.is_file()):
            continue
        seen.add(real)
        try:
            data = path.read_bytes()
        except OSError:
            unreadable.append(str(path))
            continue
        if b"\0" in data[:8192]:
            continue
        findings += scan_text(path, data, values.known, managed.get(real, frozenset()))
    return Report(findings, len(seen), unreadable, values.unreadable)
