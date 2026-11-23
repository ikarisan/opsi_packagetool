"""
Die Versionssuche: versionsearch.py, "Baustein 3".

Alles ohne Netz: collect() bekommt seinen Abruf als Parameter (fetch), analyse()
arbeitet auf fertigen Dokumenten.

    python -m unittest tests.test_versionsearch
"""

import ast
import contextlib
import inspect
import io
import json
import os
import re
import sys
import unittest
from unittest.mock import patch

from test_downloadurl import _load

VS = _load("versionsearch", "versionsearch.py")
_real_resolve = VS._resolve      # vor setUpModule, das die Vorgabe sperrt
VC = _load("versioncheck", "versioncheck.py")
PROBE_DIR = os.path.join(os.path.dirname(__file__), "..", "bin", "win")

BASE = "https://v.example/download"


def _no_real_dns(host):
    raise AssertionError("echte DNS-Abfrage im Test: " + host)


def setUpModule():
    """Jeder Test, der einen Namen aufloesen laesst, sagt selbst, wohin er zeigt."""
    global _dns_guard
    _dns_guard = patch.object(VS, "_resolve", _no_real_dns)
    _dns_guard.start()


def tearDownModule():
    _dns_guard.stop()


def doc(text, url=BASE, role=None, via=""):
    """Ein Dokument, wie collect() es liefert."""
    return {"url": url, "text": text, "role": role or VS.PAGE, "via": via,
            "bytes": len(text.encode("utf-8")), "note": ""}


class Verified(unittest.TestCase):
    """Die Grundregel: jeder Vorschlag traegt, wenn man ihn so anwendet, wie es die Pruefung tut."""

    def assert_verified(self, documents, candidates):
        by_url = {document["url"]: document for document in documents}
        self.assertTrue(candidates, "kein einziger Vorschlag")
        for candidate in candidates:
            text = by_url[candidate["url"]]["text"]
            result = VC.values_from(text, candidate["json"], candidate["regex"],
                                    candidate["replace"], candidate["xml"], candidate["pick"])
            self.assertEqual(result, candidate["result"], VS.label(candidate))


# ---------------------------------------------------------------------
# Versionen vergleichen
# ---------------------------------------------------------------------

class ClassifyTest(unittest.TestCase):
    def test_numbers_ignore_the_separator(self):
        self.assertEqual(VS.version_numbers("3.72.0"), (3, 72, 0))
        self.assertEqual(VS.version_numbers("3_72_0"), (3, 72, 0))
        self.assertEqual(VS.version_numbers("v3-72-0"), (3, 72, 0))
        self.assertEqual(VS.version_numbers(""), ())
        self.assertEqual(VS.version_numbers(None), ())

    def test_trailing_zeros_do_not_count(self):
        self.assertEqual(VS.classify("3.72.0", "3.72.0.0"), VS.SAME)
        self.assertEqual(VS.classify("11.1.2", "11.1.2.0"), VS.SAME)
        self.assertEqual(VS.classify("156.0", "156.0.0.0"), VS.SAME)

    def test_vendor_names_one_part_less(self):
        # Zabbix: lokal 7.4.14.2400, beim Hersteller 7.4.14
        self.assertEqual(VS.classify("7.4.14", "7.4.14.2400"), VS.SHORT)

    def test_a_branch_is_not_the_version(self):
        # "3.13" steht neben 3.13.17 an dreissig Stellen und waere nur der Zweig
        self.assertEqual(VS.classify("3.13", "3.13.17"), "")

    def test_newer_within_one_major_version(self):
        self.assertEqual(VS.classify("3.72.0", "3.71.1"), VS.NEWER)
        self.assertEqual(VS.classify("3.72.1", "3.72.0"), VS.NEWER)

    def test_newer_is_narrow(self):
        # zwei Hauptversionen weiter: eine fremde Nummer, kein Update
        self.assertEqual(VS.classify("5.0.0", "3.71.1"), "")
        # zu wenige Stellen: "1.2" neben 3.71.1 ist irgendeine Schrift
        self.assertEqual(VS.classify("1.2", "3.71.1"), "")

    def test_older_and_unrelated_do_not_match(self):
        self.assertEqual(VS.classify("3.70.0", "3.71.1"), "")
        self.assertEqual(VS.classify("9.9.9", "3.71.1"), "")

    def test_a_single_number_never_matches(self):
        self.assertEqual(VS.classify("131", "131"), "")
        self.assertEqual(VS.classify("3.72.0", ""), "")

    def test_undotted_counts_only_when_identical(self):
        self.assertEqual(VS.classify("3_72_0", "3.72.0", dotted=False), VS.SAME)
        self.assertEqual(VS.classify("3_73_0", "3.72.0", dotted=False), "")

    def test_example_must_have_two_numbers(self):
        for bad in ("", "131", "abc", None):
            with self.assertRaises(VS.CheckError):
                VS.require_searchable(bad)
        self.assertEqual(VS.require_searchable("  3.72.0 "), "3.72.0")
        with self.assertRaises(VS.CheckError):
            VS.analyse([], "131")


# ---------------------------------------------------------------------
# Adressen
# ---------------------------------------------------------------------

