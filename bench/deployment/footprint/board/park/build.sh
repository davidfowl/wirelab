#!/usr/bin/env bash
# Insert just the diagnostic gates before compiling the stock task board.
set -euo pipefail
umask 077
here=bench/deployment/footprint/board
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
sed '/^if \[\[ \$kind == probe \]\]; then/i\
cp "$here/park/ParkControl.cs" "$tree/src/csharp/Http11/"\
(cd "$tree" \&\& git apply -) < "$here/park/server.patch"' "$here/build.sh" > "$tmp/build.sh"
bash "$tmp/build.sh" "${1:?new output directory}" stock ordinary
