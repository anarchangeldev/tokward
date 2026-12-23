import stat
from datetime import UTC, datetime

import pytest

from tokward import redact, storage
from tokward.storage import PlainStorage, TokenMissing
from tokward.values import fingerprint


@pytest.fixture
def st(tok_home):
    return PlainStorage(tok_home)


def mode(p):
    return stat.S_IMODE(p.stat().st_mode)


def test_write_new_and_read(st, tok_home):
    st.write_new("a", "v1")
    assert st.exists("a")
    assert st.read("a") == "v1"
    assert st.names() == ["a"]
    assert mode(tok_home.token_file("a")) == 0o600


def test_write_new_refuses_existing(st):
    st.write_new("a", "v1")
    with pytest.raises(FileExistsError):
        st.write_new("a", "v2")
    assert st.read("a") == "v1"


def test_promote_archives_displaced_as_replaced(st):
    st.write_new("a", "old")
    st.write_staging("a", "new")
    assert st.read_staging("a") == "new"
    entry = st.promote("a")
    assert entry.reason == "replaced"
    assert entry.fingerprint == fingerprint("old")
    assert st.read("a") == "new"
    assert st.read_staging("a") is None
    assert st.read_version("a", entry.id) == "old"


def test_promote_first_activation_returns_none(st):
    st.write_staging("a", "new")
    assert st.promote("a") is None
    assert st.read("a") == "new"
    assert st.versions("a") == []


def test_promote_missing_staging_raises(st):
    st.write_new("a", "old")
    with pytest.raises(FileNotFoundError):
        st.promote("a")
    assert st.read("a") == "old"


def test_archive_staging_rejected_keeps_value(st):
    st.write_staging("a", "cand")
    entry = st.archive_staging("a", "rejected")
    assert entry.reason == "rejected"
    assert st.read_staging("a") is None
    assert st.read_version("a", entry.id) == "cand"


def test_timestamp_collision_gets_suffix(st, monkeypatch):
    t = datetime(2026, 11, 2, 10, 0, 0, tzinfo=UTC)
    monkeypatch.setattr(storage, "_now", lambda: t)
    ids = [st.archive_value("a", f"v{i}", "replaced").id for i in range(3)]
    stamp = "20261102T100000Z"
    assert ids == [stamp, f"{stamp}-1", f"{stamp}-2"]
    assert [e.id for e in st.versions("a")] == [f"{stamp}-2", f"{stamp}-1", stamp]
    assert st.versions("a")[0].ts == t


def test_versions_newest_first_and_reasons(st, monkeypatch):
    times = iter(datetime(2026, 11, 2, 10, 0, s, tzinfo=UTC) for s in (1, 2))
    monkeypatch.setattr(storage, "_now", lambda: next(times))
    st.archive_value("a", "x", "restored-from")
    st.archive_value("a", "y", "rejected")
    assert [e.reason for e in st.versions("a")] == ["rejected", "restored-from"]


def test_read_version_by_id_and_fingerprint_prefix(st):
    e = st.archive_value("a", "secret-one", "replaced")
    assert st.read_version("a", e.id) == "secret-one"
    assert st.read_version("a", e.fingerprint[:6]) == "secret-one"
    with pytest.raises(TokenMissing):
        st.read_version("a", "ffffff0")
    with pytest.raises(ValueError):
        st.read_version("a", e.fingerprint[:5])


def test_ambiguous_fingerprint_prefix(st, monkeypatch):
    st.archive_value("a", "one", "replaced")
    st.archive_value("a", "two", "replaced")
    monkeypatch.setattr(storage, "fingerprint_for", lambda home, kind, v: "abcdef" + v)
    with pytest.raises(ValueError, match="ambiguous"):
        st.read_version("a", "abcdef")


def test_read_missing_raises_token_missing(st):
    with pytest.raises(TokenMissing):
        st.read("nope")


def test_read_registers_for_redaction(st):
    st.write_new("a", "s3cr3t-value-xyz")
    st.read("a")
    assert redact.redact("x s3cr3t-value-xyz") == "x ***"


