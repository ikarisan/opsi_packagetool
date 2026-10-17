# Review Teil B - Paketbau und Client-Logik

> Nachpruefung am 15.10.2026: Generator-Schutzkorrekturen umgesetzt.
> Clientskripte bleiben bis zur isolierten Pruefung unveraendert.
> Aktueller Stand im Abschnitt "Korrekturen und Nachpruefung".

Stand: 15. Oktober 2026. Bestandteil des Reviews A bis E.

Mehrere Pfade koennen erfolgreich enden, obwohl die gewuenschte Installation
nicht nachgewiesen ist. Versionsgrenzen, Build-Reihenfolge und die
Abhaengigkeitspruefung enthalten reproduzierte Fehler; gruene Tests decken diese
Faelle bislang nicht ausreichend ab. Es wurden keine Programm- oder
Produktdateien geaendert, keine Installer oder Panels gestartet und keine
Netz-/Serververbindungen aufgebaut.

## Methode und Grenzen

Generatorfunktionen mit synthetischen Eingaben ausgefuehrt; Dateisystemmutationen
bei Build-Reproduktionen durch aufzeichnende Funktionen ersetzt. Clientskripte
an konkreten Kontrollfluessen gelesen, nicht auf einem opsi-Client ausgefuehrt.
Deshalb sind Aussagen ueber den tatsaechlichen Clientstatus als plausibel
gekennzeichnet, nicht als gemessener Integrationsbefund.

## Fehler

### B1 [kritisch] common/CLIENT_DATA/ofw-detect.opsiinc:903 - Altversion besteht Nachpruefung

**Was passiert:** Vorhanden ist 1.0, verlangt wird 2.0, overinstall ist aktiv.
Der Installer liefert 0, aendert aber nichts. Die Nachpruefung warnt lediglich;
danach kann der Marker fuer 2.0 geschrieben werden. Auch eine unlesbare Version
wird nur mit Warnung akzeptiert.

**Beleg:**
```text
LogWarning "ofw: Nach der Installation wurde Version " + $FoundVersion$ + " gefunden, erwartet war " + $ProductVersion$ + "."
LogWarning "ofw: Die Installation hat funktioniert, aber die Versionsangaben passen nicht zusammen. Solange das so bleibt, kann die Entscheidungslogik dieses Produkt nicht sauber vergleichen."
```
Kein Fehleraufruf im Abweichungszweig; der Marker enthaelt die Paketversion.

**Sicherheit:** plausibel (nur gelesen).

**Vorschlag:** Fehlenden oder abweichenden Versionsnachweis nicht bloss warnen.
Zulaessige Abweichungen muessen ausdruecklich validiert werden.

### B2 [kritisch] common/CLIENT_DATA/ofw-core.opsiinc:928 - Unterdrueckter Neustart ohne Nachweis

**Was passiert:** MSU-/BIOS-Update ist nur bereitgestellt. suppress oder ein
Neustartblocker verhindert den Reboot. Das Skript protokolliert Erfolg und endet
normal, obwohl der wirksame Zielstand noch nicht nachgewiesen wurde.

**Beleg:**
```text
if $PropRebootPolicy$ = "suppress"
    LogWarning "ofw: Ein Neustart ist erforderlich, wird aber wegen reboot_policy=suppress nicht ausgeloest."
    Sub_ofw_warn_unfinished
```
Die Hilfssektion ab Zeile 953 schreibt nur Warnungen. Nur der alternative
ImmediateReboot-Pfad sichert nach dem dokumentierten Ablauf die Wiederaufnahme.

**Sicherheit:** plausibel (nur gelesen; Serverstatus nicht gemessen).

**Vorschlag:** Unverifizierten Zustand nicht erfolgreich abschliessen und
spaetere Nachpruefung sichern, ohne die Reboot-Unterdrueckung zu umgehen.

**Dokumentation:** docs/windows-updates.md:477 stellt den zweiten Lauf nach dem
spaeteren Neustart auch bei Unterdrueckung als gegeben dar.
docs/dell-bios.md:60 benennt dagegen die offene Frage, ob erst ein neuer
setup-Auftrag zur Nachpruefung fuehrt.

