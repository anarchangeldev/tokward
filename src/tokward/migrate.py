"""Migration from the old flat TOK_HOME (default ~/.config/tokens) to layout C (task 16).

The old layout's paths come from `paths.LegacyHome`. The migration never deletes:

1. refuse while a rotation journal is pending in the old layout, or when the new home already
   holds a *different* file where a copy would go;
2. copy every file into its new place (modes kept, each file appears atomically, files that
   are already there byte for byte are skipped, so a re-run continues where a crash stopped);
3. verify: every copied file byte for byte (this covers the fingerprint of every .tkn in the
   root, archive and staging) and the file count of every archive directory;
4. regenerate generated/ (git-hosts, env.zsh, git helper) from the copied manifest;
5. retire the old layout to `<old>.migrated-<UTC ts>` (a rename; in place: the old top-level
   entries are moved there one by one), with a MIGRATED.txt note;
6. rewrite foreign config that points into the old layout, each after a backup: the helper
   entries of every global gitconfig file (GIT_CONFIG_GLOBAL, else ~/.gitconfig and the XDG
   file), the zshrc `source` line, and the daily job when its TOK_HOME is the old root.

Old-layout spellings (raw and resolved roots, so a symlinked ~/.config/tokens is covered) are
computed before step 5, while the old root still resolves; afterwards a retired symlink
(`<old>.migrated-<ts>` -> target) still yields its target.

A failure before step 5 leaves the old layout untouched and still in use (gitconfig and zshrc
are only changed in step 6). Steps 5-6 are re-run by `tok setup` while `pending()` reports
leftovers: an old layout, a stale helper entry, a zshrc line sourcing an old env.zsh, or a
daily job whose TOK_HOME is an old root.
"""

from __future__ import annotations

import glob
import hashlib
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from tokward import expose, gitenv, jobs
from tokward.manifest import Manifest, ManifestError
from tokward.paths import LegacyHome, TokHome, default_root, display, legacy_root
from tokward.settings import Settings, SettingsError
from tokward.system import get_system

_NEW_DIRS = ("config", "vault", "generated", "var")


class MigrationError(Exception):
    """The migration refused or failed verification; the message is safe to print."""


class OldLayout(LegacyHome):
    """The old flat layout plus what the migration derives from it."""

    def pending_journals(self) -> list[str]:
        d = self.journal_dir
        return sorted(p.stem for p in d.glob("*.json")) if d.is_dir() else []

    def plan(self, home: TokHome) -> list[tuple[Path, Path]]:
        """(old file, new file) for everything that moves; generated files are not copied."""
        pairs: list[tuple[Path, Path]] = []

        def tree(src: Path, dst: Path) -> None:
            if src.is_dir():
                pairs.extend((f, dst / f.relative_to(src))
                             for f in sorted(src.rglob("*")) if f.is_file())

        def single(src: Path, dst: Path) -> None:
            if src.is_file():
                pairs.append((src, dst))

        single(self.manifest, home.manifest)
        tree(self.templates_dir, home.templates_dir)
        tree(self.plugins_dir, home.plugins_dir)
        for f in self.token_files():
            single(f, home.token_file(f.stem))
        tree(self.archive_root, home.archive_root)
        tree(self.staging_dir, home.staging_dir)
        tree(self.backups_dir, home.backups_dir)  # .intent files stay next to the backups
        for f in sorted(self.state_dir.glob("*.json")):
            single(f, home.state_file(f.stem))
        tree(self.journal_dir, home.journal_dir)
        single(self.audit_log, home.audit_log)
        single(self.jobs_log, home.jobs_log)
        return pairs


