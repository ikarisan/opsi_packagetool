# Prompt: Code-Review der Download-Funktionalität

Zum Einfügen in GitHub Copilot Chat (VS Code, Modus **Agent** oder **Ask** mit
`#codebase`). Der Prompt steht unter der Linie; alles darüber ist Gebrauchsanweisung.

- Der Prompt nennt den Commit vor dem Umbau (`a70177b`; vor der Bereinigung der
  Git-Historie im Oktober 2026 hieß er `ec9a0e8`). Er funktioniert deshalb vor und nach dem
  Commit der Änderungen.
- Copilot soll **nichts ändern**, nur berichten. Wer Korrekturen will, fordert sie danach
  je Befund einzeln an.
- Der Bericht ist lang. Bei einem Modell mit kleinem Kontext die Teile A bis E einzeln
  abarbeiten lassen („Bearbeite jetzt nur Teil B“).

---

Du bist Reviewer für ein Python-Projekt und prüfst einen frisch umgebauten Teil **gründlich
und misstrauisch**. Ziel sind echte Fehler: falsches Verhalten, Datenverlust, hängende oder
irreführende Zustände, Sicherheitslücken, Lücken in den Tests. Stilfragen interessieren
nicht.

## Das Projekt

Ein Werkzeug, mit dem ein Administrator Softwarepakete für **opsi 4.3** baut. Je Produkt
gibt es `products/<id>/product.toml`. Ein Tk-Fenster (`bin/win/opsi_panel.py`) führt durch
die Schritte *Versionen prüfen → Von URL laden → Analysieren → Bauen*. Alles ist Python mit
**ausschließlich Standardbibliothek** (bewusst, keine Abhängigkeiten), läuft unter Windows,
Kommentare und Meldungen sind deutsch.

## Was zu prüfen ist

Der Teil, der die **Download-Adresse eines Installers ermittelt und die Datei lädt**. Er
wurde gerade aus `versioncheck.py` herausgelöst und umgebaut. Lies zuerst
`docs/download-adressen.md` (Abschnitt „Der Umbau vom 06.10.2026“) und in `howto.md` den
Abschnitt „Download-Adressen, die nicht veralten“ — dort steht, was der Code tun **soll**.

Dann diese Dateien vollständig, nicht nur in Ausschnitten:

| Datei | Rolle |
|---|---|
| `bin/win/downloadurl.py` | **neu.** Regel (`urlPage`, `urlRegex`, `urlPick`), der eine Ablauf `resolve()` = `fetch_page()` + `evaluate()`, Vorschläge (`suggest_regex`, `suggest_page`), Auskunft (`report`) |
| `bin/win/archive.py` | **neu.** Installer aus einem ZIP-Archiv holen (`urlUnpack`) |
| `bin/win/fetch.py` | *Von URL laden*: Adresse ermitteln, neben das Ziel laden, ggf. auspacken (`place()`) |
| `bin/win/panel_downloadurl.py` | Dialog *Download-Adresse einrichten*; Entscheidungen ohne Tk in `prefill()`, `page_hint()`, `plan()` |
| `bin/win/versioncheck.py` | `check()` schreibt `check.json` und ruft `downloadurl.resolve()`; `is_checkable()` |
| `bin/win/ofwhttp.py` | HTTP: `get_text()`, `download()`, `probe_details()`, Proxy |
| `bin/win/newproduct.py` | *Neues Paket anlegen*, Zweig für ZIP-Archive in `create()` und `resolve()` |
| `bin/win/panel_status.py` | Spalte *URL*: `download_state()`, `stale_url_warning()`, `fixed_version_hint()` |
| `bin/win/panel_runner.py` | `step_fetch()`, `step_check()` |
| `bin/win/review.py` | Felder `url*` in `FIELDS`, `URL_TIPS`, `check_field_value()` |
| `tests/test_downloadurl.py`, `tests/test_archive.py`, `tests/test_versioncheck.py` | die Tests dazu |

