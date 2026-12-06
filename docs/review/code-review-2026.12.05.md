# Aktualisierter Code-Review-Status

Stand: 6.12.2026

Vergleichsbasis: `5472f79c00880d19bd36fbf8566937682f7dd502`

Verglichener HEAD vor den Nacharbeiten: `1d1e7024796c7791c4d847349707b99e420ff21b`

Der Status wurde nach den unten aufgeführten Nacharbeiten aktualisiert. Die
Korrekturen liegen im aktuellen Arbeitsverzeichnis; der verglichene HEAD hat
sich nicht geändert.

Dieser Bericht wiederholt den älteren Review-Stand. Er enthält den aktuellen Status
der bekannten Befunde und ergänzt seit der alten Baseline gefundene Hinweise.

## Gesamturteil

Die Nacharbeiten haben B1 bis B6, B10, B12 und F7 sowie die beiden
Dokumentationsbefunde behoben. Offen sind weiterhin B9, C7, D6 und E11.
F2 ist durch die B5-Änderung im Code adressiert, aber der Neustart- und
Wiederholungsablauf ist noch nicht auf einem opsi-Client verifiziert. F6 ist
ebenfalls nicht unter `pythonw` geprüft.

Der Stand ist noch nicht freigabebereit: Die offenen Codebefunde sind zu
bearbeiten und die Client-, Server- und Installerabläufe müssen in einer
geeigneten Testumgebung verifiziert werden.

## Review-Rahmen

- Alte Review-Unterlagen:
  [`code-review-2026.10.17_16-05-00.md`](code-review-2026.10.17_16-05-00.md)
  und [`copilot-review-projekt.md`](copilot-review-projekt.md)
- Geprüfter Diff: `183` Dateien, `+16464/-22089` Zeilen
- Schwerpunkt: Generator, Client-Skripte, Probe, Panel, Transport, Build,
  Depot-Abfrage und Entfernen, Download-/Versionssuche sowie Tests und
  Dokumentation
- Sichere Prüfungen:
  - `python -m unittest discover -s tests -q`
  - `python bin/build/generate.py --selftest`

Keine GUI, kein Serverzugriff, keine Wartungsskripte und keine
produktiven opsi-Aufträge wurden ausgeführt. `bin/win/config.toml` wurde
nicht gelesen.

## Status der alten Befunde

| Befund | Status | Aktuelle Evidenz |
|---|---|---|
| B1 | behoben | `ofw-detect.opsiinc`: Eine abweichende gefundene Version setzt jetzt `OfwFailMsg` und beendet die Verifikation als Fehler statt als Warnung. |
| B2 | behoben | `ofw-core.opsiinc`: Bei Neustartblocker oder `reboot_policy=suppress` wird jetzt zusätzlich ein fataler Pending-Fehler gesetzt; der Marker bleibt erhalten. |
| B3 | behoben | `ofw-post.opsiinc` entfernt verwaltete alte Zieldateien vor dem Kopieren und prüft danach das Vorhandensein aller Nutzlastdateien. `setup.opsiscript` führt die Prüfung zusätzlich nach der Nachbearbeitung aus. |
| B4 | behoben | `uninstall.opsiscript`: Aufräumen läuft jetzt nur bei `OfwFailed=false` und `OfwSkipped=false`. Zusätzlich schützt `Sub_ofw_cleanup` in `ofw-uninstall.opsiinc` die Löschpfade selbst. |
| B5 | behoben | `ofw-detect.opsiinc`: Terminale Nachweisfehler setzen jetzt `Stage=failed`; Marker speichern zusätzlich KB-, Paket- und Ziel-Build-Identität. Ein geändertes Ziel beginnt als neuer Erstdurchgang. |
| B6 | behoben | `ofw-detect.opsiinc`: Mehrere passende DisplayName-Einträge werden in beiden Registry-Sichten gesammelt. Genau ein Treffer wird übernommen; Mehrdeutigkeit beendet die Erkennung als Fehler. |
| B9 | besteht | `bin/build/generate.py:979-1000`: Die Zyklusprüfung bildet keinen Graphen aus der effektiven Reihenfolge und den Aktionen. |
| B10 | behoben | `generate.py:1497-1540`: Gequotete Property-Argumente prüfen den Wert jetzt auf einen abschließenden Backslash und brechen vor der Installation ab. Unquotierte Argumente erhalten die Zusatzprüfung nicht. |
| B12 | behoben | `ofw-detect.opsiinc`: Der MSI-ProductCode wird jetzt in der 64-Bit- und der WOW6432Node-32-Bit-Sicht gesucht; der gefundene Schlüssel wird in derselben Sicht gelesen. |
| C7 | besteht | `bin/win/probe.py:304-316`: Gleiche Dateigröße wird weiterhin als Nachweis für die Herkunft des Herstellernamens verwendet. |
| D6 | besteht | `bin/win/panel_status.py:510-544`: Sortierschlüssel und Buchstabenvergleich behandeln Versionsbuchstaben uneinheitlich. |
| E11 | besteht | `bin/build/opsi-build.sh:99-102`: Mehrere parallele Aufträge können dieselbe temporäre Paketkopie verwenden. |

