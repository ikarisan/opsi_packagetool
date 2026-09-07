# Windows-11-Kumulativupdates

Stand: September 2026. **Der Installertyp `msu` und das Produkt stehen, gelaufen ist
es auf echter Hardware noch nicht.**
Diese Notiz hält fest, warum das Paket anders gebaut ist als jedes andere in diesem
Repository, was entschieden ist und was der erste Lauf auf echter Hardware noch klären
muss.

Geltungsbereich: Windows 11 25H2 x64, kumulative Updates (LCU) aus dem Microsoft Update
Catalog, heruntergeladen mit `win11-offline-updater`. Die Clients haben kein Internet;
Windows Update ist deshalb kein Weg.

---

## Der Punkt, an dem der ganze Entwurf hängt

Ein Kumulativupdate **wirkt nicht in dem Lauf, in dem es eingespielt wird.**
`DISM /Add-Package` legt es ab, angewendet wird es beim nächsten Start, vor der
Anmeldung. Bis dahin meldet Windows unverändert den alten Build.

Daraus folgen drei Dinge, und sie erklären fast jede Besonderheit dieses Typs:

1. **Die Nachverifikation des Frameworks kann im selben Lauf nicht greifen.** Ein Vergleich
   direkt nach dem Aufruf würde jede erfolgreiche Installation als Fehlschlag ausweisen.
   Dasselbe Problem wie beim Dell-DUP (siehe [dell-bios.md](dell-bios.md)) — hier aber mit
   einer Lösung statt eines Verzichts.
2. **Ohne Neustart ist der Client nicht gepatcht.** Ein abgelegtes Update ist kein
   harmloser Zwischenzustand: der Rechner steht auf `RebootPending`, andere opsi-Pakete mit
   `reboot_policy=strict` verweigern solange die Arbeit, und die Sicherheitslücke ist offen.
   Das Log sagt das ausdrücklich.
