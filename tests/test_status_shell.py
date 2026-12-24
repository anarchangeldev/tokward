"""`tok status` tells when no zsh startup file loads env.zsh although a token needs it."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tokward.cli import app

HINT = "tok setup --only shell"


@pytest.fixture
def exposed(tok_home):
    tok_home.token_file("svc").write_text("VALUE_abcdef")
    tok_home.manifest.write_text(
        '[tokens.svc]\n[[tokens.svc.expose]]\nplugin = "env-file"\nvar = "SVC"\n')
    assert CliRunner().invoke(app, ["expose", "apply", "svc"]).exit_code == 0
    return tok_home


def status(*args):
    r = CliRunner().invoke(app, ["status", *args])
    assert r.exit_code == 0, r.output
    return r


def test_status_warns_when_no_startup_file_loads_env_zsh(exposed):
    r = status()
    assert HINT in r.stdout and ".zshrc" in r.stdout


@pytest.mark.parametrize("name", [".zshrc", ".zshenv", ".zprofile", ".zlogin"])
def test_status_is_quiet_when_a_startup_file_loads_it(exposed, name):
    (Path.home() / name).write_text(f"source '{exposed.env_zsh}'\n")
    assert HINT not in status().stdout


def test_a_commented_line_does_not_count(exposed):
    (Path.home() / ".zshrc").write_text(f"# source '{exposed.env_zsh}'\n")
    assert HINT in status().stdout


def test_status_json_carries_the_hint(exposed):
    assert any(HINT in h for h in json.loads(status("--json").stdout)["hints"])


def test_no_hint_without_an_env_file_expose(tok_home):
    tok_home.token_file("svc").write_text("VALUE_abcdef")
    tok_home.manifest.write_text("[tokens.svc]\n")
    assert HINT not in status().stdout


def test_status_of_another_token_does_not_mention_the_shell(exposed):
    with exposed.manifest.open("a") as f:
        f.write("[tokens.other]\n")
    exposed.token_file("other").write_text("OTHER_abcdef")
    assert HINT not in status("other").stdout
