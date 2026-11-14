#!/usr/bin/env python3
"""
fetch.py - laedt die Installerdatei eines Produkts herunter.

Die URL steht in products/<id>/product.toml unter [source] url.
Fehlt sie, ist der Schritt schlicht nicht zustaendig - die Datei wird
dann von Hand in products/<id>/files/ abgelegt und nur probe.py
ausgefuehrt.

Steht dort eine Versionsnummer, veraltet die Adresse mit jedem Release.
Dann wird sie besser ermittelt statt hinterlegt: [source] urlRegex liest
sie aus einer Seite des Herstellers ab, siehe downloadurl.py.

Der Zieldateiname kommt aus [source] installer und ist damit stabil,
auch wenn der Hersteller die Versionsnummer in seinen Dateinamen
schreibt. Genau darauf beruht die ganze Werkzeugkette: der Dateiname
im Repository aendert sich nie, die Version kommt aus der Datei selbst.

Liefert die Adresse ein ZIP-Archiv, in dem der Installer steckt, wird er
ausgepackt (archive.py): die einzige Datei mit der Endung des Ziels, oder
die, auf die [source] urlUnpack passt.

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

import archive  # noqa: E402
import downloadurl  # noqa: E402
import ofwhttp  # noqa: E402
import probe  # noqa: E402
import review  # noqa: E402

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


def place(staging, dest, source, log=print):
    """
    Legt die geladene Datei ans Ziel. Ist sie ein ZIP-Archiv und das Ziel
    ein Installer, wird der Installer daraus ausgepackt - welcher, sagt
    [source] urlUnpack, sonst die einzige Datei mit der Endung des Ziels.

    Rueckgabe: der Pfad im Archiv, "" wenn nichts auszupacken war.
    """
    pattern = (source.get("urlUnpack") or "").strip()
    extension = os.path.splitext(dest)[1].lower()
    if not archive.is_plain_zip(staging):
        if pattern:
            raise FetchError(
                "[source] urlUnpack ist gesetzt, die Adresse liefert aber kein "
                "ZIP-Archiv. Liefert der Hersteller den Installer jetzt direkt "
                "aus, gehoert urlUnpack geleert.")
        os.replace(staging, dest)
        return ""
    if not pattern and extension not in archive.INSTALLER_EXTENSIONS:
        # Ein Ziel, das selbst ein Archiv sein darf (.zip), bleibt eines.
        os.replace(staging, dest)
        return ""
    names = archive.member_names(staging)
    member = archive.choose(names, (extension,), pattern)
    log("  Die Adresse liefert ein ZIP-Archiv ({0} Dateien). Daraus wird "
        "ausgepackt: {1}".format(len(names), member))
    archive.extract(staging, member, dest)
    return member


def fetch_product(product_id, cfg=None, log=print, remember=True, cancel=None):
    """
    Laedt die Installerdatei von [source] url.

    @param product_id Verzeichnisname unter products/
    @param cfg        Inhalt von config.toml, None = selbst laden
    @param log        Funktion fuer Protokollzeilen
    @param remember   am Ende auf probe.py hinweisen. Das Panel schaltet
                      das ab, weil es danach selbst analysiert.
    @param cancel     Funktion ohne Argumente; liefert sie True, bricht der
                      Download ab - siehe ofwhttp.download().
    @return Pfad der Datei, None ohne hinterlegte Adresse
    @throws FetchError          mit erklaerender Meldung
    @throws ofwhttp.Cancelled   der Aufrufer hat abgebrochen; die bisherige
                                Datei steht dann unveraendert da
    """
    product = product_config(product_id)
    source = product.get("source", {})
    errors = review.configuration_errors(product)
    if errors:
        raise FetchError("\n".join(errors))
    url = (source.get("url") or "").strip()
    rel = source.get("installer")
    resolve = downloadurl.has_rule(source)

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
        url, error = downloadurl.resolve_url(source, cfg=cfg)
        if error:
            raise FetchError("Die Download-Adresse liess sich nicht ermitteln.\n"
                             + error + "\n\nPruefen ohne zu laden: im Panel Produkt -> "
                             "Download-Adresse einrichten ..., oder  python "
                             "bin\\win\\downloadurl.py " + product_id)
        log("  ermittelt: " + url)

    dest = os.path.join(ROOT, "products", product_id, rel.replace("/", os.sep))
    log("  Quelle: " + url)
    log("  Ziel  : " + dest)
    if url.lower().startswith("http://"):
        # Ohne TLS kann unterwegs jeder die Antwort austauschen - auch die
        # Weiterleitung auf eine andere Datei. Geladen wird trotzdem: manche
        # Hersteller bieten nichts anderes an.
        log("  WARNUNG: Die Adresse ist unverschluesselt (http://). Ob die Datei "
            "unterwegs veraendert wurde, laesst sich nicht feststellen. Gibt es "
            "dieselbe Adresse mit https://, gehoert die nach product.toml.")

    previous = os.path.getsize(dest) if os.path.isfile(dest) else 0
    # Erst neben das Ziel laden: ob ein Archiv kommt, zeigt erst die Datei
    # selbst, und passt darin nichts, soll der bisherige Installer noch
    # dastehen. Die Endung bleibt, weil ofwhttp daran eine Webseite an
    # Stelle eines Installers erkennt.
    staging = os.path.join(os.path.dirname(dest), "~" + os.path.basename(dest))
    try:
        _path, vendor_filename = ofwhttp.download(
            url, staging, cfg=cfg, cancel=cancel,
            log=lambda line: log(line.replace(staging, dest)))
        member = place(staging, dest, source, log)
    except ofwhttp.Cancelled:
        raise
    except (ofwhttp.DownloadError, archive.ArchiveError) as exc:
        raise FetchError(str(exc))
    finally:
        if os.path.exists(staging):
            try:
                os.remove(staging)
            except OSError:
                pass
    if member:
        # Die Version steht im Namen der Datei, die jetzt im Repository
        # liegt - nicht im Namen des Archivs.
        vendor_filename = os.path.basename(member)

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