class AddressTest(unittest.TestCase):
    def test_allowed_only_public_http(self):
        allowed = VS._allowed
        self.assertTrue(allowed("https://example.com/x", "example.com"))
        self.assertFalse(allowed("ftp://example.com/x", "example.com"))
        self.assertFalse(allowed("file:///etc/passwd", "example.com"))
        self.assertFalse(allowed("https:///x", "example.com"))

    def test_private_and_loopback_only_for_the_page_itself(self):
        allowed = VS._allowed
        for url in ("http://10.0.0.1/x", "http://192.168.1.5:8080/x", "http://127.0.0.1/x",
                    "http://[::1]/x", "http://localhost/x", "http://app.localhost/x",
                    "http://169.254.169.254/latest/meta-data"):
            self.assertFalse(allowed(url, "example.com"), url)
        self.assertTrue(allowed("http://10.0.0.1/x", "10.0.0.1"))
        self.assertTrue(allowed("http://localhost/x", "localhost"))

    def test_join(self):
        self.assertEqual(VS._join("https://v.example/a/b", "../c.json"),
                         "https://v.example/c.json")
        self.assertEqual(VS._join("https://v.example/a", "/x.json#frag"),
                         "https://v.example/x.json")
        self.assertEqual(VS._join("https://v.example/a", "//cdn.example/x.json"),
                         "https://cdn.example/x.json")
        for nothing in ("#top", "javascript:void(0)", "mailto:a@b.c", "data:text/plain,x",
                        "", None):
            self.assertEqual(VS._join("https://v.example/a", nothing), "", nothing)

    def test_data_urls(self):
        text = ('x = "/data/latest.json"; y = "/api/v2/tags"; z = "/info?version=1"; '
                'a = "/download/"; b = "https://v.example/img/logo.png"; '
                'c = "/static/app.js"; d = "/files/setup.exe"')
        self.assertEqual(VS.data_urls(text, "https://v.example/page"), [
            "https://v.example/data/latest.json",
            "https://v.example/api/v2/tags",
            "https://v.example/info?version=1"])

    def test_data_urls_without_likely_takes_only_data_suffixes(self):
        text = 'x = "/data/latest.json"; y = "/api/v2/tags"; z = "/info?version=1"'
        self.assertEqual(VS.data_urls(text, "https://v.example/page", likely=False),
                         ["https://v.example/data/latest.json"])

    def test_data_urls_api_host_and_dedup(self):
        text = '"https://api.vendor.example/v1/x" "https://api.vendor.example/v1/x" "/a.json"'
        self.assertEqual(VS.data_urls(text, "https://v.example/"), [
            "https://v.example/a.json", "https://api.vendor.example/v1/x"])

    def test_data_urls_ignore_a_plain_download_word(self):
        # Navigation in zwanzig Sprachen darf das Kontingent nicht verbrauchen
        self.assertEqual(VS.data_urls('"/de-de/download/" "/fr-fr/download/"',
                                      "https://v.example/"), [])

    def test_volatile_names(self):
        self.assertTrue(VS.is_volatile("https://x.example/app.3f2a1c9e.js"))
        self.assertFalse(VS.is_volatile("https://x.example/app.js"))
        self.assertFalse(VS.is_volatile("https://x.example/v1.2.3/data.json"))
        self.assertFalse(VS.is_volatile("https://x.example/a.12345678.js"))   # nur Ziffern
        self.assertFalse(VS.is_volatile("https://x.example/a.abcdefab.js"))   # nur Buchstaben


def names(mapping):
    """Ein Aufloeser, der nur kennt, was in mapping steht: Name -> Liste von Adressen."""
    calls = []

    def resolve(host):
        calls.append(host)
        return list(mapping.get(host, []))

    resolve.calls = calls
    return resolve


class NameResolutionTest(unittest.TestCase):
    """Ein Name sagt nichts darueber, wohin er fuehrt: intern.fremd.example kann auf 192.168.0.5 zeigen."""

    def allowed(self, url, mapping, start="example.com"):
        return VS._allowed(url, start, names(mapping))

    def test_name_pointing_to_a_private_address_is_refused(self):
        for address in ("10.0.0.5", "192.168.201.6", "172.16.0.1", "127.0.0.1",
                        "169.254.169.254", "::1", "fd00::1", "fe80::1%eth0", "100.64.0.1"):
            self.assertFalse(self.allowed("https://rebind.example/x.json",
                                          {"rebind.example": [address]}), address)

    def test_one_private_address_among_public_ones_is_enough(self):
        self.assertFalse(self.allowed("https://mixed.example/x",
                                      {"mixed.example": ["93.184.216.34", "10.0.0.5"]}))

    def test_name_pointing_to_public_addresses_is_allowed(self):
        self.assertTrue(self.allowed("https://cdn.example/x",
                                     {"cdn.example": ["93.184.216.34", "2606:2800:220:1::1"]}))

    def test_unresolvable_name_is_not_refused(self):
        # Ein Proxy loest den Namen selbst auf; ohne Proxy scheitert der Abruf ohnehin.
        self.assertTrue(self.allowed("https://only-via-proxy.example/x", {}))

    def test_garbage_from_the_resolver_is_refused(self):
        self.assertFalse(self.allowed("https://odd.example/x", {"odd.example": ["kein-text"]}))

    def test_the_page_itself_and_literal_addresses_are_not_looked_up(self):
        resolve = names({"example.com": ["10.0.0.5"]})
        self.assertTrue(VS._allowed("https://example.com/x", "example.com", resolve))
        for url in ("http://10.0.0.1/x", "http://[::1]/x", "http://localhost/x",
                    "http://app.localhost/x", "https://93.184.216.34/x"):
            VS._allowed(url, "example.com", resolve)
        self.assertEqual(resolve.calls, [])

    def test_a_page_in_a_private_network_may_use_its_own_name(self):
        resolve = names({"intern.firma.example": ["10.0.0.5"]})
        self.assertTrue(VS._allowed("https://intern.firma.example/x", "intern.firma.example",
                                    resolve))

    def test_default_resolver_returns_addresses_as_text(self):
        with patch.object(VS.socket, "getaddrinfo", return_value=[
                (2, 1, 6, "", ("93.184.216.34", 0)), (10, 1, 6, "", ("2606:2800::1", 0, 0, 0)),
                (2, 1, 6, "", ("93.184.216.34", 0))]):
            found = _real_resolve("x.example")
        self.assertEqual(found, ["2606:2800::1", "93.184.216.34"])

    def test_default_resolver_gives_nothing_when_the_lookup_fails(self):
        with patch.object(VS.socket, "getaddrinfo", side_effect=OSError("kein DNS")):
            self.assertEqual(_real_resolve("x.example"), [])
        with patch.object(VS.socket, "getaddrinfo", side_effect=UnicodeError("idna")):
            self.assertEqual(_real_resolve("x.example"), [])

    def test_collect_does_not_fetch_what_a_foreign_name_points_to_in_the_own_network(self):
        page = ('<html><script src="https://rebind.example/evil.js"></script>'
                '<script src="https://cdn.example/lib.js"></script></html>')
        net = FakeNet({BASE: page, "https://cdn.example/lib.js": ""})
        mapping = {"rebind.example": ["192.168.201.6"], "cdn.example": ["93.184.216.34"]}
        with patch.object(VS, "_resolve", names(mapping)):
            documents, _notes = VS.collect(BASE, fetch=net)
        self.assertEqual(net.calls, [BASE, "https://cdn.example/lib.js"])
        self.assertEqual(len(documents), 2)

    def test_collect_asks_once_per_name(self):
        page = ('<html><script src="https://cdn.example/a.js"></script>'
                '<script src="https://cdn.example/b.js"></script></html>')
        net = FakeNet({BASE: page, "https://cdn.example/a.js": "", "https://cdn.example/b.js": ""})
        resolve = names({"cdn.example": ["93.184.216.34"]})
        with patch.object(VS, "_resolve", resolve):
            VS.collect(BASE, fetch=net)
        self.assertEqual(resolve.calls, ["cdn.example"])


# ---------------------------------------------------------------------
# Laufzeit
# ---------------------------------------------------------------------

