<p align="center">
  <a href="https://www.anarchangel.cz/projects/tokward">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="assets/banner-dark.svg">
      <img alt="tokward: trezor na tokeny, který ví, kde se který používá" src="assets/banner-light.svg" width="100%">
    </picture>
  </a>
</p>

<p align="center">
  <a href="https://github.com/anarchangeldev/tokward/actions/workflows/tests.yml"><img alt="Tests" src="https://img.shields.io/github/actions/workflow/status/anarchangeldev/tokward/tests.yml?branch=main&style=flat-square&label=tests"></a>
  <a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-b68cff?style=flat-square"></a>
  <a href="CHANGELOG.md"><img alt="Version" src="https://img.shields.io/badge/dynamic/toml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fanarchangeldev%2Ftokward%2Fmain%2Fpyproject.toml&query=project.version&label=version&style=flat-square&color=4fd6ea"></a>
  <a href="https://www.python.org/"><img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-3776AB?style=flat-square&logo=python&logoColor=white"></a>
  <a href="#known-limitations"><img alt="macOS" src="https://img.shields.io/badge/platform-macOS-0d1017?style=flat-square&logo=apple&logoColor=white"></a>
  <a href="#security-model"><img alt="Encrypted with age" src="https://img.shields.io/badge/encrypted%20with-age-5fe39a?style=flat-square"></a>
  <a href="#recipes"><img alt="Built for AI agents" src="https://img.shields.io/badge/built%20for-AI%20agents-ff8f6b?style=flat-square&logo=anthropic&logoColor=white"></a>
  <a href="README.md"><img alt="English" src="https://img.shields.io/badge/English-README-eee?style=flat-square"></a>
</p>

<p align="center">
  <a href="#quickstart-60-seconds"><b>Quickstart</b></a> · <a href="#install">Instalace</a> · <a href="#command-reference">Příkazy</a> · <a href="#security-model">Bezpečnost</a> · <a href="https://www.anarchangel.cz/projects/tokward">Stránka projektu ↗</a>
</p>

`tok` je trezor na tokeny, hesla a klíče, který ví, **kde se který používá**. Každé tajemství je
na jednom uzamčeném místě (jen pro vlastníka, v soukromé složce, archivované a auditované),
místo aby bylo rozkopírované po konfigurácích, historii shellu a přepisech chatů. Programy
a AI agenti dostanou hodnotu jen ve chvíli, kdy ji potřebují, a jen pro svůj proces.

Zatím jen macOS. Python 3.12+, instalace přes `uv`.

<p align="center"><img alt="Ukázka: tok add, tok run, tok list a tok audit v terminálu" src="assets/demo.gif" width="100%"></p>

## What & why

Každý token, heslo nebo klíč někde žije: v git konfiguraci, v `.zshrc`, v konfiguráku nástroje,
ve skriptu, v nastavení IDE. Po půl roce už nikdo neví kde všude, kdo k němu má přístup a kdy
vyprší. Pak jednoho rána přestane fungovat `git pull` a začne pátrání.

**tokward si to pamatuje za vás a přístupy rozdává s rozmyslem.**


<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/flow-cz-dark.svg">
    <img alt="Kam tok token předává: git, shell, jakýkoli příkaz, AI agent, konfiguráky" src="assets/flow-cz-light.svg" width="100%">
  </picture>
</p>

- **Ví, kde co je.** Ke každému přístupu vede mapu míst, kde se používá: git, shell, konfigurační
  soubory i ruční místa jako dialog v IDE. `tok status` ukáže všechna i s tím, jestli mají
  aktuální verzi.
- **Předává přístupy programům, ne lidem do schránky.** Git dostane token přes credential helper,
  shell přes generovaný `env.zsh`. Libovolný příkaz ho dostane jen do svého procesu:
  `tok run github -- gh pr list`. Hodnota nikde zbytečně neleží a neobjeví se ve výpisu.
