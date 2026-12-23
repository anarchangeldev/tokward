"""tok export / import / backup: the tok home in one encrypted file."""

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fakeplugins import make_plugin
from pyrage import encrypt, x25519
from typer.testing import CliRunner

from tokward import backup, jobs, vaultcrypt
from tokward import cli as cli_module
from tokward.audit import AuditLog
from tokward.cli import app
from tokward.context import Ctx
from tokward.manifest import ManifestError
from tokward.paths import TokHome
from tokward.system import MacSystem
from tokward.tokenops import name_lock

V = "TESTVALUE_abcdefghij0123"
V2 = "TESTVALUE_second_4567890"
PASS = "correct horse battery staple"


@pytest.fixture
def cli():
    runner = CliRunner()
    return lambda *a, input=None: runner.invoke(app, list(a), input=input)


@pytest.fixture(scope="session")
def template(tmp_path_factory):
    """One ready vault for the whole run: the passphrase makes every new one slow."""
    return tmp_path_factory.mktemp("vault-template")


@pytest.fixture
def vault(cli, tok_home, template):
    """A sealed tok home with a recovery passphrase, an archived value and a password."""
    account, ready = vaultcrypt.account(tok_home), template / "home"
    vaultcrypt.forget_identity()
    if not ready.exists():
        assert cli("add", "svc", "--stdin", input=V + "\n").exit_code == 0
        assert cli("set", "svc", "--stdin", "--yes", input=V2 + "\n").exit_code == 0
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(cli_module, "_interactive", lambda: True)
            mp.setattr(cli_module, "_tty_out", lambda: True)
            r = cli("vault", "init", input=f"p\n{PASS}\n{PASS}\n")
        assert r.exit_code == 0, r.output
        r = cli("add", "pw", "--kind", "password", "--stdin", input="pass word\n")
        assert r.exit_code == 0, r.output
        (template / "key").write_text(vaultcrypt.keystore().get(account))
        shutil.copytree(tok_home.root, ready)
    else:
        shutil.rmtree(tok_home.root)
        shutil.copytree(ready, tok_home.root)
        vaultcrypt.keystore().put(account, (template / "key").read_text())
    return tok_home


@pytest.fixture
def new_mac(monkeypatch, tmp_path):
    """Switch to another tok home with an empty keystore."""
    def switch(name="mac2"):
        monkeypatch.setenv("TOK_HOME", str(tmp_path / name / ".tokward"))
        monkeypatch.setenv("TOK_KEYSTORE_FILE", str(tmp_path / f"{name}-keystore.json"))
        vaultcrypt.forget_identity()
        return TokHome.from_env()

    return switch


def value_of(cli, name):
    out = Path(tempfile.mkdtemp()) / "out"
    r = cli("run", f"{name}=T", "--", "sh", "-c", f'printf %s "$T" > {out}')
    assert r.exit_code == 0, r.output
    return out.read_text()


def export(cli, tmp_path, name="x.tokbackup"):
    f = tmp_path / name
    r = cli("export", str(f))
    assert r.exit_code == 0, r.output
    return f


# ---- export ----------------------------------------------------------------------------------


def test_export_holds_nothing_readable(cli, vault, tmp_path):
    f = export(cli, tmp_path)
    data = f.read_bytes()
    identity = vaultcrypt.keystore().get(vaultcrypt.account(vault))
    for secret in (V, V2, "pass word", PASS, identity, "svc", "tokens.svc"):
        assert secret.encode() not in data
    assert stat.S_IMODE(f.stat().st_mode) == 0o600


def test_export_does_not_overwrite(cli, vault, tmp_path):
    f = tmp_path / "x"
    f.write_text("mine")
    r = cli("export", str(f))
    assert r.exit_code == 1 and "exists" in r.output and f.read_text() == "mine"


def test_export_needs_a_vault(cli, tok_home, tmp_path):
    cli("add", "svc", "--stdin", input=V + "\n")
    r = cli("export", str(tmp_path / "x"))
    assert r.exit_code == 1 and "tok setup" in r.output and not (tmp_path / "x").exists()


