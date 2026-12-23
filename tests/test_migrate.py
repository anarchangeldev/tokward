"""Migration from the old flat layout (~/.config/tokens) to layout C (task 16)."""

import hashlib
import os
import stat
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tokward import migrate, vaultcrypt
from tokward.builtin.expose.git_helper import helper_value
from tokward.cli import app
from tokward.expose import shell_quote
from tokward.paths import TokHome

V_SVC = "OLDLAYOUT_svc_value_0001"
V_OTHER = "OLDLAYOUT_other_value_0002"
V_ARCH1 = "OLDLAYOUT_archived_0003"
V_ARCH2 = "OLDLAYOUT_rejected_0004"
HOST = "example.test"
KEY = f"credential.https://{HOST}.helper"
STDIN = f"protocol=https\nhost={HOST}\n\n"
HELPER_SRC = Path(__file__).resolve().parents[1] / "src" / "tokward" / "data" / "git-credential-tok"

MANIFEST = f'''# my tokens
[tokens.svc]
description = "service"

[[tokens.svc.expose]]
plugin = "git-helper"
host = "{HOST}"
username = "u"

[[tokens.svc.expose]]
plugin = "env-file"
var = "SVC_TOKEN"

[tokens.other]
'''


def _git(*args):
    return subprocess.run(["git", "config", "--global", *args], check=False, capture_output=True,
                          text=True)


def _write(path: Path, text: str, mode: int = 0o600):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)


def make_old_layout(old: Path, gitfile: Path | None = None, via: Path | None = None) -> None:
    """A complete old flat TOK_HOME, as tok wrote it before layout C, wired into git/zsh.

    `gitfile`: write the helper entries into this file instead of the global config.
    `via`: the root spelled in the gitconfig helper entry (e.g. a symlink's target)."""
    old.mkdir(mode=0o700, parents=True, exist_ok=True)
    _write(old / "tokens.toml", MANIFEST)
    _write(old / "svc.tkn", V_SVC)
    _write(old / "other.tkn", V_OTHER)
    _write(old / "archive" / "svc" / "20260101T000000Z_replaced.tkn", V_ARCH1)
    _write(old / "archive" / "svc" / "20260102T000000Z_rejected.tkn", V_ARCH2)
    (old / "staging").mkdir(mode=0o700)
    _write(old / "state" / "svc.json", '{"versions": []}\n')
    _write(old / "state" / "_global.json", '{}\n')
    _write(old / "state" / "jobs.log", "0 notice(s)\n")
    _write(old / "state" / "jobs.lock", "")
    _write(old / "state" / "backups" / "svc" / "20260101T000000Z_k_app.conf", "token=old\n")
    _write(old / "state" / "backups" / "svc" / "k.intent", "sha256:abc\n")
    _write(old / "journal" / "svc.lock", "")
    _write(old / "audit.log", '{"action": "add"}\n')
    _write(old / "templates" / "svc.tmpl", "token={{ token }}\n")
    _write(old / "plugins" / "check" / "mine", "#!/bin/sh\necho '{}'\n", 0o755)
    _write(old / "git-hosts", f"{HOST}\tu\t{old / 'svc.tkn'}\n")
    _write(old / "env.zsh", f'export SVC_TOKEN="$(cat {old / "svc.tkn"})"\n')
    helper = old / "bin" / "git-credential-tok"
    helper.parent.mkdir(mode=0o700)
    helper.write_bytes(HELPER_SRC.read_bytes())
    helper.chmod(0o755)
    git = (lambda *a: subprocess.run(["git", "config", "--file", str(gitfile), *a], check=True)
           ) if gitfile else _git
    git("--add", KEY, "")
    git("--add", KEY, helper_value((via or old) / "bin" / "git-credential-tok"))
    git(f"credential.https://{HOST}.username", "u")
    # exactly what 'tok setup' wrote: source <shell-quoted absolute path>
    Path(os.environ["TOK_ZSHRC"]).write_text(
        f"export EDITOR=vim\n# tokward\nsource {shell_quote(str(old / 'env.zsh'))}\n")


def legacy() -> Path:
    return Path.home() / ".config" / "tokens"


def tree(root: Path) -> dict[str, tuple[str, int]]:
    out = {}
    for p in sorted(root.rglob("*")):
        mode = stat.S_IMODE(p.stat().st_mode)
        out[str(p.relative_to(root))] = (
            "dir" if p.is_dir() else hashlib.sha256(p.read_bytes()).hexdigest(), mode)
    return out