### B3 [kritisch] common/CLIENT_DATA/ofw-detect.opsiinc:881 - Alte Payload-Dateien genuegen

**Was passiert:** Ersetzen einer existierenden Zieldatei scheitert. Die alte Datei
bleibt liegen und besteht beim Typ files trotzdem die Nachpruefung.

**Beleg:**
```text
if not(FileExists("%ofwfile%"))
    LogError "ofw: fehlt am Ziel: %ofwfile%"
    Set $PayloadMissing$ = "%ofwfile%"
```
ofw-post.opsiinc:62 prueft den Erfolg des Kopierens nicht ausdruecklich.
Bei anderen Typen erfolgt die Zusatz-Payload sogar erst nach der Verifikation:
setup.opsiscript:64 verifiziert, Zeile 68 ruft die Nachbereitung auf.

**Sicherheit:** plausibel (nur gelesen).

**Vorschlag:** Kopierfehler als Fehler uebernehmen; erfolgreiche Ersetzung
nachweisen. Zusatz-Payload nach dem Kopieren pruefen. Keine
Installer-SHA256-Pruefung erforderlich oder vorgeschlagen.

### B4 [hoch] common/CLIENT_DATA/uninstall.opsiscript:58 - Cleanup trotz Fehlschlag

**Was passiert:** Vorpruefung oder Deinstallation scheitert; konfigurierte
Verzeichnisse und Registry-Schluessel werden trotzdem bereinigt.

**Beleg:**
```text
Sub_ofw_cleanup
```
Der Aufruf ist unbedingt. ofw-uninstall.opsiinc:172 enthaelt:
```text
delete -sf "%ofwpath%\"
```
Andere Rueckbauaktionen sind dagegen gegen Fehler abgesichert.

**Sicherheit:** plausibel (nur gelesen, nichts geloescht).

**Vorschlag:** Auch Cleanup vom erfolgreich erreichten Deinstallationszustand
abhaengig machen.

### B5 [hoch] common/CLIENT_DATA/ofw-detect.opsiinc:516 - Fehlgeschlagenes Staging blockiert Wiederholung

**Was passiert:** Nach endgueltig gescheiterter Nachpruefung bleibt der Marker
awaiting-reboot. Jeder neue setup-Auftrag prueft erneut, fuehrt aber keinen
neuen Installationsversuch aus. Auch eine neue Paketausgabe kann betroffen sein:
die Zugehoerigkeit des Markers zu Version und Ziel wird nicht kontrolliert.

**Beleg:**
```text
if $Stage$ = "awaiting-reboot"
    Sub_ofw_verify_after_reboot
```
Im Fehlerpfad erfolgt kein Wechsel auf einen Wiederholungszustand;
Registry_ofw_write_stage ab Zeile 740 schreibt den Zustand erneut.

**Sicherheit:** plausibel (nur gelesen).

**Vorschlag:** Endgueltigen Fehler von offener Nachpruefung unterscheiden,
Wiederholungsweg definieren und gespeicherte Paket-/Zielidentitaet pruefen.

### B6 [hoch] common/CLIENT_DATA/ofw-detect.opsiinc:364 - Ersttreffer statt Eindeutigkeit

**Was passiert:** DisplayName trifft mehrere Produkte/Ausgaben. Der zuerst
aufgezaehlte Eintrag bestimmt Version und gegebenenfalls Deinstallation.

**Beleg:**
```text
if $FoundAny$ = "false"
    ...
    Set $FoundAny$ = "true"
```
Weitere Kandidaten und gegebenenfalls die zweite Registry-Sicht entfallen.
Der Versionsbefehl nimmt in Zeile 144 ebenfalls nur die erste Ausgabezeile:
```text
Set $OfwTmp$ = takeString(0, powershellCall($DetectVersionCommand$))
```
Der Treibertyp waehlt bereits im erzeugten Befehl den ersten Treffer nach
Versionssortierung.

**Sicherheit:** plausibel (nur gelesen).

**Vorschlag:** Kandidaten sammeln; genau einen belastbaren Treffer verlangen.
Mehrdeutigkeit mit Kandidatenliste abbrechen, nicht durch Reihenfolge aufloesen.

