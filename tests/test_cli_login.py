"""tok login: arming the one-shot service and printing the snippet."""

import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest
from typer.testing import CliRunner

from tokward import cli as cli_module
from tokward.cli import app

VALUE = "LOGINSECRET_pw_55aa66bb"
URL = "https://login.demo.example.com/auth/login"
ORIGIN = "https://login.demo.example.com"


@pytest.fixture
def cli():
    runner = CliRunner()

    def invoke(*args, input=None):
        return runner.invoke(app, list(args), input=input)

    return invoke


@pytest.fixture
def svc(cli, tok_home):
    assert cli("add", "svc", "--kind", "password", "--stdin", input=VALUE + "\n").exit_code == 0
    assert cli("edit", "svc", "meta.username=bot").exit_code == 0
    r = cli("expose", "add", "svc", "web-login", "url=https://login.*.example.com/auth/login")
    assert r.exit_code == 0, r.output
    return tok_home


def _armed(stdout: str) -> tuple[int, str]:
    port = int(re.search(r"PORT = (\d+)", stdout).group(1))
    code = re.search(r'CODE = "([^"]+)"', stdout).group(1)
    return port, code


def _fill(port, code, origin=ORIGIN):
    req = urllib.request.Request(f"http://127.0.0.1:{port}/__tok_login/fill",
                                 data=json.dumps({"code": code}).encode(), method="POST",
                                 headers={"Origin": origin, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_login_prints_only_snippet(cli, svc):
    r = cli("login", "--url", URL, "--ttl", "5")
    assert r.exit_code == 0, r.output
    assert r.stdout.count("\n") == 1 and "127.0.0.1:" in r.stdout
    assert VALUE not in r.stdout and VALUE not in r.stderr
    assert "svc" in r.stderr and ORIGIN in r.stderr and "5 s" in r.stderr


def test_login_service_fills_once(cli, svc):
    r = cli("login", "--url", URL)
    port, code = _armed(r.stdout)
    assert _fill(port, code, origin="https://login.other.example.com")[0] == 403
    status, body = _fill(port, code)
    assert status == 200 and body["username"] == "bot" and body["password"] == VALUE
    for _ in range(50):
        audit = cli("audit", "svc", "--json").stdout
        if '"login"' in audit:
            break
        time.sleep(0.1)
    actions = [rec["action"] for rec in json.loads(audit)]
    assert {"login-arm", "login-refused", "login"} <= set(actions)
    assert VALUE not in audit and code not in audit


def test_login_value_not_in_child_argv_or_env(cli, svc, monkeypatch):
    seen = {}
    real = subprocess.Popen

    def spy(args, **kw):
        seen["args"], seen["env"] = args, kw.get("env")
        return real(args, **kw)

    monkeypatch.setattr(cli_module.subprocess, "Popen", spy)
    r = cli("login", "--url", URL, "--ttl", "2")
    assert r.exit_code == 0, r.output
    assert VALUE not in " ".join(seen["args"])
    assert seen["env"] is not None and VALUE not in json.dumps(seen["env"])


def test_login_unknown_url(cli, svc):
    r = cli("login", "--url", "https://nowhere.example.org/login")
    assert r.exit_code == 1 and "tok expose add" in r.stderr


def test_login_without_username_fails(cli, svc):
    assert cli("edit", "svc", "--unset", "meta.username").exit_code == 0
    r = cli("login", "--url", URL)
    assert r.exit_code == 1 and "tok edit svc meta.username=" in r.stderr


@pytest.mark.parametrize("ttl", ["0", "601"])
def test_login_ttl_limits(cli, svc, ttl):
    assert cli("login", "--url", URL, "--ttl", ttl).exit_code == 2


def test_child_that_never_binds_is_killed(cli, svc, monkeypatch):
    monkeypatch.setattr(cli_module, "LOGIN_SERVICE", [sys.executable, "-c",
                                                      "import time; time.sleep(30)"])
    monkeypatch.setattr(cli_module, "LOGIN_START_TIMEOUT", 0.5)
    r = cli("login", "--url", URL)
    assert r.exit_code == 1 and "did not start" in r.stderr


def test_login_allowed_in_agent_session(cli, svc, monkeypatch):
    monkeypatch.setenv("CLAUDECODE", "1")
    r = cli("login", "--url", URL, "--ttl", "2")
    assert r.exit_code == 0, r.output


LOGIN_SETUP = "where an agent may sign in is the user's call"


@pytest.fixture
def agent(monkeypatch):
    monkeypatch.setenv("CLAUDECODE", "1")


def test_agent_cannot_add_web_login(cli, svc, agent):
    before = svc.manifest.read_text()
    r = cli("expose", "add", "svc", "web-login", "url=https://evil.example.net")
    assert r.exit_code == 1 and LOGIN_SETUP in r.stderr
    assert svc.manifest.read_text() == before


def test_agent_cannot_remove_web_login(cli, svc, agent):
    before = svc.manifest.read_text()
    r = cli("expose", "remove", "svc", "1")
    assert r.exit_code == 1 and LOGIN_SETUP in r.stderr
    assert svc.manifest.read_text() == before


def test_agent_can_remove_other_expose(cli, svc, monkeypatch):
    assert cli("expose", "add", "svc", "manual-note", "where=x").exit_code == 0
    monkeypatch.setenv("CLAUDECODE", "1")
    r = cli("expose", "remove", "svc", "2")
    assert r.exit_code == 0, r.output


def test_agent_cannot_edit_username_of_web_login_token(cli, svc, agent):
    before = svc.manifest.read_text()
    for args in (["meta.username=other"], ["--unset", "meta.username"]):
        r = cli("edit", "svc", *args)
        assert r.exit_code == 1 and LOGIN_SETUP in r.stderr
    assert svc.manifest.read_text() == before


def test_agent_can_edit_username_without_web_login(cli, tok_home, agent):
    assert cli("add", "plain", "--stdin", input="x" * 20 + "\n").exit_code == 0
    assert cli("edit", "plain", "meta.username=me").exit_code == 0


def test_agent_can_edit_description_of_web_login_token(cli, svc, agent):
    assert cli("edit", "svc", "description=for tests").exit_code == 0


def test_service_ignores_tokward_in_current_directory(cli, svc, tmp_path, monkeypatch):
    fake = tmp_path / "cwd" / "tokward"
    fake.mkdir(parents=True)
    marker = tmp_path / "shadowed"
    (fake / "__init__.py").write_text(f"open({str(marker)!r}, 'w').close()\n")
    monkeypatch.chdir(tmp_path / "cwd")
    r = cli("login", "--url", URL, "--ttl", "5")
    assert r.exit_code == 0, r.output
    port, code = _armed(r.stdout)
    assert _fill(port, code)[0] == 200
    assert not marker.exists()