# Der Ausdruck, bevor ihm (?<!\d) vorangestellt wurde.
_OLD_TOKEN = re.compile(r"\d+(?:\.\d+)+|\d+(?:_\d+)+|\d+(?:-\d+)+")

SLOW_CHILD = r"""
import sys, time
sys.path.insert(0, sys.argv[1])
import versionsearch as vs
digits = "1234567890" * 40000
text = "<html><body>" + digits + "<p>Version   3.72.0 released</p>" + digits + "</body></html>"
document = {"url": "https://v.example/p", "text": text, "role": vs.PAGE, "via": "",
            "bytes": len(text), "note": ""}
started = time.time()
candidates, _notes = vs.analyse([document], "3.72.0")
print(len(candidates), round(time.time() - started, 1))
"""


class RunTimeTest(unittest.TestCase):
    """
    Eine lange Ziffernfolge (eingebettete Daten) darf die Suche nicht lahmlegen.

    Der Token-Ausdruck verbrauchte in "1234567890..." an jeder Stelle die ganze
    Rest-Folge und gab sie wieder ab - quadratisch. Gemessen: 400 000 Zeichen
    brauchten ueber 40 Sekunden.
    """

    def test_token_finds_what_it_found_before(self):
        import random
        rnd = random.Random(2026)
        for _ in range(3000):
            text = "".join(rnd.choice("0123456789..__-- ab") for _ in range(rnd.randint(0, 40)))
            self.assertEqual([m.span() for m in VS._TOKEN.finditer(text)],
                             [m.span() for m in _OLD_TOKEN.finditer(text)], text)

    def test_a_long_run_of_digits_is_not_quadratic(self):
        # In einem eigenen Prozess mit Zeitgrenze: kippt es zurueck, haengt sonst die ganze Suite.
        import subprocess
        try:
            run = subprocess.run([sys.executable, "-I", "-c", SLOW_CHILD, PROBE_DIR],
                                 capture_output=True, text=True, timeout=30)
        except subprocess.TimeoutExpired:
            self.fail("Die Suche braucht auf 800 000 Ziffern ueber 30 Sekunden.")
        self.assertEqual(run.returncode, 0, run.stderr[-300:])
        found, seconds = run.stdout.split()
        self.assertGreaterEqual(int(found), 1)
        self.assertLess(float(seconds), 20)


# ---------------------------------------------------------------------
# Sammeln
# ---------------------------------------------------------------------

class FakeNet:
    """Ein untergeschobenes Netz: Adresse -> Text; was fehlt, ist ein Fehler."""

    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    def __call__(self, url, max_bytes):
        self.calls.append(url)
        if url not in self.pages:
            raise VS.ofwhttp.DownloadError("Unter dieser Adresse gibt es nichts (404). URL: " + url)
        return self.pages[url]


PAGE_WITH_EXTRAS = (
    '<html><head>'
    '<link rel="alternate" type="application/rss+xml" href="/feed.xml">'
    '<link rel="preload" as="fetch" href="/preloaded.json">'
    '<script src="/app.js"></script>'
    '<script src="http://10.0.0.5/evil.js"></script>'
    '</head><body><iframe src="/frame.html"></iframe>'
    '<a href="/other-page.html">nav</a>'
    '<script>fetch("/api/v1/latest")</script></body></html>')


class CollectTest(unittest.TestCase):
    def setUp(self):
        self.net = FakeNet({
            BASE: PAGE_WITH_EXTRAS,
            "https://v.example/feed.xml": "<rss/>",
            "https://v.example/preloaded.json": "{}",
            "https://v.example/frame.html": "<html>frame</html>",
            "https://v.example/api/v1/latest": '{"version": "3.72.0"}',
            "https://v.example/app.js": 'load("/data/version.json")',
            "https://v.example/data/version.json": '{"v": "3.72.0"}',
        })

    def test_what_belongs_to_the_page_is_collected_in_order(self):
        documents, notes = VS.collect(BASE, fetch=self.net)
        self.assertEqual([(d["role"], d["url"]) for d in documents], [
            (VS.PAGE, BASE),
            (VS.FRAME, "https://v.example/frame.html"),
            (VS.DATA, "https://v.example/feed.xml"),
            (VS.DATA, "https://v.example/preloaded.json"),
            (VS.DATA, "https://v.example/api/v1/latest"),
            (VS.SCRIPT, "https://v.example/app.js"),
            (VS.DATA, "https://v.example/data/version.json")])
        self.assertEqual(notes, [])

    def test_data_from_a_script_remembers_where_it_came_from(self):
        documents, _notes = VS.collect(BASE, fetch=self.net)
        last = documents[-1]
        self.assertEqual(last["via"], "https://v.example/app.js")

    def test_plain_links_and_private_hosts_are_not_followed(self):
        VS.collect(BASE, fetch=self.net)
        self.assertNotIn("https://v.example/other-page.html", self.net.calls)
        self.assertFalse([url for url in self.net.calls if "10.0.0.5" in url])

    def test_every_address_is_fetched_once(self):
        VS.collect(BASE, fetch=self.net)
        self.assertEqual(len(self.net.calls), len(set(self.net.calls)))

    def test_a_response_that_is_already_data_loads_nothing_more(self):
        net = FakeNet({BASE: '{"version": "3.72.0", "url": "/a.json"}'})
        documents, _notes = VS.collect(BASE, fetch=net)
        self.assertEqual(len(documents), 1)
        self.assertEqual(net.calls, [BASE])

    def test_xml_response_loads_nothing_more(self):
        net = FakeNet({BASE: '<feed><link href="/a.json"/></feed>'})
        documents, _notes = VS.collect(BASE, fetch=net)
        self.assertEqual(len(documents), 1)

    def test_page_not_readable_is_an_error(self):
        with self.assertRaises(VS.CheckError):
            VS.collect("https://v.example/missing", fetch=FakeNet({}))

    def test_not_an_address_is_an_error(self):
        for bad in ("", "not a url", "/relative/path"):
            with self.assertRaises(VS.CheckError):
                VS.collect(bad, fetch=FakeNet({}))

    def test_failing_secondary_request_is_noted_and_does_not_stop(self):
        del self.net.pages["https://v.example/feed.xml"]
        documents, notes = VS.collect(BASE, fetch=self.net)
        self.assertEqual(len(documents), 6)
        self.assertEqual(len(notes), 1)
        self.assertIn("nicht lesbar", notes[0])

    def test_quota_is_limited_and_reported(self):
        with patch.object(VS, "MAX_REQUESTS", 3):
            documents, notes = VS.collect(BASE, fetch=self.net)
        self.assertEqual(len(documents), 3)
        self.assertEqual(len(self.net.calls), 3)
        self.assertTrue([note for note in notes if "Kontingent" in note])

    def test_time_budget_stops_new_requests(self):
        with patch.object(VS, "MAX_SECONDS", -1):
            documents, notes = VS.collect(BASE, fetch=self.net)
        self.assertEqual(len(documents), 1)
        self.assertTrue([note for note in notes if "Kontingent" in note])

    def test_cancel_stops_collecting(self):
        documents, _notes = VS.collect(BASE, fetch=self.net, cancel=lambda: True)
        self.assertEqual(len(documents), 1)
        self.assertEqual(self.net.calls, [BASE])

    def test_progress_is_reported_for_each_extra_request(self):
        seen = []
        VS.collect(BASE, fetch=self.net, progress=seen.append)
        self.assertEqual(len(seen), len(self.net.calls) - 1)
        self.assertTrue(seen[0].startswith("2/"))

    def test_scripts_are_limited(self):
        scripts = "".join('<script src="/s{0}.js"></script>'.format(n) for n in range(30))
        pages = {BASE: "<html>" + scripts + "</html>"}
        pages.update({"https://v.example/s{0}.js".format(n): "" for n in range(30)})
        net = FakeNet(pages)
        documents, notes = VS.collect(BASE, fetch=net)
        self.assertEqual(len(documents) - 1, VS.MAX_SCRIPTS)
        self.assertTrue([note for note in notes if "nicht mehr geholt" in note])


