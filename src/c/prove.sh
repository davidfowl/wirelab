#!/bin/sh
set -eu
cd "$(dirname "$0")"
for proof in prove_scan.c prove_body.c prove_field.c; do
    echo "Checking $proof"
    cbmc "$proof" --drop-unused-functions --unsigned-overflow-check --slice-formula --arrays-uf-always
done
