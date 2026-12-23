"""Rotation as a transaction (spec § 8): `set`, `rotate` and `restore` share one path.

Journal `journal/<name>.json` holds only names, fingerprints and archive ids, never a value.
The candidate value lives in `staging/<name>.tkn` until activation, then in `<name>.tkn`.

Durability ordering and crash points
------------------------------------
Each "step X" line below is an atomic journal write followed by `_crash_point(X)`. For every
crash window the table says where OLD and NEW live, and what `resume` / `abort` do.

  run():
    lock; journal must not exist; archive an orphaned staging file (never overwrite one)
    step locked       OLD active.  NEW not obtained yet.
                        resume: no staging -> drop journal, stop "nothing-staged".
                        abort:  drop journal.
    preflight (read-only), before obtain so a revoking provider is never asked for a value
    that could not be activated. Stops unless --force on: a copy in drift/missing; an
    expose of unknown kind (describe failed); with revokes_old, a copy whose status is
    undeterminable. The journal also carries force/yes/expires so resume/abort reuse them.
    obtain -> normalize for the kind (on failure with revokes_old the raw value is archived
    "rejected" before re-raising: the provider has already revoked OLD; a refused new ssh-key
    is archived too, so history shows it) -> write staging
      write staging fails (disk full, permissions):
        revokes_old=false -> drop journal, re-raise (the user still has the value).
        revokes_old=true  -> archive_value(NEW, "rejected"), drop journal, stop
                             "staging-failed" naming the archive id for `tok restore`;
                             if archiving fails too -> ValueNotSaved, the journal STAYS at
                             "locked" (no staging: resume drops it as "nothing-staged",
                             abort is refused) and the user must re-obtain the value.
      (crash here: journal "locked", staging = NEW)
                        resume: treats staging as the candidate and continues.
                        abort:  staging -> archive "rejected".
    same fingerprint as active -> staging -> archive "rejected", drop journal, stop "unchanged"
    step staged       OLD active, NEW staging.
                        resume: verify, activate, copies.  abort: staging -> "rejected".
    check (gate when revokes_old=false; rejection archives staging first, then drops journal;
      a crash in between leaves staging gone and NEW in the archive -> resume/abort stop
      cleanly as "rejected")
    step verified     OLD active, NEW staging.
    promote = (a) active -> archive "replaced"/"restored-from", (b) staging -> active
      crash after (a): active missing, OLD archive, NEW staging
                        resume: promote again (moves staging); OLD is located by fingerprint.
                        abort:  staging -> "rejected", OLD written back from archive.
      crash inside (b) (link done, unlink not): NEW both in staging and active; a repeated
      promote archives the extra NEW copy as "replaced" (harmless duplicate).
    state: append version (idempotent: skipped when the newest version is already NEW)
    step activated    NEW active, OLD archive.
                        resume: copies.  abort: rollback.
    gate before copies (also on resume, whose fresh Ctx re-describes every expose): an expose
      of unknown kind stops with RotationIncomplete naming it, journal unchanged, unless the
      journal has force (then it is skipped with a warning).
    step copies       per copy: expose.apply_one(NEW) (stores recorded) -> journal
                      copies_done += id.
      A crash after apply but before copies_done (also inside apply, after the plugin's
      atomic replace but before its recorded data was stored): that copy holds NEW but is
      unrecorded. Plugins must treat this as their own write, not drift (template: a target
      already holding the fresh render is ok; a target whose content hash equals the intent
      hash it stored just before its atomic replace was last written by tok), so:
                        resume: re-applies it (idempotent).
                        abort:  rollback re-applies OLD to copies_done plus the next copy in
                                manifest order (the possibly in-flight one).
      apply failure, revokes_old=false -> rollback (below), stop "rolled-back".
      apply failure, revokes_old=true  -> 3 attempts; leftovers -> RotationIncomplete,
                                          journal stays at "copies", lock released.
    step done         everything applied.  resume: finish (audit, drop journal).
    drop journal; audit; release lock (finally)

  rollback (abort, or copy failure with revokes_old=false), each part idempotent:
    0. journal rolling_back = true (atomic), before any rollback write
    1. staging, if present -> archive "rejected"
    2. NEW active and not yet archived -> archive_value(NEW, "rejected")   (NEW now in archive)
    3. active != OLD -> write_active(OLD read from the archive by fingerprint)
    4. re-apply OLD to touched copies through expose.apply_one (failures are reported;
       template backups remain); at step copies/done every expose of unknown kind outside
       copies_done is reported as "could not be reverted", never dropped
    5. drop NEW from state versions; 6. drop journal
    A crash anywhere in 1-5 leaves the journal with rolling_back = true; OLD and NEW are each
    in active or archive. `resume` and `abort` both finish the rollback when the flag is set,
    so a crash between 2 and 3 (NEW still active) can never roll forward.

The only test hook in production code is `_crash_point`.
"""

