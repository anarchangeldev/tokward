"""Keep the README honest: its quickstart runs, its examples load, it names every command."""

import hashlib
import os
import re
import shutil
import stat
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
import typer

from tokward.cli import app
from tokward.manifest import Manifest, PluginRef
from tokward.plugins import PluginRunner

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
README_CZ = ROOT / "README_CZ.md"
EXAMPLES = ROOT / "docs" / "examples"
EXAMPLE_PLUGIN = EXAMPLES / "plugins" / "check" / "my-api"

# The uv cache of the real user, read before conftest moves HOME into tmp_path: the
# quickstart shim must not rebuild the project into an empty cache on every run.
_UV_CACHE = os.environ.get("UV_CACHE_DIR") or subprocess.run(
    ["uv", "cache", "dir"], capture_output=True, text=True).stdout.strip()

# Denylisted terms (pre-public scrub), stored only as SHA-256 hex digests
# of the lowercased term, its words joined by single spaces, so the terms themselves never
# appear in the repository. Scanned text is lowercased, split into words ([a-z0-9]+), and
# every unigram, bigram and trigram is hashed. The last entry is a canary used by the
# sanity check below; it must never occur in a scanned file.
DENYLIST_SHA256 = frozenset({
    "79d8b15fd08fb8a6bb4fccb02a8be4b7bbd1d702ad12abf757692e273a6cb923",
    "80813d22822bb0f4e876e6aea0aaa6edd13a121c44c1610f302b6f98aa540fdb",
    "5439bad8edac46b92e00acb6f190b179f7927e2775e6b3870dc3b57a2c5c8900",
    "bbd61423dc1ccd5532feb72be66cf0b469c0db241aee4e87a94c7df0349deae6",
    "651b2c67d53613630734935b1b7ac642f500543630d5833c277383eb12e5f182",
    "490414ac86e4c55e14cef6327f283f8cfd68dfb38e5c849214e32115e1170808",
    "424e9661130eeeb05edccfd89125d903eafd4e9f9cdf6d0b88fff6b51df92a69",
    "fd61a727adef468a4b08f54666a01617e6aa4beb01604637f5181bed2eb14abd",
    "4589b09c11860056ae8f03f64ad546684d474565611e3d8d66e5ee8a89ab5870",
    "e4c6b358733fb3cc7c6abb5900ce9cd0f239747e024746e75ba74283cdeb5779",
    "7f69575b646602514de5c8911fafd66b4912768e8693371d312e27992b698859",  # canary
})
CANARY = "tokward denylist canary"


def _denylisted_ngrams(text: str) -> set[int]:
    """Positions (word index) of every 1-, 2- or 3-gram whose digest is denylisted."""
    words = re.findall(r"[a-z0-9]+", text.lower())
    hits = set()
    for n in (1, 2, 3):
        for i in range(len(words) - n + 1):
            gram = " ".join(words[i:i + n])
            if hashlib.sha256(gram.encode()).hexdigest() in DENYLIST_SHA256:
                hits.add(i)
    return hits


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _bash_blocks(text: str) -> list[str]:
    return re.findall(r"^```bash\n(.*?)^```", text, re.MULTILINE | re.DOTALL)


def _quickstart_section() -> str:
    text = _text(README)
    m = re.search(r"^## Quickstart.*?$", text, re.MULTILINE)
    assert m, "README has no '## Quickstart' section"
    end = text.find("\n## ", m.end())
    return text[m.end():end]


def _quickstart_block() -> str:
    blocks = _bash_blocks(_quickstart_section())
    assert blocks, "no ```bash block under Quickstart"
    return blocks[0]


def _quickstart_expected() -> list[str]:
    blocks = re.findall(r"^```text\n(.*?)^```", _quickstart_section(), re.MULTILINE | re.DOTALL)
    assert blocks, "no ```text block with the expected output under Quickstart"
    return [line for line in blocks[0].splitlines() if line.strip()]


