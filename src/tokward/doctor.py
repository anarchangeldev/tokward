"""`tok doctor`: look at every connection for real and change nothing.

Unlike `tok check`, a check result is not stored (no state, no notification marks); unlike
every other command, nothing in the tok home is repaired on the way.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime

from tokward import backup, expose, leaks, setup
from tokward.context import Ctx
from tokward.paths import display
from tokward.plugins import PluginResult
from tokward.state import StateCorrupt

OK, PROBLEM, UNKNOWN, INFO = "ok", "problem", "unknown", "info"
_AT_ONCE = 8


@dataclass
class Item:
    area: str
    name: str
    state: str
    message: str = ""
    fix: str | None = None


def guarded(area: str, name: str, look: Callable[[], Iterable[Item]]) -> Iterator[Item]:
    """The items of `look`; an error becomes one more, so the rest is still reported."""
    try:
        yield from look()
    except Exception as e:  # noqa: BLE001 -- a broken home is what doctor is for
        yield Item(area, name, PROBLEM, f"cannot look: {e or type(e).__name__}")


def setup_items(ctx: Ctx) -> Iterator[Item]:
    for step in setup.STEPS:
        if not step.ask:
            continue
        try:
            done, plan = step.done(ctx), ""
            if not done:
                plan = step.plan(ctx)
        except Exception as e:  # noqa: BLE001 -- e.g. unreadable state; the step is not fine
            done, plan = False, f"cannot tell: {e}"
        if done:
            yield Item("setup", step.id, OK, step.title)
            continue
        needed = step.default or step.id in ("migrate", "ssh")  # ssh: only with an ssh expose
        if step.id == "shell":
            needed = expose.shell_hint(ctx.home, ctx.manifest.tokens.values()) is not None
        yield Item("setup", step.id, PROBLEM if needed else INFO,
                   plan if needed else f"not set up (optional): {plan}",
                   f"tok setup --only {step.id}" if needed else None)


def live_checks(ctx: Ctx, names: list[str]) -> dict[str, PluginResult]:
    """Run the check of each token side by side; nothing is recorded."""
    results: dict[str, PluginResult] = {}
    values = {}
    for name in names:
        try:
            values[name] = ctx.storage.read(name)
        except Exception as e:  # noqa: BLE001 -- missing, locked or damaged
            results[name] = PluginResult(2, {"message": str(e) or type(e).__name__}, "")

    def one(name: str) -> PluginResult:
        ref = ctx.manifest.tokens[name].check
        assert ref is not None
        try:
            return ctx.runner.run("check", ref, "check", token=name, value=values[name])
        except Exception as e:  # noqa: BLE001 -- one broken check must not hide the others
            return PluginResult(2, {"message": str(e) or type(e).__name__}, "")

    with ThreadPoolExecutor(_AT_ONCE) as pool:
        results.update(zip(values, pool.map(one, values)))
    return results


def check_item(name: str, res: PluginResult, renew: str) -> Item:
    if res.exit_code == 0:
        return Item("check", name, OK, res.message or "valid")
    if res.exit_code == 1:
        return Item("check", name, PROBLEM, res.message or "the token was rejected", renew)
    return Item("check", name, UNKNOWN, res.message or "could not be verified")


def audit_item(ctx: Ctx) -> Item:
    res = ctx.audit.verify()
    if res.ok:
        return Item("audit", "log", OK, f"{res.count} records, chain intact")
    return Item("audit", "log", PROBLEM, f"broken at line {res.first_bad}: {res.reason}",
                "tok explain audit")


def backup_item(ctx: Ctx, now: datetime) -> Item:
    folder = ctx.settings.backup_dir
    if folder is None:
        return Item("backup", "daily", INFO, "no backup folder set (tok explain backup)")
    try:
        ctx.state.load_global()  # backup.last_ok would set a corrupt file aside
    except StateCorrupt as e:
        return Item("backup", "daily", PROBLEM, str(e), "tok backup")
    last = backup.last_ok(ctx, now)
    if last is None:
        return Item("backup", "daily", PROBLEM, f"no backup made to {folder} yet",
                    "tok backup")
    age = (now.date() - last).days
    if age >= backup.KEEP_QUIET_DAYS:
        return Item("backup", "daily", PROBLEM, f"the last good backup is from {last}",
                    "tok backup")
    return Item("backup", "daily", OK, f"last good backup {last}")


def leak_items(ctx: Ctx) -> Iterator[Item]:
    values = leaks.known_values(ctx, ctx.manifest.tokens)
    found, unreadable = leaks.in_home(ctx, values.known)
    for path, k in found:
        yield Item("leaks", str(path.relative_to(ctx.home.root)), PROBLEM,
                   f"holds {'an old' if k.old else 'the'} value of {k.token}",
                   f"remove the value from {display(path)}, then tok set {k.token} with a new one")
    missed = values.unreadable + [str(p.relative_to(ctx.home.root)) for p in unreadable]
    if missed:
        yield Item("leaks", "tok files", UNKNOWN,
                   "not everything was looked at, unreadable: " + ", ".join(missed))
    elif not found:
        note = f" ({values.short} too short to look for)" if values.short else ""
        yield Item("leaks", "tok files", OK, "no token value outside vault/" + note)
