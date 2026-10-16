# Review Teil E - Server: Uebertragen, Bauen, Abfragen, Entfernen

> Nachpruefung am 15.10.2026: Erste Transfer-/Loesch-/Abrufkorrekturen umgesetzt.
> Aktueller Stand und eine Praezisierung des alten E5-Belegs im Abschnitt
> "Korrekturen und Nachpruefung".
> Fortsetzung am 16.10.2026: E3 ohne Codeaenderungen mit realem lokalem
> Entpacken nachgeprueft; aktueller Beleg steht am Dateiende.
> Anschliessend am 16.10.2026 auf Nutzerfreigabe lesende Serverinventur;
> Umfang und Ergebnisse im Schlussabschnitt "Lesende Serverpruefung".
> Nachtrag um 12:33 Uhr: WSL-Quelladressbindung erfolgreich geprueft;
> siehe "WSL-Quelladressbindung", weiterhin ohne Code-/Routenaenderung.
> Anschliessend auf ausdruecklichen Auftrag implementiert: wsl_source_ip
> und separater WSL-Paneltest. Aktueller Umsetzungsstand am Dateiende.
> Neuester Stand: E3 nach abgestimmtem Umfang korrigiert; siehe
> "Umsetzung von E3 am 16.10.2026". Die alten E3-Belege bleiben historische Regressionen.

Stand: 15. Oktober 2026.

Der normale Bauablauf wertet Generator-, Paketbau- und Einspielfehler getrennt
aus; eine fehlgeschlagene Generierung wird nicht einfach paketiert. Die
Uebertragungswege verhalten sich jedoch unterschiedlich, und mehrere Rueckgaben
verwechseln eine unvollstaendige oder fehlgeschlagene Aktion mit Erfolg.
Besonders dringend sind die unvalidierten Cleanup-Pfade und das Mituebertragen
der lokalen Geheimkonfiguration beim rsync-Weg.

Untersucht: [transport.py](../bin/win/transport.py),
[sync.ps1](../bin/win/sync.ps1), [opsi-build.sh](../bin/build/opsi-build.sh),
[depot-list.py](../bin/build/depot-list.py),
[product-remove.py](../bin/build/product-remove.py) und deren Panel-Aufrufer.
Keine SSH-Verbindung, kein Netzwerk, kein Start des Panels oder von sync.ps1.
Die echte bin/win/config.toml wurde nicht gelesen. Reproduktionen verwendeten
Originalfunktionen mit Speicherpuffern beziehungsweise ersetzten Prozess- und
Dateisystemgrenzen; kein entfernter Loeschbefehl wurde ausgefuehrt.

## Fehler

### E1 [kritisch] bin/win/panel_runner.py:178 - Cleanup akzeptiert Pfade als Produkt-ID

**Was passiert:** Der CLI-Parser uebernimmt IDs aus --products ungeprueft.
Bei cleanup wird eine ID wie ../products an build/ angehaengt; der entstehende
Pfad bezeichnet nicht mehr ein Build-Produkt, sondern das Quellverzeichnis
products/. Damit ist auch Verlust von product.toml moeglich. Die lokale
Existenzpruefung verhindert serverseitiges Cleanup bewusst nicht.

**Beleg:**
```python
build_dir = remote_root + "/build/" + product_id
server.ssh(cleanup_command(products, server.remote), log=self.log)
```
run_cli nimmt die Zeichenkette in Zeile 802 an; Runner.run laesst cleanup auch
ohne lokales Produkt durch. Die echte Runner.run-Funktion mit dieser ID und
einem ausschliesslich aufzeichnenden Server erzeugte den Pfad
build/../products und meldete das Produkt erfolgreich.

**Sicherheit:** bestaetigt fuer Eingabeannahme, durchlaufenen Kontrollfluss und
Befehlsbildung. Keine echte Loeschung und kein Serverlauf.

**Vorschlag:** Dieselbe gueltige ID-Grammatik an CLI-/Runner-Eingang UND vor
jedem destruktiven Pfadaufbau pruefen; Pfadtrenner und Traversierung ausschliessen.
Zusaetzlich sicherstellen, dass das normalisierte Ziel strikt unter build/ liegt.
Die Korrektur darf normale IDs mit Punkt oder Unterstrich nicht ausschliessen.

### E2 [hoch] bin/win/transport.py:351 - rsync uebertraegt lokale Geheimkonfiguration

**Was passiert:** Beim rsync-Sync ist bin/win/config.toml Teil der Quelle und
von keinem Ausschlussmuster erfasst. Anders als beim Archivweg kann sie auf dem
Server landen.

**Beleg:**
```python
for name in ANY_EXCLUDES:
    cmd.extend(["--exclude", name])
```
ROOT_EXCLUDES umfasst nur build, dist, logs; ANY_EXCLUDES nur .git,
__pycache__, .vscode, .pytest_cache. Die erzeugte echte Argumentliste enthaelt
keinen config.toml-Ausschluss. _repo_filter verwirft dagegen einen synthetischen
TarInfo-Eintrag bin/win/config.toml.

**Sicherheit:** bestaetigt durch Argument- und Filterausfuehrung; Dateiinhalt
weder gelesen noch uebertragen.

**Vorschlag:** Im rsync-Weg mindestens /bin/win/config.toml explizit ausschliessen
und die Filter beider Wege durch dieselben Transferfaelle testen. Eine eventuell
bereits vorhandene Serverkopie ist separat zu behandeln; ein neuer Ausschluss
entfernt sie nicht automatisch.

### E3 [hoch] bin/win/transport.py:673 - Archiv-Sync ist kein konsistenter Spiegel

**Was passiert:** tar xzf - legt Dateien ueber den vorhandenen Stand, entfernt
aber keine lokal geloeschten Dateien. Ein beim MSU-Wechsel lokal entfernter
Vorgaenger bleibt dadurch auf dem Server und kann erneut ins Paket gelangen:
Der Generator kopiert bei solchen Typen alle Dateien des Quellordners.
Auch weggefallene Werkzeuge bleiben beim Werkzeugabgleich liegen.

**Beleg:**
```python
"mkdir -p {0} && cd {0} && tar xzf -".format(shlex.quote(self.remote))
if os.path.isfile(full):
    shutil.copy2(full, os.path.join(client_data, "files", name))
```
Die zweite Stelle steht in generate.py:1806. Weder _sync_up_scp noch sync_tools
gleicht nach dem Auspacken die entfallenen Dateien ab. Der neue Werkzeugmerkzettel
wird trotzdem geschrieben und kann kuenftig Gleichstand anzeigen.

Zusaetzlich liefert _repo_filter fuer nicht ausgewaehlte Produkte weiterhin
product.toml und probe.json, laesst aber deren files/ weg. Eine solche
Serverquelle besteht dann aus neuen Metadaten und alten oder fehlenden Installern.
StagingLastTest.test_repository bestaetigt diese Auswahl ausdruecklich.

**Sicherheit:** bestaetigt durch Filter-/Archivtests und den gelesenen
Auspack-/Generatorpfad; kein echter Remote-Sync oder Paketbau ausgefuehrt.

**Vorschlag:** Ausgewaehlte Produktquellen als vollstaendige Einheiten vorbereiten
und erst nach erfolgreicher Uebertragung austauschen. Nicht ausgewaehlte
Produktquellen nicht halb aktualisieren. Fuer Werkzeuge nur zuvor verwaltete,
laut altem Manifest entfallene Pfade gezielt entfernen; niemals pauschal das
Serverrepository spiegeln oder Build-/Depotdaten loeschen.

### E4 [hoch] bin/build/product-remove.py:148 - Unbekannte Clientantwort gilt als null Clients

