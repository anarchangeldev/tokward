"""CLI: tok expose add/apply/remove/confirm, tok status, and rotations over template copies."""

import json

import pytest
from fakeplugins import make_plugin
from typer.testing import CliRunner

from tokward.cli import app
from tokward.context import Ctx
from tokward.manifest import expose_id
from tokward.values import fingerprint

OLD = "OLDTEMPLATE_value_000111"
NEW = "NEWTEMPLATE_value_222333"

# Copy expose that fails apply while TOK_ARG_FAIL exists.
COPYX = r'''
case "$1" in
  describe) echo '{"kind": "copy"}' ;;
  status) echo '{"state": "ok"}' ;;
  apply)
    if [ -f "$TOK_ARG_FAIL" ]; then cat > /dev/null; echo '{"message": "write failed"}'; exit 2; fi
    cat > "$TOK_ARG_TARGET"; echo '{"state": "ok", "recorded": {}}' ;;
  *) echo '{}'; exit 2 ;;
esac
'''


@pytest.fixture
def cli():
    runner = CliRunner()

    def invoke(*args, input=None):
        return runner.invoke(app, list(args), input=input)

    return invoke


@pytest.fixture
def svc(cli, tok_home):
    r = cli("add", "svc", "--stdin", input=OLD + "\n")
    assert r.exit_code == 0, r.output
    (tok_home.templates_dir / "svc.tmpl").write_text("token={{ token }}\n")
    return tok_home


def _backups(home):
    """Backup copies of foreign files (not the .intent hash files next to them)."""
    d = home.backups_dir / "svc"
    return sorted(p for p in d.iterdir() if p.suffix != ".intent") if d.is_dir() else []


def test_expose_add_writes_manifest_preserving_comments(cli, svc, tmp_path):
    text = svc.manifest.read_text()
    svc.manifest.write_text("# my tokens, by hand\n" + text.replace(
        "[tokens.svc]", "[tokens.svc]  # the service\n# inside the table"))
    target = tmp_path / "app.conf"
    r = cli("expose", "add", "svc", "template", f"target={target}", "source=svc.tmpl")
    assert r.exit_code == 0, r.output
    after = svc.manifest.read_text()
    assert after.startswith("# my tokens, by hand\n")
    assert "# the service" in after and "# inside the table" in after
    assert 'plugin = "template"' in after and "source = \"svc.tmpl\"" in after
    assert target.read_text() == f"token={OLD}\n"
    assert OLD not in r.output
    ctx = Ctx.load()
    [ref] = ctx.manifest.tokens["svc"].expose
    assert ref.args == {"target": str(target), "source": "svc.tmpl"}
    assert any(rec["action"] == "expose.add" for rec in ctx.audit.read("svc"))


def test_expose_add_failing_apply_keeps_entry_and_exits_1(cli, svc, tmp_path):
    r = cli("expose", "add", "svc", "template", f"target={tmp_path / 'a.conf'}",
            "source=missing.tmpl")
    assert r.exit_code == 1
    assert "missing.tmpl" in r.output
    assert len(Ctx.load().manifest.tokens["svc"].expose) == 1


def test_expose_add_rejects_bad_arguments(cli, svc):
    assert cli("expose", "add", "svc", "manual-note", "where").exit_code == 1
    assert cli("expose", "add", "svc", "manual-note", "plugin=x").exit_code == 1
    assert cli("expose", "add", "svc", "no-such-plugin", "a=b").exit_code == 1
    assert Ctx.load().manifest.tokens["svc"].expose == []


def test_expose_apply_drift_needs_force(cli, svc, tmp_path):
    target = tmp_path / "app.conf"
    cli("expose", "add", "svc", "template", f"target={target}", "source=svc.tmpl")
    target.write_text("changed by hand\n")
    r = cli("expose", "apply", "svc")
    assert r.exit_code == 1
    assert "tok expose apply svc --force" in r.output
    assert target.read_text() == "changed by hand\n"
    r = cli("expose", "apply", "--force")
    assert r.exit_code == 0, r.output
    assert target.read_text() == f"token={OLD}\n"


