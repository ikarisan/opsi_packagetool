# Review-Stand und Einstieg fuer die Fortsetzung

Stand: 16.10.2026, Generatorbefunde B11/B13 korrigiert.
Arbeitsbranch: `code-review-generator`. Der Nutzer hat den vorherigen Stand von
`code-review` nach `main` gemergt und den neuen Branch angelegt.
Kein Commit/Push durch den Assistenten und keine Produktionsfreigabe.

## Aktuell umgesetzt: Generatorabsicherung B11/B13

Die zentrale opsi-Literal-Ausgabe lehnt Zeilenumbrueche, C0-Steuerzeichen
ausser TAB sowie DEL mit Kontext und Zeichencode ab. Kodierte mehrzeilige
PowerShell-Befehle bleiben erhalten.

Payload-Quellen werden plattformuebergreifend relativ unter `payload/`
normalisiert; absolute, laufwerksrelative, UNC- und `..`-Pfade werden vor
dem Verzeichnislauf abgewiesen. Auf Nutzerentscheidung sind Links/Junctions
im gesamten Payload-Baum einschliesslich der Wurzel verboten, auch ohne
Mapping oder in nicht ausgewaehlten Ordnern. Bestandsliste und Paketinhalt
werden synthetisch gemeinsam geprueft; Lesefehler bleiben sichtbar.
Ein fehlerhafter Build erhaelt den letzten guten Stand.

