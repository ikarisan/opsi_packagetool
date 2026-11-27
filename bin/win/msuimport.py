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
import tempfile
import subprocess
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.path.join(ROOT, "bin", "win") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "bin", "win"))

import ofwhttp  # noqa: E402
import review  # noqa: E402


class MsuError(Exception):
    """Bedienfehler - soll nicht wie ein Absturz aussehen."""


# Der Titel eines Kumulativupdates endet auf "(KB<nummer>) (<build>.<rev>)".
# Die Buildnummer ist fuenfstellig (26100, 26200, ...), die Revision
# beliebig lang - dieselbe Skala, die LCUVer auf dem Client liefert.
BUILD_PATTERN = re.compile(r"\((\d{5}\.\d+)\)")
BUILD_FORM = re.compile(r"^\d{5}\.\d+$")
DATE_FORM = re.compile(r"^\d{4}\.\d{2}\.\d{2}$")
KB_IN_NAMES = re.compile(r"kb(\d{6,8})", re.IGNORECASE)
CBS_PACKAGE_NAME_FORM = re.compile(
    r"[A-Za-z0-9._-]+~[0-9A-Fa-f]{16}~[A-Za-z0-9_-]+~[A-Za-z0-9-]*~"
    r"\d+(?:\.\d+)+")


# ---------------------------------------------------------------------
# manifest.json - ausschliesslich lesend
# ---------------------------------------------------------------------

def manifest_path(argument=""):
    """Pfad zur manifest.json: Argument schlaegt Konfiguration."""
    if argument:
        return argument
    try:
        cfg = ofwhttp.load_config()
    except Exception:  # noqa: BLE001 - ohne Manifest geht es auch
        return ""
    return (cfg.get("updates", {}) or {}).get("manifest", "")


def read_manifest(path):
    if not path or not os.path.isfile(path):
        return []
    try:
        # utf-8-sig: PowerShell schreibt je nach Version eine BOM.
        with io.open(path, encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (ValueError, OSError) as exc:
        raise MsuError("Die manifest.json ist nicht lesbar: " + str(exc))
    if not isinstance(data, list):
        raise MsuError(
            "Die manifest.json enthaelt keine Liste von Updates, sondern "
            + type(data).__name__ + ". Passt die Version des Ladewerkzeugs?"
        )
    return data


def build_from_title(title):
    """
    Ziel-Buildnummer aus dem Titel, oder "" wenn sie nicht eindeutig ist.

    Bewusst kein Raten: nennt der Titel mehrere Builds (das kommt bei
    Updates fuer mehrere Windows-Ausgaben vor), wird nichts geliefert
    und der Mensch entscheidet.
    """
    once = sorted(set(BUILD_PATTERN.findall(str(title or ""))))
    return once[0] if len(once) == 1 else ""


def date_as_version(raw):
    """Erscheinungsdatum JJJJ-MM-TT als Produktversion JJJJ.MM.TT."""
    match = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(raw or "").strip())
    return ".".join(match.groups()) if match else ""


def manifest_index(path):
    """
    Dateiname (klein geschrieben) -> was das Manifest darueber weiss.
    Damit laesst sich eine ausgewaehlte Datei wiedererkennen, egal wie
    sie in den Auswahldialog gekommen ist.
    """
    index = {}
    for entry in read_manifest(path):
        if not isinstance(entry, dict):
            continue
        opsi = entry.get("opsi") or {}
        shared = {
            "title": str(entry.get("title", "")),
            # Das Manifest schreibt fuer Eintraege ohne KB-Nummer JSON-null;
            # ohne das "or" stuende hier die Zeichenkette "None".
            "kb": str(entry.get("kb") or ""),
            "version": date_as_version(entry.get("releaseDate")),
            "build": build_from_title(entry.get("title")),
            "name": str(opsi.get("name", "")) or str(entry.get("category", "")),
            "description": str(opsi.get("description", "")),
            "product_id": str(opsi.get("productId", "")),
            "folder": os.path.join(os.path.dirname(path),
                                   str(entry.get("folder", ""))),
        }
        for file in entry.get("files") or []:
            name = str(file.get("Name", ""))
            if not name:
                continue
            entry_copy = dict(shared)
            entry_copy["sha256"] = str(file.get("Sha256", "")).upper()
            entry_copy["size"] = file.get("SizeBytes")
            index[name.lower()] = entry_copy
    return index


def kb_from_file_name(name):
    match = KB_IN_NAMES.search(os.path.basename(name))
    return ("KB" + match.group(1)) if match else ""


def package_name_from_xml(xml_data):
    """CBS-Paketidentitaet aus dem Update-XML eines MSU-Containers."""
    try:
        root = ET.fromstring(xml_data)
    except (ET.ParseError, TypeError, ValueError):
        return ""

    identities = []
    for package in root.iter():
        if package.tag.rsplit("}", 1)[-1].lower() != "package":
            continue
        children = list(package)
        identity = next((child for child in children
                         if child.tag.rsplit("}", 1)[-1].lower()
                         == "assemblyidentity"), None)
        source = next((child for child in children
                       if child.tag.rsplit("}", 1)[-1].lower() == "source"), None)
        location = str(source.get("location", "")) if source is not None else ""
        if identity is None or not location.lower().endswith(".cab"):
            continue
        attributes = {key.lower(): str(value).strip()
                      for key, value in identity.attrib.items()}
        name = attributes.get("name", "")
        version = attributes.get("version", "")
        token = attributes.get("publickeytoken", "")
        architecture = attributes.get("processorarchitecture", "")
        language = attributes.get("language", "")
        if not (name and version and token and architecture):
            continue
        if not re.fullmatch(r"[0-9A-Fa-f]{16}", token):
            continue
        if not re.fullmatch(r"\d+(?:\.\d+)+", version):
            continue
        if language.lower() == "neutral":
            language = ""
        package_name = "~".join((name, token.lower(), architecture.lower(),
                                 language.lower(), version))
        if CBS_PACKAGE_NAME_FORM.fullmatch(package_name):
            identities.append(package_name)
    return identities[0] if len(identities) == 1 else ""


