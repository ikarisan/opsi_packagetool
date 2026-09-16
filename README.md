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
products/<id>/     product.toml, probe.json, version.json, files/, payload/
framework.toml     Projektname, Version, Produkt-Praefix, Depot-Pfad
bin/win/           Windows: fetch, probe, review, newproduct, msuimport,
                   transport, ofwhttp, Panel
bin/build/         Ubuntu:  generate.py, opsi-build.sh, depot-list.py,
                   product-remove.py
docs/              Vertiefung zu den schwierigen Typen
tests/             ausfuehrbare Pruefungen der Windows- und Build-Seite
build/             erzeugt, nicht versioniert
dist/              zurueckgeholte Pakete, nicht versioniert
```

### Zwei Umgebungen, klar getrennt

| Schritt | Wo | Werkzeug |
|---|---|---|
| Herunterladen | Windows | `bin/win/fetch.py` |
| Binäranalyse | Windows | `bin/win/probe.py` → `probe.json` |
| Windows-Updates übernehmen | Windows | `bin/win/msuimport.py` |
| Bauen, Paketieren | Ubuntu 24.04 | `bin/build/opsi-build.sh` → `generate.py` |
| Serverstand abfragen | Ubuntu | `bin/build/depot-list.py` |
| Produkt vom Server entfernen | Ubuntu | `bin/build/product-remove.py` |
| Steuerung | Windows | `bin/win/opsi_panel.py` |
| Neues Produkt anlegen | Windows | `bin/win/newproduct.py` |

Die Analyse läuft unter Windows, weil dort die nativen Schnittstellen zur Verfügung stehen:
`msi.dll` für MSI-Datenbanken (ProductVersion, ProductCode, Feature-Tabelle) und
`version.dll` für den Versionsblock einer EXE — beides über `ctypes`, ohne pywin32.
Dadurch braucht der opsi-Server **keinerlei** Zusatzpakete; `tomllib` aus Python 3.12
genügt.

`probe.json` ist die Brücke zwischen beiden Seiten. Sie wird mitversioniert, und der Build
bricht ab, wenn sie nicht zur vorliegenden Installerdatei passt (Abgleich von Name und
Größe). Das fängt den Fall „neue Version abgelegt, `probe.py` vergessen" ab.

---

## Wie ein Paket zur Laufzeit arbeitet

`setup.opsiscript` ist ein reiner Ablaufplan ohne produktspezifisches Wissen:

```
Sub_ofw_init              Properties lesen, abgeleitete Werte bilden
Sub_ofw_preflight         64-Bit, Windows-Build, Plattenplatz, Datei da,
                          ausstehender Neustart, blockierende Prozesse
Sub_ofw_detect            vorhandene Installation suchen
Sub_ofw_decide            entscheiden: installieren / entfernen+installieren / ueberspringen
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

1. **Buildnummer von Windows**, wenn der Typ `detect_mode = "osbuild"` hat — für
   Kumulativupdates, die in keinem Uninstall-Schlüssel stehen
2. **Versionsbefehl** aus `detect.versionCommand`, falls gesetzt — eine PowerShell-Zeile
   für Programme ohne Uninstall-Eintrag, etwa Defender-Updates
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
  Dell-DUP dagegen 2, 6 und 14.
- Die häufigen Codes werden in Klartext übersetzt, getrennt nach Typ (MSI 1603, 1618,
  1619, 1624, 1638 …; Inno; NSIS; delldup; DISM).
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

Dazu kommen sechs optionale Felder, die jeweils eine Vorgabe haben. Sie stehen nur bei den
Typen, die davon abweichen:

| Feld | Vorgabe | Wofür |
|---|---|---|
| `reboot_codes` | `(3010, 1641)` | Exitcodes, die kein Fehler sind, sondern ein angeforderter Neustart |
| `skip_codes` | `()` | „es gab nichts zu tun" — kein Fehler, aber auch kein Vollzug |
| `needs_installer` | `True` | `files` rollt nur `payload/` aus und hat gar keine Installerdatei |
| `copy_source_dir` | `False` | das ganze `files/` kommt ins Paket statt nur der einen Datei — für die Checkpoint-Kette bei Windows-Updates |
| `detect_mode` | `""` | `"osbuild"` schaltet auf Erkennung über die Windows-Buildnummer |
| `reboot_style` | `"end"` | `"immediate"` lässt den ActionRequest stehen, damit das Skript nach dem Neustart nachprüfen kann |
| `version_required` | `False` | die Datei trägt keine Version, `[source] version` ist Pflicht |
| `removable` | `True` | `False` für Produkte, bei denen *Deinstallieren* nichts ausrichten kann: die Aktion meldet dann ehrlich einen Fehlschlag, und beim Aktualisieren wird überinstalliert statt vorher entfernt |
| `removal_note` | `""` | die Begründung, die dabei im Log steht |

