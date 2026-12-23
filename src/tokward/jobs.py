"""Daily job: check tokens at most once a day and notify about problems and expiry."""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal

from tokward import backup, checks
from tokward.context import Ctx
from tokward.paths import TokHome
from tokward.settings import Settings
from tokward.system import get_system

LABEL = "com.tokward.run-due"


@dataclass
class Notice:
    token: str
    level: Literal["warning", "error"]
    title: str
    message: str


def _parse_ts(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(UTC)


def _own_check(st, fp: str) -> dict | None:
    """`last_check` only if it was made for the current version (else it is stale)."""
    lc = st.last_check
    return lc if lc and lc.get("fingerprint") == (fp or None) else None


def _checked_today(last_check: dict | None, now: datetime) -> bool:
    if not last_check or not last_check.get("ts"):
        return False
    return _parse_ts(last_check["ts"]).astimezone(now.tzinfo).date() == now.date()


def _expiry(ctx: Ctx, name: str, version: dict | None) -> date | None:
    raw = version.get("expires") if version else None
    if raw:
        try:
            return date.fromisoformat(str(raw)[:10])
        except ValueError:
            pass
    return ctx.manifest.tokens[name].expires


def _collect(ctx: Ctx, name: str, now: datetime) -> list[tuple[Notice, str, list[int | str]]]:
    """Notices due for one token, each with the fingerprint and the markers to record."""
    spec = ctx.manifest.tokens[name]
    if spec.check is not None:
        st0 = ctx.state.load(name)
        v0 = st0.current_version()
        if not _checked_today(_own_check(st0, v0.get("fingerprint", "") if v0 else ""), now):
            checks.run_check(ctx, name)
    st = ctx.state.load(name)
    version = st.current_version()
    fp = version.get("fingerprint", "") if version else ""
    warned = st.warned.get(fp, [])
    out: list[tuple[Notice, str, list[int | str]]] = []

    own = _own_check(st, fp)
    if own and own.get("exit") == 1 and "invalid" not in warned:
        out.append((Notice(name, "error", f"{name}: token rejected",
                          f"The check for '{name}' reports that the token is invalid."),
                    fp, ["invalid"]))

    if st.unverifiable_since and "unverifiable" not in warned:
        since = _parse_ts(st.unverifiable_since)
        days = (now.date() - since.astimezone(now.tzinfo).date()).days
        if days >= ctx.settings.unverifiable_after_days:
            out.append((Notice(name, "warning", f"{name}: cannot be verified",
                               f"The check for '{name}' has been inconclusive for {days} days."),
                        fp, ["unverifiable"]))

    expires = _expiry(ctx, name, version)
    if expires is not None:
        days_left = (expires - now.date()).days
        crossed = [d for d in spec.warn_days if days_left <= d and d not in warned]
        if crossed:
            expired = days_left < 0
            when = (f"expired {-days_left} days ago" if expired
                    else f"expires in {days_left} day{'s' if days_left != 1 else ''}")
            title = f"{name}: token expired" if expired else f"{name}: token expires soon"
            out.append((Notice(name, "warning", title,
                               f"Token '{name}' {when} ({expires.isoformat()})."),
                        fp, list(crossed)))
    return out


def _deliver(ctx: Ctx, notice: Notice) -> bool:
    """Send to every notify plugin; True when at least one succeeded. Best-effort."""
    sent = False
    for ref in ctx.manifest.notify:
        try:
            res = ctx.runner.run("notify", ref, "send", token=notice.token,
                                 stdin_json=asdict(notice))
            ok, err = res.ok, res.message
        except Exception as e:  # noqa: BLE001 -- e.g. PluginNotFound; never stop the run
            ok, err = False, type(e).__name__
        sent = sent or ok
        ctx.audit.append("notify", token=notice.token or None, result="ok" if ok else "error",
                         details={"plugin": ref.plugin, "level": notice.level,
                                  **({} if ok else {"error": err})})
    return sent


def run_due(ctx: Ctx, now: datetime) -> list[Notice]:
    if now.tzinfo is None:
        now = now.astimezone()  # naive = local time
    notices: list[Notice] = []
    delivered = errors = 0
    for name, spec in ctx.manifest.tokens.items():
        if spec.retired:
            continue
        try:
            found = _collect(ctx, name, now)
        except Exception as e:  # noqa: BLE001 -- one broken token must not stop the others
            errors += 1
            ctx.audit.append("jobs.run-due", token=name, result="error",
                             details={"error": type(e).__name__})
            continue
        for notice, fp, marks in found:
            notices.append(notice)
            if _deliver(ctx, notice):
                delivered += 1
                st = ctx.state.load(name)
                st.warned[fp] = [*st.warned.get(fp, []), *marks]
                ctx.state.save(name, st)
    problem = backup.due(ctx, now)
    if problem is not None:
        kind, text = problem
        failed = kind == backup.FAILED
        notice = Notice("", "error" if failed else "warning",
                        "tok backup failed" if failed else "tok backup is incomplete", text)
        notices.append(notice)
        if _deliver(ctx, notice):
            delivered += 1
            backup.warned(ctx, kind)
    ctx.audit.append("jobs.run-due", result="error" if errors else "ok",
                     details={"tokens": len(ctx.manifest.tokens), "notices": len(notices),
                              "delivered": delivered, "errors": errors})
    return notices


def _find_tok() -> str | None:
    """`tok` on PATH, else this process when it was started as an absolute .../tok (a fresh
    install whose bin dir is not on PATH yet)."""
    path = shutil.which("tok")
    if path is not None:
        return path
    argv0 = Path(sys.argv[0])
    if argv0.is_absolute() and argv0.name == "tok" and os.access(argv0, os.X_OK):
        return str(argv0)
    return None


def _tok_path() -> str:
    path = _find_tok()
    if path is None:
        raise RuntimeError("'tok' is not on PATH; install it first (uv tool install tokward), "
                           "or run 'uv tool update-shell' and open a new terminal")
    return path


def install(home: TokHome, settings: Settings):
    return get_system().install_daily_job(
        LABEL, [_tok_path(), "jobs", "run-due"], {"TOK_HOME": str(home.root)},
        settings.jobs_hour, settings.jobs_minute, home.jobs_log)


def installed(home: TokHome, settings: Settings) -> bool:
    """Whether the daily job is installed as `install` would write it now: the `tok` on PATH,
    this TOK_HOME (it changes on migration) and the time from settings.toml."""
    path = _find_tok()
    job = get_system().daily_job(LABEL)
    return (path is not None and job is not None
            and job.get("ProgramArguments") == [path, "jobs", "run-due"]
            and job.get("EnvironmentVariables") == {"TOK_HOME": str(home.root)}
            and job.get("StartCalendarInterval") == {"Hour": settings.jobs_hour,
                                                     "Minute": settings.jobs_minute}
            and job.get("StandardOutPath") == str(home.jobs_log))


def uninstall(home: TokHome) -> None:  # noqa: ARG001 -- symmetry with install
    get_system().uninstall_daily_job(LABEL)