# So beginnt eine MSU im WIM-Format (Windows 11 24H2, Kumulativupdates).
# expand.exe findet darin keine XML-Metadaten - gemessen an KB5043080 und
# KB5132061; der Aufruf waere nur Wartezeit.
WIM_MAGIC = b"MSWIM"

# Je Datei einmal lesen: (Pfad, Groesse, Aenderungszeit) -> Ergebnis, auch das
# leere. Ein Fehlschlag (Zeitueberschreitung, expand.exe) steht nicht darin.
_IDENTITIES = {}


def is_wim(path):
    """
    Ob eine .msu im WIM-Format vorliegt statt als Cabinet.

    @param path die Datei
    @return True oder False; False auch, wenn sie nicht lesbar ist
    """
    try:
        with open(path, "rb") as handle:
            return handle.read(len(WIM_MAGIC)) == WIM_MAGIC
    except OSError:
        return False


def _identity_key(path):
    """Woran eine Datei im Speicher wiedererkannt wird; None ohne Datei."""
    try:
        info = os.stat(path)
    except OSError:
        return None
    return (os.path.normcase(os.path.abspath(path)), info.st_size, info.st_mtime_ns)


def cached_package_name(path):
    """
    Die schon gelesene Paketidentitaet einer Datei.

    @return Text, "" fuer "keine vorhanden", None fuer "noch nicht gelesen"
    """
    key = _identity_key(path)
    return _IDENTITIES.get(key) if key else None


def _expand_package_name(path):
    """
    Liest nur das XML-Mitglied des MSU-Containers, nicht dessen Payload.

    @return Identitaet, "" wenn die Datei keine eindeutige nennt, None wenn
            sich das nicht feststellen liess
    """
    try:
        with tempfile.TemporaryDirectory(prefix=".ofw-msu-meta-") as folder:
            result = subprocess.run(
                ["expand.exe", "-F:*.xml", os.path.abspath(path), folder],
                capture_output=True, timeout=30, check=False)
            if result.returncode != 0:
                return None
            xml_files = [os.path.join(folder, name) for name in os.listdir(folder)
                         if name.lower().endswith(".xml")
                         and os.path.isfile(os.path.join(folder, name))]
            if len(xml_files) != 1:
                return ""
            with open(xml_files[0], "rb") as handle:
                return package_name_from_xml(handle.read())
    except (OSError, subprocess.SubprocessError):
        return None


def read_package_name(path):
    """
    Die CBS-Paketidentitaet einer .msu. Kann Sekunden dauern (hoechstens 30) -
    in der Oberflaeche deshalb nur im Hintergrund aufrufen.

    @param path die Datei
    @return Identitaet, "" wenn sie keine hat, None wenn das Lesen scheiterte
    """
    key = _identity_key(path)
    if key in _IDENTITIES:
        return _IDENTITIES[key]
    found = "" if is_wim(path) else _expand_package_name(path)
    if key and found is not None:
        _IDENTITIES[key] = found
    return found


def package_name_from_msu(path):
    """Wie read_package_name(), aber "" auch bei einem Fehlschlag."""
    return read_package_name(path) or ""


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

