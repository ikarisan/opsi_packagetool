# Download-Adressen der Hersteller

Notiz zu der Frage, wie `[source] url` so gewählt wird, dass *Von URL laden* auch beim
nächsten Release des Herstellers noch funktioniert. Die Datei hält fest, was gemessen
wurde, damit die Untersuchung nicht zweimal gemacht werden muss.

Stand: 30. September 2026. Die Tabellen der Untersuchung sind an diesem Tag gemessen; die
Bewertung der Werkzeuge (BeautifulSoup, Selenium, winget) stammt aus der ersten Fassung und
gilt unverändert. Der Abschnitt *Stand der Produkte in diesem Repository* ist am
03.11.2026 neu erhoben.

> **Umgesetzt am 30.09.2026.** Die Adresse lässt sich jetzt **ablesen statt eintragen**:
> `urlPage`, `urlRegex` und `urlPick` in `[source]` (siehe docs/pakete-erstellen.md, *Download-Adressen,
> die nicht veralten*). Ein regulärer Ausdruck liest sie bei jedem *Von URL laden* aus der
> Antwort der GitHub-API, einer Downloadseite oder einer Verzeichnisliste — ohne HTML-Parser,
> ohne Abhängigkeit. Anlass war Notepad++: geprüft 8.9.8.1, geladen still 8.9.8. Die Spalte
> **URL** im Panel zeigt je Produkt, ob die Adresse veralten kann; Ausprobieren geht unter
> *Produkt → Download-Adresse einrichten …* oder mit `downloadurl.py <id>`.
> Seit dem 06.10.2026 steht das alles in einem eigenen Modul, `bin/win/downloadurl.py`
> (siehe *Der Umbau vom 06.10.2026* am Ende).
> Die Abschnitte bis *Empfehlung* sind die Untersuchung, die dahin geführt hat.

---

## Die Ausgangsfrage

Viele Hersteller verstecken die eigentliche Datei hinter einer Downloadseite. Naheliegender
Gedanke: solche Seiten nach `.msi`- und `.exe`-Links durchsuchen und die Treffer zur Auswahl
anbieten.

**Gemessen an einem konkreten Fall — und die Idee fällt durch.**

`https://chromeenterprise.google/intl/de_de/download/` liefert 632 KB HTML. Darin:

| gesucht | gefunden |
|---|---|
| direkte `.msi`/`.exe`-Links | 0 |
| `dl.google.com` | kommt nicht vor |
| die Zeichenkette `.msi` | kommt nicht vor |

Die Seite baut die Links per JavaScript. Zum Auslesen bräuchte man eine Browser-Engine.

Selbst bei Seiten mit Links im HTML bliebe das Problem, den Installer von Handbuch,
32-Bit-Fassung und Beta zu unterscheiden — und jede Layoutänderung des Herstellers bricht
die Auswertung. Dauerhafte Pflege für ein unzuverlässiges Ergebnis.

---

## Die gefährlichste Sorte: die Endung lügt

`https://de.libreoffice.org/donate/dl/win-x86_64/26.8.0/de/LibreOffice_26.8.0_Win_x86-64.msi`

Endet auf `.msi`, antwortet aber mit `text/html`. Eine Spendenseite, die den Download erst
im Browser auslöst. Das ist heimtückischer als eine Seite ohne Endung, weil die Adresse
völlig richtig aussieht — auch für ein Programm.

Deshalb prüft `ofwhttp.download()`, was ankommt, **bevor** die bisherige Datei ersetzt wird
(`payload_problem()`): den `Content-Type` (`text/html`) und seit 12.11.2026 auch die ersten
Bytes. Eine `.exe` beginnt mit `MZ`, eine `.msi` mit der Kennung eines OLE-Verbunddokuments,
ein ZIP mit `PK`; Text (`<`, `{`, `[` am Anfang) ist nie ein Installer. Der Inhaltstyp
allein genügt nicht — eine Sperrseite des Proxys oder eine Fehlerseite mit Status 200 kommt
auch als `application/octet-stream`. Geprüft wird für `.msi`, `.exe`, `.msu` und `.zip`;
ohne diese Prüfung läge eine HTML-Seite als Installer im Paket und erst `probe.py` würde
später unverständlich scheitern.

Die richtige Adresse für dieselbe Datei — 375 MB, `application/octet-stream`, Weiterleitung
auf einen Spiegelserver:

```
https://download.documentfoundation.org/libreoffice/stable/26.8.0/win/x86_64/LibreOffice_26.8.0_Win_x86-64.msi
```

Eine versionslose Variante gibt es dort nicht: `stable/latest/` antwortet mit 404 — erneut
geprüft am 21.09.2026, zweimal, mit demselben Ergebnis. LibreOffice bleibt Klasse 3; das
Produkt `libreoffice` hat deshalb bis heute keine Adresse.

---

## Drei Klassen von Herstellern

### 1. Stabile, versionslose Adresse vorhanden

Nichts zu bauen — die Adresse muss man nur kennen. Was die eingetragenen Adressen am
21.09.2026 tatsächlich lieferten, ohne die Dateien zu laden (`ofwhttp.probe_download()`
öffnet die Antwort und liest nur die Kopfzeilen; für `vcredist` stellvertretend x64):

| Produkt | geliefert | Typ | Größe |
|---|---|---|---|
| `google-chrome-enterprise` | `googlechromestandaloneenterprise64.msi` | `application/x-msi` | 160 MB |
| `adoptium-jre21` | `OpenJDK21U-jre_x64_windows_hotspot_21.0.12.1_1.msi` | `application/octet-stream` | 33 MB |
| `firefox` | `Firefox Setup 156.0.msi` | `application/x-msi` | 89 MB |
| `firefox-esr` | `Firefox Setup 140.16.0esr.msi` | `application/x-msi` | 70 MB |
| `visualstudio-code` | `VSCodeSetup-x64-1.138.0.exe` | `application/octet-stream` | 225 MB |
| `vcredist-14-x64` | `VC_redist.x64.exe` | `application/octet-stream` | 18 MB |
| `win11-ms-edge-enterprise` | `MicrosoftEdgeEnterpriseX64.msi` | `application/octet-stream` | 204 MB |
| `win11-webview2-runtime` | `MicrosoftEdgeWebView2RuntimeInstallerX64.exe` | `application/octet-stream` | 203 MB |
| `win11-defender-signatures` | `mpam-fe.exe` | `application/octet-stream` | 206 MB |
| `usb-network-gate-11` | `usb_network_gate.exe` | `application/x-msdownload` | 9,3 MB |

