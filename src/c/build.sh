#!/bin/sh
set -eu
cd "$(dirname "$0")"
out=
case ${1:-all} in
    core|app|fixtures|all) target=${1:-all} ;;
    *) target=all; out=$1 ;; # Legacy benchmark output path
esac
mkdir -p bin
. ./core/release.sh
set -- -std=c17 -Wall -Wextra -Wpedantic -Werror -pthread $release_cflags
core/archive.sh bin/libwirelab.a "$@"
set -- -Icore -Ihandlers $release_ldflags "$@"
if [ "$target" = core ]; then exit 0; fi
if [ "$target" != fixtures ]; then
    "${CC:-cc}" "$@" app/example.c handlers/echo.c bin/libwirelab.a -o bin/example
fi
if [ "$target" = app ]; then exit 0; fi
for test in listener shutdown upload handoff; do
    "${CC:-cc}" "$@" "fixtures/test_$test.c" handlers/echo.c bin/libwirelab.a -o "bin/$test"
done
if [ -n "$out" ]; then
    cp bin/listener "$out"
elif [ "$target" = all ] && [ -d ../../../scratch ]; then
    cp bin/listener ../../../scratch/c-listener
fi
