"""`tok setup`: the first-run wizard.

Each step knows whether it is already done, what it would change, and how to do it. The CLI
asks before every step that is not done: the zshrc and the Claude Code settings
are foreign configuration, written only after an explicit yes (or --yes) and always after a
backup. Outside `setup`, tok never writes them.
"""

from __future__ import annotations

import copy
import json
import os
import re
import stat
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import typer

from tokward import completion, expose, jobs, migrate, tokens
from tokward.atomic import atomic_write
from tokward.context import Ctx
from tokward.integrations import GUARD_NAME, claude_command, claude_snippet
from tokward.manifest import TokenSpec

# Asks for one line of text (an adopted token's description); returns "" without a terminal.
Ask = Callable[[str], str]

_NAME_RE = re.compile(r"^[a-z0-9_-]+$")


class SetupError(Exception):
    """A step failed; the message is safe to print."""


@dataclass(frozen=True)
class Step:
    id: str
    title: str
    done: Callable[[Ctx], bool]
    run: Callable[[Ctx, Ask], str]
    plan: Callable[[Ctx], str]  # what `run` would change (dry run, skipped questions)
    ask: bool = True  # False: read-only, runs without a question and is not part of --check
    default: bool = True  # answer on a bare Enter; False for foreign config
    reload: bool = False  # True: the context is loaded again after the step ran
    # False: a failure is not audited (migrate: the new home must stay a verbatim copy until
    # the step completes, or a re-run would see a different audit.log there)
    audit_failure: bool = True
    # True: writes into the home or points at it, so it waits while a migration is pending
    needs_migrate: bool = False
    # Advice shown next to ✓ when the step is done (migrate: tokens tok does not manage)
    note: Callable[[Ctx], str | None] | None = None


# ---- backups and foreign files ---------------------------------------------------------------


def backup(path: Path) -> Path:
    """Copy `path` to `<path>.bak-YYYYMMDD-HHMMSS` (0o600), never overwriting a backup."""
    data = path.read_bytes()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    for i in range(1000):
        dst = path.with_name(f"{path.name}.bak-{stamp}" + (f"-{i}" if i else ""))
        try:
            fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            continue
        with os.fdopen(fd, "wb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(data)
        return dst
    raise SetupError(f"cannot create a backup of {path}")


def _write_keeping_mode(path: Path, data: bytes, new_mode: int) -> None:
    mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else new_mode
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, data, mode)


def _real(path: Path) -> Path:
    """Write through a symlink (dotfile managers) instead of replacing it with a file."""
    return path.resolve() if path.is_symlink() else path


# ---- migrate ---------------------------------------------------------------------------------


def _migrate_plan(ctx: Ctx) -> str:
    return "; ".join(migrate.pending(ctx.home))


def _migrate_run(ctx: Ctx, ask: Ask) -> str:  # noqa: ARG001
    old = migrate.find_old_layout(ctx.home)
    report = migrate.run(ctx.home, old) if old is not None else migrate.finish(ctx.home)
    ctx.audit.append("setup.migrate", details={
        "old": str(report.old), "retired": str(report.retired) if report.retired else None,
        "files": report.copied + report.already_there})
    return report.summary()


# ---- home ------------------------------------------------------------------------------------


def _home_plan(ctx: Ctx) -> str:
    problems = ctx.home.problems()
    if not ctx.home.root.exists():
        return f"create {ctx.home.root}"
    count = f"{len(problems)} item{'s' if len(problems) != 1 else ''}"
    return f"repair {ctx.home.root} ({count}: {problems[0]})"


def _home_run(ctx: Ctx, ask: Ask) -> str:  # noqa: ARG001
    fixes = ctx.home.ensure()
    return f"{ctx.home.root} ready" + "".join(f"; {fix}" for fix in fixes)


# ---- adopt -----------------------------------------------------------------------------------


