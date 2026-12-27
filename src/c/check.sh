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
# The Python runner stops each child with SIGKILL, so force TSan to fail
# at the first report rather than relying on an eventual exit status.
export TSAN_OPTIONS="${TSAN_OPTIONS:+$TSAN_OPTIONS:}halt_on_error=1"
run_local() {
    if [ "${WL_SHARED_LOOPBACK:-0}" = 1 ]; then
        python3 "$@"
    else
        python3 ../../tools/netns.py python3 "$@"
    fi
}
run_local ../../evidence/check-c17.py --sockets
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
    "${CC:-cc}" "$@" "$work"/*.o test_quiet.c -o "$work/quiet-test"
    "$work/quiet-test"
    "${CC:-cc}" "$@" -c listener.c -o "$work/listener.obj"
    "${CC:-cc}" "$@" "$work"/*.o "$work/listener.obj" example.c -o "$work/example"
    for test in duplex hints scan frame body target head exchange connection socket listener shutdown upload handoff address; do
        "${CC:-cc}" "$@" "$work"/*.o "$work/listener.obj" "test_$test.c" -o "$work/$test-test"
    done
    "$work/scan-test"
    "$work/target-test"
    "$work/head-test"
    "$work/exchange-test"
    "$work/connection-test"
    if [ "${WL_SHARED_LOOPBACK:-0}" = 1 ]; then
        "$work/address-test"
    else
        python3 ../../tools/netns.py "$work/address-test"
    fi
    "$work/body-test" < "$work/chunk-wire" > "$work/chunk-actual"
    diff -u "$work/chunk-expected" "$work/chunk-actual"
    echo "Matched $(wc -l < "$work/chunk-actual") Lean chunk prefixes"
    "$work/frame-test" < "$work/cases" > "$work/actual"
    diff -u "$work/expected" "$work/actual"
    echo "Matched $(wc -l < "$work/actual") Lean reports"
    python3 ../../conformance/server_handoff.py -- "$work/handoff-test"
    for profile in server storage; do
        run_local ../../conformance/run.py "$profile" -- "$work/socket-test"
        run_local ../../conformance/run.py "$profile" -- "$work/listener-test"
    done
    run_local ../../conformance/run.py --slots 8 pressure -- "$work/listener-test" --store
    run_local ../../conformance/run.py pressure -- "$work/listener-test" --single
    for profile in admission stream; do
        run_local ../../conformance/run.py "$profile" -- "$work/listener-test" "--$profile"
    done
    run_local ../../conformance/request_body.py -- "$work/upload-test"
    run_local ../../conformance/run.py shutdown -- "$work/shutdown-test"
    PYTHONPATH=../.. run_local duplex_checks.py "$work/duplex-test"
    PYTHONPATH=../.. run_local hint_checks.py "$work/hints-test"
    PYTHONPATH=../.. run_local listener_checks.py "$work/listener-test" "$mode"
done
