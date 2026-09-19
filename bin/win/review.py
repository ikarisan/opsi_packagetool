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

import io
import json
import os
import re
import sys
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
# skalierungsfaktor(). Tk zoomt erst hoch und tastet dann unter; ohne
# Deckel entstuende bei krummen Kantenlaengen ein absurdes Zwischenbild.
MAX_ZOOM = 8
MAX_ZWISCHENKANTE = 8192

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


# ---------------------------------------------------------------------
# Der Feldkatalog
# ---------------------------------------------------------------------
#
# Die einzige Beschreibung dessen, was im Bestaetigungsfenster steht.
# Sie wird an drei Stellen gebraucht - sammle() baut die Liste daraus,
# die Oberflaeche waehlt danach ihr Bedienelement, und uebernehmen()
# schlaegt Sektion und Art darin nach. Frueher stand das doppelt da,
# einmal als Liste in sammle() und einmal als Dictionary in
# uebernehmen(); ein neues Feld brauchte beide, und wer nur eines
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
#               ebenso, mit AUFGABEN_VORGABE als drittem Zustand;
#               "setuptyp" ist einer der Setup-Typen oder AUFGABEN_VORGABE.
# gruppe        Registerkarte im Fenster; die Reihenfolge steht in GRUPPEN
# aus_probe     optional: Feld aus probe.json, das einspringt, solange in
#               product.toml nichts steht
# form          optional: eine inhaltliche Regel ueber die Art hinaus,
#               siehe pruefe_feldwert()
# werte         optional bei "auswahl": die festen Moeglichkeiten. Ohne
#               sie bietet die Auswahl die Installertypen an.
# bereich       optional bei "ganzzahl": (kleinster, groesster) Wert
# hoehe         optional bei "mehrzeilig": sichtbare Zeilen im Fenster
# nur_bei_typ   optional: Tupel von Installertypen, bei denen das Feld zu
#               sehen ist
# nur_bei_regel optional: dasselbe, aber aus der Typtabelle abgeleitet -
#               (schluessel, wert) fuer typen_mit(), oder ein Tupel
#               mehrerer solcher Paare, von denen eines genuegt. Ein neuer
#               Typ mit derselben Eigenschaft erscheint damit von selbst.

# Die Auswahl fuer ja_nein_leer. Bewusst dreiwertig und keine
# Ankreuzflaeche: [uninstall] possible kennt drei Zustaende - nicht
# gesetzt (dann entscheidet der Installertyp), ja, nein. Eine
# Ankreuzflaeche koennte den ersten nicht ausdruecken und schriebe
# stillschweigend false, wo gar nichts stehen sollte.
VORGABE = "(Vorgabe des Installertyps)"
JA_NEIN = (VORGABE, "ja", "nein")

# Die Aufgaben eines Inno-Setups kennen ebenfalls drei Zustaende, und
# zwei davon saehen als Liste gleich aus: [install] tasks fehlt (der
# Installer entscheidet) und tasks = [] (ausdruecklich keine). Im Fenster
# steht fuer den ersten dieser Text, fuer den zweiten ein leeres Feld.
AUFGABEN_VORGABE = "(Vorgabe des Installers)"

# Die Registerkarten des Bestaetigungsfensters, in dieser Reihenfolge.
# Weitgehend die Sektionen der product.toml - nur die kleinsten sind
# zusammengelegt, damit keine Karte mit zwei Feldern entsteht: [product]
# und [source] bilden zusammen "Produkt", [uninstall] und [cleanup]
# zusammen "Deinstallation" (Aufraeumen heisst hier: was der Deinstaller
# stehen laesst).
#
# [install] ist dagegen geteilt. Was den Installeraufruf bildet, hat eine
# eigene Karte samt Vorschau der fertigen Zeile. Zusammen mit den
# uebrigen Installationsfeldern haette diese eine Karte das ganze Fenster
# ueber die Bildschirmhoehe gehoben - es ist so hoch wie seine hoechste
# Karte. Sie ist auch die einzige, die ganz verschwinden darf: bei einem
# Typ ohne Installeraufruf (files) steht darauf nichts.
GRUPPEN = ("Produkt", "Erkennung", "Installeraufruf", "Properties", "Installation",
           "Vorbereitung", "Nach der Installation", "Nachbereitung", "Deinstallation")

# Die Erkennungswege - dieselben wie DETECT_MODES in generate.py; ein Test
# haelt beide gleich. Hier als Abschrift, weil der Katalog beim Laden des
# Moduls feststehen muss und generate.py nur bei Bedarf geladen wird.
ERKENNUNGSWEGE = ("", "osbuild", "kb", "bios")

FELDER = (
    {"schluessel": "name", "sektion": "product", "art": "text",
     "gruppe": "Produkt", "beschriftung": "Anzeigename",
     "aus_probe": "product_name"},
    {"schluessel": "description", "sektion": "product", "art": "text",
     "gruppe": "Produkt", "beschriftung": "Beschreibung"},
    # In opsi der "Hinweis" zum Produkt. Oft mehrzeilig ("""...""") -
    # setze_wert() ersetzt dann den ganzen Block.
    {"schluessel": "advice", "sektion": "product", "art": "mehrzeilig",
     "gruppe": "Produkt", "beschriftung": "Hinweis", "hoehe": 3},
    # Das Bild, das opsi-script waehrend der Installation am Client
    # zeigt. Bis hierher war es das einzige Feld, das nur von Hand ging -
    # Datei ins Produktverzeichnis legen, Namen eintippen, und ob es
    # taugt sah man erst auf einem Client. Entsprechend war es in allen
    # Produkten leer.
    {"schluessel": "icon", "sektion": "product", "art": "datei",
     "gruppe": "Produkt", "beschriftung": "Bild im Installationsfenster"},

    {"schluessel": "type", "sektion": "source", "art": "auswahl",
     "gruppe": "Produkt", "beschriftung": "Installertyp",
     "aus_probe": "detected_type"},
    {"schluessel": "version", "sektion": "source", "art": "text",
     "gruppe": "Produkt", "beschriftung": "Version (leer = aus der Datei)"},
    {"schluessel": "url", "sektion": "source", "art": "text",
     "gruppe": "Produkt", "beschriftung": "Download-Adresse",
     "form": "url", "nur_bei_regel": ("needs_installer", True)},
    # Die Versionspruefung. Getrennt von der Download-Adresse, weil beide
    # selten dieselbe sind: geladen wird die Datei, gefragt wird eine
    # Auskunft. Wo die Adresse herkommt, steht in howto.md; der Menuepunkt
    # "Pruefadresse suchen" traegt sie ein.
    {"schluessel": "checkUrl", "sektion": "source", "art": "text",
     "gruppe": "Produkt", "beschriftung": "Versionspruefung: Adresse",
     "form": "url"},
    {"schluessel": "checkJson", "sektion": "source", "art": "text",
     "gruppe": "Produkt",
     "beschriftung": "Versionspruefung: Feld im JSON (leer = Rohtext)"},
    {"schluessel": "checkXml", "sektion": "source", "art": "text",
     "gruppe": "Produkt",
     "beschriftung": "Versionspruefung: Pfad im XML (statt checkJson)"},
    {"schluessel": "checkRegex", "sektion": "source", "art": "text",
     "gruppe": "Produkt",
     "beschriftung": "Versionspruefung: Ausdruck, Gruppe 1 zaehlt"},
    {"schluessel": "checkReplace", "sektion": "source", "art": "text",
     "gruppe": "Produkt",
     "beschriftung": "Versionspruefung: Ersatz, \\1 und \\2 wie bei re.sub"},
    {"schluessel": "version", "sektion": "package", "art": "zahl",
     "gruppe": "Produkt", "beschriftung": "Paketversion"},
    # opsi erlaubt -100 bis 100; hoeher wird frueher installiert.
    {"schluessel": "priority", "sektion": "product", "art": "ganzzahl",
     "gruppe": "Produkt", "beschriftung": "Prioritaet (-100 bis 100)",
     "bereich": (-100, 100)},
    {"schluessel": "licenseRequired", "sektion": "product",
     "art": "ja_nein_leer", "gruppe": "Produkt",
     "beschriftung": "Lizenz erforderlich"},
    {"schluessel": "min_os_build", "sektion": "product", "art": "text",
     "gruppe": "Produkt", "form": "buildnummer",
     "beschriftung": "Mindest-Windows-Build (leer = keine Pruefung)"},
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
    {"schluessel": "command", "sektion": "install", "art": "text",
     "gruppe": "Installeraufruf", "beschriftung": "Installationsbefehl",
     "nur_bei_typ": ("generic",)},

    {"schluessel": "displayName", "sektion": "detect", "art": "text",
     "gruppe": "Erkennung", "beschriftung": "Erkennungsmuster"},
    # Alternative zum Erkennungsmuster, nicht typgebunden: manche
    # Produkte hinterlassen keinen Uninstall-Eintrag, ihre Version laesst
    # sich aber abfragen. Steht immer im Fenster, damit sichtbar ist,
    # dass es diesen Weg gibt.
    {"schluessel": "exePath", "sektion": "detect", "art": "text",
     "gruppe": "Erkennung",
     "beschriftung": "Programmdatei (Rueckfallebene)"},
    {"schluessel": "msiProductCode", "sektion": "detect", "art": "text",
     "gruppe": "Erkennung", "form": "guid",
     "beschriftung": "MSI-ProductCode (leer = aus der Datei)",
     "nur_bei_regel": ("platzhalter", "msi_properties")},
    {"schluessel": "mode", "sektion": "detect", "art": "auswahl",
     "gruppe": "Erkennung", "werte": ERKENNUNGSWEGE,
     "beschriftung": "Erkennungsweg (leer = automatisch)"},
    {"schluessel": "versionCommand", "sektion": "detect", "art": "text",
     "gruppe": "Erkennung",
     "beschriftung": "Versionsbefehl (statt Erkennungsmuster)"},
    # Der Zielwert ist der Angelpunkt der Nachpruefung - ein Zahlendreher
    # faellt sonst erst auf dem Client auf, und zwar nach dem Neustart.
    {"schluessel": "targetBuild", "sektion": "detect", "art": "text",
     "gruppe": "Erkennung",
     "beschriftung": "Ziel-Buildnummer (z. B. 26200.9168)",
     "nur_bei_regel": ("detect_mode", "osbuild")},
    # Die Alternative dazu, und fuer jedes .msu ausser dem
    # Kumulativupdate der richtige Weg: ein .NET-Rollup, ein
    # Servicing-Stack-Update oder die Defender-Plattform aendern die
    # Windows-Buildnummer nicht.
    {"schluessel": "kb", "sektion": "detect", "art": "text",
     "gruppe": "Erkennung",
     "beschriftung": "KB-Nummer (statt Ziel-Buildnummer)",
     "nur_bei_regel": ("detect_mode", "osbuild")},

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
    # derselben Karte - siehe vorschau_aufruf().
    {"schluessel": "msiProperties", "sektion": "install", "art": "zeilen",
     "gruppe": "Installeraufruf",
     "beschriftung": "MSI-Eigenschaften (je Zeile NAME=Wert)",
     "form": "msi_eigenschaft",
     "nur_bei_regel": ("platzhalter", "msi_properties")},
    # Nur Inno: die Setup-Typen, die der jeweilige Installer anbietet -
    # gelesen aus der Datei, nie fest vorgegeben. Vorgabe der Property
    # "setup_type", am Client zu /TYPE= - siehe resolve_setup_type().
    {"schluessel": "transform", "sektion": "source", "art": "text",
     "gruppe": "Installeraufruf",
     "beschriftung": "Transform-Datei (.mst, relativ zum Produkt)",
     "nur_bei_regel": ("runtime_args", "transform")},
    {"schluessel": "setupType", "sektion": "install", "art": "setuptyp",
     "gruppe": "Installeraufruf", "beschriftung": "Setup-Typ",
     "nur_bei_regel": ("runtime_args", "setuptype")},
    {"schluessel": "addLocal", "sektion": "install", "art": "features",
     "gruppe": "Installeraufruf",
     "beschriftung": "Features (leer = Standardumfang)",
     "nur_bei_regel": (("runtime_args", "addlocal"),
                       ("runtime_args", "components"))},
    # Nur Inno: Verknuepfungen, Kontextmenue, PATH ... Die Vorgabe der
    # Property "tasks", am Client zu /TASKS= - siehe resolve_tasks() in
    # generate.py.
    {"schluessel": "tasks", "sektion": "install", "art": "aufgaben",
     "gruppe": "Installeraufruf", "beschriftung": "Aufgaben",
     "nur_bei_regel": ("runtime_args", "tasks")},
    {"schluessel": "args", "sektion": "install", "art": "text",
     "gruppe": "Installeraufruf", "beschriftung": "Zusaetzliche Argumente",
     "form": "argumente",
     "nur_bei_regel": ("runtime_args", "extra")},
    # Argumente mit Werten aus eigenen Properties - je Zeile eine Einheit,
    # die bei leerer Property ganz entfaellt. Siehe property_arg_entries()
    # in generate.py; die Properties selbst stehen als [[property]] in der
    # Datei.
    {"schluessel": "property_args", "sektion": "install", "art": "zeilen",
     "gruppe": "Installeraufruf",
     "beschriftung": "Argumente aus Properties (je Zeile, z. B. SERVER=\"{property:name}\")",
     "form": "property_args",
     "nur_bei_regel": ("runtime_args", "extra")},
    # Umgebungsvariablen nur fuer den Installer - er laeuft dann ueber
    # cmd.exe, siehe environment_entries() in generate.py. Nicht bei
    # Typen, deren Arbeit ein Dienst erledigt (MSI, MSU).
    {"schluessel": "environment", "sektion": "install", "art": "umgebung",
     "gruppe": "Installeraufruf",
     "beschriftung": "Umgebungsvariablen (je Zeile NAME=Wert)",
     "nur_bei_regel": ("environment", True)},

    {"schluessel": "blockingProcesses", "sektion": "install", "art": "liste",
     "gruppe": "Installation",
     "beschriftung": "Verhindern die Installation"},
    # Zwei verschiedene Listen, absichtlich getrennt: die obere
    # verhindert die Installation, diese hier nur den automatischen
    # Neustart danach. Sie ist typunabhaengig - ein Dell-BIOS profitiert
    # davon genauso wie ein Windows-Update.
    {"schluessel": "rebootBlockingProcesses", "sektion": "install",
     "art": "liste", "gruppe": "Installation",
     "beschriftung": "Verhindern den automatischen Neustart (Vorgabe)"},
    {"schluessel": "minSpaceMB", "sektion": "install", "art": "zahl",
     "gruppe": "Installation", "beschriftung": "Freier Platz noetig (MB)"},
    {"schluessel": "exitCodesOk", "sektion": "install", "art": "zahlenliste",
     "gruppe": "Installation",
     "beschriftung": "Erfolgreiche Exitcodes (leer = 0, 3010, 1641)"},
    # Nicht dasselbe wie [uninstall] possible, auch wenn es sich aehnlich
    # liest. Hier geht es allein um die AKTUALISIERUNG: soll die
    # Vorversion vorher weichen oder darf der Installer darueber? Edge
    # wechselt mit jeder Ausgabe den ProductCode, weshalb das Framework
    # sonst jedes Mal zuerst entfernt - unnoetig, und der msiexec-Aufruf
    # zum Deinstallieren soll trotzdem erhalten bleiben.
    {"schluessel": "overinstall", "sektion": "install", "art": "ja_nein_leer",
     "gruppe": "Installation",
     "beschriftung": "Beim Aktualisieren ueberinstallieren"},

    # Nicht jedes Produkt laesst sich entfernen. Wichtiger als die
    # Deinstallation ist dabei das AKTUALISIEREN: ohne diese Angabe will
    # das Framework zuerst die Vorversion entfernen, findet keinen Weg
    # und bricht ab - das Update scheitert an einem Schritt, den es gar
    # nicht braucht.
    {"schluessel": "possible", "sektion": "uninstall", "art": "ja_nein_leer",
     "gruppe": "Deinstallation", "beschriftung": "Laesst sich deinstallieren"},
    {"schluessel": "note", "sektion": "uninstall", "art": "text",
     "gruppe": "Deinstallation",
     "beschriftung": "Begruendung, wenn nicht"},
    {"schluessel": "command", "sektion": "uninstall", "art": "text",
     "gruppe": "Deinstallation",
     "beschriftung": "Eigener Deinstallationsbefehl"},

    {"schluessel": "paths", "sektion": "cleanup", "art": "liste",
     "gruppe": "Deinstallation",
     "beschriftung": "Reste, die der Deinstaller stehen laesst"},
    # Zeilen statt Komma: ein Registry-Schluessel darf ein Komma enthalten.
    {"schluessel": "registry", "sektion": "cleanup", "art": "zeilen",
     "gruppe": "Deinstallation",
     "beschriftung": "Registry-Reste (je Zeile ein Schluessel)"},

    {"schluessel": "services", "sektion": "post", "art": "liste",
     "gruppe": "Nach der Installation",
     "beschriftung": "Dienste abschalten (Selbstaktualisierung)"},
    {"schluessel": "tasks", "sektion": "post", "art": "liste",
     "gruppe": "Nach der Installation",
     "beschriftung": "Geplante Aufgaben abschalten"},
    {"schluessel": "icon_name", "sektion": "post", "art": "text",
     "gruppe": "Nach der Installation",
     "beschriftung": "Desktop-Verknuepfung: Name"},
    {"schluessel": "icon_target", "sektion": "post", "art": "text",
     "gruppe": "Nach der Installation",
     "beschriftung": "Desktop-Verknuepfung: Ziel"},
    {"schluessel": "icon_working_dir", "sektion": "post", "art": "text",
     "gruppe": "Nach der Installation",
     "beschriftung": "Desktop-Verknuepfung: Arbeitsverzeichnis"},
    {"schluessel": "payload_target", "sektion": "post", "art": "text",
     "gruppe": "Nach der Installation",
     "beschriftung": "Ziel fuer payload/ (Altform, nicht mit [[payload]])"},
)


