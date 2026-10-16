# Review Teil C - Analyse und Anlegen

> Nachpruefung am 15.10.2026: Erste Import-/Schreibschutzkorrekturen umgesetzt.
> Der urspruengliche Befundstand folgt unten; aktueller Stand im Abschnitt
> "Korrekturen und Nachpruefung".
> Am 16.10.2026 wurde C8 auf Nutzerauftrag korrigiert; neuester Stand im
> Schlussabschnitt "Umsetzung von C8 am 16.10.2026". Aeltere Offenmeldungen
> und Fehlerablaeufe bleiben als historische Nachweise erhalten.
> Anschliessend C6 und die Produktvorlagen abgesichert; aktueller Stand
> im Schlussabschnitt "Korrektur von C6 und Vorlagenabsicherung".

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

**Sicherheit:** urspruenglich nur gelesen. Am 16.10.2026 sind die
Vorbelegungs-/Vorschlagsfehler und das Umschalten auf einen hinzugefuegten
aelteren Kandidaten mit AST-isolierten Originalfunktionen bestaetigt;
keine produktive GUI gestartet. Siehe die konkreten Nachweise unten.

**Vorschlag:** Bei mehreren Kandidaten ohne eindeutige Metadaten eine explizite
Zielwahl verlangen. Vorschlaege vom gewaehlten Ziel ableiten; widersprechende
Quellen nicht nach Reihenfolge vermischen.

**Nutzerpriorisierung und Loesungsabgrenzung am 16.10.2026:**
C8 hat Vorrang vor E11; parallele Panel-/CLI-Auftraege sind im vorgesehenen
Betrieb sehr unwahrscheinlich, E11 wird niedrig priorisiert zurueckgestellt.
Der Nutzer hat Dateierstellungsdatum plus SHA256 als moegliche Ergaenzung
angesprochen. Noch keine C8-Codeaenderung oder neue Hashpflicht beschlossen.

Die aktuelle GUI waehlt unter neuen Dateien nach Buildnummer, ersatzweise
nach Groesse. Auch bei manueller Zielwahl bezieht `apply_suggestion` Angaben
weiterhin aus der gesamten Dateiliste; `suggestion` nimmt je Feld den ersten
verfuegbaren Wert. Zielwahl und Zuordnung der Vorschlagswerte sind daher
gemeinsam zu betrachten, nicht nur das Ranking.