3. **Ein abgelegtes Update kann beim Anwenden still zurückrollen** (`0x800F0922`,
   „staged but never installed"). Genau dieser Fall ist der Grund für den zweistufigen
   Aufbau — ohne ihn bräuchte es ihn nicht.

## Warum DISM und nicht wusa.exe

Drei Gründe, in der Reihenfolge ihres Gewichts:

**1. Nur DISM löst die Checkpoint-Kette auf.** Seit Windows 11 24H2 kann ein
Kumulativupdate ein Vorgänger-Update voraussetzen. Microsoft in der DISM-Referenz:

> To install these checkpoint cumulative updates, call `/Add-Package` with the target
> cumulative update. The folder from `-PackagePath` will be used to discover and install one
> or more checkpoints as needed. Only the target cumulative update and any prerequisite
> checkpoint cumulative updates should be in the `-PackagePath` folder.

Deshalb der Typschlüssel `copy_source_dir`: bei `msu` kommt das **ganze**
`products/<id>/files/` ins Paket, nicht nur die eine Datei aus `[source] installer`. Wer
einen Checkpoint braucht, legt ihn einfach dazu. Umgekehrt gilt: dort darf nichts liegen,
was nicht dazugehört — DISM zöge es als Kandidaten heran. Das Fenster *MSU-Update verwalten*
macht das sichtbar: seine Dateiliste ist genau der Inhalt von `files/`.

**2. `wusa /quiet` ist für die Deinstallation abgekündigt.** Microsofts Begründung ist
einleuchtend: stilles Entfernen von Updates wäre ein Werkzeug für Schadsoftware. Verwiesen
wird auf `DISM /Remove-Package`.

**3. `/Add-Package` nimmt `.msu` auf einem laufenden System** — ab Windows 11 21H2. Für
ältere Windows bliebe nur der Weg über ein Offline-Image; hier kein Hindernis.

## Warum LCUVer und nicht UBR

Naheliegend wäre, den Patchstand aus `CurrentBuild` + `UBR` unter
`HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion` zu bilden. Das ist falsch.

`UBR` kann **höher** stehen als der tatsächliche Kernel, wenn eine Updatesequenz abgebrochen
ist. Dokumentiert ist genau der Fall, um den es hier geht: `UBR` = 8246, `LCUVer` =
`10.0.26100.6899`, `ntoskrnl.exe` = 10.0.26100.6899. Ein Nachweis über `UBR` hätte dem
Update bescheinigt, angekommen zu sein — obwohl es zurückgerollt war.

`LCUVer` stammt von dem Kumulativupdate, das zuletzt *wirklich* durchgelaufen ist. Die
Erkennung nimmt ihn und protokolliert zusätzlich die Dateiversion von `ntoskrnl.exe` als
Gegenprobe. Fehlt `LCUVer` (ältere Systeme), gibt es die Rückfallebene über
`CurrentBuild` + `UBR` — mit einer Warnung im Log, dass der unzuverlässigere Weg genommen
wurde.

Verglichen wird gegen `[detect] targetBuild` aus `product.toml`, **nicht** gegen
`$ProductVersion$`. Die Produktversion ist das Erscheinungsdatum (`2026.06.09`) — was opsi
zwischen zwei Ausgaben vergleicht. Die Buildnummer (`26200.8655`) ist, was der Client am
System nachsieht. Zwei Skalen, zwei Felder.

---

## Der Ablauf

```
Lauf 1  (Merker Stage leer)
  Preflight      64 Bit, min_os_build, minSpaceMB, ausstehender Neustart
  Erkennung      LCUVer < targetBuild ?   nein -> uebersprungen, fertig
  copy_to_local  Pflicht (siehe unten)
  DISM /Online /Add-Package ...   -> Exitcode 0 oder 3010
  Merker         Stage="awaiting-reboot", TargetBuild=..., Attempt=1
  Neustart       ExitWindows /ImmediateReboot
                 -> ActionRequest bleibt stehen

Lauf 2  (Merker Stage="awaiting-reboot", laeuft nach dem Neustart von selbst)
  Erkennung      LCUVer >= targetBuild ?
     ja      ->  Merker Stage="done", Erfolg
     nein    ->  steht noch ein Neustart aus und Attempt < 2 ?
                    ja   -> Attempt=2, noch einmal neu starten
                    nein -> Fehlschlag mit Verweis auf CBS.log
```

Der Unterschied, auf dem das beruht: `ExitWindows /Reboot` beendet das Skript regulär, opsi
verbucht das Produkt als erledigt und der ActionRequest ist weg.
`ExitWindows /ImmediateReboot` bricht das Skript ab und **lässt den ActionRequest stehen** —
opsi-script nimmt es nach dem Neustart wieder auf. Das ist Lauf 2. Gesteuert wird es über
den Typschlüssel `reboot_style`.

**Gegen eine Neustartschleife wirken zwei Bremsen:** `Attempt` deckelt bei 2, und ein
Fehlschlag in Lauf 2 räumt den ActionRequest ohnehin ab und stellt das Produkt rot.

Zwei Prüfungen des Preflights sind in Lauf 2 ausgesetzt, beide aus demselben Grund — dort
wird nichts mehr installiert, sondern nur nachgesehen:

* der Platzbedarf (`minSpaceMB`), denn ausgerechnet der Platz ist jetzt belegt,
* der ausstehende Neustart bei `reboot_policy=strict`, denn er stammt vom eigenen Update.

## Neustart: zwei Listen, zwei Bedeutungen

| Feld in `product.toml` | Bedeutung |
|---|---|
| `install.blockingProcesses` | *installiere gar nicht erst.* Bei einem Betriebssystem-Update leer — nichts hindert es. |
| `install.rebootBlockingProcesses` | *starte nicht von allein neu.* Sticht jede `reboot_policy`. |

Läuft ein Prozess der zweiten Liste, unterbleibt der Neustart, und zwar unabhängig davon,
was `reboot_policy` sagt. Der Grund steht namentlich im Log („Neustart unterbleibt, weil
OUTLOOK läuft"). Ein unangekündigter Neustart über einem offenen Dokument kostet Arbeit,
nicht nur Zeit.

Die Erweiterung ist typunabhängig — `delldup` hat davon genauso etwas.

**Der Preis dieser Entscheidung**, ausdrücklich: das Update ist dann abgelegt, aber nicht
angewendet. Bis zum nächsten Neustart ist der Client **nicht** gepatcht, und Lauf 2 findet
erst dann statt. Das Log warnt in diesem Fall deutlich.

## Die lokale Kopie ist hier Pflicht, nicht Geschmack

Zwei Gründe:

1. Microsoft dokumentiert `0x800F0922`, wenn eine `.msu` von einer Netzwerkfreigabe
   eingespielt wird. Behoben ist das mit KB5079391 (März 2026) — nicht auf jedem Client.
2. Eine mehrere Gigabyte große Installation über SMB ist auch ohne diesen Fehler keine gute
   Idee.

Deshalb steht in `product.toml` unter `[property_defaults]` der Wert
`copy_to_local = "true"`. `$CopySpaceMB$` wird beim Bauen aus der Summe **aller** Dateien
in `files/` berechnet, plus 50 MB oder 10 Prozent — je nachdem, was mehr ist. Die frühere
feste Reserve von 50 MB reichte für einen 60-MB-Installer, nicht für ein Update dieser
Größenordnung.

## Größe

`windows11.0-kb5094126-x64.msu` = **5 111 500 010 Byte**. Das ist kein Ausreißer: die
25H2-Kumulativupdates tragen seit Anfang 2026 rund 3 GB MSIX-Nutzlast für On-Device-KI mit.

Folgen an vier Stellen:

* **Depot** — 5 GB je Ausgabe und Monat.
* **`opsi-makepackage`** — braucht entsprechend Platz im Temp-Verzeichnis
  (`--temp-directory`, Vorgabe `/var/lib/opsi/tmp`). zstd auf bereits komprimierten Inhalt
  bringt fast nichts; die Zeit geht trotzdem drauf.
* **`minSpaceMB`** — die Framework-Vorgabe 500 ist hier grotesk zu niedrig. Gerechnet wird
  mit Dateigröße mal drei, mindestens 20 GB: die lokale Kopie plus Arbeitsraum für den
  Komponentenspeicher.
* **Netzlast** — 5 GB je Client. Siehe unten.

## Netzlast — ungelöst

5 GB je Client und Monat vom Depot. Das ist ein reales Problem und mit diesem Typ nicht
gelöst.

Ein Teil davon ist dem Offline-Weg inhärent: Windows Update lädt von einem 4-GB-Paket oft
nur ~1,7 GB, weil es vorher prüft, was auf *diesem* Gerät anwendbar ist. Eine `.msu` kennt
diese Auswahl nicht — sie wird vollständig übertragen. Das kann kein Paketbau wegoptimieren.

Was im Rahmen des Machbaren liegt, in der Reihenfolge, in der es zu prüfen wäre:

1. **Zeitliche Staffelung.** Clientgruppen, wochenweiser Ausrollplan. Kostet nichts und löst
   den Gleichzeitigkeitsengpass — der ist der eigentliche, nicht die Gesamtmenge.
2. **opsi-WAN/VPN-Erweiterung** (kostenpflichtiges Modul). Der `cache_service` in
   `opsiclientd.conf` lädt Produkte im Hintergrund vor, `cache_max_bandwidth` drosselt.
   Achtung auf `product_cache_max_size` — die Vorgabe ist für ein 5-GB-Produkt zu knapp.
3. **Depot je Standort.** `opsi-build.sh --depot` unterstützt das bereits; über die
   Fernstrecke gehen die 5 GB dann einmal statt je Client.
4. **Von zsync ist wenig zu erwarten.** Die `.opsi.zsync`-Datei hilft beim Depot-Abgleich,
   aber eine `.msu` ist bereits komprimiert — zwei Ausgaben haben kaum nutzbare
   Gemeinsamkeiten.

---

## Exitcodes

Was gesichert ist:

| Code | Bewertung im Framework |
|---|---|
| 0 | ok |
| 3010 | reboot — *der Normalfall* |
| 2 | fatal — Datei nicht gefunden |
| 50 | fatal — DISM kann dieses System nicht bedienen |
| 87 | fatal — ungültige Kommandozeile (Fehler im Paket, nicht am Client) |
| 1726 | fatal — parallele Wartung läuft (Windows Update, TrustedInstaller) |
| 3017 | fatal — voriger Vorgang nicht abgeschlossen, Client braucht erst einen Neustart |

**Noch zu messen:** DISM gibt Fehler jenseits dieser Liste als HRESULT zurück
(`0x800F081E` = `CBS_E_NOT_APPLICABLE`, `0x800F0922`). Welche Dezimaldarstellung davon bei
`getLastExitCode` ankommt — vorzeichenbehaftet oder nicht — ist unbekannt. Der Rohwert wird
protokolliert; `Sub_ofw_explain_exitcode` bekommt die Deutung nach dem ersten echten Lauf.

Der Fall „ist schon installiert" landet bewusst **nicht** hier: er fällt eine Stufe früher,
in `Sub_ofw_decide_by_build`, über den Vergleich der Buildnummer. Damit hängt nichts an
einem mehrdeutigen HRESULT.

## Deinstallation: bewusst ein Fehlschlag

`control.toml` bekommt immer ein `uninstallScript`; ein Kumulativupdate lässt sich damit
aber nicht sinnvoll entfernen. `uninstall.opsiscript` bricht deshalb mit Begründung ab,
statt Erfolg zu melden — im Sinne des Grundsatzes aus `README.md`, dass ein Paket niemals
`installed` (oder hier: `not_installed`) melden darf, wenn nichts geschehen ist.

Von Hand ginge es so, mit der Warnung, dass der Client danach ungepatcht ist:

```
DISM /Online /Get-Packages
DISM /Online /Remove-Package /PackageName:Package_for_RollupFix~31bf3856ad364e35~amd64~~26200.8655.1.10
```

---

## Monatliche Routine

**Schritt 1 — laden**, auf dem angebundenen Rechner:

```bash
.\Get-Win11OfflineUpdates.ps1 -Os 25h2
```

**Schritt 2 — übernehmen**, im Panel unter *MSU-Update verwalten* (Knopfleiste oder
Menü *Produkt*).

Das Fenster zeigt die Dateien, die zum Paket gehören sollen. *Hinzufügen* wählt eine oder
mehrere `.msu`; genau eine davon ist das **Ziel**, weitere gelten als Checkpoint-Updates.
Vorbelegt ist die größte Datei, änderbar über *Als Ziel markieren*.

Wichtig: **die Liste beschreibt den Zielzustand**, nicht nur Zugänge. Was du dort
entfernst, wird auch in `products/<id>/files/` entfernt. Das ist Absicht — eine
übriggebliebene `.msu` vom Vormonat würde DISM als Checkpoint-Kandidaten heranziehen.

Drei Felder sind auszufüllen — normalerweise füllen sie sich von selbst.

### Woher die Angaben kommen

Es gibt drei Quellen. Sie werden in dieser Reihenfolge befragt:

| Rang | Quelle | Liegt | Enthält |
|---|---|---|---|
| 1 | `version.json` | neben der `.msu` | alles, falls vorhanden (Format unten) |
| 2 | `readme.md` | neben der `.msu` | Titel mit Buildnummer, KB, Erscheinungsdatum, SHA256, Größe, Signaturstatus |
| 3 | `manifest.json` | zentral, ein Lauf des Fetchers | dasselbe, plus gepflegter Produktname und `productId` |

Bei einem **bereits angelegten** Produkt kommen die Felder aus dem Produkt selbst: aus
seiner `product.toml` und der `version.json`, die beim Übernehmen daneben abgelegt wird.
Du kannst also ein Produkt öffnen, ohne eine Datei zu wählen, und siehst seinen Stand.

Fügst du dann eine neue `.msu` hinzu, gewinnen deren Angaben — schließlich bringt ein
neues Update eine neue Version und Buildnummer mit. Was du von Hand eingetippt hast,
bleibt dagegen stehen. Die neu hinzugefügte Datei wird zugleich zum **Ziel**; sonst
beschrieben Version und Buildnummer das neue Update, während das Ziel noch auf das alte
zeigte. Genau dieser Widerspruch wird zusätzlich geprüft: nennt die Begleitdatei der
Zieldatei einen anderen Build als das Formular, bleibt *Übernehmen* gesperrt.

Die `readme.md`, die der Fetcher zu jedem Update ablegt, reicht allein aus. Ihr Titel
trägt die Buildnummer:

```
# 2026-06 Cumulative Update for Windows 11, version 25H2 ... (KB5094126) (26200.8655)
```

**Warum die Begleitdatei Vorrang hat und nicht das zentrale Manifest:** eine `manifest.json`
beschreibt einen bestimmten *Lauf* des Ladewerkzeugs, die `readme.md` dagegen die Datei,
die danebenliegt. Beobachtet wurde genau der Fall, in dem das den Unterschied macht — zwei
Downloads derselben KB-Nummer, gleiches Datum, gleicher Build, aber:

| | zentrale `manifest.json` | lokale `readme.md` |
|---|---|---|
| Größe | 5 111 500 010 | 3 032 505 601 |
| SHA256 | `7A1E9EC5…` | `93078133…` |

Auf der Platte lag die 3-GB-Fassung. Hätte die zentrale Datei gewonnen, wäre die Übernahme
mit „Prüfsumme stimmt nicht" abgebrochen und die Kopie gelöscht worden — bei einer
einwandfreien Datei. Die einzigen Ausnahmen von dieser Regel sind Anzeigename und
Produkt-ID: die kennt nur das Manifest, die `readme.md` führt dort bloß ihre Kategorie.

Findet sich keine der drei Quellen — etwa bei einer von Hand aus dem Update-Katalog
geladenen Datei —, bleiben die Felder leer und werden getippt. *Übernehmen* bleibt
gesperrt, solange etwas fehlt oder die Form nicht stimmt; der Grund steht darunter im
Klartext. **Geraten wird nichts**: ein Zahlendreher in der Buildnummer fiele beim Bauen
nicht auf, sondern erst auf jedem Client, und zwar nach dem Neustart.

Nennt die Begleitdatei einen Signaturstatus, der nicht `Valid` lautet, steht das als
Warnung im Protokoll. Auf einem Rechner ohne Internet bedeutet `UnknownError` in aller
Regel nur, dass die Sperrliste nicht abgefragt werden konnte — es ist ein Hinweis, kein
Abbruchgrund.

### version.json

Der Vorteil gegenüber der `readme.md` ist nicht der Inhalt, sondern die Haltbarkeit: eine
Markdown-Tabelle auszuwerten geht so lange gut, wie ihre Spalten gleich bleiben.

Diese Datei entsteht an zwei Stellen. Der Fetcher kann sie neben die `.msu` legen — das
Format unten ist genau dafür da. Und beim Übernehmen wird sie **im Produktverzeichnis**
geschrieben, normalisiert und unabhängig davon, aus welcher Quelle die Angaben kamen:

```
products/win11-25h2-cumulative/
    product.toml
    probe.json
    version.json      <- hier, neben der product.toml
    files/
        windows11.0-kb5121003-x64.msu
```

Bewusst **nicht** in `files/`: dieses Verzeichnis wandert bei `type = "msu"` vollständig
ins Paket (`copy_source_dir`) und damit auf jeden Client. Metadaten haben dort nichts
verloren.

Diese Datei wird **versioniert** — als dritte neben `product.toml` und `probe.json`. Der
Grund: die `.msu` selbst ist für git zu groß, und damit ist die `version.json` das
Einzige, was später noch belegt, *welche* Datei einmal eingespielt wurde.

Damit das auch dann trägt, wenn die `.msu` längst im Produkt liegt und keine Begleitdatei
mehr daneben steht, werden fehlende Angaben nachgetragen:

| Feld | Woher, wenn es niemand mitbringt |
|---|---|
| `files[].sha256` | **wird berechnet.** Rund 13 Sekunden für 5 GB, und nur einmal — danach steht der Wert in der Datei |
| `files[].size` | aus der Datei |
| `kb` | aus dem Dateinamen der Zieldatei (`windows11.0-kb5121003-x64.msu` → `KB5121003`) |
| `files[].signature` | **bleibt leer** |
| `description` | bleibt leer |

Der Signaturstatus wird bewusst *nicht* nachgerechnet. Er ist eine Aussage über den
Moment des Herunterladens auf einem Rechner **mit** Internetzugang. Ihn hier erneut zu
prüfen, wo keine Sperrliste erreichbar ist, ersetzte einen aussagekräftigen Wert durch
`UnknownError` — und damit eine Information durch ihr Gegenteil.

```json
{
  "kb":          "KB5094126",
  "releaseDate": "2026-06-09",
  "targetBuild": "26200.8655",
  "name":        "Windows 11 25H2 - Kumulatives Update",
  "description": "June 9, 2026-KB5094126 (OS Builds 26200.8655 and 26100.8655)",
  "productId":   "win11-25h2-cumulative",
  "files": [
    { "name":      "windows11.0-kb5094126-x64.msu",
      "sha256":    "93078133CA4632B953A8245A5D071C3E22504726AC0687A42F65AEB5248D71EF",
      "size":      3032505601,
      "signature": "Valid / Microsoft" }
  ]
}
```

Alle Felder sind freiwillig; was fehlt, wird aus `readme.md` oder dem Manifest ergänzt.
Jedes Feld hier hat eine Wirkung — es steht keines auf Vorrat in der Liste:

| Feld | Wirkung | Fehlt es, dann … |
|---|---|---|
| `targetBuild` | `[detect] targetBuild`. **Der wichtigste Wert überhaupt** — daran entscheidet der Client, ob das Update nötig ist, und daran weist er nach dem Neustart nach, dass es ankam | muss von Hand eingetippt werden |
| `releaseDate` | wird zu `[source] version` als `JJJJ.MM.TT` — das, was opsi zwischen zwei Ausgaben vergleicht | muss von Hand eingetippt werden |
| `files[].name` | ordnet die übrigen Angaben der richtigen Datei zu; nötig, sobald mehrere `.msu` im Ordner liegen (Checkpoints) | die Datei-Angaben greifen nicht |
| `files[].size` | wird **vor** dem Kopieren geprüft. Ein abgebrochener Download fällt so in einer Sekunde auf statt nach mehreren Gigabyte | keine Frühprüfung |
| `files[].sha256` | wird **nach** dem Kopieren geprüft | die Kopie bleibt ungeprüft (Hinweis im Protokoll) |
| `name` | `[product] name` beim erstmaligen Anlegen | Kategorie aus der `readme.md`, sonst der Produktname |
| `description` | `[product] description` beim erstmaligen Anlegen | bleibt leer |
| `productId` | wählt das Zielprodukt im Fenster vor | muss ausgewählt oder eingetippt werden |
| `files[].signature` | löst die Warnung aus, wenn der Status nicht `Valid` lautet | keine Warnung |
| `kb` | nur Protokoll und Anzeige | wird aus dem Dateinamen gelesen |

**Nicht gebraucht** und deshalb bitte nicht mitschleppen: Catalog-GUID, Changelog-Adresse,
Architektur, Zielprodukt, Downloadzeitpunkt. Die Architektur steckt bereits im Dateinamen,
und `min_os_build` wird aus der Zahl vor dem Punkt in `targetBuild` gebildet
(`26200` = 25H2).

Danach werden die Dateien kopiert (mit SHA256-Prüfung, soweit das Manifest sie kennt),
`product.toml` geschrieben oder aktualisiert und das Produkt gleich analysiert. Bei 5 GB
dauert das einige Minuten; der Fortschritt steht im Protokollfenster.

Bei einem **vorhandenen** Produkt werden nur `[source] installer`, `[source] version` und
`[detect] targetBuild` ersetzt. Prozessliste, Platzbedarf und Properties bleiben so, wie
du sie eingestellt hast.

**Schritt 3** — im Panel: *Hochladen* → *Paket bauen*. Die Paketversion erhöht
`opsi-build.sh --bump`.

Dasselbe geht auch ohne GUI:

```bash
python bin/win/msuimport.py --list
python bin/win/msuimport.py --produkt win11-cumulative_25h2 \
    D:/updates/windows11.0-kb5094126-x64.msu
```

---

## Was der erste Lauf auf echter Hardware klären muss

Nichts davon lässt sich ohne einen Windows-Client entscheiden:

1. **Welchen Zahlenwert `getLastExitCode` für die DISM-HRESULTs liefert.** Danach die
   Tabelle oben und `Sub_ofw_explain_exitcode` ergänzen.
2. **Ob `LCUVer` auf den 25H2-Clients gesetzt ist.** Wenn nicht, greift die Rückfallebene —
   dann ist im Log zu vergleichen, ob `CurrentBuild`+`UBR` und `ntoskrnl.exe`
   übereinstimmen.
3. **Wie lange `DISM /Add-Package` mit der 5-GB-Datei braucht** und ob dabei ein Zeitlimit
   von opsi greift.
4. **Ob nach dem Neustart ein zweiter nötig ist.** Dafür ist `Attempt` bis 2 vorgesehen;
   ob es gebraucht wird, zeigt erst der Betrieb.
5. **Ob `/LogPath` mit Anführungszeichen um den Pfad zurechtkommt.** Dieselbe offene Frage
   wie bei `/l=` des Dell-DUP.

**Der Probelauf gehört zuerst mit dem kleinen Fall gemacht.** Das .NET-Rollup
(`KB5087051`, 96 MB) benutzt denselben Typ und denselben Weg, ist aber in Minuten durch
statt in Stunden. Ein Vorbehalt dabei: ein .NET-Update ändert die **Windows**-Buildnummer
nicht, `targetBuild` gibt es dafür also nicht — die Vorbelegung bleibt dort leer.
Für einen reinen Ablauftest lässt sich der Wert von Hand auf den aktuellen Build des
Testclients setzen; für ein echtes .NET-Produkt braucht es später einen eigenen
Erkennungsweg (Registry `Release`-Wert unter `NDP\v4\Full`).

## Nicht Teil davon

* **Defender-Signaturen** — anderer Rhythmus (täglich statt monatlich), gehören in ein
  `alwaysScript`, nicht hierher.
* **Enablement-Paket 24H2→25H2** und **Voll-Upgrade 23H2→24H2** — Feature-Updates mit
  eigener Mechanik, kein Servicing.
* **Automatisches Nachladen der Checkpoints.** Das Framework verarbeitet mehrere `.msu`,
  aber niemand füllt sie automatisch ein. Ob das je auftritt, hängt daran, wie lückenlos
  bisher gepatcht wurde.
* **Akku-/Netzteilprüfung.** Für ein Kumulativupdate nicht kritisch — anders als beim
  BIOS-Flash.

---

## Quellen

* [DISM Operating System Package Servicing Command-Line Options][dism] — `/Add-Package`,
  `.msu` online ab Windows 11 21H2, Checkpoint-Abschnitt
* [Checkpoint cumulative updates and the Microsoft Update Catalog][checkpoint]
* [Description of the Windows Update Standalone Installer][wusa] — `wusa.exe`, Exitcodes
* [WAN/VPN-Erweiterung][wan] — `cache_service`, `cache_max_bandwidth`

[dism]: https://learn.microsoft.com/en-us/windows-hardware/manufacture/desktop/dism-operating-system-package-servicing-command-line-options
[checkpoint]: https://learn.microsoft.com/en-us/windows/deployment/update/catalog-checkpoint-cumulative-updates
[wusa]: https://support.microsoft.com/en-us/topic/description-of-the-windows-update-standalone-installer-in-windows-799ba3df-ec7e-b05e-ee13-1cdae8f23b19
[wan]: https://docs.opsi.org/opsi-docs-de/4.3/opsi-modules/wan-support.html
