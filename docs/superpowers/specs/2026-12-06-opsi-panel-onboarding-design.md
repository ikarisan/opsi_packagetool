# Entwurf: README und Einstieg ins opsi Panel

## Ziel und Anlass

Das Root-README soll opsi-Serverbetreibern, die das Projekt noch nicht kennen, schnell
vermitteln, was das opsi Panel für sie leistet und wie sie zu einem ersten Ergebnis kommen.
Der Einstieg führt vom Klonen des Repositorys bis zum Bau eines Notepad++-Pakets auf dem
opsi-Server, ohne dass man sich erst durch zahlreiche Dokumente orientieren muss.

## Umfang

- Das Root-README wird eine kompakte, zweisprachige Projekt-Landingpage: Nutzen, typische
  Einsatzfälle, Voraussetzungen und ein klarer Einstiegspfad.
- Eine neue, kompakte Schritt-für-Schritt-Anleitung beschreibt den ersten Paket-Bau mit
  Notepad++ bis zum Server-Build. Sie verweist für Sonderfälle und ausführlichere Erklärungen
  auf die bestehende Paketanleitung.
- Die weiterhin nützlichen Architektur- und Testdetails werden aus dem README in eine
  Entwicklerreferenz verschoben, nicht in den normalen Einsteigerpfad gestellt.
- Ein Mermaid-Ablaufdiagramm zeigt die beteiligten Stationen. Neue Screenshots sind nicht
  vorgesehen; im Repository gibt es derzeit keine passenden Bilddateien.

```text
Klon → Windows-Panel → Notepad++-Installer analysieren → opsi-Server → Paket bauen
```

## Nicht-Ziele

- Keine Änderung an Panel, Paketformat, Build-Ablauf oder Voraussetzungen.
- Kein vollständiger Ersatz der bestehenden Paketanleitung und keine Anleitung bis zum
  Testclient: Der definierte erste Erfolg ist ein auf dem Server gebautes Paket.
- Keine Kürzung oder Umschreibung der fachlichen Spezialdokumente.

## Ansätze

1. **Nur das README kürzen und auf die bestehende Paketanleitung verlinken.** Das vermeidet
   neue Dokumente, lässt den Einstieg aber in eine sehr umfangreiche Anleitung springen.
2. **Gewählt: README als Landingpage plus kompakter Erstpaket-Schnellstart.** Das gibt neuen
   Nutzern einen zusammenhängenden Weg, während die bestehende Anleitung die ausführliche
   Referenz bleibt. Der zusätzliche Inhalt wird begrenzt, indem der Schnellstart Details
   verlinkt, statt sie zu duplizieren.
3. **Den vollständigen Notepad++-Ablauf ins README übernehmen.** Das würde die README wieder
   zur langen Anleitung machen und verfehlt das Ziel einer schnellen Projektübersicht.

## Vorgesehene Dateien und offene Umsetzung

- `README.md`: auf Nutzen, Zielgruppe, Voraussetzungen, Schnellstart-Einstieg und Verweise
  reduzieren; Deutsch und Englisch beibehalten.
- `docs/erste-schritte.md`: den geführten Weg vom Klon über Einrichtung und Panel bis zum
  Notepad++-Server-Build beschreiben.
- `docs/entwicklung.md`: relevante Architektur- und Testinformationen aus dem bisherigen
  README für Mitwirkende bündeln.
- `docs/README.md`: die neuen Einstiegspunkte im Dokumentationsindex aufführen.

Der Umsetzer entscheidet die genaue Textlänge und Gliederung. Aussagen zu Plattformen,
Voraussetzungen und Funktionen müssen mit dem aktuellen Projektstand übereinstimmen.
