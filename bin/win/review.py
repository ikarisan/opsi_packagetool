#!/usr/bin/env python3
"""
review.py - vergleicht das Ergebnis der Analyse mit dem, was in
product.toml steht, und benennt die Folgen.

Bewusst ohne jede Oberflaeche: die Auswertung wird von der grafischen
Ansicht UND vom kopflosen Betrieb benutzt. Ein Fenster gibt es nur in
panel_review.py; im --cli-Betrieb landen dieselben Befunde im Protokoll.
Sonst haette man eine Pruefung, die nur beim Klicken greift.

Beim Aktualisieren aendert sich meist mehr als die Version. Interessant
sind die Aenderungen mit Folgen:

  * Installertyp gewechselt  -> source.type muss angepasst werden
  * Feature entfallen        -> addLocal verweist ins Leere
  * ProductCode geaendert    -> kein In-Place-Upgrade
  * ProductName geaendert    -> detect.displayName greift womoeglich nicht
"""

import copy
import io
import json
import os
import re
import shutil
import sys
import tempfile
from fractions import Fraction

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

# Grenzen fuer das Verkleinern eines Produktbildes, siehe
# scale_factor(). Tk zoomt erst hoch und tastet dann unter; ohne
# Deckel entstuende bei krummen Kantenlaengen ein absurdes Zwischenbild.
MAX_ZOOM = 8
MAX_INTERMEDIATE_EDGE = 8192

# Stufen, nach Dringlichkeit
ERROR = "fehler"
WARNING = "warnung"
NOTE = "hinweis"


class ReviewError(Exception):
    pass


# ---------------------------------------------------------------------
# Lesen
# ---------------------------------------------------------------------

def product_path(product_id):
    return os.path.join(ROOT, "products", product_id)


def load_toml(product_id):
    path = os.path.join(product_path(product_id), "product.toml")
    if not os.path.isfile(path) or tomllib is None:
        return {}
    try:
        with open(path, "rb") as handle:
            return tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def load_probe(product_id):
    """Die aktuelle probe.json - vor einem erneuten Analysieren aufrufen."""
    path = os.path.join(product_path(product_id), "probe.json")
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------------
# Auswertung
# ---------------------------------------------------------------------

def _pattern_matches(pattern, name):
    """
    Prueft, ob detect.displayName noch auf den Namen passt.

    Die Zerlegung des Musters kommt aus generate.py - dieselbe Funktion,
    die beim Bauen $DetectNeedle$ und $DetectMatchMode$ setzt. Nur so
    prueft dies wirklich das, was auf dem Client geschieht; eine zweite,
    eigene Auslegung waere ein Fehler, der erst auf dem Client auffiele.
    """
    if not pattern or not name:
        return True
    path = BUILD_DIR
    if path not in sys.path:
        sys.path.insert(0, path)
    try:
        import generate
        core, mode = generate.split_display_name(pattern)
    except Exception:  # noqa: BLE001 - ohne Bauwerkzeug keine Aussage
        return True
    core, name = core.lower(), name.lower()
    if not core:
        return True
    if mode == "contains":
        return core in name
    if mode == "prefix":
        return name.startswith(core)
    return name == core


# ---------------------------------------------------------------------
# Der Feldkatalog
# ---------------------------------------------------------------------
#
# Die einzige Beschreibung dessen, was im Bestaetigungsfenster steht.
# Sie wird an drei Stellen gebraucht - collect() baut die Liste daraus,
# die Oberflaeche waehlt danach ihr Bedienelement, und apply()
# schlaegt Sektion und Art darin nach. Frueher stand das doppelt da,
# einmal als Liste in collect() und einmal als Dictionary in
# apply(); ein neues Feld brauchte beide, und wer nur eines
# aenderte, bekam ein Feld, das sich anzeigen aber nicht speichern liess.
#
# schluessel    der Name in product.toml
# sektion       die Tabelle, in der er steht
# art           text | mehrzeilig | auswahl | zahl | ganzzahl |
#               zahlenliste | liste | zeilen | features | aufgaben |
#               setuptyp | umgebung | ja_nein_leer | datei
#               "mehrzeilig" ist ein Text ueber mehrere Zeilen (advice),
#               "zahl" eine ganze Zahl groesser null, "ganzzahl" eine
#               beliebige ganze Zahl (Bereich optional ueber "bereich"),
#               "zahlenliste" ganze Zahlen mit Komma - leer heisst: der
#               Eintrag entfaellt und die Vorgabe des Bauwerkzeugs gilt.
#               "umgebung" ist eine Tabelle NAME = "Wert", im Fenster
#               eine Zeile je Variable.
#               "liste" trennt mit Komma, "zeilen" mit Zeilenumbruch - fuer
#               Eintraege, die selbst ein Komma enthalten koennen
#               (INSTALLDIR="C:\A,B"). "features" ist eine Liste, die das
#               Fenster als Auswahl aus probe.json zeigt; "aufgaben"
#               ebenso, mit TASKS_DEFAULT als drittem Zustand;
#               "setuptyp" ist einer der Setup-Typen oder TASKS_DEFAULT.
# gruppe        Registerkarte im Fenster; die Reihenfolge steht in GRUPPEN
# aus_probe     optional: Feld aus probe.json, das einspringt, solange in
#               product.toml nichts steht
# form          optional: eine inhaltliche Regel ueber die Art hinaus,
#               siehe check_field_value()
# werte         optional bei "auswahl": die festen Moeglichkeiten. Ohne
#               sie bietet die Auswahl die Installertypen an.
# bereich       optional bei "ganzzahl": (kleinster, groesster) Wert
# hoehe         optional bei "mehrzeilig": sichtbare Zeilen im Fenster
# nur_bei_typ   optional: Tupel von Installertypen, bei denen das Feld zu
#               sehen ist
# nur_bei_regel optional: dasselbe, aber aus der Typtabelle abgeleitet -
#               (schluessel, wert) fuer installer_types_with(), oder ein Tupel
#               mehrerer solcher Paare, von denen eines genuegt. Ein neuer
#               Typ mit derselben Eigenschaft erscheint damit von selbst.

# Die Auswahl fuer ja_nein_leer. Bewusst dreiwertig und keine
# Ankreuzflaeche: [uninstall] possible kennt drei Zustaende - nicht
# gesetzt (dann entscheidet der Installertyp), ja, nein. Eine
# Ankreuzflaeche koennte den ersten nicht ausdruecken und schriebe
# stillschweigend false, wo gar nichts stehen sollte.
DEFAULT = "(Vorgabe des Installertyps)"
YES_NO = (DEFAULT, "ja", "nein")

# Die Aufgaben eines Inno-Setups kennen ebenfalls drei Zustaende, und
# zwei davon saehen als Liste gleich aus: [install] tasks fehlt (der
# Installer entscheidet) und tasks = [] (ausdruecklich keine). Im Fenster
# steht fuer den ersten dieser Text, fuer den zweiten ein leeres Feld.
TASKS_DEFAULT = "(Vorgabe des Installers)"

# Die Registerkarten des Bestaetigungsfensters, in dieser Reihenfolge.
# Weitgehend die Sektionen der product.toml - nur die kleinsten sind
# zusammengelegt, damit keine Karte mit zwei Feldern entsteht: [product]
# und [source] bilden zusammen "Produkt", [uninstall] und [cleanup]
# zusammen "Deinstallation" (Aufraeumen heisst hier: was der Deinstaller
# stehen laesst).
#
# "Herkunft" ist davon abgetrennt: woher die Datei kommt (url, urlPage,
# urlRegex, urlPick, urlUnpack) und woher die Herstellerversion (check*). Zusammen
# mit den uebrigen Produktfeldern und der Bildvorschau wuerde die Karte
# Produkt sonst hoeher als ein 800 Punkte hoher Bildschirm.
#
# [install] ist dagegen geteilt. Was den Installeraufruf bildet, hat eine
# eigene Karte samt Vorschau der fertigen Zeile. Zusammen mit den
# uebrigen Installationsfeldern haette diese eine Karte das ganze Fenster
# ueber die Bildschirmhoehe gehoben - es ist so hoch wie seine hoechste
# Karte. Sie ist auch die einzige, die ganz verschwinden darf: bei einem
# Typ ohne Installeraufruf (files) steht darauf nichts.
GROUPS = ("Produkt", "Herkunft", "Erkennung", "Installeraufruf", "Properties", "Installation",
           "Vorbereitung", "Nach der Installation", "Nachbereitung", "Deinstallation")

# Die Erkennungswege - dieselben wie DETECT_MODES in generate.py; ein Test
# haelt beide gleich. Hier als Abschrift, weil der Katalog beim Laden des
# Moduls feststehen muss und generate.py nur bei Bedarf geladen wird.
DETECT_ROUTES = ("", "osbuild", "kb", "package", "bios")

# Die Mouse-Over-Texte der Download-Felder - im Bestaetigungsfenster und
# im Dialog "Download-Adresse einrichten". Ohne sie weiss niemand, was in
# urlRegex gehoert; deshalb je ein Beispiel fuer jede der drei Bauarten.
URL_TIPS = {
    "url": ("Die feste Adresse der Installerdatei für „Von URL laden“.\n\n"
            "Enthält sie eine Versionsnummer (…/v8.9.8/npp.8.9.8.Installer.x64.msi), "
            "veraltet sie mit dem nächsten Release, und es wird still die alte "
            "Datei geladen. Dann besser urlRegex setzen - ist er gesetzt, wird "
            "diese Adresse nicht mehr benutzt."),
    "urlPage": ("Die Seite, auf der die aktuelle Download-Adresse steht.\n\n"
                "Leer = dieselbe Antwort wie checkUrl, also keine zusätzliche "
                "Anfrage - richtig bei GitHub, wo die Releases-API die Adressen "
                "gleich mitliefert.\n\n"
                "Sonst eine Downloadseite, z. B. https://www.python.org/downloads/windows/\n"
                "{version} steht für die Herstellerversion aus der Prüfung, z. B. "
                "https://cdn.zabbix.com/zabbix/binaries/stable/7.4/{version}/"),
    "urlRegex": ("Ein regulärer Ausdruck, der die Adresse aus der Seite liest. "
                 "Die erste Klammergruppe ist die Adresse.\n\n"
                 "GitHub (urlPage leer):\n"
                 r'  "browser_download_url":\s*"([^"]*/npp\.[\d.]+\.Installer\.x64\.msi)"'
                 "\n"
                 "Downloadseite:\n"
                 r'  href="([^"]*python-3\.13\.\d+-amd64\.exe)"'
                 "\n\n"
                 "Relative Adressen und &amp; werden aufgelöst. Ausprobieren: "
                 "Produkt → Download-Adresse einrichten … → „Seite holen“ - "
                 "das Ergebnis erscheint beim Tippen."),
    "urlPick": ("Welcher Treffer gilt, wenn der Ausdruck mehrere findet.\n\n"
                "first (Vorgabe): der erste auf der Seite.\n"
                "highest: der mit der höchsten Versionsnummer - für Seiten, die "
                "alle Versionen auflisten, wie python.org/downloads/windows."),
    "checkPick": ("Welcher Treffer von checkRegex gilt, wenn der Ausdruck "
                  "mehrere findet.\n\n"
                  "first (Vorgabe): der erste in der Antwort.\n"
                  "highest: der mit der h\u00f6chsten Versionsnummer - f\u00fcr "
                  "Verzeichnislisten des Herstellers. Die sind nach Zeichen "
                  "sortiert (7.4.1, 7.4.10, 7.4.16, 7.4.2), die neueste Fassung "
                  "steht dort weder vorn noch hinten.\n\n"
                  "Beispiel:\n"
                  "checkUrl   = https://cdn.zabbix.com/zabbix/binaries/stable/7.4/\n"
                  "checkRegex = href=\"(7\\.4\\.\\d+)/\"\n"
                  "checkPick  = highest"),
    "urlUnpack": ("Nur wenn die Adresse ein ZIP-Archiv liefert, in dem der "
                  "Installer steckt: welche Datei daraus genommen wird.\n\n"
                  "Leer (Vorgabe): die einzige Datei im Archiv mit der Endung "
                  "des Installers - eine .msi, wenn [source] installer auf .msi "
                  "endet. Das genügt fast immer.\n\n"
                  "Liegen mehrere solche Dateien im Archiv, ein regulärer "
                  "Ausdruck, der nur auf den Pfad der gewünschten passt, z. B.\n"
                  r"  x64\.msi$" "\n\n"
                  "„Von URL laden“ nennt im Protokoll, was ausgepackt wurde - "
                  "und bei mehreren Kandidaten alle."),
}

