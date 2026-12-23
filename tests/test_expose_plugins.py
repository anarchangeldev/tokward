"""Built-in expose plugins template, file-ref and manual-note, through tokward.expose."""

import stat

import pytest

from tokward import expose
from tokward.context import Ctx
from tokward.manifest import PluginRef, expose_id
from tokward.values import fingerprint

V = "TEMPLATEVALUE_0123456789"
V2 = "TEMPLATEVALUE_second_987"


def _backups(home):
    """Backup copies of foreign files (not the .intent hash files next to them)."""
    d = home.backups_dir / "svc"
    return sorted(p for p in d.iterdir() if p.suffix != ".intent") if d.is_dir() else []


def _ctx(tok_home, exposes: str, value: str = V) -> Ctx:
    tok_home.manifest.write_text("[tokens.svc]\n\n" + exposes)
    tok_home.token_file("svc").write_text(value)
    tok_home.token_file("svc").chmod(0o600)
    return Ctx.load()


def _template_ctx(tok_home, target, source="svc.conf.tmpl"):
    (tok_home.templates_dir / "svc.conf.tmpl").write_text("user = me\ntoken = {{ token }}\n")
    return _ctx(tok_home, f'[[tokens.svc.expose]]\nplugin = "template"\n'
                          f'target = "{target}"\nsource = "{source}"\n')


def _states(ctx):
    return [res.data["state"] for _, res in expose.status(ctx, "svc")]


def test_template_apply_backup_mode_and_status_states(tok_home, tmp_path):
    target = tmp_path / "svc.conf"
    target.write_text("hand written\n")
    target.chmod(0o640)
    ctx = _template_ctx(tok_home, target)
    eid = expose_id(ctx.manifest.tokens["svc"].expose[0])

    results = expose.apply(ctx, "svc")
    assert results[eid].ok, results[eid].data
    assert target.read_text() == f"user = me\ntoken = {V}\n"
    assert stat.S_IMODE(target.stat().st_mode) == 0o640
    backups = list(_backups(tok_home))
    assert len(backups) == 1 and backups[0].name.endswith("_svc.conf")
    assert backups[0].read_text() == "hand written\n"
    assert stat.S_IMODE(backups[0].stat().st_mode) == 0o600
    recorded = ctx.state.load("svc").expose[eid]["recorded"]
    assert set(recorded) == {"hash", "fingerprint"} and recorded["fingerprint"] == fingerprint(V)
    assert V not in str(recorded)
    assert _states(ctx) == ["ok"]

    ctx.storage.write_active("svc", V2)  # a newer active version: the copy is stale
    assert _states(ctx) == ["stale"]

    target.write_text(target.read_text() + "# edited by hand\n")
    assert _states(ctx) == ["drift"]
    res = expose.apply(ctx, "svc")[eid]
    assert res.exit_code == 1 and res.data["state"] == "drift"
    assert "edited by hand" in target.read_text()

    res = expose.apply(ctx, "svc", force=True)[eid]  # TOK_FORCE=1
    assert res.ok, res.data
    assert target.read_text() == f"user = me\ntoken = {V2}\n"
    assert len(list(_backups(tok_home))) == 2  # one per write; never deleted
    assert _states(ctx) == ["ok"]


def test_template_new_target_is_0600_and_tilde_expands(tok_home, tmp_path):
    ctx = _template_ctx(tok_home, "~/conf/svc.conf")
    (tmp_path / "home" / "conf").mkdir()
    eid = expose_id(ctx.manifest.tokens["svc"].expose[0])
    assert expose.apply(ctx, "svc")[eid].ok
    target = tmp_path / "home" / "conf" / "svc.conf"
    assert target.read_text().endswith(f"token = {V}\n")
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert _backups(tok_home) == []


def test_template_missing_target_is_missing_and_remove_keeps_file(tok_home, tmp_path):
    target = tmp_path / "svc.conf"
    ctx = _template_ctx(tok_home, target)
    assert _states(ctx) == ["missing"]
    expose.apply(ctx, "svc")
    ref = ctx.manifest.tokens["svc"].expose[0]
    res = ctx.runner.run("expose", ref, "remove", token="svc")
    assert res.ok and res.data["state"] == "ok"
    assert target.exists()


