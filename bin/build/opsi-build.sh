#!/bin/bash
# =====================================================================
# opsi-build.sh - baut opsi-Pakete aus diesem Repository.
# Laeuft auf dem Ubuntu-24.04-opsi-Server.
#
#   ./bin/build/opsi-build.sh 7zip
#   ./bin/build/opsi-build.sh --all --bump
#   ./bin/build/opsi-build.sh keepassxc firefox --publish
#
# Optionen:
#   --bump              [package] version in product.toml um 1 erhoehen.
#                       Nur fuer den Aufruf direkt auf dem Server: es aendert
#                       die Server-Kopie, und das naechste Hochladen aus dem
#                       Panel ueberschreibt sie wieder. Das Panel erhoeht die
#                       Paketversion deshalb lokal und ruft ohne --bump auf.
#   --publish           fertiges Paket mit opsi-package-manager einspielen
#   --only-publish      nicht bauen, sondern das zuletzt gebaute Paket unter
#                       build/<id>/ einspielen
#   --depot <name>      Zieldepot fuer --publish
#   --properties <modus> keep (Vorgabe) | package | ask - wie
#                       opsi-package-manager -p: keep behaelt die Vorgaben
#                       des Depots, package nimmt die aus dem Paket, ask
#                       fragt (nur im Terminal sinnvoll)
#   --no-package        nur build/<id>/ erzeugen, nicht paketieren
#   --stop-on-error     nach dem ersten fehlgeschlagenen Produkt aufhoeren
#
# Das Panel ruft dieses Skript fuer alle ausgewaehlten Produkte in EINER
# SSH-Sitzung auf - frueher war es eine je Produkt und Schritt. Welche
# Produkte geklappt haben, liest es aus der letzten Zeile:
#
#   OFW-ERGEBNIS erfolgreich=<id,id> fehlgeschlagen=<id,id>
#
# Was in keiner der beiden Listen steht, wurde wegen --stop-on-error
# nicht mehr bearbeitet.
# =====================================================================
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT" || exit 1

BUMP=0
PUBLISH=0
ONLY_PUBLISH=0
NO_PACKAGE=0
STOP_ON_ERROR=0
DEPOT=""
PROPMODE="keep"
PRODUCTS=()

die() { printf '\nFEHLER: %s\n\n' "$1" >&2; exit 1; }
info() { printf '%s\n' "$1"; }

while [ $# -gt 0 ]; do
	case "$1" in
		--all)           PRODUCTS=(ALL) ;;
		--bump)          BUMP=1 ;;
		--publish)       PUBLISH=1 ;;
		--only-publish)  ONLY_PUBLISH=1 ;;
		--no-package)    NO_PACKAGE=1 ;;
		--stop-on-error) STOP_ON_ERROR=1 ;;
		--depot)         shift; DEPOT="${1:-}" ;;
		--properties)    shift; PROPMODE="${1:-keep}" ;;
		-h|--help)       sed -n '2,32p' "$0"; exit 0 ;;
		-*)              die "Unbekannte Option: $1" ;;
		*)               PRODUCTS+=("$1") ;;
	esac
	shift
done

[ ${#PRODUCTS[@]} -eq 0 ] && die "Kein Produkt angegeben. Beispiel: $0 7zip   (oder --all)"
case "$PROPMODE" in
	keep|package|ask) ;;
	*) die "--properties kennt nur keep, package oder ask, nicht: $PROPMODE" ;;
esac

