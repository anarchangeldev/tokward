# settings — config/settings.toml

Global settings. Every key is optional; a missing file means the defaults. An invalid value
stops tok with an error naming the line; an unknown key (from a newer tok) is only a
warning.

    [defaults]
    warn_days = [14, 7, 3, 1]
    plugin_timeout = 30
    clipboard_clear_seconds = 30

    [jobs]
    hour = 9
    minute = 0
    unverifiable_after_days = 3

    [run]
    mask = "tty-auto"

    [backup]
    dir = "~/Backups/tok"        (not set by default; tok explain backup)
    keep = 14

    [agents]
    env_markers = { CLAUDECODE = "claude" }

    [[notify]]
    plugin = "macos"

A token's own `warn_days` wins over the default. After changing the job's time, run
`tok setup --only jobs`. Every key: `tok explain settings.KEY` (the list is below).
