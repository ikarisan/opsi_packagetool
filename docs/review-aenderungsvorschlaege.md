# Review A bis E - Verifizierte Grundlagen und priorisierte Aenderungen

> Aktualisierung am 15.10.2026: Erste und zweite Tranche umgesetzt.
> Die zehn Aenderungspakete bleiben als Gesamtziel erhalten; den aktuellen Stand
> beschreibt unten "Zweite Tranche: Auftragsbesitz, Vorpruefung und Teilzustaende".
> Fortsetzung am 16.10.2026: E3, D7 und D8 offline nachgeprueft, ohne
> Codekorrekturen. Neuester Stand im Schlussabschnitt
> "Review-Fortsetzung: offene Transfer-, Log- und Dialogbefunde".
> Danach lesende Serverinventur auf Nutzerfreigabe, ebenfalls am 16.10.2026;
> siehe Schlussabschnitt "Lesende Serverpruefung".
> Nachtrag um 12:33 Uhr: Ursache der WSL-Verbindungsstoerung durch
> erfolgreiche SSH-Quelladressbindung eingegrenzt; siehe Schlussabschnitt
> "WSL-Quelladressbindung".
> Aktuell danach umgesetzt: explizites wsl_source_ip und separater
> Panel-WSL-Verbindungstest; Umsetzungsbilanz am Dateiende.
> Neuester Stand: E3 nach vereinbarter Loesch-/Erhaltungsregel umgesetzt;
> siehe "Umsetzung von E3" am Dateiende. Aeltere Offenmeldungen sind historisch.
> Danach umgesetzt: D8 asynchrone Pruefadresssuche mit gemeinsamem
> Dialoghelfer; neuester Stand im Schlussabschnitt "Umsetzung von D8".
> Danach D7 verlaessliche Sitzungslogs und lesbare Anzeige auf Nutzerauftrag
> umgesetzt; aktueller Stand im Schlussabschnitt "Umsetzung von D7".
> Danach C8 zielgebundene MSU-Angaben und sichere Zielauswahl umgesetzt;
> aktueller Stand im Schlussabschnitt "Umsetzung von C8".
> Anschliessend gemeinsame Produkt-TOML-Schreibabsicherung einschliesslich
> C6 umgesetzt; neuester Stand im Schlussabschnitt "TOML-Schreibwege".
> Danach Analyseanzeigen und bewusstes Ueberspringen korrigiert;
> neuester Nachtrag im Schlussabschnitt "Analyseanzeigen und Ueberspringen".
> Danach B11/B13 auf `code-review-generator` umgesetzt; aktueller Nachtrag
> im Schlussabschnitt "Generatorabsicherung B11/B13".

Stand: 15. Oktober 2026.

Die wichtigste Verbesserung ist nicht mehr Fehlerbehandlung am Rand, sondern
ein durchgaengiger Grundsatz: Ein neuer Stand darf erst dann als erfolgreich
gelten, wenn Eingaben, Dateibestand und Ergebnis zusammenpassen. Bestaetigte
Python-Fehler betreffen insbesondere Datenverlust beim Schreiben/Loeschen,
inkonsistente MSU-Uebernahmen, abweichende Transferfilter und falsche
Erfolgsrueckgaben. Die besonders folgenreichen Clientbefunde sind dagegen
bislang aus dem Skriptfluss abgeleitet und benoetigen vor ihrer Freigabe einen
isolierten opsi-Clienttest.

## Grundlage und Verifikationsniveau

Ausgewertet wurden alle fuenf Einzelberichte:

- [Teil A: Datenmodell und Leser](review-teil-a.md)
- [Teil B: Paketbau und Client-Logik](review-teil-b.md)
- [Teil C: Analyse und Anlegen](review-teil-c.md)
- [Teil D: Panel](review-teil-d.md)
- [Teil E: Server](review-teil-e.md)

Die Befundkennungen unten beziehen sich auf diese Berichte. Verwandte Befunde
werden hier nach gemeinsamer Ursache zusammengefasst, nicht erneut als
unabhaengige Fehler gezaehlt.

**Bestaetigt** bedeutet: Originalfunktion oder erzeugte Ausgabe mit konkreter
synthetischer Eingabe nachvollzogen; bei Mutationen waren die Dateisystem- und
Prozessgrenzen ersetzt. Es bedeutet NICHT, dass auf dem produktiven Server oder
einem Client geloescht, gebaut oder installiert wurde. **Plausibel** bedeutet:
Kontrollfluss gelesen, reale Laufzeitwirkung noch nicht ausgefuehrt.

C5 ist im Einzelbericht nach der vorgegebenen Schwereskala als kritisch
eingeordnet: Der seltene Parallelitaetsfall kann auch product.toml eines anderen
Aufrufs loeschen. Bei B10 bleibt dagegen bewusst die Grenze bestehen:
CommandLineToArgvW beweist nicht die Argumentauswertung jedes Herstellers.

Bei der Erstpruefung wurden ausschliesslich die angeforderten Reviewdateien
bearbeitet. Anschliessend wurde auf ausdruecklichen Auftrag eine erste
Korrekturtranche in Code und Tests umgesetzt; Produktdateien blieben unberuehrt.
Die folgenden Gesamtvorschlaege sind nicht vollstaendig umgesetzt; siehe Bilanz.

## Die zehn wichtigsten Aenderungspakete

### 1. TOML-Aenderungen semantisch absichern und Schreiblogik zusammenfuehren

**Prioritaet:** sofort. **Aufwand:** mittel. **Nutzen:** sehr hoch, verhindert
Verlust oder unbeabsichtigte Aenderung von Produktdaten.

**Verifizierte Grundlage:** A1/A2, A3, A5/A9 und C2/C6. Ausgefuehrt wurden
falsche Abschnittszuordnung, Aenderung eingebetteter Beispiele, ungueltige
String-Ausgabe und Zerlegung eines Aufraeumpfads mit Komma.

**Konkret aendern:**

- Den kopflosen Aenderungskern aus
  [review.py](../bin/win/review.py) eng begrenzt herausloesen und in
  [msuimport.py](../bin/win/msuimport.py) wiederverwenden. Nicht weiter zwei
  voneinander unabhaengige zeilenbasierte TOML-Schreiber pflegen.
- Vorher und nachher mit tomllib lesen: Nur die beauftragten Werte duerfen
  sich semantisch aendern. Abschnittskommentare, quotierte Schluessel,
  mehrzeilige Strings/Arrays und Escapes muessen korrekt behandelt werden.
  Nicht unterstuetzte Syntax vor jeder Aenderung erklaert ablehnen, nicht
  erraten. Bestehende Sicherungsprinzipien von set_blocks wiederverwenden.
- Stringkodierung fuer Review, Neuanlage und MSU-Vorlage vereinheitlichen;
  Ergebnis vor dem Ersetzen parsen. Zeilenenden und unveraenderten Rest erhalten.
  Auch den separaten --bump-Schreibweg in
  [opsi-build.sh](../bin/build/opsi-build.sh) in diesen Schutz einbeziehen.
- cleanup.paths im Editor zeilenweise statt kommasepariert bearbeiten.
  Das gespeicherte TOML-Listenformat bleibt unveraendert.

**Abnahme:** Die Eingaben aus A1/A2/C2 muessen entweder nur den Zielwert aendern
oder das Original bytegleich erhalten und einen Fehler melden. Ein vorhandener
Pfad mit Komma bleibt nach Ergaenzung ein einzelner Listenwert.

### 2. Destruktive Aktionen nur nach Identitaets-, Besitz- und Ergebnispruefung

**Prioritaet:** sofort. **Aufwand:** mittel. **Nutzen:** sehr hoch, verhindert
Loeschen falscher Quellen und falsch positive Loeschmeldungen.

**Verifizierte Grundlage:** E1, E4/E5/E6/E10 und C5. Der echte Runner akzeptierte
eine herausfuehrende Cleanup-ID; der aufzeichnende Server wurde aufgerufen.
Unbekanntes Client-JSON ergab null Clients, ein simulierter PermissionError
ergab Exitcode 0, und die Neuanlage forderte nach fremdem mkdir-Erfolg Cleanup an.

**Konkret aendern:**

- Produkt-ID an CLI-/Runner-Eingang und vor destruktiven Serverpfaden pruefen.
  Dieselbe Grammatik wie bei der Neuanlage nutzen, einschliesslich innerem
  Punkt/Unterstrich; Pfadtrenner und fuehrende Punkt-/Bindestrichformen abweisen.
  Normalisiertes Cleanup-Ziel muss strikt unter dem vorgesehenen Buildpfad liegen.
- Alle Remote-Argumente mit shlex.quote bilden; vorhandene Muster von
  server_command und _product_remove_call wiederverwenden. Manuelles
  Anfuehrungszeichen-Escaping und unquotiertes cd/cat entfernen.
- In [product-remove.py](../bin/build/product-remove.py) ausschliesslich eine
  gueltige Clientliste als belastbare Abfrage akzeptieren. Fehlerobjekte und
  unbekannte Formen blockieren ohne ausdrueckliches --force.
- Entfernen und Cleanup muessen Teilfehler strukturiert zurueckmelden.
  Abschliessendes true und ignorierte SSH-Codes beseitigen; bereits entfernte
  Pfade bei Wiederholung erlauben, verbliebene benennen.
- In [newproduct.py](../bin/win/newproduct.py) die Produktwurzel exklusiv
  reservieren und nur selbst angelegte Verzeichnisse im Fehlerfall entfernen.

**Abnahme:** Keine ungueltige ID erreicht SSH. Ein zweiter Anlegeversuch loescht
niemals das Produkt des ersten. Unbekanntes JSON und Loeschfehler liefern keinen
Erfolg; eine Wiederholung entfernt nur die noch vorhandenen eigenen Ziele.

### 3. Client-Erfolg und Neustartfortsetzung als nachweisbare Zustaende behandeln

**Prioritaet:** sehr hoch, Freigabe erst nach Integrationstest.
**Aufwand:** gross einschliesslich Testumgebung.
**Nutzen:** sehr hoch, vermeidet vermeintlich installierte oder dauerhaft
festhaengende Produkte.

**Grundlage:** B1 bis B6 und B12. Diese Clientbefunde sind **plausibel, nicht
als reale Installation verifiziert**. Belegt ist der gelesene Skriptfluss:
Versionsabweichung nur Warnung, awaiting-reboot ohne Wiederholungswechsel,
Ersttrefferwahl und unbedingtes Uninstall-Cleanup.