## Neue Befunde

### Minor

1. **Veraltete Beschreibung des Panelstarts** - behoben
   - Stelle: `docs/pakete-erstellen.md:2777-2780`
   - Fehler: Die Anleitung behauptet einen Serverabgleich bei jedem Panelstart.
   - Wirkung: Bedienungsanleitung und tatsächlicher Ablauf stimmen nicht überein.
   - Korrektur umgesetzt: Die Anleitung nennt jetzt den ersten Serverzugriff je
     Sitzung und Ziel als Zeitpunkt des Werkzeugabgleichs.

2. **Veralteter Build-Kommentar** - behoben
   - Stelle: `bin/build/depot-list.py:297-300`
   - Fehler: Der Kommentar beschreibt das Löschen eines Build-Verzeichnisses
     vor jedem Bau anders als den aktuellen Staging-/Austauschablauf.
   - Wirkung: Wartende oder zukünftige Änderungen können am falschen
     Ablaufpunkt eingreifen.
   - Korrektur umgesetzt: Der Kommentar beschreibt jetzt Staging und Austausch
     erst nach erfolgreicher Paketierung entsprechend `generate.py:1735-1755`.

Weitere neue Laufzeitdefekte wurden in den geprüften Änderungsschwerpunkten
nicht mit hinreichend belastbarem Beleg gefunden.

## Bekannte Verdachtsfälle

| Fall | Status | Evidenz |
|---|---|---|
| F1: rsync überträgt `config.toml` | behoben | Beim Review war `/bin/win/config.toml` ausgeschlossen. Seit der Umstellung schließt `transport.py` auch `/conf/config.toml` aus. |
| F2: Stage bleibt dauerhaft auf `awaiting-reboot` | im Code adressiert; Clientprüfung offen | `ofw-detect.opsiinc`: `Stage=failed` startet beim nächsten Durchlauf einen neuen Versuch; Marker werden an das Ziel gebunden. Der tatsächliche Fortsetzungsablauf nach Neustart wurde nicht auf einem Client geprüft. |
| F3: `sanitize_version()` erlaubt `-`, `_` oder zu lange Versionen | behoben | `generate.py:881-903` erlaubt am Ende nur Buchstaben, Ziffern und Punkte sowie die dokumentierte maximale Länge. |
| F4: `[proxy] no_proxy` wirkt nicht | behoben | `bin/win/ofwhttp.py:152-160,164-194` verarbeitet `no_proxy` über den lokalen Handler. |
| F5: Zwei Menüaktionen bleiben im laufenden Auftrag aktiv | behoben für die geprüften Aktionen | `tests/test_panel_safety.py:179-190` prüft den geschützten Busy-Zustand. |
| F6: Tk-Ausnahmen sind unter `pythonw` unsichtbar | nicht abschließend beurteilbar | `opsi_panel.py:317-328` schreibt den Fehler ins Panel-Log und zeigt einen Fehlerdialog. Die tatsächliche Sichtbarkeit unter `pythonw` wurde nicht geprüft. |
| F7: `depot-list.py` enthält toten Code und irreführende Meldung | behoben | Der ungenutzte `read_control()`-/Altformat-Parser und die Tests nur für diesen Code wurden entfernt. `main()` verwendet weiterhin `opsi-cli`; der Modultext beschreibt diesen aktiven Datenweg. |
| F8: Generator löscht Build-Verzeichnis vor Eingabeprüfung | behoben | `generate.py:1735-1755` verwendet ein Staging-Verzeichnis; das bisherige Build wird erst nach erfolgreicher Erzeugung ersetzt. |

