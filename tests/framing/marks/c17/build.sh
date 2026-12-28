#!/bin/sh
# Build the C17 library from its sources and this server beside it.
set -eu
cd "$(dirname "$0")"
c=../../../../src/c
"$c/core/archive.sh" ./libwirelab.a -std=c17 -O2 -pthread
"${CC:-cc}" -std=c17 -O2 -Wall -Wextra -pthread -I"$c/core" marks.c ./libwirelab.a -o marks