def unregistered(ctx: Ctx) -> list[str]:
    """`*.tkn` files in TOK_HOME with a valid name and no manifest entry. A name with an
    unfinished rename, delete or resurrect is not offered: rerunning that command puts its
    own manifest entry back (adopting it would replace that entry with a bare one)."""
    from tokward.rename import blocked_by  # rename imports modules that import this one

    return [n for n in ctx.storage.names()
            if _NAME_RE.fullmatch(n) and n not in ctx.manifest.tokens
            and blocked_by(ctx.home, n) is None]


def _adopt_run(ctx: Ctx, ask: Ask) -> str:
    done, failed = [], []
    for name in unregistered(ctx):
        description = ask(f"Description for {name}")
        try:
            value, _trimmed = tokens.read_for_adopt(ctx, name)
            fp = tokens.register(ctx, TokenSpec(name=name, description=description), value,
                                 "adopt")
        except Exception as e:  # noqa: BLE001 -- adopt the others, report this one
            failed.append(f"{name} ({e})")
            continue
        done.append(f"{name} ({fp})")
    if failed:
        raise SetupError("could not register " + ", ".join(failed)
                         + (f"; registered {', '.join(done)}" if done else ""))
    return "registered " + ", ".join(done)


# ---- vault -----------------------------------------------------------------------------------


def _vault_missing(ctx: Ctx) -> str | None:
    """What keeps the vault step from being done, as the fix to run; None when done."""
    from tokward import vaultcrypt, vaultsync

    if not vaultcrypt.initialised(ctx.home):
        if vaultcrypt.any_sealed(ctx.home) or vaultcrypt.keystore().get(
                vaultcrypt.account(ctx.home)):
            return "vault/.recipient is missing: run 'tok vault recover' with your recovery key"
        return "turn encryption on: create the vault key (Keychain) and seal stored values"
    if not vaultcrypt.keystore().get(vaultcrypt.account(ctx.home)):
        return "the vault key is missing from the Keychain: run 'tok vault recover'"
    pending = sum(len(f) for f in vaultsync.sync_all(ctx, dry_run=True).values())
    if pending:
        return f"{pending} file{'s' * (pending != 1)} not in their storage: run 'tok vault sync'"
    return None


def _vault_note(ctx: Ctx) -> str | None:
    """A reminder next to ✓ while the recovery key is not confirmed (not a failure: a
    non-interactive setup cannot show it)."""
    from tokward import vaultcrypt

    if vaultcrypt.initialised(ctx.home) and not ctx.home.recovery_confirmed.is_file():
        return "recovery key not confirmed: run 'tok vault recovery'"
    return None


def _vault_run(ctx: Ctx, ask: Ask) -> str:  # noqa: ARG001
    from tokward import cli, tokenops, vaultcrypt, vaultsync  # cli imports this module

    notes = []
    if not vaultcrypt.initialised(ctx.home):
        try:
            identity = vaultcrypt.init(ctx.home)
        except FileExistsError as e:
            raise SetupError(str(e)) from None
        ctx.audit.append("vault-init")
        if cli._interactive() and cli._tty_out():
            cli.show_recovery(ctx.home, identity)
        else:
            notes.append("no terminal for the recovery key: run 'tok vault recovery'")
    if not vaultcrypt.keystore().get(vaultcrypt.account(ctx.home)):
        raise SetupError("the vault key is missing from the Keychain: run 'tok vault recover'")
    done = vaultsync.sync_all(ctx)
    tokenops.regenerate_maps(ctx.home, ctx.manifest)  # git-hosts and env.zsh ask tok-reveal
    total = sum(len(f) for f in done.values())
    return "; ".join([f"vault ready, sealed {total} file{'s' * (total != 1)}", *notes])


# ---- shell -----------------------------------------------------------------------------------


def _source_line(ctx: Ctx) -> str:
    return f"source {expose.shell_quote(str(ctx.home.env_zsh))}"


def _shell_done(ctx: Ctx) -> bool:
    return ctx.home.env_zsh.is_file() and expose.zshrc_mentions(ctx.home.env_zsh)


def _shell_plan(ctx: Ctx) -> str:
    parts = []
    if not ctx.home.env_zsh.is_file():
        parts.append(f"generate {ctx.home.env_zsh}")
    if not expose.zshrc_mentions(ctx.home.env_zsh):
        parts.append(f"append {_source_line(ctx)} to {expose.zshrc_path()} (backup first)")
    return "; ".join(parts)


