"""`tok rename OLD NEW`: the name is a token's identity, so everything derived from it follows.

Order, and what a rerun of the same `tok rename OLD NEW` does after a crash
---------------------------------------------------------------------------
  0. checks, nothing written: OLD in the manifest, NEW valid, different and not in the
     manifest, no NEW-named path (TokHome.name_paths, journal, rename marker), no pending
     rotation of OLD, the live maps render, and the manifest rename succeeds on a copy (so
     an entry tok cannot rename is refused before any file moves)
  1. hold OLD's rotation lock (TokHome.lock_file, like rotation.py); check again under it
  2. marker journal/OLD.rename = {"from", "to"} (names only). From here a rerun resumes.
  3. os.rename each existing OLD path to its NEW path (TokHome.name_paths order: archive,
     staging, backups, state, value file). Each move is one atomic rename on one
     filesystem, so the value file is always in exactly one place; nothing is copied or
     deleted.
  4. rename [tokens.OLD] to [tokens.NEW] in tokens.toml (comments, order kept), save
  5. regenerate git-hosts, env.zsh, ssh_config (each one exposes use or that exists)
  6. audit `rename` (token NEW, details from/to); older records stay under OLD
  7. drop the marker
A rerun finds the marker: a path existing under NEW only was moved by step 3; one existing
under both names stops the rename (tok will not guess which is right); with the manifest
already renamed (a crash after 4) only 5-7 remain. A marker naming another NEW refuses. While a marker exists, rotations, expose operations
and `tok edit` of OLD or NEW are refused (`blocked_by`).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from tokward import tokenops
from tokward.atomic import atomic_write
from tokward.context import Ctx
from tokward.manifest import Manifest, ManifestError
from tokward.paths import InvalidName, TokHome, display, validate_name
from tokward.builtin._words import names, replace_name
from tokward.tokenops import FILE_REF, RUN_REF

_MAX_SCAN = 4 * 1024 * 1024  # as the run-ref plugin reads


class RenameError(Exception):
    """The rename was refused; nothing was changed. The message is safe to print."""


@dataclass
class RenamePlan:
    old: str
    new: str
    resuming: bool  # a marker from an interrupted run exists
    moves: list[tuple[Path, Path]]  # OLD path -> NEW path, only those still to move
    manifest: bool  # [tokens.OLD] still to rename
    maps: list[Path]  # generated maps to regenerate
    file_refs: list[Path] = field(default_factory=list)  # consumers that read OLD.tkn
    # run-ref consumers: (path, whether the file or its pattern names OLD)
    run_refs: list[tuple[Path, bool]] = field(default_factory=list)
    # (expose index, pattern, pattern with OLD rewritten to NEW), set with the manifest rename
    pattern_rewrites: list[tuple[int, str, str]] = field(default_factory=list)

    def steps(self, home: TokHome) -> list[str]:
        out = [f"move {display(a)} -> {display(b)}" for a, b in self.moves]
        if self.manifest:
            out.append(f"rename [tokens.{self.old}] -> [tokens.{self.new}] in "
                       f"{display(home.manifest)}")
        if self.manifest:
            out += [f"set pattern of run-ref #{i + 1}: '{was}' -> '{now}'"
                    for i, was, now in self.pattern_rewrites]
        out += [f"regenerate {display(m)}" for m in self.maps]
        out.append(f"audit: rename {self.old} -> {self.new}")
        return out


def _read_marker(home: TokHome, name: str) -> dict | None:
    try:
        data = json.loads(home.rename_file(name).read_text())
    except FileNotFoundError:
        return None
    except ValueError:
        raise RenameError(f"the rename marker {display(home.rename_file(name))} is not "
                          "valid JSON; remove it after checking the vault by hand") from None
    if not isinstance(data, dict) or not isinstance(data.get("to"), str):
        raise RenameError(f"the rename marker {display(home.rename_file(name))} is not a "
                          "rename marker")
    return data


def blocked_by(home: TokHome, name: str) -> str | None:
    """Why `name` must not be rotated, exposed or edited now: an unfinished rename involving
    it (as OLD or NEW), or an unfinished delete or resurrect of it (tokward.trash), or None.
    Used by rotation, expose, `tok edit` and `tok add`."""
    for old, new in pending(home):
        if name in (old, new):
            return (f"an unfinished rename of {old!r} to {new!r} is pending; finish it first: "
                    f"tok rename {old} {new}")
    from tokward import trash  # trash imports this module

    return trash.blocked_by(home, name)


def pending(home: TokHome) -> list[tuple[str, str]]:
    """(OLD, NEW) of every unfinished rename."""
    out = []
    for path in home.rename_files():
        try:
            data = json.loads(path.read_text())
        except ValueError:
            continue
        if isinstance(data, dict) and isinstance(data.get("to"), str):
            out.append((path.stem, data["to"]))
    return out


def plan(ctx: Ctx, old: str, new: str) -> RenamePlan:
    """Check everything and say what is left to do; writes nothing."""
    home, tokens = ctx.home, ctx.manifest.tokens
    from tokward import trash  # trash imports this module

    for name in (old, new):
        blocked = trash.blocked_by(home, name)
        if blocked:
            raise RenameError(blocked)
    try:
        validate_name(new)
    except InvalidName:  # never echo it: it might be a pasted value
        raise RenameError("invalid new name: use lowercase letters, digits, '_' and '-'") from None
    if new == old:
        raise RenameError(f"{old!r} already has that name")
    marker = _read_marker(home, old)
    if marker is not None and marker["to"] != new:
        raise RenameError(f"an unfinished rename of {old!r} to {marker['to']!r} is pending; "
                          f"finish it first: tok rename {old} {marker['to']}")
    if home.journal_file(old).exists():
        raise RenameError(f"a rotation of {old!r} is pending; finish it first with "
                          f"'tok set {old} --resume' or '--abort'")
    pairs = list(zip(home.name_paths(old), home.name_paths(new)))
    if marker is None:
        if old not in tokens:
            raise RenameError(f"unknown token {old!r}")
        if new in tokens:
            raise RenameError(f"token {new!r} already exists")
        taken = [p for p in [*home.name_paths(new), home.journal_file(new),
                             home.rename_file(new)]
                 if p.exists() or p.is_symlink()]
        if taken:
            raise RenameError(f"{display(taken[0])} already exists; move it away first")
    else:
        if (old in tokens) == (new in tokens):
            raise RenameError(f"tokens.toml has {'both' if old in tokens else 'neither'} "
                              f"{old!r} and {new!r}; fix it by hand, then run the rename again")
        both = [b for a, b in pairs
                if (a.exists() or a.is_symlink()) and (b.exists() or b.is_symlink())]
        if both:
            raise RenameError(f"{display(both[0])} exists under both names; tok will not "
                              "guess which one is right")
    if old in tokens:
        try:  # on a throwaway copy: a refusal here comes before anything moves
            ctx.manifest.copy().rename_token(old, new)
        except ManifestError as e:
            raise RenameError(e.message) from None
    tokenops.check_maps(home, ctx.manifest, RenameError)
    spec = tokens.get(old) or tokens[new]
    refs = [Path(str(r.args["path"])).expanduser() for r in spec.expose
            if r.plugin == FILE_REF and isinstance(r.args.get("path"), str)]
    run_refs, rewrites = [], []
    for i, r in enumerate(spec.expose):
        if r.plugin != RUN_REF or not isinstance(r.args.get("path"), str):
            continue
        pattern = r.args.get("pattern")
        pattern = pattern if isinstance(pattern, str) else ""
        path = Path(r.args["path"]).expanduser()
        run_refs.append((path, names(pattern, old) or _file_names(path, old)))
        if old in tokens and names(pattern, old):
            rewrites.append((i, pattern, replace_name(pattern, old, new)))
    return RenamePlan(
        old=old, new=new, resuming=marker is not None,
        moves=[(a, b) for a, b in pairs if tokenops.exists(a)],
        manifest=old in tokens,
        maps=[path for path, _, _ in tokenops.live_maps(home, ctx.manifest)],
        file_refs=refs, run_refs=run_refs, pattern_rewrites=rewrites)


def _file_names(path: Path, name: str) -> bool:
    """Whether the text file at `path` names `name` as a whole word; False when unreadable."""
    try:
        with path.open("rb") as f:
            data = f.read(_MAX_SCAN)
    except OSError:
        return False
    return names(data.decode("utf-8", errors="replace"), name)


def _rename_manifest(manifest: Manifest, old: str, new: str,
                     rewrites: list[tuple[int, str, str]] = ()) -> None:
    """Rename the table and set the rewritten run-ref patterns, in one save (a resumed
    rename plans them again from the old entry)."""
    manifest.rename_token(old, new)
    for index, _, pattern in rewrites:
        manifest.set_expose_arg(new, index, "pattern", pattern)
    manifest.save()


def _regenerate_maps(home: TokHome, manifest: Manifest) -> None:
    tokenops.regenerate_maps(home, manifest)


def run(ctx: Ctx, old: str, new: str) -> RenamePlan:
    """Rename OLD to NEW (or finish an interrupted rename); see the module docstring."""
    plan(ctx, old, new)  # refuse before the lock file is even created
    home = ctx.home
    with tokenops.name_lock(home, old, RenameError):
        p = plan(ctx, old, new)
        if not p.resuming:
            home.journal_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            atomic_write(home.rename_file(old),
                         (json.dumps({"from": old, "to": new}) + "\n").encode(), 0o600)
        for src, dst in p.moves:
            dst.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.rename(src, dst)
        if p.manifest:
            _rename_manifest(ctx.manifest, old, new, p.pattern_rewrites)
        _regenerate_maps(home, ctx.manifest)
        ctx.audit.append("rename", token=new, details={"from": old, "to": new})
        home.rename_file(old).unlink(missing_ok=True)
    return p
