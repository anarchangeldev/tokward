"""web-login URL patterns, origins and picking the expose for `tok login`."""

import pytest

from tokward.login import PatternError, origin, parse_pattern, pick
from tokward.manifest import Manifest

PATTERN = "https://login.*.app.test/auth/login"


@pytest.mark.parametrize("raw,url,ok", [
    (PATTERN, "https://login.demo.app.test/auth/login", True),
    (PATTERN, "https://login.demo.app.test/auth/login/x?y=1#z", True),
    (PATTERN, "https://login.demo.app.test/auth/login2", False),
    (PATTERN, "https://login.a.b.app.test/auth/login", False),
    ("https://login.*.app.test", "http://login.demo.app.test/", False),
    ("https://*.app.test", "https://x.app.test/anything", True),
    ("https://admin.example.com:8443/login", "https://admin.example.com:8443/login", True),
    ("https://admin.example.com:8443/login", "https://admin.example.com/login", False),
    ("https://admin.example.com/login", "https://admin.example.com:443/login", True),
    ("http://localhost:3000/login", "http://localhost:3000/login", True),
])
def test_matches(raw, url, ok):
    assert parse_pattern(raw).matches(url) is ok


@pytest.mark.parametrize("raw", [
    "http://login.example.com", "https://*.test", "https://login.app.*", "https://lo*gin.example.com",
    "*://example.com", "https://example.com:*/", "https://example.com/a*", "ftp://example.com",
    "example.com", "https://", "https://user@example.com/",
])
def test_rejected(raw):
    with pytest.raises(PatternError):
        parse_pattern(raw)


@pytest.mark.parametrize("url", [
    "https://login.demo.app.test.attacker.net/auth/login",
    "https://login.demo.app.test@evil.net/auth/login",
    "https://evil.net/https://login.demo.app.test/auth/login",
    "not a url",
])
def test_host_tricks(url):
    assert not parse_pattern(PATTERN).matches(url)


def test_case_trailing_dot_and_idna():
    p = parse_pattern("https://login.*.app.test")
    assert p.matches("https://LOGIN.Demo.App.TEST/")
    assert p.matches("https://login.demo.app.test./")
    assert parse_pattern("https://příklad.cz").matches("https://xn--pklad-zsa96e.cz/")


def test_origin():
    assert origin("https://Login.Demo.app.test:443/auth/login?x") == "https://login.demo.app.test"
    assert origin("http://localhost:3000/x") == "http://localhost:3000"
    with pytest.raises(PatternError):
        origin("nonsense")


MANIFEST = """
[tokens.a]
meta = { username = "claude-test" }
[[tokens.a.expose]]
plugin = "web-login"
url = "https://login.*.app.test/auth/login"

[tokens.b]
[[tokens.b.expose]]
plugin = "manual-note"
where = "x"
[[tokens.b.expose]]
plugin = "web-login"
url = "https://admin.example.com/login"
username = "bot"
user_field = "#u"
"""


def _manifest(tmp_path, extra=""):
    path = tmp_path / "tokens.toml"
    path.write_text(MANIFEST + extra)
    return Manifest.load(path)


def test_pick_by_url(tmp_path):
    t = pick(_manifest(tmp_path), "https://login.demo.app.test/auth/login", None)
    assert (t.token, t.index, t.username, t.selectors) == ("a", 0, "claude-test", {})
    assert t.pattern == parse_pattern(PATTERN)


def test_pick_with_name_restricts(tmp_path):
    with pytest.raises(PatternError):
        pick(_manifest(tmp_path), "https://login.demo.app.test/auth/login", "b")


def test_pick_none(tmp_path):
    with pytest.raises(PatternError, match="tok expose add"):
        pick(_manifest(tmp_path), "https://elsewhere.example.org/", None)


def test_pick_several(tmp_path):
    m = _manifest(tmp_path, '\n[tokens.c]\nmeta = { username = "x" }\n[[tokens.c.expose]]\n'
                            'plugin = "web-login"\nurl = "https://*.demo.app.test"\n')
    with pytest.raises(PatternError) as e:
        pick(m, "https://login.demo.app.test/auth/login", None)
    assert "a #1" in str(e.value) and "c #1" in str(e.value)


def test_pick_two_exposes_of_one_token(tmp_path):
    m = _manifest(tmp_path, '[[tokens.a.expose]]\nplugin = "web-login"\n'
                            'url = "https://login.demo.app.test"\n')
    with pytest.raises(PatternError) as e:
        pick(m, "https://login.demo.app.test/auth/login", "a")
    assert "a #1" in str(e.value) and "a #2" in str(e.value)


def test_pick_expose_username_overrides_meta_and_selectors(tmp_path):
    t = pick(_manifest(tmp_path), "https://admin.example.com/login", None)
    assert (t.token, t.index, t.username, t.selectors) == ("b", 1, "bot", {"user_field": "#u"})


def test_login_without_username(tmp_path):
    m = _manifest(tmp_path, '\n[tokens.d]\n[[tokens.d.expose]]\nplugin = "web-login"\n'
                            'url = "https://d.example.com"\n')
    with pytest.raises(PatternError, match="tok edit d meta.username="):
        pick(m, "https://d.example.com/", None)


@pytest.mark.parametrize("raw", ["https://straße.example", "https://a‍b.example.com"])
def test_rejects_hosts_browsers_encode_differently(raw):
    with pytest.raises(PatternError):
        parse_pattern(raw)
