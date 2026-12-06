#!/usr/bin/env python3
"""Receive a staged repository archive; loaded from the SSH input stream."""

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile

# Was als Werkzeug gilt - dieselbe Liste wie TOOL_PATHS in bin/win/transport.py.
TOOL_FILES = ("framework.toml", "framework.local.toml",
              "conf/framework.toml", "conf/framework.local.toml")
TOOL_DIRS = ("bin", "common")
PLAN = ".ofw-archive-plan.json"
STAMP = ".ofw-tools.json"
ROOT_EXCLUDES = ("build", "dist", "logs")
ANY_EXCLUDES = (".git", "__pycache__", ".vscode", ".pytest_cache")
WORK_PREFIXES = (".ofw-edit-", ".ofw-build-", ".ofw-msu-", ".ofw-copy-",
                 ".ofw-fetch-", ".ofw-sync-")


class SyncError(RuntimeError):
    pass


def safe_path(name):
    parts = PurePosixPath(name).parts
    if (not parts or name != "/".join(parts) or PurePosixPath(name).is_absolute()
            or any(p in (".", "..") or "\\" in p or ":" in p
                   or any(ord(c) < 32 for c in p) for p in parts)
            or parts[0] in ROOT_EXCLUDES
            or any(p in ANY_EXCLUDES or p.startswith(WORK_PREFIXES) for p in parts)
            or name == "conf/config.toml"
            or (parts[-1] == "config.toml" and "win" in parts)):
        raise SyncError("Nicht erlaubter Archiv-/Manifestpfad: " + repr(name))
    return parts


def tool_path(name):
    parts = safe_path(name)
    if not (name in TOOL_FILES or (len(parts) > 1 and parts[0] in TOOL_DIRS)):
        raise SyncError("Kein verwalteter Werkzeugpfad: " + repr(name))
    if name.endswith(".pyc"):
        raise SyncError("Kein verwalteter Werkzeugpfad: " + repr(name))
    return parts