def feld_id(feld):
    """
    Der Name, unter dem ein Feld zwischen Auswertung und Oberflaeche
    gehandelt wird.

    Sektion und Schluessel zusammen, nicht der Schluessel allein:
    [install] command und [uninstall] command heissen beide "command"
    und wuerden einander im Fenster ueberschreiben.
    """
    return feld["sektion"] + "." + feld["schluessel"]


def katalog_feld(kennung):
    for feld in FELDER:
        if feld_id(feld) == kennung:
            return feld
    return None


def als_text(art, wert):
    """
    Der Wert, wie er im Fenster steht.

    Anzeige und Vergleich muessen denselben Text benutzen, sonst sieht
    jedes Oeffnen nach einer Aenderung aus: in product.toml ist
    blockingProcesses eine Liste, im Fenster "OUTLOOK, WINWORD".
    """
    if art == "setuptyp":
        return str(wert).strip() if wert not in (None, "") else AUFGABEN_VORGABE
    if art == "aufgaben":
        if wert is None:
            return AUFGABEN_VORGABE
        return ", ".join(str(x) for x in wert) if isinstance(wert, (list, tuple)) \
            else str(wert)
    if art in ("liste", "features"):
        if isinstance(wert, (list, tuple)):
            return ", ".join(str(x) for x in wert)
        return str(wert or "")
    if art == "zeilen":
        if isinstance(wert, (list, tuple)):
            return "\n".join(str(x) for x in wert)
        return str(wert or "")
    if art == "zahlenliste":
        if isinstance(wert, (list, tuple)):
            return ", ".join(str(x) for x in wert)
        return "" if wert is None else str(wert)
    if art == "umgebung":
        if isinstance(wert, dict):
            return "\n".join("{0}={1}".format(n, w) for n, w in wert.items())
        return str(wert or "")
    if art == "ja_nein_leer":
        if wert is True:
            return "ja"
        if wert is False:
            return "nein"
        return VORGABE
    if wert is None:
        return ""
    return str(wert)


def aus_text(art, text):
    """
    Umgekehrt: was aus dem Fenster kommt, als Python-Wert. None heisst
    "der Eintrag gehoert aus der Datei entfernt".
    """
    text = (text or "").strip()
    if art == "setuptyp":
        return None if text in ("", AUFGABEN_VORGABE) else text
    if art == "aufgaben":
        if text == AUFGABEN_VORGABE:
            return None
        return [teil.strip() for teil in text.split(",") if teil.strip()]
    if art in ("liste", "features"):
        return [teil.strip() for teil in text.split(",") if teil.strip()]
    if art == "zeilen":
        return [teil.strip() for teil in text.splitlines() if teil.strip()]
    if art == "zahlenliste":
        teile = [teil.strip() for teil in text.split(",") if teil.strip()]
        return [int(teil) for teil in teile] if teile else None
    if art == "ganzzahl":
        return int(text) if text else None
    if art == "umgebung":
        # Nur am ersten "=" trennen: der Wert darf selbst eines enthalten.
        # Leerzeichen um den Namen fallen weg, im Wert bleiben sie.
        umgebung = {}
        for zeile in text.splitlines():
            if zeile.strip():
                name, _gleich, wert = zeile.partition("=")
                umgebung[name.strip()] = wert
        return umgebung
    if art == "ja_nein_leer":
        if text == "ja":
            return True
        if text == "nein":
            return False
        return None
    if art == "zahl":
        return int(text) if text else None
    return text


def pruefe_feldwert(feld, text):
    """
    Klartextfehler oder "" - dasselbe Muster wie pruefe() in
    msuimport.py.

    Als reine Funktion, damit sie sich testen laesst und im kopflosen
    Betrieb dieselbe Regel gilt wie im Fenster.
    """
    text = (text or "").strip()
    art = feld.get("art", "text")
    if art == "zahl" and text:
        if not text.isdigit() or int(text) <= 0:
            return ("{0}: '{1}' ist keine Zahl. Erwartet wird eine ganze "
                    "Zahl groesser null, oder nichts.".format(
                        feld["beschriftung"], text))
    if art == "ganzzahl" and text:
        if not re.fullmatch(r"-?\d+", text):
            return ("{0}: '{1}' ist keine ganze Zahl.".format(
                feld["beschriftung"], text))
        bereich = feld.get("bereich")
        if bereich and not bereich[0] <= int(text) <= bereich[1]:
            return ("{0}: {1} liegt nicht zwischen {2} und {3}.".format(
                feld["beschriftung"], text, bereich[0], bereich[1]))
    if art == "zahlenliste":
        for teil in text.split(","):
            if teil.strip() and not re.fullmatch(r"-?\d+", teil.strip()):
                return ("{0}: '{1}' ist keine ganze Zahl. Erwartet werden "
                        "Zahlen mit Komma, z. B. 0, 3010.".format(
                            feld["beschriftung"], teil.strip()))
    if art == "auswahl" and feld.get("werte") is not None \
            and text not in feld["werte"]:
        return "{0}: '{1}' ist keine der Moeglichkeiten {2}.".format(
            feld["beschriftung"], text,
            ", ".join(w or '""' for w in feld["werte"]))
    if art == "ja_nein_leer" and text not in JA_NEIN:
        return "{0}: '{1}' ist keine der Moeglichkeiten {2}.".format(
            feld["beschriftung"], text, ", ".join(JA_NEIN))
    if art == "datei" and text:
        erlaubt = icon_endungen()
        if erlaubt and not text.lower().endswith(erlaubt):
            return ("{0}: '{1}' hat keine der moeglichen Endungen {2}."
                    .format(feld["beschriftung"], text, ", ".join(erlaubt)))
    if art == "umgebung" and text:
        fehler = _pruefe_umgebung(text)
        if fehler:
            return "{0}: {1}".format(feld["beschriftung"], fehler)
    form = feld.get("form", "")
    if form == "guid" and text and not re.fullmatch(
            r"\{[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-"
            r"[0-9A-Fa-f]{12}\}", text):
        return ("{0}: '{1}' hat nicht die Form "
                "{{XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX}}.".format(
                    feld["beschriftung"], text))
    if form == "buildnummer" and text and not re.fullmatch(r"\d+(\.\d+)*", text):
        return ("{0}: '{1}' ist keine Buildnummer, z. B. 19045 oder "
                "26100.4061.".format(feld["beschriftung"], text))
    if form == "url" and text and not re.match(r"https?://", text):
        return ("{0}: '{1}' beginnt nicht mit http:// oder https://.".format(
            feld["beschriftung"], text))
    if form == "msi_eigenschaft":
        for eintrag in aus_text("zeilen", text):
            fehler = _pruefe_msi_eigenschaft(eintrag)
            if fehler:
                return "{0}: {1}".format(feld["beschriftung"], fehler)
    if form == "argumente" and "{property:" in text:
        return ("{0}: {{property:...}} wirkt hier nicht - solche Argumente "
                "gehoeren in 'Argumente aus Properties'.".format(feld["beschriftung"]))
    if form == "argumente" and re.search(r"\$\w+\$", text):
        return ("{0}: etwas der Form $Name$ ersetzt opsi-script am Client nicht. "
                "Eigene Properties gehoeren als {{property:name}} in 'Argumente aus "
                "Properties'.".format(feld["beschriftung"]))
    if form == "property_args" and text:
        fehler = _pruefe_property_args(text)
        if fehler:
            return "{0}: {1}".format(feld["beschriftung"], fehler)
    if form == "argumente" and '"' in text and "'" in text:
        # Dieselbe Grenze wie o_str() in generate.py, nur frueher: dort
        # bricht der Bau ab, lange nachdem das Fenster zu ist.
        return ("{0}: enthaelt einfache UND doppelte Anfuehrungszeichen. "
                "opsi-script kann einen solchen Wert nicht darstellen - bitte "
                "nur eine der beiden Sorten verwenden.".format(
                    feld["beschriftung"]))
    return ""