def test_expose_confirm_and_remove(cli, svc):
    assert cli("expose", "add", "svc", "manual-note", "where=CI settings").exit_code == 0
    assert cli("expose", "add", "svc", "manual-note", "where=Laptop app").exit_code == 0
    r = cli("status", "svc", "--json")
    assert [e["state"] for e in json.loads(r.stdout)["tokens"][0]["expose"]] == ["unknown"] * 2
    assert cli("expose", "confirm", "svc", "2").exit_code == 0
    r = cli("status", "svc", "--json")
    assert [e["state"] for e in json.loads(r.stdout)["tokens"][0]["expose"]] == ["unknown", "ok"]
    assert cli("expose", "confirm", "svc").exit_code == 0
    r = cli("status", "svc", "--json")
    assert [e["state"] for e in json.loads(r.stdout)["tokens"][0]["expose"]] == ["ok", "ok"]
    r = cli("expose", "remove", "svc", "1")
    assert r.exit_code == 0, r.output
    [ref] = Ctx.load().manifest.tokens["svc"].expose
    assert ref.args == {"where": "Laptop app"}
    assert cli("expose", "remove", "svc", "5").exit_code == 1


def test_rotation_rewrites_template_copy_and_marks_manual_unknown(cli, svc, tmp_path):
    target = tmp_path / "app.conf"
    cli("expose", "add", "svc", "template", f"target={target}", "source=svc.tmpl")
    cli("expose", "add", "svc", "manual-note", "where=CI settings")
    cli("expose", "confirm", "svc")
    r = cli("status", "svc", "--json")
    assert [e["state"] for e in json.loads(r.stdout)["tokens"][0]["expose"]] == ["ok", "ok"]

    r = cli("set", "svc", "--stdin", "--yes", input=NEW + "\n")
    assert r.exit_code == 0, r.output
    assert target.read_text() == f"token={NEW}\n"
    assert "update by hand: CI settings" in r.output
    r = cli("status", "svc", "--json")
    assert [e["state"] for e in json.loads(r.stdout)["tokens"][0]["expose"]] == ["ok", "unknown"]
    r = cli("status", "svc")
    assert "tok expose confirm svc 2" in r.output


def test_rotation_rollback_reapplies_old_value_to_template(cli, svc, tmp_path):
    make_plugin(svc, "expose", "copyx", COPYX)
    target = tmp_path / "app.conf"
    fail = tmp_path / "fail"
    cli("expose", "add", "svc", "template", f"target={target}", "source=svc.tmpl")
    assert cli("expose", "add", "svc", "copyx", f"target={tmp_path / 'other'}",
               f"fail={fail}").exit_code == 0
    fail.write_text("")
    r = cli("set", "svc", "--stdin", "--yes", input=NEW + "\n")
    assert r.exit_code == 1
    assert "previous value was restored" in r.output
    assert target.read_text() == f"token={OLD}\n"
    assert svc.token_file("svc").read_text() == OLD
    ctx = Ctx.load()
    eid = expose_id(ctx.manifest.tokens["svc"].expose[0])
    assert ctx.state.load("svc").expose[eid]["recorded"]["fingerprint"] == fingerprint(OLD)
    assert len(list(_backups(svc))) == 2  # before NEW, before OLD again
    r = cli("status", "svc", "--json")
    assert json.loads(r.stdout)["tokens"][0]["expose"][0]["state"] == "ok"


def test_status_shows_missing_token_file_and_marks(cli, svc, tmp_path):
    target = tmp_path / "app.conf"
    ref_file = tmp_path / "script.sh"
    ref_file.write_text(f"cat {svc.token_file('svc')}\n")
    cli("expose", "add", "svc", "template", f"target={target}", "source=svc.tmpl")
    cli("expose", "add", "svc", "file-ref", f"path={ref_file}")
    cli("expose", "add", "svc", "manual-note", "where=CI settings")
    cli("expose", "add", "svc", "file-ref", f"path={tmp_path / 'gone.sh'}")
    r = cli("status")
    assert r.exit_code == 0, r.output
    lines = r.output.splitlines()
    assert any("✓" in line and "template" in line for line in lines)
    assert any("✓" in line and "file-ref" in line for line in lines)
    assert any("?" in line and "manual-note" in line for line in lines)
    assert any("✗" in line and "gone.sh" in line for line in lines)
    assert "\x1b[" not in r.output  # no colors

    svc.token_file("svc").unlink()
    r = cli("status")
    assert r.exit_code == 0, r.output
    assert "missing" in r.output.splitlines()[0]
    assert "Traceback" not in r.output
    r = cli("status", "--json")
    assert r.exit_code == 0
    assert json.loads(r.stdout)["tokens"][0]["state"] == "missing"


