# audit — who did what

var/audit.log records every action, one JSON line each: time, actor, action, token,
fingerprint, result, details. Never a value: `tok run` logs only the command name.

- **actor** comes from TOK_ACTOR, else your user name. An agent session sets it
  (tok explain agents). It is a claim, not proof.
- **Hash chain**: each record holds the hash of the one before it, so a changed or removed
  record breaks the chain. `tok audit verify` finds the first broken line; `tok status`
  warns until verification passes again.

The chain makes silent edits visible; it does not prevent them.

Read it: `tok audit [NAME]`, `tok audit --json`. Records keep the name a token had at the
time: after `tok rename OLD NEW` the `rename` record and everything later are under NEW,
everything earlier under OLD.
