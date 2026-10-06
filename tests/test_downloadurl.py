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
        self.calls = []

    def tearDown(self):
        VC.ROOT = self.old_root
        VC.ofwhttp.get_text = self.old_get_text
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

    def test_ohne_regel_und_ohne_pruefadresse_nichts(self):
        self.write_toml("[source]\nurl = '" + NPP_OLD_URL + "'\n")
        self.assertIsNone(VC.check("firefox"))
        self.assertFalse(VC.is_checkable("firefox"))
        self.assertFalse(VC.is_checkable("gibtesnicht"))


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


if __name__ == '__main__':
    unittest.main()
