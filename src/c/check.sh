#!/bin/sh
set -eu
cd "$(dirname "$0")"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
(cd ../.. && lean -c "$work/frame.c" lean/Frame.lean)
leanc -O2 "$work/frame.c" -o "$work/frame"
python3 compare.py "$work"
for mode in release address undefined thread; do
    echo "Checking $mode"
    if [ "$mode" = release ]; then
        set -- -O2
    else
        set -- -O1 -g -fno-omit-frame-pointer "-fsanitize=$mode" -fno-sanitize-recover=all
    fi
    "${CC:-cc}" -std=c17 -Wall -Wextra -Wpedantic -Werror -pthread "$@" \
        reader.c syntax.c framing.c test_scan.c -o "$work/scan"
    "$work/scan"
    "${CC:-cc}" -std=c17 -Wall -Wextra -Wpedantic -Werror -pthread "$@" \
        reader.c syntax.c framing.c test_frame.c -o "$work/check"
    "$work/check" < "$work/cases" > "$work/actual"
    diff -u "$work/expected" "$work/actual"
    echo "Matched $(wc -l < "$work/actual") Lean reports"
done
