#!/usr/bin/env bash
# Use the measured native app and its own symbols, kept in the private export.
set -euo pipefail
app=${1:?component output directory}/app/Apps
build_id() {
    objdump -s -j .note.gnu.build-id "$1" | awk '/^ [0-9a-f]+ /'
}
id=$(build_id "$app")
test -n "$id"
test "$id" = "$(build_id "$app.dbg")"
sha256sum "$app"
symbols=$(nm -S "$app.dbg" | grep -E '(__DispatchCell_.*_Apps_Scans__| t Apps_Scans__)')
echo "$symbols"
for method in Stock Indexed TryCondition Accumulate; do
    read -r start length _ < <(awk -v name="Apps_Scans__$method" '$4 == name' <<< "$symbols")
    echo "$method"
    objdump -d -M intel --start-address="0x$start" --stop-address="$((16#$start + 16#$length))" "$app"
done