**Was passiert:** Ein Prozess liefert Exitcode 0 und ein JSON-Fehlerobjekt statt
einer Objektliste. clients_with_product macht daraus eine leere Liste ohne
problem. Die Loeschsperre unterscheidet diese unbekannte Lage nicht mehr von
nachgewiesen null installierten Clients.

**Beleg:**
```python
if isinstance(data, dict):
    data = data.get("result") or data.get("data") or []
```
Mit {"error":{"message":"backend failed"}} lieferte die echte Funktion
(0, [], ""). Die Tests zu Clientsperren ersetzen dagegen meist die gesamte
Abfrage durch ein fertiges Tupel; dieser Parserpfad wird damit nicht bewiesen.

**Sicherheit:** bestaetigt fuer die Originalfunktion mit simulierter
Prozessantwort. Ob eine bestimmte produktive opsi-cli-Version genau dieses
Fehlerobjekt mit Exitcode 0 ausgibt, wurde nicht auf einem Server untersucht.

**Vorschlag:** Fehlerobjekte und unbekannte Antwortformen explizit als problem
melden. Nur eine nachweislich gueltige Liste, einschliesslich [], darf null
Clients belegen; auch Listeneintraege vor der Zaehlung validieren.

### E5 [hoch] bin/build/product-remove.py:167 - Loeschfehler werden als Erfolg zurueckgegeben

**Was passiert:** Ein Verzeichnis ist nicht entfernbar. remove_path schreibt
FEHLER ins Log, aber main beendet sich mit Exitcode 0 und ohne error-Feld.
Der Aufrufer erhaelt damit keine maschinelle Fehlermeldung.

**Beleg:**
```python
except OSError as exc:
    result.append("FEHLER bei " + path + ": " + str(exc))
```
main ruft remove_path ohne Ergebnispruefung auf und liefert danach 0
(Zeilen 299-302). Ausgefuehrt mit PermissionError an der rmtree-Grenze:
Exitcode 0, error=None, Log enthaelt "FEHLER ... denied".

Dasselbe Ergebnisproblem betrifft den erzeugten Cleanup-Shellbefehl: Er endet
mit true und verdeckt damit vorherige Loeschfehler. Praezisierung bei der
Umsetzung: Server.ssh verwendet standardmaessig check=True und wuerde einen
tatsaechlich zurueckgegebenen Fehler bereits weiterreichen. Der fruehere
Serverstub mit blosser Code-23-Rueckgabe bildete diesen Vertrag nicht nach
und belegt keine weitere eigenstaendige Transportluecke.

**Sicherheit:** bestaetigt mit Originalfunktionen und simulierten Fehlern.

**Vorschlag:** Pro Produkt Loescherfolg zurueckgeben, bei Teilfehlern strukturiertes
error und Exitcode ungleich 0 liefern. Cleanup darf weder Shell- noch
Transportfehler abschneiden; bereits entfernte Teile getrennt von verbliebenen
melden. Eine Wiederholung muss fehlende, bereits entfernte Pfade erlauben.

### E6 [hoch] bin/build/product-remove.py:95 - Erlaubte IDs lassen sich nicht entfernen

**Was passiert:** Neuanlage erlaubt Punkt und Unterstrich innerhalb der ID.
product-remove weist sie bereits beim Inventarisieren ab. Ein regulaeres Produkt
wie paint.net oder a_b laesst sich daher ueber diesen Weg nicht entfernen.

**Beleg:**
```python
return bool(re.fullmatch(r"[a-z0-9][a-z0-9-]*", product_id))
```
Die echte Funktion lieferte False fuer paint.net und a_b, True fuer a-b.
newproduct.create:399 und seine Fehlermeldung erlauben beide Zeichen ausdruecklich.

**Sicherheit:** bestaetigt, Validator ausgefuehrt und Neuanlage-Regel gelesen.

**Vorschlag:** Dieselbe ID-Regel in Neuanlage, Generator, Runner und Entfernen
verwenden. Punkt/Bindestrich am Anfang weiter ablehnen; Pfade bleiben ungueltig.
Nicht den Validator einfach ganz entfernen.

### E7 [hoch] bin/build/depot-list.py:222 - Individuelles Depot scheitert am Standardpfad

**Was passiert:** Ein gueltiger anderer Depotpfad wird uebergeben.
read_opsi_cli_package_list fragt trotzdem zuerst /var/lib/opsi/depot ab.
Fehlt dieses Verzeichnis oder ist es gesperrt, bricht die ganze Statusabfrage
trotz erfolgreicher CLI-Ausgabe ab. Existiert es, kann sein Zeitstempel vor dem
spaeteren Scan des richtigen Depots eingetragen werden und stehen bleiben.

**Beleg:**
```python
if products:
    products = fill_package_times(products, "/var/lib/opsi/depot")
```
main ruft fill_package_times danach nochmals mit dem konfigurierten Pfad auf.
Die Funktion ueberspringt bereits gesetzte mtime-Werte und faengt Fehler von
os.scandir nicht ab. Reproduktion: echte CLI-Lesefunktion waehlt den
Standardpfad; echter fill_package_times-Aufruf wirft FileNotFoundError.

**Sicherheit:** bestaetigt, Prozessantwort und Dateisystemgrenze ersetzt.

**Vorschlag:** Zeitstempel nur einmal und ausschliesslich im uebergebenen Depot
ergaenzen. Fehlende optionale Zeitstempel duerfen vorhandene CLI-Versionen nicht
vernichten: Problem sichtbar als Warnung melden, Metadaten trotzdem liefern.

### E8 [hoch] bin/win/transport.py:389 - Abbruch zerstoert vorhandenes lokales Paket

**Was passiert:** Ein bereits abgeholtes .opsi existiert. Bei erneutem Abholen
wird es direkt mit wb geoeffnet. Bricht der Datenstrom ab, ist das bisher gute
Exemplar schon abgeschnitten oder durch einen Teilinhalt ersetzt.
Auch ein SSH-Fehler wird erst nach dem lokalen Entpacken ausgewertet.

**Beleg:**
```python
with open(os.path.join(dest_dir, parts[2]), "wb") as target:
    shutil.copyfileobj(source, target, 1024 * 1024)
```
Ein synthetisches, abgeschnittenes Tar mit deklarierten 100 Nutzbytes und nur
10 vorhandenen Bytes fuehrte zu ReadError; die aufzeichnende open-Grenze war
zuvor bereits mit dem endgueltigen .opsi-Ziel und wb aufgerufen worden.

**Sicherheit:** bestaetigt fuer Oeffnungsreihenfolge und Fehler; keine echte
lokale Paketdatei veraendert.

**Vorschlag:** In ein eigenes Staging-Verzeichnis abholen. Erst nach vollstaendigem
Archiv, erfolgreichem SSH-Ende und geprueftem Dateisatz die bisherigen Zieldateien
ersetzen. Bei allen Fehlerarten Prozess und temporaere Dateien geordnet beenden.

### E9 [mittel] bin/win/panel_runner.py:522 - Nur Pruefsumme gilt als abgeholtes Paket

**Was passiert:** Fuer ein Produkt kommt ausschliesslich .opsi.md5 an.
Das Panel meldet Abholen erfolgreich, obwohl keine .opsi vorhanden ist.

**Beleg:**
```python
missing = [p for p in products if not fetched.get(p)]
return [p for p in products if fetched.get(p)]
```
step_retrieve mit einer echten Runner-Instanz und einem simulierten Ergebnis
{"demo": ["pre_demo_1.0-1.opsi.md5"]} lieferte ["demo"].
fetch_packages_many warnt ueber fehlende Endungen, gibt den Eintrag aber zurueck.

