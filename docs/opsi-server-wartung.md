# Hilfsskripte für den opsi-Server (`maintenance/`)

Vier einzelne Skripte, die **nicht zum Framework gehören**: Weder das Panel noch der Bau ruft sie
auf, und kein Test deckt sie ab (Stand Dezember 2026). Sie liegen hier, weil sie bei der Arbeit
mit dem opsi-Server nützlich waren.

| Skript | Läuft auf | Was es tut | Ändert etwas? |
|---|---|---|---|
| [`opsi_create_clients.py`](../maintenance/opsi_create_clients.py) | opsi-Server, als root | legt opsi-Clients aus einer Hostliste an und schreibt je Client eine `install.conf` | ja: Clients im opsi-Server, Dateien unter `--outdir` |
| [`oca_crypt_password.py`](../maintenance/oca_crypt_password.py) | überall mit Python 3 | erzeugt und entschlüsselt `{crypt}`-Zeichenfolgen des `oca-installation-helper` | nein |
| [`oca-crypt-password.ps1`](../maintenance/oca-crypt-password.ps1) | Windows PowerShell 5.1 oder 7 | dasselbe wie das Python-Skript | nein |
| [`delete_netboot_products.sh`](../maintenance/delete_netboot_products.sh) | opsi-Server | deinstalliert alle Netboot-Produkte bis auf eine feste Liste | **ja, löscht** |

**Hinweis zum Ort:** `maintenance/` liegt im Stamm des Repositorys und geht mit *Hochladen* auf
den Server (ausgenommen sind nur `build/`, `dist/` und `logs/`). Dort liegen die Skripte also
bereits, dort laufen sie auch. Das Panel führt sie nicht aus.

> **Vorsicht:** Zwei der Skripte ändern den **produktiven** opsi-Server. Beide haben einen
> Probelauf (`--dry-run`) bzw. eine Rückfrage; nimm sie. Automatische Tests gibt es für die
> Skripte nicht.

---

## `opsi_create_clients.py`

Legt aus einer Liste von Rechnernamen opsi-Clients an. Zu jedem Client entsteht eine
`install.conf` für den `oca-installation-helper`, mit einem eigenen, zufälligen Host-Schlüssel.

Voraussetzung: ein funktionierendes `opsi-cli` auf dem Config-Server und root-Rechte.

**Die Liste:** eine Datei, ein Rechnername je Zeile, **ohne** Domäne. Leerzeilen und Zeilen mit `#`
am Anfang werden ignoriert. Namen müssen kleingeschrieben sein können (`a-z`, `0-9`, `-`), höchstens
15 Zeichen (Grenze für Windows-Rechnernamen) und dürfen nicht doppelt vorkommen. Ein einziger Fehler
in der Liste stoppt den Lauf, bevor etwas angelegt wird.

```bash
./opsi_create_clients.py --list rechner.txt --domain opsi.internal \
    --server 192.168.201.6 --outdir /root/opsi-clients --dry-run
```

| Option | Bedeutung |
|---|---|
| `--list` | die Liste der Rechnernamen (Pflicht) |
| `--domain` | DNS-Domäne, die an jeden Namen angehängt wird (Pflicht) |
| `--server` | Adresse des opsi-Dienstes, etwa `192.168.201.6` oder `https://opsi.example:4447` (Pflicht, Standardport 4447) |
| `--outdir` | Ausgabeordner, Vorgabe `./opsi-clients` |
| `--opsi-cli` | Pfad zu `opsi-cli`, Vorgabe `opsi-cli` |
| `--timeout` | Sekunden je `opsi-cli`-Aufruf, Vorgabe 60 |
| `--dry-run` | nur prüfen und berichten, nichts anlegen |

**Je Client:**

1. Prüfen, ob es ihn schon gibt. Wenn ja: `[SKIP]`, der Client wird **nicht** angefasst (der
   Aufruf zum Anlegen könnte einen vorhandenen überschreiben, deshalb ist diese Prüfung Pflicht).
2. Einen zufälligen Host-Schlüssel aus 32 Hexzeichen erzeugen.
3. Die `install.conf` zunächst als Temporärdatei schreiben (Modus 600).
4. `opsi-cli jsonrpc execute host_createOpsiClient …` aufrufen.
5. Prüfen, dass der Client jetzt existiert.
6. Die Datei nach `<outdir>/<Rechnername>.<Domäne>/install.conf` verschieben. Bei einem Fehler
   wird die Temporärdatei entfernt.