def _shell_run(ctx: Ctx, ask: Ask) -> str:  # noqa: ARG001
    out = []
    if not ctx.home.env_zsh.is_file():
        expose.write_env_zsh(ctx.home, ctx.manifest)
        out.append(f"generated {ctx.home.env_zsh}")
    if not expose.zshrc_mentions(ctx.home.env_zsh):
        zshrc = _real(expose.zshrc_path())
        old = zshrc.read_bytes() if zshrc.exists() else b""
        if zshrc.exists():
            out.append(f"backup {backup(zshrc)}")
        prefix = "\n" if old else ""
        addition = f"{prefix}# tokward\n{_source_line(ctx)}\n".encode()
        _write_keeping_mode(zshrc, old + addition, 0o644)
        ctx.audit.append("setup.shell", details={"path": str(zshrc)})
        out.append(f"added the source line to {zshrc}; open a new terminal to load it")
    return "; ".join(out)


# ---- completion ------------------------------------------------------------------------------


def _completion_current(ctx: Ctx) -> bool:
    path = ctx.home.completion_zsh
    return path.is_file() and path.read_text(encoding="utf-8") == completion.ZSH


def _completion_done(ctx: Ctx) -> bool:
    return _completion_current(ctx) and expose.zshrc_mentions(ctx.home.completion_zsh)


def _completion_line(ctx: Ctx) -> str:
    return f"source {expose.shell_quote(str(ctx.home.completion_zsh))}"


def _completion_plan(ctx: Ctx) -> str:
    parts = []
    if not _completion_current(ctx):
        parts.append(f"write {ctx.home.completion_zsh}")
    if not expose.zshrc_mentions(ctx.home.completion_zsh):
        parts.append(f"append {_completion_line(ctx)} to {expose.zshrc_path()} (backup first)")
    return "; ".join(parts)


def _completion_run(ctx: Ctx, ask: Ask) -> str:  # noqa: ARG001
    out = []
    if not _completion_current(ctx):
        ctx.home.completion_zsh.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        atomic_write(ctx.home.completion_zsh, completion.ZSH.encode(), 0o644)
        out.append(f"wrote {ctx.home.completion_zsh}")
    if not expose.zshrc_mentions(ctx.home.completion_zsh):
        zshrc = _real(expose.zshrc_path())
        old = zshrc.read_bytes() if zshrc.exists() else b""
        if zshrc.exists():
            out.append(f"backup {backup(zshrc)}")
        prefix = "\n" if old and not old.endswith(b"\n") else ""
        # after compinit, which the end of a zshrc always is: the script calls compdef
        addition = f"{prefix}# tokward: tab completion\n{_completion_line(ctx)}\n".encode()
        _write_keeping_mode(zshrc, old + addition, 0o644)
        ctx.audit.append("setup.completion", details={"path": str(zshrc)})
        out.append(f"added the source line to {zshrc}; open a new terminal to load it")
    return "; ".join(out)


# ---- ssh -------------------------------------------------------------------------------------


def _ssh_exposes(ctx: Ctx) -> list[str]:
    """Host patterns of every ssh-config expose (empty: nothing for ssh to include)."""
    return [h for spec in ctx.manifest.tokens.values() for ref in spec.expose
            if ref.plugin == expose.SSH_CONFIG
            for h in str(ref.args.get("host", "")).split(" ") if h]


def _ssh_done(ctx: Ctx) -> bool:
    return not _ssh_exposes(ctx) or expose.ssh_config_included(ctx.home)


def _ssh_own_hosts(ctx: Ctx, text: str) -> list[str]:
    """Hosts tok serves that the user's config also has a Host line for: ssh takes the first
    value it finds, and tok's Include goes first."""
    own = set()
    for line in text.splitlines():
        m = re.match(r"\s*host(?:\s*=\s*|\s+)(.*)", line, re.IGNORECASE)
        if m:
            own.update(m.group(1).split())
    return sorted(own.intersection(_ssh_exposes(ctx)))


