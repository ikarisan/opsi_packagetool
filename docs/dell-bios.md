# BIOS-/UEFI-Updates für Dell-Geräte

Stand: September 2026. **Der Installertyp `delldup` steht, ein BIOS-Produkt gibt es noch
nicht.** Diese Notiz hält fest, was entschieden ist, was noch offen ist und wie sich das
Offene entscheiden lässt — damit die Vorarbeit nicht zweimal gemacht werden muss.

Geltungsbereich: Dell-Notebooks und -Workstations (Precision) mit Windows 11. PowerEdge
und iDRAC sind **nicht** Teil davon.

---

## Der Punkt, an dem der ganze Entwurf hängt

Die EXE von dell.com ist ein *Dell Update Package* (DUP). Sie **flasht nicht selbst.** Sie
prüft, entpackt und legt die Firmware bereit; geflasht wird beim nächsten POST, vor
Windows.

Daraus folgen drei Dinge:

1. Der Erfolgsfall ist **nicht 0, sondern 2** (`REBOOT_REQUIRED`).
2. `/s` ohne `/r` staged und startet **nicht** neu. Genau das, was an Arbeitsplätzen
   gebraucht wird, an denen ein Neustart nicht erzwungen werden soll — der Anwender startet
   neu, wann er will, und das BIOS zieht von selbst nach.
3. **Die Nachverifikation des Frameworks kann hier nicht im selben Lauf greifen.**
   Unmittelbar nach dem Staging meldet `Win32_BIOS` noch die alte Version. Ein BIOS-Produkt
   braucht deshalb zwei Phasen (siehe unten).

## Exitcodes