FIELDS = (
    {"key": "name", "section": "product", "kind": "text",
     "group": "Produkt", "label": "Anzeigename",
     "from_probe": "product_name"},
    {"key": "description", "section": "product", "kind": "text",
     "group": "Produkt", "label": "Beschreibung"},
    # In opsi der "Hinweis" zum Produkt. Oft mehrzeilig ("""...""") -
    # set_value() ersetzt dann den ganzen Block.
    {"key": "advice", "section": "product", "kind": "mehrzeilig",
     "group": "Produkt", "label": "Hinweis", "height": 3},
    # Das Bild, das opsi-script waehrend der Installation am Client
    # zeigt. Bis hierher war es das einzige Feld, das nur von Hand ging -
    # Datei ins Produktverzeichnis legen, Namen eintippen, und ob es
    # taugt sah man erst auf einem Client. Entsprechend war es in allen
    # Produkten leer.
    {"key": "icon", "section": "product", "kind": "datei",
     "group": "Produkt", "label": "Bild im Installationsfenster"},

    {"key": "type", "section": "source", "kind": "auswahl",
     "group": "Produkt", "label": "Installertyp",
     "from_probe": "detected_type"},
    {"key": "version", "section": "source", "kind": "text",
     "group": "Produkt", "label": "Version (leer = aus der Datei)"},
    {"key": "url", "section": "source", "kind": "text",
     "group": "Herkunft", "label": "Download-Adresse (fest)",
     "form": "url", "only_on_rule": ("needs_installer", True),
     "tip": URL_TIPS["url"]},
    # Die Adresse ermitteln statt fest hinterlegen - fuer Adressen mit
    # Versionsnummer. Ausprobieren laesst sich das im Dialog "Download-
    # Adresse einrichten"; hier stehen die Felder, damit man sieht, was
    # gilt.
    {"key": "urlPage", "section": "source", "kind": "text",
     "group": "Herkunft", "label": "Download: Seite (leer = Antwort von checkUrl)",
     "only_on_rule": ("needs_installer", True), "tip": URL_TIPS["urlPage"]},
    {"key": "urlRegex", "section": "source", "kind": "text",
     "group": "Herkunft", "label": "Download: Ausdruck, Gruppe 1 = Adresse",
     "only_on_rule": ("needs_installer", True), "tip": URL_TIPS["urlRegex"]},
    {"key": "urlPick", "section": "source", "kind": "auswahl",
     "values": ("", "first", "highest"),
     "group": "Herkunft", "label": "Download: bei mehreren Treffern (leer = first)",
     "only_on_rule": ("needs_installer", True), "tip": URL_TIPS["urlPick"]},
    # Der Installer steckt in einem ZIP-Archiv - siehe archive.py.
    {"key": "urlUnpack", "section": "source", "kind": "text",
     "group": "Herkunft", "label": "Download: Datei im ZIP-Archiv (leer = die einzige passende)",
     "only_on_rule": ("needs_installer", True), "tip": URL_TIPS["urlUnpack"]},
    # Die Versionspruefung. Getrennt von der Download-Adresse, weil beide
    # selten dieselbe sind: geladen wird die Datei, gefragt wird eine
    # Auskunft. Wo die Adresse herkommt, steht in docs/pakete-erstellen.md; der Menuepunkt
    # "Pruefadresse suchen" traegt sie ein.
    {"key": "checkUrl", "section": "source", "kind": "text",
     "group": "Herkunft", "label": "Versionspruefung: Adresse",
     "form": "url"},
    {"key": "checkJson", "section": "source", "kind": "text",
     "group": "Herkunft",
     "label": "Versionspruefung: Feld im JSON (leer = Rohtext)"},
    {"key": "checkXml", "section": "source", "kind": "text",
     "group": "Herkunft",
     "label": "Versionspruefung: Pfad im XML (statt checkJson)"},
    {"key": "checkRegex", "section": "source", "kind": "text",
     "group": "Herkunft",
     "label": "Versionspruefung: Ausdruck, Gruppe 1 zaehlt"},
    {"key": "checkReplace", "section": "source", "kind": "text",
     "group": "Herkunft",
     "label": "Versionspruefung: Ersatz, \\1 und \\2 wie bei re.sub"},
    {"key": "checkPick", "section": "source", "kind": "auswahl",
     "values": ("", "first", "highest"),
     "group": "Herkunft",
     "label": "Versionspruefung: bei mehreren Treffern (leer = first)",
     "tip": URL_TIPS["checkPick"]},
    {"key": "version", "section": "package", "kind": "zahl",
     "group": "Produkt", "label": "Paketversion"},
    # opsi erlaubt -100 bis 100; hoeher wird frueher installiert.
    {"key": "priority", "section": "product", "kind": "ganzzahl",
     "group": "Produkt", "label": "Prioritaet (-100 bis 100)",
     "area": (-100, 100)},
    {"key": "licenseRequired", "section": "product",
     "kind": "ja_nein_leer", "group": "Produkt",
     "label": "Lizenz erforderlich"},
    {"key": "min_os_build", "section": "product", "kind": "text",
     "group": "Produkt", "form": "buildnummer",
     "label": "Mindest-Windows-Build (leer = keine Pruefung)"},
    # Typabhaengige Felder stehen IMMER im Katalog, auch wenn der Typ
    # gerade ein anderer ist - nur_bei_typ sagt der Oberflaeche, wann sie
    # zu sehen sind.
    #
    # Der Grund ist ein Fehler, der genau hier steckte: die Feldliste
    # entsteht, bevor das Fenster aufgeht. Wer den Installertyp im
    # Fenster erst auf "generic" setzt, bekam das Feld fuer den
    # Installationsbefehl nicht zu sehen - es haette schon vorher da sein
    # muessen. Der Bau brach danach ab ("muss [install] command gesetzt
    # sein"), und das Feld erschien erst beim naechsten Analysieren. Bei
    # probe.py-Ergebnissen ohne erkannten Typ ist das der Normalfall.
    {"key": "command", "section": "install", "kind": "text",
     "group": "Installeraufruf", "label": "Installationsbefehl",
     "only_on_installer_type": ("generic",)},

    {"key": "displayName", "section": "detect", "kind": "text",
     "group": "Erkennung", "label": "Erkennungsmuster"},
    # Alternative zum Erkennungsmuster, nicht typgebunden: manche
    # Produkte hinterlassen keinen Uninstall-Eintrag, ihre Version laesst
    # sich aber abfragen. Steht immer im Fenster, damit sichtbar ist,
    # dass es diesen Weg gibt.
    {"key": "exePath", "section": "detect", "kind": "text",
     "group": "Erkennung",
     "label": "Programmdatei (Rueckfallebene)"},
    {"key": "msiProductCode", "section": "detect", "kind": "text",
     "group": "Erkennung", "form": "guid",
     "label": "MSI-ProductCode (leer = aus der Datei)",
     "only_on_rule": ("platzhalter", "msi_properties")},
    {"key": "mode", "section": "detect", "kind": "auswahl",
     "group": "Erkennung", "values": DETECT_ROUTES,
     "label": "Erkennungsweg (leer = automatisch)"},
    {"key": "versionCommand", "section": "detect", "kind": "text",
     "group": "Erkennung",
     "label": "Versionsbefehl (statt Erkennungsmuster)"},
    # Der Zielwert ist der Angelpunkt der Nachpruefung - ein Zahlendreher
    # faellt sonst erst auf dem Client auf, und zwar nach dem Neustart.
    {"key": "targetBuild", "section": "detect", "kind": "text",
     "group": "Erkennung",
     "label": "Ziel-Buildnummer (z. B. 26200.9168)",
     "only_on_rule": ("detect_mode", "osbuild")},
    # Die Alternative dazu, und fuer jedes .msu ausser dem
    # Kumulativupdate der richtige Weg: ein .NET-Rollup, ein
    # Servicing-Stack-Update oder die Defender-Plattform aendern die
    # Windows-Buildnummer nicht.
    {"key": "kb", "section": "detect", "kind": "text",
     "group": "Erkennung",
     "label": "KB-Nummer (statt Ziel-Buildnummer)",
     "only_on_rule": ("detect_mode", "osbuild")},
    {"key": "packageName", "section": "detect", "kind": "text",
     "group": "Erkennung",
     "label": "CBS-Paketidentität (aus MSU-Metadaten)",
        "only_on_installer_type": ("msu",),
     "only_on_rule": ("detect_mode", "package")},

    # Die drei Felder, die den Installeraufruf verlaengern. Sie greifen zu
    # verschiedenen Zeitpunkten und bei verschiedenen Typen - deshalb
    # jedes mit eigener Regel aus der Typtabelle und nicht mit einer
    # Typliste von Hand:
    #
    #   msiProperties  beim Bauen fest in den Aufruf, nur wo die Vorlage
    #                  den Platzhalter {msi_properties} hat
    #   addLocal       Vorgabe der Property "features"; am Client zu
    #                  ADDLOCAL= (MSI) bzw. /COMPONENTS= (Inno)
    #   args           am Client unveraendert ans Ende gehaengt
    #
    # Bei jedem anderen Typ wirkt der Wert nicht, und das Fenster blendet
    # das Feld aus. Was die drei zusammen ergeben, zeigt die Vorschau auf
    # derselben Karte - siehe preview_call().
    {"key": "msiProperties", "section": "install", "kind": "zeilen",
     "group": "Installeraufruf",
     "label": "MSI-Eigenschaften (je Zeile NAME=Wert)",
     "form": "msi_eigenschaft",
     "only_on_rule": ("platzhalter", "msi_properties")},
    # Nur Inno: die Setup-Typen, die der jeweilige Installer anbietet -
    # gelesen aus der Datei, nie fest vorgegeben. Vorgabe der Property
    # "setup_type", am Client zu /TYPE= - siehe resolve_setup_type().
    {"key": "transform", "section": "source", "kind": "text",
     "group": "Installeraufruf",
     "label": "Transform-Datei (.mst, relativ zum Produkt)",
     "only_on_rule": ("runtime_args", "transform")},
    {"key": "setupType", "section": "install", "kind": "setuptyp",
     "group": "Installeraufruf", "label": "Setup-Typ",
     "only_on_rule": ("runtime_args", "setuptype")},
    {"key": "addLocal", "section": "install", "kind": "features",
     "group": "Installeraufruf",
     "label": "Features (leer = Standardumfang)",
     "only_on_rule": (("runtime_args", "addlocal"),
                       ("runtime_args", "components"))},
    # Nur Inno: Verknuepfungen, Kontextmenue, PATH ... Die Vorgabe der
    # Property "tasks", am Client zu /TASKS= - siehe resolve_tasks() in
    # generate.py.
    {"key": "tasks", "section": "install", "kind": "aufgaben",
     "group": "Installeraufruf", "label": "Aufgaben",
     "only_on_rule": ("runtime_args", "tasks")},
    {"key": "args", "section": "install", "kind": "text",
     "group": "Installeraufruf", "label": "Zusaetzliche Argumente",
     "form": "argumente",
     "only_on_rule": ("runtime_args", "extra")},
    # Argumente mit Werten aus eigenen Properties - je Zeile eine Einheit,
    # die bei leerer Property ganz entfaellt. Siehe property_arg_entries()
    # in generate.py; die Properties selbst stehen als [[property]] in der
    # Datei.
    {"key": "property_args", "section": "install", "kind": "zeilen",
     "group": "Installeraufruf",
     "label": "Argumente aus Properties (je Zeile, z. B. SERVER=\"{property:name}\")",
     "form": "property_args",
     "only_on_rule": ("runtime_args", "extra")},
    # Umgebungsvariablen nur fuer den Installer - er laeuft dann ueber
    # cmd.exe, siehe environment_entries() in generate.py. Nicht bei
    # Typen, deren Arbeit ein Dienst erledigt (MSI, MSU).
    {"key": "environment", "section": "install", "kind": "umgebung",
     "group": "Installeraufruf",
     "label": "Umgebungsvariablen (je Zeile NAME=Wert)",
     "only_on_rule": ("environment", True)},

    {"key": "blockingProcesses", "section": "install", "kind": "liste",
     "group": "Installation",
     "label": "Verhindern die Installation"},
    # Zwei verschiedene Listen, absichtlich getrennt: die obere
    # verhindert die Installation, diese hier nur den automatischen
    # Neustart danach. Sie ist typunabhaengig - ein Dell-BIOS profitiert
    # davon genauso wie ein Windows-Update.
    {"key": "rebootBlockingProcesses", "section": "install",
     "kind": "liste", "group": "Installation",
     "label": "Verhindern den automatischen Neustart (Vorgabe)"},
    {"key": "minSpaceMB", "section": "install", "kind": "zahl",
     "group": "Installation", "label": "Freier Platz noetig (MB)"},
    {"key": "exitCodesOk", "section": "install", "kind": "zahlenliste",
     "group": "Installation",
     "label": "Erfolgreiche Exitcodes (leer = 0, 3010, 1641)"},
    # Nicht dasselbe wie [uninstall] possible, auch wenn es sich aehnlich
    # liest. Hier geht es allein um die AKTUALISIERUNG: soll die
    # Vorversion vorher weichen oder darf der Installer darueber? Edge
    # wechselt mit jeder Ausgabe den ProductCode, weshalb das Framework
    # sonst jedes Mal zuerst entfernt - unnoetig, und der msiexec-Aufruf
    # zum Deinstallieren soll trotzdem erhalten bleiben.
    {"key": "overinstall", "section": "install", "kind": "ja_nein_leer",
     "group": "Installation",
     "label": "Beim Aktualisieren ueberinstallieren"},

    # Nicht jedes Produkt laesst sich entfernen. Wichtiger als die
    # Deinstallation ist dabei das AKTUALISIEREN: ohne diese Angabe will
    # das Framework zuerst die Vorversion entfernen, findet keinen Weg
    # und bricht ab - das Update scheitert an einem Schritt, den es gar
    # nicht braucht.
    {"key": "possible", "section": "uninstall", "kind": "ja_nein_leer",
     "group": "Deinstallation", "label": "Laesst sich deinstallieren"},
    {"key": "note", "section": "uninstall", "kind": "text",
     "group": "Deinstallation",
     "label": "Begruendung, wenn nicht"},
    {"key": "command", "section": "uninstall", "kind": "text",
     "group": "Deinstallation",
     "label": "Eigener Deinstallationsbefehl"},

    {"key": "paths", "section": "cleanup", "kind": "zeilen",
     "group": "Deinstallation",
     "label": "Reste, die der Deinstaller stehen laesst"},
    # Zeilen statt Komma: ein Registry-Schluessel darf ein Komma enthalten.
    {"key": "registry", "section": "cleanup", "kind": "zeilen",
     "group": "Deinstallation",
     "label": "Registry-Reste (je Zeile ein Schluessel)"},

    {"key": "services", "section": "post", "kind": "liste",
     "group": "Nach der Installation",
     "label": "Dienste abschalten (Selbstaktualisierung)"},
    {"key": "tasks", "section": "post", "kind": "liste",
     "group": "Nach der Installation",
     "label": "Geplante Aufgaben abschalten"},
    {"key": "icon_name", "section": "post", "kind": "text",
     "group": "Nach der Installation",
     "label": "Desktop-Verknuepfung: Name"},
    {"key": "icon_target", "section": "post", "kind": "text",
     "group": "Nach der Installation",
     "label": "Desktop-Verknuepfung: Ziel"},
    {"key": "icon_working_dir", "section": "post", "kind": "text",
     "group": "Nach der Installation",
     "label": "Desktop-Verknuepfung: Arbeitsverzeichnis"},
    {"key": "payload_target", "section": "post", "kind": "text",
     "group": "Nach der Installation",
     "label": "Ziel fuer payload/ (Altform, nicht mit [[payload]])"},
)


def field_id(field):
    """
    Der Name, unter dem ein Feld zwischen Auswertung und Oberflaeche
    gehandelt wird.

    Sektion und Schluessel zusammen, nicht der Schluessel allein:
    [install] command und [uninstall] command heissen beide "command"
    und wuerden einander im Fenster ueberschreiben.
    """
    return field["section"] + "." + field["key"]


def catalog_field(tag):
    for field in FIELDS:
        if field_id(field) == tag:
            return field
    return None


def as_text(kind, value):
    """
    Der Wert, wie er im Fenster steht.

    Anzeige und Vergleich muessen denselben Text benutzen, sonst sieht
    jedes Oeffnen nach einer Aenderung aus: in product.toml ist
    blockingProcesses eine Liste, im Fenster "OUTLOOK, WINWORD".
    """
    if kind == "setuptyp":
        return str(value).strip() if value not in (None, "") else TASKS_DEFAULT
    if kind == "aufgaben":
        if value is None:
            return TASKS_DEFAULT
        return ", ".join(str(x) for x in value) if isinstance(value, (list, tuple)) \
            else str(value)
    if kind in ("liste", "features"):
        if isinstance(value, (list, tuple)):
            return ", ".join(str(x) for x in value)
        return str(value or "")
    if kind == "zeilen":
        if isinstance(value, (list, tuple)):
            return "\n".join(str(x) for x in value)
        return str(value or "")
    if kind == "zahlenliste":
        if isinstance(value, (list, tuple)):
            return ", ".join(str(x) for x in value)
        return "" if value is None else str(value)
    if kind == "umgebung":
        if isinstance(value, dict):
            return "\n".join("{0}={1}".format(n, w) for n, w in value.items())
        return str(value or "")
    if kind == "ja_nein_leer":
        if value is True:
            return "ja"
        if value is False:
            return "nein"
        return DEFAULT if value is None else repr(value)
    if value is None:
        return ""
    return str(value)


def from_text(kind, text):
    """
    Umgekehrt: was aus dem Fenster kommt, als Python-Wert. None heisst
    "der Eintrag gehoert aus der Datei entfernt".
    """
    text = (text or "").strip()
    if kind == "setuptyp":
        return None if text in ("", TASKS_DEFAULT) else text
    if kind == "aufgaben":
        if text == TASKS_DEFAULT:
            return None
        return [part.strip() for part in text.split(",") if part.strip()]
    if kind in ("liste", "features"):
        return [part.strip() for part in text.split(",") if part.strip()]
    if kind == "zeilen":
        return [part.strip() for part in text.splitlines() if part.strip()]
    if kind == "zahlenliste":
        parts = [part.strip() for part in text.split(",") if part.strip()]
        return [int(part) for part in parts] if parts else None
    if kind == "ganzzahl":
        return int(text) if text else None
    if kind == "umgebung":
        # Nur am ersten "=" trennen: der Wert darf selbst eines enthalten.
        # Leerzeichen um den Namen fallen weg, im Wert bleiben sie.
        env = {}
        for line in text.splitlines():
            if line.strip():
                name, _same, value = line.partition("=")
                env[name.strip()] = value
        return env
    if kind == "ja_nein_leer":
        if text == "ja":
            return True
        if text == "nein":
            return False
        if text in ("", DEFAULT):
            return None
        raise ReviewError("Erwartet werden ja, nein oder die Vorgabe, nicht " + repr(text))
    if kind == "zahl":
        return int(text) if text else None
    return text


