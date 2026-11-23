"""
Die Download-Adresse ermitteln: downloadurl.py, und was Pruefung, Laden,
Spalte URL und der Dialog daraus machen.

    python -m unittest tests.test_downloadurl
"""

import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import patch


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
DL = _load('downloadurl', 'downloadurl.py')
STATUS = _load('panel_status', 'panel_status.py')


class RepoTest(unittest.TestCase):
    """Ein Wegwerf-Repository mit einem Produkt und untergeschobenem Netz."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old_root = VC.ROOT
        VC.ROOT = self.tmp
        os.makedirs(os.path.join(self.tmp, "products", "firefox"))
        self.old_get_text = VC.ofwhttp.get_text
        self.old_fingerprint = DL.fingerprint
        self.calls = []
        self.heads = []
        self.shot = ({}, "")

        def fingerprint(url, cfg=None):
            self.heads.append(url)
            return self.shot
        DL.fingerprint = fingerprint

    def tearDown(self):
        VC.ROOT = self.old_root
        VC.ofwhttp.get_text = self.old_get_text
        DL.fingerprint = self.old_fingerprint
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_toml(self, text):
        path = os.path.join(self.tmp, "products", "firefox", "product.toml")
        with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)

    def answer(self, text):
        def get_text(url, *_a, **_k):
            self.calls.append(url)
            return text
        VC.ofwhttp.get_text = get_text

    def fail(self, message="Es kam keine Verbindung zustande."):
        def raise_error(url, *_a, **_k):
            self.calls.append(url)
            raise VC.ofwhttp.DownloadError(message)
        VC.ofwhttp.get_text = raise_error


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
        source = {"urlRegex": DL.github_regex(NPP_OLD_URL)}
        result = DL.evaluate(NPP_RELEASE, source, "https://api.github.com/x")
        self.assertEqual(result["error"], "")
        self.assertEqual(result["count"], 1)
        self.assertTrue(result["url"].endswith("/v8.9.8.1/npp.8.9.8.1.Installer.x64.msi"))

    def test_vorschlag_laesst_die_architektur_stehen(self):
        # "x64" darf nicht zu einer Zahl werden, sonst traefe der Ausdruck
        # auch die arm64-Datei.
        expression = DL.github_regex(NPP_OLD_URL)
        self.assertIn(r"x64\.msi", expression)
        self.assertNotIn("8.9.8", expression)

    def test_vorschlag_mit_zusammengezogener_tagnummer(self):
        # 7-Zip: Tag "26.03", Datei "7z2603-x64.msi".
        expression = DL.github_regex(
            "https://github.com/ip7z/7zip/releases/download/26.03/7z2603-x64.msi")
        text = '"browser_download_url": "https://github.com/ip7z/7zip/releases/download/26.04/7z2604-x64.msi"'
        result = DL.evaluate(text, {"urlRegex": expression}, "")
        self.assertTrue(result["url"].endswith("7z2604-x64.msi"))

    def test_kein_vorschlag_ohne_github_release(self):
        self.assertEqual(DL.github_regex("https://example.org/a/b/c/d/e.msi"), "")
        self.assertEqual(DL.github_regex(""), "")

    def test_vorschlag_laesst_einzelne_zahlen_stehen(self):
        # "win64" ist keine Version, und vor der Versionsnummer steht kein
        # Punkt: "xca-2.9.0-win64.msi" wird zu xca\-[\d.]+\-win64\.msi.
        expression = DL.github_regex(
            "https://github.com/chris2511/xca/releases/download/RELEASE.2.9.0/"
            "xca-2.9.0-win64.msi")
        self.assertEqual(expression,
                         r'"browser_download_url":\s*"([^"]*/xca\-[\d.]+\-win64\.msi)"')

    def test_vorschlag_ohne_seite_nur_fuer_github(self):
        self.assertEqual(DL.suggest_regex(NPP_OLD_URL),
                         DL.github_regex(NPP_OLD_URL))
        self.assertEqual(DL.suggest_regex(
            "https://www.python.org/ftp/python/3.13.9/python-3.13.9-amd64.exe"), "")

    def test_vorschlag_aus_der_seite(self):
        # Keine GitHub-Adresse: der Dateiname der festen Adresse wird auf
        # der Seite gesucht, mit beliebiger Versionsnummer.
        fixed = "https://www.python.org/ftp/python/3.13.9/python-3.13.9-amd64.exe"
        expression = DL.suggest_regex(fixed, DOWNLOAD_PAGE)
        self.assertTrue(expression.startswith('href="('), expression)
        result = DL.evaluate(
            DOWNLOAD_PAGE, {"urlRegex": expression, "urlPick": "highest"},
            "https://www.python.org/downloads/windows/")
        self.assertEqual(result["count"], 3)
        self.assertTrue(result["url"].endswith("/3.13.15/python-3.13.15-amd64.exe"))

    def test_vorschlag_bei_href_ohne_anfuehrungszeichen(self):
        # Verdichtetes HTML: <a href=//host/pfad/datei.msi class=...>
        page = ("<a href=//download.example.org/tgit/2.19.0.0/Tool-2.19.1.0-64bit.msi "
                "class=btn>64 Bit</a><a href=//download.example.org/tgit/2.19.0.0/"
                "Tool-2.19.1.0-arm64.msi class=btn>ARM</a>")
        expression = DL.suggest_regex(
            "https://download.example.org/tgit/2.17.0.0/Tool-2.17.0.2-64bit.msi", page)
        result = DL.evaluate(page, {"urlRegex": expression},
                                      "https://example.org/download/")
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["url"], "https://download.example.org/tgit/2.19.0.0/"
                                        "Tool-2.19.1.0-64bit.msi")

    def test_vorschlag_nimmt_nicht_den_blossen_namen(self):
        # In der GitHub-Antwort steht der Dateiname auch als "name" - das
        # ist keine Adresse. Getroffen wird die vollstaendige Adresse.
        fixed = "https://example.org/dl/npp.8.9.8.Installer.x64.msi"
        expression = DL.suggest_regex(fixed, NPP_RELEASE)
        result = DL.evaluate(NPP_RELEASE, {"urlRegex": expression}, "")
        self.assertEqual(result["count"], 1)
        self.assertTrue(result["url"].startswith("https://github.com/"))

    def test_kein_vorschlag_wenn_die_seite_die_datei_nicht_nennt(self):
        self.assertEqual(DL.suggest_regex(
            "https://example.org/dl/anderes-1.2.3.msi", DOWNLOAD_PAGE), "")
        # Der GitHub-Vorschlag zaehlt mit Seite nur, wenn er dort trifft.
        self.assertEqual(DL.suggest_regex(NPP_OLD_URL, DOWNLOAD_PAGE), "")

    def test_highest_relativ_und_aufgeloest(self):
        source = {"urlRegex": r'href="([^"]*python-3\.13\.\d+-amd64\.exe)"',
                  "urlPick": "highest"}
        result = DL.evaluate(
            DOWNLOAD_PAGE, source, "https://www.python.org/downloads/windows/")
        self.assertEqual(result["count"], 3)
        self.assertEqual(result["url"], "https://www.python.org/ftp/python/3.13.15/"
                                        "python-3.13.15-amd64.exe")

    def test_first_nimmt_den_ersten(self):
        source = {"urlRegex": r'href="([^"]*python-3\.13\.\d+-amd64\.exe)"'}
        result = DL.evaluate(DOWNLOAD_PAGE, source, "https://www.python.org/")
        self.assertIn("3.13.9", result["url"])

    def test_html_entitaeten(self):
        source = {"urlRegex": r'href="(/get\?file=[^"]+)"'}
        result = DL.evaluate(DOWNLOAD_PAGE, source, "https://example.org/dl/")
        self.assertEqual(result["url"], "https://example.org/get?file=setup.msi&arch=x64")

    def test_kein_treffer_zeigt_die_stelle(self):
        result = DL.evaluate(DOWNLOAD_PAGE, {"urlRegex": r"nirgends(\d+)"},
                                      "https://example.org/")
        self.assertIn("passt auf nichts", result["error"])
        self.assertIn(".exe", result["error"])

    def test_kaputter_ausdruck(self):
        result = DL.evaluate(DOWNLOAD_PAGE, {"urlRegex": "(["}, "")
        self.assertIn("kein gueltiger Ausdruck", result["error"])

    def test_unbekanntes_pick(self):
        result = DL.evaluate(DOWNLOAD_PAGE, {"urlRegex": "(x)", "urlPick": "last"}, "")
        self.assertIn("urlPick", result["error"])

    def test_nur_http(self):
        result = DL.evaluate('src="javascript:alert(1)"',
                                      {"urlRegex": r'src="([^"]+)"'}, "https://example.org/")
        self.assertIn("keine http(s)-Adresse", result["error"])

    def test_leere_seite_heisst_checkurl(self):
        source = {"checkUrl": "https://api.example/latest", "urlRegex": "(x)"}
        self.assertEqual(DL.effective_page(source),
                         ("https://api.example/latest", DL.FROM_CHECK))
        source["urlPage"] = "https://example.org/dl/"
        self.assertEqual(DL.effective_page(source),
                         ("https://example.org/dl/", DL.FROM_PAGE))
        self.assertEqual(DL.effective_page({"urlRegex": "(x)"}), ("", ""))


API = "https://api.github.com/repos/notepad-plus-plus/notepad-plus-plus/releases/latest"


class ResolveTest(RepoTest):
    """resolve(): der eine Ablauf von der Regel zur Adresse."""

    RULE = {"urlRegex": r'"browser_download_url":\s*"([^"]*x64\.msi)"'}

    def test_ohne_seite_und_ohne_pruefadresse(self):
        # Der Fall paint.net: ein Ausdruck, aber nichts, worauf er
        # angewendet werden koennte. Gemeldet wird das, ohne das Netz zu
        # bemuehen - und in Worten, nicht nur in Schluesselnamen.
        self.answer(NPP_RELEASE)
        result = DL.resolve(dict(self.RULE, url=NPP_OLD_URL))
        self.assertEqual(result["error"], DL.NO_PAGE)
        self.assertIn("nicht bekannt, auf welcher Seite", result["error"])
        self.assertEqual(self.calls, [])

    def test_eigene_seite_ohne_pruefadresse(self):
        self.answer(NPP_RELEASE)
        result = DL.resolve(dict(self.RULE, urlPage=API))
        self.assertEqual(result["error"], "")
        self.assertEqual(result["origin"], DL.FROM_PAGE)
        self.assertEqual(self.calls, [API])
        self.assertTrue(result["url"].endswith("npp.8.9.8.1.Installer.x64.msi"))

    def test_antwort_der_pruefung_wird_wiederverwendet(self):
        self.fail()
        result = DL.resolve(dict(self.RULE, checkUrl=API), answer=NPP_RELEASE)
        self.assertEqual(result["error"], "")
        self.assertEqual(result["origin"], DL.FROM_CHECK)
        self.assertEqual(self.calls, [])

    def test_eigene_seite_nutzt_die_antwort_der_pruefung_nicht(self):
        self.answer(NPP_RELEASE)
        source = dict(self.RULE, checkUrl="https://example.org/v.json", urlPage=API)
        result = DL.resolve(source, answer='{"version": "1"}')
        self.assertEqual(self.calls, [API])
        self.assertEqual(result["error"], "")

    def test_seite_mit_version(self):
        self.answer('<a href="tool-7.4.15-x64.msi">x</a>')
        source = {"urlPage": "https://cdn.example/stable/{version}/",
                  "urlRegex": r'href="([^"]*x64\.msi)"',
                  "checkUrl": "https://example.org/v.json"}
        result = DL.resolve(source, version="7.4.15", checked=True)
        self.assertEqual(result["page"], "https://cdn.example/stable/7.4.15/")
        self.assertEqual(result["url"], "https://cdn.example/stable/7.4.15/tool-7.4.15-x64.msi")

    def test_version_fehlt_nach_gescheiterter_pruefung(self):
        # Nicht noch einmal fragen und nicht mit einer alten Version
        # weitermachen - das ergaebe die alte Adresse.
        self.answer("x")
        source = {"urlPage": "https://cdn.example/stable/{version}/", "urlRegex": "(x)",
                  "checkUrl": "https://example.org/v.json"}
        result = DL.resolve(source, version="", checked=True)
        self.assertIn("Versionspruefung ist gescheitert", result["error"])
        self.assertEqual(self.calls, [])

    def test_version_ohne_pruefadresse(self):
        source = {"urlPage": "https://cdn.example/stable/{version}/", "urlRegex": "(x)"}
        result = DL.resolve(source)
        self.assertIn("Pruefadresse (checkUrl)", result["error"])

    def test_version_wird_erfragt(self):
        def get_text(url, *_a, **_k):
            self.calls.append(url)
            return '{"v": "7.4.15"}' if url.endswith("v.json") else 'href="a-x64.msi"'
        VC.ofwhttp.get_text = get_text
        source = {"urlPage": "https://cdn.example/stable/{version}/",
                  "urlRegex": r'href="([^"]*x64\.msi)"',
                  "checkUrl": "https://example.org/v.json", "checkJson": "v"}
        result = DL.resolve(source)
        self.assertEqual(self.calls, ["https://example.org/v.json",
                                      "https://cdn.example/stable/7.4.15/"])
        self.assertEqual(result["version"], "7.4.15")
        self.assertEqual(result["error"], "")

    def test_seite_nicht_lesbar(self):
        self.fail("404")
        result = DL.resolve(dict(self.RULE, urlPage=API))
        self.assertIn("nicht lesbar", result["error"])
        self.assertIsNone(result["text"])

    def test_ohne_ausdruck(self):
        self.assertIn("kein urlRegex", DL.resolve({"urlPage": API})["error"])
        # Die Seite allein laesst sich trotzdem holen - der Dialog zeigt
        # sie, bevor es einen Ausdruck gibt.
        self.answer(NPP_RELEASE)
        self.assertEqual(DL.fetch_page({"urlPage": API})["text"], NPP_RELEASE)

    def test_beschreibung_nennt_die_herkunft(self):
        result = DL.resolve(dict(self.RULE, checkUrl=API), answer=NPP_RELEASE)
        text = "\n".join(DL.describe(result))
        self.assertIn("Antwort der Pruefadresse", text)
        self.assertIn("1 Treffer", text)
        self.assertIn("Adresse  : https://github.com/", text)


class SuggestPageTest(unittest.TestCase):
    """Die Seite zum Vorschlag: bei GitHub die Releases-API des Projekts."""

    def test_github_adresse_ohne_pruefadresse(self):
        self.assertEqual(DL.suggest_page({"url": NPP_OLD_URL}), API)

    def test_nichts_wenn_die_regel_die_api_schon_liest(self):
        self.assertEqual(DL.suggest_page({"url": NPP_OLD_URL, "checkUrl": API}), "")
        self.assertEqual(DL.suggest_page({"url": NPP_OLD_URL, "urlPage": API + "/"}), "")

    def test_andere_pruefadresse(self):
        # Die Pruefung laeuft ueber Chocolatey - dort steht die Adresse
        # der GitHub-Datei nicht.
        source = {"url": NPP_OLD_URL, "checkUrl": "https://community.chocolatey.org/api"}
        self.assertEqual(DL.suggest_page(source), API)

    def test_keine_github_adresse(self):
        self.assertEqual(DL.suggest_page({"url": "https://example.org/a-1.2.msi"}), "")
        self.assertEqual(DL.suggest_page({}), "")
        self.assertEqual(DL.github_release_api("https://github.com/npp/npp"), "")

    def test_einstellungen_der_versionspruefung(self):
        settings = DL.github_check_settings(API)
        self.assertEqual(settings["checkUrl"], API)
        self.assertEqual(settings["checkJson"], "tag_name")
        self.assertTrue(settings["checkRegex"])
        self.assertEqual(DL.github_check_settings("https://example.org/x"), {})
        self.assertFalse(DL.is_github_release_api(
            "https://api.github.com/repos/a/b/releases"))

    def test_regex_mit_katastrophalem_backtracking_wird_abgebrochen(self):
        with patch.object(DL.regexworker, 'TIMEOUT', 0.2):
            result = DL.evaluate('a' * 40 + '!', {'urlRegex': '(a+)+$'})
        self.assertIn('abgebrochen', result['error'])
        self.assertEqual(result['url'], '')

    def test_unicode_treffer_bleiben_erhalten(self):
        """
        Der Treffer kommt unversehrt durch das Rohr des Arbeiters; in der
        Adresse steht der Umlaut danach prozentkodiert - roh nimmt urllib
        ihn nicht an.
        """
        result = DL.evaluate('"/setup-\u00e4.msi"', {'urlRegex': '"([^"]+)"'}, 'https://host.invalid/')
        self.assertEqual(result['chosen'], '/setup-\u00e4.msi')
        self.assertEqual(result['url'], 'https://host.invalid/setup-%C3%A4.msi')

    def test_versionsfuehrender_html_vorschlag_hat_keinen_mehrdeutigen_praefix(self):
        expression = DL.page_regex('https://host.invalid/1.2.msi', 'href="/1.3.msi"')
        self.assertTrue(expression)
        with patch.object(DL.regexworker, 'TIMEOUT', 1):
            self.assertEqual(DL.regexworker.matches(expression,
                'href="' + '1.' * 100000 + 'bad.msi"'), [])


class DownloadCheckTest(RepoTest):
    """check() schreibt die ermittelte Adresse mit - aus derselben Antwort."""

    def setUp(self):
        super().setUp()
        self.write_toml(
            '[source]\n'
            'checkUrl  = "https://api.github.com/repos/npp/npp/releases/latest"\n'
            'checkJson = "tag_name"\n'
            'checkRegex = "v?([0-9.]+)"\n'
            "urlRegex = '" + DL.github_regex(NPP_OLD_URL) + "'\n")
        self.answer(NPP_RELEASE)

    def test_adresse_in_check_json_ohne_zweite_anfrage(self):
        result = VC.check("firefox")
        self.assertEqual(result["version"], "8.9.8.1")
        self.assertIn("8.9.8.1.Installer.x64.msi", result["download_url"])
        self.assertEqual(result["download_error"], "")
        self.assertEqual(len(self.calls), 1)

    def test_fehlschlag_ohne_antwort(self):
        VC.check("firefox")
        self.calls.clear()
        self.fail()
        result = VC.check("firefox")
        self.assertIn("nicht abrufbar", result["download_error"])
        # Die zuletzt ermittelte Adresse bleibt stehen, und die gescheiterte
        # Anfrage wird nicht wiederholt.
        self.assertIn("8.9.8.1", result["download_url"])
        self.assertEqual(len(self.calls), 1)

    def test_regel_ohne_pruefadresse_wird_trotzdem_geprueft(self):
        # Frueher gab check() hier None zurueck: die Regel pruefte nie
        # jemand, und die Spalte URL zeigte dauerhaft "noch nicht ermittelt".
        self.write_toml("[source]\nurlPage = '" + API + "'\n"
                        "urlRegex = '" + DL.github_regex(NPP_OLD_URL) + "'\n")
        self.assertTrue(VC.is_checkable("firefox"))
        self.assertFalse(VC.has_check_url("firefox"))
        result = VC.check("firefox")
        self.assertEqual(result["url"], "")
        self.assertEqual(result["version"], "")
        self.assertEqual(result["error"], "")
        self.assertIn("8.9.8.1.Installer.x64.msi", result["download_url"])
        self.assertEqual(VC.read("firefox")["download_error"], "")

    def test_regel_ohne_seite_meldet_es(self):
        self.write_toml("[source]\nurl = '" + NPP_OLD_URL + "'\n"
                        "urlRegex = '" + DL.github_regex(NPP_OLD_URL) + "'\n")
        result = VC.check("firefox")
        self.assertEqual(result["download_error"], DL.NO_PAGE)
        self.assertEqual(STATUS.download_state(
            VC.read_source("firefox"), VC.read("firefox"), "")[:2], STATUS.D_BROKEN)

    def test_ohne_adresse_regel_und_pruefadresse_nichts(self):
        self.write_toml("[source]\ntype = 'files'\n")
        self.assertIsNone(VC.check("firefox"))
        self.assertFalse(VC.is_checkable("firefox"))
        self.assertFalse(VC.is_checkable("gibtesnicht"))

    def test_feste_adresse_allein_ist_pruefbar(self):
        """Die Datei selbst ist die Auskunft - Kopfprobe statt Fremdquelle."""
        self.write_toml("[source]\nurl = '" + NPP_OLD_URL + "'\n")
        self.assertTrue(VC.is_checkable("firefox"))

    def test_cli_meldet_download_fehler(self):
        with patch.object(VC.ofwhttp, 'load_config', return_value={}), \
                patch('sys.stdout', new_callable=io.StringIO) as output:
            self.write_toml("[source]\nurlRegex = 'missing'\n")
            self.assertEqual(VC.main(['versioncheck.py', 'firefox']), 1)
        self.assertIn('FEHLER', output.getvalue())
        self.assertIn('1 mit Fehler', output.getvalue())


class DialogLogicTest(unittest.TestCase):
    """Was das Fenster "Download-Adresse einrichten" entscheidet - ohne Tk."""

    def setUp(self):
        self.dialog = _load('panel_downloadurl', 'panel_downloadurl.py')

    def test_vorbelegung_bei_github_ohne_pruefadresse(self):
        # paint.net: nur eine feste GitHub-Adresse. Frueher stand dann der
        # Ausdruck im Feld, die Seite aber nicht - und "Seite holen" endete
        # in "weder urlPage noch checkUrl".
        values, suggested = self.dialog.prefill({"url": NPP_OLD_URL})
        self.assertEqual(values["urlPage"], API)
        self.assertEqual(values["urlRegex"], DL.github_regex(NPP_OLD_URL))
        self.assertEqual(values["urlPick"], "first")
        self.assertEqual(suggested, ["urlRegex", "urlPage"])
        self.assertEqual(DL.effective_page(values)[0], API)

    def test_vorbelegung_wenn_die_pruefadresse_die_api_ist(self):
        values, suggested = self.dialog.prefill({"url": NPP_OLD_URL, "checkUrl": API})
        self.assertEqual(values["urlPage"], "")
        self.assertEqual(suggested, ["urlRegex"])

    def test_vorbelegung_laesst_eingetragenes_stehen(self):
        source = {"url": NPP_OLD_URL, "urlRegex": "(meins)", "urlPick": "highest",
                  "checkUrl": "https://example.org/v.json", "urlUnpack": "x64"}
        values, suggested = self.dialog.prefill(source)
        self.assertEqual((values["urlRegex"], values["urlPage"], values["urlPick"],
                          values["urlUnpack"]), ("(meins)", "", "highest", "x64"))
        self.assertEqual(suggested, [])

    def test_vorbelegung_fuellt_die_fehlende_seite(self):
        # Ein gespeicherter Ausdruck ohne jede Seite: die Seite wird
        # vorgeschlagen, der Ausdruck bleibt.
        values, suggested = self.dialog.prefill({"url": NPP_OLD_URL, "urlRegex": "(meins)"})
        self.assertEqual((values["urlRegex"], values["urlPage"]), ("(meins)", API))
        self.assertEqual(suggested, ["urlPage"])

    def test_vorbelegung_ohne_github(self):
        values, suggested = self.dialog.prefill({"url": "https://example.org/a-1.2.msi"})
        self.assertEqual((values["urlRegex"], values["urlPage"]), ("", ""))
        self.assertEqual(suggested, [])

    def test_hinweis_unter_der_seite(self):
        text, missing = self.dialog.page_hint({"urlPage": "", "checkUrl": API})
        self.assertIn(API, text)
        self.assertFalse(missing)
        text, missing = self.dialog.page_hint({"urlPage": ""})
        self.assertTrue(missing)
        self.assertIn("Vorschlag einsetzen", text)
        self.assertEqual(self.dialog.page_hint({"urlPage": API}), ("", False))
        self.assertIn("Herstellerversion", self.dialog.page_hint(
            {"urlPage": "https://cdn.example/{version}/"})[0])

    def test_plan_mit_versionspruefung(self):
        source = {"url": NPP_OLD_URL}
        values = {"urlPage": API, "urlRegex": DL.github_regex(NPP_OLD_URL),
                  "urlPick": "first", "urlUnpack": ""}
        self.assertTrue(self.dialog.can_add_check(source, values))
        writes, problem = self.dialog.plan(source, values, with_check=True)
        self.assertEqual(problem, "")
        written = dict(writes)
        self.assertEqual(written["checkUrl"], API)
        self.assertEqual(written["checkJson"], "tag_name")
        self.assertEqual(written["urlRegex"], values["urlRegex"])
        # Eine Antwort fuer beides - und keine leeren Zeilen in der Datei.
        self.assertNotIn("urlPage", written)
        self.assertNotIn("urlPick", written)
        self.assertNotIn("urlUnpack", written)

    def test_plan_ohne_versionspruefung(self):
        source = {"url": NPP_OLD_URL}
        values = {"urlPage": API, "urlRegex": "(x)", "urlPick": "highest", "urlUnpack": ""}
        writes, problem = self.dialog.plan(source, values, with_check=False)
        self.assertEqual(problem, "")
        self.assertEqual(dict(writes), {"urlPage": API, "urlRegex": "(x)",
                                        "urlPick": "highest"})

    def test_plan_leert_alte_parser(self):
        source = {'checkXml': 'Version', 'checkReplace': r'\1.0'}
        writes, problem = self.dialog.plan(source, {'urlPage': API, 'urlRegex': '(x)'}, True)
        self.assertEqual(problem, '')
        self.assertEqual(dict(writes)['checkXml'], '')
        self.assertEqual(dict(writes)['checkReplace'], '')

    def test_version_platzhalter_braucht_pruefadresse(self):
        values = {'urlPage': 'https://host.invalid/{version}/', 'urlRegex': '(x)'}
        self.assertEqual(self.dialog.plan({}, values)[0], [])
        self.assertIn('checkUrl', self.dialog.plan({}, values)[1])
        self.assertTrue(self.dialog.page_hint(values)[1])
        self.assertEqual(self.dialog.plan({'checkUrl': API}, values)[1], '')

    def test_plan_ueberschreibt_keine_vorhandene_pruefadresse(self):
        source = {"url": NPP_OLD_URL, "checkUrl": "https://example.org/v.json"}
        values = {"urlPage": API, "urlRegex": "(x)", "urlPick": "first", "urlUnpack": ""}
        self.assertFalse(self.dialog.can_add_check(source, values))
        writes, _problem = self.dialog.plan(source, values, with_check=True)
        self.assertNotIn("checkUrl", dict(writes))
        self.assertEqual(dict(writes)["urlPage"], API)

    def test_plan_verweigert_eine_regel_ohne_seite(self):
        writes, problem = self.dialog.plan({"url": NPP_OLD_URL},
                                           {"urlPage": "", "urlRegex": "(x)"})
        self.assertEqual(writes, [])
        self.assertIn("Es fehlt die Seite", problem)

    def test_plan_verweigert_kaputte_ausdruecke(self):
        for key in ("urlRegex", "urlUnpack"):
            values = {"urlPage": API, "urlRegex": "(x)", key: "(["}
            writes, problem = self.dialog.plan({}, values)
            self.assertEqual(writes, [])
            self.assertIn("kein gueltiger Ausdruck", problem)

    def test_plan_leert_vorhandene_schluessel(self):
        # Die Regel abschalten: was in der Datei steht, wird geleert, statt
        # stehen zu bleiben.
        source = {"urlPage": API, "urlRegex": "(x)", "urlPick": "highest"}
        writes, problem = self.dialog.plan(source, {"urlPick": "first"})
        self.assertEqual(problem, "")
        self.assertEqual(dict(writes), {"urlPage": "", "urlRegex": "", "urlPick": ""})

    def test_zeilen_nach_dem_uebernehmen(self):
        lines = self.dialog.check_lines({"url": API, "version": "8.9.8.1", "error": "",
                                         "download_url": "https://a/b.msi",
                                         "download_error": ""})
        self.assertEqual(lines, ["Version beim Hersteller 8.9.8.1",
                                 "Adresse https://a/b.msi"])
        lines = self.dialog.check_lines({"url": "", "version": "", "error": "",
                                         "download_url": "", "download_error": "kaputt"})
        self.assertEqual(lines, ["Adresse nicht ermittelt - kaputt"])
        self.assertEqual(self.dialog.check_lines(None), [])


class DialogWindowCase(unittest.TestCase):
    """Oeffnet das Fenster kopflos fuer das Produkt SOURCE; ohne eigene Tests."""

    SOURCE = {'urlPage': API, 'urlRegex': '"(https://[^" ]+)"'}

    def setUp(self):
        import gc
        gc.collect()
        self.addCleanup(gc.collect)
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk = tk, ttk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('kein Tk verfuegbar')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.dialog = _load('panel_downloadurl', 'panel_downloadurl.py')
        self.states = []
        self.owner = None
        def begin(text):
            if self.owner is not None:
                return None
            self.owner = object()
            self.states.append(True)
            return self.owner
        def finish(owner, text="Bereit."):
            self.assertIs(owner, self.owner)
            self.owner = None
            self.states.append(False)
        self.env = types.SimpleNamespace(
            root=self.root, selected_products=lambda: ['demo'],
            with_note=lambda widget, text: widget,
            begin=begin, finish=finish,
            emit=lambda text: self.emitted.append(text),
            refresh_tree=lambda: self.refreshed.append(True))
        self.emitted, self.refreshed = [], []
        self.source_patch = patch.object(self.dialog.versioncheck, 'read_source',
                                         return_value=dict(self.SOURCE))
        self.source_patch.start()
        self.addCleanup(self.source_patch.stop)
        self.config_patch = patch.object(self.dialog.ofwhttp, 'load_config', return_value={})
        self.config_patch.start()
        self.addCleanup(self.config_patch.stop)
        self.dialog.show_download_url(self.env)
        self.window = next(item for item in self.root.winfo_children() if isinstance(item, tk.Toplevel))

    def widgets(self, parent=None):
        for widget in (parent or self.window).winfo_children():
            yield widget
            yield from self.widgets(widget)

    def button(self, text):
        return next(widget for widget in self.widgets()
                    if isinstance(widget, self.ttk.Button) and widget.cget('text') == text)

    def result(self):
        widget = next(item for item in self.widgets() if isinstance(item, self.tk.Text))
        return widget.get('1.0', 'end')

    def until(self, predicate):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            self.root.update()
            if predicate():
                return
        self.fail('Dialog-Rueckruf wurde nicht abgeschlossen')


class DialogBackgroundTest(DialogWindowCase):

    def test_fetch_is_background_and_duplicate_actions_are_disabled(self):
        gate = threading.Event()
        entered = threading.Event()
        threads = []

        def fetch(*args, **kwargs):
            threads.append(threading.get_ident())
            entered.set()
            gate.wait(5)
            return dict(DL._result(), page=API, text='"https://host.invalid/a.msi"')

        with patch.object(DL, 'fetch_page', side_effect=fetch) as mocked:
            self.button('Seite holen').invoke()
            self.assertTrue(entered.wait(2))
            self.assertNotEqual(threads[0], threading.get_ident())
            self.assertIn('disabled', self.button('Adresse ermitteln').state())
            self.button('Seite holen').invoke()
            self.assertEqual(mocked.call_count, 1)
            gate.set()
            self.until(lambda: 'a.msi' in self.result())

    def test_failed_reload_does_not_probe_old_address(self):
        responses = [dict(DL._result(), page=API, text='"https://host.invalid/old.msi"'),
                     dict(DL._result(), page=API, error='reload failed'),
                     dict(DL._result(), page=API, error='still failed')]
        with patch.object(DL, 'fetch_page', side_effect=responses), \
                patch.object(self.dialog.ofwhttp, 'probe_details') as probe:
            self.button('Seite holen').invoke()
            self.until(lambda: 'old.msi' in self.result())
            self.button('Seite holen').invoke()
            self.until(lambda: 'reload failed' in self.result())
            self.button('Adresse ermitteln').invoke()
            self.until(lambda: 'still failed' in self.result())
            probe.assert_not_called()

    def test_close_while_fetching_ignores_late_result(self):
        gate = threading.Event()
        completed = threading.Event()

        def fetch(*args, **kwargs):
            gate.wait(5)
            completed.set()
            return dict(DL._result(), page=API, text='"https://host.invalid/a.msi"')

        with patch.object(DL, 'fetch_page', side_effect=fetch):
            self.button('Seite holen').invoke()
            self.button('Abbrechen').invoke()
            self.assertFalse(self.window.winfo_exists())
            self.assertTrue(self.states[-1])
            self.assertTrue(self.root.tk.call('after', 'info'))
            gate.set()
            self.assertTrue(completed.wait(2))
            self.until(lambda: not self.states[-1])
            self.assertFalse(self.root.tk.call('after', 'info'))

    def test_page_edit_discards_inflight_response(self):
        gate = threading.Event()

        def fetch(*args, **kwargs):
            gate.wait(5)
            return dict(DL._result(), page=API, text='"https://host.invalid/old.msi"')

        with patch.object(DL, 'fetch_page', side_effect=fetch):
            self.button('Seite holen').invoke()
            page = next(widget for widget in self.widgets() if isinstance(widget, self.ttk.Entry))
            page.delete(0, 'end')
            page.insert(0, 'https://host.invalid/new-page')
            gate.set()
            self.until(lambda: not self.states[-1])
            self.assertNotIn('old.msi', self.result())

    def test_regex_timeout_keeps_tk_responsive(self):
        entries = [widget for widget in self.widgets() if isinstance(widget, self.ttk.Entry)]
        entries[1].delete(0, 'end')
        entries[1].insert(0, '(a+)+$')
        heartbeat = []
        response = dict(DL._result(), page=API, text='a' * 40 + '!')
        with patch.object(DL, 'fetch_page', return_value=response), \
                patch.object(DL.regexworker, 'TIMEOUT', 0.3):
            self.button('Seite holen').invoke()
            self.until(lambda: self.states[-1] and len(self.states) >= 3)
            self.root.after(20, lambda: heartbeat.append('responsive'))
            self.until(lambda: bool(heartbeat))
            self.assertTrue(self.states[-1])
            self.until(lambda: 'abgebrochen' in self.result())


class DialogMessagesTest(DialogWindowCase):
    """Was das Fenster sagt und tut, wo es auf den Wortlaut ankommt."""

    # Der gemeldete Fall: nur eine feste GitHub-Adresse, keine Pruefadresse.
    SOURCE = {'url': NPP_OLD_URL}

    def entries(self):
        return [widget for widget in self.widgets() if isinstance(widget, self.ttk.Entry)
                and not isinstance(widget, self.ttk.Combobox)]

    def test_fehlende_seite_nennt_den_vorschlag(self):
        # Die Seite ist vorbelegt; der Benutzer leert sie und holt. Dann
        # soll dastehen, wo die Dateien stehen und wie die Seite ins Feld
        # kommt - nicht nur, was fehlt.
        self.entries()[0].delete(0, 'end')
        self.button('Seite holen').invoke()
        self.until(lambda: 'nicht bekannt, auf welcher Seite' in self.result())
        self.assertIn(API, self.result())
        self.assertIn('Vorschlag einsetzen', self.result())

    def test_vorschlag_einsetzen_fuellt_seite_und_ausdruck(self):
        for entry in self.entries()[:2]:
            entry.delete(0, 'end')
        response = dict(DL._result(), page=API, text=NPP_RELEASE)
        with patch.object(DL, 'fetch_page', return_value=response):
            self.button('Vorschlag einsetzen').invoke()
            self.until(lambda: '8.9.8.1.Installer.x64.msi' in self.result())
        self.assertEqual(self.entries()[0].get(), API)
        self.assertEqual(self.entries()[1].get(), DL.github_regex(NPP_OLD_URL))

    def test_kein_vorschlag_sagt_warum(self):
        response = dict(DL._result(), page=API, text='{"assets": []}')
        with patch.object(DL, 'fetch_page', return_value=response):
            self.button('Vorschlag einsetzen').invoke()
            self.until(lambda: 'Kein Vorschlag' in self.result())
        self.assertIn(NPP_OLD_URL, self.result())
        self.assertIn('urlPage', self.result())

    def test_probelauf_nach_uebernehmen_auch_bei_geschlossenem_fenster(self):
        # product.toml ist geschrieben, der Probelauf laeuft noch, das
        # Fenster wird geschlossen: Protokoll und Liste bekommen das
        # Ergebnis trotzdem.
        gate = threading.Event()

        def check(product_id, cfg=None):
            gate.wait(5)
            return {'url': API, 'version': '8.9.8.1', 'error': '',
                    'download_url': 'https://host.invalid/a.msi', 'download_error': ''}

        with patch.object(self.dialog.review_mod, 'set_value') as written, \
                patch.object(self.dialog.versioncheck, 'check', side_effect=check):
            self.button('Übernehmen').invoke()
            self.assertTrue(written.called)
            self.window.destroy()
            self.root.update()
            self.assertFalse(self.window.winfo_exists())
            gate.set()
            self.until(lambda: bool(self.refreshed))
        self.assertIn('  Probelauf: Version beim Hersteller 8.9.8.1', self.emitted)
        self.assertIn('  Probelauf: Adresse https://host.invalid/a.msi', self.emitted)

    def test_probelauf_meldet_einen_fehler(self):
        def check(product_id, cfg=None):
            raise VC.CheckError('product.toml ist fehlerhaft')

        with patch.object(self.dialog.review_mod, 'set_value'), \
                patch.object(self.dialog.versioncheck, 'check', side_effect=check):
            self.button('Übernehmen').invoke()
            self.until(lambda: bool(self.refreshed))
        self.assertIn('  Probelauf: product.toml ist fehlerhaft', self.emitted)
        self.assertFalse(self.window.winfo_exists())


# Der gemeldete Fall, gekuerzt: KeePassXC 2.8.0 nennt den Windows-Installer
# "-x64.msi" statt "-Win64.msi", und er steht weit hinten zwischen
# Pruefsummen, Signaturen und Paketen fuer andere Systeme.
KEEPASS_API = "https://api.github.com/repos/keepassxreboot/keepassxc/releases/latest"
KEEPASS_BASE = "https://github.com/keepassxreboot/keepassxc/releases/download/2.8.0/"
KEEPASS_RELEASE = json.dumps({
    "html_url": "https://github.com/keepassxreboot/keepassxc/releases/tag/2.8.0",
    "tag_name": "2.8.0",
    "assets": [{"name": name, "browser_download_url": KEEPASS_BASE + name} for name in (
        "KeePassXC-2.8.0-1-aarch64.AppImage", "KeePassXC-2.8.0-1-aarch64.AppImage.DIGEST",
        "KeePassXC-2.8.0-ARM64.msi", "KeePassXC-2.8.0-ARM64.msi.sig",
        "keepassxc-2.8.0-src.tar.xz", "KeePassXC-2.8.0-x64.msi",
        "KeePassXC-2.8.0-x64.msi.DIGEST", "KeePassXC-2.8.0-x64.zip")],
    "tarball_url": "https://api.github.com/repos/keepassxreboot/keepassxc/tarball/2.8.0",
}, indent=2)
KEEPASS_MSI = KEEPASS_BASE + "KeePassXC-2.8.0-x64.msi"


class CandidateTest(unittest.TestCase):
    """candidates() und regex_for_candidate(): die Liste im Dialog, ohne Tk."""

    def setUp(self):
        self.dialog = _load('panel_downloadurl', 'panel_downloadurl.py')

    def names(self, text, page="", installers=False):
        return [entry["name"] for entry in DL.candidates(text, page)
                if not installers or DL.is_installer(entry["name"])]

    def test_alle_dateien_in_der_reihenfolge_der_seite(self):
        # Tag-Seite und tarball haben keine Endung mit Buchstaben - "2.8.0"
        # ist keine Datei.
        self.assertEqual(self.names(KEEPASS_RELEASE, KEEPASS_API), [
            "KeePassXC-2.8.0-1-aarch64.AppImage", "KeePassXC-2.8.0-1-aarch64.AppImage.DIGEST",
            "KeePassXC-2.8.0-ARM64.msi", "KeePassXC-2.8.0-ARM64.msi.sig",
            "keepassxc-2.8.0-src.tar.xz", "KeePassXC-2.8.0-x64.msi",
            "KeePassXC-2.8.0-x64.msi.DIGEST", "KeePassXC-2.8.0-x64.zip"])

    def test_filter_laesst_nur_installer_und_archive(self):
        self.assertEqual(self.names(KEEPASS_RELEASE, KEEPASS_API, installers=True), [
            "KeePassXC-2.8.0-ARM64.msi", "KeePassXC-2.8.0-x64.msi", "KeePassXC-2.8.0-x64.zip"])

    def test_filter_nur_was_das_framework_verarbeitet(self):
        for name in ("a.msi", "B.EXE", "c.msu", "d.zip"):
            self.assertTrue(DL.is_installer(name), name)
        # .7z kann archive.py (zipfile) nicht auspacken, fuer die anderen
        # gibt es keinen Installer-Typ.
        for name in ("e.7z", "f.msix", "g.appx", "h.cab", "i.msi.sig", "j.exe.DIGEST"):
            self.assertFalse(DL.is_installer(name), name)

    def test_relative_verweise_werden_aufgeloest(self):
        found = DL.candidates(DOWNLOAD_PAGE, "https://www.python.org/downloads/")
        self.assertEqual([entry["url"] for entry in found], [
            "https://www.python.org/ftp/python/3.13.9/python-3.13.9-amd64.exe",
            "https://www.python.org/ftp/python/3.13.15/python-3.13.15-amd64.exe",
            "https://www.python.org/ftp/python/3.13.10/python-3.13.10-amd64.exe"])

    def test_nur_http_adressen(self):
        text = 'href="mailto:a@b.example" href="#top.x" href="ftp://h.invalid/a.msi"'
        self.assertEqual(DL.candidates(text, "https://h.invalid/"), [])

    def test_ausdruck_aus_auswahl_trifft_genau_diese_datei(self):
        expression, problem = DL.regex_for_candidate(KEEPASS_MSI, KEEPASS_RELEASE)
        self.assertEqual(problem, "")
        self.assertEqual(expression, DL.github_regex(KEEPASS_MSI))
        found = DL.evaluate(KEEPASS_RELEASE, {"urlRegex": expression}, KEEPASS_API)
        self.assertEqual((found["count"], found["url"]), (1, KEEPASS_MSI))
        note = "\n".join(self.dialog.candidate_note(KEEPASS_MSI, expression, found))
        self.assertIn("trifft genau KeePassXC-2.8.0-x64.msi", note)
        self.assertNotIn("ACHTUNG", note)

    def test_mehrere_versionen_warnt_wenn_eine_andere_gewaehlt_wird(self):
        page = "https://www.python.org/downloads/"
        wanted = "https://www.python.org/ftp/python/3.13.15/python-3.13.15-amd64.exe"
        expression, _problem = DL.regex_for_candidate(wanted, DOWNLOAD_PAGE)
        first = DL.evaluate(DOWNLOAD_PAGE, {"urlRegex": expression}, page)
        note = "\n".join(self.dialog.candidate_note(wanted, expression, first))
        self.assertIn("ACHTUNG", note)
        self.assertIn("urlPick = highest", note)
        highest = DL.evaluate(DOWNLOAD_PAGE, {"urlRegex": expression, "urlPick": "highest"}, page)
        note = "\n".join(self.dialog.candidate_note(wanted, expression, highest))
        self.assertNotIn("ACHTUNG", note)
        self.assertIn("trifft 3 Dateien", note)

    def test_abfrageteil_hinter_dem_namen_ergibt_keinen_ausdruck(self):
        url = "https://h.invalid/app-1.2.3-setup.exe?h=abc&x=1"
        text = '<a href="' + url.replace("&", "&amp;") + '">x</a>'
        self.assertEqual([entry["url"] for entry in DL.candidates(text)], [url])
        expression, problem = DL.regex_for_candidate(url, text)
        self.assertEqual(expression, "")
        self.assertIn("von Hand", problem)

    def test_name_ohne_versionsnummer_bekommt_einen_hinweis(self):
        url = "https://h.invalid/latest/setup.msi"
        text = '"' + url + '"'
        expression, _problem = DL.regex_for_candidate(url, text)
        found = DL.evaluate(text, {"urlRegex": expression}, "")
        note = "\n".join(self.dialog.candidate_note(url, expression, found))
        self.assertIn("HINWEIS", note)


class DialogCandidateTest(DialogWindowCase):
    """Die Liste "Dateien auf der Seite" im Fenster."""

    SOURCE = {'urlPage': KEEPASS_API}

    def tree(self):
        return next(widget for widget in self.widgets()
                    if isinstance(widget, self.ttk.Treeview))

    def fetch(self):
        response = dict(DL._result(), page=KEEPASS_API, text=KEEPASS_RELEASE)
        with patch.object(DL, 'fetch_page', return_value=response):
            self.button('Seite holen').invoke()
            self.until(lambda: bool(self.tree().get_children()) and not self.states[-1])

    def test_liste_zeigt_installer_und_filter_schaltet_um(self):
        self.fetch()
        tree = self.tree()
        self.assertEqual([tree.item(row, 'text') for row in tree.get_children()], [
            "KeePassXC-2.8.0-ARM64.msi", "KeePassXC-2.8.0-x64.msi", "KeePassXC-2.8.0-x64.zip"])
        toggle = next(widget for widget in self.widgets()
                      if isinstance(widget, self.ttk.Checkbutton)
                      and widget.cget('text') == self.dialog.FILTER_LABEL)
        toggle.invoke()
        self.assertEqual(len(tree.get_children()), 8)

    def test_auswahl_setzt_ausdruck_und_markiert_die_datei(self):
        self.fetch()
        tree = self.tree()
        row = next(row for row in tree.get_children()
                   if tree.item(row, 'text') == "KeePassXC-2.8.0-x64.msi")
        tree.selection_set(row)
        self.button('Ausdruck aus Auswahl').invoke()
        self.until(lambda: 'trifft genau' in self.result())
        regex = next(widget for widget in self.widgets()
                     if isinstance(widget, self.ttk.Entry)
                     and not isinstance(widget, self.ttk.Combobox)
                     and widget.get().startswith('"browser_download_url"'))
        self.assertEqual(regex.get(), DL.github_regex(KEEPASS_MSI))
        self.assertIn(KEEPASS_MSI, self.result())
        self.assertEqual(tree.item(row, 'tags'), ('chosen',))

    def test_ohne_auswahl_sagt_was_zu_tun_ist(self):
        self.fetch()
        self.button('Ausdruck aus Auswahl').invoke()
        self.assertIn('auswählen', self.result())

    def test_neue_seite_leert_die_liste(self):
        self.fetch()
        page = next(widget for widget in self.widgets() if isinstance(widget, self.ttk.Entry))
        page.insert('end', 'x')
        self.assertEqual(self.tree().get_children(), ())


class RegexWorkerTest(unittest.TestCase):
    """regexworker.py: die Auswertung im eigenen Prozess."""

    def test_text_der_sich_nicht_als_utf8_schreiben_laesst(self):
        # Ein einzelnes Surrogat liess den Schreibfaden von subprocess still
        # sterben; der Arbeiter wartete dann bis zur Zeitgrenze, und gemeldet
        # wurde "Ausdruck zu aufwendig".
        text = 'href="a\udc80.exe" href="b\u00e4.exe"'
        self.assertEqual(DL.regexworker.matches(r'href="([^"]*\.exe)"', text),
                         ['a\udc80.exe', 'b\u00e4.exe'])

    def test_reihenfolge_gruppe_und_dubletten(self):
        self.assertEqual(DL.regexworker.matches(r'<(\w)>', '<b><a><b>'), ['b', 'a'])
        self.assertEqual(DL.regexworker.matches(r'<\w>', '<b><a>'), ['<b>', '<a>'])
        self.assertEqual(DL.regexworker.select('X64', ['a-x64.msi', 'a-arm.msi'],
                                               DL.re.IGNORECASE), ['a-x64.msi'])

    def test_ungueltiger_ausdruck_und_zu_langer(self):
        with self.assertRaises(DL.regexworker.RegexError):
            DL.regexworker.matches('([', 'x')
        with self.assertRaises(DL.regexworker.RegexError) as caught:
            DL.regexworker.matches('a' * (DL.regexworker.MAX_PATTERN + 1), 'x')
        self.assertIn('zu lang', str(caught.exception))

    def test_pythonw_ohne_python_daneben(self):
        # Fehlt die python.exe neben pythonw.exe, wird nicht ein Programm
        # gestartet, das es nicht gibt.
        worker = DL.regexworker
        with tempfile.TemporaryDirectory() as folder:
            lonely = os.path.join(folder, 'pythonw.exe')
            with patch.object(worker.sys, 'executable', lonely):
                self.assertEqual(worker._interpreter(), lonely)
                open(os.path.join(folder, 'python.exe'), 'w').close()
                self.assertEqual(worker._interpreter(), os.path.join(folder, 'python.exe'))

    def test_zeitgrenze_ist_grosszuegiger_als_der_prozessstart(self):
        # Die Grenze schliesst den Start des Arbeiters ein. Ist sie zu knapp,
        # scheitert "Von URL laden" unter Last an einem harmlosen Ausdruck.
        self.assertGreaterEqual(DL.regexworker.TIMEOUT, 10)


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

    def test_veraltete_url_bei_aktuellem_lokalem_installer(self):
        source = {'url': 'https://host.invalid/setup-1.0.msi'}
        checked = {'version': '2.0'}
        self.assertEqual(self.state(source, checked, STATUS.V_SAME[0])[:2], STATUS.D_STALE)
        self.assertIn('WARNUNG', STATUS.stale_url_warning(source, checked, STATUS.V_SAME[0], '2.0'))
        source['url'] = 'https://host.invalid/setup-2.0.msi'
        self.assertEqual(self.state(source, checked, STATUS.V_NEWER[0])[:2], STATUS.D_VERSIONED)
        self.assertEqual(STATUS.stale_url_warning(source, checked, STATUS.V_NEWER[0], '1.0'), '')

    def test_mehrere_punktzahlen_in_der_adresse(self):
        # Die erste Punktzahl ist nicht immer die Version: der Zweig davor
        # (Zabbix) oder eine abgeschnittene Nummer (Git) duerfen kein
        # dauerhaftes "veraltet" ergeben.
        zabbix = ('https://cdn.zabbix.com/zabbix/binaries/stable/7.4/7.4.15/'
                  'zabbix_agent2-7.4.15-windows-amd64-openssl.msi')
        git = ('https://github.com/git-for-windows/git/releases/download/'
               'v2.56.0.windows.2/Git-2.56.0.2-64-bit.exe')
        self.assertEqual(STATUS.url_behind(zabbix, '7.4.15'), (False, '7.4.15'))
        self.assertEqual(STATUS.url_behind(git, '2.56.0.2'), (False, '2.56.0.2'))
        self.assertEqual(self.state({'url': zabbix}, {'version': '7.4.15'})[:2],
                         STATUS.D_VERSIONED)
        self.assertEqual(STATUS.stale_url_warning({'url': git}, {'version': '2.56.0.2'},
                                                  '', '2.56.0.2'), '')
        # Ist der Hersteller wirklich weiter, bleibt es bei "veraltet" -
        # und genannt wird die Version, nicht der Zweig.
        state = self.state({'url': zabbix}, {'version': '7.4.16'})
        self.assertEqual(state[:2], STATUS.D_STALE)
        self.assertIn('Versionsnummer 7.4.15', state[2])
        self.assertEqual(STATUS.url_behind(git, '2.57.0.1'), (True, '2.56.0.2'))

    def test_ohne_herstellerversion_nicht_veraltet(self):
        self.assertEqual(STATUS.url_behind(NPP_OLD_URL, ''), (False, '8.9.8'))
        self.assertEqual(STATUS.url_behind(NPP_OLD_URL, None), (False, '8.9.8'))
        self.assertEqual(STATUS.url_behind('https://aka.ms/vc14/vc_redist.x64.exe', '14.5'),
                         (False, ''))
        self.assertEqual(STATUS.url_versions(''), [])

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
                        "urlRegex = '" + DL.github_regex(NPP_OLD_URL) + "'\n")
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


class AddressCleanupTest(unittest.TestCase):
    """_finish_url(): aus dem Treffer wird eine Adresse, die urllib annimmt."""

    def test_leerzeichen_werden_kodiert(self):
        """href="Firefox Setup 1.0.exe" - urllib lehnte die Adresse roh ab."""
        self.assertEqual(
            DL._finish_url('Firefox Setup 1.0.exe', 'https://host.invalid/dir/'),
            'https://host.invalid/dir/Firefox%20Setup%201.0.exe')

    def test_bereits_kodiertes_bleibt(self):
        self.assertEqual(
            DL._finish_url('https://host.invalid/a%20b.msi?x=1&amp;y=2', ''),
            'https://host.invalid/a%20b.msi?x=1&y=2')

    def test_json_schreibweise_fuer_einzelne_zeichen(self):
        """PHP und Go schreiben "&" in JSON als \\u0026."""
        self.assertEqual(
            DL._finish_url('https:\\/\\/host.invalid\\/get?a=1\\u0026b=2', ''),
            'https://host.invalid/get?a=1&b=2')

    def test_gewoehnliche_adressen_bleiben_wie_sie_sind(self):
        for url in ('https://github.com/o/r/releases/download/v1.0/a-1.0.msi',
                    'https://the.earth.li/~sgtatham/putty/latest/w64/putty-64bit-installer.msi',
                    'https://download.mozilla.org/?product=firefox-msi-latest-ssl&os=win64&lang=de',
                    'https://host.invalid:8443/a(1)/b+c.exe#teil'):
            self.assertEqual(DL._finish_url(url, ''), url)


class HighestPickTest(unittest.TestCase):
    """urlPick = "highest": gemessen wird am Dateinamen."""

    def highest(self, *names):
        text = ' '.join('<a href="{0}">x</a>'.format(name) for name in names)
        return DL.evaluate(text, {'urlRegex': 'href="([^"]+)"', 'urlPick': 'highest'},
                           'https://host.invalid/')['url']

    def test_version_ohne_punkte(self):
        """
        "7z2501-x64.exe" und "7z2600-x64.exe" haben keine Punktzahl. Nach
        der ersten Zahl allein waeren beide "7", und gewaehlt wurde still
        der erste Treffer.
        """
        self.assertEqual(self.highest('a/7z2501-x64.exe', 'a/7z2600-x64.exe'),
                         'https://host.invalid/a/7z2600-x64.exe')

    def test_verzeichnis_und_rechner_zaehlen_nicht(self):
        self.assertEqual(
            self.highest('https://10.9.9.9/v9.0/app-1.2.exe',
                         'https://10.0.0.1/v1.0/app-12.3.exe'),
            'https://10.0.0.1/v1.0/app-12.3.exe')

    def test_punktzahl_wie_bisher(self):
        self.assertEqual(
            self.highest('/ftp/python/3.13.9/python-3.13.9-amd64.exe',
                         '/ftp/python/3.13.17/python-3.13.17-amd64.exe',
                         '/ftp/python/3.13.2/python-3.13.2-amd64.exe'),
            'https://host.invalid/ftp/python/3.13.17/python-3.13.17-amd64.exe')

    def test_name_ohne_zahl_nimmt_den_pfad(self):
        self.assertEqual(self.highest('/8.0/latest.exe', '/9.1/latest.exe'),
                         'https://host.invalid/9.1/latest.exe')

    def test_abfrageteil_zaehlt_nicht(self):
        self.assertEqual(self.highest('a/app-1.0.exe?build=99.9', 'a/app-2.0.exe?build=1.0'),
                         'https://host.invalid/a/app-2.0.exe?build=1.0')


class GithubHostTest(unittest.TestCase):
    """Nur github.com selbst - nicht jeder Name, der so endet."""

    def test_fremder_rechner_mit_aehnlichem_namen(self):
        url = 'https://notgithub.com/o/r/releases/download/v1.0/a-1.0.msi'
        self.assertEqual(DL.github_regex(url), '')
        self.assertEqual(DL.github_release_api(url), '')
        self.assertEqual(VC.github_from_url('https://evilgithub.com/o/r'), '')

    def test_github_selbst(self):
        url = 'https://github.com/o/r/releases/download/v1.0/a-1.0.msi'
        self.assertEqual(DL.github_release_api(url),
                         'https://api.github.com/repos/o/r/releases/latest')
        self.assertEqual(VC.github_from_url('https://www.github.com/o/r'), 'o/r')

    def test_suche_mit_unerwarteter_antwort(self):
        with patch.object(VC.ofwhttp, 'get_text', return_value='[]'):
            with self.assertRaises(VC.CheckError):
                VC.github_search('x')


class CurrentCheckTest(unittest.TestCase):
    """
    check.json gehoert zu der Pruefadresse, die gefragt wurde. Steht in
    product.toml eine andere oder keine mehr, zaehlen Version und Fehler
    darin nicht - sonst stand der Fehler einer laengst entfernten
    Pruefadresse dauerhaft in der Liste.
    """

    CHECK = {'url': 'https://alt.invalid/v.json', 'version': '1.2', 'error': '',
             'checked_at': '2026-09-19T12:41:04', 'download_url': 'https://x.invalid/a.msi',
             'download_error': ''}

    def test_gleiche_adresse_gilt(self):
        source = {'checkUrl': ' https://alt.invalid/v.json '}
        self.assertEqual(STATUS.current_check(source, self.CHECK), self.CHECK)

    def test_entfernte_pruefadresse(self):
        result = STATUS.current_check({}, dict(self.CHECK, error='kaputt', version=''))
        self.assertNotIn('error', result)
        self.assertNotIn('version', result)
        self.assertEqual(result['download_url'], 'https://x.invalid/a.msi')

    def test_geaenderte_pruefadresse(self):
        result = STATUS.current_check({'checkUrl': 'https://neu.invalid/'}, self.CHECK)
        self.assertEqual(result.get('version', ''), '')

    def test_alte_datei_ohne_adresse_gilt_weiter(self):
        old = {'version': '1.2', 'error': ''}
        self.assertEqual(STATUS.current_check({'checkUrl': 'https://x.invalid/'}, old), old)

    def test_nur_download_regel_ohne_pruefadresse(self):
        check = {'url': '', 'version': '', 'error': '', 'download_url': 'https://x.invalid/a.msi'}
        self.assertEqual(STATUS.current_check({'urlRegex': 'x'}, check), check)




class AddressTemplateTest(RepoTest):
    """[source] url mit {version}: die Vorlage braucht keine Seite."""

    TOML = ("[source]\n"
            "url = 'https://host.invalid/Editor.msi?version={version}'\n"
            "checkUrl = 'https://host.invalid/info'\n"
            "checkRegex = 'Stand ([0-9.]+)'\n")

    def test_vorlage_ist_eine_regel(self):
        source = {"url": "https://h.invalid/a.msi?version={version}"}
        self.assertTrue(DL.is_template(source))
        self.assertTrue(DL.has_rule(source))

    def test_urlregex_hat_vorrang_vor_der_vorlage(self):
        source = {"url": "https://h.invalid/{version}/", "urlRegex": "(x)"}
        self.assertFalse(DL.is_template(source))
        self.assertTrue(DL.has_rule(source))

    def test_feste_adresse_ist_keine_vorlage(self):
        self.assertFalse(DL.is_template({"url": "https://h.invalid/a.msi"}))
        self.assertFalse(DL.has_rule({"url": "https://h.invalid/a.msi"}))

    def test_version_wird_eingesetzt(self):
        self.write_toml(self.TOML)
        self.answer("Stand 11.1.2.0")
        result = DL.resolve(VC.read_source("firefox"))
        self.assertEqual(result["error"], "")
        self.assertEqual(result["url"], "https://host.invalid/Editor.msi?version=11.1.2.0")
        self.assertEqual(result["version"], "11.1.2.0")
        self.assertEqual(self.calls, ["https://host.invalid/info"])

    def test_ohne_pruefadresse_ein_klarer_fehler(self):
        result = DL.resolve({"url": "https://h.invalid/a.msi?version={version}"})
        self.assertEqual(result["url"], "")
        self.assertIn("checkUrl", result["error"])
        self.assertIn("url enthaelt {version}", result["error"])

    def test_scheitert_die_pruefung_wird_nichts_geladen(self):
        self.write_toml(self.TOML)
        self.fail()
        result = DL.resolve(VC.read_source("firefox"))
        self.assertEqual(result["url"], "")
        self.assertIn("nicht zu ermitteln", result["error"])

    def test_check_schreibt_adresse_und_kopfprobe(self):
        self.write_toml(self.TOML)
        self.answer("Stand 11.1.2.0")
        self.shot = ({"name": "Editor.msi", "size": 4000}, "")
        data = VC.check("firefox")
        self.assertEqual(data["version"], "11.1.2.0")
        self.assertEqual(data["download_url"], "https://host.invalid/Editor.msi?version=11.1.2.0")
        self.assertEqual(data["download_error"], "")
        self.assertEqual(data["download_probe"], {"name": "Editor.msi", "size": 4000})
        self.assertEqual(self.heads, ["https://host.invalid/Editor.msi?version=11.1.2.0"])

    def test_version_ohne_download_ist_ein_fehler(self):
        """Eine gemeldete Version zaehlt nur, wenn es dazu eine Datei gibt."""
        self.write_toml(self.TOML)
        self.answer("Stand 99.0.0.0")
        self.shot = ({}, "Unter dieser Adresse gibt es nichts (404).")
        data = VC.check("firefox")
        self.assertIn("404", data["download_error"])
        self.assertEqual(STATUS.download_state(
            VC.read_source("firefox"), data, "")[:2], STATUS.D_BROKEN)

    def test_scheitert_das_ermitteln_gibt_es_keine_kopfprobe(self):
        self.write_toml(self.TOML)
        self.fail()
        data = VC.check("firefox")
        self.assertTrue(data["download_error"])
        self.assertEqual(self.heads, [])


class HighestTieTest(unittest.TestCase):
    """Bei gleicher Versionszahl gewinnt die Endfassung, nicht die Reihenfolge."""

    def pick(self, names):
        return max(names, key=DL.version_key)

    def test_endfassung_vor_rc_in_beiden_reihenfolgen(self):
        final = "inkscape-1.4.4_2026-05-05-x64.signed.msi"
        release_candidate = "inkscape-1.4.4rc_2026-04-23-x64.signed.msi"
        self.assertEqual(self.pick([final, release_candidate]), final)
        self.assertEqual(self.pick([release_candidate, final]), final)

    def test_hoehere_vorabfassung_schlaegt_alte_endfassung_nicht(self):
        self.assertEqual(self.pick(["app-1.4.4.msi", "app-1.5.0-beta.msi"]),
                         "app-1.5.0-beta.msi")

    def test_vorabfassungen_werden_erkannt(self):
        for name in ("a-1.0rc1.msi", "a-1.0-beta.msi", "a-1.0.alpha2.msi",
                     "inkscape-0.91pre1-x64.msi", "a-2.0-Preview-x64.msi",
                     "a-2.0_nightly.msi"):
            self.assertEqual(DL.version_key(name)[1], 0, name)

    def test_endfassungen_werden_nicht_verwechselt(self):
        for name in ("a-1.0.msi", "prepare-1.0.msi", "devel-1.0.msi",
                     "7z2600-x64.exe", "python-3.13.15-amd64.exe"):
            self.assertEqual(DL.version_key(name)[1], 1, name)

    def test_bisherige_reihenfolge_bleibt(self):
        self.assertEqual(self.pick(["7z2501-x64.exe", "7z2600-x64.exe"]), "7z2600-x64.exe")
        self.assertEqual(self.pick(["p-3.13.9.exe", "p-3.13.17.exe", "p-3.13.2.exe"]),
                         "p-3.13.17.exe")


class FingerprintTest(unittest.TestCase):
    """Die Kopfprobe: ein Fehler nur bei sicherem Befund."""

    def probe(self, **answer):
        with patch.object(DL.ofwhttp, "probe_details", return_value=dict(
                {"url": "https://h.invalid/a.msi", "name": "a.msi",
                 "type": "application/octet-stream", "size": 1234}, **answer)):
            return DL.fingerprint("https://h.invalid/a.msi", cfg={})

    def refused(self, message):
        with patch.object(DL.ofwhttp, "probe_details",
                          side_effect=DL.ofwhttp.DownloadError(message)):
            return DL.fingerprint("https://h.invalid/a.msi", cfg={})

    def test_datei(self):
        self.assertEqual(self.probe(), ({"name": "a.msi", "size": 1234}, ""))

    def test_webseite_statt_datei(self):
        shot, error = self.probe(type="text/html; charset=utf-8")
        self.assertEqual(shot, {})
        self.assertIn("Webseite", error)

    def test_404_ist_ein_befund(self):
        shot, error = self.refused("Unter dieser Adresse gibt es nichts (404).")
        self.assertEqual(shot, {})
        self.assertIn("404", error)

    def test_410_ist_ein_befund(self):
        self.assertIn("410", self.refused("Die Datei wurde entfernt (410).")[1])

    def test_stoerung_ist_kein_befund(self):
        for message in ("Zeitueberschreitung.", "Der Zugriff wurde abgelehnt (HTTP 403).",
                        "Es kam keine Verbindung zustande."):
            self.assertEqual(self.refused(message), ({}, ""), message)


class CheckProbeTest(RepoTest):
    """check() haelt fest, was unter der Adresse liegt - auch bei einer festen Adresse."""

    def test_feste_adresse_ohne_pruefquelle(self):
        self.write_toml("[source]\nurl = 'https://host.invalid/a.msi'\n")
        self.shot = ({"name": "a.msi", "size": 10}, "")
        data = VC.check("firefox")
        self.assertEqual(data["download_probe"], {"name": "a.msi", "size": 10})
        self.assertEqual(data["download_error"], "")
        self.assertEqual(data["url"], "")
        self.assertEqual(self.heads, ["https://host.invalid/a.msi"])

    def test_feste_adresse_404_ist_ein_fehler(self):
        self.write_toml("[source]\nurl = 'https://host.invalid/a.msi'\n")
        self.shot = ({}, "Unter dieser Adresse gibt es nichts (404).")
        data = VC.check("firefox")
        self.assertIn("404", data["download_error"])
        self.assertEqual(STATUS.download_state(
            VC.read_source("firefox"), data, "")[:2], STATUS.D_BROKEN)

    def test_stoerung_loescht_die_letzte_kopfprobe_nicht(self):
        self.write_toml("[source]\nurl = 'https://host.invalid/a.msi'\n")
        self.shot = ({"name": "a.msi", "size": 10}, "")
        VC.check("firefox")
        self.shot = ({}, "")
        data = VC.check("firefox")
        self.assertEqual(data["download_probe"], {"name": "a.msi", "size": 10})
        self.assertEqual(data["download_error"], "")


class SourceLagTest(unittest.TestCase):
    """Hinkt die Pruefquelle der Datei beim Hersteller hinterher?"""

    LOCAL = {"name": "FileZilla_3.71.1_win64-setup.exe", "size": 1000,
             "installer_size": 1000, "version": "3.71.1"}

    def lag(self, probe, version="3.71.1", local=None, **extra):
        check = {"version": version, "error": "", "download_error": "",
                 "download_probe": probe}
        check.update(extra)
        return STATUS.source_lag({}, check, self.LOCAL if local is None else local)

    def test_name_traegt_hoehere_version_als_die_quelle(self):
        text = self.lag({"name": "FileZilla_3.72.0_win64-setup.exe", "size": 2000})
        self.assertIn("3.72.0", text)
        self.assertIn("3.71.1", text)
        self.assertIn("hinkt hinterher", text)

    def test_vierstellige_version_im_namen(self):
        text = self.lag({"name": "EditorV11.x64.11.1.2.0.msi", "size": 5}, version="11.1.1")
        self.assertIn("11.1.2.0", text)

    def test_name_und_quelle_stimmen_ueberein(self):
        self.assertEqual(self.lag({"name": "FileZilla_3.71.1_win64-setup.exe",
                                   "size": 1000}), "")

    def test_name_mit_aelterer_version_ist_kein_befund(self):
        self.assertEqual(self.lag({"name": "app-3.70.0.msi", "size": 5},
                                  local={}), "")

    def test_andere_datei_bei_gleicher_version(self):
        text = self.lag({"name": "FileZilla_3.71.1_win64-setup.exe", "size": 1200})
        self.assertIn("andere Datei", text)
        self.assertIn("hinkt hinterher", text)

    def test_anderer_name_gleiche_groesse(self):
        self.assertIn("andere Datei", self.lag({"name": "Setup.exe", "size": 1000}))

    def test_unbekannte_groesse_zaehlt_nicht(self):
        self.assertEqual(self.lag({"name": "FileZilla_3.71.1_win64-setup.exe",
                                   "size": 0}), "")

    def test_aktuelle_datei_ist_kein_befund(self):
        self.assertEqual(self.lag({"name": "FileZilla_3.71.1_win64-setup.exe",
                                   "size": 1000}), "")

    def test_neuere_herstellerversion_ist_ein_normales_update(self):
        """Das zeigt die Spalte Version schon: kein zweiter Hinweis."""
        self.assertEqual(self.lag({"name": "Setup.exe", "size": 2000}, version="3.72.0"), "")

    def test_ohne_pruefquelle_genuegt_die_andere_datei(self):
        text = self.lag({"name": "putty-64bit-installer.msi", "size": 5}, version="")
        self.assertIn("andere Datei", text)
        self.assertIn("keine Version", text)

    def test_fehler_der_pruefquelle_gilt_als_keine_version(self):
        text = self.lag({"name": "Setup.exe", "size": 5}, version="3.71.1", error="Timeout")
        self.assertIn("keine Version", text)

    def test_von_hand_ausgetauschte_datei_wird_nicht_verglichen(self):
        local = dict(self.LOCAL, installer_size=999)
        self.assertEqual(self.lag({"name": "Setup.exe", "size": 5}, local=local), "")

    def test_ohne_gemerkten_namen_wird_nicht_verglichen(self):
        self.assertEqual(self.lag({"name": "Setup.exe", "size": 5}, local={}), "")

    def test_zip_wird_nicht_verglichen(self):
        self.assertEqual(self.lag({"name": "tool.zip", "size": 5}), "")

    def test_download_fehler_schliesst_den_hinweis_aus(self):
        self.assertEqual(self.lag({"name": "Setup.exe", "size": 5},
                                  download_error="404"), "")

    def test_quelle_meldet_weniger_als_lokal_liegt(self):
        # Gemessen an Python 3.13: die Quelle las 3.13.9, lokal lag 3.13.17.
        # Der Dateiname nennt keine Version: nur der Vergleich mit lokal sieht es.
        text = self.lag({"name": "Setup.exe", "size": 5}, version="3.70.0")
        self.assertIn("meldet nur 3.70.0", text)
        self.assertIn("3.71.1", text)
        self.assertIn("falsche Stelle", text)

    def test_zu_alte_quelle_bei_einem_namen_mit_hoeherer_version(self):
        # Hier greift schon die Pruefung am Dateinamen (Baustein 2).
        text = self.lag({"name": "FileZilla_3.71.1_win64-setup.exe", "size": 1000},
                        version="3.70.0")
        self.assertIn("meldet aber nur 3.70.0", text)

    PYTHON = {"name": "python-3.13.17-amd64.exe", "size": 1000, "installer_size": 1000,
              "version": "3.13.17150.0"}

    def test_zaehlweise_des_installers_ist_kein_befund(self):
        # Die Quelle meldet 3.13.17150, der Dateiname traegt 3.13.17: gleiche Version.
        self.assertEqual(self.lag({"name": "python-3.13.17-amd64.exe", "size": 1000},
                                  version="3.13.17150", local=self.PYTHON), "")

    def test_zu_alte_quelle_beim_python_fall(self):
        text = self.lag({"name": "python-3.13.17-amd64.exe", "size": 1000},
                        version="3.13.9", local=self.PYTHON)
        self.assertIn("3.13.9", text)
        self.assertIn("3.13.17", text)
        self.assertIn("hinkt hinterher", text)

    def test_quelle_meldet_mehr_und_die_adresse_liefert_dieselbe_datei(self):
        # 3.13.18 erschien nur als Quelltext: die Adresse liefert weiter 3.13.17.
        text = self.lag({"name": "python-3.13.17-amd64.exe", "size": 1000},
                        version="3.13.18150", local=self.PYTHON)
        self.assertIn("dieselbe Datei", text)
        self.assertIn("python-3.13.17-amd64.exe", text)
        self.assertIn("noch keinen Installer", text)

    def test_neuere_version_und_neue_datei_ist_ein_normales_update(self):
        self.assertEqual(self.lag({"name": "python-3.13.18-amd64.exe", "size": 1100},
                                  version="3.13.18150", local=self.PYTHON), "")

    def test_gleiche_version_und_gleiche_datei_ist_in_ordnung(self):
        self.assertEqual(self.lag({"name": "python-3.13.17-amd64.exe", "size": 1000},
                                  version="3.13.17150", local=self.PYTHON), "")

    # Eclipse Temurin: der Release 21.0.13.1+2 steht in der MSI als 21.0.13.10002.
    JRE_NAME = "OpenJDK21U-jre_x64_windows_hotspot_21.0.13.1_2.msi"
    JRE = {"name": JRE_NAME, "size": 35024896, "installer_size": 35024896,
           "version": "21.0.13.10002"}

    def test_andere_schreibweise_bei_gleicher_datei_ist_kein_befund(self):
        # Die Regel liest den richtigen Release (der Name nennt 21.0.13.1.2);
        # die MSI schreibt ihn nur anders. "hinkt hinterher" waere falsch.
        self.assertEqual(self.lag({"name": self.JRE_NAME, "size": 35024896},
                                  version="21.0.13.1.2", local=self.JRE), "")

    def test_andere_schreibweise_aendert_nichts_am_python_fall(self):
        # Hier nennt der Name 3.13.17, die Quelle aber 3.13.9: die Regel liest daneben.
        text = self.lag({"name": "python-3.13.17-amd64.exe", "size": 1000},
                        version="3.13.9", local=self.PYTHON)
        self.assertIn("hinkt hinterher", text)

    def test_andere_schreibweise_und_neue_datei_bleibt_ein_befund(self):
        # Die Datei ist eine andere als lokal, und die Quelle meldet "weniger":
        # das Zeichen der Spalte Version zeigt es nicht, also sagt es dieser Text.
        text = self.lag({"name": "OpenJDK21U-jre_x64_windows_hotspot_21.0.12.1_1.msi",
                         "size": 35000000}, version="21.0.12.1.1", local=self.JRE)
        self.assertIn("andere Datei", text)

    def test_ohne_zuordnung_zur_lokalen_datei_kein_befund_zu_alter_quelle(self):
        local = dict(self.PYTHON, installer_size=999)       # von Hand ausgetauscht
        self.assertEqual(self.lag({"name": "Setup.exe", "size": 5},
                                  version="3.13.9", local=local), "")

    def test_ohne_lokale_version_kein_befund_zu_alter_quelle(self):
        local = dict(self.PYTHON, version="")
        self.assertNotIn("meldet nur", self.lag({"name": "Setup.exe", "size": 5},
                                                version="3.13.9", local=local))

    def test_ohne_kopfprobe(self):
        self.assertEqual(STATUS.source_lag({}, {"version": "1"}, self.LOCAL), "")
        self.assertEqual(STATUS.source_lag({}, {"download_probe": "x"}, self.LOCAL), "")


class ReleaseInNameTest(unittest.TestCase):
    """carries_version() und vendor_notation_only(): dieselbe Datei, nur anders geschrieben."""

    JRE_NAME = SourceLagTest.JRE_NAME

    def test_zahlen_hintereinander_im_namen(self):
        self.assertTrue(STATUS.carries_version(self.JRE_NAME, "21.0.13.1.2"))
        self.assertTrue(STATUS.carries_version("Git-2.56.0.2-64-bit.exe", "2.56.0.2"))
        self.assertTrue(STATUS.carries_version("python-3.13.17-amd64.exe", "3.13.17"))

    def test_die_falsche_version_steht_nicht_im_namen(self):
        self.assertFalse(STATUS.carries_version("python-3.13.17-amd64.exe", "3.13.9"))
        self.assertFalse(STATUS.carries_version(self.JRE_NAME, "21.0.13.100000002"))

    def test_reihenfolge_zaehlt(self):
        self.assertFalse(STATUS.carries_version(self.JRE_NAME, "21.0.13.2.1"))

    def test_ein_zweig_oder_zwei_zahlen_beweisen_nichts(self):
        self.assertFalse(STATUS.carries_version("python-3.13.17-amd64.exe", "3.13"))
        self.assertFalse(STATUS.carries_version("Firefox Setup 156.0.msi", "156.0"))

    def test_nichts_ist_kein_treffer(self):
        for name, version in ((None, "1.2.3"), ("a-1.2.3.msi", None), ("", ""), ("a.msi", "")):
            self.assertFalse(STATUS.carries_version(name, version), (name, version))

    LOCAL = {"name": JRE_NAME, "size": 100, "installer_size": 100, "version": "21.0.13.10002"}

    def notation(self, probe, vendor="21.0.13.1.2", local=None, **extra):
        check = {"version": vendor, "error": "", "download_error": "", "download_probe": probe}
        check.update(extra)
        return STATUS.vendor_notation_only(check, self.LOCAL if local is None else local, vendor)

    def test_dieselbe_datei_mit_der_gemeldeten_version_im_namen(self):
        self.assertTrue(self.notation({"name": self.JRE_NAME, "size": 100}))

    def test_unbekannte_groesse_beim_hersteller_genuegt_der_name(self):
        self.assertTrue(self.notation({"name": self.JRE_NAME, "size": 0}))

    def test_andere_groesse_ist_eine_andere_datei(self):
        self.assertFalse(self.notation({"name": self.JRE_NAME, "size": 101}))

    def test_anderer_name_ist_eine_andere_datei(self):
        self.assertFalse(self.notation(
            {"name": "OpenJDK21U-jre_x64_windows_hotspot_21.0.14_7.msi", "size": 100},
            vendor="21.0.14.7"))

    def test_die_regel_liest_daneben(self):
        local = dict(self.LOCAL, name="python-3.13.17-amd64.exe", version="3.13.17150.0")
        self.assertFalse(self.notation({"name": "python-3.13.17-amd64.exe", "size": 100},
                                       vendor="3.13.9", local=local))

    def test_ohne_vendor_ohne_zuordnung_ohne_probe_und_bei_fehlern(self):
        probe = {"name": self.JRE_NAME, "size": 100}
        self.assertFalse(self.notation(probe, vendor=""))
        self.assertFalse(self.notation(probe, local=dict(self.LOCAL, installer_size=99)))
        self.assertFalse(self.notation(probe, local={}))
        self.assertFalse(self.notation({}))
        self.assertFalse(self.notation(probe, download_error="404"))

    def test_archive_werden_nicht_verglichen(self):
        self.assertFalse(self.notation({"name": "jre-21.0.13.1.2.zip", "size": 100},
                                       local=dict(self.LOCAL, name="jre-21.0.13.1.2.zip")))


class LagColumnTest(unittest.TestCase):
    """Das Zeichen in der Spalte URL, wenn die Pruefquelle hinkt."""

    LAG = "Die Quelle hinkt hinterher."

    def state(self, source, check=None, lag=""):
        return STATUS.download_state(source, check or {}, "", True, lag=lag)

    def test_feste_adresse_ohne_version_zeigt_den_hinweis(self):
        result = self.state({"url": "https://h.invalid/latest/a.msi"}, lag=self.LAG)
        self.assertEqual(result[:2], STATUS.D_LAG)
        self.assertIn(self.LAG, result[2])

    def test_ermittelte_adresse_zeigt_den_hinweis(self):
        result = self.state({"urlRegex": "(x)"}, lag=self.LAG)
        self.assertEqual(result[:2], STATUS.D_LAG)

    def test_ohne_hinweis_bleibt_es_beim_haken(self):
        self.assertEqual(self.state({"url": "https://h.invalid/latest/a.msi"})[:2],
                         STATUS.D_FIXED)
        self.assertEqual(self.state({"urlRegex": "(x)"})[:2], STATUS.D_RESOLVED)

    def test_ein_fehler_geht_vor(self):
        check = {"download_error": "gescheitert", "download_url": ""}
        self.assertEqual(self.state({"urlRegex": "(x)"}, check, self.LAG)[:2],
                         STATUS.D_BROKEN)

    def test_feste_adresse_mit_version_behaelt_ihr_zeichen(self):
        result = self.state({"url": "https://h.invalid/1.2.3/a.msi"},
                            {"version": "1.2.3"}, lag=self.LAG)
        self.assertEqual(result[:2], STATUS.D_VERSIONED)

    def test_zeichen_ist_holbar_und_sortiert_nach_den_fehlern(self):
        self.assertIn(STATUS.D_LAG[0], STATUS.D_LOADABLE)
        order = STATUS.D_ORDER
        self.assertLess(order[STATUS.D_BROKEN[0]], order[STATUS.D_LAG[0]])
        self.assertLess(order[STATUS.D_LAG[0]], order[STATUS.D_RESOLVED[0]])
        self.assertLess(order[STATUS.D_LAG[0]], order[STATUS.D_FIXED[0]])


if __name__ == '__main__':
    unittest.main()
