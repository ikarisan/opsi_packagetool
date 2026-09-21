#!/usr/bin/env python3
"""
opsi_create_clients.py

Creates opsi clients from a list of hostnames and writes one install.conf per
client for oca-installation-helper. Every client gets its own random
opsi host key.

Run on the opsi config server (needs a working "opsi-cli" and must be run as root).

Per client:
  1. Check on the server whether the client already exists.
     -> exists: [SKIP], the client is NOT touched (host_createOpsiClient may
        overwrite an existing client, so this check is mandatory).
  2. Generate a random 32 hex character host key.
  3. Write install.conf to a temporary file (mode 600).
  4. Run: opsi-cli jsonrpc execute host_createOpsiClient <fqdn> <key> ...
  5. Verify that the client now exists on the server.
  6. Move the temporary file to <outdir>/<fqdn>/install.conf.
  On any error the temporary file is removed.

Exit codes:
  0  all clients [OK] or [SKIP]
  1  at least one client [FAIL] (or run interrupted)
  2  usage, validation or preflight error (nothing was changed)

Example:
  ./opsi_create_clients.py --list hosts.txt --domain opsi.internal \\
      --server 192.168.201.6 --outdir /root/opsi-clients --dry-run

Host list format: one hostname per line, WITHOUT domain. Blank lines and lines
starting with '#' are ignored.

Known limitation: the host key is passed to opsi-cli as command line argument
and is therefore briefly visible in the process list on the server.
"""

import argparse
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import sys
from urllib.parse import urlparse

LABEL_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?$")
MAX_HOSTNAME_LEN = 15          # Windows computer name limit
DEFAULT_PORT = 4447
LOG_NAME = "opsi_create_clients.log"

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2

log = logging.getLogger("opsi_create_clients")


class CliError(Exception):
    """opsi-cli could not be run or returned an error."""


# ---------------------------------------------------------------------------
# Input validation
# ---------------------------------------------------------------------------

def normalize_service_address(value):
    value = value.strip()
    if not value:
        raise ValueError("service address is empty")
    if "://" not in value:
        value = "https://" + value
    parsed = urlparse(value)
    if parsed.scheme not in ("https", "http"):
        raise ValueError("service address scheme must be https or http")
    if not parsed.hostname:
        raise ValueError("service address has no host")
    if (parsed.path not in ("", "/") or parsed.params or parsed.query
            or parsed.fragment or parsed.username or parsed.password):
        raise ValueError("service address must not contain path, query or credentials")
    try:
        port = parsed.port
    except ValueError:
        raise ValueError("service address has an invalid port")
    if port is None:
        port = DEFAULT_PORT
    host = parsed.hostname
    if ":" in host:
        host = "[" + host + "]"
    return "%s://%s:%d" % (parsed.scheme, host, port)


def validate_domain(value):
    domain = value.strip().lower()
    if not domain:
        raise ValueError("domain is empty")
    if len(domain) > 200:
        raise ValueError("domain is too long")
    for label in domain.split("."):
        if not label or len(label) > 63 or not LABEL_RE.match(label):
            raise ValueError("invalid domain %r (labels: a-z, 0-9, '-', no empty labels)" % value)
    return domain


def read_hostnames(path):
    """Returns (names, errors). Any error means: do not start."""
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            lines = fh.read().splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        return [], ["cannot read list file %s: %s" % (path, exc)]

    names = []
    errors = []
    seen = {}
    for lineno, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        name = line.lower()
        if len(name) > MAX_HOSTNAME_LEN:
            errors.append("line %d: %r is longer than %d characters"
                          % (lineno, line, MAX_HOSTNAME_LEN))
        elif not LABEL_RE.match(name):
            errors.append("line %d: %r is not a valid hostname "
                          "(a-z, 0-9, '-'; no dots, no spaces, no domain)" % (lineno, line))
        elif name in seen:
            errors.append("line %d: %r is a duplicate of line %d" % (lineno, line, seen[name]))
        else:
            seen[name] = lineno
            names.append(name)
    if not names and not errors:
        errors.append("list file contains no hostnames")
    return names, errors


# ---------------------------------------------------------------------------
# opsi-cli access
# ---------------------------------------------------------------------------

