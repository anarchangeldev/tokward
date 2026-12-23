"""Registering a token in the manifest, shared by `tok add` and `tok setup`."""

from __future__ import annotations

from datetime import UTC, datetime

from tokward import kinds, redact
from tokward.context import Ctx
from tokward.manifest import TokenSpec


def read_for_adopt(ctx: Ctx, name: str, kind: str = "token") -> tuple[str, bool]:
    """The value of an existing NAME.tkn normalized for `kind`; True when that changed it
    (the file is rewritten in the normalized form)."""
    raw = ctx.storage.read(name)
    for part in kinds.secret_parts(kind, raw):
        redact.register(part.strip())
    value = kinds.normalize(kind, raw, ctx.home.scratch_dir)
    for part in kinds.secret_parts(kind, value):
        redact.register(part)
    if value != raw:
        ctx.storage.write_active(name, value)
    return value, value != raw


def register(ctx: Ctx, spec: TokenSpec, value: str, source: str) -> str:
    """Add `spec` to the manifest, record its first version and audit it; return the fingerprint."""
    ctx.manifest.add_token(spec)
    ctx.manifest.save()
    fp = ctx.fingerprint(spec.name, value)
    st = ctx.state.load(spec.name)
    when = spec.expires
    version = {"fingerprint": fp, "created": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
               "source": source, "expires": when.isoformat() if when else None,
               "expires_source": "manual" if when else None}
    st.versions.append(kinds.with_ssh_key(version, spec.kind, ctx.home.token_file(spec.name)))
    ctx.state.save(spec.name, st)
    ctx.audit.append("add", token=spec.name, fingerprint=fp, details={"source": source})
    return fp
