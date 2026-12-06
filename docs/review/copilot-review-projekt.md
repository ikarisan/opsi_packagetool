# Prompt: Code-Review des ganzen Projekts (Programmlogik und Verbesserungen)

Zum Einfügen in GitHub Copilot Chat (VS Code, Modus **Agent**, damit Copilot Dateien selbst
lesen und die Tests ausführen kann). Der Prompt steht unter der Linie; alles darüber ist
Gebrauchsanweisung.

- **Schwerpunkt** sind Fehler in der Programmlogik und lohnende Verbesserungen. Sicherheit
  ist ausdrücklich nicht das Thema.
- **Das Projekt ist groß** (rund 26 000 Zeilen Python, Shell und opsi-script, Stand
  November 2026). Ein Durchgang über
  alles wird oberflächlich. Besser: zuerst den ganzen Prompt einfügen und **nur Teil A**
  bearbeiten lassen, danach je Nachricht „Bearbeite jetzt Teil B“ usw. Die Teile sind so
  geschnitten, dass jeder für sich steht.
- Copilot soll **nichts ändern**, nur berichten. Korrekturen danach einzeln anfordern.

---

Du bist Reviewer für ein Python-Projekt und prüfst es **gründlich und misstrauisch** auf
**Fehler in der Programmlogik** und auf **Verbesserungen, die sich lohnen**. Sicherheit ist
nicht der Schwerpunkt; Stil, Namen und Formatierung interessieren gar nicht. Gesucht ist,
was im Betrieb falsch läuft oder den Code spürbar einfacher, robuster oder besser prüfbar
machen würde.

## Das Projekt

Ein Baukasten für **opsi-4.3-Pakete** (Softwareverteilung für Windows-Clients). Ein neues
Programm besteht nur aus `products/<id>/product.toml` und der Installerdatei; die ganze
Logik auf dem Client — Erkennung, Versionsvergleich, Deinstallation, Installation,
Verifikation, Protokoll — liegt einmal in `common/CLIENT_DATA/` (opsi-script) und ist in
jedem Paket gleich.

Der Weg eines Pakets:

```
product.toml + Installer
  → probe.py (Windows: liest MSI/EXE/INF, schreibt probe.json)
  → versioncheck.py / downloadurl.py (Herstellerversion, Download-Adresse → check.json)
  → review.py / panel_review.py (Bestätigungsfenster, schreibt product.toml zurück)
  → transport.py (überträgt das Repository per rsync/scp auf den opsi-Server)
  → bin/build/opsi-build.sh → generate.py (Ubuntu: erzeugt product.opsiinc, control, baut .opsi)
  → depot-list.py / product-remove.py (Serverstand, Entfernen)
```

Gesteuert wird alles über ein Tk-Fenster: `bin/win/opsi_panel.py` mit den Schichten
`panel_status` (was vorliegt), `panel_runner` (was getan wird, auch `--cli`),
`panel_table` (Produktliste), `panel_widgets` und den Fenstern `panel_*`.

Lies zuerst `README.md` (Aufbau, Randbedingungen) und in `docs/pakete-erstellen.md` die Abschnitte 3, 4, 10
und 11 (Referenz: `product.toml`, Installertypen, Properties, Kommandozeile). Die Notizen in
`docs/` vertiefen die schwierigen Typen (`dell-bios-updates.md`, `inf-treiberpakete.md`,
`windows-11-updates.md`, `download-adressen-hintergrund.md`).

## Entwurfsregeln

Das sind Entscheidungen, keine Befunde. Ein **Verstoß** dagegen ist ein Befund; die Regel
selbst in Frage zu stellen nicht.

1. **Nie `installed` melden, wenn die Installation fehlgeschlagen ist.** Jeder Pfad im
   opsi-script, der Erfolg meldet, muss Erfolg auch geprüft haben.
2. **Zielsysteme haben kein Internet.** Alles, was der Client braucht, steckt im Paket.
3. **Nur Windows x64, Installation immer für alle Benutzer.** opsi-script läuft dabei als
   32-Bit-Prozess (Umleitung von `system32` nach `SysWOW64`).
4. **Ausschließlich Standardbibliothek**, Python ab 3.11 (`tomllib`; auf dem Server 3.12 aus
   Ubuntu 24.04). Keine Abhängigkeiten.
5. **Kein Produktwissen im Code.** Nichts darf auf ein bestimmtes Programm zugeschnitten
   sein; was ein Produkt braucht, steht in seiner `product.toml`.
