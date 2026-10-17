# Warnung / Warning

Dieses Projekt ist experimentell und dient aktuell eher als "Proof-Of-Concept". 
Dies bedeutet daher auch, dass es pro Tag sehr viel Commits geben kann und nicht alles wie erwartet funktioniert.

Dies soll aber nicht heißen, dass man es nicht auch produktiv einsetzen kann. ;) 

===

This project is experimental and currently serves more as a ‘proof of concept’. 
This also means that there may be a large number of commits each day and that not everything may work as expected.

However, that’s not to say it can’t be used in a production environment. ;)

## Transparenz 

Große Teile der Dokumentation und auch des Sourcecodes sind im Rahmen von "Pair-Programming" mit der Unterstützung von claude.ai entstanden.

# opsi-Paket-Framework für Windows x64

Ein Baukasten für opsi-4.3-Pakete, bei dem ein neues Programm nur noch aus **einer
`product.toml` und der Installerdatei** besteht. Die gesamte Logik — Erkennung,
Versionsvergleich, Deinstallation, Installation, Verifikation, Protokollierung — liegt
einmal in `common/` und ist in jedem Paket byte-identisch.

**Du willst ein Paket bauen?** → [howto.md](howto.md).
Dieses README beschreibt, wie das Framework funktioniert.

---

## Randbedingungen, aus denen sich der Entwurf ergibt

- Nur **Windows x64**, Installation immer für **alle Benutzer**.
- Die Installerdatei trägt **keine Versionsnummer im Namen**, und bei EXE kann sich der
  **Installertyp zwischen Releases ändern**.
- Die Zielsysteme haben **kein Internet**.
- Ein Programm kann bereits **ohne opsi installiert** sein.
- Ein Paket darf **niemals `installed` melden**, wenn die Installation fehlgeschlagen ist.

---

## Aufbau

```
common/            Framework - die Quelle der Wahrheit
  CLIENT_DATA/     setup/uninstall.opsiscript, declarations, ofw-*.opsiinc
                   (kennen keinen Installertyp - der kommt aus product.opsiinc)
  OPSI/            preinst/postinst, properties.d/standard.toml
products/<id>/     product.toml, probe.json, version.json, check.json,
                   files/, payload/
framework.toml     Projektname, Version, Produkt-Praefix, Depot-Pfad;
                   framework.local.toml daneben ueberschreibt Praefix und
                   Depot-Pfad (nicht versioniert, wird mit uebertragen)
git-stand.txt      Platzhalter; "git archive" setzt Hash und Datum ein
                   (export-subst in .gitattributes)
bin/win/           Windows: fetch, probe, inno, review, newproduct, msuimport,
                   transport, ofwhttp, versioncheck (Herstellerversion),
                   downloadurl (Download-Adresse ermitteln), archive
                   (Installer im ZIP-Archiv)
                   Panel in Schichten: opsi_panel.py baut das Fenster,
                   panel_status (was vorliegt), panel_runner (was getan
                   wird, auch --cli), panel_widgets (Widgets),
                   panel_table (die Produktliste), panel_review,
                   panel_package, panel_msu, panel_checkurl,
                   panel_downloadurl, panel_remove (die Fenster);
                   Starter sync.ps1
bin/build/         Ubuntu:  generate.py, opsi-build.sh, depot-list.py,
                   product-remove.py
docs/              Vertiefung zu den schwierigen Typen
  review/          offene Punkte des Code-Reviews, Prompts fuer weitere Reviews
tests/             ausfuehrbare Pruefungen der Windows- und Build-Seite
build/             erzeugt, nicht versioniert
dist/              zurueckgeholte Pakete, nicht versioniert
logs/              Protokoll des Panels, eine Datei je Sitzung,
                   Syslog nach RFC 5424; nicht versioniert
```

### Zwei Umgebungen, klar getrennt

| Schritt | Wo | Werkzeug |
|---|---|---|
| Herunterladen | Windows | `bin/win/fetch.py` — von einer festen Adresse, oder von einer, die es vorher abliest (`urlRegex`) |
| Herstellerversion erfragen | Windows | `bin/win/versioncheck.py` → `check.json` |
| Download-Adresse ermitteln (`urlPage`, `urlRegex`, `urlPick`) | Windows | `bin/win/downloadurl.py` — ein Ablauf für Laden, Prüfen, Dialog und Kommandozeile |
| Installer aus einem ZIP-Archiv holen (`urlUnpack`) | Windows | `bin/win/archive.py` |
| Binäranalyse | Windows | `bin/win/probe.py` → `probe.json` |
| Windows-Updates übernehmen | Windows | `bin/win/msuimport.py` |
| Bauen, Paketieren | Ubuntu 24.04 | `bin/build/opsi-build.sh` → `generate.py` |
| Serverstand abfragen | Ubuntu | `bin/build/depot-list.py` |
| Produkt vom Server entfernen | Ubuntu | `bin/build/product-remove.py` |
| Steuerung | Windows | `bin/win/opsi_panel.py`, Doppelklick: `opsi_panel.pyw` |
| Neues Produkt anlegen | Windows | `bin/win/newproduct.py` |

Die Analyse läuft unter Windows, weil dort die nativen Schnittstellen zur Verfügung stehen:
`msi.dll` für MSI-Datenbanken (ProductVersion, ProductCode, Feature-Tabelle) und
`version.dll` für den Versionsblock einer EXE — beides über `ctypes`, ohne pywin32.
Dadurch braucht der opsi-Server **keinerlei** Zusatzpakete; `tomllib` aus Python 3.12
genügt. Zwei Fälle liest `probe.py` als gewöhnliche Dateien: die `.inf` eines Treiberpakets
(Version aus `DriverVer`, Klasse, Geräte, Katalog) und ein ZIP-Archiv mit vorangestelltem
Entpacker — das ist kein Installer, und statt „Typ nicht erkannt“ steht da, was drinsteckt.

`probe.json` ist die Brücke zwischen beiden Seiten. Sie wird mitversioniert, und der Build
bricht ab, wenn sie nicht zur vorliegenden Installerdatei passt (Abgleich von Name und
Größe). Das fängt den Fall „neue Version abgelegt, `probe.py` vergessen" ab.

Daneben hält sie fest, wie die Datei beim Hersteller heißt. Im Repository trägt sie über
alle Versionen denselben Namen — beim Hersteller steckt die Version fast immer darin. Gibt
die Datei selbst keine brauchbare Versionsangabe her (ein selbstentpackender Rahmen nennt
die Version des Rahmens), ist das der letzte Anhaltspunkt; das Fenster nach *Analysieren*
belegt das Feld *Version* damit vor. Ein Vorschlag bleibt es: geschrieben wird er erst mit
*Übernehmen*, denn eine falsche Paketversion wäre schlimmer als gar keine.

Dasselbe Feld wird ein zweites Mal vorbelegt, wenn eine von Hand eingetragene Version hinter
einer neuen Datei zurückbleibt — siehe *Eine festgeschriebene Version bewegt sich nicht mit*
unter den Entwurfsentscheidungen.

---

## Wie ein Paket zur Laufzeit arbeitet

`setup.opsiscript` ist ein reiner Ablaufplan ohne produktspezifisches Wissen:

```
Sub_ofw_init              Properties lesen, abgeleitete Werte bilden
Sub_ofw_preflight         64-Bit, Windows-Build, Plattenplatz, Datei da,
                          ausstehender Neustart, blockierende Prozesse
Sub_ofw_detect            vorhandene Installation suchen
Sub_ofw_decide            entscheiden: installieren / entfernen+installieren / ueberspringen
Sub_ofw_product_property_args  nur wenn installiert wird: [install] property_args aus
                          den eigenen Properties bilden; leere Pflicht-Property -> Fehler
Sub_ofw_pre_install       nur wenn installiert wird: [[pre.registry]], [[pre.command]]
Sub_ofw_uninstall_existing
Sub_ofw_install           Installer starten; mit [install] environment ueber cmd.exe
Sub_ofw_verify_install    erneut suchen - schlaegt das fehl, endet das Paket mit Fehler
Sub_ofw_post_install      payload, Auto-Update aus, Icon, Registry aus [[post.registry]]
Sub_ofw_product_post_commands  [[post.command]] - when = "always" auch nach Fehlschlag
Sub_ofw_write_marker
Sub_ofw_finish            Zusammenfassung, Reboot-Politik
```

