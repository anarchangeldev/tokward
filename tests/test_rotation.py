import json
import os
import subprocess
import sys

import pytest
from fakeplugins import make_plugin

from tokward import rotation
from tokward.context import Ctx
from tokward.manifest import PluginRef, expose_id
from tokward.rotation import (
    Rotation,
    RotationIncomplete,
    RotationLocked,
    RotationOptions,
    RotationStopped,
    effective_revokes_old,
    pending_journals,
)
from tokward.system import get_system
from tokward.values import fingerprint

OLD = "OLDVALUE0123456789AB"
NEW = "NEWVALUE0123456789AB"

CHECK = r'''
v=$(cat)
mode=$(cat "$TOK_ARG_MODE" 2>/dev/null || echo valid)
case "$mode" in
  valid) echo '{"valid": true, "message": "ok"}' ;;
  invalid) echo '{"valid": false, "message": "bad token"}'; exit 1 ;;
  *) echo '{"message": "network down"}'; exit 2 ;;
esac
'''

# A copy-kind expose: apply writes the value to TOK_ARG_TARGET; fails while TOK_ARG_FAIL exists;
# describe fails while TOK_ARG_DRIFT.nodescribe exists;
# reports drift while TOK_ARG_DRIFT exists (and then refuses apply without TOK_FORCE=1);
# status exits 2 while TOK_ARG_DRIFT.unknown exists; logs each apply to TOK_ARG_TARGET.log.
COPYX = r'''
case "$1" in
  describe)
    if [ -f "$TOK_ARG_DRIFT.nodescribe" ]; then echo '{}'; exit 2; fi
    echo '{"kind": "copy"}' ;;
  status)
    if [ -f "$TOK_ARG_DRIFT.unknown" ]; then echo '{"message": "cannot tell"}'; exit 2; fi
    if [ -f "$TOK_ARG_DRIFT" ]; then echo '{"state": "drift", "message": "changed"}'; exit 1; fi
    echo '{"state": "ok"}' ;;
  apply)
    echo "apply force=$TOK_FORCE fp=$TOK_FINGERPRINT" >> "$TOK_ARG_TARGET.log"
    if [ -f "$TOK_ARG_FAIL" ]; then cat > /dev/null; echo '{"message": "write failed"}'; exit 2; fi
    if [ -f "$TOK_ARG_DRIFT" ] && [ "$TOK_FORCE" != "1" ]; then
      cat > /dev/null; echo '{"message": "drift, use force"}'; exit 1
    fi
    cat > "$TOK_ARG_TARGET"
    echo "{\"recorded\": {\"fp\": \"$TOK_FINGERPRINT\"}}" ;;
  *) echo '{}'; exit 2 ;;
esac
'''


def _manifest_text(tmp_path, copies=1, extra=""):
    lines = ['[tokens.svc]', f'check = {{ plugin = "chk", mode = "{tmp_path / "mode"}" }}', ""]
    for i in range(1, copies + 1):
        lines += ["[[tokens.svc.expose]]", 'plugin = "copyx"',
                  f'target = "{tmp_path / f"copy{i}.txt"}"',
                  f'fail = "{tmp_path / f"fail{i}"}"',
                  f'drift = "{tmp_path / f"drift{i}"}"', ""]
    return "\n".join(lines) + extra


def _make_ctx(tok_home, tmp_path, copies=1, extra=""):
    make_plugin(tok_home, "check", "chk", CHECK)
    make_plugin(tok_home, "expose", "copyx", COPYX)
    tok_home.manifest.write_text(_manifest_text(tmp_path, copies, extra))
    tok_home.token_file("svc").write_text(OLD)
    for i in range(1, copies + 1):
        (tmp_path / f"copy{i}.txt").write_text(OLD)
    return Ctx.load()


@pytest.fixture
def ctx(tok_home, tmp_path):
    return _make_ctx(tok_home, tmp_path)


@pytest.fixture
def ctx2(tok_home, tmp_path):
    return _make_ctx(tok_home, tmp_path, copies=2)


def run_set(ctx, value, *, confirm=lambda msg: True, revokes_old=False, source="set",
            restore_ref=None, **opts):
    return Rotation(ctx, confirm).run("svc", source=source, obtain=lambda: value,
                                      revokes_old=revokes_old, opts=RotationOptions(**opts),
                                      restore_ref=restore_ref)


def archive(ctx):
    return [(e.reason, e.fingerprint) for e in ctx.storage.versions("svc")]


def active(ctx):
    return ctx.home.token_file("svc").read_text()


def all_values_on_disk(ctx):
    """Every token value recoverable by tok: active, staging and archive."""
    vals = set()
    for p in [ctx.home.token_file("svc"), ctx.home.staging_file("svc"),
              *ctx.home.archive_dir("svc").glob("*.tkn")]:
        if p.is_file():
            vals.add(p.read_text())
    return vals