**Sicherheit:** bestaetigt, Originalfunktion ausgefuehrt.

**Vorschlag:** Mindestens eine tatsaechliche .opsi verlangen; zugehoerige
Begleitdateien demselben Paketbasisnamen zuordnen. Fehlende optionale
Begleitdateien gesondert melden, nicht mit einem fehlenden Paket gleichsetzen.

### E10 [mittel] bin/win/transport.py:815 - Pfadquotierung ist nicht durchgaengig

**Was passiert:** remote_path enthaelt Leerzeichen. Die Uebertragung kann durch
korrektes shlex.quote funktionieren, aber server_status verwendet einen anderen
Befehlsaufbau und cd bekommt mehrere Argumente. read_tool_manifest hat dasselbe
Problem; doppelte Anfuehrungszeichen beim Cleanup schuetzen ausserdem nicht vor
Dollar-/Backtick-Auswertung in einem konfigurierten Pfad.

**Beleg:**
```python
command = 'cd {0} && python3 bin/build/depot-list.py "{1}" "{2}"'.format(
    self.remote, depot_path, prefix)
```
Der aufgezeichnete echte Befehl fuer /srv/opsi repo zerfaellt mit shlex.split
in cd, /srv/opsi, repo, &&, ... . _product_remove_call und server_command
zeigen bereits den besseren gemeinsamen Ansatz mit shlex.quote.

**Sicherheit:** bestaetigt fuer Befehlsbildung; keine entfernte Shell ausgefuehrt.

**Vorschlag:** Alle Shellargumente einzeln mit shlex.quote bilden, auch bei
Manifestabfrage und Cleanup. ID-/Pfadvalidierung aus E1 bleibt trotzdem notwendig.

### E11 [mittel] bin/build/opsi-build.sh:100 - Parallelveroeffentlichung teilt dieselbe Temporaerdatei

**Was passiert:** Zwei Prozesse spielen denselben Paketnamen ein. Beide benutzen
/tmp/<paketname>; ein Prozess kann die Kopie des anderen ueberschreiben oder
entfernen, waehrend dessen Paketmanager sie noch benoetigt.

**Beleg:**
```bash
kopie="/tmp/$(basename "$paket")"
cp -f "$paket" "$kopie"
rm -f "$kopie"
```
Die mittlere Zeile ist Teil der zusammengefassten cp-/chmod-Pruefung.
Es gibt weder einen individuellen temporaeren Ordner noch eine Sperre fuer
dieses Produkt. Die einzelne Kopie laesst sich nach normalem Fehler wiederholen;
damit ist der Parallelitaetsfehler aber nicht beseitigt.

**Sicherheit:** plausibel, nur gelesen; kein Paketmanager und kein echter
Parallelversuch ausgefuehrt.

**Vorschlag:** Je Aufruf ein mit mktemp erzeugtes Verzeichnis und geregeltes
Cleanup verwenden. Sync, Bau und Entfernen derselben Produktquelle bei
Parallelbetrieb ebenfalls nicht gleichzeitig auf denselben Bestand schreiben
lassen; diese weitergehende Serialisierung getrennt testen.

### E12 [niedrig] bin/build/depot-list.py:450 - Leeres Depot wird zu erfundenem Layoutfehler

**Was passiert:** opsi-cli liefert erfolgreich [] oder nach Praefixfilterung
bleiben keine Produkte. main meldet, ein produktives Depot-Layout mit
OPSI/control.toml fehle, obwohl das gar nicht untersucht wurde.
Auch der lokale Serverquellstand home wird dann nicht ausgegeben.

**Beleg:**
```python
if products:
    ...
print(json.dumps({"error": "Versionen konnten nicht via opsi-cli ermittelt werden. " ...}))
```
main mit dem echten Rueckgabepaar ([], "") der Abfrage, aber ersetzter
Umgebung, lieferte Exitcode 1 und genau diese Behauptung.

**Sicherheit:** bestaetigt, Original-main ausgefuehrt.

**Vorschlag:** Erfolgreich leere Listen als gueltigen Zustand liefern und home
unabhaengig davon bestimmen. Nur tatsaechlich ermittelte Probleme melden.

## Uebertragener und ausgelassener Bestand

| Bereich | Archiv/SCP | rsync |
|---|---|---|
| build/, dist/, logs/ an der Wurzel | ausgelassen | verankert ausgelassen |
| bin/build/ | enthalten, kein versehentlicher ROOT_EXCLUDES-Treffer | enthalten |
| .git, __pycache__, .vscode, .pytest_cache | ueberall ausgelassen | ueberall ausgelassen |
| bin/win/config.toml | ausgelassen | nicht ausgelassen: E2 |
| files/ ausgewaehlter Produkte | enthalten | enthalten |
| files/ anderer Produkte | bei Auswahl ausgelassen | normaler Gesamtabgleich |
| Metadaten anderer Produkte | enthalten: E3 beachten | enthalten |
| sonstige nicht ausgeschlossene Repositorydateien, etwa Dokumentation und Tests | enthalten | enthalten |
| lokal entfallene Dateien | bleiben beim Ueberlagern bestehen: E3 | --delete, unter Beachtung der Ausschluesse |

Der reine Werkzeugabgleich umfasst dagegen nur bin/, common/ und framework.toml
und schliesst die lokale Geheimkonfiguration aus. Dass Dokumentation und Tests
beim Gesamtsync mitgehen, ist zunaechst Zusatzvolumen, kein belegter Baufehler.
Kein benoetigtes bin/build-Werkzeug wird durch ROOT_EXCLUDES unterschlagen.

IDs mit fuehrendem Punkt oder Bindestrich werden von Neuanlage/Generator nicht
unterstuetzt; opsi-build.sh behandelt fuehrendes - als unbekannte Option.
Normale innere Punkte sind hingegen erlaubt und scheitern nur am abweichenden
Entfernen-Validator (E6). Shellquotierung ersetzt diese fachlichen Regeln nicht.

## Teilfehler und Wiederholbarkeit

- Generatorfehler: FAILED und continue; kein Paketbau dieses Halbstands.
  Die vorzeitige lokale Build-Loeschung bleibt dennoch B7.
- Paketbaufehler: FAILED und continue, kein anschliessendes Einspielen.
- Einspielen nach erfolgreichem Bau scheitert: Build-Paket bleibt vorhanden;
  --only-publish kann es erneut versuchen. Der Paketmanager-Rueckgabewert
  wird ausgewertet. Der abgeschlossene Bau wird aber nicht als eigener
  Ergebniszustand an das Panel gemeldet, siehe D3.
- Archiv-Sync nach Abbruch: erneutes Uebertragen ist moeglich, aber der
  Zwischenstand ist nicht insgesamt atomar. Wiederholen entfernt keine alten
  Dateien und macht nicht ausgewaehlte Quellen nicht konsistent (E3).
- Abholen nach Abbruch: neue Uebertragung moeglich, bisheriges lokales Paket
  aber nicht geschuetzt (E8). Eine Einzeldatei ersetzt keinen fertigen Satz (E9).
- Entfernen nach echtem Paketmanagerfehler: restliche Quelldateien bleiben
  erhalten; vorhandene Tests bestaetigen die Sperre. Dateiloeschfehler werden
  dagegen verschluckt (E5).

## Toter Code und unzutreffende Beschreibung

read_control und sein Legacy-Parser in depot-list.py sind aus dem produktiven
main-Pfad nicht erreichbar; sie werden nur noch direkt in Tests benutzt.
Der Modulkopf behauptet weiter eine vom opsi-Dienst unabhaengige Dateisystemliste,
waehrend main tatsaechlich opsi-cli package list benoetigt. Die Behauptung eines
fehlenden Layouts in E12 ist daher besonders irrefuehrend.

