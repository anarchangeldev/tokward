# Security policy

tokward holds secrets, so a security bug matters more here than elsewhere. Thank you for
reporting one.

## How to report

Report privately through GitHub: the **Security** tab of this repository →
**Report a vulnerability**. Please do not open a public issue or pull request for it.

Include what you did, what you expected and what happened, the `tok --version` output,
and your macOS version. Never send a real token, password or key; a made-up value shows
the problem just as well.

tokward is a personal project maintained in spare time. Reports are handled on a
best-effort basis; you will get an answer, and a fix goes out as soon as it is ready.
Only the latest version on `main` gets fixes.

## What counts

In scope, for example:

- a token value that appears where tok promises it never does: output, errors, logs,
  the audit, state files, argv or a plugin's environment;
- a sealed value readable on disk without the key;
- tok writing outside the places a user approved;
- a `web-login` pattern that matches a host it should not.

Already known and documented, so not a vulnerability by itself: everything listed in
[Security model](README.md#security-model) and [Known limitations](README.md#known-limitations).
tok is a safety net against mistakes, not a security boundary: a program running as your
own user can still call `tok`, and the Claude Code hook can be bypassed on purpose. A
report that finds a new way through one of these is still welcome when it shows that an
*accident* gets through.