def read_version_json(folder, file_name):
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
    path = os.path.join(folder, "version.json")
    if not os.path.isfile(path):
        return {}
    try:
        with io.open(path, encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (ValueError, OSError):
        return {}
    if not isinstance(data, dict):
        return {}

    records = [entry for entry in data.get("files") or [] if isinstance(entry, dict)]
    record = next((entry for entry in records
                   if str(entry.get("name", "")).lower() == file_name.lower()), None)
    if records and record is None:
        return {}
    if record is not None:
        is_target = record.get("target")
        if is_target is None:
            is_target = not any(entry.get("target") for entry in records) and (
                len(records) == 1 or data.get("kb") == kb_from_file_name(file_name))
        data = dict(data) if is_target else {}
        metadata = record.get("metadata")
        if metadata is None:
            metadata = {}
        if not isinstance(metadata, dict):
            raise MsuError("Ungueltige Dateimetadaten fuer " + file_name + " in " + path)
        data.update(metadata)
    info = json_metadata(data)
    info.update({
        "sha256": str((record or {}).get("sha256") or "").upper(),
        "size": (record or {}).get("size"),
        "signature": str((record or {}).get("signature") or ""),
        "origin": "version.json",
    })
    return info


def json_metadata(data):
    if not isinstance(data, dict):
        raise MsuError("Dateimetadaten muessen ein JSON-Objekt sein.")
    return {
        "kb": str(data.get("kb") or ""),
        "version": date_as_version(data.get("releaseDate")),
        "build": str(data.get("targetBuild") or ""),
        "name": str(data.get("name") or ""),
        "description": str(data.get("description") or ""),
        "product_id": str(data.get("productId") or ""),
        "package_name": str(data.get("packageName") or data.get("package_name") or ""),
    }


def read_readme(folder, file_name):
    """
    readme.md neben der .msu auswerten. Bewusst nachsichtig: was sich
    nicht finden laesst, bleibt leer und wird spaeter von Hand ergaenzt.
    Keine Zeile darin ist ein Abbruchgrund.
    """
    path = os.path.join(folder, "readme.md")
    if not os.path.isfile(path):
        return {}
    try:
        with io.open(path, encoding="utf-8-sig") as handle:
            text = handle.read()
    except OSError:
        return {}

    lines = text.split("\n")
    info = {"kb": "", "version": "", "build": "", "name": "",
            "description": "", "product_id": "", "sha256": "",
            "size": None, "signature": "", "origin": "readme.md"}

    # Ueberschrift: "# 2026-06 Cumulative Update ... (KB5094126) (26200.8655)"
    for line in lines:
        if line.startswith("# "):
            info["build"] = build_from_title(line)
            match = re.search(r"\((KB\d{6,8})\)", line, re.IGNORECASE)
            if match:
                info["kb"] = match.group(1).upper()
            break

    # Feldtabelle "| Feld | Wert |"
    fields = {}
    for line in lines:
        columns = [s.strip() for s in line.strip().strip("|").split("|")]
        if len(columns) == 2 and columns[0] and not columns[0].startswith("-"):
            fields.setdefault(columns[0], columns[1])
    info["version"] = date_as_version(fields.get("Erscheinungsdatum", ""))
    info["name"] = fields.get("Kategorie", "")
    if not info["kb"]:
        info["kb"] = fields.get("KB", "")

    # Dateitabelle "| Datei | Groesse | SHA256 | Signatur |"
    rows = []
    for line in lines:
        columns = [s.strip() for s in line.strip().strip("|").split("|")]
        if len(columns) < 4 or not columns[0].lower().endswith(".msu"):
            continue
        rows.append(columns)
    for columns in rows:
        if columns[0].lower() != file_name.lower():
            continue
        try:
            info["size"] = int(columns[1].replace(".", "").replace(" ", ""))
        except ValueError:
            pass
        info["sha256"] = columns[2].strip("` ").upper()
        info["signature"] = columns[3]
        break
    else:
        if rows:
            return {}

    # Changelog: der Absatz unter der letzten Ueberschrift.
    paragraph = []
    collect = False
    for line in lines:
        if line.startswith("## "):
            collect = "Beschreibung" in line or "Changelog" in line
            continue
        if not collect:
            continue
        if line.startswith("---") or line.startswith(">"):
            break
        if line.strip():
            paragraph.append(line.strip())
    info["description"] = " ".join(paragraph)
    file_kb = kb_from_file_name(file_name)
    if len(rows) > 1 and file_kb and info["kb"] != file_kb:
        info = {key: info[key] for key in ("sha256", "size", "signature", "origin")}
        info["kb"] = file_kb
    return info


def write_version_json(product_dir, values, entries):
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
    target_entry = next((entry for entry in entries if entry.get("target")), {})
    target = target_entry.get("name", "")
    errors = target_errors(values, target, target_entry.get("info") or {})
    if errors:
        raise MsuError("\n".join(errors))
    kb = kb_from_file_name(target) or values.get("kb", "")
    path = os.path.join(product_dir, "version.json")
    before = {}
    if os.path.isfile(path):
        try:
            with io.open(path, encoding="utf-8-sig") as handle:
                old = json.load(handle)
            for file in (old.get("files") or []):
                if isinstance(file, dict) and file.get("name"):
                    before[str(file["name"]).lower()] = file
        except (ValueError, OSError):
            pass

    files = []
    for entry in entries:
        old = before.get(entry["name"].lower(), {})
        record = {"name": entry["name"], "target": bool(entry.get("target"))}
        for field, source in (("sha256", "sha256"), ("size", "size"),
                             ("signature", "signature")):
            value = entry.get(source) or old.get(field)
            if value not in ("", None):
                record[field] = value
        metadata = entry.get("info") or {}
        if entry.get("target"):
            metadata = dict(values, kb=kb)
        if metadata:
            record["metadata"] = {
                "kb": metadata.get("kb", ""),
                "releaseDate": metadata.get("version", "").replace(".", "-"),
                "targetBuild": metadata.get("build", ""),
                "name": metadata.get("name", ""),
                "description": metadata.get("description", ""),
                "packageName": metadata.get("package_name", ""),
            }
        elif old.get("metadata"):
            record["metadata"] = old["metadata"]
        files.append(record)

    # Die KB-Nummer steht im Dateinamen der Zieldatei. Sie von dort zu
    # nehmen ist kein Raten - sie IST die Kennung des Updates. Damit
    # bleibt das Feld auch dann gefuellt, wenn die Datei laengst im
    # Produkt liegt und keine Begleitdatei mehr daneben steht.
    content = {
        "kb": kb,
        "releaseDate": str(values.get("version", "")).replace(".", "-"),
        "targetBuild": values.get("build", ""),
        "name": values.get("name", ""),
        "description": values.get("description", ""),
        "productId": values.get("product_id", ""),
        "packageName": values.get("package_name", ""),
        "files": files,
    }
    with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(content, indent=2, ensure_ascii=False) + "\n")
    return path


def known_product(product_id, root=None):
    """
    Was ein bereits angelegtes Produkt ueber sich weiss.

    Erste Quelle ist die product.toml - sie ist das, was tatsaechlich
    gebaut wird, und damit die Wahrheit. Die version.json daneben
    ergaenzt nur, was dort keinen Platz hat: Pruefsummen, Groessen,
    Signaturstatus.
    """
    root = root or ROOT
    product_dir = os.path.join(root, "products", product_id)
    info = {"version": "", "build": "", "name": "", "description": "",
            "kb": "", "package_name": "", "files": {}}

    toml_path = os.path.join(product_dir, "product.toml")
    if os.path.isfile(toml_path):
        try:
            import tomllib
            with open(toml_path, "rb") as handle:
                cfg = tomllib.load(handle)
            info["version"] = str(cfg.get("source", {}).get("version", ""))
            info["build"] = str(cfg.get("detect", {}).get("targetBuild", ""))
            info["kb"] = str(cfg.get("detect", {}).get("kb", ""))
            info["package_name"] = str(cfg.get("detect", {}).get("packageName", ""))
            info["name"] = str(cfg.get("product", {}).get("name", ""))
            info["description"] = str(cfg.get("product", {}).get("description", ""))
        except Exception:  # noqa: BLE001 - eine kaputte Datei blockiert hier nichts
            pass

    json_path = os.path.join(product_dir, "version.json")
    if os.path.isfile(json_path):
        try:
            with io.open(json_path, encoding="utf-8-sig") as handle:
                data = json.load(handle)
            if not info["kb"]:
                info["kb"] = str(data.get("kb") or "")
            if not info["version"]:
                info["version"] = date_as_version(data.get("releaseDate"))
            if not info["build"]:
                info["build"] = str(data.get("targetBuild") or "")
            if not info["package_name"]:
                info["package_name"] = str(data.get("packageName") or "")
            if not info["description"]:
                info["description"] = str(data.get("description") or "")
            for file in data.get("files") or []:
                if isinstance(file, dict) and file.get("name"):
                    info["files"][str(file["name"]).lower()] = file
        except (ValueError, OSError):
            pass
    return info