**Konkret aendern:**

- Erfolg erst nach dem fuer das Produkt festgelegten Zielnachweis.
  Alte/fehlende Version und lediglich existierende alte Payload-Datei reichen
  nicht. Kopierergebnis und Zusatz-Payload nach der Kopierphase pruefen.
- awaiting-reboot an gespeicherte Paket-/Zielidentitaet binden; offenen Neustart,
  endgueltig fehlgeschlagene Nachpruefung und erlaubte Wiederholung unterscheiden.
  Suppress darf keinen Neustart erzwingen, aber auch keinen ungeprueften
  Erfolgsabschluss liefern.
- Cleanup nur nach erfolgreich erreichtem Deinstallationszustand ausfuehren.
- Bei mehrdeutiger Registry-/Befehls-/Treibererkennung abbrechen und Kandidaten
  nennen. ProductCode in beiden Registry-Sichten untersuchen.

**Abnahme:** Isolierter Offline-Windows-x64-Client, opsi-script als
32-Bit-Prozess: Installer liefert 0 ohne Versionswechsel; alte Payload liegt
trotz Kopierfehler; Reboot ist unterdrueckt; Nachpruefung scheitert; neuer
Paketstand folgt auf alten Stagingmarker; Uninstall scheitert. In keinem Fall
darf ungepruefter Erfolg entstehen oder fremder Altbestand bereinigt werden.
Nach erfolgreicher Nachpruefung muss weiterhin done erreicht werden.

### 4. MSU, Build und abgeholte Pakete erst nach vollstaendiger Vorbereitung ersetzen

**Prioritaet:** hoch. **Aufwand:** mittel.
**Nutzen:** sehr hoch, bisherige brauchbare Staende bleiben bei Fehlern erhalten.

**Verifizierte Grundlage:** C1/C3, B7 und E8/E9: gleicher Dateiumfang verhindert
notwendiges Kopieren; alte MSU beziehungsweise alter Build wird vorzeitig
entfernt; Paketabruf oeffnet das Endziel vor dem Fehler mit wb; eine Pruefsumme
allein gilt im Runner als abgeholtes Paket.

**Konkret aendern:**

- MSU-Dateien aus anderer Quelle immer vollstaendig temporaer uebernehmen,
  statt Pfadverschiedenheit durch einen Groessenvergleich zu uebergehen.
  Erst danach neue Metadaten und den neuen Dateisatz freigeben.
- Den Generator in eine reine Pruef-/Vorbereitungsphase und bestehende
  Ausgabeschritte teilen. Keine rmtree-Aktion vor vollstaendiger Eingabepruefung;
  neue Ausgabe neben dem letzten guten Build vorbereiten.
- Empfang in [transport.py](../bin/win/transport.py) in eigenen Zwischenbestand
  schreiben. Erst nach vollstaendigem Tar, erfolgreichem SSH-Ende und vorhandenem
  .opsi den lokalen Endbestand ersetzen. Begleitdateien am selben Basisnamen
  zuordnen; eine alleinige .md5-Datei ist kein Paket.
- Commit-Reihenfolge und Wiederanlauf fuer Mehrdatei-Aenderungen festlegen.
  Einzelne os.replace-Aufrufe ergeben noch keine atomare Gesamttransaktion:
  alte Dateien bis zur Freigabe erhalten, Teilcommit erkennbar halten und
  gezielt zuruecksetzen beziehungsweise sicher wiederholen.

**Abnahme:** Kopier-, Validierungs-, Schreib- und SSH-Endfehler jeweils
einschleusen. Alter konsistenter Bestand bleibt verwendbar; nach Wiederholung
existiert genau der neue Stand. Gleich grosse unterschiedliche MSUs werden
tatsaechlich ersetzt. Keine neue Installer-SHA256-Pruefung erforderlich.

### 5. Transferregeln angleichen und nur vollstaendige Produktquellen synchronisieren

**Prioritaet:** hoch. **Aufwand:** mittel.
**Nutzen:** sehr hoch, verhindert Geheimnisuebertragung und gemischte Buildquellen.

**Verifizierte Grundlage:** E2/E3. Die rsync-Argumentliste enthaelt keinen
Konfigurationsausschluss. Archivfilter und vorhandene Tests belegen neue
Metadaten anderer Produkte ohne deren Installer. Tar-Ueberlagerung entfernt
entfallene Quelldateien und Werkzeuge nicht.

**Konkret aendern:**

- Mindestens /bin/win/config.toml in rsync ausschliessen; beide Wege gegen
  dieselbe Transfermatrix testen. ROOT_EXCLUDES weiter nur an der Wurzel
  anwenden, damit bin/build enthalten bleibt.
- Ausgewaehlte Quellen vollstaendig vorbereiten und austauschen. Andere Produkte
  entweder ganz unberuehrt lassen oder ebenfalls vollstaendig uebertragen;
  nicht nur deren product.toml/probe.json erneuern.
- Entfernte Dateien nur innerhalb nachweislich verwalteter Quellen und alter
  Werkzeugmanifestpfade bereinigen. Build, dist, Depot und andere Serverdaten
  nicht in eine pauschale Loeschspiegelung aufnehmen.
- Fuer paralleles Einspielen einen individuellen temporaeren Ordner statt
  /tmp/<paketname> verwenden. Derselbe Produktbestand darf waehrend seines
  Austauschs nicht gleichzeitig gebaut/entfernt werden; Synchronisierung dieses
  Bereichs bewusst eng halten.

**Abnahme:** Fake-Geheimkonfiguration wird von beiden Wegen ausgelassen,
bin/build bleibt enthalten, lokal entfallene MSU bleibt nicht im verwalteten
Serverquellstand, andere Produkte bleiben konsistent. Der Parallelfall E11 ist
noch nur gelesen und benoetigt zusaetzlich einen isolierten Prozessversuch.

**Betriebshinweis:** Ein kuenftiger Ausschluss loescht keine eventuell schon
uebertragene Serverkopie der echten Konfiguration. Ob eine solche Kopie existiert,
ist hier unbekannt; nicht ohne gezielte Freigabe nachsehen oder entfernen.

### 6. Gemeinsame Vorpruefung statt unterschiedlicher Regeln in Review, CLI und Bau

**Prioritaet:** hoch. **Aufwand:** mittel.
**Nutzen:** hoch, fruehere klare Fehler statt spaeter Widersprueche.

**Verifizierte Grundlage:** A4/A6/A7/A8, B8/B9/B11/B13 und C4/C9 sind mit
synthetischen Originalfunktionen nachvollzogen. C8 ist nur gelesen.

**Konkret aendern:**

- Endgueltige Produktversion gegen ^[a-zA-Z0-9.]{1,32}$ und Paketversion gegen
  ^[a-zA-Z0-9.]{1,16}$ pruefen, bevor etwas geloescht/ausgegeben wird.
  Boolesche Felder streng als bool pruefen; "false" ist kein true.
- Wirksamen Erkennungsmodus, KB-Normalisierung und Versionsquelle ueber die
  vorhandene Typtabelle gemeinsam bestimmen. MSU-CLI und Dialog muessen
  dieselben Ziel-/Build-/KB-Werte pruefen und schreiben. Erkennungswechsel
  vollstaendig abbilden; bei unbekannten mehreren Zielen Auswahl verlangen,
  nicht Dateigroesse oder Reihenfolge als Beweis benutzen.
- Installerpfade nicht nur beim Bauen still trimmen. Einheitlich akzeptieren
  oder erklaert ablehnen; Payload-Quellen vor dem Durchlaufen auf den
  tatsaechlich paketierten Produktbereich begrenzen.
- Abhaengigkeitsgraph nach effektiven before-/after-Kanten und Aktionen bilden.
  LF/Steuerzeichen in einzeiligen opsi-Literalen feldbezogen ablehnen.

**Abnahme:** Dieselbe Konfiguration erhaelt in Review, Status und Generator
dieselbe fachliche Bewertung. Laengen 32/33 und 16/17, Bindestrich/Unterstrich,
string-bool, KB-only-Update, Erkennungswechsel und zwei gleichgerichtete
before/after-Abhaengigkeiten explizit pruefen.

**Grenze:** B10 nicht durch einen universellen Windows-Escape-Helfer
vermeintlich erledigen. Problematische Propertykombinationen vorerst erklaert
ablehnen oder den konkreten Herstellerparser isoliert nachweisen.

### 7. Einen Auftragsbesitzer und fehlertolerante Tk-Nachrichtenverarbeitung verwenden

**Prioritaet:** hoch. **Aufwand:** mittel.
**Nutzen:** hoch, verhindert dauerhaft blockierte oder waehrend der Arbeit
faelschlich freigegebene Oberflaeche.

**Grundlage:** D1 durch isolierte Originalfunktion bestaetigt; D2/D8 aus
Menue-/Callback-/Threadfluss gelesen.

**Konkret aendern:**

- Alle schreibenden Menues und ihre Einstiegspunkte gegen denselben aktiven
  Auftrag sperren. busy/done an einen einfachen Auftragstoken binden, damit
  ein anderer Dialog keine fremde Sperre aufhebt.
- drain auch nach einer fehlerhaften Nachricht erneut einplanen, solange das
  Fenster lebt. Dialogereignisse im Fehlerfall freigeben und fehlgeschlagene
  Rueckrufe mit Traceback ueber report_callback_exception sichtbar protokollieren.
  Nicht einfach weitermachen, ohne den betroffenen Auftrag als fehlerhaft zu melden.
- Synchrone Netzarbeit des Pruefadressdialogs auf das bereits vorhandene
  Hintergrund-/Queue-Muster umstellen. Feldwerte und Widgets bleiben im
  Hauptthread; Ergebnisse geschlossener Dialoge werden nicht mehr angewandt.

**Abnahme:** Werfender Dialog beendet nicht den Poller; Folgemeldungen und
Auftragsende werden verarbeitet. Fremdes done gibt keinen Auftrag frei.
Simulierte langsame Abfrage blockiert keine Tk-Ereignisse; kein Netz dafuer noetig.

### 8. Konfiguriertes no_proxy requestbezogen umsetzen

**Prioritaet:** hoch. **Aufwand:** klein.
**Nutzen:** hoch in Proxyumgebungen, behebt eine konkret nachgewiesene Fehlleitung.

