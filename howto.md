# Vom Installer zum fertigen opsi-Paket

Diese Anleitung beschreibt den Weg von null bis zum eingespielten Paket.
Sie erklärt nicht, was opsi ist — nur, was du in diesem Repository tun musst.

---

## 1. Voraussetzungen

**Windows-Arbeitsplatz** (hier wird heruntergeladen, analysiert und gesteuert)

- Python 3.11 oder neuer, mit tkinter (in der Standardinstallation von python.org enthalten).
  Mit Tk 9 (Python 3.14 von python.org) sind die Vergleichszeichen in der Produktliste
  farbig und die Pfeile in den Überschriften gezeichnet; mit Tk 8.6 funktioniert alles, nur
  ohne Farbe und mit dem Pfeil als Schriftzeichen
- OpenSSH-Client — in Windows 10/11 vorhanden, sonst über *Einstellungen → Apps → Optionale Features*
- optional WSL mit `rsync` — dann wird nur Geändertes übertragen statt jedes Mal alles
- optional 7-Zip — nützlich, um in einen unbekannten Installer hineinzusehen

**opsi-Server** (hier wird gebaut)

- Ubuntu 24.04 mit Python 3.12
- opsi 4.3, `opsi-makepackage`, `opsi-package-manager` und `opsi-cli` im Pfad
- SSH-Zugang mit Public-Key für einen Benutzer, der ins Zielverzeichnis schreiben darf

**Zielclients**

- Windows 11 x64
- opsi-script 4.12.20 oder neuer

Auf dem Server werden **keine** Zusatzpakete gebraucht — kein `msitools`, kein `pefile`,
kein TOML-Modul. Die Binäranalyse läuft unter Windows.

---

## 2. Einmalige Einrichtung

Das machst du genau einmal.

### 2.1 SSH-Schlüssel

Leg einen **eigenen Schlüssel nur für den Paketbau** an:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/opsi_paketbau -C "opsi-paketbau" -N ""
```

Beide Zusätze sind wichtig:

**`-f ~/.ssh/opsi_paketbau`** — ohne `-f` schreibt `ssh-keygen` nach `~/.ssh/id_ed25519`.
Liegt dort schon dein persönlicher Schlüssel, ist er nach einer einzigen Rückfrage
überschrieben. Ein eigener Dateiname schließt das aus.

**`-N ""`** — vergibt keine Passphrase. Das ist hier Absicht: alle Aufrufe laufen mit
`BatchMode=yes` und können einen geschützten Schlüssel nicht entsperren; die Anmeldung
scheitert sonst mit einem irreführenden „Permission denied (publickey)".

Wenn du eine Passphrase willst, geht das auch — dann muss der Schlüssel im ssh-agent
liegen:

```bash
ssh-add ~/.ssh/opsi_paketbau
```

Dafür muss der Dienst *OpenSSH Authentication Agent* laufen. Der Verbindungstest im Panel
erkennt beide Fälle und sagt dir im Klartext, was zu tun ist.

### 2.2 Projektname und Produkt-Präfix festlegen

`framework.toml` gilt für **beide** Seiten — Windows-Panel und Build auf dem Server:

```toml
[framework]
name    = "opsi-Paketbau"
version = "1.3.0"

[products]
prefix = "intern_"

[depot]
path = "/var/lib/opsi/depot"
```

Name und Version erscheinen im Fenstertitel des Panels und im Startprotokoll.

Das **Präfix** wird allen Produkt-IDs in opsi vorangestellt: aus `products/firefox/` mit
`id = "firefox"` wird auf dem Server das Produkt `intern_firefox`. Verzeichnisse und
`product.toml` bleiben unverändert — das Präfix steht nur an dieser einen Stelle.

Wozu: Auf dem Depot liegen auch opsis eigene Produkte (`opsi-client-agent`, `javavm` …).
Erst das Präfix macht unterscheidbar, welche Produkte aus diesem Repository stammen. Genau
danach filtert *Serverstand abrufen*.

> **Vor dem ersten Bauen festlegen.** Die Produkt-ID ist in opsi die Identität. Änderst du
> das Präfix später, bleibt ein bereits ausgerolltes Produkt auf den Clients unter der
> alten ID installiert und müsste von Hand entfernt werden.

Leer lassen schaltet die Funktion ab.

**Eigenes Präfix, ohne es zu versionieren.** Soll das Präfix des eigenen Depots nicht im
Repository stehen, gehört es in `framework.local.toml` neben `framework.toml`:

```toml
[products]
prefix = "firma_"
```

Die Datei steht in `.gitignore`, wird aber wie `framework.toml` auf den Server übertragen —
gebaut wird dort, und dort zählt das Präfix. Entfernst du sie, verschwindet sie beim
nächsten Abgleich auch auf dem Server. Das Panel nennt beim Start das geltende Präfix.

Überschreiben lassen sich nur Werte aus `[products]` und `[depot]`, nur Schlüssel, die es in
`framework.toml` gibt, und nur mit demselben Typ. Ein Tippfehler wie `prefx` ist deshalb ein
Fehler: Panel und Bau brechen mit einer Meldung ab, statt still mit dem versionierten
Präfix zu bauen — für opsi wäre das ein anderes Produkt. `[framework]` (Name, Version) gilt
auf jedem Rechner gleich und lässt sich nicht lokal ändern.

### 2.3 Konfiguration anlegen

```bash
copy bin\win\config.example.toml bin\win\config.toml
```

In `bin/win/config.toml` mindestens diese vier Werte setzen:

```toml
[server]
host        = "opsi.firma.lan"
user        = "opsiadmin"
remote_path = "/home/opsiadmin/opsi-framework"
identity_file = "~/.ssh/opsi_paketbau"
```

Die Datei steht in `.gitignore` und bleibt lokal.

**Optionale WSL-Quelladresse.** Hat WSL mehrere lokale IP-Adressen und verwendet
zum Server die falsche, unter `[server]` beispielsweise
`wsl_source_ip = "192.168.201.2"` setzen. Die Adresse muss in WSL vorhanden sein
und zu einem expliziten `address_family` passen. Leer oder nicht gesetzt bleibt
die Auswahl bei WSL. Die Option bindet nur SSH fuer den WSL-rsync-Weg;
Windows-SSH und der Archivweg bleiben unveraendert. Keine Routen werden geaendert
und kein sudo wird aufgerufen. Die lokalen Adressen zeigt `wsl -e ip -j address show`.

### 2.4 Proxy — nur falls nötig

**Normalerweise ist hier nichts zu tun.** Der Download liest den Windows-Systemproxy aus
der Registry selbst aus — dieselbe Einstellung, die auch dein Browser benutzt.

Eintragen musst du etwas nur in zwei Fällen, die du am Fehlerbild erkennst:

| Fehlermeldung beim Download | Ursache | Eintrag in `config.toml` |
|---|---|---|
| „Der Name konnte nicht aufgelöst werden" trotz funktionierendem Browser | im Browser ist ein PAC-Skript hinterlegt, das findet die Registry-Auswertung nicht | `[proxy] https = "http://proxy:3128"` |
| `CERTIFICATE_VERIFY_FAILED` | der Proxy bricht HTTPS auf | `[proxy] ca_bundle = "C:\\pfad\\firmen-ca.pem"` |

Verlangt der Proxy eine NTLM-Anmeldung, kann das Werkzeug sich nicht anmelden. Dann lädst
du die Datei über den Browser und legst sie von Hand ab — ab Schritt 3.4 läuft alles normal
weiter.

**Grenzen beim Laden.** Ein Download darf höchstens 8 GiB groß sein und samt
Wiederholungen höchstens eine Stunde dauern. Bricht eine große Datei an einer langsamen
Leitung mit „Gesamtlaufzeit des Downloads ueberschritten“ ab, lassen sich beide Grenzen in
`config.toml` unter `[download]` mit `max_bytes` und `max_seconds` hochsetzen. Leitet eine
`https://`-Adresse auf `http://` oder ein anderes Protokoll weiter, wird das abgelehnt — die
Datei käme sonst ungeschützt. Proxy-Zugangsdaten erscheinen in keinem Protokoll und keiner
Fehlermeldung.

**GitHub-API-Limit.** Bei Abfragen gegen `api.github.com` gilt ohne Anmeldung ein
hartes Limit von 60 Anfragen pro Stunde und öffentlicher IP (`X-RateLimit-Remaining: 0`).
Dann in `bin/win/config.toml` unter `[github]` ein persönliches Token setzen oder
`GITHUB_TOKEN` als Umgebungsvariable verwenden:

```toml
[github]
token = "ghp_..."
```

Das Token wird nur für `api.github.com` als `Authorization: Bearer ...` gesendet. Leitet
GitHub auf einen anderen Rechner weiter, geht es nicht mit. Antwortet GitHub mit 401,
ist das Token abgelaufen, widerrufen oder falsch eingetragen — die Meldung nennt dann,
woher es kam (`config.toml` oder `GITHUB_TOKEN`), nie das Token selbst.

### 2.5 Schlüssel auf dem Server hinterlegen und prüfen

Panel starten:

```bash
python bin\win\opsi_panel.py
```

Im Alltag genügt ein Doppelklick auf `bin\win\opsi_panel.pyw` — derselbe Code, nur ohne
das leere Konsolenfenster daneben. Die `.py` bleibt für den kopflosen Betrieb (`--cli`)
und für alles, wobei man die Ausgabe mitlesen will.

Im Menü *Server* → *Public Key anzeigen* → Schlüssel kopieren → auf dem Server in
`~/.ssh/authorized_keys` eintragen. Dann *Server* → *Verbindung testen*. Es müssen
Windows-SSH und Internetzugang in Ordnung sein; beim rsync-Weg wird
zusaetzlich WSL-SSH samt lokalem und entferntem rsync geprueft:

```
[1/3] Windows-SSH nach opsiadmin@opsi.firma.lan
      Windows-SSH: in Ordnung
[2/3] WSL-SSH fuer rsync nach opsiadmin@opsi.firma.lan
      WSL-SSH/rsync: in Ordnung
[3/3] Internetzugang ueber: Direktverbindung ohne Proxy
      Internet: in Ordnung
```

Beim Archivweg entfaellt die WSL-Pruefung, und es bleiben zwei Schritte.
Ein erfolgreicher Windows-SSH-Test allein beweist keine WSL-Erreichbarkeit.
Der WSL-Test kopiert keine Schluessel und startet keinen Sync. Bei
`wsl_key_copy = true` muss die WSL-Kopie schon vorhanden sein; fehlt sie,
meldet der Test das ausdruecklich. Der bestehende Hochladeweg bereitet die
Kopie weiterhin vor. WSL-Hostschluessel werden wie beim Hochladen nach der
bestehenden SSH-Vertrauensregel behandelt.

Meldet SSH sofort einen Fehler statt zu hängen, ist das Absicht: es wird bewusst nie nach
einem Passwort gefragt. Fast immer fehlt dann nur der Schlüssel auf dem Server.

**Bei jedem Start** gleicht das Panel die Werkzeuge mit dem Server ab: `bin/`, `common/`,
`framework.toml` und, falls vorhanden, `framework.local.toml` werden übertragen, wenn sie
sich vom Stand auf dem Server
unterscheiden — Produkte nicht. Im Protokoll steht nur dann etwas, wenn tatsächlich etwas
übertragen wurde. Ohne Serververbindung bleibt der Abgleich stumm.

**Hinweise:** Beim Überfahren eines Knopfs, Felds oder einer Spaltenüberschrift erscheint
nach kurzer Zeit eine Erklärung als Blase am Mauszeiger und zugleich in der Statusleiste.

---

## 3. Ein neues Programm paketieren

Beispiel: Notepad++.

### 3.0 Der schnelle Weg: *Neues Paket anlegen*

Im Panel gibt es dafür einen Knopf. Du gibst eine Produkt-ID an und wählst entweder eine
Adresse oder eine vorhandene Datei:

```
Produkt-ID:  notepadplusplus
( ) Von dieser Adresse laden:  https://github.com/…/npp.8.9.8.Installer.x64.msi
( ) Diese Datei verwenden:     [Durchsuchen …]
```

Die Datei wird geladen bzw. kopiert, als `files/<produkt-id>-x64.msi` abgelegt, analysiert
und daraus eine `product.toml` erzeugt. **Bei einer MSI ist das Ergebnis meist schon
baubar** — Name, Version, Installertyp, ProductCode und sogar `detect.displayName` stehen
darin. Offen bleiben nur Beschreibung, blockierende Prozesse und Aufräumpfade, jeweils mit
`TODO` markiert und im Protokoll aufgelistet.

Woher der DisplayName kommt: Windows trägt in die Uninstall-Registry die MSI-Eigenschaft
`ARPDISPLAYNAME` ein, und wenn die fehlt, `ProductName`. Genau diese Regel wird
nachgebildet, die Versionsangabe abgeschnitten und ein `*` angehängt — aus
`7-Zip 25.01 (x64 edition)` wird `7-Zip*`.

**Bei einer EXE bleibt `detect.displayName` leer.** Dort gibt es keine verlässliche Quelle;
das Feld musst du ausfüllen. Wie, steht in Schritt 3.3.

**Ein ZIP-Archiv, in dem der Installer steckt**, geht bei beiden Wegen: Enthält es genau
eine `.msi`, `.exe` oder `.msu`, wird sie ausgepackt und wie oben abgelegt. Bei mehreren
bricht das Anlegen ab und nennt sie — dann von Hand auspacken und die gewünschte Datei
wählen. Mehr dazu in Abschnitt 4, *Der Installer steckt in einem ZIP-Archiv*.

**Ein Treiberpaket (.inf-Dateien)** legst du genauso an: *Diese Datei verwenden* und die
`.inf` wählen. Übernommen wird dann nicht nur die eine Datei, sondern der ganze Ordner, in
dem sie liegt — samt Katalog und Unterordnern; die `.inf` behält dabei ihren Namen. Version,
Hersteller und Geräte stehen in der `.inf`. Einzelheiten in
[docs/treiberpakete.md](docs/treiberpakete.md).

**Ist die Datei gar kein Installer, sondern ein Archiv, das nur auspackt** (Hersteller
liefern Treiber gern als „WinZip Self-Extractor“), sagt das Protokoll, was drinsteckt und
wie es weitergeht — etwa „darin steckt ein Treiberpaket: …/bsp970v.inf (Klasse Printer,
Version 1.3.0.0)“. Dann auspacken und mit dem Inhalt neu anlegen.

**Adressen, denen man die Datei nicht ansieht**, werden trotzdem verarbeitet. Drei Fälle:

| Adresse | Was passiert |
|---|---|
| endet auf `.msi` / `.exe` | direkt verwendet |
| Downloadseite mit eingebetteter Adresse, z. B. `adoptium.net/de/download?link=…` | die Adresse aus dem Parameter wird genommen — die Seite selbst liefert nur HTML |
| kein Hinweis im Pfad, z. B. `api.adoptium.net/v3/installer/latest/21/…` | der Server wird gefragt; er nennt den Dateinamen im `Content-Disposition`-Kopf |

Der dritte Fall ist der interessanteste, weil solche Adressen **keine Versionsnummer
enthalten** und dadurch über Releases hinweg gültig bleiben. Für Adoptium etwa:

```
https://api.adoptium.net/v3/installer/latest/21/ga/windows/x64/jre/hotspot/normal/eclipse
```

Wo ein Hersteller so etwas anbietet, ist es einer versionierten Adresse immer vorzuziehen —
dann funktioniert *Von URL laden* auch beim nächsten Update noch.

Zwei Dinge, die der Generator bewusst nicht verschweigt: Enthält die Adresse eine
Versionsnummer — wie bei GitHub-Release-Links —, wird sie beim nächsten Release des
Herstellers tot sein; das steht als Warnung in der erzeugten Datei, und in der Produktliste
zeigt die Spalte *URL* ein oranges „!“. Abhilfe ist *Produkt → Download-Adresse einrichten …*,
siehe *Download-Adressen, die nicht veralten* in Abschnitt 4. Und ist die
Versionsangabe der Datei unbrauchbar (selbstentpackender Installer, siehe 3.4), wird das
als TODO vermerkt statt stillschweigend übernommen.

Die folgenden Abschnitte beschreiben denselben Weg von Hand — nützlich, um zu verstehen,
was der Generator erzeugt hat, und unverzichtbar für alles, was er nicht wissen kann.

### 3.1 Produktverzeichnis anlegen

```bash
mkdir products\notepadplusplus\files
```

Der Verzeichnisname ist die opsi-Produkt-ID. Nur Kleinbuchstaben, Ziffern, Bindestrich.

### 3.2 Installerdatei ablegen

Datei herunterladen und nach `products/notepadplusplus/files/` legen.

**Wichtig: den Dateinamen von der Version befreien.** Aus `npp.8.6.9.Installer.x64.exe`
wird `npp-x64.exe`. Der Name im Repository bleibt dann über alle Versionen gleich — die
Version kommt aus der Datei selbst, nicht aus ihrem Namen.

Die Ausnahme ist ein **Treiberpaket**: die `.inf` behält ihren Namen, und mit ihr kommt der
ganze Ordner nach `files/`. Unter dem Namen der `.inf` führt Windows das Paket im
Treiberspeicher, und daran erkennt der Client es wieder.

Der ursprüngliche Name geht dabei nicht ganz verloren: was über `[source] url` oder über
`newproduct.py` hereinkommt, wird in `probe.json` festgehalten. Gibt die Datei selbst
einmal keine brauchbare Version her, ist er der letzte Anhaltspunkt — siehe den Abschnitt
über selbstentpackende Installer weiter unten. Legst du die Datei von Hand ab und
benennst sie selbst um, gibt es ihn nicht.

### 3.3 product.toml schreiben

Am einfachsten eine vorhandene kopieren: `products/7zip/product.toml` für MSI,
`products/notepadplusplus/product.toml` für EXE. Dann anpassen:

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
type      = "inno"                  # siehe unten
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

Zwei Felder musst du tatsächlich herausfinden. Alles andere ist Kopieren.

**`detect.displayName`** — so, wie das Programm in *Apps & Features* steht, bzw. als
`DisplayName` unter
`HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\...`.
Installier das Programm einmal von Hand auf einer Test-VM und schau nach.
Ein `*` am Ende bedeutet „beginnt mit" — das ist fast immer die richtige Wahl, weil
Hersteller die Version in den Namen schreiben (`Notepad++ (64-bit x64)`).