def read_json(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 2 * 1024 * 1024:
        raise SyncError("Ungueltige Metadatendatei: " + str(path))
    return json.loads(path.read_text(encoding="utf-8"))


def manifest(path):
    data = read_json(path)
    if not isinstance(data, dict):
        raise SyncError("Werkzeugmerkzettel ist keine Pfad-/Hash-Tabelle: " + str(path))
    for name, value in data.items():
        tool_path(name)
        if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
            raise SyncError("Ungueltiger Werkzeughash: " + repr(name))
    return data


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def target_path(root, name):
    path = root
    for part in safe_path(name):
        path = path / part
        if path.is_symlink():
            raise SyncError("Symlink im Zielpfad: " + str(path))
        if path != root / name and path.exists() and not path.is_dir():
            raise SyncError("Zielpfad hat keinen Verzeichnis-Vorfahren: " + str(path))
    return path


def receive(archive, destination):
    root = Path(os.path.abspath(destination))
    if root == root.parent or root.is_symlink() or (root.exists() and not root.is_dir()):
        raise SyncError("Ungueltige Repositorywurzel: " + str(root))
    root.mkdir(parents=True, exist_ok=True)
    lock = root / ".ofw-sync-lock"
    try:
        lock.mkdir(mode=0o700)
    except FileExistsError as exc:
        raise SyncError("Archivabgleich gesperrt; vorhandene Sperre pruefen: " + str(lock)) from exc
    work = None
    keep_backup = False
    try:
        work = Path(tempfile.mkdtemp(prefix=".ofw-sync-", dir=root))
        stage = work / "stage"
        stage.mkdir()
        first = archive.next()
        if first is None or first.name != PLAN or not first.isfile() or first.size > 2 * 1024 * 1024:
            raise SyncError("Archivplan fehlt oder ist ungueltig.")
        source = archive.extractfile(first)
        if source is None:
            raise SyncError("Archivplan ist nicht lesbar.")
        plan = json.load(source)
        if (not isinstance(plan, dict) or type(plan.get("version")) is not int
                or plan["version"] != 1 or plan.get("scope") not in ("repository", "tools")
                or not isinstance(plan.get("full"), bool)
                or not isinstance(plan.get("products"), list)
                or any(not isinstance(p, str) or not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", p)
                       for p in plan["products"])
                or len(set(plan["products"])) != len(plan["products"])):
            raise SyncError("Ungueltiger Archivplan.")
        selected = set(plan["products"])
        if plan["scope"] == "tools" and (selected or plan["full"]):
            raise SyncError("Werkzeugarchiv darf keine Produktquellen ersetzen.")

        files, directories, seen = set(), set(), set()
        while True:
            member = archive.next()
            if member is None:
                break
            if member.name in (PLAN, ".ofw-archive-receiver.py"):
                raise SyncError("Doppelte Archiv-Steuerdatei: " + member.name)
            parts = safe_path(member.name)
            if member.name in seen or not (member.isdir() or member.isfile()) or member.size < 0:
                raise SyncError("Doppelter oder nicht unterstuetzter Archiveintrag: " + repr(member.name))
            seen.add(member.name)
            if parts[0] == "products":
                if plan["scope"] != "repository" or (len(parts) > 1 and parts[1] not in selected):
                    raise SyncError("Nicht ausgewaehltes Produkt im Archiv: " + repr(member.name))
            elif plan["scope"] == "tools" and member.name != STAMP:
                if member.name not in TOOL_FILES and parts[0] not in TOOL_DIRS:
                    raise SyncError("Fremder Eintrag im Werkzeugarchiv: " + repr(member.name))
            path = stage.joinpath(*parts)
            if member.isdir():
                path.mkdir(parents=True, exist_ok=True)
                directories.add(member.name)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                source = archive.extractfile(member)
                if source is None:
                    raise SyncError("Archiveintrag ist nicht lesbar: " + repr(member.name))
                with path.open("xb") as handle:
                    shutil.copyfileobj(source, handle)
                os.chmod(path, member.mode & 0o777)
                os.utime(path, (member.mtime, member.mtime))
                files.add(member.name)

        # Exhaust the gzip stream, including its CRC/trailer, before committing.
        while archive.fileobj.read(65536):
            pass
        incoming = manifest(stage / STAMP)
        tool_files = {name for name in files
                      if name in TOOL_FILES or name.split("/")[0] in TOOL_DIRS}
        if set(incoming) != tool_files or any(digest(stage / name) != value
                                              for name, value in incoming.items()):
            raise SyncError("Werkzeugmerkzettel passt nicht zum vollstaendigen Archiv.")
        for product in selected:
            if not (stage / "products" / product).is_dir():
                raise SyncError("Ausgewaehlte Produktquelle fehlt: " + product)

        warnings = []
        stamp = target_path(root, STAMP)
        if stamp.exists():
            previous = manifest(stamp)
        else:
            previous = {}
            warnings.append("Kein bisheriger Werkzeugmerkzettel; unbekannte Werkzeuge bleiben erhalten.")
        dropped = []
        for name in sorted(set(previous) - set(incoming)):
            path = target_path(root, name)
            if path.exists():
                if not path.is_file():
                    raise SyncError("Verwaltetes Werkzeug ist keine Datei: " + str(path))
                if digest(path) == previous[name]:
                    dropped.append(name)
                else:
                    warnings.append("Serverseitig geaendertes entfallenes Werkzeug bleibt erhalten: " + name)
        preserved = []
        if plan["full"]:
            products = target_path(root, "products")
            if products.is_dir():
                preserved = sorted(p.name for p in products.iterdir()
                                   if p.is_dir() and p.name not in selected)
            warnings.extend("Nur serverseitige Produktquelle bleibt erhalten: " + repr(p)
                            for p in preserved)

        product_paths = sorted("products/" + p for p in selected)
        other_files = sorted(name for name in files
                             if name != STAMP and not name.startswith("products/"))
        replacements = product_paths + other_files + dropped + [STAMP]
        for name in replacements:
            path = target_path(root, name)
            if path.exists() and (path.is_dir() != (name in product_paths)):
                raise SyncError("Datei-/Verzeichniswechsel vor Abgleich klaeren: " + str(path))
        other_dirs = sorted(name for name in directories if not name.startswith("products/"))
        for name in other_dirs:
            path = target_path(root, name)
            if path.exists() and not path.is_dir():
                raise SyncError("Zielverzeichnis ist belegt: " + str(path))

        journal: list[tuple[Path, Path | None, bool]] = []
        created: list[Path] = []

        def ensure_directory(path):
            if path == root:
                return
            if path.is_symlink() or (path.exists() and not path.is_dir()):
                raise SyncError("Zielverzeichnis wurde veraendert: " + str(path))
            if not path.exists():
                ensure_directory(path.parent)
                path.mkdir()
                created.append(path)

        try:
            for name in other_dirs:
                ensure_directory(root / name)
            for name in replacements:
                target = target_path(root, name)
                ensure_directory(target.parent)
                backup = None
                if target.exists():
                    backup = work / "previous" / name
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(target, backup)
                journal.append((target, backup, False))
                if name in dropped and backup is not None:
                    if (backup.is_symlink() or not backup.is_file()
                            or digest(backup) != previous[name]):
                        raise SyncError("Entfallenes Werkzeug wurde vor dem Entfernen veraendert: " + name)
                if name not in dropped:
                    os.replace(stage / name, target)
                    journal[-1] = (target, backup, True)
        except (OSError, SyncError) as error:
            failures = []
            for target, backup, installed in reversed(journal):
                try:
                    if installed:
                        rejected = work / "rejected" / target.relative_to(root)
                        rejected.parent.mkdir(parents=True, exist_ok=True)
                        os.replace(target, rejected)
                    if backup is not None:
                        os.replace(backup, target)
                except OSError as exc:
                    failures.append(str(exc))
            for path in reversed(created):
                try:
                    path.rmdir()
                except OSError as exc:
                    failures.append(str(exc))
            if failures:
                keep_backup = True
                raise SyncError(
                    "Archiv-Commit und Wiederherstellung fehlgeschlagen. Sicherung behalten: "
                    + str(work) + "\n" + "\n".join(failures)) from error
            raise

        for warning in warnings:
            print("WARNUNG: " + warning, flush=True)
        return {"products": sorted(selected), "removed_tools": dropped,
                "preserved_products": preserved, "warnings": warnings}
    finally:
        if work is not None and not keep_backup:
            shutil.rmtree(work)
        lock.rmdir()
