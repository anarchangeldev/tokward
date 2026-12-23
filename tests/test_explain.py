"""tok explain: complete (every field, setting and built-in plugin) and honest (every command
and explain reference in it exists)."""

import re
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from tokward import explain, schema, settings
from tokward.cli import app
from tokward.manifest import PluginRef
from tokward.plugins import PluginRunner

SRC = Path(explain.__file__).parent
TOPICS = sorted((SRC / "data" / "explain").glob("*.md"))


def _all_text() -> str:
    parts = [p.read_text() for p in TOPICS]
    for f in [*schema.TOKEN_FIELDS.values(), *schema.SETTINGS_FIELDS.values()]:
        parts += [f.meaning, f.change]
    for p in schema.PLUGINS.values():
        parts += [p.summary, p.example, *p.args.values()]
    return "\n".join(parts)


def test_every_token_key_the_manifest_reads_is_described():
    source = (SRC / "manifest.py").read_text()
    body = source[source.index("def _parse_token"):source.index("def _parse_ref")]
    read = set(re.findall(r'(?:body\.get|text)\("([a-z_]+)"', body))
    assert read == set(schema.TOKEN_FIELDS)


def test_every_setting_is_described():
    known = {f"{section}.{key}" for section, keys in settings._KEYS.items() for key in keys}
    assert known | {"notify", "formats"} == set(schema.SETTINGS_FIELDS)


def test_every_builtin_plugin_is_described():
    builtin = {f"{p.parent.name}.{p.stem.replace('_', '-')}"
               for p in (SRC / "builtin").glob("*/*.py") if not p.name.startswith("_")}
    assert builtin | {"rotate.manual"} == set(schema.PLUGINS)


def test_expose_kinds_match_what_the_plugins_declare(tok_home):
    runner = PluginRunner(tok_home)
    for name, plugin in schema.PLUGINS.items():
        kind, _, short = name.partition(".")
        if kind == "expose":
            res = runner.run("expose", PluginRef(short, {}), "describe", token="")
            assert res.data.get("kind") == plugin.kind, name


def test_editable_fields_come_from_the_schema():
    from tokward import cli
    assert set(cli._EDITABLE) == {k for k, f in schema.TOKEN_FIELDS.items() if f.editable}


@pytest.mark.parametrize("path", TOPICS, ids=lambda p: p.stem)
def test_topic_has_a_titled_heading(path):
    first = path.read_text().splitlines()[0]
    assert first.startswith(f"# {'tok' if path.stem == 'overview' else path.stem} — "), first


def _commands() -> set[str]:
    def walk(cmd, prefix):
        for name, sub in getattr(cmd, "commands", {}).items():
            yield f"{prefix} {name}".strip()
            yield from walk(sub, f"{prefix} {name}")
    return set(walk(typer.main.get_command(app), ""))


def test_every_command_mentioned_exists():
    commands = _commands()
    # in prose only `tok ...` in backticks is a command; schema examples and Change: lines
    # are commands wherever they say tok
    cmd = r"tok ([a-z][a-z-]*(?: [a-z][a-z-]*)?)"
    prose = "\n".join(p.read_text() for p in TOPICS)
    lines = [f.change for f in [*schema.TOKEN_FIELDS.values(), *schema.SETTINGS_FIELDS.values()]]
    lines += [p.example for p in schema.PLUGINS.values()]
    used = set(re.findall("`" + cmd, prose)) | set(re.findall(r"\b" + cmd, "\n".join(lines)))
    bad = sorted(u for u in used if u not in commands and u.split()[0] not in commands)
    assert not bad, f"explain mentions commands that do not exist: {bad}"


def test_every_explain_reference_resolves():
    refs = set(re.findall(r"tok explain ([a-z][a-z0-9_.-]*[a-z0-9])", _all_text()))
    known = set(explain.entries())
    placeholders = {r for r in refs if r.isupper() or r.split(".")[-1] in ("plugin", "field",
                                                                           "key", "name")}
    bad = sorted(r for r in refs - placeholders if r not in known)
    assert not bad, f"explain points at entries that do not exist: {bad}"


@pytest.mark.parametrize("entry", explain.entries())
def test_every_entry_renders(entry):
    text = explain.explain(entry)
    assert text.strip() and text.endswith("\n")


def test_cli_explain():
    r = CliRunner().invoke(app, ["explain"])
    assert r.exit_code == 0 and "Topics:" in r.stdout and "rotation" in r.stdout
    r = CliRunner().invoke(app, ["explain", "token.expires"])
    assert r.exit_code == 0 and "tok edit NAME expires=VALUE" in r.stdout
    r = CliRunner().invoke(app, ["explain", "--list"])
    assert r.stdout.split() == explain.entries()
    r = CliRunner().invoke(app, ["explain", "token.expire"])
    assert r.exit_code == 1 and "did you mean token.expires" in r.stderr


def test_explain_creates_no_home():
    from tokward.paths import TokHome
    home = TokHome.from_env()
    assert CliRunner().invoke(app, ["explain", "rotation"]).exit_code == 0
    assert not home.root.exists()