def test_status_json(cli, svc, tmp_path):
    cli("expose", "add", "svc", "manual-note", "where=CI settings")
    svc.journal_file("svc").write_text(json.dumps({"step": "copies", "source": "rotate"}))
    glob = svc.global_state_file
    glob.write_text(json.dumps({"audit_verify": {"ts": "t", "ok": False, "first_bad": 3}}))
    r = cli("status", "--json")
    assert r.exit_code == 0, r.output
    data = json.loads(r.stdout)
    [tok] = data["tokens"]
    assert tok["name"] == "svc" and tok["state"] == "rotation pending"
    assert tok["rotation"] == {"step": "copies", "source": "rotate"}
    assert tok["check"] == "-" and tok["expires"] is None
    [e] = tok["expose"]
    assert e["index"] == 1 and e["plugin"] == "manual-note" and e["kind"] == "manual"
    assert e["state"] == "unknown" and e["id"].startswith("manual-note:")
    assert "tok set svc --resume" in " ".join(tok["hints"])
    assert not any("tok expose" in h for h in tok["hints"])  # copies lag until resumed
    assert data["audit"]["ok"] is False
    r = cli("status")
    assert "rotation pending" in r.output and "tok audit verify" in r.output


def test_list_counts_live_ok_exposes(cli, svc, tmp_path):
    cli("expose", "add", "svc", "manual-note", "where=CI settings")
    cli("expose", "add", "svc", "template", f"target={tmp_path / 'a.conf'}", "source=svc.tmpl")
    r = cli("list", "--json")
    assert json.loads(r.stdout)[0]["expose"] == {"ok": 1, "total": 2}
    assert "1/2" in cli("list").output


# ---- SSH keys copied out of the vault --------------------------------------------------------

SSH_WARNING = ("this puts a copy of a private SSH key outside the vault; "
               "the ssh-config expose needs none")


def _add_ssh_key(cli, make_ssh_key):
    r = cli("add", "k", "--kind", "ssh-key", "--from-file", str(make_ssh_key()))
    assert r.exit_code == 0, r.output


def test_env_file_on_ssh_key_warns_but_works(cli, tok_home, make_ssh_key):
    _add_ssh_key(cli, make_ssh_key)
    r = cli("expose", "add", "k", "env-file", "var=K_KEY")
    assert r.exit_code == 0, r.output
    assert f"warning: {SSH_WARNING}" in r.stderr
    assert "added expose 1 to k" in r.stdout


def test_no_warning_for_tokens(cli, svc):
    r = cli("expose", "add", "svc", "env-file", "var=SVC_TOKEN")
    assert r.exit_code == 0, r.output
    assert "SSH" not in r.stderr


def test_status_notes_ssh_key_copy(cli, tok_home, make_ssh_key):
    _add_ssh_key(cli, make_ssh_key)
    assert cli("expose", "add", "k", "env-file", "var=K_KEY").exit_code == 0
    [e] = json.loads(cli("status", "--json").stdout)["tokens"][0]["expose"]
    assert e["note"] == SSH_WARNING
    assert SSH_WARNING in cli("status").stdout


def test_status_has_no_note_for_tokens(cli, svc):
    assert cli("expose", "add", "svc", "env-file", "var=SVC_TOKEN").exit_code == 0
    [e] = json.loads(cli("status", "--json").stdout)["tokens"][0]["expose"]
    assert e["note"] is None


def test_get_ssh_key_refuses_formats(cli, tok_home, make_ssh_key):
    _add_ssh_key(cli, make_ssh_key)
    for fmt in ("bearer", "token {token}"):
        r = cli("get", "k", "--format", fmt)
        assert r.exit_code == 1 and "formats do not apply to SSH keys" in r.stderr
    r = cli("emit", "k", "-f", "basic")
    assert r.exit_code == 1 and "formats do not apply to SSH keys" in r.stderr
    assert cli("get", "k", "--format", "raw").exit_code == 0


def test_expose_add_web_login_rejects_bad_pattern(cli, svc):
    before = svc.manifest.read_text()
    r = cli("expose", "add", "svc", "web-login", "url=https://*.com", "username=bot")
    assert r.exit_code == 1
    assert "last two labels" in r.stderr
    assert svc.manifest.read_text() == before


def test_expose_add_web_login_needs_username(cli, svc):
    before = svc.manifest.read_text()
    r = cli("expose", "add", "svc", "web-login", "url=https://login.example.com")
    assert r.exit_code == 1
    assert "meta.username" in r.stderr
    assert svc.manifest.read_text() == before


def test_expose_add_web_login_ok(cli, svc):
    assert cli("edit", "svc", "meta.username=bot").exit_code == 0
    r = cli("expose", "add", "svc", "web-login", "url=https://login.*.example.com/login")
    assert r.exit_code == 0, r.output
    [ref] = Ctx.load().manifest.tokens["svc"].expose
    assert ref.plugin == "web-login"
    r = cli("status", "svc")
    assert r.exit_code == 0 and "web-login" in r.output and "login page" in r.output
