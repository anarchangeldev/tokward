"""The tok home in one encrypted file: `tok export`, `tok import` and `tok backup`.

    tokward-backup/1
    {"created": ..., "tok": ..., "recovery": LENGTH, "payload": LENGTH}
    <vault/.recovery: the vault key sealed with the recovery passphrase>
    <a tar of config/, vault/ and var/, sealed with age to the vault key>
    <HMAC-SHA256 of everything above, keyed from the vault key>

The passphrase opens the key and the key opens the rest, so the daily backup asks nothing. The
vault key's public half is no secret: the HMAC is what tells a backup tok made from one that
somebody else sealed (config/ may hold plugins, which tok runs).
"""

from __future__ import annotations

import errno
import hashlib
import hmac
import importlib.metadata
import io
import json
import os
import re
import resource
import secrets
import shutil
import stat
import tarfile
import tempfile
from collections.abc import Iterator
from contextlib import ExitStack, suppress
from datetime import UTC, date, datetime
from pathlib import Path, PurePosixPath
from typing import Any

import tomlkit
from pyrage import DecryptError, decrypt, passphrase, x25519

from tokward import tokenops, vaultcrypt
from tokward.atomic import atomic_write, sync_dir
from tokward.audit import AuditLog
from tokward.context import Ctx
from tokward.manifest import Manifest
from tokward.paths import TokHome, display
from tokward.settings import Settings
from tokward.state import StateCorrupt, StateStore
from tokward.system import LockBusy, get_system

MAGIC = b"tokward-backup/1\n"
SUFFIX = ".tokbackup"
PARTS = ("config", "vault", "var")  # generated/ is made again
KEEP_QUIET_DAYS = 3  # a disk may be unplugged for a while
FAILED, INCOMPLETE = "failed", "incomplete"  # what the user was already told about
_MAC = hashlib.sha256().digest_size
_ATTEMPTS = 3
_FILE_RE = re.compile(r"tokward-([0-9a-f]{8})-(\d{8}T\d{6}Z)(?:-(\d+))?\.tokbackup")
_CHANGED = "the backup was changed or damaged; nothing was restored"

Entry = tuple[str, int, bytes]  # path in the tok home, mode, content


class BackupError(Exception):
    pass


# ---- the file format --------------------------------------------------------------------------


def pack(entries: list[Entry]) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name, mode, data in entries:
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), mode
            tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


def unpack(data: bytes) -> list[Entry]:
    """Only regular files below config/, vault/ and var/; anything else fails."""
    entries = []
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as tar:
            for info in tar:
                path = PurePosixPath(info.name)
                if (not info.isreg() or path.is_absolute() or ".." in path.parts
                        or len(path.parts) < 2 or path.parts[0] not in PARTS):
                    raise BackupError(f"unexpected entry in the backup: {info.name!r}")
                # Only the owner's bits: a plugin stays executable, nothing opens up to others.
                entries.append((str(path), 0o700 if info.mode & 0o100 else 0o600,
                                tar.extractfile(info).read()))
    except tarfile.TarError:
        raise BackupError(_CHANGED) from None
    return entries


def join(header: dict, recovery: bytes, payload: bytes, mac: bytes) -> bytes:
    line = json.dumps(header | {"recovery": len(recovery), "payload": len(payload)},
                      sort_keys=True).encode() + b"\n"
    return MAGIC + line + recovery + payload + mac


def split(data: bytes) -> tuple[dict, bytes, bytes, bytes]:
    if not data.startswith(MAGIC):
        raise BackupError("this is not a tok backup")
    line, _, rest = data[len(MAGIC):].partition(b"\n")
    try:
        header = json.loads(line)
        r, p = header["recovery"], header["payload"]
        if type(r) is not int or type(p) is not int or r < 0 or p < 0:
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise BackupError(_CHANGED) from None
    if len(rest) != r + p + _MAC:
        raise BackupError(_CHANGED)
    return header, rest[:r], rest[r:r + p], rest[r + p:]


def _mac(secret: str, data: bytes) -> bytes:
    key = hmac.digest(secret.encode(), b"tokward-backup/1 mac", "sha256")
    return hmac.digest(key, data, "sha256")


# ---- export -----------------------------------------------------------------------------------


