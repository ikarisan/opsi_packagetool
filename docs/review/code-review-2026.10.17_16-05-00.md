# Code-Review: offene Punkte

Stand: 17.10.2026, 16:05 Uhr, `main` bei `5472f79`.

> **Nachgesehen am 03.11.2026** bei `84dd31b`: Seit dem Review-Stand haben sich von den
> betroffenen Dateien nur `generate.py`, `panel_status.py` und `archive_sync.py` geändert,
> an anderen Stellen. Alle Punkte unten bestehen unverändert. Die Commit-IDs sind seit der
> Bereinigung der Git-Historie (Oktober 2026) neu: `5472f79` hieß vorher `f06e611`.

Diese Datei führt **nur noch auf, was offen ist**. Alles andere aus dem Review vom 15. und
16.10.2026 ist umgesetzt und durch Tests abgesichert (1 133 Tests, 5 übersprungen wegen
fehlender Rechte für symbolische Links unter Windows; Generator-Selbsttest 12/12 Typen).

Die ausführlichen Berichte (Teil A bis E, Gesamtbilanz, Statusdateien) sind entfernt. Sie
stehen in der Git-Geschichte, etwa:

```bash
git show 5472f79:docs/review-teil-b.md
```

Die Befundnummern (B1, C7, …) sind die aus diesen Berichten. Jeder Punkt unten wurde am
17.10.2026 gegen den aktuellen Code nachgesehen: Die beschriebene Stelle besteht noch.

---

## 1. Offene Fehler

### Client-Logik (opsi-script, `common/CLIENT_DATA/`)

Die Clientskripte sind seit dem Review **unverändert**. Die Befunde stammen aus dem Lesen
des Codes, nicht aus einem Lauf auf einem Client. Bewusst so belassen: Änderungen an der
Client-Logik erst, wenn sie sich auf einem isolierten opsi-Client prüfen lassen (siehe
Abschnitt 3). Bis dahin keinen dieser Punkte als behoben markieren.

| Nr. | Schwere | Stelle | Was passiert | Richtung der Korrektur |
|---|---|---|---|---|
| B1 | kritisch | `ofw-detect.opsiinc`, Nachprüfung nach der Installation | Verlangt ist 2.0, vorhanden 1.0, `overinstall` aktiv; der Installer meldet 0 und ändert nichts. Die abweichende (oder unlesbare) Version wird nur gewarnt, der Marker für 2.0 wird trotzdem geschrieben. | Fehlenden oder abweichenden Versionsnachweis als Fehler behandeln; zulässige Abweichungen ausdrücklich erlauben. |
| B2 | kritisch | `ofw-core.opsiinc`, `Sub_ofw_warn_unfinished` | MSU-/BIOS-Update ist nur bereitgestellt, `reboot_policy = "suppress"` oder ein Neustartblocker verhindert den Neustart. Das Skript endet normal, obwohl der Zielstand nicht nachgewiesen ist. Der Widerspruch zwischen `docs/windows-11-updates.md` (zweiter Lauf „gegeben“) und `docs/dell-bios-updates.md` (offene Frage) ist seit 03.11.2026 behoben: beide nennen die Frage offen. | Unbestätigten Zustand nicht als Erfolg abschließen und die spätere Nachprüfung sichern, ohne die Neustartunterdrückung zu umgehen. |
| B3 | kritisch | `ofw-detect.opsiinc` (Payload-Prüfung), `ofw-post.opsiinc` | Ersetzen einer vorhandenen Zieldatei scheitert, die alte Datei bleibt liegen und besteht beim Typ `files` die Nachprüfung (geprüft wird nur „existiert“). Bei anderen Typen wird Zusatz-Payload sogar erst nach der Verifikation kopiert. | Kopierfehler als Fehler übernehmen, Zusatz-Payload nach dem Kopieren prüfen. Keine SHA256-Prüfung. |
| B4 | hoch | `uninstall.opsiscript`, Aufruf `Sub_ofw_cleanup` | Vorprüfung oder Deinstallation scheitert, die konfigurierten Aufräumpfade und Registry-Schlüssel werden trotzdem gelöscht (`delete -sf`). | Aufräumen nur nach erreichtem Deinstallationszustand. |
| B5 | hoch | `ofw-detect.opsiinc`, Zustand `awaiting-reboot` | Nach endgültig gescheiterter Nachprüfung bleibt der Marker auf `awaiting-reboot`. Jeder neue setup-Auftrag prüft nur erneut, installiert aber nicht neu – auch nicht bei einer neuen Paketversion, weil der Marker nicht an Version und Ziel gebunden ist. (Rest des früheren Verdachtsfalls F2; der Erfolgspfad ist korrigiert.) | Endgültigen Fehler von offener Nachprüfung unterscheiden, Wiederholungsweg festlegen, Paket- und Zielidentität im Marker prüfen. |
| B6 | hoch | `ofw-detect.opsiinc`, DisplayName-Suche und Versionsbefehl | Trifft das DisplayName-Muster mehrere Einträge, bestimmt der zuerst aufgezählte Version und Deinstallation; die zweite Registry-Sicht entfällt dann. Der Versionsbefehl nimmt nur die erste Ausgabezeile (`takeString(0, …)`). | Kandidaten sammeln, genau einen Treffer verlangen, bei Mehrdeutigkeit mit Kandidatenliste abbrechen. |
| B12 | mittel | `ofw-detect.opsiinc`, Erkennung über ProductCode | Der MSI-ProductCode wird nur in der 64-Bit-Sicht der Registry gesucht. Eine 32-Bit-MSI, die nur über den ProductCode erkannt wird, gilt als nicht installiert. | ProductCode in beiden Sichten prüfen und den gefundenen Schlüssel zum Auslesen verwenden. |

