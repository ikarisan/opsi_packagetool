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
  1. [proxy] in bin/win/config.toml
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
CONFIG_PATH = os.path.join(ROOT, "bin", "win", "config.toml")

USER_AGENT = "opsi-framework-fetch/1.0"
TIMEOUT = 60
RETRIES = 2
RETRY_WAIT = 5
MAX_DOWNLOAD_BYTES = 8 * 1024 ** 3
MAX_DOWNLOAD_SECONDS = 3600


class DownloadError(Exception):
    """Fehler mit einer Meldung, die dem Benutzer weiterhilft."""


class ContentError(DownloadError):
    """
    Der Server hat geantwortet, aber etwas anderes geliefert als
    erwartet. Ein Wiederholungsversuch ist sinnlos - eine Landeseite
    bleibt auch beim dritten Mal eine Landeseite.
    """


# ---------------------------------------------------------------------
# Konfiguration
# ---------------------------------------------------------------------

def load_config(path=None):
    path = path or CONFIG_PATH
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
            return ("Die Datei gibt es unter dieser Adresse nicht (404).\n"
                    "  URL: " + url + "\n"
                    "  Vermutlich hat der Hersteller die Adresse geaendert. "
                    "[source] url in product.toml pruefen.")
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
        return exc.code not in (400, 401, 403, 404, 407, 410)
    if isinstance(exc, urllib.error.URLError):
        return not isinstance(exc.reason, ssl.SSLCertVerificationError)
    return True


# ---------------------------------------------------------------------
# Download
# ---------------------------------------------------------------------

# Der Dateiname aus einem Content-Disposition-Kopf. Auch die Form mit
# Sternchen und Zeichensatz (RFC 5987): filename*=UTF-8''setup.exe
DISPOSITION = re.compile(r"""filename\*?=(?:UTF-8'')?"?([^";]+)"?""")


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
    match = DISPOSITION.search(response.headers.get("Content-Disposition", ""))
    if match:
        name = os.path.basename(match.group(1).strip())
        if name:
            return name
    # Aus einem Pfad, also prozentkodiert: Mozilla leitet auf
    # "Firefox%20Setup%20156.0.msi" weiter. Ohne das Aufloesen steht vor
    # der 156.0 die 20 aus dem %20, und die Version faellt durch.
    return os.path.basename(
        urllib.parse.unquote(urllib.parse.urlparse(response.geturl()).path))


def download(url, dest_path, cfg=None, log=print):
    """
    Laedt url nach dest_path. Erst in eine .part-Datei, dann umbenennen -
    so entsteht bei einem Abbruch keine halbe Datei, die spaeter fuer
    einen gueltigen Installer gehalten wird.

    Rueckgabe: (zielpfad, quellname). Der Quellname ist der Name, unter
    dem der Server die Datei ausgeliefert hat - im Repository heisst sie
    anders, und ohne ihn waere die Versionsangabe darin verloren.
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
                done = 0
                step = 0
                with open(temp_path, "wb") as handle:
                    while True:
                        if time.monotonic() >= deadline:
                            raise ContentError("Gesamtlaufzeit des Downloads ueberschritten.")
                        block = getattr(response, "read1", response.read)(262144)
                        if time.monotonic() >= deadline:
                            raise ContentError("Gesamtlaufzeit des Downloads ueberschritten.")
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
            installer_type = response.headers.get("Content-Type", "").lower()
            if (installer_type.startswith("text/html")
                    and dest_path.lower().endswith((".msi", ".exe"))):
                raise ContentError(
                    "Die Adresse liefert eine Webseite (text/html), keine "
                    "Installerdatei:\n  " + url + "\n\n"
                    "Das ist meist eine Downloadseite, die den eigentlichen "
                    "Download erst im Browser ausloest. Gesucht ist die "
                    "direkte Adresse der Datei - bei solchen Seiten steckt sie "
                    "oft in einem Parameter wie link= in der Adresse selbst."
                )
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
        except ContentError:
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


def get_text(url, cfg=None, max_bytes=1048576, accept=ACCEPT_INFO):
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
    return raw_data.decode(charset, "replace")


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