Hinterlässt ein Programm **gar keinen** Uninstall-Eintrag — Defender-Updates etwa —, dann
gibt es stattdessen `detect.versionCommand`: eine PowerShell-Zeile, die die installierte
Version ausgibt. Siehe die Referenz in 11.1. Ganz ohne Erkennungsweg lässt sich ein Paket
zwar bauen, es geht aber auf jedem Client auf `failed`; das Fenster nach dem Analysieren
meldet das als Fehler.

**`source.type`** — die vollständige Liste steht in 11.1. Wenn du es nicht weißt:
irgendetwas eintragen und Schritt 3.4 ausführen. `probe.py` erkennt den Typ am Binary und
sagt dir, wenn er nicht passt.

**`product.icon`** — optional. Ein Bild, das während der Installation im opsi-Fenster
erscheint, damit am Client erkennbar ist, was gerade läuft:

```toml
[product]
icon = "icon.png"
```

Die Datei liegt neben `product.toml` im Produktverzeichnis. Ohne Eintrag erscheint kein
Bild.

**Einfacher geht es über das Bestätigungsfenster** — dort gibt es auf der Registerkarte
*Produkt* einen Knopf *Auswählen …*. Er kopiert die Datei beim Übernehmen ins
Produktverzeichnis und trägt den Namen ein; du musst nichts von Hand verschieben.

#### Warum 160×160

opsi verlangt genau diese Größe:

> „The images must be as BMP, JPG or PNG files in the format 160 x 160 pixels."
> — [opsi-Dokumentation 4.3][opsi-bild]

Das ist **keine Frage der Bildschirmauflösung.** Das Bild landet im opsi-Notifier, und
dessen Skin hat einen fest gelayouteten Platz dieser Größe — auf einem 4K-Schirm genauso
wie auf einem alten. opsi-script skaliert nicht hinein.

Damit du trotzdem eine 512×512-Vorlage benutzen kannst, **verkleinert das Panel beim
Übernehmen selbst**:

| Deine Vorlage | Was passiert |
|---|---|
| PNG, 160×160 | wird unverändert übernommen |
| PNG, quadratisch, größer | wird auf 160×160 verkleinert; die Vorschau zeigt schon das Ergebnis |
| PNG, kleiner als 160 | unverändert, mit Hinweis — Vergrößern sähe klobig aus |
| PNG, nicht quadratisch | unverändert, mit Hinweis. Zuschneiden ist deine Entscheidung |
| BMP oder JPG | unverändert. tkinter kann sie nicht laden, deshalb keine Vorschau — nur die Maße |
| krumme Kantenlänge (161, 337 …) | unverändert, mit Hinweis. Der Zwischenschritt würde ausarten |

Das Verkleinern ist **Punktabtastung, keine geglättete Skalierung** — mehr ist ohne
Fremdbibliothek nicht zu haben, und das Projekt kommt bewusst ohne aus. Bei einem flächigen
Logo fällt es nicht auf; bei feinen Details liefert ein Bildbearbeitungsprogramm ein
besseres 160×160-PNG. Die Bildunterschrift im Fenster sagt es dazu.

Wer die `product.toml` von Hand pflegt, bekommt bei abweichender Größe eine Warnung im
Befund — gebaut wird trotzdem.

[opsi-bild]: https://docs.opsi.org/opsi-docs-de/4.3/clients/windows-client/softwareintegration.html

> Nicht verwechseln mit `post.icon_name`: das ist die **Desktop-Verknüpfung** auf dem
> Client, also etwas völlig anderes.

> **Backslashes müssen in TOML doppelt sein**: `%ProgramFiles64Dir%\\Notepad++`.
> Ein einzelner Backslash ist der häufigste Anfängerfehler; die Fehlermeldung weist
> ausdrücklich darauf hin.

### 3.4 Analysieren

Im Panel das Produkt auswählen und *Analysieren* drücken, oder:

```bash
python bin\win\probe.py notepadplusplus
```

Das schreibt `products/notepadplusplus/probe.json` mit Version, — bei MSI — ProductCode
und Feature-Liste.

**Danach erscheint ein Fenster mit den gelesenen Angaben.** Die Felder liegen auf zehn
Registerkarten, weitgehend nach den Sektionen der `product.toml` — du findest ein Feld
dort, wo es auch in der Datei steht. Felder, deren Beschriftung allein nicht sagt, was
hineingehört, erklären sich beim Darüberfahren mit der Maus: am *Installertyp* steht, was
die einzelnen Typen bedeuten, an den Download-Feldern je ein Beispiel.

**Ohne neue Analyse** öffnet *Paket bearbeiten* dasselbe Fenster (Titel „Bearbeiten: …“
statt „Analyse: …“): mit dem, was in `product.toml` steht, und der vorhandenen `probe.json`.
Die Installerdatei wird dabei nicht gelesen und `probe.json` nicht neu geschrieben. Das ist der Weg, um ein bestehendes
Paket zu ändern — Hinweistext, Priorität, Desktop-Verknüpfung, Exitcodes —, ohne die
Installerdatei erneut zu lesen. Befunde über einen geänderten Installer gibt es dabei nicht;
alle anderen Prüfungen laufen genauso.

| Registerkarte | Felder |
|---|---|
| Produkt | Anzeigename, Beschreibung, Hinweis (mehrzeilig), Bild im Installationsfenster, Installertyp, Version, Paketversion, Priorität (−100 bis 100), Lizenz erforderlich, Mindest-Windows-Build |
| Herkunft | woher die Datei kommt: *Download-Adresse (fest)*, *Seite*, *Ausdruck* und *Auswahl bei mehreren Treffern* und *Datei im ZIP-Archiv* (`url`, `urlPage`, `urlRegex`, `urlPick`, `urlUnpack` — nur bei Typen mit Installerdatei); woher die Herstellerversion kommt: die fünf Felder der Versionsprüfung (`checkUrl`, `checkJson`, `checkXml`, `checkRegex`, `checkReplace`). Ein ungültiger Ausdruck in `urlRegex` wird hier schon abgewiesen |
| Erkennung | Erkennungsmuster, Programmdatei, *MSI-ProductCode* (`msi`, `advancedmsi`), Erkennungsweg, Versionsbefehl, *Ziel-Buildnummer* und *KB-Nummer* (nur `msu`) |
| Installeraufruf | *Installationsbefehl* (nur `generic`), *MSI-Eigenschaften* (nur `msi`, `advancedmsi`), *Transform-Datei* (nur `msi`), *Setup-Typ* (nur `inno`), *Features* (`msi`, `advancedmsi`, `inno`), *Aufgaben* (nur `inno`), *zusätzliche Argumente* und *Argumente aus Properties* (jeder Typ mit Installeraufruf außer `generic`), *Umgebungsvariablen* — darunter die **Vorschau des Aufrufs** |
| Properties | Tabelle der eigenen Properties (`[[property]]`) |
| Installation | Programme, die die Installation verhindern; Programme, die den automatischen Neustart verhindern; benötigter freier Platz; erfolgreiche Exitcodes; beim Aktualisieren überinstallieren |
| Vorbereitung | Tabellen `[[pre.registry]]` und `[[pre.command]]` |
| Nach der Installation | abzuschaltende Dienste und geplante Aufgaben, Desktop-Verknüpfung (Name, Ziel, Arbeitsverzeichnis), Ziel für `payload/`, Tabelle `[[payload]]` |
| Nachbereitung | Tabellen `[[post.registry]]` und `[[post.command]]` |
| Deinstallation | Lässt sich deinstallieren, Begründung, eigener Deinstallationsbefehl, Reste zum Aufräumen (Pfade und Registry) |

**Die Blöcke** (`[[pre.registry]]`, `[[pre.command]]`, `[[post.registry]]`,
`[[post.command]]`, `[[payload]]`, `[[property]]`) stehen als Tabellen auf ihren Karten —
je Block eine Zeile, mit *Hinzufügen*, *Bearbeiten* (auch Doppelklick), *Entfernen*,
*Nach oben* und *Nach unten*. Bearbeitet wird ein Block in einem eigenen Fenster mit
seinen Angaben; *OK* prüft ihn sofort mit denselben Regeln wie der Bau und bleibt bei einem
Fehler offen. Die Felder sind dieselben wie in Abschnitt 11.1 beschrieben:

* **Registry:** Schlüssel, Name (leer = Standardwert), Typ, Wert (bei `multistring` ein
  Eintrag je Zeile), Ansicht 64/32, beim Deinstallieren entfernen oder behalten.
* **PowerShell-Befehle:** Name fürs Log, der Befehl selbst (mehrzeilig), bei Fehler
  `fail`/`warn`, bei `[[post.command]]` zusätzlich `success`/`always`.
