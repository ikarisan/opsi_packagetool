"""
Tests fuer den Dateinamen, den ein Server beim Ausliefern nennt.

Im Repository heisst eine Installerdatei ueber alle Versionen gleich -
darauf beruht die Werkzeugkette. Beim Hersteller heisst sie anders, und
dort steckt meist die Version drin. Gibt die Datei selbst keine
brauchbare Versionsangabe her, ist dieser Name der einzige Anhaltspunkt,
der noch bleibt. Er wird deshalb beim Laden festgehalten.

Anlass fuer die Pruefung war ein stiller Fehlgriff: Mozilla leitet auf
"Firefox%20Setup%20156.0.msi" weiter. Unaufgeloest steht vor der 156.0
die 20 aus dem %20 - der Name sah brauchbar aus, lieferte aber nichts.
"""

import contextlib
import email.message
import http.server
import importlib.util
import io
import os
import tempfile
import threading
import unittest
from unittest.mock import patch


MODULE_PATH = os.path.join(os.path.dirname(__file__), '..', 'bin', 'win',
                           'ofwhttp.py')
SPEC = importlib.util.spec_from_file_location('ofwhttp', MODULE_PATH)
HTTP = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(HTTP)


# Die Kennung einer MSI-Datei (OLE-Verbunddokument). download() prueft die
# ersten Bytes - eine Nutzlast wie b'new' ginge nicht mehr als MSI durch.
MSI = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'


class ConfigLocationTest(unittest.TestCase):
    def test_neue_und_alte_datei_sowie_konflikt(self):
        with tempfile.TemporaryDirectory() as root:
            new = os.path.join(root, 'conf', 'config.toml')
            old = os.path.join(root, 'bin', 'win', 'config.toml')
            os.makedirs(os.path.dirname(new))
            os.makedirs(os.path.dirname(old))
            with patch.object(HTTP, 'CONFIG_PATH', new), \
                    patch.object(HTTP, 'LEGACY_CONFIG_PATH', old, create=True):
                with open(old, 'w', encoding='utf-8') as handle:
                    handle.write('[server]\nhost = "alt"\n')
                self.assertEqual(HTTP.load_config()['server']['host'], 'alt')
                with open(new, 'w', encoding='utf-8') as handle:
                    handle.write('[server]\nhost = "neu"\n')
                with self.assertRaisesRegex(HTTP.DownloadError, r'config\.toml'):
                    HTTP.load_config()
                os.remove(old)
                self.assertEqual(HTTP.load_config()['server']['host'], 'neu')


class Response:
    """Das Wenige, was delivered_name() von einer Antwort braucht."""

    def __init__(self, url, disposition=''):
        self._url = url
        self.headers = {'Content-Disposition': disposition}

    def geturl(self):
        return self._url


