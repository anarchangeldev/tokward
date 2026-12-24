"""The `tok` command line.

Output rules: only `tok get` (stdout) and `tok copy` (clipboard) ever hand out a token value.
Every other output, every error and every audit record is value-free; error text additionally
passes through `redact` before it is printed or logged. Values read for the user go through
`authz.authorize(...)` first.
"""

from __future__ import annotations

import contextlib
import dataclasses
import functools
import importlib.metadata
import getpass
import json
import os
import re
import secrets
import select
import stat
import subprocess
import sys
import threading
import types
from collections import Counter
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Any

import typer
from pyrage import x25519
from typer.core import TyperCommand

from tokward import (authz, backup, checks, clipboard, completion, doctor, explain, expose, formats, jobs,
                     kinds, login, scan, migrate, redact, schema, tokenops, tokens, trash, vaultcrypt,
                     vaultsync)
from tokward import rename as renaming
from tokward import setup as setup_steps
from tokward.audit import AuditLog, current_actor
from tokward.context import Ctx
from tokward.integrations import claude_snippet
from tokward.manifest import ManifestError, PluginRef, TokenSpec, expose_id
from tokward.paths import TokHome, display
from tokward.plugins import PluginNotFound, PluginResult
from tokward.rotation import (
    Rotation,
    RotationIncomplete,
    RotationOptions,
    RotationReport,
    RotationStopped,
    effective_revokes_old,
    pending_journals,
)
from tokward.state import StateCorrupt, TokenState
from tokward.system import LockBusy, get_system
from tokward.values import fingerprint_for, read_only

app = typer.Typer(
    help="Keep each secret token in one file and track where it is used.",
    epilog="New to tok? 'tok explain' explains the concepts, every manifest field and plugin.",
    no_args_is_help=True,
    add_completion=False,
    # A rich traceback would print local variables, which may hold a token value.
    pretty_exceptions_enable=False,
)
expose_app = typer.Typer(help="Manage the places a token is exposed to.", no_args_is_help=True)
app.add_typer(expose_app, name="expose")
jobs_app = typer.Typer(help="The daily check-and-notify job.", no_args_is_help=True)
app.add_typer(jobs_app, name="jobs")
vault_app = typer.Typer(help="The encrypted vault: convert files, recovery key.",
                        no_args_is_help=True)
app.add_typer(vault_app, name="vault")
integrations_app = typer.Typer(help="Integration snippets for other tools.", no_args_is_help=True)
app.add_typer(integrations_app, name="integrations")
completion_app = typer.Typer(help="Tab completion for your shell.", no_args_is_help=True)
app.add_typer(completion_app, name="completion")
# `_TOK_COMPLETE=complete_tokzsh tok` answers the zsh script (completion.ZSH);
# add_completion=False keeps typer's own --install-completion out of the help.
completion.register()

_NAME_RE = re.compile(r"^[a-z0-9_-]+$")
_VAR_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_DAYS_RE = re.compile(r"^(\d+)d?$")
_EXIT_DATA = 2  # manifest or state unreadable
_ACTIONS = {"set": authz.Action.SET, "rotate": authz.Action.ROTATE,
            "restore": authz.Action.RESTORE}
_DONE_VERB = {"set": "updated", "rotate": "rotated", "restore": "restored"}
_STOP_TEXT = {
    "rejected": "the check rejected the new value; it was archived as 'rejected'",
    "unverifiable": "the new value could not be verified; it was archived as 'rejected'",
    "unconfirmed": "no check is configured and activation was not confirmed (pass --yes); "
                   "the new value was archived as 'rejected'",
    "unchanged": "the new value is the same as the current one",
    "drift": "copies need attention before rotating (use --force to overwrite)",
    "rolled-back": "updating a copy failed; the previous value was restored",
    "nothing-staged": "the interrupted rotation had no new value yet; nothing to resume",
    "staging-failed": "the new value could not be staged",
}

_loaded: dict[str, Ctx | None] = {"ctx": None}


class CliError(Exception):
    """A user-facing error whose message is safe to print."""


class CliUsageError(CliError):
    """Options that cannot go together: exit 2, like any other usage error."""


# ---- plumbing --------------------------------------------------------------------------------


def _ctx() -> Ctx:
    old = _loaded.get("old_layout")
    if old is not None:  # checked here, not in the callback, so `tok CMD --help` still works
        typer.echo(f"error: tok data in the old layout at {old}; migrate first: run "
                   "'tok setup'", err=True)
        raise typer.Exit(1)
    ctx = _loaded["ctx"]
    assert ctx is not None, "Ctx is loaded by the app callback"
    return ctx


def _warn(message: str) -> None:
    typer.echo(redact.redact(f"warning: {message}"), err=True)


SSH_COPY_WARNING = ("this puts a copy of a private SSH key outside the vault; the ssh-config "
                    "expose needs none")


# Exposes that put no copy of the value anywhere (their consumer reads vault/NAME.tkn or gets
# the value from tok run). Not vaultsync.IN_PLACE, which decides what must stay plain.
_NO_COPY_EXPOSES = ("ssh-config", "file-ref", tokenops.RUN_REF)


def _copies_ssh_key(spec: TokenSpec, plugin: str) -> bool:
    return spec.kind == "ssh-key" and plugin not in _NO_COPY_EXPOSES


def _one_line(text: str) -> str:
    return " ".join(redact.redact(text).split())


def _message(e: BaseException) -> str:
    if isinstance(e, RotationStopped):
        text = _STOP_TEXT.get(e.reason, e.reason)
        return _one_line(text + (": " + "; ".join(e.details) if e.details else ""))
    return _one_line(str(e)) or type(e).__name__


def _fail(command: str | None, e: BaseException, token: str | None = None) -> None:
    """Print a clean, redacted one-line error, audit it, and exit (1, or 2 for data errors)."""
    code = _EXIT_DATA if isinstance(e, (ManifestError, StateCorrupt, CliUsageError)) else 1
    msg = _message(e)
    typer.echo(f"error: {msg}", err=True)
    if _loaded.get("no_audit"):
        raise typer.Exit(code)
    try:
        log = _loaded["ctx"].audit if _loaded["ctx"] else AuditLog(TokHome.from_env().audit_log)
        log.append("error", token=token, result="error",
                   details={"command": command, "error": f"{type(e).__name__}: {msg}"})
    except Exception:  # noqa: BLE001 -- the original error matters more than the audit write
        pass
    raise typer.Exit(code)


def _command(name: str, *, group: typer.Typer | None = None, **kwargs: Any) -> Callable:
    """Register a command (on `group`, default the app) whose exceptions end as a clean,
    audited error."""
    groups = {id(jobs_app): "jobs", id(expose_app): "expose", id(vault_app): "vault"}
    label = name if group is None else f"{groups[id(group)]} {name}"

    def decorate(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kw: Any) -> Any:
            try:
                return fn(*args, **kw)
            except (typer.Exit, typer.Abort):
                raise
            except Exception as e:  # noqa: BLE001 -- the CLI boundary
                if os.environ.get("TOK_DEBUG"):
                    raise
                token = kw.get("name")
                _fail(label, e, token if isinstance(token, str) and _NAME_RE.match(token) else None)

        (group or app).command(name, **kwargs)(wrapper)
        return fn

    return decorate


def _print_version(value: bool) -> None:
    if value:
        typer.echo(f"tok {importlib.metadata.version('tokward')}")
        raise typer.Exit()


# Commands that only read: on a machine without a tok home they must not create one.
_READ_ONLY = frozenset({"status", "list"})


@app.callback()
def _main(
    ctx: typer.Context,
    version: Annotated[bool, typer.Option(
        "--version", callback=_print_version, is_eager=True,
        help="Print the tok version and exit.")] = False,
) -> None:
    _loaded["ctx"] = None
    _loaded["config_warned"] = None  # type: ignore[assignment]
    _loaded["old_layout"] = None  # type: ignore[assignment]
    old = migrate.find_old_layout(TokHome.from_env())
    # While an old layout waits for migration, nothing may write into the new home (not even
    # an error audit): it would collide with the copies and block 'tok setup'.
    _loaded["no_audit"] = old is not None  # type: ignore[assignment]
    if ctx.invoked_subcommand in ("setup", "doctor", "scan", "help", "explain", "completion"):
        return  # these load the context themselves: they must be able to write nothing
    if old is not None:
        if ctx.invoked_subcommand == "status":
            _loaded["ctx"] = Ctx.load(ensure=False)  # read-only, creates nothing
            typer.echo(f"tok data in the old layout at {old}; migrate first: run 'tok setup'", err=True)
        else:
            _loaded["old_layout"] = old  # type: ignore[assignment]  # _ctx() refuses
        return
    home = TokHome.from_env()
    ensure = not (ctx.invoked_subcommand in _READ_ONLY and not home.root.exists())
    try:
        loaded = Ctx.load(ensure=ensure)
    except Exception as e:  # noqa: BLE001 -- same boundary as the commands
        if os.environ.get("TOK_DEBUG"):
            raise
        if sys.argv[1:3] == ["jobs", "run-due"]:  # nobody reads the job's log
            with contextlib.suppress(Exception):
                get_system().notify("tok: the daily job cannot run", _message(e))
        _fail(ctx.invoked_subcommand, e)
    _loaded["ctx"] = loaded
    for warning in loaded.warnings:
        _warn(warning)
    for name in pending_journals(loaded.home):
        _warn(f"unfinished rotation of {name}; run 'tok set {name} --resume' or '--abort'")
    for old, new in renaming.pending(loaded.home):
        _warn(f"unfinished rename of {old} to {new}; run 'tok rename {old} {new}' again")
    for name, state in trash.pending(loaded.home):
        command = "delete" if state == trash.DELETING else "resurrect"
        _warn(f"unfinished {command} of {name}; run 'tok {command} {name}' again")


def _valid_name(name: str) -> str:
    if not _NAME_RE.match(name):  # never echo it: it might be a pasted value
        raise CliError("invalid token name: use lowercase letters, digits, '_' and '-'")
    return name


def _spec(ctx: Ctx, name: str) -> TokenSpec:
    _valid_name(name)
    try:
        return ctx.manifest.tokens[name]
    except KeyError:
        raise CliError(f"unknown token {name!r}; register it with 'tok add {name}'") from None


def _not_renaming(ctx: Ctx, name: str) -> None:
    """Refuse while an unfinished rename involves `name` (rerun the rename first)."""
    blocked = renaming.blocked_by(ctx.home, name)
    if blocked:
        raise CliError(blocked)


def _parse_date(text: str | None) -> date | None:
    if text is None:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise CliError("invalid date: use YYYY-MM-DD") from None


def _tty_out() -> bool:
    try:
        return sys.stdout.isatty()
    except (AttributeError, ValueError):
        return False


def _interactive() -> bool:
    try:
        return sys.stdin.isatty()
    except (AttributeError, ValueError):
        return False


def _confirm(message: str) -> bool:
    """Ask on a terminal; without one the answer is no (pass --yes instead)."""
    if not _interactive():
        return False
    return typer.confirm(message, default=False, err=True)


def _read_raw(from_clipboard: bool, stdin: bool, from_file: Path | None = None, *,
              kind: str = "token") -> str:
    """The raw text from a file, stdin, the clipboard or a hidden prompt, not yet normalized.

    The text and its lines are registered for redaction first, so no error path can echo
    the value or a fragment of a malformed one. Rotations get this raw text: `Rotation`
    normalizes it and archives a malformed value as rejected (see there when).
    """
    if from_file is not None:
        data = _read_value_file(from_file)
        try:
            raw = data.decode("utf-8")
        except UnicodeDecodeError:
            raise CliError(f"{from_file} is not UTF-8 text") from None
    elif stdin:
        raw = sys.stdin.read()
    elif from_clipboard:
        raw = get_system().clipboard_paste()
    elif kind == "ssh-key":
        raise CliError("an SSH key needs --from-file or --stdin")
    else:
        raw = getpass.getpass("Password (hidden): " if kind == "password"
                              else "Token value (hidden): ")
    _register_raw(kind, raw)
    return raw


_MAX_VALUE_FILE = 1024 * 1024