* **payload:** Unterordner von `payload/` und Ziel. Gemeinsam mit *Ziel für payload/*
  (`post.payload_target`) geht es nicht — das Fenster sagt es beim Übernehmen.
* **Properties:** Name, Typ, Beschreibung, auswählbare Werte (je Zeile), Vorgabe,
  Mehrfachauswahl, freie Eingabe, Pflicht. Beim Übernehmen wird zusätzlich geprüft, ob
  jede Property aus *Argumente aus Properties* noch existiert.

Geschrieben wird **Block für Block**: Unveränderte Blöcke bleiben Zeichen für Zeichen stehen,
bei einem geänderten Block nur die geänderten Zeilen — Kommentare am Zeilenende und die
Reihenfolge der Angaben bleiben. Ein entfernter Block nimmt den Kommentar direkt darüber
mit. Nach dem Verschieben stehen alle Blöcke dieser Art dort, wo der erste stand. Bevor die
Datei geschrieben wird, liest das Panel das Ergebnis zur Probe; stimmt etwas nicht, bleibt
`product.toml` unverändert und das Protokoll sagt `NICHT uebernommen`.

Nur in der Datei: `[property_defaults]` und abweichende Abhängigkeiten (siehe *Setzt voraus*).


*Kursive* Felder erscheinen nur beim passenden Installertyp — und zwar sofort, wenn du den
Typ im Fenster umstellst. Die Karte *Installeraufruf* fehlt bei `files` ganz: dort wird kein
Installer aufgerufen.

Einige Felder sind keine reinen Textfelder:

* **Listen** (Prozesse, Aufräumpfade) werden mit Komma getrennt eingegeben:
  `OUTLOOK, WINWORD`. In der `product.toml` steht danach `["OUTLOOK", "WINWORD"]`.
  Registry-Reste stehen je Zeile, weil ein Schlüssel ein Komma enthalten darf.
* **Erfolgreiche Exitcodes** ebenfalls mit Komma: `0, 3010`. Leer entfernt den Eintrag —
  dann gilt die Vorgabe `0, 3010, 1641`.
* **Hinweis** ist mehrzeilig. Ein mehrzeiliger Wert wird in der Datei als `"""…"""` als
  Ganzes ersetzt; ein Kommentar am Ende dieses Werts entfällt dabei.
* **MSI-Eigenschaften** stehen dagegen **eine je Zeile** — ein Wert darf selbst ein Komma
  enthalten: `INSTALLDIR="C:\Programme\A,B"`.
* **Features** sind eine Auswahlliste aus der Datei, mit Suchfeld; ein Klick wählt an oder
  ab. Nichts ausgewählt heißt: der Standardumfang des Installers. Nennt die Datei keine
  Features, ist es ein Textfeld mit Komma.
* **Bei Inno Setup** bietet die Karte dieselben Entscheidungen wie die Oberfläche des
  Installers, gelesen aus dem Installer selbst (siehe unten):
  * **Setup-Typ** — die Auswahl, die das Setup selbst anbietet. Welche Typen, Komponenten
    und Aufgaben es gibt, legt **jedes Setup selbst fest**; das Framework kennt keine davon
    im Voraus, sondern liest sie bei jedem *Analysieren* neu aus der Datei. Ein Typ ist
    eine vorbereitete Komponentenauswahl.
  * **Features** sind die Komponenten, **Aufgaben** die Tasks (Desktop-Symbol,
    Kontextmenü, PATH …), beide als **Häkchen**.
  * Neben den Features steht **Wie der Setup-Typ**: angehakt zeigen die Häkchen, was der
    gewählte Typ installiert, eingetragen wird nichts. Neben den Aufgaben heißt der Schalter
    **Vorgabe des Installers**. Nimmst du einen Haken weg, sind die Häkchen vorbelegt, und
    du änderst nur noch, was abweichen soll — das ist dann die „benutzerdefinierte
    Installation" des Setups.
  * Komponenten mit `fixed` sind angehakt und gesperrt. Einträge, die das Setup unter
    Windows 11 gar nicht anbietet (`MinVersion`/`OnlyBelowVersion`), stehen mit Hinweis da;
    eine Aufgabe, deren Komponente abgewählt ist, trägt ⚠.
  * **Aufgaben ohne einen einzigen Haken** heißt *ausdrücklich keine* — nicht dasselbe wie
    *Vorgabe des Installers*.
* **Zahlen** (freier Platz) müssen ganze Zahlen sein. Etwas anderes wird beim Übernehmen
  abgelehnt, das Fenster bleibt offen und nennt den Grund.
* **Das Bild** hat einen Knopf *Auswählen …* und darunter eine Vorschau. Sie zeigt nicht
  deine Vorlage, sondern **das Ergebnis** — also das, was am Client ankommt.
* ***Lässt sich deinstallieren*** und ***Beim Aktualisieren überinstallieren*** haben je
  drei Zustände: `(Vorgabe des Installertyps)`, `ja`, `nein`. Der erste heißt „nichts
  eingetragen" — dann entscheidet der Typ.

Die beiden letzten lesen sich ähnlich und meinen Verschiedenes:

| | Frage | Wann `nein` bzw. `ja` |
|---|---|---|
| *Lässt sich deinstallieren* | Kann die Aktion **Deinstallieren** etwas ausrichten? | `nein` bei Windows-Updates und Firmware — dort ist es der Typ, der das sagt |
| *Beim Aktualisieren überinstallieren* | Muss beim **Update** erst die Vorversion weichen? | `ja`, wenn der Installer das selbst kann |

Was sich nicht entfernen lässt, wird zwangsläufig überinstalliert — umgekehrt gilt das
nicht. Microsoft Edge ist der Fall dafür: er wechselt mit jeder Ausgabe den ProductCode,
weshalb das Framework vor jedem Update erst entfernen würde. Überflüssig, denn das MSI
bringt den Client selbst auf den neuen Stand. Deinstallieren *kann* man Edge sehr wohl, und
der `msiexec /x`-Aufruf dafür soll bleiben. Also `overinstall = true`, `possible`
unangetastet.

Beides zugleich auf `nein` ist ein Widerspruch — dann soll vorher entfernt werden, ohne dass
es einen Weg dahin gibt. Das Fenster meldet es, bevor es schließt; der Bau bricht sonst ab.

**Wie der Installer aufgerufen wird**, bestimmen bei allen Typen außer `generic` diese Felder
auf der Karte *Installeraufruf*. Sie greifen zu verschiedenen Zeitpunkten:

| Feld | Wann | Was daraus wird |
|---|---|---|
| MSI-Eigenschaften (`install.msiProperties`) | beim Bauen, fest im Paket | `ALLUSERS=1 REBOOT=ReallySuppress` hinter den festen Schaltern |
| Features (`install.addLocal`) | am Client | Vorgabe der Property `features`, daraus `ADDLOCAL=…` (MSI) bzw. `/COMPONENTS="…"` (Inno). In configed je Client änderbar, ohne neu zu bauen |
| Setup-Typ (`install.setupType`, nur Inno) | am Client | Vorgabe der Property `setup_type`, daraus `/TYPE=client`. Sind zusätzlich Features gewählt, gelten die — Inno wechselt dann selbst auf den benutzerdefinierten Typ |
| Aufgaben (`install.tasks`, nur Inno) | am Client | Vorgabe der Property `tasks`. Nicht eingetragen: nichts angehängt. Eine Auswahl: `/TASKS="desktopicon"`. Leere Auswahl: `/MERGETASKS="!desktopicon,!quicklaunchicon"` — ausdrücklich keine |
| Zusätzliche Argumente (`install.args`) | am Client | unverändert ans Ende gehängt |
| Argumente aus Properties (`install.property_args`) | am Client | je Zeile eine Einheit mit `{property:name}`; der Wert kommt aus einer eigenen Property, siehe unten |
| Umgebungsvariablen (`install.environment`) | am Client | eine Zeile je Variable, `NAME=Wert`. Der Installer läuft dann über `cmd.exe`, siehe unten |

**Umgebungsvariablen für den Installer.** Manche Installer lesen Einstellungen aus der
Umgebung statt aus Parametern. Ein `[[pre.command]]` kann sie nicht setzen: Er läuft in einem
eigenen PowerShell-Prozess, und eine dort gesetzte Variable endet mit ihm. Eine systemweite
Variable erreicht den Installer ebenfalls nicht — laut opsi-script-Handbuch (`UpdateEnvironment`)
erben WinBatch-Aufrufe trotzdem die alte Umgebung. Deshalb startet das Framework den
Installer in diesem Fall so:

```
"%System%\cmd.exe" /D /S /C "set "FOO=bar" && "%ScriptPath%\files\setup.exe" /S"
```

* Die Variablen gelten **nur für diesen Aufruf** und die Prozesse, die der Installer startet —
  nicht für das System und nicht nach der Installation.
* `/D` verhindert AutoRun-Befehle aus der Registry, `/S` entfernt nur das äußerste Paar
  Anführungszeichen (Microsoft-Referenz zu `cmd`). Der Exitcode ist der des Installers.
* **Nicht bei `msi`, `advancedmsi` und `msu`.** Windows Installer führt die Installation im
  Dienst aus, nicht im aufgerufenen Prozess — Variablen kommen dort nicht an; Einstellungen
  gehören nach `msiProperties`. Bei DISM ist nicht dokumentiert, ob sie ankommen. Das Feld ist
  bei diesen Typen ausgeblendet, der Bau bricht mit Begründung ab.
* `%NAME%` im Wert: Konstanten von opsi-script (`%ScriptPath%` …) ersetzt opsi-script, andere
  (`%ProgramData%`) ersetzt `cmd.exe`. Das gilt dann auch für `%…%` im übrigen Aufruf.
* Abgelehnt werden Namen mit anderen Zeichen als Buchstaben, Ziffern und `_`, zwei Namen, die
  sich nur in Groß-/Kleinschreibung unterscheiden, leere Werte, `"` im Wert und alles der Form
  `$Name$`. `cmd.exe` verarbeitet höchstens 8191 Zeichen; der Bau prüft das, der Client prüft
  die fertige Zeile noch einmal und meldet sonst `failed`.

**Eigene Properties im Installeraufruf.** Manche Software braucht je Client eigene Angaben bei
der Installation — beim Zabbix-Agenten etwa die Adresse des Servers. Dafür bekommt das
Produkt eigene Properties, die in configed je Client oder Gruppe eintragbar sind, und
`install.property_args` sagt, wie ihr Wert in den Aufruf kommt:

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

* **Jeder Listeneintrag ist eine Einheit.** Ist eine Property darin leer, entfällt der ganze
  Eintrag samt Parametername; im Log steht dann `Property … ist leer - Argument entfaellt`.
  Was zusammengehört, bestimmst du damit selbst — auch bei Installern, die Parameter und Wert
  getrennt erwarten: `'-server "{property:zabbix_server}"'` ist ebenfalls **ein** Eintrag.
  Soll ein Argument auch leer übergeben werden, gehört es fest nach `install.args`.
* **`required = true`**: Ist die Property leer, meldet das Paket `failed` — geprüft, sobald
  feststeht, dass installiert wird, und bevor eine Vorversion entfernt wird.
* **Reihenfolge:** die Einträge stehen direkt hinter `install.args`. Installer, die einen Wert
  an einer bestimmten Stelle mitten im Aufruf verlangen — etwa InstallShield innerhalb von
  `/v"…"` — sind damit nicht abgedeckt.
* **Werte:** Leerzeichen am Anfang und Ende fallen weg. Ein `"` im Wert zerbräche den Aufruf,
  das Paket meldet dann `failed`. Enthält ein Wert Leerzeichen, gehören Anführungszeichen um
  den Platzhalter, wie oben.
* **Keine Passwörter:** der Wert steht im Klartext im Log (Zeile `Aufruf      :`) und in
  configed.
* `{property:…}` wirkt **nur** in `install.property_args`. In `args`, `msiProperties`,
  `command` oder `environment` bricht der Bau ab — ebenso bei `$name$` in `install.args`:
  opsi-script ersetzt das am Client nicht, es käme wörtlich beim Installer an.
* Nur bei Typen, an deren Aufruf das Framework etwas anhängt, also nicht bei `generic` und
  `files`. Die Property muss `type = "unicode"` ohne `multivalue` sein.
* Das Fenster zeigt in der Vorschau `SERVER="<zabbix_server>"` — der Wert steht erst am
  Client fest. Die `[[property]]`-Blöcke selbst bearbeitest du auf der Karte *Properties*.

**Woher die Namen bei Inno kommen:** *Analysieren* liest sie direkt aus dem Setup — die
Abschnitte `[Types]`, `[Components]` und `[Tasks]` stecken komprimiert darin. Unterstützt
sind Inno-Setup-Versionen ab 6.0 (Unicode); gemessen an 6.1 und 6.4. Ein Werkzeug wie
`innounp` oder ein Probelauf mit `/SAVEINF` ist dafür nicht nötig. Lässt sich ein Setup
nicht lesen, bleibt die Auswahl leer, und der Grund steht in `probe.json` (`inno_note`) und
in den Befunden — dann Namen von Hand eintragen.

**Bei einer neuen Version** vergleicht *Analysieren* mit dem letzten Stand: entfallene und
neu hinzugekommene Setup-Typen, Features und Aufgaben stehen in den Befunden. Steht in
`product.toml` eine eigene Auswahl, sagt der Befund auch, dass Neues darin noch fehlt — es
würde sonst still nicht installiert. Eine entfallene, aber noch eingetragene Option ist ein
Fehler, der Bau bricht ab.

Zwei weitere Befunde gehören dazu. **`/COMPONENTS` wirkt nur, wenn das Setup einen Typ `custom`
hat** — sonst installiert es seinen Standardumfang, und das Fenster sagt es. Und **hat das
Setup eigenen Programmcode** (`[Code]`), weist es darauf hin: Meldungen von dort unterdrückt
`/SUPPRESSMSGBOXES` nicht zwingend. Bleibt eine Inno-Installation am Client hängen, ist das
der erste Verdächtige.

Darunter zeigt die Karte **die fertige Zeile**, wie sie am Client ankommt, und frischt sie
bei jeder Eingabe auf — bei einer MSI etwa:

```
msiexec /i "%ScriptPath%\files\setup.msi" /qn /norestart /l*v "%opsiLogDir%\app.installer.log" ALLUSERS=1 ADDLOCAL=Main
```

Steht ein Schalter doppelt da, sagt sie es. Lässt sich der Aufruf gar nicht bilden, steht
dort der Grund, mit dem auch der Bau abbrechen würde.

Beim Übernehmen abgelehnt wird:

* eine MSI-Eigenschaft mit Kleinbuchstaben im Namen. msiexec übernimmt von der
  Kommandozeile nur öffentliche Eigenschaften, und die sind großgeschrieben — `allusers=1`
  würde **still verworfen**;
* ein Wert mit Leerzeichen ohne doppelte Anführungszeichen — msiexec läse nur den Teil bis
  zum ersten Leerzeichen;
* `ADDLOCAL` oder `TRANSFORMS` unter den Eigenschaften. Dafür gibt es das Feld *Features*
  bzw. `[source] transform`;
* Argumente mit einfachen **und** doppelten Anführungszeichen — opsi-script kann das nicht
  darstellen.

Ein Wert, der beim eingetragenen Typ nicht wirkt — `msiProperties` bei einem NSIS-Installer
etwa —, meldet der Abgleich als Warnung.

*Übernehmen und weiter* schreibt Änderungen zurück in `product.toml`; Kommentare und
Spaltenausrichtung bleiben erhalten. Wer nichts ändert, bestätigt nur — dann wird nichts
geschrieben.

Bei einem Produkt, das es schon gibt, steht links der bisherige Wert aus `product.toml`
und rechts der Wert, mit dem gebaut wird; Abweichungen sind orange hervorgehoben.

Darunter stehen die **Befunde**. Interessant sind nicht Versionssprünge, sondern die
Änderungen mit Folgen:

| Befund | Bedeutung |
|---|---|
| Installertyp gewechselt | der Hersteller hat den Installer getauscht — `source.type` anpassen, sonst schlägt die stille Installation fehl |
| Features entfallen | `install.addLocal` verweist ins Leere — **der Bau bricht ab** |
| MSI-ProductCode geändert, UpgradeCode gleich | normaler Versionssprung. Windows kann nicht an Ort und Stelle aktualisieren; das Paket entfernt die Vorversion selbst, auf dem Client im selben Lauf. Von Hand ist nichts zu tun |
| ProductCode **und** UpgradeCode geändert | der Hersteller hat die Produktidentität gewechselt — `detect.displayName` prüfen |
| Erkennungsmuster passt nicht | `detect.displayName` findet den Eintrag nicht mehr — das Paket meldet nach der Installation einen Fehler |
| kein Erkennungsweg angegeben | weder Muster noch Versionsbefehl noch Programmdatei — **das Paket ginge auf jedem Client auf `failed`** |
| `install.command` fehlt bei `generic` | ohne den Aufruf lässt sich nicht bauen — **der Bau bricht ab** |
| Version nicht verwendbar | selbstentpackender Rahmen, siehe unten |
| Die Datei ist neuer als die Produktversion | `[source] version` steht fest, der Hersteller ist weiter — das Feld *Version* ist mit der Herstellerversion vorbelegt, siehe unten |
| Die Datei ist kein Installer, sondern ein ZIP-Archiv mit Entpacker | sie packt nur aus. Der Befund nennt, was drinsteckt (Treiberpaket, MSI, Setup) und wie es weitergeht |
| Katalogdatei des Treiberpakets fehlt | nur die `.inf` liegt in `files/`, nicht ihr Ordner — ohne Katalog nimmt Windows den Treiber nicht still an |

*Dieses Produkt überspringen* verwirft nur dieses eine Produkt; sind mehrere ausgewählt,
läuft es mit dem nächsten weiter.
Das Schließkreuz hat dieselbe Wirkung. In der Abschlussmeldung stehen solche
Produkte getrennt als *übersprungen*, nicht als technische Fehler. Sie werden in
diesem Durchgang weder hochgeladen noch gebaut, eingespielt, abgeholt oder aufgeräumt;
auch ihre Paketversion wird nicht erhöht. Bereits gespeicherte Produktdaten,
eine zuvor übernommene MSU und die geschriebene Analyse bleiben erhalten.
Wenn du ohne Änderungen fortfahren willst, trotzdem *Übernehmen und weiter* wählen.
Technische Fehler beim Öffnen des Fensters gelten weiterhin als Fehler, nicht als
bewusstes Überspringen.

Im kopflosen Betrieb (`--cli`) erscheint kein Fenster — dort dürfte nichts auf eine
Eingabe warten. Dieselben Befunde landen aber im Protokoll, und die harten Fälle
brechen ohnehin den Bau ab.

**Der Sonderfall selbstentpackender Installer.** Manche EXE-Installer sind nur eine Hülle
um den eigentlichen Setup — der Firefox-Installer etwa ist ein 7-Zip-Archiv, das sich
selbst entpackt. Seine Dateimetadaten melden dann die Version *der Hülle*: Firefox 140
gibt sich als `18.05` aus, weil das die Version des 7-Zip-SFX ist.

`probe.py` erkennt das am `InternalName` und **der Build bricht ab**, solange du nichts
tust. Das ist Absicht: eine falsche Paketversion wäre schlimmer als gar keine. Das Produkt
würde einmal installiert und danach für immer als „bereits neuer installiert"
übersprungen — spätere Updates kämen nie auf den Clients an.

Abhilfe: die echte Version in `product.toml` eintragen.

```toml
[source]
version = "140.14.0"
```

Woher du sie bekommst: **das Werkzeug schlägt sie dir vor.** Im Repository heißt die Datei
über alle Versionen gleich, beim Hersteller trägt ihr Name aber fast immer die Version —
und die Download-Adresse steht weiter in der `product.toml`. Bei Weiterleitungsadressen
wie `download.mozilla.org/?product=…` merkt sich `fetch.py` den Namen, unter dem der
Server die Datei ausgeliefert hat (`vendor_filename` in `probe.json`).

Im Fenster nach *Analysieren* ist das Feld **Version** dann schon vorbelegt, und der
Befund sagt, woher der Wert stammt. Nachsehen musst du trotzdem: geraten wird nur aus
einem Namen. Liefert der Name nichts her — `7z2603-x64.msi` schreibt die 26.03 ohne Punkt,
`vc_redist.x64.exe` gar nichts —, bleibt das Feld leer und du trägst von Hand ein.

Maßgeblich ist am Ende, was auf dem Client als
`DisplayVersion` in der Registry steht. Weicht dein Wert davon ab, schreibt das Paket nach
der ersten Testinstallation den richtigen Wert ins Log:

```
ofw: Abhilfe: in products/firefox/product.toml unter [source] version
     genau diesen Wert eintragen: 140.14.0
```

**Eine von Hand eingetragene Version bewegt sich nicht mit.** Das ist der Preis dieser
Abhilfe, und er wird beim nächsten Update fällig: *Von URL laden* holt die neue Datei, in
`[source] version` steht aber weiter die alte Nummer. Gemessen an WebView2 — die Datei
meldet `1.3.271.7` (ihren eigenen Installer), eingetragen war `153.0.4234.48`, geladen wurde
schon die 154. Bliebe das so, installierte der Client die 154, das Paket behauptete 153, und
beim übernächsten Update hielte der Client seine Version für neuer als das Paket und
überspränge es.

Deshalb schlägt *Analysieren* (und ebenso *Paket bearbeiten*) in diesem Fall die
**Herstellerversion aus der letzten Versionsprüfung** vor — das Feld *Version* ist damit
vorbelegt, und ein Befund sagt, warum. Der Vorschlag kommt, wenn der Hersteller weiter ist
als der eingetragene Wert **und** die Datei ihn wahrscheinlich enthält: weil sie in diesem
Lauf neu gekommen ist, oder weil sie nach der letzten Prüfung von einer Adresse geladen
wurde, die immer das Neueste liefert (Spalte *URL*: ✓ oder ↻). Bei einer festen Adresse mit
Versionsnummer kommt er nicht — die liefert ja gerade die alte Datei. Geschrieben wird wie
immer erst mit *Übernehmen*; die Paketversion beginnt dann wieder bei 1.

Die Reihenfolge, die daraus folgt: erst *Versionen prüfen*, dann *Von URL laden*.

**Wenn `probe.py` den Typ nicht erkennt**, sagt es bei einem Archiv von selbst, was los ist:
ein ZIP mit vorangestelltem Entpacker — Hersteller liefern Treiber gern als „WinZip
Self-Extractor“ — ist kein Installer, und der Befund nennt, was darin steckt. In allen
anderen Fällen hilft ein Blick in die Datei. Mit 7-Zip lässt
sich ein Installer auflisten, ohne ihn auszuführen:

```bash
"C:\Program Files\7-Zip\7z.exe" l products\<id>\files\<datei>.exe
```

Das zeigt, was darin steckt — bei einem Selbstentpacker etwa eine MSI, ein `setup.exe` und
mögliche Voraussetzungen. Daraus ergibt sich meist sofort der richtige Typ.

### 3.5 Bauen

Im Panel *Alles ausführen*. Das erledigt *Von URL laden* → *Analysieren* → *Hochladen* →
*Paket bauen* → *Paket abholen*. Das fertige Paket liegt danach in `dist/`.

Nur bauen, ohne Panel, direkt auf dem Server:

```bash
./bin/build/opsi-build.sh notepadplusplus
```

### 3.6 Einspielen

Im Panel *Auf Depot einspielen* (die Property-Politik `keep` erhält bestehende
Einstellungen auf dem Server), oder alles in einem Zug mit *Alles ausführen und einspielen*.

### 3.7 Auf einem Testclient prüfen

Produkt einem Testclient auf `setup` setzen. Danach das Log ansehen:
`c:\opsi.org\log\instlog.txt`. Am Ende steht immer eine dieser drei Zeilen:

```
Ergebnis: erfolgreich (setup notepadplusplus 8.6.9)
Ergebnis: uebersprungen (Version 8.6.9 ist bereits installiert)
Ergebnis: FEHLGESCHLAGEN - <Grund>
```

---

## 4. Eine neue Version einspielen

Das ist der Alltagsfall und geht in drei Schritten.

1. Neue Datei nach `products/<id>/files/` legen — **mit demselben Namen wie bisher**. Oder
   *Von URL laden*, wenn das Produkt eine Download-Adresse hat (Spalte *URL*); vorher
   *Versionen prüfen*, dann stimmen auch die Vorschläge im Fenster
2. *Analysieren* — liest die neue Version aus und aktualisiert `probe.json`. Das Fenster
   danach zeigt, was sich gegenüber der Vorversion geändert hat (siehe 3.4); hier siehst
   du unmittelbar, ob der Hersteller den Installertyp gewechselt oder Features umbenannt
   hat
3. *Alles ausführen* — mit gesetztem Haken *Paketversion beim Hochladen erhöhen*, falls sich die
   Programmversion nicht geändert hat, wohl aber das Paket. Der Haken ändert
   `[package] version` in deiner **lokalen** `product.toml`, bevor hochgeladen wird —
   die Änderung gehört also mit ins Repository

Die Reihenfolge ist dabei immer dieselbe, egal welche Schritte du wählst: erst alles auf
diesem Rechner (laden, analysieren, Paketversion erhöhen) für alle Produkte, dann einmal
hochladen, dann bauen, einspielen und abholen auf dem Server. Der Haken wirkt **beim
Hochladen** — auch wenn du nur *Hochladen* klickst. *Paket bauen* allein erhöht nichts, es
baut den zuletzt hochgeladenen Stand; so gibt es keine doppelte Erhöhung, wenn du erst
hochlädst und dann baust.

**Je Phase eine SSH-Verbindung, egal wie viele Produkte ausgewählt sind:** eine zum
Hochladen (das Archiv bzw. rsync samt Merkzettel), eine für *Paket bauen* und *Auf Depot
einspielen* aller Produkte zusammen, eine zum Abholen, eine zum Aufräumen. Welche Produkte
auf dem Server geklappt haben, meldet
`opsi-build.sh` in seiner letzten Zeile (`OFW-ERGEBNIS erfolgreich=… fehlgeschlagen=…`).
Mit *bei Fehler ganz abbrechen* hört es nach dem ersten fehlgeschlagenen Produkt auf; die
übrigen gelten dann als fehlgeschlagen.

**Archiv-Sync ist kein blosses Darueberentpacken mehr.** Das gilt fuer den
Archivtransport (`scp`) und den Werkzeugabgleich beim Panelstart. Der
Python-Empfaenger reist im Archiv mit; auf dem Server muss keine neue Datei vorab
installiert werden. Er prueft den vollstaendigen gzip-Strom, erlaubte Pfade und den
neuen Werkzeugmerkzettel, bevor er vorbereitete Dateien uebernimmt.

- Jede ausgewaehlte Produktquelle wird **komplett ersetzt**. Auch nur auf dem
  Server liegende Dateien innerhalb dieses Produktordners werden entfernt.
- Nicht ausgewaehlte Produktordner bleiben samt Metadaten unveraendert.
  Ein vollstaendiger Archiv-Sync behaelt Produkte, die nur auf dem Server
  vorhanden sind, und meldet sie im Protokoll.
- Entfallene Werkzeuge werden nur entfernt, wenn sie im bisherigen gueltigen
  Merkzettel stehen und ihr tatsaechlicher Inhalt noch dessen SHA256 entspricht.
  Eine nochmalige Pruefung der zurueckgesicherten Datei sichert den Loesch-Commit ab.
  Unbekannte Werkzeuge bleiben erhalten; veraenderte Altwerkzeuge werden mit
  Warnung behalten. Ohne alten Merkzettel gibt es keine Loeschfreigabe; ein
  beschaedigter alter Merkzettel bricht den Abgleich ab.
- Andere mitgelieferte Repositorydateien werden aktualisiert, aber nicht bei
  lokaler Abwesenheit pauschal geloescht. Das ist kein universeller
  Repositoryspiegel. Buildausgaben, Paketablagen, Logs und die lokale
  Geheimkonfiguration bleiben ausserhalb dieses Loeschumfangs.

Vorbereitung und Ruecksicherung liegen unter `.ofw-sync-*` im entfernten
Repository: **zusaetzlichen freien Platz fuer den neuen Stand und die alten
ausgetauschten Dateien einplanen**. Der bisherige Stand wird bei einem
Uebernahmefehler zurueckgespielt; der neue Werkzeugmerkzettel kommt zuletzt.
Misslingt auch die Wiederherstellung, meldet der Fehler `Sicherung behalten:`
mit dem aufbewahrten Verzeichnis. Dieses nicht loeschen und vor einem neuen
Sync den alten Stand daraus wiederherstellen.

Die Sperre `.ofw-sync-lock` verhindert zwei gleichzeitige Archivempfaenger.
Nach einem Prozessabbruch kann sie stehenbleiben: erst aktive Abgleiche
ausschliessen und Sicherungen pruefen, dann eine verwaiste Sperre gezielt
entfernen. Es gibt keine automatische Freigabe. Die Uebernahme ist nicht
stromausfallsicher ueber alle Dateien hinweg und sperrt weder rsync noch
manuelle Schreibzugriffe oder paralleles Einspielen. Solche Schreiblaeufe
nicht gleichzeitig ausfuehren. Symlinkziele und Datei-/Verzeichniskonflikte
werden vor der Uebernahme abgelehnt, nicht durch Loeschen aufgeloest.
Die rsync-Spiegelregeln selbst wurden hierdurch nicht geaendert.

**Properties beim Einspielen** ist `opsi-package-manager -p` und betrifft die
**Vorgabewerte der Properties auf dem Depot** — nicht die Werte, die du in configed einem
Client oder einer Gruppe gegeben hast; die bleiben immer.

| Auswahl | Wirkung |
|---|---|
| `keep` (Vorgabe) | Die Vorgaben auf dem Depot bleiben; nur neu hinzugekommene Properties bekommen die aus dem Paket |
| `package` | Die Vorgaben aus dem Paket gelten und überschreiben die auf dem Depot |

Wichtig für geänderte Vorgaben: Setzt du in `product.toml` einen anderen `default` einer
eigenen Property oder etwas unter `[property_defaults]`, kommt das mit `keep` auf einem
schon eingespielten Produkt **nicht** an — dafür einmal mit `package` einspielen.
`ask` (ein Dialog von `opsi-package-manager`) bietet das Panel nicht an: über SSH gibt es
kein Terminal, das ihn beantworten könnte. Direkt auf dem Server geht
`bash bin/build/opsi-build.sh --publish --properties ask <produkt>`.

Die Produktversion in opsi wird automatisch aus der Datei übernommen. Du musst nirgends
eine Versionsnummer eintragen.

Vergisst du Schritt 2, bricht der Build ab und sagt genau das:

```
FEHLER: probe.json passt nicht zur vorliegenden Installerdatei.
```

### Veraltete Pakete finden

Bleibt die Frage davor: Woher weißt du, dass es eine neue Version *gibt*? Dafür gibt es die
Spalte **Version Hersteller** und den Knopf *Versionen prüfen*. Er fragt bei jedem Produkt
die hinterlegte Adresse ab und trägt ein, was dort steht; das Zeichen daneben vergleicht mit
deinem Stand. ⯈ heißt: Der Hersteller ist weiter.

**Eingerichtet wird das je Produkt** mit drei Schlüsseln in `[source]`:

```toml
[source]
checkUrl   = "https://product-details.mozilla.org/1.0/firefox_versions.json"
checkJson  = "LATEST_FIREFOX_VERSION"
checkRegex = ""
```

`checkUrl` ist **nicht** die Download-Adresse: Geladen wird eine Datei, gefragt wird eine
Auskunft. `checkJson` greift in die Antwort — Punktschreibweise, eine Zahl adressiert eine
Liste (`assets.0.name`, `0.version.semver`). `checkRegex` holt aus dem Ergebnis heraus, was
wirklich die Version ist; Gruppe 1 zählt. Firefox ESR zeigt, wofür das gut ist: Mozilla nennt
dort `140.16.0esr`, und `([0-9.]+)` macht `140.16.0` daraus. Für alles auf GitHub passt
`https://api.github.com/repos/<owner>/<repo>/releases/latest` mit `checkJson = "tag_name"`
und `checkRegex = '^(?:[A-Za-z]+[._-]?)?(\d+(?:\.\d+)*)$'` als Vorschlag.
Er erkennt Tags wie `v2.56.0`, `RELEASE.2.9.0`, `release-1.2.3` und `26.03`. Tags mit einem
Anhang — `v2.56.0.windows.2`, `1.2.3-rc1`, `jdk-21.0.5+11` — brauchen einen eigenen Ausdruck:
Der Vorschlag meldet dann, dass er nicht passt, statt die Nummer still zu kürzen.

**Wenn Finden nicht reicht:** Manche Hersteller schreiben etwas *mitten* in die Nummer, und
dann lässt sich mit einem Ausdruck allein nichts ausrichten. Dafür gibt es `checkReplace` —
geschrieben wie der Ersatz bei `re.sub`, `\1` und `\2` stehen für die Klammergruppen:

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

Ohne das stünde bei beiden dauerhaft ein ⯈, obwohl nichts zu tun ist — und ein Zeichen, das
immer leuchtet, sieht bald niemand mehr an.

Eine Gruppe, die nicht mitgespielt hat, setzt der Ersatz leer ein; die Punkte, die dabei am
Rand oder doppelt übrig bleiben, fallen weg. Aus `\1.\2` wird bei `v2.56.0.windows.1` also
`2.56.0` und nicht `2.56.0.`. Damit lässt sich „hängt die Zahl nur manchmal an“ ausdrücken. Beim Adoptium-Beispiel lohnt sich beim nächsten
Release ein Blick, ob die Zählweise geblieben ist; solche Zuordnungen sind Herstellerlaune,
keine Norm.

### Woher man die Adresse bekommt

Das ist die eigentliche Arbeit, und dafür gibt es den Menüpunkt *Produkt → Prüfadresse
suchen …* mit **drei Fundstellen**. Keine davon kennt alles, deshalb alle drei:

| Knopf | Was er tut | Taugt für |
|---|---|---|
| **Evergreen** | durchsucht [EUCPilots/evergreen-apps](https://github.com/EUCPilots/evergreen-apps), rund 570 Manifeste, je eines pro Anwendung; `Get.Update.Uri` darin ist die Adresse, `MatchVersion` der Ausdruck | die verbreiteten Unternehmensanwendungen |
| **GitHub** | sucht das Repository (nach Sternen sortiert) und baut daraus die Releases-API. Steht in `[source] url` schon eine `github.com`-Adresse, ist das Repository ohne jede Anfrage bekannt und steht beim Öffnen des Fensters bereits da | alles, was seine Releases auf GitHub veröffentlicht |
| **Chocolatey** | fragt die Paketschnittstelle ab und zeigt die gefundene Version sofort; zusätzlich wird das `update.ps1` des Pakets durchgesehen, ob es eine Auskunft des Herstellers selbst nennt | den Rest — Chocolatey deckt praktisch den ganzen Windows-Bestand ab |

Nach der Auswahl holt *Adresse prüfen* die Antwort und stellt die in Frage kommenden Felder
zur Wahl — für JSON und für XML —, damit der Pfad nicht geraten werden muss.

Alle Netzabfragen dieses Fensters laufen im Hintergrund, auch das Lesen eines
Evergreen-Manifests, die Pruefung des angeklickten Felds und der Probelauf nach
*Uebernehmen*. Waehrend einer Anfrage sind die Aktionstasten gesperrt; das
Fenster bleibt bedienbar. Aenderst du Eingabefelder, wird die ausstehende
Antwort nicht mehr eingesetzt, selbst wenn du den alten Text wiederherstellst.
Dann die Suche oder Pruefung erneut starten.

*Abbrechen* und das Fensterschliesskreuz schliessen den Dialog und verwerfen
noch nicht uebernommene Ergebnisse. Ein laufender HTTP-Aufruf wird dabei
nicht hart beendet; er nutzt weiterhin seine bisherigen Zeitlimits. Bis
sein Abschluss verarbeitet ist, bleibt der Panelauftrag reserviert.
*Uebernehmen* speichert dagegen die Einstellungen und schliesst das Fenster
wie bisher. Der anschliessende Probelauf laeuft im Hintergrund weiter:
Erfolg oder Fehler erscheinen im Protokoll, die Produktliste wird aktualisiert.
Dialogschliessen macht bereits gespeicherte Einstellungen nicht rueckgaengig.

Eine vierte Fundstelle hat keinen Knopf, weil sie sich nicht durchsuchen lässt, aber zweimal
geholfen hat: **[endoflife.date](https://endoflife.date)** führt je Produkt die aktuellen
Stände pro Versionszweig, als JSON und mit stabiler Adresse. Für LibreOffice
(`/api/libreoffice.json`, erster Eintrag ist der neueste Zyklus) und für Python
(`/api/python/3.13.json`, Feld `latest`) ist das der sauberste Weg — python.org liefert
zwar eine API, aber 268 Releases in aufsteigender Reihenfolge, aus denen sich „das neueste
3.13" mit einem Pfad nicht herausgreifen lässt.

### Den richtigen Eintrag aus einer Liste greifen

Antworten enthalten oft mehrere Varianten desselben Dings, und dann ist die Position der
falsche Griff. Eine eckige Klammer wählt stattdessen nach Inhalt aus — in JSON nach Feldern,
in XML nach Attributen:

```toml
# Microsoft führt unter einem Edge-Kanal alle Plattformen in einem Topf,
# und der erste Eintrag ist dort Linux.
checkUrl  = "https://edgeupdates.microsoft.com/api/products?view=enterprise"
checkJson = "[Product=Stable].Releases[Platform=Windows,Architecture=x64].ProductVersion"

# In XML greift dieselbe Klammer auf Attribute zu.
checkXml  = "bundle[id=Editor.x64]/update@version"
```

Mehrere Bedingungen werden mit Komma verbunden, verglichen wird als Text ohne Rücksicht auf
Groß- und Kleinschreibung, und genommen wird der erste Treffer. Passt nichts, nennt die
Fehlermeldung die Werte, die dort tatsächlich vorkommen.

### Vorsicht bei gestaffelter Auslieferung

Die unangenehmste Falle, und sie sieht harmlos aus: **Eine Version, die es gibt, ist nicht
automatisch eine Version, die man bekommt.** Google rollt Chrome gestaffelt aus. Die
Versionsliste nannte am 18.09.2026 bereits `154.0.8037.44` — ausgeliefert an 0,5 % der
Installationen, während jeder Download `153.0.8010.53` bekam. Die Spalte hätte wochenlang ein
Update gemeldet, das so nicht zu holen war.

Deshalb fragt der Chrome-Eintrag `/releases` ab statt `/versions`, mit zwei Filtern:
`endtime=none` für „läuft gerade" und `fraction>=0.5` für „bekommt die Mehrheit". Wo eine
Schnittstelle so etwas anbietet, lohnt der Blick, ob sie zwischen *bekannt* und
*ausgeliefert* unterscheidet.

Drei Dinge aus der Praxis, die Zeit sparen:

* **Chocolatey meldet die Version des Pakets**, nicht die des Herstellers. Meist dieselbe,
  gelegentlich einen Tag hinterher. Wo es eine Auskunft des Herstellers gibt, ist sie die
  bessere Wahl.
* **Ein Repository auf GitHub heißt nicht, dass es dort Releases gibt.** TortoiseGit spiegelt
  nur den Quelltext; die Releases-API antwortet mit 404. Dann bleibt Chocolatey.
* **Unbekannte Paketnamen quittiert Chocolatey mit HTTP 406**, nicht mit einem leeren
  Ergebnis. Das Fenster übersetzt das; der richtige Name steht in der Adresse auf
  `community.chocolatey.org/packages/<name>`.

Und drei Programme, für die es in keiner der Fundstellen etwas gibt: der **Brother P-touch
Editor**, **Sizer** und **USB Network Gate**. Kleine oder herstellergebundene Software ohne
öffentliche Versionsauskunft — dort bleibt die Spalte leer, und das ist die richtige Antwort.
Dasselbe gilt für die **Defender-Updates**: Sie erscheinen mehrmals täglich, eine Prüfung
wäre sinnlos. Bei den **Windows-Updates** übernimmt das die Monatsroutine in Abschnitt 7.

Was in keiner der drei Fundstellen steht, wird von Hand eingetragen. Alle drei sind fremde
Projekte und bleiben Nachschlagewerk — fällt eines aus, kostet das Bequemlichkeit und sonst
nichts.

### Andere Formate als JSON

Antwortet eine Adresse mit **XML**, tritt `checkXml` an die Stelle von `checkJson`. Namensräume
werden dabei ignoriert — die Chocolatey-Antwort hieße sonst
`{http://schemas.microsoft.com/ado/2007/08/dataservices}Version`, und das will niemand in
einer `product.toml` stehen haben:

```toml
checkUrl = "https://community.chocolatey.org/api/v2/Packages()?$filter=(tolower(Id)%20eq%20'filezilla')%20and%20IsLatestVersion"
checkXml = "entry/properties/Version"
```

Für **YAML** gibt es bewusst keinen eigenen Schlüssel: Die Standardbibliothek hat keinen
Leser, und ein eigener wäre für die Aufgabe „eine Zeile finden" weit über dem Ziel. Bleiben
`checkJson` und `checkXml` leer, gilt die Antwort als Rohtext, und ein **verankerter**
Ausdruck holt die Version heraus:

```toml
# Die Zeile lautet dort "softwareVersion: Zabbix 7.4.14" - alles bis zur
# ersten Ziffer wird uebersprungen.
checkUrl   = "https://raw.githubusercontent.com/zabbix/zabbix/refs/heads/master/publiccode.yml"
checkRegex = "softwareVersion:[^0-9]*([0-9.]+)"
```

Auf den Anker kommt es an: `([0-9.]+)` allein liefert in derselben Datei `0.5.0` — die
Versionsnummer des Dateiformats, die weiter oben steht. Gemessen, nicht ausgedacht. Dasselbe
gilt für jede andere Antwort, die einfach nur Text ist.

**Wo das Ergebnis liegt:** in `products/<id>/check.json`, neben `probe.json`. Das ist
Absicht: Geprüft wird auf dem Rechner mit Internet, angesehen auch auf dem am opsi-Server.
Dort füllt sich die Spalte trotzdem, mit dem Stand vom letzten Mal.

Drei Dinge, die die Prüfung **nicht** tut:

* Sie sucht die Version nicht auf Downloadseiten. Wo es keine maschinenlesbare Auskunft
  gibt, bleibt die Spalte leer — warum das so ist, steht in
  [docs/download-adressen.md](docs/download-adressen.md). (Die Download-*Adresse* dagegen
  lässt sich von einer Seite ablesen, siehe den nächsten Abschnitt.)
* Sie lädt nichts. Das bleibt *Von URL laden*, und ob die neue Version taugt, entscheidest du.
* Sie läuft nicht von selbst. Weder beim Start noch bei *Alles ausführen* — am opsi-Server
  gäbe es dafür kein Internet, und jeder Start liefe in Zeitüberschreitungen.

Scheitert ein Abruf, bleibt die zuletzt bekannte Version stehen und der Grund steht im
Protokoll. Eine Störung im Netz soll nicht löschen, was gestern noch galt.

### Download-Adressen, die nicht veralten

Enthält `[source] url` eine Versionsnummer (`…/v8.9.8/npp.8.9.8.Installer.x64.msi`), lädt
*Von URL laden* auch dann noch die alte Datei, wenn der Hersteller längst weiter ist —
fehlerfrei und deshalb unbemerkt. Die Spalte **URL** zeigt, woran du bei jedem Produkt bist
(Maus auf ein Zeichen halten, dort steht, was zu tun ist):

| Zeichen | Bedeutung |
|---|---|
| ✓ | feste Adresse ohne Versionsnummer — bleibt gültig |
| ↻ | Adresse wird bei jedem Laden von einer Seite des Herstellers abgelesen — bleibt gültig |
| ! | feste Adresse mit Versionsnummer — veraltet beim nächsten Release |
| ‼ | wie !, und der Hersteller ist schon weiter: es würde wieder die alte Version geladen. *Von URL laden* warnt dann auch im Protokoll |
| ✗ | das Ablesen der Adresse ist beim letzten *Versionen prüfen* gescheitert |
| – | keine Adresse; *Von URL laden* ist ausgegraut, wenn nur solche Produkte gewählt sind |

**Abhilfe für ! und ‼:** die Adresse ablesen statt fest eintragen. Drei Schlüssel in
`[source]`; eingerichtet und ausprobiert wird das unter *Produkt → Download-Adresse
einrichten …*:

```toml
# GitHub: die Releases-API aus checkUrl nennt die Adressen gleich mit - urlPage bleibt leer
urlRegex = '"browser_download_url":\s*"([^"]*/npp\.[\d.]+\.Installer\.x64\.msi)"'

