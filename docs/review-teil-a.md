# Review Teil A - Datenmodell und seine Leser

> Nachpruefung am 15.10.2026: Erste priorisierte Korrekturen umgesetzt.
> Der urspruengliche Befundstand folgt unten; den aktuellen Stand beschreibt
> der Abschnitt "Korrekturen und Nachpruefung".
> Am 16.10.2026 wurden die verbliebenen Produkt-TOML-Schreibwege abgesichert;
> aktueller Nachtrag im Schlussabschnitt "Gemeinsame TOML-Schreibabsicherung".

Stand: 2026-10-15. Lesende Untersuchung; keine Programm- oder Produktdateien
geaendert. Dieser Bericht wurde anschliessend auf ausdruecklichen Wunsch angelegt.
Keine Fenster, Wartungsskripte, Netzwerk- oder Serverzugriffe; die echte
`bin/win/config.toml` wurde nicht gelesen.

## Gesamturteil

Die groesste Schwachstelle ist das Zurueckschreiben: Gueltiges TOML kann dabei
ungueltig werden oder unbeabsichtigt andere Werte verlieren. Bestaetigungspruefung,
Bau und Statusanzeige deuten ausserdem einige Angaben unterschiedlich.
Die Befunde wurden mit echten Funktionen und synthetischen Eingaben im
Arbeitsspeicher nachvollzogen. Dateioperationen der Reproduktionen waren durch
Speicherpuffer ersetzt, Python-Bytecode-Ausgabe war abgeschaltet.

Gepruefte Leser: `generate.py`, `review.py`, `probe.py`, `versioncheck.py`,
`downloadurl.py`, `fetch.py`, `newproduct.py`, `panel_status.py`.
Produktbeispiele wurden nicht als Beweis fuer allgemeines Codeverhalten verwendet.
Zeilennummern beziehen sich auf den untersuchten Stand.

## Fehler

### A1 [kritisch] review.py:2762 - Abschnittskommentare und quotierte Schluessel

Was passiert: Hinter `[other] # Kommentar` betrachtet `set_value()` die vorherige
Sektion weiterhin als aktiv. Beim Setzen von `source.type` kann deshalb
`other.type` ueberschrieben werden; dessen urspruenglicher Wert geht verloren.
Eine Zielsektion `[source] # Kommentar` wird nicht erkannt und ein zweites Mal
angehaengt. Ein vorhandener Schluessel `"name"` wird nicht erkannt und als `name`
doppelt angelegt. Die letzten beiden Faelle erzeugen ungueltiges TOML.

Beleg aus [review.py](../bin/win/review.py):

```python
if trimmed.startswith("[") and trimmed.endswith("]"):
    ...
    in_section = (trimmed == target)
```

Der Schluesselvergleich in Zeile 2750 erkennt nur unquotierte Schluessel.
Ausgefuehrt: `source.type = "generic"` aenderte tatsaechlich `other.type`.
Beim kommentierten Zielabschnitt meldete `tomllib` danach
`Cannot declare ('source',) twice`.

Sicherheit: bestaetigt, ausgefuehrt und Ergebnis mit `tomllib` gelesen.

Vorschlag: Abschnittskoepfe inklusive Kommentaren und quotierten Namen erkennen.
Vor dem Schreiben das Ergebnis parsen und ausschliesslich die beabsichtigte
semantische Aenderung zulassen. Nicht unterstuetzte Schreibweisen ausdruecklich
ablehnen, statt sie falsch zu bearbeiten.

### A2 [kritisch] review.py:2760 - Suche laeuft durch fremde mehrzeilige Werte

Was passiert: Enthaelt `product.advice` eine Zeile `name = "Beispiel"`, ersetzt
eine Aenderung von `product.name` diese Zeile im Hinweistext. Der echte Name bleibt
unveraendert. Ausserdem ersetzt die Funktion bei mehrzeiligen Listen nur deren
Anfangszeile, sodass alte Listeneintraege und die schliessende Klammer stehen
bleiben. Ein gueltiges escaptes `\"""` innerhalb eines mehrzeiligen Basic-Strings
wird faelschlich als Stringende behandelt.

Beleg aus [review.py](../bin/win/review.py):

```python
for index, line in enumerate(lines):
    ...
    if key_pattern.match(line):
```

