"""Run a token's check and record the outcome (state, expiry, audit)."""

from __future__ import annotations

from datetime import UTC, datetime

from tokward.context import Ctx
from tokward.plugins import PluginNotFound, PluginResult
from tokward.storage import TokenMissing


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def run_check(ctx: Ctx, name: str) -> PluginResult | None:
    """Check the active value. None = the token has no check configured.

    Exit 0/1 are verdicts (valid / invalid) and clear `unverifiable_since`; exit 2 means the
    token could not be verified and sets it once. The value never reaches state or audit.
    """
    spec = ctx.manifest.tokens[name]
    if spec.check is None:
        return None
    try:
        value = ctx.storage.read(name)
        res = ctx.runner.run("check", spec.check, "check", token=name, value=value)
    except TokenMissing:
        res = PluginResult(2, {"message": "token file is missing"}, "")
    except PluginNotFound:
        res = PluginResult(2, {"message": f"check plugin '{spec.check.plugin}' not found"}, "")
    current = ctx.state.load(name).current_version()
    record(ctx, name, res, current.get("fingerprint") if current else None)
    return res


def record(ctx: Ctx, name: str, res: PluginResult, fingerprint: str | None) -> None:
    """Store a check outcome for the version with `fingerprint` (state + audit).

    Shared by `run_check` and rotation (which checks the candidate before activating it).
    An expiry the check revealed goes onto that version.
    """
    now = _now()
    expires = res.data.get("expires") if res.exit_code == 0 else None
    expires = str(expires)[:10] if expires else None
    st = ctx.state.load(name)
    st.last_check = {"ts": now, "fingerprint": fingerprint, "exit": res.exit_code,
                     "valid": res.data.get("valid") if res.exit_code in (0, 1) else None,
                     "message": res.message, "expires": expires}
    if res.exit_code == 2:
        st.unverifiable_since = st.unverifiable_since or now
    else:
        st.unverifiable_since = None
    version = next((v for v in reversed(st.versions) if v.get("fingerprint") == fingerprint),
                   None)
    if expires and version is not None:
        version["expires"] = expires
        version["expires_source"] = "check"
    ctx.state.save(name, st)
    ctx.audit.append(
        "check", token=name, fingerprint=fingerprint,
        result="ok" if res.exit_code == 0 else "invalid" if res.exit_code == 1 else "error",
        details={"exit": res.exit_code, "valid": st.last_check["valid"]})
