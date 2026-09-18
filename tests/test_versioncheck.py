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
import tempfile
import unittest


def _lade(name, datei):
    pfad = os.path.join(os.path.dirname(__file__), '..', 'bin', 'win', datei)
    spec = importlib.util.spec_from_file_location(name, pfad)
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    return modul


VC = _lade('versioncheck', 'versioncheck.py')
PANEL = _lade('opsi_panel', 'opsi_panel.py')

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
            "MatchVersion": "(\d+(\.\d+){1,4}).*"}}
        adresse, ausdruck, hinweis = VC.manifest_vorschlag(manifest)
        self.assertTrue(adresse.endswith("releases/latest"))
        self.assertEqual(ausdruck, "(\d+(\.\d+){1,4}).*")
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
        self.assertEqual(PANEL.vergleich_hersteller("156.0", "156.0-5"),
                         PANEL.V_GLEICH)

    def test_gleich_trotz_stellenzahl(self):
        # Der zweite gemessene Fall: die MSI nennt vier Stellen, Mozilla
        # zwei. Ohne Kuerzung stuende bei jedem aktuellen Produkt ein
        # rotes "der Hersteller ist hinter uns".
        self.assertEqual(PANEL.vergleich_hersteller("156.0", "156.0.0.0-5"),
                         PANEL.V_GLEICH)
        self.assertEqual(PANEL.vergleich_hersteller("140.16.0", "140.16.0.0-1"),
                         PANEL.V_GLEICH)

    def test_nachnullen_verdecken_keine_neuerung(self):
        # Gekuerzt wird nur, was hinten Null ist - eine echte Erhoehung
        # darf dabei nicht verschwinden.
        self.assertEqual(PANEL.vergleich_hersteller("156.0.1", "156.0.0.0-5"),
                         PANEL.V_NEUER)
        self.assertEqual(PANEL.ohne_nachnullen("26.03.00.0"), "26.03")
        self.assertEqual(PANEL.ohne_nachnullen("0.0.0"), "0")

    def test_hersteller_weiter(self):
        self.assertEqual(PANEL.vergleich_hersteller("157.0", "156.0-5"),
                         PANEL.V_NEUER)

    def test_lokal_weiter(self):
        self.assertEqual(PANEL.vergleich_hersteller("155.0", "156.0-1"),
                         PANEL.V_AELTER)

    def test_leer_solange_nichts_geprueft_ist(self):
        self.assertEqual(PANEL.vergleich_hersteller("", "156.0-5"), ("", ""))

    def test_leer_ohne_lokale_version(self):
        # Dass die lokale Version fehlt, sagt schon die Spalte probe.json.
        self.assertEqual(PANEL.vergleich_hersteller("156.0", "-"), ("", ""))
        self.assertEqual(PANEL.vergleich_hersteller("156.0", ""), ("", ""))

    def test_unlesbar(self):
        self.assertEqual(PANEL.vergleich_hersteller("156.0", "?-1")[0], "?")

    def test_spalte_ist_eine_vergleichsspalte(self):
        # Sonst bliebe sie linksbuendig und ohne Doppelpfeil-Ueberschrift.
        self.assertIn("hersteller_lokal", PANEL.V_SPALTEN)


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
