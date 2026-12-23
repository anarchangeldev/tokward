# token — one secret, one file, many places

A token is one secret with a name and one active value. It can also be a password or an
ssh key (tok explain kinds); the entry is still called a token.

- **Name**: `[a-z0-9_-]+`, also the file name. Pick names that say what and where,
  e.g. `work_ci_api`. The name is the token's identity (manifest key, `NAME.tkn`, archive,
  state, generated maps); change it only with `tok rename`.
- **Value**: one line in `vault/NAME.tkn` (mode 0600, no trailing newline). A program that
  cannot do anything smarter can read that file.
- **Entry in the manifest**: `[tokens.NAME]` in `config/tokens.toml` holds everything else:
  description, provider, check, rotation, expiry, notes and its exposes. Never the value.
- **History**: every previous value is kept in the archive (tok explain archive).

Life of a token:

1. `tok add NAME` — register it (hidden prompt, `--stdin`, `--from-clipboard`, or
   `--adopt` for an existing NAME.tkn).
2. `tok expose add NAME ...` — record where it is used (tok explain expose).
3. A check and an expiry date let tok watch it (tok explain check, tok explain expiry).
4. `tok set NAME` / `tok rotate NAME` — replace the value (tok explain rotation).
5. `tok rename OLD NEW` (or `tok edit OLD name=NEW`) — a new name: the value file,
   archive, state, backups, the `[tokens.OLD]` table and the generated git-hosts, env.zsh
   and ssh_config follow; the value is moved, never copied. A `file-ref` consumer reads
   `OLD.tkn` itself, so tok warns and you point it at `NEW.tkn`; a `run-ref` consumer
   asks tok for OLD, so tok warns which file to change and rewrites OLD to NEW in
   its `pattern`. Audit records made
   before the rename stay under OLD (`tok audit OLD`). Interrupted, it finishes when you
   run the same command again.
6. `tok edit NAME retired=true` — keep it for the record, stop watching it.
7. `tok delete NAME` — make it go away: everything moves to the trash, from where
   `tok resurrect NAME` brings it back and `tok purge` removes it for good
   (tok explain delete).

Look at one: `tok show NAME` (value masked), `tok history NAME`, `tok status NAME`.