Drei Beobachtungen dazu:

* **Die Firefox-Adresse sieht wie eine Weiterleitungsseite aus, ist aber die gute Sorte.**
  Sie löst selbsttätig auf die jeweils aktuelle Ausgabe auf. Im Repository steht inzwischen
  die MSI-Fassung (`…-msi-latest-ssl` statt `…-latest-ssl`); die alte lieferte
  ein `application/x-msdos-program`, also den EXE-Installer.
* **Microsofts `fwlink`-Nummern gehören zur selben Klasse.** Eine Nummer, unbefristet, und
  am Ende der Weiterleitung der richtige Dateiname. Man muss nur wissen, welche.
* **Der Dateiname darf die Version tragen** — solange die *Adresse* sie nicht trägt. Bei
  Firefox und VS Code ist genau das der Fall. `fetch.py` legt die Datei ohnehin unter dem
  Namen aus `[source] installer` ab.

> **Falle bei Adoptium:** `binary/latest/…` liefert ein **ZIP**, nur `installer/latest/…`
> die MSI. Beide antworten mit `200` und `application/octet-stream`.

> **Falle bei VS Code:** `code.visualstudio.com/sha/download?…` antwortete beim ersten
> Versuch mit **HTTP 500**, beim zweiten mit `200` und der Datei. Genau dafür steht
> `RETRIES = 2` in `ofwhttp` — eine einzelne Messung sagt hier nichts.

Wer Software für Unternehmen ausliefert, bietet so etwas fast immer an — genau weil
Verteilwerkzeuge es brauchen. Vor allem anderen sollte man danach suchen. **Zuletzt so
gefunden:** PuTTY, siehe die Produkttabelle unten.

### 2. GitHub-Releases

Keine stabile Datei-Adresse, aber eine strukturierte Schnittstelle:

```
https://api.github.com/repos/<owner>/<repo>/releases/latest
```

Liefert JSON mit `tag_name` und der Liste der Assets samt Download-Adressen. Fünf Produkte
im Repository kommen von dort: `7zip`, `git-scm`, `greenshot`, `keepassxc` und
`notepadplusplus`.

Die Umleitung `github.com/<owner>/<repo>/releases/latest/download/<datei>` hilft **nicht**:
Sie verlangt den Dateinamen, und der trägt bei allen fünf die Version — `7z2603-x64.msi`,
`npp.8.9.8.Installer.x64.msi`, `KeePassXC-2.7.12-Win64.msi`. Der Name muss also aus der
Antwort kommen.

**Denkbare Erweiterung** (nicht umgesetzt): eine Adresse der Form

```toml
url = "github:notepad-plus-plus/notepad-plus-plus:*.Installer.x64.msi"
```

die `fetch.py` beim Laden über die API auflöst.

Zwei Punkte dafür:

* Das Dateimuster **muss** konfigurierbar sein. Notepad++ nennt seine Datei
  `npp.8.9.8.Installer.x64.msi`, KeePassXC dagegen `KeePassXC-2.7.12-Win64.msi` — ein
  fest verdrahteter Filter auf `x64` findet Letzteres nicht.
* Die GitHub-API erlaubt ohne Anmeldung 60 Anfragen pro Stunde und IP. Für diesen Zweck
  reichlich, aber erwähnenswert: Die Versionsprüfung fragt dieselbe Schnittstelle bereits
  fünfmal je Durchlauf. (Seit 08.10.2026 lässt sich unter `[github] token` in
  `conf/config.toml` ein Token hinterlegen; es geht nur an `api.github.com`.)

### 3. Weder noch

Bleibt Handarbeit: Adresse beim Aktualisieren mitpflegen oder die Datei von Hand in
`files/` ablegen und nur *Analysieren* ausführen. Zehn der 32 Produkte stehen so da. Die
Gründe reichen von „Downloadseite mit JavaScript" (FileZilla, PDF-XChange) über
„modellgebundene Adresse" (Dell-BIOS, siehe [dell-bios-updates.md](dell-bios-updates.md)) bis „kommt aus
dem Update-Katalog" (die MSU-Pakete, siehe [windows-11-updates.md](windows-11-updates.md)).

---

## Was die Versionsprüfung beiträgt

Seit der ersten Fassung dieser Notiz weiß das Werkzeug, **welche** Version aktuell ist:
`check.json` neben `probe.json`, gefüllt aus `checkUrl`. Damit liegt der Gedanke nahe, die
Adresse aus der geprüften Version zusammenzusetzen — ein `{version}` in `[source] url`.

**Gemessen an den elf Adressen, die eine Version enthalten, trägt das bei vier.**

| Produkt | geprüfte Version | in der Adresse steht | einsetzbar? |
|---|---|---|---|
| `greenshot` | `1.3.315` | `v1.3.315/Greenshot-INSTALLER-1.3.315-RELEASE.exe` | ja |
| `keepassxc` | `2.7.12` | `2.7.12/KeePassXC-2.7.12-Win64.msi` | ja |
| `notepadplusplus` | `8.9.8` | `v8.9.8/npp.8.9.8.Installer.x64.msi` | ja |
| `zabbix-agent2` | `7.4.14` | `stable/7.4/7.4.14/…` | ja, wenn `7.4` aus der Nummer abgeleitet wird |
| `7zip` | `26.03` | `26.03/7z2603-x64.msi` | nein — der Dateiname schreibt `2603` |
| `git-scm` | `2.55.0.5` | `v2.55.0.windows.5/Git-2.55.0.5-64-bit.exe` | nein — zwei Schreibweisen in einer Adresse |
| `python3-13`, `python3-14` | `3.14.7150` | `3.14.7/python-3.14.7-amd64.exe` | nein — `checkReplace` hat `150` angehängt |
| `tortoise-git` | `2.19.1` | `tgit/2.19.0.0/TortoiseGit-2.19.1.0-64bit.msi` | nein — Pfad und Datei nennen verschiedene Nummern |

Die Fälle, die nicht gehen, sind genau die, für die es `checkRegex` und `checkReplace`
gibt: Die geprüfte Version ist bereits eine **umgeformte**. Sie zurückzuverwandeln hieße,
zu jeder Regel ihre Umkehrung zu pflegen — und die Umkehrung von `\1.\2.\g<3>150` ist
nicht eindeutig.