def assert_no_values_in_tok_metadata(ctx):
    for path in [ctx.home.journal_file("svc"), ctx.home.audit_log, ctx.home.state_file("svc")]:
        if path.exists():
            text = path.read_text()
            assert OLD not in text and NEW not in text, path


# ---- happy path and gates ------------------------------------------------------------------


def test_set_happy_path_archives_old_and_applies_copy(ctx, tmp_path):
    report = run_set(ctx, NEW + "\n")
    assert active(ctx) == NEW
    assert archive(ctx) == [("replaced", fingerprint(OLD))]
    assert (tmp_path / "copy1.txt").read_text() == NEW
    assert not ctx.home.journal_file("svc").exists()
    assert report.old_fingerprint == fingerprint(OLD) and report.new_fingerprint == fingerprint(NEW)
    assert report.check is not None and report.check.ok
    eid = expose_id(ctx.manifest.tokens["svc"].expose[0])
    assert report.copies == {eid: "ok"}
    st = ctx.state.load("svc")
    assert st.current_version()["fingerprint"] == fingerprint(NEW)
    assert st.current_version()["source"] == "set"
    assert st.expose[eid] == {"recorded": {"fp": fingerprint(NEW)}}
    assert_no_values_in_tok_metadata(ctx)


def test_audit_records_steps_and_final_set(ctx):
    run_set(ctx, NEW)
    recs = ctx.audit.read("svc")
    steps = [r["details"]["step"] for r in recs if r["action"] == "rotate.step"]
    assert steps == ["locked", "staged", "verified", "activated", "copies", "done"]
    final = [r for r in recs if r["action"] == "set"]
    assert len(final) == 1
    assert final[0]["details"] == {"old": fingerprint(OLD), "new": fingerprint(NEW), "source": "set"}
    assert ctx.audit.verify().ok


def test_invalid_candidate_is_archived_as_rejected_and_nothing_changes(ctx, tmp_path):
    (tmp_path / "mode").write_text("invalid")
    with pytest.raises(RotationStopped) as exc:
        run_set(ctx, NEW)
    assert exc.value.reason == "rejected"
    assert active(ctx) == OLD
    assert archive(ctx) == [("rejected", fingerprint(NEW))]
    assert (tmp_path / "copy1.txt").read_text() == OLD
    assert not ctx.home.staging_file("svc").exists()
    assert pending_journals(ctx.home) == []
    assert ctx.state.load("svc").versions == []


def test_unverifiable_with_yes_stops(ctx, tmp_path):
    (tmp_path / "mode").write_text("unverifiable")
    asked = []
    with pytest.raises(RotationStopped) as exc:
        run_set(ctx, NEW, confirm=lambda m: asked.append(m) or True, yes=True)
    assert exc.value.reason == "unverifiable"
    assert asked == []  # --yes answers "no" without asking
    assert active(ctx) == OLD and archive(ctx) == [("rejected", fingerprint(NEW))]


def test_unverifiable_asks_and_proceeds_on_yes_answer(ctx, tmp_path):
    (tmp_path / "mode").write_text("unverifiable")
    asked = []
    run_set(ctx, NEW, confirm=lambda m: asked.append(m) or True)
    assert len(asked) == 1 and "cannot be verified" in asked[0] and "network down" in asked[0]
    assert active(ctx) == NEW


def test_unverifiable_declined_is_rejected(ctx, tmp_path):
    (tmp_path / "mode").write_text("unverifiable")
    with pytest.raises(RotationStopped) as exc:
        run_set(ctx, NEW, confirm=lambda m: False)
    assert exc.value.reason == "unverifiable" and active(ctx) == OLD
    assert archive(ctx) == [("rejected", fingerprint(NEW))]


def test_no_check_warns_and_confirms(tok_home, tmp_path):
    ctx = _make_ctx(tok_home, tmp_path)
    tok_home.manifest.write_text(_manifest_text(tmp_path).replace(
        f'check = {{ plugin = "chk", mode = "{tmp_path / "mode"}" }}', ""))
    ctx = Ctx.load()
    with pytest.raises(RotationStopped) as exc:
        run_set(ctx, NEW, confirm=lambda m: False)
    assert exc.value.reason == "unconfirmed" and active(ctx) == OLD
    assert archive(ctx) == [("rejected", fingerprint(NEW))]
    report = run_set(ctx, NEW, confirm=lambda m: False, yes=True)  # --yes = proceed
    assert active(ctx) == NEW and report.check is None
    assert any("cannot be verified" in w for w in report.warnings)


def test_unchanged_value_stops(ctx):
    with pytest.raises(RotationStopped) as exc:
        run_set(ctx, OLD)
    assert exc.value.reason == "unchanged"
    assert active(ctx) == OLD and archive(ctx) == [("rejected", fingerprint(OLD))]
    assert pending_journals(ctx.home) == []


def test_invalid_value_from_obtain_leaves_no_journal(ctx):
    from tokward.values import InvalidValue
    with pytest.raises(InvalidValue):
        run_set(ctx, "a\nb")
    assert pending_journals(ctx.home) == [] and active(ctx) == OLD


