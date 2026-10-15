# Review Teil C - Analyse und Anlegen

> Nachpruefung am 15.10.2026: Erste Import-/Schreibschutzkorrekturen umgesetzt.
> Der urspruengliche Befundstand folgt unten; aktueller Stand im Abschnitt
> "Korrekturen und Nachpruefung".

Stand: 15. Oktober 2026.

Die Analyse trennt Dateiversion, Namensvorschlag und manuelle Vorgabe weitgehend
sauber. Der MSU-Uebernahmeweg ist dagegen nicht transaktional: falsche
Gleichheitsannahmen und unabhaengige TOML-Schreiber koennen Dateibestand und
Paketmetadaten auseinanderbringen. Die folgenden Reproduktionen verwendeten
synthetische Eingaben und aufgezeichnete Dateisystemoperationen, keine echten
Produktdateien, Downloads oder Server.

## Fehler

### C1 [kritisch] bin/win/msuimport.py:807 - Gleiche Groesse ersetzt Dateigleichheit

**Was passiert:** Neue MSU hat denselben Namen und dieselbe Groesse wie die
vorhandene, aber anderen Inhalt. Die neue Quelle wird geprueft, das Kopieren
anschliessend ausgelassen; TOML und version.json werden dennoch aktualisiert.
Gebaut wird damit die alte Datei unter neuen Angaben.

**Beleg:**
```python
os.path.getsize(target_path) == os.path.getsize(source)
log("  " + entry["name"] + " liegt bereits in gleicher Groesse "
    "vor - wird nicht erneut kopiert.")
```
Die Bedingung enthaelt keinen Inhaltsnachweis. Instrumentierter Aufruf der echten
apply-Funktion: TOML updated, metadata updated, KEIN COPY.

**Sicherheit:** bestaetigt (ausgefuehrt; Dateioperationen aufgezeichnet).

**Vorschlag:** Verschiedene Quellpfade nicht allein wegen gleicher Laenge
ueberspringen. Neue Quelle immer vollstaendig temporaer kopieren und dann
ersetzen. Keine neue SHA256-Anforderung vorgeschlagen.

### C2 [kritisch] bin/win/msuimport.py:722 - TOML-Schreiber editiert Anleitung statt Quelle

**Was passiert:** Ein mehrzeiliger advice-Text enthaelt ein TOML-Beispiel mit
[source], installer und version. refresh_toml aendert dieses Beispiel, nicht die
wirklichen Quellangaben. Zusammen mit der Dateiumstellung entstehen falsche
Build-Eingaben.

**Beleg:**
```python
header = re.match(r"^\s*\[([A-Za-z_.]+)\]\s*$", line)
if header:
    section = header.group(1)
```
Kein Zustand fuer mehrzeilige Strings. Reproduktion nach TOML-Ruecklesen:
reale source.installer/version blieben alt, advice war veraendert.
Dies ist ein zweiter TOML-Schreiber mit derselben Fehlerklasse wie A1/A2.

**Sicherheit:** bestaetigt (echte Funktion mit StringIO ausgefuehrt).

**Vorschlag:** Einen gemeinsam geprueften, TOML-bewussten Aenderungsweg verwenden.
Vor Ersetzen des Originals Ergebnis parsen und die beabsichtigten Felder sowie
unveraenderte fremde Werte vergleichen.

### C5 [kritisch] bin/win/newproduct.py:547 - Cleanup ohne Verzeichnisbesitz

**Was passiert:** Zwei Prozesse legen dieselbe ID an. Beide sehen zunaechst kein
Produkt. Einer legt es an; der zweite scheitert beim mkdir und entfernt im
allgemeinen Fehlerpfad das inzwischen fremde Verzeichnis.

**Beleg:**
```python
except Exception:
    shutil.rmtree(product_dir, ignore_errors=True)
    raise
```
Die Existenzpruefung steht vor der eigentlichen Anlage; es gibt keine
Besitzmarkierung. Reproduziert mit exists=False und anschliessendem
FileExistsError: rmtree wurde fuer genau dieses Produkt angefordert.