@dataclass
class MigrationReport:
    old: Path
    home: Path
    copied: int = 0
    already_there: int = 0
    tokens: int = 0
    archived: int = 0
    retired: Path | None = None
    symlink_target: Path | None = None  # `old` was a symlink: the values stay in its target
    regenerated: list[str] = field(default_factory=list)
    gitconfig_backups: list[Path] = field(default_factory=list)
    zshrc_backup: Path | None = None
    job_reinstalled: Path | None = None
    notes: list[str] = field(default_factory=list)

    def summary(self) -> str:
        parts = []
        if self.copied or self.already_there:
            n = self.copied + self.already_there
            parts.append(f"moved {n} file{'s' if n != 1 else ''} from {self.old} to {self.home} "
                         f"({self.tokens} token{'s' if self.tokens != 1 else ''}, "
                         f"{self.archived} archived; verified)")
        if self.retired:
            link = (f" (a symlink; the old values are in {self.symlink_target})"
                    if self.symlink_target else "")
            parts.append(f"old layout kept as {self.retired}{link}")
        if self.regenerated:
            parts.append("regenerated " + ", ".join(self.regenerated))
        for saved in self.gitconfig_backups:
            parts.append(f"gitconfig helper rewritten (backup {saved})")
        if self.zshrc_backup:
            parts.append(f"zshrc source line rewritten (backup {self.zshrc_backup})")
        if self.job_reinstalled:
            parts.append(f"daily job reinstalled ({self.job_reinstalled})")
        return "; ".join(parts + self.notes) or "nothing to do"


# ---- detection -------------------------------------------------------------------------------


def _same(a: Path, b: Path) -> bool:
    return a.expanduser().resolve() == b.expanduser().resolve()


def _is_tok_layout(root: Path) -> bool:
    """Created by tok: an old layout always has tokens.toml at its root. A directory with only
    .tkn files (a hand-made setup from before tok) is not tok's to move."""
    return root.is_dir() and OldLayout(root).manifest.is_file()


def _candidates(home: TokHome) -> list[Path]:
    """~/.config/tokens only for the default home (a custom TOK_HOME, e.g. for an experiment,
    never pulls the real data in), then TOK_HOME itself (the flat layout, in place)."""
    legacy = [legacy_root()] if _same(home.root, default_root()) else []
    return [*legacy, home.root]


def find_old_layout(home: TokHome) -> Path | None:
    """The first candidate that holds an old tok layout (tokens.toml at its root)."""
    return next((c for c in _candidates(home) if _is_tok_layout(c)), None)


def find_unmanaged(home: TokHome) -> Path | None:
    """A candidate with .tkn files but no tokens.toml: tokens tok never managed. Migration
    leaves it alone; the user imports them by hand."""
    return next((c for c in _candidates(home) if c.is_dir() and not _is_tok_layout(c)
                 and OldLayout(c).token_files()), None)


def unmanaged_note(home: TokHome) -> str | None:
    found = find_unmanaged(home)
    return (f"found tokens not managed by tok in {found}; import them by hand "
            "(see README: Upgrade)") if found is not None else None


def pending(home: TokHome) -> list[str]:
    """What the migrate step would still do; empty when it is done."""
    out = []
    old = find_old_layout(home)
    if old is not None:
        out.append(f"move the old layout in {old} into {home.root}")
    roots = _old_roots(home)
    if any(_stale_keys(f, roots) for f in gitconfig_files()):
        out.append("point the gitconfig credential helper at "
                   f"{home.git_helper} (backup first)")
    if _stale_env_paths(home, roots):
        out.append(f"source {home.env_zsh} in {expose.zshrc_path()} (backup first)")
    if _stale_job(home, roots):
        out.append(f"reinstall the daily job with TOK_HOME={home.root}")
    return out


# ---- the migration -----------------------------------------------------------------------


