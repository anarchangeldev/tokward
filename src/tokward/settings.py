"""config/settings.toml: global settings (task 16).

A missing file means the defaults, which reproduce the behaviour from before the file existed.
`[notify]` and `[agents]` used to live in tokens.toml; they are read from there only when
settings.toml does not set them (with a deprecation warning, see `Manifest`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import tomlkit
from tomlkit.exceptions import ParseError

from tokward.manifest import PluginRef, parse_markers
from tokward.paths import TokHome, display

RUN_MASKS = ("tty-auto", "on", "off")
DEFAULT_WARN_DAYS = (14, 7, 3, 1)
DEFAULT_MARKERS = {"CLAUDECODE": "claude"}
# Class strength (security design): plain and sealed now; guarded and present are planned.
STRENGTHS = ("plain", "sealed")
PLANNED_STRENGTHS = ("guarded", "present")
CLASSES = ("D",)

# section -> allowed keys; None = the top level
_KEYS: dict[str, set[str]] = {
    "defaults": {"warn_days", "plugin_timeout", "clipboard_clear_seconds"},
    "jobs": {"hour", "minute", "unverifiable_after_days"},
    "run": {"mask"},
    "backup": {"dir", "keep"},
    "agents": {"env_markers"},
    "clearance": {"enforce"},
}
_HEADER = re.compile(r"^\s*\[\[?\s*([A-Za-z0-9_-]+)")
_ASSIGN = re.compile(r"^\s*([A-Za-z0-9_-]+)\s*=")


class SettingsError(Exception):
    def __init__(self, message: str, line: int | None = None, path: Path | None = None):
        super().__init__(message)
        self.message = message
        self.line = line
        self.path = path  # the file, once known; named in the message

    def __str__(self) -> str:
        where = display(self.path) if self.path is not None else "settings.toml"
        return f"{where}:{self.line}: {self.message}" if self.line is not None \
            else f"{where}: {self.message}"


@dataclass
class Settings:
    warn_days: list[int] = field(default_factory=lambda: list(DEFAULT_WARN_DAYS))
    plugin_timeout: int = 30
    clipboard_clear_seconds: float = 30
    jobs_hour: int = 9
    jobs_minute: int = 0
    unverifiable_after_days: int = 3  # calendar days, so a daily job fires on the third day
    run_mask: str = "tty-auto"
    backup_dir: str | None = None  # None: the daily job makes no backup
    backup_keep: int = 14
    notify: list[PluginRef] = field(default_factory=lambda: [PluginRef("macos", {})])
    agent_markers: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_MARKERS))
    formats: dict[str, str] = field(default_factory=dict)  # [formats]: name -> template
    enforce: dict[str, str] = field(default_factory=lambda: {"D": "sealed"})  # class -> strength
    # Whether settings.toml itself sets [notify] / [agents] (else tokens.toml may, deprecated).
    notify_set: bool = False
    agents_set: bool = False
    # Unknown sections/keys (config/ may come from a newer tok): reported, not fatal.
    warnings: list[str] = field(default_factory=list, compare=False)

    @classmethod
    def load(cls, home: TokHome) -> Settings:
        path = home.settings
        if not path.exists():
            return cls()
        try:
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                raise SettingsError("file is not valid UTF-8") from None
            settings = cls.parse(text)
        except SettingsError as e:
            e.path = path
            raise
        settings.warnings = [f"{display(path)}:{w.split(':', 1)[1]}" if w.startswith(
            "settings.toml:") else w for w in settings.warnings]
        return settings

    @classmethod
    def parse(cls, text: str) -> Settings:
        try:
            raw = tomlkit.parse(text).unwrap()
        except ParseError as e:
            raise SettingsError(e.args[0] if e.args else "invalid TOML", e.line) from None
        return _Parser(text, raw).settings()


class _Parser:
    def __init__(self, text: str, raw: dict[str, Any]):
        self.lines = text.splitlines()
        self.raw = raw
        self.warnings: list[str] = []

    def line(self, section: str | None, key: str | None = None) -> int | None:
        """Line of `key = ...` inside `section` (or of the section header)."""
        current: str | None = None
        header_line = None
        for i, text in enumerate(self.lines, 1):
            m = _HEADER.match(text)
            if m:
                current = m.group(1)
                if current == section and key is None:
                    return i
                if current == section and header_line is None:
                    header_line = i
                if current == section and key is not None and re.match(
                        rf"^\s*\[\[?\s*{re.escape(section)}\.{re.escape(key)}\b", text):
                    return i
                continue
            a = _ASSIGN.match(text)
            if a and current == section and a.group(1) == key:
                return i
        return header_line

    def fail(self, message: str, section: str | None, key: str | None = None) -> SettingsError:
        return SettingsError(message, self.line(section, key))

    def warn(self, message: str, section: str | None, key: str | None = None) -> None:
        self.warnings.append(str(SettingsError(message, self.line(section, key)))
                             + " (ignored)")

    def table(self, name: str) -> dict[str, Any]:
        value = self.raw.get(name, {})
        if not isinstance(value, dict):
            raise self.fail(f"'{name}' must be a table ([{name}])", None, name)
        for key in value:
            if key not in _KEYS[name]:
                self.warn(f"unknown key '{key}' in [{name}]; known: "
                          f"{', '.join(sorted(_KEYS[name]))}", name, key)
        return value

    def int_in(self, section: str, key: str, value: Any, low: int, high: int | None) -> int:
        if type(value) is not int or value < low or (high is not None and value > high):
            bound = f"from {low} to {high}" if high is not None else f"at least {low}"
            raise self.fail(f"{key} must be an integer {bound}", section, key)
        return value

    def settings(self) -> Settings:
        for name in self.raw:
            if name not in _KEYS and name not in ("notify", "formats"):
                known = ", ".join(sorted([*_KEYS, "formats", "notify"]))
                if isinstance(self.raw[name], dict):
                    self.warn(f"unknown section '{name}'; known: {known}", name)
                else:
                    self.warn(f"unknown key '{name}'; known sections: {known}", None, name)
        s = Settings()
        defaults = self.table("defaults")
        if "warn_days" in defaults:
            wd = defaults["warn_days"]
            if not isinstance(wd, list) or not all(type(d) is int and d > 0 for d in wd):
                raise self.fail("warn_days must be a list of positive integers",
                                "defaults", "warn_days")
            s.warn_days = list(wd)
        if "plugin_timeout" in defaults:
            s.plugin_timeout = self.int_in("defaults", "plugin_timeout",
                                           defaults["plugin_timeout"], 1, None)
        if "clipboard_clear_seconds" in defaults:
            c = defaults["clipboard_clear_seconds"]
            if type(c) not in (int, float) or not 0 <= c < float("inf"):
                raise self.fail("clipboard_clear_seconds must be a number of seconds (0 or more)",
                                "defaults", "clipboard_clear_seconds")
            s.clipboard_clear_seconds = c
        jobs = self.table("jobs")
        if "hour" in jobs:
            s.jobs_hour = self.int_in("jobs", "hour", jobs["hour"], 0, 23)
        if "minute" in jobs:
            s.jobs_minute = self.int_in("jobs", "minute", jobs["minute"], 0, 59)
        if "unverifiable_after_days" in jobs:
            s.unverifiable_after_days = self.int_in(
                "jobs", "unverifiable_after_days", jobs["unverifiable_after_days"], 1, None)
        run = self.table("run")
        if "mask" in run:
            if run["mask"] not in RUN_MASKS:
                raise self.fail(f"mask must be one of {', '.join(map(repr, RUN_MASKS))}",
                                "run", "mask")
            s.run_mask = run["mask"]
        backup = self.table("backup")
        if "dir" in backup:
            folder = backup["dir"]
            if not isinstance(folder, str) or not folder.startswith(("/", "~/")):
                raise self.fail("dir must be an absolute path or start with ~/", "backup", "dir")
            s.backup_dir = folder
        if "keep" in backup:
            s.backup_keep = self.int_in("backup", "keep", backup["keep"], 1, None)
        if "notify" in self.raw:
            s.notify = self.notify(self.raw["notify"], s.plugin_timeout)
            s.notify_set = True
        agents = self.table("agents")
        if "env_markers" in agents:
            try:
                s.agent_markers = parse_markers(agents)
            except ValueError as e:
                raise self.fail(str(e), "agents", "env_markers") from None
            s.agents_set = True
        clearance = self.table("clearance")
        if "enforce" in clearance:
            s.enforce = s.enforce | self.enforce(clearance["enforce"])
        s.formats = self.formats()
        s.warnings = self.warnings
        return s

    def enforce(self, raw: Any) -> dict[str, str]:
        if not isinstance(raw, dict):
            raise self.fail("enforce must be a table: CLASS = strength", "clearance", "enforce")
        out = {}
        for cls, strength in raw.items():
            if cls not in CLASSES:
                raise self.fail(f"class {cls!r} is not supported yet; known: "
                                f"{', '.join(CLASSES)}", "clearance", "enforce")
            if strength in PLANNED_STRENGTHS:
                raise self.fail(f"strength {strength!r} is not supported yet; use "
                                f"{' or '.join(map(repr, STRENGTHS))}", "clearance", "enforce")
            if strength not in STRENGTHS:
                raise self.fail(f"strength must be one of {', '.join(map(repr, STRENGTHS))}",
                                "clearance", "enforce")
            out[cls] = strength
        return out

    def formats(self) -> dict[str, str]:
        from tokward import formats
        table = self.raw.get("formats", {})
        if not isinstance(table, dict):
            raise self.fail("'formats' must be a table ([formats])", None, "formats")
        out = {}
        for name, template in table.items():
            if not formats.NAME_RE.fullmatch(name):
                raise self.fail(f"format name {name!r} must match [a-z0-9_-]+", "formats", name)
            if name in formats.PRESETS:
                raise self.fail(f"format {name!r} is built in; pick another name",
                                "formats", name)
            if not isinstance(template, str):
                raise self.fail(f"format {name!r} must be a string", "formats", name)
            try:
                formats.check(template)
            except formats.FormatError as e:
                raise self.fail(f"format {name!r}: {e}", "formats", name) from None
            out[name] = template
        return out

    def notify(self, items: Any, timeout_default: int) -> list[PluginRef]:
        if not isinstance(items, list):
            raise self.fail("'notify' must be an array of tables ([[notify]])", None, "notify")
        refs = []
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("plugin"), str) \
                    or not item["plugin"]:
                raise self.fail("each [[notify]] needs a 'plugin'", "notify")
            timeout = item.get("timeout", timeout_default)
            if type(timeout) is not int or timeout <= 0:
                raise self.fail("timeout must be a positive integer", "notify", "timeout")
            args = {k: v for k, v in item.items() if k not in ("plugin", "timeout")}
            refs.append(PluginRef(item["plugin"], args, timeout))
        return refs
