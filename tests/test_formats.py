"""Output formats: the template engine, settings.toml [formats], and tok get/emit with them."""

import base64
import json

import pytest
from typer.testing import CliRunner

from tokward import formats
from tokward.cli import app
from tokward.settings import Settings, SettingsError

V = "TESTVALUE_abcdefghij0123"


@pytest.mark.parametrize("template, fields, expected", [
    ("{token}", {"token": "T"}, "T"),
    ("Bearer {token}", {"token": "T"}, "Bearer T"),
    ("Basic {base64:{username}:{token}}", {"token": "T", "username": "u"},
     "Basic " + base64.b64encode(b"u:T").decode()),
    ("{{literal}} {token} {meta.site}", {"token": "T", "meta.site": "s"}, "{literal} T s"),
])
def test_render(template, fields, expected):
    assert formats.render(template, fields) == expected


@pytest.mark.parametrize("template, message", [
    ("{nope} {token}", "unknown field {nope}"),
    ("{token", "unmatched '{'"),
    ("token}", "unmatched '}'"),
    ("plain", "must contain {token}"),
])
def test_bad_templates(template, message):
    with pytest.raises(formats.FormatError, match=message.replace("{", r"\{").replace("}", r"\}")):
        formats.check(template)


def test_missing_field_names_the_field_not_a_value():
    with pytest.raises(formats.FormatError) as e:
        formats.render(formats.PRESETS["basic"], {"token": V})
    assert "{username}" in str(e.value) and V not in str(e.value)


def test_resolve_names_and_inline_templates():
    custom = {"gitlab": "PRIVATE-TOKEN {token}"}
    assert formats.resolve("gitlab", custom) == "PRIVATE-TOKEN {token}"
    assert formats.resolve("bearer", custom) == "Bearer {token}"
    assert formats.resolve("x {token}", custom) == "x {token}"
    with pytest.raises(formats.FormatError, match="unknown format 'nope'"):
        formats.resolve("nope", custom)


def test_settings_formats():
    s = Settings.parse('[formats]\ngitlab = "PRIVATE-TOKEN {token}"\n')
    assert s.formats == {"gitlab": "PRIVATE-TOKEN {token}"}
    for text, message in [('[formats]\nbasic = "{token}"\n', "built in"),
                          ('[formats]\nx = "no field"\n', "must contain {token}"),
                          ('[formats]\nX = "{token}"\n', "must match"),
                          ('[formats]\nx = 3\n', "must be a string")]:
        with pytest.raises(SettingsError, match=message.replace("{", r"\{").replace("}", r"\}")):
            Settings.parse(text)


@pytest.fixture
def cli():
    runner = CliRunner()
    return lambda *a, input=None: runner.invoke(app, list(a), input=input)


@pytest.fixture
def added(cli, tok_home):
    assert cli("add", "svc", "--stdin", input=V + "\n").exit_code == 0
    return tok_home


def test_get_without_format_is_unchanged(cli, added):
    assert cli("get", "svc").stdout == V


def test_get_formats(cli, added):
    assert cli("get", "svc", "--format", "bearer").stdout == f"Bearer {V}"
    basic = cli("get", "svc", "-f", "basic", "--username", "u").stdout
    assert basic == "Basic " + base64.b64encode(f"u:{V}".encode()).decode()
    assert cli("get", "svc", "-f", "token {token}").stdout == f"token {V}"


def test_header_json_for_headers_helper(cli, added):
    r = cli("emit", "svc", "-f", "basic", "--username", "u", "--header", "Authorization")
    assert r.exit_code == 0, r.output
    assert json.loads(r.stdout) == {"Authorization": "Basic " + base64.b64encode(
        f"u:{V}".encode()).decode()}


def test_username_and_meta_from_the_token(cli, added):
    assert cli("edit", "svc", "meta.username=bot", "meta.site=ci").exit_code == 0
    expected = "Basic " + base64.b64encode(f"bot:{V}".encode()).decode()
    assert cli("get", "svc", "-f", "basic").stdout == expected
    assert cli("get", "svc", "-f", "{meta.site}:{token}").stdout == f"ci:{V}"


def test_settings_format_by_name(cli, added):
    added.settings.write_text('[formats]\ngitlab = "PRIVATE-TOKEN {token}"\n')
    assert cli("get", "svc", "-f", "gitlab").stdout == f"PRIVATE-TOKEN {V}"


@pytest.mark.parametrize("args, message", [
    (["-f", "basic"], "{username}"),
    (["-f", "nope"], "unknown format"),
    (["-f", "{oops} {token}"], "unknown field"),
])
def test_format_errors_print_no_value(cli, added, args, message):
    r = cli("get", "svc", *args)
    assert r.exit_code == 1 and message in r.output and V not in r.output


def test_emit_is_audited_as_emit_with_the_format_not_the_value(cli, added):
    assert cli("emit", "svc", "-f", "bearer", "--header", "Authorization").exit_code == 0
    log = json.loads(cli("audit", "svc", "--json").stdout)
    [entry] = [e for e in log if e["action"] == "emit"]
    assert entry["details"] == {"format": "bearer", "header": "Authorization"}
    assert V not in added.audit_log.read_text()