def run(home: TokHome, old: Path) -> MigrationReport:
    """Migrate the old layout at `old` into `home` (see the module docstring)."""
    layout = OldLayout(old)
    report = MigrationReport(old=old, home=home.root)
    journals = layout.pending_journals()
    if journals:
        raise MigrationError(
            f"a rotation is unfinished in the old layout ({', '.join(journals)}); finish it "
            "first with the tok version that started it: 'tok set NAME --resume' or "
            "'tok set NAME --abort'")
    roots = _old_roots(home, old)  # before the retire: the old root must still resolve
    refs = foreign_references(home, _spellings_of(old))
    if refs:
        raise MigrationError(
            f"these places refer into the old layout {old} and tok cannot rewrite them; "
            "nothing was copied:\n" + "\n".join(f"  {r}" for r in refs)
            + "\npoint them elsewhere (or remove them), then run 'tok setup' again")
    _validate(layout, home, old)
    in_place = _same(old, home.root)
    pairs = layout.plan(home)
    conflicts = [(src, dst) for src, dst in pairs
                 if (dst.exists() or dst.is_symlink()) and not _copied(src, dst, home)]
    if conflicts:
        raise MigrationError(_conflict_message(conflicts, home, old))
    home.ensure()
    if old.is_symlink():
        report.symlink_target = old.resolve()

    for src, dst in pairs:
        if dst.exists():
            report.already_there += 1
            continue
        _copy_file(src, dst, home.root)
        report.copied += 1
    home.ensure()  # 0o700 directories, 0o600 values
    _verify(layout, home, pairs, report)
    report.regenerated = regenerate(home)
    # Foreign config first, while both helpers exist: git never points at a missing one.
    finish(home, report, roots)

    target = _retire(old, home, in_place)
    report.retired = target
    try:
        _write_note(target, old, home)
    except OSError as e:
        report.notes.append(f"could not write {target / 'MIGRATED.txt'} ({e.strerror})")
    return report


def _validate(layout: OldLayout, home: TokHome, old: Path) -> None:
    """Load the old manifest with the new rules and render the generated files in memory,
    before anything is copied: a manifest this tok rejects must stay where it is."""
    try:
        manifest = Manifest.load(layout.manifest, Settings.load(home))
        expose.render_git_hosts(home, manifest)
        expose.render_env_zsh(home, manifest)
    except (ManifestError, SettingsError) as e:
        problem = str(e)
    except (expose.GitHostConflict, expose.EnvFileError) as e:
        problem = f"{display(layout.manifest)}: {e}"
    else:
        return
    raise MigrationError(f"{problem}; nothing was copied and the old layout in {old} is "
                         "untouched. Fix it there, then run 'tok setup' again")


def finish(home: TokHome, report: MigrationReport | None = None,
           roots: list[Path] | None = None) -> MigrationReport:
    """Rewrite the foreign config that still points into an old layout (re-runnable)."""
    report = report or MigrationReport(old=legacy_root(), home=home.root)
    roots = roots if roots is not None else _old_roots(home)
    if not report.regenerated and not home.git_helper.is_file() and home.manifest.exists():
        report.regenerated = regenerate(home)
    report.gitconfig_backups = _rewrite_gitconfig(home, roots)
    report.zshrc_backup = _rewrite_zshrc(home, roots)
    if _stale_job(home, roots):
        try:
            report.job_reinstalled = jobs.install(home, Settings.load(home))
        except (RuntimeError, OSError, subprocess.CalledProcessError) as e:
            # e.g. tok not on PATH or the job manager failing: the data is migrated already, so
            # this is a note ('tok jobs install' later), never a failed step after the retire
            report.notes.append(f"daily job not reinstalled ({e})")
    return report


def _is_value_file(dst: Path, home: TokHome) -> bool:
    return dst.is_relative_to(home.vault_dir)


