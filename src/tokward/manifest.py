"""The tokens.toml manifest: parsing, validation and comment-preserving edits.

The manifest never holds token values. Mutations operate on the tomlkit document
(so comments, ordering and unknown keys survive); the typed view is re-parsed after each one.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, TypeVar

import tomlkit
from tomlkit.exceptions import ParseError
from tomlkit.items import AoT

from tokward.atomic import atomic_write
from tokward.kinds import KINDS
from tokward.paths import InvalidName, display, validate_name

if TYPE_CHECKING:
    from tokward.settings import Settings

_REF_RESERVED = {"plugin", "timeout"}
# A table or array-of-tables header line (not a line of a multi-line array).
_ANY_HEADER = re.compile(r"""^\s*\[\[?\s*[A-Za-z0-9_"'.\- ]+\]\]?\s*(#.*)?$""")
_ROTATE_RESERVED = _REF_RESERVED | {"revokes_old", "hint"}
T = TypeVar("T")


def parse_markers(agents: Any) -> dict[str, str]:
    """`[agents] env_markers` (a table VAR = "agent"); ValueError when malformed."""
    if not isinstance(agents, dict):
        raise ValueError("'agents' must be a table")
    markers = agents.get("env_markers")
    if not isinstance(markers, dict) or not all(isinstance(v, str) for v in markers.values()):
        raise ValueError("[agents] env_markers must be a table of VAR = \"agent\"")
    return dict(markers)


class ManifestError(Exception):
    def __init__(self, message: str, line: int | None = None, path: Path | None = None):
        super().__init__(message)
        self.message = message
        self.line = line
        self.path = path  # the file, once known; named in the message

    def __str__(self) -> str:
        where = display(self.path) if self.path is not None else "tokens.toml"
        return f"{where}:{self.line}: {self.message}" if self.line is not None \
            else f"{where}: {self.message}"


@dataclass
class PluginRef:
    plugin: str
    args: dict[str, Any]
    timeout: int = 30


@dataclass
class RotateRef(PluginRef):
    revokes_old: bool | None = None
    hint: str | None = None


@dataclass
class TokenSpec:
    name: str
    description: str = ""
    kind: str = "token"  # what the secret is: one of kinds.KINDS
    provider: str = ""
    provider_name: str = ""  # what the provider calls the token (its label in the provider's UI)
    retired: bool = False  # kept for the record; no checks, notices or hints
    meta: dict[str, Any] = field(default_factory=dict)  # free, non-secret notes: key = scalar
    clearance: str = "D"
    storage: str | None = None  # "plain" forces a plain value file; None = the class strength
    check: PluginRef | None = None
    rotate: RotateRef | None = None
    expires: date | None = None
    # None = the default from settings.toml; every parsed spec holds a concrete list.
    warn_days: list[int] | None = None
    expose: list[PluginRef] = field(default_factory=list)


def expose_id(ref: PluginRef) -> str:
    """Stable identifier of an expose: plugin name plus a hash of its canonical args."""
    canonical = json.dumps(ref.args, sort_keys=True, separators=(",", ":"), default=str)
    digest = hashlib.sha256(canonical.encode()).hexdigest()[:12]
    return f"{ref.plugin}:{digest}"


def _read(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


class Manifest:
    def __init__(self, path: Path, doc: tomlkit.TOMLDocument, settings: Settings | None = None):
        from tokward.settings import Settings  # settings imports this module

        self.path = path
        self.settings = settings if settings is not None else Settings()
        self._doc = doc
        self._text = doc.as_string()
        self._reparse()

    _disk: bytes | None = None  # the file as this object read or wrote it

    @classmethod
    def load(cls, path: Path, settings: Settings | None = None) -> Manifest:
        """`settings` supplies the defaults and [notify] / [agents]; None = the defaults."""
        try:
            data = _read(path)
            if data is None:
                return cls(path, tomlkit.document(), settings)
            try:
                doc = tomlkit.parse(data.decode("utf-8"))
            except ParseError as e:
                raise ManifestError(e.args[0] if e.args else "invalid TOML", e.line) from None
            except UnicodeDecodeError:
                raise ManifestError("file is not valid UTF-8") from None
            manifest = cls(path, doc, settings)
            manifest._disk = data
            return manifest
        except ManifestError as e:
            e.path = e.path or path
            raise

    # ---- typed view -------------------------------------------------------

    def _reparse(self) -> None:
        # Re-parse the serialized text, not the in-memory document, so that anything
        # tomlkit would write out invalidly surfaces here instead of on disk.
        self._text = self._doc.as_string()
        try:
            raw = tomlkit.parse(self._text).unwrap()
        except ParseError as e:
            raise ManifestError(e.args[0] if e.args else "invalid TOML", e.line) from None
        tokens = raw.get("tokens", {})
        if not isinstance(tokens, dict):
            raise ManifestError("'tokens' must be a table", self._line_of(r"\[?tokens\b|^[ \t]*tokens\s*="))
        self.tokens = {name: self._parse_token(name, body) for name, body in tokens.items()}
        # [notify] and [agents] belong in settings.toml; tokens.toml is a deprecated fallback.
        self.warnings: list[str] = []
        s = self.settings
        agents = raw.get("agents")
        own_markers = self._parse_markers(agents) if agents is not None else None
        self.agent_markers = self._pick("agents", own_markers, s.agent_markers, s.agents_set)
        notify = raw.get("notify")
        own_notify = None
        if notify is not None and not isinstance(notify, list):
            raise ManifestError("'notify' must be an array of tables ([[notify]])",
                                self._line_of(r"^[ \t]*\[*notify\b"))
        if notify is not None:
            own_notify = [self._parse_ref(item, self._line_of(r"^[ \t]*\[\[notify\]\]"), "notify",
                                          PluginRef) for item in notify]
        self.notify = self._pick("notify", own_notify, s.notify, s.notify_set)

    def _pick(self, section: str, own: T | None, from_settings: T, settings_set: bool) -> T:
        if own is None:
            return from_settings
        if settings_set:
            self.warnings.append(f"tokens.toml: [{section}] is ignored because settings.toml "
                                 f"sets it; remove it from tokens.toml")
            return from_settings
        self.warnings.append(f"tokens.toml: [{section}] is deprecated; move it to "
                             f"config/settings.toml")
        return own

    def _line_of(self, pattern: str) -> int | None:
        m = re.search(pattern, self._text, re.MULTILINE)
        return self._text.count("\n", 0, m.start()) + 1 if m else None

    def _header_line(self, name: str) -> int | None:
        return (self._line_of(rf"^[ \t]*\[tokens\.{re.escape(name)}\]")
                or self._line_of(rf"^[ \t]*{re.escape(name)}\s*=")
                or self._line_of(r"^[ \t]*tokens\s*="))

    def _parse_token(self, name: str, body: Any) -> TokenSpec:
        line = self._header_line(name)

        def fail(msg: str) -> ManifestError:
            return ManifestError(f"token {name!r}: {msg}", line)

        try:
            validate_name(name)
        except InvalidName as e:
            raise ManifestError(str(e), line) from None
        if not isinstance(body, dict):
            raise fail("must be a table")

        def text(key: str) -> str:
            value = body.get(key, "")
            if not isinstance(value, str):
                raise fail(f"{key} must be a string")
            return value

        kind = text("kind") or "token"
        if kind not in KINDS:
            raise fail(f"kind {kind!r} is not one of {', '.join(KINDS)}")
        clearance = text("clearance") or "D"
        if clearance != "D":
            raise fail(f"clearance {clearance!r} is not supported in v1")
        storage = text("storage") or None
        if storage not in (None, "plain"):
            raise fail('storage must be "plain" (or absent: the class strength decides)')
        expires = body.get("expires")
        if expires is not None and type(expires) is not date:
            raise fail("expires must be a date (YYYY-MM-DD)")
        warn_days = body.get("warn_days", list(self.settings.warn_days))
        if not isinstance(warn_days, list) or not all(
                type(d) is int and d > 0 for d in warn_days):
            raise fail("warn_days must be a list of positive integers")
        exposes = body.get("expose", [])
        if not isinstance(exposes, list):
            raise fail("expose must be an array of tables")
        retired = body.get("retired", False)
        if type(retired) is not bool:
            raise fail("retired must be true or false")
        meta = body.get("meta", {})
        if not isinstance(meta, dict) or not all(
                isinstance(v, (str, int, float, bool, date)) for v in meta.values()):
            raise fail("meta must be a table of plain values (string, number, bool, date)")
        check = body.get("check")
        rotate = body.get("rotate")
        return TokenSpec(
            name=name,
            description=text("description"),
            kind=kind,
            provider=text("provider"),
            provider_name=text("provider_name"),
            retired=retired,
            meta=dict(meta),
            clearance=clearance,
            storage=storage,
            check=self._parse_ref(check, line, f"{name}: check", PluginRef) if check is not None else None,
            rotate=self._parse_ref(rotate, line, f"{name}: rotate", RotateRef) if rotate is not None else None,
            expires=expires,
            warn_days=list(warn_days),
            expose=[self._parse_ref(e, line, f"{name}: expose", PluginRef)
                    for e in exposes],
        )

    def _parse_ref(self, raw: Any, line: int | None, where: str, cls: type[PluginRef]) -> Any:
        if not isinstance(raw, dict):
            raise ManifestError(f"{where}: must be a table with a 'plugin' key", line)
        plugin = raw.get("plugin")
        if not isinstance(plugin, str) or not plugin:
            raise ManifestError(f"{where}: missing 'plugin'", line)
        timeout = raw.get("timeout", self.settings.plugin_timeout)
        if type(timeout) is not int or timeout <= 0:
            raise ManifestError(f"{where}: timeout must be a positive integer", line)
        reserved = _ROTATE_RESERVED if cls is RotateRef else _REF_RESERVED
        args = {k: v for k, v in raw.items() if k not in reserved}
        if cls is not RotateRef:
            return PluginRef(plugin, args, timeout)
        revokes_old, hint = raw.get("revokes_old"), raw.get("hint")
        if revokes_old is not None and not isinstance(revokes_old, bool):
            raise ManifestError(f"{where}: revokes_old must be true or false", line)
        if hint is not None and not isinstance(hint, str):
            raise ManifestError(f"{where}: hint must be a string", line)
        return RotateRef(plugin, args, timeout, revokes_old, hint)

    @staticmethod
    def _parse_markers(agents: Any) -> dict[str, str] | None:
        """Markers set in tokens.toml, or None when [agents] has no env_markers."""
        if isinstance(agents, dict) and "env_markers" not in agents:
            return None
        try:
            return parse_markers(agents)
        except ValueError as e:
            raise ManifestError(str(e)) from None

    # ---- mutations --------------------------------------------------------

    def _ref_table(self, ref: PluginRef) -> Any:
        table = tomlkit.inline_table()
        table["plugin"] = ref.plugin
        for key, value in ref.args.items():
            table[key] = value
        if ref.timeout != self.settings.plugin_timeout:
            table["timeout"] = ref.timeout
        if isinstance(ref, RotateRef):
            if ref.revokes_old is not None:
                table["revokes_old"] = ref.revokes_old
            if ref.hint is not None:
                table["hint"] = ref.hint
        return table

    def _mutate(self, change: Callable[[], T]) -> T:
        """Apply a document edit; on any failure restore the document as it was."""
        snapshot = self._doc.as_string()
        try:
            result = change()
            self._reparse()
            return result
        except BaseException:
            self._doc = tomlkit.parse(snapshot)
            self._reparse()
            raise

    def _token_table(self, name: str) -> Any:
        tokens = self._doc.get("tokens")
        if tokens is None or name not in tokens:
            raise ManifestError(f"unknown token {name!r}")
        return tokens[name]

    def add_token(self, spec: TokenSpec) -> None:
        try:
            validate_name(spec.name)
        except InvalidName as e:
            raise ManifestError(str(e)) from None
        if spec.name in self.tokens:
            raise ManifestError(f"token {spec.name!r} already exists")

        def change() -> None:
            table = tomlkit.table()
            if spec.description:
                table["description"] = spec.description
            if spec.kind != "token":
                table["kind"] = spec.kind
            if spec.provider:
                table["provider"] = spec.provider
            table["clearance"] = spec.clearance
            if spec.check:
                table["check"] = self._ref_table(spec.check)
            if spec.rotate:
                table["rotate"] = self._ref_table(spec.rotate)
            if spec.expires:
                table["expires"] = spec.expires
            if spec.warn_days is not None and spec.warn_days != self.settings.warn_days:
                table["warn_days"] = spec.warn_days
            if spec.expose:
                aot = tomlkit.aot()
                for ref in spec.expose:
                    item = tomlkit.table()
                    item.update(self._ref_table(ref))
                    aot.append(item)
                table["expose"] = aot
            if "tokens" not in self._doc:
                self._doc["tokens"] = tomlkit.table(is_super_table=True)
            self._doc["tokens"][spec.name] = table

        self._mutate(change)

    def set_expires(self, name: str, expires: date | None) -> None:
        def change() -> None:
            table = self._token_table(name)
            if expires is None:
                table.pop("expires", None)
            else:
                table["expires"] = expires

        self._mutate(change)

    def set_field(self, name: str, key: str, value: Any) -> None:
        """Set a plain top-level field of a token; `None` removes it."""
        def change() -> None:
            table = self._token_table(name)
            if value is None:
                table.pop(key, None)
            else:
                table[key] = value

        self._mutate(change)

    def set_meta(self, name: str, key: str, value: Any) -> None:
        """Set one `meta` entry of a token; `None` removes it (and an empty `meta`)."""
        def change() -> None:
            table = self._token_table(name)
            if value is not None:
                if "meta" not in table:
                    table["meta"] = tomlkit.inline_table()
                table["meta"][key] = value
            elif "meta" in table:
                table["meta"].pop(key, None)
                if not table["meta"]:
                    del table["meta"]

        self._mutate(change)

    def copy(self) -> Manifest:
        """An independent copy (same path, never saved by itself), e.g. to try an edit."""
        copy = Manifest(self.path, tomlkit.parse(self._doc.as_string()), self.settings)
        copy._disk = self._disk
        return copy

    def rename_token(self, old: str, new: str) -> None:
        """Rename the table [tokens.OLD] (and its sub-tables) to NEW, comments and order kept.

        tomlkit cannot rename a table key in place, so the table headers are rewritten in the
        text and the result is re-parsed; unless it equals the old document with just the key
        renamed (e.g. the entry is an inline table or uses dotted keys), nothing changes.
        """
        try:
            validate_name(new)
        except InvalidName as e:
            raise ManifestError(str(e)) from None
        if old not in self.tokens:
            raise ManifestError(f"unknown token {old!r}")
        if new in self.tokens:
            raise ManifestError(f"token {new!r} already exists")

        def change() -> None:
            text = self._doc.as_string()
            header = re.compile(r"^([ \t]*\[\[?[ \t]*tokens[ \t]*\.[ \t]*)"
                                rf"(?:{re.escape(old)}|\"{re.escape(old)}\"|'{re.escape(old)}')"
                                r"(?=[ \t]*[.\]])", re.MULTILINE)
            doc = tomlkit.parse(header.sub(lambda m: m.group(1) + new, text))
            before = tomlkit.parse(text).unwrap()
            tokens = before.get("tokens", {})
            before["tokens"] = {new if k == old else k: v for k, v in tokens.items()}
            after = doc.unwrap()
            if after != before or list(after.get("tokens", {})) != list(before["tokens"]):
                raise ManifestError(f"cannot rename token {old!r}: tok renames only "
                                    f"[tokens.{old}] table headers; edit tokens.toml by hand")
            self._doc = doc

        self._mutate(change)

    @staticmethod
    def _own_header(name: str) -> re.Pattern[str]:
        """A table header of [tokens.NAME] or one of its sub-tables."""
        return re.compile(r"^[ \t]*\[\[?[ \t]*tokens[ \t]*\.[ \t]*"
                          rf"(?:{re.escape(name)}|\"{re.escape(name)}\"|'{re.escape(name)}')"
                          r"[ \t]*[.\]]")

    def remove_token(self, name: str, header: dict[str, Any] | None = None) -> str:
        """Remove [tokens.NAME] and its sub-tables from the text and return them as TOML: an
        optional `[trash]` table from `header`, then the removed lines exactly as they were.
        Comment lines after the table's last line stay in tokens.toml (they precede the next
        table, so they belong to it), as does everything outside the table.

        Refused (ManifestError, nothing changed) unless the table is one block of header
        lines and both the rest and the returned text read back exactly as before, e.g. for
        an inline or dotted-key entry. `insert_token` puts it back.
        """
        if name not in self.tokens:
            raise ManifestError(f"unknown token {name!r}")
        refuse = ManifestError(f"cannot remove token {name!r}: tok removes only a "
                               f"[tokens.{name}] table; edit tokens.toml by hand")
        lines = self._doc.as_string().splitlines(keepends=True)
        own = self._own_header(name)
        starts = [i for i, line in enumerate(lines) if own.match(line)]
        if not starts:
            raise refuse
        start = end = starts[0]
        while end < len(lines) and (end == start or not _ANY_HEADER.match(lines[end])
                                    or own.match(lines[end])):
            end += 1
        if end < len(lines):  # comment lines right above the next header belong to it
            while end - 1 > start and lines[end - 1].lstrip().startswith("#"):
                end -= 1
        while end - 1 > start and not lines[end - 1].strip():
            end -= 1
        removed = "".join(lines[start:end])
        if not removed.endswith("\n"):
            removed += "\n"
        rest = "".join(lines[:start] + lines[end:])
        before = tomlkit.parse("".join(lines)).unwrap()
        expected = dict(before)
        expected["tokens"] = {k: v for k, v in before["tokens"].items() if k != name}
        entry = ""
        if header:
            trash = tomlkit.document()
            trash["trash"] = header
            entry = trash.as_string() + "\n"
        entry += removed
        try:
            after = tomlkit.parse(rest).unwrap()
            kept = tomlkit.parse(entry).unwrap().get("tokens", {}).get(name)
        except ParseError:
            raise refuse from None
        after.setdefault("tokens", {})
        if after != expected or kept != before["tokens"][name]:
            raise refuse

        def change() -> None:
            self._doc = tomlkit.parse(rest)

        self._mutate(change)
        return entry

    def table_data(self, name: str) -> Any:
        """The plain data of [tokens.NAME] as written (no defaults), or None."""
        return tomlkit.parse(self._doc.as_string()).unwrap().get("tokens", {}).get(name)

    def insert_token(self, name: str, entry_text: str) -> None:
        """Append the [tokens.NAME] lines of `entry_text` (from `remove_token`) exactly."""
        if name in self.tokens:
            raise ManifestError(f"token {name!r} already exists")
        lines = entry_text.splitlines(keepends=True)
        own = self._own_header(name)
        starts = [i for i, line in enumerate(lines) if own.match(line)]
        if not starts:
            raise ManifestError(f"the saved entry has no [tokens.{name}] table")
        table = "".join(lines[starts[0]:])
        try:
            want = tomlkit.parse(table).unwrap()["tokens"][name]
        except (ParseError, KeyError):
            raise ManifestError(f"the saved [tokens.{name}] table is not valid TOML") from None
        text = self._doc.as_string()
        if text and not text.endswith("\n"):
            text += "\n"
        if text.strip() and not text.endswith("\n\n"):
            text += "\n"
        text += table
        try:
            doc = tomlkit.parse(text)
            got = doc.unwrap().get("tokens", {}).get(name)
        except ParseError:
            got, doc = None, None
        if got != want or doc is None:
            raise ManifestError(f"cannot put token {name!r} back into tokens.toml as it "
                                "was; add it by hand")

        def change() -> None:
            self._doc = doc

        self._mutate(change)

    def add_expose(self, name: str, ref: PluginRef) -> int:
        def change() -> None:
            table = self._token_table(name)
            if "expose" not in table:
                table["expose"] = tomlkit.aot()
            if isinstance(table["expose"], AoT):
                item = tomlkit.table()
            else:  # hand-written inline array: elements must be inline tables
                item = tomlkit.inline_table()
            item.update(self._ref_table(ref))
            table["expose"].append(item)

        self._mutate(change)
        return len(self.tokens[name].expose) - 1

    def set_expose_arg(self, name: str, index: int, key: str, value: str) -> None:
        """Set one argument of expose #index of token `name` (array of tables or a
        hand-written inline array alike), comments kept."""
        if name not in self.tokens:
            raise ManifestError(f"unknown token {name!r}")
        if not 0 <= index < len(self.tokens[name].expose):
            raise ManifestError(f"token {name!r} has no expose #{index}")

        def change() -> None:
            self._token_table(name)["expose"][index][key] = value

        self._mutate(change)

    def remove_expose(self, name: str, index: int) -> PluginRef:
        if name not in self.tokens:
            raise ManifestError(f"unknown token {name!r}")
        removed = self.tokens[name].expose
        if not 0 <= index < len(removed):
            raise ManifestError(f"token {name!r} has no expose #{index}")
        removed = removed[index]

        def change() -> None:
            table = self._token_table(name)
            del table["expose"][index]
            if not table["expose"]:
                del table["expose"]

        self._mutate(change)
        return removed

    def save(self) -> None:
        """Refuses when the file changed since it was read: another tok (or your editor) wrote
        it meanwhile, and saving would drop that change."""
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if _read(self.path) != self._disk:
            raise ManifestError("the file changed while this command was running; nothing was "
                                "saved to it, run the command again", path=self.path)
        data = self._doc.as_string().encode()
        atomic_write(self.path, data, 0o600)
        self._disk = data