def _read_value_file(path: Path) -> bytes:
    """The bytes of a --from-file PATH: a regular file of at most 1 MiB. Opened without
    blocking and checked on the open file, so a FIFO or device can neither hang nor feed tok."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError as e:
        raise CliError(f"cannot read {path}: {e.strerror or type(e).__name__}") from None
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise CliError(f"{path} is not a regular file")
        try:
            data = f.read(_MAX_VALUE_FILE + 1)
        except OSError as e:
            raise CliError(f"cannot read {path}: {e.strerror or type(e).__name__}") from None
    if len(data) > _MAX_VALUE_FILE:
        raise CliError(f"{path} is larger than 1 MiB; that is no token, password or key")
    return data


def _register_raw(kind: str, raw: str) -> None:
    """For an SSH key the armor lines are public and stay readable; anything else registers
    every line, so a malformed multi-line paste is masked in full."""
    parts = kinds.secret_parts(kind, raw) if kind == "ssh-key" else [raw, *raw.splitlines()]
    for part in parts:
        redact.register(part.strip())


def _read_value(ctx: Ctx, kind: str, from_clipboard: bool, stdin: bool,
                from_file: Path | None) -> str:
    """Like `_read_raw`, normalized (for `add`, which has no rotation to archive into)."""
    value = kinds.normalize(kind, _read_raw(from_clipboard, stdin, from_file, kind=kind),
                            ctx.home.scratch_dir)
    for part in kinds.secret_parts(kind, value):
        redact.register(part)
    return value


def _source_label(from_clipboard: bool, stdin: bool, from_file: Path | None = None) -> str:
    if from_file is not None:
        return "file"
    return "stdin" if stdin else "clipboard" if from_clipboard else "prompt"


def _exclusive(**flags: bool) -> None:
    given = [f"--{k.replace('_', '-')}" for k, v in flags.items() if v]
    if len(given) > 1:
        # --from-file is new and a usage error from the start; the older flags keep exit 1.
        error = CliUsageError if flags.get("from_file") else CliError
        raise error("use only one of " + ", ".join(given))


def _table(headers: list[str], rows: list[list[str]]) -> None:
    widths = [max(len(str(c)) for c in col) for col in zip(headers, *rows)]
    for row in [headers, *rows]:
        typer.echo("  ".join(str(c).ljust(w) for c, w in zip(row, widths)).rstrip())


def _scrub(obj: Any) -> Any:
    """Redact every string (keys and values) before serializing, so escaping cannot hide one."""
    if isinstance(obj, str):
        return redact.redact(obj)
    if isinstance(obj, dict):
        return {_scrub(str(k)): _scrub(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_scrub(v) for v in obj]
    return obj


def _json(data: Any) -> None:
    """Every --json output goes through here: scrubbed, dumped, and redacted once more."""
    typer.echo(redact.redact(json.dumps(_scrub(data), indent=2, ensure_ascii=False)))


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---- derived token facts ---------------------------------------------------------------------


def _own_check(st: TokenState) -> dict:
    """`last_check` only when it was made for the current version (else it is stale)."""
    last = st.last_check or {}
    current = st.current_version()
    return last if current and last.get("fingerprint") == current.get("fingerprint") else {}


def _check_label(spec: TokenSpec, st: TokenState) -> str:
    if spec.check is None:
        return "-"
    last = _own_check(st)
    if last.get("valid") is True:
        return "ok"
    if last.get("valid") is False:
        return "invalid"
    return "?"


def _expires(spec: TokenSpec, st: TokenState) -> tuple[date | None, str | None]:
    """Expiry from the last check if it revealed one, else the manual manifest date."""
    checked = _own_check(st).get("expires")
    if checked:
        try:
            return date.fromisoformat(str(checked)[:10]), "check"
        except ValueError:
            pass
    if spec.expires:
        return spec.expires, "manual"
    return None, None


def _days_left(when: date) -> int:
    return (when - date.today()).days


def _expires_label(when: date | None) -> str:
    return f"{when.isoformat()} ({_days_left(when)}d)" if when else "unknown"


def _exposes_ok(ctx: Ctx, name: str) -> int:
    """Live count of exposes whose status is ok (runs every expose's status op)."""
    return sum(1 for _, res in expose.status(ctx, name) if res.data["state"] == "ok")


def _token_state(ctx: Ctx, name: str) -> str:
    if ctx.home.journal_file(name).exists():
        return "rotation pending"
    if not ctx.storage.exists(name):
        return "missing"
    return "retired" if ctx.manifest.tokens[name].retired else "ok"


# ---- add -------------------------------------------------------------------------------------

def _valid_kind(value: str) -> str:
    """Checked while parsing, so an unknown kind is a usage error that writes nothing."""
    if value not in kinds.KINDS:
        raise typer.BadParameter("use one of " + ", ".join(kinds.KINDS))
    return value


_FromFile = Annotated[Path | None, typer.Option(
    "--from-file", metavar="PATH", dir_okay=False,
    help="Read the value from a file (an SSH key, say); the file is left in place.")]
_FromClipboard = Annotated[bool, typer.Option("--from-clipboard",
                                              help="Read the value from the clipboard.")]


@_command("add")
def add(
    name: Annotated[str, typer.Argument(help="Token name ([a-z0-9_-]+), also the file name.")],
    adopt: Annotated[bool, typer.Option("--adopt", help="Register an existing NAME.tkn.")] = False,
    from_clipboard: _FromClipboard = False,
    stdin: Annotated[bool, typer.Option("--stdin", help="Read the value from stdin.")] = False,
    from_file: _FromFile = None,
    kind: Annotated[str, typer.Option(
        "--kind", metavar="KIND", callback=_valid_kind, autocompletion=completion.kinds,
        help="What the value is: token, password or ssh-key (tok explain kinds).")] = "token",
    description: Annotated[str | None, typer.Option(
        "--description", help="What the token is for (manifest field description).")] = None,
    provider: Annotated[str | None, typer.Option(
        "--provider", help="Who issued it, e.g. github (manifest field provider).")] = None,
    expires: Annotated[str | None, typer.Option(
        "--expires", metavar="YYYY-MM-DD", help="When the value expires.")] = None,
) -> None:
    """Register a new token (value from a hidden prompt, --stdin, --from-clipboard or
    --from-file)."""
    ctx = _ctx()
    _valid_name(name)
    _exclusive(adopt=adopt, from_clipboard=from_clipboard, stdin=stdin,
               from_file=from_file is not None)
    when = _parse_date(expires)
    if name in ctx.manifest.tokens:
        raise CliError(f"token {name!r} already exists; change its value with 'tok set {name}'")
    _not_renaming(ctx, name)
    if adopt:
        value, trimmed = tokens.read_for_adopt(ctx, name, kind)
        if trimmed:
            _warn(f"removed surrounding whitespace from {name}.tkn" if kind == "token"
                  else f"rewrote {name}.tkn in the stored form of "
                       f"{'an' if kind == 'ssh-key' else 'a'} {kind} (line ends)")
        source = "adopt"
    else:
        if ctx.storage.exists(name):
            raise CliError(f"{name}.tkn already exists; register it with 'tok add {name} --adopt'")
        value = _read_value(ctx, kind, from_clipboard, stdin, from_file)
        _loaded["ctx"] = ctx = Ctx.load()  # the prompt may have waited while another tok saved
        if name in ctx.manifest.tokens:
            raise CliError(f"token {name!r} was added meanwhile; nothing was changed")
        fingerprint_for(ctx.home, kind, value)  # a password's needs the vault key: fail first
        ctx.storage.write_new(name, value)
        source = _source_label(from_clipboard, stdin, from_file)
    fp = tokens.register(ctx, TokenSpec(name=name, description=description or "",
                                        provider=provider or "", expires=when, kind=kind),
                         value, source)
    if adopt:
        vaultsync.sync_token(ctx, name)
    typer.echo(f"added {name} ({fp})")
    if from_file is not None and kind == "ssh-key":
        typer.echo(f"you can delete {from_file} once ssh works through tok "
                   "(tok never deletes it)", err=True)


# ---- vault ------------------------------------------------------------------------------------


def _storage_text(ctx: Ctx, name: str) -> str:
    storage, reason = vaultsync.effective_storage(ctx.home, ctx.manifest, ctx.settings, name)
    return f"{storage} ({reason})"


@_command("sync", group=vault_app)
def vault_sync(
    dry_run: Annotated[bool, typer.Option("--dry-run", help="List what would change.")] = False,
) -> None:
    """Bring every file that holds a value to its storage: sealed or plain (tok explain
    vault). Run it after changing clearance.enforce; safe to rerun after an interruption."""
    ctx = _ctx()
    result = vaultsync.sync_all(ctx, dry_run)
    if not result:
        typer.echo("nothing to convert")
        return
    total = 0
    for label, files in result.items():
        target = (vaultsync.effective_storage(ctx.home, ctx.manifest, ctx.settings, label)[0]
                  if not label.startswith("(")
                  else "sealed" if vaultcrypt.initialised(ctx.home) else "plain")
        total += len(files)
        typer.echo(f"{label}  {len(files)} file{'s' * (len(files) != 1)} -> {target}")
        if not dry_run and not label.startswith("("):
            ctx.audit.append("vault-sync", token=label, details={"files": len(files),
                                                                 "storage": target})
    typer.echo(f"{'would convert' if dry_run else 'converted'} {total} "
               f"file{'s' * (total != 1)}")


def _confirm_recovery(home: TokHome) -> None:
    home.recovery_confirmed.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    home.recovery_confirmed.touch(mode=0o600)


def show_recovery(home: TokHome, identity: str) -> bool:
    """Set up recovery once the vault key exists: a passphrase (the key sealed with it in
    vault/.recovery) or the key shown to store yourself. True when recovery is in place.
    Callers make sure stdin and stdout are a terminal."""
    typer.echo("Recovery: if the Keychain loses the vault key (new Mac, restored backup), "
               "only this opens your tokens.\n"
               "  p  a passphrase you choose; tok keeps the key sealed with it in vault/.recovery\n"
               "  k  the key itself, shown once; you store it off this Mac")
    choice = ""
    while choice not in ("p", "k"):
        choice = typer.prompt("Recovery [p/k]", default="p").strip().lower()
    if choice == "p":
        set_recovery_passphrase(home, identity)
        return True
    return show_recovery_key(home, identity)


def show_recovery_key(home: TokHome, identity: str) -> bool:
    typer.echo("\nRecovery key: store it off this Mac (a password manager, Apple Passwords, "
               "paper):\n")
    typer.echo(f"  {identity}\n")
    if typer.confirm("Stored it?", default=False):
        _confirm_recovery(home)
        return True
    typer.echo("not confirmed: show it again with 'tok vault recovery'")
    return False


def set_recovery_passphrase(home: TokHome, identity: str) -> None:
    while True:
        phrase = typer.prompt("Recovery passphrase", hide_input=True)
        if len(phrase) < vaultcrypt.MIN_PASSPHRASE:
            typer.echo(f"use at least {vaultcrypt.MIN_PASSPHRASE} characters (a sentence "
                       "works well)")
            continue
        if typer.prompt("Repeat it", hide_input=True) != phrase:
            typer.echo("the two do not match; again")
            continue
        break
    vaultcrypt.write_recovery(home, identity, phrase)
    _confirm_recovery(home)
    typer.echo("recovery passphrase set (vault/.recovery); without it, or the key, a lost "
               "Keychain item means lost tokens")


def _need_terminal(what: str) -> None:
    if not (_interactive() and _tty_out()):
        raise CliError(f"{what} shows the recovery key, so it needs a terminal")


@_command("init", group=vault_app)
def vault_init() -> None:
    """Turn encryption on: create the vault key (private half in the Keychain), show the
    recovery key once, then seal every stored value. `tok setup` does this for you."""
    ctx = _ctx()
    _user_only(ctx, authz.VAULT_CALL)
    if vaultcrypt.initialised(ctx.home):
        raise CliError("the vault is already initialised; an interrupted init is finished by "
                       "'tok vault sync' (recovery: 'tok vault recovery')")
    _need_terminal("tok vault init")
    identity = vaultcrypt.init(ctx.home)
    ctx.audit.append("vault-init")
    show_recovery(ctx.home, identity)
    done = vaultsync.sync_all(ctx)
    tokenops.regenerate_maps(ctx.home, ctx.manifest)  # git-hosts and env.zsh ask tok-reveal
    total = sum(len(f) for f in done.values())
    typer.echo(f"vault initialised; sealed {total} file{'s' * (total != 1)}")


@_command("recovery", group=vault_app)
def vault_recovery(
    passphrase: Annotated[bool, typer.Option(
        "--passphrase", help="Set or replace the recovery passphrase (vault/.recovery) "
                             "instead of showing the key.")] = False,
) -> None:
    """Show the recovery key again and confirm that it is stored off this Mac, or set the
    recovery passphrase."""
    ctx = _ctx()
    _user_only(ctx, authz.VAULT_CALL)
    if not vaultcrypt.initialised(ctx.home):
        raise CliError("the vault is not initialised; run 'tok setup'")
    if passphrase:
        if not _interactive():
            raise CliError("tok vault recovery --passphrase needs a terminal")
    else:
        _need_terminal("tok vault recovery")
    identity = str(vaultcrypt.identity(ctx.home))
    ctx.audit.append("vault-recovery", details={"passphrase": passphrase})
    if passphrase:
        set_recovery_passphrase(ctx.home, identity)
    else:
        show_recovery_key(ctx.home, identity)


@_command("recover", group=vault_app)
def vault_recover() -> None:
    """Put the vault key back into the Keychain from your recovery key (new Mac, lost
    Keychain item). Reads it from a hidden prompt, or from stdin without a terminal."""
    ctx = _ctx()
    _user_only(ctx, authz.VAULT_CALL)
    has_recipient = vaultcrypt.initialised(ctx.home)
    sample = next(vaultcrypt.sealed_files(ctx.home), None)
    if not has_recipient and sample is None:
        raise CliError("there is no vault to recover: no vault/.recipient and no sealed file")
    has_phrase = ctx.home.recovery_file.is_file()
    label = "Recovery key or passphrase" if has_phrase else "Recovery key"
    raw = typer.prompt(label, hide_input=True) if _interactive() else sys.stdin.readline()
    text = raw.rstrip("\n")
    if text.strip().startswith("AGE-SECRET-KEY-"):
        try:
            identity = x25519.Identity.from_str(text.strip())
        except Exception:  # noqa: BLE001 -- never echo what was typed
            raise CliError("that is not an age recovery key (AGE-SECRET-KEY-1…)") from None
    elif has_phrase:
        try:
            identity = vaultcrypt.identity_from_passphrase(ctx.home, text)
        except ValueError as e:
            raise CliError(str(e)) from None
    else:
        raise CliError("that is not an age recovery key (AGE-SECRET-KEY-1…)")
    if has_recipient:
        if str(identity.to_public()) != str(vaultcrypt.recipient(ctx.home)):
            raise CliError("that recovery key does not match this vault (vault/.recipient)")
    elif not vaultcrypt.opens(identity, sample):
        raise CliError("that recovery key does not open this vault's sealed files")
    vaultcrypt.keystore().put(vaultcrypt.account(ctx.home), str(identity))
    if not has_recipient:  # lost with a restore that skipped dotfiles: write it back
        vaultcrypt.write_recipient(ctx.home, identity)
    vaultcrypt.forget_identity()
    ctx.audit.append("vault-recover")
    typer.echo("vault key restored to the Keychain")


@_command("decrypt", group=vault_app)
def vault_decrypt(
    path: Annotated[Path, typer.Argument(help="A sealed file under the tok home, e.g. a "
                                              "template backup.")],
) -> None:
    """Print a sealed file from the tok home, e.g. a template backup you want to put back by
    hand."""
    ctx = _ctx()
    _user_only(ctx, authz.VAULT_CALL)
    real = path.expanduser().resolve()
    if not real.is_relative_to(ctx.home.root.resolve()):
        raise CliError(f"{path} is not in the tok home ({display(ctx.home.root)})")
    try:
        data = vaultcrypt.read_file(ctx.home, real)
    except FileNotFoundError:
        raise CliError(f"{path} does not exist") from None
    ctx.audit.append("vault-decrypt", details={"path": str(real.relative_to(
        ctx.home.root.resolve()))})
    sys.stdout.buffer.write(data) if hasattr(sys.stdout, "buffer") else typer.echo(
        data.decode("utf-8", "replace"), nl=False)
    sys.stdout.flush()


# ---- backup -----------------------------------------------------------------------------------


@_command("export")
def export(
    file: Annotated[Path, typer.Argument(help="The file to create; it must not exist yet.")],
) -> None:
    """Write the whole tok home into one encrypted file: values, archive, settings, state and
    audit. It opens with your recovery passphrase (tok explain backup)."""
    ctx = _ctx()
    warnings = backup.write(ctx, file, datetime.now().astimezone())
    ctx.audit.append("export", details={"path": str(file.expanduser().absolute())})
    for warning in warnings:
        _warn(warning)
    typer.echo(f"exported to {file}; restore it with 'tok import {file}'")


@_command("import")
def import_(
    file: Annotated[Path, typer.Argument(help="A file made by tok export or tok backup.")],
) -> None:
    """Restore a tok home from `tok export` or `tok backup`, on a new Mac say. Asks for the
    recovery passphrase, checks the whole file first and never writes over existing tokens."""
    ctx = _ctx()
    _user_only(ctx, authz.VAULT_CALL)
    try:
        data = file.expanduser().read_bytes()
    except OSError as e:
        raise CliError(f"cannot read {file}: {e.strerror}") from None
    backup.split(data)
    backup.check_target(ctx.home)  # before asking for a passphrase
    label = "Recovery passphrase (or recovery key)"
    raw = typer.prompt(label, hide_input=True) if _interactive() else sys.stdin.readline()
    warnings = backup.restore(ctx.home, data, raw.rstrip("\n"))
    _loaded["ctx"] = ctx = Ctx.load()
    for warning in warnings:
        _warn(warning)
    n = len(ctx.manifest.tokens)
    typer.echo(f"restored {n} token{'s' * (n != 1)}; now run 'tok setup' (shell, daily job, "
               "hook), then 'tok status' shows places this Mac does not have")


@_command("backup")
def backup_(
    to: Annotated[Path | None, typer.Option(
        "--to", metavar="DIR", help="Back up into this folder and remember it for the daily job "
                                    "(backup.dir in settings.toml).")] = None,
) -> None:
    """Make an encrypted backup in your backup folder now; the daily job does the same once a
    day and keeps the last 14 days (tok explain backup)."""
    ctx = _ctx()
    if to is not None:
        _user_only(ctx, authz.BACKUP_CALL)
    now = datetime.now().astimezone()
    path, warnings = backup.run(ctx, now) if to is None else backup.run_to(ctx, now, to)
    for warning in warnings:
        _warn(warning)
    typer.echo(f"backed up to {display(path)}")
    if to is not None and not jobs.installed(ctx.home, ctx.settings):
        _warn("the daily job is not installed, so nothing repeats this; run 'tok setup --only jobs'")


# ---- rotation: set / rotate / restore --------------------------------------------------------

_Stdin = Annotated[bool, typer.Option("--stdin", help="Read the value from stdin.")]
_Expires = Annotated[str | None, typer.Option("--expires", metavar="YYYY-MM-DD",
                                              help="Expiry of the new value.")]
_Yes = Annotated[bool, typer.Option("--yes", "-y", help="Activate without a check; never "
                                    "activate a value the check could not verify.")]
_Force = Annotated[bool, typer.Option("--force", help="Overwrite copies in drift.")]
_DryRun = Annotated[bool, typer.Option("--dry-run", help="Show the steps, change nothing.")]
_Resume = Annotated[bool, typer.Option("--resume", help="Continue an unfinished rotation.")]
_Abort = Annotated[bool, typer.Option("--abort", help="Undo an unfinished rotation.")]


def _journal_expires(ctx: Ctx, name: str) -> date | None:
    """The --expires a pending rotation was started with (the journal holds no values)."""
    try:
        j = json.loads(ctx.home.journal_file(name).read_text(encoding="utf-8"))
        return date.fromisoformat(j["expires"]) if j.get("expires") else None
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


def _rotation(command: str, name: str, *, source: str, obtain: Callable[[], str] | None,
              revokes_old: bool, expires: str | None, yes: bool, force: bool, dry_run: bool,
              resume: bool, abort: bool, restore_ref: str | None = None) -> None:
    ctx = _ctx()
    spec = _spec(ctx, name)
    _exclusive(resume=resume, abort=abort, dry_run=dry_run)
    when = _parse_date(expires)
    authz.authorize(current_actor(), name, _ACTIONS[source])
    rot = Rotation(ctx, _confirm)
    if abort:
        rot.abort(name)
        typer.echo(f"rotation of {name} aborted; the previous value is active")
        return
    try:
        if resume:
            when = when or _journal_expires(ctx, name)
            report = rot.resume(name)
        else:
            assert obtain is not None
            report = rot.run(name, source=source, obtain=obtain, revokes_old=revokes_old,
                             opts=RotationOptions(force=force, yes=yes, dry_run=dry_run,
                                                  expires=when),
                             restore_ref=restore_ref)
    except RotationIncomplete as e:
        if e.report is not None:
            _print_report(command, e.report, done=False)
        typer.echo(f"finish it with 'tok {command} {name} --resume' once the copies "
                   "can be written", err=True)
        raise
    if dry_run:
        _print_report(command, report, done=False)
        return
    _print_report(command, report, done=True)
    _expires_after_rotation(ctx, name, spec, when, report)


def _print_report(command: str, report: RotationReport, *, done: bool) -> None:
    if report.plan:
        typer.echo(f"dry run: {command} {report.name} would")
        for step in report.plan:
            typer.echo(f"  - {step}")
    elif done:
        old = report.old_fingerprint or "-"
        typer.echo(f"{_DONE_VERB.get(command, command)} {report.name} ({old} -> "
                   f"{report.new_fingerprint})")
    if report.check is not None:
        res = report.check
        verdict = "ok" if res.ok and res.data.get("valid") is True else f"exit {res.exit_code}"
        typer.echo(redact.redact(f"check: {verdict}" + (f" ({res.message})" if res.message else "")))
    for eid, status in report.copies.items():
        typer.echo(f"copy {eid}: {status}")
    for where in report.manual:
        typer.echo(redact.redact(f"update by hand: {where}"))
    if report.restart_hint:
        typer.echo("restart programs that read the token from the environment")
    for warning in report.warnings:
        _warn(warning)


def _expires_after_rotation(ctx: Ctx, name: str, spec: TokenSpec, when: date | None,
                            report: RotationReport) -> None:
    """A manual expiry belongs to one value, so a new value needs a new date."""
    if when is None and _interactive():
        answer = typer.prompt("Expiry of the new value (YYYY-MM-DD, empty = unknown)",
                              default="", show_default=False, err=True).strip()
        if answer:
            try:
                when = date.fromisoformat(answer)
            except ValueError:
                _warn("not a YYYY-MM-DD date; expiry unknown")
        if when is not None:
            st = ctx.state.load(name)
            current = st.current_version()
            if current is not None and current.get("fingerprint") == report.new_fingerprint:
                current["expires"], current["expires_source"] = when.isoformat(), "manual"
                ctx.state.save(name, st)
    if when is not None:
        ctx.manifest.set_expires(name, when)
        ctx.manifest.save()
    elif spec.expires is not None:
        ctx.manifest.set_expires(name, None)
        ctx.manifest.save()
        _warn(f"expiry unknown: the old date of {name} was cleared; "
              f"add 'expires = YYYY-MM-DD' under [tokens.{name}] in tokens.toml")


@_command("set")
def set_(
    name: Annotated[str, typer.Argument(autocompletion=completion.token_names)],
    from_clipboard: _FromClipboard = False,
    stdin: _Stdin = False,
    from_file: _FromFile = None,
    expires: _Expires = None,
    yes: _Yes = False,
    force: _Force = False,
    dry_run: _DryRun = False,
    resume: _Resume = False,
    abort: _Abort = False,
) -> None:
    """Replace the value with one entered by hand (a rotation)."""
    _exclusive(from_clipboard=from_clipboard, stdin=stdin, from_file=from_file is not None)
    if (resume or abort) and (from_clipboard or stdin or from_file is not None):
        raise CliError("--resume/--abort take no new value")
    spec = _spec(_ctx(), name)
    _rotation("set", name, source="set",
              obtain=lambda: _read_raw(from_clipboard, stdin, from_file, kind=spec.kind),
              revokes_old=effective_revokes_old(spec, "set", None), expires=expires, yes=yes,
              force=force, dry_run=dry_run, resume=resume, abort=abort)


@_command("rotate")
def rotate(
    name: Annotated[str, typer.Argument(autocompletion=completion.token_names)],
    from_clipboard: _FromClipboard = False,
    stdin: _Stdin = False,
    from_file: _FromFile = None,
    expires: _Expires = None,
    yes: _Yes = False,
    force: _Force = False,
    dry_run: _DryRun = False,
    resume: _Resume = False,
    abort: _Abort = False,
) -> None:
    """Rotate through the configured rotate plugin (v1: 'manual' = set with a hint)."""
    _exclusive(from_clipboard=from_clipboard, stdin=stdin, from_file=from_file is not None)
    if (resume or abort) and (from_clipboard or stdin or from_file is not None):
        raise CliError("--resume/--abort take no new value")
    spec = _spec(_ctx(), name)
    if not (resume or abort):
        if spec.rotate is None:
            raise CliError("no rotate plugin configured; use 'tok set'")
        if spec.rotate.plugin != "manual":
            raise CliError("only the 'manual' rotate plugin is supported in v1")
        if spec.rotate.hint and not dry_run:
            typer.echo(f"Create the new token by hand: {spec.rotate.hint}")
    _rotation("rotate", name, source="rotate",
              obtain=lambda: _read_raw(from_clipboard, stdin, from_file, kind=spec.kind),
              revokes_old=effective_revokes_old(spec, "rotate", False), expires=expires,
              yes=yes, force=force, dry_run=dry_run, resume=resume, abort=abort)


@_command("restore")
def restore(
    name: Annotated[str, typer.Argument(autocompletion=completion.token_names)],
    version: Annotated[str | None, typer.Argument(
        autocompletion=completion.versions,
        help="Archive id or fingerprint prefix (default: newest 'replaced').")] = None,
    expires: _Expires = None,
    yes: _Yes = False,
    force: _Force = False,
    dry_run: _DryRun = False,
    resume: _Resume = False,
    abort: _Abort = False,
) -> None:
    """Make an archived version active again (a rotation)."""
    ctx = _ctx()
    spec = _spec(ctx, name)
    ref = version
    if ref is None and not (resume or abort):
        newest = next((e for e in ctx.storage.versions(name) if e.reason == "replaced"), None)
        if newest is None:
            raise CliError(f"no replaced version of {name!r} in the archive; "
                           f"pass a VERSION from 'tok history {name}'")
        ref = newest.id
    _rotation("restore", name, source="restore",
              obtain=lambda: ctx.storage.read_version(name, ref),
              revokes_old=effective_revokes_old(spec, "restore", None), expires=expires,
              yes=yes, force=force, dry_run=dry_run, resume=resume, abort=abort,
              restore_ref=None if (resume or abort) else ref)


# ---- history / list / show -------------------------------------------------------------------

_Json = Annotated[bool, typer.Option("--json", help="Machine-readable output.")]


@app.command("help")
def help_(
    ctx: typer.Context,
    command: Annotated[list[str] | None, typer.Argument(
        metavar="[COMMAND]...", autocompletion=completion.command_words,
        help="Command to explain, e.g. 'expose add'.")] = None,
) -> None:
    """Show help for tok or for one command (same as --help)."""
    target, target_ctx = ctx.find_root().command, ctx.find_root()
    for part in command or []:
        sub = target.get_command(target_ctx, part) if hasattr(target, "get_command") else None
        if sub is None:
            typer.echo(f"error: no such command {' '.join(command or [])!r}; see 'tok help'",
                       err=True)
            raise typer.Exit(1)
        target_ctx = typer.Context(sub, info_name=part, parent=target_ctx)
        target = sub
    # typer's rich help prints itself and returns "", then a newline follows, as with --help
    typer.echo(target.get_help(target_ctx))


@app.command("explain")
def explain_(
    name: Annotated[str | None, typer.Argument(
        metavar="[TOPIC|FIELD|PLUGIN]", autocompletion=completion.explain_entries,
        help="e.g. rotation, token.expires, expose.template; none: the overview.")] = None,
    list_all: Annotated[bool, typer.Option("--list", help="Every name it explains.")] = False,
) -> None:
    """What tok is and why: concepts, manifest and settings fields, built-in plugins."""
    if list_all:
        typer.echo("\n".join(explain.entries()))
        return
    try:
        typer.echo(explain.explain(name), nl=False)
    except explain.UnknownEntry as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(1) from None


@completion_app.command("zsh")
def completion_zsh() -> None:
    """Print the zsh completion script ('tok setup --only completion' installs it)."""
    typer.echo(completion.ZSH, nl=False)


@completion_app.command("preview", hidden=True)
def completion_preview(
    words: Annotated[list[str] | None, typer.Argument()] = None,
) -> None:
    """The fzf-tab preview of one candidate: WORD, then the command line so far."""
    words = words or []
    typer.echo(completion.preview(words[0], words[1:]) if words else "", nl=False)


@_command("history")
def history(
    name: Annotated[str, typer.Argument(autocompletion=completion.token_names)],
    as_json: _Json = False,
) -> None:
    """Versions of a token: time, reason, fingerprint, check result."""
    ctx = _ctx()
    spec = _spec(ctx, name)
    st = ctx.state.load(name)
    by_fp = {v.get("fingerprint"): v for v in st.versions}
    rows: list[dict] = []
    if ctx.storage.exists(name):
        fp = ctx.fingerprint(name, ctx.storage.read(name))
        created = (by_fp.get(fp) or {}).get("created")
        rows.append({"id": None, "ts": created, "reason": "active", "fingerprint": fp,
                     "check": _check_label(spec, st)})
    else:
        rows.append({"id": None, "ts": None, "reason": "missing", "fingerprint": None,
                     "check": "-"})
    for entry in ctx.storage.versions(name):
        check = (by_fp.get(entry.fingerprint) or {}).get("check")
        rows.append({"id": entry.id, "ts": entry.ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                     "reason": entry.reason, "fingerprint": entry.fingerprint,
                     "check": str(check) if check else "-"})
    if as_json:
        _json(rows)
        return
    _table(["TS", "REASON", "FINGERPRINT", "CHECK"],
           [[r["ts"] or "-", r["reason"], r["fingerprint"] or "-", r["check"]] for r in rows])


@_command("list")
def list_(
    as_json: _Json = False,
    failing: Annotated[bool, typer.Option("--failing", help="Only tokens needing attention.")] = False,
    expiring: Annotated[str | None, typer.Option("--expiring", metavar="Nd",
                                                 help="Only tokens expiring within N days.")] = None,
    deleted: Annotated[bool, typer.Option(
        "--deleted", help="List the trash instead: deleted tokens tok resurrect can bring "
        "back (name, deleted at, kind, archived versions).")] = False,
) -> None:
    """One line per token: class, check, expiry, expose, state. --deleted lists the trash."""
    ctx = _ctx()
    if deleted:
        if failing or expiring is not None:
            raise CliUsageError("--deleted cannot be combined with --failing or --expiring")
        _list_deleted(ctx, as_json)
        return
    within = None
    if expiring is not None:
        within = _days_option("--expiring", expiring)
    rows = []
    for name, spec in ctx.manifest.tokens.items():
        st = ctx.state.load(name)
        when, _ = _expires(spec, st)
        row = {"name": name, "kind": spec.kind, "class": spec.clearance, "check": _check_label(spec, st),
               "expires": when.isoformat() if when else None,
               "days": _days_left(when) if when else None,
               "expose": {"ok": _exposes_ok(ctx, name), "total": len(spec.expose)},
               "state": _token_state(ctx, name)}
        if failing and (spec.retired or row["check"] != "invalid" and row["state"] == "ok"):
            continue
        if within is not None and (spec.retired or row["days"] is None or row["days"] > within):
            continue
        rows.append(row)
    if as_json:
        _json(rows)
        return
    _table(["NAME", "CLASS", "CHECK", "EXPIRES", "EXPOSE", "STATE"],
           [[r["name"], r["class"], r["check"],
             _expires_label(date.fromisoformat(r["expires"]) if r["expires"] else None),
             f"{r['expose']['ok']}/{r['expose']['total']}", r["state"]] for r in rows])


_MAX_DAYS = 36500  # a hundred years; more would overflow the date arithmetic


def _days_option(option: str, text: str) -> int:
    m = _DAYS_RE.fullmatch(text.strip())
    if not m or len(m.group(1)) > 6 or int(m.group(1)) > _MAX_DAYS:
        raise CliError(f"{option} takes a number of days up to {_MAX_DAYS}, e.g. 30d")
    return int(m.group(1))


def _user_only(ctx: Ctx, message: str = authz.USER_CALL) -> None:
    """delete, resurrect, purge and the vault key commands are refused in an agent session
    (an agents.env_markers variable is set), with no flag to override it: the guard hook is
    only a regex."""
    if authz.agent_session(ctx.manifest.agent_markers) is not None:
        raise CliError(message)


def _not_unsealed_by_agent(ctx: Ctx, name: str) -> None:
    """A change that would store a sealed token plain (file-ref, ssh-config, storage=plain)
    is refused in an agent session; a token already plain may stay so."""
    if vaultsync.effective_storage(ctx.home, ctx.manifest, ctx.settings, name)[0] == "sealed":
        _user_only(ctx, authz.UNSEAL_CALL)


def _list_deleted(ctx: Ctx, as_json: bool) -> None:
    rows = []
    for e in trash.entries(ctx.home):
        spec = e.spec()
        rows.append({"name": e.name, "deleted": e.deleted.strftime("%Y-%m-%dT%H:%M:%SZ"),
                     "kind": spec.kind if spec else None, "versions": e.versions(ctx.home),
                     "state": e.state, "trash": e.path.name})
    if as_json:
        _json(rows)
        return
    if not rows:
        typer.echo("the trash is empty")
        return
    _table(["NAME", "DELETED", "KIND", "VERSIONS", "STATE"],
           [[r["name"], r["deleted"], r["kind"] or "?", str(r["versions"]), r["state"]]
            for r in rows])


# Plain fields `tok edit` may change; the value, exposes, check and rotate have their own ways.
_EDITABLE = {k: {"string": str, "date": date, "bool": bool}[t]
             for k, t in schema.editable_fields().items()}
_BOOLS = {"true": True, "yes": True, "false": False, "no": False}
_META_RE = re.compile(r"meta\.([A-Za-z0-9_-]+)")


@_command("edit")
def edit(
    name: Annotated[str, typer.Argument(autocompletion=completion.token_names,
                                        help="Token name.")],
    pairs: Annotated[list[str] | None, typer.Argument(
        metavar="FIELD=VALUE...", autocompletion=completion.edit_fields,
        help="Fields to set: description, provider, provider_name, expires, retired, "
             "meta.KEY (free notes, never secrets); name=NEW renames the token first "
             "(tok rename), then sets the other fields on NEW.")] = None,
    unset: Annotated[list[str] | None, typer.Option(
        "--unset", metavar="FIELD", autocompletion=completion.unset_fields,
        help="Remove a field (repeatable).")] = None,
) -> None:
    """Change plain fields of a token in tokens.toml (comments are kept); never the value.
    name=NEW renames the token (same as tok rename) before the other fields are set."""
    ctx = _ctx()
    spec = _spec(ctx, name)
    if _new_name_of(pairs) is None:
        _not_renaming(ctx, name)  # edit OLD name=NEW is the rename itself, which resumes
    touched = {p.partition("=")[0] for p in pairs or []} | set(unset or [])
    if "meta.username" in touched and _has_web_login(spec):
        _user_only(ctx, authz.LOGIN_SETUP_CALL)
    changes: dict[str, Any] = {}
    new_name: str | None = None
    for pair in pairs or []:
        key, sep, raw = pair.partition("=")
        if not sep:
            raise CliError(f"expected FIELD=VALUE, got {pair!r}")
        if key == "name":  # not a manifest field: the name is the table key
            new_name = raw
            continue
        kind = _EDITABLE.get(key)
        if kind is bool and raw.lower() not in _BOOLS:
            raise CliError(f"{key} takes true or false, got {raw!r}")
        changes[key] = (_parse_date(raw) if kind is date
                        else _BOOLS[raw.lower()] if kind is bool else raw)
    for key in unset or []:
        changes[key] = None
    if not changes and new_name is None:
        raise CliError("nothing to change: give FIELD=VALUE or --unset FIELD")
    unknown = sorted(k for k in changes if k not in _EDITABLE and not _META_RE.fullmatch(k))
    if unknown:
        raise CliError(f"cannot edit {', '.join(unknown)}; editable fields: "
                       f"{', '.join(_EDITABLE)}, meta.KEY, name=NEW (renames) "
                       "(the value: tok set, exposes: tok expose)")
    if changes.get("storage") == "plain":
        _not_unsealed_by_agent(ctx, name)
    if new_name is not None:
        _rename(ctx, name, new_name, dry_run=False)
        name = new_name
    if not changes:
        return
    for key, value in changes.items():
        meta = _META_RE.fullmatch(key)
        if meta:
            ctx.manifest.set_meta(name, meta.group(1), value)
        else:
            ctx.manifest.set_field(name, key, value)
    ctx.manifest.save()
    if "storage" in changes:
        vaultsync.sync_token(ctx, name)
    ctx.audit.append("edit", token=name, details={
        "set": sorted(k for k, v in changes.items() if v is not None),
        "unset": sorted(k for k, v in changes.items() if v is None)})
    for key, value in changes.items():
        shown = str(value).lower() if isinstance(value, bool) else value
        typer.echo(f"{name}: {key} = {shown}" if value is not None else f"{name}: {key} removed")


def _new_name_of(pairs: list[str] | None) -> str | None:
    """The NEW of a `name=NEW` pair given to `tok edit`, else None."""
    names = [p.partition("=")[2] for p in pairs or [] if p.partition("=")[0] == "name"]
    return names[-1] if names else None


def _rename(ctx: Ctx, old: str, new: str, *, dry_run: bool) -> None:
    _valid_name(old)
    try:
        p = renaming.plan(ctx, old, new) if dry_run else renaming.run(ctx, old, new)
    except renaming.RenameError as e:
        raise CliError(str(e)) from None
    new_file = ctx.home.token_file(new)
    if dry_run:
        typer.echo(f"dry run, nothing changed: {old} -> {new}")
    else:
        typer.echo(f"{old} -> {new}" + (" (finished an interrupted rename)" if p.resuming else ""))
    for step in p.steps(ctx.home):
        typer.echo(f"  {step}")
    for path in p.file_refs:
        text = (f"file-ref {path} reads {ctx.home.token_file(old)}; "
                f"make it read {new_file} instead")
        if dry_run:
            typer.echo(f"  then: {text}")
        else:
            _warn(text)
    for path, named in p.run_refs:
        text = (f"run-ref {path} names {old}; change it to {new}" if named else
                f"run-ref {path} uses {old} without naming it; check that it still finds {new}")
        if dry_run:
            typer.echo(f"  then: {text}")
        else:
            _warn(text)
    if dry_run or not ctx.manifest.tokens[new].expose:
        return
    typer.echo(new)
    for i, (ref, res) in enumerate(expose.status(ctx, new), 1):
        typer.echo(_expose_line(i, ref, res.data["state"], res.message))


@_command("rename")
def rename(
    old: Annotated[str, typer.Argument(autocompletion=completion.token_names,
                                       help="Current token name.")],
    new: Annotated[str, typer.Argument(help="New name: lowercase letters, digits, '_', '-'.")],
    dry_run: _DryRun = False,
) -> None:
    """Rename a token: its value, archive, state, backups, tokens.toml entry and the live
    maps (git-hosts, env.zsh, ssh_config) follow; never the value itself. Run it again to
    finish an interrupted rename."""
    _rename(_ctx(), old, new, dry_run=dry_run)


# ---- delete / resurrect / purge (tokward.trash) ------------------------------------------------


def _delete_summary(ctx: Ctx, p: trash.DeletePlan) -> None:
    """What `tok delete` takes away: file names, counts and manifest fields, never a value."""
    home, name, spec = ctx.home, p.name, p.spec
    value = home.token_file(name)
    if tokenops.exists(value):
        where = display(value)
    elif p.entry is not None and tokenops.exists(p.entry / value.relative_to(home.root)):
        where = f"already in {display(p.entry)}"
    else:
        where = "missing"
    state = "retired" if spec and spec.retired else "active"
    typer.echo(f"{name} ({spec.kind if spec else '?'}, {state})"
               + (" - finishing an interrupted delete" if p.resuming else ""))
    typer.echo(f"  value: {where}")
    typer.echo(f"  archived versions: {p.versions}")
    typer.echo(f"  state file: {'yes' if tokenops.exists(home.state_file(name)) else 'no'}")
    if not p.exposes:
        typer.echo("  exposes: none")
    for i, ref in enumerate(p.exposes, 1):
        args = " ".join(f"{k}={v}" for k, v in ref.args.items())
        typer.echo(redact.redact(f"  expose [{i}] {ref.plugin} {args}".rstrip()))


def _left_behind(ctx: Ctx, name: str, refs: list[PluginRef]) -> list[str]:
    """One line per expose whose foreign file or place keeps the value (or a reference to
    it) after the delete; the live maps are regenerated instead. Foreign files are never
    edited."""
    out = []
    for ref in refs:
        if ref.plugin in tokenops.MAP_PLUGINS:
            continue
        args = ref.args
        if ref.plugin == tokenops.FILE_REF:
            out.append(f"{args.get('path', expose_id(ref))} still refers to "
                       f"{display(ctx.home.token_file(name))}; the reference is still there "
                       "and tok will no longer update it")
        elif ref.plugin == tokenops.RUN_REF:
            out.append(f"{args.get('path', expose_id(ref))} asks tok for {name}; "
                       "that will fail now")
        elif ctx.expose_kind(ref, name) == "manual":
            out.append(f"{ref.plugin} {args.get('where', expose_id(ref))}: the value is still "
                       "there; tok will no longer track it")
        else:
            target = args.get("target") or args.get("path") or expose_id(ref)
            out.append(f"{target} still holds the value ({ref.plugin}); tok will no longer "
                       "update it")
    return [redact.redact(line) for line in out]


@_command("delete")
def delete(
    name: Annotated[str, typer.Argument(autocompletion=completion.token_names,
                                        help="Token to delete.")],
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Do not ask; move the token to "
                                      "the trash (tok resurrect brings it back).")] = False,
    force: Annotated[bool, typer.Option("--force", help="Do not ask; remove the token for "
                                        "good, without the trash.")] = False,
    dry_run: _DryRun = False,
) -> None:
    """Delete a token: its value, archive, state, backups and tokens.toml entry go to the
    trash (tok list --deleted, tok resurrect, tok purge), and the live maps (git-hosts,
    env.zsh, ssh_config) are regenerated without it. Asks first; run it again to finish an
    interrupted delete."""
    ctx = _ctx()
    _user_only(ctx)
    _valid_name(name)
    if yes and force:
        raise CliUsageError("use only one of --yes, --force")
    try:
        p = trash.plan_delete(ctx, name, force=force)
    except trash.TrashError as e:
        raise CliError(str(e)) from None
    _delete_summary(ctx, p)
    notes = _left_behind(ctx, name, p.exposes)
    if dry_run:
        typer.echo(f"dry run, nothing changed: delete {name}"
                   + (" for good" if force else " to the trash"))
        for step in p.steps(ctx.home):
            typer.echo(f"  {step}")
        for note in notes:
            typer.echo(f"  then: {note}")
        return
    if not (yes or force):
        if not _interactive():
            raise CliError("tok delete asks first; without a terminal pass --yes (to the "
                           "trash) or --force (for good)")
        if not typer.confirm(f"Move {name} to the trash?", default=False, err=True):
            typer.echo("nothing changed")
            raise typer.Exit(1)
    try:
        p = trash.delete(ctx, name, force=force)
    except trash.TrashError as e:
        raise CliError(str(e)) from None
    if force:
        typer.echo(f"deleted {name} for good")
    else:
        typer.echo(f"deleted {name}: in the trash as {p.entry.name if p.entry else '?'} "
                   f"(tok resurrect {name} brings it back)")
    for note in notes:
        _warn(note)