if [ "${PRODUCTS[0]}" = "ALL" ]; then
	PRODUCTS=()
	for dir in products/*/; do
		[ -f "${dir}product.toml" ] && PRODUCTS+=("$(basename "$dir")")
	done
	[ ${#PRODUCTS[@]} -eq 0 ] && die "Unter products/ liegt kein Produkt mit product.toml."
fi

command -v python3 >/dev/null || die "python3 wurde nicht gefunden."
if [ "$NO_PACKAGE" -eq 0 ] && [ "$ONLY_PUBLISH" -eq 0 ]; then
	command -v opsi-makepackage >/dev/null || die "opsi-makepackage wurde nicht gefunden. Laeuft dieses Skript wirklich auf dem opsi-Server?"
fi
if [ "$PUBLISH" -eq 1 ] || [ "$ONLY_PUBLISH" -eq 1 ]; then
	command -v opsi-package-manager >/dev/null || die "opsi-package-manager wurde nicht gefunden."
fi

# ---------------------------------------------------------------------
# einspielen <paket>
# opsi-package-manager arbeitet mit den Rechten des opsi-Dienstes und darf
# das Home-Verzeichnis meist nicht lesen. Deshalb eine lesbare Kopie unter
# /tmp, die danach wieder verschwindet.
# ---------------------------------------------------------------------
einspielen() {
	local paket="$1" kopie rc
	kopie="/tmp/$(basename "$paket")"
	if ! { cp -f "$paket" "$kopie" && chmod 0644 "$kopie"; }; then
		printf 'Das Paket liess sich nicht nach /tmp kopieren.\n' >&2
		return 1
	fi
	local argumente=(-i "$kopie" -p "$PROPMODE")
	[ -n "$DEPOT" ] && argumente+=(-d "$DEPOT")
	opsi-package-manager "${argumente[@]}"
	rc=$?
	rm -f "$kopie"
	if [ $rc -ne 0 ]; then
		printf 'opsi-package-manager ist fehlgeschlagen.\n' >&2
		return $rc
	fi
	info "  Auf dem Depot eingespielt."
	return 0
}

OK=()
FAILED=()

for PID in "${PRODUCTS[@]}"; do
	if [ "$STOP_ON_ERROR" -eq 1 ] && [ ${#FAILED[@]} -gt 0 ]; then
		info ""
		info "Abbruch nach dem ersten Fehler (--stop-on-error)."
		break
	fi

	printf '\n===================================================================\n'
	printf 'Produkt: %s\n' "$PID"
	printf '===================================================================\n'

	if [ "$ONLY_PUBLISH" -eq 1 ]; then
		PKG="$(ls -1t "$ROOT/build/$PID"/*.opsi 2>/dev/null | head -n 1)"
		if [ -z "$PKG" ]; then
			printf 'Kein Paket unter build/%s/ gefunden - erst bauen.\n' "$PID" >&2
			FAILED+=("$PID")
			continue
		fi
	else
		if [ "$BUMP" -eq 1 ]; then
			python3 - "$ROOT/products/$PID/product.toml" <<-'PYEOF'
				import re, sys
				path = sys.argv[1]
				text = open(path, encoding="utf-8").read()
				def bump(match):
				    return "{0}{1}".format(match.group(1), int(match.group(2)) + 1)
				new, n = re.subn(r"(\[package\][^\[]*?version\s*=\s*)(\d+)", bump, text,
				                 count=1, flags=re.S)
				if n:
				    open(path, "w", encoding="utf-8", newline="\n").write(new)
				    print("  Paketversion erhoeht.")
				else:
				    print("  WARNUNG: [package] version nicht gefunden, nicht erhoeht.")
			PYEOF
		fi

		# --- Quellverzeichnis erzeugen -----------------------------
		if ! GENOUT="$(python3 bin/build/generate.py "$ROOT" "$PID")"; then
			FAILED+=("$PID")
			continue
		fi
		BUILD_DIR="$(printf '%s\n' "$GENOUT" | sed -n 1p)"
		VERSION="$(printf '%s\n' "$GENOUT" | sed -n 2p)"
		PKGVER="$(printf '%s\n' "$GENOUT" | sed -n 3p)"
		info "  Quellverzeichnis: $BUILD_DIR"
		info "  Version: $VERSION-$PKGVER"

		if [ "$NO_PACKAGE" -eq 1 ]; then
			OK+=("$PID")
			continue
		fi

		# --- paketieren ---------------------------------------------
		# opsi-makepackage erzeugt .opsi, .opsi.md5 und .opsi.zsync.
		# --no-zsync wird bewusst NICHT gesetzt: die zsync-Datei wird fuer
		# den Delta-Abgleich zu den Depots gebraucht.
		if ! ( cd "$BUILD_DIR" && opsi-makepackage --no-set-rights ); then
			printf 'opsi-makepackage ist fehlgeschlagen.\n' >&2
			FAILED+=("$PID")
			continue
		fi

		PKG="$(ls -1t "$BUILD_DIR"/*.opsi 2>/dev/null | head -n 1)"
		[ -z "$PKG" ] && { printf 'Kein .opsi-Paket im Build-Verzeichnis gefunden.\n' >&2; FAILED+=("$PID"); continue; }
	fi
	info "  Paket: $PKG"

	# --- einspielen -----------------------------------------------------
	if [ "$PUBLISH" -eq 1 ] || [ "$ONLY_PUBLISH" -eq 1 ]; then
		if ! einspielen "$PKG"; then
			FAILED+=("$PID")
			continue
		fi
	fi

	OK+=("$PID")
done

printf '\n===================================================================\n'
printf 'Fertig: %d erfolgreich' "${#OK[@]}"
[ ${#OK[@]} -gt 0 ] && printf ' (%s)' "${OK[*]}"
printf ', %d fehlgeschlagen' "${#FAILED[@]}"
[ ${#FAILED[@]} -gt 0 ] && printf ' (%s)' "${FAILED[*]}"
printf '\n===================================================================\n'

# Die Zeile, die das Panel auswertet - immer als letzte.
komma() { local IFS=,; printf '%s' "$*"; }
printf 'OFW-ERGEBNIS erfolgreich=%s fehlgeschlagen=%s\n' \
	"$(komma "${OK[@]}")" "$(komma "${FAILED[@]}")"

[ ${#FAILED[@]} -gt 0 ] && exit 1
exit 0
