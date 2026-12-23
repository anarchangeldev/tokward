# archive — nothing is ever deleted

Every value that stops being active goes to `vault/archive/NAME/TS_REASON.tkn`. TS is UTC
`YYYYMMDDTHHMMSSZ` and is the version id. Reasons:

- **replaced** — it was active and `tok set` or `tok rotate` replaced it.
- **restored-from** — it was active and `tok restore` replaced it.
- **rejected** — a candidate that never became active: its check failed, or the rotation
  was aborted or rolled back. Even a mistyped paste is kept.

Use it:

- `tok history NAME` — every version: time, reason, fingerprint, check result.
- `tok restore NAME [VERSION]` — make an archived version active again. This is a full
  rotation: checked first, copies rewritten.

Why keep everything: a rotation that went wrong can always be undone, and a value you
pasted by mistake can be found again. The price is that old values stay on disk. If an old
value leaked and still works at the provider, revoke it there and delete its file yourself;
tok never deletes one, except with the whole token: `tok delete NAME` moves the archive to
the trash, `tok delete NAME --force` and `tok purge` remove it for good (tok explain delete).