Damit steht auch die *Bedeutung* der Rückgabewerte und das Verhalten beim Neustart in
derselben Tabelle wie die Schalter, statt im opsi-Skript fest verdrahtet zu sein.

Die letzten fünf sind **Vorbelegungen, keine Festlegungen** — `[detect]` und `[uninstall]`
in `product.toml` entscheiden. Der Dateityp sagt eben nicht alles: eine `.msu` kann ein
Kumulativupdate sein oder ein .NET-Rollup, und die Defender-Plattform ist eine gewöhnliche
selbstentpackende EXE, die sich trotzdem nicht entfernen lässt.

Drei Typen nutzen das:

- **`delldup`** — bei einem Dell Update Package ist der Erfolgsfall nicht 0, sondern **2**:
  die EXE flasht nicht selbst, sie legt die Firmware für den nächsten POST bereit. Siehe
  [docs/dell-bios.md](docs/dell-bios.md).
- **`msu`** — Windows-Updates wirken erst nach dem Neustart. Siehe
  [docs/windows-updates.md](docs/windows-updates.md).
- **`installshield-pftw`** — ein PackageForTheWeb-Entpacker um eine InstallShield-
  Installation. Er kennt `/v` nicht; sein `/s` macht nur ihn selbst still, Schalter für
  das innere `setup.exe` gehören hinter `/a`.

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

Bewusst nicht aufgenommen, weil sie eigene Code-Pfade bräuchten: **MSIX/APPX** (steht nicht
in der Uninstall-Registry, braucht `Get-AppxProvisionedPackage`), **PortableApps** (kein
Installer, sondern Entpacken plus Verknüpfung), **Qt Installer Framework** (nur mit
mitgeliefertem Steuerskript) und **Winget** (setzt Internet auf dem Client voraus). Für
alles Übrige genügt `type = "generic"` mit `install.command`.

Kein Installer, sondern reines Ausrollen von Dateien: dafür gibt es `type = "files"` mit
`[[payload]]`-Einträgen — siehe [howto.md](howto.md), Abschnitt 5.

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

**Der Serverstand kommt aus zwei Quellen.** Für das Depot fragt `bin/build/depot-list.py`
`opsi-cli --output-format json package list` ab und filtert auf das Präfix. Das ist die
Quelle, die auch die WebGUI benutzt — eine frühere Fassung las stattdessen
`/var/lib/opsi/depot/<id>/OPSI/control.toml`, was an Leserechten scheitern konnte und den
Unterschied zwischen „nicht da" und „nicht lesbar" verschluckte. Dazu liest es das per
*Hochladen* übertragene Repository auf dem Server, nach derselben Regel wie das Panel. Die
Produktliste zeigt so drei Stände nebeneinander — lokal, Server, Depot — und dazwischen je
ein farbiges Zeichen, wie der linke zum rechten steht. Eingefärbt wird nur die Zelle; das
kann erst Tk 9 (`tag cell`).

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

**Eine SSH-Verbindung je Phase, nicht je Produkt.** Hochladen, Bauen und Einspielen, Abholen
und Aufräumen laufen für alle ausgewählten Produkte jeweils in einem Aufruf. Eine offene
Verbindung wiederzuverwenden (`ControlMaster`) kann das Windows-OpenSSH nicht — deshalb
wird gebündelt: das Archiv geht über die Standardeingabe der Verbindung, die es auspackt,
die Pakete kommen als tar-Strom zurück, und `opsi-build.sh` bekommt alle Produkte auf einmal
und meldet in seiner letzten Zeile (`OFW-ERGEBNIS erfolgreich=… fehlgeschlagen=…`), welche
geklappt haben. Der Merkzettel der Werkzeuge reist als letzter Archiveintrag bzw. mit
`rsync --delay-updates` mit und kommt so nie vor dem an, was er beschreibt.

