# Review A bis E - Verifizierte Grundlagen und priorisierte Aenderungen

> Aktualisierung am 15.10.2026: Erste und zweite Tranche umgesetzt.
> Die zehn Aenderungspakete bleiben als Gesamtziel erhalten; den aktuellen Stand
> beschreibt unten "Zweite Tranche: Auftragsbesitz, Vorpruefung und Teilzustaende".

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