- **Bezpečně pro AI agenty.** Agent token použije přes `tok run`, ale neuvidí ho a nevypíše ho do
  konverzace. Každý přístup jde do auditu: kdo, kdy, ke kterému tokenu, k čemu.
  Chrání před nehodou, ne před agentem, který se k hodnotě dostat chce
  ([Security model](#security-model)).
- **Šifrované na disku.** Hodnoty jsou zašifrované přes `age`; klíč leží v macOS Keychainu
  a tok si ho bere bez ptaní, takže se v běžném provozu nic nemění. Zatoulaný `cat`, záloha
  ani synchronizovaná složka už čitelný token neobsahují (kromě kopií, které nějaký nástroj
  potřebuje v čitelné podobě, viz [Security model](#security-model)).
- **Přežije ztrátu Macu.** `tok backup` drží denní šifrovanou kopii všeho ve složce, kterou
  zvolíte; `tok import` ji vrátí zpátky heslem pro obnovu.
- **Úrovně přístupu (clearance)** *(připravujeme)*. Agenti a skripty dostanou karty
  s oprávněními; nejcitlivější třídy se odemknou Touch ID.
- **Ví, že token žije.** Denní kontrola ho ověří proti službě a s předstihem upozorní na blížící se
  vypršení nebo na token, který přestal fungovat.
- **Provede rotací.** Nový token nejdřív ověří, zapíše ho všude, kam dosáhne, zbytek vypíše jako
  checklist a při chybě vrátí předchozí stav. Žádná verze se neztratí. Plně automatická rotace
  přes API poskytovatele *(připravujeme)* se zapojí do stejné transakce.

## How it compares

|                                                       | tok           | 1Password CLI | pass   | sops         | Doppler         |
| ----------------------------------------------------- | ------------- | ------------- | ------ | ------------ | --------------- |
| Sleduje, které soubory a nástroje tajemství používají | ✓             | –             | –      | –            | částečně        |
| Spustí příkaz s tajemstvím jen v jeho prostředí       | ✓ `tok run`   | ✓ `op run`    | –      | ✓ `exec-env` | ✓ `doppler run` |
| Vymění hodnotu u poskytovatele                        | –             | –             | –      | –            | některé služby  |
| Po rotaci přepíše kopie, s rollbackem                 | ✓             | –             | –      | –            | částečně        |
| Na požádání ověří, že token funguje                   | ✓             | –             | –      | –            | –               |
| Hook pro Claude Code proti čtení tajemství            | ✓             | –             | –      | –            | –               |
| Přihlásí AI agenta na web, heslo neuvidí              | ✓ `tok login` | ✓             | –      | –            | –               |
| Záznam, kdo tajemství použil                          | ✓ lokální     | ✓             | –      | volitelně    | ✓               |
| Šifrované na disku                                    | ✓ age         | ✓             | ✓ gpg  | ✓            | ✓               |
| Funguje bez účtu a serveru                            | ✓             | –             | ✓      | ✓            | –               |
| Sdílení v týmu                                        | –             | ✓             | ✓ git  | ✓ git        | ✓               |
| Platformy                                             | macOS         | všechny       | Unix   | všechny      | všechny         |
| Cena                                                  | zdarma        | placený       | zdarma | zdarma       | free tier       |

1Password má vlastní [hook pro Claude Code](https://github.com/1Password/agent-hooks), ale na něco jiného:
před spuštěním příkazu kontroluje, že jsou připojené soubory `.env` na místě. Umí taky upozornit,
než položka vyprší, a má SSH agenta. Doppler má MCP server a `sops rotate` mění klíč zašifrovaného
souboru, ne tajemství v něm.

tok není týmový správce tajemství a nesnaží se jím být. Je pro tokeny, klíče a hesla na vašem
vlastním počítači: pamatuje si, kde který leží, předá ho, aniž by ho ukázal, a provede vás rotací,
aniž by půlka nástrojů přestala fungovat. Může běžet vedle 1Passwordu nebo sops; čtení hodnot
z 1Passwordu je v seznamu [Plánováno](#plánováno).

<sub>Ověřeno v dokumentaci výrobců v prosinci 2026; – znamená, že jsme tam nic nenašli. Vidíte chybu?
[Založte issue](https://github.com/anarchangeldev/tokward/issues).</sub>

## Quickstart (60 seconds)

```bash
uv tool install git+https://github.com/anarchangeldev/tokward.git   # (install step)
tok setup                     # asks before each step; safe to run again
printf '%s' 'example_token_value_1234567890' | tok add svc_demo --stdin --description "Demo token"
tok run svc_demo -- sh -c 'echo "the command sees a ${#TOK_SVC_DEMO}-character token"'
tok status
```

Očekávaný výstup posledních tří příkazů:

```text
added svc_demo (bc34b2f91184)
the command sees a 30-character token
svc_demo  ok  check: -  expires: unknown
  no exposes
```

`bc34b2f91184` je **fingerprint** tokenu: prvních 12 hex znaků jeho SHA-256. Fingerprint
hesla je HMAC-SHA256 s náhodným klíčem uloženým ve vaultu (`vault/.fingerprint-key`), takže
se podle něj nedají offline zkoušet tipy. `tok` všude ukazuje fingerprinty místo hodnot.
Se skutečným tokenem spusťte `tok add NAME` bez `--stdin` a hodnotu vložte do skrytého
promptu, ať nezůstane v historii shellu.

## Install

Požadavky: macOS, [uv](https://docs.astral.sh/uv/) (instalátor ho nabídne doinstalovat přes
Homebrew), `git`, `zsh`.

**Instalační skript:**

```bash
curl -LsSf https://raw.githubusercontent.com/anarchangeldev/tokward/main/install.sh | sh
```

Skript ověří, že běžíte na macOS, chybějící `uv` doinstaluje přes Homebrew, spustí
`uv tool install` a pak `tok setup`. Argumenty předá `tok setup`, takže `sh install.sh --yes`
přijme všechny kroky setupu. `TOKWARD_SOURCE` přepíše, odkud `uv` instaluje.

**Homebrew:**

```bash
brew install anarchangeldev/tap/tokward
tok setup
```

**Přímo přes uv:**

```bash
uv tool install git+https://github.com/anarchangeldev/tokward.git
tok setup
```

Pokud po prostém `uv tool install` hlásí shell `tok: command not found`, adresář s binárkami uv
ještě není v `PATH`. Spusťte `uv tool update-shell`, nebo do `~/.zshrc` přidejte
`export PATH="$HOME/.local/bin:$PATH"` (použijte adresář, který vypíše `uv tool dir --bin`)
a otevřete nový terminál. `install.sh` v takovém případě poradí totéž.

Nebo instalátorem z klonu:

```bash
git clone https://github.com/anarchangeldev/tokward.git && cd tokward
TOKWARD_SOURCE="$PWD" sh install.sh
```

Funguje i **pipx**:

```bash
pipx install git+https://github.com/anarchangeldev/tokward.git
```

**Pro vývoj** editovatelná instalace z checkoutu:

```bash
uv tool install --editable ~/src/tokward
```

**Upgrade:**

```bash
uv tool upgrade tokward       # or: brew upgrade tokward
tok setup --check             # the Claude Code hook path can change; re-run 'tok setup' if ✗
```

Přecházíte z verze, která měla všechno v `~/.config/tokens`? Viz
[Upgrade / migrace z ~/.config/tokens](#upgrade--migrace-z-configtokens).

**Odinstalace:**

```bash
tok jobs uninstall            # remove the daily launchd job
tok status                    # note the git-helper exposes, then for each one:
tok expose remove svc_git 1   # removes its credential.* entries from ~/.gitconfig
uv tool uninstall tokward     # or: brew uninstall tokward
```

Pak z `~/.zshrc` smažte dva řádky `# tokward` a `source '…/env.zsh'` a z
`~/.claude/settings.json` hook `tok_guard.py`. Data v `TOK_HOME` (`~/.tokward`) zůstanou:
tokeny, archiv, manifest i audit log. Pokud je opravdu chcete pryč, smažte ten adresář sami.

### Upgrade / migrace z ~/.config/tokens

Starší verze měly všechno naplocho v `~/.config/tokens`. Teď je výchozí `TOK_HOME`
`~/.tokward` a dělí se na `config/`, `vault/`, `generated/` a `var/` (viz
[Token a soubor `.tkn`](#token-a-soubor-tkn)): hodnoty leží jen ve `vault/`, konfiguraci lze
verzovat a generované soubory lze zahodit.

**Automaticky se migruje jen adresář, který vytvořil tok**: ten s `tokens.toml` v kořeni.
Ručně udělaný `~/.config/tokens` (pár souborů `.tkn` a vlastní helper skript) zůstane přesně, jak je; `tok setup` vypíše „found tokens not managed by tok
in …; import them by hand“. Takové tokeny převezměte ručně přes `tok add NAME` (vložit
hodnotu) a `tok expose add`, pak na tok nasměrujte git a shell a staré soubory vyřaďte sami.

```bash
uv tool upgrade tokward
tok setup --check             # ✗ migrate while the old layout exists
tok setup                     # the first step, migrate, asks [y/N]
```

Dokud migrace neproběhne, každý příkaz kromě `tok setup` a `tok status` (jen čte) skončí
hláškou „migrate first: run 'tok setup'“, takže se do nového domova nic omylem nezapíše. Krok
`migrate` (i pro ploché rozložení ve vlastním `TOK_HOME`, které se migruje na místě):

1. Odmítne, dokud ve starém rozložení zůstává nedokončená rotace. Nejdřív ji dokončete
   příkazem `tok set NAME --resume` nebo `--abort` ve verzi, která ji začala.
2. Odmítne a nic nezkopíruje, když globální git config (včetně includů) nebo startovní soubor
   zsh (`.zshenv`, `.zprofile`, `.zshrc`, `.zlogin`) odkazuje do starého adresáře tak, že to
   tok neumí přepsat, tedy cokoli kromě tokova git helperu a řádku `source` pro `env.zsh`.
   Každé takové místo vypíše jako `soubor:řádek`.
3. Načte starý `tokens.toml` podle nových pravidel a v paměti vyrenderuje `git-hosts`
   a `env.zsh`; manifest, který tahle verze odmítne, zastaví krok dřív, než se cokoli zkopíruje.
4. Zkopíruje všechno na nové místo: `tokens.toml`, `templates/` a `plugins/` do `config/`;
   `*.tkn`, `archive/`, `staging/` a `state/backups/` do `vault/`; `state/*.json`,
   `journal/`, `audit.log` a log jobu do `var/`. Práva souborů zůstanou. Když v novém domově
   už na tom místě leží jiný soubor, odmítne, nic nezmění a vypíše oba: hodnotu v novém
   domově nechte a starý soubor odsuňte stranou.
5. Ověří každou kopii bajt po bajtu (každý `.tkn` v kořeni, v archivu i ve stagingu) a počet
   souborů v každém adresáři archivu, pak znovu vygeneruje `generated/`.
6. Přesměruje položky `credential.https://<host>.helper` na
   `~/.tokward/generated/bin/git-credential-tok` v tom globálním gitconfigu, kde leží
   (`~/.gitconfig` nebo `~/.config/git/config`), a řádek `source` v `~/.zshrc` na nový
   `env.zsh`, vždy po záloze `.bak-YYYYMMDD-HHMMSS`, a nainstalovaný denní job přeinstaluje
   s novým `TOK_HOME`.
7. Starý adresář přejmenuje na `~/.config/tokens.migrated-<UTC razítko>` s poznámkou
   `MIGRATED.txt` uvnitř. Nic se nemaže. Když je `~/.config/tokens` symlink, přejmenuje se
   jen odkaz; souhrn vypíše jeho cíl, který staré hodnoty pořád drží.

Selhání před krokem 7 nechá starý adresář na místě a git funkční; další `tok setup` pokračuje
(`--check` ukazuje `✗ migrate`, dokud není hotovo). Dokud migrace čeká, `tok setup` navíc
přeskočí kroky, které by psaly do nového domova nebo na něj ukazovaly (`home`, `adopt`,
`shell`, `jobs`, `claude`). Vyřazený adresář pořád obsahuje hodnoty tokenů: smažte ho sami,
až všechno funguje. **Ověření:** `tok setup --check` a `tok status`.

## Setup

`tok setup` je průvodce, který můžete spustit kolikrát chcete. Každý krok nejdřív zjistí, jestli
už je hotový (`✓`), a ptá se jen na zbytek. Kroky v pořadí:

- **migrate** — přesune data starší verze z `~/.config/tokens` do nového rozložení a nasměruje
  na ně git a zsh; viz [Upgrade / migrace](#upgrade--migrace-z-configtokens). Ptá se `[y/N]`.
- **home** — vytvoří `TOK_HOME` (`~/.tokward`, práva `0700`) s `config/`, `vault/`,
  `generated/` a `var/`. Ptá se `[Y/n]`.
- **adopt** — zaregistruje `.tkn` soubory, které už v `TOK_HOME` leží, ale nejsou v manifestu,
  pod jejich vlastními jmény (`tok add NAME --adopt` udělá totéž pro jeden soubor). Ptá se
  `[Y/n]`.
- **vault** — zapne šifrování: vytvoří klíč vaultu (privátní půlka v Keychainu, veřejná
  `vault/.recipient`), v terminálu nastaví obnovu (heslo, které si zvolíš, nebo jednou
  ukázaný klíč, který si uložíš), pak zašifruje všechny uložené hodnoty (`tok vault sync`) a znovu vygeneruje mapu
  git helperu a `env.zsh`. `--check` selže, dokud klíč v Keychainu chybí nebo nějaký soubor
  není ve svém úložišti, a připomíná nepotvrzený recovery klíč. Ptá se `[Y/n]`.
- **shell** — vygeneruje `env.zsh` a připíše `source '~/.tokward/generated/env.zsh'` do
  `~/.zshrc`. Ptá se `[y/N]`: `~/.zshrc` je váš soubor, proto je výchozí odpověď ne.
- **completion** — zapíše `generated/completion.zsh` a připíše jeho řádek `source` do
  `~/.zshrc`, pro doplňování na Tab (viz níže). Ptá se `[y/N]`.
- **ssh** — jen když máte expose `ssh-config`: vloží jeden řádek `Include "<path>"` na
  `generated/ssh_config` před první řádek `Host` nebo `Match` v `~/.ssh/config` (úplně nahoru,
  když žádný není), po záloze; chybějící soubor (`0600`) a `~/.ssh` (`0700`) vytvoří a varuje,
  když by vyhrál váš vlastní blok `Host` pro stejný host. Ptá se `[y/N]`.
- **jobs** — nainstaluje denní launchd job (`tok jobs install`). Ptá se `[Y/n]`.
- **claude** — přidá guard hook do `~/.claude/settings.json`. Ptá se `[y/N]`.
- **status** — vypíše `tok status`. Nikdy se neptá.

Než `tok setup` změní `~/.zshrc`, `~/.ssh/config`, `~/.claude/settings.json` nebo (při
migraci) globální gitconfig, zkopíruje soubor do `<file>.bak-YYYYMMDD-HHMMSS`. Existující zálohu nikdy nepřepíše.
Mimo `tok setup` do prvních tří souborů `tok` nikdy nepíše; `tok integrations claude`
a `tok expose add … env-file` jen vypíšou, co přidat.

Volby:

- **`--check`** — vypíše `✓`/`✗` pro každý krok a nic nemění; exit 1, když nějaký krok chybí.
- **`--dry-run`** — ukáže, co by každý chybějící krok udělal, nic nemění.
- **`--yes`** / **`-y`** — odpoví ano na všechny otázky, včetně všech pěti `[y/N]`.
- **`--only STEP,...`** / **`--skip STEP,...`** — omezí běh jen na některé kroky
  (`migrate, home, adopt, vault, shell, completion, ssh, jobs, claude, status`).

Bez terminálu (ve skriptu nebo pod agentem) se `tok setup` na nic neptá, přeskočí každý krok,
který potřebuje odpověď, a poradí spustit `tok setup --yes`.

```bash
tok setup --check
tok setup --only shell,claude
tok setup --skip claude --yes
```

```text
$ tok setup --check
✓ migrate     Move tok data to the new layout
✓ home        Prepare the tok home directory
✓ adopt       Register existing .tkn files
✗ shell       Load env.zsh in your zsh shell: generate ~/.tokward/generated/env.zsh; append source '~/.tokward/generated/env.zsh' to ~/.zshrc (backup first)
✗ completion  Tab completion in your zsh shell: write ~/.tokward/generated/completion.zsh; append source '~/.tokward/generated/completion.zsh' to ~/.zshrc (backup first)
✓ ssh         Include tok's ssh config in ~/.ssh/config
✓ jobs        Install the daily check job
✗ claude      Add the Claude Code guard hook: add the tok guard hook to ~/.claude/settings.json (backup first)
run 'tok setup' to fix what is missing
```

(Skutečný výstup vypisuje absolutní cesty; v celém README jsou zkrácené na `~`.)

`TOK_HOME` přesune celý datový adresář. Testy a pokusy navíc používají `TOK_ZSHRC`,
`TOK_SSH_CONFIG`, `TOK_CLAUDE_SETTINGS`, `TOK_LAUNCHAGENTS_DIR`, `GIT_CONFIG_GLOBAL`
a `TOK_NO_LAUNCHCTL=1`, takže se nikdy nedotknou vašich skutečných souborů.

### Doplňování na Tab

`tok setup --only completion` zapíše `generated/completion.zsh` a načte ho z `~/.zshrc`.
Pak Tab doplňuje, u každé položky s krátkým popisem:

- příkazy a podpříkazy (`tok ⇥`, `tok expose ⇥`) a všechny volby (`tok set NAME --⇥`);
- názvy tokenů všude, kde se token zadává, u `tok run` i `NAME=VAR`; za `tok run … --` se
  doplňuje samotný příkaz jako obvykle;
- expose pluginy (vestavěné i vaše) a jejich argumenty `KEY=` pro `tok expose add`;
- pole pro `tok edit` (`expires=`, `retired=true|false`, `meta.KEY=`), verze pro
  `tok restore`, čísla exposes pro `tok expose remove` a `confirm`, hesla `tok explain`,
  příkazy pro `tok help`.

S [fzf-tab](https://github.com/Aloxaf/fzf-tab) ukáže náhled zvýrazněné položky: metadata
tokenu (nikdy hodnotu), heslo z explain nebo plugin. Doplňování čte jen manifest, stav
a popisy pluginů. `tok completion zsh` vypíše skript. Potřebuje `compinit` ze zsh; terminály
s vlastním doplňováním (Warp) ho nepoužívají.

## Concepts

Všechno z této části je zabudované i v `tok`: `tok explain` ukáže přehled a seznam témat,
`tok explain rotation` jedno téma, `tok explain token.expires` jedno pole manifestu,
`tok explain expose.template` jeden plugin. `tok explain --list` vypíše všechny názvy
(texty jsou anglicky).

### Token a soubor `.tkn`

Token má jméno (`[a-z0-9_-]+`) a jednu aktivní hodnotu v `TOK_HOME/vault/<name>.tkn`: jeden
řádek, bez koncového `\n`, práva `0600`. Jméno tokenu je jméno souboru. Program, který neumí nic
chytřejšího, prostě ten soubor přečte.

```text
~/.tokward/                        # TOK_HOME, mode 700
├── config/                        # what you write: no values, safe to read and version
│   ├── tokens.toml                # manifest: tokens and their exposes
│   ├── settings.toml              # global settings (optional)
│   ├── templates/                 # sources for template exposes
│   └── plugins/<type>/<name>      # your own plugins, preferred over built-in ones
├── vault/                         # the ONLY place that holds values, mode 700
│   ├── <name>.tkn                 # active value, mode 600
│   ├── archive/<name>/<ts>_<reason>.tkn   # every previous and rejected value (kept until tok delete --force / tok purge)
│   ├── staging/                   # the candidate value during a rotation
│   ├── backups/                   # copies of foreign files before tok wrote them
│   ├── trash/<name>-<ts>/         # deleted tokens (tok delete, resurrect, purge)
│   └── .fingerprint-key           # keys password fingerprints, mode 600, never printed
├── generated/                     # tok rewrites these at any time; no values
│   ├── env.zsh                    # sourced by your zsh
│   ├── git-hosts                  # map host -> username -> .tkn path
│   └── bin/git-credential-tok     # the git helper, plain POSIX sh
└── var/                           # tok's own bookkeeping; no values
    ├── state/<name>.json          # what tok found out (JSON)
    ├── journal/                   # the log of a rotation in progress
    ├── audit.log                  # JSONL with a hash chain
    └── jobs.log, jobs.lock        # the daily job's log and lock
```

Hodnoty drží jen `vault/`. `config/` může jít do vlastního git repozitáře a `generated/` lze
smazat: `tok expose apply` a `tok setup` ho zapíšou znovu.

Každý zápis hodnoty je atomický: dočasný soubor ve stejném adresáři, `fsync`, `rename`.

### Druhy: token, password, ssh-key

Každá položka má `kind`, pevný od přidání (`tok add NAME --kind KIND`; `tok edit` ho nemění).
Druh určuje, jak smí hodnota vypadat a jak se zobrazuje:

- **`token`** (výchozí) — jeden řádek, okolní bílé znaky se ořežou; zobrazen maskovaně.
- **`password`** — jeden řádek přesně tak, jak byl zadán, zahodí se jen jedno koncové
  zalomení řádku; prázdné heslo nebo jen bílé znaky se odmítnou. Vždy se zobrazí jako
  `****`, délka je skrytá; jeho fingerprint je s klíčem (viz výše).
- **`ssh-key`** — privátní klíč, víc řádků, uložený s právě jedním koncovým novým řádkem
  a ověřený přes `ssh-keygen`; klíče chráněné passphrase jsou přijaty. Zobrazí se typ klíče
  a otisk SHA256, nikdy klíč.

Hodnota přijde ze skrytého promptu, `--stdin`, `--from-clipboard` nebo `--from-file PATH`
(`add`, `set`, `rotate`; zdroje se vylučují). `--from-file` bere běžný soubor nejvýš 1 MiB.
Klíč nejde napsat do promptu: použijte `--from-file`, `--stdin` nebo schránku. `tok`
zdrojový soubor nikdy nemaže. `tok get` a `tok emit` u `ssh-key` odmítnou jakýkoli
`--format` kromě `raw`. Zkopírování klíče z vaultu (`tok copy` nebo jakýkoli expose kromě
`ssh-config` a `file-ref`, jejichž konzument čte `.tkn` sám) funguje, ale varuje, a
`tok status` to poznamená.

### Manifest

`tokens.toml` popisuje každý token: popis, poskytovatele, jak ho ověřit, jak ho rotovat, kdy
vyprší a kde je napojený. `tok add` a `tok expose add` ho upravují za vás; můžete ho upravovat
i ručně. `tok` zachová vaše komentáře i pořadí klíčů. Neplatný manifest skončí chybou s číslem
řádku; žádný záznam nikdy tiše nezahodí. Viz [Manifest reference](#manifest-reference) a
[`docs/examples/tokens.toml`](docs/examples/tokens.toml).

### Archiv: nic se nemaže, dokud nesmažete token

Každá hodnota, která přestane být aktivní, jde do `vault/archive/<name>/<ts>_<reason>.tkn`.
`<ts>` je UTC `YYYYMMDDTHHMMSSZ` (při kolizi s `-1`, `-2`) a část před `_` je ID verze. Důvody:

- **`replaced`** — hodnota byla aktivní a nahradil ji `set` nebo `rotate`.
- **`restored-from`** — hodnota byla aktivní a nahradil ji `tok restore`.
- **`rejected`** — kandidát, který se nikdy neaktivoval: neprošel check, nebo byla rotace
  přerušena či vrácena. Zůstane i špatně vložená hodnota.

`tok history NAME` vypíše verze; `tok restore NAME VERSION` jednu vrátí. Archivované
hodnoty tok maže jen spolu s jejich tokenem: `tok delete NAME` přesune archiv do koše,
`tok delete NAME --force` a `tok purge` ho smažou natrvalo.

### Expose: kde se token používá

**Expose** je jedno místo, které token používá. Podle toho, kde leží hodnota, jsou tři druhy:

| druh  | hodnota leží       | po rotaci               | pluginy                                                        |
|-------|--------------------|-------------------------|----------------------------------------------------------------|
| živý  | jen v `<name>.tkn` | nic: čte se při použití | git-helper, env-file, file-ref, run-ref, ssh-config, web-login |
| kopie | i v cizím souboru  | `tok` ji přepíše        | template                                                       |
| ruční | mimo dosah `tok`   | checklist, pak confirm  | manual-note                                                    |

Každý expose hlásí jeden stav:

- **`ok`** — místo je aktuální.
- **`stale`** — leží v něm jiná (starší) verze.
- **`drift`** — někdo soubor změnil mimo `tok`.
- **`missing`** — soubor nebo zdrojová šablona neexistuje.
- **`unknown`** — ruční místo nepotvrzené pro aktivní verzi, nebo expose, jehož stav nešlo
  zjistit.

Vestavěné expose pluginy:

- **`git-helper`** (živý) — argumenty `host`, `username`. Zapíše řádek do `git-hosts` a nasměruje
  `~/.gitconfig` na `generated/bin/git-credential-tok`. Helper je čistý `sh`: funguje, i když
  je Python nebo `tok` rozbitý.
- **`env-file`** (živý při startu shellu) — argument `var`. Přidá do `env.zsh`
  `export VAR="$(cat '<path>.tkn')"`. Soubor obsahuje cesty, nikdy hodnoty. Rezervovaná jména
  (`PATH`, `HOME`, `TOK_*`, agentní značky a podobně) odmítne.
- **`file-ref`** (živý) — argumenty `path`, `note`. Eviduje skript nebo program, který čte
  `.tkn` soubor sám. Nic se nezapisuje; status ověří, že `path` existuje a zmiňuje token.
- **`run-ref`** (živý) — argumenty `path`, `pattern`, `note`. Eviduje soubor, který si token
  bere od toku (`tok run`, `tok get` nebo `tok emit`). Nic se nezapisuje a token zůstane zašifrovaný; status ověří, že `path`
  pořád obsahuje `pattern`, nebo bez něj jmenuje token jako celé slovo.
- **`ssh-config`** (živý) — argumenty `host` (povinný; víc hostů jako seznam oddělený mezerami),
  `user`. Pro položky `ssh-key`: zapíše `Host` / `IdentityFile "<vault path>"` /
  `IdentitiesOnly yes` / `User` do `generated/ssh_config`, takže ssh čte klíč přímo z vaultu.
  Nikdy se nedotkne `~/.ssh`; když chybí řádek `Include`, vypíše ho (`tok setup --only ssh`
  ho přidá).
- **`template`** (kopie) — argumenty `source` (soubor v `TOK_HOME/config/templates/` s placeholderem
  `{{ token }}`) a `target`. Vyrenderuje hodnotu do `target`. Před každým zápisem zkopíruje cíl
  do `vault/backups/<name>/`, pak zapíše atomicky a zachová práva cíle. Symlinky se následují:
  zapíše se soubor, na který odkaz ukazuje, a odkaz zůstane.
- **`web-login`** (živý) — argumenty `url` (povinný), `username`, `user_field`,
  `password_field`, `submit`. Přihlašovací stránka, na kterou se agent přihlásí přes
  `tok login`; `url` je vzor `schéma://host[:port][/cesta]`, kde `*` je jeden celý label hostu
  (ne v posledních dvou). Jeden token jich může mít víc. Viz [Agenti](#agenti).
- **`manual-note`** (ruční) — argument `where`. Místo, kam `tok` nedosáhne, třeba dialog
  nastavení v GUI. Rotace ho přepne na `unknown`; `tok expose confirm` zaznamená, že jste ho
  aktualizovali.

### Check: exit 0, 1 nebo 2

**Check** plugin se poskytovatele zeptá, jestli token funguje. Na exit kódu záleží:

| exit | výsledek     | význam                                   | denní job hlásí         |
|------|--------------|------------------------------------------|-------------------------|
| 0    | valid        | poskytovatel token přijal                | nic                     |
| 1    | invalid      | poskytovatel ho jednoznačně odmítl       | hned                    |
| 2    | unverifiable | bez odpovědi: síť, VPN, DNS, konfigurace | po 3 kalendářních dnech |

1 a 2 se liší záměrně: spadlá VPN nesmí nikdy vypadat jako vypršený token. `tok check` spustí
všechny nakonfigurované checky a výsledky sloučí: exit 0, když jsou všechny platné, 1, když je
některý neplatný, jinak 2, když některý nelze ověřit. Vestavěné checky:

- **`http-status`** — argumenty `url`, `method` (`GET`), `header` (`Authorization: Bearer
  {token}`), `ok_status` (`200`), `invalid_status` (`401,403`). Nikdy nenásleduje přesměrování,
  takže hlavička s tokenem neuteče na jiný host.
- **`git-ls-remote`** — argument `url`. Spustí `git ls-remote --heads` s tokenem jako HTTPS
  heslem, izolovaně od vaší git konfigurace. Použijte privátní repozitář: veřejný přijme
  jakýkoli token.

Check může vrátit i datum vypršení (`"expires"`); jinak `tok` použije `expires` z manifestu.

### Rotace jako transakce

`tok set` (novou hodnotu zadáte vy), `tok rotate` (nakonfigurovaný rotate plugin) i
`tok restore` (verze z archivu) běží stejnou transakcí:

1. **Zámek** na token. Druhá rotace téhož tokenu hned skončí chybou, nečeká.
2. **Deník**: `var/journal/<name>.json` zaznamenává každý krok (jen jména a fingerprinty).
3. **Předletová kontrola kopií, ještě před dotazem na novou hodnotu.** Kopie v `drift` nebo
   `missing`, nebo expose, jehož plugin neumí popsat svůj druh (`unknown`), rotaci zastaví.
   `--force` to přebije (záloha se udělá i tak). Protože kontrola běží první, nikdy nezrušíte
   token u poskytovatele, abyste pak zjistili, že rotace nemůže pokračovat.
4. **Kandidát**: nová hodnota jde rovnou do `vault/staging/<name>.tkn`.
5. **Ověření** kandidáta checkem. S `revokes_old = false` (u `set` a `restore` vždy) je check
   brána: neplatný kandidát se archivuje jako `rejected` a nic se nezmění; když ho nelze ověřit
   (exit 2), `tok` se zeptá a `--yes` tu znamená „ne“; bez checku `tok` chce potvrzení (`--yes`
   = pokračovat s varováním). S `revokes_old = true` je starý token už mrtvý, takže `tok`
   kandidáta aktivuje tak jako tak a jen varuje, když ho check nepotvrdil (nebo když check
   chybí).
6. **Aktivace**: stará hodnota jde do archivu (`replaced`), kandidát se stane `<name>.tkn`.
7. **Kopie**: každý `template` expose se přepíše. Když zápis selže, viz `revokes_old` níže.
8. **Checklist**: ruční místa k aktualizaci a připomínka, že už běžící programy mají v
   prostředí starou hodnotu.
9. **Uzavření**: smazat deník, uvolnit zámek, zapsat audit.

`--dry-run` vypíše kroky a nic nezmění.

**`revokes_old`** říká, jestli získání nového tokenu u poskytovatele zruší ten starý. Rozhoduje
o tom, co udělá selhaný zápis kopie:

- **`revokes_old = false`** — rollback: stará hodnota je znovu aktivní, do už zapsaných kopií se
  znovu aplikuje stará hodnota a kandidát se archivuje jako `rejected`. Skončíte přesně tam,
  kde jste začali.
- **`revokes_old = true`** — dokončit za každou cenu: stará hodnota už nefunguje, takže `tok`
  zápis třikrát zopakuje a pak skončí hlasitým seznamem toho, co zbývá. Deník zůstane otevřený
  a `tok status` i `tok list` ho ukazují, dokud nespustíte `--resume`.

`tok set` a `tok restore` se vždy chovají jako `revokes_old = false` (vložení hodnoty
u poskytovatele nic neruší), takže jejich check je vždy brána. Výchozí `revokes_old` rotate
pluginu je `true`. Vestavěný plugin `manual` deklaruje `false` a manifest ho může přebít.

**Přerušené rotace.** Když `tok` uprostřed spadne (pád, Ctrl-C, výpadek proudu), každý příkaz na
to upozorní a nová rotace téhož tokenu se odmítne, dokud se nerozhodnete:

- **`tok set NAME --resume`** — pokračovat od posledního zaznamenaného kroku.
- **`tok set NAME --abort`** — vrátit ji: předchozí hodnota je znovu aktivní, kandidát jde do
  archivu jako `rejected`. Odmítne se, když poskytovatel starý token už zrušil.

`tok set NAME --resume` i `tok set NAME --abort` fungují pro jakoukoli rozběhnutou rotaci, ať
ji spustil `set`, `rotate` nebo `restore`. Deník si pamatuje
`--force`, `--yes` a `--expires` původního běhu, takže `--resume` i `--abort` se chovají
stejně. Žádná hodnota se nikdy neztratí: v každém okamžiku je ve `vault/<name>.tkn`, ve
`vault/staging/` nebo v archivu.

**Vypršení po rotaci.** Nový token má nové datum vypršení. Předejte `--expires YYYY-MM-DD`;
v terminálu se `tok` zeptá. Bez terminálu se staré datum z manifestu odstraní a `tok` varuje
„expiry unknown“. Nové datum pak nastavíte
přes `tok edit NAME expires=YYYY-MM-DD` (další `tok set` by spustil novou rotaci).

### Audit

`audit.log` je JSON Lines, jeden záznam na akci: `ts`, `actor`, `action`, `token`,
`fingerprint`, `result`, `details`, `prev`, `hash`. Každý `hash` je SHA-256 kanonického JSON
záznamu a `prev` je hash záznamu před ním, takže záznamy tvoří řetěz. `tok audit verify`
řetěz přepočítá a ohlásí první porušený záznam; `tok status` varuje, dokud poslední ověření
selhalo. Záznamy nikdy neobsahují hodnotu: `tok run` loguje jen jméno příkazu, bez argumentů.
Záznamy drží jméno, které token měl v tu chvíli: po `tok rename OLD NEW` ukáže starší
záznamy `tok audit OLD`.

Řetěz tichou úpravu **odhalí**; nezabrání jí.

### Agenti

AI agent se shellem běží pod vámi, takže přečte všechno, co vy. `tok` dělá bezpečnou cestu tou
nejsnazší:

- **`tok run NAME -- cmd`** dá token do prostředí jednoho procesu. Když výstup není terminál
  (shell agenta nikdy není), každý výskyt hodnoty ve výstupu se nahradí `***` (`[run] mask`
  v `settings.toml` to umí zapnout vždy, nebo nikdy). `tok run` je na jednorázové příkazy
  a plánované úlohy; dlouho běžící aplikace volá `tok get` sama (`tok explain apps`).
- **`env.zsh` v agentní session nic neexportuje.** Když je nastavená značka (výchozí
  `CLAUDECODE`; viz `[agents]` v `settings.toml`), nastaví `TOK_ACTOR=claude` a skončí před
  prvním exportem, takže `echo $SVC_TOKEN` nevypíše nic.
- **Claude Code hook** zakáže čtení `TOK_HOME` souborovými nástroji i příkazy shellu a zakáže
  `tok get`, `tok emit` a `tok copy`, a také `tok delete`, `tok purge` a `tok resurrect`
  (mazání a obnova tokenů je vaše rozhodnutí; agent vám dá přesný příkaz). Tyto tři příkazy
  odmítne i sám tok, bez možnosti obejití, když je nastavená proměnná z `agents.env_markers`,
  takže `bash -c "…"` ani jiné cesty kolem hooku nepomůžou.
- **`tok login`** přihlásí agenta na web v Chromu, aniž by agent heslo viděl: stránka ho
  dostane od jednorázové lokální služby vázané na origin té stránky. Kam se agent smí
  přihlásit, rozhodujete vy: v agentní session tok odmítne přidat nebo odebrat expose
  `web-login` a změnit `meta.username` tokenu, který ho má.
- **Zašifrovaný token zůstane zašifrovaný.** V agentní session tok odmítne přidat
  zašifrovanému tokenu expose `file-ref` nebo `ssh-config` a `tok edit NAME storage=plain`:
  zpřístupnit hodnotu na disku je vaše rozhodnutí.
- **Audit** zaznamenává `actor`, takže uvidíte, co agent dělal.

## Recipes

Každý recept uvádí cíl, příkazy, ukázku výstupu a jak výsledek ověřit. Používají jména tokenů
`svc_git`, `svc_api` a `svc_demo` a hosty pod `example.test`.

### Git přes HTTPS s tokenem (`git-helper`)

**Cíl:** `git pull`/`push` na `https://git.example.test/...` používá token a žádný token není
v remote URL ani v `~/.gitconfig`.

```bash
tok add svc_git --description "Git hosting token" --expires 2027-05-01
tok expose add svc_git git-helper host=git.example.test username=x-token-auth
```

```text
added expose 1 to svc_git: git-helper:e55bd9e4ff32
  [1] ✓ git-helper   ok       git helper set for git.example.test
```

Co se změnilo v `~/.gitconfig`. Prázdný `helper` vynuluje systémové helpery (`osxkeychain` by
odpověděl zastaralým heslem); hodnota je shell-quoted, takže fungují i cesty s mezerami:

```text
[credential "https://git.example.test"]
	helper =
	helper = !'/Users/you/.tokward/generated/bin/git-credential-tok'
	username = x-token-auth
```

Použijte uživatelské jméno, které váš host pro přihlášení tokenem očekává. **Ověření:**

```bash
printf 'protocol=https\nhost=git.example.test\n\n' | git credential fill | grep -c '^password='
git ls-remote https://git.example.test/team/app.git >/dev/null && echo ok
```

Pokud remote URL pořád obsahují starý token (`https://user:TOKEN@host/...`), nastavte je znovu:
`git remote set-url origin https://git.example.test/team/app.git`. Pro denní kontrolu přidejte
k tokenu v `tokens.toml`
`check = { plugin = "git-ls-remote", url = "https://git.example.test/team/app.git" }`.

### Proměnná v shellu (`env-file`)

**Cíl:** nové terminály mají nastavenou `SVC_API_TOKEN`; token zůstává v jednom souboru.

```bash
tok expose add svc_api env-file var=SVC_API_TOKEN
```

```text
added expose 1 to svc_api: env-file:4e485fdb08f5
  [1] ✓ env-file     ok       SVC_API_TOKEN exported by env.zsh
```

Vygenerovaný `~/.tokward/generated/env.zsh` (žádné hodnoty):

```text
# Generated by tok. Contains no token values. Do not edit.
if [ -n "${CLAUDECODE:-}" ]; then export TOK_ACTOR='claude'; return 0 2>/dev/null || exit 0; fi
export SVC_API_TOKEN="$(cat '/Users/you/.tokward/vault/svc_api.tkn' 2>/dev/null)"
```

Pokud `tok setup` řádek `source` do `~/.zshrc` nepřidal, `tok` vypíše, co přidat. **Ověření**
v **novém** terminálu (vypíše délku, ne hodnotu):

```bash
zsh -ic 'echo ${#SVC_API_TOKEN}'
```

Starý řádek `export SVC_API_TOKEN=...` s hodnotou z `~/.zshrc` odstraňte. Programy spuštěné dřív
(IDE, GUI aplikace) mají staré prostředí, dokud je nerestartujete.

### Maven `settings.xml` přes `${env.X}`

**Cíl:** Maven se autentizuje k repozitáři artefaktů bez tokenu v `settings.xml`.

Maven čte proměnné prostředí sám, takže stačí `env-file` expose a jeden řádek
v `~/.m2/settings.xml`:

```bash
tok add svc_maven --description "Artifact repository token"
tok expose add svc_maven env-file var=SVC_MAVEN_TOKEN
```

```xml
<server>
  <id>example-releases</id>
  <username>ci-user</username>
  <password>${env.SVC_MAVEN_TOKEN}</password>
</server>
```

**Ověření** v novém terminálu: `zsh -ic 'echo ${#SVC_MAVEN_TOKEN}'` vypíše nenulovou délku
a `mvn -q dependency:resolve` projde. Rotace nic dalšího nepotřebuje: další shell si přečte
novou hodnotu.

### Konfigurační soubor, který neumí proměnné prostředí (`template`)

**Cíl:** nástroj, který čte jen `~/.config/example-app/config.ini`, tam token dostane a soubor
se při každé rotaci přepíše.

Šablona je **celý** cílový soubor. Zkopírujte současný soubor do `~/.tokward/config/templates/`
a token v něm nahraďte `{{ token }}`:

```bash
cat > ~/.tokward/config/templates/app-config.ini <<'EOF'
[auth]
user = me
token = {{ token }}
EOF
tok expose add svc_api template source=app-config.ini target=~/.config/example-app/config.ini
```

```text
added expose 2 to svc_api: template:3e323143f810
  [2] ✓ template     ok       wrote ~/.config/example-app/config.ini (backup: ~/.tokward/vault/backups/svc_api/20261102T181026Z_f47a147495f52bce_config.ini)
```

`tok expose add` cíl zapíše hned; předchozí soubor jde do `vault/backups/` a výstup vypíše jeho
cestu. Pokud cíl už obsahuje přesně vyrenderovaný obsah, nic se nezapisuje (`already up to date`).

**Ověření:** `tok status svc_api` ukáže `✓ template ok … up to date`. Když cíl upravíte ručně,
přepne se na `drift` a `tok expose apply` i příští rotace se zastaví, dokud ho znovu neaplikujete
s `--force`. Expose přidaný ruční úpravou `tokens.toml` se neaplikuje, dokud nespustíte
`tok expose apply`; pokud jeho cíl už existuje, `tok` do něj nikdy nezapsal, takže první
`apply` nebo rotace přes něj potřebuje `--force`. Každý zápis zanechá zálohu
ve `vault/backups/` a tyto zálohy obsahují staré hodnoty tokenu
(viz [Security model](#security-model)).

### Skript, který čte soubor `.tkn` (`file-ref`)

**Cíl:** skript, který čte soubor s tokenem přímo, se objeví v mapě napojení, takže o něm víte,
až budete token přejmenovávat nebo rušit.

```sh
#!/bin/sh
# ~/bin/nightly-report.sh
curl -sS -H @- https://api.example.test/v1/report <<EOF
Authorization: Bearer $(cat ~/.tokward/vault/svc_api.tkn)
EOF
```

```bash
tok expose add svc_api file-ref path=~/bin/nightly-report.sh note="nightly report"
```

```text
added expose 3 to svc_api: file-ref:c8b01e3fd744
  [3] ✓ file-ref     ok       ~/bin/nightly-report.sh (nightly report)
```

**Ověření:** `tok status svc_api`. Expose se přepne na `missing`, když skript zmizí nebo token
přestane zmiňovat.

### Skript, který používá token přes `tok run` (`run-ref`)

**Cíl:** i skript, který dostává hodnotu od `tok run`, se objeví v mapě napojení, a token
přitom zůstane zašifrovaný. `path` ukazuje na soubor, který token jmenuje; `pattern` je
nejkratší kus, který použití dokládá (bez něj tok hledá jméno tokenu jako celé slovo).

```bash
tok expose add svc_api run-ref path=~/bin/api.sh pattern='svc_api=API_TOKEN' note="api helper"
```

**Ověření:** `tok status svc_api`. Expose se přepne na `missing`, když soubor zmizí nebo
přestane vzor obsahovat; přejmenování i smazání vám řeknou, co upravit.

### SSH klíče (`ssh-config`)

**Cíl:** ssh a git přes SSH používají klíč, který leží ve vaultu; v `~/.ssh` po něm nezůstane
žádná kopie.

```bash
tok add github_key --kind ssh-key --from-file ~/.ssh/id_ed25519 --description "GitHub key"
tok expose add github_key ssh-config host=github.com user=git
tok setup --only ssh
ssh -T git@github.com
```

Expose zapíše `generated/ssh_config` (`Host github.com`, `IdentityFile` na soubor ve vaultu,
`IdentitiesOnly yes`, `User git`); `tok setup --only ssh` jednou přidá řádek `Include` do
`~/.ssh/config`, po záloze. Bez `host=` se `tok` v terminálu zeptá.

**Ověření:** `ssh -T git@github.com` vás pozdraví jménem. Teprve potom původní
`~/.ssh/id_ed25519` smažte sami: `tok` zdrojový soubor nikdy nemaže. Když má váš
`~/.ssh/config` vlastní blok `Host` pro stejný host, ssh vezme první shodu; `tok setup` varuje.

### MCP server v Claude Code (`headersHelper` + `tok emit`)

HTTP MCP server často chce token v hlavičce. Místo zápisu hlavičky do `~/.claude.json` (kde
by po rotaci zůstala stará) nechte Claude Code, ať si ji od toku řekne při každém připojení:

```json
"ci": {
  "type": "http",
  "url": "https://ci.example.test/mcp-server/mcp",
  "headersHelper": "tok emit svc_api --format basic --username bot --header Authorization"
}
```

`tok emit` je `tok get` pod jménem, které říká, k čemu slouží; vypíše
`{"Authorization": "Basic …"}`. Aplikace spuštěná z Docku nemusí mít `~/.local/bin`
v `PATH`; pak napište celou cestu (vypíše ji `command -v tok`). Zaznamenejte místo, ať
o něm `tok status` i rotace vědí (`run-ref` nechá token zašifrovaný):

```bash
tok expose add svc_api run-ref path=~/.claude.json "note=headersHelper of the ci MCP server"
```

Stejně to funguje pro každý program, který si přihlašovací údaje bere spuštěním příkazu.
Formáty: `tok explain formats`.

### Místo v GUI (`manual-note` + `confirm`)

**Cíl:** pamatovat si dialog v IDE, kam se token vkládá, a po každé rotaci dostat připomínku.

```bash
tok expose add svc_git manual-note where="IDE > Settings > Version Control > git.example.test"
tok expose confirm svc_git      # after you have pasted the current value there
```

```text
  [2] ? manual-note  unknown  IDE > Settings > Version Control > git.example.test: not confirmed for this version
  [2] ✓ manual-note  ok       IDE > Settings > Version Control > git.example.test: confirmed
```

**Ověření:** `tok status` vypíše každé nepotvrzené místo pod „what to do“. `tok expose confirm
NAME N` potvrdí jen expose číslo `N`.

### Rotace krok za krokem

**Cíl:** vyměnit vypršující token, aniž by se cokoli rozbilo. Token má check, ruční rotate
plugin a expose git-helper, env-file, template, file-ref a manual-note:

```toml
[tokens.svc_demo]
check  = { plugin = "http-status", url = "https://api.example.test/v1/me" }
rotate = { plugin = "manual", revokes_old = false, hint = "https://example.test/settings/tokens" }
```

1. Podívejte se, co se stane:

```bash
tok rotate svc_demo --dry-run
```

```text
dry run: rotate svc_demo would
  - check copies for drift
  - verify the candidate with check 'http-status'
  - archive the current value as 'replaced' and activate the candidate
  - apply the new value to template:3e323143f810
  - confirm manual places: IDE > Settings > Version Control > git.example.test
copy template:3e323143f810: would apply (status: ok)
update by hand: IDE > Settings > Version Control > git.example.test
restart programs that read the token from the environment
warning: dry run: nothing was changed
```

2. Rotujte. `tok` nejdřív zkontroluje kopie, ukáže nápovědu (hint) a pak se zeptá na novou
   hodnotu ve skrytém promptu (nebo použijte `--from-clipboard`):

```bash
tok rotate svc_demo --expires 2027-11-01
```

   Pokud někdo upravil cíl šablony, rotace se zastaví dřív, než se na cokoli zeptá:

```text
error: copies need attention before rotating (use --force to overwrite): template:3e323143f810: drift (~/.config/example-app/config.ini was changed outside tok)
```

   Pokud je nová hodnota špatná, check ji odmítne a nic se nezmění:

```text
error: the check rejected the new value; it was archived as 'rejected': HTTP 401
```

   Úspěšný běh i s checklistem:

```text
Create the new token by hand: https://example.test/settings/tokens
rotated svc_demo (bc34b2f91184 -> c08a300138f7)
check: ok (HTTP 200)
copy template:3e323143f810: ok
update by hand: IDE > Settings > Version Control > git.example.test
restart programs that read the token from the environment
```

3. Projděte checklist, pak potvrďte a ověřte:

```bash
tok expose confirm svc_demo
tok status svc_demo
```

**Pokud byla přerušena**, každý příkaz ukáže cestu ven:

```text
warning: unfinished rotation of svc_demo; run 'tok set svc_demo --resume' or '--abort'
svc_demo  rotation pending  check: ?  expires: 2027-05-01 (180d)
  rotation pending: step activated (set)
  [3] ✗ template     stale    ~/.config/example-app/config.ini holds another version
  [5] ? manual-note  unknown  IDE > Settings > Version Control > git.example.test: not confirmed for this version
what to do: tok set svc_demo --resume (or --abort)
            tok expose apply svc_demo
            tok expose confirm svc_demo 5
```

```bash
tok set svc_demo --resume     # finish it
tok set svc_demo --abort      # or undo it
```

### Obnova staré verze (`history` + `restore`)

**Cíl:** po rotaci výše (`bc34b2f91184 -> c08a300138f7`) se nový token ukázal jako ten špatný;
vrátit předchozí hodnotu.

```bash
tok history svc_demo
tok restore svc_demo --expires 2027-05-01
```

```text
TS                    REASON    FINGERPRINT   CHECK
2026-11-02T18:10:28Z  active    c08a300138f7  ?
2026-11-02T18:10:28Z  replaced  bc34b2f91184  -
2026-11-02T18:10:27Z  rejected  1cf5d02e476d  -

restored svc_demo (c08a300138f7 -> bc34b2f91184)
check: ok (HTTP 200)
copy template:3e323143f810: ok
update by hand: IDE > Settings > Version Control > git.example.test
restart programs that read the token from the environment
```

Bez `VERSION` vezme `tok` nejnovější verzi `replaced`, tady `bc34b2f91184`. Jinou vyberete
podle ID z archivu (`20261102T181028Z`) nebo prefixu fingerprintu (6+ hex znaků), např.
`tok restore svc_demo bc34b2`. Restore je plnohodnotná rotace: kandidát se ověří a všechny
kopie se přepíšou. Hodnota, kterou nahradí, se archivuje jako `restored-from`; `tok history`
pak ukáže:

```text
TS                    REASON         FINGERPRINT   CHECK
2026-11-02T18:10:29Z  active         bc34b2f91184  ?
2026-11-02T18:10:29Z  restored-from  c08a300138f7  -
2026-11-02T18:10:28Z  replaced       bc34b2f91184  -
2026-11-02T18:10:27Z  rejected       1cf5d02e476d  -
```

### Denní hlídání vypršení a vlastní notifikace

**Cíl:** dozvědět se o vypršujícím nebo rozbitém tokenu dřív, než to bolí.

Job nainstaluje `tok setup`. Bez průvodce:

```bash
tok jobs install
tok jobs run-due              # what the job runs; safe to run by hand
```

```text
1 notice(s)
  warning: svc_short: token expires soon
```

Launchd job (`~/Library/LaunchAgents/com.tokward.run-due.plist`) spouští `tok jobs run-due`
každý den v 09:00 (`[jobs]` v `settings.toml`) a při přihlášení, takže uspaný notebook to
dožene. Každý běh:

- spustí check každého tokenu nejvýš jednou denně;
- varuje, když nastane práh z `warn_days` (výchozí 14, 7, 3, 1 den), jednou za práh a verzi
  tokenu. Prahy překročené najednou dají jedno upozornění;
- neplatný token (exit 1) hlásí hned, „nelze ověřit“ (exit 2) až po 3 kalendářních dnech
  v řadě (`unverifiable_after_days`).

Upozornění jdou všem pluginům `[[notify]]` v `~/.tokward/config/settings.toml`; výchozí je
notifikace macOS (`macos`).
Plugin `command` spustí libovolný příkaz s upozorněním jako JSON na stdin:

```toml
[[notify]]
plugin = "macos"

[[notify]]
plugin  = "command"
command = "sh -c '{ cat; echo; } >> ~/.tokward/var/notices.jsonl'"
```

```json
{"token": "svc_short", "level": "warning", "title": "svc_short: token expires soon", "message": "Token 'svc_short' expires in 3 days (2026-11-05)."}
```

`command` se rozdělí jako řádek shellu, ale běží bez shellu (roury zabalte do `sh -c`) a musí
skončit s exit 0. Je to dobré místo pro vlastní hlasový, chatový nebo e-mailový hook.
**Ověření:** `tok list --expiring 30d` a log jobu v `~/.tokward/var/jobs.log`.

### Claude Code: hook, `tok run` a proč ne `tok get`

**Cíl:** Claude Code může tokeny používat v příkazech, aniž by je kdy viděl.

```bash
tok setup --only claude       # merges the hook into ~/.claude/settings.json (backup first)
tok integrations claude       # or print the snippet and merge it yourself
```

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Read|Edit|Write|NotebookEdit|Grep|Glob|Bash",
        "hooks": [
          {
            "type": "command",
            "command": "python3 /Users/you/.local/share/uv/tools/tokward/.../tokward/data/tok_guard.py"
          }
        ]
      }
    ]
  }
}
```

Cesta výše je zkrácená; skutečnou cestu pro vaši instalaci vypíše `tok integrations claude`.

Potom Claude Code restartujte. Agentovi řekněte, ať tokeny používá takhle:

```bash
tok run svc_api -- ./scripts/report.sh
tok run svc_api=API_TOKEN svc_git=GIT_TOKEN -- make deploy
```

Proměnná je ve výchozím stavu `var` z prvního `env-file` expose tokenu, jinak `TOK_<NAME>`
(`TOK_SVC_API`). Na `tok get svc_api` hook odpoví *„use 'tok run NAME -- cmd' so the value stays
out of the transcript"*. Vypsaná hodnota by skončila v transkriptu, který se ukládá, může se
posílat poskytovateli modelu a agent ji může později znovu použít. `tok run` dá hodnotu
programu a agentovi jen `***`.

**Ověření:** požádejte agenta, ať spustí `echo ${#SVC_API_TOKEN}` (čekejte `0`) a `tok get
svc_api` (čekejte zamítnutí). Podrobnosti:
[integrations/claude-code/README.md](integrations/claude-code/README.md).

## Command reference

| příkaz                         | mění hodnoty | k čemu                                          |
|--------------------------------|--------------|-------------------------------------------------|
| `tok add NAME`                 | ano          | zaregistruje nový token                         |
| `tok set NAME`                 | ano          | nová hodnota zadaná ručně (rotace)              |
| `tok rotate NAME`              | ano          | rotace přes rotate plugin                       |
| `tok restore NAME [VERSION]`   | ano          | aktivuje verzi z archivu (rotace)               |
| `tok history NAME`             | ne           | verze: čas, důvod, fingerprint, check           |
| `tok list`                     | ne           | jeden řádek na token                            |
| `tok show NAME`                | ne           | vše o tokenu, hodnota maskovaná                 |
| `tok edit NAME FIELD=VALUE`    | ne           | změní description, provider, expires            |
| `tok rename OLD NEW`           | ne           | nové jméno; soubory a živé mapy jdou s ním      |
| `tok delete NAME`              | ano          | přesune token do koše (nebo `--force`)          |
| `tok resurrect NAME`           | ano          | vrátí smazaný token z koše                      |
| `tok purge [NAME]`             | ano          | definitivně vysype koš                          |
| `tok vault sync`               | ne           | srovná soubory s hodnotami s jejich úložištěm   |
| `tok vault init`               | ne           | zapne šifrování, ukáže recovery klíč            |
| `tok vault recovery`           | ne           | znovu ukáže recovery klíč                       |
| `tok vault recover`            | ne           | vrátí klíč vaultu z recovery klíče              |
| `tok vault decrypt PATH`       | ne           | vypíše šifrovaný soubor, např. zálohu šablony   |
| `tok get NAME`                 | ne           | vypíše hodnotu                                  |
| `tok emit NAME`                | ne           | `tok get` pro konfigurace, které spouští příkaz |
| `tok copy NAME`                | ne           | hodnota do schránky, smazání po 30 s            |
| `tok run NAME[=VAR]... -- CMD` | ne           | spustí CMD s tokeny v prostředí                 |
| `tok login --url URL [NAME]`   | ne           | přihlásí agenta na web (Chrome)                 |
| `tok check [NAME]`             | ne           | spustí checky hned, uloží výsledky              |
| `tok status [NAME]`            | ne           | tokeny, všechny expose, co dělat                |
| `tok doctor`                   | ne           | živě ověří všechna napojení, nic nemění         |
| `tok scan [PATH...]`           | ne           | najde tokeny zapsané přímo v konfiguracích      |
| `tok expose add/apply/remove`  | ne           | správa expose                                   |
| `tok expose confirm`           | ne           | potvrzení ručních míst                          |
| `tok backup [--to DIR]`        | ne           | šifrovaná záloha do složky, i denně             |
| `tok export FILE`              | ne           | celý tok home v jednom šifrovaném souboru       |
| `tok import FILE`              | ne           | obnoví ho, třeba na novém Macu                  |
| `tok jobs install/uninstall`   | ne           | denní launchd job                               |
| `tok jobs run-due`             | ne           | spustí splatné checky, pošle upozornění         |
| `tok audit [NAME]`             | ne           | výpis audit logu                                |
| `tok audit verify`             | ne           | ověření hash chainu                             |
| `tok integrations claude`      | ne           | vypíše snippet Claude Code hooku                |
| `tok setup`                    | ne           | průvodce prvním spuštěním                       |
| `tok --version`                | ne           | vypíše nainstalovanou verzi                     |
| `tok help [COMMAND]`           | ne           | totéž co --help, i pro jeden příkaz             |
| `tok explain [TOPIC]`          | ne           | koncepty, pole manifestu, pluginy               |
| `tok completion zsh`           | ne           | vypíše skript pro doplňování na Tab v zsh       |

Hodnotu vypíšou jen `tok get` a `tok copy`. `list`, `show`, `status`, `history`, `audit`
a žádná chybová hláška ji nikdy neobsahují. Příkazy, které vracejí data, berou `--json`.

**`tok add`** — hodnota ze skrytého promptu, `--stdin`, `--from-clipboard` nebo
`--from-file PATH`; `--kind token|password|ssh-key`; `--adopt` zaregistruje existující
`NAME.tkn`.

```bash
tok add svc_api --description "Example API" --provider example.test --expires 2027-05-01
pbpaste | tok add svc_api --stdin
tok add svc_old --adopt
tok add github_key --kind ssh-key --from-file ~/.ssh/id_ed25519
```

**`tok set`** / **`tok rotate`** — oba berou `--from-clipboard`, `--stdin`, `--from-file`, `--expires`,
`--yes`, `--force`, `--dry-run`, `--resume`, `--abort`. `rotate` potřebuje sekci `rotate`; bez
ní použijte `set`.

```bash
tok set svc_api --from-clipboard --expires 2027-11-01
tok rotate svc_git --dry-run
tok rotate svc_git --resume
```

**`tok restore`** — stejné volby kromě zdrojů hodnoty.

```bash
tok restore svc_api                   # newest 'replaced' version
tok restore svc_api 20261102T181028Z
```

**`tok edit`** — změní jednoduchá pole `description`, `provider`, `provider_name`,
`expires`, `retired` a libovolné `meta.KLÍČ` bez rotace; komentáře v `tokens.toml` zůstanou.
`meta` drží jakékoli poznámky (účet, přihlašovací URL, odkud token je) a `tok show` je
vypisuje, takže tam nikdy nedávejte tajemství. Hodnota zůstává u `tok set`, exposes
u `tok expose`, `check` a `rotate` se mění přímo v manifestu. Vyřazený (`retired`) token
si nechá exposes, ale nedostává kontroly, upozornění ani nápovědy.

```bash
tok edit svc_api expires=2027-11-02 "description=CI API token"
tok edit svc_api provider_name=CI_TOKEN_2027 meta.account=ci-bot
tok edit svc_api retired=true
tok edit svc_api --unset expires
```

**`tok rename OLD NEW`** — jméno je identita tokenu, takže všechno, co se z něj odvozuje,
se přesune s ním: `NAME.tkn` (jedno atomické přejmenování, nikdy kopie), archiv, staging,
zálohy a stav, tabulka `[tokens.OLD]` (komentáře a pořadí zůstanou) a vygenerované
`git-hosts`, `env.zsh` a `ssh_config`. Odmítne a nic nezmění, když NEW už existuje nebo
čeká rotace OLD. Konzument `file-ref` čte `OLD.tkn` sám: tok vypíše varování s cestou,
kterou tam dát. Konzument `run-ref` si od toku bere OLD: tok upozorní, který soubor
upravit, a v jeho `pattern` přepíše OLD na NEW. Auditní záznamy z doby před přejmenováním zůstávají pod OLD. Přerušené
přejmenování dokončí stejný příkaz spuštěný znovu. `--dry-run` ukáže kroky;
`tok edit OLD name=NEW` nejdřív přejmenuje a pak nastaví ostatní pole na NEW.

```bash
tok rename github_ssh personal_github_ssh --dry-run
tok rename github_ssh personal_github_ssh
tok edit svc_api name=svc_ci_api "description=CI API token"
```

**`tok delete NAME`** — pro token přidaný omylem nebo už nepoužívaný. Vypíše, co zmizí
(soubor s hodnotou, archivované verze, stav, expose s jejich cíli), a zeptá se; `--yes` se
neptá, `--dry-run` ukáže kroky. Všechno, co se odvozuje ze jména (`NAME.tkn`, archiv,
staging, zálohy, stav), se přesune, nikdy nekopíruje, do `vault/trash/NAME-<čas UTC>/`
spolu s tabulkou `[tokens.NAME]` (i s komentáři) v `entry.toml`; tabulka zmizí
z `tokens.toml` a `git-hosts`, `env.zsh` a `ssh_config` se vygenerují bez ní. Kopie v cizích
souborech (`template`), konzumenty `file-ref` a ruční místa tok nikdy neupravuje: pro každý
soubor vypíše varování, že hodnota (nebo odkaz) tam pořád je. Odmítne a nic nezmění, dokud
je rotace nebo přejmenování NAME nedokončené. `--force` přeskočí otázku i koš: soubory
smaže natrvalo (unlink, bez přepisu). Přerušené mazání dokončí stejný příkaz spuštěný
znovu. Bez terminálu potřebuje `--yes` nebo `--force`. V session agenta (je nastavená
proměnná z `agents.env_markers`) `tok delete`, `tok resurrect` a `tok purge` odmítnou běžet.

**`tok resurrect NAME`** vrátí nejnovější položku z koše (soubory, tabulku, živé mapy)
a ukáže stav expose; kopie v cizích souborech můžou být zastaralé (`tok expose apply NAME`).
Odmítne, dokud NAME znovu existuje (ten nejdřív přejmenujte). **`tok list --deleted`** vypíše
koš (jméno, čas smazání, druh, archivované verze, nikdy hodnotu). **`tok purge`** položky
koše smaže natrvalo: všechny, jen jednoho NAME, nebo `--older-than 30d`; bez `--yes` se ptá.

```bash
tok delete svc_old --dry-run
tok delete svc_old
tok list --deleted
tok resurrect svc_old
tok purge --older-than 30d --yes
```

**`tok vault sync`** převede každý soubor s hodnotou (aktivní soubor, staging, archiv,
zálohy šablon, koš, klíč fingerprintů hesel) do jeho úložiště: šifrovaně (klíčem vaultu),
nebo plain. U tokenu ho tok spustí sám, když změníš jeho `storage` nebo exposy; ručně ho
pusť po změně `clearance.enforce`. Každý soubor se převede, znovu otevře a porovná, než
nahradí ten starý, takže přerušený běh dokončí další spuštění. `--dry-run` jen vypíše, co by
se změnilo.

```bash
tok vault sync --dry-run
tok vault sync
```

**`tok vault init`** zapne šifrování ručně (`tok setup` to udělá za tebe): vytvoří klíč
vaultu a nastaví **obnovu**: buď **heslo**, které si zvolíš (aspoň 12 znaků; tok drží klíč
vaultu zašifrovaný tímhle heslem ve `vault/.recovery`, age scrypt), nebo jednou ukázaný
**recovery klíč**, který si uložíš mimo tenhle Mac. Pak vše zašifruje. **`tok vault
recovery`** ukáže recovery klíč znovu; **`--passphrase`** nastaví nebo vymění heslo. **`tok
vault recover`** vrátí klíč vaultu do Keychainu (nový Mac, ztracená položka v Keychainu)
z recovery klíče nebo z hesla: čte ze skrytého vstupu, bez terminálu ze stdin, odmítne, co
k vaultu nepatří, a když chybí i `vault/.recipient`, zapíše ho zpátky. Kdo má kopii tvého
tok home, může hesla zkoušet offline (scrypt to zpomalí), takže dlouhé heslo, klidně věta. **`tok vault decrypt PATH`** vypíše šifrovaný soubor
z tok home, třeba zálohu šablony, kterou chceš ručně vrátit. Všechny čtyři odmítnou běh
v agentní session; `init` a `recovery` potřebují terminál.

```bash
tok vault recovery
tok vault recovery --passphrase
tok vault recover < recovery-key.txt
tok vault decrypt ~/.tokward/vault/backups/svc_api/20261113T090000Z_1a2b3c4d5e6f7a8b_settings.xml
```

**`tok backup`** zapíše celý tok home (hodnoty i s archivem, nastavení, stav, audit) do jednoho
šifrovaného souboru ve složce pro zálohy. **`--to DIR`** složku zvolí a zapamatuje si ji; denní
job pak udělá jednu zálohu za den a nechá posledních 14 dní (`[backup]` v `settings.toml`).
**`tok export FILE`** zapíše stejný soubor, kam řeknete. **`tok import FILE`** ho obnoví: nejdřív
zkontroluje celý soubor, změněný odmítne a nikdy nepřepíše tok home, ve kterém tokeny jsou. Záloha se otevírá heslem pro obnovu (`tok vault recovery
--passphrase`) a bez něj ji tok neudělá. Kdo soubor získá, může hesla zkoušet offline, takže
zvolte dlouhé. `import` a `--to` v agentní session odmítnou. Víc: `tok explain backup`.

```bash
tok backup --to ~/Backups/tok         # now, and daily from now on
tok export ~/Desktop/tok.tokbackup    # one file for a new Mac
tok import ~/Desktop/tok.tokbackup    # there, before 'tok setup'
```

**`tok history`**, **`tok show`**, **`tok list`**:

```bash
tok history svc_api --json
tok show svc_api                      # value: examp…7890, length: 30
tok list --failing                    # also: --expiring 30d, --json
```

**`tok get`** / **`tok copy`** — pro vás a pro kód vašich aplikací, ne pro agenty. Dlouho
běžící aplikace (server, daemon, launchd agent) neběží pod `tok run`: sama volá
`tok get NAME`, až token potřebuje, takže nepovedené čtení při startu, rotace ani nový token
nevyžadují restart. Hodnotu drží jen v paměti, tok volá s časovým limitem a po 401 ji čte
znovu (`tok explain apps`, včetně getteru ke zkopírování). `get` přidá nový řádek jen
v terminálu, takže `$(tok get NAME)` je přesné. `copy` po 30 s schránku vymaže, pokud v ní
pořád je tatáž hodnota. `get` bere `--format` (`raw`, `bearer`, `basic` s `--username`,
název z `[formats]` v `settings.toml` nebo vzor jako `'token {token}'`) a `--header NAME` pro
`{"NAME": "…"}`; `tok emit` je tentýž příkaz pro konfigurace, které ho spouštějí (viz recept
pro MCP a `tok explain formats`).

```bash
tok copy svc_api
curl -sS -H @- https://api.example.test/v1/me <<< "Authorization: Bearer $(tok get svc_api)"
```

**`tok run`** — `--no-mask` maskování vypne. V terminálu výstup prochází nemaskovaný a `tok`
vypíše jednořádkové varování. `$VAR` v příkazu rozbalí tvůj shell dřív, než ji `tok` nastaví,
takže `tok run svc_api=T -- echo $T` vypíše prázdný řádek; když `$VAR` potřebuje sám příkaz,
nech ji rozbalit shell uvnitř (`sh -c '…'`, jednoduché uvozovky).

```bash
tok run svc_api -- ./scripts/report.sh
tok run svc_api=API_TOKEN -- python3 client.py
tok run svc_api=T -- sh -c 'curl -H "Authorization: Bearer $T" https://api.example.test/v1/me'
```

**`tok login --url URL [NAME]`** — k URL přihlašovací stránky najde jediný odpovídající
expose `web-login`, spustí na 127.0.0.1 jednorázovou službu (`--ttl`, výchozí 60 s) a vypíše
jeden řádek JavaScriptu. Ten se spustí na stránce v Chromu (Claude in Chrome
`javascript_tool`): vyplní jméno a heslo, odešle formulář a vrátí jen stavové slovo. Heslo se
nikdy nedostane na výstup. Chrome se jednou pro každý web zeptá na přístup k místní síti;
do té doby snippet nabídne tlačítko ke kliknutí. Ve vestavěném prohlížeči desktop aplikace
Claude nefunguje. Stavová slova vypíše `tok explain login`.

```bash
tok edit work_ui meta.username=claude-test
tok expose add work_ui web-login url='https://login.*.example.test/login'
tok login --url https://login.demo.example.test/login
```

**`tok check`** — exit 0 / 1 / 2, jak popisuje [Check](#check-exit-0-1-nebo-2).

```bash
tok check
tok check svc_git --json
```

```text
NAME      RESULT        MESSAGE
svc_demo  valid         HTTP 200
svc_ci    unverifiable  request failed (network, VPN or DNS)
```

**`tok status`** — vypíše i rozběhnuté rotace, selhané ověření auditu, `env.zsh`, který žádný
startovací soubor zsh nenačítá, a „what to do“. Končí
s exit 0; pro exit kód použijte `tok check`.

```bash
tok status
tok status svc_api --json
```

**`tok doctor`** — všechno ověří doopravdy a nic nezmění: nastavení, každý token u jeho
poskytovatele, každý expose, audit log, stáří zálohy a to, jestli soubor toku mimo `vault/`
neobsahuje hodnotu tokenu. Exit 0 vše v pořádku, 1 problémy, 2 něco nešlo ověřit. Vypisuje jen
problémy; `--all` vypíše každý token a expose. Víc: `tok explain doctor`.

```bash
tok doctor
tok doctor --all
```

**`tok scan`** — najde tokeny zapsané přímo v konfiguracích: hodnoty, které `tok` spravuje
(i archivované), a text, který vypadá jako tajemství. Vypíše místo a druh, nikdy hodnotu. Bez
cesty projde konfigurace shellu, gitu a nástrojů v domovském adresáři; adresář prohledá celý,
včetně remote URL v `.git/config`. Odhad se může splést oběma směry. Exit 0 nic nenašel, 1 něco
našel, 2 nic nenašel, ale něco nešlo přečíst. Víc: `tok explain scan`.

```bash
tok scan
tok scan ~/work --json
```

**`tok expose add NAME PLUGIN KEY=VALUE...`** zapíše expose do `tokens.toml` a aplikuje ho.
**`tok expose apply [NAME]`** aplikuje znovu (kopie, mapy, stavy ručních míst); `--force`
přepíše drift. **`tok expose remove NAME N`** vrátí expose `N` (čísla jako v `tok status`),
aniž by smazal cokoli cizího. **`tok expose confirm NAME [N]`** potvrdí ruční místa.

```bash
tok expose add svc_api env-file var=SVC_API_TOKEN
tok expose apply --force
tok expose remove svc_api 2
tok expose confirm svc_git 3
```

**`tok jobs install`**, **`tok jobs uninstall`**, **`tok jobs run-due`**:

```bash
tok jobs install
tok jobs run-due
tok jobs uninstall
```

**`tok audit`** / **`tok audit verify`**:

```bash
tok audit svc_api
tok audit --json
tok audit verify              # audit log ok: 62 records
```

**`tok integrations claude`** vypíše snippet hooku a nic nezapisuje. **`tok setup`** popisuje
[Setup](#setup).

## Manifest reference

Úplný příklad: [`docs/examples/tokens.toml`](docs/examples/tokens.toml).

**`[tokens.<name>]`** — jedna tabulka na token; `<name>` odpovídá `[a-z0-9_-]+` a je to jméno
souboru `.tkn`.

| klíč            | typ             | výchozí         | význam                                                              |
|-----------------|-----------------|-----------------|---------------------------------------------------------------------|
| `kind`          | string          | `"token"`       | `token`, `password` nebo `ssh-key`; pevný od `tok add`              |
| `description`   | string          | `""`            | volný text                                                          |
| `provider`      | string          | `""`            | kdo token vydal                                                     |
| `provider_name` | string          | `""`            | název tokenu u poskytovatele                                        |
| `retired`       | bool            | `false`         | ponechaný pro záznam: bez kontrol, upozornění na expiraci a nápověd |
| `meta`          | inline table    | `{}`            | volné poznámky, jen jednoduché hodnoty; nikdy tajemství             |
| `clearance`     | string          | `"D"`           | třída přístupu; zatím jen `"D"`                                     |
| `storage`       | string          | nic             | `"plain"`: hodnota zůstane v plain souboru i v šifrované třídě      |
| `check`         | inline table    | žádný           | check plugin, viz níže                                              |
| `rotate`        | inline table    | žádný           | rotate plugin, viz níže                                             |
| `expires`       | date            | žádné           | vypršení, když ho check nezjistí                                    |
| `warn_days`     | array of ints   | `[14, 7, 3, 1]` | kolik dní před vypršením varovat                                    |
| `expose`        | array of tables | `[]`            | `[[tokens.<name>.expose]]`, viz níže                                |

**Tabulky pluginů** (`check`, `rotate`, každý `expose`, každý `[[notify]]`):

| klíč          | typ    | výchozí | význam                                             |
|---------------|--------|---------|----------------------------------------------------|
| `plugin`      | string | —       | jméno pluginu (povinné)                            |
| `timeout`     | int    | `30`    | sekundy, než se plugin zabije                      |
| jiný klíč     | any    | —       | předá se pluginu jako `TOK_ARG_<KEY>`              |
| `revokes_old` | bool   | plugin  | jen `rotate`; hodnota pluginu, jinak `true`        |
| `hint`        | string | žádný   | jen `rotate`; ukáže se při dotazu na novou hodnotu |

Argumenty pluginů:

| plugin          | typ    | argumenty                                                             |
|-----------------|--------|-----------------------------------------------------------------------|
| `http-status`   | check  | `url`, `method`, `header`, `ok_status`, `invalid_status`              |
| `git-ls-remote` | check  | `url`                                                                 |
| `manual`        | rotate | (`hint`, `revokes_old`; deklaruje `revokes_old = false`)              |
| `git-helper`    | expose | `host`, `username`                                                    |
| `env-file`      | expose | `var`                                                                 |
| `template`      | expose | `source` (v `TOK_HOME/config/templates/`), `target` (smí mít `~`)     |
| `file-ref`      | expose | `path` (smí mít `~`), `note`                                          |
| `run-ref`       | expose | `path` (smí mít `~`), `pattern`, `note`                               |
| `ssh-config`    | expose | `host` (povinný; vzory oddělené mezerami), `user`                     |
| `web-login`     | expose | `url` (povinný), `username`, `user_field`, `password_field`, `submit` |
| `manual-note`   | expose | `where`                                                               |
| `macos`         | notify | žádné                                                                 |
| `command`       | notify | `command`                                                             |

### settings.toml

`~/.tokward/config/settings.toml` drží globální nastavení (příklad:
[`docs/examples/settings.toml`](docs/examples/settings.toml)). Každý klíč je nepovinný;
chybějící soubor znamená výchozí hodnoty níže. Neplatná hodnota zastaví `tok` chybou s číslem
řádku (`settings.toml:3: mask must be one of ...`); neznámý klíč (třeba z novější verze) je
jen varování.

```toml
[defaults]
warn_days = [14, 7, 3, 1]       # for tokens without their own warn_days
plugin_timeout = 30             # seconds, for plugin tables without their own timeout
clipboard_clear_seconds = 30    # tok copy clears the clipboard after this

[jobs]
hour = 9                        # the daily job's time; 'tok setup' reinstalls it on a change
minute = 0
unverifiable_after_days = 3     # calendar days of "cannot verify" before a notice

[run]
mask = "tty-auto"               # tok run: "on" always masks, "off" never, "tty-auto" off a terminal

[backup]
# dir = "~/Backups/tok"         # daily encrypted backup; set it with 'tok backup --to DIR'
keep = 14                       # days of backups to keep, one a day

[agents]
env_markers = { CLAUDECODE = "claude" }  # VAR = "actor": env.zsh exports nothing when VAR is set

[clearance]
enforce = { D = "sealed" }      # class strength: "sealed" (encrypted, key in the Keychain) or "plain"

[[notify]]                      # notify plugins; default: one macos entry
plugin = "macos"

[formats]                       # your own --format names for tok get / tok emit
gitlab = "PRIVATE-TOKEN {token}"
```

`[agents]` a `[[notify]]` bývaly v `tokens.toml`. Tam fungují dál, jen s varováním
v `tok status` a `tok setup`; když je nastaví i `settings.toml`, vyhrává `settings.toml`.

## Writing plugins

Plugin je **spustitelný soubor v jakémkoli jazyce**. Vaše pluginy patří do
`TOK_HOME/config/plugins/<type>/<name>` (například `~/.tokward/config/plugins/check/my-api`),
musí být spustitelné a mají přednost před vestavěným pluginem stejného jména. Tak zůstanou i firemní
checky mimo tenhle repozitář.

**Kontrakt:**

- **Volání:** `<plugin> <operation>`, např. `my-api check`.
- **Argumenty:** každý klíč manifestu kromě `plugin` a `timeout` přijde jako `TOK_ARG_<KEY>`
  (velkými písmeny, `-` se změní na `_`; ne-řetězce jako JSON). Dále jsou nastavené:
  `TOK_NAME`, `TOK_HOME`, `TOK_FINGERPRINT`, `TOK_ACTOR` a `TOK_RECORDED`.
- **Příznaky pro expose:** `TOK_FORCE=1` se nastaví u `apply`, když uživatel zadal `--force`;
  bez něj musí plugin odmítnout přepsat místo v `drift`. `TOK_REMOVING=1` se nastaví u `remove`.
- **Hodnota přijde jen na stdin**, nikdy v argv ani v prostředí (obojí vidí ostatní procesy).
  Ani vy ji dál v argv nepředávejte: použijte stdin nebo soubor s hlavičkou.
- **Odpověď:** jeden JSON objekt na stdout a exit kód: `0` ok, `1` negativní výsledek
  (neplatný token, zastaralé místo), `2` nelze zjistit (síť, VPN, chyba). Jakýkoli jiný exit
  kód nebo výstup, který není JSON objekt, se počítá jako `2`.
- **Stav:** pluginy jsou bezstavové. Expose plugin, který si potřebuje něco pamatovat, vrátí
  `"recorded": {...}`; `tok` to uloží a příště předá zpět v `TOK_RECORDED` (JSON).
- **Timeout:** výchozí 30 s (`timeout` v manifestu, `plugin_timeout` v `settings.toml`), pak
  se plugin i jeho potomci zabijí. Stderr se zachytí, hodnota v něm je maskovaná.
- **Nikdy hodnotu nevypisujte**, ani v chybové hlášce.

| typ      | operace                   | odpověď (minimum)                                |
|----------|---------------------------|--------------------------------------------------|
| `check`  | `check`                   | `{"valid": bool, "message": str, "expires"?: …}` |
| `expose` | `apply` `status` `remove` | `{"state": "ok", "message": str}` (viz stavy)    |
| `rotate` | `describe` `obtain`       | `{"revokes_old": bool}` / `{"value": str}`       |
| `notify` | `send`                    | `{}`; JSON upozornění přijde na stdin            |

Expose plugin navíc odpovídá na `describe` s `{"kind": "live"}`, `"copy"` nebo `"manual"`.
Každý plugin může do odpovědi na `describe` přidat `"args": {"KEY": "co znamená"}`;
doplňování na Tab pak tyto klíče nabídne u `tok expose add`.
Expose, jehož `describe` selže, je `unknown` a rotace se na něm zastaví, pokud není `--force`.
Ve v1 je jediný rotate plugin vestavěný `manual`; `tok` ho obslouží přímo v terminálu a kontrakt
je připravený pro automatické pluginy.

**Kompletní check plugin** v POSIX `sh`:
[`docs/examples/plugins/check/my-api`](docs/examples/plugins/check/my-api). Jeho jádro:

```sh
token=$(cat)
code=$(printf 'Authorization: Bearer %s\n' "$token" |
    curl --silent --output /dev/null --write-out '%{http_code}' \
        --max-time 20 --header @- "$url" 2>/dev/null) || code=000

case $code in
    200) reply 0 "{\"valid\": true, \"message\": \"HTTP $code\"}" ;;
    401 | 403) reply 1 "{\"valid\": false, \"message\": \"HTTP $code\"}" ;;
    000) reply 2 '{"message": "request failed (network, VPN or DNS)"}' ;;
    *) reply 2 "{\"message\": \"unexpected HTTP $code\"}" ;;
esac
```

Instalace a použití:

```bash
mkdir -p ~/.tokward/config/plugins/check
cp docs/examples/plugins/check/my-api ~/.tokward/config/plugins/check/
chmod +x ~/.tokward/config/plugins/check/my-api
# in tokens.toml:  check = { plugin = "my-api", url = "https://ci.example.test/me" }
tok check svc_ci
```

Ruční test bez `tok`:

```bash
printf '%s' 'example_token_value_1234567890' |
    TOK_ARG_URL=https://ci.example.test/me ~/.tokward/config/plugins/check/my-api check
echo " exit=$?"
```

## Security model

Nejdřív poctivě: **`tok` je pojistka proti omylům, ne bezpečnostní hranice.**

- **Jeden Unix uživatel.** Práva souborů (`0700`/`0600`) drží venku jiné uživatele, ne vaše
  vlastní programy. Po zapnutí vaultu (`tok setup`) jsou hodnoty na disku zašifrované, takže
  čtení souborů, záloha ani synchronizovaná kopie nic nedají; klíč ale leží ve vašem
  Keychainu a tok ho čte bez dotazu, takže program spuštěný pod vámi může dál zavolat `tok`
  nebo si klíč přečíst sám. Exposy (cíle šablon, tokeny s `ssh-config` a `file-ref`) jsou
  plain záměrně (`tok explain vault`). Třídy přístupu jsou v plánu.
- **Claude Code hook a agentní značka v `env.zsh` jsou pojistky, ne zdi.** Zabrání agentovi
  přečíst token *omylem*. Agent, který hodnotu chce, může značku zrušit, napsat obfuskovaný
  shell nebo spustit skript, který soubor přečte.
- **`actor` je tvrzení, ne důkaz.** Pochází z `TOK_ACTOR` (jinak `$USER`) a nastavit ho může
  kdokoli.
- **Audit odhalí, nezabrání.** Hash chain ukáže, že někdo záznam změnil nebo odstranil. Kdo
  přepíše celý soubor a řetěz přepočítá, projde.
- **Staré hodnoty se drží záměrně.** Archiv (`vault/archive/`) drží každou předchozí hodnotu
  navždy a zálohy šablon (`vault/backups/`) obsahují staré hodnoty taky, protože jsou to kopie
  souborů, ve kterých token byl. `tok` nemaže ani jedno; jsou to vaše pojistky pro rollback.
  Smažte je sami, pokud uniklá stará hodnota u poskytovatele pořád platí. `vault/staging/` drží
  kandidáta během rotace.

Co `tok` nikdy nedělá:

- **nevypisuje hodnotu** nikde kromě `tok get` a `tok copy` — ani v chybách, lozích, auditu,
  state, stderr pluginu, `list`, `show`, `status` nebo `history`;
- **nedává hodnotu do argv ani do prostředí pluginu** — pluginy ji dostanou na stdin;
- **neruší token u poskytovatele** — vyřadit starý token je na vás;
- **nepíše do cizí konfigurace bez souhlasu** — do `~/.zshrc` a `~/.claude/settings.json` jen
  přes `tok setup` po „ano“, vždy se zálohou; do `~/.gitconfig` jen kvůli `git-helper` expose,
  který jste přidali; do cílů šablon jen kvůli `template` expose, který jste přidali, se zálohou
  před každým zápisem;
- **nemaže verze tokenu.**

Před čím chrání: tokeny rozeseté po mnoha souborech, rotace, které rozbijí půlku nástrojů,
hodnoty vložené do transkriptu nebo logu terminálu a vypršení, která vás zaskočí.

## Known limitations

- **Jen macOS.** Schránka, notifikace a denní job používají prostředky macOS. Podpora Linuxu
  a Windows je v plánu; platformní kód je za jedním modulem.
- **Zděděné prostředí desktopové aplikace Claude obchází pojistku v `env.zsh`.** `env.zsh`
  zadržuje exporty jen u proměnných, které shell nastavuje při jeho načítání. Tokeny, které už
  drží proces samotné aplikace (zděděné při spuštění, ne ze snapshotu shellu), se k agentním
  příkazům dostanou i tak. Oprava: odstraňte exporty tokenů z `~/.zshrc` (nechte jen řádek
  `source`) i z prostředí launchd, aplikaci restartujte a z agentní Bash session ověřte, že
  `${#VAR}` je pro každou proměnnou s tokenem 0.
- **Hook jde obejít.** Odhodlaný agent ho obejde obfuskovaným shellem, quotováním
  `"$HOME"/...`, `cd` s relativní cestou nebo globbingem. Viz model hrozeb.
- **GUI aplikace a launchd služby nečtou `~/.zshrc`.** Pro aplikace spouštěné z Docku zatím
  použijte `manual-note` expose. GUI integrace je první položka po v1.
- **Běžící programy mají starou hodnotu.** Cokoli, co si přečetlo prostředí před rotací (IDE,
  už otevřené terminály), má starý token až do restartu. Checklist to připomene.
- **Rotace přepisuje jen kopie.** Živé mapy (`git-hosts`, `env.zsh`) se přegenerují při
  `tok expose add/apply/remove`; ukazují na soubor, takže je rotace nepotřebuje.
- **`template` umí jen šablony celého souboru** (`source`); úprava jednoho řádku cizího souboru
  na místě je v plánu.
- **`git-ls-remote` neposoudí veřejné repozitáře:** přijmou jakýkoli token. Namiřte check na
  privátní.
- **Žádná automatická rotace ani revokace** u poskytovatele; rotace ve v1 je asistovaná
  (`manual`) a kontrakt pluginů je připravený na víc.

## Troubleshooting / FAQ

**Git se ptá na heslo.** Spusťte `tok status NAME`: `git-helper` expose musí být `✓`. Pak
ověřte, že remote je čisté `https://host/...` (bez uživatele či tokenu v URL; `git remote -v`),
že host v expose přesně odpovídá URL a že
`git config --global --get-all credential.https://git.example.test.helper` vypíše prázdný
řádek a cestu k helperu. `tok expose apply NAME` přepíše obojí. SSH remote helper nikdy
nepoužije.

**Proměnná je prázdná.**

- Jste v agentní session: `env.zsh` exporty přeskočí, když je nastavená `CLAUDECODE` (nebo jiná
  značka z `[agents]`). Tak je to zamýšlené; použijte `tok run`.
- Shell byl otevřený dřív, než se expose přidal: otevřete nový terminál nebo `exec zsh`.
- `~/.zshrc` nesourcuje `env.zsh`: `tok setup --only shell`, nebo `grep env.zsh ~/.zshrc`.
- `tok status NAME` ukazuje `env-file` expose jako `✗`: `tok expose apply NAME`.

**„unfinished rotation of NAME“.** Rotace byla přerušena. `tok status NAME` ukáže krok, pak
`tok set NAME --resume` ji dokončí nebo `tok set NAME --abort` vrátí (funguje to, ať ji spustil
`set`, `rotate` nebo `restore`). Hodnota se neztratí ani v jednom případě. Když `--abort` řekne, že
poskytovatel starý token zrušil, jediná cesta je `--resume`. Když se zastaví na kopii, opravte
soubor a spusťte `--resume` znovu.

**„copies need attention before rotating“.** Cíl `template` někdo změnil mimo `tok` (drift),
chybí, nebo do něj `tok` nikdy nezapsal. Podívejte se na soubor a pak ho buď vraťte, nebo
spusťte rotaci znovu s `--force`: nejdřív se udělá záloha.

**`tok audit verify` selhal.** Jmenuje první porušený řádek. Něco od toho místa záznamy změnilo
nebo odstranilo: editor, synchronizační nástroj, obnova ze zálohy nebo člověk. Záznamy před ním
jsou neporušené. Uschovejte si kopii logu k prošetření a pak se rozhodněte, jestli věřit tomu,
co se dělo potom. `tok status` varuje, dokud ověření zase neprojde.

**Check vrací 2 (nelze ověřit, `unverifiable`).** Check se k poskytovateli nedostal: vypnutá
VPN, offline, DNS, proxy, nebo špatné `url` v manifestu. Token sám může být v pořádku.
Až síť pojede, zopakujte `tok check NAME`. Denní job to hlásí až po 3 kalendářních dnech v řadě. U `set`,
`restore` a rotace s `revokes_old = false` se `tok` před aktivací hodnoty, kterou nelze ověřit,
zeptá a `--yes` znamená „ne“. S `revokes_old = true` je starý token už zrušený, takže `tok`
hodnotu aktivuje tak jako tak a varuje.

**Rozbil se samotný `tok` (upgrade Pythonu, špatná instalace).** Git funguje dál: helper je
čistý `sh`. Nové shelly mají proměnné dál: `env.zsh` je čistý `zsh`. Přeinstalujte přes
`uv tool install --force …` a spusťte `tok setup --check`.

## Plánováno

Zatím není hotové, zhruba podle priority. Nic z toho není slib termínu.

- **Záloha rovnou na server přes SSH**, vedle složky.
- **Integrace GUI aplikací.** Aplikace spuštěné z Docku a služby launchd (desktopové aplikace,
  MCP servery) `~/.zshrc` nečtou. Expose `launchd-env` by jim předal token přes
  `launchctl setenv`, při každé rotaci ho přepsal a připomněl restart aplikace.
- **Druh `file`.** Beze změny uložené bajty (binárně bezpečně) vedle `token`, `password`
  a `ssh-key`. Plánovaný je i SSH check plugin (sonda `ssh -T`).
- **Uživatelské jméno vedle tajemství.** `tok show` už účet uložený v `meta` ukazuje;
  `tok run` by ho měl umět předat i příkazu.
- **Řízení přístupu (clearance).** Hodnoty jsou na disku zašifrované, ale kterýkoli program,
  který spustíte, si o ně může toku říct. Plán jsou třídy přístupu od nejnižší po
  nejcitlivější, kde vyšší třída vidí nižší:
  - držitel (vy, agent, skript) čte třídu jen s propustkou; propustky se vydávají,
    vypisují, obnovují a odvolávají zvlášť (`tok pass …`);
  - třída se odemyká přes `unlock` pluginy: Touch ID, heslo, keyfile, YubiKey;
  - nejvyšší třída vyžaduje Touch ID nebo heslo a má povinnou záchrannou propustku;
  - odvolání držitele přerotuje klíče dotčených tříd a audit ukáže, co držitel četl;
  - audit log, do kterého smí zapisovat jen `tok`.
- Automatická rotace přes pluginy (API poskytovatele, skript, CLI, OAuth refresh).
- Zneplatnění starého tokenu u poskytovatele jako samostatný, potvrzený krok.
- Další `check` pluginy pro běžné služby.
- Další storage backendy: 1Password (`op`), macOS Keychain.
- Obecné joby: libovolný plugin s vlastním plánem a řetězem notifikací `on_fail`.
- `template` s inline regexem, pro úpravu jednoho řádku cizího souboru bez šablony.
- TUI.
- Podpora Linuxu (schránka, `notify-send`, systemd user timer, `env.zsh` pro bash).

Dál v budoucnu: `tok login` ve vestavěném prohlížeči desktop aplikace Claude, API token
z OAuth endpointu přes `tok login` a podpora Windows.

## Licence

Apache License 2.0, viz [LICENSE](LICENSE). tokward smíte používat doma i v práci, upravovat
ho a šířit dál; ponechte v něm copyright a text licence a upravené soubory označte.

Jména **tokward** a **tok** licence nepokrývá (článek 6 k nim nedává žádná práva):
upravená verze, kterou zveřejníte, potřebuje vlastní jméno.

Chyby a nápady pište do GitHub issues. Před pull requestem založte issue, ať se na změně
nejdřív domluvíme; příspěvky jsou taky pod Apache-2.0. Bezpečnostní chyby hlaste soukromě,
ne do issues: viz [SECURITY.md](SECURITY.md).