@_command("resurrect")
def resurrect(
    name: Annotated[str, typer.Argument(autocompletion=completion.deleted_names,
                                        help="Deleted token to bring back (tok list "
                                             "--deleted).")],
) -> None:
    """Bring back the newest trash entry of a deleted token: value, archive, state and
    tokens.toml entry; the live maps are regenerated. Run it again to finish an interrupted
    resurrect."""
    ctx = _ctx()
    _user_only(ctx)
    _valid_name(name)
    try:
        p, left = trash.resurrect(ctx, name)
    except trash.TrashError as e:
        raise CliError(str(e)) from None
    vaultsync.sync_token(ctx, name)
    typer.echo(f"resurrected {name} from {p.entry.path.name}")
    for path in left:
        _warn(f"{display(path)} was left in the trash entry; tok did not expect it")
    spec = ctx.manifest.tokens[name]
    if not spec.expose:
        return
    typer.echo(name)
    stale = False
    for i, (ref, res) in enumerate(expose.status(ctx, name), 1):
        state = res.data["state"]
        stale = stale or state in ("stale", "drift", "missing")
        typer.echo(_expose_line(i, ref, state, res.message))
    if stale:
        _print_hints([(f"tok expose apply {name} (copies may be stale or changed while "
                       "the token was in the trash)")])


