# opsi package framework for Windows x64

**[Deutsch](#deutsch)** | **[English](#english)**

---

# Deutsch

Das opsi Panel ist die Windows-Oberfläche dieses Frameworks für Betreiber von
opsi-Servern. Es unterstützt beim Erstellen von opsi-4.3-Paketen für Windows-x64-Software:
Installer werden auf dem Windows-Arbeitsplatz analysiert und die Pakete auf dem
opsi-Server gebaut. Gemeinsame Paketlogik vereinfacht das Paketieren und Aktualisieren
von Anwendungen.

**[Erste Schritte: Notepad++-Paket bauen](docs/erste-schritte.md#deutsch)** – vom
Klon bis zum auf dem Server gebauten `.opsi`-Paket in `dist/`. Das Einspielen ins
Depot und der Test auf einem Client sind separate spätere Schritte.

Benötigt werden ein Windows-Arbeitsplatz mit Python und OpenSSH sowie ein per SSH
erreichbarer opsi-4.3-Server mit Ubuntu 24.04 und den opsi-Paketwerkzeugen. Die
genauen Voraussetzungen stehen in den ersten Schritten.

- [Ausführliche Anleitung zum Paketieren](docs/pakete-erstellen.md#deutsch)
- [Technische Referenz für Mitwirkende](docs/entwicklung.md#deutsch)
- [Dokumentationsverzeichnis und Spezialthemen](docs/README.md#deutsch)

## Status und Transparenz

Das Projekt ist experimentell und derzeit eher ein Proof of Concept; es kann viele
Änderungen geben, und noch funktioniert nicht alles wie vorgesehen. Ein produktiver
Einsatz ist dennoch möglich. Große Teile der Dokumentation und des Quellcodes sind
im Pair-Programming mit Claude (claude.ai) entstanden.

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

The opsi Panel is this framework's Windows interface for opsi server operators. It
helps create opsi 4.3 packages for Windows x64 software: installers are analysed on
the Windows workstation and packages are built on the opsi server. Shared package
logic simplifies packaging and updating applications. Panel controls and logs are
in German.

**[First steps: build a Notepad++ package](docs/erste-schritte.md#english)** – from
clone to a server-built `.opsi` package in `dist/`. Deployment to the depot and
testing on a client are separate later steps.

You need a Windows workstation with Python and OpenSSH, and an opsi 4.3 server
running Ubuntu 24.04, reachable by SSH and equipped with the opsi package tools.
The first-steps guide lists the exact requirements.

- [Detailed packaging guide](docs/pakete-erstellen.md#english)
- [Technical reference for contributors](docs/entwicklung.md#english)
- [Documentation index and special topics](docs/README.md#english)

## Status and transparency

The project is experimental and currently more of a proof of concept; there may be
many changes, and not everything works as intended yet. Production use is still
possible. Large parts of the documentation and source code were written in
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
