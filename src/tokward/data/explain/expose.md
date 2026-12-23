# expose — where a token is used

An expose is one place that uses a token. Recording them is what lets tok tell you which
places are behind, and rewrite them in a rotation. Three kinds:

    kind    the value lives          after a rotation
    live    only in NAME.tkn         nothing to do: read at use
    copy    also in a foreign file   tok rewrites it
    manual  out of tok's reach       checklist, then tok expose confirm

States, as `tok status` shows them:

- **ok** — up to date.
- **stale** — holds an older version: `tok expose apply NAME`.
- **drift** — someone changed the file outside tok: look, then `tok expose apply NAME
  --force` (a backup is taken).
- **missing** — the file or the source template is gone.
- **unknown** — a manual place not yet confirmed (`tok expose confirm NAME INDEX`), or the
  plugin could not tell.

Commands: `tok expose add NAME PLUGIN KEY=VALUE...`, `tok expose apply [NAME]`,
`tok expose remove NAME INDEX`, `tok expose confirm NAME INDEX`.

An SSH key (kind `ssh-key`) goes to ssh through `ssh-config`, a live expose: ssh reads the
vault file itself; `tok setup --only ssh` adds the one `Include` line to `~/.ssh/config`
(before its first `Host` or `Match` line, backup first). Any other
expose of an SSH key puts a copy outside the vault; tok warns.

Each plugin: `tok explain expose.PLUGIN` (the list is below).
