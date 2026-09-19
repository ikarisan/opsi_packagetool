"""
Tests fuer bin/win/versioncheck.py - die Frage "gibt es beim Hersteller
etwas Neueres?".

Kein Test geht ins Netz. Geprueft wird deshalb zweierlei getrennt: die
Auswertung einer Antwort (werte_aus, json_pfad, json_auswahl) mit
vorbereiteten Zeichenketten, und das Zusammenspiel (pruefe, lies) mit
einem untergeschobenen Abruf.

Der Vergleich Hersteller gegen lokal liegt im Panel und wird hier
mitgeprueft: Er ist der Grund, warum es vergleich_hersteller() ueberhaupt
gibt - vergleich() wertet die fehlende Paketversion als 0 und haette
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


def _lade(name, datei):
    # sys.modules-Eintrag: siehe die Erklaerung in test_depot_list.py.
    if name in sys.modules:
        return sys.modules[name]
    pfad = os.path.join(os.path.dirname(__file__), '..', 'bin', 'win', datei)
    spec = importlib.util.spec_from_file_location(name, pfad)
    modul = importlib.util.module_from_spec(spec)
    sys.modules[name] = modul
    spec.loader.exec_module(modul)
    return modul


VC = _lade('versioncheck', 'versioncheck.py')
STAND = _lade('panel_status', 'panel_status.py')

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
# drei Namensraeumen - genau deshalb ignoriert xml_pfad() sie.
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


class WerteAusTest(unittest.TestCase):
    """Aus einer Antwort wird eine Versionszeichenkette - oder ein Satz."""

    def test_json_feld(self):
        self.assertEqual(VC.werte_aus(MOZILLA, "LATEST_FIREFOX_VERSION"), "156.0")

    def test_json_feld_mit_ausdruck(self):
        # Der Grund fuer checkRegex: ESR haengt "esr" an die Version.
        self.assertEqual(
            VC.werte_aus(MOZILLA, "FIREFOX_ESR", "([0-9.]+)"), "140.16.0")

    def test_pfad_in_liste(self):
        self.assertEqual(VC.werte_aus(GITHUB, "assets.1.name"), "setup.msi")

    def test_fehlendes_feld_nennt_die_auswahl(self):
        with self.assertRaises(VC.CheckError) as fall:
            VC.werte_aus(MOZILLA, "LATEST_VERSION")
        meldung = str(fall.exception)
        self.assertIn("LATEST_VERSION", meldung)
        # Wer sich vertippt, soll nicht raten muessen, was stattdessen
        # dasteht.
        self.assertIn("LATEST_FIREFOX_VERSION", meldung)

    def test_kein_json(self):
        with self.assertRaises(VC.CheckError) as fall:
            VC.werte_aus("<html>Fehler</html>", "version")
        self.assertIn("kein JSON", str(fall.exception))

    def test_struktur_statt_wert(self):
        with self.assertRaises(VC.CheckError) as fall:
            VC.werte_aus(GITHUB, "assets")
        self.assertIn("Struktur", str(fall.exception))

    def test_rohtext_ohne_json(self):
        self.assertEqual(VC.werte_aus("  8.9.8\n"), "8.9.8")

    def test_ausdruck_ohne_treffer(self):
        with self.assertRaises(VC.CheckError) as fall:
            VC.werte_aus(GITHUB, "tag_name", "([0-9]+)x")
        self.assertIn("passt auf nichts", str(fall.exception))

    def test_ausdruck_ohne_gruppe(self):
        # Ohne Klammer zaehlt der ganze Treffer.
        self.assertEqual(VC.werte_aus(GITHUB, "tag_name", "[0-9.]+"), "8.9.8")

    def test_ausdruck_zieht_gruppe(self):
        self.assertEqual(VC.werte_aus(GITHUB, "tag_name", "v?([0-9.]+)"), "8.9.8")

    def test_ersatz_baut_die_nummer_um(self):
        # Gemessen: Git for Windows meldet "2.55.0.windows.5", installiert
        # wird "2.55.0.5". Das Stoerende steht mitten in der Nummer - mit
        # Finden allein ist das nicht auszudruecken.
        antwort = json.dumps({"tag_name": "v2.55.0.windows.5"})
        self.assertEqual(
            VC.werte_aus(antwort, "tag_name",
                         r"(\d+(?:\.\d+)*)\.windows\.(\d+)", r"\1.\2"),
            "2.55.0.5")

    def test_ersatz_bei_adoptium(self):
        # Zweiter gemessener Fall: semver "21.0.12+101.0.LTS" gegen die
        # lokale MSI-Version 21.0.12.101.
        antwort = json.dumps([{"version": {"semver": "21.0.12+101.0.LTS"}}])
        self.assertEqual(
            VC.werte_aus(antwort, "0.version.semver", r"([\d.]+)\+(\d+)", r"\1.\2"),
            "21.0.12.101")

    def test_ersatz_mit_zu_hoher_gruppe(self):
        antwort = json.dumps({"tag_name": "v2.55.0"})
        with self.assertRaises(VC.CheckError) as fall:
            VC.werte_aus(antwort, "tag_name", r"(\d+)", r"\1.\2")
        self.assertIn("Klammergruppe", str(fall.exception))

    def test_ersatz_ohne_ausdruck(self):
        antwort = json.dumps({"tag_name": "v2.55.0"})
        with self.assertRaises(VC.CheckError) as fall:
            VC.werte_aus(antwort, "tag_name", "", r"\1")
        self.assertIn("braucht ein checkRegex", str(fall.exception))

    def test_ersatz_ohne_gruppen_ist_ein_fester_text(self):
        # Ohne Gruppenbezug ist der Ersatz schlicht Text - auch das geht.
        antwort = json.dumps({"tag_name": "v2.55.0"})
        self.assertEqual(VC.werte_aus(antwort, "tag_name", "v", "V"), "V")

    def test_ganze_seite_ist_keine_version(self):
        # Die wichtigste Bremse: ohne sie stuende eine halbe HTML-Seite
        # in der Spalte und der Vergleich verglich Unsinn.
        seite = "<html>" + "x" * 400 + "</html>"
        with self.assertRaises(VC.CheckError) as fall:
            VC.werte_aus(seite)
        self.assertIn("sieht nicht nach einer Version aus", str(fall.exception))

    def test_leere_antwort(self):
        with self.assertRaises(VC.CheckError):
            VC.werte_aus("   ")

    def test_fehlerhafter_ausdruck(self):
        with self.assertRaises(VC.CheckError) as fall:
            VC.werte_aus(GITHUB, "tag_name", "([0-9")
        self.assertIn("gueltiger Ausdruck", str(fall.exception))


class XmlTest(unittest.TestCase):
    """
    Der zweite Weg in eine Antwort hinein. Gebraucht fuer Chocolatey,
    dessen OData-Feed XML ist - und dessen Namensraeume niemand in eine
    product.toml schreiben will.
    """

    def test_kurzer_name_genuegt(self):
        self.assertEqual(VC.werte_aus(CHOCO, checkXml="Version"), "8.9.8")

    def test_ganzer_pfad(self):
        self.assertEqual(
            VC.werte_aus(CHOCO, checkXml="entry/properties/Version"), "8.9.8")

    def test_attribut(self):
        self.assertEqual(
            VC.werte_aus(CHOCO, checkXml="entry/title@type"), "text")

    def test_unbekannter_abschnitt_nennt_die_auswahl(self):
        with self.assertRaises(VC.CheckError) as fall:
            VC.werte_aus(CHOCO, checkXml="entry/gibtsnicht")
        meldung = str(fall.exception)
        self.assertIn("gibtsnicht", meldung)
        self.assertIn("properties", meldung)

    def test_unbekanntes_attribut(self):
        with self.assertRaises(VC.CheckError) as fall:
            VC.werte_aus(CHOCO, checkXml="entry/title@gibtsnicht")
        self.assertIn("Attribut", str(fall.exception))

    def test_kein_xml(self):
        with self.assertRaises(VC.CheckError) as fall:
            VC.werte_aus(MOZILLA, checkXml="Version")
        self.assertIn("kein XML", str(fall.exception))

    def test_beides_zugleich_geht_nicht(self):
        with self.assertRaises(VC.CheckError) as fall:
            VC.werte_aus(CHOCO, checkJson="a", checkXml="Version")
        self.assertIn("entweder das eine", str(fall.exception))

    def test_ausdruck_wirkt_auch_auf_xml(self):
        self.assertEqual(
            VC.werte_aus(CHOCO, checkXml="Version", checkRegex=r"(\d+)\."), "8")

    def test_auswahl_fuer_den_dialog(self):
        paare = dict(VC.xml_auswahl(CHOCO))
        self.assertEqual(paare.get("entry/properties/Version"), "8.9.8")
        self.assertEqual(paare.get("entry/title@type"), "text")

    def test_auswahl_ohne_xml(self):
        self.assertEqual(VC.xml_auswahl("kein XML"), [])


class AuswahlTest(unittest.TestCase):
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
            VC.werte_aus(self.EDGE, checkJson=(
                "[Product=Stable].Releases[Platform=Windows,Architecture=x64]"
                ".ProductVersion")),
            "153.0.4234.46")

    def test_json_auswahl_greift_nicht_den_ersten(self):
        # Ohne Auswahl waere es der Dev-Kanal gewesen.
        self.assertNotEqual(
            VC.werte_aus(self.EDGE, checkJson=(
                "[Product=Stable].Releases[Platform=Linux].ProductVersion")),
            "155.0.9000.1")

    def test_json_auswahl_ohne_treffer_nennt_die_werte(self):
        with self.assertRaises(VC.CheckError) as fall:
            VC.werte_aus(self.EDGE, checkJson="[Product=Gibtsnicht].Releases")
        meldung = str(fall.exception)
        self.assertIn("Stable", meldung)
        self.assertIn("Dev", meldung)

    def test_auswahl_nur_bei_listen(self):
        with self.assertRaises(VC.CheckError) as fall:
            VC.werte_aus(MOZILLA, checkJson="[Product=Stable]")
        self.assertIn("nur bei einer Liste", str(fall.exception))

    def test_xml_auswahl_nach_attribut(self):
        self.assertEqual(
            VC.werte_aus(self.XML, checkXml="bundle[id=Editor.x64]/update@version"),
            "11.0.1.0")

    def test_xml_auswahl_ohne_treffer_nennt_die_werte(self):
        with self.assertRaises(VC.CheckError) as fall:
            VC.werte_aus(self.XML, checkXml="bundle[id=Editor.x99]/update@version")
        meldung = str(fall.exception)
        self.assertIn("Editor.x64", meldung)
        self.assertIn("Pro.exe", meldung)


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
            VC.werte_aus(YAML, checkRegex=r"softwareVersion:[^0-9]*([0-9.]+)"),
            "7.4.14")

    def test_ohne_anker_faengt_man_das_falsche(self):
        # Nicht der Ausdruck ist schuld, sondern der fehlende Anker: ganz
        # oben steht die Versionsnummer des Dateiformats. Genau so am
        # echten publiccode.yml gemessen.
        self.assertEqual(VC.werte_aus(YAML, checkRegex=r"([0-9.]+)"), "0.5.0")


class FundstellenTest(unittest.TestCase):
    """GitHub und Chocolatey als Quelle fuer die Pruefadresse."""

    def test_repo_aus_der_downloadadresse(self):
        # Der billigste Fall: In [source] url steht es laengst.
        self.assertEqual(
            VC.github_aus_adresse(
                "https://github.com/notepad-plus-plus/notepad-plus-plus"
                "/releases/download/v8.9.8/npp.8.9.8.Installer.x64.msi"),
            "notepad-plus-plus/notepad-plus-plus")

    def test_fremde_adresse_ergibt_nichts(self):
        self.assertEqual(
            VC.github_aus_adresse("https://download.mozilla.org/?product=firefox"), "")
        self.assertEqual(VC.github_aus_adresse(""), "")
        self.assertEqual(VC.github_aus_adresse("https://github.com/nuroffen"), "")

    def test_einstellungen_fuer_github(self):
        werte = VC.github_einstellungen("ip7z/7zip")
        self.assertEqual(werte["url"],
                         "https://api.github.com/repos/ip7z/7zip/releases/latest")
        self.assertEqual(werte["json"], "tag_name")
        self.assertEqual(VC.werte_aus(GITHUB, werte["json"], werte["regex"]), "8.9.8")

    def test_einstellungen_fuer_chocolatey(self):
        werte = VC.chocolatey_einstellungen("NotepadPlusPlus")
        self.assertIn("notepadplusplus", werte["url"])
        self.assertEqual(werte["json"], "")
        # Der Feed ist XML - und die Einstellungen muessen ihn auch lesen.
        self.assertEqual(
            VC.werte_aus(CHOCO, werte["json"], werte["regex"], werte["replace"],
                         werte["xml"]),
            "8.9.8")

    def test_au_skript_mit_api_adresse(self):
        alt = VC.ofwhttp.get_text
        VC.ofwhttp.get_text = lambda *a, **k: (
            '$releases = "https://api.github.com/repos/keepassxreboot/keepassxc'
            '/releases/latest"\n')
        try:
            adresse, hinweis = VC.chocolatey_au_adresse("keepassxc")
            self.assertTrue(adresse.startswith("https://api.github.com/repos/"))
            self.assertEqual(hinweis, "")
        finally:
            VC.ofwhttp.get_text = alt

    def test_au_skript_nur_mit_webseite(self):
        # Der haeufigere Fall - und dann wird eben nichts vorgeschlagen.
        alt = VC.ofwhttp.get_text
        VC.ofwhttp.get_text = lambda *a, **k: (
            '$releases = "https://www.beispiel.invalid/download.html"\n')
        try:
            adresse, hinweis = VC.chocolatey_au_adresse("irgendwas")
            self.assertEqual(adresse, "")
            self.assertIn("keine maschinenlesbare", hinweis)
        finally:
            VC.ofwhttp.get_text = alt

    def test_au_skript_fehlt(self):
        alt = VC.ofwhttp.get_text

        def werfen(*_a, **_k):
            raise VC.ofwhttp.DownloadError("404")

        VC.ofwhttp.get_text = werfen
        try:
            adresse, hinweis = VC.chocolatey_au_adresse("gibtsnicht")
            self.assertEqual(adresse, "")
            self.assertIn("update.ps1", hinweis)
        finally:
            VC.ofwhttp.get_text = alt


class JsonAuswahlTest(unittest.TestCase):
    """Die Kandidatenliste, aus der im Dialog checkJson gewaehlt wird."""

    def test_oberste_felder(self):
        paare = dict(VC.json_auswahl(MOZILLA))
        self.assertEqual(paare["LATEST_FIREFOX_VERSION"], "156.0")
        self.assertEqual(paare["FIREFOX_ESR"], "140.16.0esr")

    def test_listen_werden_mitgenommen(self):
        pfade = [pfad for pfad, _wert in VC.json_auswahl(GITHUB)]
        self.assertIn("tag_name", pfade)
        self.assertIn("assets.0.name", pfade)

    def test_kein_json(self):
        self.assertEqual(VC.json_auswahl("keine Daten"), [])

    def test_liste_ganz_oben_ohne_fuehrenden_punkt(self):
        # Gemessener Fehlschlag: api.adoptium.net und die VS-Code-API
        # antworten mit einer Liste. Der Pfad hiess dann ".0" - mit
        # fuehrendem Punkt, und der ist kein Abschnitt. Die Pruefung
        # scheiterte mit "der Abschnitt '' passt nicht".
        antwort = json.dumps([{"name": "1.138.0"}, {"name": "1.137.2"}])
        pfade = [pfad for pfad, _wert in VC.json_auswahl(antwort)]
        self.assertIn("0.name", pfade)
        self.assertNotIn(".0.name", pfade)

    def test_fuehrender_punkt_wird_verziehen(self):
        # Wer den alten Pfad schon eingetragen hat, soll nicht auf einen
        # raetselhaften Fehler laufen.
        antwort = json.dumps([{"name": "1.138.0"}])
        self.assertEqual(VC.werte_aus(antwort, ".0.name"), "1.138.0")
        self.assertEqual(VC.werte_aus(antwort, "0.name"), "1.138.0")


class PruefenTest(unittest.TestCase):
    """pruefe() und lies() samt der Datei dazwischen."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.alt_root = VC.ROOT
        VC.ROOT = self.tmp
        os.makedirs(os.path.join(self.tmp, "products", "firefox"))
        self.schreibe_toml(
            '[source]\n'
            'checkUrl  = "https://example.invalid/versions.json"\n'
            'checkJson = "LATEST_FIREFOX_VERSION"\n')
        self.alt_get_text = VC.ofwhttp.get_text

    def tearDown(self):
        VC.ROOT = self.alt_root
        VC.ofwhttp.get_text = self.alt_get_text
        shutil.rmtree(self.tmp, ignore_errors=True)

    def schreibe_toml(self, text):
        pfad = os.path.join(self.tmp, "products", "firefox", "product.toml")
        with io.open(pfad, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)

    def antworte(self, text):
        VC.ofwhttp.get_text = lambda *a, **k: text

    def scheitere(self, meldung="Es kam keine Verbindung zustande."):
        def werfen(*_a, **_k):
            raise VC.ofwhttp.DownloadError(meldung)
        VC.ofwhttp.get_text = werfen

    def test_schreibt_und_liest(self):
        self.antworte(MOZILLA)
        ergebnis = VC.pruefe("firefox")
        self.assertEqual(ergebnis["version"], "156.0")
        self.assertEqual(ergebnis["fehler"], "")
        self.assertEqual(VC.lies("firefox")["version"], "156.0")
        self.assertTrue(os.path.isfile(
            os.path.join(self.tmp, "products", "firefox", "check.json")))

    def test_ohne_checkurl_passiert_nichts(self):
        self.schreibe_toml('[source]\ntype = "msi"\n')
        self.assertIsNone(VC.pruefe("firefox"))
        self.assertEqual(VC.lies("firefox"), {})

    def test_fehlschlag_behaelt_den_letzten_stand(self):
        # Eine Stoerung im Netz darf nicht loeschen, was zuletzt galt -
        # sonst stuende die Spalte nach einem schlechten Tag leer.
        self.antworte(MOZILLA)
        VC.pruefe("firefox")
        self.scheitere()
        ergebnis = VC.pruefe("firefox")
        self.assertEqual(ergebnis["version"], "156.0")
        self.assertIn("keine Verbindung", ergebnis["fehler"])

    def test_auswertungsfehler_landet_in_der_datei(self):
        self.antworte("<html>Wartungsarbeiten</html>")
        ergebnis = VC.pruefe("firefox")
        self.assertEqual(ergebnis["version"], "")
        self.assertIn("kein JSON", ergebnis["fehler"])

    def test_lies_vertraegt_kaputte_datei(self):
        pfad = os.path.join(self.tmp, "products", "firefox", "check.json")
        with io.open(pfad, "w", encoding="utf-8") as handle:
            handle.write("{kaputt")
        self.assertEqual(VC.lies("firefox"), {})

    def test_hat_pruefadresse(self):
        self.assertTrue(VC.hat_pruefadresse("firefox"))
        self.schreibe_toml('[source]\ntype = "msi"\n')
        self.assertFalse(VC.hat_pruefadresse("firefox"))
        self.assertFalse(VC.hat_pruefadresse("gibtesnicht"))