# Downloadseite, die alle Versionen auflistet: die höchste gewinnt
urlPage  = "https://www.python.org/downloads/windows/"
urlRegex = 'href="([^"]*/python-3\.13\.\d+-amd64\.exe)"'
urlPick  = "highest"

# Verzeichnisliste, {version} kommt aus der Versionsprüfung
urlPage  = "https://cdn.zabbix.com/zabbix/binaries/stable/7.4/{version}/"
urlRegex = 'href="([^"]*zabbix_agent2-[\d.]+-windows-amd64-openssl\.msi)"'
```

Gruppe 1 des Ausdrucks ist die Adresse; relative Adressen und `&amp;` werden aufgelöst.

**Welche Seite gelesen wird.** Steht in `urlPage` etwas, ist es diese Seite. Ist `urlPage`
leer, wird die Antwort der Prüfadresse (`checkUrl`) gelesen — bei GitHub nennt die
Releases-API Version und Adressen in einer Antwort, das spart die zweite Anfrage. Gibt es
weder das eine noch das andere, kann nichts ermittelt werden; der Dialog sagt das unter dem
Feld *urlPage* in Rot und nimmt eine solche Regel nicht an.

**Der kurze Weg bei GitHub.** Hat das Produkt eine feste GitHub-Adresse
(`…/releases/download/v5.1.12/paint.net.5.1.12.winmsi.x64.zip`), stehen beim Öffnen des
Dialogs schon die Seite (die Releases-API des Projekts) und der Ausdruck in den Feldern.
*Seite holen* zeigt, was er trifft, *Übernehmen* trägt es ein. Hat das Produkt noch keine
Versionsprüfung, ist der Haken **„Diese Seite auch als Versionsprüfung eintragen“** gesetzt:
dann schreibt *Übernehmen* die Seite als `checkUrl` (mit `checkJson = "tag_name"`) und lässt
`urlPage` leer — Version und Download-Adresse kommen danach aus derselben Anfrage, und die
Spalte *Version Hersteller* füllt sich. Schreibt das Projekt seinen Tag ungewöhnlich und
passt die abgelesene Version nicht: *Produkt → Prüfadresse suchen …*.

**Vorschlag einsetzen.** Der Knopf bildet die Regel aus der bisherigen festen Adresse
(`url`) und zeigt sofort, was sie trifft. Die Seite trägt er nur ein, wenn `urlPage` leer
ist und sie sich aus der Adresse ergibt (GitHub). Den Ausdruck bildet er aus dem Dateinamen:
Versionsnummern werden zu `[\d.]+`, alles andere bleibt wörtlich (`x64`, `win64`); bei
anderen Seiten als GitHub wird der Dateiname dazu in den Links der geholten Seite gesucht.
Trifft der eingetragene Ausdruck nichts, der Vorschlag aber schon, steht er gleich unter der
Fehlermeldung. Von selbst ersetzt der Dialog nichts: beim Tippen trifft ein halbfertiger
Ausdruck ständig nichts. Den Vorschlag immer am Ergebnis prüfen — auf einer Seite mit
mehreren Versionszweigen (python.org: 3.13 und 3.14) trifft er alle, dort den Ausdruck enger
fassen oder `urlPick = "highest"` bewusst wählen.

**Einen Ausdruck testen**, ohne etwas herunterzuladen:

1. Im Dialog *Seite holen* — die Seite wird einmal geholt, danach wird der Ausdruck bei
   jedem Tastendruck dagegen ausgewertet: Treffer, gewählter Treffer, fertige Adresse. Passt
   er auf nichts, zeigt der Dialog die Stelle, an der in der Seite die erste `.msi`/`.exe`
   steht, und — wenn es einen passenden gibt — den Vorschlag aus der festen Adresse.
2. *Adresse ermitteln* fragt die gefundene Adresse an, liest aber nur die Kopfzeilen:
   Ziel, Dateiname, Typ, Größe. Liefert sie eine Webseite statt einer Datei, steht dort
   eine Warnung.
3. Auf der Kommandozeile dasselbe: `python bin\win\downloadurl.py notepadplusplus`

Ändert sich die Seite im Feld, nachdem sie geholt wurde, wertet der Dialog nichts Altes
mehr aus und verlangt *Seite holen* neu.

*Versionen prüfen* liest die Adresse gleich mit ab, legt sie in `check.json` ab und nennt
sie im Protokoll — oder den Grund, warum es nicht ging. Das gilt auch für ein Produkt, das
nur eine Regel mit eigener `urlPage` hat und keine Prüfadresse. *Von URL laden* liest die
Adresse trotzdem jedes Mal neu. Scheitert das Ablesen, bricht der Schritt mit
Fehler ab — **ohne** auf die alte feste Adresse auszuweichen. Seiten, die ihre Links erst
per JavaScript erzeugen (FileZilla), lassen sich so nicht lesen; dort bleibt es beim
Ablegen von Hand.

#### Der Installer steckt in einem ZIP-Archiv

Manche Hersteller liefern die MSI nicht direkt aus, sondern verpackt — paint.net etwa:

```
https://github.com/paintdotnet/release/releases/download/v5.1.12/paint.net.5.1.12.winmsi.x64.zip
        └─ darin: paint.net.5.1.12.winmsi.x64.msi
