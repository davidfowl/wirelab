#!/bin/sh
set -eu
cd "$(dirname "$0")"
out=${1:-../../../scratch/c-listener}
mkdir -p bin
set -- -std=c17 -Wall -Wextra -Wpedantic -Werror -pthread -O2
objects=
for unit in reader syntax framing body target options exchange connection listener; do
    "${CC:-cc}" "$@" -c "$unit.c" -o "bin/$unit.o"
    objects="$objects bin/$unit.o"
done
ar rcs bin/libwirelab.a $objects
"${CC:-cc}" "$@" example.c echo.c bin/libwirelab.a -o bin/example
for test in listener shutdown upload handoff; do
    "${CC:-cc}" "$@" "test_$test.c" echo.c bin/libwirelab.a -o "bin/$test"
done
cp bin/listener "$out"