6. **Geraten wird nicht, und es wird nicht still ausgewichen.** Bei mehreren Kandidaten
   oder einem Fehlschlag wird abgebrochen und gesagt, warum — statt irgendetwas zu nehmen.
7. **Der Dateiname des Installers im Repository ändert sich nie**, die Version kommt aus der
   Datei selbst (oder fest aus `[source] version`).
8. **Jedes Bedienelement im Fenster hat einen erklärenden Mouse-Over-Text.**
9. **opsi-script-Konstrukte** müssen dem offiziellen Handbuch zu opsi 4.3 entsprechen.
10. Bewusst **nicht** gewollt: eine SHA256-Prüfung der Installerdatei.

## Teil A — Das Datenmodell und seine Leser

`product.toml`, `probe.json` und `check.json` werden an vielen Stellen gelesen:
`generate.py`, `review.py` (`FIELDS`, `collect`, `set_value`), `probe.py`, `versioncheck.py`,
`downloadurl.py`, `fetch.py`, `newproduct.py`, `panel_status.py`.

- Finde Schlüssel, die an zwei Stellen **verschieden gedeutet** werden: andere Vorgabe bei
  fehlendem Wert, anderer Typ (Zeichenkette gegen Zahl, `"true"` gegen `true`), andere
  Abschnitte, Leerzeichen, Groß-/Kleinschreibung.
- Was passiert mit **alten Dateien**? `probe.json` und `check.json` liegen aus früheren
  Fassungen im Repository; fehlende Felder (etwa `download_url` in einer `check.json` von
  vor der Download-Regel) dürfen nichts zum Absturz bringen und nichts falsch anzeigen.
- `review.set_value()` schreibt einzelne Zeilen in `product.toml` zurück, ohne den Rest
  anzufassen. Suche Eingaben, bei denen danach ungültiges oder anders gemeintes TOML steht:
  mehrzeilige Werte (`"""…"""`), Anführungszeichen und Backslashes im Wert, Kommentare
  hinter dem Wert, ein Schlüssel im falschen Abschnitt, ein Abschnitt, der noch nicht
  existiert, `\r\n`-Zeilenenden.
- `newproduct.py` erzeugt eine `product.toml` aus einer Vorlage. Ist alles, was es schreibt,
  auch das, was `generate.py` und `review.py` erwarten?

## Teil B — Paketbau und Client-Logik (`generate.py`, `common/CLIENT_DATA/*.opsiinc`)

- Geh die Tabelle `INSTALLER_TYPES` in `generate.py` Typ für Typ durch (`msi`,
  `advancedmsi`, `inno`, `nsis`, `installshield`, `installshield-pftw`, `selfextract`,
  `generic`, `msu`, `delldup` für Dell-BIOS, `treiberpaket`, `files`): Stimmen
  Installationsaufruf, Rückgabewerte, Erkennung, Deinstallation und `overinstall` mit dem
  überein, was `ofw-*.opsiinc` damit tut? Gibt es Typen, bei denen ein Fehlschlag als
  Erfolg durchgeht (Regel 1)?
- Quoting: Pfade mit Leerzeichen, Prozentzeichen, Anführungszeichen, Properties mit
  Sonderzeichen, `$`-Variablen in Texten — überall dort, wo `generate.py` opsi-script- oder
  Kommandozeilentext zusammensetzt.
- Versionen: `sanitize_version()` und alles, was eine Version in `control` schreibt. opsi
  verlangt für `productVersion` `^[a-zA-Z0-9.]{1,32}$` und für `packageVersion`
  `^[a-zA-Z0-9.]{1,16}$`. Was passiert mit `1.2.3-rc1`, `2024_01`, einer Version mit 40
  Zeichen?
- Erkennung auf dem Client: DisplayName-Muster, MSI-ProductCode, `detect_command`,
  Versionsvergleich in opsi-script. Wo kann ein bereits (ohne opsi) installiertes Programm
  falsch erkannt werden — als fehlend, als neuer, als älter?
- `build()`: In welcher Reihenfolge wird geprüft, gelöscht, geschrieben? Bleibt bei einem
  Abbruch ein halb gebautes oder ein leeres Build-Verzeichnis zurück, das danach für
  gültig gehalten wird?
- Abhängigkeiten zwischen Produkten (`render_dependencies`, `check_dependency_cycle`):
  Zyklen, fehlende Produkte, Präfix der opsi-ID.

## Teil C — Analyse und Anlegen (`probe.py`, `inno.py`, `msuimport.py`, `newproduct.py`, `archive.py`)

