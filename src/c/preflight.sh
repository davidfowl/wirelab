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
check C17-epoll probe
for sanitizer in address undefined thread; do
    check "$sanitizer" probe "-fsanitize=$sanitizer" -fno-sanitize-recover=all
done
check Lean lean --version
check leanc command -v leanc
if ! command -v cbmc && ! command -v frama-c; then
    echo "No CBMC or Frama-C on PATH. Record the selected proof tool before the reader trial." >&2
fi
exit "$failed"