# Name einer MSI-Eigenschaft. Windows Installer uebernimmt von der
# Kommandozeile nur OEFFENTLICHE Eigenschaften, und oeffentlich ist eine
# Eigenschaft genau dann, wenn ihr Name keine Kleinbuchstaben enthaelt.
_MSI_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*")


def _pruefe_msi_eigenschaft(eintrag):
    """
    Klartextfehler fuer einen Eintrag aus msiProperties, oder "".

    Jede dieser Regeln steht fuer einen Aufruf, der sich bauen laesst und
    am Client still etwas anderes tut als gemeint.
    """
    if eintrag.startswith("/"):
        return ("'{0}' ist ein Schalter, keine Eigenschaft. Schalter gehoeren "
                "in 'Zusaetzliche Argumente'.".format(eintrag))
    name, gleich, wert = eintrag.partition("=")
    if not gleich or not _MSI_NAME.fullmatch(name):
        return ("'{0}' hat nicht die Form NAME=Wert, z. B. ALLUSERS=1."
                .format(eintrag))
    if name != name.upper():
        return ("'{0}': msiexec uebernimmt von der Kommandozeile nur "
                "oeffentliche Eigenschaften, und deren Name ist durchgehend "
                "grossgeschrieben. '{1}' wuerde still verworfen - gemeint "
                "ist vermutlich {2}.".format(eintrag, name, name.upper()))
    if name.upper() == "ADDLOCAL":
        return ("ADDLOCAL gehoert nicht hierher, sondern ins Feld Features. "
                "Nur von dort wird es zur Property 'features', die sich je "
                "Client aendern laesst; hier stuende es ein zweites Mal im "
                "Aufruf.")
    if name.upper() == "TRANSFORMS":
        return ("TRANSFORMS gehoert nicht hierher: das Framework setzt es "
                "selbst aus [source] transform.")
    if "'" in wert or "$" in wert:
        return ("'{0}': einfache Anfuehrungszeichen und '$' sind in einer "
                "MSI-Eigenschaft nicht moeglich. Der Aufruf steht in "
                "opsi-script in einer Zeichenkette, die das eine als Ende "
                "und das andere als Variable liest.".format(eintrag))
    if re.search(r"\s", wert) and not (len(wert) >= 2 and wert[0] == wert[-1] == '"'):
        return ("'{0}': ein Wert mit Leerzeichen gehoert in doppelte "
                "Anfuehrungszeichen, sonst liest msiexec nur den Teil bis zum "
                "ersten Leerzeichen: {1}=\"{2}\"".format(eintrag, name, wert))
    return ""


def _pruefe_property_args(text):
    """
    Klartextfehler fuer das Feld Argumente aus Properties, oder "". Die
    Regeln stehen in generate.property_arg_entries(); ob es die Property
    gibt, prueft erst der Bau - das Fenster kennt die [[property]]-Bloecke
    nicht.
    """
    pfad = BUILD_DIR
    if pfad not in sys.path:
        sys.path.insert(0, pfad)
    try:
        import generate
    except Exception:  # noqa: BLE001 - ohne Bauwerkzeug prueft der Bau
        return ""
    try:
        generate.property_arg_entries({"property_args": aus_text("zeilen", text)})
    except generate.BuildError as fehler:
        return str(fehler)
    return ""


def _pruefe_umgebung(text):
    """
    Klartextfehler fuer das Feld Umgebungsvariablen, oder "". Die Regeln
    selbst stehen in generate.environment_entries() - hier kommt nur
    dazu, was im Fenster, aber nicht in der TOML-Tabelle vorkommen kann:
    eine Zeile ohne "=" und derselbe Name zweimal.
    """
    namen = []
    for zeile in text.splitlines():
        if not zeile.strip():
            continue
        name, gleich, _wert = zeile.partition("=")
        if not gleich or not name.strip():
            return "'{0}' hat nicht die Form NAME=Wert.".format(zeile.strip())
        if name.strip().upper() in namen:
            return "{0} steht zweimal da.".format(name.strip())
        namen.append(name.strip().upper())
    pfad = BUILD_DIR
    if pfad not in sys.path:
        sys.path.insert(0, pfad)
    try:
        import generate
    except Exception:  # noqa: BLE001 - ohne Bauwerkzeug prueft der Bau
        return ""
    try:
        # Der Typ spielt fuer die Form keine Rolle; das Feld ist bei
        # Typen ohne Wirkung ohnehin ausgeblendet.
        generate.environment_entries({"environment": aus_text("umgebung", text)},
                                     "generic")
    except generate.BuildError as fehler:
        return str(fehler).replace("[install] environment: ", "")
    return ""


def icon_endungen():
    """
    Die Endungen, die generate.py fuer das Bild zulaesst. Von dort
    gelesen und nicht abgeschrieben - eine zweite Liste waere genau die
    Art Doppelpflege, die hier schon einmal danebengegangen ist.
    """
    pfad = BUILD_DIR
    if pfad not in sys.path:
        sys.path.insert(0, pfad)
    try:
        import generate
        return tuple(generate.ICON_ENDUNGEN)
    except Exception:  # noqa: BLE001 - ohne Bauwerkzeug keine Aussage
        return ()


def bildmasse(pfad):
    """(breite, hoehe) eines Bildes - die Auswertung steht in generate.py."""
    verz = BUILD_DIR
    if verz not in sys.path:
        sys.path.insert(0, verz)
    try:
        import generate
        return generate.bildmasse(pfad)
    except Exception:  # noqa: BLE001
        return (0, 0)


def icon_kante():
    """Die Kantenlaenge, die opsi verlangt. Ebenfalls aus generate.py."""
    pfad = BUILD_DIR
    if pfad not in sys.path:
        sys.path.insert(0, pfad)
    try:
        import generate
        return int(generate.ICON_KANTE)
    except Exception:  # noqa: BLE001
        return 160


