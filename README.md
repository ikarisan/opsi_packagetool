# opsi-Paket-Framework für Windows x64

Ein Baukasten für opsi-4.3-Pakete, bei dem ein neues Programm nur noch aus **einer
`product.toml` und der Installerdatei** besteht. Die gesamte Logik — Erkennung,
Versionsvergleich, Deinstallation, Installation, Verifikation, Protokollierung — liegt
einmal in `common/` und ist in jedem Paket byte-identisch.

**Sie wollen ein Paket bauen?** → [howto.md](howto.md).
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
products/<id>/     product.toml, probe.json, files/, payload/
framework.toml     Produkt-Praefix und Depot-Pfad (gilt fuer beide Seiten)
bin/win/           Windows: fetch, probe, review, transport, Panel
bin/build/         Ubuntu:  generate.py, opsi-build.sh
build/             erzeugt, nicht versioniert
dist/              zurückgeholte Pakete, nicht versioniert
```

### Zwei Umgebungen, klar getrennt

| Schritt | Wo | Werkzeug |
|---|---|---|
| Herunterladen | Windows | `bin/win/fetch.py` |
| Binäranalyse | Windows | `bin/win/probe.py` → `probe.json` |
| Bauen, Paketieren | Ubuntu 24.04 | `bin/build/opsi-build.sh` |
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
Sub_ofw_decide            entscheiden: installieren / entfernen+installieren / überspringen
Sub_ofw_uninstall_existing
Sub_ofw_install
Sub_ofw_verify_install    erneut suchen - schlägt das fehl, endet das Paket mit Fehler
Sub_ofw_post_install      payload, Auto-Update aus, Icon, Registry
Sub_ofw_write_marker
Sub_ofw_finish            Zusammenfassung, Reboot-Politik
```

### Erkennung ohne Annahme über den Installertyp

`ofw-detect.opsiinc` sucht in dieser Reihenfolge:

1. bekannter MSI-ProductCode → direkter Registry-Zugriff
2. `DisplayName`-Muster in **beiden** Uninstall-Hives (64 Bit und WOW6432Node)
3. Rückfallebene: Programmdatei auf der Platte (`getFileInfoMap`)

Weil die Uninstall-Registry unabhängig vom Installertyp befüllt wird, überlebt die
Erkennung einen Wechsel von NSIS zu Inno zu MSI. Beim Aktualisieren muss dann nur
`source.type` geändert werden — und `probe.py` warnt von sich aus, wenn das nötig ist.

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
- **Ein** Bewertungspunkt für Exitcodes: `Sub_ofw_check_exitcode` liefert
  `ok` / `reboot` / `fatal`. 3010 und 1641 sind kein Fehler, sondern eine
  Neustartanforderung, die an `reboot_policy` weitergereicht wird.
- Die häufigen MSI-Codes werden in Klartext übersetzt (1603, 1618, 1619, 1624, 1638 …).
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

Zwei optionale Felder dazu, falls der Typ eigene Exitcodes hat: `reboot_codes` (kein
Fehler, sondern ein angeforderter Neustart — Vorgabe `(3010, 1641)`, die
Windows-Installer-Codes) und `skip_codes` (»es gab nichts zu tun«, wird als Warnung
protokolliert). Damit steht auch die *Bedeutung* der Rückgabewerte in derselben Tabelle wie
die Schalter, statt im opsi-Skript fest verdrahtet zu sein.

Der Typ `delldup` nutzt beides: bei einem Dell Update Package ist der Erfolgsfall nicht 0,
sondern **2** — die EXE flasht nicht selbst, sie legt die Firmware für den nächsten POST
bereit. Was daraus folgt, steht in [docs/dell-bios.md](docs/dell-bios.md); ein BIOS-Produkt
gibt es noch nicht.

Optional noch eine Signatur in `MARKERS` in `bin/win/probe.py`, damit `probe.py` einen
Wechsel des Installertyps beim Aktualisieren bemerkt. An den opsi-Skripten ist **nichts**
zu tun.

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
`$` durchrutscht.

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
fest einbetoniert (`%ScriptPath%iles\…`), weil eine Variable im Variablenwert unersetzt
bliebe. Die lokale Kopie wird deshalb nicht beim Bauen berücksichtigt, sondern per
`stringReplace` auf der fertig zusammengesetzten Kommandozeile — beide Seiten des Ersatzes
werden beim `Set` gleich aufgelöst und passen dadurch zusammen. Der Platzbedarf für die
Kopie wird beim Bauen aus der echten Dateigröße berechnet, damit im opsi-Skript nicht
gerechnet werden muss.

**Das Produkt-Präfix steht an genau einer Stelle.** `framework.toml` legt fest, was allen
opsi-Produkt-IDs vorangestellt wird (`intern_`). Die Verzeichnisse unter `products/` und die
`id` in `product.toml` bleiben unberührt; `generate.py` setzt das Präfix beim Bauen. Dadurch
kann der Filter für die Depot-Abfrage aus derselben Quelle kommen und nie auseinanderlaufen,
und ein Wechsel des Präfixes ist eine Zeile statt einer Umbenennungsaktion.

