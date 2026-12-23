"""Spec § 14 item 2: no output, log, audit or state file ever contains a token value.

Only `tok get` (stdout) and `tok copy` (clipboard) may hand a value out, and `vault/` (active
`*.tkn`, archive, staging and the backups of foreign files) is the only place on disk that may
hold one.
"""

import hashlib
import os
import subprocess
import sys

from fakeplugins import make_plugin
from typer.testing import CliRunner

from tokward.cli import app

V1 = "LEAKCHECK_first_value_0001"  # add
V2 = "LEAKCHECK_second_value_0002"  # set (accepted)
V3 = "LEAKCHECK_third_value_0003"  # set (rejected by check)
V4 = "LEAKCHECK_fourth_value_0004"  # rotate: refused (bad plugin), then rejected by check
V5 = "LEAKCHECK_fifth_value_0005"  # given as a restore reference by mistake
V6 = "LEAKCHECK_sixth_value_0006"  # add of a malformed two-line value: first line...
V6_TAIL = "LEAKCHECK_sixth_tail_0006"  # ...and second line
PW1 = " LEAKCHECK pass one 0007 "  # a password (spaces kept): add
PW2 = "LEAKCHECK pass two 0008"  # ...set
VALUES = (V1, V2, V3, V4, V5, V6, V6_TAIL, PW1, PW2)

# Accepts a value unless the mode file says "invalid"; echoes the value it received in its
# message and on stderr, so the redaction of plugin output is exercised too.
CHECK = r'''
v=$(cat)
echo "check saw $v" >&2
if [ "$(cat "$TOK_ARG_MODE" 2>/dev/null)" = invalid ]; then
  echo "{\"valid\": false, \"message\": \"bad token $v\"}"; exit 1
fi
echo "{\"valid\": true, \"message\": \"fine $v\"}"
'''

# A copy expose that writes outside TOK_HOME and records something harmless.
COPYX = r'''
case "$1" in
  describe) echo '{"kind": "copy"}' ;;
  status) echo '{"state": "ok"}' ;;
  apply) v=$(cat); printf '%s' "$v" > "$TOK_ARG_TARGET"; echo "apply $v" >&2
         echo "{\"recorded\": {\"fp\": \"$TOK_FINGERPRINT\"}, \"message\": \"wrote $v\"}" ;;
esac
'''


def _files_that_must_be_clean(root):
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if path.relative_to(root).parts[0] == "vault":
            continue  # the only place holding values (layout C)
        yield path


