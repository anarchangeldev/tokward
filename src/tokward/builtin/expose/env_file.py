"""expose plugin `env-file` (live): export a token into shells through TOK_HOME/generated/env.zsh.

apply   regenerates env.zsh (paths only, no token values) and reports whether the user's
        zshrc already sources it. The zshrc is never written; the line to add is printed.
status  checks that env.zsh has the export line for this variable.
remove  regenerates env.zsh without this expose.
Agent sessions (see [agents] in settings.toml) return early and get no token exports.
"""

from __future__ import annotations

import os
import sys

from tokward.builtin import _contract
from tokward.expose import (
    EnvFileError,
    shell_quote,
    skip_key,
    write_env_zsh,
    zshrc_mentions,
    zshrc_path,
)
from tokward.manifest import Manifest, ManifestError, expose_id
from tokward.settings import Settings, SettingsError


def _fail(message: str, code: int = 2):
    _contract.reply({"state": "unknown", "message": message}, code)


def main() -> None:
    op = sys.argv[1] if len(sys.argv) > 1 else ""
    if op == "describe":
        _contract.reply({"kind": "live"})
    if op not in ("apply", "status", "remove"):
        _fail("unsupported op")
    var = _contract.arg("var")
    name = os.environ.get("TOK_NAME", "")
    if not var or not name:
        _fail("missing argument: var is required")
    home = _contract.home()

    if op == "status":
        try:
            lines = home.env_zsh.read_text().splitlines()
        except OSError:
            lines = []
        if any(line.startswith(f"export {var}=") for line in lines):
            _contract.reply({"state": "ok", "message": f"{var} exported by env.zsh"})
        try:  # sealed vault: env.zsh asks tok-reveal for the variables in env-vars
            sealed_rows = home.env_vars.read_text().splitlines()
        except OSError:
            sealed_rows = []
        if f"{var}\t{name}" in sealed_rows and any(" env-zsh" in line for line in lines):
            _contract.reply({"state": "ok", "message": f"{var} exported by env.zsh"})
        _contract.reply({"state": "missing", "message": f"env.zsh has no export for {var}"})

    try:
        manifest = Manifest.load(home.manifest, Settings.load(home))
    except (ManifestError, SettingsError) as e:
        _fail(str(e))
    skip = None
    if op == "remove" and os.environ.get("TOK_REMOVING") == "1" and name in manifest.tokens:
        for ref in manifest.tokens[name].expose:
            if ref.plugin == "env-file" and ref.args.get("var") == var:
                skip = skip_key(name, expose_id(ref))
    try:
        write_env_zsh(home, manifest, skip=skip)
    except EnvFileError as e:
        _fail(str(e), 1)

    if op == "remove":
        if skip is None:
            # Not a real removal (no TOK_REMOVING): the expose stays, so just report the rewrite.
            _contract.reply({"state": "ok", "message": "env.zsh regenerated"})
        _contract.reply({"state": "missing", "message": f"{var} removed from env.zsh"})
    if zshrc_mentions(home.env_zsh):
        _contract.reply({"state": "ok", "message": f"{var} exported by env.zsh"})
    _contract.reply({"state": "ok",
                     "message": f"add to {zshrc_path()}: source {shell_quote(str(home.env_zsh))}"})


if __name__ == "__main__":
    main()