**Der interessantere Befund liegt daneben.** Bei den fünf GitHub-Produkten steht die
gesuchte Adresse bereits in der Antwort, die die Prüfung ohnehin holt: Die Releases-API
liefert `assets[].browser_download_url` gleich mit, `versioncheck.py` nimmt daraus nur
`tag_name` und wirft den Rest weg. Wer die Erweiterung aus Klasse 2 baut, baut sie also
nicht neben der Prüfung, sondern in ihr — ohne eine einzige zusätzliche Anfrage.

---

## Werkzeugfrage: BeautifulSoup, Selenium, winget

### BeautifulSoup — nein

Ein HTML-Parser. Er zerlegt HTML sauberer als ein regulärer Ausdruck, löst hier aber ein
Problem, das wir nicht haben.

Bei `chromeenterprise.google` fände BeautifulSoup exakt dasselbe wie ein Regex: **null
Links**. Nicht wegen schlechter Auswertung, sondern weil die Links im HTML nicht vorkommen.
Und wo Links im HTML stehen, genügt ein Regex auf `href="…msi"`.

Dazu käme die **erste Fremdabhängigkeit** in einem Projekt, das bewusst nur die
Standardbibliothek benutzt — deshalb braucht der opsi-Server kein Zusatzpaket und die
Windows-Seite kein `pip install`.

### Selenium — technisch ja, praktisch nein

Steuert einen echten Browser und käme mit JavaScript-Seiten zurecht. Dagegen spricht:

* Braucht einen installierten Browser **plus** versionsgleichen Treiber. Man hätte ein
  Werkzeug, das selbst gepflegt werden muss — in einer Anwendung, deren Zweck das Pflegen
  von Software ist.
* Sekunden pro Seite statt Millisekunden.
* Cookie- und Einwilligungsbanner blockieren die Automatisierung auf vielen Seiten.
* Die Kernfrage bliebe offen: **welcher** der gefundenen Links ist der Installer und nicht
  Handbuch, 32-Bit-Fassung oder Beta?

Sehr viel Maschinerie, um das Einfügen einer Adresse zu sparen.

### winget-Manifeste — die interessante Alternative

Statt Seiten zu lesen, die für Menschen gemacht sind, Daten nehmen, die für Maschinen
gemacht sind. Microsofts `winget-pkgs` enthält gepflegte Manifeste für tausende Produkte.
Für LibreOffice geprüft:

```yaml
InstallerType: msi
- Architecture: x64
  InstallerUrl: https://download.documentfoundation.org/libreoffice/stable/26.8.0/win/x86_64/LibreOffice_…
  InstallerSha256: 4AA6C6E1895F4055104EFFCB556BD3362D20C6AD707C149543304F395EF9DB95
```

Genau die gesuchte Adresse, je Architektur getrennt. Kein Scraping, keine
Layoutabhängigkeit.

**Der Haken, der ehrlich benannt gehört:** Manifeste sind YAML, und die Standardbibliothek
kann kein YAML. Um eine Abhängigkeit zu vermeiden, spräche man also für eine Quelle, die
eine andere bräuchte. Der Unterschied: diese YAML-Struktur ist flach und regelmäßig, ein
gezielter Leser dafür ist vertretbar — bei HTML wäre dasselbe fahrlässig. Aber es bleibt
ein Abwägen.

Weitere Einschränkungen:

* Die Version steckt im Verzeichnispfad — zwei API-Aufrufe und eine versionsbewusste
  Sortierung nötig (`26.10.0` ist neuer als `26.8.0.3`, alphabetisch aber kleiner).
* Die Manifeste hinken dem Hersteller um Tage hinterher.

**Nachtrag:** Für die *Versionsfrage* ist dieses Abwägen inzwischen entschieden, und zwar
gegen YAML. Die Prüfung schöpft aus Evergreen, GitHub und Chocolatey, dazu aus
`endoflife.date` und den Auskünften der Hersteller selbst — deren Antworten sind JSON oder
XML, beides kann die Standardbibliothek. Nur Zabbix wird über eine YAML-Datei geprüft, und
dort genügt ein verankerter `checkRegex` auf dem Rohtext. Für die *Adressfrage* bliebe
winget trotzdem die beste Quelle; das Abwägen oben gilt unverändert.

---

## Empfehlung — und was daraus wurde

Die erste Fassung riet: vorerst nichts bauen, und wenn doch, dann (1) stabile Adressen
eintragen, (2) die GitHub-Assets aus der Antwort der Versionsprüfung nehmen, (3) winget.
Gebaut wurde am 30.09.2026 eine Verallgemeinerung von (2): **ein Ausdruck über eine
Antwort**, der für GitHub-JSON, Downloadseiten und Verzeichnislisten gleich funktioniert.
Den Ausschlag gab, dass das Veralten nicht nur Arbeit machte, sondern **still** blieb —
*Von URL laden* lud fehlerfrei die alte Datei.

Weiter gilt: stabile Adressen zuerst (PuTTY ist inzwischen umgestellt), Selenium in keinem
Fall, und kein `{version}` in `url` — die Tabelle oben zeigt, warum. `{version}` gibt es
nur in `urlPage`, also im Ort der **Seite**, nicht der Datei: bei einer Verzeichnisliste wie
`…/stable/7.4/{version}/` stimmt die geprüfte Version mit dem Verzeichnisnamen überein, und
den Dateinamen liest danach der Ausdruck ab. winget bleibt Reserve für Hersteller, deren
Seiten sich nicht lesen lassen.

---

## Stand der Produkte in diesem Repository

38 Produkte, Stand 03.11.2026 (am 30.09.2026 waren es 32). Dieselbe Einteilung zeigt die
Spalte **URL** im Panel; erhoben mit derselben Funktion (`panel_status.product_status()`).

### Versionslose Adresse eingetragen — bleibt gültig (✓)

