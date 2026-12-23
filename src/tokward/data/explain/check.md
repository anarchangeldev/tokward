# check — is the token still alive?

A check plugin asks the provider whether the token works. Configure one per token:

    check = { plugin = "http-status", url = "https://api.example.test/me" }

The exit code is the answer:

    0  valid         the provider accepted it          the daily job says nothing
    1  invalid       the provider clearly rejected it  notice at once
    2  unverifiable  no answer: VPN, DNS, network       notice after 3 calendar days

1 and 2 are different on purpose: a VPN that is down must never look like an expired token.

Where checks run:

- `tok check [NAME]` — now, by hand; results are stored and `tok status` shows them.
- the daily job — at most once a day per token (tok explain expiry).
- every rotation — the new value is checked before it becomes active (tok explain rotation).

A check can also report the expiry date; then it wins over the manifest's `expires`.

Each plugin: `tok explain check.PLUGIN` (the list is below). Write your own: tok explain
plugins.