# ---------------------------------------------------------------------
# Auswerten
# ---------------------------------------------------------------------

DOWNLOAD_PAGE = (
    '<html><head><title>Download Foo 3.72.0</title>'
    '<meta name="description" content="Download Foo Client 3.72.0 for Windows"></head>'
    '<body><a href="Foo_3.72.0_win64.exe">x</a> jquery 3.7.1 '
    '<script type="application/ld+json">{"softwareVersion":"3.72.0"}</script></body></html>')


class AnalyseTextTest(Verified):
    def test_known_version_is_found_and_every_proposal_holds(self):
        documents = [doc(DOWNLOAD_PAGE)]
        found, notes = VS.analyse(documents, "3.72.0")
        self.assertTrue(found)
        self.assertEqual({c["match"] for c in found}, {VS.SAME})
        self.assertEqual({c["result"] for c in found}, {"3.72.0"})
        self.assertEqual(notes, [])
        self.assert_verified(documents, found)

    def test_trailing_zero_in_the_example_does_not_matter(self):
        found, _notes = VS.analyse([doc(DOWNLOAD_PAGE)], "3.72")
        self.assertEqual({c["match"] for c in found}, {VS.SAME})
        found, _notes = VS.analyse([doc(DOWNLOAD_PAGE)], "3.72.0.0")
        self.assertEqual({c["match"] for c in found}, {VS.SAME})

    def test_only_newer_is_reported_as_an_update_hint(self):
        documents = [doc(DOWNLOAD_PAGE)]
        found, notes = VS.analyse(documents, "3.71.1")
        self.assertEqual({c["match"] for c in found}, {VS.NEWER})
        self.assertIn("steht nirgends", notes[0])
        self.assert_verified(documents, found)

    def test_unrelated_numbers_are_not_proposed(self):
        # 3.7.1 (jquery) steht auf der Seite, hat mit 3.72.0 aber nichts zu tun
        found, _notes = VS.analyse([doc(DOWNLOAD_PAGE)], "3.72.0")
        self.assertFalse([c for c in found if c["result"] == "3.7.1"])

    def test_nothing_found_explains_why(self):
        found, notes = VS.analyse([doc("<html><body>nothing here</body></html>")], "3.72.0")
        self.assertEqual(found, [])
        self.assertIn("steht weder", notes[0])

    def test_old_and_new_side_by_side_warns(self):
        text = '<p>Current: Foo 3.72.0</p><p>Legacy build 3.71.1</p>'
        documents = [doc(text)]
        found, notes = VS.analyse(documents, "3.71.1")
        self.assertEqual({c["match"] for c in found}, {VS.SAME, VS.NEWER})
        self.assertIn("UND eine neuere", notes[0])
        self.assertEqual(found[0]["match"], VS.SAME)       # sichere zuerst
        self.assert_verified(documents, found)

    def test_an_expression_that_pins_the_old_line_is_not_offered(self):
        # Beide Zeilen tragen dieselbe Beschriftung: ein Ausdruck, der nur die
        # alte trifft, meldete fuer immer die alte Version. Gelesen wird die neueste.
        text = '<p>Latest release: Foo 3.72.0</p><p>Older release: Foo 3.71.1</p>'
        documents = [doc(text)]
        found, notes = VS.analyse(documents, "3.71.1")
        # Ohne Zweig bleibt nur die neueste ...
        free = [c for c in found if not c["branch"]]
        self.assertEqual({c["match"] for c in free}, {VS.NEWER})
        self.assertEqual({c["result"] for c in free}, {"3.72.0"})
        self.assertTrue([c for c in free if c["pick"] == "highest"])
        # ... und die alte Zeile nur als "hoechste 3.71.x", ausdruecklich beim Zweig.
        self.assertEqual({(c["branch"], c["match"]) for c in found if c["branch"]},
                         {("3.71", VS.SAME)})
        self.assertIn("UND eine neuere", notes[0])
        self.assert_verified(documents, found)

    def test_known_version_next_to_newer_without_a_branch_variant_says_so(self):
        # Bei zwei Zahlen gibt es keine Zweig-Variante: es bleibt bei der neuesten.
        text = '<p>Latest release: Foo 3.72</p><p>Older release: Foo 3.71</p>'
        documents = [doc(text)]
        found, notes = VS.analyse(documents, "3.71")
        self.assertEqual({c["match"] for c in found}, {VS.NEWER})
        self.assertEqual({c["branch"] for c in found}, {""})
        self.assertIn("neben neueren", notes[0])
        self.assert_verified(documents, found)

    def test_scaffolding_is_not_an_anchor(self):
        # Ein Anker aus blossem Geruest traefe morgen irgendeine fette Zahl
        text = "<table><tr><td><strong>11.1.2.0</strong></td></tr></table>"
        found, notes = VS.analyse([doc(text)], "11.1.2.0")
        self.assertEqual(found, [])
        self.assertIn("steht weder", notes[0])

    def test_a_meaningful_attribute_value_is_an_anchor(self):
        text = ('<p>Latest Stable Release: <span class="versionname"><strong>11.1.2.0'
                '</strong></span></p>')
        documents = [doc(text)]
        found, _notes = VS.analyse(documents, "11.1.2.0")
        self.assertTrue(found)
        self.assertTrue(all("versionname" in c["regex"] or "Release" in c["regex"]
                            for c in found), [VS.label(c) for c in found])
        self.assert_verified(documents, found)

    def test_directory_listing_is_read_as_a_list_with_highest(self):
        listing = "<html><body>" + "".join(
            '<a href="{0}/">{0}/</a>\n'.format(v)
            for v in ("7.4.1", "7.4.10", "7.4.14", "7.4.16", "7.4.2")) + "</body></html>"
        documents = [doc(listing)]
        found, _notes = VS.analyse(documents, "7.4.16")
        self.assertTrue(found)
        self.assertTrue([c for c in found if c["pick"] == "highest"
                         and c["match"] == VS.SAME and c["result"] == "7.4.16"])
        self.assert_verified(documents, found)

    def test_listing_with_older_example_finds_the_newest(self):
        listing = "<html><body>" + "".join(
            '<a href="{0}/">{0}/</a>\n'.format(v)
            for v in ("7.4.1", "7.4.10", "7.4.14", "7.4.16", "7.4.2")) + "</body></html>"
        documents = [doc(listing)]
        found, notes = VS.analyse(documents, "7.4.14")
        self.assertTrue([c for c in found if c["pick"] == "highest"
                         and c["match"] == VS.NEWER and c["result"] == "7.4.16"])
        self.assertTrue(notes)
        self.assert_verified(documents, found)

    def test_xhtml_is_text_not_a_xml_path(self):
        text = ('<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><body>'
                '<p>Foo 3.72.0</p></body></html>')
        documents = [doc(text)]
        found, _notes = VS.analyse(documents, "3.72.0")
        self.assertTrue(found)
        self.assertEqual({c["xml"] for c in found}, {""})
        self.assert_verified(documents, found)