class DeliveredNameTest(unittest.TestCase):

    def names(self, url, disposition=''):
        return HTTP.delivered_name(Response(url, disposition))

    def test_aus_der_zieladresse(self):
        self.assertEqual(
            self.names('https://dl.beispiel.invalid/x/python-3.14.7-amd64.exe'),
            'python-3.14.7-amd64.exe')

    def test_prozentkodierung_wird_aufgeloest(self):
        self.assertEqual(
            self.names('https://dl.beispiel.invalid/Firefox%20Setup%20156.0.msi'),
            'Firefox Setup 156.0.msi')

    def test_kodierter_schraegstrich_bleibt_draussen(self):
        """
        Erst aufloesen, dann den Dateinamen nehmen - andersherum wuerde
        aus "%2F" hinterher wieder ein Verzeichnistrenner.
        """
        self.assertEqual(
            self.names('https://beispiel.invalid/a%2Fsetup.exe'), 'setup.exe')

    def test_content_disposition_geht_vor(self):
        """
        Die Adresse hinter einer Weiterleitung sagt oft nichts - der Kopf
        dagegen nennt den Namen, unter dem gespeichert werden soll.
        """
        self.assertEqual(
            self.names('https://api.beispiel.invalid/v3/installer/latest/21',
                       'attachment; filename="OpenJDK21U-jre_21.0.12.1_1.msi"'),
            'OpenJDK21U-jre_21.0.12.1_1.msi')

    def test_content_disposition_mit_zeichensatz(self):
        """Die Form nach RFC 5987, mit Sternchen und Zeichensatz."""
        self.assertEqual(
            self.names('https://beispiel.invalid/laden',
                       "attachment; filename*=UTF-8''VSCodeSetup-x64-1.138.0.exe"),
            'VSCodeSetup-x64-1.138.0.exe')

    def test_zeichensatz_form_wird_aus_der_prozentkodierung_geloest(self):
        """
        filename*= ist prozentkodiert (RFC 5987). Unaufgeloest stuende vor
        der 156.0 wieder die 20 aus dem %20 - derselbe Fehlgriff wie bei
        der Zieladresse, nur im Kopf.
        """
        self.assertEqual(
            self.names('https://beispiel.invalid/laden',
                       "attachment; filename*=UTF-8''Firefox%20Setup%20156.0.msi"),
            'Firefox Setup 156.0.msi')

    def test_zeichensatz_klein_geschrieben_und_mit_sprache(self):
        self.assertEqual(
            self.names('https://beispiel.invalid/laden',
                       "attachment; filename*=utf-8''setup-1.2.exe"),
            'setup-1.2.exe')
        self.assertEqual(
            self.names('https://beispiel.invalid/laden',
                       "attachment; filename*=UTF-8'de'gr%C3%BCn-2.0.msi"),
            'gr\u00fcn-2.0.msi')
        self.assertEqual(
            self.names('https://beispiel.invalid/laden',
                       "attachment; filename*=ISO-8859-1''gr%FCn.exe"),
            'gr\u00fcn.exe')

    def test_beide_formen_zugleich_die_mit_zeichensatz_gilt(self):
        """RFC 6266: nennt ein Server beide, geht filename* vor."""
        self.assertEqual(
            self.names('https://beispiel.invalid/laden',
                       'attachment; filename="setup.msi"; '
                       "filename*=UTF-8''setup%2D3.1.msi"),
            'setup-3.1.msi')

    def test_weitere_angaben_dahinter(self):
        self.assertEqual(
            self.names('https://beispiel.invalid/laden',
                       'attachment; filename=setup.exe; size=4096'),
            'setup.exe')

    def test_ein_pfad_im_kopf_zaehlt_nur_als_name(self):
        """
        Ein Server, der "../../etc/passwd" nennt, darf nicht aus dem
        Produktverzeichnis herausfuehren. Der Name wird nur gemerkt,
        nicht zum Speichern benutzt - aber schon das Merken soll nichts
        anderes sein als ein Dateiname.
        """
        self.assertEqual(
            self.names('https://beispiel.invalid/laden',
                       'attachment; filename="../../etc/passwd"'),
            'passwd')

    def test_ohne_alles(self):
        """
        Eine Adresse ohne Pfad und ohne Kopf nennt keinen Namen. Leer ist
        die richtige Antwort - geraten wird nichts.
        """
        self.assertEqual(self.names('https://download.beispiel.invalid/'), '')


class TextResponse:
    """Eine Antwort fuer get_text(): Rumpf und Kopfzeilen."""

    def __init__(self, body, headers):
        import email.message
        self.body = body
        self.headers = email.message.Message()
        for name, value in headers.items():
            self.headers[name] = value

    def read(self, size=-1):
        return self.body if size < 0 else self.body[:size]

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