def check_field_value(field, text):
    """
    Klartextfehler oder "" - dasselbe Muster wie check() in
    msuimport.py.

    Als reine Funktion, damit sie sich testen laesst und im kopflosen
    Betrieb dieselbe Regel gilt wie im Fenster.
    """
    text = (text or "").strip()
    kind = field.get("kind", "text")
    if kind == "zahl" and text:
        if not text.isdigit() or int(text) <= 0:
            return ("{0}: '{1}' ist keine Zahl. Erwartet wird eine ganze "
                    "Zahl groesser null, oder nichts.".format(
                        field["label"], text))
    if kind == "ganzzahl" and text:
        if not re.fullmatch(r"-?\d+", text):
            return ("{0}: '{1}' ist keine ganze Zahl.".format(
                field["label"], text))
        area = field.get("area")
        if area and not area[0] <= int(text) <= area[1]:
            return ("{0}: {1} liegt nicht zwischen {2} und {3}.".format(
                field["label"], text, area[0], area[1]))
    if kind == "zahlenliste":
        for part in text.split(","):
            if part.strip() and not re.fullmatch(r"-?\d+", part.strip()):
                return ("{0}: '{1}' ist keine ganze Zahl. Erwartet werden "
                        "Zahlen mit Komma, z. B. 0, 3010.".format(
                            field["label"], part.strip()))
    if field.get("key") in ("source.urlRegex", "source.urlUnpack") and text:
        # Ein kaputter Ausdruck fiele sonst erst beim naechsten "Von URL
        # laden" auf - als Fehler mitten im Lauf.
        try:
            re.compile(text)
        except re.error as exc:
            return "{0}: kein gueltiger Ausdruck ({1}).".format(field["label"], exc)
    if kind == "auswahl" and field.get("values") is not None \
            and text not in field["values"]:
        return "{0}: '{1}' ist keine der Moeglichkeiten {2}.".format(
            field["label"], text,
            ", ".join(w or '""' for w in field["values"]))
    if kind == "ja_nein_leer" and text not in YES_NO:
        return "{0}: '{1}' ist keine der Moeglichkeiten {2}.".format(
            field["label"], text, ", ".join(YES_NO))
    if kind == "datei" and text:
        allowed = icon_extensions()
        if allowed and not text.lower().endswith(allowed):
            return ("{0}: '{1}' hat keine der moeglichen Endungen {2}."
                    .format(field["label"], text, ", ".join(allowed)))
    if kind == "umgebung" and text:
        error = _check_env(text)
        if error:
            return "{0}: {1}".format(field["label"], error)
    form = field.get("form", "")
    if form == "guid" and text and not re.fullmatch(
            r"\{[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-"
            r"[0-9A-Fa-f]{12}\}", text):
        return ("{0}: '{1}' hat nicht die Form "
                "{{XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX}}.".format(
                    field["label"], text))
    if form == "buildnummer" and text and not re.fullmatch(r"\d+(\.\d+)*", text):
        return ("{0}: '{1}' ist keine Buildnummer, z. B. 19045 oder "
                "26100.4061.".format(field["label"], text))
    if form == "url" and text and not re.match(r"https?://", text):
        return ("{0}: '{1}' beginnt nicht mit http:// oder https://.".format(
            field["label"], text))
    if form == "msi_eigenschaft":
        for entry in from_text("zeilen", text):
            error = _check_msi_property(entry)
            if error:
                return "{0}: {1}".format(field["label"], error)
    if form == "argumente" and "{property:" in text:
        return ("{0}: {{property:...}} wirkt hier nicht - solche Argumente "
                "gehoeren in 'Argumente aus Properties'.".format(field["label"]))
    if form == "argumente" and re.search(r"\$\w+\$", text):
        return ("{0}: etwas der Form $Name$ ersetzt opsi-script am Client nicht. "
                "Eigene Properties gehoeren als {{property:name}} in 'Argumente aus "
                "Properties'.".format(field["label"]))
    if form == "property_args" and text:
        error = _check_property_args(text)
        if error:
            return "{0}: {1}".format(field["label"], error)
    if form == "argumente" and '"' in text and "'" in text:
        # Dieselbe Grenze wie o_str() in generate.py, nur frueher: dort
        # bricht der Bau ab, lange nachdem das Fenster zu ist.
        return ("{0}: enthaelt einfache UND doppelte Anfuehrungszeichen. "
                "opsi-script kann einen solchen Wert nicht darstellen - bitte "
                "nur eine der beiden Sorten verwenden.".format(
                    field["label"]))
    return ""


# Name einer MSI-Eigenschaft. Windows Installer uebernimmt von der
# Kommandozeile nur OEFFENTLICHE Eigenschaften, und oeffentlich ist eine
# Eigenschaft genau dann, wenn ihr Name keine Kleinbuchstaben enthaelt.
_MSI_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*")


def _check_msi_property(entry):
    """
    Klartextfehler fuer einen Eintrag aus msiProperties, oder "".

    Jede dieser Regeln steht fuer einen Aufruf, der sich bauen laesst und
    am Client still etwas anderes tut als gemeint.
    """
    if entry.startswith("/"):
        return ("'{0}' ist ein Schalter, keine Eigenschaft. Schalter gehoeren "
                "in 'Zusaetzliche Argumente'.".format(entry))
    name, same, value = entry.partition("=")
    if not same or not _MSI_NAME.fullmatch(name):
        return ("'{0}' hat nicht die Form NAME=Wert, z. B. ALLUSERS=1."
                .format(entry))
    if name != name.upper():
        return ("'{0}': msiexec uebernimmt von der Kommandozeile nur "
                "oeffentliche Eigenschaften, und deren Name ist durchgehend "
                "grossgeschrieben. '{1}' wuerde still verworfen - gemeint "
                "ist vermutlich {2}.".format(entry, name, name.upper()))
    if name.upper() == "ADDLOCAL":
        return ("ADDLOCAL gehoert nicht hierher, sondern ins Feld Features. "
                "Nur von dort wird es zur Property 'features', die sich je "
                "Client aendern laesst; hier stuende es ein zweites Mal im "
                "Aufruf.")
    if name.upper() == "TRANSFORMS":
        return ("TRANSFORMS gehoert nicht hierher: das Framework setzt es "
                "selbst aus [source] transform.")
    if "'" in value or "$" in value:
        return ("'{0}': einfache Anfuehrungszeichen und '$' sind in einer "
                "MSI-Eigenschaft nicht moeglich. Der Aufruf steht in "
                "opsi-script in einer Zeichenkette, die das eine als Ende "
                "und das andere als Variable liest.".format(entry))
    if re.search(r"\s", value) and not (len(value) >= 2 and value[0] == value[-1] == '"'):
        return ("'{0}': ein Wert mit Leerzeichen gehoert in doppelte "
                "Anfuehrungszeichen, sonst liest msiexec nur den Teil bis zum "
                "ersten Leerzeichen: {1}=\"{2}\"".format(entry, name, value))
    return ""


def _check_property_args(text):
    """
    Klartextfehler fuer das Feld Argumente aus Properties, oder "". Die
    Regeln stehen in generate.property_arg_entries(); ob es die Property
    gibt, prueft erst der Bau - das Fenster kennt die [[property]]-Bloecke
    nicht.
    """
    path = BUILD_DIR
    if path not in sys.path:
        sys.path.insert(0, path)
    try:
        import generate
    except Exception:  # noqa: BLE001 - ohne Bauwerkzeug prueft der Bau
        return ""
    try:
        generate.property_arg_entries({"property_args": from_text("zeilen", text)})
    except generate.BuildError as error:
        return str(error)
    return ""


def _check_env(text):
    """
    Klartextfehler fuer das Feld Umgebungsvariablen, oder "". Die Regeln
    selbst stehen in generate.environment_entries() - hier kommt nur
    dazu, was im Fenster, aber nicht in der TOML-Tabelle vorkommen kann:
    eine Zeile ohne "=" und derselbe Name zweimal.
    """
    names = []
    for line in text.splitlines():
        if not line.strip():
            continue
        name, same, _value = line.partition("=")
        if not same or not name.strip():
            return "'{0}' hat nicht die Form NAME=Wert.".format(line.strip())
        if name.strip().upper() in names:
            return "{0} steht zweimal da.".format(name.strip())
        names.append(name.strip().upper())
    path = BUILD_DIR
    if path not in sys.path:
        sys.path.insert(0, path)
    try:
        import generate
    except Exception:  # noqa: BLE001 - ohne Bauwerkzeug prueft der Bau
        return ""
    try:
        # Der Typ spielt fuer die Form keine Rolle; das Feld ist bei
        # Typen ohne Wirkung ohnehin ausgeblendet.
        generate.environment_entries({"environment": from_text("umgebung", text)},
                                     "generic")
    except generate.BuildError as error:
        return str(error).replace("[install] environment: ", "")
    return ""


def icon_extensions():
    """
    Die Endungen, die generate.py fuer das Bild zulaesst. Von dort
    gelesen und nicht abgeschrieben - eine zweite Liste waere genau die
    Art Doppelpflege, die hier schon einmal danebengegangen ist.
    """
    path = BUILD_DIR
    if path not in sys.path:
        sys.path.insert(0, path)
    try:
        import generate
        return tuple(generate.ICON_EXTENSIONS)
    except Exception:  # noqa: BLE001 - ohne Bauwerkzeug keine Aussage
        return ()


def image_dimensions(path):
    """(breite, hoehe) eines Bildes - die Auswertung steht in generate.py."""
    directory = BUILD_DIR
    if directory not in sys.path:
        sys.path.insert(0, directory)
    try:
        import generate
        return generate.image_dimensions(path)
    except Exception:  # noqa: BLE001
        return (0, 0)


def icon_edge():
    """Die Kantenlaenge, die opsi verlangt. Ebenfalls aus generate.py."""
    path = BUILD_DIR
    if path not in sys.path:
        sys.path.insert(0, path)
    try:
        import generate
        return int(generate.ICON_EDGE)
    except Exception:  # noqa: BLE001
        return 160


def scale_factor(edge):
    """
    Der Bruch, mit dem sich ein quadratisches Bild genau auf die von
    opsi verlangte Kantenlaenge bringen laesst - oder None, wenn das
    nicht sinnvoll geht.

    Tk kann nur ganzzahlig zoomen und unterabtasten. Beides
    nacheinander ergibt aber jedes rationale Verhaeltnis: 512 mal 5,
    dann jeden 16. Punkt, macht genau 160.

    Wichtig ist die Reihenfolge, und sie kostet den Zwischenschritt:
    gemessen wendet Tk in EINEM copy-Aufruf zuerst das Unterabtasten an.
    Aus 512 wuerden damit erst 32 Punkte und daraus wieder 160 - ein
    Bild, das nur noch aus Kloetzen besteht. Deshalb erst zoomen, dann
    in einem zweiten Aufruf unterabtasten. Das Zwischenbild ist dabei
    edge * counter Punkte breit, und genau darauf zielt die Deckelung
    unten.

    None bedeutet: Finger weg. Zwei Gruende dafuer.

      * edge <= der Zielkante. Vergroessern durch Punktabtastung sieht
        klobig aus, und ein zu kleines Bild ist am Client harmlos.
      * Zaehler groesser als MAX_ZOOM oder ein zu grosses
        Zwischenbild. Bei 161 waere der Bruch 160/161, das Zwischenbild
        also 25 760 Punkte breit - ueber 600 Megapunkte fuer ein Symbol.
        Solche Kantenlaengen kommen bei Symbolen nicht vor; 512, 256,
        1024 und 128 schon.
    """
    target = icon_edge()
    if edge <= target:
        return None
    factor = Fraction(target, int(edge))
    if factor.numerator > MAX_ZOOM:
        return None
    if edge * factor.numerator > MAX_INTERMEDIATE_EDGE:
        return None
    return factor


def check_fields(values):
    """
    Widersprueche zwischen mehreren Feldern. Liste von Klartextfehlern,
    leer heisst in Ordnung.

    check_field_value() sieht immer nur ein Feld. Es gibt aber Angaben, die
    einzeln stimmen und zusammen nicht - und der Bau bricht dann ab,
    lange nachdem das Fenster zu ist. Genau das ist einmal passiert:
    "Laesst sich deinstallieren = nein" neben einem funktionierenden
    msiexec-Aufruf liess sich bestaetigen und danach nicht mehr bauen.

    "values" ist dasselbe Dictionary wie fuer apply():
    "section.key" -> Text aus dem Fenster.
    """
    error = []

    possible = values.get("uninstall.possible")
    command = str(values.get("uninstall.command", "")).strip()
    if possible == "nein" and command:
        error.append(
            "'Laesst sich deinstallieren = nein' und ein eigener "
            "Deinstallationsbefehl widersprechen sich - der Befehl kaeme nie "
            "zum Zug. Ist der Befehl gemeint, gehoert das Feld auf 'ja' oder "
            "die Vorgabe. Ging es nur darum, beim Aktualisieren nicht vorher "
            "zu entfernen, ist 'Beim Aktualisieren ueberinstallieren = ja' "
            "das richtige Feld."
        )

    about = values.get("install.overinstall")
    if possible == "nein" and about == "nein":
        error.append(
            "'Laesst sich deinstallieren = nein' und 'Beim Aktualisieren "
            "ueberinstallieren = nein' widersprechen sich: das Framework "
            "soll vor dem Aktualisieren entfernen, hat dafuer aber keinen "
            "Weg."
        )

    return error


def preview_call(installer_type, installer, product_id, values, transform="", tasks=()):
    """
    Die Kommandozeile, mit der der Installer am Client aufgerufen wird -
    fuer die Vorschau im Bestaetigungsfenster.

    Rueckgabe (zeile, meldung). Laesst sich kein Aufruf bilden, ist zeile
    leer und meldung sagt warum; sonst ist meldung ein Hinweis oder "".

    "values" ist dasselbe Dictionary wie fuer apply().

    Der feste Teil kommt aus generate.render_install_command() - also
    genau das, was beim Bauen entsteht, samt dessen Abbruechen. Die
    Bestandteile dahinter setzt erst ofw-install.opsiinc am Client
    zusammen; hier werden sie in derselben Reihenfolge nachgebildet, wie
    runtime_args sie nennt. Dass beide Seiten dieselben Bestandteile
    kennen, haelt ein Test fest.

    ADDLOCAL bzw. /COMPONENTS stehen hier mit der Vorgabe aus dem Feld
    Features. Ist die Property "features" an einem Client anders gesetzt,
    gewinnt dort die Property. Fuer /TASKS und die Property "tasks" gilt
    dasselbe; "tasks" sind alle Aufgaben des Installers, gebraucht fuer
    "ausdruecklich keine".
    """
    spec = type_spec(installer_type)
    if not spec:
        return "", ("Unbekannter Installertyp '{0}'.".format(installer_type) if installer_type
                    else "Noch kein Installertyp gesetzt.")
    if not spec.get("install"):
        return "", "Dieser Typ ruft keinen Installer auf."
    path = BUILD_DIR
    if path not in sys.path:
        sys.path.insert(0, path)
    try:
        import generate
    except Exception:  # noqa: BLE001
        return "", "Das Bauwerkzeug ist nicht erreichbar."

    install_cfg = {
        "msiProperties": from_text("zeilen", values.get("install.msiProperties", "")),
        "command": str(values.get("install.command", "")).strip(),
    }
    name = os.path.basename(str(installer or "").replace("\\", "/")) or "<installer>"
    try:
        # Das Praefix steckt im Namen des Installer-Logs.
        prefix = (generate.load_framework(ROOT).get("products", {})
                  .get("prefix") or "").strip()
        fixed = generate.render_install_command(installer_type, name, prefix + product_id,
                                               install_cfg)
        generate.o_str(fixed)
    except generate.BuildError as error:
        return "", str(error)

    features = from_text("features", values.get("install.addLocal", ""))
    args = str(values.get("install.args", "")).strip()
    parts = [fixed]
    for slot in spec.get("runtime_args", ()):
        if slot == "addlocal" and features:
            parts.append("ADDLOCAL=" + ",".join(features))
        elif slot == "setuptype":
            installer_type_name = from_text("setuptyp", values.get("install.setupType", ""))
            if installer_type_name:
                parts.append("/TYPE=" + installer_type_name)
        elif slot == "components" and features:
            parts.append('/COMPONENTS="' + ",".join(features) + '"')
        elif slot == "tasks" and tasks:
            argument = tasks_argument(
                from_text("aufgaben", values.get("install.tasks", TASKS_DEFAULT)),
                tasks)
            if argument:
                parts.append(argument)
        elif slot == "transform" and transform:
            parts.append('TRANSFORMS="%ScriptPath%\\files\\'
                         + os.path.basename(transform.replace("\\", "/")) + '"')
        elif slot == "extra" and args:
            try:
                generate.o_str(args)
            except generate.BuildError as error:
                return "", str(error)
            parts.append(args)
        if slot == "extra":
            # Der Wert steht erst am Client fest: <name> statt Wert.
            try:
                own = generate.property_arg_entries(
                    {"property_args": from_text(
                        "zeilen", values.get("install.property_args", ""))})
            except generate.BuildError as error:
                return "", str(error)
            parts += [generate.PROPERTY_PLACEHOLDER.sub(
                lambda match: "<" + match.group(1) + ">", e["text"]) for e in own]

    line = " ".join(parts)
    env = from_text("umgebung", values.get("install.environment", ""))
    if env:
        try:
            preamble = generate.environment_set(
                generate.environment_entries({"environment": env}, installer_type))
        except generate.BuildError as error:
            return "", str(error)
        line = generate.environment_wrap(line, preamble)

    # Ein Schalter, den die Vorlage schon setzt, steht sonst doppelt da.
    # Meist harmlos, aber bei Widerspruechen (/qb gegen /qn) entscheidet
    # der Installer, und nicht jeder gleich.
    note = ""
    if args:
        existing = {t.lower() for t in fixed.split()}
        duplicate = [t for t in args.split() if t.lower() in existing]
        if duplicate:
            note = ("Steht schon im festen Teil des Aufrufs: "
                       + ", ".join(duplicate))
    if ("setuptype" in spec.get("runtime_args", ()) and features
            and from_text("setuptyp", values.get("install.setupType", ""))):
        note = ((note + " ") if note else "") + (
            "Setup-Typ und Features sind gewaehlt - es gelten die Features, Inno "
            "wechselt dabei selbst auf den benutzerdefinierten Typ.")
    return line, note