def test_revokes_old_reports_invalid_check_but_proceeds(ctx, tmp_path):
    (tmp_path / "mode").write_text("invalid")
    report = run_set(ctx, NEW, revokes_old=True, source="rotate")
    assert active(ctx) == NEW and report.check is not None and report.check.exit_code == 1


# ---- copies: rollback and finish-at-all-costs -----------------------------------------------


def test_copy_failure_rolls_back_when_not_revoking(ctx2, tmp_path):
    ctx = ctx2
    (tmp_path / "fail2").write_text("")
    with pytest.raises(RotationStopped) as exc:
        run_set(ctx, NEW)
    assert exc.value.reason == "rolled-back"
    assert active(ctx) == OLD
    assert (tmp_path / "copy1.txt").read_text() == OLD  # re-applied with the old value
    assert (tmp_path / "copy2.txt").read_text() == OLD
    assert ("rejected", fingerprint(NEW)) in archive(ctx)
    assert ("replaced", fingerprint(OLD)) in archive(ctx)
    assert pending_journals(ctx.home) == []
    assert ctx.state.load("svc").versions == []
    eid1 = expose_id(ctx.manifest.tokens["svc"].expose[0])
    assert ctx.state.load("svc").expose[eid1] == {"recorded": {"fp": fingerprint(OLD)}}
    assert_no_values_in_tok_metadata(ctx)


def test_copy_failure_with_revokes_old_finishes_and_resume_completes(ctx, tmp_path):
    spec = ctx.manifest.tokens["svc"]
    revokes = effective_revokes_old(spec, "rotate", True)
    assert revokes is True
    (tmp_path / "fail1").write_text("")
    eid = expose_id(spec.expose[0])
    with pytest.raises(RotationIncomplete) as exc:
        run_set(ctx, NEW, source="rotate", revokes_old=revokes)
    assert exc.value.remaining == [eid]
    assert (tmp_path / "copy1.txt.log").read_text().count("apply") == 3
    assert active(ctx) == NEW
    assert pending_journals(ctx.home) == ["svc"]
    assert json.loads(ctx.home.journal_file("svc").read_text())["step"] == "copies"
    # The lock was released: an abort is refused for the right reason, not RotationLocked.
    with pytest.raises(RotationStopped) as stop:
        Rotation(Ctx.load(), lambda m: True).abort("svc")
    assert stop.value.reason == "cannot abort: provider revoked old token"
    # A fresh run is refused while the journal is pending.
    with pytest.raises(RotationLocked, match="pending rotation, use --resume/--abort"):
        run_set(ctx, "OTHERVALUE0123456789")
    (tmp_path / "fail1").unlink()
    report = Rotation(Ctx.load(), lambda m: True).resume("svc")
    assert (tmp_path / "copy1.txt").read_text() == NEW
    assert pending_journals(ctx.home) == []
    assert report.new_fingerprint == fingerprint(NEW) and report.copies == {eid: "ok"}
    finals = [r["result"] for r in ctx.audit.read("svc") if r["action"] == "rotate"]
    assert finals == ["incomplete", "ok"]


def test_concurrent_rotation_is_refused(ctx):
    with get_system().file_lock(ctx.home.lock_file("svc"), blocking=False):
        with pytest.raises(RotationLocked):
            run_set(ctx, NEW)
    assert active(ctx) == OLD


def test_drift_in_copy_stops_before_activation_unless_force(ctx, tmp_path):
    (tmp_path / "drift1").write_text("")
    obtained = []
    with pytest.raises(RotationStopped) as exc:
        Rotation(ctx, lambda m: True).run(
            "svc", source="set", obtain=lambda: obtained.append(1) or NEW, revokes_old=False,
            opts=RotationOptions())
    assert exc.value.reason == "drift"
    assert exc.value.details and "copyx" in exc.value.details[0]
    assert obtained == []  # stopped before the candidate was obtained
    assert active(ctx) == OLD and (tmp_path / "copy1.txt").read_text() == OLD
    assert archive(ctx) == [] and pending_journals(ctx.home) == []
    run_set(ctx, NEW, force=True)
    assert active(ctx) == NEW and (tmp_path / "copy1.txt").read_text() == NEW
    assert "force=1" in (tmp_path / "copy1.txt.log").read_text()


def test_set_and_restore_never_revoke(ctx):
    spec = ctx.manifest.tokens["svc"]
    assert effective_revokes_old(spec, "set", True) is False
    assert effective_revokes_old(spec, "restore", True) is False
    assert effective_revokes_old(spec, "rotate", None) is True
    assert effective_revokes_old(spec, "rotate", False) is False


def test_manifest_revokes_old_overrides_plugin(tok_home, tmp_path):
    ctx = _make_ctx(tok_home, tmp_path, extra='\n[tokens.svc.rotate]\nplugin = "manual"\nrevokes_old = false\n')
    spec = ctx.manifest.tokens["svc"]
    assert effective_revokes_old(spec, "rotate", True) is False