def skalierungsfaktor(kante):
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
    kante * zaehler Punkte breit, und genau darauf zielt die Deckelung
    unten.

    None bedeutet: Finger weg. Zwei Gruende dafuer.

      * kante <= der Zielkante. Vergroessern durch Punktabtastung sieht
        klobig aus, und ein zu kleines Bild ist am Client harmlos.
      * Zaehler groesser als MAX_ZOOM oder ein zu grosses
        Zwischenbild. Bei 161 waere der Bruch 160/161, das Zwischenbild
        also 25 760 Punkte breit - ueber 600 Megapunkte fuer ein Symbol.
        Solche Kantenlaengen kommen bei Symbolen nicht vor; 512, 256,
        1024 und 128 schon.
    """
    ziel = icon_kante()
    if kante <= ziel:
        return None
    faktor = Fraction(ziel, int(kante))
    if faktor.numerator > MAX_ZOOM:
        return None
    if kante * faktor.numerator > MAX_ZWISCHENKANTE:
        return None
    return faktor


def pruefe_felder(werte):
    """
    Widersprueche zwischen mehreren Feldern. Liste von Klartextfehlern,
    leer heisst in Ordnung.

    pruefe_feldwert() sieht immer nur ein Feld. Es gibt aber Angaben, die
    einzeln stimmen und zusammen nicht - und der Bau bricht dann ab,
    lange nachdem das Fenster zu ist. Genau das ist einmal passiert:
    "Laesst sich deinstallieren = nein" neben einem funktionierenden
    msiexec-Aufruf liess sich bestaetigen und danach nicht mehr bauen.

    "werte" ist dasselbe Dictionary wie fuer uebernehmen():
    "sektion.schluessel" -> Text aus dem Fenster.
    """
    fehler = []

    possible = werte.get("uninstall.possible")
    befehl = str(werte.get("uninstall.command", "")).strip()
    if possible == "nein" and befehl:
        fehler.append(
            "'Laesst sich deinstallieren = nein' und ein eigener "
            "Deinstallationsbefehl widersprechen sich - der Befehl kaeme nie "
            "zum Zug. Ist der Befehl gemeint, gehoert das Feld auf 'ja' oder "
            "die Vorgabe. Ging es nur darum, beim Aktualisieren nicht vorher "
            "zu entfernen, ist 'Beim Aktualisieren ueberinstallieren = ja' "
            "das richtige Feld."
        )

    ueber = werte.get("install.overinstall")
    if possible == "nein" and ueber == "nein":
        fehler.append(
            "'Laesst sich deinstallieren = nein' und 'Beim Aktualisieren "
            "ueberinstallieren = nein' widersprechen sich: das Framework "
            "soll vor dem Aktualisieren entfernen, hat dafuer aber keinen "
            "Weg."
        )

    return fehler


def vorschau_aufruf(typ, installer, product_id, werte, transform="", aufgaben=()):
    """
    Die Kommandozeile, mit der der Installer am Client aufgerufen wird -
    fuer die Vorschau im Bestaetigungsfenster.

    Rueckgabe (zeile, meldung). Laesst sich kein Aufruf bilden, ist zeile
    leer und meldung sagt warum; sonst ist meldung ein Hinweis oder "".

    "werte" ist dasselbe Dictionary wie fuer uebernehmen().

    Der feste Teil kommt aus generate.render_install_command() - also
    genau das, was beim Bauen entsteht, samt dessen Abbruechen. Die
    Bestandteile dahinter setzt erst ofw-install.opsiinc am Client
    zusammen; hier werden sie in derselben Reihenfolge nachgebildet, wie
    runtime_args sie nennt. Dass beide Seiten dieselben Bestandteile
    kennen, haelt ein Test fest.

    ADDLOCAL bzw. /COMPONENTS stehen hier mit der Vorgabe aus dem Feld
    Features. Ist die Property "features" an einem Client anders gesetzt,
    gewinnt dort die Property. Fuer /TASKS und die Property "tasks" gilt
    dasselbe; "aufgaben" sind alle Aufgaben des Installers, gebraucht fuer
    "ausdruecklich keine".
    """
    spec = typ_spec(typ)
    if not spec:
        return "", ("Unbekannter Installertyp '{0}'.".format(typ) if typ
                    else "Noch kein Installertyp gesetzt.")
    if not spec.get("install"):
        return "", "Dieser Typ ruft keinen Installer auf."
    pfad = BUILD_DIR
    if pfad not in sys.path:
        sys.path.insert(0, pfad)
    try:
        import generate
    except Exception:  # noqa: BLE001
        return "", "Das Bauwerkzeug ist nicht erreichbar."

    install_cfg = {
        "msiProperties": aus_text("zeilen", werte.get("install.msiProperties", "")),
        "command": str(werte.get("install.command", "")).strip(),
    }
    name = os.path.basename(str(installer or "").replace("\\", "/")) or "<installer>"
    try:
        # Das Praefix steckt im Namen des Installer-Logs.
        prefix = (generate.load_framework(ROOT).get("products", {})
                  .get("prefix") or "").strip()
        fest = generate.render_install_command(typ, name, prefix + product_id,
                                               install_cfg)
        generate.o_str(fest)
    except generate.BuildError as fehler:
        return "", str(fehler)

    features = aus_text("features", werte.get("install.addLocal", ""))
    args = str(werte.get("install.args", "")).strip()
    teile = [fest]
    for slot in spec.get("runtime_args", ()):
        if slot == "addlocal" and features:
            teile.append("ADDLOCAL=" + ",".join(features))
        elif slot == "setuptype":
            typ_name = aus_text("setuptyp", werte.get("install.setupType", ""))
            if typ_name:
                teile.append("/TYPE=" + typ_name)
        elif slot == "components" and features:
            teile.append('/COMPONENTS="' + ",".join(features) + '"')
        elif slot == "tasks" and aufgaben:
            argument = aufgaben_argument(
                aus_text("aufgaben", werte.get("install.tasks", AUFGABEN_VORGABE)),
                aufgaben)
            if argument:
                teile.append(argument)
        elif slot == "transform" and transform:
            teile.append('TRANSFORMS="%ScriptPath%\\files\\'
                         + os.path.basename(transform.replace("\\", "/")) + '"')
        elif slot == "extra" and args:
            try:
                generate.o_str(args)
            except generate.BuildError as fehler:
                return "", str(fehler)
            teile.append(args)
        if slot == "extra":
            # Der Wert steht erst am Client fest: <name> statt Wert.
            try:
                eigene = generate.property_arg_entries(
                    {"property_args": aus_text(
                        "zeilen", werte.get("install.property_args", ""))})
            except generate.BuildError as fehler:
                return "", str(fehler)
            teile += [generate.PROPERTY_PLATZHALTER.sub(
                lambda treffer: "<" + treffer.group(1) + ">", e["text"]) for e in eigene]

    zeile = " ".join(teile)
    umgebung = aus_text("umgebung", werte.get("install.environment", ""))
    if umgebung:
        try:
            vorspann = generate.environment_set(
                generate.environment_entries({"environment": umgebung}, typ))
        except generate.BuildError as fehler:
            return "", str(fehler)
        zeile = generate.environment_wrap(zeile, vorspann)

    # Ein Schalter, den die Vorlage schon setzt, steht sonst doppelt da.
    # Meist harmlos, aber bei Widerspruechen (/qb gegen /qn) entscheidet
    # der Installer, und nicht jeder gleich.
    hinweis = ""
    if args:
        vorhanden = {t.lower() for t in fest.split()}
        doppelt = [t for t in args.split() if t.lower() in vorhanden]
        if doppelt:
            hinweis = ("Steht schon im festen Teil des Aufrufs: "
                       + ", ".join(doppelt))
    if ("setuptype" in spec.get("runtime_args", ()) and features
            and aus_text("setuptyp", werte.get("install.setupType", ""))):
        hinweis = ((hinweis + " ") if hinweis else "") + (
            "Setup-Typ und Features sind gewaehlt - es gelten die Features, Inno "
            "wechselt dabei selbst auf den benutzerdefinierten Typ.")
    return zeile, hinweis


def aufgaben_argument(gewaehlt, alle):
    """
    Dasselbe wie Sub_ofw_init am Client: None -> nichts, eine Auswahl ->
    /TASKS="...", eine leere Auswahl -> /MERGETASKS="!a,!b".
    """
    if gewaehlt is None or not alle:
        return ""
    if gewaehlt:
        return '/TASKS="' + ",".join(gewaehlt) + '"'
    return '/MERGETASKS="' + ",".join("!" + a for a in alle) + '"'


def _toml_string(wert):
    return '"' + str(wert).replace("\\", "\\\\").replace('"', '\\"') + '"'


def toml_wert(art, wert):
    """
    Der Wert als TOML-Text. None bedeutet: die Zeile gehoert entfernt.

    Frueher wurde ALLES quotiert. Das ergab minSpaceMB = "20000", womit
    generate.py nicht rechnet, und possible = "false", was den Bau
    abbricht - resolve_uninstall() verlangt einen echten Wahrheitswert.
    """
    if art in ("aufgaben", "setuptyp") and wert is None:
        return None
    if art == "zahlenliste":
        if not wert:
            return None
        return "[" + ", ".join(str(int(x)) for x in wert) + "]"
    if art == "ganzzahl":
        return None if wert in (None, "") else str(int(wert))
    if art == "mehrzeilig":
        text = "" if wert is None else str(wert)
        if "\n" not in text:
            return _toml_string(text)
        # Mehrzeiliger TOML-String. Ein Zeilenumbruch direkt nach den
        # oeffnenden Anfuehrungszeichen entfiele beim Lesen - deshalb
        # beginnt der Text gleich dahinter, wie in den Vorlagen.
        innen = text.replace("\\", "\\\\").replace('"', '\\"')
        return '"""' + innen + '"""'
    if art == "umgebung":
        if not wert:
            return None
        return "{ " + ", ".join(n + " = " + _toml_string(w)
                                for n, w in wert.items()) + " }"
    if art in ("liste", "zeilen", "features", "aufgaben"):
        if not wert:
            return "[]"
        return "[" + ", ".join(_toml_string(x) for x in wert) + "]"
    if art == "ja_nein_leer":
        if wert is None:
            return None
        return "true" if wert else "false"
    if art == "zahl":
        return None if wert in (None, "") else str(int(wert))
    return _toml_string("" if wert is None else wert)


def _zwei_stellen(version):
    """
    "26.03.00.0" -> "26.03". Nur die ersten beiden Stellen, weil
    Dateiname und Versionsblock dieselbe Fassung verschieden genau
    schreiben - die MSI nennt vier Stellen, der Hersteller zwei.
    """
    return ".".join(str(version).split(".")[:2])


def versionsvorschlag_setzen(felder, version):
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
    feld = next((f for f in felder if f["schluessel"] == "source.version"), None)
    if feld is None:
        return ""
    feld["vorschlag"] = version
    return version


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

    typ_effektiv = source.get("type", "") or neu.get("detected_type", "")

    # --- Felder, die der Benutzer bestaetigen oder aendern kann -------
    # Was hier steht, kommt vollstaendig aus FELDER. Der Katalog ist die
    # einzige Quelle - siehe dort, warum das frueher zwei waren.
    felder = []
    for muster in FELDER:
        art = muster["art"]
        vorhanden = cfg.get(muster["sektion"], {})
        gesetzt = muster["schluessel"] in vorhanden
        wert = vorhanden.get(muster["schluessel"])
        bisher = als_text(art, wert) if gesetzt else als_text(art, None)

        # Solange in product.toml nichts steht, springt die Analyse ein.
        vorschlag = bisher
        if not gesetzt or not str(wert or "").strip():
            ersatz = neu.get(muster.get("aus_probe", ""), "")
            if ersatz:
                vorschlag = als_text(art, ersatz)

        feld = {
            "schluessel": feld_id(muster),
            "sektion": muster["sektion"],
            "art": art,
            "gruppe": muster["gruppe"],
            "beschriftung": muster["beschriftung"],
            "bisher": bisher,
            "vorschlag": vorschlag,
        }
        for zusatz in ("form", "werte", "bereich", "hoehe"):
            if zusatz in muster:
                feld[zusatz] = muster[zusatz]
        if "nur_bei_typ" in muster:
            feld["nur_bei_typ"] = muster["nur_bei_typ"]
        elif "nur_bei_regel" in muster:
            feld["nur_bei_typ"] = typen_fuer_regel(muster["nur_bei_regel"])
        felder.append(feld)

    # --- Abhaengigkeit ------------------------------------------------
    dep_einfach, dep_ziel = dependency_einfach(product_id)

    befunde = []

    def melde(stufe, text):
        befunde.append({"stufe": stufe, "text": text})

    # --- Version ------------------------------------------------------
    # Neue Produktversion: die Paketversion beginnt wieder bei 1. opsi
    # zaehlt sie je Produktversion - 140.17.0.0-7 nach 140.16.0.0-6 waere
    # kein Fehler, aber irrefuehrend. Der Vorschlag im Feld zeigt es
    # gleich; was im Fenster geaendert wird (etwa [source] version),
    # faengt Runner.pruefung_vorlegen() nach dem Uebernehmen ab.
    if alt:
        vorher_pv, nachher_pv = produktversion(cfg, alt), produktversion(cfg, neu)
        paket = next((f for f in felder if f["schluessel"] == "package.version"), None)
        if (vorher_pv and nachher_pv and vorher_pv != nachher_pv and paket
                and str(paket["vorschlag"]) not in ("", "1")):
            melde(HINWEIS, "Neue Produktversion {0} -> {1}: die Paketversion "
                           "beginnt wieder bei 1 (bisher {2}).".format(
                               vorher_pv, nachher_pv, paket["vorschlag"]))
            paket["vorschlag"] = "1"

    alte_version = alt.get("version", "")
    neue_version = neu.get("version", "")
    # Die Version aus dem Namen, unter dem der Hersteller die Datei
    # ausliefert - probe.py legt sie ab, siehe dort den Abschnitt dazu.
    im_namen = neu.get("version_im_namen", "")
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
        if typ_spec(typ_effektiv).get("detect_mode") == "bios":
            # Die Datei traegt schon eine Version - aber die des
            # Update-Rahmens. Gegen die Paketversion prueft der Client nach
            # dem Neustart, was Win32_BIOS meldet.
            melde(FEHLER, "Bei source.type = '{0}' ist die Version in der Datei "
                          "die des Update-Rahmens, nicht die des BIOS. Bitte im "
                          "Feld Version die BIOS-Version von der Dell-Downloadseite "
                          "eintragen, z. B. 1.28.0 - genau so, wie das BIOS-Setup "
                          "sie anzeigt.".format(typ_effektiv))
        else:
            melde(FEHLER, "Bei source.type = '{0}' traegt die Datei keine Version. "
                          "Bitte im Feld Version das Erscheinungsdatum eintragen, "
                          "z. B. 2026.06.09.".format(typ_effektiv))
    elif not neu.get("version_trusted", True) and not source.get("version"):
        text = ("Die aus der Datei gelesene Version ist nicht verwendbar: "
                + (neu.get("version_note") or ""))
        # Die Datei gibt nichts her - dann bleibt nur noch der Name, unter
        # dem der Hersteller sie ausliefert. Das Feld wird damit
        # vorbelegt, ausdruecklich hier und nicht ueber "aus_probe": die
        # Zuordnung dort ist absichtlich stumpf und koennte den
        # Unterschied zwischen "Datei schweigt" und "Datei hat geantwortet"
        # nicht treffen. Geschrieben wird erst mit Uebernehmen.
        vorschlag = versionsvorschlag_setzen(felder, im_namen)
        if vorschlag:
            text += (" Vorschlag aus dem Namen beim Hersteller ({0}): {1} - "
                     "bitte gegen die Herstellerseite pruefen.".format(
                         neu.get("version_im_namen_quelle", ""), vorschlag))
        else:
            text += " Bitte die echte Version im Feld Version eintragen."
        melde(FEHLER, text)
    elif neu.get("version_note") and not typ_spec(typ_effektiv).get("version_required"):
        melde(HINWEIS, neu["version_note"])

    # Datei und Dateiname widersprechen sich. Das sagt meist nichts ueber
    # die Datei, sondern ueber die Adresse: sie wurde von einem anderen
    # Produkt uebernommen und nicht angepasst. Verglichen werden nur die
    # ersten beiden Stellen - "26.03" gegen "26.03.00.0" und "21.0.12.1"
    # gegen "21.0.12.101" sind dieselbe Fassung, nur verschieden genau
    # geschrieben, und eine Meldung darueber waere reines Rauschen.
    if (im_namen and neue_version and neu.get("version_trusted", True)
            and not typ_spec(typ_effektiv).get("version_required")
            and _zwei_stellen(im_namen) != _zwei_stellen(neue_version)):
        melde(WARNUNG,
              "Die Datei meldet Version {0}, der Name beim Hersteller sagt {1} "
              "({2}). Meist stimmt dann die Download-Adresse nicht - sie zeigt "
              "auf ein anderes Produkt oder eine andere Fassung.".format(
                  neue_version, im_namen, neu.get("version_im_namen_quelle", "")))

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

    uninstall = cfg.get("uninstall", {})

    # Widersprueche zwischen [uninstall] possible, [uninstall] command und
    # [install] overinstall. Dieselbe Regel wie im Fenster, damit der
    # kopflose Betrieb sie nicht erst beim Bauen erfaehrt.
    quer = {}
    if "possible" in uninstall:
        quer["uninstall.possible"] = als_text("ja_nein_leer",
                                              uninstall.get("possible"))
    if uninstall.get("command"):
        quer["uninstall.command"] = str(uninstall["command"])
    if "overinstall" in install:
        quer["install.overinstall"] = als_text("ja_nein_leer",
                                               install.get("overinstall"))
    for text in pruefe_felder(quer):
        melde(FEHLER, text)

    # Ein Deinstallationsbefehl, der nichts tut, ist eine Notloesung aus
    # der Zeit vor [uninstall] possible. Er hat einen echten Zweck
    # erfuellt - ohne ihn brach jede Aktualisierung solcher Produkte im
    # Schritt "Vorversion entfernen" ab -, meldet opsi aber
    # "deinstalliert", ohne dass etwas geschehen ist.
    befehl = str(uninstall.get("command", "")).strip().lower()
    if befehl and re.search(r"exit\s*/b\s*0|(^|\s)(rem|true)(\s|$)", befehl):
        melde(WARNUNG,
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

    # --- Felder, die beim eingetragenen Typ nichts bewirken -----------
    # msiProperties bei einem NSIS-Installer, args bei generic: generate.py
    # uebergeht beides ohne ein Wort. Wer den Wert eingetragen hat, meint
    # aber etwas damit.
    if typ_spec(typ_effektiv):
        for feld in felder:
            typen = feld.get("nur_bei_typ")
            if not typen or typ_effektiv in typen:
                continue
            wert = cfg.get(feld["sektion"], {}).get(
                feld["schluessel"].split(".", 1)[1])
            if wert in (None, "", [], ()):
                continue
            melde(WARNUNG,
                  "[{0}] {1} ist gesetzt, wirkt beim Installertyp '{2}' aber "
                  "nicht - der Wert wird beim Bauen uebergangen. Gilt nur "
                  "fuer: {3}.".format(feld["sektion"],
                                      feld["schluessel"].split(".", 1)[1],
                                      typ_effektiv, ", ".join(typen)))

    # Dieselben inhaltlichen Regeln wie im Fenster, fuer von Hand
    # gepflegte Werte.
    for muster in FELDER:
        if "form" not in muster:
            continue
        vorhanden = cfg.get(muster["sektion"], {})
        if muster["schluessel"] not in vorhanden:
            continue
        text = pruefe_feldwert(
            muster, als_text(muster["art"], vorhanden[muster["schluessel"]]))
        if text:
            melde(FEHLER, text)

    # --- Features -----------------------------------------------------
    gewuenscht = install.get("addLocal", [])
    if gewuenscht and features:
        fehlend = [f for f in gewuenscht if f not in features]
        if fehlend:
            # Nicht alle aufzaehlen: LibreOffice hat 1680 Features, und
            # die Auswahl im Fenster zeigt sie ohnehin.
            vorhanden = ", ".join(features[:20])
            if len(features) > 20:
                vorhanden += " ... ({0} insgesamt)".format(len(features))
            melde(FEHLER,
                  "In install.addLocal stehen Features, die es in dieser Datei "
                  "nicht gibt: " + ", ".join(fehlend)
                  + ". Vorhanden sind: " + vorhanden
                  + ". Ein ADDLOCAL mit unbekanntem Feature endet auf dem Client "
                    "in einem schwer deutbaren Fehler.")
    alte_features = [f["name"] for f in alt.get("features", [])]
    if alte_features and features:
        entfallen = [f for f in alte_features if f not in features]
        neue = [f for f in features if f not in alte_features]
        if entfallen:
            melde(WARNUNG, "Features entfallen: " + ", ".join(entfallen))
        if neue:
            text = "Features neu hinzugekommen: " + ", ".join(neue)
            if gewuenscht:
                text += (". Die eingetragene Auswahl nennt sie nicht - sie werden also "
                         "nicht installiert, solange sie dort nicht ergaenzt werden.")
            melde(HINWEIS, text)

    # --- Registry-Eintraege und Befehle vor/nach der Installation -----
    # Dieselbe Pruefung wie beim Bauen - ein vertippter Typ oder ein
    # Anfuehrungszeichen im Wert soll schon hier auffallen.
    for text in pre_post_befunde(cfg):
        melde(FEHLER, text)

    # --- Inno: Komponenten, Aufgaben, Setup-Typen ----------------------
    if typ_effektiv == "inno":
        for text, stufe in inno_befunde(neu, install):
            melde(stufe, text)
        for text, stufe in inno_aenderungen(alt, neu, install):
            melde(stufe, text)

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
    #
    # Ausnahme: eine MSI, die nur eine Huelle um einen eingebetteten
    # Installer ist (probe.py: msi_wrapper). Den Eintrag in der
    # Programmliste schreibt dort der innere Installer - bei Firefox ESR
    # heisst die MSI "Mozilla Firefox 140.16.0esr x64 de", der Eintrag
    # "Mozilla Firefox ESR (x64 de)". Die Warnung war dort ein Fehlalarm.
    aus_msi = bool(neu.get("product_code")) and not neu.get("msi_wrapper")
    muster = detect.get("displayName", "")
    name_neu = (neu.get("arp_display_name") or neu.get("product_name") or "") \
        if aus_msi else ""
    if neu.get("msi_wrapper") and muster:
        melde(HINWEIS, "Diese MSI installiert selbst keine Dateien, sondern startet "
                       "einen eingebetteten Installer. Den Namen in der Programmliste "
                       "schreibt dieser - ob das Erkennungsmuster '{0}' passt, laesst "
                       "sich aus der Datei nicht pruefen. Massgeblich ist der Eintrag "
                       "unter 'Installierte Apps' auf einem Client.".format(muster))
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
        # Die Titel sagen oft mehr als die Namen - "gm_p_Wrt" ist Writer.
        "feature_titel": {f["name"]: f.get("title", "")
                          for f in neu.get("features", []) if f.get("name")},
        # Inno: was sich an- und abwaehlen laesst, samt Einschraenkungen.
        # Leer bei allen anderen Typen und bei unlesbaren Setups.
        "inno": {
            "typen": neu.get("setup_types", []),
            "komponenten": neu.get("features", []) if "inno_version" in neu else [],
            "aufgaben": neu.get("tasks", []),
        },
        # Fuer die Vorschau des Installeraufrufs.
        "installer": source.get("installer", ""),
        "transform": source.get("transform", ""),
        # Abhaengigkeit: nur der Alltagsfall ist hier bearbeitbar.
        "dependency": dep_ziel,
        "dependency_einfach": dep_einfach,
        "dependency_auswahl": andere_produkte(product_id),
        # Die Array-Tabellen ([[pre.registry]] ...) - siehe BLOECKE.
        "bloecke": lade_bloecke(cfg),
    }


def produktversion(cfg, probe):
    """
    Die Produktversion, mit der gebaut wird - dieselbe Regel wie in
    generate.py: [source] version, sonst die aus probe.json; bei Typen mit
    version_required nur [source] version. Bereinigt wie im Paket, damit
    "1.3.315+abc" und "1.3.315" nicht als verschieden gelten. "" wenn
    keine feststeht.
    """
    source = (cfg or {}).get("source", {})
    probe = probe or {}
    typ = source.get("type", "") or probe.get("detected_type", "")
    if typ_spec(typ).get("version_required"):
        roh = source.get("version") or ""
    else:
        roh = source.get("version") or probe.get("version") or ""
    return paketversion(str(roh)) if roh else ""


def paketversion(version):
    """
    Die Produktversion so, wie generate.py sie ins Paket schreibt - fuer
    "Version lokal" im Panel. Zeigte das Panel den Rohwert, stuende dort
    etwa "1.3.315+420b08b2a9", im Depot aber "1.3.315", und der Vergleich
    meldete einen Unterschied, den es nicht gibt.
    """
    if not version or version == "-":
        return version
    pfad = BUILD_DIR
    if pfad not in sys.path:
        sys.path.insert(0, pfad)
    try:
        import generate
        return generate.sanitize_version(version)
    except Exception:  # noqa: BLE001 - ohne Bauwerkzeug der Rohwert
        return version


def pre_post_befunde(cfg):
    """
    Fehler in [[pre.registry]], [[post.registry]], [[pre.command]] und
    [[post.command]], als Klartexte. Die Pruefung selbst steht in
    generate.registry_entries() und generate.command_entries() - eine
    zweite Auslegung hier liefe irgendwann auseinander.
    """
    pfad = BUILD_DIR
    if pfad not in sys.path:
        sys.path.insert(0, pfad)
    try:
        import generate
    except Exception:  # noqa: BLE001 - ohne Bauwerkzeug keine Aussage
        return []
    befunde = []
    for abschnitt in ("pre", "post"):
        for pruefung in (generate.registry_entries, generate.command_entries):
            try:
                pruefung(cfg, abschnitt)
            except generate.BuildError as fehler:
                befunde.append(str(fehler))
    return befunde


def inno_befunde(probe, install):
    """
    Befunde zu Komponenten und Aufgaben eines Inno-Setups, als Liste von
    (text, stufe). Als eigene Funktion, weil das Fenster sie bei jeder
    Aenderung der Auswahl neu braucht - mit den Werten aus dem Fenster
    statt aus product.toml.

    install: {"setupType": "...", "addLocal": [...], "tasks": [...] oder None}
    """
    befunde = []
    if probe.get("inno_note"):
        befunde.append((probe["inno_note"] + " Komponenten und Aufgaben lassen "
                        "sich dann nur von Hand eintragen.", HINWEIS))
    if "inno_version" not in probe:
        return befunde

    komponenten = {k["name"].lower(): k for k in probe.get("features", [])}
    aufgaben = {a["name"].lower(): a for a in probe.get("tasks", [])}
    gewaehlt_k = [k for k in install.get("addLocal") or []]
    gewaehlt_a = install.get("tasks")

    if gewaehlt_k and komponenten and not any(
            t.get("custom") for t in probe.get("setup_types", [])):
        befunde.append((
            "Features sind gewaehlt, das Setup hat aber keinen Typ 'custom'. "
            "Inno uebergeht /COMPONENTS in diesem Fall - installiert wird der "
            "Standardumfang.", WARNUNG))

    fest = [k["name"] for k in probe.get("features", []) if k.get("fixed")]
    fehlt_fest = [n for n in fest if gewaehlt_k
                  and n.lower() not in {g.lower() for g in gewaehlt_k}]
    if fehlt_fest:
        befunde.append((
            "Die Komponente(n) " + ", ".join(fehlt_fest) + " sind im Setup als fest "
            "markiert, stehen aber nicht in der Auswahl. Vorsichtshalber mit "
            "auswaehlen - ob Inno sie bei /COMPONENTS von selbst ergaenzt, ist "
            "nicht belegt.", WARNUNG))

    typ_name = str(install.get("setupType") or "").strip()
    typ_namen = [t["name"] for t in probe.get("setup_types", [])]
    if typ_name and typ_name.lower() not in {t.lower() for t in typ_namen}:
        befunde.append((
            "Den Setup-Typ '" + typ_name + "' gibt es in dieser Datei nicht. Vorhanden "
            "sind: " + (", ".join(typ_namen) or "keine") + ".", FEHLER))

    if gewaehlt_a:
        unbekannt = [a for a in gewaehlt_a if a.lower() not in aufgaben]
        if unbekannt:
            befunde.append((
                "In install.tasks stehen Aufgaben, die es in dieser Datei nicht "
                "gibt: " + ", ".join(unbekannt) + ". Vorhanden sind: "
                + ", ".join(a["name"] for a in probe.get("tasks", [])) + ".", FEHLER))

    for name in gewaehlt_k:
        eintrag = komponenten.get(name.lower())
        if eintrag and not eintrag.get("applies_win11", True):
            befunde.append((
                "Die Komponente " + eintrag["name"] + " ist gewaehlt, das Setup "
                "bietet sie unter Windows 11 aber gar nicht an (MinVersion / "
                "OnlyBelowVersion).", WARNUNG))
    for name in gewaehlt_a or []:
        eintrag = aufgaben.get(name.lower())
        if not eintrag:
            continue
        if not eintrag.get("applies_win11", True):
            befunde.append((
                "Die Aufgabe " + eintrag["name"] + " ist gewaehlt, das Setup "
                "bietet sie unter Windows 11 aber gar nicht an (MinVersion / "
                "OnlyBelowVersion) - sie bleibt wirkungslos.", WARNUNG))
        noetig = inno_komponenten_im_ausdruck(eintrag.get("components", ""))
        if noetig and gewaehlt_k and not any(
                n.lower() in {g.lower() for g in gewaehlt_k} for n in noetig):
            befunde.append((
                "Die Aufgabe " + eintrag["name"] + " gehoert zur Komponente "
                + " / ".join(noetig) + ", die nicht gewaehlt ist - sie wird "
                "nicht ausgefuehrt.", WARNUNG))

    if probe.get("has_code"):
        befunde.append((
            "Das Setup enthaelt eigenen Programmcode ([Code]). Meldungen, die "
            "von dort kommen, unterdrueckt /SUPPRESSMSGBOXES nicht zwingend. "
            "Haengt die Installation am Client, ist das ein Kandidat.", HINWEIS))
    return befunde


def inno_aenderungen(alt, neu, install):
    """
    Was eine neue Fassung des Installers gegenueber der letzten Analyse
    anders anbietet - Setup-Typen und Aufgaben. Die Features meldet
    sammle() schon allgemein.

    Nichts davon ist je Produkt hinterlegt: verglichen wird die alte mit
    der neuen probe.json. Ein Hersteller kann mit jeder Version Optionen
    hinzufuegen, umbenennen oder streichen.

    Nur wenn beide Fassungen gelesen werden konnten - sonst saehe ein
    einmal unlesbares Setup so aus, als seien alle Optionen entfallen.
    """
    befunde = []
    if "inno_version" not in alt or "inno_version" not in neu:
        return befunde
    for schluessel, name, feld in (("setup_types", "Setup-Typen", None),
                                   ("tasks", "Aufgaben", "tasks")):
        vorher = [e["name"] for e in alt.get(schluessel, [])]
        jetzt = [e["name"] for e in neu.get(schluessel, [])]
        entfallen = [n for n in vorher if n not in jetzt]
        dazu = [n for n in jetzt if n not in vorher]
        if entfallen:
            befunde.append((name + " entfallen: " + ", ".join(entfallen), WARNUNG))
        if dazu:
            text = name + " neu hinzugekommen: " + ", ".join(dazu) + "."
            if feld and install.get(feld) is not None:
                text += (" Die eingetragene Auswahl nennt sie nicht - sie laufen also "
                         "nicht, solange sie dort nicht ergaenzt werden.")
            befunde.append((text, HINWEIS))
    return befunde


def inno_komponenten_im_ausdruck(ausdruck):
    """'a' oder 'a and not b' -> ['a'] bzw. ['a', 'b']."""
    return [w for w in re.findall(r"[A-Za-z0-9_\\]+", ausdruck or "")
            if w.lower() not in ("and", "or", "not")]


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
# setze_bloecke(): unveraenderte Bloecke bleiben Zeichen fuer Zeichen
# stehen, samt der Kommentare darueber.
#
# Arten einer Angabe:
#   text     einzeilig
#   code     mehrzeilig, als '''...''' geschrieben (PowerShell, Beschreibung)
#   auswahl  eine der "werte"; die "vorgabe" wird nicht eigens geschrieben
#   ja_nein  "", "ja", "nein" - leer heisst: nicht angegeben
#   zeilen   Liste, ein Eintrag je Zeile
#   wert     registry value bzw. property default - die Form haengt an
#            einer anderen Angabe (type, multivalue), siehe _block_wert()

HERKUNFT = "__herkunft__"
# Reservierter Schluessel im Rueckgabewert des Fensters, wie "dependency":
# {blockart: [bloecke]} fuer die geaenderten Arten.
BLOECKE_SCHLUESSEL = "__bloecke__"
JA_NEIN_LEER = ("", "ja", "nein")

_REGISTRY_ANGABEN = (
    {"schluessel": "key", "beschriftung": "Schluessel", "art": "text", "pflicht": True,
     "hinweis": "z. B. HKEY_LOCAL_MACHINE\\SOFTWARE\\Policies\\Hersteller"},
    {"schluessel": "name", "beschriftung": "Name", "art": "text", "immer": True,
     "hinweis": "leer = der (Standard)-Wert des Schluessels"},
    {"schluessel": "type", "beschriftung": "Typ", "art": "auswahl",
     "werte": ("string", "expandstring", "dword", "qword", "multistring", "binary"),
     "vorgabe": "string"},
    {"schluessel": "value", "beschriftung": "Wert", "art": "wert", "pflicht": True,
     "hinweis": "dword/qword: Zahl, auch 0x...; binary: \"00 01 0F\"; "
                "multistring: ein Eintrag je Zeile"},
    {"schluessel": "view", "beschriftung": "Ansicht", "art": "auswahl",
     "werte": ("64", "32"), "vorgabe": "64",
     "hinweis": "32 = der 32-Bit-Zweig (WOW6432Node)"},
    {"schluessel": "uninstall", "beschriftung": "Beim Deinstallieren", "art": "auswahl",
     "werte": ("remove", "keep"), "vorgabe": "remove"},
)


def _befehl_angaben(mit_when):
    angaben = [
        {"schluessel": "name", "beschriftung": "Name (fuers Log)", "art": "text",
         "pflicht": True},
        {"schluessel": "run", "beschriftung": "PowerShell", "art": "code",
         "pflicht": True, "hoehe": 10, "zeilenende": True},
        {"schluessel": "on_error", "beschriftung": "Bei Fehler", "art": "auswahl",
         "werte": ("fail", "warn"), "vorgabe": "fail",
         "hinweis": "fail = Paket schlaegt fehl, warn = nur Warnung"},
    ]
    if mit_when:
        angaben.append(
            {"schluessel": "when", "beschriftung": "Laeuft", "art": "auswahl",
             "werte": ("success", "always"), "vorgabe": "success",
             "hinweis": "always = auch nach einem Fehlschlag der Installation"})
    return tuple(angaben)


BLOECKE = (
    {"name": "pre.registry", "gruppe": "Vorbereitung",
     "titel": "Registry-Eintraege vor der Installation",
     "angaben": _REGISTRY_ANGABEN, "spalten": ("key", "name", "type", "value"),
     "vor": ("[post]", "[[post.", "[cleanup]", "[uninstall]")},
    {"name": "pre.command", "gruppe": "Vorbereitung",
     "titel": "PowerShell-Befehle vor der Installation",
     "angaben": _befehl_angaben(False), "spalten": ("name", "on_error", "run"),
     "vor": ("[post]", "[[post.", "[cleanup]", "[uninstall]")},
    {"name": "post.registry", "gruppe": "Nachbereitung",
     "titel": "Registry-Eintraege nach der Installation",
     "angaben": _REGISTRY_ANGABEN, "spalten": ("key", "name", "type", "value"),
     "vor": ("[cleanup]", "[uninstall]")},
    {"name": "post.command", "gruppe": "Nachbereitung",
     "titel": "PowerShell-Befehle nach der Installation",
     "angaben": _befehl_angaben(True), "spalten": ("name", "when", "on_error", "run"),
     "vor": ("[cleanup]", "[uninstall]")},
    {"name": "payload", "gruppe": "Nach der Installation",
     "titel": "Dateien aus payload/",
     "angaben": (
         {"schluessel": "from", "beschriftung": "Unterordner von payload/", "art": "text",
          "hinweis": "leer = der ganze Ordner payload/"},
         {"schluessel": "to", "beschriftung": "Ziel auf dem Client", "art": "text",
          "pflicht": True, "hinweis": "z. B. %ProgramFiles64Dir%\\Programm\\plugins"},
     ),
     "spalten": ("from", "to"),
     "vor": ("[detect]", "[install]", "[post]", "[[post.", "[cleanup]", "[uninstall]")},
    {"name": "property", "gruppe": "Properties",
     "titel": "Eigene Properties",
     "angaben": (
         {"schluessel": "name", "beschriftung": "Name", "art": "text", "pflicht": True,
          "hinweis": "Kleinbuchstaben, Ziffern und _"},
         {"schluessel": "type", "beschriftung": "Typ", "art": "auswahl",
          "werte": ("unicode", "bool"), "vorgabe": "unicode", "immer": True},
         {"schluessel": "description", "beschriftung": "Beschreibung", "art": "code",
          "hoehe": 3, "immer": True},
         {"schluessel": "values", "beschriftung": "Auswaehlbare Werte", "art": "zeilen",
          "hinweis": "ein Wert je Zeile; leer = freie Eingabe"},
         {"schluessel": "default", "beschriftung": "Vorgabe", "art": "wert", "immer": True,
          "hinweis": "bool: ja/nein; bei multivalue ein Wert je Zeile"},
         {"schluessel": "multivalue", "beschriftung": "Mehrfachauswahl", "art": "ja_nein"},
         {"schluessel": "editable", "beschriftung": "Freie Eingabe", "art": "ja_nein"},
         {"schluessel": "required", "beschriftung": "Pflicht (leer -> failed)",
          "art": "ja_nein"},
     ),
     "spalten": ("name", "type", "default", "description"),
     "vor": ("[install]", "[post]", "[[post.", "[cleanup]", "[uninstall]")},
)


def block_def(name):
    for eintrag in BLOECKE:
        if eintrag["name"] == name:
            return eintrag
    raise KeyError(name)


def _block_liste(cfg, name):
    """Die Bloecke einer Art aus einer geladenen TOML-Tabelle."""
    knoten = cfg or {}
    teile = name.split(".")
    for teil in teile[:-1]:
        knoten = knoten.get(teil, {}) if isinstance(knoten, dict) else {}
    liste = knoten.get(teile[-1], []) if isinstance(knoten, dict) else []
    return liste if isinstance(liste, list) else []


def lade_bloecke(cfg):
    """{name: [block, ...]} fuer alle Blockarten aus BLOECKE."""
    return {b["name"]: [dict(e) for e in _block_liste(cfg, b["name"]) if isinstance(e, dict)]
            for b in BLOECKE}


def _generate():
    pfad = BUILD_DIR
    if pfad not in sys.path:
        sys.path.insert(0, pfad)
    try:
        import generate
        return generate
    except Exception:  # noqa: BLE001 - ohne Bauwerkzeug prueft der Bau
        return None


def _als_zeilen(wert):
    if isinstance(wert, list):
        return "\n".join(str(w) for w in wert)
    return "" if wert is None else str(wert)


def _ist_bool_property(eintrag):
    return str(eintrag.get("type", "unicode")) == "bool"


def block_texte(name, eintrag):
    """Ein Block als {angabe: Text}, so wie das Fenster ihn zeigt."""
    texte = {}
    for angabe in block_def(name)["angaben"]:
        schluessel, art = angabe["schluessel"], angabe["art"]
        if schluessel not in eintrag:
            texte[schluessel] = angabe.get("vorgabe", "") if art == "auswahl" else ""
            continue
        wert = eintrag[schluessel]
        if art == "ja_nein" or isinstance(wert, bool):
            texte[schluessel] = "ja" if wert else "nein"
        elif art in ("zeilen", "wert"):
            texte[schluessel] = _als_zeilen(wert)
        else:
            texte[schluessel] = str(wert)
    return texte


def block_aus_texten(name, texte, original=None):
    """
    Das Gegenstueck zu block_texte(): der Block, wie er in die Datei
    kommt. Angaben, die das Fenster nicht kennt, bleiben aus dem Original
    erhalten. Eine Angabe, deren Text sich nicht geaendert hat, behaelt
    ihren urspruenglichen Wert samt Datentyp - aus value = 1 wird nicht
    still value = "1".
    """
    original = dict(original or {})
    alt_texte = block_texte(name, original)
    ergebnis = {}
    for angabe in block_def(name)["angaben"]:
        schluessel, art = angabe["schluessel"], angabe["art"]
        text = texte.get(schluessel, "")
        text = text if art in ("code", "zeilen", "wert") else text.strip()
        if schluessel in original and text == alt_texte.get(schluessel):
            ergebnis[schluessel] = original[schluessel]
            continue
        if art == "auswahl":
            if not text or (text == angabe.get("vorgabe") and schluessel not in original
                            and not angabe.get("immer")):
                continue
            ergebnis[schluessel] = text
        elif art == "ja_nein":
            if text in ("ja", "nein"):
                ergebnis[schluessel] = text == "ja"
        elif art == "zeilen":
            zeilen = [z.strip() for z in text.splitlines() if z.strip()]
            if zeilen or schluessel in original:
                ergebnis[schluessel] = zeilen
        elif art == "code":
            text = text.rstrip()
            if not text and not angabe.get("immer") and schluessel not in original:
                continue
            # Ein mehrzeiliger Befehl endet mit einem Zeilenumbruch - dann
            # steht das schliessende Trennzeichen in der Datei auf eigener
            # Zeile.
            if angabe.get("zeilenende") and "\n" in text:
                text += "\n"
            ergebnis[schluessel] = text
        elif art == "wert":
            ergebnis[schluessel] = _block_wert(name, schluessel, text, texte)
        else:
            if not text and not angabe.get("immer") and not angabe.get("pflicht") \
                    and schluessel not in original:
                continue
            ergebnis[schluessel] = text
    for schluessel, wert in original.items():
        if schluessel not in ergebnis and schluessel not in alt_texte:
            ergebnis[schluessel] = wert
    return ergebnis


def _block_wert(name, schluessel, text, texte):
    """registry value und property default: die Form haengt am Typ."""
    zeilen = [z.strip() for z in text.splitlines() if z.strip()]
    if name.endswith("registry"):
        if texte.get("type", "string").strip() == "multistring":
            return zeilen
        return text.strip()
    # property default
    if texte.get("type", "unicode").strip() == "bool":
        return text.strip().lower() in ("ja", "true", "1")
    if texte.get("multivalue", "").strip() == "ja":
        return zeilen
    return text.strip()


def block_zeile(name, eintrag):
    """Die Spalten einer Zeile in der Tabelle des Fensters."""
    texte = block_texte(name, eintrag)
    zeile = []
    for schluessel in block_def(name)["spalten"]:
        text = " | ".join(t for t in texte.get(schluessel, "").splitlines() if t.strip())
        zeile.append(text if len(text) <= 80 else text[:77] + "...")
    return tuple(zeile)


def pruefe_block(name, eintraege, cfg=None):
    """
    Klartextfehler fuer die Bloecke einer Art, oder "". Dieselben
    Pruefungen wie beim Bauen; "cfg" ist der Rest der product.toml, soweit
    eine Pruefung ihn braucht.
    """
    generate = _generate()
    eintraege = [{k: v for k, v in e.items() if k != HERKUNFT} for e in eintraege]
    for nummer, eintrag in enumerate(eintraege, start=1):
        for angabe in block_def(name)["angaben"]:
            wert = eintrag.get(angabe["schluessel"])
            if angabe.get("pflicht") and (wert is None or wert == "" or wert == []):
                return "[[{0}]] Nr. {1}: {2} fehlt.".format(
                    name, nummer, angabe["beschriftung"])
            if angabe["art"] == "text" and isinstance(wert, str) \
                    and any(ord(z) < 32 for z in wert):
                return "[[{0}]] Nr. {1}: {2} enthaelt einen Zeilenumbruch.".format(
                    name, nummer, angabe["beschriftung"])
    if generate is None:
        return ""
    try:
        if name in ("pre.registry", "post.registry"):
            abschnitt = name.split(".")[0]
            generate.registry_entries({abschnitt: {"registry": eintraege}}, abschnitt)
        elif name in ("pre.command", "post.command"):
            abschnitt = name.split(".")[0]
            generate.command_entries({abschnitt: {"command": eintraege}}, abschnitt)
        elif name == "property":
            generate.own_property_entries({"property": eintraege})
            namen = [e.get("name") for e in eintraege]
            doppelt = sorted({n for n in namen if namen.count(n) > 1})
            if doppelt:
                return "Die Property " + ", ".join(doppelt) + " steht mehrfach da."
        elif name == "payload":
            for nummer, eintrag in enumerate(eintraege, start=1):
                for wert in (eintrag.get("from", ""), eintrag.get("to", "")):
                    if "|" in str(wert) or ">>" in str(wert):
                        return ("[[payload]] Nr. {0}: Pfade duerfen weder '|' noch '>>' "
                                "enthalten.".format(nummer))
            if eintraege and ((cfg or {}).get("post", {}) or {}).get("payload_target"):
                return ("[[payload]] und [post] payload_target schliessen sich aus - "
                        "bitte das Ziel fuer payload/ leeren.")
    except generate.BuildError as fehler:
        return str(fehler)
    return ""


def pruefe_bloecke(bloecke, werte):
    """
    Widersprueche zwischen den Bloecken und den Feldern des Fensters,
    als Liste von Klartextfehlern. "werte" wie bei pruefe_felder().
    """
    fehler = []
    cfg = {"post": {"payload_target": str(werte.get("post.payload_target", "")).strip()}}
    for name, eintraege in bloecke.items():
        meldung = pruefe_block(name, eintraege, cfg)
        if meldung:
            fehler.append(meldung)
    generate = _generate()
    if generate is not None and "install.property_args" in werte:
        try:
            generate.property_arg_entries(
                {"property_args": aus_text("zeilen", werte["install.property_args"])},
                None, [{k: v for k, v in e.items() if k != HERKUNFT}
                       for e in bloecke.get("property", [])])
        except generate.BuildError as meldung:
            fehler.append(str(meldung))
    return fehler


# --- Schreiben ----------------------------------------------------------

def _toml_block_wert(wert):
    if isinstance(wert, bool):
        return "true" if wert else "false"
    if isinstance(wert, (int, float)):
        return str(wert)
    if isinstance(wert, list):
        return "[" + ", ".join(_toml_block_wert(w) for w in wert) + "]"
    text = str(wert)
    if "\n" in text:
        # Literal: im PowerShell-Text bleiben \ und " so, wie sie dastehen.
        if "'''" not in text:
            return "'''\n" + text + "'''"
        innen = text.replace("\\", "\\\\").replace('"""', '\\"\\"\\"')
        return '"""\n' + innen + '"""'
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\t", "\\t") + '"'


