"""Which storage each token's value files use (security step 1), and converting them."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from tokward import tokenops, vaultcrypt
from tokward.manifest import Manifest
from tokward.paths import TokHome
from tokward.settings import Settings

if TYPE_CHECKING:
    from tokward.context import Ctx

Storage = Literal["plain", "sealed"]

# Exposes whose consumer reads vault/NAME.tkn itself: the file must stay plain. Not the list
# of exposes that make no copy (run-ref makes none either, but its consumer asks tok, so the token stays sealed).
IN_PLACE = ("ssh-config", "file-ref")


def effective_storage(home: TokHome, manifest: Manifest, settings: Settings,
                      name: str) -> tuple[Storage, str]:
    """The storage of token `name`'s value files and a short reason, first rule wins."""
    if not vaultcrypt.initialised(home):
        return "plain", "vault not initialised"
    spec = manifest.tokens.get(name)
    if spec is not None:
        for ref in spec.expose:
            if ref.plugin in IN_PLACE:
                return "plain", f"{ref.plugin} reads the file"
        if spec.storage == "plain":
            return "plain", "storage = plain"
        cls = spec.clearance
    else:
        cls = "D"
    if settings.enforce.get(cls, "sealed") == "plain":
        return "plain", f"class {cls} is plain"
    return "sealed", f"class {cls}"


class VaultSyncError(Exception):
    pass


def _usable(files: list[Path]) -> list[Path]:
    return [f for f in files if f.is_file() and not f.is_symlink()
            and not f.name.endswith(".intent") and not f.name.startswith(".tmp.")]


def token_value_files(home: TokHome, name: str) -> list[Path]:
    """Every existing file that holds a value of `name` in the token's own storage: the active
    file, staging and the archive."""
    files = [home.token_file(name), home.staging_file(name)]
    if home.archive_dir(name).is_dir():
        files += sorted(home.archive_dir(name).glob("*.tkn"))
    return _usable(files)


def backup_files(home: TokHome, name: str) -> list[Path]:
    """Template backups of `name` (not their .intent hashes): always sealed once the vault is
    initialised, whatever the token's storage (they hold old copies of foreign files)."""
    directory = home.token_backups_dir(name)
    return _usable(sorted(directory.glob("*"))) if directory.is_dir() else []


def trash_value_files(home: TokHome) -> list[Path]:
    """Value files inside trash entries (their .tkn files and template backups)."""
    root = home.trash_root
    if not root.is_dir() or root.is_symlink():
        return []
    return [f for f in sorted(root.rglob("*")) if f.is_file() and not f.is_symlink()
            and (f.suffix == ".tkn" or "backups" in f.relative_to(root).parts)
            and not f.name.endswith(".intent") and not f.name.startswith(".tmp.")]


def _needs(data: bytes, target: Storage) -> bool:
    return vaultcrypt.is_sealed(data) != (target == "sealed")


def convert_file(home: TokHome, path: Path, target: Storage) -> bool:
    """Rewrite `path` in the `target` form; False when it already is. The new bytes are opened
    again and compared with the old value before they replace the file atomically."""
    data = path.read_bytes()
    if not _needs(data, target):
        return False
    value = vaultcrypt.open_bytes(home, data)
    new = vaultcrypt.seal(home, value) if target == "sealed" else value
    if vaultcrypt.open_bytes(home, new) != value:
        raise VaultSyncError(f"converting {path.name} did not give the same value back; "
                             "nothing was replaced")
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp.")
    try:
        with os.fdopen(fd, "wb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(new)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)
    return True


def _pending(home: TokHome, files: list[Path], target: Storage) -> list[Path]:
    return [f for f in files if _needs(f.read_bytes(), target)]


def sync_token(ctx: Ctx, name: str, dry_run: bool = False) -> list[Path]:
    """Bring every value file of `name` to its effective storage; the paths converted (or,
    with dry_run, that would be). Holds the token's rotation lock."""
    target, _ = effective_storage(ctx.home, ctx.manifest, ctx.settings, name)
    backup_target: Storage = "sealed" if vaultcrypt.initialised(ctx.home) else "plain"

    def plan() -> list[tuple[Path, Storage]]:
        return ([(f, target) for f in token_value_files(ctx.home, name)]
                + [(f, backup_target) for f in backup_files(ctx.home, name)])

    pending = [f for f, t in plan() if _needs(f.read_bytes(), t)]
    if dry_run or not pending:
        return pending
    with tokenops.name_lock(ctx.home, name, VaultSyncError):
        return [f for f, t in plan() if convert_file(ctx.home, f, t)]


def sync_all(ctx: Ctx, dry_run: bool = False) -> dict[str, list[Path]]:
    """sync_token for every token with a value or a manifest entry, then the password
    fingerprint key and the trash (sealed once the vault is initialised). Keys of the result:
    token names, and "(fingerprint key)" / "(trash)"."""
    out: dict[str, list[Path]] = {}
    for name in sorted(set(ctx.manifest.tokens) | set(ctx.storage.names())):
        done = sync_token(ctx, name, dry_run)
        if done:
            out[name] = done
    target: Storage = "sealed" if vaultcrypt.initialised(ctx.home) else "plain"
    extra = {"(fingerprint key)": [ctx.home.fingerprint_key] if ctx.home.fingerprint_key.is_file()
             else [], "(trash)": trash_value_files(ctx.home)}
    for label, files in extra.items():
        files = _pending(ctx.home, files, target)
        if files and not dry_run:
            files = [f for f in files if convert_file(ctx.home, f, target)]
        if files:
            out[label] = files
    return out