Der elif-Zweig in fill_package_times prueft nach isdir noch einmal einen
vorher aus is_dir gewonnenen Namensbestand und bildet denselben Kandidaten.
Bei stabilem Dateisystem ist er redundant; bei einem Dateisystemrennen kann er
erreicht werden. Er wird deshalb NICHT als unter allen Umstaenden unerreichbar
bezeichnet. Das eigentliche Problem ist E7.

## Tests

54 vorhandene Tests erfolgreich, Exitcode 0:
test_transport, test_transport_bundle, test_product_remove sowie aus
test_depot_list die Klassen DepotListReadControlTest, DepotListHomeTest,
BuiltPackageTest, OpsiCliPackageListParseTest, ServerCleanupCommandTest,
ServerCommandTest und ToolSyncTest.

Ausfuehrung mit Python 3.14, ohne Bytecode-Ausgabe. Netzwerkverbindungen und
Zugriff auf die echte Geheimkonfiguration waren im Testprozess explizit gesperrt.
Die Tests verwenden eigene temporaere Verzeichnisse und stellen ihre ersetzten
Funktionen in finally wieder her.

Wichtige Aussagegrenzen:

- RsyncCommandTest prueft Quellen und --delay-updates, aber NICHT den Ausschluss
  der Geheimkonfiguration.
- ServerCleanupCommandTest prueft den normalen Zielaufbau, nicht ungueltige IDs
  oder einen Loeschfehler.
- Clientsperrentests beweisen die Sperre bei vorgegebenem Abfrageproblem,
  nicht die korrekte Auswertung unerwarteter CLI-JSON-Formen.
- Die Tests fuer read_control beweisen einen produktiv nicht aufgerufenen
  Dateisystemleser und damit keinen funktionierenden Ausweichweg bei CLI-Ausfall.
- test_opsi_build wurde hier nicht ausgefuehrt: Der Modulimport startet bereits
  eine Bash-/python3-Pruefung; fuer E wurde keine Shellumgebung eingerichtet.
  Der Shellablauf wurde als Quelltext geprueft.

## Verbesserungen

1. Gemeinsame Transferregeln mit identischen Archiv-/rsync-Faellen.
   Aufwand: klein bis mittel. Nutzen: hoch, verhindert E2 und kuenftige Drift.
2. Vorbereitete, konsistente Produktstaende statt Tar-Ueberlagerung.
   Aufwand: mittel. Nutzen: hoch, entfernt E3 ohne fremde Serverdaten zu loeschen.
3. Gepruefte ID-/Shellargumentbildung fuer ALLE Serverphasen.
   Aufwand: mittel. Nutzen: sehr hoch, schliesst E1/E6/E10 gemeinsam.
4. Ergebnisformen fuer Entfernen, Cleanup, Abholen und leere Statuslisten
   pruefen. Aufwand: mittel. Nutzen: hoch, kein falscher Erfolg mehr.
5. Paketdateien erst nach vollstaendigem Empfang veroeffentlichen.
   Aufwand: mittel. Nutzen: hoch, bisherige lokale Archive bleiben brauchbar.
6. Unbenutzten Dateisystem-Fallback entfernen oder bewusst wieder anschliessen,
   nicht die getestete Hilfsfunktion als Produktionsverhalten dokumentieren.
   Aufwand: klein. Nutzen: mittel, klarere Fehlermeldungen und weniger Scheinschutz.

## Verdachtsfaelle

| Nr. | Ergebnis | Beleg |
|---|---|---|
| F1 | besteht noch | E2: erzeugter rsync-Aufruf ohne config.toml-Ausschluss; Archivweg korrekt |
| F7 | besteht noch | E12 und Abschnitt ueber toten Code: falsche Layoutmeldung, unbenutzter Dateisystempfad |

## Geprueft und in Ordnung

- ROOT_EXCLUDES ist auf die Wurzel begrenzt; bin/build bleibt erhalten.
- Archivfilter und Werkzeugmanifest lassen die lokale Geheimkonfiguration aus.
- _product_remove_call und server_command behandeln ihre Werte mit shlex.quote;
  vorhandene Tests pruefen Leerzeichen und Shellsonderzeichen ohne Ausfuehrung.
- Fehlende CLI, nicht lesbares JSON und Exitcode ungleich 0 erzeugen bei der
  Clientabfrage ein problem; der engere Formfehler E4 bleibt davon unberuehrt.
- Paketmanagerfehler blockiert anschliessende Dateientfernung.
- Ergebniszeile des Shellskripts nennt erfolgreiche und fehlgeschlagene Produkte;
  --stop-on-error beendet nach dem ersten Fehler.
- sync.ps1 ist nur Starter/Weiterreicher; nicht ausgefuehrt.

## Nicht geprueft

- Reales rsync, WSL-Schluesselkopie, SSH, Rechte und Dateisystem auf dem Server:
  gemaess Auftrag keinerlei Verbindung.
- Echte Paketierung und Einspielen in opsi, Paketmanager-Interna,
  gleichzeitige Serverprozesse: keine Produktionsaktionen.
- Atomaritaet bei Stromverlust oder Prozessabbruch auf einem echten Server:
  nur der lesbare Kontrollfluss untersucht.
- Vollstaendige Testsuite und vollstaendiger README-/howto-/docs-Abgleich
  aus Teil H: nicht Teil dieses C-bis-E-Durchlaufs.

## Fehlende Tests

1. test_cleanup_rejects_traversal_before_ssh:
   Jede ungueltige ID muss vor irgendeinem Serveraufruf scheitern.
2. test_rsync_excludes_local_secret_configuration:
   Kein Transferweg darf die lokale Geheimkonfiguration einschliessen.
3. test_product_sync_removes_obsolete_managed_msu_only:
   Entfallene Quelldateien verschwinden, Build-/Depotdaten bleiben erhalten.
4. test_partial_product_selection_preserves_other_complete_sources:
   Andere Produkte duerfen keine Mischung neuer Metadaten und alter Installer erhalten.
5. test_remove_rejects_error_object_and_unknown_client_shape:
   Unbekannte JSON-Antworten duerfen niemals null Clients belegen.
6. test_remove_and_cleanup_propagate_permission_failures:
   Teilfehler muessen im Exitcode und strukturierten Ergebnis sichtbar bleiben.
7. test_remove_accepts_same_ids_as_create:
   Punkt und Unterstrich innerhalb einer gueltigen ID funktionieren auch beim Entfernen.
8. test_custom_depot_ignores_unrelated_default_directory:
   Nur das konfigurierte Depot darf Zeitstempel liefern.
9. test_retrieve_failure_preserves_previous_complete_package:
   Abbruch und SSH-Endfehler duerfen das bisherige lokale Paket nicht ersetzen.
10. test_retrieve_rejects_checksum_without_package:
    Eine einzelne Pruefsummendatei darf nicht als erfolgreich abgeholtes Paket gelten.

## Korrekturen und Nachpruefung

- E1/E6/E10: CLI und Runner pruefen IDs; Cleanup prueft auch vor dem Pfadaufbau
  und quotiert Pfade mit shlex.quote. Innere Punkte/Unterstriche funktionieren
  jetzt auch beim Entfernen. Mehrere Cleanups sind mit && statt einem
  erfolgsverschluckenden Semikolon verbunden; abschliessendes true entfaellt.
- E2: rsync schliesst /bin/win/config.toml aus. Existierende Serverkopien
  wurden weder gesucht noch entfernt; moegliche vergangene Uebertragungen
  bleiben eine getrennt zu klaerende Betriebsfrage.
