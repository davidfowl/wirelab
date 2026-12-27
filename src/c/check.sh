#!/bin/sh
set -eu
cd "$(dirname "$0")"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
(cd ../.. && lean -c "$work/frame.c" lean/Frame.lean)
leanc -O2 "$work/frame.c" -o "$work/frame"
(
    cd ../../lean
    export LEAN_PATH="$work"
    for module in Chunks Writes ChunkStream; do
        lean -o "$work/$module.olean" "$module.lean" > "$work/$module.log"
    done
    lean EmitChunkStream.lean > "$work/chunk-report"
)
python3 compare.py "$work"
for mode in release address undefined thread; do
    echo "Checking $mode"
    if [ "$mode" = release ]; then
        set -- -O2
    else
        set -- -O1 -g -fno-omit-frame-pointer "-fsanitize=$mode" -fno-sanitize-recover=all
    fi
    set -- -std=c17 -Wall -Wextra -Wpedantic -Werror -pthread "$@"
    for unit in reader syntax framing body target options exchange connection echo; do
        "${CC:-cc}" "$@" -c "$unit.c" -o "$work/$unit.o"
    done
    for test in scan frame body target head exchange connection socket; do
        "${CC:-cc}" "$@" "$work"/*.o "test_$test.c" -o "$work/$test-test"
    done
    "$work/scan-test"
    "$work/target-test"
    "$work/head-test"
    "$work/exchange-test"
    "$work/connection-test"
    "$work/body-test" < "$work/chunk-wire" > "$work/chunk-actual"
    diff -u "$work/chunk-expected" "$work/chunk-actual"
    echo "Matched $(wc -l < "$work/chunk-actual") Lean chunk prefixes"
    "$work/frame-test" < "$work/cases" > "$work/actual"
    diff -u "$work/expected" "$work/actual"
    echo "Matched $(wc -l < "$work/actual") Lean reports"
    for profile in server storage; do
        if [ "${WL_SHARED_LOOPBACK:-0}" = 1 ]; then
            python3 ../../conformance/run.py "$profile" -- "$work/socket-test"
        else
            python3 ../../tools/netns.py python3 ../../conformance/run.py "$profile" -- "$work/socket-test"
        fi
    done
done