def _files(home: TokHome) -> Iterator[tuple[str, Path]]:
    """Every file a backup holds. config/ may be a link into a dotfiles repository, so links
    are followed and its .git is left out. What cannot be read raises: a file silently left
    out would be missed only on the day of the restore."""
    for part in PARTS:
        if home.part(part).is_dir():
            yield from _walk(home, home.part(part), PurePosixPath(part), ())


def _walk(home: TokHome, top: Path, name: PurePosixPath,
          above: tuple[str, ...]) -> Iterator[tuple[str, Path]]:
    real = os.path.realpath(top)
    if real in above:
        return  # a link back up
    in_config, in_var = name.parts[0] == "config", name.parts[0] == "var"
    for entry in sorted(os.scandir(top), key=lambda e: e.name):
        path = Path(entry.path)
        if (entry.name == ".DS_Store" or path in (home.scratch_dir, home.jobs_log)
                or (in_config and (entry.name == ".git" or entry.name.endswith(SUFFIX)))
                or (in_var and entry.name.endswith(".lock"))):
            continue
        if entry.is_dir():
            yield from _walk(home, path, name / entry.name, (*above, real))
        elif entry.is_file():
            yield str(name / entry.name), path
        elif entry.is_symlink():
            raise BackupError(f"{display(path)} is a link to something that is not there (is the "
                              "disk connected?); a backup without it would be incomplete")


def _allow_files(count: int) -> None:
    """One lock per token stays open; launchd starts jobs with a limit of 256 files."""
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    want = count + 128
    if soft != resource.RLIM_INFINITY and soft < want:
        top = want if hard == resource.RLIM_INFINITY else min(want, hard)
        with suppress(ValueError, OSError):
            resource.setrlimit(resource.RLIMIT_NOFILE, (top, hard))


def _snapshot(ctx: Ctx) -> list[Entry]:
    """The files as they were at one moment: every token's lock and the audit lock are held."""
    home = ctx.home
    _allow_files(len(ctx.manifest.tokens))
    for _ in range(_ATTEMPTS):
        with ExitStack() as held:
            for name in sorted(ctx.manifest.tokens):
                held.enter_context(tokenops.name_lock(home, name, BackupError))
            home.audit_log.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            held.enter_context(get_system().file_lock(ctx.audit.lock_path))
            try:
                before = [(n, p.stat().st_mtime_ns) for n, p in _files(home)]
                entries = [(n, stat.S_IMODE(p.stat().st_mode), p.read_bytes())
                           for n, p in _files(home)]
                after = [(n, p.stat().st_mtime_ns) for n, p in _files(home)]
            except FileNotFoundError:
                continue  # a file was replaced meanwhile
            except OSError as e:
                raise BackupError(f"cannot read {display(Path(e.filename or home.root))}: "
                                  f"{e.strerror}") from None
            if before == after and [n for n, _ in after] == [n for n, _, _ in entries]:
                return entries
    raise BackupError("the tok home keeps changing; try again in a moment")


def create(ctx: Ctx, now: datetime) -> tuple[bytes, list[str]]:
    """The backup file's content, opened again and compared, and what is missing in it."""
    home = ctx.home
    if not vaultcrypt.initialised(home):
        raise BackupError("a backup needs the encrypted vault; run 'tok setup' first")
    if not home.recovery_file.is_file():
        raise BackupError("a backup opens with your recovery passphrase and none is set; run "
                          "'tok vault recovery --passphrase' first")
    identity = vaultcrypt.identity(home)
    if str(identity.to_public()) != str(vaultcrypt.recipient(home)):
        raise BackupError("the vault key in the Keychain does not match this vault; put the right "
                          "one back with 'tok vault recover'")
    entries = _snapshot(ctx)
    content = pack(entries)
    payload = vaultcrypt.seal(home, content)
    recovery = next(data for name, _, data in entries if name == "vault/.recovery")
    header = {"created": now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
              "tok": importlib.metadata.version("tokward")}
    body = join(header, recovery, payload, b"")
    data = body + _mac(str(identity), body)
    if decrypt(split(data)[2], [identity]) != content or unpack(content) != [
            (n, 0o700 if m & 0o100 else 0o600, d) for n, m, d in entries]:
        raise BackupError("the backup did not open as written; nothing was saved")
    have = {name for name, _, _ in entries}
    missing = [f"{name} has no value, so the backup has none either"
               for name, spec in ctx.manifest.tokens.items()
               if not spec.retired and f"vault/{name}.tkn" not in have]
    missing += [f"{name} does not open with the vault key, in the backup neither"
                for name, _, content in entries
                if name.startswith("vault/") and not name.startswith("vault/.recovery")
                and vaultcrypt.is_sealed(content) and not _opens(identity, content)]
    return data, missing if len(missing) <= 6 else [*missing[:5], f"and {len(missing) - 5} more"]