```

Im Paket muss die MSI liegen, nicht das Archiv. *Von URL laden* und *Neues Paket anlegen*
packen deshalb aus: Liefert die Adresse ein ZIP-Archiv und endet `[source] installer` auf
`.msi`, `.exe` oder `.msu`, wird **die einzige Datei mit dieser Endung** herausgeholt und
unter dem gewohnten Namen abgelegt. Das Protokoll sagt es:

```
  Die Adresse liefert ein ZIP-Archiv (1 Dateien). Daraus wird ausgepackt: paint.net.5.1.12.winmsi.x64.msi
```

Einzutragen ist dafür nichts. Die Adresse selbst wird wie jede andere behandelt — bei
GitHub also mit `urlRegex`, hier auf den Namen des Archivs:

```toml
[source]
installer = "files/paintdotnet-x64.msi"
checkUrl  = "https://api.github.com/repos/paintdotnet/release/releases/latest"
checkJson = "tag_name"
urlRegex  = '"browser_download_url":\s*"([^"]*/paint\.net\.[\d.]+\.winmsi\.x64\.zip)"'
```

Liegen **mehrere** passende Dateien im Archiv, wird nicht geraten: der Schritt bricht ab,
nennt alle Kandidaten und lässt die bisherige Installerdatei stehen. Dann wählt
`urlUnpack` — ein regulärer Ausdruck, der nur auf den Pfad der gewünschten Datei im Archiv
passt (Groß-/Kleinschreibung egal):

```toml
urlUnpack = 'x64\.msi$'
```

Grenzen: Gemeint ist das blanke ZIP. Eine EXE mit vorangestelltem Entpacker („WinZip
Self-Extractor“) wird nicht angefasst — sie kann genauso gut ein richtiger Installer sein;
dazu sagt *Analysieren* etwas. Ein Treiberpaket (`.inf`) besteht aus einem ganzen Ordner
und wird weiter von Hand ausgepackt. Was in einem Archiv steckt, zeigt erst das Laden;
*Adresse ermitteln* im Dialog liest nur die Kopfzeilen und weist auf das Archiv hin.

---

## 5. Pakete, die nur Dateien ausrollen

Nicht jedes Paket installiert ein Programm. Konfigurationsdateien, Plugins oder Vorlagen
sollen oft nur an eine bestimmte Stelle im Dateisystem kopiert werden. Dafür gibt es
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
**keine** `[source] installer` — der Build lehnt sie für diesen Typ sogar ausdrücklich ab.

**Regeln fuer Payload-Quellen beim Bauen:**

* `from` ist immer relativ zu `products/<id>/payload/`. `/` und `\` werden als
  Unterordnertrenner unter Windows und Linux gleich behandelt. Leer oder `.` bedeutet
  die gesamte Payload. Das gilt auch fuer die Altform `post.payload_target`.
* Absolute Pfade, Laufwerksangaben (auch `C:ordner`), UNC-Pfade und jede
  `..`-Komponente werden vor dem Verzeichnislauf abgelehnt.
* Der gesamte Payload-Baum einschliesslich seiner Wurzel muss aus echten Ordnern
  und regulaeren Dateien bestehen: keine symbolischen Links, Junctions oder
  anderen Windows-Reparsepoints. Das gilt auch fuer interne/defekte Links und
  nicht ausgewaehlte Unterordner, weil die gesamte Payload ins Paket kopiert wird.
  Falls bisher Links verwendet wurden, die benoetigten Dateien vorher als
  regulaere Kopien unter `payload/` ablegen.
* `|` und `>>` sind als interne Listentrenner in Quelle, Ziel und erzeugten
  Zieldateipfaden unzulaessig. Zeilenumbrueche und ungeeignete Steuerzeichen
  werden ebenfalls als Fehler gemeldet. Nicht lesbare Verzeichnisse werden
  nicht still als leer behandelt.

Drei Dinge sind anders als bei einem Installerpaket:

**Die Version pflegst du selbst.** Es gibt keine Datei, aus der sie sich lesen ließe. Sie
ist das, was opsi vergleicht — erhöh sie bei **jeder** inhaltlichen Änderung, sonst
rollt das Paket nicht neu aus. Bewährt hat sich das Datum: `2026.09`.

**Erkannt wird über den opsi-Marker.** Ausgerollte Dateien hinterlassen keinen Eintrag in
der Uninstall-Registry. Stattdessen dient der Marker unter
`HKLM\SOFTWARE\opsi.org\products\<id>` als Nachweis; dort steht die zuletzt ausgerollte
Version. `detect.displayName` und die übrigen Erkennungsfelder bleiben leer.

**Die Deinstallation entfernt genau die eigenen Dateien.** Beim Bauen entsteht eine Liste
aller abgelegten Zielpfade, die mit ins Paket wandert. Entfernt wird exakt diese Liste —
das Zielverzeichnis bleibt bestehen. Das ist wichtig, wenn du in ein gemeinsam genutztes
Verzeichnis wie `Notepad++\plugins` kopierst: ein Löschen des ganzen Verzeichnisses würde
fremde Plugins mitnehmen.

Nach der Installation wird geprüft, ob **jede** Datei am Ziel liegt. Fehlt eine, endet das
Paket mit `failed` und nennt sie im Log. Ein Kopiervorgang liefert keinen Exitcode — diese
Prüfung ist deshalb die einzige Kontrolle, und dafür die gründlichere.

### Abhängigkeit von einem anderen Produkt

Plugins für Notepad++ haben ohne Notepad++ keinen Ort, an den sie gehören. Statt das nur
im `advice`-Text zu erwähnen, trägst du es maschinenlesbar ein:

```toml
[[dependency]]
requiredProduct = "notepadplusplus"
action          = "setup"
requiredStatus  = "installed"
requirementType = "before"
```

Damit sorgt **opsi selbst** für die Reihenfolge: wird dieses Paket auf `setup` gesetzt,
installiert opsi vorher Notepad++, falls es fehlt. Du musst im Skript nichts prüfen.

Den Alltagsfall musst du nicht von Hand tippen: **im Fenster nach *Analysieren* gibt es
eine Liste *Setzt voraus*** mit allen anderen Produkten des Repositorys. Was du dort
markierst — mit Strg oder Umschalt auch mehreres — landet als je ein solcher Block in
`product.toml`; nichts markiert entfernt sie wieder.

Die Liste deckt bewusst nur die einfache Form ab: „muss vorher installiert sein", in
beliebiger Anzahl. Weicht eine Abhängigkeit davon ab (`requiredAction`,
`requirementType = "after"`, `action = "uninstall"`), zeigt das Fenster **alle** nur an und
rührt sie nicht an — eine bloße Produktliste würde beim Speichern sonst die Feinheiten
verlieren. Diese Fälle bleiben Handarbeit in `product.toml`.
Auch zusätzliche unbekannte Felder sperren die einfache Liste. Beim Speichern
werden eingebettete TOML-Beispiele nicht als echte Abhängigkeiten behandelt.
Die Änderung wird vollständig geparst und semantisch geprüft, bevor eine temporäre
Datei das Original atomar ersetzt. Eine nicht sicher bearbeitbare Schreibweise
wird ausdrücklich abgelehnt; dann die Datei von Hand bearbeiten.

Steht eine Abhängigkeit auf einem Produkt, das es im Repository nicht gibt, weist das
Fenster in Rot darauf hin: beim Übernehmen ginge dieser Eintrag verloren. Für ein
Fremdprodukt wie `javavm` trägst du ihn deshalb besser direkt in `product.toml` ein.

Die fünf Felder:

| Feld | Bedeutung |
|---|---|
| `requiredProduct` | Verzeichnisname des anderen Produkts, **ohne Präfix** — genau wie `id`. Das Präfix kommt beim Bauen aus `framework.toml` dazu |
| `action` | *unsere* Aktion, die die Abhängigkeit auslöst. Meist `setup` |
| `requiredStatus` | `installed` — muss installiert **sein**; opsi holt es nach, falls es fehlt. Der Normalfall |
| `requiredAction` | Alternative zu `requiredStatus`: `setup` erzwingt, dass das andere Produkt in diesem Lauf **mitläuft**, auch wenn es schon installiert ist |
| `requirementType` | `before` oder `after` — vor oder nach diesem Paket |

`requiredStatus` und `requiredAction` schließen einander aus; der Build bricht ab, wenn
beide gesetzt sind.

Der Build prüft außerdem, ob die Abhängigkeiten einen **Ring** bilden (A braucht B braucht
A). Den könnte opsi nicht auflösen, und der Fehler zeigte sich erst auf dem Client.

> **Fremdprodukte** wie `javavm` oder `mshotfix` tragen kein Präfix und liegen nicht in
> diesem Repository. Sie können trotzdem genannt werden — der Build übernimmt den Namen
> dann unverändert und warnt, weil an derselben Stelle auch ein Tippfehler stehen könnte.

---

## 6. Installation von einem lokalen Verzeichnis

Standardmäßig läuft die Installation direkt von der Depot-Freigabe — so ist opsi gedacht.
Manche Installer kommen damit nicht zurecht: sie verlieren beim Starten von Kindprozessen
die Netzwerkanmeldung, stolpern über UNC-Pfade, oder die Verbindung reißt bei einer langen
Installation ab.

Für diese Fälle gibt es die Property **`copy_to_local`**. Ist sie gesetzt, kopiert das
Paket die Installerdateien zuerst nach `c:\opsi.org\tmp\<produkt>\files`, installiert von
dort und räumt anschließend wieder auf — auch dann, wenn die Installation fehlgeschlagen
ist. Im opsi-setup-detector heißt dieselbe Option *„Installiere von lokalem, temporären
Verzeichnis"*.

Vorgabe ist `false`, weil das Kopieren bei jedem Lauf Zeit und Plattenplatz kostet — bei
Firefox wären das 70 MB. Einschalten also gezielt pro Produkt oder pro Client, wenn ein
Installer Probleme macht. Bei Windows-Updates ist es dagegen Pflicht und deshalb dort
voreingestellt.

Vor dem Kopieren wird geprüft, ob genug Platz frei ist; die benötigte Größe steht im Paket
und stammt aus der tatsächlichen Dateigröße. Reicht der Platz nicht, bricht das Paket ab,
bevor irgendetwas kopiert wurde.

---

## 7. Windows-Updates einspielen

Kumulative Updates für Windows 11 gehen einen eigenen Weg — nicht über *Neues Paket
anlegen*, sondern über **MSU-Update verwalten** (in der Knopfleiste und im Menü
*Produkt*).

Die ausführliche Begründung steht in [docs/windows-updates.md](docs/windows-updates.md).
Hier nur, was du im Monatsrhythmus tust.

### 7.1 Die Monatsroutine

**Erstens**, auf dem Rechner mit Internetzugang laden:

```bash
.\Get-Win11OfflineUpdates.ps1 -Os 25h2
```

**Zweitens**, im Panel *MSU-Update verwalten*. Oben wählst du die **Arbeitsweise**:

| | |
|---|---|
| *Bearbeiten* | ein vorhandenes Produkt auf den neuen Stand bringen — der Alltagsfall |
| *Kopieren* | ein vorhandenes als Vorlage nehmen und unter neuem Namen anlegen |
| *Neu anlegen* | leer beginnen |

Dann:

1. Bei *Bearbeiten* sind Version und Ziel-Buildnummer sofort ausgefüllt — sie kommen aus
   der `product.toml` des Produkts.
2. *Hinzufügen* → die neue `.msu` wählen. Ein eindeutig höherer Build derselben
   Buildreihe wird automatisch **Ziel**; ältere Checkpoints ändern das Ziel nicht.
   Bei unbekannten, gleichrangigen oder verschiedenen Buildreihen die gewünschte Datei
   ausdrücklich mit *Als Ziel markieren* wählen. Eine einzelne Datei ohne weitere
   Kandidaten ist eindeutig und wird direkt Ziel.
   Automatische Angaben zu Version, Build, KB und Update-Beschreibung stammen gemeinsam
   von dieser Zieldatei. Manuelle Eingaben bleiben erhalten; bekannte Widersprüche müssen
   vor dem Übernehmen korrigiert werden. Fehlende Angaben werden nicht aus Checkpoints
   oder dem vorherigen Update ergänzt.
3. *Übernehmen*.

Bei 5 GB dauert das einige Minuten — kopieren, SHA256 prüfen, `product.toml` schreiben,
analysieren. Der Fortschritt steht im Protokollfenster.
Ein veralteter gespeicherter KB-Wert wird bei eindeutigem KB-Dateinamen im Dialog
mit Warnung korrigiert; auf der Platte ändert sich erst mit *Übernehmen* etwas.
Nach einem Codeupdate das Panel neu starten; bereits geöffnete Dialoge verwenden
weiterhin den vorher geladenen Code.

**Drittens**, wie bei jedem Produkt: Haken *Paketversion beim Hochladen erhöhen* setzen, dann
*Hochladen* → *Paket bauen*.

### 7.2 Was das Fenster von dir will

Drei Felder. Normalerweise füllen sie sich von selbst — aus einer `version.json` oder
`readme.md` neben der `.msu`, aus der zentralen `manifest.json` des Ladewerkzeugs, oder
bei einem vorhandenen Produkt aus diesem selbst.

| Feld | Beispiel | Wozu |
|---|---|---|
| Version | `2026.06.09` | das Erscheinungsdatum. Das ist es, was opsi zwischen zwei Ausgaben vergleicht — die Datei selbst trägt keine Version |
| Ziel-Buildnummer | `26200.9168` | **nur beim Kumulativupdate.** Daran entscheidet der Client, ob das Update nötig ist, und daran weist er nach dem Neustart nach, dass es ankam |
| oder KB-Nummer | `KB5120708` | für jede andere `.msu` — ein .NET-Rollup, ein Servicing-Stack-Update oder die Defender-Plattform ändern die Windows-Buildnummer nicht. Gefragt wird dann, ob DISM das Paket als installiert führt |
| Anzeigename | | wie das Produkt in opsi heißen soll |

*Übernehmen* bleibt gesperrt, solange etwas fehlt oder die Form nicht stimmt; der Grund
steht darunter im Klartext. Die Buildnummer findest du im Titel des Updates in Klammern
und im Changelog als „OS Builds 26200.9168 and …". Die Angabe aus der Registry
(`10.0.26200.9168`) muss ohne das führende `10.0.` eingetragen werden. Die KB-Nummer wird
aus dem Dateinamen vorbelegt.

Damit die zentrale `manifest.json` gefunden wird, trägst du sie in `bin/win/config.toml`
ein:

```toml
[updates]
manifest = "X:/.../win11-offline-updater/Downloads/manifest.json"
```

Nötig ist das nicht — die `readme.md` neben der Datei reicht.

Nach dem Übernehmen legt das Werkzeug im Produktverzeichnis eine `version.json` ab. Sie
hält Prüfsumme, Größe und KB-Nummer fest und wird mitversioniert: die `.msu` selbst ist
für git zu groß, und damit ist diese Datei das Einzige, was später noch belegt, *welche*
Datei einmal eingespielt wurde.

### 7.3 Mehrere Dateien in einem Produkt

Das ist der Normalfall, nicht die Ausnahme. Seit Windows 11 24H2 kann ein Kumulativupdate
ein Vorgänger-Update voraussetzen („Checkpoint"). DISM löst das selbst auf — es sucht sich
die nötigen Vorgänger aus dem Verzeichnis der Zieldatei.

Deshalb: **die Dateiliste im Fenster ist der Zielzustand** von `products/<id>/files/`,
nicht nur eine Liste von Zugängen. Was du dort entfernst, wird auch entfernt. Das ist
Absicht — eine übriggebliebene `.msu` vom Vormonat würde DISM sonst als
Checkpoint-Kandidaten heranziehen.

Genau eine Datei ist das **Ziel** (Spalte *Ziel*, Knopf *Als Ziel markieren*). Die
anderen gelten als Checkpoints.

### 7.4 Was auf dem Client passiert

Anders als bei jedem anderen Paket läuft das Skript **zweimal**:

```
Lauf 1  Buildnummer vergleichen -> DISM /Online /Add-Package -> Neustart
Lauf 2  (nach dem Neustart, von selbst) Buildnummer nachpruefen
```

Der Grund: ein Kumulativupdate wirkt erst nach dem Neustart. Bis dahin meldet Windows
unverändert den alten Build — eine Prüfung im selben Lauf würde jede erfolgreiche
Installation als Fehlschlag ausweisen.

Zwei Properties, die du kennen solltest:

| Property | Wirkung |
|---|---|
| `reboot_policy` | bei `suppress` unterbleibt der Neustart. Dann ist der Client **nicht** gepatcht, bis jemand ihn startet — das Log sagt das deutlich |
| `copy_to_local` | steht bei Update-Produkten auf `true` und sollte dort bleiben (siehe Abschnitt 6) |

Dazu kommt die Liste `install.rebootBlockingProcesses` aus `product.toml` — sie ist die
Vorgabe der Property `reboot_blocking_processes` und damit je Client änderbar. Läuft einer
dieser Prozesse, wird **nie** automatisch neu gestartet — unabhängig von `reboot_policy`.
Nicht zu verwechseln mit `install.blockingProcesses`: die verhindert die Installation,
diese hier nur den Neustart danach. Die Namen werden ohne `.exe` und ohne Rücksicht auf
Groß- und Kleinschreibung verglichen; ein getipptes `OUTLOOK.EXE` wirkt also auch.

### 7.5 Deinstallieren geht nicht

*Deinstallieren* schlägt bei einem Update-Produkt mit Begründung fehl. Das ist Absicht:
ein Kumulativupdate lässt sich nur über `DISM /Online /Remove-Package` und den Paketnamen
aus `DISM /Online /Get-Packages` zurückziehen, und der Client ist danach nicht mehr auf
dem aktuellen Patchstand. Diese Entscheidung soll jemand bewusst treffen, statt sie einem
Knopf zu überlassen.

---

## 8. Was liegt auf dem Server?

*Serverstand abrufen* fragt über SSH zweierlei ab: was per *Hochladen* im Repository auf dem
Server liegt, und welche Produkte mit deinem Präfix auf dem Depot eingespielt sind. Bewusst
ein eigener Knopf: der Abruf braucht eine Serververbindung, und das Panel soll auch ohne
benutzbar bleiben. Das Abfrageskript kommt mit dem Werkzeugabgleich beim Start des Panels
bzw. mit *Hochladen* auf den Server.

**Nach *Hochladen*, *Paket bauen*, *Auf Depot einspielen* und *Server-Ordner
bereinigen*** — einzeln oder als Teil von *Alles ausführen* — ruft das Panel den Serverstand selbst ab, sobald mindestens ein Produkt
erfolgreich war. Die Liste zeigt danach also schon den neuen Stand. Nach einem Abbruch
unterbleibt das; scheitert nur der Abgleich, steht es im Protokoll, der Lauf davor gilt
trotzdem als gelungen.

Für das Depot gefragt wird `opsi-cli package list` — dieselbe Quelle, aus der auch die
WebGUI ihre Liste zieht. Die Zahlen im Protokoll sagen, wie viele Produkte auf dem Depot und
im Repository auf dem Server gefunden wurden.

Alle Versionen stehen mit Produkt- **und** Paketversion da, so wie opsi sie schreibt:
`8.9.8-2`.

Produktliste und Protokoll teilen sich das Fenster über einen verschiebbaren Balken direkt
über dem *Protokoll*. Wird das Fenster größer (etwa im Vollbild), wächst die Produktliste;
das Protokoll behält seine Höhe, bis du den Balken ziehst.

| Spalte | Stand |
|---|---|
| *URL* | woher *Von URL laden* die Datei holt und ob die Adresse veralten kann: ✓ ↻ ! ‼ ✗ – . Die Zeichen stehen in *Download-Adressen, die nicht veralten* in Abschnitt 4 und als Mouse-Over an Überschrift und Zelle. Gehört wie der Hersteller nicht zur Kette unten |
| *Version Hersteller* | was beim Hersteller aktuell ist, zuletzt abgefragt von *Versionen prüfen*. Gehört nicht zur Kette unten — siehe *Veraltete Pakete finden* in Abschnitt 4 |
| ⇔ *(Zeichen)* | Hersteller gegen lokal; verglichen wird nur die Produktversion |
| *Version lokal* | deine `product.toml`; die Paketversion aus `[package] version` |
| ⇔ *(Zeichen)* | lokal gegen Server |
| *Version Server* | was per *Hochladen* im Repository auf dem Server liegt — **nicht** das Depot |
| ⇔ *(Zeichen)* | Server gegen Depot |
| *Version Depot* | was auf dem Depot eingespielt ist — das, was die Clients bekommen |
| ⇔ *(Zeichen)* | **Server** gegen dist/ — nicht Depot gegen dist/, siehe unten |
| *Version dist/* | das **neueste** Paket in `dist/` (bzw. `[local] dist_dir`) |

Eine Version durchläuft die drei Stände von links nach rechts: lokal → *Hochladen* → Server →
*Paket bauen* und *Auf Depot einspielen* → Depot. Links soll also nie älter sein als rechts.
Die schmale Spalte zwischen zwei Ständen zeigt, wie der linke zum rechten steht:

| Zeichen | Bedeutung | Als Nächstes |
|---|---|---|
| grüner ✓ | gleich | nichts |
| oranges ⯈ | links neuer — rechts steht noch aus | zwischen lokal und Server *Hochladen*, zwischen Server und Depot *Paket bauen* und *Auf Depot einspielen* |
| oranges ⛭ | nur zwischen lokal und Server: gleich hochgeladen, aber auf dem Server **noch nicht gebaut** (kein passendes Paket unter `build/<id>/`) | *Paket bauen* |
| rotes ⯇ | links **älter** als rechts — ungewöhnlich, etwa von einem anderen Rechner hochgeladen | nachsehen |
| rotes ✗ | rechts gar nicht vorhanden (`-`) | wie bei ⯈ |
| `?` | nicht vergleichbar, eine Version ist nicht lesbar | Protokoll von *Serverstand abrufen* |

Verglichen werden Produkt- **und** Paketversion. Beispiel: lokal `4.18.26080.3-3`, Server
`4.18.26080.3-3`, Depot `4.18.26080.3-1` ergibt ✓ zwischen lokal und Server und ⯈ zwischen
Server und Depot — hochgeladen, aber noch nicht eingespielt. Ein Klick auf die schmale
Überschrift sortiert nach Zustand, das Fehlende zuerst.

*Version dist/* hängt nicht in dieser Kette, sondern neben dem Depot: beide entstehen aus dem
Stand auf dem Server. Die schmale Spalte davor vergleicht deshalb **Server gegen dist/**,
obwohl sie neben dem Depot steht — gelesen wie oben mit dem Server als linkem Stand. ✓ heißt:
das abgeholte Paket entspricht dem Server. ⯈ heißt: auf dem Server steht Neueres —
*Paket bauen* und *Paket abholen* stehen aus. *Paket bauen* allein holt nichts nach `dist/`.
Ohne *Serverstand abrufen* bleibt die schmale Spalte leer.

Beim Überfahren eines Zeichens mit der Maus erklärt ein Hinweis, was es an dieser Stelle
bedeutet. Farbig ist nur das Zeichen, nicht die Zeile. Die Zeile färbt sich nur bei
Problemen mit den lokalen Quellen: dunkelrot, wenn die Installerdatei fehlt, braun bei veralteter `probe.json`.

Außerdem:

| Anzeige | Bedeutung |
|---|---|
| Version Server = `-` | lokal vorhanden, aber noch nie hochgeladen |
| Version Depot = `-` | noch nie eingespielt — davor das rote ✗ |
| *Installer* bei einem Treiberpaket | die Größe des ganzen Ordners `files/`, nicht die der `.inf` |
| *Von URL laden* ausgegraut | keines der gewählten Produkte hat eine Download-Adresse (Spalte *URL*: –). Bei gemischter Auswahl bleibt der Knopf bedienbar, Produkte ohne Adresse werden übersprungen |
| Zeile mit Typ *nur Server*, grau | auf dem Server vorhanden, in diesem Repository nicht — typischerweise von einem anderen Rechner veröffentlicht oder ein Überbleibsel |

> **Nicht wundern:** Produkte, die es lokal *und* auf dem Server gibt, bekommen **keine**
> zusätzliche Zeile. Ihr Serverstand erscheint in den Spalten *Version Server* und *Version
> Depot* der vorhandenen Zeile. Eigene Zeilen bekommen nur die, die es ausschließlich auf dem Server
> gibt. Wenn nach dem Abruf nur zwei neue Zeilen auftauchen, heißt das also nicht, dass
> nur zwei Produkte gefunden wurden.

Für eine Zeile mit *nur Server* fehlen die Quellen, also `product.toml`, Installerdatei und
`probe.json`. *Von URL laden*, *Analysieren*, *Hochladen* und *Paket bauen* sind deshalb
ausgegraut, sobald ausschließlich solche Zeilen ausgewählt sind. Bei gemischter Auswahl
bleiben sie bedienbar — die Server-Zeilen werden dann übersprungen, statt die anderen
Produkte zu blockieren.

**Zum Datum:** Wann ein Produkt zuletzt eingespielt wurde, steht im Protokoll von
*Serverstand abrufen*, nicht in der Liste. opsis Datenmodell kennt zu einem Produkt auf einem
Depot keinen Zeitstempel (nur `productId`, `productType`, `productVersion`,
`packageVersion`, `depotId`, `locked`). Angegeben ist deshalb das Änderungsdatum des
Produktverzeichnisses auf dem Depot. Es ändert sich auch, wenn dort jemand von Hand etwas
anfasst.

**Fremde Produkte fehlen in der Liste.** Gefiltert wird nach dem Präfix aus
`framework.toml`, also zeigt die Liste nur, was aus diesem Framework stammt. Pakete von uib
— etwa `opsi-win-driver-update` für Treiber, siehe
[docs/treiber-updates.md](docs/treiber-updates.md) — liegen auf demselben Depot, tauchen
hier aber nicht auf. Für sie ist configed zuständig.

---

## 9. Ein Produkt vom Server entfernen

*Server → Produkt auf dem Server löschen …* — bewusst im Menü und nicht in der
Knopfleiste. Es ist das Einzige im Panel, das etwas unwiederbringlich entfernt.

Betroffen ist **nur der Server**. Auf deinem Rechner bleibt alles liegen; das Verzeichnis
unter `products/` löschst du dort selbst, wenn du es nicht mehr brauchst.

Der Ablauf hat zwei Gänge. Zuerst sieht das Panel nach, was auf dem Server liegt, und legt
es dir vor — mit Pfaden und Größen:

| | |
|---|---|
| Quelle auf dem Server | `<remote>/products/<id>/` |
| Bauverzeichnis | `<remote>/build/<id>/` |
| Paketdateien | `<remote>/dist/<präfix><id>_*` |
| auf dem Depot | `/var/lib/opsi/depot/<präfix><id>/` |

Depot und Serverdateien sind einzeln abwählbar. Der Unterschied ist wichtiger, als er
aussieht: die Serverdateien holst du mit *Hochladen* und *Paket bauen* jederzeit zurück —
**den Depot-Eintrag nicht.**

### Warum das Panel sich manchmal weigert

Vor dem Löschen wird gezählt, wie viele Clients das Produkt installiert haben. Sind es
welche, bleibt *Löschen* gesperrt.

Der Grund ist kein Formalismus. `opsi-package-manager -r` nimmt das Produkt vom Depot,
lässt aber die Datensätze der Clients stehen. Danach melden diese Rechner das Produkt
weiterhin als installiert — aber du kannst es nicht mehr auf `uninstall` setzen, denn das
Produkt gibt es nicht mehr. Die Software bleibt liegen, und opsi hat kein Mittel mehr, sie
zu entfernen.

Der saubere Weg ist deshalb: erst auf allen Clients `uninstall` setzen, durchlaufen
lassen, dann löschen. Willst du es trotzdem, gibt es ein Häkchen dafür — es heißt „Das
ist mir bewusst".

Dieselbe Sperre greift, wenn sich die Zahl **nicht ermitteln** ließ, etwa weil der
opsi-Dienst nicht erreichbar ist. „Konnte nicht nachsehen" ist nicht dasselbe wie „niemand
hat es", und nur die zweite Aussage erlaubt bedenkenloses Löschen.

Nur die Serverdateien zu entfernen ist von dieser Sperre nicht betroffen — dort steht
nichts auf dem Spiel, was sich nicht wiederherstellen ließe.

### Was mit den Datensätzen geschieht

Sie bleiben. Es wird `opsi-package-manager -v -r` benutzt, **nicht** `--purge`. (`-v`
schreibt die Meldungen als Log; ohne `-v` oder `-q` bräuchte `opsi-package-manager` ein
Terminal.) Damit weiß opsi weiterhin, welcher Rechner das Produkt einmal bekommen hat — das
ist nachvollziehbar und später noch zu gebrauchen. Wer die Datenbank wirklich leerräumen will, tut das von
Hand auf dem Server.

### Abgrenzung zu *Server-Ordner bereinigen*

*Bereinigen* entfernt nur `build/` und `dist/` und lässt `products/` sowie das Depot in
Ruhe. Es ist zum Platzschaffen da, nicht zum Aufräumen — und braucht deshalb keine
Rückfrage.

---

## 10. Wenn etwas schiefgeht

| Symptom | Ursache | Wo nachschauen |
|---|---|---|
| `probe.json passt nicht zur vorliegenden Installerdatei` | neue Datei abgelegt, `probe.py` vergessen | *Analysieren* drücken |
| `Es fehlt .../probe.json` | Produkt wurde noch nie analysiert | *Analysieren* drücken |
| `WARNUNG: source.type ist 'x', erkannt wurde 'y'` | Hersteller hat den Installertyp gewechselt | `source.type` in `product.toml` |
| Installertyp wird gar nicht erkannt | manche Installer tragen keine bekannte Signatur | mit 7-Zip hineinsehen, siehe 3.4 |
| `Die Datei ist kein Installer, sondern ein ZIP-Archiv mit Entpacker` | der Hersteller liefert ein Archiv, das nur auspackt | auspacken; der Befund nennt, was drinsteckt. Bei einer `.inf`: Typ `treiberpaket`, siehe [docs/treiberpakete.md](docs/treiberpakete.md) |
| `Die Katalogdatei des Treiberpakets fehlt` | nur die `.inf` liegt in `files/` | den ganzen Ordner der `.inf` nach `files/` legen |
| *Von URL laden* ist ausgegraut | keines der gewählten Produkte hat eine Download-Adresse | Spalte *URL*; `[source] url` oder *Produkt → Download-Adresse einrichten …* |
| `WARNUNG: Beim Hersteller gibt es …, lokal liegt …` vor dem Laden | feste Adresse mit Versionsnummer, der Hersteller ist weiter — geladen wird wieder die alte Datei | *Produkt → Download-Adresse einrichten …* oder `[source] url` anpassen |
| `Im Archiv passen … Dateien auf …` oder `Im Archiv passt keine Datei auf …` | die Adresse liefert ein ZIP-Archiv, und darin liegt nicht genau eine Datei mit der Endung von `source.installer`. Die bisherige Installerdatei bleibt stehen | die Meldung nennt die Dateien im Archiv; `[source] urlUnpack` auf einen Ausdruck setzen, der nur auf die gewünschte passt |
| `Die Download-Adresse liess sich nicht ermitteln` | `urlRegex` passt nicht mehr — der Hersteller hat Seite oder Dateinamen geändert | *Produkt → Download-Adresse einrichten …* → *Seite holen*; oder `python bin\win\versioncheck.py --download <id>` |
| Spalte ⇔ zeigt ⯈, obwohl gerade geladen wurde | `[source] version` steht von Hand fest und bewegt sich nicht mit | *Analysieren*: das Feld *Version* ist mit der Herstellerversion vorbelegt, siehe 3.4 |
| `Unbekannter source.type` | Tippfehler | erlaubte Werte stehen in der Meldung |
| `Bei source.type = "generic" muss [install] command gesetzt sein` | Typ nachträglich auf `generic` gestellt, Aufruf fehlt | *Analysieren* — das Feld *Installationsbefehl* erscheint, sobald der Typ `generic` ist |
| `install.addLocal nennt Features, die es in dieser Datei nicht gibt` | Hersteller hat Features umbenannt oder entfernt | die vorhandenen Namen stehen in der Meldung; `install.addLocal` in `product.toml` anpassen |
| `[install] tasks nennt Aufgaben, die es in dieser Datei nicht gibt` | dasselbe für die Aufgaben eines Inno-Setups | die vorhandenen Namen stehen in der Meldung |
| Inno-Setup bleibt am Client hängen oder fragt nach | Meldung aus dem `[Code]`-Teil des Setups, oder das Update lief in einen noch arbeitenden Deinstaller | `<produkt>.installer.log`; beim Update `install.overinstall = true` |
| `Die aus der Datei gelesene Version ist nicht verwendbar` | selbstentpackender Installer, meldet die Version der Huelle | `source.version` setzen, siehe 3.4 |
| `Es ist kein Weg angegeben, die Installation zu erkennen` | weder `displayName` noch `versionCommand` noch `exePath` | einen davon setzen, siehe 3.3 |
| Produkt wird nach dem ersten Mal immer uebersprungen | Paketversion passt nicht zur `DisplayVersion` auf dem Client | Log nennt den richtigen Wert fuer `source.version` |
| SSH-Fehler sofort, ohne Passwortfrage | Public Key nicht auf dem Server | Menü *Server* → *Public Key anzeigen* |
| Jeder Schritt dauert ~15 s, funktioniert aber | Servername loest auf eine unerreichbare IPv6-Adresse auf | `address_family = "ipv4"` in `config.toml`; der Verbindungstest weist darauf hin |
| `rsync: connection unexpectedly closed`, Code 255 | Schluesselrechte: WSL sieht Windows-Dateien als 0777 | wird automatisch behoben (`wsl_key_copy`); sonst `transport = "scp"` |
| Windows-SSH funktioniert, WSL meldet Timeout oder `Destination Host Unreachable` | WSL waehlt bei mehreren lokalen IPs die falsche Quelladresse | Adressen mit `wsl -e ip -j address show` pruefen; passende lokale IP unter `[server] wsl_source_ip` setzen, dann Verbindungstest wiederholen |
| `wsl_source_ip ist in WSL nicht vorhanden` | Adresse ist nicht mehr zugewiesen oder stammt nur aus Windows | Aktuelle WSL-Adresse eintragen oder Option leeren; keine automatische Ersatzadresse |
| `Der vorbereitete WSL-Schluessel fehlt` beim Verbindungstest | Noch keine lesbare WSL-Kopie bei `wsl_key_copy = true` | Vorhandenen WSL-Schluessel bereitstellen oder Archivweg waehlen; der Test selbst kopiert keine Schluessel |
| Archiv-Sync meldet eine bestehende `.ofw-sync-lock` | Ein Archivempfaenger laeuft noch oder wurde hart abgebrochen | Erst laufenden Abgleich und `.ofw-sync-*`-Sicherungen pruefen; nur eine nachweislich verwaiste Sperre entfernen |
| Archiv-Sync meldet `Sicherung behalten:` | Uebernahme und anschliessende Wiederherstellung sind fehlgeschlagen | Angegebenes Verzeichnis erhalten, Ursache beheben und alten Stand aus `previous` wiederherstellen; vorher keinen neuen Sync starten |
| Archiv-Sync lehnt Merkzettel, Symlink oder Dateitypkonflikt ab | Besitznachweis oder sicherer Zielpfad fehlt | Alten Stand pruefen und Konflikt gezielt klaeren; nicht blind den Merkzettel oder unbekannte Dateien loeschen |
| `Service address undefined` beim Publish | opsi-Dienst nicht erreichbar bzw. Benutzer nicht angemeldet | auf dem Server `opsi-package-manager` einmal von Hand pruefen |
| `Auf dem Server gibt es bin/build/... noch nicht` | die Werkzeuge sind noch nicht auf dem Server, etwa weil beim Start des Panels keine Verbindung bestand | Panel neu starten oder einmal *Hochladen* |
| `opsi-build.sh hat keine Ergebniszeile geliefert` | auf dem Server liegt eine andere Fassung des Skripts, oder es ist vorher abgebrochen | Panel neu starten oder einmal *Hochladen*; sonst die Zeilen darüber im Protokoll |
| Client meldet `failed`, Log zeigt „Produkt ist danach nicht auffindbar" | `detect.displayName` passt nicht | Uninstall-Registry auf dem Client |
| Client meldet `failed` mit Exitcode 1603 | Vorversion nicht sauber entfernt, oder Programm lief noch | MSI-Log, siehe unten |
| Treiberpaket: Log zeigt Exitcode 259 und „erfolgreich“ | kein Fehler: kein passendes Gerät angeschlossen, der Treiber liegt im Treiberspeicher bereit | die Zeile „Bedeutung des Exitcodes [259] …“ darunter |
| Treiberpaket: Client meldet `failed` | Katalog fehlt oder ist nicht gültig signiert, oder `pnputil.exe` war nicht erreichbar | `C:\Windows\INF\setupapi.dev.log` am Client; [docs/treiberpakete.md](docs/treiberpakete.md), Abschnitt 6 |
| Client bleibt auf `installed`, obwohl nichts passiert ist | kann nicht vorkommen — das Paket verifiziert nach der Installation | — |

**Welches Log liegt wo:**

| Log | Ort | Inhalt |
|---|---|---|
| opsi-Skript | `c:\opsi.org\log\instlog.txt` (Client) | der komplette Ablauf, Entscheidungen, Fehlergrund |
| Installer | `c:\opsi.org\log\<produkt>.installer.log` (Client) | Rohausgabe von msiexec bzw. dem Setup |
| Windows-Servicing | `c:\windows\logs\cbs\cbs.log` (Client) | nur bei `msu`: warum ein Update nicht angewendet wurde |
| Serverausgabe | Panel-Protokoll, Menü *Datei* → *Protokoll speichern* | Build und Publish |
| Panel selbst | `logs/panel-<zeitpunkt>-<pid>-<kennung>.log`, eine Datei je Sitzung | Ablaufmeldungen im RFC-5424-Format, unabhängig vom Leeren der Anzeige |
| Geplante Aufgabe | `logs/cli-<zeitpunkt>-<pid>-<kennung>.log` | was ein `--cli`-Lauf getan hat |

Bei einem Fehlschlag hängt das Paket die letzten 60 Zeilen des Installer-Logs von selbst
ins opsi-Log. Du musst dich in aller Regel **nicht** auf den Client verbinden.

Für mehr Details: Property `debug_logging` auf `true` setzen und erneut ausführen.

Die Dateien unter `logs/` entstehen von selbst, eine je Sitzung — auch dann, wenn das
Panel ohne Konsolenfenster oder als geplante Aufgabe läuft. Das Format ist Syslog nach
RFC 5424:

```
<133>1 2026-09-19T21:47:00.123+02:00 WS-SHINJI opsi-panel 4712 serverstatus - --- Serverstand abrufen
```

Vorn die Priorität (`<131>` Fehler, `<132>` Warnung, `<133>` Abschnitt, `<134>` normal),
dann Zeitpunkt, Rechner, Anwendung und Prozess-ID, danach die **Aktion** — dieselben
Namen wie bei `--steps`. Zu finden über Menü *Datei* → *Protokollordner öffnen*.

**Sitzungen und Aufbewahrung.** Namen enthalten Mikrosekunden, Prozess-ID und eine
Zufallskennung; die Datei wird exklusiv neu angelegt, nicht an ein vorhandenes Log
angehängt. Je `panel`-/`cli`-Präfix bleiben die jüngsten **30 abgeschlossenen Sitzungen
plus alle aktiven Sitzungen** liegen. Beim Öffnen und Schließen wird aufgeräumt;
unbekannte Dateien werden nicht entfernt. Fehler bei dieser Pflege werden gemeldet.
Die kleine Datei `.ofw-log.lock` koordiniert Anlage und Rotation zwischen Prozessen:
**nicht manuell löschen.** Das Betriebssystem gibt die Sperre auch bei einem
Prozessabbruch frei; die Datei selbst darf liegen bleiben.

**Lesbare Anzeige und Export.** Das Panel zeigt Uhrzeit, Stufe und bekannten
Produkt-/Aktionskontext. Mehrzeilige Meldungen bleiben ausgerichtet; Erfolg,
Warnung und Fehler sind farblich unterscheidbar. Beim Hochscrollen wird das
automatische Nachführen angehalten, auch wenn man nur eine Zeile über dem Ende
steht. Erst ganz unten folgt die Anzeige wieder neuen Meldungen.
*Anzeige leeren* entfernt ausschließlich den sichtbaren Text, nicht die
Sitzungsdatei und nicht einen bestehenden Logfehler.

*Datei* → *Protokoll speichern* öffnet eine Dateiauswahl mit einem eindeutigen
Vorschlag `panel-export-<zeitpunkt>-<pid>-<kennung>.txt`. Exportiert wird der
aktuelle lesbare Anzeigetext, nicht das RFC-5424-Sitzungslog; bereits geleerter
Text ist nur noch in der Sitzungsdatei enthalten. Vorhandene Exportdateien werden
nicht überschrieben. Bei einem Exportfehler erscheint keine Erfolgsmeldung;
gegebenenfalls bleibt eine unvollständige Zieldatei zurück.

**Wenn das Dateilog ausfällt.** Die Sitzung hat einen expliziten Zustand:
aktiv, fehlgeschlagen oder geschlossen. Fehler beim Anlegen, ersten oder späteren
Schreiben/Flushen und Schließen werden mit Ziel und Ursache gemeldet, einmal je
betroffenem Log. Der Hinweis steht im Panel dauerhaft außerhalb des einklappbaren
Logbereichs; beim Schließen werden neu entstandene Fehler noch vor dem
Fensterende angezeigt. CLI-Läufe melden sie auf stderr.
Ein Logfehler allein bricht den Auftrag nicht ab und ändert dessen Ergebniscode
nicht. Die Anzeige läuft weiter, aber die Dateiprotokollierung ist ab dem Fehler
nicht mehr verlässlich. Es gibt weder einen stillen Wiederholungsversuch noch
eine automatisch angelegte Ersatzdatei. Hinweise benutzen nicht erneut den
defekten Dateischreiber. Sichere bei Bedarf die Anzeige über *Protokoll speichern*
an einem anderen beschreibbaren Ort und behebe Rechte- oder Speicherplatzprobleme
vor einer neuen Sitzung.

Die Prozesssperren sind unter nativem Windows und unter Linux/WSL getrennt geprüft.
Gleichzeitiger Zugriff von Windows und WSL auf dasselbe Verzeichnis sowie beliebige
Netzdateisysteme sind damit nicht zertifiziert. `flush()` ist keine
Stromausfallsicherung durch `fsync`; eine Größenobergrenze pro Log wurde nicht ergänzt.

**Mehrzeilige Meldungen.** Was zusammengehört, steht als ein Satz mit Folgezeilen da —
eine Produktliste wiederholt nicht 26-mal denselben Kopf:

```
<134>1 2026-09-19T21:47:00.124+02:00 WS-SHINJI opsi-panel 4712 serverstatus - 26 Produkt(e) auf dem Depot gefunden, 32 im Repository auf dem Server.
  intern_7zip                        26.03.00.0-4     17.09.2026 16:46
  intern_adoptium-jre21              21.0.12.101-4    17.09.2026 16:46