**Sicherheit:** bestaetigt fuer die konkurrierende Aufruffolge, keine echte
Loeschung. Wegen moeglichen Verlusts auch der product.toml nach der vorgegebenen
Schwereskala kritisch, obwohl der Ausloeser ein Parallelitaetsrandfall ist.

**Vorschlag:** Produktwurzel exklusiv reservieren und nur dann entfernen, wenn
dieser Aufruf sie nachweislich selbst angelegt hat.

### C3 [hoch] bin/win/msuimport.py:793 - Alte MSU vor erfolgreicher Uebernahme geloescht

**Was passiert:** Quellenpruefung gelingt, danach scheitert das Kopieren wegen
Platten-/Lesefehler. Die bisherige MSU ist schon geloescht, die TOML kann weiterhin
auf sie zeigen.

**Beleg:**
```python
if os.path.isfile(full) and name not in wanted:
    os.remove(full)
```
Die Kopierschleife folgt erst danach. Aufgezeichneter Ablauf:
REMOVE old.msu -> ERROR disk full. Auch Metadatenvalidierung ist zu diesem
Zeitpunkt noch nicht vollstaendig abgeschlossen.

**Sicherheit:** bestaetigt (Kontrollfluss ausgefuehrt, keine echte Loeschung).

**Vorschlag:** Gesamten neuen Dateibestand und Metadaten vorbereiten; alte Dateien
erst nach erfolgreicher Vorbereitung ersetzen/entfernen. Fehler muessen den
alten konsistenten Stand erhalten.

### C4 [hoch] bin/win/msuimport.py:713 - Erkennungswechsel wird nicht uebernommen

**Was passiert:** Ein vorhandenes Produkt mit targetBuild soll kuenftig per KB
erkannt werden. refresh_toml behaelt die alte Buildnummer, fuegt den fehlenden
KB-Schluessel aber nicht hinzu. Ein bereits erreichter alter Build kann das neue
Update dann faelschlich als nicht erforderlich erscheinen lassen.

**Beleg:**
```python
optional = {
    ("detect", "targetBuild"): values.get("build", ""),
    ("detect", "kb"): values.get("kb", ""),
}
```
Bearbeitet werden nur vorhandene Schluessel; leere neue Werte lassen den alten
Eintrag stehen. Ausgefuehrt mit neuem KB5123456 und leerem build: detect blieb
unveraendert {"targetBuild": "26200.10"}.

**Sicherheit:** bestaetigt fuer die Dateiaktualisierung; Clientwirkung nur gelesen.

**Vorschlag:** Erkennungswechsel ausdruecklich unterstuetzen und genau den aktiven
Nachweis schreiben; alternativ den Wechsel VOR jeder Dateiaenderung erklaert
ablehnen. Explizite detect.mode-Angaben dabei mitpruefen.

### C8 [hoch] bin/win/panel_msu.py:188 - Unbekanntes MSU-Ziel wird geraten

**Was passiert:** Mehrere neue MSU-Dateien haben keine bekannte Buildnummer. Die
groesste wird automatisch zum Ziel, obwohl Groesse keinen fachlichen Nachweis
fuer das Zielupdate liefert. values stammen ausserdem aus der ersten verfuegbaren
Quelle, nicht zwingend aus der ausgewaehlten Zieldatei.

**Beleg:**
```python
target_name["value"] = max(newly_added, key=rank_as_target)
return (parts, size)
```
Die zweite Zeile gehoert zum Ranking. suggestion fuellt Felder nach
Einfuegereihenfolge; bekannte abweichende Zielbuilds werden zwar abgefangen,
unbekannte aber nicht.

**Sicherheit:** plausibel (nur gelesen, keine GUI gestartet).

