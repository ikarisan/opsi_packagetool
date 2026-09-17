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


def verzeichnisgroesse(pfad):
    """Groesse in Byte, Fehler unterwegs werden uebergangen."""
    if os.path.isfile(pfad):
        try:
            return os.path.getsize(pfad)
        except OSError:
            return 0
    gesamt = 0
    for wurzel, _verzeichnisse, namen in os.walk(pfad):
        for name in namen:
            try:
                gesamt += os.path.getsize(os.path.join(wurzel, name))
            except OSError:
                continue
    return gesamt


def bestand(repo, depot, prefix, product_id):
    """
    Was zu diesem Produkt auf dem Server liegt.

    Bewusst getrennt nach "gehoert zum Bauen" und "gehoert zum Depot":
    das eine laesst sich durch erneutes Hochladen wiederherstellen, das
    andere nicht.
    """
    opsi_id = prefix + product_id
    eintraege = []

    for art, pfad in (
        ("quelle", os.path.join(repo, "products", product_id)),
        ("build", os.path.join(repo, "build", product_id)),
    ):
        if os.path.exists(pfad):
            eintraege.append({"art": art, "pfad": pfad,
                              "groesse": verzeichnisgroesse(pfad)})

    muster = os.path.join(repo, "dist", opsi_id + "_*")
    for pfad in sorted(glob.glob(muster)):
        eintraege.append({"art": "paket", "pfad": pfad,
                          "groesse": verzeichnisgroesse(pfad)})

    depot_pfad = os.path.join(depot, opsi_id)
    im_depot = os.path.isdir(depot_pfad)
    if im_depot:
        eintraege.append({"art": "depot", "pfad": depot_pfad,
                          "groesse": verzeichnisgroesse(depot_pfad)})

    return {
        "produkt": product_id,
        "opsi_id": opsi_id,
        "eintraege": eintraege,
        "im_depot": im_depot,
    }


def ist_gueltige_produkt_id(product_id):
    """Produkt-IDs duerfen weder Pfade noch Shell-Sonderzeichen enthalten."""
    return bool(re.fullmatch(r"[a-z0-9][a-z0-9-]*", product_id))


def clients_mit_produkt(opsi_id):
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

    ausgabe = (proc.stdout or "") + (proc.stderr or "")
    if proc.returncode != 0:
        return 0, [], (ausgabe.strip() or "opsi-cli war nicht erfolgreich")

    daten = None
    for kandidat in (ausgabe, ):
        try:
            daten = json.loads(kandidat)
            break
        except ValueError:
            continue
    if daten is None:
        for zeile in reversed(ausgabe.splitlines()):
            zeile = zeile.strip()
            if zeile.startswith("[") or zeile.startswith("{"):
                try:
                    daten = json.loads(zeile)
                    break
                except ValueError:
                    continue
    if daten is None:
        return 0, [], "Die Antwort von opsi-cli war nicht lesbar"

    if isinstance(daten, dict):
        daten = daten.get("result") or daten.get("data") or []
    if not isinstance(daten, list):
        return 0, [], "Unerwartete Antwort von opsi-cli"

    namen = sorted({str(e.get("clientId", "")) for e in daten
                    if isinstance(e, dict) and e.get("clientId")})
    return len(namen), namen, ""


def entferne_pfad(pfad, ergebnis):
    try:
        if os.path.isdir(pfad) and not os.path.islink(pfad):
            shutil.rmtree(pfad)
        elif os.path.exists(pfad) or os.path.islink(pfad):
            os.remove(pfad)
        else:
            return
        ergebnis.append("entfernt: " + pfad)
    except OSError as exc:
        ergebnis.append("FEHLER bei " + pfad + ": " + str(exc))


# opsi-package-manager ohne -q oder -v startet immer seine curses-
# Oberflaeche (opsi-utils 4.3, opsipackagemanager.py: "if not
# self.config['quiet']: ... UserInterface(...)"). Die braucht ein echtes
# Terminal; hier wird die Ausgabe aber mitgelesen, und es endete mit
# "cbreak() returned ERR". -v setzt quiet und schreibt die Meldungen
# stattdessen als Log - die Fehlermeldung bleibt also lesbar.
PAKETMANAGER_ENTFERNEN = ("-v", "-r")


