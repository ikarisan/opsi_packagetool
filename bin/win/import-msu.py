#!/usr/bin/env python3
"""
import-msu.py - uebernimmt ein heruntergeladenes Windows-Update in ein
opsi-Produkt dieses Frameworks.

Quelle ist die manifest.json, die win11-offline-updater neben den
heruntergeladenen Updates ablegt. Sie wird ausschliesslich GELESEN; an
jenem Projekt wird nichts veraendert.

Warum ueberhaupt ein eigenes Werkzeug und nicht Handarbeit:

  Der Angelpunkt des ganzen Ablaufs ist die Ziel-Buildnummer. Der
  Client entscheidet an ihr, ob das Update noetig ist, und weist nach
  dem Neustart an ihr nach, dass es angekommen ist. Ein Zahlendreher
  darin faellt beim Bauen NICHT auf - er faellt auf jedem Client auf,
  und zwar erst nach dem Neustart, als Fehlschlag. Im Manifest steht
  der Wert bereits maschinenlesbar im Titel des Updates:

      "2026-06 Cumulative Update for Windows 11, version 25H2 for
       x64-based Systems (KB5094126) (26200.8655)"

  Dasselbe gilt fuer das Erscheinungsdatum, das zur Produktversion
  wird, und fuer den SHA256, mit dem sich die 5 GB grosse Kopie
  ueberpruefen laesst.

Aufruf:
    python bin/win/import-msu.py --list
    python bin/win/import-msu.py win11-25h2-cumulative
    python bin/win/import-msu.py win11-25h2-cumulative --produkt win11-cumulative_25h2

Der Pfad zur manifest.json kommt aus --manifest, sonst aus
bin/win/config.toml:

    [updates]
    manifest = "X:/.../win11-offline-updater/Downloads/manifest.json"
"""

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "bin", "win"))

import ofwhttp  # noqa: E402


class ImportError_(Exception):
    """Eigener Typ, damit ein Bedienfehler nicht wie ein Absturz aussieht."""


# Der Titel endet bei einem Kumulativupdate auf "(KB<nummer>) (<build>.<rev>)".
# Die Buildnummer ist fuenfstellig (26100, 26200, ...), die Revision
# beliebig lang. Beides zusammen ist genau die Skala, die auch LCUVer
# auf dem Client liefert.
BUILD_MUSTER = re.compile(r"\((\d{5}\.\d+)\)")
KB_MUSTER = re.compile(r"\((KB\d{6,8})\)", re.IGNORECASE)


def manifest_pfad(argument):
    """Pfad zur manifest.json: Argument schlaegt Konfiguration."""
    if argument:
        return argument
    cfg = ofwhttp.load_config()
    pfad = (cfg.get("updates", {}) or {}).get("manifest", "")
    if not pfad:
        raise ImportError_(
            "Es ist nicht bekannt, wo die manifest.json liegt.\n"
            "Entweder --manifest <pfad> angeben oder in bin/win/config.toml "
            "eintragen:\n\n"
            "    [updates]\n"
            '    manifest = "X:/.../win11-offline-updater/Downloads/manifest.json"'
        )
    return pfad


def lies_manifest(pfad):
    if not os.path.isfile(pfad):
        raise ImportError_(
            "Die manifest.json gibt es nicht:\n    " + pfad + "\n"
            "Zuerst das Ladewerkzeug laufen lassen, z. B.\n"
            "    .\\Get-Win11OfflineUpdates.ps1 -Os 25h2"
        )
    try:
        # utf-8-sig: PowerShell schreibt je nach Version eine BOM.
        with io.open(pfad, encoding="utf-8-sig") as handle:
            daten = json.load(handle)
    except ValueError as exc:
        raise ImportError_("Die manifest.json ist kein gueltiges JSON: " + str(exc))
    if not isinstance(daten, list):
        raise ImportError_(
            "Die manifest.json enthaelt keine Liste von Updates, sondern "
            + type(daten).__name__ + ". Passt die Version des Ladewerkzeugs?"
        )
    return daten


def eintrag_suchen(daten, kennung):
    for eintrag in daten:
        if str(eintrag.get("id", "")) == kennung:
            return eintrag
    bekannt = ", ".join(sorted(str(e.get("id", "")) for e in daten))
    raise ImportError_(
        "Im Manifest gibt es keinen Eintrag '" + kennung + "'.\n"
        "Vorhanden sind: " + (bekannt or "keine")
    )