def test_restore_displaced_reason_is_restored_from(ctx, tmp_path):
    run_set(ctx, NEW)
    old_entry = ctx.storage.versions("svc")[0]
    assert old_entry.fingerprint == fingerprint(OLD)
    report = Rotation(ctx, lambda m: True).run(
        "svc", source="restore", obtain=lambda: ctx.storage.read_version("svc", old_entry.id),
        revokes_old=False, opts=RotationOptions(), restore_ref=old_entry.id)
    assert active(ctx) == OLD and (tmp_path / "copy1.txt").read_text() == OLD
    newest = ctx.storage.versions("svc")[0]
    assert newest.reason == "restored-from" and newest.fingerprint == fingerprint(NEW)
    assert ctx.state.load("svc").current_version()["source"] == f"restore:{old_entry.id}"
    assert report.new_fingerprint == fingerprint(OLD)
    assert [r for r in ctx.audit.read("svc") if r["action"] == "restore"]


def test_expires_option_goes_to_state(ctx):
    from datetime import date
    run_set(ctx, NEW, expires=date(2027, 1, 2))
    v = ctx.state.load("svc").current_version()
    assert v["expires"] == "2027-01-02" and v["expires_source"] == "manual"


def _tree(root):
    return {str(p.relative_to(root)): (p.read_bytes() if p.is_file() else None)
            for p in sorted(root.rglob("*"))}


def test_dry_run_writes_nothing(ctx, tmp_path):
    before = _tree(ctx.home.root)
    copy_before = (tmp_path / "copy1.txt").read_text()
    obtained = []
    report = Rotation(ctx, lambda m: True).run(
        "svc", source="set", obtain=lambda: obtained.append(1) or NEW, revokes_old=False,
        opts=RotationOptions(dry_run=True))
    assert _tree(ctx.home.root) == before
    assert (tmp_path / "copy1.txt").read_text() == copy_before
    assert obtained == []
    eid = expose_id(ctx.manifest.tokens["svc"].expose[0])
    assert eid in report.copies and "apply" in report.copies[eid]
    assert report.warnings  # the plan of steps


def test_report_lists_manual_places_and_restart_hint(tok_home, tmp_path):
    extra = ('\n[[tokens.svc.expose]]\nplugin = "manual-note"\nwhere = "CI settings page"\n'
             '\n[[tokens.svc.expose]]\nplugin = "env-file"\nvar = "SVC_TOKEN"\n')
    ctx = _make_ctx(tok_home, tmp_path, extra=extra)
    make_plugin(tok_home, "expose", "manual-note", """echo '{"kind": "manual"}'""")
    make_plugin(tok_home, "expose", "env-file", """echo '{"kind": "live"}'""")
    report = run_set(ctx, NEW)
    assert report.manual == ["CI settings page"]
    assert report.restart_hint is True


def test_expose_kind_falls_back_to_manual_and_caches(tok_home, tmp_path):
    ctx = _make_ctx(tok_home, tmp_path)
    counter = tmp_path / "describe.count"
    make_plugin(tok_home, "expose", "junk", f'echo x >> "{counter}"; echo "not json"')
    assert ctx.expose_kind(PluginRef("junk", {})) == "unknown"
    assert ctx.expose_kind(PluginRef("junk", {})) == "unknown"
    assert counter.read_text().count("x") == 1
    assert ctx.expose_kind(PluginRef("does-not-exist", {})) == "unknown"
    make_plugin(tok_home, "expose", "odd", """echo '{"kind": "weird"}'""")
    make_plugin(tok_home, "expose", "man", """echo '{"kind": "manual"}'""")
    assert ctx.expose_kind(PluginRef("odd", {})) == "unknown"
    assert ctx.expose_kind(PluginRef("man", {})) == "manual"
    assert ctx.expose_kind(ctx.manifest.tokens["svc"].expose[0]) == "copy"


def test_missing_active_value_is_refused(ctx):
    from tokward.storage import TokenMissing
    ctx.home.token_file("svc").unlink()
    with pytest.raises(TokenMissing):
        run_set(ctx, NEW)
    assert pending_journals(ctx.home) == []


# ---- crash recovery (direct, without the CLI) ---------------------------------------------


class Crash(Exception):
    pass


def _crash_at(monkeypatch, step, seen=None):
    def fake(s):
        if seen is not None:
            seen.append(s)
        if s == step:
            raise Crash(s)
    monkeypatch.setattr(rotation, "_crash_point", fake)


STEPS = ["locked", "staged", "verified", "activated", "copies", "done"]