### Generator (`bin/build/generate.py`)

| Nr. | Schwere | Stelle | Was passiert | Richtung der Korrektur |
|---|---|---|---|---|
| B9 | mittel | `check_dependency_cycle()` | A verlangt B `before`, B verlangt A `after` – beides heißt „B vor A“. Die Prüfung kennt weder Richtung noch Aktion und meldet trotzdem einen Ring; der Fehlertext empfiehlt sogar `after`, was die Prüfung gar nicht berücksichtigt. Bestätigt durch Ausführen. | Graph nach effektiver Reihenfolge und beteiligten Aktionen bilden. Im Review als nächste Generatoraufgabe empfohlen. |
| B10 | mittel | Property-Argumente (`render_property_args`, `$OfwPropArg$`) | `/DIR="{property:dest}"` mit einem Wert wie `C:\Program Files\App\` endet auf `\"` – bei der Windows-Argumentzerlegung maskiert das das schließende Anführungszeichen und verschluckt den folgenden Parameter. Bestätigt für die native Zerlegung (`CommandLineToArgvW`), **nicht** für jeden Herstellerparser (kein echter Inno-Lauf). | Keine universelle Escape-Regel annehmen. Bis die Auswertung je Installertyp geklärt ist, problematische Kombinationen (Wert endet auf `\` innerhalb von Anführungszeichen) ablehnen. |

### Analyse (`bin/win/probe.py`)

| Nr. | Schwere | Stelle | Was passiert | Richtung der Korrektur |
|---|---|---|---|---|
| C7 | mittel | `probe.py`, Herkunftsname (`vendor_filename_size == size`) | Wird der Installer von Hand durch eine **gleich große** andere Datei ersetzt, gilt der alte Herstellername weiter und liefert den Versionsvorschlag der alten Datei. Bestätigt durch Ausführen. | Größe nicht als Herkunftsnachweis werten. Nicht über den Beschaffungsweg bestätigte Ersetzung: Namen verwerfen oder als unbestätigt kennzeichnen; keine automatische Versionsübernahme daraus. |

### Panel (`bin/win/panel_status.py`)

