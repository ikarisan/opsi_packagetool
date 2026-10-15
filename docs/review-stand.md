# Review-Stand und Einstieg fuer die Fortsetzung

Stand: 15.10.2026, Abschluss der zweiten Robustheitstranche.
Arbeitsbranch: `code-review`. Kein Push und keine Produktionsfreigabe.

## Morgen hier beginnen

1. Diese Datei und die [Gesamtbilanz](review-aenderungsvorschlaege.md#zweite-tranche-auftragsbesitz-vorpruefung-und-teilzustaende)
   lesen. Die Berichte [A](review-teil-a.md), [B](review-teil-b.md),
   [C](review-teil-c.md), [D](review-teil-d.md) und [E](review-teil-e.md)
   enthalten auch historische Erstbefunde. Einen dort beschriebenen Fehler
   nicht ohne Abgleich mit der Umsetzungsbilanz erneut als offen behandeln.
2. Branch, `git status --short` und die letzten Commits kontrollieren.
   Spaetere fremde Aenderungen nicht zuruecksetzen.
3. Den naechsten Arbeitsumfang mit dem Nutzer festlegen. Die drei zuletzt
   ausgewaehlten Schwerpunkte sind umgesetzt und getestet; die unten genannten
   Restpunkte sind keine bereits beauftragte weitere Umsetzung.
4. Einen konkreten Fehler offline reproduzieren, gezielt korrigieren und
   denselben Fall danach pruefen. Keine erneute pauschale Komplettanalyse
   und keine produktiven Aktionen ohne ausdrueckliche Freigabe.

## Erledigt und gespeichert

### Erste Tranche: Korrekturen je Reviewteil

Die folgenden Commits bilden die Ausgangsbasis der zweiten Tranche:

| Teil | Commit | Inhalt |
|---|---|---|
| A | `18870c7` | TOML-Einzelwertaenderung semantisch pruefen und atomar schreiben |
| B | `7e5113a` | Build vorbereiten, alten Stand bei Fehler erhalten, Versionen validieren |
| C | `ef2af7b` | MSU-Uebernahme vorbereiten und Produktanlage gegen fremdes Cleanup absichern |
| D | `7df419f` | Tk-Fehler sichtbar machen, Menues sperren, konfiguriertes no_proxy beachten |
| E | `5f63e30` | Server-IDs, Transport, Entfernen und Paketabruf absichern |

Details, Grenzen und fruehere Messungen stehen in der Gesamtbilanz.

### Zweite Tranche: zuletzt vom Nutzer ausgewaehlte Schwerpunkte

**Panel: eindeutiger Auftragsbesitz**

- Alle schreibenden Dialogaktionen und asynchronen Hauptfensterauftraege
  einschliesslich Start-Werkzeugabgleich erhalten eine Auftragskennung.
- Nur der aktive Besitzer darf freigeben. Fremde, verspaetete und
  kennungslose Abschluesse werden protokolliert verworfen.
- Bereits geoeffnete Dialoge muessen vor der Uebernahme einen Auftrag erwerben.
- Schliessen des Download-Dialogs beendet nicht vorzeitig die Sperre.
  Ergebnisabholung und Abschluss laufen weiter; geschlossene Widgets werden
  nicht mehr aktualisiert.
- Hintergrundausnahmen und Threadstartfehler geben den richtigen Besitzer frei.

Wichtige Stellen: [Hauptfenster](../bin/win/opsi_panel.py),
[Dialogumgebung](../bin/win/panel_widgets.py) und
[Download-Dialog](../bin/win/panel_downloadurl.py).

**Einheitliche fachliche Vorpruefung**

- [Generator](../bin/build/generate.py), [Review](../bin/win/review.py),
  [Download](../bin/win/fetch.py), [Analyse](../bin/win/probe.py) und
  [Uebersicht](../bin/win/panel_status.py) teilen die Konfigurationsvorpruefung.
- Falsche Tabellentypen, ungueltige boolesche Werte und aeussere Leerzeichen
  im Installerpfad werden explizit abgelehnt statt unterschiedlich gedeutet.
- Das Review verwendet den wirksamen Erkennungsmodus des Generators.
  KB-Nummern werden entsprechend normalisiert.
- Eine Analyse gilt nur bei passendem Dateinamen und passender Groesse als
  aktuell. Erforderliche Produktversionen werden nicht aus der Analyse geraten.
- Die [MSU-CLI](../bin/win/msuimport.py) unterstuetzt `--kb`. Zielangaben
  stammen nur aus der ersten Datei oder expliziten Argumenten, nicht
  ersatzweise aus Checkpoints. Explizites KB-Ziel wird nicht durch eine
  abgeleitete Buildnummer ueberstimmt.

**Teilerfolge und unbekannte Zustaende**

- Der [Runner](../bin/win/panel_runner.py) erfasst abgeschlossene Schritte,
  unbearbeitete Produkte und moegliche Serveraenderungen getrennt.
  Bereits erzielte lokale Erfolge bleiben auch bei spaeterem Abbruch sichtbar.
- Unbearbeitete Produkte sind keine behaupteten Erfolge; die CLI liefert
  auch in diesem Fall Exit 1.
- Moegliche Serveraenderungen fuehren nach Teilfehlern zur Statusabfrage.
  Nach ausdruecklichem Abbruch erfolgt stattdessen Cacheinvalidierung ohne
  neue SSH-Verbindung.
- Die [Tabelle](../bin/win/panel_table.py) behaelt bekannte Server-IDs bei
  unbekanntem Stand, aber nicht deren alte Versionsbehauptungen.
- Herstellerfehler zaehlen als unbekannt. Letzte bekannte Versionen bleiben
  mit Fragezeichen sichtbar. Eine versionierte Download-Adresse allein
  beweist keine Aktualitaet.

### Zusaetzlich mitgesicherter vorhandener Arbeitsstand

Auf ausdruecklichen Wunsch, alles zu committen, werden die bereits vorher
vorhandenen Produktaenderungen einschliesslich der neuen Paint.NET-Pruefdatei
separat von den Robustheitskorrekturen gespeichert. Auch der vorhandene
[urspruengliche Review-Prompt](copilot-review-projekt.md) wird aufgenommen.
Diese Produktaenderungen wurden nicht im Rahmen der zweiten Tranche erzeugt.
Die unten genannten Tests sind keine Freigabe ihrer Installer oder
Herstellerdaten.

## Letzter verifizierter Pruefstand

Die letzten Codeaenderungen wurden vor dem Speichern dieser Uebergabe
auf beiden Systemen erfolgreich geprueft. Danach kamen nur Dokumentation
und Git-Sicherung hinzu.

| Umgebung | Ergebnis |
|---|---|
| Windows, Python 3.14 | 670 Tests erfolgreich, keine Skips |
| WSL 2, Ubuntu 24.04.4, Python 3.12.3 | 649 Faelle: 644 erfolgreich, fuenf Windows-spezifische Skips |
| Generator-Selbsttest | Auf beiden Systemen 12/12 Installertypen erfolgreich, Exit 0 |
| Windows-Tk | Zehn isolierte Download-Dialogtests und 14 Tabellentests erfolgreich; kein Panelstart |
| WSL-Bash | Drei reale Buildtests in Wegwerf-Repositories sowie Bash-Syntaxpruefung erfolgreich |
| Weitere Kontrollen | Betroffene Python-Module auf Syntax geprueft; Pylance fuer Panel, Runner und Dialogumgebung ohne Fehlerdiagnosen |

24 neue Regressionstestmethoden sowie angepasste vorhandene Dialogfixtures.
Die konkreten Kernfehler wurden vor der Korrektur reproduziert; neue
API-Tests decken zusaetzlich den eingefuehrten Auftragsvertrag ab.

Wichtige Tests: [Vorpruefung](../tests/test_preflight_safety.py),
[Panel-Sicherheit](../tests/test_panel_safety.py),
[Runner und Depot](../tests/test_depot_list.py),
[Download-Dialog](../tests/test_downloadurl.py) und
[Tabelle](../tests/test_panel_table.py).

Die Zahlen betreffen eine gezielte Auswahl, **nicht** einen vollstaendigen
Lauf von `python -m unittest discover -s tests -q`. Netzwerkzugriffe und
Lesen der echten lokalen Geheimkonfiguration waren im gemeinsamen
Testprozess gesperrt. Der Prueftreiber liegt ausserhalb des Repositories im
persistenten Copilot-Sitzungsordner
`c0e82c9e-bbbf-4690-aa9c-e4c6a7eb1153`, unter
`files\validate_next_tranche.py`. Er enthaelt die Auswahl und Schutzvorkehrungen
fuer Windows und WSL; nicht durch einen ungeschuetzten Discovery-Lauf ersetzen.

Vor dieser Tranche wurde der echte Server ausschliesslich lesend geprueft:
72 Produkte und sieben installierte opsi-client-agent-Zuordnungen wurden
von den bestehenden Parsern korrekt verarbeitet. Windows-SSH funktionierte,
WSL-SSH hatte keine Route zum Server. Das ist kein Build-, Transfer- oder
Installationstest. In der zweiten Tranche gab es keinen Serverzugriff.

## Weiterhin offen

Die folgende Liste ist eine Auswahl der wichtigsten verbleibenden Arbeiten,
keine Aussage, dass alle anderen Erstbefunde bereits behoben sind.

| Bereich | Offener Punkt / Grenze |
|---|---|
| Client, Teil B | Installation, Erkennung, Neustartfortsetzung und Deinstallation brauchen isolierte opsi-Clienttests. Der Nutzer kann diese aktuell nicht bereitstellen; Clientskripte blieben unveraendert. Insbesondere B1-B6/B12 nicht als behoben markieren. |
| Weitere Modell-/Generatorregeln | Unter anderem Abhaengigkeitsrichtung B9, Herstellerargumentparser B10, opsi-Literale B11 und externe Payloadquelle B13; noch keine umfassende gemeinsame Fachvalidierung. |
| Weitere TOML-Schreibwege | Unter anderem `set_dependencies` und Shell-`--bump`; nicht jede gueltige TOML-Schreibweise ist editierbar. Echte Mehrprozesssperren fehlen. |
| MSU/Produktanlage, Teil C | C6 unvollstaendige Vorlagenkodierung mit sicherer Ablehnung, C7 veraltete Herkunft bei gleicher Groesse, C8 GUI-Zielraten. CLI-Zielzuordnung wurde korrigiert, GUI-Zielraten nicht. |
| Panel, Teil D | D6 Sortierung, D7 Logausfall/Mehrprozesslogs, D8 synchrone Pruefadresssuche. |
| Server, Teil E | E3 Archiv-Sync ist noch kein konsistenter Spiegel; E11 paralleles Einspielen nicht korrigiert. |
| Gesamtpruefung | Vollstaendige Panelbedienung, produktive Transfer-/Buildablaeufe, Clientintegration und vollstaendiger Dokumentationsabgleich stehen aus. |

Sinnvolle naechste, ohne Client moegliche Arbeitspakete sind konsistenter
Archiv-Sync, asynchrone Pruefadresssuche oder robuste Mehrprozessprotokolle.
Vor einer Umsetzung Umfang und gewuenschtes Verhalten festlegen; bei
Serveraktionen eine gesonderte Freigabe einholen.

## Unveraenderte Arbeitsgrenzen

- Die echte lokale Geheimkonfiguration unter `bin\win\config.toml` niemals
  lesen, ausgeben oder committen. Zulaessige Schluessel stehen in der
  [Beispielkonfiguration](../bin/win/config.example.toml).
- [Panel](../bin/win/opsi_panel.py), den Panelstarter und
  [sync.ps1](../bin/win/sync.ps1) nicht starten: Sie koennen beim Start produktive
  Werkzeuge synchronisieren. Keine maintenance-Werkzeuge ausfuehren.
- Kein Netz, kein SSH und keine produktive Aenderung ohne neue Freigabe.
  Die fruehere lesende Serverfreigabe war keine Schreibfreigabe.
- Keine neuen Abhaengigkeiten, kein Wechsel des Produktformats, kein
  pauschaler Umbau und keine neue SHA256-Pflicht.
- Produktdaten sind Beispiele, kein Beweis fuer allgemeines Programmverhalten.
- Bei Rollbackfehlern eine verbliebene Sicherung nicht loeschen. Erst den
  gemeldeten Wiederherstellungspfad pruefen und den alten Stand sichern.
