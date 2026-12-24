# doctor — is everything really connected?

`tok doctor` checks for real, not from what was stored last time, and changes nothing: no
check result is saved, no file is repaired or created. It leaves one audit record, because it read
values. Run it after you changed something, or when a tool stops working.

- **setup**: every step of `tok setup`; `-` marks an optional one you did not take
- **check**: every token that has a check, asked at its provider now (tok explain check)
- **expose**: every place a token goes to, as in `tok status`
- **token**: a missing value, a near expiry, an unfinished rotation, rename or delete
- **audit**: the hash chain of the log
- **backup**: how old the last good one is
- **leaks**: whether state, logs, config or generated files of tok hold a token value,
  current or archived. Only vault/ may. Values shorter than 8 characters are not looked for.

Only problems are listed one by one; `tok doctor --all` lists every token and place.

Exit code: 0 all fine, 1 a problem, 2 no problem but something could not be verified (a VPN
that is down, a manual place nobody confirmed). Retired tokens are left out.

Tokens in files outside tok: tok explain scan.