Was sich geändert hat, zeigt `git diff a70177b` — das ist der Stand vor dem Umbau. Zeigt
`git status` unversionierte Dateien (`downloadurl.py`, `archive.py`, die beiden neuen
Testdateien), stehen sie nicht im Diff; lies sie ganz.

## Regeln, gegen die du prüfst

Das sind Entwurfsentscheidungen. Ein Verstoß dagegen ist ein Befund; die Regeln selbst sind
keiner.

1. **Kein stilles Ausweichen.** Ist `urlRegex` gesetzt, wird die Adresse bei jedem Laden
   neu ermittelt. Scheitert das, ist es ein Fehler — niemals wird ersatzweise die feste
   `[source] url` geladen (das lüde unbemerkt die alte Version).
2. **Geraten wird nicht.** Bei mehreren Kandidaten (Treffer, Dateien im Archiv) wird
   abgebrochen und die Liste genannt, statt einen zu nehmen. Ausnahme ist nur `urlPick`.
3. **Der vorhandene Installer überlebt einen Fehlschlag.** Scheitert Laden oder Auspacken,
   liegt unter `files/` weiter die bisherige Datei, und es bleiben keine Reste liegen.
4. **Eine leere `urlPage` heißt „Antwort von `checkUrl`“** — und nur
   `downloadurl.effective_page()` weiß das. Keine zweite Anfrage, wenn die
   Versionsprüfung die Antwort schon geholt hat; keine Wiederholung einer Anfrage, die
   gerade gescheitert ist (`checked=True`).
5. **Ein Ablauf.** `fetch.py`, `versioncheck.check()` und die Kommandozeile gehen über
   `downloadurl.resolve()`. Nur der Dialog nimmt `fetch_page()` und `evaluate()` einzeln.
6. **Kein Produktwissen im Code.** Nichts darf auf ein bestimmtes Programm zugeschnitten
   sein. GitHub als Plattform ist erlaubt.
7. **Jedes Bedienelement im Fenster hat einen erklärenden Mouse-Over-Text**
   (`env.with_note`).
8. **TLS-Prüfung bleibt an**, Zugangsdaten (Proxy-Kennwort in `bin/win/config.toml`)
   erscheinen in keinem Protokoll und keiner Meldung.

## Teil A — Fehler im Ablauf (`downloadurl.py`, `versioncheck.check()`)

Geh jeden Pfad durch `fetch_page()` und `resolve()` einzeln durch und sag für jeden, was
zurückkommt und wie viele HTTP-Anfragen es kostet:

- `urlPage` gesetzt / leer mit `checkUrl` / leer ohne `checkUrl`
- `{version}` in `urlPage`: Version übergeben / nicht übergeben / Prüfung gescheitert /
  gar keine Prüfadresse
- `answer` übergeben oder nicht, `checked` wahr oder falsch — gibt es eine Kombination, die
  doppelt anfragt, eine veraltete Antwort benutzt oder mit einer alten Version eine alte
  Adresse baut?
- `check()` für ein Produkt nur mit Regel, nur mit `checkUrl`, mit beidem, mit keinem. Was
  steht danach in `check.json`, und kommen `panel_status.download_state()` und
  `panel_runner.step_check()` mit jedem dieser Inhalte zurecht (leere `version`, leere
  `url`, fehlende Schlüssel in alten Dateien)?
- `evaluate()`: Ausdruck ohne Gruppe, mit mehreren Gruppen, mit leerem Treffer; Dubletten;
  `urlPick = "highest"` bei Treffern ohne Zahl oder mit Datum im Pfad; relative Adressen,
  `//host/…`, `&amp;`, `\/` in JSON; Treffer mit `javascript:` oder `file:`.
- Der Kreis `versioncheck` ↔ `downloadurl` wird durch einen Import **in** `check()` gelöst.
  Kann das beim Laden, in den Tests (Module werden dort über `sys.modules` geladen) oder
  unter `pythonw` schiefgehen?

## Teil B — Vorschläge (`suggest_regex`, `suggest_page`, `_name_pattern`, `page_regex`)