def _conflict_message(conflicts: list[tuple[Path, Path]], home: TokHome, old: Path) -> str:
    lines = [(f"{home.root} already holds different files; nothing was copied over them and "
              f"the old layout in {old} is untouched:")]
    for src, dst in conflicts[:10]:
        if _is_value_file(dst, home):
            new_is_newer = dst.lstat().st_mtime >= src.lstat().st_mtime  # dangling links too
            newer = "the new-home file" if new_is_newer else "the old file"
            lines.append(
                f"  {dst} (new home) differs from {src} (old layout); {newer} is newer. Keep "
                f"the new-home value, tok uses it now: move {src} aside (e.g. rename it to "
                f"{src.name}.old), never the new one")
        elif dst in (home.audit_log, home.jobs_log):
            lines.append(
                f"  {dst} (new home) is not a continuation of {src}: move {dst} aside (e.g. "
                f"rename it to {dst.name}.new). The old history is copied, and kept in "
                f"{old.name}.migrated-<ts> too")
        else:
            lines.append(f"  {dst} differs from {src}: move one of them aside")
    if len(conflicts) > 10:
        lines.append(f"  ... and {len(conflicts) - 10} more")
    lines.append("then run 'tok setup' again")
    return "\n".join(lines)


def regenerate(home: TokHome) -> list[str]:
    """Write generated/ from the manifest: git-hosts, env.zsh and the git helper."""
    from tokward.builtin.expose.git_helper import install_helper

    manifest = Manifest.load(home.manifest, Settings.load(home))
    expose.regenerate_git_hosts(home, manifest)
    expose.write_env_zsh(home, manifest)
    install_helper(home)
    return [str(p.relative_to(home.root)) for p in (home.git_hosts, home.env_zsh, home.git_helper)]


# ---- copy and verify ---------------------------------------------------------------------


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _same_bytes(a: Path, b: Path) -> bool:
    try:
        return a.is_file() and b.is_file() and _sha(a) == _sha(b)
    except OSError:
        return False


def _copied(src: Path, dst: Path, home: TokHome) -> bool:
    """`dst` holds `src`: the same bytes, or for the append-only logs the same bytes followed by
    records written since (tok used the new home between a crash and the re-run)."""
    if _same_bytes(src, dst):
        return True
    if dst not in (home.audit_log, home.jobs_log):
        return False
    try:
        old = src.read_bytes()
        with dst.open("rb") as f:
            return f.read(len(old)) == old
    except OSError:
        return False


def _private_parents(path: Path, root: Path) -> None:
    missing = []
    d = path.parent
    while d != root and not d.is_dir():
        missing.append(d)
        d = d.parent
    expose.private_dirs(*reversed(missing))


def _copy_file(src: Path, dst: Path, root: Path) -> None:
    """Copy with mode and times; `dst` appears complete or not at all, never overwritten."""
    _private_parents(dst, root)
    tmp = dst.with_name(f".migrate-tmp.{dst.name}")
    shutil.copy2(src, tmp)
    with tmp.open("rb") as f:
        os.fsync(f.fileno())
    try:
        os.link(tmp, dst)
    finally:
        tmp.unlink()


def _verify(layout: OldLayout, home: TokHome, pairs: list[tuple[Path, Path]],
            report: MigrationReport) -> None:
    bad = [str(src.relative_to(layout.root)) for src, dst in pairs if not _copied(src, dst, home)]
    if bad:
        raise MigrationError(f"verification failed for {', '.join(bad[:5])}; the old layout "
                             f"in {layout.root} is untouched")
    report.tokens = sum(1 for src, _ in pairs if src.parent == layout.root
                        and src.suffix == ".tkn")
    archive = layout.archive_root
    for d in sorted(archive.iterdir()) if archive.is_dir() else []:
        if not d.is_dir():
            continue
        old_files = sorted(f.name for f in d.iterdir() if f.is_file())
        new_dir = home.archive_dir(d.name)
        new_files = ({f.name for f in new_dir.iterdir() if f.is_file()}
                     if new_dir.is_dir() else set())
        if not set(old_files) <= new_files:
            raise MigrationError(f"verification failed: archive of {d.name!r} has "
                                 f"{len(old_files)} files, {len(new_files)} after the copy")
        report.archived += len(old_files)


# ---- retire ------------------------------------------------------------------------------------


