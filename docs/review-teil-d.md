# Review Teil D - Panel: Ablauf, Zustand und Anzeige

> Nachpruefung am 15.10.2026: Callback-/Menueschutz und no_proxy korrigiert.
> Aktueller Stand im Abschnitt "Korrekturen und Nachpruefung".
> Fortsetzung am 16.10.2026: D7/D8 ohne Codeaenderungen nachgeprueft;
> aktuelle Belege und Praezisierungen stehen am Dateiende.
> Danach am 16.10.2026 D8 auf Nutzerauftrag korrigiert; neuester Stand
> in "Umsetzung von D8 am 16.10.2026".
> Danach D7 auf Nutzerauftrag umgesetzt; aktueller Stand im Schlussabschnitt
> "Umsetzung von D7 am 16.10.2026". Aeltere Offenmeldungen sind historisch.
> Anschliessend Analyseanzeigen und bewusstes Ueberspringen auf Nutzerauftrag
> korrigiert; neuester Stand im Schlussabschnitt "Analyseanzeigen und Ueberspringen".

Stand: 15. Oktober 2026.

Der kopflose Runner trennt lokale Arbeiten, einmaliges Hochladen und
Serverphasen nachvollziehbar. Die Oberflaeche hat jedoch keinen durchgaengigen
Auftragszustand: ungesperrte Dialoge und eine abbrechende Nachrichtenschleife
koennen Bedienung und Arbeit voneinander entkoppeln. Fehlerhafte oder unbekannte
Ergebnisse werden an mehreren Stellen zu positiv zusammengefasst.

Das Panel und sein Starter wurden NICHT importiert oder gestartet. Einzelne
verschachtelte Funktionen wurden aus dem AST isoliert und mit reinen
Nachrichten-/Widget-Attrappen ausgefuehrt; dabei wurden weder Fenster noch
Start-Synchronisation erzeugt. Runner-/Vergleichsfunktionen wurden direkt
ausgefuehrt. Keine Netzabfrage; keine geheime Konfiguration gelesen.

## Fehler

### D1 [hoch] bin/win/opsi_panel.py:296 - Callback-Fehler beendet Queue-Verarbeitung

**Was passiert:** show_review, show_delete oder refresh_tree wirft innerhalb von
drain eine Ausnahme. Der Arbeitsfaden wird zwar durch event.set freigegeben, aber
root.after am Funktionsende wird nicht mehr erreicht. Weitere Logs und done
bleiben unbearbeitet; das Panel kann dauerhaft gesperrt erscheinen.

**Beleg:**
```python
box["value"] = panel_review.show_review(root, check_result)
finally:
    event.set()
```
Der naechste root.after(120, drain) steht ausserhalb eines aeusseren finally.
Isolierte Ausfuehrung der echten drain-Funktion mit werfendem Review-Dialog:
worker released=True, poll rescheduled=False.

Zusaetzlich existiert kein report_callback_exception-Hook. Die tatsaechlich
geladene Tk-Standardimplementierung schreibt nur auf sys.stderr und empfiehlt
selbst eine Ueberschreibung, wenn stderr None ist. Der pyw-Starter faengt diese
bereits von Tk abgefangenen Callback-Fehler nicht als Startfehler ab.

**Sicherheit:** bestaetigt fuer Queue-Kontrollfluss und Standardimplementierung;
kein sichtbarer GUI-/pythonw-Lauf.

**Vorschlag:** Callback-Ausnahmen zentral mit Traceback protokollieren und
sichtbar melden; erneutes Scheduling der Queue sicherstellen. Ereignisse auch
im Fehlerfall freigeben und Auftragsabschluss nicht verlieren.

### D2 [hoch] bin/win/opsi_panel.py:908 - Zwei schreibende Menues bleiben offen

**Was passiert:** Waehrend eines Auftrags lassen sich Pruefadresse suchen und
Download-Adresse einrichten oeffnen. Beide koennen product.toml schreiben und
busy(False) melden, waehrend ein anderer Auftrag noch laeuft. Danach lassen
sich weitere ungeschuetzte Aktionen starten.

**Beleg:**
```python
state["menu_entries"] = [
    (menu_product, "Neues Paket anlegen ..."),
    (menu_product, "MSU-Update verwalten ..."),
```
Die Liste enthaelt die beiden Adressdialoge nicht. Ihre Rueckrufe do_check_url
und do_download_url haben keine entsprechende Laufsperre.

start schuetzt zwar einen dort registrierten Runner ueber state["worker"],
andere Arbeiten wie Neuanlage/MSU/Serverabfrage sind aber dort nicht registriert.
busy(False) besitzt keine Auftragskennung und kann fremde Sperren aufheben.

**Sicherheit:** plausibel (Kontrollfluss und Dialog-Schreibwege gelesen).

**Vorschlag:** Beide Menues sperren und jeden Einstieg gegen denselben aktiven
Auftrag absichern. Nur dessen Abschluss darf die Sperre freigeben; ein
Auftragstoken reicht, keine neue Task-Framework-Abhaengigkeit erforderlich.

### D8 [hoch] bin/win/panel_checkurl.py:110 - Netzaufrufe blockieren Tk

**Was passiert:** Katalogsuche, GitHub-/Chocolatey-Abfrage, Adresspruefung und
Probelauf werden unmittelbar im Tk-Rueckruf ausgefuehrt. Bei einem langsamen
oder nicht erreichbaren Dienst werden weder Nachrichten verarbeitet noch
Abbruchklicks bearbeitet.

**Beleg:**
```python
env.root.update_idletasks()
names = versioncheck.evergreen_items(ofwhttp.load_config())
```
update_idletasks bearbeitet keine regulaeren Benutzereignisse waehrend des
folgenden synchronen Requests. Entsprechender Probelauf in apply ab Zeile 345.