def run_cli(opsi_cli, args, timeout, secret=None):
    cmd = [opsi_cli, "jsonrpc", "execute"] + args
    try:
        proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True,
                              timeout=timeout)
    except FileNotFoundError:
        raise CliError("opsi-cli not found: %s" % opsi_cli)
    except subprocess.TimeoutExpired:
        raise CliError("opsi-cli timed out after %d s" % timeout)
    except OSError as exc:
        raise CliError("cannot run opsi-cli: %s" % exc)

    out = proc.stdout or ""
    err = proc.stderr or ""
    if secret:
        out = out.replace(secret, "<redacted>")
        err = err.replace(secret, "<redacted>")
    if proc.returncode != 0:
        detail = (err.strip() or out.strip())[:500]
        raise CliError("opsi-cli exit code %d: %s" % (proc.returncode, detail))
    return out


def client_exists(opsi_cli, fqdn, timeout):
    """True/False. Raises CliError if the state cannot be determined."""
    out = run_cli(opsi_cli, ["host_getObjects", '["id"]', json.dumps({"id": fqdn})], timeout)
    try:
        data = json.loads(out)
    except ValueError:
        raise CliError("cannot parse opsi-cli output as JSON: %r" % out[:200])
    if not isinstance(data, list):
        raise CliError("unexpected opsi-cli output (not a JSON list): %r" % out[:200])
    for item in data:
        if isinstance(item, dict) and str(item.get("id", "")).lower() == fqdn:
            return True
    return False


# ---------------------------------------------------------------------------
# File handling
# ---------------------------------------------------------------------------

def build_install_conf(service_address, fqdn, hostkey, domain):
    return ("service_address = %s\n"
            "service_username = %s\n"
            "service_password = %s\n"
            "dns_domain = %s\n"
            "interactive = false\n") % (service_address, fqdn, hostkey, domain)


def remove_quiet(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def write_secret_file(path, content):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="ascii", newline="\n") as fh:
            fh.write(content)
    except Exception:
        remove_quiet(path)
        raise


def tmp_path(outdir, fqdn):
    return os.path.join(outdir, ".%s.install.conf.tmp" % fqdn)


def prepare_outdir(outdir):
    try:
        os.makedirs(outdir, mode=0o700, exist_ok=True)
    except OSError as exc:
        raise ValueError("cannot create output directory %s: %s" % (outdir, exc))
    if not os.path.isdir(outdir):
        raise ValueError("output path is not a directory: %s" % outdir)
    if not os.access(outdir, os.W_OK | os.X_OK):
        raise ValueError("output directory is not writable: %s" % outdir)
    return (os.stat(outdir).st_mode & 0o077) != 0


# ---------------------------------------------------------------------------
# Per-client processing
# ---------------------------------------------------------------------------

def process_client(name, opts):
    """Returns (status, message). status: OK, SKIP, FAIL, DRY."""
    fqdn = "%s.%s" % (name, opts.domain)
    target_dir = os.path.join(opts.outdir, fqdn)
    target = os.path.join(target_dir, "install.conf")

    try:
        exists = client_exists(opts.opsi_cli, fqdn, opts.timeout)
    except CliError as exc:
        return "FAIL", "existence check failed, nothing was changed: %s" % exc

    if exists:
        return "SKIP", "client already exists on the server, left untouched (no install.conf written)"

    if opts.dry_run:
        return "DRY", "would create client and write %s" % target

    hostkey = secrets.token_hex(16)
    tmp = tmp_path(opts.outdir, fqdn)
    content = build_install_conf(opts.service_address, fqdn, hostkey, opts.domain)

    try:
        remove_quiet(tmp)                      # leftover of a crashed run
        write_secret_file(tmp, content)
    except OSError as exc:
        return "FAIL", "cannot write temporary install.conf, client was not created: %s" % exc

    try:
        run_cli(opts.opsi_cli,
                ["host_createOpsiClient", fqdn, hostkey, "", "Created by opsi_create_clients.py"],
                opts.timeout, secret=hostkey)
    except CliError as exc:
        remove_quiet(tmp)
        return "FAIL", ("host_createOpsiClient failed (please check on the server whether "
                        "the client exists): %s" % exc)

    try:
        if not client_exists(opts.opsi_cli, fqdn, opts.timeout):
            raise CliError("client not found on the server after creation")
    except CliError as exc:
        remove_quiet(tmp)
        return "FAIL", ("verification after creation failed, client state unknown, "
                        "please check on the server: %s" % exc)

    try:
        os.makedirs(target_dir, mode=0o700, exist_ok=True)
        os.replace(tmp, target)
    except OSError as exc:
        remove_quiet(tmp)
        return "FAIL", ("client WAS created on the server, but install.conf could not be "
                        "stored (%s). The host key is lost: delete the client on the "
                        "server and run the script again." % exc)

    return "OK", "client created, install.conf written to %s" % target


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def parse_args(argv):
    p = argparse.ArgumentParser(
        description="Create opsi clients from a list and write one install.conf per client.")
    p.add_argument("--list", dest="list_file", required=True,
                   help="text file, one hostname (without domain) per line")
    p.add_argument("--domain", required=True,
                   help="DNS domain appended to each hostname, e.g. opsi.internal")
    p.add_argument("--server", required=True,
                   help="opsi service address, e.g. 192.168.201.6 or https://opsi.example:4447")
    p.add_argument("--outdir", default="./opsi-clients",
                   help="output directory for install.conf files (default: ./opsi-clients)")
    p.add_argument("--opsi-cli", default="opsi-cli", help="path to opsi-cli (default: opsi-cli)")
    p.add_argument("--timeout", type=int, default=60,
                   help="timeout in seconds per opsi-cli call (default: 60)")
    p.add_argument("--dry-run", action="store_true",
                   help="only check and report, create nothing")
    return p.parse_args(argv)