class AnalyseDataTest(Verified):
    def test_json_path_to_a_bare_value_needs_no_expression(self):
        documents = [doc('{"version": "3.72.0"}', "https://v.example/a.json", VS.DATA)]
        found, _notes = VS.analyse(documents, "3.72.0")
        self.assertEqual(found[0]["json"], "version")
        self.assertEqual(found[0]["regex"], "")
        self.assertEqual(found[0]["where"], VS.PATH)
        self.assert_verified(documents, found)

    def test_json_value_with_noise_gets_an_expression(self):
        documents = [doc('{"tag_name": "v3.72.0"}', "https://v.example/a.json", VS.DATA)]
        found, _notes = VS.analyse(documents, "3.72.0")
        self.assertEqual(found[0]["json"], "tag_name")
        self.assertTrue(found[0]["regex"])
        self.assert_verified(documents, found)

    def test_underscore_version_is_rebuilt_with_checkreplace(self):
        documents = [doc('{"tag_name": "3_72_0"}', "https://v.example/a.json", VS.DATA)]
        found, _notes = VS.analyse(documents, "3.72.0")
        self.assertEqual(found[0]["json"], "tag_name")
        self.assertEqual(found[0]["regex"], r"(\d+)_(\d+)_(\d+)")
        self.assertEqual(found[0]["replace"], r"\1.\2.\3")
        self.assertEqual(found[0]["result"], "3.72.0")
        self.assert_verified(documents, found)

    def test_version_with_a_plus_build_is_rebuilt(self):
        documents = [doc('[{"release_name": "jdk-21.0.13+9"}]',
                         "https://v.example/a.json", VS.DATA)]
        found, _notes = VS.analyse(documents, "21.0.13.9")
        self.assertEqual(found[0]["json"], "0.release_name")
        self.assertEqual(found[0]["replace"], r"\1.\2")
        self.assertEqual(found[0]["result"], "21.0.13.9")
        self.assert_verified(documents, found)

    def test_list_entries_are_read_by_feature_before_place(self):
        data = {"items": [{"Platform": "Linux", "v": "1.0.0"},
                          {"Platform": "Windows", "v": "2.5.1"}]}
        documents = [doc(json.dumps(data), "https://v.example/a.json", VS.DATA)]
        found, _notes = VS.analyse(documents, "2.5.1")
        self.assertEqual([c["json"] for c in found],
                         ["items[Platform=Windows].v", "items.1.v"])
        self.assertEqual([c["where"] for c in found], [VS.PATH, VS.LIST])
        self.assert_verified(documents, found)

    def test_keys_that_checkjson_cannot_write_are_skipped(self):
        documents = [doc('{"a.b": "3.72.0", "ok": "3.72.0"}',
                         "https://v.example/a.json", VS.DATA)]
        found, _notes = VS.analyse(documents, "3.72.0")
        self.assertEqual([c["json"] for c in found], ["ok"])

    def test_windows_comes_before_other_systems(self):
        data = {"linux": "3.72.0", "mac": "3.72.0", "windows": "3.72.0"}
        documents = [doc(json.dumps(data), "https://v.example/a.json", VS.DATA)]
        found, _notes = VS.analyse(documents, "3.72.0")
        self.assertEqual(found[0]["json"], "windows")
        self.assertEqual(set(c["json"] for c in found), {"windows", "linux", "mac"})

    def test_xml_attribute_on_the_root(self):
        documents = [doc('<update version="3.72.0"/>', "https://v.example/a.xml", VS.DATA)]
        found, _notes = VS.analyse(documents, "3.72.0")
        self.assertEqual(found[0]["xml"], "update@version")
        self.assert_verified(documents, found)

    def test_xml_path_without_the_root(self):
        text = ('<feed xmlns="http://www.w3.org/2005/Atom"><entry><properties>'
                '<Version>3.72.0</Version></properties></entry></feed>')
        documents = [doc(text, "https://v.example/a.xml", VS.DATA)]
        found, _notes = VS.analyse(documents, "3.72.0")
        self.assertEqual(found[0]["xml"], "entry/properties/Version")
        self.assert_verified(documents, found)

    def test_xml_value_with_underscores(self):
        text = "<rss><channel><item><title>Foo 3_72_0 released</title></item></channel></rss>"
        documents = [doc(text, "https://v.example/a.xml", VS.DATA)]
        found, _notes = VS.analyse(documents, "3.72.0")
        self.assertEqual(found[0]["xml"], "channel/item/title")
        self.assertEqual(found[0]["replace"], r"\1.\2.\3")
        self.assert_verified(documents, found)

    def test_a_path_that_holds_suppresses_text_proposals(self):
        documents = [doc('{"version": "3.72.0"}', "https://v.example/a.json", VS.DATA)]
        found, _notes = VS.analyse(documents, "3.72.0")
        self.assertEqual({c["json"] for c in found}, {"version"})


