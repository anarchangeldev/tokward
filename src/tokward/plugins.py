"""Plugin runner: resolves and executes check/expose/notify/rotate plugins.

Contract (spec § 7): a plugin is an executable called as `<plugin> <op>`. Arguments arrive
as TOK_* environment variables; a token value arrives on stdin only, never in argv or env.
The plugin answers with a JSON object on stdout and an exit code (0 ok, 1 negative, 2 error).
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import signal
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tokward import authz, redact
from tokward.audit import current_actor
from tokward.manifest import PluginRef
from tokward.paths import TokHome

_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class PluginNotFound(Exception):
    pass


@dataclass
class PluginResult:
    exit_code: int
    data: dict
    stderr: str
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.exit_code == 0

    @property
    def message(self) -> str:
        return str(self.data.get("message", ""))


def _scrub(obj: Any) -> Any:
    """Redact every string (keys and values) in parsed JSON, after parsing."""
    if isinstance(obj, str):
        return redact.redact(obj)
    if isinstance(obj, list):
        return [_scrub(x) for x in obj]
    if isinstance(obj, dict):
        return {_scrub(k): _scrub(v) for k, v in obj.items()}
    return obj


_CONTRACT_VARS = {"TOK_NAME", "TOK_FINGERPRINT", "TOK_RECORDED", "TOK_ACTOR",
                  "TOK_FORCE", "TOK_REMOVING"}


def _is_contract_var(key: str) -> bool:
    """Per-call contract variables must not leak in from the parent shell."""
    return key.startswith("TOK_ARG_") or key in _CONTRACT_VARS


def _arg_env(args: dict[str, Any]) -> dict[str, str]:
    env = {}
    for key, val in args.items():
        name = "TOK_ARG_" + key.upper().replace("-", "_")
        env[name] = val if isinstance(val, str) else json.dumps(val)
    return env


class PluginRunner:
    def __init__(self, home: TokHome):
        self.home = home

    def resolve(self, kind: str, name: str) -> list[str]:
        """User plugin (executable file) first, then the built-in module."""
        if not _SAFE_NAME.match(name) or ".." in name or not _SAFE_NAME.match(kind):
            raise PluginNotFound(f"{kind} plugin '{name}' not found")
        user = self.home.plugins_dir / kind / name
        if user.is_file() and os.access(user, os.X_OK):
            return [str(user)]
        module = f"tokward.builtin.{kind}.{name.replace('-', '_').replace('.', '_')}"
        try:
            spec = importlib.util.find_spec(module)
        except (ModuleNotFoundError, ValueError):
            spec = None
        if spec is not None:
            # -I: neither the current directory nor PYTHONPATH may shadow tokward.
            return [sys.executable, "-I", "-m", module]
        raise PluginNotFound(f"{kind} plugin '{name}' not found")

    def run(
        self,
        kind: str,
        ref: PluginRef,
        op: str,
        *,
        token: str,
        value: str | None = None,
        stdin_json: dict | None = None,
        recorded: dict | None = None,
        fingerprint: str | None = None,
        extra_env: dict[str, str] | None = None,
    ) -> PluginResult:
        """Run a plugin op. A token value must always be passed as `value=` (never inside
        `stdin_json`) so that authorize and redact apply; the two are mutually exclusive."""
        if value is not None and stdin_json is not None:
            raise ValueError("value and stdin_json are mutually exclusive")
        argv = self.resolve(kind, ref.plugin)
        actor = current_actor()
        if value is not None:
            authz.authorize(actor, token, authz.Action.PLUGIN)
            value = value.rstrip("\n")
            redact.register(value)
            stdin = value
        else:
            stdin = json.dumps(stdin_json) if stdin_json is not None else ""
        env = {
            **{k: v for k, v in os.environ.items() if not _is_contract_var(k)},
            **_arg_env(ref.args),
            "TOK_NAME": token,
            "TOK_HOME": str(self.home.root),
            "TOK_FINGERPRINT": fingerprint or "",
            "TOK_RECORDED": json.dumps(recorded or {}),
            "TOK_ACTOR": actor,
            **(extra_env or {}),
        }
        try:
            proc = subprocess.Popen(
                [*argv, op], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, env=env, start_new_session=True,
            )
        except OSError:
            return PluginResult(2, {"message": "cannot execute plugin"}, "")
        try:
            out, err = proc.communicate(stdin.encode(), timeout=ref.timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                proc.kill()
            try:
                _, err = proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                err = b""
                for pipe in (proc.stdin, proc.stdout, proc.stderr):
                    if pipe:
                        pipe.close()
            return PluginResult(2, {"message": f"timed out after {ref.timeout}s"},
                                self._clean(err or b""), timed_out=True)
        stderr = self._clean(err)
        code = proc.returncode if proc.returncode in (0, 1, 2) else 2
        try:
            data = json.loads(out.decode(errors="replace") or "null")
        except json.JSONDecodeError:
            data = None
        if not isinstance(data, dict):
            return PluginResult(2, {"message": "invalid JSON from plugin"}, stderr)
        data = _scrub(data)
        return PluginResult(code, data, stderr)

    @staticmethod
    def _clean(raw: bytes) -> str:
        return redact.redact(raw.decode(errors="replace"))