### Erkennung ohne Annahme über den Installertyp

`ofw-detect.opsiinc` sucht in dieser Reihenfolge:

1. **Erkennungsweg ohne Uninstall-Eintrag**, wenn `detect_mode` bzw. `detect.mode` gesetzt
   ist: Windows-Buildnummer (`osbuild`, Kumulativupdates), KB-Nummer (`kb`, sonstige
   `.msu`) oder BIOS-Version (`bios`, Dell-Firmware)
2. **Versionsbefehl** aus `detect.versionCommand`, falls gesetzt — eine PowerShell-Zeile
   für Programme ohne Uninstall-Eintrag, etwa Defender-Updates. Ein Typ kann ihn mitbringen
   (`detect_command`): ein Treiberpaket wird im Treiberspeicher von Windows gesucht
3. bekannter MSI-ProductCode → direkter Registry-Zugriff
4. `DisplayName`-Muster in **beiden** Uninstall-Hives (64 Bit und WOW6432Node)
5. Rückfallebene: Programmdatei auf der Platte (`getFileInfoMap`)
6. opsi-Marker — für Pakete ohne Installer (`type = "files"`)

Die Stufen 3 bis 5 sind der Normalfall. Weil die Uninstall-Registry unabhängig vom
Installertyp befüllt wird, überlebt die Erkennung einen Wechsel von NSIS zu Inno zu MSI.
Beim Aktualisieren muss dann nur `source.type` geändert werden — und `probe.py` warnt von
sich aus, wenn das nötig ist.

Die Stufen 1 und 2 gibt es, weil manche Programme schlicht keinen Uninstall-Eintrag
hinterlassen. Ein Paket ohne **irgendeinen** Erkennungsweg lässt sich zwar bauen, geht
aber auf jedem Client auf `failed` — die Nachverifikation findet nichts. `review.py`
meldet das deshalb als Fehler, bevor es soweit kommt.

### Entscheidungstabelle

Ein Marker unter `HKLM\SOFTWARE\opsi.org\products\<id>` unterscheidet eine
opsi-verwaltete von einer Fremdinstallation.

| Zustand | Aktion bei `existing_install = version_check` |
|---|---|
| nichts gefunden | installieren |
| Version < Soll | entfernen, dann installieren |
| Version = Soll, Marker vorhanden | überspringen |
| Version = Soll, kein Marker | überspringen, Marker nachtragen, Warnung |
| Version > Soll | überspringen, Warnung (Downgrade nur mit `force`) |
| Version nicht ermittelbar | entfernen, dann installieren |

### Fehlerbehandlung

- `ExitOnError = false` und `ScriptErrorMessages = false` — das Framework steuert Fehler
  selbst, auf dem Client erscheinen keine Dialoge.
- **`isFatalError` steht nur am Ende**, in `Sub_ofw_finish`. Laut opsi-script-Handbuch werden
  danach keine Anweisungen mehr ausgeführt. `Sub_ofw_fail` setzt deshalb nur den Fehler; der Ablauf
  läuft über seine `if $OfwFailed$`-Wächter bis zum Ende — Aufräumen, Ergebniszeile und
  `[[post.command]]` mit `when = "always"` laufen auch nach einem Fehler. Gemeldet wird der erste.
- **Ein** Bewertungspunkt für Exitcodes: `Sub_ofw_check_exitcode` liefert
  `ok` / `reboot` / `fatal`. Welche Codes einen Neustart bedeuten und welche „es gab
  nichts zu tun", steht in der Typtabelle — für die meisten Typen 3010 und 1641, für den
  Dell-DUP dagegen 2, 6 und 14. Dort stehen auch Codes, die bei einem Typ **immer** Erfolg
  sind (`ok_codes`), samt ihrer Bedeutung: beim Treiberpaket die 259, „kein passendes Gerät
  angeschlossen“ — sie steht im Log neben dem Code, statt als nackte Zahl.
- Die häufigen Codes werden in Klartext übersetzt, getrennt nach Typ (MSI 1603, 1618,
  1619, 1624, 1638 …; Inno; NSIS; delldup; DISM; pnputil).
- Bei einem Fehlschlag hängt `Sub_ofw_dump_installer_log` die letzten 60 Zeilen des
  Installer-Logs ins opsi-Log — eine Fehleranalyse braucht damit keinen Zugriff auf den
  Client.
- **Nachverifikation**: nach der Installation wird erneut gesucht. Ist das Produkt nicht
  auffindbar, endet das Skript mit `isFatalError`. Ein stiller Fehlschlag kann nicht als
  `installed` durchgehen.

---

## Einen neuen Installertyp aufnehmen

Alle Silent-Schalter stehen in **einer** Tabelle: `INSTALLER_TYPES` in
`bin/build/generate.py`. Ein neuer Typ ist ein Eintrag darin:

```python
"wix": {
    "install": '"{installer}" /quiet /norestart',
    "runtime_args": ("extra",),
    "uninstall_args": "/uninstall /quiet /norestart",
},
```

Dazu kommen optionale Felder, die jeweils eine Vorgabe haben. Sie stehen nur bei den
Typen, die davon abweichen:

| Feld | Vorgabe | Wofür |
|---|---|---|
| `reboot_codes` | `(3010, 1641)` | Exitcodes, die kein Fehler sind, sondern ein angeforderter Neustart |
| `skip_codes` | `()` | „es gab nichts zu tun" — kein Fehler, aber auch kein Vollzug |
| `needs_installer` | `True` | `files` rollt nur `payload/` aus und hat gar keine Installerdatei |
| `copy_source_dir` | `False` | das ganze `files/` kommt ins Paket statt nur der einen Datei — für die Checkpoint-Kette bei Windows-Updates. `"tree"` nimmt auch die Unterordner mit (Treiberpaket) |
| `ok_codes` | `()` | Exitcodes, die bei diesem Typ **immer** Erfolg bedeuten, zusätzlich zu `[install] exitCodesOk` |
| `code_notes` | `{}` | was ein Erfolgscode hier bedeutet — steht am Client neben dem Code im Log |
| `detect_command` | `""` | Vorlage für `detect.versionCommand`, solange `product.toml` keinen nennt |
| `uninstall_script` | `""` | PowerShell zum Entfernen, solange `uninstall.command` leer ist; läuft als `-EncodedCommand` |
| `overinstall` | folgt aus `removable` | Vorgabe für `install.overinstall`, wo sie nicht aus `removable` folgt |
| `label` | aus `TYPE_LABELS` | Klartextname für die Oberfläche (Mouse-Over am Feld *Installertyp*) |
| `detect_mode` | `""` | `"osbuild"` schaltet auf Erkennung über die Windows-Buildnummer |
| `reboot_style` | `"end"` | `"immediate"` lässt den ActionRequest stehen, damit das Skript nach dem Neustart nachprüfen kann |
| `version_required` | `False` | die Datei trägt keine Version, `[source] version` ist Pflicht |
| `removable` | `True` | `False` für Produkte, bei denen *Deinstallieren* nichts ausrichten kann: die Aktion meldet dann ehrlich einen Fehlschlag, und beim Aktualisieren wird überinstalliert statt vorher entfernt |
| `removal_note` | `""` | die Begründung, die dabei im Log steht |
| `environment` | wie `needs_installer` | ob `[install] environment` erlaubt ist. `False` bei `msi`, `advancedmsi` und `msu`: dort läuft die Installation nicht im aufgerufenen Prozess |
| `environment_note` | `""` | die Begründung dafür, steht in der Fehlermeldung des Baus |

Damit steht auch die *Bedeutung* der Rückgabewerte und das Verhalten beim Neustart in
derselben Tabelle wie die Schalter, statt im opsi-Skript fest verdrahtet zu sein.

