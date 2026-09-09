#!/usr/bin/env python3
"""
review.py - vergleicht das Ergebnis der Analyse mit dem, was in
product.toml steht, und benennt die Folgen.

Bewusst ohne jede Oberflaeche: die Auswertung wird von der grafischen
Ansicht UND vom kopflosen Betrieb benutzt. Ein Fenster gibt es nur in
opsi_panel.py; im --cli-Betrieb landen dieselben Befunde im Protokoll.
Sonst haette man eine Pruefung, die nur beim Klicken greift.

Beim Aktualisieren aendert sich meist mehr als die Version. Interessant
sind die Aenderungen mit Folgen:

  * Installertyp gewechselt  -> source.type muss angepasst werden
  * Feature entfallen        -> addLocal verweist ins Leere
  * ProductCode geaendert    -> kein In-Place-Upgrade
  * ProductName geaendert    -> detect.displayName greift womoeglich nicht
"""

import io
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    import tomllib
except ModuleNotFoundError:
    tomllib = None

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Wo das Bauwerkzeug liegt. Bewusst aus __file__ abgeleitet und nicht
# aus ROOT: ROOT zeigt auf das Repository, mit dem gearbeitet wird, und
# laesst sich umbiegen - etwa in Tests, die mit einem Wegwerfverzeichnis
# voller Beispielprodukte arbeiten. Der eigene Code liegt dagegen fest
# relativ zu dieser Datei. Beides in einen Topf zu werfen hiess, dass
# ein umgebogenes ROOT still die Typtabelle unauffindbar macht.
BUILD_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "build")

# Stufen, nach Dringlichkeit
FEHLER = "fehler"
WARNUNG = "warnung"
HINWEIS = "hinweis"


class ReviewError(Exception):
    pass


# ---------------------------------------------------------------------
# Lesen
# ---------------------------------------------------------------------

def produkt_pfad(product_id):
    return os.path.join(ROOT, "products", product_id)