**Der Serverstand kommt aus dem Dateisystem des Depots, nicht aus der opsi-Datenbank.**
`bin/build/depot-list.py` liest `/var/lib/opsi/depot/<id>/OPSI/control.toml` und gibt JSON
aus. Gründe: es funktioniert auch bei nicht erreichbarem opsi-Dienst, die Ausgabe ist ein
stabiles Format statt eines Textlayouts, das sich zwischen opsi-Versionen ändern kann — und
vor allem gibt es das **Datum nur dort**. `ProductOnDepot` kennt ausschließlich `productId`,
`productType`, `productVersion`, `packageVersion`, `depotId` und `locked`; einen Zeitstempel
hat opsis Datenmodell nicht. Angezeigt wird deshalb die Änderungszeit des
Produktverzeichnisses.

**`ofwhttp.py` heißt nicht `http.py`.** Ein Modul namens `http` im selben Verzeichnis würde
das gleichnamige Standardbibliotheksmodul überschatten und `urllib` zerbrechen.

**`urllib` statt `requests`.** `urllib` liest unter Windows über `getproxies_registry()`
den Systemproxy aus der Registry — dieselbe Einstellung wie im Browser. `requests` wertet
nur Umgebungsvariablen aus und würde einen gesetzten Systemproxy ignorieren.

**`BatchMode=yes` und `PasswordAuthentication=no` bei jedem SSH-Aufruf.** Eine GUI hat kein
TTY; ohne diese Optionen würde `ssh` unsichtbar auf eine Passworteingabe warten und die
Aktion schiene zu hängen. So kommt sofort eine lesbare Meldung.

**Die Oberfläche fasst kein Widget aus einem Arbeitsthread an.** Arbeitsthreads schieben
ausschließlich Nachrichten in eine `queue.Queue`; ein `after`-Ticker im Hauptthread leert
sie. Tk ist nicht threadsicher.

Das Bestätigungsfenster nach dem Analysieren muss aber *rückwärts* wirken: der
Arbeitsthread braucht eine Antwort, bevor er weitermacht. Deshalb schiebt er ein
`("review", …, Event, Kasten)` in dieselbe Queue und blockiert auf dem `Event`. Das
Fenster entsteht im Hauptthread, legt die Antwort in den Kasten und setzt das `Event`.
Das Schließkreuz zählt ausdrücklich als Antwort — sonst hinge der Arbeitsthread
für immer.

**Der Abgleich nach dem Analysieren liegt in `review.py`, nicht in der Oberfläche.** Eine
Prüfung, die nur beim Klicken greift, ist keine Prüfung: `--cli` muss unbeaufsichtigt
laufen und darf kein Fenster öffnen. Also berechnet `review.py` die Befunde ohne jedes
Tk, die Oberfläche zeigt sie in einem Fenster, der kopflose Betrieb schreibt dieselben
Zeilen ins Protokoll.

Die beiden Fälle, bei denen ein Weitermachen sicher schiefgeht — ein `addLocal` mit
unbekanntem Feature und eine unbrauchbare Version — prüft zusätzlich `generate.py` und
**bricht den Bau ab**. Damit hängt die Absicherung nicht daran, ob jemand das Fenster
gelesen hat.

**Das Erkennungsmuster wird nur gegen eine MSI geprüft.** Bei einer MSI ist
`ARPDISPLAYNAME` bzw. `ProductName` genau der Name, den Windows in die
Uninstall-Registry schreibt — also das, wonach `detect.displayName` sucht. Bei einer EXE
stammt `ProductName` aus der Versionsressource und hat mit dem Registrierungseintrag
nichts zu tun: Firefox nennt sich dort schlicht `Firefox`, in der Registry aber
`Mozilla Firefox (x64 de)`. Ein Vergleich wäre dort ein zuverlässiger Fehlalarm.

**`review.py` schreibt `product.toml` zeilenweise um, nicht über ein TOML-Modul.** Die
Standardbibliothek kann TOML nur lesen; ein Neuschreiben verlöre sämtliche Kommentare —
gerade die erklärenden, die den Dateien ihren Wert geben. Geändert wird deshalb genau
die eine Zeile, samt Einrückung, Spaltenausrichtung und Kommentar am Zeilenende.

**Prozessnamen ohne `.exe`.** `Get-Process` erwartet den blossen Namen; die Normalisierung
passiert beim Bauen in Python, nicht im opsi-Skript.

**opsi-Skripte sind reines ASCII.** Damit gibt es keine Frage nach der Kodierung —
deutsche Texte werden ohne Umlaute geschrieben. `product.toml` und die Dokumentation dürfen
Umlaute enthalten.

---

## Prüfstand

Was tatsächlich verifiziert ist — und was nicht.

**Verifiziert gegen echte opsi-Werkzeuge** (opsi-utils 4.3.30.7 in WSL Ubuntu 24.04,
Python 3.12.3):

- `opsi-makepackage` akzeptiert die erzeugte `control.toml` und baut `.opsi`, `.opsi.md5`
  und `.opsi.zsync` — die zsync-Datei entsteht ohne Zutun, wie behauptet