Die Suche ueberspringt keine fremden Werte als Einheit. `_end_multiline()`
(Zeile 2702) kennt nur dreifache Anfuehrungszeichen, keine Arrayklammern und keine
Escape-Regeln. Alle drei Varianten wurden ausgefuehrt: unbeabsichtigte Aenderung
von `advice` beziehungsweise anschliessender TOML-Parserfehler.

Sicherheit: bestaetigt, ausgefuehrt.

Vorschlag: Vollstaendige Wertgrenzen mit Stringzustand, Escapes und Arrayklammern
erkennen; zusaetzlich semantische Vorabpruefung wie bei `set_blocks()`.

### A3 [kritisch] review.py:581 - Kommas zerlegen Aufraeumpfade

Was passiert: Ein vorhandener Pfad `C:\Vendor, Inc\App` erscheint als
kommaseparierter Text. Wird `C:\Other` ergaenzt und uebernommen, stehen danach
drei Elemente in `cleanup.paths`: `C:\Vendor`, `Inc\App`, `C:\Other`.
Damit aendert sich die gespeicherte Aufraeumanweisung. Eine tatsaechliche
Loeschung auf einem Client wurde nicht ausgefuehrt.

Beleg aus [review.py](../bin/win/review.py):

```python
if kind in ("liste", "features"):
    return [part.strip() for part in text.split(",") if part.strip()]
```

`cleanup.paths` verwendet im Feldkatalog die Art `liste`.
Der vollstaendige `apply()`-Durchlauf wurde im Speicher ausgefuehrt und das
Ergebnis erneut geparst.

Sicherheit: bestaetigt, ausgefuehrt.

Vorschlag: Aufraeumpfade wie Registry-Pfade mit Katalogart `zeilen` bearbeiten.
Das TOML-Format bleibt dabei unveraendert.

### A4 [hoch] review.py:1344 - Review ignoriert wirksamen Erkennungsweg

Was passiert: Ein MSU-Produkt mit Produktversion und `detect.versionCommand`,
aber ohne `targetBuild` und `kb`, erhaelt im Review einen Fehler ueber fehlende
Erkennung. Der Generator unterstuetzt diesen Fall und waehlt den Versionsbefehl.
Auch ausdrueckliches `detect.mode` wird bei dieser Review-Pruefung ignoriert.
Zusaetzlich beanstandet das Review `kb5120708`, waehrend der Generator vor der
Pruefung zu `KB5120708` normalisiert.

Beleg aus [review.py](../bin/win/review.py):

```python
if type_spec(installer_type_effective).get("detect_mode") == "osbuild":
    if not target and not kb:
        report(ERROR, ...)
```

Hier gilt die Typvorgabe. `generate.resolve_detect_mode()` (Zeile 468) beruecksichtigt
stattdessen den ausdruecklichen Modus und den Versionsbefehl;
`generate.py:1920` normalisiert die KB-Nummer.

Sicherheit: bestaetigt, widerspruechliche Funktionsergebnisse ausgefuehrt.

Vorschlag: Im Review dieselbe Aufloesung und Normalisierung wie im Generator
verwenden und Pflichtangaben anhand des wirksamen Modus pruefen.

### A5 [mittel] review.py:1051 - String-Ausgabe kann ungueltiges TOML erzeugen

Was passiert: Ein Textfeld mit einem echten inneren Zeilenumbruch wird als
einzeiliger Basic-String ausgegeben. `apply()` meldet eine Aenderung, danach ist
das Ergebnis nicht mehr lesbar. Weitere Steuerzeichen, etwa Backspace, werden
ebenfalls nicht korrekt escapet.

Beleg aus [review.py](../bin/win/review.py):

```python
def _toml_string(value):
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'
```

Der gleiche unvollstaendige Encoder steht in `newproduct.py:182`. Auch dessen
Vorlage mit einem synthetischen Produktnamen mit Backspace war ungueltiges TOML.
Normale Anfuehrungszeichen und Backslashes funktionieren dagegen.

Sicherheit: bestaetigt, `apply()` beziehungsweise Vorlagenfunktion ausgefuehrt.

Vorschlag: Gemeinsamen vollstaendigen TOML-String-Encoder verwenden und vor dem
Schreiben beziehungsweise Abschliessen einer Neuanlage das Ergebnis parsen.