**Die Paketversion wird lokal erhöht, vor dem Hochladen.** `opsi-build.sh --bump` änderte
die Kopie auf dem Server, und das nächste Hochladen überschrieb sie wieder. Ein Lauf hält
außerdem eine feste Reihenfolge ein: erst alles auf dem Windows-Rechner für alle Produkte,
dann einmal hochladen, dann der Server. Vorher lief das Hochladen vorweg, und eine gerade
geladene Datei erreichte den Server erst beim nächsten Mal.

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
Liste entsteht in `sammle()`, also *bevor* das Fenster aufgeht. Richtete sie sich nach dem
gerade eingetragenen Typ, bekäme niemand das Feld für den Installationsbefehl zu sehen,
der den Typ erst im Fenster auf `generic` setzt — und der Bau bräche danach ab. Die Felder
tragen deshalb ein `nur_bei_typ`, und die Oberfläche blendet sie beim Wechsel ein und aus.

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

**Was im Bestätigungsfenster steht, beschreibt der Feldkatalog `FELDER` in `review.py` —
einmal.** Er nennt je Feld die Sektion, die Art (`text`, `auswahl`, `zahl`, `liste`,
`zeilen`, `features`, `ja_nein_leer`, `datei`), die Registerkarte im Fenster und bei Bedarf die Installertypen, zu
denen es gehört. Daraus baut `sammle()` die Liste, die Oberfläche wählt danach ihr Bedienelement,
und `uebernehmen()` schlägt darin nach, wie der Wert zu schreiben ist. Vorher stand das
doppelt da — als Liste in `sammle()` und als Dictionary in `uebernehmen()`; wer nur eines
änderte, bekam ein Feld, das sich anzeigen, aber nicht speichern ließ. Die Kennung eines
Feldes ist `sektion.schluessel` und nicht der Schlüssel allein: `[install] command` und
`[uninstall] command` heißen beide `command`.

**„Lässt sich nicht entfernen" und „beim Aktualisieren nicht vorher entfernen" sind
zweierlei.** Sie hingen an einem Schalter, und das ging bei Microsoft Edge auf: der wechselt
mit jeder Ausgabe den ProductCode, weshalb das Framework vor jedem Update erst entfernt —
überflüssig, das MSI kann es selbst. Deinstallieren lässt sich Edge trotzdem. Deshalb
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

**Prozessnamen ohne `.exe`.** `Get-Process` erwartet den blossen Namen; die Normalisierung
passiert beim Bauen in Python, nicht im opsi-Skript.

**Tests hängen nicht an `products/`.** Was dort liegt, hängt am jeweiligen opsi-Server, ist
nicht versioniert und kann jederzeit verschwinden. Tests, die echte Produkte benutzten,
wurden genau dadurch einmal rot, ohne dass an der Anwendung etwas falsch war. Sie bauen
sich ihre Produkte deshalb in einem Wegwerfverzeichnis selbst.

**opsi-Skripte sind reines ASCII.** Damit gibt es keine Frage nach der Kodierung —
deutsche Texte werden ohne Umlaute geschrieben. `product.toml` und die Dokumentation dürfen
Umlaute enthalten.

---

## Prüfstand

Was tatsächlich verifiziert ist — und was nicht.

**Automatisierte Prüfungen:** `python -m unittest discover -s tests` — derzeit 443 Tests
in zehn Dateien: `generate.py` (Typtabelle, Invariante, Inno-Aufgaben), `probe.py`
(Typerkennung in beiden Kodierungen, Blockgrenze), `inno.py` (Komponenten und Aufgaben aus
im Test erzeugten Setups, dazu echte Installer, sofern sie vorliegen), `review.py` (Befunde, Zurückschreiben, Merkposten),
`msuimport.py` (Begleitdateien, Quellenreihenfolge, Prüfsummen), `transport.py` (auch die
gebündelten Archive und Befehle), das Panel (Ablauf eines Laufs, Paketversion,
Versionsvergleich), `depot-list.py`, `product-remove.py` (die Sperren beim Löschen) und
`opsi-build.sh` selbst — mit `--no-package` in einem Wegwerf-Repository, sofern `bash` und
`python3` da sind. Dazu
`generate.py --selftest`, das jeden Installertyp rendert und die `$`-Invariante prüft.

