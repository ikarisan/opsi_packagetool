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

import getpass
import json
import os
import sys
import tomllib


LEER = {"version": "", "package_version": "", "name": "", "description": ""}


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
    Liest Version und Paketversion aus OPSI/control.toml, ersatzweise aus
    dem Altformat OPSI/control - damit auch Pakete auftauchen, die nicht
    mit diesem Framework gebaut wurden.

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


def main(argv):
    if len(argv) < 2:
        sys.stderr.write("Aufruf: depot-list.py <depot-pfad> [praefix]\n")
        return 2
    depot = argv[1]
    prefix = argv[2] if len(argv) > 2 else ""

    # Auch das Auflisten kann an Rechten scheitern - und os.path.isdir()
    # meldet ein nicht betretbares Verzeichnis als nicht vorhanden.
    # Deshalb der echte Versuch statt einer Vorabpruefung.
    try:
        namen = sorted(os.listdir(depot))
    except FileNotFoundError:
        print(json.dumps({
            "error": "Das Depot-Verzeichnis gibt es nicht: " + depot
                     + "\nPfad in framework.toml unter [depot] path pruefen.",
            "products": [],
        }))
        return 1
    except PermissionError:
        print(json.dumps({
            "error": "Das Depot-Verzeichnis " + depot + " darf der Benutzer "
                     + getpass.getuser() + " nicht lesen (Zugriff verweigert).",
            "products": [],
        }))
        return 1
    except OSError as exc:
        print(json.dumps({
            "error": "Das Depot-Verzeichnis " + depot + " ist nicht lesbar: "
                     + str(exc),
            "products": [],
        }))
        return 1

    produkte = []
    for name in namen:
        if prefix and not name.startswith(prefix):
            continue
        pfad = os.path.join(depot, name)
        if not os.path.isdir(pfad):
            continue
        eintrag = {"id": name}
        eintrag.update(read_control(pfad))
        try:
            eintrag["mtime"] = int(os.path.getmtime(pfad))
        except OSError:
            eintrag["mtime"] = 0
        produkte.append(eintrag)

    print(json.dumps({
        "depot": depot,
        "prefix": prefix,
        "user": getpass.getuser(),
        "products": produkte,
    }))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
