"""expose plugin `git-helper` (live): serve a token to git through git-credential-tok.

apply   copies the shell helper into TOK_HOME/generated/bin, regenerates the git-hosts map and
        points the global gitconfig at the helper (an empty entry first resets system helpers).
status  checks the map line and the gitconfig entries.
remove  drops the map line and the gitconfig keys unless another expose still uses the host.
The token value is never read or printed here.
"""

from __future__ import annotations

import os
import subprocess
import sys
from importlib import resources
from pathlib import Path

from tokward import gitenv, vaultcrypt
from tokward.atomic import atomic_write
from tokward.builtin import _contract
from tokward.expose import GitHostConflict, private_dirs, regenerate_git_hosts, skip_key
from tokward.manifest import Manifest, ManifestError, expose_id
from tokward.settings import Settings, SettingsError
from tokward.paths import TokHome


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "config", "--global", *args], env=gitenv.clean(),
                          capture_output=True, text=True)


def _get_all(key: str) -> list[str]:
    proc = _git("--get-all", key)
    return proc.stdout.splitlines() if proc.returncode == 0 else []


def helper_value(helper: Path) -> str:
    """Gitconfig value for the helper. Git hands helper values to the shell, so the path is
    single-quoted (each ' becomes '\\'') and prefixed with '!' to be run as a shell command."""
    return "!'" + str(helper).replace("'", "'\\''") + "'"


def install_helper(home: TokHome) -> Path:
    """Copy the shell helper to generated/bin (it finds the map at ../git-hosts)."""
    private_dirs(home.root, home.generated_dir, home.bin_dir)
    dest = home.git_helper
    data = (resources.files("tokward") / "data" / "git-credential-tok").read_bytes()
    atomic_write(dest, data, 0o755)
    return dest


def _fail(message: str, code: int = 2):
    _contract.reply({"state": "unknown", "message": message}, code)


def main() -> None:
    op = sys.argv[1] if len(sys.argv) > 1 else ""
    if op == "describe":
        _contract.reply({"kind": "live"})
    if op not in ("apply", "status", "remove"):
        _fail("unsupported op")
    host, username = _contract.arg("host"), _contract.arg("username")
    name = os.environ.get("TOK_NAME", "")
    if not host or not username or not name:
        _fail("missing argument: host and username are required")
    home = _contract.home()
    try:
        manifest = Manifest.load(home.manifest, Settings.load(home))
    except (ManifestError, SettingsError) as e:
        _fail(str(e))
    helper = home.git_helper
    key = f"credential.https://{host}.helper"
    ukey = f"credential.https://{host}.username"

    if op == "apply":
        try:
            regenerate_git_hosts(home, manifest)
        except GitHostConflict as e:
            _fail(str(e), 1)
        install_helper(home)
        want = ["", helper_value(helper)]
        if _get_all(key) != want:
            _git("--unset-all", key)
            for v in want:
                if _git("--add", key, v).returncode != 0:
                    _fail("git config failed")
        if _git(ukey, username).returncode != 0:
            _fail("git config failed")
        _contract.reply({"state": "ok", "message": f"git helper set for {host}"})

    if op == "status":
        problems = []
        where = f"@{name}" if vaultcrypt.initialised(home) else str(home.token_file(name))
        line = f"{host}\t{username}\t{where}"
        try:
            lines = home.git_hosts.read_text().splitlines()
        except OSError:
            lines = []
        if line not in lines:
            problems.append("git-hosts has no line for this host")
        if not (helper.is_file() and os.access(helper, os.X_OK)):
            problems.append("helper script is missing")
        if _get_all(key) != ["", helper_value(helper)]:
            problems.append(f"gitconfig {key} does not match")
        if problems:
            _contract.reply({"state": "missing", "message": "; ".join(problems)})
        _contract.reply({"state": "ok", "message": f"helper active for {host}"})

    # remove
    removing = os.environ.get("TOK_REMOVING") == "1"
    skip = None
    if removing:
        for ref in manifest.tokens[name].expose if name in manifest.tokens else []:
            if ref.plugin == "git-helper" and ref.args.get("host") == host \
                    and ref.args.get("username") == username:
                skip = skip_key(name, expose_id(ref))
    try:
        regenerate_git_hosts(home, manifest, skip=skip)
    except GitHostConflict as e:
        _fail(str(e), 1)
    still_used = any(
        host in line.split("\t", 1)[:1] for line in _safe_lines(home.git_hosts))
    if not still_used:
        _git("--unset-all", key)
        _git("--unset-all", ukey)
    _contract.reply({"state": "missing", "message": f"git helper removed for {host}"})


def _safe_lines(path: Path) -> list[str]:
    try:
        return path.read_text().splitlines()
    except OSError:
        return []


if __name__ == "__main__":
    main()