**Verifiziert gegen echte opsi-Werkzeuge** (opsi-utils 4.3.30.7 in WSL Ubuntu 24.04,
Python 3.12.3):

- `opsi-makepackage` akzeptiert die erzeugte `control.toml` und baut `.opsi`, `.opsi.md5`
  und `.opsi.zsync` — die zsync-Datei entsteht ohne Zutun, wie behauptet
- die Properties überstehen das Paket unverändert, inklusive der aus der MSI gelesenen
  Feature-Werte und der mehrzeiligen Beschreibungen
- `opsi-build.sh` läuft unter echtem Linux-Bash; `preinst`/`postinst` sind ausführbar,
  alle Skripte sind reines LF-ASCII

**Verifiziert unter Windows:** `probe.py` gegen reale MSI- und EXE-Dateien — die
Inno-Leseroutine an USB Network Gate und Greenshot (Inno 6.1) und Visual Studio Code
(6.4); Namen, Typen und Komponenten-Abhängigkeiten stimmen bei USB Network Gate mit der
per innounp entpackten `install_script.iss` überein. Wie Inno `/TYPE`, `/COMPONENTS`,
`/TASKS` und `/MERGETASKS` am Client umsetzt, ist noch nicht an einem Client geprüft —, `fetch.py` mit
echten Hersteller-Downloads, alle Abbruchpfade von `generate.py`, beide Transportwege
(tar-Inhalt und rsync-Ausschlüsse), Panel im CLI-Modus und der Zustandswechsel der
Oberfläche. Die Fenster für Analyse, MSU-Übernahme und Löschen wurden im laufenden Panel
bedient und ihre Zustände abgefragt.

**Verifiziert gegen einen echten SSH-Server** (WSL `Ubuntu-24.04`, Benutzer `claude`),
zuletzt nach dem Bündeln der Verbindungen, mit zwei Produkten:

- Hochladen, Bauen und Abholen per scp in 3 s mit **drei** SSH-Verbindungen für beide
  Produkte zusammen. Die Pakete (`.opsi`, `.md5`, `.zsync`) kommen als tar-Strom zurück,
  der Merkzettel auf dem Server stimmt mit dem lokalen überein
- Hochladen per rsync samt Merkzettel in einem Aufruf; eine veraltete Datei auf dem Server
  wird entfernt
- `opsi-build.sh --publish` und `--only-publish` rufen `opsi-package-manager -i` korrekt auf
  und scheitern erwartungsgemäß mit „Service address undefined", weil kein opsi-Dienst
  läuft. Die Ergebniszeile meldet die Produkte als fehlgeschlagen, abgeholt wird nichts
- Werkzeugabgleich mit einer Verbindung zum Übertragen und einer zum Nachsehen, Aufräumen
  aller Produkte mit einer

**Nicht verifiziert:**

- **der opsi-script-Code selbst** — er braucht einen Windows-Client mit opsi-script.
  Das ist das verbleibende Hauptrisiko; der erste Testclient-Lauf ist die eigentliche
  Bewährungsprobe.
- das Löschen auf dem Server gegen ein echtes Depot
- *Serverstand abrufen* gegen den Testserver — dort fehlt `opsi-cli`
- die Silent-Schalter der Typen `msu`, `delldup`, `selfextract` und `installshield-pftw`.
  Sie sind aus Herstellerdokumentation und dem Dateiinhalt hergeleitet, aber nicht gelaufen.

### Testaufbau in WSL

Die WSL-Instanz `Ubuntu-24.04` ist als Ersatz-opsi-Server eingerichtet und lässt sich
weiter dafür nutzen, den ganzen Ablauf zu prüfen, ohne den Produktivserver anzufassen:

- `opsi-utils 4.3.30.7` unter `/opt/opsi-utils`, verlinkt nach `/usr/local/bin`
- `openssh-server`, Anmeldung als Benutzer `claude` mit dem Schlüssel
  `~/.ssh/opsi_wsl_test` (nur für diesen Zweck erzeugt)

Zum Benutzen `bin/win/config.toml` anlegen mit `host = "localhost"`, `user = "claude"`,
`identity_file = "~/.ssh/opsi_wsl_test"`, `address_family = "ipv4"`.