**Vorschlag:** Bei mehreren Kandidaten ohne eindeutige Metadaten eine explizite
Zielwahl verlangen. Vorschlaege vom gewaehlten Ziel ableiten; widersprechende
Quellen nicht nach Reihenfolge vermischen.

### C9 [hoch] bin/win/msuimport.py:977 - CLI kann KB-only-Updates nicht uebernehmen

**Was passiert:** Begleitdaten kennen Version und KB, aber keine Buildnummer,
wie fuer ein Rollup zulaessig. Die CLI uebernimmt kb nicht in values und bietet
keinen --kb-Parameter. check lehnt den ansonsten unterstuetzten Fall ab.

**Beleg:**
```python
"build": args.build or default["build"],
"name": default["name"],
"description": "",
```
kb fehlt im gesamten values-Dictionary. Reproduktion mit gueltiger
KB-Begleitinformation: main liefert 1, apply wird nicht aufgerufen.

**Sicherheit:** bestaetigt (main mit ersetzten lokalen Wissensquellen ausgefuehrt;
manifest_path ersetzt, geheime Konfiguration nicht gelesen).

**Vorschlag:** KB aus der Zielquelle uebernehmen und explizite CLI-Angabe
ermoeglichen; dieselbe Ziel-/Build-Konsistenzpruefung wie im Dialog aufrufen.

### C6 [mittel] bin/win/msuimport.py:653 - Vorlage interpoliert ungeschuetztes TOML

**Was passiert:** Ein Update-Name wie Update "A" erzeugt beim Neuanlegen
ungueltiges TOML. Backslashes/Zeilenumbrueche in interpolierten Strings sind
ebenfalls nicht allgemein abgesichert.

**Beleg:**
```text
name            = "{name}"
description     = "{description}"
```
TEMPLATE.format mit Update "A" scheiterte beim anschliessenden tomllib.loads.

**Sicherheit:** bestaetigt (Vorlage und TOML-Parser ausgefuehrt).

**Vorschlag:** TOML-Strings ueber einen geprueften gemeinsamen Encoder ausgeben
und die vollstaendige Ausgabe vor Schreiben validieren.

### C7 [mittel] bin/win/probe.py:314 - Veralteter Herstellername bei gleicher Groesse

**Was passiert:** Jemand ersetzt den Installer manuell durch eine andere, gleich
grosse Datei. Der alte vendor_filename bleibt gueltig und liefert weiterhin den
Versionsvorschlag der alten Datei.

**Beleg:**
```python
if old.get("vendor_filename") and old.get("vendor_filename_size") == size:
    return old["vendor_filename"]
```
Mit altem setup-1.0.exe und identischer Groesse kam der alte Name unveraendert
zurueck.

**Sicherheit:** bestaetigt (Funktion ausgefuehrt).

**Vorschlag:** Groesse nicht als Herkunftsnachweis darstellen. Bei nicht durch
den Beschaffungsweg bestaetigter Ersetzung den Namen verwerfen oder ausdruecklich
als unbestaetigte Historie kennzeichnen. Keine automatische Versionsuebernahme
aus dieser Historie.

## Korrekturen und Nachpruefung

- C1/C3: MSU-Uebernahme bereitet den vollstaendigen Produktstand in einem
  eigenen Verzeichnis vor. Eine andere gleich grosse Quelle wird kopiert,
  nicht uebersprungen. Kopier-/Metadatenfehler lassen den bisherigen Bestand
  unberuehrt.
- Grosse unveraenderte Dateien werden beim Vorbereiten nach Moeglichkeit
  hart verlinkt; falls das Dateisystem dies nicht erlaubt, erfolgt eine
  ausdruecklich protokollierte Kopie. Der Kopierweg ersetzt Dateien atomar,
  schreibt also nicht in gemeinsam genutzte alte Inodes.
- C2/C4: refresh_toml verwendet den geprueften Einzelwertschreiber aus review
  statt eines zweiten Zeilenparsers. Der jeweils andere Erkennungsschluessel
  wird beim Wechsel zwischen Zielbuild und KB entfernt, der neue angelegt.
