#!/usr/bin/env python3
"""
fetch.py - laedt die Installerdatei eines Produkts herunter.

Die URL steht in products/<id>/product.toml unter [source] url.
Fehlt sie, ist der Schritt schlicht nicht zustaendig - die Datei wird
dann von Hand in products/<id>/files/ abgelegt und nur probe.py
ausgefuehrt.

Steht dort eine Versionsnummer, veraltet die Adresse mit jedem Release.
Dann wird sie besser ermittelt statt hinterlegt: [source] urlRegex liest
sie aus einer Seite des Herstellers ab, siehe versioncheck.py.

Der Zieldateiname kommt aus [source] installer und ist damit stabil,
auch wenn der Hersteller die Versionsnummer in seinen Dateinamen
schreibt. Genau darauf beruht die ganze Werkzeugkette: der Dateiname
im Repository aendert sich nie, die Version kommt aus der Datei selbst.

Wie der Hersteller die Datei nennt, wird trotzdem festgehalten - in
probe.json unter quellname. Gibt die Datei selbst keine brauchbare
Version her, ist das der einzige Anhaltspunkt, der noch bleibt.

Aufruf:
    python bin\\win\\fetch.py                 # alle Produkte mit url
    python bin\\win\\fetch.py firefox 7zip    # nur diese
"""

import os
import sys
import tomllib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ofwhttp  # noqa: E402
import probe  # noqa: E402
import versioncheck  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class FetchError(Exception):
    pass


def product_config(product_id):
    path = os.path.join(ROOT, "products", product_id, "product.toml")
    if not os.path.isfile(path):
        raise FetchError("Keine product.toml fuer " + product_id)
    try:
        with open(path, "rb") as handle:
            return tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        raise FetchError("product.toml ist fehlerhaft: " + str(exc))


def fetch_product(product_id, cfg=None, log=print, remember=True):
    """
    Laedt die Installerdatei von [source] url.

    Rueckgabe: Pfad der Datei, None ohne hinterlegte Adresse.
    remember: am Ende auf probe.py hinweisen. Das Panel schaltet das ab,
    weil es danach selbst analysiert.
    """
    product = product_config(product_id)
    source = product.get("source", {})
    url = (source.get("url") or "").strip()
    rel = source.get("installer")
    resolve = versioncheck.has_download_rule(source)

    # Zuerst die Frage, ob es ueberhaupt etwas zu laden gibt: ein
    # Dateipaket (files) hat weder Adresse noch Installer, und das ist
    # kein Fehler, sondern die Bauart.
    if not url and not resolve:
        log("  Keine Download-Adresse hinterlegt - uebersprungen. Die Datei "
            "wird von Hand abgelegt.")
        return None
    if not rel:
        raise FetchError("In product.toml fehlt [source] installer.")

    if resolve:
        # Die Adresse wird jedes Mal neu ermittelt, unabhaengig davon, ob
        # vorher geprueft wurde. Scheitert das, wird NICHT auf [source] url
        # ausgewichen - das luede still die alte Version.
        log("  Adresse wird ermittelt (urlRegex) ...")
        url, error = versioncheck.resolve_download(source, cfg=cfg)
        if error:
            raise FetchError("Die Download-Adresse liess sich nicht ermitteln.\n"
                             + error + "\n\nPruefen ohne zu laden:  python "
                             "bin\\win\\versioncheck.py --download " + product_id)
        log("  ermittelt: " + url)

    dest = os.path.join(ROOT, "products", product_id, rel.replace("/", os.sep))
    log("  Quelle: " + url)
    log("  Ziel  : " + dest)

    previous = os.path.getsize(dest) if os.path.isfile(dest) else 0
    try:
        _path, vendor_filename = ofwhttp.download(url, dest, cfg=cfg, log=log)
    except ofwhttp.DownloadError as exc:
        raise FetchError(str(exc))

    now = os.path.getsize(dest)
    probe.remember_vendor_filename(product_id, vendor_filename, now)
    if previous and previous == now:
        log("  Die Datei ist unveraendert geblieben (gleiche Groesse).")
    elif previous:
        log("  Die Datei wurde ersetzt ({0} -> {1} Byte).".format(previous, now))
    if remember:
        log("  Nicht vergessen: probe.py ausfuehren, sonst bricht der Build ab.")
    return dest


def main(argv):
    ids = argv[1:]
    base = os.path.join(ROOT, "products")
    if not ids:
        ids = sorted(name for name in os.listdir(base)
                     if os.path.isfile(os.path.join(base, name, "product.toml")))
    cfg = ofwhttp.load_config()

    failures = 0
    for product_id in ids:
        print("=" * 67)
        print("Produkt: " + product_id)
        try:
            fetch_product(product_id, cfg=cfg)
        except (FetchError, ofwhttp.DownloadError) as exc:
            print("")
            print("  FEHLER: " + str(exc))
            failures += 1
    print("=" * 67)
    if failures:
        print("{0} Produkt(e) mit Fehler.".format(failures))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
