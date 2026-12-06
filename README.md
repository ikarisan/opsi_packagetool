# opsi package framework for Windows x64

**[English](#english)** | **[Deutsch](#deutsch)**

---

# English

## Warning

This project is experimental and, for now, more of a proof of concept. There may be a lot of
commits on any given day, and not everything works the way it should yet.

That said, there's nothing to stop you using it in production. ;)

## Transparency

Large parts of the documentation and the source code were written in pair-programming
sessions with Claude (claude.ai).

## License

Copyright (C) 2026 Thorsten R.

This framework is free software under the **GNU General Public License, version 3 or (at your
option) any later version** (`GPL-3.0-or-later`); the full text is in [LICENSE.txt](LICENSE.txt).
You may use, change and pass it on, also commercially. If you pass on the framework or a changed
version of it, you must do so under the same license and make the source code available. It comes
with **no warranty**.

The license covers this repository. The product definitions in the separate products repository
(`opsi_packagetool_products`) are public domain (Unlicense). The installers they refer to belong
to their vendors and are covered by the vendors' own licenses.

## What this is

A toolkit for building opsi 4.3 packages in which a new application needs nothing more than
**a `product.toml` and the installer file**. All the logic (detection, version comparison,
uninstalling, installing, checking the result, and logging) lives once in `common/` and is
byte-for-byte identical in every package.

**Want to build a package?** Start with the [packaging guide](docs/pakete-erstellen.md#english).
The [documentation index](docs/README.md#english) points to setup, troubleshooting and
special topics. This README explains how the framework works.

The panel and its logs are in German, so this README quotes the German labels in italics and
adds a translation where it helps.

---

## Ground rules for this project

- **Windows x64** only, and software is always installed **for all users**.
- The installer file has **no version number in its name**, and an EXE installer may
  **change its installer type from one release to the next**.
- The clients have **no internet access**.
- An application may already be **installed without opsi**.
- A package must **never report `installed`** if the installation failed.

---

## Repository layout

```
common/            the framework itself
  CLIENT_DATA/     setup/uninstall.opsiscript, declarations, ofw-*.opsiinc
                   (they know nothing about installer types; that comes
                   from product.opsiinc)
  OPSI/            preinst/postinst, properties.d/standard.toml
examples/          three finished sample products (msi, inno, msu) to start from
products/          NOT part of this repository: your own clone, ignored here
                   (docs/pakete-erstellen.md, "Your own products"); in it, products/<id>/ holds
                   product.toml, probe.json, version.json, check.json,
                   files/, payload/
conf/              framework.toml: project name, version, prefix, depot path;
                   framework.local.toml: local overrides, uploaded to the server;
                   config.example.toml: template for the local config.toml
                   (both local files are ignored by Git; config.toml stays local)
opsi_panel.pyw     Windows panel launcher for double-clicking
git-stand.txt      placeholder; "git archive" fills in the hash and date
                   (export-subst in .gitattributes)
bin/win/           Windows: fetch, probe, inno, review, newproduct, msuimport,
                   transport, ofwhttp, versioncheck (vendor version),
                   versionsearch (finds the check rule from a known
                   version), downloadurl (works out the download address), archive
                   (installer inside a ZIP archive), regexworker (regular
                   expressions with a time limit), logfile (logging)
                   The panel, in layers: opsi_panel.py builds the window,
                   panel_status (current state), panel_runner (what gets
                   done, including --cli), panel_widgets (building blocks),
                   panel_table (product list), panel_review,
                   panel_package, panel_msu, panel_checkurl,
                   panel_downloadurl, panel_remove (the dialogs);
                   launcher sync.ps1
bin/build/         Ubuntu: generate.py, opsi-build.sh, depot-list.py,
                   product-remove.py, archive_sync.py (receives the
                   archive on the server)
docs/              documentation index, packaging guide and topic notes
  review/          open points from the code review, prompts for further reviews
maintenance/       helper scripts for the opsi server, not part of the framework
                   (create clients, {crypt} passwords, remove netboot
                   products); see docs/opsi-server-wartung.md
tests/             automated tests for the Windows and build sides
build/             generated, not versioned
dist/              packages fetched back from the server, not versioned
logs/              panel logs, one file per session,
                   syslog format (RFC 5424); not versioned
```

### What runs where

| Step | Where | Tool |
|---|---|---|
| Download | Windows | `bin/win/fetch.py`: from a fixed address, or from one it first reads off a vendor page (`urlRegex`) |
| Look up the vendor's current version | Windows | `bin/win/versioncheck.py` → `check.json` |
| Find the check rule on a vendor page from a version you know (*Seite durchsuchen*) | Windows | `bin/win/versionsearch.py`: every proposal is verified with the code of `versioncheck.py` before it is shown |
| Work out the download address (`urlPage`, `urlRegex`, `urlPick`) | Windows | `bin/win/downloadurl.py`: one code path for downloading, checking, the dialog, and the command line |
| Extract the installer from a ZIP archive (`urlUnpack`) | Windows | `bin/win/archive.py` |
| Analyse the installer | Windows | `bin/win/probe.py` → `probe.json` |
| Import Windows updates | Windows | `bin/win/msuimport.py` |
| Build and package | Ubuntu 24.04 | `bin/build/opsi-build.sh` → `generate.py` |
| Query what's on the server | Ubuntu | `bin/build/depot-list.py` |
| Remove a product from the server | Ubuntu | `bin/build/product-remove.py` |
| Control everything | Windows | `bin/win/opsi_panel.py`; double-click `opsi_panel.pyw` |
| Create a new product | Windows | `bin/win/newproduct.py` |

Analysis runs on Windows because that's where the native interfaces are: `msi.dll` for MSI
databases (ProductVersion, ProductCode, the Feature table) and `version.dll` for an EXE's
version block, both through `ctypes` and without pywin32. As a result, the opsi server needs
**no** extra packages; `tomllib` from Python 3.12 is enough. `probe.py` reads two cases as
ordinary files: the `.inf` of a driver package (version from `DriverVer`, class, devices,
catalogue) and a ZIP archive with a self-extractor in front of it. That isn't an installer, so
instead of ‘type not recognized’ you're told what's inside.

`probe.json` links the two sides. It's versioned, and the build stops if it doesn't match the
installer file that's actually there (name and size are compared). That catches ‘dropped in a
new version, forgot to run `probe.py`’.

It also records what the file is called on the vendor's site. In the repository the file keeps
the same name across all versions; on the vendor's site the version is nearly always part of
the name. If the file itself gives no usable version (a self-extracting wrapper reports its
own), this is the last clue left: the window after *Analysieren* (analyse) pre-fills the
*Version* field with it. It stays a suggestion and is only saved when you click *Übernehmen*
(apply), because a wrong package version would be worse than none at all.

The same field is also pre-filled when a version entered by hand has fallen behind a new file.
See *A fixed version doesn't move with the file* below.

---

## What a package does on the client

`setup.opsiscript` is just a sequence of steps and knows nothing about individual products:

```
Sub_ofw_init              read properties, derive values
Sub_ofw_preflight         64-bit, Windows build, disk space, file present,
                          pending reboot, blocking processes
Sub_ofw_detect            look for an existing installation
Sub_ofw_decide            decide: install / remove and install / skip
Sub_ofw_product_property_args  only when installing: build [install] property_args
                          from the product's own properties; empty required property -> error
Sub_ofw_pre_install       only when installing: [[pre.registry]], [[pre.command]]
Sub_ofw_uninstall_existing
Sub_ofw_install           run the installer; via cmd.exe if [install] environment is set
Sub_ofw_verify_install    search again; if that fails, the package ends with an error
Sub_ofw_post_install      payload, disable auto-update, icon, registry from [[post.registry]]
Sub_ofw_product_post_commands  [[post.command]]; with when = "always" even after a failure
Sub_ofw_write_marker
Sub_ofw_finish            summary, reboot behaviour
```

### Detection that doesn't depend on the installer type

`ofw-detect.opsiinc` searches in this order:

1. **Detection without an uninstall entry**, if `detect_mode` or `detect.mode` is set: by
   Windows build number (`osbuild`, cumulative updates), CBS package identity (`package`) or KB
   number (`kb`, other `.msu` files),
   or BIOS version (`bios`, Dell firmware)
2. **A version command** from `detect.versionCommand`, if set: a PowerShell one-liner for
   programs without an uninstall entry, such as Defender updates. An installer type can supply
   one (`detect_command`); that's how a driver package is looked up in the Windows driver store
3. a known MSI ProductCode → direct registry lookup
4. a `DisplayName` pattern in **both** uninstall hives (64-bit and WOW6432Node)
5. fallback: the program file on disk (`getFileInfoMap`)
6. the opsi marker, for packages without an installer (`type = "files"`)

Stages 3 to 5 are the normal case. Because the uninstall registry is filled in regardless of the
installer type, detection survives a switch from NSIS to Inno to MSI. When you update, only
`source.type` needs changing, and `probe.py` tells you if it does.

Stages 1 and 2 exist because some programs simply don't leave an uninstall entry. A package
with **no** way of detecting the product can still be built, but it ends up `failed` on every
client, because the check after installation finds nothing. `review.py` therefore reports this
as an error before it gets that far.

### Decision table

A marker under `HKLM\SOFTWARE\opsi.org\products\<id>` tells an installation made by opsi apart
from one that wasn't.

| State | Action with `existing_install = version_check` |
|---|---|
| nothing found | install |
| installed version older than required | remove, then install |
| same version, marker present | skip |
| same version, no marker | skip, add the marker, warn |
| installed version newer than required | skip, warn (downgrade only with `force`) |
| version can't be determined | remove, then install |

### Error handling

- `ExitOnError = false` and `ScriptErrorMessages = false`: the framework handles errors itself,
  and no dialogs appear on the client.
- **`isFatalError` only appears at the very end**, in `Sub_ofw_finish`. According to the
  opsi-script manual, nothing runs after it. `Sub_ofw_fail` therefore only records the error,
  and the script carries on to the end through its `if $OfwFailed$` guards. Cleanup, the result
  line, and `[[post.command]]` entries with `when = "always"` still run after a failure. The
  first error is the one reported.
- Exit codes are evaluated in **one** place: `Sub_ofw_check_exitcode` returns `ok`, `reboot`,
  or `fatal`. Which codes mean ‘reboot’ and which mean ‘nothing to do’ is defined in the type
  table: 3010 and 1641 for most types, but 2, 6, and 14 for Dell DUPs. The table also lists
  codes that **always** mean success for a type (`ok_codes`), along with what they mean. For
  driver packages that's 259, ‘no matching device connected’, and the explanation appears in
  the log next to the code instead of a bare number.
- The most common codes are translated into plain language for each type (MSI 1603, 1618,
  1619, 1624, 1638 …; Inno; NSIS; delldup; DISM; pnputil).
- When something fails, `Sub_ofw_dump_installer_log` appends the last 60 lines of the installer
  log to the opsi log, so you don't need access to the client to find out what went wrong.
- **Checking the result**: after installation, the framework searches again. If the product
  can't be found, the script ends with `isFatalError`. A silent failure can't slip through as
  `installed`.

---

## Adding a new installer type

All the silent-mode switches live in **one** table: `INSTALLER_TYPES` in
`bin/build/generate.py`. A new type is one more entry:

```python
"wix": {
    "install": '"{installer}" /quiet /norestart',
    "runtime_args": ("extra",),
    "uninstall_args": "/uninstall /quiet /norestart",
},
```

On top of that there are optional fields, each with a default. They only appear for the types
that need something different:

| Field | Default | Purpose |
|---|---|---|
| `reboot_codes` | `(3010, 1641)` | exit codes that aren't errors but a request for a reboot |
| `skip_codes` | `()` | ‘nothing to do’: not an error, but nothing was installed either |
| `needs_installer` | `True` | `files` only deploys `payload/` and has no installer file at all |
| `copy_source_dir` | `False` | the whole of `files/` goes into the package instead of a single file, for the checkpoint chain of Windows updates. `"tree"` includes subfolders as well (driver packages) |
| `ok_codes` | `()` | exit codes that **always** mean success for this type, in addition to `[install] exitCodesOk` |
| `code_notes` | `{}` | what a success code means for this type; written next to the code in the client log |
| `detect_command` | `""` | template for `detect.versionCommand` when `product.toml` doesn't specify one |
| `uninstall_script` | `""` | PowerShell for removal when `uninstall.command` is empty; runs as `-EncodedCommand` |
| `overinstall` | follows from `removable` | default for `install.overinstall` where it doesn't follow from `removable` |
| `label` | from `TYPE_LABELS` | plain-language name for the UI (tooltip on the *Installertyp* field) |
| `detect_mode` | `""` | `"osbuild"` switches to detection by Windows build number |
| `reboot_style` | `"end"` | `"immediate"` leaves the action request in place so that the script can check again after the reboot |
| `version_required` | `False` | the file carries no version, so `[source] version` is mandatory |
| `removable` | `True` | `False` for products that uninstalling can't actually remove: the action then honestly reports a failure, and updates install over the top instead of removing first |
| `removal_note` | `""` | the reason, written to the log |
| `environment` | same as `needs_installer` | whether `[install] environment` is allowed. `False` for `msi`, `advancedmsi`, and `msu`, where the installation doesn't run in the process that's started |
| `environment_note` | `""` | the reason, shown in the build error |

This puts the *meaning* of the return codes and the reboot behaviour in the same table as the
switches, instead of hard-coding them in the opsi script.

`detect_mode`, `removable`, and `removal_note` are **defaults, not rules**: `detect.mode`,
`uninstall.possible`, and `uninstall.note` in `product.toml` have the final say. The file type
doesn't tell you everything. A `.msu` might be a cumulative update or a .NET rollup, and the
Defender platform update is an ordinary self-extracting EXE that still can't be uninstalled.

Four types make use of this:

- **`delldup`**: for a Dell Update Package, success isn't 0 but **2**. The EXE doesn't flash
  the firmware itself; it stages it for the next POST. See [docs/dell-bios-updates.md](docs/dell-bios-updates.md).
- **`msu`**: Windows updates only take effect after a reboot. See
  [docs/windows-11-updates.md](docs/windows-11-updates.md).
- **`installshield-pftw`**: a PackageForTheWeb self-extractor wrapped round an InstallShield
  installation. It doesn't understand `/v`; its `/s` only silences the wrapper, and switches
  for the inner `setup.exe` go after `/a`.
- **`treiberpaket`**: a driver package (.inf files). There's no setup; `pnputil` adds the
  driver to the Windows driver store. For that, the type brings four table entries nothing
  else needs: `ok_codes` (259 = no device connected, still a success) with `code_notes` (what
  the code means, written to the client log), `detect_command` and `uninstall_script`
  (looking up and removing the driver by the original `.inf` name), and
  `copy_source_dir = "tree"` (the whole folder, subfolders included). See
  [docs/inf-treiberpakete.md](docs/inf-treiberpakete.md).

Optionally, add a signature to `MARKERS` in `bin/win/probe.py` so that `probe.py` notices when
an update changes the installer type. Every marker is searched for in **both** encodings,
ASCII and UTF-16, because resource strings in Windows binaries are almost always UTF-16. The
opsi scripts need **no** changes.

Then check:

```bash
python bin/build/generate.py --selftest
```

**The rule everything rests on:** opsi-script substitutes variables in section text in a
*single* pass. If a variable's value contained another `$...$`, it would stay unreplaced, and
silently so, because the command line in the log would look almost right. The table may
therefore only produce constants (`%ScriptPath%`, `%opsiLogDir%`) and literal values. Anything
that depends on properties belongs in `runtime_args` and is appended on the client as an
already-resolved *value*. `check_no_variables()` stops the build if a `$` slips through anyway.
The same check applies to `detect.versionCommand`.

Line breaks, control characters (C0 except TAB), and DEL in single-line values are rejected,
not quietly removed. For `Set` assignments, the error names the variable concerned, such as
`$InstallerArgs$`, and the character code. Scripts in `pre.command.run` and `post.command.run`
that are meant to span several lines still work, through the encoded PowerShell call.

Deliberately left out, because they'd need code paths of their own: **MSIX/APPX** (not listed
in the uninstall registry; needs `Get-AppxProvisionedPackage`), **PortableApps** (no installer,
just unpacking plus a shortcut), **Qt Installer Framework** (only works with a bundled control
script), and **Winget** (needs internet access on the client). For everything else,
`type = "generic"` with `install.command` will do.

To deploy plain files without an installer, there's `type = "files"` with `[[payload]]`
entries; see [docs/pakete-erstellen.md](docs/pakete-erstellen.md), section 5. Payload sources are always relative to
`products/<id>/payload/`; absolute paths, drive letters, and `..` aren't allowed. Symbolic
links and directory junctions are rejected anywhere in the payload tree, even in subfolders
that aren't selected.

A word of caution about SetupFactory, InstallAware, and Wise: their silent mode only works if
the vendor switched it on when building the installer. A dedicated type for them would promise
something it can't deliver; the framework's check after installation catches these cases.

---

## Why some things are done the way they are

**The framework is in every package; there's no shared library product.** The clients have no
internet access, every package has to work on its own, and a rollback mustn't affect other
products.

**`Sub` sections rather than `DefFunc`.** Sub sections share the global variables, so there
are no questions about scope and no dependence on how `importlib` handles paths. Modularity
comes from `include_append`: each `ofw-*.opsiinc` is appended to the end of the script. The
`include_append` lines deliberately come **before** the first call.

**Implausible versions stop the build instead of just producing a warning.** Self-extracting
installers (Firefox: `InternalName = 7zS.sfx`) report the version of the wrapper in their file
properties, not that of the program. A package version like that would be worse than none: the
product would be installed once and then skipped for ever as ‘a newer version is already
installed’, so updates would never arrive. `probe.py` spots the problem, and `generate.py`
refuses to build until `source.version` is set.

**`newproduct.py` derives `detect.displayName` from the MSI.** Windows writes `ARPDISPLAYNAME`
to the uninstall registry, or `ProductName` if that property is missing. The framework copies
this rule, cuts off the version, and appends a `*`. That pre-fills exactly the field the
how-to calls the only real hurdle. It can't be derived from an EXE; there a TODO is left in
place, and the package later fails with a clear message instead of quietly doing the wrong
thing.

**`files` isn't an installer type; it stands for having no installer at all.** It shares all
the machinery of the other types (preflight checks, decision table, marker, reboot behaviour)
and differs in only three places: installing means copying, detection relies on the opsi marker
alone (there's no uninstall entry), and the check afterwards looks at the target files instead
of an exit code. The list of deployed files is created at build time and goes into the package,
so uninstalling removes exactly those files and not the whole target folder.

**`copy_to_local` only redirects the path at run time.** The installer call has the path baked
in (`%ScriptPath%` + `\files\` + file name), because a variable inside a variable's value would
stay unreplaced. The local copy is therefore not handled at build time but with `stringReplace`
on the finished command line; both sides of the replacement are resolved the same way during
`Set`, so they match. The disk space needed for the copy is worked out at build time from the
real file size, so the opsi script doesn't have to do any arithmetic.

**The product prefix is set in exactly one place.** `conf/framework.toml` defines what gets put in
front of every opsi product ID. The folders under `products/` and the `id` in `product.toml`
stay as they are; `generate.py` adds the prefix at build time. The filter for the depot query
therefore comes from the same source and can't drift apart, and changing the prefix means
editing one line rather than renaming everything. The same file holds the project name and
version, which the panel shows in its title bar. A prefix that shouldn't appear in the
repository goes in `conf/framework.local.toml`; the panel and the generator read both files through
the same function (`generate.load_framework()`).

**What's on the server comes from two sources.** For the depot, `bin/build/depot-list.py` runs
`opsi-cli --output-format json package list` and filters by the prefix. That's the same source
the WebGUI uses, and it can tell ‘not there’ apart from ‘couldn't be read’. It also reads the
repository uploaded to the server with *Hochladen* (upload), following the same rules as the
panel, and checks under `build/<id>/` whether an `.opsi` package has already been built for
that state. The product list can therefore show the local, server, depot, and `dist/` states
side by side, with a coloured symbol between each pair showing how the left one compares with
the right one. In front of them come the vendor's version and the *URL* column, which aren't
part of this chain. Only the individual cell is coloured; that needs Tk 9 (`tag cell`), and
with older versions of Tk the symbol stays black.

The tool sync is not tied to opening the panel. At the first server access of a runner session
and target, `bin/`, `common/`, `conf/framework.toml`, and an existing `conf/framework.local.toml` are
compared and updated without transferring products. Further server access in the same session
uses the cached sync result for that target.

For a build, `generate.py` prepares the output below a temporary `.ofw-build-*` directory.
The existing `build/<id>/` directory is exchanged for the finished staged directory only after
the build and package creation have succeeded. If that exchange fails, the previous build is
restored when possible. Failed restoration is reported with the retained backup path.

The **date** of the last deployment appears in the log and has to come from the file system:
`ProductOnDepot` only knows `productId`, `productType`, `productVersion`, `packageVersion`,
`depotId`, and `locked`. opsi's data model has no timestamp, so the modification time of the
product folder on the depot is used instead.

**`ofwhttp.py` isn't called `http.py`.** A module named `http` in the same folder would shadow
the standard library module of the same name and break `urllib`.

**`urllib` rather than `requests`.** On Windows, `urllib` reads the system proxy from the
registry through `getproxies_registry()`, the same setting the browser uses. `requests` only
looks at environment variables and would ignore a configured system proxy.

**`BatchMode=yes` and `PasswordAuthentication=no` on every SSH call.** A GUI has no terminal.
Without these options, `ssh` would wait invisibly for a password and the panel would appear to
hang. This way you get a readable message straight away.

**An optional source address for rsync from WSL.** `[server] wsl_source_ip` binds the SSH call
inside WSL to a particular local IP address. If it's left empty, the operating system picks as
usual; routes and the normal Windows connections stay untouched. On the rsync route, the
connection test in the panel checks Windows SSH and WSL SSH separately, including rsync on both
ends. It doesn't start a sync or copy any keys. Details are in
[docs/pakete-erstellen.md](docs/pakete-erstellen.md#23-creating-the-configuration).

**One SSH connection per step, not per product.** Uploading, building and deploying, fetching
packages back, and cleaning up each run in a single call for all selected products. Windows
OpenSSH can't reuse an open connection (`ControlMaster`), so everything is bundled: the archive
goes through the standard input of the very connection that unpacks it, the packages come back
as a tar stream, and `opsi-build.sh` receives all products at once and reports in its last line
(`OFW-ERGEBNIS erfolgreich=… fehlgeschlagen=…`) which ones succeeded. On the archive route, the
Python receiver that travels with the archive first checks the complete gzip stream and the
tools in a working folder inside the repository. Only then does it take over the new state,
restoring the old one if anything goes wrong while writing; the tool manifest comes last. rsync
still uses `--delay-updates`.

**The archive upload replaces the selected products completely.** Old files, and files that
only exist on the server, disappear from those product folders. Products that aren't selected
stay as they are, metadata included. A full upload keeps products that only exist on the server
and reports them. Tools that have been dropped are only removed if their content still matches
the previous manifest; unknown tools, or tools changed on the server, are kept. Other files in
the repository are updated but not mirrored or deleted wholesale. Build output, package
storage, logs, and the local `config.toml` with its credentials are not affected. More on
backups and locks in [docs/pakete-erstellen.md](docs/pakete-erstellen.md#4-rolling-out-a-new-version).

**The package version is bumped locally, before uploading.** `opsi-build.sh --bump` only
changes the copy on the server, and the next upload would overwrite it again. A run also
follows a fixed order: first everything on the Windows machine for all products, then a single
upload, then the server. That way, a file that's just been downloaded reaches the server in the
same run. The panel and the shell script bump the version with the same checked write logic. If
the package version can't be bumped safely, the product counts as failed and isn't built; you
don't get a warning followed by carrying on regardless. Products you deliberately skip in the
analysis window are counted separately from failures and take no part in any further step.
Product or analysis data that's already been saved isn't rolled back.

**The panel syncs the tools on the first access to the server, not when it starts.** `bin/`,
`common/`, `conf/framework.toml`, and `conf/framework.local.toml` are uploaded as soon as they differ from
the manifest on the server; products aren't. This sync also removes unchanged tools that the
previous manifest says have been dropped; old tools that were modified on the server are kept,
with a warning. *Paket bauen* (build package) and *Serverstand abrufen* (fetch server status) run
scripts from this repository on the server, and an older copy there would quietly produce wrong
results. The server may sit in another network than the one where versions are checked and
installers downloaded, so the panel starts without calling it: checking versions, downloading and
analysing never touch the server, and neither do *Verbindung testen* (test connection) or *Public
Key anzeigen* (show public key). The sync happens once per session and server, at the start of
the first job that needs the server. If it fails, that job fails with the reason - it doesn't
carry on with old scripts - and the next job tries again. *Hochladen* (upload) carries the tools
with it and counts as the sync.

**‘Info → Version anzeigen’ (show version) doesn't need git.** The version comes from
`conf/framework.toml`; the exact state comes from the first source that has something to say:
`git-stand.txt` in an unpacked `git archive` (git fills in the hash and date when packing;
the repository only contains a placeholder), otherwise `git` itself (the only source that
also knows about local changes), and otherwise the files under `.git` (`HEAD`, `refs/`,
`packed-refs`) on a machine without git. If none of these is available, only the version is
shown. The git calls run with `CREATE_NO_WINDOW`; otherwise console windows would flash up
under `pythonw`.

**The log in the panel and the session file are kept apart.** The display shows the time, the
level, and, where known, the product and action; continuation lines stay indented. If you scroll
up, the view stays put until you're back at the bottom. *Anzeige leeren* (clear display) only
clears the display. *Protokoll speichern* (save log) exports the text on screen through a save
dialog with a unique suggested name; existing files are never overwritten. The session files
keep the RFC 5424 format.

Every session gets a file of its own. For each prefix (`panel` or `cli`), the 30 most recent
finished logs are kept, plus all sessions that are still running. If creating, writing,
flushing, or closing a log fails, you'll see it: in the panel as a permanent notice outside the
collapsible log area, and on stderr for CLI runs. The job carries on regardless. A broken log
file isn't silently reopened or swapped for a replacement that pretends nothing was lost, and
the display remains usable. More on exporting, the lock file, and limitations in
[docs/pakete-erstellen.md](docs/pakete-erstellen.md#10-when-something-goes-wrong).

**The UI never touches a widget from a worker thread.** Worker threads only put messages into a
`queue.Queue`, and an `after` timer in the main thread picks them up. Tk isn't thread-safe.

Two windows have to work the *other* way round, though: the worker thread needs an answer before
it can carry on. That's the confirmation window after analysing and the confirmation before
deleting on the server. Both put a `(tag, …, Event, box)` tuple into the same queue and wait on
the `Event`. The window is created in the main thread, puts the answer in the box, and sets the
`Event`. Closing the window with the cross explicitly counts as an answer; otherwise the worker
thread would wait for ever.

**The checks after analysing live in `review.py`, not in the UI.** A check that only kicks in
when someone clicks isn't a check: `--cli` has to run unattended and mustn't open any windows.
So `review.py` works out its findings without any Tk; the UI shows them in a window, and the
headless mode writes the same lines to the log.

Cases where carrying on is bound to go wrong (an `addLocal` with an unknown feature, an unusable
version, a missing `install.command` for `generic`) are also checked by `generate.py`, which
**stops the build**. The safeguard therefore doesn't depend on whether anyone read the window.

**Type-specific fields are always in the field list, but not always in the window.** The list
is built in `collect()`, *before* the window opens. If it depended on the type currently
entered so far, someone who only switches the type to `generic` in the window would never
see the field for the install command, and the build would then fail. The fields therefore carry
`only_on_installer_type` or `only_on_rule`, and the UI shows or hides them when the type
changes.

**The detection pattern is only checked against an MSI.** For an MSI, `ARPDISPLAYNAME` or
`ProductName` is exactly the name Windows writes to the uninstall registry, which is what
`detect.displayName` looks for. For an EXE, `ProductName` comes from the version resource and
has nothing to do with the registry entry: Firefox calls itself plain `Firefox` there, but
`Mozilla Firefox (x64 de)` in the registry. Comparing the two would reliably raise false alarms.

**A changed ProductCode is judged by the UpgradeCode.** With some vendors, Microsoft Edge for
example, the ProductCode changes with *every* release, so a message about that alone would just
be noise. The UpgradeCode identifies the product line: if it stays the same, this is a normal
version bump and a note is enough. If it changes as well, the vendor has changed the product's
identity, and that deserves a warning.

**`review.py` edits `product.toml` line by line rather than through a TOML module.** The
standard library can only read TOML, and rewriting the whole file would lose every comment,
including the explanatory ones that make these files valuable. So exactly one line is changed,
keeping its indentation, alignment, and end-of-line comment. A `# TODO` reminder disappears
completely once the field is filled in, including its continuation lines, which would otherwise
say something untrue under a value that's now set. Multi-line values and lists are replaced
as a whole.

Before the file is swapped, `review.py` reads the result back and compares it with the intended
change: no other value may have changed. Notations that can't be edited safely are rejected
with an error instead of damaging the file. Cleanup paths are entered one per line in the
editor, so a comma can be part of a path. The same write path also protects dependencies and
array tables. CRLF line endings and a missing final line break are preserved. Complex or
unknown dependency fields lock the simple product list so that nothing gets lost. If the file
has changed in the meantime, it isn't overwritten, though that's no substitute for a proper
lock between processes. Newly created MSU products use the same string encoding, and both
product templates are parsed as a test before they're written. Notes from the analysis stay
comments even if they contain line breaks.

**Builds and MSU imports keep the previous state if something fails.** The new state is
prepared in a temporary folder and only swapped in once everything has worked. If restoring
also fails after a failed swap, the backup is left in place and the error message gives its
path; check and restore that backup before trying again. Temporary `.ofw-*` working folders and
such backups are not uploaded; the tool manifest is. Packages fetched back from the server are
only released once they've arrived in full and the SSH session has ended cleanly. A checksum
file on its own doesn't count as a package.

**Only the job that's running may release the panel again.** Every job gets its own ID,
including the tool sync. A dialog that's already open can't start a second job in
the meantime or write product data. If you close a download dialog, the lock stays in place
until its work has finished; late results no longer change the closed window.

**Partial successes and unknown states stay visible.** The log lists completed steps and
products that weren't processed any further separately. After a partial failure on the server,
its state is queried again. After you cancel, the old state is marked as unknown instead,
without opening a new connection. An error while checking the vendor's version doesn't count as
‘up to date’; the last known version stays visible, marked with `?`.

**What appears in the confirmation window is defined once, by the field catalogue `FIELDS` in
`review.py`.** For each field it specifies the section, the kind (`text`, `auswahl`, `zahl`,
`liste`, `zeilen`, `features`, `ja_nein_leer`, `datei`), the tab in the window, and, where
relevant, the installer types it belongs to. `collect()` builds the list from it, the UI picks
the right control, and `apply()` looks up how to write the value. Displaying and saving
therefore can't drift apart. A field whose label doesn't make clear what goes in it also gets
its tooltip there (`tip`); `urlRegex`, for instance, comes with one example per kind of page.
The legend for the installer types is generated from `TYPE_LABELS` in `generate.py`. A field is
identified by `section.key`, not the key alone: `[install] command` and `[uninstall] command`
are both called `command`.

**The array tables are described by the `BLOCKS` catalogue in `review.py`.**
`[[pre.registry]]`, `[[pre.command]]`, `[[post.registry]]`, `[[post.command]]`, `[[payload]]`,
and `[[property]]` are listed there with their fields, their tab, and the table columns. A block
is checked with the same functions from `generate.py` that the build uses (`registry_entries`,
`command_entries`, `own_property_entries`). `set_blocks()` leaves unchanged blocks alone, only
touches the changed lines of the others, and reads the result back with `tomllib` as a test
before writing.

**‘Can't be uninstalled’ and ‘don't remove before updating’ are two different things.**
Microsoft Edge, for example, changes its ProductCode with every release, so the framework would
uninstall it before every update. That's unnecessary; the MSI handles it by itself. Edge can
still be uninstalled, though. That's why there's `[uninstall] possible` for *can the action
achieve anything at all* and `[install] overinstall` for *does it have to be removed before an
update*. The second follows from the first (anything that can't be removed is installed over
the top) but can be set on its own. Setting both to `false` is a contradiction and stops the
build.

The kind of field also decides how it's written. A boolean goes into the file without quotes
(`possible = false`), and so does a number (`minSpaceMB = 20000`). In quotes, both would be
quietly wrong: `generate.py` doesn't do arithmetic with strings, and `resolve_uninstall()` stops
the build. If the section is missing, it's created; most `product.toml` files have no
`[uninstall]` section at all.

**Before deleting on the server, the clients are counted.** `opsi-package-manager -r` removes a
product from the depot but leaves the `ProductOnClient` records behind. Those machines then
still report it as installed, without any way of setting `uninstall`: the software stays where
it is, and opsi can no longer remove it. `product-remove.py` therefore refuses as long as any
clients are reported. The same lock applies if the number **couldn't be determined**:
‘couldn't check’ isn't the same as ‘nobody has it’.

**`opsi-package-manager` runs with `-v` when deleting.** Without `-q` or `-v` it starts a curses
interface that needs a terminal, which fails over SSH when the output is being captured. With
`-v` it writes its messages as a log instead.

**Process names without `.exe`.** `Get-Process` expects the bare name. The names are cleaned
up in Python at build time, not in the opsi script.

**Blocking programs are terminated forcibly, but with a warning first.** `Stop-Process -Force`
is `TerminateProcess`: no `WM_CLOSE`, so no ‘save changes?’ prompt either. The gentler
`CloseMainWindow()` isn't an option, because opsi-script runs as `SYSTEM` in session 0 and can't
see the windows in the user's session; `MainWindowHandle` would stay `0`. Instead,
`Sub_ofw_close_processes` names the programs and waits for up to `kill_wait_seconds` before
terminating them, which gives the user time to save. The waiting is done with `Wait-Process`,
not `sleepSeconds`: it carries on as soon as the last process has gone, so the delay is an
upper limit. If the user closes everything, nothing has to be terminated at all.

The warning goes out in two ways: as a `Message` in the opsi-script window and as an `msg.exe`
pop-up in the user's session. Either one alone isn't enough. Depending on
`action_processor_desktop`, opsiclientd draws its window on the Winlogon desktop, where the
logged-on user can't see it, and `msg.exe` doesn't exist on Windows Home. The waiting only
watches the clock; a dialog with a button (`Pause`, `stringinput`) would hang for ever on the
wrong desktop. If nobody is logged on (`Win32_ComputerSystem.UserName` is empty), there's no
waiting period: there's nothing to save, and a run during start-up shouldn't hang about. The
programs are collected in a first pass; otherwise three programs would mean three waiting
periods one after another. After terminating, the script checks again: anything still running
is reported as a failure with its name instead of a puzzling exit code.

**Three sources for the check address, no catalogue of our own.** How do you know where a
vendor publishes its current version? Evergreen, GitHub, and Chocolatey each know for part of
the software, but none of them knows for all of it. So the panel asks all three and lets you
choose. Maintaining our own list would mean doing the same work again, only worse. If one of the
three is unavailable, you enter the address by hand; none of them is a prerequisite for anything.

Searching, reading a manifest, checking an address or field, and the trial run after *Übernehmen*
(apply) all run in the background. The buttons are disabled meanwhile, and editing a field
invalidates any results still pending. Closing the dialog discards those results but doesn't
abort an HTTP request that's already under way; the job stays reserved until it has really
finished. Settings that have already been applied stay saved, and their trial run still reports
its result in the log and updates the product list after the dialog has closed.

**The vendor's version is stored, not fetched when it's needed.** The framework works in two
places: where there's internet access, and where the opsi server is. You can only ask the vendor
from the first, but the answer has to be visible in both. That's why `versioncheck.py` stores it
in `products/<id>/check.json`: small, plain text, and versioned like `probe.json`. The *Version
Hersteller* (vendor version) column only reads this file and needs no network itself. For the
same reason, the check only runs **on request**: as part of *Alles ausführen* (run everything)
it would produce nothing but timeouts on the server. Versions are compared without the package
version and without trailing zeros: the MSI says `156.0.0.0`, the vendor says `156.0`, and both
mean the same thing.

**The download address is read off a page, not pieced together.** An address with a version
number in it goes out of date with every release, and *Von URL laden* (download from URL) then
downloads the old file without any error, so nobody notices. The obvious fix would be a
`{version}` placeholder in the address. That fails because the version that gets checked has
often already been transformed (Python `3.13.15150`, Git `2.55.0.5`), and the transformation
can't be reversed. Instead, a regular expression reads the address from wherever the vendor
publishes it: the GitHub API response, the download page, or a directory listing (`urlPage`,
`urlRegex`, `urlPick`). An HTML parser wouldn't add anything that's needed here and would be
the first third-party dependency. The address is read afresh on every download. If that fails,
it's an error and not a reason to fall back on the fixed address; that silent fallback was
exactly the problem. The background is in [docs/download-adressen-hintergrund.md](docs/download-adressen-hintergrund.md).

**Regular expressions run with a time limit.** `urlRegex` and `urlUnpack` are written by the
user and run over text from somewhere else. A badly built expression can take practically for
ever, and Python's `re` module has no time limit. `regexworker.py` therefore evaluates them in a
separate process and stops it after ten seconds.

**What can't be fixed is at least made visible.** The *URL* column shows for each product
whether its address can go out of date, and for a fixed address containing a version number,
*Von URL laden* warns in the log as soon as the vendor has moved on. Every symbol in the column
has its own tooltip that starts with the symbol and says what to do. The legend on the column
header alone wouldn't help, because it can't say which version number is in this particular
address.

**A fixed version doesn't move with the file.** If a file doesn't reveal its product version,
the version is entered by hand in `[source] version`. When a new file arrives, that value stays
put: the package claims the old version, installs the new one, and at the next update the
client thinks its own version is newer than the package's and skips it. *Analysieren* therefore
suggests the vendor's version from `check.json` if the vendor has moved on **and** the file
probably contains that version, either because it arrived in this run or because it was
downloaded after the last check from an address that always delivers the latest release. For a
fixed address with a version number, it only does so if the address already points to the
vendor's version; otherwise it's delivering the old file. The comparison lives in
`panel_status.py`, not `review.py`, because the vendor's version belongs to the panel.

**The tests don't depend on `products/`.** It's your own clone, specific to the opsi server in
question, and missing from a fresh clone of this repository. The tests therefore create their own
products in a throwaway folder; the three samples under `examples/` are checked by
`test_examples.py`. Two tests guard the owner's Edge product and only run where it exists.

**opsi scripts are pure ASCII.** That way the question of encoding never comes up; German text
there is written without umlauts. `product.toml` and the documentation may contain umlauts.

---

## Tests

```bash
python -m unittest discover -s tests
```

As of November 2026 there are about 1,500 tests in 33 files:

| File | What it tests |
|---|---|
| `test_generate.py` | type table, the `$` rule, blocks, a product's own properties and `property_args`, Inno tasks, the ways a build can fail, single-line values, and payload paths |
| `test_preflight_safety.py` | the shared checks before building, downloading, analysing, and displaying: booleans written as text, spaces around the installer path, broken tables, vendor errors counted as ‘unknown’ |
| `test_versioncheck.py` | reading the vendor's answer in JSON, XML, and plain text (path, expression, replacement, edge cases), `check.json` across a failure, the three sources for the check address, vendor versus local comparison, the version suggestion for a fixed version |
| `test_panel_checkurl.py` | searching for the check address in the background, with real isolated Tk: every network path (including *Seite durchsuchen*), stale answers, closing and cancelling, errors, and job ownership |
| `test_versionsearch.py` | the version search, fully offline (the request is a parameter): comparing versions (trailing zeros, one part less, the ‘newer’ limit), what is collected and in which order, the request quota and cancelling, the guard against private addresses, anchors that mean something versus bare markup, lists by feature or with `highest`, `checkReplace` for `3_72_0` and `21.0.13+9`, JSON, XML and XHTML, the notes, plus the project's own rules (ASCII, standard library only); every proposal is re-checked with `values_from()` |
| `test_downloadurl.py` | the download address: `urlRegex` on GitHub JSON and HTML, `highest`, the single `resolve()` path (page from `urlPage` or `checkUrl`, `{version}`, no duplicate request, rule without a page), suggestions for page and expression, `check()` with and without a check address, the *URL* column and its explanations, downloading without a silent fallback, the dialog's decisions (`prefill`, `page_hint`, `plan`) |
| `test_archive.py` | installers inside a ZIP archive: choosing without guessing, `urlUnpack`, plain ZIP versus EXE with a self-extractor, extracting to exactly the target; downloading and creating a new package from an archive |
| `test_probe.py` | type detection in both encodings, block boundaries, the version from the vendor's file name (with real installer names, in both directions), and the remembered original name |
| `test_driverpackage.py` | the `treiberpaket` type end to end: type table, a complete build, reading the `.inf` (version, devices, catalogue), recognizing a ZIP archive with a self-extractor, creating a product from a folder, findings in the window |
| `test_inno.py` | setup types, components, and tasks from setups generated during the test, plus real installers if they're available |
| `test_review.py` | findings, field catalogue, writing back single lines and whole blocks, TODO reminders, preview of the installer call, image size; plus parts of the opsi scripts (installer log, detection methods, Dell BIOS) |
| `test_review_safety.py` | checked, atomic changes to `product.toml`: dependencies, block editor, encoding, line endings, simulated write conflicts |
| `test_import_safety.py` | MSU import in one go and safe product templates, including analysis comments |
| `test_msuimport.py` | accompanying files, order of sources, checksums, CBS package identity from the MSU metadata |
| `test_panel_msu.py` | MSU details bound to the target file, automatic target selection, checkpoints, manual conflicts, saving and reloading, real isolated Tk dialogs |
| `test_ofwhttp.py` | the file name a server sends (Content-Disposition, final address, percent encoding), gzip responses, proxy credentials in messages, redirects, download limits, GitHub token only for api.github.com |
| `test_logfile.py` | the logs in `logs/`: RFC 5424 records, severity and classification, blocks, action ID per thread, retention |
| `test_log_reliability.py` | error states and how they're reported, exclusive sessions in real parallel processes, active logs during rotation and process termination, readable display and export, context, CLI and launcher paths, real isolated Tk including the scroll position |
| `test_panel_safety.py` | job ownership in the panel, errors in callbacks and worker threads, server state after cancelling, connection test with a separate WSL part, `no_proxy` |
| `test_server_safety.py` | safe commands and paths on the server, `config.toml` stays local, deletion locks, empty depot, fetching complete packages only |
| `test_transport.py`, `test_transport_bundle.py` | binding the WSL source address, the removal call, archive snapshot with ownership check and rollback, manifest last, rsync command, unpacking the packages fetched back |
| `test_panel_buttons.py` | every button and menu item in the main window, triggered once with real background threads, in a throwaway repository, without network, SSH, or subprocesses; no job may hang or raise an error in the window |
| `test_framework_local.py` | `conf/framework.local.toml`: overriding just the prefix, typos and wrong types as errors, `[framework]` can't be changed locally, no silently empty prefix in the panel, entry in `.gitignore` |
| `test_examples.py` | the sample products under `examples/`: valid, matching id, no findings from the review, ASCII, nothing but `product.toml` |
| `test_products_notes.py` | the start hints for `products/`: no products, `products.toml` with `requires_framework` (compared as numbers), invalid and unreadable files |
| `test_depot_list.py` | server state, built packages, version comparison and sorting of the comparison symbols; from the panel: the order of a run, package version, server and tool sync; showing the version without git, from `.git`, and from an archive |
| `test_toolsync.py` | the tool sync on the first access to the server: once per session and server, not for the connection test, failure raises, *Hochladen* counts as the sync |
| `test_product_remove.py` | locks when deleting, how `opsi-package-manager` is called |
| `test_opsi_build.py` | `opsi-build.sh` with `--no-package` in a throwaway repository; result line and safe `--bump`, if `bash` and `python3` are available |
| `test_panel_table.py` | the product list on a real Tk tree in a hidden window: rows from `products/`, comparison symbols, sorting, server-only rows, selection |
| `test_panel_module.py` | the split itself: no module imports `tkinter` on import, the headless core doesn't know about it at all, no dialog imports the window, no function shadows a module name |

On top of that, `python bin/build/generate.py --selftest` renders every installer type and
checks the `$` rule.

What can't be tested automatically is the opsi-script code itself: it only runs on a Windows
client with opsi-script.

---

## Packages without an uninstall entry

**Windows updates** (`source.type = "msu"`) need two things that ordinary installers don't:

* detection that **doesn't** go through the uninstall registry, because an update has no
  uninstall key. For a cumulative update it's the Windows build number (`detect.targetBuild`),
  for any other `.msu` it's the CBS package identity read from the MSU (`detect.packageName`),
  with the KB number (`detect.kb`) as fallback, since a .NET rollup or a servicing stack update
  doesn't change the Windows build;
* a **two-stage process**: an update like this only takes effect after a reboot, so the script
  runs a second time afterwards and checks that it has actually arrived.

This is handled by `bin/win/msuimport.py` and the *MSU-Update verwalten* (manage MSU update)
window. It imports the `.msu` along with its release date, detection details, and checksum from
the accompanying files next to it. KB, build, date, and description belong to the chosen target
file, not to the first entry in the list. A clearly newer build in the same series becomes the
target automatically; older checkpoints don't change that. If the candidates are unknown, of
equal rank, or from different build series, you have to choose with *Als Ziel markieren* (mark
as target) yourself. File size and the order of KB numbers play no part. Your own entries are
kept, and known contradictions block the import. Details for individual files are kept after
saving and reopening too. When an MSU is analysed, the panel shows the package date you've
entered, because the file has no file version the way an EXE or MSI does; a missing date is
reported explicitly. If you're working on this, read
[docs/windows-11-updates.md](docs/windows-11-updates.md) first. It explains why DISM is used rather
than `wusa`, and why the patch level comes from `CurrentBuild` + `UBR` rather than `LCUVer`.

**Defender updates** (signatures and platform) don't leave an uninstall entry either, but their
version can be queried. That's what `detect.versionCommand` is for: a PowerShell one-liner in
`product.toml` that prints the installed version:

```toml
[detect]
versionCommand = "(Get-MpComputerStatus).AMProductVersion"
```

Skipping the check afterwards would be the most expensive shortcut of all for virus signatures:
if the update failed silently, opsi would report `installed`, and nobody would notice that the
signatures were out of date.

There's also the **`selfextract`** type for EXE files that run silently by themselves and take
no switches, and **`installshield-pftw`** for PackageForTheWeb self-extractors.

**Driver packages (.inf files)** don't have an uninstall key either. The `treiberpaket` type
adds the `.inf` and its catalogue to the Windows driver store with `pnputil`, bypassing the
vendor's setup, which often can't be run silently at all, and also checks there whether the
package is present and in which version. It's looked up by the original name of the `.inf`,
because the published name (`oem12.inf`) is different on every client. If the device isn't
connected, the driver is still staged, and that counts as a success, not an error. This hasn't
been run on a real client yet; [docs/inf-treiberpakete.md](docs/inf-treiberpakete.md) describes what the
first run needs to show.

**Dell BIOS updates** use the `delldup` type and run in two stages like a cumulative update:
stage the update, reboot (whether immediately is controlled by the `reboot_policy` property),
then compare `Win32_BIOS` with `source.version`. Before that, the script checks the
manufacturer, the power supply, and BitLocker. [docs/dell-bios-updates.md](docs/dell-bios-updates.md) explains
which test is needed on a spare machine before using it for real.

---

## Deliberately out of scope

**Drivers for the computers' own hardware**, such as chipset, network, and graphics. uib already
provides a product for this, `opsi-win-driver-update`: it deploys the drivers stored in the
driver repository of a netboot product and matches them by manufacturer and model from the
inventory. That's a separate mechanism with its own folders; there'd be nothing to build here,
only something to rebuild. How it works, what it needs, and which drivers are worth the effort
is covered in [docs/treiber-aktualisieren.md](docs/treiber-aktualisieren.md).

That doesn't include the driver for a **single device** that can be plugged into any computer,
such as a label printer or a scanner. That's an ordinary product of type `treiberpaket`; see
above.

---

# Deutsch

## Warnung

Dieses Projekt ist experimentell und im Moment eher ein Proof of Concept. Es kann also viele
Commits am Tag geben, und noch funktioniert nicht alles so, wie es soll.

Das heißt aber nicht, dass man es nicht auch produktiv einsetzen kann. ;)

## Transparenz

Große Teile der Dokumentation und des Quellcodes sind im Pair-Programming mit Claude
(claude.ai) entstanden.

## Lizenz

Copyright (C) 2026 Thorsten R.

Dieses Framework ist freie Software unter der **GNU General Public License, Version 3 oder (nach
deiner Wahl) jeder späteren Version** (`GPL-3.0-or-later`); der vollständige Text steht in
[LICENSE.txt](LICENSE.txt). Du darfst es nutzen, ändern und weitergeben, auch kommerziell. Gibst
du das Framework oder eine geänderte Fassung weiter, musst du das unter derselben Lizenz tun und
den Quelltext zugänglich machen. Es gibt **keine Gewährleistung**.

Die Lizenz gilt für dieses Repository. Die Produktbeschreibungen im getrennten Produkte-Repository
(`opsi_packagetool_products`) sind gemeinfrei (Unlicense). Die Installer, auf die sie verweisen,
gehören ihren Herstellern und stehen unter deren eigenen Lizenzen.

## Worum es geht

Ein Baukasten für opsi-4.3-Pakete: Ein neues Programm besteht nur noch aus **einer
`product.toml` und der Installerdatei**. Die ganze Logik – Erkennung, Versionsvergleich,
Deinstallation, Installation, Prüfung danach und Protokoll – liegt einmal in `common/` und ist
in jedem Paket byte-identisch.

**Du willst ein Paket bauen?** Beginne mit der [Anleitung zum Paketieren](docs/pakete-erstellen.md#deutsch).
Das [Dokumentationsverzeichnis](docs/README.md#deutsch) führt zu Einrichtung, Fehlersuche und
Spezialthemen. Dieses README beschreibt, wie das Framework funktioniert.

---

## Randbedingungen für dieses Projekt

- Nur **Windows x64**, installiert wird immer für **alle Benutzer**.
- Die Installerdatei hat **keine Versionsnummer im Namen**, und bei EXE-Installern kann sich
  der **Installertyp von Release zu Release ändern**.
- Die Clients haben **kein Internet**.
- Ein Programm kann schon **ohne opsi installiert** sein.
- Ein Paket darf **nie `installed` melden**, wenn die Installation fehlgeschlagen ist.

---

## Aufbau des Repositorys

```
common/            das eigentliche Framework
  CLIENT_DATA/     setup/uninstall.opsiscript, declarations, ofw-*.opsiinc
                   (kennen keinen Installertyp – der kommt aus
                   product.opsiinc)
  OPSI/            preinst/postinst, properties.d/standard.toml
examples/          drei fertige Beispielprodukte (msi, inno, msu) zum Anfangen
products/          NICHT Teil dieses Repositorys: dein eigener Klon, hier
                   ignoriert (docs/pakete-erstellen.md, „Eigene Produkte“); darin hält
                   products/<id>/ product.toml, probe.json, version.json,
                   check.json, files/, payload/
conf/              framework.toml: Projektname, Version, Präfix, Depot-Pfad;
                   framework.local.toml: lokale Abweichungen, wird übertragen;
                   config.example.toml: Vorlage für die lokale config.toml
                   (beide lokalen Dateien sind ignoriert; config.toml bleibt lokal)
opsi_panel.pyw     Windows-Panel per Doppelklick starten
git-stand.txt      Platzhalter; „git archive" setzt Hash und Datum ein
                   (export-subst in .gitattributes)
bin/win/           Windows: fetch, probe, inno, review, newproduct, msuimport,
                   transport, ofwhttp, versioncheck (Herstellerversion),
                   versionsearch (Prüfregel aus einer bekannten Version
                   ableiten), downloadurl (Download-Adresse ermitteln), archive
                   (Installer im ZIP-Archiv), regexworker (reguläre
                   Ausdrücke mit Zeitlimit), logfile (Protokoll)
                   Das Panel in Schichten: opsi_panel.py baut das Fenster,
                   panel_status (was vorliegt), panel_runner (was getan
                   wird, auch --cli), panel_widgets (Bausteine),
                   panel_table (Produktliste), panel_review,
                   panel_package, panel_msu, panel_checkurl,
                   panel_downloadurl, panel_remove (die Dialoge);
                   Starter sync.ps1
bin/build/         Ubuntu: generate.py, opsi-build.sh, depot-list.py,
                   product-remove.py, archive_sync.py (nimmt das
                   Archiv auf dem Server entgegen)
docs/              Dokumentationsverzeichnis, Paketanleitung und Fachthemen
  review/          offene Punkte aus dem Code-Review, Prompts für weitere Reviews
maintenance/       Hilfsskripte für den opsi-Server, nicht Teil des Frameworks
                   (Clients anlegen, {crypt}-Kennwörter, Netboot-Produkte
                   entfernen); siehe docs/opsi-server-wartung.md
tests/             automatische Tests für die Windows- und die Build-Seite
build/             wird erzeugt, nicht versioniert
dist/              vom Server zurückgeholte Pakete, nicht versioniert
logs/              Protokolle des Panels, eine Datei pro Sitzung,
                   Syslog-Format (RFC 5424); nicht versioniert
```

### Was wo läuft

| Schritt | Wo | Werkzeug |
|---|---|---|
| Herunterladen | Windows | `bin/win/fetch.py` – von einer festen Adresse oder von einer, die es vorher auf einer Seite des Herstellers abliest (`urlRegex`) |
| Herstellerversion abfragen | Windows | `bin/win/versioncheck.py` → `check.json` |
| Prüfregel auf einer Herstellerseite aus einer bekannten Version finden (*Seite durchsuchen*) | Windows | `bin/win/versionsearch.py` – jeder Vorschlag wird mit dem Code von `versioncheck.py` bestätigt, bevor er erscheint |
| Download-Adresse ermitteln (`urlPage`, `urlRegex`, `urlPick`) | Windows | `bin/win/downloadurl.py` – derselbe Ablauf für Laden, Prüfen, Dialog und Kommandozeile |
| Installer aus einem ZIP-Archiv holen (`urlUnpack`) | Windows | `bin/win/archive.py` |
| Installerdatei analysieren | Windows | `bin/win/probe.py` → `probe.json` |
| Windows-Updates übernehmen | Windows | `bin/win/msuimport.py` |
| Bauen und Paketieren | Ubuntu 24.04 | `bin/build/opsi-build.sh` → `generate.py` |
| Stand auf dem Server abfragen | Ubuntu | `bin/build/depot-list.py` |
| Produkt vom Server entfernen | Ubuntu | `bin/build/product-remove.py` |
| Bedienung | Windows | `bin/win/opsi_panel.py`, per Doppelklick: `opsi_panel.pyw` |
| Neues Produkt anlegen | Windows | `bin/win/newproduct.py` |

Analysiert wird unter Windows, weil es dort die nötigen Schnittstellen gibt: `msi.dll` für
MSI-Datenbanken (ProductVersion, ProductCode, Feature-Tabelle) und `version.dll` für den
Versionsblock einer EXE, beides über `ctypes` und ohne pywin32. Der opsi-Server braucht dadurch
**keine** zusätzlichen Pakete; `tomllib` aus Python 3.12 reicht. Zwei Fälle liest `probe.py`
als ganz normale Dateien: die `.inf` eines Treiberpakets (Version aus `DriverVer`, Klasse,
Geräte, Katalog) und ein ZIP-Archiv mit vorangestelltem Entpacker. Das ist kein Installer, und
statt „Typ nicht erkannt“ steht dann da, was drinsteckt.

`probe.json` verbindet beide Seiten. Sie wird mitversioniert, und der Build bricht ab, wenn sie
nicht zur vorhandenen Installerdatei passt (verglichen werden Name und Größe). So fällt der Fall
„neue Version abgelegt, `probe.py` vergessen“ auf.

Außerdem steht darin, wie die Datei beim Hersteller heißt. Im Repository hat sie über alle
Versionen denselben Namen, beim Hersteller steckt die Version fast immer im Namen. Liefert die
Datei selbst keine brauchbare Version (ein selbstentpackender Rahmen meldet seine eigene), ist
das der letzte Anhaltspunkt: Das Fenster nach *Analysieren* trägt ihn als Vorschlag ins Feld
*Version* ein. Gespeichert wird er erst mit *Übernehmen*, denn eine falsche Paketversion wäre
schlimmer als gar keine.

Dasselbe Feld wird auch vorbelegt, wenn eine von Hand eingetragene Version hinter einer neuen
Datei zurückbleibt – siehe *Eine fest eingetragene Version zieht nicht von selbst mit* weiter
unten.

---

## Was ein Paket auf dem Client macht

`setup.opsiscript` ist ein reiner Ablaufplan und weiß nichts über einzelne Produkte:

```
Sub_ofw_init              Properties lesen, abgeleitete Werte bilden
Sub_ofw_preflight         64 Bit, Windows-Build, Plattenplatz, Datei vorhanden,
                          ausstehender Neustart, blockierende Prozesse
Sub_ofw_detect            vorhandene Installation suchen
Sub_ofw_decide            entscheiden: installieren / entfernen und installieren / überspringen
Sub_ofw_product_property_args  nur beim Installieren: [install] property_args aus
                          den eigenen Properties bilden; leere Pflicht-Property -> Fehler
Sub_ofw_pre_install       nur beim Installieren: [[pre.registry]], [[pre.command]]
Sub_ofw_uninstall_existing
Sub_ofw_install           Installer starten; mit [install] environment über cmd.exe
Sub_ofw_verify_install    noch einmal suchen – schlägt das fehl, endet das Paket mit Fehler
Sub_ofw_post_install      Payload, Auto-Update aus, Icon, Registry aus [[post.registry]]
Sub_ofw_product_post_commands  [[post.command]] – mit when = "always" auch nach einem Fehler
Sub_ofw_write_marker
Sub_ofw_finish            Zusammenfassung, Neustartverhalten
```

### Erkennung, egal mit welchem Installer

`ofw-detect.opsiinc` sucht in dieser Reihenfolge:

1. **Erkennung ohne Uninstall-Eintrag**, wenn `detect_mode` bzw. `detect.mode` gesetzt ist:
   über die Windows-Buildnummer (`osbuild`, kumulative Updates), die CBS-Paketidentität
   (`package`) oder die KB-Nummer (`kb`, andere `.msu`) oder die BIOS-Version (`bios`, Dell-Firmware)
2. **Versionsbefehl** aus `detect.versionCommand`, falls gesetzt: eine PowerShell-Zeile für
   Programme ohne Uninstall-Eintrag, etwa Defender-Updates. Ein Installertyp kann ihn
   mitbringen (`detect_command`); so wird ein Treiberpaket im Treiberspeicher von Windows
   gesucht
3. bekannter MSI-ProductCode → direkt in der Registry
4. `DisplayName`-Muster in **beiden** Uninstall-Zweigen der Registry (64 Bit und WOW6432Node)
5. als Rückfall: die Programmdatei auf der Platte (`getFileInfoMap`)
6. der opsi-Marker – für Pakete ohne Installer (`type = "files"`)

Die Stufen 3 bis 5 sind der Normalfall. Weil die Uninstall-Registry unabhängig vom Installertyp
gefüllt wird, übersteht die Erkennung einen Wechsel von NSIS zu Inno zu MSI. Beim Aktualisieren
muss dann nur `source.type` angepasst werden, und `probe.py` sagt von sich aus Bescheid, wenn das
nötig ist.

Die Stufen 1 und 2 gibt es, weil manche Programme einfach keinen Uninstall-Eintrag hinterlassen.
Ein Paket ganz **ohne** Erkennungsweg lässt sich zwar bauen, endet aber auf jedem Client mit
`failed`, weil die Prüfung nach der Installation nichts findet. `review.py` meldet das deshalb
schon vorher als Fehler.

### Entscheidungstabelle

Ein Marker unter `HKLM\SOFTWARE\opsi.org\products\<id>` zeigt, ob eine Installation von opsi
stammt oder nicht.

| Zustand | Was bei `existing_install = version_check` passiert |
|---|---|
| nichts gefunden | installieren |
| installierte Version älter als verlangt | entfernen, dann installieren |
| gleiche Version, Marker vorhanden | überspringen |
| gleiche Version, kein Marker | überspringen, Marker nachtragen, Warnung |
| installierte Version neuer als verlangt | überspringen, Warnung (Downgrade nur mit `force`) |
| Version nicht ermittelbar | entfernen, dann installieren |

### Fehlerbehandlung

- `ExitOnError = false` und `ScriptErrorMessages = false`: Fehler behandelt das Framework
  selbst, auf dem Client erscheinen keine Dialoge.
- **`isFatalError` steht nur ganz am Ende**, in `Sub_ofw_finish`. Laut opsi-script-Handbuch
  wird danach nichts mehr ausgeführt. `Sub_ofw_fail` merkt sich deshalb nur den Fehler, und
  das Skript läuft über seine `if $OfwFailed$`-Abfragen bis zum Schluss weiter. Aufräumen, die
  Ergebniszeile und `[[post.command]]` mit `when = "always"` laufen also auch nach einem
  Fehler. Gemeldet wird der erste Fehler.
- Exitcodes werden an **einer** Stelle bewertet: `Sub_ofw_check_exitcode` liefert `ok`,
  `reboot` oder `fatal`. Welche Codes einen Neustart bedeuten und welche „es gab nichts zu
  tun“, steht in der Typtabelle – bei den meisten Typen 3010 und 1641, beim Dell-DUP dagegen
  2, 6 und 14. Dort stehen auch Codes, die bei einem Typ **immer** Erfolg bedeuten
  (`ok_codes`), samt Erklärung: beim Treiberpaket etwa 259, „kein passendes Gerät
  angeschlossen“. Die Erklärung steht im Log neben dem Code, nicht nur die nackte Zahl.
- Die häufigsten Codes werden je Typ in Klartext übersetzt (MSI 1603, 1618, 1619, 1624,
  1638 …; Inno; NSIS; delldup; DISM; pnputil).
- Schlägt etwas fehl, hängt `Sub_ofw_dump_installer_log` die letzten 60 Zeilen des
  Installer-Logs ins opsi-Log. Für die Fehlersuche braucht man dann keinen Zugriff auf den
  Client.
- **Prüfung nach der Installation**: Danach wird noch einmal gesucht. Ist das Produkt nicht zu
  finden, endet das Skript mit `isFatalError`. Ein stiller Fehlschlag kann so nicht als
  `installed` durchgehen.

---

## Einen neuen Installertyp hinzufügen

Alle Schalter für den stillen Modus stehen in **einer** Tabelle: `INSTALLER_TYPES` in
`bin/build/generate.py`. Ein neuer Typ ist ein weiterer Eintrag:

```python
"wix": {
    "install": '"{installer}" /quiet /norestart',
    "runtime_args": ("extra",),
    "uninstall_args": "/uninstall /quiet /norestart",
},
```

Dazu kommen optionale Felder mit Vorgabewerten. Sie stehen nur bei den Typen, die davon
abweichen:

| Feld | Vorgabe | Wofür |
|---|---|---|
| `reboot_codes` | `(3010, 1641)` | Exitcodes, die keinen Fehler, sondern einen angeforderten Neustart bedeuten |
| `skip_codes` | `()` | „es gab nichts zu tun“ – kein Fehler, aber es wurde auch nichts installiert |
| `needs_installer` | `True` | `files` verteilt nur `payload/` und hat überhaupt keine Installerdatei |
| `copy_source_dir` | `False` | der ganze Ordner `files/` kommt ins Paket statt nur der einen Datei – für die Checkpoint-Kette bei Windows-Updates. `"tree"` nimmt auch Unterordner mit (Treiberpaket) |
| `ok_codes` | `()` | Exitcodes, die bei diesem Typ **immer** Erfolg bedeuten, zusätzlich zu `[install] exitCodesOk` |
| `code_notes` | `{}` | was ein Erfolgscode bei diesem Typ bedeutet – steht am Client im Log neben dem Code |
| `detect_command` | `""` | Vorlage für `detect.versionCommand`, solange `product.toml` keinen eigenen nennt |
| `uninstall_script` | `""` | PowerShell zum Entfernen, solange `uninstall.command` leer ist; läuft als `-EncodedCommand` |
| `overinstall` | ergibt sich aus `removable` | Vorgabe für `install.overinstall`, wo sie sich nicht aus `removable` ergibt |
| `label` | aus `TYPE_LABELS` | Klartextname für die Oberfläche (Mouse-over-Text am Feld *Installertyp*) |
| `detect_mode` | `""` | `"osbuild"` schaltet auf Erkennung über die Windows-Buildnummer um |
| `reboot_style` | `"end"` | `"immediate"` lässt den ActionRequest stehen, damit das Skript nach dem Neustart nachprüfen kann |
| `version_required` | `False` | die Datei trägt keine Version, `[source] version` ist Pflicht |
| `removable` | `True` | `False` für Produkte, bei denen *Deinstallieren* nichts bewirken kann: Die Aktion meldet dann ehrlich einen Fehlschlag, und beim Aktualisieren wird drüberinstalliert statt vorher entfernt |
| `removal_note` | `""` | die Begründung dazu im Log |
| `environment` | wie `needs_installer` | ob `[install] environment` erlaubt ist. `False` bei `msi`, `advancedmsi` und `msu`: Dort läuft die Installation nicht im aufgerufenen Prozess |
| `environment_note` | `""` | die Begründung dazu in der Fehlermeldung beim Bauen |

So steht auch die *Bedeutung* der Rückgabewerte und das Verhalten beim Neustart in derselben
Tabelle wie die Schalter, statt fest im opsi-Skript verdrahtet zu sein.

`detect_mode`, `removable` und `removal_note` sind **Vorgaben, keine Festlegungen**:
Entscheidend sind `detect.mode`, `uninstall.possible` und `uninstall.note` in `product.toml`.
Der Dateityp sagt eben nicht alles. Eine `.msu` kann ein kumulatives Update sein oder ein
.NET-Rollup, und die Defender-Plattform ist eine ganz normale selbstentpackende EXE, die sich
trotzdem nicht entfernen lässt.

Vier Typen nutzen das:

- **`delldup`**: Bei einem Dell Update Package bedeutet nicht 0 Erfolg, sondern **2**. Die EXE
  flasht nicht selbst, sondern legt die Firmware für den nächsten Start (POST) bereit. Siehe
  [docs/dell-bios-updates.md](docs/dell-bios-updates.md).
- **`msu`**: Windows-Updates wirken erst nach dem Neustart. Siehe
  [docs/windows-11-updates.md](docs/windows-11-updates.md).
- **`installshield-pftw`**: ein PackageForTheWeb-Entpacker um eine InstallShield-Installation.
  Er kennt `/v` nicht; sein `/s` macht nur ihn selbst still, Schalter für das innere
  `setup.exe` gehören hinter `/a`.
- **`treiberpaket`**: Treiberpaket (.inf-Dateien). Kein Setup, sondern `pnputil` in den
  Treiberspeicher von Windows. Dafür bringt der Typ vier Tabelleneinträge mit, die sonst keiner
  braucht: `ok_codes` (259 = kein Gerät angeschlossen, trotzdem Erfolg) mit `code_notes` (was
  der Code bedeutet, steht am Client im Log), `detect_command` und `uninstall_script`
  (Nachsehen und Entfernen über den Originalnamen der `.inf`) sowie `copy_source_dir = "tree"`
  (der ganze Ordner samt Unterordnern). Siehe [docs/inf-treiberpakete.md](docs/inf-treiberpakete.md).

Optional kommt noch eine Signatur in `MARKERS` in `bin/win/probe.py` dazu, damit `probe.py`
merkt, wenn sich der Installertyp beim Aktualisieren ändert. Jeder Marker wird in **beiden**
Kodierungen gesucht, ASCII und UTF-16, denn Zeichenketten aus Ressourcen liegen in
Windows-Programmdateien fast immer als UTF-16 vor. An den opsi-Skripten muss man **nichts**
ändern.

Danach prüfen:

```bash
python bin/build/generate.py --selftest
```

**Worauf das Ganze beruht:** opsi-script ersetzt Variablen in Sektionstexten in *einem*
Durchgang. Stünde in einer Variablen wieder ein `$...$`, bliebe es unersetzt – und zwar
unbemerkt, denn im Log sähe die Kommandozeile fast richtig aus. Die Tabelle darf deshalb nur
Konstanten (`%ScriptPath%`, `%opsiLogDir%`) und feste Werte erzeugen. Alles, was von Properties
abhängt, gehört in `runtime_args` und wird auf dem Client als bereits aufgelöster *Wert*
angehängt. `check_no_variables()` bricht den Build ab, falls doch ein `$` durchrutscht. Dieselbe
Prüfung gilt für `detect.versionCommand`.

Zeilenumbrüche, Steuerzeichen (C0 außer TAB) und DEL in einzeiligen Werten werden abgelehnt,
nicht stillschweigend entfernt. Bei `Set`-Zuweisungen nennt die Fehlermeldung die betroffene
Variable, etwa `$InstallerArgs$`, und den Zeichencode. Bewusst mehrzeilige Skripte in
`pre.command.run` und `post.command.run` funktionieren weiterhin, über den kodierten
PowerShell-Aufruf.

Bewusst nicht aufgenommen, weil sie eigene Code-Pfade bräuchten: **MSIX/APPX** (steht nicht in
der Uninstall-Registry, braucht `Get-AppxProvisionedPackage`), **PortableApps** (kein Installer,
sondern Entpacken plus Verknüpfung), **Qt Installer Framework** (nur mit mitgeliefertem
Steuerskript) und **Winget** (braucht Internet auf dem Client). Für alles andere reicht
`type = "generic"` mit `install.command`.

Für das reine Verteilen von Dateien ohne Installer gibt es `type = "files"` mit
`[[payload]]`-Einträgen, siehe [docs/pakete-erstellen.md](docs/pakete-erstellen.md), Abschnitt 5. Payload-Quellen liegen immer
relativ unter `products/<id>/payload/`; absolute Pfade, Laufwerksangaben und `..` sind nicht
erlaubt. Symbolische Links und Verzeichnisverknüpfungen (Junctions) werden im ganzen
Payload-Baum abgelehnt, auch in Unterordnern, die gar nicht ausgewählt sind.

Vorsicht bei SetupFactory, InstallAware und Wise: Deren stiller Modus funktioniert nur, wenn
der Hersteller ihn beim Bauen des Installers eingeschaltet hat. Ein eigener Typ dafür würde
etwas versprechen, das er nicht halten kann; die Prüfung nach der Installation fängt diese
Fälle ab.

---

## Warum manches so gelöst ist

**Das Framework steckt in jedem Paket, ein gemeinsames Bibliotheksprodukt gibt es nicht.** Die
Clients haben kein Internet, jedes Paket muss für sich allein funktionieren, und ein Rollback
darf sich nicht auf andere Produkte auswirken.

**`Sub`-Sektionen statt `DefFunc`.** Sub-Sektionen teilen sich die globalen Variablen – keine
Fragen nach der Sichtbarkeit, keine Abhängigkeit davon, wie `importlib` mit Pfaden umgeht. Die
Aufteilung in Module übernimmt `include_append`: Jede `ofw-*.opsiinc` wird ans Ende des Skripts
angehängt. Die `include_append`-Zeilen stehen bewusst **vor** dem ersten Aufruf.

**Unglaubwürdige Versionen brechen den Build ab, statt nur eine Warnung auszulösen.**
Selbstentpackende Installer (Firefox: `InternalName = 7zS.sfx`) melden in ihren
Dateieigenschaften die Version der Hülle, nicht die des Programms. Eine solche Paketversion wäre
schlimmer als gar keine: Das Produkt würde einmal installiert und danach für immer als „neuere
Version schon installiert“ übersprungen – Updates kämen nie an. `probe.py` erkennt den Fall, und
`generate.py` baut erst, wenn `source.version` gesetzt ist.

**`newproduct.py` leitet `detect.displayName` aus der MSI ab.** Windows trägt in die
Uninstall-Registry `ARPDISPLAYNAME` ein oder, wenn es das nicht gibt, `ProductName`. Diese Regel
wird nachgebildet, die Versionsangabe abgeschnitten und ein `*` angehängt. Damit ist gerade das
Feld schon ausgefüllt, das die Anleitung als einzige echte Hürde nennt. Aus einer EXE lässt es
sich nicht ableiten; dort bleibt ein TODO stehen, und das Paket scheitert später mit einer
klaren Meldung, statt still das Falsche zu tun.

**`files` ist kein Installertyp, sondern steht dafür, dass es keinen Installer gibt.** Der Typ
nutzt dieselbe Mechanik wie alle anderen – Vorprüfung, Entscheidungstabelle, Marker,
Neustartverhalten – und unterscheidet sich nur an drei Stellen: Installieren heißt hier
Kopieren, erkannt wird nur über den opsi-Marker (einen Uninstall-Eintrag gibt es nicht), und
geprüft werden die Zieldateien statt eines Exitcodes. Die Liste der verteilten Dateien entsteht
beim Bauen und kommt mit ins Paket. So entfernt die Deinstallation genau die eigenen Dateien und
nicht das ganze Zielverzeichnis.

**`copy_to_local` biegt den Pfad erst zur Laufzeit um.** Im Installeraufruf ist der Pfad fest
eingebaut (`%ScriptPath%` + `\files\` + Dateiname), weil eine Variable in einem Variablenwert
nicht ersetzt würde. Die lokale Kopie wird deshalb nicht beim Bauen berücksichtigt, sondern per
`stringReplace` in der fertigen Kommandozeile – beide Seiten werden beim `Set` gleich aufgelöst
und passen dadurch zusammen. Den Platzbedarf für die Kopie berechnet der Build aus der echten
Dateigröße, damit im opsi-Skript nicht gerechnet werden muss.

**Das Produkt-Präfix steht an genau einer Stelle.** `conf/framework.toml` legt fest, was allen
opsi-Produkt-IDs vorangestellt wird. Die Verzeichnisse unter `products/` und die `id` in
`product.toml` bleiben davon unberührt; `generate.py` setzt das Präfix beim Bauen. Der Filter
für die Depot-Abfrage kommt so aus derselben Quelle und kann nicht auseinanderlaufen, und ein
neues Präfix ist eine geänderte Zeile statt einer großen Umbenennung. In derselben Datei stehen
auch Projektname und Version, die das Panel im Fenstertitel zeigt. Ein eigenes Präfix, das nicht
im Repository stehen soll, gehört in `conf/framework.local.toml`; Panel und Generator lesen beide
Dateien über dieselbe Funktion (`generate.load_framework()`).

**Der Stand auf dem Server kommt aus zwei Quellen.** Für das Depot fragt
`bin/build/depot-list.py` `opsi-cli --output-format json package list` ab und filtert nach dem
Präfix. Das ist dieselbe Quelle, die auch die WebGUI benutzt, und sie unterscheidet „nicht da“
von „nicht lesbar“. Außerdem liest das Skript das per *Hochladen* übertragene Repository auf dem
Server, nach derselben Regel wie das Panel, und sieht unter `build/<id>/` nach, ob für diesen
Stand schon ein `.opsi`-Paket gebaut ist. Die Produktliste zeigt so die Stände lokal, Server,
Depot und `dist/` nebeneinander, dazwischen jeweils ein farbiges Zeichen, wie der linke zum
rechten steht. Davor stehen die Version beim Hersteller und die Spalte *URL*, die nicht zu dieser
Kette gehören. Eingefärbt wird nur die einzelne Zelle; das geht erst ab Tk 9 (`tag cell`), mit
älterem Tk bleibt das Zeichen schwarz.

Der Werkzeugabgleich ist nicht ans Öffnen des Panels gebunden. Beim ersten Serverzugriff eines
Runner-Laufs je Sitzung und Ziel werden `bin/`, `common/`, `conf/framework.toml` und eine vorhandene
`conf/framework.local.toml` abgeglichen, Produkte werden dabei nicht übertragen. Weitere Zugriffe
derselben Sitzung verwenden den gemerkten Abgleichsstand für dieses Ziel.

Beim Bauen bereitet `generate.py` die Ausgabe unter einem temporären `.ofw-build-*`-Verzeichnis
vor. Das bisherige `build/<id>/` wird erst nach erfolgreichem Bau und Paketieren gegen das
fertige Staging-Verzeichnis ausgetauscht. Scheitert der Austausch, wird der bisherige Stand
wiederhergestellt, wenn das möglich ist. Ein fehlgeschlagener Wiederherstellungsversuch nennt
den aufbewahrten Sicherungspfad.

Das **Datum**, wann zuletzt eingespielt wurde, steht im Protokoll und kommt zwangsläufig aus dem
Dateisystem: `ProductOnDepot` kennt nur `productId`, `productType`, `productVersion`,
`packageVersion`, `depotId` und `locked`. Einen Zeitstempel hat das Datenmodell von opsi nicht;
genommen wird deshalb die Änderungszeit des Produktverzeichnisses auf dem Depot.

**`ofwhttp.py` heißt nicht `http.py`.** Ein Modul namens `http` im selben Verzeichnis würde das
gleichnamige Modul der Standardbibliothek verdecken und `urllib` lahmlegen.

**`urllib` statt `requests`.** `urllib` liest unter Windows über `getproxies_registry()` den
Systemproxy aus der Registry – dieselbe Einstellung wie im Browser. `requests` wertet nur
Umgebungsvariablen aus und würde einen eingestellten Systemproxy übergehen.

**`BatchMode=yes` und `PasswordAuthentication=no` bei jedem SSH-Aufruf.** Eine grafische
Oberfläche hat kein Terminal. Ohne diese Optionen würde `ssh` unsichtbar auf eine
Passworteingabe warten, und es sähe so aus, als hinge das Panel. So kommt sofort eine
verständliche Meldung.

**Eigene Quelladresse für rsync aus WSL (optional).** `[server] wsl_source_ip` bindet den
SSH-Aufruf innerhalb von WSL an eine bestimmte lokale IP-Adresse. Ohne den Eintrag wählt das
Betriebssystem wie gewohnt; Routen und die normalen Windows-Verbindungen bleiben unverändert.
Beim rsync-Weg prüft der Verbindungstest im Panel Windows-SSH und WSL-SSH getrennt,
einschließlich rsync auf beiden Seiten. Er startet dabei keinen Abgleich und kopiert keine
Schlüssel. Mehr dazu in [docs/pakete-erstellen.md](docs/pakete-erstellen.md#23-konfiguration-anlegen).

**Eine SSH-Verbindung pro Arbeitsschritt, nicht pro Produkt.** Hochladen, Bauen und Einspielen,
Abholen und Aufräumen laufen für alle ausgewählten Produkte jeweils in einem einzigen Aufruf.
Eine offene Verbindung wiederverwenden (`ControlMaster`) kann das OpenSSH von Windows nicht,
deshalb wird gebündelt: Das Archiv geht über die Standardeingabe genau der Verbindung, die es
auspackt, die Pakete kommen als tar-Strom zurück, und `opsi-build.sh` bekommt alle Produkte auf
einmal und meldet in seiner letzten Zeile (`OFW-ERGEBNIS erfolgreich=… fehlgeschlagen=…`), welche
geklappt haben. Auf dem Archivweg prüft der mitgeschickte Python-Empfänger zuerst den
vollständigen gzip-Strom und die Werkzeuge in einem Arbeitsverzeichnis im Repository. Erst danach
übernimmt er den neuen Stand, mit Rücksicherung, falls beim Schreiben etwas schiefgeht; der
Merkzettel der Werkzeuge kommt zuletzt. rsync arbeitet weiterhin mit `--delay-updates`.

**Der Archiv-Abgleich ersetzt die ausgewählten Produkte vollständig.** Alte Dateien und solche,
die es nur auf dem Server gibt, verschwinden aus diesen Produktordnern. Nicht ausgewählte
Produkte bleiben samt ihren Metadaten unverändert. Beim vollständigen Abgleich bleiben Produkte,
die es nur auf dem Server gibt, erhalten und werden gemeldet. Weggefallene Werkzeuge werden nur
entfernt, wenn ihr Inhalt noch zum bisherigen Merkzettel passt; unbekannte oder auf dem Server
geänderte Werkzeuge bleiben stehen. Andere Dateien im Repository werden aktualisiert, aber nicht
pauschal gespiegelt oder gelöscht. Build-Ausgaben, Paketablagen, Logs und die lokale
`config.toml` mit den Zugangsdaten sind davon nicht betroffen. Mehr zu Sicherungen und Sperren
in [docs/pakete-erstellen.md](docs/pakete-erstellen.md#4-eine-neue-version-einspielen).

**Die Paketversion wird lokal erhöht, vor dem Hochladen.** `opsi-build.sh --bump` ändert nur die
Kopie auf dem Server, und das nächste Hochladen würde sie wieder überschreiben. Ein Durchlauf hat
außerdem eine feste Reihenfolge: erst alles auf dem Windows-Rechner für alle Produkte, dann
einmal hochladen, dann der Server. So landet eine gerade geladene Datei noch im selben Durchlauf
auf dem Server. Panel und Shell erhöhen die Version mit derselben geprüften Schreiblogik. Lässt
sich die Paketversion nicht sicher erhöhen, gilt das Produkt als fehlgeschlagen und wird nicht
gebaut – es gibt also keine Warnung mit anschließendem Weitermachen. Produkte, die man im
Analysefenster bewusst überspringt, werden getrennt von den Fehlern gezählt und nehmen an keinem
weiteren Schritt teil. Schon gespeicherte Produkt- oder Analysedaten werden dadurch nicht
zurückgenommen.

**Das Panel gleicht die Werkzeuge beim ersten Zugriff auf den Server ab, nicht beim Start.**
`bin/`, `common/`, `conf/framework.toml` und `conf/framework.local.toml` gehen auf den Server, sobald sie
sich vom dortigen Merkzettel unterscheiden – Produkte nicht. Dabei werden auch unveränderte Werkzeuge entfernt, die laut
bisherigem Merkzettel weggefallen sind; auf dem Server angepasste alte Werkzeuge bleiben mit
einer Warnung stehen. *Paket bauen* und *Serverstand abrufen* führen Skripte aus diesem
Repository auf dem Server aus, und eine ältere Fassung dort würde still falsche Ergebnisse
liefern. Der Server kann in einem anderen Netz liegen als dort, wo Versionen geprüft und Installer
geladen werden; deshalb ruft das Panel ihn beim Start nicht an: Versionen prüfen, Laden und
Analysieren berühren den Server nie, ebenso wenig *Verbindung testen* und *Public Key anzeigen*.
Der Abgleich läuft einmal je Sitzung und Server, zu Beginn des ersten Auftrags, der den Server
braucht. Scheitert er, scheitert dieser Auftrag mit dem Grund – er arbeitet nicht mit alten
Skripten weiter –, und der nächste Auftrag versucht es erneut. *Hochladen* bringt die Werkzeuge
mit und zählt als Abgleich.

**„Info → Version anzeigen“ braucht kein git.** Die Version kommt aus `conf/framework.toml`, der
genaue Stand aus der ersten Quelle, die etwas liefert: `git-stand.txt` in einem entpackten
`git archive` (git trägt dort beim Packen Hash und Datum ein, im Repository steht nur ein
Platzhalter), sonst `git` selbst – als einzige Quelle weiß es auch von lokalen Änderungen –,
sonst die Dateien unter `.git` (`HEAD`, `refs/`, `packed-refs`) auf einem Rechner ohne git.
Fehlt alles, steht nur die Version da. Die git-Aufrufe laufen mit `CREATE_NO_WINDOW`, sonst
würden unter `pythonw` kurz Konsolenfenster aufblitzen.

**Protokollanzeige und Sitzungsdatei sind getrennt.** In der Anzeige stehen Uhrzeit, Stufe
und, soweit bekannt, Produkt und Aktion; Folgezeilen bleiben eingerückt. Wer nach oben scrollt,
behält seine Position, bis er wieder ganz unten ist. *Anzeige leeren* leert nur die Anzeige.
*Protokoll speichern* exportiert den angezeigten Text über einen Speichern-Dialog mit
eindeutigem Namensvorschlag; vorhandene Dateien werden nicht überschrieben. Die Sitzungsdateien
bleiben im RFC-5424-Format.

Jede Sitzung bekommt eine eigene Datei. Je Präfix (`panel` bzw. `cli`) bleiben die 30 neuesten
abgeschlossenen Logs und alle noch laufenden Sitzungen erhalten. Schlägt das Anlegen, Schreiben,
Leeren des Puffers oder Schließen fehl, sieht man das: im Panel als dauerhafter Hinweis
außerhalb des einklappbaren Protokollbereichs, bei CLI-Läufen auf stderr. Der Auftrag läuft
trotzdem weiter. Eine defekte Protokolldatei wird weder stillschweigend neu geöffnet noch durch
eine Ersatzdatei ersetzt, die so tut, als fehle nichts. Die Anzeige bleibt benutzbar. Mehr zu
Export, Sperrdatei und Grenzen in [docs/pakete-erstellen.md](docs/pakete-erstellen.md#10-wenn-etwas-schiefgeht).

**Die Oberfläche fasst kein Widget aus einem Arbeitsthread an.** Arbeitsthreads legen nur
Nachrichten in eine `queue.Queue`, und ein `after`-Timer im Hauptthread holt sie ab. Tk ist
nicht threadsicher.

Zwei Fenster müssen aber in die *andere* Richtung arbeiten: Der Arbeitsthread braucht eine
Antwort, bevor er weitermachen kann – beim Bestätigungsfenster nach dem Analysieren und bei der
Rückfrage vor dem Löschen auf dem Server. Beide legen deshalb ein `(kennung, …, Event, Kasten)`
in dieselbe Queue und warten auf das `Event`. Das Fenster entsteht im Hauptthread, legt die
Antwort in den Kasten und setzt das `Event`. Auch das Schließen über das Kreuz zählt ausdrücklich
als Antwort, sonst würde der Arbeitsthread ewig warten.

**Der Abgleich nach dem Analysieren steckt in `review.py`, nicht in der Oberfläche.** Eine
Prüfung, die nur beim Klicken greift, ist keine: `--cli` muss ohne Aufsicht laufen und darf kein
Fenster öffnen. Deshalb berechnet `review.py` die Befunde ganz ohne Tk; die Oberfläche zeigt sie
in einem Fenster an, der kopflose Betrieb schreibt dieselben Zeilen ins Protokoll.

Fälle, in denen Weitermachen garantiert schiefgeht – ein `addLocal` mit unbekanntem Feature, eine
unbrauchbare Version, ein fehlendes `install.command` bei `generic` –, prüft zusätzlich
`generate.py` und **bricht den Bau ab**. Die Absicherung hängt also nicht davon ab, ob jemand das
Fenster gelesen hat.

**Typabhängige Felder stehen immer in der Feldliste, aber nicht immer im Fenster.** Die Liste
entsteht in `collect()`, also *bevor* das Fenster aufgeht. Hinge sie vom gerade eingetragenen Typ
ab, würde jemand, der den Typ erst im Fenster auf `generic` umstellt, das Feld für den
Installationsbefehl nie zu sehen bekommen – und danach würde der Bau abbrechen. Die Felder tragen
deshalb ein `only_on_installer_type` bzw. `only_on_rule`, und die Oberfläche blendet sie beim
Wechsel ein und aus.

**Das Erkennungsmuster wird nur bei einer MSI geprüft.** Bei einer MSI ist `ARPDISPLAYNAME` bzw.
`ProductName` genau der Name, den Windows in die Uninstall-Registry schreibt, also das, wonach
`detect.displayName` sucht. Bei einer EXE stammt `ProductName` aus der Versionsressource und hat
mit dem Registry-Eintrag nichts zu tun: Firefox heißt dort einfach `Firefox`, in der Registry
aber `Mozilla Firefox (x64 de)`. Ein Vergleich würde dort zuverlässig falschen Alarm schlagen.

**Ein geänderter ProductCode wird am UpgradeCode gemessen.** Bei manchen Herstellern, etwa bei
Microsoft Edge, ändert sich der ProductCode mit *jeder* Version; eine Meldung allein darüber wäre
nur Rauschen. Der UpgradeCode steht für die Produktlinie: Bleibt er gleich, ist es ein normaler
Versionssprung, und ein Hinweis reicht. Ändert er sich mit, hat der Hersteller die Identität des
Produkts gewechselt, und das ist eine Warnung wert.

**`review.py` ändert `product.toml` zeilenweise und nicht über ein TOML-Modul.** Die
Standardbibliothek kann TOML nur lesen, und ein komplettes Neuschreiben würde alle Kommentare
verlieren – gerade die erklärenden, die den Dateien ihren Wert geben. Geändert wird deshalb genau
die eine Zeile, samt Einrückung, Ausrichtung und Kommentar am Zeilenende. Ein `# TODO`-Hinweis
verschwindet dabei ganz, sobald das Feld ausgefüllt ist, auch mit seinen Folgezeilen, die unter
einem gesetzten Wert sonst etwas Falsches behaupten würden. Mehrzeilige Werte und Listen werden
komplett ersetzt.

Bevor die Datei ausgetauscht wird, liest `review.py` das Ergebnis noch einmal ein und vergleicht
es mit der beabsichtigten Änderung: Andere Werte dürfen sich nicht verändert haben.
Schreibweisen, mit denen das nicht sicher geht, werden mit einer Fehlermeldung abgelehnt, statt
die Datei zu beschädigen. Aufräumpfade gibt man im Editor zeilenweise ein, damit ein Komma Teil
eines Pfades bleiben kann. Derselbe Schreibweg schützt auch Abhängigkeiten und Array-Tabellen.
CRLF-Zeilenenden und ein fehlender letzter Zeilenumbruch bleiben erhalten. Komplexe oder
unbekannte Abhängigkeitsfelder sperren die einfache Produktliste, damit keine Angaben verloren
gehen. Hat sich die Datei zwischendurch geändert, wird sie nicht überschrieben; eine echte Sperre
zwischen mehreren Prozessen ist das aber nicht. Neu angelegte MSU-Produkte verwenden dieselbe
Kodierung für Texte, und beide Produktvorlagen werden vor dem Schreiben probeweise eingelesen.
Hinweise aus der Analyse bleiben Kommentare, auch wenn sie Zeilenumbrüche enthalten.

**Bauen und MSU-Übernahme lassen bei einem Fehler den alten Stand stehen.** Der neue Stand wird
in einem temporären Verzeichnis vorbereitet und erst ausgetauscht, wenn alles geklappt hat.
Scheitert nach einem Fehler beim Austausch auch die Wiederherstellung, bleibt die Sicherung
liegen, und die Fehlermeldung nennt ihren Pfad. Diese Sicherung vor einem neuen Versuch prüfen
und zurückspielen. Temporäre `.ofw-*`-Arbeitsverzeichnisse und solche Sicherungen werden nicht
mit übertragen, der Merkzettel der Werkzeuge schon. Auch zurückgeholte Pakete werden erst
freigegeben, wenn sie vollständig angekommen sind und die SSH-Verbindung sauber beendet wurde.
Eine Prüfsummendatei allein zählt nicht als Paket.

**Nur der laufende Auftrag darf das Panel wieder freigeben.** Jeder Auftrag bekommt eine eigene
Kennung, auch der Werkzeugabgleich. Aus einem bereits geöffneten Dialog lässt sich
währenddessen kein zweiter Auftrag starten, und er kann keine Produktdaten schreiben. Schließt
man einen Download-Dialog, bleibt die Sperre bestehen, bis seine laufende Arbeit fertig ist;
späte Ergebnisse ändern am geschlossenen Fenster nichts mehr.

**Teilerfolge und unbekannte Stände bleiben sichtbar.** Das Protokoll nennt abgeschlossene
Teilschritte und nicht mehr bearbeitete Produkte getrennt. Nach einem Teilfehler auf dem Server
wird der Stand neu abgefragt. Bei einem Abbruch wird stattdessen, ohne neue Verbindung, der alte
Stand als unbekannt markiert. Ein Fehler bei der Herstellerabfrage gilt nicht als „aktuell“; die
letzte bekannte Version bleibt mit `?` sichtbar.

**Was im Bestätigungsfenster steht, legt einmal der Feldkatalog `FIELDS` in `review.py` fest.**
Er nennt je Feld die Sektion, die Art (`text`, `auswahl`, `zahl`, `liste`, `zeilen`, `features`,
`ja_nein_leer`, `datei`), die Registerkarte im Fenster und gegebenenfalls die Installertypen, zu
denen es gehört. Daraus baut `collect()` die Liste, die Oberfläche wählt danach das passende
Bedienelement, und `apply()` schlägt dort nach, wie der Wert geschrieben wird. Anzeige und
Speichern können so nicht auseinanderlaufen. Ein Feld, dessen Beschriftung nicht verrät, was
hineingehört, bekommt dort auch seinen Mouse-over-Text (`tip`) – `urlRegex` zum Beispiel mit je
einem Beispiel pro Seitenart. Die Legende der Installertypen entsteht aus `TYPE_LABELS` in
`generate.py`. Ein Feld wird über `section.key` angesprochen, nicht über den Schlüssel allein:
`[install] command` und `[uninstall] command` heißen beide `command`.

**Die Array-Tabellen beschreibt der Katalog `BLOCKS` in `review.py`.** `[[pre.registry]]`,
`[[pre.command]]`, `[[post.registry]]`, `[[post.command]]`, `[[payload]]` und `[[property]]`
stehen dort mit ihren Angaben, der Registerkarte und den Tabellenspalten. Geprüft wird ein Block
mit denselben Funktionen aus `generate.py`, die auch der Bau benutzt (`registry_entries`,
`command_entries`, `own_property_entries`). `set_blocks()` lässt unveränderte Blöcke in Ruhe,
ändert bei geänderten nur die betroffenen Zeilen und liest das Ergebnis vor dem Schreiben zur
Probe mit `tomllib` ein.

**„Lässt sich nicht entfernen“ und „beim Aktualisieren nicht vorher entfernen“ sind zwei
verschiedene Dinge.** Microsoft Edge zum Beispiel wechselt mit jeder Version den ProductCode,
deshalb würde das Framework vor jedem Update zuerst deinstallieren – unnötig, das MSI erledigt
das selbst. Deinstallieren lässt sich Edge trotzdem. Deshalb gibt es `[uninstall] possible` für
die Frage *kann die Aktion überhaupt etwas bewirken* und `[install] overinstall` für *muss beim
Update vorher entfernt werden*. Das zweite ergibt sich aus dem ersten – was sich nicht entfernen
lässt, wird drüberinstalliert –, lässt sich aber auch einzeln setzen. Beides auf `false` ist ein
Widerspruch und bricht den Bau ab.

Die Art eines Feldes entscheidet auch über die Schreibweise. Ein Wahrheitswert gehört ohne
Anführungszeichen in die Datei (`possible = false`), eine Zahl ebenso (`minSpaceMB = 20000`). In
Anführungszeichen wären beide unbemerkt falsch: `generate.py` rechnet nicht mit Zeichenketten,
und `resolve_uninstall()` bricht den Bau ab. Fehlt die Sektion, wird sie angelegt; die
allermeisten `product.toml` haben überhaupt kein `[uninstall]`.

**Vor dem Löschen auf dem Server werden die Clients gezählt.** `opsi-package-manager -r` nimmt
ein Produkt vom Depot, lässt aber die `ProductOnClient`-Einträge stehen. Diese Rechner melden das
Produkt danach weiter als installiert, ohne dass sich noch `uninstall` setzen ließe – die
Software bleibt liegen, und opsi kann sie nicht mehr entfernen. `product-remove.py` verweigert
deshalb das Löschen, solange Clients gemeldet werden. Dieselbe Sperre greift, wenn sich die Zahl
**nicht ermitteln** ließ: „Konnte nicht nachsehen“ ist nicht dasselbe wie „niemand hat es“.

**`opsi-package-manager` läuft beim Löschen mit `-v`.** Ohne `-q` oder `-v` startet er eine
curses-Oberfläche, die ein Terminal braucht; über SSH mit mitgelesener Ausgabe scheitert das. Mit
`-v` schreibt er seine Meldungen stattdessen als Log.

**Prozessnamen ohne `.exe`.** `Get-Process` erwartet den bloßen Namen. Bereinigt wird beim Bauen
in Python, nicht im opsi-Skript.

**Blockierende Programme werden hart beendet, aber mit Vorwarnung.** `Stop-Process -Force` ist
`TerminateProcess`: kein `WM_CLOSE` und damit auch keine Rückfrage „Speichern?“. Das sanftere
`CloseMainWindow()` kommt nicht in Frage, denn opsi-script läuft als `SYSTEM` in Session 0 und
sieht die Fenster der Benutzersitzung nicht; `MainWindowHandle` bliebe `0`. Stattdessen nennt
`Sub_ofw_close_processes` die Programme und wartet bis zu `kill_wait_seconds`, bevor es sie
beendet; in der Zeit kann der Benutzer selbst speichern. Gewartet wird mit `Wait-Process`, nicht
mit `sleepSeconds`: Es geht weiter, sobald der letzte Prozess beendet ist, die Frist ist also
eine Obergrenze. Schließt der Benutzer alles selbst, fällt das harte Beenden ganz weg.

Die Warnung geht auf zwei Wegen hinaus: als `Message` ins opsi-script-Fenster und als
`msg.exe`-Popup in die Sitzung. Einer allein reicht nicht. Das Fenster zeichnet opsiclientd je
nach `action_processor_desktop` auf dem Winlogon-Desktop, wo der angemeldete Benutzer es nicht
sieht, und `msg.exe` fehlt unter Windows Home. Gewartet wird nur auf die Uhr; ein Dialog mit
Knopf (`Pause`, `stringinput`) hinge auf dem falschen Desktop für immer. Ist niemand angemeldet
(`Win32_ComputerSystem.UserName` leer), entfällt die Frist – es gibt nichts zu retten, und ein
Lauf beim Hochfahren soll nicht warten. Gesammelt wird in einem ersten Durchgang, sonst gäbe es
bei drei Programmen drei Fristen hintereinander. Nach dem Beenden wird nachgesehen: Was dann noch
läuft, ist ein Fehlschlag mit Namen statt eines rätselhaften Exitcodes.

**Drei Quellen für die Prüfadresse statt einer eigenen Liste.** Woher weiß man, wo ein
Hersteller seine aktuelle Version veröffentlicht? Evergreen, GitHub und Chocolatey wissen es
jeweils für einen Teil der Programme, aber keiner für alle. Das Panel fragt deshalb alle drei und
lässt dich wählen. Eine eigene Liste zu pflegen wäre dieselbe Arbeit noch einmal, nur schlechter
gemacht. Fällt eine der drei Quellen aus, trägt man die Adresse von Hand ein; keine davon ist für
irgendetwas Voraussetzung.

Die Suche, das Lesen eines Manifests, die Prüfung von Adresse und Feld sowie der Probelauf nach
dem Übernehmen laufen im Hintergrund. Die Knöpfe sind währenddessen gesperrt, und wer ein Feld
ändert, macht noch ausstehende Ergebnisse ungültig. Schließt man den Dialog, werden diese
Ergebnisse verworfen; ein laufender HTTP-Abruf wird dabei aber nicht abgebrochen. Der Auftrag
bleibt reserviert, bis er wirklich fertig ist. Bereits übernommene Einstellungen bleiben
gespeichert, und ihr Probelauf meldet sein Ergebnis auch nach dem Schließen im Protokoll und
aktualisiert die Produktliste.

**Die Herstellerversion wird gespeichert, nicht erst bei Bedarf abgefragt.** Das Framework
arbeitet an zwei Orten: dort, wo es Internet gibt, und dort, wo der opsi-Server steht. Beim
Hersteller nachfragen geht nur am ersten Ort, die Antwort muss aber an beiden zu sehen sein.
Deshalb legt `versioncheck.py` sie als `products/<id>/check.json` ab – klein, Text, versioniert
wie `probe.json`. Die Spalte *Version Hersteller* liest nur diese Datei und braucht selbst kein
Netz. Aus demselben Grund läuft die Prüfung **nur auf Anforderung**: In *Alles ausführen* liefe
sie am Server in lauter Zeitüberschreitungen. Verglichen wird ohne Paketversion und ohne Nullen
am Ende – die MSI sagt `156.0.0.0`, der Hersteller `156.0`, und beides ist derselbe Stand.

**Die Download-Adresse wird abgelesen, nicht zusammengesetzt.** Eine Adresse mit Versionsnummer
veraltet mit jedem Release, und *Von URL laden* lädt dann ohne Fehler – also unbemerkt – die
alte Datei. Naheliegend wäre ein `{version}` in der Adresse. Das scheitert aber daran, dass die
geprüfte Version oft schon umgeformt ist (Python `3.13.15150`, Git `2.55.0.5`) und sich die
Umformung nicht umkehren lässt. Stattdessen liest ein regulärer Ausdruck die Adresse dort ab, wo
der Hersteller sie selbst nennt: in der Antwort der GitHub-API, auf der Downloadseite oder in
einer Verzeichnisliste (`urlPage`, `urlRegex`, `urlPick`). Ein HTML-Parser würde dabei nichts
bringen und wäre die erste fremde Abhängigkeit. Abgelesen wird bei jedem Laden neu. Klappt das
nicht, ist das ein Fehler und kein Grund, auf die feste Adresse auszuweichen – genau dieses
stille Ausweichen war das Problem. Die Untersuchung dazu steht in
[docs/download-adressen-hintergrund.md](docs/download-adressen-hintergrund.md).

**Reguläre Ausdrücke laufen mit Zeitlimit.** `urlRegex` und `urlUnpack` schreibt der Benutzer,
und sie laufen über fremden Text. Ein ungünstig gebauter Ausdruck kann praktisch endlos rechnen,
und das Python-Modul `re` kennt kein Zeitlimit. `regexworker.py` wertet sie deshalb in einem
eigenen Prozess aus und beendet ihn nach zehn Sekunden.

**Was sich nicht beheben lässt, wird wenigstens sichtbar.** Die Spalte *URL* zeigt je Produkt,
ob die Adresse veralten kann, und bei einer festen Adresse mit Versionsnummer warnt *Von URL
laden* im Protokoll, sobald der Hersteller weiter ist. Jedes Zeichen in der Spalte hat einen
eigenen Mouse-over-Text, der mit dem Zeichen beginnt und sagt, was zu tun ist. Die Legende an der
Überschrift allein würde nicht reichen, weil dort nicht steht, welche Versionsnummer genau in
dieser Adresse steckt.

**Eine fest eingetragene Version zieht nicht von selbst mit.** Verrät eine Datei ihre
Produktversion nicht, steht diese von Hand in `[source] version`. Kommt eine neue Datei, bleibt
der Wert stehen: Das Paket gibt die alte Version an, installiert die neue, und beim nächsten
Update hält der Client seine Version für neuer als die des Pakets und überspringt es.
*Analysieren* schlägt deshalb die Herstellerversion aus `check.json` vor, wenn der Hersteller
weiter ist **und** die Datei diese Version wahrscheinlich enthält – weil sie in diesem Durchlauf
neu dazukam oder nach der letzten Prüfung von einer Adresse geladen wurde, die immer das Neueste
liefert. Bei einer festen Adresse mit Versionsnummer nur dann, wenn sie schon auf die Version des
Herstellers zeigt; sonst liefert sie ja gerade die alte Datei. Der Vergleich steckt in
`panel_status.py`, nicht in `review.py`, weil die Herstellerversion zum Panel gehört.

**Die Tests hängen nicht an `products/`.** Es ist dein eigener Klon, hängt am jeweiligen
opsi-Server und fehlt in einem frischen Klon dieses Repositorys. Die Tests legen sich ihre
Produkte deshalb selbst in einem Wegwerfverzeichnis an; die drei Beispiele unter `examples/`
prüft `test_examples.py`. Zwei Tests bewachen das Edge-Produkt des Besitzers und laufen nur,
wo es liegt.

**opsi-Skripte sind reines ASCII.** Dann stellt sich die Frage nach der Kodierung gar nicht erst;
deutsche Texte stehen dort ohne Umlaute. `product.toml` und die Dokumentation dürfen Umlaute
enthalten.

---

## Tests

```bash
python -m unittest discover -s tests
```

Stand November 2026 sind es rund 1 500 Tests in 33 Dateien:

| Datei | Was geprüft wird |
|---|---|
| `test_generate.py` | Typtabelle, `$`-Regel, Blöcke, eigene Properties und `property_args`, Inno-Aufgaben, Abbruchpfade beim Bauen, einzeilige Werte und Payload-Pfade |
| `test_preflight_safety.py` | die gemeinsame Vorprüfung für Bauen, Laden, Analysieren und Anzeige: Wahrheitswerte als Text, Leerzeichen um den Installerpfad, kaputte Tabellen, Herstellerfehler als „unbekannt“ |
| `test_versioncheck.py` | Auswertung der Herstellerauskunft in JSON, XML und Rohtext (Pfad, Ausdruck, Ersatz, Grenzfälle), `check.json` über einen Fehlschlag hinweg, die drei Quellen für die Prüfadresse, Vergleich Hersteller gegen lokal, der Versionsvorschlag bei fest eingetragener Version |
| `test_panel_checkurl.py` | Suche nach der Prüfadresse im Hintergrund, mit echtem, isoliertem Tk: alle Netzwege (auch *Seite durchsuchen*), veraltete Antworten, Schließen und Abbrechen, Fehler und Auftragsbesitz |
| `test_versionsearch.py` | die Versionssuche, vollständig ohne Netz (der Abruf ist ein Parameter): Versionen vergleichen (abschließende Nullen, eine Stelle weniger, die Grenze für „neuer“), was in welcher Reihenfolge gesammelt wird, das Abrufkontingent und der Abbruch, der Schutz vor privaten Adressen, Anker mit Bedeutung gegen bloßes Gerüst, Listen nach Merkmal oder mit `highest`, `checkReplace` für `3_72_0` und `21.0.13+9`, JSON, XML und XHTML, die Hinweise, dazu die Regeln des Projekts (ASCII, nur Standardbibliothek); jeder Vorschlag wird mit `values_from()` nachgeprüft |
| `test_downloadurl.py` | die Download-Adresse: `urlRegex` an GitHub-JSON und HTML, `highest`, der eine Ablauf `resolve()` (Seite aus `urlPage` oder `checkUrl`, `{version}`, keine doppelte Anfrage, Regel ohne Seite), Vorschläge für Seite und Ausdruck, `check()` mit und ohne Prüfadresse, die Spalte *URL* samt Erklärungen, *Von URL laden* ohne stilles Ausweichen, die Entscheidungen des Dialogs (`prefill`, `page_hint`, `plan`) |
| `test_archive.py` | der Installer im ZIP-Archiv: Auswahl ohne Raten, `urlUnpack`, blankes ZIP gegen EXE mit Entpacker, Auspacken genau ans Ziel; *Von URL laden* und *Neues Paket anlegen* mit einem Archiv |
| `test_probe.py` | Typerkennung in beiden Kodierungen, Blockgrenzen, Version aus dem Dateinamen beim Hersteller (an echten Installernamen, in beide Richtungen) und der gemerkte Originalname |
| `test_driverpackage.py` | der Typ `treiberpaket` von vorn bis hinten: Typtabelle, ein kompletter Bau, das Lesen der `.inf` (Version, Geräte, Katalog), das Erkennen eines ZIP-Archivs mit Entpacker, Anlegen eines Produkts aus einem Ordner, Befunde im Fenster |
| `test_inno.py` | Setup-Typen, Komponenten und Aufgaben aus Setups, die der Test selbst erzeugt, dazu echte Installer, sofern sie vorliegen |
| `test_review.py` | Befunde, Feldkatalog, Zurückschreiben einzelner Zeilen und ganzer Blöcke, TODO-Hinweise, Vorschau des Installeraufrufs, Bildgröße; dazu Stellen der opsi-Skripte (Installer-Log, Erkennungswege, Dell-BIOS) |
| `test_review_safety.py` | geprüfte, atomare Änderungen an `product.toml`: Abhängigkeiten, Blockeditor, Kodierung, Zeilenenden, simulierte Schreibkonflikte |
| `test_import_safety.py` | MSU-Übernahme in einem Schritt und sichere Produktvorlagen samt Analysekommentaren |
| `test_msuimport.py` | Begleitdateien, Reihenfolge der Quellen, Prüfsummen, CBS-Paketidentität aus den MSU-Metadaten |
| `test_panel_msu.py` | an die Zieldatei gebundene MSU-Angaben, automatische Zielwahl, Checkpoints, manuelle Konflikte, Speichern und Wiederladen, echte isolierte Tk-Dialoge |
| `test_ofwhttp.py` | der Dateiname, den ein Server nennt (Content-Disposition, Zieladresse, Prozentkodierung), gzip-Antworten, Proxy-Zugangsdaten in Meldungen, Weiterleitungen, Grenzen beim Download, GitHub-Token nur für api.github.com |
| `test_logfile.py` | das Protokoll in `logs/`: Datensätze nach RFC 5424, Schweregrad und Einstufung, Blöcke, Aktionskennung je Thread, Aufbewahrung |
| `test_log_reliability.py` | Fehlerzustände und wie sie gemeldet werden, exklusive Sitzungen in echten parallelen Prozessen, aktive Logs beim Aufräumen und beim Abbruch eines Prozesses, lesbare Anzeige und Export, Kontext, CLI und Starter, echtes isoliertes Tk einschließlich Scrollposition |
| `test_panel_safety.py` | Auftragsbesitz im Panel, Fehler in Rückrufen und Arbeitsthreads, Serverstand nach einem Abbruch, Verbindungstest mit getrenntem WSL-Teil, `no_proxy` |
| `test_server_safety.py` | sichere Befehle und Pfade auf dem Server, `config.toml` bleibt lokal, Sperren beim Löschen, leeres Depot, Abholen nur vollständiger Pakete |
| `test_transport.py`, `test_transport_bundle.py` | Bindung an die WSL-Quelladresse, Aufruf zum Entfernen, Archiv-Abgleich mit Besitzprüfung und Rücksicherung, Merkzettel zuletzt, rsync-Befehl, Auspacken der zurückgeholten Pakete |
| `test_panel_buttons.py` | jeder Knopf und jeder Menüpunkt des Hauptfensters, einmal ausgelöst, mit echten Hintergrundthreads, in einem Wegwerf-Repository und ohne Netz, SSH oder Unterprozesse; kein Auftrag darf hängen bleiben oder einen Fehler im Fenster auslösen |
| `test_framework_local.py` | `conf/framework.local.toml`: nur das Präfix überschreiben, Tippfehler und falsche Typen als Fehler, `[framework]` lokal nicht änderbar, kein stilles leeres Präfix im Panel, Eintrag in `.gitignore` |
| `test_examples.py` | die Beispielprodukte unter `examples/`: gültig, passende id, kein Befund aus dem Review, ASCII, nichts außer `product.toml` |
| `test_products_notes.py` | die Starthinweise zu `products/`: keine Produkte, `products.toml` mit `requires_framework` (als Zahlen verglichen), ungültige und unlesbare Dateien |
| `test_depot_list.py` | Serverstand, gebaute Pakete, Versionsvergleich und Sortierung der Vergleichszeichen; aus dem Panel: Reihenfolge eines Durchlaufs, Paketversion, Server- und Werkzeugabgleich; *Version anzeigen* ohne git, aus `.git` und aus einem Archiv |
| `test_toolsync.py` | der Werkzeugabgleich beim ersten Zugriff auf den Server: einmal je Sitzung und Server, nicht beim Verbindungstest, Scheitern löst eine Ausnahme aus, *Hochladen* zählt als Abgleich |
| `test_product_remove.py` | Sperren beim Löschen, Aufruf von `opsi-package-manager` |
| `test_opsi_build.py` | `opsi-build.sh` mit `--no-package` in einem Wegwerf-Repository; Ergebniszeile und sicheres `--bump`, sofern `bash` und `python3` vorhanden sind |
| `test_panel_table.py` | die Produktliste an einem echten Tk-Baum in einem versteckten Fenster: Zeilen aus `products/`, Vergleichszeichen, Sortierung, Zeilen nur vom Server, Auswahl |
| `test_panel_module.py` | die Aufteilung selbst: Kein Modul holt `tkinter` beim Import, der kopflose Kern kennt es gar nicht, kein Dialog importiert das Fenster, keine Funktion verdeckt einen Modulnamen |

Dazu rendert `python bin/build/generate.py --selftest` jeden Installertyp und prüft die
`$`-Regel.

Nicht automatisch testen lässt sich der opsi-script-Code selbst: Er läuft nur auf einem
Windows-Client mit opsi-script.

---

## Pakete ohne Uninstall-Eintrag

**Windows-Updates** (`source.type = "msu"`) brauchen zwei Dinge, die normale Installer nicht
brauchen:

* eine Erkennung, die **nicht** über die Uninstall-Registry läuft, denn ein Update steht in
  keinem Uninstall-Schlüssel. Beim kumulativen Update ist es die Windows-Buildnummer
  (`detect.targetBuild`), bei jeder anderen `.msu` die aus der MSU gelesene CBS-Paketidentität
  (`detect.packageName`), ersatzweise die KB-Nummer (`detect.kb`): Ein .NET-Rollup oder ein
  Servicing-Stack-Update ändert den Windows-Build nicht;
* einen **Ablauf in zwei Schritten**: Ein solches Update wirkt erst nach dem Neustart, also läuft
  das Skript danach ein zweites Mal und prüft, ob es angekommen ist.

Dazu gehören `bin/win/msuimport.py` und das Fenster *MSU-Update verwalten*. Es übernimmt die
`.msu` samt Erscheinungsdatum, Erkennungsangabe und Prüfsumme aus den Begleitdateien neben der
Datei. KB, Build, Datum und Beschreibung gehören dabei zur gewählten Zieldatei, nicht zum ersten
Eintrag der Liste. Ein eindeutig neuerer Build derselben Reihe wird automatisch Ziel; ältere
Checkpoints ändern daran nichts. Bei unbekannten oder gleichrangigen Kandidaten oder
verschiedenen Build-Reihen muss man selbst *Als Ziel markieren* wählen. Dateigröße und die
Reihenfolge der KB-Nummern spielen keine Rolle. Eigene Eingaben bleiben erhalten, und bekannte
Widersprüche sperren die Übernahme. Angaben zu einzelnen Dateien bleiben auch nach dem Speichern
und erneuten Öffnen erhalten. Beim Analysieren einer MSU zeigt das Panel das eingetragene
Paketdatum an, weil die Datei keine Dateiversion hat wie eine EXE oder MSI; fehlt das Datum, wird
das ausdrücklich gemeldet. Wer daran arbeitet, sollte zuerst
[docs/windows-11-updates.md](docs/windows-11-updates.md) lesen. Dort steht, warum DISM statt `wusa`
und warum der Patchstand aus `CurrentBuild` + `UBR` kommt und nicht aus `LCUVer`.

**Defender-Updates** (Signaturen und Plattform) hinterlassen ebenfalls keinen Uninstall-Eintrag,
ihre Version lässt sich aber abfragen. Dafür gibt es `detect.versionCommand` – eine
PowerShell-Zeile in `product.toml`, die die installierte Version ausgibt:

```toml
[detect]
versionCommand = "(Get-MpComputerStatus).AMProductVersion"
```

Gerade bei Virensignaturen wäre es die teuerste Abkürzung, auf die Prüfung zu verzichten: Schlägt
das Update still fehl, meldet opsi `installed`, und niemand merkt, dass die Signaturen veraltet
sind.

Dazu kommen der Typ **`selfextract`** für EXE-Dateien, die von selbst still durchlaufen und keine
Schalter annehmen, und **`installshield-pftw`** für PackageForTheWeb-Entpacker.

**Treiberpakete (.inf-Dateien)** stehen ebenfalls in keinem Uninstall-Schlüssel. Der Typ
`treiberpaket` spielt die `.inf` samt Katalog über `pnputil` in den Treiberspeicher von Windows
ein – am Setup des Herstellers vorbei, das sich oft gar nicht still ausführen lässt – und sieht
dort auch nach, ob und in welcher Version das Paket vorhanden ist. Gesucht wird über den
Originalnamen der `.inf`, denn der veröffentlichte Name (`oem12.inf`) ist auf jedem Client ein
anderer. Ist das Gerät nicht angeschlossen, liegt der Treiber trotzdem bereit, und das gilt als
Erfolg, nicht als Fehler. Auf einem echten Client ist das noch nicht gelaufen; was der erste Lauf
zeigen muss, steht in [docs/inf-treiberpakete.md](docs/inf-treiberpakete.md).

**Dell-BIOS-Updates** laufen über den Typ `delldup` in zwei Schritten wie ein kumulatives Update:
bereitstellen, neu starten (ob sofort, regelt die Property `reboot_policy`), dann `Win32_BIOS`
mit `source.version` vergleichen. Vorher prüft das Skript Hersteller, Netzteil und BitLocker.
Welcher Test vor dem Einsatz auf einem entbehrlichen Gerät nötig ist, steht in
[docs/dell-bios-updates.md](docs/dell-bios-updates.md).

---

## Was bewusst nicht dazugehört

**Treiber für die Hardware der Rechner selbst** – Chipsatz, Netzwerk, Grafik. Dafür gibt es mit
`opsi-win-driver-update` schon ein fertiges Produkt von uib: Es verteilt die Treiber, die im
Treiberverzeichnis eines Netboot-Produkts liegen, und ordnet sie über Hersteller und Modell aus
der Inventarisierung zu. Das ist ein eigener Mechanismus mit eigenen Verzeichnissen; hier gäbe es
nichts zu bauen, nur nachzubauen. Wie das funktioniert, was es voraussetzt und für welche Treiber
es sich überhaupt lohnt, steht in [docs/treiber-aktualisieren.md](docs/treiber-aktualisieren.md).

Nicht gemeint ist der Treiber für ein **einzelnes Gerät**, das an beliebigen Rechnern hängen kann
– ein Etikettendrucker, ein Scanner. Das ist ein ganz normales Produkt vom Typ `treiberpaket`,
siehe oben.