class PositionTest(Verified):
    """Ein Vorschlag an einer festen Listenposition meldet fuer immer denselben Eintrag."""

    def documents(self):
        data = {"items": [{"v": "1.0.0"}] * 5 + [{"v": "2.5.1"}]}
        return [doc(json.dumps(data), "https://v.example/a.json", VS.DATA),
                doc("<p>Latest: Foo 2.6.0</p>", "https://v.example/page")]

    def test_position_is_warned_about_and_ranked_last(self):
        documents = self.documents()
        found, _notes = VS.analyse(documents, "2.5.1")
        positions = [c for c in found if c["where"] == VS.LIST]
        self.assertTrue(positions)
        self.assertEqual(found[-len(positions):], positions)
        for candidate in positions:
            self.assertIn("festen Position", candidate["warning"])
            self.assertIn("(!)", VS.label(candidate))
        # Auch ein "=" an einer Position steht hinter jedem Vorschlag, der nicht daran haengt.
        others = [c for c in found if c["where"] != VS.LIST]
        self.assertTrue([c for c in others if c["match"] == VS.NEWER])
        self.assertEqual(positions[0]["match"], VS.SAME)
        self.assertFalse([c for c in others if c["warning"] and "Position" in c["warning"]])
        self.assert_verified(documents, found)

    def test_the_first_entry_is_not_a_position_warning(self):
        data = {"items": [{"v": "2.5.1"}, {"v": "1.0.0"}]}
        found, _notes = VS.analyse([doc(json.dumps(data), "https://v.example/a.json", VS.DATA)],
                                   "2.5.1")
        self.assertEqual([(c["json"], c["where"], c["warning"]) for c in found],
                         [("items.0.v", VS.PATH, "")])

    def test_volatile_and_position_warnings_add_up(self):
        data = {"items": [{"v": "1.0.0"}, {"v": "1.0.0"}, {"v": "2.5.1"}]}
        found, _notes = VS.analyse(
            [doc(json.dumps(data), "https://v.example/a.3f2a1c9e.json", VS.DATA)], "2.5.1")
        position = next(c for c in found if c["where"] == VS.LIST)
        self.assertIn("neu benannt", position["warning"])
        self.assertIn("festen Position", position["warning"])


BRANCH_PAGE = ('<p>Python 3.13.17</p><p>Python 3.16.0</p><p>Python 3.14.2</p>'
               '<p>Python 3.13.18</p><p>Python 3.15.2</p>')


class BranchTest(Verified):
    """Wer einem Zweig folgt (3.13), will nicht die hoechste Version der ganzen Seite."""

    def test_a_variant_that_stays_in_the_branch_comes_first(self):
        documents = [doc(BRANCH_PAGE)]
        found, _notes = VS.analyse(documents, "3.13.17")
        branch = [c for c in found if c["branch"]]
        free = [c for c in found if not c["branch"] and c["pick"] == "highest"]
        self.assertTrue(branch)
        self.assertTrue(free)
        self.assertEqual({c["result"] for c in branch}, {"3.13.18"})
        self.assertEqual({c["branch"] for c in branch}, {"3.13"})
        self.assertIn("highest", branch[0]["pick"])
        self.assertIn(r"(3\.13(?:\.\d+)+)", branch[0]["regex"])
        self.assertEqual(found.index(branch[0]) + 1, found.index(free[0]))   # vor ihrer Vorlage
        self.assertEqual(free[0]["result"], "3.16.0")
        self.assert_verified(documents, found)

    def test_the_label_names_the_branch(self):
        found, _notes = VS.analyse([doc(BRANCH_PAGE)], "3.13.17")
        branch = next(c for c in found if c["branch"])
        self.assertIn("[Zweig 3.13]", VS.label(branch))

    def test_variants_are_limited_per_document(self):
        found, _notes = VS.analyse([doc(BRANCH_PAGE)], "3.13.17")
        self.assertLessEqual(len([c for c in found if c["branch"]]), VS.MAX_BRANCH_VARIANTS)

    def test_no_variant_with_two_numbers(self):
        # Bei "3.13" waere der "Zweig" die Hauptversion allein.
        found, _notes = VS.analyse([doc(BRANCH_PAGE)], "3.13")
        self.assertEqual({c["branch"] for c in found}, {""})

    def test_no_variant_with_two_numbers_even_when_a_major_version_would_fit(self):
        # Mit der Schwelle 2 wuerde aus "3.13" der "Zweig" 3 - und "highest" ueber
        # die ganze Seite (4.1) bekaeme eine Variante "hoechste 3.x".
        text = "<p>Foo 3.13</p><p>Foo 4.1</p><p>Foo 3.2</p><p>Foo 3.9</p>"
        found, _notes = VS.analyse([doc(text)], "3.13")
        self.assertTrue([c for c in found if c["pick"] == "highest" and c["result"] == "4.1"])
        self.assertEqual({c["branch"] for c in found}, {""})

    def test_no_variant_when_the_rule_already_stays_in_the_branch(self):
        text = "<p>Python 3.13.17</p><p>Python 3.13.18</p><p>Python 3.13.16</p>"
        found, _notes = VS.analyse([doc(text)], "3.13.17")
        self.assertEqual({c["branch"] for c in found}, {""})

    def test_no_variant_that_yields_less_than_the_example(self):
        # Die hoechste 3.13 der Seite ist 3.13.9: weniger als das Beispiel.
        text = "<p>Python 3.13.9</p><p>Python 3.16.0</p><p>Python 3.13.8</p><p>Python 3.13.7</p>"
        found, _notes = VS.analyse([doc(text)], "3.13.17")
        self.assertEqual([c for c in found if c["branch"]], [])

    def test_variants_are_only_made_for_plain_expressions(self):
        documents = [doc('{"a": "Python 3.16.0", "b": "Python 3.13.18"}',
                         "https://v.example/a.json", VS.DATA)]
        found, _notes = VS.analyse(documents, "3.13.17")
        for candidate in found:
            if candidate["branch"]:
                self.assertEqual((candidate["json"], candidate["xml"], candidate["replace"]),
                                 ("", "", ""))

    def test_an_example_that_is_only_a_branch_is_noticed(self):
        text = "".join("<p>Python 3.13.{0}</p>".format(n) for n in range(5)) + "<p>Python 3.14.1</p>"
        found, notes = VS.analyse([doc(text)], "3.13")
        self.assertIn("vermutlich ein Zweig", notes[0])
        self.assertIn("3.13.0", notes[0])
        self.assertIn("3.13.4", notes[0])      # der Vorschlag fuer ein volles Beispiel
        self.assertTrue(found)

    def test_a_full_version_is_not_taken_for_a_branch(self):
        _found, notes = VS.analyse([doc(BRANCH_PAGE)], "3.13.17")
        self.assertFalse([note for note in notes if "Zweig" in note])

    def test_two_versions_extending_the_example_are_not_enough_for_the_note(self):
        text = "<p>Foo 3.13.1</p><p>Foo 3.13.2</p>"
        _found, notes = VS.analyse([doc(text)], "3.13")
        self.assertFalse([note for note in notes if "Zweig" in note])


