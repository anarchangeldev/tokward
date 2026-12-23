import shutil
import subprocess
from pathlib import Path

import pytest

from tokward import kinds
from tokward.values import InvalidValue


@pytest.fixture
def scratch(tmp_path):
    """Where a candidate key is checked (vault/.scratch in a tok home)."""
    return tmp_path / "scratch"

def _keygen(path, passphrase=""):
    if shutil.which("ssh-keygen") is None:
        pytest.skip("ssh-keygen not available")
    subprocess.run(
        ["ssh-keygen", "-q", "-t", "ed25519", "-N", passphrase, "-C", "", "-f", str(path)],
        check=True,
    )


@pytest.fixture
def key_text(tmp_path):
    _keygen(tmp_path / "k")
    return (tmp_path / "k").read_text()


@pytest.fixture
def protected_key_text(tmp_path):
    _keygen(tmp_path / "p", "secret")
    return (tmp_path / "p").read_text()


@pytest.fixture
def pub_text(tmp_path):
    _keygen(tmp_path / "k")
    return (tmp_path / "k.pub").read_text()


def test_kinds_constant():
    assert kinds.KINDS == ("token", "password", "ssh-key")


def test_password_keeps_spaces_drops_one_line_end():
    assert kinds.normalize("password", "  p w  \r\n") == "  p w  "


def test_password_refuses_multiline_and_empty():
    for bad in ("a\nb", "\n", "", "a\rb"):
        with pytest.raises(InvalidValue):
            kinds.normalize("password", bad)


def test_password_refuses_whitespace_only():
    for bad in (" ", "   \n", "\t \r\n"):
        with pytest.raises(InvalidValue, match="only whitespace") as e:
            kinds.normalize("password", bad)
        assert repr(bad.rstrip("\r\n")) not in str(e.value)


def test_token_unchanged():
    assert kinds.normalize("token", "  abc \n") == "abc"


def test_ssh_key_gets_exactly_one_final_newline(key_text, scratch):
    norm = kinds.normalize("ssh-key", key_text, scratch)
    assert kinds.normalize("ssh-key", key_text.rstrip("\n"), scratch).endswith("KEY-----\n")
    assert kinds.normalize("ssh-key", key_text + "\n\n", scratch) == norm


def test_ssh_key_crlf_converted(key_text, scratch):
    crlf = key_text.replace("\n", "\r\n")
    assert kinds.normalize("ssh-key", crlf, scratch) == kinds.normalize("ssh-key", key_text,
                                                                         scratch)


def test_ssh_key_info(key_text, scratch):
    t, fp = kinds.ssh_key_info(key_text, scratch)
    assert t == "ED25519" and fp.startswith("SHA256:")


def test_passphrase_key_accepted(protected_key_text, scratch):
    t, fp = kinds.ssh_key_info(protected_key_text, scratch)
    assert t == "ED25519" and fp.startswith("SHA256:")


def test_public_key_and_garbage_refused(pub_text, scratch):
    for bad in (pub_text, "hello"):
        with pytest.raises(InvalidValue) as e:
            kinds.normalize("ssh-key", bad, scratch)
        assert bad.strip() not in str(e.value)


def test_secret_parts_skip_armor(key_text, scratch):
    value = kinds.normalize("ssh-key", key_text, scratch)
    parts = kinds.secret_parts("ssh-key", value)
    assert parts[0] == value
    assert len(parts) > 1
    assert not any(p.startswith("-----") for p in parts[1:])
    assert all(p for p in parts)


def test_secret_parts_plain_kinds():
    assert kinds.secret_parts("token", "abc") == ["abc"]
    assert kinds.secret_parts("password", " p w ") == [" p w "]