**Verifizierte Grundlage:** D9: Der echte HTTPS-ProxyHandler aenderte den
Request trotz konfigurierter Ausnahme auf den Proxyhost, ohne eine Verbindung
aufzubauen. Ein "no"-Eintrag in dessen Mapping reicht nicht.

**Konkret aendern:** In [ofwhttp.py](../bin/win/ofwhttp.py) konfigurierte
Ausnahmen mit der bestehenden urllib-Ausnahmesemantik je Anfrage auswerten.
System-/Umgebungsausnahmen erhalten. Keine zeitweise globale Aenderung von
os.environ in einem mehrfaedigen Prozess.

**Abnahme:** Ausgenommener Host bleibt direkt, anderer Host geht ueber den
Proxy; HTTP/HTTPS und parallele unterschiedliche Konfigurationen abdecken.
Tests pruefen Handler-/Requestverhalten mit blockiertem Socket, ohne Netzwerk.

### 9. Status und Protokollierung duerfen unbekannte oder teilweise Ergebnisse nicht beschoenigen

**Prioritaet:** nach den Schutzkorrekturen. **Aufwand:** mittel.
**Nutzen:** hoch fuer Bedienung und Diagnose.

**Verifizierte Grundlage:** D3 bis D7 sowie E7/E12.

**Konkret aendern:**

- Erreichte Phasen und moegliche Serveraenderung unabhaengig vom Gesamterfolg
  erfassen. Nach gebaut/Einspielen fehlgeschlagen den Stand neu abfragen oder
  explizit veraltet markieren. Lokale Teilerfolge und unbearbeitete Produkte
  beim Abbruch getrennt ausgeben.
- Herstellerstatus aktuell, veraltet und unbekannt getrennt zaehlen.
  Probe-Aktualitaet und Pflichtversionen wie beim Bau bewerten.
- In [depot-list.py](../bin/build/depot-list.py) nur das konfigurierte Depot
  einmal nach Zeitstempeln fragen. Fehler dieses optionalen Zusatzes sichtbar
  melden, ohne gueltige CLI-Versionen zu verlieren. Erfolgreich [] bleibt Erfolg.
- Tabellenvergleich und -sortierung innerhalb desselben fachlichen Kontexts
  angleichen. Die beabsichtigte Praezisionstoleranz des Herstellervergleichs
  nicht blind auf Paket-/Clientvergleiche uebertragen; keine allgemeine SemVer
  fuer beliebige Herstellerversionen erfinden.
- Bei Protokollausfall einmal sichtbar Ziel und Abhilfe melden, ohne rekursiv
  in dasselbe defekte Log zu schreiben. Dateinamen exklusiv oder von Anfang an
  pro Prozess eindeutig anlegen.

**Abnahme:** Timeout ist nicht aktuell; leeres Depot ist kein Layoutfehler;
fehlender Standarddepotpfad stoert ein anderes gueltiges Depot nicht.
PermissionError bei Logs erzeugt genau eine sichtbare Warnung.
Vergleichsmatrix aus D und zugehoerige Sortierung stimmen pro Kontext ueberein.
Ein echter Mehrprozess-Logversuch steht noch aus.

### 10. Regressionstests an echten Grenzen ausrichten und Dokumentation nachziehen

**Prioritaet:** zusammen mit jedem vorstehenden Fix, nicht erst danach.
**Aufwand:** mittel; Clientintegration separat gross.
**Nutzen:** hoch, verhindert gruene Tests fuer falsche oder unbenutzte Pfade.

**Verifizierte Grundlage:** VersionCleanUpTest erwartet den ungueltigen
Bindestrich, VersionCommandTest prueft eine eigene Regex, TwoStageTest
Variablentext. ServerSyncTest erwartet die fehlerhafte Entscheidung bei leerem
ok. read_control ist getestet, wird produktiv aber nicht aufgerufen.
CleanUpTest verwendet feste Daten gegen die echte Uhr.

**Konkret aendern:**

- Tests gegen Originalfunktionen, ausgegebene Konfiguration und strukturierten
  Auftragszustand richten. Prozess-/Dateisystemgrenzen duerfen Attrappen sein;
  die gerade zu beweisende Parser-/Entscheidungslogik darf nicht ersetzt werden.
- Reine Planungslogik aus generate.build und reine Zusammenfassungslogik aus
  Tk-Rueckrufen eng begrenzt herausloesen. Kein Komplettumbau von generate/review,
  keine neue Testabhaengigkeit.
- Uhr und Umgebung in Tests festsetzen, globale Ersetzungen garantiert
  zurueckstellen. Keine echten Netzwerk- oder Panelstarts fuer Unit-Tests.
- Unerreichbaren produktiven Dateisystem-Fallback und dessen Tests entweder
  bewusst wieder anschliessen oder entfernen; der klare CLI-Weg mit korrekter
  Fehlermeldung ist die kleinere Loesung.
- Belegte Dokumentationsabweichungen korrigieren: Zusage unveraenderten Rests
  beim TOML-Schreiben in README, Neustartfortsetzung in
  [windows-updates.md](windows-updates.md) gegen
  [dell-bios.md](dell-bios.md), Dienstunabhaengigkeit im Kopf von depot-list
  und Vollstaendigkeit des Fehlerlogs im pyw-Starter.
  Nach Verhaltensaenderungen auch betroffene Referenztexte in howto/docs anpassen.

**Abnahme:** Jeder Fix erhaelt zuerst einen am Altstand fehlschlagenden Test.
Tests fuer Neustart/installed-Status werden ausdruecklich als Integrationstests
ausgewiesen, nicht durch Python-Nachbauten der opsi-Laufzeit ersetzt.

## Ergebnis aller acht Verdachtsfaelle

| Nr. | Ergebnis | Verifizierter Stand und Grenze |
|---|---|---|
| F1 rsync uebertraegt config.toml | besteht noch | E2: Argumentliste hat keinen Ausschluss; keine Geheimdatei gelesen |
| F2 awaiting-reboot bleibt dauerhaft | besteht noch im Fehlerpfad; Erfolgspfad behoben | B5: fehlender Wiederholungswechsel und Zielbindung; normaler Erfolg schreibt done und vollen Marker; reale Clientfolge nur gelesen |
| F3 sanitize_version erlaubt -/_ und keine Grenze | besteht noch | B8: Originalfunktionen akzeptieren diese Zeichen und ueberlange Werte; Paketversion ebenfalls ungeprueft |
| F4 konfiguriertes no_proxy wirkungslos | besteht noch | D9: echter Handler, Requestmutation ohne Netzwerk |
| F5 zwei Menues nicht gesperrt | besteht noch | D2: beide Adressdialoge fehlen in Sperrliste und haben keinen entsprechenden Einstiegsschutz |
| F6 Tk-Ausnahmen unter pythonw unsichtbar | besteht noch | D1: kein Callback-Hook, Tk schreibt auf stderr, drain kann ausfallen; echter pythonw-Fensterlauf nicht ausgefuehrt |
| F7 depot-list mit totem Code/falscher Meldung | besteht noch | E12: erfolgreicher Leerstand wird Layoutfehler; read_control kein produktiver Aufrufer; redundanter mtime-Zweig nicht pauschal unerreichbar |
| F8 Build-Loeschung vor Validierung | besteht noch | B7: Original-build fordert Loeschung vor nachfolgendem Validierungsfehler an; Shell paketiert danach nicht weiter |

Keiner der acht Punkte konnte insgesamt als "war nie ein Fehler" verworfen
werden. F2 ist bewusst keine pauschale Aussage, dass jeder gestaffelte Auftrag
haengen bleibt: Der normale Erfolgsweg ist bereits korrigiert.

## Geprueft und in Ordnung

- Ausgewaehlte vorhandene Tests: B 78, C 104, D 111, E 54 erfolgreich.
  Diese Auswahlen koennen sich ueberschneiden und sind keine Anzahl einmaliger
  Tests der Gesamtsuite. Generator-Selbsttest: Exitcode 0, alle 12 Typen.
- Runner-Reihenfolge lokal -> Sync -> Server; Folgephasen filtern normalerweise
  fehlgeschlagene Produkte aus.
- Generatorfehler fuehrt im Shellskript nicht zur Paketierung des Halbbaus;
  Paketbau-/Paketmanagerfehler werden ausgewertet.
- Archivweg und Werkzeugmanifest schliessen die lokale Geheimkonfiguration
  aus; ROOT_EXCLUDES entfernt bin/build nicht.
- Erfolgreiche Staging-Nachpruefung schreibt done und vollstaendigen Marker.
  Das ist ein gelesener Erfolgspfad, kein ausgefuehrter Clientnachweis.
- Die Schutzgrenzen des Auftrags wurden eingehalten: kein Panel-/sync-Start,
  keine maintenance-Ausfuehrung, keine SSH-/Netzanfrage, kein Lesen der echten
  Geheimkonfiguration und keine Code-/Produktkorrektur.

## Nicht geprueft

- Produktive Server-, WSL-/rsync-, Paketmanager- und Rechtezustaende:
  ausdruecklich ausgeschlossen. E11 und Mehrprozess-Logverhalten nicht
  durch echte gleichzeitige Prozesse vermessen.
- Echte Installer, opsi-Skriptparser, installed-/Reboot-Status und
  System32-Umleitung aus dem 32-Bit-Prozess: kein isolierter Clientlauf.
  Clientvorschlaege daher erst nach den genannten Integrationsfaellen freigeben.
- Universelle Herstellerargumentauswertung und alphabetische Versionsordnung:
  weder aus Windows-Parserprobe noch aus Beispieldaten allgemein ableitbar.
- Vollstaendiger unittest-discover-Lauf und vollstaendiger Abgleich von README,
  howto-Referenz und docs aus Teil H: nicht durchgefuehrt. Einzelne Abweichungen
  sind belegt, aber diese Liste behauptet keine Vollstaendigkeit.
  GUI-Tests erzeugen teilweise bereits beim Import Tk; andere Tests verwenden
  lokale HTTP-Server. Die gezielten Auswahlen vermeiden diese Nebenwirkungen.
- Keine Laufzeitmessung zum Panelstart oder Listenaufbau. Weniger wiederholtes
  TOML-Lesen ist ein moeglicher spaeterer Schritt, kein bewiesener Engpass.

## Fehlende Tests - die zehn wichtigsten ueber A bis E

