"""expose plugin `ssh-config` (live): ssh reads an SSH key straight from the vault.

apply   regenerates TOK_HOME/generated/ssh_config (a Host block per expose, IdentityFile
        pointing at NAME.tkn) and reports whether the user's ssh config includes it. The
        user's ssh config is never written and nothing is created in ~/.ssh; the line to add
        is printed.
status  ok when the block is there, the Include is active and NAME.tkn has mode 0600.
remove  regenerates ssh_config without this expose.
The key itself is never read.
"""

from __future__ import annotations

import os
import stat
import sys

from tokward.builtin import _contract
from tokward.expose import (
    SSH_CONFIG,
    SshConfigError,
    skip_key,
    ssh_block,
    ssh_config_included,
    ssh_include_line,
    ssh_include_scoped,
    ssh_user_config_path,
    write_ssh_config,
)
from tokward.manifest import Manifest, ManifestError, expose_id
from tokward.paths import TokHome, display
from tokward.settings import Settings, SettingsError


def _fail(message: str, code: int = 2):
    _contract.reply({"state": "unknown", "message": message}, code)


def _include_hint(home: TokHome) -> str:
    if ssh_include_scoped(home):
        return (f"the Include in {display(ssh_user_config_path())} sits below a Host/Match line, "
                "where ssh applies it only to that block; move it to the top of the file")
    return f"add this line at the top of {display(ssh_user_config_path())}: {ssh_include_line(home)}"


def _status(home: TokHome, name: str, host: str, user: str | None) -> None:
    try:
        text = home.ssh_config.read_text()
        block = ssh_block(host, home.token_file(name), user)
    except (OSError, SshConfigError):
        text, block = "", None
    if block is None or "\n" + block not in text:
        _contract.reply({"state": "stale", "message": f"ssh_config has no block for {host}"})
    if not ssh_config_included(home):
        _contract.reply({"state": "missing", "message": _include_hint(home)})
    try:
        mode = stat.S_IMODE(home.token_file(name).stat().st_mode)
    except OSError:
        _contract.reply({"state": "missing", "message": f"{name}.tkn is missing"})
    if mode != 0o600:
        _contract.reply({"state": "stale",
                         "message": f"{name}.tkn has mode {mode:04o}; ssh needs 0600"})
    _contract.reply({"state": "ok", "message": f"ssh uses the vault key for {host}"})


def main() -> None:
    op = sys.argv[1] if len(sys.argv) > 1 else ""
    if op == "describe":
        _contract.reply({"kind": "live"})
    if op not in ("apply", "status", "remove"):
        _fail("unsupported op")
    host, user = _contract.arg("host"), _contract.arg("user")
    name = os.environ.get("TOK_NAME", "")
    if not host or not name:
        _fail("missing argument: host is required")
    home = _contract.home()

    if op == "status":
        _status(home, name, host, user)

    try:
        manifest = Manifest.load(home.manifest, Settings.load(home))
    except (ManifestError, SettingsError) as e:
        _fail(str(e))
    skip = None
    if op == "remove" and os.environ.get("TOK_REMOVING") == "1" and name in manifest.tokens:
        for ref in manifest.tokens[name].expose:
            if ref.plugin == SSH_CONFIG and ref.args.get("host") == host \
                    and ref.args.get("user") == user:
                skip = skip_key(name, expose_id(ref))
    try:
        write_ssh_config(home, manifest, skip=skip)
    except SshConfigError as e:
        _fail(str(e), 1)

    if op == "remove":
        if skip is None:
            # Not a real removal (no TOK_REMOVING): the expose stays, so just report the rewrite.
            _contract.reply({"state": "ok", "message": "ssh_config regenerated"})
        _contract.reply({"state": "missing", "message": f"{host} removed from ssh_config"})
    message = f"ssh uses the vault key for {host}"
    if not ssh_config_included(home):
        message += "; " + _include_hint(home)
    _contract.reply({"state": "ok", "message": message})


if __name__ == "__main__":
    main()