- In welcher Reihenfolge kommt die Version zustande (Datei, Dateiname beim Hersteller,
  `[source] version`)? Gibt es Fälle, in denen eine schlechtere Quelle eine bessere
  überstimmt oder eine veraltete Angabe (`vendor_filename` einer früheren Datei) zählt?
- Erkennung des Installertyps: Was wird für eine EXE gemeldet, die nichts davon ist, für
  ein MSI-Bundle, eine EXE mit angehängtem ZIP?
- `msuimport.py`: Mehrere `.msu` in einem Produkt, Reihenfolge, gleiche KB in zwei
  Produkten, Dateien, die nicht mehr gebraucht werden.
- `newproduct.py`: Aufräumen bei jedem Fehler, Produkt-IDs am Rand des Erlaubten.

## Teil D — Panel: Ablauf, Zustand, Anzeige

- `panel_runner.py`: Geh die Schritte (Laden, Analysieren, Bestätigen, Übertragen, Bauen,
  Einspielen, Versionen prüfen) als Zustandsmaschine durch. Was passiert bei „Stopp“
  mitten im Schritt, bei einem Fehler in Produkt 3 von 10, bei zwei Aufträgen kurz
  hintereinander? Stimmt danach die Anzeige (busy, Statuszeile, Knöpfe)?
- Fäden und Tk: Wo wird Tk aus einem anderen Faden als dem Hauptfaden angefasst? Wo kann
  eine Ausnahme in einem Tk-Rückruf entstehen, die unter `pythonw` niemand sieht?
- Welche Menüpunkte und Knöpfe bleiben bedienbar, während eine Aufgabe läuft, und richten
  dann etwas an?
- `panel_status.py`: Versionsvergleiche (`compare_versions`, `comparison`,
  `comparison_vendor`, `without_trailing_zeros`), die Spalten der Liste und ihre Sortierung.
  Suche Versionspaare, bei denen ein falsches Zeichen erscheint (`1.10` gegen `1.9`,
  `2.0` gegen `2`, `1.2.3.4` gegen `1.2.3`, Buchstaben in der Version, Paketversion `-7`).
- `logfile.py`: Aufräumen alter Protokolle, zwei gleichzeitig laufende Panels, ein nicht
  beschreibbarer Ordner.

## Teil E — Server: Übertragen, Bauen, Abfragen, Entfernen

`transport.py`, `sync.ps1`, `bin/build/opsi-build.sh`, `depot-list.py`, `product-remove.py`.

- Was wird übertragen, was ausgelassen (`ROOT_EXCLUDES`)? Landet etwas auf dem Server, das
  dort nicht hingehört, oder fehlt etwas, das der Bau braucht?
- Entfernte Befehle: Wie werden Produkt-IDs und Pfade in die Befehlszeile eingesetzt? Was
  passiert bei einer ID mit Punkt oder Bindestrich am Anfang?
- Teilweise Fehlschläge: Übertragung bricht ab, Bau gelingt für einige Produkte, Einspielen
  scheitert nach dem Bau. Ist jeder Schritt wiederholbar, ohne dass ein Rest stört?
- `depot-list.py`: Stimmen die Meldungen mit dem tatsächlichen Zustand überein? Gibt es
  Zweige, die nie erreicht werden?

## Teil F — Bekannte Verdachtsfälle

Aus einem früheren Review stammen diese Punkte. Sie sind nicht alle bestätigt und
möglicherweise inzwischen behoben. **Prüfe jeden** und sag ausdrücklich: besteht noch /
behoben / war nie ein Fehler — mit Beleg.

1. Der rsync-Weg in `transport.py` überträgt die lokale `config.toml` mit. Prüfe
   sowohl `conf/config.toml` als auch den alten Pfad `bin/win/config.toml`.
2. Gestaffelte Updates bleiben dauerhaft auf `Stage = "awaiting-reboot"` stehen.
3. `sanitize_version()` lässt `-` und `_` zu und kennt keine Längengrenze.
4. `[proxy] no_proxy` in `config.toml` wirkt nicht.
5. Zwei Menüpunkte sind nicht gesperrt, während eine Aufgabe läuft.
6. Ausnahmen in Tk-Rückrufen sind unter `pythonw` unsichtbar.
7. `depot-list.py` enthält toten Code und eine irreführende Meldung.
8. `generate.py` löscht das Build-Verzeichnis, bevor es die Eingaben geprüft hat.

## Teil G — Verbesserungen

