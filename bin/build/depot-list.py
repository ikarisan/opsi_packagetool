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

import json
import os
import sys
import tomllib


def read_control(product_dir):
    """
    Liest Version und Paketversion aus OPSI/control.toml. Faellt auf das
    Altformat OPSI/control zurueck, damit auch Pakete auftauchen, die
    nicht mit diesem Framework gebaut wurden.
    """
    toml_path = os.path.join(product_dir, "OPSI", "control.toml")
    if os.path.isfile(toml_path):
        try:
            with open(toml_path, "rb") as handle:
                data = tomllib.load(handle)
            return {
                "version": data.get("Product", {}).get("version", ""),
                "package_version": str(data.get("Package", {}).get("version", "")),
                "name": data.get("Product", {}).get("name", ""),
                "description": data.get("Product", {}).get("description", ""),
            }
        except (OSError, tomllib.TOMLDecodeError):
            pass

    legacy = os.path.join(product_dir, "OPSI", "control")
    if os.path.isfile(legacy):
        werte = {"version": "", "package_version": "", "name": "", "description": ""}
        abschnitt = ""
        try:
            with open(legacy, encoding="utf-8", errors="replace") as handle:
                for zeile in handle:
                    zeile = zeile.rstrip("\n")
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
        except OSError:
            pass
        return werte

    return {"version": "", "package_version": "", "name": "", "description": ""}


def main(argv):
    if len(argv) < 2:
        sys.stderr.write("Aufruf: depot-list.py <depot-pfad> [praefix]\n")
        return 2
    depot = argv[1]
    prefix = argv[2] if len(argv) > 2 else ""

    if not os.path.isdir(depot):
        print(json.dumps({
            "error": "Das Depot-Verzeichnis gibt es nicht: " + depot
                     + "\nPfad in framework.toml unter [depot] path pruefen.",
            "products": [],
        }))
        return 1

    produkte = []
    for name in sorted(os.listdir(depot)):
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

    print(json.dumps({"depot": depot, "prefix": prefix, "products": produkte}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
