# backup — the whole tok home in one encrypted file

Two things a backup is for: this Mac dies, or you move to another one.

    tok vault recovery --passphrase    once: the passphrase that opens your backups
    tok backup --to ~/Backups/tok      back up now, and every day from now on
    tok backup                         one more, right now
    tok export FILE                    a single file, e.g. to carry to a new Mac
    tok import FILE                    restore it there

**What is inside:** the values with their archive, the settings, templates and plugins,
state and the audit log. Not `generated/`: tok makes it again.

**How it is locked.** The content is sealed with your vault key, and the vault key travels
along sealed with your recovery passphrase. So the daily backup asks nothing, and a restore
needs only the passphrase (or the recovery key, if you kept that). Without a passphrase set,
tok makes no backup: nobody could open it.

Whoever gets hold of a backup can try passphrases on it offline, slowed down by scrypt. Use a
long one, a sentence. **A new passphrase opens only new backups**: older files still open with
the old one, so delete them if it leaked.

**The daily job** (`tok setup --only jobs`) makes one backup a day into the folder and
keeps the last 14 days that have one (`[backup] keep`). More backups on one day leave only
the newest of them. It leaves every other file alone, so two Macs can share a folder. tok
never creates the folder: when it is missing, the disk is probably not connected. After
three days without a good backup you get one notice. When a token has no value, or one that
does not open, tok still makes the backup, tells you once and deletes no older one until it
is fixed. macOS may keep background programs out of iCloud Drive, Documents or an external
disk until you allow it in System Settings → Privacy & Security, so check after a day that
a new file has appeared.

**Restoring.** On the new Mac install tok and run `tok import FILE`, best before `tok setup`.
tok checks the whole file first and refuses one that was changed; it never writes over a tok
home that has tokens. Then `tok setup` connects the shell, the daily job and the hook, and
`tok status` shows the places this Mac does not have. Copies in other programs' files
(`template`) come back with `tok expose apply NAME`.

It is a backup, not a sync: changes made on two Macs do not merge. The files of the old Mac stay
in the folder after an import; delete them yourself when you no longer need them.

In an agent session tok refuses `tok import` and `tok backup --to`; both are your call.