**Sicherheit:** plausibel (nur gelesen; bewusst keine Netz-Latenzprobe).

**Vorschlag:** Das vorhandene Hintergrund-/Queue-Muster des Download-Dialogs
verwenden. Feldwerte im Hauptthread erfassen; Resultate ausschliesslich dort
anzeigen und nach Dialogschluss verwerfen.

### D9 [hoch] bin/win/ofwhttp.py:159 - Konfiguriertes no_proxy wirkt nicht

**Was passiert:** In synthetischer Konfiguration ist internal.example.invalid
ausgenommen. Der ProxyHandler setzt die HTTPS-Anfrage dennoch auf den Proxy.
Kein Request wurde gesendet.

**Beleg:**
```python
if no_proxy:
    mapping["no"] = no_proxy
return Proxy([urllib.request.ProxyHandler(mapping)], ...)
```
Der Handler verwendet fuer die Ausnahmepruefung urllib.request.proxy_bypass
und nicht den hinzugefuegten "no"-Mappingeintrag. Direkter Aufruf des echten
Handlers mit ausgeschlossenen Umgebungsausnahmen: req.host wurde
proxy.example.invalid:8080.

**Sicherheit:** bestaetigt (Handler ausgefuehrt; kein Socket/Netzverkehr).

**Vorschlag:** Konfigurierte Ausnahmen requestbezogen in einem passenden
ProxyHandler auswerten. Umgebungs-/Windows-Ausnahmen beibehalten; nicht fuer
einzelne Requests global os.environ umschreiben, da parallele Auftraege laufen.

## Fehler mittlerer Schwere

### D3 [mittel] bin/win/panel_runner.py:120 - Serveraenderung bei Gesamtfehler unsichtbar

**Was passiert:** Bauen gelingt, Einspielen scheitert fuer alle Produkte. Auf dem
Server liegen neue Builds, aber ok ist leer, weshalb das Panel den Serverstand
nicht neu abfragt. Dasselbe kann bei erfolgreichem Sync und spaeterem Fehler
passieren.

**Beleg:**
```python
return bool(ok) and any(step in STEPS_TOUCHING_SERVER for step in steps)
```
server_sync_needed(["build", "publish"], []) ergab False.

**Sicherheit:** bestaetigt fuer Entscheidung; Serveraenderung nicht real ausgefuehrt.

**Vorschlag:** Erreichte beziehungsweise moeglicherweise veraendernde Phasen
separat vom Gesamterfolg erfassen. Nach Teilfehlern neu abfragen oder Anzeige
ausdruecklich als veraltet markieren.

### D7 [mittel] bin/win/logfile.py:403 - Protokollausfall bleibt stumm

**Was passiert:** Protokollordner ist nicht beschreibbar oder spaeter die Platte
voll. open_session gibt None beziehungsweise Session.write verschluckt den
Fehler. Die Oberflaeche meldet nicht, dass keine dauerhafte Abschrift existiert.

**Beleg:**
```python
except OSError:
    return None
```
open_session mit simulierter PermissionError ergab None; die GUI ignoriert das
Ergebnis. Session.write faengt OSError/ValueError ebenfalls ohne Meldung.

**Sicherheit:** bestaetigt fuer Fehlerbehandlung; keine echten Rechte geaendert.

**Vorschlag:** Einmalige sichtbare Warnung mit Zielpfad und Abhilfe, auch bei
spaeterem Schreibausfall. Weiterarbeiten kann zulaessig bleiben, aber nicht
unbemerkt ohne Protokoll.

## Anzeigefehler

### D4 [niedrig] bin/win/opsi_panel.py:661 - Unbekannter Herstellerstand wird aktuell

**Was passiert:** Alle Versionsabfragen liefern Fehler oder keine Version.
Die Zusammenfassung meldet dennoch, alle geprueften Produkte seien aktuell.

**Beleg:**
```python
if stale:
    ...
else:
    emit("Alle geprueften Produkte sind auf dem Stand des Herstellers.")
```
Die echte isolierte summary-Funktion gab genau diese Erfolgsmeldung fuer
vendor="" mit vendor_error="timeout" aus.

**Sicherheit:** bestaetigt (ausgefuehrt).

**Vorschlag:** Aktuell, veraltet und nicht feststellbar getrennt zaehlen;
Fehler/fehlende Werte duerfen nicht in aktuell fallen.

### D5 [niedrig] bin/win/panel_runner.py:640 - Lokale Teilerfolge fehlen im Abbruchergebnis

**Was passiert:** Bei rein lokaler Auswahl gelingt A; B scheitert mit
stop_on_error; C bleibt offen. Rueckgabe enthaelt weder A als Erfolg noch C als
offen, sondern nur ([], ["b"]).

**Beleg:**
```python
if cancelled:
    return self._finish(started, ok, failed)
```
ok wird erst spaeter aus den Serverphasen gebildet. Direkte Runner-Reproduktion
mit ersetzten lokalen Schritten lieferte ([], ["b"]).

**Sicherheit:** bestaetigt (ausgefuehrt).

**Vorschlag:** Bereits vollstaendig erledigte lokale Auftraege korrekt
uebernehmen; bei mehrphasigem Ablauf abgeschlossene Teilphasen und unbearbeitete
Produkte getrennt ausweisen.

### D6 [niedrig] bin/win/panel_status.py:397 - Sortierung widerspricht Vergleich

**Was passiert:** Buchstaben werden beim Vergleichen beruecksichtigt, beim
Sortieren dagegen entfernt. 1.2a und 1.2b haben denselben Sortierschluessel.
Bei 1.2rc10 gegen 1.2rc2 laeuft die Reihenfolge sogar entgegengesetzt.

