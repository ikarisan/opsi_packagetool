#!/usr/bin/env python3
"""
product-remove.py - entfernt ein Produkt vom opsi-Server.

Laeuft auf dem opsi-Server und gibt JSON auf stdout aus. Wird vom Panel
ueber SSH aufgerufen ("Produkt auf dem Server loeschen").

Zwei Betriebsarten:

  --inventory   nur nachsehen und berichten, nichts anfassen
  --remove      loeschen

Warum das zweistufig ist: Loeschen laesst sich nicht rueckgaengig
machen, und was genau verschwindet, sieht man dem Produktnamen nicht an.
Der Bestand wird deshalb zuerst eingesammelt und dem Menschen vorgelegt.

Der wichtigste Teil dieser Datei ist die Client-Zaehlung. Ein Produkt
vom Depot zu nehmen, waehrend Clients es noch installiert haben, fuehrt
in eine Sackgasse: die Datensaetze bleiben stehen, das Produkt ist aber
weg - und damit laesst sich auf keinem Client mehr "uninstall" setzen.
Die Software bleibt liegen, und opsi hat kein Mittel mehr, sie zu
entfernen. Deshalb verweigert --remove den Dienst, solange Clients
gemeldet werden, und braucht dann ein ausdrueckliches --force.

Aufruf:
    python3 bin/build/product-remove.py --inventory <repo> <depot> <praefix> <id> ...
    python3 bin/build/product-remove.py --remove <repo> <depot> <praefix> <id> ... \\
            [--depot] [--files] [--force]
"""

import glob
import json
import os
import re
import shutil
import subprocess
import sys


def directory_size(path):
    """Groesse in Byte, Fehler unterwegs werden uebergangen."""
    if os.path.isfile(path):
        try:
            return os.path.getsize(path)
        except OSError:
            return 0
    total = 0
    for root, _directories, names in os.walk(path):
        for name in names:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                continue
    return total


def inventory(repo, depot, prefix, product_id):
    """
    Was zu diesem Produkt auf dem Server liegt.

    Bewusst getrennt nach "gehoert zum Bauen" und "gehoert zum Depot":
    das eine laesst sich durch erneutes Hochladen wiederherstellen, das
    andere nicht.
    """
    opsi_id = prefix + product_id
    entries = []

    for kind, path in (
        ("quelle", os.path.join(repo, "products", product_id)),
        ("build", os.path.join(repo, "build", product_id)),
    ):
        if os.path.exists(path):
            entries.append({"kind": kind, "path": path,
                              "size": directory_size(path)})

    pattern = os.path.join(repo, "dist", opsi_id + "_*")
    for path in sorted(glob.glob(pattern)):
        entries.append({"kind": "paket", "path": path,
                          "size": directory_size(path)})

    depot_path = os.path.join(depot, opsi_id)
    in_depot = os.path.isdir(depot_path)
    if in_depot:
        entries.append({"kind": "depot", "path": depot_path,
                          "size": directory_size(depot_path)})

    return {
        "product": product_id,
        "opsi_id": opsi_id,
        "entries": entries,
        "in_depot": in_depot,
    }


def is_valid_product_id(product_id):
    """Produkt-IDs duerfen weder Pfade noch Shell-Sonderzeichen enthalten."""
    return bool(re.fullmatch(r"[a-z0-9][a-z0-9._-]*", product_id))


def clients_with_product(opsi_id):
    """
    Wie viele Clients das Produkt installiert haben.

    Rueckgabe: (anzahl, namen, problem). Ein Problem ist keine Zahl 0 -
    "konnte nicht nachsehen" und "niemand hat es" sind verschiedene
    Aussagen, und nur die zweite erlaubt bedenkenloses Loeschen.
    """
    cli = shutil.which("opsi-cli")
    if not cli:
        return 0, [], "opsi-cli nicht gefunden"

    filter_json = json.dumps({"productId": opsi_id,
                              "installationStatus": "installed"})
    try:
        proc = subprocess.run(
            [cli, "--output-format", "json", "jsonrpc", "execute",
             "productOnClient_getObjects", "[]", filter_json],
            capture_output=True, text=True, check=False)
    except OSError as exc:
        return 0, [], "opsi-cli konnte nicht gestartet werden: " + str(exc)

    output = (proc.stdout or "") + (proc.stderr or "")
    if proc.returncode != 0:
        return 0, [], (output.strip() or "opsi-cli war nicht erfolgreich")

    data = None
    for candidate in (output, ):
        try:
            data = json.loads(candidate)
            break
        except ValueError:
            continue
    if data is None:
        for line in reversed(output.splitlines()):
            line = line.strip()
            if line.startswith("[") or line.startswith("{"):
                try:
                    data = json.loads(line)
                    break
                except ValueError:
                    continue
    if data is None:
        return 0, [], "Die Antwort von opsi-cli war nicht lesbar"

    if isinstance(data, dict):
        if data.get("error"):
            return 0, [], "opsi-cli meldet einen Fehler: " + str(data["error"])
        if "result" in data:
            data = data["result"]
        elif "data" in data:
            data = data["data"]
        else:
            return 0, [], "Unerwartete Antwort von opsi-cli"
    if not isinstance(data, list):
        return 0, [], "Unerwartete Antwort von opsi-cli"
    if any(not isinstance(entry, dict)
           or not isinstance(entry.get("clientId"), str)
           or not entry["clientId"].strip() for entry in data):
        return 0, [], "Ungueltige Clienteintraege in der Antwort von opsi-cli"

    names = sorted({str(e.get("clientId", "")) for e in data
                    if isinstance(e, dict) and e.get("clientId")})
    return len(names), names, ""


