#!/bin/sh
# Run from the repository root after loading the WireLab toolchain.
set -eu
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
failed=0
check() {
    name=$1
    shift
    if "$@"; then
        echo "PASS $name"
    else
        echo "FAIL $name" >&2
        failed=1
    fi
}

cat > "$work/probe.c" <<'C'
#include <sys/epoll.h>
#include <unistd.h>

int main(void) {
    int fd = epoll_create1(EPOLL_CLOEXEC);
    return fd < 0 || close(fd) != 0;
}
C

probe() {
    "$compiler" -std=c17 -Wall -Wextra -Wpedantic -Werror -pthread \
        -g -O1 -fno-omit-frame-pointer "$@" "$work/probe.c" -o "$work/probe" &&
        "$work/probe"
}

compiler=${CC:-cc}
check compiler "$compiler" --version
check readelf command -v readelf
. ./src/c/core/release.sh
check C17-epoll probe $release_cflags $release_ldflags
for sanitizer in address undefined thread; do
    check "$sanitizer" probe "-fsanitize=$sanitizer" -fno-sanitize-recover=all
done
check Lean lean --version
check leanc command -v leanc
check CBMC cbmc --version
check Frama-C frama-c -no-autoload-plugins -load-module Inout,Eva,Scope -version
exit "$failed"