| Nr. | Schwere | Stelle | Was passiert | Richtung der Korrektur |
|---|---|---|---|---|
| D6 | niedrig | Sortierschlüssel der Versionsspalten | Beim Vergleichen zählen Buchstaben, beim Sortieren werden sie entfernt: `1.2a` und `1.2b` sortieren gleich, `1.2rc10` gegen `1.2rc2` sortiert entgegengesetzt zum Vergleich. Bestätigt durch Ausführen. | Einen gemeinsamen Schlüssel für Vergleich und Sortierung. Die Ordnung für Buchstaben vorher festlegen, nicht pauschal SemVer annehmen. |

### Server (`bin/build/opsi-build.sh`)

| Nr. | Schwere | Stelle | Was passiert | Richtung der Korrektur |
|---|---|---|---|---|
| E11 | mittel (zurückgestellt) | Einspielen, `kopie="/tmp/$(basename "$paket")"` | Zwei Prozesse spielen dasselbe Paket ein und benutzen dieselbe Datei in `/tmp`; einer kann die Kopie des anderen überschreiben oder löschen. Nur gelesen, kein Parallelversuch. Bewusst niedrig priorisiert: Gleichzeitige Aufträge aus Panel und CLI sind im vorgesehenen Betrieb sehr unwahrscheinlich. | Je Aufruf ein eigenes Verzeichnis mit `mktemp -d` und geregeltem Aufräumen. |

---

## 2. Bekannte Grenzen

Keine Fehler im engeren Sinn, sondern bewusst offen gelassene Grenzen der Korrekturen. Wer
eine davon schließen will, braucht eine eigene Entscheidung.

- **`product.toml` schreiben:** Jede einzelne Schreiboperation ist geprüft und atomar, aber
  es gibt keine Transaktion über einen ganzen Dialog und keine Sperre zwischen mehreren
  Prozessen. Eine bemerkte zwischenzeitliche Änderung blockiert die Übernahme, ersetzt aber
  keine Sperre. Nicht jede gültige TOML-Schreibweise ist bearbeitbar; solche Dateien werden
  absichtlich abgelehnt statt umgeschrieben.
- **Archiv-Abgleich (`archive_sync.py`):** Die Sperre koordiniert weder rsync noch manuelle
  Schreiber noch E11. Keine stromausfallsichere Mehrdatei-Transaktion. Verwaiste Sperren und
  zurückbehaltene Sicherungen werden nicht automatisch aufgeräumt; bei einem Rollback-Fehler
  zuerst den gemeldeten Sicherungspfad prüfen.
- **Transportwahl:** `transport = "auto"` prüft, ob rsync vorhanden ist, nicht, ob der Server
  aus WSL erreichbar ist. Ein rsync-Fehler wechselt nicht von selbst auf den Archivweg.
  Abhilfe ist `wsl_source_ip` oder ausdrücklich `transport = "scp"`.
- **Dialoge:** Schließen bricht einen laufenden HTTP-Abruf nicht hart ab; er läuft bis zu
  seiner Zeitgrenze weiter, sein Ergebnis wird verworfen.
- **Protokoll:** kein `fsync`, keine Größenobergrenze. Windows- und POSIX-Sperren sind
  getrennt geprüft, nicht ihr gemischter Zugriff auf ein Verzeichnis oder Netzlaufwerke.
- **Generator:** Keine Sperre gegen Änderungen an den Quelldateien während eines Builds;
  kein Nachweis mit einem echten opsi-Parser.

---

## 3. Noch nie geprüft

- **Client-Integration:** Installation, Erkennung, Fortsetzung nach Neustart und
  Deinstallation auf einem isolierten opsi-Client. Voraussetzung für jede Korrektur von
  B1–B6 und B12. Steht derzeit nicht zur Verfügung.
- **Vollständige Panelbedienung** von Hand; geprüft sind isolierte Tk-Fälle und das kopflose
  Auslösen aller Knöpfe und Menüpunkte.
- **Produktive Abläufe:** Übertragen, Bauen und Einspielen auf dem Server mit echten
  Produkten. Geprüft wurden nur synthetische Fälle, schreibend ausschließlich in einem
  isolierten, danach entfernten Verzeichnis.