Aus dem [Dell Update Packages User's Guide][dup-exit]. In `INSTALLER_TYPES` unter
`reboot_codes` und `skip_codes` hinterlegt:

| Code | Name | Bewertung im Framework |
|---|---|---|
| 0 | SUCCESSFUL | ok |
| 1 | UNSUCCESSFUL | **fatal** |
| 2 | REBOOT_REQUIRED | reboot — *der Normalfall bei BIOS* |
| 3 | DEP_SOFT_ERROR | ok mit Warnung (gleiche oder ältere Version) |
| 4 | DEP_HARD_ERROR | **fatal** (meist Zwischenversion nötig) |
| 5 | QUAL_HARD_ERROR | **fatal** (DUP passt nicht zu diesem Modell) |
| 6 | REBOOTING_SYSTEM | reboot (nur bei `/r`) |
| 9 | RPM_VERIFY_FAILED | **fatal** (Datei beschädigt oder manipuliert) |
| 13 | erfolgreich, Folgeupdates offen | ok |
| 14 | Neustart nötig, Folgeupdates offen | reboot |

**Code 5 ist eine Beruhigung:** ein DUP auf dem falschen Modell bricht ab, ohne zu flashen,
und lässt sich laut Dell auch mit `/f` nicht überreden. Eine versehentliche Zuweisung
scheitert gefahrlos.

---

## Offen: das BIOS-Administratorkennwort

Alle Geräte haben eines gesetzt. Dell schreibt: *„If a BIOS password is set, then the
update executable prompts the user for a password"* und nennt `/p=<kennwort>`
([KB 000148745][kb-dup]). Beobachtet wurde dagegen, dass ein Doppelklick **nicht** nach
einem Kennwort fragt.

Der begriffliche Unterschied, der das erklärt:

* Das Administratorkennwort authentifiziert **einen Bediener**, der Einstellungen ändern
  will — Bootreihenfolge, Secure Boot, Virtualisierung.
* Ein UEFI-Capsule-Update authentifiziert **die Firmware selbst**, über Dells Signatur.
  Windows Update liefert Dell-Firmware auf genau diesem Weg (ESRT) — deshalb ist dort
  nichts einzutippen.

Ob Dell den Capsule-Weg zusätzlich am Kennwort festmacht, ist Firmware-Politik des
jeweiligen Modells. Dass es bei fwupd einen offenen Wunsch [„Support Dell admin password
protected bios updates"][fwupd] gibt, zeigt: auf manchen Dell-Systemen greift es sehr wohl.

### Wie sich das entscheiden lässt

Auf **einem entbehrlichen Gerät**:

```powershell
$vorher = (Get-CimInstance Win32_BIOS).SMBIOSBIOSVersion
$p = Start-Process -FilePath "C:\temp\Precision5470.exe" `
                   -ArgumentList "/s","/l=C:\temp\bios-dup.log" -Wait -PassThru
"vorher: $vorher    Exitcode: $($p.ExitCode)"
```

* `2` → ohne Kennwort gestaged. Kein `/p` nötig.
* `1` → blockiert; der Grund steht im Log. Wird `/l=` mit Anführungszeichen abgelehnt,
  liegt das Log unter `%ProgramData%\Dell\UpdatePackage\Log`.

**Beim anschließenden Neustart auf den Bildschirm schauen.** Bei manchen Modellen erscheint
die Kennwortabfrage nicht in Windows, sondern **beim POST**, kurz vor dem Flashen. Für opsi
wäre das der schlimmste Fall: das Staging meldet sauber Erfolg, und das Gerät bleibt beim
Neustart an einem Prompt stehen. Bei Geräten im Homeoffice ein Vor-Ort-Termin.

Danach:

```powershell
(Get-CimInstance Win32_BIOS).SMBIOSBIOSVersion
```

### Falls ein Kennwort nötig ist

**opsi hat keinen Geheimnisspeicher.** Eine Property steht im Klartext in der Datenbank und
reist im Paket mit. Dann wäre eine eigene Lösung nötig — keine Property. Die Frage erledigt
sich womöglich mit dem Test, deshalb ist dafür nichts eingebaut.

---

## Was noch fehlt

Der Installertyp allein baut noch kein BIOS-Produkt. Offen sind:

**Zweiphasigkeit.** Phase 1 staged und schreibt einen Marker *(erwartet 1.28.0, gestaged
am …)*. Phase 2 prüft beim nächsten Lauf `Win32_BIOS.SMBIOSBIOSVersion` gegen die erwartete
Version: passt sie, Marker weg; passt sie nach erfolgtem Neustart nicht, ist das ein echter
Fehlschlag — und erst dann darf er als solcher gemeldet werden. Der Marker macht nebenbei
den Dauerzustand sichtbar, der hier zu erwarten ist: *„seit 43 Tagen ausstehend"*.

**Erkennung.** Ein BIOS steht nicht in der Uninstall-Registry. Die gesamte Erkennungskette
des Frameworks greift nicht; es braucht `Win32_BIOS.SMBIOSBIOSVersion` plus eine
Modellprüfung über `Win32_ComputerSystem.Model` bzw. `SystemSKUNumber`. Zu prüfen ist auch,
ob `CompareDotSeparatedNumbers` mit allen vorkommenden Versionsformaten zurechtkommt —
neuere Modelle melden `1.28.0`, ältere Buchstabenformate wie `A15`.

**Neustart-Politik.** Vorschlag: eine Property mit `nur_pruefen` (nichts stagen, nur
melden), `beim_naechsten_neustart` (Vorgabe), `frist_tage` (danach eskalieren) und `sofort`
(`/s /r`, nur für Testgeräte).

**Preflight.** Netzteil und Ladestand über `Win32_Battery` — aber nur, wenn überhaupt ein
Akku vorhanden ist, sonst scheitern Workstations an einer Prüfung, die sie nicht betrifft.
Der DUP verweigert auf Akku bzw. unter einem Schwellwert; das ist auf einer Notebook-Flotte
der häufigste Fehlschlag und soll als Klartext gemeldet werden, nicht als Code 1.

**BitLocker.** Wird hier nicht genutzt, deshalb kein Aussetzen nötig. Die Prüfung sollte
trotzdem hinein, aber umgekehrt: ist auf einem Gerät wider Erwarten BitLocker aktiv (neues
Image, geänderte Richtlinie), **nicht** stagen, sondern melden. Ein BIOS-Update ändert die
PCR-Messwerte; ohne `Suspend-BitLocker -RebootCount 1` landen die Geräte reihenweise im
Wiederherstellungsschlüssel-Prompt.

**Ein Produkt je Modell.** Ein Sammelprodukt müsste jedem Client die BIOS-Dateien *aller*
Modelle mitliefern — bei fehlendem Internet auf den Clients ein paar hundert MB pro Gerät
für nichts. Dass manche UEFI-Pakete für mehrere Modelle gelten, ist später zu klären.

**Keine Deinstallation.** Der Typ `delldup` ist mit `removable = False` eingetragen. Das hat
zwei Wirkungen, und die zweite ist im Alltag die wichtigere:

1. Eine angeforderte Deinstallation schlägt mit Begründung fehl, statt stillen Erfolg zu
   melden. Ein BIOS lässt sich nicht zurücknehmen; ein Downgrade wäre ein eigener Vorgang
   mit `/f` und eigenem Produkt.
2. Beim **Aktualisieren** entfällt der Schritt „Vorversion entfernen". Ohne das bräche
   jedes Firmware-Update daran ab, dass es keinen Weg zum Entfernen gibt — an einem
   Schritt also, den es gar nicht braucht.

Braucht ein einzelnes Produkt es anders, entscheiden `[uninstall] possible` (kann die
Aktion *Deinstallieren* etwas ausrichten) und `[install] overinstall` (muss beim Update
vorher entfernt werden) in `product.toml`; der Typ gibt nur die Vorgabe.

### Zwei Stolpersteine, die ein Probelauf schon gezeigt hat

**`source.version` muss von Hand gesetzt werden.** Der Build verlangt eine `probe.json`,
und `probe.py` liest bei einer EXE die Versionsressource. Bei einem DUP ist das aber die
Version des Update-Rahmens, nicht die des BIOS — derselbe Fall wie beim
selbstentpackenden Firefox-Installer. Die BIOS-Version steht auf der Dell-Downloadseite und
gehört unter `[source] version`. Ob `probe.py` den DUP-Rahmen so zuverlässig erkennt wie
das 7-Zip-SFX (`InternalName`), ist an einer echten Datei zu prüfen; bis dahin ist der
Eintrag Pflicht und keine Bequemlichkeit.

**`install.exitCodesOk` nicht von einem Programmprodukt übernehmen.** Die Vorlage enthält
`[0, 3010, 1641]` — Windows-Installer-Codes, die ein DUP nie zurückgibt. Für ein
BIOS-Produkt gehört dort `[0]` hinein; alles Weitere kommt aus `reboot_codes` und
`skip_codes` der Typtabelle.

---

## Verwandte Notizen

Der Grundsatz aus [download-adressen.md](download-adressen.md) gilt hier verschärft: Dell
verteilt BIOS-Dateien über modell- und versionsgebundene Adressen (`driverid=D5F6V`). Eine
versionslose Adresse gibt es nicht — die Datei wird von Hand abgelegt, `[source] url` bleibt
leer.

[dup-exit]: https://www.dell.com/support/manuals/en-us/dell-update-packages-v17.10.00/dup_17.10_users_guide/exit-codes-for-cli
[kb-dup]: https://www.dell.com/support/kbdoc/de-de/000148745/dup-bios-updates
[fwupd]: https://github.com/fwupd/fwupd/issues/2370