def _retired_name(old: Path) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    for i in range(1000):
        target = old.with_name(f"{old.name}.migrated-{stamp}" + (f"-{i}" if i else ""))
        if not target.exists():
            return target
    raise MigrationError(f"no free name for {old}.migrated-{stamp}")


def _move_away(src: Path, dst: Path) -> None:
    os.rename(src, dst)


def _retire(old: Path, home: TokHome, in_place: bool) -> Path:
    """Rename the old layout out of the way (in place: move its entries); never delete."""
    target = _retired_name(old)
    if not in_place:
        _move_away(old, target)
        return target
    target.mkdir(mode=0o700)
    target.chmod(0o700)
    # tokens.toml last: while it is there, a crash in between leaves a detectable old layout
    entries = sorted((e for e in old.iterdir() if e.name not in _NEW_DIRS),
                     key=lambda e: (e.name == "tokens.toml", e.name))
    for entry in entries:
        _move_away(entry, target / entry.name)
    return target


def _write_note(target: Path, old: Path, home: TokHome) -> None:
    when = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%SZ")
    text = (
        f"This is the old tok home {old}, retired by 'tok setup' on {when}.\n"
        f"Everything was copied to {home.root} and verified before it was moved here:\n\n"
        "  tokens.toml, templates/, plugins/                  -> config/\n"
        "  *.tkn, archive/, staging/, state/backups/          -> vault/\n"
        "  state/*.json, journal/, audit.log, state/jobs.log  -> var/\n"
        "  env.zsh, git-hosts, bin/                           regenerated in generated/\n\n"
        "This directory still holds token values (the *.tkn files, archive/ and the backups).\n"
        "tok never reads it again and never deletes it: remove it yourself once you are sure.\n")
    path = target / "MIGRATED.txt"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)


# ---- foreign config: gitconfig and zshrc -------------------------------------------------------


def _git_file(path: Path, *args: str) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(["git", "config", "--file", str(path), *args], check=False,
                              env=gitenv.clean(), capture_output=True, text=True)
    except OSError:  # no git: nothing can point at the helper
        return None


def gitconfig_files() -> list[Path]:
    """The global config files git reads that exist: GIT_CONFIG_GLOBAL alone when set, else
    ~/.gitconfig and $XDG_CONFIG_HOME/git/config (default ~/.config/git/config)."""
    env = os.environ.get("GIT_CONFIG_GLOBAL")
    if env:
        candidates = [Path(env)]
    else:
        xdg = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        candidates = [Path.home() / ".gitconfig", xdg / "git" / "config"]
    return [p.resolve() if p.is_symlink() else p for p in candidates if p.is_file()]


def _helper_keys(path: Path) -> list[str]:
    proc = _git_file(path, "--get-regexp", r"^credential\..*\.helper$")
    if proc is None or proc.returncode != 0:
        return []
    return list(dict.fromkeys(line.split(" ", 1)[0] for line in proc.stdout.splitlines()
                              if line.strip()))


def _get_all(path: Path, key: str) -> list[str]:
    proc = _git_file(path, "--get-all", key)
    return proc.stdout.splitlines() if proc is not None and proc.returncode == 0 else []


def _old_roots(home: TokHome, extra: Path | None = None) -> list[Path]:
    """Every spelling of where an old layout of this home lived: ~/.config/tokens (only for
    the default home), TOK_HOME itself (the flat layout) and `extra`, each raw and resolved,
    plus the target of a retired symlink (`<root>.migrated-<ts>` -> target)."""
    bases = [legacy_root()] if _same(home.root, default_root()) else []
    bases += [home.root] + ([extra] if extra is not None else [])
    out: list[Path] = []
    for base in bases:
        out.append(base)
        if base.exists():
            out.append(base.resolve())
        for retired in base.parent.glob(glob.escape(base.name) + ".migrated-*"):
            if retired.is_symlink():
                out.append(retired.resolve())
    return list(dict.fromkeys(out))