**Verifikation:** 21 neue Testmethoden. Windows-Lauf: 210 Tests erfasst,
erfolgreich mit fuenf Skip-Meldungen wegen symbolischer Linkrechte;
echte Junction geprueft. WSL: 216 erfasst, 213 erfolgreich ausgefuehrt,
drei plattformspezifische Skips. Darunter sechs echte Shelltests mit
synthetischen Produkten. Der direkte Windows-Shelltestversuch scheiterte
am WSL-Bash-Launcher und dessen Windows-Pfadinterpretation; Shelltests
daher nur im passenden WSL-Kontext gewertet.
Syntax 32 Pythondateien und Beispiel-TOML; Selbsttest beidseitig 12/12 Typen.
Nur synthetische/offline Tests, keine produktiven Aktionen oder echten
Produktdateiaenderungen. B9/B10, C7 und Clientintegration bleiben offen.
Details in [Teil B](review-teil-b.md#generatorabsicherung-b11b13-am-16102026).

## Zuvor umgesetzt: Analyseanzeigen und bewusstes Ueberspringen

Der Nutzer-Liveabgleich bestaetigt C8: KB5127648 / 2026.10.13 /
26200.9711 / Oktober-Beschreibung sind konsistent gespeichert.
Die erste KB-Warnung betraf die Vorbelegung vor Uebernahme; deren Erfolg
wurde durch das spaetere Verwerfen im Analysefenster nicht zurueckgesetzt.

Auf Nutzerfreigabe protokollieren Panel und Probe-CLI fuer MSUs jetzt
das konfigurierte Paketdatum statt "NICHT ERMITTELBAR" fuer eine
nicht vorhandene Dateiversion. Fehlendes Datum bleibt ausdruecklich
gemeldet; die rohe Analyseversion wird nicht erfunden.
Bewusst uebersprungene Produkte erscheinen getrennt von Fehlern in
`Runner.skipped` und der Abschlussmeldung. Kein Bump, Upload, Build,
Einspielen, Abholen oder Cleanup fuer diese Produkte.
Die Rueckgabe `(ok, failed)` bleibt erhalten; `failed` enthaelt keine
bewussten Skips mehr. Die CLI meldet einen solchen unvollstaendigen
Durchgang weiterhin nicht als vollstaendigen Erfolg.
Technische Dialogfehler werden an den Worker weitergegeben und bleiben
Fehler; sie werden nicht als bewusste Benutzerentscheidung kaschiert.

**Verifikation:** 227 gezielte Windows-Tests und 218 kopflose
WSL-Ausfuehrungen erfolgreich, zehn neue Methoden und zwei direkt
verwandte bestehende Regressionen. Vorherige Anzeigen-/Statusfehler
zuerst reproduziert. Syntax 29 Pythondateien und Beispiel-TOML
erfolgreich. Nur synthetische Tests; echte Produktmetadaten ausschliesslich
lesend abgeglichen, keine echten MSUs kopiert/gehasht oder Produktdateien
geaendert. Keine Geheimkonfiguration gelesen oder produktiven Aktionen
durch den Assistenten. Details in
[Teil D](review-teil-d.md#analyseanzeigen-und-ueberspringen-am-16102026).
Vor dem Nachtest Panel neu starten.

## Zuvor umgesetzt: gemeinsame Produkt-TOML-Schreibabsicherung

Einzelwerte, Abhaengigkeiten und Array-Tabellen in
[review.py](../bin/win/review.py) verwenden denselben semantisch geprueften
atomaren Austausch. Fremde Werte duerfen sich nicht aendern.
Nicht sicher editierbare Schreibweisen werden explizit abgelehnt.
Das gilt auch fuer Entfernen: kein Erfolg bei unveraendertem altem Wert.
Komplexe/unbekannte Abhaengigkeiten sperren die einfache Produktliste.
Eingebettete Beispiele, Kommentare, CRLF und fehlender Schlussumbruch
sind regressionsgeprueft. Staging-/Austauschfehler erhalten das Original.

Panel und [opsi-build.sh](../bin/build/opsi-build.sh) verwenden dieselbe
Paketversionsfunktion. Bei fehlender ganzzahliger Version oder
Schreibfehler scheitert `--bump` fuer dieses Produkt vor dem Generatorstart.
C6 ist korrigiert: sichere MSU-Stringkodierung ohne Beschreibungsverlust.
Beide Produktvorlagen werden vor Schreiben geparst; mehrzeilige
Analysehinweise bleiben Kommentare statt neuer TOML-Zuweisungen.

**Verifikation:** 474 gezielte Windows-Tests erfolgreich. Unter WSL
347 Tests erfasst, davon 344 erfolgreich ausgefuehrt und drei Tk-Faelle
erwartungsgemaess uebersprungen. Darunter sechs echte Shelltests in
Wegwerf-Repositories. 29 neue Methoden, 19 zuerst fehlschlagend
reproduziert. Syntax 25 Pythondateien, Beispiel-TOML und Shellsyntax
erfolgreich. Pylance ohne Typfehler; vorhandene dynamische `generate`-
Importwarnungen in `review.py` bleiben separat.

Keine echten Produktdateien geaendert, Geheimkonfiguration gelesen,
produktiven Panel-/Serveraktionen oder neuen Abhaengigkeiten.
Kein Commit. Die gemeinsame Atomaritaet gilt je Schreiboperation,
nicht fuer einen ganzen Dialog oder mehrere Prozesse. Bemerkte
zwischenzeitliche Dateiaenderungen blockieren die Uebernahme, ersetzen
aber keine Sperre. Details und verbleibende Grenzen in
[Teil A](review-teil-a.md#gemeinsame-toml-schreibabsicherung-am-16102026)
und [Teil C](review-teil-c.md#korrektur-von-c6-und-vorlagenabsicherung-am-16102026).

## Zuvor umgesetzt: C8 zielgebundene MSU-Angaben und sichere Zielauswahl

Die vom Nutzer freigegebene sichere Automatik waehlt nur eindeutig hoehere
Builds derselben Reihe automatisch als Ziel. Aeltere Checkpoints aendern
es nicht; unbekannte/gleichrangige Kandidaten und andere Buildreihen
verlangen eine bewusste Wahl. Eine einzelne Datei ohne weitere Kandidaten
ist eindeutig. Keine Auswahl nach Dateigroesse oder numerischer KB.

[panel_msu.py](../bin/win/panel_msu.py) bindet KB, Build, Datum und
Update-Beschreibung gemeinsam an die Zieldatei. Automatische Angaben
wechseln vollstaendig; manuelle Eingaben bleiben erhalten und bekannte
Konflikte sperren Uebernehmen. Fehlende Werte kommen nicht aus fremden
Updates. [msuimport.py](../bin/win/msuimport.py) prueft vor Dateiaenderungen
und beim Metadatenschreiben ebenfalls. Die CLI fuehrt die Zielbeschreibung
mit. Optionale Dateimetadaten erhalten die Zuordnung beim Wiederladen
und spaeteren Zielwechsel. Ein veralteter gespeicherter KB-Wert wird im
Dialog mit Warnung korrigiert, nicht ungefragt auf der Platte.
Selbst gepflegte `[product] description` bleibt unangetastet.

**Verifikation:** 470 gezielte Windows-Tests und 346 kopflose WSL-Ausfuehrungen
erfolgreich. 37 neue Methoden, darunter vier echte isolierte Tk-Faelle.
Sechs Kernregressionen zuerst fehlschlagend; beide Bedienreihenfolgen,
Checkpoints, manuelle Konflikte, KB-only-Erkennung, Speichern/Wiederladen
und Ablehnung widerspruechlicher Daten geprueft. Das echte Oktoberbeispiel
liefert jetzt KB5127648 / 2026.10.13 / 26200.9711 und seine
Oktober-Beschreibung ohne Speicherung der Produktdateien.
Syntax von 19 Pythondateien und Beispiel-TOML erfolgreich.

C8 ist im vereinbarten Umfang korrigiert. Kein produktiver Panel-/Starterstart
durch den Assistenten, kein Serverzugriff, produktiver Sync, Build,
Geheimkonfigurationslesen, neue Abhaengigkeit oder Commit.
Echte Produktdateien und fremde Aenderungen bleiben erhalten.
Details einschliesslich der historischen Fehlerkette in
[Teil C](review-teil-c.md#umsetzung-von-c8-am-16102026).

## Zuvor umgesetzt: D7 verlaessliche Sitzungslogs und lesbare Anzeige

Die vereinbarte Fehlerpolitik ist umgesetzt: Ein Logfehler allein bricht keinen
Auftrag ab. [logfile.py](../bin/win/logfile.py) unterscheidet aktive,
fehlgeschlagene und geschlossene Sitzungen und meldet Anlege-, Schreib-, Flush-
und Schliessfehler einmal je betroffenem Log mit Ziel und Ursache. Fehlgeschlagene
Schreiber werden weder still erneut versucht noch durch eine Ersatzdatei ersetzt.
Das Panel zeigt den Fehler dauerhaft ausserhalb des einklappbaren Logbereichs;
CLI meldet ihn auf stderr, ohne das fachliche Auftragsergebnis umzudeuten.
Die Anzeige bleibt nutzbar; Meldungen gehen nicht durch den defekten Dateischreiber.

Sitzungsdateien werden exklusiv mit Mikrosekunden, PID und Zufallskennung
reserviert. Eine betriebssystemseitige Sperre koordiniert Anlage und Rotation.
Je Praefix bleiben 30 abgeschlossene Logs plus alle aktiven Sitzungen erhalten;
Pflegefehler werden gemeldet. Die dauerhafte `.ofw-log.lock` nicht manuell
loeschen; ihre Sperre wird auch bei Prozessabbruch automatisch freigegeben.

[LogView](../bin/win/panel_widgets.py) zeigt Zeit, Stufe und bekannten
Produkt-/Aktionskontext mit ausgerichteten Folgezeilen. Hochscrollen pausiert
das Nachfuehren bis zum vollstaendigen Zurueckscrollen ans Ende.
"Anzeige leeren" betrifft nur die Anzeige; der Fehlerhinweis bleibt stehen.
Der Klartextexport verwendet eine Dateiauswahl mit eindeutigem Namensvorschlag
und lehnt vorhandene Ziele ab. Das RFC-5424-Dateiformat bleibt erhalten.

**Verifikation:** 385 gezielte Windows-Tests und 265 kopflose
WSL-Testausfuehrungen erfolgreich. Darunter 31 neue D7-Methoden
in [test_log_reliability.py](../tests/test_log_reliability.py):
fuenf echte isolierte Tk-Faelle und 26 kopflose Faelle. Echte gleichzeitige
Prozesse mit 16-KB-Meldungen, Rotation mit null Altlogs bei aktiven Sitzungen,
erzwungener Kindprozessabbruch und anschliessende Sperrfreigabe geprueft.
Der Ein-Zeilen-Abstand zum Ende eines 10.000-Zeilen-Logs ist direkt getestet.
Syntax von 15 Pythondateien und Beispiel-TOML erfolgreich geprueft.

Windows- und POSIX-Sperren wurden getrennt geprueft, nicht ihr gemischter
Zugriff auf ein Verzeichnis oder beliebige Netzdateisysteme. Kein `fsync`-
Versprechen und keine neue Groessenobergrenze. Kein Panel-/Starterstart,
Server-/Herstellerzugriff, produktiver Sync, Build, Geheimkonfigurationslesen
oder Commit; keine neuen Abhaengigkeiten. Nutzer-/Produktaenderungen erhalten.
D7 ist im vereinbarten Umfang abgeschlossen; E11 und Clientintegration
sowie die unten genannten weiteren Befunde bleiben offen.
Details einschliesslich Zwischenfehlern in
[Teil D](review-teil-d.md#umsetzung-von-d7-am-16102026).

## Zuvor umgesetzt: D8 asynchrone Pruefadresssuche

Alle Netzpfade in [panel_checkurl.py](../bin/win/panel_checkurl.py) laufen
jetzt im Hintergrund: Evergreen, GitHub, beide Chocolatey-Abfragen,
Evergreen-Manifest, Adresse einschliesslich Klartext-Zweitabruf, angeklicktes
JSON-/XML-Feld und Uebernahme-Probelauf. Feldwerte werden im Tk-Faden
erfasst; nur dieser zeigt Ergebnisse und gibt den genauen Auftragsbesitzer
nach der Ergebnisverarbeitung frei.

Der bestehende Hintergrundmechanismus des Download-Dialogs wurde als
[DialogTask](../bin/win/panel_widgets.py) gemeinsam herausgeloest, statt
einen zweiten parallelen Mechanismus anzulegen. Der
[Download-Dialog](../bin/win/panel_downloadurl.py) verwendet ihn ebenfalls;
ein benoetigter Folgeabruf startet erst nach der Besitzfreigabe.

Aktionstasten bleiben bis zum verarbeiteten Abschluss gesperrt.
Eine Eingaberevision verhindert veraltete Antworten, auch bei zwischenzeitlich
wiederhergestelltem Feldtext. Dialogschluss verwirft Such-/Pruefantworten,
behaelt aber den Besitzer bis zum echten Abschluss. Bereits gespeicherte
Einstellungen und ihr Probelauf werden nicht verworfen: dessen Erfolg
oder Fehler wird auch nach Dialogschluss protokolliert und die Liste
aktualisiert. Fehler in Arbeit, Threadstart oder Ergebnisrueckruf geben
den passenden Besitzer frei; keine Tk-Aufrufe im Arbeitsthread.

**Verifikation:** 314 gezielte Windows-Tests erfolgreich, einschliesslich
24 neuer Methoden: 17 echte isolierte Tk-Dialogfaelle und sieben
Helferfaelle. Die vier Kernregressionen fuer Katalog, Adresse, Probelauf
und Klartext-Besitzluecke scheiterten zuerst am vorherigen Code.
Faellige Tk-Timer laufen bei noch explizit blockierter Antwortattrappe;
Abruffaden und Auftragsidentitaet werden direkt geprueft, nicht anhand
geschaetzter Herstellerlatenzen. Bestehende Download-Dialog-, Versions-,
Panel- und Transferregressionen bleiben erfolgreich.

Zusaetzlich 199 kopflose Testausfuehrungen unter WSL erfolgreich.
Tk ist dort nicht installiert; die GUI-Faelle wurden unter Windows
geprueft, nicht unter Linux als erfolgreich ausgegeben. Syntaxpruefung
neun betroffener/bisheriger Pythondateien und TOML-Beispiel erfolgreich.
Pylance in den drei Anwendungsmodulen und dem neuen Testmodul ohne
Fehler-/Warndiagnosen, nur Hinweise auf unbenutzte Parameter.

Kein Panel-/Starterstart, kein Server-/Herstellerzugriff, kein produktiver
Sync, kein Build, kein Lesen der echten Geheimkonfiguration und kein Commit.
Vorhandene Produkt- und sonstige Nutzeranderungen blieben unangetastet.
Ein Dialogabbruch beendet keinen laufenden HTTP-Aufruf hart; vorhandene
HTTP-Zeitlimits und TOML-Schreibsemantik wurden nicht geaendert.
Zum damaligen D8-Abschluss blieben D7, E11 und Clientintegration offen;
D7 ist inzwischen wie oben beschrieben umgesetzt.
Details in [Teil D](review-teil-d.md#umsetzung-von-d8-am-16102026).

## Zuvor umgesetzt: E3 Archiv-Sync

Nach Nutzerentscheidung werden ausgewaehlte Produktquellen vollstaendig
ersetzt, einschliesslich serverseitiger Zusatzdateien in diesen Ordnern.
Nicht ausgewaehlte Produkte bleiben samt Metadaten unangetastet.
Ein Vollabgleich behaelt nur auf dem Server vorhandene Produkte und meldet
sie. Das beseitigt die drei nachgewiesenen E3-Inkonsistenzen im vereinbarten
verwalteten Bestand.

[transport.py](../bin/win/transport.py) liefert einen versionierten Plan und
den neuen Empfaenger [archive_sync.py](../bin/build/archive_sync.py) direkt
im Archiv mit. Damit funktioniert auch der Erstabgleich mit einem alten
Serverstand, weiterhin ueber eine SSH-Verbindung. Vor der Uebernahme werden
vollstaendiger gzip-Strom, Pfade, Produktauswahl und neuer Werkzeugmerkzettel
in einer repositorylokalen Arbeitskopie geprueft. Alte Dateibestaende werden
fuer Ruecksicherung umbenannt, der neue Merkzettel wird zuletzt uebernommen.
Entfallene Werkzeuge werden nur bei gueltigem alten Besitznachweis und
passendem Inhalt entfernt; eine erneute Hashpruefung nach dem Sichern
verhindert die Freigabe einer inzwischen veraenderten Datei.
Unbekannte bzw. veraenderte Altwerkzeuge bleiben erhalten.

Bei einem Uebernahmefehler erfolgt Rollback. Scheitert auch dieser, bleibt
die einzige alte Kopie erhalten und der Fehler nennt das Sicherungsverzeichnis.
Sperre und Arbeitskopie liegen im Repository, ohne neue Schreibberechtigung
im Elternverzeichnis vorauszusetzen. Symlinks und Datei-/Verzeichniswechsel
werden sicher abgelehnt. Build-/Paketablagen, Logs und echte lokale
Geheimkonfiguration bleiben geschuetzt.

**Verifikation:** 102 gezielte Tests unter Windows sowie 44 Transport-/
Archivtests unter WSL erfolgreich; die WSL-Faelle sind eine zweite
Plattformausfuehrung und keine 44 weiteren Testmethoden. Darunter 18 neue
E3-Testmethoden sowie der korrigierte bestehende Produktauswahltest.
Die Metadatenregression und die spaete Aenderung eines zu loeschenden
Werkzeugs wurden zuerst fehlschlagend gegen den vorherigen Code nachgewiesen.
Pylance ohne Fehlerdiagnosen in Empfaenger, Transport und Archivtests
(Transport weiterhin mit bestehenden Hinweisen auf unbenutzte Parameter).

Mit ausdruecklicher Schreibfreigabe ausschliesslich fuer synthetische
Testdaten: sechs Livefaelle am 16.10.2026, 13:12:42 bis 13:12:48 Uhr, auf
`192.168.201.6` erfolgreich. Originale Transportklasse/Archivempfaenger auf
Server-Python 3.12; Teil-/Voll-/Werkzeugabgleich, falsches Manifest,
abgeschnittenes gzip und Symlinkziel geprueft. Das isolierte Verzeichnis
`/home/adminuser/.ofw-e3-check-7d0w61f8` wurde anschliessend entfernt und
seine Abwesenheit geprueft. Kein produktiver Sync, kein Build, kein Panelstart,
kein Lesen der echten lokalen Geheimkonfiguration und kein Commit.

**Grenzen:** Kein universeller Loeschspiegel sonstiger Repositorydateien,
keine Aenderung der rsync-Regeln und keine stromausfallsichere
Mehrdateientransaktion. Die Archiv-Sperre koordiniert weder rsync noch
manuelle Schreiber oder E11. Verwaiste Sperren und zurueckbehaltene
Sicherungen brauchen bewusste Pruefung; keine automatische Bereinigung.
Zum E3-Abschluss blieben D7, D8, E11 und Clientintegration offen;
D8 ist inzwischen wie oben beschrieben korrigiert.
Details und Nachweise in [Teil E](review-teil-e.md#umsetzung-von-e3-am-16102026),
Bediengrenzen in der [Anleitung](../howto.md).

## Zuvor umgesetzt: optionale WSL-Quelladresse

Nach ausdruecklichem Auftrag ist `[server] wsl_source_ip` jetzt in
[transport.py](../bin/win/transport.py) implementiert. Leer/nicht gesetzt
behaelt die WSL-Auswahl bei. Ein gesetzter Wert wird als IP-Literal und
gegen address_family validiert; vor WSL-SSH wird seine lokale Verfuegbarkeit
mit `ip -j address show` geprueft. Ungueltige Eingaben oder Abfragefehler
werden explizit gemeldet. Keine automatische Ersatzadresse und keine
Routenaenderung.

Der rsync-Weg und der neue WSL-Verbindungstest verwenden dieselbe
SSH-Befehlsbildung mit `-b` und korrekt quotiertem Schluesselpfad.
Native Windows-SSH-/scp-Aufrufe bleiben unveraendert. Das
[Panel](../bin/win/opsi_panel.py) zeigt bei rsync nun getrennt:
Windows-SSH, WSL-SSH/rsync und Internet. WSL-Fehler werden nicht mehr
durch einen erfolgreichen Windows-Test verdeckt.

Der WSL-Test prueft lokales rsync, authentifiziertes SSH und entferntes
rsync, ohne Sync oder Schluesselkopie. Eine schon vorhandene WSL-Kopie wird
verwendet; fehlt sie, folgt ein klarer Fehler. Der bisherige Hochladeweg
bereitet seine Kopie weiterhin wie zuvor vor. Bestehende Hostschluesselregeln
gelten weiter; beim Live-Nachweis wurde das Vertrauen zusaetzlich auf
StrictHostKeyChecking=yes und UpdateHostKeys=no begrenzt.

**Verifikation:** 55 gezielte Tests erfolgreich, darunter 22 neue Testmethoden
fuer Parameter, Befehle, Fehlerpfade und isolierte Panel-Rueckrufe.
Die neuen Kernfaelle scheiterten zuvor am Altcode. Pylance fuer die beiden
Anwendungsmodule ohne Fehlerdiagnosen; Signaturaufrufe kompatibel.
Der echte neue Anwendungscode hat mit explizit uebergebener Quell-IP
`192.168.201.2` erfolgreich WSL-SSH und eine rsync-Dateiauflistung gegen
`192.168.201.6` ausgefuehrt. Kein voller Panelstart, kein Internettest,
kein schreibender Transfer und keine Route geaendert.

[Beispielkonfiguration](../bin/win/config.example.toml), [Anleitung](../howto.md)
und [README](../README.md) sind aktualisiert. Die echte lokale config.toml
wurde weder gelesen noch geaendert; zur Aktivierung muss der Nutzer dort
unter `[server]` `wsl_source_ip = "192.168.201.2"` eintragen.
Externe Prueftreiber: `files\validate_wsl_source.py` und
`files\validate_wsl_application_live.py`, Live-Beleg
`files\wsl_application_live_2026-10-16.json` im bisherigen Sitzungsspeicher.
Der fruehere Werkzeuggleichstand von 11:46 Uhr ist historisch; seit diesen
lokalen Codeaenderungen wurde bewusst kein neuer Server-Werkzeugabgleich
ausgefuehrt. E3 selbst bleibt offen. Kein Commit.

## Untersuchung: WSL-Quelladresse am 16.10.2026

Um 12:33 Uhr nach Nutzerhinweis ohne Routenaenderung verifiziert:
WSL hat auf eth1 sowohl `10.10.0.2/16` als auch `192.168.201.2/24`.
Die Route zu `192.168.201.6` waehlt ohne Vorgabe `10.10.0.2`.
Ein ungebundener TCP-Versuch lief erneut in einen Vier-Sekunden-Timeout.

Mit expliziter Quelle `192.168.201.2` funktionierten:

- Ping: zwei Antworten, kein Paketverlust.
- TCP zum SSH-Port: Verbindung und SSH-Banner nach rund 14 ms.
- WSL-SSH mit `-b 192.168.201.2`: authentifizierter lesender Aufruf erfolgreich.
- Echtes WSL-rsync ueber dasselbe gebundene SSH: `--list-only` fuer den
  Werkzeugmerkzettel erfolgreich, kein Upload/Download oder Sync.

Damit ist die Quelladressauswahl als konkrete Ursache der hier beobachteten
WSL-Verbindungsstoerung eingegrenzt. Der Standardweg bleibt unveraendert
gestoert; die erfolgreiche Bindung ist noch **nicht im Panel implementiert**.
Vorgeschlagen ist ein optionales `[server] wsl_source_ip`, das nur dem
WSL-SSH-Aufruf fuer rsync `-b` hinzufuegt, ohne sudo oder globale
Routenaenderung. Automatische Quelladresswahl erst gesondert entscheiden.

Details, Grenzen und Umsetzungsvorschlag:
[Teil E](review-teil-e.md#wsl-quelladressbindung-am-16102026)
und [Gesamtbilanz](review-aenderungsvorschlaege.md#wsl-quelladressbindung-am-16102026).
Externe Nachweise im bisherigen Sitzungsspeicher:
`files\verify_wsl_source_binding.py` und
`files\wsl_source_binding_2026-10-16.json`.
Vorhandener WSL-Schluessel und vorhandene Windows-known_hosts wurden nur
vom SSH-Client genutzt; keine Schluessel-/Hostdatei erzeugt oder geaendert.
Kein Lesen der Geheimkonfiguration, kein Anwendungscode geaendert.

## Lesende Serverpruefung vor der Implementierung

Auf ausdruecklichen Auftrag wurde `192.168.201.6` am 16.10.2026 bis
11:46 Uhr ausschliesslich lesend geprueft. Verbindungsangaben kamen vom Nutzer:
`adminuser`, relativer Repositorypfad `opsi-framework`, vorhandener
SSH-Schluessel `~/.ssh/opsi_paketbau`, Transfer `auto`, Standarddepot.
Die echte lokale Geheimkonfiguration blieb ungelesen.

| Bereich | Verifiziertes Ergebnis |
|---|---|
| Zugang | Windows-SSH erfolgreich, Hostschluesselpruefung aktiviert; keine Schluesselerzeugung oder -kopie. |
| Pfade | Repository `/home/adminuser/opsi-framework`, Build darunter, Depot `/var/lib/opsi/depot`, Paketablage `/var/lib/opsi/repository` vorhanden; `dist` im Serverrepository fehlt. |
| Werkzeuge | Server: Python 3.12.3, GNU tar 1.35, rsync 3.2.7; opsi-cli und opsi-package-manager vorhanden, nicht ausgefuehrt. |
| Werkzeugmerkzettel | Gueltiges Manifest; alle 44 relevanten Werkzeugdateien stimmen zwischen lokalem Stand, Server und Merkzettel per SHA-256 ueberein. Keine fehlenden oder zusaetzlichen relevanten Werkzeugdateien. |
| Produktquellen | Lokal 39, im Serverrepository 33. Sechs nur lokal; bei 27 gemeinsamen Produkten andere Metadaten, darunter 16 mit abweichenden Payload-Dateigroessen. Keine nur serverseitigen Produktverzeichnisse. |
| Altdateikandidaten | Unter den 33 gemeinsamen Produktquellen keine zusaetzlichen oder fehlenden Payload-Dateinamen. Alle dort deklarierten Installer vorhanden. Aktuell kein eindeutig entfernbarer E3-Altbestand nachgewiesen. |
| Transfergrenze | Original-detect_mode waehlt rsync. Lokal WSL-rsync 3.4.1 vorhanden, aber TCP-Verbindungen aus WSL zum Server-Port 22 scheiterten mit No route to host bzw. Timeout. Windows-SSH funktioniert. |

Die Produktabweichungen beweisen einen unterschiedlichen Quellstand, nicht
deren Ursache oder eine fehlerhafte Installation. Installerinhalte wurden
nicht gehasht; gleicher Dateiname und gleiche Groesse beweisen keine
Inhaltsgleichheit. E3 bleibt aufgrund der Offline-Reproduktion offen, ist
aber nicht als derzeit vorhandener produktiver Altbestand nachgewiesen.
Die Auswahl `auto` prueft Werkzeugverfuegbarkeit, nicht Servererreichbarkeit;
ein rsync-Fehler wechselt in sync_up nicht automatisch auf den Archivweg.
Vor einem spaeter freigegebenen Transfer WSL-Erreichbarkeit klaeren oder den
Archivweg ausdruecklich waehlen; noch keine Konfiguration geaendert.

Details und sechs fehlende Produkt-IDs:
[Serverpruefung in Teil E](review-teil-e.md#lesende-serverpruefung-am-16102026)
und [Gesamtbilanz](review-aenderungsvorschlaege.md#lesende-serverpruefung-am-16102026).
Wiederholbarer Prueftreiber und vollstaendige Inventur liegen im
Copilot-Sitzungsordner `ea4f59cc-00bb-48eb-9a11-5ecbcac32389`, unter
`files\inspect_review_server.py` und `files\server_inventory_2026-10-16.json`.

Keine entfernten Dateien angelegt, geaendert oder geloescht, kein Sync,
Build, Installer oder Paketmanagerlauf. Keine Panel-/Starter-/maintenance-
Ausfuehrung, keine neuen Abhaengigkeiten und kein Commit. Die momentane
Inventur ist kein atomarer Snapshot und keine Produkt-/Clientfreigabe.
Der naechste Schritt bleibt die Abstimmung des E3-Verhaltens; ein isolierter
schreibender Servertest braucht eine eigene Freigabe.

## Offline-Fortsetzung vom 16.10.2026

Die beiden Korrekturtranchen vom 15.10.2026 bleiben unveraendert.
Auf Nutzerauswahl wurden am 16.10.2026 offene Befunde weiter geprueft und
dokumentiert, **noch kein Anwendungscode und keine Repositorytests geaendert**.
Ausgangscommit ist `9dd9097`.

| Befund | Neu verifizierter Stand |
|---|---|
| E3, hoch | Reales lokales Entpacken der erzeugten Archive bestaetigt alte Payloads neben neuen, neue Metadaten ohne zugehoerige Installer bei nicht ausgewaehlten Produkten und entfernte Werkzeuge trotz gleichem Merkzettel. |
| D7, mittel | Spaetere Flushfehler bleiben still; selbst nach erstem Flushfehler kann ein Session-Objekt entstehen. Zwei echte Prozesse koennen dieselbe Logdatei waehlen. Die GUI hat bereits eine Warnung fuer None beim Start; der historische Erstbefund war insofern zu weit. |
| D8, hoch | Isolierter echter Tk-Dialog mit verzoegerten Antwortattrappen bestaetigt blockierten Hauptthread bei Suche, Adresspruefung und Probelauf. Die Klartext-Nachpruefung laeuft zusaetzlich erst nach Besitzfreigabe. |

**Messung:** Windows, Python 3.14.7, 59 Prueffaelle erfolgreich, keine Skips:
48 vorhandene Transport-/Logtests sowie elf neue externe Belegproben.
Die elf neuen Proben erwarten den noch fehlerhaften Zustand; gruene
Belegproben bedeuten ausdruecklich **keine Behebung**. Weder voller Testlauf
noch erneuter Generator-/WSL-Test.

Details und konkrete Abnahmekriterien:
[aktuelle Gesamtbilanz](review-aenderungsvorschlaege.md#review-fortsetzung-offene-transfer--log--und-dialogbefunde),
[Teil D](review-teil-d.md#fortsetzung-am-16102026-d7-und-d8) und
[Teil E](review-teil-e.md#fortsetzung-am-16102026-e3).
Der geschuetzte Prueftreiber liegt ausserhalb des Repositories im persistenten
Copilot-Sitzungsordner `ea4f59cc-00bb-48eb-9a11-5ecbcac32389`, unter
`files\verify_remaining_review.py`. Er sperrt Netz und Lesen der echten
Geheimkonfiguration; Archive, Kindprozesslogs und Dialogdaten sind synthetisch.
Die temporaeren Zielverzeichnisse und Kindprozesse wurden aufgeraeumt.

Kein Panelstart, kein Server-/Netzzugriff, kein Build/Installer und keine
Produktdateiaenderung. Kein Commit. Die schon zu Beginn vorhandenen Loeschungen
von `docs/copilot-review-download.md` und `docs/copilot-review-projekt.md`
wurden nicht angefasst.

**Naechster Einstieg:** Die hier verifizierten Punkte sind weiterhin offen,
nicht erneut als neue Fehler zaehlen. Vor Codekorrekturen Nutzerauswahl
einholen. Bei E3 insbesondere Teil-/Vollabgleich und Umgang mit unbekanntem
Zielbestand festlegen; bei D7 das Verhalten ohne funktionierendes Dateilog.
Andere verbleibende Befunde wurden heute nicht neu verifiziert.

## Morgen hier beginnen

1. Diese Datei und die [Gesamtbilanz](review-aenderungsvorschlaege.md#zweite-tranche-auftragsbesitz-vorpruefung-und-teilzustaende)
   lesen. Die Berichte [A](review-teil-a.md), [B](review-teil-b.md),
   [C](review-teil-c.md), [D](review-teil-d.md) und [E](review-teil-e.md)
   enthalten auch historische Erstbefunde. Einen dort beschriebenen Fehler
   nicht ohne Abgleich mit der Umsetzungsbilanz erneut als offen behandeln.
2. Branch, `git status --short` und die letzten Commits kontrollieren.
   Spaetere fremde Aenderungen nicht zuruecksetzen.
3. Den naechsten Arbeitsumfang mit dem Nutzer festlegen. Die drei zuletzt
   ausgewaehlten Schwerpunkte sind umgesetzt und getestet; die unten genannten
   Restpunkte sind keine bereits beauftragte weitere Umsetzung.
4. Einen konkreten Fehler offline reproduzieren, gezielt korrigieren und
   denselben Fall danach pruefen. Keine erneute pauschale Komplettanalyse
   und keine produktiven Aktionen ohne ausdrueckliche Freigabe.

## Erledigt und gespeichert

### Erste Tranche: Korrekturen je Reviewteil

Die folgenden Commits bilden die Ausgangsbasis der zweiten Tranche:

| Teil | Commit | Inhalt |
|---|---|---|
| A | `18870c7` | TOML-Einzelwertaenderung semantisch pruefen und atomar schreiben |
| B | `7e5113a` | Build vorbereiten, alten Stand bei Fehler erhalten, Versionen validieren |
| C | `ef2af7b` | MSU-Uebernahme vorbereiten und Produktanlage gegen fremdes Cleanup absichern |
| D | `7df419f` | Tk-Fehler sichtbar machen, Menues sperren, konfiguriertes no_proxy beachten |
| E | `5f63e30` | Server-IDs, Transport, Entfernen und Paketabruf absichern |

Details, Grenzen und fruehere Messungen stehen in der Gesamtbilanz.

### Zweite Tranche: zuletzt vom Nutzer ausgewaehlte Schwerpunkte

**Panel: eindeutiger Auftragsbesitz**

- Alle schreibenden Dialogaktionen und asynchronen Hauptfensterauftraege
  einschliesslich Start-Werkzeugabgleich erhalten eine Auftragskennung.
- Nur der aktive Besitzer darf freigeben. Fremde, verspaetete und
  kennungslose Abschluesse werden protokolliert verworfen.
- Bereits geoeffnete Dialoge muessen vor der Uebernahme einen Auftrag erwerben.
- Schliessen des Download-Dialogs beendet nicht vorzeitig die Sperre.
  Ergebnisabholung und Abschluss laufen weiter; geschlossene Widgets werden
  nicht mehr aktualisiert.
- Hintergrundausnahmen und Threadstartfehler geben den richtigen Besitzer frei.

Wichtige Stellen: [Hauptfenster](../bin/win/opsi_panel.py),
[Dialogumgebung](../bin/win/panel_widgets.py) und
[Download-Dialog](../bin/win/panel_downloadurl.py).

**Einheitliche fachliche Vorpruefung**

- [Generator](../bin/build/generate.py), [Review](../bin/win/review.py),
  [Download](../bin/win/fetch.py), [Analyse](../bin/win/probe.py) und
  [Uebersicht](../bin/win/panel_status.py) teilen die Konfigurationsvorpruefung.
- Falsche Tabellentypen, ungueltige boolesche Werte und aeussere Leerzeichen
  im Installerpfad werden explizit abgelehnt statt unterschiedlich gedeutet.
- Das Review verwendet den wirksamen Erkennungsmodus des Generators.
  KB-Nummern werden entsprechend normalisiert.
- Eine Analyse gilt nur bei passendem Dateinamen und passender Groesse als
  aktuell. Erforderliche Produktversionen werden nicht aus der Analyse geraten.
- Die [MSU-CLI](../bin/win/msuimport.py) unterstuetzt `--kb`. Zielangaben
  stammen nur aus der ersten Datei oder expliziten Argumenten, nicht
  ersatzweise aus Checkpoints. Explizites KB-Ziel wird nicht durch eine
  abgeleitete Buildnummer ueberstimmt.

**Teilerfolge und unbekannte Zustaende**

- Der [Runner](../bin/win/panel_runner.py) erfasst abgeschlossene Schritte,
  unbearbeitete Produkte und moegliche Serveraenderungen getrennt.
  Bereits erzielte lokale Erfolge bleiben auch bei spaeterem Abbruch sichtbar.
- Unbearbeitete Produkte sind keine behaupteten Erfolge; die CLI liefert
  auch in diesem Fall Exit 1.
- Moegliche Serveraenderungen fuehren nach Teilfehlern zur Statusabfrage.
  Nach ausdruecklichem Abbruch erfolgt stattdessen Cacheinvalidierung ohne
  neue SSH-Verbindung.
- Die [Tabelle](../bin/win/panel_table.py) behaelt bekannte Server-IDs bei
  unbekanntem Stand, aber nicht deren alte Versionsbehauptungen.
- Herstellerfehler zaehlen als unbekannt. Letzte bekannte Versionen bleiben
  mit Fragezeichen sichtbar. Eine versionierte Download-Adresse allein
  beweist keine Aktualitaet.

### Zusaetzlich mitgesicherter vorhandener Arbeitsstand

Auf ausdruecklichen Wunsch, alles zu committen, werden die bereits vorher
vorhandenen Produktaenderungen einschliesslich der neuen Paint.NET-Pruefdatei
separat von den Robustheitskorrekturen gespeichert. Auch der vorhandene
[urspruengliche Review-Prompt](copilot-review-projekt.md) wird aufgenommen.
Diese Produktaenderungen wurden nicht im Rahmen der zweiten Tranche erzeugt.
Die unten genannten Tests sind keine Freigabe ihrer Installer oder
Herstellerdaten.

## Verifizierter Korrektur-Pruefstand vom 15.10.2026

Die letzten Codeaenderungen wurden vor dem Speichern dieser Uebergabe
auf beiden Systemen erfolgreich geprueft. Danach kamen nur Dokumentation
und Git-Sicherung hinzu.

| Umgebung | Ergebnis |
|---|---|
| Windows, Python 3.14 | 670 Tests erfolgreich, keine Skips |
| WSL 2, Ubuntu 24.04.4, Python 3.12.3 | 649 Faelle: 644 erfolgreich, fuenf Windows-spezifische Skips |
| Generator-Selbsttest | Auf beiden Systemen 12/12 Installertypen erfolgreich, Exit 0 |
| Windows-Tk | Zehn isolierte Download-Dialogtests und 14 Tabellentests erfolgreich; kein Panelstart |
| WSL-Bash | Drei reale Buildtests in Wegwerf-Repositories sowie Bash-Syntaxpruefung erfolgreich |
| Weitere Kontrollen | Betroffene Python-Module auf Syntax geprueft; Pylance fuer Panel, Runner und Dialogumgebung ohne Fehlerdiagnosen |

24 neue Regressionstestmethoden sowie angepasste vorhandene Dialogfixtures.
Die konkreten Kernfehler wurden vor der Korrektur reproduziert; neue
API-Tests decken zusaetzlich den eingefuehrten Auftragsvertrag ab.

Wichtige Tests: [Vorpruefung](../tests/test_preflight_safety.py),
[Panel-Sicherheit](../tests/test_panel_safety.py),
[Runner und Depot](../tests/test_depot_list.py),
[Download-Dialog](../tests/test_downloadurl.py) und
[Tabelle](../tests/test_panel_table.py).

Die Zahlen betreffen eine gezielte Auswahl, **nicht** einen vollstaendigen
Lauf von `python -m unittest discover -s tests -q`. Netzwerkzugriffe und
Lesen der echten lokalen Geheimkonfiguration waren im gemeinsamen
Testprozess gesperrt. Der Prueftreiber liegt ausserhalb des Repositories im
persistenten Copilot-Sitzungsordner
`c0e82c9e-bbbf-4690-aa9c-e4c6a7eb1153`, unter
`files\validate_next_tranche.py`. Er enthaelt die Auswahl und Schutzvorkehrungen
fuer Windows und WSL; nicht durch einen ungeschuetzten Discovery-Lauf ersetzen.

Vor dieser Tranche wurde der echte Server ausschliesslich lesend geprueft:
72 Produkte und sieben installierte opsi-client-agent-Zuordnungen wurden
von den bestehenden Parsern korrekt verarbeitet. Windows-SSH funktionierte,
WSL-SSH hatte keine Route zum Server. Das ist kein Build-, Transfer- oder
Installationstest. In der zweiten Tranche gab es keinen Serverzugriff.

## Weiterhin offen

Die folgende Liste ist eine Auswahl der wichtigsten verbleibenden Arbeiten,
keine Aussage, dass alle anderen Erstbefunde bereits behoben sind.

| Bereich | Offener Punkt / Grenze |
|---|---|
| Client, Teil B | Installation, Erkennung, Neustartfortsetzung und Deinstallation brauchen isolierte opsi-Clienttests. Der Nutzer kann diese aktuell nicht bereitstellen; Clientskripte blieben unveraendert. Insbesondere B1-B6/B12 nicht als behoben markieren. |
| Weitere Modell-/Generatorregeln | Abhaengigkeitsrichtung B9 und Herstellerargumentparser B10 bleiben offen. B11 opsi-Literale und B13 Payload-Quellen sind korrigiert; noch keine umfassende gemeinsame Fachvalidierung. |
| TOML, verbleibende Grenzen | Produkt-Schreibwege einschliesslich `set_dependencies`, Blockeditor und Shell-`--bump` abgesichert. Nicht jede gueltige Syntax ist editierbar; sichere Ablehnung bleibt beabsichtigt. Keine Ganzdialog-Transaktion oder echte Mehrprozesssperre. |
| MSU/Produktanlage, Teil C | C7 veraltete Herkunft bei gleicher Groesse bleibt offen. C6 Vorlagenkodierung und C8 Zielwahl, zielgebundene Angaben und Speicherkonsistenz sind korrigiert. |
| Panel, Teil D | D6 Sortierung bleibt offen. D7 Logausfall/Mehrprozesslogs und D8 sind wie oben beschrieben korrigiert. |
| Server, Teil E | E11 paralleles Einspielen nicht korrigiert, auf Nutzerentscheidung niedrig priorisiert: gleichzeitige Panel-/CLI-Auftraege sind im vorgesehenen Betrieb sehr unwahrscheinlich. E3 im oben vereinbarten Archivumfang behoben, aber keine prozess-/transportuebergreifende Schreibsperre. |
| Gesamtpruefung | Vollstaendige Panelbedienung, produktive Transfer-/Buildablaeufe, Clientintegration und vollstaendiger Dokumentationsabgleich stehen aus. |

Priorisierung durch den Nutzer am 16.10.2026: C8 MSU-Zielauswahl hat Vorrang
vor E11. E11 bleibt offen, wird wegen der geringen erwarteten Parallelitaet
aber zurueckgestellt. Zielwahl und Bindung der Formularwerte an genau
diese Datei wurden inzwischen gemeinsam vereinbart und umgesetzt.
Dateierstellungsdatum und SHA256 wurden als moegliche Ergaenzung angesprochen,
nicht als bereits beschlossene Implementierung. MSU-SHA256 aus Begleitdaten
wird schon geprueft; ein Hash belegt Dateiinhalte, nicht die Zielrolle.
Details und Abgrenzung zu C7 in [Teil C](review-teil-c.md).
Die folgenden Nachweise beschreiben den Stand vor der C8-Korrektur:
Das konkrete Nutzerbeispiel KB5129195 mit Build 26200.9457 und falscher
Formular-KB KB5121003 ist inzwischen anhand lokaler Produktmetadaten und
AST-isolierter Originalfunktionen bestaetigt. Die damalige Pruefung lehnt
diesen Mischstand nicht ab. Ein synthetisch hinzugefuegter aelterer
Checkpoint-Kandidat ersetzt ausserdem das bisherige Ziel automatisch.
Keine Produkt-/Anwendungsaenderung durch diese Nachpruefung.
Die historische Metadatenkette ist nun ebenfalls reproduziert: Commit
`432c8bc` vom 16.09.2026 enthaelt erstmals den versionierten Wechsel auf
KB5129195 bei beibehaltener KB5121003. Mit den damaligen Originalfunktionen
erzeugt "neue MSU hinzufuegen, dann alte entfernen" genau dasselbe
vollstaendige JSON; die umgekehrte Reihenfolge erzeugt die korrekte KB.
Speichern und Wiederladen sowie beide Reihenfolgen wurden isoliert geprueft.
Die tatsaechliche historische Klickfolge ist mangels passender Logs nicht
bewiesen. Ablauf und Nachweis stehen in Teil C; die anschliessende
Korrektur ist oben beschrieben.
Ein anschliessender Nutzer-Liveabgleich mit dem Oktoberziel KB5127648
bestaetigt den damaligen Fehler: Datum/Build wechseln korrekt auf
2026.10.13 / 26200.9711, die KB dagegen auf die vorherige MSU KB5129195.
Originalfunktionen vor der Korrektur reproduzieren diese Werte exakt und behalten
zusaetzlich die alte Beschreibung. Die neue Readme enthaelt korrekte
Zielangaben; die gespeicherten Produktdateien blieben unveraendert.
Bei Serveraktionen weiterhin eine gesonderte Freigabe einholen.

## Unveraenderte Arbeitsgrenzen

- Die echte lokale Geheimkonfiguration unter `bin\win\config.toml` niemals
  lesen, ausgeben oder committen. Zulaessige Schluessel stehen in der
  [Beispielkonfiguration](../bin/win/config.example.toml).
- [Panel](../bin/win/opsi_panel.py), den Panelstarter und
  [sync.ps1](../bin/win/sync.ps1) nicht starten: Sie koennen beim Start produktive
  Werkzeuge synchronisieren. Keine maintenance-Werkzeuge ausfuehren.
- Seit der ausdruecklichen Freigabe vom 16.10.2026 sind lesende Zugriffe auf
  `192.168.201.6` erlaubt. Keine Synchronisation, produktive Aenderung oder
  schreibende Testaktion ohne eigene Freigabe. Die Serverfreigabe erlaubt
  keine beliebigen weiteren Netz-/Herstellerabfragen.
  Fuer E3 war zusaetzlich ein isolierter, synthetischer Schreibtest mit
  anschliessender gezielter Bereinigung freigegeben; kein produktiver Abgleich.
- Keine neuen Abhaengigkeiten, kein Wechsel des Produktformats, kein
  pauschaler Umbau und keine neue SHA256-Pflicht.
- Produktdaten sind Beispiele, kein Beweis fuer allgemeines Programmverhalten.
- Bei Rollbackfehlern eine verbliebene Sicherung nicht loeschen. Erst den
  gemeldeten Wiederherstellungspfad pruefen und den alten Stand sichern.