def render_block(name, eintrag):
    """Die Zeilen eines Blocks, Schluessel ausgerichtet wie in den Vorlagen."""
    reihenfolge = [a["schluessel"] for a in block_def(name)["angaben"]]
    schluessel = [k for k in reihenfolge if k in eintrag]
    schluessel += [k for k in eintrag if k not in schluessel and k != HERKUNFT]
    breite = max((len(k) for k in schluessel), default=0)
    zeilen = ["[[" + name + "]]"]
    for k in schluessel:
        zeilen += (k.ljust(breite) + " = " + _toml_block_wert(eintrag[k])).split("\n")
    return zeilen


_ANGABE_ZEILE = re.compile(r"^\s*([A-Za-z0-9_-]+)\s*=\s*")


def _kommentar_start(text):
    """Position eines Kommentars hinter einem Wert, oder -1."""
    in_text = None
    index = 0
    while index < len(text):
        zeichen = text[index]
        if in_text:
            if zeichen == "\\" and in_text == '"':
                index += 1
            elif zeichen == in_text:
                in_text = None
        elif zeichen in "\"'":
            in_text = zeichen
        elif zeichen == "#":
            return index
        index += 1
    return -1


def _block_anpassen(zeilen, name, alt, neu):
    """
    Aendert in einem vorhandenen Block (zeilen[0] ist der Kopf) nur die
    Angaben, die sich geaendert haben: Reihenfolge, Ausrichtung und
    Kommentare am Zeilenende bleiben. None, wenn der Block dafuer zu
    ungewoehnlich aufgebaut ist - dann wird er neu geschrieben.
    """
    orte = {}
    index = 1
    while index < len(zeilen):
        treffer = _ANGABE_ZEILE.match(zeilen[index])
        if treffer:
            ende = _ende_mehrzeilig(zeilen, index)
            if ende is None:
                return None
            wert = zeilen[index][treffer.end():]
            if ende == index and wert.startswith("[") and wert.count("[") != wert.count("]"):
                return None          # Liste ueber mehrere Zeilen
            orte[treffer.group(1)] = (index, ende)
            index = ende
        elif zeilen[index].strip() and not zeilen[index].lstrip().startswith("#"):
            return None
        index += 1
    if set(orte) != set(alt):
        return None

    ergebnis = list(zeilen)
    aenderungen = sorted(((orte[k], k) for k in alt if k not in neu or neu[k] != alt[k]),
                         reverse=True)
    for (anfang, ende), k in aenderungen:
        if k not in neu:
            del ergebnis[anfang:ende + 1]
            continue
        wert_text = _toml_block_wert(neu[k])
        zeile = ergebnis[anfang]
        kopf = _ANGABE_ZEILE.match(zeile).group(0)
        rest = zeile[len(kopf):]
        kommentar = _kommentar_start(rest) if ende == anfang else -1
        rumpf = kopf + wert_text
        if kommentar >= 0 and "\n" not in wert_text:
            spalte = len(kopf) + kommentar
            rumpf += " " * max(spalte - len(rumpf), 3) + rest[kommentar:]
        ergebnis[anfang:ende + 1] = rumpf.split("\n")
    dazu = [k for k in neu if k not in alt]
    if dazu:
        breite = max(len(k) for k in list(neu))
        letzte = len(ergebnis)
        while letzte > 1 and (not ergebnis[letzte - 1].strip()
                              or ergebnis[letzte - 1].lstrip().startswith("#")):
            letzte -= 1
        neue_zeilen = []
        for k in dazu:
            neue_zeilen += (k.ljust(breite) + " = " + _toml_block_wert(neu[k])).split("\n")
        ergebnis[letzte:letzte] = neue_zeilen
    return ergebnis