def test_template_missing_source_names_the_file(tok_home, tmp_path):
    ctx = _ctx(tok_home, f'[[tokens.svc.expose]]\nplugin = "template"\n'
                         f'target = "{tmp_path / "x.conf"}"\nsource = "nope.tmpl"\n')
    res = next(iter(expose.apply(ctx, "svc").values()))
    assert res.exit_code == 1
    assert "nope.tmpl" in res.message
    assert not (tmp_path / "x.conf").exists()


def test_template_source_outside_templates_is_refused(tok_home, tmp_path):
    ctx = _ctx(tok_home, f'[[tokens.svc.expose]]\nplugin = "template"\n'
                         f'target = "{tmp_path / "x.conf"}"\nsource = "../tokens.toml"\n')
    res = next(iter(expose.apply(ctx, "svc").values()))
    assert not res.ok and not (tmp_path / "x.conf").exists()


def test_file_ref_ok_and_missing(tok_home, tmp_path):
    script = tmp_path / "deploy.sh"
    binary = tmp_path / "app.bin"
    plain = tmp_path / "unrelated.txt"
    ctx = _ctx(tok_home, "".join(
        f'[[tokens.svc.expose]]\nplugin = "file-ref"\npath = "{p}"\nnote = "reads it"\n\n'
        for p in (script, binary, plain)))
    assert _states(ctx) == ["missing", "missing", "missing"]
    script.write_text(f'TOKEN=$(cat "{tok_home.token_file("svc")}")\n')
    binary.write_bytes(b"\x00\x01binary")
    plain.write_text("nothing to see\n")
    results = expose.status(ctx, "svc")
    assert [r.data["state"] for _, r in results] == ["ok", "ok", "missing"]
    assert "does not mention" in results[2][1].message
    for ref in ctx.manifest.tokens["svc"].expose:
        assert ctx.expose_kind(ref, "svc") == "live"
    script.write_text("uses svc somewhere\n")  # the token name is enough
    assert _states(ctx)[0] == "ok"


def test_file_ref_name_is_a_whole_word(tok_home, tmp_path):
    script = tmp_path / "other.sh"
    ctx = _ctx(tok_home, f'[[tokens.svc.expose]]\nplugin = "file-ref"\npath = "{script}"\n')
    script.write_text("uses svc-other only\n")
    assert _states(ctx) == ["missing"]
    script.write_text(f'cat "{tok_home.token_file("svc")}"\n')  # the .tkn path still counts
    assert _states(ctx) == ["ok"]


def test_manual_note_unknown_until_confirmed(tok_home, monkeypatch):
    ctx = _ctx(tok_home, '[[tokens.svc.expose]]\nplugin = "manual-note"\nwhere = "CI settings"\n')
    ref = ctx.manifest.tokens["svc"].expose[0]
    eid = expose_id(ref)
    assert ctx.expose_kind(ref, "svc") == "manual"
    assert _states(ctx) == ["unknown"]
    res = expose.apply(ctx, "svc")[eid]
    assert res.ok and res.data["state"] == "unknown"  # apply cannot reach a manual place

    monkeypatch.setenv("TOK_ACTOR", "tester")
    confirmed = expose.confirm(ctx, "svc", None)
    assert [r.ok for _, r in confirmed] == [True]
    recorded = ctx.state.load("svc").expose[eid]["recorded"]
    assert recorded["fingerprint"] == fingerprint(V) and recorded["by"] == "tester"
    assert recorded["at"].endswith("Z")
    assert _states(ctx) == ["ok"]
    assert "CI settings" in expose.status(ctx, "svc")[0][1].message

    ctx.storage.write_active("svc", V2)
    assert _states(ctx) == ["unknown"]


def test_only_copies_receive_the_value(tok_home, tmp_path):
    from fakeplugins import make_plugin
    seen = tmp_path / "stdin"
    body = (f'case "$1" in describe) echo "{{\\"kind\\": \\"$TOK_ARG_KIND\\"}}" ;; '
            f'apply) cat >> "{seen}"; echo "|$TOK_ARG_KIND" >> "{seen}"; echo \'{{"state": "ok"}}\' ;; '
            'esac')
    make_plugin(tok_home, "expose", "spy", body)
    ctx = _ctx(tok_home, "".join(f'[[tokens.svc.expose]]\nplugin = "spy"\nkind = "{k}"\n\n'
                                 for k in ("live", "copy", "manual")))
    expose.apply(ctx, "svc")
    assert seen.read_text().splitlines() == ["|live", f"{V}|copy", "|manual"]


