# opsi Panel

**[Deutsch](#deutsch)** | **[English](#english)**

![Hauptfenster des opsi Panels: Produktliste mit Hersteller-, lokaler, Server- und Depot-Version](docs/images/hauptfenster.png)

---

# Deutsch

Das opsi Panel ist eine Windows-Oberfläche, mit der du opsi-Pakete für Windows-Clients
erstellst und verwaltest. Du wählst einen Installer aus, das Panel liest Version,
ProductCode und weitere Angaben aus, und mit *Alles ausführen* wird das Paket auf
deinem opsi-Server gebaut. opsiscript musst du dafür nicht selbst schreiben.

**[→ Erste Schritte: dein erstes Paket am Beispiel Notepad++](docs/erste-schritte.md#deutsch)**

## Vorteile

| Ohne Panel | Mit dem opsi Panel |
|---|---|
| Version, ProductCode und Anzeigename selbst heraussuchen | Das Panel liest sie aus der MSI aus |
| Parameter für die stille Installation recherchieren | Für die gängigen Installertypen sind sie schon hinterlegt |
| Auf den Herstellerseiten nach Updates suchen | *Versionen prüfen* zeigt, welche Pakete veraltet sind |
| Download-Links nach jedem Release anpassen | Das Panel kann die aktuelle Adresse von der Herstellerseite ablesen |
| Dateien kopieren, per SSH bauen und einspielen | *Alles ausführen und einspielen* erledigt das in einem Durchgang |
| Auf Server und Depot nachsehen, welche Version dort liegt | Alle Versionsstände stehen nebeneinander in einer Tabelle |

Am Ende steht ein normales `.opsi`-Paket. Auf den Clients muss nichts zusätzlich
installiert werden.

## Die UI des opsi Panel

### Neues Paket anlegen

Du gibst eine Produkt-ID ein und wählst eine Download-Adresse oder eine vorhandene
Datei. Das Panel analysiert die Datei und legt daraus die `product.toml` an. Angaben,
die es nicht ermitteln kann, sind mit `TODO` markiert.

<img src="docs/images/neues-paket.png" alt="Dialog Neues Paket anlegen" width="460">

### Individuelle Konfiguration pro Paket

Jedes Paket lässt sich im Detail einstellen: Erkennung, Installeraufruf, Properties,
Abhängigkeiten, Schritte vor und nach der Installation sowie die Deinstallation. Die
bisherigen Werte stehen neben den neuen, Abweichungen sind hervorgehoben.

![Konfiguration eines Pakets am Beispiel Firefox ESR](docs/images/analyse.png)

### Individuelle Downloadadressen (fix oder per RegEx)

Für jedes Paket kannst du eine feste Adresse hinterlegen oder einen regulären Ausdruck,
mit dem das Panel die aktuelle Datei auf der Herstellerseite findet. *Vorschlag
einsetzen* erzeugt den Ausdruck aus der bisherigen Adresse.

![Dialog Download-Adresse einrichten am Beispiel KeePassXC](docs/images/download-adresse.png)

### Windows-Updates verwalten

Auch `.msu`-Dateien lassen sich als opsi-Paket verteilen, einschließlich der benötigten
Checkpoint-Updates. Für das nächste monatliche Update bearbeitest du einfach das
vorhandene Paket.

![Dialog MSU-Update verwalten](docs/images/msu-update.png)

## Funktionen

- **Zwölf Installertypen:** MSI, Advanced Installer, Inno Setup, NSIS, InstallShield
  (zwei Varianten), eigene Kommandozeile, selbstentpackende EXE, Dell Update Package,
  Windows-Update (`.msu`), Treiberpaket (`.inf`) und reine Dateiverteilung
- **Einheitliche Paketlogik** für Installation, Erkennung und Deinstallation; ein Paket
  wird im Wesentlichen durch eine `product.toml` beschrieben
- **Einzelschritte oder kompletter Durchlauf**, auch für mehrere Pakete gleichzeitig
- **Serververwaltung:** Serverstand abrufen, Produkte vom Server löschen, Server- und
  `dist/`-Ordner aufräumen
- **Übertragung per rsync über WSL** (optional), Unterstützung für Proxys
- **Protokoll** zu jeder Sitzung
- **Getrennte Repositorys** für Framework und eigene Pakete möglich;
  [Beispielpakete](examples/README.md) liegen bei

```mermaid
flowchart LR
    subgraph W["Windows-Arbeitsplatz"]
        A["Installer holen"] --> B["Analysieren"]
        F["Paket in dist/"]
    end
    subgraph S["opsi-Server"]
        D["Paket bauen"] --> E["Auf Depot einspielen"]
    end
    B -->|"Hochladen per SSH"| D
    D -->|"Paket abholen"| F
```

## Voraussetzungen

- Windows-Arbeitsplatz mit Python 3.11 oder neuer (mit tkinter) und OpenSSH-Client
- per SSH erreichbarer opsi-4.3-Server unter Ubuntu 24.04 mit den opsi-Paketwerkzeugen

Details in den [ersten Schritten](docs/erste-schritte.md#deutsch).

## Dokumentation

- [Erste Schritte](docs/erste-schritte.md#deutsch)
- [Ausführliche Anleitung zum Paketieren](docs/pakete-erstellen.md#deutsch)
- [Technische Referenz für Mitwirkende](docs/entwicklung.md#deutsch)
- [Dokumentationsverzeichnis und Spezialthemen](docs/README.md#deutsch)

## Status und Transparenz

Das Projekt ist experimentell; es kann viele Änderungen geben, und noch funktioniert
nicht alles wie vorgesehen. Ein produktiver Einsatz ist dennoch möglich – teste
Pakete vor dem Ausrollen auf einem Testclient. Große Teile der Dokumentation und des
Quellcodes sind im Pair-Programming mit Claude (claude.ai) entstanden.

## Lizenz

Copyright (C) 2026 Thorsten R.

Dieses Framework ist freie Software unter der **GNU General Public License, Version 3
oder (nach deiner Wahl) jeder späteren Version** (`GPL-3.0-or-later`); der vollständige
Text steht in [LICENSE.txt](LICENSE.txt). Du darfst es nutzen, ändern und weitergeben,
auch kommerziell. Gibst du das Framework oder eine geänderte Fassung weiter, musst du
das unter derselben Lizenz tun und den Quelltext zugänglich machen. Es gibt
**keine Gewährleistung**.

Die Lizenz gilt für dieses Repository. Die Produktbeschreibungen im getrennten
Produkte-Repository (`opsi_packagetool_products`) sind gemeinfrei (Unlicense).
Die Installer gehören ihren Herstellern und stehen unter deren eigenen Lizenzen.

---

# English

**Pick an installer, let it be analysed, click *Alles ausführen* (run all) – and your
opsi package is done.** The opsi Panel is the Windows interface of a packaging
framework for opsi 4.3 and Windows x64 clients. It reads what can be read from the
installer, writes the package definition, builds on your opsi server and then shows
you which version lives where. Panel controls and logs are in German, as are the
screenshots above and below.

**[→ First steps: from clone to a Notepad++ package](docs/erste-schritte.md#english)**

## Benefits

| Without the panel | With the opsi Panel |
|---|---|
| Hunting for ProductCode, version and display name | The **analysis** reads them from the MSI |
| Researching silent switches vendor by vendor | **Installer types** bring the matching command line |
| Checking vendor pages for new releases | **Versionen prüfen** shows all outdated packages at a glance |
| Download links that break with every release | The address is **read afresh from the vendor's page** on every download |
| Copying files, building over SSH, deploying | **Alles ausführen und einspielen** runs the whole chain |
| "Which version is on the depot, actually?" | Vendor, local, server, depot and `dist/` **side by side in one table** |

Clients need nothing extra: the result is a regular `.opsi` package.

## The opsi Panel UI

| | |
|---|---|
| **Create a package** – product ID plus address or file<br><img src="docs/images/neues-paket.png" alt="Create new package dialog" width="400"> | **Individual configuration per package**<br><img src="docs/images/analyse.png" alt="Analysis window for Firefox ESR" width="400"> |
| **Individual download addresses (fixed or by regex)**<br><img src="docs/images/download-adresse.png" alt="Download address dialog for KeePassXC" width="400"> | **Windows updates** – `.msu` files including checkpoint updates<br><img src="docs/images/msu-update.png" alt="Manage MSU update dialog" width="400"> |

## Features

- **Twelve installer types:** MSI, Advanced Installer, Inno Setup, NSIS, InstallShield
  (two variants), custom command line, self-extracting EXE, Dell Update Package,
  Windows update (`.msu`), driver package (`.inf`) and plain file distribution.
- **Shared package logic** for installation, detection and removal: a product is
  essentially one `product.toml`.
- **Whole chain or single steps:** download → analyse → upload → build → fetch →
  deploy to depot, for several products at once.
- **Server housekeeping:** query the server state, remove products, clean up server
  and `dist/` folders.
- **Easy on the network:** optional rsync delta transfer via WSL, proxy support.
- **Traceable:** every session is logged.
- **Your products, your repository:** framework and package inventory are versioned
  separately; [example products](examples/README.md) are included.

## Requirements

- Windows workstation with Python 3.11 or newer (with tkinter) and the OpenSSH client
- opsi 4.3 server running Ubuntu 24.04, reachable by SSH, with the opsi package tools

Details in [first steps](docs/erste-schritte.md#english).

## Documentation

- [First steps](docs/erste-schritte.md#english)
- [Detailed packaging guide](docs/pakete-erstellen.md#english)
- [Technical reference for contributors](docs/entwicklung.md#english)
- [Documentation index and special topics](docs/README.md#english)

## Status and transparency

The project is experimental; there may be many changes, and not everything works as
intended yet. Production use is still possible – test packages on a test client before
rolling them out. Large parts of the documentation and source code were written in
pair-programming sessions with Claude (claude.ai).

## License

Copyright (C) 2026 Thorsten R.

This framework is free software under the **GNU General Public License, version 3 or
(at your option) any later version** (`GPL-3.0-or-later`); the full text is in
[LICENSE.txt](LICENSE.txt). You may use, change and pass it on, also commercially.
If you pass on the framework or a changed version, you must do so under the same
license and make the source code available. It comes with **no warranty**.

The license covers this repository. Product definitions in the separate products
repository (`opsi_packagetool_products`) are public domain (Unlicense). The
installers belong to their vendors and are covered by the vendors' own licenses.