- Finde Dateinamen, bei denen `_name_pattern()` einen Ausdruck liefert, der **zu viel**
  trifft (32-Bit- statt 64-Bit-Datei, Beta, Signaturdatei `.msi.asc`, anderer
  Versionszweig) oder **nichts** mehr trifft, sobald die Version eine Stelle mehr hat.
  Probiere u. a. `7z2603-x64.msi`, `Git-2.56.0.2-64-bit.exe`, `python-3.13.9-amd64.exe`,
  `xca-2.9.0-win64.msi`, `paint.net.5.1.12.winmsi.x64.zip`, `LibreOffice_26.8.1_Win_x86-64.msi`,
  `Firefox Setup 156.0.msi`, einen Namen ganz ohne Version.
- Ist jeder Vorschlag ein gültiger regulärer Ausdruck, auch bei Sonderzeichen im Namen
  (`+`, Klammern, Leerzeichen, `%20`)?
- `page_regex()`: Welche üblichen HTML-Schreibweisen findet es nicht? Wo trifft es etwas,
  das keine Adresse ist?
- `suggest_page()` / `github_release_api()` / `is_github_release_api()` /
  `github_check_settings()`: GitHub Enterprise, `www.github.com`, Repository-Namen mit
  Punkt, Adressen mit `/releases/latest/download/…`, abschließender Schrägstrich.

## Teil C — Laden und Auspacken (`fetch.py`, `archive.py`, `ofwhttp.download()`, `newproduct.py`)

- Verfolge `fetch_product()` für: gewöhnliche MSI; ZIP mit genau einer MSI; ZIP mit zwei;
  ZIP ohne passende Datei; kaputtes oder verschlüsseltes ZIP; `urlUnpack` gesetzt, aber
  kein ZIP; Abbruch mitten im Download; Ziel gerade geöffnet (Windows sperrt die Datei);
  Zielordner fehlt. Bleibt in jedem Fall Regel 3 gewahrt? Bleibt die Zwischendatei
  `files/~<name>` oder eine `.part` irgendwo liegen — und landete sie dann in einem Paket?
- `archive.extract()` bricht bei mehr als `MAX_MEMBER_BYTES` (4 GB) ausgepackter Größe
  ab. Lässt sich die Grenze umgehen, bleibt beim Abbruch etwas liegen, und ist das
  heruntergeladene Archiv selbst (über `ofwhttp.download()`) irgendwo begrenzt?
- `archive.is_plain_zip()` prüft nur die ersten vier Bytes. Welche ZIP-Dateien erkennt es
  nicht (leeres Archiv, ZIP64, vorangestellte Daten), und ist das jeweils richtig so?
- Pfade im Archiv: `../`, absolute Pfade, Backslashes, Namen in CP437, gleichnamige
  Dateien in verschiedenen Ordnern. `extract()` schreibt nur an `dest` — stimmt das?
- `newproduct.create()` mit ZIP als Adresse und als Datei: Aufräumen bei jedem Fehler,
  `download.zip` im Produktordner, Verhalten bei mehreren Installern.
- `ofwhttp`: Weiterleitungen auf `http://` oder andere Schemata, `Content-Length` fehlt,
  `text/html` unter einem Installer-Namen, sehr große Seite bei `get_text()` (Grenze
  `max_bytes`), gzip-Bombe, Zeitüberschreitung, Wiederholungen.

## Teil D — Dialog und Anzeige (`panel_downloadurl.py`, `panel_status.py`, `review.py`)

- `prefill()`, `page_hint()`, `can_add_check()`, `plan()`: Suche Eingaben, bei denen
  `plan()` eine Regel schreibt, die danach nicht auflösbar ist, eine vorhandene
  Prüfadresse überschreibt, einen vorhandenen Schlüssel stehen lässt, der geleert gehört,
  oder leere Zeilen in eine `product.toml` schreibt, die den Schlüssel nie hatte.
