"""Shared command context: the objects every command (CLI, jobs) works with."""

from __future__ import annotations

from dataclasses import dataclass, field

from tokward import expose
from tokward.audit import AuditLog
from tokward.manifest import Manifest, PluginRef, expose_id
from tokward.paths import TokHome
from tokward.plugins import PluginRunner
from tokward.settings import Settings
from tokward.state import StateStore
from tokward.storage import PlainStorage
from tokward.values import fingerprint_for
from tokward.vaultsync import effective_storage

EXPOSE_KINDS = ("live", "copy", "manual")
UNKNOWN_KIND = "unknown"  # describe failed


@dataclass
class Ctx:
    home: TokHome
    manifest: Manifest
    storage: PlainStorage
    state: StateStore
    audit: AuditLog
    runner: PluginRunner
    settings: Settings = field(default_factory=Settings)
    # Permission fixes reported by TokHome.ensure() during load(); printed by every command.
    warnings: list[str] = field(default_factory=list)
    # Deprecated [notify]/[agents] in tokens.toml, unknown settings keys: printed only by
    # `tok status` and `tok setup` (they are advice, not news on every command).
    config_warnings: list[str] = field(default_factory=list)
    _kinds: dict[str, str] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def load(cls, *, ensure: bool = True) -> Ctx:
        """Load everything; `ensure=False` writes nothing (`tok setup --check/--dry-run`)."""
        home = TokHome.from_env()
        warnings = home.ensure() if ensure else []
        if ensure:
            warnings += expose.heal_generated(home)
        settings = Settings.load(home)
        manifest = Manifest.load(home.manifest, settings)
        return cls(
            home=home,
            manifest=manifest,
            storage=PlainStorage(
                home, lambda name: _kind_of(manifest, name),
                lambda name: effective_storage(home, manifest, settings, name)[0] == "sealed"),
            state=StateStore(home),
            audit=AuditLog(home.audit_log),
            runner=PluginRunner(home),
            settings=settings,
            warnings=warnings,
            config_warnings=[*settings.warnings, *manifest.warnings],
        )

    def kind_of(self, name: str) -> str:
        """The entry's kind; `token` for a name the manifest does not have."""
        return _kind_of(self.manifest, name)

    def fingerprint(self, name: str, value: str) -> str:
        """The fingerprint of a value of token `name` (keyed for a password)."""
        return fingerprint_for(self.home, self.kind_of(name), value)

    def expose_kind(self, ref: PluginRef, token: str = "") -> str:
        """`live`, `copy` or `manual` from the plugin's `describe`; cached per expose.

        Any failure (missing plugin, non-zero exit, bad JSON, kind outside the three) yields
        `unknown`. Rotation refuses to proceed past an unknown expose without --force (it might
        be a copy tok would leave stale); other callers may treat it like `manual`.
        """
        key = expose_id(ref)
        if key not in self._kinds:
            self._kinds[key] = self._describe(ref, token)
        return self._kinds[key]

    def _describe(self, ref: PluginRef, token: str) -> str:
        try:
            res = self.runner.run("expose", ref, "describe", token=token)
        except Exception:  # noqa: BLE001 -- PluginNotFound and anything else
            return UNKNOWN_KIND
        kind = res.data.get("kind")
        return kind if res.ok and kind in EXPOSE_KINDS else UNKNOWN_KIND


def _kind_of(manifest: Manifest, name: str) -> str:
    spec = manifest.tokens.get(name)
    return spec.kind if spec is not None else "token"
