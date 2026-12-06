#!/usr/bin/env python3
"""
ofwhttp.py - gemeinsamer Download-Client fuer alle Windows-Werkzeuge
dieses Repositories (fetch.py, fetch-defender.py, fetch-msu.py).

Warum urllib und nicht requests:
urllib liest unter Windows ueber getproxies_registry() die
Systemproxy-Einstellungen aus der Registry aus - genau die, die auch
der Browser benutzt. requests wertet nur Umgebungsvariablen aus und
wuerde einen gesetzten Systemproxy schlicht ignorieren. Ausserdem
bleibt so alles bei der Standardbibliothek.

Rangfolge der Proxy-Ermittlung, absteigend:
  1. [proxy] in conf/config.toml
  2. Umgebungsvariablen HTTPS_PROXY / HTTP_PROXY / NO_PROXY
  3. Windows-Systemproxy aus der Registry
  4. Direktverbindung
"""

import datetime
import os
import re
import socket
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    tomllib = None

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CONFIG_PATH = os.path.join(ROOT, "conf", "config.toml")
LEGACY_CONFIG_PATH = os.path.join(ROOT, "bin", "win", "config.toml")

USER_AGENT = "opsi-framework-fetch/1.0"
TIMEOUT = 60
RETRIES = 2
RETRY_WAIT = 5
MAX_DOWNLOAD_BYTES = 8 * 1024 ** 3
MAX_DOWNLOAD_SECONDS = 3600
RETRY_STATUS = (408, 425, 429)


class DownloadError(Exception):
    """Fehler mit einer Meldung, die dem Benutzer weiterhilft."""


class ContentError(DownloadError):
    """
    Der Server hat geantwortet, aber etwas anderes geliefert als
    erwartet. Ein Wiederholungsversuch ist sinnlos - eine Landeseite
    bleibt auch beim dritten Mal eine Landeseite.
    """


class Cancelled(DownloadError):
    """
    Der Aufrufer hat den Download abgebrochen (cancel() lieferte True).
    Kein Fehler des Servers - deshalb weder Wiederholung noch Deutung.
    """


# ---------------------------------------------------------------------
# Konfiguration
# ---------------------------------------------------------------------

def config_path():
    if os.path.isfile(CONFIG_PATH) and os.path.isfile(LEGACY_CONFIG_PATH):
        raise DownloadError("Konfiguration doppelt vorhanden: {0} und {1}. "
                            "Bitte eine Datei entfernen oder verschieben.".format(
                                CONFIG_PATH, LEGACY_CONFIG_PATH))
    return CONFIG_PATH if os.path.isfile(CONFIG_PATH) else LEGACY_CONFIG_PATH


def load_config(path=None):
    path = path if path is not None else config_path()
    if not os.path.isfile(path):
        return {}
    if tomllib is None:
        raise DownloadError(
            "Dieses Python ist aelter als 3.11 und kann kein TOML lesen. "
            "Bitte Python 3.11 oder neuer verwenden."
        )
    with open(path, "rb") as handle:
        return tomllib.load(handle)


# ---------------------------------------------------------------------
# Proxy
# ---------------------------------------------------------------------

class Proxy:
    """Ermittelter Proxy inklusive Herkunft, damit man ihn anzeigen kann."""

    def __init__(self, handlers, description, source):
        self.handlers = handlers
        self.description = redact(description)
        self.source = source

    def __str__(self):
        if not self.description:
            return "Direktverbindung ohne Proxy"
        return "{0}  (Quelle: {1})".format(self.description, self.source)


def redact(text):
    return re.sub(r"(\b[a-zA-Z][a-zA-Z0-9+.-]*://|^)[^/\s]*@",
                  r"\1[entfernt]@", str(text))


# Kopfzeilen, die eine Anmeldung tragen. Sie gelten dem Rechner, an den
# die Anfrage ging, und gehen bei einer Weiterleitung nicht mit zu einem
# anderen.
CREDENTIAL_HEADERS = ("Authorization", "X-GitHub-Api-Version")


def _origin(url):
    """(schema, rechner, port) einer Adresse - woran "derselbe Rechner" haengt."""
    parts = urllib.parse.urlsplit(url)
    scheme = parts.scheme.lower()
    try:
        port = parts.port
    except ValueError:
        port = None
    return scheme, (parts.hostname or "").lower(), port or {"http": 80, "https": 443}.get(scheme)


class SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """
    Weiterleitungen, ohne dabei etwas preiszugeben:

      * von https nicht auf http oder ein anderes Protokoll - die Datei
        kaeme sonst ungeschuetzt;
      * die Anmeldung (das GitHub-Token) nicht an einen anderen Rechner.
        urllib reicht bei einer Weiterleitung alle Kopfzeilen der Anfrage
        weiter, auch Authorization - das Token fuer api.github.com ginge so
        an jeden Rechner, auf den GitHub verweist. Bleibt die Weiterleitung
        auf demselben Rechner (ein umbenanntes Repository), bleibt auch die
        Anmeldung.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        scheme = urllib.parse.urlsplit(newurl).scheme.lower()
        original = urllib.parse.urlsplit(req.full_url).scheme.lower()
        if scheme not in ("http", "https") or (original == "https" and scheme != "https"):
            raise ContentError("Unsichere Weiterleitung abgelehnt: " + redact(newurl))
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is not None and _origin(newurl) != _origin(req.full_url):
            for name in CREDENTIAL_HEADERS:
                # urllib fuehrt die Namen in dieser Schreibweise.
                redirected.remove_header(name.capitalize())
        return redirected


class ConfigProxyHandler(urllib.request.ProxyHandler):
    def __init__(self, proxies=None, no_proxy=""):
        self.no_proxy = no_proxy
        super().__init__(proxies)

    def proxy_open(self, req, proxy, type):
        if self.no_proxy and urllib.request.proxy_bypass_environment(
                req.host, {"no": self.no_proxy}):
            return None
        return super().proxy_open(req, proxy, type)


def resolve_proxy(cfg=None):
    cfg = cfg if cfg is not None else load_config()
    section = cfg.get("proxy", {}) or {}

    https = (section.get("https") or "").strip()
    http = (section.get("http") or "").strip()
    no_proxy = (section.get("no_proxy") or "").strip()

    if https or http:
        mapping = {}
        if https:
            mapping["https"] = https
        if http:
            mapping["http"] = http
        return Proxy([ConfigProxyHandler(mapping, no_proxy)],
                     https or http, "config.toml")

    for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        value = os.environ.get(name)
        if value:
            # ProxyHandler(None) laesst urllib die Umgebung selbst auswerten.
            return Proxy([ConfigProxyHandler(no_proxy=no_proxy)], value,
                         "Umgebungsvariable " + name)

    system = urllib.request.getproxies()
    if system:
        shown = system.get("https") or system.get("http") or ""
        return Proxy([ConfigProxyHandler(system, no_proxy)], shown,
                     "Windows-Systemeinstellung")

    return Proxy([ConfigProxyHandler({}, no_proxy)], "", "keine")


def build_opener(cfg=None):
    cfg = cfg if cfg is not None else load_config()
    proxy = resolve_proxy(cfg)

    ca_bundle = (cfg.get("proxy", {}) or {}).get("ca_bundle", "").strip()
    if ca_bundle:
        if not os.path.isfile(ca_bundle):
            raise DownloadError(
                "Die unter [proxy] ca_bundle angegebene Datei gibt es nicht:\n"
                "    " + ca_bundle
            )
        context = ssl.create_default_context(cafile=ca_bundle)
    else:
        context = ssl.create_default_context()

    handlers = list(proxy.handlers) + [urllib.request.HTTPSHandler(context=context),
                                       SafeRedirectHandler()]
    opener = urllib.request.build_opener(*handlers)
    opener.addheaders = [("User-Agent", USER_AGENT)]
    return opener, proxy


GITHUB_API_HOST = "api.github.com"


def _github_token(url, cfg):
    """
    Das Token fuer eine Anfrage und woher es kommt: (token, herkunft).
    Beides leer, wenn die Adresse nicht api.github.com ist oder keines
    hinterlegt ist. Die Herkunft steht in Meldungen - das Token nie.
    """
    cfg = cfg if cfg is not None else {}
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if host != GITHUB_API_HOST:
        return "", ""
    section = cfg.get("github", {}) or {}
    token = str(section.get("token") or "").strip()
    if token:
        return token, "[github] token in config.toml"
    token = (os.environ.get("GITHUB_TOKEN") or "").strip()
    if token:
        return token, "Umgebungsvariable GITHUB_TOKEN"
    return "", ""


def _github_headers(url, cfg):
    """
    Die Anmeldung fuer api.github.com, {} fuer jede andere Adresse. Dass
    das Token auch ueber eine Weiterleitung keinen anderen Rechner
    erreicht, besorgt SafeRedirectHandler.
    """
    token, _source = _github_token(url, cfg)
    if not token:
        return {}

    return {
        "Authorization": "Bearer " + token,
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _open_request(opener, url, timeout, cfg=None, headers=None):
    request_headers = {}
    request_headers.update(_github_headers(url, cfg))
    if headers:
        request_headers.update(headers)
    if request_headers:
        return opener.open(urllib.request.Request(url, headers=request_headers),
                           timeout=timeout)
    return opener.open(url, timeout=timeout)


# ---------------------------------------------------------------------
# Fehlerdeutung
# ---------------------------------------------------------------------

def explain(exc, url, proxy, cfg=None):
    """
    Macht aus einer Ausnahme eine Meldung, mit der man etwas anfangen kann.
    cfg ist die Konfiguration der gescheiterten Anfrage: nur mit ihr laesst
    sich sagen, ob ein GitHub-Token mitgeschickt wurde.
    """
    return redact(_explain(exc, url, proxy, cfg))


def _rate_limit_info(headers):
    """Zeigt alle X-RateLimit-Header; fuer die Diagnose nur gueltige Zahlen nutzen."""
    headers = headers if headers is not None else {}

    rate_headers = []
    if hasattr(headers, "items"):
        for name, value in headers.items():
            if str(name).lower().startswith("x-ratelimit"):
                rate_headers.append((str(name), str(value).strip()))

    details = ""
    for name, value in rate_headers:
        details += "\n  {0}: {1}".format(name, value)

    normalized = {name.lower(): value for name, value in rate_headers}

    remaining = None
    remaining_value = normalized.get("x-ratelimit-remaining")
    if remaining_value is not None:
        try:
            candidate = int(remaining_value)
        except (TypeError, ValueError):
            pass
        else:
            if candidate >= 0:
                remaining = candidate

    reset_value = normalized.get("x-ratelimit-reset")
    if reset_value is not None:
        try:
            reset = int(reset_value)
        except (TypeError, ValueError):
            pass
        else:
            if reset >= 0:
                try:
                    reset_time = datetime.datetime.fromtimestamp(reset, datetime.timezone.utc)
                except (ValueError, OverflowError, OSError):
                    pass
                else:
                    details += "\n  Limit wird zurueckgesetzt: {0} UTC".format(
                        reset_time.strftime("%Y-%m-%d %H:%M:%S"))

    return remaining, details


def _explain(exc, url, proxy, cfg=None):
    """Macht aus einer Ausnahme einen Satz, mit dem man etwas anfangen kann."""
    via = str(proxy)

    if isinstance(exc, urllib.error.HTTPError):
        if exc.code == 407:
            return (
                "Der Proxy verlangt eine Anmeldung (407).\n"
                "  Proxy: " + via + "\n"
                "  Bei Basic-Auth den Proxy in config.toml mit Zugangsdaten angeben:\n"
                "      https = \"http://benutzer:passwort@proxy:3128\"\n"
                "  Bei NTLM/Kerberos kann dieses Werkzeug sich nicht anmelden. Dann die\n"
                "  Datei ueber den Browser laden und von Hand in files/ ablegen -\n"
                "  probe.py laeuft anschliessend ganz normal."
            )
        if exc.code == 404:
            # Nicht "[source] url": dieselbe Meldung kommt fuer urlPage
            # und checkUrl, und dort fuehrte der Hinweis in die Irre.
            return ("Unter dieser Adresse gibt es nichts (404).\n"
                    "  URL: " + url + "\n"
                    "  Vermutlich hat der Hersteller die Adresse geaendert. In "
                    "product.toml die\n  Einstellung pruefen, aus der sie stammt: "
                    "[source] url, urlPage oder checkUrl.")
        if exc.code == 406:
            return ("Der Server bietet nichts an, was zu dieser Anfrage passt "
                    "(406).\n  URL: " + url + "\n"
                    "  Bei Abfragen nach einem Namen heisst das meist: Den "
                    "gesuchten Eintrag\n  gibt es dort nicht. Die "
                    "Chocolatey-Schnittstelle etwa antwortet so, wenn das\n"
                    "  Paket unter diesem Namen nicht existiert.")
        if exc.code in (403, 429):
            remaining, details = _rate_limit_info(exc.headers)
            if remaining == 0:
                return ("Das API-Anfragelimit ist erschoepft (HTTP {0}).\n"
                        "  URL: {1}\n  Proxy: {2}{3}\n"
                        "  Spaeter erneut pruefen. Bei einem Firmenproxy koennen sich\n"
                        "  mehrere Benutzer dasselbe Limit der oeffentlichen IP teilen.").format(
                            exc.code, url, via, details)
            return ("Der Zugriff wurde abgelehnt (HTTP {0}).\n  URL: {1}\n"
                    "  Proxy: {2}{3}\n"
                    "  Der Server oder ein Proxy hat die Anfrage abgelehnt.\n"
                    "  Ein erschoepftes API-Limit ist durch die Header nicht belegt.").format(
                        exc.code, url, via, details)
        if exc.code == 401:
            text = ("Der Zugriff wurde abgelehnt (401).\n  URL: {0}\n"
                    "  Proxy: {1}\n"
                    "  Der Server oder ein Proxy verlangt eine Anmeldung.").format(url, via)
            # GitHub antwortet so auf ein Token, das es nicht (mehr) kennt.
            # Ohne Token haette dieselbe Anfrage funktioniert - das soll
            # dastehen, sonst sucht man den Fehler beim Proxy.
            _token, source = _github_token(url, cfg) if cfg is not None else ("", "")
            if source:
                text += (
                    "\n  Mitgeschickt wurde ein GitHub-Token ({0}). GitHub lehnt es ab:\n"
                    "  vermutlich abgelaufen, widerrufen oder falsch eingetragen. Ein\n"
                    "  neues Token hinterlegen - oder den Eintrag leeren: ohne Token\n"
                    "  gilt das anonyme Limit von 60 Anfragen pro Stunde.").format(source)
            return text
        return "Der Server antwortete mit HTTP {0}.\n  URL: {1}".format(exc.code, url)

    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
        if isinstance(reason, ssl.SSLCertVerificationError):
            return (
                "Das TLS-Zertifikat wurde abgelehnt (CERTIFICATE_VERIFY_FAILED).\n"
                "  Proxy: " + via + "\n"
                "  Das ist typisch fuer Proxys, die HTTPS aufbrechen. Die Loesung ist\n"
                "  NICHT, die Pruefung abzuschalten, sondern das Stammzertifikat der\n"
                "  Firma zu hinterlegen:\n"
                "      [proxy]\n"
                "      ca_bundle = \"C:\\\\pfad\\\\firmen-ca.pem\""
            )
        if isinstance(reason, socket.gaierror):
            return (
                "Der Name konnte nicht aufgeloest werden.\n"
                "  URL: " + url + "\n"
                "  Proxy: " + via + "\n"
                "  Wenn im Browser ein automatisches Konfigurationsskript (PAC) "
                "hinterlegt ist,\n  findet dieses Werkzeug den Proxy nicht von "
                "allein. Dann in config.toml\n  unter [proxy] https den Proxy "
                "einmalig fest eintragen."
            )
        if isinstance(reason, (ConnectionRefusedError, TimeoutError, socket.timeout)):
            return ("Es kam keine Verbindung zustande.\n  URL: " + url +
                    "\n  Proxy: " + via + "\n  Adresse und Port des Proxys pruefen.")
        return "Die Verbindung ist fehlgeschlagen: {0}\n  Proxy: {1}".format(reason, via)

    if isinstance(exc, socket.timeout):
        return "Zeitueberschreitung nach {0} Sekunden.\n  URL: {1}".format(TIMEOUT, url)

    return "{0}: {1}\n  URL: {2}".format(type(exc).__name__, exc, url)


def _is_retryable(exc):
    # Inhaltliche Fehler aendern sich durch Wiederholen nicht.
    if isinstance(exc, ContentError):
        return False
    if isinstance(exc, urllib.error.HTTPError):
        # Nur, was sich von selbst geben kann: Zeitueberschreitung (408),
        # zu frueh/zu viele Anfragen (425, 429) und Stoerungen auf dem
        # Server (5xx). Alles andere - 404, 406, 451 ... - sagt etwas ueber
        # die Anfrage und bliebe beim dritten Versuch dasselbe.
        return exc.code in RETRY_STATUS or 500 <= exc.code <= 599
    if isinstance(exc, urllib.error.URLError):
        return not isinstance(exc.reason, ssl.SSLCertVerificationError)
    return True


# ---------------------------------------------------------------------
# Download
# ---------------------------------------------------------------------

# Der Dateiname aus einem Content-Disposition-Kopf (RFC 6266). Zwei
# Schreibweisen, die ein Server auch beide zugleich schicken darf:
#   filename="setup.exe"                 der einfache Name
#   filename*=UTF-8''Firefox%20Setup.msi mit Zeichensatz, prozentkodiert
#                                        (RFC 5987); er geht vor.
DISPOSITION_EXTENDED = re.compile(
    r"""filename\*\s*=\s*([A-Za-z0-9!#$%&+^_`{}~-]*)'[^']*'([^;\s"]+)""",
    re.IGNORECASE)
DISPOSITION_PLAIN = re.compile(
    r"""(?<![A-Za-z0-9*])filename\s*=\s*(?:"([^"]*)"|([^;]+))""", re.IGNORECASE)


def _disposition_name(header):
    """
    Der Dateiname aus einem Content-Disposition-Kopf, "" wenn keiner
    darin steht.

    @param header Wert des Kopfes, etwa 'attachment; filename="a.msi"'
    @return der Name, bei filename*= aus der Prozentkodierung aufgeloest
    """
    header = str(header or "")
    match = DISPOSITION_EXTENDED.search(header)
    if match:
        charset = match.group(1) or "utf-8"
        try:
            name = urllib.parse.unquote(match.group(2), encoding=charset,
                                        errors="replace")
        except LookupError:
            name = urllib.parse.unquote(match.group(2))
        if name.strip():
            return name.strip()
    match = DISPOSITION_PLAIN.search(header)
    if match:
        return (match.group(1) if match.group(1) is not None
                else match.group(2)).strip()
    return ""


def delivered_name(response):
    """
    Unter welchem Namen der Server die Datei ausliefert.

    Erst der Content-Disposition-Kopf, dann die Zieladresse nach allen
    Weiterleitungen. Im Repository bekommt die Datei einen stabilen
    Namen - dieser hier ist der einzige Ort, an dem noch steht, wie der
    Hersteller sie nennt, und darin steckt meist die Version.

    Kann leer bleiben: eine Adresse wie download.mozilla.org/?product=...
    ohne Content-Disposition nennt keinen Namen.
    """
    name = os.path.basename(
        _disposition_name(response.headers.get("Content-Disposition", "")))
    if name:
        return name
    # Aus einem Pfad, also prozentkodiert: Mozilla leitet auf
    # "Firefox%20Setup%20156.0.msi" weiter. Ohne das Aufloesen steht vor
    # der 156.0 die 20 aus dem %20, und die Version faellt durch.
    return os.path.basename(
        urllib.parse.unquote(urllib.parse.urlparse(response.geturl()).path))


# Woran eine Datei ihrer Bauart nach zu erkennen ist - die ersten Bytes.
# Eine EXE beginnt mit "MZ", eine MSI ist ein OLE-Verbunddokument. Ein ZIP
# ist bei beiden zulaessig: fetch.py packt den Installer daraus aus.
MAGIC_ZIP = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x06\x06")
MAGIC = {
    ".exe": (b"MZ",) + MAGIC_ZIP,
    ".msi": (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",) + MAGIC_ZIP,
    ".zip": MAGIC_ZIP,
}

# Ziele, bei denen eine Webseite an Stelle der Datei ein Fehler ist.
BINARY_TARGETS = (".msi", ".exe", ".msu", ".zip")

LANDING_PAGE = (
    "Das ist meist eine Downloadseite, die den eigentlichen Download erst "
    "im Browser ausloest, eine Sperr- oder Anmeldeseite des Proxys oder "
    "eine Fehlermeldung des Servers. Gesucht ist die direkte Adresse der "
    "Datei - bei Downloadseiten steckt sie oft in einem Parameter wie "
    "link= in der Adresse selbst.")


def payload_problem(dest_path, head, content_type=""):
    """
    Warum das Geladene nicht die erwartete Datei sein kann - "" wenn nichts
    dagegen spricht.

    Geprueft wird, BEVOR die bisherige Datei ersetzt wird: Eine Sperrseite
    des Proxys oder eine Fehlerseite mit Status 200 ueberschriebe sonst den
    letzten funktionierenden Installer, und erst der Bau fiele damit auf.
    Der Inhaltstyp allein genuegt dafuer nicht - mancher Server schickt
    seine Fehlerseite als application/octet-stream.

    @param dest_path    Ziel des Downloads; die Endung sagt, was erwartet wird
    @param head         die ersten Bytes der Antwort (leer = leere Antwort)
    @param content_type Content-Type der Antwort, kleingeschrieben
    @return Fehlertext oder ""
    """
    extension = os.path.splitext(dest_path)[1].lower()
    if extension not in BINARY_TARGETS:
        return ""
    if content_type.startswith("text/html"):
        return "Die Adresse liefert eine Webseite (text/html), keine Datei."
    if not head:
        return "Die Adresse liefert eine leere Antwort (0 Byte)."
    # Text statt Datei: HTML, XML oder JSON beginnen - nach BOM und
    # Leerraum - mit einer dieser Klammern, eine Binaerdatei nie.
    start = head.lstrip(b"\xef\xbb\xbf \t\r\n")[:1]
    if start in (b"<", b"{", b"["):
        return ("Die Adresse liefert Text statt einer Datei - die Antwort "
                "beginnt mit: " + repr(head[:60].decode("latin-1")))
    expected = MAGIC.get(extension)
    if expected and not head.startswith(expected):
        return ("Die Antwort ist keine {0}-Datei: sie beginnt mit {1} statt "
                "mit der Kennung dieses Dateityps.".format(
                    extension, repr(head[:8])))
    return ""


def _head(temp_path, block, length=64):
    """
    Die ersten Bytes des bisher Geladenen: was schon in der .part-Datei
    steht, dazu der Block, der gerade kam.

    @param temp_path die .part-Datei (bereits geflusht)
    @param block     der zuletzt gelesene, noch nicht geschriebene Block
    @param length    wie viele Bytes gebraucht werden
    @return hoechstens length Bytes vom Anfang der Antwort
    """
    with open(temp_path, "rb") as written:
        head = written.read(length)
    return (head + block)[:length]


def download(url, dest_path, cfg=None, log=print, cancel=None):
    """
    Laedt url nach dest_path. Erst in eine .part-Datei, dann umbenennen -
    so entsteht bei einem Abbruch keine halbe Datei, die spaeter fuer
    einen gueltigen Installer gehalten wird.

    Was ankommt, wird an den ersten Bytes geprueft (payload_problem()):
    eine Webseite an Stelle des Installers ersetzt die bisherige Datei
    nicht.

    @param url       Adresse der Datei
    @param dest_path Zielpfad; die Endung bestimmt die Inhaltspruefung
    @param cfg       Inhalt von config.toml, None = selbst laden
    @param log       Funktion fuer Fortschrittszeilen
    @param cancel    Funktion ohne Argumente; liefert sie True, bricht der
                     Download ab (Cancelled). None = nicht abbrechbar.
    @return (zielpfad, quellname). Der Quellname ist der Name, unter dem
            der Server die Datei ausgeliefert hat - im Repository heisst
            sie anders, und ohne ihn waere die Versionsangabe darin verloren.
    @throws Cancelled     der Aufrufer hat abgebrochen
    @throws ContentError  die Antwort ist nicht die erwartete Datei
    @throws DownloadError alles andere, mit erklaerender Meldung
    """
    cfg = cfg if cfg is not None else load_config()
    limits = cfg.get("download", {}) or {}
    max_bytes = limits.get("max_bytes", MAX_DOWNLOAD_BYTES)
    max_seconds = limits.get("max_seconds", MAX_DOWNLOAD_SECONDS)
    if (type(max_bytes) is not int or max_bytes <= 0
            or type(max_seconds) not in (int, float) or not 0 < max_seconds < float("inf")):
        raise ContentError("[download] max_bytes und max_seconds muessen positive Zahlen sein.")
    deadline = time.monotonic() + max_seconds
    opener, proxy = build_opener(cfg)
    log("  Proxy: " + str(proxy))

    os.makedirs(os.path.dirname(dest_path) or ".", exist_ok=True)
    temp_path = dest_path + ".part"

    last = None
    for attempt in range(1, RETRIES + 2):
        try:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ContentError("Gesamtlaufzeit des Downloads ueberschritten.")
            with _open_request(opener, url, min(TIMEOUT, remaining), cfg=cfg) as response:
                vendor_filename = delivered_name(response)
                total = response.headers.get("Content-Length")
                total = int(total) if total and total.isdigit() else 0
                if total > max_bytes:
                    raise ContentError("Download ist groesser als die erlaubten {0} Byte.".format(max_bytes))
                content_type = response.headers.get("Content-Type", "").lower()
                done = 0
                step = 0
                checked = False
                with open(temp_path, "wb") as handle:
                    while True:
                        if time.monotonic() >= deadline:
                            raise ContentError("Gesamtlaufzeit des Downloads ueberschritten.")
                        if cancel is not None and cancel():
                            raise Cancelled("Der Download wurde abgebrochen.")
                        block = getattr(response, "read1", response.read)(262144)
                        if time.monotonic() >= deadline:
                            raise ContentError("Gesamtlaufzeit des Downloads ueberschritten.")
                        if not checked and (not block or done + len(block) >= 8):
                            # Sobald genug da ist, um den Dateityp zu
                            # erkennen - also praktisch beim ersten Block,
                            # nicht erst nach 500 MB.
                            checked = True
                            handle.flush()
                            problem = payload_problem(
                                dest_path, _head(temp_path, block), content_type)
                            if problem:
                                raise ContentError(
                                    problem + "\n  " + url + "\n\n" + LANDING_PAGE)
                        if not block:
                            break
                        done += len(block)
                        if done > max_bytes:
                            raise ContentError("Download ist groesser als die erlaubten {0} Byte.".format(max_bytes))
                        handle.write(block)
                        if total and done // (5 * 1024 * 1024) > step:
                            step = done // (5 * 1024 * 1024)
                            log("  ... {0:.0f} MB von {1:.0f} MB".format(
                                done / 1048576, total / 1048576))
            if total and done != total:
                raise DownloadError(
                    "Der Download ist unvollstaendig ({0} von {1} Byte). "
                    "Vermutlich wurde die Verbindung unterbrochen.".format(done, total)
                )
            os.replace(temp_path, dest_path)
            log("  {0:.1f} MB geladen -> {1}".format(done / 1048576, dest_path))
            if vendor_filename and vendor_filename != os.path.basename(dest_path):
                log("  Beim Hersteller heisst die Datei: " + vendor_filename)
            return dest_path, vendor_filename
        except (ContentError, Cancelled):
            # Bereits eine fertige, verstaendliche Meldung - nicht noch
            # einmal durch explain() schicken.
            if os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except OSError:
                    pass
            raise
        except Exception as exc:  # noqa: BLE001 - wird sofort uebersetzt
            last = exc
            if os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except OSError:
                    pass
            if (attempt <= RETRIES and _is_retryable(exc)
                    and time.monotonic() + RETRY_WAIT < deadline):
                log("  Versuch {0} fehlgeschlagen, neuer Versuch in {1} s ...".format(
                    attempt, RETRY_WAIT))
                time.sleep(RETRY_WAIT)
                continue
            break

    raise DownloadError(explain(last, url, proxy, cfg))


def probe_download(url, cfg=None):
    """
    Ermittelt Zieladresse und Dateinamen, ohne die Datei zu laden.

    Noetig fuer Adressen, denen man den Dateityp nicht ansieht - etwa
    https://api.adoptium.net/v3/installer/latest/21/ga/windows/x64/jre/...
    Die weist keine Endung auf, liefert aber ueber Content-Disposition
    den echten Namen: OpenJDK21U-jre_x64_windows_hotspot_21.0.12.1_1.msi

    Rueckgabe: (endgueltige_url, dateiname). Der Dateiname kann leer
    sein, wenn der Server keinen nennt.
    """
    details = probe_details(url, cfg)
    return details["url"], details["name"]


def probe_details(url, cfg=None):
    """
    Wie probe_download(), dazu Inhaltstyp und Groesse - fuer das Pruefen
    einer ermittelten Download-Adresse: liefert sie text/html, ist es eine
    Webseite und keine Datei.

    Rueckgabe: {"url", "name", "type", "size"}; size 0, wenn unbekannt.
    Gelesen werden nur die Kopfzeilen.
    """
    cfg = cfg if cfg is not None else load_config()
    opener, proxy = build_opener(cfg)
    try:
        with _open_request(opener, url, TIMEOUT, cfg=cfg) as response:
            size = response.headers.get("Content-Length") or ""
            return {"url": response.geturl(),
                    "name": delivered_name(response),
                    "type": response.headers.get("Content-Type", "").lower(),
                    "size": int(size) if size.isdigit() else 0}
    except Exception as exc:  # noqa: BLE001
        raise DownloadError(explain(exc, url, proxy, cfg))


# Was eine Versionsauskunft sein kann: JSON, XML, YAML, nackter Text.
# Deshalb nicht nur application/json anfragen - manche Server antworten
# sonst mit 406 oder schicken eine JSON-Fassung, in der die gesuchte
# Angabe gar nicht steht.
ACCEPT_INFO = ("application/json, application/xml;q=0.9, text/xml;q=0.9, "
                   "text/*;q=0.8, */*;q=0.5")


# So viel liest get_text(), wenn der Aufrufer nichts anderes sagt - und
# damit die taegliche Versionspruefung. versionsearch.py richtet sich danach:
# eine groessere Antwort taugt nicht als checkUrl.
MAX_TEXT_BYTES = 1048576


def get_text(url, cfg=None, max_bytes=MAX_TEXT_BYTES, accept=ACCEPT_INFO):
    """
    Holt eine kleine Textantwort und gibt sie als Zeichenkette zurueck.

    Fuer Abfragen, bei denen die Antwort selbst die Auskunft ist - etwa
    die Versionsangabe eines Herstellers. Anders als download() landet
    dabei nichts auf der Platte.

    max_bytes begrenzt, was gelesen wird. Eine Versionsauskunft ist ein
    paar Kilobyte gross; antwortet eine Adresse stattdessen mit einer
    Webseite oder gar der Datei selbst, bricht der Abruf ab, statt
    Speicher zu fuellen.

    Bewusst ohne Wiederholungsversuche: Der Aufrufer prueft oft viele
    Adressen nacheinander, und eine haengende darf die Reihe nicht um
    Minuten verlaengern. Der Fehler steht danach in der Zeile dieses
    einen Produkts.
    """
    cfg = cfg if cfg is not None else load_config()
    opener, proxy = build_opener(cfg)
    headers = {"Accept": accept} if accept else {}
    try:
        with _open_request(opener, url, TIMEOUT, cfg=cfg, headers=headers) as response:
            # Ein Byte mehr als erlaubt, damit sich "zu gross" von
            # "gerade noch passend" unterscheiden laesst.
            raw_data = response.read(max_bytes + 1)
            charset = response.headers.get_content_charset() or "utf-8"
            encoding = (response.headers.get("Content-Encoding") or "").strip().lower()
    except Exception as exc:  # noqa: BLE001 - wird sofort uebersetzt
        raise DownloadError(explain(exc, url, proxy, cfg))

    # Manche Server komprimieren, obwohl die Anfrage das nicht anbietet -
    # gemessen an python.org/downloads/windows/: gzip ohne Accept-Encoding.
    # urllib packt nichts aus, der Text waere sonst Datenmuell, und ein
    # Ausdruck faende darin nichts.
    if encoding in ("gzip", "x-gzip", "deflate"):
        try:
            unpacker = zlib.decompressobj(16 + zlib.MAX_WBITS if "gzip" in encoding
                                          else zlib.MAX_WBITS)
            raw_data = unpacker.decompress(raw_data, max_bytes + 1)
        except zlib.error as exc:
            raise ContentError("Die komprimierte Antwort ist nicht lesbar ({0}).\n"
                               "  URL: {1}".format(exc, url))

    if len(raw_data) > max_bytes:
        raise ContentError(
            "Die Antwort ist groesser als {0} KB - das sieht nicht nach einer "
            "Versionsauskunft aus.\n  URL: {1}".format(max_bytes // 1024, url)
        )
    try:
        return raw_data.decode(charset, "replace")
    except LookupError:
        # Ein Zeichensatz, den Python nicht kennt ("utf8mb4", ein
        # Tippfehler des Servers): die Auskunft ist deshalb nicht
        # unbrauchbar - eine Versionsnummer ist ASCII.
        return raw_data.decode("utf-8", "replace")


def resolve_final_url(url, cfg=None):
    """Folgt Weiterleitungen und liefert die Zieladresse (fuer Dateinamen)."""
    cfg = cfg if cfg is not None else load_config()
    opener, proxy = build_opener(cfg)
    try:
        with _open_request(opener, url, TIMEOUT, cfg=cfg) as response:
            return response.geturl()
    except Exception as exc:  # noqa: BLE001
        raise DownloadError(explain(exc, url, proxy, cfg))


def main(argv):
    """Kleiner Selbsttest: zeigt den ermittelten Proxy an."""
    cfg = load_config()
    proxy = resolve_proxy(cfg)
    print("Ermittelter Proxy: " + str(proxy))
    if len(argv) > 1:
        print("Teste Abruf von " + argv[1] + " ...")
        try:
            print("Erreichbar, Zieladresse: " + resolve_final_url(argv[1], cfg))
        except DownloadError as exc:
            print("\nFEHLER: " + str(exc))
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