class GetTextTest(unittest.TestCase):
    """
    Gemessen an python.org/downloads/windows/: der Server schickt gzip, auch
    wenn die Anfrage das nicht anbietet. Unausgepackt fand urlRegex darin
    nichts - die Seite sah aus wie Datenmuell.
    """

    def answer(self, body, headers):
        class Opener:
            addheaders = []

            def open(self, *_a, **_k):
                return TextResponse(body, headers)
        self.old = HTTP.build_opener
        HTTP.build_opener = lambda cfg=None: (Opener(), HTTP.Proxy([], "", "keine"))
        self.addCleanup(lambda: setattr(HTTP, 'build_opener', self.old))

    def test_gzip_wird_ausgepackt(self):
        import gzip
        page = '<a href="/ftp/python/3.13.15/python-3.13.15-amd64.exe">x</a>'
        self.answer(gzip.compress(page.encode('utf-8')),
                    {'Content-Encoding': 'gzip',
                     'Content-Type': 'text/html; charset=utf-8'})
        self.assertEqual(HTTP.get_text('https://example.invalid/', cfg={}), page)

    def test_ungepackt_bleibt_es(self):
        self.answer(b'{"v": "1.2"}', {'Content-Type': 'application/json'})
        self.assertEqual(HTTP.get_text('https://example.invalid/', cfg={}), '{"v": "1.2"}')

    def test_unbekannter_zeichensatz_ist_kein_absturz(self):
        """
        Ein Zeichensatz, den Python nicht kennt, warf LookupError - an
        get_text() vorbei, das nur DownloadError verspricht.
        """
        self.answer(b'{"v": "1.2"}',
                    {'Content-Type': 'application/json; charset=utf8mb4'})
        self.assertEqual(HTTP.get_text('https://example.invalid/', cfg={}),
                         '{"v": "1.2"}')

    def test_kaputtes_gzip_ist_ein_inhaltsfehler(self):
        self.answer(b'kein gzip', {'Content-Encoding': 'gzip'})
        with self.assertRaises(HTTP.ContentError):
            HTTP.get_text('https://example.invalid/', cfg={})

    def test_github_token_is_added_for_api_host_only(self):
        seen = {}

        class Opener:
            addheaders = []

            def open(self, request, *_a, **_k):
                seen['request'] = request
                return TextResponse(b'{"ok": true}', {'Content-Type': 'application/json'})

        old = HTTP.build_opener
        HTTP.build_opener = lambda cfg=None: (Opener(), HTTP.Proxy([], '', 'keine'))
        self.addCleanup(lambda: setattr(HTTP, 'build_opener', old))

        HTTP.get_text('https://api.github.com/repos/ip7z/7zip/releases/latest',
                      cfg={'github': {'token': 'abc123'}})
        headers = {name.lower(): value for name, value in seen['request'].header_items()}
        self.assertEqual(headers.get('authorization'), 'Bearer abc123')
        self.assertEqual(headers.get('x-github-api-version'), '2022-11-28')

        HTTP.get_text('https://example.invalid/data.json',
                      cfg={'github': {'token': 'abc123'}})
        headers = {name.lower(): value for name, value in seen['request'].header_items()}
        self.assertNotIn('authorization', headers)

    def test_github_token_can_come_from_environment(self):
        seen = {}

        class Opener:
            addheaders = []

            def open(self, request, *_a, **_k):
                seen['request'] = request
                return TextResponse(b'{"ok": true}', {'Content-Type': 'application/json'})

        old = HTTP.build_opener
        HTTP.build_opener = lambda cfg=None: (Opener(), HTTP.Proxy([], '', 'keine'))
        self.addCleanup(lambda: setattr(HTTP, 'build_opener', old))

        with patch.dict(os.environ, {'GITHUB_TOKEN': 'from-env'}, clear=False):
            HTTP.get_text('https://api.github.com/repos/ip7z/7zip/releases/latest', cfg={})
        headers = {name.lower(): value for name, value in seen['request'].header_items()}
        self.assertEqual(headers.get('authorization'), 'Bearer from-env')


