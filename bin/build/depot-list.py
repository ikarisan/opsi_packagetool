#!/usr/bin/env python3
"""
depot-list.py - listet die Produkte auf, die auf dem Depot liegen.

Laeuft auf dem opsi-Server und gibt JSON auf stdout aus. Wird vom Panel
ueber SSH aufgerufen ("Serverstand abrufen").

Warum das Dateisystem und nicht opsi-package-manager -l:

  * Es funktioniert auch dann, wenn der opsi-Dienst gerade nicht
    erreichbar ist - die Depot-Freigabe ist das, was die Clients
    tatsaechlich bekommen.
  * Die Ausgabe ist JSON statt eines Textformats, das sich zwischen
    opsi-Versionen aendern koennte.
  * Das Datum gibt es ausschliesslich hier: opsis Datenmodell kennt zu
    einem Produkt auf einem Depot nur productId, productType,
    productVersion, packageVersion, depotId und locked - keinen
    Zeitstempel. Das Aenderungsdatum des Produktverzeichnisses ist der
    naechstliegende verlaessliche Ersatz und bedeutet: wann wurde das
    Produkt zuletzt eingespielt.

Aufruf:  python3 bin/build/depot-list.py <depot-pfad> [praefix]
"""

import datetime as dt
import getpass
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib


LEER = {"version": "", "package_version": "", "name": "", "description": ""}

# Das Repository auf dem Server - dieses Skript liegt in bin/build/.
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def fill_package_times(produkte, depot_path):
    """Fuellt fehlende mtime-Felder aus dem Depot-Verzeichnis nach.

    Die CLI liefert je nach Serverversion zuweilen keinen Zeitstempel; auf
    dem Depot ist das Verzeichnis selbst aber der naechstliegende Wert.
    """
    if not depot_path or not isinstance(produkte, list):
        return produkte

    with os.scandir(depot_path) as entries:
        dir_names = {entry.name for entry in entries if entry.is_dir()}

    for produkt in produkte:
        if not isinstance(produkt, dict):
            continue
        if produkt.get("mtime") not in (None, "", 0):
            continue
        product_id = str(produkt.get("id") or "").strip()
        if not product_id:
            continue
        candidate = os.path.join(depot_path, product_id)
        if os.path.isdir(candidate):
            try:
                produkt["mtime"] = int(os.path.getmtime(candidate))
            except OSError:
                pass
        elif product_id in dir_names:
            try:
                produkt["mtime"] = int(os.path.getmtime(os.path.join(depot_path, product_id)))
            except OSError:
                pass
    return produkte


def parse_maybe_epoch(value):
    """Versucht ein CLI-Datum/Unix-Timestamp in Sekunden umzuwandeln."""
    if value is None or value == "":
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    if not isinstance(value, str):
        return 0
    text = value.strip()
    if not text:
        return 0
    try:
        return int(float(text))
    except ValueError:
        pass
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = dt.datetime.fromisoformat(text)
        if parsed.tzinfo is not None:
            return int(parsed.timestamp())
        return int(parsed.replace(tzinfo=dt.timezone.utc).timestamp())
    except ValueError:
        pass
    for format_string in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M:%S.%f",
        "%Y-%m-%d %H:%M:%S.%f",
        "%Y-%m-%d",
    ):
        try:
            return int(dt.datetime.strptime(text, format_string).timestamp())
        except ValueError:
            continue
    return 0


