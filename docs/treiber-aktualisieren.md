# Treiber-Updates für bestehende Windows-Installationen

Stand: September 2026. **Nichts davon ist in diesem Framework gebaut, und ausprobiert ist es
auch noch nicht.** Der Weg führt über ein fertiges uib-Produkt, `opsi-win-driver-update`.
Diese Notiz hält fest, wie er arbeitet, was er voraussetzt und wo er aufhört — damit die
Recherche nicht zweimal gemacht werden muss.

Geltungsbereich: Dell-Notebooks mit Windows 11 x64. Die Clients haben kein Internet;
Windows Update, das Treiber sonst nebenbei mitbringt, fällt damit als Quelle aus.

> **Abgrenzung.** Hier geht es um die Treiber, die zur Hardware des Rechners gehören —
> Chipsatz, Netzwerk, Grafik —, zugeordnet über Hersteller und Modell. Ein **einzelnes
> Gerät**, das an beliebigen Rechnern hängen kann (ein Etikettendrucker, ein Scanner), ist
> ein anderer Fall, und der ist seit Oktober 2026 gebaut: der Installertyp `treiberpaket`
> spielt eine `.inf` samt Katalog über `pnputil` ein. Siehe
> [inf-treiberpakete.md](inf-treiberpakete.md).

---

## 1. Was das Produkt tut — und was nicht

`opsi-win-driver-update` ist ein Localboot-Produkt von uib (aktuell `4.3.0.1-1`, im freien
Paketrepository). Es nimmt das Treiberrepository eines **Netboot-Produkts** — also das
Verzeichnis, aus dem eine Betriebssysteminstallation ihre Treiber zieht — und installiert
daraus auf einem bereits laufenden Windows.

Entscheidend ist, was es **nicht** tut: Es lädt nichts nach. Neue Treiberstände holst du
weiterhin von Hand bei Dell oder Intel und legst sie auf das Depot. Das Produkt spart das
Verteilen, nicht das Beschaffen.

Ebenfalls nicht enthalten: Firmware. BIOS, Intel ME/CSME, Thunderbolt und TPM laufen über
andere Wege — für das BIOS siehe [dell-bios-updates.md](dell-bios-updates.md), wo das Thema zurückgestellt
ist.

Laut Doku ist das Produkt **nicht für Clients mit der WAN-Erweiterung** geeignet.

---

## 2. Das Verzeichnis, aus dem es liest

```
/var/lib/opsi/depot/win11-x64/
├── setup.py, unattend.xml
├── winpe/
├── opsi/, custom/
├── installfiles/        <- LEER, siehe Abschnitt 5
└── drivers/
    └── drivers/
        ├── preferred/
        ├── exclude/
        └── additional/
            └── byAudit/
                └── Dell Inc./
                    └── Latitude 5501/    <- hierhin gehören die Treiber
```

Im Normalfall (`driver_path = auto`) benutzt das Produkt den Zweig **`byAudit`**. Dort
ordnet opsi Treiber über Hersteller und Modell aus der Hardware-Inventarisierung zu, in
dieser Reihenfolge:

1. `<vendor>/<model> (<sku>)`
2. `<vendor>/<model>`
3. Hersteller und Modell des Mainboards

Die Namen müssen den Inventarfeldern entsprechen. Die Sonderzeichen `< > ? " : | \ / *`
ersetzt opsi dabei intern durch einen Unterstrich.

**Was aussortiert wird**, bevor überhaupt installiert wird:

| Immer verworfen | Zusätzlich auf 64-Bit-Systemen |
|---|---|
| `autorun.inf`, `WINXP`, `XP`, `WIN200`, `WIN2K`, `VISTA`, `WINPE` | `32`, `x86`, `DrvBin32`, `WIN32`, `IA32`, `IA-32` |

---

## 3. Einrichten

**1. Beide Pakete auf das Depot holen.** Das Netboot-Produkt wird nur als Hülle für das
Treiberverzeichnis gebraucht (rund 1 MB, Version `4.3.0.6-2`), nicht zum Installieren:

```
opsi-package-updater -v install win11-x64
opsi-package-updater -v install opsi-win-driver-update
```

**2. Treiber ablegen.** Bei Dell ist die Quelle der *Driver Pack* (CAB) für das Modell und
Windows 11. Auspacken, Inhalt nach
`/var/lib/opsi/depot/win11-x64/drivers/drivers/additional/byAudit/Dell Inc./Latitude 5501/`.
Bequemer geht es über die *Automatisierte Treiberintegration* in configed, die das
Hochladen und Einsortieren übernimmt.

