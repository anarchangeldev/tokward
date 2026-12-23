# expiry — the daily watch

A daily launchd job (`tok jobs run-due`, 9:00 by default) goes through every token that is
not retired and:

- runs its check, at most once a day;
- sends a notice when the check says invalid, or when it could not verify for 3 calendar
  days in a row;
- sends a notice when the expiry date crosses one of `warn_days` (14, 7, 3, 1 days by
  default); thresholds crossed together make one notice, titled "expired" once the date
  has passed.

Every notice is sent once per value: a new value starts fresh.

Where the date comes from: the check, if the provider reveals it; else the manifest's
`expires`. Set it with `tok edit NAME expires=YYYY-MM-DD`, or `--expires` on a rotation.

Where notices go: `[[notify]]` in settings.toml, macOS notifications by default
(tok explain notify).

Install or move the job: `tok setup --only jobs` (or `tok jobs install`). Look at what is
coming: `tok list --expiring 30d`.