class RateLimitTest(unittest.TestCase):

    URL = 'https://api.github.com/repos/ip7z/7zip/releases/latest'

    def error(self, code=403, headers=None):
        message = email.message.Message()
        for name, value in (headers or {}).items():
            message[name] = value
        return HTTP.urllib.error.HTTPError(self.URL, code, 'Forbidden', message, None)

    def explain(self, code=403, headers=None):
        return HTTP.explain(self.error(code, headers), self.URL,
                            HTTP.Proxy([], '', 'keine'))

    def test_exhausted_limit_and_reset(self):
        for code in (403, 429):
            with self.subTest(code=code):
                text = self.explain(code, {'X-RateLimit-Remaining': '0',
                                           'X-RateLimit-Reset': '1893456000'})
                self.assertIn('API-Anfragelimit ist erschoepft', text)
                self.assertIn(str(code), text)
                self.assertIn('X-RateLimit-Remaining: 0', text)
                self.assertIn('2030-01-01 00:00:00 UTC', text)
                self.assertNotIn('blockiert der Proxy', text)

    def test_header_names_are_case_insensitive(self):
        text = self.explain(headers={'x-ratelimit-remaining': '0'})
        self.assertIn('API-Anfragelimit ist erschoepft', text)

    def test_remaining_requests_do_not_prove_exhaustion(self):
        text = self.explain(headers={'X-RateLimit-Remaining': '42'})
        self.assertIn('X-RateLimit-Remaining: 42', text)
        self.assertNotIn('ist erschoepft', text)
        self.assertIn('Server oder ein Proxy', text)

    def test_abgelehntes_token_wird_als_ursache_genannt(self):
        # GitHub antwortet mit 401 auf ein Token, das es nicht (mehr) kennt.
        # Die Meldung nennt, woher das Token kam - und nie das Token.
        proxy = HTTP.Proxy([], '', 'keine')
        text = HTTP.explain(self.error(401), self.URL, proxy,
                            {'github': {'token': 'ghp_GEHEIM123'}})
        self.assertIn('GitHub-Token', text)
        self.assertIn('[github] token in config.toml', text)
        self.assertIn('abgelaufen', text)
        self.assertIn('Server oder ein Proxy', text)
        self.assertNotIn('ghp_GEHEIM123', text)
        with patch.dict(os.environ, {'GITHUB_TOKEN': 'ghp_AUSDERUMGEBUNG'}, clear=False):
            text = HTTP.explain(self.error(401), self.URL, proxy, {})
        self.assertIn('Umgebungsvariable GITHUB_TOKEN', text)
        self.assertNotIn('ghp_AUSDERUMGEBUNG', text)

    def test_ohne_token_kein_hinweis_darauf(self):
        proxy = HTTP.Proxy([], '', 'keine')
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('GITHUB_TOKEN', None)
            self.assertNotIn('Token', HTTP.explain(self.error(401), self.URL, proxy, {}))
        # Ein anderer Rechner bekommt das Token nicht - also auch keinen Hinweis.
        other = 'https://example.invalid/data.json'
        error = HTTP.urllib.error.HTTPError(other, 401, 'Unauthorized', email.message.Message(), None)
        self.assertNotIn('Token', HTTP.explain(error, other, proxy,
                                               {'github': {'token': 'ghp_GEHEIM123'}}))
        # Ohne Konfiguration ist nicht bekannt, was mitgeschickt wurde.
        with patch.dict(os.environ, {'GITHUB_TOKEN': 'ghp_AUSDERUMGEBUNG'}, clear=False):
            self.assertNotIn('Token', HTTP.explain(self.error(401), self.URL, proxy))

    def test_get_text_reicht_die_konfiguration_an_die_meldung(self):
        class Opener:
            addheaders = []

            def open(self, request, *_a, **_k):
                raise HTTP.urllib.error.HTTPError(
                    request.full_url, 401, 'Unauthorized', email.message.Message(), None)

        with patch.object(HTTP, 'build_opener',
                          return_value=(Opener(), HTTP.Proxy([], '', 'keine'))):
            for call in (HTTP.get_text, HTTP.probe_details, HTTP.resolve_final_url):
                with self.subTest(call=call.__name__), \
                        self.assertRaises(HTTP.DownloadError) as caught:
                    call(self.URL, cfg={'github': {'token': 'ghp_GEHEIM123'}})
                self.assertIn('[github] token in config.toml', str(caught.exception))
                self.assertNotIn('ghp_GEHEIM123', str(caught.exception))

    def test_missing_headers_keep_neutral_diagnosis(self):
        for code in (401, 403, 429):
            with self.subTest(code=code):
                text = self.explain(code)
                self.assertIn(str(code), text)
                self.assertNotIn('ist erschoepft', text)
                self.assertIn('Server oder ein Proxy', text)

    def test_invalid_headers_do_not_hide_original_error(self):
        for value in ('', 'ungueltig', '-1', '1.5', '9' * 100):
            with self.subTest(value=value):
                text = self.explain(headers={'X-RateLimit-Remaining': '0',
                                             'X-RateLimit-Reset': value})
                self.assertIn('API-Anfragelimit ist erschoepft', text)
                self.assertNotIn('UTC', text)
        for value in ('ungueltig', '-1', '1.5'):
            with self.subTest(remaining=value):
                text = self.explain(headers={'X-RateLimit-Remaining': value})
                self.assertNotIn('ist erschoepft', text)
                self.assertIn('X-RateLimit-Remaining: ' + value, text)

    def test_all_rate_limit_headers_are_listed(self):
        text = self.explain(headers={
            'X-RateLimit-Remaining': '0',
            'X-RateLimit-Reset': '1893456000',
            'X-RateLimit-Limit': '60',
            'X-RateLimit-Used': '60',
            'X-Other': 'ignored',
        })
        self.assertIn('X-RateLimit-Remaining: 0', text)
        self.assertIn('X-RateLimit-Reset: 1893456000', text)
        self.assertIn('X-RateLimit-Limit: 60', text)
        self.assertIn('X-RateLimit-Used: 60', text)
        self.assertNotIn('X-Other: ignored', text)

    def test_reset_without_remaining_does_not_prove_exhaustion(self):
        text = self.explain(headers={'X-RateLimit-Reset': '1893456000'})
        self.assertIn('2030-01-01 00:00:00 UTC', text)
        self.assertNotIn('ist erschoepft', text)

    def test_none_headers_are_safe(self):
        exc = HTTP.urllib.error.HTTPError(self.URL, 403, 'Forbidden', None, None)
        text = HTTP.explain(exc, self.URL, HTTP.Proxy([], '', 'keine'))
        self.assertIn('403', text)
        self.assertNotIn('ist erschoepft', text)

    def test_proxy_credentials_are_redacted_in_rate_limit_error(self):
        proxy = HTTP.resolve_proxy({'proxy': {
            'https': 'http://review-user:DEMO-PASSWORD@proxy.invalid:3128'}})
        text = HTTP.explain(self.error(headers={'X-RateLimit-Remaining': '0'}),
                            self.URL, proxy)
        self.assertIn('proxy.invalid', text)
        self.assertNotIn('review-user', text)
        self.assertNotIn('DEMO-PASSWORD', text)

    def test_get_text_passes_rate_limit_diagnosis_to_caller(self):
        opener = unittest.mock.Mock()
        opener.addheaders = []
        opener.open.side_effect = self.error(headers={'X-RateLimit-Remaining': '0'})
        with patch.object(HTTP, 'build_opener', return_value=(
                opener, HTTP.Proxy([], '', 'keine'))):
            with self.assertRaisesRegex(HTTP.DownloadError, 'API-Anfragelimit ist erschoepft'):
                HTTP.get_text(self.URL, cfg={})


