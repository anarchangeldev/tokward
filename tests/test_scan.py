"""`tok scan`: tokens written straight into configs, found without repeating them."""

import json
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tokward.cli import app

V = "SCANNED_value_abc0123456"
# Built from parts, so secret scanners do not trip over this file.
GH = "gh" + "p_" + "A1b2C3d4E5" * 3 + "abcdef"
PASS = "hunter22xyz"


def tok(*args, input=None):
    return CliRunner().invoke(app, list(args), input=input)


def scan(*args, expect=1):
    r = tok("scan", *map(str, args), "--json")
    assert r.exit_code == expect, r.output
    for secret in (V, GH, PASS):
        assert secret not in r.output
    return [(Path(f["path"]).name, f["line"], f["kind"]) for f in json.loads(r.stdout)["findings"]]


@pytest.fixture
def home(tok_home):
    assert tok("add", "svc", "--stdin", input=V + "\n").exit_code == 0
    return Path.home()


def test_nothing_found_is_exit_0(home):
    (home / ".zshrc").write_text("export PATH=/usr/bin\n")
    assert scan(expect=0) == []


def test_a_managed_value_is_named_by_its_token(home):
    (home / ".zshrc").write_text(f"# a\nexport X={V}\n")
    r = tok("scan")
    assert r.exit_code == 1
    assert ".zshrc:2" in r.stdout and "svc" in r.stdout and V not in r.output


def test_an_archived_value_is_found(home):
    assert tok("set", "svc", "--stdin", "--yes", input="NEWER_value_0987654\n").exit_code == 0
    (home / ".zshrc").write_text(f"export X={V}\n")
    r = tok("scan")
    assert "old value of svc" in r.stdout and V not in r.output


@pytest.mark.parametrize("name, text, kind", [
    (".zshrc", f"export GITHUB_TOKEN={GH}", "GitHub token"),
    (".zshrc", f'export MY_API_KEY="{PASS}"', "secret in a variable"),
    (".gitconfig", f"[url \"https://me:{PASS}@git.example/\"]", "password in a URL"),
    (".git-credentials", f"https://me:{PASS}@git.example", "password in a URL"),
    (".netrc", f"machine h login me password {PASS}", "password in .netrc"),
    (".npmrc", f"//registry.example/:_authToken={PASS}", "secret in a variable"),
    (".aws/credentials", f"aws_secret_access_key = {PASS}", "secret in a variable"),
    (".docker/config.json", '{"auths": {"h": {"auth": "bWU6aHVudGVyMjI="}}}', "Docker login"),
    (".m2/settings.xml", f"<server><password>{PASS}</password></server>", "secret in XML"),
    (".claude.json", '{"headers": {"Authorization": "Bearer ' + PASS + 'abc"}}',
     "Authorization header"),
    ("Library/LaunchAgents/x.plist",
     f"<key>MY_TOKEN</key>\n<string>{PASS}</string>", "secret in XML"),
])
def test_known_places_and_forms(home, name, text, kind):
    path = home / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text + "\n")
    assert scan() == [(path.name, 1, kind)]


@pytest.mark.parametrize("line", [
    'export GITHUB_TOKEN="$(tok get svc)"', "export API_KEY=$OTHER", "TOKEN=${TOKEN1234}",
    "token = your_token_1234", "password: <password123>", "API_KEY=xxxxxxxx1",
    "export TOKEN_FILE=~/secrets/file1", "SECRET_PATH=/etc/secret/file1",
    "token_url = https://example.test/oauth2", "https://user@host.example/x",
    'url = "https://me:$PASS1234@h.example"', "<password>${env.PW1}</password>",
    "<password>{encrypted1=}</password>", "tokens = tokenizer.count(text1)",
])
def test_references_and_placeholders_are_not_findings(home, line):
    (home / ".zshrc").write_text(line + "\n")
    assert scan(expect=0) == []


def test_one_secret_is_reported_once(home):
    (home / ".zshrc").write_text(f"export GITHUB_TOKEN={GH}\nexport SVC_TOKEN={V}\n")
    assert scan() == [(".zshrc", 1, "GitHub token"), (".zshrc", 2, "the value of svc")]


def test_a_copy_tok_manages_is_not_a_finding(home, tok_home):
    target = home / ".npmrc"
    tok_home.templates_dir.mkdir(parents=True, exist_ok=True)
    (tok_home.templates_dir / "n").write_text("//r/:_authToken={{ token }}\n")
    assert tok("expose", "add", "svc", "template", "source=n", "target=~/.npmrc").exit_code == 0
    assert tok("expose", "apply", "svc").exit_code == 0
    assert V in target.read_text()
    assert scan(expect=0) == []
    target.write_text(target.read_text() + f"other_token={PASS}\n")
    assert scan() == [(".npmrc", 2, "secret in a variable")]


def test_directory_finds_remote_urls_and_skips_dependencies(home, tmp_path):
    repo = tmp_path / "work" / "repo"
    repo.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "remote", "add", "origin",
                    f"https://me:{PASS}@git.example/x.git"], check=True)
    (repo / "node_modules").mkdir()
    (repo / "node_modules" / "a.env").write_text(f"API_KEY={PASS}\n")
    (repo / ".env").write_text(f"API_KEY={PASS}\n")
    (repo / "bin.dat").write_bytes(b"\0API_KEY=" + PASS.encode())
    got = scan(tmp_path / "work")
    assert sorted((n, k) for n, _, k in got) == [
        (".env", "secret in a variable"), ("config", "password in a URL")]


def test_given_paths_replace_the_default_places(home, tmp_path):
    (home / ".zshrc").write_text(f"export API_KEY={PASS}\n")
    (tmp_path / "f").write_text("x\n")
    assert scan(tmp_path / "f", expect=0) == []


def test_the_tok_home_is_never_scanned(home, tok_home):
    (tok_home.config_dir / "x").write_text(f"API_KEY={PASS}\n")
    assert scan(home, expect=0) == []
    assert scan(tok_home.config_dir / "x", expect=0) == []


def test_missing_path_is_a_usage_error(home):
    assert tok("scan", "/nonexistent").exit_code == 2


def test_unreadable_file_is_told(home):
    (home / ".zshrc").write_text("x")
    (home / ".zshrc").chmod(0)
    r = tok("scan")
    assert r.exit_code == 0 and "could not read" in r.stderr


def test_changes_nothing_but_the_audit_log(home, tok_home):
    (home / ".zshrc").write_text(f"export API_KEY={PASS}\n")

    def snap():
        return {p: p.read_bytes() for p in home.rglob("*")
                if p.is_file() and not p.name.startswith("audit.log")}

    before = snap()
    scan()
    assert snap() == before
    rec = json.loads(tok_home.audit_log.read_text().splitlines()[-1])
    assert rec["action"] == "scan" and rec["details"]["findings"] == 1


def test_private_key_block(home, tmp_path):
    (tmp_path / "k").write_text("x\n-----BEGIN OPENSSH " + "PRIVATE KEY-----\n")
    assert scan(tmp_path / "k") == [("k", 2, "private key")]
