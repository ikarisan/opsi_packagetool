"""
Tests fuer bin/win/versioncheck.py - die Frage "gibt es beim Hersteller
etwas Neueres?".

Kein Test geht ins Netz. Geprueft wird deshalb zweierlei getrennt: die
Auswertung einer Antwort (values_from, json_path, json_selection) mit
vorbereiteten Zeichenketten, und das Zusammenspiel (pruefe, lies) mit
einem untergeschobenen Abruf.

Der Vergleich Hersteller gegen lokal liegt im Panel und wird hier
mitgeprueft: Er ist der Grund, warum es comparison_vendor() ueberhaupt
gibt - comparison() wertet die fehlende Paketversion als 0 und haette
"156.0" gegen "156.0-5" rot als "Hersteller zurueck" gemeldet.
"""

import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest


def _load(name, file):
    # sys.modules-Eintrag: siehe die Erklaerung in test_depot_list.py.
    if name in sys.modules:
        return sys.modules[name]
    path = os.path.join(os.path.dirname(__file__), '..', 'bin', 'win', file)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


VC = _load('versioncheck', 'versioncheck.py')
STATUS = _load('panel_status', 'panel_status.py')

# Gemessen am 18.09.2026 an product-details.mozilla.org - gekuerzt auf
# das, worauf es hier ankommt.
MOZILLA = json.dumps({
    "FIREFOX_ESR": "140.16.0esr",
    "LATEST_FIREFOX_VERSION": "156.0",
    "FIREFOX_NIGHTLY": "158.0a1",
})

# So sieht die GitHub-Releases-API aus, der zweite haeufige Fall.
GITHUB = json.dumps({
    "tag_name": "v8.9.8",
    "assets": [{"name": "setup.exe"}, {"name": "setup.msi"}],
})

# Gekuerzte Chocolatey-Antwort, gemessen am 18.09.2026. Ein Atom-Feed mit
# drei Namensraeumen - genau deshalb ignoriert xml_path() sie.
CHOCO = """<?xml version="1.0" encoding="utf-8" standalone="yes"?>
<feed xml:base="https://community.chocolatey.org/api/v2/"
      xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices"
      xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata"
      xmlns="http://www.w3.org/2005/Atom">
  <title type="text">Packages</title>
  <entry>
    <title type="text">notepadplusplus</title>
    <link rel="edit-media" title="V2FeedPackage" href="Packages(Id='npp')/$value" />
    <m:properties>
      <d:Id>notepadplusplus</d:Id>
      <d:Version>8.9.8</d:Version>
      <d:IsLatestVersion m:type="Edm.Boolean">true</d:IsLatestVersion>
    </m:properties>
  </entry>
</feed>
"""

# Kein JSON, kein XML - der dritte Fall, fuer den es bewusst keinen
# eigenen Schluessel gibt. publiccode.yml, wie Evergreen es fuer Zabbix
# benutzt.
YAML = """publiccodeYmlVersion: 0.5.0
name: Zabbix Monitoring and Observability Platform
url: https://github.com/zabbix/zabbix
softwareVersion: Zabbix 7.4.14
releaseDate: 2026-08-25
"""


class ValuesFromTest(unittest.TestCase):
    """Aus einer Antwort wird eine Versionszeichenkette - oder ein Satz."""

    def test_json_feld(self):
        self.assertEqual(VC.values_from(MOZILLA, "LATEST_FIREFOX_VERSION"), "156.0")

    def test_json_feld_mit_ausdruck(self):
        # Der Grund fuer checkRegex: ESR haengt "esr" an die Version.
        self.assertEqual(
            VC.values_from(MOZILLA, "FIREFOX_ESR", "([0-9.]+)"), "140.16.0")

    def test_pfad_in_liste(self):
        self.assertEqual(VC.values_from(GITHUB, "assets.1.name"), "setup.msi")

    def test_fehlendes_feld_nennt_die_auswahl(self):
        with self.assertRaises(VC.CheckError) as case:
            VC.values_from(MOZILLA, "LATEST_VERSION")
        message = str(case.exception)
        self.assertIn("LATEST_VERSION", message)
        # Wer sich vertippt, soll nicht raten muessen, was stattdessen
        # dasteht.
        self.assertIn("LATEST_FIREFOX_VERSION", message)

    def test_kein_json(self):
        with self.assertRaises(VC.CheckError) as case:
            VC.values_from("<html>Fehler</html>", "version")
        self.assertIn("kein JSON", str(case.exception))

    def test_struktur_statt_wert(self):
        with self.assertRaises(VC.CheckError) as case:
            VC.values_from(GITHUB, "assets")
        self.assertIn("Struktur", str(case.exception))

    def test_rohtext_ohne_json(self):
        self.assertEqual(VC.values_from("  8.9.8\n"), "8.9.8")

    def test_ausdruck_ohne_treffer(self):
        with self.assertRaises(VC.CheckError) as case:
            VC.values_from(GITHUB, "tag_name", "([0-9]+)x")
        self.assertIn("passt auf nichts", str(case.exception))

    def test_ausdruck_ohne_gruppe(self):
        # Ohne Klammer zaehlt der ganze Treffer.
        self.assertEqual(VC.values_from(GITHUB, "tag_name", "[0-9.]+"), "8.9.8")

    def test_ausdruck_zieht_gruppe(self):
        self.assertEqual(VC.values_from(GITHUB, "tag_name", "v?([0-9.]+)"), "8.9.8")

    def test_ersatz_baut_die_nummer_um(self):
        # Gemessen: Git for Windows meldet "2.55.0.windows.5", installiert
        # wird "2.55.0.5". Das Stoerende steht mitten in der Nummer - mit
        # Finden allein ist das nicht auszudruecken.
        response = json.dumps({"tag_name": "v2.55.0.windows.5"})
        self.assertEqual(
            VC.values_from(response, "tag_name",
                         r"(\d+(?:\.\d+)*)\.windows\.(\d+)", r"\1.\2"),
            "2.55.0.5")

    def test_ersatz_bei_adoptium(self):
        # Zweiter gemessener Fall: semver "21.0.12+101.0.LTS" gegen die
        # lokale MSI-Version 21.0.12.101.
        response = json.dumps([{"version": {"semver": "21.0.12+101.0.LTS"}}])
        self.assertEqual(
            VC.values_from(response, "0.version.semver", r"([\d.]+)\+(\d+)", r"\1.\2"),
            "21.0.12.101")

    def test_ersatz_mit_zu_hoher_gruppe(self):
        response = json.dumps({"tag_name": "v2.55.0"})
        with self.assertRaises(VC.CheckError) as case:
            VC.values_from(response, "tag_name", r"(\d+)", r"\1.\2")
        self.assertIn("Klammergruppe", str(case.exception))

    def test_ersatz_ohne_ausdruck(self):
        response = json.dumps({"tag_name": "v2.55.0"})
        with self.assertRaises(VC.CheckError) as case:
            VC.values_from(response, "tag_name", "", r"\1")
        self.assertIn("braucht ein checkRegex", str(case.exception))

    def test_ersatz_ohne_gruppen_ist_ein_fester_text(self):
        # Ohne Gruppenbezug ist der Ersatz schlicht Text - auch das geht.
        response = json.dumps({"tag_name": "v2.55.0"})
        self.assertEqual(VC.values_from(response, "tag_name", "v", "V"), "V")

    def test_ganze_seite_ist_keine_version(self):
        # Die wichtigste Bremse: ohne sie stuende eine halbe HTML-Seite
        # in der Spalte und der Vergleich verglich Unsinn.
        side = "<html>" + "x" * 400 + "</html>"
        with self.assertRaises(VC.CheckError) as case:
            VC.values_from(side)
        self.assertIn("sieht nicht nach einer Version aus", str(case.exception))

    def test_leere_antwort(self):
        with self.assertRaises(VC.CheckError):
            VC.values_from("   ")

    def test_fehlerhafter_ausdruck(self):
        with self.assertRaises(VC.CheckError) as case:
            VC.values_from(GITHUB, "tag_name", "([0-9")
        self.assertIn("gueltiger Ausdruck", str(case.exception))