- die Properties überstehen das Paket unverändert, inklusive der aus der MSI gelesenen
  Feature-Werte und der mehrzeiligen Beschreibungen
- `opsi-build.sh` läuft unter echtem Linux-Bash; `preinst`/`postinst` sind ausführbar,
  alle Skripte sind reines LF-ASCII

**Verifiziert unter Windows:** `probe.py` gegen reale MSI- und EXE-Dateien, `fetch.py` mit
echten Hersteller-Downloads, alle Abbruchpfade von `generate.py`, beide Transportwege
(tar-Inhalt und rsync-Ausschlüsse), Panel im CLI-Modus und der Zustandswechsel der
Oberfläche.

Für den Abgleich nach dem Analysieren im Einzelnen: alle sechs Befunde gegen
konstruierte Vorgängerstände (Versionssprung, entfallenes Feature, geänderter
ProductCode, gewechselter Installertyp, nicht mehr passendes Erkennungsmuster,
unbrauchbare Version); das Zurückschreiben in `product.toml` mit anschließender Prüfung,
dass die Datei gültiges TOML bleibt und alle 19 Kommentare samt Spaltenausrichtung
erhalten sind; das Bestätigungsfenster gebaut und über den Knopf bedient; Überspringen
eines von drei Produkten, ohne die übrigen mitzureißen; `--cli` läuft ohne Fenster und
ohne zu warten durch.

**Verifiziert gegen einen echten SSH-Server** (WSL `Ubuntu-24.04`, Benutzer `claude`):

- der komplette Rundlauf Sync → Build → Zurückholen über **beide** Transportwege,
  scp/tar in 3 s und rsync in 6 s
- `opsi-package-manager -i` wird korrekt aufgerufen und scheitert erwartungsgemäß mit
  „Service address undefined", weil kein opsi-Dienst läuft — die Kommandozeile stimmt

**Nicht verifiziert:**

- `opsi-package-manager -i` gegen ein echtes Depot mit laufendem opsi-Dienst
- **der opsi-script-Code selbst** — er braucht einen Windows-Client mit opsi-script.
  Das ist das verbleibende Hauptrisiko; der erste Testclient-Lauf ist die eigentliche
  Bewährungsprobe.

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

Wieder entfernen:

```bash
wsl -d Ubuntu-24.04 -u claude -e bash -lc 'sudo apt-get remove -y openssh-server; sudo rm -rf /opt/opsi-utils /usr/local/bin/opsi-*; rm -rf ~/opsi-framework ~/.ssh/authorized_keys'
```

---

## Stand

Umgesetzt: Framework, Build-Werkzeuge, Panel, Referenzprodukte 7-Zip, KeePassXC, Firefox.

**Windows-11-Kumulativupdates** (`source.type = "msu"`) sind gebaut, aber noch nicht auf
echter Hardware gelaufen. Sie sind der erste Typ, der zwei Dinge braucht, die das
Framework vorher nicht kannte:

* eine Erkennung, die **nicht** über die Uninstall-Registry geht, sondern über die
  Windows-Buildnummer (`detect_mode = "osbuild"`) — ein Update steht in keinem
  Uninstall-Schlüssel;
* einen **zweistufigen Ablauf**: ein Kumulativupdate wirkt erst nach dem Neustart, also
  läuft das Skript danach ein zweites Mal und weist nach, dass es angekommen ist.

Wer daran arbeitet, sollte zuerst [docs/windows-updates.md](docs/windows-updates.md)
lesen — dort steht, warum DISM und nicht `wusa`, warum `LCUVer` und nicht `UBR`, und was
der erste Lauf auf echter Hardware noch klären muss.

**Defender-Updates** (Signaturen und Plattform) haben denselben Punkt an anderer Stelle
sichtbar gemacht: sie hinterlassen ebenfalls keinen Uninstall-Eintrag, ihre Version lässt
sich aber abfragen. Dafür gibt es `detect.versionCommand` — eine PowerShell-Zeile in
`product.toml`, die die installierte Version ausgibt. Sie wird vor der Registry-Kaskade
befragt:

```toml
[detect]
versionCommand = "(Get-MpComputerStatus).AMProductVersion"
```

Ein Verzicht auf die Nachprüfung wäre bei Virensignaturen die teuerste Abkürzung: schlägt
das Update still fehl, meldete opsi `installed`, und niemand merkt, dass die Signaturen
alt sind.

Dazu der Typ **`selfextract`** für EXE-Dateien, die von sich aus still durchlaufen und
keine Schalter nehmen. Er nimmt die Pflicht zu `[install] command` weg, die `generic`
mitbringt — bei solchen Updatern wäre dieser Eintrag ohnehin jedes Mal derselbe.

Der Installertyp `delldup` für Dell-BIOS-Updates steht ebenfalls, ein BIOS-Produkt gibt es
noch nicht — siehe [docs/dell-bios.md](docs/dell-bios.md).

Vorgesehen, aber noch nicht gebaut: Treiberupdates.