@_command("purge")
def purge(
    name: Annotated[str | None, typer.Argument(
        autocompletion=completion.deleted_names,
        help="Only this token's trash entries (default: all).")] = None,
    older_than: Annotated[str | None, typer.Option(
        "--older-than", metavar="Nd", help="Only entries deleted more than N days ago.")] = None,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Do not ask.")] = False,
    dry_run: _DryRun = False,
) -> None:
    """Empty the trash: remove deleted tokens for good (values and archive included).
    Asks first."""
    ctx = _ctx()
    _user_only(ctx)
    if name is not None:
        _valid_name(name)
    days = _days_option("--older-than", older_than) if older_than is not None else None
    chosen, skipped = trash.to_purge(ctx.home, name, days)
    for e in skipped:
        command = "delete" if e.state == trash.DELETING else "resurrect"
        _warn(f"skipping {e.path.name}: an unfinished {command}; run 'tok {command} "
              f"{e.name}' first")
    if not chosen:
        typer.echo("nothing to purge")
        return
    typer.echo("remove for good:")
    for e in chosen:
        typer.echo(f"  {e.name}  deleted {e.deleted.strftime('%Y-%m-%dT%H:%M:%SZ')}  "
                   f"{e.versions(ctx.home)} archived versions  ({display(e.path)})")
    if dry_run:
        typer.echo("dry run, nothing changed")
        return
    if not yes:
        if not _interactive():
            raise CliError("tok purge asks first; without a terminal pass --yes")
        if not typer.confirm(f"Remove {len(chosen)} trash entr{'y' if len(chosen) == 1 else 'ies'}"
                             " for good?", default=False, err=True):
            typer.echo("nothing changed")
            raise typer.Exit(1)
    try:
        trash.purge(ctx, chosen, done=lambda e: typer.echo(f"purged {e.path.name}"))
    except trash.TrashError as e:
        raise CliError(str(e)) from None