**Beleg:**
```python
return (tuple(int(t) for t in re.findall(r"\d+", norm)),
        int(package.group(1)) if package else 0)
```
Ausgefuehrt: compare_versions("1.2rc10","1.2rc2")=-1, Sortiervergleich=+1.

**Sicherheit:** bestaetigt (ausgefuehrt).

**Vorschlag:** Gemeinsamen Vergleichs-/Sortierschluessel verwenden.
Fachliche Ordnung fuer Buchstaben vorher definieren; nicht einfach eine neue
SemVer-Regel ueber alle Herstellerversionen stuelpen.

## Gepruefte Versionspaare

| Links / rechts | Produktvergleich | Herstellervergleich | Einordnung |
|---|---|---|---|
| 1.10 / 1.9 | links neuer | links neuer | numerisch korrekt |
| 2.0 / 2 | links neuer | gleich | Oberflaechen verwenden verschiedene Nullgruppenregeln; Client fuellt ebenfalls auf |
| 1.2.3.4 / 1.2.3 | links neuer | links neuer | vierte Stelle nicht pauschal abgeschnitten |
| 1.2a / 1.2b | links aelter | links aelter | Sortierung unterscheidet nicht, D6 |
| 1.2rc10 / 1.2rc2 | links aelter | links aelter | lexikalisch, keine allgemein bestaetigte fachliche Vorabversionsordnung |
| Paketversion -7 | Anzeige 1.0--7 | nicht anwendbar | Parser liest Produkt 1.0- / Paket 7; ungueltige Eingabe muss B8 verhindern |

Herstellervergleich kuerzt bewusst lokale Praezision auf die vom Hersteller
angegebene Stellenzahl. Das wird hier nicht als eigener Fehler gewertet.

## Threads, Abbruch und Protokolle

- emit uebergibt Nachrichten unter gemeinsamem Lock; Dialoge werden im
  Hauptthread bearbeitet. set_server_status veraendert nur Daten, keine Widgets.
  In den untersuchten Workern kein bestaetigter direkter Tk-Zugriff.
- stop_flag wird vor Schritten geprueft; Netzwerk-/Python-Arbeit wird nicht
  mitten im Funktionsaufruf unterbrochen. do_cancel versucht zusaetzlich den
  aktuell registrierten Transportprozess zu beenden. Kein Rollback zugesagt.
- Serverphasen nehmen nur erfolgreiche Produkte in die naechste Phase mit.
- Retention loescht nur eigenes Praefix/Endung; Loeschfehler blockieren Start
  nicht. Append verhindert Trunkierung.
- Zwei zeitgleiche Logstarts koennen wegen Exists/Open-Rennen denselben Namen
  erhalten; PID-Suffix greift nur nach bereits sichtbarer Kollision. Kein
  bestaetigter Datenverlust, keine echte Mehrprozessprobe. Immer PID im Namen
  oder exklusive Anlage waere eine kleine Verbesserung.
- CleanUpTest verwendet feste September-2026-Dateien gegen die reale aktuelle
  Uhrzeit. Das ist eine Zeitannahme, kein zeitunabhaengiger Retention-Test.
- Die Behauptung im pyw-Starter, nach Fensterstart lande jeder Fehler im
  Protokoll, stimmt wegen D1 nicht.

## Tests

111 Tests erfolgreich: test_logfile; SeparationTest/HiddenModuleNamesTest aus
test_panel_module; gezielte Versions-, Runner-, Paketversions-, Sync- und
ServerCommand-Klassen aus test_depot_list.
Netz und geheime Konfiguration im Prozess gesperrt, Bytecode deaktiviert.
test_panel_table nicht ausgefuehrt: erzeugt schon bei Testdekoration ein echtes
Tk-Fenster. Kein Panelstart und kein sichtbarer/unsichtbarer GUI-Test.

Ein bestehender ServerSyncTest erwartet ausdruecklich False bei leerem ok:
der Test sichert damit die zu enge Annahme hinter D3 ab.

## Verbesserungen

1. Bereits vorhandenes Dialog-Hintergrundmuster vereinheitlichen, nicht mehrere
   busy-Varianten pflegen. Aufwand mittel; Nutzen: weniger Auftragsrennen.
2. Reine Zusammenfassungs- und Auswahlfunktionen aus verschachtelten Tk-
   Rueckrufen herausloesen. Aufwand klein; Nutzen: direkt testbar ohne AST-
   Extraktion und Widget-Attrappen.
3. Produktliste einmal je Refresh konsistent einlesen. Aufwand mittel;
   Nutzen: weniger wiederholtes TOML-/Verzeichnislesen im Hauptthread.
   Keine gemessene Beschleunigungszahl behauptet.
4. Logdateinamen pro Prozess eindeutig machen und Uhr im Retention-Test
   fixieren. Aufwand klein; Nutzen: zuordenbare parallele Sitzungen.

## Verdachtsfaelle

| Fall | Ergebnis |
|---|---|
| F4 no_proxy | besteht noch; echter Handler ignoriert konfigurierte Ausnahme, D9 |
| F5 zwei Menues | besteht noch; Adressdialoge fehlen in Sperrliste, D2 |
| F6 Tk/pythonw | besteht noch; kein Hook, Queue kann ausfallen, D1 |
| F1/F7 | noch in E |
| F2/F3/F8 | Ergebnisse aus B unveraendert |

## Geprueft und in Ordnung

- Reihenfolge lokal -> einmal Sync -> Serverphasen.
- Paketversion wird lokal vor Sync erhoeht, nicht erst am Server.
- Fehlerhafte Produkte werden normalerweise aus Folgephasen ausgeschlossen.
- Gewoehnlicher zweiter Runner-Start ist gegen aktiven state.worker geschuetzt.
- Queue statt direkter Widget-Aufrufe in den untersuchten Workern.
- Numerischer Vergleich 1.10 gegen 1.9 und numerische Paketrevisionen.

