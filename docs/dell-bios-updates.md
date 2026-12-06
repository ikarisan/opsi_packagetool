# BIOS-/UEFI-Updates für Dell-Geräte

Stand: September 2026. **Zurückgestellt.** Der Ablauf ist gebaut und am Latitude 5501 von
Hand getestet; der Test hat ein Hindernis ergeben, an dem dieses Framework nichts ändern
kann: Das gesetzte BIOS-Administratorkennwort wird durchgesetzt (Exitcode 7). Es soll gesetzt
bleiben, und ein Techniker hat nicht zu jedem Gerät Zugriff — damit fällt jeder der
möglichen Wege aus, siehe Abschnitt 6. Das Paket `dell-latitude5501-bios` bleibt gebaut und
einsatzbereit liegen; zugewiesen wird es nicht.

Geltungsbereich: Dell-Notebooks und -Workstations (Latitude, Precision) mit Windows 11.
PowerEdge und iDRAC sind **nicht** Teil davon.

---

## 1. Der Punkt, an dem der ganze Entwurf hängt

Die EXE von dell.com ist ein *Dell Update Package* (DUP). Sie **flasht nicht selbst.** Sie
prüft, entpackt und stellt die Firmware bereit; geflasht wird beim nächsten POST, vor
Windows.

Daraus folgen drei Dinge:

1. Der Erfolgsfall ist **nicht 0, sondern 2** (`REBOOT_REQUIRED`).
2. Direkt nach dem Bereitstellen meldet `Win32_BIOS` noch die **alte** Version. Ob das
   Update angekommen ist, lässt sich erst nach dem Neustart sagen.
3. Deshalb läuft ein BIOS-Produkt **zweistufig**, genauso wie das Kumulativupdate
   ([windows-11-updates.md](windows-11-updates.md)).

## 2. Der Ablauf

| Durchgang | Was geschieht |
|---|---|
| **1** | Vorbedingungen prüfen (Abschnitt 4). `Win32_BIOS.SMBIOSBIOSVersion` mit `[source] version` vergleichen. Ist das BIOS älter: `"<datei>.exe" /s /l="<log>"`, Code 2, im Marker `Stage = awaiting-reboot`. Dann Neustart nach `reboot_policy`. |
| **2** | Nach dem Neustart: `Win32_BIOS` erneut lesen. Steht es mindestens auf der Paketversion → *installed*. Sonst → *failed*, mit den häufigen Ursachen im Log und dem DUP-Log dahinter. |