def _display(ctx: Ctx, name: str, spec: TokenSpec, st: TokenState, value: str) -> str:
    """The value as show prints it; an SSH key from the type and fingerprint recorded with
    its version, else read from the vault file in place (never a copy elsewhere)."""
    fp = ctx.fingerprint(name, value)
    cached = next((v.get("ssh_key") for v in reversed(st.versions)
                   if v.get("fingerprint") == fp and v.get("ssh_key")), None)
    return kinds.display(spec.kind, value, key_file=ctx.home.token_file(name), cached=cached)


@_command("show")
def show(
    name: Annotated[str, typer.Argument(autocompletion=completion.token_names)],
    as_json: _Json = False,
) -> None:
    """Everything about a token; the value only masked."""
    ctx = _ctx()
    spec = _spec(ctx, name)
    st = ctx.state.load(name)
    value = ctx.storage.read(name) if ctx.storage.exists(name) else None
    when, when_source = _expires(spec, st)
    last = _own_check(st)
    archived = len(ctx.storage.versions(name))
    data = {
        "name": name,
        "value": _display(ctx, name, spec, st, value) if value is not None else "missing",
        "kind": spec.kind,
        # A password's length is itself a hint: always masked, whatever its length.
        "length": len(value) if value is not None and spec.kind != "password" else None,
        "fingerprint": ctx.fingerprint(name, value) if value is not None else None,
        "description": spec.description,
        "provider": spec.provider,
        "provider_name": spec.provider_name,
        "meta": {k: v.isoformat() if isinstance(v, date) else v for k, v in spec.meta.items()},
        "class": spec.clearance,
        "storage": dict(zip(("storage", "reason"), vaultsync.effective_storage(
            ctx.home, ctx.manifest, ctx.settings, name), strict=True)),
        "check": {"plugin": spec.check.plugin if spec.check else None,
                  "result": _check_label(spec, st), "ts": last.get("ts")},
        "expires": when.isoformat() if when else None,
        "expires_source": when_source,
        "expose": {"ok": _exposes_ok(ctx, name), "total": len(spec.expose),
                   "places": [ref.plugin for ref in spec.expose]},
        "versions": archived + (1 if value is not None else 0),
        "state": _token_state(ctx, name),
    }
    if as_json:
        _json(data)
        return
    check = data["check"]
    check_text = (f"{check['plugin']}: {check['result']}"
                  + (f" ({check['ts']})" if check["ts"] else "")) if check["plugin"] else "-"
    expires_text = (f"{_expires_label(when)}, {when_source}" if when else "unknown")
    lines = [
        ("name", name), ("kind", spec.kind), ("value", data["value"]),
        ("length", data["length"] if data["length"] is not None else "-"),
        ("fingerprint", data["fingerprint"] or "-"),
        ("description", spec.description or "-"), ("provider", spec.provider or "-"),
        ("as named", spec.provider_name or "-"),
        ("class", spec.clearance), ("storage", _storage_text(ctx, name)), ("check", check_text), ("expires", expires_text),
        ("expose", f"{data['expose']['ok']}/{len(spec.expose)}"
                   + (" (" + ", ".join(data["expose"]["places"]) + ")" if spec.expose else "")),
        ("versions", data["versions"]), ("state", data["state"]),
        *((f"meta.{k}", v) for k, v in data["meta"].items()),
    ]
    width = max(13, *(len(key) + 2 for key, _ in lines))
    for key, val in lines:
        typer.echo(redact.redact(f"{key + ':':<{width}}{val}"))


# ---- check -----------------------------------------------------------------------------------

_CHECK_RESULT = {0: "valid", 1: "invalid", 2: "unverifiable"}


@_command("check")
def check(
    name: Annotated[str | None, typer.Argument(autocompletion=completion.checked_token_names,
                                               help="Token to check (default: all with a check).")] = None,
    as_json: _Json = False,
) -> None:
    """Verify tokens with their check plugin. Exit 0 all valid, 1 some invalid, 2 some unverifiable."""
    ctx = _ctx()
    if name is not None:
        _spec(ctx, name)
        names = [name]
    else:
        names = [n for n, spec in ctx.manifest.tokens.items() if spec.check is not None]
    rows = []
    for n in names:
        res = checks.run_check(ctx, n)
        if res is None:
            if as_json:
                continue
            typer.echo(f"{n}: no check configured")
            continue
        rows.append({"name": n, "result": _CHECK_RESULT[res.exit_code], "exit": res.exit_code,
                     "message": res.message})
    if as_json:
        _json(rows)
    elif rows:
        _table(["NAME", "RESULT", "MESSAGE"],
               [[r["name"], r["result"], _one_line(r["message"])] for r in rows])
    codes = {r["exit"] for r in rows}
    raise typer.Exit(1 if 1 in codes else 2 if 2 in codes else 0)


# ---- get / copy / run ------------------------------------------------------------------------


def _read_for(ctx: Ctx, name: str, action: authz.Action) -> str:
    """Authorize, then read the active value (registered for redaction by storage)."""
    _spec(ctx, name)
    authz.authorize(current_actor(), name, action)
    return ctx.storage.read(name)


@_command("emit", help="Same as 'tok get' (for configs that run a command to fetch a "
                        "credential, e.g. an MCP server's headersHelper).")
@_command("get")
def get(
    typer_ctx: typer.Context,
    name: Annotated[str, typer.Argument(autocompletion=completion.token_names)],
    fmt: Annotated[str | None, typer.Option(
        "--format", "-f", autocompletion=completion.format_names,
        help="raw (default), bearer, basic, a [formats] name from settings.toml, or a "
             "template such as 'token {token}' (tok explain formats).")] = None,
    username: Annotated[str | None, typer.Option(
        "--username", help="{username} in the format (default: the token's meta.username).")
    ] = None,
    header: Annotated[str | None, typer.Option(
        "--header", metavar="NAME", help='Print {"NAME": "<formatted value>"} as JSON.')
    ] = None,
) -> None:
    """Print the value (no trailing newline unless stdout is a terminal). A long-running app
    calls this itself when it needs the token; an agent uses 'tok run' (tok explain apps)."""
    ctx = _ctx()
    spec = _spec(ctx, name)
    if spec.kind == "ssh-key" and (fmt or "raw") != "raw":
        raise CliError("formats do not apply to SSH keys")
    template = formats.resolve(fmt or "raw", ctx.settings.formats)
    value = _read_for(ctx, name, authz.Action.GET)
    fields = {"token": value, **{f"meta.{k}": str(v) for k, v in spec.meta.items()}}
    user = username if username is not None else spec.meta.get("username")
    if user is not None:
        fields["username"] = str(user)
    out = formats.render(template, fields)
    if header is not None:
        out = json.dumps({header: out})
    details = {"format": fmt} if fmt else {}
    if header is not None:
        details["header"] = header
    ctx.audit.append(typer_ctx.info_name or "get", token=name, fingerprint=ctx.fingerprint(name, value),
                     details=details or None)
    sys.stdout.write(out + ("\n" if sys.stdout.isatty() else ""))
    sys.stdout.flush()


@_command("copy")
def copy(name: Annotated[str, typer.Argument(autocompletion=completion.token_names)]) -> None:
    """Copy the value to the clipboard; cleared after 30 s (settings.toml) if still unchanged."""
    ctx = _ctx()
    value = _read_for(ctx, name, authz.Action.COPY)
    if ctx.manifest.tokens[name].kind == "ssh-key":
        _warn(SSH_COPY_WARNING)
    fp = ctx.fingerprint(name, value)
    get_system().clipboard_copy(value)
    delay = clipboard.clear_delay(ctx.settings.clipboard_clear_seconds)
    clipboard.schedule_clear(fp, delay, ctx.kind_of(name))
    ctx.audit.append("copy", token=name, fingerprint=fp)
    typer.echo(f"copied {name} to the clipboard; it is cleared in {delay:g}s if unchanged",
               err=True)


class _SplitAtDoubleDash(TyperCommand):
    """Keeps everything after `--` verbatim as the child command (Click would drop the `--`)."""

    def parse_args(self, ctx: Any, args: list[str]) -> list[str]:
        if "--" in args:
            i = args.index("--")
            ctx.meta["tok_command"] = list(args[i + 1:])
            args = args[:i]
        else:
            ctx.meta["tok_command"] = []
        return super().parse_args(ctx, args)


def _default_var(spec: TokenSpec) -> str:
    for ref in spec.expose:
        var = ref.args.get("var")
        if ref.plugin == "env-file" and isinstance(var, str) and var:
            return var
    return "TOK_" + spec.name.upper().replace("-", "_")