def parse_opsi_cli_package_list(payload):
    """Normalisiert die JSON-Ausgabe von `opsi-cli package list`.

    Die CLI liefert meist ein Liste von Produktobjekten mit Feldern wie
    `id`, `version`, `packageVersion`, `name` und `description`. Wir machen
    daraus das gleiche Schema wie beim Dateisystem-Parser, damit die GUI
    denselben Codepfad nutzen kann.
    """
    if payload is None:
        return []

    if isinstance(payload, dict):
        payload = payload.get("products") or payload.get("data") or payload.get("items") or []
    if not isinstance(payload, list):
        return []

    produkte = []
    for eintrag in payload:
        if not isinstance(eintrag, dict):
            continue
        product_id = (
            eintrag.get("id")
            or eintrag.get("productId")
            or eintrag.get("product_id")
            or ""
        )
        version = (
            eintrag.get("version")
            or eintrag.get("productVersion")
            or eintrag.get("product_version")
            or ""
        )
        package_version = (
            eintrag.get("packageVersion")
            or eintrag.get("package_version")
            or eintrag.get("packageVersion")
            or ""
        )
        name = eintrag.get("name") or eintrag.get("productName") or ""
        description = eintrag.get("description") or ""
        mtime = parse_maybe_epoch(
            eintrag.get("mtime")
            or eintrag.get("modified")
            or eintrag.get("created")
            or eintrag.get("created_at")
            or eintrag.get("creationTime")
            or eintrag.get("lastModified")
            or 0
        )

        obj = {
            "id": str(product_id),
            "version": str(version),
            "package_version": str(package_version),
            "name": str(name),
            "description": str(description),
            "mtime": int(mtime),
            "problem": "",
        }
        if not obj["id"]:
            continue
        produkte.append(obj)
    return produkte