Ist das BIOS schon aktuell oder neuer, wird nichts ausgeführt. Meldet das DUP selbst
Code 3 („gleiche oder ältere Version"), gilt das Produkt als übersprungen, und es wird
**nicht** neu gestartet.

### Kein `/r` — den Neustart regelt `reboot_policy`

Mit `/r` startete das DUP neu, *während opsi-script noch läuft*: das Skript würde mitten im
Lauf beendet, opsi bekäme kein Ergebnis, niemand prüfte nach, und andere Produkte in
derselben Warteschlange würden mit unterbrochen.

Stattdessen startet das Framework neu, gesteuert über die Property **`reboot_policy`**. Sie
lässt sich in configed je Client oder Gruppe umstellen, ohne neu zu bauen:

| `reboot_policy` | Wirkung |
|---|---|
| `allow` (Vorgabe in neuen BIOS-Produkten) | sofort `ExitWindows /ImmediateReboot`. Der ActionRequest bleibt stehen, das Skript läuft nach dem Hochfahren erneut und prüft nach |
| `suppress` | nur bereitstellen. Geflasht wird, wenn der Anwender neu startet. Das Log warnt deutlich, dass bis dahin das alte BIOS läuft |
| `strict` | wie `allow`, stellt aber nichts bereit, solange schon ein Windows-Neustart aussteht |

Die Property `reboot_blocking_processes` sticht jede Einstellung: läuft einer dieser
Prozesse, startet opsi nie von allein neu. Ihre Vorgabe steht als
`install.rebootBlockingProcesses` in `product.toml`, in configed ist sie je Client
änderbar.

**Noch nicht gemessen:** wann bei `suppress` der zweite Durchgang läuft. Ohne `ExitWindows`
endet das Skript normal, und opsi dürfte den ActionRequest dann zurücksetzen — die
Nachprüfung käme erst beim nächsten `setup`, nicht beim nächsten Neustart. Das gilt für das
Kumulativupdate genauso und gehört nach dem ersten Test in beide Notizen.

## 3. Vor dem ersten Ausrollen: der Test von Hand

Auf **einem entbehrlichen Gerät**, mit gesetztem BIOS-Administratorkennwort, am Netzteil:

```powershell
$vorher = (Get-CimInstance Win32_BIOS).SMBIOSBIOSVersion
$p = Start-Process "C:\temp\<Modell>.exe" -ArgumentList '/s','/l="C:\temp\dup.log"' -Wait -PassThru
"vorher: $vorher   Exitcode: $($p.ExitCode)"
```

| Ergebnis | Bedeutung |
|---|---|
| `2` | ohne Kennwort bereitgestellt — weiter mit einem opsi-Produkt |
| `7`, oder `1` mit Kennwort-Hinweis im Log | ein Kennwort ist nötig — siehe Abschnitt 6 |

**Beim anschließenden Neustart auf den Bildschirm schauen.** Bei manchen Modellen erscheint
die Kennwortabfrage nicht in Windows, sondern **beim POST**, kurz vor dem Flashen. Für opsi
wäre das der schlimmste Fall: das Bereitstellen meldet sauber Erfolg, und das Gerät bleibt
beim Neustart an einem Prompt stehen. Bei Geräten im Homeoffice ein Vor-Ort-Termin.

Danach:

```powershell
(Get-CimInstance Win32_BIOS).SMBIOSBIOSVersion
```

Zum Schluss dasselbe **ohne Netzteil**, um Exitcode und Log-Text festzuhalten. Die Ergebnisse
gehören hierher.

### Gemessen am 18.09.2026

Gerät: Latitude 5501, DUP für BIOS 1.44.0 (Treiber-ID CJD8N), Dell Firmware Update Utility
4.2.95, Aufruf `/s /l=`:

```
Error: Invalid Password(s)
The flash program will now exit due to incorrect password entry.
Exit Code = 7 (Password Validation failure)
```

Zwischen Start und Abbruch lagen zwei Sekunden; geflasht wurde nichts, ein Neustand wurde
nicht bereitgestellt. Damit ist die Frage aus Abschnitt 6 beantwortet: **Auf diesem Modell
authentifiziert das DUP den Bediener am Administratorkennwort.** Die Beobachtung, dass ein
Doppelklick nicht nach dem Kennwort fragt, trägt also nicht — im stillen Modus scheitert es
sofort.

Offen bleibt der Lauf ohne Netzteil; er ist erst interessant, wenn das Kennwort geklärt ist.

## 4. Was vorher geprüft wird

Nur im ersten Durchgang — der zweite prüft nach und soll nicht daran scheitern, dass
inzwischen jemand das Netzteil gezogen hat.

| Prüfung | Warum |
|---|---|
| Hersteller beginnt mit „Dell" | ein DUP auf fremder Hardware bricht zwar selbst ab, aber mit einem nichtssagenden Code |
| Netzteil angeschlossen — nur, wenn `Win32_Battery` einen Akku kennt | ohne Netzteil verweigert das DUP; auf einer Notebook-Flotte der häufigste Fehlschlag. Workstations ohne Akku betrifft die Prüfung nicht. Der Ladestand steht nur im Log, eine Schwelle hat Dell nicht dokumentiert. `/forceit` wird **nicht** benutzt |
| BitLocker schützt die Systempartition **nicht** | wird derzeit nicht genutzt. Ist es auf einem Gerät doch aktiv, wird nichts bereitgestellt: ein BIOS-Update ändert die TPM-Messwerte, ohne `Suspend-BitLocker` startet das Gerät in die Abfrage des Wiederherstellungsschlüssels. Bewusst **kein** automatisches Aussetzen |

Ob das Update zum **Modell** passt, prüft das DUP selbst (Code 5) — eine eigene Modellliste
müsste für jedes Gerät von Hand gepflegt werden und könnte sich irren, wo das DUP es nicht
tut. Hersteller, Modell und SKU stehen im Log.

## 5. Exitcodes

Aus dem [Dell Update Package User's Guide][dup-exit]. `reboot_codes` und `skip_codes` stehen
in `INSTALLER_TYPES`, die Klartexte in `Sub_ofw_explain_exitcode`.

| Code | Name | Bewertung im Framework |
|---|---|---|
| 0 | SUCCESSFUL | ok |
| 1 | UNSUCCESSFUL | **fatal** |
| 2 | REBOOT_REQUIRED | Neustart — *der Normalfall bei BIOS* |
| 3 | DEP_SOFT_ERROR | übersprungen, **kein** Neustart (gleiche oder ältere Version) |
| 4 | DEP_HARD_ERROR | **fatal** (meist Zwischenversion nötig) |
| 5 | QUAL_HARD_ERROR | **fatal** — DUP passt nicht zu diesem Modell, nichts geflasht |
| 6 | REBOOTING_SYSTEM | Neustart (kommt nur mit `/r`, das wir nicht benutzen) |
| 7 | PASSWORD_ERROR | **fatal** — Kennwort fehlt oder falsch. Nicht in Dells Tabelle, belegt nur [bei einem Dritten][loftin] |
| 9 | RPM_VERIFY_FAILED | **fatal** (Datei beschädigt oder manipuliert) |
| 13 | erfolgreich, Folgeupdates offen | **derzeit fatal**: Der Typ führt 13 nicht unter den Erfolgscodes, und das Produkt erlaubt nur `exitCodesOk = [0]`. Soll 13 als Erfolg zählen, gehört es in `install.exitCodesOk` |
| 14 | Neustart nötig, Folgeupdates offen | Neustart |

**Code 5 ist eine Beruhigung:** ein DUP auf dem falschen Modell bricht ab, ohne zu flashen,
und lässt sich laut Dell auch mit `/f` nicht überreden. Eine versehentliche Zuweisung
scheitert gefahrlos — und wird als Fehler gemeldet, damit im Inventar nirgends „installed"
für ein BIOS steht, das nie geflasht wurde.

## 6. Das BIOS-Administratorkennwort — der Knackpunkt

Alle Geräte haben eines gesetzt, und der Test hat gezeigt: Es wird durchgesetzt. Dell
schreibt dazu *„If a BIOS password is set, then the update executable prompts the user for a
password"* und nennt `/p=<kennwort>` ([KB 000148745][kb-dup]).

Der Unterschied, auf den es ankommt:

* Das Administratorkennwort authentifiziert **einen Bediener**, der Einstellungen ändert.
  Das DUP zählt als Bediener — deshalb Exitcode 7.
* Ein UEFI-Capsule-Update authentifiziert **die Firmware selbst**, über Dells Signatur.
  Dell sagt das ausdrücklich: *„Dell Command | Update does not use a capsule BIOS update
  method that can securely bypass the BIOS password"*, während *„Windows Update, Autopatch,
  and Windows Update for Business uses the Dell capsule BIOS update method"*
  ([Dell Command | Endpoint Configure][dcec]).

Damit stehen vier Wege offen, und keiner davon ist „das Paket weiterbauen":

| Weg | Was er kostet |
|---|---|
| **Capsule über Windows Update** | Der einzige Weg, der ohne Geheimnis auf dem Client auskommt. Setzt *UEFI Capsule Firmware Updates* im BIOS-Setup voraus **und** dass die Clients Firmware von Windows Update beziehen dürfen — bei Geräten ohne Internetzugang also nicht ohne weiteres |
| **Kennwort mitgeben** (`/p=`) | Scheidet aus: Das Kennwort stünde im Klartext in der opsi-Datenbank, im Paket und — weil das DUP die Kommandozeile protokolliert — in `dup.log` und im opsi-Log jedes Clients |
| **Dell Command \| Update** mit `-encryptionkey` und `-encryptedpassword` | Das Kennwort liegt verschlüsselt vor, aber Schlüssel und Chiffrat müssen beide auf den Client — zusammen sind sie das Kennwort. Sicherheitsgewinn gegenüber Klartext: begrenzt. Eigenes Vorhaben, ohne dieses Framework |
| **Kennwort entfernen**, flashen, wieder setzen | Dells eigene Empfehlung für den Fall ([KB 000206452][kb-nopw]) ist schlicht *„Remove the configured BIOS Password"*. Das Setzen ginge über Dell Command \| Configure — braucht aber wieder das alte Kennwort auf dem Client |

**Was das Framework tut:** nichts davon. Exitcode 7 wird als Fehlschlag mit Klartext
gemeldet, und im Log steht, warum bewusst kein Kennwort übergeben wird. Ein BIOS-Produkt
lässt sich bauen und zuweisen — es wird auf Geräten mit Kennwort nur nichts ausrichten.

### Warum es auch anderswo nicht eleganter geht

Die Frage liegt nahe, wie SCCM, MDT und Konsorten das lösen. Unspektakulär:

* **Task Sequence mit `/p=`** — das Kennwort steht in einer TS-Variablen und geht als
  Klartext auf die Kommandozeile. Es lebt nur so lange wie der Lauf, kann aber im
  `smsts.log` landen.
* **Flashen während der Betriebssysteminstallation**, in WinPE, *bevor* das Kennwort gesetzt
  wird. Deshalb taucht `Flash64W.exe` fast immer in OSD-Zusammenhängen auf — das Werkzeug
  ist ein 64-Bit-Wrapper um dieselbe DUP-Mechanik und kennt `/p=` genauso, es umgeht nichts.
* **Kennwort kurz entfernen und danach wieder setzen**, per Dell Command \| Configure.
* **Capsule über Windows Update** — der einzige Weg ohne Geheimnis auf dem Gerät.

Ein fünfter Weg ist nicht in Sicht. Jedes System, das ein Dell-BIOS auf laufendem Windows
mit gesetztem Kennwort flasht, hat das Kennwort in irgendeiner Form auf dem Gerät; der
Unterschied ist nur, wie lange und wo.

### Die Entscheidung

Das Kennwort bleibt gesetzt, und auf einen Techniker vor Ort ist nicht bei jedem Gerät zu
zählen. Damit fallen beide praktikablen Wege weg, und BIOS-Updates über opsi sind
**zurückgestellt**. Wieder aufgenommen wird das Thema, wenn sich eine der Voraussetzungen
ändert:

* die Clients dürfen Firmware über Windows Update beziehen (Capsule-Weg, ohne Geheimnis), oder
* es gibt eine bewusste Entscheidung, Kennwortmaterial auf die Clients zu verteilen, oder
* die Geräte werden ohnehin neu aufgesetzt — dann ist das BIOS-Update Teil der
  Betriebssysteminstallation, wo noch kein Kennwort gesetzt ist.

## 7. Ein neues BIOS-Produkt anlegen

* **`[source] version` ist Pflicht** und der Build bricht ohne sie ab. `probe.py` liest aus
  der EXE die Version des Update-Rahmens, nicht die des BIOS. Die BIOS-Version steht auf der
  Dell-Downloadseite; sie muss so aussehen, wie das BIOS-Setup sie anzeigt — dagegen prüft
  der Client. Numerische Angaben (`1.28.0`) werden als Version verglichen, ältere Formate wie
  `A15` nur auf Gleichheit.
* **`install.exitCodesOk = [0]`.** Die Vorlage für Programme enthält `[0, 3010, 1641]` —
  Windows-Installer-Codes, die ein DUP nie zurückgibt.
* **`[property_defaults] reboot_policy = "allow"`**, siehe Abschnitt 2.
* **`install.rebootBlockingProcesses`** füllen, wo ein unangekündigter Neustart Arbeit
  kostet — das ist die Vorgabe der gleichnamigen Property.

`probe.py` erkennt ein DUP an den Zeichenketten `Dell Update Package` (ältere Pakete) und
`Dell Firmware Update` (die neuere EXE mit `InternalName = DFU.exe`), jeweils in ASCII und
UTF-16. *Analysieren* trägt den Typ also von sich aus als `delldup` ein.

Das erste solche Produkt liegt als `products/dell-latitude5501-bios/` vor — System-BIOS
1.44.0 für Latitude 5401/5501 und Precision 3541 (Dell-Treiber-ID CJD8N). Seine Eckwerte:

```toml
[source]
type    = "delldup"
version = "1.44.0"        # BIOS-Version von der Dell-Seite, nicht die 4.2.95 der Datei

[install]
exitCodesOk             = [0]
rebootBlockingProcesses = ["OUTLOOK", "WINWORD", "EXCEL", "POWERPNT",
                           "ms-teams", "firefox", "chrome", "msedge"]
minSpaceMB              = 500

[property_defaults]
reboot_policy = "allow"
copy_to_local = true
```

`copy_to_local`, weil das DUP entpackt und die Firmware ablegt — das soll nicht über die
Depot-Freigabe laufen.

**Ein Produkt je Modell.** Ein Sammelprodukt müsste jedem Client die BIOS-Dateien *aller*
Modelle mitliefern. Dass manche UEFI-Pakete für mehrere Modelle gelten, ist später zu klären.

**Keine Deinstallation.** Der Typ `delldup` ist mit `removable = False` eingetragen:

1. Eine angeforderte Deinstallation schlägt mit Begründung fehl, statt stillen Erfolg zu
   melden. Ein Downgrade wäre ein eigener Vorgang mit `/f` und eigenem Produkt.
2. Beim **Aktualisieren** entfällt der Schritt „Vorversion entfernen" — ohne das bräche
   jedes Firmware-Update an einem Schritt ab, den es gar nicht braucht.

---

## Verwandte Notizen

Der Grundsatz aus [download-adressen-hintergrund.md](download-adressen-hintergrund.md) gilt hier verschärft: Dell
verteilt BIOS-Dateien über modell- und versionsgebundene Adressen (`driverid=D5F6V`). Eine
versionslose Adresse gibt es nicht — die Datei wird von Hand abgelegt, `[source] url` bleibt
leer.

Die Schalter: [Dell KB 000136752][kb-schalter]. `/l=` darf in Anführungszeichen stehen.

[dup-exit]: https://www.dell.com/support/manuals/en-ae/dell-update-packages/dup_framework_23.12.00_ug_pub/exit-codes-for-cli?guid=guid-709bb23f-1f40-492f-8774-bbed273df825&lang=en-us
[kb-dup]: https://www.dell.com/support/kbdoc/en-us/000148745/dup-bios-updates
[kb-schalter]: https://www.dell.com/support/kbdoc/en-us/000136752/command-line-switches-for-dell-bios-updates
[loftin]: https://blog.loftinnc.com/dell-update-package-command-line-reference-and-exit-codes
[fwupd]: https://github.com/fwupd/fwupd/issues/2370
[dcec]: https://www.dell.com/support/manuals/en-us/command-endpoint-configure/dcec_ug/how-do-i-pass-a-unique-per-device-password-to-dell-command-update-so-that-it-can-update-the-firmwa~
[kb-nopw]: https://www.dell.com/support/kbdoc/en-us/000206452/dell-update-du-tool-fail-to-upgrade-bios-on-computers-having-bios-admin-password-configured