def credential_fill():
    env = {"PATH": os.environ["PATH"], "HOME": os.environ["HOME"],
           "GIT_CONFIG_GLOBAL": os.environ["GIT_CONFIG_GLOBAL"],
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"}
    return subprocess.run(["git", "credential", "fill"], input=STDIN, check=False,
                          capture_output=True, text=True, cwd=Path.home(), env=env)


def retired(old: Path) -> list[Path]:
    return sorted(old.parent.glob(old.name + ".migrated-*"))


def setup(*args, input=None):
    return CliRunner().invoke(app, ["setup", *args], input=input)


def assert_migrated(home: TokHome, old: Path):
    """Everything of make_old_layout is in its layout-C place, and git and zsh use it."""
    def text(p: Path) -> str:  # a full setup seals the vault afterwards
        return vaultcrypt.read_file(home, p).decode()

    assert text(home.token_file("svc")) == V_SVC
    assert text(home.token_file("other")) == V_OTHER
    assert {text(p) for p in home.archive_dir("svc").iterdir()} == {V_ARCH1, V_ARCH2}
    assert stat.S_IMODE(home.token_file("svc").stat().st_mode) == 0o600
    assert home.manifest.read_text() == MANIFEST  # comments kept: copied byte for byte
    assert (home.templates_dir / "svc.tmpl").is_file()
    plugin = home.plugins_dir / "check" / "mine"
    assert os.access(plugin, os.X_OK)
    assert (home.token_backups_dir("svc") / "20260101T000000Z_k_app.conf").is_file()
    assert home.intent_file("svc", "k").read_text() == "sha256:abc\n"
    assert home.state_file("svc").is_file() and home.global_state_file.is_file()
    assert home.audit_log.read_text().startswith('{"action": "add"}\n')  # + setup.migrate
    assert home.jobs_log.read_text() == "0 notice(s)\n"
    # generated/ is regenerated from the manifest, never copied
    # a full setup also turns the vault on: then the helper asks tok-reveal (@NAME)
    where = "@svc" if vaultcrypt.initialised(home) else str(home.token_file("svc"))
    assert home.git_hosts.read_text() == f"{HOST}\tu\t{where}\n"
    assert os.access(home.git_helper, os.X_OK)
    if vaultcrypt.initialised(home):
        assert "env-zsh" in home.env_zsh.read_text()
        assert home.env_vars.read_text() == "SVC_TOKEN\tsvc\n"
    else:
        assert f"export SVC_TOKEN=\"$(cat '{home.token_file('svc')}'" in home.env_zsh.read_text()
    # gitconfig points at the new helper, with a 0600 backup of the old file
    assert _git("--get-all", KEY).stdout.splitlines() == ["", helper_value(home.git_helper)]
    [bak] = sorted(Path(os.environ["GIT_CONFIG_GLOBAL"]).parent.glob(".gitconfig.bak-*"))
    assert stat.S_IMODE(bak.stat().st_mode) == 0o600 and "git-credential-tok" in bak.read_text()
    r = credential_fill()
    assert r.returncode == 0, r.stderr
    assert f"password={V_SVC}" in r.stdout
    # the zshrc sources the new env.zsh instead of the old one (backup kept)
    zshrc = Path(os.environ["TOK_ZSHRC"]).read_text()
    assert "generated/env.zsh" in zshrc and f"{old.name}/env.zsh" not in zshrc
    assert "export EDITOR=vim" in zshrc or old != legacy()
    assert migrate.find_old_layout(home) is None
    assert migrate.pending(home) == []


# ---- detection -----------------------------------------------------------------------------


def test_fresh_home_has_no_old_layout(tok_home):
    assert migrate.find_old_layout(tok_home) is None


def test_finds_legacy_config_tokens(tok_home):
    make_old_layout(legacy())
    assert migrate.find_old_layout(tok_home) == legacy()


def test_ignores_legacy_dir_that_is_not_a_tok_layout(tok_home):
    (legacy() / "something").mkdir(parents=True)
    assert migrate.find_old_layout(tok_home) is None


def test_legacy_dir_that_is_tok_home_with_new_layout_is_not_old(monkeypatch):
    monkeypatch.setenv("TOK_HOME", str(legacy()))
    home = TokHome.from_env()
    home.ensure()
    assert migrate.find_old_layout(home) is None


def test_finds_flat_layout_in_tok_home_itself(monkeypatch, tmp_path):
    monkeypatch.setenv("TOK_HOME", str(tmp_path / "flat"))
    make_old_layout(tmp_path / "flat")
    home = TokHome.from_env()
    assert migrate.find_old_layout(home) == home.root
    home.ensure()  # a tok command run before migrating must not hide the old layout
    assert migrate.find_old_layout(home) == home.root


# ---- full migration ------------------------------------------------------------------------


def test_migrates_legacy_layout_and_retires_it(tok_home):
    make_old_layout(legacy())
    before = tree(legacy())
    report = migrate.run(tok_home, legacy())
    assert_migrated(tok_home, legacy())
    assert not legacy().exists()
    [old] = retired(legacy())
    assert report.retired == old
    note = (old / "MIGRATED.txt").read_text()
    assert str(tok_home.root) in note
    after = tree(old)
    after.pop("MIGRATED.txt")
    assert after == before  # nothing deleted or changed in the old copy
    assert V_SVC not in report.summary() and V_SVC not in note


def test_second_run_is_a_no_op(tok_home):
    make_old_layout(legacy())
    assert setup("--yes", "--only", "migrate").exit_code == 0
    snapshot = tree(tok_home.root)
    r = setup("--yes", "--only", "migrate")
    assert r.exit_code == 0, r.output
    assert "✓ migrate" in r.output
    assert tree(tok_home.root) == snapshot
    assert len(retired(legacy())) == 1


def test_migrates_flat_layout_in_place(monkeypatch, tmp_path):
    root = tmp_path / "flat"
    monkeypatch.setenv("TOK_HOME", str(root))
    make_old_layout(root)
    (root / "notes.txt").write_text("mine\n")  # something tok does not know
    home = TokHome.from_env()
    home.ensure()
    report = migrate.run(home, root)
    assert_migrated(home, root)
    assert sorted(p.name for p in root.iterdir()) == ["config", "generated", "var", "vault"]
    [old] = retired(root)
    assert report.retired == old
    assert (old / "svc.tkn").read_text() == V_SVC  # the old copy is kept, not deleted
    assert (old / "notes.txt").read_text() == "mine\n"
    assert (old / "MIGRATED.txt").is_file()


def test_refuses_pending_rotation(tok_home):
    make_old_layout(legacy())
    _write(legacy() / "journal" / "svc.json", '{"step": "staged"}')
    before, home_before = tree(legacy()), tree(tok_home.root)
    with pytest.raises(migrate.MigrationError, match="svc.*--resume.*--abort"):
        migrate.run(tok_home, legacy())
    assert tree(legacy()) == before and tree(tok_home.root) == home_before


def test_refuses_to_overwrite_different_data_in_new_home(tok_home):
    make_old_layout(legacy())
    tok_home.token_file("svc").write_text("SOMETHING_ELSE_0005")
    before = tree(legacy())
    with pytest.raises(migrate.MigrationError, match="svc.tkn"):
        migrate.run(tok_home, legacy())
    assert tree(legacy()) == before
    assert tok_home.token_file("svc").read_text() == "SOMETHING_ELSE_0005"
    assert not tok_home.token_file("other").exists()  # nothing copied before the check


# ---- crash safety --------------------------------------------------------------------------


class Boom(Exception):
    pass


def _boom(*a, **k):
    raise Boom("simulated crash")


def test_crash_after_copy_before_rename_loses_nothing_and_rerun_completes(tok_home, monkeypatch):
    make_old_layout(legacy())
    before = tree(legacy())
    with monkeypatch.context() as m:
        m.setattr(migrate, "_retire", _boom)
        with pytest.raises(Boom):
            migrate.run(tok_home, legacy())
    assert tree(legacy()) == before  # old layout intact and readable
    # foreign config is rewritten before the retire (M1): git already uses the new helper
    assert _git("--get-all", KEY).stdout.splitlines() == ["", helper_value(tok_home.git_helper)]
    assert f"password={V_SVC}" in credential_fill().stdout
    assert tok_home.token_file("svc").read_text() == V_SVC  # the copy is there already
    assert migrate.find_old_layout(tok_home) == legacy()
    r = setup("--yes", "--only", "migrate")
    assert r.exit_code == 0, r.output
    assert_migrated(tok_home, legacy())


def test_crash_in_gitconfig_rewrite_keeps_old_layout_and_rerun_completes(tok_home, monkeypatch):
    make_old_layout(legacy())
    before = tree(legacy())
    with monkeypatch.context() as m:
        m.setattr(migrate, "_rewrite_gitconfig", _boom)
        with pytest.raises(Boom):
            migrate.run(tok_home, legacy())
    assert tree(legacy()) == before and not retired(legacy())  # rewrite runs before retire
    assert f"password={V_SVC}" in credential_fill().stdout  # old helper still in place
    assert migrate.find_old_layout(tok_home) == legacy()
    c = setup("--check", "--only", "migrate")
    assert c.exit_code == 1 and "✗ migrate" in c.output
    r = setup("--yes", "--only", "migrate")
    assert r.exit_code == 0, r.output
    assert_migrated(tok_home, legacy())


def test_crash_while_retiring_flat_layout_rerun_completes(monkeypatch, tmp_path):
    root = tmp_path / "flat"
    monkeypatch.setenv("TOK_HOME", str(root))
    make_old_layout(root)
    home = TokHome.from_env()
    real_move = migrate._move_away
    calls = []

    def move_some(src, dst):
        calls.append(src)
        if len(calls) == 4:
            raise Boom("simulated crash")
        real_move(src, dst)

    with monkeypatch.context() as m:
        m.setattr(migrate, "_move_away", move_some)
        with pytest.raises(Boom):
            migrate.run(home, root)
    assert migrate.find_old_layout(home) == root  # leftovers still found
    r = setup("--yes", "--only", "migrate")
    assert r.exit_code == 0, r.output
    assert_migrated(home, root)
    assert sorted(p.name for p in root.iterdir()) == ["config", "generated", "var", "vault"]
    kept = {p.name for d in retired(root) for p in d.iterdir()}
    assert {"svc.tkn", "other.tkn", "archive", "state", "bin"} <= kept


# ---- setup and CLI ---------------------------------------------------------------------------


def test_setup_check_reports_migrate(tok_home):
    assert "✓ migrate" in setup("--check", "--only", "migrate").output
    make_old_layout(legacy())
    c = setup("--check", "--only", "migrate")
    assert c.exit_code == 1 and "✗ migrate" in c.output and str(legacy()) in c.output
    assert setup("--yes", "--only", "migrate").exit_code == 0
    c = setup("--check", "--only", "migrate")
    assert c.exit_code == 0 and "✓ migrate" in c.output


def test_migrate_is_the_first_step_and_defaults_to_no(tok_home, monkeypatch):
    from tokward import setup as steps
    assert steps.STEP_IDS[0] == "migrate"
    assert next(s for s in steps.STEPS if s.id == "migrate").default is False
    make_old_layout(legacy())
    monkeypatch.setattr("tokward.cli._interactive", lambda: True)
    r = setup("--only", "migrate", input="\n")
    assert "[y/N]" in r.output and "skipped" in r.output
    assert legacy().is_dir() and not retired(legacy())


def test_status_names_the_old_layout(tok_home):
    make_old_layout(legacy())
    r = CliRunner().invoke(app, ["status"])
    assert r.exit_code == 0
    assert str(legacy()) in r.output and "tok setup" in r.output


def test_status_json_stays_valid_json_while_old_layout_exists(tok_home):
    import json
    make_old_layout(legacy())
    r = CliRunner().invoke(app, ["status", "--json"])
    assert r.exit_code == 0, r.output
    json.loads(r.stdout)  # the old-layout notice goes to stderr
    assert str(legacy()) in r.stderr


def test_jobs_step_reinstalls_a_plist_with_the_old_tok_home(tok_home, tmp_path, monkeypatch):
    import plistlib
    bin_dir = tmp_path / "tokbin"
    bin_dir.mkdir()
    (bin_dir / "tok").write_text("#!/bin/sh\nexit 0\n")
    (bin_dir / "tok").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    monkeypatch.setenv("TOK_HOME", str(legacy()))
    assert CliRunner().invoke(app, ["jobs", "install"]).exit_code == 0
    monkeypatch.setenv("TOK_HOME", str(tok_home.root))
    assert "✗ jobs" in setup("--check", "--only", "jobs").output
    # the plist points at the old root: that is migrate's to fix, jobs waits for it
    assert "migrate first" in setup("--yes", "--only", "jobs").output
    assert setup("--yes", "--only", "migrate,jobs").exit_code == 0
    plist = Path(os.environ["TOK_LAUNCHAGENTS_DIR"]) / "com.tokward.run-due.plist"
    assert plistlib.loads(plist.read_bytes())["EnvironmentVariables"] == {
        "TOK_HOME": str(tok_home.root)}


def test_real_home_is_never_the_target():
    # conftest isolates HOME; the migration must only ever see the temporary one.
    assert "pytest" in str(Path.home()) or str(Path.home()).startswith(("/tmp", "/private"))
    assert os.environ["GIT_CONFIG_GLOBAL"].startswith(str(Path.home()))


def test_full_setup_after_migrate_uses_the_migrated_manifest(tok_home):
    """Later steps must see the migrated tokens.toml (no re-adopt overwriting it)."""
    make_old_layout(legacy())
    r = setup("--yes", "--skip", "jobs,claude")
    assert r.exit_code == 0, r.output
    assert "✓ adopt" in r.output
    assert tok_home.manifest.read_text() == MANIFEST
    assert_migrated(tok_home, legacy())


def test_custom_tok_home_never_pulls_in_the_legacy_directory(monkeypatch, tmp_path):
    """TOK_HOME=/tmp/x for an experiment must not offer to move the real ~/.config/tokens."""
    make_old_layout(legacy())
    monkeypatch.setenv("TOK_HOME", str(tmp_path / "experiment"))
    home = TokHome.from_env()
    assert migrate.find_old_layout(home) is None
    assert "✓ migrate" in setup("--check", "--only", "migrate").output


def test_failed_migrate_step_writes_no_audit_into_the_new_home(tok_home):
    make_old_layout(legacy())
    _write(legacy() / "journal" / "svc.json", '{"step": "staged"}')
    r = setup("--yes", "--only", "migrate")
    assert r.exit_code == 1 and "--resume" in r.output
    assert not tok_home.audit_log.exists()
    (legacy() / "journal" / "svc.json").unlink()
    r = setup("--yes", "--only", "migrate")
    assert r.exit_code == 0, r.output
    assert_migrated(tok_home, legacy())


def test_rerun_accepts_audit_records_appended_after_a_crash(tok_home, monkeypatch):
    make_old_layout(legacy())
    with monkeypatch.context() as m:
        m.setattr(migrate, "_retire", _boom)
        with pytest.raises(Boom):
            migrate.run(tok_home, legacy())
    with tok_home.audit_log.open("a") as f:  # e.g. 'tok get' run between crash and re-run
        f.write('{"action": "get"}\n')
    r = setup("--yes", "--only", "migrate")
    assert r.exit_code == 0, r.output
    assert_migrated(tok_home, legacy())
    assert '{"action": "get"}' in tok_home.audit_log.read_text()


def test_setup_crash_after_copy_via_cli_rerun_completes(tok_home, monkeypatch):
    make_old_layout(legacy())
    with monkeypatch.context() as m:
        m.setattr(migrate, "_retire", _boom)
        r = setup("--yes", "--only", "migrate")
    assert r.exit_code == 1
    r = setup("--yes", "--only", "migrate")
    assert r.exit_code == 0, r.output
    assert_migrated(tok_home, legacy())



# ---- fix round 1 ---------------------------------------------------------------------------


def _fake_tok_on_path(tmp_path, monkeypatch):
    bin_dir = tmp_path / "tokbin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "tok").write_text("#!/bin/sh\nexit 0\n")
    (bin_dir / "tok").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")


def _plist_path():
    return Path(os.environ["TOK_LAUNCHAGENTS_DIR"]) / "com.tokward.run-due.plist"


def _install_old_job(monkeypatch):  # noqa: ARG001
    """The daily job as the previous tok installed it: TOK_HOME = the old root."""
    from tokward import jobs
    from tokward.settings import Settings
    jobs.install(TokHome(legacy()), Settings())
    return _plist_path().read_bytes()


@pytest.mark.parametrize("how", ["skip", "decline"])
def test_setup_without_migrate_touches_nothing(tok_home, tmp_path, monkeypatch, how):
    import shutil as sh
    sh.rmtree(tok_home.root)  # a fresh install: ~/.tokward does not exist yet
    _fake_tok_on_path(tmp_path, monkeypatch)
    make_old_layout(legacy())
    plist = _install_old_job(monkeypatch)
    zshrc = Path(os.environ["TOK_ZSHRC"]).read_bytes()
    if how == "skip":
        r = setup("--yes", "--skip", "migrate")
    else:
        monkeypatch.setattr("tokward.cli._interactive", lambda: True)
        r = setup(input="\n" * 10)
    assert r.exit_code == 1, r.output
    assert "migrate first: run 'tok setup' and accept the migrate step" in r.output
    assert r.output.count("migrate first") == 1
    assert not tok_home.root.exists()
    assert _plist_path().read_bytes() == plist
    assert Path(os.environ["TOK_ZSHRC"]).read_bytes() == zshrc
    r = setup("--yes", "--skip", "claude")
    assert r.exit_code == 0, r.output
    assert_migrated(tok_home, legacy())


def test_setup_check_unchanged_while_migrate_pending(tok_home):
    make_old_layout(legacy())
    r = setup("--check")
    assert "✗ migrate" in r.output and "migrate first" not in r.output


def test_symlinked_legacy_dir_rewrites_resolved_helper_and_zshrc(tok_home, tmp_path):
    target = tmp_path / "dotfiles" / "tokens"
    make_old_layout(target, via=target)
    legacy().parent.mkdir(parents=True, exist_ok=True)
    legacy().symlink_to(target)
    Path(os.environ["TOK_ZSHRC"]).write_text(f"source {shell_quote(str(target / 'env.zsh'))}\n")
    assert migrate.find_old_layout(tok_home) == legacy()
    migrate.run(tok_home, legacy())
    assert _git("--get-all", KEY).stdout.splitlines() == ["", helper_value(tok_home.git_helper)]
    assert str(target) not in Path(os.environ["TOK_ZSHRC"]).read_text()
    assert migrate.pending(tok_home) == []
    assert f"password={V_SVC}" in credential_fill().stdout


def test_pending_detects_resolved_leftovers_after_a_symlink_was_retired(tok_home, tmp_path,
                                                                       monkeypatch):
    target = tmp_path / "dotfiles" / "tokens"
    make_old_layout(target, via=target)
    legacy().parent.mkdir(parents=True, exist_ok=True)
    legacy().symlink_to(target)
    migrate.run(tok_home, legacy())
    # an entry that still runs the target's helper (e.g. restored from a backup)
    _git("--unset-all", KEY)
    _git("--add", KEY, helper_value(target / "bin" / "git-credential-tok"))
    assert migrate.find_old_layout(tok_home) is None
    assert migrate.pending(tok_home)  # found through the retired symlink's target
    assert setup("--yes", "--only", "migrate").exit_code == 0
    assert _git("--get-all", KEY).stdout.splitlines() == [helper_value(tok_home.git_helper)]
    assert migrate.pending(tok_home) == []


def _xdg_env(monkeypatch):
    monkeypatch.delenv("GIT_CONFIG_GLOBAL")
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    xdg = Path.home() / ".config" / "git" / "config"
    xdg.parent.mkdir(parents=True)
    return xdg


def _git_file(f, *args):
    return subprocess.run(["git", "config", "--file", str(f), *args], capture_output=True,
                          text=True, check=False)


def _fill_without_global_override():
    env = {"PATH": os.environ["PATH"], "HOME": os.environ["HOME"], "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_TERMINAL_PROMPT": "0"}
    return subprocess.run(["git", "credential", "fill"], input=STDIN, capture_output=True,
                          text=True, cwd=Path.home(), env=env, check=False)


def test_xdg_only_gitconfig_is_backed_up_and_rewritten(tok_home, monkeypatch):
    xdg = _xdg_env(monkeypatch)
    make_old_layout(legacy(), gitfile=xdg)
    before = xdg.read_text()
    report = migrate.run(tok_home, legacy())
    assert _git_file(xdg, "--get-all", KEY).stdout.splitlines() == [
        "", helper_value(tok_home.git_helper)]
    [bak] = sorted(xdg.parent.glob("config.bak-*"))
    assert bak.read_text() == before and stat.S_IMODE(bak.stat().st_mode) == 0o600
    assert report.gitconfig_backups == [bak]
    assert not (Path.home() / ".gitconfig").exists()
    assert f"password={V_SVC}" in _fill_without_global_override().stdout


def test_both_gitconfigs_entry_in_xdg(tok_home, monkeypatch):
    xdg = _xdg_env(monkeypatch)
    home_cfg = Path.home() / ".gitconfig"
    home_cfg.write_text("[user]\n\tname = me\n")
    make_old_layout(legacy(), gitfile=xdg)
    home_before = home_cfg.read_text()
    migrate.run(tok_home, legacy())
    assert _git_file(xdg, "--get-all", KEY).stdout.splitlines() == [
        "", helper_value(tok_home.git_helper)]
    assert home_cfg.read_text() == home_before  # untouched: the entry lives in the XDG file
    assert _git_file(home_cfg, "--get-all", KEY).stdout == ""
    assert len(sorted(xdg.parent.glob("config.bak-*"))) == 1
    assert f"password={V_SVC}" in _fill_without_global_override().stdout


def test_apostrophe_tok_home_zshrc_is_rewritten_once(monkeypatch, tmp_path):
    root = tmp_path / "to k's" / "tokens"
    monkeypatch.setenv("TOK_HOME", str(root))
    make_old_layout(root)
    home = TokHome.from_env()
    migrate.run(home, root)
    zshrc = Path(os.environ["TOK_ZSHRC"])
    assert f"source {shell_quote(str(home.env_zsh))}" in zshrc.read_text()
    assert migrate.pending(home) == []
    baks = sorted(zshrc.parent.glob(".zshrc.bak-*"))
    assert len(baks) == 1
    assert setup("--yes", "--only", "migrate").exit_code == 0
    assert "✓ migrate" in setup("--check", "--only", "migrate").output
    assert sorted(zshrc.parent.glob(".zshrc.bak-*")) == baks  # no new backup


def test_zshrc_with_non_utf8_bytes_is_rewritten_byte_safe(tok_home):
    make_old_layout(legacy())
    zshrc = Path(os.environ["TOK_ZSHRC"])
    zshrc.write_bytes(b"export X=caf\xe9\n" + zshrc.read_bytes())
    migrate.run(tok_home, legacy())
    data = zshrc.read_bytes()
    assert data.startswith(b"export X=caf\xe9\n")
    assert str(tok_home.env_zsh).encode() in data


def test_conflict_on_a_value_file_says_keep_the_new_one(tok_home):
    make_old_layout(legacy())
    tok_home.token_file("svc").write_text("ROTATED_IN_NEW_HOME_0006")
    os.utime(legacy() / "svc.tkn", (1_000_000_000, 1_000_000_000))
    with pytest.raises(migrate.MigrationError) as exc:
        migrate.run(tok_home, legacy())
    msg = str(exc.value)
    assert str(tok_home.token_file("svc")) in msg and str(legacy() / "svc.tkn") in msg
    assert "newer" in msg and "keep" in msg.lower()
    assert f"move {legacy() / 'svc.tkn'}" in msg  # the OLD file is the one to move aside
    assert "ROTATED" not in msg and V_SVC not in msg


def test_migrate_reinstalls_a_job_pointing_at_the_old_root(tok_home, tmp_path, monkeypatch):
    import plistlib
    _fake_tok_on_path(tmp_path, monkeypatch)
    make_old_layout(legacy())
    _install_old_job(monkeypatch)
    assert any("daily job" in p for p in migrate.pending(tok_home))
    migrate.run(tok_home, legacy())
    env = plistlib.loads(_plist_path().read_bytes())["EnvironmentVariables"]
    assert env == {"TOK_HOME": str(tok_home.root)}
    assert migrate.pending(tok_home) == []


def test_pending_flags_job_with_old_tok_home_after_migration(tok_home, tmp_path, monkeypatch):
    _fake_tok_on_path(tmp_path, monkeypatch)
    make_old_layout(legacy())
    migrate.run(tok_home, legacy())
    _install_old_job(monkeypatch)
    assert any("daily job" in p for p in migrate.pending(tok_home))
    assert setup("--yes", "--only", "migrate").exit_code == 0
    assert migrate.pending(tok_home) == []


# ---- fix round 2 ---------------------------------------------------------------------------


def test_symlinked_legacy_summary_names_the_target(tok_home, tmp_path):
    target = tmp_path / "dotfiles" / "tokens"
    make_old_layout(target, via=target)
    legacy().parent.mkdir(parents=True, exist_ok=True)
    legacy().symlink_to(target)
    report = migrate.run(tok_home, legacy())
    assert f"(a symlink; the old values are in {target.resolve()})" in report.summary()


def test_conflict_with_a_dangling_symlink_in_vault_still_explains(tok_home):
    make_old_layout(legacy())
    tok_home.token_file("svc").symlink_to(tok_home.root / "nowhere.tkn")
    with pytest.raises(migrate.MigrationError) as exc:
        migrate.run(tok_home, legacy())
    msg = str(exc.value)
    assert str(tok_home.token_file("svc")) in msg and f"move {legacy() / 'svc.tkn'}" in msg


def test_job_reinstall_failure_is_a_note_not_a_failure(tok_home, tmp_path, monkeypatch):
    _fake_tok_on_path(tmp_path, monkeypatch)
    make_old_layout(legacy())
    _install_old_job(monkeypatch)

    def failing(*a, **k):
        raise subprocess.CalledProcessError(5, ["job-manager"])

    monkeypatch.setattr(migrate.jobs, "install", failing)
    report = migrate.run(tok_home, legacy())
    assert report.retired is not None
    assert "daily job not reinstalled" in report.summary()


# ---- final review wave ----------------------------------------------------------------------


def make_prototype(root: Path) -> Path:
    """A hand-made ~/.config/tokens from before tok (spec § 1): a .tkn, its own helper, a
    gitconfig helper entry and a zshrc line that read it directly. No tokens.toml."""
    root.mkdir(parents=True)
    _write(root / "svc.tkn", V_SVC)
    helper = root / "bin" / "custom-helper"
    _write(helper, f'#!/bin/sh\n[ "$1" = get ] || exit 0\necho username=u\n'
                   f'echo "password=$(cat {shell_quote(str(root / "svc.tkn"))})"\n', 0o755)
    _git(KEY, str(helper))
    zshrc = Path(os.environ["TOK_ZSHRC"])
    zshrc.write_text(f'export SVC_TOKEN="$(cat {root / "svc.tkn"})"\n')
    return helper


def test_prototype_dir_is_left_alone_with_a_note(tok_home, tmp_path, monkeypatch):
    _fake_tok_on_path(tmp_path, monkeypatch)
    make_prototype(legacy())
    before, zshrc_before = tree(legacy()), Path(os.environ["TOK_ZSHRC"]).read_text()
    gitconfig_before = Path(os.environ["GIT_CONFIG_GLOBAL"]).read_text()
    note = (f"found tokens not managed by tok in {legacy()}; import them by hand "
            "(see README: Upgrade)")
    assert migrate.find_old_layout(tok_home) is None
    c = setup("--check", "--only", "migrate")
    assert c.exit_code == 0 and "✓ migrate" in c.output and note in c.output
    r = setup("--yes")
    assert r.exit_code == 0, r.output
    assert note in r.output
    assert tree(legacy()) == before and not retired(legacy())
    assert Path(os.environ["GIT_CONFIG_GLOBAL"]).read_text() == gitconfig_before
    assert Path(os.environ["TOK_ZSHRC"]).read_text().startswith(zshrc_before)  # lines kept
    assert f"password={V_SVC}" in credential_fill().stdout


def test_foreign_reference_into_old_layout_fails_and_copies_nothing(tok_home):
    make_old_layout(legacy())
    zshrc = Path(os.environ["TOK_ZSHRC"])
    zshrc.write_text(zshrc.read_text() + f"export X=\"$(cat {legacy() / 'other.tkn'})\"\n")
    _git("credential.https://other.test.helper", str(legacy() / "bin" / "custom"))
    before, home_before = tree(legacy()), tree(tok_home.root)
    with pytest.raises(migrate.MigrationError) as exc:
        migrate.run(tok_home, legacy())
    msg = str(exc.value)
    assert f"{zshrc}:4" in msg
    assert f"{os.environ['GIT_CONFIG_GLOBAL']}:" in msg and "other.test" in msg
    assert V_OTHER not in msg
    assert tree(legacy()) == before and tree(tok_home.root) == home_before
    r = setup("--yes", "--only", "migrate")
    assert r.exit_code == 1 and f"{zshrc}:4" in r.output


def test_invalid_old_manifest_fails_before_copying(tok_home):
    make_old_layout(legacy())
    (legacy() / "tokens.toml").write_text("[tokens.svc]\nclearance = \"X\"\n")
    home_before = tree(tok_home.root)
    with pytest.raises(migrate.MigrationError) as exc:
        migrate.run(tok_home, legacy())
    assert "~/.config/tokens/tokens.toml:" in str(exc.value)
    assert tree(tok_home.root) == home_before and not retired(legacy())


@pytest.mark.parametrize("args", [["get", "svc"], ["add", "new", "--stdin"], ["list"],
                                  ["jobs", "run-due"], ["expose", "apply"]])
def test_commands_refuse_and_write_nothing_while_old_layout_exists(tok_home, args):
    import shutil as sh
    sh.rmtree(tok_home.root)
    make_old_layout(legacy())
    r = CliRunner().invoke(app, args, input="x\n")
    assert r.exit_code == 1
    assert "migrate first: run 'tok setup'" in r.output
    assert not tok_home.root.exists()
    assert setup("--yes", "--only", "migrate").exit_code == 0
    assert_migrated(tok_home, legacy())


def test_status_and_help_work_read_only_while_old_layout_exists(tok_home):
    import shutil as sh
    sh.rmtree(tok_home.root)
    make_old_layout(legacy())
    r = CliRunner().invoke(app, ["status"])
    assert r.exit_code == 0, r.output
    assert "tok setup" in r.output
    assert CliRunner().invoke(app, ["get", "--help"]).exit_code == 0
    assert CliRunner().invoke(app, ["--help"]).exit_code == 0
    assert not tok_home.root.exists()


def test_log_conflict_advice_keeps_the_old_history(tok_home):
    make_old_layout(legacy())
    tok_home.audit_log.write_text('{"action": "other"}\n')
    with pytest.raises(migrate.MigrationError) as exc:
        migrate.run(tok_home, legacy())
    msg = str(exc.value)
    assert f"move {tok_home.audit_log}" in msg and ".migrated" in msg


def test_gitconfig_value_is_added_before_the_old_one_is_removed(tok_home, monkeypatch):
    make_old_layout(legacy())
    calls = []
    real = migrate._git_file

    def spy(path, *args):
        calls.append(args[0])
        return real(path, *args)

    monkeypatch.setattr(migrate, "_git_file", spy)
    migrate.run(tok_home, legacy())
    writes = [c for c in calls if c in ("--add", "--unset-all", "--fixed-value")]
    assert writes.index("--add") < max(i for i, c in enumerate(writes) if c != "--add")


def test_in_place_retire_moves_tokens_toml_last(monkeypatch, tmp_path):
    root = tmp_path / "flat"
    monkeypatch.setenv("TOK_HOME", str(root))
    make_old_layout(root)
    moved = []
    real = migrate._move_away
    monkeypatch.setattr(migrate, "_move_away", lambda s, d: (moved.append(s.name), real(s, d)))
    migrate.run(TokHome.from_env(), root)
    assert moved[-1] == "tokens.toml"
