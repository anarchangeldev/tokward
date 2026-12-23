"""Tab completion: what each position offers, that nothing ever shows a value, the setup step,
and the zsh script in a real zsh."""

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fakeplugins import make_plugin
from typer.testing import CliRunner

from tokward import completion
from tokward.cli import app

V = "TESTVALUE_abcdefghij0123"


def offers(line: str) -> dict[str, str]:
    """What Tab offers after `line`: value -> description."""
    r = CliRunner().invoke(app, [], prog_name="tok",
                           env={"_TOK_COMPLETE": "complete_tokzsh", "_TYPER_COMPLETE_ARGS": line})
    assert r.exit_code == 0, r.output
    pairs = [x.split("\t", 1) for x in r.stdout.splitlines() if x]
    return {p[0]: p[1] if len(p) > 1 else "" for p in pairs}


@pytest.fixture
def token(tok_home):
    r = CliRunner().invoke(app, ["add", "svc", "--stdin", "--description", "Service API token"],
                           input=V + "\n")
    if r.exit_code != 0:  # no --description option: set it through the manifest editor
        r = CliRunner().invoke(app, ["add", "svc", "--stdin"], input=V + "\n")
        assert r.exit_code == 0, r.output
        assert CliRunner().invoke(app, ["edit", "svc", "description=Service API token"]
                                  ).exit_code == 0
    return tok_home


def test_commands_and_subcommands_with_descriptions():
    top = offers("tok ")
    assert {"add", "edit", "expose", "explain", "completion"} <= set(top)
    assert top["edit"].startswith("Change plain fields")
    assert "preview" not in offers("tok completion ")
    assert set(offers("tok expose ")) == {"add", "apply", "remove", "confirm"}


def test_options(token):
    assert {"--expires", "--dry-run", "--resume"} <= set(offers("tok set svc --"))


def test_token_names(token):
    assert offers("tok show ") == {"svc": "Service API token"}
    assert offers("tok show x") == {}
    assert offers("tok run svc=") == {}
    assert offers("tok check ") == {}  # only tokens with a check


def test_expose_plugins_and_their_args(token):
    make_plugin(token, "expose", "vault-note",
                'case "$1" in describe) echo \'{"kind": "manual", '
                '"args": {"where": "the place", "owner": "who updates it"}}\';; esac')
    plugins = offers("tok expose add svc ")
    assert {"git-helper", "env-file", "template", "vault-note"} <= set(plugins)
    assert plugins["vault-note"] == "your plugin"
    assert set(offers("tok expose add svc template ")) == {"source=", "target="}
    assert set(offers("tok expose add svc template source=a ")) == {"target="}
    assert offers("tok expose add svc vault-note ") == {"where=": "the place",
                                                       "owner=": "who updates it"}


def test_edit_fields(token):
    assert CliRunner().invoke(app, ["edit", "svc", "meta.account=ci-bot"]).exit_code == 0
    fields = offers("tok edit svc ")
    assert {"description=", "expires=", "retired=", "meta."} <= set(fields)
    assert set(offers("tok edit svc retired=")) == {"retired=true", "retired=false"}
    assert "meta.account=" in offers("tok edit svc meta.")
    assert "meta.account" in offers("tok edit svc --unset ")


def test_versions_and_expose_indexes(token):
    assert CliRunner().invoke(app, ["set", "svc", "--stdin", "--yes"],
                              input=V + "2\n").exit_code == 0
    assert list(offers("tok restore svc ").values()) == ["replaced"]
    assert CliRunner().invoke(app, ["expose", "add", "svc", "env-file", "var=SVC"]
                              ).exit_code == 0
    assert set(offers("tok expose remove svc ")) == {"1"}


def test_explain_and_help():
    assert {"token.expires", "token.expose"} == set(offers("tok explain token.exp"))
    assert set(offers("tok help expose ")) == {"add", "apply", "remove", "confirm"}


def test_completion_never_shows_a_value_and_survives_a_broken_manifest(token):
    for line in ("tok ", "tok show ", "tok edit svc ", "tok restore svc "):
        assert V not in "".join(f"{k}{v}" for k, v in offers(line).items())
    token.manifest.write_text("[tokens.svc\n")
    assert offers("tok show ") == {}