**3. Rechte und Verknüpfungen erneuern** — nach jedem neuen Treiberstand:

```
opsi-set-rights /var/lib/opsi/depot/win11-x64/drivers
```

Danach im Verzeichnis des Netboot-Produkts `./create_driver_links.py` ausführen.

**4. Vorher nachsehen, was ein Client bekäme:**

```
./show_drivers.py <clientname>
```

**5. Zuweisen.** `opsi-win-driver-update` auf `setup`, `win11-x64` bleibt auf `none`.

---

## 4. Die Properties

| Property | Vorgabe | Bedeutung |
|---|---|---|
| `driver_path` | `auto` | `auto` = aus dem Netboot-Produkt. Ein eigener Pfad wird **nicht** nach Hersteller/Modell gefiltert, sondern komplett verwendet |
| `netbootproduct` | `auto` | `auto` versucht zu erkennen, womit das laufende Windows installiert wurde |
| `force_import_cert_from_sys` | `false` | erlaubt nicht korrekt signierte Treiber, indem das Zertifikat aus der `.sys` in den Zertifikatspeicher importiert wird |
| `force_reinstallation` | `false` | installiert auch dann, wenn die Repo-Version schon installiert scheint |

`netbootproduct = auto` geht bei Geräten ins Leere, die **nicht** über opsi aufgesetzt
wurden. Dort gehört `win11-x64` fest eingetragen.

---

## 5. Warum unter `win11-x64` kein Windows liegen muss

`installfiles/` kommt leer und darf leer bleiben. Erst wer tatsächlich per Netboot
installieren will, kopiert dorthin den Inhalt der Windows-DVD.
`opsi-win-driver-update` fasst das Verzeichnis nie an.

**Die Properties von `win11-x64` sind hier ohne Belang.** `administrator_password`,
`fullname`, `orgname` und der Rest wirken ausschließlich, wenn das Netboot-Produkt selbst
läuft und daraus `unattend.xml` erzeugt wird. Gelesen werden aus dem Produkt nur Dateien.

Das Risiko liegt woanders: Setzt jemand `win11-x64` bei einem Client auf `setup`, bekommt
der Client eine PXE-Konfiguration und liefe beim nächsten **Netzwerkstart** in die
Betriebssysteminstallation. Ob das von allein passiert, hängt an der Bootreihenfolge.

> An welcher Stelle `setup.py` bemerkt, dass `installfiles/` leer ist — vor oder nach dem
> Partitionieren —, ist ungeprüft. Das leere Verzeichnis ist deshalb **kein**
> Sicherheitsnetz.

Absichern per Rechten geht kaum: Die Benutzerrollen sind eine kostenpflichtige Erweiterung,
sie schränken nach Depots und Lesezugriff ein, **nicht je Produkt**, und laut Doku wirken
sie nur in configed, nicht auf der JSON-RPC-Schnittstelle. Ein „dieses Produkt darf niemand
auf setup setzen" gibt es nicht.

---

## 6. Der Weg ohne Netboot-Produkt: `driver_path`

Statt `auto` nimmt das Property einen Pfad **aus Sicht des Clients**. Für verwandte Zwecke
tauchen im opsi-Forum UNC-Pfade auf die Depotfreigabe auf, in der Art
`\\opsi\opsi_depot\win11-x64\drivers\drivers\preferred`.

Was dort liegt, wird komplett verwendet — die Zuordnung nach Hersteller und Modell entfällt,
es greifen nur die Muster-Filter aus Abschnitt 2. Bei einer Zuweisung je Modell ist das
brauchbar, bei gemischtem Bestand nicht.

Wie genau das Skript den Pfad auflöst, ob es auch das von opsi-script gemountete Laufwerk
akzeptiert, ist **ungeprüft**. Nach dem Einspielen beantwortet das Skript auf dem Depot die
Frage selbst:

```
grep -rn -i "driver_path" /var/lib/opsi/depot/opsi-win-driver-update/
```

---

## 7. Welche Treiber das überhaupt wert sind

Der Maßstab ist nicht die Schwere einer Lücke, sondern **von wo aus der Treiber erreichbar
ist**. Ein Treiber, den nur angreifen kann, wer ohnehin schon Code auf dem Rechner
ausführt, ist ein anderes Kaliber als einer, der Funkpakete verarbeitet.

