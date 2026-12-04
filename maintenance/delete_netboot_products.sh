#!/bin/bash
set -euo pipefail

KEEP=(win11-x64 ubuntu24-04 memtest86 hwinvent)

# 1. list installed netboot products (CR removed, fails loudly if opsi-cli fails)
raw=$(opsi-cli --output-format csv --attributes product_id package list --product-type netboot | tr -d '\r')
ALL=$(printf '%s\n' "$raw" | grep -vx 'product_id' | sort -u || true)
[ -n "$ALL" ] || { echo "[FAIL] no netboot products found"; exit 1; }

# 2. every product to keep must exist (catches typos in the IDs)
for k in "${KEEP[@]}"; do
  grep -qx "$k" <<< "$ALL" || { echo "[FAIL] not in netboot list, check ID: $k"; exit 1; }
done

# 3. everything except the keep list, plus sanity check of the IDs
mapfile -t DEL < <(grep -vxF -f <(printf '%s\n' "${KEEP[@]}") <<< "$ALL" || true)
[ "${#DEL[@]}" -gt 0 ] || { echo "[OK] nothing to uninstall"; exit 0; }
for p in "${DEL[@]}"; do
  [[ "$p" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "[FAIL] suspicious product id: $p"; exit 1; }
done

echo "[INFO] will be uninstalled:"; printf '  %s\n' "${DEL[@]}"
echo "[INFO] will be kept:";        printf '  %s\n' "${KEEP[@]}"

# 4. dry run, then confirmation
opsi-cli --dry-run package uninstall "${DEL[@]}"
read -r -p "Proceed with uninstall? (yes/no) " ans
[ "$ans" = "yes" ] || { echo "[SKIP] aborted"; exit 0; }

# 5. real run, then result
opsi-cli package uninstall "${DEL[@]}"
echo "[OK] done, remaining netboot products:"
opsi-cli package list --product-type netboot