- C5: Neuanlage reserviert die Produktwurzel vor dem eigenen Fehler-Cleanup.
  Scheitert die Reservierung, wird kein fremdes Verzeichnis entfernt.
- Commitfehler stellen den alten Stand wieder her. Scheitert auch diese
  Wiederherstellung, bleibt die Sicherung erhalten und die Meldung nennt sie.
  Arbeits-/Sicherungsverzeichnisse werden vom Transfer ausgeschlossen.
- **Vorher/nachher:** Vier neue Kernregressionen waren zuvor rot und sind
  jetzt gruen. Drei weitere pruefen Metadatenfehler trotz Hardlinks sowie
  Commit-/Ruecksetzfehler. Ein weiterer Test prueft den jetzt gemeinsam mit
  review verwendeten Stringencoder der Neuanlage. Zusammen mit bestehenden MSU-Tests 37 Tests
  erfolgreich, enthalten in der gemeinsamen Endpruefung.
  Neue Tests: [test_import_safety.py](../tests/test_import_safety.py).
- **Offen:** C6 ist nicht vollstaendig behoben: ungueltige neue Vorlagen
  werden vor Freigabe abgelehnt, aber noch nicht alle Namen automatisch
  korrekt kodiert. C7/C8 sowie gleichzeitige Bearbeitung desselben
  Produkts durch mehrere Prozesse bleiben offen.
- **Zweite Tranche, C9:** CLI unterstuetzt --kb und uebernimmt KB-/Build-/Versions-
  Metadaten nur aus der ausdruecklich zuerst genannten Zieldatei. Ein Checkpoint
  fuellt keine fehlenden Zielangaben auf. Explizites --kb ohne --build unterdrueckt
  eine abgeleitete Buildnummer. Gegenbeispiele und Abnahme stehen in
  [test_preflight_safety.py](../tests/test_preflight_safety.py).

## Weitere Pruefergebnisse

- EXE-Version: ProductVersion, dann FileVersion, dann feste Versionsstruktur.
  Wrapper-Hinweise markieren Versionen als nicht vertrauenswuerdig.
- Dateiname/URL liefern nur version_from_name; generate bevorzugt ausdrueckliches
  source.version, sonst eine vertrauenswuerdige Dateiversion. Kein belegtes
  automatisches Ueberstimmen durch Namensvorschlag.
- Unbekannte EXE ergab "", reine .wixburn-Signatur generic; Kombination
  .wixburn plus Inno-Signatur ergab wegen Prioritaet inno. Das ist ein
  synthetischer Hinweis, KEIN Nachweis eines falsch klassifizierten realen Bundles.
- MSI ohne File-Eintraege mit EXE-CustomAction wird als Wrapper markiert.
- ZIP mit vorangestellter EXE wird vom automatischen blanken ZIP-Weg nicht
  ausgepackt. probe kann den Inhalt als Hinweis nennen.
- archive.choose verlangt genau einen Kandidaten; extrahiert wird nur an dest,
  mit .part/replace und Groessenlimit. Mehrdeutigkeit wird nicht geraten.
- Inno prueft CRCs, abgeschnittene Bloecke und Referenzkonsistenz; Fehler werden
  als inno_note sichtbar. Der entpackte Speicherbedarf ist nicht separat begrenzt;
  keine grosse Speicherbelastungsprobe ausgefuehrt.
- Gleiche KB in zwei Produkten wird nicht projektweit dedupliziert.
  Getrennte Produktpfade verhindern direkte Dateikollision; eine globale
  KB-Eindeutigkeitsregel waere wegen unterschiedlicher Zielplattformen nicht ohne
  fachliche Vorgabe sinnvoll.
- ID-Anfang Punkt/Bindestrich wird in newproduct abgelehnt; a.b und a-b akzeptiert.
  Eine allgemeine ID-Laengengrenze fehlt. Keine spezifische opsi-Grenze geraten.

