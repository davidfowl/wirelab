#!/usr/bin/env bash
# Same library, application and compiler as the stock board. Read the
# listener backlog from one additional command-line argument.
set -euo pipefail
umask 077
here=bench/deployment/footprint/board
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
sed '/^if \[\[ \$kind == probe \]\]; then/i\
(cd "$tree" \&\& git apply -) < "$here/park/backlog/host.patch"' "$here/build.sh" > "$tmp/build.sh"
bash "$tmp/build.sh" "${1:?new output directory}" stock ordinary