`detect_mode`, `removable` und `removal_note` sind **Vorbelegungen, keine Festlegungen** —
`detect.mode`, `uninstall.possible` und `uninstall.note` in `product.toml` entscheiden. Der Dateityp sagt eben nicht alles: eine `.msu` kann ein
Kumulativupdate sein oder ein .NET-Rollup, und die Defender-Plattform ist eine gewöhnliche
selbstentpackende EXE, die sich trotzdem nicht entfernen lässt.

Vier Typen nutzen das:

- **`delldup`** — bei einem Dell Update Package ist der Erfolgsfall nicht 0, sondern **2**:
  die EXE flasht nicht selbst, sie legt die Firmware für den nächsten POST bereit. Siehe
  [docs/dell-bios.md](docs/dell-bios.md).
- **`msu`** — Windows-Updates wirken erst nach dem Neustart. Siehe
  [docs/windows-updates.md](docs/windows-updates.md).
- **`installshield-pftw`** — ein PackageForTheWeb-Entpacker um eine InstallShield-
  Installation. Er kennt `/v` nicht; sein `/s` macht nur ihn selbst still, Schalter für
  das innere `setup.exe` gehören hinter `/a`.
- **`treiberpaket`** — Treiberpaket (.inf-Dateien). Kein Setup, sondern `pnputil` in den
  Treiberspeicher von Windows. Der Typ bringt dafür vier Tabelleneinträge mit, die sonst
  keiner braucht: `ok_codes` (259 = kein Gerät angeschlossen, trotzdem Erfolg) samt
  `code_notes` (was der Code heißt, steht am Client im Log), `detect_command` und
  `uninstall_script` (Nachsehen und Entfernen über den Originalnamen der `.inf`), und
  `copy_source_dir = "tree"` (der ganze Ordner samt Unterordnern). Siehe
  [docs/treiberpakete.md](docs/treiberpakete.md).

Optional noch eine Signatur in `MARKERS` in `bin/win/probe.py`, damit `probe.py` einen
Wechsel des Installertyps beim Aktualisieren bemerkt. Jeder Marker wird in **beiden**
Kodierungen gesucht, ASCII und UTF-16 — in einer Windows-Binärdatei liegen Zeichenketten
aus Ressourcen fast immer in UTF-16. An den opsi-Skripten ist **nichts** zu tun.

Danach prüfen:

```bash
python bin/build/generate.py --selftest
```

**Die Invariante, die das trägt:** opsi-script ersetzt Variablen in Sektionstexten in
*einem* Durchgang. Stünde in einer Variablen wieder ein `$...$`, bliebe es unersetzt —
und zwar still, denn die Kommandozeile sähe im Log fast richtig aus. Die Tabelle darf
deshalb nur Konstanten (`%ScriptPath%`, `%opsiLogDir%`) und Literale erzeugen; alles von
den Properties Abhängige gehört in `runtime_args` und wird auf dem Client als bereits
aufgelöster *Wert* angehängt. `check_no_variables()` bricht den Build ab, falls doch ein
`$` durchrutscht. Dieselbe Prüfung gilt für `detect.versionCommand`.

Die Literal-Ausgabe lehnt echte Zeilenumbrueche, C0-Steuerzeichen ausser TAB und DEL
ab, statt sie still zu entfernen. Bei `Set`-Zuweisungen nennt der Fehler die betroffene
Variable, etwa `$InstallerArgs$`, und den Zeichencode. Absichtlich mehrzeilige
`pre.command.run`-/`post.command.run`-Skripte bleiben ueber den kodierten
PowerShell-Aufruf moeglich.

Bewusst nicht aufgenommen, weil sie eigene Code-Pfade bräuchten: **MSIX/APPX** (steht nicht
in der Uninstall-Registry, braucht `Get-AppxProvisionedPackage`), **PortableApps** (kein
Installer, sondern Entpacken plus Verknüpfung), **Qt Installer Framework** (nur mit
mitgeliefertem Steuerskript) und **Winget** (setzt Internet auf dem Client voraus). Für
alles Übrige genügt `type = "generic"` mit `install.command`.

Kein Installer, sondern reines Ausrollen von Dateien: dafür gibt es `type = "files"` mit
`[[payload]]`-Einträgen — siehe [howto.md](howto.md), Abschnitt 5.
Payload-Quellen bleiben relativ unter `products/<id>/payload/`; absolute Pfade,
Laufwerksangaben und `..`-Komponenten sind unzulaessig. Symbolische Links und
Windows-Verzeichnisverknuepfungen werden im gesamten Payload-Baum abgelehnt,
auch in nicht ausgewaehlten Unterordnern.

Vorsicht bei SetupFactory, InstallAware und Wise: deren Silent-Modus funktioniert nur,
wenn der Hersteller ihn beim Bauen aktiviert hat. Ein benannter Typ darf darüber nicht
hinwegtäuschen — die Nachverifikation des Frameworks fängt den Fall ab.

---

## Entwurfsentscheidungen, die nicht offensichtlich sind

**Framework in jedem Paket enthalten, kein gemeinsames Bibliotheksprodukt.** Die Clients
haben kein Internet, ein Paket muss allein funktionieren, und ein Rollback darf keine
Seiteneffekte auf andere Produkte haben.

**`Sub`-Sektionen statt `DefFunc`.** Sub-Sektionen teilen sich den globalen
Variablenraum — keine Fragen zur Sichtbarkeit, keine Abhängigkeit vom Verhalten von
`importlib` bei Pfadangaben. Die Modularität liefert `include_append`: jede `ofw-*.opsiinc`
wird ans Skriptende angehängt. Die `include_append`-Zeilen stehen bewusst **vor** dem
ersten Aufruf.

**Unglaubwürdige Versionen brechen den Build ab, statt zu warnen.** Selbstentpackende
Installer (Firefox: `InternalName = 7zS.sfx`) melden in ihren Dateimetadaten die Version
der Hülle, nicht die des Programms. Eine solche Paketversion wäre schlimmer als gar keine:
das Produkt würde einmal installiert und danach dauerhaft als „bereits neuer installiert"
übersprungen — Updates kämen nie an. `probe.py` erkennt den Fall, `generate.py` verweigert
den Build, bis `source.version` gesetzt ist.

**`newproduct.py` leitet `detect.displayName` aus der MSI ab.** Windows trägt in die
Uninstall-Registry `ARPDISPLAYNAME` ein und, wenn die Eigenschaft fehlt, `ProductName` —
diese Regel wird nachgebildet, die Versionsangabe abgeschnitten und ein `*` angehängt. Damit
ist ausgerechnet das Feld vorbelegt, das die Anleitung als einzige echte Hürde benennt. Aus
einer EXE lässt es sich nicht ableiten; dort bleibt ein TODO stehen, und das Paket scheitert
später mit einer klaren Meldung statt still das Falsche zu tun.

**Der Typ `files` ist kein Installertyp, sondern die Abwesenheit eines Installers.** Er
teilt sich die gesamte Mechanik mit den übrigen Typen — Preflight, Entscheidungstabelle,
Marker, Reboot-Politik — und unterscheidet sich nur an drei Stellen: die Installation ist
ein Kopiervorgang, die Erkennung stützt sich allein auf den opsi-Marker (es gibt keinen
Uninstall-Eintrag), und die Verifikation prüft die Zieldateien statt einen Exitcode. Die
Liste der ausgerollten Dateien entsteht beim Bauen und wandert ins Paket, damit die
Deinstallation genau die eigenen Dateien entfernt und nicht das Zielverzeichnis.