def test_display(key_text, tmp_path, scratch):
    assert kinds.display("password", "x" * 40) == "****"
    assert kinds.display("token", "SAMPLExFfGF0abcdefgh0C19") == "SAMPL…0C19"
    key_file = tmp_path / "k.tkn"
    key_file.write_text(kinds.normalize("ssh-key", key_text, scratch))
    key_file.chmod(0o600)
    assert kinds.display("ssh-key", key_text, key_file=key_file).startswith("ED25519 SHA256:")
    assert kinds.display("ssh-key", key_text) == "ssh key (unreadable)"
    cached = {"type": "ED25519", "fingerprint": "SHA256:cached"}
    assert kinds.display("ssh-key", key_text, key_file=key_file, cached=cached) == (
        "ED25519 SHA256:cached")


def test_with_ssh_key_records_type_and_fingerprint(key_text, tmp_path, scratch):
    key_file = tmp_path / "k.tkn"
    key_file.write_text(key_text)
    key_file.chmod(0o600)
    v = kinds.with_ssh_key({"fingerprint": "abc"}, "ssh-key", key_file)
    assert v["ssh_key"] == dict(zip(("type", "fingerprint"),
                                    kinds.ssh_key_info(key_text, scratch)))
    assert kinds.with_ssh_key({"fingerprint": "abc"}, "token", key_file) == {"fingerprint": "abc"}


def test_check_copy_lives_in_scratch_and_is_removed(key_text, monkeypatch, scratch):
    seen = []
    real = kinds.subprocess.run

    def spy(argv, **kw):
        path = Path(argv[argv.index("-f") + 1])
        seen.append((path, path.exists(), oct(path.parent.stat().st_mode & 0o777)))
        return real(argv, **kw)

    monkeypatch.setattr(kinds.subprocess, "run", spy)
    kinds.normalize("ssh-key", key_text, scratch)
    assert seen and all(p.is_relative_to(scratch) and existed and mode == "0o700"
                        for p, existed, mode in seen)
    assert oct(scratch.stat().st_mode & 0o777) == "0o700"
    assert list(scratch.iterdir()) == []


def test_ssh_key_needs_a_scratch_dir(key_text):
    with pytest.raises(TypeError):
        kinds.normalize("ssh-key", key_text)


def test_missing_ssh_keygen_is_reported_not_misdiagnosed(monkeypatch, scratch):
    monkeypatch.setenv("PATH", "")
    with pytest.raises(InvalidValue, match="ssh-keygen not found") as e:
        kinds.ssh_key_info("-----BEGIN OPENSSH PRIVATE KEY-----\nsecretbody\n", scratch)
    assert "secretbody" not in str(e.value)


def test_ssh_keygen_timeout_is_reported(monkeypatch, scratch):
    def boom(*a, **k):
        raise subprocess.TimeoutExpired("ssh-keygen", 10)

    monkeypatch.setattr(kinds.subprocess, "run", boom)
    with pytest.raises(InvalidValue, match="timed out"):
        kinds.ssh_key_info("x\n", scratch)


def test_unencodable_value_is_invalid_not_a_crash(scratch):
    with pytest.raises(InvalidValue):
        kinds.ssh_key_info("\ud800", scratch)


def test_display_says_why_ssh_keygen_is_unavailable(monkeypatch, tmp_path):
    key_file = tmp_path / "k.tkn"
    key_file.write_text("secretbody\n")
    monkeypatch.setenv("PATH", "")
    assert kinds.display("ssh-key", "secretbody\n", key_file=key_file) == (
        "ssh key (ssh-keygen not found)")

    def boom(*a, **k):
        raise subprocess.TimeoutExpired("ssh-keygen", 10)

    monkeypatch.setattr(kinds.subprocess, "run", boom)
    shown = kinds.display("ssh-key", "secretbody\n", key_file=key_file)
    assert shown == "ssh key (ssh-keygen timed out)" and "secretbody" not in shown


def test_unwritable_scratch_is_not_reported_as_missing_ssh_keygen(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("")
    with pytest.raises(InvalidValue) as e:
        kinds.ssh_key_info("x\n", blocker / "scratch")
    assert "could not check the SSH key" in str(e.value)