1. test_toml_update_preserves_unrelated_semantics_and_format:
   Kommentare, quotierte Schluessel und mehrzeilige Werte duerfen fremde
   Produktangaben weder aendern noch die Datei unlesbar machen.
2. test_cleanup_paths_roundtrip_preserves_commas:
   Ein realer Aufraeumpfad mit Komma bleibt beim Bearbeiten ein einzelner Pfad.
3. test_concurrent_create_never_removes_other_product:
   Der verlierende Anlegeversuch darf kein bereits fremd angelegtes Produkt entfernen.
4. test_msu_import_commits_complete_source_or_keeps_previous:
   Gleich grosse neue Dateien und anschliessende Kopierfehler duerfen keinen
   Mischstand aus alten Dateien und neuen Metadaten hinterlassen.
5. test_invalid_build_input_preserves_previous_build:
   Auch ein spaeter gefundener Konfigurationsfehler muss den letzten guten Build erhalten.
6. test_client_success_requires_current_target_evidence:
   Auf einem isolierten Client muessen Altversion und alte Payload trotz
   scheinbar erfolgreichem Installer/Kopieren als fehlender Zielnachweis enden.
7. test_reboot_stage_recovers_from_failed_verification:
   Unterdrueckter Neustart und endgueltig gescheiterte Nachpruefung duerfen
   weder ungeprueften Erfolg noch eine endlose Wiederholungssperre erzeugen.
8. test_server_actions_validate_ids_and_client_response:
   Unzulaessige IDs und unbekannte Clientantworten muessen vor destruktiven
   Aktionen abbrechen, waehrend gueltige innere Punkte/Unterstriche erlaubt bleiben.
9. test_sync_filters_and_selected_sources_match_across_backends:
   Beide Transferwege muessen Geheimkonfiguration auslassen und vollstaendige,
   konsistente Produktquellen erhalten.
10. test_gui_callback_failure_preserves_polling_and_job_ownership:
    Eine Ausnahme darf weder die Queue stoppen noch den falschen Auftrag freigeben.

## Umsetzungsbilanz der ersten Tranche

Vereinbarter Umfang: wichtigste bestaetigte Fehler in A bis E korrigieren;
Clientlogik erst nach isolierter Laufzeitpruefung aendern.

| Teil | Umgesetzt und lokal nachgeprueft | Wichtige verbleibende Grenzen |
|---|---|---|
| A | TOML-Wertgrenzen, kommentierte Abschnitte/quotierte Schluessel, semantische Gesamtpruefung, atomarer Austausch, Kommapfade, Steuerzeichen und Zeilenenden | Weitere Modell-/Statusabweichungen und andere Schreibwege; nicht jede gueltige TOML-Schreibweise editierbar |
| B | Alter Build bei Fehler erhalten, Commit-/Rollbackschutz, Versionszeichen und 32/16-Laengengrenzen | Client-/Neustartlogik unveraendert; weitere Generatorbefunde offen |
| C | Vollstaendig vorbereitete MSU-Uebernahme, echte Ersetzung gleich grosser Dateien, gemeinsamer TOML-Schreibweg, Erkennungswechsel, kein fremdes Anlege-Cleanup | Vorlagenkodierung nicht vollstaendig; CLI-KB, Zielauswahl und Mehrprozesssperren offen |
| D | Callbackprotokollierung/Pollerscheduling, Adressmenues und Busyguards, requestbezogenes no_proxy | Keine reale Tk-Bedienung; Auftragsbesitz, synchrone Suche und weitere Status-/Logbefunde offen |
| E | IDs/Quotierung, Geheimkonfiguration aus rsync, strikte Clientsperre, Loeschfehler, Depotzustand, vorbereiteter Paketabruf und Fehlerweitergabe | Archiv-Sync noch kein konsistenter Spiegel, paralleles Einspielen nicht korrigiert, kein Serverlauf |

**Messbare Endpruefung:** 478 ausgewaehlte bestehende/neue Tests erfolgreich,
Python 3.14, ohne Bytecode-Ausgabe. Im gemeinsamen Testprozess waren
Netzwerkverbindungen und Zugriff auf die echte Geheimkonfiguration gesperrt.
Generator-Selbsttest erneut Exitcode 0, alle zwoelf Typen.
Die zuerst hinzugefuegten Kernregressionen je Teil wurden vor der Korrektur
ausgefuehrt und scheiterten; nachher sind sie gruen. Zusaetzliche Fehlerfaelle
pruefen insbesondere Austausch und gescheiterte Wiederherstellung.

Auch eine Wiederherstellungsstoerung darf keine automatische Loeschung der
einzigen alten Kopie ausloesen. Sicherungen liegen deshalb ausserhalb des
automatisch aufgeraeumten Arbeitsverzeichnisses; eine Fehlermeldung nennt den
Wiederherstellungspfad. Bei dieser Meldung vor einem erneuten Versuch den
alten Stand wiederherstellen. Stromausfall-Dauerhaftigkeit ist nicht gemessen.

**Aktualisierter Stand der Verdachtsfaelle:** F1/F3/F4/F6/F8 im genannten
lokalen Pruefumfang korrigiert. F5: konkrete Menuesperren/Startguards korrigiert,
umfassender Auftragsbesitz noch offen. F7: falsche Meldung/Zeitstempelabfrage
korrigiert, unbenutzter Dateisystemleser noch vorhanden. F2 unveraendert bis zum
Clienttest. Die urspruengliche Tabelle bleibt als Erstbefund nachvollziehbar.

Eine Aussage aus E5 wurde bei der Umsetzung enger gefasst: Der echte
SSH-Wrapper wertet Fehler bereits aus; der alte Stub mit blosser Rueckgabe
eines Fehlercodes bewies keinen zusaetzlichen Transportfehler. Bestaetigt und
behoben ist das Abschneiden des Shellfehlers durch true.

Dies ist keine Freigabe fuer produktive Server oder Clients und kein
vollstaendiger unittest-discover-/Dokumentationsabgleich. Keine Panels,
maintenance-Werkzeuge oder sync.ps1 gestartet, kein SSH/Netz und keine
vertrauliche Konfiguration gelesen. Keine neuen Abhaengigkeiten, keine
Produktformatumstellung, kein Commit.

## Zweite Tranche: Auftragsbesitz, Vorpruefung und Teilzustaende

Umfang nach Nutzerauswahl: Auftragsbesitz im Panel, gemeinsame fachliche
Vorpruefung und korrekte Teil-/Unbekanntzustaende. Die Clientskript- und
Neustartlogik bleibt unveraendert; keine produktiven Serveraktionen.

- **Auftragsbesitz:** Alle schreibenden Dialogaktionen und asynchronen
  Hauptfensterauftraege einschliesslich Start-Werkzeugabgleich erhalten eine
  Auftragskennung. Nur deren Abschluss gibt die Oberflaeche frei. Fremde,
  veraltete und kennungslose Abschlussmeldungen werden protokolliert verworfen.
  Ein Threadstartfehler gibt den Besitzer ebenfalls frei. Nach Schliessen des
  Download-Dialogs bleibt der Auftrag bis zum wirklichen Abschluss gesperrt.
- **Gemeinsame Vorpruefung:** Generator, Review, Download und Analyse verwenden
  dieselben Regeln fuer boolesche Konfigurationsfelder und Installerpfad-
  Leerzeichen. Das Review nutzt den wirksamen Erkennungsmodus des Generators
  und normalisiert KB-Nummern entsprechend. Die Uebersicht prueft Analysename
  und Groesse; erforderliche Produktversionen werden nicht aus probe.json geraten.
  Die MSU-CLI uebernimmt Erkennungs-/Versionsangaben nur aus der Zieldatei und
  unterstuetzt explizites --kb, auch bei abweichender abgeleiteter Buildnummer.
- **Teil-/Unbekanntzustaende:** Runner erfasst abgeschlossene Schritte,
  unbearbeitete Produkte und moegliche Serveraenderung unabhaengig vom Gesamterfolg.
  Die CLI liefert auch bei unbearbeiteten Produkten Exit 1. Nach Teilfehlern
  wird der Serverstand neu gelesen; nach angefordertem Abbruch wird ohne
  neue SSH-Verbindung der Cache als unbekannt markiert. Bekannte IDs bleiben
  dabei erhalten, alte Versionsvergleiche nicht. Herstellerfehler werden
  gesondert gezaehlt, die letzte bekannte Version bleibt mit Fragezeichen
  sichtbar. Eine versionierte Download-Adresse ohne erfolgreichen
  Herstellerabgleich wird nicht mehr als noch aktuell bezeichnet.

**Belege:** Bisherige Originalfunktionen zeigten verlorene lokale Erfolge,
falsche MSU-Erkennungsfehler, veraltete Analysen als aktuell, falsche
Aktualitaetsmeldung und vermischte Ziel-/Checkpoint-Metadaten. Die entsprechenden
Regressionstests scheiterten vor den Korrekturen und bestehen danach.
Neue API-/Fehlerpfadtests pruefen daneben Auftragsbesitz, Abschlussqueue,
Threadfehler und explizite Eingabeablehnung. Keine Netzverbindung oder echte
Geheimkonfiguration war fuer diese Tests erforderlich.

**Endpruefung der zweiten Tranche am 15.10.2026:**

- Windows, Python 3.14: **670 Tests erfolgreich**, ohne Ueberspringen.
  Darunter zehn isolierte Tk-Download-Dialogtests und 14 Tk-Tabellentests,
  einschliesslich der sichtbaren Unbekanntzustaende. Kein Panelstart.
- WSL Ubuntu 24.04.4, Python 3.12.3: **649 Testfaelle, 644 erfolgreich,
  fuenf uebersprungen** (PowerShell/cmd.exe fehlen dort). Die drei
  Bash-Buildtests liefen in Wegwerf-Repositories erfolgreich.
- Auf beiden Systemen Generator-Selbsttest **12/12 Typen**, Exit 0.
  Zusaetzlich Python-Syntaxpruefung der betroffenen Module und unter WSL
  Bash-Syntaxpruefung. Es wurden gezielte Auswahlen, nicht die gesamte
  unittest-discover-Suite ausgefuehrt.
- **24 neue Regressionstests**, zusaetzlich angepasste bestehende
  Dialog-/Tabellenfixtures. Netzwerkverbindungen und Lesen der echten
  lokalen Geheimkonfiguration waren im Testprozess gesperrt. In dieser
  Tranche keine SSH-Verbindung, keine neuen Abhaengigkeiten und keine
  Produktdateien bearbeitet.