def _ist_kopf(zeile):
    gestutzt = zeile.strip()
    return gestutzt.startswith("[") and not gestutzt.startswith("[\"")


def _block_bereiche(zeilen, name):
    """
    Wo die Bloecke einer Art in der Datei stehen: je Block (anfang, kopf,
    ende). anfang schliesst Kommentarzeilen unmittelbar darueber ein, ende
    ist exklusiv und laesst nachfolgende Leer- und Kommentarzeilen aus -
    die gehoeren zum Naechsten.
    """
    kopf_muster = re.compile(r"^\s*\[\[\s*" + re.escape(name) + r"\s*\]\]\s*(#.*)?$")
    koepfe = []
    index = 0
    while index < len(zeilen):
        zeile = zeilen[index]
        if _ist_kopf(zeile):
            koepfe.append(index)
        elif "=" in zeile and not zeile.lstrip().startswith("#"):
            ende = _ende_mehrzeilig(zeilen, index)
            if ende is None:
                raise ReviewError("Ein mehrzeiliger Text in product.toml endet nicht - "
                                  "bitte von Hand pruefen.")
            index = ende
        index += 1
    bereiche = []
    for nummer, kopf in enumerate(koepfe):
        if not kopf_muster.match(zeilen[kopf]):
            continue
        naechster = koepfe[nummer + 1] if nummer + 1 < len(koepfe) else len(zeilen)
        ende = naechster
        while ende > kopf + 1 and (not zeilen[ende - 1].strip()
                                   or zeilen[ende - 1].lstrip().startswith("#")):
            ende -= 1
        anfang = kopf
        while anfang > 0 and zeilen[anfang - 1].lstrip().startswith("#"):
            anfang -= 1
        bereiche.append((anfang, kopf, ende))
    return bereiche