def _ssh_text(path: Path) -> str:
    try:
        return path.read_bytes().decode("utf-8", "surrogateescape")
    except OSError:
        return ""


def _ssh_plan(ctx: Ctx) -> str:
    path = expose.ssh_user_config_path()
    text = _ssh_text(path)
    has_block = any(expose.SSH_BLOCK.match(ln) for ln in text.splitlines())
    where = "before its first Host/Match line" if has_block else "at the top"
    line = expose.ssh_include_line(ctx.home)
    if path.exists():
        plan = f"add {line} {where} of {path} (backup first)"
    else:
        plan = f"create {path} (0600; {path.parent} 0700 if missing) with {line}"
    if expose.ssh_include_scoped(ctx.home):
        plan += "; the existing Include sits below a Host/Match line and only applies there"
    own = _ssh_own_hosts(ctx, text)
    if own:
        plan += f"; {_ssh_own_warning(path, own)}"
    return plan


def _ssh_own_warning(path: Path, own: list[str]) -> str:
    return f"{path} has its own Host block for {', '.join(own)}; tok's block comes first and wins"


def _ssh_insert(text: str, include: str) -> str:
    """`include` (with a # tokward comment) before the first Host/Match line, else at the top."""
    lines = text.splitlines(keepends=True)
    at = next((i for i, ln in enumerate(lines) if expose.SSH_BLOCK.match(ln)), 0)
    before, rest = "".join(lines[:at]), "".join(lines[at:])
    if before and not before.endswith("\n"):
        before += "\n"
    if before and not before.endswith("\n\n"):
        before += "\n"
    return f"{before}# tokward\n{include}\n" + ("\n" + rest if rest else "")


def _ssh_run(ctx: Ctx, ask: Ask) -> str:  # noqa: ARG001
    path = _real(expose.ssh_user_config_path())
    old = _ssh_text(path)
    out = []
    if path.exists():
        out.append(f"backup {backup(path)}")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    text = _ssh_insert(old, expose.ssh_include_line(ctx.home))
    _write_keeping_mode(path, text.encode("utf-8", "surrogateescape"), 0o600)
    ctx.audit.append("setup.ssh", details={"path": str(path)})
    out.append(f"added the Include to {path}")
    own = _ssh_own_hosts(ctx, old)
    if own:
        out.append(_ssh_own_warning(path, own))
    return "; ".join(out)


# ---- claude ----------------------------------------------------------------------------------


def claude_settings_path() -> Path:
    env = os.environ.get("TOK_CLAUDE_SETTINGS")
    return Path(env) if env else Path.home() / ".claude" / "settings.json"


def merge_claude_hook(data: object) -> dict:
    """`data` with our PreToolUse hook: added when no hook command mentions tok_guard.py,
    otherwise an outdated guard command is replaced in place. Everything else is kept."""
    if not isinstance(data, dict):
        raise SetupError("the settings file does not hold a JSON object")
    merged = copy.deepcopy(data)
    hooks = merged.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise SetupError("'hooks' in the settings file is not an object")
    pre = hooks.setdefault("PreToolUse", [])
    if not isinstance(pre, list):
        raise SetupError("'hooks.PreToolUse' in the settings file is not a list")
    ours = claude_command()
    found = False
    for entry in pre:
        for hook in (entry.get("hooks") if isinstance(entry, dict) else None) or []:
            if isinstance(hook, dict) and GUARD_NAME in str(hook.get("command", "")):
                found = True
                hook["command"] = ours
    if not found:
        pre.extend(claude_snippet()["hooks"]["PreToolUse"])
    return merged


def _read_settings(path: Path) -> object:
    if not path.exists():
        return {}
    try:
        text = path.read_text(encoding="utf-8")
        # An empty file holds no settings yet; treat it like a missing one (it is backed up).
        return json.loads(text) if text.strip() else {}
    except (ValueError, UnicodeDecodeError) as e:
        raise SetupError(f"{path} is not valid JSON ({e}); left untouched") from None


def _claude_done(ctx: Ctx) -> bool:  # noqa: ARG001
    try:
        data = _read_settings(claude_settings_path())
        return claude_settings_path().exists() and merge_claude_hook(data) == data
    except (SetupError, OSError):
        return False