def _opens(identity: x25519.Identity, sealed: bytes) -> bool:
    try:
        decrypt(sealed, [identity])
        return True
    except DecryptError:
        return False


def write(ctx: Ctx, path: Path, now: datetime) -> list[str]:
    """Create the backup at `path` (which must not exist) and read it back; returns warnings."""
    path = path.expanduser().absolute()
    _outside(ctx.home, path)
    if not path.parent.is_dir():
        raise BackupError(f"{display(path.parent)} does not exist")
    if path.exists() or path.is_symlink():
        raise BackupError(f"{display(path)} already exists; pick another name")
    data, warnings = create(ctx, now)
    atomic_write(path, data, 0o600)
    if path.read_bytes() != data:
        path.unlink(missing_ok=True)
        raise BackupError(f"{display(path)} did not read back as written; it was removed")
    return warnings


def _outside(home: TokHome, path: Path) -> None:
    """Compares the directories themselves: links and letter case do not fool it."""
    inside = [d for d in (home.root, *(home.part(p) for p in PARTS)) if d.exists()]
    for parent in (path, *path.resolve().parents):
        if parent.exists() and any(os.path.samefile(parent, d) for d in inside):
            raise BackupError(f"{display(path)} is inside the tok home; a backup belongs elsewhere")


# ---- backup to a folder -------------------------------------------------------------------------


def _state(ctx: Ctx) -> dict:
    """What tok remembers about backups on this Mac. An unreadable state file is set aside: it
    must neither stop the backups nor make every one look like the first."""
    try:
        state = ctx.state.load_global().get("backup")
    except StateCorrupt:
        path = ctx.home.global_state_file
        path.rename(path.with_name(f"{path.name}.corrupt-{secrets.token_hex(4)}"))
        return {}
    return state if isinstance(state, dict) else {}


def _save_state(ctx: Ctx, **changes: Any) -> None:
    state = _state(ctx) | changes
    ctx.state.save_global(ctx.state.load_global() | {"backup": state})


def _mac_id(ctx: Ctx) -> str:
    """Which tok home a file is from, so that two can share a folder. The random part is new
    after an import; the machine and the path tell a copied home from its original."""
    seed = _state(ctx).get("id")
    if not isinstance(seed, str):
        seed = secrets.token_hex(16)
        _save_state(ctx, id=seed)
    text = "\0".join((seed, get_system().machine_id(), str(ctx.home.root.resolve())))
    return hashlib.sha256(text.encode()).hexdigest()[:8]


def run(ctx: Ctx, now: datetime, folder: Path | None = None) -> tuple[Path, list[str]]:
    """Back up into `folder` (default: settings [backup] dir), then drop what `keep` no longer
    covers. Never creates the folder: it may be an unplugged disk."""
    if folder is None:
        if ctx.settings.backup_dir is None:
            raise BackupError("no backup folder is set; choose one with 'tok backup --to DIR'")
        folder = Path(ctx.settings.backup_dir)
    folder = folder.expanduser().absolute()
    if not folder.is_dir():
        raise BackupError(f"the backup folder {display(folder)} does not exist (is the disk "
                          "connected?)")
    mac = _mac_id(ctx)
    stamp = now.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    path, n = folder / f"tokward-{mac}-{stamp}{SUFFIX}", 0
    while path.exists():
        n += 1
        path = folder / f"tokward-{mac}-{stamp}-{n}{SUFFIX}"
    warnings = write(ctx, path, now)
    told = _state(ctx).get("warned")
    _save_state(ctx, last_ok=now.isoformat(),
                warned=told if warnings and told == INCOMPLETE else False)
    ctx.audit.append("backup", details={"path": str(path), "missing": len(warnings)})
    if warnings:
        warnings.append("older backups stay until every token has a value again")
    else:
        _prune(folder, mac, path, ctx.settings.backup_keep)
    return path, warnings