### A6 [mittel] review.py:558 - Falsche Boolean-Typen erscheinen als Vorgabe

Was passiert: `licenseRequired = "false"` wird als "Vorgabe des Installertyps"
angezeigt und erzeugt keinen Review-Fehler. Der Generator schreibt dafuer
`licenseRequired = true`, weil eine nichtleere Zeichenkette wahr ist.
`uninstall.possible = "false"` erscheint ebenfalls als Vorgabe ohne Fehlerbefund,
fuehrt im Generator aber spaeter zum Typfehler mit Bauabbruch.

Beleg aus [review.py](../bin/win/review.py):

```python
if value is False:
    return "nein"
return DEFAULT
```

`collect()` prueft vorhandene Katalogwerte ab Zeile 1475 allgemein nur dann,
wenn sie eine zusaetzliche `form` besitzen. Die Control-Ausgabe in
`generate.py:2606` verwendet dagegen `t_bool()` mit Wahrheitsauswertung.

Sicherheit: bestaetigt, Review und Generatorfunktionen ausgefuehrt.

Vorschlag: Vor der Textdarstellung vorhandene Datentypen gegen den Katalog pruefen;
bei Wahrheitswerten nur `bool` zulassen. Auch im Generator `licenseRequired`
strikt pruefen.

### A7 [mittel] generate.py:1584 - Installerpfade unterschiedlich normalisiert

Was passiert: Fuer `installer = " files/setup.msi "` entfernt der Generator
aeussere Leerzeichen. `probe.py:904` und `fetch.py:104` uebernehmen sie hingegen.
Die Werkzeuge suchen damit unter verschiedenen Pfaden.

Beleg aus [generate.py](../bin/build/generate.py):

```python
installer_rel = (source.get("installer") or "").strip()
```

Sicherheit: bestaetigt, Pfadbildung gelesen und erzeugte Zeichenketten ausgefuehrt;
keine Dateioperation fuer diesen Fall durchgefuehrt.

Vorschlag: Aeussere Leerzeichen mit derselben klaren Fehlermeldung ueberall ablehnen,
statt sie nur beim Bauen still zu entfernen.

### A8 [niedrig] panel_status.py:844 - Anzeige weicht von Bauvoraussetzungen ab

Was passiert: Nennt die Analyse `old.msi`, die Konfiguration aber `new.msi`, zeigt
das Panel bei gleicher Groesse trotzdem `probe = aktuell`. Der Generator lehnt
diese Analyse wegen des abweichenden Namens ab.
Bei `msu` und `delldup` ohne Pflichtangabe `source.version` zeigt das Panel
ersatzweise eine Analyseversion; `review.product_version()` liefert korrekt
keine Produktversion und der Generator verlangt eine ausdrueckliche Angabe.

Beleg aus [panel_status.py](../bin/win/panel_status.py):

```python
info["version"] = review_mod.package_version(
    source.get("version") or data.get("version") or "-")
info["probe"] = "aktuell" if data.get("size") == size and size else "veraltet"
```

Sicherheit: bestaetigt, echte Statusfunktion mit synthetischen Dateiantworten
ausgefuehrt.

Vorschlag: Name und Groesse wie in `generate.py:1636` vergleichen; fuer die Version
den vorhandenen gemeinsamen Helfer verwenden.

### A9 [niedrig] review.py:2745 - Einzelwertaenderung schreibt alle Zeilenenden um

Was passiert: Eine einzelne Aenderung konvertiert eine CRLF-Datei vollstaendig zu
LF und vereinheitlicht auch den abschliessenden Zeilenumbruch.

Beleg aus [review.py](../bin/win/review.py):

```python
lines = handle.read().splitlines()
```

```python
handle.write("\n".join(lines) + "\n")
```

Sicherheit: bestaetigt, CRLF-Eingabe verarbeitet.

Vorschlag: Zeilentrenner und das Vorhandensein eines abschliessenden Zeilenumbruchs
bewahren. Die Zusage zum unveraenderten Rest im Funktionskommentar und die
entsprechende Aussage in `README.md:445` sind insoweit nicht erfuellt.

## Verbesserungen