def ziel_build(eintrag):
    """
    Die Buildnummer aus dem Titel. Wird sie nicht gefunden, ist das ein
    Abbruchgrund und kein Anlass zu raten: ein falscher Wert hier
    zerstoert Entscheidung und Nachweis gleichermassen.
    """
    titel = str(eintrag.get("title", ""))
    treffer = BUILD_MUSTER.findall(titel)
    if not treffer:
        raise ImportError_(
            "Im Titel dieses Updates steht keine Buildnummer:\n"
            "    " + titel + "\n\n"
            "Erwartet wird sie in Klammern am Ende, z. B. '(26200.8655)'.\n"
            "Sie steht auch im Changelog des Updates ('OS Builds 26200.8655 "
            "and ...').\n"
            "Bitte in products/<id>/product.toml von Hand eintragen:\n"
            "    [detect]\n"
            '    targetBuild = "26200.8655"'
        )
    # Der Titel nennt bei einem Update fuer mehrere Windows-Ausgaben
    # zuweilen mehrere Builds. Der letzte Treffer ist der des Titels
    # selbst; unterscheiden sie sich, wird gefragt statt geraten.
    einmalig = sorted(set(treffer))
    if len(einmalig) > 1:
        raise ImportError_(
            "Im Titel stehen mehrere Buildnummern (" + ", ".join(einmalig) + "):\n"
            "    " + titel + "\n"
            "Welche gemeint ist, haengt an der Windows-Ausgabe. Bitte den "
            "passenden Wert von Hand in [detect] targetBuild eintragen."
        )
    return einmalig[0]


def version_aus_datum(eintrag):
    """Erscheinungsdatum als JJJJ.MM.TT - das ist die Produktversion."""
    roh = str(eintrag.get("releaseDate", "")).strip()
    treffer = re.match(r"(\d{4})-(\d{2})-(\d{2})", roh)
    if not treffer:
        raise ImportError_(
            "Das Erscheinungsdatum '" + roh + "' hat nicht die Form JJJJ-MM-TT. "
            "Ohne es gibt es keine Produktversion."
        )
    return ".".join(treffer.groups())


def sha256(pfad, fortschritt=None):
    h = hashlib.sha256()
    gelesen = 0
    with open(pfad, "rb") as handle:
        while True:
            block = handle.read(8 << 20)
            if not block:
                break
            h.update(block)
            gelesen += len(block)
            if fortschritt:
                fortschritt(gelesen)
    return h.hexdigest().upper()


def quelldatei(manifest_datei, eintrag):
    dateien = eintrag.get("files") or []
    if not dateien:
        raise ImportError_("Der Manifest-Eintrag nennt keine Datei.")
    # Die groesste Datei ist die Nutzlast; kleinere waeren Beiwerk.
    datei = sorted(dateien, key=lambda d: d.get("SizeBytes", 0), reverse=True)[0]
    pfad = os.path.join(os.path.dirname(manifest_datei),
                        str(eintrag.get("folder", "")), str(datei.get("Name", "")))
    if not os.path.isfile(pfad):
        raise ImportError_(
            "Die im Manifest genannte Datei liegt nicht dort:\n    " + pfad
        )
    return pfad, datei


def kopiere_und_pruefe(quelle, ziel, soll_hash, log):
    """
    Kopieren mit anschliessender Pruefsumme. Bei 5 GB ueber ein
    Netzlaufwerk ist ein stiller Abbruch keine graue Theorie, und ein
    halb kopiertes Update wuerde erst auf dem Client auffallen.
    """
    groesse = os.path.getsize(quelle)
    log("  Kopiere {0:.1f} GB nach {1}".format(groesse / 1073741824.0, ziel))
    os.makedirs(os.path.dirname(ziel), exist_ok=True)
    shutil.copyfile(quelle, ziel)

    kopiert = os.path.getsize(ziel)
    if kopiert != groesse:
        raise ImportError_(
            "Die Kopie ist unvollstaendig: {0} statt {1} Byte.".format(kopiert, groesse)
        )
    if not soll_hash:
        log("  Das Manifest nennt keinen SHA256 - die Kopie bleibt ungeprueft.")
        return
    log("  Pruefe SHA256 ...")
    ist = sha256(ziel)
    if ist != str(soll_hash).upper():
        os.remove(ziel)
        raise ImportError_(
            "Die Pruefsumme der Kopie stimmt nicht mit dem Manifest ueberein.\n"
            "  erwartet: " + str(soll_hash).upper() + "\n"
            "  erhalten: " + ist + "\n"
            "Die Kopie wurde wieder geloescht. Entweder ist die Quelldatei "
            "beschaedigt oder\nder Kopiervorgang ist abgebrochen."
        )
    log("  SHA256 stimmt.")