def lade_toml(product_id):
    pfad = os.path.join(produkt_pfad(product_id), "product.toml")
    if not os.path.isfile(pfad) or tomllib is None:
        return {}
    try:
        with open(pfad, "rb") as handle:
            return tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def lade_probe(product_id):
    """Die aktuelle probe.json - vor einem erneuten Analysieren aufrufen."""
    pfad = os.path.join(produkt_pfad(product_id), "probe.json")
    if not os.path.isfile(pfad):
        return {}
    try:
        with open(pfad, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------------
# Auswertung
# ---------------------------------------------------------------------

def _muster_passt(muster, name):
    """
    Prueft, ob detect.displayName noch auf den Namen passt.

    Die Zerlegung des Musters kommt aus generate.py - dieselbe Funktion,
    die beim Bauen $DetectNeedle$ und $DetectMatchMode$ setzt. Nur so
    prueft dies wirklich das, was auf dem Client geschieht; eine zweite,
    eigene Auslegung waere ein Fehler, der erst auf dem Client auffiele.
    """
    if not muster or not name:
        return True
    pfad = BUILD_DIR
    if pfad not in sys.path:
        sys.path.insert(0, pfad)
    try:
        import generate
        kern, modus = generate.split_display_name(muster)
    except Exception:  # noqa: BLE001 - ohne Bauwerkzeug keine Aussage
        return True
    kern, name = kern.lower(), name.lower()
    if not kern:
        return True
    if modus == "contains":
        return kern in name
    if modus == "prefix":
        return name.startswith(kern)
    return name == kern


def sammle(product_id, neu, alt=None, neu_angelegt=None):
    """
    Stellt die Angaben zusammen, die der Benutzer bestaetigen soll.

    neu  - Ergebnis der frischen Analyse (probe.json)
    alt  - die vorherige probe.json, falls es eine gab

    Rueckgabe:
      {
        "produkt": <id>,
        "neu_angelegt": bool,
        "felder": [ {schluessel, sektion, beschriftung, bisher, vorschlag}, ... ],
        "befunde": [ {stufe, text}, ... ],
        "features": [ namen ],
      }
    """
    alt = alt or {}
    cfg = lade_toml(product_id)
    product = cfg.get("product", {})
    source = cfg.get("source", {})
    detect = cfg.get("detect", {})
    install = cfg.get("install", {})

    # Beim Anlegen eines Produkts steht die product.toml schon, sie
    # enthaelt aber nur Platzhalter - dann ist der Vergleich mit
    # "bisher" wertlos und der Aufrufer sagt es ausdruecklich.
    ist_neu = (not bool(cfg)) if neu_angelegt is None else bool(neu_angelegt)
    features = [f["name"] for f in neu.get("features", [])]

    # --- Felder, die der Benutzer bestaetigen oder aendern kann -------
    felder = [
        {"schluessel": "name", "sektion": "product", "beschriftung": "Anzeigename",
         "bisher": product.get("name", ""),
         "vorschlag": product.get("name", "") or neu.get("product_name", "")},
        {"schluessel": "description", "sektion": "product",
         "beschriftung": "Beschreibung",
         "bisher": product.get("description", ""),
         "vorschlag": product.get("description", "")},
        {"schluessel": "type", "sektion": "source", "beschriftung": "Installertyp",
         "bisher": source.get("type", ""),
         "vorschlag": source.get("type", "") or neu.get("detected_type", "")},
        {"schluessel": "version", "sektion": "source",
         "beschriftung": "Version (leer = aus der Datei)",
         "bisher": source.get("version", ""),
         "vorschlag": source.get("version", "")},
        {"schluessel": "displayName", "sektion": "detect",
         "beschriftung": "Erkennungsmuster",
         "bisher": detect.get("displayName", ""),
         "vorschlag": detect.get("displayName", "")},
        # Alternative zum Erkennungsmuster, nicht typgebunden: manche
        # Produkte hinterlassen keinen Uninstall-Eintrag, ihre Version
        # laesst sich aber abfragen. Steht immer im Fenster, damit
        # sichtbar ist, dass es diesen Weg gibt.
        {"schluessel": "versionCommand", "sektion": "detect",
         "beschriftung": "Versionsbefehl (statt Erkennungsmuster)",
         "bisher": detect.get("versionCommand", ""),
         "vorschlag": detect.get("versionCommand", "")},
    ]

    typ_effektiv = source.get("type", "") or neu.get("detected_type", "")

    # Typabhaengige Felder. Sie stehen IMMER in der Liste, auch wenn der
    # Typ gerade ein anderer ist - "nur_bei_typ" sagt der Oberflaeche,
    # wann sie zu sehen sind.
    #
    # Der Grund ist ein Fehler, der genau hier steckte: die Feldliste
    # entsteht, bevor das Fenster aufgeht. Wer den Installertyp im
    # Fenster erst auf "generic" setzt, bekam das Feld fuer den
    # Installationsbefehl nicht zu sehen - es haette schon vorher da
    # sein muessen. Der Bau brach danach ab ("muss [install] command
    # gesetzt sein"), und das Feld erschien erst beim naechsten
    # Analysieren. Bei probe.py-Ergebnissen ohne erkannten Typ ist das
    # der Normalfall, nicht die Ausnahme.
    felder.append(
        {"schluessel": "command", "sektion": "install",
         "beschriftung": "Installationsbefehl (generic)",
         "bisher": install.get("command", ""),
         "vorschlag": install.get("command", ""),
         "nur_bei_typ": ("generic",)}
    )

    # Typen, die sich nicht ueber die Registry erkennen lassen, sondern
    # ueber die Windows-Buildnummer. Der Zielwert ist der Angelpunkt der
    # Nachpruefung - ein Zahlendreher faellt sonst erst auf dem Client
    # auf, und zwar nach dem Neustart.
    felder.append(
        {"schluessel": "targetBuild", "sektion": "detect",
         "beschriftung": "Ziel-Buildnummer (z. B. 26200.9168)",
         "bisher": str(detect.get("targetBuild", "")),
         "vorschlag": str(detect.get("targetBuild", "")),
         "nur_bei_typ": typen_mit("detect_mode", "osbuild")}
    )

    # Die Alternative dazu, und fuer jedes .msu ausser dem
    # Kumulativupdate der richtige Weg: ein .NET-Rollup, ein
    # Servicing-Stack-Update oder die Defender-Plattform aendern die
    # Windows-Buildnummer nicht. Gefragt wird dann, ob DISM dieses Paket
    # als installiert fuehrt.
    felder.append(
        {"schluessel": "kb", "sektion": "detect",
         "beschriftung": "KB-Nummer (statt Ziel-Buildnummer)",
         "bisher": str(detect.get("kb", "")),
         "vorschlag": str(detect.get("kb", "")),
         "nur_bei_typ": typen_mit("detect_mode", "osbuild")}
    )

    # --- Abhaengigkeit ------------------------------------------------
    dep_einfach, dep_ziel = dependency_einfach(product_id)

    befunde = []

    def melde(stufe, text):
        befunde.append({"stufe": stufe, "text": text})

    # --- Version ------------------------------------------------------
    alte_version = alt.get("version", "")
    neue_version = neu.get("version", "")
    if alte_version and neue_version and alte_version != neue_version:
        melde(HINWEIS, "Version: {0}  ->  {1}".format(alte_version, neue_version))
    elif alte_version and alte_version == neue_version:
        melde(HINWEIS, "Version unveraendert ({0}). Wenn sich der Inhalt "
                       "geaendert hat, die Paketversion erhoehen.".format(neue_version))

    # Bei manchen Typen traegt die Datei grundsaetzlich keine Version -
    # ein Windows-Update etwa. Dort ist das kein Befund ueber DIESE
    # Datei, sondern die Bauart, und die Meldung waere jedes Mal
    # dieselbe. Verlangt wird trotzdem ein Wert, nur mit passendem Text.
    if typ_spec(typ_effektiv).get("version_required") and not source.get("version"):
        melde(FEHLER, "Bei source.type = '{0}' traegt die Datei keine Version. "
                      "Bitte im Feld Version das Erscheinungsdatum eintragen, "
                      "z. B. 2026.06.09.".format(typ_effektiv))
    elif not neu.get("version_trusted", True) and not source.get("version"):
        melde(FEHLER, "Die aus der Datei gelesene Version ist nicht verwendbar: "
                      + (neu.get("version_note") or "")
                      + " Bitte die echte Version im Feld Version eintragen.")
    elif neu.get("version_note") and not typ_spec(typ_effektiv).get("version_required"):
        melde(HINWEIS, neu["version_note"])

    # --- Installertyp -------------------------------------------------
    erkannt = neu.get("detected_type", "")
    gesetzt = source.get("type", "")
    if erkannt and gesetzt and erkannt != gesetzt:
        melde(WARNUNG, "Installertyp: eingetragen ist '{0}', erkannt wurde '{1}'. "
                       "Hat der Hersteller gewechselt? Dann den Typ anpassen, sonst "
                       "schlaegt die stille Installation fehl.".format(gesetzt, erkannt))
    if not erkannt and not gesetzt:
        melde(WARNUNG, "Der Installertyp konnte nicht erkannt werden und ist auch "
                       "nicht eingetragen. Bitte setzen.")

    # Ziel-Buildnummer: ohne sie kann der Client weder entscheiden noch
    # nachweisen. Die Form wird mitgeprueft, weil ein Wert wie
    # "10.0.26200.8655" oder "26200" sich erst auf dem Client als falsch
    # zeigen wuerde - und dann als Fehlschlag nach dem Neustart.
    ziel = str(detect.get("targetBuild", "")).strip()
    kb = str(detect.get("kb", "")).strip()
    if typ_spec(typ_effektiv).get("detect_mode") == "osbuild":
        if not ziel and not kb:
            melde(FEHLER, "Es fehlt die Angabe, woran der Client erkennt, ob das "
                          "Update schon drauf ist. Bei einem Kumulativupdate ist "
                          "das die Ziel-Buildnummer; sie steht im Titel in "
                          "Klammern, z. B. '(26200.9168)'. Jede andere .msu - "
                          "ein .NET-Rollup, ein Servicing-Stack-Update, die "
                          "Defender-Plattform - aendert die Buildnummer nicht "
                          "und braucht stattdessen die KB-Nummer.")
        elif ziel and not re.fullmatch(r"\d{5}\.\d+", ziel):
            melde(FEHLER, "Die Ziel-Buildnummer '{0}' hat nicht die erwartete Form "
                          "<Build>.<Revision>, z. B. 26200.9168. Die Angabe "
                          "'10.0.26200.9168' aus der Registry muss ohne das "
                          "fuehrende '10.0.' eingetragen werden.".format(ziel))

    if kb and not re.fullmatch(r"KB\d{6,8}", kb):
        melde(FEHLER, "Die KB-Nummer '{0}' hat nicht die erwartete Form KB "
                      "gefolgt von Ziffern, z. B. KB5120708.".format(kb))

    if ziel and kb:
        melde(WARNUNG, "Es sind Ziel-Buildnummer und KB-Nummer eingetragen. Der "
                       "Client vergleicht dann die Buildnummer; die KB-Nummer "
                       "bleibt ungenutzt. Bei einem Kumulativupdate ist das "
                       "richtig - bei allem anderen gehoert die Buildnummer "
                       "geleert, sonst wird nach etwas gesucht, das dieses "
                       "Update gar nicht veraendert.")

    # Ohne jede Erkennung baut das Paket zwar, scheitert aber auf jedem
    # Client - die Nachverifikation findet nichts und meldet "Der
    # Installer meldete Erfolg, aber das Produkt ist danach nicht
    # auffindbar". Das faellt sonst erst nach dem Ausrollen auf, und
    # dann bei allen gleichzeitig.
    typ_daten = typ_spec(typ_effektiv)
    if (not typ_daten.get("detect_mode")
            and not str(detect.get("displayName", "")).strip()
            and not str(detect.get("versionCommand", "")).strip()
            and not str(detect.get("msiProductCode", "")).strip()
            and not neu.get("product_code")
            and not str(detect.get("exePath", "")).strip()
            and typ_effektiv != "files"):
        melde(FEHLER,
              "Es ist kein Weg angegeben, die Installation zu erkennen: weder "
              "Erkennungsmuster noch Versionsbefehl noch Programmdatei. Das "
              "Paket laesst sich bauen, meldet aber auf jedem Client "
              "'Produkt ist danach nicht auffindbar' und geht auf failed. "
              "Programme ohne Uninstall-Eintrag - Defender-Updates etwa - "
              "brauchen den Versionsbefehl.")

    if str(detect.get("versionCommand", "")).strip() and re.search(
            r"\$\w+\$", str(detect.get("versionCommand", ""))):
        melde(FEHLER,
              "Der Versionsbefehl enthaelt etwas der Form $Name$. opsi-script "
              "wuerde das als eigene Variable lesen; der Bau bricht deshalb "
              "ab. PowerShell-Schreibweisen ohne abschliessendes Dollar "
              "($_, $($x.y)) sind in Ordnung.")

    # Ein Deinstallationsbefehl, der nichts tut, ist eine Notloesung aus
    # der Zeit vor [uninstall] possible. Er hat einen echten Zweck
    # erfuellt - ohne ihn brach jede Aktualisierung solcher Produkte im
    # Schritt "Vorversion entfernen" ab -, meldet opsi aber
    # "deinstalliert", ohne dass etwas geschehen ist.
    uninstall = cfg.get("uninstall", {})
    befehl = str(uninstall.get("command", "")).strip().lower()
    if befehl and re.search(r"exit\s*/b\s*0|(^|\s)(rem|true)(\s|$)", befehl):
        melde(WARNUNG,
              "[uninstall] command tut nichts ('{0}'). Das war frueher noetig, "
              "damit das Aktualisieren nicht am Schritt 'Vorversion entfernen' "
              "scheitert. Dafuer gibt es jetzt [uninstall] possible = false: "
              "damit wird ueberinstalliert statt entfernt, und eine "
              "angeforderte Deinstallation meldet ehrlich einen Fehlschlag "
              "statt stillen Erfolg. Den Befehl dabei loeschen - beides "
              "zugleich laesst den Bau abbrechen."
              .format(str(uninstall.get("command", "")).strip()))

    if uninstall.get("possible") is False and not str(
            uninstall.get("note", "")).strip():
        if not typ_spec(typ_effektiv).get("removal_note"):
            melde(HINWEIS,
                  "[uninstall] possible = false ist gesetzt, aber ohne note. "
                  "Wer die Deinstallation trotzdem anfordert, liest im Log "
                  "nur, dass es nicht geht - nicht warum. Ein Satz unter "
                  "[uninstall] note reicht.")

    # Bei generic ist [install] command Pflicht, weil es keinen
    # vordefinierten Schalter-Satz gibt.
    if typ_effektiv == "generic" and not str(install.get("command", "")).strip():
        melde(FEHLER, "Bei source.type = 'generic' fehlt [install] command. "
              "Ohne diesen Aufruf kann das Paket nicht gebaut werden.")

    # --- Features -----------------------------------------------------
    gewuenscht = install.get("addLocal", [])
    if gewuenscht and features:
        fehlend = [f for f in gewuenscht if f not in features]
        if fehlend:
            melde(FEHLER,
                  "In install.addLocal stehen Features, die es in dieser Datei "
                  "nicht gibt: " + ", ".join(fehlend)
                  + ". Vorhanden sind: " + ", ".join(features)
                  + ". Ein ADDLOCAL mit unbekanntem Feature endet auf dem Client "
                    "in einem schwer deutbaren Fehler.")
    alte_features = [f["name"] for f in alt.get("features", [])]
    if alte_features and features:
        entfallen = [f for f in alte_features if f not in features]
        neue = [f for f in features if f not in alte_features]
        if entfallen:
            melde(WARNUNG, "Features entfallen: " + ", ".join(entfallen))
        if neue:
            melde(HINWEIS, "Features neu hinzugekommen: " + ", ".join(neue))

    # --- MSI-ProductCode ----------------------------------------------
    # Der ProductCode wechselt bei vielen Herstellern mit JEDER Ausgabe -
    # Microsoft Edge etwa. Das allein sagt deshalb wenig. Aussagekraeftig
    # ist der UpgradeCode: er ist die Identitaet der Produktlinie und
    # bleibt ueber Versionen hinweg gleich.
    #
    # Die fruehere Fassung dieser Meldung endete auf "die Vorversion wird
    # zuerst entfernt" - im Passiv, ohne zu sagen wer und wann. Sie liest
    # sich wie eine Aufforderung, vorher von Hand zu deinstallieren.
    # Gemeint war und ist: das Paket macht das selbst, auf dem Client,
    # im selben Lauf (setup.opsiscript ruft Sub_ofw_uninstall_existing
    # vor Sub_ofw_install).
    alt_code = alt.get("product_code", "")
    neu_code = neu.get("product_code", "")
    alt_upgrade = alt.get("upgrade_code", "")
    neu_upgrade = neu.get("upgrade_code", "")
    if alt_code and neu_code and alt_code != neu_code:
        if alt_upgrade and neu_upgrade and alt_upgrade != neu_upgrade:
            melde(WARNUNG,
                  "ProductCode UND UpgradeCode haben sich geaendert. Damit hat "
                  "der Hersteller die Produktidentitaet gewechselt - Windows "
                  "sieht die neue Fassung nicht mehr als Nachfolger der alten. "
                  "Bitte pruefen, ob detect.displayName noch passt und ob sich "
                  "die Vorversion ueberhaupt sauber entfernen laesst.")
        else:
            zusatz = (" Der UpgradeCode ist unveraendert, es ist also dieselbe "
                      "Produktlinie." if alt_upgrade and neu_upgrade else "")
            melde(HINWEIS,
                  "Der MSI-ProductCode hat sich geaendert - bei einem "
                  "Versionssprung normal." + zusatz + " Windows kann deshalb "
                  "nicht an Ort und Stelle aktualisieren. Das Paket entfernt "
                  "die Vorversion selbst, bevor es installiert, und zwar auf "
                  "dem Client im selben Lauf. Von Hand ist nichts zu tun.")

    # --- Erkennungsmuster ---------------------------------------------
    # Nur bei einer MSI vergleichbar: dort ist ARPDISPLAYNAME bzw.
    # ProductName genau der Name, den Windows in die Uninstall-Registry
    # schreibt - also das, wonach detect.displayName sucht. Bei einer EXE
    # stammt ProductName aus der Versionsressource und hat mit dem
    # Registrierungseintrag nichts zu tun (Firefox nennt sich dort
    # "Firefox", in der Registry aber "Mozilla Firefox (x64 de)"). Ein
    # Vergleich waere dort ein zuverlaessiger Fehlalarm.
    aus_msi = bool(neu.get("product_code"))
    muster = detect.get("displayName", "")
    name_neu = (neu.get("arp_display_name") or neu.get("product_name") or "") \
        if aus_msi else ""
    if muster and name_neu and not _muster_passt(muster, name_neu):
        melde(WARNUNG, "Das Erkennungsmuster '{0}' passt nicht mehr zum Namen in "
                       "der Datei ('{1}'). Ohne Treffer meldet das Paket nach der "
                       "Installation einen Fehler.".format(muster, name_neu))

    return {
        "produkt": product_id,
        "neu_angelegt": ist_neu,
        "felder": felder,
        "befunde": befunde,
        "features": features,
        # Abhaengigkeit: nur der Alltagsfall ist hier bearbeitbar.
        "dependency": dep_ziel,
        "dependency_einfach": dep_einfach,
        "dependency_auswahl": andere_produkte(product_id),
    }


def hat_fehler(review):
    return any(b["stufe"] == FEHLER for b in review.get("befunde", []))


# Die Vorgabewerte einer einfachen Abhaengigkeit: "muss vorher da sein".
# Alles andere gilt als Handarbeit und wird von der Oberflaeche nicht
# angefasst - siehe dependency_einfach().
DEP_VORGABE = {"action": "setup", "requiredStatus": "installed",
               "requirementType": "before"}


def lade_dependencies(product_id):
    return lade_toml(product_id).get("dependency", [])


def dependency_einfach(product_id):
    """
    Ob die Abhaengigkeiten dieses Produkts von der Oberflaeche bearbeitet
    werden duerfen.

    Erlaubt ist der Alltagsfall in beliebiger Anzahl: jede Abhaengigkeit
    bedeutet "muss vorher installiert sein". Sobald eine davon abweicht
    (requiredAction, requirementType = "after", action = "uninstall"),
    waere eine blosse Produktliste eine Verkuerzung, die beim Speichern
    etwas verloere. Dann bleibt die Bearbeitung in product.toml.

    Rueckgabe: (einfach, [ziele])
    """
    ziele = []
    for dep in lade_dependencies(product_id):
        if dep.get("requiredAction"):
            return False, []
        for schluessel, vorgabe in DEP_VORGABE.items():
            if dep.get(schluessel, vorgabe) != vorgabe:
                return False, []
        ziel = (dep.get("requiredProduct") or "").strip()
        if ziel:
            ziele.append(ziel)
    return True, ziele


def andere_produkte(product_id):
    """Alle anderen Produkte des Repositorys, als Auswahl."""
    basis = os.path.join(ROOT, "products")
    if not os.path.isdir(basis):
        return []
    return sorted(
        name for name in os.listdir(basis)
        if name != product_id
        and os.path.isfile(os.path.join(basis, name, "product.toml")))


DEP_MARKE = "# Voraussetzung fuer dieses Paket."


def _entferne_einen_dependency_block(zeilen):
    """
    Entfernt den ersten [[dependency]]-Block aus der Zeilenliste.
    Rueckgabe: (zeilen, gefunden)
    """
    start = None
    for index, zeile in enumerate(zeilen):
        if zeile.strip() == "[[dependency]]":
            start = index
            break
    if start is None:
        return zeilen, False

    ende = start + 1
    while ende < len(zeilen) and not zeilen[ende].lstrip().startswith("["):
        ende += 1
    # angehaengte Leerzeilen gehoeren noch zum Block
    while ende > start + 1 and not zeilen[ende - 1].strip():
        ende -= 1
    # Kommentarzeilen unmittelbar oberhalb ebenfalls - sonst blieben
    # Waisen stehen, die auf einen nicht mehr vorhandenen Block zeigen.
    while start > 0 and zeilen[start - 1].lstrip().startswith("#"):
        start -= 1
    rest = zeilen[ende:]
    while rest and not rest[0].strip():
        rest.pop(0)
    return zeilen[:start] + rest, True


def setze_dependencies(product_id, ziele, log=print):
    """
    Schreibt die Abhaengigkeiten neu: alle vorhandenen Bloecke weg, fuer
    jedes genannte Produkt einer hin. Leere Liste heisst: keine.

    Zeilenweise wie setze_wert(), aus demselben Grund: die Kommentare in
    product.toml sollen erhalten bleiben. Ein Tabellenblock reicht
    allerdings ueber mehrere Zeilen, deshalb der eigene Weg.
    """
    pfad = os.path.join(produkt_pfad(product_id), "product.toml")
    with io.open(pfad, encoding="utf-8") as handle:
        zeilen = handle.read().splitlines()

    while True:
        zeilen, gefunden = _entferne_einen_dependency_block(zeilen)
        if not gefunden:
            break

    if ziele:
        block = [
            DEP_MARKE,
            "# requiredProduct steht ohne Praefix da, genau wie id - das",
            "# Praefix aus framework.toml kommt beim Bauen dazu.",
        ]
        for ziel in ziele:
            block += [
                "[[dependency]]",
                'requiredProduct = "' + ziel + '"',
                'action          = "setup"',
                'requiredStatus  = "installed"',
                'requirementType = "before"',
                "",
            ]
        # Vor [package] einsortieren, sonst ans Ende. [package] steht in
        # allen Vorlagen direkt hinter [product] und ist damit eine
        # verlaessliche Marke.
        ziel_index = len(zeilen)
        for index, zeile in enumerate(zeilen):
            if zeile.strip() == "[package]":
                ziel_index = index
                break
        zeilen = zeilen[:ziel_index] + block + zeilen[ziel_index:]

    with io.open(pfad, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(zeilen).rstrip("\n") + "\n")
    log("  Abhaengigkeiten: " + (", ".join(ziele) if ziele else "keine"))
    return True


def typ_spec(typ):
    """
    Der Eintrag eines Installertyps aus der Tabelle in generate.py -
    die einzige Quelle fuer alles, was ein Typ ueber sich weiss.
    Unbekannter Typ oder nicht erreichbares Bauwerkzeug: leerer Eintrag,
    damit hier nichts abbricht.
    """
    pfad = BUILD_DIR
    if pfad not in sys.path:
        sys.path.insert(0, pfad)
    try:
        import generate
        return generate.INSTALLER_TYPES.get(typ, {})
    except Exception:  # noqa: BLE001
        return {}


def typen_mit(schluessel, wert):
    """
    Alle Installertypen, bei denen ein Tabelleneintrag einen bestimmten
    Wert hat - z. B. alle mit detect_mode == "osbuild".

    Gebraucht fuer die typabhaengigen Felder im Bestaetigungsfenster:
    dort muss vor dem Oeffnen feststehen, bei welchen Typen ein Feld zu
    sehen ist, nicht erst beim Rendern.
    """
    pfad = BUILD_DIR
    if pfad not in sys.path:
        sys.path.insert(0, pfad)
    try:
        import generate
        return tuple(sorted(name for name, spec in generate.INSTALLER_TYPES.items()
                            if spec.get(schluessel) == wert))
    except Exception:  # noqa: BLE001
        return ()


def braucht_installer(product_id):
    """
    Ob dieser Pakettyp ueberhaupt eine Installerdatei hat. Die Antwort
    steht in derselben Tabelle wie die Silent-Schalter; ein unbekannter
    Typ gilt als "braucht einen", damit ein Tippfehler nicht still zum
    Ueberspringen fuehrt.
    """
    typ = lade_toml(product_id).get("source", {}).get("type", "")
    return typ_spec(typ).get("needs_installer", True)


def bekannte_typen():
    """
    Die gueltigen Installertypen - gelesen aus der Tabelle in
    generate.py, damit ein neuer Typ auch hier ohne Zutun erscheint.
    Die Tabelle bleibt die einzige Quelle; steht das Bauwerkzeug nicht
    zur Verfuegung, ist die Auswahl eben leer und das Feld frei
    beschreibbar.
    """
    pfad = BUILD_DIR
    if pfad not in sys.path:
        sys.path.insert(0, pfad)
    try:
        import generate
        return sorted(generate.INSTALLER_TYPES)
    except Exception:  # noqa: BLE001 - eine Auswahlliste ist kein Grund zum Abbruch
        return []


# ---------------------------------------------------------------------
# Zurueckschreiben
# ---------------------------------------------------------------------

def _todo_erledigt(kommentar, wert):
    """
    Ob ein Kommentar am Zeilenende mit dem neuen Wert hinfaellig wird.

    Betrifft ausschliesslich Merkposten der Form '# TODO: ...', wie sie
    newproduct.py an noch auszufuellende Zeilen schreibt. Ist der Wert
    eingetragen, ist der Merkposten erledigt und stuende sonst dauerhaft
    irrefuehrend hinter einer laengst gefuellten Zeile.

    Erklaerende Kommentare bleiben unangetastet - etwa
    '# leer = Wert aus probe.json', der auch mit gesetztem Wert noch
    beschreibt, was ein leeres Feld bedeutet.

    Ein leer bleibendes Feld laesst den Merkposten unberuehrt - dort ist
    er ja weiterhin zutreffend. Zurueckholen laesst er sich allerdings
    nicht: wer ein einmal gefuelltes Feld wieder leert, bekommt kein
    neues TODO.
    """
    if not str(wert).strip():
        return False
    return kommentar.strip().upper().startswith("TODO")


def setze_wert(pfad, sektion, schluessel, wert):
    """
    Aendert einen einzelnen Wert in einer TOML-Datei, zeilenweise.

    Bewusst nicht ueber ein TOML-Modul: die Standardbibliothek kann TOML
    nur lesen, und ein Neuschreiben wuerde saemtliche Kommentare
    verlieren - gerade die erklaerenden, die den Dateien ihren Wert
    geben. Deshalb wird genau die eine Zeile ersetzt, alles andere
    bleibt Zeichen fuer Zeichen erhalten.

    Mehrzeilige Werte (\"\"\"...\"\"\") werden nicht angefasst.
    """
    with io.open(pfad, encoding="utf-8") as handle:
        zeilen = handle.read().splitlines()
    ziel = "[" + sektion + "]"
    in_sektion = False
    letzte_zeile_der_sektion = -1
    schluessel_muster = re.compile(r"^\s*" + re.escape(schluessel) + r"\s*=")

    neuer_text = '{0} = "{1}"'.format(schluessel, str(wert).replace("\\", "\\\\")
                                      .replace('"', '\\"'))

    for index, zeile in enumerate(zeilen):
        gestutzt = zeile.strip()
        if gestutzt.startswith("[") and gestutzt.endswith("]"):
            if in_sektion:
                break
            in_sektion = (gestutzt == ziel)
            continue
        if not in_sektion:
            continue
        # Leerzeilen nicht mitzaehlen: ein fehlender Schluessel wird ans
        # Ende der Sektion gehaengt, und der gehoert zu den Eintraegen -
        # nicht hinter die Leerzeile, die den Abstand zur naechsten
        # Sektion haelt.
        if zeile.strip():
            letzte_zeile_der_sektion = index
        if schluessel_muster.match(zeile):
            if '"""' in zeile:
                raise ReviewError(
                    "Der Wert {0}.{1} ist mehrzeilig und wird hier nicht "
                    "geaendert - bitte von Hand in product.toml.".format(
                        sektion, schluessel))
            # Einrueckung, Spaltenausrichtung und einen etwaigen Kommentar
            # am Zeilenende erhalten - die Dateien sind durchgehend
            # ausgerichtet, das soll eine Aenderung nicht zerstoeren.
            kopf = re.match(r"^\s*" + re.escape(schluessel) + r"\s*=\s*",
                            zeile).group(0)
            rumpf = kopf + neuer_text.split("=", 1)[1].strip()
            kommentar = ""
            todo_weg = False
            if "#" in zeile:
                vor, _, nach = zeile.partition("#")
                # Ein '#' innerhalb des Werts ist kein Kommentar. Steht
                # eine ungerade Zahl Anfuehrungszeichen davor, sind wir
                # mitten in einer Zeichenkette.
                if vor.count('"') % 2 == 0:
                    if _todo_erledigt(nach, wert):
                        todo_weg = True
                    else:
                        # Den Kommentar in seiner Spalte belassen, solange
                        # der neue Wert dort noch hineinpasst - auch die
                        # Kommentare sind in diesen Dateien ausgerichtet.
                        luecke = max(len(vor) - len(rumpf), 3)
                        kommentar = " " * luecke + "#" + nach
            zeilen[index] = rumpf + kommentar
            if todo_weg:
                # Ein Merkposten von newproduct.py geht ueber mehrere
                # Zeilen: der erste steht hinter dem Wert, die Fortsetzung
                # in eigenen Kommentarzeilen darunter. Nur den Kopf zu
                # entfernen liesse den Rumpf stehen - und der behauptet
                # dann etwas, das nicht mehr stimmt, etwa "probe.py
                # konnte den Typ nicht erkennen" hinter einem gesetzten
                # Typ.
                while (index + 1 < len(zeilen)
                       and zeilen[index + 1].strip().startswith("#")
                       and not zeilen[index + 1].lstrip().startswith("# ---")):
                    del zeilen[index + 1]
            with io.open(pfad, "w", encoding="utf-8", newline="\n") as handle:
                handle.write("\n".join(zeilen) + "\n")
            return True

    if letzte_zeile_der_sektion >= 0:
        zeilen.insert(letzte_zeile_der_sektion + 1, neuer_text)
        with io.open(pfad, "w", encoding="utf-8", newline="\n") as handle:
            handle.write("\n".join(zeilen) + "\n")
        return True
    return False


def uebernehmen(product_id, werte, log=print):
    """
    Schreibt die bestaetigten Felder zurueck. werte ist ein Dictionary
    schluessel -> neuer Wert, wie es sammle() in "felder" beschreibt.
    """
    pfad = os.path.join(produkt_pfad(product_id), "product.toml")
    sektionen = {"name": "product", "description": "product",
                 "type": "source", "version": "source",
                 "displayName": "detect", "command": "install",
                 "targetBuild": "detect", "versionCommand": "detect",
                 "kb": "detect"}
    geaendert = 0
    vorher = lade_toml(product_id)
    for schluessel, wert in werte.items():
        sektion = sektionen.get(schluessel)
        if not sektion:
            continue
        bisher = vorher.get(sektion, {}).get(schluessel, "")
        if str(bisher) == str(wert):
            continue
        if setze_wert(pfad, sektion, schluessel, wert):
            log("  {0}.{1}: {2!r} -> {3!r}".format(sektion, schluessel, bisher, wert))
            geaendert += 1
    return geaendert


# ---------------------------------------------------------------------
# Ausgabe fuer den kopflosen Betrieb
# ---------------------------------------------------------------------

STUFEN_TEXT = {FEHLER: "FEHLER ", WARNUNG: "WARNUNG", HINWEIS: "Hinweis"}


def protokolliere(review, log=print):
    """Schreibt die Befunde ins Protokoll - fuer --cli und das Panel."""
    for befund in review.get("befunde", []):
        log("  " + STUFEN_TEXT[befund["stufe"]] + ": " + befund["text"])