1. Gemeinsame Syntax- und Semantikpruefung vor allen Schreibwegen, nach Vorbild
   von `set_blocks()`. Aufwand: mittel. Nutzen: sehr hoch.
2. Wirksame Versionsquelle, Erkennungsmodus und Analyse-Aktualitaet gemeinsam
   bestimmen, statt in Generator, Review und Statusanzeige getrennt.
   Aufwand: mittel. Nutzen: hoch.
3. Den kopflosen TOML-Bearbeitungskern aus dem grossen Review-Modul herausloesen.
   Die vorhandene `_comment_start()`-Logik ist belastbarer als das separate
   Anfuehrungszeichenzaehlen in `set_value()`. Aufwand: mittel. Nutzen: hoch.
4. Datentypen anhand des bestehenden Feldkatalogs vor der Anzeige pruefen.
   Aufwand: mittel. Nutzen: hoch.
5. Tote lokale Variable `version` in `newproduct.render_toml()` entfernen:
   beide Zuweisungszweige ergeben `""`, der Wert wird nicht verwendet.
   Aufwand: klein. Nutzen: gering.

## Verdachtsfaelle aus Teil F

Die acht Verdachtsfaelle wurden in Teil A nicht abschliessend bewertet.
Die Einstufungen "besteht noch", "behoben" oder "war nie ein Fehler" bleiben
den dafuer vorgesehenen Folgeteilen vorbehalten.

## Geprueft und in Ordnung

- Synthetischer aelterer Analysestand ohne neuere Zusatzfelder: `collect()`
  lieferte 52 Felder, kein Absturz.
- Alte Pruefergebnisse ohne `download_url` und `download_error`:
  `download_state()` stuerzt nicht ab, der Text nennt die Adresse
  "Noch nicht ermittelt". Das ist keine Garantie fuer beliebige falsche JSON-Typen.
- Normaler String-Roundtrip mit Anfuehrungszeichen und Backslashes funktioniert.
- Einfache fehlende Abschnitte werden angelegt; Aufgaben unterscheiden
  "Vorgabe" von ausdruecklich leerer Auswahl.
- Synthetische Vorlagen fuer zwoelf Typeneintraege waren bei normalen Metadaten
  gueltiges TOML; Paketversion, Wahrheitswert und Exitcodeliste hatten die
  erwarteten Typen. Das beweist keine fertige Baubarkeit: Pflichtplatzhalter
  bleiben absichtlich offen, und `files` ist kein Eingabetyp der Neuanlage.
- `python bin\build\generate.py --selftest`: Exitcode 0, alle zwoelf Typen in
  Ordnung. Das prueft die implementierte Kommandozeileninvariante, keine
  echte Clientinstallation.

## Nicht geprueft

- `python -m unittest discover -s tests -q` wurde fuer Teil A nicht ausgefuehrt;
  die vollstaendige Suite bleibt Teil H.
- Teile B bis H sowie vollstaendiger Dokumentationsabgleich noch offen.
- Echte Installer, GUI-Interaktion, reale Dateiuebernahmen, Server und
  Clientinstallationen nicht ausgefuehrt.
- Die vertrauliche Konfiguration wurde nicht gelesen.

## Zehn wichtigste fehlende Tests fuer Teil A

1. `test_set_value_preserves_sections_with_inline_comments`:
   Kommentierte Abschnittskoepfe duerfen weder fremde Werte aendern noch
   doppelte Tabellen erzeugen.
2. `test_set_value_accepts_quoted_existing_keys`:
   Quoted Keys muessen ersetzt statt doppelt angelegt werden.
3. `test_set_value_skips_key_text_inside_multiline_strings`:
   Schluesselaehnlicher Inhalt in einem Hinweistext muss unveraendert bleiben.
4. `test_set_value_replaces_complete_multiline_arrays`:
   Mehrzeilige Listen muessen vollstaendig ersetzt werden.
5. `test_set_value_ignores_escaped_multiline_delimiters`:
   Escapte Anfuehrungszeichen duerfen das Wertende nicht vorziehen.
6. `test_cleanup_paths_preserves_commas_when_adding_path`:
   Beim Ergaenzen muss ein vorhandener Pfad mit Komma ein einzelnes Element bleiben.