Die `install.conf` hat diesen Inhalt (`service_password` ist der Host-Schlüssel):

```
service_address = https://192.168.201.6:4447
service_username = pc01.opsi.internal
service_password = <32 Hexzeichen>
dns_domain = opsi.internal
interactive = false
```

**Rückgabewerte:** `0` alle `[OK]` oder `[SKIP]`, `1` mindestens ein `[FAIL]` (oder abgebrochen),
`2` Aufruf-, Prüf- oder Vorabfehler (es wurde nichts geändert). Das Protokoll steht in
`<outdir>/opsi_create_clients.log`.

**Bekannte Grenze:** Der Host-Schlüssel steht kurz als Kommandozeilenargument von `opsi-cli` in der
Prozessliste des Servers. Behandle die `install.conf` wie ein Kennwort.

## `oca_crypt_password.py` und `oca-crypt-password.ps1`

Beide erzeugen und entschlüsseln die `{crypt}`-Zeichenfolgen, die der `oca-installation-helper`
bei `--encode-password` und `--service-password` verwendet. Sie tun dasselbe, das Python-Skript für
überall, das PowerShell-Skript für Windows ohne Python.

Das Verfahren (laut `ocainstallationhelper/utils.py`, Zweig v4.3): Jedes Zeichen wird um das
passende Zeichen eines festen, öffentlichen Schlüssels verschoben (modulo 256), das Ergebnis als
UTF-8 URL-sicher nach Base64 gewandelt und mit `{crypt}` eingeleitet.

> **Das ist Verschleierung, keine Verschlüsselung.** Der Schlüssel ist öffentlich. Eine
> `{crypt}`-Zeichenfolge ist so vertraulich wie das Kennwort im Klartext. Zeichen oberhalb von
> U+00FF (alles außer ASCII und Latin-1) werden abgelehnt.

```bash
python3 oca_crypt_password.py encode            # fragt das Kennwort verdeckt ab
python3 oca_crypt_password.py encode --stdin    # liest es von der Standardeingabe
python3 oca_crypt_password.py decode '{crypt}w5TDjcOQw5PDjsOr'
python3 oca_crypt_password.py selftest
```

```powershell
.\oca-crypt-password.ps1 encode
.\oca-crypt-password.ps1 decode '{crypt}w5TDjcOQw5PDjsOr'
.\oca-crypt-password.ps1 selftest
```

Das Beispiel `{crypt}w5TDjcOQw5PDjsOr` ist das aus der uib-Dokumentation und steht für `secret`.
`selftest` prüft genau das. Rückgabewerte: `0` in Ordnung, `1` Fehler, `2` Selbsttest gescheitert.

*Hinweis:* In den Kopfkommentaren der Skripte stehen noch die älteren Namen `oca_crypt.py` und
`oca-crypt.ps1`. Gemeint sind die Dateien, wie sie hier heißen.

## `delete_netboot_products.sh`

Deinstalliert **alle** Netboot-Produkte vom opsi-Server, bis auf eine feste Liste. Gedacht, um einen
Server nach einer Installation aufzuräumen, die viele Netboot-Produkte mitbrachte.

**Die Liste steht fest im Skript** (Zeile `KEEP=(...)`), derzeit `win11-x64 ubuntu24-04 memtest86
hwinvent`. Sie gehört zu einer bestimmten Installation. **Vor dem ersten Lauf anpassen.**

Ablauf:

1. Die installierten Netboot-Produkte mit `opsi-cli` auflisten (bricht mit Fehler ab, wenn das
   scheitert oder keine gefunden werden).
2. Prüfen, dass **jedes** Produkt der `KEEP`-Liste vorhanden ist. So fällt ein Tippfehler in einer ID
   auf, bevor etwas passiert.
3. Alles außer der `KEEP`-Liste vormerken; Produkt-IDs mit ungewöhnlichen Zeichen lassen das Skript
   abbrechen.
4. Beide Listen anzeigen, `opsi-cli --dry-run package uninstall …` ausführen und mit
   `Proceed with uninstall? (yes/no)` nachfragen. Nur die Antwort `yes` geht weiter.
5. Das eigentliche `opsi-cli package uninstall …` ausführen und die verbliebenen Netboot-Produkte
   zeigen.

```bash
bash delete_netboot_products.sh
```