## Nicht geprueft

- Echte Tk-Bedienung, pythonw-Status und Mehrprozess-Logdateien: kein Fensterstart.
- Netzwartezeiten und Server-Abbruchfolgen: keine Verbindung aufgebaut.
- Herstelleruebergreifende alphabetische Versionsordnung fachlich nicht definiert.
- F1/F7 und Serverwiederholbarkeit folgen in E.

## Fehlende Tests

1. test_drain_reschedules_after_callback_error - Nachrichtenschleife bleibt aktiv.
2. test_pythonw_callback_exception_is_logged_and_visible - Kein stummer Fehler.
3. test_all_mutating_menu_actions_are_locked_while_busy - Keine zweite Schreibaktion.
4. test_foreign_job_completion_cannot_release_busy_state - Nur eigener Auftrag endet.
5. test_failed_publish_refreshes_successfully_built_server_state - Teilstand sichtbar.
6. test_unknown_vendor_status_is_not_reported_up_to_date - Keine falsche Entwarnung.
7. test_local_stop_on_error_preserves_completed_results - Teilergebnis vollstaendig.
8. test_version_sorting_matches_comparison_with_letters - Konsistente Reihenfolge.
9. test_log_write_failure_warns_once_without_recursive_logging - Ausfall sichtbar.
10. test_configured_no_proxy_bypasses_without_global_environment_changes -
    Konfigurierte Ausnahme wirkt auch bei parallelen Requests.

## Korrekturen und Nachpruefung

- D1: Queue-Verarbeitung und Pollerscheduling sind getrennt. Auch nach
  einer Callback-Ausnahme wird erneut eingeplant; wartende Dialogereignisse
  werden weiterhin freigegeben. Ein report_callback_exception-Hook schreibt
  den Traceback ins Protokoll und zeigt den Fehler an.
- D2: Beide Adressmenues werden gesperrt und pruefen vor dem Oeffnen den
  Busyzustand. Auch normaler Runnerstart und Button-Aktualisierung
  beruecksichtigen aktive Nicht-Runner-Aufgaben.
- D9: Ein requestbezogener ProxyHandler wertet konfiguriertes no_proxy aus.
  Bestehende System-/Umgebungsausnahmen bleiben wirksam; os.environ wird
  nicht voruebergehend veraendert.
- **Vorher/nachher:** Die drei neuen Tests waren vor der Korrektur rot
  (einschliesslich beider Dialoge als Unterfaelle) und sind jetzt gruen.
  Sie fuehren Originalfunktionen beziehungsweise den echten HTTPS-Handler
  aus; nur Fenster-/Prozessgrenzen sind ersetzt. Tests:
  [test_panel_safety.py](../tests/test_panel_safety.py).
- **Zweite Tranche:** D2 ist ueber Auftragskennungen abgesichert, einschliesslich
  vorher geoeffneter Dialoge, Werkzeugabgleich und Threadstartfehler. Ein
  geschlossener Download-Dialog gibt einen laufenden Auftrag nicht vorzeitig frei.
  D3: moegliche Serveraenderung wird unabhaengig vom Gesamterfolg erfasst; nach
  Abbruch wird der Cache ungueltig, nach Teilfehler neu abgefragt. D4: Hersteller-
  Fehler und fehlende Antworten sind unbekannt, nicht aktuell. D5: lokale
  Teilerfolge und unbearbeitete Produkte bleiben im Ergebnis/Protokoll sichtbar;
  die CLI liefert bei unbearbeiteten Produkten keinen Erfolgscode.
- **Nachpruefung:** Neben isolierten Originalfunktionen wurden die zehn bestehenden
  Tk-Download-Dialogtests mit simulierten Abrufen unter Windows ausgefuehrt.
  Kein Panelimport/-start, kein pythonw-Gesamtlauf und keine Netzanfrage in dieser
  Tranche. D6/D7/D8 bleiben offen; insbesondere ist die Pruefadresssuche weiterhin
  synchron und es gibt keine Mehrprozess-Logpruefung.

## Fortsetzung am 16.10.2026: D7 und D8