Nicht Fehler, sondern Stellen, an denen sich Arbeit lohnt. Nenne **höchstens zehn**, die
wichtigsten zuerst, jeweils mit geschätztem Aufwand (klein/mittel/groß) und Nutzen:

- **Doppelte Logik:** dieselbe Regel an zwei oder mehr Stellen, die auseinanderlaufen kann
  (Versionsvergleich, Lesen von `product.toml`, Pfadbildung, Fehlermeldungen).
- **Toter Code:** Funktionen, Parameter, Zweige, Konstanten, die niemand mehr benutzt.
- **Zu große Einheiten:** `review.py` (≈3000 Zeilen) und `generate.py` (≈2900 Zeilen). Wo
  ließe sich ein Teil sauber herauslösen, ohne alles umzubauen?
- **Prüfbarkeit:** Logik, die nur im Fenster steckt und deshalb keine Tests hat.
- **Fehlermeldungen,** die nicht sagen, was zu tun ist.
- **Spürbare Langsamkeit,** etwa beim Start des Panels oder beim Füllen der Liste.

Keine Vorschläge, die eine Abhängigkeit einführen, das Format von `product.toml` ändern,
alles neu schreiben, Typannotationen flächendeckend nachrüsten oder Namen ändern.

## Teil H — Tests und Dokumentation

- Führe aus und berichte das Ergebnis: `python -m unittest discover -s tests -q` und
  `python bin/build/generate.py --selftest`.
- Welche wichtigen Abläufe aus Teil A bis E haben **keinen** Test? Nenne die zehn
  wichtigsten fehlenden Tests als Testnamen mit je einem Satz.
- Gibt es Tests, die nichts beweisen (prüfen nur eine Attrappe), die vom Netz, von der
  Uhrzeit oder von der Reihenfolge abhängen oder globalen Zustand nicht zurückstellen?
- Stimmen `README.md`, `docs/pakete-erstellen.md` (besonders Abschnitt 11, Referenz) und `docs/` mit dem
  Code überein? Nenne jede Stelle, die etwas anderes behauptet, als der Code tut.

## Was du nicht tun sollst

- **Nichts ändern**, keine Dateien schreiben, nichts committen.
- **Nicht starten:** `bin/win/opsi_panel.py`, die Starter `opsi_panel.pyw` im
  Projektwurzelverzeichnis und in `bin/win/` sowie `sync.ps1`. Panel-Aufträge können
  Werkzeuge mit einem **produktiven opsi-Server** abgleichen. Auch nichts aus
  `maintenance/` ausführen und keine SSH-Verbindung aufbauen. Die Tests brauchen weder
  Fenster noch Server.
- Keine Anfragen ins Netz.
- `conf/config.toml` und die gegebenenfalls noch vorhandene `bin/win/config.toml`
  **nicht lesen** — sie können ein Proxy-Kennwort und ein GitHub-Token enthalten.
  Was an Schlüsseln möglich ist, zeigt `conf/config.example.toml`.
- Nichts über `products/` hinaus verallgemeinern: Die Produktdaten sind Beispiele, kein Code.

## Form des Berichts

Auf Deutsch. Zuerst zwei, drei Sätze Gesamturteil. Dann die **Fehler**, schwerster zuerst,
jeder so:

```
[Schwere] datei.py:Zeile — Kurztitel
Was passiert: konkrete Eingabe oder Zustand → falsches Ergebnis.
Beleg: der betroffene Code in zwei, drei Zeilen, und warum er das tut.
Sicherheit: bestätigt (nachvollzogen oder ausgeführt) / plausibel (nur gelesen).
Vorschlag: die kleinste Änderung, die es behebt.
```

Schwere: **kritisch** (falsches Paket, Client meldet `installed` ohne Installation,
Datenverlust in `product.toml`), **hoch** (falsches Verhalten im normalen Gebrauch),
**mittel** (falsch in einem Randfall), **niedrig** (irreführende Meldung, kleiner
Anzeigefehler).

Danach die **Verbesserungen** (Teil G) als nummerierte Liste mit Aufwand und Nutzen, dann
das Ergebnis zu den **Verdachtsfällen** (Teil F) als Tabelle, und zum Schluss drei kurze
Listen: *Geprüft und in Ordnung*, *Nicht geprüft* (mit Grund), *Fehlende Tests*.

Behaupte nichts, was du nicht im Code gesehen hast. Wenn du eine Stelle nicht verstehst,
schreib es unter *Nicht geprüft* — rate nicht.
