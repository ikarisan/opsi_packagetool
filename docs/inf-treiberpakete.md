# Treiberpakete (.inf-Dateien)

Stand: 1. Oktober 2026. Gebaut und am Bau geprüft; **auf einem Client noch nicht
gelaufen** — was der erste Lauf zeigen muss, steht in Abschnitt 6.

Geltungsbereich: Gerätetreiber, die als `.inf` mit signiertem Katalog vorliegen — Drucker,
USB-Geräte, Scanner. Nicht gemeint sind die Treiber, die zur Hardware des Rechners gehören
(Chipsatz, Netzwerk, Grafik); für die gibt es `opsi-win-driver-update`, siehe
[treiber-aktualisieren.md](treiber-aktualisieren.md).

---

## 1. Der Anlass

Der Treiber zum Etikettendrucker **Brother PT-9700PC** kommt als `pd9700w603avt64ger.exe`.
Die Datei meldet sich als „WinZip Self-Extractor" und packt nur aus. Was drinsteckt, in
Schichten:

| Schicht | Befund |
|---|---|
| die EXE | WinZip Self-Extractor Personal Edition: 123 KB Entpacker, dahinter ein gewöhnliches ZIP mit 57 Dateien. Von Brother signiert, **ohne Versionsangabe** — `probe.py` fand deshalb weder Typ noch Version |
| `D_SETUP.exe` | ein Starter: liest `dsetuph.dat` und ruft `x64\setup.exe` auf |
| `x64\setup.exe` | InstallShield 15, **InstallScript**-Projekt (`data1.cab`, kein MSI). Still nur mit aufgezeichneter Antwortdatei (`setup.iss`), und die liegt nicht bei. Das Setup fordert zum Einstecken des Druckers auf |
| `x64\Driver\x64\` | **der eigentliche Treiber**: `bsp970v.inf`, `bsp970v.cat` und 28 weitere Dateien, flach in einem Ordner |

Der Treiber selbst: Klasse *Printer*, `DriverVer=08/29/2011,1.03.00.00`, Gerät
`USBPRINT\BrotherPT-9700PC0268`. Der Katalog ist von **Microsoft WHQL** signiert
(„Windows Hardware Compatibility Publisher") — Windows nimmt ihn ohne Rückfrage an.

Daraus folgt der Weg: nicht das Setup zähmen, sondern den Treiber so einspielen, wie Windows
es selbst vorsieht.

## 2. Der Weg: pnputil

```
pnputil.exe /add-driver "bsp970v.inf" /install
```

Das legt das Paket in den Treiberspeicher. `/install` richtet es auf bereits angeschlossenen
Geräten gleich ein; ist keines angeschlossen, liegt es bereit, und Windows nimmt es, sobald
das Gerät eingesteckt wird.

Die Rückgabewerte, nachgeschlagen in der Microsoft-Dokumentation (*PnPUtil Return Values*):

| Code | Bedeutung | Im Framework |
|---|---|---|
| 0 | Erfolg | Erfolg |
| 3010 | Erfolg, Neustart nötig | Neustart nach `reboot_policy` |
| 1641 | Erfolg, Neustart läuft | wie 3010; kommt nicht vor, `/reboot` wird nicht gesetzt |
| **259** | „No devices match the supplied driver or the target device is already using a better or newer driver" | **Erfolg** — bei einem USB-Gerät, das gerade nicht steckt, der Normalfall. Im Log steht die Bedeutung daneben |

## 3. Der Typ `treiberpaket`

```toml
[source]
installer = "files/bsp970v.inf"
type      = "treiberpaket"
version   = ""          # leer = aus DriverVer der .inf (1.3.0.0)
```

Was daran anders ist als bei einem Installer:

- **Der ganze Ordner `files/` kommt ins Paket**, samt Unterordnern. Eine `.inf` nennt ihre
  Dateien relativ zu sich selbst. Die `.inf` selbst muss oben in `files/` liegen.
- **Die `.inf` behält ihren Namen.** Windows führt das Paket im Treiberspeicher unter einem
  eigenen Namen (`oem12.inf`), der auf jedem Client anders ist — wiedererkennen lässt es
  sich nur am Originalnamen.
- **Die Version** kommt aus `DriverVer`, ohne führende Nullen: `1.03.00.00` wird `1.3.0.0`.
  So meldet Windows sie aus dem Treiberspeicher, und nur so stimmt der Vergleich am Client.
  Nennt die `.inf` nur ein Datum, gehört die Version nach `[source] version`.
- **Erkennung** über den Treiberspeicher: gibt es dort ein Paket aus dieser `.inf`, und in
  welcher Version. Den Befehl dafür bringt der Typ mit (`detect_command` in der Typtabelle);
  ein eigener `detect.versionCommand` geht vor.
- **Aktualisieren heißt überinstallieren.** Eine neuere Fassung kommt neben die alte in den
  Speicher, Windows wählt je Gerät die beste. Vorher entfernen ließe ein angeschlossenes
  Gerät zwischendurch ohne Treiber.
- **Deinstallieren** sucht das Paket über den Originalnamen und entfernt es mit
  `pnputil /delete-driver oemNN.inf /uninstall`. Das Skript bringt der Typ mit; ein eigenes
  `uninstall.command` geht vor.

## 4. Anlegen

**Liefert der Hersteller ein Archiv:** auspacken, dann *Neues Paket anlegen → Diese Datei
verwenden* und die `.inf` wählen. Der ganze Ordner, in dem sie liegt, wird übernommen.

Wer die EXE selbst angibt, bekommt beim Analysieren gesagt, was sie ist:

> Die Datei ist kein Installer, sondern ein ZIP-Archiv mit Entpacker (57 Dateien). Still
> installieren lässt sie sich so nicht. Darin steckt ein Treiberpaket:
> pd9700w603avt64ger/x64/Driver/x64/bsp970v.inf (Klasse Printer, Version 1.3.0.0) …

Das erkennt `probe.py` für jedes ZIP mit vorangestelltem Entpacker, solange sich kein
Installertyp erkennen ließ. Stecken statt einer `.inf` eine `.msi` oder nur EXE-Dateien
darin, steht das da.

**Was geprüft wird, bevor gebaut wird:** Fehlt die Katalogdatei, die die `.inf` nennt, ist
das ein Fehler im Bestätigungsfenster — sie ist die Signatur, und ohne sie scheitert
`pnputil` erst am Client. Ob die Signatur gilt, prüft Windows selbst.

## 5. Das Brother-Produkt

`products/brother-pt-9700pc-driver/`: in `files/` liegt der Inhalt von
`x64\Driver\x64\` aus dem Archiv (30 Dateien, 2,3 MB). Die Original-EXE liegt daneben unter
`original/` — nicht in `files/`, sonst käme sie mit ins Paket.

## 6. Was der erste Lauf auf einem Client zeigen muss

Nichts davon lässt sich ohne Client entscheiden:

1. **Ob `pnputil.exe` aus der WinBatch-Sektion erreichbar ist.** Laut opsi-script-Handbuch
   ist opsi-script ein 32-Bit-Programm, und Zugriffe auf `system32` gehen nach `SysWOW64` —
   dort gibt es `pnputil.exe` nicht. Für `dism.exe` (Typ `msu`) gilt dasselbe, und das läuft
   auf den Clients. Wird das Programm hier trotzdem nicht gefunden, gehört `/64Bit` an den
   Aufruf von `WinBatch_ofw_install`.
2. **Ob `Get-WindowsDriver -Online` unter SYSTEM liefert, was die Erkennung erwartet:**
   `OriginalFileName` als Pfad, der auf `\bsp970v.inf` endet, und `Version` als `1.3.0.0`.
   Im Log steht nach der Installation „Verifikation erfolgreich: Version 1.3.0.0 ist
   installiert". Steht dort statt dessen eine Abweichung, nennt die Warnung den Wert, den
   Windows meldet.
3. **Ob 259 kommt, wenn der Drucker nicht steckt** — und 0, wenn er steckt.
4. **Ob der Drucker nach dem Einstecken von selbst erscheint**, ohne dass Windows nach einem
   Treiber fragt.
5. **Ob der Treiber von 2011 unter Windows 11 25H2 druckt.** Das entscheidet nicht dieses
   Framework.
6. **Deinstallation:** danach nennt `pnputil /enum-drivers` kein Paket mit Originalname
   `bsp970v.inf` mehr.

### Prüfliste

- [ ] Paket bauen und einspielen, Produkt einem Testclient zuweisen, Drucker **nicht**
      angeschlossen
- [ ] Log: „Installer beendet mit Exitcode 259", darunter „Bedeutung des Exitcodes [259] …"
- [ ] Log: „Verifikation erfolgreich: Version 1.3.0.0 ist installiert"
- [ ] am Client: `pnputil /enum-drivers` nennt ein Paket mit Originalname `bsp970v.inf`
- [ ] Drucker einstecken: er erscheint unter *Drucker & Scanner* ohne Rückfrage
- [ ] Testdruck
- [ ] *setup* erneut setzen: „bereits in der Soll-Version installiert — nichts zu tun"
- [ ] *uninstall* setzen: Log „Verifikation erfolgreich: das Produkt ist entfernt",
      `pnputil /enum-drivers` nennt das Paket nicht mehr
