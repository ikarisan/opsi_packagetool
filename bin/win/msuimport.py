#!/usr/bin/env python3
"""
msuimport.py - uebernimmt Windows-Update-Dateien (.msu) in ein
opsi-Produkt dieses Frameworks.

Ausgangspunkt sind die DATEIEN, nicht ein Katalog. Das ist Absicht und
hat zwei Gruende:

  * Seit Windows 11 24H2 kann ein Kumulativupdate ein Vorgaenger-Update
    voraussetzen ("Checkpoint"). DISM loest das selbst auf, indem es im
    Verzeichnis der Zieldatei nach den noetigen Vorgaengern sucht. Ein
    Produkt enthaelt deshalb ein bis mehrere .msu, und welche das sind,
    entscheidet der Mensch.
  * Eine von Hand aus dem Microsoft Update Catalog geladene Datei soll
    genauso funktionieren wie eine aus win11-offline-updater.

Die manifest.json jenes Werkzeugs wird - wenn vorhanden - nur als
Ausfuellhilfe gelesen: Erscheinungsdatum, Ziel-Buildnummer und SHA256.
Sie wird niemals veraendert.

Der Angelpunkt ist die Ziel-Buildnummer. Der Client entscheidet an ihr,
ob das Update noetig ist, und weist nach dem Neustart an ihr nach, dass
es angekommen ist. Ein falscher Wert faellt beim Bauen NICHT auf - er
faellt auf jedem Client auf, und zwar nach dem Neustart. Deshalb wird
die Form geprueft und nichts geraten.

Aufruf auf der Kommandozeile:
    python bin/win/msuimport.py --list
    python bin/win/msuimport.py --produkt win11-cumulative_25h2 D:\\pfad\\update.msu
Bequemer geht es im Panel unter "Produkt -> MSU-Update verwalten".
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
if os.path.join(ROOT, "bin", "win") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "bin", "win"))

import ofwhttp  # noqa: E402


class MsuError(Exception):
    """Bedienfehler - soll nicht wie ein Absturz aussehen."""


# Der Titel eines Kumulativupdates endet auf "(KB<nummer>) (<build>.<rev>)".
# Die Buildnummer ist fuenfstellig (26100, 26200, ...), die Revision
# beliebig lang - dieselbe Skala, die LCUVer auf dem Client liefert.
BUILD_MUSTER = re.compile(r"\((\d{5}\.\d+)\)")
BUILD_FORM = re.compile(r"^\d{5}\.\d+$")
DATUM_FORM = re.compile(r"^\d{4}\.\d{2}\.\d{2}$")
KB_IM_NAMEN = re.compile(r"kb(\d{6,8})", re.IGNORECASE)


# ---------------------------------------------------------------------
# manifest.json - ausschliesslich lesend
# ---------------------------------------------------------------------

def manifest_pfad(argument=""):
    """Pfad zur manifest.json: Argument schlaegt Konfiguration."""
    if argument:
        return argument
    try:
        cfg = ofwhttp.load_config()
    except Exception:  # noqa: BLE001 - ohne Manifest geht es auch
        return ""
    return (cfg.get("updates", {}) or {}).get("manifest", "")


def lies_manifest(pfad):
    if not pfad or not os.path.isfile(pfad):
        return []
    try:
        # utf-8-sig: PowerShell schreibt je nach Version eine BOM.
        with io.open(pfad, encoding="utf-8-sig") as handle:
            daten = json.load(handle)
    except (ValueError, OSError) as exc:
        raise MsuError("Die manifest.json ist nicht lesbar: " + str(exc))
    if not isinstance(daten, list):
        raise MsuError(
            "Die manifest.json enthaelt keine Liste von Updates, sondern "
            + type(daten).__name__ + ". Passt die Version des Ladewerkzeugs?"
        )
    return daten


def build_aus_titel(titel):
    """
    Ziel-Buildnummer aus dem Titel, oder "" wenn sie nicht eindeutig ist.

    Bewusst kein Raten: nennt der Titel mehrere Builds (das kommt bei
    Updates fuer mehrere Windows-Ausgaben vor), wird nichts geliefert
    und der Mensch entscheidet.
    """
    einmalig = sorted(set(BUILD_MUSTER.findall(str(titel or ""))))
    return einmalig[0] if len(einmalig) == 1 else ""


def datum_als_version(roh):
    """Erscheinungsdatum JJJJ-MM-TT als Produktversion JJJJ.MM.TT."""
    treffer = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(roh or "").strip())
    return ".".join(treffer.groups()) if treffer else ""


def manifest_index(pfad):
    """
    Dateiname (klein geschrieben) -> was das Manifest darueber weiss.
    Damit laesst sich eine ausgewaehlte Datei wiedererkennen, egal wie
    sie in den Auswahldialog gekommen ist.
    """
    index = {}
    for eintrag in lies_manifest(pfad):
        if not isinstance(eintrag, dict):
            continue
        opsi = eintrag.get("opsi") or {}
        gemeinsam = {
            "titel": str(eintrag.get("title", "")),
            # Das Manifest schreibt fuer Eintraege ohne KB-Nummer JSON-null;
            # ohne das "or" stuende hier die Zeichenkette "None".
            "kb": str(eintrag.get("kb") or ""),
            "version": datum_als_version(eintrag.get("releaseDate")),
            "build": build_aus_titel(eintrag.get("title")),
            "name": str(opsi.get("name", "")) or str(eintrag.get("category", "")),
            "beschreibung": str(opsi.get("description", "")),
            "produkt_id": str(opsi.get("productId", "")),
            "ordner": os.path.join(os.path.dirname(pfad),
                                   str(eintrag.get("folder", ""))),
        }
        for datei in eintrag.get("files") or []:
            name = str(datei.get("Name", ""))
            if not name:
                continue
            eintragskopie = dict(gemeinsam)
            eintragskopie["sha256"] = str(datei.get("Sha256", "")).upper()
            eintragskopie["groesse"] = datei.get("SizeBytes")
            index[name.lower()] = eintragskopie
    return index


def kb_aus_dateiname(name):
    treffer = KB_IM_NAMEN.search(os.path.basename(name))
    return ("KB" + treffer.group(1)) if treffer else ""


# ---------------------------------------------------------------------
# Begleitdateien neben der .msu
# ---------------------------------------------------------------------
# Der Fetcher legt zu jedem Update ein readme.md in dessen Ordner. Darin
# steht alles, was hier gebraucht wird - und zwar ueber GENAU DIE Datei,
# die daneben liegt. Deshalb hat es Vorrang vor der zentralen
# manifest.json: wer ein Update von Hand irgendwohin kopiert, nimmt den
# Ordner mit, nicht das Manifest des Laufs. Und wenn beide etwas ueber
# dieselbe KB-Nummer sagen, aber verschiedene Pruefsummen nennen, gehoert
# der Datei geglaubt, die danebenliegt.

def lies_version_json(ordner, dateiname):
    """
    Optionale version.json neben der .msu. Vorgesehenes Format - wer den
    Fetcher erweitert, kann sich daran halten:

        {
          "kb":          "KB5094126",
          "releaseDate": "2026-06-09",
          "targetBuild": "26200.8655",
          "name":        "Windows 11 25H2 - Kumulatives Update",
          "description": "June 9, 2026-KB5094126 (OS Builds 26200.8655 ...)",
          "productId":   "win11-cumulative_25h2",
          "files": [{"name": "...msu", "sha256": "93078133...", "size": 3032505601}]
        }

    Alle Felder sind optional; was fehlt, wird aus readme.md oder der
    manifest.json ergaenzt.
    """
    pfad = os.path.join(ordner, "version.json")
    if not os.path.isfile(pfad):
        return {}
    try:
        with io.open(pfad, encoding="utf-8-sig") as handle:
            daten = json.load(handle)
    except (ValueError, OSError):
        return {}
    if not isinstance(daten, dict):
        return {}

    info = {
        "kb": str(daten.get("kb") or ""),
        "version": datum_als_version(daten.get("releaseDate")),
        "build": str(daten.get("targetBuild") or ""),
        "name": str(daten.get("name") or ""),
        "beschreibung": str(daten.get("description") or ""),
        "produkt_id": str(daten.get("productId") or ""),
        "sha256": "",
        "groesse": None,
        "signatur": "",
        "herkunft": "version.json",
    }
    for datei in daten.get("files") or []:
        if not isinstance(datei, dict):
            continue
        if str(datei.get("name", "")).lower() == dateiname.lower():
            info["sha256"] = str(datei.get("sha256") or "").upper()
            info["groesse"] = datei.get("size")
            info["signatur"] = str(datei.get("signature") or "")
            break
    return info


def lies_readme(ordner, dateiname):
    """
    readme.md neben der .msu auswerten. Bewusst nachsichtig: was sich
    nicht finden laesst, bleibt leer und wird spaeter von Hand ergaenzt.
    Keine Zeile darin ist ein Abbruchgrund.
    """
    pfad = os.path.join(ordner, "readme.md")
    if not os.path.isfile(pfad):
        return {}
    try:
        with io.open(pfad, encoding="utf-8-sig") as handle:
            text = handle.read()
    except OSError:
        return {}

    zeilen = text.split("\n")
    info = {"kb": "", "version": "", "build": "", "name": "",
            "beschreibung": "", "produkt_id": "", "sha256": "",
            "groesse": None, "signatur": "", "herkunft": "readme.md"}

    # Ueberschrift: "# 2026-06 Cumulative Update ... (KB5094126) (26200.8655)"
    for zeile in zeilen:
        if zeile.startswith("# "):
            info["build"] = build_aus_titel(zeile)
            treffer = re.search(r"\((KB\d{6,8})\)", zeile, re.IGNORECASE)
            if treffer:
                info["kb"] = treffer.group(1).upper()
            break

    # Feldtabelle "| Feld | Wert |"
    felder = {}
    for zeile in zeilen:
        spalten = [s.strip() for s in zeile.strip().strip("|").split("|")]
        if len(spalten) == 2 and spalten[0] and not spalten[0].startswith("-"):
            felder.setdefault(spalten[0], spalten[1])
    info["version"] = datum_als_version(felder.get("Erscheinungsdatum", ""))
    info["name"] = felder.get("Kategorie", "")
    if not info["kb"]:
        info["kb"] = felder.get("KB", "")

    # Dateitabelle "| Datei | Groesse | SHA256 | Signatur |"
    for zeile in zeilen:
        spalten = [s.strip() for s in zeile.strip().strip("|").split("|")]
        if len(spalten) < 4:
            continue
        if spalten[0].lower() != dateiname.lower():
            continue
        try:
            info["groesse"] = int(spalten[1].replace(".", "").replace(" ", ""))
        except ValueError:
            pass
        info["sha256"] = spalten[2].strip("` ").upper()
        info["signatur"] = spalten[3]
        break

    # Changelog: der Absatz unter der letzten Ueberschrift.
    absatz = []
    sammeln = False
    for zeile in zeilen:
        if zeile.startswith("## "):
            sammeln = "Beschreibung" in zeile or "Changelog" in zeile
            continue
        if not sammeln:
            continue
        if zeile.startswith("---") or zeile.startswith(">"):
            break
        if zeile.strip():
            absatz.append(zeile.strip())
    info["beschreibung"] = " ".join(absatz)
    return info


def schreibe_version_json(produkt_dir, werte, eintraege):
    """
    Legt im Produktverzeichnis eine version.json ab - normalisiert, egal
    aus welcher Quelle die Angaben kamen.

    Bewusst NICHT in files/: dieses Verzeichnis wandert bei source.type =
    "msu" vollstaendig ins Paket (copy_source_dir) und damit auf jeden
    Client. Metadaten haben dort nichts verloren; sie gehoeren neben die
    product.toml, wo auch sonst das Wissen ueber das Produkt steht.

    Vorhandene Eintraege zu Dateien, die weiterhin dabei sind, bleiben
    erhalten. Sonst gingen Pruefsumme und Groesse verloren, sobald ein
    Produkt ein zweites Mal geoeffnet wird - dort ist die Datei ja
    "liegt bereits im Produkt" und bringt nichts Neues mit.
    """
    pfad = os.path.join(produkt_dir, "version.json")
    vorher = {}
    if os.path.isfile(pfad):
        try:
            with io.open(pfad, encoding="utf-8-sig") as handle:
                alt = json.load(handle)
            for datei in (alt.get("files") or []):
                if isinstance(datei, dict) and datei.get("name"):
                    vorher[str(datei["name"]).lower()] = datei
        except (ValueError, OSError):
            pass

    dateien = []
    for eintrag in eintraege:
        alt = vorher.get(eintrag["name"].lower(), {})
        satz = {"name": eintrag["name"], "target": bool(eintrag.get("ziel"))}
        for feld, quelle in (("sha256", "sha256"), ("size", "groesse"),
                             ("signature", "signatur")):
            wert = eintrag.get(quelle) or alt.get(feld)
            if wert not in ("", None):
                satz[feld] = wert
        dateien.append(satz)

    # Die KB-Nummer steht im Dateinamen der Zieldatei. Sie von dort zu
    # nehmen ist kein Raten - sie IST die Kennung des Updates. Damit
    # bleibt das Feld auch dann gefuellt, wenn die Datei laengst im
    # Produkt liegt und keine Begleitdatei mehr daneben steht.
    kb = werte.get("kb", "")
    if not kb:
        for eintrag in eintraege:
            if eintrag.get("ziel"):
                kb = kb_aus_dateiname(eintrag["name"])
                break

    inhalt = {
        "kb": kb,
        "releaseDate": str(werte.get("version", "")).replace(".", "-"),
        "targetBuild": werte.get("build", ""),
        "name": werte.get("name", ""),
        "description": werte.get("beschreibung", ""),
        "productId": werte.get("produkt_id", ""),
        "files": dateien,
    }
    with io.open(pfad, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(inhalt, indent=2, ensure_ascii=False) + "\n")
    return pfad


def bekanntes_produkt(produkt_id, wurzel=None):
    """
    Was ein bereits angelegtes Produkt ueber sich weiss.

    Erste Quelle ist die product.toml - sie ist das, was tatsaechlich
    gebaut wird, und damit die Wahrheit. Die version.json daneben
    ergaenzt nur, was dort keinen Platz hat: Pruefsummen, Groessen,
    Signaturstatus.
    """
    wurzel = wurzel or ROOT
    produkt_dir = os.path.join(wurzel, "products", produkt_id)
    info = {"version": "", "build": "", "name": "", "beschreibung": "",
            "kb": "", "dateien": {}}

    toml_pfad = os.path.join(produkt_dir, "product.toml")
    if os.path.isfile(toml_pfad):
        try:
            import tomllib
            with open(toml_pfad, "rb") as handle:
                cfg = tomllib.load(handle)
            info["version"] = str(cfg.get("source", {}).get("version", ""))
            info["build"] = str(cfg.get("detect", {}).get("targetBuild", ""))
            info["kb"] = str(cfg.get("detect", {}).get("kb", ""))
            info["name"] = str(cfg.get("product", {}).get("name", ""))
            info["beschreibung"] = str(cfg.get("product", {}).get("description", ""))
        except Exception:  # noqa: BLE001 - eine kaputte Datei blockiert hier nichts
            pass

    json_pfad = os.path.join(produkt_dir, "version.json")
    if os.path.isfile(json_pfad):
        try:
            with io.open(json_pfad, encoding="utf-8-sig") as handle:
                daten = json.load(handle)
            if not info["kb"]:
                info["kb"] = str(daten.get("kb") or "")
            if not info["version"]:
                info["version"] = datum_als_version(daten.get("releaseDate"))
            if not info["build"]:
                info["build"] = str(daten.get("targetBuild") or "")
            if not info["beschreibung"]:
                info["beschreibung"] = str(daten.get("description") or "")
            for datei in daten.get("files") or []:
                if isinstance(datei, dict) and datei.get("name"):
                    info["dateien"][str(datei["name"]).lower()] = datei
        except (ValueError, OSError):
            pass
    return info


def begleitinfo(pfad):
    """
    Was neben einer .msu ueber sie bekannt ist, in der Reihenfolge des
    Vertrauens: version.json vor readme.md. Leere Felder der ersten
    Quelle werden aus der zweiten gefuellt.
    """
    ordner = os.path.dirname(os.path.abspath(pfad))
    name = os.path.basename(pfad)
    oben = lies_version_json(ordner, name)
    unten = lies_readme(ordner, name)
    if not oben:
        return unten
    if not unten:
        return oben
    zusammen = dict(unten)
    for feld, wert in oben.items():
        if wert not in ("", None):
            zusammen[feld] = wert
    zusammen["herkunft"] = "version.json"
    return zusammen


# ---------------------------------------------------------------------
# Vorschlag und Pruefung
# ---------------------------------------------------------------------

def wissen_ueber(pfad, index):
    """
    Alles, was ueber eine Datei bekannt ist - Begleitdatei schlaegt
    zentrales Manifest.

    Die Reihenfolge ist keine Geschmacksfrage. Die manifest.json
    beschreibt einen bestimmten LAUF des Ladewerkzeugs; die readme.md
    beschreibt die Datei, die danebenliegt. Weichen beide voneinander ab
    - gleiche KB-Nummer, andere Pruefsumme -, dann gilt, was neben der
    Datei steht. Sonst wuerde ein SHA256 aus einem anderen Lauf die
    Uebernahme abbrechen lassen, obwohl die Datei in Ordnung ist.
    """
    info = dict(begleitinfo(pfad))
    zentral = index.get(os.path.basename(pfad).lower(), {})
    if zentral:
        for feld, wert in zentral.items():
            if not info.get(feld) and wert not in ("", None):
                info[feld] = wert
        # Zwei Ausnahmen von "Begleitdatei gewinnt". Sie betreffen
        # ausdruecklich NICHT die Identitaet der Datei (Pruefsumme,
        # Groesse, Signatur) - dort bleibt es dabei -, sondern nur die
        # beiden gepflegten Bezeichner. Die readme.md kennt statt eines
        # Produktnamens nur ihre Kategorie ("Kumulatives Update 25H2
        # (LCU+SSU)"); das Manifest hat den Namen, den jemand vergeben
        # hat, und eine Produkt-ID.
        for feld in ("name", "produkt_id"):
            if zentral.get(feld):
                info[feld] = zentral[feld]
        if not info.get("herkunft"):
            info["herkunft"] = "manifest.json"
    if not info.get("kb"):
        info["kb"] = kb_aus_dateiname(pfad)
    return info


def vorschlag(dateien, index):
    """
    Fuellt aus, was sich ohne Raten ausfuellen laesst.

    dateien: Liste absoluter Pfade. Rueckgabe enthaelt zusaetzlich
    "quellen": je Feld, woher der Wert stammt - damit die Oberflaeche
    anzeigen kann, was gesichert ist und was jemand eingetippt hat.
    """
    werte = {"version": "", "build": "", "name": "", "produkt_id": ""}
    quellen = {}
    for pfad in dateien:
        info = wissen_ueber(pfad, index)
        if not info:
            continue
        for feld in ("version", "build", "name", "produkt_id"):
            if not werte[feld] and info.get(feld):
                werte[feld] = info[feld]
                quellen[feld] = info.get("herkunft", "")
    werte["quellen"] = quellen
    return werte


def pruefe(werte, dateien, ziel, ziel_build=""):
    """
    Liste von Klartextfehlern; leer bedeutet: kann uebernommen werden.

    ziel_build ist die Buildnummer, welche die Begleitdatei der als Ziel
    markierten Datei nennt - falls es eine gibt. Weicht sie von der
    eingetragenen ab, beschreiben Formular und Datei verschiedene
    Updates. Das faellt sonst nirgends auf: gebaut wuerde die eine
    Datei, nachgewiesen die Buildnummer der anderen, und jeder Client
    meldete nach dem Neustart einen Fehlschlag.
    """
    fehler = []
    if not dateien:
        fehler.append("Es ist keine Datei ausgewaehlt.")
    if ziel and ziel not in [os.path.basename(d) for d in dateien]:
        fehler.append("Die als Ziel markierte Datei ist nicht in der Liste.")
    if not ziel and dateien:
        fehler.append("Es ist keine Datei als Ziel markiert.")

    version = str(werte.get("version", "")).strip()
    if not version:
        fehler.append("Es fehlt die Version (Erscheinungsdatum des Updates).")
    elif not DATUM_FORM.match(version):
        fehler.append(
            "Die Version '" + version + "' hat nicht die Form JJJJ.MM.TT, "
            "z. B. 2026.06.09. Das Erscheinungsdatum ist das, was opsi "
            "zwischen zwei Ausgaben vergleicht."
        )

    build = str(werte.get("build", "")).strip()
    kb = str(werte.get("kb", "")).strip().upper()
    if not build and not kb:
        # Ohne eines von beiden kann der Client weder entscheiden noch
        # nachweisen. Welches von beiden, haengt an der Art des Updates:
        # nur ein Kumulativupdate aendert die Windows-Buildnummer.
        fehler.append(
            "Es fehlt die Angabe, woran der Client erkennt, ob das Update "
            "schon drauf ist. Bei einem Kumulativupdate ist das die "
            "Ziel-Buildnummer aus dem Titel, z. B. '(26200.9168)'. Ein "
            ".NET-Rollup oder ein Servicing-Stack-Update aendert die "
            "Buildnummer nicht - dafuer die KB-Nummer eintragen."
        )
    elif build and not BUILD_FORM.match(build):
        hinweis = ""
        if build.startswith("10.0."):
            hinweis = (" Die Angabe aus der Registry ('10.0.26200.8655') muss "
                       "ohne das fuehrende '10.0.' eingetragen werden.")
        fehler.append(
            "Die Ziel-Buildnummer '" + build + "' hat nicht die Form "
            "<Build>.<Revision>, z. B. 26200.8655." + hinweis
        )

    if ziel_build and build and ziel_build != build:
        fehler.append(
            "Die als Ziel markierte Datei (" + str(ziel) + ") gehoert laut "
            "ihrer Begleitdatei zu Build " + ziel_build + ", eingetragen ist "
            "aber " + build + ". Entweder ist die falsche Datei als Ziel "
            "markiert oder die Buildnummer stimmt nicht."
        )

    pid = str(werte.get("produkt_id", "")).strip()
    if not pid:
        fehler.append("Es fehlt der Produktname (Verzeichnis unter products/).")
    elif not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", pid):
        fehler.append(
            "Der Produktname '" + pid + "' ist als opsi-Produkt-ID nicht "
            "zulaessig: erlaubt sind Kleinbuchstaben, Ziffern, Punkt, "
            "Bindestrich und Unterstrich."
        )
    return fehler


# ---------------------------------------------------------------------
# Uebernehmen
# ---------------------------------------------------------------------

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


def pruefe_groesse(quelle, soll_groesse):
    """
    Die angekuendigte Groesse gegen die tatsaechliche.

    Der Sinn ist die Reihenfolge: das kostet einen Systemaufruf und
    faellt sofort, waehrend die Pruefsumme erst nach dem Kopieren von
    mehreren Gigabyte anschlaegt. Ein abgebrochener Download faellt so
    in einer Sekunde auf statt in fuenf Minuten.
    """
    if not soll_groesse:
        return
    ist = os.path.getsize(quelle)
    if int(soll_groesse) == ist:
        return
    raise MsuError(
        os.path.basename(quelle) + " ist " + str(ist) + " Byte gross, "
        "angekuendigt waren " + str(soll_groesse) + ".\n"
        "Die Datei ist unvollstaendig oder es ist eine andere als die, "
        "welche die Begleitdatei beschreibt.\nSie wird nicht uebernommen."
    )


def pruefe_pruefsumme(quelle, soll_hash):
    """Vergleicht eine Quelldatei mit ihrer bekannten SHA256-Pruefsumme."""
    if not soll_hash:
        return
    ist = sha256(quelle)
    if ist == str(soll_hash).upper():
        return
    raise MsuError(
        "Die Pruefsumme von " + os.path.basename(quelle) + " stimmt nicht "
        "mit dem Manifest ueberein.\n"
        "  erwartet: " + str(soll_hash).upper() + "\n"
        "  erhalten: " + ist + "\n"
        "Die Quelldatei ist beschaedigt oder passt nicht zu ihrer "
        "Begleitdatei. Sie wird nicht uebernommen."
    )


def kopiere(quelle, ziel, soll_hash, log):
    groesse = os.path.getsize(quelle)
    log("  Kopiere {0} ({1:.2f} GB) ...".format(
        os.path.basename(ziel), groesse / 1073741824.0))
    shutil.copyfile(quelle, ziel)

    kopiert = os.path.getsize(ziel)
    if kopiert != groesse:
        os.remove(ziel)
        raise MsuError(
            "Die Kopie von " + os.path.basename(quelle) + " ist unvollstaendig: "
            "{0} statt {1} Byte.".format(kopiert, groesse)
        )
    if not soll_hash:
        log("    Kein SHA256 bekannt - die Kopie bleibt ungeprueft.")
        return
    log("    Pruefe SHA256 ...")
    try:
        pruefe_pruefsumme(ziel, soll_hash)
    except MsuError:
        os.remove(ziel)
        raise
    log("    SHA256 stimmt.")


VORLAGE = '''\
# =====================================================================
# {name}
# ---------------------------------------------------------------------
# Angelegt von bin/win/msuimport.py. Beim naechsten Update erneut
# uebernehmen: dann werden installer, version und targetBuild
# ausgetauscht, alles andere bleibt so, wie du es eingestellt hast.
#
# Warum dieses Paket anders funktioniert als die uebrigen:
# docs/windows-updates.md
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
{erkennung}

[install]
exitCodesOk       = [0]
# Nichts hindert ein Betriebssystem-Update am Einspielen.
blockingProcesses = []
# Diese Programme verhindern NICHT die Installation, sondern nur den
# automatischen Neustart danach.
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


def aktualisiere_toml(pfad, werte, log):
    """
    Setzt in einer vorhandenen product.toml genau die Werte, die sich von
    Update zu Update aendern. Prozessliste, Platzbedarf und Properties
    hat jemand bewusst eingestellt und bleiben unberuehrt.
    """
    with io.open(pfad, encoding="utf-8") as handle:
        zeilen = handle.read().split("\n")
    zu_setzen = {
        ("source", "installer"): "files/" + werte["datei"],
        ("source", "version"): werte["version"],
    }
    # Ziel-Buildnummer und KB-Nummer sind die beiden moeglichen
    # Erkennungswege, und ein Produkt hat immer nur einen davon: ein
    # Kumulativupdate aendert die Windows-Buildnummer, ein .NET-Rollup
    # nicht. Ergaenzt wird deshalb nur, was in der Datei schon steht -
    # was dort fehlt, fehlt mit Absicht.
    optional = {
        ("detect", "targetBuild"): werte.get("build", ""),
        ("detect", "kb"): werte.get("kb", ""),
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
        if schluessel in optional:
            neu = optional.pop(schluessel)
            if not neu:
                # Der Eintrag steht in der Datei, wir haben aber nichts
                # dafuer. Stehen lassen statt leeren.
                continue
        elif schluessel in zu_setzen:
            neu = zu_setzen.pop(schluessel)
        else:
            continue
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
        raise MsuError(
            "In der vorhandenen product.toml fehlen die Eintraege: " + fehlend
            + "\nSie muessen dort stehen, damit sie ersetzt werden koennen. "
            "Entweder ergaenzen oder\ndie Datei loeschen und erneut "
            "uebernehmen - dann wird sie neu angelegt."
        )

    with io.open(pfad, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(zeilen))
    for text in geaendert:
        log("  geaendert: " + text)
    if not geaendert:
        log("  product.toml war bereits auf diesem Stand.")


def uebernehmen(produkt_id, eintraege, werte, log=print):
    """
    Bringt products/<id>/files/ auf genau den Stand, den "eintraege"
    beschreibt, und schreibt product.toml.

    eintraege: Liste von {"quelle": pfad oder "", "name": zieldateiname,
                          "ziel": bool, "sha256": str, "groesse": int oder None}
    Ein leeres "quelle" heisst: die Datei liegt bereits am Platz.

    Dass die Liste den Zielzustand beschreibt und nicht nur Zugaenge,
    ist wichtig: eine uebriggebliebene .msu vom Vormonat wuerde DISM als
    Checkpoint-Kandidaten heranziehen.
    """
    produkt_dir = os.path.join(ROOT, "products", produkt_id)
    files_dir = os.path.join(produkt_dir, "files")
    toml_pfad = os.path.join(produkt_dir, "product.toml")
    neu = not os.path.isfile(toml_pfad)
    os.makedirs(files_dir, exist_ok=True)

    # Erst alle Quellen pruefen, dann alte Dateien anfassen. Sonst waere
    # bereits ein funktionierendes Update geloescht, wenn sich die neue
    # Datei als unbrauchbar herausstellt.
    for eintrag in eintraege:
        if eintrag.get("quelle"):
            pruefe_groesse(eintrag["quelle"], eintrag.get("groesse"))
            pruefe_pruefsumme(eintrag["quelle"], eintrag.get("sha256"))

    gewuenscht = {e["name"] for e in eintraege}
    for name in sorted(os.listdir(files_dir)):
        voll = os.path.join(files_dir, name)
        if os.path.isfile(voll) and name not in gewuenscht:
            os.remove(voll)
            log("  entfernt: " + name + " (nicht mehr Teil des Pakets)")

    for eintrag in eintraege:
        ziel_pfad = os.path.join(files_dir, eintrag["name"])
        quelle = eintrag.get("quelle") or ""
        if not quelle:
            continue
        if (os.path.isfile(ziel_pfad)
                and os.path.getsize(ziel_pfad) == os.path.getsize(quelle)
                and os.path.abspath(quelle) != os.path.abspath(ziel_pfad)):
            log("  " + eintrag["name"] + " liegt bereits in gleicher Groesse "
                "vor - wird nicht erneut kopiert.")
            continue
        if os.path.abspath(quelle) == os.path.abspath(ziel_pfad):
            continue
        kopiere(quelle, ziel_pfad, eintrag.get("sha256"), log)

    # Groesse und Pruefsumme nachtragen, wo sie niemand kennt.
    #
    # Der Fall tritt auf, sobald ein Produkt ein zweites Mal uebernommen
    # wird: die .msu liegt dann in files/, und dort steht keine
    # Begleitdatei mehr daneben. Ohne dieses Nachrechnen bliebe in der
    # version.json nur der Dateiname stehen - und damit waere sie kein
    # Beleg mehr dafuer, WELCHE Datei einmal eingespielt wurde. Genau das
    # ist aber ihr Zweck, denn die .msu selbst ist zu gross fuer git.
    #
    # Es kostet einmalig etwa eine halbe Minute je 5 GB. Beim naechsten
    # Mal steht der Wert in der version.json und wird von dort gereicht.
    for eintrag in eintraege:
        ziel_pfad = os.path.join(files_dir, eintrag["name"])
        if not os.path.isfile(ziel_pfad):
            continue
        if not eintrag.get("groesse"):
            eintrag["groesse"] = os.path.getsize(ziel_pfad)
        if not eintrag.get("sha256"):
            log("  Berechne SHA256 von " + eintrag["name"] + " ({0:.2f} GB) - "
                "das dauert einen Moment ...".format(
                    eintrag["groesse"] / 1073741824.0))
            eintrag["sha256"] = sha256(ziel_pfad)
            log("    " + eintrag["sha256"])

    ziel_datei = ""
    for eintrag in eintraege:
        if eintrag.get("ziel"):
            ziel_datei = eintrag["name"]
    if not ziel_datei:
        raise MsuError("Keine der Dateien ist als Ziel markiert.")

    groesse = 0
    for name in os.listdir(files_dir):
        voll = os.path.join(files_dir, name)
        if os.path.isfile(voll):
            groesse += os.path.getsize(voll)

    build = str(werte.get("build", "")).strip()
    kb = str(werte.get("kb", "")).strip().upper()

    # Der Erkennungsweg. Ein Kumulativupdate hinterlaesst eine neue
    # Windows-Buildnummer und wird daran erkannt. Jede andere .msu -
    # .NET-Rollup, Servicing-Stack-Update, Defender-Plattform - aendert
    # sie nicht; dort wird gefragt, ob DISM dieses Paket als installiert
    # fuehrt. Beides zugleich waere widerspruechlich, deshalb steht
    # immer genau eines in der Datei.
    if build:
        erkennung = (
            "# Buildnummer, die das Update hinterlaesst. Der Client "
            "vergleicht sie\n"
            "# vorher (ist das Update noetig?) und nachher (ist es "
            "angekommen?).\n"
            'targetBuild = "' + build + '"'
        )
    else:
        erkennung = (
            "# Dieses Update aendert die Windows-Buildnummer nicht. Erkannt "
            "wird es\n"
            "# daran, ob DISM das Paket mit dieser KB-Nummer als installiert "
            "fuehrt.\n"
            'kb = "' + kb + '"'
        )

    vorlage_werte = {
        "pid": produkt_id,
        "name": werte.get("name") or produkt_id,
        "beschreibung": str(werte.get("beschreibung", "")).replace('"', "'"),
        "datei": ziel_datei,
        "version": werte["version"],
        "build": build,
        "kb": kb,
        "erkennung": erkennung,
        # Die Zahl vor dem Punkt ist die Kennung der Windows-Ausgabe
        # (26200 = 25H2). Aelteres darf das Update nicht bekommen. Ohne
        # Zielbuild gibt es diese Schranke nicht - ein .NET-Rollup
        # bringt seine Anforderungen selbst mit.
        "min_build": build.split(".")[0] if build else "",
        "platz": max(20000, int(groesse // 1048576) * 3),
    }

    if neu:
        with io.open(toml_pfad, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(VORLAGE.format(**vorlage_werte))
        log("  product.toml angelegt.")
    else:
        aktualisiere_toml(toml_pfad, vorlage_werte, log)

    # Die Angaben beim Produkt behalten, statt sie am Quellort zu lassen.
    # Beim naechsten Oeffnen sind sie damit wieder da - und aenderbar.
    schreibe_version_json(produkt_dir, dict(werte, kb=werte.get("kb", "")),
                          eintraege)
    log("  version.json geschrieben (Pruefsummen, Groessen, Signaturstatus).")

    log("")
    if build:
        log("Uebernommen: " + produkt_id + "  Version " + werte["version"]
            + ", Ziel-Build " + build)
    else:
        log("Uebernommen: " + produkt_id + "  Version " + werte["version"]
            + ", erkannt ueber " + kb)
    log("Naechste Schritte: Analysieren, Hochladen, Paket bauen.")
    return produkt_id


# ---------------------------------------------------------------------
# Kommandozeile
# ---------------------------------------------------------------------

def main(argv):
    parser = argparse.ArgumentParser(
        description="Verwaltet MSU-Update-Dateien (.msu) in einem "
                    "opsi-Produkt. Bequemer geht es im Panel unter "
                "'Produkt -> MSU-Update verwalten'.")
    parser.add_argument("dateien", nargs="*",
                        help=".msu-Dateien; die erste gilt als Ziel, weitere "
                             "als Checkpoint-Updates")
    parser.add_argument("--produkt", default="",
                        help="Verzeichnisname unter products/")
    parser.add_argument("--version", default="",
                        help="Erscheinungsdatum als JJJJ.MM.TT")
    parser.add_argument("--build", default="",
                        help="Ziel-Buildnummer, z. B. 26200.8655")
    parser.add_argument("--manifest", default="",
                        help="Pfad zur manifest.json von win11-offline-updater")
    parser.add_argument("--list", action="store_true",
                        help="nur auflisten, was das Manifest enthaelt")
    args = parser.parse_args(argv[1:])

    try:
        pfad = manifest_pfad(args.manifest)
        if args.list or not args.dateien:
            if not pfad:
                raise MsuError(
                    "Es ist nicht bekannt, wo die manifest.json liegt.\n"
                    "Entweder --manifest <pfad> angeben oder in "
                    "bin/win/config.toml eintragen:\n\n"
                    "    [updates]\n"
                    '    manifest = "X:/.../Downloads/manifest.json"'
                )
            print("Manifest: " + pfad)
            print("")
            print("%-46s %-10s %-12s %s" % ("Datei", "KB", "Datum", "Build"))
            print("-" * 84)
            # Nur .msu: alles andere im Manifest (Edge, Defender, MSRT)
            # sind gewoehnliche Installer und laufen ueber "Neues Paket
            # anlegen", nicht ueber diesen Weg.
            gefunden = False
            for name, info in sorted(manifest_index(pfad).items()):
                if not name.endswith(".msu"):
                    continue
                gefunden = True
                print("%-46s %-10s %-12s %s" % (
                    name[:46], info["kb"] or "-",
                    info["version"] or "-", info["build"] or "-"))
            if not gefunden:
                print("(keine .msu im Manifest)")
            if not args.dateien:
                print("")
                print("Uebernehmen: python bin/win/msuimport.py "
                      "--produkt <id> <datei.msu> [weitere.msu ...]")
            return 0

        index = manifest_index(pfad) if pfad else {}
        vorgabe = vorschlag(args.dateien, index)
        werte = {
            "produkt_id": args.produkt or vorgabe["produkt_id"],
            "version": args.version or vorgabe["version"],
            "build": args.build or vorgabe["build"],
            "name": vorgabe["name"],
            "beschreibung": "",
        }
        ziel = os.path.basename(args.dateien[0])
        fehler = pruefe(werte, args.dateien, ziel)
        if fehler:
            raise MsuError("\n".join("  - " + f for f in fehler))

        eintraege = []
        for pos, datei in enumerate(args.dateien):
            info = wissen_ueber(datei, index)
            eintraege.append({
                "quelle": datei,
                "name": os.path.basename(datei),
                "ziel": pos == 0,
                "sha256": info.get("sha256", ""),
                "groesse": info.get("groesse"),
            })
        uebernehmen(werte["produkt_id"], eintraege, werte)
        return 0
    except MsuError as exc:
        sys.stderr.write("FEHLER:\n" + str(exc) + "\n")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