VORLAGE = '''\
# =====================================================================
# {name}
# ---------------------------------------------------------------------
# ERZEUGT von bin/win/import-msu.py aus der manifest.json von
# win11-offline-updater. Beim naechsten Update erneut aufrufen: dann
# werden version, targetBuild und die Datei ausgetauscht, alles andere
# bleibt so, wie Sie es hier eingestellt haben.
#
# Zum Nachlesen, warum dieses Paket anders funktioniert als die
# uebrigen: docs/windows-updates.md
# =====================================================================

[product]
id              = "{pid}"
name            = "{name}"
description     = "{beschreibung}"
advice          = """Spielt das Update offline per DISM ein.
Es wirkt erst nach einem Neustart - bis dahin ist der Client NICHT gepatcht.
Nach dem Neustart laeuft dieses Paket noch einmal und prueft die Buildnummer nach."""
priority        = 0
licenseRequired = false
min_os_build    = "{min_build}"

[package]
version = 1

[source]
type      = "msu"
installer = "files/{datei}"
# Erscheinungsdatum des Updates. Das ist es, was opsi zwischen zwei
# Ausgaben vergleicht - die Datei selbst traegt keine Version.
version   = "{version}"

[detect]
# Buildnummer, die das Update hinterlaesst. Der Client vergleicht sie
# vorher (ist das Update noetig?) und nachher (ist es angekommen?).
targetBuild = "{build}"

[install]
exitCodesOk       = [0]
# Nichts hindert ein Betriebssystem-Update am Einspielen.
blockingProcesses = []
# Diese Programme verhindern NICHT die Installation, sondern nur den
# automatischen Neustart danach. Der Neustart muss dann von Hand oder
# zu einem anderen Zeitpunkt erfolgen.
rebootBlockingProcesses = ["OUTLOOK", "WINWORD", "EXCEL"]
# Datei plus Arbeitsraum fuer den Komponentenspeicher von Windows.
minSpaceMB        = {platz}

[property_defaults]
# Von einer Netzwerkfreigabe schlaegt das Einspielen auf Clients ohne
# KB5079391 mit 0x800F0922 fehl. Unabhaengig davon ist eine mehrere
# Gigabyte grosse Installation ueber SMB keine gute Idee.
copy_to_local = "true"
# Ohne Neustart bleibt das Update wirkungslos.
reboot_policy = "allow"

[cleanup]
paths    = []
registry = []
'''


def schreibe_product_toml(pfad, werte, log):
    io.open(pfad, "w", encoding="utf-8", newline="\n").write(VORLAGE.format(**werte))
    log("  product.toml angelegt.")


def aktualisiere_product_toml(pfad, werte, log):
    """
    Ein vorhandenes Produkt bekommt nur die drei Werte gesetzt, die sich
    von Update zu Update aendern. Alles andere - Prozessliste,
    Platzbedarf, Properties - hat jemand bewusst eingestellt und wird
    nicht ueberschrieben.
    """
    zeilen = io.open(pfad, encoding="utf-8").read().split("\n")
    zu_setzen = {
        ("source", "installer"): "files/" + werte["datei"],
        ("source", "version"): werte["version"],
        ("detect", "targetBuild"): werte["build"],
    }
    sektion = ""
    geaendert = []
    for index, zeile in enumerate(zeilen):
        kopf = re.match(r"^\s*\[([A-Za-z_.]+)\]\s*$", zeile)
        if kopf:
            sektion = kopf.group(1)
            continue
        treffer = re.match(r"^(\s*([A-Za-z_]+)\s*=\s*)", zeile)
        if not treffer:
            continue
        schluessel = (sektion, treffer.group(2))
        if schluessel not in zu_setzen:
            continue
        neu = zu_setzen.pop(schluessel)
        rumpf = treffer.group(1) + '"' + neu + '"'
        # Kommentar hinter dem Wert erhalten, samt Ausrichtung.
        kommentar = ""
        if "#" in zeile:
            vor, _, nach = zeile.partition("#")
            if vor.count('"') % 2 == 0:
                kommentar = " " * max(len(vor) - len(rumpf), 3) + "#" + nach
        if zeilen[index] != rumpf + kommentar:
            geaendert.append(treffer.group(2) + " = " + neu)
        zeilen[index] = rumpf + kommentar

    if zu_setzen:
        fehlend = ", ".join(s + "." + k for s, k in sorted(zu_setzen))
        raise ImportError_(
            "In der vorhandenen product.toml fehlen die Eintraege: " + fehlend + "\n"
            "Sie muessen dort stehen, damit sie ersetzt werden koennen. Entweder "
            "ergaenzen\noder die Datei loeschen und diesen Aufruf wiederholen - "
            "dann wird sie neu angelegt."
        )

    io.open(pfad, "w", encoding="utf-8", newline="\n").write("\n".join(zeilen))
    if geaendert:
        for text in geaendert:
            log("  geaendert: " + text)
    else:
        log("  product.toml war bereits auf diesem Stand.")