**Verbleibend:** Abhaengigkeitsrichtung, Payload-Grenzen und weitere
Generator-/Modellregeln sind damit nicht umfassend vereinheitlicht. D6/D7/D8
(Sortierung, Logfehler, synchrone Pruefadresssuche), C6/C7/C8, konsistenter
Archiv-Sync, Mehrprozesssperren und paralleles Einspielen bleiben offen.
Ein isolierter opsi-Clienttest und eine vollstaendige Panelbedienung bleiben
noetig. Dies ist keine Freigabe fuer produktive Installationen.

## Review-Fortsetzung: offene Transfer-, Log- und Dialogbefunde

Stand: 16.10.2026, Ausgangscommit `9dd9097`, Branch `code-review`.
Nach Nutzerauswahl wurden offene Befunde weiter verifiziert und dokumentiert,
**noch keine Anwendungscode- oder Testaenderungen im Repository vorgenommen**.
Die folgenden Punkte ersetzen fuer E3/D7/D8 die bisherige Belegstaerke und
praezisieren die Vorschlaege; sie sind keine dritte Korrekturtranche.

### E3 [hoch]: inkonsistenter Archivbestand bestaetigt

Originalfunktionen aus [transport.py](../bin/win/transport.py) wurden gegen
synthetische Quell- und Zielverzeichnisse ausgefuehrt. Nur die SSH-/Runnergrenze
wurde ersetzt; das erzeugte Archiv wurde mit Windows-tar wirklich ausgepackt.
Der erzeugte Remotebefehl endet weiterhin mit `tar xzf -`, ohne
Bestandsabgleich.

| Fall | Beobachtetes Ergebnis nach erfolgreichem Funktionsabschluss |
|---|---|
| Ausgewaehltes Produkt enthaelt nur noch `new.msu`, Ziel enthaelt `old.msu` | Im Ziel liegen anschliessend **beide** Dateien. |
| Nicht ausgewaehltes Produkt wechselt von `old.msu` auf `new.msu` | Seine neue product.toml wird uebertragen, die neue MSU nicht; die alte MSU bleibt. |
| Ein Werkzeug ist lokal entfallen | Es bleibt im Ziel, obwohl der neue Werkzeugmerkzettel vollstaendigen Gleichstand meldet. |

Damit ist nicht nur die Archivauswahl, sondern auch das lokale
Auspackergebnis nachgewiesen. Der [Generator](../bin/build/generate.py)
kopiert bei `copy_source_dir` weiterhin alle unmittelbaren Dateien des
Installerordners; diese Folgewirkung wurde gelesen, kein Paket gebaut.
Ein echter Remote-/rsync-Lauf wurde nicht ausgefuehrt.

**Praezisierter Aenderungsvorschlag zu Paket 4/8:**

- Den Umfang eines Archivauftrags ausdruecklich festlegen: ausgewahlte
  Produktquellen zusammenhaengend aktualisieren, nicht ausgewaehlte Quellen
  einschliesslich Metadaten unangetastet lassen. Ein Vollabgleich muss auch
  lokal entfallene Produkte behandeln; dessen Loeschpolitik vor Umsetzung
  gesondert festlegen.
- Neue Produktquellen zunaechst getrennt vollstaendig vorbereiten und pruefen;
  erst danach den verwalteten Zielbestand austauschen. Kein pauschales
  Loeschen der Repositorywurzel. Build-/Depot-/Logbestand und lokale
  Geheimkonfiguration bleiben ausserhalb des Loeschumfangs.
- Entfallene Werkzeuge nur anhand eines validierten bisherigen
  Besitznachweises entfernen. Bei fehlendem/ungueltigem Merkzettel ist die
  Behandlung vorhandener unbekannter Dateien eine ausdrueckliche Entscheidung,
  kein Anlass zum rekursiven Entfernen ganzer Werkzeugordner.
- Den neuen Merkzettel erst nach erfolgreichem Bestandscommit veroeffentlichen.
  "Letzter Archiveintrag" allein beweist keinen Spiegel und keine vollstaendige
  Transaktion. Bei Austausch-/Rollbackfehlern Fehler melden und die letzte
  brauchbare Sicherung erhalten.

**Abnahme:** Nach erfolgreichem Teilabgleich enthaelt das ausgewaehlte Produkt
genau seinen neuen verwalteten Quellbestand; ein nicht ausgewaehltes Produkt
bleibt bytegleich. Ein entferntes, nachweislich verwaltetes Werkzeug fehlt
anschliessend tatsaechlich. Fehler beim Entpacken oder Commit duerfen keinen
neuen Gleichstandsmerkzettel fuer einen Mischstand erzeugen. Neben den
Erfolgsfaellen auch unbekannte Zieldateien und Wiederherstellungsfehler testen.

### D7 [mittel]: Logausfall genauer abgegrenzt, Mehrprozesskollision bestaetigt

Der historische Satz, die GUI ignoriere ein fehlgeschlagenes Oeffnen generell,
ist zu weit gefasst: Das
[Hauptfenster](../bin/win/opsi_panel.py) zeigt bereits eine Warnung, wenn
`logfile.session()` nach dem Start `None` ist. Das wurde am Aufrufer gelesen;
das Panel wurde nicht gestartet. Pylance-Referenzen bestaetigen die beiden
open_session-Aufrufe in run_gui und main.

Weiterhin durch Originalfunktionen reproduziert:

- Ein spaeterer `flush()`-Fehler wird von
  [Session.write](../bin/win/logfile.py) verschluckt. Es gibt weder eine
  Ausnahme noch eine Konsolenmeldung; die API bietet keinen Fehlerzustand
  fuer den Aufrufer.
- Scheitert schon das erste `flush()` der Sitzungsbeginn-Zeile, gibt
  open_session trotzdem ein Session-Objekt zurueck. Die vorhandene
  GUI-Pruefung auf `None` erkennt diesen Fall deshalb nicht.
- Der unveraendert aus dem AST isolierte CLI-Einstieg wertet ein `None` von
  open_session nicht aus und startet den Runner ohne Logwarnung. Der Runner
  war hier eine Attrappe; dies ist kein CLI-Produktauftrag.
- **Zwei echte Python-Prozesse** waehlen bei derselben vorgegebenen Sekunde
  denselben freien Namen. Eine Barriere zwischen Namenswahl und Oeffnen
  erzwingt die Konkurrenz: zwei Sitzungen, aber nur eine Logdatei. Der
  Thread-Lock schuetzt diese Prozessgrenze nicht.

Im Mehrprozessversuch blieben beide kurzen Kindprozessmeldungen lesbar.
Bewiesen ist die fehlende Sitzungstrennung, **nicht** beschaedigter Inhalt
oder Datenverlust durch verschachtelte Schreibvorgaenge. Verhalten bei langen
konkurrierenden Datensaetzen und Rotation aktiver Dateien bleibt ungeprueft.

**Praezisierter Aenderungsvorschlag zu Paket 9:**

- Erstes Oeffnen und erster Schreib-/Flushfehler muessen unterscheidbar und
  fuer GUI wie CLI sichtbar sein. Einmal pro betroffenem Sitzungslog Ziel,
  Fehler und Abhilfe melden; nicht ueber denselben defekten Dateisink erneut
  protokollieren. Die vorhandene GUI-Startwarnung erhalten, nicht verdoppeln.
- Nach einem Schreibausfall kein weiterhin gesund erscheinendes
  Session-Objekt als Nachweis erfolgreicher Protokollierung behandeln.
  Ob ein Auftrag ohne Dateiprotokoll weiterlaufen darf, vor Umsetzung festlegen.
- Dateinamen exklusiv reservieren, beispielsweise mit exklusivem Oeffnen und
  einem prozessbezogenen Suffix mit Kollisionswiederholung. Eine vorangestellte
  exists-Pruefung oder nur ein PID-Suffix ohne exklusive Anlage reicht nicht
  als Besitznachweis.

**Abnahme:** PermissionError beim Anlegen und OSError beim ersten wie spaeteren
Flush erzeugen jeweils genau eine sichtbare Meldung pro betroffenem Log.
Auch ohne stderr im GUI-Betrieb muss sie erreichbar sein. Zwei zeitgleich
startende Prozesse muessen zwei getrennte Sitzungsdateien mit jeweils nur
ihren eigenen Meldungen erhalten; bestehende Logs duerfen nicht
ueberschrieben werden. Rotationsverhalten separat gegen aktive Sitzungen pruefen.

### D8 [hoch]: Tk-Blockierung jetzt im isolierten Dialog reproduziert

Der echte [Pruefadressdialog](../bin/win/panel_checkurl.py) wurde unter Windows
mit zurueckgezogenem Tk-Hauptfenster und synthetischem Produkt geoeffnet, ohne
Import oder Start des Panels. Konfiguration und Netzantworten waren Attrappen;
alle echten Netzwerkverbindungen waren gesperrt.

Bei Evergreen-Suche, "Adresse pruefen" und dem Probelauf nach "Uebernehmen"
verzoegerte die Antwortattrappe um 80 ms. Alle drei Aufrufe liefen nachweislich
auf demselben Thread wie der Buttonaufruf; die Rueckkehr dauerte jeweils
mindestens 70 ms. Ein zuvor auf 1 ms eingeplanter Tk-Timer lief erst **nach**
der Rueckkehr. Damit ist die Blockierung nicht mehr nur aus dem Kontrollfluss
abgeleitet. Die Verzogerung ist eine kontrollierte Testeingabe, keine gemessene
Herstellerlatenz und keine allgemeine Panel-Performancemessung.

**Zusaetzlicher Teilbefund innerhalb D8:** Ist die Antwort weder JSON noch XML,
ruft url_check nach dem `finally: env.finish(owner)` nochmals fetch_version
auf. Die Originalfunktion wurde mit Klartextantwort ausgefuehrt: Beim zweiten
Abruf war kein Auftragsbesitzer mehr aktiv. Die Auftragskennung der zweiten
Tranche behebt also nicht diesen gesamten Dialogablauf. Keine neue unabhaengige
Fehlernummer und kein Nachweis eines tatsaechlich konkurrierenden GUI-Auftrags.