def test_journal_never_contains_a_value(ctx, monkeypatch):
    snapshots = []

    def spy(step):
        snapshots.append(ctx.home.journal_file("svc").read_text())
    monkeypatch.setattr(rotation, "_crash_point", spy)
    run_set(ctx, NEW)
    assert len(snapshots) == len(STEPS)
    for text in snapshots:
        assert OLD not in text and NEW not in text
        j = json.loads(text)
        assert set(j) == {"name", "source", "revokes_old", "step", "restore_ref", "old_fingerprint",
                          "new_fingerprint", "displaced_id", "copies_done", "started",
                          "force", "yes", "expires", "rolling_back"}
    assert [json.loads(t)["step"] for t in snapshots] == STEPS


@pytest.mark.parametrize("step", STEPS)
def test_direct_crash_then_resume(ctx, tmp_path, monkeypatch, step):
    _crash_at(monkeypatch, step)
    with pytest.raises(Crash):
        run_set(ctx, NEW)
    assert pending_journals(ctx.home) == ["svc"]
    assert_no_values_in_tok_metadata(ctx)
    vals = all_values_on_disk(ctx)
    assert OLD in vals and (step == "locked" or NEW in vals)
    monkeypatch.setattr(rotation, "_crash_point", lambda s: None)
    fresh = Rotation(Ctx.load(), lambda m: True)
    if step == "locked":  # crashed before the candidate was obtained: nothing to resume
        with pytest.raises(RotationStopped):
            fresh.resume("svc")
        assert active(ctx) == OLD
    else:
        report = fresh.resume("svc")
        assert active(ctx) == NEW and report.new_fingerprint == fingerprint(NEW)
        assert (tmp_path / "copy1.txt").read_text() == NEW
        assert ("replaced", fingerprint(OLD)) in archive(ctx)
        assert ctx.state.load("svc").current_version()["fingerprint"] == fingerprint(NEW)
        assert [v["fingerprint"] for v in ctx.state.load("svc").versions].count(fingerprint(NEW)) == 1
    assert pending_journals(ctx.home) == []
    assert not ctx.home.staging_file("svc").exists()


@pytest.mark.parametrize("step", STEPS)
def test_direct_crash_then_abort(ctx, tmp_path, monkeypatch, step):
    _crash_at(monkeypatch, step)
    with pytest.raises(Crash):
        run_set(ctx, NEW)
    monkeypatch.setattr(rotation, "_crash_point", lambda s: None)
    Rotation(Ctx.load(), lambda m: True).abort("svc")
    assert active(ctx) == OLD
    assert (tmp_path / "copy1.txt").read_text() == OLD
    if step != "locked":
        assert ("rejected", fingerprint(NEW)) in archive(ctx)
    assert pending_journals(ctx.home) == []
    assert not ctx.home.staging_file("svc").exists()
    assert fingerprint(NEW) not in [v["fingerprint"] for v in ctx.state.load("svc").versions]
    assert OLD in all_values_on_disk(ctx)


def _crash_inside_promote(ctx, monkeypatch):
    """Simulate a crash after promote archived the active file but before it moved staging."""
    storage = ctx.storage

    def half_promote(name, displaced_reason="replaced"):
        storage._move_to_archive(name, ctx.home.token_file(name), displaced_reason)
        raise Crash("promote")
    monkeypatch.setattr(storage, "promote", half_promote)


def test_crash_inside_promote_then_resume(ctx, tmp_path, monkeypatch):
    _crash_inside_promote(ctx, monkeypatch)
    with pytest.raises(Crash):
        run_set(ctx, NEW)
    assert not ctx.home.token_file("svc").exists()
    assert {OLD, NEW} <= all_values_on_disk(ctx)
    Rotation(Ctx.load(), lambda m: True).resume("svc")
    assert active(ctx) == NEW and (tmp_path / "copy1.txt").read_text() == NEW
    assert ("replaced", fingerprint(OLD)) in archive(ctx)


def test_crash_inside_promote_then_abort(ctx, monkeypatch):
    _crash_inside_promote(ctx, monkeypatch)
    with pytest.raises(Crash):
        run_set(ctx, NEW)
    Rotation(Ctx.load(), lambda m: True).abort("svc")
    assert active(ctx) == OLD and ("rejected", fingerprint(NEW)) in archive(ctx)
    assert pending_journals(ctx.home) == []


def test_crash_after_copy_applied_but_not_recorded_then_abort(ctx2, tmp_path, monkeypatch):
    ctx = ctx2

    real = Rotation._mark_copy_done

    def boom(self, name, j, eid):
        raise Crash("mark")
    monkeypatch.setattr(Rotation, "_mark_copy_done", boom)
    with pytest.raises(Crash):
        run_set(ctx, NEW)
    assert (tmp_path / "copy1.txt").read_text() == NEW  # applied, but not in copies_done
    monkeypatch.setattr(Rotation, "_mark_copy_done", real)
    Rotation(Ctx.load(), lambda m: True).abort("svc")
    assert active(ctx) == OLD
    assert (tmp_path / "copy1.txt").read_text() == OLD  # the in-flight copy was restored too