def setup_logging(logfile):
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(fmt)
    log.addHandler(console)
    if logfile:
        fh = logging.FileHandler(logfile, encoding="ascii", errors="replace")
        fh.setFormatter(fmt)
        log.addHandler(fh)


def main(argv):
    os.umask(0o077)
    opts = parse_args(argv)

    if opts.timeout < 1:
        print("[FAIL] --timeout must be >= 1", file=sys.stderr)
        return EXIT_USAGE

    problems = []
    try:
        opts.domain = validate_domain(opts.domain)
    except ValueError as exc:
        problems.append(str(exc))
    try:
        opts.service_address = normalize_service_address(opts.server)
    except ValueError as exc:
        problems.append(str(exc))
    names, list_errors = read_hostnames(opts.list_file)
    problems.extend(list_errors)

    if problems:
        print("[FAIL] validation failed, nothing was changed:", file=sys.stderr)
        for item in problems:
            print("       - %s" % item, file=sys.stderr)
        return EXIT_USAGE

    logfile = None
    if not opts.dry_run:
        try:
            too_open = prepare_outdir(opts.outdir)
        except ValueError as exc:
            print("[FAIL] %s" % exc, file=sys.stderr)
            return EXIT_USAGE
        logfile = os.path.join(opts.outdir, LOG_NAME)
    setup_logging(logfile)
    if not opts.dry_run and too_open:
        log.warning("[WARN] output directory %s is accessible for group/others; "
                    "it will contain host keys, consider: chmod 700", opts.outdir)

    log.info("Start: %d client(s), domain=%s, service=%s, dry_run=%s",
             len(names), opts.domain, opts.service_address, opts.dry_run)

    # Preflight: opsi-cli must exist and be able to talk to the service.
    if shutil.which(opts.opsi_cli) is None and not os.path.isfile(opts.opsi_cli):
        log.error("[FAIL] opsi-cli not found: %s", opts.opsi_cli)
        return EXIT_USAGE
    try:
        client_exists(opts.opsi_cli, "opsi-preflight-probe." + opts.domain, opts.timeout)
    except CliError as exc:
        log.error("[FAIL] preflight check against the opsi service failed: %s", exc)
        return EXIT_USAGE

    results = {"OK": [], "SKIP": [], "FAIL": [], "DRY": []}
    interrupted = False
    for name in names:
        fqdn = "%s.%s" % (name, opts.domain)
        try:
            status, message = process_client(name, opts)
        except KeyboardInterrupt:
            remove_quiet(tmp_path(opts.outdir, fqdn))
            log.error("[FAIL] interrupted while processing %s; please check on the "
                      "server whether this client exists", fqdn)
            results["FAIL"].append(fqdn)
            interrupted = True
            break
        except Exception as exc:               # never let one client stop the run
            remove_quiet(tmp_path(opts.outdir, fqdn))
            status, message = "FAIL", "unexpected error: %r" % exc
        results[status].append(fqdn)
        if status == "FAIL":
            log.error("[FAIL] %s: %s", fqdn, message)
        else:
            tag = "DRY" if status == "DRY" else status
            log.info("[%s] %s: %s", tag, fqdn, message)

    log.info("Summary: OK=%d SKIP=%d FAIL=%d%s", len(results["OK"]), len(results["SKIP"]),
             len(results["FAIL"]),
             (" DRY=%d" % len(results["DRY"])) if opts.dry_run else "")
    if results["FAIL"]:
        log.error("Failed clients: %s", ", ".join(results["FAIL"]))
    if results["OK"]:
        log.info("Copy each <outdir>/<fqdn>/install.conf next to the installer on the "
                 "matching client.")
    return EXIT_FAILED if (results["FAIL"] or interrupted) else EXIT_OK


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
