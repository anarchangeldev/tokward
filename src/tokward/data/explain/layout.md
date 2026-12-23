# layout — where tok keeps things

Everything lives in the tok home, `~/.tokward` by default (set TOK_HOME to move it):

    config/      what you write; no values, safe to read and version
      tokens.toml      the manifest: tokens and their exposes (tok explain manifest)
      settings.toml    global settings, optional (tok explain settings)
      templates/       sources for template exposes
      plugins/TYPE/    your own plugins, preferred over built-in ones
    vault/       the ONLY place with values, mode 700; sealed once the vault is
                 initialised (tok explain vault)
      NAME.tkn         the active value, mode 600
      archive/NAME/    every previous and rejected value, never deleted (except by
                       tok delete --force and tok purge)
      staging/         the candidate during a rotation
      backups/         copies of foreign files before tok wrote them
      trash/           deleted tokens, one NAME-<UTC time>/ each (tok explain delete)
      .fingerprint-key keys password fingerprints (tok explain kinds), never printed
      .recipient       public half of the vault key (the private half is in the Keychain)
      .recovery        the vault key sealed with your recovery passphrase (optional)
    generated/   tok rewrites these at any time; no values
      env.zsh          sourced by your zsh
      git-hosts        host -> username -> .tkn path (or @NAME), read by the git helper
      env-vars         VAR -> NAME for env.zsh once the vault is initialised
      bin/git-credential-tok
      bin/tok-reveal   opens a sealed value for the git helper and env.zsh
    var/         tok's bookkeeping; no values
      state/NAME.json  check results, expose records, warnings sent
      journal/         a rotation in progress
      audit.log        every action, hash-chained (tok explain audit)
      vault-recovery-confirmed  you said the recovery key is stored

Only vault/ holds values. config/ can go into its own git repository; generated/ can be
deleted (`tok expose apply` and `tok setup` write it again). Every write of a value is
atomic: temp file, fsync, rename.