def test_crash_during_rollback_then_resume_finishes_rollback(ctx2, tmp_path, monkeypatch):
    ctx = ctx2
    (tmp_path / "fail2").write_text("")

    real = Rotation._reapply_old

    def boom(self, *a, **kw):
        raise Crash("reapply")
    monkeypatch.setattr(Rotation, "_reapply_old", boom)
    with pytest.raises(Crash):
        run_set(ctx, NEW)
    assert active(ctx) == OLD  # rollback restored the active value before crashing
    assert {OLD, NEW} <= all_values_on_disk(ctx)
    monkeypatch.setattr(Rotation, "_reapply_old", real)
    (tmp_path / "fail2").unlink()
    with pytest.raises(RotationStopped) as exc:
        Rotation(Ctx.load(), lambda m: True).resume("svc")
    assert exc.value.reason == "rolled-back"
    assert active(ctx) == OLD and (tmp_path / "copy1.txt").read_text() == OLD
    assert pending_journals(ctx.home) == []


def test_resume_without_journal_raises(ctx):
    with pytest.raises(rotation.NoPendingRotation):
        Rotation(ctx, lambda m: True).resume("svc")


def test_crash_point_exits_with_99_only_for_matching_step(tmp_path):
    code = ("import os, sys\nos.environ['TOK_TEST_CRASH_AFTER'] = 'staged'\n"
            "from tokward import rotation\nrotation._crash_point('locked')\n"
            "print('alive', flush=True)\nrotation._crash_point('staged')\nprint('not reached')\n")
    r = subprocess.run([sys.executable, "-c", code], check=False, capture_output=True, text=True,
                       env={**os.environ})
    assert r.returncode == 99 and r.stdout == "alive\n"


@pytest.mark.parametrize("step", ["staged", "verified", "activated"])
def test_crash_between_steps_then_resume(ctx, tmp_path, step):
    env = {**os.environ, "TOK_TEST_CRASH_AFTER": step}
    r = subprocess.run([sys.executable, "-m", "tokward.cli", "set", "svc", "--stdin"],
                       input=NEW + "\n", check=False, capture_output=True, text=True, env=env)
    assert r.returncode == 99
    assert ctx.home.journal_file("svc").exists()
    vals = all_values_on_disk(ctx)
    assert OLD in vals and NEW in vals
    env.pop("TOK_TEST_CRASH_AFTER")
    r = subprocess.run([sys.executable, "-m", "tokward.cli", "set", "svc", "--resume"],
                       check=False, capture_output=True, text=True, env=env,
                       stdin=subprocess.DEVNULL)
    assert r.returncode == 0, r.stderr
    assert active(ctx) == NEW
    assert ("replaced", fingerprint(OLD)) in archive(ctx)
    assert not ctx.home.journal_file("svc").exists()


def test_restore_ref_that_could_be_a_secret_never_reaches_the_journal(ctx):
    with pytest.raises(ValueError):
        Rotation(ctx, lambda m: True).run(
            "svc", source="restore", obtain=lambda: NEW, revokes_old=False,
            opts=RotationOptions(), restore_ref=NEW)
    assert pending_journals(ctx.home) == [] and active(ctx) == OLD
    assert not ctx.home.audit_log.exists() or NEW not in ctx.home.audit_log.read_text()


# ---- fix round 1 ---------------------------------------------------------------------------


def test_forced_revoking_rotation_resumes_with_force(ctx, tmp_path):
    (tmp_path / "drift1").write_text("")  # drifted copy: apply refuses without TOK_FORCE
    (tmp_path / "fail1").write_text("")
    with pytest.raises(RotationIncomplete):
        run_set(ctx, NEW, source="rotate", revokes_old=True, force=True)
    assert json.loads(ctx.home.journal_file("svc").read_text())["force"] is True
    (tmp_path / "fail1").unlink()
    Rotation(Ctx.load(), lambda m: True).resume("svc")
    assert (tmp_path / "copy1.txt").read_text() == NEW
    assert (tmp_path / "copy1.txt.log").read_text().splitlines()[-1].startswith("apply force=1")
    assert pending_journals(ctx.home) == []


def test_expires_and_yes_survive_a_crash_before_activation(ctx, tmp_path, monkeypatch):
    from datetime import date
    _crash_at(monkeypatch, "staged")
    with pytest.raises(Crash):
        run_set(ctx, NEW, expires=date(2027, 3, 4), yes=True)
    monkeypatch.setattr(rotation, "_crash_point", lambda s: None)
    (tmp_path / "mode").write_text("unverifiable")
    asked = []
    with pytest.raises(RotationStopped) as exc:  # journaled --yes answers "no" at resume
        Rotation(Ctx.load(), lambda m: asked.append(m) or True).resume("svc")
    assert exc.value.reason == "unverifiable" and asked == []
    _crash_at(monkeypatch, "staged")
    with pytest.raises(Crash):
        run_set(ctx, NEW, expires=date(2027, 3, 4))
    monkeypatch.setattr(rotation, "_crash_point", lambda s: None)
    (tmp_path / "mode").write_text("valid")
    Rotation(Ctx.load(), lambda m: True).resume("svc")
    v = ctx.state.load("svc").current_version()
    assert v["fingerprint"] == fingerprint(NEW) and v["expires"] == "2027-03-04"