def test_quickstart_block_runs(tmp_path):
    block = _quickstart_block()
    assert "# (install step)" in block, "mark the install line with '# (install step)'"
    script = "\n".join(line for line in block.splitlines() if "# (install step)" not in line)
    shim_dir = tmp_path / "shim"
    shim_dir.mkdir()
    shim = shim_dir / "tok"
    shim.write_text(f'#!/bin/sh\nexec uv run --quiet --project "{ROOT}" tok "$@"\n')
    shim.chmod(0o755)
    env = {**os.environ, "PATH": f"{shim_dir}:{os.environ['PATH']}"}
    if _UV_CACHE:
        env["UV_CACHE_DIR"] = _UV_CACHE
    r = subprocess.run(["bash", "-e", "-c", script], cwd=tmp_path, env=env,
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, f"stdout:\n{r.stdout}\nstderr:\n{r.stderr}"
    expected = _quickstart_expected()
    assert "the command sees a 30-character token" in expected
    assert "  no exposes" in expected
    out_lines = r.stdout.splitlines()
    missing = [line for line in expected if line not in out_lines]
    assert not missing, f"expected output not printed: {missing}\nstdout:\n{r.stdout}"
    assert "example_token_value_1234567890" not in r.stdout + r.stderr


def test_example_manifest_is_valid():
    manifest = Manifest.load(EXAMPLES / "tokens.toml")
    assert manifest.tokens
    plugins = {ref.plugin for spec in manifest.tokens.values() for ref in spec.expose}
    assert {"git-helper", "env-file", "template", "file-ref", "manual-note"} <= plugins
    assert manifest.warnings == []  # no deprecated [notify] / [agents] in the example


def test_example_settings_are_valid_and_match_the_defaults():
    from tokward.settings import Settings
    s = Settings.parse((EXAMPLES / "settings.toml").read_text())
    defaults = Settings()
    for key in ("warn_days", "plugin_timeout", "clipboard_clear_seconds", "jobs_hour",
                "jobs_minute", "unverifiable_after_days", "run_mask", "agent_markers"):
        assert getattr(s, key) == getattr(defaults, key), key
    assert [r.plugin for r in s.notify] == ["macos", "command"]


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        auth = self.headers.get("Authorization")
        self.send_response(200 if auth == "Bearer GOOD" else 401)
        self.end_headers()

    def log_message(self, *a):
        pass


@pytest.fixture
def server():
    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/"
    srv.shutdown()


def test_example_plugin_follows_contract(tok_home, server):
    assert EXAMPLE_PLUGIN.is_file()
    assert EXAMPLE_PLUGIN.stat().st_mode & stat.S_IXUSR, "the example plugin must be executable"
    dest = tok_home.plugins_dir / "check" / "my-api"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(EXAMPLE_PLUGIN, dest)
    runner = PluginRunner(tok_home)

    def check(url, value):
        ref = PluginRef(plugin="my-api", args={"url": url}, timeout=30)
        return runner.run("check", ref, "check", token="svc_demo", value=value)

    good = check(server, "GOOD")
    assert good.exit_code == 0 and good.data["valid"] is True
    bad = check(server, "BAD")
    assert bad.exit_code == 1 and bad.data["valid"] is False
    assert "BAD" not in str(bad.data) + bad.stderr
    dead = check("http://127.0.0.1:1/", "GOOD")
    assert dead.exit_code == 2 and "valid" not in dead.data


def _command_paths(group, prefix: str = "tok") -> list[str]:
    paths = []
    for name, cmd in group.commands.items():
        if cmd.hidden:  # internal plumbing (the fzf-tab preview), not part of the interface
            continue
        path = f"{prefix} {name}"
        paths.append(path)
        if hasattr(cmd, "commands"):
            paths.extend(_command_paths(cmd, path))
    return paths


def test_readme_mentions_every_command():
    text = _text(README)
    paths = _command_paths(typer.main.get_command(app))
    for group in ("expose", "jobs", "audit", "integrations", "setup"):
        assert f"tok {group}" in paths
    assert "tok expose confirm" in paths and "tok jobs run-due" in paths
    missing = [p for p in paths if p not in text]
    assert not missing, f"README does not mention: {missing}"
    assert "tok audit verify" in text


def test_denylist_matcher_finds_the_canary():
    assert hashlib.sha256(CANARY.encode()).hexdigest() in DENYLIST_SHA256
    assert _denylisted_ngrams("Some text with Tokward-Denylist_Canary inside.")
    assert not _denylisted_ngrams("tokward keeps each token in one file")


def test_readme_has_no_company_references():
    files = [README, README_CZ, *sorted(p for p in EXAMPLES.rglob("*") if p.is_file())]
    hits = [f"{path.relative_to(ROOT)}: word {i}" for path in files
            for i in sorted(_denylisted_ngrams(_text(path)))]
    assert not hits, f"denylisted terms found: {hits}"


def _h2(text: str) -> list[str]:
    inside = False
    heads = []
    for line in text.splitlines():
        if line.startswith("```"):
            inside = not inside
        elif not inside and line.startswith("## "):
            heads.append(line)
    return heads


def test_readme_cz_has_same_sections():
    en, cz = _text(README), _text(README_CZ)
    assert len(_h2(cz)) == len(_h2(en))
    missing = [b.splitlines()[0] for b in _bash_blocks(en) if b not in cz]
    assert not missing, f"bash blocks missing from README_CZ.md: {missing}"
    assert "README_CZ.md" in en and "README.md" in cz


ALL_PATHS = _command_paths(typer.main.get_command(app))


@pytest.mark.parametrize("path", ["tok", *ALL_PATHS])
def test_tok_help_matches_dash_dash_help(path):
    from typer.testing import CliRunner
    words = path.split()[1:]
    via_help = CliRunner().invoke(app, ["help", *words])
    via_flag = CliRunner().invoke(app, [*words, "--help"])
    assert via_help.exit_code == via_flag.exit_code == 0, via_help.output
    assert via_help.stdout == via_flag.stdout


def test_tok_help_unknown_command():
    from typer.testing import CliRunner
    r = CliRunner().invoke(app, ["help", "nope"])
    assert r.exit_code == 1 and "no such command 'nope'" in r.output


def test_every_command_has_help_text():
    def walk(cmd, path):
        yield path, cmd
        for name, sub in getattr(cmd, "commands", {}).items():
            yield from walk(sub, f"{path} {name}")
    commands = list(walk(typer.main.get_command(app), "tok"))
    missing = [p for p, c in commands if not (c.help or "").strip()]
    assert not missing, f"commands without help text: {missing}"
    options = [f"{p} {o.opts[0]}" for p, c in commands if not c.hidden for o in c.params
               if o.param_type_name == "option" and not o.hidden and not (o.help or "").strip()]
    assert not options, f"options without help text: {options}"


def test_changelog_covers_the_current_version():
    import tomllib
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    sections = re.findall(r"^## (\S+)", (ROOT / "CHANGELOG.md").read_text(), re.M)
    assert version in sections, f"CHANGELOG.md has no section for {version}"
    assert sections[0] in ("Unreleased", version), "newest CHANGELOG section must be on top"
