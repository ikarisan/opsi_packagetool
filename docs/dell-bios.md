# BIOS-/UEFI-Updates für Dell-Geräte

Stand: September 2026. **Der Ablauf ist gebaut, auf einem echten Gerät aber noch nicht
gelaufen.** Vor dem ersten Ausrollen steht ein Test von Hand (Abschnitt 3) — an ihm hängt,
ob es ohne BIOS-Kennwort geht.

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
   ([windows-updates.md](windows-updates.md)).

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

`install.rebootBlockingProcesses` sticht jede Einstellung: läuft einer dieser Prozesse,
startet opsi nie von allein neu.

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
| 13 | erfolgreich, Folgeupdates offen | ok |
| 14 | Neustart nötig, Folgeupdates offen | Neustart |

**Code 5 ist eine Beruhigung:** ein DUP auf dem falschen Modell bricht ab, ohne zu flashen,
und lässt sich laut Dell auch mit `/f` nicht überreden. Eine versehentliche Zuweisung
scheitert gefahrlos — und wird als Fehler gemeldet, damit im Inventar nirgends „installed"
für ein BIOS steht, das nie geflasht wurde.

## 6. Offen: das BIOS-Administratorkennwort

Alle Geräte haben eines gesetzt. Dell schreibt: *„If a BIOS password is set, then the
update executable prompts the user for a password"* und nennt `/p=<kennwort>`
([KB 000148745][kb-dup]). Beobachtet wurde dagegen, dass ein Doppelklick **nicht** nach
einem Kennwort fragt.

Der begriffliche Unterschied, der das erklären könnte:

* Das Administratorkennwort authentifiziert **einen Bediener**, der Einstellungen ändern
  will — Bootreihenfolge, Secure Boot, Virtualisierung.
* Ein UEFI-Capsule-Update authentifiziert **die Firmware selbst**, über Dells Signatur.
  Windows Update liefert Dell-Firmware auf genau diesem Weg (ESRT) — deshalb ist dort
  nichts einzutippen.

Ob Dell den Capsule-Weg zusätzlich am Kennwort festmacht, ist Firmware-Politik des
jeweiligen Modells. Dass es bei fwupd einen offenen Wunsch [„Support Dell admin password
protected bios updates"][fwupd] gibt, zeigt: auf manchen Dell-Systemen greift es sehr wohl.
Der Test in Abschnitt 3 entscheidet es.

**Falls ein Kennwort nötig ist:** opsi hat keinen Geheimnisspeicher. Eine Property steht im
Klartext in der Datenbank und reist im Paket mit — deshalb ist dafür nichts eingebaut. Der
naheliegende Weg wäre Dell Command | Update mit `-encryptedPassword` und
`-encryptionKey`, als eigenes Vorhaben.

## 7. Ein neues BIOS-Produkt anlegen

* **`[source] version` ist Pflicht** und der Build bricht ohne sie ab. `probe.py` liest aus
  der EXE die Version des Update-Rahmens, nicht die des BIOS. Die BIOS-Version steht auf der
  Dell-Downloadseite; sie muss so aussehen, wie das BIOS-Setup sie anzeigt — dagegen prüft
  der Client. Numerische Angaben (`1.28.0`) werden als Version verglichen, ältere Formate wie
  `A15` nur auf Gleichheit.
* **`install.exitCodesOk = [0]`.** Die Vorlage für Programme enthält `[0, 3010, 1641]` —
  Windows-Installer-Codes, die ein DUP nie zurückgibt.
* **`[property_defaults] reboot_policy = "allow"`**, siehe Abschnitt 2.
* **`install.rebootBlockingProcesses`** füllen, wo ein unangekündigter Neustart Arbeit kostet.

`newproduct.py` schreibt das so vor, **wenn** der Typ `delldup` bekannt ist. `probe.py`
erkennt ein DUP noch nicht; bis eine echte Datei vorliegt, wird der Typ im
Bestätigungsfenster gesetzt.

**Ein Produkt je Modell.** Ein Sammelprodukt müsste jedem Client die BIOS-Dateien *aller*
Modelle mitliefern. Dass manche UEFI-Pakete für mehrere Modelle gelten, ist später zu klären.

**Keine Deinstallation.** Der Typ `delldup` ist mit `removable = False` eingetragen:

1. Eine angeforderte Deinstallation schlägt mit Begründung fehl, statt stillen Erfolg zu
   melden. Ein Downgrade wäre ein eigener Vorgang mit `/f` und eigenem Produkt.
2. Beim **Aktualisieren** entfällt der Schritt „Vorversion entfernen" — ohne das bräche
   jedes Firmware-Update an einem Schritt ab, den es gar nicht braucht.

---

## Verwandte Notizen

Der Grundsatz aus [download-adressen.md](download-adressen.md) gilt hier verschärft: Dell
verteilt BIOS-Dateien über modell- und versionsgebundene Adressen (`driverid=D5F6V`). Eine
versionslose Adresse gibt es nicht — die Datei wird von Hand abgelegt, `[source] url` bleibt
leer.

Die Schalter: [Dell KB 000136752][kb-schalter]. `/l=` darf in Anführungszeichen stehen.

[dup-exit]: https://www.dell.com/support/manuals/en-ae/dell-update-packages/dup_framework_23.12.00_ug_pub/exit-codes-for-cli?guid=guid-709bb23f-1f40-492f-8774-bbed273df825&lang=en-us
[kb-dup]: https://www.dell.com/support/kbdoc/en-us/000148745/dup-bios-updates
[kb-schalter]: https://www.dell.com/support/kbdoc/en-us/000136752/command-line-switches-for-dell-bios-updates
[loftin]: https://blog.loftinnc.com/dell-update-package-command-line-reference-and-exit-codes
[fwupd]: https://github.com/fwupd/fwupd/issues/2370