def test_unknown_expose_kind_stops_before_obtain_unless_force(tok_home, tmp_path):
    extra = '\n[[tokens.svc.expose]]\nplugin = "not-installed"\npath = "x"\n'
    ctx = _make_ctx(tok_home, tmp_path, extra=extra)
    obtained = []
    with pytest.raises(RotationStopped) as exc:
        Rotation(ctx, lambda m: True).run(
            "svc", source="set", obtain=lambda: obtained.append(1) or NEW, revokes_old=False,
            opts=RotationOptions())
    assert exc.value.reason == "drift" and obtained == []
    assert any("not-installed" in d and "unknown" in d for d in exc.value.details)
    assert active(ctx) == OLD and pending_journals(ctx.home) == []
    report = run_set(ctx, NEW, force=True)
    assert active(ctx) == NEW
    assert any("not-installed" in w for w in report.warnings)


def test_invalid_value_with_revokes_old_is_archived_raw(ctx):
    from tokward.values import InvalidValue
    raw = "a\nb"
    with pytest.raises(InvalidValue) as exc:
        run_set(ctx, raw, source="rotate", revokes_old=True)
    assert raw not in str(exc.value)
    files = list(ctx.home.archive_dir("svc").glob("*_rejected.tkn"))
    assert [f.read_text() for f in files] == [raw]
    assert active(ctx) == OLD and pending_journals(ctx.home) == []


def test_invalid_value_without_revokes_old_is_not_archived(ctx):
    from tokward.values import InvalidValue
    with pytest.raises(InvalidValue):
        run_set(ctx, "a\nb")
    assert archive(ctx) == []


def test_crash_mid_rollback_before_old_is_restored_never_rolls_forward(ctx2, tmp_path, monkeypatch):
    ctx = ctx2
    (tmp_path / "fail2").write_text("")

    def boom(name, value):
        raise Crash("write_active")
    monkeypatch.setattr(ctx.storage, "write_active", boom)
    with pytest.raises(Crash):
        run_set(ctx, NEW)
    assert active(ctx) == NEW and ("rejected", fingerprint(NEW)) in archive(ctx)
    assert json.loads(ctx.home.journal_file("svc").read_text())["rolling_back"] is True
    (tmp_path / "fail2").unlink()
    with pytest.raises(RotationStopped) as exc:
        Rotation(Ctx.load(), lambda m: True).resume("svc")
    assert exc.value.reason == "rolled-back"
    assert active(ctx) == OLD and (tmp_path / "copy1.txt").read_text() == OLD
    assert (tmp_path / "copy2.txt").read_text() == OLD
    assert pending_journals(ctx.home) == []
    assert ctx.state.load("svc").versions == []


def test_undeterminable_copy_status_stops_revoking_rotation(ctx, tmp_path):
    (tmp_path / "drift1.unknown").write_text("")
    obtained = []
    with pytest.raises(RotationStopped) as exc:
        Rotation(ctx, lambda m: True).run(
            "svc", source="rotate", obtain=lambda: obtained.append(1) or NEW, revokes_old=True,
            opts=RotationOptions())
    assert exc.value.reason == "drift" and obtained == []
    assert active(ctx) == OLD and pending_journals(ctx.home) == []
    report = run_set(ctx, NEW)  # revokes_old=false: only a warning
    assert active(ctx) == NEW
    assert any("could not be determined" in w for w in report.warnings)
    report = run_set(ctx, "THIRDVALUE0123456789", source="rotate", revokes_old=True, force=True)
    assert any("could not be determined" in w for w in report.warnings)


@pytest.mark.parametrize(("raw", "expected"), [("-5", 0.0), ("0.5", 0.5), ("abc", 2.0),
                                               ("inf", 2.0), ("nan", 2.0)])
def test_retry_delay_is_clamped(monkeypatch, raw, expected):
    monkeypatch.setenv("TOK_RETRY_DELAY", raw)
    assert rotation._retry_delay() == expected


# ---- task 11: carried-over safety gaps ------------------------------------------------------


def test_resume_stops_on_unknown_copy_kind_unless_forced(ctx, tmp_path, monkeypatch):
    _crash_at(monkeypatch, "activated")
    with pytest.raises(Crash):
        run_set(ctx, NEW)
    monkeypatch.setattr(rotation, "_crash_point", lambda s: None)
    (tmp_path / "drift1.nodescribe").write_text("")  # describe now fails on a fresh Ctx
    eid = expose_id(ctx.manifest.tokens["svc"].expose[0])
    with pytest.raises(RotationIncomplete) as exc:
        Rotation(Ctx.load(), lambda m: True).resume("svc")
    assert exc.value.remaining == [eid]
    assert eid in str(exc.value)
    assert any("kind unknown" in w for w in exc.value.report.warnings)
    assert pending_journals(ctx.home) == ["svc"]
    assert (tmp_path / "copy1.txt").read_text() == OLD  # not silently left stale as "done"
    (tmp_path / "drift1.nodescribe").unlink()
    Rotation(Ctx.load(), lambda m: True).resume("svc")
    assert (tmp_path / "copy1.txt").read_text() == NEW
    assert pending_journals(ctx.home) == []


