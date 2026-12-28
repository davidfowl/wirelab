#!/bin/sh
set -eu
cd "$(dirname "$0")"
case "$*" in
    "") vigil=no ;;
    --vigil) vigil=yes; test -x ../../vigil/bin/vigil || {
        echo "Build Vigil with scripts/ci/vigil.sh first" >&2
        exit 1
    } ;;
    *) echo "usage: $0 [--vigil]" >&2; exit 2 ;;
esac
tests/build.sh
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
python3 tests/compare.py "$work"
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
. ./core/release.sh
for mode in release address undefined thread; do
    echo "Checking $mode"
    if [ "$mode" = release ]; then
        set -- $release_cflags
        ldflags=$release_ldflags
    else
        ldflags=
        set -- -O1 -g -fno-omit-frame-pointer "-fsanitize=$mode" -fno-sanitize-recover=all
    fi
    set -- $common_cflags "$@"
    core/archive.sh "$work/libwirelab.a" "$@"
    set -- -Icore -Ihandlers "$@"
    "${CC:-cc}" "$@" -c handlers/echo.c -o "$work/echo.o"
    "${CC:-cc}" "$@" $ldflags app/example.c "$work/echo.o" "$work/libwirelab.a" -o "$work/example"
    for source in fixtures/test_*.c tests/test_*.c; do
        name=${source##*/test_}
        "${CC:-cc}" "$@" $ldflags "$source" "$work/echo.o" "$work/libwirelab.a" -o "$work/${name%.c}-test"
    done
    if [ "$vigil" = yes ]; then
        for name in marks reuse; do
            "${CC:-cc}" "$@" $ldflags "../../tests/framing/$name/c17/$name.c" \
                "$work/libwirelab.a" -o "$work/$name"
        done
        "${CC:-cc}" "$@" $ldflags ../../tests/server/shutdown/vigil/host.c \
            "$work/libwirelab.a" -o "$work/stop"
        PYTHONPATH=../.. run_local tests/vigil_checks.py "$work"
    fi
    "$work/quiet-test"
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
    PYTHONPATH=../../conformance run_local tests/watch.py "$work/shutdown-test"
    PYTHONPATH=../.. run_local tests/duplex_checks.py "$work/duplex-test"
    PYTHONPATH=../.. run_local tests/hint_checks.py "$work/hints-test"
    PYTHONPATH=../.. run_local tests/listener_checks.py "$work/listener-test" "$mode"
done