def importiere(kennung, produkt_id, manifest_datei, log=print):
    daten = lies_manifest(manifest_datei)
    eintrag = eintrag_suchen(daten, kennung)

    opsi = eintrag.get("opsi") or {}
    produkt_id = produkt_id or str(opsi.get("productId", "")) or kennung
    build = ziel_build(eintrag)
    version = version_aus_datum(eintrag)
    quelle, datei_info = quelldatei(manifest_datei, eintrag)

    log("Update    : " + str(eintrag.get("title", "")))
    log("Produkt   : " + produkt_id)
    log("Version   : " + version + "   (Erscheinungsdatum)")
    log("Ziel-Build: " + build)

    produkt_dir = os.path.join(ROOT, "products", produkt_id)
    files_dir = os.path.join(produkt_dir, "files")
    toml_pfad = os.path.join(produkt_dir, "product.toml")
    neu = not os.path.isfile(toml_pfad)

    # Stabiler Dateiname ohne KB-Nummer: sonst muesste bei jedem Update
    # der Eintrag [source] installer nachgezogen werden, und alte
    # Dateien blieben im Verzeichnis liegen - wo DISM sie als
    # Checkpoint-Kandidaten mitlesen wuerde.
    zielname = produkt_id + ".msu"

    os.makedirs(files_dir, exist_ok=True)
    for name in sorted(os.listdir(files_dir)):
        if name.lower().endswith(".msu") and name != zielname:
            log("  Hinweis: " + name + " liegt ebenfalls in files/. DISM zieht "
                "solche Dateien\n           als Checkpoint-Updates heran. Falls "
                "das nicht gewollt ist, entfernen.")

    ziel = os.path.join(files_dir, zielname)
    if os.path.isfile(ziel) and os.path.getsize(ziel) == datei_info.get("SizeBytes"):
        log("  " + zielname + " liegt bereits in der erwarteten Groesse vor - "
            "wird nicht erneut kopiert.")
    else:
        kopiere_und_pruefe(quelle, ziel, datei_info.get("Sha256"), log)

    werte = {
        "pid": produkt_id,
        "name": str(opsi.get("name", "")) or str(eintrag.get("category", produkt_id)),
        "beschreibung": str(opsi.get("description", "")).replace('"', "'"),
        "datei": zielname,
        "version": version,
        "build": build,
        # Das Update setzt eine Windows-Ausgabe voraus; die Buildnummer
        # vor dem Punkt ist genau deren Kennung (26200 = 25H2).
        "min_build": build.split(".")[0],
        "platz": max(20000, int(datei_info.get("SizeBytes", 0) // 1048576) * 3),
    }

    if neu:
        schreibe_product_toml(toml_pfad, werte, log)
    else:
        aktualisiere_product_toml(toml_pfad, werte, log)

    log("")
    log("Fertig. Naechste Schritte im Panel: Analysieren, Hochladen, Paket bauen.")
    log("Die Paketversion erhoeht opsi-build.sh --bump.")
    return produkt_id


def main(argv):
    parser = argparse.ArgumentParser(
        description="Uebernimmt ein Windows-Update aus der manifest.json "
                    "von win11-offline-updater in ein opsi-Produkt.")
    parser.add_argument("kennung", nargs="?",
                        help="id aus der manifest.json, z. B. win11-25h2-cumulative")
    parser.add_argument("--produkt", default="",
                        help="Verzeichnisname unter products/ "
                             "(Vorgabe: opsi.productId aus dem Manifest)")
    parser.add_argument("--manifest", default="",
                        help="Pfad zur manifest.json")
    parser.add_argument("--list", action="store_true",
                        help="nur auflisten, was das Manifest enthaelt")
    args = parser.parse_args(argv[1:])

    try:
        pfad = manifest_pfad(args.manifest)
        if args.list or not args.kennung:
            daten = lies_manifest(pfad)
            print("Manifest: " + pfad)
            print("")
            print("%-26s %-10s %-12s %s" % ("id", "KB", "Datum", "Build"))
            print("-" * 72)
            for eintrag in daten:
                try:
                    build = ziel_build(eintrag)
                except ImportError_:
                    build = "-"
                print("%-26s %-10s %-12s %s" % (
                    str(eintrag.get("id", ""))[:26],
                    str(eintrag.get("kb", "") or "-")[:10],
                    str(eintrag.get("releaseDate", ""))[:12],
                    build))
            if not args.kennung:
                print("")
                print("Aufruf zum Uebernehmen: "
                      "python bin/win/import-msu.py <id>")
            return 0
        importiere(args.kennung, args.produkt, pfad)
        return 0
    except ImportError_ as exc:
        sys.stderr.write("FEHLER: " + str(exc) + "\n")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