def _prune(folder: Path, mac: str, newest: Path, keep: int) -> None:
    """Keep this Mac's newest backup of each of the last `keep` days that have one. By days, so
    that a script calling `tok backup` in a loop cannot push out the history."""
    days: dict[str, list[tuple[str, int, Path]]] = {}
    with suppress(OSError, ValueError):
        for f in folder.iterdir():
            m = _FILE_RE.fullmatch(f.name)
            if m and m[1] == mac and f.is_file():
                made = datetime.strptime(m[2], "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
                day = made.astimezone().date().isoformat()  # like the job: the user's days
                days.setdefault(day, []).append((m[2], int(m[3] or 0), f))
    for i, day in enumerate(sorted(days, reverse=True)):
        files = sorted(days[day], reverse=True)
        for _, _, f in files[1:] if i < keep else files:
            if f != newest:
                with suppress(OSError):  # it stays; the next run tries again
                    f.unlink(missing_ok=True)


def run_to(ctx: Ctx, now: datetime, folder: Path) -> tuple[Path, list[str]]:
    """`run` into a new folder and remember it. The setting is written first, so the first
    backup holds it too, and taken back when the backup fails."""
    folder = folder.expanduser().absolute()
    if not folder.is_dir():
        raise BackupError(f"the folder {display(folder)} does not exist; create it first")
    path = ctx.home.settings
    before = path.read_bytes() if path.exists() else None
    remember(ctx.home, folder)
    try:
        return run(ctx, now, folder)
    except BaseException:
        if before is None:
            path.unlink(missing_ok=True)
        else:
            atomic_write(path.resolve(), before, 0o600)
        raise


def remember(home: TokHome, folder: Path) -> None:
    """Set [backup] dir in settings.toml; comments and everything else stay."""
    path = home.settings
    doc = tomlkit.parse(path.read_text(encoding="utf-8") if path.exists() else "")
    if "backup" not in doc:
        doc["backup"] = tomlkit.table()
    doc["backup"]["dir"] = display(folder.expanduser().absolute())
    text = tomlkit.dumps(doc)
    Settings.parse(text)
    atomic_write(path.resolve(), text.encode(), 0o600)


def due(ctx: Ctx, now: datetime) -> tuple[str, str] | None:
    """The daily job's backup. Returns what to tell the user as (kind, text), once until it is
    good again: no backup for KEEP_QUIET_DAYS (or never one), or one with something missing."""
    if ctx.settings.backup_dir is None:
        return None
    last = _last_ok(ctx, now)
    if last == now.date():
        return None
    try:
        _, warnings = run(ctx, now)
        if warnings and _state(ctx).get("warned") != INCOMPLETE:
            return INCOMPLETE, "The backup was made, but " + "; ".join(warnings) + "."
        return None
    except Exception as e:  # noqa: BLE001 -- the job must go on; the reason is reported
        reason = str(e) if isinstance(e, (BackupError, vaultcrypt.VaultLocked)) \
            else f"{type(e).__name__}: {getattr(e, 'strerror', None) or 'unexpected error'}"
    ctx.audit.append("backup", result="error", details={"error": reason})
    if _state(ctx).get("warned") == FAILED or (last is not None and (now.date() - last).days < KEEP_QUIET_DAYS):
        return None
    return FAILED, reason if last is None else f"The last good backup is from {last}. Now: {reason}"


def warned(ctx: Ctx, kind: str) -> None:
    _save_state(ctx, warned=kind)


def _last_ok(ctx: Ctx, now: datetime) -> date | None:
    try:
        raw = _state(ctx)["last_ok"]
        return datetime.fromisoformat(raw).astimezone(now.tzinfo).date()
    except (KeyError, TypeError, ValueError):
        return None


# ---- import -------------------------------------------------------------------------------------


def _is_of(home: TokHome, secret: str) -> bool:
    """Whether `secret` is the key of the vault that is in `home`."""
    try:
        return str(x25519.Identity.from_str(secret).to_public()) == str(vaultcrypt.recipient(home))
    except Exception:  # noqa: BLE001 -- no vault here, or a damaged key
        return False


def _open_key(recovery: bytes, secret: str) -> x25519.Identity:
    if secret.strip().startswith("AGE-SECRET-KEY-"):
        try:
            return x25519.Identity.from_str(secret.strip())
        except Exception:  # noqa: BLE001 -- never echo what was typed
            raise BackupError("that is not an age recovery key (AGE-SECRET-KEY-1…)") from None
    try:
        return x25519.Identity.from_str(passphrase.decrypt(recovery, secret).decode())
    except Exception:  # noqa: BLE001 -- say nothing about the content
        raise BackupError("wrong recovery passphrase") from None


def _valuables(home: TokHome) -> tuple[list[Path], list[Path]]:
    """Files in a tok home the user could miss: (in vault/, elsewhere). A home fresh from
    `tok setup` has none: only an unused vault key and tok's own bookkeeping."""
    own = {home.recipient_file, home.recovery_file, home.fingerprint_key}
    vault, other = [], []
    for top in home.root.iterdir() if home.root.is_dir() else ():
        if top in (home.generated_dir, home.var_dir) and not top.is_symlink():
            continue
        files = [top] if top.is_symlink() or not top.is_dir() else [
            Path(d, n) for d, dirs, names in os.walk(top, onerror=_raise)
            for n in (*names, *(x for x in dirs if Path(d, x).is_symlink()))]
        for f in files:
            if f.name == ".DS_Store" or f in own or (f == home.manifest and _blank(f)):
                continue
            (vault if top == home.vault_dir else other).append(f)
    return vault, other


def _raise(error: OSError) -> None:
    raise BackupError(f"cannot read {display(Path(error.filename))}: {error.strerror}") from None


def _blank(toml: Path) -> bool:
    try:
        return not tomlkit.parse(toml.read_text(encoding="utf-8")).unwrap()
    except (OSError, ValueError):
        return False


def check_target(home: TokHome) -> None:
    """Refuse to restore over anything the user could miss."""
    vault, other = _valuables(home)
    if vault:
        raise BackupError(f"{display(home.root)} already has tokens; tok import needs an empty "
                          "tok home (another TOK_HOME, or a new Mac)")
    if other:
        raise BackupError(f"{display(home.root)} already has "
                          f"{other[0].relative_to(home.root)}; move it away first")


def restore(home: TokHome, data: bytes, secret: str) -> list[str]:
    """Check the backup completely, then put it in place as `home`. Returns warnings."""
    real = TokHome(home.root.resolve())
    real.root.parent.mkdir(parents=True, exist_ok=True)
    lock = real.root.with_name(f".{real.root.name}.import.lock")
    try:
        with get_system().file_lock(lock, blocking=False):
            try:
                return _restore(real, data, secret)
            finally:
                lock.unlink(missing_ok=True)
    except LockBusy:
        raise BackupError("another tok import is running") from None
    except OSError as e:
        if e.errno == errno.EXDEV:
            raise BackupError(f"{display(real.root)} is a disk of its own, which an import cannot "
                              "replace; use a folder on it as TOK_HOME") from None
        raise


def _restore(home: TokHome, data: bytes, secret: str) -> list[str]:
    header, recovery, payload, mac = split(data)
    _clear_leftovers(home)
    check_target(home)
    identity = _open_key(recovery, secret)
    if not hmac.compare_digest(mac, _mac(str(identity), data[:-_MAC])):
        raise BackupError(_CHANGED if not secret.strip().startswith("AGE-SECRET-KEY-") else
                          "the key does not match this backup, or the backup was changed; "
                          "nothing was restored")
    entries = unpack(decrypt(payload, [identity]))
    work = Path(tempfile.mkdtemp(dir=home.root.parent, prefix=_work_prefix(home)))
    new, old = TokHome(work / "new"), TokHome(work / "old")
    for part in PARTS:
        new.part(part).mkdir(mode=0o700, parents=True)
    try:
        for name, mode, content in entries:
            top, _, rest = name.partition("/")
            path = new.part(top) / rest
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            atomic_write(path, content, mode)
        warnings = _inspect(new, identity)
        store = StateStore(new)
        with suppress(StateCorrupt):  # this Mac names its own backups
            store.save_global({k: v for k, v in store.load_global().items() if k != "backup"})
        _keep_audit(home, new)
        _swap(home, new, old, str(identity))
    finally:
        if not any(_valuables(old)):
            shutil.rmtree(work, ignore_errors=True)
    vaultcrypt.forget_identity()
    ctx = Ctx.load()
    ctx.audit.append("import", details={"created": header.get("created"),
                                        "tokens": len(ctx.manifest.tokens)})
    try:
        tokenops.regenerate_maps(ctx.home, ctx.manifest)
    except Exception as e:  # noqa: BLE001 -- the tokens are back; tok setup makes the maps again
        warnings.append(f"the maps for git and the shell were not written ({type(e).__name__}); "
                        "'tok setup' writes them")
    return warnings


def _work_prefix(home: TokHome) -> str:
    return f".{home.root.name}.import-"


def _clear_leftovers(home: TokHome) -> None:
    """Remove what an interrupted import left next to the tok home. It is a copy of the backup;
    only a set-aside home that turns out to hold something stops us."""
    for work in home.root.parent.glob(f"{_work_prefix(home)}*"):
        if any(_valuables(TokHome(work / "old"))):
            raise BackupError(f"an interrupted import left tokens in {display(work / 'old')}; "
                              "move them to a safe place first")
        shutil.rmtree(work)


def _keep_audit(home: TokHome, new: TokHome) -> None:
    """Take along what tok recorded on this Mac before the import."""
    if home.var_dir.is_dir():
        for f in home.var_dir.glob("audit-before-import-*.log"):
            shutil.copy2(f, new.var_dir / f.name)
    if home.audit_log.is_file():
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        shutil.copy2(home.audit_log, new.var_dir / f"audit-before-import-{stamp}.log")


def _inspect(new: TokHome, identity: x25519.Identity) -> list[str]:
    """Unreadable settings or manifest stop the import. A flaw the original had as well (one
    missing value, a broken audit chain) is only reported: the rest must stay restorable."""
    manifest = Manifest.load(new.manifest, Settings.load(new))
    if str(vaultcrypt.recipient(new)) != str(identity.to_public()):
        raise BackupError(_CHANGED)
    out = [f"{name} has no value in the backup" for name in manifest.tokens
           if not new.token_file(name).is_file()]
    out += [f"{f.relative_to(new.root)} does not open with the vault key"
            for f in vaultcrypt.sealed_files(new) if not vaultcrypt.opens(identity, f)]
    log = AuditLog(new.audit_log).verify()
    if not log.ok:
        out.append(f"the audit log in the backup is broken at line {log.first_bad} ({log.reason})")
    return out


def _swap(home: TokHome, new: TokHome, old: TokHome, secret: str) -> None:
    """The key first, then the whole directory in two renames. Killed at any point, the home
    has no tokens yet or all of them, and without them `tok import` can simply run again; a
    failure puts all back."""
    store, account = vaultcrypt.keystore(), vaultcrypt.account(home)
    check_target(home)  # again: the passphrase and the checks took a while
    key_before = store.get(account)
    if key_before not in (None, secret) and not _is_of(home, key_before):
        raise BackupError("the Keychain holds a vault key for this tok home and its vault is not "
                          "here; if you do not need that key, import into another TOK_HOME")
    parent = home.root.parent
    moved = False
    try:
        store.put(account, secret)
        if store.get(account) != secret:
            raise BackupError("the vault key did not reach the Keychain; nothing was restored")
        if home.root.exists():
            os.rename(home.root, old.root)
            moved = True
            check_target(old)  # what another tok wrote in the last moment
        os.rename(new.root, home.root)
        sync_dir(parent)
    except BaseException:
        if moved and home.root.exists() and any(_valuables(old)):
            raise BackupError(f"another tok wrote tokens during the import; they are in "
                              f"{display(old.root)}, move them to a safe place") from None
        if moved and not home.root.exists():
            os.rename(old.root, home.root)
        if key_before is None:
            store.delete(account)
        else:
            store.put(account, key_before)
        raise
