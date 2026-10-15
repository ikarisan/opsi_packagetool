# Review Teil D - Panel: Ablauf, Zustand und Anzeige

> Nachpruefung am 15.10.2026: Callback-/Menueschutz und no_proxy korrigiert.
> Aktueller Stand im Abschnitt "Korrekturen und Nachpruefung".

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
