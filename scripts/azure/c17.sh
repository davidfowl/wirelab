#!/usr/bin/env bash
# Check the candidate's own epoll and socket code before the Rattle bootstrap.
# This also runs on the hosted runner. Neither check replaces verify.sh native.
set -euo pipefail
revision=${REVISION:-HEAD}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
git rev-parse --verify "$revision^{commit}"
git archive "$revision" src/c tools/netns.py | tar -x -C "$work"
cd "$work/src/c"
uname -r
"${CC:?}" --version
# Ubuntu ships the archive outside Clang's reported target directory.
runtime=$(dpkg-query -L libclang-rt-19-dev:amd64 | grep '/libclang_rt[.]tsan-x86_64[.]a$')
sha256sum "$CC" "$runtime"
. ./core/release.sh
export TSAN_OPTIONS=halt_on_error=1
for mode in release address undefined thread; do
    echo "Checking C17 quiet sockets and IPv6 admission ($mode)"
    if [[ $mode == release ]]; then
        flags=($common_cflags $release_cflags)
        link=($release_ldflags)
    else
        flags=($common_cflags -O1 -g -fno-omit-frame-pointer "-fsanitize=$mode" -fno-sanitize-recover=all)
        link=()
    fi
    core/archive.sh "$work/libwirelab.a" "${flags[@]}"
    for name in quiet address; do
        "$CC" "${flags[@]}" -Icore -Ihandlers "tests/test_$name.c" handlers/echo.c \
            "$work/libwirelab.a" "${link[@]}" -o "$work/$name"
    done
    "$work/quiet"
    # Only the hosted runner supplies a sudo prefix. Match the candidate's
    # private loopback path, including pthread startup under ThreadSanitizer.
    "$@" python3 ../../tools/netns.py "$work/address"
    echo "PASS $mode"
done