- E4/E5: Fehlerobjekte, unbekannte Antwortformen und ungueltige Clienteintraege
  gelten nicht als null Clients. Dateiloeschfehler erzeugen strukturiertes
  error und Exitcode 1; ein Server-Fehlercode wird auch bei lesbarem JSON
  nicht als Erfolg akzeptiert.
- E7/E12: Nur das konfigurierte Depot liefert Zeitstempel; Fehler dieses
  optionalen Scans werden als Warnung weitergegeben. Eine erfolgreiche
  leere Liste bleibt Erfolg, ohne erfundenen Layoutfehler.
- E8/E9: Vollstaendiger Empfang erfolgt in einen Zwischenbestand. Erst nach
  erfolgreichem SSH-Ende wird freigegeben; eine Pruefsumme allein ist kein
  Paket. Austauschfehler setzen bereits ersetzte Dateien zurueck, bei
  Ruecksetzfehler bleibt die Sicherung erhalten. Der Tar-Leser lehnt auch
  Windows-Pfadtrenner/ADS-Formen vor dem Oeffnen ab.
- Neue temporaere Arbeits- und Wiederherstellungsverzeichnisse werden weder
  per Archiv noch rsync uebertragen. Der Werkzeugmerkzettel bleibt enthalten.
- **Vorher/nachher:** Die neun urspruenglichen neuen Serverregressionen waren
  rot und sind gruen. Sechs weitere Tests pruefen Windows-Pfadkomponenten,
  Arbeitsverzeichnisse, individuellen Depotpfad, Zeitstempelwarnung und
  Serverexitcode sowie Commit-/Wiederherstellungsfehler.
  Alle 15 in der gemeinsamen Endpruefung erfolgreich.
  Tests: [test_server_safety.py](../tests/test_server_safety.py).
- **Offen:** E3 (vollstaendiger konsistenter Archivspiegel und entfernte
  Werkzeuge) und E11 (paralleles Einspielen) bleiben offen. Kein reales
  rsync/SSH, keine Paketinstallation oder Serverloeschung wurde ausgefuehrt.

## Fortsetzung am 16.10.2026: E3

**E3 [hoch] bleibt offen und ist jetzt auch am Auspackergebnis bestaetigt.**
Die Originalfunktionen _sync_up_scp und sync_tools erzeugten Archive aus
Wegwerfdaten. Statt SSH fuehrte die ersetzte Runnergrenze nur Windows-tar
gegen ein lokales Wegwerfziel aus. Der unveraenderte erzeugte Remotebefehl
endet weiterhin mit `tar xzf -`, ohne Loesch-/Spiegelschritt.

Drei konkrete Ergebnisse:

1. Ausgewaehltes Produkt: Nach dem Wechsel auf `new.msu` blieb `old.msu`
   daneben erhalten.
2. Nicht ausgewaehltes Produkt: Neue Metadaten fuer `new.msu` wurden
   uebertragen, die Datei selbst nicht; die alte `old.msu` blieb liegen.
3. Werkzeugabgleich: Ein lokal entferntes Werkzeug blieb im Ziel, obwohl
   der neue Merkzettel beim Manifestvergleich keine Differenz mehr ergab.

Die Generatorfolge ist weiterhin ein gelesener Pfad: Bei copy_source_dir
werden alle unmittelbaren Dateien des Installerordners kopiert. Kein Paket
und kein Installer wurden ausgefuehrt. Kein Server, Netz oder rsync, keine
echte Geheimkonfiguration und kein Panel-/sync.ps1-Start.