def test_remove_runs_plugin_then_drops_manifest_entry_and_recorded(tok_home):
    tok_home.manifest.write_text('# keep me\n[tokens.svc]\n\n[[tokens.svc.expose]]\n'
                                 'plugin = "manual-note"\nwhere = "CI"\n')
    tok_home.token_file("svc").write_text(V)
    ctx = Ctx.load()
    eid = expose_id(ctx.manifest.tokens["svc"].expose[0])
    expose.confirm(ctx, "svc", 0)
    assert eid in ctx.state.load("svc").expose
    removed, res = expose.remove(ctx, "svc", 0)
    assert removed.plugin == "manual-note" and res.ok
    assert ctx.manifest.tokens["svc"].expose == []
    assert eid not in ctx.state.load("svc").expose
    assert tok_home.manifest.read_text().startswith("# keep me\n")


def test_apply_refuses_while_rotation_is_pending(tok_home):
    ctx = _ctx(tok_home, '[[tokens.svc.expose]]\nplugin = "manual-note"\nwhere = "CI"\n')
    tok_home.journal_file("svc").write_text("{}")
    with pytest.raises(expose.ExposeError, match="rotation"):
        expose.apply(ctx, "svc")


def test_status_with_missing_token_file_does_not_crash(tok_home, tmp_path):
    ctx = _ctx(tok_home, '[[tokens.svc.expose]]\nplugin = "manual-note"\nwhere = "CI"\n')
    tok_home.token_file("svc").unlink()
    assert _states(ctx) == ["unknown"]


def test_unknown_plugin_status_is_unknown(tok_home):
    ctx = _ctx(tok_home, '[[tokens.svc.expose]]\nplugin = "not-installed"\n')
    [(ref, res)] = expose.status(ctx, "svc")
    assert isinstance(ref, PluginRef) and res.data["state"] == "unknown"


# ---- fix round 1 -----------------------------------------------------------------------------


def _render(value):
    return f"user = me\ntoken = {value}\n"


def test_template_symlinked_target_stays_a_symlink(tok_home, tmp_path):
    real_dir = tmp_path / "elsewhere"
    real_dir.mkdir()
    real = real_dir / "real.conf"
    real.write_text("hand written\n")
    real.chmod(0o640)
    link = tmp_path / "link.conf"
    link.symlink_to(real)
    ctx = _template_ctx(tok_home, link)
    eid = expose_id(ctx.manifest.tokens["svc"].expose[0])
    assert expose.apply(ctx, "svc")[eid].ok
    assert link.is_symlink() and link.resolve() == real.resolve()
    assert real.read_text() == _render(V)
    assert stat.S_IMODE(real.stat().st_mode) == 0o640
    [backup] = _backups(tok_home)
    assert backup.name.endswith("_real.conf") and backup.read_text() == "hand written\n"
    assert _states(ctx) == ["ok"]
    real.write_text("edited\n")
    assert _states(ctx) == ["drift"]  # status reads through the link too


def test_template_apply_over_unrecorded_identical_render_is_ok(tok_home, tmp_path):
    """Crash after the atomic replace, before the recorded hash was stored."""
    target = tmp_path / "svc.conf"
    ctx = _template_ctx(tok_home, target)
    eid = expose_id(ctx.manifest.tokens["svc"].expose[0])
    expose.apply(ctx, "svc")  # recorded = render(V)
    stale_recorded = ctx.state.load("svc").expose[eid]["recorded"]
    target.write_text(_render(V2))  # what the interrupted apply of V2 wrote
    res = expose.apply(ctx, "svc", value_override=V2)[eid]
    assert res.exit_code == 0, res.data
    rec = ctx.state.load("svc").expose[eid]["recorded"]
    assert rec["hash"] != stale_recorded["hash"] and rec["fingerprint"] == fingerprint(V2)
    assert target.read_text() == _render(V2)
    assert _backups(tok_home) == []  # nothing was written


def test_template_unrecorded_target_is_drift_for_status_but_first_apply_works(tok_home, tmp_path):
    target = tmp_path / "svc.conf"
    target.write_text("foreign\n")
    ctx = _template_ctx(tok_home, target)
    [(_, res)] = expose.status(ctx, "svc")
    assert res.data["state"] == "drift" and res.data["reason"] == "unrecorded"
    assert "never wrote" in res.message
    assert next(iter(expose.apply(ctx, "svc").values())).ok  # plan: first apply needs no force
    assert _states(ctx) == ["ok"]