_SIGPIPE_EXIT = 141  # 128 + SIGPIPE, what a shell reports for a closed pipe reader
_INTERRUPT_EXIT = 130  # 128 + SIGINT


class _Pump(threading.Thread):
    """Copies one output stream of the child line by line, with token values masked.

    Bytes stay bytes: lines are decoded with surrogateescape, redacted and re-encoded, so
    non-UTF-8 output passes through unchanged. A failing write never stops the draining (the
    child would block on a full pipe); a closed stdout reader (BrokenPipeError) calls
    `on_broken_pipe`. Any other failure calls `on_failure`, so tok can never hang on a pump.
    """

    def __init__(self, src: Any, dst: Any, lock: threading.Lock,
                 on_broken_pipe: Callable[[], None], on_failure: Callable[[], None]):
        super().__init__(daemon=True)
        self.src, self.dst, self.lock = src, dst, lock
        self.on_broken_pipe, self.on_failure = on_broken_pipe, on_failure

    def run(self) -> None:
        writing = True
        try:
            for raw in iter(self.src.readline, b""):
                if not writing:
                    continue  # keep draining, discard
                text = redact.redact(raw.decode("utf-8", errors="surrogateescape"))
                try:
                    self._write(text.encode("utf-8", errors="surrogateescape"))
                except BrokenPipeError:
                    writing = False
                    self.on_broken_pipe()
                except (OSError, UnicodeError, ValueError):
                    writing = False
        except BaseException:  # noqa: BLE001 -- a dead pump must not leave tok waiting
            self.on_failure()
        finally:
            try:
                self.src.close()
            except OSError:
                pass

    def _write(self, data: bytes) -> None:
        with self.lock:
            buffer = getattr(self.dst, "buffer", None)
            if buffer is None:
                self.dst.write(data.decode("utf-8", errors="replace"))
                self.dst.flush()
                return
            self.dst.flush()  # text already queued on the wrapper goes first
            buffer.write(data)
            buffer.flush()


def _silence(stream: Any) -> None:
    """Point a broken stdout at /dev/null so the flush at interpreter exit cannot fail."""
    try:
        fd = os.open(os.devnull, os.O_WRONLY)
        os.dup2(fd, stream.fileno())
        os.close(fd)
    except (OSError, ValueError, AttributeError):
        pass  # not a real file (e.g. under a test runner)


def _stop(proc: subprocess.Popen) -> None:
    """Terminate the child, then kill it if it does not exit promptly."""
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    except OSError:
        pass


def _run_masked(cmd: list[str], env: dict[str, str]) -> int:
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    trouble = {"broken_pipe": False, "failed": False}

    def broken_pipe() -> None:
        trouble["broken_pipe"] = True
        _silence(sys.stdout)
        _stop_async(proc)

    def failed() -> None:
        trouble["failed"] = True
        _stop_async(proc)

    lock = threading.Lock()
    pumps = [_Pump(proc.stdout, sys.stdout, lock, broken_pipe, failed),
             _Pump(proc.stderr, sys.stderr, lock, lambda: None, failed)]
    try:
        for t in pumps:
            t.start()
        code = proc.wait()
        for t in pumps:
            # Output may still come from grandchildren; once something went wrong, do not wait.
            t.join(timeout=2 if trouble["broken_pipe"] or trouble["failed"] else None)
    except KeyboardInterrupt:
        _stop(proc)
        return _INTERRUPT_EXIT
    if trouble["broken_pipe"]:
        return _SIGPIPE_EXIT
    return code if code >= 0 else 128 - code


def _stop_async(proc: subprocess.Popen) -> None:
    threading.Thread(target=_stop, args=(proc,), daemon=True).start()


def _stdout_is_tty() -> bool:
    try:
        return sys.stdout.isatty()
    except (AttributeError, ValueError):
        return False


@_command("run", cls=_SplitAtDoubleDash)
def run(
    typer_ctx: typer.Context,
    tokens: Annotated[list[str], typer.Argument(metavar="NAME[=VAR]... -- CMD...",
                                                autocompletion=completion.token_names)],
    no_mask: Annotated[bool, typer.Option("--no-mask", help="Do not mask the value in the "
                                          "command's output.")] = False,
) -> None:
    """Run CMD with tokens in its environment (default VAR: first env-file expose, else
    TOK_<NAME>). The value is masked as *** in the output unless --no-mask. Your shell
    expands $VAR before tok runs, so `-- echo $VAR` prints nothing: use `-- sh -c 'echo $VAR'`.
    For one-off commands and scheduled jobs; a long-running app calls 'tok get' itself
    (tok explain apps)."""
    ctx = _ctx()
    cmd = typer_ctx.meta.get("tok_command") or []
    if not cmd:
        raise CliError("missing command: use 'tok run NAME[=VAR]... -- CMD...'")
    env = dict(os.environ)
    handed_out: list[tuple[str, str]] = []
    for item in tokens:
        name, sep, var = item.partition("=")
        spec = _spec(ctx, name)
        var = var if sep else _default_var(spec)
        if not _VAR_RE.match(var):
            raise CliError(f"invalid environment variable name for {name}")
        env[var] = _read_for(ctx, name, authz.Action.RUN)
        handed_out.append((name, ctx.fingerprint(name, env[var])))
    command = Path(cmd[0]).name  # the command only, never its arguments
    for name, fp in handed_out:
        ctx.audit.append("run", token=name, fingerprint=fp, details={"command": command})
    mode = ctx.settings.run_mask  # "on" always masks, "off" never, "tty-auto" off a terminal
    tty_auto = mode == "tty-auto"
    mask_output = not no_mask and (mode == "on" or (tty_auto and not _stdout_is_tty()))
    if not no_mask and tty_auto and not mask_output:
        _warn("output on a terminal is not masked")
    try:
        if mask_output:
            code = _run_masked(cmd, env)
        else:
            proc = subprocess.Popen(cmd, env=env)
            try:
                code = proc.wait()
            except KeyboardInterrupt:
                _stop(proc)
                code = _INTERRUPT_EXIT
            code = code if code >= 0 else 128 - code
    except FileNotFoundError:
        raise CliError(f"command not found: {command}") from None
    except PermissionError:
        raise CliError(f"command not executable: {command}") from None
    if code != 0:
        raise typer.Exit(code)


# ---- login ----------------------------------------------------------------------------------

# -I: no current directory or PYTHON* variables on the path; the child gets the password.
LOGIN_SERVICE = [sys.executable, "-I", "-m", "tokward.loginsvc"]
LOGIN_START_TIMEOUT = 5.0