Keine Anwendungscode- oder Repositorytestaenderung. Die
[aktuelle Gesamtbilanz](review-aenderungsvorschlaege.md#review-fortsetzung-offene-transfer--log--und-dialogbefunde)
enthaelt die praezisierten Korrekturvorschlaege, Abnahmekriterien und den
externen wiederholbaren Prueftreiber. Zusammen mit D7/D8: 59 erfolgreiche
Prueffaelle, davon elf neue Belegproben fuer noch bestehende Fehler.

## Lesende Serverpruefung am 16.10.2026

Auf ausdruecklichen Nutzerauftrag, Abschluss der Inventur um 11:46 Uhr.
Die vorherigen Aussagen "kein Serverzugriff" beziehen sich auf die jeweils
beschriebenen frueheren Pruefphasen, nicht auf diese zusaetzliche Inventur.

### Zugang, Pfade und Transferweg

- Windows-OpenSSH erreichte `adminuser@192.168.201.6` mit dem bereits
  vorhandenen Schluessel `~/.ssh/opsi_paketbau`. BatchMode aktiv,
  Passwortanmeldung deaktiviert, StrictHostKeyChecking=yes und
  UpdateHostKeys=no. Kein Lesen/Ausgeben von Schluesselinhalten durch den
  Prueftreiber und keine Schluesselkopie nach WSL.
- Nutzerangabe `remote_path = "opsi-framework"` wurde beim SSH-Start in
  `/home/adminuser` als `/home/adminuser/opsi-framework` aufgeloest.
- Repository und sein Buildverzeichnis vorhanden, `dist` dort nicht
  vorhanden. Standarddepot `/var/lib/opsi/depot` und Paketablage
  `/var/lib/opsi/repository` vorhanden; die aufgeloesten Pfade sind identisch.
  Die Verzeichnisse sind fuer adminuser les- und laut access-Pruefung
  schreibbar; keine Schreibprobe ausgefuehrt.
- Im Buildverzeichnis 32 unmittelbare Unterverzeichnisse, im Depot 76
  unmittelbare Unterverzeichnisse, in der Paketablage 46 unmittelbare
  .opsi-Dateien. Das sind Dateisystemzahlen, **keine** erneut abgefragten
  opsi-Produkt-/Clientzuordnungen.
- Serverwerkzeuge: Python 3.12.3, GNU tar 1.35, rsync 3.2.7.
  `/usr/bin/opsi-cli` und `/usr/bin/opsi-package-manager` vorhanden;
  beide wurden nicht ausgefuehrt.

**Aktuelle Betriebsgrenze:** Der Nutzer gab `transport = auto` an.
Die Originalfunktion detect_mode waehlt auf diesem Arbeitsplatz `rsync`,
weil WSL-rsync 3.4.1 verfuegbar ist. Ein gezielter TCP-Verbindungsversuch
aus WSL zu `192.168.201.6:22` scheiterte mit Errno 113 / No route to host,
eine spaetere Wiederholung mit Timeout nach fuenf Sekunden. Gleichzeitig
funktionierten die Windows-SSH-Inventuren. Eine WSL-Routenabfrage lieferte
einen Eintrag ueber eth1; deshalb keine Behauptung, dass nur ein fehlender
Routingtabelleneintrag die Ursache sei. VPN-/Firewall-/WSL-Ursache nicht
abschliessend diagnostiziert.

Die Autoerkennung prueft nur die lokale Werkzeugverfuegbarkeit; sync_up
wechselt nach einem rsync-Fehler nicht automatisch auf den Archivweg.
Das ist eine bestaetigte aktuelle Transferhuerde, keine neue Manifestabweichung
und kein durchgefuehrter fehlgeschlagener Sync. Vor kuenftigen Transfers
entweder WSL-Verbindung beheben oder den Archivweg ausdruecklich waehlen.
Noch keine Konfiguration oder Netzwerkeinstellung geaendert.

### Werkzeugmerkzettel gegen wirklichen Bestand

- `.ofw-tools.json` ist gueltiges JSON mit 44 gueltigen Pfad-/SHA-256-Eintraegen.
- Alle 44 relevanten Dateien unter bin, common und framework.toml wurden
  auf beiden Seiten tatsaechlich gehasht. Der lokale Erfassungssatz stimmt
  zusaetzlich mit der Originalfunktion tool_manifest ueberein.
- Lokal gegen Server, Merkzettel gegen Server und lokal gegen Merkzettel:
  jeweils **null fehlende, null geaenderte und null zusaetzliche** Dateien.
- Geheimkonfigurationen, Cache-/Arbeitsdateien und ausgeschlossene
  Verzeichnisse gehoeren nicht zu diesem Vergleich. Kein Lesen lokaler oder
  entfernter bin/win/config.toml. Keine uebersprungenen Symlinks und keine
  Erfassungsfehler in den relevanten untersuchten Bereichen.

Damit gibt es aktuell keinen Anlass, Werkzeuge auf Verdacht zu loeschen oder
erneut zu uebertragen. Der bekannte E3-Fehler bei kuenftig entfallenen
Werkzeugen bleibt durch die Offline-Probe belegt.

### Produktquellen und moegliche Altdateien

Lokal 39 Produktquellverzeichnisse, auf dem Server 33. Nur lokal vorhanden:
`acrobat-reader`, `brother-pt-9700pc-driver`, `brother-ptouch-editor5`,
`inkscape`, `paint.net`, `xca`. Keine nur serverseitigen Produkte.

Bei 27 der 33 gemeinsamen Produkte unterscheiden sich product.toml und/oder
probe.json im SHA-256-Vergleich. Bei 16 dieser 27 Produkte unterscheiden
sich zusaetzlich die Groessen mindestens einer Payload-Datei unter gleichem
Namen, etwa bei 7zip, Firefox und Git. Das beweist unterschiedliche
Quellstaende, aber weder eine bestimmte Synchronisationshistorie noch
fehlerhafte installierte Produkte.

Unter allen 33 gemeinsamen Produkten sind die Payload-Dateinamen auf beiden
Seiten gleich; keine nur serverseitigen oder nur lokalen Payload-Dateinamen.
Alle auf dem Server deklarierten Installer existieren relativ zum jeweiligen
Produktverzeichnis. Die erste Hilfsauswertung hatte faelschlich relativ zu
files statt zum Produktverzeichnis geprueft; nach Abgleich mit Generator und
Panel wurde der externe Prueftreiber korrigiert und die Inventur wiederholt.
Es wurde **kein** tatsaechlich fehlender deklarierter Installer festgestellt.

**Grenze:** Installerinhalte wurden nicht gelesen/gehasht. Namens-/Groessengleichheit
beweist keine Inhaltsgleichheit; zusaetzliche MSUs waeren auch nicht ohne
Pruefung ihrer Checkpointrolle als verwaist zu behandeln. Im aktuellen Bestand
ist kein eindeutig loeschbarer E3-Altbestand nachgewiesen. Das hebt den
reproduzierten Archivfehler nicht auf, sondern trennt Codefehler und
momentanen produktiven Befund.

### Nachweise und Schutzgrenzen

Prueftreiber `files\inspect_review_server.py` und vollstaendiger
JSON-Bestand `files\server_inventory_2026-10-16.json` liegen ausserhalb des
Repositories im persistenten Copilot-Sitzungsordner
`ea4f59cc-00bb-48eb-9a11-5ecbcac32389`. Der Treiber uebermittelt nur ein
lesendes Pythonprogramm ueber SSH-stdin, mit `python3 -B -`; er legt keine
Pruefdateien auf dem Server an. Die lokale Geheimkonfiguration ist durch
einen Oeffnungsschutz gesperrt, entfernte Geheimkonfigurationen sind vor
dem Dateilesen ausgeschlossen. SSH selbst nutzt nur den angegebenen
vorhandenen Schluessel.

Kein Sync, kein remote tar-Entpacken, kein Build, kein Installer, keine
Paketmanager-/Dienstabfrage und keine ausdrueckliche entfernte
Dateiaenderung. Keine weitere Code-/Repositorytestaenderung, keine neue
Abhaengigkeit und kein Commit. Die Inventur ist kein atomarer Snapshot
und keine Freigabe fuer produktive Transfers oder Installationen.

## WSL-Quelladressbindung am 16.10.2026

Nach dem Nutzerhinweis zur falschen Absenderadresse wurde der zuvor
fehlgeschlagene WSL-Zugang gezielt weiter untersucht. Abschluss der
reproduzierbaren Probe um 12:33 Uhr, keine Netzwerkkonfiguration geaendert.

### Vergleich ohne und mit expliziter Quelle

`ip -j -4 address show` zeigt auf eth1 die beiden globalen Adressen
`10.10.0.2/16` und `192.168.201.2/24`. Die Standardauswahl von
`ip -4 route get 192.168.201.6` ist `dev eth1 src 10.10.0.2`.
Die Abfrage mit `from 192.168.201.2` verwendet ebenfalls eth1.

| Probe | Ergebnis |
|---|---|
| Ungebundener TCP-Aufbau zu Server-Port 22 | Timeout nach rund vier Sekunden. |
| `ping -I 192.168.201.2` zum Server | Zwei Antworten, kein Paketverlust. |
| TCP mit source_address `192.168.201.2` | SSH-Banner nach rund 14 ms; lokale Socketadresse bestaetigt. |
| WSL-SSH mit `-b 192.168.201.2` | Authentifizierter lesender Befehl als adminuser, Exit 0. |
| WSL-rsync mit gebundenem SSH ueber `-e` | `--list-only` fuer `opsi-framework/.ofw-tools.json`, Exit 0. |

Fuer SSH wurde der schon vorhandene
`/home/shinji/.ssh/opsi-framework-opsi_paketbau` genutzt. Als read-only
UserKnownHostsFile diente die bereits vorhandene Windows-known_hosts-Datei
ueber ihren WSL-Pfad. StrictHostKeyChecking=yes und UpdateHostKeys=no;
keine neue Vertrauensentscheidung, keine Schluesselkopie.

Die Gegenprobe bestaetigt die Quelladressauswahl als konkrete
Verbindungsursache in dieser Umgebung. Keine Behauptung, dass alle anderen
WSL-Netzprobleme damit ausgeschlossen sind. Es wurde nur eine Datei
aufgelistet, nicht uebertragen; dies ist kein erfolgreicher Repositorysync.
Die Systemroute und das bisherige Panelverhalten sind unveraendert.

### Empfohlene Umsetzung, noch nicht beauftragt oder implementiert

**Explizite optionale Quell-IP statt automatischem sudo-route-Aufruf.**
Der relevante Transport ist rsync **ueber SSH**, nicht der rsync-Daemon.
Deshalb die Quelladresse am SSH-Kommando mit `-b` setzen, nicht allein mit
rsync `--address`.

Vorgeschlagene Konfiguration, derzeit noch ohne Wirkung im Anwendungscode:

```toml
[server]
wsl_source_ip = "192.168.201.2"
```

- Fehlender/leerer Wert erhaelt die bisherige Quelladressauswahl.
  Ein gesetzter Wert muss als IP-Literal validiert werden; ungueltiger
  Typ, ungueltige IP, widersprechende address_family oder nicht verfuegbare
  lokale WSL-Adresse muessen erklaert fehlschlagen, nicht still ignoriert werden.
- Den Parameter nur fuer den WSL-SSH-Aufruf des rsync-Wegs verwenden.
  Native Windows-SSH-/scp-Aufrufe und der Werkzeugabgleich per Archiv
  bleiben unveraendert.
- In _sync_up_rsync die SSH-Argumente strukturiert bilden und fuer den
  rsync-Parameter `-e` shellgerecht quotieren. Quell-IP und vorhandener
  Schluesselpfad muessen jeweils ein einzelnes Argument bleiben.
- Den Panel-Verbindungstest mitziehen: Server.test prueft derzeit nur
  natives SSH. Bei aktivem rsync muss der WSL-Weg einschliesslich
  Quelladresse getrennt sichtbar geprueft werden, ohne Sync auszufuehren.
  Ein erfolgreicher nativer Test darf keine WSL-Erreichbarkeit behaupten.
- Die Behandlung von Hostschluesselvertrauen und bereits vorhandenen bzw.
  noch nicht vorhandenen WSL-Schluesseln beim Test ausdruecklich beachten;
  der erfolgreiche Nachweis nutzte vorhandene Dateien, nicht den
  Schluesselkopierweg der Anwendung.

Automatische Auswahl waere ein gesonderter zweiter Schritt. In diesem
konkreten Fall ist `192.168.201.2/24` die eindeutige lokale Adresse im
Zielsubnetz. Allgemein sind Hostnamen mit mehreren Zieladressen, mehrere
gleich passende lokale Adressen, VPNs, geroutete Ziele und IPv6 zu behandeln.
Ohne eindeutiges Ergebnis nicht raten oder eine globale Route ueberschreiben.
Das Panel sollte nicht beim Start sudo aufrufen oder Routen anderer
Programme veraendern; die nachgewiesen funktionierende Prozessbindung
benoetigt das nicht.

**Abnahme einer spaeteren Implementierung:** Ohne Parameter unveraenderte
Befehle; mit Parameter genau ein `-b <IP>` nur im WSL-SSH-Aufruf.
IP-/Familien-/Adressverfuegbarkeitsfehler, quotierter Schluesselpfad und
Windows-/Archiv-Unveraendertheit gezielt testen. Der Panel-Verbindungstest
muss native und WSL-Ergebnisse trennen. Anschliessend denselben
authentifizierten WSL-SSH- und rsync-list-only-Nachweis erneut durchfuehren;
ein schreibender Sync braucht weiter eine gesonderte Freigabe.

### Nachweise

`files\verify_wsl_source_binding.py` und
`files\wsl_source_binding_2026-10-16.json` liegen im persistenten
Copilot-Sitzungsordner `ea4f59cc-00bb-48eb-9a11-5ecbcac32389`.
Keine Route oder Interfaceadresse geaendert, kein sudo, kein Panelstart,
keine Geheimkonfiguration gelesen, kein produktiver Transfer und keine
Anwendungscodeaenderung. Keine Dateien auf dem Server angelegt oder
bewusst geaendert und kein Commit.

## Umsetzung von wsl_source_ip am 16.10.2026

Der vorstehende Vorschlag zur **expliziten optionalen** Quelladresse ist
jetzt umgesetzt. Die dortigen Aussagen "noch nicht implementiert" beschreiben
den damaligen Untersuchungsstand. Keine automatische Adresswahl und kein
sudo-/Routeneingriff hinzugefuegt.

- [transport.py](../bin/win/transport.py) validiert den Parameter als
  IP-Literal, normalisiert ihn und lehnt einen Widerspruch zu address_family
  ab. Vor einer gebundenen WSL-Verbindung wird die Adresse gegen die
  lokalen WSL-Adressen geprueft. Falsches JSON, Fehler/Timeout der
  Adressabfrage und eine fehlende Adresse fuehren zu TransportError.
- Die gemeinsame WSL-SSH-Befehlsbildung fuegt genau ein `-b <IP>` hinzu
  und wird fuer rsync und test_wsl verwendet. Der rsync-Parameter `-e`
  wird aus der Argumentliste shellgerecht quotiert, auch bei Leerzeichen
  im Schluesselpfad. Ohne Quelladresse keine zusaetzliche IP-Abfrage.
- test_wsl prueft lokales rsync, authentifiziertes WSL-SSH und entferntes
  rsync. Die WSL-Schluesselkopie wird beim Test nicht neu angelegt.
  Eine fehlende vorbereitete Kopie ist ein erklaerter Fehler; die bisherige
  Kopiervorbereitung beim echten Hochladen bleibt erhalten.
- [Panel](../bin/win/opsi_panel.py): Bei rsync drei getrennte Phasen
  Windows-SSH, WSL-SSH/rsync und Internet. Native und WSL-Pruefung liefern
  unabhaengige Ergebnisse. Bei scp weiterhin zwei Phasen und keine
  WSL-Abhaengigkeit. Abbruch wird vor Folgephasen beachtet.
- [Beispielkonfiguration](../bin/win/config.example.toml),
  [howto](../howto.md) und [README](../README.md) beschreiben die Option
  und den erweiterten Test. Die echte Geheimkonfiguration blieb ungelesen
  und unveraendert.

**Pruefung:** 55 ausgewaehlte Tests erfolgreich, davon 22 neue Testmethoden
in [test_transport.py](../tests/test_transport.py) und
[test_panel_safety.py](../tests/test_panel_safety.py).
Kernregressionen zuerst gegen den Altcode ausgefuehrt. Neben Fehlerpfaden
auch leere Option, IP-Familienkonflikt, synthetische IPv6-Normalisierung,
Quotierung, native Unveraendertheit, vorhandene/fehlende WSL-Kopie und
getrennte Panelergebnisse geprueft. Kein ungeschuetzter Discovery-Lauf.

**Live-Nachweis:** Original-Serverklasse mit expliziten, vom Nutzer schon
bestaetigten Verbindungsdaten und wsl_source_ip `192.168.201.2`.
test_wsl erfolgreich; anschliessend echte rsync-list-only-Abfrage des
Werkzeugmerkzettels ueber die neue gemeinsame SSH-Befehlsbildung erfolgreich.
Nur die Hostvertrauensoptionen wurden im externen Prueftreiber fuer diesen
Nachweis auf strict=yes/update=no verschaerft; Bindungs-/Verbindungslogik
nicht ersetzt. Kein Test des Schluesselkopierwegs, kein Panelstart, kein
Internetzugriff und kein Sync. Keine Produkt- oder entfernte Dateiaenderung.

Prueftreiber `files\validate_wsl_source.py` und
`files\validate_wsl_application_live.py`, gespeicherter Live-Beleg
`files\wsl_application_live_2026-10-16.json` im bestehenden
Copilot-Sitzungsordner `ea4f59cc-00bb-48eb-9a11-5ecbcac32389`.
E3 und die anderen offenen Reviewbefunde bleiben hiervon unberuehrt;
kein Commit und keine Produktionsfreigabe.

## Umsetzung von E3 am 16.10.2026

### Vereinbarter Umfang und Umsetzung

Der Nutzer hat vorab bestaetigt: ausgewaehlte Produktquellen komplett
ersetzen, nur serverseitig vorhandene Produkte beim Vollabgleich erhalten
und melden, sowie einen schreibenden Integrationstest ausschliesslich mit
synthetischen Daten in einem isolierten Serververzeichnis erlauben.

[transport.py](../bin/win/transport.py) packt jetzt ausschliesslich
ausgewaehlte Produktbaeume, einschliesslich ihrer Metadaten. Das Archiv
enthaelt zuerst den eigenstaendigen Empfaenger
[archive_sync.py](../bin/build/archive_sync.py), danach einen versionierten
Plan fuer Repository-/Werkzeugscope und Produktauswahl; der neue
Werkzeugmerkzettel bleibt der letzte Eintrag. Ein kurzer Python-Bootstrap
liest und startet den mitgelieferten Empfaenger ueber dieselbe SSH-Verbindung.
Eine alte Serverinstallation braucht daher keine manuelle Vorinstallation
des Empfaengers.

Der Empfaenger:

1. Nimmt eine exklusive Archiv-Sperre und entpackt in eine eigene
   `.ofw-sync-*`-Arbeitskopie im Repository. Dadurch liegen Vorbereitung
   und Sicherung auf dessen Dateisystem; Schreibrechte im Elternordner
   werden nicht neu vorausgesetzt.
2. Prueft Kontrollplan, sichere Pfade, erlaubte Dateitypen, Produktauswahl,
   vollstaendigen Werkzeugbestand und SHA256-Werte. Doppelte Eintraege,
   Traversal, Links und geschuetzte Zielbereiche werden abgelehnt. Der
   gzip-Strom wird bis zum Ende gelesen, damit auch ein fehlender oder
   falscher Trailer vor der Uebernahme scheitert.
3. Ersetzt ausgewaehlte Produktordner als Ganzes. Alte Nutzdaten und
   serverseitige Zusatzdateien innerhalb dieser Quellen entfallen;
   nicht ausgewaehlte Produkte bleiben einschliesslich Metadaten unberuehrt.
   Beim Vollabgleich bleiben nur serverseitig vorhandene Produktordner
   erhalten und werden gemeldet.
4. Entfernt entfallene Werkzeuge nur, wenn alter gueltiger Merkzettel und
   alter tatsaechlicher Inhalt uebereinstimmen. Der Inhalt wird nach dem
   Sichern vor dem Loesch-Commit erneut geprueft. Unbekannte Werkzeuge und
   veraenderte Altwerkzeuge bleiben erhalten; Letztere werden gemeldet.
   Ein fehlender alter Merkzettel erteilt keine Loeschfreigabe; ein
   beschaedigter alter Merkzettel bricht ab.
5. Sichert ausgetauschte Ziele durch Umbenennen, protokolliert jeden
   Uebernahmeschritt und uebernimmt den Merkzettel zuletzt. Fehler loesen
   Rollback aus. Scheitert auch dieser, bleiben Arbeitskopie und einzige
   alte Sicherung erhalten; der Fehler nennt `Sicherung behalten:` und
   den Pfad. Fremde Sperren werden nicht geloescht.

Build-, Dist-/Paketablagen, Logs und echte lokale Geheimkonfiguration
liegen ausserhalb des destruktiven Umfangs. Sonstige Repositorydateien
werden aktualisiert, aber nicht allein wegen lokaler Abwesenheit geloescht.
Symlinkziele und Datei-/Verzeichniswechsel werden vor der Uebernahme
abgelehnt, nicht durch pauschales Loeschen fremder Inhalte behandelt.
Auch der Werkzeugabgleich verwendet diesen Empfaenger; der rsync-Weg
selbst wurde fuer E3 nicht geaendert.

### Verifikation und erlaubter Server-Schreibtest

**102 gezielte Windows-Tests erfolgreich**, ausgefuehrt mit dem bestehenden
geschuetzten Prueftreiber: kein Zugriff auf die echte lokale Geheimdatei,
keine Python-Netzverbindungen, kein Panel-/Starterlauf. Dazu **44
Transport-/Archivtestausfuehrungen unter WSL erfolgreich**, als zweite
Plattform, nicht als weitere eigenstaendige Testmethoden gezaehlt.
Die Syntax von Empfaenger, Transport, Panel und den bisherigen
WSL-Testmodulen sowie das TOML-Beispiel wurden geprueft. Pylance meldet
fuer Empfaenger und Archivtestmodul keine Diagnosen; im Transport nur
bereits vorhandene Hinweise auf unbenutzte Parameter.

[test_transport_bundle.py](../tests/test_transport_bundle.py) enthaelt
18 neue E3-Testmethoden. Der angepasste bestehende Produktauswahltest
scheiterte zuerst am Altcode, weil unselektierte Metadaten noch im Archiv
lagen. Ein neuer Commit-Test reproduzierte zunaechst den Verlust einer
nach der Vorpruefung veraenderten Altwerkzeugdatei; die erneute Pruefung
nach dem Sichern verhindert dies jetzt mit vollstaendigem Rollback.
Weitere Faelle pruefen unveraenderte Fremd-/geschuetzte Bestandsdateien,
Erstinstallation ohne Empfaenger, Voll-/Teil-/Werkzeugscope, fehlenden/
falschen Merkzettel, falsche/duplizierte/geschuetzte Archivpfade,
Symlinkmitglieder, Stagingfehler mit erfolgreichem Wiederholen,
Dateitypkonflikte, Commit-Rollback, gescheiterten Rollback mit erhaltener
Sicherung, bestehende Fremdsperre sowie echten Bootstrap im Kindprozess
mit abgeschnittenem gzip-Trailer.

**Letzter Live-Lauf: 16.10.2026, 13:12:42 bis 13:12:48 Uhr**, mit originaler
Serverklasse und gepatchtem lokalem ROOT ausschliesslich fuer synthetische
Quellen. Native Windows-SSH-Verbindung zu `192.168.201.6`, bestehender
Schluessel/Hostvertrauen, zusaetzlich StrictHostKeyChecking=yes und
UpdateHostKeys=no. Der Server fuehrte den mitgelieferten Empfaenger unter
Python 3.12.3 aus. Alle sechs Faelle erfolgreich:

- Teilabgleich ersetzt die ganze Quelle; anderes Produkt und geschuetzte
  Daten bleiben unveraendert.
- Werkzeugabgleich entfernt ein besitznachgewiesenes Altwerkzeug,
  behaelt unbekanntes Werkzeug und alle Produkte.
- Vollabgleich behaelt und meldet ein nur serverseitiges Produkt.
- Falsches neues Manifest scheitert ohne Aenderung am bisherigen Stand.
- Abgeschnittenes gzip scheitert vor der Uebernahme.
- Symlinkziel wird abgelehnt; fremde Sentineldatei bleibt unveraendert.

Isoliertes Verzeichnis `/home/adminuser/.ofw-e3-check-7d0w61f8` anhand eines
eigenen Markers gezielt geloescht; anschliessend Existenz false bestaetigt.
Auch vorherige Probedurchlaeufe wurden auf diese Weise bereinigt.
Kein produktiver Werkzeug-/Produktabgleich, Paketbau, Einspielen, Panelstart
oder Zugriff auf die echte lokale Geheimkonfiguration.

Prueftreiber `files\validate_wsl_source.py` und
`files\validate_archive_application_live.py`, letzter Live-Beleg
`files\archive_application_live_2026-10-16.json` im bestehenden
Copilot-Sitzungsordner `ea4f59cc-00bb-48eb-9a11-5ecbcac32389`.
Die aelteren Offlinebelege mit erwarteten E3-Fehlerzustaenden bleiben
historische Nachweise und sind keine aktuelle Erfolgssuite.

### Abschluss und verbleibende Grenzen

E3 ist im vereinbarten verwalteten Umfang behoben; die alten Befunde oben
beschreiben nicht mehr den aktuellen Archivpfad. Die Produktentscheidung
ist absichtlich kein universeller Repository-Loeschspiegel. Zusaetzlicher
Speicher fuer neuen Stand und alte Sicherung ist erforderlich.

Die Umbenennungen sind eine rueckrollbare Folge, keine stromausfallsichere
Mehrdateientransaktion. `.ofw-sync-lock` serialisiert Archivempfaenger,
nicht rsync, manuelle Schreiber oder paralleles Einspielen. Nach hartem
Abbruch kann die Sperre verbleiben und muss nach Pruefung aktiver Prozesse
und Sicherungen bewusst behandelt werden. Sicherungen nach gescheitertem
Rollback nicht loeschen und vor einem weiteren Abgleich wiederherstellen.
E11 bleibt offen; ebenso die anderen nicht beauftragten Reviewpunkte.
Kein Commit und keine Produktionsfreigabe.