| Produkt | Adresse |
|---|---|
| `adoptium-jre21` | `api.adoptium.net/v3/installer/latest/21/ga/windows/x64/jre/hotspot/normal/eclipse` |
| `firefox` | `download.mozilla.org/?product=firefox-msi-latest-ssl&os=win64&lang=de` |
| `firefox-esr` | `download.mozilla.org/?product=firefox-esr-msi-latest-ssl&os=win64&lang=de` |
| `google-chrome-enterprise` | `dl.google.com/dl/chrome/install/googlechromestandaloneenterprise64.msi` |
| `usb-network-gate-11` | `cdn.electronic.us/products/usb-over-ethernet/windows/download/usb_network_gate.exe` |
| `vcredist-14-x64`, `vcredist-14-x86` | `aka.ms/vc14/vc_redist.x64.exe` bzw. `…x86.exe` |
| `visualstudio-code` | `code.visualstudio.com/sha/download?build=stable&os=win32-x64` |
| `win11-defender-signatures` | `go.microsoft.com/fwlink/?LinkID=121721&arch=x64` |
| `win11-ms-edge-enterprise` | `go.microsoft.com/fwlink/?LinkID=2093437` (eingetragen mit `http://`) |
| `win11-webview2-runtime` | `go.microsoft.com/fwlink/?linkid=2124701` |
| `putty` | `the.earth.li/~sgtatham/putty/latest/w64/putty-64bit-installer.msi` — seit 30.09.2026, vorher mit `0.85` im Namen |
| `sizer4` | `www.brianapps.net/sizer4/sizer4_dev673.msi` — **Vorsicht:** `673` ist die Buildnummer. Das Panel erkennt nur Versionen mit Punkt und zeigt deshalb ✓; mit dem nächsten Build veraltet die Adresse trotzdem |

### Adresse wird abgelesen — bleibt gültig (↻)

Alle am 03.11.2026 live aufgelöst: Seite geholt und Ausdruck ausgewertet (kein Download).

| Produkt | urlPage | trifft am 03.11.2026 |
|---|---|---|
| `7zip`, `git-scm`, `greenshot`, `keepassxc`, `notepadplusplus`, `xca` | leer — die GitHub-API aus `checkUrl` | u. a. `7z2605-x64.msi`, `Git-2.56.0.4-64-bit.exe`, `KeePassXC-2.8.0-x64.msi`, `xca-2.9.0-win64.msi` |
| `python3-13` | leer — die Windows-Downloadseite aus `checkUrl`, `urlPick = "highest"` | `python-3.13.17-amd64.exe` (aus 18 Treffern) |
| `python3-14` | `python.org/downloads/windows/`, `urlPick = "highest"` | `python-3.14.10-amd64.exe` (aus 11 Treffern) |
| `tortoise-git` | `tortoisegit.org/download/` | `TortoiseGit-2.19.1.0-64bit.msi` — Links dort ohne Anführungszeichen und ohne Schema (`href=//download…`) |
| `zabbix-agent2` | `cdn.zabbix.com/…/stable/7.4/{version}/` | `zabbix_agent2-7.4.16-windows-amd64-openssl.msi` — **am 12.11.2026 gebrochen**, siehe unten |
| `libreoffice` | `download.documentfoundation.org/libreoffice/stable/{version}/win/x86_64/` | `LibreOffice_26.8.1_Win_x86-64.msi` — **am 12.11.2026 gebrochen**, siehe unten |

Bei python.org fiel am 30.09.2026 ein Fehler im Werkzeug auf: der Server liefert gzip, auch
wenn die Anfrage das nicht anbietet, und `ofwhttp.get_text()` packte es nicht aus. Behoben.

`python3-13` fragt seit 03.11.2026 die Windows-Downloadseite statt endoflife.date: 3.13
bekommt nur noch Sicherheitskorrekturen, und die erscheinen ohne Windows-Installer. Die
Prüfung meldete 3.13.18, geladen wurde aber immer wieder 3.13.17. Dieselbe Umstellung steht
für `python3-14` an, sobald 3.14 diese Phase erreicht.

### Adresse enthält die Version — bricht beim nächsten Release (!)

| Produkt | Adresse | Anmerkung |
|---|---|---|
| `inkscape` | `inkscape.org/gallery/item/59504/inkscape-1.4.4_2026-05-05_…` | Galerie-Eintrag je Release; Prüfung über Chocolatey |
| `paint.net` | `github.com/paintdotnet/release/releases/download/v5.1.12/…` | GitHub-Release mit ZIP (siehe *Der Installer im ZIP-Archiv*); ließe sich mit *Download-Adresse einrichten …* ablesen |
| `pdfxchange-v11` | `www.pdf-xchange.com/downloads/EditorV11.x64.msi?version=11.1.0.0` | Version im Abfrageteil; Prüfung über Chocolatey |
| `zabbix-agent2-lts-7` | `cdn.zabbix.com/zabbix/binaries/stable/7.0/7.0.31/…` | ohne `checkUrl`, also ohne `{version}`. Mit einer Versionsprüfung für die 7.0-Linie ginge es wie bei `zabbix-agent2` |

### Ohne Adresse — Datei von Hand in `files/` (–)

`acrobat-reader`, `brother-pt-9700pc-driver`, `brother-ptouch-editor5`,
`brother-ptouch-editor6`, `dell-latitude5501-bios`, `filezilla`, `win11-25h2-cumulative`,
`win11-defender-platform`, `win11-dotnet-framework-4`.

Dazu `notepadplusplus-extensions`: `source.type = "files"` — das Paket rollt eigene Dateien
aus und braucht gar keine Adresse.

Dass hier keine Adresse steht, heißt nicht, dass die Version unbekannt bliebe: FileZilla
wird über Chocolatey geprüft (die Downloadseite erzeugt ihre Links per JavaScript, und die
Links sind zeitlich begrenzt signiert). Ohne Prüfung bleiben die Fälle, in denen es nichts
Maschinenlesbares gibt — das Dell-BIOS, die Defender-Plattform, Acrobat Reader, die
Brother-Programme und der Brother-Treiber — und die MSU-Pakete, die statt einer Version das
Erscheinungsdatum tragen.

---

## Der Installer im ZIP-Archiv

Ergänzt am 06.10.2026, Anlass paint.net: Alle Dateien des GitHub-Releases sind
ZIP-Archive, die MSI (`paint.net.5.1.12.winmsi.x64.msi`) steckt in
`paint.net.5.1.12.winmsi.x64.zip`. Die Adresse ist damit Klasse 2 wie jede andere
GitHub-Adresse — nur liefert sie nicht die Datei, die ins Paket gehört.

*Von URL laden* und `newproduct.py` packen deshalb aus (`archive.py`): aus einem blanken
ZIP die einzige Datei mit der Endung von `[source] installer`. Geraten wird nicht — bei
mehreren Kandidaten bricht der Schritt ab, nennt sie und lässt die bisherige Datei
stehen; dann wählt `[source] urlUnpack`. Geladen wird zuerst neben das Ziel
(`files/~<name>`), damit ein unbrauchbares Archiv den vorhandenen Installer nicht
überschreibt. Als Name beim Hersteller wird der Name der Datei **im Archiv**
festgehalten, denn daraus liest `probe.py` notfalls die Version.

