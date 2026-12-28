#!/usr/bin/env bash
# Keep the board build, including the original app patch and native input checks.
set -euo pipefail
umask 077
here=bench/deployment/footprint/board
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
sed '/^if \[\[ \$kind == probe \]\]; then/i\
cp "$here/marks/BoardMarks.cs" "$tree/src/csharp/Http11/"\
(cd "$tree" \&\& git apply -) < "$here/marks/server.patch"\
sed -i "s/^await HttpServer.ListenAsync/var listening = HttpServer.ListenAsync/" "$host"\
printf "%s\\n" "BoardMarks.Control();" "await listening;" >> "$host"' "$here/build.sh" > "$tmp/build.sh"
bash "$tmp/build.sh" "${1:?new output directory}" "${2:?stock or cached}" ordinary