def tasks_argument(selected, all_of):
    """
    Dasselbe wie Sub_ofw_init am Client: None -> nichts, eine Auswahl ->
    /TASKS="...", eine leere Auswahl -> /MERGETASKS="!a,!b".
    """
    if selected is None or not all_of:
        return ""
    if selected:
        return '/TASKS="' + ",".join(selected) + '"'
    return '/MERGETASKS="' + ",".join("!" + a for a in all_of) + '"'


def _toml_string(value):
    return json.dumps(str(value), ensure_ascii=False).replace("\x7f", "\\u007f")


def toml_value(kind, value):
    """
    Der Wert als TOML-Text. None bedeutet: die Zeile gehoert entfernt.

    Frueher wurde ALLES quotiert. Das ergab minSpaceMB = "20000", womit
    generate.py nicht rechnet, und possible = "false", was den Bau
    abbricht - resolve_uninstall() verlangt einen echten Wahrheitswert.
    """
    if kind in ("aufgaben", "setuptyp") and value is None:
        return None
    if kind == "zahlenliste":
        if not value:
            return None
        return "[" + ", ".join(str(int(x)) for x in value) + "]"
    if kind == "ganzzahl":
        return None if value in (None, "") else str(int(value))
    if kind == "mehrzeilig":
        text = "" if value is None else str(value)
        if "\n" not in text:
            return _toml_string(text)
        inner = "\n".join(_toml_string(line)[1:-1] for line in text.split("\n"))
        if inner.startswith("\n"):
            inner = "\\n" + inner[1:]
        return '"""' + inner + '"""'
    if kind == "umgebung":
        if not value:
            return None
        return "{ " + ", ".join(n + " = " + _toml_string(w)
                                for n, w in value.items()) + " }"
    if kind in ("liste", "zeilen", "features", "aufgaben"):
        if not value:
            return "[]"
        return "[" + ", ".join(_toml_string(x) for x in value) + "]"
    if kind == "ja_nein_leer":
        if value is None:
            return None
        return "true" if value else "false"
    if kind == "zahl":
        return None if value in (None, "") else str(int(value))
    return _toml_string("" if value is None else value)


def _two_places(version):
    """
    "26.03.00.0" -> "26.03". Nur die ersten beiden Stellen, weil
    Dateiname und Versionsblock dieselbe Fassung verschieden genau
    schreiben - die MSI nennt vier Stellen, der Hersteller zwei.
    """
    return ".".join(str(version).split(".")[:2])


def version_suggestion_set_value(fields, version):
    """
    Belegt das Feld "Version" ([source] version) vor.

    Das Gegenstueck zu paket["vorschlag"] = "1" weiter unten: ein
    Vorschlag, den erst das Uebernehmen in die product.toml schreibt.
    Normalerweise bleibt das Feld leer - leer heisst "Wert aus der
    Datei", und das ist der Regelfall. Nur wenn die Datei nichts hergibt,
    tritt hier etwas hinein.

    Rueckgabe: der gesetzte Wert, oder "" wenn es nichts zu setzen gab.
    """
    if not version:
        return ""
    field = next((f for f in fields if f["key"] == "source.version"), None)
    if field is None:
        return ""
    field["suggestion"] = version
    return version