WSL fährt eine untätige Instanz herunter und nimmt sshd mit; vor einem Test daher:

```bash
wsl -d Ubuntu-24.04 -u claude -e bash -lc 'sudo systemctl start ssh'
```

Das kann schon zwischen zwei Schritten passieren — dann endet jeder Aufruf mit
Rückgabewert 255. Ein zweites Fenster hält die Instanz während des Tests wach:

```bash
wsl -d Ubuntu-24.04 -u claude -e sleep 1800
```

Wieder entfernen:

```bash
wsl -d Ubuntu-24.04 -u claude -e bash -lc 'sudo apt-get remove -y openssh-server; sudo rm -rf /opt/opsi-utils /usr/local/bin/opsi-*; rm -rf ~/opsi-framework ~/.ssh/authorized_keys'
```

---

## Stand

Umgesetzt und im Alltag benutzt: Framework, Build-Werkzeuge, Panel, rund zwanzig Produkte
vom Browser bis zum Zabbix-Agenten.

**Windows-11-Kumulativupdates** (`source.type = "msu"`) sind gebaut, aber noch nicht auf
echter Hardware gelaufen. Sie sind der erste Typ, der zwei Dinge braucht, die das
Framework vorher nicht kannte:

* eine Erkennung, die **nicht** über die Uninstall-Registry geht — ein Update steht in
  keinem Uninstall-Schlüssel. Beim Kumulativupdate ist es die Windows-Buildnummer
  (`detect.targetBuild`), bei jeder anderen `.msu` die KB-Nummer (`detect.kb`): ein
  .NET-Rollup oder ein Servicing-Stack-Update ändert den Windows-Build nicht;
* einen **zweistufigen Ablauf**: ein solches Update wirkt erst nach dem Neustart, also
  läuft das Skript danach ein zweites Mal und weist nach, dass es angekommen ist.

Dazu gehört `bin/win/msuimport.py` und das Fenster *MSU-Update verwalten*: es übernimmt
die `.msu` samt Erscheinungsdatum, Erkennungsangabe und Prüfsumme aus den Begleitdateien
neben der Datei. Wer daran arbeitet, sollte zuerst
[docs/windows-updates.md](docs/windows-updates.md) lesen — dort steht, warum DISM und
nicht `wusa`, warum der Patchstand aus `CurrentBuild`+`UBR` kommt und nicht aus `LCUVer`,
und was der erste Lauf auf echter Hardware noch klären muss.

**Defender-Updates** (Signaturen und Plattform) haben denselben Punkt an anderer Stelle
sichtbar gemacht: sie hinterlassen ebenfalls keinen Uninstall-Eintrag, ihre Version lässt
sich aber abfragen. Dafür gibt es `detect.versionCommand` — eine PowerShell-Zeile in
`product.toml`, die die installierte Version ausgibt:

```toml
[detect]
versionCommand = "(Get-MpComputerStatus).AMProductVersion"
```

Ein Verzicht auf die Nachprüfung wäre bei Virensignaturen die teuerste Abkürzung: schlägt
das Update still fehl, meldete opsi `installed`, und niemand merkt, dass die Signaturen
alt sind.

Dazu der Typ **`selfextract`** für EXE-Dateien, die von sich aus still durchlaufen und
keine Schalter nehmen, und **`installshield-pftw`** für PackageForTheWeb-Entpacker.

**Produkte auf dem Server löschen** geht seit kurzem über *Server → Produkt auf dem Server
löschen …* — mit Auflistung dessen, was verschwindet, und der Sperre bei betroffenen
Clients. Auf einem echten Depot ist es noch nicht gelaufen.

**Dell-BIOS-Updates** laufen über den Typ `delldup` zweistufig wie das Kumulativupdate:
bereitstellen, neu starten — ob sofort, regelt die Property `reboot_policy` —, dann
`Win32_BIOS` gegen `source.version` prüfen. Vorher prüft das Skript Hersteller, Netzteil und
BitLocker. **Auf einem echten Gerät ist das noch nicht gelaufen**; welcher Test vorher auf
einem entbehrlichen Gerät nötig ist, steht in [docs/dell-bios.md](docs/dell-bios.md).

Vorgesehen, aber noch nicht gebaut: Treiberupdates.