from __future__ import annotations

import json
import math
import os
import re
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Literal

from tokward import checks, expose, kinds, redact
from tokward.atomic import atomic_write
from tokward.context import UNKNOWN_KIND, Ctx
from tokward.manifest import PluginRef, TokenSpec, expose_id
from tokward.paths import TokHome
from tokward.plugins import PluginNotFound, PluginResult
from tokward.storage import TokenMissing
from tokward.system import LockBusy, get_system
from tokward.values import InvalidValue

Source = Literal["set", "rotate", "restore"]

STEPS = ("locked", "staged", "verified", "activated", "copies", "done")
PENDING_MESSAGE = "pending rotation, use --resume/--abort"
_COPY_ATTEMPTS = 3
_DEFAULT_RETRY_DELAY = 2.0
# Archive id or fingerprint prefix; anything else might be a pasted secret and must not
# reach the journal.
_SAFE_REF_RE = re.compile(r"^(?:\d{8}T\d{6}Z(?:-\d+)?|[0-9a-f]{6,12})$")


def _crash_point(step: str) -> None:
    """Test hook: die right after the journal records `step`.

    Not the only environment hook: TOK_RETRY_DELAY (the copy
    retry pause, below) and TOK_CLIP_COPY / TOK_CLIP_PASTE / TOK_CLIP_DELAY (clipboard) exist
    too. All of them are meant for tests.
    """
    if os.environ.get("TOK_TEST_CRASH_AFTER") == step:
        os._exit(99)


class RotationLocked(Exception):
    """Another rotation of the token is running, or an unfinished one is pending."""


class NoPendingRotation(Exception):
    """`resume` / `abort` called for a token without a journal."""


class RotationCorrupt(Exception):
    """Journal and files disagree in a way tok will not guess about; nothing was changed."""


class RotationStopped(Exception):
    """The rotation ended without activating (or kept) the candidate; `reason` says why."""

    def __init__(self, reason: str, details: list[str] | None = None):
        self.reason = reason
        self.details = list(details or [])
        super().__init__(f"{reason}: " + "; ".join(self.details) if self.details else reason)


class ValueNotSaved(Exception):
    """With revokes_old the new value could be neither staged nor archived; the journal stays
    open. The message never contains the value."""


class RotationIncomplete(Exception):
    """revokes_old=true and some copies could not be written; the journal stays open."""

    def __init__(self, remaining: list[str], report: RotationReport | None = None):
        self.remaining = list(remaining)
        self.report = report
        super().__init__("copies not updated: " + ", ".join(self.remaining))


@dataclass
class RotationReport:
    name: str
    old_fingerprint: str | None
    new_fingerprint: str
    check: PluginResult | None
    copies: dict[str, str]  # expose_id -> "ok" | "failed" | dry-run plan
    manual: list[str]
    restart_hint: bool
    warnings: list[str]
    plan: list[str] = field(default_factory=list)  # dry run only


@dataclass
class RotationOptions:
    force: bool = False
    yes: bool = False
    dry_run: bool = False
    expires: date | None = None


def effective_revokes_old(spec: TokenSpec, source: str, plugin_declared: bool | None) -> bool:
    """`set` and `restore` never revoked anything at the provider (spec § 8 step 3)."""
    if source != "rotate":
        return False
    if spec.rotate is not None and spec.rotate.revokes_old is not None:
        return spec.rotate.revokes_old
    if plugin_declared is not None:
        return plugin_declared
    return True