def test_template_status_missing_source_names_the_template(tok_home, tmp_path):
    target = tmp_path / "svc.conf"
    ctx = _template_ctx(tok_home, target)
    expose.apply(ctx, "svc")
    (tok_home.templates_dir / "svc.conf.tmpl").unlink()
    [(_, res)] = expose.status(ctx, "svc")
    assert res.data["state"] == "missing" and "svc.conf.tmpl" in res.message


# ---- rotation over a template copy -----------------------------------------------------------


class Crash(Exception):
    pass


def _rotation_ctx(tok_home, target):
    ctx = _template_ctx(tok_home, target)
    expose.apply(ctx, "svc")  # target = render(V), recorded
    return ctx


def _rot(ctx, value=V2, **opts):
    from tokward.rotation import Rotation, RotationOptions
    return Rotation(ctx, lambda m: True).run("svc", source="set", obtain=lambda: value,
                                             revokes_old=False,
                                             opts=RotationOptions(yes=True, **opts))


def _crash_before_recorded(monkeypatch):
    def boom(*args, **kwargs):
        raise Crash("after replace, before store_recorded")
    monkeypatch.setattr(expose, "store_recorded", boom)


def test_crash_after_template_write_before_recorded_then_resume(tok_home, tmp_path, monkeypatch):
    from tokward.rotation import Rotation, pending_journals
    target = tmp_path / "svc.conf"
    ctx = _rotation_ctx(tok_home, target)
    eid = expose_id(ctx.manifest.tokens["svc"].expose[0])
    with monkeypatch.context() as m:
        _crash_before_recorded(m)
        with pytest.raises(Crash):
            _rot(ctx)
    assert target.read_text() == _render(V2)
    assert ctx.state.load("svc").expose[eid]["recorded"]["fingerprint"] == fingerprint(V)
    assert pending_journals(tok_home) == ["svc"]
    Rotation(Ctx.load(), lambda m: True).resume("svc")
    assert pending_journals(tok_home) == []
    assert target.read_text() == _render(V2)
    assert ctx.state.load("svc").expose[eid]["recorded"]["fingerprint"] == fingerprint(V2)
    assert _states(Ctx.load()) == ["ok"]


def test_crash_after_template_write_before_recorded_then_abort(tok_home, tmp_path, monkeypatch):
    from tokward.rotation import Rotation, pending_journals
    target = tmp_path / "svc.conf"
    ctx = _rotation_ctx(tok_home, target)
    eid = expose_id(ctx.manifest.tokens["svc"].expose[0])
    with monkeypatch.context() as m:
        _crash_before_recorded(m)
        with pytest.raises(Crash):
            _rot(ctx)
    Rotation(Ctx.load(), lambda m: True).abort("svc")  # raises if a copy was not restored
    assert pending_journals(tok_home) == []
    assert tok_home.token_file("svc").read_text() == V
    assert target.read_text() == _render(V)
    assert ctx.state.load("svc").expose[eid]["recorded"]["fingerprint"] == fingerprint(V)
    assert _states(Ctx.load()) == ["ok"]


def test_user_edit_after_completed_apply_is_still_drift(tok_home, tmp_path):
    """The interrupted-write rule must not hide real drift after a normal rotation."""
    target = tmp_path / "svc.conf"
    ctx = _rotation_ctx(tok_home, target)
    _rot(ctx)
    ctx = Ctx.load()
    target.write_text(target.read_text() + "# mine\n")
    assert _states(ctx) == ["drift"]
    res = next(iter(expose.apply(ctx, "svc").values()))
    assert res.exit_code == 1 and res.data["state"] == "drift"


def test_preflight_stops_on_unrecorded_template_target_unless_forced(tok_home, tmp_path):
    from tokward.rotation import RotationStopped
    target = tmp_path / "svc.conf"
    target.write_text("foreign\n")
    ctx = _template_ctx(tok_home, target)  # hand-added expose, never applied
    with pytest.raises(RotationStopped) as exc:
        _rot(ctx)
    assert exc.value.reason == "drift" and "never wrote" in " ".join(exc.value.details)
    assert target.read_text() == "foreign\n"
    _rot(Ctx.load(), force=True)
    assert target.read_text() == _render(V2)
    assert any(_backups(tok_home))