def _anker(zeilen, name):
    """Wohin der erste Block einer Art kommt, die es noch nicht gibt."""
    vor = block_def(name)["vor"]
    for index, zeile in enumerate(zeilen):
        gestutzt = zeile.strip()
        if _ist_kopf(zeile) and gestutzt.startswith(vor):
            while index > 0 and zeilen[index - 1].lstrip().startswith("#"):
                index -= 1
            return index
    return len(zeilen)


def _ohne_bloecke(cfg, name):
    """Eine tiefe Kopie ohne die Bloecke dieser Art - fuer den Vergleich."""
    kopie = json.loads(json.dumps(cfg, default=str))
    knoten = kopie
    teile = name.split(".")
    for teil in teile[:-1]:
        knoten = knoten.get(teil, {})
    if isinstance(knoten, dict):
        knoten.pop(teile[-1], None)
    # Eine durch das Entfernen leer gewordene Tabelle [pre] zaehlt nicht.
    if len(teile) > 1 and kopie.get(teile[0]) == {}:
        kopie.pop(teile[0])
    return kopie


def setze_bloecke(product_id, name, eintraege, log=print):
    """
    Schreibt die Bloecke einer Art. "eintraege" sind Dictionaries wie aus
    lade_bloecke(); HERKUNFT nennt den Platz des Blocks in der Datei (oder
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
    pfad = os.path.join(produkt_pfad(product_id), "product.toml")
    with io.open(pfad, encoding="utf-8") as handle:
        original = handle.read()
    zeilen = original.splitlines()
    cfg = tomllib.loads(original)
    alt = _block_liste(cfg, name)
    neu = [{k: v for k, v in e.items() if k != HERKUNFT} for e in eintraege]
    if neu == alt:
        return False
    bereiche = _block_bereiche(zeilen, name)
    if len(bereiche) != len(alt):
        raise ReviewError(
            "[[{0}]]: in product.toml stehen {1} Bloecke, gefunden wurden {2}. Die Datei "
            "ist ungewoehnlich aufgebaut - bitte von Hand bearbeiten.".format(
                name, len(alt), len(bereiche)))

    stuecke = []
    for eintrag, sauber in zip(eintraege, neu):
        herkunft = eintrag.get(HERKUNFT)
        if isinstance(herkunft, int) and 0 <= herkunft < len(alt):
            anfang, kopf, ende = bereiche[herkunft]
            if sauber == alt[herkunft]:
                stuecke.append(zeilen[anfang:ende])
            else:
                stuecke.append(zeilen[anfang:kopf] + (
                    _block_anpassen(zeilen[kopf:ende], name, alt[herkunft], sauber)
                    or render_block(name, sauber)))
        else:
            stuecke.append(render_block(name, sauber))

    herkuenfte = [e.get(HERKUNFT) for e in eintraege]
    if alt and herkuenfte == list(range(len(alt))):
        for nummer in reversed(range(len(alt))):
            anfang, _kopf, ende = bereiche[nummer]
            zeilen[anfang:ende] = stuecke[nummer]
    else:
        ziel = bereiche[0][0] if bereiche else _anker(zeilen, name)
        for anfang, _kopf, ende in reversed(bereiche):
            while ende < len(zeilen) and not zeilen[ende].strip():
                ende += 1
            del zeilen[anfang:ende]
        einschub = []
        for stueck in stuecke:
            einschub += stueck + [""]
        if not bereiche:
            while ziel > 0 and ziel == len(zeilen) and not zeilen[ziel - 1].strip():
                zeilen.pop()
                ziel -= 1
            if einschub and ziel > 0 and zeilen[ziel - 1].strip():
                einschub = [""] + einschub
        if ziel >= len(zeilen):
            while einschub and not einschub[-1].strip():
                einschub.pop()
        zeilen[ziel:ziel] = einschub

    text = "\n".join(zeilen) + "\n"
    try:
        geprueft = tomllib.loads(text)
    except tomllib.TOMLDecodeError as fehler:
        raise ReviewError("[[{0}]]: das Ergebnis waere kein gueltiges TOML ({1}) - "
                          "product.toml bleibt unveraendert.".format(name, fehler))
    if _block_liste(geprueft, name) != neu or _ohne_bloecke(geprueft, name) != \
            _ohne_bloecke(cfg, name):
        raise ReviewError("[[{0}]]: das Ergebnis stimmt nicht mit der Eingabe ueberein - "
                          "product.toml bleibt unveraendert.".format(name))
    with io.open(pfad, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    log("  [[{0}]]: {1} Block/Bloecke (vorher {2})".format(name, len(neu), len(alt)))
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
                            if _typ_hat(spec, schluessel, wert)))
    except Exception:  # noqa: BLE001
        return ()


def _typ_hat(spec, schluessel, wert):
    """
    Ob ein Eintrag der Typtabelle eine Eigenschaft hat.

      * ein Tupel wie runtime_args: wert ist darin enthalten
      * "platzhalter": die Installationsvorlage enthaelt {wert} - so
        steht nirgends eine Liste der Typen, die msiProperties verstehen,
        die mit der Vorlage auseinanderlaufen koennte
      * sonst: Gleichheit, etwa detect_mode == "osbuild"
    """
    if schluessel == "platzhalter":
        return "{" + wert + "}" in str(spec.get("install", ""))
    vorhanden = spec.get(schluessel)
    if isinstance(vorhanden, (list, tuple)):
        return wert in vorhanden
    return vorhanden == wert


def typen_fuer_regel(regel):
    """
    Die Typen zu "nur_bei_regel": ein Paar (schluessel, wert) oder ein
    Tupel solcher Paare, von denen eines genuegt. addLocal braucht das -
    es wirkt bei MSI als ADDLOCAL und bei Inno als /COMPONENTS.
    """
    if regel and isinstance(regel[0], str):
        regel = (regel,)
    typen = set()
    for schluessel, wert in regel:
        typen.update(typen_mit(schluessel, wert))
    return tuple(sorted(typen))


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


def _entferne_auskommentierten_hinweis(zeilen, ziel, schluessel):
    """
    Nimmt eine auskommentierte Musterzeile fuer denselben Schluessel weg,
    sobald der echte Wert danebensteht.

    newproduct.py legt [uninstall] possible und note als Vorschlag an -
    auskommentiert, weil ein leerer Eintrag hier etwas anderes bedeutet
    als gar keiner. Bleibt der Vorschlag stehen, behaupten Hinweis und
    Wert Verschiedenes, und die Fortsetzungszeilen des Hinweises erklaeren
    etwas, das laengst entschieden ist.
    """
    muster = re.compile(r"^\s*#\s*" + re.escape(schluessel) + r"\s*=")
    in_sektion = False
    index = 0
    while index < len(zeilen):
        gestutzt = zeilen[index].strip()
        if gestutzt.startswith("[") and gestutzt.endswith("]"):
            if in_sektion:
                return
            in_sektion = (gestutzt == ziel)
            index += 1
            continue
        if in_sektion and muster.match(zeilen[index]):
            del zeilen[index]
            # Die eingerueckte Fortsetzung des Hinweises gehoert dazu.
            while (index < len(zeilen)
                   and zeilen[index].lstrip().startswith("#")
                   and not zeilen[index].lstrip().startswith("# ---")
                   and "=" not in zeilen[index]):
                del zeilen[index]
            return
        index += 1


def _ende_mehrzeilig(zeilen, index):
    """
    Die letzte Zeile des Werts, der in zeilen[index] beginnt: index selbst
    fuer einen einzeiligen Wert, die Zeile mit den schliessenden
    Anfuehrungszeichen fuer \"\"\"...\"\"\" bzw. '''...''', None, wenn
    der Text nie endet.
    """
    wert = zeilen[index].partition("=")[2].lstrip()
    for trenner in ('"""', "'''"):
        if wert.startswith(trenner):
            if trenner in wert[3:]:
                return index
            for folge in range(index + 1, len(zeilen)):
                if trenner in zeilen[folge]:
                    return folge
            return None
    return index


