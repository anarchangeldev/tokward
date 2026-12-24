"""`tok scan`: tokens written straight into configs, found without repeating them."""

import json
import os
import subprocess
import time
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tokward import leaks, redact
from tokward.cli import app
from tokward.scan import scan_text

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
    "js-tokens: 10.0.0-alpha", "token: ^10.0.0-rc1",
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
    assert r.exit_code == 2 and "could not read" in r.stderr
    assert json.loads(tok("scan", "--json").stdout)["unreadable"]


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


def test_a_secret_starting_with_a_slash_or_without_a_variable(home):
    (home / ".npmrc").write_text(f"_auth={PASS}\naws_secret_access_key = /Jalr9{PASS}\n"
                                 f"url=https://{'a1' * 12}@h.example/x\n"
                                 "-----BEGIN PGP " + "PRIVATE KEY BLOCK-----\n")
    assert scan() == [(".npmrc", 1, "secret in a variable"), (".npmrc", 2, "secret in a variable"),
                      (".npmrc", 3, "token in a URL"), (".npmrc", 4, "private key")]


def test_what_follows_a_managed_value_is_not_taken_for_its_value(home):
    (home / ".zshrc").write_text(f"token={V} user=admin12345\nurl=https://me:{V}@h.example\n")
    assert scan() == [(".zshrc", 1, "the value of svc"), (".zshrc", 2, "the value of svc")]


def test_a_managed_key_is_one_finding(home, make_ssh_key):
    key = make_ssh_key()
    assert tok("add", "k", "--kind", "ssh-key", "--stdin", input=key.read_text()).exit_code == 0
    (home / ".env").write_text("x\n" + key.read_text() + "\n" + key.read_text())
    got = scan()
    assert {k for _, _, k in got} == {"the value of k"} and len(got) == 2 and got[0][1] == 2


def test_backups_of_git_and_zsh_files_wherever_they_are(home, monkeypatch, tmp_path):
    zdot = tmp_path / "zdot"
    zdot.mkdir()
    monkeypatch.delenv("TOK_ZSHRC")
    monkeypatch.setenv("ZDOTDIR", str(zdot))
    for name in (".zshrc.bak-1", ".zsh_history"):
        path = zdot / name
        (zdot / ".zshrc").write_text("")
        path.write_text(f"API_KEY={PASS}\n")
    (home / ".gitconfig").write_text("")
    (home / ".gitconfig.bak-1").write_text(f"token={PASS}\n")
    assert sorted(n for n, _, _ in scan()) == [".gitconfig.bak-1", ".zsh_history", ".zshrc.bak-1"]


def test_a_value_given_as_a_path_is_not_repeated(home, tok_home):
    r = tok("scan", V)
    assert r.exit_code == 2 and V not in r.output
    assert V not in tok_home.audit_log.read_text()


def test_a_value_in_a_file_name_is_masked(home, tmp_path):
    redact.clear()
    (tmp_path / f"{V}.env").write_text(f"X={V}\n")
    for args in ([], ["--json"]):
        r = tok("scan", str(tmp_path / f"{V}.env"), *args)
        assert r.exit_code == 1 and V not in r.output and "***.env" in r.output


def test_a_fifo_is_refused_and_skipped(home, tmp_path):
    os.mkfifo(tmp_path / "p")
    assert tok("scan", str(tmp_path / "p")).exit_code == 2
    (tmp_path / "d").mkdir()
    os.mkfifo(tmp_path / "d" / "p")
    assert tok("scan", str(tmp_path / "d")).exit_code == 0


def test_scan_creates_no_tok_home(tmp_path, monkeypatch):
    monkeypatch.setenv("TOK_HOME", str(tmp_path / "none"))
    assert tok("scan").exit_code == 0
    assert not (tmp_path / "none").exists()


def test_an_unreadable_directory_is_told(home, tmp_path):
    (tmp_path / "w" / "locked").mkdir(parents=True)
    (tmp_path / "w" / "locked").chmod(0)
    try:
        r = tok("scan", str(tmp_path / "w"))
    finally:
        (tmp_path / "w" / "locked").chmod(0o700)
    assert r.exit_code == 2 and "locked" in r.stderr


def test_a_damaged_value_is_told(home, tok_home):
    tok_home.token_file("svc").write_bytes(b"\xff\xfe\xff")
    r = tok("scan")
    assert r.exit_code == 2 and "svc" in r.stderr


def test_a_strange_template_target_does_not_stop_the_scan(home, tok_home):
    with tok_home.manifest.open("a") as f:
        f.write('[[tokens.svc.expose]]\nplugin = "template"\nsource = "x"\n'
                'target = "~nosuchuser/x"\n')
    assert scan(expect=0) == []


@pytest.mark.parametrize("unit", ["a.", "abc-def-", "token", "<key>token", "api_key_1=ab12cd34ef\n",
                                  V + " ", "a=", "https://", "<password>", "x:", "-----BEGIN ",
                                  "authorization: ", '"auth" ', "token = ", "sk-", "=token"])
def test_time_grows_with_the_size_not_its_square(unit):
    known = [leaks.Known("svc", False, (V.encode(),), tokens=frozenset({"svc"}))]
    data = (unit * (1_000_000 // len(unit))).encode()
    start = time.process_time()
    scan_text(Path("f"), data, known)
    assert time.process_time() - start < 6  # quadratic takes minutes