def entferne_vom_depot(opsi_id, ergebnis):
    """
    opsi-package-manager -v -r. Bewusst ohne --purge: die
    ProductOnClient-Datensaetze bleiben stehen, damit nachvollziehbar
    bleibt, welcher Rechner das Produkt einmal bekommen hat.
    """
    manager = shutil.which("opsi-package-manager")
    if not manager:
        ergebnis.append("FEHLER: opsi-package-manager nicht gefunden")
        return False
    try:
        proc = subprocess.run([manager, *PAKETMANAGER_ENTFERNEN, opsi_id],
                              capture_output=True, text=True, check=False)
    except OSError as exc:
        ergebnis.append("FEHLER: opsi-package-manager: " + str(exc))
        return False
    ausgabe = ((proc.stdout or "") + (proc.stderr or "")).strip()
    if proc.returncode != 0:
        ergebnis.append("FEHLER beim Entfernen vom Depot: " + (ausgabe or "?"))
        return False
    ergebnis.append("vom Depot entfernt: " + opsi_id)
    for zeile in ausgabe.splitlines():
        if zeile.strip():
            ergebnis.append("  | " + zeile.strip())
    return True


def main(argv):
    argumente = list(argv[1:])
    modus = ""
    for kandidat in ("--inventory", "--remove"):
        if kandidat in argumente:
            modus = kandidat
            argumente.remove(kandidat)
    nur_depot = "--depot" in argumente
    nur_dateien = "--files" in argumente
    force = "--force" in argumente
    for schalter in ("--depot", "--files", "--force"):
        while schalter in argumente:
            argumente.remove(schalter)

    if not modus or len(argumente) < 4:
        sys.stderr.write(
            "Aufruf: product-remove.py --inventory|--remove <repo> <depot> "
            "<praefix> <id> ... [--depot] [--files] [--force]\n")
        return 2

    repo, depot, prefix = argumente[0], argumente[1], argumente[2]
    produkte = argumente[3:]
    ungueltig = [product_id for product_id in produkte
                 if not ist_gueltige_produkt_id(product_id)]
    if ungueltig:
        sys.stderr.write(
            "Ungueltige Produkt-ID(s): {0}. Zulaessig sind Kleinbuchstaben, "
            "Ziffern und Bindestriche.\n".format(", ".join(ungueltig)))
        return 2
    # Keine Auswahl bedeutet: beides. Sonst waere ein vergessener
    # Schalter ein stilles Nichtstun.
    if not nur_depot and not nur_dateien:
        nur_depot = nur_dateien = True

    befunde = []
    for product_id in produkte:
        eintrag = bestand(repo, depot, prefix, product_id)
        anzahl, namen, problem = clients_mit_produkt(eintrag["opsi_id"])
        eintrag["clients"] = anzahl
        # Nicht alle aufzaehlen: bei 400 Rechnern hilft die Liste nicht,
        # die Zahl schon.
        eintrag["client_namen"] = namen[:10]
        eintrag["client_problem"] = problem
        befunde.append(eintrag)

    if modus == "--inventory":
        print(json.dumps({"produkte": befunde}))
        return 0

    # --- Loeschen ------------------------------------------------------
    blockiert = [e for e in befunde
                 if (e["clients"] > 0 or e["client_problem"]) and nur_depot]
    if blockiert and not force:
        namen = ", ".join(e["produkt"] for e in blockiert)
        print(json.dumps({
            "error":
                "Nicht geloescht: " + namen + ". Es sind noch Clients "
                "betroffen, oder es liess sich nicht nachsehen. Ein Produkt "
                "vom Depot zu nehmen, waehrend Clients es installiert haben, "
                "fuehrt in eine Sackgasse - danach laesst sich dort kein "
                "'uninstall' mehr setzen. Erst auf allen Clients "
                "deinstallieren, dann loeschen.",
            "produkte": befunde,
        }))
        return 1

    protokoll = []
    for eintrag in befunde:
        protokoll.append("--- " + eintrag["produkt"])
        if nur_depot and eintrag["im_depot"]:
            if not entferne_vom_depot(eintrag["opsi_id"], protokoll):
                print(json.dumps({
                    "error": "Das Produkt konnte nicht vom Depot entfernt "
                             "werden. Die restlichen Dateien bleiben erhalten.",
                    "protokoll": protokoll,
                    "produkte": befunde,
                }))
                return 1
        for teil in eintrag["eintraege"]:
            if teil["art"] == "depot":
                # Das Depot raeumt opsi-package-manager selbst aus.
                continue
            if teil["art"] == "quelle" and not nur_dateien:
                continue
            if teil["art"] in ("build", "paket") and not nur_dateien:
                continue
            entferne_pfad(teil["pfad"], protokoll)

    print(json.dumps({"protokoll": protokoll, "produkte": befunde}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