Nicht angefasst wird eine EXE mit vorangestelltem Entpacker (Brother, „WinZip
Self-Extractor“): die beginnt mit `MZ`, nicht mit `PK`, und kann ebenso gut ein richtiger
Installer sein. Details in docs/pakete-erstellen.md, *Der Installer steckt in einem ZIP-Archiv*.

---

## Was das Werkzeug heute schon kann

`newproduct.py` löst drei Formen von Adressen auf:

1. endet auf `.msi`/`.exe` → direkt verwendet (die Endung allein ist aber kein Beweis,
   siehe oben — deshalb prüft der Download zusätzlich den Content-Type). Endet sie auf
   `.zip`, steckt der Installer in einem Archiv und wird ausgepackt (siehe unten)
2. Downloadseite mit eingebetteter Adresse (`adoptium.net/de/download?link=…`) → der
   Parameter wird ausgewertet
3. kein Hinweis im Pfad (`api.adoptium.net/v3/installer/latest/…`) → der Server wird
   gefragt, er nennt den Namen im `Content-Disposition`-Kopf

Für den dritten Fall gibt es `ofwhttp.probe_download()`: Zieladresse und Dateiname, ohne
die Datei zu laden. Die Messungen in dieser Notiz sind damit gemacht — ein Durchgang über
alle versionslosen Adressen kostet keine zehn Sekunden und kein Byte Nutzlast.

Und `ofwhttp.download()` bricht ab, wenn statt der Datei eine Webseite oder Text kommt
(Inhaltstyp und erste Bytes, siehe oben) — sonst würde eine Landeseite klaglos als
Installer gespeichert und erst `probe.py` später unverständlich scheitern.

Wie der Hersteller seine Datei genannt hat, hält `fetch.py` in `probe.json` unter
`vendor_filename` fest.

Seit 30.09.2026 dazu, heute in `bin/win/downloadurl.py`: `resolve()` liest die Adresse ab,
`evaluate()` wertet einen Ausdruck ohne Netz aus (davon lebt das Ausprobieren im Dialog),
`candidates()` nennt alle Dateien einer Seite, `ofwhttp.probe_details()` nennt zur
gefundenen Adresse Typ und Größe, und `downloadurl.py <id>` zeigt alles zusammen auf der
Kommandozeile.

---

## Der Umbau vom 06.10.2026

Anlass waren zwei Stolpersteine beim Einrichten (xca, paint.net). Der zweite zeigte, dass
nicht eine Meldung falsch war, sondern der Aufbau:

| Schwäche | vorher | jetzt |
|---|---|---|
| Die Seite hing versteckt an der Prüfadresse | leere `urlPage` hieß stillschweigend „Antwort von `checkUrl`“. Ohne Prüfadresse endete *Seite holen* in „weder urlPage noch checkUrl“ — obwohl der Dialog den Ausdruck schon vorgeschlagen hatte | `downloadurl.effective_page()` ist die eine Stelle, die das weiß. Der Dialog zeigt unter dem Feld, welche Seite gilt, schlägt sie bei GitHub mit vor und nimmt eine Regel ohne Seite nicht an |
| Derselbe Ablauf stand viermal im Code | `resolve_download()`, `check()`, `download_report()` und der Dialog bestimmten jeweils selbst Seite, `{version}` und Abruf | `downloadurl.resolve()` — einmal. `fetch_page()` und `evaluate()` sind seine beiden Hälften, weil der Dialog die Seite einmal holt und den Ausdruck danach beim Tippen auswertet |
| Regeln ohne Prüfadresse prüfte niemand | `check()` gab ohne `checkUrl` `None` zurück; die Spalte *URL* zeigte dauerhaft ↻ „noch nicht ermittelt“ | `check()` prüft auch eine Regel mit eigener Seite; *Versionen prüfen* nimmt solche Produkte mit und nennt die Adresse im Protokoll |
| Download-Logik in `versioncheck.py` | 1300 Zeilen: Versionsprüfung, Download-Adresse, drei Kataloge, Kommandozeile | `downloadurl.py` (Regel, Ablauf, Vorschläge, Auskunft), `archive.py` (ZIP), `versioncheck.py` wieder nur Version und Kataloge |
| Einrichten in zwei Fenstern | erst *Prüfadresse suchen*, dann *Download-Adresse einrichten* — in dieser Reihenfolge, sonst fehlte die Seite | bei GitHub ein Fenster: Seite und Ausdruck vorbelegt, mit Haken wird die Seite auch die Versionsprüfung |
| Entscheidungen des Dialogs nur im Fenster | nicht prüfbar, ohne ein Fenster zu öffnen | `prefill()`, `page_hint()`, `plan()` in `panel_downloadurl.py` sind Funktionen ohne Tk und haben Tests |

Nicht geändert hat sich das Format: `urlPage`, `urlRegex`, `urlPick` (und `urlUnpack`)
bedeuten dasselbe wie vorher, alle vorhandenen Regeln lösen unverändert auf.
`versioncheck.py --download <id>` gibt es weiter; es reicht an `downloadurl.py` durch.

Bewusst **nicht** gebaut: eine zweite, „einfache“ Schreibweise für GitHub (Repository und
Dateimuster statt Ausdruck). Sie wäre für GitHub bequemer, aber ein zweiter Weg zum selben
Ziel — zwei Formate, zwei Fehlerquellen, und für alle anderen Hersteller bliebe der
Ausdruck ohnehin. Stattdessen nimmt der Dialog dem Benutzer das Schreiben des Ausdrucks ab.
Seit 03.11.2026 auch dann, wenn die richtige Datei nicht vorn steht oder der Hersteller
sein Namensschema geändert hat (KeePassXC 2.8.0: `…-Win64.msi` wurde `…-x64.msi`): Die
Liste *Dateien auf der Seite* zeigt alle Dateien der geholten Seite, ein Doppelklick bildet
aus der gewählten den Ausdruck. Gespeichert wird weiterhin ein Ausdruck, keine Position.

### Nach dem Review (06.10.2026)

Ein Code-Review mit GitHub Copilot hat danach gehärtet, und die Änderungen wurden ihrerseits
durchgesehen und nachgebessert:

- **Ausdrücke mit Zeitgrenze.** `urlRegex` und `urlUnpack` schreibt der Benutzer, und sie
  laufen über fremden Text. Ein unglücklicher Ausdruck (`(a+)+$`) kann praktisch endlos
  rechnen, und `re` kennt keine Zeitgrenze. `regexworker.py` wertet deshalb in einem eigenen
  Prozess aus und beendet ihn nach zehn Sekunden — nur Standardbibliothek. Die Grenze
  schließt den Prozessstart ein und ist bewusst großzügig: ein harmloser Ausdruck soll auch
  auf einem Rechner unter Last nicht als „zu aufwendig“ scheitern. Gemessen kostet eine
  Auswertung 0,06 s (kleine Antwort) bis 0,2 s (8 MB).
