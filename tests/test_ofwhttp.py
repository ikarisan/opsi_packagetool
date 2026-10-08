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
import importlib.util
import io
import os
import tempfile
import unittest
from unittest.mock import patch


MODULE_PATH = os.path.join(os.path.dirname(__file__), '..', 'bin', 'win',
                           'ofwhttp.py')
SPEC = importlib.util.spec_from_file_location('ofwhttp', MODULE_PATH)
HTTP = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(HTTP)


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

    def test_successful_download_replaces_destination(self):
        with tempfile.TemporaryDirectory() as folder:
            destination = os.path.join(folder, 'setup.msi')
            with open(destination, 'wb') as handle:
                handle.write(b'old')
            response = io.BytesIO(b'new')
            response.headers = {'Content-Length': '3'}
            response.geturl = lambda: 'https://host.invalid/setup.msi'
            opener = unittest.mock.Mock()
            opener.open.return_value = response
            with patch.object(HTTP, 'build_opener', return_value=(
                    opener, HTTP.Proxy([], '', 'none'))):
                self.assertEqual(HTTP.download('https://host.invalid/setup.msi',
                    destination, cfg={}, log=lambda text: None), (destination, 'setup.msi'))
            with open(destination, 'rb') as handle:
                self.assertEqual(handle.read(), b'new')
            self.assertEqual(os.listdir(folder), ['setup.msi'])

    def run_download(self, cfg=None, headers=None, replace_error=False, clock=None):
        with tempfile.TemporaryDirectory() as folder:
            destination = os.path.join(folder, 'setup.msi')
            with open(destination, 'wb') as handle:
                handle.write(b'old')
            response = io.BytesIO(b'new')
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
        self.run_download({'download': {'max_bytes': 2}}, {'Content-Length': '3'})

    def test_download_total_duration_is_bounded(self):
        self.run_download({'download': {'max_seconds': 2}}, clock=[0, 0, 0, 3])


if __name__ == '__main__':
    unittest.main()
