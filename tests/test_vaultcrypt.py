import shutil
import subprocess

import pytest

from tokward import vaultcrypt
from tokward.vaultcrypt import SEAL_HEADER, VaultLocked

KEY_CRLF = (b"-----BEGIN OPENSSH PRIVATE KEY-----\r\nb3BlbnNzaC1rZXktdjEAAAAA\r\n"
            b"-----END OPENSSH PRIVATE KEY-----\r\n")


@pytest.fixture
def vault(tok_home):
    vaultcrypt.init(tok_home)
    return tok_home


@pytest.mark.parametrize("value", [b"  pass word  ", KEY_CRLF])
def test_seal_open_roundtrip_bytes_exact(vault, value):
    sealed = vaultcrypt.seal(vault, value)
    assert sealed.startswith(SEAL_HEADER)
    assert value not in sealed
    assert vaultcrypt.is_sealed(sealed)
    vaultcrypt.forget_identity()
    assert vaultcrypt.open_bytes(vault, sealed) == value


def test_open_plain_passthrough(vault):
    assert not vaultcrypt.is_sealed(b"ghp_plain")
    assert vaultcrypt.open_bytes(vault, b"ghp_plain") == b"ghp_plain"


def test_read_file(vault, tmp_path):
    path = tmp_path / "x.tkn"
    path.write_bytes(vaultcrypt.seal(vault, b"v"))
    assert vaultcrypt.read_file(vault, path) == b"v"


def test_seal_needs_no_keystore(vault):
    vaultcrypt.keystore().delete(vaultcrypt.account(vault))
    vaultcrypt.forget_identity()
    sealed = vaultcrypt.seal(vault, b"secret")
    with pytest.raises(VaultLocked) as e:
        vaultcrypt.open_bytes(vault, sealed)
    assert "tok vault recover" in str(e.value)
    assert "secret" not in str(e.value)


def test_init_refuses_twice(vault):
    assert vaultcrypt.initialised(vault)
    with pytest.raises(FileExistsError):
        vaultcrypt.init(vault)


def test_not_initialised(tok_home):
    assert not vaultcrypt.initialised(tok_home)
    with pytest.raises(vaultcrypt.NoVault):
        vaultcrypt.seal(tok_home, b"x")


def test_init_returns_identity_and_keeps_it(tok_home):
    identity = vaultcrypt.init(tok_home)
    assert identity.startswith("AGE-SECRET-KEY-")
    assert vaultcrypt.keystore().get(vaultcrypt.account(tok_home)) == identity
    assert identity not in tok_home.recipient_file.read_text()


def test_keystore_file_mode(tok_home, tmp_path):
    vaultcrypt.init(tok_home)
    assert (tmp_path / "keystore.json").stat().st_mode & 0o777 == 0o600


def test_identity_not_in_argv(monkeypatch):
    calls = []

    def fake_run(args, **kw):
        calls.append((args, kw))
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(vaultcrypt.subprocess, "run", fake_run)
    vaultcrypt.KeychainKeystore().put("acct", "AGE-SECRET-KEY-1SECRET")
    (args, kw), = calls
    assert not any("SECRET" in a for a in args)
    assert "AGE-SECRET-KEY-1SECRET" in kw["input"]


@pytest.mark.keychain
def test_keychain_roundtrip(tmp_path, monkeypatch):
    if shutil.which("security") is None:
        pytest.skip("security not available")
    kc = tmp_path / "t.keychain-db"
    subprocess.run(["security", "create-keychain", "-p", "pw", str(kc)], check=True)
    try:
        subprocess.run(["security", "unlock-keychain", "-p", "pw", str(kc)], check=True)
        monkeypatch.setenv("TOK_KEYCHAIN", str(kc))
        store = vaultcrypt.KeychainKeystore()
        assert store.get("acct") is None
        store.put("acct", "AGE-SECRET-KEY-1X")
        assert store.get("acct") == "AGE-SECRET-KEY-1X"
        store.put("acct", "AGE-SECRET-KEY-1Y")
        assert store.get("acct") == "AGE-SECRET-KEY-1Y"
        store.delete("acct")
        assert store.get("acct") is None
    finally:
        subprocess.run(["security", "delete-keychain", str(kc)], check=False)
