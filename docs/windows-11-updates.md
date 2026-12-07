# Windows-11-Kumulativupdates

Wie du ein Update-Produkt **anlegst**, **aktualisierst** und **änderst** — und danach,
warum es so gebaut ist.

Stand: September 2026. Typ und Produkt stehen; auf echter Hardware gelaufen ist es noch
nicht. Was der erste Lauf klären muss, steht in Abschnitt 9.

Geltungsbereich: Windows 11 25H2 x64, kumulative Updates (LCU) aus dem Microsoft Update
Catalog, heruntergeladen mit `win11-offline-updater`. Die Clients haben kein Internet;
Windows Update ist deshalb kein Weg.

---

## Das Wichtigste in Kürze

| Was du willst | Wo | Abschnitt |
|---|---|---|
| ein Update-Produkt zum ersten Mal anlegen | Panel → *MSU-Update verwalten* → *Neu anlegen* | [1](#1-ein-update-produkt-neu-anlegen) |
| das monatliche Update einspielen | Panel → *MSU-Update verwalten* → *Bearbeiten* | [2](#2-ein-update-aktualisieren--der-monatsfall) |
| etwas an einem Produkt ändern | `product.toml` bzw. dasselbe Fenster | [3](#3-ein-produkt-ändern) |
| verstehen, warum ein Feld leer bleibt | | [4](#4-woher-die-angaben-kommen) |
| einen Fehler suchen | | [7](#7-wenn-etwas-schiefgeht) |

Alles läuft über **ein** Fenster: *MSU-Update verwalten*, erreichbar aus der Knopfleiste
oder dem Menü *Produkt*. Es hat oben drei Arbeitsweisen — *Bearbeiten*, *Kopieren*,
*Neu anlegen* —, und die entscheiden, welcher der folgenden Abschnitte für dich gilt.

---

## 1. Ein Update-Produkt neu anlegen

### 1.1 Update herunterladen

Auf dem Rechner mit Internetzugang:

```bash
.\Get-Win11OfflineUpdates.ps1 -Os 25h2
```

Danach liegt unter `Downloads\KB…_JJJJ-MM-TT_Cumulative-25H2-x64\` die `.msu` und daneben
eine `readme.md` — und, falls das Ladewerkzeug sie schreibt, eine `version.json`. Aus
diesen Begleitdateien holt sich das Panel gleich alles, was es braucht.

### 1.2 Anlegen

<img src="images/msu-update.png" alt="Dialog MSU-Update verwalten" width="700">

Panel → *MSU-Update verwalten* → Arbeitsweise **Neu anlegen**.

1. **Produkt-ID** eintippen, z. B. `win11-25h2-cumulative`. Kleinbuchstaben, Ziffern,
   Bindestrich — das wird auch der Verzeichnisname unter `products/`.
2. **Hinzufügen** → die `.msu` wählen. Sie wird automatisch zum *Ziel*.
3. Die drei Felder darunter füllen sich aus den Begleitdateien. Prüfen, nicht blind
   bestätigen.
4. **Übernehmen**.

Bei 5 GB dauert das einige Minuten: kopieren, SHA256 prüfen, `product.toml` schreiben,
`version.json` ablegen, analysieren. Der Fortschritt steht im Protokollfenster.

### 1.3 Die Felder

| Feld | Beispiel | Wozu |
|---|---|---|
| **Version** | `2026.06.09` | das Erscheinungsdatum. Das ist es, was opsi zwischen zwei Ausgaben vergleicht — die Datei selbst trägt keine Version |
| **Ziel-Buildnummer** | `26200.9168` | nur beim Kumulativupdate. Daran entscheidet der Client, ob das Update nötig ist, und daran weist er nach dem Neustart nach, dass es ankam |
| **KB-Nummer** | `KB5120708` | bleibt als Update-Metadatum erhalten und ist der Rückfallweg, wenn die MSU keine CBS-Paketidentität enthält |
| **CBS-Paketidentität** | automatisch aus der MSU | bevorzugter Nachweis für .NET-Rollups und andere Updates ohne Ziel-Build |
| **Anzeigename** | | wie das Produkt in opsi heißt |

*Übernehmen* bleibt gesperrt, solange etwas fehlt oder die Form nicht stimmt; der Grund
steht darunter im Klartext. **Geraten wird nichts** — ein Zahlendreher in der Buildnummer
fiele beim Bauen nicht auf, sondern erst auf jedem Client, und zwar nach dem Neustart.

Die Buildnummer findest du im Titel des Updates in Klammern:

```
# 2026-06 Cumulative Update for Windows 11, version 25H2 ... (KB5094126) (26200.9168)
```

und im Changelog als „OS Builds 26200.9168 and …". Die Angabe aus der Registry
(`10.0.26200.9168`) muss **ohne** das führende `10.0.` eingetragen werden; das Fenster
sagt das auch.

#### Buildnummer, CBS-Paketidentität oder KB-Nummer

Die GUI liest die CBS-Paketidentität aus dem kleinen XML-Metadatenelement in der MSU.
Das Update-CAB und die eigentliche Payload werden dafür nicht entpackt. Die Identität
erscheint im Dialog und wird in `product.toml` gespeichert. Die Frage ist nicht, wie die
Datei heißt, sondern was sie am System verändert:

| Was du hast | Erkennung | Warum |
|---|---|---|
| Kumulativupdate (LCU) | **Ziel-Buildnummer** | nur das ändert `CurrentBuild`/`UBR` |
| .NET-Rollup | **CBS-Paketidentität** | lässt die Windows-Buildnummer unberührt; der CBS-Name enthält oft nicht die KB-Nummer |
| Servicing-Stack-Update (SSU) | **CBS-Paketidentität**, sonst KB | dito |
| Defender-Plattform | **CBS-Paketidentität**, sonst KB | dito |

Mit CBS-Paketidentität fragt der Client `Get-WindowsPackage -Online` nach dem exakten
Paketnamen. Nur dieses Paket zählt; ein älteres, gleichnamiges Rollup mit anderer Version
reicht nicht. Die KB-Erkennung bleibt als Fallback erhalten.

Das ist wichtig, weil ein .NET-Sicherheitsrollup die Release-Nummer unter `NDP\v4\Full`
unverändert lässt: Sie bezeichnet die .NET-Fassung (4.8.1), nicht den Patchstand. Außerdem
heißt das installierte CBS-Paket zum Beispiel `Package_for_DotNetRollup_481~…~10.0.9363.1`;
die KB steht dort nicht zwingend im Namen.

| Zustand | gilt als | Warum |
|---|---|---|
| `Installed` | vorhanden | |
| `Superseded` | vorhanden | ein neueres Update hat diese KB bereits ersetzt. Früher galt das als fehlend — das Paket spielte das Update erneut ein, und DISM lehnte ab |
| `InstallPending`, `Staged` | **nicht** vorhanden | genau der Zwischenzustand, um den es beim zweistufigen Ablauf geht: abgelegt, aber nicht angewendet |
| kein passendes Paket (Identität bzw. KB-Nummer) | nicht vorhanden | |

Alle Zustände kommen aus **einer** Abfrage, hinter einer eigenen Kennung
(`OFW-PAKET-ZUSTAND:…` bei der CBS-Identität, `OFW-KB-ZUSTAND:…` bei der KB-Nummer, etwa
`OFW-KB-ZUSTAND:Installed,Superseded`) und stehen so auch im Log. Fehlt die Kennung —
`Get-WindowsPackage` scheitert oder antwortet nicht —, gilt das Ergebnis als unbekannt:
Das Log warnt, das Update wird eingespielt, und DISM entscheidet selbst. Unbekannt darf
nie „vorhanden" heißen; eine frühere Fassung mit zwei getrennten Abfragen tat genau das,
wenn die erste scheiterte und die zweite `0` lieferte.

Die KB-Nummer wird weiter aus dem Dateinamen vorbelegt
(`windows11.0-kb5120708-x64-ndp481.msu` → `KB5120708`) und in den Update-Metadaten
behalten. Für die Erkennung wird die automatisch gelesene CBS-Identität bevorzugt.

### 1.4 Was dabei entsteht

```
products/win11-25h2-cumulative/
    product.toml      Typ msu, Version, targetBuild bzw. packageName oder kb, Properties
    probe.json        aus dem Analysieren
    version.json      Pruefsumme, Groesse, KB-Nummer und CBS-Paketidentitaet
    files/
        windows11.0-kb5094126-x64.msu
```

Die erzeugte `product.toml` bringt schon alles Nötige mit — du musst nichts nachtragen:

```toml
[source]
type      = "msu"
installer = "files/windows11.0-kb5094126-x64.msu"
version   = "2026.06.09"

[detect]
targetBuild = "26200.9168"   # beim Kumulativupdate; sonst: packageName bzw. kb

[install]
minSpaceMB              = 20000
rebootBlockingProcesses = ["OUTLOOK", "WINWORD", "EXCEL"]

[property_defaults]
copy_to_local = "true"
reboot_policy = "allow"
```

Was du je nach Umgebung anpassen willst, steht in Abschnitt 3.

### 1.5 Bauen und einspielen

Wie bei jedem Produkt: *Hochladen* → *Paket bauen* → *Auf Depot einspielen*.

Rechne mit Zeit und Platz: `opsi-makepackage` braucht entsprechend Raum im
Temp-Verzeichnis (`--temp-directory`, Vorgabe `/var/lib/opsi/tmp`), und zstd auf bereits
komprimierten Inhalt bringt fast nichts — die Zeit geht trotzdem drauf.

**Fang mit dem kleinen Fall an.** Das .NET-Rollup (96 MB) benutzt denselben Typ, denselben
Weg und dieselbe zweistufige Nachprüfung, ist aber in Minuten durch statt in Stunden. Es
wird über die CBS-Paketidentität erkannt statt über die Buildnummer — sonst ändert sich nichts.

---

## 2. Ein Update aktualisieren — der Monatsfall

Das ist der Weg, den du jeden Monat gehst.

1. **Laden** wie in 1.1.
2. Panel → *MSU-Update verwalten* → Arbeitsweise **Bearbeiten**, Produkt auswählen.
   Version und Ziel-Buildnummer sind sofort ausgefüllt — sie kommen aus der `product.toml`
   des Produkts. Du siehst also seinen aktuellen Stand, ohne irgendetwas zu wählen.
3. **Hinzufügen** → die neue `.msu`.
   Ein eindeutig höherer Build derselben Buildreihe wird zum *Ziel*. Version,
   Buildnummer, KB und Update-Beschreibung stammen gemeinsam von dieser Datei.
   Ältere Checkpoints lassen das bisherige Ziel unverändert.
   Bei unbekannten oder gleich hohen Builds oder verschiedenen Buildreihen ist
   **Als Ziel markieren** erforderlich. Eine einzelne Datei ohne weitere Kandidaten
   wird direkt Ziel, fehlende Metadaten müssen dann von Hand ergänzt werden.
4. Die alte `.msu` in der Liste **markieren und entfernen**, sofern sie nicht als
   Checkpoint gebraucht wird (Abschnitt 5).
5. **Übernehmen**.
6. Haken *Paketversion beim Hochladen erhöhen* setzen, dann *Hochladen* → *Paket bauen*.

Wenn du anschließend **Analysieren** startest, zeigt das Protokoll bei einer MSU
das **Paketdatum aus `[source] version`**. Eine MSU enthält keine auslesbare
EXE-/MSI-Dateiversion; das ist kein Analysefehler. Fehlt das konfigurierte Datum,
wird es ausdrücklich gemeldet.

Im Analysefenster bedeutet **Übernehmen und weiter** auch ohne Änderungen:
bestätigen und fortfahren. **Dieses Produkt überspringen** oder das Schließkreuz
beendet die weiteren Schritte für dieses Produkt. Die Abschlussmeldung zählt das
getrennt als *übersprungen*, nicht als technischen Fehler. Die bereits mit
**Übernehmen** gespeicherte MSU-Verwaltung und geschriebene Analyse bleiben bestehen.
Eine KB-Warnung beim Öffnen des MSU-Dialogs bezog sich auf dessen damalige
Vorbelegung; sie besagt nicht, dass die spätere Übernahme gescheitert ist.

### Was ersetzt wird und was bleibt

Bei einem vorhandenen Produkt schreibt das Werkzeug **nur drei Einträge** neu:

| ersetzt | bleibt unangetastet |
|---|---|
| `[source] installer` | Prozesslisten |
| `[source] version` | `minSpaceMB` |
| `[detect] targetBuild` **oder** `[detect] kb` | alle Properties |
| | Beschreibung, `advice`, Abhängigkeiten |

Der gewählte Zielnachweis entscheidet: Mit Zielbuild wird dieser geschrieben und ein
alter KB-Erkennungseintrag entfernt; ohne Build wird die KB-Erkennung geschrieben und
ein alter Build-Erkennungseintrag entfernt.

Was du von Hand eingetippt hast, bleibt ebenfalls stehen — überschrieben werden nur Werte,
die automatisch aus dem Produkt oder aus Begleitdaten kamen. Bekannte Widersprüche zur
Zieldatei sperren die Übernahme, statt die manuelle Eingabe still zu ersetzen.
Das gilt auch nach einem zweiten Update im selben Dialog.
Die Update-Beschreibung in den gespeicherten Metadaten folgt dem Ziel; eine vorhandene,
selbst gepflegte `[product] description` wird dadurch nicht überschrieben.

### Die Falle, die das Fenster abfängt

**Hinzufügen bedeutet nicht mehr grundsätzlich Ziel wechseln.** Das würde beim
Hinzufügen eines älteren Checkpoints das eigentliche Ziel durch seine Voraussetzung
ersetzen. Automatisch wird nur bei eindeutig höherem Build derselben Reihe gewechselt;
Dateigröße und KB-Nummer sind keine Sortierbeweise.

KB, Build, Datum und Update-Beschreibung werden ausschließlich vom Ziel abgeleitet.
Fehlende Angaben werden geleert, nicht aus anderen Dateien zusammengesucht.
Wird das Ziel entfernt, muss ein verbleibendes Ziel bewusst gewählt werden.
*Übernehmen* prüft bekannte Zielangaben und die KB im Dateinamen; dieselbe
Konsistenzprüfung greift auch vor der Dateibearbeitung im Importkern und beim
Metadatenschreiben. Explizite CLI-Optionen für Version/Build/KB bleiben als
bewusste Vorgaben unterstützt; eine widersprechende KB im Dateinamen wird abgelehnt.

Bei älteren Produkten kann die gespeicherte KB noch zum vorherigen Update gehören.
Ist sie anhand des Zieldateinamens eindeutig falsch, korrigiert der Dialog die
Vorbelegung mit Warnung. Gespeichert wird erst mit *Übernehmen*.
Nach einem Codeupdate das Panel neu starten, bevor du den neuen Ablauf prüfst.

---

## 3. Ein Produkt ändern

### Was du gefahrlos anpassen kannst

Direkt in `products/<id>/product.toml`; eine Übernahme überschreibt davon nichts.

| Eintrag | Wofür |
|---|---|
| `install.rebootBlockingProcesses` | Programme, bei denen **nie** automatisch neu gestartet wird. Vorbelegt mit `OUTLOOK`, `WINWORD`, `EXCEL` |
| `install.minSpaceMB` | geforderter freier Platz. Vorbelegt mit Dateigröße mal drei, mindestens 20 GB — die lokale Kopie plus Arbeitsraum für den Komponentenspeicher |
| `product.description`, `product.advice` | Text in opsi |
| `[property_defaults] reboot_policy` | `allow` startet neu, `suppress` nicht — siehe Abschnitt 6 |
| `[[dependency]]` | falls ein Update ein anderes voraussetzt |

### Was du besser nicht änderst

**Die Produkt-ID.** Sie ist in opsi die Identität. Ein bereits ausgerolltes Produkt bliebe
auf den Clients unter der alten ID installiert.

**`[property_defaults] copy_to_local`.** Steht auf `true` und sollte dort bleiben —
Begründung in Abschnitt 8.

**`[detect] targetBuild` von Hand**, außer du weißt genau, welchen Build die Datei
hinterlässt. Der Wert ist der Angelpunkt der ganzen Nachprüfung.

**`[detect] targetBuild` und einen anderen Erkennungsweg zugleich.** Der Ziel-Build hat
Vorrang. Bei allem außer einem Kumulativupdate sucht der Client damit nach etwas, das
dieses Update gar nicht verändert. Steht daneben eine KB-Nummer, warnt das Review; neben
einem `packageName` warnt es **nicht**.

### Dateien hinzufügen oder entfernen

**Die Dateiliste im Fenster ist der Zielzustand** von `products/<id>/files/`, nicht bloß
eine Liste von Zugängen. Was du dort entfernst, wird auch auf der Platte entfernt.

Das ist Absicht: eine übriggebliebene `.msu` vom Vormonat würde DISM als
Checkpoint-Kandidaten heranziehen (Abschnitt 5).

### Ein Produkt als Vorlage nehmen

Arbeitsweise **Kopieren**: nimmt ein vorhandenes Produkt als Muster und legt unter neuem
Namen an. Praktisch, wenn du neben 25H2 auch 24H2 pflegst — Prozesslisten, Platzbedarf und
Properties übernimmst du damit, statt sie erneut einzustellen.

### Ohne GUI

```bash
python bin/win/msuimport.py --list
python bin/win/msuimport.py --produkt win11-25h2-cumulative \
    D:/updates/windows11.0-kb5094126-x64.msu
```

---

## 4. Woher die Angaben kommen

Normalerweise füllen sich die Felder von selbst. Es gibt drei Quellen, und sie werden
in dieser Reihenfolge befragt:

| Rang | Quelle | Liegt | Enthält |
|---|---|---|---|
| 1 | `version.json` | neben der `.msu` | alles, falls vorhanden (Format unten) |
| 2 | `readme.md` | neben der `.msu` | Titel mit Buildnummer, KB, Erscheinungsdatum, SHA256, Größe, Signaturstatus |
| 3 | `manifest.json` | zentral, ein Lauf des Fetchers | dasselbe, plus gepflegter Produktname und `productId` |

Bei einem **bereits angelegten** Produkt kommen die Felder aus dem Produkt selbst: aus
seiner `product.toml` und der `version.json` daneben.

Die **CBS-Paketidentität** stammt dagegen immer, wenn lesbar, aus der `.msu` selbst und hat
damit Vorrang vor allen Begleitdateien. Eine im Produkt schon gemerkte wird nicht neu gelesen.

Gelesen wird so:

- **Nur die Zieldatei.** Checkpoints bekommen keine Identität; nur die des Ziels landet in der
  `product.toml`. Wird ein Checkpoint zum Ziel, wird er dann gelesen.
- **Im Hintergrund.** Neben dem Feld steht „wird gelesen …“. Solange keine Ziel-Buildnummer
  dasteht, bleibt *Übernehmen* so lange gesperrt. `expand.exe` hat höchstens 30 Sekunden.
- **Nicht bei WIM.** MSU-Dateien im WIM-Format (Beginn `MSWIM`, etwa die Kumulativupdates ab
  24H2) enthalten für `expand.exe` keine Metadaten und werden gar nicht erst übergeben.
- **Einmal je Datei.** Auch „keine Identität“ wird gemerkt, solange sich Größe und
  Änderungszeit nicht ändern. Ein Fehlschlag wird nicht gemerkt: *Als Ziel markieren* versucht
  es erneut.
- **Mit Warnung.** Gibt eine Cabinet-Datei ohne Ziel-Buildnummer nichts her, steht das im
  Protokoll (auf der Kommandozeile in der Ausgabe), denn erkannt würde dann nur über die
  KB-Nummer.

Die `readme.md`, die der Fetcher zu jedem Update ablegt, reicht allein aus.

Damit die zentrale `manifest.json` gefunden wird, trägst du sie in `conf/config.toml`
ein — nötig ist das nicht:

```toml
[updates]
manifest = "X:/.../win11-offline-updater/Downloads/manifest.json"
```

Findet sich keine der drei Quellen — etwa bei einer von Hand aus dem Update-Katalog
geladenen Datei —, bleiben die Felder leer und werden getippt.

### Warum die Begleitdatei Vorrang hat

Eine `manifest.json` beschreibt einen bestimmten *Lauf* des Ladewerkzeugs, die `readme.md`
dagegen die Datei, die danebenliegt. Beobachtet wurde genau der Fall, in dem das den
Unterschied macht — zwei Downloads derselben KB-Nummer, gleiches Datum, gleicher Build,
aber:

| | zentrale `manifest.json` | lokale `readme.md` |
|---|---|---|
| Größe | 5 111 500 010 | 3 032 505 601 |
| SHA256 | `7A1E9EC5…` | `93078133…` |

Auf der Platte lag die 3-GB-Fassung. Hätte die zentrale Datei gewonnen, wäre die Übernahme
mit „Prüfsumme stimmt nicht" abgebrochen und die Kopie gelöscht worden — bei einer
einwandfreien Datei.

Die einzigen Ausnahmen: **Anzeigename** und **Produkt-ID**. Die kennt nur das Manifest;
die `readme.md` führt dort bloß ihre Kategorie.

### Signaturstatus

Nennt die Begleitdatei einen Status, der nicht `Valid` lautet, steht das als Warnung im
Protokoll. Auf einem Rechner ohne Internet bedeutet `UnknownError` in aller Regel nur, dass
die Sperrliste nicht abgefragt werden konnte — ein Hinweis, kein Abbruchgrund.

### version.json

Der Vorteil gegenüber der `readme.md` ist nicht der Inhalt, sondern die Haltbarkeit: eine
Markdown-Tabelle auszuwerten geht so lange gut, wie ihre Spalten gleich bleiben.

Die Datei entsteht an zwei Stellen. Der Fetcher kann sie neben die `.msu` legen — das
Format unten ist genau dafür da. Und beim Übernehmen wird sie **im Produktverzeichnis**
geschrieben, normalisiert und unabhängig davon, aus welcher Quelle die Angaben kamen.

Bewusst **nicht** in `files/`: dieses Verzeichnis wandert bei `type = "msu"` vollständig
ins Paket (`copy_source_dir`) und damit auf jeden Client. Metadaten haben dort nichts
verloren.

Sie wird **versioniert** — als dritte neben `product.toml` und `probe.json`. Der Grund: die
`.msu` selbst ist für git zu groß, und damit ist die `version.json` das Einzige, was später
noch belegt, *welche* Datei einmal eingespielt wurde.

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
      "signature": "Valid / Microsoft",
      "target":    true,
      "metadata": {
        "kb": "KB5094126",
        "releaseDate": "2026-06-09",
        "targetBuild": "26200.8655",
        "description": "June 9, 2026-KB5094126 (OS Builds 26200.8655 and 26100.8655)"
      } }
  ]
}
```

Alle Felder sind freiwillig; was fehlt, wird aus `readme.md` oder dem Manifest ergänzt.
Jedes Feld hat eine Wirkung — es steht keines auf Vorrat in der Liste:

| Feld | Wirkung | Fehlt es, dann … |
|---|---|---|
| `targetBuild` | `[detect] targetBuild`. **Der wichtigste Wert überhaupt** — bei einem Kumulativupdate | muss getippt werden, oder es ist keines und dann greift `kb` |
| `releaseDate` | wird zu `[source] version` als `JJJJ.MM.TT` | muss getippt werden |
| `files[].name` | ordnet die übrigen Angaben der richtigen Datei zu; nötig, sobald mehrere `.msu` im Ordner liegen | die Datei-Angaben greifen nicht |
| `files[].size` | wird **vor** dem Kopieren geprüft. Ein abgebrochener Download fällt so in einer Sekunde auf statt nach mehreren Gigabyte | keine Frühprüfung |
| `files[].sha256` | wird **nach** dem Kopieren geprüft | die Kopie bleibt ungeprüft (Hinweis im Protokoll) |
| `name` | `[product] name` beim erstmaligen Anlegen | Kategorie aus der `readme.md` |
| `description` | `[product] description` beim erstmaligen Anlegen | bleibt leer |
| `productId` | wählt das Zielprodukt im Fenster vor | muss ausgewählt werden |
| `files[].signature` | löst die Warnung aus, wenn der Status nicht `Valid` lautet | keine Warnung |
| `files[].target` | kennzeichnet die Zieldatei; die Angaben oben gelten nicht pauschal für Checkpoints | alte Einzeldatei-Formate bleiben lesbar |
| `files[].metadata` | bewahrt KB, Datum, Build, Namen und Update-Beschreibung je Datei für spätere Zielwechsel | unbekannte Checkpoint-Angaben bleiben unbekannt |
| `kb` | `[detect] kb`, sobald kein `targetBuild` gesetzt ist — dann **der** Erkennungsweg; sonst Protokoll und Anzeige | wird aus dem Dateinamen gelesen |

Die obersten Angaben beschreiben das Ziel; sie werden nicht auf alle Dateieinträge
übertragen. Bei mehreren Dateien können Checkpoints ihre eigenen Angaben unter
`metadata` tragen. Vorhandene ältere Metadaten bleiben lesbar, fehlende Informationen
werden aber nicht aus einem anderen Update erfunden. Die optionale SHA256-Prüfung
und ihre bisherige Reihenfolge bleiben unverändert.

**Nicht gebraucht** und deshalb bitte nicht mitschleppen: Catalog-GUID, Changelog-Adresse,
Architektur, Zielprodukt, Downloadzeitpunkt. Die Architektur steckt im Dateinamen, und
`min_os_build` wird aus der Zahl vor dem Punkt in `targetBuild` gebildet (`26200` = 25H2) —
ohne `targetBuild` bleibt es leer, ein .NET-Rollup bringt seine Anforderungen selbst mit.

### Was nachgetragen wird

Liegt die `.msu` längst im Produkt und steht keine Begleitdatei mehr daneben, ergänzt das
Werkzeug selbst:

| Feld | Woher |
|---|---|
| `files[].sha256` | **wird berechnet.** Rund 13 Sekunden für 5 GB, und nur einmal — danach steht der Wert in der Datei |
| `files[].size` | aus der Datei |
| `kb` | aus dem Dateinamen (`windows11.0-kb5121003-x64.msu` → `KB5121003`) |
| `files[].signature` | **bleibt leer** |
| `description` | bleibt leer |

Der Signaturstatus wird bewusst *nicht* nachgerechnet. Er ist eine Aussage über den Moment
des Herunterladens auf einem Rechner **mit** Internetzugang. Ihn hier erneut zu prüfen, wo
keine Sperrliste erreichbar ist, ersetzte einen aussagekräftigen Wert durch `UnknownError`
— und damit eine Information durch ihr Gegenteil.

---

## 5. Mehrere Dateien in einem Produkt

Das ist der vorgesehene Zustand, nicht die Ausnahme. Seit Windows 11 24H2 kann ein
Kumulativupdate ein Vorgänger-Update voraussetzen („Checkpoint"). Microsoft in der
DISM-Referenz:

> To install these checkpoint cumulative updates, call `/Add-Package` with the target
> cumulative update. The folder from `-PackagePath` will be used to discover and install one
> or more checkpoints as needed. Only the target cumulative update and any prerequisite
> checkpoint cumulative updates should be in the `-PackagePath` folder.

DISM sucht sich die nötigen Vorgänger also selbst aus dem Verzeichnis der Zieldatei.
Deshalb kommt bei `type = "msu"` das **ganze** `files/` ins Paket, nicht nur die eine Datei
aus `[source] installer`.

Praktisch heißt das:

- Genau eine Datei ist das **Ziel** (Spalte *Ziel*, Knopf *Als Ziel markieren*).
- Weitere benötigte Dateien gelten als Checkpoints — mit *Hinzufügen* dazulegen.
  Ein bekannter älterer Build derselben Reihe lässt das aktuelle Ziel unverändert.
  Bei unbekannten oder widersprüchlichen Kandidaten anschließend das gewünschte
  Ziel ausdrücklich markieren; fehlende Abhängigkeiten erkennt das Fenster nicht.
- Dort darf **nichts** liegen, was nicht dazugehört. Das Fenster macht das sichtbar: seine
  Dateiliste ist genau der Inhalt von `files/`.

Der Fetcher lädt nur das Ziel-Update. Braucht ein lange nicht gepatchter Client einen
Checkpoint, musst du ihn von Hand aus dem Update-Katalog dazulegen. Ob das je auftritt,
hängt daran, wie lückenlos bisher gepatcht wurde.

---

## 6. Was auf dem Client passiert

Anders als bei jedem anderen Paket läuft das Skript **zweimal**:

```
Lauf 1  (Merker Stage leer)
  Preflight      64 Bit, min_os_build, minSpaceMB, ausstehender Neustart
  Erkennung      Build, CBS-Paketidentitaet oder KB -> schon drauf? dann uebersprungen, fertig
  copy_to_local  Pflicht
  DISM /Online /Add-Package ...   -> Exitcode 0 oder 3010
  Merker         Stage="awaiting-reboot", Attempt=1,
                 TargetBuild=..., DetectedBefore=<Stand vor dem Einspielen>
  Neustart       ExitWindows /ImmediateReboot
                 -> ActionRequest bleibt stehen

Lauf 2  (Merker Stage="awaiting-reboot", laeuft nach dem Neustart von selbst)
  Nachweis       osbuild: CurrentBuild+UBR >= targetBuild ?
                 package: exakte CBS-Identitaet Installed oder Superseded ?
                 kb     : KB im Zustand Installed oder Superseded ?
                 sonst  : Wert ungleich DetectedBefore ?
     ja      ->  Merker Stage="done", Erfolg
     nein    ->  steht noch ein Neustart aus und Attempt < 2 ?
                    ja   -> Attempt=2, noch einmal neu starten
                    nein -> Fehlschlag mit Verweis auf CBS.log
```

Der Grund: ein Update dieser Art wirkt erst nach dem Neustart. Bis dahin meldet Windows
unverändert den alten Stand — eine Prüfung im selben Lauf würde jede erfolgreiche
Installation als Fehlschlag ausweisen.

`ExitWindows /Reboot` beendet das Skript regulär, opsi verbucht das Produkt als erledigt
und der ActionRequest ist weg. `ExitWindows /ImmediateReboot` bricht das Skript ab und
**lässt den ActionRequest stehen** — opsi-script nimmt es nach dem Neustart wieder auf. Das
ist Lauf 2. Gesteuert wird es über den Typschlüssel `reboot_style`.

Der zweistufige Ablauf hängt am **Installertyp**, der Nachweis am **Erkennungsweg**. Beide
hingen einmal an derselben Bedingung — mit der Folge, dass ein .NET-Rollup ohne
Buildnummern-Erkennung auch seine Nachprüfung verlor.

**Gegen eine Neustartschleife wirken zwei Bremsen:** `Attempt` deckelt bei 2, und ein
Fehlschlag in Lauf 2 räumt den ActionRequest ohnehin ab und stellt das Produkt rot.

Zwei Prüfungen des Preflights sind in Lauf 2 ausgesetzt, beide aus demselben Grund — dort
wird nichts mehr installiert, sondern nur nachgesehen:

* der Platzbedarf (`minSpaceMB`), denn ausgerechnet der Platz ist jetzt belegt,
* der ausstehende Neustart bei `reboot_policy=strict`, denn er stammt vom eigenen Update.

### Neustart steuern: zwei Listen, zwei Bedeutungen

| Feld in `product.toml` | Bedeutung |
|---|---|
| `install.blockingProcesses` | *installiere gar nicht erst.* Bei einem Betriebssystem-Update leer — nichts hindert es. |
| `install.rebootBlockingProcesses` | *starte nicht von allein neu.* Sticht jede `reboot_policy`. |

Läuft ein Prozess der zweiten Liste, unterbleibt der Neustart, unabhängig davon, was
`reboot_policy` sagt. Der Grund steht namentlich im Log („Neustart unterbleibt, weil
OUTLOOK läuft"). Ein unangekündigter Neustart über einem offenen Dokument kostet Arbeit,
nicht nur Zeit.

**Der Preis, ausdrücklich:** das Update ist dann abgelegt, aber nicht angewendet. Bis zum
nächsten Neustart ist der Client **nicht** gepatcht. Das Log warnt deutlich. Dasselbe gilt
für `reboot_policy = "suppress"`.

**Wann Lauf 2 dann stattfindet, ist ungeprüft.** Ohne `ExitWindows` endet das Skript
normal, und opsi dürfte den ActionRequest zurücksetzen — die Nachprüfung käme dann erst
beim nächsten `setup`, nicht beim nächsten Neustart. Dieselbe offene Frage steht in
[dell-bios-updates.md](dell-bios-updates.md); im Code-Review ist sie Befund B2.

### Nur installieren, nie entfernen

Update-Produkte sind mit `[uninstall] possible = false` gebaut — beim Typ `msu` ist das die
Vorgabe, und daraus folgt `[install] overinstall = true`. Das hat zwei Wirkungen.

**Beim Aktualisieren entfällt der Schritt „Vorversion entfernen".** Der neue Installer legt
sich über den alten. Das ist die wichtigere der beiden: ohne sie bricht jedes Update daran
ab, dass es keinen Weg zum Entfernen gibt — an einem Schritt, den es gar nicht braucht.

**Eine angeforderte Deinstallation schlägt mit Begründung fehl.** Absicht, und keine stille
Zustimmung: würde das Skript hier Erfolg melden, stünde in opsi „deinstalliert", ohne dass
irgendetwas geschehen wäre. Das ist dieselbe Lüge wie ein `installed` nach einer
gescheiterten Installation, nur andersherum.

Von Hand ginge es so — der Client ist danach nicht mehr auf dem aktuellen Patchstand:

```
DISM /Online /Get-Packages
DISM /Online /Remove-Package /PackageName:Package_for_RollupFix~31bf3856ad364e35~amd64~~26200.9168.1.10
```

Willst du das Produkt nur nicht mehr auf einem Client verwalten, ist die Deinstallation
ohnehin das falsche Werkzeug — dann gehört der `ProductOnClient`-Eintrag weg, nicht das
Update vom Rechner.

Der Fall ist nicht auf Windows-Updates beschränkt. Die Defender-Plattform ist eine
gewöhnliche selbstentpackende EXE und trotzdem nicht entfernbar, Firmware erst recht.
Deshalb ist `possible` eine Angabe des **Produkts**; der Installertyp gibt nur die
Vorbelegung.

Die beiden Wirkungen sind auch einzeln zu haben. „Beim Aktualisieren nicht vorher entfernen"
steht als `[install] overinstall` für sich — gedacht für Produkte, die sich sehr wohl
deinstallieren lassen, deren Installer ein Update aber selbst beherrscht. Microsoft Edge
ist so einer: neuer ProductCode mit jeder Ausgabe, aber ein funktionierender
`msiexec /x`-Aufruf, der erhalten bleiben soll.

---

## 7. Wenn etwas schiefgeht

| Symptom | Ursache | Abhilfe |
|---|---|---|
| *Übernehmen* bleibt grau | ein Feld fehlt oder hat die falsche Form | der Grund steht darunter im Klartext |
| „Die Ziel-Buildnummer hat nicht die Form …" | Registry-Schreibweise `10.0.26200.8655` eingetragen | das führende `10.0.` weglassen |
| „…gehört laut ihrer Begleitdatei zu Build X, eingetragen ist Y" | falsche Datei als Ziel markiert | *Als Ziel markieren* auf der richtigen |
| „ist N Byte gross, angekuendigt waren M" | Download abgebrochen | neu laden; die Prüfung greift vor dem Kopieren |
| „Die Pruefsumme der Kopie stimmt nicht" | Kopiervorgang abgebrochen oder Quelldatei beschädigt | die Kopie wurde bereits gelöscht; erneut übernehmen |
| Bau bricht ab: „Erkennungsweg ist osbuild, aber `[detect] targetBuild` fehlt" | eine `.msu`, die kein Kumulativupdate ist | statt `targetBuild` die `kb` eintragen — siehe 1.3 |
| Client bleibt nach dem Neustart auf dem alten Build | das Update wurde abgelegt, aber nicht angewendet | `C:\Windows\Logs\CBS\CBS.log` — häufig fehlende Optional Features, ein deaktivierter HTTP-Dienst oder ein beschädigter Komponentenspeicher (`DISM /Online /Cleanup-Image /RestoreHealth`) |
| Client meldet den alten Build, obwohl PC-Info den neuen zeigt | war ein Fehler des Frameworks, behoben — siehe „Warum CurrentBuild + UBR" | Paket neu bauen und ausrollen |
| Log: „verweist trotz copy_to_local weiterhin auf %ScriptPath%" | handgeschriebenes `[install] command` mit `\\` statt `\` | den Aufruf entfernen und den Typ `msu` benutzen |
| Client ist nicht gepatcht, Log sagt „Neustart unterbleibt" | ein Prozess aus `rebootBlockingProcesses` lief | Neustart von Hand, oder die Liste anpassen |

### Exitcodes von DISM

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
in `Sub_ofw_decide_first_run`, über den Vergleich der Buildnummer. Damit hängt nichts an
einem mehrdeutigen HRESULT.

### Logs

| Log | Ort |
|---|---|
| opsi-Skript | `c:\opsi.org\log\instlog.txt` |
| DISM | `c:\opsi.org\log\<produkt>.installer.log` |
| Windows-Servicing | `c:\windows\logs\cbs\cbs.log` |

---

## 8. Hintergrund: warum es so gebaut ist

### Warum DISM und nicht wusa.exe

**1. Nur DISM löst die Checkpoint-Kette auf** — siehe Abschnitt 5. Das ist der
ausschlaggebende Grund.

**2. `wusa /quiet` ist für die Deinstallation abgekündigt.** Microsofts Begründung ist
einleuchtend: stilles Entfernen von Updates wäre ein Werkzeug für Schadsoftware. Verwiesen
wird auf `DISM /Remove-Package`.

**3. `/Add-Package` nimmt `.msu` auf einem laufenden System** — ab Windows 11 21H2. Für
ältere Windows bliebe nur der Weg über ein Offline-Image; hier kein Hindernis.

### Warum CurrentBuild + UBR und nicht LCUVer

Der Patchstand kommt aus `CurrentBuild` + `UBR` unter
`HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion`. Das ist der Wert, den auch `winver`
und jedes Inventarwerkzeug anzeigt. Zeigt das Skript etwas anderes als der Bildschirm, ist
das Skript falsch — nicht der Bildschirm.

`LCUVer` ist nur Rückfallebene und Gegenprobe: er ist nicht auf jedem System gesetzt, und
er kann nach einem Kumulativupdate hinterherhinken. Weicht er ab, steht das als Warnung im
Log; gerechnet wird trotzdem mit `CurrentBuild` + `UBR`. Zusätzlich wird die Dateiversion
von `ntoskrnl.exe` protokolliert.

**Das war einmal umgekehrt, und genau daran ist es gescheitert.** Die frühere Fassung zog
`LCUVer` vor, sobald `RebootPending` oder `PendingFileRenameOperations` gesetzt war — die
Vermutung „das Update ist abgelegt, aber nicht angewendet". Der Gedanke stammte aus einem
dokumentierten Fall, in dem `UBR` höher stand als der tatsächliche Kernel (`UBR` = 8246,
`LCUVer` = `10.0.26100.6899`, `ntoskrnl.exe` = 10.0.26100.6899).

Nur: beide Merker stehen nach dem Neustart eines Kumulativupdates fast immer noch.
`PendingFileRenameOperations` setzt jeder Installer, der eine benutzte Datei ersetzt. Die
Regel feuerte damit im Normalfall statt im Ausnahmefall, lieferte den alten Build zurück,
und die Nachprüfung meldete **jedes erfolgreiche Update als Fehlschlag** — gemessen an
einem Client, den PC-Info längst auf `26200.9168` zeigte.

Der Fall, den die Regel abfangen sollte, fällt ohnehin an der richtigen Stelle. Vor dem
Einspielen wird der vorgefundene Stand als `DetectedBefore` in den opsi-Marker geschrieben;
rollt das Update beim Anwenden zurück, steht der Build nach dem Neustart unverändert da,
und *das* ist der Fehler. Ein Nachweis braucht keine Heuristik, wenn er den Vorher-Wert
kennt.

Verglichen wird gegen `[detect] targetBuild`, **nicht** gegen `$ProductVersion$`. Die
Produktversion ist das Erscheinungsdatum (`2026.06.09`) — was opsi zwischen zwei Ausgaben
vergleicht. Die Buildnummer (`26200.8655`) ist, was der Client am System nachsieht. Zwei
Skalen, zwei Felder.

### Warum die lokale Kopie Pflicht ist

1. Microsoft dokumentiert `0x800F0922`, wenn eine `.msu` von einer Netzwerkfreigabe
   eingespielt wird. Behoben ist das mit KB5079391 (März 2026) — nicht auf jedem Client.
2. Eine mehrere Gigabyte große Installation über SMB ist auch ohne diesen Fehler keine gute
   Idee.

`$CopySpaceMB$` wird beim Bauen aus der Summe **aller** Dateien in `files/` berechnet, plus
50 MB oder 10 Prozent — je nachdem, was mehr ist.

### Größe

`windows11.0-kb5094126-x64.msu` = **5 111 500 010 Byte**. Das ist kein Ausreißer: die
25H2-Kumulativupdates tragen seit Anfang 2026 rund 3 GB MSIX-Nutzlast für On-Device-KI mit.

Folgen: 5 GB je Ausgabe auf dem Depot, entsprechender Platz beim Paketieren, `minSpaceMB`
weit über der Framework-Vorgabe von 500 — und die Netzlast.

### Netzlast — ungelöst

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

## 9. Was der erste Lauf auf echter Hardware klären muss

Nichts davon lässt sich ohne einen Windows-Client entscheiden:

1. **Welchen Zahlenwert `getLastExitCode` für die DISM-HRESULTs liefert.** Danach die
   Tabelle in Abschnitt 7 und `Sub_ofw_explain_exitcode` ergänzen.
2. **Ob `LCUVer` und `CurrentBuild`+`UBR` auf den Clients auseinanderlaufen.** Beide stehen
   samt `ntoskrnl.exe` im Log; weichen sie ab, gibt es eine Warnung. Gerechnet wird
   trotzdem mit `CurrentBuild`+`UBR`.
   Und: **wie lange `Get-WindowsPackage -Online` braucht.** Es zählt alle installierten
   Pakete auf und wird bei jedem Produkt mit KB-Erkennung zweimal aufgerufen, einmal je
   Lauf.
3. **Wie lange `DISM /Add-Package` mit der 5-GB-Datei braucht** und ob dabei ein Zeitlimit
   von opsi greift.
4. **Ob nach dem Neustart ein zweiter nötig ist.** Dafür ist `Attempt` bis 2 vorgesehen;
   ob es gebraucht wird, zeigt erst der Betrieb.
   Und: **wann Lauf 2 bei unterdrücktem Neustart stattfindet** (`suppress` oder ein Prozess
   aus `rebootBlockingProcesses`) — beim nächsten Neustart oder erst beim nächsten `setup`.
5. **Ob `/LogPath` mit Anführungszeichen um den Pfad zurechtkommt.** Beim Dell-DUP ist das
   für `/l=` geklärt — Dell erlaubt die Anführungszeichen ausdrücklich (siehe
   [dell-bios-updates.md](dell-bios-updates.md)); für DISM ist es nicht dokumentiert.

## Nicht Teil davon

* **Defender-Signaturen** — anderer Rhythmus (täglich statt monatlich), und sie brauchen
  `detect.versionCommand` statt einer Buildnummer.
* **Enablement-Paket 24H2→25H2** und **Voll-Upgrade 23H2→24H2** — Feature-Updates mit
  eigener Mechanik, kein Servicing.
* **Automatisches Nachladen der Checkpoints** — siehe Abschnitt 5.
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