**Stufe 1 — WLAN und Bluetooth.** Die einzige Kategorie, die routinemäßiges Nachziehen
verdient. Der Treiber verarbeitet Frames, bevor sich irgendwer authentifiziert hat; es
genügt, dass der Angreifer in Reichweite ist. Kein Klick, kein Benutzer. Ist Bluetooth
flächendeckend entbehrlich, wirkt das Abschalten per Richtlinie besser als jedes Update.

**Stufe 2 — Grafik.** Große Codebasis im Kernel, die untrusted Input verarbeitet:
Videodekodierung, WebGL, Shader — alles Dinge, die eine Webseite auslöst. Der klassische
Weg aus einer kompromittierten Browser-Sandbox in den Kernel.

**Stufe 3 — was gar kein Treiber ist.** Intel ME/CSME (eigener Prozessor unterhalb des
Betriebssystems), Thunderbolt/USB4 (DMA über den Anschluss), TPM-Firmware (relevant bei
BitLocker). Kommt nicht im Treiberpaket. Ob diese Firmware-DUPs am gesetzten
BIOS-Kennwort scheitern wie das BIOS-Update selbst, ist offen — das Kennwort schützt die
BIOS-Einstellungen, nicht zwangsläufig jede Komponente.

**Stufe 4 — der Rest.** Audio, Touchpad, Kartenleser, LAN, Chipsatz: fast ausnahmslos
lokale Rechteausweitung, also erst relevant, wenn der Angreifer schon drauf ist. Eine
Ausnahme sind **Fingerabdruckleser**, falls Windows Hello im Einsatz ist; 2023 wurden die
Sensoren mehrerer Hersteller, Dell eingeschlossen, so weit gebrochen, dass ein Angreifer
mit dem Gerät in der Hand an der Anmeldung vorbeikam.

**Wichtiger als Aktualität: die alten loswerden.** Ein Update ersetzt den anfälligen
Treiber auf dem eigenen Gerät — die alte, gültig signierte Fassung existiert weiter und
lässt sich von einem Angreifer mitbringen und laden (BYOVD). Für einen Dell-Bestand ist das
konkret `dbutil_2_3.sys` (CVE-2021-21551), jahrelang Beipack von Dells eigenen Werkzeugen,
mit Kernel-Schreibzugriff. Die Gegenmaßnahme ist nicht ein neuerer Treiber, sondern die
**Microsoft Vulnerable Driver Blocklist**, unter Windows 11 standardmäßig aktiv. Ein Blick,
ob sie wirklich greift, bringt mehr als drei Treiberpakete.

**Folge für diesen Weg:** Dells Driver Pack ist für die Betriebssysteminstallation gebaut
und hinkt den Einzelupdates hinterher; für Stufe 1 und 2 sind die einzelnen DUPs aktueller,
Stufe 3 ist gar nicht enthalten. Der byAudit-Weg taugt als Grundversorgung — nicht als
Begründung, WLAN und Grafik nicht gesondert im Blick zu behalten.

---

## 8. Offen, vor dem ersten Lauf zu klären

1. Welche Form `driver_path` genau erwartet (Abschnitt 6).
2. Womit das Produkt am Client installiert und ob danach ein Neustart nötig ist.
3. Ob ein versehentlicher Netboot-Lauf mit leerem `installfiles/` die Platte anfasst.
4. Ob `netbootproduct = auto` bei den vorhandenen Geräten greift oder fest gesetzt werden muss.
5. Ob Firmware-DUPs (ME, Thunderbolt) das BIOS-Kennwort verlangen.
6. Wie oft Dell das Driver Pack für das jeweilige Modell überhaupt noch pflegt.

---

## Verwandte Notizen

[dell-bios-updates.md](dell-bios-updates.md) — Firmware desselben Herstellers, zurückgestellt am gesetzten
BIOS-Kennwort. [windows-11-updates.md](windows-11-updates.md) — der andere Weg, auf dem Clients
ohne Internet aktuell bleiben.

Nichts davon berührt dieses Framework: `opsi-win-driver-update` ist ein fremdes Paket, es
hat kein `product.toml`, und im Panel taucht es nicht auf, weil die Produktliste nach dem
eigenen Präfix filtert.

Quellen: [Localboot-Produkte][localboot], [Windows mit opsi installieren][osinstall],
[Benutzerrollen][rollen].

[localboot]: https://docs.opsi.org/opsi-docs-de/4.3/opsi-products/localboot-products.html
[osinstall]: https://docs.opsi.org/opsi-docs-de/4.3/clients/windows-client/os-installation.html
[rollen]: https://docs.opsi.org/opsi-docs-de/4.3/opsi-modules/user-roles.html
