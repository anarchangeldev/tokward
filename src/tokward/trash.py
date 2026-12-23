"""`tok delete`, `tok resurrect`, `tok purge` and `tok list --deleted`: the trash.

A trash entry is one directory vault/trash/NAME-<UTC 20261112T101500Z>[.N]/ (mode 700)
holding every name-derived path of the deleted token (TokHome.name_paths: value file,
archive, staging, backups, state file) at its path relative to TOK_HOME, plus entry.toml:
a `[trash]` table (name, deleted_at, actor) and the removed `[tokens.NAME]` table exactly as
it was in tokens.toml, comments included. Values are only ever moved (os.rename, one
filesystem), never copied, so a value file is always in exactly one place.

`tok delete NAME` (to the trash), and what a rerun does after a crash
---------------------------------------------------------------------
  0. checks, nothing written: NAME in the manifest, no pending rotation (journal) and no
     unfinished rename involving NAME, the table can be removed and read back exactly (on
     a copy), the live maps render without NAME
  1. hold NAME's rotation lock (tokenops.name_lock); check again under it
  2. create the entry directory with the marker `deleting` (names only), then entry.toml
  3. os.rename each existing NAME path into the entry
  4. remove [tokens.NAME] from tokens.toml (other tables and comments untouched), save
  5. regenerate git-hosts, env.zsh, ssh_config (each one exposes use or that exists)
  6. audit `delete` (details {"trash": entry dir name})
  7. drop the marker
A rerun of `tok delete NAME` finds the `deleting` entry and finishes it: it writes a missing
entry.toml (only possible while NAME is still in the manifest), moves what is still in place
(a path present both in place and in the entry stops it: tok will not guess), and does 4-7
as needed. So a crash never leaves the value outside both the vault and the trash, and a
manifest entry whose value is in the trash always has `tok delete NAME` as the way forward.
While a delete (or resurrect) of NAME is unfinished, rotation, exposes, `tok edit` and
`tok add` of NAME are refused (`blocked_by`), and purge skips the entry.

`tok delete NAME --force`: the same checks; unlink every NAME path (no overwrite of the
bytes), then 4-6 (audit details {"force": true}). A crash leaves NAME in the manifest, so a
rerun of the same command finishes it.

`tok resurrect NAME`: the newest finished entry of NAME (or one with an unfinished
resurrect). Checks: NAME not in the manifest, no NAME path, journal or rename marker; the
table goes back in and the maps render (on a copy). Then: marker `restoring`, move each
path back, append the table to tokens.toml, regenerate the maps, audit `resurrect`, remove
entry.toml and the marker, remove the now-empty directories (rmdir only; anything
unexpected stays). A rerun finds the `restoring` entry and continues.

`tok purge`: removes finished entries for good (shutil.rmtree under NAME's lock), one audit
`purge` record per entry; entries with an unfinished delete or resurrect are skipped.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import tomlkit
from tomlkit.exceptions import ParseError

from tokward import rename as renaming
from tokward import tokenops
from tokward.atomic import atomic_write
from tokward.audit import current_actor
from tokward.context import Ctx
from tokward.manifest import Manifest, ManifestError, PluginRef, TokenSpec
from tokward.paths import TokHome, display

ENTRY_FILE = "entry.toml"
DELETING = "deleting"  # marker: a delete into this entry is unfinished
RESTORING = "restoring"  # marker: a resurrect from this entry is unfinished
_STAMP = "%Y%m%dT%H%M%SZ"
_DIR_RE = re.compile(r"^(?P<name>[a-z0-9_-]+)-(?P<ts>\d{8}T\d{6}Z)(?:\.(?P<n>\d+))?$")


class TrashError(Exception):
    """The operation was refused; nothing was changed. The message is safe to print."""


def _now() -> datetime:
    return datetime.now(UTC)


# ---- entries ---------------------------------------------------------------------------------


@dataclass
class Entry:
    path: Path
    name: str
    deleted: datetime
    seq: int

    @property
    def state(self) -> str:
        """`deleted`, or `deleting` / `restoring` while that operation is unfinished."""
        for marker in (DELETING, RESTORING):
            if (self.path / marker).exists():
                return marker
        return "deleted"

    def stored(self, home: TokHome, path: Path) -> Path:
        """Where the name-derived `path` lives inside this entry."""
        return self.path / path.relative_to(home.root)

    def text(self) -> str | None:
        try:
            return (self.path / ENTRY_FILE).read_text(encoding="utf-8")
        except FileNotFoundError:
            return None

    def spec(self) -> TokenSpec | None:
        """The saved manifest entry (no value; None when unreadable)."""
        text = self.text()
        if text is None:
            return None
        try:
            return Manifest(self.path / ENTRY_FILE, tomlkit.parse(text)).tokens.get(self.name)
        except (ParseError, ManifestError):
            return None

    def versions(self, home: TokHome) -> int:
        """Archived versions kept in the entry (counted by file name, never read)."""
        return _count_versions(self.stored(home, home.archive_dir(self.name)))


def _count_versions(directory: Path) -> int:
    return sum(1 for p in directory.glob("*.tkn") if p.is_file()) if directory.is_dir() else 0


def _audited(ctx: Ctx, action: str, name: str, entry: str) -> bool:
    """A record `action` for this trash entry exists already (a rerun after a crash that
    came after the audit step must not write a second one)."""
    return any(r.get("action") == action and isinstance(r.get("details"), dict)
               and r["details"].get("trash") == entry for r in ctx.audit.read(name))


def entries(home: TokHome, name: str | None = None) -> list[Entry]:
    """Trash entries, oldest first (only `name`'s when given)."""
    root = home.trash_root
    out = []
    for path in root.iterdir() if root.is_dir() else []:
        m = _DIR_RE.fullmatch(path.name)
        if not m or not path.is_dir() or path.is_symlink():
            continue
        if name is not None and m["name"] != name:
            continue
        deleted = datetime.strptime(m["ts"], _STAMP).replace(tzinfo=UTC)
        out.append(Entry(path, m["name"], deleted, int(m["n"] or 0)))
    return sorted(out, key=lambda e: (e.deleted, e.seq, e.name))


def names(home: TokHome) -> list[str]:
    return sorted({e.name for e in entries(home)})


def pending(home: TokHome) -> list[tuple[str, str]]:
    """(NAME, `deleting` | `restoring`) of every unfinished delete or resurrect."""
    return [(e.name, e.state) for e in entries(home) if e.state != "deleted"]


def blocked_by(home: TokHome, name: str) -> str | None:
    """Why `name` must not be rotated, exposed, edited or added now, or None."""
    for e in entries(home, name):
        if e.state == DELETING:
            return f"an unfinished delete of {name!r} is pending; finish it first: " \
                   f"tok delete {name}"
        if e.state == RESTORING:
            return f"an unfinished resurrect of {name!r} is pending; finish it first: " \
                   f"tok resurrect {name}"
    return None


def _new_entry(home: TokHome, name: str, now: datetime) -> Path:
    base = f"{name}-{now.strftime(_STAMP)}"
    path, n = home.trash_root / base, 1
    while tokenops.exists(path):
        n += 1
        path = home.trash_root / f"{base}.{n}"
    return path


def _private_dir(path: Path, top: Path) -> None:
    """Create `path` and its missing parents up to `top`, each mode 700."""
    missing = []
    for d in [path, *path.parents]:
        if d.is_dir():
            break
        missing.append(d)
        if d == top:
            break
    for d in reversed(missing):
        d.mkdir(mode=0o700)
        d.chmod(0o700)


def _marker(entry: Path, marker: str, name: str) -> None:
    atomic_write(entry / marker, (json.dumps({"name": name}) + "\n").encode(), 0o600)


def _rename_pending(home: TokHome, name: str) -> None:
    for old, new in renaming.pending(home):
        if name in (old, new):
            raise TrashError(f"an unfinished rename of {old!r} to {new!r} is pending; finish "
                             f"it first: tok rename {old} {new}")


def _rotation_pending(home: TokHome, name: str) -> None:
    if home.journal_file(name).exists():
        raise TrashError(f"a rotation of {name!r} is pending; finish it first with "
                         f"'tok set {name} --resume' or '--abort'")


# ---- delete ----------------------------------------------------------------------------------


@dataclass
class DeletePlan:
    name: str
    force: bool
    entry: Path | None  # the trash entry (None with --force)
    resuming: bool
    paths: list[Path]  # NAME paths still in place, to move (or unlink)
    manifest: bool  # [tokens.NAME] still to remove
    maps: list[Path]
    spec: TokenSpec | None  # the manifest entry (for the summary and the expose warnings)
    versions: int  # archived versions
    entry_text: str | None = None  # entry.toml still to write
    exposes: list[PluginRef] = field(default_factory=list)

    def steps(self, home: TokHome) -> list[str]:
        if self.force:
            out = [f"remove for good {display(p)}" for p in self.paths]
        else:
            out = [f"move {display(p)} -> {display(self.entry / p.relative_to(home.root))}"
                   for p in self.paths]
            if self.entry_text is not None:
                out.insert(0, f"save the tokens.toml entry to "
                              f"{display(self.entry / ENTRY_FILE)}")
        if self.manifest:
            out.append(f"remove [tokens.{self.name}] from {display(home.manifest)}")
        out += [f"regenerate {display(m)}" for m in self.maps]
        out.append(f"audit: delete {self.name}")
        return out


def plan_delete(ctx: Ctx, name: str, *, force: bool) -> DeletePlan:
    """Check everything and say what is left to do; writes nothing."""
    home, tokens = ctx.home, ctx.manifest.tokens
    _rotation_pending(home, name)
    _rename_pending(home, name)
    unfinished = [e for e in entries(home, name) if e.state != "deleted"]
    if any(e.state == RESTORING for e in unfinished):
        raise TrashError(f"an unfinished resurrect of {name!r} is pending; finish it first: "
                         f"tok resurrect {name}")
    resume = unfinished[-1] if unfinished else None
    if resume is not None and force:
        raise TrashError(f"an unfinished delete of {name!r} to the trash is pending; finish "
                         f"it first: tok delete {name} --yes")
    if resume is None and name not in tokens:
        raise TrashError(f"unknown token {name!r}")
    now = _now()
    header = {"name": name, "deleted_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
              "actor": current_actor()}
    without = ctx.manifest.copy()
    entry_text = None
    if name in tokens:
        try:  # on a throwaway copy: a refusal here comes before anything moves
            entry_text = without.remove_token(name, header)
        except ManifestError as e:
            raise TrashError(e.message) from None
    tokenops.check_maps(home, without, TrashError)
    in_place = [p for p in home.name_paths(name) if tokenops.exists(p)]
    entry = None if force else resume.path if resume else _new_entry(home, name, now)
    if resume is not None:
        both = [p for p in in_place if tokenops.exists(resume.stored(home, p))]
        if both:
            raise TrashError(f"{display(both[0])} exists both in place and in "
                             f"{display(resume.path)}; tok will not guess which one is right")
        if resume.text() is not None:
            entry_text = None
        elif entry_text is None:
            raise TrashError(f"{display(resume.path)} has no {ENTRY_FILE} and tokens.toml no "
                             f"[tokens.{name}]; check the trash entry by hand")
    spec = tokens.get(name) or (resume.spec() if resume else None)
    versions = _count_versions(home.archive_dir(name))
    if resume is not None:
        versions += resume.versions(home)
    return DeletePlan(
        name=name, force=force, entry=entry, resuming=resume is not None, paths=in_place,
        manifest=name in tokens, maps=[p for p, _, _ in tokenops.live_maps(home, without)],
        spec=spec, versions=versions, entry_text=entry_text,
        exposes=list(spec.expose) if spec else [])


def _remove_from_manifest(manifest: Manifest, name: str) -> None:
    manifest.remove_token(name)
    manifest.save()


def _unlink(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def delete(ctx: Ctx, name: str, *, force: bool) -> DeletePlan:
    """Delete NAME into the trash (or for good), or finish an interrupted delete; see the
    module docstring for the order."""
    plan_delete(ctx, name, force=force)  # refuse before the lock file is even created
    home = ctx.home
    with tokenops.name_lock(home, name, TrashError):
        p = plan_delete(ctx, name, force=force)
        if force:
            for path in p.paths:
                _unlink(path)
        else:
            entry = p.entry
            assert entry is not None
            if not p.resuming:
                # Built under a hidden name, then renamed: the entry appears with its marker
                # and entry.toml or not at all (a leftover .tmp holds no value).
                _private_dir(home.trash_root, home.vault_dir)
                tmp = home.trash_root / f".{entry.name}.tmp"
                if tmp.is_dir() and not tmp.is_symlink():
                    shutil.rmtree(tmp)
                tmp.mkdir(mode=0o700)
                tmp.chmod(0o700)
                _marker(tmp, DELETING, name)
                assert p.entry_text is not None
                atomic_write(tmp / ENTRY_FILE, p.entry_text.encode(), 0o600)
                os.rename(tmp, entry)
            elif p.entry_text is not None:
                atomic_write(entry / ENTRY_FILE, p.entry_text.encode(), 0o600)
            for path in p.paths:
                dst = entry / path.relative_to(home.root)
                _private_dir(dst.parent, entry)
                os.rename(path, dst)
        if p.manifest:
            _remove_from_manifest(ctx.manifest, name)
        tokenops.regenerate_maps(home, ctx.manifest)
        if force:
            ctx.audit.append("delete", token=name, details={"force": True})
        else:
            assert p.entry is not None
            if not _audited(ctx, "delete", name, p.entry.name):
                ctx.audit.append("delete", token=name, details={"trash": p.entry.name})
            (p.entry / DELETING).unlink(missing_ok=True)
    return p


# ---- resurrect -------------------------------------------------------------------------------


@dataclass
class ResurrectPlan:
    name: str
    entry: Entry
    resuming: bool
    moves: list[tuple[Path, Path]]  # stored -> original
    manifest: bool  # the table still to put back
    maps: list[Path]


def plan_resurrect(ctx: Ctx, name: str) -> ResurrectPlan:
    home, tokens = ctx.home, ctx.manifest.tokens
    found = entries(home, name)
    if not found:
        raise TrashError(f"no trash entry for {name!r} (tok list --deleted)")
    if any(e.state == DELETING for e in found):
        raise TrashError(f"an unfinished delete of {name!r} is pending; finish it first: "
                         f"tok delete {name}")
    restoring = [e for e in found if e.state == RESTORING]
    complete = [e for e in found if e.text() is not None]  # skips an emptied leftover
    if not restoring and not complete:
        raise TrashError(f"no complete trash entry for {name!r}: none has {ENTRY_FILE} "
                         f"(tok purge {name} removes the leftovers)")
    entry = restoring[-1] if restoring else complete[-1]
    _rotation_pending(home, name)
    _rename_pending(home, name)
    pairs = [(entry.stored(home, p), p) for p in home.name_paths(name)]
    if not restoring:
        if name in tokens:
            raise TrashError(f"token {name!r} exists; rename it first (tok rename {name} NEW), "
                             f"then run tok resurrect {name} again")
        taken = [p for p in [*home.name_paths(name), home.rename_file(name)]
                 if tokenops.exists(p)]
        if taken:
            raise TrashError(f"{display(taken[0])} exists; move it away first (tok rename, "
                             f"or tok add --adopt and tok rename)")
    else:
        both = [p for s, p in pairs if tokenops.exists(s) and tokenops.exists(p)]
        if both:
            raise TrashError(f"{display(both[0])} exists both in place and in "
                             f"{display(entry.path)}; tok will not guess which one is right")
    candidate = ctx.manifest.copy()
    text = entry.text()
    if name in tokens and text is not None:
        # Resuming after the insert, or someone registered NAME meanwhile (e.g. tok setup
        # adopting the value file): never drop the saved table unless it is the same one.
        try:
            same = ctx.manifest.table_data(name) == Manifest(
                entry.path / ENTRY_FILE, tomlkit.parse(text)).table_data(name)
        except (ParseError, ManifestError):
            same = False
        if not same:
            raise TrashError(
                f"tokens.toml has a [tokens.{name}] that differs from the one saved in "
                f"{display(entry.path / ENTRY_FILE)}; tok keeps the saved one. Compare them, "
                f"remove [tokens.{name}] from tokens.toml (or make it the same), then run "
                f"tok resurrect {name} again")
    if name not in tokens:
        if text is None:
            raise TrashError(f"{display(entry.path)} has no {ENTRY_FILE}; check it by hand")
        try:
            candidate.insert_token(name, text)
        except ManifestError as e:
            raise TrashError(e.message) from None
    tokenops.check_maps(home, candidate, TrashError)
    return ResurrectPlan(
        name=name, entry=entry, resuming=bool(restoring),
        moves=[(s, p) for s, p in pairs if tokenops.exists(s)],
        manifest=name not in tokens,
        maps=[p for p, _, _ in tokenops.live_maps(home, candidate)])


def _insert_into_manifest(manifest: Manifest, name: str, text: str) -> None:
    manifest.insert_token(name, text)
    manifest.save()


def _remove_empty_dirs(top: Path) -> list[Path]:
    """rmdir every empty directory under and including `top`; return what is left."""
    for d in sorted((p for p in top.rglob("*") if p.is_dir() and not p.is_symlink()),
                    key=lambda p: len(p.parts), reverse=True):
        try:
            d.rmdir()
        except OSError:
            pass
    try:
        top.rmdir()
        return []
    except OSError:
        return sorted(p for p in top.rglob("*") if not p.is_dir())


def resurrect(ctx: Ctx, name: str) -> tuple[ResurrectPlan, list[Path]]:
    """Put the newest trash entry of NAME back; returns the plan and files left behind."""
    plan_resurrect(ctx, name)
    home = ctx.home
    with tokenops.name_lock(home, name, TrashError):
        p = plan_resurrect(ctx, name)
        entry = p.entry
        if not p.resuming:
            _marker(entry.path, RESTORING, name)
        text = entry.text()
        for src, dst in p.moves:
            dst.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.rename(src, dst)
        if p.manifest:
            assert text is not None
            _insert_into_manifest(ctx.manifest, name, text)
        tokenops.regenerate_maps(home, ctx.manifest)
        if not _audited(ctx, "resurrect", name, entry.path.name):
            ctx.audit.append("resurrect", token=name, details={"trash": entry.path.name})
        # entry.toml goes only now: the table is in tokens.toml (inserted, or checked equal)
        (entry.path / ENTRY_FILE).unlink(missing_ok=True)
        (entry.path / RESTORING).unlink(missing_ok=True)
        left = _remove_empty_dirs(entry.path)
    return p, left


# ---- purge -----------------------------------------------------------------------------------


def to_purge(home: TokHome, name: str | None, older_than: int | None) -> tuple[
        list[Entry], list[Entry]]:
    """(entries to purge, unfinished entries skipped) for the filters."""
    chosen = entries(home, name)
    if older_than is not None:
        cutoff = _now() - timedelta(days=older_than)
        chosen = [e for e in chosen if e.deleted < cutoff]
    return ([e for e in chosen if e.state == "deleted"],
            [e for e in chosen if e.state != "deleted"])


def purge(ctx: Ctx, chosen: list[Entry],
          done: Callable[[Entry], None] | None = None) -> None:
    """Remove the entries for good, each under its token's lock, one audit record each."""
    for e in chosen:
        with tokenops.name_lock(ctx.home, e.name, TrashError):
            if not e.path.is_dir() or e.state != "deleted":
                continue  # gone, or picked up by a resurrect meanwhile
            shutil.rmtree(e.path)
        ctx.audit.append("purge", token=e.name, details={"trash": e.path.name})
        if done is not None:
            done(e)
