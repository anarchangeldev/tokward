import json
import stat

import pytest

from tokward import authz
from tokward.state import StateCorrupt, StateStore, TokenState


def test_state_roundtrip_and_missing(tok_home):
    store = StateStore(tok_home)
    assert store.load("x") == TokenState()
    st = TokenState(
        versions=[{"fingerprint": "f1", "created": "2026-01-01T00:00:00Z", "source": "add",
                   "expires": None, "expires_source": None}],
        last_check={"ts": "t", "exit": 0, "valid": True, "message": "ok", "expires": None},
        unverifiable_since="2026-01-02T00:00:00Z",
        warned={"f1": [7, "expired"]},
        expose={"env-file:abc": {"recorded": {"a": 1}}},
        confirmed={"m": {"ts": "t"}},
    )
    store.save("x", st)
    assert store.load("x") == st
    p = tok_home.state_file("x")
    assert stat.S_IMODE(p.stat().st_mode) == 0o600
    raw = json.loads(p.read_text())
    assert list(raw) == sorted(raw)


def test_current_version(tok_home):
    assert TokenState().current_version() is None
    st = TokenState(versions=[{"fingerprint": "a"}, {"fingerprint": "b"}])
    assert st.current_version() == {"fingerprint": "b"}


def test_unknown_keys_do_not_crash(tok_home):
    tok_home.state_file("x").write_text(json.dumps({"versions": [], "future": 1}))
    assert StateStore(tok_home).load("x").extra == {"future": 1}


def test_global_roundtrip(tok_home):
    store = StateStore(tok_home)
    assert store.load_global() == {}
    g = {"audit_verify": {"ts": "t", "ok": False, "first_bad": 3}}
    store.save_global(g)
    assert store.load_global() == g
    assert stat.S_IMODE(tok_home.global_state_file.stat().st_mode) == 0o600


def test_authorize_is_noop_and_patchable(monkeypatch):
    assert authz.authorize("a", "t", authz.Action.GET) is None
    assert {a.value for a in authz.Action} == {"get", "copy", "run", "rotate", "set",
                                               "restore", "plugin", "login"}

    def deny(actor, token, action):
        raise authz.Denied("no")

    monkeypatch.setattr(authz, "authorize", deny)
    with pytest.raises(authz.Denied):
        authz.authorize("a", "t", authz.Action.GET)


def test_unknown_keys_preserved_across_save(tok_home):
    tok_home.state_file("x").write_text(json.dumps({"versions": [], "future": {"a": 1}}))
    store = StateStore(tok_home)
    st = store.load("x")
    st.unverifiable_since = "t"
    store.save("x", st)
    raw = json.loads(tok_home.state_file("x").read_text())
    assert raw["future"] == {"a": 1} and raw["unverifiable_since"] == "t"
    assert "extra" not in raw


@pytest.mark.parametrize("content", ["{not json", "[1, 2]", "\"s\"", "\xff"])
def test_corrupt_state_raises_clear_error(tok_home, content):
    tok_home.state_file("x").write_bytes(content.encode("latin-1") + b"SECRETLEAK"
                                         if content != "\xff" else b"\xff\xfe")
    with pytest.raises(StateCorrupt) as e:
        StateStore(tok_home).load("x")
    assert str(tok_home.state_file("x")) in str(e.value)
    assert "SECRETLEAK" not in str(e.value)


def test_corrupt_global_raises(tok_home):
    tok_home.global_state_file.write_text("[1]")
    with pytest.raises(StateCorrupt):
        StateStore(tok_home).load_global()