class XmlTest(unittest.TestCase):
    """
    Der zweite Weg in eine Antwort hinein. Gebraucht fuer Chocolatey,
    dessen OData-Feed XML ist - und dessen Namensraeume niemand in eine
    product.toml schreiben will.
    """

    def test_kurzer_name_genuegt(self):
        self.assertEqual(VC.values_from(CHOCO, checkXml="Version"), "8.9.8")

    def test_ganzer_pfad(self):
        self.assertEqual(
            VC.values_from(CHOCO, checkXml="entry/properties/Version"), "8.9.8")

    def test_attribut(self):
        self.assertEqual(
            VC.values_from(CHOCO, checkXml="entry/title@type"), "text")

    def test_unbekannter_abschnitt_nennt_die_auswahl(self):
        with self.assertRaises(VC.CheckError) as case:
            VC.values_from(CHOCO, checkXml="entry/gibtsnicht")
        message = str(case.exception)
        self.assertIn("gibtsnicht", message)
        self.assertIn("properties", message)

    def test_unbekanntes_attribut(self):
        with self.assertRaises(VC.CheckError) as case:
            VC.values_from(CHOCO, checkXml="entry/title@gibtsnicht")
        self.assertIn("Attribut", str(case.exception))

    def test_kein_xml(self):
        with self.assertRaises(VC.CheckError) as case:
            VC.values_from(MOZILLA, checkXml="Version")
        self.assertIn("kein XML", str(case.exception))

    def test_beides_zugleich_geht_nicht(self):
        with self.assertRaises(VC.CheckError) as case:
            VC.values_from(CHOCO, checkJson="a", checkXml="Version")
        self.assertIn("entweder das eine", str(case.exception))

    def test_ausdruck_wirkt_auch_auf_xml(self):
        self.assertEqual(
            VC.values_from(CHOCO, checkXml="Version", checkRegex=r"(\d+)\."), "8")

    def test_auswahl_fuer_den_dialog(self):
        pairs = dict(VC.xml_selection(CHOCO))
        self.assertEqual(pairs.get("entry/properties/Version"), "8.9.8")
        self.assertEqual(pairs.get("entry/title@type"), "text")

    def test_auswahl_ohne_xml(self):
        self.assertEqual(VC.xml_selection("kein XML"), [])


class SelectionTest(unittest.TestCase):
    """
    Die eckige Klammer: den richtigen Eintrag aus einer Liste greifen.

    Entstanden an Microsofts Edge-Schnittstelle. Dort liegen unter einem
    Kanal alle Plattformen in einem Topf, und der erste Eintrag ist
    Linux - eine Auswahl ueber die Position waere also stillschweigend
    falsch gewesen.
    """

    EDGE = json.dumps([
        {"Product": "Dev", "Releases": [
            {"Platform": "Windows", "Architecture": "x64",
             "ProductVersion": "155.0.9000.1"}]},
        {"Product": "Stable", "Releases": [
            {"Platform": "Linux", "Architecture": "x64",
             "ProductVersion": "153.0.4234.46"},
            {"Platform": "Windows", "Architecture": "x86",
             "ProductVersion": "153.0.4234.46"},
            {"Platform": "Windows", "Architecture": "x64",
             "ProductVersion": "153.0.4234.46"}]},
    ])

    XML = """<?xml version="1.0"?>
<UpdaterData xmlns="http://schemas.pdf-xchange.com/updater/tb/v2">
  <bundle id="Pro.exe"><update version="10.8.0.405" /></bundle>
  <bundle id="Editor.x64"><update version="11.0.1.0" /></bundle>
</UpdaterData>
"""

    def test_json_auswahl_nach_zwei_feldern(self):
        self.assertEqual(
            VC.values_from(self.EDGE, checkJson=(
                "[Product=Stable].Releases[Platform=Windows,Architecture=x64]"
                ".ProductVersion")),
            "153.0.4234.46")

    def test_json_auswahl_greift_nicht_den_ersten(self):
        # Ohne Auswahl waere es der Dev-Kanal gewesen.
        self.assertNotEqual(
            VC.values_from(self.EDGE, checkJson=(
                "[Product=Stable].Releases[Platform=Linux].ProductVersion")),
            "155.0.9000.1")

    def test_json_auswahl_ohne_treffer_nennt_die_werte(self):
        with self.assertRaises(VC.CheckError) as case:
            VC.values_from(self.EDGE, checkJson="[Product=Gibtsnicht].Releases")
        message = str(case.exception)
        self.assertIn("Stable", message)
        self.assertIn("Dev", message)

    def test_auswahl_nur_bei_listen(self):
        with self.assertRaises(VC.CheckError) as case:
            VC.values_from(MOZILLA, checkJson="[Product=Stable]")
        self.assertIn("nur bei einer Liste", str(case.exception))

    def test_xml_auswahl_nach_attribut(self):
        self.assertEqual(
            VC.values_from(self.XML, checkXml="bundle[id=Editor.x64]/update@version"),
            "11.0.1.0")

    def test_xml_auswahl_ohne_treffer_nennt_die_werte(self):
        with self.assertRaises(VC.CheckError) as case:
            VC.values_from(self.XML, checkXml="bundle[id=Editor.x99]/update@version")
        message = str(case.exception)
        self.assertIn("Editor.x64", message)
        self.assertIn("Pro.exe", message)