def product_file_info(known, name, target):
    record = known["files"].get(name.lower(), {})
    metadata = record.get("metadata")
    info = json_metadata({} if metadata is None else metadata)
    if name == target:
        info.update({key: known.get(key, "")
                     for key in ("version", "build", "kb", "name", "description",
                                 "package_name")})
    info["kb"] = kb_from_file_name(name) or info.get("kb", "")
    info["origin"] = "produkt"
    return info


def choose_target(files, current, added):
    candidates = list(dict.fromkeys(([current] if current in files else []) + added))
    if current not in files:
        candidates = list(files)
    if len(candidates) == 1:
        return candidates[0]
    builds = {}
    for name in candidates:
        build = str(files[name].get("info", {}).get("build", ""))
        if not BUILD_FORM.fullmatch(build):
            return ""
        builds[name] = tuple(int(part) for part in build.split("."))
    if not builds or len({build[0] for build in builds.values()}) != 1:
        return ""
    highest = max(builds.values())
    winners = [name for name, build in builds.items() if build == highest]
    return winners[0] if len(winners) == 1 else ""


def companion_info(path):
    """
    Was neben einer .msu ueber sie bekannt ist, in der Reihenfolge des
    Vertrauens: version.json vor readme.md. Leere Felder der ersten
    Quelle werden aus der zweiten gefuellt.
    """
    folder = os.path.dirname(os.path.abspath(path))
    name = os.path.basename(path)
    top = read_version_json(folder, name)
    bottom = read_readme(folder, name)
    if not top:
        return bottom
    if not bottom:
        return top
    merged = dict(bottom)
    for field, value in top.items():
        if value not in ("", None):
            merged[field] = value
    merged["origin"] = "version.json"
    return merged


# ---------------------------------------------------------------------
# Vorschlag und Pruefung
# ---------------------------------------------------------------------

def knowledge_about(path, index, identity=True):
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
    info = dict(companion_info(path))
    central = index.get(os.path.basename(path).lower(), {})
    if central:
        for field, value in central.items():
            if not info.get(field) and value not in ("", None):
                info[field] = value
        # Zwei Ausnahmen von "Begleitdatei gewinnt". Sie betreffen
        # ausdruecklich NICHT die Identitaet der Datei (Pruefsumme,
        # Groesse, Signatur) - dort bleibt es dabei -, sondern nur die
        # beiden gepflegten Bezeichner. Die readme.md kennt statt eines
        # Produktnamens nur ihre Kategorie ("Kumulatives Update 25H2
        # (LCU+SSU)"); das Manifest hat den Namen, den jemand vergeben
        # hat, und eine Produkt-ID.
        for field in ("name", "product_id"):
            if central.get(field):
                info[field] = central[field]
        if not info.get("origin"):
            info["origin"] = "manifest.json"
    if not info.get("kb"):
        info["kb"] = kb_from_file_name(path)
    # identity=False: ohne expand.exe - fuer Checkpoints, deren Identitaet
    # niemand braucht, und fuer das Fenster, das im Hintergrund liest.
    package_name = package_name_from_msu(path) if identity else ""
    if package_name:
        info["package_name"] = package_name
    return info


def metadata_errors(target, info):
    expected = kb_from_file_name(target)
    kb = str(info.get("kb", "")).strip().upper()
    if expected and kb and expected != kb:
        return ["Die Begleitdaten von " + target + " nennen " + kb
                + ", der Dateiname aber " + expected + "."]
    return []


def target_errors(values, target, info):
    errors = metadata_errors(target, info)
    expected = kb_from_file_name(target) or str(info.get("kb", "")).strip().upper()
    kb = str(values.get("kb", "")).strip().upper()
    if expected and kb and kb != expected:
        errors.append("Die KB-Nummer " + kb + " passt nicht zur Zieldatei "
                      + target + " (" + expected + ").")
    for field, label in (("version", "Erscheinungsdatum"), ("build", "Ziel-Buildnummer"),
                         ("description", "Beschreibung"),
                         ("package_name", "CBS-Paketidentitaet")):
        expected_value = str(info.get(field, "")).strip()
        actual = str(values.get(field, "")).strip()
        if expected_value and actual != expected_value:
            errors.append(label + " passt nicht zur Zieldatei " + target
                          + ": erwartet " + expected_value + ", eingetragen "
                          + (actual or "(leer)") + ".")
    return errors


def suggestion(files, index):
    """
    Fuellt aus, was sich ohne Raten ausfuellen laesst.

    files: Zieldatei zuerst, danach Checkpoints. Rueckgabe enthaelt zusaetzlich
    "sources": je Feld, woher der Wert stammt - damit die Oberflaeche
    anzeigen kann, was gesichert ist und was jemand eingetippt hat.
    """
    info = knowledge_about(files[0], index) if files else {}
    values = {field: info.get(field, "") for field in
              ("version", "build", "kb", "name", "product_id", "description",
               "package_name")}
    values["sources"] = {field: info.get("origin", "") for field, value in values.items()
                         if value}
    return values