### B7 [hoch] bin/build/generate.py:1775 - Loeschen vor vollstaendiger Validierung

**Was passiert:** Ein vorhandener Build wird entfernt, bevor etwa generic.command
oder Registry-Eintraege validiert wurden. Fehler hinterlassen einen unvollstaendigen
Ersatz und vernichten den bisherigen Build.

**Beleg:**
```python
shutil.rmtree(build_dir)
```
Aufrufvalidierung folgt erst bei Zeile 1970, Registry-Validierung bei 2115.
Instrumentierte Ausfuehrung der echten Build-Funktion:
```text
generic leer: DELETE OLD BUILD -> mkdir -> Fehler
Registry ungueltig: DELETE OLD BUILD -> mkdir -> write product.opsiinc -> Fehler
```

**Sicherheit:** bestaetigt (ausgefuehrt, Mutationen nur aufgezeichnet).

**Vorschlag:** Alles vorab validieren; bisherigen Build erst nach vollstaendiger
Erzeugung ersetzen.

**Einschraenkung:** opsi-build.sh:158 paketiert nach Generatorfehler NICHT weiter.
Ein erfolgreicher Versand des Halbbaus ist damit nicht belegt.

### B8 [hoch] bin/build/generate.py:780 - Ungueltige Versionen passieren

**Was passiert:** Produktversionen mit Bindestrich, Unterstrich oder ueber 32
Zeichen werden akzeptiert. Paketversionen werden nur in str umgewandelt.

**Beleg:**
```python
clean = re.sub(r"[^A-Za-z0-9._-]", ".", text).strip(".")
clean = re.sub(r"\.{2,}", ".", clean)
```
Zeile 1767 uebernimmt package.version ohne Zeichen-/Laengenpruefung.

| Eingabe | Beobachtung |
|---|---|
| Produkt 1.2.3-rc1 | bleibt ungueltig unveraendert |
| Produkt 2024_01 | bleibt ungueltig unveraendert |
| Produkt 40 Zeichen | wird nicht abgelehnt |
| Paket 17 Zeichen, -7, 1_rc1 | unveraendert ausgegeben |
| Produkt 1.2.3+build42 | wird korrekt zu 1.2.3 |

**Sicherheit:** bestaetigt (Sanitizer, Renderer und instrumentierter Build ausgefuehrt).

**Vorschlag:** Endgueltige Werte gegen ^[a-zA-Z0-9.]{1,32}$ bzw.
^[a-zA-Z0-9.]{1,16}$ pruefen. Nicht still abschneiden.

### B9 [mittel] bin/build/generate.py:857 - before/after ergeben falschen Ring

**Was passiert:** A verlangt B before, B verlangt A after. Beides bedeutet
B vor A. Trotzdem meldet die Pruefung einen Ring.

**Beleg:**
```python
target = (dep.get("requiredProduct") or "").strip()
if target and os.path.isdir(os.path.join(root, "products", target)):
    go(target)
```
Richtung und Aktionen fehlen im Graphen. Der Fehlertext empfiehlt sogar after,
obwohl die Pruefung diese Aenderung ignoriert.

**Sicherheit:** bestaetigt (echte Funktion fuer before/before und before/after ausgefuehrt).

**Vorschlag:** Graph nach effektiver Reihenfolge und beteiligten Aktionen bilden.

### B10 [mittel] bin/build/generate.py:1417 - Property-Argumente nicht argumentfest

**Was passiert:** /DIR="{property:dest}" mit C:\Program Files\App\ kann bei
Windows-Argumentauswertung das schliessende Quote maskieren und den Folgeparameter
verschlucken.

**Beleg:**
```text
Set $OfwPropArg$ = $OfwPropArg$ + $OfwPropValue$
```
Es gibt nur eine Quote-Pruefung, keine passende Argumentkodierung.
Native CommandLineToArgvW-Reproduktion:
```text
ohne Schluss-\: /DIR=C:\Program Files\App  und eigener /SILENT-Parameter
mit Schluss-\: ein Parameter /DIR=C:\Program Files\App" /SILENT
```