class YamlTest(unittest.TestCase):
    """
    YAML hat bewusst keinen eigenen Schluessel: In der Standardbibliothek
    gibt es keinen Leser, und fuer "eine Zeile finden" ist ein eigener
    Parser weit ueber dem Ziel.
    """

    def test_ausdruck_auf_rohtext(self):
        # Die Zeile lautet "softwareVersion: Zabbix 7.4.14" - alles bis
        # zur ersten Ziffer wird uebersprungen.
        self.assertEqual(
            VC.values_from(YAML, checkRegex=r"softwareVersion:[^0-9]*([0-9.]+)"),
            "7.4.14")

    def test_ohne_anker_faengt_man_das_falsche(self):
        # Nicht der Ausdruck ist schuld, sondern der fehlende Anker: ganz
        # oben steht die Versionsnummer des Dateiformats. Genau so am
        # echten publiccode.yml gemessen.
        self.assertEqual(VC.values_from(YAML, checkRegex=r"([0-9.]+)"), "0.5.0")


class OccurrencesTest(unittest.TestCase):
    """GitHub und Chocolatey als Quelle fuer die Pruefadresse."""

    def test_repo_aus_der_downloadadresse(self):
        # Der billigste Fall: In [source] url steht es laengst.
        self.assertEqual(
            VC.github_from_url(
                "https://github.com/notepad-plus-plus/notepad-plus-plus"
                "/releases/download/v8.9.8/npp.8.9.8.Installer.x64.msi"),
            "notepad-plus-plus/notepad-plus-plus")

    def test_fremde_adresse_ergibt_nichts(self):
        self.assertEqual(
            VC.github_from_url("https://download.mozilla.org/?product=firefox"), "")
        self.assertEqual(VC.github_from_url(""), "")
        self.assertEqual(VC.github_from_url("https://github.com/nuroffen"), "")

    def test_einstellungen_fuer_github(self):
        values = VC.github_settings("ip7z/7zip")
        self.assertEqual(values["url"],
                         "https://api.github.com/repos/ip7z/7zip/releases/latest")
        self.assertEqual(values["json"], "tag_name")
        self.assertEqual(VC.values_from(GITHUB, values["json"], values["regex"]), "8.9.8")

    def test_einstellungen_fuer_chocolatey(self):
        values = VC.chocolatey_settings("NotepadPlusPlus")
        self.assertIn("notepadplusplus", values["url"])
        self.assertEqual(values["json"], "")
        # Der Feed ist XML - und die Einstellungen muessen ihn auch lesen.
        self.assertEqual(
            VC.values_from(CHOCO, values["json"], values["regex"], values["replace"],
                         values["xml"]),
            "8.9.8")

    def test_au_skript_mit_api_adresse(self):
        old = VC.ofwhttp.get_text
        VC.ofwhttp.get_text = lambda *a, **k: (
            '$releases = "https://api.github.com/repos/keepassxreboot/keepassxc'
            '/releases/latest"\n')
        try:
            url, note = VC.chocolatey_au_url("keepassxc")
            self.assertTrue(url.startswith("https://api.github.com/repos/"))
            self.assertEqual(note, "")
        finally:
            VC.ofwhttp.get_text = old

    def test_au_skript_nur_mit_webseite(self):
        # Der haeufigere Fall - und dann wird eben nichts vorgeschlagen.
        old = VC.ofwhttp.get_text
        VC.ofwhttp.get_text = lambda *a, **k: (
            '$releases = "https://www.beispiel.invalid/download.html"\n')
        try:
            url, note = VC.chocolatey_au_url("irgendwas")
            self.assertEqual(url, "")
            self.assertIn("keine maschinenlesbare", note)
        finally:
            VC.ofwhttp.get_text = old

    def test_au_skript_fehlt(self):
        old = VC.ofwhttp.get_text

        def raise_error(*_a, **_k):
            raise VC.ofwhttp.DownloadError("404")

        VC.ofwhttp.get_text = raise_error
        try:
            url, note = VC.chocolatey_au_url("gibtsnicht")
            self.assertEqual(url, "")
            self.assertIn("update.ps1", note)
        finally:
            VC.ofwhttp.get_text = old


class JsonSelectionTest(unittest.TestCase):
    """Die Kandidatenliste, aus der im Dialog checkJson gewaehlt wird."""

    def test_oberste_felder(self):
        pairs = dict(VC.json_selection(MOZILLA))
        self.assertEqual(pairs["LATEST_FIREFOX_VERSION"], "156.0")
        self.assertEqual(pairs["FIREFOX_ESR"], "140.16.0esr")

    def test_listen_werden_mitgenommen(self):
        paths = [path for path, _value in VC.json_selection(GITHUB)]
        self.assertIn("tag_name", paths)
        self.assertIn("assets.0.name", paths)

    def test_kein_json(self):
        self.assertEqual(VC.json_selection("keine Daten"), [])

    def test_liste_ganz_oben_ohne_fuehrenden_punkt(self):
        # Gemessener Fehlschlag: api.adoptium.net und die VS-Code-API
        # antworten mit einer Liste. Der Pfad hiess dann ".0" - mit
        # fuehrendem Punkt, und der ist kein Abschnitt. Die Pruefung
        # scheiterte mit "der Abschnitt '' passt nicht".
        response = json.dumps([{"name": "1.138.0"}, {"name": "1.137.2"}])
        paths = [path for path, _value in VC.json_selection(response)]
        self.assertIn("0.name", paths)
        self.assertNotIn(".0.name", paths)

    def test_fuehrender_punkt_wird_verziehen(self):
        # Wer den alten Pfad schon eingetragen hat, soll nicht auf einen
        # raetselhaften Fehler laufen.
        response = json.dumps([{"name": "1.138.0"}])
        self.assertEqual(VC.values_from(response, ".0.name"), "1.138.0")
        self.assertEqual(VC.values_from(response, "0.name"), "1.138.0")