def test_preview_shows_metadata_but_no_value(token):
    r = CliRunner().invoke(app, ["completion", "preview", "--", "svc", "tok", "show"])
    assert r.exit_code == 0
    assert "Service API token" in r.stdout and V not in r.stdout
    r = CliRunner().invoke(app, ["completion", "preview", "--", "rotation", "tok", "explain"])
    assert "all or nothing" in r.stdout
    r = CliRunner().invoke(app, ["completion", "preview", "--", "expires=", "tok", "edit"])
    assert "token.expires" in r.stdout


def test_setup_step_writes_script_and_sources_it_once(tok_home):
    zshrc = Path(os.environ["TOK_ZSHRC"])
    zshrc.write_text("autoload -Uz compinit && compinit\n")
    r = CliRunner().invoke(app, ["setup", "--yes", "--only", "completion"])
    assert r.exit_code == 0, r.output
    assert tok_home.completion_zsh.read_text() == completion.ZSH
    assert zshrc.read_text().count(str(tok_home.completion_zsh)) == 1
    assert zshrc.read_text().startswith("autoload -Uz compinit")
    r = CliRunner().invoke(app, ["setup", "--check", "--only", "completion"])
    assert r.exit_code == 0 and "✓ completion" in r.output
    tok_home.completion_zsh.write_text("# old\n")  # a newer tok ships a new script
    assert "✗ completion" in CliRunner().invoke(app, ["setup", "--check", "--only",
                                                      "completion"]).output
    assert CliRunner().invoke(app, ["setup", "--yes", "--only", "completion"]).exit_code == 0
    assert zshrc.read_text().count(str(tok_home.completion_zsh)) == 1


@pytest.mark.skipif(shutil.which("zsh") is None, reason="needs zsh")
def test_real_zsh_completes(token, tmp_path):
    """Drive an interactive zsh through zpty: Tab must complete through the script."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    tok = bin_dir / "tok"
    tok.write_text(f"#!/bin/sh\nexec {sys.executable} -c "
                   "'import sys; from tokward.cli import app; sys.argv[0] = \"tok\"; "
                   "app(prog_name=\"tok\")' \"$@\"\n")
    tok.chmod(0o755)
    script = tmp_path / "_tok.zsh"
    script.write_text(completion.ZSH)
    driver = tmp_path / "drive.zsh"
    driver.write_text(f"""
zmodload zsh/zpty
zpty -b z 'zsh -f -i'
zpty -w z 'PS1="%% "; PATH={bin_dir}:$PATH; autoload -Uz compinit; compinit -u; source {script}'
try() {{
  zpty -w -n z "$1"; zpty -w -n z $'\\t'
  local out="" chunk i
  for (( i = 0; i < 50; i++ )); do
    sleep 0.2
    while zpty -r -t z chunk; do out+=$chunk; done
    [[ $out == *"$2"* ]] && break
  done
  print -r -- "${{${{out//$'\\r'/}}##*$'\\n'}}"
  zpty -w -n z $'\\x15'; sleep 0.3; while zpty -r -t z chunk; do :; done
}}
sleep 1; while zpty -r -t z chunk; do :; done
try 'tok expl' 'explain '
try 'tok show sv' 'svc '
try 'tok edit svc desc' 'description='
try 'tok run svc -- ech' 'echo'
zpty -d z
""")
    start = time.monotonic()
    out = subprocess.run(["zsh", "-f", str(driver)], capture_output=True, text=True,
                         timeout=90, env=os.environ).stdout
    assert "tok explain " in out, out
    assert "tok show svc " in out, out
    assert "tok edit svc description=" in out and "description= " not in out, out
    assert "tok run svc -- echo" in out, out
    assert time.monotonic() - start < 90


def test_preview_shows_kind(token):
    r = CliRunner().invoke(app, ["completion", "preview", "--", "svc", "tok", "show"])
    assert "kind:" in r.stdout and "token" in r.stdout