class EvergreenTest(unittest.TestCase):
    """Die Suche nach der Pruefadresse im fremden Katalog."""

    NAMEN = ["7zip", "7ZipZS", "MozillaFirefox", "NotepadPlusPlus",
             "MicrosoftEdge", "KeePassXC", "AdoptiumTemurin21"]

    def test_genauer_treffer_zuerst(self):
        treffer = VC.evergreen_vorschlaege(self.NAMEN, "7zip")
        self.assertEqual(treffer[0], "7zip")
        self.assertIn("7ZipZS", treffer)

    def test_sonderzeichen_stoeren_nicht(self):
        # products/notepadplusplus gegen NotepadPlusPlus.json
        self.assertIn("NotepadPlusPlus",
                      VC.evergreen_vorschlaege(self.NAMEN, "notepadplusplus"))

    def test_anzeigename_hilft(self):
        # Die Produkt-ID trifft nicht, der Anzeigename schon.
        treffer = VC.evergreen_vorschlaege(self.NAMEN, "browser-standard",
                                           "Mozilla Firefox")
        self.assertIn("MozillaFirefox", treffer)

    def test_nichts_passendes(self):
        self.assertEqual(VC.evergreen_vorschlaege(self.NAMEN, "eigenbau-xyz"), [])

    def test_schwache_aehnlichkeit_wird_verworfen(self):
        # Gemessen am echten Katalog: mit difflibs Vorgabe 0.6 bekam
        # "Sizer" den Vorschlag "MSIXHero". Ein falscher Vorschlag ist
        # schlechter als gar keiner - er wird angeklickt.
        self.assertEqual(
            VC.evergreen_vorschlaege(["MSIXHero", "MicrosoftEdge"], "sizer4", "Sizer"),
            [])

    def test_suchfeld_findet_was_die_aehnlichkeit_verfehlt(self):
        # "Eclipse Temurin JRE" heisst im Katalog AdoptiumTemurin21 -
        # dafuer gibt es das Suchfeld.
        self.assertEqual(VC.evergreen_suche(self.NAMEN, "temurin"),
                         ["AdoptiumTemurin21"])
        self.assertEqual(VC.evergreen_suche(self.NAMEN, "zip"), ["7zip", "7ZipZS"])
        self.assertEqual(VC.evergreen_suche(self.NAMEN, ""), self.NAMEN)

    def test_adresse_aus_manifest(self):
        # Bauart 1, gemessen an MozillaFirefox.json.
        manifest = {"Get": {"Update": {"Uri": "https://example.invalid/v.json"}}}
        adresse, ausdruck, hinweis = VC.manifest_vorschlag(manifest)
        self.assertEqual(adresse, "https://example.invalid/v.json")
        self.assertEqual(ausdruck, "")
        self.assertEqual(hinweis, "")

    def test_flache_bauart_mit_ausdruck(self):
        # Bauart 2, gemessen an 7zip.json, Greenshot.json und
        # NotepadPlusPlus.json: Uri direkt unter Get, dazu MatchVersion -
        # und das ist genau unser checkRegex.
        manifest = {"Get": {
            "Uri": "https://api.github.com/repos/ip7z/7zip/releases/latest",
            "MatchVersion": r"(\d+(\.\d+){1,4}).*"}}
        adresse, ausdruck, hinweis = VC.manifest_vorschlag(manifest)
        self.assertTrue(adresse.endswith("releases/latest"))
        self.assertEqual(ausdruck, r"(\d+(\.\d+){1,4}).*")
        self.assertEqual(hinweis, "")

    def test_mehrere_kanaele_werden_nicht_geraten(self):
        manifest = {"Get": {"Update": {"Uri": {"Current": "https://a.invalid",
                                               "ESR": "https://b.invalid"}}}}
        adresse, _ausdruck, hinweis = VC.manifest_vorschlag(manifest)
        self.assertEqual(adresse, "")
        self.assertIn("mehrfach", hinweis)
        self.assertIn("https://a.invalid", hinweis)

    def test_manifest_ohne_adresse(self):
        adresse, _ausdruck, hinweis = VC.manifest_vorschlag({"Get": {"Download": {}}})
        self.assertEqual(adresse, "")
        self.assertIn("keine Adresse", hinweis)

    def test_katalog_nicht_erreichbar(self):
        alt = VC.ofwhttp.get_text

        def werfen(*_a, **_k):
            raise VC.ofwhttp.DownloadError("Der Name konnte nicht aufgeloest werden.")

        VC.ofwhttp.get_text = werfen
        try:
            with self.assertRaises(VC.CheckError) as fall:
                VC.evergreen_liste()
            self.assertIn("nicht erreichbar", str(fall.exception))
        finally:
            VC.ofwhttp.get_text = alt

    def test_katalog_struktur_geaendert(self):
        alt = VC.ofwhttp.get_text
        VC.ofwhttp.get_text = lambda *a, **k: '{"message": "Not Found"}'
        try:
            with self.assertRaises(VC.CheckError):
                VC.evergreen_liste()
        finally:
            VC.ofwhttp.get_text = alt

    def test_katalog_liest_namen(self):
        alt = VC.ofwhttp.get_text
        VC.ofwhttp.get_text = lambda *a, **k: json.dumps(
            [{"name": "7zip.json"}, {"name": "MozillaFirefox.json"},
             {"name": "README.md"}])
        try:
            self.assertEqual(VC.evergreen_liste(), ["7zip", "MozillaFirefox"])
        finally:
            VC.ofwhttp.get_text = alt


