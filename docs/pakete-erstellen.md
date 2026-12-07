# From installer to opsi package · Vom Installer zum fertigen opsi-Paket

**[English](#english)** | **[Deutsch](#deutsch)**

---

# English

This guide takes you from nothing to a deployed package. It doesn't explain what opsi is, only
what you need to do in this repository.

The panel, its messages, and the logs are in German. This guide quotes the German labels in
italics and adds a translation where it helps, for example *Analysieren* (analyse).

---

## 1. Requirements

**Windows workstation** (where downloading, analysing, and controlling happen)

- Python 3.11 or later with tkinter (included in the standard installer from python.org). With
  Tk 9 (Python 3.14 from python.org), the comparison symbols in the product list are coloured
  and the arrows in the column headers are drawn as images. With Tk 8.6 everything works just
  the same, only without colour and with the arrow as a text character.
- OpenSSH client: already present on Windows 10/11, otherwise via *Settings → Apps → Optional
  features*
- optionally WSL with `rsync`: then only what has changed is transferred, instead of
  everything every time
- optionally 7-Zip: handy for looking inside an unfamiliar installer

**opsi server** (where packages are built)

- Ubuntu 24.04 with Python 3.12
- opsi 4.3, with `opsi-makepackage`, `opsi-package-manager`, and `opsi-cli` on the path
- SSH access with a public key for a user who can write to the target folder

**Clients**

- Windows 11 x64
- opsi-script 4.12.20 or later

The server needs **no** additional packages: no `msitools`, no `pefile`, no TOML module.
Installers are analysed on Windows.

---

## 2. One-off setup

You only do this once.

### 2.1 SSH key

Create a **separate key just for building packages**. In Windows PowerShell (the PowerShell
that comes with Windows, version 5.1):

```powershell
ssh-keygen -t ecdsa -a 1000 -b 521 -f "$env:USERPROFILE\.ssh\opsi_paketbau" -C "opsi-paketbau" -N '""'
```

`~\.ssh` doesn't work here: Windows PowerShell only expands `~` for its own commands, not for
external programs such as `ssh-keygen`.

Four of those options matter:

**`-t ecdsa -b 521`**: the opsi server's SSH daemon only accepts ECDSA keys with 521 bits.
Don't leave out `-b 521`: without it, `ssh-keygen` creates a 256-bit ECDSA key, and the server
rejects it. This shows the length; the output has to start with `521`:

```powershell
ssh-keygen -l -f "$env:USERPROFILE\.ssh\opsi_paketbau.pub"
```

**`-f "$env:USERPROFILE\.ssh\opsi_paketbau"`**: without `-f`, `ssh-keygen` writes to
`.ssh\id_ecdsa`. If your personal key is already there, it's overwritten after a single prompt.
A file name of its own rules that out.

**`-N '""'`**: the key gets no passphrase. That's deliberate here, because every call runs with
`BatchMode=yes` and can't unlock a protected key. Otherwise the login fails with a misleading
‘Permission denied (publickey)’.

> [!WARNING]
> `-N '""'` is right **only in Windows PowerShell 5.1**. PowerShell 7 passes the two quote
> characters on literally, and the key silently gets the passphrase `""`. In PowerShell 7 and in
> the Command Prompt, write `-N ""` instead. (In Windows PowerShell 5.1, `-N ""` fails with
> ‘option requires an argument -- N’ and creates nothing.) `$PSVersionTable.PSVersion` shows which
> PowerShell you're in.

**`-a 1000`**: the number of KDF rounds that protect a passphrase against guessing. Without a
passphrase it has no effect; it only matters if you set one.

If you do want a passphrase, that works too, but then the key has to be loaded into the
ssh-agent:

```powershell
ssh-add "$env:USERPROFILE\.ssh\opsi_paketbau"
```

For that, the *OpenSSH Authentication Agent* service has to be running.

ssh also ignores a private key that other users can read (‘UNPROTECTED PRIVATE KEY FILE’). On
Windows, that happens when the key inherits rights from a folder that the *Users* group can
read. This command restricts the key to your account alone:

```powershell
icacls "$env:USERPROFILE\.ssh\opsi_paketbau" /reset
icacls "$env:USERPROFILE\.ssh\opsi_paketbau" /inheritance:r /grant:r "${env:USERNAME}:F"
```

The connection test in the panel tells these cases apart (passphrase, rights too open, key not
readable) and tells you in plain language what to do.

### 2.2 Setting the project name and product prefix

`conf/framework.toml` applies to **both** sides, the panel on Windows and the build on the server:

```toml
[framework]
name    = "opsi-Paketbau"
version = "1.3.0"

[products]
prefix = "intern_"

[depot]
path = "/var/lib/opsi/depot"
```

The name and version appear in the panel's title bar and in the log when it starts.

The **prefix** is put in front of every product ID in opsi: `products/firefox/` with
`id = "firefox"` becomes the product `intern_firefox` on the server. Folders and `product.toml`
stay as they are; the prefix is set in this one place only.

Why bother? The depot also holds opsi's own products (`opsi-client-agent`, `javavm` …). The
prefix is what tells you which products come from this repository, and *Serverstand abrufen*
(fetch server status) filters by it.

> **Decide on it before your first build.** In opsi, the product ID is a product's identity. If
> you change the prefix later, a product that's already been rolled out stays installed on the
> clients under its old ID and has to be removed by hand.

Leaving the prefix empty switches the feature off.

**A prefix of your own that isn't versioned.** If your depot's prefix shouldn't appear in the
repository, put it in a `conf/framework.local.toml` next to `conf/framework.toml`:

```toml
[products]
prefix = "firma_"
```

The file is listed in `.gitignore`, but it's uploaded to the server just like `conf/framework.toml`,
because that's where packages are built and where the prefix counts. If you delete it, it also
disappears from the server at the next sync. The panel shows which prefix applies when it starts.

Only values from `[products]` and `[depot]` can be overridden, only keys that exist in
`conf/framework.toml`, and only with a value of the same type. A typo such as `prefx` is therefore an
error: the panel and the build stop with a message instead of quietly building with the
versioned prefix, which opsi would treat as a different product. `[framework]` (name, version)
is the same on every machine and can't be changed locally.

Existing installations may continue using `framework.toml` and `framework.local.toml` in
the repository root, and `bin/win/config.toml`. To migrate, move each existing local file
to `conf/` without overwriting another file. If both the old and new location of the same
configuration file exist, check which settings to keep and remove the duplicate; the
program reports the conflict instead of choosing. The framework files may be uploaded
to the server, but `config.toml` must stay local.

### 2.3 Creating the configuration

For a new installation, copy the versioned template:

```bash
copy conf\config.example.toml conf\config.toml
```

If you already have `bin/win/config.toml`, move that file instead of creating a second
configuration, and keep your existing settings.

Set at least these four values in `conf/config.toml`:

```toml
[server]
host        = "opsi.firma.lan"
user        = "opsiadmin"
remote_path = "/home/opsiadmin/opsi-framework"
identity_file = "~/.ssh/opsi_paketbau"
```

The file is listed in `.gitignore` and stays on your machine.

**Source address for WSL (optional).** If WSL has several local IP addresses and uses the wrong
one to reach the server, set something like `wsl_source_ip = "192.168.201.2"` under `[server]`.
The address must exist in WSL and match an explicitly set `address_family`. Without the entry,
WSL chooses for itself. The setting only affects SSH on the rsync route through WSL; Windows SSH
and the archive route are left as they are. No routes are changed and sudo is never called.
`wsl -e ip -j address show` lists the addresses WSL has.

### 2.4 Proxy: only if needed

**Normally there's nothing to do here.** The download reads the Windows system proxy from the
registry by itself, the same setting your browser uses.

You only need to enter something in two cases, which you'll recognize from the error message:

| Error when downloading | Cause | Entry in `config.toml` |
|---|---|---|
| ‘Der Name konnte nicht aufgelöst werden’ (the name couldn't be resolved), although the browser works | the browser uses a PAC script, which reading the registry doesn't pick up | `[proxy] https = "http://proxy:3128"` |
| `CERTIFICATE_VERIFY_FAILED` | the proxy breaks open HTTPS | `[proxy] ca_bundle = "C:\\path\\company-ca.pem"` |

If the proxy requires NTLM authentication, the tool can't log in. In that case, download the
file in your browser and put it in place by hand; from step 3.4 onwards everything carries on as
normal.

**Download limits.** A download may be no larger than 8 GiB and may take no longer than an hour,
retries included. If a large file on a slow connection stops with ‘Gesamtlaufzeit des Downloads
ueberschritten’ (total download time exceeded), you can raise both limits in `config.toml` under
`[download]` with `max_bytes` and `max_seconds`. If an `https://` address redirects to `http://`
or another protocol, the redirect is refused; otherwise the file would arrive unprotected. Proxy
credentials never appear in any log or error message.

**GitHub's request limit.** Without authentication, requests to `api.github.com` are limited to
60 an hour per public IP address (`X-RateLimit-Remaining: 0`). Once you hit that, add a personal
token under `[github]` in `conf/config.toml` or set the `GITHUB_TOKEN` environment variable:

```toml
[github]
token = "ghp_..."
```

The token is only sent to `api.github.com`, as `Authorization: Bearer ...`. If GitHub redirects
to another host, it isn't passed on. If GitHub answers with 401, the token has expired, been
revoked, or been entered incorrectly. The message then says where it came from (`config.toml`
or `GITHUB_TOKEN`), but never shows the token itself.

### 2.5 Adding the key on the server and testing it

Start the panel:

```bash
python bin\win\opsi_panel.py
```

For everyday use, double-clicking `opsi_panel.pyw` in the repository root is enough: the same code,
just without the empty console window next to it. The existing `bin\win\opsi_panel.pyw` starter
still works. Keep the `.py` for running without a window (`--cli`) and whenever you want to read
the output as it happens.

In the *Server* menu, choose *Public Key anzeigen* (show public key), copy the key, and add it
to `~/.ssh/authorized_keys` on the server. Then choose *Server* → *Verbindung testen* (test
connection). Windows SSH must be fine; on the rsync route, WSL SSH is checked as well,
including rsync on both ends:

```
[1/2] Windows-SSH nach opsiadmin@opsi.firma.lan
      Windows-SSH: in Ordnung
[2/2] WSL-SSH fuer rsync nach opsiadmin@opsi.firma.lan
      WSL-SSH/rsync: in Ordnung
```

On the archive route, the WSL check is dropped and one step remains. Windows SSH working doesn't
mean the server can also be reached from WSL. The WSL test doesn't copy any keys or start a
sync. With `wsl_key_copy = true`, the copy of the key in WSL must already exist; if it's
missing, the test says so explicitly. Uploading still creates that copy by itself. Host keys in
WSL are handled exactly as they are when uploading; WSL keeps its own `known_hosts`, separate
from Windows.

With `internet_test = true` under `[proxy]` in `conf/config.toml`, the test also checks
whether `https://www.google.com/` can be reached through the proxy, as a last step
(`Internetzugang ueber: …`). It's off by default, because on a computer without internet it
would run into a timeout every time.

If SSH reports an error straight away instead of hanging, that's intentional: it never asks for
a password. Nearly always, the only thing missing is the key on the server.

Before **every** SSH connection, not just the test, the panel checks the private key: if the
file named under `identity_file` doesn't exist, has a passphrase, or can be read by other users,
the action stops with a message that names the cause and the fix. Without this check, SSH would
only report ‘Permission denied (publickey)’ and exit code 255.

**Every time it starts**, the panel syncs the tools with the server: `bin/`, `common/`,
`conf/framework.toml`, and, if present, `conf/framework.local.toml` are uploaded if they differ from what's
on the server; products aren't. The log only mentions it when something was actually uploaded.
Without a connection to the server, the sync stays silent; a missing or unusable key is reported,
though, because it doesn't fix itself.

**Explanations:** if you hold the mouse over a button, a field, or a column header, an
explanation appears next to the pointer after a moment, and in the status bar at the same time.

---

### 2.6 Your own products: the products repository

`products/` is **not part of this repository.** It holds what *you* roll out on *your* opsi
server, and that changes all the time. It's a clone of your own repository, and the framework
ignores it completely. Without it the panel still starts: the list is empty, and the log says
where to get products.

**Starting fresh.** Either copy one of the three samples from `examples/` into `products/<id>/`
(see `examples/README.md`), create a product with *Neues Paket anlegen*, or clone a products
repository you already have:

```bash
git clone <address-of-your-products-repository> products
```

That only works into a folder that doesn't exist yet or is empty - the framework therefore no
longer ships a `products/` folder. Installers under `files/` are **not** versioned (they're big and
can be fetched again); `payload/` isn't either, apart from a hand-written `payload/policies.json`.
Put this `.gitignore` in the root of the products repository:

```
# Everything except the small text files stays out.
/*/*
!/*/product.toml
!/*/probe.json
!/*/check.json
!/*/version.json
!/*/payload/
/*/payload/*
!/*/payload/policies.json
```

**Matching framework version.** New keys in `product.toml` arrive with the framework (most
recently `packageName` and `mode = "package"`). To make an old framework say so, put a
`products.toml` in the root of the products repository:

```toml
[products]
requires_framework = "1.3.0"
```

At start the panel compares it with `version` in `conf/framework.toml` (as numbers, so 1.10 is higher
than 1.3) and warns if the framework is older. The file is optional; nothing is aborted.

**Moving a machine that has its products in this repository today.** The order matters. Before
you pull the commit that takes `products/` out of this repository (git would delete the product
files in your working directory), turn the folder into its own repository, in place - the
installers stay where they are:

```bash
# 1. In this repository: split off the history of products/ (changes nothing)
git subtree split --prefix=products -b products-history

# 2. Make products/ a repository of its own
cd products
git init -b main
git fetch .. products-history
git reset FETCH_HEAD            # working files stay, the index matches the history
git rm -q .gitkeep              # now in the way of "git clone"
# add the .gitignore from above and a products.toml, then:
git add .gitignore products.toml
git commit -m "Products repository: .gitignore, products.toml"

# 3. Create the remote repository, then:
git remote add origin <address>
git push -u origin main

# 4. Back in the framework repository: now it's safe to pull
cd ..
git branch -D products-history
git pull
```

**Every further machine** (say, the staging system): back up `products/` first, then connect the
folder to the same remote. Your own changes stay, and the `.gitignore` is restored:

```bash
cd products
git init -b main
git remote add origin <address>
git fetch origin
git reset origin/main
git checkout -- .gitignore products.toml
```

`git status` then shows only what differs from the remote. From here on, commit and push product
changes from `products/`, not from the framework repository.

## 3. Packaging a new application

The example used here is Notepad++.

### 3.0 The quick way: *Neues Paket anlegen* (create new package)

<img src="images/neues-paket.png" alt="Create new package dialog" width="460">

The panel has a button for this. You enter a product ID and choose either an address or a file
you already have:

```
Produkt-ID:  notepadplusplus
( ) Von dieser Adresse laden:  https://github.com/…/npp.8.9.8.Installer.x64.msi
( ) Diese Datei verwenden:     [Durchsuchen …]
```

(*Von dieser Adresse laden*: download from this address; *Diese Datei verwenden*: use this
file; *Durchsuchen*: browse.)

The file is downloaded or copied, saved as `files/<product-id>-x64.msi`, and analysed, and a
`product.toml` is created from it. **For an MSI, the result can usually be built straight
away**: the name, version, installer type, ProductCode, and even `detect.displayName` are
already filled in. Only the description, blocking processes, and cleanup paths are left; they're
marked `TODO` and listed in the log.

Where the DisplayName comes from: Windows writes the MSI property `ARPDISPLAYNAME` to the
uninstall registry, or `ProductName` if that's missing. The framework copies this rule, cuts off
the version, and appends a `*`. So `7-Zip 25.01 (x64 edition)` becomes `7-Zip*`.

**For an EXE, `detect.displayName` stays empty.** There's no reliable source for it, so you have
to fill it in yourself. Step 3.3 explains how.

**A ZIP archive containing the installer** works either way: if it contains exactly one `.msi`,
`.exe`, or `.msu`, that file is extracted and saved as above. If there are several, creating the
package stops and lists them all. Extract the archive by hand and choose the file you want. More
on this in section 4 under *The installer is inside a ZIP archive*.

**A driver package (.inf files)** is created the same way: choose *Diese Datei verwenden* and
pick the `.inf`. Not just that one file is taken but the whole folder it's in, including the
catalogue and subfolders; the `.inf` keeps its name. Version, manufacturer, and devices are read
from the `.inf`. Details in [docs/inf-treiberpakete.md](inf-treiberpakete.md) (German).

**If the file isn't an installer at all but an archive that only unpacks itself** (vendors like
to ship drivers as a ‘WinZip Self-Extractor’), the log tells you what's inside and what to do
next, for example ‘darin steckt ein Treiberpaket: …/bsp970v.inf (Klasse Printer, Version
1.3.0.0)’ (it contains a driver package). Extract it and create the product again from the
contents.

**Addresses that don't reveal the file** still work. There are three cases:

| Address | What happens |
|---|---|
| ends in `.msi` / `.exe` | used directly |
| download page with an embedded address, e.g. `adoptium.net/de/download?link=…` | the address from the parameter is used, because the page itself only returns HTML |
| nothing in the path gives it away, e.g. `api.adoptium.net/v3/installer/latest/21/…` | the server is asked; it gives the file name in the `Content-Disposition` header |

The third case is the most interesting, because addresses like that **contain no version
number** and so stay valid from one release to the next. For Adoptium, for example:

```
https://api.adoptium.net/v3/installer/latest/21/ga/windows/x64/jre/hotspot/normal/eclipse
```

Where a vendor offers something like this, always prefer it to an address with a version number
in it. *Von URL laden* (download from URL) will then still work at the next update.

The generator deliberately doesn't keep two things quiet. If the address contains a version
number (as GitHub release links do), it'll be dead with the vendor's next release. That's noted
as a warning in the generated file, and the *URL* column in the product list shows an orange
‘!’. The fix is *Produkt → Download-Adresse einrichten …* (set up download address); see
*Download addresses that don't go out of date* in section 4. And if the file's version
information is unusable (a self-extracting installer, see 3.4), a TODO is left in place instead
of the value being taken over silently.

The following sections describe the same process by hand. That helps you understand what the
generator has produced, and it's essential for everything the generator can't know.

### 3.1 Creating the product folder

```bash
mkdir products\notepadplusplus\files
```

(`products/` is your own clone, see 2.6; `mkdir` also creates the folder if it doesn't exist yet.)

The folder name is the opsi product ID: lower-case letters, digits, and hyphens only.

### 3.2 Adding the installer file

Download the file and put it in `products/notepadplusplus/files/`.

**Important: remove the version from the file name.** `npp.8.6.9.Installer.x64.exe` becomes
`npp-x64.exe`. The name in the repository then stays the same across all versions; the version
comes from the file itself, not from its name.

The exception is a **driver package**: the `.inf` keeps its name, and the whole folder comes
into `files/` with it. Windows keeps the package in the driver store under the `.inf`'s name, and
that's how the client recognizes it.

The original name isn't lost completely. Anything that comes in through `[source] url` or
`newproduct.py` is recorded in `probe.json`. If the file itself doesn't provide a usable version,
that name is the last clue (see the section on self-extracting installers below). If you put the
file in place by hand and rename it yourself, that clue doesn't exist.

### 3.3 Writing product.toml

The easiest way is to copy an existing one: `products/7zip/product.toml` for an MSI,
`products/filezilla/product.toml` for an EXE (NSIS, like the Notepad++ installer). Then adapt
it:

```toml
[product]
id           = "notepadplusplus"    # must match the folder name
name         = "Notepad++"
description  = "Text editor"
advice       = "Machine-wide installation for all users."
min_os_build = "19045"

[package]
version = 1

[source]
installer = "files/npp-x64.exe"
type      = "nsis"                  # see below
version   = ""                      # empty = read from the file

[detect]
displayName = "Notepad++*"          # see below
exePath     = "%ProgramFiles64Dir%\\Notepad++\\notepad++.exe"

[install]
exitCodesOk       = [0, 3010, 1641]
blockingProcesses = ["notepad++.exe"]
minSpaceMB        = 300

[cleanup]
paths = ["%ProgramFiles64Dir%\\Notepad++"]
```

You really need to find out two fields; everything else is copying.

**`detect.displayName`**: the name the application shows under *Apps & features*, or its
`DisplayName` under `HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\...`. Install the
application once by hand on a test VM and have a look. A `*` at the end means ‘starts with’.
That's nearly always the right choice, because vendors put the version or other details into the
name (`Notepad++ (64-bit x64)`).

If an application leaves **no** uninstall entry at all (Defender updates, for example), there's
`detect.versionCommand` instead: a PowerShell one-liner that prints the installed version (see
the reference in 11.1). A package with no way of detecting the product can still be built, but
it ends up `failed` on every client. The window after analysing reports this as an error.

**`source.type`**: the full list is in 11.1. If you don't know it, enter anything and run step
3.4. `probe.py` recognizes the type from the file and tells you if it doesn't match.

**`product.icon`** (optional): an image shown in the opsi window during installation, so you
can see on the client what's being installed:

```toml
[product]
icon = "icon.png"
```

The file goes next to `product.toml` in the product folder. Without an entry, no image is shown.

**It's easier through the confirmation window.** On its *Produkt* (product) tab there's an
*Auswählen …* (choose) button. When you apply, it copies the file into the product folder and
fills in the name; there's nothing to move by hand.

#### Why 160 × 160

opsi requires exactly this size:

> ‘The images must be as BMP, JPG or PNG files in the format 160 x 160 pixels.’
> – [opsi documentation 4.3](https://docs.opsi.org/opsi-docs-de/4.3/clients/windows-client/softwareintegration.html)

It has **nothing to do with screen resolution**. The image ends up in the opsi notifier, whose
skin has a fixed space of exactly this size, on a 4K screen just as on an old one. opsi-script
doesn't scale it.

So that you can still use a 512 × 512 original, **the panel scales the image down itself when you
apply**:

| Your image | What happens |
|---|---|
| PNG, 160 × 160 | taken over unchanged |
| PNG, square, larger | scaled down to 160 × 160; the preview already shows the result |
| PNG, smaller than 160 | left unchanged, with a note; enlarged, it would look blocky |
| PNG, not square | left unchanged, with a note. Whether and how to crop it is up to you |
| BMP or JPG | left unchanged. tkinter can't load these formats, so there's no preview, only the dimensions |
| awkward side length (161, 337 …) | left unchanged, with a note; the intermediate step would get out of hand |

The scaling uses **point sampling, not smooth resampling**. That's all you can get without a
third-party library, and the project deliberately does without one. With a logo made of flat
areas you won't notice; for fine detail, an image editor will give you a better 160 × 160 PNG.
The caption in the window says so too.

If you maintain `product.toml` by hand, you'll get a warning in the findings if the size is
wrong, but the package is still built.

> Not to be confused with `post.icon_name`: that's the **desktop shortcut** on the client,
> something else entirely.

> **Backslashes must be doubled in TOML**: `%ProgramFiles64Dir%\\Notepad++`. A single
> backslash is the most common beginner's mistake; the error message points it out explicitly.

### 3.4 Analysing

<img src="images/analyse.png" alt="Analysis window" width="800">

In the panel, select the product and press *Analysieren* (analyse), or run:

```bash
python bin\win\probe.py notepadplusplus
```

This writes `products/notepadplusplus/probe.json` with the version and, for an MSI, the
ProductCode and the list of features.

**A window with the details that were read then opens.** The fields are spread over ten tabs that
largely follow the sections of `product.toml`, so you'll find a field where it sits in the file.
Where the label alone doesn't tell you what goes in, hover over it: the *Installertyp*
(installer type) explains what each type means, and the download fields each show an example.

**Without a new analysis**, *Paket bearbeiten* (edit package) opens the same window (titled
‘Bearbeiten: …’ instead of ‘Analyse: …’), filled from `product.toml` and the existing
`probe.json`. The installer file isn't read and `probe.json` isn't rewritten. This is how you
change an existing package, such as its advice text, priority, desktop shortcut, or exit codes.
You don't get findings about a changed installer this way, but all the other checks run as
usual.

| Tab | Fields |
|---|---|
| Produkt (product) | display name, description, advice (multi-line), image in the installation window, installer type, version, package version, priority (−100 to 100), licence required, minimum Windows build |
| Herkunft (source) | where the file comes from: *Download-Adresse (fest)* (fixed download address), *Seite* (page), *Ausdruck* (expression), *Auswahl bei mehreren Treffern* (choice if there are several matches), and *Datei im ZIP-Archiv* (file in ZIP archive) (`url`, `urlPage`, `urlRegex`, `urlPick`, `urlUnpack`; only for types with an installer file); where the vendor version comes from: the five fields of the version check (`checkUrl`, `checkJson`, `checkXml`, `checkRegex`, `checkReplace`). An invalid expression in `urlRegex` is rejected here already |
| Erkennung (detection) | detection pattern, program file, *MSI-ProductCode* (`msi`, `advancedmsi`), detection method, version command, *Ziel-Buildnummer* (target build number), *KB-Nummer* (KB number) and *CBS-Paketidentität* (CBS package identity) (`msu` only) |
| Installeraufruf (installer call) | *Installationsbefehl* (install command) (`generic` only), *MSI-Eigenschaften* (MSI properties) (`msi`, `advancedmsi` only), *Transform-Datei* (transform file) (`msi` only), *Setup-Typ* (setup type) (`inno` only), *Features* (`msi`, `advancedmsi`, `inno`), *Aufgaben* (tasks) (`inno` only), *zusätzliche Argumente* (additional arguments) and *Argumente aus Properties* (arguments from properties) (every type with an installer call except `generic`), *Umgebungsvariablen* (environment variables); underneath, the **preview of the call** |
| Properties | table of the product's own properties (`[[property]]`) |
| Installation | programs that block the installation; programs that block the automatic restart; free space needed; successful exit codes; install over the old version when updating |
| Vorbereitung (preparation) | tables `[[pre.registry]]` and `[[pre.command]]` |
| Nach der Installation (after installation) | services and scheduled tasks to disable, desktop shortcut (name, target, working folder), target for `payload/`, table `[[payload]]` |
| Nachbereitung (follow-up) | tables `[[post.registry]]` and `[[post.command]]` |
| Deinstallation (uninstallation) | can be uninstalled, reason, custom uninstall command, leftovers to clean up (paths and registry) |

**The blocks** (`[[pre.registry]]`, `[[pre.command]]`, `[[post.registry]]`, `[[post.command]]`,
`[[payload]]`, `[[property]]`) appear as tables on their tabs, one row per block, with
*Hinzufügen* (add), *Bearbeiten* (edit, or double-click), *Entfernen* (remove), *Nach oben*
(move up), and *Nach unten* (move down). You edit a block in a window of its own. *OK* checks it
straight away against the same rules as the build and keeps the window open if there's an
error. The fields are the ones described in section 11.1:

* **Registry:** key, name (empty = default value), type, value (for `multistring`, one entry per
  line), 64/32-bit view, remove or keep on uninstall.
* **PowerShell commands:** name for the log, the command itself (multi-line), `fail`/`warn` on
  error, and additionally `success`/`always` for `[[post.command]]`.
* **payload:** subfolder of `payload/` and target. This can't be combined with *Ziel für
  payload/* (target for payload/, `post.payload_target`); the window tells you when you apply.
* **Properties:** name, type, description, selectable values (one per line), default, multiple
  selection, free input, required. When you apply, it also checks that every property used in
  *Argumente aus Properties* still exists.

Changes are written **block by block**: unchanged blocks stay exactly as they were, character for
character, and in a changed block only the affected lines change. Comments at the ends of lines
and the order of the entries are kept. A removed block takes the comment directly above it with
it. After moving blocks, all blocks of that kind sit where the first one used to be. Before the
file is written, the panel reads the result back as a test. If something's wrong, `product.toml`
is left unchanged and the log says `NICHT uebernommen` (not applied).

`[property_defaults]` and non-standard dependencies can only be maintained in the file itself
(see *Setzt voraus*, ‘requires’).

Fields in *italics* only appear for the matching installer type, and they do so straight away
when you change the type in the window. The *Installeraufruf* tab is missing entirely for
`files`, because no installer is called.

Some fields are more than plain text boxes:

* **Lists** (processes, cleanup paths) are entered separated by commas: `OUTLOOK, WINWORD`.
  `product.toml` then contains `["OUTLOOK", "WINWORD"]`. Registry leftovers go one per line,
  because a key may contain a comma.
* **Successful exit codes** also take commas: `0, 3010`. Leaving the field empty removes the
  entry, and the default `0, 3010, 1641` applies.
* **Advice** is multi-line. A multi-line value is replaced as a whole in the file, as `"""…"""`;
  a comment at the end of that value is lost.
* **MSI properties**, on the other hand, go **one per line**, because a value may itself contain a
  comma: `INSTALLDIR="C:\Programme\A,B"`.
* **Features** are a selection list taken from the file, with a search box; a click selects or
  deselects. If nothing is selected, the installer installs its default set. If the file doesn't
  list any features, it's a comma-separated text box.
* **For Inno Setup**, the tab offers the same choices as the installer's own interface, read from
  the installer itself (see below):
  * **Setup-Typ** (setup type): the choice the setup itself offers. **Each setup defines its
    own** types, components, and tasks. The framework doesn't know any of them in advance; it
    reads them from the file afresh at every *Analysieren*. A type is a predefined selection of
    components.
  * **Features** are the components, and **Aufgaben** (tasks) are the tasks (desktop icon,
    context menu, PATH …), both shown as **tick boxes**.
  * Next to the features there's **Wie der Setup-Typ** (as the setup type): when it's ticked,
    the tick boxes show what the chosen type installs, and nothing is entered. For the tasks the
    switch is called **Vorgabe des Installers** (installer default). If you untick it, the tick
    boxes are pre-filled and you only change what should be different. That's the setup's
    ‘custom installation’.
  * Components marked `fixed` are ticked and locked. Entries the setup doesn't offer at all on
    Windows 11 (`MinVersion`/`OnlyBelowVersion`) are shown with a note. A task whose component
    has been deselected gets a ⚠.
  * **Tasks with no ticks at all** means *explicitly none*. That's not the same as *Vorgabe des
    Installers*.
* **Numbers** (free space) must be whole numbers. Anything else is rejected when you apply; the
  window stays open and gives the reason.
* **The image** has an *Auswählen …* (choose) button with a preview underneath. The preview
  doesn't show your original but **the result**, i.e. what arrives on the client.
* ***Lässt sich deinstallieren*** (can be uninstalled) and ***Beim Aktualisieren
  überinstallieren*** (install over when updating) each have three states:
  `(Vorgabe des Installertyps)` (installer type's default), `ja` (yes), and `nein` (no). The
  first means ‘nothing entered’, so the type decides.

The last two sound similar but mean different things:

| | Question | When `nein` or `ja` |
|---|---|---|
| *Lässt sich deinstallieren* | Can the **uninstall** action achieve anything at all? | `nein` for Windows updates and firmware; there, the type already says so |
| *Beim Aktualisieren überinstallieren* | Does the previous version have to go first when **updating**? | `ja` if the installer handles that itself |

Anything that can't be removed is necessarily installed over, but not the other way round.
Microsoft Edge is the textbook case: it changes its ProductCode with every release, so the
framework would uninstall it before every update. That's pointless, because the MSI brings the
client up to date by itself. But you certainly *can* uninstall Edge, and the `msiexec /x` call
for that should stay. So set `overinstall = true` and leave `possible` alone.

Setting both to `nein` is a contradiction: the old version is supposed to be removed first, but
there's no way to do it. The window reports this before it closes; otherwise the build stops.

**How the installer is called** is set for every type except `generic` by the fields on the
*Installeraufruf* tab. They take effect at different times:

| Field | When | What it turns into |
|---|---|---|
| MSI properties (`install.msiProperties`) | at build time, fixed in the package | `ALLUSERS=1 REBOOT=ReallySuppress` after the fixed switches |
| Features (`install.addLocal`) | on the client | default of the `features` property, which becomes `ADDLOCAL=…` (MSI) or `/COMPONENTS="…"` (Inno). Can be changed per client in configed without rebuilding |
| Setup type (`install.setupType`, Inno only) | on the client | default of the `setup_type` property, which becomes `/TYPE=client`. If features are also selected, they take precedence; Inno then switches to the custom type itself |
| Tasks (`install.tasks`, Inno only) | on the client | default of the `tasks` property. Not entered: nothing is appended. A selection: `/TASKS="desktopicon"`. An empty selection: `/MERGETASKS="!desktopicon,!quicklaunchicon"`, i.e. explicitly none |
| Additional arguments (`install.args`) | on the client | appended at the end, unchanged |
| Arguments from properties (`install.property_args`) | on the client | one unit per line with `{property:name}`; the value comes from a property of the product's own, see below |
| Environment variables (`install.environment`) | on the client | one line per variable, `NAME=value`. The installer then runs through `cmd.exe`, see below |

**Environment variables for the installer.** Some installers read settings from the environment
rather than from parameters. A `[[pre.command]]` can't set them: it runs in a PowerShell process
of its own, and a variable set there disappears with it. A system-wide variable doesn't reach the
installer either, because according to the opsi-script manual (`UpdateEnvironment`), WinBatch
calls still inherit the old environment. So in this case the framework starts the installer like
this:

```
"%System%\cmd.exe" /D /S /C "set "FOO=bar" && "%ScriptPath%\files\setup.exe" /S"
```

* The variables apply **only to this call** and to the processes the installer starts, not to
  the system and not after the installation.
* `/D` prevents AutoRun commands from the registry, and `/S` removes only the outermost pair of
  quotation marks (see Microsoft's reference for `cmd`). The exit code is the installer's.
* **Not for `msi`, `advancedmsi`, and `msu`.** Windows Installer runs the installation in its
  service, not in the process that was called, so variables never arrive there; settings belong
  in `msiProperties`. For DISM it isn't documented whether they arrive. For these types the field
  is hidden, and the build stops with an explanation.
* `%NAME%` in the value: opsi-script replaces its own constants (`%ScriptPath%` …), and
  `cmd.exe` replaces all others (`%ProgramData%`). This then also applies to `%…%` in the rest of
  the call.
* Rejected are: names containing anything other than letters, digits, and `_`; two names that
  differ only in case; empty values; `"` in the value; and anything of the form `$Name$`.
  `cmd.exe` handles at most 8,191 characters. The build checks this, and the client checks the
  finished line again and reports `failed` if it's too long.

**Your own properties in the installer call.** Some software needs details per client at
installation time; the Zabbix agent, for example, needs the server's address. For this, the
product gets properties of its own that you can fill in per client or group in configed, and
`install.property_args` says how their values get into the call:

```toml
[[property]]
type        = "unicode"
name        = "zabbix_server"
description = "IP address of the Zabbix server"
default     = "192.168.199.13"
editable    = true
required    = true        # empty -> the package stops before anything is changed

[[property]]
type        = "unicode"
name        = "zabbix_sourceip"
description = "Source IP if the client has several addresses (empty = leave out)"
default     = ""
editable    = true

[install]
property_args = [
    'SERVER="{property:zabbix_server}"',
    'SOURCEIP="{property:zabbix_sourceip}"',
]
```

With `zabbix_sourceip` empty, this turns into
`msiexec /i "…" /qn … ALLUSERS=1 REBOOT=ReallySuppress SERVER="192.168.199.13"` on the client.

* **Each list entry is one unit.** If a property in it is empty, the whole entry is dropped,
  parameter name and all, and the log says `Property … ist leer - Argument entfaellt` (property
  is empty, argument dropped). So you decide what belongs together, even for installers that
  expect the parameter and value separately: `'-server "{property:zabbix_server}"'` is also
  **one** entry. If an argument should be passed even when it's empty, put it in `install.args`.
* **`required = true`**: if the property is empty, the package reports `failed`. This is checked
  as soon as it's clear that an installation will happen, and before any previous version is
  removed.
* **Order:** the entries come directly after `install.args`. Installers that need a value at a
  particular point in the middle of the call, such as InstallShield inside `/v"…"`, aren't
  covered by this.
* **Values:** spaces at the start and end are removed. A `"` in the value would break the call,
  and the package then reports `failed`. If a value contains spaces, put quotation marks round
  the placeholder, as above.
* **No passwords:** the value appears in plain text in the log (the line `Aufruf      :`) and in
  configed.
* `{property:…}` **only** works in `install.property_args`. In `args`, `msiProperties`,
  `command`, or `environment` the build stops, and the same goes for `$name$` in `install.args`:
  opsi-script doesn't replace it on the client, so it would reach the installer literally.
* This only works for types whose call the framework appends to, so not for `generic` and
  `files`. The property must be `type = "unicode"` without `multivalue`.
* The preview in the window shows `SERVER="<zabbix_server>"`, because the value isn't known until
  it reaches the client. You edit the `[[property]]` blocks themselves on the *Properties* tab.

**Where the Inno names come from:** *Analysieren* reads them straight from the setup, because the
`[Types]`, `[Components]`, and `[Tasks]` sections are stored inside it in compressed form. Inno
Setup 6.0 and later (Unicode) are supported, tested with 6.1 and 6.4. You don't need a tool like
`innounp` or a trial run with `/SAVEINF`. If a setup can't be read, the selection stays empty and
the reason is given in `probe.json` (`inno_note`) and in the findings. In that case, enter the
names by hand.

**When there's a new version**, *Analysieren* compares it with the previous state: setup types,
features, and tasks that have been dropped or added are listed in the findings. If
`product.toml` contains a selection of your own, the finding also tells you that anything new
is missing from it, because otherwise it would quietly not be installed. An option that has been
dropped but is still entered is an error, and the build stops.

Two more findings belong here. **`/COMPONENTS` only works if the setup has a `custom` type.**
Otherwise it installs its default set, and the window tells you so. And **if the setup has
program code of its own** (`[Code]`), the window points that out too: `/SUPPRESSMSGBOXES`
doesn't necessarily suppress messages from there. If an Inno installation hangs on the client,
that's the first suspect.

Underneath, the tab shows **the finished line** as it will arrive on the client, and updates it
with every change you make. For an MSI, for example:

```
msiexec /i "%ScriptPath%\files\setup.msi" /qn /norestart /l*v "%opsiLogDir%\app.installer.log" ALLUSERS=1 ADDLOCAL=Main
```

If a switch appears twice, it tells you. If the call can't be put together at all, it shows the
reason the build would stop with.

When you apply, the following are rejected:

* an MSI property with lower-case letters in its name. msiexec only accepts public properties
  from the command line, and those are in upper case; `allusers=1` would be **silently
  ignored**;
* a value containing spaces without double quotation marks, because msiexec would only read the
  part up to the first space;
* `ADDLOCAL` or `TRANSFORMS` among the properties. Use the *Features* field or
  `[source] transform` for those;
* arguments with both single **and** double quotation marks, because opsi-script can't
  represent them.

A value that has no effect with the type entered, such as `msiProperties` for an NSIS installer,
shows up as a warning in the comparison.

*Übernehmen und weiter* (apply and continue) writes changes back to `product.toml`; comments and
column alignment are kept. If you don't change anything, you're only confirming, and nothing is
written.

For a product that already exists, the current value from `product.toml` is shown on the left
and the value that will be used for the build on the right. Differences are highlighted in
orange.

Below that are the **findings** (*Befunde*). The interesting ones aren't version jumps but
changes that have consequences:

| Finding | Meaning |
|---|---|
| Installer type changed | the vendor has swapped the installer; adjust `source.type`, or the silent installation will fail |
| Features dropped | `install.addLocal` points to nothing; **the build stops** |
| MSI ProductCode changed, UpgradeCode the same | a normal version jump. Windows can't update in place; the package removes the previous version itself, on the client in the same run. Nothing to do by hand |
| ProductCode **and** UpgradeCode changed | the vendor has changed the product's identity; check `detect.displayName` |
| Detection pattern doesn't match | `detect.displayName` no longer finds the entry; the package reports an error after installing |
| No detection method given | no pattern, no version command, and no program file; **the package would end up `failed` on every client** |
| `install.command` missing for `generic` | without the call there's nothing to build; **the build stops** |
| Version unusable | self-extracting wrapper, see below |
| The file is newer than the product version | `[source] version` is fixed, but the vendor has moved on; the *Version* field is pre-filled with the vendor version, see below |
| The file isn't an installer but a ZIP archive with an extractor | it only unpacks itself. The finding says what's inside (driver package, MSI, setup) and what to do next |
| Driver package catalogue file missing | only the `.inf` is in `files/`, not its folder; without the catalogue, Windows won't accept the driver silently |

*Dieses Produkt überspringen* (skip this product) only discards this one product; if several are
selected, it carries on with the next. The close button does the same. In the final message,
these products are listed separately as *übersprungen* (skipped), not as technical errors. In
this run they're not uploaded, built, deployed, fetched, or cleaned up, and their package version
isn't increased either. Product data already saved, an MSU that was applied earlier, and the
analysis that was written are all kept. If you want to carry on without changes, choose
*Übernehmen und weiter* anyway. Technical errors when opening the window still count as errors,
not as a deliberate skip.

Without a user interface (`--cli`), no window appears, because nothing there may wait for input.
The same findings still go into the log, though, and the serious cases stop the build anyway.

**The special case of self-extracting installers.** Some EXE installers are just a wrapper round
the actual setup. The Firefox installer, for example, is a self-extracting 7-Zip archive. Its
file metadata then gives the version of *the wrapper*: Firefox 140 claims to be `18.05`, because
that's the version of the 7-Zip SFX.

`probe.py` recognizes this from the `InternalName`, and **the build stops** until you do
something about it. That's deliberate, because a wrong package version would be worse than none.
The product would be installed once and from then on skipped for ever as ‘bereits neuer
installiert’ (a newer version is already installed). Later updates would never reach the
clients.

The fix: enter the real version in `product.toml`.

```toml
[source]
version = "140.14.0"
```

Where do you get it? **The tool suggests it.** In the repository, the file has the same name for
every version, but at the vendor's end the name nearly always includes the version, and the
download address is still in `product.toml`. For redirect addresses such as
`download.mozilla.org/?product=…`, `fetch.py` remembers the name the server delivered the file
under (`vendor_filename` in `probe.json`).

In the window after *Analysieren*, the **Version** field is then already filled in, and the
finding says where the value came from. You still need to check it, because it's only a guess
based on a name. If the name doesn't help (`7z2603-x64.msi` writes 26.03 without a dot, and
`vc_redist.x64.exe` has no version at all), the field stays empty and you enter the version by
hand.

What ultimately counts is the `DisplayVersion` in the client's registry. If your value doesn't
match it, the package writes the correct value to the log after the first test installation:

```
ofw: Abhilfe: in products/firefox/product.toml unter [source] version
     genau diesen Wert eintragen: 140.14.0
```

(Fix: enter exactly this value under `[source] version` in `products/firefox/product.toml`.)

**A version entered by hand doesn't keep up.** That's the price of this fix, and it falls due at
the next update: *Von URL laden* fetches the new file, but `[source] version` still contains the
old number. A real case was WebView2: the file reports `1.3.271.7` (the version of its own
installer), `153.0.4234.48` was entered, and version 154 had already been downloaded. Left like
that, the client would install 154 while the package claimed 153. At the update after next, the
client would then consider its own version newer than the package and skip it.

That's why, in this case, *Analysieren* (and *Paket bearbeiten* too) suggests the **vendor
version from the last version check**. The *Version* field is pre-filled with it, and a finding
explains why. The suggestion appears when the vendor is ahead of the value entered **and** the
file probably already contains that version: either because it was newly downloaded in this
run, or because, after the last check, it came from an address that always delivers the latest
release (*URL* column: ✓ or ↻). It doesn't appear for a fixed address with a version number,
because that's exactly what delivers the old file. As always, nothing is written until you
apply; the package version then starts again at 1.

So the order is: first *Versionen prüfen* (check versions), then *Von URL laden*.

**If `probe.py` doesn't recognize the type**, it tells you itself what's going on if the file is
an archive: a ZIP with an extractor in front of it (vendors like to ship drivers as a ‘WinZip
Self-Extractor’) isn't an installer, and the finding says what's inside. In all other cases it
helps to look inside the file. 7-Zip can list an installer's contents without running it:

```bash
"C:\Program Files\7-Zip\7z.exe" l products\<id>\files\<file>.exe
```

That shows what's inside, for a self-extractor perhaps an MSI, a `setup.exe`, and possibly some
prerequisites. The right type usually follows straight from that.

### 3.5 Building

In the panel, choose *Alles ausführen* (run everything). This runs *Von URL laden* →
*Analysieren* → *Hochladen* (upload) → *Paket bauen* (build package) → *Paket abholen* (fetch
package). The finished package is then in `dist/`.

The tool sync happens when the runner first accesses a server target in this session, not when
the panel window is opened. It only compares `bin/`, `common/`, `conf/framework.toml`, and an existing
`conf/framework.local.toml`; products are not transferred by this step.

Before replacing `build/<id>/`, `generate.py` completes the package in a temporary staging
directory. The old build is kept as a backup until the staged directory can be exchanged.
Package or input errors leave the previous build unchanged. If the exchange itself fails, the
old build is restored when possible; otherwise the retained backup path is reported.

*Client → Dist-Ordner aufräumen …* checks the local `dist/` folder (or
`[local] dist_dir`) for all products. It keeps the newest product version and
package revision, and previews older `.opsi` files and their `.md5` and
`.zsync` companions before deletion. Unclear versions are left untouched.
The action does not change the server or depot.

To build only, without the panel, directly on the server:

```bash
./bin/build/opsi-build.sh notepadplusplus
```

### 3.6 Deploying

In the panel, choose *Auf Depot einspielen* (deploy to depot); the property policy `keep`
preserves the existing settings on the server. Or do everything in one go with *Alles ausführen
und einspielen* (run everything and deploy).

### 3.7 Testing on a test client

Set the product to `setup` for a test client, then look at the log:
`c:\opsi.org\log\instlog.txt`. It always ends with one of these three lines:

```
Ergebnis: erfolgreich (setup notepadplusplus 8.6.9)
Ergebnis: uebersprungen (Version 8.6.9 ist bereits installiert)
Ergebnis: FEHLGESCHLAGEN - <Grund>
```

(Result: successful / skipped, version already installed / FAILED – reason.)

---

## 4. Rolling out a new version

This is the everyday case, and it takes three steps:

1. Put the new file in `products/<id>/files/`, **under the same name as before**. Or use *Von URL
   laden* (download from URL) if the product has a download address (*URL* column). Run
   *Versionen prüfen* (check versions) first, so that the suggestions in the window are right as
   well.
2. *Analysieren* (analyse): this reads the new version and updates `probe.json`. The window that
   follows shows what has changed since the previous version (see 3.4). This is where you see
   straight away whether the vendor has switched installer type or renamed features.
3. *Alles ausführen* (run everything), with *Paketversion beim Hochladen erhöhen* (increase
   package version when uploading) ticked if the application version hasn't changed but the
   package has. The tick box changes `[package] version` in your **local** `product.toml` before
   uploading, so the change belongs in the repository too.

The order is always the same, whichever steps you choose: first everything on this machine
(download, analyse, increase the package version) for all products, then one upload, then
building, deploying, and fetching on the server. The tick box takes effect **when uploading**,
even if you only click *Hochladen* (upload). *Paket bauen* (build package) on its own doesn't
increase anything; it builds whatever was uploaded last. That way nothing is increased twice if
you upload first and build afterwards.

**Everything that's pending, in one click:** the *Ausstehendes ▾* (pending) menu button next to
*Alles ausführen* selects every product with a particular version difference and runs the right
steps, so you don't have to pick the rows one by one. The number in brackets says how many
products each entry affects:

| Entry | Takes products where | Steps |
|---|---|---|
| *Neue Herstellerversionen übernehmen* (take new vendor versions) | vendor ⯈ local | *Von URL laden* → *Analysieren* → *Hochladen* → *Paket bauen* → *Paket abholen* |
| *Lokale Änderungen bauen* (build local changes) | local ⯈, ✗, or ⛭ server | *Hochladen* → *Paket bauen* → *Paket abholen* |
| *Gebaute Pakete einspielen* (deploy built packages) | server ⯈ depot | *Auf Depot einspielen* |
| *Pakete nach dist/ abholen* (fetch packages to dist/) | server ⯈ or ✗ dist/ | *Paket abholen* |

A window first lists the products and the steps: *Starten* (start) runs them, *Nur auswählen*
(select only) just selects the rows so that you can apply any other step to them. Some
differences are deliberately left out, and the window lists them grouped by reason:

* a red ⯇ is never touched, because that would turn into a downgrade;
* a product that's missing from the depot (✗) isn't deployed for the first time, because that
  makes it visible to the clients, and that stays a decision for each product on its own;
* deploying and fetching only take a state that's actually **built** on the server; anything
  else needs *Lokale Änderungen bauen* first;
* taking a new vendor version only works where *Von URL laden* fetches the current file (*URL*
  column ✓ or ↻); with a fixed address containing a version number (! or ‼) it would fetch the
  old file again;
* building only takes products whose installer file is there and whose `probe.json` is current.

The three lower entries need the server status and are greyed out without it. The window for the
vendor versions says when they were last checked; if that was a while ago, run *Versionen prüfen*
first. After *Von URL laden*, the confirmation window opens for each product as usual; *Verwerfen*
(discard) only skips that one product. If the downloaded file has the same version as before, the
product is skipped without opening the window: then the version check and the download disagree.
Python 3.13 is an example: endoflife.date reported 3.13.18, but that release only exists as
source code, so there was no newer Windows installer to download. The log says where to look
(*Prüfadresse suchen …* or *Download-Adresse einrichten …*). The *Paketversion beim Hochladen
erhöhen* tick box doesn't apply to these entries, otherwise every product on the list would get
an extra package version; a new product version starts again at package version 1 anyway.

**One SSH connection per phase, however many products are selected:** one for uploading (the
archive or rsync, plus the manifest), one for *Paket bauen* and *Auf Depot einspielen* (deploy to
depot) for all products together, one for fetching, and one for cleaning up. `opsi-build.sh`
reports which products succeeded on the server in its last line
(`OFW-ERGEBNIS erfolgreich=… fehlgeschlagen=…`, i.e. succeeded/failed). With *bei Fehler ganz
abbrechen* (stop completely on error), it stops after the first product that fails, and the
remaining ones count as failed.

**The archive sync doesn't just unpack over the top.** This applies to the transfer as an archive
(`scp`) and to the tool sync on the first access to the server. The Python program that unpacks on the server
travels inside the archive, so you don't need to install anything there first. It checks the
complete gzip stream, the permitted paths, and the new tool manifest before it takes over any of
the prepared files.

- Every selected product source is **replaced completely**. Even files that only exist on the
  server inside that product folder are removed.
- Product folders that aren't selected stay unchanged, metadata and all. A full archive sync keeps
  products that only exist on the server and lists them in the log.
- Tools that have been dropped are only removed if they're listed in the previous valid manifest
  and their content still matches the SHA256 checksum recorded there. A second check of the
  backed-up file adds a further safeguard before deleting. Unknown tools are kept, and so are old
  tools that have been changed, with a warning. Without an old manifest, nothing is deleted; if
  the old manifest is damaged, the sync stops.
- Other files supplied from the repository are updated, but not simply deleted just because
  they're missing locally. So the sync isn't a complete mirror of the repository. Build output,
  package folders, logs, and the local configuration containing credentials are excluded from
  deletion.

Preparation and backup live under `.ofw-sync-*` in the repository on the server. **So allow for
extra free space for the new state and the old files being replaced.** If taking over fails, the
previous state is restored; the new tool manifest is written last of all. If restoring fails
too, the error message says `Sicherung behalten:` (backup kept) followed by the folder that was
kept. Don't delete it; restore the old state from it before the next sync.

The lock `.ofw-sync-lock` stops two archives from being unpacked at the same time. If a process
is aborted, the lock may be left behind. In that case, first make sure no sync is still running,
check the backups, and only then remove the orphaned lock deliberately. It's never released
automatically. Taking over the files isn't safe against a power cut across all files, and it
doesn't lock out rsync, manual writes, or a simultaneous deployment. So don't run writes like
these in parallel. Symlink targets and conflicts between files and folders are rejected before
taking over, not resolved by deleting anything. The rules for the rsync mirror haven't changed.

**Properties when deploying** corresponds to `opsi-package-manager -p` and affects the
**default values of the properties on the depot**, not the values you've given a client or group
in configed. Those are always kept.

| Choice | Effect |
|---|---|
| `keep` (default) | The defaults on the depot stay; only properties that are new get the ones from the package |
| `package` | The defaults from the package apply and overwrite the ones on the depot |

Important when defaults change: if you set a different `default` for one of your own properties
in `product.toml`, or change something under `[property_defaults]`, it **won't** reach a product
that's already been deployed if you use `keep`. Deploy once with `package` for that. The panel
doesn't offer `ask` (a prompt from `opsi-package-manager`), because over SSH there's no terminal
that could answer it. Directly on the server, use
`bash bin/build/opsi-build.sh --publish --properties ask <product>`.

The product version in opsi is taken from the file automatically. You don't have to enter a
version number anywhere.

If you forget step 2, the build stops and tells you exactly that:

```
FEHLER: probe.json passt nicht zur vorliegenden Installerdatei.
```

(Error: probe.json doesn't match the installer file present.)

### Finding out-of-date packages

That leaves the question that comes first: how do you know there *is* a new version? That's what
the **Version Hersteller** (vendor version) column and the *Versionen prüfen* button are for. For
every product, the button queries the address on record and enters what it finds there. The
symbol next to it compares that with your version; ⯈ means the vendor is ahead.

**This is set up per product** with three keys in `[source]`:

```toml
[source]
checkUrl   = "https://product-details.mozilla.org/1.0/firefox_versions.json"
checkJson  = "LATEST_FIREFOX_VERSION"
checkRegex = ""
```

`checkUrl` is **not** the download address: nothing is downloaded from it; it's queried for
information. `checkJson` reaches into the response using dot notation; a number stands for a
position in a list (`assets.0.name`, `0.version.semver`). `checkRegex` extracts what really is
the version from the result; group 1 counts. Firefox ESR shows what it's good for: Mozilla gives
`140.16.0esr` there, and `([0-9.]+)` turns it into `140.16.0`. For anything on GitHub, the
suggestion is `https://api.github.com/repos/<owner>/<repo>/releases/latest` with
`checkJson = "tag_name"` and `checkRegex = '^(?:[A-Za-z]+[._-]?)?(\d+(?:\.\d+)*)$'`. That
recognizes tags such as `v2.56.0`, `RELEASE.2.9.0`, `release-1.2.3`, and `26.03`. Tags with a
suffix (`v2.56.0.windows.2`, `1.2.3-rc1`, `jdk-21.0.5+11`) need an expression of their own. The
suggestion then reports that it doesn't match, instead of quietly shortening the number.

**When finding isn't enough:** some vendors put something in the *middle* of the number, and then
an expression on its own won't get you anywhere. That's what `checkReplace` is for. It's written
like the replacement in `re.sub`; `\1` and `\2` stand for the bracketed groups:

```toml
# Git for Windows reports "v2.55.0.windows.5" but installs "2.55.0.5" -
# with ".windows.1", though, it's simply "2.56.0". That's why the second
# group stays empty for 1.
checkJson    = "tag_name"
checkRegex   = "(\\d+(?:\\.\\d+)*)\\.windows\\.(?:1$|(\\d+))"
checkReplace = "\\1.\\2"

# Adoptium reports the semver "21.0.12+101.0.LTS"; the MSI says "21.0.12.101".
checkJson    = "0.version.semver"
checkRegex   = "([\\d.]+)\\+(\\d+)"
checkReplace = "\\1.\\2"
```

Without this, both would permanently show a ⯈ even though there's nothing to do. And a symbol
that's always lit soon stops being noticed.

A group that didn't match is inserted as empty. Any dots left over at the edges or doubled up as a
result are removed. So for `v2.56.0.windows.1`, `\1.\2` gives `2.56.0` and not `2.56.0.`. That's
how you express ‘the number is only appended sometimes’. With the Adoptium example, it's worth
checking at the next release whether the numbering scheme has stayed the same. Mappings like this
are down to the vendor's whims, not to any standard.

### Where to get the address

This is the real work. For it, there's the menu item *Produkt → Prüfadresse suchen …* (find
check address) with **three sources**. None of them knows everything, so you get all three:

| Button | What it does | Good for |
|---|---|---|
| **Evergreen** | searches [EUCPilots/evergreen-apps](https://github.com/EUCPilots/evergreen-apps), with around 570 manifests, one per application; `Get.Update.Uri` in it is the address, and `MatchVersion` the expression | the widely used business applications |
| **GitHub** | searches for the repository (sorted by stars) and builds the Releases API address from it. If `[source] url` already contains a `github.com` address, the repository is known without any request and is already filled in when the window opens | anything that publishes its releases on GitHub |
| **Chocolatey** | queries the package interface and shows the version it finds straight away; it also looks through the package's `update.ps1` to see whether it names an information source from the vendor itself | the rest, because Chocolatey covers practically everything there is for Windows |

Once you've chosen, *Adresse prüfen* (check address) fetches the response and offers the fields
that could be relevant, for JSON and for XML. So you don't have to guess the path.

All network requests in this window run in the background, including reading an Evergreen
manifest, checking the field you clicked, and the trial run after *Übernehmen* (apply). While a
request is running, the action buttons are locked, but you can still use the window. If you
change an input field, the pending response is no longer filled in, even if you restore the old
text. In that case, start the search or check again.

*Abbrechen* (cancel) and the close button close the window and discard any results that haven't
been applied. A running HTTP request isn't cut off abruptly; it carries on with its usual time
limits. Until its completion has been processed, the panel stays reserved for this job.
*Übernehmen*, on the other hand, saves the settings and closes the window. The trial run that
follows carries on in the background: success or failure appears in the log, and the product list
is updated. Closing the window doesn't undo settings that have already been saved.

One more source has no button, because it can't be searched, but it has helped twice already:
**[endoflife.date](https://endoflife.date)** lists the current releases of each version branch
for every product, as JSON and at a stable address. For LibreOffice (`/api/libreoffice.json`, the
first entry is the latest cycle) and for Python (`/api/python/3.14.json`, field `latest`), that's
the cleanest way. python.org does have an API, but it returns 268 releases in ascending order,
from which you can't pick ‘the latest 3.13’ with a path.

**Caveat for Python:** once a branch only receives security fixes, its releases come out as
source code only, without a Windows installer. endoflife.date reports them all the same (3.13.18
in November 2026), and *Von URL laden* then keeps fetching the previous installer. For such a
branch, query the Windows download page instead: `python3-13` uses
`checkUrl = "https://www.python.org/downloads/windows/"` with
`checkRegex = "python-(3)\\.(13)\\.(\\d+)-amd64\\.exe"`; the page lists the newest installer of
each branch first.

### Finding the rule from a known version

Some pages show the version, but none of the three sources has a ready-made address for them -
typically a vendor's download page. For that, *Prüfadresse suchen …* has a second way in that
needs no expression written by hand: **Seite durchsuchen** (search page).

1. Put the page in `checkUrl` (for example the vendor's download page).
2. *Beispiel* (example) holds a version that is visible on that page. It is pre-filled with the
   version of the file in the package (`probe.json`) or, if there is none, with the last version
   the vendor reported. If the page already shows a newer one, enter that: then exactly the spot
   where the current version appears is found. At least two numbers are needed (`3.72.0`); a lone
   `131` appears on every page in a hundred places.
3. *Seite durchsuchen* reads the page and what belongs to it, and looks for the version in all of
   it. Every hit becomes a rule, and every rule is tried at once with the same code that
   *Versionen prüfen* uses. The list only contains rules that really yielded the example version
   or a newer one - nothing is guessed.
4. Click a line. All fields are filled in, including the empty ones, so that no expression from an
   earlier attempt is left behind. The text underneath says what the rule yields now and where it
   was found. Compare that with what the page shows in a browser, then *Übernehmen*.

What the signs in front of each line mean:

| Sign | Meaning |
|---|---|
| `=` | the rule yields the same version as the example (trailing zeros don't count: `11.1.2` equals `11.1.2.0`) |
| `~` | the same version, but the vendor names one part less than the file (`7.4.14` for `7.4.14.2400`) |
| `>` | a newer version than the example. Either an update is due, or the example is outdated and the page lists old and new side by side |
| `(!)` | the address looks like a file that is renamed with every release (`app.3f2a1c9e.js`); the rule then holds only until the page is rebuilt |

If the page shows old and new side by side, an expression that hits only the old line is *not*
offered: it would report that one version for ever. The rule reads the newest one
(`checkPick = highest`), and a note says so.

**Following a branch.** If you track a branch (Python 3.13, not Python as such), `highest` over
the whole page gives 3.16. So for every `highest` proposal that leads out of the example's branch,
the search adds a variant that stays in it: the first numbers of the example are fixed
(`(3\.13(?:\.\d+)+)` instead of the free group), and the line is marked `[Zweig 3.13]`. It
stands *before* the proposal it was made from, is checked like any other, and appears only if the
example has at least three numbers and the variant yields at least the example. A list may
name versions for which there is no installer (yet); after *Übernehmen*, the *URL* column
shows `≠` if version and download drift apart.

**An example that is only a branch.** `3.13` equals `3.13.0` (trailing zeros don't count), so
a page that lists 3.13.0 would be matched at its oldest entry. If the page names three or more
versions that begin with the example, a note says so and suggests a full version.

**Proposals tied to a list position.** A rule like `checkJson 177.name` reads the 178th entry
of a list and reports that one version for ever, however `=` it looks. Such lines carry `(!)`, a
warning, and are sorted *behind* all others. The position `0` of a list (the first entry) is not
treated that way.

**What is read.** The page itself (including JSON embedded in it), frames and registered feeds
(RSS, Atom, JSON), the scripts of the page, and the data addresses named in the page and in the
scripts (`.json`, `.xml`, `/api/…`, `?version=…`). A page that loads its data with JavaScript
usually names the address of that data in a script, and then it is found. Plain links aren't
followed, and a page that is already JSON or XML loads nothing further. Limits: 24 requests and 90
seconds in all, a script up to 4 MB, a page up to 8 MB. An address in a private network is
requested only if the page itself lives there - and that includes a name that points to one
(`intern.other.example` resolving to 192.168.0.5): the name is looked up first, once per name, and
refused if any of its addresses isn't public. A name that can't be looked up here (a proxy
resolves it) isn't refused. A response larger than 1 MB isn't offered even if
the version is in it, because *Versionen prüfen* wouldn't read it either; a note says so.

**How a rule is built.**

* *JSON and XML:* the path to the value. If there is noise around the value (`v3.72.0`), an
  expression is added; if the version is written differently (`3_72_0`, `21.0.13+9`), so is a
  `checkReplace` that assembles it. If the same version appears under several systems, the paths
  that name Windows come first and those for other systems last.
* *Lists:* where an entry can be recognised by a feature, the path is written with it
  (`Releases[Platform=Windows]`) and, as a second line, with its position (`Releases.0`). Which of
  the two is meant only you know: ‘the entry for Windows’ is a feature, ‘the newest release’ is a
  position. If a list of versions is being read (a directory listing, a changelog), the rule gets
  `checkPick = highest`.
* *Text and HTML:* an expression with an anchor to the left of the version. The anchor grows until
  it contains a word that means something (`Download FileZilla Client `, `class="versionname"`).
  Bare markup such as `<strong>` isn't accepted: tomorrow it would match some other bold number.

**Limits.**

* No JavaScript is executed. A page that assembles the address of its data only at run time, or
  decrypts its content in the browser, yields nothing; the dialog then says so.
* If the file writes its version differently from the vendor (Python: file `3.13.17150`, page
  `3.13.17`), nothing is found. Enter the page's version as the example, and let `checkReplace`
  do the conversion by hand.
* Measured read-only on the 25 products of this repository that have a `checkUrl`: for 23, the
  search finds a rule that yields exactly the version of the existing one. The other two are the
  Python products from the previous point.

All requests of the search run in the background. Closing the window stops it from starting
further requests; the one already running finishes. Changing *Beispiel* or any other field makes a
pending result obsolete, as everywhere else in this window.

**Apply.** *Übernehmen* writes the fields and then runs a trial check. Two things are
new there. If the product reads its download address with `urlRegex` from the answer of
`checkUrl` (`urlPage` empty) and you switch `checkUrl` to another answer, the old page is
kept as `urlPage` - otherwise `urlRegex` would stand in front of a page it was never written
for ("urlRegex matches nothing"). The log says so. And the trial check compares the result with
what is there: a rule that reports *less* than the local version, or a download address that
cannot be determined, appears as an `ACHTUNG` line in the log.

**Check address (the field list).** *Adresse prüfen* offers the fields of the answer. From a long
list (more than six entries) it shows the first two and the last two entries, not just the first
three: python.org lists 505 releases in ascending order, and the first three are Python 2. A note
points to *Seite durchsuchen* then.

On the command line: `python bin\win\versionsearch.py <address> <version>` or
`python bin\win\versionsearch.py <product-id> [version]`.

### Picking the right entry from a list

Responses often contain several variants of the same thing, and then the position is the wrong
thing to go by. Square brackets select by content instead: by fields in JSON and by attributes in
XML:

```toml
# Microsoft lumps all platforms together under one Edge channel,
# and the first entry there is Linux.
checkUrl  = "https://edgeupdates.microsoft.com/api/products?view=enterprise"
checkJson = "[Product=Stable].Releases[Platform=Windows,Architecture=x64].ProductVersion"

# In XML, the same brackets access attributes.
checkXml  = "bundle[id=Editor.x64]/update@version"
```

Several conditions are joined with commas. Values are compared as text, ignoring case, and the
first match is taken. If nothing matches, the error message lists the values that actually occur
there.

### Beware of staged roll-outs

The nastiest trap, and it looks harmless: **a version that exists isn't automatically a version
you'll get.** Google rolls out Chrome in stages. On 18 September 2026, the version list already
named `154.0.8037.44`, rolled out to 0.5 per cent of installations, while every download still
delivered `153.0.8010.53`. The column would have reported an update for weeks that you simply
couldn't get.

That's why the Chrome entry queries `/releases` instead of `/versions`, with two filters:
`endtime=none` for ‘currently running’ and `fraction>=0.5` for ‘the majority gets it’. Where an
interface offers something like this, it's worth checking whether it distinguishes between
*known* and *rolled out*.

Three things from practice that save time:

* **Chocolatey reports the package's version**, not the vendor's. It's usually the same,
  occasionally a day behind. Where there's information from the vendor, that's the better
  choice.
* **A repository on GitHub doesn't mean there are releases there.** TortoiseGit only mirrors its
  source code there, and the Releases API answers with 404. That leaves Chocolatey.
* **Chocolatey answers unknown package names with HTTP 406**, not with an empty result. The window
  translates this. You'll find the right name in the address on
  `community.chocolatey.org/packages/<name>`.

And three programs for which none of the sources has anything: the **Brother P-touch Editor**,
**Sizer**, and **USB Network Gate**. They're small or hardware-specific applications with no
public version information. There, the column stays empty, and that's the right answer. The same
goes for the **Defender updates**: they come out several times a day, so checking would be
pointless. For the **Windows updates**, the monthly routine in section 7 takes care of it.

Anything that isn't in any of the three sources, you enter by hand. All three are third-party
projects and only serve as references. If one of them goes away, it costs you convenience and
nothing else.

### Formats other than JSON

If an address responds with **XML**, `checkXml` takes the place of `checkJson`. Namespaces are
ignored. Otherwise, the field in the Chocolatey response would be called
`{http://schemas.microsoft.com/ado/2007/08/dataservices}Version`, and nobody wants that in their
`product.toml`:

```toml
checkUrl = "https://community.chocolatey.org/api/v2/Packages()?$filter=(tolower(Id)%20eq%20'filezilla')%20and%20IsLatestVersion"
checkXml = "entry/properties/Version"
```

There's deliberately no separate key for **YAML**. The standard library can't read YAML, and a
parser of our own would be massive overkill for the job of ‘finding one line’. If `checkJson`
and `checkXml` are left empty, the response is treated as plain text, and an **anchored**
expression extracts the version:

```toml
# The line there reads "softwareVersion: Zabbix 7.4.14" - everything up to
# the first digit is skipped.
checkUrl   = "https://raw.githubusercontent.com/zabbix/zabbix/refs/heads/master/publiccode.yml"
checkRegex = "softwareVersion:[^0-9]*([0-9.]+)"
```

The anchor is what matters: `([0-9.]+)` on its own returns `0.5.0` from the same file, the
version of the file format, which comes further up. That's been tried, not made up. The same goes
for any other response that's just text.

**Where the result goes:** in `products/<id>/check.json`, next to `probe.json`. That's
deliberate: the check runs on the machine with internet access, but the results are also viewed
on the machine at the opsi server. The column fills there too, with the state from last time.

Three things the check **doesn't** do:

* It doesn't look for the version on download pages. Where there's no machine-readable
  information, the column stays empty. The reasons are explained in
  [docs/download-adressen-hintergrund.md](download-adressen-hintergrund.md) (German). (The download *address*, on
  the other hand, can be read from a page; see the next section.)
* It doesn't download anything. That's still the job of *Von URL laden*, and you decide whether
  the new version is any good.
* It doesn't run by itself, neither at start-up nor during *Alles ausführen*. There's no internet
  at the opsi server, and every start-up would run into timeouts.

If a request fails, the last known version is kept and the reason is given in the log. A network
fault shouldn't wipe out what was still valid yesterday.

### Download addresses that don't go out of date

<img src="images/download-adresse.png" alt="Download address dialog" width="700">

If `[source] url` contains a version number (`…/v8.9.8/npp.8.9.8.Installer.x64.msi`), *Von URL
laden* still downloads the old file even when the vendor moved on long ago. It does so without an
error, which is why nobody notices. The **URL** column shows you where you stand with each
product (hover over a symbol to see what to do):

| Symbol | Meaning |
|---|---|
| ✓ | fixed address without a version number; stays valid |
| ↻ | the address is read from a vendor page at every download; stays valid |
| ! | fixed address with a version number; goes out of date with the next release |
| ‼ | like !, and the vendor is already ahead: the old version would be downloaded again. *Von URL laden* then also warns in the log |
| ≠ | the address works, but the check source and the file at the vendor do not fit together; see below |
| ✗ | reading or retrieving the address failed at the last *Versionen prüfen* |
| – | no address; *Von URL laden* is greyed out if only products like this are selected |

**What ≠ means.** *Versionen prüfen* asks the address for its headers (no download) and
keeps the file name and size in `check.json` (`download_probe`). ≠ appears when

* the file name carries a higher version than the check source reports (Chocolatey said
  FileZilla 3.71.1 while the vendor already shipped 3.72.0), or
* the vendor's file differs from the local one (name or size) and the source reports nothing
  newer - or no version at all, as with an address that never contains one.
* the source reports **less** than the local file carries: it lags behind, or it reads the wrong
  place - another branch, for instance. Measured on Python 3.13: a list of all releases whose
  highest hit was 3.13.9 while 3.13.17 had long been local.
* the source reports **more** than is local, but the address still delivers the same file that is
  already local. Then there is (as yet) no installer for that version - 3.13.18 was published
  as source only - and *Von URL laden* would fetch the old state again and again.

**Same file, different notation.** Sometimes the check source reads the right release and the
MSI simply writes it differently. Eclipse Temurin: the patch release 21.0.13.1+2 is 21.0.13.10002
in the MSI, but the API reports 21.0.13.1.2 (and 21.0.12.1+1 was 21.0.12.101 - the padding
changes from release to release, so no rule can reproduce it). If the vendor delivers exactly the
local file (same name and size) and its name contains the reported version's numbers (at least
three, in this order), the column between *Version Hersteller* and *Version lokal* shows ✓
instead of an arrow, its mouse-over says why, and the source is not reported as lagging behind.
A source that reads the wrong place doesn't qualify: python-3.13.17-amd64.exe doesn't contain
3.13.9.

Afterwards what counts is what *Analysieren* finds in the file, not the check source. An
ordinary update (source newer than local) is not flagged; the *Version Hersteller* column
shows it. The comparison only holds for a file that came from the vendor's address: one you
replaced by hand, or an archive (ZIP), is not compared.

**Address template.** `url` containing `{version}` is a template: the vendor version from the
check is filled in, and no page has to be read. Example, no `urlRegex` needed:

```toml
url        = "https://www.pdf-xchange.com/downloads/EditorV11.x64.msi?version={version}"
checkUrl   = "https://www.pdf-xchange.com/downloads"
checkRegex = 'Latest Stable Release:\s*<span class="versionname"><strong>([\d.]+)'
```

The header request then shows whether the vendor has a file for that version. If not (404, or
a web page instead of a file), the product shows ✗ with the reason - instead of quietly
loading something else. A fixed `url` without `{version}` is checked the same way.

**The fix for ! and ‼:** read the address instead of entering it as a fixed value. There are
three keys in `[source]` for this. You can set them up and try them out under *Produkt →
Download-Adresse einrichten …* (set up download address):

```toml
# GitHub: the Releases API from checkUrl lists the addresses too - urlPage stays empty
urlRegex = '"browser_download_url":\s*"([^"]*/npp\.[\d.]+\.Installer\.x64\.msi)"'

# Download page that lists all versions: the highest wins.
# Measured by the file name, even without dots (7z2600 before 7z2501).
urlPage  = "https://www.python.org/downloads/windows/"
urlRegex = 'href="([^"]*/python-3\.13\.\d+-amd64\.exe)"'
urlPick  = "highest"

# Directory listing; {version} comes from the version check
urlPage  = "https://cdn.zabbix.com/zabbix/binaries/stable/7.4/{version}/"
urlRegex = 'href="([^"]*zabbix_agent2-[\d.]+-windows-amd64-openssl\.msi)"'
```

Group 1 of the expression is the address; relative addresses and `&amp;` are resolved.

**Which page is read:** if `urlPage` has a value, it's that page. If `urlPage` is empty, the
response from the check address (`checkUrl`) is read. On GitHub, the Releases API gives the
version and the addresses in a single response, which saves a second request. If there's
neither, nothing can be worked out. The window then says so in red under the *urlPage* field and
won't accept a rule like that.

**The shortcut for GitHub:** if the product has a fixed GitHub address
(`…/releases/download/v5.1.12/paint.net.5.1.12.winmsi.x64.zip`), the page (the project's
Releases API) and the expression are already in the fields when the window opens. *Seite holen*
(fetch page) shows what it matches, and *Übernehmen* enters it all. If the product doesn't have a
version check yet, **‘Diese Seite auch als Versionsprüfung eintragen’** (also use this page as
the version check) is ticked. *Übernehmen* then writes the page as `checkUrl` (with
`checkJson = "tag_name"`) and leaves `urlPage` empty. From then on, the version and the download
address come from the same request, and the *Version Hersteller* column fills up. If the project
writes its tags in an unusual way and the version that's read doesn't match as a result, use
*Produkt → Prüfadresse suchen …*.

**Vorschlag einsetzen** (insert suggestion): this button builds the rule from the previous fixed
address (`url`) and shows straight away what it matches. It only fills in the page if `urlPage`
is empty and the page follows from the address (GitHub). It builds the expression from the file
name: version numbers become `[\d.]+`, and everything else is kept literally (`x64`, `win64`). For
pages other than GitHub, it looks for the file name in the links on the fetched page. If the
expression you've entered matches nothing but the suggestion does, the suggestion appears right
under the error message. The window never replaces anything by itself, because while you're
typing, a half-finished expression keeps matching nothing. Always check the suggestion against
the result. On a page with several version branches (python.org: 3.13 and 3.14), it matches all
of them; there you'll need to narrow the expression down or choose `urlPick = "highest"`
deliberately.

**Dateien auf der Seite** (files on the page): after *Seite holen*, this list shows every file the
page links to, in the page's order. By default only files the framework can process are listed:
`.msi`, `.exe`, `.msu`, and `.zip` (*Von URL laden* unpacks a ZIP archive). Untick *nur
verwendbare Installer* (usable installers only) to see everything: checksums, signatures,
packages for other systems, and formats there's no installer type for here (`.7z`, `.msix`,
`.appx`, `.cab`). The file the current expression chooses is highlighted in green.
Double-clicking a file (or *Ausdruck aus Auswahl*, expression from selection) builds the
expression from that file, the same way *Vorschlag einsetzen* does, and says below whether it
matches exactly this file. That helps when the right file isn't the
first match or when the vendor has changed the naming scheme. KeePassXC, for example, renamed
`…-Win64.msi` to `…-x64.msi` with 2.8.0, and the release lists more than 50 files. What's saved is
always an expression, never the position in the list: the position shifts as soon as the vendor
adds a file. If the file name has no dotted version number or is followed by a query string
(`…exe?h=…`), the window says so; then you'll have to adjust the expression by hand.

**Testing an expression** without downloading anything:

1. In the window, *Seite holen*: the page is fetched once, and from then on the expression is
   applied to it with every keystroke. You see the matches, the chosen match, and the finished
   address. If it matches nothing, the window shows the place in the page where the first
   `.msi`/`.exe` appears and, if there is one that fits, the suggestion based on the fixed
   address.
2. *Adresse ermitteln* (resolve address) requests the address it found but only reads the
   headers: target, file name, type, and size. If it returns a web page instead of a file, a
   warning appears.
3. The same on the command line: `python bin\win\downloadurl.py notepadplusplus`

If you change the page in the field after it has been fetched, the window stops evaluating
anything old and asks you to run *Seite holen* again.

*Versionen prüfen* reads the address at the same time, saves it in `check.json`, and gives it in
the log, or the reason why it didn't work. This also applies to a product that only has a rule
with its own `urlPage` and no check address. *Von URL laden* still reads the address afresh
every time. If reading it fails, the step stops with an error, **without** falling back on the
old fixed address. Pages that only generate their links with JavaScript (FileZilla) can't be read
this way. For those, you still put the file in place by hand.

#### The installer is inside a ZIP archive

Some vendors don't ship the MSI directly but packed, paint.net for example:

```
https://github.com/paintdotnet/release/releases/download/v5.1.12/paint.net.5.1.12.winmsi.x64.zip
        └─ darin: paint.net.5.1.12.winmsi.x64.msi
```

(*darin*: inside it.)

The package needs the MSI, not the archive. So *Von URL laden* and *Neues Paket anlegen* (create
new package) extract it: if the address delivers a ZIP archive and `[source] installer` ends in
`.msi`, `.exe`, or `.msu`, **the only file with that extension** is extracted and saved under the
usual name. The log says:

```
  Die Adresse liefert ein ZIP-Archiv (1 Dateien). Daraus wird ausgepackt: paint.net.5.1.12.winmsi.x64.msi
```

(The address delivers a ZIP archive (1 file). Extracting: …)

There's nothing to enter for this. The address itself is treated like any other, so on GitHub
with a `urlRegex` that targets the archive's name here:

```toml
[source]
installer = "files/paintdotnet-x64.msi"
checkUrl  = "https://api.github.com/repos/paintdotnet/release/releases/latest"
checkJson = "tag_name"
urlRegex  = '"browser_download_url":\s*"([^"]*/paint\.net\.[\d.]+\.winmsi\.x64\.zip)"'
```

If the archive contains **several** matching files, nothing is guessed: the step stops, lists all
the candidates, and leaves the previous installer file as it is. You then make the choice with
`urlUnpack`, a regular expression that only matches the path of the file you want inside the
archive (case doesn't matter):

```toml
urlUnpack = 'x64\.msi$'
```

The limits: this is about plain ZIP files. An EXE with an extractor in front of it (‘WinZip
Self-Extractor’) is left alone, because it might just as well be a proper installer;
*Analysieren* will tell you more about it. A driver package (`.inf`) consists of a whole folder
and still has to be extracted by hand. What's inside an archive only becomes clear when it's
downloaded. *Adresse ermitteln* in the window only reads the headers and points out that it's an
archive.

---

## 5. Packages that only roll out files

Not every package installs an application. Configuration files, plug-ins, or templates often
just need copying to a particular place in the file system. That's what
`source.type = "files"` is for.

```toml
[product]
id      = "notepadplusplus-extensions"
name    = "Notepad++ Erweiterungen"

[source]
type    = "files"
version = "2026.09"

[[payload]]
from = "plugins"
to   = "%ProgramFiles64Dir%\\Notepad++\\plugins"

[[payload]]
from = "config"
to   = "%ProgramData%\\Notepad++"
```

The files live under `products/<id>/payload/plugins/` and `.../payload/config/`. There's **no**
`[source] installer`; for this type, the build even rejects one explicitly.

**Rules for payload sources at build time:**

* `from` is always relative to `products/<id>/payload/`. `/` and `\` are both treated as
  subfolder separators, on Windows and Linux alike. Empty or `.` means the whole payload. This
  also applies to the older form `post.payload_target`.
* Absolute paths, drive letters (including `C:folder`), UNC paths, and any `..` component are
  rejected before the folder is walked.
* The whole payload tree, including its root, must consist of real folders and ordinary files:
  no symbolic links, junctions, or other Windows reparse points. This also applies to internal or
  broken links and to subfolders that aren't selected, because the whole payload is copied into
  the package. If you've been using links, put the files you need under `payload/` as ordinary
  copies first.
* `|` and `>>` are used internally as list separators and so aren't allowed in the source, the
  target, or the generated target paths. Line breaks and unsuitable control characters are also
  reported as errors. Folders that can't be read aren't silently treated as empty.

Three things are different from a package with an installer:

**You maintain the version yourself.** There's no file it could be read from. It's what opsi
compares, so increase it with **every** change to the content, or the package won't roll out
again. Using the date has worked well: `2026.09`.

**Detection uses the opsi marker.** Files that are rolled out leave no entry in the uninstall
registry. Instead, the marker under `HKLM\SOFTWARE\opsi.org\products\<id>` serves as proof; it
holds the version rolled out last. `detect.displayName` and the other detection fields stay
empty.

**Uninstalling removes exactly the package's own files.** At build time, a list of all target
paths is created and goes into the package. Exactly this list is removed; the target folder
itself stays. That matters if you copy into a shared folder such as `Notepad++\plugins`: deleting
the whole folder would take other people's plug-ins with it.

After installation, it checks that **every** file is in place. If one is missing, the package
ends `failed` and names it in the log. Copying files doesn't return an exit code, so this check
is the only safeguard, but it's the more thorough one.

### Depending on another product

Plug-ins for Notepad++ are no use without Notepad++. Instead of just mentioning that in the
`advice` text, you enter it in a form opsi can act on:

```toml
[[dependency]]
requiredProduct = "notepadplusplus"
action          = "setup"
requiredStatus  = "installed"
requirementType = "before"
```

This way **opsi itself** takes care of the order: when this package is set to `setup`, opsi
installs Notepad++ first if it's missing. You don't have to check anything in the script.

You don't have to type the everyday case by hand: **in the window after *Analysieren* there's a
list called *Setzt voraus*** (requires) with all the other products in the repository. Whatever
you select there (several at once with Ctrl or Shift) ends up in `product.toml` as one block like
this each. If nothing is selected, the blocks are removed again.

The list deliberately only covers the simple form: ‘must be installed first’, as many as you
like. If a dependency differs from that (`requiredAction`, `requirementType = "after"`,
`action = "uninstall"`), the window only displays **all** of them and leaves them untouched.
Otherwise a plain product list would lose the finer details when saving. Those cases remain
manual work in `product.toml`. Additional unknown fields also lock the simple list. When saving,
embedded TOML examples aren't treated as real dependencies. The change is parsed completely and
checked for consistency before a temporary file replaces the original in a single step. A way of
writing it that can't be edited safely is rejected explicitly; in that case, edit the file by
hand.

If a dependency refers to a product that doesn't exist in the repository, the window points it
out in red, because the entry would be lost when you apply. For a third-party product such as
`javavm`, it's better to enter it directly in `product.toml`.

The five fields:

| Field | Meaning |
|---|---|
| `requiredProduct` | folder name of the other product, **without the prefix**, just like `id`. The prefix from `conf/framework.toml` is added at build time |
| `action` | *our* action that triggers the dependency. Usually `setup` |
| `requiredStatus` | `installed`: the other product must **be** installed; opsi installs it first if it's missing. The normal case |
| `requiredAction` | alternative to `requiredStatus`: `setup` forces the other product to **run as well** in this pass, even if it's already installed |
| `requirementType` | `before` or `after`: before or after this package |

`requiredStatus` and `requiredAction` are mutually exclusive; the build stops if both are set.

The build also checks whether the dependencies form a **loop** (A needs B, B needs A). opsi
couldn't resolve that, and the error would only show up on the client.

> **Third-party products** such as `javavm` or `mshotfix` have no prefix and aren't in this
> repository. You can still name them. The build then takes the name as it is and warns you,
> because a typo could just as well be sitting in the same place.

---

## 6. Installing from a local folder

By default, the installation runs directly from the depot share, which is how opsi is meant to
work. Some installers can't cope with that, though: they lose the network login when starting
child processes, trip over UNC paths, or the connection drops during a long installation.

For these cases there's the **`copy_to_local`** property. When it's set, the package first copies
the installer files to `c:\opsi.org\tmp\<product>\files`, installs from there, and cleans up
afterwards, even if the installation failed. In the opsi-setup-detector, the same option is
called *‘Installiere von lokalem, temporären Verzeichnis’* (install from a local temporary
folder).

The default is `false`, because copying costs time and disk space on every run; for Firefox,
that would be 70 MB. So switch it on specifically per product or per client when an installer
causes problems. For Windows updates, on the other hand, it's mandatory and so is the default
there.

Before copying, it checks that there's enough free space. The size needed is stored in the
package and comes from the actual file size. If there isn't enough space, the package stops
before anything has been copied.

---

## 7. Installing Windows updates

<img src="images/msu-update.png" alt="Manage MSU update dialog" width="700">

Cumulative updates for Windows 11 take a route of their own: not through *Neues Paket anlegen*
(create new package) but through **MSU-Update verwalten** (manage MSU update), in the button bar
and in the *Produkt* (product) menu.

The full reasoning is in [docs/windows-11-updates.md](windows-11-updates.md) (German). This is
just what you do each month.

### 7.1 The monthly routine

**First**, download the updates on the machine with internet access:

```bash
.\Get-Win11OfflineUpdates.ps1 -Os 25h2
```

**Second**, open *MSU-Update verwalten* in the panel. At the top, choose the **mode**:

| | |
|---|---|
| *Bearbeiten* (edit) | bring an existing product up to date; the everyday case |
| *Kopieren* (copy) | use an existing product as a template and create it under a new name |
| *Neu anlegen* (create new) | start from scratch |

Then:

1. With *Bearbeiten*, the version and target build number are filled in straight away; they come
   from the product's `product.toml`.
2. *Hinzufügen* (add) → choose the new `.msu`. A clearly higher build in the same build series
   automatically becomes the **target**; older checkpoints don't change the target. With unknown,
   equal, or different build series, choose the file you want explicitly with *Als Ziel
   markieren* (mark as target). A single file with no other candidates is unambiguous and
   becomes the target directly. The automatic details for version, build, KB, and update
   description all come from this target file. Anything you've entered yourself is kept; known
   contradictions have to be corrected before you apply. Missing details aren't filled in from
   checkpoints or the previous update.
3. *Übernehmen* (apply).

With 5 GB, this takes a few minutes: copying, checking the SHA256, writing `product.toml`, and
analysing. You can follow the progress in the log window. An out-of-date stored KB value is
corrected in the window, with a warning, if the file name clearly gives a KB number. Nothing
changes on disk until you click *Übernehmen*. After a code update, restart the panel, because
windows that are already open keep using the code loaded before.

**Third**, as with any product: tick *Paketversion beim Hochladen erhöhen* (increase package
version when uploading), then *Hochladen* (upload) → *Paket bauen* (build package).

### 7.2 What the window needs from you

Four fields to fill in and one that's read for you. They normally fill themselves in, from a `version.json` or `readme.md` next to the
`.msu`, from the download tool's central `manifest.json`, or, for an existing product, from the
product itself.

| Field | Example | What for |
|---|---|---|
| Version | `2026.06.09` | the release date. That's what opsi compares between two releases, because the file itself has no version |
| Target build number | `26200.9168` | **cumulative updates only.** The client uses it to decide whether the update is needed, and after the restart to confirm that it arrived |
| KB number | `KB5120708` | kept as metadata, and the fallback if the MSU carries no CBS package identity |
| CBS package identity (read-only) | `Package_for_DotNetRollup_481~31bf3856ad364e35~amd64~~10.0.9363.1` | read from the XML metadata inside the MSU (the CAB and payload aren't unpacked). Preferred for any `.msu` that doesn't change the Windows build: a .NET rollup, a servicing stack update, or the Defender platform. The client then asks DISM for exactly this package name, so an older rollup of the same family doesn't count. A .NET rollup's package name needn't contain the KB number |
| Display name | | what the product should be called in opsi |

The CBS package identity is read in the background from the target file only; ‘wird gelesen …’
(being read) shows next to the field. WIM-format MSUs carry none that can be read and are skipped.
If a cabinet MSU without a target build number yields nothing, a warning appears in the log.

*Übernehmen* stays locked as long as something is missing or in the wrong format - or, without a
target build number, while the identity is still being read; the reason is given in plain language
underneath. You'll find the build number in brackets in the update's
title and in the changelog as ‘OS Builds 26200.9168 and …’. The value from the registry
(`10.0.26200.9168`) has to be entered without the leading `10.0.`. The KB number is pre-filled
from the file name.

So that the central `manifest.json` can be found, enter it in `conf/config.toml`:

```toml
[updates]
manifest = "X:/.../win11-offline-updater/Downloads/manifest.json"
```

You don't have to, though; the `readme.md` next to the file is enough.

After you apply, the tool saves a `version.json` in the product folder. It records the checksum,
size, KB number, and CBS package identity and is versioned along with everything else. The `.msu` itself is too big
for git, so this file is the only thing that will later prove *which* file was deployed.

### 7.3 Several files in one product

This is the normal case, not the exception. Since Windows 11 24H2, a cumulative update can
require an earlier update (a ‘checkpoint’). DISM resolves this itself, picking the predecessors
it needs from the target file's folder.

That's why **the file list in the window is the target state** of `products/<id>/files/`, not
just a list of additions. Whatever you remove there really is removed. That's deliberate,
because otherwise DISM would consider a leftover `.msu` from last month as a possible checkpoint.

Exactly one file is the **target** (*Ziel* column, *Als Ziel markieren* button). The others count
as checkpoints.

### 7.4 What happens on the client

Unlike any other package, the script runs **twice**:

```
Lauf 1  Buildnummer vergleichen -> DISM /Online /Add-Package -> Neustart
Lauf 2  (nach dem Neustart, von selbst) Buildnummer nachpruefen
```

(Run 1: compare build number → DISM … → restart. Run 2, automatically after the restart:
check the build number again.)

The reason: a cumulative update only takes effect after the restart. Until then, Windows keeps
reporting the old build. A check in the same run would therefore count every successful
installation as a failure.

Two properties you should know about:

| Property | Effect |
|---|---|
| `reboot_policy` | with `suppress`, there's no restart. The client is then **not** patched until someone restarts it; the log says so clearly |
| `copy_to_local` | is set to `true` for update products and should stay that way (see section 6) |

There's also the `install.rebootBlockingProcesses` list in `product.toml`. It's the default for
the `reboot_blocking_processes` property and so can be changed per client. If one of these
processes is running, there's **never** an automatic restart, whatever `reboot_policy` says. Not
to be confused with `install.blockingProcesses`: that one prevents the installation, whereas this
one only prevents the restart afterwards. Names are compared without `.exe` and regardless of
case, so typing `OUTLOOK.EXE` works too.

### 7.5 Uninstalling isn't possible

*Deinstallieren* (uninstall) fails for an update product, with a reason. That's deliberate: a
cumulative update can only be rolled back with `DISM /Online /Remove-Package` and the package
name from `DISM /Online /Get-Packages`, and afterwards the client is no longer on the current
patch level. Someone should make that decision deliberately rather than leave it to a button.

---

## 8. What's on the server?

*Serverstand abrufen* (fetch server status) uses SSH to ask about two things: what's in the
repository on the server after *Hochladen* (upload), and which products with your prefix have
been deployed to the depot. It's deliberately a button of its own, because the query needs a
connection to the server, and the panel should still be usable without one. The query script
reaches the server with the tool sync on the first access to the server, or with *Hochladen*.

**After *Hochladen*, *Paket bauen* (build package), *Auf Depot einspielen* (deploy to depot),
and *Server-Ordner bereinigen* (clean up server folders)**, whether on their own or as part of
*Alles ausführen* (run everything), the panel fetches the server status itself as soon as one of
these steps may have changed the server, even if some products failed. So the list already shows
the new state afterwards. After an abort, it doesn't fetch; instead, the server columns are marked
as unknown and the log asks you to fetch the status again. If only the query fails, the log says
so, and the run before it still counts as successful.

For the depot, it asks `opsi-cli package list`, the same source the WebGUI gets its list from.
The numbers in the log tell you how many products were found on the depot and in the repository
on the server.

All versions are shown with the product **and** package version, the way opsi writes them:
`8.9.8-2`.

The product list and the log share the window, with a movable bar between them, directly above
the *Protokoll* (log). If the window gets bigger (in full screen, for example), the product list
grows and the log keeps its height until you drag the bar.

| Column | State |
|---|---|
| *URL* | where *Von URL laden* (download from URL) gets the file and whether the address can go out of date: ✓ ↻ ! ‼ ✗ –. The symbols are explained in *Download addresses that don't go out of date* in section 4 and in the hover text on the heading and cell. Like the vendor column, it isn't part of the chain below |
| *Version Hersteller* (vendor version) | what's current at the vendor, last queried by *Versionen prüfen* (check versions). Not part of the chain below; see *Finding out-of-date packages* in section 4 |
| ⇔ *(symbol)* | vendor against local; only the product version is compared |
| *Version lokal* (local version) | your `product.toml`; the package version comes from `[package] version` |
| ⇔ *(symbol)* | local against server |
| *Version Server* | what's in the repository on the server after *Hochladen*, **not** the depot |
| ⇔ *(symbol)* | server against depot |
| *Version Depot* | what's been deployed to the depot, i.e. what the clients get |
| ⇔ *(symbol)* | **server** against dist/, not depot against dist/; see below |
| *Version dist/* | the **latest** package in `dist/` (or `[local] dist_dir`) |

A version passes through the three states from left to right: local → *Hochladen* → server →
*Paket bauen* and *Auf Depot einspielen* → depot. So the left should never be older than the
right. The narrow column between two states shows how the left one compares with the right one:

| Symbol | Meaning | Next step |
|---|---|---|
| green ✓ | the same | nothing |
| orange ⯈ | left is newer; the right is still to come | between local and server, *Hochladen*; between server and depot, *Paket bauen* and *Auf Depot einspielen* |
| orange ⛭ | only between local and server: uploaded and the same, but **not built yet** on the server (no matching package under `build/<id>/`) | *Paket bauen* |
| red ⯇ | left is **older** than right; unusual, for example if someone uploaded from another machine | take a look |
| red ✗ | the right doesn't exist at all (`-`) | as for ⯈ |
| `?` | can't be compared; one of the versions can't be read | log of *Serverstand abrufen* |

The product **and** package versions are compared. An example: local `4.18.26080.3-3`, server
`4.18.26080.3-3`, depot `4.18.26080.3-1` gives ✓ between local and server and ⯈ between server
and depot, i.e. uploaded but not yet deployed. Clicking the narrow heading sorts by state, with
what's missing first.

*Version dist/* isn't part of this chain but sits alongside the depot, because both are produced
from the state on the server. That's why the narrow column in front of it compares **server
against dist/**, even though it's next to the depot. Read it as above, with the server as the left
state. ✓ means the fetched package matches the server. ⯈ means there's something newer on the
server, and *Paket bauen* and *Paket abholen* (fetch package) are still to come. *Paket bauen* on
its own doesn't fetch anything into `dist/`. Without *Serverstand abrufen*, the narrow column
stays empty.

If you hover over a symbol, a tooltip explains what it means in that place. Only the symbol is
coloured, not the row. The row is only coloured when there are problems with the local sources:
dark red if the installer file is missing, brown if `probe.json` is out of date.

Also:

| Display | Meaning |
|---|---|
| Version Server = `-` | exists locally but has never been uploaded |
| Version Depot = `-` | never deployed; the red ✗ appears in front of it |
| *Installer* for a driver package | the size of the whole `files/` folder, not of the `.inf` |
| *Von URL laden* greyed out | none of the selected products has a download address (*URL* column: –). With a mixed selection the button stays usable, and products without an address are skipped |
| Row with type *nur Server* (server only), grey | exists on the server but not in this repository; usually published from another machine, or a leftover |

> **Don't be surprised:** products that exist locally *and* on the server **don't** get an extra
> row. Their server state appears in the *Version Server* and *Version Depot* columns of the
> existing row. Only products that exist solely on the server get rows of their own. So if only
> two new rows appear after the query, that doesn't mean only two products were found.

A *nur Server* row has no sources, i.e. no `product.toml`, installer file, or `probe.json`. That's
why *Von URL laden*, *Analysieren* (analyse), *Hochladen*, and *Paket bauen* are greyed out as soon
as only rows like that are selected. With a mixed selection they stay usable; the server rows are
then skipped instead of blocking the other products.

**About the date:** when a product was last deployed is shown in the log of *Serverstand
abrufen*, not in the list. opsi's data model has no timestamp for a product on a depot (only
`productId`, `productType`, `productVersion`, `packageVersion`, `depotId`, and `locked`). So the
date given is the modification date of the product folder on the depot. It also changes if
someone touches something there by hand.

**Other people's products aren't in the list.** It's filtered by the prefix from
`conf/framework.toml`, so the list only shows what comes from this framework. Packages from uib, such
as `opsi-win-driver-update` for drivers (see [docs/treiber-aktualisieren.md](treiber-aktualisieren.md),
German), are on the same depot but don't appear here. configed is the place for those.

---

## 9. Removing a product from the server

*Server → Produkt auf dem Server löschen …* (delete product on the server) is deliberately in the
menu and not in the button bar. It's the only thing in the panel that removes something
irretrievably.

**Only the server** is affected. Everything stays as it is on your machine; you delete the folder
under `products/` there yourself when you no longer need it.

It works in two stages. First, the panel looks at what's on the server and shows it to you, with
paths and sizes:

| | |
|---|---|
| Source on the server | `<remote>/products/<id>/` |
| Build folder | `<remote>/build/<id>/` |
| Package files | `<remote>/dist/<prefix><id>_*` |
| On the depot | `/var/lib/opsi/depot/<prefix><id>/` |

You can deselect the depot and the server files separately. The difference matters more than it
seems: you can get the server files back at any time with *Hochladen* and *Paket bauen*, **but
not the depot entry.**

### Why the panel sometimes refuses

Before deleting, it counts how many clients have the product installed. If even one has, *Löschen*
(delete) stays locked.

This isn't a mere formality. `opsi-package-manager -r` removes the product from the depot but
leaves the clients' records in place. Those machines then keep reporting the product as
installed, but you can no longer set it to `uninstall`, because the product doesn't exist any
more. The software stays where it is, and opsi has no way left of removing it.

So the clean way is: first set `uninstall` on all clients, let it run, and then delete. If you
still want to go ahead, there's a tick box for it, labelled ‘Das ist mir bewusst’ (I'm aware of
this).

The same lock applies if the number **couldn't be determined**, for example because the opsi
service can't be reached. ‘Couldn't check’ isn't the same as ‘nobody has it’, and only the
second makes it safe to delete.

Removing only the server files isn't affected by this lock. Nothing is at stake there that can't
be restored.

### What happens to the records

They stay. `opsi-package-manager -v -r` is used, **not** `--purge`. (`-v` writes the messages as
a log; without `-v` or `-q`, `opsi-package-manager` would need a terminal.) That way opsi still
knows which machine once received the product. That stays traceable and can still be useful
later. If you really want to clear out the database, do it by hand on the server.

### How this differs from *Server-Ordner bereinigen*

*Bereinigen* (clean up) only removes `build/` and `dist/` and leaves `products/` and the depot
alone. It's there to free up space, not to tidy up, and so it doesn't ask for confirmation.

---

## 10. When something goes wrong

The messages are quoted as the program prints them, in German; the translation is in the second
column.

| Symptom | Cause | Where to look |
|---|---|---|
| `probe.json passt nicht zur vorliegenden Installerdatei` (probe.json doesn't match the installer file) | new file put in place, `probe.py` forgotten | press *Analysieren* |
| `Es fehlt .../probe.json` (…/probe.json is missing) | the product has never been analysed | press *Analysieren* |
| `WARNUNG: source.type ist 'x', erkannt wurde 'y'` (source.type is 'x', 'y' was detected) | the vendor has changed the installer type | `source.type` in `product.toml` |
| Installer type isn't recognized at all | some installers don't carry a known signature | look inside with 7-Zip; see 3.4 |
| `Die Datei ist kein Installer, sondern ein ZIP-Archiv mit Entpacker` (the file isn't an installer but a ZIP archive with an extractor) | the vendor ships an archive that only unpacks itself | extract it; the finding says what's inside. For an `.inf`: type `treiberpaket`, see [docs/inf-treiberpakete.md](inf-treiberpakete.md) |
| `Die Katalogdatei des Treiberpakets fehlt` (the driver package's catalogue file is missing) | only the `.inf` is in `files/` | put the `.inf`'s whole folder in `files/` |
| *Von URL laden* is greyed out | none of the selected products has a download address | *URL* column; `[source] url` or *Produkt → Download-Adresse einrichten …* (set up download address) |
| `WARNUNG: Beim Hersteller gibt es …, lokal liegt …` (the vendor has …, locally there's …) before downloading | fixed address with a version number, and the vendor is ahead; the old file is downloaded again | *Produkt → Download-Adresse einrichten …* or adjust `[source] url` |
| `Im Archiv passen … Dateien auf …` or `Im Archiv passt keine Datei auf …` (… files in the archive match … / no file in the archive matches …) | the address delivers a ZIP archive that doesn't contain exactly one file with the extension of `source.installer`. The previous installer file is left as it is | the message lists the files in the archive; set `[source] urlUnpack` to an expression that only matches the one you want |
| `Die Download-Adresse liess sich nicht ermitteln` (the download address couldn't be determined) | `urlRegex` no longer matches, because the vendor has changed the page or the file name | *Produkt → Download-Adresse einrichten …* → *Seite holen* (fetch page); or `python bin\win\versioncheck.py --download <id>` |
| ⇔ column shows ⯈ although you've just downloaded | `[source] version` was entered by hand and doesn't keep up | *Analysieren*: the *Version* field is pre-filled with the vendor version; see 3.4 |
| `Unbekannter source.type` (unknown source.type) | a typo | the permitted values are listed in the message |
| `Bei source.type = "generic" muss [install] command gesetzt sein` (with source.type = "generic", [install] command must be set) | the type was changed to `generic` later and the call is missing | *Analysieren*: the *Installationsbefehl* (install command) field appears as soon as the type is `generic` |
| `install.addLocal nennt Features, die es in dieser Datei nicht gibt` (install.addLocal names features that don't exist in this file) | the vendor has renamed or removed features | the existing names are listed in the message; adjust `install.addLocal` in `product.toml` |
| `[install] tasks nennt Aufgaben, die es in dieser Datei nicht gibt` (… names tasks that don't exist in this file) | the same for the tasks of an Inno setup | the existing names are listed in the message |
| Inno setup hangs on the client or asks questions | a message from the setup's `[Code]` section, or the update ran into an uninstaller that was still running | `<product>.installer.log`; for updates, `install.overinstall = true` |
| `Die aus der Datei gelesene Version ist nicht verwendbar` (the version read from the file is unusable) | a self-extracting installer that reports the wrapper's version | set `source.version`; see 3.4 |
| `Es ist kein Weg angegeben, die Installation zu erkennen` (no way of detecting the installation is given) | no `displayName`, no `versionCommand`, and no `exePath` | set one of them; see 3.3 |
| Product is always skipped after the first time | the package version doesn't match the `DisplayVersion` on the client | the log gives the correct value for `source.version` |
| SSH error straight away, without a password prompt | the public key isn't on the server | *Server* menu → *Public Key anzeigen* (show public key) |
| `Die Schluesseldatei gibt es nicht`, `Der private Schluessel hat zu offene Rechte`, or `… mit einer Passphrase geschuetzt` (key file missing / rights too open / protected by a passphrase) | the key under `[server] identity_file` is missing or can't be used without input; checked before every SSH connection | the message gives the path or the `icacls` commands; see 2.1 |
| `REMOTE HOST IDENTIFICATION HAS CHANGED` when uploading via rsync, then code 255 | the server's host key has changed (for example after the SSH server's algorithms were restricted); WSL keeps its own `known_hosts` | check the fingerprint on the server itself (`ssh-keygen -lf /etc/ssh/ssh_host_ecdsa_key.pub`), then remove the old entry with `wsl -e ssh-keygen -R <host>` |
| Every step takes about 15 s but works | the server name resolves to an IPv6 address that can't be reached | `address_family = "ipv4"` in `config.toml`; the connection test points this out |
| `rsync: connection unexpectedly closed`, code 255 | key permissions: WSL sees Windows files as 0777 | fixed automatically (`wsl_key_copy`); otherwise `transport = "scp"` |
| Windows SSH works, but WSL reports a timeout or `Destination Host Unreachable` | with several local IP addresses, WSL picks the wrong source address | check the addresses with `wsl -e ip -j address show`, set the right local IP under `[server] wsl_source_ip`, and repeat the connection test |
| `wsl_source_ip ist in WSL nicht vorhanden` (wsl_source_ip doesn't exist in WSL) | the address is no longer assigned or only exists on Windows | enter the current WSL address or clear the option; no substitute address is chosen automatically |
| `Der vorbereitete WSL-Schluessel fehlt` (the prepared WSL key is missing) during the connection test | with `wsl_key_copy = true` there's no readable copy in WSL yet | provide an existing WSL key or choose the archive route; the test itself doesn't copy any keys |
| The archive sync reports an existing `.ofw-sync-lock` | an archive receiver is still running or was killed | first check whether a sync is still running and look at the `.ofw-sync-*` backups; only remove a lock that's demonstrably orphaned |
| The archive sync reports `Sicherung behalten:` (backup kept) | taking over and the subsequent restore both failed | keep the folder named, fix the cause, and restore the old state from `previous`; don't start a new sync before that |
| The archive sync rejects the manifest, a symlink, or a conflict between a file and a folder | proof of ownership or a safe target path is missing | check the old state and resolve the conflict deliberately; don't blindly delete the manifest or unknown files |
| `Service address undefined` when deploying | the opsi service can't be reached, or the user isn't logged in | run `opsi-package-manager` by hand on the server once to check |
| `Auf dem Server gibt es bin/build/... noch nicht` (bin/build/… doesn't exist on the server yet) | the tools aren't on the server yet; the sync before the first job on the server failed or hasn't happened | run the job again (it retries the sync) or run *Hochladen* once |
| `Die Werkzeuge auf dem Server liessen sich nicht abgleichen` (the tools on the server couldn't be synced) | the server wasn't reachable on the first access, or the transfer broke off; the reason follows | sort out the connection (*Verbindung testen*), then run the job again |
| `opsi-build.sh hat keine Ergebniszeile geliefert` (opsi-build.sh returned no result line) | there's a different version of the script on the server, or it stopped early | run *Hochladen* once; otherwise look at the lines above it in the log |
| Client reports `failed`, and the log says ‘Produkt ist danach nicht auffindbar’ (product can't be found afterwards) | `detect.displayName` doesn't match | uninstall registry on the client |
| Client reports `failed` with exit code 1603 | the previous version wasn't removed cleanly, or the application was still running | MSI log, see below |
| Driver package: the log shows exit code 259 and ‘erfolgreich’ (successful) | not an error: no matching device is connected, and the driver is ready in the driver store | the line ‘Bedeutung des Exitcodes [259] …’ (meaning of exit code 259) underneath |
| Driver package: client reports `failed` | the catalogue is missing or not validly signed, or `pnputil.exe` couldn't be reached | `C:\Windows\INF\setupapi.dev.log` on the client; [docs/inf-treiberpakete.md](inf-treiberpakete.md), section 6 |
| Client stays on `installed` although nothing happened | can't happen, because the package checks after installing | – |

**Which log is where:**

| Log | Location | Contents |
|---|---|---|
| opsi script | `c:\opsi.org\log\instlog.txt` (client) | the complete run, decisions, reason for failure |
| Installer | `c:\opsi.org\log\<product>.installer.log` (client) | raw output from msiexec or the setup |
| Windows servicing | `c:\windows\logs\cbs\cbs.log` (client) | `msu` only: why an update wasn't applied |
| Server output | the panel's log, *Datei* (file) menu → *Protokoll speichern* (save log) | build and deployment |
| The panel itself | `logs/panel-<timestamp>-<pid>-<id>.log`, one file per session | progress messages in RFC 5424 format, whether or not the display has been cleared |
| Scheduled task | `logs/cli-<timestamp>-<pid>-<id>.log` | what a `--cli` run did |

If something fails, the package automatically appends the last 60 lines of the installer log to
the opsi log. So as a rule you **don't** need to connect to the client.

For more detail, set the `debug_logging` property to `true` and run the package again.

The files under `logs/` are created automatically, one per session, even when the panel runs
without a console window or as a scheduled task. The format is syslog as per RFC 5424:

```
<133>1 2026-09-19T21:47:00.123+02:00 WS-SHINJI opsi-panel 4712 serverstatus - --- Serverstand abrufen
```

At the front is the priority (`<131>` error, `<132>` warning, `<133>` section, `<134>` normal),
then the time, machine, application, and process ID, followed by the **action**, using the same
names as `--steps`. You can open the folder from the *Datei* menu → *Protokollordner öffnen*
(open log folder).

**Sessions and retention.** File names include microseconds, the process ID, and a random ID.
Each file is created new and exclusively, never appended to an existing log. For each of the
prefixes `panel` and `cli`, the most recent **30 finished sessions plus all running sessions**
are kept. Cleaning up happens when a session opens and closes; unknown files aren't removed.
Errors while cleaning up are reported. The small file `.ofw-log.lock` coordinates creation and
rotation between processes. **Don't delete it by hand.** The operating system releases the lock
even if a process is aborted; the file itself can stay where it is.

**Readable display and export.** The panel shows the time, level, and, where known, the product
and action. Multi-line messages stay aligned; success, warnings, and errors are shown in
different colours. If you scroll up, automatic scrolling stops, even if you're only one line
above the end. Only when you're right at the bottom again does the display follow new messages.
*Anzeige leeren* (clear display) only removes the visible text, not the session file and not an
existing log-error notice.

*Datei* → *Protokoll speichern* opens a file dialogue with a unique suggested name,
`panel-export-<timestamp>-<pid>-<id>.txt`. What's exported is the readable text currently in the
display, not the RFC 5424 session log. Text that has already been cleared is only in the session
file. Existing export files aren't overwritten. If the export fails, no success message appears;
an incomplete file may be left behind.

**If the file log fails.** A session has a defined state: active, failed, or closed. Errors when
creating, when writing or flushing for the first time or later, and when closing are reported
with the target and the cause, once per affected log. In the panel, the notice stays visible
outside the collapsible log area. Errors that only occur when closing are still shown before the
window disappears. CLI runs report them on stderr. A log error on its own doesn't abort the job
or change its result code. The display carries on, but from that error onwards the file log can
no longer be relied on. There's no silent retry and no automatically created replacement file,
and notices don't go through the broken file writer again. If necessary, save the display with
*Protokoll speichern* to another writable location, and fix permission or disk-space problems
before starting a new session.

The locks between processes have been tested separately on native Windows and on Linux/WSL. That
doesn't guarantee anything for simultaneous access from Windows and WSL to the same folder, or
for arbitrary network file systems. `flush()` doesn't protect against power cuts the way `fsync`
does, and there's no size limit per log.

**Multi-line messages.** Things that belong together are written as one entry with continuation
lines, so a product list doesn't repeat the same header 26 times:

```
<134>1 2026-09-19T21:47:00.124+02:00 WS-SHINJI opsi-panel 4712 serverstatus - 26 Produkt(e) auf dem Depot gefunden, 32 im Repository auf dem Server.
  intern_7zip                        26.03.00.0-4     17.09.2026 16:46
  intern_adoptium-jre21              21.0.12.101-4    17.09.2026 16:46
```

RFC 5424 allows this (`MSG-ANY = *OCTET`) but doesn't say where one message ends and the next
begins. For files, there's no standard for that anyway. The rule here is: **a new entry starts
with `<number>1 `; everything else is a continuation.** A continuation line that would start with
`<` therefore gets a space in front of it. For a log collector, that's a single line of
configuration, for example for `imfile` in rsyslog:

```
startmsg.regex="^<[0-9]{1,3}>1 "
```

Without this rule, a collector reads the continuation lines as separate, simple messages. That's
untidy, but nothing gets lost. If you'd rather have the entries complete in one piece, there's one
thing to watch when forwarding over TCP: with the older *non-transparent framing* (RFC 6587,
section 3.4.2), a line break ends the message. Over TLS (RFC 5425) or TCP with *octet counting*,
that isn't an issue.

---

## 11. Reference

### 11.1 product.toml

The product version generated for opsi may be no longer than 32 characters, and the package
version no longer than 16. Each may contain letters, digits, and dots; hyphens and underscores
aren't allowed in these version values. Build metadata after a `+` in the product version is
still removed when tidying up. If the final value is invalid, the build stops without replacing
the last usable build.

`product.licenseRequired`, `install.overinstall`, and `uninstall.possible` expect real TOML
Boolean values, i.e. `true` or `false`, not strings such as `"false"`. Spaces at the start or end
of `source.installer` are rejected consistently by review, download, analysis, and build; spaces
inside a file name are allowed. For detection, the review works from the same effective
`detect.mode` as the generator, including KB detection and a custom version command.

| Field | Meaning |
|---|---|
| `product.id` | opsi product ID; must match the folder name |
| `product.min_os_build` | lowest Windows build number, e.g. `19045`. Empty = no check |
| `product.icon` | image shown in the opsi window **during installation**. PNG, BMP, or JPG at **160 × 160** (opsi requires this), relative to the product folder. Empty = none. Can be chosen in the window; larger PNG files are scaled down when you apply. Not to be confused with `post.icon_name`, which is the desktop shortcut |
| `package.version` | package version. **If the product version changes** (a new file when analysing, or a changed `source.version` in the window), it starts again at **1**; in the same run, the tick box then doesn't increase it as well. A package version entered explicitly in the window stays as it is. The panel's *Paketversion beim Hochladen erhöhen* (increase package version when uploading) tick box increases it **locally**, just before uploading. `opsi-build.sh --bump` directly on the server, on the other hand, only changes the server's copy, and the next upload from the panel overwrites it again |
| `source.installer` | path to the file, relative to the product folder. For `treiberpaket`, the `.inf` directly under `files/`; the whole folder goes into the package |
| `source.type` | see the table in 11.2 |
| `source.version` | overrides the detected version. Empty = from `probe.json`. A value entered here doesn't keep up when there's a new file; *Analysieren* (analyse) then suggests the vendor version; see 3.4 |
| `source.transform` | optional `.mst`, passed as `TRANSFORMS=` |
| `source.url` | fixed download address for *Von URL laden* (download from URL). Once a file has been downloaded, *Analysieren* runs automatically. Empty = the file is put in place by hand. Not used once `source.urlRegex` is set. With `{version}` in it, it is an address template: the vendor version from the check is filled in |
| `source.urlPage` | page that shows the current download address. Empty = the same response as `checkUrl` (no extra request). `{version}` = vendor version from the check. See *Download addresses that don't go out of date* in section 4 |
| `source.urlRegex` | expression whose group 1 is the download address. If it's set, the address is read afresh at every *Von URL laden*. If that fails, the step stops instead of falling back on `url` |
| `source.urlPick` | `first` (default) or `highest`: with several matches, the one with the highest version number |
| `source.urlUnpack` | only if the address delivers a ZIP archive: an expression that matches the path of the installer inside the archive. Empty (default) = the only file with the extension of `source.installer`. See *The installer is inside a ZIP archive* |
| `source.checkUrl` | address that gives the vendor's current version as machine-readable information, **not** the download address. Fills the *Version Hersteller* (vendor version) column. Empty = no check. See *Finding out-of-date packages* in section 4 |
| `source.checkJson` | field in the JSON response, in dot notation: `LATEST_FIREFOX_VERSION`, `tag_name`, `assets.0.name`. Square brackets select from a list by content rather than by position: `[Product=Stable].Releases[Platform=Windows,Architecture=x64].ProductVersion`. Empty = the whole response is treated as text |
| `source.checkXml` | the same for XML, with slashes and **without namespaces**: `entry/properties/Version`. A final `@name` reads an attribute, and square brackets select by attribute: `bundle[id=Editor.x64]/update@version`. Can't be combined with `checkJson`. There's no separate key for YAML; use `checkRegex` on the plain text instead |
| `source.checkRegex` | extracts group 1 from the result, e.g. `v?([0-9.]+)` for GitHub tags with a leading `v`, or `([0-9.]+)` for `140.16.0esr`. Empty = value unchanged |
| `source.checkReplace` | rearranges the match, written as in `re.sub`: `\1` and `\2` stand for the bracketed groups from `checkRegex`. For cases where the unwanted part is in the **middle** of the number. Empty = group 1 is used unchanged |
| `source.checkPick` | `first` (default) or `highest`: with several matches of `checkRegex`, the one with the highest version number. For the vendor's directory listings, which are sorted by character (`7.4.1, 7.4.10, 7.4.16, 7.4.2`), so the newest version is neither first nor last |
| `detect.displayName` | search pattern for the uninstall registry; `*` allowed at the start or end |
| `detect.msiProductCode` | overrides the code from `probe.json` |
| `detect.exePath` | fallback if there's no registry entry |
| `detect.versionCommand` | PowerShell one-liner that prints the installed version. For programs **without** an uninstall entry, such as Defender updates. Evaluated before the registry lookups. Must not contain anything of the form `$Name$`, because opsi-script would read that as one of its own variables. For `treiberpaket`, the type brings its own command (looking in the driver store); a custom one takes precedence |
| `detect.targetBuild` | cumulative updates only: the Windows build number the update leaves behind, e.g. `26200.9168`. Takes precedence over the two below |
| `detect.packageName` | preferred for any other `.msu`: the full CBS package identity `Name~PublicKeyToken~Architecture~Language~Version` from the MSU's metadata. Installed means exactly this package is in the `Installed` or `Superseded` state. The build checks the form |
| `detect.kb` | the fallback for an `.msu` without a package identity: `KB5120708`. The client uses `Get-WindowsPackage -Online` to ask whether this package is in the `Installed` or `Superseded` (replaced by a newer update) state. If the query fails, the update is installed |
| `detect.mode` | sets the detection method by hand: `osbuild`, `kb`, `package`, `bios`, or empty. Normally unnecessary, because it follows from `targetBuild`, then `packageName`, then `kb`; for `delldup` it's `bios` (Win32_BIOS against `source.version`) |
| `install.msiProperties` | MSI properties, e.g. `ALLUSERS=1`. Only for `msi` and `advancedmsi`; fixed in the call at build time. Names in upper case, or msiexec ignores them |
| `install.addLocal` | default of the `features` property; on the client `ADDLOCAL=…` (MSI) or `/COMPONENTS="…"` (Inno). Empty = the installer's default set |
| `install.setupType` | Inno only: default of the `setup_type` property, e.g. `"client"`. If there's no entry, the setup uses its default type. Features from `install.addLocal` take precedence. Unknown names make the build stop |
| `install.tasks` | Inno only: default of the `tasks` property. If the entry is **missing**, the setup decides. `["desktopicon"]` → `/TASKS="desktopicon"`. `[]` → explicitly no tasks (`/MERGETASKS="!…"` with all tasks). Unknown names make the build stop |
| `install.args` | appended unchanged to the end of the call on the client. For every type with an installer call except `generic`, where `command` is already the whole line. Only applies to installation; for uninstalling there's `uninstall.command` |
| `install.environment` | environment variables for the installer only, e.g. `environment = { FOO = "bar" }`. The installer then runs through `cmd.exe`. Not for `msi`, `advancedmsi`, or `msu`; more on this under the *Installeraufruf* (installer call) tab |
| `install.command` | complete command line for `type = "generic"` |
| `install.exitCodesOk` | exit codes that count as success. Whatever the installer type itself recognizes as success applies too, for example 259 for `treiberpaket` |
| `install.blockingProcesses` | programs that mustn't be running beforehand (`.exe` optional); they block the **installation**. What this means on the client is explained under *Blocking programs* in 11.3 |
| `install.rebootBlockingProcesses` | **default** of the `reboot_blocking_processes` property: programs for which there's **never** an automatic restart. Overrides any `reboot_policy`. Can be changed per client in configed without rebuilding. Not to be confused with the row above: this list only blocks the **restart**, not the installation |
| `install.minSpaceMB` | free disk space required |
| `uninstall.command` | custom uninstall instead of the one determined automatically. For `treiberpaket`, the type brings its own (`pnputil /delete-driver`) |
| `uninstall.possible` | `false` for products where the *Deinstallieren* (uninstall) action can't achieve anything: Windows updates, flashed firmware, the Defender platform. It then reports a failure rather than silent success. Pre-set from the installer type (`msu` and `delldup` are `false`) |
| `install.overinstall` | `true` if the previous version should **not** be removed first when updating. Pre-set from `uninstall.possible`: whatever can't be removed is installed over; for `treiberpaket`, `true` is the default. Can be set individually for products such as Edge that can be removed but whose installer handles updates itself |
| `uninstall.note` | the reason that then appears in the log. Without it, you only read *that* it isn't possible |
| `[[dependency]]` | dependency on another product; for the fields, see section 5. As many as you like |
| `[[payload]]` `from` / `to` | source subfolder under `payload/` and target path on the client; as many as you like |
| `post.services` / `post.tasks` | services and scheduled tasks to disable |
| `post.payload_target` | where the contents of `payload/` are copied to (older form; can't be combined with `[[payload]]`) |
| `post.icon_name` / `icon_target` / `icon_working_dir` | desktop shortcut (not the image in the installation window; that's `product.icon`) |
| `[[pre.registry]]` | registry entries **before** installation, set just before the installer runs (and before any previous version is removed). Only if an installation actually takes place. Same fields as `[[post.registry]]` |
| `[[post.registry]]` | registry entries **after** installation; for the fields, see below |
| `[[pre.command]]` | PowerShell **before** installation, for example to move something out of the way. For the fields, see below |
| `[[post.command]]` | PowerShell **after** installation, for example to bring back whatever was moved out of the way, optionally even after a failure |
| `cleanup.paths` / `cleanup.registry` | leftovers removed after uninstalling |
| `[property_defaults]` | changes the default value of a standard property for this product |
| `[[property]]` | an additional property of the product's own: `type` (`unicode` or `bool`), `name` (lower-case letters, digits, `_`), `description`, `default`, `values`, `multivalue`, `editable`, `required` (empty → `failed`, `unicode` only). `default = ""` means no default |
| `install.property_args` | arguments with values from the product's own properties, e.g. `['SERVER="{property:zabbix_server}"']`. Each entry is dropped entirely if a property in it is empty; see *Your own properties in the installer call* in section 3.4 |

**Fields of `[[pre.registry]]` and `[[post.registry]]`:**

```toml
[[post.registry]]
key       = "HKEY_LOCAL_MACHINE\\SOFTWARE\\Policies\\Mozilla\\Firefox"
name      = "DisableAppUpdate"     # "" = the key's (Default) value
type      = "dword"                # string, expandstring, dword, qword, multistring, binary
value     = 1
view      = "64"                   # "64" (default) or "32" - the 32-bit branch (WOW6432Node)
uninstall = "remove"               # "remove" (default) or "keep"
```

| `type` | `value` |
|---|---|
| `string` | text. Always written as `REG_SZ`, even if it contains a `%` |
| `expandstring` | text with environment variables, `REG_EXPAND_SZ` |
| `dword` / `qword` | number, decimal or as `"0x…"` |
| `multistring` | list: `["A", "B"]`, with no `\|` in the entries |
| `binary` | two-digit hex numbers separated by spaces: `"00 01 0F"` |

* **When uninstalling**, the package removes every value with `uninstall = "remove"` again. Only
  the value, never the whole key, because values from other packages may be there. This doesn't
  happen when updating. If two packages share a value (Firefox and Firefox ESR setting the same
  policy, say), the package that should keep it gets `uninstall = "keep"`.
* **Checked at build time and when analysing:** unknown fields, mistyped types, numbers out of
  range, double quotation marks in the name or value (opsi-script has no way of writing them),
  and `HKEY_CURRENT_USER`. That would be the registry of the SYSTEM account that opsi-script runs
  under. User settings belong under `HKEY_LOCAL_MACHINE\SOFTWARE\Policies` as a policy.

**Fields of `[[pre.command]]` and `[[post.command]]`:**

```toml
[[pre.command]]
name     = "Alte Konfiguration beiseitelegen"   # appears in the log like this
on_error = "fail"                               # "fail" (default) or "warn"
run      = '''
$ziel = "$env:ProgramData\Beispiel\alt"
if (Test-Path "$env:ProgramData\Beispiel\config") {
    Move-Item "$env:ProgramData\Beispiel\config" $ziel -Force
}
'''

[[post.command]]
name     = "Konfiguration zurueckholen"
when     = "always"                             # "success" (default) or "always"
on_error = "warn"
run      = '''
$quelle = "$env:ProgramData\Beispiel\alt"
if (Test-Path $quelle) { Move-Item $quelle "$env:ProgramData\Beispiel\config" -Force }
'''
```

(The names mean ‘put old configuration aside’ and ‘bring configuration back’.)

* **When:** both only run if an installation actually takes place. `[[pre.command]]` runs just
  before the installer (after `[[pre.registry]]` and before any previous version is removed), and
  `[[post.command]]` after the follow-up steps. With `when = "always"`, an after-command runs
  **even after a failure**, for anything a before-command moved out of the way. The commands run in
  the order they appear in the file.
* **Errors:** a command counts as failed if its exit code isn't 0. `$ErrorActionPreference = "Stop"`
  is put in front, so a failing cmdlet aborts the command (exit code 1). With
  `on_error = "fail"`, the package ends `failed`; before installation, no further commands run
  after that, and nothing is installed. With `"warn"`, a warning goes into the log and things
  carry on.
* **Exit codes of external programs** aren't treated as errors by PowerShell on their own. Where
  it matters, pass them on explicitly:
  `robocopy … ; if ($LASTEXITCODE -ge 8) { exit $LASTEXITCODE }` (for robocopy, 1 to 7 mean
  ‘successful’).
* **Output:** whatever the command prints appears line by line in the opsi log.
* **Notation:** ideally put `run` in `'''…'''`, where backslashes stay as they are. In `"""…"""`,
  `\` would be an escape character, and every path would need `\\`.
* **Context:** the command runs as SYSTEM in 64-bit PowerShell. `$env:USERPROFILE` is SYSTEM's
  profile, not a user's.
* **Limits:** `run` may be no longer than 10,000 characters, because the Windows command line is
  limited. No quotation marks in `name`. Anything is allowed in the command itself, including
  `"`, `'`, and `$`, because it's passed in encoded form and never read as opsi-script.

### 11.2 Installer types

| `source.type` | What for |
|---|---|
| `msi` | Windows Installer, `msiexec /i … /qn` |
| `advancedmsi` | Advanced Installer as an EXE wrapper round an MSI |
| `inno` | Inno Setup. *Analysieren* reads the components and tasks from the setup (6.0 and later) |
| `nsis` | Nullsoft Install System |
| `installshield` | InstallShield, MSI-based (`/s /w /v"/qn"`) |
| `installshield-pftw` | PackageForTheWeb extractor round an InstallShield installation. Doesn't know `/v`; switches for the inner setup go after `/a` |
| `selfextract` | EXE that runs silently by itself and takes no switches (the Defender updater, for example) |
| `generic` | any call; `install.command` is required |
| `files` | no installer; only rolls out `payload/`; see section 5 |
| `msu` | Windows update; see [docs/windows-11-updates.md](windows-11-updates.md) (German) and section 7 |
| `delldup` | Dell Update Package (BIOS/firmware). In two stages: stage the update, restart according to `reboot_policy`, then check `Win32_BIOS` against `source.version`. `source.version` is required. See [docs/dell-bios-updates.md](dell-bios-updates.md) (German) |
| `treiberpaket` | **driver package (.inf files).** The whole `files/` folder, including subfolders, goes into the package; it's installed with `pnputil /add-driver … /install`, bypassing the vendor's setup. Detection and removal use the Windows driver store. See [docs/inf-treiberpakete.md](inf-treiberpakete.md) (German) |

In the confirmation window, the same list appears as hover text on the *Installertyp* (installer
type) field.

Adding a new type means adding an entry to `INSTALLER_TYPES` in `bin/build/generate.py`. The
details are in the [README](../README.md).

### 11.3 Properties in every package

These properties exist in every product and can be set per client or group.

| Property | Default | Effect |
|---|---|---|
| `existing_install` | `version_check` | `version_check`: the same or a newer version is skipped, an older one is removed and reinstalled · `force`: always remove and reinstall (including downgrades) · `keep`: never touch an existing installation |
| `features` | default from the package | choice of program features; the possible values come from the installer |
| `desktop_icon` | `false` | desktop shortcut for all users |
| `disable_autoupdate` | `true` | switch off the vendor's updater |
| `kill_running_processes` | `false` | end blocking programs instead of stopping; see below |
| `kill_wait_seconds` | `120` | grace period before programs are killed: `0`, `60`, `120`, `300`, or `600` |
| `reboot_blocking_processes` | from the package | programs for which there's **never** an automatic restart. Default from `install.rebootBlockingProcesses`, can be changed per client here |
| `reboot_policy` | `suppress` | `suppress` · `allow` · `strict` |
| `debug_logging` | `false` | detailed log |
| `copy_to_local` | `false` | copy the installer files locally first, then install from there |

**Blocking programs.** If one of the programs from `install.blockingProcesses` is running at the
start, everything else depends on `kill_running_processes`:

| | What happens on the client |
|---|---|
| `false` (default) | The package stops and names all the programs in the way. Nothing is ended and nothing is installed |
| `true`, someone is logged on | The user is warned (see below). If they close the programs, it carries on straight away; otherwise, whatever is still running is ended after `kill_wait_seconds` |
| `true`, nobody logged on | Programs are ended straight away, with no grace period, because there's nothing to save |

Programs are ended with `Stop-Process -Force`, i.e. **killed**: the process doesn't receive a
`WM_CLOSE` and so doesn't ask whether to save. That's exactly what the grace period is for: during
that time, users can save their work and close the program themselves. Closing it gently isn't
technically possible, because opsi-script runs as `SYSTEM` in session 0 and can't reach the
windows in the user's session.

**The warning goes out in two ways**, because neither alone is guaranteed to arrive:

* as a **status line in the opsi-script window**, where ‘Installiere …’ (installing …) normally
  appears and where `product.icon` is shown too. Whether the user sees this window is decided by
  the event option `action_processor_desktop` in `opsiclientd.conf`: with `current`, it's on
  their desktop; with `winlogon`, it's on the logon desktop and so out of sight;
* as a **pop-up in their session** via `msg.exe`, regardless of the desktop. Windows Home doesn't
  have `msg.exe`; there, the status line is all you get, without any message.

Both are just notices, not questions: there's nothing to confirm, and the package doesn't wait
for any input. A dialogue waiting for an answer would hang on the wrong desktop for ever.

**The grace period is an upper limit, not a fixed wait.** As soon as the last blocking process
has gone, it carries on. So someone who saves their document after ten seconds and closes the
program doesn't hold up the installation for two minutes. The pop-up may stay on screen until it
disappears by itself or is clicked away.

Afterwards, it checks whether everything really has ended. If something is still running, the
package reports `failed` with the names, rather than letting the installer run into a
meaningless exit code.

For Inno setups only, two more are added, as far as the setup knows them:

| Property | Default | Effect |
|---|---|---|
| `setup_type` | from `install.setupType`, otherwise `installer_default` | setup type, e.g. `full` or `client`. If `features` is set, its selection applies |
| `tasks` | from `install.tasks`, otherwise `installer_default` | multiple choice of tasks. `installer_default`: as the setup intends · individual tasks: exactly those · nothing selected: none |

### 11.4 Command line

```bash
python bin\win\probe.py [product ...]
```

```bash
python bin\win\fetch.py [product ...]
```

```bash
python bin\win\versioncheck.py [product ...]
```

Asks the vendor and writes `check.json`; with no arguments, for all products that have a
`checkUrl` or a download rule (`urlRegex`).

```bash
python bin\win\downloadurl.py notepadplusplus
```

Shows what *Von URL laden* would do, without downloading or writing anything: the page, the
`urlRegex` matches, the chosen match, the finished address, and its headers (target, file name,
type, size). This is how you test an expression.

```bash
python bin\win\versioncheck.py --suche firefox
```

Searches the Evergreen catalogue for a check address.

```bash
python bin\win\versionsearch.py https://vendor.example/download 3.72.0
```

Searches the page (and what belongs to it) for that version and prints the rules that lead to
it, each already checked: the same search as the *Seite durchsuchen* button. Instead of an
address you can give a product id; the address then comes from its `checkUrl` and the version
from `probe.json`.

```bash
python bin\win\newproduct.py brother-pt-9700pc-driver --file D:\treiber\bsp970v.inf
```

Creates a product, here a driver package; the `.inf`'s whole folder is taken over. With
`--url <address>` instead of `--file`, the file is downloaded.

```bash
python bin\win\msuimport.py --list
```

```bash
python bin\win\msuimport.py --produkt win11-25h2-cumulative D:\updates\lcu.msu
```

For an update without a target build number (here the KB number is passed explicitly):

```bash
python bin\win\msuimport.py --produkt win11-dotnet --version 2026.10.15 --kb KB5120708 D:\updates\dotnet.msu
```

The first file is the explicitly chosen target, and any further files are checkpoint updates.
Derived product details only come from this target file, never from a checkpoint as a substitute.
Missing details have to be passed explicitly. `--kb` without `--build` suppresses a derived
build number. Unless given explicitly, the KB number is taken from the target file's metadata.
The CBS package identity has no switch: it is read from the file, and if there is one, detection
goes by it and the KB number is only metadata.

```bash
python bin\win\opsi_panel.py --cli --products 7zip --all-steps --publish
```

```bash
./bin/build/opsi-build.sh 7zip putty --publish
```

Runs directly on the server. `--bump` exists there too, but it only increases the server's copy,
and the next upload from the panel overwrites it again. The last line
(`OFW-ERGEBNIS erfolgreich=… fehlgeschlagen=…`) is meant for the panel. The panel and the shell
increase the package version by the same validated rules. A whole number written as a string,
such as `version = "4"`, works too and is written back as the number `5`. If there's no whole-number
package version, or the way it's written can't be changed safely, `--bump` reports the product as
failed and doesn't build it. Comments, CRLF line endings, and a missing line break at the end of
the file are kept; example text containing `[package]` isn't changed.

```bash
python -m unittest discover -s tests
```

---

# Deutsch

Diese Anleitung führt dich von null bis zum eingespielten Paket. Was opsi ist, erklärt sie
nicht – nur, was du in diesem Repository tun musst.

---

## 1. Voraussetzungen

**Windows-Arbeitsplatz** (hier wird heruntergeladen, analysiert und gesteuert)

- Python 3.11 oder neuer mit tkinter (ist in der Standardinstallation von python.org dabei).
  Mit Tk 9 (Python 3.14 von python.org) sind die Vergleichszeichen in der Produktliste
  farbig und die Pfeile in den Spaltenüberschriften gezeichnet. Mit Tk 8.6 funktioniert alles
  genauso, nur ohne Farbe und mit dem Pfeil als Schriftzeichen.
- OpenSSH-Client – unter Windows 10/11 schon vorhanden, sonst über *Einstellungen → Apps →
  Optionale Features*
- optional WSL mit `rsync` – dann wird nur übertragen, was sich geändert hat, statt jedes Mal
  alles
- optional 7-Zip – praktisch, um in einen unbekannten Installer hineinzuschauen

**opsi-Server** (hier wird gebaut)

- Ubuntu 24.04 mit Python 3.12
- opsi 4.3, `opsi-makepackage`, `opsi-package-manager` und `opsi-cli` im Pfad
- SSH-Zugang mit Public Key für einen Benutzer, der ins Zielverzeichnis schreiben darf

**Clients**

- Windows 11 x64
- opsi-script 4.12.20 oder neuer

Auf dem Server brauchst du **keine** zusätzlichen Pakete – kein `msitools`, kein `pefile`,
kein TOML-Modul. Die Analyse der Installer läuft unter Windows.

---

## 2. Einmalige Einrichtung

Das machst du genau einmal.

### 2.1 SSH-Schlüssel

Leg einen **eigenen Schlüssel nur für den Paketbau** an. In Windows PowerShell (der PowerShell,
die Windows mitbringt, Version 5.1):

```powershell
ssh-keygen -t ecdsa -a 1000 -b 521 -f "$env:USERPROFILE\.ssh\opsi_paketbau" -C "opsi-paketbau" -N '""'
```

`~\.ssh` funktioniert hier nicht: Windows PowerShell ersetzt `~` nur bei seinen eigenen Befehlen,
nicht bei externen Programmen wie `ssh-keygen`.

Auf vier Angaben kommt es an:

**`-t ecdsa -b 521`**: Der SSH-Dienst des opsi-Servers nimmt nur ECDSA-Schlüssel mit 521 Bit
an. Lass `-b 521` nicht weg: Ohne erzeugt `ssh-keygen` einen ECDSA-Schlüssel mit 256 Bit, und
der Server lehnt ihn ab. Dieser Befehl zeigt die Länge; die Ausgabe muss mit `521` beginnen:

```powershell
ssh-keygen -l -f "$env:USERPROFILE\.ssh\opsi_paketbau.pub"
```

**`-f "$env:USERPROFILE\.ssh\opsi_paketbau"`**: Ohne `-f` schreibt `ssh-keygen` nach
`.ssh\id_ecdsa`. Liegt dort schon dein persönlicher Schlüssel, ist er nach einer einzigen
Rückfrage überschrieben. Ein eigener Dateiname verhindert das.

**`-N '""'`**: Der Schlüssel bekommt keine Passphrase. Das ist hier Absicht, denn alle Aufrufe
laufen mit `BatchMode=yes` und können einen geschützten Schlüssel nicht entsperren. Die
Anmeldung scheitert sonst mit einem irreführenden „Permission denied (publickey)“.

> [!WARNING]
> `-N '""'` stimmt **nur in Windows PowerShell 5.1**. PowerShell 7 reicht die beiden
> Anführungszeichen wörtlich weiter, und der Schlüssel bekommt unbemerkt die Passphrase `""`.
> In PowerShell 7 und in der Eingabeaufforderung schreibst du stattdessen `-N ""`. (In Windows
> PowerShell 5.1 scheitert `-N ""` mit „option requires an argument -- N“ und legt nichts an.)
> `$PSVersionTable.PSVersion` zeigt, in welcher PowerShell du bist.

**`-a 1000`**: Die Zahl der KDF-Runden, die eine Passphrase gegen Durchprobieren schützen. Ohne
Passphrase wirkt sie nicht; sie zählt erst, wenn du eine setzt.

Wenn du doch eine Passphrase willst, geht das auch. Dann muss der Schlüssel im ssh-agent
liegen:

```powershell
ssh-add "$env:USERPROFILE\.ssh\opsi_paketbau"
```

Dafür muss der Dienst *OpenSSH Authentication Agent* laufen.

Außerdem ignoriert ssh einen privaten Schlüssel, den andere Benutzer lesen können („UNPROTECTED
PRIVATE KEY FILE“). Unter Windows passiert das, wenn der Schlüssel Rechte von einem Ordner erbt,
den die Gruppe *Benutzer* lesen darf. Dieser Befehl beschränkt den Schlüssel auf dein Konto:

```powershell
icacls "$env:USERPROFILE\.ssh\opsi_paketbau" /reset
icacls "$env:USERPROFILE\.ssh\opsi_paketbau" /inheritance:r /grant:r "${env:USERNAME}:F"
```

Der Verbindungstest im Panel unterscheidet diese Fälle (Passphrase, zu offene Rechte,
Schlüssel nicht lesbar) und sagt dir im Klartext, was zu tun ist.

### 2.2 Projektname und Produkt-Präfix festlegen

`conf/framework.toml` gilt für **beide** Seiten, das Panel unter Windows und den Bau auf dem Server:

```toml
[framework]
name    = "opsi-Paketbau"
version = "1.3.0"

[products]
prefix = "intern_"

[depot]
path = "/var/lib/opsi/depot"
```

Name und Version stehen im Fenstertitel des Panels und im Protokoll beim Start.

Das **Präfix** wird allen Produkt-IDs in opsi vorangestellt: Aus `products/firefox/` mit
`id = "firefox"` wird auf dem Server das Produkt `intern_firefox`. Verzeichnisse und
`product.toml` bleiben, wie sie sind; das Präfix steht nur an dieser einen Stelle.

Wozu das Ganze? Auf dem Depot liegen auch die Produkte von opsi selbst (`opsi-client-agent`,
`javavm` …). Erst am Präfix sieht man, welche Produkte aus diesem Repository stammen, und genau
danach filtert *Serverstand abrufen*.

> **Vor dem ersten Bauen festlegen.** Die Produkt-ID ist in opsi die Identität eines Produkts.
> Änderst du das Präfix später, bleibt ein schon verteiltes Produkt auf den Clients unter der
> alten ID installiert und muss von Hand entfernt werden.

Lässt du das Präfix leer, ist die Funktion abgeschaltet.

**Ein eigenes Präfix, ohne es zu versionieren.** Soll das Präfix deines Depots nicht im
Repository stehen, gehört es in eine `conf/framework.local.toml` neben `conf/framework.toml`:

```toml
[products]
prefix = "firma_"
```

Die Datei steht in `.gitignore`, wird aber genau wie `conf/framework.toml` auf den Server übertragen,
denn dort wird gebaut, und dort zählt das Präfix. Löschst du sie, verschwindet sie beim
nächsten Abgleich auch auf dem Server. Welches Präfix gilt, zeigt das Panel beim Start an.

Überschreiben lassen sich nur Werte aus `[products]` und `[depot]`, nur Schlüssel, die es in
`conf/framework.toml` gibt, und nur mit demselben Typ. Ein Tippfehler wie `prefx` ist deshalb ein
Fehler: Panel und Bau brechen mit einer Meldung ab, statt still mit dem versionierten Präfix zu
bauen – für opsi wäre das ein anderes Produkt. `[framework]` (Name, Version) ist auf jedem
Rechner gleich und lässt sich nicht lokal ändern.

Bei bestehenden Installationen funktionieren `framework.toml` und `framework.local.toml`
im Projektwurzelverzeichnis sowie `bin/win/config.toml` weiterhin. Für die Umstellung kannst
du vorhandene lokale Dateien nach `conf/` verschieben, ohne andere Dateien zu überschreiben.
Liegt dieselbe Konfigurationsdatei am alten und am neuen Ort, wird der Konflikt gemeldet:
Prüfe die Einstellungen und entferne die nicht benötigte Kopie. Die Framework-Dateien
dürfen auf den Server, `config.toml` bleibt dagegen lokal.

### 2.3 Konfiguration anlegen

Für eine neue Installation die versionierte Vorlage kopieren:

```bash
copy conf\config.example.toml conf\config.toml
```

Ist bereits eine `bin/win/config.toml` vorhanden, verschiebe stattdessen diese Datei und
behalte deine Einstellungen, statt eine zweite Konfiguration anzulegen.

In `conf/config.toml` mindestens diese vier Werte eintragen:

```toml
[server]
host        = "opsi.firma.lan"
user        = "opsiadmin"
remote_path = "/home/opsiadmin/opsi-framework"
identity_file = "~/.ssh/opsi_paketbau"
```

Die Datei steht in `.gitignore` und bleibt auf deinem Rechner.

**Quelladresse für WSL (optional).** Hat WSL mehrere lokale IP-Adressen und nimmt für den
Server die falsche, trägst du unter `[server]` zum Beispiel `wsl_source_ip = "192.168.201.2"`
ein. Die Adresse muss es in WSL geben, und sie muss zu einer ausdrücklich gesetzten
`address_family` passen. Ohne den Eintrag wählt WSL selbst. Die Einstellung betrifft nur SSH
auf dem rsync-Weg über WSL; Windows-SSH und der Archivweg bleiben, wie sie sind. Routen werden
nicht verändert, und sudo wird nicht aufgerufen. Welche Adressen WSL hat, zeigt
`wsl -e ip -j address show`.

### 2.4 Proxy – nur falls nötig

**Normalerweise musst du hier nichts tun.** Der Download liest den Windows-Systemproxy selbst
aus der Registry, also dieselbe Einstellung, die auch dein Browser benutzt.

Eintragen musst du nur in zwei Fällen etwas, und die erkennst du an der Fehlermeldung:

| Fehlermeldung beim Download | Ursache | Eintrag in `config.toml` |
|---|---|---|
| „Der Name konnte nicht aufgelöst werden“, obwohl der Browser funktioniert | im Browser ist ein PAC-Skript eingetragen, und das findet die Auswertung der Registry nicht | `[proxy] https = "http://proxy:3128"` |
| `CERTIFICATE_VERIFY_FAILED` | der Proxy bricht HTTPS auf | `[proxy] ca_bundle = "C:\\pfad\\firmen-ca.pem"` |

Verlangt der Proxy eine NTLM-Anmeldung, kann sich das Werkzeug nicht anmelden. Dann lädst du die
Datei im Browser herunter und legst sie von Hand ab; ab Schritt 3.4 läuft alles ganz normal
weiter.

**Grenzen beim Herunterladen.** Ein Download darf höchstens 8 GiB groß sein und samt
Wiederholungen höchstens eine Stunde dauern. Bricht eine große Datei an einer langsamen Leitung
mit „Gesamtlaufzeit des Downloads ueberschritten“ ab, kannst du beide Grenzen in `config.toml`
unter `[download]` mit `max_bytes` und `max_seconds` hochsetzen. Leitet eine `https://`-Adresse
auf `http://` oder ein anderes Protokoll weiter, wird das abgelehnt, sonst käme die Datei
ungeschützt an. Zugangsdaten für den Proxy erscheinen in keinem Protokoll und in keiner
Fehlermeldung.

**Anfragelimit von GitHub.** Für Abfragen an `api.github.com` gilt ohne Anmeldung ein festes
Limit von 60 Anfragen pro Stunde und öffentlicher IP-Adresse (`X-RateLimit-Remaining: 0`). Ist
es erreicht, trägst du in `conf/config.toml` unter `[github]` ein persönliches Token ein
oder setzt die Umgebungsvariable `GITHUB_TOKEN`:

```toml
[github]
token = "ghp_..."
```

Das Token geht nur an `api.github.com`, als `Authorization: Bearer ...`. Leitet GitHub auf
einen anderen Rechner weiter, wird es nicht mitgeschickt. Antwortet GitHub mit 401, ist das
Token abgelaufen, widerrufen oder falsch eingetragen. Die Meldung nennt dann, woher es kam
(`config.toml` oder `GITHUB_TOKEN`), aber nie das Token selbst.

### 2.5 Schlüssel auf dem Server hinterlegen und prüfen

Panel starten:

```bash
python bin\win\opsi_panel.py
```

Im Alltag reicht ein Doppelklick auf `opsi_panel.pyw` im Projektwurzelverzeichnis: derselbe Code,
nur ohne das leere Konsolenfenster daneben. Der bisherige Starter `bin\win\opsi_panel.pyw`
funktioniert weiterhin. Die `.py` brauchst du für den Betrieb ohne Fenster (`--cli`) und
immer dann, wenn du die Ausgabe mitlesen willst.

Im Menü *Server* → *Public Key anzeigen* den Schlüssel kopieren und auf dem Server in
`~/.ssh/authorized_keys` eintragen. Dann *Server* → *Verbindung testen*. Windows-SSH muss in
Ordnung sein; auf dem rsync-Weg wird zusätzlich WSL-SSH samt rsync auf beiden Seiten geprüft:

```
[1/2] Windows-SSH nach opsiadmin@opsi.firma.lan
      Windows-SSH: in Ordnung
[2/2] WSL-SSH fuer rsync nach opsiadmin@opsi.firma.lan
      WSL-SSH/rsync: in Ordnung
```

Auf dem Archivweg fällt die WSL-Prüfung weg, und es bleibt ein Schritt. Dass Windows-SSH
funktioniert, heißt noch nicht, dass der Server auch aus WSL erreichbar ist. Der WSL-Test
kopiert keine Schlüssel und startet keinen Abgleich. Mit `wsl_key_copy = true` muss die Kopie
des Schlüssels in WSL schon vorhanden sein; fehlt sie, sagt der Test das ausdrücklich. Das
Hochladen legt diese Kopie weiterhin selbst an. Hostschlüssel in WSL werden genauso behandelt
wie beim Hochladen; WSL führt dafür eine eigene `known_hosts`, getrennt von Windows.

Mit `internet_test = true` unter `[proxy]` in `conf/config.toml` prüft der Test als letzten
Schritt zusätzlich, ob `https://www.google.com/` über den Proxy erreichbar ist
(`Internetzugang ueber: …`). Das ist standardmäßig aus, weil es am Rechner ohne Internet jedes
Mal in eine Zeitüberschreitung liefe.

Meldet SSH sofort einen Fehler, statt zu hängen, ist das Absicht: Es wird grundsätzlich nie nach
einem Passwort gefragt. Fast immer fehlt dann nur der Schlüssel auf dem Server.

Vor **jeder** SSH-Verbindung, nicht nur beim Test, prüft das Panel den privaten Schlüssel: Gibt
es die unter `identity_file` genannte Datei nicht, hat sie eine Passphrase oder können andere
Benutzer sie lesen, bricht die Aktion mit einer Meldung ab, die Ursache und Abhilfe nennt. Ohne
diese Prüfung meldete SSH nur „Permission denied (publickey)“ und Rückgabewert 255.

**Beim ersten Serverzugriff je Sitzung und Ziel** gleicht das Panel die Werkzeuge ab: `bin/`,
`common/`, `conf/framework.toml` und, falls vorhanden, `conf/framework.local.toml` werden übertragen,
wenn sie sich vom Stand auf dem Server unterscheiden – Produkte nicht. Im Protokoll steht nur
dann etwas, wenn wirklich etwas übertragen wurde. Ohne Verbindung zum Server bleibt der Abgleich
stumm; ein fehlender oder unbrauchbarer Schlüssel wird aber gemeldet, denn der behebt sich nicht
von selbst.

**Erklärungen:** Hältst du die Maus über einen Knopf, ein Feld oder eine Spaltenüberschrift,
erscheint nach kurzer Zeit eine Erklärung neben dem Mauszeiger und gleichzeitig in der
Statusleiste.

---

### 2.6 Eigene Produkte: das Produkte-Repository

`products/` gehört **nicht zu diesem Repository.** Dort liegt, was *du* auf *deinem* opsi-Server
ausrollst, und das wechselt ständig. Es ist der Klon deines eigenen Repositorys, und das Framework
ignoriert es vollständig. Ohne es startet das Panel trotzdem: Die Liste ist leer, und das
Protokoll sagt, wo man Produkte herbekommt.

**Neu anfangen.** Entweder eines der drei Beispiele aus `examples/` nach `products/<id>/`
kopieren (siehe `examples/README.md`), mit *Neues Paket anlegen* ein Produkt erzeugen oder ein
vorhandenes Produkte-Repository klonen:

```bash
git clone <adresse-deines-produkte-repositorys> products
```

Das klappt nur in einen Ordner, den es noch nicht gibt oder der leer ist - das Framework liefert
deshalb keinen Ordner `products/` mehr mit. Installer unter `files/` werden **nicht** versioniert
(groß und wiederzubeschaffen), `payload/` auch nicht, bis auf eine von Hand geschriebene
`payload/policies.json`. Diese `.gitignore` gehört in die Wurzel des Produkte-Repositorys:

```
# Alles ausser den kleinen Textdateien bleibt draussen.
/*/*
!/*/product.toml
!/*/probe.json
!/*/check.json
!/*/version.json
!/*/payload/
/*/payload/*
!/*/payload/policies.json
```

**Passende Framework-Version.** Neue Schlüssel in `product.toml` kommen mit dem Framework (zuletzt
`packageName` und `mode = "package"`). Damit ein altes Framework das sagt, legst du im
Wurzelverzeichnis des Produkte-Repositorys eine `products.toml` an:

```toml
[products]
requires_framework = "1.3.0"
```

Das Panel vergleicht sie beim Start mit `version` aus `conf/framework.toml` (als Zahlen, 1.10 ist also
höher als 1.3) und warnt, wenn das Framework älter ist. Die Datei ist freiwillig; abgebrochen
wird nichts.

**Einen Rechner umstellen, der seine Produkte heute in diesem Repository hat.** Die Reihenfolge
zählt. Bevor du den Commit holst, der `products/` aus diesem Repository nimmt (git würde die
Produktdateien in deinem Arbeitsverzeichnis löschen), machst du aus dem Ordner ein eigenes
Repository, an Ort und Stelle - die Installer bleiben liegen:

```bash
# 1. In diesem Repository: die Historie von products/ abspalten (ändert nichts)
git subtree split --prefix=products -b products-historie

# 2. products/ zu einem eigenen Repository machen
cd products
git init -b main
git fetch .. products-historie
git reset FETCH_HEAD            # Arbeitsdateien bleiben, der Index passt zur Historie
git rm -q .gitkeep              # stünde "git clone" jetzt im Weg
# die .gitignore von oben und eine products.toml anlegen, dann:
git add .gitignore products.toml
git commit -m "Produkte-Repository: .gitignore, products.toml"

# 3. Das entfernte Repository anlegen, dann:
git remote add origin <adresse>
git push -u origin main

# 4. Zurück im Framework-Repository: jetzt ist das Pullen sicher
cd ..
git branch -D products-historie
git pull
```

**Jeder weitere Rechner** (etwa das Staging-System): erst `products/` sichern, dann den Ordner mit
demselben Remote verbinden. Eigene Änderungen bleiben, die `.gitignore` kommt zurück:

```bash
cd products
git init -b main
git remote add origin <adresse>
git fetch origin
git reset origin/main
git checkout -- .gitignore products.toml
```

`git status` zeigt dann nur, was vom Remote abweicht. Änderungen an Produkten committest und
pushst du ab jetzt aus `products/`, nicht aus dem Framework-Repository.

## 3. Ein neues Programm paketieren

Als Beispiel dient Notepad++.

### 3.0 Der schnelle Weg: *Neues Paket anlegen*

<img src="images/neues-paket.png" alt="Dialog Neues Paket anlegen" width="460">

Dafür gibt es im Panel einen eigenen Knopf. Du gibst eine Produkt-ID an und wählst entweder eine
Adresse oder eine Datei, die du schon hast:

```
Produkt-ID:  notepadplusplus
( ) Von dieser Adresse laden:  https://github.com/…/npp.8.9.8.Installer.x64.msi
( ) Diese Datei verwenden:     [Durchsuchen …]
```

Die Datei wird heruntergeladen bzw. kopiert, als `files/<produkt-id>-x64.msi` abgelegt und
analysiert, und daraus entsteht eine `product.toml`. **Bei einer MSI lässt sich das Ergebnis
meistens schon bauen**: Name, Version, Installertyp, ProductCode und sogar `detect.displayName`
stehen darin. Offen bleiben nur Beschreibung, blockierende Prozesse und Aufräumpfade; sie sind
mit `TODO` markiert und im Protokoll aufgelistet.

Woher der DisplayName kommt: Windows trägt in die Uninstall-Registry die MSI-Eigenschaft
`ARPDISPLAYNAME` ein und, wenn es die nicht gibt, `ProductName`. Genau diese Regel wird
nachgebildet, die Versionsangabe abgeschnitten und ein `*` angehängt. Aus
`7-Zip 25.01 (x64 edition)` wird so `7-Zip*`.

**Bei einer EXE bleibt `detect.displayName` leer.** Dafür gibt es keine verlässliche Quelle, das
Feld musst du selbst ausfüllen. Wie das geht, steht in Schritt 3.3.

**Ein ZIP-Archiv, in dem der Installer steckt**, funktioniert auf beiden Wegen: Enthält es genau
eine `.msi`, `.exe` oder `.msu`, wird sie ausgepackt und wie oben abgelegt. Sind es mehrere,
bricht das Anlegen ab und nennt sie alle. Dann packst du das Archiv von Hand aus und wählst die
gewünschte Datei. Mehr dazu in Abschnitt 4 unter *Der Installer steckt in einem ZIP-Archiv*.

**Ein Treiberpaket (.inf-Dateien)** legst du genauso an: *Diese Datei verwenden* und die `.inf`
auswählen. Übernommen wird dann nicht nur diese eine Datei, sondern der ganze Ordner, in dem sie
liegt, samt Katalog und Unterordnern; die `.inf` behält dabei ihren Namen. Version, Hersteller
und Geräte stehen in der `.inf`. Einzelheiten in [docs/inf-treiberpakete.md](inf-treiberpakete.md).

**Ist die Datei gar kein Installer, sondern ein Archiv, das sich nur selbst auspackt**
(Hersteller liefern Treiber gern als „WinZip Self-Extractor“), steht im Protokoll, was darin
steckt und wie es weitergeht, zum Beispiel „darin steckt ein Treiberpaket: …/bsp970v.inf (Klasse
Printer, Version 1.3.0.0)“. Dann packst du es aus und legst das Produkt mit dem Inhalt neu an.

**Adressen, denen man die Datei nicht ansieht**, funktionieren trotzdem. Es gibt drei Fälle:

| Adresse | Was passiert |
|---|---|
| endet auf `.msi` / `.exe` | wird direkt verwendet |
| Downloadseite mit eingebetteter Adresse, z. B. `adoptium.net/de/download?link=…` | die Adresse aus dem Parameter wird genommen, denn die Seite selbst liefert nur HTML |
| kein Hinweis im Pfad, z. B. `api.adoptium.net/v3/installer/latest/21/…` | der Server wird gefragt; er nennt den Dateinamen im Kopf `Content-Disposition` |

Der dritte Fall ist der interessanteste, weil solche Adressen **keine Versionsnummer enthalten**
und deshalb über alle Releases hinweg gültig bleiben. Für Adoptium zum Beispiel:

```
https://api.adoptium.net/v3/installer/latest/21/ga/windows/x64/jre/hotspot/normal/eclipse
```

Bietet ein Hersteller so etwas an, ist das einer Adresse mit Versionsnummer immer vorzuziehen.
Dann funktioniert *Von URL laden* auch beim nächsten Update noch.

Zwei Dinge verschweigt der Generator absichtlich nicht. Enthält die Adresse eine Versionsnummer
(wie bei Release-Links auf GitHub), ist sie mit dem nächsten Release des Herstellers tot. Das
steht als Warnung in der erzeugten Datei, und in der Produktliste zeigt die Spalte *URL* ein
oranges „!“. Abhilfe schafft *Produkt → Download-Adresse einrichten …*, siehe *Download-Adressen,
die nicht veralten* in Abschnitt 4. Und ist die Versionsangabe der Datei unbrauchbar
(selbstentpackender Installer, siehe 3.4), steht dort ein TODO, statt dass sie stillschweigend
übernommen wird.

Die folgenden Abschnitte beschreiben denselben Weg von Hand. Das hilft zu verstehen, was der
Generator erzeugt hat, und ist unverzichtbar für alles, was er nicht wissen kann.

### 3.1 Produktverzeichnis anlegen

```bash
mkdir products\notepadplusplus\files
```

(`products/` ist dein eigener Klon, siehe 2.6; `mkdir` legt den Ordner auch an, wenn es ihn noch
nicht gibt.)

Der Verzeichnisname ist die opsi-Produkt-ID: nur Kleinbuchstaben, Ziffern und Bindestriche.

### 3.2 Installerdatei ablegen

Lade die Datei herunter und lege sie nach `products/notepadplusplus/files/`.

**Wichtig: die Version aus dem Dateinamen entfernen.** Aus `npp.8.6.9.Installer.x64.exe` wird
`npp-x64.exe`. Dann bleibt der Name im Repository über alle Versionen gleich; die Version kommt
aus der Datei selbst, nicht aus ihrem Namen.

Eine Ausnahme ist das **Treiberpaket**: Die `.inf` behält ihren Namen, und mit ihr kommt der
ganze Ordner nach `files/`. Unter dem Namen der `.inf` führt Windows das Paket im
Treiberspeicher, und daran erkennt der Client es wieder.

Der ursprüngliche Name geht dabei nicht ganz verloren. Was über `[source] url` oder
`newproduct.py` hereinkommt, wird in `probe.json` festgehalten. Liefert die Datei selbst einmal
keine brauchbare Version, ist dieser Name der letzte Anhaltspunkt (siehe den Abschnitt über
selbstentpackende Installer weiter unten). Legst du die Datei von Hand ab und benennst sie
selbst um, gibt es diesen Anhaltspunkt nicht.

### 3.3 product.toml schreiben

Am einfachsten kopierst du eine vorhandene: `products/7zip/product.toml` für eine MSI,
`products/filezilla/product.toml` für eine EXE (NSIS, wie der Notepad++-Installer). Dann passt
du sie an:

```toml
[product]
id           = "notepadplusplus"    # muss dem Verzeichnisnamen entsprechen
name         = "Notepad++"
description  = "Texteditor"
advice       = "Maschineninstallation fuer alle Benutzer."
min_os_build = "19045"

[package]
version = 1

[source]
installer = "files/npp-x64.exe"
type      = "nsis"                  # siehe unten
version   = ""                      # leer = aus der Datei lesen

[detect]
displayName = "Notepad++*"          # siehe unten
exePath     = "%ProgramFiles64Dir%\\Notepad++\\notepad++.exe"

[install]
exitCodesOk       = [0, 3010, 1641]
blockingProcesses = ["notepad++.exe"]
minSpaceMB        = 300

[cleanup]
paths = ["%ProgramFiles64Dir%\\Notepad++"]
```

Zwei Felder musst du wirklich herausfinden, alles andere ist Abschreiben.

**`detect.displayName`**: so, wie das Programm unter *Apps & Features* steht, bzw. als
`DisplayName` unter `HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\...`. Installier
das Programm einmal von Hand auf einer Test-VM und sieh nach. Ein `*` am Ende bedeutet „beginnt
mit“. Das ist fast immer die richtige Wahl, weil Hersteller die Version oder anderes in den
Namen schreiben (`Notepad++ (64-bit x64)`).

Hinterlässt ein Programm **gar keinen** Uninstall-Eintrag – Defender-Updates zum Beispiel –,
gibt es stattdessen `detect.versionCommand`: eine PowerShell-Zeile, die die installierte Version
ausgibt (siehe Referenz in 11.1). Ganz ohne Erkennungsweg lässt sich ein Paket zwar bauen, es
endet aber auf jedem Client mit `failed`. Das Fenster nach dem Analysieren meldet das als Fehler.

**`source.type`**: Die vollständige Liste steht in 11.1. Wenn du ihn nicht weißt, trag
irgendetwas ein und führe Schritt 3.4 aus. `probe.py` erkennt den Typ an der Datei und sagt dir,
wenn er nicht passt.

**`product.icon`** (optional): ein Bild, das während der Installation im opsi-Fenster erscheint,
damit man am Client sieht, was gerade installiert wird:

```toml
[product]
icon = "icon.png"
```

Die Datei liegt neben `product.toml` im Produktverzeichnis. Ohne Eintrag erscheint kein Bild.

**Einfacher geht es über das Bestätigungsfenster.** Dort gibt es auf der Registerkarte
*Produkt* einen Knopf *Auswählen …*. Er kopiert die Datei beim Übernehmen ins
Produktverzeichnis und trägt den Namen ein; von Hand verschieben musst du nichts.

#### Warum 160 × 160

opsi verlangt genau diese Größe:

> „The images must be as BMP, JPG or PNG files in the format 160 x 160 pixels.“
> – [opsi-Dokumentation 4.3](https://docs.opsi.org/opsi-docs-de/4.3/clients/windows-client/softwareintegration.html)

Mit der Bildschirmauflösung hat das **nichts zu tun**. Das Bild landet im opsi-Notifier, und
dessen Oberfläche hat dafür einen fest eingeplanten Platz in genau dieser Größe, auf einem
4K-Bildschirm genauso wie auf einem alten. opsi-script skaliert nicht.

Damit du trotzdem eine Vorlage mit 512 × 512 benutzen kannst, **verkleinert das Panel das Bild
beim Übernehmen selbst**:

| Deine Vorlage | Was passiert |
|---|---|
| PNG, 160 × 160 | wird unverändert übernommen |
| PNG, quadratisch, größer | wird auf 160 × 160 verkleinert; die Vorschau zeigt schon das Ergebnis |
| PNG, kleiner als 160 | bleibt unverändert, mit Hinweis – vergrößert sähe es klobig aus |
| PNG, nicht quadratisch | bleibt unverändert, mit Hinweis. Ob und wie es zugeschnitten wird, entscheidest du |
| BMP oder JPG | bleibt unverändert. tkinter kann diese Formate nicht laden, deshalb gibt es keine Vorschau, nur die Maße |
| krumme Kantenlänge (161, 337 …) | bleibt unverändert, mit Hinweis; der Zwischenschritt würde aus dem Ruder laufen |

Verkleinert wird durch **Punktabtastung, nicht durch geglättetes Skalieren**. Mehr geht ohne
fremde Bibliothek nicht, und das Projekt kommt bewusst ohne aus. Bei einem flächigen Logo fällt
das nicht auf; bei feinen Details liefert ein Bildbearbeitungsprogramm ein besseres
160 × 160-PNG. Die Bildunterschrift im Fenster weist darauf hin.

Wer die `product.toml` von Hand pflegt, bekommt bei einer abweichenden Größe eine Warnung im
Befund; gebaut wird trotzdem.

> Nicht verwechseln mit `post.icon_name`: Das ist die **Desktop-Verknüpfung** auf dem Client,
> also etwas völlig anderes.

> **Backslashes müssen in TOML verdoppelt werden**: `%ProgramFiles64Dir%\\Notepad++`. Ein
> einzelner Backslash ist der häufigste Anfängerfehler; die Fehlermeldung weist ausdrücklich
> darauf hin.

### 3.4 Analysieren

<img src="images/analyse.png" alt="Analysefenster" width="800">

Im Panel das Produkt auswählen und *Analysieren* drücken, oder:

```bash
python bin\win\probe.py notepadplusplus
```

Das schreibt `products/notepadplusplus/probe.json` mit der Version und, bei einer MSI, dem
ProductCode und der Feature-Liste.

**Danach erscheint ein Fenster mit den gelesenen Angaben.** Die Felder verteilen sich auf zehn
Registerkarten, die sich weitgehend an den Abschnitten der `product.toml` orientieren. Ein Feld
findest du also dort, wo es auch in der Datei steht. Wo die Beschriftung allein nicht verrät,
was hineingehört, hilft der Mauszeiger: Beim *Installertyp* steht dann, was die einzelnen Typen
bedeuten, bei den Download-Feldern je ein Beispiel.

**Ohne neue Analyse** öffnet *Paket bearbeiten* dasselbe Fenster (Titel „Bearbeiten: …“ statt
„Analyse: …“), gefüllt mit dem Inhalt der `product.toml` und der vorhandenen `probe.json`. Die
Installerdatei wird dabei nicht gelesen und `probe.json` nicht neu geschrieben. So änderst du
ein bestehendes Paket, etwa Hinweistext, Priorität, Desktop-Verknüpfung oder Exitcodes. Befunde
zu einem geänderten Installer gibt es auf diesem Weg nicht, alle anderen Prüfungen laufen
genauso.

| Registerkarte | Felder |
|---|---|
| Produkt | Anzeigename, Beschreibung, Hinweis (mehrzeilig), Bild im Installationsfenster, Installertyp, Version, Paketversion, Priorität (−100 bis 100), Lizenz erforderlich, Mindest-Windows-Build |
| Herkunft | woher die Datei kommt: *Download-Adresse (fest)*, *Seite*, *Ausdruck*, *Auswahl bei mehreren Treffern* und *Datei im ZIP-Archiv* (`url`, `urlPage`, `urlRegex`, `urlPick`, `urlUnpack`; nur bei Typen mit Installerdatei); woher die Herstellerversion kommt: die fünf Felder der Versionsprüfung (`checkUrl`, `checkJson`, `checkXml`, `checkRegex`, `checkReplace`). Ein ungültiger Ausdruck in `urlRegex` wird schon hier abgewiesen |
| Erkennung | Erkennungsmuster, Programmdatei, *MSI-ProductCode* (`msi`, `advancedmsi`), Erkennungsweg, Versionsbefehl, *Ziel-Buildnummer*, *KB-Nummer* und *CBS-Paketidentität* (nur `msu`) |
| Installeraufruf | *Installationsbefehl* (nur `generic`), *MSI-Eigenschaften* (nur `msi`, `advancedmsi`), *Transform-Datei* (nur `msi`), *Setup-Typ* (nur `inno`), *Features* (`msi`, `advancedmsi`, `inno`), *Aufgaben* (nur `inno`), *zusätzliche Argumente* und *Argumente aus Properties* (jeder Typ mit Installeraufruf außer `generic`), *Umgebungsvariablen*; darunter die **Vorschau des Aufrufs** |
| Properties | Tabelle der eigenen Properties (`[[property]]`) |
| Installation | Programme, die die Installation verhindern; Programme, die den automatischen Neustart verhindern; benötigter freier Platz; erfolgreiche Exitcodes; beim Aktualisieren überinstallieren |
| Vorbereitung | Tabellen `[[pre.registry]]` und `[[pre.command]]` |
| Nach der Installation | abzuschaltende Dienste und geplante Aufgaben, Desktop-Verknüpfung (Name, Ziel, Arbeitsverzeichnis), Ziel für `payload/`, Tabelle `[[payload]]` |
| Nachbereitung | Tabellen `[[post.registry]]` und `[[post.command]]` |
| Deinstallation | Lässt sich deinstallieren, Begründung, eigener Deinstallationsbefehl, Reste zum Aufräumen (Pfade und Registry) |

**Die Blöcke** (`[[pre.registry]]`, `[[pre.command]]`, `[[post.registry]]`, `[[post.command]]`,
`[[payload]]`, `[[property]]`) erscheinen als Tabellen auf ihren Karten, eine Zeile je Block, mit
*Hinzufügen*, *Bearbeiten* (auch per Doppelklick), *Entfernen*, *Nach oben* und *Nach unten*.
Einen Block bearbeitest du in einem eigenen Fenster. *OK* prüft ihn sofort nach denselben Regeln
wie der Bau und lässt das Fenster bei einem Fehler offen. Die Felder entsprechen Abschnitt 11.1:

* **Registry:** Schlüssel, Name (leer = Standardwert), Typ, Wert (bei `multistring` ein Eintrag
  je Zeile), Ansicht 64/32, beim Deinstallieren entfernen oder behalten.
* **PowerShell-Befehle:** Name fürs Log, der Befehl selbst (mehrzeilig), bei Fehler
  `fail`/`warn`, bei `[[post.command]]` zusätzlich `success`/`always`.
* **payload:** Unterordner von `payload/` und Ziel. Zusammen mit *Ziel für payload/*
  (`post.payload_target`) geht das nicht; das Fenster sagt es beim Übernehmen.
* **Properties:** Name, Typ, Beschreibung, auswählbare Werte (je Zeile einer), Vorgabe,
  Mehrfachauswahl, freie Eingabe, Pflicht. Beim Übernehmen wird außerdem geprüft, ob es jede
  Property aus *Argumente aus Properties* noch gibt.

Geschrieben wird **Block für Block**: Unveränderte Blöcke bleiben Zeichen für Zeichen stehen, bei
einem geänderten Block ändern sich nur die betroffenen Zeilen. Kommentare am Zeilenende und die
Reihenfolge der Angaben bleiben erhalten. Ein entfernter Block nimmt den Kommentar direkt darüber
mit. Nach dem Verschieben stehen alle Blöcke dieser Art dort, wo vorher der erste stand. Bevor
die Datei geschrieben wird, liest das Panel das Ergebnis zur Probe ein. Stimmt etwas nicht,
bleibt `product.toml` unverändert, und im Protokoll steht `NICHT uebernommen`.

Nur in der Datei selbst lassen sich `[property_defaults]` und abweichende Abhängigkeiten pflegen
(siehe *Setzt voraus*).

*Kursive* Felder erscheinen nur beim passenden Installertyp, und zwar sofort, wenn du den Typ im
Fenster umstellst. Die Karte *Installeraufruf* fehlt bei `files` ganz, weil dort kein Installer
aufgerufen wird.

Einige Felder sind mehr als reine Textfelder:

* **Listen** (Prozesse, Aufräumpfade) gibst du durch Kommas getrennt ein: `OUTLOOK, WINWORD`. In
  der `product.toml` steht dann `["OUTLOOK", "WINWORD"]`. Registry-Reste stehen je Zeile, weil
  ein Schlüssel ein Komma enthalten darf.
* **Erfolgreiche Exitcodes** ebenfalls mit Komma: `0, 3010`. Bleibt das Feld leer, verschwindet
  der Eintrag, und es gilt die Vorgabe `0, 3010, 1641`.
* **Hinweis** ist mehrzeilig. Ein mehrzeiliger Wert wird in der Datei als `"""…"""` komplett
  ersetzt; ein Kommentar am Ende dieses Werts geht dabei verloren.
* **MSI-Eigenschaften** stehen dagegen **je Zeile eine**, denn ein Wert darf selbst ein Komma
  enthalten: `INSTALLDIR="C:\Programme\A,B"`.
* **Features** sind eine Auswahlliste aus der Datei, mit Suchfeld; ein Klick wählt an oder ab.
  Ist nichts ausgewählt, installiert der Installer seinen Standardumfang. Nennt die Datei keine
  Features, ist es ein Textfeld mit Kommas.
* **Bei Inno Setup** bietet die Karte dieselben Entscheidungen wie die Oberfläche des Installers,
  gelesen aus dem Installer selbst (siehe unten):
  * **Setup-Typ**: die Auswahl, die das Setup selbst anbietet. Welche Typen, Komponenten und
    Aufgaben es gibt, legt **jedes Setup selbst fest**. Das Framework kennt keine davon im
    Voraus, sondern liest sie bei jedem *Analysieren* neu aus der Datei. Ein Typ ist eine
    vorbereitete Auswahl von Komponenten.
  * **Features** sind die Komponenten, **Aufgaben** die Tasks (Desktop-Symbol, Kontextmenü,
    PATH …), beide als **Häkchen**.
  * Neben den Features steht **Wie der Setup-Typ**: Ist das angehakt, zeigen die Häkchen, was
    der gewählte Typ installiert, und eingetragen wird nichts. Bei den Aufgaben heißt der
    Schalter **Vorgabe des Installers**. Nimmst du den Haken weg, sind die Häkchen vorbelegt,
    und du änderst nur noch, was abweichen soll. Das entspricht der „benutzerdefinierten
    Installation“ des Setups.
  * Komponenten mit `fixed` sind angehakt und gesperrt. Einträge, die das Setup unter
    Windows 11 gar nicht anbietet (`MinVersion`/`OnlyBelowVersion`), stehen mit einem Hinweis
    da. Eine Aufgabe, deren Komponente abgewählt ist, bekommt ein ⚠.
  * **Aufgaben ganz ohne Haken** heißt *ausdrücklich keine*. Das ist nicht dasselbe wie
    *Vorgabe des Installers*.
* **Zahlen** (freier Platz) müssen ganze Zahlen sein. Alles andere wird beim Übernehmen
  abgelehnt; das Fenster bleibt offen und nennt den Grund.
* **Das Bild** hat einen Knopf *Auswählen …* und darunter eine Vorschau. Die zeigt nicht deine
  Vorlage, sondern **das Ergebnis**, also das, was am Client ankommt.
* ***Lässt sich deinstallieren*** und ***Beim Aktualisieren überinstallieren*** haben je drei
  Zustände: `(Vorgabe des Installertyps)`, `ja` und `nein`. Der erste bedeutet „nichts
  eingetragen“; dann entscheidet der Typ.

Die beiden letzten klingen ähnlich, meinen aber Verschiedenes:

| | Frage | Wann `nein` bzw. `ja` |
|---|---|---|
| *Lässt sich deinstallieren* | Kann die Aktion **Deinstallieren** überhaupt etwas ausrichten? | `nein` bei Windows-Updates und Firmware; dort legt das schon der Typ fest |
| *Beim Aktualisieren überinstallieren* | Muss beim **Update** erst die Vorversion weichen? | `ja`, wenn der Installer das selbst erledigt |

Was sich nicht entfernen lässt, wird zwangsläufig überinstalliert, umgekehrt aber nicht.
Microsoft Edge ist das Paradebeispiel: Es wechselt mit jeder Ausgabe den ProductCode, deshalb
würde das Framework vor jedem Update erst deinstallieren. Das ist überflüssig, denn das MSI
bringt den Client selbst auf den neuen Stand. Deinstallieren *kann* man Edge aber sehr wohl, und
der `msiexec /x`-Aufruf dafür soll bleiben. Also `overinstall = true` und `possible` nicht
anfassen.

Beides zugleich auf `nein` ist ein Widerspruch: Dann soll vorher entfernt werden, ohne dass es
einen Weg dafür gibt. Das Fenster meldet das, bevor es sich schließt; sonst bricht der Bau ab.

**Wie der Installer aufgerufen wird**, legen bei allen Typen außer `generic` die Felder auf der
Karte *Installeraufruf* fest. Sie wirken zu unterschiedlichen Zeitpunkten:

| Feld | Wann | Was daraus wird |
|---|---|---|
| MSI-Eigenschaften (`install.msiProperties`) | beim Bauen, fest im Paket | `ALLUSERS=1 REBOOT=ReallySuppress` hinter den festen Schaltern |
| Features (`install.addLocal`) | am Client | Vorgabe der Property `features`, daraus `ADDLOCAL=…` (MSI) bzw. `/COMPONENTS="…"` (Inno). In configed je Client änderbar, ohne neu zu bauen |
| Setup-Typ (`install.setupType`, nur Inno) | am Client | Vorgabe der Property `setup_type`, daraus `/TYPE=client`. Sind zusätzlich Features gewählt, gelten diese; Inno wechselt dann selbst auf den benutzerdefinierten Typ |
| Aufgaben (`install.tasks`, nur Inno) | am Client | Vorgabe der Property `tasks`. Nicht eingetragen: nichts angehängt. Eine Auswahl: `/TASKS="desktopicon"`. Leere Auswahl: `/MERGETASKS="!desktopicon,!quicklaunchicon"`, also ausdrücklich keine |
| Zusätzliche Argumente (`install.args`) | am Client | unverändert ans Ende gehängt |
| Argumente aus Properties (`install.property_args`) | am Client | je Zeile eine Einheit mit `{property:name}`; der Wert kommt aus einer eigenen Property, siehe unten |
| Umgebungsvariablen (`install.environment`) | am Client | eine Zeile je Variable, `NAME=Wert`. Der Installer läuft dann über `cmd.exe`, siehe unten |

**Umgebungsvariablen für den Installer.** Manche Installer lesen Einstellungen aus der Umgebung
statt aus Parametern. Ein `[[pre.command]]` kann sie nicht setzen: Er läuft in einem eigenen
PowerShell-Prozess, und eine dort gesetzte Variable verschwindet mit ihm. Auch eine systemweite
Variable erreicht den Installer nicht, denn laut opsi-script-Handbuch (`UpdateEnvironment`)
erben WinBatch-Aufrufe trotzdem die alte Umgebung. Deshalb startet das Framework den Installer
in diesem Fall so:

```
"%System%\cmd.exe" /D /S /C "set "FOO=bar" && "%ScriptPath%\files\setup.exe" /S"
```

* Die Variablen gelten **nur für diesen Aufruf** und die Prozesse, die der Installer startet,
  nicht für das System und nicht über die Installation hinaus.
* `/D` verhindert AutoRun-Befehle aus der Registry, `/S` entfernt nur das äußerste Paar
  Anführungszeichen (siehe Microsoft-Referenz zu `cmd`). Der Exitcode ist der des Installers.
* **Nicht bei `msi`, `advancedmsi` und `msu`.** Windows Installer führt die Installation im
  Dienst aus, nicht im aufgerufenen Prozess, deshalb kommen Variablen dort nicht an.
  Einstellungen gehören nach `msiProperties`. Bei DISM ist nicht dokumentiert, ob sie ankommen.
  Bei diesen Typen ist das Feld ausgeblendet, und der Bau bricht mit Begründung ab.
* `%NAME%` im Wert: Konstanten von opsi-script (`%ScriptPath%` …) ersetzt opsi-script, alle
  anderen (`%ProgramData%`) ersetzt `cmd.exe`. Das gilt dann auch für `%…%` im übrigen Aufruf.
* Abgelehnt werden Namen mit anderen Zeichen als Buchstaben, Ziffern und `_`, zwei Namen, die
  sich nur in der Groß- und Kleinschreibung unterscheiden, leere Werte, `"` im Wert und alles
  der Form `$Name$`. `cmd.exe` verarbeitet höchstens 8191 Zeichen. Der Bau prüft das, und der
  Client prüft die fertige Zeile noch einmal und meldet sonst `failed`.

**Eigene Properties im Installeraufruf.** Manche Software braucht bei der Installation je Client
eigene Angaben, der Zabbix-Agent zum Beispiel die Adresse des Servers. Dafür bekommt das Produkt
eigene Properties, die du in configed je Client oder Gruppe eintragen kannst, und
`install.property_args` legt fest, wie ihr Wert in den Aufruf kommt:

```toml
[[property]]
type        = "unicode"
name        = "zabbix_server"
description = "IP-Adresse des Zabbix-Servers"
default     = "192.168.199.13"
editable    = true
required    = true        # leer -> das Paket bricht ab, bevor etwas geändert wird

[[property]]
type        = "unicode"
name        = "zabbix_sourceip"
description = "Quell-IP, wenn der Client mehrere Adressen hat (leer = weglassen)"
default     = ""
editable    = true

[install]
property_args = [
    'SERVER="{property:zabbix_server}"',
    'SOURCEIP="{property:zabbix_sourceip}"',
]
```

Mit leerem `zabbix_sourceip` wird daraus am Client
`msiexec /i "…" /qn … ALLUSERS=1 REBOOT=ReallySuppress SERVER="192.168.199.13"`.

* **Jeder Listeneintrag ist eine Einheit.** Ist eine Property darin leer, fällt der ganze Eintrag
  samt Parametername weg, und im Log steht `Property … ist leer - Argument entfaellt`. Was
  zusammengehört, bestimmst du also selbst, auch bei Installern, die Parameter und Wert getrennt
  erwarten: `'-server "{property:zabbix_server}"'` ist ebenfalls **ein** Eintrag. Soll ein
  Argument auch leer übergeben werden, gehört es fest nach `install.args`.
* **`required = true`**: Ist die Property leer, meldet das Paket `failed`. Geprüft wird, sobald
  feststeht, dass installiert wird, und bevor eine Vorversion entfernt wird.
* **Reihenfolge:** Die Einträge stehen direkt hinter `install.args`. Installer, die einen Wert an
  einer bestimmten Stelle mitten im Aufruf verlangen, etwa InstallShield innerhalb von `/v"…"`,
  sind damit nicht abgedeckt.
* **Werte:** Leerzeichen am Anfang und Ende fallen weg. Ein `"` im Wert würde den Aufruf
  zerbrechen; das Paket meldet dann `failed`. Enthält ein Wert Leerzeichen, gehören wie oben
  Anführungszeichen um den Platzhalter.
* **Keine Passwörter:** Der Wert steht im Klartext im Log (Zeile `Aufruf      :`) und in configed.
* `{property:…}` funktioniert **nur** in `install.property_args`. In `args`, `msiProperties`,
  `command` oder `environment` bricht der Bau ab, ebenso bei `$name$` in `install.args`:
  opsi-script ersetzt das am Client nicht, es käme wörtlich beim Installer an.
* Das geht nur bei Typen, an deren Aufruf das Framework etwas anhängt, also nicht bei `generic`
  und `files`. Die Property muss `type = "unicode"` ohne `multivalue` sein.
* Die Vorschau im Fenster zeigt `SERVER="<zabbix_server>"`, denn der Wert steht erst am Client
  fest. Die `[[property]]`-Blöcke selbst bearbeitest du auf der Karte *Properties*.

**Woher die Namen bei Inno kommen:** *Analysieren* liest sie direkt aus dem Setup, denn die
Abschnitte `[Types]`, `[Components]` und `[Tasks]` stecken komprimiert darin. Unterstützt werden
Inno-Setup-Versionen ab 6.0 (Unicode), getestet mit 6.1 und 6.4. Ein Werkzeug wie `innounp` oder
ein Probelauf mit `/SAVEINF` ist dafür nicht nötig. Lässt sich ein Setup nicht lesen, bleibt die
Auswahl leer, und der Grund steht in `probe.json` (`inno_note`) und in den Befunden. Dann trägst
du die Namen von Hand ein.

**Bei einer neuen Version** vergleicht *Analysieren* mit dem letzten Stand: Weggefallene und neu
hinzugekommene Setup-Typen, Features und Aufgaben stehen in den Befunden. Steht in der
`product.toml` eine eigene Auswahl, sagt der Befund auch, dass Neues darin noch fehlt, denn sonst
würde es stillschweigend nicht installiert. Eine weggefallene Option, die noch eingetragen ist,
ist ein Fehler; der Bau bricht ab.

Zwei weitere Befunde gehören dazu. **`/COMPONENTS` wirkt nur, wenn das Setup einen Typ `custom`
hat.** Sonst installiert es seinen Standardumfang, und das Fenster weist darauf hin. Und **hat
das Setup eigenen Programmcode** (`[Code]`), sagt das Fenster auch das: Meldungen von dort
unterdrückt `/SUPPRESSMSGBOXES` nicht unbedingt. Bleibt eine Inno-Installation am Client hängen,
ist das der erste Verdächtige.

Darunter zeigt die Karte **die fertige Zeile**, wie sie am Client ankommt, und aktualisiert sie
bei jeder Eingabe. Bei einer MSI zum Beispiel:

```
msiexec /i "%ScriptPath%\files\setup.msi" /qn /norestart /l*v "%opsiLogDir%\app.installer.log" ALLUSERS=1 ADDLOCAL=Main
```

Steht ein Schalter doppelt da, sagt sie es. Lässt sich der Aufruf gar nicht bilden, steht dort
der Grund, mit dem auch der Bau abbrechen würde.

Beim Übernehmen abgelehnt wird:

* eine MSI-Eigenschaft mit Kleinbuchstaben im Namen. msiexec übernimmt von der Kommandozeile nur
  öffentliche Eigenschaften, und die sind großgeschrieben; `allusers=1` würde **stillschweigend
  verworfen**;
* ein Wert mit Leerzeichen ohne doppelte Anführungszeichen, denn msiexec läse nur den Teil bis
  zum ersten Leerzeichen;
* `ADDLOCAL` oder `TRANSFORMS` unter den Eigenschaften. Dafür gibt es das Feld *Features* bzw.
  `[source] transform`;
* Argumente mit einfachen **und** doppelten Anführungszeichen, weil opsi-script das nicht
  darstellen kann.

Ein Wert, der beim eingetragenen Typ nicht wirkt, etwa `msiProperties` bei einem
NSIS-Installer, erscheint beim Abgleich als Warnung.

*Übernehmen und weiter* schreibt Änderungen in die `product.toml` zurück; Kommentare und
Spaltenausrichtung bleiben erhalten. Wer nichts ändert, bestätigt nur, und es wird nichts
geschrieben.

Bei einem Produkt, das es schon gibt, steht links der bisherige Wert aus der `product.toml` und
rechts der Wert, mit dem gebaut wird. Abweichungen sind orange hervorgehoben.

Darunter stehen die **Befunde**. Spannend sind dabei nicht die Versionssprünge, sondern die
Änderungen mit Folgen:

| Befund | Bedeutung |
|---|---|
| Installertyp gewechselt | der Hersteller hat den Installer ausgetauscht; `source.type` anpassen, sonst schlägt die stille Installation fehl |
| Features entfallen | `install.addLocal` verweist ins Leere, **der Bau bricht ab** |
| MSI-ProductCode geändert, UpgradeCode gleich | normaler Versionssprung. Windows kann nicht an Ort und Stelle aktualisieren; das Paket entfernt die Vorversion selbst, auf dem Client im selben Lauf. Von Hand ist nichts zu tun |
| ProductCode **und** UpgradeCode geändert | der Hersteller hat die Produktidentität gewechselt; `detect.displayName` prüfen |
| Erkennungsmuster passt nicht | `detect.displayName` findet den Eintrag nicht mehr; das Paket meldet nach der Installation einen Fehler |
| kein Erkennungsweg angegeben | weder Muster noch Versionsbefehl noch Programmdatei; **das Paket würde auf jedem Client mit `failed` enden** |
| `install.command` fehlt bei `generic` | ohne den Aufruf lässt sich nicht bauen, **der Bau bricht ab** |
| Version nicht verwendbar | selbstentpackende Hülle, siehe unten |
| Die Datei ist neuer als die Produktversion | `[source] version` ist fest eingetragen, der Hersteller ist schon weiter; das Feld *Version* ist mit der Herstellerversion vorbelegt, siehe unten |
| Die Datei ist kein Installer, sondern ein ZIP-Archiv mit Entpacker | sie packt nur aus. Der Befund nennt, was darin steckt (Treiberpaket, MSI, Setup) und wie es weitergeht |
| Katalogdatei des Treiberpakets fehlt | in `files/` liegt nur die `.inf`, nicht ihr Ordner; ohne Katalog nimmt Windows den Treiber nicht still an |

*Dieses Produkt überspringen* verwirft nur dieses eine Produkt. Sind mehrere ausgewählt, geht es
mit dem nächsten weiter. Das Schließkreuz wirkt genauso. In der Abschlussmeldung stehen solche
Produkte gesondert als *übersprungen*, nicht als technische Fehler. Sie werden in diesem
Durchgang weder hochgeladen noch gebaut, eingespielt, abgeholt oder aufgeräumt, und auch ihre
Paketversion wird nicht erhöht. Schon gespeicherte Produktdaten, eine vorher übernommene MSU und
die geschriebene Analyse bleiben erhalten. Willst du ohne Änderungen weitermachen, wähle trotzdem
*Übernehmen und weiter*. Technische Fehler beim Öffnen des Fensters zählen weiterhin als Fehler
und nicht als bewusstes Überspringen.

Ohne Oberfläche (`--cli`) erscheint kein Fenster, denn dort darf nichts auf eine Eingabe warten.
Dieselben Befunde landen aber im Protokoll, und die harten Fälle brechen den Bau ohnehin ab.

**Der Sonderfall selbstentpackender Installer.** Manche EXE-Installer sind nur eine Hülle um das
eigentliche Setup. Der Firefox-Installer zum Beispiel ist ein 7-Zip-Archiv, das sich selbst
entpackt. Seine Dateimetadaten nennen dann die Version *der Hülle*: Firefox 140 gibt sich als
`18.05` aus, weil das die Version des 7-Zip-SFX ist.

`probe.py` erkennt das am `InternalName`, und **der Bau bricht ab**, solange du nichts
unternimmst. Das ist Absicht, denn eine falsche Paketversion wäre schlimmer als gar keine. Das
Produkt würde einmal installiert und danach für immer als „bereits neuer installiert“
übersprungen. Spätere Updates kämen nie auf den Clients an.

Abhilfe: die echte Version in die `product.toml` eintragen.

```toml
[source]
version = "140.14.0"
```

Woher du sie bekommst? **Das Werkzeug schlägt sie dir vor.** Im Repository heißt die Datei über
alle Versionen gleich, beim Hersteller steht die Version aber fast immer im Namen, und die
Download-Adresse ist ja in der `product.toml` hinterlegt. Bei Weiterleitungsadressen wie
`download.mozilla.org/?product=…` merkt sich `fetch.py` den Namen, unter dem der Server die Datei
ausgeliefert hat (`vendor_filename` in `probe.json`).

Im Fenster nach *Analysieren* ist das Feld **Version** dann schon ausgefüllt, und der Befund
sagt, woher der Wert stammt. Nachsehen musst du trotzdem, denn der Wert ist nur aus einem Namen
geraten. Gibt der Name nichts her (`7z2603-x64.msi` schreibt die 26.03 ohne Punkt,
`vc_redist.x64.exe` enthält gar keine Version), bleibt das Feld leer, und du trägst die Version
von Hand ein.

Maßgeblich ist am Ende, was auf dem Client als `DisplayVersion` in der Registry steht. Weicht
dein Wert davon ab, schreibt das Paket nach der ersten Testinstallation den richtigen Wert ins
Log:

```
ofw: Abhilfe: in products/firefox/product.toml unter [source] version
     genau diesen Wert eintragen: 140.14.0
```

**Eine von Hand eingetragene Version zieht nicht mit.** Das ist der Preis dieser Abhilfe, und er
wird beim nächsten Update fällig: *Von URL laden* holt die neue Datei, in `[source] version`
steht aber noch die alte Nummer. Ein echter Fall war WebView2: Die Datei meldet `1.3.271.7`
(die Version ihres eigenen Installers), eingetragen war `153.0.4234.48`, und geladen war schon
die 154. Bliebe das so, würde der Client die 154 installieren, während das Paket 153 behauptet.
Beim übernächsten Update hielte der Client seine Version dann für neuer als das Paket und würde
es überspringen.

Deshalb schlägt *Analysieren* (und ebenso *Paket bearbeiten*) in diesem Fall die
**Herstellerversion aus der letzten Versionsprüfung** vor. Das Feld *Version* ist damit
vorbelegt, und ein Befund erklärt, warum. Der Vorschlag kommt, wenn der Hersteller weiter ist als
der eingetragene Wert **und** die Datei diese Version wahrscheinlich schon enthält: weil sie in
diesem Lauf neu heruntergeladen wurde oder weil sie nach der letzten Prüfung von einer Adresse
kam, die immer das Neueste liefert (Spalte *URL*: ✓ oder ↻). Bei einer festen Adresse mit
Versionsnummer kommt er nicht, denn die liefert ja gerade die alte Datei. Geschrieben wird wie
immer erst mit *Übernehmen*; die Paketversion fängt dann wieder bei 1 an.

Daraus folgt die Reihenfolge: erst *Versionen prüfen*, dann *Von URL laden*.

**Wenn `probe.py` den Typ nicht erkennt**, sagt es bei einem Archiv von selbst, woran es liegt:
Ein ZIP mit vorangestelltem Entpacker (Hersteller liefern Treiber gern als „WinZip
Self-Extractor“) ist kein Installer, und der Befund nennt, was darin steckt. In allen anderen
Fällen hilft ein Blick in die Datei. Mit 7-Zip lässt sich der Inhalt eines Installers auflisten,
ohne ihn auszuführen:

```bash
"C:\Program Files\7-Zip\7z.exe" l products\<id>\files\<datei>.exe
```

Das zeigt, was darin steckt, bei einem Selbstentpacker etwa eine MSI, eine `setup.exe` und
eventuell Voraussetzungen. Daraus ergibt sich meist sofort der richtige Typ.

### 3.5 Bauen

Im Panel *Alles ausführen* wählen. Das erledigt nacheinander *Von URL laden* → *Analysieren* →
*Hochladen* → *Paket bauen* → *Paket abholen*. Das fertige Paket liegt danach in `dist/`.

Der Werkzeugabgleich erfolgt beim ersten Serverzugriff eines Runner-Laufs in dieser Sitzung,
nicht beim Öffnen des Panel-Fensters. Verglichen werden `bin/`, `common/`, `conf/framework.toml`
und eine vorhandene `conf/framework.local.toml`; Produkte werden dabei nicht übertragen.

Vor dem Austausch von `build/<id>/` erstellt `generate.py` das Paket in einem temporären
Staging-Verzeichnis. Das bisherige Build bleibt bis zum erfolgreichen Austausch als Sicherung
bestehen. Eingabe- oder Paketierungsfehler lassen den bisherigen Stand unangetastet. Scheitert
der Austausch selbst, wird der alte Stand nach Möglichkeit zurückgespielt; andernfalls nennt
die Fehlermeldung den aufbewahrten Sicherungspfad.

*Client → Dist-Ordner aufräumen …* prüft den lokalen Ordner `dist/` (bzw.
`[local] dist_dir`) für alle Produkte. Die neueste Produktversion und
Paketrevision bleiben erhalten; ältere `.opsi`-Dateien und ihre `.md5`- und
`.zsync`-Begleitdateien werden vor dem Löschen angezeigt. Bei unklaren
Versionen bleibt das Produkt unangetastet. Server und Depot werden nicht
verändert.

Nur bauen, ohne Panel, direkt auf dem Server:

```bash
./bin/build/opsi-build.sh notepadplusplus
```

### 3.6 Einspielen

Im Panel *Auf Depot einspielen* (die Property-Politik `keep` erhält die bestehenden
Einstellungen auf dem Server) oder alles in einem Rutsch mit *Alles ausführen und einspielen*.

### 3.7 Auf einem Testclient prüfen

Das Produkt für einen Testclient auf `setup` setzen und danach das Log ansehen:
`c:\opsi.org\log\instlog.txt`. Am Ende steht immer eine dieser drei Zeilen:

```
Ergebnis: erfolgreich (setup notepadplusplus 8.6.9)
Ergebnis: uebersprungen (Version 8.6.9 ist bereits installiert)
Ergebnis: FEHLGESCHLAGEN - <Grund>
```

---

## 4. Eine neue Version einspielen

Das ist der Alltag, und er besteht aus drei Schritten:

1. Die neue Datei nach `products/<id>/files/` legen, **unter demselben Namen wie bisher**. Oder
   *Von URL laden*, wenn das Produkt eine Download-Adresse hat (Spalte *URL*). Vorher *Versionen
   prüfen*, dann stimmen auch die Vorschläge im Fenster.
2. *Analysieren*: Das liest die neue Version aus und aktualisiert `probe.json`. Das Fenster danach
   zeigt, was sich gegenüber der Vorversion geändert hat (siehe 3.4). Hier siehst du sofort, ob
   der Hersteller den Installertyp gewechselt oder Features umbenannt hat.
3. *Alles ausführen*, mit dem Haken bei *Paketversion beim Hochladen erhöhen*, falls sich die
   Programmversion nicht geändert hat, das Paket aber schon. Der Haken ändert `[package] version`
   in deiner **lokalen** `product.toml`, bevor hochgeladen wird. Die Änderung gehört also mit ins
   Repository.

Die Reihenfolge ist immer dieselbe, egal welche Schritte du wählst: erst alles auf diesem Rechner
(laden, analysieren, Paketversion erhöhen) für alle Produkte, dann einmal hochladen, dann auf dem
Server bauen, einspielen und abholen. Der Haken wirkt **beim Hochladen**, auch wenn du nur
*Hochladen* anklickst. *Paket bauen* allein erhöht nichts, sondern baut den zuletzt
hochgeladenen Stand. So wird nichts doppelt erhöht, wenn du erst hochlädst und dann baust.

**Alles Ausstehende mit einem Klick:** Der Menüknopf *Ausstehendes ▾* neben *Alles ausführen*
wählt alle Produkte mit einem bestimmten Versionsunterschied aus und führt die passenden Schritte
aus, ohne dass du die Zeilen einzeln wählen musst. Die Zahl in Klammern nennt, wie viele Produkte
ein Eintrag betrifft:

| Eintrag | Erfasst Produkte mit | Schritte |
|---|---|---|
| *Neue Herstellerversionen übernehmen* | Hersteller ⯈ lokal | *Von URL laden* → *Analysieren* → *Hochladen* → *Paket bauen* → *Paket abholen* |
| *Lokale Änderungen bauen* | lokal ⯈, ✗ oder ⛭ Server | *Hochladen* → *Paket bauen* → *Paket abholen* |
| *Gebaute Pakete einspielen* | Server ⯈ Depot | *Auf Depot einspielen* |
| *Pakete nach dist/ abholen* | Server ⯈ oder ✗ dist/ | *Paket abholen* |

Vorher nennt ein Fenster Produkte und Schritte: *Starten* führt sie aus, *Nur auswählen* wählt
nur die Zeilen aus, damit du einen beliebigen anderen Schritt darauf anwenden kannst. Manche
Unterschiede bleiben bewusst draußen; das Fenster nennt sie, nach Grund zusammengefasst:

* ein rotes ⯇ wird nie angefasst, daraus würde ein Downgrade;
* ein Produkt, das auf dem Depot fehlt (✗), wird nicht erstmals eingespielt. Das macht es für die
  Clients sichtbar und bleibt eine Entscheidung für jedes Produkt einzeln;
* Einspielen und Abholen nehmen nur einen Stand, der auf dem Server auch **gebaut** ist; sonst
  erst *Lokale Änderungen bauen*;
* eine neue Herstellerversion nur, wo *Von URL laden* die aktuelle Datei holt (Spalte *URL* ✓
  oder ↻). Bei einer festen Adresse mit Versionsnummer (! oder ‼) käme wieder die alte Datei;
* gebaut werden nur Produkte, deren Installerdatei da ist und deren `probe.json` passt.

Die drei unteren Einträge brauchen den Serverstand und sind ohne ihn ausgegraut. Das Fenster zu
den Herstellerversionen nennt, wann sie zuletzt geprüft wurden; ist das länger her, vorher
*Versionen prüfen*. Nach *Von URL laden* öffnet sich wie gewohnt für jedes Produkt das
Bestätigungsfenster; *Verwerfen* überspringt nur dieses eine Produkt. Hat die geladene Datei
dieselbe Version wie bisher, wird das Produkt ohne Fenster übersprungen: Dann sind sich
Versionsprüfung und Download nicht einig. Beispiel Python 3.13: endoflife.date meldete 3.13.18,
diese Version gibt es aber nur als Quellcode, also keinen neueren Windows-Installer zum Laden.
Das Protokoll sagt, wo du nachsehen musst (*Prüfadresse suchen …* bzw. *Download-Adresse
einrichten …*). Der Haken *Paketversion
beim Hochladen erhöhen* gilt für diese Einträge nicht, sonst bekäme jedes Produkt der Liste eine
zusätzliche Paketversion; eine neue Produktversion beginnt ohnehin wieder bei Paketversion 1.

**Eine SSH-Verbindung je Phase, egal wie viele Produkte ausgewählt sind:** eine zum Hochladen
(das Archiv bzw. rsync samt Merkzettel), eine für *Paket bauen* und *Auf Depot einspielen* aller
Produkte zusammen, eine zum Abholen und eine zum Aufräumen. Welche Produkte auf dem Server
geklappt haben, meldet `opsi-build.sh` in seiner letzten Zeile
(`OFW-ERGEBNIS erfolgreich=… fehlgeschlagen=…`). Mit *bei Fehler ganz abbrechen* hört es nach dem
ersten fehlgeschlagenen Produkt auf; die übrigen gelten dann als fehlgeschlagen.

**Der Archiv-Abgleich packt nicht einfach drüber aus.** Das gilt für die Übertragung als Archiv
(`scp`) und für den Werkzeugabgleich beim ersten Zugriff auf den Server. Das Python-Programm, das auf dem
Server auspackt, reist im Archiv mit, du musst dort also vorher nichts installieren. Es prüft den
vollständigen gzip-Strom, die erlaubten Pfade und den neuen Merkzettel der Werkzeuge, bevor es
vorbereitete Dateien übernimmt.

- Jede ausgewählte Produktquelle wird **komplett ersetzt**. Auch Dateien, die nur auf dem Server
  in diesem Produktordner liegen, werden entfernt.
- Nicht ausgewählte Produktordner bleiben samt Metadaten unverändert. Ein vollständiger
  Archiv-Abgleich behält Produkte, die es nur auf dem Server gibt, und nennt sie im Protokoll.
- Weggefallene Werkzeuge werden nur entfernt, wenn sie im bisherigen gültigen Merkzettel stehen
  und ihr Inhalt noch zu der dort hinterlegten SHA256-Summe passt. Eine zweite Prüfung der
  gesicherten Datei sichert das Löschen zusätzlich ab. Unbekannte Werkzeuge bleiben erhalten,
  veränderte alte Werkzeuge ebenfalls, mit einer Warnung. Ohne alten Merkzettel wird nichts
  gelöscht; ist der alte Merkzettel beschädigt, bricht der Abgleich ab.
- Andere mitgelieferte Dateien aus dem Repository werden aktualisiert, aber nicht einfach
  gelöscht, nur weil sie lokal fehlen. Der Abgleich ist also kein vollständiger Spiegel des
  Repositorys. Bauergebnisse, Paketablagen, Logs und die lokale Konfiguration mit den
  Zugangsdaten sind vom Löschen ausgenommen.

Vorbereitung und Sicherung liegen unter `.ofw-sync-*` im Repository auf dem Server. **Plan
deshalb zusätzlichen freien Platz für den neuen Stand und die ausgetauschten alten Dateien
ein.** Scheitert die Übernahme, wird der bisherige Stand zurückgespielt; der neue Merkzettel der
Werkzeuge kommt ganz zum Schluss. Misslingt auch das Zurückspielen, nennt die Fehlermeldung
`Sicherung behalten:` mit dem aufbewahrten Verzeichnis. Lösch es nicht, sondern stell vor dem
nächsten Abgleich den alten Stand daraus wieder her.

Die Sperre `.ofw-sync-lock` verhindert, dass zwei Archive gleichzeitig ausgepackt werden. Bricht
ein Prozess ab, kann sie liegen bleiben. Dann erst sicherstellen, dass kein Abgleich mehr läuft,
die Sicherungen prüfen und erst danach die verwaiste Sperre gezielt entfernen. Von selbst wird
sie nicht freigegeben. Die Übernahme übersteht keinen Stromausfall über alle Dateien hinweg, und
sie sperrt weder rsync noch Schreibzugriffe von Hand oder ein gleichzeitiges Einspielen. Solche
Schreibvorgänge also nicht parallel laufen lassen. Symlinkziele und Konflikte zwischen Dateien
und Verzeichnissen werden vor der Übernahme abgelehnt und nicht durch Löschen aufgelöst. An den
Regeln für den rsync-Spiegel hat sich dadurch nichts geändert.

**Properties beim Einspielen** entspricht `opsi-package-manager -p` und betrifft die
**Vorgabewerte der Properties auf dem Depot**, nicht die Werte, die du in configed einem Client
oder einer Gruppe gegeben hast. Die bleiben immer erhalten.

| Auswahl | Wirkung |
|---|---|
| `keep` (Vorgabe) | Die Vorgaben auf dem Depot bleiben; nur neu hinzugekommene Properties bekommen die aus dem Paket |
| `package` | Die Vorgaben aus dem Paket gelten und überschreiben die auf dem Depot |

Wichtig, wenn sich Vorgaben ändern: Setzt du in der `product.toml` einen anderen `default` für
eine eigene Property oder änderst etwas unter `[property_defaults]`, kommt das mit `keep` bei
einem schon eingespielten Produkt **nicht** an. Dafür einmal mit `package` einspielen. `ask`
(eine Rückfrage von `opsi-package-manager`) bietet das Panel nicht an, weil es über SSH kein
Terminal gibt, das sie beantworten könnte. Direkt auf dem Server geht es mit
`bash bin/build/opsi-build.sh --publish --properties ask <produkt>`.

Die Produktversion in opsi wird automatisch aus der Datei übernommen. Du musst nirgends eine
Versionsnummer eintragen.

Vergisst du Schritt 2, bricht der Bau ab und sagt genau das:

```
FEHLER: probe.json passt nicht zur vorliegenden Installerdatei.
```

### Veraltete Pakete finden

Bleibt die Frage, die davor kommt: Woher weißt du, dass es überhaupt eine neue Version *gibt*?
Dafür gibt es die Spalte **Version Hersteller** und den Knopf *Versionen prüfen*. Er fragt für
jedes Produkt die hinterlegte Adresse ab und trägt ein, was dort steht. Das Zeichen daneben
vergleicht mit deinem Stand; ⯈ heißt: Der Hersteller ist weiter.

**Eingerichtet wird das je Produkt** mit drei Schlüsseln in `[source]`:

```toml
[source]
checkUrl   = "https://product-details.mozilla.org/1.0/firefox_versions.json"
checkJson  = "LATEST_FIREFOX_VERSION"
checkRegex = ""
```

`checkUrl` ist **nicht** die Download-Adresse: Dort wird keine Datei geladen, sondern eine
Auskunft abgefragt. `checkJson` greift in die Antwort, in Punktschreibweise; eine Zahl steht für
eine Position in einer Liste (`assets.0.name`, `0.version.semver`). `checkRegex` holt aus dem
Ergebnis heraus, was wirklich die Version ist; es zählt Gruppe 1. Firefox ESR zeigt, wofür das
gut ist: Mozilla nennt dort `140.16.0esr`, und `([0-9.]+)` macht `140.16.0` daraus. Für alles auf
GitHub wird `https://api.github.com/repos/<owner>/<repo>/releases/latest` mit
`checkJson = "tag_name"` und `checkRegex = '^(?:[A-Za-z]+[._-]?)?(\d+(?:\.\d+)*)$'`
vorgeschlagen. Das erkennt Tags wie `v2.56.0`, `RELEASE.2.9.0`, `release-1.2.3` und `26.03`.
Tags mit einem Anhang (`v2.56.0.windows.2`, `1.2.3-rc1`, `jdk-21.0.5+11`) brauchen einen eigenen
Ausdruck. Der Vorschlag meldet dann, dass er nicht passt, statt die Nummer stillschweigend zu
kürzen.

**Wenn Finden nicht reicht:** Manche Hersteller schreiben etwas *mitten* in die Nummer, und dann
kommst du mit einem Ausdruck allein nicht weiter. Dafür gibt es `checkReplace`. Es wird
geschrieben wie der Ersatz bei `re.sub`; `\1` und `\2` stehen für die Klammergruppen:

```toml
# Git for Windows meldet "v2.55.0.windows.5", installiert wird "2.55.0.5" -
# bei ".windows.1" aber schlicht "2.56.0". Deshalb bleibt die zweite Gruppe
# bei 1 leer.
checkJson    = "tag_name"
checkRegex   = "(\\d+(?:\\.\\d+)*)\\.windows\\.(?:1$|(\\d+))"
checkReplace = "\\1.\\2"

# Adoptium meldet semver "21.0.12+101.0.LTS", in der MSI steht "21.0.12.101".
checkJson    = "0.version.semver"
checkRegex   = "([\\d.]+)\\+(\\d+)"
checkReplace = "\\1.\\2"
```

Ohne das stünde bei beiden dauerhaft ein ⯈, obwohl nichts zu tun ist. Und ein Zeichen, das immer
leuchtet, beachtet bald niemand mehr.

Eine Gruppe, die nichts getroffen hat, setzt der Ersatz leer ein. Punkte, die dadurch am Rand
oder doppelt übrig bleiben, fallen weg. Aus `\1.\2` wird bei `v2.56.0.windows.1` also `2.56.0`
und nicht `2.56.0.`. So lässt sich „die Zahl hängt nur manchmal dran“ ausdrücken. Beim
Adoptium-Beispiel lohnt sich beim nächsten Release ein Blick, ob die Zählweise geblieben ist.
Solche Zuordnungen sind Herstellerlaune, keine Norm.

### Woher man die Adresse bekommt

Das ist die eigentliche Arbeit. Dafür gibt es den Menüpunkt *Produkt → Prüfadresse suchen …* mit
**drei Quellen**. Keine davon kennt alles, deshalb alle drei:

| Knopf | Was er tut | Taugt für |
|---|---|---|
| **Evergreen** | durchsucht [EUCPilots/evergreen-apps](https://github.com/EUCPilots/evergreen-apps) mit rund 570 Manifesten, eines pro Anwendung; `Get.Update.Uri` darin ist die Adresse, `MatchVersion` der Ausdruck | die verbreiteten Unternehmensanwendungen |
| **GitHub** | sucht das Repository (nach Sternen sortiert) und baut daraus die Adresse der Releases-API. Steht in `[source] url` schon eine `github.com`-Adresse, ist das Repository ohne jede Anfrage bekannt und steht beim Öffnen des Fensters schon da | alles, was seine Releases auf GitHub veröffentlicht |
| **Chocolatey** | fragt die Paketschnittstelle ab und zeigt die gefundene Version sofort; außerdem wird das `update.ps1` des Pakets danach durchsucht, ob es eine Auskunft des Herstellers selbst nennt | den Rest, denn Chocolatey deckt praktisch alles ab, was es für Windows gibt |

Nach der Auswahl holt *Adresse prüfen* die Antwort und bietet die infrage kommenden Felder zur
Auswahl an, für JSON und für XML. Den Pfad musst du also nicht raten.

Alle Netzabfragen dieses Fensters laufen im Hintergrund, auch das Lesen eines
Evergreen-Manifests, die Prüfung des angeklickten Felds und der Probelauf nach *Übernehmen*.
Während einer Anfrage sind die Aktionsknöpfe gesperrt, das Fenster lässt sich aber weiter
bedienen. Änderst du ein Eingabefeld, wird die ausstehende Antwort nicht mehr eingesetzt, selbst
wenn du den alten Text wiederherstellst. Starte dann die Suche oder Prüfung neu.

*Abbrechen* und das Schließkreuz schließen das Fenster und verwerfen Ergebnisse, die noch nicht
übernommen sind. Eine laufende HTTP-Anfrage wird dabei nicht hart abgebrochen, sondern läuft mit
ihren üblichen Zeitlimits weiter. Bis ihr Ende verarbeitet ist, bleibt das Panel für diesen
Auftrag belegt. *Übernehmen* speichert dagegen die Einstellungen und schließt das Fenster. Der
anschließende Probelauf läuft im Hintergrund weiter: Erfolg oder Fehler erscheinen im Protokoll,
und die Produktliste wird aktualisiert. Wer das Fenster schließt, macht bereits gespeicherte
Einstellungen damit nicht rückgängig.

Eine weitere Quelle hat keinen Knopf, weil sie sich nicht durchsuchen lässt. Sie hat aber schon
zweimal geholfen: **[endoflife.date](https://endoflife.date)** führt für jedes Produkt die
aktuellen Stände pro Versionszweig, als JSON und unter einer stabilen Adresse. Für LibreOffice
(`/api/libreoffice.json`, der erste Eintrag ist der neueste Zyklus) und für Python
(`/api/python/3.14.json`, Feld `latest`) ist das der sauberste Weg. python.org hat zwar eine API,
liefert aber 268 Releases in aufsteigender Reihenfolge, aus denen sich „das neueste 3.13“ nicht
mit einem Pfad herausgreifen lässt.

**Vorsicht bei Python:** Bekommt ein Zweig nur noch Sicherheitskorrekturen, erscheinen seine
Releases nur noch als Quellcode, ohne Windows-Installer. endoflife.date meldet sie trotzdem
(3.13.18 im November 2026), und *Von URL laden* holt dann immer wieder den vorigen Installer.
Für einen solchen Zweig fragst du stattdessen die Windows-Downloadseite: `python3-13` nimmt
`checkUrl = "https://www.python.org/downloads/windows/"` mit
`checkRegex = "python-(3)\\.(13)\\.(\\d+)-amd64\\.exe"`; die Seite nennt den neuesten
Installer jedes Zweigs zuerst.

### Die Regel aus einer bekannten Version ableiten

Manche Seiten zeigen die Version, aber keine der drei Quellen hat dafür eine fertige Adresse -
typisch die Downloadseite eines Herstellers. Dafür hat *Prüfadresse suchen …* einen zweiten Weg,
bei dem niemand einen Ausdruck schreiben muss: **Seite durchsuchen**.

1. Die Seite bei `checkUrl` eintragen (zum Beispiel die Downloadseite des Herstellers).
2. *Beispiel* enthält eine Version, die auf dieser Seite zu sehen ist. Sie ist vorbelegt mit der
   Version der Datei im Paket (`probe.json`), ersatzweise mit der zuletzt vom Hersteller
   gemeldeten. Zeigt die Seite inzwischen eine neuere, diese eintragen: dann wird genau die Stelle
   gefunden, an der die aktuelle Version steht. Gebraucht werden mindestens zwei Zahlen
   (`3.72.0`); eine einzelne `131` steht auf jeder Seite an hundert Stellen.
3. *Seite durchsuchen* liest die Seite und das, was zu ihr gehört, und sucht darin die Version.
   Aus jeder Fundstelle wird eine Regel gebildet, und jede Regel wird sofort mit demselben Code
   ausprobiert, den *Versionen prüfen* benutzt. In der Liste steht nur, was dabei wirklich die
   Beispielversion oder eine neuere geliefert hat - geraten wird nichts.
4. Eine Zeile anklicken. Alle Felder werden gesetzt, auch die leeren, damit kein Ausdruck eines
   früheren Versuchs stehen bleibt. Der Text darunter sagt, was die Regel jetzt liefert und wo
   sie gefunden wurde. Das mit dem vergleichen, was die Seite im Browser zeigt, dann *Übernehmen*.

Was die Zeichen vor jeder Zeile heißen:

| Zeichen | Bedeutung |
|---|---|
| `=` | die Regel liefert dieselbe Version wie das Beispiel (abschließende Nullen zählen nicht: `11.1.2` ist `11.1.2.0`) |
| `~` | dieselbe Version, der Hersteller nennt aber eine Stelle weniger als die Datei (`7.4.14` zu `7.4.14.2400`) |
| `>` | eine neuere Version als das Beispiel. Entweder ist ein Update fällig, oder das Beispiel ist veraltet und die Seite nennt alte und neue nebeneinander |
| `(!)` | die Adresse sieht nach einer Datei aus, die bei jeder Auslieferung neu benannt wird (`app.3f2a1c9e.js`); die Regel hält dann nur bis zum nächsten Umbau der Seite |

Nennt die Seite alte und neue Version nebeneinander, wird ein Ausdruck, der nur die alte Zeile
trifft, *nicht* angeboten: er meldete für immer diese eine. Die Regel liest dann die neueste
(`checkPick = highest`), und ein Hinweis sagt es.

**Einem Zweig folgen.** Wer einen Zweig verfolgt (Python 3.13, nicht Python überhaupt), bekäme
mit `highest` über die ganze Seite die 3.16. Zu jedem `highest`-Vorschlag, der aus dem Zweig des
Beispiels herausführt, bildet die Suche deshalb eine Variante, die im Zweig bleibt: die ersten
Zahlen des Beispiels stehen fest (`(3\.13(?:\.\d+)+)` statt der freien Gruppe), und die Zeile
trägt `[Zweig 3.13]`. Sie steht *vor* dem Vorschlag, aus dem sie entstand, wird wie jeder geprüft
und erscheint nur, wenn das Beispiel mindestens drei Zahlen hat und die Variante mindestens das
Beispiel liefert. Eine Liste kann Versionen nennen, zu denen es (noch) keinen Installer gibt; nach
*Übernehmen* zeigt die Spalte *URL* `≠`, wenn Version und Download auseinanderlaufen.

**Ein Beispiel, das nur ein Zweig ist.** `3.13` ist gleich `3.13.0` (abschließende Nullen zählen
nicht), eine Seite mit 3.13.0 träfe also am ältesten Eintrag. Nennt die Seite drei oder mehr
Versionen, die so beginnen, sagt ein Hinweis es und schlägt eine volle Version vor.

**Vorschläge an einer Listenposition.** Eine Regel wie `checkJson 177.name` liest den 178.
Eintrag einer Liste und meldet für immer diese eine Version, so sicher das `=` auch aussieht.
Solche Zeilen tragen `(!)` samt Warnung und stehen *hinter* allen anderen. Die Position `0`
(der erste Eintrag) gilt nicht so.

**Was gelesen wird.** Die Seite selbst (samt eingebettetem JSON), Rahmen und angemeldete Feeds
(RSS, Atom, JSON), die Skripte der Seite und die Datenadressen, die Seite und Skripte nennen
(`.json`, `.xml`, `/api/…`, `?version=…`). Eine Seite, die ihre Daten per JavaScript nachlädt,
nennt die Adresse dieser Daten meist in einem Skript; dann wird sie gefunden. Gewöhnlichen
Verweisen wird nicht gefolgt, und eine Seite, die selbst schon JSON oder XML ist, lädt nichts
weiter nach. Grenzen: insgesamt 24 Abrufe und 90 Sekunden, ein Skript bis 4 MB, eine Seite bis
8 MB. Eine Adresse im privaten Netz wird nur abgerufen, wenn die Seite selbst dort liegt - auch ein
Name, der auf eine solche zeigt (`intern.fremd.example` auf 192.168.0.5): Der Name wird vorher
aufgelöst, einmal je Name, und abgelehnt, sobald eine seiner Adressen nicht öffentlich ist. Ein
Name, der sich hier nicht auflösen lässt (ein Proxy löst ihn auf), wird nicht abgelehnt. Eine
Antwort über 1 MB wird auch dann nicht angeboten, wenn die Version darin steht, weil *Versionen
prüfen* sie ebenfalls nicht läse; ein Hinweis sagt es.

**Wie eine Regel entsteht.**

* *JSON und XML:* der Pfad zum Wert. Steht Beiwerk um den Wert (`v3.72.0`), kommt ein Ausdruck
  dazu; ist die Version anders geschrieben (`3_72_0`, `21.0.13+9`), auch ein `checkReplace`, das
  sie zusammensetzt. Steht dieselbe Version bei mehreren Systemen, kommen die Pfade, die Windows
  nennen, zuerst und die für andere Systeme zuletzt.
* *Listen:* wo sich ein Eintrag an einem Merkmal erkennen lässt, steht der Pfad mit diesem
  (`Releases[Platform=Windows]`) und als zweite Zeile mit seinem Platz (`Releases.0`). Welches von
  beiden gemeint ist, weißt nur du: „der Eintrag für Windows“ ist ein Merkmal, „die neueste
  Veröffentlichung“ ein Platz. Wird eine Liste von Versionen gelesen (Verzeichnisliste,
  Änderungsprotokoll), bekommt die Regel `checkPick = highest`.
* *Text und HTML:* ein Ausdruck mit einem Anker links von der Version. Der Anker wächst, bis ein
  Wort darin steht, das etwas bedeutet (`Download FileZilla Client `, `class="versionname"`).
  Blosses Gerüst wie `<strong>` wird nicht akzeptiert: Morgen träfe es irgendeine andere fette
  Zahl.

**Grenzen.**

* JavaScript wird nicht ausgeführt. Eine Seite, die die Adresse ihrer Daten erst zur Laufzeit
  zusammensetzt oder ihren Inhalt im Browser entschlüsselt, ergibt nichts; der Dialog sagt das.
* Schreibt die Datei ihre Version anders als der Hersteller (Python: Datei `3.13.17150`, Seite
  `3.13.17`), wird nichts gefunden. Dann die Version der Seite als Beispiel eintragen; den Umbau
  leistet `checkReplace` von Hand.
* Gemessen, nur lesend, an den 25 Produkten dieses Repositorys mit `checkUrl`: bei 23 findet die
  Suche eine Regel mit genau der Version der bestehenden. Die anderen zwei sind die
  Python-Produkte aus dem vorigen Punkt.

Alle Abrufe der Suche laufen im Hintergrund. Das Schließen des Fensters hält sie davon ab, weitere
Abrufe zu beginnen; der gerade laufende wird noch beendet. Ändert sich *Beispiel* oder ein
anderes Feld, ist ein ausstehendes Ergebnis hinfällig, wie sonst in diesem Fenster auch.

**Übernehmen.** *Übernehmen* schreibt die Felder und läuft dann zur Probe eine Prüfung. Zwei
Dinge sind dabei neu. Liest das Produkt seine Download-Adresse mit `urlRegex` aus der Antwort von
`checkUrl` (`urlPage` leer) und du wechselst `checkUrl` auf eine andere Antwort, bleibt die alte
Seite als `urlPage` stehen - sonst stünde `urlRegex` vor einer Seite, für die er nie
geschrieben war („urlRegex passt auf nichts“). Das Protokoll sagt es. Und die Probe vergleicht
das Ergebnis mit dem, was schon da ist: Eine Regel, die *weniger* meldet als die lokale Version,
oder eine Download-Adresse, die sich nicht ermitteln lässt, erscheint als `ACHTUNG`-Zeile im
Protokoll.

**Prüfadresse (die Feldauswahl).** *Adresse prüfen* bietet die Felder der Antwort an. Von einer
langen Liste (mehr als sechs Einträge) zeigt es die ersten zwei und die letzten zwei Einträge
statt nur der ersten drei: python.org führt 505 Releases aufsteigend, und die ersten drei sind
Python 2. Ein Hinweis verweist dann auf *Seite durchsuchen*.

Auf der Kommandozeile: `python bin\win\versionsearch.py <adresse> <version>` oder
`python bin\win\versionsearch.py <produkt-id> [version]`.

### Den richtigen Eintrag aus einer Liste greifen

Antworten enthalten oft mehrere Varianten derselben Sache, und dann ist die Position der falsche
Griff. Eine eckige Klammer wählt stattdessen nach dem Inhalt aus, in JSON nach Feldern, in XML
nach Attributen:

```toml
# Microsoft führt unter einem Edge-Kanal alle Plattformen in einem Topf,
# und der erste Eintrag ist dort Linux.
checkUrl  = "https://edgeupdates.microsoft.com/api/products?view=enterprise"
checkJson = "[Product=Stable].Releases[Platform=Windows,Architecture=x64].ProductVersion"

# In XML greift dieselbe Klammer auf Attribute zu.
checkXml  = "bundle[id=Editor.x64]/update@version"
```

Mehrere Bedingungen werden mit Komma verbunden. Verglichen wird als Text, ohne Rücksicht auf
Groß- und Kleinschreibung, und genommen wird der erste Treffer. Passt nichts, nennt die
Fehlermeldung die Werte, die dort tatsächlich vorkommen.

### Vorsicht bei gestaffelter Auslieferung

Die unangenehmste Falle, und sie sieht harmlos aus: **Eine Version, die es gibt, ist nicht
automatisch eine Version, die man auch bekommt.** Google rollt Chrome gestaffelt aus. Die
Versionsliste nannte am 18.09.2026 schon `154.0.8037.44`, ausgeliefert an 0,5 % der
Installationen, während jeder Download `153.0.8010.53` lieferte. Die Spalte hätte wochenlang ein
Update gemeldet, das man so gar nicht bekommen konnte.

Deshalb fragt der Chrome-Eintrag `/releases` statt `/versions` ab, mit zwei Filtern:
`endtime=none` für „läuft gerade“ und `fraction>=0.5` für „die Mehrheit bekommt sie“. Wo eine
Schnittstelle so etwas anbietet, lohnt sich der Blick, ob sie zwischen *bekannt* und
*ausgeliefert* unterscheidet.

Drei Dinge aus der Praxis, die Zeit sparen:

* **Chocolatey meldet die Version des Pakets**, nicht die des Herstellers. Meistens ist das
  dieselbe, gelegentlich hinkt sie einen Tag hinterher. Wo es eine Auskunft des Herstellers gibt,
  ist sie die bessere Wahl.
* **Ein Repository auf GitHub heißt nicht, dass es dort auch Releases gibt.** TortoiseGit spiegelt
  dort nur den Quelltext, die Releases-API antwortet mit 404. Dann bleibt Chocolatey.
* **Unbekannte Paketnamen quittiert Chocolatey mit HTTP 406**, nicht mit einem leeren Ergebnis.
  Das Fenster übersetzt das. Den richtigen Namen findest du in der Adresse auf
  `community.chocolatey.org/packages/<name>`.

Und drei Programme, für die keine der Quellen etwas hergibt: der **Brother P-touch Editor**,
**Sizer** und **USB Network Gate**. Das ist kleine oder an Hardware gebundene Software ohne
öffentliche Versionsauskunft. Dort bleibt die Spalte leer, und das ist auch die richtige Antwort.
Dasselbe gilt für die **Defender-Updates**: Sie erscheinen mehrmals täglich, eine Prüfung wäre
sinnlos. Bei den **Windows-Updates** übernimmt das die Monatsroutine in Abschnitt 7.

Was in keiner der drei Quellen steht, trägst du von Hand ein. Alle drei sind fremde Projekte und
dienen nur zum Nachschlagen. Fällt eines aus, kostet das Bequemlichkeit, sonst nichts.

### Andere Formate als JSON

Antwortet eine Adresse mit **XML**, tritt `checkXml` an die Stelle von `checkJson`. Namensräume
werden dabei ignoriert. Sonst hieße das Feld in der Chocolatey-Antwort
`{http://schemas.microsoft.com/ado/2007/08/dataservices}Version`, und das will niemand in seiner
`product.toml` stehen haben:

```toml
checkUrl = "https://community.chocolatey.org/api/v2/Packages()?$filter=(tolower(Id)%20eq%20'filezilla')%20and%20IsLatestVersion"
checkXml = "entry/properties/Version"
```

Für **YAML** gibt es absichtlich keinen eigenen Schlüssel. Die Standardbibliothek kann YAML nicht
lesen, und ein eigener Parser wäre für die Aufgabe „eine Zeile finden“ weit übers Ziel
hinausgeschossen. Bleiben `checkJson` und `checkXml` leer, gilt die Antwort als reiner Text, und
ein **verankerter** Ausdruck holt die Version heraus:

```toml
# Die Zeile lautet dort "softwareVersion: Zabbix 7.4.14" - alles bis zur
# ersten Ziffer wird uebersprungen.
checkUrl   = "https://raw.githubusercontent.com/zabbix/zabbix/refs/heads/master/publiccode.yml"
checkRegex = "softwareVersion:[^0-9]*([0-9.]+)"
```

Auf den Anker kommt es an: `([0-9.]+)` allein liefert in derselben Datei `0.5.0`, die Version des
Dateiformats, die weiter oben steht. Das ist ausprobiert, nicht ausgedacht. Dasselbe gilt für
jede andere Antwort, die einfach nur Text ist.

**Wo das Ergebnis landet:** in `products/<id>/check.json`, neben `probe.json`. Das ist Absicht:
Geprüft wird auf dem Rechner mit Internetzugang, angesehen aber auch auf dem Rechner am
opsi-Server. Dort füllt sich die Spalte trotzdem, mit dem Stand von letztem Mal.

Drei Dinge, die die Prüfung **nicht** tut:

* Sie sucht die Version nicht auf Downloadseiten. Wo es keine maschinenlesbare Auskunft gibt,
  bleibt die Spalte leer. Warum das so ist, steht in
  [docs/download-adressen-hintergrund.md](download-adressen-hintergrund.md). (Die Download-*Adresse* dagegen lässt
  sich von einer Seite ablesen, siehe den nächsten Abschnitt.)
* Sie lädt nichts herunter. Das bleibt Sache von *Von URL laden*, und ob die neue Version taugt,
  entscheidest du.
* Sie läuft nicht von selbst, weder beim Start noch bei *Alles ausführen*. Am opsi-Server gäbe es
  dafür kein Internet, und jeder Start würde in Zeitüberschreitungen laufen.

Scheitert eine Abfrage, bleibt die zuletzt bekannte Version stehen, und der Grund steht im
Protokoll. Eine Störung im Netz soll nicht löschen, was gestern noch galt.

### Download-Adressen, die nicht veralten

<img src="images/download-adresse.png" alt="Dialog Download-Adresse einrichten" width="700">

Enthält `[source] url` eine Versionsnummer (`…/v8.9.8/npp.8.9.8.Installer.x64.msi`), lädt *Von
URL laden* auch dann noch die alte Datei, wenn der Hersteller längst weiter ist. Das geht ohne
Fehler und fällt deshalb niemandem auf. Die Spalte **URL** zeigt dir für jedes Produkt, woran du
bist (halt die Maus über ein Zeichen, dann steht dort, was zu tun ist):

| Zeichen | Bedeutung |
|---|---|
| ✓ | feste Adresse ohne Versionsnummer, bleibt gültig |
| ↻ | die Adresse wird bei jedem Laden von einer Seite des Herstellers abgelesen, bleibt gültig |
| ! | feste Adresse mit Versionsnummer, veraltet mit dem nächsten Release |
| ‼ | wie !, und der Hersteller ist schon weiter: Es würde wieder die alte Version geladen. *Von URL laden* warnt dann auch im Protokoll |
| ≠ | die Adresse geht, aber Prüfquelle und Datei beim Hersteller passen nicht zusammen; siehe unten |
| ✗ | das Ablesen oder Abrufen der Adresse ist beim letzten *Versionen prüfen* gescheitert |
| – | keine Adresse; *Von URL laden* ist ausgegraut, wenn nur solche Produkte ausgewählt sind |

**Was ≠ heißt.** *Versionen prüfen* fragt die Adresse nach ihren Kopfzeilen (kein
Download) und hält Dateiname und Größe in `check.json` fest (`download_probe`). ≠ erscheint, wenn

* der Dateiname eine höhere Version trägt, als die Prüfquelle meldet (Chocolatey nannte
  FileZilla 3.71.1, als der Hersteller schon 3.72.0 auslieferte), oder
* die Datei des Herstellers von der lokalen abweicht (Name oder Größe) und die Quelle nichts
  Neueres meldet - oder gar keine Version, wie bei einer Adresse, die nie eine enthält.
* die Quelle **weniger** meldet, als die lokale Datei trägt: Sie hinkt hinterher oder liest die
  falsche Stelle - etwa einen anderen Zweig. Gemessen an Python 3.13: eine Liste aller Releases,
  deren höchster Treffer 3.13.9 war, während 3.13.17 längst lokal lag.
* die Quelle **mehr** meldet als lokal, die Adresse aber weiter dieselbe Datei liefert, die schon
  lokal liegt. Dann gibt es zu dieser Version dort (noch) keinen Installer - 3.13.18 erschien nur
  als Quelltext -, und *Von URL laden* holte immer wieder den alten Stand.

**Dieselbe Datei, andere Schreibweise.** Manchmal liest die Prüfquelle den richtigen Release, und
die MSI schreibt ihn nur anders. Eclipse Temurin: Der Patch-Release 21.0.13.1+2 ist in der MSI
21.0.13.10002, die API meldet aber 21.0.13.1.2 (und 21.0.12.1+1 war 21.0.12.101 - die Füllbreite
wechselt von Release zu Release, keine Regel kann das nachbilden). Liefert der Hersteller genau die
lokale Datei aus (gleicher Name und gleiche Größe) und nennt ihr Name die Zahlen der gemeldeten
Version (mindestens drei, in dieser Reihenfolge), zeigt die Spalte zwischen *Version Hersteller*
und *Version lokal* ein ✓ statt eines Pfeils, ihr Mouse-Over sagt warum, und die Quelle gilt nicht
als hinterherhinkend. Eine Quelle, die an der falschen Stelle liest, besteht das nicht:
python-3.13.17-amd64.exe enthält nicht 3.13.9.

Maßgeblich ist danach, was *Analysieren* in der Datei findet, nicht die Prüfquelle. Ein
gewöhnliches Update (Quelle neuer als lokal) wird nicht markiert; das zeigt die Spalte
*Version Hersteller*. Verglichen wird nur eine Datei, die von der Adresse des Herstellers
kam: eine von Hand ausgetauschte oder ein Archiv (ZIP) wird nicht verglichen.

**Adressvorlage.** Enthält `url` ein `{version}`, ist das eine Vorlage: Die Herstellerversion
aus der Prüfung wird eingesetzt, eine Seite muss nicht gelesen werden. Beispiel, ohne
`urlRegex`:

```toml
url        = "https://www.pdf-xchange.com/downloads/EditorV11.x64.msi?version={version}"
checkUrl   = "https://www.pdf-xchange.com/downloads"
checkRegex = 'Latest Stable Release:\s*<span class="versionname"><strong>([\d.]+)'
```

Die Kopfprobe zeigt dann, ob es beim Hersteller eine Datei zu dieser Version gibt. Wenn nicht
(404 oder eine Webseite statt einer Datei), steht das Produkt auf ✗ mit dem Grund - statt still
etwas anderes zu laden. Eine feste `url` ohne `{version}` wird genauso geprüft.

**Abhilfe bei ! und ‼:** die Adresse ablesen, statt sie fest einzutragen. Dafür gibt es drei
Schlüssel in `[source]`. Einrichten und ausprobieren kannst du das unter *Produkt →
Download-Adresse einrichten …*:

```toml
# GitHub: die Releases-API aus checkUrl nennt die Adressen gleich mit - urlPage bleibt leer
urlRegex = '"browser_download_url":\s*"([^"]*/npp\.[\d.]+\.Installer\.x64\.msi)"'

# Downloadseite, die alle Versionen auflistet: die höchste gewinnt.
# Gemessen wird am Dateinamen, auch ohne Punkte (7z2600 vor 7z2501).
urlPage  = "https://www.python.org/downloads/windows/"
urlRegex = 'href="([^"]*/python-3\.13\.\d+-amd64\.exe)"'
urlPick  = "highest"

# Verzeichnisliste, {version} kommt aus der Versionsprüfung
urlPage  = "https://cdn.zabbix.com/zabbix/binaries/stable/7.4/{version}/"
urlRegex = 'href="([^"]*zabbix_agent2-[\d.]+-windows-amd64-openssl\.msi)"'
```

Gruppe 1 des Ausdrucks ist die Adresse; relative Adressen und `&amp;` werden aufgelöst.

**Welche Seite gelesen wird:** Steht in `urlPage` etwas, ist es diese Seite. Ist `urlPage` leer,
wird die Antwort der Prüfadresse (`checkUrl`) gelesen. Bei GitHub nennt die Releases-API Version
und Adressen in einer einzigen Antwort, das spart die zweite Anfrage. Gibt es weder das eine noch
das andere, lässt sich nichts ermitteln. Das Fenster sagt das dann in Rot unter dem Feld
*urlPage* und nimmt eine solche Regel nicht an.

**Der kurze Weg bei GitHub:** Hat das Produkt eine feste GitHub-Adresse
(`…/releases/download/v5.1.12/paint.net.5.1.12.winmsi.x64.zip`), stehen beim Öffnen des Fensters
schon die Seite (die Releases-API des Projekts) und der Ausdruck in den Feldern. *Seite holen*
zeigt, was er trifft, und *Übernehmen* trägt alles ein. Hat das Produkt noch keine
Versionsprüfung, ist der Haken **„Diese Seite auch als Versionsprüfung eintragen“** gesetzt. Dann
schreibt *Übernehmen* die Seite als `checkUrl` (mit `checkJson = "tag_name"`) und lässt `urlPage`
leer. Version und Download-Adresse kommen danach aus derselben Anfrage, und die Spalte *Version
Hersteller* füllt sich. Schreibt das Projekt seine Tags ungewöhnlich und passt die abgelesene
Version deshalb nicht, hilft *Produkt → Prüfadresse suchen …*.

**Vorschlag einsetzen:** Dieser Knopf bildet die Regel aus der bisherigen festen Adresse (`url`)
und zeigt sofort, was sie trifft. Die Seite trägt er nur ein, wenn `urlPage` leer ist und sie
sich aus der Adresse ergibt (GitHub). Den Ausdruck bildet er aus dem Dateinamen: Versionsnummern
werden zu `[\d.]+`, alles andere bleibt wörtlich (`x64`, `win64`). Bei anderen Seiten als GitHub
sucht er den Dateinamen dafür in den Links der geholten Seite. Trifft der eingetragene Ausdruck
nichts, der Vorschlag aber schon, steht der Vorschlag gleich unter der Fehlermeldung. Von selbst
ersetzt das Fenster nichts, denn beim Tippen trifft ein halbfertiger Ausdruck ständig nichts.
Prüf den Vorschlag immer am Ergebnis. Auf einer Seite mit mehreren Versionszweigen (python.org:
3.13 und 3.14) trifft er alle; dort musst du den Ausdruck enger fassen oder bewusst
`urlPick = "highest"` wählen.

**Dateien auf der Seite:** Nach *Seite holen* zeigt diese Liste alle Dateien, auf die die Seite
verweist, in der Reihenfolge der Seite. Standardmäßig stehen nur Dateien darin, die das Framework
verarbeiten kann: `.msi`, `.exe`, `.msu` und `.zip` (ein ZIP-Archiv packt *Von URL laden* aus).
Ohne den Haken *nur verwendbare Installer* siehst du alles: Prüfsummen, Signaturen, Pakete für
andere Systeme und Formate, für die es hier keinen Installer-Typ gibt (`.7z`, `.msix`, `.appx`,
`.cab`). Grün markiert ist die Datei, die der aktuelle
Ausdruck wählt. Ein Doppelklick auf eine Datei (oder *Ausdruck aus Auswahl*) bildet aus ihr den
Ausdruck, genauso wie *Vorschlag einsetzen*, und sagt darunter, ob er genau diese Datei trifft.
Das hilft, wenn die richtige Datei nicht der erste Treffer ist oder der Hersteller sein
Namensschema geändert hat. KeePassXC zum Beispiel hat mit 2.8.0 aus `…-Win64.msi` ein
`…-x64.msi` gemacht, und das Release nennt über 50 Dateien. Gespeichert wird immer ein Ausdruck,
nie die Position in der Liste: Die verschiebt sich, sobald der Hersteller eine Datei hinzufügt.
Hat der Dateiname keine Versionsnummer mit Punkten oder folgt ihm ein Abfrageteil (`…exe?h=…`),
sagt das Fenster das; dann musst du den Ausdruck von Hand anpassen.

**Einen Ausdruck testen**, ohne etwas herunterzuladen:

1. Im Fenster *Seite holen*: Die Seite wird einmal geholt, danach wird der Ausdruck bei jedem
   Tastendruck darauf angewendet. Du siehst die Treffer, den gewählten Treffer und die fertige
   Adresse. Passt er auf nichts, zeigt das Fenster die Stelle in der Seite, an der die erste
   `.msi`/`.exe` steht, und, wenn es einen passenden gibt, den Vorschlag aus der festen Adresse.
2. *Adresse ermitteln* fragt die gefundene Adresse an, liest aber nur die Kopfzeilen: Ziel,
   Dateiname, Typ, Größe. Liefert sie eine Webseite statt einer Datei, erscheint eine Warnung.
3. Dasselbe auf der Kommandozeile: `python bin\win\downloadurl.py notepadplusplus`

Änderst du die Seite im Feld, nachdem sie geholt wurde, wertet das Fenster nichts Altes mehr aus
und verlangt erneut *Seite holen*.

*Versionen prüfen* liest die Adresse gleich mit ab, speichert sie in `check.json` und nennt sie
im Protokoll, oder eben den Grund, warum es nicht geklappt hat. Das gilt auch für ein Produkt, das
nur eine Regel mit eigener `urlPage` und keine Prüfadresse hat. *Von URL laden* liest die Adresse
trotzdem jedes Mal neu. Scheitert das Ablesen, bricht der Schritt mit einem Fehler ab, **ohne**
auf die alte feste Adresse auszuweichen. Seiten, die ihre Links erst per JavaScript erzeugen
(FileZilla), lassen sich so nicht lesen. Dort legst du die Datei weiterhin von Hand ab.

#### Der Installer steckt in einem ZIP-Archiv

Manche Hersteller liefern die MSI nicht direkt aus, sondern verpackt, zum Beispiel paint.net:

```
https://github.com/paintdotnet/release/releases/download/v5.1.12/paint.net.5.1.12.winmsi.x64.zip
        └─ darin: paint.net.5.1.12.winmsi.x64.msi
```

Ins Paket gehört die MSI, nicht das Archiv. *Von URL laden* und *Neues Paket anlegen* packen
deshalb aus: Liefert die Adresse ein ZIP-Archiv und endet `[source] installer` auf `.msi`, `.exe`
oder `.msu`, wird **die einzige Datei mit dieser Endung** herausgeholt und unter dem gewohnten
Namen abgelegt. Das Protokoll sagt dazu:

```
  Die Adresse liefert ein ZIP-Archiv (1 Dateien). Daraus wird ausgepackt: paint.net.5.1.12.winmsi.x64.msi
```

Eintragen musst du dafür nichts. Die Adresse selbst wird behandelt wie jede andere, bei GitHub
also mit `urlRegex`, das hier auf den Namen des Archivs zielt:

```toml
[source]
installer = "files/paintdotnet-x64.msi"
checkUrl  = "https://api.github.com/repos/paintdotnet/release/releases/latest"
checkJson = "tag_name"
urlRegex  = '"browser_download_url":\s*"([^"]*/paint\.net\.[\d.]+\.winmsi\.x64\.zip)"'
```

Liegen **mehrere** passende Dateien im Archiv, wird nicht geraten: Der Schritt bricht ab, nennt
alle Kandidaten und lässt die bisherige Installerdatei, wie sie ist. Dann legst du die Wahl mit
`urlUnpack` fest, einem regulären Ausdruck, der nur auf den Pfad der gewünschten Datei im Archiv
passt (Groß- und Kleinschreibung egal):

```toml
urlUnpack = 'x64\.msi$'
```

Die Grenzen: Gemeint ist das blanke ZIP. Eine EXE mit vorangestelltem Entpacker („WinZip
Self-Extractor“) wird nicht angefasst, denn sie kann genauso gut ein richtiger Installer sein;
dazu sagt *Analysieren* etwas. Ein Treiberpaket (`.inf`) besteht aus einem ganzen Ordner und wird
weiterhin von Hand ausgepackt. Was in einem Archiv steckt, zeigt sich erst beim Laden. *Adresse
ermitteln* im Fenster liest nur die Kopfzeilen und weist darauf hin, dass es ein Archiv ist.

---

## 5. Pakete, die nur Dateien ausrollen

Nicht jedes Paket installiert ein Programm. Konfigurationsdateien, Plugins oder Vorlagen sollen
oft nur an eine bestimmte Stelle im Dateisystem kopiert werden. Dafür gibt es
`source.type = "files"`.

```toml
[product]
id      = "notepadplusplus-extensions"
name    = "Notepad++ Erweiterungen"

[source]
type    = "files"
version = "2026.09"

[[payload]]
from = "plugins"
to   = "%ProgramFiles64Dir%\\Notepad++\\plugins"

[[payload]]
from = "config"
to   = "%ProgramData%\\Notepad++"
```

Die Dateien liegen unter `products/<id>/payload/plugins/` und `.../payload/config/`. Es gibt
**keine** `[source] installer`; der Bau lehnt sie bei diesem Typ sogar ausdrücklich ab.

**Regeln für die Quellen der Payload beim Bauen:**

* `from` ist immer relativ zu `products/<id>/payload/`. `/` und `\` werden unter Windows und
  Linux gleichermaßen als Trenner für Unterordner behandelt. Leer oder `.` bedeutet die gesamte
  Payload. Das gilt auch für die ältere Schreibweise `post.payload_target`.
* Absolute Pfade, Laufwerksangaben (auch `C:ordner`), UNC-Pfade und jede `..`-Komponente werden
  abgelehnt, bevor das Verzeichnis durchlaufen wird.
* Der gesamte Payload-Baum einschließlich seiner Wurzel muss aus echten Ordnern und normalen
  Dateien bestehen: keine symbolischen Links, keine Junctions und keine anderen
  Windows-Reparse-Points. Das gilt auch für interne oder defekte Links und für nicht ausgewählte
  Unterordner, weil die gesamte Payload ins Paket kopiert wird. Hast du bisher Links benutzt,
  leg die benötigten Dateien vorher als normale Kopien unter `payload/` ab.
* `|` und `>>` dienen intern als Trennzeichen für Listen und sind deshalb in Quelle, Ziel und
  den erzeugten Zielpfaden nicht erlaubt. Zeilenumbrüche und ungeeignete Steuerzeichen werden
  ebenfalls als Fehler gemeldet. Verzeichnisse, die sich nicht lesen lassen, werden nicht
  stillschweigend als leer behandelt.

Drei Dinge sind anders als bei einem Paket mit Installer:

**Die Version pflegst du selbst.** Es gibt keine Datei, aus der sie sich lesen ließe. Sie ist
das, was opsi vergleicht. Erhöh sie deshalb bei **jeder** inhaltlichen Änderung, sonst rollt das
Paket nicht neu aus. Bewährt hat sich das Datum: `2026.09`.

**Erkannt wird über den opsi-Marker.** Ausgerollte Dateien hinterlassen keinen Eintrag in der
Uninstall-Registry. Als Nachweis dient stattdessen der Marker unter
`HKLM\SOFTWARE\opsi.org\products\<id>`, in dem die zuletzt ausgerollte Version steht.
`detect.displayName` und die übrigen Erkennungsfelder bleiben leer.

**Die Deinstallation entfernt genau die eigenen Dateien.** Beim Bauen entsteht eine Liste aller
abgelegten Zielpfade, die mit ins Paket wandert. Entfernt wird genau diese Liste; das
Zielverzeichnis selbst bleibt bestehen. Das ist wichtig, wenn du in ein gemeinsam genutztes
Verzeichnis wie `Notepad++\plugins` kopierst: Würde das ganze Verzeichnis gelöscht, wären fremde
Plugins gleich mit weg.

Nach der Installation wird geprüft, ob **jede** Datei am Ziel liegt. Fehlt eine, endet das Paket
mit `failed` und nennt sie im Log. Ein Kopiervorgang liefert keinen Exitcode. Diese Prüfung ist
deshalb die einzige Kontrolle, dafür aber die gründlichere.

### Abhängigkeit von einem anderen Produkt

Plugins für Notepad++ ergeben ohne Notepad++ keinen Sinn. Statt das nur im `advice`-Text zu
erwähnen, trägst du es so ein, dass opsi es auswerten kann:

```toml
[[dependency]]
requiredProduct = "notepadplusplus"
action          = "setup"
requiredStatus  = "installed"
requirementType = "before"
```

Damit kümmert sich **opsi selbst** um die Reihenfolge: Wird dieses Paket auf `setup` gesetzt,
installiert opsi vorher Notepad++, falls es fehlt. Im Skript musst du nichts prüfen.

Den Alltagsfall musst du nicht von Hand eintippen: **Im Fenster nach *Analysieren* gibt es eine
Liste *Setzt voraus*** mit allen anderen Produkten des Repositorys. Was du dort markierst (mit
Strg oder Umschalt auch mehrere), landet als je ein solcher Block in der `product.toml`. Ist
nichts markiert, werden die Blöcke wieder entfernt.

Die Liste deckt absichtlich nur die einfache Form ab: „muss vorher installiert sein“, in
beliebiger Anzahl. Weicht eine Abhängigkeit davon ab (`requiredAction`,
`requirementType = "after"`, `action = "uninstall"`), zeigt das Fenster **alle** nur an und
lässt sie unangetastet. Eine bloße Produktliste würde beim Speichern sonst die Feinheiten
verlieren. Diese Fälle bleiben Handarbeit in der `product.toml`. Auch zusätzliche unbekannte
Felder sperren die einfache Liste. Beim Speichern werden eingebettete TOML-Beispiele nicht als
echte Abhängigkeiten behandelt. Die Änderung wird vollständig eingelesen und inhaltlich geprüft,
bevor eine temporäre Datei das Original in einem Schritt ersetzt. Eine Schreibweise, die sich
nicht sicher bearbeiten lässt, wird ausdrücklich abgelehnt; dann bearbeitest du die Datei von
Hand.

Verweist eine Abhängigkeit auf ein Produkt, das es im Repository nicht gibt, weist das Fenster
in Rot darauf hin, denn beim Übernehmen ginge dieser Eintrag verloren. Für ein Fremdprodukt wie
`javavm` trägst du ihn deshalb besser direkt in die `product.toml` ein.

Die fünf Felder:

| Feld | Bedeutung |
|---|---|
| `requiredProduct` | Verzeichnisname des anderen Produkts, **ohne Präfix**, genau wie bei `id`. Das Präfix aus `conf/framework.toml` kommt beim Bauen dazu |
| `action` | *unsere* Aktion, die die Abhängigkeit auslöst. Meistens `setup` |
| `requiredStatus` | `installed`: Das andere Produkt muss installiert **sein**; opsi holt es nach, falls es fehlt. Der Normalfall |
| `requiredAction` | Alternative zu `requiredStatus`: `setup` erzwingt, dass das andere Produkt in diesem Lauf **mitläuft**, auch wenn es schon installiert ist |
| `requirementType` | `before` oder `after`: vor oder nach diesem Paket |

`requiredStatus` und `requiredAction` schließen sich gegenseitig aus. Sind beide gesetzt, bricht
der Bau ab.

Außerdem prüft der Bau, ob die Abhängigkeiten einen **Ring** bilden (A braucht B, B braucht A).
Den könnte opsi nicht auflösen, und der Fehler würde sich erst auf dem Client zeigen.

> **Fremdprodukte** wie `javavm` oder `mshotfix` haben kein Präfix und liegen nicht in diesem
> Repository. Du kannst sie trotzdem angeben. Der Bau übernimmt den Namen dann unverändert und
> warnt, weil an derselben Stelle auch ein Tippfehler stehen könnte.

---

## 6. Installation von einem lokalen Verzeichnis

Normalerweise läuft die Installation direkt von der Depot-Freigabe, so ist opsi gedacht. Manche
Installer kommen damit aber nicht zurecht: Sie verlieren beim Starten von Kindprozessen die
Netzwerkanmeldung, stolpern über UNC-Pfade, oder die Verbindung reißt bei einer langen
Installation ab.

Für diese Fälle gibt es die Property **`copy_to_local`**. Ist sie gesetzt, kopiert das Paket die
Installerdateien zuerst nach `c:\opsi.org\tmp\<produkt>\files`, installiert von dort und räumt
hinterher wieder auf, auch wenn die Installation fehlgeschlagen ist. Im opsi-setup-detector
heißt dieselbe Option *„Installiere von lokalem, temporären Verzeichnis“*.

Die Vorgabe ist `false`, weil das Kopieren bei jedem Lauf Zeit und Plattenplatz kostet; bei
Firefox wären das 70 MB. Schalte es also gezielt pro Produkt oder pro Client ein, wenn ein
Installer Probleme macht. Bei Windows-Updates ist es dagegen Pflicht und deshalb dort
voreingestellt.

Vor dem Kopieren wird geprüft, ob genug Platz frei ist. Die benötigte Größe steht im Paket und
ergibt sich aus der tatsächlichen Dateigröße. Reicht der Platz nicht, bricht das Paket ab, bevor
irgendetwas kopiert wird.

---

## 7. Windows-Updates einspielen

<img src="images/msu-update.png" alt="Dialog MSU-Update verwalten" width="700">

Kumulative Updates für Windows 11 gehen einen eigenen Weg: nicht über *Neues Paket anlegen*,
sondern über **MSU-Update verwalten** (in der Knopfleiste und im Menü *Produkt*).

Die ausführliche Begründung steht in [docs/windows-11-updates.md](windows-11-updates.md). Hier nur
das, was du jeden Monat tust.

### 7.1 Die Monatsroutine

**Erstens** lädst du die Updates auf dem Rechner mit Internetzugang herunter:

```bash
.\Get-Win11OfflineUpdates.ps1 -Os 25h2
```

**Zweitens** öffnest du im Panel *MSU-Update verwalten*. Oben wählst du die **Arbeitsweise**:

| | |
|---|---|
| *Bearbeiten* | ein vorhandenes Produkt auf den neuen Stand bringen; der Alltagsfall |
| *Kopieren* | ein vorhandenes Produkt als Vorlage nehmen und unter neuem Namen anlegen |
| *Neu anlegen* | leer anfangen |

Dann:

1. Bei *Bearbeiten* sind Version und Ziel-Buildnummer sofort ausgefüllt; sie kommen aus der
   `product.toml` des Produkts.
2. *Hinzufügen* → die neue `.msu` auswählen. Ein eindeutig höherer Build derselben Buildreihe
   wird automatisch zum **Ziel**; ältere Checkpoints ändern das Ziel nicht. Bei unbekannten,
   gleichrangigen oder unterschiedlichen Buildreihen wählst du die gewünschte Datei ausdrücklich
   mit *Als Ziel markieren* aus. Eine einzelne Datei ohne weitere Kandidaten ist eindeutig und
   wird direkt zum Ziel. Die automatischen Angaben zu Version, Build, KB und Beschreibung des
   Updates stammen alle aus dieser Zieldatei. Eigene Eingaben bleiben erhalten; bekannte
   Widersprüche musst du vor dem Übernehmen korrigieren. Fehlende Angaben werden nicht aus
   Checkpoints oder dem vorherigen Update ergänzt.
3. *Übernehmen*.

Bei 5 GB dauert das einige Minuten: kopieren, SHA256 prüfen, `product.toml` schreiben,
analysieren. Den Fortschritt siehst du im Protokollfenster. Ein veralteter gespeicherter KB-Wert
wird im Fenster mit einer Warnung korrigiert, wenn der Dateiname eindeutig eine KB-Nummer nennt.
Auf der Platte ändert sich erst mit *Übernehmen* etwas. Nach einem Update des Codes das Panel
neu starten, denn bereits geöffnete Fenster arbeiten weiter mit dem vorher geladenen Code.

**Drittens**, wie bei jedem Produkt: den Haken *Paketversion beim Hochladen erhöhen* setzen, dann
*Hochladen* → *Paket bauen*.

### 7.2 Was das Fenster von dir will

Vier Felder zum Ausfüllen und eines, das für dich gelesen wird. Normalerweise füllen sie sich von selbst, und zwar aus einer `version.json` oder
`readme.md` neben der `.msu`, aus der zentralen `manifest.json` des Ladewerkzeugs oder, bei
einem vorhandenen Produkt, aus dem Produkt selbst.

| Feld | Beispiel | Wozu |
|---|---|---|
| Version | `2026.06.09` | das Erscheinungsdatum. Das vergleicht opsi zwischen zwei Ausgaben, denn die Datei selbst hat keine Version |
| Ziel-Buildnummer | `26200.9168` | **nur beim kumulativen Update.** Daran entscheidet der Client, ob das Update nötig ist, und daran erkennt er nach dem Neustart, dass es angekommen ist |
| KB-Nummer | `KB5120708` | bleibt als Metadatum erhalten und ist der Rückfallweg, wenn die MSU keine CBS-Paketidentität enthält |
| CBS-Paketidentität (nur lesbar) | `Package_for_DotNetRollup_481~31bf3856ad364e35~amd64~~10.0.9363.1` | wird aus den XML-Metadaten in der MSU gelesen (CAB und Payload werden nicht entpackt). Bevorzugt für jede `.msu`, die den Windows-Build nicht ändert: .NET-Rollup, Servicing-Stack-Update, Defender-Plattform. Der Client fragt DISM dann nach genau diesem Paketnamen, ein älteres Rollup derselben Familie zählt nicht. Der Paketname eines .NET-Rollups muss die KB-Nummer nicht enthalten |
| Anzeigename | | wie das Produkt in opsi heißen soll |

Die CBS-Paketidentität wird im Hintergrund nur aus der Zieldatei gelesen; neben dem Feld steht
so lange „wird gelesen …“. MSU-Dateien im WIM-Format enthalten keine lesbare und werden
übersprungen. Gibt eine Cabinet-MSU ohne Ziel-Buildnummer nichts her, steht eine Warnung im
Protokoll.

*Übernehmen* bleibt gesperrt, solange etwas fehlt oder die Form nicht stimmt - oder, ohne
Ziel-Buildnummer, die Identität noch gelesen wird; der Grund steht im Klartext darunter. Die Buildnummer findest du im Titel des Updates in Klammern und im
Changelog als „OS Builds 26200.9168 and …“. Die Angabe aus der Registry (`10.0.26200.9168`)
trägst du ohne das führende `10.0.` ein. Die KB-Nummer wird aus dem Dateinamen vorbelegt.

Damit die zentrale `manifest.json` gefunden wird, trägst du sie in `conf/config.toml` ein:

```toml
[updates]
manifest = "X:/.../win11-offline-updater/Downloads/manifest.json"
```

Nötig ist das nicht, die `readme.md` neben der Datei reicht.

Nach dem Übernehmen legt das Werkzeug im Produktverzeichnis eine `version.json` ab. Sie hält
Prüfsumme, Größe, KB-Nummer und CBS-Paketidentität fest und wird mit versioniert. Die `.msu` selbst ist für git zu
groß, und so ist diese Datei das Einzige, was später noch belegt, *welche* Datei damals
eingespielt wurde.

### 7.3 Mehrere Dateien in einem Produkt

Das ist der Normalfall, nicht die Ausnahme. Seit Windows 11 24H2 kann ein kumulatives Update ein
früheres Update voraussetzen („Checkpoint“). DISM löst das selbst auf und sucht sich die nötigen
Vorgänger aus dem Verzeichnis der Zieldatei.

Deshalb gilt: **Die Dateiliste im Fenster ist der Zielzustand** von `products/<id>/files/`, nicht
nur eine Liste von Neuzugängen. Was du dort entfernst, wird auch wirklich entfernt. Das ist
Absicht, denn eine übrig gebliebene `.msu` aus dem Vormonat würde DISM sonst als möglichen
Checkpoint heranziehen.

Genau eine Datei ist das **Ziel** (Spalte *Ziel*, Knopf *Als Ziel markieren*). Die anderen
gelten als Checkpoints.

### 7.4 Was auf dem Client passiert

Anders als bei allen anderen Paketen läuft das Skript **zweimal**:

```
Lauf 1  Buildnummer vergleichen -> DISM /Online /Add-Package -> Neustart
Lauf 2  (nach dem Neustart, von selbst) Buildnummer nachpruefen
```

Der Grund: Ein kumulatives Update wirkt erst nach dem Neustart. Bis dahin meldet Windows weiter
den alten Build. Eine Prüfung im selben Lauf würde also jede erfolgreiche Installation als
Fehlschlag werten.

Zwei Properties, die du kennen solltest:

| Property | Wirkung |
|---|---|
| `reboot_policy` | bei `suppress` unterbleibt der Neustart. Dann ist der Client **nicht** gepatcht, bis ihn jemand neu startet; das Log sagt das deutlich |
| `copy_to_local` | steht bei Update-Produkten auf `true` und sollte dort auch so bleiben (siehe Abschnitt 6) |

Dazu kommt die Liste `install.rebootBlockingProcesses` aus der `product.toml`. Sie ist die
Vorgabe der Property `reboot_blocking_processes` und lässt sich damit je Client ändern. Läuft
einer dieser Prozesse, wird **nie** automatisch neu gestartet, egal was in `reboot_policy`
steht. Nicht verwechseln mit `install.blockingProcesses`: Die verhindert die Installation, diese
Liste hier nur den Neustart danach. Die Namen werden ohne `.exe` und ohne Rücksicht auf Groß-
und Kleinschreibung verglichen; ein eingetipptes `OUTLOOK.EXE` funktioniert also auch.

### 7.5 Deinstallieren geht nicht

*Deinstallieren* schlägt bei einem Update-Produkt mit Begründung fehl. Das ist Absicht: Ein
kumulatives Update lässt sich nur mit `DISM /Online /Remove-Package` und dem Paketnamen aus
`DISM /Online /Get-Packages` zurücknehmen, und der Client ist danach nicht mehr auf dem aktuellen
Patchstand. Diese Entscheidung soll jemand bewusst treffen, statt sie einem Knopf zu überlassen.

---

## 8. Was liegt auf dem Server?

*Serverstand abrufen* fragt über SSH zwei Dinge ab: was per *Hochladen* im Repository auf dem
Server liegt und welche Produkte mit deinem Präfix auf dem Depot eingespielt sind. Das ist
absichtlich ein eigener Knopf, denn die Abfrage braucht eine Verbindung zum Server, und das Panel
soll auch ohne Verbindung benutzbar bleiben. Das Abfrageskript kommt mit dem Werkzeugabgleich beim
ersten Zugriff auf den Server bzw. mit *Hochladen* dorthin.

**Nach *Hochladen*, *Paket bauen*, *Auf Depot einspielen* und *Server-Ordner bereinigen***,
einzeln oder als Teil von *Alles ausführen*, ruft das Panel den Serverstand selbst ab, sobald
einer dieser Schritte den Server verändert haben kann, auch wenn einzelne Produkte gescheitert
sind. Die Liste zeigt danach also schon den neuen Stand. Nach einem Abbruch wird nicht abgerufen;
stattdessen gelten die Serverspalten als unbekannt, und das Protokoll bittet, den Stand erneut
abzurufen. Scheitert nur die Abfrage, steht das im Protokoll, und der Lauf davor gilt trotzdem als
gelungen.

Für das Depot wird `opsi-cli package list` gefragt, also dieselbe Quelle, aus der auch die WebGUI
ihre Liste bezieht. Die Zahlen im Protokoll sagen, wie viele Produkte auf dem Depot und im
Repository auf dem Server gefunden wurden.

Alle Versionen stehen mit Produkt- **und** Paketversion da, so wie opsi sie schreibt: `8.9.8-2`.

Produktliste und Protokoll teilen sich das Fenster; dazwischen liegt direkt über dem *Protokoll*
ein verschiebbarer Balken. Wird das Fenster größer (etwa im Vollbild), wächst die Produktliste,
und das Protokoll behält seine Höhe, bis du den Balken verschiebst.

| Spalte | Stand |
|---|---|
| *URL* | woher *Von URL laden* die Datei holt und ob die Adresse veralten kann: ✓ ↻ ! ‼ ✗ –. Was die Zeichen bedeuten, steht unter *Download-Adressen, die nicht veralten* in Abschnitt 4 und im Mouse-Over von Überschrift und Zelle. Gehört wie der Hersteller nicht zur Kette unten |
| *Version Hersteller* | was beim Hersteller aktuell ist, zuletzt abgefragt mit *Versionen prüfen*. Gehört nicht zur Kette unten, siehe *Veraltete Pakete finden* in Abschnitt 4 |
| ⇔ *(Zeichen)* | Hersteller gegen lokal; verglichen wird nur die Produktversion |
| *Version lokal* | deine `product.toml`; die Paketversion stammt aus `[package] version` |
| ⇔ *(Zeichen)* | lokal gegen Server |
| *Version Server* | was per *Hochladen* im Repository auf dem Server liegt, **nicht** das Depot |
| ⇔ *(Zeichen)* | Server gegen Depot |
| *Version Depot* | was auf dem Depot eingespielt ist, also das, was die Clients bekommen |
| ⇔ *(Zeichen)* | **Server** gegen dist/, nicht Depot gegen dist/, siehe unten |
| *Version dist/* | das **neueste** Paket in `dist/` (bzw. `[local] dist_dir`) |

Eine Version durchläuft die drei Stände von links nach rechts: lokal → *Hochladen* → Server →
*Paket bauen* und *Auf Depot einspielen* → Depot. Links sollte also nie älter sein als rechts.
Die schmale Spalte zwischen zwei Ständen zeigt, wie der linke zum rechten steht:

| Zeichen | Bedeutung | Als Nächstes |
|---|---|---|
| grünes ✓ | gleich | nichts |
| oranges ⯈ | links neuer, rechts steht noch aus | zwischen lokal und Server *Hochladen*, zwischen Server und Depot *Paket bauen* und *Auf Depot einspielen* |
| oranges ⛭ | nur zwischen lokal und Server: gleich hochgeladen, aber auf dem Server **noch nicht gebaut** (kein passendes Paket unter `build/<id>/`) | *Paket bauen* |
| rotes ⯇ | links **älter** als rechts; ungewöhnlich, etwa wenn von einem anderen Rechner hochgeladen wurde | nachsehen |
| rotes ✗ | rechts gar nicht vorhanden (`-`) | wie bei ⯈ |
| `?` | nicht vergleichbar, eine Version lässt sich nicht lesen | Protokoll von *Serverstand abrufen* |

Verglichen werden Produkt- **und** Paketversion. Ein Beispiel: lokal `4.18.26080.3-3`, Server
`4.18.26080.3-3`, Depot `4.18.26080.3-1` ergibt ✓ zwischen lokal und Server und ⯈ zwischen
Server und Depot, also hochgeladen, aber noch nicht eingespielt. Ein Klick auf die schmale
Überschrift sortiert nach Zustand, das Fehlende zuerst.

*Version dist/* hängt nicht in dieser Kette, sondern steht neben dem Depot, denn beide entstehen
aus dem Stand auf dem Server. Die schmale Spalte davor vergleicht deshalb **Server gegen dist/**,
obwohl sie neben dem Depot steht. Gelesen wird sie wie oben, mit dem Server als linkem Stand. ✓
heißt: Das abgeholte Paket entspricht dem Server. ⯈ heißt: Auf dem Server liegt etwas Neueres,
*Paket bauen* und *Paket abholen* stehen noch aus. *Paket bauen* allein holt nichts nach `dist/`.
Ohne *Serverstand abrufen* bleibt die schmale Spalte leer.

Hältst du die Maus über ein Zeichen, erklärt ein Hinweis, was es an dieser Stelle bedeutet.
Farbig ist nur das Zeichen, nicht die Zeile. Die Zeile färbt sich nur bei Problemen mit den
lokalen Quellen: dunkelrot, wenn die Installerdatei fehlt, braun bei veralteter `probe.json`.

Außerdem:

| Anzeige | Bedeutung |
|---|---|
| Version Server = `-` | lokal vorhanden, aber noch nie hochgeladen |
| Version Depot = `-` | noch nie eingespielt; davor steht das rote ✗ |
| *Installer* bei einem Treiberpaket | die Größe des ganzen Ordners `files/`, nicht die der `.inf` |
| *Von URL laden* ausgegraut | keines der ausgewählten Produkte hat eine Download-Adresse (Spalte *URL*: –). Bei gemischter Auswahl bleibt der Knopf bedienbar, und Produkte ohne Adresse werden übersprungen |
| Zeile mit Typ *nur Server*, grau | auf dem Server vorhanden, in diesem Repository nicht; meist von einem anderen Rechner veröffentlicht oder ein Überbleibsel |

> **Nicht wundern:** Produkte, die es lokal *und* auf dem Server gibt, bekommen **keine**
> zusätzliche Zeile. Ihr Serverstand erscheint in den Spalten *Version Server* und *Version
> Depot* der vorhandenen Zeile. Eigene Zeilen bekommen nur Produkte, die es ausschließlich auf
> dem Server gibt. Tauchen nach der Abfrage nur zwei neue Zeilen auf, heißt das also nicht, dass
> nur zwei Produkte gefunden wurden.

Bei einer Zeile *nur Server* fehlen die Quellen, also `product.toml`, Installerdatei und
`probe.json`. *Von URL laden*, *Analysieren*, *Hochladen* und *Paket bauen* sind deshalb
ausgegraut, sobald nur solche Zeilen ausgewählt sind. Bei gemischter Auswahl bleiben sie
bedienbar; die Server-Zeilen werden dann übersprungen, statt die anderen Produkte zu blockieren.

**Zum Datum:** Wann ein Produkt zuletzt eingespielt wurde, steht im Protokoll von *Serverstand
abrufen*, nicht in der Liste. Das Datenmodell von opsi kennt für ein Produkt auf einem Depot
keinen Zeitstempel (nur `productId`, `productType`, `productVersion`, `packageVersion`,
`depotId` und `locked`). Angegeben ist deshalb das Änderungsdatum des Produktverzeichnisses auf
dem Depot. Es ändert sich auch, wenn dort jemand von Hand etwas anfasst.

**Fremde Produkte fehlen in der Liste.** Gefiltert wird nach dem Präfix aus `conf/framework.toml`, die
Liste zeigt also nur, was aus diesem Framework stammt. Pakete von uib, etwa
`opsi-win-driver-update` für Treiber (siehe [docs/treiber-aktualisieren.md](treiber-aktualisieren.md)),
liegen auf demselben Depot, tauchen hier aber nicht auf. Für sie ist configed zuständig.

---

## 9. Ein Produkt vom Server entfernen

*Server → Produkt auf dem Server löschen …* steht absichtlich im Menü und nicht in der
Knopfleiste. Es ist das Einzige im Panel, das etwas unwiederbringlich entfernt.

Betroffen ist **nur der Server**. Auf deinem Rechner bleibt alles, wie es ist; das Verzeichnis
unter `products/` löschst du dort selbst, wenn du es nicht mehr brauchst.

Das Ganze läuft in zwei Schritten. Zuerst sieht das Panel nach, was auf dem Server liegt, und
zeigt es dir mit Pfaden und Größen an:

| | |
|---|---|
| Quelle auf dem Server | `<remote>/products/<id>/` |
| Bauverzeichnis | `<remote>/build/<id>/` |
| Paketdateien | `<remote>/dist/<präfix><id>_*` |
| auf dem Depot | `/var/lib/opsi/depot/<präfix><id>/` |

Depot und Serverdateien lassen sich einzeln abwählen. Der Unterschied ist wichtiger, als er
aussieht: Die Serverdateien bekommst du mit *Hochladen* und *Paket bauen* jederzeit zurück, **den
Eintrag auf dem Depot nicht.**

### Warum das Panel sich manchmal weigert

Vor dem Löschen wird gezählt, wie viele Clients das Produkt installiert haben. Hat es auch nur
einer, bleibt *Löschen* gesperrt.

Das ist keine Formsache. `opsi-package-manager -r` nimmt das Produkt vom Depot, lässt aber die
Datensätze der Clients stehen. Danach melden diese Rechner das Produkt weiterhin als installiert,
aber du kannst es nicht mehr auf `uninstall` setzen, weil es das Produkt nicht mehr gibt. Die
Software bleibt liegen, und opsi hat keine Möglichkeit mehr, sie zu entfernen.

Der saubere Weg ist deshalb: erst auf allen Clients `uninstall` setzen, durchlaufen lassen und
dann löschen. Willst du trotzdem löschen, gibt es dafür ein Häkchen mit der Aufschrift „Das ist
mir bewusst“.

Dieselbe Sperre greift, wenn sich die Zahl **nicht ermitteln** ließ, etwa weil der opsi-Dienst
nicht erreichbar ist. „Konnte nicht nachsehen“ ist nicht dasselbe wie „niemand hat es“, und nur
das Zweite erlaubt bedenkenloses Löschen.

Nur die Serverdateien zu entfernen, ist von dieser Sperre nicht betroffen. Dort steht nichts auf
dem Spiel, was sich nicht wiederherstellen ließe.

### Was mit den Datensätzen geschieht

Sie bleiben. Benutzt wird `opsi-package-manager -v -r`, **nicht** `--purge`. (`-v` schreibt die
Meldungen als Log; ohne `-v` oder `-q` bräuchte `opsi-package-manager` ein Terminal.) So weiß
opsi weiterhin, welcher Rechner das Produkt einmal bekommen hat. Das bleibt nachvollziehbar und
kann später noch nützlich sein. Wer die Datenbank wirklich leer räumen will, macht das von Hand
auf dem Server.

### Abgrenzung zu *Server-Ordner bereinigen*

*Bereinigen* entfernt nur `build/` und `dist/` und lässt `products/` und das Depot in Ruhe. Es
ist dazu da, Platz zu schaffen, nicht zum Aufräumen, und braucht deshalb keine Rückfrage.

---

## 10. Wenn etwas schiefgeht

| Symptom | Ursache | Wo nachsehen |
|---|---|---|
| `probe.json passt nicht zur vorliegenden Installerdatei` | neue Datei abgelegt, `probe.py` vergessen | *Analysieren* drücken |
| `Es fehlt .../probe.json` | das Produkt wurde noch nie analysiert | *Analysieren* drücken |
| `WARNUNG: source.type ist 'x', erkannt wurde 'y'` | der Hersteller hat den Installertyp gewechselt | `source.type` in der `product.toml` |
| Installertyp wird gar nicht erkannt | manche Installer haben keine bekannte Signatur | mit 7-Zip hineinschauen, siehe 3.4 |
| `Die Datei ist kein Installer, sondern ein ZIP-Archiv mit Entpacker` | der Hersteller liefert ein Archiv, das sich nur auspackt | auspacken; der Befund nennt, was darin steckt. Bei einer `.inf`: Typ `treiberpaket`, siehe [docs/inf-treiberpakete.md](inf-treiberpakete.md) |
| `Die Katalogdatei des Treiberpakets fehlt` | in `files/` liegt nur die `.inf` | den ganzen Ordner der `.inf` nach `files/` legen |
| *Von URL laden* ist ausgegraut | keines der ausgewählten Produkte hat eine Download-Adresse | Spalte *URL*; `[source] url` oder *Produkt → Download-Adresse einrichten …* |
| `WARNUNG: Beim Hersteller gibt es …, lokal liegt …` vor dem Laden | feste Adresse mit Versionsnummer, der Hersteller ist weiter; es wird wieder die alte Datei geladen | *Produkt → Download-Adresse einrichten …* oder `[source] url` anpassen |
| `Im Archiv passen … Dateien auf …` oder `Im Archiv passt keine Datei auf …` | die Adresse liefert ein ZIP-Archiv, und darin liegt nicht genau eine Datei mit der Endung von `source.installer`. Die bisherige Installerdatei bleibt unverändert | die Meldung nennt die Dateien im Archiv; `[source] urlUnpack` auf einen Ausdruck setzen, der nur auf die gewünschte Datei passt |
| `Die Download-Adresse liess sich nicht ermitteln` | `urlRegex` passt nicht mehr, weil der Hersteller die Seite oder den Dateinamen geändert hat | *Produkt → Download-Adresse einrichten …* → *Seite holen*; oder `python bin\win\versioncheck.py --download <id>` |
| Spalte ⇔ zeigt ⯈, obwohl gerade geladen wurde | `[source] version` ist von Hand eingetragen und zieht nicht mit | *Analysieren*: Das Feld *Version* ist mit der Herstellerversion vorbelegt, siehe 3.4 |
| `Unbekannter source.type` | Tippfehler | die erlaubten Werte stehen in der Meldung |
| `Bei source.type = "generic" muss [install] command gesetzt sein` | der Typ wurde nachträglich auf `generic` gestellt, der Aufruf fehlt | *Analysieren*: Das Feld *Installationsbefehl* erscheint, sobald der Typ `generic` ist |
| `install.addLocal nennt Features, die es in dieser Datei nicht gibt` | der Hersteller hat Features umbenannt oder entfernt | die vorhandenen Namen stehen in der Meldung; `install.addLocal` in der `product.toml` anpassen |
| `[install] tasks nennt Aufgaben, die es in dieser Datei nicht gibt` | dasselbe für die Aufgaben eines Inno-Setups | die vorhandenen Namen stehen in der Meldung |
| Inno-Setup bleibt am Client hängen oder fragt nach | eine Meldung aus dem `[Code]`-Teil des Setups, oder das Update ist in einen noch laufenden Deinstaller geraten | `<produkt>.installer.log`; beim Update `install.overinstall = true` |
| `Die aus der Datei gelesene Version ist nicht verwendbar` | selbstentpackender Installer, der die Version der Hülle meldet | `source.version` setzen, siehe 3.4 |
| `Es ist kein Weg angegeben, die Installation zu erkennen` | weder `displayName` noch `versionCommand` noch `exePath` | eins davon setzen, siehe 3.3 |
| Produkt wird nach dem ersten Mal immer übersprungen | die Paketversion passt nicht zur `DisplayVersion` auf dem Client | das Log nennt den richtigen Wert für `source.version` |
| SSH-Fehler sofort, ohne Passwortabfrage | der Public Key ist nicht auf dem Server | Menü *Server* → *Public Key anzeigen* |
| `Die Schluesseldatei gibt es nicht`, `Der private Schluessel hat zu offene Rechte` oder `… mit einer Passphrase geschuetzt` | der Schlüssel unter `[server] identity_file` fehlt oder ist ohne Eingabe nicht benutzbar; geprüft vor jeder SSH-Verbindung | die Meldung nennt den Pfad bzw. die `icacls`-Befehle; siehe 2.1 |
| `REMOTE HOST IDENTIFICATION HAS CHANGED` beim Hochladen über rsync, danach Code 255 | der Host-Schlüssel des Servers hat sich geändert (etwa nach dem Einschränken der Algorithmen des SSH-Servers); WSL führt eine eigene `known_hosts` | den Fingerabdruck am Server selbst prüfen (`ssh-keygen -lf /etc/ssh/ssh_host_ecdsa_key.pub`), dann den alten Eintrag mit `wsl -e ssh-keygen -R <host>` entfernen |
| Jeder Schritt dauert etwa 15 s, funktioniert aber | der Servername löst auf eine nicht erreichbare IPv6-Adresse auf | `address_family = "ipv4"` in der `config.toml`; der Verbindungstest weist darauf hin |
| `rsync: connection unexpectedly closed`, Code 255 | Rechte des Schlüssels: WSL sieht Windows-Dateien als 0777 | wird automatisch behoben (`wsl_key_copy`); sonst `transport = "scp"` |
| Windows-SSH funktioniert, WSL meldet Timeout oder `Destination Host Unreachable` | WSL wählt bei mehreren lokalen IP-Adressen die falsche Quelladresse | Adressen mit `wsl -e ip -j address show` prüfen, die passende lokale IP unter `[server] wsl_source_ip` eintragen und den Verbindungstest wiederholen |
| `wsl_source_ip ist in WSL nicht vorhanden` | die Adresse ist nicht mehr zugewiesen oder gibt es nur unter Windows | die aktuelle WSL-Adresse eintragen oder die Option leeren; eine Ersatzadresse wird nicht automatisch gewählt |
| `Der vorbereitete WSL-Schluessel fehlt` beim Verbindungstest | bei `wsl_key_copy = true` gibt es noch keine lesbare Kopie in WSL | einen vorhandenen WSL-Schlüssel bereitstellen oder den Archivweg wählen; der Test selbst kopiert keine Schlüssel |
| Der Archiv-Abgleich meldet eine bestehende `.ofw-sync-lock` | ein Archivempfänger läuft noch oder wurde hart abgebrochen | erst prüfen, ob noch ein Abgleich läuft, und die `.ofw-sync-*`-Sicherungen ansehen; nur eine nachweislich verwaiste Sperre entfernen |
| Der Archiv-Abgleich meldet `Sicherung behalten:` | die Übernahme und das anschließende Zurückspielen sind fehlgeschlagen | das genannte Verzeichnis aufheben, die Ursache beheben und den alten Stand aus `previous` wiederherstellen; vorher keinen neuen Abgleich starten |
| Der Archiv-Abgleich lehnt Merkzettel, Symlink oder einen Konflikt zwischen Datei und Verzeichnis ab | es fehlt der Nachweis, wem die Datei gehört, oder ein sicherer Zielpfad | den alten Stand prüfen und den Konflikt gezielt klären; nicht blind den Merkzettel oder unbekannte Dateien löschen |
| `Service address undefined` beim Einspielen | der opsi-Dienst ist nicht erreichbar oder der Benutzer nicht angemeldet | auf dem Server `opsi-package-manager` einmal von Hand prüfen |
| `Auf dem Server gibt es bin/build/... noch nicht` | die Werkzeuge sind noch nicht auf dem Server; der Abgleich vor dem ersten Auftrag am Server ist gescheitert oder hat nicht stattgefunden | den Auftrag wiederholen (er versucht den Abgleich erneut) oder einmal *Hochladen* |
| `Die Werkzeuge auf dem Server liessen sich nicht abgleichen` | der Server war beim ersten Zugriff nicht erreichbar oder die Übertragung brach ab; der Grund steht dahinter | Verbindung klären (*Verbindung testen*), dann den Auftrag wiederholen |
| `opsi-build.sh hat keine Ergebniszeile geliefert` | auf dem Server liegt eine andere Fassung des Skripts, oder es ist vorher abgebrochen | einmal *Hochladen*; sonst die Zeilen darüber im Protokoll ansehen |
| Client meldet `failed`, das Log zeigt „Produkt ist danach nicht auffindbar“ | `detect.displayName` passt nicht | Uninstall-Registry auf dem Client |
| Client meldet `failed` mit Exitcode 1603 | die Vorversion wurde nicht sauber entfernt, oder das Programm lief noch | MSI-Log, siehe unten |
| Treiberpaket: Log zeigt Exitcode 259 und „erfolgreich“ | kein Fehler: Es ist kein passendes Gerät angeschlossen, der Treiber liegt im Treiberspeicher bereit | die Zeile „Bedeutung des Exitcodes [259] …“ darunter |
| Treiberpaket: Client meldet `failed` | der Katalog fehlt oder ist nicht gültig signiert, oder `pnputil.exe` war nicht erreichbar | `C:\Windows\INF\setupapi.dev.log` am Client; [docs/inf-treiberpakete.md](inf-treiberpakete.md), Abschnitt 6 |
| Client bleibt auf `installed`, obwohl nichts passiert ist | kann nicht vorkommen, denn das Paket prüft nach der Installation nach | – |

**Welches Log wo liegt:**

| Log | Ort | Inhalt |
|---|---|---|
| opsi-Skript | `c:\opsi.org\log\instlog.txt` (Client) | der komplette Ablauf, Entscheidungen, Grund für einen Fehler |
| Installer | `c:\opsi.org\log\<produkt>.installer.log` (Client) | Rohausgabe von msiexec bzw. dem Setup |
| Windows-Servicing | `c:\windows\logs\cbs\cbs.log` (Client) | nur bei `msu`: warum ein Update nicht angewendet wurde |
| Serverausgabe | Protokoll im Panel, Menü *Datei* → *Protokoll speichern* | Bauen und Einspielen |
| Panel selbst | `logs/panel-<zeitpunkt>-<pid>-<kennung>.log`, eine Datei je Sitzung | Ablaufmeldungen im Format nach RFC 5424, unabhängig davon, ob die Anzeige geleert wurde |
| Geplante Aufgabe | `logs/cli-<zeitpunkt>-<pid>-<kennung>.log` | was ein `--cli`-Lauf getan hat |

Bei einem Fehlschlag hängt das Paket die letzten 60 Zeilen des Installer-Logs von selbst ans
opsi-Log an. In aller Regel musst du dich also **nicht** auf den Client verbinden.

Für mehr Details die Property `debug_logging` auf `true` setzen und das Paket noch einmal laufen
lassen.

Die Dateien unter `logs/` entstehen von selbst, eine je Sitzung, auch dann, wenn das Panel ohne
Konsolenfenster oder als geplante Aufgabe läuft. Das Format ist Syslog nach RFC 5424:

```
<133>1 2026-09-19T21:47:00.123+02:00 WS-SHINJI opsi-panel 4712 serverstatus - --- Serverstand abrufen
```

Vorn steht die Priorität (`<131>` Fehler, `<132>` Warnung, `<133>` Abschnitt, `<134>` normal),
dann Zeitpunkt, Rechner, Anwendung und Prozess-ID, danach die **Aktion**, mit denselben Namen
wie bei `--steps`. Den Ordner öffnest du über das Menü *Datei* → *Protokollordner öffnen*.

**Sitzungen und Aufbewahrung.** Die Dateinamen enthalten Mikrosekunden, Prozess-ID und eine
zufällige Kennung. Jede Datei wird exklusiv neu angelegt und nie an ein vorhandenes Log
angehängt. Für jedes der Präfixe `panel` und `cli` bleiben die jüngsten **30 abgeschlossenen
Sitzungen und alle laufenden Sitzungen** liegen. Aufgeräumt wird beim Öffnen und Schließen;
unbekannte Dateien werden dabei nicht entfernt. Fehler beim Aufräumen werden gemeldet. Die kleine
Datei `.ofw-log.lock` stimmt das Anlegen und Rotieren zwischen mehreren Prozessen ab. **Lösch sie
nicht von Hand.** Das Betriebssystem gibt die Sperre auch frei, wenn ein Prozess abbricht; die
Datei selbst darf liegen bleiben.

**Lesbare Anzeige und Export.** Das Panel zeigt Uhrzeit, Stufe und, soweit bekannt, Produkt und
Aktion. Mehrzeilige Meldungen bleiben eingerückt; Erfolg, Warnung und Fehler sind farblich
unterschieden. Scrollst du nach oben, hält das automatische Mitlaufen an, auch wenn du nur eine
Zeile über dem Ende stehst. Erst wenn du wieder ganz unten bist, folgt die Anzeige neuen
Meldungen. *Anzeige leeren* entfernt nur den sichtbaren Text, nicht die Sitzungsdatei und auch
keinen bestehenden Hinweis auf einen Logfehler.

*Datei* → *Protokoll speichern* öffnet eine Dateiauswahl mit einem eindeutigen Vorschlag
`panel-export-<zeitpunkt>-<pid>-<kennung>.txt`. Exportiert wird der lesbare Text, der gerade in
der Anzeige steht, nicht das Sitzungslog nach RFC 5424. Schon geleerter Text steht nur noch in
der Sitzungsdatei. Vorhandene Exportdateien werden nicht überschrieben. Schlägt der Export fehl,
erscheint keine Erfolgsmeldung; unter Umständen bleibt eine unvollständige Datei zurück.

**Wenn das Dateilog ausfällt.** Eine Sitzung hat einen festen Zustand: aktiv, fehlgeschlagen oder
geschlossen. Fehler beim Anlegen, beim ersten oder einem späteren Schreiben bzw. Flushen und beim
Schließen werden mit Ziel und Ursache gemeldet, einmal pro betroffenem Log. Im Panel steht der
Hinweis dauerhaft außerhalb des einklappbaren Protokollbereichs. Fehler, die erst beim Schließen
entstehen, werden noch angezeigt, bevor das Fenster verschwindet. CLI-Läufe melden sie auf
stderr. Ein Logfehler allein bricht den Auftrag nicht ab und ändert auch nicht dessen
Ergebniscode. Die Anzeige läuft weiter, aber auf das Dateilog ist ab diesem Fehler kein Verlass
mehr. Es gibt weder einen stillen zweiten Versuch noch eine automatisch angelegte Ersatzdatei,
und Hinweise laufen nicht noch einmal über den defekten Dateischreiber. Sichere bei Bedarf die
Anzeige mit *Protokoll speichern* an einem anderen beschreibbaren Ort, und behebe Probleme mit
Rechten oder Speicherplatz, bevor du eine neue Sitzung startest.

Die Sperren zwischen Prozessen sind unter Windows und unter Linux/WSL jeweils für sich getestet.
Für gleichzeitigen Zugriff von Windows und WSL auf dasselbe Verzeichnis und für beliebige
Netzwerkdateisysteme gibt es damit keine Garantie. `flush()` ist kein Schutz gegen Stromausfall
wie `fsync`, und eine Größengrenze pro Log gibt es nicht.

**Mehrzeilige Meldungen.** Was zusammengehört, steht als ein Eintrag mit Folgezeilen da. Eine
Produktliste wiederholt also nicht 26-mal denselben Kopf:

```
<134>1 2026-09-19T21:47:00.124+02:00 WS-SHINJI opsi-panel 4712 serverstatus - 26 Produkt(e) auf dem Depot gefunden, 32 im Repository auf dem Server.
  intern_7zip                        26.03.00.0-4     17.09.2026 16:46
  intern_adoptium-jre21              21.0.12.101-4    17.09.2026 16:46
```

RFC 5424 lässt das zu (`MSG-ANY = *OCTET`), regelt aber nicht, wo eine Nachricht aufhört und die
nächste anfängt. Für Dateien gibt es dafür ohnehin keine Norm. Hier gilt: **Ein neuer Eintrag
beginnt mit `<Zahl>1 `, alles andere ist Fortsetzung.** Eine Folgezeile, die mit `<` anfangen
würde, bekommt deshalb ein Leerzeichen davor. Für einen Log-Sammler ist das eine einzige Zeile
Konfiguration, etwa für `imfile` in rsyslog:

```
startmsg.regex="^<[0-9]{1,3}>1 "
```

Ohne diese Regel liest ein Sammler die Folgezeilen als einzelne, einfache Meldungen. Das ist
unschön, aber es geht nichts verloren. Wer die Einträge lieber vollständig am Stück hätte, muss
beim Weiterleiten über TCP eines beachten: Beim älteren *non-transparent framing* (RFC 6587,
Abschnitt 3.4.2) beendet ein Zeilenumbruch die Nachricht. Über TLS (RFC 5425) oder TCP mit
*octet counting* spielt das keine Rolle.

---

## 11. Referenz

### 11.1 product.toml

Die für opsi erzeugte Produktversion darf höchstens 32 Zeichen lang sein, die Paketversion
höchstens 16. Erlaubt sind jeweils Buchstaben, Ziffern und Punkte; Bindestriche und Unterstriche
sind in diesen Versionsangaben nicht erlaubt. Build-Metadaten hinter einem `+` in der
Produktversion werden beim Bereinigen weiterhin entfernt. Ist das Endergebnis ungültig, bricht
der Bau ab, ohne den letzten brauchbaren Build zu ersetzen.

`product.licenseRequired`, `install.overinstall` und `uninstall.possible` erwarten echte
TOML-Wahrheitswerte, also `true` oder `false`, keine Zeichenketten wie `"false"`. Leerzeichen am
Anfang oder Ende von `source.installer` lehnen Review, Download, Analyse und Bau gleichermaßen
ab; Leerzeichen innerhalb eines Dateinamens sind erlaubt. Das Review geht bei der Erkennung vom
selben wirksamen `detect.mode` aus wie der Generator, einschließlich KB-Erkennung und eigenem
Versionsbefehl.

| Feld | Bedeutung |
|---|---|
| `product.id` | opsi-Produkt-ID, muss dem Verzeichnisnamen entsprechen |
| `product.min_os_build` | kleinste Windows-Buildnummer, z. B. `19045`. Leer = keine Prüfung |
| `product.icon` | Bild, das **während der Installation** im opsi-Fenster erscheint. PNG, BMP oder JPG in **160 × 160** (das verlangt opsi), relativ zum Produktverzeichnis. Leer = kein Bild. Im Fenster auswählbar; größere PNG-Dateien werden beim Übernehmen verkleinert. Nicht verwechseln mit `post.icon_name`, das ist die Desktop-Verknüpfung |
| `package.version` | Paketversion. **Ändert sich die Produktversion** (neue Datei beim *Analysieren* oder geändertes `source.version` im Fenster), fängt sie wieder bei **1** an; im selben Lauf erhöht der Haken sie dann nicht noch zusätzlich. Eine im Fenster ausdrücklich eingetragene Paketversion bleibt stehen. Der Haken *Paketversion beim Hochladen erhöhen* im Panel erhöht sie **lokal**, unmittelbar vor dem Hochladen. `opsi-build.sh --bump` direkt auf dem Server ändert dagegen nur die Kopie auf dem Server, und das nächste Hochladen aus dem Panel überschreibt sie wieder |
| `source.installer` | Pfad zur Datei, relativ zum Produktverzeichnis. Bei `treiberpaket` die `.inf` direkt unter `files/`; der ganze Ordner kommt ins Paket |
| `source.type` | siehe Tabelle in 11.2 |
| `source.version` | übersteuert die erkannte Version. Leer = aus `probe.json`. Ein eingetragener Wert zieht bei einer neuen Datei nicht mit; *Analysieren* schlägt dann die Herstellerversion vor, siehe 3.4 |
| `source.transform` | optionale `.mst`, wird als `TRANSFORMS=` übergeben |
| `source.url` | feste Download-Adresse für *Von URL laden*. Wurde eine Datei geladen, läuft *Analysieren* danach automatisch. Leer = die Datei wird von Hand abgelegt. Wird nicht benutzt, sobald `source.urlRegex` gesetzt ist. Mit `{version}` darin ist es eine Adressvorlage: die Herstellerversion aus der Prüfung wird eingesetzt |
| `source.urlPage` | Seite, auf der die aktuelle Download-Adresse steht. Leer = dieselbe Antwort wie bei `checkUrl` (keine zusätzliche Anfrage). `{version}` = Herstellerversion aus der Prüfung. Siehe *Download-Adressen, die nicht veralten* in Abschnitt 4 |
| `source.urlRegex` | Ausdruck, dessen Gruppe 1 die Download-Adresse ist. Ist er gesetzt, wird die Adresse bei jedem *Von URL laden* neu abgelesen. Scheitert das, bricht der Schritt ab, statt auf `url` auszuweichen |
| `source.urlPick` | `first` (Vorgabe) oder `highest`: bei mehreren Treffern der mit der höchsten Versionsnummer |
| `source.urlUnpack` | nur wenn die Adresse ein ZIP-Archiv liefert: Ausdruck, der auf den Pfad des Installers im Archiv passt. Leer (Vorgabe) = die einzige Datei mit der Endung von `source.installer`. Siehe *Der Installer steckt in einem ZIP-Archiv* |
| `source.checkUrl` | Adresse, die die aktuelle Version des Herstellers als maschinenlesbare Auskunft liefert, **nicht** die Download-Adresse. Füllt die Spalte *Version Hersteller*. Leer = keine Prüfung. Siehe *Veraltete Pakete finden* in Abschnitt 4 |
| `source.checkJson` | Feld in der JSON-Antwort, in Punktschreibweise: `LATEST_FIREFOX_VERSION`, `tag_name`, `assets.0.name`. Eine eckige Klammer wählt aus einer Liste nach Inhalt statt nach Position aus: `[Product=Stable].Releases[Platform=Windows,Architecture=x64].ProductVersion`. Leer = die ganze Antwort gilt als Text |
| `source.checkXml` | dasselbe für XML, mit Schrägstrichen und **ohne Namensräume**: `entry/properties/Version`. Ein `@name` am Ende liest ein Attribut, eine eckige Klammer wählt nach Attribut aus: `bundle[id=Editor.x64]/update@version`. Schließt `checkJson` aus. Für YAML gibt es keinen eigenen Schlüssel, dort hilft `checkRegex` auf dem reinen Text |
| `source.checkRegex` | holt Gruppe 1 aus dem Ergebnis, z. B. `v?([0-9.]+)` für GitHub-Tags mit führendem `v` oder `([0-9.]+)` für `140.16.0esr`. Leer = Wert unverändert |
| `source.checkReplace` | baut den Treffer um, in der Schreibweise von `re.sub`: `\1` und `\2` stehen für die Klammergruppen aus `checkRegex`. Für Fälle, in denen das Störende **mitten** in der Nummer steht. Leer = Gruppe 1 gilt unverändert |
| `source.checkPick` | `first` (Vorgabe) oder `highest`: bei mehreren Treffern von `checkRegex` der mit der höchsten Versionsnummer. Für Verzeichnislisten des Herstellers, die nach Zeichen sortiert sind (`7.4.1, 7.4.10, 7.4.16, 7.4.2`) - die neueste Fassung steht dort weder vorn noch hinten |
| `detect.displayName` | Suchmuster für die Uninstall-Registry, `*` am Anfang oder Ende erlaubt |
| `detect.msiProductCode` | übersteuert den Code aus `probe.json` |
| `detect.exePath` | Rückfallebene, wenn es keinen Registry-Eintrag gibt |
| `detect.versionCommand` | PowerShell-Zeile, die die installierte Version ausgibt. Für Programme **ohne** Uninstall-Eintrag, etwa Defender-Updates. Wird vor den Registry-Abfragen ausgewertet. Darf nichts der Form `$Name$` enthalten, das würde opsi-script als eigene Variable lesen. Bei `treiberpaket` bringt der Typ den Befehl mit (Nachsehen im Treiberspeicher); ein eigener hat Vorrang |
| `detect.targetBuild` | nur beim kumulativen Update: Windows-Buildnummer, die das Update hinterlässt, z. B. `26200.9168`. Hat Vorrang vor den beiden folgenden |
| `detect.packageName` | bevorzugt für jede andere `.msu`: die vollständige CBS-Paketidentität `Name~PublicKeyToken~Architektur~Sprache~Version` aus den Metadaten der MSU. Installiert heißt: genau dieses Paket ist im Zustand `Installed` oder `Superseded`. Der Build prüft die Form |
| `detect.kb` | der Rückfallweg für eine `.msu` ohne Paketidentität: `KB5120708`. Der Client fragt mit `Get-WindowsPackage -Online`, ob dieses Paket im Zustand `Installed` oder `Superseded` (durch ein neueres Update ersetzt) ist. Scheitert die Abfrage, wird eingespielt |
| `detect.mode` | legt den Erkennungsweg von Hand fest: `osbuild`, `kb`, `package`, `bios` oder leer. Normalerweise unnötig, denn er ergibt sich aus `targetBuild`, dann `packageName`, dann `kb`; bei `delldup` ist es `bios` (Win32_BIOS gegen `source.version`) |
| `install.msiProperties` | MSI-Eigenschaften, z. B. `ALLUSERS=1`. Nur bei `msi` und `advancedmsi`; werden beim Bauen fest in den Aufruf geschrieben. Namen in Großbuchstaben, sonst verwirft msiexec sie |
| `install.addLocal` | Vorgabe der Property `features`; am Client `ADDLOCAL=…` (MSI) bzw. `/COMPONENTS="…"` (Inno). Leer = Standardumfang des Installers |
| `install.setupType` | nur Inno: Vorgabe der Property `setup_type`, z. B. `"client"`. Fehlt der Eintrag, nimmt das Setup seinen Standardtyp. Features aus `install.addLocal` haben Vorrang. Unbekannte Namen lassen den Bau abbrechen |
| `install.tasks` | nur Inno: Vorgabe der Property `tasks`. **Fehlt** der Eintrag, entscheidet das Setup. `["desktopicon"]` → `/TASKS="desktopicon"`. `[]` → ausdrücklich keine Aufgabe (`/MERGETASKS="!…"` mit allen Aufgaben). Unbekannte Namen lassen den Bau abbrechen |
| `install.args` | wird am Client unverändert ans Ende des Aufrufs gehängt. Bei jedem Typ mit Installeraufruf außer `generic`, denn dort ist `command` schon die ganze Zeile. Gilt nur für die Installation; für die Deinstallation gibt es `uninstall.command` |
| `install.environment` | Umgebungsvariablen nur für den Installer, z. B. `environment = { FOO = "bar" }`. Der Installer läuft dann über `cmd.exe`. Nicht bei `msi`, `advancedmsi` und `msu`; mehr dazu bei der Karte *Installeraufruf* |
| `install.command` | vollständige Kommandozeile bei `type = "generic"` |
| `install.exitCodesOk` | Exitcodes, die als Erfolg gelten. Was der Installertyp selbst als Erfolg kennt, gilt zusätzlich, bei `treiberpaket` zum Beispiel die 259 |
| `install.blockingProcesses` | Programme, die vorher nicht laufen dürfen (`.exe` optional); sie verhindern die **Installation**. Was daraus am Client wird, steht unter *Blockierende Programme* in 11.3 |
| `install.rebootBlockingProcesses` | **Vorgabe** der Property `reboot_blocking_processes`: Programme, bei denen **nie** automatisch neu gestartet wird. Hat Vorrang vor jeder `reboot_policy`. In configed je Client änderbar, ohne neu zu bauen. Nicht verwechseln mit der Zeile darüber: Diese Liste verhindert nur den **Neustart**, nicht die Installation |
| `install.minSpaceMB` | benötigter freier Speicherplatz |
| `uninstall.command` | eigene Deinstallation statt der automatisch ermittelten. Bei `treiberpaket` bringt der Typ sie mit (`pnputil /delete-driver`) |
| `uninstall.possible` | `false` für Produkte, bei denen die Aktion *Deinstallieren* nichts ausrichten kann: Windows-Updates, geflashte Firmware, die Defender-Plattform. Sie meldet dann einen Fehlschlag statt eines stillen Erfolgs. Vorbelegt aus dem Installertyp (`msu` und `delldup` sind `false`) |
| `install.overinstall` | `true`, wenn beim Aktualisieren **nicht** erst die Vorversion entfernt werden soll. Vorbelegt aus `uninstall.possible`: Was sich nicht entfernen lässt, wird überinstalliert; bei `treiberpaket` ist `true` die Vorgabe. Einzeln setzbar für Produkte wie Edge, die sich zwar entfernen lassen, deren Installer ein Update aber selbst beherrscht |
| `uninstall.note` | die Begründung, die dann im Log steht. Ohne sie liest man nur, *dass* es nicht geht |
| `[[dependency]]` | Abhängigkeit von einem anderen Produkt, Felder siehe Abschnitt 5. Beliebig oft |
| `[[payload]]` `from` / `to` | Quell-Unterverzeichnis unter `payload/` und Zielpfad auf dem Client; beliebig oft |
| `post.services` / `post.tasks` | Dienste und geplante Aufgaben, die abgeschaltet werden |
| `post.payload_target` | wohin der Inhalt von `payload/` kopiert wird (ältere Schreibweise, schließt `[[payload]]` aus) |
| `post.icon_name` / `icon_target` / `icon_working_dir` | Desktop-Verknüpfung (nicht das Bild im Installationsfenster, das ist `product.icon`) |
| `[[pre.registry]]` | Registry-Einträge **vor** der Installation, gesetzt unmittelbar bevor der Installer läuft (und bevor eine Vorversion entfernt wird). Nur, wenn wirklich installiert wird. Felder wie bei `[[post.registry]]` |
| `[[post.registry]]` | Registry-Einträge **nach** der Installation, Felder siehe unten |
| `[[pre.command]]` | PowerShell **vor** der Installation, etwa um etwas aus dem Weg zu räumen. Felder siehe unten |
| `[[post.command]]` | PowerShell **nach** der Installation, etwa um das Weggeräumte zurückzuholen, auf Wunsch auch nach einem Fehlschlag |
| `cleanup.paths` / `cleanup.registry` | Reste, die nach der Deinstallation entfernt werden |
| `[property_defaults]` | ändert den Vorgabewert einer Standard-Property für dieses Produkt |
| `[[property]]` | zusätzliche, produkteigene Property: `type` (`unicode` oder `bool`), `name` (Kleinbuchstaben, Ziffern, `_`), `description`, `default`, `values`, `multivalue`, `editable`, `required` (leer → `failed`, nur bei `unicode`). `default = ""` heißt: keine Vorgabe |
| `install.property_args` | Argumente mit Werten aus eigenen Properties, z. B. `['SERVER="{property:zabbix_server}"']`. Jeder Eintrag fällt ganz weg, wenn eine Property darin leer ist; siehe *Eigene Properties im Installeraufruf* in Abschnitt 3.4 |

**Felder von `[[pre.registry]]` und `[[post.registry]]`:**

```toml
[[post.registry]]
key       = "HKEY_LOCAL_MACHINE\\SOFTWARE\\Policies\\Mozilla\\Firefox"
name      = "DisableAppUpdate"     # "" = der (Standard)-Wert des Schluessels
type      = "dword"                # string, expandstring, dword, qword, multistring, binary
value     = 1
view      = "64"                   # "64" (Vorgabe) oder "32" - der 32-Bit-Zweig (WOW6432Node)
uninstall = "remove"               # "remove" (Vorgabe) oder "keep"
```

| `type` | `value` |
|---|---|
| `string` | Text. Wird immer als `REG_SZ` geschrieben, auch wenn er ein `%` enthält |
| `expandstring` | Text mit Umgebungsvariablen, `REG_EXPAND_SZ` |
| `dword` / `qword` | Zahl, dezimal oder als `"0x…"` |
| `multistring` | Liste: `["A", "B"]`, ohne `\|` in den Einträgen |
| `binary` | zweistellige Hexzahlen mit Leerzeichen dazwischen: `"00 01 0F"` |

* **Beim Deinstallieren** nimmt das Paket jeden Wert mit `uninstall = "remove"` wieder heraus. Nur
  den Wert, nie den ganzen Schlüssel, denn dort können Werte anderer Pakete stehen. Beim
  Aktualisieren passiert das nicht. Teilen sich zwei Pakete einen Wert (etwa Firefox und Firefox
  ESR dieselbe Richtlinie), bekommt das Paket, das ihn behalten soll, `uninstall = "keep"`.
* **Beim Bauen und beim Analysieren wird geprüft auf:** unbekannte Felder, vertippte Typen, Zahlen
  außerhalb des gültigen Bereichs, doppelte Anführungszeichen in Name oder Wert (dafür hat
  opsi-script keine Schreibweise) und `HKEY_CURRENT_USER`. Das wäre die Registry des Kontos
  SYSTEM, unter dem opsi-script läuft. Benutzereinstellungen gehören als Richtlinie nach
  `HKEY_LOCAL_MACHINE\SOFTWARE\Policies`.

**Felder von `[[pre.command]]` und `[[post.command]]`:**

```toml
[[pre.command]]
name     = "Alte Konfiguration beiseitelegen"   # steht so im Log
on_error = "fail"                               # "fail" (Vorgabe) oder "warn"
run      = '''
$ziel = "$env:ProgramData\Beispiel\alt"
if (Test-Path "$env:ProgramData\Beispiel\config") {
    Move-Item "$env:ProgramData\Beispiel\config" $ziel -Force
}
'''

[[post.command]]
name     = "Konfiguration zurueckholen"
when     = "always"                             # "success" (Vorgabe) oder "always"
on_error = "warn"
run      = '''
$quelle = "$env:ProgramData\Beispiel\alt"
if (Test-Path $quelle) { Move-Item $quelle "$env:ProgramData\Beispiel\config" -Force }
'''
```

* **Wann:** Beide laufen nur, wenn wirklich installiert wird. `[[pre.command]]` läuft direkt vor
  dem Installer (nach `[[pre.registry]]` und bevor eine Vorversion entfernt wird),
  `[[post.command]]` nach der Nachbereitung. Mit `when = "always"` läuft ein Befehl danach **auch
  nach einem Fehlschlag**, für alles, was ein Befehl davor beiseitegeräumt hat. Die Befehle laufen
  in der Reihenfolge, in der sie in der Datei stehen.
* **Fehler:** Ein Befehl gilt als gescheitert, wenn sein Exitcode nicht 0 ist. Vorangestellt ist
  `$ErrorActionPreference = "Stop"`, ein fehlschlagendes Cmdlet bricht den Befehl also ab
  (Exitcode 1). Mit `on_error = "fail"` endet das Paket mit `failed`; vor der Installation laufen
  danach keine weiteren Befehle, und es wird nicht installiert. Mit `"warn"` steht eine Warnung
  im Log, und es geht weiter.
* **Exitcodes externer Programme** wertet PowerShell nicht von selbst als Fehler. Wo es darauf
  ankommt, gibst du sie ausdrücklich weiter:
  `robocopy … ; if ($LASTEXITCODE -ge 8) { exit $LASTEXITCODE }` (bei robocopy bedeuten 1 bis 7
  „erfolgreich“).
* **Ausgabe:** Was der Befehl ausgibt, steht Zeile für Zeile im opsi-Log.
* **Schreibweise:** `run` am besten in `'''…'''`, denn darin bleiben Backslashes, wie sie sind. In
  `"""…"""` wäre `\` ein Escape-Zeichen, und jeder Pfad bräuchte `\\`.
* **Kontext:** Der Befehl läuft als SYSTEM in der 64-Bit-PowerShell. `$env:USERPROFILE` ist das
  Profil von SYSTEM, nicht das eines Benutzers.
* **Grenzen:** `run` darf höchstens 10 000 Zeichen lang sein, weil die Windows-Kommandozeile
  begrenzt ist. `name` ohne Anführungszeichen. Im Befehl selbst ist alles erlaubt, auch `"`, `'`
  und `$`, denn er wird kodiert übergeben und nie als opsi-script gelesen.

### 11.2 Installertypen

| `source.type` | Wofür |
|---|---|
| `msi` | Windows Installer, `msiexec /i … /qn` |
| `advancedmsi` | Advanced Installer als EXE-Hülle um eine MSI |
| `inno` | Inno Setup. Komponenten und Aufgaben liest *Analysieren* aus dem Setup (ab 6.0) |
| `nsis` | Nullsoft Install System |
| `installshield` | InstallShield, MSI-basiert (`/s /w /v"/qn"`) |
| `installshield-pftw` | PackageForTheWeb-Entpacker um eine InstallShield-Installation. Kennt `/v` nicht; Schalter für das innere Setup stehen hinter `/a` |
| `selfextract` | EXE, die von sich aus still durchläuft und keine Schalter annimmt (etwa der Defender-Updater) |
| `generic` | beliebiger Aufruf, `install.command` ist Pflicht |
| `files` | kein Installer, rollt nur `payload/` aus, siehe Abschnitt 5 |
| `msu` | Windows-Update, siehe [docs/windows-11-updates.md](windows-11-updates.md) und Abschnitt 7 |
| `delldup` | Dell Update Package (BIOS/Firmware). In zwei Stufen: bereitstellen, je nach `reboot_policy` neu starten, dann `Win32_BIOS` gegen `source.version` prüfen. `source.version` ist Pflicht. Siehe [docs/dell-bios-updates.md](dell-bios-updates.md) |
| `treiberpaket` | **Treiberpaket (.inf-Dateien).** Der ganze Ordner `files/` samt Unterordnern kommt ins Paket; eingespielt wird mit `pnputil /add-driver … /install`, am Setup des Herstellers vorbei. Erkannt und entfernt wird über den Treiberspeicher von Windows. Siehe [docs/inf-treiberpakete.md](inf-treiberpakete.md) |

Im Bestätigungsfenster steht dieselbe Liste im Mouse-Over des Felds *Installertyp*.

Ein neuer Typ ist ein Eintrag in `INSTALLER_TYPES` in `bin/build/generate.py`. Die Einzelheiten
stehen in der [README](../README.md).

### 11.3 Properties in jedem Paket

Diese Properties gibt es in allen Produkten, und sie lassen sich pro Client oder Gruppe
einstellen.

| Property | Vorgabe | Wirkung |
|---|---|---|
| `existing_install` | `version_check` | `version_check`: gleiche oder neuere Version wird übersprungen, eine ältere entfernt und neu installiert · `force`: immer entfernen und neu installieren (auch Downgrade) · `keep`: eine vorhandene Installation nie anfassen |
| `features` | Vorgabe aus dem Paket | Auswahl der Programmfunktionen; die möglichen Werte stammen aus dem Installer |
| `desktop_icon` | `false` | Desktop-Verknüpfung für alle Benutzer |
| `disable_autoupdate` | `true` | Updater des Herstellers abschalten |
| `kill_running_processes` | `false` | blockierende Programme beenden, statt abzubrechen, siehe unten |
| `kill_wait_seconds` | `120` | Frist, bevor hart beendet wird: `0`, `60`, `120`, `300` oder `600` |
| `reboot_blocking_processes` | aus dem Paket | Programme, bei denen **nie** automatisch neu gestartet wird. Vorgabe aus `install.rebootBlockingProcesses`, hier je Client änderbar |
| `reboot_policy` | `suppress` | `suppress` · `allow` · `strict` |
| `debug_logging` | `false` | ausführliches Protokoll |
| `copy_to_local` | `false` | Installerdateien erst lokal kopieren und dann von dort installieren |

**Blockierende Programme.** Läuft beim Start eines der Programme aus
`install.blockingProcesses`, hängt alles Weitere von `kill_running_processes` ab:

| | Was am Client passiert |
|---|---|
| `false` (Vorgabe) | Das Paket bricht ab und nennt alle Programme, die im Weg sind. Es wird nichts beendet und nichts installiert |
| `true`, jemand ist angemeldet | Der Benutzer wird gewarnt (siehe unten). Schließt er die Programme, geht es sofort weiter; sonst wird nach `kill_wait_seconds` beendet, was noch läuft |
| `true`, niemand angemeldet | Es wird sofort beendet, ohne Frist, denn es gibt nichts zu speichern |

Beendet wird mit `Stop-Process -Force`, also **hart**: Der Prozess bekommt kein `WM_CLOSE` und
fragt deshalb nicht, ob gespeichert werden soll. Genau dafür ist die Frist da: In dieser Zeit
kann der Benutzer selbst speichern und das Programm schließen. Ein sanftes Schließen ist
technisch nicht möglich, denn opsi-script läuft als `SYSTEM` in Session 0 und kommt nicht an die
Fenster der Benutzersitzung heran.

**Die Warnung geht auf zwei Wegen hinaus**, weil keiner allein zuverlässig ankommt:

* als **Statuszeile im opsi-script-Fenster**, dort, wo sonst „Installiere …“ steht und wo auch
  `product.icon` erscheint. Ob der Benutzer dieses Fenster sieht, entscheidet die Event-Option
  `action_processor_desktop` in `opsiclientd.conf`: Bei `current` liegt es auf seinem Desktop,
  bei `winlogon` auf dem Anmelde-Desktop und damit außer Sicht;
* als **Popup in seiner Sitzung** über `msg.exe`, unabhängig vom Desktop. Unter Windows Home gibt
  es `msg.exe` nicht; dann bleibt es stillschweigend bei der Statuszeile.

Beides ist nur ein Hinweis, keine Rückfrage: Es gibt nichts zu bestätigen, und das Paket wartet
auf keine Eingabe. Ein Dialog, der auf eine Antwort wartet, hinge auf dem falschen Desktop für
immer fest.

**Die Frist ist eine Obergrenze, keine feste Wartezeit.** Sobald der letzte blockierende Prozess
weg ist, geht es weiter. Wer sein Dokument nach zehn Sekunden speichert und das Programm schließt,
hält die Installation also nicht zwei Minuten auf. Das Popup bleibt unter Umständen noch stehen,
bis es von selbst verschwindet oder weggeklickt wird.

Danach wird nachgesehen, ob wirklich alles beendet ist. Läuft noch etwas, meldet das Paket
`failed` mit den Namen, statt den Installer in einen nichtssagenden Exitcode laufen zu lassen.

Nur bei Inno-Setups kommen zwei weitere dazu, sofern das Setup sie kennt:

| Property | Vorgabe | Wirkung |
|---|---|---|
| `setup_type` | aus `install.setupType`, sonst `installer_default` | Setup-Typ, z. B. `full` oder `client`. Ist `features` gesetzt, gilt deren Auswahl |
| `tasks` | aus `install.tasks`, sonst `installer_default` | Mehrfachauswahl der Aufgaben. `installer_default`: so, wie das Setup es vorsieht · einzelne Aufgaben: genau diese · nichts ausgewählt: keine |

### 11.4 Kommandozeile

```bash
python bin\win\probe.py [produkt ...]
```

```bash
python bin\win\fetch.py [produkt ...]
```

```bash
python bin\win\versioncheck.py [produkt ...]
```

Fragt beim Hersteller nach und schreibt `check.json`; ohne Angabe für alle Produkte mit
`checkUrl` oder einer Download-Regel (`urlRegex`).

```bash
python bin\win\downloadurl.py notepadplusplus
```

Zeigt, was *Von URL laden* tun würde, ohne etwas herunterzuladen oder zu schreiben: die Seite,
die Treffer von `urlRegex`, den gewählten Treffer, die fertige Adresse und deren Kopfzeilen
(Ziel, Dateiname, Typ, Größe). So prüfst du einen Ausdruck.

```bash
python bin\win\versioncheck.py --suche firefox
```

Sucht im Evergreen-Katalog nach einer Prüfadresse.

```bash
python bin\win\versionsearch.py https://hersteller.example/download 3.72.0
```

Sucht auf der Seite (und in dem, was zu ihr gehört) nach dieser Version und gibt die Regeln aus,
die dorthin führen, jede schon geprüft: dieselbe Suche wie der Knopf *Seite durchsuchen*. Statt
einer Adresse geht auch eine Produkt-ID; die Adresse kommt dann aus deren `checkUrl`, die Version
aus `probe.json`.

```bash
python bin\win\newproduct.py brother-pt-9700pc-driver --file D:\treiber\bsp970v.inf
```

Legt ein Produkt an, hier ein Treiberpaket; der ganze Ordner der `.inf` wird übernommen. Mit
`--url <adresse>` statt `--file` wird die Datei heruntergeladen.

```bash
python bin\win\msuimport.py --list
```

```bash
python bin\win\msuimport.py --produkt win11-25h2-cumulative D:\updates\lcu.msu
```

Für ein Update ohne Ziel-Buildnummer (hier mit ausdrücklich übergebener KB-Nummer):

```bash
python bin\win\msuimport.py --produkt win11-dotnet --version 2026.10.15 --kb KB5120708 D:\updates\dotnet.msu
```

Die erste Datei ist das ausdrücklich gewählte Ziel, alle weiteren sind Checkpoint-Updates.
Abgeleitete Produktangaben stammen nur aus dieser Zieldatei, nie ersatzweise aus einem
Checkpoint. Fehlende Angaben musst du ausdrücklich übergeben. `--kb` ohne `--build` unterdrückt eine abgeleitete
Buildnummer. Ohne ausdrückliche Angabe wird die KB-Nummer aus den Metadaten der Zieldatei
übernommen. Für die CBS-Paketidentität gibt es keinen Schalter: Sie wird aus der Datei gelesen,
und gibt es eine, läuft die Erkennung über sie; die KB-Nummer ist dann nur Metadatum.

```bash
python bin\win\opsi_panel.py --cli --products 7zip --all-steps --publish
```

```bash
./bin/build/opsi-build.sh 7zip putty --publish
```

Läuft direkt auf dem Server. `--bump` gibt es dort auch, es erhöht aber nur die Kopie auf dem
Server, und das nächste Hochladen aus dem Panel überschreibt sie wieder. Die letzte Zeile
(`OFW-ERGEBNIS erfolgreich=… fehlgeschlagen=…`) ist für das Panel bestimmt. Panel und Shell
erhöhen die Paketversion nach denselben geprüften Regeln. Auch eine ganze Zahl als Zeichenkette
wie `version = "4"` funktioniert und wird als Zahl `5` zurückgeschrieben. Fehlt eine ganzzahlige
Paketversion oder lässt sich die Schreibweise nicht sicher ändern, meldet `--bump` das Produkt
als fehlgeschlagen und baut es nicht. Kommentare, CRLF-Zeilenenden und ein fehlender
Zeilenumbruch am Dateiende bleiben erhalten; Beispieltext mit `[package]` wird nicht verändert.

```bash
python -m unittest discover -s tests
```