Keine neue Korrekturtranche. Anwendungscode und Repositorytests blieben
unveraendert. Vollstaendige Belege, Vorschlaege und Abnahmekriterien stehen in
der [aktuellen Gesamtbilanz](review-aenderungsvorschlaege.md#review-fortsetzung-offene-transfer--log--und-dialogbefunde).

- **D7 [mittel] praezisiert:** Anders als im historischen Erstbefund
  beschrieben, warnt das Hauptfenster bereits bei einer fehlenden Sitzung.
  Der Aufrufer wurde gelesen, das Panel nicht gestartet. Offen bleiben
  verschluckte spaetere Schreib-/Flushfehler und eine fehlende CLI-Startwarnung.
  Neu reproduziert: Auch nach einem Fehler beim ersten Flush kann open_session
  ein Session-Objekt liefern; die GUI-Pruefung auf None greift dann nicht.
- **D7 Mehrprozessbeleg:** Zwei echte Python-Prozesse mit identischer
  vorgegebener Sekunde wurden nach der Namenswahl synchronisiert. Beide
  oeffneten dieselbe Logdatei: zwei Sitzungen, eine Datei. Keine echte
  Rechteaenderung. Die kurzen Meldungen beider Prozesse blieben lesbar;
  Datenverlust oder kaputte Langdatensaetze sind damit nicht bewiesen.
- **D8 [hoch] jetzt laufzeitbestaetigt:** Echter isolierter Tk-Dialog mit
  synthetischen Eingaben, ohne Panelstart. Evergreen, Adresspruefung und
  Uebernahme-Probelauf wurden mit jeweils 80 ms verzoegerter Antwort
  ausgefuehrt. Der Abruf lief jeweils im Tk-Thread, der Callback brauchte
  mindestens 70 ms und ein faelliger 1-ms-Timer wurde erst danach verarbeitet.
  Keine echte Netzabfrage oder Behauptung ueber reale Herstellerlatenz.
- **D8 Besitzluecke:** Nach einer Klartextantwort erfolgt die zusaetzliche
  fetch_version-Pruefung erst nach env.finish(owner). Beim zweiten Abruf
  war in der Probe kein Besitzer mehr aktiv. Bei der spaeteren asynchronen
  Umsetzung muss dieser zweite Abruf zum selben Auftrag gehoeren.
- **Pruefung:** Zusammen mit E3 insgesamt 59 erfolgreiche Faelle:
  48 vorhandene Tests und elf neue Belegproben im externen Sitzungsspeicher.
  Diese neuen Proben bestaetigen bestehende Fehler; keine Behebung behauptet.
  Netzwerk und echte Geheimkonfiguration waren gesperrt.

## Umsetzung von D8 am 16.10.2026

### Netzarbeit und Auftragsbesitz

[panel_checkurl.py](../bin/win/panel_checkurl.py) fuehrt keine Netzabfrage
mehr unmittelbar im Tk-Rueckruf aus. Die abgedeckten Wege sind:

- Evergreen-Katalog und Suchauswertung;
- GitHub-Suche;
- Chocolatey-Paketabfrage und anschliessendes Lesen des AU-Skripts;
- Auswahl und Abruf eines Evergreen-Manifests;
- Adressabruf mit JSON-/XML-Feldauswahl; bei Klartext gehoert der zweite
  fetch_version-Abruf zum selben, noch reservierten Auftrag;
- Probelauf nach Anklicken eines JSON-/XML-Feldes;
- Probelauf nach Speichern der Pruefeinstellungen.

Feldwerte und Auswahl werden im Tk-Faden erfasst. Der Arbeitsthread
erhaelt nur diese Werte, liest die Konfiguration und ruft die bestehenden
Fach-/HTTP-Funktionen auf. Resultat oder Ausnahme reisen ueber eine
Queue zurueck; ausschliesslich der Tk-Faden prueft Gueltigkeit,
aktualisiert Widgets und gibt die genaue Auftragskennung frei.
update_idletasks ist kein Ersatz fuer diese Trennung mehr.

Hierzu wurde das vorhandene Hintergrund-/Queue-Muster aus
[panel_downloadurl.py](../bin/win/panel_downloadurl.py) als gemeinsamer
[DialogTask](../bin/win/panel_widgets.py) herausgeloest. Die Download-
und Pruefadressdialoge verwenden denselben Helfer. Im Unterschied zum
bisherigen lokalen Helfer wird der Besitzer erst nach Ergebnisrueckruf
oder Fehlerbehandlung freigegeben, auch wenn der Ergebnisrueckruf wirft.
Ein Folgeabruf im Download-Dialog wird ueber den naechsten Tk-Durchlauf
gestartet, damit er erst nach Freigabe einen neuen Besitzer anfordert.

### Eingabeaenderung, Dialogschluss und Fehler

Aktionstasten bleiben bis zum konsumierten Abschluss gesperrt; ein
fertiger Arbeitsthread allein erteilt noch keine Startfreigabe.
Die Pruefadresssuche zaehlt jede Eingabeaenderung. Ein Ergebnis mit alter
Revision wird verworfen und protokolliert, selbst wenn der Text inzwischen
wieder dem Ausgangstext entspricht. Ein Manifest muss weiterhin zur
ausgewaehlten Fundstelle passen.

Abbrechen, Fensterschliesskreuz und externe Zerstoerung des Dialogfensters
markieren ihn geschlossen. Noch ausstehende Such-/Pruefantworten werden
nicht mehr angezeigt; die Queue wird ueber das Hauptfenster weiter
abgeholt. Die Kennung bleibt bis zum Abschluss reserviert. Fehler nach
Dialogschluss werden protokolliert, keine zerstoerten Widgets angesprochen.
Arbeit-, Threadstart- und Ergebnisrueckruffehler lassen den Besitzer
nicht dauerhaft gesperrt; Start-/Callbackfehler werden nicht verschluckt.

Uebernehmen schreibt wie bisher die Einstellungen lokal und schliesst
das Fenster; nur der bisher blockierende Probelauf ist nun asynchron.
Dessen Ergebnis oder Fehler geht auch nach Dialogschluss ins Protokoll,
die Produktliste wird aktualisiert. Fehler beim Schreiben werden explizit
angezeigt und protokolliert; dann wird kein Probelauf gestartet.

### Verifikation

**314 gezielte Windows-Tests erfolgreich.** Darunter 24 neue Methoden
in [test_panel_checkurl.py](../tests/test_panel_checkurl.py):
16 Faelle mit echtem isoliertem Pruefadressdialog, ein Fall mit echtem
Download-Dialog fuer den Folgeabruf sowie sieben gezielte Helferfaelle.
Vier Kernregressionen scheiterten zuerst am vorherigen Code:
Katalog, Adressabruf und Uebernahme blockierten den Tk-Faden; der
Klartext-Zweitabruf lief nach Freigabe ohne Besitzer.

Die neuen Faelle halten Antworten ueber Events explizit zurueck,
pruefen Abrufe ausserhalb des Tk-Fadens und lassen waehrenddessen
faellige Tk-Timer laufen. Das ist kein Vergleich geschaetzter
Herstellerlatenzen. Alle oben aufgefuehrten Netzwege sind abgedeckt,
ausserdem Eingaberevision einschliesslich Wiederherstellen des alten
Textes, Doppelstart, Schliessen/Zerstoeren, Fehleranzeige mit Wiederholung,
Speicherfehler und ein fehlgeschlagener Probelauf nach Dialogschluss.
Arbeit, Auswertung und Auftragskennung sind getrennt geprueft.

Die bestehenden Download-Dialogtests fuer spaete Ergebnisse,
gewechselte Seite, fehlgeschlagenes Nachladen, Probelauf nach
Dialogschluss und Regex-Zeitlimit blieben erfolgreich, ebenso
Versions-, Panel-, Modul- und Transferregressionen. Der bereits
vorhandene Download-Besitztest wurde auf den gemeinsamen Helfer umgestellt.

**199 kopflose Testausfuehrungen unter WSL erfolgreich.** Der erste
optionale WSL-Lauf hatte zehn Fehler ausschliesslich wegen dort fehlendem
tkinter in bestehenden GUI-Tests. Keine Installation vorgenommen; die
anschliessende Auswahl enthaelt nur kopflose Helfer-/Fachtests.
Die echten GUI-Faelle wurden unter Windows erfolgreich ausgefuehrt.

Pylance in den drei Anwendungsmodulen und dem neuen Testmodul ohne
Fehler-/Warndiagnosen; nur Hinweise auf unbenutzte Parameter.
Syntax neun betroffener/bisheriger Pythondateien und Beispiel-TOML
erfolgreich geprueft. Ausfuehrung mit dem vorhandenen geschuetzten Treiber
`files\validate_wsl_source.py` im Sitzungsordner
`ea4f59cc-00bb-48eb-9a11-5ecbcac32389`; echte lokale Geheimkonfiguration
und Python-Netzzugriff gesperrt. Die alten D8-Fehlerproben bleiben
historische Nachweise, keine aktuelle Erfolgssuite.

### Abschluss und Grenzen

D8 ist korrigiert; die obigen Offenmeldungen beschreiben den historischen
Stand. Schliessen ist kein harter HTTP-Abbruch: laufende Abfragen nutzen
weiterhin die bisherigen Zeitlimits, solange bleibt der Auftrag reserviert.
Keine Aenderung der allgemeinen TOML-Schreibsemantik oder anderer
Reviewpakete. D7, E11 und Clientintegration bleiben offen.

README und Anleitung erklaeren die neue Ausfuehrung und Schliesssemantik.
Vorhandene Nutzer-/Produktaenderungen blieben unangetastet; kein
Panel-/Starterstart, Server-/Herstellerzugriff, produktiver Sync, Build,
Lesen der echten Geheimkonfiguration oder Commit.

## Umsetzung von D7 am 16.10.2026

Der Nutzer hat die vorgeschlagene Fehlerpolitik und die lesbare Anzeige
freigegeben: Ein Dateilogfehler soll den Auftrag nicht abbrechen, aber niemals
als weiterhin gesunde Protokollierung erscheinen. D7 ist in diesem Umfang
umgesetzt.

### Sitzungsdatei, Fehler und Aufbewahrung

[logfile.py](../bin/win/logfile.py) fuehrt die Zustaende `active`, `failed`
und `closed`. Auch das erste Schreiben und Flushen wird geprueft; ein dabei
fehlgeschlagenes Log gilt nicht als erfolgreich geoeffnet.
Anlege-, Schreib-, Flush- und Schliessfehler erzeugen einmal je betroffenem
Log eine Meldung mit Ziel, Operation und Ursache. Weitere Schreibversuche
auf dem fehlgeschlagenen Sink unterbleiben. Eine bewusste neue Sitzung
nach dem Schliessen ist moeglich, kein stilles Wiedereroeffnen oder
automatisches Ersatzlog.

Dateinamen enthalten Mikrosekunden, PID und Zufallskennung; die Anlage erfolgt
exklusiv mit begrenzter Kollisionswiederholung. Eine dauerhafte
`.ofw-log.lock` serialisiert Reservierung und Rotation ueber Prozessgrenzen.
Windows verwendet dafuer `msvcrt`, POSIX `flock`. Aktive Windows-Dateien werden
ueber ihre fehlende Loeschfreigabe erkannt, ohne sie umzubenennen oder zu
loeschen; POSIX-Sitzungen halten eine eigene Dateisperre.
Damit bleiben auch bei `keep=0` alle aktiven Sitzungen erhalten.
Standardmaessig werden je Praefix die juengsten 30 abgeschlossenen Sitzungen
zusaetzlich zu aktiven Logs aufbewahrt. Nur bekannte regulaere Sitzungsdateien
werden bereinigt; Fehler der Pflege werden gesondert gemeldet.
Die Sperrdatei nicht manuell entfernen: Betriebssystem-Sperren werden
auch nach einem Prozessabbruch freigegeben, ohne die Datei loeschen zu muessen.

Der bisherige RFC-5424-Dateiaufbau einschliesslich Mehrzeilenrahmung bleibt
erhalten. Zeit und Aktionskontext werden beim Erzeugen einer Meldung erfasst,
nicht erst beim spaeteren Leeren der Tk-Warteschlange.

### Panel, CLI und Starter

[LogView](../bin/win/panel_widgets.py) buendelt lesbare Darstellung,
Farben, Logzustand, Leeren und Export. Uhrzeit, Stufe und bekannter
Produkt-/Aktionskontext stehen vor der Meldung; Folgezeilen sind ausgerichtet.
Explizite Erfolgsmeldungen werden als Erfolg dargestellt, nicht beliebige
unauffaellige Ausgaben pauschal als erfolgreich eingestuft.
Der Runner setzt den bekannten Produktkontext und eine eindeutige abschliessende
Ergebnisstufe; URL-Dialoge reichen ihren Kontext auch in Arbeit und Rueckruf
weiter. Kontext wird anschliessend wiederhergestellt.

[opsi_panel.py](../bin/win/opsi_panel.py) stellt den dauerhaften Logfehlerhinweis
ausserhalb des einklappbaren Logbereichs dar. Die Anzeige und ihre Warteschlange
funktionieren nach einem Dateifehler weiter; Hinweise werden direkt angezeigt,
nicht erneut durch den fehlgeschlagenen Dateischreiber geschickt.
Beim Fensterschluss werden neue Schliess-/Pflegefehler noch vor der Zerstoerung
angezeigt. Der [CLI-Runner](../bin/win/panel_runner.py) und CLI-Einstieg melden
Logfehler auf stderr, auch nach dem letzten Blockflush und Schliessen.
Der fachliche Rueckgabecode bleibt von einem blossen Logfehler unveraendert.
Der [Starter](../bin/win/opsi_panel.pyw) nimmt Logfehler in seinen Absturzbericht
auf, ohne einen bekannten fehlgeschlagenen Sink erneut zu oeffnen.
Seine schon bestehende temporaere Absturzbericht-Datei bleibt erhalten;
sie ist kein neu eingefuehrtes Ersatzlog fuer den Normalbetrieb.

Hochscrollen haelt die Leseposition bis zur Rueckkehr ganz ans Ende.
"Anzeige leeren" entfernt weder das Sitzungslog noch den Fehlerhinweis.
"Protokoll speichern" exportiert den aktuellen lesbaren Anzeigetext mit
Dateiauswahl und eindeutigem Namensvorschlag, ohne vorhandene Dateien zu
ueberschreiben. Abbruch erzeugt keinen Export; Fehler ergeben keine
Erfolgsmeldung. Eine bei Schreibfehler nur teilweise entstandene Exportdatei
kann fuer die Diagnose erhalten bleiben.

### Nachweise und korrigierte Zwischenstaende

**385 gezielte Windows-Tests erfolgreich**, darunter **31 neue D7-Methoden**
in [test_log_reliability.py](../tests/test_log_reliability.py):
26 kopflose Faelle und fuenf echte isolierte Tk-Faelle.
Bestehende Log-, Dialog-, Panel-, Versions-, Server- und Transportregressionen
bleiben erfolgreich. Die Auswahl fuehrt keine produktiven Auftraege aus.

- Fehlerattrappen pruefen Oeffnen, erstes und spaeteres Schreiben/Flushen,
  Schliessen, genau eine Meldung und unterbleibende Wiederholungen.
  Auch die GUI-Nachrichten landen nach einem Dateifehler weiter in der Queue.
- Zwei gleichzeitig laufende echte Python-Prozesse verwenden bei festgehaltener
  gleicher Zeit verschiedene Dateien. Jeweils eigene 16-KB-Nachrichten bleiben
  getrennt. Rotation mit null aufzubewahrenden Altlogs entfernt keine aktive
  Datei. Ein eigener synthetischer Kindprozess wird gezielt beendet;
  danach funktionieren Sperruebernahme und Bereinigung ohne manuelles
  Entfernen einer vermeintlich veralteten Sperrdatei.
- Rueckrufe, Kontextwiederherstellung, identischer fest vorgegebener Zeitstempel
  in Datei und Queue, CLI-Ergebniscode, Schliesswarnung vor Fensterende,
  Exportabbruch/-fehler/-erfolg und Starter-Fehlerbericht sind direkt geprueft.
  Der Starter wurde dazu nicht gestartet; sein Loggingblock wird AST-isoliert
  ausgefuehrt.
- Echte Tk-Faelle pruefen Mehrzeilenansicht/Farben, fortgesetzte Anzeige nach
  Fehler, dauerhaften Hinweis trotz Leeren, unveraendertes Sitzungslog,
  Klartextexport ohne Ueberschreiben und Scrollposition.
  Die Regression mit nur einer Zeile Abstand zum Ende eines 10.000-Zeilen-Logs
  scheiterte zuerst am Schwellwert `.999`; Nachfuehren ist jetzt nur bei
  vollstaendig erreichtem Ende erlaubt.

Ein zwischenzeitlicher grosser Testlauf zeigte Tk-Variablenfinalisierung in einem
Arbeitsthread und daraus folgende Zeitueberschreitungen. Die Arbeitshuelle
haelt jetzt nur Arbeit, Queue und unveraenderliche Kontextwerte, nicht das
GUI-Auftragsobjekt. Die zyklischen Tk-Testobjekte werden im Hauptfaden
bereinigt; die abschliessenden Laeufe sind ohne diese Fehler erfolgreich.

**265 kopflose WSL-Testausfuehrungen erfolgreich**, einschliesslich derselben
Mehrprozessfaelle mit POSIX-Sperren. Tk ist dort nicht installiert; die echten
GUI-Nachweise stammen aus Windows. Syntax von **15 Pythondateien** und
Beispiel-TOML erfolgreich geprueft. Pylance in den untersuchten D7-Modulen
ohne Fehler-/Warndiagnosen; Informationshinweise auf unbenutzte Parameter
und plattformabhaengig unerreichbaren Code bleiben.
Der geschuetzte Sitzungstreiber sperrt echte lokale Geheimkonfiguration
und Python-Netzzugriff.

### Grenzen und Abschluss

Native Windows- und Linux/WSL-Sperren sind jeweils geprueft, nicht gemischte
Windows-/WSL-Zugriffe auf ein gemeinsames Verzeichnis oder beliebige
Netzdateisysteme. Flushen ersetzt kein `fsync` und garantiert keine
Stromausfallsicherheit. Eine Groessenobergrenze wurde nicht eingefuehrt.
Bei Dateiausfall ist die Anzeige nutzbar, aber kein Ersatz fuer ein
vollstaendiges Sitzungslog; Export an einen beschreibbaren Ort bleibt
eine bewusste Nutzeraktion.

D7 ist abgeschlossen. E11, Clientintegration und die weiteren im
[Review-Stand](review-stand.md) aufgefuehrten Befunde bleiben offen.
README und Anleitung wurden aktualisiert. Keine neuen Abhaengigkeiten,
kein Panel-/Starterstart, kein Server-/Herstellerzugriff, produktiver Sync,
Build, Lesen der echten Geheimkonfiguration oder Commit.
Vorhandene Nutzer-/Produktaenderungen und die bestehenden Dokumentloeschungen
blieben unangetastet.

## Analyseanzeigen und Ueberspringen am 16.10.2026

Der Nutzer meldete einen erfolgreichen MSU-Import, anschliessend
"Version: NICHT ERMITTELBAR", "Verworfen" und einen fehlgeschlagenen Lauf.
Die aktuelle Produktkonfiguration und Metadaten wurden ausschliesslich
lesend geprueft: Ziel KB5127648, Datum 2026.10.13, Build 26200.9711
und Oktober-Beschreibung sind konsistent gespeichert. Die erste KB-Warnung
bezog sich auf den alten Stand vor dieser Uebernahme.

Der Ablauf war unabhaengig davon reproduzierbar: MSUs liefern absichtlich
keine Dateiversion; das Paketdatum kommt aus der Konfiguration.
Ueberspringen/Schliesskreuz liefert im Analysefenster `None`.
Der Runner klassifizierte dies bisher wie einen Fehler. Die konkrete
Klickfolge ist aus dem Log nicht unterscheidbar; beide Wege haben dieselbe
Wirkung. Ein bestehender Test bestaetigte die bisherige Fehlerzaehlung.

Auf ausdrueckliche Nutzerfreigabe korrigiert:

- [probe.py](../bin/win/probe.py) liefert die gemeinsame Versionsmeldung
  fuer Panel und Probe-CLI. MSU: Paketdatum aus `version_override`,
  kenntlich als `[source] version` statt vermeintlicher Dateiversion.
  Fehlendes Datum bleibt eine Warnung; rohe Analyseversion bleibt leer
  und `version_trusted` bleibt falsch. Andere Dateiversionen unveraendert.
- [panel_runner.py](../bin/win/panel_runner.py) fuehrt bewusst ausgelassene
  Produkte in `Runner.skipped`, getrennt von Fehlern und nicht bearbeiteten
  Produkten. Die Rueckgabe bleibt `(ok, failed)`; `failed` enthaelt nur
  echte Fehler. Uebersprungene werden aus allen Folgephasen ausgeschlossen:
  kein Bump, Sync, Build, Einspielen, Abholen oder Cleanup. Andere Produkte
  laufen auch bei gesetztem Stop-bei-Fehler weiter. Der Schluss zeigt
  eigene Anzahl/IDs statt eines roten Fehlerabschlusses.
- Die CLI meldet einen unvollstaendigen Durchgang mit uebersprungenen
  Produkten weiterhin nicht als vollstaendigen Erfolg (Exit 1).
  Ohne grafischen Review-Hook wird regulaer keine Benutzereingabe erwartet.
- Ein technischer Review-Dialogfehler wird vom Tk-Hauptthread an den
  wartenden Worker weitergegeben und dort als Fehler behandelt, statt wie
  ein bewusstes Verwerfen auszusehen. Das Ereignis wird auch dann gesetzt;
  die bestehende GUI-Fehleranzeige und weitere Queue-Abfrage bleiben erhalten.
- Der Dialoghinweis erklaert: Ueberspringen nimmt bereits gespeicherte
  Produkt-/Analysedaten nicht zurueck. Ohne Aenderungswunsch trotzdem
  "Uebernehmen und weiter" waehlen, wenn das Produkt weiterlaufen soll.

### Verifikation

**227 gezielte Windows-Tests und 218 kopflose WSL-Ausfuehrungen erfolgreich.**
Zehn neue Methoden und zwei unmittelbar verwandte bestehende
Verhaltensregressionen in
[test_depot_list.py](../tests/test_depot_list.py),
[test_probe.py](../tests/test_probe.py) und
[test_panel_safety.py](../tests/test_panel_safety.py).
Versionsanzeige, bisherige Fehlerzaehlung und fehlende Dialogfehlerweitergabe
zuerst am alten Code reproduziert; anschliessend erfolgreiche Regression.
Der vorhandene CLI-Logausfalltest erhielt das neue explizite Statusfeld.

Geprueft: nur uebersprungene Produkte ohne Serveraktionen, gemischter Lauf
mit Erfolg/Skip beziehungsweise echtem Fehler/Skip, Stop-bei-Fehler,
Wiederverwendung des Runners, unveraenderte Paketversion fuer Skip,
CLI-Ergebnis, MSU mit/ohne Datum, normale Dateiversion und Callbackfehler
ohne wartenden Worker haengenzulassen. Syntax von 29 Pythondateien
und Beispiel-TOML erfolgreich; Pylance fuer die geaenderten
Funktionsmodule ohne Fehler-/Warndiagnosen, nur Informationshinweise.
Im bestehenden Testmodul `test_panel_safety.py` bleiben drei
`reportMissingImports` fuer unveraenderte dynamisch erreichbare
Panelimporte; die geschuetzten Testlaeufe loesen diese Importe korrekt auf.

Keine echten Produkt-/MSU-Dateien veraendert, keine echte MSU erneut
gehasht oder kopiert, keine Geheimkonfiguration gelesen, kein produktiver
Panel-/Serverstart, Sync, Build oder Commit durch den Assistenten.
Keine neuen Abhaengigkeiten. Das Panel muss fuer den neuen Code neu
gestartet werden. D6 und die uebrigen offenen Reviewpunkte bleiben offen.
