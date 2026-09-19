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


EMPTY = {"version": "", "package_version": "", "name": "", "description": ""}

# Das Repository auf dem Server - dieses Skript liegt in bin/build/.
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def fill_package_times(products, depot_path):
    """Fuellt fehlende mtime-Felder aus dem Depot-Verzeichnis nach.

    Die CLI liefert je nach Serverversion zuweilen keinen Zeitstempel; auf
    dem Depot ist das Verzeichnis selbst aber der naechstliegende Wert.
    """
    if not depot_path or not isinstance(products, list):
        return products

    with os.scandir(depot_path) as entries:
        dir_names = {entry.name for entry in entries if entry.is_dir()}

    for product in products:
        if not isinstance(product, dict):
            continue
        if product.get("mtime") not in (None, "", 0):
            continue
        product_id = str(product.get("id") or "").strip()
        if not product_id:
            continue
        candidate = os.path.join(depot_path, product_id)
        if os.path.isdir(candidate):
            try:
                product["mtime"] = int(os.path.getmtime(candidate))
            except OSError:
                pass
        elif product_id in dir_names:
            try:
                product["mtime"] = int(os.path.getmtime(os.path.join(depot_path, product_id)))
            except OSError:
                pass
    return products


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

    products = []
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        product_id = (
            entry.get("id")
            or entry.get("productId")
            or entry.get("product_id")
            or ""
        )
        version = (
            entry.get("version")
            or entry.get("productVersion")
            or entry.get("product_version")
            or ""
        )
        package_version = (
            entry.get("packageVersion")
            or entry.get("package_version")
            or entry.get("packageVersion")
            or ""
        )
        name = entry.get("name") or entry.get("productName") or ""
        description = entry.get("description") or ""
        mtime = parse_maybe_epoch(
            entry.get("mtime")
            or entry.get("modified")
            or entry.get("created")
            or entry.get("created_at")
            or entry.get("creationTime")
            or entry.get("lastModified")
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
        products.append(obj)
    return products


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

    output = (proc.stdout or "") + (proc.stderr or "")
    if proc.returncode != 0:
        return [], (output.strip() or "opsi-cli package list war nicht erfolgreich")

    try:
        data = json.loads(output)
    except ValueError:
        for line in reversed(output.splitlines()):
            line = line.strip()
            if line.startswith("[") or line.startswith("{"):
                try:
                    data = json.loads(line)
                    break
                except ValueError:
                    continue
        else:
            return [], "opsi-cli package list gab kein JSON zurueck"

    products = parse_opsi_cli_package_list(data)
    if prefix:
        products = [p for p in products if str(p["id"]).startswith(prefix)]
    if products:
        products = fill_package_times(products, "/var/lib/opsi/depot")
    return products, ""


def read_file(path):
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
        with open(path, "rb") as handle:
            return handle.read(), ""
    except FileNotFoundError:
        return None, ""
    except PermissionError:
        return None, ("Zugriff verweigert auf " + path + " (Benutzer "
                      + getpass.getuser() + ")")
    except OSError as exc:
        return None, "Nicht lesbar: " + path + " (" + str(exc) + ")"


def parse_legacy(raw_text):
    """Altformat OPSI/control - Zeilen der Form 'schluessel: wert'."""
    values = dict(EMPTY)
    section = ""
    for line in raw_text.splitlines():
        line = line.rstrip()
        if line.startswith("["):
            section = line.strip("[]").lower()
            continue
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip().lower()
        value = value.strip()
        if section == "product" and key == "version":
            values["version"] = value
        elif section == "package" and key == "version":
            values["package_version"] = value
        elif section == "product" and key == "name":
            values["name"] = value
        elif section == "product" and key == "description":
            values["description"] = value
    return values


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

    raw, problem = read_file(toml_path)
    if raw is not None:
        try:
            data = tomllib.loads(raw.decode("utf-8", "replace"))
            return {
                "version": data.get("Product", {}).get("version", ""),
                "package_version": str(data.get("Package", {}).get("version", "")),
                "name": data.get("Product", {}).get("name", ""),
                "description": data.get("Product", {}).get("description", ""),
                "problem": "",
            }
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
            problem = "OPSI/control.toml ist syntaktisch fehlerhaft: " + str(exc)

    raw2, problem2 = read_file(legacy_path)
    if raw2 is not None:
        values = parse_legacy(raw2.decode("utf-8", "replace"))
        # Das Altformat ist die Rueckfallebene. Wenn daraus keine Version
        # herauskommt, war der eigentliche Grund der von control.toml.
        values["problem"] = "" if values["version"] else (
            problem or "In OPSI/control steht keine Produktversion.")
        return values

    result = dict(EMPTY)
    result["problem"] = problem or problem2 or (
        "Weder OPSI/control.toml noch OPSI/control vorhanden in "
        + os.path.join(product_dir, "OPSI"))
    return result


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
    base = os.path.join(root, "products")
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return []

    products = []
    for name in names:
        # Nur Produktverzeichnisse. Eine Datei wie products/.gitkeep ergab
        # sonst beim Oeffnen von ".gitkeep/product.toml" einen OSError
        # "kein Verzeichnis" - der zaehlte als Leseproblem, und im Panel
        # stand ein Produkt "intern_.gitkeep".
        if name.startswith(".") or not os.path.isdir(os.path.join(base, name)):
            continue
        raw, problem = read_file(os.path.join(base, name, "product.toml"))
        if raw is None and not problem:
            continue
        entry = {"id": prefix + name, "version": "", "package_version": "",
                   "problem": problem, "built": built_package(root, name, prefix)}
        if raw is not None:
            try:
                cfg = tomllib.loads(raw.decode("utf-8", "replace"))
            except tomllib.TOMLDecodeError as exc:
                cfg = {}
                entry["problem"] = ("product.toml ist syntaktisch fehlerhaft: "
                                      + str(exc))
            version = str(cfg.get("source", {}).get("version") or "")
            if not version:
                probe, _ = read_file(os.path.join(base, name, "probe.json"))
                if probe is not None:
                    try:
                        version = str(json.loads(
                            probe.decode("utf-8", "replace")).get("version") or "")
                    except (ValueError, AttributeError):
                        pass
            package = cfg.get("package", {}).get("version", "")
            entry["version"] = package_version_like_when_build(version)
            entry["package_version"] = "" if package in (None, "") else str(package)
        products.append(entry)
    return products


def built_package(root, name, prefix=""):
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
    directory = os.path.join(root, "build", name)
    try:
        names = os.listdir(directory)
    except OSError:
        return ""
    beginning = prefix + name + "_"
    found = []
    for file in names:
        if not (file.startswith(beginning) and file.endswith(".opsi")):
            continue
        rest = file[len(beginning):-len(".opsi")]
        version, separator, package = rest.rpartition("-")
        if separator and version and package.isdigit():
            try:
                time = os.path.getmtime(os.path.join(directory, file))
            except OSError:
                time = 0
            found.append((time, version + "-" + package))
    return max(found)[1] if found else ""


def package_version_like_when_build(version):
    """
    Die Version so, wie generate.py sie ins Paket schreibt. Ohne das stand
    in "Version Server" etwa "1.3.315+420b08b2a9", im Depot aber "1.3.315" -
    und der Vergleich meldete einen Unterschied, den es nicht gibt.
    """
    if not version:
        return version
    directory = os.path.dirname(os.path.abspath(__file__))
    if directory not in sys.path:
        sys.path.insert(0, directory)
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

    products, problem = read_opsi_cli_package_list(prefix)
    products = fill_package_times(products, depot)
    if products:
        print(json.dumps({
            "depot": depot,
            "prefix": prefix,
            "user": getpass.getuser(),
            "products": products,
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
