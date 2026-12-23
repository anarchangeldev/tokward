"""expose plugin `template` (copy): render a template with the token into a foreign file.

Arguments: `target` (the foreign file, `~` expanded) and `source` (a file under
TOK_HOME/config/templates/) holding the placeholder `{{ token }}`.

apply   (value on stdin) refuses a target changed outside tok (drift) unless TOK_FORCE=1,
        backs the target up to vault/backups/<name>/<UTC ts>_<basename> (never deleted),
        renders and writes it atomically with the target's mode (0o600 for a new file).
        recorded = {"hash": sha256 of the written bytes, "fingerprint": TOK_FINGERPRINT}.
remove  deletes nothing: the target stays as it is.
status  missing (no source template, or no target); drift (content hash differs from
        recorded, or the target exists but tok never recorded a write to it: rotation
        preflight then needs --force; data has "reason": "unrecorded"); stale (written for
        another version, or by an interrupted apply); else ok.
The target is resolved first (`~`, symlinks), so a symlinked target stays a symlink and the
file it points to is the one read, hashed, backed up and replaced.

Interrupted apply: a crash after the atomic replace but before tok stored the new recorded
hash leaves the target with an unrecorded tok write. Re-applying must stay idempotent, so
  - a target that already holds exactly the fresh render is ok (nothing is written), and
  - right before every write, the hash of the content about to be written is stored in
    an intent file, vault/backups/<name>/<k>.intent (k = first 16 hex of sha256 of the
    resolved target path; a hash only, never a value). A target whose content hash equals
    its intent hash was last written by tok itself: not drift (shown as stale). A hand edit
    can only match if it is byte-identical to tok's intended render, which is harmless.
    This lets a rollback re-apply the old value over an interrupted write of the new one,
    while a failed write (backup taken, replace failed) followed by a hand edit is drift.
Backups are named <UTC ts>[-n]_<k>_<basename>, so two targets with the same basename never
share them. They are pure safety copies, never read back by tok and never deleted.
Neither the value nor the rendered content is ever printed.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
import sys
from datetime import UTC, datetime
from pathlib import Path

from tokward import vaultcrypt
from tokward.atomic import atomic_write
from tokward.builtin import _contract
from tokward.paths import TokHome

_PLACEHOLDER = re.compile(r"\{\{\s*token\s*\}\}")


def _fail(message: str, code: int = 2, state: str = "unknown"):
    _contract.reply({"state": state, "message": message}, code)


def _hash(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _read_target(target: Path) -> bytes | None:
    try:
        return target.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as e:
        _fail(f"cannot read {target}: {e.strerror or type(e).__name__}")


def _source_path(home: TokHome, source: str) -> Path:
    base = home.templates_dir.resolve()
    path = (home.templates_dir / source).resolve()
    if Path(source).is_absolute() or not path.is_relative_to(base):
        _fail(f"template source {source!r} must be a file under {home.templates_dir}")
    return path


def _key(target: Path) -> str:
    """Per-target key for backup and intent file names (target is already resolved)."""
    return hashlib.sha256(str(target).encode()).hexdigest()[:16]


def _intent_path(home: TokHome, name: str, target: Path) -> Path:
    return home.intent_file(name, _key(target))


def _read_intent(home: TokHome, name: str, target: Path) -> str | None:
    try:
        return _intent_path(home, name, target).read_text().strip() or None
    except OSError:
        return None


def _write_intent(home: TokHome, name: str, target: Path, data_hash: str) -> None:
    path = _intent_path(home, name, target)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    atomic_write(path, (data_hash + "\n").encode(), 0o600)


def _backup(home: TokHome, name: str, target: Path, data: bytes) -> Path:
    directory = home.token_backups_dir(name)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    key = _key(target)
    dest = directory / f"{stamp}_{key}_{target.name}"
    n = 0
    while True:
        try:
            fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            break
        except FileExistsError:
            n += 1
            dest = directory / f"{stamp}-{n}_{key}_{target.name}"
    if vaultcrypt.initialised(home):  # the old file holds the old value: seal it too
        data = vaultcrypt.seal(home, data)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    return dest


def _load_template(home: TokHome, source: str, code: int) -> str:
    src = _source_path(home, source)
    try:
        template = src.read_text(encoding="utf-8")
    except FileNotFoundError:
        _fail(f"template not found: {src}", code, "missing")
    except (OSError, UnicodeDecodeError) as e:
        _fail(f"cannot read template {src}: {getattr(e, 'strerror', None) or type(e).__name__}")
    if not _PLACEHOLDER.search(template):
        _fail(f"template {src} has no {{{{ token }}}} placeholder")
    return template


def main() -> None:
    op = sys.argv[1] if len(sys.argv) > 1 else ""
    if op == "describe":
        _contract.reply({"kind": "copy"})
    if op not in ("apply", "status", "remove"):
        _fail("unsupported op")
    target_arg, source = _contract.arg("target"), _contract.arg("source")
    name = os.environ.get("TOK_NAME", "")
    if not target_arg or not source or not name:
        _fail("missing argument: target and source are required")
    if op == "remove":
        _contract.reply({"state": "ok", "message": f"{Path(target_arg).expanduser()} left in place"})
    # Resolve symlinks: every read, hash, backup, mode and write uses the real file.
    target = Path(target_arg).expanduser().resolve()
    home = _contract.home()
    template = _load_template(home, source, 1)  # a missing source is `missing` (exit 1)

    recorded = _contract.recorded()
    rec_hash = recorded.get("hash") or None
    current = _read_target(target)
    # tok's own write that was never recorded (crash after the replace, before the core
    # stored the recorded hash): the content matches the intent written just before it.
    unrecorded_write = (current is not None and _hash(current) != rec_hash
                        and _hash(current) == _read_intent(home, name, target))
    drifted = (current is not None and rec_hash is not None and _hash(current) != rec_hash
               and not unrecorded_write)

    if op == "status":
        if current is None:
            _contract.reply({"state": "missing", "message": f"{target} does not exist"}, 1)
        if rec_hash is None and not unrecorded_write:
            _contract.reply({"state": "drift", "reason": "unrecorded",
                             "message": f"{target} exists but tok never wrote it; a rotation "
                                        "overwrites it only with --force (a backup is kept)"}, 1)
        if drifted:
            _contract.reply({"state": "drift", "message": f"{target} was changed outside tok"}, 1)
        if unrecorded_write:
            _contract.reply({"state": "stale", "message": f"{target}: an interrupted apply was "
                                                          "not recorded; apply again"}, 1)
        if recorded.get("fingerprint") != os.environ.get("TOK_FINGERPRINT"):
            _contract.reply({"state": "stale", "message": f"{target} holds another version"}, 1)
        _contract.reply({"state": "ok", "message": f"{target} up to date"})

    # apply
    value = _contract.read_value()
    data = _PLACEHOLDER.sub(lambda _: value, template).encode("utf-8")
    ok_recorded = {"hash": _hash(data), "fingerprint": os.environ.get("TOK_FINGERPRINT", "")}
    if current == data:
        # Already the fresh render (e.g. a crash before the last apply was recorded): never
        # drift, and nothing is written, so no backup that could mimic an unrecorded write.
        _contract.reply({"state": "ok", "message": f"{target} already up to date",
                         "recorded": ok_recorded})
    if drifted and os.environ.get("TOK_FORCE") != "1":
        _fail(f"{target} was changed outside tok; use --force to overwrite (a backup is kept)",
              1, "drift")
    mode = 0o600
    backup_path = None
    try:
        if current is not None:
            mode = stat.S_IMODE(target.stat().st_mode)
            backup_path = _backup(home, name, target, current)
        _write_intent(home, name, target, ok_recorded["hash"])
        atomic_write(target, data, mode)
    except OSError as e:
        _fail(f"cannot write {target}: {e.strerror or type(e).__name__}")
    message = f"wrote {target}" + (f" (backup: {backup_path})" if backup_path else "")
    _contract.reply({"state": "ok", "message": message, "recorded": ok_recorded})


if __name__ == "__main__":
    main()