```

RFC 5424 lässt das zu (`MSG-ANY = *OCTET`), regelt die Abgrenzung mehrerer Nachrichten
aber nicht selbst — für eine Datei gibt es dafür ohnehin keine Norm. Die Regel hier
lautet: **ein neuer Satz beginnt mit `<Zahl>1 `, alles andere ist Fortsetzung.** Eine
Folgezeile, die mit `<` anfinge, bekommt deshalb ein Leerzeichen davor. Für einen
Sammler ist das eine Zeile Konfiguration, etwa in rsyslogs `imfile`:

```
startmsg.regex="^<[0-9]{1,3}>1 "
```

Ohne diese Regel liest ein Sammler die Folgezeilen als einzelne, einfache Meldungen —
unschön, aber nichts geht verloren. Wer die Zeilen lieber einzeln vollständig hätte,
muss beim Weiterreichen über TCP eines beachten: mit dem älteren
*non-transparent-framing* (RFC 6587, Abschnitt 3.4.2) beendet ein Zeilenumbruch die
Nachricht. Über TLS (RFC 5425) oder TCP mit *octet counting* ist das kein Thema.

---

## 11. Referenz

### 11.1 product.toml

Die für opsi erzeugte Produktversion darf höchstens 32 Zeichen enthalten,
die Paketversion höchstens 16; erlaubt sind jeweils Buchstaben, Ziffern und
Punkte. Bindestrich und Unterstrich sind in diesen Versionswerten nicht erlaubt.
Build-Metadaten hinter `+` in der Produktversion entfallen weiterhin bei der
Bereinigung. Ungültige Endwerte brechen den Bau ab, ohne den letzten brauchbaren
Build zu ersetzen.

`product.licenseRequired`, `install.overinstall` und `uninstall.possible` erwarten
echte TOML-Wahrheitswerte `true` oder `false`, keine Zeichenketten wie `"false"`.
Äußere Leerzeichen in `source.installer` werden von Review, Download, Analyse und
Bau einheitlich abgelehnt; Leerzeichen innerhalb eines Dateinamens bleiben erlaubt.
Das Review berücksichtigt bei der Erkennung denselben wirksamen `detect.mode`
wie der Generator, einschließlich KB-Erkennung und eigenem Versionsbefehl.

| Feld | Bedeutung |
|---|---|
| `product.id` | opsi-Produkt-ID, muss dem Verzeichnisnamen entsprechen |
| `product.min_os_build` | kleinste Windows-Buildnummer, z. B. `19045`. Leer = keine Prüfung |
| `product.icon` | Bild, das **während der Installation** im opsi-Fenster erscheint. PNG, BMP oder JPG, **160×160** (opsi verlangt das), relativ zum Produktverzeichnis. Leer = keines. Im Fenster auswählbar; größere PNG werden beim Übernehmen verkleinert. Nicht zu verwechseln mit `post.icon_name` — das ist die Desktop-Verknüpfung |
| `package.version` | Paketversion. **Ändert sich die Produktversion** — neue Datei beim *Analysieren* oder geändertes `source.version` im Fenster —, beginnt sie wieder bei **1**; im selben Lauf erhöht der Haken sie dann nicht zusätzlich. Eine im Fenster ausdrücklich eingetragene Paketversion bleibt stehen. Der Haken *Paketversion beim Hochladen erhöhen* im Panel erhöht sie **lokal**, unmittelbar vor dem Hochladen. `opsi-build.sh --bump` direkt auf dem Server ändert dagegen nur die Server-Kopie — das nächste Hochladen aus dem Panel überschreibt sie wieder |
| `source.installer` | Pfad zur Datei, relativ zum Produktverzeichnis. Bei `treiberpaket` die `.inf`, direkt unter `files/`; der ganze Ordner kommt ins Paket |
| `source.type` | siehe die Tabelle unter 11.2 |
| `source.version` | übersteuert die erkannte Version. Leer = aus `probe.json`. Ein eingetragener Wert bewegt sich bei einer neuen Datei nicht mit — *Analysieren* schlägt dann die Herstellerversion vor, siehe 3.4 |
| `source.transform` | optionale `.mst`, wird als `TRANSFORMS=` übergeben |
| `source.url` | feste Download-Adresse für *Von URL laden*. Wurde eine Datei geladen, läuft *Analysieren* danach automatisch. Leer = Datei wird von Hand abgelegt. Wird nicht benutzt, sobald `source.urlRegex` gesetzt ist |
| `source.urlPage` | Seite, auf der die aktuelle Download-Adresse steht. Leer = dieselbe Antwort wie `checkUrl` (keine zusätzliche Anfrage). `{version}` = Herstellerversion aus der Prüfung. Siehe *Download-Adressen, die nicht veralten* in Abschnitt 4 |
| `source.urlRegex` | Ausdruck, dessen Gruppe 1 die Download-Adresse ist. Ist er gesetzt, wird die Adresse bei jedem *Von URL laden* neu abgelesen; scheitert das, bricht der Schritt ab, statt auf `url` auszuweichen |
| `source.urlPick` | `first` (Vorgabe) oder `highest`: bei mehreren Treffern der mit der höchsten Versionsnummer |
| `source.urlUnpack` | nur wenn die Adresse ein ZIP-Archiv liefert: Ausdruck, der auf den Pfad des Installers im Archiv passt. Leer (Vorgabe) = die einzige Datei mit der Endung von `source.installer`. Siehe *Der Installer steckt in einem ZIP-Archiv* |
| `source.checkUrl` | Adresse, die die aktuelle Version des Herstellers als maschinenlesbare Auskunft liefert — **nicht** die Download-Adresse. Füllt die Spalte *Version Hersteller*. Leer = keine Prüfung. Siehe *Veraltete Pakete finden* in Abschnitt 4 |
| `source.checkJson` | Feld in der JSON-Antwort, in Punktschreibweise: `LATEST_FIREFOX_VERSION`, `tag_name`, `assets.0.name`. Eine eckige Klammer wählt aus einer Liste nach Inhalt statt nach Position: `[Product=Stable].Releases[Platform=Windows,Architecture=x64].ProductVersion`. Leer = die ganze Antwort gilt als Text |
| `source.checkXml` | dasselbe für XML, mit Schrägstrichen und **ohne Namensräume**: `entry/properties/Version`. Ein abschließendes `@name` liest ein Attribut, eine eckige Klammer wählt nach Attribut aus: `bundle[id=Editor.x64]/update@version`. Schließt `checkJson` aus. Für YAML gibt es keinen eigenen Schlüssel — dort hilft `checkRegex` auf dem Rohtext |
| `source.checkRegex` | zieht Gruppe 1 aus dem Ergebnis, z. B. `v?([0-9.]+)` für GitHub-Tags mit führendem `v` oder `([0-9.]+)` für `140.16.0esr`. Leer = Wert unverändert |
| `source.checkReplace` | baut den Treffer um, Schreibweise wie bei `re.sub`: `\1` und `\2` stehen für die Klammergruppen von `checkRegex`. Für Fälle, in denen das Störende **mitten** in der Nummer steht. Leer = Gruppe 1 gilt unverändert |
| `detect.displayName` | Suchmuster für die Uninstall-Registry, `*` am Anfang/Ende erlaubt |
| `detect.msiProductCode` | übersteuert den Code aus `probe.json` |
| `detect.exePath` | Rückfallebene, wenn kein Registry-Eintrag existiert |
| `detect.versionCommand` | PowerShell-Zeile, die die installierte Version ausgibt. Für Programme **ohne** Uninstall-Eintrag — Defender-Updates etwa. Wird vor der Registry-Kaskade befragt. Darf nichts der Form `$Name$` enthalten, das läse opsi-script als eigene Variable. Bei `treiberpaket` bringt der Typ den Befehl mit (Nachsehen im Treiberspeicher); ein eigener geht vor |
| `detect.targetBuild` | nur beim Kumulativupdate: Windows-Buildnummer, die das Update hinterlässt, z. B. `26200.9168` |
| `detect.kb` | die Alternative dazu, für jede `.msu`, die den Windows-Build nicht ändert: `KB5120708`. Der Client fragt `Get-WindowsPackage -Online`, ob dieses Paket im Zustand `Installed` oder `Superseded` (durch ein neueres Update ersetzt) steht. Scheitert die Abfrage, wird eingespielt |
| `detect.mode` | übersteuert den Erkennungsweg von Hand: `osbuild`, `kb`, `bios` oder leer. Normalerweise unnötig — er ergibt sich aus `targetBuild` bzw. `kb`, bei `delldup` ist es `bios` (Win32_BIOS gegen `source.version`) |
| `install.msiProperties` | MSI-Eigenschaften, z. B. `ALLUSERS=1`. Nur bei `msi` und `advancedmsi`; beim Bauen fest in den Aufruf. Namen großgeschrieben, sonst verwirft msiexec sie |
| `install.addLocal` | Vorgabe der Property `features`; am Client `ADDLOCAL=…` (MSI) bzw. `/COMPONENTS="…"` (Inno). Leer = Standardumfang des Installers |
| `install.setupType` | nur Inno: Vorgabe der Property `setup_type`, z. B. `"client"`. Fehlt der Eintrag, nimmt das Setup seinen Standardtyp. Features aus `install.addLocal` haben Vorrang. Unbekannte Namen brechen den Bau ab |
| `install.tasks` | nur Inno: Vorgabe der Property `tasks`. **Fehlt** der Eintrag, entscheidet das Setup. `["desktopicon"]` → `/TASKS="desktopicon"`. `[]` → ausdrücklich keine Aufgabe (`/MERGETASKS="!…"` mit allen Aufgaben). Unbekannte Namen brechen den Bau ab |
| `install.args` | am Client unverändert ans Ende des Aufrufs gehängt. Bei jedem Typ mit Installeraufruf außer `generic` — dort ist `command` schon die ganze Zeile. Gilt nur für die Installation; die Deinstallation übersteuert `uninstall.command` |
| `install.environment` | Umgebungsvariablen nur für den Installer, z. B. `environment = { FOO = "bar" }`. Der Installer läuft dann über `cmd.exe`. Nicht bei `msi`, `advancedmsi`, `msu` — Näheres beim Reiter *Installeraufruf* |
| `install.command` | vollständige Kommandozeile bei `type = "generic"` |
| `install.exitCodesOk` | Exitcodes, die als Erfolg gelten. Was der Installertyp selbst als Erfolg kennt, gilt zusätzlich — bei `treiberpaket` die 259 |
| `install.blockingProcesses` | Programme, die vorher nicht laufen dürfen (`.exe` optional) — sie verhindern die **Installation**. Was daraus am Client wird, steht unter *Blockierende Programme* in 11.3 |
| `install.rebootBlockingProcesses` | **Vorgabe** der Property `reboot_blocking_processes`: Programme, bei denen **nie** automatisch neu gestartet wird. Sticht jede `reboot_policy`. In configed je Client änderbar, ohne neu zu bauen. Nicht zu verwechseln mit der Zeile darüber: diese hier verhindert nur den **Neustart**, nicht die Installation |
| `install.minSpaceMB` | geforderter freier Speicher |
| `uninstall.command` | eigene Deinstallation statt der automatisch ermittelten. Bei `treiberpaket` bringt der Typ sie mit (`pnputil /delete-driver`) |
| `uninstall.possible` | `false` für Produkte, bei denen die Aktion *Deinstallieren* nichts ausrichten kann — Windows-Updates, geflashte Firmware, die Defender-Plattform. Sie meldet dann einen Fehlschlag statt stillen Erfolg. Vorbelegt aus dem Installertyp (`msu` und `delldup` sind `false`) |
| `install.overinstall` | `true`, wenn beim Aktualisieren **nicht** erst die Vorversion entfernt werden soll. Vorbelegt aus `uninstall.possible`: was sich nicht entfernen lässt, wird überinstalliert; bei `treiberpaket` ist `true` die Vorgabe. Einzeln setzbar für Produkte wie Edge, die entfernbar sind, deren Installer ein Update aber selbst beherrscht |
| `uninstall.note` | die Begründung, die dabei im Log steht. Ohne sie liest man nur, *dass* es nicht geht |
| `[[dependency]]` | Abhängigkeit von einem anderen Produkt; Felder siehe Abschnitt 5. Beliebig oft |
| `[[payload]]` `from` / `to` | Quell-Unterverzeichnis unter `payload/` und Zielpfad auf dem Client; beliebig oft |
| `post.services` / `post.tasks` | Dienste und geplante Aufgaben, die abgeschaltet werden |
| `post.payload_target` | wohin der Inhalt von `payload/` kopiert wird (Altform, exklusiv zu `[[payload]]`) |
| `post.icon_name` / `icon_target` / `icon_working_dir` | Desktop-Verknüpfung (nicht das Bild im Installationsfenster, das ist `product.icon`) |
| `[[pre.registry]]` | Registry-Einträge **vor** der Installation — gesetzt unmittelbar bevor der Installer läuft (und bevor eine Vorversion entfernt wird). Nur, wenn tatsächlich installiert wird. Felder wie bei `[[post.registry]]` |
| `[[post.registry]]` | Registry-Einträge **nach** der Installation. Felder siehe unten |
| `[[pre.command]]` | PowerShell **vor** der Installation — etwa etwas aus dem Weg räumen. Felder siehe unten |
| `[[post.command]]` | PowerShell **nach** der Installation — etwa das Weggeräumte zurückholen, auf Wunsch auch nach einem Fehlschlag |
| `cleanup.paths` / `cleanup.registry` | Reste, die nach der Deinstallation entfernt werden |
| `[property_defaults]` | ändert den Vorgabewert einer Standard-Property für dieses Produkt |
| `[[property]]` | zusätzliche, produkteigene Property: `type` (`unicode` oder `bool`), `name` (Kleinbuchstaben, Ziffern, `_`), `description`, `default`, `values`, `multivalue`, `editable`, `required` (leer → `failed`, nur `unicode`). `default = ""` heißt: keine Vorgabe |
| `install.property_args` | Argumente mit Werten aus eigenen Properties, z. B. `['SERVER="{property:zabbix_server}"']`. Jeder Eintrag entfällt ganz, wenn eine Property darin leer ist — siehe *Eigene Properties im Installeraufruf* in Abschnitt 3.4 |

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
| `dword` / `qword` | Zahl, dezimal oder `"0x…"` |
| `multistring` | Liste: `["A", "B"]` — ohne `\|` in den Einträgen |
| `binary` | zweistellige Hexzahlen mit Leerzeichen: `"00 01 0F"` |

* **Beim Deinstallieren** nimmt das Paket jeden Wert mit `uninstall = "remove"` wieder heraus — nur den
  Wert, nie den ganzen Schlüssel, denn dort können Werte anderer Pakete stehen. Beim Aktualisieren
  geschieht das nicht. Teilen sich zwei Pakete einen Wert (etwa Firefox und Firefox ESR dieselbe
  Richtlinie), bekommt ihn das Paket, das ihn behalten soll, mit `uninstall = "keep"`.
* **Geprüft wird beim Bauen und beim Analysieren:** unbekannte Felder, vertippte Typen, Zahlen außerhalb
  des Bereichs, doppelte Anführungszeichen in Name oder Wert (opsi-script hat dafür keine
  Schreibweise) und `HKEY_CURRENT_USER` — das wäre die Registry des Kontos SYSTEM, unter dem opsi-script
  läuft; Benutzereinstellungen gehören als Richtlinie nach `HKEY_LOCAL_MACHINE\SOFTWARE\Policies`.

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

* **Wann:** Beide laufen nur, wenn tatsächlich installiert wird. `[[pre.command]]` direkt vor dem
  Installer (nach `[[pre.registry]]`, vor dem Entfernen einer Vorversion), `[[post.command]]` nach
  der Nachbereitung. Mit `when = "always"` läuft ein Nachher-Befehl **auch nach einem Fehlschlag** —
  für alles, was ein Vorher-Befehl weggeräumt hat. Die Befehle laufen in der Reihenfolge der Datei.
* **Fehler:** Ein Befehl gilt als gescheitert bei einem Exitcode ungleich 0. Vorangestellt ist
  `$ErrorActionPreference = "Stop"` — ein fehlschlagendes Cmdlet bricht den Befehl ab (Exitcode 1).
  Mit `on_error = "fail"` wird das Paket `failed`; vor der Installation laufen danach keine weiteren
  Befehle, und es wird nicht installiert. Mit `"warn"` steht eine Warnung im Log, und es geht weiter.
* **Exitcodes externer Programme** wertet PowerShell nicht von selbst als Fehler. Wo es darauf
  ankommt, ausdrücklich weitergeben: `robocopy … ; if ($LASTEXITCODE -ge 8) { exit $LASTEXITCODE }`
  (bei robocopy heißen 1 bis 7 „erfolgreich").
* **Ausgabe:** Was der Befehl ausgibt, steht Zeile für Zeile im opsi-Log.
* **Schreibweise:** `run` am besten in `'''…'''` — darin bleiben Backslashes, wie sie sind. In
  `"""…"""` wäre `\` ein Escape-Zeichen, und jeder Pfad müsste `\\` schreiben.
* **Kontext:** Der Befehl läuft als SYSTEM in 64-Bit-PowerShell. `$env:USERPROFILE` ist das Profil
  von SYSTEM, nicht das eines Benutzers.
* **Grenzen:** `run` höchstens 10 000 Zeichen — die Windows-Kommandozeile ist begrenzt. `name` ohne
  Anführungszeichen. Im Befehl selbst ist alles erlaubt, auch `"`, `'` und `$` — er wird kodiert
  übergeben und nie als opsi-script gelesen.