def test_preflight_stops_when_template_source_is_missing(tok_home, tmp_path):
    from tokward.rotation import RotationStopped
    target = tmp_path / "svc.conf"
    ctx = _rotation_ctx(tok_home, target)
    (tok_home.templates_dir / "svc.conf.tmpl").unlink()
    obtained = []
    with pytest.raises(RotationStopped) as exc:
        from tokward.rotation import Rotation, RotationOptions
        Rotation(ctx, lambda m: True).run("svc", source="set",
                                          obtain=lambda: obtained.append(1) or V2,
                                          revokes_old=False, opts=RotationOptions(yes=True))
    assert exc.value.reason == "drift" and obtained == []
    assert "svc.conf.tmpl" in " ".join(exc.value.details)


# ---- fix round 2: intent records -------------------------------------------------------------


def test_failed_write_after_backup_then_hand_edit_is_drift(tok_home, tmp_path):
    folder = tmp_path / "conf"
    folder.mkdir()
    target = folder / "svc.conf"
    ctx = _template_ctx(tok_home, target)
    eid = expose_id(ctx.manifest.tokens["svc"].expose[0])
    assert expose.apply(ctx, "svc")[eid].ok
    folder.chmod(0o555)  # the backup succeeds (TOK_HOME), the atomic replace cannot
    try:
        res = expose.apply(ctx, "svc", value_override=V2)[eid]
        assert not res.ok and "cannot write" in res.message
        assert len(_backups(tok_home)) == 1  # the backup was taken before the failed write
        assert target.read_text() == _render(V)
        target.write_text(_render(V) + "# edited by hand\n")  # the file itself is writable
        assert _states(ctx) == ["drift"]
        res = expose.apply(ctx, "svc", value_override=V2)[eid]
        assert res.exit_code == 1 and res.data["state"] == "drift"
        assert "edited by hand" in target.read_text()
    finally:
        folder.chmod(0o755)


def test_same_basename_targets_are_classified_independently(tok_home, tmp_path, monkeypatch):
    (tok_home.templates_dir / "svc.conf.tmpl").write_text("user = me\ntoken = {{ token }}\n")
    a, b = tmp_path / "a" / "svc.conf", tmp_path / "b" / "svc.conf"
    for t in (a, b):
        t.parent.mkdir()
        t.write_text("hand written\n")
    ctx = _ctx(tok_home, "".join(f'[[tokens.svc.expose]]\nplugin = "template"\ntarget = "{t}"\n'
                                 'source = "svc.conf.tmpl"\n\n' for t in (a, b)))
    assert all(r.ok for r in expose.apply(ctx, "svc").values())
    backups = _backups(tok_home)
    assert len(backups) == 2 and len({p.name for p in backups}) == 2
    assert all(p.read_text() == "hand written\n" for p in backups)

    def boom(*args, **kwargs):
        raise RuntimeError("crash before store_recorded")
    with monkeypatch.context() as m:  # an unrecorded tok write to a only
        m.setattr(expose, "store_recorded", boom)
        with pytest.raises(RuntimeError):
            expose.apply(ctx, "svc", 0, value_override=V2)
    assert a.read_text() == _render(V2)
    b.write_text(_render(V) + "# edited by hand\n")
    assert _states(ctx) == ["stale", "drift"]
    assert len(_backups(tok_home)) == 3


def _web_login_ctx(tok_home, url="https://login.*.example.com/login"):
    return _ctx(tok_home, f'[[tokens.svc.expose]]\nplugin = "web-login"\nurl = "{url}"\n')


def test_web_login_describe_is_live(tok_home):
    ctx = _web_login_ctx(tok_home)
    assert ctx.expose_kind(ctx.manifest.tokens["svc"].expose[0], "svc") == "live"


def test_web_login_status_ok(tok_home):
    ctx = _web_login_ctx(tok_home)
    assert _states(ctx) == ["ok"]
    eid = expose_id(ctx.manifest.tokens["svc"].expose[0])
    assert expose.apply(ctx, "svc")[eid].ok


def test_web_login_status_bad_pattern_unknown(tok_home):
    ctx = _web_login_ctx(tok_home, url="https://*.com")
    [(_, res)] = expose.status(ctx, "svc")
    assert res.data["state"] == "unknown"
    assert "last two labels" in res.data["message"]