def _stale_values(roots: list[Path]) -> set[str]:
    """gitconfig helper values that run the git helper of an old layout, in any spelling."""
    from tokward.builtin.expose.git_helper import helper_value

    out: set[str] = set()
    for root in roots:
        old = OldLayout(root).git_helper
        forms = expose.spellings(old)
        out |= {helper_value(old), *forms, *(f"!{f}" for f in forms)}
    return out


def _stale_keys(path: Path, roots: list[Path]) -> list[str]:
    stale = _stale_values(roots)
    return [k for k in _helper_keys(path) if any(v in stale for v in _get_all(path, k))]


def _rewrite_gitconfig(home: TokHome, roots: list[Path]) -> list[Path]:
    """Point every old helper entry at the current helper, in the file where it lives;
    each changed file is backed up first. Returns the backups."""
    from tokward.builtin.expose.git_helper import helper_value
    from tokward.setup import backup  # setup imports this module

    current = helper_value(home.git_helper)
    stale = _stale_values(roots)
    saved = []
    for path in gitconfig_files():
        keys = _stale_keys(path, roots)
        if not keys:
            continue
        saved.append(backup(path))
        for key in keys:
            values = _get_all(path, key)
            # Add the new value first, then drop each old one: a failure in between leaves
            # both, never a key without a helper.
            if current not in values:
                proc = _git_file(path, "--add", key, current)
                if proc is None or proc.returncode != 0:
                    raise MigrationError(f"git config --file {path} --add {key} failed")
            for v in dict.fromkeys(v for v in values if v in stale):
                proc = _git_file(path, "--fixed-value", "--unset-all", key, v)
                if proc is None or proc.returncode != 0:
                    raise MigrationError(f"git config --file {path} --unset-all {key} failed")
    return saved


def _old_env_paths(home: TokHome, roots: list[Path]) -> list[Path]:
    paths = [OldLayout(root).env_zsh for root in roots]
    return [p for p in dict.fromkeys(paths) if not _same(p, home.env_zsh)]


def _stale_env_paths(home: TokHome, roots: list[Path]) -> list[Path]:
    return [p for p in _old_env_paths(home, roots) if expose.zshrc_mentions(p)]


def _replacements(old: Path, new: Path) -> list[tuple[str, str]]:
    """(old spelling, new spelling) for every form `zshrc_mentions` recognizes; longest
    first, so a quoted form is replaced before the bare path inside it."""
    old_forms, new_forms = expose.spellings(old), expose.spellings(new)
    raw = str(new)
    if len(new_forms) < len(old_forms):  # old under $HOME, new not: spell the new path out
        new_forms = new_forms + [raw, raw, raw, f'"{raw}"', f'"{raw}"']
    pairs = list(zip(old_forms, new_forms))
    return sorted(pairs, key=lambda p: len(p[0]), reverse=True)


def _rewrite_zshrc(home: TokHome, roots: list[Path]) -> Path | None:
    """Replace the old env.zsh path in active zshrc lines by the new one. Backed up and
    written only when the content changes; bytes that are not UTF-8 survive."""
    from tokward.setup import _real, _write_keeping_mode, backup

    stale = _stale_env_paths(home, roots)
    if not stale:
        return None
    zshrc = _real(expose.zshrc_path())
    text = zshrc.read_bytes().decode("utf-8", "surrogateescape")
    out = []
    for line in text.splitlines(keepends=True):
        if not line.lstrip().startswith("#"):
            for old in stale:
                for a, b in _replacements(old, home.env_zsh):
                    line = line.replace(a, b)
        out.append(line)
    new_text = "".join(out)
    if new_text == text:
        return None
    saved = backup(zshrc)
    _write_keeping_mode(zshrc, new_text.encode("utf-8", "surrogateescape"), 0o644)
    return saved


