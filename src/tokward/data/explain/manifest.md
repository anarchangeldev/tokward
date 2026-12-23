# manifest — config/tokens.toml

The manifest describes every token: what it is, how to check and rotate it, when it
expires, and where it is exposed. It never holds a value.

    [tokens.work_ci_api]
    description = "CI API token"
    provider    = "example"
    expires     = 2027-11-02
    check       = { plugin = "http-status", url = "https://ci.example.test/me" }
    meta        = { account = "ci-bot" }

    [[tokens.work_ci_api.expose]]
    plugin = "env-file"
    var    = "CI_API_TOKEN"

How it gets written:

- `tok add` and `tok expose add/remove` edit it for you.
- `tok edit NAME FIELD=VALUE` changes plain fields (description, provider, provider_name,
  expires, retired, meta.KEY).
- You can edit it by hand. tok keeps your comments and key order.

An invalid manifest stops tok with an error naming the line; nothing is dropped silently.
Every field: `tok explain token.FIELD` (the list is below).
