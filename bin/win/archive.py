#!/usr/bin/env python3
"""
archive.py - der Installer steckt in einem ZIP-Archiv.

Manche Hersteller liefern ihre MSI nicht direkt aus, sondern verpackt:
hinter der Download-Adresse liegt "paint.net.5.1.12.winmsi.x64.zip", und
erst darin die "paint.net.5.1.12.winmsi.x64.msi". Im Repository soll
trotzdem der Installer liegen - nur ihn kann der Client ausfuehren, und
nur ihm sieht probe.py Version und Produktcode an.

Hier steht, was fetch.py und newproduct.py dafuer brauchen: erkennen,
dass eine Datei ein Archiv ist, den Installer darin bestimmen, ihn
herausholen. Bestimmt wird ohne zu raten - bei mehreren Kandidaten
steht die Liste in der Fehlermeldung, und [source] urlUnpack waehlt.

Gemeint ist nur das blanke ZIP. Eine EXE mit vorangestelltem Entpacker
(WinZip Self-Extractor) ist fuer zipfile ebenfalls ein Archiv, kann aber
genauso gut ein richtiger Installer sein - die fasst hier niemand an,
dazu sagt probe.py etwas.
"""

import os
import re
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import regexworker  # noqa: E402

# Was als Installer gilt, wenn niemand etwas anderes sagt.
INSTALLER_EXTENSIONS = (".msi", ".exe", ".msu")

# So viele Namen nennt eine Fehlermeldung hoechstens.
MAX_LISTED = 15

# Mehr packt extract() nicht aus. Die groessten Installer im Bestand
# liegen unter 1 GB; ein Archiv, das sich zu mehr entfaltet, ist kaputt
# oder boeswillig, und die Platte soll daran nicht volllaufen.
MAX_MEMBER_BYTES = 4 * 1024 ** 3


class ArchiveError(Exception):
    pass


def is_plain_zip(path):
    """
    True, wenn die Datei mit einem ZIP-Kopf beginnt - also kein Entpacker
    davorsteht. Dazu zaehlt auch das leere Archiv (es beginnt gleich mit
    dem Endeintrag): Als Installer abgelegt waere es Muell, als Archiv
    erkannt endet es in "passt keine Datei".
    """
    try:
        with open(path, "rb") as handle:
            return handle.read(4) in (b"PK\x03\x04", b"PK\x05\x06", b"PK\x06\x06")
    except OSError:
        return False


def member_names(path):
    """Die Dateien im Archiv (ohne Verzeichniseintraege), Pfade mit "/"."""
    try:
        with zipfile.ZipFile(path) as archive:
            return [info.filename for info in archive.infolist() if not info.is_dir()]
    except (OSError, zipfile.BadZipFile) as exc:
        raise ArchiveError("Das Archiv laesst sich nicht lesen: " + str(exc))


def _listed(names):
    lines = ["    " + name for name in names[:MAX_LISTED]]
    if len(names) > MAX_LISTED:
        lines.append("    ... und {0} weitere".format(len(names) - MAX_LISTED))
    return "\n".join(lines)


def choose(names, extensions=INSTALLER_EXTENSIONS, pattern=""):
    """
    Welche Datei aus dem Archiv der Installer ist.

    pattern ist [source] urlUnpack: ein regulaerer Ausdruck, der auf den
    Pfad im Archiv passen muss (Gross-/Kleinschreibung egal). Ohne ihn
    gilt die einzige Datei mit einer der Endungen aus extensions.

    Genau ein Treffer ist die Antwort; keiner oder mehrere sind ein
    ArchiveError, der die Kandidaten nennt.
    """
    pattern = (pattern or "").strip()
    if pattern:
        # Erst hier pruefen, ob der Ausdruck ueberhaupt gueltig ist - was
        # danach scheitert (Zeitgrenze, Arbeiter startet nicht), ist ein
        # anderer Fehler und soll nicht "kein gueltiger Ausdruck" heissen.
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ArchiveError("urlUnpack ist kein gueltiger Ausdruck: " + str(exc))
        try:
            hits = regexworker.select(pattern, names, re.IGNORECASE)
        except regexworker.RegexError as exc:
            raise ArchiveError("urlUnpack: " + str(exc))
        what = 'urlUnpack = "{0}"'.format(pattern)
    else:
        hits = [name for name in names if name.lower().endswith(tuple(extensions))]
        what = "die Endung " + " / ".join(extensions)
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise ArchiveError(
            "Im Archiv passt keine Datei auf {0}. Es enthaelt:\n{1}".format(
                what, _listed(names)))
    raise ArchiveError(
        "Im Archiv passen {0} Dateien auf {1}:\n{2}\n"
        "Welche gemeint ist, sagt [source] urlUnpack - ein Ausdruck, der nur auf "
        "eine davon passt.".format(len(hits), what, _listed(hits)))


def extract(path, name, dest):
    """
    Holt die Datei name aus dem Archiv nach dest. Erst in eine .part-Datei,
    dann umbenennen - bei einem Abbruch bleibt keine halbe Datei liegen.
    Geschrieben wird genau an dest; der Pfad im Archiv spielt keine Rolle.
    """
    temp = dest + ".part"
    try:
        with zipfile.ZipFile(path) as archive, archive.open(name) as source, \
                open(temp, "wb") as target:
            # Mitzaehlen statt der Groessenangabe im Archiv zu glauben: die
            # steht im Verzeichnis und laesst sich beliebig hinschreiben.
            written = 0
            while True:
                block = source.read(1024 * 1024)
                if not block:
                    break
                written += len(block)
                if written > MAX_MEMBER_BYTES:
                    raise ArchiveError(
                        "ausgepackt groesser als {0:.0f} GB - das ist kein "
                        "Installer.".format(MAX_MEMBER_BYTES / 1024 ** 3))
                target.write(block)
        os.replace(temp, dest)
    except Exception as exc:
        raise ArchiveError("{0} liess sich nicht auspacken: {1}".format(name, exc)) from exc
    finally:
        if os.path.exists(temp):
            try:
                os.remove(temp)
            except OSError:
                pass
    return dest