### 11.2 Installertypen

| `source.type` | Wofür |
|---|---|
| `msi` | Windows Installer, `msiexec /i … /qn` |
| `advancedmsi` | Advanced Installer als EXE-Hülle um eine MSI |
| `inno` | Inno Setup. Komponenten und Aufgaben liest *Analysieren* aus dem Setup (ab 6.0) |
| `nsis` | Nullsoft Install System |
| `installshield` | InstallShield, MSI-basiert (`/s /w /v"/qn"`) |
| `installshield-pftw` | PackageForTheWeb-Entpacker um eine InstallShield-Installation. Kennt `/v` nicht — Schalter fürs innere Setup stehen hinter `/a` |
| `selfextract` | EXE, die von sich aus still durchläuft und keine Schalter nimmt (Defender-Updater etwa) |
| `generic` | beliebiger Aufruf, `install.command` ist Pflicht |
| `files` | kein Installer, rollt nur `payload/` aus — siehe Abschnitt 5 |
| `msu` | Windows-Update, siehe [docs/windows-updates.md](docs/windows-updates.md) und Abschnitt 7 |
| `delldup` | Dell Update Package (BIOS/Firmware). Zweistufig: bereitstellen, neu starten nach `reboot_policy`, dann `Win32_BIOS` gegen `source.version` prüfen. `source.version` ist Pflicht. Siehe [docs/dell-bios.md](docs/dell-bios.md) |
| `treiberpaket` | **Treiberpaket (.inf-Dateien).** Der ganze Ordner `files/` samt Unterordnern kommt ins Paket; eingespielt wird mit `pnputil /add-driver … /install`, am Setup des Herstellers vorbei. Erkannt und entfernt wird über den Treiberspeicher von Windows. Siehe [docs/treiberpakete.md](docs/treiberpakete.md) |