7. `test_text_serialization_escapes_newlines_and_controls`:
   Ausgabe und erneutes Parsen muessen den Wert erhalten oder die Eingabe
   vor dem Schreiben ausdruecklich ablehnen.
8. `test_review_rejects_string_values_for_boolean_fields`:
   `"false"` darf weder als Vorgabe erscheinen noch zu `true` werden.
9. `test_review_uses_effective_msu_detection_route`:
   Versionsbefehl, ausdruecklicher Modus und KB-Normalisierung muessen in
   Review und Generator dieselbe Bewertung erhalten.
10. `test_status_matches_build_probe_identity_and_version_source`:
    Abweichender Installername und fehlende Pflichtversion muessen auch
    in der Statusanzeige erkannt werden.

## Korrekturen und Nachpruefung

- A1/A2: Abschnittskommentare und einfache quotierte Schluessel werden erkannt;
  vollstaendige Zuweisungen werden mit tomllib abgegrenzt. Dadurch werden
  mehrzeilige Arrays, eingebettete Beispiele und escapte Triplequotes nicht
  mehr als fremde Felder bearbeitet.
- Vor jeder Einzelwertaenderung wird die gesamte erwartete Semantik bestimmt.
  Das neue Dokument wird vor dem Dateiaustausch dagegen geprueft. Nicht
  unterstuetzte Schreibweisen, etwa bestimmte punktierte Zuweisungen ohne
  Abschnitt, werden mit ReviewError abgelehnt; das Original bleibt erhalten.
- A3: cleanup.paths verwendet zeilenweise Eingabe; Kommas bleiben Teil eines
  Pfads. A5: Einzeilige Texte kodieren Zeilenumbrueche/Steuerzeichen korrekt.
  newproduct.t verwendet ebenfalls diesen gemeinsamen Encoder; der neue
  Roundtrip-Test mit Steuerzeichen scheiterte vorher und besteht jetzt.
  A9: CRLF und fehlender abschliessender Umbruch bleiben erhalten.
- Einzeldateiaustausch erfolgt ueber eine temporaere Datei; Dateimodus bleibt
  erhalten. Auch ein PermissionError beim Ersetzen laesst das Original stehen.
- **Vorher/nachher:** Alle sieben anfangs hinzugefuegten Regressionstests waren
  rot und anschliessend gruen. Zwei weitere pruefen sichere Ablehnung und
  Austauschfehler. Insgesamt 209 Reviewtests in der gemeinsamen Endpruefung
  erfolgreich; Testdatei: [test_review_safety.py](../tests/test_review_safety.py).
- **Zweite Tranche:** A4/A6/A7/A8 korrigiert: wirksame Erkennungsregel und
  KB-Normalisierung wie beim Bau, strikte Boolean-Typen, einheitliche Ablehnung
  aeusserer Installerpfad-Leerzeichen sowie Analysevergleich nach Name und
  Groesse. Pflichtversionen stammen nicht ersatzweise aus der Analyse.
  Regressionen: [test_preflight_safety.py](../tests/test_preflight_safety.py).
- **Damals offen:** Weitere TOML-Schreibwege wie set_dependencies und
  Shell --bump; diese sind im folgenden Nachtrag abgesichert. Vollstaendige
  Syntaxunterstuetzung und eine Mehrprozess-Schreibsperre bleiben ausgenommen.

## Gemeinsame TOML-Schreibabsicherung am 16.10.2026

Der bereits gepruefte Einzelwert-Schreibkern in
[review.py](../bin/win/review.py) wird jetzt auch fuer Abhaengigkeiten und
Array-Tabellen verwendet: Ausgabe vollstaendig parsen, beabsichtigte Semantik
gegenpruefen, temporaer auf demselben Dateisystem schreiben, Dateimodus
uebernehmen und erst dann atomar ersetzen. Bemerkte zwischenzeitliche
Dateiaenderungen blockieren die Uebernahme. Staging-/Austauschfehler lassen
das Original erhalten, temporaere Dateien werden bereinigt.
Nicht zuordenbares Entfernen eines vorhandenen Schluessels wird ebenfalls
abgelehnt, statt Erfolg zu melden und den alten Wert stehenzulassen.