def remove_path(path, result):
    try:
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path)
        elif os.path.exists(path) or os.path.islink(path):
            os.remove(path)
        else:
            return True
        result.append("entfernt: " + path)
        return True
    except OSError as exc:
        result.append("FEHLER bei " + path + ": " + str(exc))
        return False


# opsi-package-manager ohne -q oder -v startet immer seine curses-
# Oberflaeche (opsi-utils 4.3, opsipackagemanager.py: "if not
# self.config['quiet']: ... UserInterface(...)"). Die braucht ein echtes
# Terminal; hier wird die Ausgabe aber mitgelesen, und es endete mit
# "cbreak() returned ERR". -v setzt quiet und schreibt die Meldungen
# stattdessen als Log - die Fehlermeldung bleibt also lesbar.
PACKAGE_MANAGER_REMOVE = ("-v", "-r")


def remove_from_depot(opsi_id, result):
    """
    opsi-package-manager -v -r. Bewusst ohne --purge: die
    ProductOnClient-Datensaetze bleiben stehen, damit nachvollziehbar
    bleibt, welcher Rechner das Produkt einmal bekommen hat.
    """
    manager = shutil.which("opsi-package-manager")
    if not manager:
        result.append("FEHLER: opsi-package-manager nicht gefunden")
        return False
    try:
        proc = subprocess.run([manager, *PACKAGE_MANAGER_REMOVE, opsi_id],
                              capture_output=True, text=True, check=False)
    except OSError as exc:
        result.append("FEHLER: opsi-package-manager: " + str(exc))
        return False
    output = ((proc.stdout or "") + (proc.stderr or "")).strip()
    if proc.returncode != 0:
        result.append("FEHLER beim Entfernen vom Depot: " + (output or "?"))
        return False
    result.append("vom Depot entfernt: " + opsi_id)
    for line in output.splitlines():
        if line.strip():
            result.append("  | " + line.strip())
    return True


def main(argv):
    arguments = list(argv[1:])
    mode = ""
    for candidate in ("--inventory", "--remove"):
        if candidate in arguments:
            mode = candidate
            arguments.remove(candidate)
    only_depot = "--depot" in arguments
    only_files = "--files" in arguments
    force = "--force" in arguments
    for flag in ("--depot", "--files", "--force"):
        while flag in arguments:
            arguments.remove(flag)

    if not mode or len(arguments) < 4:
        sys.stderr.write(
            "Aufruf: product-remove.py --inventory|--remove <repo> <depot> "
            "<praefix> <id> ... [--depot] [--files] [--force]\n")
        return 2

    repo, depot, prefix = arguments[0], arguments[1], arguments[2]
    products = arguments[3:]
    invalid = [product_id for product_id in products
                 if not is_valid_product_id(product_id)]
    if invalid:
        sys.stderr.write(
            "Ungueltige Produkt-ID(s): {0}. Zulaessig sind Kleinbuchstaben, "
            "Ziffern, Punkte, Bindestriche und Unterstriche; das erste Zeichen "
            "muss ein Buchstabe oder eine Ziffer sein.\n".format(", ".join(invalid)))
        return 2
    # Keine Auswahl bedeutet: beides. Sonst waere ein vergessener
    # Schalter ein stilles Nichtstun.
    if not only_depot and not only_files:
        only_depot = only_files = True

    findings = []
    for product_id in products:
        entry = inventory(repo, depot, prefix, product_id)
        count, names, problem = clients_with_product(entry["opsi_id"])
        entry["clients"] = count
        # Nicht alle aufzaehlen: bei 400 Rechnern hilft die Liste nicht,
        # die Zahl schon.
        entry["client_names"] = names[:10]
        entry["client_problem"] = problem
        findings.append(entry)

    if mode == "--inventory":
        print(json.dumps({"products": findings}))
        return 0

    # --- Loeschen ------------------------------------------------------
    blocked = [e for e in findings
                 if (e["clients"] > 0 or e["client_problem"]) and only_depot]
    if blocked and not force:
        names = ", ".join(e["product"] for e in blocked)
        print(json.dumps({
            "error":
                "Nicht geloescht: " + names + ". Es sind noch Clients "
                "betroffen, oder es liess sich nicht nachsehen. Ein Produkt "
                "vom Depot zu nehmen, waehrend Clients es installiert haben, "
                "fuehrt in eine Sackgasse - danach laesst sich dort kein "
                "'uninstall' mehr setzen. Erst auf allen Clients "
                "deinstallieren, dann loeschen.",
            "products": findings,
        }))
        return 1

    log = []
    failed_paths = []
    for entry in findings:
        log.append("--- " + entry["product"])
        if only_depot and entry["in_depot"]:
            if not remove_from_depot(entry["opsi_id"], log):
                print(json.dumps({
                    "error": "Das Produkt konnte nicht vom Depot entfernt "
                             "werden. Die restlichen Dateien bleiben erhalten.",
                    "log": log,
                    "products": findings,
                }))
                return 1
        for part in entry["entries"]:
            if part["kind"] == "depot":
                # Das Depot raeumt opsi-package-manager selbst aus.
                continue
            if part["kind"] == "quelle" and not only_files:
                continue
            if part["kind"] in ("build", "paket") and not only_files:
                continue
            if not remove_path(part["path"], log):
                failed_paths.append(part["path"])

    if failed_paths:
        print(json.dumps({
            "error": "Nicht vollstaendig entfernt: " + ", ".join(failed_paths),
            "log": log, "products": findings,
        }))
        return 1
    print(json.dumps({"log": log, "products": findings}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
