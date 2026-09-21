#!/usr/bin/env python3
"""
oca_crypt.py - create and decode {crypt} strings as used by the
opsi oca-installation-helper (--encode-password / --service-password).

Algorithm (taken from ocainstallationhelper/utils.py, branch v4.3):
  1. For every character i of the clear text:
       c = chr((ord(char) + ord(KEY[i % len(KEY)])) % 256)
  2. Encode the resulting string as UTF-8.
  3. URL-safe Base64 (padding '=' is kept).
  4. Prepend the prefix "{crypt}".

NOTE: This is obfuscation, NOT encryption. The key is public.
Treat a {crypt} string like a clear text password.

Only characters up to U+00FF (ASCII and Latin-1) can be handled,
because the algorithm works modulo 256. Other characters are rejected.

Usage:
  python3 oca_crypt.py encode [PASSWORD]   (prompts hidden if omitted)
  python3 oca_crypt.py encode --stdin      (reads password from stdin)
  python3 oca_crypt.py decode CRYPT_STRING
  python3 oca_crypt.py selftest

Exit codes: 0 = ok, 1 = error, 2 = selftest failed.
"""

import argparse
import base64
import binascii
import getpass
import sys

PREFIX = "{crypt}"
KEY = "ahmaiweepheeVee5Eibieshai4tei7nohhochudae7show0phahmujai9ahk6eif"

# Example from the uib documentation (clear text is "secret").
DOC_CLEAR = "secret"
DOC_CRYPT = "{crypt}w5TDjcOQw5PDjsOr"


def encode_password(cleartext):
    """Return the {crypt} string for a clear text password."""
    too_high = [ch for ch in cleartext if ord(ch) > 0xFF]
    if too_high:
        raise ValueError(
            "Password contains characters above U+00FF (e.g. U+%04X). "
            "The algorithm cannot handle them." % ord(too_high[0])
        )
    cipher = ""
    for num, char in enumerate(cleartext):
        key_c = KEY[num % len(KEY)]
        cipher += chr((ord(char) + ord(key_c)) % 256)
    b64 = base64.urlsafe_b64encode(cipher.encode("utf-8")).decode("ascii")
    return PREFIX + b64


def decode_password(crypt_string):
    """Return the clear text for a {crypt} string (prefix optional)."""
    cipher_b64 = crypt_string.strip()
    if cipher_b64.startswith(PREFIX):
        cipher_b64 = cipher_b64[len(PREFIX):]
    try:
        cipher = base64.urlsafe_b64decode(cipher_b64).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError) as err:
        raise ValueError(
            "Not a valid {crypt} string (check that the trailing '=' "
            "padding is complete): %s" % err
        )
    if any(ord(ch) > 0xFF for ch in cipher):
        raise ValueError("Not a valid {crypt} string (unexpected characters).")
    cleartext = ""
    for num, char in enumerate(cipher):
        key_c = KEY[num % len(KEY)]
        cleartext += chr((ord(char) - ord(key_c) + 256) % 256)
    return cleartext


def selftest():
    """Check against the documentation example and do round trips."""
    ok = True

    got = encode_password(DOC_CLEAR)
    if got != DOC_CRYPT:
        print("[FAIL] encode doc example: got %s, expected %s" % (got, DOC_CRYPT))
        ok = False
    else:
        print("[OK] encode doc example")

    got = decode_password(DOC_CRYPT)
    if got != DOC_CLEAR:
        print("[FAIL] decode doc example: got %r" % got)
        ok = False
    else:
        print("[OK] decode doc example")

    samples = [
        "",
        "a",
        "Test123!",
        "P@ss{word}=_-+/ and space",
        "Umlaut-\u00e4\u00f6\u00fc\u00df-\u00c4\u00d6\u00dc",
        "x" * 200,
        "".join(chr(i) for i in range(1, 256)),
    ]
    for sample in samples:
        try:
            back = decode_password(encode_password(sample))
        except ValueError as err:
            print("[FAIL] round trip len=%d: %s" % (len(sample), err))
            ok = False
            continue
        if back == sample:
            print("[OK] round trip len=%d" % len(sample))
        else:
            print("[FAIL] round trip len=%d" % len(sample))
            ok = False

    try:
        encode_password("euro \u20ac")
        print("[FAIL] characters above U+00FF were not rejected")
        ok = False
    except ValueError:
        print("[OK] characters above U+00FF are rejected")

    return ok


def main():
    parser = argparse.ArgumentParser(
        description="Create/decode {crypt} strings for oca-installation-helper."
    )
    sub = parser.add_subparsers(dest="action", required=True)

    p_enc = sub.add_parser("encode", help="clear text -> {crypt} string")
    p_enc.add_argument("password", nargs="?", help="clear text (omit to be prompted)")
    p_enc.add_argument("--stdin", action="store_true", help="read password from stdin")

    p_dec = sub.add_parser("decode", help="{crypt} string -> clear text")
    p_dec.add_argument("crypt_string")

    sub.add_parser("selftest", help="run built-in tests")

    args = parser.parse_args()

    try:
        if args.action == "encode":
            if args.stdin:
                password = sys.stdin.readline().rstrip("\r\n")
            elif args.password is not None:
                password = args.password
            else:
                password = getpass.getpass("Password: ")
            print(encode_password(password))
        elif args.action == "decode":
            print(decode_password(args.crypt_string))
        else:
            return 0 if selftest() else 2
    except ValueError as err:
        print("[FAIL] %s" % err, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