- Im Fenster: Kann ein veralteter Seiteninhalt ausgewertet werden (Feld geändert, dann
  *Adresse ermitteln* oder *Übernehmen*)? Was passiert bei Doppelklick, während eine
  Anfrage läuft (die Aufrufe blockieren den Tk-Hauptfaden)? Schließen des Fensters
  währenddessen? Ausnahmen in Tk-Rückrufen sind unter `pythonw` unsichtbar — wo kann
  eine entstehen?
- Der Haken „auch als Versionsprüfung eintragen“ schreibt `checkRegex = v?([0-9.]+)`.
  Für welche üblichen Tag-Schreibweisen liefert das eine falsche Version
  (`RELEASE.2.9.0`, `26.03`, `v2.56.0.windows.2`, `release-1.2.3`, `1.2.3-rc1`)? Was sieht
  der Benutzer dann?
- `download_state()`: Zeigt die Spalte ↻ „alles in Ordnung“, obwohl die Regel noch nie
  geprüft wurde oder `check.json` von vor einer Änderung der Regel stammt?
- Ein Ausdruck vom Benutzer läuft über bis zu 8 MB fremden Text. Bewerte das Risiko
  katastrophalen Rücksetzens (ReDoS) bei den **vorgeschlagenen** Ausdrücken und sag, ob
  das Fenster dabei einfriert.

## Teil E — Tests und Doku

- Führe aus und berichte das Ergebnis: `python -m unittest discover -s tests -q` und
  `python bin/build/generate.py --selftest`.
- Welche der oben genannten Fälle haben **keinen** Test? Nenne die zehn wichtigsten
  fehlenden Tests als fertige Testnamen mit einem Satz, was sie prüfen.
- Gibt es Tests, die nichts beweisen (prüfen nur die Attrappe), die ins Netz gehen, die
  von der Reihenfolge abhängen oder einen globalen Zustand (`ofwhttp.get_text`, `ROOT`,
  `sys.modules`) nicht zurückstellen?
- Stimmen `howto.md`, `README.md` und `docs/download-adressen.md` mit dem Code überein?
  Nenne jede Stelle, die etwas anderes behauptet, als der Code tut.

## Was du nicht tun sollst

- **Nichts ändern**, keine Dateien schreiben, nichts committen.
- **`bin/win/opsi_panel.py` und `opsi_panel.pyw` nicht starten** — das Fenster gleicht beim
  Start Werkzeuge mit einem produktiven Server ab. Die Tests brauchen kein Fenster.
- Keine Anfragen ins Netz; die Tests kommen ohne aus.
- `bin/win/config.toml` nicht lesen und nicht ausgeben (kann ein Kennwort enthalten).
- Keine Vorschläge, die eine Abhängigkeit einführen (`requests`, `beautifulsoup4`, …) oder
  die TLS-Prüfung abschalten.
- Keine Stil-, Namens- oder Formatierungsbefunde, kein „könnte man auch so schreiben“.

## Form des Berichts

Auf Deutsch. Zuerst eine Zeile Gesamturteil. Dann die Befunde, **schwerster zuerst**, jeder
so:

```
[Schwere] datei.py:Zeile — Kurztitel
Was passiert: konkrete Eingabe oder Zustand → falsches Ergebnis.
Beleg: der betroffene Code in zwei, drei Zeilen, und warum er das tut.
Sicherheit des Befunds: bestätigt (nachvollzogen oder ausgeführt) / plausibel (nur gelesen).
Vorschlag: die kleinste Änderung, die es behebt.
```

Schwere: **kritisch** (Datenverlust, falsches Paket, Sicherheitslücke), **hoch** (falsches
Verhalten im normalen Gebrauch), **mittel** (falsch in einem Randfall), **niedrig**
(irreführende Meldung, toter Code).

Danach drei kurze Listen: *Geprüft und in Ordnung* (damit sichtbar ist, was du wirklich
angesehen hast), *Nicht geprüft* (und warum), *Fehlende Tests*.

Behaupte nichts, was du nicht im Code gesehen hast. Wenn du eine Stelle nicht verstehst,
frag oder schreib es unter *Nicht geprüft* — rate nicht.