def test_export_needs_a_recovery_passphrase(cli, vault, tmp_path):
    vault.recovery_file.unlink()
    r = cli("export", str(tmp_path / "x"))
    assert r.exit_code == 1 and "tok vault recovery --passphrase" in r.output
    assert not (tmp_path / "x").exists()


def test_export_waits_for_no_running_change(cli, vault, tmp_path):
    with name_lock(vault, "svc", RuntimeError):
        r = cli("export", str(tmp_path / "x"))
    assert r.exit_code == 1 and "svc" in r.output and not (tmp_path / "x").exists()


def test_export_into_the_tok_home_is_refused(cli, vault):
    r = cli("export", str(vault.root / "x"))
    assert r.exit_code == 1 and "tok home" in r.output


# ---- import ----------------------------------------------------------------------------------


@pytest.mark.parametrize("secret", ["passphrase", "key"])
def test_round_trip_on_a_new_mac(cli, vault, tmp_path, new_mac, secret):
    cli("edit", "svc", "description=my service")
    make_plugin(vault, "check", "mine", "echo '{}'")
    history = [r["fingerprint"] for r in json.loads(cli("history", "svc", "--json").output)]
    key = vaultcrypt.keystore().get(vaultcrypt.account(vault))
    f = export(cli, tmp_path)
    records = AuditLog(vault.audit_log).verify().count
    home = new_mac()
    r = cli("import", str(f), input=(PASS if secret == "passphrase" else key) + "\n")
    assert r.exit_code == 0, r.output
    assert PASS not in r.output and key not in r.output
    assert value_of(cli, "svc") == V2 and value_of(cli, "pw") == "pass word"
    assert [x["fingerprint"] for x in json.loads(cli("history", "svc", "--json").output)] == history
    assert "my service" in cli("show", "svc").output
    assert (home.plugins_dir / "check" / "mine").stat().st_mode & 0o100
    assert vaultcrypt.is_sealed(home.token_file("svc").read_bytes())
    log = AuditLog(home.audit_log)
    assert log.verify().ok and log.verify().count >= records
    assert "import" in [x["action"] for x in log.read()]
    assert not home.problems()


def test_wrong_passphrase_writes_nothing(cli, vault, tmp_path, new_mac):
    f = export(cli, tmp_path)
    home = new_mac()
    r = cli("import", str(f), input="not the right passphrase\n")
    assert r.exit_code == 1 and "wrong recovery passphrase" in r.output
    assert not home.manifest.exists() and not home.recipient_file.exists()
    assert vaultcrypt.keystore().get(vaultcrypt.account(home)) is None


