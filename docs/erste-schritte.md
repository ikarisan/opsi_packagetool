# Erste Schritte · First steps

**[Deutsch](#deutsch)** | **[English](#english)**

---

# Deutsch

## Voraussetzungen

- Windows-Arbeitsplatz mit Python 3.11 oder neuer und tkinter sowie OpenSSH-Client
  (unter Windows 10/11 vorhanden). WSL mit `rsync` und 7-Zip sind optional.
- opsi-Server mit Ubuntu 24.04, Python 3.12 und opsi 4.3; `opsi-makepackage`,
  `opsi-package-manager` und `opsi-cli` müssen im Pfad liegen. Der SSH-Benutzer
  benötigt Schreibrechte im Zielverzeichnis.

Die Installeranalyse läuft unter Windows; auf dem Server sind dafür keine zusätzlichen
Pakete nötig.

```mermaid
flowchart LR
    A["Framework klonen"] --> B["Windows: Panel und Produkt anlegen"]
    B --> C["Hochladen"]
    C --> D["Ubuntu: opsi-Paket bauen"]
    D --> E[".opsi nach dist/ abholen"]
```

## Vom Klon zum ersten Paket

<img src="images/hauptfenster.png" alt="Hauptfenster des opsi Panels" width="800">

1. Klone das Framework auf dem Windows-Arbeitsplatz und wechsle in das Verzeichnis:

   ```powershell
   git clone https://github.com/ikarisan/opsi_packagetool.git
   cd opsi_packagetool
   ```

2. Erstelle einen [SSH-Schlüssel](pakete-erstellen.md#21-ssh-schlüssel). Prüfe
   [Framework-Name und Produkt-Präfix](pakete-erstellen.md#22-projektname-und-produkt-präfix-festlegen)
   vor dem ersten Bau; das Präfix wird der opsi-Produkt-ID vorangestellt. Kopiere
   die Vorlage und trage in `conf/config.toml` mindestens Server-Host, Benutzer,
   Zielverzeichnis und Schlüsseldatei ein:

   ```powershell
   copy conf\config.example.toml conf\config.toml
   ```

   Details: [Konfiguration anlegen](pakete-erstellen.md#23-konfiguration-anlegen).
   `conf/config.toml` bleibt lokal.
3. Starte das Panel per Doppelklick auf `opsi_panel.pyw` im Projektwurzelverzeichnis.
   Kopiere unter *Server → Public Key anzeigen* den öffentlichen Schlüssel, hinterlege
   ihn auf dem Server und führe *Server → Verbindung testen* aus. Siehe
   [Schlüssel hinterlegen und prüfen](pakete-erstellen.md#25-schlüssel-auf-dem-server-hinterlegen-und-prüfen).
4. Wähle *Neues Paket anlegen*, gib als Produkt-ID `notepadplusplus` ein und wähle
   *Von dieser Adresse laden* mit der aktuellen MSI-URL des Herstellers oder
   *Diese Datei verwenden* mit einer bereits heruntergeladenen MSI. Die Datei wird
   heruntergeladen bzw. kopiert und analysiert. Bei MSI füllt die Analyse die
   wesentlichen Metadaten meist selbst; prüfe trotzdem die erzeugten `TODO`-Punkte
   und das Protokoll. [Details zum Anlegen](pakete-erstellen.md#30-der-schnelle-weg-neues-paket-anlegen).
5. Wähle das Produkt aus und starte *Alles ausführen*: *Von URL laden* (wenn eine
   Download-Adresse vorhanden ist) → *Analysieren* → *Hochladen* → *Paket bauen*
   auf dem Server → *Paket abholen* nach `dist/`. Prüfe und bestätige die Angaben
   im Analysefenster mit *Übernehmen und weiter*. Nach erfolgreichem Lauf liegt das
   fertige `.opsi`-Paket lokal in `dist/`.

Der erste Erfolg ist der **Paketbau auf dem Server**. Das
[Einspielen ins Depot](pakete-erstellen.md#36-einspielen) und der
[Test auf einem Client](pakete-erstellen.md#37-auf-einem-testclient-prüfen) sind
gesonderte spätere Schritte.

`products/` enthält deine Produktdaten und gehört nicht zum Framework-Repository.
Ein eigenes Produkte-Repository ist für den ersten Bau nicht nötig; Hinweise zur
[separaten Versionierung](pakete-erstellen.md#26-eigene-produkte-das-produkte-repository)
und zu [Beispielprodukten](../examples/README.md) helfen später.

---

# English

## Requirements

- Windows workstation with Python 3.11 or later and tkinter, plus the OpenSSH client
  (present on Windows 10/11). WSL with `rsync` and 7-Zip are optional.
- opsi server with Ubuntu 24.04, Python 3.12 and opsi 4.3; `opsi-makepackage`,
  `opsi-package-manager` and `opsi-cli` must be on the path. The SSH user needs
  write access to the target directory.

Installer analysis runs on Windows; the server needs no additional packages for it.
Panel controls and logs are in German.

```mermaid
flowchart LR
    A["Clone framework"] --> B["Windows: panel and product creation"]
    B --> C["Upload"]
    C --> D["Ubuntu: build opsi package"]
    D --> E["Fetch .opsi to dist/"]
```

## From clone to first package

<img src="images/hauptfenster.png" alt="Main window of the opsi Panel" width="800">

1. Clone the framework on the Windows workstation and enter the directory:

   ```powershell
   git clone https://github.com/ikarisan/opsi_packagetool.git
   cd opsi_packagetool
   ```

2. Create an [SSH key](pakete-erstellen.md#21-ssh-key). Check the
   [framework name and product prefix](pakete-erstellen.md#22-setting-the-project-name-and-product-prefix)
   before the first build; the prefix is added to the opsi product ID. Copy the
   template and enter at least the server host, user, target directory and key file
   in `conf/config.toml`:

   ```powershell
   copy conf\config.example.toml conf\config.toml
   ```

   See [creating the configuration](pakete-erstellen.md#23-creating-the-configuration).
   `conf/config.toml` stays local.
3. Start the panel by double-clicking `opsi_panel.pyw` in the repository root.
   Under *Server → Public Key anzeigen* (show public key), copy the public key,
   authorize it on the server and run *Server → Verbindung testen* (test connection).
   See [adding the key and testing](pakete-erstellen.md#25-adding-the-key-on-the-server-and-testing-it).
4. Choose *Neues Paket anlegen* (create new package), enter product ID
   `notepadplusplus`, and choose *Von dieser Adresse laden* (download from this
   address) with the vendor's current MSI URL or *Diese Datei verwenden* (use this
   file) with an already downloaded MSI. The file is downloaded or copied and
   analysed. MSI analysis usually fills the core metadata; still review the generated
   `TODO` items and the log. [Product creation details](pakete-erstellen.md#30-the-quick-way-neues-paket-anlegen-create-new-package).
5. Select the product and run *Alles ausführen* (run everything): *Von URL laden*
   (download from URL, when an address is configured) → *Analysieren* (analyse) →
   *Hochladen* (upload) → *Paket bauen* (build on the server) → *Paket abholen*
   (fetch to `dist/`). Review and confirm the analysis window with *Übernehmen und
   weiter* (apply and continue). After a successful run the finished `.opsi` package
   is in local `dist/`.

The first success is the **server build**. [Deploying to the depot](pakete-erstellen.md#36-deploying)
and [testing on a client](pakete-erstellen.md#37-testing-on-a-test-client) are separate
later actions.

`products/` holds your product data and is outside the framework repository. A separate
products repository is not required for the first build; see
[separate versioning](pakete-erstellen.md#26-your-own-products-the-products-repository)
and [example products](../examples/README.md) for later.
