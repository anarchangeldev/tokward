# delete — the trash: delete, resurrect, purge

`tok delete NAME` removes a token added by mistake or no longer used. `retired = true`
only stops watching a token; delete makes it go away, with a safety net.

What it does:

- Shows what goes (the value file, how many archived versions, the state, each expose with
  its target) and asks. `--yes` does not ask, `--dry-run` only shows the steps. Without a
  terminal it needs `--yes` or `--force`.
- Moves, never copies, everything derived from the name (`vault/NAME.tkn`, the archive,
  staging, backups, `var/state/NAME.json`) into `vault/trash/NAME-<UTC time>/`, keeping
  their paths under the tok home, plus `entry.toml`: the `[tokens.NAME]` table exactly as it
  was (comments included), who deleted it and when. Then the table leaves `tokens.toml`
  (other tables and comments untouched) and git-hosts, env.zsh and ssh_config are
  regenerated without it.
- Never edits a foreign file. A `template` copy, a `file-ref` consumer or a manual place
  still holds the value (or a reference to it): tok prints a warning naming each one and
  will no longer update it. Revoke the value at the provider if it should stop working.
  A `run-ref` consumer is named too: asking tok for it will fail from now on.
- Refuses, changing nothing, while a rotation of NAME is pending (`tok set NAME --resume`
  or `--abort`) or a rename of NAME is unfinished.
- Interrupted, it finishes when you run `tok delete NAME` again: the value is always either
  in the vault or in the trash, never lost. Until then rotation, exposes, `tok edit`,
  `tok add`, `tok rename` and adoption by `tok setup` of NAME are refused.
- One `delete` audit record names the trash entry; earlier records stay.

`tok delete NAME --force` skips the question and the trash: the files are unlinked for good
(not overwritten; the bytes may stay on disk until reused). Nothing can bring them back.

The trash:

- `tok list --deleted` — name, deleted at, kind, archived versions (`--json` too). Never a
  value.
- `tok resurrect NAME` — brings the newest entry of NAME back: the files, the table
  (appended at the end of `tokens.toml`) and the live maps, then shows the expose status.
  Copies in foreign files may be stale: `tok expose apply NAME`. Refuses while NAME exists
  again; rename that one first (`tok rename`).
- `tok purge [NAME] [--older-than 30d] [--yes] [--dry-run]` — removes trash entries for good:
  all, every entry of NAME, and/or those deleted more than N days ago. Asks unless `--yes`.
  One `purge` audit record per entry.

Nothing else in tok looks into `vault/trash/`: a trashed `.tkn` is never a token, never an
unregistered file for `tok setup`, never checked by the daily job; `tok setup` keeps the
trash at mode 700 (directories) and 600 (files) like the rest of the vault.

Agents get none of these commands: the guard hook denies `tok delete`, `tok resurrect` and
`tok purge`, and tok itself refuses them, with no override, while an agent marker variable
(agents.env_markers) is set (tok explain agents).