def test_no_value_in_any_output_or_metadata_file(tok_home, tmp_path, monkeypatch):
    runner = CliRunner()
    texts: list[tuple[str, str]] = []

    def tok(*args, input=None, expect=None):
        r = runner.invoke(app, list(args), input=input)
        texts.append((" ".join(args) + " [stdout]", r.stdout))
        texts.append((" ".join(args) + " [stderr]", r.stderr))
        if expect is not None:
            assert r.exit_code == expect, (args, r.output, r.exception)
        return r

    mode = tmp_path / "mode"
    make_plugin(tok_home, "check", "chk", CHECK)
    make_plugin(tok_home, "expose", "copyx", COPYX)

    clip = tmp_path / "clipboard"  # outside TOK_HOME: the clipboard may hold the value
    (tmp_path / "clipcopy").write_text(f'#!/bin/sh\ncat > "{clip}"\n')
    (tmp_path / "clippaste").write_text(f'#!/bin/sh\ncat "{clip}" 2>/dev/null\n')
    for name in ("clipcopy", "clippaste"):
        (tmp_path / name).chmod(0o755)
    monkeypatch.setenv("TOK_CLIP_COPY", str(tmp_path / "clipcopy"))
    monkeypatch.setenv("TOK_CLIP_PASTE", str(tmp_path / "clippaste"))
    monkeypatch.setenv("TOK_CLIP_DELAY", "60")

    tok("add", "svc", "--stdin", "--description", "leak test", input=V1 + "\n", expect=0)
    tok("add", "other", "--stdin", input=f"{V6}\n{V6_TAIL}\n", expect=1)
    with tok_home.manifest.open("a") as f:
        f.write(f'check = {{ plugin = "chk", mode = "{mode}" }}\n'
                f'[[tokens.svc.expose]]\nplugin = "copyx"\ntarget = "{tmp_path / "copy.txt"}"\n')

    tok("set", "svc", "--dry-run", expect=0)
    tok("set", "svc", "--stdin", "--expires", "2030-01-01", input=V2 + "\n", expect=0)
    mode.write_text("invalid")
    tok("set", "svc", "--stdin", input=V3 + "\n", expect=1)
    mode.write_text("valid")
    tok("set", "svc", "--stdin", input=V2 + "\n", expect=1)  # unchanged
    with tok_home.manifest.open("a") as f:
        f.write('[tokens.svc.rotate]\nplugin = "no-such-rotate"\n')
    tok("rotate", "svc", "--stdin", input=V4 + "\n", expect=1)  # unsupported plugin
    tok_home.manifest.write_text(tok_home.manifest.read_text().replace(
        'plugin = "no-such-rotate"', 'plugin = "manual"\nhint = "https://example.test/keys"'))
    mode.write_text("invalid")
    tok("rotate", "svc", "--stdin", input=V4 + "\n", expect=1)  # rejected by the check
    mode.write_text("valid")
    tok("restore", "svc", V5, "--yes", expect=1)
    tok("restore", "svc", "--yes", expect=0)
    tok("set", "svc", "--resume", expect=1)
    tok("add", "db", "--kind", "password", "--stdin", input=PW1 + "\n", expect=0)
    tok("set", "db", "--stdin", "--yes", input=PW2 + "\n", expect=0)
    tok("show", "db", expect=0)
    tok("show", "db", "--json", expect=0)
    tok("history", "db", "--json", expect=0)
    tok("run", "db", "--", "sh", "-c", 'echo "$TOK_DB"', expect=0)
    tok("copy", "db", expect=0)
    assert clip.read_text() == PW2
    tok("restore", "db", "--yes", expect=0)
    tok("list", expect=0)
    tok("list", "--json", expect=0)
    tok("list", "--failing", expect=0)
    tok("show", "svc", expect=0)
    tok("show", "svc", "--json", expect=0)
    tok("history", "svc", expect=0)
    tok("history", "svc", "--json", expect=0)
    tok("run", "svc", "--", "sh", "-c", "echo $TOK_SVC; echo $TOK_SVC >&2", expect=0)
    tok("run", "svc=OTHER", "--", "sh", "-c", 'printf "%s" "$OTHER"', expect=0)
    tok("get", "nope", expect=1)
    tok("copy", "svc", expect=0)
    assert clip.read_text() == V1  # the copy really happened
    tok("audit", expect=0)
    tok("audit", "svc", "--json", expect=0)
    tok("audit", "verify", expect=0)

    # Exposes: a template copy outside TOK_HOME, a manual place, and status in both forms.
    (tok_home.templates_dir / "svc.tmpl").write_text("token={{ token }}\n")
    rendered = tmp_path / "rendered.conf"
    tok("expose", "add", "svc", "template", f"target={rendered}", "source=svc.tmpl", expect=0)
    tok("expose", "add", "svc", "manual-note", "where=CI settings", expect=0)
    tok("expose", "confirm", "svc", expect=0)
    rendered.write_text(rendered.read_text() + "# by hand\n")
    tok("expose", "apply", expect=1)  # drift
    tok("expose", "apply", "svc", "--force", expect=0)
    tok("status", expect=0)
    tok("status", "svc", "--json", expect=0)
    tok("list", expect=0)

    # The trash: delete (with a template copy and a manual place), list, resurrect, purge.
    tok("delete", "svc", "--dry-run", expect=0)
    tok("delete", "svc", "--yes", expect=0)
    tok("list", "--deleted", expect=0)
    tok("list", "--deleted", "--json", expect=0)
    for entry_toml in tok_home.trash_root.glob("*/entry.toml"):  # in vault/, checked anyway
        texts.append((str(entry_toml.relative_to(tok_home.root)), entry_toml.read_text()))
    tok("resurrect", "svc", expect=0)
    tok("add", "gone", "--kind", "password", "--stdin", input=PW1 + "\n", expect=0)
    tok("delete", "gone", "--yes", expect=0)
    tok("purge", "--dry-run", expect=0)
    tok("purge", "--yes", expect=0)
    tok("add", "gone2", "--stdin", input=V5 + "\n", expect=0)
    tok("delete", "gone2", "--force", expect=0)

    # A fresh process, as a user would run it, including the pending-rotation warning path.
    tok_home.journal_file("svc").write_text("{}")
    # Fresh processes also start with an empty redact registry.
    for args in (["list"], ["status"], ["status", "--json"], ["show", "svc"], ["set", "svc", "--resume"], ["audit"],
                 ["audit", "--json"], ["history", "svc"], ["history", "svc", "--json"]):
        p = subprocess.run([sys.executable, "-m", "tokward.cli", *args], check=False,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL,
                           env={**os.environ})
        texts.append((" ".join(args) + " [subprocess]", p.stdout + p.stderr))
    tok_home.journal_file("svc").unlink()

    # Sanity: the scenario really used the values (so their absence below means something).
    assert tok_home.token_file("svc").read_text() == V1
    assert tok_home.token_file("db").read_text() == PW1
    archived = {p.read_text() for p in tok_home.archive_dir("svc").glob("*.tkn")}
    assert {V2, V3, V4} <= archived
    assert (tmp_path / "copy.txt").read_text() == V1
    assert rendered.read_text() == f"token={V1}\n"
    assert any((tok_home.backups_dir / "svc").iterdir())

    files = list(_files_that_must_be_clean(tok_home.root))
    assert tok_home.audit_log in files and tok_home.state_file("svc") in files
    assert tok_home.env_zsh.parent == tok_home.generated_dir
    assert tok_home.manifest in files and tok_home.global_state_file in files
    for path in files:
        texts.append((str(path.relative_to(tok_home.root)), path.read_text(errors="replace")))

    leaks = [(where, value) for where, text in texts for value in VALUES if value in text]
    assert leaks == []
    # A password's plain SHA-256 would be a guessing oracle; its fingerprint key stays put.
    oracles = [hashlib.sha256(pw.encode()).hexdigest()[:12] for pw in (PW1, PW2)]
    key = tok_home.fingerprint_key.read_bytes()
    assert [w for w, text in texts for o in (*oracles, key.hex()) if o in text] == []
    # The run output was masked, not silently dropped.
    assert any("***" in text for where, text in texts if where.startswith("run svc --"))


