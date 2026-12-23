# rotation — replacing a value, all or nothing

`tok set NAME` (you paste the new value), `tok rotate NAME` (the configured rotate plugin)
and `tok restore NAME` (a version from the archive) all run the same transaction:

1. **Lock** the token; a second rotation fails at once.
2. **Journal** every step in var/journal/NAME.json (names and fingerprints, never values).
3. **Preflight**: a copy in drift or missing stops the rotation before you are asked for
   anything (`--force` overrides, a backup is still taken).
4. **Candidate** goes to vault/staging/.
5. **Check** the candidate. If it is invalid, nothing changes and the candidate is archived
   as rejected.
6. **Activate**: the old value goes to the archive, the candidate becomes NAME.tkn.
7. **Copies**: every template expose is rewritten.
8. **Checklist**: manual places to update; programs already running keep the old value
   until restarted.

`--dry-run` prints the plan and changes nothing. `--expires YYYY-MM-DD` sets the new expiry
(at a terminal tok asks).

**revokes_old** — does a new token at the provider kill the old one? If not (always true
for `set` and `restore`), a failed copy write rolls everything back to the old value. If it
does, tok finishes at any cost: it retries, then stops with a list of what is left.

**Interrupted?** Every command warns. Continue with `tok set NAME --resume` or undo with
`tok set NAME --abort`. No value is lost: it is always in NAME.tkn, staging/ or the archive.