**`copy_to_local` löst den Pfad erst zur Laufzeit um.** Der Installeraufruf hat den Pfad
fest einbetoniert (`%ScriptPath%` + `\files\` + Dateiname), weil eine Variable im
Variablenwert unersetzt bliebe. Die lokale Kopie wird deshalb nicht beim Bauen
berücksichtigt, sondern per `stringReplace` auf der fertig zusammengesetzten
Kommandozeile — beide Seiten des Ersatzes werden beim `Set` gleich aufgelöst und passen
dadurch zusammen. Der Platzbedarf für die Kopie wird beim Bauen aus der echten Dateigröße
berechnet, damit im opsi-Skript nicht gerechnet werden muss.

**Das Produkt-Präfix steht an genau einer Stelle.** `framework.toml` legt fest, was allen
opsi-Produkt-IDs vorangestellt wird. Die Verzeichnisse unter `products/` und die `id` in
`product.toml` bleiben unberührt; `generate.py` setzt das Präfix beim Bauen. Dadurch kann
der Filter für die Depot-Abfrage aus derselben Quelle kommen und nie auseinanderlaufen,
und ein Wechsel des Präfixes ist eine Zeile statt einer Umbenennungsaktion. In derselben
Datei stehen auch Projektname und Version, die das Panel im Fenstertitel zeigt.
Ein eigenes Präfix, das nicht im Repository stehen soll, kommt in `framework.local.toml`;
Panel und Generator lesen beide Dateien über dieselbe Funktion (`generate.load_framework()`).

**Der Serverstand kommt aus zwei Quellen.** Für das Depot fragt `bin/build/depot-list.py`
`opsi-cli --output-format json package list` ab und filtert auf das Präfix. Das ist die
Quelle, die auch die WebGUI benutzt, und sie unterscheidet „nicht da" von „nicht lesbar".
Dazu liest es das per *Hochladen* übertragene Repository auf dem Server, nach derselben
Regel wie das Panel, und sieht unter `build/<id>/` nach, ob zu diesem Stand schon ein
`.opsi`-Paket gebaut ist. Die Produktliste zeigt so die Stände lokal, Server, Depot und
`dist/` nebeneinander und dazwischen je ein farbiges Zeichen, wie der linke zum rechten
steht; davor stehen die Version beim Hersteller und die Spalte *URL*, die nicht zu dieser
Kette gehören. Eingefärbt wird nur die Zelle; das kann erst Tk 9 (`tag cell`), mit älterem Tk bleibt
das Zeichen schwarz.

Das **Datum**, wann zuletzt eingespielt wurde, steht im Protokoll und kommt zwangsläufig aus
dem Dateisystem: `ProductOnDepot` kennt ausschließlich `productId`, `productType`,
`productVersion`, `packageVersion`, `depotId` und `locked`. Einen Zeitstempel hat opsis
Datenmodell nicht; genommen wird die Änderungszeit des Produktverzeichnisses auf dem Depot.

**`ofwhttp.py` heißt nicht `http.py`.** Ein Modul namens `http` im selben Verzeichnis würde
das gleichnamige Standardbibliotheksmodul überschatten und `urllib` zerbrechen.

**`urllib` statt `requests`.** `urllib` liest unter Windows über `getproxies_registry()`
den Systemproxy aus der Registry — dieselbe Einstellung wie im Browser. `requests` wertet
nur Umgebungsvariablen aus und würde einen gesetzten Systemproxy ignorieren.

**`BatchMode=yes` und `PasswordAuthentication=no` bei jedem SSH-Aufruf.** Eine GUI hat kein
TTY; ohne diese Optionen würde `ssh` unsichtbar auf eine Passworteingabe warten und die
Aktion schiene zu hängen. So kommt sofort eine lesbare Meldung.

**Optionale Quelladresse nur fuer WSL-rsync.** `[server] wsl_source_ip` bindet
den SSH-Aufruf innerhalb von WSL an eine vorhandene lokale IP-Adresse. Leer
bleibt die Betriebssystemauswahl; Routen und native Windows-Verbindungen
werden nicht veraendert. Der Panel-Verbindungstest prueft bei rsync Windows-SSH
und WSL-SSH getrennt, einschliesslich der lokalen und entfernten rsync-Werkzeuge.
Er startet keinen Sync und kopiert keine Schluessel. Details stehen in
[howto.md](howto.md#23-konfiguration-anlegen).

**Eine SSH-Verbindung je Phase, nicht je Produkt.** Hochladen, Bauen und Einspielen, Abholen
und Aufräumen laufen für alle ausgewählten Produkte jeweils in einem Aufruf. Eine offene
Verbindung wiederzuverwenden (`ControlMaster`) kann das Windows-OpenSSH nicht — deshalb
wird gebündelt: das Archiv geht über die Standardeingabe der Verbindung, die es auspackt,
die Pakete kommen als tar-Strom zurück, und `opsi-build.sh` bekommt alle Produkte auf einmal
und meldet in seiner letzten Zeile (`OFW-ERGEBNIS erfolgreich=… fehlgeschlagen=…`), welche
geklappt haben. Beim Archivweg prueft der mitgelieferte Python-Empfaenger erst den
vollstaendigen gzip-Strom und den Werkzeugbestand in einem Arbeitsverzeichnis im
Repository. Danach uebernimmt er den Stand mit Ruecksicherung bei Schreibfehlern;
der Werkzeugmerkzettel kommt zuletzt. rsync verwendet weiterhin `--delay-updates`.

**Archiv-Sync ersetzt ausgewaehlte Produktquellen vollstaendig.** Alte und nur auf dem
Server vorhandene Dateien innerhalb dieser Produktordner entfallen. Nicht ausgewaehlte
Produkte bleiben einschliesslich ihrer Metadaten unveraendert. Beim vollstaendigen
Archiv-Sync bleiben nur auf dem Server vorhandene Produkte erhalten und werden gemeldet.
Entfallene Werkzeuge werden nur entfernt, wenn ihr Inhalt noch zum bisherigen gueltigen
Merkzettel passt; unbekannte oder serverseitig veraenderte Werkzeuge bleiben erhalten.
Andere Repositorydateien werden aktualisiert, aber nicht pauschal gespiegelt oder
geloescht. Buildausgaben, Paketablagen, Logs und die lokale Geheimkonfiguration sind
nicht Teil dieses Loeschumfangs. Details zu Sicherungen und Sperren stehen in
[howto.md](howto.md#4-eine-neue-version-einspielen).

**Die Paketversion wird lokal erhöht, vor dem Hochladen.** `opsi-build.sh --bump` ändert
nur die Kopie auf dem Server, und das nächste Hochladen überschriebe sie wieder. Ein Lauf
hält außerdem eine feste Reihenfolge ein: erst alles auf dem Windows-Rechner für alle
Produkte, dann einmal hochladen, dann der Server. So erreicht eine gerade geladene Datei den
Server im selben Lauf.
Panel und Shell verwenden für das Erhöhen dieselbe geprüfte Schreiblogik.
Kann `--bump` die Paketversion nicht sicher erhöhen, wird dieses Produkt als
fehlgeschlagen gemeldet und nicht gebaut; es wird nicht nur gewarnt und weitergemacht.
Bewusst im Analysefenster übersprungene Produkte werden getrennt von Fehlern
gezählt und bleiben von allen weiteren Schritten ausgeschlossen. Das macht
bereits gespeicherte Produkt- oder Analysedaten nicht rückgängig.

**Das Panel gleicht beim Start die Werkzeuge ab.** `bin/`, `common/`, `framework.toml` und
`framework.local.toml` gehen auf den Server, sobald sie sich vom dortigen Merkzettel unterscheiden — Produkte
nicht. Auch dieser Archivabgleich entfernt unveraenderte, laut bisherigem Merkzettel
entfallene Werkzeuge; lokal auf dem Server angepasste Altwerkzeuge werden mit Warnung
behalten. *Paket bauen* und *Serverstand abrufen* führen Skripte aus diesem Repository auf dem
Server aus; eine ältere Fassung dort liefe still mit falschem Ergebnis. Ohne
Serververbindung bleibt der Abgleich stumm.

**„Info → Version anzeigen“ braucht kein git.** Die Version kommt aus `framework.toml`,
der Stand dahinter aus der ersten Quelle, die etwas hergibt: `git-stand.txt` in einem
entpackten `git archive` (git setzt dort beim Packen Hash und Datum ein, im Repository steht
nur der Platzhalter), sonst `git` selbst — als einzige Quelle mit dem Hinweis auf lokale
Änderungen —, sonst die Dateien unter `.git` (`HEAD`, `refs/`, `packed-refs`) auf einem
Rechner ohne git. Fehlt alles, steht nur die Version da. Die git-Aufrufe laufen mit
`CREATE_NO_WINDOW`, sonst blitzten unter `pythonw` Konsolenfenster auf.

**Das Panel-Protokoll trennt Anzeige und Sitzungsdatei.** Die Anzeige enthält Uhrzeit,
Stufe und bekannten Produkt-/Aktionskontext; Folgezeilen bleiben ausgerichtet.
Wer nach oben scrollt, behält seine Leseposition, bis er wieder ganz unten ist.
*Anzeige leeren* leert nur die Anzeige. *Protokoll speichern* exportiert den aktuellen
lesbaren Anzeigetext über eine Dateiauswahl mit eindeutigem Namensvorschlag;
vorhandene Dateien werden nicht überschrieben. Die Sitzungsdateien bleiben im
bisherigen RFC-5424-Format.

Jede Sitzung reserviert ihre Datei exklusiv. Je `panel`-/`cli`-Präfix bleiben
30 abgeschlossene Logs plus alle aktiven Sitzungen erhalten. Ein Fehler beim Anlegen,
Schreiben, Flushen oder Schließen wird sichtbar: im Panel mit dauerhaftem Hinweis
außerhalb des einklappbaren Logbereichs, bei CLI-Läufen auf stderr. Der Auftrag läuft
deshalb weiter; der defekte Dateischreiber wird nicht still erneut geöffnet oder durch
eine scheinbar lückenlose Ersatzdatei ersetzt. Die Anzeige bleibt nutzbar.
Einzelheiten zu Export, Sperrdatei und Grenzen stehen in
[howto.md](howto.md#10-wenn-etwas-schiefgeht).

**Die Oberfläche fasst kein Widget aus einem Arbeitsthread an.** Arbeitsthreads schieben
ausschließlich Nachrichten in eine `queue.Queue`; ein `after`-Ticker im Hauptthread leert
sie. Tk ist nicht threadsicher.

Zwei Fenster müssen aber *rückwärts* wirken: der Arbeitsthread braucht eine Antwort, bevor
er weitermacht — das Bestätigungsfenster nach dem Analysieren und die Rückfrage vor dem
Löschen auf dem Server. Beide schieben deshalb ein `(kennung, …, Event, Kasten)` in
dieselbe Queue und blockieren auf dem `Event`. Das Fenster entsteht im Hauptthread, legt
die Antwort in den Kasten und setzt das `Event`. Das Schließkreuz zählt ausdrücklich als
Antwort — sonst hinge der Arbeitsthread für immer.

**Der Abgleich nach dem Analysieren liegt in `review.py`, nicht in der Oberfläche.** Eine
Prüfung, die nur beim Klicken greift, ist keine Prüfung: `--cli` muss unbeaufsichtigt
laufen und darf kein Fenster öffnen. Also berechnet `review.py` die Befunde ohne jedes
Tk, die Oberfläche zeigt sie in einem Fenster, der kopflose Betrieb schreibt dieselben
Zeilen ins Protokoll.

Die Fälle, bei denen ein Weitermachen sicher schiefgeht — ein `addLocal` mit unbekanntem
Feature, eine unbrauchbare Version, ein fehlendes `install.command` bei `generic` —
prüft zusätzlich `generate.py` und **bricht den Bau ab**. Damit hängt die Absicherung
nicht daran, ob jemand das Fenster gelesen hat.

**Typabhängige Felder stehen immer in der Feldliste, nur nicht immer im Fenster.** Die
Liste entsteht in `collect()`, also *bevor* das Fenster aufgeht. Richtete sie sich nach dem
gerade eingetragenen Typ, bekäme niemand das Feld für den Installationsbefehl zu sehen,
der den Typ erst im Fenster auf `generic` setzt — und der Bau bräche danach ab. Die Felder
tragen deshalb ein `only_on_installer_type` bzw. `only_on_rule`, und die Oberfläche blendet
sie beim Wechsel ein und aus.

**Das Erkennungsmuster wird nur gegen eine MSI geprüft.** Bei einer MSI ist
`ARPDISPLAYNAME` bzw. `ProductName` genau der Name, den Windows in die
Uninstall-Registry schreibt — also das, wonach `detect.displayName` sucht. Bei einer EXE
stammt `ProductName` aus der Versionsressource und hat mit dem Registrierungseintrag
nichts zu tun: Firefox nennt sich dort schlicht `Firefox`, in der Registry aber
`Mozilla Firefox (x64 de)`. Ein Vergleich wäre dort ein zuverlässiger Fehlalarm.

**Ein gewechselter ProductCode wird am UpgradeCode gemessen.** Bei manchen Herstellern —
Microsoft Edge etwa — ändert sich der ProductCode mit *jeder* Ausgabe; die Meldung allein
wäre reines Rauschen. Der UpgradeCode ist die Identität der Produktlinie: bleibt er gleich,
ist es ein normaler Versionssprung und ein Hinweis genügt. Ändert er sich mit, hat der
Hersteller die Produktidentität gewechselt — das ist eine Warnung wert.

**`review.py` schreibt `product.toml` zeilenweise um, nicht über ein TOML-Modul.** Die
Standardbibliothek kann TOML nur lesen; ein Neuschreiben verlöre sämtliche Kommentare —
gerade die erklärenden, die den Dateien ihren Wert geben. Geändert wird deshalb genau
die eine Zeile, samt Einrückung, Spaltenausrichtung und Kommentar am Zeilenende. Ein
`# TODO`-Merkposten verschwindet dabei vollständig, sobald das Feld gefüllt ist — auch
seine Fortsetzungszeilen, die sonst unter einem gesetzten Wert etwas Falsches behaupteten.
Mehrzeilige Werte und Listen werden vollständig ersetzt. Vor dem atomaren Dateiaustausch
wird die Ausgabe erneut geparst und mit der beabsichtigten Änderung verglichen:
Fremde Werte dürfen sich nicht ändern. Nicht unterstützte Schreibweisen werden mit
einem Fehler abgelehnt, statt die Originaldatei zu beschädigen. Aufräumpfade werden im
Editor zeilenweise eingegeben, damit ein Komma Bestandteil eines Pfades bleiben kann.
Derselbe atomare Schreibkern schützt auch Abhängigkeiten und Array-Tabellen.
CRLF und ein fehlender abschließender Zeilenumbruch bleiben erhalten.
Komplexe oder unbekannte Abhängigkeitsfelder sperren die einfache Produktliste,
damit keine Angaben verloren gehen. Eine während der Vorbereitung bemerkte
Dateiänderung wird nicht überschrieben; das ersetzt aber keine Mehrprozesssperre.
Die MSU-Neuanlage verwendet dieselbe Stringkodierung, und beide Produktvorlagen
werden vor dem Schreiben geparst. Analysehinweise bleiben Kommentare, auch wenn
sie Zeilenumbrüche enthalten.

**Bau und MSU-Übernahme erhalten den bisherigen Stand bei Fehlern.** Der neue Stand wird
in einem temporären Verzeichnis vorbereitet und erst nach erfolgreicher Erzeugung
ausgetauscht. Scheitert auch die Wiederherstellung nach einem Austauschfehler, bleibt
die Sicherung erhalten; die Fehlermeldung nennt ihren Pfad. Diese Sicherung vor einem
erneuten Versuch prüfen und wiederherstellen. Temporäre `.ofw-*`-Arbeitsverzeichnisse
und solche Sicherungen werden nicht mit übertragen; der Werkzeugmerkzettel bleibt enthalten.
Auch zurückgeholte Pakete werden erst nach vollständigem Empfang und erfolgreichem
SSH-Ende freigegeben. Eine Prüfsummendatei allein gilt nicht als Paket.

**Nur der aktive Auftrag darf das Panel wieder freigeben.** Jeder Auftrag bekommt
eine eigene Kennung, auch der Werkzeugabgleich beim Start. Ein bereits geöffnetes
Dialogfenster kann keinen zweiten Auftrag starten oder währenddessen Produktdaten
schreiben. Wird ein Download-Dialog geschlossen, bleibt die Sperre bis zum Ende
seiner laufenden Arbeit bestehen; verspätete Ergebnisse ändern das geschlossene
Fenster nicht mehr.

**Teilerfolge und unbekannte Stände bleiben sichtbar.** Das Protokoll nennt
abgeschlossene Teilschritte und nicht mehr bearbeitete Produkte getrennt. Nach einem
Server-Teilfehler wird der Stand erneut abgefragt. Bei einem Abbruch wird stattdessen
ohne neue Verbindung der alte Stand als unbekannt markiert. Fehler bei der
Herstellerprüfung zählen nicht als „aktuell“; eine letzte bekannte Version bleibt
mit `?` gekennzeichnet sichtbar.

**Was im Bestätigungsfenster steht, beschreibt der Feldkatalog `FIELDS` in `review.py` —
einmal.** Er nennt je Feld die Sektion, die Art (`text`, `auswahl`, `zahl`, `liste`,
`zeilen`, `features`, `ja_nein_leer`, `datei`), die Registerkarte im Fenster und bei Bedarf die Installertypen, zu
denen es gehört. Daraus baut `collect()` die Liste, die Oberfläche wählt danach ihr Bedienelement,
und `apply()` schlägt darin nach, wie der Wert zu schreiben ist. Anzeigen und
Speichern können dadurch nicht auseinanderlaufen. Ein Feld, dessen Beschriftung nicht sagt,
was hineingehört, trägt dort auch seinen Mouse-Over (`tip`) — `urlRegex` etwa mit je einem
Beispiel; die Legende der Installertypen entsteht aus `TYPE_LABELS` in `generate.py`. Die
Kennung eines Feldes ist
`section.key` und nicht der Schlüssel allein: `[install] command` und
`[uninstall] command` heißen beide `command`.

**Die Array-Tabellen beschreibt der Katalog `BLOCKS` in `review.py`.** `[[pre.registry]]`,
`[[pre.command]]`, `[[post.registry]]`, `[[post.command]]`, `[[payload]]` und
`[[property]]` stehen dort mit ihren Angaben, der Registerkarte und den Spalten der Tabelle.
Geprüft wird ein Block mit denselben Funktionen aus `generate.py`, die auch der Bau benutzt
(`registry_entries`, `command_entries`, `own_property_entries`). `set_blocks()` ändert
unveränderte Blöcke nicht, bei geänderten nur die geänderten Zeilen, und liest das Ergebnis
vor dem Schreiben mit `tomllib` zur Probe.

**„Lässt sich nicht entfernen" und „beim Aktualisieren nicht vorher entfernen" sind
zweierlei.** Microsoft Edge etwa wechselt mit jeder Ausgabe den ProductCode, weshalb das
Framework vor jedem Update erst entfernen würde — überflüssig, das MSI kann es selbst.
Deinstallieren lässt sich Edge trotzdem. Deshalb
`[uninstall] possible` für die Frage *kann die Aktion etwas ausrichten* und
`[install] overinstall` für *muss beim Update vorher entfernt werden*. Das zweite wird aus
dem ersten vorbelegt — was sich nicht entfernen lässt, wird überinstalliert —, ist aber
einzeln setzbar. Beides auf `false` ist ein Widerspruch und bricht den Bau ab.

Die Art entscheidet auch über die Schreibweise. Ein Wahrheitswert gehört unquotiert in die
Datei (`possible = false`) und eine Zahl ebenso (`minSpaceMB = 20000`) — quotiert wären
beide still falsch: `generate.py` rechnet mit einer Zeichenkette nicht, und
`resolve_uninstall()` bricht den Bau ab. Fehlt die Sektion, wird sie angelegt; die
allermeisten `product.toml` haben gar kein `[uninstall]`.

**Das Löschen auf dem Server zählt vorher die Clients.** `opsi-package-manager -r` nimmt
ein Produkt vom Depot, lässt aber die `ProductOnClient`-Datensätze stehen. Danach melden
diese Rechner es weiterhin als installiert, ohne dass sich noch `uninstall` setzen ließe —
die Software bleibt liegen, und opsi hat kein Mittel mehr, sie zu entfernen. Deshalb
verweigert `product-remove.py` den Dienst, solange Clients gemeldet werden. Dieselbe Sperre
greift, wenn sich die Zahl **nicht ermitteln** ließ: „konnte nicht nachsehen" ist nicht
dasselbe wie „niemand hat es".

**`opsi-package-manager` läuft beim Löschen mit `-v`.** Ohne `-q` oder `-v` startet er eine
curses-Oberfläche, die ein Terminal braucht; über SSH mit mitgelesener Ausgabe scheitert
sie. `-v` schreibt die Meldungen stattdessen als Log.

**Prozessnamen ohne `.exe`.** `Get-Process` erwartet den blossen Namen; die Normalisierung
passiert beim Bauen in Python, nicht im opsi-Skript.

**Blockierende Programme werden hart beendet, aber mit Vorwarnung.** `Stop-Process -Force`
ist `TerminateProcess`: kein `WM_CLOSE`, also auch keine Rückfrage „speichern?". Das sanfte
`CloseMainWindow()` scheidet aus — opsi-script läuft als `SYSTEM` in Session 0 und sieht die
Fenster der Benutzersitzung nicht, `MainWindowHandle` bliebe `0`. Statt dessen nennt
`Sub_ofw_close_processes` die Programme und wartet bis zu `kill_wait_seconds`, bevor es
beendet; der Benutzer speichert in dieser Zeit selbst. Gewartet wird mit `Wait-Process`,
nicht mit `sleepSeconds`: Es geht weiter, sobald der letzte Prozess weg ist, und die Frist
ist damit eine Obergrenze. Schließt der Benutzer alles, fällt das harte Beenden ganz aus. Die Warnung geht zweifach hinaus: als `Message` ins
opsi-script-Fenster und als `msg.exe`-Popup in die Sitzung. Der erste Weg allein genügt
nicht, weil opsiclientd das Fenster je nach `action_processor_desktop` auf dem
winlogon-Desktop zeichnet, wo der angemeldete Benutzer es nicht sieht; der zweite allein
auch nicht, weil `msg.exe` auf Windows Home fehlt. Gewartet wird nur auf die Uhr — ein
Dialog mit Knopf (`Pause`, `stringinput`) hinge auf dem falschen Desktop für immer. Ist
niemand angemeldet
(`Win32_ComputerSystem.UserName` leer), entfällt die Frist — es gibt nichts zu retten, und
ein Lauf beim Hochfahren soll nicht warten. Gesammelt wird in einem ersten Durchgang: sonst
bekäme man bei drei Programmen drei Fristen nacheinander. Nach dem Beenden wird nachgeprüft;
was dann noch läuft, ist ein Fehlschlag mit Namen statt ein rätselhafter Exitcode.

**Drei Fundstellen für die Prüfadresse, kein eigener Katalog.** Woher weiß man, wo ein
Hersteller seine aktuelle Version nennt? Evergreen, GitHub und Chocolatey wissen es je für
einen Teil des Bestands, und keiner für alles — also fragt das Panel alle drei und überlässt
die Wahl dem Benutzer. Eine eigene Liste zu pflegen wäre dieselbe Arbeit noch einmal, nur
schlechter gepflegt. Fällt eine der drei aus, wird von Hand eingetragen; keine davon ist
Voraussetzung für irgendetwas.

Die Suche, das Lesen eines Manifests, die Adress-/Feldpruefung und der Probelauf
nach dem Uebernehmen laufen im Hintergrund. Die Aktionstasten sind waehrenddessen
gesperrt; bearbeitete Felder machen ausstehende Such-/Pruefergebnisse ungueltig.
Dialogschliessen verwirft diese Antworten, beendet aber keinen laufenden HTTP-Aufruf.
Der Auftrag bleibt bis zum verarbeiteten Abschluss reserviert. Bereits uebernommene
Einstellungen bleiben gespeichert; ihr Probelauf meldet das Ergebnis auch nach
Dialogschluss im Protokoll und aktualisiert die Produktliste.

**Die Herstellerversion wird gespeichert, nicht abgefragt, wenn man sie braucht.** Das
Framework arbeitet an zwei Stellen: dort, wo es Internet gibt, und dort, wo der opsi-Server
steht. Nur am ersten Ort lässt sich beim Hersteller nachfragen, sichtbar sein muss die
Antwort an beiden. Deshalb legt `versioncheck.py` sie als `products/<id>/check.json` ab —
klein, Text, versioniert wie `probe.json`. Die Spalte *Version Hersteller* liest nur diese
Datei und braucht selbst kein Netz. Aus demselben Grund läuft die Prüfung **nur auf
Anforderung**: in „Alles ausführen" liefe sie am Server in lauter Zeitüberschreitungen.
Verglichen wird ohne Paketversion und ohne abschließende Nullgruppen — die MSI sagt
`156.0.0.0`, der Hersteller `156.0`, und beides ist derselbe Stand.

**Die Download-Adresse wird abgelesen, nicht zusammengesetzt.** Eine Adresse mit
Versionsnummer veraltet mit jedem Release, und *Von URL laden* lädt dann fehlerfrei — also
unbemerkt — die alte Datei. Naheliegend wäre ein `{version}` in der Adresse; das scheitert
daran, dass die geprüfte Version oft schon umgeformt ist (Python `3.13.15150`, Git
`2.55.0.5`) und sich die Umformung nicht umkehren lässt. Stattdessen liest ein regulärer
Ausdruck die Adresse dort ab, wo der Hersteller sie selbst nennt: in der Antwort der
GitHub-API, auf der Downloadseite, in einer Verzeichnisliste (`urlPage`, `urlRegex`,
`urlPick`). Ein HTML-Parser brächte dafür nichts, was gebraucht wird, und wäre die erste
Fremdabhängigkeit. Abgelesen wird bei jedem Laden neu; scheitert es, ist das ein Fehler und
kein Anlass, auf die feste Adresse auszuweichen — genau dieses stille Ausweichen war das
Problem. Die Untersuchung dazu steht in
[docs/download-adressen.md](docs/download-adressen.md).

**Was nicht behoben werden kann, wird wenigstens sichtbar.** Die Spalte *URL* zeigt je
Produkt, ob die Adresse veralten kann, und bei einer festen Adresse mit Versionsnummer warnt
*Von URL laden* im Protokoll, sobald der Hersteller weiter ist. Jedes Zeichen der Spalte hat
einen eigenen Mouse-Over, der mit dem Zeichen selbst beginnt und sagt, was zu tun ist — die
Legende an der Überschrift allein hülfe nicht, weil dort nicht steht, welche Versionsnummer
in genau dieser Adresse steckt.

**Eine festgeschriebene Version bewegt sich nicht mit.** Wo die Datei ihre Produktversion
nicht verrät, steht sie von Hand in `[source] version`. Kommt eine neue Datei, bleibt der
Wert stehen: das Paket behauptet die alte Version, installiert die neue, und beim nächsten
Update hält der Client seine für neuer als das Paket und überspringt es. *Analysieren*
schlägt deshalb die Herstellerversion aus `check.json` vor, wenn der Hersteller weiter ist
**und** die Datei ihn wahrscheinlich enthält — neu in diesem Lauf, oder nach der letzten
Prüfung von einer Adresse geladen, die immer das Neueste liefert. Nicht bei einer festen
Adresse mit Versionsnummer: die liefert gerade die alte Datei. Der Vergleich lebt in
`panel_status.py`, nicht in `review.py` — die Herstellerversion gehört zum Panel.

**Tests hängen nicht an `products/`.** Was dort liegt, hängt am jeweiligen opsi-Server, ist
bis auf `product.toml`, `probe.json`, `version.json` und `check.json` nicht versioniert und
kann jederzeit verschwinden. Die Tests bauen sich ihre Produkte deshalb in einem Wegwerfverzeichnis selbst.

**opsi-Skripte sind reines ASCII.** Damit gibt es keine Frage nach der Kodierung —
deutsche Texte werden ohne Umlaute geschrieben. `product.toml` und die Dokumentation dürfen
Umlaute enthalten.

---

## Tests

```bash
python -m unittest discover -s tests
```

766 Tests in sechzehn Dateien:

| Datei | Prüft |
|---|---|
| `test_generate.py` | Typtabelle, `$`-Invariante, Blöcke, eigene Properties und `property_args`, Inno-Aufgaben, Abbruchpfade des Baus |
| `test_versioncheck.py` | Auswertung der Herstellerauskunft in JSON, XML und Rohtext (Pfad, Ausdruck, Ersatz, Grenzfälle), `check.json` über einen Fehlschlag hinweg, die drei Fundstellen für die Prüfadresse, Vergleich Hersteller gegen lokal, der Versionsvorschlag bei festgeschriebener Version |
| `test_panel_checkurl.py` | Asynchrone Pruefadresssuche mit echtem isoliertem Tk, alle Netzpfade, veraltete Antworten, Dialogschluss, Fehler und Auftragsbesitz; gemeinsamer Dialoghelfer und Folgeaufruf des Download-Dialogs |
| `test_downloadurl.py` | Die Download-Adresse: `urlRegex` an GitHub-JSON und HTML, `highest`, der eine Ablauf `resolve()` (Seite aus `urlPage` oder `checkUrl`, `{version}`, keine doppelte Anfrage, Regel ohne Seite), Vorschläge für Seite und Ausdruck, `check()` mit und ohne Prüfadresse, die Spalte URL samt Erklärungen, *Von URL laden* ohne stilles Ausweichen, die Entscheidungen des Dialogs (`prefill`, `page_hint`, `plan`) |
| `test_archive.py` | Der Installer im ZIP-Archiv: Auswahl ohne Raten, `urlUnpack`, blankes ZIP gegen EXE mit Entpacker, Auspacken genau ans Ziel; *Von URL laden* und *Neues Paket anlegen* mit einem Archiv |
| `test_probe.py` | Typerkennung in beiden Kodierungen, Blockgrenze, Version aus dem Namen beim Hersteller (an echten Installernamen, in beide Richtungen) und der gemerkte Quellname |
| `test_driverpackage.py` | Der Typ `treiberpaket` von vorn bis hinten: Typtabelle, ein ganzer Bau, das Lesen der `.inf` (Version, Geräte, Katalog), das Erkennen eines ZIP-Archivs mit Entpacker, Anlegen eines Produkts aus einem Ordner, Befunde im Fenster |
| `test_inno.py` | Setup-Typen, Komponenten und Aufgaben aus im Test erzeugten Setups, dazu echte Installer, sofern sie vorliegen |
| `test_review.py` | Befunde, Feldkatalog, Zurückschreiben einzelner Zeilen und ganzer Blöcke, Merkposten, Vorschau des Aufrufs, Bildgröße; dazu Stellen der opsi-Skripte (Installer-Log, Erkennungswege, Dell-BIOS) |
| [test_review_safety.py](tests/test_review_safety.py) | Semantisch geprüfte atomare TOML-Änderungen, Abhängigkeiten, Blockeditor, Kodierung, Zeilenenden und simulierte Schreib-/Austauschkonflikte |
| [test_import_safety.py](tests/test_import_safety.py) | Transaktionale MSU-Übernahme und sichere Produktvorlagen einschließlich Analysekommentaren |
| `test_msuimport.py` | Begleitdateien, Quellenreihenfolge, Prüfsummen |
| [test_panel_msu.py](tests/test_panel_msu.py) | Zielgebundene MSU-Angaben, sichere Build-Automatik, Checkpoints, manuelle Konflikte, Speichern/Wiederladen und echte isolierte Tk-Dialoge |
| `test_ofwhttp.py` | Der Dateiname, den ein Server beim Ausliefern nennt: Content-Disposition, Zieladresse, Prozentkodierung; gzip-komprimierte Antworten |
| `test_logfile.py` | Das Protokoll in `logs/`: Datensätze nach RFC 5424, Schweregrad und Einstufung, Blöcke, Aktionskennung je Faden, Aufbewahrung |
| [test_log_reliability.py](tests/test_log_reliability.py) | Fehlerzustände und Warnwege, exklusive Sitzungen in echten Parallelprozessen, aktive Logs bei Rotation und Prozessabbruch, lesbare Anzeige/Export, Kontext, CLI-/Starterpfade und echtes isoliertes Tk einschließlich Scrollposition |
| `test_transport.py`, `test_transport_bundle.py` | WSL-Quelladressbindung, Aufruf zum Entfernen, Archiv-Snapshot mit Besitzpruefung und Rollback, Merkzettel zuletzt, rsync-Befehl, Auspacken der zurückgeholten Pakete |
| `test_panel_buttons.py` | Jeder Knopf und jeder Menüpunkt des Hauptfensters einmal ausgelöst, mit echten Hintergrundfäden, in einem Wegwerf-Repository und ohne Netz, SSH oder Unterprozesse; kein Auftrag darf hängen bleiben oder einen Fehler im Fenster auslösen |
| `test_framework_local.py` | `framework.local.toml`: nur das Präfix überschreiben, Tippfehler und falsche Typen als Fehler, `[framework]` nicht lokal änderbar, Panel ohne stilles leeres Präfix, Eintrag in `.gitignore` |
| `test_depot_list.py` | Serverstand, gebaute Pakete, Versionsvergleich und Sortierung der Vergleichszeichen; aus dem Panel Ablauf eines Laufs, Paketversion, Serverabgleich und Werkzeugabgleich; *Version anzeigen* ohne git, aus `.git` und aus einem Archiv |
| `test_product_remove.py` | Sperren beim Löschen, Aufruf von `opsi-package-manager` |
| `test_opsi_build.py` | `opsi-build.sh` mit `--no-package` in einem Wegwerf-Repository; Ergebniszeile und sicherer `--bump`, sofern `bash` und `python3` vorhanden sind |
| `test_panel_table.py` | Die Produktliste an einem echten Tk-Baum im versteckten Fenster: Zeilen aus `products/`, Vergleichszeichen, Sortierung, Zeilen nur vom Server, Auswahl |
| `test_panel_module.py` | Die Aufteilung selbst: kein Modul holt `tkinter` beim Import, der kopflose Kern kennt es gar nicht, kein Dialog importiert das Fenster, keine Funktion vergibt einen Modulnamen |

Dazu rendert `python bin/build/generate.py --selftest` jeden Installertyp und prüft die
`$`-Invariante.

Nicht automatisch prüfbar ist der opsi-script-Code selbst: er läuft nur auf einem
Windows-Client mit opsi-script.

---

## Typen ohne Uninstall-Eintrag

**Windows-Updates** (`source.type = "msu"`) brauchen zwei Dinge, die gewöhnliche
Installer nicht brauchen:

* eine Erkennung, die **nicht** über die Uninstall-Registry geht — ein Update steht in
  keinem Uninstall-Schlüssel. Beim Kumulativupdate ist es die Windows-Buildnummer
  (`detect.targetBuild`), bei jeder anderen `.msu` die KB-Nummer (`detect.kb`): ein
  .NET-Rollup oder ein Servicing-Stack-Update ändert den Windows-Build nicht;
* einen **zweistufigen Ablauf**: ein solches Update wirkt erst nach dem Neustart, also
  läuft das Skript danach ein zweites Mal und weist nach, dass es angekommen ist.

Dazu gehört `bin/win/msuimport.py` und das Fenster *MSU-Update verwalten*: es übernimmt
die `.msu` samt Erscheinungsdatum, Erkennungsangabe und Prüfsumme aus den Begleitdateien
neben der Datei. KB, Build, Datum und Update-Beschreibung gehören dabei zur gewählten
Zieldatei, nicht zum ersten Treffer in der Liste. Ein eindeutig neuerer Build derselben
Buildreihe wird automatisch Ziel; ältere Checkpoints ändern es nicht. Bei unbekannten
oder gleichrangigen Kandidaten beziehungsweise verschiedenen Buildreihen ist
*Als Ziel markieren* erforderlich. Dateigröße und numerische KB-Reihenfolge entscheiden
nicht. Manuelle Eingaben bleiben erhalten; bekannte Widersprüche sperren die Übernahme.
Dateibezogene Angaben bleiben auch nach Speichern und Wiederöffnen erhalten.
Beim Analysieren einer MSU wird das konfigurierte Paketdatum angezeigt:
Die Datei enthält keine EXE-/MSI-Dateiversion. Ein fehlendes Paketdatum wird
weiterhin ausdrücklich gemeldet.
Wer daran arbeitet, sollte zuerst
[docs/windows-updates.md](docs/windows-updates.md) lesen — dort steht, warum DISM und
nicht `wusa` und warum der Patchstand aus `CurrentBuild`+`UBR` kommt und nicht aus `LCUVer`.

**Defender-Updates** (Signaturen und Plattform) hinterlassen ebenfalls keinen
Uninstall-Eintrag, ihre Version lässt sich aber abfragen. Dafür gibt es
`detect.versionCommand` — eine PowerShell-Zeile in `product.toml`, die die installierte
Version ausgibt:

```toml
[detect]
versionCommand = "(Get-MpComputerStatus).AMProductVersion"
```

Ein Verzicht auf die Nachprüfung wäre bei Virensignaturen die teuerste Abkürzung: schlägt
das Update still fehl, meldete opsi `installed`, und niemand merkt, dass die Signaturen
alt sind.

Dazu der Typ **`selfextract`** für EXE-Dateien, die von sich aus still durchlaufen und
keine Schalter nehmen, und **`installshield-pftw`** für PackageForTheWeb-Entpacker.

**Treiberpakete (.inf-Dateien)** stehen ebenfalls in keinem Uninstall-Schlüssel. Der Typ
`treiberpaket` spielt die `.inf` samt Katalog über `pnputil` in den Treiberspeicher von
Windows ein — am Setup des Herstellers vorbei, das sich oft gar nicht still ausführen lässt
— und sieht dort auch nach, ob und in welcher Version das Paket vorhanden ist. Gesucht wird
über den Originalnamen der `.inf`; der veröffentlichte Name (`oem12.inf`) ist auf jedem
Client ein anderer. Ist das Gerät nicht angeschlossen, liegt der Treiber bereit, und das ist
ein Erfolg, kein Fehler. Auf einem Client ist das noch nicht gelaufen; was der erste Lauf
zeigen muss, steht in [docs/treiberpakete.md](docs/treiberpakete.md).

**Dell-BIOS-Updates** laufen über den Typ `delldup` zweistufig wie das Kumulativupdate:
bereitstellen, neu starten — ob sofort, regelt die Property `reboot_policy` —, dann
`Win32_BIOS` gegen `source.version` prüfen. Vorher prüft das Skript Hersteller, Netzteil und
BitLocker. Welcher Test vor dem Einsatz auf einem entbehrlichen Gerät nötig ist, steht in
[docs/dell-bios.md](docs/dell-bios.md).

---

## Was bewusst außerhalb bleibt

**Die Treiber der Rechner-Hardware** — Chipsatz, Netzwerk, Grafik. Dafür gibt es mit
`opsi-win-driver-update` ein fertiges uib-Produkt: Es verteilt die Treiber, die im
Treiberrepository eines Netboot-Produkts liegen, und ordnet sie über Hersteller und Modell
aus der Inventarisierung zu. Das ist ein eigener Mechanismus mit eigenen Verzeichnissen —
hier wäre nichts zu bauen, sondern nur nachzubauen. Wie der Weg aussieht, was er voraussetzt
und welche Treiber ihn überhaupt wert sind, steht in
[docs/treiber-updates.md](docs/treiber-updates.md).

Nicht gemeint ist der Treiber eines **einzelnen Geräts**, das an beliebigen Rechnern hängen
kann — ein Etikettendrucker, ein Scanner. Das ist ein gewöhnliches Produkt vom Typ
`treiberpaket`, siehe oben.