class CheckTest(unittest.TestCase):
    """check() und read() samt der Datei dazwischen."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old_root = VC.ROOT
        VC.ROOT = self.tmp
        os.makedirs(os.path.join(self.tmp, "products", "firefox"))
        self.write_toml(
            '[source]\n'
            'checkUrl  = "https://example.invalid/versions.json"\n'
            'checkJson = "LATEST_FIREFOX_VERSION"\n')
        self.old_get_text = VC.ofwhttp.get_text

    def tearDown(self):
        VC.ROOT = self.old_root
        VC.ofwhttp.get_text = self.old_get_text
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_toml(self, text):
        path = os.path.join(self.tmp, "products", "firefox", "product.toml")
        with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)

    def answer(self, text):
        VC.ofwhttp.get_text = lambda *a, **k: text

    def fail(self, message="Es kam keine Verbindung zustande."):
        def raise_error(*_a, **_k):
            raise VC.ofwhttp.DownloadError(message)
        VC.ofwhttp.get_text = raise_error

    def test_schreibt_und_liest(self):
        self.answer(MOZILLA)
        result = VC.check("firefox")
        self.assertEqual(result["version"], "156.0")
        self.assertEqual(result["error"], "")
        self.assertEqual(VC.read("firefox")["version"], "156.0")
        self.assertTrue(os.path.isfile(
            os.path.join(self.tmp, "products", "firefox", "check.json")))

    def test_ohne_checkurl_passiert_nichts(self):
        self.write_toml('[source]\ntype = "msi"\n')
        self.assertIsNone(VC.check("firefox"))
        self.assertEqual(VC.read("firefox"), {})

    def test_fehlschlag_behaelt_den_letzten_stand(self):
        # Eine Stoerung im Netz darf nicht loeschen, was zuletzt galt -
        # sonst stuende die Spalte nach einem schlechten Tag leer.
        self.answer(MOZILLA)
        VC.check("firefox")
        self.fail()
        result = VC.check("firefox")
        self.assertEqual(result["version"], "156.0")
        self.assertIn("keine Verbindung", result["error"])

    def test_auswertungsfehler_landet_in_der_datei(self):
        self.answer("<html>Wartungsarbeiten</html>")
        result = VC.check("firefox")
        self.assertEqual(result["version"], "")
        self.assertIn("kein JSON", result["error"])

    def test_lies_vertraegt_kaputte_datei(self):
        path = os.path.join(self.tmp, "products", "firefox", "check.json")
        with io.open(path, "w", encoding="utf-8") as handle:
            handle.write("{kaputt")
        self.assertEqual(VC.read("firefox"), {})

    def test_hat_pruefadresse(self):
        self.assertTrue(VC.has_check_url("firefox"))
        self.write_toml('[source]\ntype = "msi"\n')
        self.assertFalse(VC.has_check_url("firefox"))
        self.assertFalse(VC.has_check_url("gibtesnicht"))


class EvergreenTest(unittest.TestCase):
    """Die Suche nach der Pruefadresse im fremden Katalog."""

    NAMES = ["7zip", "7ZipZS", "MozillaFirefox", "NotepadPlusPlus",
             "MicrosoftEdge", "KeePassXC", "AdoptiumTemurin21"]

    def test_genauer_treffer_zuerst(self):
        match = VC.evergreen_suggestions(self.NAMES, "7zip")
        self.assertEqual(match[0], "7zip")
        self.assertIn("7ZipZS", match)

    def test_sonderzeichen_stoeren_nicht(self):
        # products/notepadplusplus gegen NotepadPlusPlus.json
        self.assertIn("NotepadPlusPlus",
                      VC.evergreen_suggestions(self.NAMES, "notepadplusplus"))

    def test_anzeigename_hilft(self):
        # Die Produkt-ID trifft nicht, der Anzeigename schon.
        match = VC.evergreen_suggestions(self.NAMES, "browser-standard",
                                           "Mozilla Firefox")
        self.assertIn("MozillaFirefox", match)

    def test_nichts_passendes(self):
        self.assertEqual(VC.evergreen_suggestions(self.NAMES, "eigenbau-xyz"), [])

    def test_schwache_aehnlichkeit_wird_verworfen(self):
        # Gemessen am echten Katalog: mit difflibs Vorgabe 0.6 bekam
        # "Sizer" den Vorschlag "MSIXHero". Ein falscher Vorschlag ist
        # schlechter als gar keiner - er wird angeklickt.
        self.assertEqual(
            VC.evergreen_suggestions(["MSIXHero", "MicrosoftEdge"], "sizer4", "Sizer"),
            [])

    def test_suchfeld_findet_was_die_aehnlichkeit_verfehlt(self):
        # "Eclipse Temurin JRE" heisst im Katalog AdoptiumTemurin21 -
        # dafuer gibt es das Suchfeld.
        self.assertEqual(VC.evergreen_search(self.NAMES, "temurin"),
                         ["AdoptiumTemurin21"])
        self.assertEqual(VC.evergreen_search(self.NAMES, "zip"), ["7zip", "7ZipZS"])
        self.assertEqual(VC.evergreen_search(self.NAMES, ""), self.NAMES)

    def test_adresse_aus_manifest(self):
        # Bauart 1, gemessen an MozillaFirefox.json.
        manifest = {"Get": {"Update": {"Uri": "https://example.invalid/v.json"}}}
        url, expression, note = VC.manifest_suggestion(manifest)
        self.assertEqual(url, "https://example.invalid/v.json")
        self.assertEqual(expression, "")
        self.assertEqual(note, "")

    def test_flache_bauart_mit_ausdruck(self):
        # Bauart 2, gemessen an 7zip.json, Greenshot.json und
        # NotepadPlusPlus.json: Uri direkt unter Get, dazu MatchVersion -
        # und das ist genau unser checkRegex.
        manifest = {"Get": {
            "Uri": "https://api.github.com/repos/ip7z/7zip/releases/latest",
            "MatchVersion": r"(\d+(\.\d+){1,4}).*"}}
        url, expression, note = VC.manifest_suggestion(manifest)
        self.assertTrue(url.endswith("releases/latest"))
        self.assertEqual(expression, r"(\d+(\.\d+){1,4}).*")
        self.assertEqual(note, "")

    def test_mehrere_kanaele_werden_nicht_geraten(self):
        manifest = {"Get": {"Update": {"Uri": {"Current": "https://a.invalid",
                                               "ESR": "https://b.invalid"}}}}
        url, _expression, note = VC.manifest_suggestion(manifest)
        self.assertEqual(url, "")
        self.assertIn("mehrfach", note)
        self.assertIn("https://a.invalid", note)

    def test_manifest_ohne_adresse(self):
        url, _expression, note = VC.manifest_suggestion({"Get": {"Download": {}}})
        self.assertEqual(url, "")
        self.assertIn("keine Adresse", note)

    def test_katalog_nicht_erreichbar(self):
        old = VC.ofwhttp.get_text

        def raise_error(*_a, **_k):
            raise VC.ofwhttp.DownloadError("Der Name konnte nicht aufgeloest werden.")

        VC.ofwhttp.get_text = raise_error
        try:
            with self.assertRaises(VC.CheckError) as case:
                VC.evergreen_items()
            self.assertIn("nicht erreichbar", str(case.exception))
        finally:
            VC.ofwhttp.get_text = old

    def test_katalog_struktur_geaendert(self):
        old = VC.ofwhttp.get_text
        VC.ofwhttp.get_text = lambda *a, **k: '{"message": "Not Found"}'
        try:
            with self.assertRaises(VC.CheckError):
                VC.evergreen_items()
        finally:
            VC.ofwhttp.get_text = old

    def test_katalog_liest_namen(self):
        old = VC.ofwhttp.get_text
        VC.ofwhttp.get_text = lambda *a, **k: json.dumps(
            [{"name": "7zip.json"}, {"name": "MozillaFirefox.json"},
             {"name": "README.md"}])
        try:
            self.assertEqual(VC.evergreen_items(), ["7zip", "MozillaFirefox"])
        finally:
            VC.ofwhttp.get_text = old


class ComparisonVendorTest(unittest.TestCase):
    """Die Spalte zwischen "Version Hersteller" und "Version lokal"."""

    def test_gleich_trotz_paketversion(self):
        # Der eigentliche Grund fuer die eigene Funktion.
        self.assertEqual(STATUS.comparison_vendor("156.0", "156.0-5"),
                         STATUS.V_SAME)

    def test_gleich_trotz_stellenzahl(self):
        # Der zweite gemessene Fall: die MSI nennt vier Stellen, Mozilla
        # zwei. Ohne Kuerzung stuende bei jedem aktuellen Produkt ein
        # rotes "der Hersteller ist hinter uns".
        self.assertEqual(STATUS.comparison_vendor("156.0", "156.0.0.0-5"),
                         STATUS.V_SAME)
        self.assertEqual(STATUS.comparison_vendor("140.16.0", "140.16.0.0-1"),
                         STATUS.V_SAME)

    def test_nachnullen_verdecken_keine_neuerung(self):
        # Gekuerzt wird nur, was hinten Null ist - eine echte Erhoehung
        # darf dabei nicht verschwinden.
        self.assertEqual(STATUS.comparison_vendor("156.0.1", "156.0.0.0-5"),
                         STATUS.V_NEWER)
        self.assertEqual(STATUS.without_trailing_zeros("26.03.00.0"), "26.03")
        self.assertEqual(STATUS.without_trailing_zeros("0.0.0"), "0")

    def test_nur_so_genau_wie_der_hersteller(self):
        # Gemessen: Zabbix veroeffentlicht 7.4.14, die MSI fuehrt
        # 7.4.14.2400; LibreOffice meldet 26.8.0 zu einer MSI 26.8.0.3.
        # Die zusaetzliche Stelle ist keine neuere Version.
        self.assertEqual(STATUS.comparison_vendor("7.4.14", "7.4.14.2400-1"),
                         STATUS.V_SAME)
        self.assertEqual(STATUS.comparison_vendor("26.8.0", "26.8.0.3-2"),
                         STATUS.V_SAME)

    def test_kuerzen_verdeckt_keine_neuerung(self):
        # Gekuerzt wird nur, was der Hersteller gar nicht nennt - eine
        # Erhoehung in seinen eigenen Stellen bleibt sichtbar.
        self.assertEqual(STATUS.comparison_vendor("7.4.15", "7.4.14.2400-1"),
                         STATUS.V_NEWER)
        self.assertEqual(STATUS.comparison_vendor("26.8.1", "26.8.0.3-2"),
                         STATUS.V_NEWER)

    def test_genauerer_hersteller_wird_nicht_gekuerzt(self):
        # Andersherum wird nichts weggeworfen: Nennt der Hersteller mehr
        # Stellen als die Datei, ist das echte Information.
        self.assertEqual(STATUS.comparison_vendor("2.55.0.5", "2.55.0-1"),
                         STATUS.V_NEWER)

    def test_hersteller_weiter(self):
        self.assertEqual(STATUS.comparison_vendor("157.0", "156.0-5"),
                         STATUS.V_NEWER)

    def test_lokal_weiter(self):
        self.assertEqual(STATUS.comparison_vendor("155.0", "156.0-1"),
                         STATUS.V_OLDER)

    def test_leer_solange_nichts_geprueft_ist(self):
        self.assertEqual(STATUS.comparison_vendor("", "156.0-5"), ("", ""))

    def test_leer_ohne_lokale_version(self):
        # Dass die lokale Version fehlt, sagt schon die Spalte probe.json.
        self.assertEqual(STATUS.comparison_vendor("156.0", "-"), ("", ""))
        self.assertEqual(STATUS.comparison_vendor("156.0", ""), ("", ""))

    def test_unlesbar(self):
        self.assertEqual(STATUS.comparison_vendor("156.0", "?-1")[0], "?")

    def test_spalte_ist_eine_vergleichsspalte(self):
        # Sonst bliebe sie linksbuendig und ohne Doppelpfeil-Ueberschrift.
        self.assertIn("vendor_local", STATUS.V_COLUMNS)


# Gekuerzte Antwort der GitHub-Releases-API fuer Notepad++, so wie sie am
# 30.09.2026 aussah: der Fall, an dem "Von URL laden" still die alte
# Version holte.
NPP_RELEASE = json.dumps({
    "tag_name": "v8.9.8.1",
    "assets": [
        {"name": "npp.8.9.8.1.Installer.arm64.exe",
         "browser_download_url": "https://github.com/notepad-plus-plus/"
         "notepad-plus-plus/releases/download/v8.9.8.1/npp.8.9.8.1.Installer.arm64.exe"},
        {"name": "npp.8.9.8.1.Installer.x64.msi",
         "browser_download_url": "https://github.com/notepad-plus-plus/"
         "notepad-plus-plus/releases/download/v8.9.8.1/npp.8.9.8.1.Installer.x64.msi"},
    ],
})
NPP_OLD_URL = ("https://github.com/notepad-plus-plus/notepad-plus-plus/releases/"
               "download/v8.9.8/npp.8.9.8.Installer.x64.msi")

# Eine Downloadseite, die mehrere Versionen auflistet - relativ verlinkt
# und mit &amp;, wie HTML es schreibt.
DOWNLOAD_PAGE = """<html><body>
<a href="/ftp/python/3.13.9/python-3.13.9-amd64.exe">3.13.9</a>
<a href="/ftp/python/3.13.15/python-3.13.15-amd64.exe">3.13.15</a>
<a href="/ftp/python/3.13.10/python-3.13.10-amd64.exe">3.13.10</a>
<a href="/get?file=setup.msi&amp;arch=x64">msi</a>
</body></html>"""


class DownloadRuleTest(unittest.TestCase):
    """urlRegex/urlPage/urlPick - die Auswertung ohne Netz."""

    def test_github_asset_der_neuesten_version(self):
        source = {"urlRegex": VC.github_download_regex(NPP_OLD_URL)}
        result = VC.evaluate_download(NPP_RELEASE, source, "https://api.github.com/x")
        self.assertEqual(result["error"], "")
        self.assertEqual(result["count"], 1)
        self.assertTrue(result["url"].endswith("/v8.9.8.1/npp.8.9.8.1.Installer.x64.msi"))

    def test_vorschlag_laesst_die_architektur_stehen(self):
        # "x64" darf nicht zu einer Zahl werden, sonst traefe der Ausdruck
        # auch die arm64-Datei.
        expression = VC.github_download_regex(NPP_OLD_URL)
        self.assertIn(r"x64\.msi", expression)
        self.assertNotIn("8.9.8", expression)

    def test_vorschlag_mit_zusammengezogener_tagnummer(self):
        # 7-Zip: Tag "26.03", Datei "7z2603-x64.msi".
        expression = VC.github_download_regex(
            "https://github.com/ip7z/7zip/releases/download/26.03/7z2603-x64.msi")
        text = '"browser_download_url": "https://github.com/ip7z/7zip/releases/download/26.04/7z2604-x64.msi"'
        result = VC.evaluate_download(text, {"urlRegex": expression}, "")
        self.assertTrue(result["url"].endswith("7z2604-x64.msi"))

    def test_kein_vorschlag_ohne_github_release(self):
        self.assertEqual(VC.github_download_regex("https://example.org/a/b/c/d/e.msi"), "")
        self.assertEqual(VC.github_download_regex(""), "")

    def test_highest_relativ_und_aufgeloest(self):
        source = {"urlRegex": r'href="([^"]*python-3\.13\.\d+-amd64\.exe)"',
                  "urlPick": "highest"}
        result = VC.evaluate_download(
            DOWNLOAD_PAGE, source, "https://www.python.org/downloads/windows/")
        self.assertEqual(result["count"], 3)
        self.assertEqual(result["url"], "https://www.python.org/ftp/python/3.13.15/"
                                        "python-3.13.15-amd64.exe")

    def test_first_nimmt_den_ersten(self):
        source = {"urlRegex": r'href="([^"]*python-3\.13\.\d+-amd64\.exe)"'}
        result = VC.evaluate_download(DOWNLOAD_PAGE, source, "https://www.python.org/")
        self.assertIn("3.13.9", result["url"])

    def test_html_entitaeten(self):
        source = {"urlRegex": r'href="(/get\?file=[^"]+)"'}
        result = VC.evaluate_download(DOWNLOAD_PAGE, source, "https://example.org/dl/")
        self.assertEqual(result["url"], "https://example.org/get?file=setup.msi&arch=x64")

    def test_kein_treffer_zeigt_die_stelle(self):
        result = VC.evaluate_download(DOWNLOAD_PAGE, {"urlRegex": r"nirgends(\d+)"},
                                      "https://example.org/")
        self.assertIn("passt auf nichts", result["error"])
        self.assertIn(".exe", result["error"])

    def test_kaputter_ausdruck(self):
        result = VC.evaluate_download(DOWNLOAD_PAGE, {"urlRegex": "(["}, "")
        self.assertIn("kein gueltiger Ausdruck", result["error"])

    def test_unbekanntes_pick(self):
        result = VC.evaluate_download(DOWNLOAD_PAGE, {"urlRegex": "(x)", "urlPick": "last"}, "")
        self.assertIn("urlPick", result["error"])

    def test_nur_http(self):
        result = VC.evaluate_download('src="javascript:alert(1)"',
                                      {"urlRegex": r'src="([^"]+)"'}, "https://example.org/")
        self.assertIn("keine http(s)-Adresse", result["error"])

    def test_seite_mit_version(self):
        source = {"urlPage": "https://cdn.example/stable/7.4/{version}/",
                  "urlRegex": "(x)"}
        self.assertEqual(VC.download_page(source, "7.4.15"),
                         "https://cdn.example/stable/7.4/7.4.15/")
        with self.assertRaises(VC.CheckError):
            VC.download_page(source, "")

    def test_leere_seite_heisst_checkurl(self):
        source = {"checkUrl": "https://api.example/latest", "urlRegex": "(x)"}
        self.assertEqual(VC.download_page(source), "https://api.example/latest")


class DownloadCheckTest(CheckTest):
    """check() schreibt die ermittelte Adresse mit - aus derselben Antwort."""

    def setUp(self):
        super().setUp()
        self.write_toml(
            '[source]\n'
            'checkUrl  = "https://api.github.com/repos/npp/npp/releases/latest"\n'
            'checkJson = "tag_name"\n'
            'checkRegex = "v?([0-9.]+)"\n'
            "urlRegex = '" + VC.github_download_regex(NPP_OLD_URL) + "'\n")
        self.calls = []

        def get_text(url, *_a, **_k):
            self.calls.append(url)
            return NPP_RELEASE
        VC.ofwhttp.get_text = get_text

    def test_adresse_in_check_json_ohne_zweite_anfrage(self):
        result = VC.check("firefox")
        self.assertEqual(result["version"], "8.9.8.1")
        self.assertIn("8.9.8.1.Installer.x64.msi", result["download_url"])
        self.assertEqual(result["download_error"], "")
        self.assertEqual(len(self.calls), 1)

    def test_fehlschlag_ohne_antwort(self):
        VC.check("firefox")
        self.fail()
        result = VC.check("firefox")
        self.assertIn("nicht abrufbar", result["download_error"])
        # Die zuletzt ermittelte Adresse bleibt stehen.
        self.assertIn("8.9.8.1", result["download_url"])

    # Die geerbten Tests passen hier nicht - die Datei ist eine andere.
    test_schreibt_und_liest = test_ohne_checkurl_passiert_nichts = None
    test_fehlschlag_behaelt_den_letzten_stand = None
    test_auswertungsfehler_landet_in_der_datei = None


class UrlColumnTest(unittest.TestCase):
    """Die Spalte URL der Produktliste - status.download_state()."""

    def state(self, source, check=None, vendor_char=""):
        return STATUS.download_state(source, check or {}, vendor_char)

    def test_versionsnummer_in_der_adresse(self):
        self.assertEqual(STATUS.url_version(NPP_OLD_URL), "8.9.8")
        for url in ("https://aka.ms/vc14/vc_redist.x64.exe",
                    "https://go.microsoft.com/fwlink/?linkid=2124701",
                    "https://download.mozilla.org/?product=firefox-msi-latest-ssl&os=win64",
                    "https://api.adoptium.net/v3/installer/latest/21/ga/windows/x64/jre"):
            self.assertEqual(STATUS.url_version(url), "", url)

    def test_zeichen(self):
        self.assertEqual(self.state({})[:2], STATUS.D_NONE)
        self.assertEqual(self.state({"url": "https://aka.ms/x.exe"})[:2], STATUS.D_FIXED)
        self.assertEqual(self.state({"url": NPP_OLD_URL})[:2], STATUS.D_VERSIONED)
        self.assertEqual(self.state({"url": NPP_OLD_URL}, {"version": "8.9.8.1"},
                                    STATUS.V_NEWER[0])[:2], STATUS.D_STALE)
        self.assertEqual(self.state({"urlRegex": "(x)"})[:2], STATUS.D_RESOLVED)
        self.assertEqual(self.state({"urlRegex": "(x)"},
                                    {"download_error": "kaputt"})[:2], STATUS.D_BROKEN)
        self.assertEqual(STATUS.download_state({"url": "x"}, {}, "", False), ("", "", ""))

    def test_jedes_zeichen_hat_eine_erklaerung(self):
        # Die Erklaerung beginnt mit dem Zeichen selbst - so versteht man
        # den Mouse-Over auch ohne die Legende in der Ueberschrift.
        cases = [({}, {}, ""), ({"url": "https://aka.ms/x.exe"}, {}, ""),
                 ({"url": NPP_OLD_URL}, {}, ""),
                 ({"url": NPP_OLD_URL}, {"version": "8.9.8.1"}, STATUS.V_NEWER[0]),
                 ({"urlRegex": "(x)"}, {"download_url": "https://a/b.msi"}, ""),
                 ({"urlRegex": "(x)"}, {"download_error": "kaputt"}, "")]
        for source, check, vendor in cases:
            char, _tag, note = STATUS.download_state(source, check, vendor)
            self.assertTrue(note.startswith(char), (char, note[:40]))
        note = STATUS.download_state({"url": NPP_OLD_URL}, {"version": "8.9.8.1"},
                                     STATUS.V_NEWER[0])[2]
        self.assertIn("8.9.8", note)
        self.assertIn("8.9.8.1", note)

    def test_sortierung(self):
        order = sorted(["✓", "–", "‼", "↻", "!", "✗"],
                       key=lambda v: STATUS.sort_key("url", v))
        self.assertEqual(order[:3], ["‼", "✗", "!"])

    def test_warnung_vor_dem_laden(self):
        warning = STATUS.stale_url_warning({"url": NPP_OLD_URL}, {"version": "8.9.8.1"},
                                           STATUS.V_NEWER[0], "8.9.8-7")
        self.assertIn("WARNUNG", warning)
        self.assertIn("8.9.8.1", warning)
        self.assertEqual(STATUS.stale_url_warning(
            {"url": NPP_OLD_URL}, {"version": "8.9.8"}, STATUS.V_SAME[0], "8.9.8"), "")
        self.assertEqual(STATUS.stale_url_warning(
            {"url": NPP_OLD_URL, "urlRegex": "(x)"}, {"version": "8.9.8.1"},
            STATUS.V_NEWER[0], "8.9.8"), "")


class GitForWindowsTest(unittest.TestCase):
    """
    Git for Windows haengt die Zaehlung erst ab .windows.2 an: der Tag
    v2.56.0.windows.1 gehoert zur Datei 2.56.0. Mit "\\1.\\2" allein stand
    beim Hersteller 2.56.0.1 und die Spalte meldete dauerhaft ⯈.
    """

    RULE = r"(\d+(?:\.\d+)*)\.windows\.(?:1$|(\d+))"

    def version(self, tag):
        return VC.values_from(json.dumps({"tag_name": tag}), "tag_name", self.RULE, r"\1.\2")

    def test_windows_1_ohne_anhang(self):
        self.assertEqual(self.version("v2.56.0.windows.1"), "2.56.0")

    def test_ab_windows_2_mit_anhang(self):
        self.assertEqual(self.version("v2.55.0.windows.5"), "2.55.0.5")
        self.assertEqual(self.version("v2.60.0.windows.10"), "2.60.0.10")

    def test_passt_zur_lokalen_version(self):
        self.assertEqual(STATUS.comparison_vendor(self.version("v2.56.0.windows.1"),
                                                  "2.56.0-1"), STATUS.V_SAME)


class FixedVersionHintTest(unittest.TestCase):
    """
    Eine neue Datei unter einer festgehaltenen Produktversion - gemessen an
    WebView2: die Datei meldet 1.3.271.7, [source] version sagt 153, der
    Hersteller 154.
    """

    SOURCE = {"version": "153.0.4234.48"}
    BEFORE = {"size": 213053648, "version": "1.3.269.9"}
    AFTER = {"size": 212373712, "version": "1.3.271.7"}
    CHECK = {"version": "154.0.4258.48"}

    def test_neue_datei_und_hersteller_weiter(self):
        text, suggestion = STATUS.fixed_version_hint(
            self.SOURCE, self.BEFORE, self.AFTER, self.CHECK)
        self.assertEqual(suggestion, "154.0.4258.48")
        self.assertIn("153.0.4234.48", text)
        self.assertIn("1.3.271.7", text)

    def test_dieselbe_datei_kein_vorschlag(self):
        # Die Datei ist unveraendert - dann stimmt der feste Wert vermutlich
        # noch, und die Herstellerversion einzusetzen waere geraten.
        self.assertEqual(STATUS.fixed_version_hint(
            self.SOURCE, self.AFTER, dict(self.AFTER), self.CHECK), ("", ""))

    def test_hersteller_nicht_weiter(self):
        self.assertEqual(STATUS.fixed_version_hint(
            self.SOURCE, self.BEFORE, self.AFTER, {"version": "153.0.4234.48"}), ("", ""))

    def fresh(self, source, file_offset):
        """Dieselbe Datei wie beim letzten Analysieren, file_offset Sekunden
        nach (+) bzw. vor (-) der letzten Versionspruefung geladen."""
        import datetime
        checked = datetime.datetime(2026, 9, 30, 19, 7, 13)
        check = dict(self.CHECK, checked_at=checked.isoformat())
        return STATUS.fixed_version_hint(source, self.AFTER, dict(self.AFTER), check,
                                         checked.timestamp() + file_offset)

    def test_schon_analysiert_von_versionsloser_adresse(self):
        # Der Stand, den der Benutzer vorfand: Datei geladen und analysiert,
        # beim zweiten "Analysieren" aendert sich nichts mehr - der
        # Vorschlag muss trotzdem kommen.
        source = dict(self.SOURCE, url="https://go.microsoft.com/fwlink/?linkid=2124701")
        self.assertEqual(self.fresh(source, 3900)[1], "154.0.4258.48")

    def test_datei_aelter_als_die_pruefung(self):
        source = dict(self.SOURCE, url="https://go.microsoft.com/fwlink/?linkid=2124701")
        self.assertEqual(self.fresh(source, -60), ("", ""))

    def test_feste_adresse_mit_version_liefert_die_alte(self):
        source = dict(self.SOURCE, url=NPP_OLD_URL)
        self.assertEqual(self.fresh(source, 3900), ("", ""))

    def test_ohne_festen_wert_nichts(self):
        self.assertEqual(STATUS.fixed_version_hint(
            {}, self.BEFORE, self.AFTER, self.CHECK), ("", ""))


class FetchWithRuleTest(unittest.TestCase):
    """fetch_product(): ermittelt live und weicht nie still auf url aus."""

    def setUp(self):
        self.fetch = _load('fetch', 'fetch.py')
        self.tmp = tempfile.mkdtemp()
        self.old_root = self.fetch.ROOT
        self.fetch.ROOT = self.tmp
        os.makedirs(os.path.join(self.tmp, "products", "npp", "files"))
        self.old = (VC.ofwhttp.get_text, self.fetch.ofwhttp.download,
                    self.fetch.probe.remember_vendor_filename)
        self.loaded = []

        def download(url, dest, **_k):
            self.loaded.append(url)
            with open(dest, "wb") as handle:
                handle.write(b"x")
            return dest, os.path.basename(url)
        self.fetch.ofwhttp.download = download
        self.fetch.probe.remember_vendor_filename = lambda *a, **k: None
        self.log = []

    def tearDown(self):
        (VC.ofwhttp.get_text, self.fetch.ofwhttp.download,
         self.fetch.probe.remember_vendor_filename) = self.old
        self.fetch.ROOT = self.old_root
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_toml(self, text):
        with io.open(os.path.join(self.tmp, "products", "npp", "product.toml"),
                     "w", encoding="utf-8", newline="\n") as handle:
            handle.write('[source]\ninstaller = "files/npp.msi"\n' + text)

    def test_ermittelte_adresse_wird_geladen(self):
        self.write_toml('url = "' + NPP_OLD_URL + '"\n'
                        'checkUrl = "https://api.github.com/x"\n'
                        "urlRegex = '" + VC.github_download_regex(NPP_OLD_URL) + "'\n")
        VC.ofwhttp.get_text = lambda *a, **k: NPP_RELEASE
        self.fetch.fetch_product("npp", log=self.log.append)
        self.assertEqual(len(self.loaded), 1)
        self.assertIn("v8.9.8.1", self.loaded[0])

    def test_kein_stilles_ausweichen(self):
        self.write_toml('url = "' + NPP_OLD_URL + '"\n'
                        'checkUrl = "https://api.github.com/x"\n'
                        "urlRegex = 'nirgends(\\d+)'\n")
        VC.ofwhttp.get_text = lambda *a, **k: NPP_RELEASE
        with self.assertRaises(self.fetch.FetchError):
            self.fetch.fetch_product("npp", log=self.log.append)
        self.assertEqual(self.loaded, [])

    def test_ohne_adresse_uebersprungen(self):
        self.write_toml("")
        self.assertIsNone(self.fetch.fetch_product("npp", log=self.log.append))
        self.assertIn("uebersprungen", " ".join(self.log))

    def test_dateipaket_ist_kein_fehler(self):
        with io.open(os.path.join(self.tmp, "products", "npp", "product.toml"),
                     "w", encoding="utf-8") as handle:
            handle.write('[source]\ntype = "files"\n')
        self.assertIsNone(self.fetch.fetch_product("npp", log=self.log.append))


class ReviewFieldsTest(unittest.TestCase):
    """Die drei Schluessel muessen im Bestaetigungsfenster pflegbar sein."""

    def setUp(self):
        self.review = _load('review', 'review.py')

    def test_felder_vorhanden(self):
        fields = {(f["section"], f["key"]) for f in self.review.FIELDS}
        for key in ("checkUrl", "checkJson", "checkRegex"):
            self.assertIn(("source", key), fields)

    def test_in_der_gruppe_herkunft(self):
        # Download und Versionspruefung haben eine eigene Karte - mit den
        # uebrigen Produktfeldern wurde die Karte Produkt zu hoch.
        for field in self.review.FIELDS:
            if field["key"] in ("checkUrl", "checkJson", "checkRegex", "url",
                                "urlPage", "urlRegex", "urlPick"):
                self.assertEqual(field["group"], "Herkunft")

    def test_download_felder_mit_erklaerung(self):
        # Ohne Mouse-Over weiss niemand, was in urlRegex gehoert.
        fields = {f["key"]: f for f in self.review.FIELDS if f["section"] == "source"}
        for key in ("url", "urlPage", "urlRegex", "urlPick"):
            self.assertIn(key, fields)
            self.assertTrue(fields[key].get("tip"), key + " ohne Erklaerung")

    def test_kaputter_ausdruck_wird_abgewiesen(self):
        field = {"key": "source.urlRegex", "kind": "text", "label": "urlRegex"}
        self.assertIn("kein gueltiger Ausdruck",
                      self.review.check_field_value(field, "href=\"([^\"]*"))
        self.assertEqual(self.review.check_field_value(field, r'href="([^"]*\.msi)"'), "")

    def test_schreiben_laesst_die_datei_heil(self):
        tmp = tempfile.mkdtemp()
        try:
            path = os.path.join(tmp, "product.toml")
            with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write('[source]\n# Kommentar bleibt\ntype = "msi"\n')
            self.review.set_value(path, "source", "checkUrl",
                                   "https://example.invalid/v.json")
            with io.open(path, encoding="utf-8") as handle:
                content = handle.read()
            self.assertIn("# Kommentar bleibt", content)
            self.assertIn('checkUrl = "https://example.invalid/v.json"', content)
            self.assertIn('type = "msi"', content)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