- **Vollständiger Abgleich der Dokumentation** mit dem Code: `docs/pakete-erstellen.md` und `docs/` am
  03.11.2026 abgeglichen, `README.md` steht noch aus.

---

## 4. Offene Verbesserungsvorschläge

Aus den Abschnitten „Verbesserungen“ der Berichte, soweit nicht umgesetzt. Aufwand und
Nutzen sind die Schätzungen aus dem Review.

| Vorschlag | Aufwand | Nutzen | Stand |
|---|---|---|---|
| `read_control()` und den alten Dateisystem-Parser in `depot-list.py` entfernen oder bewusst wieder anschließen; der Modulkopf beschreibt noch eine vom opsi-Dienst unabhängige Dateisystemliste, `main` nutzt aber `opsi-cli` (Rest von F7). | klein | mittel | nachgesehen: Funktion besteht, nur noch von Tests benutzt |
| Tote Variable `version` in `newproduct.render_toml()` entfernen (beide Zweige ergeben `""`, der Wert wird nicht verwendet). | klein | gering | nachgesehen: besteht |
| Den kopflosen TOML-Bearbeitungskern aus `review.py` (≈2 900 Zeilen) in ein eigenes Modul herauslösen. | mittel | hoch | offen |
| Wirksame Versionsquelle, Erkennungsmodus und Aktualität der Analyse an **einer** Stelle bestimmen statt in Generator, Review und Statusanzeige getrennt. | mittel | hoch | teilweise: gemeinsame Vorprüfung `configuration_errors()` und `product_version()` vorhanden |
| `build()` entlang der vorhandenen Aufgaben weiter aufteilen, damit Vorbereitung und Ausgabe einzeln prüfbar sind. | mittel | mittel | teilweise: `_build()` mit eigenem Build-Verzeichnis |
| Installertyp-Tabelle und Dokumentation (`docs/pakete-erstellen.md` 11.2) maschinell abgleichen. | klein | mittel | offen |
| Fehlerkontext im Generator vereinheitlichen: Produkt, Abschnitt, Schlüssel und Abhilfe in jeder Meldung. | klein | mittel | teilweise (Literale nennen jetzt ihren Kontext) |
| Abhängigkeitsdateien je Build-Lauf nur einmal lesen. | klein | gering | offen, Zeitgewinn nicht gemessen |
| Produktliste je Auffrischen einmal einlesen statt TOML und Verzeichnisse im Hauptfaden mehrfach zu lesen. | mittel | mittel | offen, Zeitgewinn nicht gemessen |
| Fehler beim Vorbereiten und beim Übernehmen (MSU-Import) in der Meldung unterscheiden: alter Bestand unverändert oder Wiederherstellung nötig. | klein | mittel | laut Review offen, nicht neu geprüft |

---

## 5. Leitplanken für die Fortsetzung

- `conf/config.toml` und die gegebenenfalls noch vorhandene `bin/win/config.toml` nicht
  lesen (mögliche Zugangsdaten); zulässige Schlüssel stehen in `conf/config.example.toml`.
- Panel, die Starter `opsi_panel.pyw` im Projektwurzelverzeichnis und in `bin/win/` sowie
  `sync.ps1` nicht für Tests starten. Panel-Aufträge können Werkzeuge mit dem produktiven
  Server abgleichen. Nichts aus `maintenance/` ausführen.
- Den Server `192.168.201.6` nur nach ausdrücklicher Freigabe ansprechen, schreibend nur in
  isolierten, danach entfernten Testverzeichnissen.
- Keine neuen Abhängigkeiten, kein anderes Format für `product.toml`, keine
  SHA256-Pflicht für Installer, kein Produktwissen im Code.
- Einen Fehler zuerst offline reproduzieren, gezielt korrigieren, denselben Fall danach
  prüfen.

Der Prompt für ein weiteres Review liegt daneben: `copilot-review-projekt.md` (Programmlogik,
ganzes Projekt).