def test_resume_with_journal_force_continues_past_unknown_kind(ctx, tmp_path, monkeypatch):
    _crash_at(monkeypatch, "activated")
    with pytest.raises(Crash):
        run_set(ctx, NEW, force=True)
    monkeypatch.setattr(rotation, "_crash_point", lambda s: None)
    (tmp_path / "drift1.nodescribe").write_text("")
    report = Rotation(Ctx.load(), lambda m: True).resume("svc")
    assert active(ctx) == NEW and pending_journals(ctx.home) == []
    assert any("kind unknown" in w for w in report.warnings)


def test_abort_reports_unknown_kind_copy_as_not_reverted(ctx2, tmp_path, monkeypatch):
    ctx = ctx2
    _crash_at(monkeypatch, "copies")
    with pytest.raises(Crash):
        run_set(ctx, NEW)
    monkeypatch.setattr(rotation, "_crash_point", lambda s: None)
    (tmp_path / "drift2.nodescribe").write_text("")
    eid2 = expose_id(ctx.manifest.tokens["svc"].expose[1])
    with pytest.raises(RotationStopped) as exc:
        Rotation(Ctx.load(), lambda m: True).abort("svc")
    assert exc.value.reason == "rolled-back"
    assert any(eid2 in d and "could not be reverted" in d for d in exc.value.details)
    assert active(ctx) == OLD and pending_journals(ctx.home) == []


def test_write_staging_failure_with_revokes_old_archives_the_value(ctx, monkeypatch):
    def full(name, value):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(ctx.storage, "write_staging", full)
    with pytest.raises(RotationStopped) as exc:
        run_set(ctx, NEW, source="rotate", revokes_old=True)
    assert exc.value.reason == "staging-failed"
    assert NEW not in str(exc.value)
    files = list(ctx.home.archive_dir("svc").glob("*_rejected.tkn"))
    assert [f.read_text() for f in files] == [NEW]
    assert active(ctx) == OLD and pending_journals(ctx.home) == []
    assert_no_values_in_tok_metadata(ctx)


def test_write_staging_and_archive_failure_keeps_journal(ctx, monkeypatch):
    def full(*args):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(ctx.storage, "write_staging", full)
    monkeypatch.setattr(ctx.storage, "archive_value", full)
    with pytest.raises(rotation.ValueNotSaved) as exc:
        run_set(ctx, NEW, source="rotate", revokes_old=True)
    assert NEW not in str(exc.value)
    assert "re-obtain" in str(exc.value) or "provider" in str(exc.value)
    assert pending_journals(ctx.home) == ["svc"]
    assert active(ctx) == OLD
    assert_no_values_in_tok_metadata(ctx)


def test_write_staging_failure_without_revokes_old_drops_journal(ctx, monkeypatch):
    def full(name, value):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(ctx.storage, "write_staging", full)
    with pytest.raises(OSError):
        run_set(ctx, NEW)
    assert archive(ctx) == [] and pending_journals(ctx.home) == []


def test_second_interrupt_during_rescue_archive_keeps_journal(ctx, monkeypatch):
    def full(name, value):
        raise OSError(28, "No space left on device")

    def interrupted(*args):
        raise KeyboardInterrupt
    monkeypatch.setattr(ctx.storage, "write_staging", full)
    monkeypatch.setattr(ctx.storage, "archive_value", interrupted)
    with pytest.raises(rotation.ValueNotSaved) as exc:
        run_set(ctx, NEW, source="rotate", revokes_old=True)
    assert "re-obtain" in str(exc.value) and NEW not in str(exc.value)
    assert pending_journals(ctx.home) == ["svc"]


def _kind_ctx(tok_home, kind, value):
    tok_home.manifest.write_text(f'[tokens.svc]\nkind = "{kind}"\n')
    tok_home.token_file("svc").write_text(value)
    return Ctx.load()


def test_candidate_is_normalized_for_the_kind(tok_home):
    ctx = _kind_ctx(tok_home, "password", "old pw")
    run_set(ctx, "  new pw  \n", yes=True)
    assert active(ctx) == "  new pw  "


def test_refused_ssh_key_candidate_is_archived_without_revokes_old(tok_home):
    from tokward.values import InvalidValue
    ctx = _kind_ctx(tok_home, "ssh-key", "-----BEGIN OPENSSH PRIVATE KEY-----\nx\n")
    with pytest.raises(InvalidValue):
        run_set(ctx, "GARBAGE\n", yes=True)
    assert archive(ctx) == [("rejected", fingerprint("GARBAGE\n"))]
    assert pending_journals(ctx.home) == []