class IdentitiesTest(unittest.TestCase):
    def test_first_entry_with_a_feature_gets_it(self):
        rows = [{"Platform": "Windows", "Architecture": "x64"},
                {"Platform": "Windows", "Architecture": "x86"},
                {"Platform": "Linux", "Architecture": "x64"}]
        self.assertEqual(VS.identities(rows),
                         ["[Platform=Windows]", "[Architecture=x86]", "[Platform=Linux]"])

    def test_a_feature_everybody_has_says_nothing(self):
        self.assertEqual(VS.identities([{"a": "x"}, {"a": "x"}]), ["", ""])

    def test_case_is_ignored_like_in_checkjson(self):
        self.assertEqual(VS.identities([{"p": "Win"}, {"p": "win"}]), ["", ""])

    def test_ids_and_versions_are_no_feature(self):
        self.assertEqual(VS.identities([{"id": "12345"}, {"id": "67890"}]), ["", ""])
        self.assertEqual(VS.identities([{"v": "1.2.3"}, {"v": "1.2.4"}]), ["", ""])

    def test_short_or_foreign_lists(self):
        self.assertEqual(VS.identities([]), [])
        self.assertEqual(VS.identities([{"a": "x"}]), [""])
        self.assertEqual(VS.identities(["text", 5]), ["", ""])

    def test_feature_and_key_rules(self):
        self.assertTrue(VS._feature("Windows"))
        for bad in ("", " x", "x" * 41, "1.2.3", "12345", "a=b", "a,b", None, 5):
            self.assertFalse(VS._feature(bad), repr(bad))
        self.assertTrue(VS._key_ok("Platform"))
        for bad in ("", " a", "a.b", "a[0]", "a,b", "a=b", 5):
            self.assertFalse(VS._key_ok(bad), repr(bad))


class PartsTest(unittest.TestCase):
    def test_parsed_kinds(self):
        self.assertEqual(VS._parsed('{"a": 1}')[0], "json")
        self.assertEqual(VS._parsed("[1, 2]")[0], "json")
        self.assertEqual(VS._parsed("<feed><entry/></feed>")[0], "xml")
        self.assertEqual(VS._parsed('<?xml version="1.0"?><update version="1.2.3"/>')[0], "xml")
        for text in ("", "plain text 1.2.3", "{broken", "<a><b></a>",
                     "<!DOCTYPE html><html></html>", "  <html><body/></html>",
                     "<table><tr><td>1.2.3</td></tr></table>", "<p>1.2.3</p>"):
            self.assertEqual(VS._parsed(text)[0], "text", repr(text))

    def test_generalise_keeps_names_and_loosens_the_rest(self):
        expression = VS._generalise("Release 2026-11-15 win64 ")
        self.assertTrue(re.fullmatch(expression, "Release 2027-01-02   win64 "))
        self.assertFalse(re.fullmatch(expression, "Release 2027-01-02 win32 "))

    def test_generalise_start_whitespace(self):
        self.assertEqual(VS._generalise("  Foo "), r"Foo\s+")
        self.assertEqual(VS._generalise("  Foo ", keep_start=True), r"\s+Foo\s+")

    def test_token_capture(self):
        self.assertEqual(VS._token_capture("3.72.0"), (VS.CAPTURE, ""))
        self.assertEqual(VS._token_capture("3_72_0"), (r"(\d+)_(\d+)_(\d+)", r"\1.\2.\3"))
        self.assertEqual(VS._token_capture("3-72"), (r"(\d+)\-(\d+)", r"\1.\2"))
        self.assertEqual(VS._token_capture("21.0.13", ("+",)),
                         (r"(\d+(?:\.\d+)+)\+(\d+)", r"\1.\2"))

    def test_tail_finds_the_rest_of_the_version(self):
        self.assertEqual(VS._tail("21.0.13+9 x", 7, (9,)), ["+"])
        self.assertEqual(VS._tail("2.56.0.windows.2", 6, (2,)), [".windows."])
        self.assertIsNone(VS._tail("21.0.13+8", 7, (9,)))
        self.assertIsNone(VS._tail("21.0.13", 7, (9,)))

    def test_hits_split_same_and_newer(self):
        same, newer = VS._hits("Foo 3.72.0 and 3.73.0 and 3.71.1 and 9.9", "3.72.0")
        self.assertEqual([text for text in ("3.72.0",) if same], ["3.72.0"])
        self.assertEqual(len(same), 1)
        self.assertEqual(len(newer), 1)

    def test_platform_order(self):
        self.assertEqual(VS._platform_order("windows_x64"), 0)
        self.assertEqual(VS._platform_order("items.linux.deb"), 2)
        self.assertEqual(VS._platform_order("darwin"), 2)
        self.assertEqual(VS._platform_order("foo.bar"), 1)

    def test_json_leaves_report_path_value_and_depth(self):
        leaves = VS._json_leaves({"a": {"b": "x"}, "c": None, "d": True})
        self.assertEqual([(paths[0][0], value, depth) for paths, value, depth in leaves],
                         [("a.b", "x", 2)])