[Windows-Updates](windows-updates.md#4-woher-die-angaben-kommen) dokumentiert
bereits einen Fall mit gleicher KB, gleichem Build und gleichem Datum, aber
unterschiedlicher Dateigroesse und SHA256. MSU-Begleitdaten koennen SHA256
enthalten; vorhandene erwartete Hashes werden nach dem Kopieren geprueft.
Das identifiziert Inhalte gegen die jeweilige Erwartung, bestimmt allein
aber weder Ziel-/Checkpointrolle noch Update-Reihenfolge.
Ein lokales Dateierstellungsdatum ist ebenfalls kein verlaesslicher Nachweis
des Microsoft-Veroeffentlichungsdatums.

Dateifingerabdruecke beruehren zusaetzlich C7: Herkunft darf nicht allein
wegen gleicher Groesse weitergelten. Ein erst nachtraeglich berechneter Hash
beweist ohne frueheren Vergleichswert nicht, dass alte Herkunftsdaten passen.
Moegliche zusaetzliche Hashberechnungen grosser MSU-Dateien muessten den
Tk-Faden frei halten. Diese Punkte sind Loesungsanforderungen/-optionen,
kein Nachweis einer schon korrigierten C8-Implementierung.

**Konkrete Nachpruefung nach Nutzerbeispiel am 16.10.2026:**

Das Beispiel ist bereits im lokalen Produktbestand nachvollziehbar, nicht
nur eine theoretische Mehrdateienkonstellation:

- `products/win11-25h2-cumulative/product.toml` nennt als Installer
  `windows11.0-kb5129195-x64.msu` und als Zielbuild `26200.9457`.
- Die danebenliegende `version.json` nennt dieselbe Zieldatei und denselben
  Build, aber auf oberster Ebene `kb: KB5121003`; ihre Beschreibung nennt
  dagegen KB5129195.
- Originales `known_product` und AST-isoliertes `load_existing` uebernehmen
  genau diesen Mischstand in die Formularwerte: Ziel KB5129195, Build
  26200.9457, KB-Feld KB5121003. Die Originalpruefung `check` liefert dafuer
  eine leere Fehlerliste. Sie vergleicht keine Ziel-KB mit dem KB-Feld.
  Der urspruengliche Entstehungszeitpunkt der veralteten KB ist damit nicht
  nachgewiesen; ihre heutige Uebernahme und fehlende Pruefung sind es.

Zwei weitere synthetische Faelle mit Originalfunktionen bestaetigen:

1. Eine erste Datei liefert nur die alte KB, die zweite liefert Zielbuild
   und neue KB. Trotz ausgewaehlter zweiter Zieldatei zeigt
   `apply_suggestion` den neuen Build zusammen mit der ersten, alten KB.
2. Ein bereits gewaehltes Ziel mit synthetischem Build `26200.200` wird beim
   Hinzufuegen genau einer aelteren Voraussetzung mit Build `26200.100`
   automatisch durch diese ersetzt. `take_in` betrachtet fuer die neue
   Zielwahl nur die gerade hinzugefuegten Dateien. Hinzufuegen einer
   Voraussetzung und bewusstes Wechseln des Ziels sind nicht getrennt.

Zusaetzlich erlaubt `may_overwrite` das Aktualisieren nur bei leerer Herkunft
oder Herkunft `produkt`, nicht bei automatisch aus `readme.md` gefuellten
Werten. Damit bleiben auch automatische Vorschlaege teilweise wie manuelle
Eingaben stehen. `write_version_json` bevorzugt eine nichtleere Formular-KB
gegenueber der KB im Zieldateinamen; der widerspruechliche Wert kann dadurch
erneut gespeichert werden.

Die Zielrangfolge benutzt Build und Groesse, keine numerische KB-Sortierung.
Die gemeinsame Dialoglogik betrifft alle MSU-Produkte, nicht nur das
genannte Kumulativupdate. Beim aktuellen Produkt wird die Clienterkennung
laut `product.toml` ueber den Build gesteuert; die falsche zusaetzliche
KB ist fuer sich noch kein Nachweis einer falschen Clientinstallation.

Checkpoint-Prinzip nach [Microsoft Learn](https://learn.microsoft.com/en-us/windows/deployment/update/catalog-checkpoint-cumulative-updates):
Ein Zielupdate kann bestimmte fruehere Checkpoint-Updates voraussetzen.
In das DISM-Verzeichnis gehoeren nur das Ziel und seine passenden
Voraussetzungen, nicht beliebige alte MSU-Dateien. Deren Zusaetze duerfen
das bewusst gewaehlte Ziel nicht still ersetzen.

Die AST-Nachpruefung importierte weder Panel noch MSU-Anwendungsmodul,
sondern fuehrte ausgewaehlte Originalfunktionen mit einfachen
Variablen-/Umgebungsattrappen aus. Produktmetadaten wurden nur gelesen;
keine MSU-Inhalte gelesen oder gehasht, keine Produktdateien geaendert,
kein Panelstart, Serverzugriff, Sync, Paketbau oder Lesen der echten
Geheimkonfiguration. C8 bleibt offen; noetig ist eine gemeinsame Korrektur
von Ziel-/Checkpointrollen, zielgebundenen Angaben, Aktualisierungsregeln
und Konsistenzpruefung, nicht nur ein neues Datums-/Hashfeld.

**Nachpruefung der echten Download-Begleitdaten am 16.10.2026:**
Der Nutzer nennt den Nachbarbestand
`G:\develop\win11-offline-updater\Downloads\KB5129195_2026-09-14_Cumulative-25H2-x64`.
Dort ist eine `readme.md`, aber keine JSON-Begleitdatei vorhanden.
AST-isoliertes originales `knowledge_about` mit leerem zentralen Index liest
aus dieser echten Begleitdatei KB5129195, Version 2026.09.14, Build
26200.9457, Groesse 4639422594, den vollstaendigen erwarteten SHA256 und
Signaturstatus `Valid / Microsoft` korrekt ein. Diese Werte wurden
ausdruecklich geprueft; die MSU selbst wurde nicht gelesen/gehasht.
Die widerspruechliche Produkt-KB stammt damit nicht aus einem falschen
KB-Wert dieser Download-Readme. Der konkrete historische Speicherablauf
bleibt ungeklart.

Die Readme-Auswertung ist ein ausdruecklich implementierter Quellweg:
nebenliegende `version.json` vor `readme.md`, danach Ergaenzungen aus
dem zentralen Manifest; dessen gepflegter Name und Produkt-ID haben eine
Sonderregel. Bei Uebernahme wird eine normalisierte `version.json` beim
OPSI-Produkt gespeichert. Der Parser liefert fuer den genannten Download
konsistente Werte; die nachgewiesenen Formular-/Zielbindungs- und
Wiederladeprobleme bleiben davon getrennt offen. Keine Produkt- oder
Anwendungsaenderung durch diese Nachpruefung.

**Historische Ablaufklaerung am 16.10.2026 nach 16:20 Uhr:**

Git grenzt den ersten versionierten Widerspruch auf Commit `432c8bc`
vom 16.09.2026 um 10:37:12 +0200 ein. Im Elternstand gehoeren
Installer, Dateieintrag und oberste KB noch zu KB5121003 mit Build
26200.9168. Der Commit wechselt Installer, Dateieintrag, Datum, Build,
Beschreibung und Dateifingerabdruck auf KB5129195 / 26200.9457, laesst
aber die oberste KB5121003 unveraendert. Der Fehler bestand damit vor
den Reviewkorrekturen vom Oktober; der aktuelle Produktstand ist
bezueglich dieser Metadaten kein ungespeicherter lokaler Unterschied.

Eine vollstaendige Metadatenreproduktion verwendet die Originalfunktionen
aus genau diesem Commit, damals noch im grossen `opsi_panel.py` und
mit deutschen Funktions-/Feldnamen:

1. Alten Produktstand aus dem Elterncommit in einem temporaeren
   Wegwerfverzeichnis laden. Die alte MSU wird nur durch eine leere
   Dateiatrappe vertreten; keine produktive Datei wird kopiert.
2. Neue Datei aus dem echten Downloadordner hinzufuegen. Die vorhandene
   Readme wird korrekt gelesen. Die alte Datei steht in der internen
   Dateireihenfolge aber weiterhin zuerst.
3. Fuer Version und Build liefert die alte Produktdatei ohne Begleitdatei
   keine Werte; diese kommen daher aus der neuen Readme. Fuer KB liefert
   schon der alte Dateiname KB5121003. Die Suche endet beim ersten
   nichtleeren Wert und nimmt nicht die KB der markierten neuen Zieldatei.
4. Alte Datei entfernen. `entfernen` zeichnet nur die Liste neu, berechnet
   die Vorschlaege aber nicht neu. Auch ein im Versuch zusaetzlich
   ausdruecklich ausgeloestes Neuberechnen repariert die KB nicht:
   ihre Herkunft ist nun `datei`, die Ueberschreibregel erlaubt aber
   nur leere Herkunft oder `produkt`.
5. Die Originalpruefung akzeptiert den Mischstand ohne Beanstandung.
   Die Original-TOML-Aktualisierung schreibt den neuen Installer und Build.
   `schreibe_version_json` bevorzugt die nichtleere alte Formular-KB
   gegenueber der KB des Zieldateinamens und speichert sie erneut.
6. Wieder oeffnen: Die neue Buildnummer kommt aus `product.toml`,
   die alte KB aus `version.json`; derselbe Widerspruch erscheint wieder.

**Ergebnis:** Das mit den Originalfunktionen erzeugte JSON stimmt als
vollstaendiges geparstes Objekt mit der historischen `version.json`
aus Commit `432c8bc` ueberein, einschliesslich Beschreibung, Zielmarkierung,
SHA256, Groesse und Signatur. Kontrollfall mit umgekehrter Bedienreihenfolge
("erst alte Datei entfernen, dann neue hinzufuegen") erzeugt dagegen die
korrekte KB5129195; alle uebrigen JSON-Werte bleiben identisch.
Beide Varianten wurden bis Speichern und Wiederladen mit Assertions geprueft.

Die Reproduktion liegt ausserhalb des Repositorys im Sitzungsartefakt
`files\trace_historical_msu_metadata.py`; Aufruf mit `python -B`.
Der Versuch verwendet die heutige, in den relevanten Werten passende
Download-Readme, nicht eine bewiesenermassen am 16.09. benutzte Originalkopie.
MSU-Kopieren/Installation wird nicht ausgefuehrt; nur kleine Dateiatrappen
und Metadaten im automatisch bereinigten temporaeren Produktbestand.
Weder historisches Panel noch Importmodul werden importiert/gestartet;
ausgefuehrt werden AST-isolierte Originalfunktionen. Ein Debuggerstart war
wegen fehlendem `debugpy` nicht verfuegbar; keine Installation vorgenommen.
Die nachfolgende direkte Python-Ausfuehrung war erfolgreich.

Damit ist die technische Entstehungs- und Speicherungskette reproduziert.
Welche Klickfolge der Nutzer damals tatsaechlich verwendet hat, belegen
die verfuegbaren Daten nicht. Die zehn vorhandenen Sitzungslogs enthalten
keinen Treffer fuer die beteiligten KBs oder eine passende MSU-Uebernahme.
Git belegt den Bestandswechsel, nicht die damaligen einzelnen Bedienaktionen.
Keine echte Produkt-/Anwendungsaenderung, Geheimkonfigurationszugriff,
Serveraktion, Paketbau, neue Abhaengigkeit oder Commit.

**Nutzer-Liveabgleich mit dem Oktoberupdate am 16.10.2026:**

Der Nutzer fuegte im laufenden Panel KB5127648 aus dem Downloadordner
`KB5127648_2026-10-13_Cumulative-25H2-x64` hinzu, ohne die bisherige
MSU zuerst zu entfernen und ohne zu uebernehmen. Gemeldete Formularwerte:

| Feld | Vorher | Nach Hinzufuegen |
|---|---|---|
| Version | 2026.09.14 | 2026.10.13 |
| Zielbuild | 26200.9457 | 26200.9711 |
| KB | KB5121003 | KB5129195, weiterhin falsch fuer das neue Ziel |

Die echte neue Readme nennt dagegen konsistent KB5127648, Datum
2026-10-13 und Build 26200.9711. Es liegt keine JSON-Begleitdatei
im Downloadordner. AST-isolierte aktuelle Originalfunktionen
`load_existing`, `take_in`, `apply_suggestion`, Parser und `current_values`
reproduzieren die vom Nutzer gemeldeten Vorher-/Nachherwerte exakt.
Der zentrale Index war dabei leer; die echte Geheimkonfiguration wurde
nicht gelesen.

Die erste vorhandene Produktdatei liefert ihre KB5129195 aus ihrem
Dateinamen, die zweite Datei liefert die neuen Angaben aus ihrer Readme.
In der isolierten Reproduktion ist die neue MSU als Ziel markiert;
die KB-Suche nimmt trotzdem den ersten Dateitreffer. Zusaetzlich bleibt
in `current_values` die alte September-Beschreibung erhalten, da
`side_values["description"]` nur bei leerem Inhalt ergaenzt wird.
Dieser Beschreibungswert stammt aus der isolierten Ausfuehrung, nicht aus
einer vom Nutzer gemeldeten sichtbaren Formularanzeige.

Das Beispiel bestaetigt auch, dass die numerisch groessere KB5129195
nicht das neuere dieser beiden Updates ist: das Oktoberziel KB5127648
hat die kleinere KB-Nummer. Die aktuelle Zielrangfolge benutzt aber
ohnehin Build/Groesse, nicht die KB.
Die gespeicherten Produktdateien sind weiterhin unveraendert gegenueber
Git; kein Kopieren/Hashen der MSUs und keine Uebernahme durch den Assistenten.
Der Liveabgleich bestaetigt den Fehler, er ist keine Freigabe des
widerspruechlichen Formularzustands zum Speichern.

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

## Umsetzung von C8 am 16.10.2026

Der Nutzer hat die sichere Automatik freigegeben: Eindeutig hoehere Builds
derselben Buildreihe wechseln das Ziel; aeltere Checkpoints nicht.
Bei unbekannten, gleichrangigen oder verschiedenen Buildreihen wird eine
bewusste Zielwahl verlangt. Eine einzelne Datei ohne weitere Kandidaten
hat eine eindeutige Rolle. Groesse und numerische KB-Reihenfolge spielen
keine Rolle. Entfernen des Ziels waehlt nicht still eine Voraussetzung
als Ersatz.

[panel_msu.py](../bin/win/panel_msu.py) haelt die Metadaten bei jeder Datei.
Automatische KB-, Build-, Datums- und Beschreibungswerte stammen gemeinsam
vom markierten Ziel und werden bei jedem Zielwechsel erneuert, auch beim
zweiten Update im selben Dialog. Fehlende Werte werden geleert, nicht aus
Checkpoints oder dem alten Ziel ergaenzt. Manuelle Eingaben bleiben
geschuetzt; bekannte Konflikte sperren die Uebernahme.
Die Update-Beschreibung wechselt ebenfalls; eine vorhandene selbst
gepflegte `[product] description` bleibt wie bisher unangetastet.
Fehlerhafte neue Dateimetadaten werden explizit protokolliert und lassen
keine teilweise hinzugefuegte Dateiauswahl zurueck.

[msuimport.py](../bin/win/msuimport.py) prueft die Zielkonsistenz gemeinsam
fuer Dialog und Importkern vor Dateiaenderungen; der Metadatenschreiber
weist ebenfalls widerspruechliche Zielangaben ab. Eine fehlende KB wird
im Kern vor dem Schreiben des Erkennungswegs aus dem Zieldateinamen
abgeleitet, damit TOML-Erkennung und JSON-Angaben nicht auseinanderlaufen.
Die CLI uebernimmt auch die Zielbeschreibung. Ihre expliziten Version-/
Build-/KB-Optionen bleiben bewusste Vorgaben; eine zum Dateinamen
widerspruechliche KB bleibt unzulaessig.

Die normalisierte `version.json` erhaelt optionale `files[].metadata`
mit den Angaben je Datei. So funktionieren Wiederladen und spaeteres
Umschalten auf einen bekannten Checkpoint ohne Verlust seiner Werte.
Globale Zielangaben werden nicht auf andere JSON-Dateieintraege oder
Readme-Checkpointzeilen uebertragen; unbekannte Dateinamen uebernehmen
keine fremden Begleitdaten. Alte Einzeldatei-Formate bleiben lesbar.
Eine veraltete gespeicherte Produkt-KB wird bei eindeutigem Zieldateinamen
im Dialog mit Warnung korrigiert, erst Uebernehmen schreibt den Bestand.
Keine direkte Korrektur der echten Produktdateien durch den Assistenten.

### Nachweise

**470 gezielte Windows-Tests und 346 kopflose WSL-Testausfuehrungen
erfolgreich.** Darunter 37 neue Methoden in
[test_panel_msu.py](../tests/test_panel_msu.py): vier echte isolierte
Tk-Dialogfaelle und 33 kopflose Fach-/Originalfunktionsfaelle.
Sechs Kernregressionen scheiterten zuerst am vorherigen Code.
Eine zusaetzliche Backend-Regression zeigte anschliessend eine fehlende
KB-only-Erkennung trotz gefuelltem JSON; die KB wird nun vor beiden
Schreibwegen gemeinsam abgeleitet. Alle abschliessenden Laeufe erfolgreich.

Geprueft sind beide Hinzufuege-/Entfernreihenfolgen, zwei Updates im selben
Dialog, aeltere Checkpoints, Gleichstand/andere Buildreihe/unbekannte Daten,
manuelle Konflikte, explizite Zielwahl, Entfernen des Ziels, KB-only-Wechsel,
falsche Begleitdaten, fehlerhafte verschachtelte Metadaten ohne Teilauswahl,
Importablehnung vor Dateiaenderungen und echtes Speichern/Wiederladen
synthetischer Produkte mit beiden Dateimetadatensaetzen.
Der bisherige KB-only-Test verwendete versehentlich eine andere KB im
Dateinamen; die Erfolgsfixture wurde konsistent gemacht, ein eigener
Negativfall prueft nun den Widerspruch.

Mit aktuellen AST-isolierten Originalfunktionen und den echten lokalen
Begleitdaten des Nutzerbeispiels ebenfalls geprueft:
Vorbelegung KB5129195 statt der veralteten gespeicherten KB5121003;
nach Hinzufuegen des Oktoberupdates KB5127648, Datum 2026.10.13,
Build 26200.9711 und exakt dessen Oktober-Beschreibung, keine Prueffehler.
Nur Metadaten gelesen, keine echten MSUs kopiert oder gehasht.

Syntax von 19 Pythondateien und Beispiel-TOML erfolgreich geprueft.
Pylance in den betroffenen Anwendungsmodulen und dem neuen Testmodul
ohne Fehler-/Warndiagnosen; nur Informationshinweise. Die beiden
aufgeloesten Anwendungsaufrufe der erweiterten `check`-Signatur sind
kompatibel; weitere Aufrufe sind durch die Tests ausgefuehrt.
Der geschuetzte Sitzungstreiber sperrt Geheimkonfiguration und
Python-Netzzugriff. Kein Tk unter WSL nachinstalliert.

### Abschluss und Grenzen

C8 ist im vereinbarten Umfang korrigiert. Zu diesem Zwischenstand blieben
C6/C7, E11 und Clientintegration offen; C6 siehe folgenden Nachtrag.
Die notwendige Checkpoint-Kette wird nicht aus KB-Nummern
erraten oder automatisch nachgeladen; der Nutzer stellt die passenden
Voraussetzungen zusammen. Keine neue SHA256-Pflicht, Datumsheuristik oder
Mehrprozesssperre. Keine Abhaengigkeit hinzugefuegt, kein produktiver
Panel-/Starterstart durch den Assistenten, kein Serverzugriff, Sync, Build
oder Commit. README, Anleitung und Reviewstatus sind aktualisiert.
Nach einem Codeupdate muss das Panel neu gestartet werden; ein bereits
geoeffneter Dialog verwendet weiterhin den zuvor geladenen Code.

## Korrektur von C6 und Vorlagenabsicherung am 16.10.2026

Die MSU-Neuanlage in [msuimport.py](../bin/win/msuimport.py) kodiert
Produktname, Beschreibung, Quelldateipfad, Datum und Erkennungswerte
mit dem vorhandenen TOML-Stringencoder. Die Beschreibung wird nicht mehr
durch Ersetzen von Anfuehrungszeichen veraendert. Auch die Ueberschrift
bleibt ein Kommentar bei mehrzeiligen Namen. Die fertige Vorlage wird
vor dem Schreiben geparst; die bestehende transaktionale Produktuebernahme
bleibt erhalten.

[newproduct.py](../bin/win/newproduct.py) verwendet fuer Datenwerte bereits
denselben Encoder und validiert nun zusaetzlich das fertige Dokument.
Dynamische Analysehinweise, Versionsvorschlaege und Featurelisten in
Kommentaren werden ebenfalls kodiert. Ein zuerst fehlschlagender Test
zeigte, dass ein Zeilenumbruch dort vorher echte TOML-Zuweisungen erzeugte;
ein weiterer belegte die fehlende Vorlagenvalidierung. Die Korrektur
betrifft die Darstellung, nicht die Fachbewertung der Analysevorschlaege.

C6 ist korrigiert, C7 bleibt offen. Nachweis: echte synthetische
MSU-Neuanlage mit Anfuehrungszeichen, Backslashes, Zeilenumbruechen und
Steuerzeichen erhaelt Name und Beschreibung exakt. Fuenf Varianten
mehrzeiliger Analysekommentare aendern keine Produktwerte; absichtlich
fehlerhafte Ausgabe wird vor Rueckgabe abgelehnt.
Gesamtnachweise dieser Tranche: 474 gezielte Windows-Tests erfolgreich,
344 WSL-Ausfuehrungen erfolgreich und drei Tk-Faelle dort uebersprungen,
einschliesslich sechs Shelltests in Wegwerf-Repositories.
Syntax 25 Pythondateien, Beispiel-TOML und Shellsyntax erfolgreich.
Details zur gemeinsamen Schreibabsicherung und ihren Grenzen in
[Teil A](review-teil-a.md#gemeinsame-toml-schreibabsicherung-am-16102026).
Keine echten MSUs gehasht oder kopiert, keine echten Produktdateien
veraendert und kein produktiver Panel-/Serverstart.

## Nutzer-Liveabgleich nach C8 am 16.10.2026

Das Nutzerlog von 18:33 bis 18:34 zeigt die erfolgreiche Uebernahme des
Oktoberziels inklusive SHA256-Pruefung. Die danach ausschliesslich
lesend geprueften gespeicherten Metadaten sind konsistent:
KB5127648 / 2026.10.13 / 26200.9711 / Oktober-Beschreibung.
Die KB-Warnung beim Oeffnen betraf den vorherigen Septemberbestand.
Keine erneute MSU-Pruefsummenberechnung oder Produktdateiaenderung durch
den Assistenten.

Die nachfolgende Fehlermeldung kam aus dem separaten Analysedurchgang:
bewusstes Ueberspringen und technische Fehler wurden gemeinsam gezaehlt.
Die Uebernahme wurde dadurch nicht rueckgaengig gemacht.
MSUs haben ausserdem absichtlich keine Dateiversion; angezeigt wird jetzt
das konfigurierte Paketdatum. Beide Anzeigen wurden nach Nutzerfreigabe
korrigiert, ohne uebersprungene Produkte weiterzuverarbeiten.
Nachweise und Grenzen in
[Teil D](review-teil-d.md#analyseanzeigen-und-ueberspringen-am-16102026).