- **Der Dialog friert nicht mehr ein.** Abruf, Auswertung und Kopfzeilenprüfung laufen im
  Hintergrund; währenddessen sind die Knöpfe gesperrt. Ein Ergebnis, das nicht mehr zum
  Stand der Felder passt, wird verworfen. Wird das Fenster während des Probelaufs nach
  *Übernehmen* geschlossen, landet dessen Ergebnis trotzdem in Protokoll und Liste.
- **Veraltet wird an der Adresse gemessen**, nicht mehr an der lokalen Datei
  (`panel_status.url_behind()`): Wer die neue Datei von Hand abgelegt hat, bekam sonst kein
  ‼, obwohl *Von URL laden* die alte zurückgeholt hätte. Stehen in der Adresse mehrere
  Punktzahlen (`…/stable/7.4/7.4.15/…`), gilt sie nur als veraltet, wenn der Hersteller
  weiter ist als jede davon.
- **Leere und beschädigte ZIP-Archive** lassen den bisherigen Installer stehen.
- **Downloads haben Grenzen** (8 GiB, eine Stunde, einstellbar unter `[download]`), und eine
  Weiterleitung von `https://` auf `http://` wird abgelehnt. Gegen den Bestand geprüft:
  keine der hinterlegten Adressen leitet so weiter.
- **Der Vorschlag für GitHub-Tags** (`checkRegex`) kürzt nichts mehr still: Was er nicht
  ganz versteht, meldet er als „passt nicht“.

## Nachmessung vom 12.11.2026

Alle elf Regeln live aufgelöst (`python bin\win\downloadurl.py <id>`, kein Download). Neun
lösen auf, zwei nicht — beide aus demselben Grund: **`{version}` kommt aus einer Quelle, die
nicht zum Download passt.**

| Produkt | Prüfung meldet | beim Hersteller liegt | Folge |
|---|---|---|---|
| `zabbix-agent2` | 8.0.0 — `publiccode.yml` des Zweigs `master` | `stable/7.4/` bis 7.4.16, 8.0 in einem eigenen Verzeichnis | `stable/7.4/8.0.0/` → 404 |
| `libreoffice` | 26.8.1 — endoflife.date, Stand 02.10.2026 | `stable/` mit 25.8.7, 26.2.7, 26.8.2, 26.8.3 | `stable/26.8.1/…` → 404, die Fassung ist dort schon entfernt |

Die verlässliche Quelle wäre in beiden Fällen die Verzeichnisliste des Herstellers selbst.
Dort steht die neueste Fassung aber weder vorn noch hinten: `stable/7.4/` listet
`7.4.0, 7.4.1, 7.4.10, …, 7.4.16, 7.4.2, …, 7.4.9` (nach Zeichen sortiert). `checkRegex`
nahm nur den ersten Treffer. Deshalb gibt es seit 12.11.2026 **`checkPick = "highest"`**
nach dem Vorbild von `urlPick`: unter allen Treffern gilt der mit der höchsten
Versionsnummer, verglichen nach `checkReplace`. Beide Produkte fragen jetzt die
Verzeichnisliste und lösen wieder auf (gemessen, nur Kopfzeilen):

| Produkt | `checkUrl` | `checkRegex` | Ergebnis |
|---|---|---|---|
| `zabbix-agent2` | `cdn.zabbix.com/zabbix/binaries/stable/7.4/` | `href="(7\.4\.\d+)/"` | 7.4.16 → `zabbix_agent2-7.4.16-windows-amd64-openssl.msi`, 17,6 MB |
| `libreoffice` | `download.documentfoundation.org/libreoffice/stable/` | `href="(\d+\.\d+\.\d+)/"` | 26.8.3 → `LibreOffice_26.8.3_Win_x86-64.msi`, 358,9 MB |

Bei Zabbix bleibt der Zweig 7.4 fest - in der Prüfadresse wie in `urlPage`. Der Wechsel
auf 8.0 ist damit eine bewusste Entscheidung und passiert nicht von selbst.

Dabei behoben (alles in `ofwhttp.py`, `downloadurl.py`, `fetch.py`, `probe.py`):

- **`urlPick = "highest"` misst am Dateinamen.** Bisher zählte die erste Punktzahl im ganzen
  Treffer — bei `https://10.0.0.1/v1.0/app-12.3.exe` also die Adresse des Rechners. Ohne
  Punktzahl zählte nur die erste Zahl: `7z2501-x64.exe` und `7z2600-x64.exe` waren beide
  „7“, und gewählt wurde still der erste Treffer. Jetzt: erste Punktzahl des Dateinamens,
  danach alle Zahlen darin.
- **Der Name aus `Content-Disposition`** wird auch in der Form `filename*=UTF-8''…`
  aufgelöst (RFC 5987, prozentkodiert). `Firefox%20Setup%20156.0.msi` blieb sonst stehen,
  und die Version darin fiel durch.
- **Adressen mit Leerzeichen oder Umlauten** (`href="Firefox Setup 1.0.exe"`) werden
  prozentkodiert, JSON-Schreibweisen wie `\u0026` aufgelöst. `urllib` lehnte sie roh ab.
- **Inhaltsprüfung vor dem Ersetzen**, siehe „Die Endung lügt“.
- **„Stopp“ bricht einen laufenden Download ab.** Bisher wurde nur zwischen zwei Schritten
  geprüft; ein Kumulativupdate lief zu Ende.
- **Wiederholt wird nur, was sich geben kann** (408, 425, 429, 5xx). Ein 406 oder 451 wurde
  bisher zweimal mit je fünf Sekunden Pause wiederholt.
- **`http://` wird beim Laden gemeldet.** Geladen wird trotzdem. Betroffen ist im Bestand
  `win11-ms-edge-enterprise` (`http://go.microsoft.com/fwlink/…`); dieselbe Adresse
  antwortet auch über `https://` (gemessen: 205,4 MB, `MicrosoftEdgeEnterpriseX64.msi`).
- **Kein Versionsvorschlag aus einer abgelösten Adresse.** Mit `urlRegex` gilt
  `[source] url` nicht mehr; `probe.py` schlug daraus trotzdem die alte Versionsnummer vor.