def test_every_changed_byte_is_noticed(cli, vault, tmp_path, new_mac):
    data = export(cli, tmp_path).read_bytes()
    home = new_mac()
    for i, pos in enumerate([3, 25, len(data) // 2, len(data) - 1]):
        bad = tmp_path / f"bad{i}"
        bad.write_bytes(data[:pos] + bytes([data[pos] ^ 1]) + data[pos + 1:])
        r = cli("import", str(bad), input=PASS + "\n")
        assert r.exit_code == 1, pos
    cut = tmp_path / "cut"
    cut.write_bytes(data[:-10])
    assert cli("import", str(cut), input=PASS + "\n").exit_code == 1
    assert not home.manifest.exists()


def test_payload_from_someone_else_is_refused(cli, vault, tmp_path, new_mac):
    """The recipient is public: a payload sealed to it by a stranger must not pass."""
    f = export(cli, tmp_path)
    header, recovery, _payload, mac = backup.split(f.read_bytes())
    forged = vaultcrypt.seal(vault, backup.pack([("config/tokens.toml", 0o600, b"")]))
    f2 = tmp_path / "forged"
    f2.write_bytes(backup.join(header, recovery, forged, mac))
    new_mac()
    r = cli("import", str(f2), input=PASS + "\n")
    assert r.exit_code == 1 and "changed" in r.output


@pytest.mark.parametrize("name", ["../evil", "/etc/evil", "config/../../evil", "other/x", "config"])
def test_paths_outside_the_tok_home_are_refused(name):
    with pytest.raises(backup.BackupError):
        backup.unpack(backup.pack([(name, 0o600, b"x")]))


def test_import_refuses_a_home_with_tokens(cli, vault, tmp_path):
    f = export(cli, tmp_path)
    before = vault.manifest.read_bytes()
    r = cli("import", str(f), input=PASS + "\n")
    assert r.exit_code == 1 and "already" in r.output
    assert vault.manifest.read_bytes() == before


def test_import_after_setup_replaces_an_empty_vault(cli, vault, tmp_path, new_mac):
    f = export(cli, tmp_path)
    home = new_mac()
    home.ensure()
    vaultcrypt.init(home)
    r = cli("import", str(f), input=PASS + "\n")
    assert r.exit_code == 0, r.output
    assert value_of(cli, "svc") == V2


def test_import_refuses_a_vault_with_a_value(cli, vault, tmp_path, new_mac):
    f = export(cli, tmp_path)
    home = new_mac()
    home.ensure()
    vaultcrypt.init(home)
    assert cli("add", "other", "--stdin", input=V + "\n").exit_code == 0
    key = vaultcrypt.keystore().get(vaultcrypt.account(home))
    r = cli("import", str(f), input=PASS + "\n")
    assert r.exit_code == 1 and "already" in r.output
    assert vaultcrypt.keystore().get(vaultcrypt.account(home)) == key
    assert value_of(cli, "other") == V


def test_import_refuses_other_config(cli, vault, tmp_path, new_mac):
    f = export(cli, tmp_path)
    home = new_mac()
    home.ensure()
    home.settings.write_text("[jobs]\nhour = 7\n")
    r = cli("import", str(f), input=PASS + "\n")
    assert r.exit_code == 1 and "settings.toml" in r.output
    assert home.settings.read_text() == "[jobs]\nhour = 7\n"


def test_import_keeps_the_new_macs_audit(cli, vault, tmp_path, new_mac):
    f = export(cli, tmp_path)
    home = new_mac()
    AuditLog(home.audit_log).append("something-before")
    assert cli("import", str(f), input=PASS + "\n").exit_code == 0
    kept = list(home.var_dir.glob("audit-before-import-*.log"))
    assert len(kept) == 1 and "something-before" in kept[0].read_text()


def test_import_is_refused_in_an_agent_session(cli, vault, tmp_path, new_mac, monkeypatch):
    f = export(cli, tmp_path)
    home = new_mac()
    monkeypatch.setenv("CLAUDECODE", "1")
    r = cli("import", str(f), input=PASS + "\n")
    assert r.exit_code == 1 and not home.manifest.exists()


def test_not_a_backup(cli, tmp_path, tok_home):
    f = tmp_path / "x"
    f.write_text("hello")
    r = cli("import", str(f), input=PASS + "\n")
    assert r.exit_code == 1 and "not a tok backup" in r.output


def test_config_symlinked_to_a_repo_is_followed_without_git(cli, vault, tmp_path, new_mac):
    repo = tmp_path / "dotfiles"
    vault.config_dir.rename(repo)
    vault.config_dir.symlink_to(repo)
    (repo / ".git").mkdir()
    (repo / ".git" / "HEAD").write_text("ref")
    f = export(cli, tmp_path)
    home = new_mac()
    assert cli("import", str(f), input=PASS + "\n").exit_code == 0
    assert value_of(cli, "svc") == V2 and not (home.config_dir / ".git").exists()


# ---- backup ----------------------------------------------------------------------------------


def test_backup_needs_a_folder(cli, vault):
    r = cli("backup")
    assert r.exit_code == 1 and "tok backup --to" in r.output


def test_backup_to_remembers_the_folder(cli, vault, tmp_path, new_mac):
    vault.settings.write_text("# mine\n[jobs]\nhour = 7\n")
    d = tmp_path / "disk"
    d.mkdir()
    r = cli("backup", "--to", str(d))
    assert r.exit_code == 0, r.output
    assert vault.settings.read_text().startswith("# mine\n[jobs]\nhour = 7\n")
    assert cli("backup").exit_code == 0
    files = sorted(d.iterdir())
    assert files and all(re.fullmatch(r"tokward-[0-9a-f]{8}-\d{8}T\d{6}Z(-\d+)?\.tokbackup", f.name)
                         for f in files)
    new_mac()
    assert cli("import", str(files[-1]), input=PASS + "\n").exit_code == 0


def test_backup_never_creates_a_missing_folder(cli, vault, tmp_path):
    """An unplugged disk must not turn into a folder on this one."""
    gone = tmp_path / "Volumes" / "Disk"
    assert cli("backup", "--to", str(gone)).exit_code == 1
    vault.settings.write_text(f'[backup]\ndir = "{gone}"\n')
    r = cli("backup")
    assert r.exit_code == 1 and "does not exist" in r.output and not gone.exists()


def test_backup_to_is_the_users_call(cli, vault, tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDECODE", "1")
    assert cli("backup", "--to", str(tmp_path)).exit_code == 1
    assert not vault.settings.exists()


def test_backup_keeps_the_newest(cli, vault, tmp_path):
    d = tmp_path / "disk"
    d.mkdir()
    vault.settings.write_text(f'[backup]\ndir = "{d}"\nkeep = 2\n')
    other = d / "tokward-00000000-20200101T000000Z.tokbackup"
    mine = d / "notes.txt"
    other.write_text("another vault")
    mine.write_text("x")
    ctx = Ctx.load()
    t = datetime(2026, 1, 1, tzinfo=UTC)
    made = [backup.run(ctx, t + timedelta(days=i))[0] for i in range(4)]
    assert [f.exists() for f in made] == [False, False, True, True]
    assert other.exists() and mine.exists()


def test_a_failed_backup_deletes_nothing(cli, vault, tmp_path, monkeypatch):
    d = tmp_path / "disk"
    d.mkdir()
    vault.settings.write_text(f'[backup]\ndir = "{d}"\nkeep = 1\n')
    first = backup.run(Ctx.load(), datetime(2026, 1, 1, tzinfo=UTC))[0]
    monkeypatch.setattr(backup, "atomic_write", lambda p, data, mode: p.write_bytes(data[:50]))
    with pytest.raises(backup.BackupError):
        backup.run(Ctx.load(), datetime(2026, 1, 2, tzinfo=UTC))
    assert list(d.iterdir()) == [first]


def rec(home, tmp_path):
    out = tmp_path / "notices.jsonl"
    make_plugin(home, "notify", "rec", f"cat >> {out}; echo >> {out}; echo '{{}}'")
    with home.settings.open("a") as f:
        f.write('\n[[notify]]\nplugin = "rec"\n')
    return lambda: out.read_text().splitlines() if out.exists() else []


def test_daily_job_backs_up_once_a_day(cli, vault, tmp_path):
    d = tmp_path / "disk"
    d.mkdir()
    vault.settings.write_text(f'[backup]\ndir = "{d}"\n')
    now = datetime.now().astimezone()
    for t in (now, now, now + timedelta(days=1)):
        jobs.run_due(Ctx.load(), t)
    assert len(list(d.iterdir())) == 2


def test_daily_job_without_a_folder_does_nothing(cli, vault):
    assert jobs.run_due(Ctx.load(), datetime.now().astimezone()) == []


def test_daily_job_reports_a_failing_backup_once(cli, vault, tmp_path):
    d = tmp_path / "disk"
    d.mkdir()
    vault.settings.write_text(f'[backup]\ndir = "{d}"\n')
    notices = rec(vault, tmp_path)
    now = datetime.now().astimezone()
    jobs.run_due(Ctx.load(), now)
    for f in d.iterdir():
        f.unlink()
    d.rmdir()
    for days in (1, 2):
        jobs.run_due(Ctx.load(), now + timedelta(days=days))
    assert [n for n in notices() if n] == []  # a disk may be unplugged for a while
    for days in (3, 4):
        jobs.run_due(Ctx.load(), now + timedelta(days=days))
    assert len([n for n in notices() if "backup" in n]) == 1
    d.mkdir()
    jobs.run_due(Ctx.load(), now + timedelta(days=5))
    assert len(list(d.iterdir())) == 1


def test_first_failing_backup_is_reported_at_once(cli, vault, tmp_path):
    vault.settings.write_text(f'[backup]\ndir = "{tmp_path / "gone"}"\n')
    notices = rec(vault, tmp_path)
    jobs.run_due(Ctx.load(), datetime.now().astimezone())
    assert len([n for n in notices() if "backup" in n]) == 1


@pytest.mark.parametrize("text", ['[backup]\ndir = 3\n', '[backup]\nkeep = 0\n', '[backup]\ndir = ""\n'])
def test_bad_settings_are_named(cli, vault, text):
    vault.settings.write_text(text)
    r = cli("backup")
    assert r.exit_code != 0 and "settings.toml:2" in r.output


def test_backup_and_restore_as_real_commands(cli, vault, tmp_path, new_mac):
    """The same through separate `tok` processes, the daily job included."""
    def tok(*args, input=""):
        return subprocess.run([sys.executable, "-m", "tokward.cli", *args], input=input,
                              capture_output=True, text=True, timeout=60)

    d = tmp_path / "disk"
    d.mkdir()
    r = tok("backup", "--to", str(d))
    assert r.returncode == 0, r.stderr
    first = next(d.iterdir())
    state = json.loads(vault.global_state_file.read_text())
    state["backup"]["last_ok"] = "2026-01-01T09:00:00+00:00"
    vault.global_state_file.write_text(json.dumps(state))
    assert tok("jobs", "run-due").returncode == 0
    files = list(d.iterdir())
    assert len(files) == 1 and files[0] != first  # of one day, the newer one stays
    home = new_mac()
    r = tok("import", str(files[0]), input=PASS + "\n")
    assert r.returncode == 0 and "restored 2 tokens" in r.stdout, r.stderr
    r = tok("run", "svc=T", "--no-mask", "--", "sh", "-c", 'printf %s "$T"')
    assert r.stdout == V2
    assert tok("audit", "verify").returncode == 0
    assert not home.problems()


# ---- found by the review: ways to lose data ---------------------------------------------------


def folder(vault, tmp_path, keep=14):
    d = tmp_path / "disk"
    d.mkdir()
    vault.settings.write_text(f'[backup]\ndir = "{d}"\nkeep = {keep}\n')
    return d


T0 = datetime(2026, 1, 1, 9, tzinfo=UTC)


def test_a_keychain_key_of_another_vault_makes_no_backup(cli, vault, tmp_path):
    """It would be locked with one key and signed with another: nobody could restore it."""
    d = folder(vault, tmp_path, keep=1)
    good = backup.run(Ctx.load(), T0)[0]
    vaultcrypt.keystore().put(vaultcrypt.account(vault), str(x25519.Identity.generate()))
    vaultcrypt.forget_identity()
    with pytest.raises(backup.BackupError, match="does not match"):
        backup.run(Ctx.load(), T0 + timedelta(days=1))
    assert list(d.iterdir()) == [good]


def test_a_new_vault_drops_a_stale_recovery_file(tok_home):
    """A passphrase file of another key would lock every backup for good."""
    tok_home.recovery_file.write_bytes(b"old")
    vaultcrypt.init(tok_home)
    assert not tok_home.recovery_file.exists()
    assert [f.read_bytes() for f in tok_home.vault_dir.glob(".recovery.old-*")] == [b"old"]


def test_a_token_added_during_the_import_survives(cli, vault, tmp_path, new_mac, monkeypatch):
    f = export(cli, tmp_path)
    home = new_mac()
    real = backup._inspect

    def add_meanwhile(*args):
        subprocess.run([sys.executable, "-m", "tokward.cli", "add", "fresh", "--stdin"],
                       input=V, text=True, check=True, capture_output=True)
        return real(*args)

    monkeypatch.setattr(backup, "_inspect", add_meanwhile)
    r = cli("import", str(f), input=PASS + "\n")
    assert r.exit_code == 1 and "already" in r.output
    assert value_of(cli, "fresh") == V


@pytest.mark.parametrize("at", [1, 2])
def test_an_import_killed_during_the_swap_can_be_repeated(cli, vault, tmp_path, new_mac,
                                                          monkeypatch, at):
    f = export(cli, tmp_path)
    home = new_mac()
    home.ensure()
    real, calls = os.rename, []

    class Killed(BaseException):
        pass

    def rename(src, dst):
        calls.append(dst)
        if len(calls) == at:
            raise Killed
        if len(calls) > at:
            raise Killed  # a killed process rolls nothing back
        real(src, dst)

    with monkeypatch.context() as mp:
        mp.setattr(backup.os, "rename", rename)
        mp.setattr(backup.shutil, "rmtree", lambda *a, **k: None)
        mp.setattr(vaultcrypt.FileKeystore, "delete", lambda *a: None)
        with pytest.raises(BaseException):
            backup.restore(home, f.read_bytes(), PASS)
    vaultcrypt.forget_identity()
    r = cli("import", str(f), input=PASS + "\n")
    assert r.exit_code == 0, r.output
    assert value_of(cli, "svc") == V2
    assert [x.name for x in home.root.parent.iterdir() if "import" in x.name] == []


def test_a_failed_swap_puts_everything_back(cli, vault, tmp_path, new_mac, monkeypatch):
    f = export(cli, tmp_path)
    home = new_mac()
    home.ensure()
    vaultcrypt.init(home)
    key = vaultcrypt.keystore().get(vaultcrypt.account(home))
    real, calls = os.rename, []

    def rename(src, dst):
        calls.append(dst)
        if len(calls) == 2:
            raise OSError("disk full")
        real(src, dst)

    monkeypatch.setattr(backup.os, "rename", rename)
    assert cli("import", str(f), input=PASS + "\n").exit_code == 1
    assert vaultcrypt.keystore().get(vaultcrypt.account(home)) == key
    assert vaultcrypt.initialised(home)


def test_a_value_on_an_unplugged_disk_fails_the_backup(cli, vault, tmp_path):
    value = vault.token_file("svc")
    value.unlink()
    value.symlink_to(tmp_path / "gone" / "svc.tkn")
    r = cli("export", str(tmp_path / "x"))
    assert r.exit_code == 1 and "svc.tkn" in r.output and not (tmp_path / "x").exists()


def test_an_unreadable_directory_fails_the_backup(cli, vault, tmp_path):
    make_plugin(vault, "check", "mine", "echo '{}'")
    (vault.plugins_dir / "check").chmod(0)
    try:
        r = cli("export", str(tmp_path / "x"))
    finally:
        (vault.plugins_dir / "check").chmod(0o700)
    assert r.exit_code == 1 and not (tmp_path / "x").exists()


def test_a_directory_and_a_link_to_it_are_both_kept(cli, vault, tmp_path, new_mac):
    (vault.templates_dir / "a.conf").write_text("{{ token }}")
    (vault.config_dir / "current").symlink_to(vault.templates_dir)
    (vault.templates_dir / "loop").symlink_to(vault.config_dir)
    f = export(cli, tmp_path)
    home = new_mac()
    assert cli("import", str(f), input=PASS + "\n").exit_code == 0
    assert (home.templates_dir / "a.conf").is_file() and (home.config_dir / "current" / "a.conf").is_file()


def test_a_missing_value_warns_and_keeps_older_backups(cli, vault, tmp_path):
    folder(vault, tmp_path, keep=1)
    first = backup.run(Ctx.load(), T0)[0]
    vault.token_file("svc").unlink()
    r = cli("backup")
    assert r.exit_code == 0 and "svc has no value" in r.output
    assert first.exists()


def test_many_tokens_under_a_low_file_limit(cli, vault, tmp_path):
    names = [f"t{i}" for i in range(120)]
    with vault.manifest.open("a") as f:
        f.write("".join(f"[tokens.{n}]\n" for n in names))
    for n in names:
        shutil.copy(vault.token_file("svc"), vault.token_file(n))
    code = ("import resource,sys; from tokward.cli import app;"
            "resource.setrlimit(resource.RLIMIT_NOFILE,"
            " (64, resource.getrlimit(resource.RLIMIT_NOFILE)[1])); app()")
    r = subprocess.run([sys.executable, "-c", code, "export", str(tmp_path / "x")],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr


def test_many_backups_in_one_day_leave_the_older_days(cli, vault, tmp_path):
    folder(vault, tmp_path, keep=3)
    days = [backup.run(Ctx.load(), T0 + timedelta(days=i))[0] for i in range(3)]
    for i in range(5):
        last = backup.run(Ctx.load(), T0 + timedelta(days=2, minutes=i + 1))[0]
    assert [f.exists() for f in days] == [True, True, False] and last.exists()


def test_two_macs_share_a_folder(cli, vault, tmp_path, new_mac):
    d = folder(vault, tmp_path, keep=2)
    mine = [backup.run(Ctx.load(), T0 + timedelta(days=i))[0] for i in range(2)]
    new_mac()
    assert cli("import", str(mine[-1]), input=PASS + "\n").exit_code == 0
    for i in range(2, 5):
        backup.run(Ctx.load(), T0 + timedelta(days=i))
    assert all(f.exists() for f in mine) and len(list(d.iterdir())) == 4


def test_a_corrupt_state_file_does_not_stop_the_daily_backup(cli, vault, tmp_path):
    d = folder(vault, tmp_path)
    vault.global_state_file.write_text("{broken")
    jobs.run_due(Ctx.load(), datetime.now().astimezone())
    assert len(list(d.iterdir())) == 1


def test_a_job_that_cannot_start_says_so(cli, vault, monkeypatch):
    sent = []
    monkeypatch.setattr(sys, "argv", ["tok", "jobs", "run-due"])
    monkeypatch.setattr(MacSystem, "notify", lambda self, title, message: sent.append(message))
    vault.settings.write_text("[backup\n")
    assert cli("jobs", "run-due").exit_code != 0
    assert len(sent) == 1 and "settings.toml" in sent[0]


def test_an_old_backup_that_cannot_be_deleted_is_no_failure(cli, vault, tmp_path, monkeypatch):
    folder(vault, tmp_path, keep=1)
    now = datetime.now().astimezone()
    old = backup.run(Ctx.load(), now - timedelta(days=1))[0]
    real = Path.unlink

    def unlink(self, *a, **k):
        if self == old:
            raise PermissionError("no")
        real(self, *a, **k)

    monkeypatch.setattr(Path, "unlink", unlink)
    assert backup.due(Ctx.load(), now) is None
    assert backup._last_ok(Ctx.load(), now) == now.date()


def test_a_folder_inside_a_linked_config_is_refused(cli, vault, tmp_path):
    repo = tmp_path / "dotfiles"
    vault.config_dir.rename(repo)
    vault.config_dir.symlink_to(repo)
    (repo / "backups").mkdir()
    r = cli("backup", "--to", str(repo / "backups"))
    assert r.exit_code == 1 and "tok home" in r.output


def test_tok_home_in_other_letter_case_is_refused(cli, vault):
    other = vault.root.with_name(vault.root.name.upper())
    if not other.exists():
        pytest.skip("case-sensitive disk")
    assert cli("export", str(other / "x")).exit_code == 1


def test_the_first_backup_knows_its_folder(cli, vault, tmp_path, new_mac):
    d = tmp_path / "disk"
    d.mkdir()
    assert cli("backup", "--to", str(d)).exit_code == 0
    home = new_mac()
    assert cli("import", str(next(d.iterdir())), input=PASS + "\n").exit_code == 0
    assert "[backup]" in home.settings.read_text()


def test_a_failed_first_backup_leaves_the_settings(cli, vault, tmp_path):
    d = tmp_path / "disk"
    d.mkdir()
    vault.recovery_file.unlink()
    assert cli("backup", "--to", str(d)).exit_code == 1
    assert not vault.settings.exists()


def test_maps_that_cannot_be_written_are_a_warning(cli, vault, tmp_path, new_mac, monkeypatch):
    f = export(cli, tmp_path)
    new_mac()

    def fail(*_):
        raise OSError("no")

    monkeypatch.setattr(backup.tokenops, "regenerate_maps", fail)
    r = cli("import", str(f), input=PASS + "\n")
    assert r.exit_code == 0 and "restored 2 tokens" in r.output and "tok setup" in r.output


# ---- found by the second review ----------------------------------------------------------------


def test_values_of_another_vault_warn_and_keep_older_backups(cli, vault, tmp_path):
    folder(vault, tmp_path, keep=1)
    first, _ = backup.run(Ctx.load(), T0)
    other = x25519.Identity.generate()
    vault.token_file("svc").write_bytes(encrypt(b"x", [other.to_public()]))
    _, warnings = backup.run(Ctx.load(), T0 + timedelta(days=1))
    assert "svc.tkn does not open" in warnings[0] and first.exists()


def test_an_incomplete_daily_backup_is_reported_once(cli, vault, tmp_path):
    folder(vault, tmp_path)
    notices = rec(vault, tmp_path)
    vault.token_file("svc").unlink()
    now = datetime.now().astimezone()
    for i in range(3):
        jobs.run_due(Ctx.load(), now + timedelta(days=i))
    assert len([n for n in notices() if "incomplete" in n]) == 1


def test_a_retired_token_without_a_value_is_fine(cli, vault, tmp_path):
    folder(vault, tmp_path)
    assert cli("edit", "svc", "retired=true").exit_code == 0
    vault.token_file("svc").unlink()
    assert backup.run(Ctx.load(), T0)[1] == []


def test_a_corrupt_state_file_is_set_aside_once(cli, vault, tmp_path):
    d = folder(vault, tmp_path, keep=2)
    vault.global_state_file.write_text("{broken")
    for i in range(4):
        backup.run(Ctx.load(), T0 + timedelta(days=i))
    assert len(list(d.iterdir())) == 2
    assert len(list(vault.state_dir.glob("*.corrupt-*"))) == 1


def test_a_copied_home_does_not_touch_the_originals_backups(cli, vault, tmp_path, monkeypatch):
    folder(vault, tmp_path, keep=1)
    first, _ = backup.run(Ctx.load(), T0)
    key = vaultcrypt.keystore().get(vaultcrypt.account(vault))
    copy = tmp_path / "copy"
    shutil.copytree(vault.root, copy)
    monkeypatch.setenv("TOK_HOME", str(copy))
    vaultcrypt.keystore().put(vaultcrypt.account(TokHome.from_env()), key)
    backup.run(Ctx.load(), T0 + timedelta(minutes=1))
    assert first.exists()


def test_days_are_local_days(cli, vault, tmp_path, monkeypatch):
    """1 July 09:00 and 2 July 00:30 in Prague are one day in UTC."""
    folder(vault, tmp_path)
    monkeypatch.setenv("TZ", "Europe/Prague")
    time.tzset()
    try:
        made = [backup.run(Ctx.load(), datetime(2026, 7, d, h, m, tzinfo=UTC))[0]
                for d, h, m in ((1, 7, 0), (1, 22, 30))]
    finally:
        monkeypatch.delenv("TZ")
        time.tzset()
    assert all(f.exists() for f in made)


def test_import_keeps_a_key_whose_vault_is_elsewhere(cli, vault, tmp_path, new_mac):
    f = export(cli, tmp_path)
    home = new_mac()
    vaultcrypt.keystore().put(vaultcrypt.account(home), key := str(x25519.Identity.generate()))
    r = cli("import", str(f), input=PASS + "\n")
    assert r.exit_code == 1 and "another TOK_HOME" in r.output
    assert vaultcrypt.keystore().get(vaultcrypt.account(home)) == key


def test_import_over_an_unreadable_directory_is_refused(cli, vault, tmp_path, new_mac):
    f = export(cli, tmp_path)
    home = new_mac()
    home.ensure()
    make_plugin(home, "check", "mine", "x")
    (home.plugins_dir / "check").chmod(0)
    try:
        r = cli("import", str(f), input=PASS + "\n")
    finally:
        (home.plugins_dir / "check").chmod(0o700)
    assert r.exit_code == 1 and "cannot read" in r.output


def test_an_add_waiting_for_its_value_keeps_the_imported_tokens(cli, vault, tmp_path, new_mac):
    f = export(cli, tmp_path)
    new_mac()
    waiting = subprocess.Popen([sys.executable, "-m", "tokward.cli", "add", "fresh", "--stdin"],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True)
    time.sleep(1.5)
    assert cli("import", str(f), input=PASS + "\n").exit_code == 0
    out, _ = waiting.communicate(V + "\n", timeout=30)
    assert waiting.returncode == 0, out
    assert set(Ctx.load().manifest.tokens) == {"svc", "pw", "fresh"}


def test_a_manifest_changed_meanwhile_is_not_overwritten(cli, vault):
    ctx = Ctx.load()
    assert cli("edit", "svc", "description=other").exit_code == 0
    with pytest.raises(ManifestError, match="changed while"):
        ctx.manifest.save()
    assert "other" in vault.manifest.read_text()