def test_ssh_key_body_never_printed_armor_not_redacted(tok_home, tmp_path):
    import shutil

    import pytest
    if shutil.which("ssh-keygen") is None:
        pytest.skip("ssh-keygen not available")
    key = tmp_path / "id_test"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "", "-f", str(key)],
                   check=True)
    lines = key.read_text().splitlines()
    armor, body = lines[0], [line for line in lines if not line.startswith("-----")]
    assert armor == "-----BEGIN OPENSSH PRIVATE KEY-----" and body

    runner = CliRunner()
    outputs = []
    for args in (["add", "k", "--kind", "ssh-key", "--from-file", str(key),
                  "--description", f"note {armor} end"],
                 ["show", "k"], ["show", "k", "--json"], ["list"], ["list", "--json"],
                 ["status"], ["history", "k"], ["audit"], ["set", "k", "--from-file", str(key),
                                                          "--yes"]):
        r = runner.invoke(app, args)
        outputs.append((args[0], r.stdout + r.stderr))
    assert [line for _, text in outputs for line in body if line in text] == []
    # The armor line is not a secret: the registry does not mask it.
    show = dict(outputs)["show"]
    assert f"note {armor} end" in show


# ---- encrypted vault: no plain value anywhere under the tok home ----------------------------


def test_no_plain_value_on_disk(tmp_path):
    from tokward import vaultcrypt
    from tokward.paths import TokHome

    home = TokHome.from_env()
    home.ensure()
    vaultcrypt.init(home)
    runner = CliRunner()

    def cli(*args, input=None):
        r = runner.invoke(app, list(args), input=input)
        assert r.exit_code == 0, (args, r.output)
        return r

    values = [f"LEAKCHECK_{n}_abcdefghijklmnop" for n in range(4)]
    (home.templates_dir / "svc.tmpl").write_text("token={{ token }}\n")
    target = tmp_path / "outside" / "app.conf"
    target.parent.mkdir()
    cli("add", "svc", "--stdin", input=values[0] + "\n")
    cli("add", "pw", "--kind", "password", "--stdin", input="hunter2 leak\n")
    cli("expose", "add", "svc", "template", f"target={target}", "source=svc.tmpl")
    cli("expose", "add", "svc", "env-file", "var=SVC_TOKEN")
    cli("expose", "add", "svc", "git-helper", "host=example.test", "username=u")
    cli("set", "svc", "--stdin", "--yes", input=values[1] + "\n")  # template backup made
    cli("set", "svc", "--stdin", "--yes", input=values[2] + "\n")
    cli("restore", "svc", "--yes")
    cli("add", "old", "--stdin", input=values[3] + "\n")
    cli("rename", "old", "older")
    cli("delete", "older", "--yes")
    cli("resurrect", "older")
    cli("delete", "older", "--yes")
    secrets = [v.encode() for v in values] + [b"hunter2 leak"]
    leaks = [str(f.relative_to(home.root)) for f in home.root.rglob("*")
             if f.is_file() and any(s in f.read_bytes() for s in secrets)]
    assert leaks == []
    assert values[1].encode() in target.read_bytes()  # the explicit expose is the plain copy