## Testergebnisse

- Unit-Testlauf: `1571` Tests, `6` übersprungen, `9` fehlgeschlagen.
- Die fehlgeschlagenen Fälle betrafen Shell-Build-Aufrufe, bei denen unter
  Windows ein `/bin/bash`-Pfad mit einem Windows-Temp-Pfad nicht aufgelöst
  wurde. Damit sind diese Shell-Fälle nicht als erfolgreich verifiziert.
- Der gezielte Lauf `python -m unittest tests.test_depot_list -v` bestand mit
  `120` Tests.
- Generator-Selbsttest: `12/12` Installer-Typen bestanden.
- Zusätzlich wurden ResourceWarnings zu HTTPError-Objekten und einem nicht
  geschlossenen Panel-Log gemeldet.

Die Lizenzaussagen in `README.md` und `LICENSE.txt` stimmen mit
`GPL-3.0-or-later` überein. Produktdaten werden in diesem Bericht nicht
über die bereitgestellten Beispiele hinaus verallgemeinert.

## Noch offene Tests und Laufzeitverifikation

Die folgenden Tests fehlen noch für die offenen Codebefunde:

1. `test_dependency_cycle_uses_effective_order`: Zyklusprüfung mit
   `before`/`after` und den wirksamen Aktionen testen.
2. `test_equal_size_replacement_invalidates_vendor_filename`: Eine manuell
   ersetzte Datei gleicher Größe darf nicht weiter dem alten Herstellernamen
   zugeordnet werden.
3. Ein Versionssortiertest mit Buchstaben- und Zahlenbestandteilen muss
   sicherstellen, dass Sortierung und Vergleich dieselbe Ordnung verwenden.
4. `test_opsi_build_concurrent_same_package`: Parallele Einspielungen desselben
   Pakets dürfen keine gemeinsame temporäre Datei verwenden.

Zusätzlich offen, aber nicht als reiner Unit-Test lösbar:

- F2: staged update nach Neustart und fehlgeschlagener Prüfung auf einem
  isolierten opsi-Client durchführen und den Wiederholungsweg bestätigen.
- F6: Fehlerdialog und Logausgabe in einem tatsächlichen `pythonw`-Start
  prüfen.
- Die neun fehlschlagenden Shell-Build-Tests unter einer passenden
  Windows-/Bash-Konfiguration erneut ausführen.
- Installer-, Client- und Serverabläufe auf einem isolierten opsi-System
  durchspielen; diese Umgebung stand für das Review nicht zur Verfügung.

## Empfehlungen

1. B9: Zyklusprüfung an effektive Abhängigkeitsreihenfolge und Aktionen
   anpassen - mittel, mittel.
2. C7: Herkunft der Installerdatei belastbarer als nur über Dateigröße
   nachweisen - klein bis mittel, mittel.
3. D6: Sortierung und Versionsvergleich auf denselben Schlüssel umstellen -
   klein, gering bis mittel.
4. E11: Für jede Einspielung eine eigene temporäre Paketkopie verwenden und
   parallele Einspielung testen - klein, mittel.
5. F2 sowie die behobenen Clientbefunde auf einem isolierten opsi-Client
   einschließlich Neustart und Wiederholungsfall verifizieren - mittel,
   hoher Nutzen.
6. F6 unter `pythonw` prüfen und den vollständigen Shell-Build-Testlauf in
   einer kompatiblen Umgebung wiederholen.

## Nicht beurteilt

Nicht geprüft wurden ein echter opsi-Client, echte Installerläufe,
Server-/Depotabläufe, Netzzugriffe oder gemischter Zugriff auf Netzlaufwerke.
Der Neustart-/Wiederholungsweg (F2), die Tk-Fehleranzeige unter `pythonw` (F6)
und die betroffenen Shelltests bleiben deshalb unbestätigt.

## Assessment

**Nicht bereit - mit Fixes.** B9, C7, D6 und E11 sind noch offen. Zusätzlich
müssen die Client- und Laufzeitpfade, insbesondere F2 und F6, sowie die
fehlgeschlagenen Shelltests in einer geeigneten Umgebung verifiziert werden.