**Sicherheit:** bestaetigt fuer Ausgabe und native Windows-Zerlegung; NICHT fuer
jeden Herstellerparser. Insbesondere ist damit kein echter Inno-Lauf bewiesen.

**Vorschlag:** Argumentauswertung beruecksichtigen; bis dahin problematische
Kombinationen explizit ablehnen, statt universelle Escape-Regeln anzunehmen.

### B11 [mittel] bin/build/generate.py:706 - Zeilenumbrueche in einzeiligen Literalen

**Aktueller Stand:** korrigiert; siehe Nachtrag
[B11/B13](#generatorabsicherung-b11b13-am-16102026). Der folgende Beleg ist historisch.

**Was passiert:** Ein gueltiger mehrzeiliger TOML-Wert etwa in install.args
erzeugt einen Zeilenumbruch mitten in einer Set-Anweisung.

**Beleg:**
```python
text = str(value)
if '"' not in text:
    return '"' + text + '"'
```
set_line("InstallerArgs", "first\nsecond") gibt den echten Umbruch innerhalb der
Anfuehrungszeichen aus.

**Sicherheit:** bestaetigt fuer die Ausgabe; opsi-Parser nicht ausgefuehrt.

**Vorschlag:** Unzulaessige Steuerzeichen mit Feldkontext ablehnen. Bewusst
mehrzeilige PowerShell-Befehle ueber den vorhandenen kodierten Weg behandeln.

### B12 [mittel] common/CLIENT_DATA/ofw-detect.opsiinc:55 - MSI-Code nur in 64-Bit-Sicht

**Was passiert:** Eine 32-Bit-MSI auf Windows x64 mit ausschliesslich ProductCode-
Erkennung und Eintrag in der 32-Bit-Sicht wird nicht erkannt.

**Beleg:**
```text
if RegKeyExists($OfwCurrentKey$, "64bit")
    Set $FoundAny$ = "true"
```
Beide Sichten werden erst bei DisplayName durchsucht, nicht beim ProductCode.

**Sicherheit:** plausibel (nur gelesen).

**Vorschlag:** ProductCode in beiden Sichten pruefen und den gefundenen Schluessel
fuer das Auslesen verwenden.

### B13 [mittel] bin/build/generate.py:1479 - Payload-Quelle ausserhalb des Pakets

**Aktueller Stand:** korrigiert; siehe Nachtrag
[B11/B13](#generatorabsicherung-b11b13-am-16102026). Der folgende Beleg ist historisch.

**Was passiert:** from = '..\..\outside' wird bei vorhandenem Verzeichnis
akzeptiert und fuer die Zieldateiliste durchlaufen. Verpackt wird aber nur die
eigentliche Produkt-Payload; die akzeptierte externe Quelle fehlt offline.

**Beleg:**
```python
base = os.path.join(base, source.replace("/", os.sep))
if not os.path.isdir(base):
    raise BuildError(...)
```
Zeile 1828 kopiert nur product_dir/payload.

**Sicherheit:** bestaetigt (collect_payload mit aufgezeichnetem Verzeichnislauf;
keine externe Quelle gelesen).

**Vorschlag:** Aufgeloeste Quelle muss innerhalb der Produkt-Payload liegen;
absolute/herausfuehrende Pfade vor dem Durchlaufen ablehnen.

## Abgleich aller zwoelf Typen

Alle Angaben sind ein Abgleich von Tabelle und Skripten, keine realen
Herstellerinstallationen.

| Typ | Ergebnis |
|---|---|
| msi | MSI-Aufruf, Eigenschaften, ADDLOCAL, Transform und ProductCode-Entfernung verdrahtet; B1/B12 |
| advancedmsi | EXE/MSI-Eigenschaften/ADDLOCAL verdrahtet; Transform nicht vorgesehen; B1 |
| inno | Setup-Typ, Komponenten, Aufgaben; fehlende vs. leere Aufgaben unterschieden |
| nsis | /S und extra, keine fremden MSI-/Inno-Slots |
| installshield | /s /w /v und extra verdrahtet; Herstellerverhalten ungeprueft |
| installshield-pftw | aeusseres/inneres Silent ueber /a getrennt; Herstellerverhalten ungeprueft |
| selfextract | keine erzwungenen Schalter, extra moeglich; Erkennung weiterhin erforderlich |
| generic | command Pflicht, keine Runtime-Slots; Pruefung zu spaet (B7) |
| msu | DISM, Nachbarpakete, explizite Version, gestaffelt; standardmaessig nicht entfernbar/overinstall; B2/B5 |
| delldup | kein /r; reboot 2/6/14, skip 3; explizites BIOS-Ziel, nicht entfernbar/overinstall; B2/B5 |
| treiberpaket | gesamter Dateibaum, 259 freigegeben, overinstall, Treiberspeicher-Entfernung; B6, Bitness ungeprueft |
| files | Dateiliste statt Installer; Existenz und Marker reichen nicht als Ersetzungsnachweis (B3) |

Die gemeinsame Exitcode-Verarbeitung (ofw-core.opsiinc:599) beginnt mit fatal;
keine allgemeine Freigabe unbekannter Codes gefunden.

## Ausgefuehrte Tests und Aussagekraft

- 78 ausgewaehlte schreibfreie Generator-/Quelltexttests: OK.
- python -B bin\build\generate.py --selftest: Exit 0, 12/12 Typen.
- Gezielte Reproduktionen fuer B7 bis B11 und B13.
- Vollstaendiges unittest discover bleibt Teil H und wurde hier nicht ausgefuehrt.
- VersionCleanUpTest (tests/test_generate.py:84) erwartet selbst den ungueltigen
  Bindestrich.
- VersionCommandTest (:59) prueft eine eigene Regex statt den Build-Aufruf.
- TwoStageTest (:730) prueft unter anderem das Vorkommen eines Variablennamens,
  nicht die Zustandsmaschine.
- Selbsttest prueft Aufruftexte, keine Installation/Neustartfortsetzung.

## Verbesserungen

1. build entlang vorhandener Aufgaben aufteilen. Aufwand mittel; Nutzen:
   Vorbereitung und Ausgabe gezielt pruefbar ohne Architekturumbau.
2. Typtabelle/Dokumentation maschinell abgleichen. Aufwand klein; Nutzen:
   Slots und Einschraenkungen driften weniger.
3. Fehlerkontext vereinheitlichen. Aufwand klein; Nutzen: Produkt, Abschnitt,
   Schluessel und Abhilfe unmittelbar sichtbar.
4. Wenige echte isolierte Offline-Clientfaelle statt weiterer reiner Texttests.
   Aufwand gross; Nutzen: Status, Registry-Sichten, Neustarts und Kopierfehler belegbar.
5. Abhaengigkeitsdateien pro Lauf zwischenspeichern. Aufwand klein; Nutzen:
   gemeinsame Teilgraphen nicht wiederholt lesen; Zeitgewinn noch nicht gemessen.

## Verdachtsfaelle

| Nr. | Ergebnis |
|---|---|
| F1 rsync/config | offen, Teil E |
| F2 awaiting-reboot | besteht noch im Fehlerpfad (B5); Erfolgspfad mit done und vollem Marker behoben |
| F3 Sanitizer | besteht noch, B8 |
| F4 no_proxy | offen |
| F5 Menuesperren | offen, Teil D |
| F6 Tk-Ausnahmen | offen, Teil D |
| F7 Depot | offen, Teil E |
| F8 Build-Loeschen | besteht noch, B7 |

## Geprueft und in Ordnung

- Zwoelf Typen an Runtime-Slots und Exitcode-Listen angeschlossen.
- Nicht entfernbare Produkte scheitern bei uninstall ausdruecklich;
  widerspruechliche overinstall-Angaben werden geprueft.
- Erfolgreiches Staging erreicht done und aktualisiert den vollen Marker.
- Lokale Abhaengigkeiten erhalten Praefix, vorpraefixierte lokale IDs werden
  abgelehnt; externe IDs bleiben mit Warnung unveraendert.
- Prozentexpansion im cmd-Weg ist beabsichtigt und dokumentiert (howto.md:558).
- Regulierung nach Generatorfehler: kein weiteres Paketieren.

## Nicht geprueft

- Reale opsi-Ausfuehrung/Handbuchkonformitaet: kein Client, keine Netzabfragen.
- pnputil/DISM/PowerShell aus dem 32-Bit-Prozess: fehlendes /64Bit sichtbar,
  effektives WinBatch-Verhalten nicht gemessen.
- CompareDotSeparatedNumbers mit Buchstaben/Vorabversionen: nicht nachgeahmt.
- Hersteller-Deinstallation bei Typwechsel: alte UninstallString plus Schalter
  des aktuellen Typs sichtbar, konkrete Wirkung ohne Installer nicht behauptet.
- Vollstaendige Testsuite und Dokumentationspruefung: Teil H.
- Produktbeispiele nicht als allgemeiner Korrektheitsbeweis verwendet.

## Fehlende Tests

1. test_installer_exit_zero_without_version_change_is_failed - Altbestand darf
   nicht als Zielversion bestaetigt werden.
2. test_suppressed_reboot_does_not_complete_unverified_setup - Unterdrueckter
   Neustart darf keinen ungeprueften Erfolg erzeugen.
3. test_failed_staging_allows_explicit_retry_and_new_package - Fehlermarker
   blockiert Wiederholung und neue Ausgabe nicht dauerhaft.
4. test_payload_copy_failure_with_existing_target_is_failed - Altdatei verdeckt
   keinen Kopierfehler.
5. test_uninstall_failure_does_not_execute_cleanup - Kein Cleanup nach Fehler.
6. test_multiple_detection_candidates_abort_with_details - Mehrdeutigkeit endet
   mit Kandidatenliste statt Ersttreffer.
7. test_versions_enforce_opsi_characters_and_length_limits - Beide Grenzwerte und
   Zeichensaetze werden eingehalten.
8. test_invalid_build_input_preserves_previous_build - Spaete Fehler erhalten
   bisherigen Build.
9. test_before_after_dependencies_with_same_order_are_not_a_cycle - Kein
   falscher Ring bei identischer Reihenfolge.
10. test_quoted_property_trailing_backslash_preserves_argument_boundaries -
    Schluss-Backslash verschluckt keinen Folgeparameter.

## Korrekturen und Nachpruefung

- B7: Der Generator erzeugt den neuen Build neben dem bisherigen Bestand.
  Erst nach vollstaendiger Erzeugung wird ausgetauscht; Validierungsfehler
  veraendern den letzten guten Build nicht mehr.
- Scheitert der Austausch, wird der alte Build wiederhergestellt. Scheitert
  auch das, bleibt die Sicherung ausserhalb automatisch geloeschter
  Arbeitsverzeichnisse erhalten; BuildError nennt ihren Pfad.
- B8: Bereinigte Produktversion muss 1 bis 32, Paketversion 1 bis 16 Zeichen
  aus Buchstaben/Ziffern/Punkten enthalten. Bindestrich/Unterstrich und
  ueberlange Werte werden abgelehnt. +Build-Metadaten entfallen weiterhin.
- **Vorher/nachher:** Spaeter Registryfehler veraenderte zuvor die alte Ausgabe;
  nun bleibt sie erhalten. Ungueltige Versionswerte wurden zuvor akzeptiert,
  nun abgelehnt. Tests pruefen explizit 32/33 und 16/17 Zeichen sowie
  Commit- und Wiederherstellungsfehler.
- **Pruefung:** 135 Generatortests erfolgreich; Selbsttest erneut 12/12 Typen.
  Die alte Testerwartung fuer den ungueltigen Bindestrich wurde korrigiert.
  Tests: [test_generate.py](../tests/test_generate.py).
- **Offen:** Clientbefunde B1 bis B6/B12 bleiben nur gelesen und unveraendert.
  B9/B10/B11/B13 sind ebenfalls nicht Bestandteil dieser ersten Tranche.
  Stromausfall-Dauerhaftigkeit und konkurrierende Builds wurden nicht gemessen.

## Generatorabsicherung B11/B13 am 16.10.2026

Fortsetzung auf dem vom Nutzer angelegten Branch `code-review-generator`,
nach dessen Merge von `code-review` nach `main`.

### B11: einzeilige opsi-Literale

[generate.py](../bin/build/generate.py) prueft die Literal-Ausgabe zentral:
CR, LF, sonstige C0-Steuerzeichen ausser TAB sowie DEL fuehren zu `BuildError`.
Keine stille Bereinigung. Bei `set_line` nennt die Meldung die Zielvariable,
zum Beispiel `$InstallerArgs$`, und den Zeichencode `U+000A`.
Auch `o_expression` mit beiden Anfuehrungszeichentypen bleibt ohne Umbruch-
Bypass. Gueltige Pfade, TAB, Unicode und die bisherigen Quotierungsregeln
bleiben erhalten. Absichtlich mehrzeilige PowerShell-Befehle werden weiterhin
kodiert; bestehende Befehls- und native PowerShell-Tests bleiben erfolgreich.

### B13: Quelle, Dateiliste und Paketinhalt

`from` wird mit beiden Pfadtrennern gelesen und fuer den Client einheitlich
normalisiert. Leer/`.` bedeutet die Payload-Wurzel. Absolute, laufwerksrelative,
UNC- und `..`-Pfade werden vor dem Verzeichnislauf abgewiesen, ebenso die
Listentrenner `|` und `>>` in der Quelle. Alle Quellen werden vorab geprueft.

Auf ausdrueckliche Nutzerentscheidung werden Links nicht aufgeloest, sondern
abgelehnt: symbolische Datei-/Ordnerlinks, defekte/interne Links und unter Windows
saemtliche Reparsepoints einschliesslich Junctions. Geprueft wird die Wurzel und
der gesamte Payload-Baum, auch ohne Mapping oder in nicht ausgewaehlten Teilbaeumen,
weil die gesamte Payload paketiert wird. Spezialdateien und Lesefehler fuehren
ebenfalls zu einem erklaerten Fehler. Eine gemeinsame Bestandsliste liefert die
Dateien der ausgewaehlten Teilbaeume; aehnlich benannte Nachbarordner werden nicht
versehentlich einbezogen.

### Nachweis und Grenzen

- 21 neue Methoden in [test_generate.py](../tests/test_generate.py).
  Urspruengliche Fehlerbilder und zwei nachtraeglich gefundene Randfaelle zuerst
  fehlschlagend reproduziert. Alle C0-Zeichen ausser TAB sowie DEL einzeln
  geprueft; sowohl Literal- als auch Ausdruckspfad abgedeckt.
- Ein synthetischer Vollbuild prueft erzeugte Quell-/Zielzuordnung und den
  tatsaechlichen Paketinhalt. B11-/B13-Fehler erhalten den letzten guten Build;
  ungueltige Payload-Quelle startet noch keinen Kopiervorgang.
- Windows: 210 gezielte Tests erfasst, Lauf erfolgreich, fuenf Skip-Meldungen
  wegen fehlender Rechte fuer symbolische Links. Echte Windows-Junction geprueft.
- WSL: 216 Tests erfasst, 213 ausgefuehrt, drei erwartete plattformspezifische
  Skips. Echte symbolische Links und sechs Shell-Buildtests erfolgreich.
- Der Windows-Versuch der Shelltests scheiterte am vorhandenen WSL-Bash-Launcher:
  dieser kann `C:/...` nicht als Skriptpfad oeffnen. Keine Generatorregression;
  die sechs Shelltests wurden danach ausschliesslich im passenden WSL-Kontext
  gewertet. Kein Testcode fuer dieses vorhandene Umgebungsproblem geaendert.
- Syntax 32 Pythondateien und Beispiel-TOML erfolgreich; Generator-Selbsttest
  auf beiden Plattformen 12/12 Installertypen. Pylance ohne Fehlerdiagnostik
  in Generator und Testdatei; nur unbenutzte Namen als Hinweise.

Nur Wegwerfprodukte und synthetische Dateien; keine produktiven Builds,
Panel-/Serveraktionen, echten Produktdateiaenderungen oder Geheimkonfigurations-
zugriffe. Keine neuen Abhaengigkeiten oder Commits durch den Assistenten.
Kein echter opsi-Parser-/Clientnachweis, keine neue Sperre gegen waehrend des
Builds veraenderte Quelldateien. B9/B10 und Clientbefunde B1-B6/B12 bleiben offen.