def _claude_plan(ctx: Ctx) -> str:  # noqa: ARG001
    return f"add the tok guard hook to {claude_settings_path()} (backup first)"


def _claude_run(ctx: Ctx, ask: Ask) -> str:  # noqa: ARG001
    path = _real(claude_settings_path())
    data = _read_settings(path)
    merged = merge_claude_hook(data)
    if path.exists() and merged == data:
        return "already configured"
    note = f"backup {backup(path)}; " if path.exists() else ""
    text = json.dumps(merged, indent=2, ensure_ascii=False) + "\n"
    _write_keeping_mode(path, text.encode(), 0o600)
    ctx.audit.append("setup.claude", details={"path": str(path)})
    return f"{note}guard hook in {path}; restart Claude Code to load it"


# ---- jobs and status -------------------------------------------------------------------------


def _job_time(ctx: Ctx) -> str:
    return f"{ctx.settings.jobs_hour:02d}:{ctx.settings.jobs_minute:02d}"


def _jobs_run(ctx: Ctx, ask: Ask) -> str:  # noqa: ARG001
    path = jobs.install(ctx.home, ctx.settings)
    ctx.audit.append("jobs.install", details={"path": str(path)})
    return f"installed {path}"


def _status_run(ctx: Ctx, ask: Ask) -> str:  # noqa: ARG001
    from tokward.cli import status  # cli imports this module; the command prints itself

    typer.echo("tok status:")
    status(None, False)
    return ""


STEPS: list[Step] = [
    Step("migrate", "Move tok data to the new layout", lambda c: not migrate.pending(c.home),
         _migrate_run, _migrate_plan, default=False, reload=True, audit_failure=False,
         note=lambda c: migrate.unmanaged_note(c.home)),
    Step("home", "Prepare the tok home directory", lambda c: not c.home.problems(),
         _home_run, _home_plan, needs_migrate=True),
    Step("adopt", "Register existing .tkn files", lambda c: not unregistered(c),
         _adopt_run, lambda c: "register " + ", ".join(unregistered(c)), needs_migrate=True),
    Step("vault", "Encrypt stored values (key in the Keychain)",
         lambda c: _vault_missing(c) is None, _vault_run,
         lambda c: _vault_missing(c) or "nothing", needs_migrate=True, note=_vault_note),
    Step("shell", "Load env.zsh in your zsh shell", _shell_done, _shell_run, _shell_plan,
         default=False, needs_migrate=True),
    Step("completion", "Tab completion in your zsh shell", _completion_done, _completion_run,
         _completion_plan, default=False, needs_migrate=True),
    Step("ssh", "Include tok's ssh config in ~/.ssh/config", _ssh_done, _ssh_run, _ssh_plan,
         default=False, needs_migrate=True),
    Step("jobs", "Install the daily check job", lambda c: jobs.installed(c.home, c.settings),
         _jobs_run, lambda c: f"install the daily check-and-notify job ({_job_time(c)} and at "
                              "login)", needs_migrate=True),
    Step("claude", "Add the Claude Code guard hook", _claude_done, _claude_run, _claude_plan,
         default=False, needs_migrate=True),
    Step("status", "Status", lambda c: False, _status_run, lambda c: "show 'tok status'",
         ask=False),
]
STEP_IDS = [s.id for s in STEPS]
MIGRATE = STEPS[0]


def parse_ids(text: str | None) -> list[str] | None:
    """Comma-separated step ids; ValueError names an unknown one."""
    if text is None:
        return None
    ids = [part.strip() for part in text.split(",") if part.strip()]
    unknown = [i for i in ids if i not in STEP_IDS]
    if unknown:
        raise ValueError(f"unknown step {', '.join(map(repr, unknown))}; "
                         f"steps: {', '.join(STEP_IDS)}")
    return ids


def select(only: list[str] | None, skip: list[str] | None) -> list[Step]:
    return [s for s in STEPS
            if (only is None or s.id in only) and (skip is None or s.id not in skip)]