## Tests

104 Tests aus test_probe, test_inno, test_archive und test_msuimport: OK.
Netzwerkfunktionen und Zugriff auf die geheime Konfiguration wurden im
Testprozess ausdruecklich blockiert. Tests verwendeten eigene temporaere
Verzeichnisse ausserhalb der Produktdaten; keine bleibenden Programmdateien
erzeugt, Bytecode deaktiviert.

Die Quellpruefung im bestehenden HandoverOrderTest bestaetigt Schutz vor einem
falschen QUELLhash, aber nicht vor einem spaeteren Kopierfehler oder einem
anderen gleich grossen Ziel. Das ist sinnvolle, jedoch unvollstaendige Abdeckung.

## Verbesserungen

1. Einen gemeinsamen TOML-Aenderungsweg nach Korrektur von A1/A2 verwenden.
   Aufwand mittel; Nutzen: zweite auseinanderlaufende Parserlogik entfaellt.
2. MSU-Ziel und Herkunft der einzelnen Vorschlaege als reine Funktionen
   aus dem Dialog herausloesen. Aufwand klein/mittel; Nutzen: keine Tk-Attrappen
   fuer fachliche Zielauswahl erforderlich.
3. Fehler beim Vorbereiten und beim Uebernehmen unterscheiden. Aufwand klein;
   Nutzen: Meldung sagt, ob alter Bestand unveraendert ist oder Wiederherstellung
   noetig waere.

## Verdachtsfaelle

| Fall | Ergebnis |
|---|---|
| Alte vendor_filename | besteht im Gleichgroessen-Randfall, C7; nur Vorschlag, keine automatische Paketversion |
| MSU-Auswahl nach Groesse | besteht, C8; verletzt die vorgegebene Nicht-raten-Regel |
| F1/F4/F5/F6/F7 | in den Folgeabschnitten D/E zu klaeren |
| F2/F3/F8 | siehe Bericht B, keine Neubewertung durch C |

## Geprueft und in Ordnung

- Versionsquellen und ausdrueckliche Vorgabe grundsaetzlich getrennt.
- Archivmehrdeutigkeit wird erklaert abgebrochen; stabiler Repository-Dateiname.
- Normaler newproduct-Fehlerpfad entfernt die selbst angelegte Teilanlage;
  Ausnahme ist der Besitzkonflikt C5.
- Veraltete MSU-Dateien werden grundsaetzlich aus der Zielmenge entfernt,
  allerdings zeitlich zu frueh (C3).
- Bekannte abweichende Zielbuildnummer wird im GUI geprueft.

## Nicht geprueft

- Reale Hersteller-EXE/MSI/Signaturen: keine Installer gestartet.
- Gleichzeitige echte Schreibprozesse: Besitzfehler nur instrumentiert.
- Globale KB-Deduplikation fachlich nicht gefordert oder pauschal empfohlen.
- Vollstaendige Dokumentationspruefung und Gesamtsuite bleiben Teil H.

## Fehlende Tests

1. test_msu_same_size_different_source_is_replaced - Keine falsche Gleichheit.
2. test_msu_copy_failure_preserves_old_package - Altbestand bei IO-Fehler behalten.
3. test_msu_refresh_ignores_toml_inside_advice - Nur echte Felder aendern.
4. test_msu_detection_switch_is_explicit_and_consistent - Genau aktiver Nachweis.
5. test_newproduct_race_never_deletes_other_owner - Kein fremdes Cleanup.
6. test_msu_quoted_metadata_roundtrips_toml - Namen und Pfade sicher ausgeben.
7. test_vendor_filename_equal_size_is_not_verified_provenance - Keine alte Herkunft.
8. test_msu_ambiguous_target_requires_selection - Kein Groessenraten.
9. test_msu_cli_accepts_kb_only_target - CLI/GUI-Fachlogik konsistent.
10. test_msu_target_metadata_does_not_depend_on_input_order - Ziel entscheidet.