class DownloadSafetyTest(unittest.TestCase):

    def test_proxy_credentials_never_appear(self):
        address = 'http://review-user:DEMO-PASSWORD@proxy.invalid:3128'
        proxy = HTTP.resolve_proxy({'proxy': {'https': address}})
        for message in (str(proxy), HTTP.explain(
                HTTP.urllib.error.URLError('Failure via ' + address), address, proxy)):
            self.assertNotIn('review-user', message)
            self.assertNotIn('DEMO-PASSWORD', message)
            self.assertIn('proxy.invalid', message)

    def test_proxy_credentials_from_environment_and_system_are_redacted(self):
        address = 'http://review-user:DEMO-PASSWORD@proxy.invalid:3128'
        for environment in ({'HTTPS_PROXY': address}, {}):
            with self.subTest(environment=bool(environment)), \
                    patch.dict(os.environ, environment, clear=True), \
                    patch.object(HTTP.urllib.request, 'getproxies', return_value={'https': address}):
                proxy = HTTP.resolve_proxy({})
                self.assertNotIn('review-user', str(proxy))
                self.assertNotIn('DEMO-PASSWORD', str(proxy))

    def test_invalid_download_limits_are_rejected(self):
        for limits in ({'max_bytes': 0}, {'max_bytes': True}, {'max_seconds': float('inf')},
                       {'max_seconds': -1}):
            with self.subTest(limits=limits), self.assertRaises(HTTP.ContentError), \
                    patch.object(HTTP, 'build_opener') as opener:
                HTTP.download('https://host.invalid/a.msi', 'unused.msi', cfg={'download': limits})
            opener.assert_not_called()

    def test_redirects_reject_https_downgrade_and_ftp(self):
        handler = HTTP.SafeRedirectHandler()
        request = HTTP.urllib.request.Request('https://source.invalid/setup.msi')
        for target in ('http://target.invalid/a', 'ftp://target.invalid/a'):
            with self.subTest(target=target), self.assertRaises(HTTP.ContentError):
                handler.redirect_request(request, None, 302, '', {}, target)
        self.assertEqual(handler.redirect_request(
            request, None, 302, '', {}, 'https://target.invalid/a').full_url,
            'https://target.invalid/a')
        opener, _proxy = HTTP.build_opener({'proxy': {}})
        self.assertTrue(any(isinstance(item, HTTP.SafeRedirectHandler)
                            for item in opener.handlers))

    def test_anmeldung_geht_nicht_an_einen_anderen_rechner(self):
        # urllib reicht bei einer Weiterleitung alle Kopfzeilen weiter, auch
        # Authorization. Das Token fuer api.github.com darf so keinen anderen
        # Rechner erreichen.
        handler = HTTP.SafeRedirectHandler()
        request = HTTP.urllib.request.Request(
            'https://api.github.com/repos/o/r/releases/latest',
            headers=dict(HTTP._github_headers('https://api.github.com/x',
                                              {'github': {'token': 'abc123'}}),
                         Accept='application/json'))

        def headers_after(target):
            new = handler.redirect_request(request, None, 302, '', {}, target)
            return {name.lower(): value for name, value in new.header_items()}

        # Derselbe Rechner (umbenanntes Repository): die Anmeldung bleibt.
        same = headers_after('https://api.github.com/repositories/1/releases/latest')
        self.assertEqual(same.get('authorization'), 'Bearer abc123')
        self.assertEqual(same.get('x-github-api-version'), '2022-11-28')
        for target in ('https://objects.githubusercontent.com/x',
                       'https://example.invalid/x',
                       'https://api.github.com.example.invalid/x',
                       'https://api.github.com:8443/x'):
            with self.subTest(target=target):
                other = headers_after(target)
                self.assertNotIn('authorization', other)
                self.assertNotIn('x-github-api-version', other)
                # Was keine Anmeldung ist, geht weiter mit.
                self.assertEqual(other.get('accept'), 'application/json')

    def test_weiterleitung_ueber_eine_echte_verbindung(self):
        # Dasselbe durch die ganze Kette von urllib, mit zwei Servern auf
        # dieser Maschine: der erste leitet auf den zweiten weiter, und der
        # schreibt mit, was bei ihm ankommt.
        seen = {}

        class Target(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen['authorization'] = self.headers.get('Authorization')
                seen['accept'] = self.headers.get('Accept')
                self.send_response(200)
                self.send_header('Content-Length', '2')
                self.end_headers()
                self.wfile.write(b'ok')

            def log_message(self, *_a):
                pass

        target = http.server.HTTPServer(('127.0.0.1', 0), Target)

        class Source(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header('Location', 'http://127.0.0.1:{0}/datei'.format(
                    target.server_address[1]))
                self.send_header('Content-Length', '0')
                self.end_headers()

            def log_message(self, *_a):
                pass

        source = http.server.HTTPServer(('127.0.0.1', 0), Source)
        for server in (source, target):
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
        # Ohne Proxy: die Anfrage soll diese Maschine nicht verlassen.
        opener = HTTP.urllib.request.build_opener(
            HTTP.urllib.request.ProxyHandler({}), HTTP.SafeRedirectHandler())
        request = HTTP.urllib.request.Request(
            'http://127.0.0.1:{0}/start'.format(source.server_address[1]),
            headers={'Authorization': 'Bearer abc123', 'Accept': 'application/json'})
        with opener.open(request, timeout=10) as response:
            self.assertEqual(response.read(), b'ok')
        self.assertIsNone(seen['authorization'])
        self.assertEqual(seen['accept'], 'application/json')

    def test_successful_download_replaces_destination(self):
        with tempfile.TemporaryDirectory() as folder:
            destination = os.path.join(folder, 'setup.msi')
            with open(destination, 'wb') as handle:
                handle.write(b'old')
            response = io.BytesIO(MSI + b'new')
            response.headers = {'Content-Length': str(len(MSI) + 3)}
            response.geturl = lambda: 'https://host.invalid/setup.msi'
            opener = unittest.mock.Mock()
            opener.open.return_value = response
            with patch.object(HTTP, 'build_opener', return_value=(
                    opener, HTTP.Proxy([], '', 'none'))):
                self.assertEqual(HTTP.download('https://host.invalid/setup.msi',
                    destination, cfg={}, log=lambda text: None), (destination, 'setup.msi'))
            with open(destination, 'rb') as handle:
                self.assertEqual(handle.read(), MSI + b'new')
            self.assertEqual(os.listdir(folder), ['setup.msi'])

    def run_download(self, cfg=None, headers=None, replace_error=False, clock=None):
        with tempfile.TemporaryDirectory() as folder:
            destination = os.path.join(folder, 'setup.msi')
            with open(destination, 'wb') as handle:
                handle.write(b'old')
            response = io.BytesIO(MSI + b'new')
            response.headers = headers or {}
            response.geturl = lambda: 'https://host.invalid/setup.msi'
            opener = unittest.mock.Mock()
            opener.open.return_value = response
            with patch.object(HTTP, 'build_opener', return_value=(
                    opener, HTTP.Proxy([], '', 'none'))), patch.object(HTTP, 'RETRIES', 0):
                with contextlib.ExitStack() as stack:
                    if replace_error:
                        stack.enter_context(patch.object(HTTP.os, 'replace', side_effect=PermissionError('locked')))
                    if clock:
                        stack.enter_context(patch.object(HTTP.time, 'monotonic', side_effect=clock))
                    with self.assertRaises(HTTP.DownloadError):
                        HTTP.download('https://host.invalid/setup.msi', destination,
                                      cfg=cfg or {}, log=lambda text: None)
            with open(destination, 'rb') as handle:
                self.assertEqual(handle.read(), b'old')
            self.assertEqual(os.listdir(folder), ['setup.msi'])

    def test_failed_replace_preserves_destination(self):
        self.run_download(replace_error=True)

    def test_download_size_limit_before_and_during_read(self):
        self.run_download({'download': {'max_bytes': 2}})
        self.run_download({'download': {'max_bytes': 2}},
                          {'Content-Length': str(len(MSI) + 3)})

    def test_download_total_duration_is_bounded(self):
        self.run_download({'download': {'max_seconds': 2}}, clock=[0, 0, 0, 3])


class PayloadTest(unittest.TestCase):
    """
    Was ankommt, wird geprueft, bevor es die bisherige Datei ersetzt. Eine
    Sperrseite des Proxys oder eine Fehlerseite mit Status 200 ueberschrieb
    sonst den letzten funktionierenden Installer.
    """

    def load(self, name, body, headers=None, cancel=None):
        """Laedt body nach <ordner>/name; Rueckgabe (fehler, inhalt, dateien)."""
        with tempfile.TemporaryDirectory() as folder:
            destination = os.path.join(folder, name)
            with open(destination, 'wb') as handle:
                handle.write(b'old')
            response = io.BytesIO(body)
            response.headers = headers or {}
            response.geturl = lambda: 'https://host.invalid/' + name
            opener = unittest.mock.Mock()
            opener.open.return_value = response
            error = None
            with patch.object(HTTP, 'build_opener', return_value=(
                    opener, HTTP.Proxy([], '', 'none'))), patch.object(HTTP, 'RETRIES', 0):
                try:
                    HTTP.download('https://host.invalid/' + name, destination,
                                  cfg={}, log=lambda text: None, cancel=cancel)
                except HTTP.DownloadError as exc:
                    error = exc
            with open(destination, 'rb') as handle:
                return error, handle.read(), os.listdir(folder)

    def test_fehlerseite_als_octet_stream_ersetzt_die_datei_nicht(self):
        error, content, files = self.load(
            'setup.exe', b'<!DOCTYPE html><html>Zugriff verweigert</html>',
            {'Content-Type': 'application/octet-stream'})
        self.assertIsInstance(error, HTTP.ContentError)
        self.assertIn('Text statt einer Datei', str(error))
        self.assertEqual(content, b'old')
        self.assertEqual(files, ['setup.exe'])

    def test_webseite_auch_bei_msu_und_zip(self):
        """Frueher nur bei .msi und .exe geprueft."""
        for name in ('update.msu', 'paket.zip'):
            error, content, _files = self.load(
                name, b'<html></html>', {'Content-Type': 'text/html; charset=utf-8'})
            self.assertIsInstance(error, HTTP.ContentError, name)
            self.assertIn('text/html', str(error))
            self.assertEqual(content, b'old')

    def test_json_fehlermeldung_statt_datei(self):
        error, content, _files = self.load('setup.msi', b'{"error": "not found"}')
        self.assertIsInstance(error, HTTP.ContentError)
        self.assertEqual(content, b'old')

    def test_falsche_dateikennung(self):
        error, content, _files = self.load('setup.msi', b'MZ\x90\x00' + b'\x00' * 60)
        self.assertIsInstance(error, HTTP.ContentError)
        self.assertIn('keine .msi-Datei', str(error))
        self.assertEqual(content, b'old')

    def test_leere_antwort(self):
        error, content, _files = self.load('setup.exe', b'')
        self.assertIsInstance(error, HTTP.ContentError)
        self.assertIn('leere Antwort', str(error))
        self.assertEqual(content, b'old')

    def test_echte_dateien_gehen_durch(self):
        for name, body in (('setup.exe', b'MZ\x90\x00' + b'\x00' * 60),
                           ('setup.msi', MSI + b'\x00' * 60),
                           ('setup.msi', b'PK\x03\x04' + b'\x00' * 60),   # ZIP, fetch packt aus
                           ('update.msu', b'MSCF' + b'\x00' * 60),
                           ('daten.bin', b'<html>')):                   # keine Vorgabe
            error, content, _files = self.load(name, body)
            self.assertIsNone(error, name)
            self.assertEqual(content, body, name)

    def test_abbruch_laesst_die_bisherige_datei_stehen(self):
        error, content, files = self.load('setup.exe', b'MZ' + b'\x00' * 60,
                                          cancel=lambda: True)
        self.assertIsInstance(error, HTTP.Cancelled)
        self.assertEqual(content, b'old')
        self.assertEqual(files, ['setup.exe'])


class RetryTest(unittest.TestCase):
    """Wiederholt wird nur, was sich von selbst geben kann."""

    def status(self, code):
        error = HTTP.urllib.error.HTTPError('https://host.invalid/', code, 'x', {}, None)
        self.addCleanup(error.close)
        return error

    def test_voruebergehende_stoerungen(self):
        for code in (408, 425, 429, 500, 502, 503, 504):
            self.assertTrue(HTTP._is_retryable(self.status(code)), code)

    def test_antworten_die_bleiben(self):
        for code in (400, 401, 403, 404, 405, 406, 407, 410, 416, 451):
            self.assertFalse(HTTP._is_retryable(self.status(code)), code)

    def test_inhaltsfehler_und_abbruch_nie(self):
        self.assertFalse(HTTP._is_retryable(HTTP.ContentError('x')))


if __name__ == '__main__':
    unittest.main()