def test_archive_files_are_0600(st, tok_home):
    st.write_new("a", "old")
    st.write_staging("a", "new")
    assert mode(tok_home.staging_file("a")) == 0o600
    st.promote("a")
    d = tok_home.archive_dir("a")
    assert mode(d) == 0o700
    assert all(mode(f) == 0o600 for f in d.iterdir())


def test_write_active_overwrites(st):
    st.write_new("a", "v1")
    st.write_active("a", "v2")
    assert st.read("a") == "v2"


def test_archive_value_never_clobbers_taken_name(st, tok_home, monkeypatch):
    t = datetime(2026, 11, 2, 10, 0, 0, tzinfo=UTC)
    monkeypatch.setattr(storage, "_now", lambda: t)
    first = st.archive_value("a", "first", "replaced")
    monkeypatch.setattr(st, "_free_stamp", lambda d: (first.id, t))
    second = st.archive_value("a", "second", "replaced")
    assert second.id != first.id
    assert st.read_version("a", first.id) == "first"
    assert st.read_version("a", second.id) == "second"


def test_move_to_archive_never_clobbers_taken_name(st, monkeypatch):
    t = datetime(2026, 11, 2, 10, 0, 0, tzinfo=UTC)
    monkeypatch.setattr(storage, "_now", lambda: t)
    first = st.archive_value("a", "first", "replaced")
    monkeypatch.setattr(st, "_free_stamp", lambda d: (first.id, t))
    st.write_new("a", "active")
    st.write_staging("a", "new")
    moved = st.promote("a")
    assert moved.id != first.id
    assert st.read_version("a", first.id) == "first"
    assert st.read_version("a", moved.id) == "active"
    assert st.read("a") == "new"


def test_write_new_does_not_clobber_racing_creator(st, tok_home, monkeypatch):
    def racing_exists(name):
        tok_home.token_file(name).write_text("winner")
        return False
    monkeypatch.setattr(st, "exists", racing_exists)
    with pytest.raises(FileExistsError):
        st.write_new("a", "loser")
    assert tok_home.token_file("a").read_text() == "winner"
    assert not list(tok_home.root.glob(".tmp.*"))


def test_stray_archive_files_are_ignored(st, tok_home):
    e = st.archive_value("a", "good", "replaced")
    d = tok_home.archive_dir("a")
    (d / "notes.tkn").write_text("x")
    (d / "20261102T100000Z-x_replaced.tkn").write_text("x")
    (d / "20261102T100000Z_bogus.tkn").write_text("x")
    (d / "20261102T100001Z_replaced.tkn").write_bytes(b"\xff\xfe\x80")
    assert [v.id for v in st.versions("a")] == [e.id]
    assert st.read_version("a", e.id) == "good"


def test_errors_do_not_echo_secret_refs(st):
    st.archive_value("a", "x", "replaced")
    secret = "sample_SuperSecretTokenValue123"
    for ref in (secret, "short!"):
        with pytest.raises((ValueError, TokenMissing)) as ei:
            st.read_version("a", ref)
        assert ref not in str(ei.value)


def test_names_ignore_dotfiles(tok_home):
    from tokward.storage import PlainStorage
    tok_home.token_file("svc").write_text("x")
    (tok_home.vault_dir / ".migrate-tmp.svc.tkn").write_text("x")
    assert PlainStorage(tok_home).names() == ["svc"]


def test_password_archive_fingerprint_is_keyed(tok_home):
    from tokward.values import fingerprint, fingerprint_for

    st = PlainStorage(tok_home, lambda name: "password")
    entry = st.archive_value("db", "hunter2 hunter2", "replaced")
    assert entry.fingerprint != fingerprint("hunter2 hunter2")
    assert entry.fingerprint == fingerprint_for(tok_home, "password", "hunter2 hunter2")
    assert st.versions("db")[0].fingerprint == entry.fingerprint
    assert st.read_version("db", entry.fingerprint[:6]) == "hunter2 hunter2"


def test_read_keeps_crlf(st, tok_home):
    tok_home.token_file("a").write_bytes(b"one\r\ntwo\r\n")
    assert st.read("a") == "one\r\ntwo\r\n"