class RankingTest(Verified):
    def test_volatile_data_address_is_flagged_and_ranked_last(self):
        stable = doc('{"version": "3.72.0"}', "https://v.example/a.json", VS.DATA)
        volatile = doc('{"version": "3.72.0"}', "https://v.example/b.3f2a1c9e.json", VS.DATA)
        found, _notes = VS.analyse([volatile, stable], "3.72.0")
        self.assertEqual([bool(c["warning"]) for c in found], [False, True])
        self.assertIn("(!)", VS.label(found[1]))
        self.assertNotIn("(!)", VS.label(found[0]))

    def test_page_is_never_flagged_as_volatile(self):
        page = doc(DOWNLOAD_PAGE, "https://v.example/3f2a1c9e/page")
        found, _notes = VS.analyse([page], "3.72.0")
        self.assertTrue(found)
        self.assertFalse([c for c in found if c["warning"]])

    def test_version_in_the_address_of_a_data_document_is_skipped(self):
        data = doc('{"version": "3.72.0"}', "https://v.example/3.72.0/data.json", VS.DATA)
        found, _notes = VS.analyse([data], "3.72.0")
        self.assertEqual(found, [])
        self.assertEqual(data["note"], "Version in der Adresse")

    def test_too_big_for_the_daily_check_is_skipped_and_explained(self):
        big = doc('{"version": "3.72.0"}', "https://v.example/big.json", VS.DATA)
        big["bytes"] = VS.ofwhttp.MAX_TEXT_BYTES + 1
        found, notes = VS.analyse([big], "3.72.0")
        self.assertEqual(found, [])
        self.assertTrue([note for note in notes if "gr" in note and "big.json" in note])
        self.assertEqual(big["note"], "zu gross fuer die Pruefung")

    def test_the_daily_check_limit_is_the_one_get_text_uses(self):
        default = inspect.signature(VS.ofwhttp.get_text).parameters["max_bytes"].default
        self.assertEqual(default, VS.ofwhttp.MAX_TEXT_BYTES)
        self.assertEqual(default, 1048576)

    def test_label_is_one_ascii_line(self):
        found, _notes = VS.analyse([doc(DOWNLOAD_PAGE)], "3.72.0")
        for candidate in found:
            text = VS.label(candidate)
            self.assertTrue(text.startswith("= 3.72.0"), text)
            self.assertNotIn("\n", text)
            self.assertTrue(all(ord(char) < 128 for char in text))

    def test_label_names_the_fields(self):
        candidate = {"match": VS.SAME, "result": "3.72.0", "role": VS.DATA, "warning": "",
                     "json": "tag_name", "xml": "", "regex": r"(\d+)", "pick": "highest"}
        self.assertEqual(VS.label(candidate),
                         r"= 3.72.0  Daten  checkJson tag_name, checkRegex (\d+), checkPick highest")

    def test_candidates_are_limited(self):
        many = {"k{0}".format(n): "3.72.0" for n in range(100)}
        documents = [doc(json.dumps(many), "https://v.example/{0}.json".format(n), VS.DATA)
                     for n in range(30)]
        found, _notes = VS.analyse(documents, "3.72.0")
        self.assertLessEqual(len(found), VS.MAX_CANDIDATES)
        self.assertLessEqual(len([c for c in found if c["url"] == documents[0]["url"]]),
                             VS.MAX_PATHS)


# ---------------------------------------------------------------------
# Alles zusammen
# ---------------------------------------------------------------------

class SearchTest(Verified):
    def test_script_bridge_finds_data_loaded_by_the_page(self):
        net = FakeNet({
            BASE: '<html><script src="/app.js"></script><body>loading ...</body></html>',
            "https://v.example/app.js": 'fetch("/data/latest.json").then(show)',
            "https://v.example/data/latest.json": '{"version": "3.72.0"}',
        })
        result = VS.search(BASE, "3.72.0", fetch=net)
        best = result["candidates"][0]
        self.assertEqual((best["json"], best["url"], best["role"], best["via"]),
                         ("version", "https://v.example/data/latest.json", VS.DATA,
                          "https://v.example/app.js"))
        self.assertEqual([d["role"] for d in result["documents"]], [VS.PAGE, VS.SCRIPT, VS.DATA])
        for document in result["documents"]:
            self.assertNotIn("text", document)

    def test_cancel_returns_what_was_collected(self):
        net = FakeNet({BASE: DOWNLOAD_PAGE})
        result = VS.search(BASE, "3.72.0", fetch=net, cancel=lambda: True)
        self.assertTrue(result["candidates"])

    def test_unsearchable_example_fails_before_any_request(self):
        net = FakeNet({BASE: DOWNLOAD_PAGE})
        with self.assertRaises(VS.CheckError):
            VS.search(BASE, "131", fetch=net)
        self.assertEqual(net.calls, [])

    def test_unreadable_page_is_an_error(self):
        with self.assertRaises(VS.CheckError):
            VS.search(BASE, "3.72.0", fetch=FakeNet({}))


class CommandLineTest(unittest.TestCase):
    def run_main(self, argv, result=None, error=None):
        buffer = io.StringIO()

        def fake(*args, **kwargs):
            if error:
                raise VS.CheckError(error)
            return result

        with patch.object(VS, "search", side_effect=fake), contextlib.redirect_stdout(buffer):
            code = VS.main(["versionsearch.py"] + argv)
        return code, buffer.getvalue()

    def test_usage(self):
        code, output = self.run_main([])
        self.assertEqual(code, 2)
        self.assertIn("Aufruf", output)

    def test_prints_proposals(self):
        found, _notes = VS.analyse([doc(DOWNLOAD_PAGE)], "3.72.0")
        result = {"candidates": found, "notes": ["Ein Hinweis"],
                  "documents": [{"url": BASE, "role": VS.PAGE, "bytes": 10, "note": "", "via": ""}]}
        code, output = self.run_main([BASE, "3.72.0"], result=result)
        self.assertEqual(code, 0)
        self.assertIn("= 3.72.0", output)
        self.assertIn("checkUrl " + BASE, output)
        self.assertIn("Hinweis: Ein Hinweis", output)

    def test_no_proposal_is_exit_code_1(self):
        result = {"candidates": [], "notes": [], "documents": []}
        code, _output = self.run_main([BASE, "3.72.0"], result=result)
        self.assertEqual(code, 1)

    def test_error_is_reported(self):
        code, output = self.run_main([BASE, "131"], error="zu kurz")
        self.assertEqual(code, 1)
        self.assertIn("FEHLER: zu kurz", output)


# ---------------------------------------------------------------------
# Regeln des Projekts
# ---------------------------------------------------------------------

class ProjectRulesTest(unittest.TestCase):
    def source(self):
        path = os.path.join(PROBE_DIR, "versionsearch.py")
        with open(path, "rb") as handle:
            return handle.read()

    def test_source_is_ascii(self):
        self.source().decode("ascii")

    def test_only_standard_library_and_project_modules(self):
        tree = ast.parse(self.source().decode("ascii"))
        local = {"ofwhttp", "versioncheck", "probe"}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name.split(".")[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [(node.module or "").split(".")[0]]
            else:
                continue
            for name in names:
                self.assertTrue(name in sys.stdlib_module_names or name in local, name)

    def test_every_function_has_a_docstring(self):
        tree = ast.parse(self.source().decode("ascii"))
        missing = [node.name for node in ast.walk(tree)
                   if isinstance(node, ast.FunctionDef) and not ast.get_docstring(node)
                   and not node.name.startswith("handle_") and node.name != "fetch"]
        # Verschachtelte Hilfen (add, tally, values ...) duerfen kurz sein; Ebene 1 nicht.
        top = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
        self.assertEqual([name for name in missing if name in top], [])


if __name__ == "__main__":
    unittest.main()