- **`check.json` gilt nur für die Prüfadresse, die gefragt wurde.** Wird `checkUrl`
  geändert oder entfernt, zeigt die Liste die alte Version und den alten Fehler nicht
  weiter an (`panel_status.current_check()`). Anlass: `zabbix-agent2-lts-7` zeigte seit
  19.09.2026 den Fehler einer längst entfernten Prüfadresse.
- **Die 404-Meldung** nennt nicht mehr nur `[source] url`; sie kommt genauso für `urlPage`
  und `checkUrl`.

## Der Download als Beleg (14.11.2026)

Anlass: Bei einer Nachmessung an vier Produkten waren zwei Chocolatey-Werte veraltet
(FileZilla 3.71.1 gegen 3.72.0 beim Hersteller, PDF-XChange 11.1.1 gegen 11.1.2.0). Beide
Hersteller nennen die aktuelle Version statisch im HTML; bei PDF-XChange wählt
`?version=` den Build, der `key=` in der bisherigen Adresse ist nicht nötig (ohne ihn und
mit unbekannter Version gibt es 404). FileZilla verschlüsselt dagegen den ganzen Seiteninhalt
samt Download-Link im Browser (AES, Schlüssel im Seitentext) - das ist Scraper-Abwehr, und
dort bleibt nur der Weg von Hand; die Version lässt sich aus dem Meta-Tag lesen.

Was daraufhin gebaut wurde (alles ohne Code je Produkt, nur Daten in `[source]`):

- **Adressvorlage.** `[source] url` mit `{version}` gilt als Regel (`downloadurl.is_template()`);
  die Version kommt aus der Prüfung, eine Seite wird nicht gelesen.
- **Kopfprobe in `check()`** (`downloadurl.fingerprint()`): nur Kopfzeilen, danach stehen
  `download_probe` (Name, Größe) und - bei 404, 410 oder einer Webseite statt einer Datei -
  `download_error` in `check.json`. Eine Version ohne Download ist damit ein Fehler. Eine
  Störung (Zeitüberschreitung, 403) ist kein Befund und löscht die letzte Probe nicht.
  Geprüft wird auch eine feste Adresse; ein Produkt mit fester Adresse und ohne `checkUrl` ist
  deshalb jetzt „prüfbar“.
- **Hinkende Quelle** (`panel_status.source_lag()`, Zeichen ≠ in der Spalte *URL*): Name mit
  höherer Version als die Quelle, oder andere Datei als lokal bei gleicher Version. Ein
  gewöhnliches Update unterdrückt den Hinweis, weil die Spalte *Version Hersteller* es zeigt.
- **`urlPick = "highest"` bei Gleichstand:** die Endfassung vor der Vorabfassung
  (`inkscape-1.4.4` vor `inkscape-1.4.4rc`). Vorher entschied die Reihenfolge auf der Seite.

Lauf gegen alle Produkte (im Speicher simuliert, nichts geschrieben): ein Treffer, nämlich
`win11-defender-signatures` (Datei beim Hersteller 210,0 MB, lokal 208,5 MB - die
Signaturen ändern sich täglich, die Adresse nennt keine Version). Bei `vcredist`,
`webview2`, `edge`, `chrome`, `firefox` und `vscode` weicht die Herstellerdatei ebenfalls ab,
dort zeigt aber „Version Hersteller“ das anstehende Update schon.

Die vier Produkte, an denen das gemessen wurde, sind umgestellt (Commit `9d34780`, reine
Änderungen in `product.toml`, Herstellerseiten statt Chocolatey):

- `filezilla`: Version aus der Downloadseite des Herstellers. Der Download bleibt Handarbeit,
  weil die Seite ihren Inhalt samt Link im Browser entschlüsselt.
- `pdfxchange-v11`: Version von der Downloadseite, Adresse als Vorlage mit `{version}` in
  `[source] url` - ohne `key=`, eine unbekannte Version ergibt 404.
- `inkscape`: Version aus dem Titel von `/release/`, Adresse über `urlPage`, `urlRegex` und
  `urlPick = "highest"` (die Endfassung gewinnt gegen eine Vorabfassung).
- `tortoise-git`: Version und Adresse von der Downloadseite, `urlPage` leer.

Was nicht gebaut wurde, mit Grund:

- **Ausweichen auf die höchste Version mit vorhandener Datei.** Wäre eine Rückfallkette über
  mehrere Kandidaten mit je einer Anfrage; der Fehler samt Grund genügt, und die Quelle ist
  dann zu reparieren.
- **ETag und Datum als Teil des Fingerabdrucks.** Nicht jeder Server liefert sie, und ohne
  einen lokal festgehaltenen Wert beim Laden gäbe es nichts zu vergleichen. Eine neu gebaute
  Datei von genau gleicher Größe und gleichem Namen bleibt deshalb unbemerkt.

## Die Prüfregel aus einer bekannten Version ableiten (15.11.2026)

Anlass: Für die Seiten der Hersteller musste bisher jemand den Ausdruck von Hand schreiben, und
bei Seiten, die ihre Angaben per JavaScript nachladen, wusste niemand, wo er suchen soll. Die
Idee: Die Version der Datei im Paket steht in `probe.json` und ist gesichert. Gesucht wird, wo
genau diese Version auf der Seite steht, und daraus entsteht die Regel (`versionsearch.py`).

Was gebaut wurde (ohne Code je Produkt und ohne Abhängigkeit):

- **Sammeln** (`collect()`): die Seite; Rahmen, angemeldete Feeds und Datenadressen der Seite;
  die Skripte; zuletzt die Datenadressen aus den Skripten. Höchstens 24 Abrufe und 90 Sekunden.
  Gewöhnlichen Verweisen wird nicht gefolgt: Gemessen an jetbrains.com und zoom.us waren das die
  Navigationsseiten in zwanzig Sprachen, und das Kontingent war verbraucht, bevor ein Skript
  gelesen war. Ein Wort wie „download“ in der Adresse zählt deshalb nur zusammen mit einer Abfrage
  (`?...`), „api“ nur als Stück des Pfades oder des Rechnernamens.
- **Auswerten** (`analyse()`), getrennt vom Sammeln: ein anderer Sammler, etwa einer, der einen
  Browser fernsteuert, könnte dieselbe Auswertung mit den Antworten füttern, die der Browser
  geholt hat.
- **Bestätigen:** Jeder Vorschlag läuft durch `versioncheck.values_from()` auf der Antwort, die
  auch die tägliche Prüfung bekommt (gleiche Größengrenze, `ofwhttp.MAX_TEXT_BYTES`). Was nicht
  die Beispielversion oder eine neuere liefert, fällt weg.