def collect(product_id, new, old=None, new_created=None):
    """
    Stellt die Angaben zusammen, die der Benutzer bestaetigen soll.

    new  - Ergebnis der frischen Analyse (probe.json)
    old  - die vorherige probe.json, falls es eine gab

    Rueckgabe:
      {
        "produkt": <id>,
        "new_created": bool,
        "felder": [ {schluessel, sektion, beschriftung, bisher, vorschlag}, ... ],
        "befunde": [ {stufe, text}, ... ],
        "features": [ namen ],
      }
    """
    old = old or {}
    cfg = load_toml(product_id)
    config_errors = configuration_errors(cfg)
    if any(not isinstance(cfg.get(section, {}), dict) for section in (
            "product", "source", "detect", "install", "uninstall",
            "post", "cleanup", "package")):
        raise ReviewError("\n".join(config_errors))
    product = cfg.get("product", {})
    source = cfg.get("source", {})
    detect = cfg.get("detect", {})
    install = cfg.get("install", {})

    # Beim Anlegen eines Produkts steht die product.toml schon, sie
    # enthaelt aber nur Platzhalter - dann ist der Vergleich mit
    # "bisher" wertlos und der Aufrufer sagt es ausdruecklich.
    is_new = (not bool(cfg)) if new_created is None else bool(new_created)
    features = [f["name"] for f in new.get("features", [])]

    installer_type_effective = source.get("type", "") or new.get("detected_type", "")

    # --- Felder, die der Benutzer bestaetigen oder aendern kann -------
    # Was hier steht, kommt vollstaendig aus FELDER. Der Katalog ist die
    # einzige Quelle - siehe dort, warum das frueher zwei waren.
    fields = []
    for pattern in FIELDS:
        kind = pattern["kind"]
        existing = cfg.get(pattern["section"], {})
        is_set = pattern["key"] in existing
        value = existing.get(pattern["key"])
        previous = as_text(kind, value) if is_set else as_text(kind, None)

        # Solange in product.toml nichts steht, springt die Analyse ein.
        suggestion = previous
        if not is_set or not str(value or "").strip():
            replacement = new.get(pattern.get("from_probe", ""), "")
            if replacement:
                suggestion = as_text(kind, replacement)

        field = {
            "key": field_id(pattern),
            "section": pattern["section"],
            "kind": kind,
            "group": pattern["group"],
            "label": pattern["label"],
            "previous": previous,
            "suggestion": suggestion,
        }
        for extra in ("form", "values", "area", "height", "tip"):
            if extra in pattern:
                field[extra] = pattern[extra]
        # Die Typen erklaeren sich nicht aus ihrem Schluessel. Die Legende
        # entsteht hier und nicht in FIELDS, weil sie aus der Typtabelle
        # kommt, die erst bei Bedarf geladen wird.
        if field["key"] == "source.type":
            field["tip"] = installer_type_legend()
        if "only_on_installer_type" in pattern:
            field["only_on_installer_type"] = pattern["only_on_installer_type"]
        elif "only_on_rule" in pattern:
            field["only_on_installer_type"] = kinds_for_rule(pattern["only_on_rule"])
        fields.append(field)

    # --- Abhaengigkeit ------------------------------------------------
    dep_simple, dep_target = dependency_simple(product_id)

    findings = []

    def report(level, text):
        findings.append({"level": level, "text": text})

    for error in config_errors:
        report(ERROR, error)

    # --- Version ------------------------------------------------------
    # Neue Produktversion: die Paketversion beginnt wieder bei 1. opsi
    # zaehlt sie je Produktversion - 140.17.0.0-7 nach 140.16.0.0-6 waere
    # kein Fehler, aber irrefuehrend. Der Vorschlag im Feld zeigt es
    # gleich; was im Fenster geaendert wird (etwa [source] version),
    # faengt Runner.check_result_before_create() nach dem Uebernehmen ab.
    if old:
        before_pv, after_pv = product_version(cfg, old), product_version(cfg, new)
        package = next((f for f in fields if f["key"] == "package.version"), None)
        if (before_pv and after_pv and before_pv != after_pv and package
                and str(package["suggestion"]) not in ("", "1")):
            report(NOTE, "Neue Produktversion {0} -> {1}: die Paketversion "
                           "beginnt wieder bei 1 (bisher {2}).".format(
                               before_pv, after_pv, package["suggestion"]))
            package["suggestion"] = "1"

    old_version = old.get("version", "")
    new_version = new.get("version", "")
    # Die Version aus dem Namen, unter dem der Hersteller die Datei
    # ausliefert - probe.py legt sie ab, siehe dort den Abschnitt dazu.
    in_names = new.get("version_from_name", "")
    # Steht die Produktversion fest in [source] version, sagt die Version
    # der Datei nichts ueber das Produkt - bei WebView2 etwa meldet die
    # Datei 1.3.271.7, die Version ihres eigenen Installers. "Version
    # unveraendert (1.3.271.7)" war dort eine falsche Beruhigung: die
    # Datei war neu, nur ihr Installer nicht.
    fixed = str(source.get("version") or "").strip()
    if fixed and not type_spec(installer_type_effective).get("version_required"):
        if old_version and new_version and old_version != new_version:
            report(NOTE, "Die Datei meldet jetzt {0} (vorher {1}). Die Produktversion "
                         "steht aber fest in [source] version ({2}) und aendert sich "
                         "nicht mit der Datei.".format(new_version, old_version, fixed))
        elif old_version:
            report(NOTE, "Die Datei meldet {0}. Die Produktversion kommt nicht aus der "
                         "Datei, sondern steht fest in [source] version ({1}) - ob die "
                         "neue Datei eine neue Version enthaelt, laesst sich daran "
                         "nicht ablesen.".format(new_version or "nichts", fixed))
    elif old_version and new_version and old_version != new_version:
        report(NOTE, "Version: {0}  ->  {1}".format(old_version, new_version))
    elif old_version and old_version == new_version:
        report(NOTE, "Version unveraendert ({0}). Wenn sich der Inhalt "
                       "geaendert hat, die Paketversion erhoehen.".format(new_version))

    # Bei manchen Typen traegt die Datei grundsaetzlich keine Version -
    # ein Windows-Update etwa. Dort ist das kein Befund ueber DIESE
    # Datei, sondern die Bauart, und die Meldung waere jedes Mal
    # dieselbe. Verlangt wird trotzdem ein Wert, nur mit passendem Text.
    if type_spec(installer_type_effective).get("version_required") and not source.get("version"):
        if type_spec(installer_type_effective).get("detect_mode") == "bios":
            # Die Datei traegt schon eine Version - aber die des
            # Update-Rahmens. Gegen die Paketversion prueft der Client nach
            # dem Neustart, was Win32_BIOS meldet.
            report(ERROR, "Bei source.type = '{0}' ist die Version in der Datei "
                          "die des Update-Rahmens, nicht die des BIOS. Bitte im "
                          "Feld Version die BIOS-Version von der Dell-Downloadseite "
                          "eintragen, z. B. 1.28.0 - genau so, wie das BIOS-Setup "
                          "sie anzeigt.".format(installer_type_effective))
        else:
            report(ERROR, "Bei source.type = '{0}' traegt die Datei keine Version. "
                          "Bitte im Feld Version das Erscheinungsdatum eintragen, "
                          "z. B. 2026.06.09.".format(installer_type_effective))
    elif not new.get("version_trusted", True) and not source.get("version"):
        text = ("Die aus der Datei gelesene Version ist nicht verwendbar: "
                + (new.get("version_note") or ""))
        # Die Datei gibt nichts her - dann bleibt nur noch der Name, unter
        # dem der Hersteller sie ausliefert. Das Feld wird damit
        # vorbelegt, ausdruecklich hier und nicht ueber "aus_probe": die
        # Zuordnung dort ist absichtlich stumpf und koennte den
        # Unterschied zwischen "Datei schweigt" und "Datei hat geantwortet"
        # nicht treffen. Geschrieben wird erst mit Uebernehmen.
        suggestion = version_suggestion_set_value(fields, in_names)
        if suggestion:
            text += (" Vorschlag aus dem Namen beim Hersteller ({0}): {1} - "
                     "bitte gegen die Herstellerseite pruefen.".format(
                         new.get("version_from_name_source", ""), suggestion))
        else:
            text += " Bitte die echte Version im Feld Version eintragen."
        report(ERROR, text)
    elif new.get("version_note") and not type_spec(installer_type_effective).get("version_required"):
        report(NOTE, new["version_note"])

    # Datei und Dateiname widersprechen sich. Das sagt meist nichts ueber
    # die Datei, sondern ueber die Adresse: sie wurde von einem anderen
    # Produkt uebernommen und nicht angepasst. Verglichen werden nur die
    # ersten beiden Stellen - "26.03" gegen "26.03.00.0" und "21.0.12.1"
    # gegen "21.0.12.101" sind dieselbe Fassung, nur verschieden genau
    # geschrieben, und eine Meldung darueber waere reines Rauschen.
    if (in_names and new_version and new.get("version_trusted", True)
            and not type_spec(installer_type_effective).get("version_required")
            and _two_places(in_names) != _two_places(new_version)):
        report(WARNING,
              "Die Datei meldet Version {0}, der Name beim Hersteller sagt {1} "
              "({2}). Meist stimmt dann die Download-Adresse nicht - sie zeigt "
              "auf ein anderes Produkt oder eine andere Fassung.".format(
                  new_version, in_names, new.get("version_from_name_source", "")))

    # --- Installertyp -------------------------------------------------
    detected = new.get("detected_type", "")
    is_set = source.get("type", "")
    if detected and is_set and detected != is_set:
        report(WARNING, "Installertyp: eingetragen ist '{0}', erkannt wurde '{1}'. "
                       "Hat der Hersteller gewechselt? Dann den Typ anpassen, sonst "
                       "schlaegt die stille Installation fehl.".format(is_set, detected))
    if not detected and not is_set:
        report(WARNING, "Der Installertyp konnte nicht erkannt werden und ist auch "
                       "nicht eingetragen. Bitte setzen.")

    # Kein Installer, sondern ein Archiv mit Entpacker - gemessen am
    # Brother-Treiber PT-9700PC, einem WinZip Self-Extractor. "Typ nicht
    # erkannt" liesse einen dort raten; was drinsteckt und wie es
    # weitergeht, hat probe.py schon ausformuliert.
    if new.get("archive_hint"):
        report(WARNING, " ".join(str(line).strip() for line in new["archive_hint"]))

    # Treiberpaket: der Katalog ist die Signatur. Ohne ihn nimmt Windows
    # den Treiber nicht still an, und pnputil scheitert erst am Client.
    if detected == "treiberpaket" or is_set == "treiberpaket":
        if new.get("driver_class") and not new.get("driver_catalog_present"):
            report(ERROR, "Die Katalogdatei des Treiberpakets fehlt ({0}). Sie ist "
                          "seine Signatur - ohne sie nimmt Windows den Treiber nicht "
                          "still an. Den ganzen Ordner mit der .inf nach files/ "
                          "legen, nicht nur die .inf.".format(
                              new.get("driver_catalog") or "in der .inf ist keine genannt"))
        elif new.get("driver_class"):
            report(NOTE, "Treiberpaket fuer {0} (Klasse {1}). Eingespielt wird ueber "
                         "pnputil in den Treiberspeicher; ist das Geraet nicht "
                         "angeschlossen, liegt der Treiber dort bereit.".format(
                             ", ".join(new.get("driver_models") or []) or "unbekannte Geraete",
                             new["driver_class"]))

    # Ziel-Buildnummer: ohne sie kann der Client weder entscheiden noch
    # nachweisen. Die Form wird mitgeprueft, weil ein Wert wie
    # "10.0.26200.8655" oder "26200" sich erst auf dem Client als falsch
    # zeigen wuerde - und dann als Fehlschlag nach dem Neustart.
    target = str(detect.get("targetBuild", "")).strip()
    kb = str(detect.get("kb", "")).strip().upper()
    rules = build_rules()
    try:
        detect_mode = rules.resolve_detect_mode(type_spec(installer_type_effective), detect)
    except rules.BuildError as exc:
        report(ERROR, str(exc))
        detect_mode = None
    except KeyError:
        report(ERROR, "Installertyp unbekannt: bitte [source] type aus der "
                      "Liste der unterstuetzten Installertypen waehlen.")
        detect_mode = None
    if detect_mode == "osbuild":
        if not target and not kb:
            report(ERROR, "Es fehlt die Angabe, woran der Client erkennt, ob das "
                          "Update schon drauf ist. Bei einem Kumulativupdate ist "
                          "das die Ziel-Buildnummer; sie steht im Titel in "
                          "Klammern, z. B. '(26200.9168)'. Jede andere .msu - "
                          "ein .NET-Rollup, ein Servicing-Stack-Update, die "
                          "Defender-Plattform - aendert die Buildnummer nicht "
                          "und braucht stattdessen die KB-Nummer.")
        elif target and not re.fullmatch(r"\d{5}\.\d+", target):
            report(ERROR, "Die Ziel-Buildnummer '{0}' hat nicht die erwartete Form "
                          "<Build>.<Revision>, z. B. 26200.9168. Die Angabe "
                          "'10.0.26200.9168' aus der Registry muss ohne das "
                          "fuehrende '10.0.' eingetragen werden.".format(target))

    if kb and not re.fullmatch(r"KB\d{6,8}", kb):
        report(ERROR, "Die KB-Nummer '{0}' hat nicht die erwartete Form KB "
                      "gefolgt von Ziffern, z. B. KB5120708.".format(kb))

    if detect_mode == "kb" and not kb:
        report(ERROR, 'Der Erkennungsweg ist "kb", aber [detect] kb fehlt.')

    if target and kb and detect_mode == "osbuild":
        report(WARNING, "Es sind Ziel-Buildnummer und KB-Nummer eingetragen. Der "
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
    installer_type_data = type_spec(installer_type_effective)
    if (detect_mode == ""
            # Der Typ weiss selbst, wie nachgesehen wird - ein Treiberpaket
            # im Treiberspeicher.
            and not installer_type_data.get("detect_command")
            and not str(detect.get("displayName", "")).strip()
            and not str(detect.get("versionCommand", "")).strip()
            and not str(detect.get("msiProductCode", "")).strip()
            and not new.get("product_code")
            and not str(detect.get("exePath", "")).strip()
            and installer_type_effective != "files"):
        report(ERROR,
              "Es ist kein Weg angegeben, die Installation zu erkennen: weder "
              "Erkennungsmuster noch Versionsbefehl noch Programmdatei. Das "
              "Paket laesst sich bauen, meldet aber auf jedem Client "
              "'Produkt ist danach nicht auffindbar' und geht auf failed. "
              "Programme ohne Uninstall-Eintrag - Defender-Updates etwa - "
              "brauchen den Versionsbefehl.")

    if str(detect.get("versionCommand", "")).strip() and re.search(
            r"\$\w+\$", str(detect.get("versionCommand", ""))):
        report(ERROR,
              "Der Versionsbefehl enthaelt etwas der Form $Name$. opsi-script "
              "wuerde das als eigene Variable lesen; der Bau bricht deshalb "
              "ab. PowerShell-Schreibweisen ohne abschliessendes Dollar "
              "($_, $($x.y)) sind in Ordnung.")

    uninstall = cfg.get("uninstall", {})

    # Widersprueche zwischen [uninstall] possible, [uninstall] command und
    # [install] overinstall. Dieselbe Regel wie im Fenster, damit der
    # kopflose Betrieb sie nicht erst beim Bauen erfaehrt.
    cross = {}
    if "possible" in uninstall:
        cross["uninstall.possible"] = as_text("ja_nein_leer",
                                              uninstall.get("possible"))
    if uninstall.get("command"):
        cross["uninstall.command"] = str(uninstall["command"])
    if "overinstall" in install:
        cross["install.overinstall"] = as_text("ja_nein_leer",
                                               install.get("overinstall"))
    for text in check_fields(cross):
        report(ERROR, text)

    # Ein Deinstallationsbefehl, der nichts tut, ist eine Notloesung aus
    # der Zeit vor [uninstall] possible. Er hat einen echten Zweck
    # erfuellt - ohne ihn brach jede Aktualisierung solcher Produkte im
    # Schritt "Vorversion entfernen" ab -, meldet opsi aber
    # "deinstalliert", ohne dass etwas geschehen ist.
    command = str(uninstall.get("command", "")).strip().lower()
    if command and re.search(r"exit\s*/b\s*0|(^|\s)(rem|true)(\s|$)", command):
        report(WARNING,
              "[uninstall] command tut nichts ('{0}'). Das war frueher noetig, "
              "damit das Aktualisieren nicht am Schritt 'Vorversion entfernen' "
              "scheitert. Dafuer gibt es jetzt [install] overinstall = true - "
              "damit wird ueberinstalliert statt entfernt, und der Befehl kann "
              "weg. Laesst sich das Produkt ueberhaupt nicht deinstallieren, "
              "gehoert zusaetzlich [uninstall] possible = false dorthin: dann "
              "meldet eine angeforderte Deinstallation ehrlich einen "
              "Fehlschlag statt stillen Erfolg."
              .format(str(uninstall.get("command", "")).strip()))

    if uninstall.get("possible") is False and not str(
            uninstall.get("note", "")).strip():
        if not type_spec(installer_type_effective).get("removal_note"):
            report(NOTE,
                  "[uninstall] possible = false ist gesetzt, aber ohne note. "
                  "Wer die Deinstallation trotzdem anfordert, liest im Log "
                  "nur, dass es nicht geht - nicht warum. Ein Satz unter "
                  "[uninstall] note reicht.")

    # Bei generic ist [install] command Pflicht, weil es keinen
    # vordefinierten Schalter-Satz gibt.
    if installer_type_effective == "generic" and not str(install.get("command", "")).strip():
        report(ERROR, "Bei source.type = 'generic' fehlt [install] command. "
              "Ohne diesen Aufruf kann das Paket nicht gebaut werden.")

    # --- Felder, die beim eingetragenen Typ nichts bewirken -----------
    # msiProperties bei einem NSIS-Installer, args bei generic: generate.py
    # uebergeht beides ohne ein Wort. Wer den Wert eingetragen hat, meint
    # aber etwas damit.
    if type_spec(installer_type_effective):
        for field in fields:
            installer_types = field.get("only_on_installer_type")
            if not installer_types or installer_type_effective in installer_types:
                continue
            value = cfg.get(field["section"], {}).get(
                field["key"].split(".", 1)[1])
            if value in (None, "", [], ()):
                continue
            report(WARNING,
                  "[{0}] {1} ist gesetzt, wirkt beim Installertyp '{2}' aber "
                  "nicht - der Wert wird beim Bauen uebergangen. Gilt nur "
                  "fuer: {3}.".format(field["section"],
                                      field["key"].split(".", 1)[1],
                                      installer_type_effective, ", ".join(installer_types)))

    # Dieselben inhaltlichen Regeln wie im Fenster, fuer von Hand
    # gepflegte Werte.
    for pattern in FIELDS:
        if "form" not in pattern:
            continue
        existing = cfg.get(pattern["section"], {})
        if pattern["key"] not in existing:
            continue
        text = check_field_value(
            pattern, as_text(pattern["kind"], existing[pattern["key"]]))
        if text:
            report(ERROR, text)

    # --- Features -----------------------------------------------------
    wanted = install.get("addLocal", [])
    if wanted and features:
        missing = [f for f in wanted if f not in features]
        if missing:
            # Nicht alle aufzaehlen: LibreOffice hat 1680 Features, und
            # die Auswahl im Fenster zeigt sie ohnehin.
            existing = ", ".join(features[:20])
            if len(features) > 20:
                existing += " ... ({0} insgesamt)".format(len(features))
            report(ERROR,
                  "In install.addLocal stehen Features, die es in dieser Datei "
                  "nicht gibt: " + ", ".join(missing)
                  + ". Vorhanden sind: " + existing
                  + ". Ein ADDLOCAL mit unbekanntem Feature endet auf dem Client "
                    "in einem schwer deutbaren Fehler.")
    old_features = [f["name"] for f in old.get("features", [])]
    if old_features and features:
        dropped = [f for f in old_features if f not in features]
        added = [f for f in features if f not in old_features]
        if dropped:
            report(WARNING, "Features entfallen: " + ", ".join(dropped))
        if added:
            text = "Features neu hinzugekommen: " + ", ".join(added)
            if wanted:
                text += (". Die eingetragene Auswahl nennt sie nicht - sie werden also "
                         "nicht installiert, solange sie dort nicht ergaenzt werden.")
            report(NOTE, text)

    # --- Registry-Eintraege und Befehle vor/nach der Installation -----
    # Dieselbe Pruefung wie beim Bauen - ein vertippter Typ oder ein
    # Anfuehrungszeichen im Wert soll schon hier auffallen.
    for text in pre_post_findings(cfg):
        report(ERROR, text)

    # --- Inno: Komponenten, Aufgaben, Setup-Typen ----------------------
    if installer_type_effective == "inno":
        for text, level in inno_findings(new, install):
            report(level, text)
        for text, level in inno_changes(old, new, install):
            report(level, text)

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
    old_code = old.get("product_code", "")
    new_code = new.get("product_code", "")
    old_upgrade = old.get("upgrade_code", "")
    new_upgrade = new.get("upgrade_code", "")
    if old_code and new_code and old_code != new_code:
        if old_upgrade and new_upgrade and old_upgrade != new_upgrade:
            report(WARNING,
                  "ProductCode UND UpgradeCode haben sich geaendert. Damit hat "
                  "der Hersteller die Produktidentitaet gewechselt - Windows "
                  "sieht die neue Fassung nicht mehr als Nachfolger der alten. "
                  "Bitte pruefen, ob detect.displayName noch passt und ob sich "
                  "die Vorversion ueberhaupt sauber entfernen laesst.")
        else:
            extra = (" Der UpgradeCode ist unveraendert, es ist also dieselbe "
                      "Produktlinie." if old_upgrade and new_upgrade else "")
            report(NOTE,
                  "Der MSI-ProductCode hat sich geaendert - bei einem "
                  "Versionssprung normal." + extra + " Windows kann deshalb "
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
    #
    # Ausnahme: eine MSI, die nur eine Huelle um einen eingebetteten
    # Installer ist (probe.py: msi_wrapper). Den Eintrag in der
    # Programmliste schreibt dort der innere Installer - bei Firefox ESR
    # heisst die MSI "Mozilla Firefox 140.16.0esr x64 de", der Eintrag
    # "Mozilla Firefox ESR (x64 de)". Die Warnung war dort ein Fehlalarm.
    from_msi = bool(new.get("product_code")) and not new.get("msi_wrapper")
    pattern = detect.get("displayName", "")
    name_new = (new.get("arp_display_name") or new.get("product_name") or "") \
        if from_msi else ""
    if new.get("msi_wrapper") and pattern:
        report(NOTE, "Diese MSI installiert selbst keine Dateien, sondern startet "
                       "einen eingebetteten Installer. Den Namen in der Programmliste "
                       "schreibt dieser - ob das Erkennungsmuster '{0}' passt, laesst "
                       "sich aus der Datei nicht pruefen. Massgeblich ist der Eintrag "
                       "unter 'Installierte Apps' auf einem Client.".format(pattern))
    if pattern and name_new and not _pattern_matches(pattern, name_new):
        report(WARNING, "Das Erkennungsmuster '{0}' passt nicht mehr zum Namen in "
                       "der Datei ('{1}'). Ohne Treffer meldet das Paket nach der "
                       "Installation einen Fehler.".format(pattern, name_new))

    return {
        "product": product_id,
        "new_created": is_new,
        "fields": fields,
        "findings": findings,
        "features": features,
        # Die Titel sagen oft mehr als die Namen - "gm_p_Wrt" ist Writer.
        "feature_title": {f["name"]: f.get("title", "")
                          for f in new.get("features", []) if f.get("name")},
        # Inno: was sich an- und abwaehlen laesst, samt Einschraenkungen.
        # Leer bei allen anderen Typen und bei unlesbaren Setups.
        "inno": {
            "types": new.get("setup_types", []),
            "components": new.get("features", []) if "inno_version" in new else [],
            "tasks": new.get("tasks", []),
        },
        # Fuer die Vorschau des Installeraufrufs.
        "installer": source.get("installer", ""),
        "transform": source.get("transform", ""),
        # Abhaengigkeit: nur der Alltagsfall ist hier bearbeitbar.
        "dependency": dep_target,
        "dependency_simple": dep_simple,
        "dependency_selection": other_products(product_id),
        # Die Array-Tabellen ([[pre.registry]] ...) - siehe BLOECKE.
        "blocks": load_blocks(cfg),
    }


def product_version(cfg, probe):
    """
    Die Produktversion, mit der gebaut wird - dieselbe Regel wie in
    generate.py: [source] version, sonst die aus probe.json; bei Typen mit
    version_required nur [source] version. Bereinigt wie im Paket, damit
    "1.3.315+abc" und "1.3.315" nicht als verschieden gelten. "" wenn
    keine feststeht.
    """
    source = (cfg or {}).get("source", {})
    probe = probe or {}
    installer_type = source.get("type", "") or probe.get("detected_type", "")
    if type_spec(installer_type).get("version_required"):
        raw = source.get("version") or ""
    else:
        raw = source.get("version") or probe.get("version") or ""
    return package_version(str(raw)) if raw else ""


def package_version(version):
    """
    Die Produktversion so, wie generate.py sie ins Paket schreibt - fuer
    "Version lokal" im Panel. Zeigte das Panel den Rohwert, stuende dort
    etwa "1.3.315+420b08b2a9", im Depot aber "1.3.315", und der Vergleich
    meldete einen Unterschied, den es nicht gibt.
    """
    if not version or version == "-":
        return version
    path = BUILD_DIR
    if path not in sys.path:
        sys.path.insert(0, path)
    try:
        import generate
        return generate.sanitize_version(version)
    except Exception:  # noqa: BLE001 - ohne Bauwerkzeug der Rohwert
        return version


def pre_post_findings(cfg):
    """
    Fehler in [[pre.registry]], [[post.registry]], [[pre.command]] und
    [[post.command]], als Klartexte. Die Pruefung selbst steht in
    generate.registry_entries() und generate.command_entries() - eine
    zweite Auslegung hier liefe irgendwann auseinander.
    """
    path = BUILD_DIR
    if path not in sys.path:
        sys.path.insert(0, path)
    try:
        import generate
    except Exception:  # noqa: BLE001 - ohne Bauwerkzeug keine Aussage
        return []
    findings = []
    for section in ("pre", "post"):
        for check_result in (generate.registry_entries, generate.command_entries):
            try:
                check_result(cfg, section)
            except generate.BuildError as error:
                findings.append(str(error))
    return findings


def inno_findings(probe, install):
    """
    Befunde zu Komponenten und Aufgaben eines Inno-Setups, als Liste von
    (text, stufe). Als eigene Funktion, weil das Fenster sie bei jeder
    Aenderung der Auswahl neu braucht - mit den Werten aus dem Fenster
    statt aus product.toml.

    install: {"setupType": "...", "addLocal": [...], "tasks": [...] oder None}
    """
    findings = []
    if probe.get("inno_note"):
        findings.append((probe["inno_note"] + " Komponenten und Aufgaben lassen "
                        "sich dann nur von Hand eintragen.", NOTE))
    if "inno_version" not in probe:
        return findings

    components = {k["name"].lower(): k for k in probe.get("features", [])}
    tasks = {a["name"].lower(): a for a in probe.get("tasks", [])}
    selected_k = [k for k in install.get("addLocal") or []]
    selected_a = install.get("tasks")

    if selected_k and components and not any(
            t.get("custom") for t in probe.get("setup_types", [])):
        findings.append((
            "Features sind gewaehlt, das Setup hat aber keinen Typ 'custom'. "
            "Inno uebergeht /COMPONENTS in diesem Fall - installiert wird der "
            "Standardumfang.", WARNING))

    fixed = [k["name"] for k in probe.get("features", []) if k.get("fixed")]
    missing_fixed = [n for n in fixed if selected_k
                  and n.lower() not in {g.lower() for g in selected_k}]
    if missing_fixed:
        findings.append((
            "Die Komponente(n) " + ", ".join(missing_fixed) + " sind im Setup als fest "
            "markiert, stehen aber nicht in der Auswahl. Vorsichtshalber mit "
            "auswaehlen - ob Inno sie bei /COMPONENTS von selbst ergaenzt, ist "
            "nicht belegt.", WARNING))

    installer_type_name = str(install.get("setupType") or "").strip()
    installer_type_names = [t["name"] for t in probe.get("setup_types", [])]
    if installer_type_name and installer_type_name.lower() not in {t.lower() for t in installer_type_names}:
        findings.append((
            "Den Setup-Typ '" + installer_type_name + "' gibt es in dieser Datei nicht. Vorhanden "
            "sind: " + (", ".join(installer_type_names) or "keine") + ".", ERROR))

    if selected_a:
        unknown = [a for a in selected_a if a.lower() not in tasks]
        if unknown:
            findings.append((
                "In install.tasks stehen Aufgaben, die es in dieser Datei nicht "
                "gibt: " + ", ".join(unknown) + ". Vorhanden sind: "
                + ", ".join(a["name"] for a in probe.get("tasks", [])) + ".", ERROR))

    for name in selected_k:
        entry = components.get(name.lower())
        if entry and not entry.get("applies_win11", True):
            findings.append((
                "Die Komponente " + entry["name"] + " ist gewaehlt, das Setup "
                "bietet sie unter Windows 11 aber gar nicht an (MinVersion / "
                "OnlyBelowVersion).", WARNING))
    for name in selected_a or []:
        entry = tasks.get(name.lower())
        if not entry:
            continue
        if not entry.get("applies_win11", True):
            findings.append((
                "Die Aufgabe " + entry["name"] + " ist gewaehlt, das Setup "
                "bietet sie unter Windows 11 aber gar nicht an (MinVersion / "
                "OnlyBelowVersion) - sie bleibt wirkungslos.", WARNING))
        needed = inno_components_in_expression(entry.get("components", ""))
        if needed and selected_k and not any(
                n.lower() in {g.lower() for g in selected_k} for n in needed):
            findings.append((
                "Die Aufgabe " + entry["name"] + " gehoert zur Komponente "
                + " / ".join(needed) + ", die nicht gewaehlt ist - sie wird "
                "nicht ausgefuehrt.", WARNING))

    if probe.get("has_code"):
        findings.append((
            "Das Setup enthaelt eigenen Programmcode ([Code]). Meldungen, die "
            "von dort kommen, unterdrueckt /SUPPRESSMSGBOXES nicht zwingend. "
            "Haengt die Installation am Client, ist das ein Kandidat.", NOTE))
    return findings


def inno_changes(old, new, install):
    """
    Was eine neue Fassung des Installers gegenueber der letzten Analyse
    anders anbietet - Setup-Typen und Aufgaben. Die Features meldet
    collect() schon allgemein.

    Nichts davon ist je Produkt hinterlegt: verglichen wird die alte mit
    der neuen probe.json. Ein Hersteller kann mit jeder Version Optionen
    hinzufuegen, umbenennen oder streichen.

    Nur wenn beide Fassungen gelesen werden konnten - sonst saehe ein
    einmal unlesbares Setup so aus, als seien alle Optionen entfallen.
    """
    findings = []
    if "inno_version" not in old or "inno_version" not in new:
        return findings
    for key, name, field in (("setup_types", "Setup-Typen", None),
                                   ("tasks", "Aufgaben", "tasks")):
        before = [e["name"] for e in old.get(key, [])]
        now = [e["name"] for e in new.get(key, [])]
        dropped = [n for n in before if n not in now]
        added = [n for n in now if n not in before]
        if dropped:
            findings.append((name + " entfallen: " + ", ".join(dropped), WARNING))
        if added:
            text = name + " neu hinzugekommen: " + ", ".join(added) + "."
            if field and install.get(field) is not None:
                text += (" Die eingetragene Auswahl nennt sie nicht - sie laufen also "
                         "nicht, solange sie dort nicht ergaenzt werden.")
            findings.append((text, NOTE))
    return findings


def inno_components_in_expression(expression):
    """'a' oder 'a and not b' -> ['a'] bzw. ['a', 'b']."""
    return [w for w in re.findall(r"[A-Za-z0-9_\\]+", expression or "")
            if w.lower() not in ("and", "or", "not")]


def has_error(review):
    return any(b["level"] == ERROR for b in review.get("findings", []))


# Die Vorgabewerte einer einfachen Abhaengigkeit: "muss vorher da sein".
# Alles andere gilt als Handarbeit und wird von der Oberflaeche nicht
# angefasst - siehe dependency_simple().
DEP_DEFAULT = {"action": "setup", "requiredStatus": "installed",
               "requirementType": "before"}


def load_dependencies(product_id):
    return load_toml(product_id).get("dependency", [])


def _simple_dependency(dep):
    return (isinstance(dep, dict)
            and not set(dep) - {"requiredProduct", "requiredAction", *DEP_DEFAULT}
            and isinstance(dep.get("requiredProduct", ""), str)
            and dep.get("requiredAction", "") == ""
            and all(dep.get(key, default) == default for key, default in DEP_DEFAULT.items()))


def dependency_simple(product_id):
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
    targets = []
    for dep in load_dependencies(product_id):
        if not _simple_dependency(dep):
            return False, []
        target = (dep.get("requiredProduct") or "").strip()
        if target:
            targets.append(target)
    return True, targets


def other_products(product_id):
    """Alle anderen Produkte des Repositorys, als Auswahl."""
    base = os.path.join(ROOT, "products")
    if not os.path.isdir(base):
        return []
    return sorted(
        name for name in os.listdir(base)
        if name != product_id
        and os.path.isfile(os.path.join(base, name, "product.toml")))


DEP_MARKER = "# Voraussetzung fuer dieses Paket."


def set_dependencies(product_id, targets, log=print):
    """
    Schreibt die Abhaengigkeiten neu: alle vorhandenen Bloecke weg, fuer
    jedes genannte Produkt einer hin. Leere Liste heisst: keine.

    Zeilenweise wie set_value(), aus demselben Grund: die Kommentare in
    product.toml sollen erhalten bleiben. Ein Tabellenblock reicht
    allerdings ueber mehrere Zeilen, deshalb der eigene Weg.
    """
    path = os.path.join(product_path(product_id), "product.toml")
    with io.open(path, encoding="utf-8", newline="") as handle:
        original = handle.read()
    cfg = tomllib.loads(original)
    old = cfg.get("dependency", [])
    if not isinstance(old, list) or any(not _simple_dependency(dep) for dep in old):
        raise ReviewError("Komplexe Abhaengigkeiten bitte direkt in product.toml bearbeiten; "
                          "die einfache Produktliste wuerde Angaben verlieren.")
    targets = list(targets)
    if any(not isinstance(target, str) or not target.strip() for target in targets):
        raise ReviewError("Jede Abhaengigkeit muss einen nichtleeren Produktnamen enthalten.")
    if targets == [dep.get("requiredProduct", "") for dep in old]:
        return False
    lines = original.splitlines()
    ranges = _block_ranges(lines, "dependency")
    if len(ranges) != len(old):
        raise ReviewError("Die TOML-Schreibweise der Abhaengigkeiten kann nicht sicher "
                          "bearbeitet werden; product.toml bleibt unveraendert.")
    target_index = ranges[0][0] if ranges else len(lines)
    for beginning, _header, end in reversed(ranges):
        del lines[beginning:end]

    if targets:
        block = [
            DEP_MARKER,
            "# requiredProduct steht ohne Praefix da, genau wie id - das",
            "# Praefix aus framework.toml kommt beim Bauen dazu.",
        ]
        for target in targets:
            block += [
                "[[dependency]]",
                "requiredProduct = " + _toml_string(target),
                'action          = "setup"',
                'requiredStatus  = "installed"',
                'requirementType = "before"',
                "",
            ]
        if not ranges and target_index and lines[-1].strip():
            block.insert(0, "")
        if target_index == len(lines):
            while block and not block[-1].strip():
                block.pop()
        lines = lines[:target_index] + block + lines[target_index:]

    expected = copy.deepcopy(cfg)
    if targets:
        expected["dependency"] = [dict(DEP_DEFAULT, requiredProduct=target)
                                  for target in targets]
    else:
        expected.pop("dependency", None)
    _write_toml(path, original, _join_toml_lines(lines, original), expected)
    log("  Abhaengigkeiten: " + (", ".join(targets) if targets else "keine"))
    return True


# ---------------------------------------------------------------------
# Array-Tabellen: [[pre.registry]], [[pre.command]], [[post.registry]],
# [[post.command]], [[payload]], [[property]]
# ---------------------------------------------------------------------
#
# Beschrieben in BLOECKE, einem Katalog wie FELDER: je Blockart die
# Angaben, wie sie im Fenster erscheinen, und wo neue Bloecke in der Datei
# landen. Geprueft wird mit denselben Funktionen, mit denen generate.py
# baut - die Meldungen im Fenster sind also die, die sonst der Bau
# braechte.
#
# Geschrieben wird Block fuer Block an Ort und Stelle, siehe
# set_blocks(): unveraenderte Bloecke bleiben Zeichen fuer Zeichen
# stehen, samt der Kommentare darueber.
#
# Arten einer Angabe:
#   text     einzeilig
#   code     mehrzeilig, als '''...''' geschrieben (PowerShell, Beschreibung)
#   auswahl  eine der "werte"; die "vorgabe" wird nicht eigens geschrieben
#   ja_nein  "", "ja", "nein" - leer heisst: nicht angegeben
#   zeilen   Liste, ein Eintrag je Zeile
#   wert     registry value bzw. property default - die Form haengt an
#            einer anderen Angabe (type, multivalue), siehe _block_value()

ORIGIN = "__herkunft__"
# Reservierter Schluessel im Rueckgabewert des Fensters, wie "dependency":
# {blockart: [bloecke]} fuer die geaenderten Arten.
BLOCKS_KEY = "__bloecke__"
YES_NO_EMPTY = ("", "ja", "nein")

_REGISTRY_SPECS = (
    {"key": "key", "label": "Schluessel", "kind": "text", "required": True,
     "note": "z. B. HKEY_LOCAL_MACHINE\\SOFTWARE\\Policies\\Hersteller"},
    {"key": "name", "label": "Name", "kind": "text", "always": True,
     "note": "leer = der (Standard)-Wert des Schluessels"},
    {"key": "type", "label": "Typ", "kind": "auswahl",
     "values": ("string", "expandstring", "dword", "qword", "multistring", "binary"),
     "default": "string"},
    {"key": "value", "label": "Wert", "kind": "wert", "required": True,
     "note": "dword/qword: Zahl, auch 0x...; binary: \"00 01 0F\"; "
                "multistring: ein Eintrag je Zeile"},
    {"key": "view", "label": "Ansicht", "kind": "auswahl",
     "values": ("64", "32"), "default": "64",
     "note": "32 = der 32-Bit-Zweig (WOW6432Node)"},
    {"key": "uninstall", "label": "Beim Deinstallieren", "kind": "auswahl",
     "values": ("remove", "keep"), "default": "remove"},
)


def _command_specs(with_when):
    specs = [
        {"key": "name", "label": "Name (fuers Log)", "kind": "text",
         "required": True},
        {"key": "run", "label": "PowerShell", "kind": "code",
         "required": True, "height": 10, "line_end": True},
        {"key": "on_error", "label": "Bei Fehler", "kind": "auswahl",
         "values": ("fail", "warn"), "default": "fail",
         "note": "fail = Paket schlaegt fehl, warn = nur Warnung"},
    ]
    if with_when:
        specs.append(
            {"key": "when", "label": "Laeuft", "kind": "auswahl",
             "values": ("success", "always"), "default": "success",
             "note": "always = auch nach einem Fehlschlag der Installation"})
    return tuple(specs)


BLOCKS = (
    {"name": "pre.registry", "group": "Vorbereitung",
     "title": "Registry-Eintraege vor der Installation",
     "specs": _REGISTRY_SPECS, "columns": ("key", "name", "type", "value"),
     "before": ("[post]", "[[post.", "[cleanup]", "[uninstall]")},
    {"name": "pre.command", "group": "Vorbereitung",
     "title": "PowerShell-Befehle vor der Installation",
     "specs": _command_specs(False), "columns": ("name", "on_error", "run"),
     "before": ("[post]", "[[post.", "[cleanup]", "[uninstall]")},
    {"name": "post.registry", "group": "Nachbereitung",
     "title": "Registry-Eintraege nach der Installation",
     "specs": _REGISTRY_SPECS, "columns": ("key", "name", "type", "value"),
     "before": ("[cleanup]", "[uninstall]")},
    {"name": "post.command", "group": "Nachbereitung",
     "title": "PowerShell-Befehle nach der Installation",
     "specs": _command_specs(True), "columns": ("name", "when", "on_error", "run"),
     "before": ("[cleanup]", "[uninstall]")},
    {"name": "payload", "group": "Nach der Installation",
     "title": "Dateien aus payload/",
     "specs": (
         {"key": "from", "label": "Unterordner von payload/", "kind": "text",
          "note": "leer = der ganze Ordner payload/"},
         {"key": "to", "label": "Ziel auf dem Client", "kind": "text",
          "required": True, "note": "z. B. %ProgramFiles64Dir%\\Programm\\plugins"},
     ),
     "columns": ("from", "to"),
     "before": ("[detect]", "[install]", "[post]", "[[post.", "[cleanup]", "[uninstall]")},
    {"name": "property", "group": "Properties",
     "title": "Eigene Properties",
     "specs": (
         {"key": "name", "label": "Name", "kind": "text", "required": True,
          "note": "Kleinbuchstaben, Ziffern und _"},
         {"key": "type", "label": "Typ", "kind": "auswahl",
          "values": ("unicode", "bool"), "default": "unicode", "always": True},
         {"key": "description", "label": "Beschreibung", "kind": "code",
          "height": 3, "always": True},
         {"key": "values", "label": "Auswaehlbare Werte", "kind": "zeilen",
          "note": "ein Wert je Zeile; leer = freie Eingabe"},
         {"key": "default", "label": "Vorgabe", "kind": "wert", "always": True,
          "note": "bool: ja/nein; bei multivalue ein Wert je Zeile"},
         {"key": "multivalue", "label": "Mehrfachauswahl", "kind": "ja_nein"},
         {"key": "editable", "label": "Freie Eingabe", "kind": "ja_nein"},
         {"key": "required", "label": "Pflicht (leer -> failed)",
          "kind": "ja_nein"},
     ),
     "columns": ("name", "type", "default", "description"),
     "before": ("[install]", "[post]", "[[post.", "[cleanup]", "[uninstall]")},
)


def block_def(name):
    for entry in BLOCKS:
        if entry["name"] == name:
            return entry
    raise KeyError(name)


def _block_items(cfg, name):
    """Die Bloecke einer Art aus einer geladenen TOML-Tabelle."""
    node = cfg or {}
    parts = name.split(".")
    for part in parts[:-1]:
        node = node.get(part, {}) if isinstance(node, dict) else {}
    items = node.get(parts[-1], []) if isinstance(node, dict) else []
    return items if isinstance(items, list) else []


def load_blocks(cfg):
    """{name: [block, ...]} fuer alle Blockarten aus BLOECKE."""
    return {b["name"]: [dict(e) for e in _block_items(cfg, b["name"]) if isinstance(e, dict)]
            for b in BLOCKS}


def _generate():
    path = BUILD_DIR
    if path not in sys.path:
        sys.path.insert(0, path)
    try:
        import generate
        return generate
    except Exception:  # noqa: BLE001 - ohne Bauwerkzeug prueft der Bau
        return None


def _as_lines(value):
    if isinstance(value, list):
        return "\n".join(str(w) for w in value)
    return "" if value is None else str(value)


def _is_bool_property(entry):
    return str(entry.get("type", "unicode")) == "bool"


def block_texts(name, entry):
    """Ein Block als {angabe: Text}, so wie das Fenster ihn zeigt."""
    texts = {}
    for spec in block_def(name)["specs"]:
        key, kind = spec["key"], spec["kind"]
        if key not in entry:
            texts[key] = spec.get("default", "") if kind == "auswahl" else ""
            continue
        value = entry[key]
        if kind == "ja_nein" or isinstance(value, bool):
            texts[key] = "ja" if value else "nein"
        elif kind in ("zeilen", "wert"):
            texts[key] = _as_lines(value)
        else:
            texts[key] = str(value)
    return texts


def block_from_texts(name, texts, original=None):
    """
    Das Gegenstueck zu block_texts(): der Block, wie er in die Datei
    kommt. Angaben, die das Fenster nicht kennt, bleiben aus dem Original
    erhalten. Eine Angabe, deren Text sich nicht geaendert hat, behaelt
    ihren urspruenglichen Wert samt Datentyp - aus value = 1 wird nicht
    still value = "1".
    """
    original = dict(original or {})
    old_texts = block_texts(name, original)
    result = {}
    for spec in block_def(name)["specs"]:
        key, kind = spec["key"], spec["kind"]
        text = texts.get(key, "")
        text = text if kind in ("code", "zeilen", "wert") else text.strip()
        if key in original and text == old_texts.get(key):
            result[key] = original[key]
            continue
        if kind == "auswahl":
            if not text or (text == spec.get("default") and key not in original
                            and not spec.get("always")):
                continue
            result[key] = text
        elif kind == "ja_nein":
            if text in ("ja", "nein"):
                result[key] = text == "ja"
        elif kind == "zeilen":
            lines = [z.strip() for z in text.splitlines() if z.strip()]
            if lines or key in original:
                result[key] = lines
        elif kind == "code":
            text = text.rstrip()
            if not text and not spec.get("always") and key not in original:
                continue
            # Ein mehrzeiliger Befehl endet mit einem Zeilenumbruch - dann
            # steht das schliessende Trennzeichen in der Datei auf eigener
            # Zeile.
            if spec.get("line_end") and "\n" in text:
                text += "\n"
            result[key] = text
        elif kind == "wert":
            result[key] = _block_value(name, key, text, texts)
        else:
            if not text and not spec.get("always") and not spec.get("required") \
                    and key not in original:
                continue
            result[key] = text
    for key, value in original.items():
        if key not in result and key not in old_texts:
            result[key] = value
    return result


def _block_value(name, key, text, texts):
    """registry value und property default: die Form haengt am Typ."""
    lines = [z.strip() for z in text.splitlines() if z.strip()]
    if name.endswith("registry"):
        if texts.get("type", "string").strip() == "multistring":
            return lines
        return text.strip()
    # property default
    if texts.get("type", "unicode").strip() == "bool":
        return text.strip().lower() in ("ja", "true", "1")
    if texts.get("multivalue", "").strip() == "ja":
        return lines
    return text.strip()


def block_line(name, entry):
    """Die Spalten einer Zeile in der Tabelle des Fensters."""
    texts = block_texts(name, entry)
    line = []
    for key in block_def(name)["columns"]:
        text = " | ".join(t for t in texts.get(key, "").splitlines() if t.strip())
        line.append(text if len(text) <= 80 else text[:77] + "...")
    return tuple(line)


def check_block(name, entries, cfg=None):
    """
    Klartextfehler fuer die Bloecke einer Art, oder "". Dieselben
    Pruefungen wie beim Bauen; "cfg" ist der Rest der product.toml, soweit
    eine Pruefung ihn braucht.
    """
    generate = _generate()
    entries = [{k: v for k, v in e.items() if k != ORIGIN} for e in entries]
    for number, entry in enumerate(entries, start=1):
        for spec in block_def(name)["specs"]:
            value = entry.get(spec["key"])
            if spec.get("required") and (value is None or value == "" or value == []):
                return "[[{0}]] Nr. {1}: {2} fehlt.".format(
                    name, number, spec["label"])
            if spec["kind"] == "text" and isinstance(value, str) \
                    and any(ord(z) < 32 for z in value):
                return "[[{0}]] Nr. {1}: {2} enthaelt einen Zeilenumbruch.".format(
                    name, number, spec["label"])
    if generate is None:
        return ""
    try:
        if name in ("pre.registry", "post.registry"):
            section = name.split(".")[0]
            generate.registry_entries({section: {"registry": entries}}, section)
        elif name in ("pre.command", "post.command"):
            section = name.split(".")[0]
            generate.command_entries({section: {"command": entries}}, section)
        elif name == "property":
            generate.own_property_entries({"property": entries})
            names = [e.get("name") for e in entries]
            duplicate = sorted({n for n in names if names.count(n) > 1})
            if duplicate:
                return "Die Property " + ", ".join(duplicate) + " steht mehrfach da."
        elif name == "payload":
            for number, entry in enumerate(entries, start=1):
                for value in (entry.get("from", ""), entry.get("to", "")):
                    if "|" in str(value) or ">>" in str(value):
                        return ("[[payload]] Nr. {0}: Pfade duerfen weder '|' noch '>>' "
                                "enthalten.".format(number))
            if entries and ((cfg or {}).get("post", {}) or {}).get("payload_target"):
                return ("[[payload]] und [post] payload_target schliessen sich aus - "
                        "bitte das Ziel fuer payload/ leeren.")
    except generate.BuildError as error:
        return str(error)
    return ""


def check_blocks(blocks, values):
    """
    Widersprueche zwischen den Bloecken und den Feldern des Fensters,
    als Liste von Klartextfehlern. "values" wie bei check_fields().
    """
    error = []
    cfg = {"post": {"payload_target": str(values.get("post.payload_target", "")).strip()}}
    for name, entries in blocks.items():
        message = check_block(name, entries, cfg)
        if message:
            error.append(message)
    generate = _generate()
    if generate is not None and "install.property_args" in values:
        try:
            generate.property_arg_entries(
                {"property_args": from_text("zeilen", values["install.property_args"])},
                None, [{k: v for k, v in e.items() if k != ORIGIN}
                       for e in blocks.get("property", [])])
        except generate.BuildError as message:
            error.append(str(message))
    return error


# --- Schreiben ----------------------------------------------------------

def _toml_block_value(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_block_value(w) for w in value) + "]"
    text = str(value)
    if "\n" in text:
        # Literal: im PowerShell-Text bleiben \ und " so, wie sie dastehen.
        if "'''" not in text and not any(
                (ord(char) < 32 and char not in "\n\t") or char == "\x7f"
                for char in text):
            return "'''\n" + text + "'''"
        return toml_value("mehrzeilig", text)
    return _toml_string(text)


def render_block(name, entry):
    """Die Zeilen eines Blocks, Schluessel ausgerichtet wie in den Vorlagen."""
    order = [a["key"] for a in block_def(name)["specs"]]
    key = [k for k in order if k in entry]
    key += [k for k in entry if k not in key and k != ORIGIN]
    width = max((len(k) for k in key), default=0)
    lines = ["[[" + name + "]]"]
    for k in key:
        lines += (k.ljust(width) + " = " + _toml_block_value(entry[k])).split("\n")
    return lines


_SPEC_LINE = re.compile(r"^\s*([A-Za-z0-9_-]+)\s*=\s*")


def _comment_start(text):
    """Position eines Kommentars hinter einem Wert, oder -1."""
    in_text = None
    index = 0
    while index < len(text):
        char = text[index]
        if in_text:
            if char == "\\" and in_text == '"':
                index += 1
            elif char == in_text:
                in_text = None
        elif char in "\"'":
            in_text = char
        elif char == "#":
            return index
        index += 1
    return -1


def _block_adjust(lines, name, old, new):
    """
    Aendert in einem vorhandenen Block (lines[0] ist der Kopf) nur die
    Angaben, die sich geaendert haben: Reihenfolge, Ausrichtung und
    Kommentare am Zeilenende bleiben. None, wenn der Block dafuer zu
    ungewoehnlich aufgebaut ist - dann wird er neu geschrieben.
    """
    places = {}
    index = 1
    while index < len(lines):
        match = _SPEC_LINE.match(lines[index])
        if match:
            end = _end_multiline(lines, index)
            if end is None:
                return None
            value = lines[index][match.end():]
            if end == index and value.startswith("[") and value.count("[") != value.count("]"):
                return None          # Liste ueber mehrere Zeilen
            places[match.group(1)] = (index, end)
            index = end
        elif lines[index].strip() and not lines[index].lstrip().startswith("#"):
            return None
        index += 1
    if set(places) != set(old):
        return None

    result = list(lines)
    changes = sorted(((places[k], k) for k in old if k not in new or new[k] != old[k]),
                         reverse=True)
    for (beginning, end), k in changes:
        if k not in new:
            del result[beginning:end + 1]
            continue
        value_text = _toml_block_value(new[k])
        line = result[beginning]
        header = _SPEC_LINE.match(line).group(0)
        rest = line[len(header):]
        comment = _comment_start(rest) if end == beginning else -1
        body = header + value_text
        if comment >= 0 and "\n" not in value_text:
            column = len(header) + comment
            body += " " * max(column - len(body), 3) + rest[comment:]
        result[beginning:end + 1] = body.split("\n")
    added = [k for k in new if k not in old]
    if added:
        width = max(len(k) for k in list(new))
        last = len(result)
        while last > 1 and (not result[last - 1].strip()
                              or result[last - 1].lstrip().startswith("#")):
            last -= 1
        new_lines = []
        for k in added:
            new_lines += (k.ljust(width) + " = " + _toml_block_value(new[k])).split("\n")
        result[last:last] = new_lines
    return result


def _is_header(line):
    trimmed = line.strip()
    return trimmed.startswith("[") and not trimmed.startswith("[\"")


def _block_ranges(lines, name):
    """
    Wo die Bloecke einer Art in der Datei stehen: je Block (anfang, kopf,
    ende). anfang schliesst Kommentarzeilen unmittelbar darueber ein, ende
    ist exklusiv und laesst nachfolgende Leer- und Kommentarzeilen aus -
    die gehoeren zum Naechsten.
    """
    header_pattern = re.compile(r"^\s*\[\[\s*" + re.escape(name) + r"\s*\]\]\s*(#.*)?$")
    headers = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if _is_header(line):
            headers.append(index)
        elif "=" in line and not line.lstrip().startswith("#"):
            end = _end_multiline(lines, index)
            if end is None:
                raise ReviewError("Ein mehrzeiliger Text in product.toml endet nicht - "
                                  "bitte von Hand pruefen.")
            index = end
        index += 1
    ranges = []
    for number, header in enumerate(headers):
        if not header_pattern.match(lines[header]):
            continue
        next_one = headers[number + 1] if number + 1 < len(headers) else len(lines)
        end = next_one
        while end > header + 1 and (not lines[end - 1].strip()
                                   or lines[end - 1].lstrip().startswith("#")):
            end -= 1
        beginning = header
        while beginning > 0 and lines[beginning - 1].lstrip().startswith("#"):
            beginning -= 1
        ranges.append((beginning, header, end))
    return ranges


def _anchor(lines, name):
    """Wohin der erste Block einer Art kommt, die es noch nicht gibt."""
    before = block_def(name)["before"]
    for index, line in enumerate(lines):
        trimmed = line.strip()
        if _is_header(line) and trimmed.startswith(before):
            while index > 0 and lines[index - 1].lstrip().startswith("#"):
                index -= 1
            return index
    return len(lines)


def _without_blocks(cfg, name):
    """Eine tiefe Kopie ohne die Bloecke dieser Art - fuer den Vergleich."""
    result = copy.deepcopy(cfg)
    node = result
    parts = name.split(".")
    for part in parts[:-1]:
        node = node.get(part, {})
    if isinstance(node, dict):
        node.pop(parts[-1], None)
    # Eine durch das Entfernen leer gewordene Tabelle [pre] zaehlt nicht.
    if len(parts) > 1 and result.get(parts[0]) == {}:
        result.pop(parts[0])
    return result


def set_blocks(product_id, name, entries, log=print):
    """
    Schreibt die Bloecke einer Art. "entries" sind Dictionaries wie aus
    load_blocks(); HERKUNFT nennt den Platz des Blocks in der Datei (oder
    fehlt bei einem neuen).

    Unveraenderte Bloecke bleiben Zeichen fuer Zeichen stehen, geaenderte
    werden ersetzt - der Kommentar darueber bleibt -, entfernte samt
    Kommentar darueber geloescht. Bleibt die Reihenfolge, geschieht das
    jeweils an Ort und Stelle; sonst stehen danach alle Bloecke der Art
    dort, wo der erste stand.

    Vor dem Schreiben wird das Ergebnis gelesen: stimmen die Bloecke nicht
    genau oder hat sich sonst etwas veraendert, bleibt die Datei, wie sie
    war, und es gibt einen ReviewError.
    """
    path = os.path.join(product_path(product_id), "product.toml")
    with io.open(path, encoding="utf-8", newline="") as handle:
        original = handle.read()
    lines = original.splitlines()
    cfg = tomllib.loads(original)
    old = _block_items(cfg, name)
    new = [{k: v for k, v in e.items() if k != ORIGIN} for e in entries]
    if new == old:
        return False
    ranges = _block_ranges(lines, name)
    if len(ranges) != len(old):
        raise ReviewError(
            "[[{0}]]: in product.toml stehen {1} Bloecke, gefunden wurden {2}. Die Datei "
            "ist ungewoehnlich aufgebaut - bitte von Hand bearbeiten.".format(
                name, len(old), len(ranges)))

    chunks = []
    for entry, clean in zip(entries, new):
        origin = entry.get(ORIGIN)
        if isinstance(origin, int) and 0 <= origin < len(old):
            beginning, header, end = ranges[origin]
            if clean == old[origin]:
                chunks.append(lines[beginning:end])
            else:
                chunks.append(lines[beginning:header] + (
                    _block_adjust(lines[header:end], name, old[origin], clean)
                    or render_block(name, clean)))
        else:
            chunks.append(render_block(name, clean))

    origins = [e.get(ORIGIN) for e in entries]
    if old and origins == list(range(len(old))):
        for number in reversed(range(len(old))):
            beginning, _header, end = ranges[number]
            lines[beginning:end] = chunks[number]
    else:
        target = ranges[0][0] if ranges else _anchor(lines, name)
        for beginning, _header, end in reversed(ranges):
            while end < len(lines) and not lines[end].strip():
                end += 1
            del lines[beginning:end]
        indent = []
        for chunk in chunks:
            indent += chunk + [""]
        if not ranges:
            while target > 0 and target == len(lines) and not lines[target - 1].strip():
                lines.pop()
                target -= 1
            if indent and target > 0 and lines[target - 1].strip():
                indent = [""] + indent
        if target >= len(lines):
            while indent and not indent[-1].strip():
                indent.pop()
        lines[target:target] = indent

    text = _join_toml_lines(lines, original)
    try:
        checked = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ReviewError("[[{0}]]: das Ergebnis waere kein gueltiges TOML ({1}) - "
                          "product.toml bleibt unveraendert.".format(name, error))
    if _block_items(checked, name) != new or _without_blocks(checked, name) != \
            _without_blocks(cfg, name):
        raise ReviewError("[[{0}]]: das Ergebnis stimmt nicht mit der Eingabe ueberein - "
                          "product.toml bleibt unveraendert.".format(name))
    _write_toml(path, original, text, checked)
    log("  [[{0}]]: {1} Block/Bloecke (vorher {2})".format(name, len(new), len(old)))
    return True


def build_rules():
    if BUILD_DIR not in sys.path:
        sys.path.insert(0, BUILD_DIR)
    import generate
    return generate


def configuration_errors(cfg):
    return build_rules().configuration_errors(cfg)


def type_spec(installer_type):
    """
    Der Eintrag eines Installertyps aus der Tabelle in generate.py -
    die einzige Quelle fuer alles, was ein Typ ueber sich weiss.
    Unbekannter Typ oder nicht erreichbares Bauwerkzeug: leerer Eintrag,
    damit hier nichts abbricht.
    """
    path = BUILD_DIR
    if path not in sys.path:
        sys.path.insert(0, path)
    try:
        import generate
        return generate.INSTALLER_TYPES.get(installer_type, {})
    except Exception:  # noqa: BLE001
        return {}


def installer_types_with(key, value):
    """
    Alle Installertypen, bei denen ein Tabelleneintrag einen bestimmten
    Wert hat - z. B. alle mit detect_mode == "osbuild".

    Gebraucht fuer die typabhaengigen Felder im Bestaetigungsfenster:
    dort muss vor dem Oeffnen feststehen, bei welchen Typen ein Feld zu
    sehen ist, nicht erst beim Rendern.
    """
    path = BUILD_DIR
    if path not in sys.path:
        sys.path.insert(0, path)
    try:
        import generate
        return tuple(sorted(name for name, spec in generate.INSTALLER_TYPES.items()
                            if _installer_type_has(spec, key, value)))
    except Exception:  # noqa: BLE001
        return ()


def _installer_type_has(spec, key, value):
    """
    Ob ein Eintrag der Typtabelle eine Eigenschaft hat.

      * ein Tupel wie runtime_args: value ist darin enthalten
      * "platzhalter": die Installationsvorlage enthaelt {value} - so
        steht nirgends eine Liste der Typen, die msiProperties verstehen,
        die mit der Vorlage auseinanderlaufen koennte
      * sonst: Gleichheit, etwa detect_mode == "osbuild"
    """
    if key == "platzhalter":
        return "{" + value + "}" in str(spec.get("install", ""))
    existing = spec.get(key)
    if isinstance(existing, (list, tuple)):
        return value in existing
    return existing == value


def kinds_for_rule(rule):
    """
    Die Typen zu "nur_bei_regel": ein Paar (schluessel, wert) oder ein
    Tupel solcher Paare, von denen eines genuegt. addLocal braucht das -
    es wirkt bei MSI als ADDLOCAL und bei Inno als /COMPONENTS.
    """
    if rule and isinstance(rule[0], str):
        rule = (rule,)
    installer_types = set()
    for key, value in rule:
        installer_types.update(installer_types_with(key, value))
    return tuple(sorted(installer_types))


def needs_installer(product_id):
    """
    Ob dieser Pakettyp ueberhaupt eine Installerdatei hat. Die Antwort
    steht in derselben Tabelle wie die Silent-Schalter; ein unbekannter
    Typ gilt als "braucht einen", damit ein Tippfehler nicht still zum
    Ueberspringen fuehrt.
    """
    installer_type = load_toml(product_id).get("source", {}).get("type", "")
    return type_spec(installer_type).get("needs_installer", True)


def installer_type_legend():
    """
    Was die Installertypen bedeuten - der Mouse-Over am Feld Installertyp.
    Die Schluessel in der Auswahl sind kurz ("treiberpaket", "pftw");
    gemeint ist, was in TYPE_LABELS in generate.py daneben steht.
    """
    lines = []
    for name in known_installer_types():
        label = type_spec(name).get("label", "")
        lines.append("{0}  -  {1}".format(name, label) if label else name)
    return "\n".join(lines)


def known_installer_types():
    """
    Die gueltigen Installertypen - gelesen aus der Tabelle in
    generate.py, damit ein neuer Typ auch hier ohne Zutun erscheint.
    Die Tabelle bleibt die einzige Quelle; steht das Bauwerkzeug nicht
    zur Verfuegung, ist die Auswahl eben leer und das Feld frei
    beschreibbar.
    """
    path = BUILD_DIR
    if path not in sys.path:
        sys.path.insert(0, path)
    try:
        import generate
        return sorted(generate.INSTALLER_TYPES)
    except Exception:  # noqa: BLE001 - eine Auswahlliste ist kein Grund zum Abbruch
        return []


# ---------------------------------------------------------------------
# Zurueckschreiben
# ---------------------------------------------------------------------

def _todo_done(comment, value):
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
    if not str(value).strip():
        return False
    return comment.strip().upper().startswith("TODO")


def _remove_commented_out_note(lines, target, key):
    """
    Nimmt eine auskommentierte Musterzeile fuer denselben Schluessel weg,
    sobald der echte Wert danebensteht.

    newproduct.py legt [uninstall] possible und note als Vorschlag an -
    auskommentiert, weil ein leerer Eintrag hier etwas anderes bedeutet
    als gar keiner. Bleibt der Vorschlag stehen, behaupten Hinweis und
    Wert Verschiedenes, und die Fortsetzungszeilen des Hinweises erklaeren
    etwas, das laengst entschieden ist.
    """
    pattern = re.compile(r"^\s*#\s*" + re.escape(key) + r"\s*=")
    in_section = False
    index = 0
    while index < len(lines):
        trimmed = lines[index].strip()
        if trimmed.startswith("[") and trimmed.endswith("]"):
            if in_section:
                return
            in_section = (trimmed == target)
            index += 1
            continue
        if in_section and pattern.match(lines[index]):
            del lines[index]
            # Die eingerueckte Fortsetzung des Hinweises gehoert dazu.
            while (index < len(lines)
                   and lines[index].lstrip().startswith("#")
                   and not lines[index].lstrip().startswith("# ---")
                   and "=" not in lines[index]):
                del lines[index]
            return
        index += 1


def _end_multiline(lines, index):
    """
    Letzte Zeile einer vollstaendigen TOML-Zuweisung, einschliesslich
    mehrzeiliger Strings und Arrays; None bei unvollstaendiger Syntax.
    """
    for end in range(index, len(lines)):
        try:
            tomllib.loads("\n".join(lines[index:end + 1]))
        except tomllib.TOMLDecodeError:
            continue
        return end
    return None


def _join_toml_lines(lines, original):
    newline = "\r\n" if "\r\n" in original else "\n"
    return newline.join(lines) + (newline if not original or original.endswith("\n") else "")


def _write_toml(path, original, result, expected):
    try:
        actual = tomllib.loads(result)
    except tomllib.TOMLDecodeError as exc:
        raise ReviewError("Aenderung nicht uebernommen: " + str(exc)) from exc
    if actual != expected:
        raise ReviewError(
            "Aenderung nicht uebernommen: Die TOML-Schreibweise konnte "
            "nicht ohne Aenderung anderer Werte bearbeitet werden.")
    with tempfile.TemporaryDirectory(
            prefix=".ofw-edit-", dir=os.path.dirname(os.path.abspath(path))) as folder:
        staged = os.path.join(folder, "product.toml")
        with io.open(staged, "w", encoding="utf-8", newline="") as handle:
            handle.write(result)
        shutil.copymode(path, staged)
        with io.open(path, encoding="utf-8", newline="") as handle:
            if handle.read() != original:
                raise ReviewError("product.toml wurde zwischenzeitlich geaendert; "
                                  "bitte neu laden.")
        os.replace(staged, path)


def bump_package_version(path, log=print):
    with open(path, "rb") as handle:
        cfg = tomllib.load(handle)
    package = cfg.get("package", {})
    previous = package.get("version") if isinstance(package, dict) else None
    if isinstance(previous, str) and re.fullmatch(r"[0-9]+", previous.strip()):
        previous = int(previous)
    if isinstance(previous, bool) or not isinstance(previous, int):
        log("  WARNUNG: in product.toml steht keine ganzzahlige [package] "
            "version ({0!r}) - nicht erhoeht.".format(previous))
        return None
    new = previous + 1
    set_value(path, "package", "version", new, kind="zahl")
    log("  Paketversion {0} -> {1} (in product.toml)".format(previous, new))
    return new


def set_value(path, section, key, value, kind="text"):
    """
    Aendert einen einzelnen Wert in einer TOML-Datei, zeilenweise.

    Bewusst nicht ueber ein TOML-Modul: die Standardbibliothek kann TOML
    nur lesen, und ein Neuschreiben wuerde saemtliche Kommentare
    verlieren - gerade die erklaerenden, die den Dateien ihren Wert
    geben. Deshalb wird genau die eine Zeile ersetzt, alles andere
    bleibt Zeichen fuer Zeichen erhalten.

    "kind" bestimmt, wie der Wert dasteht - siehe toml_value(). Liefert
    die None, gehoert der Eintrag entfernt: so laesst sich ein einmal
    gesetztes possible = false ueber das Fenster wieder auf die Vorgabe
    des Installertyps zuruecknehmen.

    Fehlt die Sektion, wird sie angelegt. Frueher gab es hier nur ein
    False zurueck, und apply() verwarf die Eingabe stillschweigend
    - bei [uninstall] waere das der Normalfall gewesen, denn die Sektion
    fehlt in den meisten product.toml.

    Mehrzeilige Werte (\"\"\"...\"\"\") werden als Ganzes ersetzt - siehe
    _end_multiline().
    """
    with io.open(path, encoding="utf-8", newline="") as handle:
        original = handle.read()
    try:
        cfg = tomllib.loads(original)
        expected = copy.deepcopy(cfg)
    except tomllib.TOMLDecodeError as exc:
        raise ReviewError("product.toml ist ungueltig: " + str(exc)) from exc
    lines = original.splitlines()
    target = "[" + section + "]"
    in_section = False
    section_found = False
    section_header = -1
    last_line_of_section = -1
    key_pattern = re.compile(
        r"^\s*(?:" + re.escape(key) + r'|"' + re.escape(key)
        + r"\"|'" + re.escape(key) + r"')\s*=\s*")

    value_text = toml_value(kind, value)
    remove = value_text is None
    new_text = "" if remove else key + " = " + value_text
    if remove:
        expected.get(section, {}).pop(key, None)
    else:
        expected.setdefault(section, {})[key] = tomllib.loads(
            "value = " + value_text)["value"]

    def write():
        _write_toml(path, original, _join_toml_lines(lines, original), expected)

    skip_until = -1
    for index, line in enumerate(lines):
        if index <= skip_until:
            continue
        trimmed = line.strip()
        if trimmed.startswith("["):
            if in_section:
                break
            in_section = (tomllib.loads(trimmed) == tomllib.loads(target))
            section_found = section_found or in_section
            if in_section:
                section_header = index
            continue
        if "=" in line and not trimmed.startswith("#"):
            end = _end_multiline(lines, index)
            if end is None:
                raise ReviewError("Wert in product.toml ist nicht vollstaendig.")
            skip_until = end
        if not in_section:
            continue
        # Leerzeilen nicht mitzaehlen: ein fehlender Schluessel wird ans
        # Ende der Sektion gehaengt, und der gehoert zu den Eintraegen -
        # nicht hinter die Leerzeile, die den Abstand zur naechsten
        # Sektion haelt.
        if line.strip():
            last_line_of_section = index
        if key_pattern.match(line):
            end = _end_multiline(lines, index)
            if end is None:
                raise ReviewError(
                    "Der Wert {0}.{1} beginnt einen mehrzeiligen Text, der "
                    "nicht endet - bitte product.toml von Hand pruefen.".format(
                        section, key))
            if end > index or '"""' in line or "'''" in line:
                # Ein mehrzeiliger Wert wird als Ganzes ersetzt. Ein
                # Kommentar am Ende laesst sich dabei keiner Spalte mehr
                # zuordnen und entfaellt.
                header = key_pattern.match(line).group(0)
                if remove:
                    del lines[index:end + 1]
                else:
                    lines[index:end + 1] = (header + value_text).split("\n")
                write()
                return True
            if remove:
                del lines[index]
                write()
                return True
            # Einrueckung, Spaltenausrichtung und einen etwaigen Kommentar
            # am Zeilenende erhalten - die Dateien sind durchgehend
            # ausgerichtet, das soll eine Aenderung nicht zerstoeren.
            header = key_pattern.match(line).group(0)
            body = header + value_text
            comment = ""
            todo_route = False
            comment_index = _comment_start(line)
            if comment_index >= 0:
                before, to = line[:comment_index], line[comment_index + 1:]
                if _todo_done(to, value):
                    todo_route = True
                else:
                    gap = max(len(before) - len(body), 3)
                    comment = " " * gap + "#" + to
            lines[index] = body + comment
            if todo_route:
                # Ein Merkposten von newproduct.py geht ueber mehrere
                # Zeilen: der erste steht hinter dem Wert, die Fortsetzung
                # in eigenen Kommentarzeilen darunter. Nur den Kopf zu
                # entfernen liesse den Rumpf stehen - und der behauptet
                # dann etwas, das nicht mehr stimmt, etwa "probe.py
                # konnte den Typ nicht erkennen" hinter einem gesetzten
                # Typ.
                while (index + 1 < len(lines)
                       and lines[index + 1].strip().startswith("#")
                       and not lines[index + 1].lstrip().startswith("# ---")):
                    del lines[index + 1]
            write()
            return True

    # Der Schluessel steht noch nicht in der Datei.
    if remove:
        if expected != cfg:
            raise ReviewError("Der Schluessel konnte nicht sicher entfernt werden; "
                              "product.toml bleibt unveraendert.")
        return True          # nichts zu entfernen ist auch ein Erfolg

    if last_line_of_section >= 0:
        lines.insert(last_line_of_section + 1, new_text)
        _remove_commented_out_note(lines, target, key)
        write()
        return True

    if section_found:
        # Die Sektion ist da, aber leer.
        lines.insert(section_header + 1, new_text)
        _remove_commented_out_note(lines, target, key)
        write()
        return True

    # Sektion fehlt ganz: ans Dateiende. Das ist gueltiges TOML - eine
    # neue Tabelle beendet jede vorherige, und die Array-Tabellen
    # [[dependency]] und [[payload]] stehen in diesen Dateien nie zuletzt.
    while lines and not lines[-1].strip():
        lines.pop()
    lines += ["", target, new_text]
    write()
    return True


def write_changes(product_id, changed, log=print):
    """
    Alles, was das Fenster geaendert hat: Abhaengigkeiten, Bloecke und
    einfache Werte. Eine Stelle fuer beide Wege ins Fenster - Analysieren
    und Neues Paket anlegen.
    """
    changed = dict(changed)
    if "dependency" in changed:
        set_dependencies(product_id, changed.pop("dependency"), log)
    for name, entries in changed.pop(BLOCKS_KEY, {}).items():
        try:
            set_blocks(product_id, name, entries, log)
        except ReviewError as error:
            log("  NICHT uebernommen - " + str(error))
    return apply(product_id, changed, log)


def apply(product_id, values, log=print):
    """
    Schreibt die bestaetigten Felder zurueck. values ist ein Dictionary
    "section.key" -> Text aus dem Fenster, wie ihn collect() in
    "fields" beschreibt.

    Verglichen wird im selben Textraum, in dem auch angezeigt wird:
    blockingProcesses ist in der product.toml eine Liste, im Fenster
    "OUTLOOK, WINWORD". Ohne die gemeinsame Formatierung ueber as_text()
    saehe jedes Oeffnen nach einer Aenderung aus.
    """
    path = os.path.join(product_path(product_id), "product.toml")
    changed = 0
    before = load_toml(product_id)
    for tag, text in values.items():
        field = catalog_field(tag)
        if field is None:
            log("  uebergangen: " + str(tag) + " steht nicht im Feldkatalog.")
            continue
        kind = field["kind"]
        section, key = field["section"], field["key"]

        # Erst pruefen, dann umwandeln: from_text() wuerde bei einem
        # unbrauchbaren Zahlenwert mit einem ValueError abbrechen,
        # und der Aufrufer bekaeme statt einer Meldung eine Ausnahme.
        error = check_field_value(field, text)
        if error:
            log("  NICHT uebernommen - " + error)
            continue

        existing = before.get(section, {})
        previous = (as_text(kind, existing.get(key))
                  if key in existing else as_text(kind, None))
        if previous == as_text(kind, from_text(kind, text)):
            continue

        if set_value(path, section, key, from_text(kind, text), kind):
            log("  {0}.{1}: {2!r} -> {3!r}".format(
                section, key, previous, text))
            changed += 1
        else:
            # Frueher war das der stille Fall: keine Meldung, kein
            # Eintrag, und niemand erfuhr, dass die Eingabe verloren ist.
            log("  NICHT uebernommen: {0}.{1} liess sich in product.toml "
                "nicht setzen.".format(section, key))
    return changed


# ---------------------------------------------------------------------
# Ausgabe fuer den kopflosen Betrieb
# ---------------------------------------------------------------------

LEVELS_TEXT = {ERROR: "FEHLER ", WARNING: "WARNUNG", NOTE: "Hinweis"}


def log_report(review, log=print):
    """Schreibt die Befunde ins Protokoll - fuer --cli und das Panel."""
    for finding in review.get("findings", []):
        log("  " + LEVELS_TEXT[finding["level"]] + ": " + finding["text"])