def read_opsi_cli_package_list(prefix=""):
    """Fragt den aktiven OPSI-Server per cli ab und gibt Produkte im
    selben Format wie die Dateisystem-Variante zurueck.
    """
    cli = shutil.which("opsi-cli")
    if not cli:
        return [], "opsi-cli nicht gefunden"

    try:
        proc = subprocess.run(
            [cli, "--output-format", "json", "package", "list"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        return [], "opsi-cli konnte nicht gestartet werden: " + str(exc)

    ausgabe = (proc.stdout or "") + (proc.stderr or "")
    if proc.returncode != 0:
        return [], (ausgabe.strip() or "opsi-cli package list war nicht erfolgreich")

    try:
        daten = json.loads(ausgabe)
    except ValueError:
        for zeile in reversed(ausgabe.splitlines()):
            zeile = zeile.strip()
            if zeile.startswith("[") or zeile.startswith("{"):
                try:
                    daten = json.loads(zeile)
                    break
                except ValueError:
                    continue
        else:
            return [], "opsi-cli package list gab kein JSON zurueck"

    produkte = parse_opsi_cli_package_list(daten)
    if prefix:
        produkte = [p for p in produkte if str(p["id"]).startswith(prefix)]
    if produkte:
        produkte = fill_package_times(produkte, "/var/lib/opsi/depot")
    return produkte, ""


def lies_datei(pfad):
    """
    Liest eine Datei und benennt das Hindernis, falls es eines gibt.

    Bewusst ueber einen echten Oeffnungsversuch statt ueber
    os.path.isfile(): isfile() liefert auch dann False, wenn die Datei
    sehr wohl existiert, aber das darueberliegende Verzeichnis nicht
    betreten werden darf. Ein Rechteproblem saehe damit aus wie eine
    fehlende Datei - genau die Verwechslung, die diese Funktion
    verhindern soll.

    Rueckgabe: (inhalt oder None, problem als Klartext oder "")
    """
    try:
        with open(pfad, "rb") as handle:
            return handle.read(), ""
    except FileNotFoundError:
        return None, ""
    except PermissionError:
        return None, ("Zugriff verweigert auf " + pfad + " (Benutzer "
                      + getpass.getuser() + ")")
    except OSError as exc:
        return None, "Nicht lesbar: " + pfad + " (" + str(exc) + ")"


def parse_legacy(rohtext):
    """Altformat OPSI/control - Zeilen der Form 'schluessel: wert'."""
    werte = dict(LEER)
    abschnitt = ""
    for zeile in rohtext.splitlines():
        zeile = zeile.rstrip()
        if zeile.startswith("["):
            abschnitt = zeile.strip("[]").lower()
            continue
        if ":" not in zeile:
            continue
        schluessel, _, wert = zeile.partition(":")
        schluessel = schluessel.strip().lower()
        wert = wert.strip()
        if abschnitt == "product" and schluessel == "version":
            werte["version"] = wert
        elif abschnitt == "package" and schluessel == "version":
            werte["package_version"] = wert
        elif abschnitt == "product" and schluessel == "name":
            werte["name"] = wert
        elif abschnitt == "product" and schluessel == "description":
            werte["description"] = wert
    return werte


def read_control(product_dir):
    """
    Liest Version und Paketversion aus der aktuellen TOML-Control-Datei,
    ersatzweise aus dem Altformat OPSI/control - damit auch Pakete
    auftauchen, die nicht mit diesem Framework gebaut wurden.

    Zusaetzlich zu den Werten wird "problem" gefuellt: der Grund, warum
    nichts gelesen werden konnte. Fruehere Fassungen haben Fehler
    stillschweigend verschluckt und leere Werte geliefert - eine
    unlesbare Datei sah damit aus wie eine fehlende, und die Oberflaeche
    zeigte beides als Strich an.
    """
    toml_path = os.path.join(product_dir, "OPSI", "control.toml")
    legacy_path = os.path.join(product_dir, "OPSI", "control")

    roh, problem = lies_datei(toml_path)
    if roh is not None:
        try:
            data = tomllib.loads(roh.decode("utf-8", "replace"))
            return {
                "version": data.get("Product", {}).get("version", ""),
                "package_version": str(data.get("Package", {}).get("version", "")),
                "name": data.get("Product", {}).get("name", ""),
                "description": data.get("Product", {}).get("description", ""),
                "problem": "",
            }
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
            problem = "OPSI/control.toml ist syntaktisch fehlerhaft: " + str(exc)

    roh2, problem2 = lies_datei(legacy_path)
    if roh2 is not None:
        werte = parse_legacy(roh2.decode("utf-8", "replace"))
        # Das Altformat ist die Rueckfallebene. Wenn daraus keine Version
        # herauskommt, war der eigentliche Grund der von control.toml.
        werte["problem"] = "" if werte["version"] else (
            problem or "In OPSI/control steht keine Produktversion.")
        return werte

    ergebnis = dict(LEER)
    ergebnis["problem"] = problem or problem2 or (
        "Weder OPSI/control.toml noch OPSI/control vorhanden in "
        + os.path.join(product_dir, "OPSI"))
    return ergebnis


def read_home(root, prefix=""):
    """
    Was per "Hochladen" im Repository auf dem Server liegt: je Produkt die
    Version, mit der gebaut wuerde.

    Frueher kannte "Serverstand abrufen" nur das Depot. Ein hochgeladenes,
    aber noch nicht eingespieltes Paket liess sich damit nicht erkennen -
    das Depot zeigte bis zum Einspielen den alten Stand.

    Dieselbe Regel wie im Panel (product_status): [source] version, sonst
    die Version aus probe.json; die Paketversion aus [package] version.
    """
    basis = os.path.join(root, "products")
    try:
        namen = sorted(os.listdir(basis))
    except OSError:
        return []

    produkte = []
    for name in namen:
        # Nur Produktverzeichnisse. Eine Datei wie products/.gitkeep ergab
        # sonst beim Oeffnen von ".gitkeep/product.toml" einen OSError
        # "kein Verzeichnis" - der zaehlte als Leseproblem, und im Panel
        # stand ein Produkt "intern_.gitkeep".
        if name.startswith(".") or not os.path.isdir(os.path.join(basis, name)):
            continue
        roh, problem = lies_datei(os.path.join(basis, name, "product.toml"))
        if roh is None and not problem:
            continue
        eintrag = {"id": prefix + name, "version": "", "package_version": "",
                   "problem": problem, "gebaut": gebautes_paket(root, name, prefix)}
        if roh is not None:
            try:
                cfg = tomllib.loads(roh.decode("utf-8", "replace"))
            except tomllib.TOMLDecodeError as exc:
                cfg = {}
                eintrag["problem"] = ("product.toml ist syntaktisch fehlerhaft: "
                                      + str(exc))
            version = str(cfg.get("source", {}).get("version") or "")
            if not version:
                probe, _ = lies_datei(os.path.join(basis, name, "probe.json"))
                if probe is not None:
                    try:
                        version = str(json.loads(
                            probe.decode("utf-8", "replace")).get("version") or "")
                    except (ValueError, AttributeError):
                        pass
            paket = cfg.get("package", {}).get("version", "")
            eintrag["version"] = paketversion_wie_beim_bauen(version)
            eintrag["package_version"] = "" if paket in (None, "") else str(paket)
        produkte.append(eintrag)
    return produkte


def gebautes_paket(root, name, prefix=""):
    """
    Die Version des Pakets, das auf dem Server fertig gebaut unter
    build/<name>/ liegt, als "<version>-<paketversion>" - "" wenn keines da
    ist.

    "Hochladen" legt nur die Quellen ins Repository; gebaut ist damit noch
    nichts. generate.py leert build/<name>/ vor jedem Bau, und
    opsi-makepackage legt dort genau ein Paket
    <praefix><name>_<version>-<paketversion>.opsi ab. Scheitert das
    Paketieren, fehlt es - genau das soll auffallen.
    """
    verzeichnis = os.path.join(root, "build", name)
    try:
        namen = os.listdir(verzeichnis)
    except OSError:
        return ""
    anfang = prefix + name + "_"
    gefunden = []
    for datei in namen:
        if not (datei.startswith(anfang) and datei.endswith(".opsi")):
            continue
        rest = datei[len(anfang):-len(".opsi")]
        version, trenner, paket = rest.rpartition("-")
        if trenner and version and paket.isdigit():
            try:
                zeit = os.path.getmtime(os.path.join(verzeichnis, datei))
            except OSError:
                zeit = 0
            gefunden.append((zeit, version + "-" + paket))
    return max(gefunden)[1] if gefunden else ""


def paketversion_wie_beim_bauen(version):
    """
    Die Version so, wie generate.py sie ins Paket schreibt. Ohne das stand
    in "Version Server" etwa "1.3.315+420b08b2a9", im Depot aber "1.3.315" -
    und der Vergleich meldete einen Unterschied, den es nicht gibt.
    """
    if not version:
        return version
    verzeichnis = os.path.dirname(os.path.abspath(__file__))
    if verzeichnis not in sys.path:
        sys.path.insert(0, verzeichnis)
    try:
        import generate
        return generate.sanitize_version(version)
    except Exception:  # noqa: BLE001 - die Liste darf daran nicht scheitern
        return version


def main(argv):
    if len(argv) < 2:
        sys.stderr.write("Aufruf: depot-list.py <depot-pfad> [praefix]\n")
        return 2
    depot = argv[1]
    prefix = argv[2] if len(argv) > 2 else ""

    produkte, problem = read_opsi_cli_package_list(prefix)
    produkte = fill_package_times(produkte, depot)
    if produkte:
        print(json.dumps({
            "depot": depot,
            "prefix": prefix,
            "user": getpass.getuser(),
            "products": produkte,
            "home": read_home(ROOT, prefix),
        }))
        return 0

    if problem:
        print(json.dumps({
            "error": "Versionen konnten nicht via opsi-cli ermittelt werden: " + problem
                     + "\nDer Server liefert keine Depot-Metadaten im lokalen Build-Layout "
                     + "(kein /var/lib/opsi/depot/<produkt>/OPSI/).",
            "products": [],
        }))
        return 1

    print(json.dumps({
        "error": "Versionen konnten nicht via opsi-cli ermittelt werden. "
                 "Auf diesem Server ist kein produktives Depot-Layout mit "
                 "OPSI/control.toml vorhanden.",
        "products": [],
    }))
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