- **Anker mit Bedeutung:** Ein Ausdruck, der links von der Version nur Gerüst hat (`<strong>`),
  träfe morgen irgendeine fette Zahl. Der Anker wächst deshalb, bis ein Wort darin steht, das
  etwas bedeutet. Das ist auch der Grund, warum die Suche manchmal nichts liefert, wo ein
  kürzerer Ausdruck heute stimmte: laut scheitern ist besser als still das Falsche melden.
- **Listen:** Ein Eintrag wird, wo es geht, an einem Merkmal erkannt (`[Platform=Windows]`) statt
  an seinem Platz. Beides wird angeboten, weil nur der Benutzer weiß, was gemeint ist.
  Verzeichnislisten bekommen `checkPick = "highest"`.
- **Alt neben neu:** Ein Ausdruck, der nur die Zeile der alten Version trifft, wird nicht
  angeboten - er meldete für immer diese. Der Hinweis sagt, dass stattdessen die neueste gelesen
  wird.

Messung (14.11.2026, nur lesend, 25 Produkte mit `checkUrl`, Beispiel = Ergebnis der
bestehenden Regel): bei 23 findet die Suche eine Regel mit genau dieser Version, meist in unter
einer Sekunde. Das Beispiel Edge findet als zweiten Vorschlag exakt die von Hand geschriebene
Regel `[Product=Stable].Releases[Platform=Windows,Architecture=x64].ProductVersion`; die
Verzeichnislisten von Zabbix und LibreOffice werden als Liste erkannt. Die zwei offenen
Produkte sind die Python-Pakete: die Datei schreibt `3.13.17150`, die Seite `3.13.17` - das
lässt sich nicht allgemein ableiten, dort bleibt `checkReplace` Handarbeit.

Was sich bei Seiten mit JavaScript zeigte (zwei Stichproben, keine Statistik):

- **jetbrains.com (PyCharm):** Mit Beispiel 2026.2.1 gab es nur Fehltreffer von einer
  GitHub-Seite. Die Adresse der Daten stand in keinem gelesenen Skript, ein Skript über 4 MB
  wurde nicht gelesen, und die Version steht statisch nur in den übersetzten Seiten, die mit über
  2 MB für die tägliche Prüfung zu groß sind.
- **zoom.us:** Die Seite enthält 63-mal `26.10.70452`; das ist dem Anschein nach die Version der
  Web-Dateien (so heißt der Ordner `static/26.10.70452/`), nicht die des Clients. Eine
  Client-Version wurde dort nicht gesucht, weil keine bekannt war.

Was nicht gebaut wurde, mit Grund:

- **Ein Browser** (`playwright`, Edge mit `--headless`): wäre die Antwort für Seiten, die ihre
  Daten erst im Browser zusammensetzen, ist aber eine Abhängigkeit beziehungsweise ein
  Prozess mit Proxy-Problem. Entscheidung beim Eigentümer des Projekts; `collect()` und
  `analyse()` sind dafür schon getrennt.
- **Hersteller- oder Produktwissen im Code:** Es gibt keine Liste von Seitenbauarten. Was zählt,
  ist allein die Stelle, an der die Version steht.

### Nachtrag: python.org (15.11.2026)

Anlass: Im Dialog war für `python3-13` mit `checkUrl = .../api/v2/downloads/release/` und dem
Beispiel `3.13` der Ausdruck `python\-(\d+)\-(\d+)\-(\d+)` samt `checkPick = highest`
übernommen worden. Er meldete 3.13.9, lokal lag 3.13.17, und "Download-Adresse ermitteln"
scheiterte mit "urlRegex passt auf nichts". Gemessen:

- Die Schnittstelle führt 505 Releases aufsteigend nach Datum. Die Feldauswahl zeigte nur die
  ersten drei (Python 2.0.1 bis 2.2.0); die Vorschläge der Suche zu `3.13` waren `= 3.13.0`
  an Listenpositionen (176 bis 183), die für immer denselben Eintrag gemeldet hätten.
- Der Ausdruck trifft nur `release_notes_url`, bei 185 von 505 Einträgen, und nur in der
  Schreibweise `...#python-3-13-9`. Python 3.13.10 bis 3.13.18 haben `.../release/3.13.18/...`
  ohne Anker: der höchste Treffer blieb 3.13.9 und bleibt es.
- Die Schnittstelle nennt 3.13.18, aber 3.13.18 gibt es nur als Quelltext, ohne
  Windows-Installer (so steht es im Kommentar der `product.toml`). Die richtige Quelle für dieses
  Produkt ist die Downloadseite `/downloads/windows/`, die nur Versionen mit Installer nennt;
  dort liefert die Zweig-Variante der Suche mit Beispiel `3.13.17` genau `3.13.17`.
- `urlRegex` suchte nach `href="...exe"` in der Antwort der Schnittstelle: weil `urlPage` leer
  war, liest er die Antwort von `checkUrl`, und die hatte sich geändert.

Was daraufhin gebaut wurde:

- **Positionsvorschläge** (`checkJson 177.name`) tragen eine Warnung und stehen hinter allen
  anderen.
- **Beispiel, das nur ein Zweig ist:** Ein Hinweis ab drei Versionen, die so beginnen.
- **Zweig-Variante** zu jedem `highest`-Vorschlag, der aus dem Zweig herausführt (`[Zweig 3.13]`).
- **`source_lag()`** kennt zwei weitere Fälle: Quelle meldet weniger als lokal liegt; Quelle meldet
  mehr, die Adresse liefert aber weiter dieselbe Datei wie lokal. Ein Beispiel für beide ist
  genau dieser Fall. Das Zeichen `≠` in der Spalte *URL* erscheint dann, ohne dass jemand das
  Protokoll lesen muss.
- **Übernehmen** hält die bisherige Seite der Download-Regel als `urlPage` fest, wenn
  `checkUrl` wechselt, und die Probe meldet `ACHTUNG`, wenn die Regel weniger als lokal liefert
  oder die Download-Adresse nicht zu ermitteln ist.
- **Feldauswahl** zeigt bei langen Listen Anfang und Ende.

Was bewusst nicht gebaut wurde: Ob zu einer Version ein Installer existiert, weiß erst der
Download (`downloadurl.fingerprint()`), nicht die Prüfadresse. Die Zweig-Variante warnt deshalb
nur im Text und überlässt das Erkennen der Spalte *URL*.