GitHub-/Chocolatey-Suche, Evergreen-Manifestauswahl und field_choose enthalten
ebenfalls synchrone Abrufe; diese weiteren Wege wurden gelesen, nicht einzeln
mit der Timerprobe ausgefuehrt.

**Praezisierter Aenderungsvorschlag zu Paket 7:**

- Vorhandenes Hintergrund-/Queue-Muster des Download-Dialogs wiederverwenden.
  Alle Eingaben im Tk-Thread erfassen, im Worker nur Daten/Fehler liefern und
  Widgets ausschliesslich bei der Ergebnisabholung im Tk-Thread aendern.
- Alle Abrufwege einschliesslich Klartext-Nachpruefung und Probelauf erfassen,
  nicht nur die drei Suchbuttons. Den Besitz bis zum tatsaechlichen Ende der
  gesamten jeweiligen Aktion halten.
- Doppelklicks und Aktionen aus bereits geoeffneten Dialogen abweisen.
  Geschlossene Dialoge und mittlerweile geaenderte Eingaben duerfen keine
  veralteten Ergebnisse uebernehmen. Ein Dialogschluss beendet nicht automatisch
  den noch laufenden Auftrag.
- Ein Timeout oder Worker-/Threadstartfehler muss den richtigen Besitzer
  freigeben und sichtbar werden, ohne geschlossene Widgets anzusprechen.

**Abnahme:** Bei kuenstlich verzoegerten Antworten laeuft ein Tk-Timer bereits
waehrend der laufenden Aktion; die Abrufe laufen nicht im Tk-Thread. Pro Aktion
hoechstens ein Worker, einschliesslich des Klartext-Fallbacks nur eine
Besitzfreigabe am Ende. Alle Such-/Auswahl-/Pruefwege, Dialogschluss,
Eingabeaenderung, Timeout und Threadstartfehler gezielt pruefen. Eine vollstaendige
Panelbedienung bleibt eine getrennte Integrationspruefung.

### Pruefumfang und Wiederholung

- **59 Prueffaelle erfolgreich, keine Skips**, Windows, Python 3.14.7.
  Davon 48 vorhandene Tests aus
  [test_transport_bundle.py](../tests/test_transport_bundle.py) und
  [test_logfile.py](../tests/test_logfile.py), sowie elf neue isolierte
  Belegproben ausserhalb des Repositories.
- Die elf Belegproben erwarten gezielt den beobachteten **Fehlerzustand**.
  Ihr Erfolg ist keine Fehlerkorrektur und kein Ersatz fuer spaetere
  Regressionstests mit dem gewuenschten Verhalten.
- Der wiederholbare Prueftreiber liegt im persistenten Copilot-Sitzungsordner
  `ea4f59cc-00bb-48eb-9a11-5ecbcac32389`, unter
  `files\verify_remaining_review.py`. Aufruf aus der Repositorywurzel:
  `python -B <Sitzungsordner>\files\verify_remaining_review.py`.
  Er sperrt Netzverbindungen und Lesen der echten Geheimkonfiguration.
  Kindprozesse verwenden denselben Schutz; ihre Logs und alle entpackten
  Archive liegen ausschliesslich in anschliessend entfernten Wegwerfverzeichnissen.
- Kein Serverzugriff, kein rsync-/WSL-Lauf, kein Paketbau und kein Installer.
  Kein Panel-/Starter-/sync.ps1-/maintenance-Start, keine Produktdateiaenderung,
  keine neue Abhaengigkeit und kein Commit. Der verifizierte Stand der beiden
  Korrekturtranchen bleibt unveraendert; weitere offene Befunde wurden in
  dieser Fortsetzung nicht neu geprueft.

## Lesende Serverpruefung am 16.10.2026

Auf gesonderten Auftrag wurde `192.168.201.6` ausschliesslich lesend
inventarisiert, Abschluss um 11:46 Uhr. Keine neue Korrekturtranche und keine
Schreibfreigabe. Die Aussagen ueber fehlenden Serverzugriff weiter oben
beschreiben die vorherigen jeweiligen Pruefphasen.

**Fakten, die das weitere Vorgehen bestimmen:**

1. **Zugang und Pfade bestaetigt:** Windows-SSH als adminuser funktioniert.
   Repository `/home/adminuser/opsi-framework`, Build darunter, Depot
   `/var/lib/opsi/depot` und Paketablage `/var/lib/opsi/repository` vorhanden.
   Server: Python 3.12.3, GNU tar 1.35, rsync 3.2.7; opsi-Werkzeuge vorhanden,
   nicht ausgefuehrt.
2. **Werkzeuge bereits konsistent:** Alle 44 relevanten Werkzeugdateien,
   lokales Manifest und entfernter Werkzeugmerkzettel stimmen per SHA-256
   vollstaendig ueberein. Kein nachgewiesener unbekannter/entfallener
   Werkzeugbestand, daher kein berechtigter Loesch- oder Uebertragungsanlass.
3. **Produktquellen nicht gleichgezogen:** Lokal 39, Server 33 Quellen;
   bei 27 gemeinsamen Produkten abweichende Metadaten, darunter 16 mit
   geaenderten Payload-Dateigroessen. Sechs Produkte sind nur lokal vorhanden.
   Das ist keine Aussage ueber den installierten Depot-/Clientstand.
4. **E3 nicht als momentaner Altbestand nachgewiesen:** Unter den 33 gemeinsamen
   Produkten keine zusaetzlichen oder fehlenden Payload-Dateinamen; alle
   deklarierten Installer auf dem Server vorhanden. Keine Installerinhalte
   gehasht und keine automatische Verwaistheitsbehauptung. Die Offline-Belege
   fuer den Codefehler bleiben unveraendert gueltig.
5. **auto aktuell kein verifizierter funktionierender Transferweg:**
   Die Originalerkennung waehlt rsync bei verfuegbarem WSL-rsync 3.4.1,
   obwohl die WSL-Verbindung zum Server-Port 22 mit No route to host bzw.
   Timeout scheiterte. Windows-SSH funktioniert. Die Erkennung testet keine
   Erreichbarkeit, sync_up hat keinen automatischen Archiv-Fallback.

**Naechster sinnvoller Schritt:** Zunaechst den E3-Umfang fuer Teilabgleich,
Vollabgleich und unbekannte Zieldateien festlegen. Anschliessend offline
korrigieren und erst nach eigener Schreibfreigabe mit Wegwerfdaten in einem
isolierten Serververzeichnis pruefen. Vor einem Transfer entweder die
WSL-Erreichbarkeit klaeren oder den Archivweg ausdruecklich waehlen; eine
funktionierende Windows-SSH-Anmeldung allein ist noch kein Archivtransfertest.
Keine Konfiguration auf Verdacht aendern und nicht die 27 Quellabweichungen
ungefragt durch einen Vollsync beseitigen.

