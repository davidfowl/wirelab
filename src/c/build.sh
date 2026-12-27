#!/bin/sh
set -eu
cd "$(dirname "$0")"
out=${1:-../../../scratch/c-listener}
"${CC:-cc}" -std=c17 -Wall -Wextra -Wpedantic -Werror -pthread -O2 \
    reader.c syntax.c framing.c body.c target.c options.c exchange.c connection.c \
    listener.c echo.c test_listener.c -o "$out"