Der Abhaengigkeitsschreiber verwendet die vorhandene Zuordnung vollstaendiger
TOML-Bloecke statt rohem Zeilensuchen. Eingebettete Beispiele und kommentierte
Ueberschriften sind regressionsgeprueft. Komplexe oder unbekannte Felder
sperren schon die einfache Auswahl und werden im Schreibkern nochmals
abgelehnt. Nicht sicher zuordenbare Schreibweisen bleiben mit explizitem
Fehler unveraendert. Unveraenderte Auswahlen werden nicht neu formatiert.
CRLF und fehlender abschliessender Umbruch bleiben auch bei Blockaenderungen
erhalten. Der semantische Vergleich bewahrt native TOML-Datentypen, statt
Datumswerte fuer den Vergleich in JSON-Strings umzuwandeln.

Mehrzeilige Texte und Blockwerte verwenden dieselbe Stringkodierung wie
Einzelwerte, einschliesslich Steuerzeichen, fuehrendem Zeilenumbruch,
Backslashes und Anfuehrungszeichen. Die bisherige lesbare Literalform
fuer geeignete mehrzeilige Skripte bleibt erhalten.

[panel_status.py](../bin/win/panel_status.py) und
[opsi-build.sh](../bin/build/opsi-build.sh) nutzen dieselbe kopflose
Paketversionsfunktion in `review.py`. Das Modul ist bereits Bestandteil der
uebertragenen Werkzeuge; keine neue Serverabhaengigkeit oder Installation.
Ganzzahlige Strings bleiben wie im Panel unterstuetzt, boolesche und
gebrochene Werte sind keine Paketversion. Ein gescheiterter Shell-Bump
markiert das Produkt als fehlgeschlagen und verhindert dessen Generatorstart.
Ohne `--bump` bleibt das bisherige Verhalten erhalten.

C6 MSU-Vorlage ist ebenfalls korrigiert, siehe
[Teil C](review-teil-c.md#korrektur-von-c6-und-vorlagenabsicherung-am-16102026).
Die allgemeine Produktneuanlage validiert ihre Ausgabe vor der Rueckgabe;
Analysewerte in Kommentaren werden kodiert, damit Zeilenumbrueche weder
neue Zuweisungen erzeugen noch das Dokument beschaedigen.

### Nachweise und Grenzen

29 neue Testmethoden in [test_review_safety.py](../tests/test_review_safety.py),
[test_import_safety.py](../tests/test_import_safety.py) und
[test_opsi_build.py](../tests/test_opsi_build.py).
19 davon zuerst am jeweils vorherigen Code fehlschlagend reproduziert.
Abschliessend **474 gezielte Windows-Tests erfolgreich; unter WSL 347
Tests erfasst, davon 344 ausgefuehrt und erfolgreich, drei Tk-Faelle
erwartungsgemaess uebersprungen**. Darunter sechs echte Shell-Laeufe in
Wegwerf-Repositories mit synthetischen Produkten, ohne Paketieren oder
Veroeffentlichen. Die Zahlen sind gezielte Auswahlen, keine vollstaendige
Testsuite und nicht zu vorherigen Tranchensummen zu addieren.

Syntax von 25 Pythondateien und Beispiel-TOML sowie `bash -n` erfolgreich.
Pylance-Syntaxpruefung aller vier geaenderten Anwendungsmodule erfolgreich;
sechs aufgeloeste Einzelwert-Aufrufe und der aufgeloeste Panel-Bump-Aufruf
signaturkompatibel. Der dynamische Shell-Aufruf ist durch die Shelltests
abgedeckt. Keine Typfehler; `review.py` meldet weiterhin 14
`reportMissingImports` fuer vorhandene dynamische `generate`-Importe,
die nicht Teil dieser Korrektur sind. Sonst nur Informationshinweise.

Nicht versprochen sind ein beliebiger TOML-Formatierer, vollstaendige
Editierbarkeit jeder gueltigen Syntax, eine Transaktion ueber alle Felder
eines Dialogs oder eine echte Mehrprozesssperre. Der Inhaltsvergleich vor
dem Austausch schliesst das verbleibende Zeitfenster ohne Sperre nicht.
Generatorausgaben und deren noch offene Fachbefunde bleiben eine eigene
Tranche. Keine echten Produktdateien geaendert oder Geheimkonfiguration
gelesen; keine produktiven Panel-/Serveraktionen, Abhaengigkeiten
oder Commits.