def check(values, files, target, target_build="", target_info=None):
    """
    Liste von Klartextfehlern; leer bedeutet: kann uebernommen werden.

    target_build ist die Buildnummer, welche die Begleitdatei der als Ziel
    markierten Datei nennt - falls es eine gibt. Weicht sie von der
    eingetragenen ab, beschreiben Formular und Datei verschiedene
    Updates. Das faellt sonst nirgends auf: gebaut wuerde die eine
    Datei, nachgewiesen die Buildnummer der anderen, und jeder Client
    meldete nach dem Neustart einen Fehlschlag.
    """
    error = []
    if not files:
        error.append("Es ist keine Datei ausgewaehlt.")
    if target and target not in [os.path.basename(d) for d in files]:
        error.append("Die als Ziel markierte Datei ist nicht in der Liste.")
    if not target and files:
        error.append("Es ist keine Datei als Ziel markiert.")

    version = str(values.get("version", "")).strip()
    if not version:
        error.append("Es fehlt die Version (Erscheinungsdatum des Updates).")
    elif not DATE_FORM.match(version):
        error.append(
            "Die Version '" + version + "' hat nicht die Form JJJJ.MM.TT, "
            "z. B. 2026.06.09. Das Erscheinungsdatum ist das, was opsi "
            "zwischen zwei Ausgaben vergleicht."
        )

    build = str(values.get("build", "")).strip()
    kb = str(values.get("kb", "")).strip().upper()
    package_name = str(values.get("package_name", "")).strip()
    if not build and not kb and not package_name:
        # Ohne eines von beiden kann der Client weder entscheiden noch
        # nachweisen. Welches von beiden, haengt an der Art des Updates:
        # nur ein Kumulativupdate aendert die Windows-Buildnummer.
        error.append(
            "Es fehlt die Angabe, woran der Client erkennt, ob das Update "
            "schon drauf ist. Bei einem Kumulativupdate ist das die "
            "Ziel-Buildnummer aus dem Titel, z. B. '(26200.9168)'. Ein "
            ".NET-Rollup oder ein Servicing-Stack-Update aendert die "
            "Buildnummer nicht - dafuer die CBS-Paketidentitaet oder KB-Nummer "
            "eintragen."
        )
    elif build and not BUILD_FORM.match(build):
        note = ""
        if build.startswith("10.0."):
            note = (" Die Angabe aus der Registry ('10.0.26200.8655') muss "
                       "ohne das fuehrende '10.0.' eingetragen werden.")
        error.append(
            "Die Ziel-Buildnummer '" + build + "' hat nicht die Form "
            "<Build>.<Revision>, z. B. 26200.8655." + note
        )

    info = dict(target_info or {})
    if target_build:
        info["build"] = target_build
    error.extend(target_errors(values, target, info))

    pid = str(values.get("product_id", "")).strip()
    if not pid:
        error.append("Es fehlt der Produktname (Verzeichnis unter products/).")
    elif not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", pid):
        error.append(
            "Der Produktname '" + pid + "' ist als opsi-Produkt-ID nicht "
            "zulaessig: erlaubt sind Kleinbuchstaben, Ziffern, Punkt, "
            "Bindestrich und Unterstrich."
        )
    return error


# ---------------------------------------------------------------------
# Uebernehmen
# ---------------------------------------------------------------------

def sha256(path, progress=None):
    h = hashlib.sha256()
    read = 0
    with open(path, "rb") as handle:
        while True:
            block = handle.read(8 << 20)
            if not block:
                break
            h.update(block)
            read += len(block)
            if progress:
                progress(read)
    return h.hexdigest().upper()


def check_size(source, should_size):
    """
    Die angekuendigte Groesse gegen die tatsaechliche.

    Der Sinn ist die Reihenfolge: das kostet einen Systemaufruf und
    faellt sofort, waehrend die Pruefsumme erst nach dem Kopieren von
    mehreren Gigabyte anschlaegt. Ein abgebrochener Download faellt so
    in einer Sekunde auf statt in fuenf Minuten.
    """
    if not should_size:
        return
    is_it = os.path.getsize(source)
    if int(should_size) == is_it:
        return
    raise MsuError(
        os.path.basename(source) + " ist " + str(is_it) + " Byte gross, "
        "angekuendigt waren " + str(should_size) + ".\n"
        "Die Datei ist unvollstaendig oder es ist eine andere als die, "
        "welche die Begleitdatei beschreibt.\nSie wird nicht uebernommen."
    )


def check_checksum(source, should_hash):
    """Vergleicht eine Quelldatei mit ihrer bekannten SHA256-Pruefsumme."""
    if not should_hash:
        return
    is_it = sha256(source)
    if is_it == str(should_hash).upper():
        return
    raise MsuError(
        "Die Pruefsumme von " + os.path.basename(source) + " stimmt nicht "
        "mit dem Manifest ueberein.\n"
        "  erwartet: " + str(should_hash).upper() + "\n"
        "  erhalten: " + is_it + "\n"
        "Die Quelldatei ist beschaedigt oder passt nicht zu ihrer "
        "Begleitdatei. Sie wird nicht uebernommen."
    )


def copy(source, target, should_hash, log):
    size = os.path.getsize(source)
    log("  Kopiere {0} ({1:.2f} GB) ...".format(
        os.path.basename(target), size / 1073741824.0))
    with tempfile.TemporaryDirectory(prefix=".ofw-copy-", dir=os.path.dirname(target)) as folder:
        staged = os.path.join(folder, "copy.msu")
        shutil.copyfile(source, staged)
        copied = os.path.getsize(staged)
        if copied != size:
            raise MsuError(
                "Die Kopie von " + os.path.basename(source) + " ist unvollstaendig: "
                "{0} statt {1} Byte.".format(copied, size))
        if should_hash:
            log("    Pruefe SHA256 ...")
            check_checksum(staged, should_hash)
            log("    SHA256 stimmt.")
        else:
            log("    Kein SHA256 bekannt - die Kopie bleibt ungeprueft.")
        os.replace(staged, target)