def _start_login_service(config: dict) -> int:
    """Start the one-shot service detached, hand it CONFIG (the value included) on stdin and
    return its port. The value never goes into argv or the environment."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("TOK_") or k == "TOK_ACTOR"}
    proc = subprocess.Popen(LOGIN_SERVICE, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, start_new_session=True, env=env,
                            cwd="/")
    try:
        proc.stdin.write(json.dumps(config).encode())
        proc.stdin.close()
        ready, _, _ = select.select([proc.stdout], [], [], LOGIN_START_TIMEOUT)
        line = proc.stdout.readline() if ready else b""
        return int(json.loads(line)["port"])
    except (OSError, ValueError, KeyError, TypeError):
        proc.kill()
        proc.wait()
        raise CliError("the login service did not start") from None
    finally:
        proc.stdout.close()


@_command("login")
def login_cmd(
    url: Annotated[str, typer.Option(
        "--url", help="The login page the agent is on (required); must match one web-login "
                      "expose.")],
    name: Annotated[str | None, typer.Argument(
        autocompletion=completion.token_names,
        help="Only this token's web-login exposes.")] = None,
    ttl: Annotated[int, typer.Option(
        "--ttl", min=1, max=600, help="Seconds the service waits (default 60, at most 600).")
    ] = 60,
) -> None:
    """Arm a one-shot local service and print a JavaScript snippet that signs in on the login
    page in Chrome (tok explain login). The password never reaches the output."""
    ctx = _ctx()
    try:
        target = login.pick(ctx.manifest, url, name)
        page_origin = login.origin(url)
    except login.PatternError as e:
        raise CliError(str(e)) from None
    value = _read_for(ctx, target.token, authz.Action.LOGIN)
    fp = ctx.fingerprint(target.token, value)
    code = secrets.token_urlsafe(24)
    port = _start_login_service({
        "token": target.token, "fingerprint": fp, "origin": page_origin, "code": code,
        "username": target.username, "password": value, "selectors": target.selectors,
        "ttl": ttl, "tok_home": str(ctx.home.root)})
    pattern = str(ctx.manifest.tokens[target.token].expose[target.index].args.get("url", ""))
    ctx.audit.append("login-arm", token=target.token, fingerprint=fp,
                     details={"pattern": pattern, "origin": page_origin, "ttl": ttl})
    typer.echo(login.render_snippet(port, code, target.pattern.path))
    typer.echo(f"armed {target.token} for {page_origin}, expires in {ttl} s", err=True)


# ---- expose ----------------------------------------------------------------------------------

_MARKS = {"ok": "✓", "stale": "✗", "drift": "✗", "missing": "✗", "unknown": "?"}
_ARG_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")


def _parse_expose_args(pairs: list[str], timeout: int) -> tuple[dict[str, str], int]:
    """KEY=VALUE pairs into plugin args plus the timeout (default: `timeout`). Never echoes a
    pair (it could be a pasted secret)."""
    args: dict[str, str] = {}
    for pair in pairs:
        key, sep, val = pair.partition("=")
        if not sep or not _ARG_KEY_RE.match(key):
            raise CliError("invalid plugin argument: use KEY=VALUE with KEY like [A-Za-z_][A-Za-z0-9_-]*")
        if key == "plugin":
            raise CliError("'plugin' is the PLUGIN argument, not a KEY")
        if key == "timeout":
            if not val.isdigit() or int(val) <= 0:
                raise CliError("timeout must be a positive number of seconds")
            timeout = int(val)
            continue
        if key in args:
            raise CliError(f"argument {key!r} given twice")
        args[key] = val
    return args, timeout


def _apply_state(res: PluginResult) -> str:
    state = res.data.get("state")
    if state not in _MARKS:
        state = "ok" if res.ok else "unknown"
    return state


def _expose_line(index: int, ref: PluginRef, state: str, message: str, ok: bool = True) -> str:
    mark = "✗" if not ok and state == "ok" else _MARKS[state]
    text = f"  [{index}] {mark} {ref.plugin:<12} {state:<8} {_one_line(message)}"
    return redact.redact(text.rstrip())


def _print_applied(ctx: Ctx, name: str, results: dict[str, PluginResult]) -> list[str]:
    """Print one line per applied expose; return hints for the failed ones."""
    hints = []
    for i, ref in enumerate(ctx.manifest.tokens[name].expose, 1):
        res = results.get(expose_id(ref))
        if res is None:
            continue
        state = _apply_state(res)
        typer.echo(_expose_line(i, ref, state, res.message, res.ok))
        if not res.ok:
            hints.append(f"tok expose apply {name} --force" if state == "drift"
                         else f"fix expose {i} of {name}, then 'tok expose apply {name}'")
    return hints


def _audit_results(ctx: Ctx, action: str, name: str, results: dict[str, PluginResult]) -> None:
    failed = sorted(eid for eid, res in results.items() if not res.ok)
    ctx.audit.append(action, token=name, result="failed" if failed else "ok",
                     details={"exposes": sorted(results), "failed": failed})


def _has_web_login(spec: TokenSpec) -> bool:
    return any(ref.plugin == login.PLUGIN for ref in spec.expose)


def _web_login_args(name: str, spec: TokenSpec, args: dict[str, str]) -> None:
    """Checked before tokens.toml is written: a valid url pattern and a known username."""
    try:
        login.parse_pattern(args.get("url", ""))
    except login.PatternError as e:
        raise CliError(f"web-login url: {e}") from None
    if not (args.get("username") or spec.meta.get("username")):
        raise CliError(f"web-login needs a username: add username=NAME, or set it first with "
                       f"'tok edit {name} meta.username=NAME'")


def _ssh_config_args(ctx: Ctx, name: str, spec: TokenSpec, args: dict[str, str],
                     timeout: int) -> None:
    """Checked before tokens.toml is written: only an SSH key, `host` is asked for at a
    terminal (without one, the usage line), and the resulting ssh_config must render."""
    if spec.kind != "ssh-key":
        raise CliError(f"ssh-config needs a kind = \"ssh-key\" entry; {name} is a {spec.kind}")
    if "host" not in args:
        if not _interactive():
            raise CliUsageError(f"ssh-config needs host=HOST; usage: tok expose add {name} "
                                "ssh-config host=HOST [user=USER]")
        host = typer.prompt("Host (e.g. github.com)", err=True).strip()
        if not host:
            raise CliError("no host given")
        args["host"] = host
    # the real renderer judges host, user and conflicts on the manifest as it would be saved
    candidate = types.SimpleNamespace(tokens={
        **ctx.manifest.tokens,
        name: dataclasses.replace(
            spec, expose=[*spec.expose, PluginRef("ssh-config", args, timeout)]),
    })
    try:
        expose.render_ssh_config(ctx.home, candidate)
    except expose.SshConfigError as e:
        raise CliError(str(e)) from None


@_command("add", group=expose_app)
def expose_add(
    name: Annotated[str, typer.Argument(autocompletion=completion.token_names,
                                        help="Token name.")],
    plugin: Annotated[str, typer.Argument(autocompletion=completion.expose_plugins,
                                          help="Expose plugin, e.g. template, file-ref, "
                                          "run-ref, manual-note, git-helper, env-file, "
                                          "ssh-config.")],
    pairs: Annotated[list[str] | None, typer.Argument(metavar="KEY=VALUE...",
                                                      autocompletion=completion.expose_args,
                                                      help="Plugin arguments.")] = None,
) -> None:
    """Add an expose to tokens.toml (comments are kept) and apply it right away."""
    ctx = _ctx()
    spec = _spec(ctx, name)
    _not_renaming(ctx, name)
    args, timeout = _parse_expose_args(pairs or [], ctx.settings.plugin_timeout)
    try:
        ctx.runner.resolve("expose", plugin)
    except PluginNotFound as e:
        raise CliError(str(e)) from None
    if plugin in vaultsync.IN_PLACE:
        _not_unsealed_by_agent(ctx, name)
    if plugin == "ssh-config":
        _ssh_config_args(ctx, name, spec, args, timeout)
    if plugin == login.PLUGIN:
        _user_only(ctx, authz.LOGIN_SETUP_CALL)
        _web_login_args(name, spec, args)
    ref = PluginRef(plugin, args, timeout)
    eid = expose_id(ref)
    if any(expose_id(r) == eid for r in spec.expose):
        raise CliError(f"{name} already has this expose ({eid})")
    if _copies_ssh_key(spec, plugin):
        _warn(SSH_COPY_WARNING)
    index = ctx.manifest.add_expose(name, ref)
    ctx.manifest.save()
    vaultsync.sync_token(ctx, name)  # ssh-config and file-ref read the file: plain before apply
    ctx.audit.append("expose.add", token=name, details={"expose": eid})
    typer.echo(f"added expose {index + 1} to {name}: {eid}")
    results = expose.apply(ctx, name, index)
    _print_applied(ctx, name, results)
    _audit_results(ctx, "expose.apply", name, results)
    res = results[eid]
    if not res.ok:
        raise CliError(f"applying {eid} failed ({res.message or 'error'}); it stays in "
                       f"tokens.toml: fix it and run 'tok expose apply {name}', or "
                       f"'tok expose remove {name} {index + 1}'")


@_command("apply", group=expose_app)
def expose_apply(
    name: Annotated[str | None, typer.Argument(autocompletion=completion.token_names,
                                               help="Token (default: all).")] = None,
    force: Annotated[bool, typer.Option("--force", help="Overwrite copies changed outside "
                                        "tok (a backup is kept).")] = False,
) -> None:
    """Apply exposes again: write copies, regenerate live maps, check manual places."""
    ctx = _ctx()
    if name is not None:
        _spec(ctx, name)
    names = [name] if name is not None else list(ctx.manifest.tokens)
    hints: list[str] = []
    refused = False
    for n in names:
        if not ctx.manifest.tokens[n].expose:
            continue
        typer.echo(n)
        try:
            vaultsync.sync_token(ctx, n)  # an ssh-config/file-ref added by hand: plain first
            results = expose.apply(ctx, n, force=force)
        except expose.ExposeError as e:
            refused = True
            typer.echo(f"  error: {_one_line(str(e))}")
            pending = _journal_info(ctx, n)
            if pending is not None:
                hints.append(f"tok {pending['source'] or 'set'} {n} --resume (or --abort)")
            continue
        hints += _print_applied(ctx, n, results)
        _audit_results(ctx, "expose.apply", n, results)
    if hints:
        _print_hints(hints)
    if hints or refused:
        raise typer.Exit(1)


@_command("remove", group=expose_app)
def expose_remove(
    name: Annotated[str, typer.Argument(autocompletion=completion.token_names)],
    index: Annotated[int, typer.Argument(autocompletion=completion.expose_indexes,
                                         help="Expose number as shown by 'tok status' (from 1).")],
) -> None:
    """Undo an expose (nothing foreign is deleted) and drop it from tokens.toml."""
    ctx = _ctx()
    spec = _spec(ctx, name)
    if not 1 <= index <= len(spec.expose):
        raise CliError(f"{name} has no expose {index}; see 'tok status {name}'")
    if spec.expose[index - 1].plugin == login.PLUGIN:
        _user_only(ctx, authz.LOGIN_SETUP_CALL)
    ref, res = expose.remove(ctx, name, index - 1)
    vaultsync.sync_token(ctx, name)
    ctx.audit.append("expose.remove", token=name, details={"expose": expose_id(ref)})
    typer.echo(redact.redact(f"removed expose {index} from {name}: {expose_id(ref)}"
                             + (f" ({_one_line(res.message)})" if res.message else "")))


@_command("confirm", group=expose_app)
def expose_confirm(
    name: Annotated[str, typer.Argument(autocompletion=completion.token_names)],
    index: Annotated[int | None, typer.Argument(
        autocompletion=completion.expose_indexes,
        help="Expose number from 'tok status' (default: every manual-note).")] = None,
) -> None:
    """Record that manual places were updated to the active version."""
    ctx = _ctx()
    spec = _spec(ctx, name)
    if index is not None and not 1 <= index <= len(spec.expose):
        raise CliError(f"{name} has no expose {index}; see 'tok status {name}'")
    results = expose.confirm(ctx, name, None if index is None else index - 1)
    numbers = {expose_id(r): i for i, r in enumerate(spec.expose, 1)}
    failed = []
    for ref, res in results:
        typer.echo(_expose_line(numbers[expose_id(ref)], ref, _apply_state(res), res.message,
                                res.ok))
        if not res.ok:
            failed.append(expose_id(ref))
    st = ctx.state.load(name)
    current = st.current_version() or {}
    ctx.audit.append("expose.confirm", token=name, fingerprint=current.get("fingerprint"),
                     result="failed" if failed else "ok",
                     details={"exposes": [expose_id(r) for r, _ in results], "failed": failed})
    if failed:
        raise typer.Exit(1)


# ---- status ----------------------------------------------------------------------------------


def _print_hints(hints: list[str]) -> None:
    unique = list(dict.fromkeys(hints))
    typer.echo(redact.redact("what to do: " + unique[0]))
    for hint in unique[1:]:
        typer.echo(redact.redact("            " + hint))


def _journal_info(ctx: Ctx, name: str) -> dict | None:
    path = ctx.home.journal_file(name)
    if not path.exists():
        return None
    try:
        j = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        j = {}
    j = j if isinstance(j, dict) else {}
    step, source = j.get("step"), j.get("source")
    return {"step": step if isinstance(step, str) else None,
            "source": source if source in _ACTIONS else None}


def _token_status(ctx: Ctx, name: str, spec: TokenSpec, live: PluginResult | None = None) -> dict:
    """`live`: a check result to use instead of the stored one."""
    st = ctx.state.load(name)
    when, when_source = _expires(spec, st)
    rotation = _journal_info(ctx, name)
    state = _token_state(ctx, name)
    renew = f"tok {'rotate' if spec.rotate else 'set'} {name}"
    hints: list[str] = []
    if rotation is not None:
        # `tok set` resumes or aborts any pending rotation (set, rotate or restore); until
        # then the copies are expected to lag, so no `tok expose apply` hints.
        hints.append(f"tok set {name} --resume (or --abort)")
    elif state == "missing":
        hints.append(f"{name}.tkn is missing: put a version back from the archive "
                     f"('tok history {name}' lists them)")
    check_label = _check_label(spec, st)
    if live is not None:
        check_label = "?"  # tok doctor reports the verdict itself
        with contextlib.suppress(ValueError):
            when, when_source = date.fromisoformat(str(live.data.get("expires"))[:10]), "check"
    if check_label == "invalid" and not spec.retired:
        hints.append(renew)
    days = _days_left(when) if when else None
    if days is not None and days <= max(spec.warn_days or [0]) and not spec.retired:
        hints.append(f"{renew} (expires in {days}d)")
    exposes = []
    for i, (ref, res) in enumerate(expose.status(ctx, name), 1):
        kind = ctx.expose_kind(ref, name)
        s = res.data["state"]
        exposes.append({"index": i, "id": expose_id(ref), "plugin": ref.plugin, "kind": kind,
                        "state": s, "message": _one_line(res.message),
                        "note": SSH_COPY_WARNING if _copies_ssh_key(spec, ref.plugin) else None})
        if rotation is not None:
            continue
        if s == "drift":
            hints.append(f"tok expose apply {name} --force (a backup is kept)")
        elif s == "stale":
            hints.append(f"tok expose apply {name}")
        elif s == "missing":
            hints.append(f"tok expose apply {name}, or 'tok expose remove {name} {i}' "
                         "if the place is gone")
        elif s == "unknown" and kind == "manual":
            hints.append(f"tok expose confirm {name} {i}")
        elif s == "unknown":
            hints.append(f"check plugin '{ref.plugin}' (expose {i} of {name}), then "
                         f"'tok expose apply {name}'")
    return {"name": name, "state": state, "check": check_label,
            "last_check": _own_check(st).get("ts"),
            "expires": when.isoformat() if when else None, "expires_source": when_source,
            "days": days, "rotation": rotation, "expose": exposes,
            "hints": list(dict.fromkeys(hints))}


@_command("status")
def status(
    name: Annotated[str | None, typer.Argument(autocompletion=completion.token_names,
                                               help="Token (default: all).")] = None,
    as_json: _Json = False,
) -> None:
    """Tokens with check, expiry and pending rotation, and every expose with ✓ / ✗ / ?."""
    ctx = _ctx()
    if not _loaded.get("config_warned"):
        for warning in ctx.config_warnings:
            _warn(warning)
    if name is not None:
        _spec(ctx, name)
    names = [name] if name is not None else list(ctx.manifest.tokens)
    tokens = [_token_status(ctx, n, ctx.manifest.tokens[n]) for n in names]
    glob = ctx.state.load_global()
    verify = glob.get("audit_verify")
    verify = verify if isinstance(verify, dict) else None
    hints = [h for t in tokens for h in t["hints"]]
    shell = expose.shell_hint(ctx.home, (ctx.manifest.tokens[n] for n in names))
    if shell is not None:
        hints.append(shell)
    if verify is not None and verify.get("ok") is False:
        hints.append("tok audit verify (the audit log failed its last verification)")
    if as_json:
        _json({"tokens": tokens, "audit": verify, "hints": list(dict.fromkeys(hints))})
        return
    for t in tokens:
        when = date.fromisoformat(t["expires"]) if t["expires"] else None
        check_text = t["check"] + (f" ({t['last_check']})" if t["last_check"] else "")
        typer.echo(f"{t['name']}  {t['state']}  check: {check_text}  "
                   f"expires: {_expires_label(when)}")
        if t["rotation"] is not None:
            r = t["rotation"]
            typer.echo(f"  rotation pending: step {r['step'] or '?'} ({r['source'] or '?'})")
        if not t["expose"]:
            typer.echo("  no exposes")
        for e in t["expose"]:
            mark = _MARKS[e["state"]]
            typer.echo(redact.redact(f"  [{e['index']}] {mark} {e['plugin']:<12} "
                                     f"{e['state']:<8} {e['message']}".rstrip()))
            if e["note"]:
                typer.echo(f"      note: {e['note']}")
    if verify is not None and verify.get("ok") is False:
        _warn(f"the audit log failed verification at line {verify.get('first_bad')} "
              f"({verify.get('ts')})")
    if hints:
        _print_hints(hints)


# ---- doctor ----------------------------------------------------------------------------------


_DOCTOR_MARKS = {doctor.OK: "✓", doctor.PROBLEM: "✗", doctor.UNKNOWN: "?", doctor.INFO: "-"}


def _doctor_tokens(ctx: Ctx) -> Iterator[doctor.Item]:
    specs = {n: s for n, s in ctx.manifest.tokens.items() if not s.retired}
    results = doctor.live_checks(ctx, [n for n, s in specs.items() if s.check is not None])
    for name, spec in specs.items():
        renew = f"tok {'rotate' if spec.rotate else 'set'} {name}"
        res = results.get(name)
        if res is not None:
            yield doctor.check_item(name, res, renew)
        try:
            t = _token_status(ctx, name, spec, res or PluginResult(2, {}, ""))
        except Exception as e:  # noqa: BLE001 -- one broken token must not hide the others
            yield doctor.Item("token", name, doctor.PROBLEM, str(e) or type(e).__name__)
            continue
        exposes = [(e, doctor.OK if e["state"] == "ok" else
                    doctor.UNKNOWN if e["state"] == "unknown" else doctor.PROBLEM)
                   for e in t["expose"]]
        for e, state in exposes:
            yield doctor.Item("expose", f"{name} [{e['index']}] {e['plugin']}", state,
                              e["message"] or e["state"])
        # The hints are per token; the ones that are not about an expose make it a problem.
        soon = t["days"] is not None and t["days"] <= max(spec.warn_days or [0])
        what = [text for text, there in (
            (t["state"], t["state"] != "ok"),
            (f"expires {t['expires']}", soon)) if there]
        yield doctor.Item("token", name, doctor.PROBLEM if what else doctor.OK,
                          "; ".join(what) or "value stored",
                          "\n".join(t["hints"]) or None)


def _doctor_items(ctx: Ctx) -> Iterator[doctor.Item]:
    yield from doctor.guarded("setup", "steps", lambda: doctor.setup_items(ctx))
    for old, new in renaming.pending(ctx.home):
        yield doctor.Item("token", old, doctor.PROBLEM, f"unfinished rename to {new}",
                          f"tok rename {old} {new}")
    for name, state in trash.pending(ctx.home):
        command = "delete" if state == trash.DELETING else "resurrect"
        yield doctor.Item("token", name, doctor.PROBLEM, f"unfinished {command}",
                          f"tok {command} {name}")
    yield from doctor.guarded("token", "all", lambda: _doctor_tokens(ctx))
    yield from doctor.guarded("audit", "log", lambda: [doctor.audit_item(ctx)])
    yield from doctor.guarded("backup", "daily", lambda: [
        doctor.backup_item(ctx, datetime.now().astimezone())])
    yield from doctor.guarded("leaks", "tok files", lambda: doctor.leak_items(ctx))


@contextlib.contextmanager
def _reading_everything(ctx: Ctx) -> Iterator[Callable[[str], str]]:
    """For a command that reads every value and prints none: yields the mask for whatever it
    is going to print, creates nothing, and forgets the values afterwards (redact.scoped)."""
    def mask(text: str) -> str:
        return redact.redact(text, ctx.manifest.tokens)

    with redact.scoped(), read_only():
        try:
            yield mask
        except Exception as e:  # noqa: BLE001 -- _fail would print it with the values forgotten
            raise CliError(mask(str(e)) or type(e).__name__) from None


def _audit_reading(ctx: Ctx, action: str, **record: Any) -> None:
    if _loaded.get("no_audit") or not ctx.home.root.is_dir():
        return
    try:
        ctx.audit.append(action, **record)
    except OSError as e:
        _warn(f"no audit record: {e.strerror or type(e).__name__}")


@_command("doctor")
def doctor_cmd(
    show_all: Annotated[bool, typer.Option(
        "--all", help="List every token and expose, not only those with a problem.")] = False,
    as_json: _Json = False,
) -> None:
    """Check everything for real: setup, every token with its provider, every expose, the audit
    log, the backup and leaked values. Changes and stores nothing (one audit record). Exit 0
    all fine, 1 problems, 2 something could not be verified."""
    ctx = Ctx.load(ensure=False)
    _loaded["ctx"] = ctx
    with _reading_everything(ctx) as mask:
        items = [dataclasses.replace(i, name=mask(i.name), message=mask(i.message),
                                     fix=i.fix and mask(i.fix))
                 for i in list(_doctor_items(ctx))]  # list: mask once every value is known
    states = {i.state for i in items}
    _audit_reading(
        ctx, "doctor", result="failed" if doctor.PROBLEM in states else "ok",
        details={"checked": [i.name for i in items if i.area == "check"],
                 "problems": [f"{i.area}: {i.name}" for i in items
                              if i.state == doctor.PROBLEM]})
    hints = [h for i in items if i.fix for h in i.fix.split("\n")]
    if as_json:
        _json({"items": [{**dataclasses.asdict(i), "message": _one_line(i.message)}
                         for i in items]})
    else:
        shown = [] if show_all else [i for i in items if i.state == doctor.OK
                                     and i.area in ("check", "expose", "token")]
        fine = Counter(i.area for i in shown)
        rows = [i for i in items if i not in shown]
        rows += [doctor.Item(area, f"{n} fine", doctor.OK) for area, n in fine.items()]
        width = max(len(i.name) for i in rows)
        for i in rows:
            typer.echo(redact.redact(f"{_DOCTOR_MARKS[i.state]} {i.area:<7} {i.name:<{width}}  "
                                     f"{_one_line(i.message)}".rstrip()))
        if hints:
            _print_hints(hints)
    raise typer.Exit(1 if doctor.PROBLEM in states else 2 if doctor.UNKNOWN in states else 0)


# ---- scan ------------------------------------------------------------------------------------


@_command("scan")
def scan_cmd(
    paths: Annotated[list[Path] | None, typer.Argument(
        help="Files or directories, e.g. ~/work for the remote URLs and .env files in it "
             "(default: the shell, git and tool configs in your home directory).")] = None,
    as_json: _Json = False,
) -> None:
    """Find tokens written straight into config files. Prints where and of what kind, never
    the value; changes nothing. Exit 0 nothing found, 1 something found, 2 nothing found but
    not everything could be read."""
    ctx = Ctx.load(ensure=False)
    _loaded["ctx"] = ctx
    if _loaded.get("no_audit"):
        _warn("tok data in the old layout: its values are not looked for (run 'tok setup')")
    paths = [p.expanduser() for p in paths or []]
    for i, p in enumerate(paths, 1):
        if not (p.is_file() or p.is_dir()):  # not echoed: it may be a pasted value
            raise CliUsageError(f"PATH {i} is not a file or a directory")
    with _reading_everything(ctx) as mask:
        report = scan.run(ctx, paths)
        where = {f.path: mask(str(f.path)) for f in report.findings}
        unreadable = [mask(path) for path in report.unreadable]
    _audit_reading(ctx, "scan", details={"files": report.files,
                                         "findings": len(report.findings)})
    if unreadable:
        _warn("could not read " + ", ".join(unreadable))
    if report.locked:
        _warn("not every value was looked for, unreadable: " + ", ".join(report.locked))
    if as_json:
        _json({"files": report.files, "unreadable": unreadable, "locked": report.locked,
               "findings": [{"path": where[f.path], "line": f.line, "kind": f.kind,
                             "token": f.token} for f in report.findings]})
    elif not report.findings:
        typer.echo(f"nothing found in {report.files} files")
    else:
        _table(["WHERE", "WHAT"], [[f"{display(Path(where[f.path]))}:{f.line}", f.kind]
                                   for f in report.findings])
        hints = []
        if any(f.token for f in report.findings):
            hints.append("tok already has the values named above: replace each with a way to get "
                         "it (tok explain apps, tok explain expose)")
        if any(not f.token for f in report.findings):
            hints.append("the others: store each with 'tok add NAME', then replace it the same way")
        hints.append("then rotate them: they were readable by every program you ran")
        _print_hints(hints)
    raise typer.Exit(1 if report.findings else 2 if unreadable or report.locked else 0)


# ---- audit -----------------------------------------------------------------------------------


@_command("audit")
def audit(
    name: Annotated[str | None, typer.Argument(autocompletion=completion.token_names, 
        help="Only records of this token; 'verify' checks the hash chain instead.")] = None,
    as_json: _Json = False,
) -> None:
    """Show the audit log, or `tok audit verify` to check its hash chain."""
    ctx = _ctx()
    if name == "verify":
        _audit_verify(ctx, as_json)
        return
    if name is not None:
        _valid_name(name)
    records = ctx.audit.read(name)
    if as_json:
        _json(records)
        return
    _table(["TS", "ACTOR", "ACTION", "TOKEN", "FINGERPRINT", "RESULT", "DETAILS"],
           [[r["ts"][:19] + "Z", str(r["actor"]), str(r["action"]), r["token"] or "-",
             r["fingerprint"] or "-", str(r["result"]),
             redact.redact(json.dumps(r["details"], sort_keys=True, ensure_ascii=False))
             if r["details"] else "-"] for r in records])


def _audit_verify(ctx: Ctx, as_json: bool) -> None:
    res = ctx.audit.verify()
    result = {"ts": _now(), "ok": res.ok, "count": res.count, "first_bad": res.first_bad,
              "reason": res.reason}
    glob = ctx.state.load_global()
    glob["audit_verify"] = result
    ctx.state.save_global(glob)
    if as_json:
        _json(result)
    elif res.ok:
        typer.echo(f"audit log ok: {res.count} records")
    else:
        typer.echo(f"audit log broken at line {res.first_bad}: {res.reason} "
                   f"({res.count} valid records before it)")
    if not res.ok:
        raise typer.Exit(1)


# ---- jobs ------------------------------------------------------------------------------------


@_command("install", group=jobs_app)
def jobs_install() -> None:
    """Install the daily launchd job (09:00 or [jobs] in settings.toml, and at login)."""
    path = jobs.install(_ctx().home, _ctx().settings)
    _ctx().audit.append("jobs.install", details={"path": str(path)})
    typer.echo(f"installed {path}")


@_command("uninstall", group=jobs_app)
def jobs_uninstall() -> None:
    """Remove the daily launchd job."""
    jobs.uninstall(_ctx().home)
    _ctx().audit.append("jobs.uninstall")
    typer.echo("uninstalled")


@_command("run-due", group=jobs_app)
def jobs_run_due() -> None:
    """Run due checks and send expiry/problem notices (what the daily job runs)."""
    ctx = _ctx()
    lock = ctx.home.jobs_lock
    lock.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        with get_system().file_lock(lock, blocking=False):
            notices = jobs.run_due(ctx, datetime.now().astimezone())
    except LockBusy:
        typer.echo("another run-due is in progress; skipping")
        return
    typer.echo(f"{len(notices)} notice(s)")
    for n in notices:
        typer.echo(f"  {n.level}: {_one_line(n.title)}")


@integrations_app.command("claude")
def integrations_claude() -> None:
    """Print the Claude Code hook snippet for ~/.claude/settings.json (writes nothing)."""
    typer.echo(json.dumps(claude_snippet(), indent=2))


# ---- setup -----------------------------------------------------------------------------------


def _step_ids(value: str | None) -> str | None:
    """Validate --only/--skip while parsing, so a typo is a usage error that writes nothing."""
    try:
        setup_steps.parse_ids(value)
    except ValueError as e:
        raise typer.BadParameter(str(e)) from None
    return value


def _step_line(mark: str, step: setup_steps.Step, text: str = "") -> str:
    width = max(map(len, setup_steps.STEP_IDS)) + 2
    return redact.redact(f"{mark} {step.id:<{width}}{step.title}" + (f": {text}" if text else ""))


def _step_done(ctx: Ctx, step: setup_steps.Step) -> bool:
    try:
        return step.done(ctx)
    except Exception:  # noqa: BLE001 -- unreadable state counts as not done; run reports why
        return False


def _step_plan(ctx: Ctx, step: setup_steps.Step) -> str:
    try:
        return step.plan(ctx)
    except Exception as e:  # noqa: BLE001
        return f"(cannot tell: {_message(e)})"


def _step_note(ctx: Ctx, step: setup_steps.Step) -> str:
    try:
        return (step.note(ctx) if step.note else None) or ""
    except Exception:  # noqa: BLE001 -- a note is advice; never fail the step over it
        return ""


def _setup_check(ctx: Ctx, steps: list[setup_steps.Step]) -> None:
    missing = False
    for step in steps:
        if not step.ask:
            continue
        if _step_done(ctx, step):
            typer.echo(_step_line("✓", step, _step_note(ctx, step)))
        else:
            missing = True
            typer.echo(_step_line("✗", step, _step_plan(ctx, step)))
    if missing:
        typer.echo("run 'tok setup' to fix what is missing")
        raise typer.Exit(1)


@_command("setup")
def setup(
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Answer yes to every question.")] = False,
    dry_run: Annotated[bool, typer.Option(
        "--dry-run", help="Show what would change, change nothing.")] = False,
    only: Annotated[str | None, typer.Option(
        "--only", metavar="STEP,...", callback=_step_ids,
        help=f"Run only these steps ({', '.join(setup_steps.STEP_IDS)}).")] = None,
    skip: Annotated[str | None, typer.Option(
        "--skip", metavar="STEP,...", callback=_step_ids, help="Leave out these steps.")] = None,
    check: Annotated[bool, typer.Option("--check", help="Only report ✓ / ✗ per step; exit 1 "
                                        "when something is missing.")] = False,
) -> None:
    """Set tok up: migration, home directory, existing .tkn files, zsh, daily job, Claude hook.

    Asks before every step that is not done yet; the zshrc and the Claude Code settings are
    written only after a yes (or --yes), and backed up first. Safe to run again.
    """
    ctx = Ctx.load(ensure=False)
    _loaded["ctx"] = ctx
    for warning in [*ctx.warnings, *ctx.config_warnings]:
        _warn(warning)
    _loaded["config_warned"] = True  # the status step must not repeat them
    steps = setup_steps.select(setup_steps.parse_ids(only), setup_steps.parse_ids(skip))
    if check:
        _setup_check(ctx, steps)
        return
    interactive = _interactive()

    def ask_text(prompt: str) -> str:
        if yes or not interactive:
            return ""
        return typer.prompt(f"  {prompt}", default="", show_default=False)

    failed = False
    # While a migration is pending, steps that write into the (new, still empty) home or
    # point at it must wait: they would split the data and repoint shell, job and audit.
    migrate_pending = not dry_run and not _step_done(ctx, setup_steps.MIGRATE)
    blocked: list[str] = []
    for step in steps:
        if migrate_pending and step.needs_migrate:
            if not blocked:
                typer.echo("migrate first: run 'tok setup' and accept the migrate step")
            blocked.append(step.id)
            failed = True
            continue
        if step.ask and _step_done(ctx, step):
            typer.echo(_step_line("✓", step, _step_note(ctx, step)))
            if step is setup_steps.MIGRATE:
                migrate_pending = False
            continue
        if dry_run:
            typer.echo(_step_line("•", step, "would " + _step_plan(ctx, step)))
            continue
        if step.ask and not yes:
            if not interactive:
                typer.echo(_step_line("-", step, f"skipped (no terminal; would "
                                                 f"{_step_plan(ctx, step)}; run 'tok setup "
                                                 "--yes' to accept)"))
                continue
            typer.echo(redact.redact(f"  {_step_plan(ctx, step)}"))
            if not typer.confirm(f"{step.title}?", default=step.default):
                typer.echo(_step_line("-", step, "skipped"))
                continue
        try:
            result = step.run(ctx, ask_text)
        except Exception as e:  # noqa: BLE001 -- report the step and go on with the next one
            if os.environ.get("TOK_DEBUG"):
                raise
            failed = True
            typer.echo(_step_line("✗", step, _message(e)))
            if not step.audit_failure:
                continue
            try:
                ctx.audit.append("setup", result="error", details={
                    "step": step.id, "error": f"{type(e).__name__}: {_message(e)}"})
            except Exception:  # noqa: BLE001 -- the step error is what matters
                pass
            continue
        if step.ask:
            typer.echo(_step_line("✓", step, result))
        if step is setup_steps.MIGRATE:
            migrate_pending = False
        if step.reload:  # e.g. migrate: the manifest and settings now live elsewhere
            ctx = Ctx.load(ensure=False)
            _loaded["ctx"] = ctx
    if failed:
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