Vollstaendige Ergebnisse, Vergleichsgrenzen und Nachweisdateien:
[Teil E](review-teil-e.md#lesende-serverpruefung-am-16102026).
Die echte Geheimkonfiguration blieb ungelesen. Keine Serverdateien
ausdruecklich angelegt, geaendert oder geloescht; kein Sync, Build oder
Paketmanagerlauf. Keine Codeaenderung und kein Commit.

## WSL-Quelladressbindung am 16.10.2026

Der Nutzerhinweis zur falschen Absenderadresse wurde direkt verifiziert.
WSL waehlt zum Server `192.168.201.6` standardmaessig `10.10.0.2`,
obwohl eth1 auch `192.168.201.2/24` traegt. Ohne Bindung weiterhin
TCP-Timeout; mit Quelle `192.168.201.2` funktionieren Ping, TCP,
authentifiziertes WSL-SSH und eine echte rsync-Dateiauflistung.
Die erfolgreiche Bindung wurde mit `ssh -b` im rsync-Parameter `-e`
nachgewiesen, ohne globale Routen zu aendern.

**Empfehlung vor E3-Transfertests:** Einen optionalen Parameter
`[server] wsl_source_ip` einfuehren, zunaechst explizit statt automatisch.
Er soll nur WSL-SSH fuer rsync beeinflussen; fehlend/leer behaelt das
bisherige Verhalten. IP-Literal, lokale Verfuegbarkeit in WSL und
address_family-Konsistenz pruefen, Fehler sichtbar melden und SSH-Argumente
fuer `-e` korrekt quotieren. Native Windows-SSH-/scp-Aufrufe nicht veraendern.

Der Verbindungstest muss den tatsaechlich gewaehlten WSL-Weg gesondert
pruefen; derzeit testet Server.test nur natives SSH. Das ist fuer einen
belastbaren Nachweis ebenso wichtig wie das zusaetzliche `-b` beim Sync.
Ein automatischer sudo-route-Aufruf beim Panelstart ist nicht noetig und
wuerde Netzverhalten anderer Programme beeinflussen.

Automatische Adresswahl anhand Zielhost und lokalen WSL-Netzen kann spaeter
getrennt entschieden werden. Mehrdeutige Adressen, Hostnamen, geroutete
Ziele und IPv6 duerfen nicht durch eine geratene Quell-IP verdeckt werden.
Die konkrete neue Option und diese Automatik sind **noch nicht implementiert**.

Details, Abnahmekriterien und reproduzierbare Nachweise:
[Teil E](review-teil-e.md#wsl-quelladressbindung-am-16102026).
Kein sudo, keine Routen-/Konfigurationsaenderung, kein Upload/Download oder
Repositorysync. Nur vorhandene Schluessel-/Hostvertrauensdateien genutzt;
keine Geheimkonfiguration gelesen. Anwendungscode und Repositorytests
unveraendert.

## Umsetzung der expliziten WSL-Quelladresse

Am 16.10.2026 auf ausdruecklichen Auftrag implementiert:

- Optionales `[server] wsl_source_ip`, leer/nicht gesetzt ohne Verhaltenswechsel.
  IP- und Familienvalidierung sowie Pruefung auf lokale Verfuegbarkeit in WSL.
- Gemeinsame, korrekt quotierte WSL-SSH-Befehlsbildung mit `-b` fuer
  rsync und Verbindungstest. Native Windows-Verbindungen unveraendert.
- Separater WSL-Paneltest bei rsync, einschliesslich lokalem und entferntem
  rsync. Kein Sync, keine Schluesselkopie durch den Test. Fehler bleiben
  sichtbar, auch wenn Windows-SSH erfolgreich ist.
- Beispielkonfiguration, Anleitung und README aktualisiert; keine automatische
  Adresswahl und keine Routen-/sudo-Aktion.

**Nachgewiesen:** 55 gezielte Tests erfolgreich, darunter 22 neue Methoden.
Authentifiziertes WSL-SSH und echte rsync-Dateiauflistung ueber den neuen
Anwendungscode mit `192.168.201.2` erfolgreich, ohne schreibenden Transfer.
Die echte lokale Geheimkonfiguration wurde nicht gelesen oder geaendert;
der Nutzer muss den neuen Parameter dort selbst aktivieren. Die bisherigen
Vorschlagsabschnitte sind historisch und keine Aussage, dass diese explizite
Option weiterhin fehlt.

Details, Grenzen und Nachweisdateien:
[Teil E](review-teil-e.md#umsetzung-von-wsl_source_ip-am-16102026).
E3 bleibt offen; kein neuer Werkzeugabgleich, kein Build oder Panelstart
und kein Commit.

## Umsetzung von E3

Am 16.10.2026 nach ausdruecklichem Auftrag und vorab bestaetigter Fachentscheidung:

- Ganze ausgewaehlte Produktquellen ersetzen, nicht nur ihre Nutzdaten
  ueberlagern. Nicht ausgewaehlte Metadaten und Nutzdaten bleiben zusammen.
- Nur auf dem Server vorhandene Produkte beim Vollabgleich erhalten und
  sichtbar melden, nicht still loeschen.
- Den neuen Python-Empfaenger direkt im Archiv mitliefern, damit kein
  vorheriger Werkzeugabgleich gegen einen alten Serverstand erforderlich ist.
- gzip vollstaendig lesen und Pfade/Produktscope/Werkzeugmanifest pruefen,
  bevor vorbereitete Dateien uebernommen werden.
- Alte verwaltete Werkzeuge nur mit gueltigem Besitznachweis und passendem
  bisherigen Hash entfernen; den Hash nach dem Sichern erneut pruefen.
  Unbekannte und serverseitig veraenderte Altwerkzeuge behalten.
- Alten Bestand fuer Rollback sichern, neuen Merkzettel zuletzt uebernehmen.
  Eine gescheiterte Wiederherstellung bewahrt ihre Sicherung mit deutlicher
  Pfadmeldung; keine stillen Aufraeumfehler.
- Arbeitskopie und exklusive Archiv-Sperre innerhalb des Repositorys anlegen,
  ohne neue Schreibrechte im Elternverzeichnis vorauszusetzen.

Umsetzung in [transport.py](../bin/win/transport.py) und
[archive_sync.py](../bin/build/archive_sync.py), Regressionen in
[test_transport_bundle.py](../tests/test_transport_bundle.py).
**102 gezielte Windows-Tests und 44 zusaetzliche WSL-Testausfuehrungen
erfolgreich**, darunter 18 neue E3-Methoden. Der bestehende Test gegen
mitgesendete unselektierte Metadaten und der Test gegen eine nach der
Vorpruefung veraenderte Altwerkzeugdatei schlugen vor der jeweiligen Korrektur
fehl. Staging-, Commit- und Rollbackfehler, Besitzgrenzen, Alt-/Neuinstallation,
Dateitypkonflikte und beschaedigte Archivstroeme sind abgedeckt.

**Sechs echte Serverfaelle mit synthetischen Daten erfolgreich**; zuletzt
13:12:42 bis 13:12:48 Uhr auf `192.168.201.6`. Teil-, Werkzeug- und
Vollabgleich sowie falsches Manifest, abgeschnittenes gzip und Symlinkziel.
Das freigegebene isolierte Testverzeichnis wurde gezielt entfernt und seine
Abwesenheit verifiziert. Produktives Repository und Paketablagen unberuehrt;
kein Panelstart, Build, Geheimkonfigurationszugriff oder Commit.

E3 ist damit im vereinbarten Umfang behoben. Sonstige Repositorydateien
sind kein allgemeiner Loeschspiegel; rsync bleibt unveraendert. Stromausfall,
rsync/manuelle Parallelschreiber und E11 werden nicht durch die
Archiv-Sperre geloest. D7/D8 und die uebrigen offenen Pakete bleiben offen.
Bedienung und Wiederherstellungsgrenzen in [howto.md](../howto.md), genauer
Nachweis in [Teil E](review-teil-e.md#umsetzung-von-e3-am-16102026).

## Umsetzung von D8

Am 16.10.2026 nach Nutzerauftrag umgesetzt:

- Alle Netzpfade der Pruefadresssuche arbeiten im Hintergrund:
  Evergreen-Katalog und -Manifest, GitHub, Chocolatey-Paket und AU-Skript,
  Adressantwort, Klartext-Zweitabruf, Feldpruefung und Uebernahme-Probelauf.
- Den bisherigen Download-Dialogmechanismus als gemeinsamen
  [DialogTask](../bin/win/panel_widgets.py) herausgeloest. Ergebnisse,
  Widgetzugriffe und Besitzfreigabe bleiben im Tk-Faden; der Besitzer
  bleibt bis zum Ende der Ergebnisverarbeitung reserviert.
- Aktionstasten gegen Doppelstart sperren, Eingaben im Tk-Faden erfassen
  und spaete Ergebnisse bei jeder zwischenzeitlichen Eingabeaenderung
  verwerfen. Dialogschluss behaelt den Besitzer bis zum Abschluss,
  fasst aber keine zerstoerten Dialogwidgets mehr an.
- Bereits gespeicherte Einstellungen nicht als abgebrochen ausgeben:
  deren Probelauf meldet auch nach Dialogschluss Ergebnis oder Fehler
  und aktualisiert die Liste.
- Den Folgeabruf des Download-Dialogs nach Seite-holen erst nach der
  Freigabe des vorherigen Besitzers starten.

**Nachweis:** 314 gezielte Windows-Tests erfolgreich, darunter 24 neue
Methoden in [test_panel_checkurl.py](../tests/test_panel_checkurl.py):
17 echte isolierte Tk-Dialogfaelle und sieben Helferfaelle. Vier
Kernregressionen zuerst fehlschlagend gegen den vorherigen Code.
Keine realen Herstelleranfragen: blockierte Antwortattrappen,
Threadidentitaet, faellige Tk-Timer, Auftragskennungen, veraltete Antworten,
Schliessen, Arbeit-/Start-/Callbackfehler und Wiederholung direkt geprueft.
Bestehende Versions-, Download-, Panel- und Transferfaelle weiterhin gruen.

199 kopflose WSL-Testausfuehrungen ebenfalls erfolgreich. Der erste
optionale WSL-Lauf konnte zehn vorhandene Tk-Faelle wegen fehlendem
tkinter nicht ausfuehren; danach ausschliesslich die dort ausfuehrbare
kopflose Auswahl geprueft. Die GUI-Nachweise stammen aus Windows;
keine Abhaengigkeit nachinstalliert.

D8 ist damit korrigiert. Dialogschliessen beendet laufende HTTP-Aufrufe
nicht hart; deren bisherige Zeitlimits gelten weiter. TOML-Schreibsemantik
und andere Reviewpakete wurden nicht erweitert. D7, E11 und
Clientintegration bleiben offen. Keine Produkt-/Geheimkonfigurationsaenderung,
kein Serverzugriff, Panelstart, Sync, Build oder Commit.
Details in [Teil D](review-teil-d.md#umsetzung-von-d8-am-16102026).

## Umsetzung von D7 am 16.10.2026

Die vorgeschlagene Fehlerpolitik wurde vom Nutzer freigegeben und umgesetzt:
Ein Logfehler allein beendet keinen Auftrag. Er wird sichtbar, ohne einen
weiterhin gesunden Dateischreiber vorzutaeuschen oder unbemerkt eine
Ersatzdatei anzulegen.

- [logfile.py](../bin/win/logfile.py) unterscheidet aktive, fehlgeschlagene und
  geschlossene Sitzungen. Auch erster Schreib-/Flushfehler und Schliessfehler
  werden erfasst; einmal je betroffenem Log werden Ziel und Ursache gemeldet.
  Ein fehlgeschlagener Sink wird nicht still erneut geoeffnet.
- Exklusive Dateianlage mit Mikrosekunden, PID und Zufallskennung verhindert
  gemeinsame Sitzungsdateien. Eine OS-Sperre koordiniert Anlage und Rotation.
  Je Praefix bleiben 30 abgeschlossene Sitzungen plus alle aktiven Logs
  erhalten; Pflegefehler werden gemeldet. Die dauerhafte `.ofw-log.lock`
  nicht manuell loeschen; ihre Sperre wird bei Prozessende freigegeben.
- Das Panel behaelt einen dauerhaften Fehlerhinweis ausserhalb des
  einklappbaren Logbereichs und zeigt weiter Meldungen. CLI meldet auf stderr,
  ohne das fachliche Auftragsergebnis zu aendern. Hinweise benutzen nicht
  erneut den fehlgeschlagenen Sink; der Starter wiederholt einen bekannten
  fehlgeschlagenen Oeffnungsversuch auch im Absturzpfad nicht.
- [LogView](../bin/win/panel_widgets.py) stellt Zeit, Stufe und bekannten
  Produkt-/Aktionskontext mit ausgerichteten Folgezeilen dar.
  Hochscrollen pausiert das Nachfuehren bis zum vollstaendig erreichten Ende.
  Leeren betrifft nur die Anzeige, nicht Datei oder Fehlerhinweis.
- Der Klartextexport verwendet Dateiauswahl und eindeutigen Namensvorschlag,
  verweigert Ueberschreiben und meldet Fehler statt Erfolg.
  Das RFC-5424-Sitzungsformat bleibt erhalten.

**Nachweis:** 385 gezielte Windows-Tests und 265 kopflose WSL-Ausfuehrungen
erfolgreich. 31 neue D7-Methoden umfassen fuenf echte isolierte Tk-Faelle und
26 kopflose Faelle. Echte gleichzeitige Prozesse mit 16-KB-Meldungen,
aktive Logs bei `keep=0`, Prozessabbruch/Sperrfreigabe sowie Anlege-, Schreib-,
Flush-, Schliess- und Exportfehler wurden geprueft. Die Ein-Zeilen-
Scrollregression am Ende von 10.000 Zeilen scheiterte zuerst und ist korrigiert.
Eine zwischenzeitliche Tk-Finalisierung im Arbeitsthread wurde durch eine
GUI-freie Arbeitshuelle und Hauptfadenbereinigung zyklischer Testobjekte
behoben. Die abschliessenden Laeufe sind erfolgreich.
Syntax von 15 Pythondateien und Beispiel-TOML geprueft.

D7 ist im vereinbarten Umfang abgeschlossen. Windows- und POSIX-Sperren sind
getrennt geprueft, nicht gemischte Zugriffe oder beliebige Netzdateisysteme.
Kein `fsync`-/Stromausfallversprechen, keine neue Groessenobergrenze.
Die bestehende temporaere Starter-Absturzdatei bleibt unveraendert als
Sonderpfad erhalten, kein neues normales Ersatzlog. E11, Clientintegration
und weitere im [Review-Stand](review-stand.md) genannte Befunde bleiben offen.
Keine neuen Abhaengigkeiten, Nutzer-/Produktaenderungen, Geheimkonfigurations-
zugriffe, Serveraktionen, Panel-/Starterstarts, produktiven Syncs, Builds
oder Commits durch dieses Arbeitspaket.
Details in [Teil D](review-teil-d.md#umsetzung-von-d7-am-16102026).

## Umsetzung von C8 am 16.10.2026

Die vom Nutzer freigegebene sichere Automatik ist umgesetzt: Nur
eindeutig hoehere Builds derselben Reihe wechseln das Ziel; aeltere
Checkpoints nicht. Unbekannte/gleichrangige Kandidaten oder andere
Buildreihen verlangen eine bewusste Auswahl. Eine einzelne Datei ohne
weitere Kandidaten ist eindeutig. Groesse und KB-Reihenfolge entscheiden
nicht.

KB, Build, Datum und Update-Beschreibung werden gemeinsam an das
markierte Ziel gebunden. Automatische Werte wechseln vollstaendig,
fehlende Werte werden nicht aus anderen Updates ergaenzt. Manuelle
Eingaben bleiben erhalten; bekannte Konflikte sperren Uebernehmen.
Vorhandene selbst gepflegte Produktbeschreibung bleibt unangetastet.
Importkern und Metadatenschreiber pruefen ebenfalls; die CLI fuehrt die
Zielbeschreibung mit. Dateimetadaten bleiben optional je Dateieintrag
gespeichert, damit Wiederladen und Zielwechsel auf Checkpoints konsistent
bleiben. Veraltete gespeicherte KB-Vorbelegung wird im Dialog mit Warnung
korrigiert, nicht ungefragt in echten Produktdateien.

**Nachweis:** 470 gezielte Windows-Tests und 346 kopflose WSL-Ausfuehrungen
erfolgreich, darunter 37 neue Methoden mit vier echten isolierten Tk-Faellen.
Sechs Kernregressionen zuerst fehlschlagend; zusaetzliche Backend-KB-only-
Regression korrigiert. Beide Bedienreihenfolgen, Checkpoints, Konflikte,
Erkennungswechsel und echtes Speichern/Wiederladen synthetischer Produkte
geprueft. Mit den echten lokalen Oktober-Begleitdaten ebenfalls
KB5127648 / 2026.10.13 / 26200.9711 und Oktober-Beschreibung ohne
Speicherung oder Hashen der echten MSU verifiziert.
Syntax 19 Pythondateien und Beispiel-TOML erfolgreich.

C8 ist korrigiert; zu diesem Zwischenstand blieben C6/C7, niedrig
priorisiertes E11 und Clientintegration offen. C6 siehe folgenden Nachtrag.
Keine neuen Abhaengigkeiten, Produktdateiaenderungen,
Geheimkonfigurationszugriffe, Serveraktionen, produktiven Panelstarts,
Syncs, Builds oder Commits durch den Assistenten. Details und die
historische Fehlerkette in
[Teil C](review-teil-c.md#umsetzung-von-c8-am-16102026).

## TOML-Schreibwege am 16.10.2026

Der vorhandene semantisch gepruefte atomare Schreibkern wird jetzt von
Einzelwerten, Abhaengigkeiten und Array-Tabellen gemeinsam verwendet.
Keine rohen Abhaengigkeits-Loeschschleifen oder direkten Originalschreibungen
mehr. Eingebettete Beispiele bleiben erhalten; kommentierte Blockkoepfe
werden beruecksichtigt. Unbekannte/komplexe Abhaengigkeiten sind fuer die
einfache Liste gesperrt. Nicht sicher editierbare Schreibweisen werden
vor Austausch abgelehnt. CRLF und fehlender Schlussumbruch bleiben erhalten.
Auch beim Entfernen eines nicht sicher zuordenbaren Schluessels gibt es
keinen scheinbaren Erfolg bei unveraendertem Wert mehr.

Panel und Shell teilen die Paketversionslogik. `--bump` aendert nicht
mehr versehentlich Beispieltext oder Teile einer Dezimalzahl.
Fehlt eine ganzzahlige Version oder scheitert die Aenderung, wird fuer
dieses Produkt kein Build gestartet und der Ergebnisstatus ist fehlgeschlagen.
Die weiterhin rein serverseitige Wirkung der Option bleibt unveraendert.
`review.py` ist bereits Teil der uebertragenen Werkzeuge.

C6 ist korrigiert: MSU-Vorlage kodiert Strings korrekt und bewahrt die
Beschreibung. Beide Produktneuanlagen validieren ihre Ausgabe vor Schreiben;
Analysehinweise bleiben auch bei Zeilenumbruechen Kommentare.
Einzelheiten in [Teil A](review-teil-a.md#gemeinsame-toml-schreibabsicherung-am-16102026)
und [Teil C](review-teil-c.md#korrektur-von-c6-und-vorlagenabsicherung-am-16102026).

**Verifikation:** 29 neue Testmethoden, 19 davon zuerst fehlschlagend.
474 gezielte Windows-Tests erfolgreich; 344 WSL-Testausfuehrungen
erfolgreich, drei Tk-Faelle dort uebersprungen. Einschliesslich sechs
echten Shellskript-Tests ausschliesslich in synthetischen Wegwerf-Repositories.
Syntax von 25 Pythondateien, Beispiel-TOML und Shellsyntax erfolgreich.
Keine produktiven Aktionen, echten Produktdateiaenderungen, Zugriffe
auf Geheimkonfiguration, neuen Abhaengigkeiten oder Commits.

Weitere Grenzen bleiben explizit: kein universeller TOML-Formatierer,
keine Transaktion ueber den gesamten Dialog, keine Mehrprozesssperre.
Bemerkte Dateiaenderungen beim Vorbereiten werden abgefangen, das letzte
Zeitfenster zum Austausch bleibt ohne Sperre. C7, Generatorregeln,
Clientintegration und niedrig priorisiertes E11 bleiben offen.

## Analyseanzeigen und Ueberspringen am 16.10.2026

Der Nutzer-Liveabgleich bestaetigt die konsistente C8-Uebernahme:
KB5127648 / Datum 2026.10.13 / Build 26200.9711 / Oktober-Beschreibung.
Der spaetere Fehlerabschluss war kein MSU-Importfehler: Das Analysefenster
wurde verworfen, was der Runner bislang als fehlgeschlagen zaehlte.

Auf Nutzerfreigabe getrennte Skip-Zaehlung und gemeinsame MSU-Datumsanzeige
in Panel und Probe-CLI umgesetzt. Uebersprungene Produkte bleiben strikt
von allen Folgephasen ausgeschlossen. Echte Dialogfehler werden an den
Worker weitergereicht und bleiben Fehler. Bereits gespeicherte Daten
werden durch Ueberspringen nicht zurueckgerollt.

227 gezielte Windows-Tests und 218 kopflose WSL-Ausfuehrungen erfolgreich;
zehn neue Methoden, zwei direkt verwandte bestehende Regressionen
angepasst. Syntax 29 Pythondateien und Beispiel-TOML erfolgreich.
Keine echten Produktdateiaenderungen, Geheimkonfigurationszugriffe oder
produktiven Aktionen durch den Assistenten. Einzelheiten in
[Teil D](review-teil-d.md#analyseanzeigen-und-ueberspringen-am-16102026).

## Generatorabsicherung B11/B13 am 16.10.2026

Der vorherige Reviewstand wurde vom Nutzer nach `main` gemergt; die Fortsetzung
liegt auf `code-review-generator`.

- **B11 korrigiert:** zentrale Ablehnung von CR/LF, C0-Steuerzeichen ausser TAB
  und DEL in opsi-Literalen; Kontext und Zeichencode statt stiller Bereinigung.
  Kodierte mehrzeilige PowerShell-Befehle bleiben erhalten.
- **B13 korrigiert:** relative Payload-Quellen mit beiden Pfadtrennern
  normalisiert; absolute/Laufwerks-/UNC-/`..`-Quellen vor Verzeichnislauf
  abgewiesen. Listentrenner werden auch in Quellen geprueft.
- **Freigegebene Linkregel:** keinerlei symbolische Links/Junctions/Reparsepoints
  in der Payload, auch nicht intern, defekt oder in ungenutzten Teilbaeumen.
  Die Pruefung erfasst den gesamten kopierten Baum und seine Wurzel.
  Lesefehler werden explizit gemeldet.

21 neue Testmethoden, Fehlerbilder vor Korrektur reproduziert. Windows:
210 Tests erfasst, erfolgreicher Lauf mit fuenf Linkrechte-Skip-Meldungen;
echte Junction geprueft. WSL: 216 erfasst, 213 erfolgreich ausgefuehrt und
drei plattformspezifische Skips, einschliesslich sechs erfolgreicher Shelltests.
Windows-Shelltests wegen des vorhandenen WSL-Bash-Launchers und ungeeigneter
Windows-Skriptpfade dort nicht als erfolgreich gewertet.
Syntax 32 Pythondateien und Beispiel-TOML; Selbsttest beidseitig 12/12 Typen.
Vollbuild prueft Paketinhalt/Zuordnung und Erhalt des letzten guten Builds.

Keine produktiven Aktionen, echten Produktdateiaenderungen oder
Geheimkonfigurationszugriffe; kein Commit durch den Assistenten.
Keine neue Quelldateisperre und kein echter opsi-Clienttest.
B9/B10, C7, D6 und niedrig priorisiertes E11 bleiben offen.
Einzelheiten in [Teil B](review-teil-b.md#generatorabsicherung-b11b13-am-16102026).