class VergleichHerstellerTest(unittest.TestCase):
    """Die Spalte zwischen "Version Hersteller" und "Version lokal"."""

    def test_gleich_trotz_paketversion(self):
        # Der eigentliche Grund fuer die eigene Funktion.
        self.assertEqual(STAND.vergleich_hersteller("156.0", "156.0-5"),
                         STAND.V_GLEICH)

    def test_gleich_trotz_stellenzahl(self):
        # Der zweite gemessene Fall: die MSI nennt vier Stellen, Mozilla
        # zwei. Ohne Kuerzung stuende bei jedem aktuellen Produkt ein
        # rotes "der Hersteller ist hinter uns".
        self.assertEqual(STAND.vergleich_hersteller("156.0", "156.0.0.0-5"),
                         STAND.V_GLEICH)
        self.assertEqual(STAND.vergleich_hersteller("140.16.0", "140.16.0.0-1"),
                         STAND.V_GLEICH)

    def test_nachnullen_verdecken_keine_neuerung(self):
        # Gekuerzt wird nur, was hinten Null ist - eine echte Erhoehung
        # darf dabei nicht verschwinden.
        self.assertEqual(STAND.vergleich_hersteller("156.0.1", "156.0.0.0-5"),
                         STAND.V_NEUER)
        self.assertEqual(STAND.ohne_nachnullen("26.03.00.0"), "26.03")
        self.assertEqual(STAND.ohne_nachnullen("0.0.0"), "0")

    def test_nur_so_genau_wie_der_hersteller(self):
        # Gemessen: Zabbix veroeffentlicht 7.4.14, die MSI fuehrt
        # 7.4.14.2400; LibreOffice meldet 26.8.0 zu einer MSI 26.8.0.3.
        # Die zusaetzliche Stelle ist keine neuere Version.
        self.assertEqual(STAND.vergleich_hersteller("7.4.14", "7.4.14.2400-1"),
                         STAND.V_GLEICH)
        self.assertEqual(STAND.vergleich_hersteller("26.8.0", "26.8.0.3-2"),
                         STAND.V_GLEICH)

    def test_kuerzen_verdeckt_keine_neuerung(self):
        # Gekuerzt wird nur, was der Hersteller gar nicht nennt - eine
        # Erhoehung in seinen eigenen Stellen bleibt sichtbar.
        self.assertEqual(STAND.vergleich_hersteller("7.4.15", "7.4.14.2400-1"),
                         STAND.V_NEUER)
        self.assertEqual(STAND.vergleich_hersteller("26.8.1", "26.8.0.3-2"),
                         STAND.V_NEUER)

    def test_genauerer_hersteller_wird_nicht_gekuerzt(self):
        # Andersherum wird nichts weggeworfen: Nennt der Hersteller mehr
        # Stellen als die Datei, ist das echte Information.
        self.assertEqual(STAND.vergleich_hersteller("2.55.0.5", "2.55.0-1"),
                         STAND.V_NEUER)

    def test_hersteller_weiter(self):
        self.assertEqual(STAND.vergleich_hersteller("157.0", "156.0-5"),
                         STAND.V_NEUER)

    def test_lokal_weiter(self):
        self.assertEqual(STAND.vergleich_hersteller("155.0", "156.0-1"),
                         STAND.V_AELTER)

    def test_leer_solange_nichts_geprueft_ist(self):
        self.assertEqual(STAND.vergleich_hersteller("", "156.0-5"), ("", ""))

    def test_leer_ohne_lokale_version(self):
        # Dass die lokale Version fehlt, sagt schon die Spalte probe.json.
        self.assertEqual(STAND.vergleich_hersteller("156.0", "-"), ("", ""))
        self.assertEqual(STAND.vergleich_hersteller("156.0", ""), ("", ""))

    def test_unlesbar(self):
        self.assertEqual(STAND.vergleich_hersteller("156.0", "?-1")[0], "?")

    def test_spalte_ist_eine_vergleichsspalte(self):
        # Sonst bliebe sie linksbuendig und ohne Doppelpfeil-Ueberschrift.
        self.assertIn("hersteller_lokal", STAND.V_SPALTEN)