Im Bestätigungsfenster steht dieselbe Liste als Mouse-Over am Feld *Installertyp*.

Einen neuen Typ aufzunehmen ist ein Eintrag in `INSTALLER_TYPES` in
`bin/build/generate.py` — die Einzelheiten stehen im [README](README.md).

### 11.3 Properties in jedem Paket

Diese sind in allen Produkten vorhanden und pro Client oder Gruppe einstellbar.

| Property | Vorgabe | Wirkung |
|---|---|---|
| `existing_install` | `version_check` | `version_check`: gleiche/neuere Version wird übersprungen, ältere entfernt und neu installiert · `force`: immer entfernen und neu installieren (auch Downgrade) · `keep`: vorhandene Installation nie anfassen |
| `features` | Vorgabe aus dem Paket | Auswahl der Programmfunktionen; die möglichen Werte stammen aus dem Installer |
| `desktop_icon` | `false` | Desktop-Verknüpfung für alle Benutzer |
| `disable_autoupdate` | `true` | Hersteller-Updater abschalten |
| `kill_running_processes` | `false` | blockierende Programme beenden statt abzubrechen — siehe unten |
| `kill_wait_seconds` | `120` | Frist, bevor hart beendet wird: `0`, `60`, `120`, `300` oder `600` |
| `reboot_blocking_processes` | aus dem Paket | Programme, bei denen **nie** automatisch neu gestartet wird. Vorgabe aus `install.rebootBlockingProcesses`, hier je Client änderbar |
| `reboot_policy` | `suppress` | `suppress` · `allow` · `strict` |
| `debug_logging` | `false` | ausführliches Protokoll |
| `copy_to_local` | `false` | Installerdateien erst lokal kopieren, dann von dort installieren |

**Blockierende Programme.** Läuft beim Start eines der Programme aus
`install.blockingProcesses`, hängt alles Weitere an `kill_running_processes`:

| | Was am Client passiert |
|---|---|
| `false` (Vorgabe) | Das Paket bricht ab und nennt alle Programme, die im Weg sind. Es wird nichts beendet und nichts installiert |
| `true`, jemand ist angemeldet | Der Benutzer wird gewarnt (siehe unten). Schließt er die Programme, geht es sofort weiter; sonst wird nach `kill_wait_seconds` beendet, was noch läuft |
| `true`, niemand angemeldet | Es wird sofort beendet — ohne Frist, denn es gibt nichts zu speichern |

Beendet wird mit `Stop-Process -Force`, also **hart**: Der Prozess bekommt kein
`WM_CLOSE` und fragt deshalb nicht nach dem Speichern. Die Frist ist genau dafür da — in
dieser Zeit kann der Benutzer selbst speichern und das Programm schließen. Ein sanftes
Schließen ist technisch nicht möglich: opsi-script läuft als `SYSTEM` in Session 0 und
kommt an die Fenster der Benutzersitzung nicht heran.

**Die Warnung geht auf zwei Wegen hinaus**, weil keiner allein verlässlich ankommt:

* als **Statuszeile im opsi-script-Fenster** — dort, wo sonst „Installiere … “ steht und wo
  auch `product.icon` erscheint. Ob der Benutzer dieses Fenster sieht, entscheidet in
  `opsiclientd.conf` die Event-Option `action_processor_desktop`: bei `current` liegt es auf
  seinem Desktop, bei `winlogon` auf dem Anmelde-Desktop und damit außer Sicht;
* als **Popup in seiner Sitzung** über `msg.exe`, unabhängig vom Desktop. Auf Windows Home
  gibt es `msg.exe` nicht — dann bleibt es stillschweigend bei der Statuszeile.

Beides ist nur ein Hinweis, keine Rückfrage: Es gibt nichts zu bestätigen, und das Paket
wartet auf keine Eingabe. Ein wartender Dialog hinge auf dem falschen Desktop für immer.

**Die Frist ist eine Obergrenze, keine feste Wartezeit.** Sobald der letzte blockierende
Prozess weg ist, geht es weiter — wer sein Dokument nach zehn Sekunden speichert und das
Programm schließt, hält die Installation nicht zwei Minuten auf. Das Popup bleibt
gegebenenfalls noch stehen, bis es von selbst verschwindet oder weggeklickt wird.

Danach wird nachgesehen, ob wirklich alles beendet ist. Läuft noch etwas, meldet das Paket
`failed` mit den Namen — statt den Installer in einen nichtssagenden Exitcode laufen zu
lassen.

Nur bei Inno-Setups kommen, soweit das Setup sie kennt, zwei weitere hinzu:

| Property | Vorgabe | Wirkung |
|---|---|---|
| `setup_type` | aus `install.setupType`, sonst `installer_default` | Setup-Typ, z. B. `full` oder `client`. Ist `features` gesetzt, gilt deren Auswahl |
| `tasks` | aus `install.tasks`, sonst `installer_default` | Mehrfachauswahl der Aufgaben. `installer_default`: wie das Setup es vorsieht · einzelne Aufgaben: genau diese · nichts gewählt: keine |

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

Fragt beim Hersteller nach und schreibt `check.json` — ohne Angabe für alle Produkte mit
`checkUrl`.

```bash
python bin\win\downloadurl.py notepadplusplus
```

Zeigt, was *Von URL laden* täte, ohne zu laden und ohne etwas zu schreiben: die Seite, die
Treffer von `urlRegex`, den gewählten, die fertige Adresse und deren Kopfzeilen (Ziel,
Dateiname, Typ, Größe). Der Weg, einen Ausdruck zu prüfen.

```bash
python bin\win\versioncheck.py --suche firefox
```

Sucht im Evergreen-Katalog nach einer Prüfadresse.

```bash
python bin\win\newproduct.py brother-pt-9700pc-driver --file D:\treiber\bsp970v.inf
```

Legt ein Produkt an — hier ein Treiberpaket; der ganze Ordner der `.inf` wird übernommen.
Mit `--url <adresse>` statt `--file` wird die Datei geladen.

```bash
python bin\win\msuimport.py --list
```

```bash
python bin\win\msuimport.py --produkt win11-25h2-cumulative D:\updates\lcu.msu
```

Für ein KB-basiertes Update ohne Ziel-Buildnummer:

```bash
python bin\win\msuimport.py --produkt win11-dotnet --version 2026.10.15 --kb KB5120708 D:\updates\dotnet.msu
```

Die erste Datei ist das ausdrücklich gewählte Ziel, weitere Dateien sind
Checkpoint-Updates. Abgeleitete Produktangaben stammen nur von dieser Zieldatei,
nicht ersatzweise von einem Checkpoint. Fehlende Angaben müssen ausdrücklich
übergeben werden. `--kb` ohne `--build` wählt KB-Erkennung statt einer abgeleiteten
Buildnummer; ohne ausdrückliche Vorgabe wird die KB aus den Zielmetadaten übernommen.

```bash
python bin\win\opsi_panel.py --cli --products 7zip --all-steps --publish
```

```bash
./bin/build/opsi-build.sh 7zip putty --publish
```

Direkt auf dem Server. `--bump` gibt es dort auch, es erhöht aber nur die Kopie auf dem
Server — das nächste Hochladen aus dem Panel überschreibt sie wieder. Die letzte Zeile
(`OFW-ERGEBNIS erfolgreich=… fehlgeschlagen=…`) ist für das Panel bestimmt.
Panel und Shell verwenden dieselbe geprüfte Paketversionslogik. Auch eine
ganzzahlige Zeichenkette wie `version = "4"` wird unterstützt und als Zahl `5`
zurückgeschrieben. Fehlt eine ganzzahlige Paketversion oder kann die Schreibweise
nicht sicher geändert werden, meldet `--bump` das Produkt als fehlgeschlagen und
startet dafür keinen Build. Kommentare, CRLF und ein fehlender abschließender
Zeilenumbruch bleiben erhalten; Beispieltext mit `[package]` wird nicht geändert.

```bash
python -m unittest discover -s tests
```
