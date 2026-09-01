# Download-Adressen der Hersteller

Notiz zu der Frage, wie `[source] url` so gewählt wird, dass *Von URL laden* auch beim
nächsten Release des Herstellers noch funktioniert. **Nichts davon ist umgesetzt** — die
Datei hält nur fest, was gemessen wurde, damit die Untersuchung nicht zweimal gemacht
werden muss.

Stand: September 2026.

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

Eine versionslose Variante gibt es dort nicht: `stable/latest/` antwortet mit 404.
LibreOffice gehört damit zu Klasse 3.

---

## Drei Klassen von Herstellern

### 1. Stabile, versionslose Adresse vorhanden

Nichts zu bauen — die Adresse muss man nur kennen. Geprüft und funktionierend:

| Produkt | Adresse |
|---|---|
| Chrome Enterprise | `https://dl.google.com/dl/chrome/install/googlechromestandaloneenterprise64.msi` |
| Adoptium Temurin | `https://api.adoptium.net/v3/installer/latest/21/ga/windows/x64/jre/hotspot/normal/eclipse` |
| Firefox ESR | `https://download.mozilla.org/?product=firefox-esr-latest-ssl&os=win64&lang=de` |

Die Firefox-Adresse sieht wie eine Weiterleitungsseite aus, ist aber die gute Sorte:
`application/x-msdos-program`, 73 MB, Weiterleitung auf die echte Datei. Sie löst
selbsttätig auf die jeweils aktuelle ESR auf — beim letzten Test auf 140.15.0esr, während
im Repository noch 140.14.0 paketiert ist.

> **Falle bei Adoptium:** `binary/latest/…` liefert ein **ZIP**, nur `installer/latest/…`
> die MSI. Beide antworten mit `200` und `application/octet-stream`.

Wer Software für Unternehmen ausliefert, bietet so etwas fast immer an — genau weil
Verteilwerkzeuge es brauchen. Vor allem anderen sollte man danach suchen.

### 2. GitHub-Releases

Keine stabile Datei-Adresse, aber eine strukturierte Schnittstelle:

```
https://api.github.com/repos/<owner>/<repo>/releases/latest
```

Liefert JSON mit `tag_name` und der Liste der Assets samt Download-Adressen. Geprüft:

```
notepad-plus-plus/notepad-plus-plus -> v8.9.8
    npp.8.9.8.Installer.x64.exe
    npp.8.9.8.Installer.x64.msi

keepassxreboot/keepassxc -> 2.7.12
```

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
  reichlich, aber erwähnenswert.

### 3. Weder noch

Bleibt Handarbeit: URL beim Aktualisieren mitpflegen oder die Datei von Hand in `files/`
ablegen und nur *Analysieren* ausführen.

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

---

## Empfehlung

**Vorerst nichts davon bauen.** Die tatsächlichen Kosten sind heute: bei drei Produkten
alle paar Monate eine Adresse austauschen — wenige Minuten. Dem stünde dauerhafte Pflege
von Fremdabhängigkeiten gegenüber.

Wenn der Aufwand spürbar wird, in dieser Reihenfolge:

1. **Stabile Adressen suchen und eintragen** (Klasse 1) — kostet nichts, hilft sofort.
2. **GitHub-API** für Notepad++ und KeePassXC — reines JSON, keine Abhängigkeit.
3. **winget-Manifeste**, falls das nicht reicht.

Selenium in keinem Fall.

---

## Stand der Produkte in diesem Repository

| Produkt | Adresse | Bewertung |
|---|---|---|
| `adoptium-jre21` | `api.adoptium.net/v3/installer/latest/…` | versionslos, bleibt gültig |
| `firefox` | `download.mozilla.org/?product=firefox-esr-latest-ssl` | versionslos, bleibt gültig |
| `7zip` | `7-zip.org/a/7z2501-x64.msi` | **enthält Version**, bricht beim nächsten Release |
| LibreOffice (noch kein Produkt) | `download.documentfoundation.org/libreoffice/stable/<version>/…` | **enthält Version**, keine `latest`-Variante vorhanden |
| `keepassxc` | `github.com/…/download/2.7.12/…` | **enthält Version**, Kandidat für Klasse 2 |
| `notepadplusplus` | `github.com/…/download/v8.9.8/…` | **enthält Version**, Kandidat für Klasse 2 |
| `google-chrome-enterprise` | leer | stabile Adresse aus Klasse 1 eintragbar |

---

## Was das Werkzeug heute schon kann

`newproduct.py` löst drei Formen von Adressen auf:

1. endet auf `.msi`/`.exe` → direkt verwendet (die Endung allein ist aber kein Beweis,
   siehe oben — deshalb prüft der Download zusätzlich den Content-Type)
2. Downloadseite mit eingebetteter Adresse (`adoptium.net/de/download?link=…`) → der
   Parameter wird ausgewertet
3. kein Hinweis im Pfad (`api.adoptium.net/v3/installer/latest/…`) → der Server wird
   gefragt, er nennt den Namen im `Content-Disposition`-Kopf

Und `ofwhttp.download()` bricht ab, wenn `text/html` in einer `.msi` oder `.exe` landen
soll — sonst würde eine Landeseite klaglos als Installer gespeichert und erst `probe.py`
später unverständlich scheitern.
