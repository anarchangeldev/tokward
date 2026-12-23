import pytest

from tokward.values import InvalidValue, fingerprint, mask, normalize_value


def test_normalize_strips_trailing_newlines_and_spaces():
    for raw in ["abc\n", "abc\r\n", "  abc  ", "\tabc\n\n"]:
        assert normalize_value(raw) == "abc"


def test_normalize_rejects_empty_and_inner_newline():
    for raw in ["", "  \n", "ab\ncd", "ab\rcd"]:
        with pytest.raises(InvalidValue):
            normalize_value(raw)


def test_fingerprint_is_12_hex_of_sha256():
    assert fingerprint("abc") == "ba7816bf8f01"


def test_mask_long_and_short():
    assert mask("SAMPLExFfGF0abcdefgh0C19") == "SAMPL…0C19"
    assert mask("short") == "****"


def test_password_fingerprint_is_keyed(tok_home):
    import stat

    from tokward.values import fingerprint_for

    fp = fingerprint_for(tok_home, "password", "abc")
    assert fp != fingerprint("abc") and len(fp) == 12
    assert fingerprint_for(tok_home, "password", "abc") == fp  # the key is reused
    assert stat.S_IMODE(tok_home.fingerprint_key.stat().st_mode) == 0o600
    assert len(tok_home.fingerprint_key.read_bytes()) == 32
    assert fingerprint_for(tok_home, "token", "abc") == fingerprint("abc")
    assert fingerprint_for(tok_home, "ssh-key", "abc") == fingerprint("abc")
    assert tok_home.problems() == []
    tok_home.fingerprint_key.chmod(0o644)
    assert tok_home.ensure() == ["fixed permissions 0644 -> 0600: vault/.fingerprint-key"]