def _stale_job(home: TokHome, roots: list[Path]) -> bool:
    """The daily job is installed with TOK_HOME set to an old root."""
    job = get_system().daily_job(jobs.LABEL)
    env = job.get("EnvironmentVariables") if isinstance(job, dict) else None
    value = env.get("TOK_HOME") if isinstance(env, dict) else None
    if not isinstance(value, str) or _same(Path(value), home.root):
        return False
    return any(_same(Path(value), r) for r in roots)


# ---- references tok cannot rewrite ---------------------------------------------------------


def _root_forms(root: Path) -> list[str]:
    raw = str(root)
    forms = [raw]
    home = str(Path.home())
    if raw.startswith(home + "/"):
        rest = raw[len(home):]
        forms += ["~" + rest, "$HOME" + rest, "${HOME}" + rest]
    return forms


def _zsh_startup_files() -> list[Path]:
    base = Path(os.environ.get("ZDOTDIR") or Path.home()).expanduser()
    files = [base / n for n in (".zshenv", ".zprofile", ".zshrc", ".zlogin")]
    files.append(expose.zshrc_path())
    out: list[Path] = []
    for f in files:
        if f.is_file() and all(not _same(f, o) for o in out):
            out.append(f)
    return out


def _first_line(path: Path, needles: list[str]) -> str:
    try:
        lines = path.read_bytes().decode("utf-8", "surrogateescape").splitlines()
    except OSError:
        return "?"
    for i, line in enumerate(lines, 1):
        if any(n and n in line for n in needles):
            return str(i)
    return "?"


def _spellings_of(old: Path) -> list[Path]:
    return list(dict.fromkeys([old, old.resolve()] if old.exists() else [old]))


def foreign_references(home: TokHome, roots: list[Path]) -> list[str]:
    """`file:line` of every reference into the old root (`roots`: its raw and resolved path)
    that migrate will not rewrite: in the global git config (includes followed) anything but
    tok's own helper entry, in the zsh startup files anything but the env.zsh source line.
    Paths into the new layout (in place: the same root) are fine. Never shows a value."""
    from tokward.builtin.expose.git_helper import helper_value

    forms = [f for r in roots for f in _root_forms(r)]
    pattern = re.compile("|".join(re.escape(f) + r"(?![\w.-])" for f in forms))
    new = sorted({f for d in (home.config_dir, home.vault_dir, home.generated_dir, home.var_dir)
                  for f in _root_forms(d)}, key=len, reverse=True)

    def outside_new(text: str) -> str:
        for f in new:
            text = text.replace(f, "")
        return text

    own_helpers = _stale_values(roots) | {helper_value(home.git_helper)}
    out: list[str] = []
    try:
        proc = subprocess.run(["git", "config", "--global", "--includes", "--list",
                               "--show-origin"], check=False, env=gitenv.clean(),
                              capture_output=True, text=True)
        listing = proc.stdout.splitlines() if proc.returncode == 0 else []
    except OSError:
        listing = []
    for line in listing:
        origin, _, kv = line.partition("\t")
        key, _, value = kv.partition("=")
        if not (pattern.search(outside_new(key)) or pattern.search(outside_new(value))):
            continue
        if re.fullmatch(r"credential\..*\.helper", key) and value in own_helpers:
            continue
        where = origin.removeprefix("file:")
        lineno = _first_line(Path(where), [value, *forms]) if origin.startswith("file:") else "?"
        out.append(f"{where}:{lineno} ({key})")
    env_forms = sorted({f for r in roots for f in expose.spellings(OldLayout(r).env_zsh)},
                       key=len, reverse=True)
    for path in _zsh_startup_files():
        text = path.read_bytes().decode("utf-8", "surrogateescape")
        for i, line in enumerate(text.splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            rest = outside_new(line)
            for f in env_forms:
                rest = rest.replace(f, "")
            if pattern.search(rest):
                out.append(f"{path}:{i}")
    return list(dict.fromkeys(out))
