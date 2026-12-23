# clearance — access classes (planned)

Today every token is class D. Its strength (settings `clearance.enforce`) is `sealed` by
default: the value is encrypted on disk and tok opens it with the key from your Keychain,
without a prompt (tok explain vault); `plain` keeps plain files. Either way every program you
run can still ask tok for it. That is why the agent guards exist and why they are only
guards (tok explain agents).

The plan:

- Classes from D (everyday) up to the most sensitive; a higher class sees the lower ones.
- Strengths beyond sealed: `guarded` (cards and grants decide who may read) and `present`
  (Touch ID).
- A holder (you, an agent, a script) reads a class only with a pass. Passes are issued,
  listed, renewed and revoked separately, and can expire.
- A class unlocks through unlock plugins: Touch ID, password, keyfile, YubiKey.
- Revoking a holder rotates the keys of the affected classes; the audit shows what that
  holder read.

A `run-ref` expose records where a token is used; it permits nothing and grants nothing.

Only `clearance = "D"` is accepted so far, so tokens written today keep working when the
classes arrive.