TEMPLATE = '''\
# =====================================================================
# {title}
# ---------------------------------------------------------------------
# Angelegt von bin/win/msuimport.py. Beim naechsten Update erneut
# uebernehmen: dann werden installer, version und Erkennung
# ausgetauscht, alles andere bleibt so, wie du es eingestellt hast.
#
# Warum dieses Paket anders funktioniert als die uebrigen:
# docs/windows-updates.md
# =====================================================================

[product]
id              = {pid}
name            = {name}
description     = {description}
advice          = """Spielt das Update offline per DISM ein.
Es wirkt erst nach einem Neustart - bis dahin ist der Client NICHT gepatcht.
Nach dem Neustart laeuft dieses Paket noch einmal und prueft den Zielstand nach."""
priority        = 0
licenseRequired = false
min_os_build    = {min_build}

[package]
version = 1

[source]
type      = "msu"
installer = {installer}
# Erscheinungsdatum des Updates. Das ist es, was opsi zwischen zwei
# Ausgaben vergleicht - die Datei selbst traegt keine Version.
version   = {version}

[detect]
{detection}

[install]
exitCodesOk       = [0]
# Nichts hindert ein Betriebssystem-Update am Einspielen.
blockingProcesses = []
# Diese Programme verhindern NICHT die Installation, sondern nur den
# automatischen Neustart danach.
rebootBlockingProcesses = ["OUTLOOK", "WINWORD", "EXCEL"]
# Datei plus Arbeitsraum fuer den Komponentenspeicher von Windows.
minSpaceMB        = {space}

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


def refresh_toml(path, values, log):
    """
    Setzt in einer vorhandenen product.toml genau die Werte, die sich von
    Update zu Update aendern. Prozessliste, Platzbedarf und Properties
    hat jemand bewusst eingestellt und bleiben unberuehrt.
    """
    package_name = str(values.get("package_name", "")).strip()
    build = str(values.get("build", "")).strip()
    detection_mode = "package" if package_name and not build else ""
    to_set = {
        ("source", "installer"): "files/" + values["file"],
        ("source", "version"): values["version"],
        ("detect", "targetBuild"): build,
        ("detect", "kb"): "" if build or package_name else values.get("kb", ""),
        ("detect", "packageName"): package_name if not build else "",
        ("detect", "mode"): detection_mode,
    }
    for (section, key), value in to_set.items():
        kind = "text" if value else "ganzzahl"
        review.set_value(path, section, key, value, kind)
    log("  product.toml aktualisiert und geprueft.")


def apply(product_id, entries, values, log=print):
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", product_id):
        raise MsuError("Ungueltige Produkt-ID: " + product_id)
    if sum(bool(entry.get("target")) for entry in entries) != 1:
        raise MsuError("Genau eine Datei muss als Ziel markiert sein.")
    target = next(entry for entry in entries if entry.get("target"))
    values = dict(values)
    values["kb"] = str(values.get("kb") or kb_from_file_name(target["name"])
                       or (target.get("info") or {}).get("kb") or "").strip().upper()
    values["package_name"] = str(
        values.get("package_name") or (target.get("info") or {}).get("package_name")
        or "").strip()
    if (not str(values.get("build", "")).strip() and not values["kb"]
            and not values["package_name"]):
        raise MsuError(
            "Es fehlt die Ziel-Buildnummer, CBS-Paketidentitaet oder KB-Nummer "
            "der Zieldatei.")
    for entry in entries:
        name = entry["name"]
        if not name.lower().endswith(".msu") or "/" in name or "\\" in name:
            raise MsuError("Ungueltiger MSU-Dateiname: " + name)
        errors = metadata_errors(name, entry.get("info") or {})
        if entry.get("target"):
            errors.extend(target_errors(values, name, entry.get("info") or {}))
        if errors:
            raise MsuError("\n".join(dict.fromkeys(errors)))
    parent = os.path.join(ROOT, "products")
    os.makedirs(parent, exist_ok=True)
    product_dir = os.path.join(parent, product_id)
    prepared = [dict(entry) for entry in entries]

    def clone(source, target):
        # Grosse unveraenderte Installer nicht noch einmal kopieren. copy()
        # ersetzt Dateien atomar und schreibt nie in diese gemeinsamen Inodes.
        if os.path.relpath(source, product_dir).split(os.sep)[0] == "files":
            try:
                os.link(source, target)
                return target
            except OSError as exc:
                log("  Hardlink nicht moeglich; kopiere Datei: " + str(exc))
        return shutil.copy2(source, target)

    with tempfile.TemporaryDirectory(prefix=".ofw-msu-", dir=parent) as folder:
        staged = os.path.join(folder, "new")
        had_previous = os.path.exists(product_dir)
        if had_previous:
            shutil.copytree(product_dir, staged, copy_function=clone)
        else:
            os.makedirs(staged)
        for entry in prepared:
            source = entry.get("source")
            if source and os.path.normcase(os.path.abspath(source)) == os.path.normcase(
                    os.path.join(product_dir, "files", entry["name"])):
                check_size(source, entry.get("size"))
                check_checksum(source, entry.get("sha256"))
                entry["source"] = ""
        _apply(product_id, prepared, values, log, staged)
        try:
            with open(os.path.join(staged, "product.toml"), "rb") as handle:
                review.tomllib.load(handle)
        except review.tomllib.TOMLDecodeError as exc:
            raise MsuError("product.toml wurde nicht uebernommen: " + str(exc)) from exc
        backup = folder + ".previous"
        if had_previous:
            os.replace(product_dir, backup)
        try:
            os.replace(staged, product_dir)
        except OSError:
            if had_previous:
                try:
                    os.replace(backup, product_dir)
                except OSError as exc:
                    raise MsuError(
                        "Produkt konnte nicht wiederhergestellt werden. "
                        "Der bisherige Stand bleibt erhalten unter: " + backup) from exc
            raise
        if had_previous:
            shutil.rmtree(backup)
    for original, updated in zip(entries, prepared):
        original.update({key: value for key, value in updated.items() if key != "source"})
    log("Uebernommen: " + product_id + "  Version " + values["version"])
    log("Naechste Schritte: Analysieren, Hochladen, Paket bauen.")
    return product_id


def _apply(product_id, entries, values, log, product_dir):
    """
    Bringt products/<id>/files/ auf genau den Stand, den "entries"
    beschreibt, und schreibt product.toml.

    entries: Liste von {"source": pfad oder "", "name": zieldateiname,
                        "target": bool, "sha256": str, "size": int oder None}
    Ein leeres "source" heisst: die Datei liegt bereits am Platz.

    Dass die Liste den Zielzustand beschreibt und nicht nur Zugaenge,
    ist wichtig: eine uebriggebliebene .msu vom Vormonat wuerde DISM als
    Checkpoint-Kandidaten heranziehen.
    """
    files_dir = os.path.join(product_dir, "files")
    toml_path = os.path.join(product_dir, "product.toml")
    new = not os.path.isfile(toml_path)
    os.makedirs(files_dir, exist_ok=True)

    # Erst alle Quellen pruefen, dann alte Dateien anfassen. Sonst waere
    # bereits ein funktionierendes Update geloescht, wenn sich die neue
    # Datei als unbrauchbar herausstellt.
    for entry in entries:
        if entry.get("source"):
            check_size(entry["source"], entry.get("size"))
            check_checksum(entry["source"], entry.get("sha256"))

    wanted = {e["name"] for e in entries}
    for name in sorted(os.listdir(files_dir)):
        full = os.path.join(files_dir, name)
        if os.path.isfile(full) and name not in wanted:
            os.remove(full)
            log("  entfernt: " + name + " (nicht mehr Teil des Pakets)")

    for entry in entries:
        target_path = os.path.join(files_dir, entry["name"])
        source = entry.get("source") or ""
        if not source:
            continue
        if os.path.abspath(source) == os.path.abspath(target_path):
            continue
        copy(source, target_path, entry.get("sha256"), log)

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
    for entry in entries:
        target_path = os.path.join(files_dir, entry["name"])
        if not os.path.isfile(target_path):
            continue
        if not entry.get("size"):
            entry["size"] = os.path.getsize(target_path)
        if not entry.get("sha256"):
            log("  Berechne SHA256 von " + entry["name"] + " ({0:.2f} GB) - "
                "das dauert einen Moment ...".format(
                    entry["size"] / 1073741824.0))
            entry["sha256"] = sha256(target_path)
            log("    " + entry["sha256"])

    target_file = ""
    for entry in entries:
        if entry.get("target"):
            target_file = entry["name"]
    if not target_file:
        raise MsuError("Keine der Dateien ist als Ziel markiert.")

    size = 0
    for name in os.listdir(files_dir):
        full = os.path.join(files_dir, name)
        if os.path.isfile(full):
            size += os.path.getsize(full)

    build = str(values.get("build", "")).strip()
    kb = str(values.get("kb", "")).strip().upper()
    package_name = str(values.get("package_name", "")).strip()

    # Der Erkennungsweg. Ein Kumulativupdate hinterlaesst eine neue
    # Windows-Buildnummer und wird daran erkannt. Jede andere .msu -
    # .NET-Rollup, Servicing-Stack-Update, Defender-Plattform - aendert
    # sie nicht; dort wird gefragt, ob DISM dieses Paket als installiert
    # fuehrt. Beides zugleich waere widerspruechlich, deshalb steht
    # immer genau eines in der Datei.
    if build:
        detection = (
            "# Buildnummer, die das Update hinterlaesst. Der Client "
            "vergleicht sie\n"
            "# vorher (ist das Update noetig?) und nachher (ist es "
            "angekommen?).\n"
            "targetBuild = " + review.toml_value("text", build)
        )
    elif package_name:
        detection = (
            "# Dieses Update aendert die Windows-Buildnummer nicht. Erkannt "
            "wird es\n"
            "# an der CBS-Paketidentitaet, die DISM nach der Installation "
            "meldet.\n"
            "mode = \"package\"\n"
            "packageName = " + review.toml_value("text", package_name)
        )
    else:
        detection = (
            "# Dieses Update aendert die Windows-Buildnummer nicht. Erkannt "
            "wird es\n"
            "# daran, ob DISM das Paket mit dieser KB-Nummer als installiert "
            "fuehrt.\n"
            "kb = " + review.toml_value("text", kb)
        )

    template_values = {
        "pid": product_id,
        "name": values.get("name") or product_id,
        "description": str(values.get("description", "")),
        "file": target_file,
        "version": values["version"],
        "build": build,
        "kb": kb,
        "package_name": package_name,
        "detection": detection,
        # Die Zahl vor dem Punkt ist die Kennung der Windows-Ausgabe
        # (26200 = 25H2). Aelteres darf das Update nicht bekommen. Ohne
        # Zielbuild gibt es diese Schranke nicht - ein .NET-Rollup
        # bringt seine Anforderungen selbst mit.
        "min_build": build.split(".")[0] if build else "",
        "space": max(20000, int(size // 1048576) * 3),
    }

    if new:
        encoded = dict(template_values)
        encoded["title"] = review.toml_value("text", template_values["name"])[1:-1]
        encoded["installer"] = review.toml_value("text", "files/" + target_file)
        for key in ("pid", "name", "description", "min_build", "version"):
            encoded[key] = review.toml_value("text", template_values[key])
        text = TEMPLATE.format(**encoded)
        try:
            review.tomllib.loads(text)
        except review.tomllib.TOMLDecodeError as error:
            raise MsuError("Die MSU-Vorlage ergibt kein gueltiges TOML: " + str(error)) from error
        with io.open(toml_path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        log("  product.toml angelegt.")
    else:
        refresh_toml(toml_path, template_values, log)

    # Die Angaben beim Produkt behalten, statt sie am Quellort zu lassen.
    # Beim naechsten Oeffnen sind sie damit wieder da - und aenderbar.
    write_version_json(product_dir, dict(values, kb=values.get("kb", "")),
                          entries)
    log("  version.json geschrieben (Pruefsummen, Groessen, Signaturstatus).")

    return product_id


# ---------------------------------------------------------------------
# Kommandozeile
# ---------------------------------------------------------------------

def identity_warning(path, values):
    """
    Die Warnung, wenn eine Cabinet-MSU ohne Ziel-Build keine Paketidentitaet
    hergibt - sonst fiele die Erkennung still auf die KB-Nummer zurueck.

    @param path   die Zieldatei
    @param values die Angaben (build, package_name)
    @return Text, "" wenn nichts zu melden ist
    """
    if (str(values.get("build", "")).strip()
            or str(values.get("package_name", "")).strip()
            or not os.path.isfile(path) or is_wim(path)):
        return ""
    return ("WARNUNG: " + os.path.basename(path) + " - die CBS-Paketidentitaet "
            "liess sich nicht lesen. Erkannt wird nur ueber die KB-Nummer, die "
            "nicht in jedem Paketnamen steht.")


def main(argv):
    parser = argparse.ArgumentParser(
        description="Verwaltet MSU-Update-Dateien (.msu) in einem "
                    "opsi-Produkt. Bequemer geht es im Panel unter "
                "'Produkt -> MSU-Update verwalten'.")
    parser.add_argument("files", metavar="dateien", nargs="*",
                        help=".msu-Dateien; die erste gilt als Ziel, weitere "
                             "als Checkpoint-Updates")
    parser.add_argument("--produkt", dest="product", metavar="PRODUKT", default="",
                        help="Verzeichnisname unter products/")
    parser.add_argument("--version", default="",
                        help="Erscheinungsdatum als JJJJ.MM.TT")
    parser.add_argument("--build", default="",
                        help="Ziel-Buildnummer, z. B. 26200.8655")
    parser.add_argument("--kb", default="",
                        help="KB-Nummer fuer Updates ohne Ziel-Buildnummer")
    parser.add_argument("--manifest", default="",
                        help="Pfad zur manifest.json von win11-offline-updater")
    parser.add_argument("--list", action="store_true",
                        help="nur auflisten, was das Manifest enthaelt")
    args = parser.parse_args(argv[1:])

    try:
        path = manifest_path(args.manifest)
        if args.list or not args.files:
            if not path:
                raise MsuError(
                    "Es ist nicht bekannt, wo die manifest.json liegt.\n"
                    "Entweder --manifest <pfad> angeben oder in "
                    "bin/win/config.toml eintragen:\n\n"
                    "    [updates]\n"
                    '    manifest = "X:/.../Downloads/manifest.json"'
                )
            print("Manifest: " + path)
            print("")
            print("%-46s %-10s %-12s %s" % ("Datei", "KB", "Datum", "Build"))
            print("-" * 84)
            # Nur .msu: alles andere im Manifest (Edge, Defender, MSRT)
            # sind gewoehnliche Installer und laufen ueber "Neues Paket
            # anlegen", nicht ueber diesen Weg.
            found = False
            for name, info in sorted(manifest_index(path).items()):
                if not name.endswith(".msu"):
                    continue
                found = True
                print("%-46s %-10s %-12s %s" % (
                    name[:46], info["kb"] or "-",
                    info["version"] or "-", info["build"] or "-"))
            if not found:
                print("(keine .msu im Manifest)")
            if not args.files:
                print("")
                print("Uebernehmen: python bin/win/msuimport.py "
                      "--produkt <id> <datei.msu> [weitere.msu ...]")
            return 0

        index = manifest_index(path) if path else {}
        target_info = knowledge_about(args.files[0], index)
        values = {
            "product_id": args.product or target_info.get("product_id", ""),
            "version": args.version or target_info.get("version", ""),
            "build": args.build or ("" if args.kb else target_info.get("build", "")),
            "kb": (args.kb or target_info.get("kb", "")).strip().upper(),
            "name": target_info.get("name", ""),
            "description": target_info.get("description", ""),
            # Immer aus der Datei bzw. ihren Begleitangaben: es gibt keinen
            # Schalter dafuer. Wie im Fenster gilt sie vor der KB-Nummer;
            # fehlte sie hier, meldete check() sie als Widerspruch.
            "package_name": target_info.get("package_name", ""),
        }
        target_info = dict(target_info, **{key: values[key] for key in
                           ("version", "build", "kb", "name", "description",
                            "package_name")})
        target = os.path.basename(args.files[0])
        error = check(values, args.files, target, target_info=target_info)
        if error:
            raise MsuError("\n".join("  - " + f for f in error))
        warning = identity_warning(args.files[0], values)
        if warning:
            print(warning)

        entries = []
        for pos, file in enumerate(args.files):
            info = (target_info if pos == 0
                    else knowledge_about(file, index, identity=False))
            entries.append({
                "source": file,
                "name": os.path.basename(file),
                "target": pos == 0,
                "sha256": info.get("sha256", ""),
                "size": info.get("size"),
                "signature": info.get("signature", ""),
                "info": info,
            })
        apply(values["product_id"], entries, values)
        return 0
    except MsuError as exc:
        sys.stderr.write("FEHLER:\n" + str(exc) + "\n")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
