"""Fixes from the final review of the encrypted vault (each reproduced here first)."""

import subprocess
import tempfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tokward import vaultcrypt
from tokward.cli import app
from tokward.vaultcrypt import FileKeystore, VaultLocked, is_sealed

V = "TESTVALUE_abcdefghij0123"


@pytest.fixture
def cli():
    runner = CliRunner()

    def invoke(*args, input=None):
        return runner.invoke(app, list(args), input=input)

    return invoke


def value_of(cli, name):
    out = Path(tempfile.mkdtemp()) / "out"
    r = cli("run", f"{name}=T", "--", "sh", "-c", f'printf %s "$T" > {out}')
    assert r.exit_code == 0, r.output
    return out.read_text()


def identity_of(home):
    return vaultcrypt.keystore().get(vaultcrypt.account(home))


# 1 (critical): a lost vault/.recipient must never lead to a new key over the old one


def test_init_refuses_when_keystore_has_identity(tok_home):
    vaultcrypt.init(tok_home)
    saved = identity_of(tok_home)
    tok_home.recipient_file.unlink()
    with pytest.raises(FileExistsError) as e:
        vaultcrypt.init(tok_home)
    assert "tok vault recover" in str(e.value)
    assert identity_of(tok_home) == saved


def test_init_refuses_when_sealed_files_exist(cli, tok_home):
    vaultcrypt.init(tok_home)
    cli("add", "svc", "--stdin", input=V + "\n")
    tok_home.recipient_file.unlink()
    vaultcrypt.keystore().delete(vaultcrypt.account(tok_home))
    vaultcrypt.forget_identity()
    with pytest.raises(FileExistsError):
        vaultcrypt.init(tok_home)
    assert identity_of(tok_home) is None


def test_setup_after_lost_recipient_keeps_key(cli, tok_home):
    vaultcrypt.init(tok_home)
    cli("add", "svc", "--stdin", input=V + "\n")
    saved = identity_of(tok_home)
    tok_home.recipient_file.unlink()
    r = cli("setup", "--only", "vault", "--yes")
    assert identity_of(tok_home) == saved
    assert "tok vault recover" in r.output
    vaultcrypt.forget_identity()
    assert value_of(cli, "svc") == V


def test_recover_rewrites_missing_recipient(cli, tok_home):
    vaultcrypt.init(tok_home)
    cli("add", "svc", "--stdin", input=V + "\n")
    saved = identity_of(tok_home)
    public = tok_home.recipient_file.read_text()
    tok_home.recipient_file.unlink()
    vaultcrypt.keystore().delete(vaultcrypt.account(tok_home))
    vaultcrypt.forget_identity()
    r = cli("vault", "recover", input=saved + "\n")
    assert r.exit_code == 0, r.output
    assert tok_home.recipient_file.read_text() == public
    assert value_of(cli, "svc") == V


def test_recover_without_recipient_rejects_key_that_opens_nothing(cli, tok_home):
    from pyrage import x25519
    vaultcrypt.init(tok_home)
    cli("add", "svc", "--stdin", input=V + "\n")
    tok_home.recipient_file.unlink()
    r = cli("vault", "recover", input=str(x25519.Identity.generate()) + "\n")
    assert r.exit_code != 0
    assert "does not open" in r.output
    assert not tok_home.recipient_file.exists()


# 2: init verifies that the keystore really holds the key before anything is sealed


class _Forgetful(FileKeystore):
    def put(self, account, identity):  # claims success, stores nothing
        return None


def test_init_checks_the_keystore_write(tok_home, tmp_path, monkeypatch):
    monkeypatch.setattr(vaultcrypt, "keystore", lambda: _Forgetful(tmp_path / "ks.json"))
    with pytest.raises(OSError):
        vaultcrypt.init(tok_home)
    assert not vaultcrypt.initialised(tok_home)


# 3: a locked Keychain is not reported as a missing key


@pytest.mark.parametrize("code, missing", [(44, True), (51, False), (36, False)])
def test_keychain_get_tells_locked_from_missing(monkeypatch, code, missing):
    monkeypatch.setattr(vaultcrypt.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
        a, code, "", "security: SecKeychainSearchCopyNext: ..."))
    store = vaultcrypt.KeychainKeystore()
    if missing:
        assert store.get("acct") is None
    else:
        with pytest.raises(VaultLocked) as e:
            store.get("acct")
        assert "locked or unavailable" in str(e.value)


def test_setup_check_reports_locked_keychain(cli, tok_home, monkeypatch):
    vaultcrypt.init(tok_home)

    class Locked(FileKeystore):
        def get(self, account):
            raise VaultLocked("the Keychain is locked or unavailable")

    monkeypatch.setattr(vaultcrypt, "keystore", lambda: Locked(Path("/nonexistent")))
    r = cli("setup", "--check", "--only", "vault")
    assert r.exit_code == 1
    assert "locked or unavailable" in r.output
    assert "Traceback" not in r.output


# 4: a password needs the vault key for its fingerprint: a clear error, not a traceback


def test_password_add_without_key_is_clear(cli, tok_home):
    vaultcrypt.init(tok_home)
    cli("add", "pw0", "--kind", "password", "--stdin", input="first pw\n")
    vaultcrypt.keystore().delete(vaultcrypt.account(tok_home))
    vaultcrypt.forget_identity()
    r = cli("add", "pw", "--kind", "password", "--stdin", input="hunter2 x\n")
    assert r.exit_code != 0
    assert "tok vault recover" in r.output and "Traceback" not in r.output
    assert not tok_home.token_file("pw").exists()


# 5: template backups are always sealed, so a plain token with a template is not "pending"


def test_plain_token_template_backup_not_pending(cli, tok_home, tmp_path):
    vaultcrypt.init(tok_home)
    tok_home.recovery_confirmed.parent.mkdir(parents=True, exist_ok=True)
    tok_home.recovery_confirmed.touch()
    (tok_home.templates_dir / "svc.tmpl").write_text("token={{ token }}\n")
    target = tmp_path / "app.conf"
    target.write_text("hand written\n")
    cli("add", "svc", "--stdin", input=V + "\n")
    cli("edit", "svc", "storage=plain")
    cli("expose", "add", "svc", "template", f"target={target}", "source=svc.tmpl")
    assert cli("expose", "apply", "svc", "--force").exit_code == 0
    r = cli("setup", "--check", "--only", "vault")
    assert r.exit_code == 0, r.output
    assert "nothing to convert" in cli("vault", "sync").output


# 6: `tok expose apply` after a hand-added ssh-config expose makes the key plain first


def test_expose_apply_unseals_hand_added_ssh_config(cli, tok_home, make_ssh_key):
    vaultcrypt.init(tok_home)
    key = make_ssh_key()
    cli("add", "k", "--kind", "ssh-key", "--from-file", str(key))
    assert is_sealed(tok_home.token_file("k").read_bytes())
    with tok_home.manifest.open("a") as f:
        f.write('\n[[tokens.k.expose]]\nplugin = "ssh-config"\nhost = "github.com"\n')
    r = cli("expose", "apply", "k")
    assert r.exit_code == 0, r.output
    assert tok_home.token_file("k").read_bytes() == key.read_bytes()
