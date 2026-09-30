# Download-Adressen der Hersteller

Notiz zu der Frage, wie `[source] url` so gewählt wird, dass *Von URL laden* auch beim
nächsten Release des Herstellers noch funktioniert. Die Datei hält fest, was gemessen
wurde, damit die Untersuchung nicht zweimal gemacht werden muss.

Stand: 30. September 2026. Die Produkttabellen sind an diesem Tag gemessen; die Bewertung
der Werkzeuge (BeautifulSoup, Selenium, winget) stammt aus der ersten Fassung und gilt
unverändert.

> **Umgesetzt am 30.09.2026.** Die Adresse lässt sich jetzt **ablesen statt eintragen**:
> `urlPage`, `urlRegex` und `urlPick` in `[source]` (siehe howto.md, *Download-Adressen,
> die nicht veralten*). Ein regulärer Ausdruck liest sie bei jedem *Von URL laden* aus der
> Antwort der GitHub-API, einer Downloadseite oder einer Verzeichnisliste — ohne HTML-Parser,
> ohne Abhängigkeit. Anlass war Notepad++: geprüft 8.9.8.1, geladen still 8.9.8. Die Spalte
> **URL** im Panel zeigt je Produkt, ob die Adresse veralten kann; Ausprobieren geht unter
> *Produkt → Download-Adresse einrichten …* oder mit `versioncheck.py --download <id>`.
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

Deshalb prüft `ofwhttp.download()` den `Content-Type` und bricht ab, wenn `text/html` in
einer `.msi` oder `.exe` landen soll. Ohne diese Prüfung läge eine HTML-Seite als Installer
im Paket und erst `probe.py` würde später unverständlich scheitern.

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
  fünfmal je Durchlauf.

### 3. Weder noch

Bleibt Handarbeit: Adresse beim Aktualisieren mitpflegen oder die Datei von Hand in
`files/` ablegen und nur *Analysieren* ausführen. Zehn der 32 Produkte stehen so da. Die
Gründe reichen von „Downloadseite mit JavaScript" (FileZilla, PDF-XChange) über
„modellgebundene Adresse" (Dell-BIOS, siehe [dell-bios.md](dell-bios.md)) bis „kommt aus
dem Update-Katalog" (die MSU-Pakete, siehe [windows-updates.md](windows-updates.md)).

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

32 Produkte, Stand 30.09.2026. Dieselbe Einteilung zeigt die Spalte **URL** im Panel.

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
| `win11-ms-edge-enterprise` | `go.microsoft.com/fwlink/?LinkID=2093437` |
| `win11-webview2-runtime` | `go.microsoft.com/fwlink/?linkid=2124701` |
| `putty` | `the.earth.li/~sgtatham/putty/latest/w64/putty-64bit-installer.msi` — seit 30.09.2026, vorher mit `0.85` im Namen |

### Adresse wird abgelesen — bleibt gültig (↻)

Alle am 30.09.2026 live geprüft: Seite geholt, Ausdruck ausgewertet, gefundene Adresse per
Kopfzeilen angefragt (Typ und Größe passen, kein Download).

| Produkt | urlPage | trifft am 30.09.2026 |
|---|---|---|
| `7zip`, `git-scm`, `greenshot`, `keepassxc`, `notepadplusplus` | leer — die GitHub-API aus `checkUrl` | u. a. `npp.8.9.8.1.Installer.x64.msi`, `Git-2.56.0-64-bit.exe` |
| `python3-13`, `python3-14` | `python.org/downloads/windows/`, `urlPick = "highest"` | `python-3.13.15-amd64.exe` (aus 16 Treffern), `python-3.14.7-amd64.exe` |
| `tortoise-git` | `tortoisegit.org/download/` | `TortoiseGit-2.19.1.0-64bit.msi` — Links dort ohne Anführungszeichen und ohne Schema (`href=//download…`) |
| `zabbix-agent2` | `cdn.zabbix.com/…/stable/7.4/{version}/` | `zabbix_agent2-7.4.15-windows-amd64-openssl.msi` |
| `libreoffice` | `download.documentfoundation.org/libreoffice/stable/{version}/win/x86_64/` | `LibreOffice_26.8.0_Win_x86-64.msi` |

Bei python.org fiel dabei ein Fehler im Werkzeug auf: der Server liefert gzip, auch wenn die
Anfrage das nicht anbietet, und `ofwhttp.get_text()` packte es nicht aus. Behoben.

### Adresse enthält die Version — bricht beim nächsten Release (!)

| Produkt | Adresse | Anmerkung |
|---|---|---|
| `zabbix-agent2-lts-7` | `cdn.zabbix.com/zabbix/binaries/stable/7.0/7.0.30/…` | ohne `checkUrl`, also ohne `{version}`. Mit einer Versionsprüfung für die 7.0-Linie ginge es wie bei `zabbix-agent2` |

### Ohne Adresse — Datei von Hand in `files/` (–)

`brother-ptouch-editor6`, `dell-latitude5501-bios`, `filezilla`,
`pdfxchange-v11`, `sizer4`, `win11-25h2-cumulative`, `win11-defender-platform`,
`win11-dotnet-framework-4`.

Dazu `notepadplusplus-extensions`: `source.type = "files"` — das Paket rollt eigene Dateien
aus und braucht gar keine Adresse.

Dass hier keine Adresse steht, heißt nicht, dass die Version unbekannt bliebe: FileZilla
und PDF-XChange werden über Chocolatey geprüft. Ohne Prüfung bleiben nur die Fälle, in denen es nichts Maschinenlesbares gibt —
das Dell-BIOS, die Defender-Plattform, Sizer, der Brother-Editor — und die MSU-Pakete, die
statt einer Version das Erscheinungsdatum tragen.

---

## Was das Werkzeug heute schon kann

`newproduct.py` löst drei Formen von Adressen auf:

1. endet auf `.msi`/`.exe` → direkt verwendet (die Endung allein ist aber kein Beweis,
   siehe oben — deshalb prüft der Download zusätzlich den Content-Type)
2. Downloadseite mit eingebetteter Adresse (`adoptium.net/de/download?link=…`) → der
   Parameter wird ausgewertet
3. kein Hinweis im Pfad (`api.adoptium.net/v3/installer/latest/…`) → der Server wird
   gefragt, er nennt den Namen im `Content-Disposition`-Kopf

Für den dritten Fall gibt es `ofwhttp.probe_download()`: Zieladresse und Dateiname, ohne
die Datei zu laden. Die Messungen in dieser Notiz sind damit gemacht — ein Durchgang über
alle versionslosen Adressen kostet keine zehn Sekunden und kein Byte Nutzlast.

Und `ofwhttp.download()` bricht ab, wenn `text/html` in einer `.msi` oder `.exe` landen
soll — sonst würde eine Landeseite klaglos als Installer gespeichert und erst `probe.py`
später unverständlich scheitern.

Wie der Hersteller seine Datei genannt hat, hält `fetch.py` in `probe.json` unter
`vendor_filename` fest.

Seit 30.09.2026 dazu: `versioncheck.resolve_download()` liest die Adresse ab,
`evaluate_download()` wertet einen Ausdruck ohne Netz aus (davon lebt das Ausprobieren im
Dialog), `ofwhttp.probe_details()` nennt zur gefundenen Adresse Typ und Größe, und
`versioncheck.py --download <id>` zeigt alles zusammen auf der Kommandozeile.