class ReviewFelderTest(unittest.TestCase):
    """Die drei Schluessel muessen im Bestaetigungsfenster pflegbar sein."""

    def setUp(self):
        self.review = _lade('review', 'review.py')

    def test_felder_vorhanden(self):
        felder = {(f["sektion"], f["schluessel"]) for f in self.review.FELDER}
        for schluessel in ("checkUrl", "checkJson", "checkRegex"):
            self.assertIn(("source", schluessel), felder)

    def test_in_der_gruppe_produkt(self):
        for feld in self.review.FELDER:
            if feld["schluessel"] in ("checkUrl", "checkJson", "checkRegex"):
                self.assertEqual(feld["gruppe"], "Produkt")

    def test_schreiben_laesst_die_datei_heil(self):
        tmp = tempfile.mkdtemp()
        try:
            pfad = os.path.join(tmp, "product.toml")
            with io.open(pfad, "w", encoding="utf-8", newline="\n") as handle:
                handle.write('[source]\n# Kommentar bleibt\ntype = "msi"\n')
            self.review.setze_wert(pfad, "source", "checkUrl",
                                   "https://example.invalid/v.json")
            with io.open(pfad, encoding="utf-8") as handle:
                inhalt = handle.read()
            self.assertIn("# Kommentar bleibt", inhalt)
            self.assertIn('checkUrl = "https://example.invalid/v.json"', inhalt)
            self.assertIn('type = "msi"', inhalt)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