def pending_journals(home: TokHome) -> list[str]:
    directory = home.journal_dir
    if not directory.is_dir():
        return []
    return sorted(p.stem for p in directory.glob("*.json") if p.is_file())


def _retry_delay() -> float:
    try:
        delay = float(os.environ.get("TOK_RETRY_DELAY", _DEFAULT_RETRY_DELAY))
    except ValueError:
        return _DEFAULT_RETRY_DELAY
    return max(0.0, delay) if math.isfinite(delay) else _DEFAULT_RETRY_DELAY


def _journal_opts(j: dict) -> RotationOptions:
    expires = j.get("expires")
    return RotationOptions(force=bool(j.get("force")), yes=bool(j.get("yes")),
                           expires=date.fromisoformat(expires) if expires else None)


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class Rotation:
    def __init__(self, ctx: Ctx, confirm: Callable[[str], bool]):
        self.ctx = ctx
        self.confirm = confirm

    # ---- public API ------------------------------------------------------------------------

    def run(self, name: str, *, source: Source, obtain: Callable[[], str], revokes_old: bool,
            opts: RotationOptions, restore_ref: str | None = None) -> RotationReport:
        spec = self._spec(name)
        if restore_ref is not None and not _SAFE_REF_RE.fullmatch(restore_ref):
            raise ValueError("version reference must be an archive id or a fingerprint prefix")
        if opts.dry_run:
            return self._plan(name, spec, source, revokes_old, opts)
        storage = self.ctx.storage
        with self._locked(name):
            if self._journal_path(name).exists():
                raise RotationLocked(PENDING_MESSAGE)
            old_fp = self.ctx.fingerprint(name, storage.read(name))  # TokenMissing: nothing written yet
            if storage.read_staging(name) is not None:
                # Left over from an interrupted run without a journal: keep it, never overwrite.
                storage.archive_staging(name, "rejected")
            j = {
                "name": name, "source": source, "revokes_old": revokes_old, "step": None,
                "restore_ref": restore_ref, "old_fingerprint": old_fp, "new_fingerprint": None,
                "displaced_id": None, "copies_done": [], "started": _now(),
                # Options resume/abort need; none of them is a value.
                "force": opts.force, "yes": opts.yes,
                "expires": opts.expires.isoformat() if opts.expires else None,
                "rolling_back": False,
            }
            report = self._new_report(name, j)
            self._step(name, j, "locked")
            try:
                self._preflight(name, spec, old_fp, opts.force, revokes_old, report)
                raw = obtain()
                try:
                    value = kinds.normalize(spec.kind, raw, self.ctx.home.scratch_dir)
                except InvalidValue:
                    # With revokes_old the provider already revoked OLD: keep the raw value,
                    # never echo it. A refused new SSH key is kept too, so `tok history`
                    # shows the attempt (a key is a file the user picked, not a stray paste).
                    if revokes_old or (spec.kind == "ssh-key" and source != "restore"):
                        storage.archive_value(name, raw, "rejected")
                    raise
                for part in kinds.secret_parts(spec.kind, value):
                    redact.register(part)
                try:
                    storage.write_staging(name, value)
                except BaseException as e:  # also Ctrl-C: the value must not vanish
                    if revokes_old:
                        self._rescue_unstaged(name, j, value, e)  # always raises
                    raise
            except ValueNotSaved:
                # The value exists nowhere on disk: keep the journal so the rotation stays
                # visible as pending until the user has dealt with it.
                self._audit_end(name, j, "value-not-saved")
                raise
            except BaseException as e:
                # Nothing is staged, so there is nothing to recover: close the journal.
                self._drop_journal(name)
                if isinstance(e, RotationStopped):
                    self._audit_end(name, j, e.reason)
                raise
            return self._guarded(name, j, lambda: self._advance(name, j, opts, report, value))

    def _rescue_unstaged(self, name: str, j: dict, value: str, error: BaseException) -> None:
        """write_staging failed after a revoking obtain: OLD may be gone at the provider, so
        the new value must not be lost. Archive it as rejected, or keep the journal and say
        that it has to be obtained again. Raises in both cases; never mentions the value."""
        why = getattr(error, "strerror", None) or type(error).__name__
        try:
            entry = self.ctx.storage.archive_value(name, value, "rejected")
        except BaseException as e2:  # noqa: BLE001 -- disk full, permissions, ...
            # (also a second Ctrl-C: the journal must still be kept)
            why2 = getattr(e2, "strerror", None) or type(e2).__name__
            raise ValueNotSaved(
                f"the new value of {name!r} could not be saved (staging: {why}; archive: "
                f"{why2}). The provider may already have revoked the old token: re-obtain a "
                f"new value from the provider, then run 'tok {j['source']} {name} --resume' "
                f"to close this rotation and start a new one") from None
        raise RotationStopped("staging-failed", [
            f"{why}; the new value was archived as rejected ({entry.id}); once the disk "
            f"problem is fixed, activate it with 'tok restore {name} {entry.id}'"]) from None

    def resume(self, name: str) -> RotationReport:
        with self._locked(name):
            j = self._load_journal(name)
            report = self._new_report(name, j)
            spec = self._spec(name)
            if j.get("rolling_back"):
                return self._guarded(name, j, lambda: self._finish_rollback(name, spec, j))
            return self._guarded(name, j, lambda: self._advance(name, j, _journal_opts(j), report))

    def abort(self, name: str) -> None:
        with self._locked(name):
            j = self._load_journal(name)
            if j["revokes_old"]:
                raise RotationStopped("cannot abort: provider revoked old token")
            spec = self._spec(name)
            problems = self._rollback(name, spec, j, self._inflight(name, spec, j))
            self._audit_end(name, j, "aborted")
            if problems:
                raise RotationStopped("rolled-back", problems)

    # ---- the forward path ------------------------------------------------------------------

    def _advance(self, name: str, j: dict, opts: RotationOptions, report: RotationReport,
                 value: str | None = None) -> RotationReport:
        storage = self.ctx.storage
        spec = self._spec(name)
        if j["step"] == "locked":
            value = value if value is not None else storage.read_staging(name)
            if value is None:
                self._drop_journal(name)
                raise RotationStopped("nothing-staged")
            j["new_fingerprint"] = self.ctx.fingerprint(name, value)
            report.new_fingerprint = j["new_fingerprint"]
            if j["new_fingerprint"] == j["old_fingerprint"]:
                storage.archive_staging(name, "rejected")
                self._drop_journal(name)
                raise RotationStopped("unchanged")
            self._step(name, j, "staged")

        if j["step"] in ("staged", "verified"):
            value = self._staged_candidate(name, j)

        if j["step"] == "staged":
            self._verify(name, spec, j, value, opts, report)
            self._step(name, j, "verified")

        if j["step"] == "verified":
            self._activate(name, j, opts.expires)
            if report.check is not None:  # the candidate's check is now the active one's
                checks.record(self.ctx, name, report.check, j["new_fingerprint"])
            self._step(name, j, "activated")

        if j["step"] in ("activated", "copies"):
            value = self._active_candidate(name, spec, j)
            self._unknown_kinds_gate(name, spec, j, report)
            if j["step"] == "activated":
                self._step(name, j, "copies")
            self._copies(name, spec, j, value, opts.force, report)
            self._step(name, j, "done")

        self._finish_report(name, spec, report)
        self._drop_journal(name)
        self.ctx.audit.append(j["source"], token=name, fingerprint=j["new_fingerprint"],
                              details=self._fps(j))
        return report

    def _staged_candidate(self, name: str, j: dict) -> str:
        """The candidate before activation: staging, or already active after a promote."""
        staged = self.ctx.storage.read_staging(name)
        if staged is not None:
            if self.ctx.fingerprint(name, staged) != j["new_fingerprint"]:
                raise RotationCorrupt(f"staged value of {name!r} does not match the journal")
            return staged
        active_fp = self._active_fp(name)
        if j["step"] == "verified" and active_fp == j["new_fingerprint"]:
            return self.ctx.storage.read(name)  # promote finished, journal not yet updated
        if active_fp == j["old_fingerprint"] and self._archived(name, j["new_fingerprint"]):
            # The candidate was rejected (or aborted) and archived; only the journal was left.
            self._drop_journal(name)
            raise RotationStopped("rejected")
        raise RotationCorrupt(f"candidate of {name!r} is neither staged nor active")

    def _active_candidate(self, name: str, spec: TokenSpec, j: dict) -> str:
        active_fp = self._active_fp(name)
        if active_fp == j["new_fingerprint"]:
            return self.ctx.storage.read(name)
        if not j["revokes_old"] and active_fp == j["old_fingerprint"]:
            # An interrupted rollback (journal from before the rolling_back flag): finish it.
            self._finish_rollback(name, spec, j)
        raise RotationCorrupt(f"active value of {name!r} does not match the journal")

    # ---- steps -----------------------------------------------------------------------------

    def _preflight(self, name: str, spec: TokenSpec, old_fp: str, force: bool,
                   revokes_old: bool, report: RotationReport) -> dict[str, str]:
        """Runs before obtain. Stops (unless forced) on: a copy in drift/missing, an expose
        whose kind is unknown (describe failed: it may be a copy tok would skip), and, with
        revokes_old, a copy whose status cannot be determined."""
        states: dict[str, str] = {}
        problems = []
        for ref in spec.expose:
            if self.ctx.expose_kind(ref, name) == "unknown":
                problems.append(f"{expose_id(ref)}: kind unknown (describe failed); "
                                "tok cannot update it")
        for ref in self._copy_refs(name, spec):
            eid = expose_id(ref)
            res = expose.run_op(self.ctx, name, ref, "status", fp=old_fp)
            state = str(res.data.get("state", "unknown"))
            if res.exit_code == 2 or state not in ("ok", "stale", "drift", "missing"):
                state = "unknown"
            states[eid] = state
            if state in ("drift", "missing"):
                problems.append(f"{eid}: {state}" + (f" ({res.message})" if res.message else ""))
            elif state == "unknown" and revokes_old:
                problems.append(f"{eid}: status could not be determined")
            elif state == "unknown":
                report.warnings.append(f"{eid}: status could not be determined")
        if problems and not force:
            raise RotationStopped("drift", problems)
        report.warnings.extend(f"{p}; continuing because of --force" for p in problems)
        return states

    def _verify(self, name: str, spec: TokenSpec, j: dict, value: str, opts: RotationOptions,
                report: RotationReport) -> None:
        revokes_old = j["revokes_old"]
        if spec.check is None:
            msg = "no check configured: the candidate cannot be verified"
            report.warnings.append(msg)
            if revokes_old or opts.yes or self.confirm(f"{msg}. Activate anyway?"):
                return
            self._reject(name, "unconfirmed")
        res = self._run_check(name, spec.check, value)
        report.check = res
        valid = res.exit_code == 0 and res.data.get("valid") is True
        if revokes_old:  # point of no return passed: report only
            if not valid:
                report.warnings.append(
                    f"check did not confirm the new value (exit {res.exit_code}); continuing "
                    "because the provider revoked the old token")
            return
        if valid:
            return
        if res.exit_code == 2:
            reason = res.message or "check failed"
            if not opts.yes and self.confirm(
                    f"Candidate cannot be verified ({reason}). Activate anyway?"):
                report.warnings.append(f"candidate not verified ({reason})")
                return
            self._reject(name, "unverifiable", [reason])
        self._reject(name, "rejected", [res.message] if res.message else [])

    def _reject(self, name: str, reason: str, details: list[str] | None = None) -> None:
        # Archive first, then close the journal: the staging file is never removed unarchived.
        self.ctx.storage.archive_staging(name, "rejected")
        self._drop_journal(name)
        raise RotationStopped(reason, details)

    def _activate(self, name: str, j: dict, expires: date | None) -> None:
        storage = self.ctx.storage
        if storage.read_staging(name) is not None:
            displaced = "restored-from" if j["source"] == "restore" else "replaced"
            storage.promote(name, displaced)
        elif self._active_fp(name) != j["new_fingerprint"]:
            raise RotationCorrupt(f"candidate of {name!r} is neither staged nor active")
        # Located by fingerprint, so a repeated promote after a crash still names OLD.
        j["displaced_id"] = self._archive_id(name, j["old_fingerprint"])
        st = self.ctx.state.load(name)
        current = st.current_version()
        if current is None or current.get("fingerprint") != j["new_fingerprint"]:
            source = f"restore:{j['restore_ref']}" if j["source"] == "restore" else j["source"]
            st.versions.append(kinds.with_ssh_key({
                "fingerprint": j["new_fingerprint"], "created": _now(), "source": source,
                "expires": expires.isoformat() if expires else None,
                "expires_source": "manual" if expires else None,
            }, self._spec(name).kind, self.ctx.home.token_file(name)))
            self.ctx.state.save(name, st)

    def _copies(self, name: str, spec: TokenSpec, j: dict, value: str, force: bool,
                report: RotationReport) -> None:
        attempts = _COPY_ATTEMPTS if j["revokes_old"] else 1
        remaining = []
        for ref in self._copy_refs(name, spec):
            eid = expose_id(ref)
            if eid in j["copies_done"]:
                report.copies[eid] = "ok"
                continue
            for attempt in range(attempts):
                if attempt:
                    time.sleep(_retry_delay())
                res = self._apply(name, ref, value, j["new_fingerprint"], force)
                if res.ok:
                    break
            if res.ok:  # recorded is already stored by expose.apply_one
                self._mark_copy_done(name, j, eid)
                report.copies[eid] = "ok"
                continue
            failure = f"{eid}: {res.message or 'apply failed'}"
            if not j["revokes_old"]:
                problems = self._rollback(name, spec, j, inflight=eid)
                raise RotationStopped("rolled-back", [failure, *problems])
            remaining.append(eid)
            report.copies[eid] = "failed"
            report.warnings.append(failure)
        if remaining:
            self._finish_report(name, spec, report)
            raise RotationIncomplete(remaining, report)

    def _unknown_kinds_gate(self, name: str, spec: TokenSpec, j: dict,
                            report: RotationReport) -> None:
        """Before the copies step: an expose whose kind is unknown (describe failed, e.g. on
        the fresh Ctx of a resume) may be a copy that would silently stay stale. Stop with the
        journal open unless the rotation was started with --force."""
        unknown = [expose_id(r) for r in spec.expose
                   if self.ctx.expose_kind(r, name) == UNKNOWN_KIND]
        if not unknown:
            return
        if j.get("force"):
            report.warnings.extend(  # preflight may have warned already in this process
                f"{eid}: kind unknown (describe failed); not updated, continuing because of "
                "--force" for eid in unknown if not any(eid in w for w in report.warnings))
            return
        report.warnings.extend(f"{eid}: kind unknown (describe failed); tok cannot tell whether "
                               "it is a copy. Fix the plugin (or remove the expose from the "
                               "manifest), then resume" for eid in unknown)
        self._finish_report(name, spec, report)
        raise RotationIncomplete(unknown, report)

    def _mark_copy_done(self, name: str, j: dict, eid: str) -> None:
        j["copies_done"].append(eid)
        self._write_journal(name, j)

    # ---- rollback --------------------------------------------------------------------------

    def _rollback(self, name: str, spec: TokenSpec, j: dict, inflight: str | None) -> list[str]:
        """Return to the state before the rotation; idempotent, see the module docstring."""
        storage = self.ctx.storage
        old_fp, new_fp = j["old_fingerprint"], j["new_fingerprint"]
        if not j.get("rolling_back"):
            # Recorded before the first rollback write, so a crash can never roll forward.
            j["rolling_back"] = True
            self._write_journal(name, j)
        if storage.read_staging(name) is not None:
            storage.archive_staging(name, "rejected")
        active_fp = self._active_fp(name)
        if active_fp not in (old_fp, new_fp, None):
            raise RotationCorrupt(f"active value of {name!r} was changed outside tok")
        if new_fp is not None and active_fp == new_fp and not self._archived(name, new_fp):
            storage.archive_value(name, storage.read(name), "rejected")
        if active_fp != old_fp:
            storage.write_active(name, storage.read_version(name, old_fp))
        problems = self._reapply_old(name, spec, j, inflight)
        problems += self._unrevertable(name, spec, j)
        if new_fp is not None:
            st = self.ctx.state.load(name)
            current = st.current_version()
            if current is not None and current.get("fingerprint") == new_fp:
                st.versions.pop()
                self.ctx.state.save(name, st)
        self._drop_journal(name)
        return problems

    def _reapply_old(self, name: str, spec: TokenSpec, j: dict, inflight: str | None) -> list[str]:
        """Rollback of copies = apply the old value again."""
        targets = [*j["copies_done"], *([inflight] if inflight else [])]
        if not targets:
            return []
        old_value = self.ctx.storage.read(name)
        problems = []
        for ref in spec.expose:
            eid = expose_id(ref)
            if eid not in targets:
                continue
            res = self._apply(name, ref, old_value, j["old_fingerprint"],
                              force=bool(j.get("force")))
            if not res.ok:
                problems.append(f"{eid}: could not restore the previous value "
                                f"({res.message or 'apply failed'}); backups are kept")
        return problems

    def _unrevertable(self, name: str, spec: TokenSpec, j: dict) -> list[str]:
        """Exposes of unknown kind that rollback could not re-apply: once copies may have been
        written, each is reported, never dropped silently."""
        if j["step"] not in ("copies", "done"):
            return []
        return [f"{expose_id(r)}: could not be reverted (kind unknown, describe failed); "
                "check by hand that it holds the previous value"
                for r in spec.expose
                if expose_id(r) not in j["copies_done"]
                and self.ctx.expose_kind(r, name) == UNKNOWN_KIND]

    # ---- dry run ---------------------------------------------------------------------------

    def _plan(self, name: str, spec: TokenSpec, source: str, revokes_old: bool,
              opts: RotationOptions) -> RotationReport:
        """Steps 4-8 without writing anything: no lock, journal, staging, state or audit."""
        if self._journal_path(name).exists():
            raise RotationLocked(PENDING_MESSAGE)
        old_fp = self._active_fp(name)
        report = RotationReport(name, old_fp, "", None, {}, [], False, [])
        if old_fp is None:
            raise TokenMissing(f"token {name!r} has no value file")
        try:
            states = self._preflight(name, spec, old_fp, opts.force, revokes_old, report)
        except RotationStopped as e:
            states = {}
            report.warnings.extend(f"{d}; the rotation would stop (use --force)" for d in e.details)
        plan = report.plan
        plan.append("check copies for drift" if states else "no copies to check")
        plan.append(f"verify the candidate with check '{spec.check.plugin}'" if spec.check
                    else "no check configured: the candidate cannot be verified")
        displaced = "restored-from" if source == "restore" else "replaced"
        plan.append(f"archive the current value as '{displaced}' and activate the candidate")
        for ref in self._copy_refs(name, spec):
            eid = expose_id(ref)
            report.copies[eid] = f"would apply (status: {states.get(eid, 'unknown')})"
            plan.append(f"apply the new value to {eid}")
        self._finish_report(name, spec, report)
        if report.manual:
            plan.append("confirm manual places: " + ", ".join(report.manual))
        report.warnings.append("dry run: nothing was changed")
        return report

    # ---- helpers ---------------------------------------------------------------------------

    def _guarded(self, name: str, j: dict, body: Callable[[], RotationReport]) -> RotationReport:
        try:
            return body()
        except RotationStopped as e:
            self._audit_end(name, j, e.reason)
            raise
        except RotationIncomplete:
            self._audit_end(name, j, "incomplete")
            raise

    def _audit_end(self, name: str, j: dict, result: str) -> None:
        # Details carry fingerprints, source and step only (plugin messages stay out).
        self.ctx.audit.append(j["source"], token=name, fingerprint=j["new_fingerprint"],
                              result=result, details={**self._fps(j), "step": j["step"]})

    @staticmethod
    def _fps(j: dict) -> dict:
        return {"old": j["old_fingerprint"], "new": j["new_fingerprint"], "source": j["source"]}

    def _finish_report(self, name: str, spec: TokenSpec, report: RotationReport) -> None:
        report.manual = [str(ref.args.get("where", "")) for ref in spec.expose
                         if ref.plugin == "manual-note"]
        report.restart_hint = any(ref.plugin == "env-file" for ref in spec.expose)
        for ref in spec.expose:
            if ref.plugin != "manual-note" and self.ctx.expose_kind(ref, name) == "manual":
                report.warnings.append(f"{expose_id(ref)}: not updated by tok; check it by hand")

    def _new_report(self, name: str, j: dict) -> RotationReport:
        return RotationReport(name, j["old_fingerprint"], j["new_fingerprint"] or "", None, {},
                              [], False, [])

    def _spec(self, name: str) -> TokenSpec:
        try:
            return self.ctx.manifest.tokens[name]
        except KeyError:
            raise TokenMissing(f"token {name!r} is not in the manifest") from None

    def _copy_refs(self, name: str, spec: TokenSpec) -> list[PluginRef]:
        return [ref for ref in spec.expose if self.ctx.expose_kind(ref, name) == "copy"]

    def _finish_rollback(self, name: str, spec: TokenSpec, j: dict) -> RotationReport:
        problems = self._rollback(name, spec, j, self._inflight(name, spec, j))
        raise RotationStopped("rolled-back", problems)

    def _inflight(self, name: str, spec: TokenSpec, j: dict) -> str | None:
        return self._next_copy(name, spec, j) if j["step"] in ("copies", "done") else None

    def _next_copy(self, name: str, spec: TokenSpec, j: dict) -> str | None:
        """The copy that may have been written but not yet recorded in copies_done."""
        for ref in self._copy_refs(name, spec):
            if expose_id(ref) not in j["copies_done"]:
                return expose_id(ref)
        return None

    def _active_fp(self, name: str) -> str | None:
        try:
            return self.ctx.fingerprint(name, self.ctx.storage.read(name))
        except TokenMissing:
            return None

    def _archived(self, name: str, fp: str) -> bool:
        return any(e.fingerprint == fp for e in self.ctx.storage.versions(name))

    def _archive_id(self, name: str, fp: str) -> str | None:
        for entry in self.ctx.storage.versions(name):  # newest first
            if entry.fingerprint == fp:
                return entry.id
        return None

    def _apply(self, name: str, ref: PluginRef, value: str, fp: str, force: bool) -> PluginResult:
        """The one code path for writing a copy (forward and rollback): expose.apply_one runs
        the plugin with TOK_FORCE and stores what it recorded on success."""
        return expose.apply_one(self.ctx, name, ref, value=value, fp=fp, force=force)

    def _run_check(self, name: str, ref: PluginRef, value: str) -> PluginResult:
        try:
            return self.ctx.runner.run("check", ref, "check", token=name, value=value)
        except PluginNotFound:
            return PluginResult(2, {"message": f"check plugin '{ref.plugin}' not found"}, "")

    # ---- journal and lock ------------------------------------------------------------------

    def _journal_path(self, name: str):
        return self.ctx.home.journal_file(name)

    def _write_journal(self, name: str, j: dict) -> None:
        path = self._journal_path(name)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        atomic_write(path, (json.dumps(j, sort_keys=True, indent=2) + "\n").encode())

    def _step(self, name: str, j: dict, step: str) -> None:
        j["step"] = step
        self._write_journal(name, j)
        self.ctx.audit.append("rotate.step", token=name, fingerprint=j["new_fingerprint"],
                              details={"step": step})
        _crash_point(step)

    def _load_journal(self, name: str) -> dict:
        try:
            j = json.loads(self._journal_path(name).read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise NoPendingRotation(f"no pending rotation of {name!r}") from None
        except ValueError:
            raise RotationCorrupt(f"journal of {name!r} is not valid JSON") from None
        if not isinstance(j, dict) or j.get("step") not in STEPS:
            raise RotationCorrupt(f"journal of {name!r} is not a rotation journal")
        return j

    def _drop_journal(self, name: str) -> None:
        self._journal_path(name).unlink(missing_ok=True)

    @contextmanager
    def _locked(self, name: str) -> Iterator[None]:
        path = self.ctx.home.lock_file(name)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock = get_system().file_lock(path, blocking=False)
        try:
            lock.__enter__()
        except LockBusy:
            raise RotationLocked(f"a rotation of {name!r} is already running") from None
        try:
            from tokward.rename import blocked_by  # rename imports expose, as this module does

            blocked = blocked_by(self.ctx.home, name)
            if blocked:
                raise RotationLocked(blocked)
            yield
        finally:
            lock.__exit__(None, None, None)