def setze_wert(pfad, sektion, schluessel, wert, art="text"):
    """
    Aendert einen einzelnen Wert in einer TOML-Datei, zeilenweise.

    Bewusst nicht ueber ein TOML-Modul: die Standardbibliothek kann TOML
    nur lesen, und ein Neuschreiben wuerde saemtliche Kommentare
    verlieren - gerade die erklaerenden, die den Dateien ihren Wert
    geben. Deshalb wird genau die eine Zeile ersetzt, alles andere
    bleibt Zeichen fuer Zeichen erhalten.

    "art" bestimmt, wie der Wert dasteht - siehe toml_wert(). Liefert
    die None, gehoert der Eintrag entfernt: so laesst sich ein einmal
    gesetztes possible = false ueber das Fenster wieder auf die Vorgabe
    des Installertyps zuruecknehmen.

    Fehlt die Sektion, wird sie angelegt. Frueher gab es hier nur ein
    False zurueck, und uebernehmen() verwarf die Eingabe stillschweigend
    - bei [uninstall] waere das der Normalfall gewesen, denn die Sektion
    fehlt in den meisten product.toml.

    Mehrzeilige Werte (\"\"\"...\"\"\") werden als Ganzes ersetzt - siehe
    _ende_mehrzeilig().
    """
    with io.open(pfad, encoding="utf-8") as handle:
        zeilen = handle.read().splitlines()
    ziel = "[" + sektion + "]"
    in_sektion = False
    sektion_gefunden = False
    letzte_zeile_der_sektion = -1
    schluessel_muster = re.compile(r"^\s*" + re.escape(schluessel) + r"\s*=")

    wert_text = toml_wert(art, wert)
    entfernen = wert_text is None
    neuer_text = "" if entfernen else schluessel + " = " + wert_text

    def schreibe():
        with io.open(pfad, "w", encoding="utf-8", newline="\n") as handle:
            handle.write("\n".join(zeilen) + "\n")

    for index, zeile in enumerate(zeilen):
        gestutzt = zeile.strip()
        if gestutzt.startswith("[") and gestutzt.endswith("]"):
            if in_sektion:
                break
            in_sektion = (gestutzt == ziel)
            sektion_gefunden = sektion_gefunden or in_sektion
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
            ende = _ende_mehrzeilig(zeilen, index)
            if ende is None:
                raise ReviewError(
                    "Der Wert {0}.{1} beginnt einen mehrzeiligen Text, der "
                    "nicht endet - bitte product.toml von Hand pruefen.".format(
                        sektion, schluessel))
            if ende > index or '"""' in zeile or "'''" in zeile:
                # Ein mehrzeiliger Wert wird als Ganzes ersetzt. Ein
                # Kommentar am Ende laesst sich dabei keiner Spalte mehr
                # zuordnen und entfaellt.
                kopf = re.match(r"^\s*" + re.escape(schluessel) + r"\s*=\s*",
                                zeile).group(0)
                if entfernen:
                    del zeilen[index:ende + 1]
                else:
                    zeilen[index:ende + 1] = (kopf + wert_text).split("\n")
                schreibe()
                return True
            if entfernen:
                del zeilen[index]
                schreibe()
                return True
            # Einrueckung, Spaltenausrichtung und einen etwaigen Kommentar
            # am Zeilenende erhalten - die Dateien sind durchgehend
            # ausgerichtet, das soll eine Aenderung nicht zerstoeren.
            kopf = re.match(r"^\s*" + re.escape(schluessel) + r"\s*=\s*",
                            zeile).group(0)
            rumpf = kopf + wert_text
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
            schreibe()
            return True

    # Der Schluessel steht noch nicht in der Datei.
    if entfernen:
        return True          # nichts zu entfernen ist auch ein Erfolg

    if letzte_zeile_der_sektion >= 0:
        zeilen.insert(letzte_zeile_der_sektion + 1, neuer_text)
        _entferne_auskommentierten_hinweis(zeilen, ziel, schluessel)
        schreibe()
        return True

    if sektion_gefunden:
        # Die Sektion ist da, aber leer.
        for index, zeile in enumerate(zeilen):
            if zeile.strip() == ziel:
                zeilen.insert(index + 1, neuer_text)
                _entferne_auskommentierten_hinweis(zeilen, ziel, schluessel)
                schreibe()
                return True

    # Sektion fehlt ganz: ans Dateiende. Das ist gueltiges TOML - eine
    # neue Tabelle beendet jede vorherige, und die Array-Tabellen
    # [[dependency]] und [[payload]] stehen in diesen Dateien nie zuletzt.
    while zeilen and not zeilen[-1].strip():
        zeilen.pop()
    zeilen += ["", ziel, neuer_text]
    schreibe()
    return True


def schreibe_aenderungen(product_id, geaendert, log=print):
    """
    Alles, was das Fenster geaendert hat: Abhaengigkeiten, Bloecke und
    einfache Werte. Eine Stelle fuer beide Wege ins Fenster - Analysieren
    und Neues Paket anlegen.
    """
    geaendert = dict(geaendert)
    if "dependency" in geaendert:
        setze_dependencies(product_id, geaendert.pop("dependency"), log)
    for name, eintraege in geaendert.pop(BLOECKE_SCHLUESSEL, {}).items():
        try:
            setze_bloecke(product_id, name, eintraege, log)
        except ReviewError as fehler:
            log("  NICHT uebernommen - " + str(fehler))
    return uebernehmen(product_id, geaendert, log)


def uebernehmen(product_id, werte, log=print):
    """
    Schreibt die bestaetigten Felder zurueck. werte ist ein Dictionary
    "sektion.schluessel" -> Text aus dem Fenster, wie ihn sammle() in
    "felder" beschreibt.

    Verglichen wird im selben Textraum, in dem auch angezeigt wird:
    blockingProcesses ist in der product.toml eine Liste, im Fenster
    "OUTLOOK, WINWORD". Ohne die gemeinsame Formatierung ueber als_text()
    saehe jedes Oeffnen nach einer Aenderung aus.
    """
    pfad = os.path.join(produkt_pfad(product_id), "product.toml")
    geaendert = 0
    vorher = lade_toml(product_id)
    for kennung, text in werte.items():
        feld = katalog_feld(kennung)
        if feld is None:
            log("  uebergangen: " + str(kennung) + " steht nicht im Feldkatalog.")
            continue
        art = feld["art"]
        sektion, schluessel = feld["sektion"], feld["schluessel"]

        # Erst pruefen, dann umwandeln: aus_text() wuerde bei einem
        # unbrauchbaren Zahlenwert mit einem ValueError abbrechen,
        # und der Aufrufer bekaeme statt einer Meldung eine Ausnahme.
        fehler = pruefe_feldwert(feld, text)
        if fehler:
            log("  NICHT uebernommen - " + fehler)
            continue

        vorhanden = vorher.get(sektion, {})
        bisher = (als_text(art, vorhanden.get(schluessel))
                  if schluessel in vorhanden else als_text(art, None))
        if bisher == als_text(art, aus_text(art, text)):
            continue

        if setze_wert(pfad, sektion, schluessel, aus_text(art, text), art):
            log("  {0}.{1}: {2!r} -> {3!r}".format(
                sektion, schluessel, bisher, text))
            geaendert += 1
        else:
            # Frueher war das der stille Fall: keine Meldung, kein
            # Eintrag, und niemand erfuhr, dass die Eingabe verloren ist.
            log("  NICHT uebernommen: {0}.{1} liess sich in product.toml "
                "nicht setzen.".format(sektion, schluessel))
    return geaendert


# ---------------------------------------------------------------------
# Ausgabe fuer den kopflosen Betrieb
# ---------------------------------------------------------------------

STUFEN_TEXT = {FEHLER: "FEHLER ", WARNUNG: "WARNUNG", HINWEIS: "Hinweis"}


def protokolliere(review, log=print):
    """Schreibt die Befunde ins Protokoll - fuer --cli und das Panel."""
    for befund in review.get("befunde", []):
        log("  " + STUFEN_TEXT[befund["stufe"]] + ": " + befund["text"])
